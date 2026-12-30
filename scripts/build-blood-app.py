#!/usr/bin/env python3
"""Blockintosh.app with the backend in Blood, for testing: an installed app's bundled Python, sign-in programs and other
unchanged parts, with this checkout's launcher, scripts, Wine runtimes and game hosts and its built Blood backend.

Needs the runtimes from scripts/install-metalsharp.py and the backend from blood/README.md. It stays ad-hoc signed:
scripts/sign_release_app.py signs it.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launcher_metalsharp
from build_provenance import inputs
from build_runtime import stage_fex_runtime, stage_signed_fex_hosts

ROOT = Path(__file__).resolve().parents[1]
FROM_RELEASE = ('MinecraftGameHost.app', 'MinecraftPreviewGameHost.app')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(*command, **options):
    subprocess.run([str(part) for part in command], check=True, **options)


def launcher(contents, scratch, sdk):
    """The launcher as release builds compile it, against the Sparkle the app already carries."""
    path = subprocess.check_output(['xcrun', '--sdk', sdk, '--show-sdk-path'], text=True).strip()
    minimum = json.loads((ROOT / 'release.json').read_text())['minimumMacOS']
    sources = sorted((ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS').glob('*.swift'))
    scratch.mkdir(parents=True, exist_ok=True)
    run('xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-O', '-whole-module-optimization', '-module-name', 'BedrockOnMacOS',
        '-target', 'arm64-apple-macos' + minimum, '-sdk', path, '-module-cache-path', scratch / 'cache', '-F', contents / 'Frameworks',
        '-Xlinker', '-rpath', '-Xlinker', '@executable_path/../Frameworks', *sources, '-o', scratch / 'BedrockOnMacOS')
    shutil.copy2(scratch / 'BedrockOnMacOS', contents / 'MacOS/BedrockOnMacOS')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-app', type=Path, default=Path('/Applications/Blockintosh.app'))
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/blood/app/Blockintosh.app')
    parser.add_argument('--backend', type=Path, default=ROOT / 'artifacts/blood/bin/blockintosh-backend')
    parser.add_argument('--sdk', default='macosx26.5')
    parser.add_argument('--xcode', type=Path, help="The Xcode that compiles the game hosts' icons; default: the selected one")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error('Choose a new output; an existing app is never replaced.')
    output.parent.mkdir(parents=True, exist_ok=True)
    run('/bin/cp', '-cR', args.base_app, output)
    run('/bin/chmod', '-R', 'u+w', output)
    contents = output / 'Contents'
    backend = contents / 'Resources/backend'
    lock, old = (json.loads((folder / 'sources.lock.json').read_text()) for folder in (ROOT, backend))
    changed = sorted(key for key in lock.keys() | old.keys() if lock.get(key) != old.get(key) and 'blockintosh' not in key)
    if changed:
        print('Kept from the base app although sources.lock.json pins another: ' + ', '.join(changed), flush=True)
    for cache in list(output.rglob('__pycache__')):
        shutil.rmtree(cache)
    # a notarization ticket is for the app it was issued to
    (contents / 'CodeResources').unlink(missing_ok=True)
    launcher(contents, output.parent / 'swift', args.sdk)

    for file in (ROOT / 'scripts').glob('*.py'):
        if file.name.startswith('launcher_') or (backend / 'scripts' / file.name).exists():
            shutil.copy2(file, backend / 'scripts' / file.name)
    for name in ('sources.lock.json', 'levilamina-index.json', 'release.json', 'THIRD_PARTY_NOTICES.md', 'LICENSE'):
        shutil.copy2(ROOT / name, backend / name)
    for name in ('docs', 'licenses', 'news', 'patches'):
        shutil.copytree(ROOT / name, backend / name, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.DS_Store'))
    shutil.copy2(ROOT / 'assets/controllers/gamecontrollerdb.txt', backend / 'assets/controllers/gamecontrollerdb.txt')
    shutil.copy2(ROOT / 'news/launcher.json', contents / 'Resources/launcher-news.json')
    (backend / 'bin').mkdir(exist_ok=True)
    shutil.copy2(args.backend, backend / 'bin/blockintosh-backend')

    import uwp_cache
    if uwp_cache.build_problems(uwp_cache.BUILD):
        run(sys.executable, '-B', ROOT / 'scripts/uwp_cache.py', 'install')
    shutil.rmtree(backend / 'artifacts/uwp-build')
    shutil.copytree(uwp_cache.BUILD, backend / 'artifacts/uwp-build')

    for path in [*(backend / 'runtime').glob('blockintosh-wine-*'), backend / 'runtime/wine', *(backend / 'artifacts').glob('Minecraft*GameHost.app')]:
        shutil.rmtree(path)
    hosts = dict(os.environ, **({'DEVELOPER_DIR': str(args.xcode / 'Contents/Developer')} if args.xcode else {}))
    aliases = backend / 'artifacts/runtime/engines'
    for path in aliases.iterdir():
        path.unlink()
    for architecture, name in (('arm64', launcher_metalsharp.RUNTIME_NAME), ('x86_64', 'wine')):
        source, runtime = launcher_metalsharp.installed_root(architecture), backend / 'runtime' / name
        launcher_metalsharp.require_integration(source, architecture)
        stage_fex_runtime(source, runtime)
        launcher_metalsharp.require_integration(runtime, architecture)
        if architecture == 'arm64':
            stage_signed_fex_hosts(ROOT / 'artifacts', backend / 'artifacts', runtime, launcher_metalsharp.DEVELOPMENT_RUNTIME_NAME)
        else:
            alias = aliases / (launcher_metalsharp.RUNTIME_NAME + '-x86_64')
            alias.symlink_to(os.path.relpath(runtime, alias.parent), target_is_directory=True)
            for host in FROM_RELEASE:
                run('/bin/cp', '-cR', ROOT / 'artifacts' / host, backend / 'artifacts' / host)
                run(backend / 'artifacts' / host / 'Contents/MacOS/MinecraftGameHost', '--verify')
        for only in ('--uwp-only', '--dungeons'):
            run(sys.executable, '-B', ROOT / 'scripts/build-game-host.py', '--engine-root', runtime, '--output-root', backend / 'artifacts',
                '--relative-runtime', only, '--architecture', architecture, env=hosts)

    manifest = json.loads((backend / 'bundle.json').read_text())
    manifest.update(json.loads((ROOT / 'release.json').read_text()), engine=launcher_metalsharp.RUNTIME_NAME + '-x86_64',
                    metalsharpVersion=lock['metalsharp_blockintosh']['metalsharpVersion'])
    (backend / 'bundle.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (contents / 'Resources/build-input-sha256.json').write_text(json.dumps(inputs(ROOT), indent=2) + '\n')
    for path in backend.rglob('*'):
        if path.is_symlink() and (not path.exists() or not path.resolve().is_relative_to(backend)):
            raise RuntimeError('Broken or external backend link: ' + str(path))
    inventory = {path.relative_to(backend).as_posix(): digest(path) for path in sorted(backend.rglob('*'))
                 if path.is_file() and not path.is_symlink() and path.name != 'payload-sha256.json'}
    (backend / 'payload-sha256.json').write_text(json.dumps(inventory, indent=2) + '\n')
    run('/usr/bin/codesign', '--force', '--sign', '-', output)
    print(output, plistlib.loads((contents / 'Info.plist').read_bytes())['CFBundleShortVersionString'], flush=True)


if __name__ == '__main__':
    main()
