#!/usr/bin/env python3
"""Install Blood's checksum-pinned macOS arm64 compiler in artifacts/blood/toolchain."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RELEASES = {
    '0.0.27': {
        'asset': 'blood-0.0.27-macos-arm64.tar.gz',
        'bytes': 144592470,
        'sha256': 'cc95dee3f8a31e936fe7514a99278d6b0498cbb72079a117b37cb08515e1ce2a',
    },
}
RELEASE_URL = 'https://github.com/anomalyco/blood/releases/download/v{version}/{asset}'
RECEIPT = '.blockintosh-blood-toolchain.json'
CHUNK_SIZE = 1024 * 1024
MAX_ARCHIVE_FILES = 20000
MAX_UNPACKED_SIZE = 2 * 1024**3


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(CHUNK_SIZE), b''):
            digest.update(block)
    return digest.hexdigest()


def pinned_release(root=ROOT):
    manifest = (Path(root) / 'blood/package.blood').read_text(encoding='utf-8')
    versions = re.findall(r'^\s*toolchain:\s*"([^"]+)"\s*$', manifest, re.M)
    if len(versions) != 1:
        raise RuntimeError('Could not read the pinned Blood toolchain version from blood/package.blood.')
    version = versions[0]
    release = RELEASES.get(version)
    if release is None:
        raise RuntimeError('No macOS arm64 Blood compiler download is pinned for version ' + version + '.')
    return version, release


def supports_macos_arm64():
    if sys.platform != 'darwin':
        return False
    if platform.machine().lower() in ('arm64', 'aarch64'):
        return True
    # An x86_64 Python may be running under Rosetta on Apple silicon.
    try:
        result = subprocess.run(['/usr/sbin/sysctl', '-n', 'hw.optional.arm64'],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and result.stdout.strip() == '1'


def compiler_version(binary):
    binary = Path(binary)
    if binary.is_symlink() or not binary.is_file() or not os.access(binary, os.X_OK):
        return None
    try:
        result = subprocess.run([str(binary), '--json', '--version'], capture_output=True, text=True, timeout=30)
        if result.returncode:
            return None
        value = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None
    return value.get('version') if isinstance(value, dict) else None


def toolchain_is_pinned(toolchain, version, release):
    toolchain = Path(toolchain)
    binary = toolchain / 'blood'
    receipt = toolchain / RECEIPT
    if toolchain.is_symlink() or binary.is_symlink() or not binary.is_file() or not receipt.is_file():
        return False
    try:
        record = json.loads(receipt.read_text(encoding='utf-8'))
        return (record.get('version') == version and record.get('archiveSHA256') == release['sha256'] and
                record.get('binarySHA256') == sha256_file(binary) and compiler_version(binary) == version)
    except (OSError, json.JSONDecodeError, TypeError, AttributeError):
        return False


def download_archive(path, version, release):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    if path.is_file():
        if path.stat().st_size == release['bytes'] and sha256_file(path) == release['sha256']:
            print('    [OK] Reusing verified Blood compiler archive in artifacts/blood/cache.', flush=True)
            return path
        print('    [INFO] Removing an invalid cached Blood compiler archive.', flush=True)
        path.unlink()
    elif path.exists():
        raise RuntimeError('The Blood compiler archive cache path is not a regular file: ' + str(path))

    url = RELEASE_URL.format(version=version, asset=release['asset'])
    print('    [INFO] Downloading pinned Blood ' + version + ' compiler (' +
          f"{release['bytes'] / 1024**2:.0f} MiB); this is cached in artifacts/blood/cache.", flush=True)
    last_error = None
    for attempt in range(1, 4):
        temporary = None
        try:
            descriptor, name = tempfile.mkstemp(prefix='.blood-download-', suffix='.part', dir=path.parent)
            os.close(descriptor)
            temporary = Path(name)
            digest = hashlib.sha256()
            completed = 0
            announced = 0
            request = Request(url, headers={'User-Agent': 'Blockintosh build preparation'})
            with urlopen(request, timeout=90) as response, temporary.open('wb') as output:
                final_url = getattr(response, 'geturl', lambda: url)()
                if not final_url.startswith('https://'):
                    raise RuntimeError('The Blood compiler download was redirected to an insecure connection.')
                while True:
                    block = response.read(CHUNK_SIZE)
                    if not block:
                        break
                    completed += len(block)
                    if completed > release['bytes']:
                        raise RuntimeError('The Blood compiler download exceeded its pinned size.')
                    output.write(block)
                    digest.update(block)
                    progress = completed // (16 * 1024**2)
                    if progress > announced:
                        announced = progress
                        print('    [DOWNLOAD] Blood compiler: ' + f'{completed / 1024**2:.0f} MiB of '
                              f"{release['bytes'] / 1024**2:.0f} MiB", flush=True)
            if completed != release['bytes'] or digest.hexdigest() != release['sha256']:
                raise RuntimeError('The Blood compiler archive failed its pinned size or SHA-256 check.')
            os.replace(temporary, path)
            print('    [OK] Downloaded and verified Blood ' + version + '.', flush=True)
            return path
        except RuntimeError:
            if temporary:
                temporary.unlink(missing_ok=True)
            raise
        except (OSError, TimeoutError, URLError) as error:
            last_error = error
            if temporary:
                temporary.unlink(missing_ok=True)
            if attempt < 3:
                print(f'    [WARN] Blood compiler download attempt {attempt} failed; retrying.', flush=True)
                time.sleep(attempt)
    raise RuntimeError('Could not download the pinned Blood compiler after three attempts: ' + str(last_error)) from last_error


def extract_archive(archive_path, destination):
    destination = Path(destination)
    total_size = 0
    seen = set()
    try:
        with tarfile.open(archive_path, 'r:gz') as archive:
            members = archive.getmembers()
            if not members or len(members) > MAX_ARCHIVE_FILES:
                raise RuntimeError('The Blood compiler archive has an invalid number of files.')
            for member in members:
                relative = PurePosixPath(member.name)
                if relative.is_absolute() or '..' in relative.parts or not relative.parts:
                    raise RuntimeError('The Blood compiler archive contains an unsafe path: ' + member.name)
                name = relative.as_posix()
                if name in seen:
                    raise RuntimeError('The Blood compiler archive contains a duplicate path: ' + name)
                seen.add(name)
                if not (member.isdir() or member.isfile()):
                    raise RuntimeError('The Blood compiler archive contains an unsupported entry: ' + name)
                total_size += member.size
                if total_size > MAX_UNPACKED_SIZE:
                    raise RuntimeError('The Blood compiler archive exceeds the allowed unpacked size.')
                member.name = name
            archive.extractall(destination, members=members)
    except tarfile.TarError as error:
        raise RuntimeError('Could not unpack the pinned Blood compiler archive: ' + str(error)) from error


def remove_path(path):
    path = Path(path)
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def install(root=ROOT):
    root = Path(root)
    version, release = pinned_release(root)
    blood_root = root / 'artifacts/blood'
    toolchain = blood_root / 'toolchain'
    if toolchain.is_symlink():
        raise RuntimeError('The Blood compiler toolchain path must not be a symbolic link.')
    if toolchain_is_pinned(toolchain, version, release):
        print('    [OK] Pinned Blood compiler ' + version + ' is already installed.', flush=True)
        return toolchain
    if not supports_macos_arm64():
        raise RuntimeError('Blood ' + version + ' currently provides a compiler only for macOS on Apple silicon.')

    archive = blood_root / 'cache' / release['asset']
    download_archive(archive, version, release)
    blood_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.blood-install-', dir=blood_root) as temporary:
        staged = Path(temporary) / 'toolchain'
        staged.mkdir()
        extract_archive(archive, staged)
        binary = staged / 'blood'
        if binary.is_symlink() or not binary.is_file():
            raise RuntimeError('The pinned Blood archive did not contain a regular blood compiler at its root.')
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
        actual_version = compiler_version(binary)
        if actual_version != version:
            raise RuntimeError('The downloaded Blood compiler reported version ' + str(actual_version) +
                               '; expected ' + version + '.')
        (staged / RECEIPT).write_text(json.dumps({
            'version': version,
            'archiveSHA256': release['sha256'],
            'binarySHA256': sha256_file(binary),
        }, indent=2) + '\n', encoding='utf-8')

        backup = None
        if toolchain.exists():
            backup = blood_root / ('.blood-toolchain-old-' + uuid.uuid4().hex)
            os.replace(toolchain, backup)
        try:
            os.replace(staged, toolchain)
        except BaseException:
            if backup and backup.exists():
                os.replace(backup, toolchain)
            raise
        if backup:
            try:
                remove_path(backup)
            except OSError as error:
                print('    [WARN] Could not remove the previous Blood toolchain: ' + str(error), flush=True)
    print('    [OK] Installed pinned Blood compiler ' + version + ' at artifacts/blood/toolchain.', flush=True)
    return toolchain


def main():
    try:
        install()
    except (OSError, RuntimeError, tarfile.TarError) as error:
        print('Error: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
