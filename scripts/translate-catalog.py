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
    python3 scripts/translate-catalog.py --export-en       # re-export the English identity table
    python3 scripts/translate-catalog.py --verify          # coverage report
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS' / 'Resources' / 'localizations'
CATALOG = json.loads((ROOT / 'scripts' / 'string-catalog.json').read_text(encoding='utf-8'))
CACHE = Path(os.environ.get('MT_CACHE', str(ROOT / '.mt-cache')))
APPLE_BIN = os.environ.get('APPLE_TRANSLATE_BIN', str(ROOT / 'scripts' / 'apple-translate'))
APPLE_CHUNK = 40
PAIR = re.compile(r'^"((?:[^"\\]|\\.)+)" = "((?:[^"\\]|\\.)*)";$', re.M)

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


def human(lang):
    # the shipped table: localizations/<lang>.lproj — the .lproj extension is part of the path
    path = LOCALES / (lang + '.lproj') / 'Localizable.strings'
    if not path.exists():
        return {}
    return dict(PAIR.findall(path.read_text(encoding='utf-8')))


def strings_path(lang):
    return LOCALES / (lang + '.lproj') / 'Localizable.strings'


def write_table(lang, table):
    # every catalog key must be covered; human-only keys (the AppKit menu bar: Copy, About %@, …)
    # are legitimate extras — the catalog is a subset, never exactly equal
    missing = [k for k in CATALOG if k not in table]
    assert not missing, f'{lang}: {len(missing)} catalog keys missing, e.g. {missing[:3]}'
    lines = [f'"{k}" = "{table[k].replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34)).replace(chr(10), chr(32))}";'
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
            table[k] = v.replace('\n', ' ')
        done += len(keys)
        _checkpoint(table, lang)
        print(f'  {done}/{len(missing)}', flush=True)
    write_table(lang, table)
    (CACHE / (lang + '.json')).unlink(missing_ok=True)
    print(f'{lang}: COMPLETE ({len(table)} strings shipped)', flush=True)
    return True


def translate_argos(lang):
    # Fully local, no quota: the Argos engine (ctranslate2) with models from Argos's own index.
    # The fallback engine: languages Apple does not carry, and Macs below macOS 26. A later
    # Apple re-render overwrites these tables wholesale.
    code = lang.split('-')[0]
    os.environ.setdefault('XDG_CONFIG_HOME', '/tmp/xdg-config')
    os.environ.setdefault('XDG_DATA_HOME', '/tmp/argos-data')
    os.makedirs(os.environ['XDG_CONFIG_HOME'], exist_ok=True)
    os.makedirs(os.environ['XDG_DATA_HOME'], exist_ok=True)
    import torch  # noqa: F401  (import first so the shim applies to stanza's legacy checkpoints)
    _torch_load = torch.load
    torch.load = lambda f, *a, **k: _torch_load(f, *a, **{**k, 'weights_only': False})
    import argostranslate.package, argostranslate.translate
    installed = {l.code for l in argostranslate.translate.get_installed_languages()}
    if not ({'en', code} <= installed):
        pkg = next((p for p in argostranslate.package.get_available_packages()
                    if p.from_code == 'en' and p.to_code == code), None)
        assert pkg, f'{lang}: no Argos model en -> {code}'
        print(f'{lang}: downloading Argos model en -> {code}', flush=True)
        argostranslate.package.install_from_path(pkg.download())
    langs = argostranslate.translate.get_installed_languages()
    engine = langs[langs.index(next(l for l in langs if l.code == 'en'))].get_translation(
        next(l for l in langs if l.code == code))
    table = _load_progress(lang, human(lang))
    limit = int(os.environ.get('MT_ARGOS_LIMIT', '0'))
    missing = [k for k in CATALOG if k not in table][:limit or None]
    print(f'{lang} (Argos en->{code}): {len(table)} in table, {len(missing)} to translate', flush=True)
    done = 0
    for k in missing:
        if not re.search(r'[A-Za-z]', k):
            table[k] = k          # hex colors and symbol-only keys pass through verbatim
        else:
            spots = re.findall(r'%[a-zA-Z0-9@]{1,5}', k)
            masked = k
            for i, spot in enumerate(spots):
                masked = masked.replace(spot, f'[[{i}]]', 1)
            value = engine.translate(masked).replace('\n', ' ')
            for i, spot in enumerate(spots):
                value = re.sub(rf'\[\[\s*{i}\s*\]\]', spot.replace('\\', '\\\\'), value)
            table[k] = value
        done += 1
        if done % 25 == 0:
            _checkpoint(table, lang)
            print(f'  {done}/{len(missing)}', flush=True)
    if limit:
        print(f'{lang}: smoke limit reached — no table write', flush=True)
        return True
    write_table(lang, table)
    (CACHE / (lang + '.json')).unlink(missing_ok=True)
    print(f'{lang}: COMPLETE ({len(table)} strings shipped)', flush=True)
    return True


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


def export_english():
    # English IS the catalog: the en table is the identity export — every English word the UI
    # uses (the catalog) plus the hand-maintained menu keys (the human core), key = value.
    # Written fresh on every run, so entries that differ from the current catalog are
    # overridden and keys that no longer exist drop out.
    core_path = ROOT / 'tests' / 'human-core.json'
    core = json.loads(core_path.read_text(encoding='utf-8')) if core_path.exists() else {}
    keys = sorted(set(CATALOG) | set(core))
    header = ("/* English: the launcher's own language, shipped as a real localization so macOS never "
              'has to guess which table "en" means. Identity export: every UI string, key = value. */')
    lines = [f'"{k}" = "{k}";' for k in keys]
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
    elif '--verify' in sys.argv:
        sys.exit(0 if verify() else 1)
    else:
        argv = sys.argv[1:]
        langs = [a for a in argv if not a.startswith('--')]
        if '--local' in argv and 'all' in langs:
            langs = sorted(PLAN)
        engine = translate_argos if '--argos' in argv else translate_local
        if '--apple' in argv:
            if not Path(APPLE_BIN).exists():
                print(f'--apple needs the compiled harness at {APPLE_BIN}')
                print('compile it first:  swiftc -O scripts/apple-translate.swift -o scripts/apple-translate')
                sys.exit(2)
            engine = lambda lang: translate_apple(lang, refresh='--refresh' in argv)
        if not langs:
            print('usage: python3 scripts/translate-catalog.py [--apple|--argos|--local] <lang...|all>')
            sys.exit(2)
        results = {lang: engine(lang) for lang in langs}
        failed = [lang for lang, ok in results.items() if not ok]
        print('FAILED:' + ','.join(failed) if failed else 'ALL REQUESTED LANGUAGES COMPLETE')
        sys.exit(1 if failed else 0)
