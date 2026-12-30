"""Language, rebuilt cleanly on the standard macOS model: the launcher ships complete .lproj
tables (AppLanguageSettings lists exactly what ships; the choice becomes AppleLanguages and
macOS renders the whole app in it at the next start — no swizzles, no runtime translation
anywhere). The retired game-language setting is gone for good: Minecraft keeps its own
in-game language choice, which always wins, so the launcher-side locale had no effect.
This file is the shape guard for all of it."""
import os
import re
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import launcher_service as service

SOURCES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
SWIFT = SOURCES / 'Language.swift'
ENTRY = re.compile(r'lang\("([^"]+)", "([^"]*)", "([^"]+)", "([^"]+)"\)')
GROUP = re.compile(r'Group\(name: "([^"]+)"')
TAG = re.compile(r'^[a-z]{2,3}(-[A-Z][a-z]{3})?(-[A-Z]{2,4})?$')
POSIX = re.compile(r'^[a-z]{2,3}(_[A-Za-z]+)+$')


def catalog():
    text = SWIFT.read_text(encoding='utf-8')
    chunks = re.split(r'Group\(name: "', text)[1:]
    groups = []
    for chunk in chunks:
        name = chunk[:chunk.index('"')]
        groups.append((name, ENTRY.findall(chunk)))
    return text, groups


def swift_sources():
    return ' '.join(p.read_text(encoding='utf-8') for p in SOURCES.glob('*.swift'))


class LanguageCatalogTests(unittest.TestCase):
    def setUp(self):
        self.text, self.groups = catalog()
        self.entries = [entry for _, entries in self.groups for entry in entries]

    def test_many_languages(self):
        self.assertGreaterEqual(len(self.entries), 110, 'the catalog holds many languages')

    def test_unique_tags(self):
        tags = [tag for tag, *_ in self.entries]
        self.assertEqual(len(tags), len(set(tags)), 'every language appears once')

    def test_well_formed(self):
        for tag, posix, native, english in self.entries:
            self.assertRegex(tag, TAG, tag)
            self.assertTrue(posix == '' or POSIX.match(posix), posix)
            self.assertTrue(native and english, tag)

    def test_no_follow_system_anywhere(self):
        self.assertNotIn('Follow System (', self.text,
                         'there is no Follow System: English is a real, applied choice')
        self.assertIn('app.resolvedTag == language.tag', self.text)
        self.assertIn('relaunchForLanguage()', self.text,
                      'picking a language relaunches onto the Bedrock play screen')
        self.assertIn('var resolvedTag: String { choice.isEmpty ? "en" : choice }', self.text)

    def test_required_coverage(self):
        by_name = dict(self.groups)
        def tags(name):
            return [tag for tag, *_ in by_name[name]]
        self.assertIn('ENGLISH', by_name)
        self.assertEqual(tags('ENGLISH')[0], 'en', 'English comes first')
        chinese = tags('CHINESE')
        self.assertGreaterEqual(len(chinese), 8)
        for tag in ('zh-Hans', 'zh-Hant', 'yue', 'lzh'):
            self.assertIn(tag, chinese)
        self.assertEqual(tags('ARABIC'), ['ar'], 'standard Arabic only — the regional dialects are trimmed')
        self.assertNotIn('INDIGENOUS LANGUAGES OF CANADA', by_name,
                         'the indigenous languages of Canada are trimmed')
        self.assertIn('sq', tags('EUROPEAN'), 'Albanian')
        americas = tags('PACIFIC & INDIGENOUS AMERICAS')
        for tag in ('chr', 'nv', 'mi'):
            self.assertIn(tag, americas)
        for tag in ('ja', 'ko'):
            self.assertIn(tag, self.text, 'East Asia is in the catalog')

