"""Minecraft Dungeons' sign-in fix (native/dungeons_compat) must recognise every pinned Blockintosh Wine."""
from pathlib import Path
import re
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_metalsharp as runtime

SOURCE = (ROOT / 'native/dungeons_compat/dungeons_version.c').read_text()


def listing(name):
    body = SOURCE.split('char ' + name + '_listing[] = {')[1].split('}')[0]
    return bytes(int(value, 16) for value in re.findall(r'0x([0-9a-f]{2})', body))


def executable(data):
    """The PE's executable sections."""
    header = struct.unpack_from('<I', data, 0x3c)[0]
    count, optional = struct.unpack_from('<H', data, header + 6)[0], struct.unpack_from('<H', data, header + 20)[0]
    for index in range(count):
        at = header + 24 + optional + index * 40
        size, offset = struct.unpack_from('<II', data, at + 16)
        if struct.unpack_from('<I', data, at + 36)[0] & 0x20000000:
            yield data[offset:offset + size]


class DungeonsCompatTests(unittest.TestCase):
    def check(self, architecture, folder, name):
        root = runtime.installed_root(architecture)
        if not root.is_dir():
            self.skipTest('Blockintosh Wine for ' + architecture + ' is not installed')
        code = list(executable((root / 'lib/wine' / folder / 'advapi32.dll').read_bytes()))
        for candidate in ('rosetta', 'intel', 'fex'):
            found = sum(section.count(listing(candidate)) for section in code)
            self.assertEqual(found, candidate == name, candidate + ' in ' + architecture + ': the Dungeons sign-in would '
                             'loop again. Add this Wine\'s host_enumerate_credentials to dungeons_version.c.')

    def test_rosettas_wine(self):
        self.check('x86_64', 'x86_64-windows', 'rosetta')

    def test_intels_wine(self):
        self.check('intel', 'x86_64-windows', 'intel')

    def test_fexs_wine(self):
        self.check('arm64', 'aarch64-windows', 'fex')


if __name__ == '__main__':
    unittest.main()
