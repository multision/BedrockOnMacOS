"""The build-time translation pipeline is fully OFFLINE: Apple's native engine first, the local
Argos engine as fallback, copy languages derived for free. The online APIs (Google, DeepL) are
scrapped — this file proves they stay scrapped, and that the local machinery actually works
(deterministically, with a fake harness — no network, no models)."""
import importlib.util
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('tc', ROOT / 'scripts' / 'translate-catalog.py')


def load():
    module = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(module)
    return module


class FakeHarness:
    """Stands in for the compiled apple-translate binary: echoes each input reversed."""

    def __init__(self):
        self.requests = []

    def __call__(self, argv, input=None, capture_output=False):
        self.requests.append(json.loads(input.decode('utf-8')))
        out = json.dumps([s[::-1] for s in self.requests[-1]['strings']])
        result = io.BytesIO(out.encode('utf-8'))
        return type('R', (), {'stdout': result.getvalue(), 'stderr': b''})()


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.tc = load()
        self.tc.CACHE = self.tmp / 'cache'
        self.tc.strings_path = lambda lang: self.tmp / (lang + '.strings')
        # probe keys must be OUTSIDE the pinned human core (core keys are never re-rendered)
        core = set(json.load(open(ROOT / 'tests' / 'human-core.json', encoding='utf-8')))
        catalog = json.load(open(ROOT / 'scripts' / 'string-catalog.json', encoding='utf-8'))
        import re as _re
        self.tc.CATALOG = sorted(k for k in catalog if k not in core and _re.search('[A-Za-z]{4}', k))[:3]
        # a fake compiled harness, so the Apple branch is the one that runs
        self.bin = self.tmp / 'apple-translate'
        self.bin.write_text('#!/bin/sh\n')
        self.bin.chmod(0o755)
        self.tc.APPLE_BIN = str(self.bin)

    def test_export_english_writes_the_identity_table(self):
        core = set(json.load(open(ROOT / 'tests' / 'human-core.json', encoding='utf-8')))
        catalog = json.load(open(ROOT / 'scripts' / 'string-catalog.json', encoding='utf-8'))
        english = set(json.load(open(ROOT / 'scripts' / 'english-catalog.json', encoding='utf-8')))
        self.tc.CATALOG = catalog  # the probe fixture in setUp swaps this; the export runs on the real one
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(self.tc.export_english())
        expected_keys = set(catalog) | core | english
        self.assertIn(f'en: exported {len(expected_keys)} identity strings', out.getvalue())
        rows = dict(re.findall(r'^"((?:[^"\\]|\\.)+)" = "((?:[^"\\]|\\.)*)";$', (self.tmp / 'en.strings').read_text(encoding='utf-8'), re.M))
        self.assertEqual(set(rows), {self.tc.strings_escape(k) for k in expected_keys},
                         'the identity table covers catalog + every UI string/description + menu keys')
        self.assertTrue(all(v == k for k, v in rows.items()), 'every value is its own key (identity)')

    def test_translation_catalog_includes_the_full_english_ui_catalog(self):
        tc = load()
        english = set(json.load(open(ROOT / 'scripts' / 'english-catalog.json', encoding='utf-8')))
        self.assertTrue(english <= set(tc.CATALOG), 'all extracted UI strings and descriptions enter translation')

    def test_argos_all_expands_to_every_direct_language(self):
        tc = load()
        self.assertEqual(tc.requested_languages(['--argos', 'all']), sorted(tc.PLAN))
        self.assertEqual(tc.requested_languages(['--local', 'all']), sorted(tc.PLAN))
        self.assertEqual(tc.requested_languages(['--argos', 'bg']), ['bg'])

    def test_completed_tables_do_not_require_translation_runtime(self):
        self.tc.CATALOG = ['First key', 'Second key']
        loaded = []

        def human(lang):
            loaded.append(lang)
            return {'First key': 'Uno', 'Second key': 'Dos'} if lang == 'fr' else {'First key': 'Ein'}

        self.tc.human = human
        self.assertEqual(self.tc.languages_needing_translation(['fr', 'de']), ['de'])
        self.assertEqual(loaded, ['fr', 'de'], 'each existing table is read once, not once per string')

    def test_argos_models_and_caches_are_redirected_under_artifacts(self):
        with patch.dict(self.tc.os.environ, {
            'XDG_CONFIG_HOME': '/tmp/user-config',
            'XDG_DATA_HOME': '/tmp/user-data',
            'XDG_CACHE_HOME': '/tmp/user-cache',
            'ARGOS_PACKAGES_DIR': '/tmp/user-models',
        }):
            self.tc.configure_argos_paths()
            artifacts = ROOT / 'artifacts' / 'translation'
            self.assertEqual(Path(self.tc.os.environ['XDG_CONFIG_HOME']), artifacts / 'config')
            self.assertEqual(Path(self.tc.os.environ['XDG_DATA_HOME']), artifacts / 'data')
            self.assertEqual(Path(self.tc.os.environ['XDG_CACHE_HOME']), artifacts / 'cache')
            self.assertEqual(Path(self.tc.os.environ['ARGOS_PACKAGES_DIR']),
                             artifacts / 'data' / 'argos-translate' / 'packages')

    def test_strings_tables_round_trip_quoted_and_multiline_keys_and_values(self):
        key = 'A "quoted" label' + '\n' + 'with a second line'
        value = 'Une "valeur"' + '\n' + 'avec une seconde ligne\\nand a slash \\'
        actual_newline_key = 'First line' + chr(10) + 'Second line'
        actual_newline_value = 'Translated first line' + chr(10) + 'translated second line'
        self.tc.CATALOG = [key, actual_newline_key]
        self.tc.LOCALES = self.tmp
        self.tc.strings_path = lambda lang: self.tmp / (lang + '.lproj') / 'Localizable.strings'
        self.tc.strings_path('roundtrip').parent.mkdir()
        self.tc.write_table('roundtrip', {key: value, actual_newline_key: actual_newline_value})
        self.assertEqual(self.tc.human('roundtrip'),
                         {key: value, actual_newline_key: actual_newline_value})

    def test_the_pipeline_has_no_network_engine_left(self):
        source = (ROOT / 'scripts' / 'translate-catalog.py').read_text(encoding='utf-8')
        for host in ('deepl', 'googleapis', 'clients5', 'translate.google', 'urllib'):
            self.assertNotIn(host, source, f'the online path {host} is scrapped for good')

    def test_apple_runs_first_and_writes_the_table(self):
        fake = FakeHarness()
        self.tc.subprocess.run = fake
        self.tc.human = lambda lang: {}
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(self.tc.translate_local('de'))
        self.assertEqual(fake.requests[0]['target'], 'de', 'Apple is the first engine tried')
        rows = dict(re.findall(r'^"([^"]+)" = "([^"]*)";$', (self.tmp / 'de.strings').read_text(encoding='utf-8'), re.M))
        self.assertEqual(set(rows), set(self.tc.CATALOG), 'the merged table covers exactly the catalog')
        self.assertEqual(rows[self.tc.CATALOG[0]], self.tc.CATALOG[0][::-1], 'the harness answer lands in the table')
        self.assertFalse((self.tc.CACHE / 'de.json').exists(), 'the checkpoint is cleared on success')

    def test_apple_uses_one_native_process_for_a_full_language_catalog(self):
        self.tc.CATALOG = [f'Preference setting {index}' for index in range(401)]
        self.tc.human = lambda lang: {}
        fake = FakeHarness()
        self.tc.subprocess.run = fake
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.tc.translate_apple('de'))
        self.assertEqual(len(fake.requests), 1, 'one warm TranslationSession serves the whole catalog')
        self.assertEqual(len(fake.requests[0]['strings']), len(self.tc.CATALOG))

    def test_apple_languages_run_as_independent_warm_sessions(self):
        self.tc.human = lambda lang: {}
        fake = FakeHarness()
        self.tc.subprocess.run = fake
        with redirect_stdout(io.StringIO()):
            results = self.tc.translate_apple_batch(['de', 'fr'])
        self.assertEqual(results, {'de': True, 'fr': True})
        self.assertEqual({request['target'] for request in fake.requests}, {'de', 'fr'})

    def test_a_complete_table_is_never_touched_without_refresh(self):
        # hand-polished edits must survive future runs: a complete table is a no-op...
        self.tc.human = lambda lang: {k: 'hand edit' for k in self.tc.CATALOG}
        fake = FakeHarness()
        self.tc.subprocess.run = fake
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(self.tc.translate_apple('de'))
        self.assertEqual(fake.requests, [], 'nothing is re-sent for a complete table')
        self.assertIn('already complete', out.getvalue())
        # ...and --refresh is the explicit, core-preserving re-render
        self.tc.human = lambda lang: dict.fromkeys(self.tc.CATALOG, 'old engine')
        fake = FakeHarness()
        self.tc.subprocess.run = fake
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.tc.translate_apple('de', refresh=True))
        self.assertEqual(sorted(k for r in fake.requests for k in r['strings']), sorted(self.tc.CATALOG))
        rows = dict(re.findall(r'^"([^"]+)" = "([^"]*)";$', (self.tmp / 'de.strings').read_text(encoding='utf-8'), re.M))
        self.assertEqual(set(rows.values()), {k[::-1] for k in self.tc.CATALOG},
                         'refresh re-renders the non-core strings (the fake harness echoes each key reversed)')
        self.assertNotIn('old engine', set(rows.values()), 'the old engine value is gone after refresh')

    def test_a_failed_apple_run_falls_back_to_argos(self):
        calls = []
        self.tc.translate_apple = lambda lang: calls.append(('apple', lang)) or False
        self.tc.translate_argos = lambda lang: calls.append(('argos', lang)) or True
        self.tc.translate_apple.__name__ = 'translate_apple'
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(self.tc.translate_local('th'))
        self.assertEqual([e for e, _ in calls], ['apple', 'argos'], 'Apple first, Argos on failure')

    def test_missing_argos_dependency_fails_with_an_install_hint_not_a_traceback(self):
        import builtins
        original_import = builtins.__import__

        def without_torch(name, *args, **kwargs):
            if name == 'torch':
                raise ModuleNotFoundError("No module named 'torch'", name='torch')
            return original_import(name, *args, **kwargs)

        out = io.StringIO()
        with patch('builtins.__import__', side_effect=without_torch), redirect_stdout(out):
            self.assertFalse(self.tc.translate_argos('th'))
        self.assertIn('Argos dependencies are unavailable', out.getvalue())
        self.assertIn('pip install argostranslate torch', out.getvalue())

    def test_argos_torch_configuration_is_safe_and_idempotent(self):
        from types import SimpleNamespace
        load_calls = []

        def original_load(*args, **kwargs):
            load_calls.append(kwargs)
            return 'loaded'

        torch = SimpleNamespace(
            backends=SimpleNamespace(mkldnn=SimpleNamespace(enabled=True)),
            load=original_load,
        )
        with patch.object(self.tc.sys, 'platform', 'darwin'):
            self.tc.configure_argos_torch(torch)
            first_wrapper = torch.load
            self.tc.configure_argos_torch(torch)
        self.assertFalse(torch.backends.mkldnn.enabled)
        self.assertIs(torch.load, first_wrapper, 'repeated locale setup must not stack torch.load wrappers')
        self.assertEqual(torch.load('weights', weights_only=True), 'loaded')
        self.assertFalse(load_calls[0]['weights_only'], 'legacy Argos checkpoints use the compatible load mode')
        with patch.object(self.tc.sys, 'platform', 'linux'):
            torch.backends.mkldnn.enabled = True
            self.tc.configure_argos_torch(torch)
        self.assertTrue(torch.backends.mkldnn.enabled, 'non-macOS platforms retain their default backend')

    def test_argos_batching_keeps_sentence_and_paragraph_boundaries(self):
        import sys
        from types import ModuleType, SimpleNamespace

        class FakeITranslation:
            @staticmethod
            def split_into_paragraphs(text):
                return text.split('\n')

            @staticmethod
            def combine_paragraphs(paragraphs):
                return '\n'.join(paragraphs)

        class FakeTokenizer:
            @staticmethod
            def encode(text):
                return list(text)

            @staticmethod
            def decode(tokens):
                return ''.join(tokens)

        class FakeSentencizer:
            @staticmethod
            def split_sentences(text):
                parts = text.split('|')
                return [part + ('|' if index < len(parts) - 1 else '')
                        for index, part in enumerate(parts)]

        class FakeTranslator:
            def translate_batch(self, tokenized, **kwargs):
                return [SimpleNamespace(hypotheses=[[token.upper() for token in tokens]])
                        for tokens in tokenized]

        argos = ModuleType('argostranslate')
        argos.__path__ = []
        translate = ModuleType('argostranslate.translate')
        translate.ITranslation = FakeITranslation
        settings = ModuleType('argostranslate.settings')
        settings.batch_size = 32
        settings.beam_size = 1
        underlying = SimpleNamespace(
            pkg=SimpleNamespace(tokenizer=FakeTokenizer(), target_prefix=''),
            sentencizer=FakeSentencizer(),
            translator=FakeTranslator(),
        )
        with patch.dict(sys.modules, {
            'argostranslate': argos,
            'argostranslate.translate': translate,
            'argostranslate.settings': settings,
        }):
            actual = self.tc.translate_argos_batch(
                SimpleNamespace(underlying=underlying), ['\n\nfirst|second\nthird', 'fourth'])
        self.assertEqual(actual, ['FIRST|SECOND\nTHIRD', 'FOURTH'])

    def test_argos_model_downloads_are_parallel_and_deduplicated(self):
        from types import SimpleNamespace
        events = []

        class FakeModel:
            def __init__(self, code):
                self.from_code = 'en'
                self.to_code = code

            def download(self):
                events.append(('download', self.to_code))
                return self.to_code

        class FakePackages:
            def get_available_packages(self):
                return [FakeModel(code) for code in ('es', 'fr', 'zh')]

            def install_from_path(self, path):
                events.append(('install', path))

        class FakeLanguages:
            def get_installed_languages(self):
                return [SimpleNamespace(code='en')]

        self.tc.human = lambda lang: {}
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.tc.prepare_argos_models(
                ['es', 'fr', 'zh-Hans', 'zh-Hant'], FakePackages(), FakeLanguages()))
        downloaded = sorted(code for action, code in events if action == 'download')
        installed = sorted(code for action, code in events if action == 'install')
        self.assertEqual(downloaded, ['es', 'fr', 'zh'], 'shared language codes fetch one Argos model')
        self.assertEqual(installed, downloaded)
        first_install = next(i for i, event in enumerate(events) if event[0] == 'install')
        self.assertTrue(all(event[0] == 'download' for event in events[:first_install]),
                        'all parallel downloads finish before serialized package installation')

    def test_an_interrupted_run_resumes_from_the_checkpoint(self):
        fake = FakeHarness()
        self.tc.subprocess.run = fake
        self.tc.human = lambda lang: {}
        self.tc.CACHE.mkdir(parents=True, exist_ok=True)
        done = {self.tc.CATALOG[0]: 'vorher übersetzt', self.tc.CATALOG[1]: 'vorher übersetzt'}
        (self.tc.CACHE / 'de.json').write_text(json.dumps(done, ensure_ascii=False), encoding='utf-8')
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(self.tc.translate_apple('de'))
        requested = [k for r in fake.requests for k in r['strings']]
        self.assertEqual(requested, [self.tc.CATALOG[2]],
                         'only the strings missing from the checkpoint are sent')

    def test_argos_translation_workers_preserve_each_language_result(self):
        calls = []

        def fake_translate(lang, model_ready=False, runtime=None):
            calls.append((lang, model_ready, runtime))
            return lang != 'ru'

        self.tc.translate_argos = fake_translate
        results = self.tc.translate_argos_languages(['de', 'fr', 'ru'], object())
        self.assertEqual(results, {'de': True, 'fr': True, 'ru': False})
        self.assertEqual({lang for lang, _, _ in calls}, {'de', 'fr', 'ru'})
        self.assertTrue(all(ready for _, ready, _ in calls))

    def test_human_keys_load_from_the_shipped_lproj_tables(self):
        # regression: human() once looked for localizations/<lang>/ (no .lproj), found nothing,
        # and a completed run would have silently discarded every human translation
        tc = load()
        human = tc.human('de')
        self.assertGreaterEqual(len(human), 2000, 'the completed German table loads in full')
        self.assertEqual(human.get('Play'), 'Spielen', 'human translations are read verbatim')
        self.assertGreaterEqual(len(tc.human('en')), 2000, 'English identity covers the catalog too')
        source = (ROOT / 'scripts' / 'translate-catalog.py').read_text(encoding='utf-8')
        self.assertIn("LOCALES / (lang + '.lproj') / 'Localizable.strings'", source,
                      'the loader addresses the shipped .lproj folders')

    def test_repo_tables_are_never_a_test_sandbox(self):
        real = (ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
                / 'Resources' / 'localizations' / 'de.lproj' / 'Localizable.strings').read_text(encoding='utf-8')
        self.assertNotIn('-ok"', real, 'the shipped table stays real')


if __name__ == '__main__':
    unittest.main()
