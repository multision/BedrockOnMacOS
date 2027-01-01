"""The launcher's shipped translations: every <lang>.lproj carries the same keys, the keys are real
launcher literals, the build-time pipeline covers every direct language, and the packager installs
the tables where macOS reads them."""
import json
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS' / 'Resources' / 'localizations'
SOURCES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
PAIR = re.compile(r'^"((?:[^"\\]|\\.)+)" = "((?:[^"\\]|\\.)*)";$', re.M)
LANGS = {'en', 'zh-Hans', 'zh-Hant', 'zh-HK', 'ar', 'fr-CA', 'fr', 'es', 'es-MX', 'de', 'pt', 'pt-BR',
         'ja', 'ko', 'it', 'nl', 'pl', 'ru', 'uk', 'tr', 'sv', 'da', 'nb', 'fi',
         'cs', 'hu', 'ro', 'bg', 'el', 'he', 'hi', 'id', 'th', 'vi', 'sq'}
DERIVED_LANGS = {'zh-HK', 'fr-CA', 'es-MX', 'pt'}
DIALOG_KEY = 'Updating Language, Please Wait'


def unescape(text):
    return (text.replace('\\n', '\n').replace('\\r', '\r').replace('\\t', '\t')
            .replace('\\"', '"').replace('\\\\', '\\'))


def load(lang):
    text = (LOCALES / (lang + '.lproj') / 'Localizable.strings').read_text(encoding='utf-8')
    pairs = [(unescape(k), v) for k, v in PAIR.findall(text)]
    return dict(pairs), len(pairs)


