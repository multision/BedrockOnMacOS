"""Blood's optional compiler installer uses only the release pinned by package.blood."""
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('install_blood_toolchain', ROOT / 'scripts/install-blood-toolchain.py')
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class BloodToolchainTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'blood').mkdir()
        (self.root / 'blood/package.blood').write_text('Package {\n    toolchain: "0.0.27"\n}\n')

    def archive(self, extra=()):
        payload = io.BytesIO()
        compiler = b'#!/bin/sh\nprintf \'%s\\n\' \'{"version":"0.0.27"}\'\n'
        with tarfile.open(fileobj=payload, mode='w:gz') as archive:
            share = tarfile.TarInfo('share')
            share.type = tarfile.DIRTYPE
            share.mode = 0o755
            archive.addfile(share)
            for name, data, mode in [('blood', compiler, 0o644), ('std-store', b'standard store', 0o644),
                                     ('share/SKILL.md', b'compiler share', 0o644), *extra]:
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                entry.mode = mode
                archive.addfile(entry, io.BytesIO(data))
        return payload.getvalue()

    def release(self, payload):
        return {'asset': 'blood-0.0.27-macos-arm64.tar.gz', 'bytes': len(payload),
                'sha256': hashlib.sha256(payload).hexdigest()}

    def installer_patches(self, payload):
        return (patch.object(installer, 'RELEASES', {'0.0.27': self.release(payload)}),
                patch.object(installer, 'supports_macos_arm64', return_value=True))

    def test_repository_pin_matches_the_verified_macos_release(self):
        version, release = installer.pinned_release(ROOT)
        self.assertEqual(version, '0.0.27')
        self.assertEqual(release['asset'], 'blood-0.0.27-macos-arm64.tar.gz')
        self.assertEqual(release['sha256'], 'cc95dee3f8a31e936fe7514a99278d6b0498cbb72079a117b37cb08515e1ce2a')

    def test_download_installs_the_compiler_and_reuses_the_pinned_install(self):
        payload = self.archive()
        patches = self.installer_patches(payload)
        with patches[0], patches[1], patch.object(installer, 'urlopen', return_value=io.BytesIO(payload)) as download, \
                patch('builtins.print'):
            toolchain = installer.install(self.root)
            self.assertTrue((toolchain / 'blood').is_file())
            self.assertTrue((toolchain / 'blood').stat().st_mode & 0o100)
            self.assertEqual((toolchain / 'std-store').read_bytes(), b'standard store')
            self.assertEqual((toolchain / 'share/SKILL.md').read_bytes(), b'compiler share')
            self.assertTrue((toolchain / installer.RECEIPT).is_file())
            self.assertTrue((self.root / 'artifacts/blood/cache/blood-0.0.27-macos-arm64.tar.gz').is_file())
            download.assert_called_once()

        with patch.object(installer, 'RELEASES', {'0.0.27': self.release(payload)}), \
                patch.object(installer, 'supports_macos_arm64', return_value=True), \
                patch.object(installer, 'urlopen') as download, patch('builtins.print'):
            self.assertEqual(installer.install(self.root), toolchain)
            download.assert_not_called()

    def test_bad_checksum_never_publishes_a_toolchain(self):
        payload = self.archive()
        release = self.release(payload)
        release['sha256'] = '0' * 64
        with patch.object(installer, 'RELEASES', {'0.0.27': release}), \
                patch.object(installer, 'supports_macos_arm64', return_value=True), \
                patch.object(installer, 'urlopen', return_value=io.BytesIO(payload)), patch('builtins.print'):
            with self.assertRaisesRegex(RuntimeError, 'size or SHA-256'):
                installer.install(self.root)
        self.assertFalse((self.root / 'artifacts/blood/toolchain').exists())

    def test_unsafe_archive_path_is_rejected_before_install(self):
        payload = self.archive((('../escape', b'not outside the staging directory', 0o644),))
        patches = self.installer_patches(payload)
        with patches[0], patches[1], patch.object(installer, 'urlopen', return_value=io.BytesIO(payload)), \
                patch('builtins.print'):
            with self.assertRaisesRegex(RuntimeError, 'unsafe path'):
                installer.install(self.root)
        self.assertFalse((self.root / 'artifacts/blood/toolchain').exists())
        self.assertFalse((self.root / 'artifacts/escape').exists())

    def test_non_arm64_host_fails_without_attempting_a_download(self):
        with patch.object(installer, 'supports_macos_arm64', return_value=False), \
                patch.object(installer, 'urlopen') as download:
            with self.assertRaisesRegex(RuntimeError, 'Apple silicon'):
                installer.install(self.root)
            download.assert_not_called()
        self.assertFalse((self.root / 'artifacts').exists())


if __name__ == '__main__':
    unittest.main()
