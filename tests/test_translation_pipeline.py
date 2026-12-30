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
        self.tc.CATALOG = catalog  # the probe fixture in setUp swaps this; the export runs on the real one
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertTrue(self.tc.export_english())
        expected = len(set(catalog) | core)
        self.assertIn(f'en: exported {expected} identity strings', out.getvalue())
        rows = dict(re.findall(r'^"([^"]+)" = "([^"]*)";$', (self.tmp / 'en.strings').read_text(encoding='utf-8'), re.M))
        self.assertEqual(set(rows), set(catalog) | core, 'the identity table covers catalog + menu keys')
        self.assertTrue(all(v == k for k, v in rows.items()), 'every value is its own key (identity)')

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
