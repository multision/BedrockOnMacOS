"""The master switch: Translation off = the launcher behaves exactly as it did before the
language feature existed — no language applied, no table lookups, nothing fetched. On = the
languages apply strictly from what the app ships (the bundled .lproj tables), and the app
contains no network translation code at all — the fetching layer was deleted, not disabled."""
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
LANG = SOURCES / 'Language.swift'


class StrictlyOffTests(unittest.TestCase):
    def test_the_fetching_layer_does_not_exist(self):
        self.assertFalse((SOURCES / 'LauncherLive.swift').exists(), 'deleted, not disabled')
        for path in SOURCES.glob('*.swift'):
            text = path.read_text(encoding='utf-8')
            for banned in ('clients5.google.com', 'translate.googleapis.com',
                           'translation.googleapis.com', 'LiveTranslation', '__PH_'):
                self.assertNotIn(banned, text, path.name + ': ' + banned)
        self.assertFalse(list(Path(ROOT / 'tests').glob('test_live_translation.py')))

    def test_off_returns_every_literal_untouched(self):
        text = LANG.read_text(encoding='utf-8')
        self.assertIn('func L(_ key: String) -> String {', text)
        self.assertIn('guard TranslationSettings.shared.enabled else { return key }', text,
                      'off: byte-for-byte what the app showed before the feature existed')
        self.assertIn('Bundle.main.localizedString(forKey: key, value: key, table: nil)', text,
                      'on: the shipped table answers first — and nothing else exists')

    def test_off_scrubs_any_applied_language(self):
        text = LANG.read_text(encoding='utf-8')
        apply = text.index('func applyChoice')
        window = text[apply:apply + 900]
        self.assertIn('guard TranslationSettings.shared.enabled else {', window)
        self.assertIn('removeObject(forKey: "AppleLanguages")', window)
        self.assertIn('CFPreferencesSetAppValue(key, nil, kCFPreferencesCurrentApplication)', window,
                      'the scrub reaches the CFPreferences layer, so nothing survives re-injection')
        self.assertIn('CFPreferencesAppSynchronize', window)


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.text = LANG.read_text(encoding='utf-8')

    def test_the_switch_is_its_own_key_and_defaults_off(self):
        self.assertIn('final class TranslationSettings', self.text)
        self.assertIn('static let key = "translation"', self.text)
        self.assertIn('enabled = UserDefaults.standard.bool(forKey: Self.key)', self.text,
                      'no key = false = strictly off, like before')

    def test_flipping_the_switch_refreshes_the_language(self):
        self.assertIn('AppLanguageSettings.shared.applyChoice()  // on: put the choice in place; off: scrub it',
                      self.text, 'on: the saved choice is written the System-Settings way immediately; off: scrubbed')

    def test_the_panel_leads_with_the_switch_and_gates_the_menu(self):
        rows = self.text[self.text.index('struct LanguageSettingsRows'):]
        self.assertIn('LauncherToggle(title: "Translation",', rows)
        self.assertIn('isOn: $translation.enabled', rows)
        toggle = rows.index('LauncherToggle(title: "Translation",')
        app_row = rows.index('TText("App language")')
        self.assertLess(toggle, app_row, 'the switch comes first in the panel')
        self.assertIn('.disabled(!translation.enabled)', rows,
                      'with Translation off, the App language menu has nothing to do')

    def test_reset_returns_to_exactly_before(self):
        self.assertIn('func reset() { enabled = false }', self.text)
        model = (SOURCES / 'LauncherModel.swift').read_text(encoding='utf-8')
        self.assertIn('TranslationSettings.shared.reset()', model)
        self.assertNotIn('LiveTranslation', model)

    def test_the_docs_say_strictly(self):
        for name in ('SettingsHelp.swift',):
            text = (SOURCES / name).read_text(encoding='utf-8')
            self.assertIn('Translation is off by default: off, the launcher is exactly what it was before', text)
            self.assertIn('strictly using the translations the launcher ships; nothing is downloaded', text)
        docs = (ROOT / 'docs' / 'settings.md').read_text(encoding='utf-8')
        self.assertIn('**Translation** is the master switch and is off by default', docs)


class GateSweepTests(unittest.TestCase):
    def test_the_gated_lookup_is_still_everywhere(self):
        total = 0
        for path in SOURCES.glob('*.swift'):
            total += path.read_text(encoding='utf-8').count('TText(')
        self.assertGreaterEqual(total, 150,
                                'every literal renders through the gated TText, so off = before, on = shipped table')

    def test_ttext_never_enters_text_concatenation(self):
        for path in SOURCES.glob('*.swift'):
            text = path.read_text(encoding='utf-8')
            for pattern in (r'TText\("[^"]*"\) \+', r'\+ TText\('):
                self.assertIsNone(re.search(pattern, text),
                                  path.name + ': + is defined on Text only — concatenating a TText '
                                  'explodes the type-checker; use Text(L("...")) instead')

    def test_shipped_tables_are_still_bundled_and_installed(self):
        tables = list((SOURCES / 'Resources' / 'localizations').glob('*.lproj'))
        self.assertGreaterEqual(len(tables), 30, 'what is placed: the bundled tables')
        packager = (ROOT / 'scripts' / 'build-native-app.py').read_text(encoding='utf-8')
        self.assertIn("Resources/localizations').glob('*.lproj')", packager)
        intel_packager = (ROOT / 'scripts' / 'build-intel-app.py').read_text(encoding='utf-8')
        self.assertIn("(resources / 'localizations').glob('*.lproj')", intel_packager)
        self.assertIn("contents / 'Resources' / localization.name", intel_packager)
        self.assertIn('shutil.copytree(localization', intel_packager)


if __name__ == '__main__':
    unittest.main()
