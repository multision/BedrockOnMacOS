import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dll_injection as injection
import launcher_enhancements as enhancements
import launcher_markclient as markclient
import launcher_metalsharp as metalsharp
from launcher_paths import ENGINE


def program(tail, certificate=(1024, 512)):
    image = bytearray(1536)
    image[:2], image[0x3c:0x40] = b'MZ', struct.pack('<I', 128)
    image[128:132], image[152:154] = b'PE\0\0', b'\x0b\x02'
    struct.pack_into('<II', image, 152 + 112 + 32, *certificate)
    image[1024:1536] = b'\x01' * 512
    return bytes(image) + tail


class MarkClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_only_zero_padding_after_the_signature_is_trimmed(self):
        image = self.root / 'Minecraft.Windows.exe'
        for data, trimmed in ((program(bytes(2232)), True), (program(b''), False), (program(bytes(100) + b'x'), False),
                              (program(bytes(4096)), False), (program(bytes(64), (0, 0)), False), (b'', False),
                              (b'MZ' + bytes(20), False), (b'not a program' * 400, False)):
            image.write_bytes(data)
            self.assertEqual(markclient.trim_padding(image), trimmed)
            self.assertEqual(image.read_bytes(), program(b'') if trimmed else data)

        installed, staged = self.root / 'installed.exe', self.root / 'staged.exe'
        installed.write_bytes(program(bytes(8)))
        staged.symlink_to(installed)
        self.assertFalse(markclient.trim_padding(staged))
        self.assertEqual(installed.read_bytes(), program(bytes(8)))

    def test_the_backup_takes_no_room_and_survives_the_patched_copy(self):
        image = self.root / 'Minecraft.Windows.exe'
        image.write_bytes(b'original')
        markclient.name_backup(image)
        backup = self.root / 'Minecraft.Windows.exe.bak'
        self.assertEqual(image.stat().st_ino, backup.stat().st_ino)
        patched = self.root / 'Minecraft.Windows.exe.tmp'   # what MarkClient does next
        patched.write_bytes(b'patched')
        patched.replace(image)
        self.assertEqual((image.read_bytes(), backup.read_bytes()), (b'patched', b'original'))

    def test_its_version_is_added_once_and_selected(self):
        user = self.root / 'drive_c/users/someone'
        launcher, settings = user / markclient.PROGRAM, user / markclient.SETTINGS
        launcher.parent.mkdir(parents=True)
        launcher.touch()
        markclient.add_version(self.root)
        self.assertEqual(json.loads(settings.read_text()), {'versions': [markclient.VERSION], 'version': markclient.VERSION['id']})
        mine = {'id': 'mine', 'name': 'Mine', 'folder': 'D:\\Mine', 'isolated': True}
        settings.write_text(json.dumps({'theme': 'x', 'versions': [mine, markclient.VERSION], 'version': 'mine'}))
        markclient.add_version(self.root)
        self.assertEqual(json.loads(settings.read_text()),
                         {'theme': 'x', 'versions': [markclient.VERSION, mine], 'version': markclient.VERSION['id']})
        settings.write_text('[]')
        with self.assertRaises(RuntimeError):
            markclient.add_version(self.root)
        self.assertEqual(settings.read_text(), '[]')

    def test_a_folder_of_the_players_own_is_not_replaced(self):
        (self.root / 'drive_c/Minecraft').mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            markclient.link(self.root, self.root)

    def test_closing_it_without_playing_ends_the_launch(self):
        """A helper that waits for the game would keep the Wine session, and so the launch, open."""
        events = []

        class Helper:
            def __init__(self, found):
                self.found = found

            def wait(self, timeout):
                if not self.found:
                    raise markclient.subprocess.TimeoutExpired('helper', timeout)
        for found in (True, False):
            events.clear()
            with patch.object(markclient, 'add_version'), patch.object(markclient, 'trim_padding'), \
                    patch.object(markclient, 'name_backup'), patch.object(markclient, 'list_gaming_services'), \
                    patch.object(markclient, 'start') as start, \
                    patch.object(injection, 'stop', lambda helper: events.append('helper stopped')), \
                    patch.object(markclient.subprocess, 'run', lambda command, **_: events.append(Path(command[0]).name + command[1])):
                (self.root / 'drive_c').mkdir(exist_ok=True)
                start.return_value.wait.return_value = 0
                self.assertEqual(markclient.play(self.root, self.root, '/engine/bin/wine', {}, helper=Helper(found)), 0)
            self.assertEqual(events, ([] if found else ['helper stopped']) + ['wineserver-w'])
            self.assertEqual(start.call_args[0][2]['BOM_GAME_HOST_TARGET'], 'C:\\Minecraft\\Minecraft.Windows.exe')
            self.assertFalse((self.root / 'drive_c/Minecraft').is_symlink())


