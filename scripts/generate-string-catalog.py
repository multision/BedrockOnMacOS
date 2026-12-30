"""Collects the launcher's UI literals as JSON for scripts/translate-catalog.py, which fills the
bundled <lang>.lproj tables at build time (the standard macOS model: complete tables ship in the
app; nothing is translated at runtime). Literals that are code identifiers, symbol names, locale
tags or URLs are skipped. Re-run after editing the interface:

    python3 scripts/generate-string-catalog.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"')


def is_ui(text):
    if len(text) < 2 or not re.search(r'[^\W\d_]', text, re.UNICODE):
        return False
    if '://' in text or '%' in text:
        return False
    if text != text.strip():
        return False  # a fragment of a concatenation, not a whole string
    if re.search(r'[{};]|=>', text) or '\\(' in text or '\\' in text:
        return False  # embedded code, interpolations (format keys) and escapes — none are display strings
    if ('_' in text or '/' in text or ':' in text or '.' in text) and ' ' not in text:
        return False  # identifier-ish things: BOM_GAME_LANG, chevron.right, de_DE, file paths
    if re.fullmatch(r'[a-z][A-Za-z0-9]*', text):
        return False  # camelCase identifier
    if re.fullmatch(r'-[a-zA-Z0-9]{1,3}', text):
        return False  # a command-line flag, not a UI string ("-c")
    if re.fullmatch(r'[a-z]{2,3}(-[A-Za-z0-9]+)*', text):
        return False  # BCP-47 tag like zh-Hans
    return True


def block_chunks(text):
    """SettingsHelp's triple-quoted blocks, as the runtime sees them: Swift strips the common
    indent, LauncherMore splits paragraphs on blank lines — those paragraphs are the lookup keys."""
    chunks = []
    for block in re.findall(r'"""(.*?)"""', text, re.S):
        lines = block.split('\n')
        if lines and lines[0].strip() == '':
            lines = lines[1:]
        if lines and lines[-1].strip() == '':
            lines = lines[:-1]
        indents = [len(line) - len(line.lstrip(' ')) for line in lines if line.strip()]
        strip = min(indents) if indents else 0
        dedented = '\n'.join(line[strip:] if len(line) >= strip else line.lstrip() for line in lines)
        chunks += dedented.split('\n\n')
    return chunks


keys = set()
for path in sorted(SRC.glob('*.swift')):
    text = path.read_text(encoding='utf-8')
    for line in text.split('\n'):
        if re.match(r'\s*lang\(', line) or '"""' in line:
            continue  # the catalog's native/English names are data, not UI; blocks handled below
        for literal in LITERAL.findall(line):
            if is_ui(literal):
                try:
                    keys.add(json.loads('"' + literal + '"'))  # the runtime value, escapes decoded
                except ValueError:
                    keys.add(literal)
    CODE_SIGNS = ('=>', '({', ');', 'const ', 'function ', 'window.', 'document.', 'getElementById')
    for chunk in block_chunks(text):
        # triple-quoted blocks are lookup keys by construction: prose paragraphs, so the
        # single-literal code-sign rules don't apply — but embedded HTML/JS templates are also
        # triple-quoted, and those are code, not strings anyone reads
        if (chunk.strip() and len(chunk) >= 2
                and re.search(r'[^\W\d_]', chunk, re.UNICODE)
                and '://' not in chunk and '\\(' not in chunk
                and not any(sign in chunk for sign in CODE_SIGNS)):
            keys.add(chunk)

(ROOT / 'scripts' / 'string-catalog.json').write_text(
    json.dumps(sorted(keys), ensure_ascii=False, indent=0) + '\n', encoding='utf-8')
print(f'{len(keys)} literals -> scripts/string-catalog.json')
