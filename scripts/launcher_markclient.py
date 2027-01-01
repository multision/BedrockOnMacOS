"""MarkClient, a choice of mod loader beside LeviLamina and Flarial (Add-ons → Enhancements → Mod Loader).

Blockintosh hosts no copy of MarkClient and changes nothing of it: its own setup, from downloads.markclient.com, installs it in the profile's Wine folder, and Play opens its launcher in the game's place. That
launcher signs in, checks MarkClient Plus and starts Minecraft, so none of that is Blockintosh's. What it needs to find
on the way is prepared here (docs/markclient.md).

launcher_enhancements keeps its receipt and its on or off state, per profile and build. The program itself is in the Wine
folder, which a repair can make anew: a launch installs it again where it is missing.
"""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

import launcher_dll_injection as injection
import launcher_enhancements as enhancements
import launcher_metalsharp as metalsharp
import launcher_setup

SETUP = 'https://downloads.markclient.com/launcher/MarkClient-setup.exe'
HOSTS = ('downloads.markclient.com',)
SETUP_BYTES = (1024 * 1024, 256 * 1024 * 1024)
SETUP_TIMEOUT = 1800
PATIENCE = 24 * 3600   # how long a helper waits for the game, which starts when the player presses Launch
# On Rosetta its launcher crashes as it opens until Wine has patches/blockintosh-wine/0003.
RUNTIME = 'MarkClient needs the FEX runtime for now. Choose it in Settings → Runtime.'
EDITION = 'MarkClient supports Release builds only.'
LINK = 'Minecraft'
SETTINGS = 'AppData/Local/MarkClient/launcher.json'
VERSION = {'id': 'b10c4170054a', 'name': 'Blockintosh', 'folder': 'C:\\' + LINK, 'isolated': False}
# MarkClient starts the game only if Windows lists the Gaming Services service. Blockintosh's own xgameruntime.dll does
# that work, so the key is only a listing: without a Type, Wine's service manager passes over it.
GAMING_SERVICES = {r'System\CurrentControlSet\Services\GamingServices': {
    'DisplayName': 'Gaming Services (provided by Blockintosh)'}}
PROGRAM = 'AppData/Local/Programs/MarkClient/markclient-launcher.exe'


def unavailable(engine, edition='release'):
    """Why it can't be used with this runtime or build, or None."""
    return EDITION if edition != 'release' else None if engine == metalsharp.ENGINE else RUNTIME


def wanted(prefix, game, engine, direct=False, emit=print):
    """Whether this launch opens MarkClient: it is the build's mod loader, and nothing here keeps it from starting.
    direct: a launch into a server or the Editor. MarkClient starts the game itself, without saying where to."""
    if not enhancements.loader_on(prefix, game, 'markclient'):
        return False
    record = enhancements.read_json(enhancements.root_for(prefix, game, 'markclient') / 'receipt.json')
    problem = unavailable(engine)
    if problem is None and direct:
        problem = "it can't open a server or the Editor directly. Press Play to use it."
    if problem is None and not enhancements.receipt_matches(record, game, record.get('gameVersion')):
        problem = 'this build changed. Remove it in Add-ons → Enhancements and install it again.'
    if problem:
        emit('Minecraft starts without MarkClient: ' + problem)
        return False
    if injection.plan(prefix, game):
        emit("DLL injection is left out of this launch: MarkClient doesn't work together with other client DLLs.")
    return True


# ---- its own setup ---------------------------------------------------------------------------------------------------

def _check_host(url):
    from launcher_dungeons_mods import https_host
    if https_host(url, HOSTS) is None:
        raise RuntimeError("MarkClient's setup must come from downloads.markclient.com.")


def download_setup(destination):
    from launcher_dungeons_mods import download
    size = download(SETUP, destination, _check_host)
    with Path(destination).open('rb') as setup:
        if setup.read(2) != b'MZ' or not SETUP_BYTES[0] <= size <= SETUP_BYTES[1]:
            raise RuntimeError("What downloads.markclient.com sent isn't MarkClient's setup. Nothing was installed.")


