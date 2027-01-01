"""The Blood backend (blood/) gives the Python service's exact answers: the same bytes on stdout, the same files left
behind, on data chosen to be awkward. Skipped until the backend is built (blood/README.md)."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import platform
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
        self.root = ROOT
        self.data.mkdir()
        self.prefix = self.data / 'default/prefixes/mcsoda-x64'
        self.games = self.prefix / 'drive_c/users/player' / RELEASE / '123/games/com.mojang'
        self.env = {**os.environ, 'BOM_DATA_DIR': str(self.data), 'BOM_BACKEND_ROOT': str(ROOT), 'BOM_PYTHON': sys.executable}
        for name in ('BOM_UNIFIED_AUTH', 'BOM_UNIFIED_AUTH_DATA', 'BOM_BLOOD_ONLY', 'BOM_INTEL'):
            self.env.pop(name, None)
        self.python('profile-list')   # the first run's snapshot and defaults, which stay Python's

    def use_backend(self, packaged=False):
        """Work from a copy of the backend whose runtimes and components this test can choose."""
        self.root = self.top / 'backend'
        shutil.copytree(ROOT / 'scripts', self.root / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('release.json', 'sources.lock.json'):
            shutil.copy2(ROOT / name, self.root / name)
        if packaged:
            write(self.root / 'bundle.json', json.dumps({'version': '1', 'build': 1, 'channel': 'test', 'architecture': 'arm64'}))
        self.env['BOM_BACKEND_ROOT'] = str(self.root)
        self.python('status')   # settles the new build's first run

    def run_with(self, program, arguments, **env):
        return subprocess.run([*program, *arguments], env={**self.env, **env}, capture_output=True, timeout=60)

    def python(self, *arguments):
        return self.run_with([sys.executable, '-B', self.root / 'scripts/launcher_service.py'], arguments)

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
        if isinstance(answer, dict) and 'installed' in answer:
            # Python lists builds in the disk's own order, Blood by name
            answer['installed'].sort(key=lambda build: (True, []) if build['edition'] == 'ios' else (False, build['path'].split('/')))
            expected.stdout = json.dumps(answer).encode() + b'\n'
        if without_clocks(answer) == answer:
            self.assertEqual(actual.stdout, expected.stdout)
        else:
            self.assertEqual(json.dumps(without_clocks(json.loads(actual.stdout))), json.dumps(without_clocks(answer)))
        self.assertEqual(self.files(), left)
        return answer

    def everything(self):
        """Every file and folder, its mode and content, with dates and random names made alike."""
        plain = lambda text: re.sub(r'\d{8}T\d{6}\.\d{6}Z-[0-9a-f]{8}|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{6})?', '<now>', re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', '<id>', re.sub(r'launcher-\d{19}|\b[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}\b', '<random>', text)))
        def content(path):
            if path.is_symlink():
                return 'link to ' + os.readlink(path)
            if path.is_dir():
                return oct(path.stat().st_mode & 0o777)
            text = path.read_bytes().decode('latin-1')
            if path.name == '.blockintosh-quit-requested':
                text = str(abs(float(text) - time.time()) < 60)
            return oct(path.stat().st_mode & 0o777), plain(text)
        return sorted(((plain(str(path.relative_to(self.data))), content(path)) for path in self.data.rglob('*')), key=repr), plain

    def same_change(self, *arguments, refused=False):
        """A command that changes something, by both backends from the same data."""
        kept = self.top / 'kept'
        shutil.copytree(self.data, kept, symlinks=True)
        expected = self.python(*arguments)
        left, plain = self.everything()
        shutil.rmtree(self.data)
        shutil.move(kept, self.data)
        actual = self.blood(*arguments, only='' if refused else '1')
        self.assertEqual(actual.stderr.decode(), expected.stderr.decode())
        self.assertEqual((actual.returncode, expected.returncode), (1, 1) if refused else (0, 0))
        self.assertEqual(plain(actual.stdout.decode()), plain(expected.stdout.decode()))
        self.assertEqual(self.everything()[0], left)
        return actual.stdout.decode()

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
        self.same('worlds')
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

    def settings(self, **values):
        write(self.data / 'default/launch-settings.json', json.dumps(values))

    def build(self, name, version, identity='Microsoft.MinecraftUWP', edition='release', complete=True):
        folder = self.data / 'games' / edition / name
        write(folder / 'appxmanifest.xml', '<?xml version="1.0" encoding="UTF-8"?>\n<Package xmlns="http://a/b" xmlns:u="http://c">'
              f'<!-- <Identity/> --><Identity Name="{identity}" Publisher="CN=A &amp; B" Version="{version}"/>'
              '<Applications><Application Id="App" Executable="Minecraft.Windows.exe"><u:X>a</u:X></Application></Applications></Package>')
        write(folder / 'Minecraft.Windows.exe')
        if complete:
            write(folder / '.xodus-streaming.msixvc')
        return folder

    def test_status_of_a_new_player(self):
        self.python('status')
        answer = self.same('status')
        self.assertEqual((answer['graphicsBackend'], answer['installed']),
                         ('d3dmetal' if int(platform.mac_ver()[0].split('.')[0]) >= 27 else 'd3dmetal-gptk3', []))
        self.same('--runtime', 'metalsharp-fex', 'status')

    def test_a_player_already_on_mullion_keeps_it(self):
        # a launcher that started new players on Mullion ran here, and Minecraft was played
        (self.data / 'automatic-renderer-settled.json').unlink()
        write(self.data / 'default/prefixes/mcsoda-x64/system.reg', 'WINE REGISTRY Version 2\n')
        self.assertEqual(self.blood('status').returncode, 3)   # Python settles it first
        self.assertEqual(json.loads(self.python('status').stdout)['graphicsBackend'], 'dxmt')
        self.assertEqual(self.same('status')['graphicsBackend'], 'dxmt')

    def test_status(self):
        self.python('status')
        self.fill()
        self.build('build-b', '1.26.7003.0')
        self.build('build-a', '1.21.95.0')
        self.build('incomplete', '1.0.0.0', complete=False)
        beta = self.build('p', '1.26.8025.0', 'Microsoft.MinecraftWindowsBeta', 'preview')
        write(self.data / 'games/release/notes.txt')
        (self.data / 'logs/launches').mkdir(parents=True)
        (self.data / 'backups/treatment-cache/default').mkdir(parents=True)
        self.metadata(self.data / 'profiles' / PROFILE, {'id': PROFILE, 'name': 'Second'})
        self.settings(videoSettings={'preview': {'vsync': False, 'fps': 144}}, graphicsBackend='d3dmetal')
        write(self.games / 'minecraftpe/options.txt', 'gfx_vsync:1\ngfx_max_framerate:60\nother\ngfx_max_framerate_advanced:75\n')
        answer = self.same('status')
        self.assertEqual([build['version'] for build in answer['installed']], ['1.26.80.25', '1.21.95.0', '1.26.70.3'])
        self.assertEqual(answer['graphics']['fps'], 60)
        self.assertEqual(answer['graphicsByEdition']['preview']['fps'], 144)
        self.assertEqual(answer['contentPath'], str(self.games))
        self.same('--profile', PROFILE, 'status')
        # what a damaged manifest means is Python's to say
        write(beta / 'appxmanifest.xml', '<Package>')
        self.assertEqual(self.blood('status').returncode, 3)
        self.assertEqual(len(json.loads(self.blood('status', only='').stdout)['installed']), 2)

    def test_status_settings(self):
        self.python('status')
        keys = ('fexRayTracing', 'fexDLSS', 'mullionRayTracing', 'mullionDLSS', 'gptkDLSS', 'gptk3RayTracing', 'gptk4RayTracing', 'highDPI')
        cases = [{}, {'automaticDefaults': True}, {'automaticDefaults': False}, {key: True for key in keys}, {key: False for key in keys},
                 {'fexMetalFXScale': '2', 'mullionMetalFXScale': '1.75', 'gptkMetalFXScale': 'off', 'fexMetalFXSharpness': '25',
                  'gptkMetalFXSharpness': '50', 'mullionMetalFXSharpness': '0', 'fexDLSSQuality': 'balanced', 'gptkDLSSQuality': 'unknown',
                  'metal3Fallback': False, 'xboxPresence': False, 'xboxAchievements': True, 'treatmentCacheWorkaround': {'preview': True, 'release': False}},
                 *({'graphicsBackend': name, 'automaticDefaults': True} for name in
                   ('d3dmetal', 'd3dmetal-gptk3', 'dxmt', 'dxvk', 'fex-mullion', 'fex-vkd3d', 'intel-dxvk')),
                 {'graphicsBackend': 'dxmt', 'fexGraphicsBackend': 'fex-d3dmetal'}]
        for case in cases:
            for engine in ('mcsoda-x64', 'metalsharp-fex'):
                with self.subTest(case=case, engine=engine):
                    self.settings(**case)
                    self.same('--runtime', engine, 'status')
        for case in ({'highDPI': 1}, {'graphicsBackend': 'other'}, {'fexMetalFXScale': '3'}, {'videoSettings': {'release': {'vsync': 1, 'fps': 0}}}):
            with self.subTest(refused=case):
                self.settings(**case)
                expected, actual = self.python('status'), self.blood('status', only='')
                self.assertEqual((actual.returncode, actual.stderr), (1, expected.stderr))

    def test_status_renderers(self):
        for packaged in (False, True):
            with self.subTest(packaged=packaged):
                shutil.rmtree(self.top / 'backend', ignore_errors=True)
                shutil.rmtree(self.data / 'runtimes', ignore_errors=True)
                self.use_backend(packaged)
                self.assertFalse(any(row['available'] for row in self.same('status')['graphicsBackends']))
                code = ('import sys; sys.path.insert(0, sys.argv[1])\nimport launcher_graphics as g\n'
                        'for b in g.SELECTABLE_BACKENDS:\n    print("\\n".join(g.runtime_plan(b)["missing"]))')
                for _ in range(3):   # some components are only looked for once others are there
                    for path in self.run_with([sys.executable, '-B', '-c', code, self.root / 'scripts'], []).stdout.decode().splitlines():
                        if path.startswith('/'):
                            write(Path(path), '<plist><dict><key>CFBundleVersion</key><string>3.0</string></dict></plist>')
                rows = {row['id']: row['available'] for row in self.same('status')['graphicsBackends']}
                self.assertTrue(rows['dxmt'] and rows['fex-vkd3d'] and rows['fex-mullion'] and rows['d3dmetal-gptk3'])
                next((self.root if packaged else self.root / 'artifacts').rglob('winemetal.so')).unlink()
                self.same('status')

    def test_status_other_editions(self):
        self.use_backend()
        write(self.root / 'artifacts/uwp-build/x86_64-windows/twinapi.appcore.dll')
        write(self.data / 'launcher-settings.json', json.dumps({'runtimeCompatibilityRetry': True, 'uwpExperimental': True, 'iosExperimental': True}))
        build = self.build('build-1', '1.20.1.0', edition='uwp')
        write(build / '.blockintosh-uwp.json', json.dumps({'version': '1.20.1', 'packageVersion': '1.20.1.0'}))
        for version in ('1.21.9', '1.21.10', '.hidden', '1.0'):
            write(self.data / 'ios/ipas' / version / 'Minecraft.ipa')
            write(self.data / 'ios/ipas' / version / 'receipt.json', json.dumps({'version': '1.1' if version == '1.0' else version}))
        write(self.data / 'ios/homes/poc/game.pid', '99999999')
        answer = self.same('status')
        self.assertEqual([build['version'] for build in answer['installed']], ['1.20.1', '1.21.10', '1.21.9'])

    def test_status_accounts_and_skin(self):
        self.python('status')
        helper = write(self.top / 'helper', '#!/bin/sh\necho \'{"saved": true, "available": true}\'\n')
        helper.chmod(0o755)
        self.env['BOM_CREDENTIAL_HELPER'] = str(helper)
        write(self.data / 'accounts' / PROFILE / 'account.json', json.dumps({'linked': True, 'prepared': True, 'gamertag': 'Tést', 'xuid': '2533'}))
        write(self.data / 'account-selection.json', json.dumps({'version': 1, 'accounts': [{'id': PROFILE, 'storeScope': PROFILE}],
                                                               'selected': PROFILE, 'profiles': {}, 'removed': []}))
        options = write(self.games / 'minecraftpe/options.txt', f'last_xuid:2533\ngame_skintypefull:{PROFILE.upper()}_steve\n')
        pack = self.games / 'skin_packs/mine'
        write(pack / 'manifest.json', json.dumps({'header': {'uuid': PROFILE, 'name': 'Skins'}}))
        write(pack / 'skins.json', json.dumps({'skins': [{'localization_name': 'alex', 'texture': 'a.png'}, {'localization_name': 'steve', 'texture': './s.png'}]}))
        write(pack / 's.png')
        answer = self.same('status')
        self.assertEqual((answer['skinPath'], answer['xbox']['gamertag'], answer['store']['saved']), (str(pack / 's.png'), 'Tést', True))
        write(options, f'last_xuid:1\ngame_skintypefull:{PROFILE}_steve\n')
        self.assertIsNone(self.same('status')['skinPath'])
        write(self.data / 'account-selection.json', '{broken')
        self.assertEqual(self.blood('status').returncode, 3)

    def test_setting_commands(self):
        commands = [['display-setting', '--hidpi', 'on'], ['metal3-setting', '--enabled', 'off'],
                    ['fex-metalfx-setting', '--scale', '1.75'], ['fex-metalfx-setting', '--scale', 'off', '--sharpness', 'auto', '--lane', 'mullion'],
                    ['fex-metalfx-setting', '--sharpness', '25'], ['fex-dlss-quality', '--quality', 'balanced', '--lane', 'gptk'],
                    ['fex-dlss-quality', '--quality', 'quality'], ['fex-dlss-quality', '--quality', 'performance', '--lane', 'mullion'],
                    ['fex-feature-setting', '--feature', 'dlss', '--enabled', 'on'], ['fex-feature-setting', '--feature', 'rtx', '--enabled', 'on', '--lane', 'mullion'],
                    ['gptk-metalfx-setting', '--scale', '2', '--sharpness', '10'], ['gptk-rtx-setting', '--backend', 'fex-d3dmetal', '--enabled', 'on'],
                    ['gptk-rtx-setting', '--backend', 'd3dmetal-gptk3', '--enabled', 'off'], ['gptk-dlss-setting', '--enabled', 'on'],
                    ['gptk-dlss-setting', '--enabled', 'off'], ['treatment-cache-setting', '--edition', 'preview', '--enabled', 'on'],
                    ['presence-setting', '--enabled', 'off'], ['achievements-setting', '--enabled', 'on']]
        path = self.data / 'default/launch-settings.json'
        for command in commands:
            with self.subTest(command=command):
                path.unlink(missing_ok=True)
                self.same_change(*command)
                self.settings(kept={'a': [1.50, None, 'é']}, graphicsBackend='dxmt', fexDLSS=True, gptkDLSS=True, treatmentCacheWorkaround={'release': True})
                self.same_change(*command)
        self.metadata(self.data / 'profiles' / PROFILE, {'id': PROFILE, 'name': 'Second'})
        self.same_change('--profile', PROFILE, 'display-setting', '--hidpi', 'off')
        for command in (['fex-metalfx-setting'], ['--profile', PROFILE[:-1] + '0', 'display-setting', '--hidpi', 'on']):
            with self.subTest(refused=command):
                self.same_change(*command, refused=True)
        path.write_text('{broken')
        self.same_change('display-setting', '--hidpi', 'on', refused=True)

    def test_launcher_wide_settings(self):
        self.same_change('runtime-compatibility', '--enabled', 'on')
        self.same_change('preview-compatibility', '--enabled', 'off')
        self.same_change('uwp-setting', '--enabled', 'off')
        write(self.data / 'launcher-settings.json', '{"runtimeCompatibilityRetry": 3}')
        self.same_change('runtime-compatibility', '--enabled', 'on', refused=True)
        write(self.data / 'launcher-settings.json', '{"other": 1}')
        self.use_backend()
        self.same_change('uwp-setting', '--enabled', 'on', refused=True)
        write(self.root / 'artifacts/uwp-build/x86_64-windows/twinapi.appcore.dll')
        self.same_change('uwp-setting', '--enabled', 'on')
        self.same_change('graphics-backend', '--backend', 'dxmt', refused=True)
        engine = self.root / 'artifacts/runtime/engines/blockintosh-wine-10.0-x86_64/lib/dxmt'
        for name in ('d3d11', 'dxgi', 'd3d10core', 'winemetal', 'd3d12', 'd3d12core'):
            write(engine / f'x86_64-windows/{name}.dll')
        write(engine / 'x86_64-unix/winemetal.so')
        self.same_change('graphics-backend', '--backend', 'dxmt')
        self.settings(graphicsBackend='fex-mullion')
        self.same_change('graphics-backend', '--backend', 'dxmt')

    def test_frame_pacing(self):
        self.same_change('graphics', '--vsync', 'off', '--fps', '60')
        first = write(self.games / 'minecraftpe/options.txt', 'a:é\r\ngfx_vsync:1\r\ngfx_max_framerate:60\r\ngfx_max_framerate_advanced:9\r\n')
        second = write(self.games.parent.parent.parent / '456/games/com.mojang/minecraftpe/options.txt', 'gfx_vsync:0\ngfx_max_framerate:0\n')
        self.same_change('graphics', '--vsync', 'on', '--fps', '120', '--edition', 'release')
        self.assertIn('gfx_max_framerate:0\r\n', first.read_bytes().decode())
        self.same_change('graphics', '--vsync', 'off', '--fps', '0', '--edition', 'preview')
        write(second, 'gfx_max_framerate:5\n')
        before = first.read_bytes()
        self.same_change('graphics', '--vsync', 'off', '--fps', '30', refused=True)
        self.assertEqual(first.read_bytes(), before)
        write(second, '')
        first.parent.chmod(0o500)   # the backup can't be written: nothing changes and Python says why
        self.addCleanup(first.parent.chmod, 0o700)
        self.assertIn('frame pacing', self.blood('graphics', '--vsync', 'off', '--fps', '30').stderr.decode())
        self.assertEqual(first.read_bytes(), before)

    def test_profile_changes(self):
        self.same_change('profile-create', '--name', '  Zoë 🎮 ')
        identifier = json.loads(self.blood('profile-create', '--name', 'New').stdout)['id']
        self.assertIn(identifier, self.python('profile-list').stdout.decode())
        self.same_change('--profile', identifier, 'profile-rename', '--name', 'Renamed')
        self.same_change('profile-rename', '--name', 'Default', refused=True)
        self.same_change('profile-create', '--name', 'x' * 41, refused=True)
        self.metadata(self.data / 'removed-profiles' / PROFILE, {'id': PROFILE, 'name': 'Back'})
        self.same_change('profile-recover', '--id', PROFILE)
        self.same_change('profile-recover', '--id', PROFILE, refused=True)

    def test_global_skins(self):
        store = self.data / 'global-skin-packs'
        self.same('global-skins-list')
        self.same_change('global-skins-setting', '--touch-lru', 'on')
        other = PROFILE[:-1] + 'f'
        for name, record in ((PROFILE, {'uuid': PROFILE, 'name': 'beta', 'version': '1.0', 'skins': 3, 'hasGeometry': True, 'editions': {'preview': False}, 'later': 1.50}),
                             (other, {'uuid': other, 'name': 'Alpha', 'enabled': False, 'importedAt': 5}), ('mismatched', {'uuid': other})):
            write(store / name / '.source.json', json.dumps(record))
            write(store / name / 'pack/manifest.json', '{}')
        write(store / other / 'pack/pack_icon.png')
        write(store / '.removed-x/pack/manifest.json')
        self.assertEqual([pack['name'] for pack in self.same('global-skins-list')['packs']], ['Alpha', 'beta'])
        self.same_change('global-skins-setting', '--pack', PROFILE.upper(), '--enabled', 'off', '--preview', 'on')
        self.same_change('global-skins-setting', '--pack', other, '--release', 'off', '--touch-lru', 'off')
        self.same_change('global-skins-setting', '--release', 'off', refused=True)
        self.same_change('global-skins-setting', '--pack', 'nonsense', '--release', 'off', refused=True)
        self.same_change('global-skins-remove', '--pack', PROFILE)
        self.same_change('global-skins-remove', '--pack', PROFILE, refused=True)

    def installed_build(self):
        game = self.data / 'games/release/1.21.0'
        write(game / 'Minecraft.Windows.exe')
        write(game / '.xodus-streaming.msixvc')
        write(game / 'AppxManifest.xml', '<Package xmlns="urn:x"><Identity Name="Microsoft.MinecraftUWP" Publisher="CN=x" Version="1.21.0.0"/></Package>')
        return game, self.data / 'default/enhancements' / hashlib.sha256(str(game).encode()).hexdigest()[:24]

    def test_enhancement_changes(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        self.assertTrue(json.loads(self.python('status').stdout)['installed'])
        self.same_change('enhancement-enable', *here, '--id', 'levilamina', '--enabled', 'off', refused=True)
        write(folder / 'levilamina/receipt.json', '{"version": "1.0"}')
        mods = folder / 'levilamina/payload/mods'
        write(mods / 'LeviLamina/manifest.json', '{}')
        self.same('enhancement-folder', *here)
        self.same_change('enhancement-enable', *here, '--id', 'levilamina', '--enabled', 'off')
        self.same_change('enhancement-enable', *here, '--id', 'levilamina', '--enabled', 'on')
        self.same_change('enhancement-enable', *here, '--id', 'levilamina', '--enabled', 'on')
        write(mods / 'Some Mod/manifest.json', '{}')
        write(mods / 'Other/deep/file')
        write(folder / 'levilamina/library.json', json.dumps({'Other': {'id': 'x'}, 'Kept': {'id': 1.50}}))
        self.same_change('enhancement-mod-remove', *here, '--folder', 'Some Mod')
        self.same_change('enhancement-mod-remove', *here, '--folder', 'Other')
        for name in ('LeviLamina', 'Missing', '../mods', 'Other/deep'):
            with self.subTest(refused=name):
                self.same_change('enhancement-mod-remove', *here, '--folder', name, refused=True)
        self.same_change('enhancement-enable', '--game-dir', str(self.top), '--id', 'levilamina', '--enabled', 'on', refused=True)
        write(self.prefix / '.blockintosh-enhancements/older/x')
        self.assertIn('enhancements to move', self.blood('enhancement-enable', *here, '--id', 'levilamina', '--enabled', 'off').stderr.decode())

    def test_one_mod_loader_at_a_time(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        self.same_change('enhancement-enable', *here, '--id', 'flarial', '--enabled', 'on', refused=True)
        write(folder / 'levilamina/receipt.json', '{"version": "1.0", "gameVersion": "1.21.0"}')
        write(folder / 'flarial/receipt.json', json.dumps({'version': '3', 'sequence': 3, 'gameVersion': '1.21.0', 'madeFor': '1.21.0x'}))
        for loader, state in (('flarial', 'on'), ('levilamina', 'on'), ('levilamina', 'on'), ('levilamina', 'off'), ('flarial', 'on'), ('flarial', 'off')):
            with self.subTest(loader=loader, state=state):
                self.same_change('enhancement-enable', *here, '--id', loader, '--enabled', state)
                self.same('enhancements-status', *here)
        self.same_change('enhancement-enable', *here, '--id', 'levilamina', '--enabled', 'on')
        self.same_change('enhancement-enable', *here, '--id', 'flarial', '--enabled', 'on')
        self.assertTrue((folder / 'levilamina/disabled').is_file())
        self.assertFalse((folder / 'flarial/disabled').exists())
        self.same_change('enhancement-remove', *here, '--id', 'flarial')
        self.assertFalse((folder / 'flarial').exists())

    def test_flarial_on_the_enhancements_page(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        for release in (None, {'sequence': 4, 'sha256': 'a' * 64}, {'sequence': 3, 'sha256': 'a' * 64}, {'sequence': '4', 'sha256': 'a'}, {'sequence': 4}, 'x'):
            for receipt in (None, {'version': '3', 'sequence': 3, 'gameVersion': '1.21.0', 'madeFor': '1.21.0x'}, {'version': '3', 'gameVersion': '1.20.0'}):
                with self.subTest(release=release, receipt=receipt):
                    if release is not None:
                        write(self.data / 'flarial-release.json', json.dumps({'fetched': 1, 'release': release}))
                    if receipt is None:
                        (folder / 'flarial/receipt.json').unlink(missing_ok=True)
                    else:
                        write(folder / 'flarial/receipt.json', json.dumps(receipt))
                    self.same('enhancements-status', *here)
        write(self.data / 'flarial-release.json', json.dumps({'release': {'sequence': 9, 'sha256': 'a'}}))
        self.assertTrue(self.same('enhancements-status', *here)['items'][3]['updateAvailable'])

    def test_markclient_beside_the_other_loaders(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        self.same_change('enhancement-enable', *here, '--id', 'markclient', '--enabled', 'on', refused=True)
        for loader in ('levilamina', 'flarial', 'markclient'):
            write(folder / loader / 'receipt.json', '{"version": "1.4.2", "gameVersion": "1.21.0", "packageVersion": "1.21.0.0"}')
        self.same_change('enhancement-enable', *here, '--id', 'markclient', '--enabled', 'on')
        self.assertFalse((folder / 'markclient/disabled').exists())
        self.assertTrue((folder / 'levilamina/disabled').is_file() and (folder / 'flarial/disabled').is_file())
        # Rosetta waits for a Wine patch
        for runtime, can in (('metalsharp-fex', True), ('mcsoda-x64', False)):
            row = self.same('--runtime', runtime, 'enhancements-status', *here)['items'][4]
            self.assertEqual((row['id'], row['installed'], row['canInstall'], row['detail'] is None), ('markclient', True, can, can))
        self.same_change('enhancement-enable', *here, '--id', 'flarial', '--enabled', 'on')
        self.assertTrue((folder / 'markclient/disabled').is_file())
        # its program goes from every Wine folder of the profile, once no other build uses it; its data stays
        local = 'drive_c/users/crossover/AppData/Local'
        programs = []
        for runtime in ('metalsharp-fex', 'mcsoda-x64'):
            wine = self.data / 'default/prefixes' / runtime / local
            programs.append(write(wine / 'Programs/MarkClient/markclient-launcher.exe'))
            write(wine / 'Programs/MarkClient/resources/a.dll')
            write(wine / 'Programs/Other/other.exe')
            write(wine / 'MarkClient/launcher.json', '{}')
        other = folder.parent / ('0' * 24) / 'markclient/receipt.json'
        write(other, '{"gameVersion": "1.20.0"}')
        self.assertNotIn('from this profile', self.same_change('enhancement-remove', *here, '--id', 'markclient'))
        self.assertTrue(all(path.is_file() for path in programs) and not (folder / 'markclient').exists())
        other.unlink()
        write(folder / 'markclient/receipt.json', '{"version": "1.4.2", "gameVersion": "1.21.0"}')
        self.assertIn('from this profile', self.same_change('enhancement-remove', *here, '--id', 'markclient'))
        self.assertFalse(any(path.parent.exists() for path in programs))
        for runtime in ('metalsharp-fex', 'mcsoda-x64'):
            wine = self.data / 'default/prefixes' / runtime / local
            self.assertTrue((wine / 'MarkClient/launcher.json').is_file() and (wine / 'Programs/Other/other.exe').is_file())
        # a linked folder is Python's to look into, and nothing is taken first
        write(folder / 'markclient/receipt.json', '{"version": "1.4.2", "gameVersion": "1.21.0"}')
        outside = write(self.top / 'outside/markclient-launcher.exe')
        (wine / 'Programs/MarkClient').symlink_to(outside.parent)
        self.assertEqual(self.blood('enhancement-remove', *here, '--id', 'markclient').returncode, 3)
        self.assertTrue((folder / 'markclient/receipt.json').is_file() and outside.is_file())

    def test_dll_injection_settings(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        self.same_change('enhancement-dll-setting', *here, '--enabled', 'on')
        for name in ('a.dll', 'b c.dll'):
            write(folder / 'dll-injection/dlls' / name)
        write(folder / 'dll-injection/settings.json', json.dumps({'enabled': 1, 'delaySeconds': 7, 'other': 1, 'dlls': [
            {'file': 'a.dll', 'size': 1, 'sha256': 'x', 'source': {'client': 'latite', 'version': '2', 'n': 1, 'supports': ['1', 2]}}, 'junk',
            {'file': 'b c.dll', 'enabled': False}, {'file': 'gone.dll'}]}))
        self.same_change('enhancement-dll-setting', *here, '--dll', 'b c.dll', '--dll-enabled', 'on')
        self.same_change('enhancement-dll-setting', *here, '--delay', '30', '--directx11', 'on', '--enabled', 'off')
        self.same_change('enhancement-dll-remove', *here, '--dll', 'a.dll')
        self.same_change('enhancement-dll-remove', *here, '--dll', 'a.dll', refused=True)
        self.same_change('enhancement-dll-setting', *here, refused=True)
        self.same_change('enhancement-dll-setting', *here, '--dll', 'gone.dll', '--dll-enabled', 'on', refused=True)

    def test_arke_settings(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        renderers = (('metalsharp-fex', 'fex-vkd3d'), ('metalsharp-fex', 'fex-mullion'), ('metalsharp-fex', 'fex-d3dmetal'),
                     ('mcsoda-x64', 'dxmt'), ('mcsoda-x64', 'd3dmetal'), ('mcsoda-x64', 'd3dmetal-gptk3'))
        self.same('arke-detected', *here)
        self.same_change('arke-prepare', *here, '--graphics-backend', 'dxmt')
        self.assertFalse(self.same('arke-settings-warning')['required'])
        write(folder / 'levilamina/receipt.json', '{"version": "1.0"}')
        write(folder / 'levilamina/payload/mods/arke/arke.dll')
        self.assertTrue(self.same('arke-detected', *here)['detected'])
        self.assertTrue(self.same('arke-settings-warning')['required'])
        for saved in ({}, {'automaticDefaults': True}, {'arkeSettingsCustomized': True},
                      {'fexRayTracing': True, 'fexDLSS': True, 'mullionMetalFXScale': '2', 'gptkDLSS': True, 'gptk3RayTracing': False, 'metal3Fallback': False}):
            for engine, backend in renderers:
                with self.subTest(saved=saved, backend=backend):
                    self.settings(**saved)
                    # Blood reads the settings Python has already brought up to date
                    self.python('status')
                    self.same_change('--runtime', engine, 'arke-prepare', *here, '--graphics-backend', backend)
                    self.same_change('--runtime', engine, 'arke-prepare', *here, '--graphics-backend', backend)
        # the notice, seen once
        self.settings()
        self.python('status')
        notice = json.loads(self.same_change('arke-prepare', *here, '--graphics-backend', 'dxmt'))['notice']['id']
        self.same_change('arke-settings-ack', '--graphics-backend', 'dxmt', '--notice', 'another', refused=True)
        self.same_change('arke-settings-ack', '--graphics-backend', 'd3dmetal', '--notice', notice, refused=True)
        self.same_change('arke-settings-ack', '--graphics-backend', 'dxmt', '--notice', notice)
        self.assertIsNone(json.loads(self.same_change('arke-prepare', *here, '--graphics-backend', 'dxmt'))['notice'])
        # the launcher's own older preset is corrected, a player's choice is not
        for sharpness in ('0', '25'):
            self.settings(mullionRayTracing=True, mullionMetalFXScale='1.75', mullionMetalFXSharpness=sharpness,
                          arkeSettingsNotices={'mullion': {'id': 'old', 'acknowledged': True}, 'fex': {'id': 'kept'}})
            self.python('status')
            self.same_change('arke-prepare', *here, '--graphics-backend', 'dxmt')
        self.same_change('arke-settings-warning', '--acknowledge')
        self.assertFalse(self.same('arke-settings-warning')['required'])
        self.same_change('arke-prepare', '--game-dir', str(self.top), '--graphics-backend', 'dxmt', refused=True)
        self.same_change('arke-prepare', *here, '--graphics-backend', 'fex-vkd3d', refused=True)
        write(folder / 'levilamina/disabled')
        self.assertFalse(self.same('arke-detected', *here)['detected'])
        write(game / 'mods/arke/arke.dll')
        self.assertTrue(self.same('arke-detected', *here)['detected'])

    def test_enhancements_page(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        self.assertIsNotNone(self.same('enhancements-status', *here)['items'][0]['requiresGame'])
        index = {'schema': 1, 'fetched': 9e9, 'releases': [
            {'version': version, 'gameVersion': made, 'prerelease': early, 'asset': asset} for version, made, early, asset in (
                ('26.3.0', '1.26.70', False, {'name': 'a'}), ('1.9.0-rc.1', '1.21.0', True, {'name': 'a'}), ('1.8.0', '1.21.0', False, {'name': 'a', 'available': False}),
                ('1.7.2', '1.21.0', False, {'name': 'a'}), ('1.7.1', '1.21.0', False, None), ('1.6.0', '1.21', False, {'name': 'a'}))]}
        write(self.data / 'levilamina-index.json', json.dumps(index))
        self.assertEqual(self.same('enhancements-status', *here)['items'][0]['recommended'], '1.7.2')
        # another build has it
        write(folder.parent / 'other/levilamina/receipt.json', json.dumps({'version': '1', 'gameVersion': '1.20.0'}))
        write(folder.parent / 'other/betterrtx/receipt.json', json.dumps({'gameVersion': 3}))
        self.same('enhancements-status', *here)
        for receipt in ({'version': '1.7.1', 'gameVersion': '1.21.0', 'loaderGameVersion': '1.21.0'}, {'version': '1.7.2', 'gameVersion': '1.20.0'},
                        {'version': '1.7.10', 'packageVersion': '1.21.0.0'}, {'version': '1.7.2-rc.1', 'packageVersion': '1.2.0.0'}, {}):
            with self.subTest(receipt=receipt):
                write(folder / 'levilamina/receipt.json', json.dumps(receipt))
                self.same('enhancements-status', *here)
        write(folder / 'levilamina/receipt.json', json.dumps({'version': '1.7.1', 'gameVersion': '1.21.0'}))
        write(folder / 'betterrtx/receipt.json', json.dumps({'version': '1.4', 'preset': 'Default §', 'gameVersion': '1.21.0'}))
        write(folder / 'betterrtx/disabled')
        # mods, from the library and not
        mods = folder / 'levilamina/payload/mods'
        write(mods / 'LeviLamina/manifest.json', '{}')
        write(mods / 'Alpha/manifest.json', '\ufeff' + json.dumps({'name': 'Alpha mod', 'entry': 'a.dll', 'type': 'native', 'version': '1.2.0'}))
        write(mods / 'beta/manifest.json', json.dumps({'name': 'Beta', 'entry': 'b.dll'}))
        write(mods / 'gamma/file')
        write(folder / 'levilamina/library.json', json.dumps({'Alpha': {'id': 'a/alpha', 'version': '1.2.0', 'leviLamina': '1.7.*'}, 'beta': {'id': 'b', 'leviLamina': '>=1.8'}, 'gamma': 1}))
        # packs, worlds and tuning
        header = {'name': '§lVivid§r RTX', 'uuid': 'ABCDEF00-0000-4000-8000-000000000001', 'version': [1, 2, 3]}
        self.pack('vivid', {'header': header, 'capabilities': ['raytraced']})
        self.pack('plain', {'header': {'name': 'Plain', 'uuid': 'p'}, 'capabilities': ['script_eval']})
        self.pack('behave', {'header': {'name': 'B', 'uuid': 'b'}}, kind='behavior_packs')
        first, second = self.world('one', 'First · world'), self.world('two', 'Second')
        self.pack('carried', {'header': {'uuid': 'c1'}, 'capabilities': ['pbr']}, root=first)
        self.pack('shown', {'header': {'name': 'Shown', 'uuid': 'C2'}, 'capabilities': ['raytraced', 'pbr']}, root=second)
        self.pack('broken', '{', root=second)
        write(first / 'world_resource_packs.json', json.dumps([{'pack_id': header['uuid'].lower()}, 'junk', {}]))
        write(second / 'world_resource_packs.json', json.dumps([{'pack_id': 'c2'}, {'pack_id': 'p'}]))
        write(second / 'world_icon.jpeg')
        tuner = folder.parent / 'pack-tuner'
        write(tuner / 'receipt.json', '{"version": "1"}')
        pack = str(self.games / 'resource_packs/vivid')
        write(tuner / 'backups/x/pack.json', json.dumps({'id': pack, 'tuning': {'fog': 2, 'emissivity': 1.25, 'applied': 1790000000.5}}))
        write(tuner / 'backups/y/pack.json', json.dumps({'id': 'gone'}))
        ids = {Path(world['path']).name: world['id'] for world in self.same('content-status')['worlds']}
        one, two = ids['one'], ids['two']
        write(folder / 'levilamina/sessions.json', json.dumps([
            {'worlds': [one, 'missing'], 'mods': ['Alpha'], 'end': 10}, {'worlds': [two, one], 'mods': ['beta', 'Alpha'], 'end': 20.5}, {'worlds': [one]}]))
        write(folder / 'dll-injection/dlls/a.dll')
        write(folder / 'dll-injection/settings.json', json.dumps({'enabled': True, 'dlls': [{'file': 'a.dll', 'size': 1, 'sha256': 'x'}]}))
        page = self.same('enhancements-status', *here)
        self.assertEqual(len(page['rtxWorlds']), 2)
        self.assertEqual([mod['fitsLoader'] for mod in page['mods']], [True, False, None])
        self.assertEqual(sorted(world['sessions'] for world in page['moddedWorlds']), [1, 3])
        self.assertTrue(any(pack['tuning'] for pack in page['packs']))
        # with everything also active everywhere
        write(self.games / 'minecraftpe/global_resource_packs.json', json.dumps([{'pack_id': header['uuid']}]))
        self.same('enhancements-status', *here)
        preview = self.build('1.21.1', '1.21.1.0', 'Microsoft.MinecraftWindowsBeta', 'preview')
        self.same('enhancements-status', '--game-dir', str(preview))

    def test_runtime_check(self):
        for arguments in ((), ('--graphics-backend', 'd3dmetal-gptk3'), ('--graphics-backend', 'dxmt')):
            with self.subTest(arguments=arguments):
                expected = self.python('runtime-check', *arguments)
                actual = self.blood('runtime-check', *arguments, only='')
                self.assertEqual((actual.returncode, actual.stdout, actual.stderr), (expected.returncode, expected.stdout, expected.stderr))
        self.assertEqual(self.blood('runtime-check', '--graphics-backend', 'dxmt').returncode, 0)
        self.assertEqual(self.blood('--runtime', 'metalsharp-fex', 'runtime-check').returncode, 3)

    def profile(self, identifier=PROFILE, name='Friend', parent='profiles'):
        folder = self.data / parent / identifier
        self.metadata(folder, {'version': 1, 'id': identifier, 'name': name})
        write(folder / 'prefixes/mcsoda-x64/drive_c/world')
        write(self.data / 'backups' / identifier / 'World.mcworld')
        return folder

    def test_removing_and_deleting_profiles(self):
        other = '7c9e6679-7425-40de-944b-e07fc1f90ae7'
        here = ('--profile', PROFILE)
        self.profile()
        self.same_change(*here, 'profile-remove')
        self.same_change(*here, 'profile-delete', refused=True)
        self.same_change(*here, 'profile-delete', '--removed')
        self.assertFalse((self.data / 'removed-profiles' / PROFILE).exists() or (self.data / 'backups' / PROFILE).exists())
        self.same_change(*here, 'profile-delete', '--removed', refused=True)
        self.same_change('profile-remove', refused=True)
        self.same_change('profile-delete', refused=True)
        # with accounts
        selection = {'version': 1, 'accounts': [{'id': other, 'storeScope': 'default'}], 'selected': other, 'profiles': {PROFILE: other, other: 'offline'},
                     'removed': [], 'storeProfiles': {PROFILE: other}, 'storeGlobal': None, 'kept': 1.50}
        for value in (selection, {key: selection[key] for key in ('version', 'accounts', 'selected', 'profiles')}):
            self.profile()
            write(self.data / 'account-selection.json', json.dumps(value))
            self.same_change(*here, 'profile-delete')
        self.profile()
        for damage in ({'version': 2}, {'selected': 'x'}, {'accounts': [{'id': other}]}, {'profiles': {'x': 'offline'}}, {'storeProfiles': {other: 'inherit'}}):
            with self.subTest(damage=damage):
                write(self.data / 'account-selection.json', json.dumps({**selection, **damage}))
                self.same_change(*here, 'profile-remove', refused=True)
                self.same_change(*here, 'profile-delete', refused=True)
        write(self.data / 'account-selection.json', json.dumps(selection))
        self.profile(parent='removed-profiles')
        self.same_change(*here, 'profile-remove', refused=True)
        shutil.rmtree(self.data / 'removed-profiles')
        # Python's: a sign-in to list, and a prefix whose registry may hold one
        write(self.data / 'accounts' / PROFILE / 'account.json', '{}')
        self.assertIn('sign-in', self.blood(*here, 'profile-remove').stderr.decode())
        shutil.rmtree(self.data / 'accounts')
        write(self.data / 'profiles' / PROFILE / 'prefixes/metalsharp-fex/system.reg')
        before = self.everything()[0]
        for command in ('profile-remove', 'profile-delete'):
            self.assertIn('registry', self.blood(*here, command).stderr.decode())
        self.assertEqual(self.everything()[0], before)

    def test_deleting_a_build(self):
        game, folder = self.installed_build()
        write(folder / 'levilamina/receipt.json', '{}')
        write(game / 'data/deep/.hidden', 'four')
        (game / 'data/link').symlink_to(self.top)
        write(game.with_name('.deleting-1.21.0') / 'left')
        self.build('1.20.0', '1.20.0.0')
        answer = json.loads(self.same_change('delete-build', '--game-dir', str(game)))
        self.assertGreater(answer['freedBytes'], 4)
        self.assertTrue(self.top.is_dir() and folder.is_dir() and not game.exists())
        self.same_change('delete-build', '--game-dir', str(game), refused=True)
        self.same_change('delete-build', '--game-dir', str(self.top), refused=True)
        # a file that can't be deleted: the build is out of the library, and Python says where it is
        game, _ = self.installed_build()
        locked = write(game / 'locked/file').parent
        locked.chmod(0o555)
        self.addCleanup(lambda: [folder.chmod(0o755) for folder in self.data.rglob('locked')])
        failed = self.blood('delete-build', '--game-dir', str(game), only='')
        self.assertEqual(failed.returncode, 1)
        self.assertIn('could not be removed', failed.stderr.decode())
        self.assertTrue((game.parent / '.deleting-1.21.0/locked/file').is_file() and not game.exists())

    def servers(self):
        """Stand-ins for both runtimes' wineserver, which only log. -k says whether something ran in the prefix."""
        self.use_backend()
        for name in ('x86_64', 'arm64'):
            server = write(self.root / f'artifacts/runtime/engines/blockintosh-wine-10.0-{name}/bin/wineserver',
                           '#!/bin/sh\necho "' + name + ' $@ $WINEPREFIX $WINEDEBUG $KEPT" >> "$BOM_DATA_DIR/server.log"\n'
                           '[ "$1" = -w ] || [ -f "$WINEPREFIX/session" ]\n')
            server.chmod(0o755)
        self.env.update(KEPT='yes', WINEPREFIX='/elsewhere', WINEDEBUG='+all')

    def test_stopping_the_game(self):
        self.servers()
        self.same_change('stop-game')
        for engine in ('mcsoda-x64', 'metalsharp-fex', 'gamehub-10'):
            write(self.data / 'default/prefixes' / engine / 'system.reg')
        self.assertEqual(json.loads(self.same_change('stop-game')), {'stopped': []})
        write(self.prefix / 'session')
        self.assertEqual(json.loads(self.same_change('stop-game')), {'stopped': ['mcsoda-x64']})
        self.assertIn('x86_64 -k ' + str(self.prefix) + ' -all yes\n', (self.data / 'server.log').read_text())
        write(self.data / 'default/prefixes/metalsharp-fex/session')
        self.assertEqual(len(json.loads(self.same_change('stop-game'))['stopped']), 2)
        self.profile()
        self.same_change('--profile', PROFILE, 'stop-game')

    def test_stopping_dungeons(self):
        self.servers()
        self.same_change('dungeons-stop', '--game', 'dungeons')
        for path in ('rosetta/dungeons/default', 'rosetta/dungeons/other', 'fex/dungeons/default', 'fex/legends/default'):
            write(self.data / 'dungeons/prefixes' / path / 'system.reg')
        write(self.data / 'dungeons/prefixes/rosetta/dungeons/other/session')
        write(self.data / 'dungeons/prefixes/fex/legends/default/session')
        self.assertEqual(json.loads(self.same_change('dungeons-stop', '--game', 'dungeons')), {'stopped': ['rosetta/other']})
        self.assertEqual(json.loads(self.same_change('dungeons-stop', '--game', 'legends')), {'stopped': ['fex/default']})
        self.own_steam()
        self.same_change('dungeons-status')
        write(self.data / 'steam/prefix/system.reg')
        self.same_change('dungeons-stop', '--game', 'dungeons')
        write(self.data / 'steam/prefix/session')
        self.assertEqual(json.loads(self.same_change('dungeons-stop', '--game', 'dungeons'))['stopped'][0], 'steam')

    def test_steam_status(self):
        self.servers()
        self.same_change('steam-status')
        self.own_steam()
        prefix = self.data / 'steam/prefix'
        write(prefix / 'system.reg')
        self.assertTrue(json.loads(self.same_change('steam-status', '--game', 'legends'))['needsUpdate'])
        runtime = self.root / 'artifacts/runtime/engines/blockintosh-wine-10.0-x86_64'
        write(prefix / '.blockintosh-steam-runtime', str(runtime / 'bin/wine'))
        write(prefix / '.blockintosh-steam-lane', 'rosetta\n')
        self.assertFalse(json.loads(self.same_change('steam-status'))['needsUpdate'])
        self.assertTrue(json.loads(self.same_change('--runtime', 'metalsharp-fex', 'steam-status', '--graphics-backend', 'fex-vkd3d'))['needsUpdate'])
        write(runtime / '.blockintosh-runtime.json', '{"a": 1}\n')
        self.assertTrue(json.loads(self.same_change('steam-status'))['needsUpdate'])
        write(prefix / '.blockintosh-steam-runtime', '{"a": 1}\n')
        write(prefix / '.blockintosh-steam-lane', 'other')
        self.assertFalse(json.loads(self.same_change('steam-status'))['needsUpdate'])
        for client in (self.top / 'Steam/steam.exe', prefix / 'drive_c/Program Files (x86)/Steam/Steam.exe'):
            write(client)
            write(self.data / 'dungeons/locations.json', json.dumps({'steamClient': str(client)}))
            self.same_change('steam-status')
        (self.top / 'Steam/steam.exe').unlink()
        write(self.data / 'dungeons/locations.json', json.dumps({'steamClient': str(self.top / 'Steam/steam.exe')}))
        self.same_change('steam-status')

    def test_dungeons_mods(self):
        mods = self.data / 'dungeons/mods'
        for game in ('dungeons', 'dungeons2'):
            self.same_change('dungeons-mods-installed', '--game', game)
        write(mods / 'dungeons/curseforge-12-3/.bom-source.json', json.dumps({
            'provider': 'curseforge', 'project': 12, 'file': 3, 'name': 'Fancy “mod”', 'version': None, 'files': ['a.pak', 'deep/b.pak', 'gone.pak', 4], 'installedAt': '2026-01-01T00:00:00', 'extra': 1}))
        write(mods / 'dungeons/curseforge-12-3/a.pak', 'abc')
        write(mods / 'dungeons/curseforge-12-3/deep/b.pak', 'de')
        write(mods / 'dungeons/local-x/.bom-source.json', '{"files": null}')
        write(mods / 'dungeons/local-y/.bom-source.json', '{')
        write(mods / 'dungeons/other-x/.bom-source.json', '{}')
        (mods / 'dungeons/local-link').symlink_to(mods / 'dungeons/local-x')
        listed = json.loads(self.same_change('dungeons-mods-installed', '--game', 'dungeons'))['mods']
        self.assertEqual([(mod['name'], mod['size'], mod['complete']) for mod in listed], [('Fancy “mod”', 5, False), ('local-x', 0, True)])
        self.same_change('dungeons-mods-remove', '--game', 'dungeons', '--mod', 'curseforge-12-3')
        self.assertEqual(len(list((mods / '.removed').iterdir())), 1)
        for name in ('curseforge-12-3', 'local-y', 'local-link', '../dungeons'):
            self.same_change('dungeons-mods-remove', '--game', 'dungeons', '--mod', name, refused=True)
        self.same_change('dungeons-mods-remove', '--game', 'dungeons', '--mod', 'local-x')
        # the game's own mods, and Dungeons II's, are described by Python
        game = self.top / 'game'
        write(game / 'Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe')
        self.same_change('dungeons-locate', '--game', 'dungeons', '--folder', str(game))
        self.same_change('dungeons-mods-installed', '--game', 'dungeons')
        write(game / 'Dungeons/Content/Paks/~mods/Own.pak')
        self.assertIn("game's own folder", self.blood('dungeons-mods-installed', '--game', 'dungeons').stderr.decode())
        write(mods / 'dungeons2/nexus-1-2/.bom-source.json', '{}')
        self.assertEqual(self.blood('dungeons-mods-installed', '--game', 'dungeons2').returncode, 3)

    def dll(self, name, machine=0x8664, flags=0x2022, size=200):
        data = bytearray(size)
        data[:2], data[0x3c:0x40] = b'MZ', (0x80).to_bytes(4, 'little')
        data[0x80:0x84], data[0x84:0x86], data[0x96:0x98] = b'PE\0\0', machine.to_bytes(2, 'little'), flags.to_bytes(2, 'little')
        return write(self.top / 'downloads' / name, bytes(data))

    def test_adding_dlls_and_removing_enhancements(self):
        game, folder = self.installed_build()
        here = ('--game-dir', str(game))
        for name in ('Client.DLL', 'Ünïcode (1) client.dll', 'two..dll', '%%.dll', 'x' * 100 + '.dll'):
            with self.subTest(name=name):
                self.same_change('enhancement-dll-add', *here, '--source', str(self.dll(name)))
        self.same_change('enhancement-dll-setting', *here, '--dll', 'Client.dll', '--dll-enabled', 'off', '--enabled', 'off')
        self.same_change('enhancement-dll-add', *here, '--source', str(self.dll('Client.dll', size=300_000)))
        (self.top / 'downloads/link.dll').symlink_to(self.top / 'downloads/Client.DLL')
        for source in (self.dll('arm.dll', machine=0xaa64), self.dll('old.dll', machine=0x14c), self.dll('program.dll', flags=0x22), self.dll('name.txt'),
                       write(self.top / 'downloads/short.dll', b'MZ'), self.top / 'downloads/link.dll', self.top / 'downloads/gone.dll'):
            with self.subTest(refused=source.name):
                self.same_change('enhancement-dll-add', *here, '--source', str(source), refused=True)
        for kind in ('betterrtx', 'levilamina'):
            self.same_change('enhancement-remove', *here, '--id', kind)
            write(folder / kind / 'receipt.json', '{}')
            write(folder / kind / 'payload/mods/LeviLamina/x')
            self.same_change('enhancement-remove', *here, '--id', kind)
            self.assertFalse((folder / kind).exists())
        for extra in ('payload/mods/Mine/deep/file', 'config/a/b.json', 'payload/mods/loose.txt'):
            with self.subTest(extra=extra):
                write(folder / 'levilamina/receipt.json', '{}')
                write(folder / 'levilamina' / extra)
                self.same_change('enhancement-remove', *here, '--id', 'levilamina')
        self.assertEqual(len(list((self.prefix / '.blockintosh-enhancement-backups').iterdir())), 3)
        self.assertEqual(self.blood('enhancement-remove', *here, '--id', 'vanillartx-tuner').returncode, 3)

    def test_clearing_caches(self):
        # never shaders: those are the Mac's own, wherever this test's data is
        self.assertIn('shader', self.blood('cache-clear', '--kind', 'shaders').stderr.decode())
        self.fill()
        for kind in ('downloads', 'launcher', 'logs', 'treatment-backups'):
            with self.subTest(kind=kind):
                self.assertIn('Cleared ' + kind, self.same_change('cache-clear', '--kind', kind))
                self.same_change('cache-clear', '--kind', kind)

    def test_clearing_treatment_caches(self):
        command = ('clear-treatment-cache', '--edition', 'release')
        self.same_change(*command)
        for _ in range(5):
            for name in ('Flighting', 'treatments'):
                write(self.games.parents[3] / name / 'deep/file')
            self.assertIn('Backed up', self.same_change(*command))
        self.assertEqual(len(list((self.data / 'backups/treatment-cache/default/release').iterdir())), 3)
        self.assertFalse((self.games.parents[3] / 'treatments').exists())
        (self.games.parents[3] / 'treatments').symlink_to(self.top)
        self.same_change(*command, refused=True)

    def test_removing_a_pack(self):
        self.fill()
        packs = json.loads(self.python('content-status').stdout)['packs']
        self.assertTrue(packs)
        for pack in packs:
            with self.subTest(pack=pack['id']):
                if Path(pack['path']).is_symlink():
                    self.same_change('remove-pack', '--pack', pack['id'], '--edition', pack['edition'], refused=True)
                    continue
                self.assertIn('Recovery files', self.same_change('remove-pack', '--pack', pack['id'], '--edition', pack['edition']))
                shutil.rmtree(self.prefix / '.removed-packs')   # this test's own: every recovery folder compares under one name
        self.same_change('remove-pack', '--pack', 'missing', '--edition', 'release', refused=True)

    def test_dungeons_locations(self):
        self.same_change('dungeons-status')
        config = '<Game configVersion="1"><Identity Name="%s" Publisher="CN=x" Version="1.0.0.0"/><ExecutableList><Executable Name="%s" Id="Game"/></ExecutableList></Game>'
        dungeons = self.top / 'library/steamapps/common/MinecraftDungeons'
        write(dungeons / 'Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe')
        write(dungeons / 'Engine/Binaries/ThirdParty/Steamworks/Steamv147/Win64/steam_api64.dll')
        write(dungeons.parents[1] / 'appmanifest_5.acf', '"AppState"\n{\n\t"appid"\t\t"555"\n\t"installdir"\t\t"minecraftdungeons"\n}\n')
        second = self.top / 'two'
        write(second / 'Dungeons/Binaries/WinGDK/Dungeons-WinGDK-Shipping.exe')
        write(second / 'MicrosoftGame.config', config % ('Microsoft.MinecraftDungeons2', 'x.exe'))
        write(second / '.xodus-streaming.msixvc')
        legends = self.top / 'legends'
        write(legends / 'bin/Legends.exe')
        write(legends / 'MicrosoftGame.config', config % ('Microsoft.BadgerWin10', 'bin\\Legends.exe'))
        write(self.data / 'dungeons/downloads.json', json.dumps({'dungeons2': {'method': 'store', 'path': str(second)}}))
        self.same_change('dungeons-locate', '--game', 'dungeons', '--folder', str(dungeons / 'Dungeons/Binaries/Win64'))
        self.same_change('dungeons-locate', '--game', 'dungeons2', '--folder', str(second / 'Dungeons/Binaries/WinGDK/Dungeons-WinGDK-Shipping.exe'))
        self.same_change('dungeons-locate', '--game', 'legends', '--folder', str(legends))
        self.same_change('dungeons-locate', '--game', 'legends', '--folder', str(second), refused=True)
        self.same_change('dungeons-locate', '--game', 'legends', '--folder', str(self.top / 'nowhere'), refused=True)
        self.assertEqual(json.loads(self.same_change('dungeons-status'))['dungeons']['steamAppId'], '555')
        write(self.top / 'Steam/Steam.exe')
        self.same_change('dungeons-steam', '--folder', str(self.top / 'Steam'))
        self.same_change('dungeons-steam', '--folder', str(self.top / 'two'), refused=True)
        self.same_change('dungeons-forget', '--game', 'dungeons2')
        self.same_change('dungeons-forget', '--game', 'dungeons2')
        shutil.rmtree(legends)
        self.assertTrue(json.loads(self.same_change('dungeons-status'))['legends']['missing'])

    def own_steam(self):
        """Blockintosh's own Steam with Dungeons installed and Legends downloading."""
        drive = self.data / 'steam/prefix/drive_c'
        steam = drive / 'Program Files (x86)/Steam'
        write(steam / 'Steam.exe')
        write(steam / 'steamapps/libraryfolders.vdf', '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"C:\\\\Program Files (x86)\\\\Steam"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"C:\\\\Games"\n\t}\n}\n')
        for flags, app, name in (('4', '1672970', 'Dungeons'), ('1026', '1928870', 'Legends')):
            write(drive / 'Games/steamapps' / f'appmanifest_{app}.acf', f'"AppState"\n{{\n\t"appid"\t\t"{app}"\n\t"StateFlags"\t\t"{flags}"\n\t"installdir"\t\t"{name}"\n}}\n')
        folder = drive / 'Games/steamapps/common/Dungeons/Dungeons/Binaries/Win64'
        write(folder / 'Dungeons-Win64-Shipping.exe')
        write(folder / 'steam_api64.dll')
        return folder

    def test_dungeons_from_blockintoshs_own_steam(self):
        folder = self.own_steam()
        answer = json.loads(self.same_change('dungeons-status'))
        self.assertTrue(answer['dungeons']['ownSteam'])
        self.assertIsNone(answer['legends'])
        self.same_change('dungeons-forget', '--game', 'dungeons')
        self.assertIsNone(json.loads(self.same_change('dungeons-status'))['dungeons'])
        self.same_change('dungeons-locate', '--game', 'dungeons', '--folder', str(folder))

    def test_one_operation_at_a_time(self):
        with (self.data / 'operation.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn('another operation', self.blood('display-setting', '--hidpi', 'on').stderr.decode())
            self.assertIn('already running', self.blood('display-setting', '--hidpi', 'on', only='').stderr.decode())
        self.assertEqual(self.blood('display-setting', '--hidpi', 'on').returncode, 0)

    def test_game_session_blocks_changes(self):
        self.play(self.top / 'open')
        self.same_change('display-setting', '--hidpi', 'on', refused=True)

    def test_transition_list(self):
        self.same('transition-list')
        for name, value in (('a', {'reason': 'x', 'created': 5.25, 'files': {'f': '1'}}), ('b', {'created': 7}), ('c', {'reason': None}), ('d', '{')):
            write(self.data / 'transition-backups' / name / 'manifest.json', value if isinstance(value, str) else json.dumps(value))
        self.assertEqual([row['name'] for row in self.same('transition-list')], ['b', 'a', 'c'])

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
        for arguments in (['transition-restore', '--snapshot', 'none'], ['cache-status', '--nonsense'], ['--profile', PROFILE, 'content-status'], []):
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
