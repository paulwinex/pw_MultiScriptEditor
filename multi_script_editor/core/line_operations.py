"""Pure text-transformation helpers for line-based editor operations."""

import re

_NATURAL_SPLIT_RE = re.compile(r'(\d+)')
_IDENTIFIER_RE = re.compile(r'\b[A-Za-z_][A-Za-z0-9_]*\b')
_EQUALS_BLOCKED_PREV = set('=!<>+-*/%&|^:~@')


def _natural_sort_key(text, case_sensitive=False):
    normalized = text if case_sensitive else text.casefold()
    parts = _NATURAL_SPLIT_RE.split(normalized)
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
        if part != ''
    )


def sort_lines(
    lines,
    *,
    reverse=False,
    case_sensitive=False,
    natural=False,
    by_length=False,
):
    """Sort lines alphabetically, naturally, or by length."""
    result = list(lines)
    if len(result) <= 1:
        return result

    if natural:
        key_fn = lambda s: _natural_sort_key(s, case_sensitive=case_sensitive)
    elif by_length:
        key_fn = lambda s: (len(s), s if case_sensitive else s.casefold())
    else:
        key_fn = (lambda s: s) if case_sensitive else (lambda s: s.casefold())

    return sorted(result, key=key_fn, reverse=reverse)


def reverse_lines(lines):
    """Reverse the order of lines."""
    return list(reversed(lines))


def remove_duplicate_lines(lines):
    """Remove duplicate lines while preserving first-seen order."""
    seen = set()
    result = []
    for line in lines:
        if line not in seen:
            seen.add(line)
            result.append(line)
    return result


def remove_empty_lines(lines):
    """Remove empty or whitespace-only lines."""
    return [line for line in lines if line.strip() != '']


def collapse_blank_lines(lines):
    """Collapse consecutive blank lines into a single empty line."""
    result = []
    previous_blank = False
    for line in lines:
        is_blank = line.strip() == ''
        if is_blank:
            if not previous_blank:
                result.append('')
                previous_blank = True
        else:
            result.append(line)
            previous_blank = False
    return result


def join_lines(lines):
    """Join lines into a single line, preserving leading indentation of the first line."""
    if not lines:
        return ''
    if lines[0].strip() == '':
        rest = [line.strip() for line in lines[1:] if line.strip()]
        return lines[0] + ' '.join(rest)
    parts = [lines[0].rstrip()]
    for line in lines[1:]:
        stripped = line.strip()
        if stripped:
            parts.append(stripped)
    return ' '.join(parts)


def _toggle_identifier_case(match):
    token = match.group(0)
    leading_len = len(token) - len(token.lstrip('_'))
    trailing_len = len(token) - len(token.rstrip('_'))
    prefix = token[:leading_len]
    suffix = token[len(token) - trailing_len:] if trailing_len else ''
    core = token[leading_len:len(token) - trailing_len if trailing_len else None]
    if not core:
        return token

    if '_' in core:
        parts = [part for part in core.split('_') if part]
        if not parts:
            return token
        camel = parts[0].lower() + ''.join(part.capitalize() for part in parts[1:])
        return f'{prefix}{camel}{suffix}'

    if any(ch.isupper() for ch in core):
        snake = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', core)
        snake = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', snake).lower()
        return f'{prefix}{snake}{suffix}'

    return token


def transform_case(text, mode):
    """Transform text case according to mode ('upper', 'lower', 'title', 'toggle_snake_camel')."""
    if mode == 'upper':
        return text.upper()
    if mode == 'lower':
        return text.lower()
    if mode == 'title':
        return text.title()
    if mode == 'toggle_snake_camel':
        return _IDENTIFIER_RE.sub(_toggle_identifier_case, text)
    raise ValueError(f'Unknown case transform mode: {mode!r}')


def _find_separator_outside_strings(line, separator, active_multiline_quote=None):
    """Return (index, ending_multiline_quote) for the first separator outside string literals."""
    n = len(line)
    i = 0
    quote = active_multiline_quote
    found_idx = None
    continued_string = False
    while i < n:
        ch = line[i]
        if quote is not None:
            if ch == '\\':
                continued_string = i == n - 1
                i += 2
                continue
            if line.startswith(quote, i):
                i += len(quote)
                quote = None
                continue
            i += 1
            continue

        if line.startswith("'''", i) or line.startswith('"""', i):
            quote = line[i:i + 3]
            i += 3
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch == '#':
            if separator == '#' and found_idx is None:
                found_idx = i
            return found_idx, None

        if found_idx is None:
            if separator == '=' and ch == '=':
                prev_ch = line[i - 1] if i > 0 else ''
                next_ch = line[i + 1] if i + 1 < n else ''
                if prev_ch not in _EQUALS_BLOCKED_PREV and next_ch not in ('=', '>'):
                    found_idx = i
            elif separator == ':' and ch == ':':
                next_ch = line[i + 1] if i + 1 < n else ''
                if next_ch != '=':
                    found_idx = i

        i += 1
    ending_multiline = quote if quote in ("'''", '"""') or continued_string else None
    return found_idx, ending_multiline


def align_lines(lines, separator):
    """Align lines on the first occurrence of separator ('=', ':', or '#')."""
    result = list(lines)
    if separator not in ('=', ':', '#'):
        raise ValueError(f'Unsupported separator: {separator!r}')

    matches = []
    active_multiline_quote = None
    for index, line in enumerate(result):
        if active_multiline_quote is not None:
            _, active_multiline_quote = _find_separator_outside_strings(
                line, separator, active_multiline_quote=active_multiline_quote
            )
            continue
        if separator == '#' and line.lstrip().startswith('#'):
            sep_idx = None
        else:
            sep_idx, active_multiline_quote = _find_separator_outside_strings(line, separator)

        if sep_idx is not None:
            left = line[:sep_idx].rstrip(' \t')
            right = line[sep_idx + 1:].lstrip(' \t')
            matches.append((index, left, right))

    if len(matches) < 2:
        return result

    max_left = max(len(left) for _, left, _ in matches)
    for index, left, right in matches:
        padded_left = left.ljust(max_left)
        if separator == '=':
            result[index] = f'{padded_left} = {right}' if right else f'{padded_left} ='
        elif separator == ':':
            result[index] = f'{padded_left}: {right}' if right else f'{padded_left}:'
        else:
            result[index] = f'{padded_left}  # {right}' if right else f'{padded_left}  #'

    return result