class AppLanguageTests(unittest.TestCase):
    """The app language is the standard macOS model, so the shape is strict: no swizzles, no
    runtime translation, no per-batch refresh machinery — the choice becomes AppleLanguages
    (the sanctioned mechanism) and stale values from older builds are healed on every start."""

    def setUp(self):
        self.text = SWIFT.read_text(encoding='utf-8')

    def test_hybrid_translation_architecture(self):
        sources = swift_sources()
        self.assertNotIn('method_exchangeImplementations', sources, 'no Bundle swizzle')
        self.assertNotIn('translation.googleapis.com', sources, 'no paid API in the app')
        self.assertNotIn('LauncherStringCatalog', sources, 'no generated runtime catalog')
        self.assertNotIn('epoch', sources, 'no live-refresh epoch')
        self.assertFalse((SOURCES / 'LauncherTranslation.swift').exists())
        self.assertFalse((SOURCES / 'LauncherStringCatalog.swift').exists())
        live = SOURCES / 'LauncherLive.swift'
        self.assertFalse(live.exists(), 'there is no live layer: translation is strictly what ships')
        self.assertIn('Bundle.main.localizedString(forKey: key, value: key, table: nil)',
                      (SOURCES / 'Language.swift').read_text(encoding='utf-8'),
                      'the shipped table is the only translation source')

    def test_apple_languages_is_written_only_by_the_choice(self):
        text = self.text
        self.assertEqual(text.count('"AppleLanguages"'), 2,
                         'applyChoice writes the applied language, init re-derives it — '
                         'nowhere else touches the key (the systemTitle reader left with the game language)')
        self.assertIn('UserDefaults.standard.set([applied] + system.filter { $0 != applied }, forKey: "AppleLanguages")',
                      text, "System Settings' own write shape: the applied language first, then the Mac's list")
        self.assertNotIn('removeObject(forKey: "AppleLanguages")', text,
                         'there is no Follow System: the key is never scrubbed, only re-asserted')
        window = text[text.index('func applyChoice'):text.index('func applyChoice') + 400]
        self.assertIn('kCFPreferencesAnyApplication', window,
                      'applyChoice reads the GLOBAL list only to append it behind the applied language, '
                      "exactly as System Settings does (the old systemTitle label reader is gone)")

    def test_stale_poison_is_healed_on_every_start(self):
        text = self.text
        heal = text.index('Self-healing defaults')
        self.assertIn('applyChoice()', text[heal:heal + 400],
                      'init: the AppleLanguages value is re-derived from the choice on every start')
        apply = text.index('func applyChoice')
        self.assertIn('let applied = resolvedTag', text[apply:apply + 200],
                      'a language choice always applies — English included, no switch decides')
        self.assertIn('system.filter { $0 != applied }', text[apply:apply + 400],
                      "the write matches System Settings' shape")
        self.assertIn('CFPreferencesAppSynchronize', text[apply:apply + 400],
                      'flushed, so the very next launch follows the applied language')
        self.assertIn('removeObject(forKey: "translation")', text,
                      'eraV5: the stored master switch is dropped once')

    def test_app_language_lists_exactly_what_ships(self):
        shipped = re.search(r'shippedTags: Set<String> = \[(.*?)\]', self.text, re.S).group(1)
        tags = set(re.findall(r'"([^"]+)"', shipped))
        folders = {p.name[:-len('.lproj')] for p in
                   (SOURCES / 'Resources' / 'localizations').glob('*.lproj')}
        self.assertEqual(tags, folders, 'the menu lists exactly the shipped tables')
        _, groups = catalog()
        catalog_tags = {tag for _, entries in groups for tag, *_ in entries}
        self.assertEqual(tags, tags & catalog_tags, 'every shipped language is in the catalog')
        self.assertGreaterEqual(len(tags), 30, 'every common language Minecraft ships, and more')

    def test_settings_revert_to_english(self):
        text = self.text
        self.assertIn('final class AppLanguageSettings', text)
        self.assertIn('App language', text)
        self.assertNotIn('GameLanguageSettings', text,
                         'the game-language setting is retired: Minecraft keeps its own choice')
        model = (SOURCES / 'LauncherModel.swift').read_text(encoding='utf-8')
        self.assertIn('AppLanguageSettings.shared.reset()', model)
        self.assertNotIn('GameLanguageSettings', model)
        self.assertNotIn('TranslationSettings', model, 'the master switch is gone (eraV5)')


class LanguagePanelWiringTests(unittest.TestCase):
    def test_the_retired_setting_is_gone_everywhere(self):
        for name in ('LauncherModel.swift', 'LauncherPreferences.swift', 'launcher_service.py'):
            source = (SOURCES / name).read_text(encoding='utf-8') if name.endswith('.swift') \
                else (ROOT / 'scripts' / name).read_text(encoding='utf-8')
            self.assertNotIn('BOM_GAME_LANG', source, name + ' no longer carries the retired setting')
        model = (SOURCES / 'LauncherModel.swift').read_text(encoding='utf-8')
        self.assertIn('env.merge(LauncherPowerSettings.shared.environment) { _, new in new }', model,
                      'the codebase merge pattern remains for real settings')

    def test_panel_exists(self):
        pages = (SOURCES / 'LauncherPages.swift').read_text(encoding='utf-8')
        self.assertIn('LauncherPanel(title: "LANGUAGE")', pages)
        self.assertIn('LanguageSettingsRows()', pages)

    def test_stale_era_choices_are_dropped_once(self):
        text = SWIFT.read_text(encoding='utf-8')
        self.assertIn('languageEraV4', text, 'app-language choices saved by earlier language builds drop once, '
                                             'so testers of the old menus land on the English default')
        era = text.index('languageEraV4')
        self.assertIn('removeObject(forKey: Self.key)', text[era:era + 200],
                      'the migration clears the saved app-language choice exactly once')
        self.assertIn('removeObject(forKey: Self.key)', text)
        self.assertIn('languageEraV5', text, 'the master-switch default drops once (eraV5)')


if __name__ == '__main__':
    unittest.main()
