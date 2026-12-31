"""Collects every user-facing English string from the launcher's Swift sources for
scripts/translate-catalog.py --export-en, which writes the en.lproj identity table.

Unlike scripts/generate-string-catalog.py (the shared translation catalog), this covers the
whole interface: labels, buttons, tooltips, alerts, help paragraphs, descriptions, failure
messages, and the fragments a sentence is built from, with semicolons, newlines and format
placeholders kept as the app sees them. Code-only literals (command flags, backend command
names, SF Symbol names, paths, URLs, language-picker autonyms) are skipped.

    python3 scripts/generate-english-catalog.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'native' / 'BedrockOnMacOS' / 'Sources' / 'BedrockOnMacOS'
ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\', '0': '\0', "'": "'"}

# Calls whose literal arguments the UI looks up or renders (TText/L, SwiftUI localized
# initializers and modifiers, and the launcher's own text views).
UI_CALLS = {
    'L', 'TText', 'Text', 'Button', 'Label', 'Toggle', 'Section', 'Link', 'Picker', 'Stepper',
    'TextField', 'SecureField', 'LauncherNote', 'LauncherPanel', 'LauncherToggle', 'LauncherDetail',
    'LauncherAction', 'LauncherMore', 'LauncherEmpty', 'LauncherField', 'LauncherChoice',
    'LauncherMenuOption', 'LauncherLoadingButton', 'LauncherStatus', 'LauncherMetric', 'LauncherTile',
    'LauncherMenu', 'LauncherPageShell', 'LauncherDetails', 'help', 'accessibilityLabel',
    'accessibilityHint', 'accessibilityValue', 'alert', 'confirmationDialog', 'navigationTitle',
}
# Argument labels whose value is shown to the player.
UI_PARAMS = {'title', 'detail', 'message', 'badge', 'text', 'label', 'prompt', 'placeholder',
             'note', 'caption', 'subtitle', 'tooltip', 'description', 'value'}
CODE_SIGNS = ('=>', '({', ');', 'const ', 'function ', 'window.', 'document.', 'getElementById')
FORMAT = re.compile(r'%[-+0-9.#]*[a-zA-Z@]')
SYMBOLS = {'·', '×', '•'}


def unescape(raw):
    out = []
    i = 0
    while i < len(raw):
        if raw[i] == '\\' and i + 1 < len(raw):
            c = raw[i + 1]
            if c == 'u' and i + 2 < len(raw) and raw[i + 2] == '{':
                end = raw.find('}', i + 3)
                if end > 0:
                    try:
                        out.append(chr(int(raw[i + 3:end], 16)))
                    except ValueError:
                        pass
                    i = end + 1
                    continue
            if c in ESCAPES:
                out.append(ESCAPES[c])
                i += 2
                continue
            out.append(c)
            i += 2
            continue
        out.append(raw[i])
        i += 1
    return ''.join(out)


def scan(text):
    """Every string literal in a Swift file with comments blanked out, as
    (start, end, raw content, has interpolation, is triple-quoted), plus the code mask."""
    mask = list(text)
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith('//', i):
            j = text.find('\n', i)
            j = n if j < 0 else j
            for k in range(i, j):
                mask[k] = ' '
            i = j
            continue
        if text.startswith('/*', i):
            depth = 1
            j = i + 2
            while j < n and depth:
                if text.startswith('/*', j):
                    depth += 1
                    j += 2
                elif text.startswith('*/', j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            for k in range(i, j):
                mask[k] = ' '
            i = j
            continue
        if text.startswith('"""', i):
            j = text.find('"""', i + 3)
            j = n - 3 if j < 0 else j
            tokens.append((i, j + 3, text[i + 3:j], False, True))
            for k in range(i, j + 3):
                if mask[k] != '\n':
                    mask[k] = ' '
            i = j + 3
            continue
        if text.startswith('#"', i):
            # raw string: no escape processing, ends at "# (or "#(s) for several hashes)
            hashes = 0
            while i + 1 + hashes < n and text[i + 1 + hashes] == '#':
                hashes += 1
            start = i + hashes + 1
            end = text.find('"' + '#' * hashes, start)
            end = n if end < 0 else end
            raw = text[start:end]
            tokens.append((i, end + 1 + hashes, raw, False, False))
            for k in range(i, min(n, end + 1 + hashes)):
                if mask[k] != '\n':
                    mask[k] = ' '
            i = end + 1 + hashes
            continue
        if text[i] == '"':
            j = i + 1
            interp = False
            while j < n:
                if text[j] == '\\':
                    if j + 1 < n:
                        esc = text[j + 1]
                        if esc == '(':
                            interp = True
                            depth = 1
                            k = j + 2
                            while k < n and depth:
                                if text[k] == '(':
                                    depth += 1
                                elif text[k] == ')':
                                    depth -= 1
                                k += 1
                            j = k
                            continue
                        if esc == 'u' and j + 2 < n and text[j + 2] == '{':
                            k = text.find('}', j + 3)
                            j = (k + 1) if k > 0 else n
                            continue
                        j += 2
                        continue
                    j += 1
                    continue
                if text[j] == '"' or text[j] == '\n':
                    break
                j += 1
            tokens.append((i, j + 1, text[i + 1:j], interp, False))
            for k in range(i, j + 1):
                if mask[k] != '\n':
                    mask[k] = ' '
            i = j + 1
            continue
        i += 1
    return tokens, ''.join(mask)


