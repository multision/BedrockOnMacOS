"""Blood's `launch` (blood/launch.blood) does what scripts/launch-experiment.py does: from the same starting data it starts
the same programs with the same arguments, folder and whole environment, says the same, and leaves the same files. Wine,
Xodus and the game host are stand-ins that record how they were started. Skipped until the backend is built."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import unittest

import test_blood_backend as backend
from test_blood_backend import BINARY, PROFILE, write

ROOT = Path(__file__).resolve().parents[1]
VERSION = '10.0'
HOSTS = {'x86_64': ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app'), 'arm64': ('MinecraftFEXGameHost.app', 'MinecraftPreviewFEXGameHost.app')}
GPTK = 'share/metalsharp/runtime/'
RENDERERS = {
    'x86_64': [GPTK + 'd3dmetal-gptk4-beta4/' + name for name in (
        *('wine/x86_64-windows/' + dll for dll in ('d3d11.dll', 'd3d12.dll', 'd3d12core.dll', 'dxgi.dll', 'nvngx-on-metalfx.dll', 'nvapi64.dll', 'nvngx.dll')),
        *('wine/x86_64-unix/' + so for so in ('nvngx-on-metalfx.so', 'nvapi64.so', 'd3d12.so')),
        'external/libd3dshared.dylib', 'external/D3DMetal.framework/Versions/A/D3DMetal')] +
        [GPTK + 'd3dmetal-gptk3/' + name for name in (
        *('wine/x86_64-windows/' + dll for dll in ('d3d11.dll', 'd3d12.dll', 'dxgi.dll')), *('wine/x86_64-unix/' + so for so in ('d3d11.so', 'd3d12.so', 'dxgi.so')),
        'external/libd3dshared.dylib', 'external/D3DMetal.framework/Versions/A/D3DMetal',
        *('external/D3DMetal.framework/Versions/A/Resources/' + name for name in ('Info.plist', 'LICENSE', 'default.metallib', 'libdxcompiler.dylib',
                                                                                 'libdxccontainer.dylib', 'libdxilconv.dylib', 'libmetalirconverter.dylib')))] +
        ['lib/dxmt/x86_64-windows/' + dll for dll in ('d3d11.dll', 'dxgi.dll', 'd3d10core.dll', 'winemetal.dll', 'd3d12.dll', 'd3d12core.dll')] +
        ['lib/dxmt/x86_64-unix/winemetal.so', 'lib/libSDL2-2.0.0.dylib', 'lib/wine/x86_64-unix/ntdll.so'],
    'arm64': ['lib/mullion/aarch64-windows/' + dll for dll in ('d3d12.dll', 'dxgi.dll', 'winemetal.dll')] + ['lib/mullion/aarch64-unix/winemetal.so'] +
        [GPTK + 'd3dmetal-gptk4-beta4/' + name for name in (
        *('wine/aarch64-windows/' + dll for dll in ('d3d11.dll', 'd3d12.dll', 'd3d12core.dll', 'dxgi.dll', 'nvngx-on-metalfx.dll', 'nvapi64.dll')),
        *('wine/aarch64-unix/' + so for so in ('d3d12.so', 'nvngx-on-metalfx.so', 'nvapi64.so')),
        'external/libd3dshared.dylib', 'external/D3DMetal.framework/Versions/A/D3DMetal')] +
        ['lib/' + name for name in ('vkd3d-proton/x86_64-windows/d3d12.dll', 'vkd3d-proton/x86_64-windows/d3d12core.dll', 'dxvk/x86_64-windows/dxgi.dll',
                                    'dxvk/x86_64-windows/d3d11.dll', 'libvulkan.1.dylib', 'libMoltenVK.dylib', 'libSDL2-2.0.0.dylib')] +
        ['share/vulkan/icd.d/MoltenVK_icd.json', 'lib/wine/aarch64-unix/ntdll.so', 'lib/wine/aarch64-unix/winemac.so', 'lib/wine/aarch64-unix/wine',
         'lib/wine/aarch64-windows/libarm64ecfex.dll']}

# Wine, wineserver and Xodus: each notes how it was started, then does the little the launch needs of it.
STAND_IN = r'''#!/bin/sh
""":"
exec "%(python)s" -SE "$0" "$@"  # not on the first line: a path there can't have spaces
"""
import json, os, re, sys
top, prefix, name, args = %(top)r, os.environ.get('WINEPREFIX', ''), os.path.basename(sys.argv[0]), sys.argv[1:]
with open(top + '/started.jsonl', 'a') as log:
    log.write(json.dumps([name, args, os.getcwd(), dict(os.environ)]) + '\n')
plan = json.load(open(top + '/plan.json')) if os.path.exists(top + '/plan.json') else {}

def registry(name, entries):
    path, keys = prefix + '/' + name, {}
    if os.path.exists(path):
        key = None
        for line in open(path, encoding='utf-8'):
            line = line.rstrip('\n')
            if line.startswith('['):
                key = keys.setdefault(line[1:line.rindex(']')], {})
            elif line.startswith('"') and key is not None:
                value = re.match(r'"((?:\\.|[^"\\])*)"=', line)
                key[value[1]] = line
    for key, lines in entries.items():
        key = re.sub(r'(?i)^system\\\\currentcontrolset', lambda m: 'System\\\\ControlSet001', key)
        known = next((k for k in keys if k.lower() == key.lower()), key)
        keys.setdefault(known, {}).update({re.match(r'"((?:\\.|[^"\\])*)"=', line)[1]: line for line in lines})
    with open(path, 'w', encoding='utf-8') as out:
        out.write('WINE REGISTRY Version 2\n;; All keys relative to REGISTRY\\\\Machine\n\n#arch=win64\n')
        for key, values in keys.items():
            out.write('\n[' + key + '] 1700000000\n#time=1da00\n' + ''.join(line + '\n' for line in values.values()))

if name == 'wine' and args:
    failure = plan.get('fail', {}).get(args[0])
    if failure:
        sys.exit(failure)
    if args[0] == 'wineboot':
        system = prefix + '/drive_c/windows/system32'
        for folder in (system, prefix + '/drive_c/users/crossover/AppData/Roaming', prefix + '/drive_c/users/Public', prefix + '/dosdevices'):
            os.makedirs(folder, exist_ok=True)
        for dll in ('ntdll.dll', 'kernel32.dll', 'kernelbase.dll'):
            open(system + '/' + dll, 'wb').write(b'MZ')
        if not os.path.islink(prefix + '/dosdevices/c:'):
            os.symlink('../drive_c', prefix + '/dosdevices/c:')
        registry('system.reg', {'System\\\\Select': ['"Current"=dword:00000001']})
        registry('user.reg', {'Software\\\\Wine': ['"Version"="win10"']})
    elif args[0] == 'whoami.exe':
        print('"MAC\\crossover","S-1-5-21-1111-2222-3333-1000"')
    elif args[:2] == ['reg', 'import']:
        text = open(args[2][2:].replace('\\', '/'), encoding='utf-16', newline='').read()
        assert text.startswith('Windows Registry Editor Version 5.00\r\n\r\n')
        hives, key = {}, None
        for line in text.split('\r\n')[2:]:
            if line.startswith('['):
                hive, _, path = line[1:-1].partition('\\')
                key = hives.setdefault(hive, {}).setdefault(path.replace('\\', '\\\\'), [])
            elif line:
                key.append(line)
        for hive, entries in hives.items():
            registry('user.reg' if hive == 'HKEY_CURRENT_USER' else 'system.reg', entries)
elif name == 'wineserver':
    sys.exit(1 if args == ['-k'] and plan.get('idle') else 0)
elif name == 'xodus-cli':
    if args[0] == 'verify-install':
        print(json.dumps({'checkedFiles': 3, 'incompleteFiles': plan.get('incomplete', [])}))
    else:
        with open(os.environ['BOM_LAUNCH_EVENTS'], 'a') as events:
            events.write('{half a li\n')
            for event in plan.get('events', []):
                events.write(json.dumps({'attempt': os.environ['BOM_LAUNCH_ATTEMPT'], **event}) + '\n')
        if plan.get('signal'):
            os.kill(os.getpid(), plan['signal'])
        sys.exit(plan.get('exit', 0))
'''


@unittest.skipUnless(BINARY.is_file(), 'the Blood backend is not built')
class BloodLaunchTests(unittest.TestCase):
    maxDiff = None
    use_backend, run_with, everything, python = (vars(backend.BloodBackendTests)[name] for name in ('use_backend', 'run_with', 'everything', 'python'))
    build, metadata, world = (vars(backend.BloodBackendTests)[name] for name in ('build', 'metadata', 'world'))

    def setUp(self):
        backend.BloodBackendTests.setUp(self)
        for name in list(self.env):
            if name.startswith(('BOM_', 'SDL_', 'DYLD_', 'WINE', 'D3DM', 'MTL_', 'MULLION', 'GST_')) and name not in ('BOM_DATA_DIR', 'BOM_PYTHON', 'BOM_BACKEND_ROOT'):
                del self.env[name]
        self.env.update(LANG='en_US.UTF-8', TMPDIR=str(self.top))
        self.use_backend()
        lock = json.loads((self.root / 'sources.lock.json').read_text())
        self.artifacts = self.root / 'artifacts'
        for engine in ('x86_64', 'arm64'):
            runtime = self.artifacts / 'runtime/engines' / ('blockintosh-wine-' + VERSION + '-' + engine)
            # as installed: a folder of links into the signed app
            app = 'Blockintosh Wine' + (' x86_64' if engine == 'x86_64' else '') + '.app'
            for name in ('bin', 'lib', 'share'):
                (runtime / app / 'Contents' / name).mkdir(parents=True)
                os.symlink(app + '/Contents/' + name, runtime / name)
            for name in RENDERERS[engine]:
                write(runtime / name, engine + ' ' + name)
            self.stand_in(runtime / 'bin/wine')
            self.stand_in(runtime / 'bin/wineserver')
            unix = 'lib/wine/' + ('aarch64' if engine == 'arm64' else 'x86_64') + '-unix/'
            for bundle in HOSTS[engine]:
                self.host(self.artifacts / bundle, engine, runtime, unix + 'ntdll.so')
            if engine == 'x86_64':
                write(runtime / GPTK / 'd3dmetal-gptk3/external/D3DMetal.framework/Versions/A/Resources/version.plist',
                      '<?xml version="1.0"?>\n<plist version="1.0"><dict><key>CFBundleVersion</key><string>3.0</string></dict></plist>\n')
                continue
            digest = lambda name: hashlib.sha256((runtime / name).read_bytes()).hexdigest()
            expected = lock['metalsharp_blockintosh']
            record = write(runtime / '.blockintosh-runtime.json', json.dumps({
                **{key: expected[key] for key in ('integration', 'metalsharpVersion', 'wineCommit', 'architecture')},
                'graphicsSHA256': {name: digest(name) for name in RENDERERS[engine][:5]}, 'coreSHA256': digest(unix + 'ntdll.so'), 'driverSHA256': digest(unix + 'winemac.so')}))
            expected['recordSHA256'] = hashlib.sha256(record.read_bytes()).hexdigest()
            write(runtime / '.blockintosh-install.json', json.dumps({'archiveSHA256': lock['blockintosh_wine_release']['sha256'], 'recordSHA256': expected['recordSHA256']}))
        lock['runtime_downloads']['gdk_proton_10_32']['threading_sha256'] = hashlib.sha256(b'threading').hexdigest()
        write(self.root / 'sources.lock.json', json.dumps(lock))
        write(self.root / 'assets/controllers/gamecontrollerdb.txt', '# db\n030000005e0400008e02000000000000,Pad,a:b0,platform:Mac OS X,\n030000005e0400008e02000000000001,Pad,a:b0,platform:Windows,\n')
        write(self.artifacts / 'gdk-build/xgameruntime.dll', 'MZ gdk')
        write(self.artifacts / 'gdk-runtime/xgameruntime.dll.threading', 'threading')
        write(self.artifacts / 'libBlockintoshMetal.dylib')
        write(self.artifacts / 'dll-injector/gameinput_forward.dll', 'MZ forward')
        write(self.artifacts / 'dll-injector/directx11_d3d12.dll', 'MZ dx11')
        for name in ('twinapi.appcore', 'wintypes', 'windows.ui.core.textinput', 'windows.web', 'blockintosh.pickers'):
            write(self.artifacts / 'winrt-build' / (name + '.dll'), 'MZ ' + name)
        self.stand_in(self.root / 'upstream/xodus/target/release/xodus-cli')
        # the installer's own format has tests of its own
        write(self.root / 'scripts/launcher_gameinput.py', 'from pathlib import Path\ndef extract_payload(installer, destination):\n    files = '
              "('x64/GameInputRedist.dll', 'x64/GameInputRedistService.exe', 'x86/GameInputRedist.dll')\n    for name in files:\n        path = Path(destination) / name\n"
              "        path.parent.mkdir(parents=True, exist_ok=True)\n        path.write_bytes(b'MZ ' + name.encode() + Path(installer).read_bytes())\n    return files\n")
        self.game = self.release = self.build('build-a', '1.26.7003.0')
        self.preview = self.build('p', '1.26.8025.0', 'Microsoft.MinecraftWindowsBeta', 'preview')
        for game in (self.release, self.preview):
            write(game / 'Installers/GameInputRedist.msi', 'msi')
        self.events = self.data / 'logs/launches/launch-x.events.jsonl'
        write(self.events, '')
        self.env['BOM_LAUNCH_EVENTS'] = str(self.events)

    def stand_in(self, path):
        write(path, STAND_IN % {'python': sys.executable, 'top': str(self.top)}).chmod(0o755)

    def host(self, bundle, engine, runtime, core):
        shutil.copyfile('/usr/bin/true', write(bundle / 'Contents/MacOS/MinecraftGameHost')).chmod(0o755)
        dictionary = lambda text: '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>\n' + text + '</dict></plist>\n'
        entry = lambda key, value: f'\t<key>{key}</key>\n\t{value}\n'
        text = lambda key, value: entry(key, f'<string>{value}</string>')
        below = '../../../' + str(runtime.relative_to(self.artifacts)) + '/'
        write(bundle / 'Contents/Info.plist', dictionary(text('CFBundleExecutable', 'MinecraftGameHost') + text('CFBundleIdentifier', 'test.host') +
              text('LSApplicationCategoryType', 'public.app-category.games') + entry('LSSupportsGameMode', '<true/>')))
        write(bundle / 'Contents/Resources/WineRuntime.plist', dictionary(text('architecture', engine) + text('ntdll', below + core) +
              text('sha256', hashlib.sha256((runtime / core).read_bytes()).hexdigest()) + text('wine', below + 'bin/wine')))
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(bundle)], check=True, capture_output=True)

    def plan(self, **values):
        write(self.top / 'plan.json', json.dumps(values))

    def arguments(self, graphics, extra=(), prefix=None):
        engine = 'metalsharp-fex' if graphics.startswith('fex-') else 'mcsoda-x64'
        self.last = prefix or self.data / 'default/prefixes' / engine
        return ['--game-dir', str(self.game), '--prefix', str(self.last), '--engine', engine, '--graphics', graphics,
                '--winrt', '--native-gameinput', '--debug-channels=-all,err+all,+bomruntime', '--install-gameinput', *extra]

    def started(self, plain):
        """What was started, with the parts that are new in every run made alike."""
        path = self.top / 'started.jsonl'
        lines = path.read_text().splitlines() if path.exists() else []
        path.unlink(missing_ok=True)
        found = []
        for line in lines:
            name, args, folder, env = json.loads(plain(line))
            for key in ('BOM_BLOOD_ONLY', '__CF_USER_TEXT_ENCODING'):
                env.pop(key, None)
            found.append((name, args, folder, env))
        return found

    def outcome(self, result):
        left, plain = self.everything()
        # a random folder in the temporary one, a process's own number, and the time an options file was saved
        def alike(text):
            text = re.sub(r'(blockintosh-metalfx-)\w+', r'\1<random>', plain(text))
            return re.sub(r'"attempt": "\w+"|"time": "[^"]*"', '<now>', text)
        self.assertEqual([name for name in os.listdir(self.top) if name.startswith('blockintosh-metalfx-')], [])
        return result.returncode, alike(result.stdout.decode()), alike(result.stderr.decode()), self.started(alike), [
            (alike(str(name)), alike(str(what))) for name, what in left]

    def same(self, graphics, *extra, prefix=None, status=0, handed=False, env={}):
        """Both launches from the same data; the Blood one's outcome."""
        arguments = self.arguments(graphics, extra, prefix)
        (self.top / 'started.jsonl').unlink(missing_ok=True)
        kept = self.top / 'kept'
        shutil.copytree(self.data, kept, symlinks=True)
        expected = self.outcome(self.run_with([sys.executable, '-u', '-B', self.root / 'scripts/launch-experiment.py'], arguments, **env))
        shutil.rmtree(self.data)
        shutil.move(kept, self.data)
        actual = self.outcome(self.run_with([BINARY, 'launch'], arguments, BOM_BLOOD_ONLY='' if handed else '1', **env))
        self.assertEqual((expected[0], actual[0], actual[2]), (status, status, expected[2]), expected[1][-2000:] + expected[2] + '\n--- Blood\n' + actual[1][-2000:])
        if handed:
            # Python said, and recorded, it all again after Blood's own part
            self.assertTrue(actual[1].endswith(expected[1][-400:]))
            for outcome in (actual, expected):
                outcome[4][:] = [entry for entry in outcome[4] if not entry[0].endswith('.events.jsonl')]
        else:
            self.assertEqual(actual[1].splitlines(), expected[1].splitlines())
            self.assertEqual([call[:3] for call in actual[3]], [call[:3] for call in expected[3]])
            for ours, theirs in zip(actual[3], expected[3]):
                self.assertEqual(ours[3], theirs[3], ours[:2])
        self.assertEqual(actual[4], expected[4])
        return actual

    def programs(self, outcome):
        return [' '.join([name, *args[:2]]) for name, args, _, _ in outcome[3]]

    def test_every_renderer_from_a_new_prefix_and_again(self):
        for graphics in ('dxmt', 'd3dmetal', 'd3dmetal-gptk3', 'fex-mullion', 'fex-vkd3d', 'fex-d3dmetal'):
            with self.subTest(graphics):
                shutil.rmtree(self.data / 'default', ignore_errors=True)
                first = self.programs(self.same(graphics, '--game-mode', '--native-threading'))
                self.assertIn('wine wineboot -u', first)
                self.assertIn('xodus-cli run ' + str(self.game), first)
                again = self.programs(self.same(graphics, '--game-mode', '--native-threading'))
                self.assertEqual([name for name in again if name.startswith('wine ')], ['wine --version'])

    def test_changing_the_renderer(self):
        self.same('dxmt')
        self.assertIn('wineserver -w', self.programs(self.same('d3dmetal')))
        self.same('d3dmetal-gptk3', '--gptk-dxr', 'off')
        self.same('dxmt', env={'BOM_FEX_METALFX_SCALE': '1.5', 'BOM_FEX_RTX': '1', 'MULLION_CONFIG': 'a=b'})

    def test_gptk_options(self):
        for graphics in ('d3dmetal', 'fex-d3dmetal', 'd3dmetal-gptk3'):
            with self.subTest(graphics):
                for dxr in ('on', 'off'):
                    self.same(graphics, '--gptk-dxr', dxr)
                if graphics != 'd3dmetal-gptk3':
                    self.same(graphics, '--gptk-dlss', '--gptk-dxr', 'on', '--metal-hud', env={'BOM_METAL3_FALLBACK': '0'})
                self.same(graphics, env={'BOM_METAL3_FALLBACK': '1', 'BOM_GPTK_METALFX_SCALE': '1.5', 'BOM_METALFX_SPATIAL_FACTOR': '1.5', 'BOM_METALFX_SHARPNESS': '0.15',
                                         'D3DMETAL_METALFX_CONFIG': 'd3d11.metalSpatialUpscale=True'})
        self.same('d3dmetal', '--disable-d3d12')
        self.same('dxmt', '--disable-d3d12')

    def test_inherited_environment(self):
        self.same('d3dmetal', '--editor', env={
            'BOM_EDITOR_URI': 'x', 'BOM_STARTUP_TRACE': 'x', 'BOM_WINE_DEBUGGER': 'x', 'BOM_GAME_HOST_CHAIN': 'x', 'GRAPHICS_BACKEND': 'x', 'D3DM_MAX_FPS': '3', 'VKD3D_CONFIG': 'x',
            'DYLD_INSERT_LIBRARIES': '', 'DYLD_FALLBACK_LIBRARY_PATH': '/a:/b', 'SDL_JOYSTICK_MFI': '1', 'SDL_JOYSTICK_HIDAPI': '0', 'BOM_HIDPI': '1', 'WINEDLLPATH': '/x', 'UNRELATED': 'a = b\nc'})
        self.same('dxmt', env={'BOM_FULLSCREEN_AT_LAUNCH': '0', 'SDL_GAMECONTROLLERCONFIG_FILE': '/my/db.txt', 'SDL_GAMECONTROLLER_USE_BUTTON_LABELS': '1'})
        write(self.data / 'controllers/gamecontrollerdb.txt', b'\xff\r\n030000004c050000e60c000000000000,Mine,a:b1,\r\n')
        self.same('dxmt')

    def test_markclient_in_the_games_place(self):
        # the service's choice goes on to wine-handoff.py with the rest of the environment
        self.same('fex-mullion', env={'BOM_MARKCLIENT': '1', 'BOM_MARKCLIENT_WINE': '/x/bin/wine'})

    def test_preview_and_its_settings(self):
        self.same('dxmt')
        self.game = self.preview
        self.same('dxmt', '--editor', '--game-mode')
        options = self.last / 'drive_c/users/crossover/AppData/Roaming/Minecraft Bedrock Preview/Users/1/games/com.mojang/minecraftpe/options.txt'
        video = {'BOM_VIDEO_SETTINGS': json.dumps({'preview': {'vsync': False, 'fps': 120}, 'release': {'vsync': True, 'fps': 0}})}
        self.same('dxmt', env=video)
        write(options, 'gfx_vsync:1\r\ngfx_max_framerate:60\r\ngfx_upscaling:1\r\nother:é\r\n')
        self.assertIn('FPS limit; checked 1 options file(s), 1 updated', self.same('dxmt', env=video)[1])
        scaled = {'BOM_METALFX_SPATIAL_FACTOR': '2'}
        self.assertIn('turned off in 1', self.same('d3dmetal', env=scaled)[1])
        self.same('d3dmetal', env=scaled)
        self.assertIn('turned back on in 1', self.same('dxmt')[1])
        self.game = self.release
        self.same('dxmt', env=video)

    def test_treatment_caches_and_global_skins(self):
        self.same('dxmt')
        roaming = self.last / 'drive_c/users/crossover/AppData/Roaming/Minecraft Bedrock'
        for name in ('Flighting', 'treatments'):
            write(roaming / name / 'a.json')
        pack = self.data / 'global-skin-packs' / PROFILE
        write(pack / 'pack/manifest.json', json.dumps({'header': {'uuid': PROFILE, 'name': 'Mine', 'version': [1, 0, 0]}, 'modules': []}))
        write(pack / '.source.json', json.dumps({'uuid': PROFILE, 'name': 'Mine', 'enabled': True, 'editions': {'release': True}}))
        wanted = json.dumps({'profile': 'default', 'editions': {'release': True}})
        self.assertIn('Backed up and cleared 2', self.same('dxmt', env={'BOM_TREATMENT_CACHE_WORKAROUND': wanted})[1])
        self.assertTrue((roaming / 'premium_cache/skin_packs' / PROFILE / 'manifest.json').is_file())

    def test_worlds_of_other_users_and_runtimes(self):
        self.same('dxmt')
        shutil.rmtree(self.data / 'default')
        for engine, user in (('mcsoda-x64', 'steamuser'), ('metalsharp-fex', 'crossover')):
            self.world('w-' + user, user, self.data / 'default/prefixes' / engine / 'drive_c/users' / user / 'AppData/Roaming/Minecraft Bedrock/Users/1/games/com.mojang')
        self.assertIn('stay together', self.same('dxmt')[1])
        self.assertEqual(len(list((self.data / 'default/shared-content').rglob('levelname.txt'))), 2)
        self.same('fex-mullion')
        # a profile of the player's own, and a prefix that belongs to none
        self.metadata(self.data / 'profiles' / PROFILE, {'id': PROFILE, 'name': 'Second'})
        self.same('dxmt', prefix=self.data / 'profiles' / PROFILE / 'prefixes/mcsoda-x64')
        alone = self.data / 'test-prefix'
        self.world('old', 'Old', alone / 'drive_c/users/steamuser/AppData/Roaming/Minecraft Bedrock/Users/1/games/com.mojang')
        self.world('new', 'New', alone / 'drive_c/users/crossover/AppData/Roaming/Minecraft Bedrock/Users/1/games/com.mojang')
        self.same('dxmt', prefix=alone)
        self.same('dxmt', prefix=alone)

    def test_setup_and_repair(self):
        self.plan(idle=True)
        said = self.same('dxmt', '--setup-only')
        self.assertIn('Prefix setup verified', said[1])
        self.assertNotIn('xodus-cli run ' + str(self.game), self.programs(said))
        # a link in system32 is replaced, never written through
        elsewhere = write(self.top / 'elsewhere.dll', 'mine')
        system = self.last / 'drive_c/windows/system32'
        (system / 'wintypes.dll').unlink()
        os.symlink(elsewhere, system / 'wintypes.dll')
        write(system / 'xgameruntime.dll', 'MZ old')
        self.same('dxmt', '--setup-only', '--repair-gameinput')
        self.assertEqual(elsewhere.read_text(), 'mine')
        self.same('dxmt', '--setup-only', env={'BOM_INSTALL_VERIFIED': str(self.game)})

    def test_how_the_game_ended(self):
        self.same('dxmt')
        wine = {'type': 'process-exit', 'stage': 'wine'}
        teardown = {'type': 'arke-shutdown', 'rawReturncode': 9, 'knownTeardown': True, 'cleanupComplete': True, 'suppressed': True, 'signature': 'dxcompiler-teardown'}
        for status, plan in ((0, {'events': [{**wine, 'returncode': 0}]}), (3, {'exit': 3}), (5, {'exit': 1, 'events': [{**wine, 'returncode': 5}]}),
                             (137, {'exit': 137, 'events': [{**wine, 'returncode': -9}]}), (143, {'signal': 15}), (0, {'events': [{**wine, 'returncode': 9}, {'type': 'quit-shortcut'}]}),
                             (0, {'events': [{**wine, 'returncode': 9}, teardown]}), (9, {'events': [{**wine, 'returncode': 9}, {**teardown, 'suppressed': 1}]}),
                             (0, {'events': [{**wine, 'returncode': 4, 'attempt': 'another'}]})):
            with self.subTest(plan):
                self.plan(**plan)
                self.same('dxmt', status=status)

    def test_what_python_finishes(self):
        """Blood hands these over before the game starts, and the launch ends as Python's own does."""
        self.same('dxmt')
        reason = lambda *extra, graphics='dxmt', **env: self.run_with([BINARY, 'launch'], self.arguments(graphics, extra), BOM_BLOOD_ONLY='1', **env).stderr.decode()
        self.assertIn('--hidpi', reason('--hidpi', 'on'))
        self.assertIn('freeze diagnostics', reason(BOM_HANG_TRACE='1'))
        self.assertIn('launch arguments', reason('--gptk-dxr', 'on'))
        self.plan(incomplete=['a'])
        self.assertIn('missing files', reason())
        self.same('dxmt', status=1, handed=True)
        self.plan(fail={'--version': 6})
        self.same('dxmt', status=1, handed=True)
        self.plan()
        # another runner's prefix whose update fails: no half-finished marker is left to make Python rebuild it
        write(self.last / '.blockintosh-engine.json', '{"coreSHA256": "old", "synchronization": "server"}')
        self.plan(fail={'wineboot': 4})
        self.same('dxmt', status=4, handed=True)
        self.plan()
        write(self.last / 'drive_c/windows/system32/kernel32.dll', 'damaged')
        self.assertIn('a prefix to rebuild', reason())
        # GameInput files that are there, but were never registered, must stop the launch
        self.plan(fail={'regsvr32': 2})
        shutil.rmtree(self.data / 'default')
        self.same('dxmt', status=1)

    def test_a_cancelled_launch_does_not_start_over(self):
        """The app interrupts the service and stops Wine: the step that fails then must not begin the launch again."""
        self.plan(fail={'wineboot': 4})
        said = self.top / 'said'
        command = ' '.join(map(shlex.quote, [str(BINARY), 'launch', *self.arguments('dxmt')]))
        self.run_with(['/bin/sh', '-c', f'(sleep 0.5; exec {command}) > {shlex.quote(str(said))} 2>&1 &'], [])
        for _ in range(100):
            if 'Launch interrupted.' in (said.read_text() if said.exists() else ''):
                break
            time.sleep(0.1)
        self.assertTrue(said.read_text().endswith('Launch interrupted.\n'), said.read_text()[-500:])
        self.assertEqual(len([call for call in self.started(str) if call[1][:1] == ['wineboot']]), 1)

    def test_a_changed_runtime_is_refused(self):
        self.same('fex-mullion')
        write(self.artifacts / 'runtime/engines' / f'blockintosh-wine-{VERSION}-arm64' / RENDERERS['arm64'][0], 'changed')
        self.same('fex-mullion', status=1, handed=True)
        write(self.artifacts / 'MinecraftGameHost.app/Contents/Resources/extra', 'x')
        self.same('dxmt', '--game-mode', status=1, handed=True)

    def test_play_starts_games_with_the_blood_backend(self):
        script = ('import json, sys; sys.path.insert(0, sys.argv[1]); import launcher_service as s; '
                  'print(json.dumps(s.game_command("/game", "/prefix", "mcsoda-x64", "dxmt")))')
        command = lambda **env: json.loads(self.run_with([sys.executable, '-B', '-c', script, str(self.root / 'scripts')], [], **env).stdout)
        plain, blood = command(), command(BOM_BLOOD_BACKEND='/b')
        self.assertEqual(plain[:3], [sys.executable, '-u', str(self.root / 'scripts/launch-experiment.py')])
        self.assertEqual(blood, ['/b', 'launch', *plain[3:]])

    def package(self, engine, hosts='/usr/bin/true', change=lambda folder: None):
        """A downloaded release of one runtime, pinned as the real ones are."""
        folder, app = self.top / 'release' / engine, 'Blockintosh Wine' + (' x86_64' if engine == 'x86_64' else '') + '.app'
        shutil.rmtree(folder, ignore_errors=True)
        contents = folder / app / 'Contents'
        unix = 'lib/wine/' + ('aarch64' if engine == 'arm64' else 'x86_64') + '-unix/'
        for name in (*RENDERERS[engine], 'bin/wine', unix + 'winemac.so', 'share/metalsharp/assets/sdl3/a.dll', 'share/metalsharp/runtime/host/b.dll', 'share/metalsharp/assets/kept.txt'):
            write(contents / name, 'new ' + name)
        if engine == 'arm64':
            write(contents / 'libexec/loader', 'loader')
        os.symlink('wine', contents / 'bin/wine64')
        lock = json.loads((self.root / 'sources.lock.json').read_text())
        suffix = '' if engine == 'arm64' else '_x86_64'
        expected, digest = lock['metalsharp_blockintosh' + suffix], lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
        record = write(contents / 'Resources/.blockintosh-runtime.json', json.dumps({
            **{key: expected[key] for key in ('integration', 'metalsharpVersion', 'wineCommit', 'architecture')}, 'graphicsSHA256': {name: digest(contents / name) for name in RENDERERS[engine][:5]},
            'coreSHA256': digest(contents / unix / 'ntdll.so'), 'driverSHA256': digest(contents / unix / 'winemac.so')}))
        expected['recordSHA256'] = digest(record)
        shutil.copyfile('/usr/bin/true', write(contents / 'MacOS/wine-app')).chmod(0o755)
        write(contents / 'Info.plist', '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>CFBundleExecutable</key><string>wine-app</string>'
              '<key>CFBundleIdentifier</key><string>test.wine</string></dict></plist>\n')
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(folder / app)], check=True, capture_output=True)
        for name in HOSTS[engine]:
            shutil.copytree(self.artifacts / name, folder / name, symlinks=True)
            shutil.copyfile(hosts, folder / name / 'Contents/MacOS/MinecraftGameHost')
            subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(folder / name)], check=True, capture_output=True)
        change(folder)
        archive = self.top / f'Blockintosh-Wine-{VERSION}-{engine}.zip'
        archive.unlink(missing_ok=True)
        subprocess.run(['/usr/bin/ditto', '-c', '-k', '--keepParent', str(folder), str(archive)], check=True)
        lock['blockintosh_wine_release' + suffix]['sha256'] = digest(archive)
        write(self.root / 'sources.lock.json', json.dumps(lock))
        return archive

    def installed(self):
        found = {}
        for path in sorted(self.artifacts.rglob('*')):
            kind = 'link ' + os.readlink(path) if path.is_symlink() else oct(path.stat().st_mode & 0o777)
            found[str(path.relative_to(self.artifacts))] = (kind, path.read_bytes() if path.is_file() and not path.is_symlink() else b'')
        return found

    def same_install(self, *arguments, status=0, handed=False):
        """Both installers over the same runtimes; what they leave."""
        kept = self.top / 'kept'
        shutil.copytree(self.artifacts, kept, symlinks=True)
        before, outcomes = self.installed(), []
        for command, only in (([sys.executable, '-B', self.root / 'scripts/install-metalsharp.py'], ''), ([BINARY, 'install-runtime'], '' if handed else '1')):
            result = self.run_with(command, [str(argument) for argument in arguments], BOM_BLOOD_ONLY=only)
            outcomes.append((result.returncode, result.stdout.decode(), re.sub(r'\.blockintosh-wine-\w+', '<work>', result.stderr.decode()), self.installed()))
            if len(outcomes) == 1:
                shutil.rmtree(self.artifacts)
                shutil.copytree(kept, self.artifacts, symlinks=True)
        shutil.rmtree(kept)
        self.assertEqual(outcomes[1][:3], outcomes[0][:3])
        self.assertEqual(outcomes[0][0], status, outcomes[0][2])
        self.assertEqual(outcomes[1][3], outcomes[0][3])
        if status:
            self.assertEqual(outcomes[1][3], before)
        return outcomes[1]

    def test_installing_a_runtime_from_its_archive(self):
        for engine in ('arm64', 'x86_64'):
            archive = self.package(engine)
            for again in (False, True):
                with self.subTest(engine, again=again):
                    left = self.same_install('--archive', archive)[3]
                    base = f'runtime/engines/blockintosh-wine-{VERSION}-{engine}/'
                    self.assertIn(base + '.blockintosh-install.json', left)
                    self.assertFalse([name for name in left if 'sdl3' in name or 'runtime/host' in name or '.blockintosh-wine-' in name])
        self.same_install('--archive', archive, '--arch', 'x86_64')
        self.same_install()
        self.same_install('--arch', 'arm64')
        for name in ('runtime', *HOSTS['arm64'], *HOSTS['x86_64']):
            shutil.rmtree(self.artifacts / name)
        self.same_install('--archive', archive)

    def test_an_install_that_fails_keeps_the_runtime(self):
        self.assertIn('the pinned one', self.run_with([BINARY, 'install-runtime'], ['--archive', str(write(self.top / 'x-arm64.zip', 'other'))], BOM_BLOOD_ONLY='1').stderr.decode())
        self.same_install('--archive', self.top / 'x-arm64.zip', status=1, handed=True)
        def another_record(folder):
            app = folder / 'Blockintosh Wine.app'
            write(app / 'Contents' / RENDERERS['arm64'][0], 'changed')
            subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(app)], check=True, capture_output=True)
        for why, options in (('put in place', {'hosts': '/usr/bin/false'}), ('another runtime', {'change': another_record}),
                             ('validate', {'change': lambda folder: write(folder / 'Blockintosh Wine.app/Contents/lib/added', 'x')}),
                             ('exactly one', {'change': lambda folder: shutil.copytree(folder / 'Blockintosh Wine.app', folder / 'second/Blockintosh Wine.app', symlinks=True)})):
            with self.subTest(why):
                archive = self.package('arm64', **options)
                before = self.installed()
                self.assertIn(why, self.run_with([BINARY, 'install-runtime'], ['--archive', str(archive)], BOM_BLOOD_ONLY='1').stderr.decode())
                self.assertEqual(self.installed(), before)
                self.same_install('--archive', archive, status=1, handed=True)

    def test_what_the_installer_leaves_to_python(self):
        for arguments, env in ((['--arch', 'intel'], {}), (['--archive', '/a-intel.zip'], {}), (['--arch', 'x86_64'], {}), (['--help'], {}), ([], {'BOM_INTEL': '1'})):
            result = self.run_with([BINARY, 'install-runtime'], arguments, BOM_BLOOD_ONLY='1', **env)
            self.assertEqual((result.returncode, result.stderr[:10]), (3, b'handed off'), arguments)


if __name__ == '__main__':
    unittest.main()
