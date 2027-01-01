"""The packaged Apple silicon app carries every launcher translation (build 86's first preview had none)."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
spec = importlib.util.spec_from_file_location('feature_builder', ROOT / 'scripts/build-feature-debug.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
SOURCE = ROOT / 'native/BedrockOnMacOS/Sources/BedrockOnMacOS/Resources/localizations'


class PackagedLocalizations(unittest.TestCase):
    def test_every_table_is_copied_whole(self):
        with tempfile.TemporaryDirectory() as folder:
            builder.copy_localizations(SOURCE, folder)
            expected = {p.relative_to(SOURCE): p.read_bytes() for p in SOURCE.glob('*.lproj/Localizable.strings')}
            copied = {p.relative_to(folder): p.read_bytes() for p in Path(folder).glob('*.lproj/Localizable.strings')}
        self.assertEqual(len(expected), len(list(SOURCE.glob('*.lproj'))))
        self.assertEqual(copied, expected)

    def test_packaging_stops_without_them(self):
        with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):
                builder.copy_localizations(empty, folder)

    def test_the_app_is_assembled_with_them(self):
        source = (ROOT / 'scripts/build-feature-debug.py').read_text()
        self.assertIn("copy_localizations(resources / 'localizations', contents / 'Resources')", source)


if __name__ == '__main__':
    unittest.main()