def calls(mask):
    """Every parenthesised call as (open, close, name), so a literal can find its call."""
    stack = []
    spans = []
    for i, ch in enumerate(mask):
        if ch == '(':
            j = i - 1
            while j >= 0 and mask[j] in ' \t\n':
                j -= 1
            k = j
            while k >= 0 and (mask[k].isalnum() or mask[k] in '_.'):
                k -= 1
            name = mask[k + 1:j + 1].lstrip('.') if k < j else ''
            stack.append((i, name))
        elif ch == ')':
            if stack:
                open_at, name = stack.pop()
                spans.append((open_at, i, name))
    return spans


def argument_label(mask, open_at, close_at, at):
    depth = 0
    start = open_at + 1
    segments = []
    for i in range(open_at + 1, close_at):
        ch = mask[i]
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
        elif ch == ',' and depth == 0:
            segments.append((start, i))
            start = i + 1
    segments.append((start, close_at))
    for a, b in segments:
        if a <= at < b:
            m = re.match(r'([A-Za-z_][A-Za-z0-9_]*)\s*:', mask[a:b].lstrip())
            return m.group(1) if m else None
    return None


def block_paragraphs(text):
    """SettingsHelp's triple-quoted paragraphs, as LauncherMore looks them up (blank line split)."""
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


def has_word(text):
    return bool(re.search(r'[^\W\d_]{2,}', FORMAT.sub('', text), re.UNICODE))


def is_ui_text(text):
    """Human-readable copy, not code or an identifier."""
    if not text or '"' in text or '\\' in text:
        return False
    if '://' in text or re.search(r'[{}]|=>', text):
        return False
    if text.strip().startswith('#') or any(sign in text for sign in CODE_SIGNS):
        return False
    if not has_word(text):
        return False
    # keep trailing-space fragments (L("Uninstalling ")) and multiline descriptions; reject
    # identifier-ish tokens: command flags, paths, dotted SF Symbols, backend command names
    stripped = text.strip()
    if stripped.startswith(('-', '/', '~')):
        return False  # command flags, paths
    if '/' in text and not re.search(r'\s', text):
        return False
    if ('_' in text or ':' in text or '.' in text) and not re.search(r'\s', text):
        return False
    if re.fullmatch(r'[a-z][A-Za-z0-9]*', stripped):
        return False
    if re.fullmatch(r'[a-z]{2,3}(-[A-Za-z0-9]+)*', stripped):
        return False
    if re.fullmatch(r'[A-Z]{2}', stripped) and stripped not in ('OK', 'ON', 'NO'):
        return False  # Store country codes
    if re.fullmatch(r'[0-9A-Z]{6,}', stripped) and any(ch.isdigit() for ch in stripped):
        return False  # Store product IDs
    if not re.search(r'\s', stripped) and text == text.lower():
        return False
    return True


def main():
    keys = set()
    for path in sorted(SRC.glob('*.swift')):
        text = path.read_text(encoding='utf-8')
        tokens, mask = scan(text)
        spans = calls(mask)
        for start, end, raw, interp, multiline in tokens:
            if multiline or interp:
                continue
            value = unescape(raw)
            if not value:
                continue
            containing = [(o, c, n) for (o, c, n) in spans if o < start < c]
            containing.sort(key=lambda item: item[1] - item[0])
            named = next(((o, c, n) for (o, c, n) in containing if n), None)
            label = argument_label(mask, named[0], named[1], start) if named else None
            previous = mask[:start].rstrip()
            if re.search(r'(==|!=|>=|<=|\.hasPrefix\(|\.hasSuffix\(|\.contains\(|\.range\(|forKey:|URL\(string:)\s*$', previous[-80:]):
                continue
            in_ui = False
            if end < len(text) and text[end] == ':':
                continue  # dictionary or switch-case key, not copy
            if named:
                name = named[2]
                if name == 'lang' and path.name == 'Language.swift':
                    continue  # language-picker autonyms are data, shown in their own language
                if name in ('L', 'TText') or label in UI_PARAMS:
                    in_ui = True
                elif name in UI_CALLS and label is None:
                    in_ui = True
            elif label in UI_PARAMS:
                in_ui = True
            if '://' in value or value.strip().startswith('-') or any(ch in value for ch in '{}'):
                continue
            if not in_ui:
                if previous.endswith('[') and value and text[end:end + 1] == ']':
                    continue  # subscript key: env["PATH"], direct?["profile"]
                if not is_ui_text(value):
                    continue
            if in_ui:
                if (not has_word(value) and value not in SYMBOLS
                        and not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?[%+×]?', value)):
                    continue
                if not re.search(r'\s', value) and ('/' in value or '_' in value or '.' in value):
                    continue
                if value != value.strip() and not re.search(r'[^\W\d_]', value):
                    continue
            keys.add(value)
        for chunk in block_paragraphs(text):
            if ('\\(' in chunk or '\\' in chunk or '://' in chunk
                    or any(sign in chunk for sign in CODE_SIGNS)):
                continue
            if is_ui_text(chunk):
                keys.add(chunk)
    (ROOT / 'scripts' / 'english-catalog.json').write_text(
        json.dumps(sorted(keys), ensure_ascii=False, indent=0) + '\n', encoding='utf-8')
    print(f'{len(keys)} UI strings -> scripts/english-catalog.json')


if __name__ == '__main__':
    main()