class LauncherStringsTests(unittest.TestCase):
    def test_shipped_languages(self):
        folders = {p.name[:-len('.lproj')] for p in LOCALES.glob('*.lproj')}
        self.assertEqual(folders, LANGS)
        self.assertGreaterEqual(len(LANGS), 30)

    # Strings deliberately awaiting translation. Remove each one here when its locale tables are complete.
    RETIRED_TOGGLE_DETAIL = ('Off, the launcher shows exactly what it showed before: your Mac\'s language, '
                             'nothing applied, nothing fetched. On, the App language is applied to the whole app — '
                             'the launcher relaunches onto the Bedrock play screen in that language — strictly '
                             'using the translations the app ships, nothing downloaded.')
    RETIRED = {
        'Translation',
        'Language',
        'System',
        'IN MINECRAFT',
        RETIRED_TOGGLE_DETAIL,
        'General settings → Language has a master switch and two settings. Translation is off by default: off, the launcher is exactly what it was before — your Mac\'s language, nothing applied, nothing fetched. On, the App language applies to the whole app — window, menu bar and dialogs — strictly using the translations the launcher ships; nothing is downloaded. The menu starts with English, which applies English; picking a language relaunches the launcher at once, and it opens on the Bedrock play screen in that language. There is no Follow System.',
        'Game language is the language games start in, for every game launched from here. Games render only the languages they ship: the menu\'s IN MINECRAFT section lists the ones Minecraft, Dungeons and Legends carry, a language outside that section is marked not in Minecraft and stays on the game\'s default (usually English), the same as on Windows. Minecraft keeps its own in-game language setting, which wins once you change it there.',
        'The language games start in, when a game ships it — Minecraft\'s own languages are under IN MINECRAFT, and the rest of the menu marks what a game doesn\'t ship (it falls back to its default, the same as on Windows). Applies on the next launch.',
    }
    # Older renderer/runtime labels and help copy remain as inert keys in translated tables.
    RETIRED_RUNTIME_COPY = {
        'Blockintosh Wine 9.0',
        'Blockintosh Wine 9.0 · Wine 12.0-rc1 · FEX',
        'Blockintosh Wine 9.0 · Wine 12.0-rc1 · Rosetta',
        'Blockintosh’s own DirectX 12 and 11 renderer on Metal, with ray tracing and DLSS, for macOS 15 or later. New profiles start on it. Experimental: try GPTK if Minecraft won’t start.',
        'GPTK 3 is Apple’s Game Porting Toolkit 3. It needs macOS 15.4 or later, and new profiles start on it before macOS 27. Ray-traced worlds have rendered on it longest.',
        'GPTK 3 is Apple’s Game Porting Toolkit 3. It needs macOS 15.4 or later. Ray-traced worlds have rendered on it longest.',
        'GPTK 4 is Apple’s Game Porting Toolkit 4. It needs macOS 27 or later, and new profiles start on it there. Ray tracing on it is experimental. If menus look purple or see-through, keep Use Metal 3 fallback on.',
        'GPTK 4 is Apple’s Game Porting Toolkit 4. It needs macOS 27 or later. Ray tracing on it is experimental. If menus look purple or see-through, keep Use Metal 3 fallback on.',
        'Installing Blockintosh Wine 9.0',
        'Mullion is Blockintosh’s own DirectX 12 and 11 renderer on Metal, for macOS 15 or later, with ray tracing, DLSS and MetalFX upscaling. New profiles start on it. It’s experimental: if Minecraft won’t start, try a GPTK.',
        'The runtime applies to every profile, from the next launch. Each runtime keeps its own renderer and graphics settings; worlds and add-ons are shared between them. New players start on FEX on macOS 28 and later, and on Rosetta before that.',
    }
    PENDING = [        "(() => {\n    const content = document.getElementById('project-description');\n    if (!content) return;\n    let previous = -1;\n    const report = () => {\n        const height = Math.ceil(content.getBoundingClientRect().height);\n        if (height !== previous) {\n            previous = height;\n            window.webkit.messageHandlers.descriptionHeight.postMessage(height);\n        }\n    };\n    new ResizeObserver(report).observe(content);\n    window.addEventListener('load', report);\n    report();\n})();",
        "Automatic matches the factor: none at 1.5\u00d7, 10% at 1.75\u00d7 and 15% at 2\u00d7. Pick Off or an amount if you prefer. It only works with spatial upscaling on, from the next launch.",
        "DLL injection loads your own 64-bit Windows DLLs into Minecraft after it starts, in list order, after the wait you choose. Only add DLLs you trust; some servers don\u2019t allow client changes.",
        "General settings \u2192 Language has a master switch and two settings. Translation is off by default: off, the launcher is exactly what it was before \u2014 your Mac's language, nothing applied, nothing fetched. On, the App language applies to the whole app \u2014 window, menu bar and dialogs \u2014 strictly using the translations the launcher ships; nothing is downloaded. The menu starts with English, which applies English; picking a language relaunches the launcher at once, and it opens on the Bedrock play screen in that language. There is no Follow System.",
        "It applies to every profile. A build that really uses newer Gaming Services features still needs a Blockintosh update; the launch log says when that\u2019s the case.",
        "Most builds run on both runtimes; some only start on Rosetta with GPTK. Builds 0.16 to 1.0.0.16 have no mouse support in the game itself. Turning this off moves Install back to Release.",
        "Ray tracing (RTX) draws real reflections, shadows and light. This switch lets the renderer offer it to Minecraft; Minecraft still has to turn it on.",
        "The DLSS quality is the size DLSS renders at before upscaling to the window: Ultra Performance at a third, Performance at half, Balanced at 58% and Quality at two thirds. Lower is faster and softer.",
        "The frame limit is the most frames per second Minecraft draws; it\u2019s a ceiling, not a promise. Blockintosh paces frames itself and sets Minecraft\u2019s own frame-rate limits to Unlimited, so change it here rather than in Minecraft.",
        "The runtime applies to every profile, from the next launch. Each runtime keeps its own renderer and graphics settings; worlds and add-ons are shared between them. New players start on FEX on macOS 28 and later, and on Rosetta before that.",
        "They run on Rosetta with GPTK 4, GPTK 3 or Mullion, and on FEX with Mullion when this Blockintosh has the components. They have no ray tracing or DLSS; MetalFX spatial upscaling and the Metal HUD apply.",
        "Windows 10 Edition builds are the Minecraft for Windows releases from before the GDK version, 0.x included. With this on, Install a build shows them under WIN 10. Your Store account must own Minecraft for Windows; they sign in with the profile\u2019s Xbox account.",
        "CONTROLLERS",
        "Controller vibration",
        "Enables SDL’s extended Bluetooth reports for DualShock 4 and DualSense vibration. Applies on the next launch. These reports can affect non-SDL DirectInput apps until you power-cycle the controller.",
        "Applies to every Windows game version launched by Blockintosh. Java Edition and Minecraft for iOS use different controller systems; other controllers’ vibration is controlled by each game.",
    ]

    def test_every_table_supersets_the_human_core(self):
        # the 92 hand-made keys, pinned in tests/human-core.json so completing languages in
        # future runs can never silently move the reference
        core = set(json.load(open(ROOT / 'tests' / 'human-core.json', encoding='utf-8')))
        self.assertEqual(len(core), 92, 'the human core reference must stay the 92 hand keys')
        catalog = set(json.load(open(ROOT / 'scripts' / 'string-catalog.json', encoding='utf-8')))
        english = set(json.load(open(ROOT / 'scripts' / 'english-catalog.json', encoding='utf-8')))
        for lang in sorted(LANGS):
            keys = set(load(lang)[0])
            self.assertTrue(core <= keys, lang + ': the shared human core is intact')
            # retired keys live on as inert extras inside the tables: the master-switch family
            # and the game-language family (retired: Minecraft keeps its own in-game choice)
            allowed = core | catalog | english | self.RETIRED | self.RETIRED_RUNTIME_COPY
            self.assertTrue(keys <= allowed, lang + ': no orphan keys beyond the documented retired sets')
        self.assertTrue(english <= set(load('en')[0]), 'the English table covers every UI string and description')

    def test_completed_languages_cover_all_but_the_pending_strings(self):
        catalog = set(json.load(open(ROOT / 'scripts' / 'string-catalog.json', encoding='utf-8')))
        catalog.update(json.load(open(ROOT / 'scripts' / 'english-catalog.json', encoding='utf-8')))
        # every table is complete: DeepL (two Developer keys) finished 31, Argos finished vi/th/hi/ur
        translated = {'de', 'fr', 'es', 'it', 'nl', 'pt-BR', 'ja', 'ko', 'ru', 'pl', 'zh-Hans',
                      'tr', 'cs', 'sv', 'fr-CA', 'es-MX', 'pt', 'sq', 'zh-Hant', 'ar', 'uk',
                      'da', 'nb', 'fi', 'hu', 'ro', 'bg', 'el', 'he', 'id', 'zh-HK',
                      'vi', 'th', 'hi'}
        pending = set(self.PENDING)
        for lang in sorted(translated):
            missing = catalog - set(load(lang)[0]) - pending
            self.assertEqual(missing, set(), lang + f': {len(missing)} catalog keys missing')
        full = [lang for lang in sorted(LANGS) if not (catalog - set(load(lang)[0]) - pending)]
        self.assertGreaterEqual(len(full), 4, 'de, es, fr, it cover everything; en too')
        english, _ = load('en')
        self.assertTrue(catalog <= set(english), 'English identity covers the whole catalog')

    def test_coverage_and_values(self):
        for lang in sorted(LANGS):
            table, count = load(lang)
            self.assertGreaterEqual(count, 55, lang)
            for key, value in table.items():
                self.assertTrue(value.strip(), lang + ': ' + key)
                self.assertIsNone(re.search(r'(?<!\\)"', value), lang + ': ' + key + ' has an unescaped quote')
                self.assertNotIn('\n', value, lang + ': ' + key)

    def test_keys_are_launcher_literals(self):
        source = ' '.join(p.read_text(encoding='utf-8') for p in SOURCES.glob('*.swift'))
        table, _ = load('de')
        for key in ('App language', 'General settings', 'Install updates automatically',
                    'Check for updates', 'Battery saver', 'APP & STORAGE', 'LANGUAGE',
                    'Reset launcher', 'Storage & caches', 'Minecraft builds'):
            self.assertIn('"' + key + '"', source, 'literal must exist in the app: ' + key)
            self.assertIn(key, table)

    def test_packager_installs_lproj(self):
        packager = (ROOT / 'scripts' / 'build-native-app.py').read_text(encoding='utf-8')
        self.assertIn("Resources/localizations').glob('*.lproj')", packager)
        self.assertIn("bundle / 'Resources' / localization.name", packager)

    def test_prepare_source_regenerates_the_catalog(self):
        prepare = (ROOT / 'scripts' / 'prepare_source.sh').read_text(encoding='utf-8')
        self.assertIn('prepare-source-gui.swift', prepare, 'prepare_source.sh exposes its native GUI')
        self.assertIn('--update-language-tables', prepare, 'the script supports non-interactive table updates')
        self.assertIn('--skip-language-tables', prepare, 'the script supports skipping table updates')
        self.assertIn('--blood-build', prepare, 'the CLI can build the experimental Blood app')
        self.assertIn('scripts/build-blood-app.py', prepare, 'the Blood option packages the app with its backend')
        self.assertIn('artifacts/blood/toolchain/blood', prepare,
                      'the Blood build uses the compiler from its pinned artifacts path')
        installer = prepare.index('scripts/install-blood-toolchain.py')
        self.assertLess(installer, prepare.index('==> 1. Verifying'),
                        'the pinned compiler is installed before source preparation starts')
        self.assertIn('blockintosh.main -o "$BLOOD_BACKEND"', prepare,
                      'the Blood option compiles the experimental backend before packaging')
        self.assertIn('--check-existing', prepare,
                      'an existing Blood app is skipped only after its packaged backend is verified')
        self.assertIn('.incomplete-$BLOOD_APP_STAMP', prepare,
                      'an incomplete Blood app is quarantined rather than mistaken for a successful export')
        self.assertIn('Choice [2]: ', prepare, 'the CLI asks for a translation engine before building')
        self.assertIn('ArgosTranslate (faster)', prepare, 'the CLI offers the faster Argos engine')
        self.assertIn('Apple Translate (native, with Argos fallback)', prepare,
                      'the CLI offers native Apple translation with a fallback')
        self.assertIn('TRANSLATION_ENGINE="apple"', prepare,
                      'non-interactive builds default to Apple Translate when no engine was selected')
        self.assertIn('PREPARE_SOURCE_GUI', prepare, 'the GUI gets a visible prompt despite piped stdin')
        self.assertIn('ensure_apple_translation_harness', prepare,
                      'language updates install the Apple harness before invoking the translator')
        self.assertIn('swiftc -O "$source" -o "$temporary"', prepare,
                      'a missing or stale translation harness is compiled automatically')
        self.assertIn('ensure_argos_translation_runtime', prepare,
                      'language updates detect and prepare the Argos fallback runtime')
        self.assertIn("import torch; import argostranslate.package, argostranslate.translate", prepare,
                      'Argos readiness includes the Torch dependency used by the fallback')
        self.assertIn('python3 -m venv --system-site-packages "$venv"', prepare,
                      'missing translation dependencies are isolated from the system Python')
        self.assertIn('"$argos_python" -m pip install argostranslate torch', prepare,
                      'missing Argos and Torch dependencies install into the translation environment')
        self.assertIn('translate-catalog.py" --needs-translation', prepare,
                      'completed tables skip translation engine setup and first-run model installation')
        self.assertIn('XDG_DATA_HOME="$translation_artifacts/data"', prepare,
                      'Argos model storage is redirected to project artifacts')
        self.assertIn('XDG_CACHE_HOME="$translation_artifacts/cache"', prepare,
                      'Argos model downloads and cache stay under project artifacts')
        self.assertIn('ARGOS_PACKAGES_DIR="$translation_artifacts/data/argos-translate/packages"', prepare,
                      'installed language models are stored beneath artifacts')
        self.assertIn('python3 "$ROOT/scripts/translate-catalog.py" --local all', prepare,
                      'Apple Translate runs before Argos dependencies are needed')
        self.assertIn('Installing Argos only for languages Apple Translate could not complete', prepare,
                      'the large Argos runtime installs only when native translation needs its fallback')
        self.assertIn('"$TRANSLATION_PYTHON" "$ROOT/scripts/translate-catalog.py" --argos all', prepare,
                      'the Argos fallback uses the runtime whose dependencies were verified')
        self.assertIn('from launcher_paths import ENGINE, engine_root', prepare,
                      'build tools use the same canonical runtime as the launcher')
        self.assertIn('build-gameinput.py" --engine "$ENGINE"', prepare,
                      'GameInput receives the runtime where prepare_source staged widl')
        self.assertLess(prepare.index('scripts/gdk_cache.py" install'), prepare.index('build-intel-app.py'),
                        'the committed GDK runtime is installed before the Intel app build')
        gui = (ROOT / 'scripts' / 'prepare-source-gui.swift').read_text(encoding='utf-8')
        self.assertIn('Time Elapsed:', prepare, 'the terminal footer shows elapsed preparation time')
        self.assertIn('Time Remaining:', prepare, 'the terminal footer estimates remaining time')
        self.assertIn('PREPARE_STAGE_WEIGHTS=', prepare, 'the terminal ETA follows preparation stages')
        self.assertIn('Time Elapsed:', gui, 'the GUI shows elapsed time beneath its progress indicator')
        self.assertIn('Time Remaining:', gui, 'the GUI estimates remaining time beneath its progress indicator')
        self.assertIn('consumeProgressMarkers', gui, 'the GUI ETA advances with build stages')
        self.assertIn('Build App in Blood language (experimental)', gui,
                      'the GUI exposes the experimental Blood app option')
        self.assertIn('arguments.append("--blood-build")', gui,
                      'the GUI forwards the Blood app option to the preparation script')
        self.assertIn('Cancel build', gui, 'the GUI exposes a cancel control')
        self.assertIn('Darwin.kill(-processGroup, SIGTERM)', gui,
                      'cancel stops the isolated build process group, not only the shell')
        self.assertIn('logView.backgroundColor = .textBackgroundColor', gui,
                      'the log background follows the system appearance')
        self.assertIn('.foregroundColor: NSColor.textColor', gui,
                      'log text uses the matching adaptive foreground color')
        self.assertIn('Copy log', gui, 'the GUI can copy build output for troubleshooting')
        self.assertIn('followOutput', gui, 'new output does not pull the view away from a scrolled-up reader')
        self.assertIn('task.standardInput = input', gui, 'GUI answers the language question through stdin')
        self.assertIn('languageAnswer = languageButton.state == .on ? "Y" : "N"', gui,
                      'the language checkbox maps directly to the requested Y or N input')
        self.assertIn('translationEnginePopup.addItems(withTitles:', gui,
                      'the GUI offers both translation engines before starting preparation')
        self.assertIn('arguments.append("--translation-engine=\\(translationEngine)")', gui,
                      'the GUI passes the selected engine to prepare_source.sh')
        self.assertIn("['/bin/bash'] + sys.argv[1:]", gui,
                      'the GUI invokes the shell script with its options as actual arguments')
        self.assertIn('generate-string-catalog.py', prepare,
                      'every source preparation rebuilds the translatable catalog before the app builds')
        self.assertIn('generate-english-catalog.py', prepare,
                      'every source preparation extracts every English UI string and description')
        # step 10 exports the English identity table, then asks whether to check & verify the tables
        self.assertIn('translate-catalog.py" --export-en', prepare, 'en.lproj is exported fresh every run')
        self.assertIn('Do you want to check & verify Language tables are up-to-date?', prepare)
        self.assertIn('--local', prepare, 'Apple choice uses the local pipeline with Argos fallback')
        self.assertIn('--argos', prepare, 'Argos choice uses the Argos-only pipeline')
        self.assertIn('--verify', prepare, 'yes: coverage is verified')
        self.assertIn('Languages may not be up-to-date. Continue anyway?', prepare,
                      'no: a confirmation warns that tables may lag the catalog')
        self.assertIn('break 2', prepare, 'confirming the warning skips the rest of step 10')
        self.assertIn('TABLES_SKIP', prepare, 'declining loops back to the first question')

    def test_pipeline_covers_every_direct_language(self):
        pipeline = (ROOT / 'scripts' / 'translate-catalog.py').read_text(encoding='utf-8')
        plan = re.search(r'PLAN = \{(.*?)\}', pipeline, re.S).group(1)
        for lang in sorted(LANGS - DERIVED_LANGS - {'en'}):  # en is the source: identity table, never translated
            self.assertIn(f"'{lang}'", plan, lang + ' is a direct build-time target')
        derived = (ROOT / 'scripts' / 'translate-catalog.py').read_text(encoding='utf-8')
        for lang in sorted(DERIVED_LANGS):
            self.assertIn(f"'{lang}': (", derived, lang + ' derives from its base table')

    def test_every_shipped_language_is_in_the_catalog(self):
        language = (SOURCES / 'Language.swift').read_text(encoding='utf-8')
        catalog_tags = re.findall(r'lang\("([^"]+)"', language)
        for lang in sorted(LANGS):
            self.assertIn(lang, catalog_tags, lang)

    def test_the_native_menu_bar_translates(self):
        standard = ['About %@', 'Settings…', 'Quit %@', 'Hide %@', 'Hide Others', 'Show All', 'Services',
                    'Bring All to Front', 'Close', 'Minimize', 'Zoom', 'Cut', 'Copy', 'Paste', 'Undo', 'Redo',
                    'Select All', 'Enter Full Screen', 'Exit Full Screen', 'Help']
        own = ['Navigate', 'Set Up Blockintosh…', 'The Editor', 'Open Game Folder', 'Check for Updates…',
               'Activity', 'Game Settings', 'General Settings', 'Manage accounts…', 'Manage profiles…', 'Builds']
        for lang in sorted(LANGS):
            table, _ = load(lang)
            for key in standard + own:
                self.assertIn(key, table, lang + ': ' + key)
        english, _ = load('en')
        for key in standard + own:
            self.assertEqual(english[key], key, 'English is the identity table: ' + key)

    def test_the_wait_dialog_is_translated_everywhere(self):
        for lang in sorted(LANGS):
            table, _ = load(lang)
            self.assertIn(DIALOG_KEY, table, lang)
            if lang != 'en':  # English is the identity table — its value IS the English key
                self.assertNotEqual(table[DIALOG_KEY], DIALOG_KEY, lang)


if __name__ == '__main__':
    unittest.main()
