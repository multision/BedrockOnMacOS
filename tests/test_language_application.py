"""Languages always apply: the master switch is gone (eraV5). Picking a language is the whole
feature — the shipped tables answer every lookup, English is the applied default, and setup
asks for the language first."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'


def read(name):
    return (SRC / name).read_text(encoding='utf-8')


class LanguageApplicationTests(unittest.TestCase):
    def test_the_master_switch_is_gone(self):
        language = read('Language.swift')
        self.assertNotIn('TranslationSettings', language, 'the toggle class is deleted')
        self.assertNotIn('LauncherToggle(title: "Translation"', language)
        self.assertNotIn('removeObject(forKey: "AppleLanguages")', language,
                         'applyChoice always asserts the choice; it never scrubs it')

    def test_lookups_are_unconditional(self):
        text = read('Language.swift')
        self.assertIn('Bundle.main.localizedString(forKey: key, value: key, table: nil)', text)
        self.assertNotIn('guard TranslationSettings', text)
        self.assertNotIn('.disabled(!translation.enabled)', text)

    def test_erav5_drops_the_stored_toggle_once(self):
        text = read('Language.swift')
        self.assertEqual(text.count('languageEraV5'), 2, 'one-time migration: drop the "translation" default')
        self.assertIn('removeObject(forKey: "translation")', text)

    def test_no_toggle_state_is_ever_read(self):
        for f in sorted(SRC.glob('*.swift')):
            self.assertNotIn('bool(forKey: "translation")', f.read_text(encoding='utf-8'),
                             f.name + ' still reads the removed toggle')

    def test_onboarding_asks_for_language_first(self):
        text = read('LauncherOnboarding.swift')
        self.assertIn('case language, signIn, compatibility, ready', text)
        self.assertIn('case .language: languageContent', text)
        self.assertIn('relaunchForLanguage()', text, 'picking a language applies it by relaunch')
        self.assertIn('%02d / 04', text, 'the setup card counts four steps')
        self.assertIn('case .language: return L("CONTINUE")', text)
        self.assertIn('OnboardingStep = .language', text, 'setup OPENS on the language step')
        self.assertIn('step.rawValue > OnboardingStep.language.rawValue { step = .signIn }',
                      text, 'the status check redirects to sign-in only past the language step')

    def test_reset_reverts_to_english_only(self):
        model = read('LauncherModel.swift')
        self.assertIn('AppLanguageSettings.shared.reset()', model)
        self.assertNotIn('TranslationSettings', model)

    def test_the_carried_invariants_hold(self):
        language = read('Language.swift')
        self.assertIn('choice.isEmpty ? "en" : choice', language, 'English is the default applied language')
        self.assertIn('static var menu', language, 'the menu lists exactly what ships, English first')
        total = sum(read(p.name).count('TText(') for p in sorted(SRC.glob('*.swift')))
        self.assertGreaterEqual(total, 150, 'the whole UI stays on the table-reading Text')
        self.assertFalse((SRC / 'LauncherLive.swift').exists(), 'no live layer ever returns')

    def test_the_removed_toggle_left_the_catalog(self):
        import json
        catalog = set(json.load(open(ROOT / 'scripts' / 'string-catalog.json', encoding='utf-8')))
        self.assertNotIn('Translation', catalog, 'the toggle title is no longer UI')
        detail = 'Off, the launcher shows exactly what it showed before'
        self.assertNotIn(detail, ' '.join(catalog), 'the toggle detail is no longer UI')


if __name__ == '__main__':
    unittest.main(verbosity=1)
