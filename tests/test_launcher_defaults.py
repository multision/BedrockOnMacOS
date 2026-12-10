import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import launcher_defaults as defaults
import launcher_fex_features as fex
import launcher_gptk_dlss as gptk_dlss
import launcher_graphics as graphics
import launcher_metalfx as gptk
import launcher_profiles as profiles


class DefaultsTests(unittest.TestCase):
    def test_chip_generation(self):
        for name, expected in (('Apple M1', 1), ('Apple M2 Pro', 2), ('Apple M4 Max', 4), ('Apple M5', 5),
                               ('Apple M6 Ultra', 6), ('Apple M12', 12), ('Apple A18 Pro', None),
                               ('Intel(R) Core(TM) i9-9980HK CPU @ 2.40GHz', None), ('', None)):
            self.assertEqual(defaults.generation(name), expected, name)

    def test_every_mac_gets_the_settings_chosen_for_it(self):
        # FEX is Mullion with ray tracing and DLSS wherever it is picked; Ultra Performance before macOS 28
        rosetta = {'engine': 'mcsoda-x64', 'metalHUD': False, 'gptk3RayTracing': True, 'gptk4RayTracing': True,
                   'gptkDLSS': True, 'fexGraphicsBackend': 'fex-mullion', 'fexRayTracing': True, 'fexDLSS': True,
                   'fexDLSSQuality': 'ultra_performance'}
        fex = {'engine': 'metalsharp-fex', 'metalHUD': False, 'fexGraphicsBackend': 'fex-mullion',
               'fexRayTracing': True, 'fexDLSS': True, 'fexDLSSQuality': 'performance'}
        for chip in (1, 2, 3, 4, 5, 6):
            quality = 'performance' if chip >= 5 else 'ultra_performance'
            for version in (15, 26):
                self.assertEqual(defaults.recommended(chip, version, 16),
                                 {**rosetta, 'graphicsBackend': 'd3dmetal-gptk3', 'gptkDLSSQuality': quality})
            self.assertEqual(defaults.recommended(chip, 27, 16),
                             {**rosetta, 'graphicsBackend': 'd3dmetal', 'gptkDLSSQuality': quality})
            for version in (28, 29):
                chosen = defaults.recommended(chip, version, 16)
                self.assertEqual({key: chosen[key] for key in fex}, fex)
        # a chip that is not an M-series one is treated as the slowest
        self.assertEqual(defaults.recommended(None, 26, 16)['gptkDLSSQuality'], 'ultra_performance')

    def test_ray_tracing_starts_off_with_8_gb_or_less(self):
        for memory, rtx in ((8, False), (7.9, False), (8.1, True), (16, True), (None, True)):
            for version in (26, 27, 28):
                chosen = defaults.recommended(4, version, memory)
                self.assertEqual((chosen['gptk3RayTracing'], chosen['gptk4RayTracing'], chosen['fexRayTracing']),
                                 (rtx, rtx, rtx), (memory, version))
                # DLSS stays as chosen; Minecraft offers it only with ray tracing
                self.assertTrue(chosen['gptkDLSS'] and chosen['fexDLSS'])

    def profile(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        scope = patch.object(profiles, 'DATA', Path(temp.name)); scope.start(); self.addCleanup(scope.stop)
        return profiles.create_profile('New')['id']

    def mac(self, chip, version):
        for name, result in (('generation', chip), ('macos', version)):
            scope = patch.object(defaults, name, return_value=result); scope.start(); self.addCleanup(scope.stop)

    def test_a_new_profile_follows_them_and_keeps_following_once_it_has_a_settings_file(self):
        identifier = self.profile(); self.mac(3, 26)
        self.assertFalse(graphics.settings_path(identifier).exists())
        self.assertTrue(gptk.enabled(identifier))
        self.assertEqual(gptk_dlss.quality(identifier), 'ultra_performance')
        self.assertTrue(gptk.ray_tracing(identifier, 'd3dmetal'))
        self.assertTrue(gptk.ray_tracing(identifier, 'd3dmetal-gptk3'))
        # FEX, when the player picks it before macOS 28
        self.assertEqual(graphics.read_fex_backend(identifier), 'fex-mullion')
        self.assertTrue(fex.enabled(identifier, 'rtx'))
        self.assertTrue(fex.enabled(identifier, 'dlss'))
        self.assertEqual(fex.quality(identifier), 'ultra_performance')
        graphics.save_settings(identifier, {'highDPI': True})
        self.assertIs(graphics.read_settings(identifier)[defaults.AUTOMATIC], True)
        self.assertEqual(gptk_dlss.quality(identifier), 'ultra_performance')
        self.assertTrue(gptk.enabled(identifier))

    def test_the_players_own_choice_wins(self):
        identifier = self.profile(); self.mac(6, 27)
        self.assertEqual(gptk_dlss.quality(identifier), 'performance')
        gptk.save(identifier, False)
        gptk_dlss.save_quality(identifier, 'balanced')
        gptk.save_ray_tracing(identifier, 'd3dmetal', False)
        self.assertFalse(gptk.enabled(identifier))
        self.assertEqual(gptk_dlss.quality(identifier), 'balanced')
        self.assertFalse(gptk.ray_tracing(identifier, 'd3dmetal'))
        self.assertTrue(gptk.ray_tracing(identifier, 'd3dmetal-gptk3'))

    def test_macos_28_starts_on_fex_with_mullion(self):
        identifier = self.profile(); self.mac(1, 28)
        self.assertEqual(graphics.read_fex_backend(identifier), 'fex-mullion')
        self.assertTrue(fex.enabled(identifier, 'rtx'))
        self.assertTrue(fex.enabled(identifier, 'dlss'))
        self.assertEqual(fex.quality(identifier), 'performance')
        # Rosetta's Mullion lane has no automatic defaults
        self.assertFalse(fex.enabled(identifier, 'rtx', 'mullion'))

    def test_a_profile_with_settings_from_before_keeps_the_defaults_it_had(self):
        identifier = self.profile(); self.mac(1, 28)
        profiles.atomic_json(graphics.settings_path(identifier), {'highDPI': True})
        self.assertFalse(gptk.enabled(identifier))
        self.assertEqual(gptk_dlss.quality(identifier), 'quality')
        self.assertFalse(gptk.ray_tracing(identifier, 'd3dmetal'))
        self.assertEqual(graphics.read_fex_backend(identifier), 'fex-vkd3d')
        self.assertFalse(fex.enabled(identifier, 'dlss'))
        graphics.save_settings(identifier, {'highDPI': False})
        self.assertNotIn(defaults.AUTOMATIC, graphics.read_settings(identifier))

    def played(self, identifier):
        record = profiles.find_profile(identifier)
        folder = graphics.settings_path(identifier).parent / 'prefixes/mcsoda-x64'
        folder.mkdir(parents=True)
        (folder / 'system.reg').write_text('WINE REGISTRY Version 2\n')
        return record

    def test_profiles_played_before_this_launcher_keep_the_defaults_they_had(self):
        self.mac(3, 26)
        played = self.profile()
        unplayed = profiles.create_profile('Not played yet')['id']
        chosen = profiles.create_profile('Saved a setting')['id']
        self.played(played)
        self.played(chosen)
        profiles.atomic_json(graphics.settings_path(chosen), {defaults.AUTOMATIC: True, 'highDPI': True})
        # the Default profile, played, in the data folder's own prefixes
        default = profiles.DATA / 'default/prefixes/mcsoda-x64'
        default.mkdir(parents=True)
        (default / 'system.reg').write_text('WINE REGISTRY Version 2\n')
        self.assertTrue(gptk.enabled(played))
        self.assertEqual(sorted(defaults.keep_existing_defaults(profiles.DATA)), sorted(['default', played]))
        # played without a saved setting: the defaults it always had, and a first save keeps them
        self.assertFalse(gptk.enabled(played))
        self.assertFalse(gptk.ray_tracing(played, 'd3dmetal'))
        self.assertEqual(graphics.read_fex_backend(played), 'fex-vkd3d')
        self.assertFalse(fex.enabled(played, 'dlss'))
        graphics.save_settings(played, {'highDPI': True})
        self.assertFalse(gptk.enabled(played))
        self.assertFalse(gptk.enabled('default'))
        # not played yet, or already following them: the automatic defaults
        self.assertTrue(gptk.enabled(unplayed))
        self.assertTrue(gptk.enabled(chosen))
        # once only: a profile played from now on, without a saved setting, keeps following them
        self.played(unplayed)
        self.assertEqual(defaults.keep_existing_defaults(profiles.DATA), [])
        self.assertFalse(graphics.settings_path(unplayed).exists())
        self.assertTrue(gptk.enabled(unplayed))

    def test_reset_launcher_keeps_the_record_that_profiles_were_settled(self):
        import launcher_profile_lifecycle as lifecycle
        self.assertIn(defaults.SETTLED, lifecycle.RESET_KEEP)

    def test_a_development_checkout_leaves_its_data_alone(self):
        self.profile()
        with patch('launcher_paths.USER_STORAGE', False):
            self.assertEqual(defaults.settle_on_start(profiles.DATA), [])
        self.assertFalse((profiles.DATA / defaults.SETTLED).exists())

    def test_blockintosh_intel_has_none(self):
        identifier = self.profile(); self.mac(None, 15)
        with patch.object(defaults, 'INTEL', True):
            self.assertFalse(gptk.enabled(identifier))
            self.assertEqual(gptk_dlss.quality(identifier), 'quality')


if __name__ == '__main__':
    unittest.main()
