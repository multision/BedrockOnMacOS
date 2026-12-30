"""Flarial as a mod loader: its signed release, and one loader at a time. Every download is mocked (no network)."""
import base64
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_dll_injection as injection
import launcher_enhancements as enhancements
import launcher_flarial as flarial

PINNED = flarial.RELEASE_KEY
KEY = Ed25519PrivateKey.from_private_bytes(b'\x07' * 32)


def client(version=(1, 26, 7, 1), body=b'flarial'):
    """A 64-bit DLL with one section, .mcver unless version is None."""
    data = bytearray(0x400)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x3c, 0x80)
    data[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<HH', data, 0x84, 0x8664, 1)
    struct.pack_into('<HH', data, 0x94, 0, 0x2022)
    data[0x98:0xa0] = b'.mcver\0\0' if version else b'.text\0\0\0'
    struct.pack_into('<IIII', data, 0xa0, 8, 0x1000, 8, 0x200)
    struct.pack_into('<4H', data, 0x200, *(version or (0, 0, 0, 0)))
    return bytes(data) + body


class FlarialTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.prefix, self.game = root / 'prefix', root / 'game'
        self.prefix.mkdir()
        self.game.mkdir()
        self.build('1.26.7101.0')
        self.served, self.requested = {}, []
        public = base64.b64encode(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        for target, name, value in ((flarial, 'DATA', root / 'data'), (flarial, '_open', self.open),
                                    (flarial, 'RELEASE_KEY', public), (injection, 'WEB_HTTP', root / 'none'),
                                    (injection, 'HELPER', Path(__file__))):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def build(self, package):
        (self.game / 'appxmanifest.xml').write_text('<Package><Identity Version="' + package + '"/></Package>')

    def open(self, request, timeout=None):
        self.requested.append(request.full_url)
        if request.full_url not in self.served:
            raise OSError('offline')
        return io.BytesIO(self.served[request.full_url])

    def publish(self, dll, sequence=3, key=KEY, sha256=None):
        digest = sha256 or hashlib.sha256(dll).hexdigest()
        signature = base64.b64encode(key.sign(flarial.signed_message(sequence, digest))).decode()
        self.served = {flarial.RELEASE: json.dumps({'sequence': sequence, 'sha256': digest, 'signature': signature}).encode(),
                       flarial.BASE + digest + '.dll': dll}

    def install(self, **options):
        enhancements.install(self.prefix, self.game, '1.26.71', 'flarial', **options)

    def item(self, identifier='flarial'):
        return next(i for i in enhancements.status(self.prefix, self.game, '1.26.71')['items'] if i['id'] == identifier)

    def levilamina(self):
        root = enhancements.root_for(self.prefix, self.game, 'levilamina')
        root.mkdir(parents=True)
        (root / 'receipt.json').write_text(json.dumps({'version': '26.70.0', 'gameVersion': '1.26.71', 'packageVersion': '1.26.7101.0'}))
        return root

    def test_installs_the_signed_release(self):
        dll = client()
        self.publish(dll)
        self.install()
        item = self.item()
        self.assertEqual((item['installed'], item['enabled'], item['version'], item['madeFor'], item['updateAvailable']),
                         (True, True, '3', '1.26.7x', False))
        self.assertEqual(enhancements.flarial_dll(self.prefix, self.game).read_bytes(), dll)

    def test_a_release_not_signed_by_flarial_downloads_nothing(self):
        self.publish(client(), key=Ed25519PrivateKey.from_private_bytes(b'\x08' * 32))
        with self.assertRaisesRegex(RuntimeError, 'not signed by Flarial'):
            self.install()
        self.assertEqual(self.requested, [flarial.RELEASE])
        self.assertFalse(self.item()['installed'])

    def test_flarials_own_release_verifies_with_the_pinned_key(self):
        # cdn.flarial.xyz/launcher/v3/client/release.json on 30 December 2026
        published = {'sequence': 3, 'sha256': 'af5abc3fd1c44bd986cdd103214e36d7308498ed046cebb8c9a8e833829d428d',
                     'signature': 'B2ZJPABcY86x1q/lWPhnHAILBOS4mQviDxZ94NcOrYvj/51VcYZQ2t4VZK0tgxDT/JhBs/3OUWGC5+MdortvAg=='}
        with patch.object(flarial, 'RELEASE_KEY', PINNED):
            self.assertEqual(flarial.verified(json.dumps(published).encode())['sequence'], 3)
            for change in ({'sequence': 4}, {'sha256': '0' * 64}):
                with self.assertRaisesRegex(RuntimeError, 'not signed by Flarial'):
                    flarial.verified(json.dumps({**published, **change}).encode())

    def test_a_dll_that_is_not_the_signed_one_is_refused(self):
        self.publish(client(), sha256='0' * 64)
        with self.assertRaisesRegex(RuntimeError, 'does not match its signed SHA-256'):
            self.install()
        self.assertFalse(self.item()['installed'])

    def test_an_older_signed_release_is_refused(self):
        self.publish(client(), sequence=5)
        flarial.latest()
        self.publish(client(body=b'old'), sequence=4)
        with self.assertRaisesRegex(RuntimeError, 'older release'):
            self.install()

    def test_unreadable_release_files(self):
        for data in (b'', b'[]', b'{}', b'{"sequence":true,"sha256":"%s","signature":""}' % (b'0' * 64),
                     b'{"sequence":1,"sha256":"../x","signature":""}'):
            self.served = {flarial.RELEASE: data}
            with self.subTest(data), self.assertRaisesRegex(RuntimeError, 'not readable'):
                flarial.latest()

    def test_only_flarials_client_folder(self):
        self.assertTrue(flarial.allowed(flarial.RELEASE))
        self.assertTrue(flarial.allowed(flarial.BASE + 'a' * 64 + '.dll'))
        for url in ('http://cdn.flarial.xyz/launcher/v3/client/release.json', flarial.BASE + '../release.json',
                    flarial.RELEASE + '?x=1', 'https://cdn.flarial.xyz.example/launcher/v3/client/release.json',
                    'https://user@cdn.flarial.xyz/launcher/v3/client/release.json', 'https://cdn.flarial.xyz/dll/latest.dll'):
            self.assertFalse(flarial.allowed(url), url)

    def test_the_minecraft_version(self):
        version = flarial.client_version(client())
        self.assertEqual(version, [1, 26, 7, 1])
        for package, expected in (('1.26.7101.0', True), ('1.26.7003.0', True), ('1.26.6005.0', False), ('1.26.8001.0', False),
                                  ('unknown', None)):
            self.assertEqual(flarial.fits(version, package), expected, package)
        self.assertIsNone(flarial.client_version(client(None)))
        self.assertIsNone(flarial.client_version(b'MZ'))

    def test_a_client_for_another_minecraft_is_not_installed(self):
        self.build('1.26.6005.0')
        self.publish(client())
        with self.assertRaisesRegex(RuntimeError, r'made for Minecraft 1\.26\.7x, not 1\.26\.60'):
            self.install()
        self.publish(client(None))
        with self.assertRaisesRegex(RuntimeError, 'which Minecraft version'):
            self.install()
        self.assertFalse(self.item()['installed'])

    def test_one_loader_at_a_time(self):
        levi = self.levilamina()
        self.publish(client())
        self.install()
        self.assertFalse(enhancements.loader_on(self.prefix, self.game, 'levilamina'))
        self.assertTrue((levi / 'receipt.json').is_file())
        enhancements.set_enabled(self.prefix, self.game, 'levilamina', True)
        self.assertFalse(self.item()['enabled'])
        self.assertIsNone(enhancements.flarial_dll(self.prefix, self.game))
        enhancements.set_enabled(self.prefix, self.game, 'flarial', True)
        self.assertFalse(self.item('levilamina')['enabled'])

    def test_updating_a_disabled_flarial_leaves_levilamina_on(self):
        self.publish(client())
        self.install()
        self.levilamina()
        enhancements.set_enabled(self.prefix, self.game, 'levilamina', True)
        self.publish(client(body=b'newer'), sequence=4)
        self.assertEqual(flarial.check('force')[0]['sequence'], 4)
        self.assertTrue(self.item()['updateAvailable'])
        self.install(replace=True)
        self.assertEqual((self.item()['version'], self.item()['enabled'], self.item('levilamina')['enabled']), ('4', False, True))

    def test_a_failed_update_keeps_the_installed_client(self):
        self.publish(client())
        self.install()
        self.publish(client(body=b'newer'), sequence=4, sha256='1' * 64)
        with self.assertRaises(RuntimeError):
            self.install(replace=True)
        self.assertEqual(self.item()['version'], '3')
        self.assertIsNotNone(enhancements.flarial_dll(self.prefix, self.game))

    def test_the_flarial_in_dll_injection_is_replaced(self):
        old = Path(self.temporary.name) / 'Flarial.dll'
        old.write_bytes(client(body=b'old'))
        injection.add(self.prefix, self.game, old, client={'client': 'flarial', 'label': 'Flarial Release'})
        self.publish(client())
        self.install()
        self.assertEqual(injection.status(self.prefix, self.game)['dlls'], [])

    def launch(self):
        said = []
        with patch.object(injection.subprocess, 'Popen') as popen:
            popen.return_value.stdout = []
            injection.start(self.prefix, self.game, Path('/wine'), {}, emit=said.append)
        return (popen.call_args.args[0][3:] if popen.called else None), said

    def test_launch_loads_it_with_or_without_dll_injection(self):
        self.assertEqual(self.launch(), (None, []))
        self.publish(client())
        self.install()
        command, _ = self.launch()
        self.assertEqual(command[1], str(injection.DEFAULT_DELAY * 1000))
        self.assertEqual([c.rsplit('\\', 1)[-1] for c in command[2:]], ['Flarial.dll'])
        mine = Path(self.temporary.name) / 'mine.dll'
        mine.write_bytes(client(None))
        injection.add(self.prefix, self.game, mine)
        self.assertEqual([c.rsplit('\\', 1)[-1] for c in self.launch()[0][2:]], ['Flarial.dll', 'mine.dll'])
        enhancements.set_enabled(self.prefix, self.game, 'flarial', False)
        self.assertEqual([c.rsplit('\\', 1)[-1] for c in self.launch()[0][2:]], ['mine.dll'])

    def test_a_changed_file_or_build_is_not_loaded(self):
        self.publish(client())
        self.install()
        path = enhancements.flarial_dll(self.prefix, self.game)
        original = path.read_bytes()
        path.write_bytes(original + b'x')
        command, said = self.launch()
        self.assertIsNone(command)
        self.assertIn('its file was changed', said[0])
        path.write_bytes(original)
        self.build('1.26.7201.0')
        command, said = self.launch()
        self.assertIsNone(command)
        self.assertIn('this build changed', said[0])

    def test_a_failed_check_keeps_the_last_answer(self):
        self.publish(client())
        self.assertEqual(flarial.check('auto', now=1000)[0]['sequence'], 3)
        self.served = {}
        count = len(self.requested)
        self.assertEqual(flarial.check('auto', now=2000)[0]['sequence'], 3)
        self.assertEqual(len(self.requested), count)
        release, error = flarial.check('auto', now=9000)
        self.assertEqual(release['sequence'], 3)
        self.assertIn('Could not reach', error)


if __name__ == '__main__':
    unittest.main()
