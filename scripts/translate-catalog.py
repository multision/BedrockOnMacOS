"""Translates the launcher's whole string catalog at BUILD TIME — fully offline. There is no
network engine anymore: the online APIs (Google, DeepL) are scrapped. Every language is
completed locally, in this order:

  1. Apple's native Translation framework (scripts/apple-translate.swift, compiled once on the
     Mac) — offline, unlimited, the best quality. Used for every language it carries.
  2. The local Argos engine (ctranslate2 models) — the fallback for languages Apple does not
     carry, and for Macs below macOS 26.
  3. Copy languages (zh-HK, fr-CA, es-MX, pt) derive from their completed base table, with
     their own human keys re-applied on top.

Human-maintained keys in each .lproj always win (the pinned 92-key core, menu-bar strings),
runs are checkpointed to .mt-cache so any interrupted run resumes exactly where it stopped,
and a merged table replaces the .lproj only when it covers the catalog 100%.

    python3 scripts/translate-catalog.py lang1 lang2 ...   # Apple first, Argos fallback
    python3 scripts/translate-catalog.py --apple lang...   # force Apple's engine only
    python3 scripts/translate-catalog.py --apple lang --refresh   # re-render a complete table
    python3 scripts/translate-catalog.py --argos lang...   # force the Argos engine only
    python3 scripts/translate-catalog.py --local all       # every direct language, locally
    python3 scripts/translate-catalog.py --derive          # build the copy languages
    python3 scripts/translate-catalog.py --export-en       # re-export the English identity table (every UI string)
    python3 scripts/translate-catalog.py --verify          # coverage report
"""
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS' / 'Resources' / 'localizations'
CACHE = Path(os.environ.get('MT_CACHE', str(ROOT / '.mt-cache')))
APPLE_BIN = os.environ.get('APPLE_TRANSLATE_BIN', str(ROOT / 'scripts' / 'apple-translate'))
# Keep each target language in one native process/session; Swift internally submits safe batches of 100.
APPLE_CHUNK = 4000
APPLE_LANGUAGE_WORKERS = 2
ARGOS_DOWNLOAD_WORKERS = 4
ARGOS_TRANSLATION_WORKERS = min(2, max(1, (os.cpu_count() or 1) // 2))
ARGOS_TRANSLATION_BATCH = 256
PAIR = re.compile(r'^"((?:[^"\\]|\\.)*)" = "((?:[^"\\]|\\.)*)";$', re.M)


def load_catalog():
    keys = set(json.loads((ROOT / 'scripts' / 'string-catalog.json').read_text(encoding='utf-8')))
    extra_path = ROOT / 'scripts' / 'english-catalog.json'
    if extra_path.exists():
        keys.update(json.loads(extra_path.read_text(encoding='utf-8')))
    return sorted(keys)


CATALOG = load_catalog()

# the direct languages (copy languages are in DERIVED)
PLAN = {'zh-Hans', 'zh-Hant', 'ar', 'fr', 'es', 'de', 'pt-BR', 'ja', 'ko', 'it', 'nl', 'pl',
        'ru', 'uk', 'tr', 'sv', 'da', 'nb', 'fi', 'cs', 'hu', 'ro', 'bg', 'el', 'he', 'hi',
        'id', 'th', 'vi', 'sq'}
# copy languages -> (base table, keep own human keys)
DERIVED = {
    'zh-HK': ('zh-Hant', True), 'fr-CA': ('fr', True), 'es-MX': ('es', True), 'pt': ('pt-BR', True),
}
NOTES = {
    'zh-HK': 'Shares the Traditional table, as macOS zh-HK does.',
    'fr-CA': 'Full table; Canadian French refinements over the French table.',
    'es-MX': 'Full table; Mexican Spanish refinements over the Spanish table.',
    'pt': 'Full table; European Portuguese refinements over the Brazilian table.',
}


def strings_unescape(value):
    """Decode the escaped string bodies used by Apple's .strings property-list format."""
    escapes = {'n': '\n', 'r': '\r', 't': '\t', 'b': '\b', 'f': '\f', 'v': '\v',
               '"': '"', "'": "'", '\\': '\\'}
    out = []
    i = 0
    while i < len(value):
        if value[i] != '\\' or i + 1 == len(value):
            out.append(value[i])
            i += 1
            continue
        code = value[i + 1]
        if code in escapes:
            out.append(escapes[code])
            i += 2
        elif code in ('u', 'U') and re.fullmatch(r'[0-9a-fA-F]{4}', value[i + 2:i + 6]):
            out.append(chr(int(value[i + 2:i + 6], 16)))
            i += 6
        elif code in '01234567':
            match = re.match(r'[0-7]{1,3}', value[i + 1:])
            out.append(chr(int(match.group(), 8)))
            i += 1 + len(match.group())
        else:
            # Match Apple's legacy treatment of an escaped unknown character.
            out.append(code)
            i += 2
    return ''.join(out)


def parse_strings(text):
    return {strings_unescape(key): strings_unescape(value) for key, value in PAIR.findall(text)}


def human(lang):
    # the shipped table: localizations/<lang>.lproj — the .lproj extension is part of the path
    path = LOCALES / (lang + '.lproj') / 'Localizable.strings'
    if not path.exists():
        return {}
    return parse_strings(path.read_text(encoding='utf-8'))


def strings_path(lang):
    return LOCALES / (lang + '.lproj') / 'Localizable.strings'


def write_table(lang, table):
    # every catalog key must be covered; human-only keys (the AppKit menu bar: Copy, About %@, …)
    # are legitimate extras — the catalog is a subset, never exactly equal
    missing = [k for k in CATALOG if k not in table]
    assert not missing, f'{lang}: {len(missing)} catalog keys missing, e.g. {missing[:3]}'
    lines = [f'"{strings_escape(k)}" = "{strings_escape(table[k])}";'
             for k in sorted(table)]
    note = NOTES.get(lang, 'Complete table — every UI string, translated at build time.')
    header = (f'/* {lang} — LauncherLanguage. Keys are the launcher\'s English literals. {note} '
              f'Human-maintained keys are kept verbatim; the rest were translated from the catalog. */')
    strings_path(lang).write_text(header + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')


def _checkpoint(table, lang):
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / (lang + '.json')).write_text(
        json.dumps({k: v for k, v in table.items() if k in CATALOG}, ensure_ascii=False), encoding='utf-8')


def _load_progress(lang, table):
    checkpoint = CACHE / (lang + '.json')
    if checkpoint.exists():
        table.update(json.loads(checkpoint.read_text(encoding='utf-8')))
    return table


def translate_apple(lang, refresh=False):
    # Apple's native Translation framework (macOS 26+): offline, unlimited, best quality.
    # Needs scripts/apple-translate compiled once on the Mac:
    #   swiftc -O scripts/apple-translate.swift -o scripts/apple-translate
    # Tops up only the keys a table is missing — existing values (machine or hand-edited) are
    # never touched. Re-rendering a complete table is opt-in: --refresh replaces every
    # non-core string (a quality upgrade over an older engine); the pinned 92-key human
    # core stays verbatim either way.
    protected = {'Translation', 'English'}
    core_path = ROOT / 'tests' / 'human-core.json'
    if core_path.exists():
        protected |= set(json.loads(core_path.read_text(encoding='utf-8')))
    table = _load_progress(lang, human(lang))
    missing = [k for k in CATALOG if k not in table]
    if not missing and not refresh:
        print(f'{lang}: already complete ({len(table)} strings) — nothing to top up. '
              f'Pass --refresh to re-render the non-core strings (hand edits to them would be replaced).', flush=True)
        return True
    if not missing:
        missing = [k for k in CATALOG if k not in protected]
    print(f'{lang} (Apple en->{lang}): {len(table)} in table, {len(missing)} to translate', flush=True)
    done = 0
    for start in range(0, len(missing), APPLE_CHUNK):
        keys = missing[start:start + APPLE_CHUNK]
        masked_keys = []
        spots_by_key = []
        for k in keys:
            spots = re.findall(r'%[a-zA-Z0-9@]{1,5}', k)
            masked = k
            for i, spot in enumerate(spots):
                masked = masked.replace(spot, f'[[{i}]]', 1)  # indexed: two specs never collide
            masked_keys.append(masked)
            spots_by_key.append(spots)
        payload = json.dumps({'target': lang, 'strings': masked_keys}, ensure_ascii=False).encode('utf-8')
        proc = subprocess.run([APPLE_BIN], input=payload, capture_output=True)
        try:
            values = json.loads(proc.stdout.decode('utf-8'))
            assert isinstance(values, list) and len(values) == len(keys)
        except Exception:
            print(f'{lang}: Apple engine failed: {proc.stdout.decode("utf-8", "replace")[:200]} '
                  f'{proc.stderr.decode("utf-8", "replace")[:200]}', flush=True)
            print('compile it on the Mac with: swiftc -O scripts/apple-translate.swift -o scripts/apple-translate',
                  flush=True)
            return False
        for k, v, spots in zip(keys, values, spots_by_key):
            for i, spot in enumerate(spots):
                v = re.sub(rf'\[\[\s*{i}\s*\]\]', spot.replace('\\', '\\\\'), v)
            table[k] = v
        done += len(keys)
        _checkpoint(table, lang)
        print(f'  {done}/{len(missing)}', flush=True)
    write_table(lang, table)
    (CACHE / (lang + '.json')).unlink(missing_ok=True)
    print(f'{lang}: COMPLETE ({len(table)} strings shipped)', flush=True)
    return True


def translate_apple_batch(langs, refresh=False):
    langs = list(dict.fromkeys(langs))
    if len(langs) < 2:
        return {lang: translate_apple(lang, refresh=refresh) for lang in langs}
    results = {}
    with ThreadPoolExecutor(max_workers=min(APPLE_LANGUAGE_WORKERS, len(langs))) as pool:
        futures = {pool.submit(translate_apple, lang, refresh): lang for lang in langs}
        for future in as_completed(futures):
            lang = futures[future]
            try:
                results[lang] = future.result()
            except Exception as exc:
                print(f'{lang}: Apple translation failed ({type(exc).__name__}: {exc})', flush=True)
                results[lang] = False
    return results


def configure_argos_torch(torch):
    # Stanza's packaged sentence detector can hit oneDNN's "could not create a primitive"
    # failure for CPU LSTMs on macOS; the portable PyTorch implementation works instead.
    if sys.platform == 'darwin' and hasattr(torch.backends, 'mkldnn'):
        torch.backends.mkldnn.enabled = False
    if not getattr(torch.load, '_argos_weights_compat', False):
        original_load = torch.load

        def load_legacy_weights(*args, **kwargs):
            kwargs['weights_only'] = False
            return original_load(*args, **kwargs)

        load_legacy_weights._argos_weights_compat = True
        torch.load = load_legacy_weights


def configure_argos_paths():
    translation_artifacts = ROOT / 'artifacts' / 'translation'
    os.environ['XDG_CONFIG_HOME'] = str(translation_artifacts / 'config')
    os.environ['XDG_DATA_HOME'] = str(translation_artifacts / 'data')
    os.environ['XDG_CACHE_HOME'] = str(translation_artifacts / 'cache')
    os.environ['ARGOS_PACKAGES_DIR'] = str(translation_artifacts / 'data' / 'argos-translate' / 'packages')


def load_argos_runtime(lang):
    configure_argos_paths()
    try:
        import torch  # noqa: F401  (import first so the shim applies to stanza's legacy checkpoints)
        configure_argos_torch(torch)
        import argostranslate.settings as settings
        threads = min(8, max(1, (os.cpu_count() or ARGOS_TRANSLATION_WORKERS) // ARGOS_TRANSLATION_WORKERS))
        settings.intra_threads = threads
        if hasattr(torch, 'set_num_threads'):
            try:
                torch.set_num_threads(threads)
            except RuntimeError:
                pass
        if hasattr(torch, 'set_num_interop_threads'):
            try:
                torch.set_num_interop_threads(1)
            except RuntimeError:
                pass
        import argostranslate.package as package
        import argostranslate.translate as translate
        return package, translate
    except (ImportError, OSError) as exc:
        print(f'{lang}: Argos dependencies are unavailable ({exc}). Install them with: '
              f'{sys.executable} -m pip install argostranslate torch', flush=True)
        return None


def languages_needing_translation(langs):
    needed = []
    for lang in langs:
        table = _load_progress(lang, human(lang))
        if any(key not in table for key in CATALOG):
            needed.append(lang)
    return needed


def prepare_argos_models(langs, package, translate):
    needed_codes = {lang.split('-')[0] for lang in languages_needing_translation(langs)}
    if not needed_codes:
        return True

    installed = {language.code for language in translate.get_installed_languages()}
    missing_codes = sorted(code for code in needed_codes if not {'en', code} <= installed)
    if not missing_codes:
        return True

    available = package.get_available_packages()
    selected = {}
    for code in missing_codes:
        model = next((item for item in available if item.from_code == 'en' and item.to_code == code), None)
        if model is None:
            print(f'Argos: no model is available for en -> {code}', flush=True)
            return False
        selected[code] = model

    workers = min(ARGOS_DOWNLOAD_WORKERS, len(selected))
    print(f'Argos: downloading {len(selected)} language models ({workers} at a time)...', flush=True)
    downloads = {}
    failed = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(model.download): code for code, model in selected.items()}
        for future in as_completed(futures):
            code = futures[future]
            try:
                downloads[code] = future.result()
                print(f'  {code}: model downloaded', flush=True)
            except Exception as exc:
                failed = True
                print(f'  {code}: model download failed ({type(exc).__name__}: {exc})', flush=True)
    if failed:
        return False

    # Argos serializes package installation itself; only the network downloads run concurrently.
    for code in sorted(downloads):
        try:
            package.install_from_path(downloads[code])
            print(f'  {code}: model installed', flush=True)
        except Exception as exc:
            print(f'  {code}: model install failed ({type(exc).__name__}: {exc})', flush=True)
            return False
    return True


def translate_argos_batch(engine, texts):
    # Argos's public translate() handles one input at a time. Its packaged CTranslate2 model
    # can batch independent catalog entries, keeping sentence boundaries intact while reducing
    # Python/native call overhead substantially.
    underlying = getattr(engine, 'underlying', engine)
    pkg = getattr(underlying, 'pkg', None)
    sentencizer = getattr(underlying, 'sentencizer', None)
    if pkg is None or sentencizer is None:
        return None
    try:
        from argostranslate.translate import ITranslation
        import argostranslate.settings as settings
        if underlying.translator is None:
            import ctranslate2
            underlying.translator = ctranslate2.Translator(
                str(pkg.package_path / 'model'),
                device=settings.device,
                inter_threads=settings.inter_threads,
                intra_threads=settings.intra_threads,
                compute_type=settings.compute_type,
            )
    except (ImportError, AttributeError):
        return None

    tokenized = []
    groups = []
    for text in texts:
        paragraph_groups = []
        for paragraph in ITranslation.split_into_paragraphs(text):
            sentence_ids = []
            for sentence in sentencizer.split_sentences(paragraph):
                sentence_ids.append(len(tokenized))
                tokenized.append(pkg.tokenizer.encode(sentence))
            paragraph_groups.append(sentence_ids)
        groups.append(paragraph_groups)

    if not tokenized:
        return ['' for _ in texts]
    target_prefix = [[pkg.target_prefix]] * len(tokenized) if pkg.target_prefix else None
    translated = underlying.translator.translate_batch(
        tokenized,
        target_prefix=target_prefix,
        replace_unknowns=True,
        max_batch_size=settings.batch_size,
        batch_type='tokens',
        beam_size=max(1, settings.beam_size),
        num_hypotheses=1,
        length_penalty=0.2,
        return_scores=True,
    )
    if len(translated) != len(tokenized):
        raise RuntimeError('Argos returned an incomplete batched translation')

    values = []
    for paragraph_groups in groups:
        paragraphs = []
        for sentence_ids in paragraph_groups:
            translated_tokens = []
            for index in sentence_ids:
                translated_tokens.extend(translated[index].hypotheses[0])
            value = pkg.tokenizer.decode(translated_tokens)
            if pkg.target_prefix and value.startswith(pkg.target_prefix):
                value = value[len(pkg.target_prefix):]
            if value.startswith(' '):
                value = value[1:]
            paragraphs.append(value)
        # CachedTranslation strips leading blank lines after joining paragraphs.
        values.append(ITranslation.combine_paragraphs(paragraphs).lstrip('\n'))
    return values


def translate_argos(lang, model_ready=False, runtime=None):
    # Fully local, no quota: the Argos engine (ctranslate2) with models from Argos's own index.
    # The fallback engine: languages Apple does not carry, and Macs below macOS 26. A later
    # Apple re-render overwrites these tables wholesale.
    code = lang.split('-')[0]
    runtime = runtime or load_argos_runtime(lang)
    if runtime is None:
        return False
    package, translate = runtime
    if not model_ready and not prepare_argos_models([lang], package, translate):
        return False
    installed = translate.get_installed_languages()
    engine = installed[installed.index(next(item for item in installed if item.code == 'en'))].get_translation(
        next(item for item in installed if item.code == code))
    table = _load_progress(lang, human(lang))
    limit = int(os.environ.get('MT_ARGOS_LIMIT', '0'))
    missing = [key for key in CATALOG if key not in table]
    if limit:
        missing = missing[:limit]
    if not missing and not limit:
        print(f'{lang}: already complete ({len(table)} strings) — nothing to translate.', flush=True)
        return True
    print(f'{lang} (Argos en->{code}): {len(table)} in table, {len(missing)} to translate', flush=True)
    done = 0
    pending = []
    for key in missing:
        if not re.search(r'[A-Za-z]', key):
            table[key] = key          # hex colors and symbol-only keys pass through verbatim
            done += 1
        else:
            spots = re.findall(r'%[a-zA-Z0-9@]{1,5}', key)
            masked = key
            for i, spot in enumerate(spots):
                masked = masked.replace(spot, f'[[{i}]]', 1)
            pending.append((key, masked, spots))

    batch_supported = True
    for start in range(0, len(pending), ARGOS_TRANSLATION_BATCH):
        chunk = pending[start:start + ARGOS_TRANSLATION_BATCH]
        try:
            values = translate_argos_batch(engine, [masked for _, masked, _ in chunk]) if batch_supported else None
        except Exception as exc:
            print(f'{lang}: Argos batch failed at catalog entry {done + 1}/{len(missing)} '
                  f'({type(exc).__name__}: {exc})', flush=True)
            return False
        if values is None:
            if batch_supported:
                print(f'{lang}: this Argos model lacks batch support; using single-string translation', flush=True)
            batch_supported = False
            values = []
            for index, (_, masked, _) in enumerate(chunk):
                try:
                    values.append(engine.translate(masked))
                except Exception as exc:
                    print(f'{lang}: Argos failed at catalog entry {done + index + 1}/{len(missing)} '
                          f'({type(exc).__name__}: {exc})', flush=True)
                    return False
        if len(values) != len(chunk):
            print(f'{lang}: Argos returned an incomplete batch', flush=True)
            return False
        for (key, _, spots), value in zip(chunk, values):
            for i, spot in enumerate(spots):
                value = re.sub(rf'\[\[\s*{i}\s*\]\]', spot.replace('\\', '\\\\'), value)
            table[key] = value
        done += len(chunk)
        _checkpoint(table, lang)
        print(f'  {done}/{len(missing)}', flush=True)
    if limit:
        print(f'{lang}: smoke limit reached — no table write', flush=True)
        return True
    write_table(lang, table)
    (CACHE / (lang + '.json')).unlink(missing_ok=True)
    print(f'{lang}: COMPLETE ({len(table)} strings shipped)', flush=True)
    return True


def translate_argos_languages(langs, runtime):
    langs = list(dict.fromkeys(langs))
    if len(langs) < 2:
        return {lang: translate_argos(lang, model_ready=True, runtime=runtime) for lang in langs}
    results = {}
    workers = min(ARGOS_TRANSLATION_WORKERS, len(langs))
    print(f'Argos: translating languages {workers} at a time...', flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(translate_argos, lang, True, runtime): lang for lang in langs}
        for future in as_completed(futures):
            lang = futures[future]
            try:
                results[lang] = future.result()
            except Exception as exc:
                print(f'{lang}: Argos translation failed ({type(exc).__name__}: {exc})', flush=True)
                results[lang] = False
    return results


def translate_local(lang):
    # the default engine choice: Apple first — the native, offline, unlimited translator —
    # with the local Argos engine as the automatic fallback for languages Apple does not carry
    if Path(APPLE_BIN).exists():
        if translate_apple(lang):
            return True
        print(f'{lang}: falling back to the local Argos engine', flush=True)
    else:
        print(f'{lang}: Apple harness not compiled yet — using the local Argos engine', flush=True)
    return translate_argos(lang)


def translate_local_batch(langs):
    has_apple = Path(APPLE_BIN).exists()
    if has_apple:
        results = translate_apple_batch(langs)
    else:
        results = {}
    fallback = [lang for lang in langs if not results.get(lang, False)]
    for lang in fallback:
        if has_apple:
            print(f'{lang}: falling back to the local Argos engine', flush=True)
        else:
            print(f'{lang}: Apple harness not compiled yet — using the local Argos engine', flush=True)

    if fallback:
        runtime = load_argos_runtime(fallback[0])
        if runtime is None or not prepare_argos_models(fallback, *runtime):
            results.update({lang: False for lang in fallback})
        else:
            results.update(translate_argos_languages(fallback, runtime))
    return results


def strings_escape(text):
    # .strings quoted-string escapes (the en table carries descriptions with real newlines)
    return (text.replace('\\', '\\\\').replace('"', '\\"')
            .replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))


def export_english():
    # English IS the catalog: the en table is the identity export — every English word the UI
    # uses (the shared catalog), every other string and description scripts/generate-english-catalog.py
    # finds in the app (scripts/english-catalog.json), plus the hand-maintained menu keys (the human
    # core), key = value. Written fresh on every run, so stale keys drop out.
    core_path = ROOT / 'tests' / 'human-core.json'
    core = json.loads(core_path.read_text(encoding='utf-8')) if core_path.exists() else {}
    extra_path = ROOT / 'scripts' / 'english-catalog.json'
    extra = json.loads(extra_path.read_text(encoding='utf-8')) if extra_path.exists() else []
    keys = sorted(set(CATALOG) | set(core) | set(extra))
    header = ("/* English: the launcher's own language, shipped as a real localization so macOS never "
              'has to guess which table "en" means. Identity export: every UI string and description, '
              'key = value. */')
    lines = [f'"{strings_escape(k)}" = "{strings_escape(k)}";' for k in keys]
    strings_path('en').write_text(header + '\n' + '\n'.join(lines) + '\n', encoding='utf-8')
    print(f'en: exported {len(keys)} identity strings (English key = English value)', flush=True)
    return True


def derive():
    for lang, (base, keep_human) in DERIVED.items():
        base_table = human(base)
        missing = [k for k in CATALOG if k not in base_table]
        if missing:
            print(f'{lang}: skipped — its base {base} is still incomplete ({len(missing)} catalog keys missing)', flush=True)
            continue
        table = dict(base_table)
        if keep_human:
            table.update(human(lang))
        write_table(lang, table)
        print(f'{lang}: derived from {base} ({len(table)} strings)', flush=True)


def requested_languages(argv):
    langs = [arg for arg in argv if not arg.startswith('--')]
    if ('--local' in argv or '--argos' in argv) and 'all' in langs:
        return sorted(PLAN)
    return langs


def verify():
    ok = True
    for lang in sorted(PLAN | set(DERIVED)):
        table = human(lang)
        missing = len(CATALOG) - len(set(table) & set(CATALOG))
        if missing:
            ok = False
        print(f'{lang}: {len(table)} keys, {missing} missing' + ('' if not missing else '  <-- INCOMPLETE'))
    print('catalog:', len(CATALOG), 'keys | ' + ('ALL COMPLETE' if ok else 'INCOMPLETE TABLES EXIST'))
    return ok


if __name__ == '__main__':
    if '--derive' in sys.argv:
        derive()
    elif '--export-en' in sys.argv:
        export_english()
    elif '--needs-translation' in sys.argv:
        missing = languages_needing_translation(sorted(PLAN))
        if missing:
            print('translation needed for: ' + ', '.join(missing), flush=True)
            sys.exit(1)
        print('all direct language tables already cover the catalog', flush=True)
        sys.exit(0)
    elif '--verify' in sys.argv:
        sys.exit(0 if verify() else 1)
    else:
        argv = sys.argv[1:]
        langs = requested_languages(argv)
        if not langs:
            print('usage: python3 scripts/translate-catalog.py [--apple|--argos|--local] <lang...|all>')
            sys.exit(2)
        if '--apple' in argv:
            if not Path(APPLE_BIN).exists():
                print(f'--apple needs the compiled harness at {APPLE_BIN}')
                print('compile it first:  swiftc -O scripts/apple-translate.swift -o scripts/apple-translate')
                sys.exit(2)
            results = translate_apple_batch(langs, refresh='--refresh' in argv)
        elif '--argos' in argv:
            runtime = load_argos_runtime(langs[0])
            if runtime is None or not prepare_argos_models(langs, *runtime):
                results = {lang: False for lang in langs}
            else:
                results = translate_argos_languages(langs, runtime)
        else:
            results = translate_local_batch(langs)
        failed = [lang for lang, ok in results.items() if not ok]
        print('FAILED:' + ','.join(failed) if failed else 'ALL REQUESTED LANGUAGES COMPLETE')
        sys.exit(1 if failed else 0)