def install(prefix, wine, emit=print):
    """Its newest setup, run silently in the profile's Wine folder, also over an installed one; its sign-in and settings
    stay. The setup brings Microsoft's WebView2 where that is missing."""
    from launcher_wine_paths import wine_prefix
    wine = Path(wine)
    env = {key: value for key, value in os.environ.items() if not key.startswith(('WINE', 'DYLD_', 'BOM_GAME_HOST'))}
    env.update(WINEPREFIX=str(wine_prefix(prefix)), WINEDEBUG='-all', WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder.exe=')
    with tempfile.TemporaryDirectory(prefix='markclient-') as folder:
        setup = Path(folder) / 'MarkClient-setup.exe'
        emit('Downloading MarkClient from downloads.markclient.com…')
        download_setup(setup)
        emit("Installing MarkClient. The first time, its setup also downloads Microsoft's WebView2 (about 280 MB), "
             'which can take a few minutes…')
        try:
            code = subprocess.run([str(wine), str(setup), '/S'], env=env, timeout=SETUP_TIMEOUT, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        except subprocess.TimeoutExpired:
            raise RuntimeError("MarkClient's setup took too long and was stopped. Check your connection and try again.") from None
        finally:
            launcher_setup.stop_wine(wine, env)   # WebView2's updater stays behind
    if code or program(prefix) is None:
        raise RuntimeError("MarkClient's setup didn't finish (status " + str(code) + '). Check your connection and try again.')
    emit('MarkClient ' + installed_version(prefix) + ' is installed in this profile.')


def installed_version(prefix):
    """The launcher's version from its file, 1.4.2."""
    launcher = program(prefix)
    if launcher is None:
        raise RuntimeError("MarkClient isn't installed in this profile.")
    data = launcher.read_bytes()
    at = data.find(b'\xbd\x04\xef\xfe')   # VS_FIXEDFILEINFO
    if at < 0 or at + 16 > len(data):
        return 'unknown'
    minor, major, _, patch = struct.unpack_from('<4H', data, at + 8)
    return f'{major}.{minor}.{patch}'


def uninstall(prefixes):
    """Take its program out of a profile's Wine folders. What the player has in it (sign-in, settings, its own copies of
    the game) is in another folder, and stays."""
    for prefix in prefixes:
        launcher = program(prefix)
        if launcher is not None and launcher.resolve().is_relative_to(Path(prefix).resolve()):
            shutil.rmtree(launcher.parent)


# ---- a launch --------------------------------------------------------------------------------------------------------

def program(prefix):
    """The launcher in this prefix, installed by its own setup; None when it isn't there."""
    return next((path for path in sorted((Path(prefix) / 'drive_c/users').glob('*/' + PROGRAM)) if path.is_file()), None)


def link(prefix, target):
    """C:/Minecraft leads to this launch's prepared folder: the RAM disk's own path changes, and MarkClient keeps the
    folder it imported. A real folder there is the player's and is left alone."""
    path = Path(prefix) / 'drive_c' / LINK
    if path.exists() and not path.is_symlink():
        raise RuntimeError('C:\\' + LINK + ' is a folder of its own, so MarkClient can\'t use it.')
    path.unlink(missing_ok=True)
    path.symlink_to(target, target_is_directory=True)
    return path


def add_version(prefix):
    """List this launch's Minecraft in MarkClient and select it, as its own import would. The import itself must not be
    used on this folder: it copies the game, and this one's unlocked files may only be on the RAM disk."""
    launcher = program(prefix)
    if launcher is None:
        raise RuntimeError("MarkClient isn't installed in this profile.")
    path = launcher.parents[4] / SETTINGS
    settings = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    versions = (settings.get('versions') or []) if isinstance(settings, dict) else None
    if not isinstance(versions, list):
        raise RuntimeError("MarkClient's settings aren't in the expected form.")
    settings['versions'] = [VERSION] + [v for v in versions if not (isinstance(v, dict) and v.get('id') == VERSION['id'])]
    settings['version'] = VERSION['id']
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + '.blockintosh')
    draft.write_text(json.dumps(settings, indent=2), encoding='utf-8')
    draft.replace(path)


def trim_padding(image):
    """Give the staged game its real length again. The unpacked copy is rounded up to a whole 4 KB block, and MarkClient
    adds its loader only to a program that ends with its signature. Anything but zeros there is left alone."""
    if Path(image).is_symlink():   # a file of the installed game, not this launch's copy
        return False
    with Path(image).open('r+b') as file:
        header = file.read(4096)
        pe = struct.unpack_from('<I', header, 0x3c)[0] if header[:2] == b'MZ' and len(header) >= 64 else len(header)
        if pe + 176 > len(header) or header[pe:pe + 4] != b'PE\0\0' or header[pe + 24:pe + 26] != b'\x0b\x02':
            return False
        offset, size = struct.unpack_from('<II', header, pe + 24 + 112 + 4 * 8)   # the certificate table: a file offset
        end, length = offset + size, file.seek(0, os.SEEK_END)
        if not offset or not 0 < length - end < 4096:
            return False
        file.seek(end)
        if any(file.read()):
            return False
        file.truncate(end)
    return True


def name_backup(image):
    """MarkClient copies the game to .bak unless that exists, then writes its patched .tmp: with the game itself, three
    copies on a RAM disk made for two. A second name for the same file is a backup that takes no room."""
    image = Path(image)
    if not image.is_symlink():
        os.link(image, image.with_name(image.name + '.bak'))


def list_gaming_services(prefix, wine, env):
    from prefix_setup import configure_registry
    env = {key: value for key, value in env.items() if not key.startswith(('BOM_GAME_HOST', 'DYLD_INSERT'))}
    return configure_registry(wine, prefix, env, GAMING_SERVICES)


def start(prefix, wine, env, emit=print):
    launcher = program(prefix)
    # For tests: a Wine of the same build with the pointer fix (patches/blockintosh-wine/0002), for MarkClient's window
    # only, and a file for what its launcher asks of Windows.
    wine, trace = os.environ.get('BOM_MARKCLIENT_WINE') or wine, os.environ.get('BOM_MARKCLIENT_TRACE')
    emit('Opening MarkClient. Sign in there and press its Launch button to start Minecraft.')
    if not trace:
        return subprocess.Popen([str(wine), str(launcher)], cwd=launcher.parent, env=env, stdin=subprocess.DEVNULL)
    channels = ','.join(launcher.name + ':+' + name for name in ('service', 'reg', 'appx', 'combase', 'process', 'file', 'module'))
    with open(trace, 'w') as log:
        return subprocess.Popen([str(wine), str(launcher)], cwd=launcher.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                env={**env, 'WINEDEBUG': '-all,err+all,' + channels})


def play(prefix, stage, wine, env, emit=print, helper=None):
    """MarkClient in the game's place; returns once its launcher and the game it started have closed. helper: a program of
    Blockintosh's that waits for the game in the same Wine session."""
    path = link(prefix, stage)
    try:
        add_version(prefix)
        trim_padding(Path(stage) / 'Minecraft.Windows.exe')
        name_backup(Path(stage) / 'Minecraft.Windows.exe')
        list_gaming_services(prefix, wine, env)
        # MarkClient starts the game itself: Wine hands that one program to the verified game host, as a launch without
        # MarkClient does. The environment (renderer, DLL overrides) is inherited.
        env = {**env, 'BOM_GAME_HOST_CHAIN': '1', 'BOM_GAME_HOST_TARGET': VERSION['folder'] + '\\Minecraft.Windows.exe'}
        code = start(prefix, wine, env, emit).wait()
        if helper is not None:
            try:
                helper.wait(timeout=5)   # a game just started: it is about to be found
            except subprocess.TimeoutExpired:
                injection.stop(helper)   # closed without playing
        # the game can outlive its launcher
        subprocess.run([str(Path(wine).with_name('wineserver')), '-w'], env=env)
        return code
    finally:
        path.unlink(missing_ok=True)
