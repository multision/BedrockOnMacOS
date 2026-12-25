"""Release feeds are opt-in, including when refreshing an existing app."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_updater import configure_updater


class UpdaterConfigurationTests(unittest.TestCase):
    def test_unset_feed_removes_old_configuration_even_with_a_key(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / 'public-key.txt'
            key.write_text('public-key\n')
            for feed in (None, '', '  '):
                info = dict(SUFeedURL='https://old.example/appcast.xml',
                            SUPublicEDKey='old-key', SUEnableAutomaticChecks=True,
                            SUAllowsAutomaticUpdates=True,
                            CFBundleVersion='51')
                configure_updater(info, key, feed)
                self.assertEqual(info, {'CFBundleVersion': '51'})

    def test_explicit_feed_without_a_key_gets_a_local_placeholder(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / 'public-key.txt'
            info = {}
            configure_updater(info, key, 'https://updates.example/appcast.xml')
            self.assertTrue(key.is_file())
            self.assertEqual(key.read_text().strip(), 'dummy-ed25519-public-key-for-local-build')
            self.assertEqual(info['SUFeedURL'], 'https://updates.example/appcast.xml')
            self.assertEqual(info['SUPublicEDKey'], 'dummy-ed25519-public-key-for-local-build')
            self.assertFalse(info['SUEnableAutomaticChecks'])
            self.assertTrue(info['SUAllowsAutomaticUpdates'])

    def test_explicit_feed_uses_the_existing_key_and_manual_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / 'public-key.txt'
            key.write_text('public-key\n')
            info = {'NSAppTransportSecurity': {'OtherSetting': True}}
            configure_updater(info, key, ' https://updates.example/appcast.xml ')
            self.assertEqual(info['SUFeedURL'], 'https://updates.example/appcast.xml')
            self.assertEqual(info['SUPublicEDKey'], 'public-key')
            self.assertFalse(info['SUEnableAutomaticChecks'])
            self.assertTrue(info['SUAllowsAutomaticUpdates'])
            self.assertTrue(info['NSAppTransportSecurity']['OtherSetting'])