class ModLoaderTests(unittest.TestCase):
    """Installing it, one loader at a time, and which launches open it. Its setup and download are stand-ins."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.prefix, self.game, self.said = self.root / 'prefix', self.root / 'game', []
        self.prefix.mkdir()
        self.game.mkdir()
        self.build('1.26.7101.0')
        self.user = self.prefix / 'drive_c/users/someone'

    def build(self, package):
        (self.game / 'appxmanifest.xml').write_text('<Package><Identity Version="' + package + '"/></Package>')

    def set_up(self, code=0, leaves=True, size=2 * 1024 * 1024, kind=b'MZ'):
        """Run install() with a setup that leaves the program, or doesn't."""
        calls = []

        def download(url, destination, check_host):
            check_host(url)
            Path(destination).write_bytes(kind + bytes(size - 2))
            return size

        def run(command, env, **_):
            calls.append((command, env))
            if leaves:
                launcher = self.user / markclient.PROGRAM
                launcher.parent.mkdir(parents=True, exist_ok=True)
                launcher.write_bytes(b'MZ....' + struct.pack('<II4H', 0xfeef04bd, 0x10000, 4, 1, 0, 2))
            return markclient.subprocess.CompletedProcess(command, code)
        with patch('launcher_dungeons_mods.download', download), patch.object(markclient.subprocess, 'run', run), \
                patch.object(markclient.launcher_setup, 'stop_wine') as stopped, \
                patch.dict('os.environ', {'WINEPREFIX': '/elsewhere', 'DYLD_INSERT_LIBRARIES': 'x'}):
            try:
                markclient.install(self.prefix, self.root / 'wine', emit=self.said.append)
            finally:
                self.stopped = stopped.call_count
        return calls

    def install(self):
        self.set_up()
        enhancements.install(self.prefix, self.game, '1.26.71.1', 'markclient')

    def wanted(self, engine=metalsharp.ENGINE, direct=False):
        self.said.clear()
        return markclient.wanted(self.prefix, self.game, engine, direct, emit=self.said.append)

    def test_its_setup_runs_silently_in_the_profiles_wine_folder(self):
        (command, env), = self.set_up()
        self.assertEqual((command[0], command[2]), (str(self.root / 'wine'), '/S'))
        self.assertFalse(Path(command[1]).exists())   # the download is not kept
        self.assertEqual(Path(env['WINEPREFIX']).resolve(), self.prefix.resolve())
        self.assertNotIn('DYLD_INSERT_LIBRARIES', env)
        self.assertEqual(self.stopped, 1)
        self.assertEqual(markclient.installed_version(self.prefix), '1.4.2')

    def test_a_setup_that_fails_is_said(self):
        for options in ({'leaves': False}, {'code': 2}):
            with self.assertRaisesRegex(RuntimeError, "didn't finish"):
                self.set_up(**options)
            self.assertEqual(self.stopped, 1)

    def test_only_a_windows_program_from_markclients_own_host_runs(self):
        for options in ({'kind': b'<h'}, {'size': 1000}):
            with self.assertRaisesRegex(RuntimeError, 'Nothing was installed'):
                self.set_up(**options)
        self.assertIsNone(markclient.program(self.prefix))
        markclient._check_host(markclient.SETUP)
        for url in ('http://downloads.markclient.com/x.exe', 'https://markclient.com.example/x.exe', 'https://example.com/x.exe'):
            with self.assertRaises(RuntimeError):
                markclient._check_host(url)

    def test_it_is_not_listed_as_installed_without_its_program(self):
        with self.assertRaises(RuntimeError):
            enhancements.install(self.prefix, self.game, '1.26.71.1', 'markclient')
        self.assertFalse(enhancements.loader_on(self.prefix, self.game, 'markclient'))

    def test_one_loader_at_a_time(self):
        root = enhancements.root_for(self.prefix, self.game, 'flarial')
        root.mkdir(parents=True)
        (root / 'receipt.json').write_text('{}')
        self.install()
        on = lambda: [name for name in enhancements.LOADERS if enhancements.loader_on(self.prefix, self.game, name)]
        self.assertEqual(on(), ['markclient'])
        enhancements.set_enabled(self.prefix, self.game, 'flarial', True)
        self.assertEqual(on(), ['flarial'])
        self.assertFalse(self.wanted())
        self.assertEqual(self.said, [])

    def test_the_launches_that_open_it(self):
        self.assertFalse(self.wanted())
        self.install()
        self.assertTrue(self.wanted())
        self.assertEqual(self.said, [])
        self.assertFalse(self.wanted(engine=ENGINE))
        self.assertIn('FEX', self.said[0])
        self.assertFalse(self.wanted(direct=True))
        self.assertIn('server', self.said[0])
        with patch.object(injection, 'plan', return_value=([Path('x.dll')], 10)):
            self.assertTrue(self.wanted())
        self.assertIn('DLL injection is left out', self.said[0])
        self.build('1.26.8001.0')
        self.assertFalse(self.wanted())
        self.assertIn('this build changed', self.said[0])

    def test_removing_it_keeps_the_players_sign_in(self):
        self.install()
        settings = self.user / markclient.SETTINGS
        settings.parent.mkdir(parents=True)
        settings.write_text('{}')
        other = enhancements.store(self.prefix) / 'another-build/markclient/receipt.json'
        other.parent.mkdir(parents=True)
        other.write_text('{"gameVersion": "1.26.60.5"}')
        enhancements.remove(self.prefix, self.game, 'markclient')
        self.assertIsNotNone(markclient.program(self.prefix))   # another build still uses it
        other.unlink()
        enhancements.remove(self.prefix, self.game, 'markclient')
        self.assertIsNone(markclient.program(self.prefix))
        self.assertTrue(settings.is_file())

    def test_where_it_can_be_used(self):
        self.assertIsNone(markclient.unavailable(metalsharp.ENGINE))
        self.assertEqual(markclient.unavailable(ENGINE), markclient.RUNTIME)
        self.assertEqual(markclient.unavailable(metalsharp.ENGINE, 'preview'), markclient.EDITION)


if __name__ == '__main__':
    unittest.main()
