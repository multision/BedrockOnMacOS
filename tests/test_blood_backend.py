"""The Blood backend (blood/) gives the Python service's exact answers: the same bytes on stdout, the same files left
behind, on data chosen to be awkward. Skipped until the backend is built (blood/README.md)."""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(os.environ.get('BOM_BLOOD_BACKEND', ROOT / 'artifacts/blood/bin/blockintosh-backend'))
PROFILE = '0f8fad5b-d9cb-469f-a165-70867728950e'
RELEASE = 'AppData/Roaming/Minecraft Bedrock/Users'
# Values that are the time of the run itself
CLOCKS = ('time', 'checkedAt', 'startedAt')


def write(path, text='x'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return path


def without_clocks(value):
    if isinstance(value, dict):
        return {key: '<now>' if key in CLOCKS and isinstance(item, (int, float)) else without_clocks(item)
                for key, item in value.items()}
    return [without_clocks(item) for item in value] if isinstance(value, list) else value


@unittest.skipUnless(BINARY.is_file(), 'the Blood backend is not built')
class BloodBackendTests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.top = Path(temporary.name).resolve()
        self.data = self.top / 'data'
        self.data.mkdir()
        self.prefix = self.data / 'default/prefixes/mcsoda-x64'
        self.games = self.prefix / 'drive_c/users/player' / RELEASE / '123/games/com.mojang'
        self.env = {**os.environ, 'BOM_DATA_DIR': str(self.data), 'BOM_BACKEND_ROOT': str(ROOT), 'BOM_PYTHON': sys.executable}
        for name in ('BOM_UNIFIED_AUTH', 'BOM_UNIFIED_AUTH_DATA', 'BOM_BLOOD_ONLY', 'BOM_INTEL'):
            self.env.pop(name, None)
        self.python('profile-list')   # the first run's snapshot and defaults, which stay Python's

    def run_with(self, program, arguments, **env):
        return subprocess.run([*program, *arguments], env={**self.env, **env}, capture_output=True, timeout=60)

    def python(self, *arguments):
        return self.run_with([sys.executable, '-B', ROOT / 'scripts/launcher_service.py'], arguments)

    def blood(self, *arguments, only='1'):
        return self.run_with([BINARY], arguments, BOM_BLOOD_ONLY=only)

    def files(self):
        """What the data folder's state files say. Locks are left out, and so are dates."""
        found = {}
        for path in sorted(self.data.rglob('*.json')):
            if path.is_file() and not path.is_symlink():
                try:
                    found[str(path)] = (oct(path.stat().st_mode & 0o777), json.dumps(without_clocks(json.loads(path.read_text())), sort_keys=True))
                except ValueError:
                    found[str(path)] = ('invalid', path.read_bytes())
        return found

    def same(self, *arguments):
        """Both backends from the same starting state; returns the answer."""
        state = self.top / 'state'
        folders = ('content-status', 'world-activity', 'game-sessions')
        for name in folders:
            if (self.data / name).is_dir():
                shutil.copytree(self.data / name, state / name)
        expected = self.python(*arguments)
        left = self.files()
        for name in folders:
            shutil.rmtree(self.data / name, ignore_errors=True)
            if (state / name).is_dir():
                shutil.move(state / name, self.data / name)
        shutil.rmtree(state, ignore_errors=True)
        actual = self.blood(*arguments)
        self.assertEqual(expected.returncode, 0, expected.stderr.decode())
        self.assertEqual((actual.returncode, actual.stderr.decode()), (0, ''))
        answer = json.loads(expected.stdout)
        if without_clocks(answer) == answer:
            self.assertEqual(actual.stdout, expected.stdout)
        else:
            self.assertEqual(json.dumps(without_clocks(json.loads(actual.stdout))), json.dumps(without_clocks(answer)))
        self.assertEqual(self.files(), left)
        return answer

    def metadata(self, folder, value):
        return write(folder / 'profile.json', value if isinstance(value, (str, bytes)) else json.dumps(value))

    def world(self, name, title=None, root=None):
        folder = (root or self.games) / 'minecraftWorlds' / name
        write(folder / 'level.dat', b'level')
        write(folder / 'db/000001.ldb')
        if title is not None:
            write(folder / 'levelname.txt', title)
        return folder

    def pack(self, name, manifest, kind='resource_packs', root=None):
        folder = (root or self.games) / kind / name
        write(folder / 'manifest.json', manifest if isinstance(manifest, (str, bytes)) else json.dumps(manifest))
        return folder

    def test_profile_list(self):
        profiles, removed = self.data / 'profiles', self.data / 'removed-profiles'
        ids = [PROFILE[:-1] + digit for digit in '0123456789abcdef']
        self.metadata(profiles / ids[0], {'id': ids[0], 'name': '  Zoë 🎮 "quoted" \\ \x7f '})
        self.metadata(profiles / ids[1], {'id': ids[2], 'name': 'Wrong ID'})
        self.metadata(profiles / ids[2], '{partial')
        self.metadata(profiles / ids[3], {'id': ids[3], 'name': 'x' * 41})
        self.metadata(profiles / ids[4], {'id': ids[4], 'name': 1234})
        self.metadata(profiles / ids[5], {'id': ids[5]})
        self.metadata(profiles / ids[6], b'{"id": "\xff"}')
        self.metadata(profiles / ids[7], [ids[7]])
        (profiles / ids[8] / 'prefixes').mkdir(parents=True)
        self.metadata(profiles / 'not-a-uuid', {'id': 'not-a-uuid', 'name': 'Name'})
        self.metadata(profiles / ids[9].upper(), {'id': ids[9].upper(), 'name': 'Upper'})
        os.symlink(profiles / ids[0], profiles / ids[10])
        (profiles / ids[11]).mkdir()
        os.symlink(profiles / ids[0] / 'profile.json', profiles / ids[11] / 'profile.json')
        write(profiles / 'a-file')
        self.metadata(profiles / ids[12], '{"id": "%s", "name": "first", "name": "last"}' % ids[12])
        self.metadata(profiles / ids[13], {'id': ids[13], 'name': None})
        self.metadata(removed / ids[14], {'id': ids[14], 'name': 'Removed'})
        self.metadata(removed / ids[15], {'id': ids[0], 'name': 'Wrong'})
        os.symlink(removed / ids[14], removed / ids[13])
        answer = self.same('profile-list')
        self.assertGreater(len(answer['profiles']), 3)
        self.assertGreater(len(answer['issues']), 7)
        self.assertEqual([entry['name'] for entry in answer['removedProfiles']], ['Removed'])

    def test_profile_list_without_any_profiles(self):
        self.same('profile-list')
        self.same('--profile', PROFILE, '--runtime', 'metalsharp-fex', 'profile-list')

    def test_cache_status(self):
        write(self.data / 'games/release/.download-abc/game/file', 'x' * 100_000)
        write(self.data / 'games/release/build/file', 'x' * 100_000)
        write(self.data / 'games/.hidden/.download-x/file')
        os.symlink(self.data / 'games/release', self.data / 'games/linked')
        write(self.data / 'runtimes/.gptk-3-download-1/part', 'x' * 9000)
        write(self.data / 'launcher/news/a/b.json', '{}')
        write(self.data / 'launcher/catalogue.json', '[]')
        os.symlink('/nowhere', self.data / 'launcher/news/broken')
        os.symlink(self.data / 'games', self.data / 'launcher/news/folder')
        for index in range(4):
            log = write(self.data / f'logs/launches/launch-{index}.log', 'log' * 3000)
            os.utime(log, (1000 + index % 3, 1000 + index % 3))
            if index != 1:
                write(log.with_suffix('.events.jsonl'), '{}')
        os.symlink('/nowhere', self.data / 'logs/launches/linked.log')
        for stamp, manifest in (('1', '{"state": "backed-up"}'), ('2', '{"state": "moving"}'), ('3', '{broken'), ('4', '[]')):
            write(self.data / 'backups/treatment-cache/default/release' / stamp / 'manifest.json', manifest)
        rows = {row['kind']: row for row in self.same('cache-status')['kinds']}
        self.assertEqual((rows['downloads']['items'], rows['launcher']['items'], rows['logs']['items'],
                          rows['treatment-backups']['items']), (2, 2, 3, 1))

    def fill(self):
        self.world('one', ' My World\r\nsecond \n')
        self.world('two', '')
        self.world('three', b'\xff\xfe')
        self.world('four', 'é🎮' * 150)
        self.world('five')
        os.utime(self.games / 'minecraftWorlds/five/db/000001.ldb', ns=(1, int(time.time() - 90_000) * 10**9 + 123_456_789))
        os.utime(self.games / 'minecraftWorlds/five/level.dat', ns=(1, 1_600_000_000_987_654_321))
        os.symlink(self.games / 'minecraftWorlds/one', self.games / 'minecraftWorlds/linked')
        (self.games / 'minecraftWorlds/empty').mkdir()
        self.world('preview', 'Preview', self.prefix / 'drive_c/users/player/AppData/Roaming/Minecraft Bedrock Preview/Users/9/games/com.mojang')
        self.world('uwp', 'UWP', self.prefix / 'drive_c/users/a/AppData/Local/Packages/Microsoft.MinecraftUWP_8wekyb/LocalState/games/com.mojang')
        header = {'name': 'pack.name', 'description': 'pack.description', 'uuid': 'u', 'version': [1, 2, 3], 'min_engine_version': [1, 21, 0]}
        named = self.pack('named', {'header': header})
        write(named / 'texts/en_US.lang', '\ufeffpack.name=Nice Pack\t### note\r\n# pack.name=No\npack.description = Words ## more\n')
        write(named / 'pack_icon.png')
        write(named / '.bom-source.json', '{"project": 12, "file": 3.5}')
        self.pack('commented', '\ufeff{// one\n"header": /* two */ {"name": "http://x/*y*/", "version": "1.0", "uuid": 5}}')
        self.pack('odd', {'header': {'name': 0, 'description': None, 'version': [1.50, True, None, 'b'], 'min_engine_version': '1'}})
        self.pack('no-header', {'modules': []})
        self.pack('list-header', {'header': []})
        self.pack('broken', '{')
        self.pack('behavior', {'header': {'name': 'B'}}, 'behavior_packs')
        os.symlink(named, self.games / 'resource_packs/linked')
        write(self.games / 'resource_packs/a-file')

    def test_content_status(self):
        self.fill()
        answer = self.same('content-status')
        self.assertEqual(len(answer['worlds']), 7)
        self.assertEqual(len(answer['packs']), 5)
        self.assertEqual(sum(day['count'] for day in answer['worldActivity']), 7)
        # the second poll reuses the scan the first one saved, whichever backend saved it
        cached = self.same('content-status')
        self.assertEqual(cached['worlds'], answer['worlds'])
        self.assertEqual(self.blood('content-status').stdout, self.python('content-status').stdout)
        # a new world is noticed at once, and history it finds is kept
        self.world('six', 'Six')
        history = next((self.data / 'world-activity').glob('*.json'))
        saved = json.loads(history.read_text())
        history.write_text(json.dumps({**saved, '2001-01-01': ['old'], next(iter(saved)): ['gone', 3, 'gone']}))
        self.assertEqual(len(self.same('content-status')['worlds']), 8)
        next((self.data / 'content-status').glob('*.json')).write_text('{broken')
        self.same('content-status')

    def test_content_status_of_an_empty_profile(self):
        self.same('content-status')

    def test_shared_library_and_migrated_folders(self):
        self.metadata(self.data / 'profiles' / PROFILE, {'id': PROFILE, 'name': 'Shared'})
        root = self.data / 'profiles' / PROFILE
        library = root / 'shared-content'
        self.world('shared', 'Shared', library / 'Minecraft Bedrock/Users/1/games/com.mojang')
        write(library / '.blockintosh-shared-content.json', json.dumps({'version': 1, 'profile': PROFILE}))
        roaming = root / 'prefixes/mcsoda-x64/drive_c/users/player/AppData/Roaming'
        roaming.mkdir(parents=True)
        os.symlink('../../../../../../../shared-content/Minecraft Bedrock', roaming / 'Minecraft Bedrock')
        answer = self.same('--profile', PROFILE, 'content-status')
        self.assertEqual([world['name'] for world in answer['worlds']], ['Shared'])
        # the default profile: an older Windows user whose data was moved to the current one
        self.world('current', 'Current')
        old = 'drive_c/users/old/AppData/Roaming/Minecraft Bedrock'
        self.world('old', 'Old', self.prefix / old / 'Users/1/games/com.mojang')
        self.assertEqual(len(self.same('content-status')['worlds']), 2)
        target = self.prefix / 'drive_c/users/player/AppData/Roaming/Minecraft Bedrock'
        write(target / '.blockintosh-content-migration.json', json.dumps(
            {'version': 2, 'target': target.relative_to(self.prefix).as_posix(), 'sources': [old, '../x', 5, '/abs']}))
        self.assertEqual([world['name'] for world in self.same('content-status')['worlds']], ['Current'])

    def level(self, multiplayer, lan):
        flags = b'\x01\x0f\x00MultiplayerGame' + bytes([multiplayer]) + b'\x01\x0c\x00LANBroadcast' + bytes([lan])
        nested = b'\x0a\x01\x00n\x01\x0f\x00MultiplayerGame\x05\x00' + b'\x09\x01\x00l\x03\x02\x00\x00\x00' + bytes(8)
        return bytes(8) + b'\x0a\x00\x00' + nested + b'\x08\x01\x00s\x02\x00hi' + flags + b'\x00'

    def play(self, lock, port=None):
        """A stand-in for the game: its command line, its open world database and, for LAN, its port."""
        code = ('import socket, sys, time\nheld = open(sys.argv[1], "a")\n'
                'if sys.argv[2] != "0":\n    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", int(sys.argv[2])))\n'
                'print("ready", flush=True)\ntime.sleep(120)\n')
        game = subprocess.Popen([sys.executable, '-c', code, str(lock), str(port or 0), '/BedrockOnMacOS/Minecraft.Windows.exe'],
                                stdout=subprocess.PIPE)
        def stop():
            game.kill(); game.wait(); game.stdout.close()
        self.addCleanup(stop)
        self.assertEqual(game.stdout.readline(), b'ready\n')
        return stop

    def test_game_session(self):
        folder = self.world('one', 'One')
        stop = self.play(write(folder / 'db/LOCK'))
        for flags, label in (((0, 1), 'Singleplayer'), ((1, 0), 'Local world')):
            write(folder / 'level.dat', self.level(*flags))
            shutil.rmtree(self.data / 'game-sessions', ignore_errors=True)
            session = self.same('content-status')['gameSession']
            self.assertEqual((session['inGame'], session['label']), (True, label))
        # each backend goes on from the other's session
        started = json.loads(self.blood('content-status').stdout)['gameSession']['startedAt']
        self.assertEqual(json.loads(self.python('content-status').stdout)['gameSession']['startedAt'], started)
        self.assertEqual(json.loads(self.blood('content-status').stdout)['gameSession']['startedAt'], started)
        stop()
        self.assertFalse(self.same('content-status')['gameSession']['running'])

    def test_game_session_hosting_lan(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
            try:
                free.bind(('127.0.0.1', 19132))
            except OSError:
                self.skipTest('the Bedrock LAN port is in use')
        folder = self.world('one', 'One')
        write(folder / 'level.dat', self.level(1, 1))
        write(folder / 'world_icon.jpeg')
        self.play(write(folder / 'db/LOCK'), 19132)
        session = self.same('content-status')['gameSession']
        self.assertEqual((session['label'], session['detail']), ('LAN world', 'Hosting LAN'))

    def test_dungeons_running(self):
        write(self.data / 'dungeons/launched/legends')
        write(self.data / 'dungeons/launched/dungeons')
        game = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', 'Z:\\mirror\\legends\\MinecraftLegends.Windows.exe'])
        self.addCleanup(game.wait)
        self.addCleanup(game.send_signal, signal.SIGKILL)
        self.assertEqual(self.same('content-status')['dungeonsRunning'], ['legends'])

    def test_other_commands_and_errors_are_pythons(self):
        for arguments in (['transition-list'], ['cache-status', '--nonsense'], ['--profile', PROFILE, 'content-status'], []):
            with self.subTest(arguments=arguments):
                expected, actual = self.python(*arguments), self.blood(*arguments, only='')
                self.assertEqual((actual.returncode, actual.stdout, actual.stderr), (expected.returncode, expected.stdout, expected.stderr))
                self.assertEqual(self.blood(*arguments).returncode, 3)

    def test_a_different_builds_first_run_is_pythons(self):
        identity = self.data / 'launcher-identity.json'
        identity.write_text(json.dumps({'key': 'other', 'identity': {'version': '0'}}))
        self.assertIn('first run', self.blood('profile-list').stderr.decode())
        self.assertEqual(self.blood('profile-list', only='').returncode, 0)
        self.assertTrue(any((self.data / 'transition-backups').iterdir()))
        self.assertEqual(self.blood('profile-list').returncode, 0)

    def test_a_prefix_under_the_former_engine_name_is_moved_by_python(self):
        self.prefix.parent.mkdir(parents=True)
        legacy = self.prefix.parent / 'gamehub-x64'
        write(legacy / 'keep')
        self.assertEqual(self.blood('content-status').returncode, 3)
        self.assertTrue(legacy.is_dir())
        self.assertEqual(self.blood('content-status', only='').returncode, 0)
        self.assertTrue((self.prefix / 'keep').is_file())
        self.same('content-status')


if __name__ == '__main__':
    unittest.main()
