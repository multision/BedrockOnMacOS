"""Blockintosh Wine Intel without pipe2() (scripts/intel_pipe2.py), on a small stand-in for its ntdll.so."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import intel_pipe2
import launcher_metalsharp as runtime
from sign_release_app import WINE, entitlements_for

OFFSET = 64


def library(branch=0x75, signature=b'first signature', code=b'code' * 8):
    """A thin x86_64 Mach-O with one load command (its signature), a branch and some code."""
    body = bytearray(code); body[OFFSET - 48] = branch
    header = struct.pack('<4sIIIIIII', b'\xcf\xfa\xed\xfe', 0x01000007, 3, 6, 1, 16, 0, 0)
    return header + struct.pack('<IIII', 0x1d, 16, 48 + len(body), len(signature)) + bytes(body) + signature


class IntelPipe2Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.engine = Path(folder.name)
        self.file = self.engine / 'ntdll.so'
        self.file.write_bytes(library(0xeb))
        self.pin = {'file': 'ntdll.so', 'offset': OFFSET, 'codeSHA256': runtime.code_sha256(self.file)}
        self.file.write_bytes(library())
        self.signed = []

    def bypass(self):
        return intel_pipe2.bypass(self.engine, self.pin, lambda path, *options: self.signed.append(path.name))

    def test_the_code_digest_ignores_the_signature_only(self):
        digest = runtime.code_sha256(self.file)
        self.file.write_bytes(library(signature=b'another, longer signature'))
        self.assertEqual(runtime.code_sha256(self.file), digest)
        self.file.write_bytes(library(0xeb))
        self.assertNotEqual(runtime.code_sha256(self.file), digest)
        self.file.write_bytes(b'MZ not a Mach-O')
        with self.assertRaises(ValueError):
            runtime.code_sha256(self.file)

    def test_it_patches_once_and_signs_again(self):
        self.assertTrue(self.bypass())
        self.assertEqual(self.file.read_bytes(), library(0xeb))
        self.assertEqual(self.signed, ['ntdll.so'])
        self.assertFalse(self.bypass())
        self.assertEqual(self.signed, ['ntdll.so'])

    def test_another_wine_is_refused_and_not_signed(self):
        for other in (library(0x74), library(code=b'edoc' * 8)):
            self.file.write_bytes(other)
            with self.assertRaises(RuntimeError):
                self.bypass()
        self.assertEqual(self.signed, [])

    def test_the_runtime_check_takes_the_patched_library_and_no_other(self):
        lock = json.loads((ROOT / 'sources.lock.json').read_text())
        expected = lock['metalsharp_blockintosh_intel']
        record = json.dumps({key: expected[key] for key in ('integration', 'blockintoshWine', 'wineVersion', 'architecture')})
        (self.engine / '.blockintosh-runtime.json').write_text(record)
        digest = hashlib.sha256(record.encode()).hexdigest()
        (self.engine / '.blockintosh-install.json').write_text(json.dumps(
            {'archiveSHA256': lock['blockintosh_wine_release_intel']['sha256'], 'recordSHA256': digest}))
        pinned = {**expected, 'recordSHA256': digest, 'pipe2Bypass': self.pin,
                  'fileSHA256': {'ntdll.so': hashlib.sha256(library()).hexdigest()}}
        root = self.engine / 'checkout'; root.mkdir()
        (root / 'sources.lock.json').write_text(json.dumps({**lock, 'metalsharp_blockintosh_intel': pinned}))
        with patch.object(runtime, 'ROOT', root):
            runtime.require_integration(self.engine, 'intel')
            self.bypass()
            self.file.write_bytes(library(0xeb, b'a Developer ID signature'))
            runtime.require_integration(self.engine, 'intel')
            for other in (library(0xeb, code=b'edoc' * 8), library(0x74), b'\xcf\xfa\xed\xfe'):
                self.file.write_bytes(other)
                with self.assertRaises(RuntimeError):
                    runtime.require_integration(self.engine, 'intel')

    def test_the_release_signer_keeps_wines_entitlements(self):
        self.assertEqual(entitlements_for('/Blockintosh Intel.app/Contents/Resources/backend/runtime/wine/Blockintosh Wine Intel.app'), WINE)

    def test_the_app_build_patches_before_its_inventory(self):
        build = (ROOT / 'scripts/build-intel-app.py').read_text()
        self.assertLess(build.index('intel_pipe2.bypass('), build.index("(backend / 'payload-sha256.json')"))
        self.assertTrue(intel_pipe2.pinned())


if __name__ == '__main__':
    unittest.main()
