"""The selected app language uses the bundled tables through macOS; no live translation layer."""
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
LANG = SOURCES / 'Language.swift'


class OfflineTranslationTests(unittest.TestCase):
    def test_the_fetching_layer_does_not_exist(self):
        self.assertFalse((SOURCES / 'LauncherLive.swift').exists(), 'deleted, not disabled')
        for path in SOURCES.glob('*.swift'):
            text = path.read_text(encoding='utf-8')
            for banned in ('clients5.google.com', 'translate.googleapis.com',
                           'translation.googleapis.com', 'LiveTranslation', '__PH_'):
                self.assertNotIn(banned, text, path.name + ': ' + banned)
        self.assertFalse(list(Path(ROOT / 'tests').glob('test_live_translation.py')))

    def test_lookup_uses_only_the_bundled_table(self):
        text = LANG.read_text(encoding='utf-8')
        self.assertIn('func L(_ key: String) -> String {', text)
        self.assertIn('Bundle.main.localizedString(forKey: key, value: key, table: nil)', text)
        self.assertNotIn('TranslationSettings', text)

    def test_the_language_choice_applies_without_a_master_switch(self):
        text = LANG.read_text(encoding='utf-8')
        self.assertIn('final class AppLanguageSettings', text)
        self.assertIn('static let key = "appLanguage"', text)
        self.assertIn('UserDefaults.standard.set([applied] + system.filter { $0 != applied }, forKey: "AppleLanguages")', text)
        self.assertIn('func reset() { choice = "" }', text)
        self.assertIn('relaunchForLanguage()', text)
        self.assertNotIn('removeObject(forKey: "AppleLanguages")', text)
        self.assertNotIn('TranslationSettings', text)

    def test_the_language_panel_has_only_the_app_language_choice(self):
        text = LANG.read_text(encoding='utf-8')
        rows = text[text.index('struct LanguageSettingsRows'):text.index('enum LauncherLanguageCatalog')]
        self.assertIn('TText("App language")', rows)
        self.assertIn('LauncherMenu(title: "", value: app.menuValue)', rows)
        self.assertNotIn('LauncherToggle(title: "Translation"', rows)
        self.assertNotIn('Game language', rows)
        self.assertNotIn('.disabled(!', rows)

    def test_reset_returns_to_english(self):
        text = LANG.read_text(encoding='utf-8')
        self.assertIn('func reset() { choice = "" }', text)
        model = (SOURCES / 'LauncherModel.swift').read_text(encoding='utf-8')
        self.assertIn('AppLanguageSettings.shared.reset()', model)
        self.assertNotIn('GameLanguageSettings', model)
        self.assertNotIn('TranslationSettings', model)

    def test_the_docs_describe_the_current_control(self):
        docs = (ROOT / 'docs' / 'settings.md').read_text(encoding='utf-8')
        self.assertIn("**App language** sets the language for Blockintosh's interface", docs)
        self.assertNotIn('**Translation** is the master switch', docs)
        self.assertNotIn('**Game language**', docs)


class GateSweepTests(unittest.TestCase):
    def test_ttext_uses_the_bundled_lookup_across_the_ui(self):
        total = sum(path.read_text(encoding='utf-8').count('TText(') for path in SOURCES.glob('*.swift'))
        self.assertGreaterEqual(total, 150, 'the whole interface continues to use the localized Text wrapper')
        self.assertIn('Bundle.main.localizedString(forKey: key, value: key, table: nil)',
                      LANG.read_text(encoding='utf-8'))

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
