import ast
import inspect
import json
import keyword
import os
import re
import sys

from multi_script_editor import managers


class CompletionItem:
    def __init__(
        self,
        name,
        complete,
        comp_type,
        docstring_val="",
        prefix_length=0,
        docstring_loader=None,
        end_char=None,
    ):
        self.name = name
        self.complete = complete
        self.type = comp_type
        self._docstring = docstring_val
        self._docstring_loader = docstring_loader
        self.prefix_length = prefix_length
        self.end_char = end_char

    def get_completion_prefix_length(self):
        return self.prefix_length

    def docstring(self):
        if self._docstring_loader is not None:
            loader = self._docstring_loader
            self._docstring_loader = None
            try:
                self._docstring = loader()
            except Exception:
                self._docstring = ""
        return self._docstring


class AutocompleteProvider:
    _DOC_KWARG_CONTEXTS = frozenset({'hou', 'houdini', 'nuke', 'blender'})

    def __init__(self):
        # Lazy load jedi to avoid heavy startup overhead if possible
        self._jedi = None
        self._mel_provider = None

    def _get_jedi(self):
        if self._jedi is None:
            import jedi
            self._jedi = jedi
        return self._jedi

    def _get_mel_provider(self):
        if self._mel_provider is None:
            from multi_script_editor.core.mel_autocomplete import MelAutocompleteProvider
            self._mel_provider = MelAutocompleteProvider()
        return self._mel_provider

    @staticmethod
    def _completion_namespace(text, line, namespace):
        resolved = dict(namespace or {})
        source = '\n'.join(text.splitlines()[:max(line - 1, 0)])
        if not source.strip():
            return resolved
        if not re.search(r'(?:^|;)\s*(?:import|from)\s', source, re.M):
            return resolved

        try:
            statements = ast.parse(source).body
        except SyntaxError:
            return resolved

        missing = object()
        for statement in statements:
            if isinstance(statement, ast.Import):
                for alias in statement.names:
                    value = sys.modules.get(alias.name, missing)
                    if value is missing:
                        continue
                    if alias.asname:
                        resolved[alias.asname] = value
                    else:
                        root_name = alias.name.partition('.')[0]
                        root = sys.modules.get(root_name, missing)
                        if root is not missing:
                            resolved[root_name] = root
                continue

            if (
                not isinstance(statement, ast.ImportFrom)
                or statement.level
                or not statement.module
            ):
                continue

            parent = sys.modules.get(statement.module)
            for alias in statement.names:
                if alias.name == '*':
                    continue
                value = sys.modules.get(
                    statement.module + '.' + alias.name,
                    missing,
                )
                if value is missing and parent is not None:
                    value = vars(parent).get(alias.name, missing)
                if value is not missing:
                    resolved[alias.asname or alias.name] = value

        return resolved

    @staticmethod
    def _runtime_completions(text, line, column, namespace):
        lines = text.splitlines()
        if line < 1 or line > len(lines):
            return []

        missing = object()
        current_line = lines[line - 1][:column]
        from_import = re.match(
            r'^\s*from\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)'
            r'\s+import\s*([A-Za-z_]\w*)?$',
            current_line,
        )
        if from_import:
            module_name, prefix = from_import.groups()
            value = sys.modules.get(module_name, missing)
        else:
            member = re.search(
                r'\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\.'
                r'([A-Za-z_]\w*)?$',
                current_line,
            )
            if not member:
                return []
            path, prefix = member.groups()
            parts = path.split('.')
            value = namespace.get(parts[0], missing)
            try:
                for part in parts[1:]:
                    value = getattr(value, part)
            except Exception:
                return []

        if value is missing:
            return []
        try:
            names = dir(value)
        except Exception:
            return []

        members = getattr(value, '__dict__', {})
        items = []
        prefix = prefix or ''
        for name in names:
            if not name.startswith(prefix):
                continue
            member = members.get(name, missing)
            comp_type = (
                'class' if isinstance(member, type)
                else 'function' if callable(member)
                else 'statement'
            )
            items.append(CompletionItem(
                name=name,
                complete=name[len(prefix):],
                comp_type=comp_type,
                prefix_length=len(prefix),
                docstring_loader=(
                    lambda obj=value, attr=name:
                    getattr(obj, attr).__doc__ or ''
                ),
            ))
        return AutocompleteProvider._sort_completions_by_visibility(items)

    @staticmethod
    def _completion_visibility_rank(item):
        if getattr(item, 'type', None) in ('string', 'path'):
            return 0
        name = getattr(item, 'name', '') or ''
        if not name or name[0] in ('"', "'"):
            return 0
        if len(name) > 4 and name.startswith('__') and name.endswith('__'):
            return 2
        if name.startswith('_'):
            return 1
        return 0

    @classmethod
    def _sort_completions_by_visibility(cls, items):
        items.sort(key=cls._completion_visibility_rank)
        return items

    @staticmethod
    def _find_call_kwarg_context(text, line, column):
        """Return (callee_path, arg_prefix) when cursor is in a Python call's kwarg name position."""
        lines = (text or '').split('\n')
        if line < 1 or line > len(lines):
            return None
        prefix_lines = lines[:line - 1] + [lines[line - 1][:max(column, 0)]]
        prefix_text = '\n'.join(prefix_lines)

        stack = []
        last_comma = {}
        in_quote = None
        escaped = False
        in_comment = False
        i = 0
        length = len(prefix_text)
        while i < length:
            ch = prefix_text[i]
            if in_comment:
                if ch == '\n':
                    in_comment = False
                i += 1
                continue
            if in_quote is not None:
                if escaped:
                    escaped = False
                elif ch == '\\' and in_quote in ("'", '"'):
                    escaped = True
                elif prefix_text.startswith(in_quote, i):
                    i += len(in_quote)
                    in_quote = None
                    continue
                i += 1
                continue
            if ch == '#':
                in_comment = True
                i += 1
                continue
            if prefix_text.startswith("'''", i) or prefix_text.startswith('"""', i):
                in_quote = prefix_text[i:i + 3]
                i += 3
                continue
            if ch in ("'", '"'):
                in_quote = ch
                i += 1
                continue
            if ch in ('(', '[', '{'):
                stack.append((ch, i))
            elif ch in (')', ']', '}'):
                if stack:
                    _, open_pos = stack.pop()
                    last_comma.pop(open_pos, None)
            elif ch == ',' and stack and stack[-1][0] == '(':
                last_comma[stack[-1][1]] = i
            i += 1

        if in_comment or in_quote is not None or not stack or stack[-1][0] != '(':
            return None

        open_pos = stack[-1][1]
        arg_start = last_comma.get(open_pos, open_pos) + 1
        arg_fragment = prefix_text[arg_start:].lstrip()
        if arg_fragment and not re.match(r'^[A-Za-z_]\w*$', arg_fragment):
            return None

        callee_match = re.search(
            r'(?<!\.)\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)$',
            prefix_text[:open_pos].rstrip(),
        )
        if not callee_match:
            return None
        return callee_match.group(1), arg_fragment

    @staticmethod
    def _resolve_maya_command_name(callee_path, namespace, context):
        """Return the Maya command name if callee_path targets maya.cmds or pymel.core."""
        if context != 'maya' or not callee_path:
            return None
        parts = callee_path.split('.')
        ns = namespace or {}
        if len(parts) >= 2:
            receiver_path = '.'.join(parts[:-1])
            receiver = ns.get(parts[0])
            if receiver is not None:
                try:
                    for part in parts[1:-1]:
                        receiver = getattr(receiver, part)
                except Exception:
                    receiver = None
            if receiver is None:
                receiver = sys.modules.get(receiver_path)
            mod_name = getattr(receiver, '__name__', None) if receiver is not None else None
            if (
                (isinstance(mod_name, str) and (mod_name in ('maya.cmds', 'pymel.core') or mod_name.startswith('pymel.core.')))
                or (receiver is None and receiver_path in ('cmds', 'maya.cmds'))
            ):
                return parts[-1]
            return None

        fn = ns.get(parts[0])
        fn_mod = getattr(fn, '__module__', None) if fn is not None else None
        if isinstance(fn_mod, str) and (fn_mod in ('maya.cmds', 'pymel.core') or fn_mod.startswith('pymel.core.')):
            fn_name = getattr(fn, '__name__', None)
            return fn_name if isinstance(fn_name, str) and fn_name else parts[0]
        return None

    @staticmethod
    def _resolve_callable_object(callee_path, namespace):
        """Resolve a dotted callee path against namespace or sys.modules."""
        if not callee_path:
            return None
        parts = callee_path.split('.')
        ns = namespace or {}
        obj = ns.get(parts[0])
        if obj is None:
            obj = sys.modules.get(parts[0])
        if obj is None:
            return None
        for part in parts[1:]:
            try:
                obj = getattr(obj, part)
            except Exception:
                return None
        return obj

    @staticmethod
    def _extract_doc_params(doc):
        """Extract parameter names from a callable's __doc__ signature line."""
        if not isinstance(doc, str) or not doc:
            return []
        match = re.search(r'(?m)^[ \t]*(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*\(', doc)
        if not match:
            return []
        start = match.end()
        depth = 1
        in_quote = None
        escaped = False
        i = start
        length = len(doc)
        while i < length and depth > 0:
            ch = doc[i]
            if in_quote is not None:
                if escaped:
                    escaped = False
                elif ch == '\\':
                    escaped = True
                elif ch == in_quote:
                    in_quote = None
            elif ch in ("'", '"'):
                in_quote = ch
            elif ch in ('(', '[', '{'):
                depth += 1
            elif ch in (')', ']', '}'):
                depth -= 1
                if depth == 0:
                    break
            i += 1
        if depth != 0:
            return []

        raw_args = doc[start:i]
        params = []
        current = []
        depth = 0
        in_quote = None
        escaped = False
        for ch in raw_args:
            if in_quote is not None:
                current.append(ch)
                if escaped:
                    escaped = False
                elif ch == '\\':
                    escaped = True
                elif ch == in_quote:
                    in_quote = None
                continue
            if ch in ("'", '"'):
                in_quote = ch
                current.append(ch)
            elif ch in ('(', '[', '{'):
                depth += 1
                current.append(ch)
            elif ch in (')', ']', '}'):
                depth = max(0, depth - 1)
                current.append(ch)
            elif ch == ',' and depth == 0:
                params.append(''.join(current).strip())
                current = []
            else:
                current.append(ch)
        if current:
            params.append(''.join(current).strip())

        names = []
        seen = set()
        for param in params:
            if param == '/':
                names.clear()
                seen.clear()
                continue
            if not param or param in ('/', '*', 'self', 'cls'):
                continue
            if param.startswith('*'):
                continue
            name = param.split('=', 1)[0].split(':', 1)[0].strip()
            if not name or name in ('self', 'cls') or not re.match(r'^[A-Za-z_]\w*$', name):
                continue
            if name not in seen:
                seen.add(name)
                names.append(name)
        return names

    def _get_doc_kwarg_completions(self, callee_path, arg_prefix, namespace, fuzzy=True):
        """Return kwarg CompletionItems parsed from a callable's __doc__."""
        obj = self._resolve_callable_object(callee_path, namespace)
        if obj is None:
            return []
        doc = getattr(obj, '__doc__', None) or ''
        param_names = self._extract_doc_params(doc)
        if not param_names:
            try:
                sig = inspect.signature(obj)
            except (TypeError, ValueError):
                sig = None
            if sig is not None:
                param_names = [
                    name
                    for name, param in sig.parameters.items()
                    if name not in ('self', 'cls')
                    and param.kind not in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.VAR_POSITIONAL,
                        inspect.Parameter.VAR_KEYWORD,
                    )
                ]
        if not param_names:
            return []
        prefix_lower = (arg_prefix or '').lower()
        items = []
        for param in param_names:
            name = f'{param}='
            name_lower = name.lower()
            if prefix_lower:
                if name_lower.startswith(prefix_lower):
                    complete = name[len(arg_prefix):]
                elif fuzzy and prefix_lower in name_lower:
                    complete = name
                else:
                    continue
            else:
                complete = name
            items.append(
                CompletionItem(
                    name=name,
                    complete=complete,
                    comp_type='param',
                    docstring_val=doc,
                    prefix_length=len(arg_prefix or ''),
                )
            )
        return items

    _ASSIGN_OPERATORS = frozenset({
        '=', '+=', '-=', '*=', '@=', '/=', '//=', '%=', '**=',
        '&=', '|=', '^=', '>>=', '<<=',
    })

    @staticmethod
    def _is_builtins_dict_class(jedi_class):
        return any(
            base.py__name__() == 'dict'
            and base.get_qualified_names() == ('dict',)
            and base.get_root_context().is_builtins_module()
            for base in jedi_class.py__mro__()
        )

    @staticmethod
    def _open_multiline_quote(prior_lines):
        quote = None
        for prior_line in prior_lines:
            prior_line = prior_line.rstrip('\r')
            idx = 0
            escape = False
            length = len(prior_line)
            while idx < length:
                ch = prior_line[idx]
                if quote:
                    if escape:
                        escape = False
                    elif ch == '\\':
                        escape = True
                    elif prior_line.startswith(quote, idx):
                        idx += len(quote)
                        quote = None
                        continue
                    idx += 1
                    continue
                if prior_line[idx:idx + 3] in ('"""', "'''"):
                    quote = prior_line[idx:idx + 3]
                    idx += 3
                    continue
                if ch in ('"', "'"):
                    quote = ch
                elif ch == '#':
                    break
                idx += 1
            # Single-line quotes cannot span lines unless escaped by trailing \.
            if quote in ('"', "'") and not escape:
                quote = None
        return quote if quote in ('"""', "'''") else None

    @classmethod
    def _replace_get_with_subscript(
        cls,
        line_text,
        receiver_end,
        column=None,
        initial_quote=None,
        open_char='(',
        close_char=')',
    ):
        line_text = line_text.rstrip('\r')
        prefix = line_text[:receiver_end]
        prefix_chars = None
        pairs = {'(': ')', '[': ']', '{': '}'}
        closers = {')': '(', ']': '[', '}': '{'}
        stack = []
        quote = initial_quote
        is_fstring = bool(initial_quote)
        escape = False
        idx = 0
        while idx < len(prefix):
            ch = prefix[idx]
            if quote:
                if escape:
                    escape = False
                    if is_fstring and ch == '{':
                        # Work around parso treating '\{' in f-strings as an escaped
                        # brace (including '\{{{expr}'); preserve column offsets.
                        if prefix_chars is None:
                            prefix_chars = list(prefix)
                        prefix_chars[idx - 1] = ' '
                elif ch == '\\':
                    escape = True
                elif prefix.startswith(quote, idx):
                    idx += len(quote)
                    quote = None
                    is_fstring = False
                    continue
                idx += 1
                continue
            if prefix[idx:idx + 3] in ('"""', "'''"):
                is_fstring = cls._string_prefix_is_fstring(prefix, idx)
                quote = prefix[idx:idx + 3]
                idx += 3
                continue
            if ch in ('"', "'"):
                is_fstring = cls._string_prefix_is_fstring(prefix, idx)
                quote = ch
            elif ch == '#':
                break
            elif ch in pairs:
                stack.append(pairs[ch])
            elif ch in closers and stack and stack[-1] == ch:
                stack.pop()
            idx += 1
        if prefix_chars is not None:
            prefix = ''.join(prefix_chars)
        outer_quote = quote
        outer_escape = escape

        open_idx = line_text.find(open_char, receiver_end)
        suffix = ''
        if open_idx != -1:
            depth = 1
            arg_quote = None
            arg_escape = False
            idx = open_idx + 1
            while idx < len(line_text):
                ch = line_text[idx]
                if arg_quote:
                    if arg_escape:
                        arg_escape = False
                    elif ch == '\\':
                        arg_escape = True
                    elif (arg_quote in ('"', "'")
                          and line_text[idx:idx + 3] == arg_quote * 3):
                        # A single-char quote cannot match a triple quote; let
                        # column-based recovery preserve the triple-quote tail.
                        break
                    elif line_text.startswith(arg_quote, idx):
                        idx += len(arg_quote)
                        arg_quote = None
                        continue
                    idx += 1
                    continue
                if line_text[idx:idx + 3] in ('"""', "'''"):
                    arg_quote = line_text[idx:idx + 3]
                    idx += 3
                    continue
                if ch in ('"', "'"):
                    arg_quote = ch
                elif ch == '#':
                    break
                elif ch == open_char:
                    depth += 1
                elif ch == close_char:
                    depth -= 1
                    if depth == 0:
                        suffix = line_text[idx + 1:]
                        break
                idx += 1
            # If the user is mid-typing an unclosed key quote inside .get( or [,
            # resume after `column` to recover the closing delimiter or f-string tail.
            if depth > 0 and arg_quote is not None and column is not None and column > open_idx:
                depth = 1
                idx = column
                while idx < len(line_text):
                    ch = line_text[idx]
                    if outer_quote is not None and depth == 1 and (
                        ch == '}' or line_text.startswith(outer_quote, idx)
                    ):
                        suffix = line_text[idx:]
                        break
                    if ch == open_char:
                        depth += 1
                    elif ch == close_char:
                        depth -= 1
                        if depth == 0:
                            suffix = line_text[idx + 1:]
                            break
                    elif ch == '#' and outer_quote is None:
                        break
                    idx += 1

        # Scan suffix carrying quote state from prefix so f-string text like
        # `f"{CFG.get()} # tag"` or multiline `f'''...{CFG.get():#x}'''` is
        # never truncated at `#`, while a real trailing comment after an
        # unclosed enclosing call is stripped before appending closers.
        quote = outer_quote
        escape = outer_escape
        comment_idx = None
        idx = 0
        while idx < len(suffix):
            ch = suffix[idx]
            if quote:
                if escape:
                    escape = False
                elif ch == '\\':
                    escape = True
                elif suffix.startswith(quote, idx):
                    idx += len(quote)
                    quote = None
                    continue
                idx += 1
                continue
            if suffix[idx:idx + 3] in ('"""', "'''"):
                quote = suffix[idx:idx + 3]
                idx += 3
                continue
            if ch in ('"', "'"):
                quote = ch
            elif ch == '#':
                comment_idx = idx
                break
            elif ch in pairs:
                stack.append(pairs[ch])
            elif ch in closers and stack and stack[-1] == ch:
                stack.pop()
            idx += 1

        if stack:
            clean_suffix = suffix[:comment_idx].rstrip() if comment_idx is not None else suffix
            return prefix + '[0]' + clean_suffix + ''.join(reversed(stack))
        return prefix + '[0]' + suffix

    @staticmethod
    def _is_subscript_receiver(receiver_stripped):
        if not receiver_stripped:
            return False
        if receiver_stripped[-1] in (')', ']', '}'):
            return True
        ident = re.search(r'\b([^\W\d]\w*)$', receiver_stripped)
        return bool(ident) and not keyword.iskeyword(ident.group(1))

    @staticmethod
    def _string_prefix_is_fstring(line_text, quote_idx):
        # Inspect up to two string prefix characters (e.g. f, F, rf, fr).
        start = quote_idx
        while start > 0 and quote_idx - start < 2 and line_text[start - 1] in 'fFrRbBuU':
            start -= 1
        if start > 0 and (line_text[start - 1].isalnum() or line_text[start - 1] == '_'):
            return False
        return any(ch in ('f', 'F') for ch in line_text[start:quote_idx])

    @staticmethod
    def _ends_with_unescaped_backslash(text_line):
        count = 0
        idx = len(text_line) - 1
        while idx >= 0 and text_line[idx] == '\\':
            count += 1
            idx -= 1
        return (count % 2) == 1

    @classmethod
    def _scan_quote_frames(cls, line_text, frames):
        # Each frame is [quote, is_fstring, brace_depth, paren_depth, format_spec_depth].
        idx = 0
        length = len(line_text)
        escape = False
        while idx < length:
            ch = line_text[idx]
            if frames:
                top = frames[-1]
                if top[1] and top[2] > 0:
                    # Inside an f-string { ... } code expression or format spec.
                    if top[4] == top[2]:
                        # Inside a format specifier (e.g. :#x, :'<5): ignore #, ', ".
                        if ch == '{':
                            top[2] += 1
                        elif ch == '}':
                            top[2] -= 1
                            if top[2] < top[4]:
                                top[4] = None
                        idx += 1
                        continue
                    if ch == '#':
                        return True
                    if line_text[idx:idx + 3] in ('"""', "'''"):
                        is_f = cls._string_prefix_is_fstring(line_text, idx)
                        frames.append([line_text[idx:idx + 3], is_f, 0, 0, None])
                        idx += 3
                        continue
                    if ch in ('"', "'"):
                        is_f = cls._string_prefix_is_fstring(line_text, idx)
                        frames.append([ch, is_f, 0, 0, None])
                        idx += 1
                        continue
                    if ch in ('(', '['):
                        top[3] += 1
                    elif ch in (')', ']'):
                        top[3] = max(0, top[3] - 1)
                    elif ch == ':' and top[3] == 0 and top[2] == 1:
                        top[4] = top[2]
                    elif ch == '{':
                        top[2] += 1
                    elif ch == '}':
                        top[2] -= 1
                        if top[4] is not None and top[2] < top[4]:
                            top[4] = None
                    idx += 1
                    continue
                if top[1] and ch == '{':
                    # Backslash never escapes '{' in Python f-strings; only '{{' does.
                    escape = False
                    if idx + 1 < length and line_text[idx + 1] == '{':
                        idx += 2
                        continue
                    top[2] = 1
                    top[3] = 0
                    top[4] = None
                elif escape:
                    escape = False
                elif ch == '\\':
                    escape = True
                elif line_text.startswith(top[0], idx):
                    idx += len(top[0])
                    frames.pop()
                    continue
                idx += 1
                continue
            if ch == '#':
                return True
            if line_text[idx:idx + 3] in ('"""', "'''"):
                is_f = cls._string_prefix_is_fstring(line_text, idx)
                frames.append([line_text[idx:idx + 3], is_f, 0, 0, None])
                idx += 3
                continue
            if ch in ('"', "'"):
                is_f = cls._string_prefix_is_fstring(line_text, idx)
                frames.append([ch, is_f, 0, 0, None])
            idx += 1
        return False

    @classmethod
    def _in_comment_or_plain_string(cls, lines, line, col):
        frames = []
        if line > 1:
            prior_lines = lines[:line - 1]
            prior_joined = '\n'.join(prior_lines)
            if (
                '"""' in prior_joined
                or "'''" in prior_joined
                or cls._ends_with_unescaped_backslash(prior_lines[-1].rstrip('\r'))
            ):
                for prior in prior_lines:
                    stripped = prior.rstrip('\r')
                    cls._scan_quote_frames(stripped, frames)
                    # Unclosed single-char quotes cannot span lines unless escaped.
                    if frames and len(frames[0][0]) == 1 and not cls._ends_with_unescaped_backslash(stripped):
                        frames.clear()
        prefix = lines[line - 1][:col].rstrip('\r')
        if cls._scan_quote_frames(prefix, frames):
            return True
        return bool(frames) and not (frames[-1][1] and frames[-1][2] > 0)

    @classmethod
    def _find_dict_key_match(cls, lines, line, column):
        if line < 1 or line > len(lines):
            return None, False
        before = lines[line - 1][:column]
        candidates = list(re.finditer(r'\.get\(|\[', before))
        for cand in reversed(candidates):
            tail = before[cand.end():].lstrip()
            if not re.match(r'''^(?:'[^'\n]*|"[^"\n]*)?$''', tail):
                continue
            is_subscript = cand.group(0) == '['
            if is_subscript and not cls._is_subscript_receiver(before[:cand.start()].rstrip()):
                continue
            if cls._in_comment_or_plain_string(lines, line, cand.start()):
                continue
            return cand, is_subscript
        return None, False

    @classmethod
    def is_in_quoted_dict_key(cls, text, line, column):
        if not text:
            return False
        lines = text.split('\n')
        key_match, is_subscript = cls._find_dict_key_match(lines, line, column)
        if key_match is None:
            return False
        before = lines[line - 1][:column]
        argument = (
            before[key_match.start() + 1:].lstrip()
            if is_subscript
            else before[key_match.start():].split('(', 1)[1].lstrip()
        )
        return bool(argument and argument[0] in ("'", '"'))

    @staticmethod
    def _dotted_name_parts(node):
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if isinstance(node, ast.Name):
            parts.append(node.id)
            parts.reverse()
            return tuple(parts)
        return None

    @classmethod
    def _assigned_dotted_targets(cls, target):
        if isinstance(target, (ast.Tuple, ast.List)):
            parts = []
            for elt in target.elts:
                parts.extend(cls._assigned_dotted_targets(elt))
            return parts
        if isinstance(target, ast.Starred):
            return cls._assigned_dotted_targets(target.value)
        dotted = cls._dotted_name_parts(target)
        return [dotted] if dotted is not None else []

    @classmethod
    def _extract_assigned_value(cls, target, value, target_parts):
        if cls._dotted_name_parts(target) == target_parts:
            return True, value
        if (
            isinstance(target, (ast.Tuple, ast.List))
            and isinstance(value, (ast.Tuple, ast.List))
            and len(target.elts) == len(value.elts)
            and not any(isinstance(elt, ast.Starred) for elt in target.elts)
        ):
            for t_elt, v_elt in zip(target.elts, value.elts):
                matched, sub_val = cls._extract_assigned_value(t_elt, v_elt, target_parts)
                if matched:
                    return True, sub_val
        return False, None

    @staticmethod
    def _parso_lhs_mentions_name(expr_stmt, root_name):
        children = getattr(expr_stmt, 'children', ())
        if len(children) < 2:
            return False
        # Inspect only assignment LHS nodes (before the last '=' / annassign / augassign).
        last_op_idx = -1
        for idx, child in enumerate(children):
            if child.type == 'annassign':
                last_op_idx = idx
                break
            if child.type == 'operator' and child.value in AutocompleteProvider._ASSIGN_OPERATORS:
                last_op_idx = idx
        if last_op_idx <= 0:
            return False
        for lhs_child in children[:last_op_idx]:
            if lhs_child.type == 'operator' and lhs_child.value == '=':
                continue
            leaf = lhs_child.get_first_leaf()
            end_pos = lhs_child.end_pos
            while leaf is not None and leaf.start_pos < end_pos:
                if leaf.value == root_name:
                    return True
                leaf = leaf.get_next_leaf()
        return False

    @staticmethod
    def _ast_node_end_pos(base_pos, stmt_lines, node):
        end_lineno = getattr(node, 'end_lineno', None)
        end_col_offset = getattr(node, 'end_col_offset', None)
        if end_lineno is None or end_col_offset is None:
            lineno = getattr(node, 'lineno', None)
            col_offset = getattr(node, 'col_offset', None)
            if (lineno is None or col_offset is None
                    or not (1 <= lineno <= len(stmt_lines))):
                return None
            if isinstance(node, ast.Name):
                end_lineno = lineno
                end_col_offset = col_offset + len(node.id.encode('utf-8'))
            else:
                return None
        if not (1 <= end_lineno <= len(stmt_lines)):
            return None
        base_line, base_col = base_pos
        line_text = stmt_lines[end_lineno - 1]
        char_col = len(
            line_text.encode('utf-8')[:end_col_offset].decode('utf-8')
        )
        abs_line = base_line + end_lineno - 1
        abs_col = (base_col + char_col) if end_lineno == 1 else char_col
        return abs_line, abs_col

    @staticmethod
    def _subscript_slice_node(slice_node):
        # Python 3.7/3.8 wraps subscript slices in ast.Index(value=...).
        index_cls = getattr(ast, 'Index', None)
        if index_cls is not None and isinstance(slice_node, index_cls):
            return slice_node.value
        return slice_node

    @staticmethod
    def _dedupe_queue_entries(entries):
        seen = set()
        result = []
        for item in entries:
            defn_item, up = item
            key = (defn_item.module_path, defn_item.line, defn_item.column, up)
            if key not in seen:
                seen.add(key)
                result.append(item)
        return result

    @classmethod
    def _make_local_override(
        cls, target_parts, scoped_keys, scoped_queued, rebound, include_unrebound=False
    ):
        if not rebound and not include_unrebound:
            return None
        dedup_keys = list(dict.fromkeys(scoped_keys))
        dedup_queued = cls._dedupe_queue_entries(scoped_queued)
        if not rebound and not dedup_keys and not dedup_queued:
            return None
        return (target_parts, dedup_keys, dedup_queued, bool(rebound))

    @staticmethod
    def _definition_container(stmt):
        if stmt is None:
            return None
        if stmt.type == 'param':
            owner = stmt.parent
            while owner is not None and owner.type not in ('funcdef', 'lambdef'):
                owner = owner.parent
            if owner is not None and owner.type == 'funcdef':
                return next(
                    (child for child in owner.children if child.type == 'suite'),
                    None,
                )
            return None
        container = stmt.parent
        if container is not None and container.type in ('simple_stmt', 'error_node'):
            container = container.parent
        return container

    @classmethod
    def _suite_header_bound_parts(cls, suite_node):
        parent = getattr(suite_node, 'parent', None)
        if parent is None:
            return []
        children = getattr(parent, 'children', ())
        try:
            suite_idx = children.index(suite_node)
        except ValueError:
            return []
        target_codes = []
        if parent.type == 'for_stmt':
            # Only the loop body binds the loop target; skip any trailing else suite.
            is_else = (
                suite_idx >= 2
                and children[suite_idx - 2].type == 'keyword'
                and children[suite_idx - 2].value == 'else'
            )
            if not is_else and len(children) >= 2:
                target_codes.append(children[1].get_code(include_prefix=False))
        elif parent.type == 'with_stmt':
            for child in children[:suite_idx]:
                if child.type == 'with_item':
                    item_children = getattr(child, 'children', ())
                    for idx, item_child in enumerate(item_children[:-1]):
                        if item_child.type == 'keyword' and item_child.value == 'as':
                            target_codes.append(
                                item_children[idx + 1].get_code(include_prefix=False)
                            )
        elif parent.type == 'try_stmt':
            if suite_idx >= 2 and children[suite_idx - 2].type == 'except_clause':
                clause_children = getattr(children[suite_idx - 2], 'children', ())
                for idx, clause_child in enumerate(clause_children[:-1]):
                    if clause_child.type == 'keyword' and clause_child.value == 'as':
                        target_codes.append(
                            clause_children[idx + 1].get_code(include_prefix=False)
                        )
        bound = []
        for code in target_codes:
            try:
                node = ast.parse(f'{code} = None').body[0]
            except (SyntaxError, ValueError, IndexError):
                continue
            if isinstance(node, ast.Assign) and node.targets:
                bound.extend(cls._assigned_dotted_targets(node.targets[0]))
        return bound

    def _resolve_owner_attr_definitions(
        self,
        script,
        owner_line,
        owner_col,
        attr_name,
        def_cls,
        skip_aug=False,
        skip_stmt=None,
        skip_after_pos=None,
        skip_containers=None,
    ):
        resolved = []
        try:
            for owner_item in script.infer(line=owner_line, column=owner_col):
                for owner_val in owner_item._name.infer():
                    for filt in owner_val.get_filters():
                        matched = []
                        for attr_item in filt.get(attr_name):
                            attr_tn = getattr(attr_item, 'tree_name', None)
                            attr_stmt = (
                                attr_tn.get_definition()
                                if attr_tn is not None else None
                            )
                            if attr_stmt is not None:
                                if skip_stmt is not None and attr_stmt is skip_stmt:
                                    continue
                                if (skip_after_pos is not None
                                        and skip_containers
                                        and id(self._definition_container(attr_stmt)) in skip_containers
                                        and attr_stmt.start_pos >= skip_after_pos):
                                    continue
                                if skip_aug:
                                    try:
                                        attr_node = ast.parse(
                                            attr_stmt.get_code(include_prefix=False)
                                        ).body[0]
                                    except (SyntaxError, IndexError):
                                        attr_node = None
                                    if isinstance(attr_node, ast.AugAssign):
                                        continue
                            matched.append(attr_item)
                        if matched:
                            for attr_item in matched:
                                resolved.append(
                                    def_cls(script._inference_state, attr_item)
                                )
                            break
        except Exception:
            pass
        return resolved

    @classmethod
    def _extract_subscript_key(cls, atom_node):
        try:
            sub_node = ast.parse(
                atom_node.get_code(include_prefix=False), mode='eval'
            ).body
        except SyntaxError:
            return None, None
        if not (isinstance(sub_node, ast.Subscript)
                and isinstance(sub_node.value, (ast.Name, ast.Attribute))):
            return None, None
        target_dump = ast.dump(sub_node.value)
        try:
            key = ast.literal_eval(cls._subscript_slice_node(sub_node.slice))
        except (ValueError, TypeError):
            return target_dump, None
        return target_dump, key if isinstance(key, str) else None

    def _extract_mapping_arg_keys(
        self,
        arg,
        base_pos,
        stmt_lines,
        script,
        keys,
        queue,
        upper_pos,
        local_override=None,
        self_assign_context=None,
    ):
        if isinstance(arg, (ast.Dict, ast.BinOp, ast.Call, ast.Name, ast.Attribute)):
            self._extract_rhs_keys(
                arg, base_pos, stmt_lines, script, keys, queue, upper_pos,
                local_override=local_override,
                self_assign_context=self_assign_context,
            )
        elif isinstance(arg, (ast.List, ast.Tuple)):
            if all(isinstance(elt, (ast.List, ast.Tuple)) and len(elt.elts) == 2
                   for elt in arg.elts):
                for pair in arg.elts:
                    try:
                        key = ast.literal_eval(pair.elts[0])
                    except (ValueError, TypeError):
                        continue
                    if isinstance(key, str):
                        keys.append(key)

    def _extract_rhs_keys(
        self,
        expr,
        base_pos,
        stmt_lines,
        script,
        keys,
        queue,
        upper_pos,
        local_override=None,
        self_assign_context=None,
    ):
        if isinstance(expr, ast.Dict):
            for key_node, val_node in zip(expr.keys, expr.values):
                if key_node is None:
                    self._extract_rhs_keys(
                        val_node, base_pos, stmt_lines, script, keys, queue, upper_pos,
                        local_override=local_override,
                        self_assign_context=self_assign_context,
                    )
                    continue
                try:
                    key = ast.literal_eval(key_node)
                except (ValueError, TypeError):
                    continue
                if isinstance(key, str):
                    keys.append(key)
        elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
            self._extract_rhs_keys(
                expr.left, base_pos, stmt_lines, script, keys, queue, upper_pos,
                local_override=local_override,
                self_assign_context=self_assign_context,
            )
            self._extract_rhs_keys(
                expr.right, base_pos, stmt_lines, script, keys, queue, upper_pos,
                local_override=local_override,
                self_assign_context=self_assign_context,
            )
        elif isinstance(expr, ast.Call):
            func = expr.func
            try:
                func_end = self._ast_node_end_pos(base_pos, stmt_lines, func)
                if func_end is None:
                    is_dict_ctor = False
                else:
                    func_line, func_col = func_end
                    inferred_func = script.infer(line=func_line, column=func_col)
                    is_dict_ctor = bool(inferred_func) and all(
                        val.is_class() and self._is_builtins_dict_class(val)
                        for item in inferred_func
                        for val in item._name.infer()
                    )
            except Exception:
                is_dict_ctor = False
            if not is_dict_ctor:
                return
            for arg in expr.args:
                self._extract_mapping_arg_keys(
                    arg, base_pos, stmt_lines, script, keys, queue, upper_pos,
                    local_override=local_override,
                    self_assign_context=self_assign_context,
                )
            for kw in expr.keywords:
                if kw.arg:
                    keys.append(kw.arg)
                else:
                    self._extract_rhs_keys(
                        kw.value, base_pos, stmt_lines, script, keys, queue, upper_pos,
                        local_override=local_override,
                        self_assign_context=self_assign_context,
                    )
        elif isinstance(expr, (ast.Name, ast.Attribute)):
            expr_parts = self._dotted_name_parts(expr)
            if local_override is not None and expr_parts == local_override[0]:
                keys.extend(local_override[1])
                queue.extend(local_override[2])
                if local_override[3]:
                    return
            ref_end = self._ast_node_end_pos(base_pos, stmt_lines, expr)
            if ref_end is None:
                return
            ref_line, ref_col = ref_end
            try:
                goto_defs = list(script.goto(line=ref_line, column=ref_col))
            except Exception:
                goto_defs = []
            # Self-referencing attribute assignments in __init__ (e.g.
            # self.data = self.data | {...}) resolve back to themselves via
            # script.goto; fall back to owner filters to reach class attributes.
            if (self_assign_context is not None
                    and isinstance(expr, ast.Attribute)
                    and expr_parts == self_assign_context[1]
                    and goto_defs):
                current_stmt, _, skip_containers, def_cls = self_assign_context
                non_self_defs = []
                for defn in goto_defs:
                    defn_tn = getattr(defn._name, 'tree_name', None)
                    defn_stmt = defn_tn.get_definition() if defn_tn is not None else None
                    if defn_stmt is current_stmt:
                        continue
                    if (defn_stmt is not None and skip_containers
                            and id(self._definition_container(defn_stmt)) in skip_containers
                            and defn_stmt.start_pos >= upper_pos):
                        continue
                    non_self_defs.append(defn)
                if not non_self_defs:
                    owner_end = self._ast_node_end_pos(base_pos, stmt_lines, expr.value)
                    if owner_end is not None:
                        fallback_defs = self._resolve_owner_attr_definitions(
                            script,
                            owner_end[0],
                            owner_end[1],
                            expr.attr,
                            def_cls,
                            skip_stmt=current_stmt,
                            skip_after_pos=upper_pos,
                            skip_containers=skip_containers,
                        )
                        for defn in fallback_defs:
                            queue.append((defn, upper_pos))
                        return
                goto_defs = non_self_defs
            for defn in goto_defs:
                queue.append((defn, upper_pos))

    def _collect_scope_mutations(
        self,
        container,
        target_parts,
        start_pos,
        end_pos,
        script,
        queue,
        reset_on_assign=False,
        initial_state=None,
    ):
        if initial_state is not None:
            scoped_keys, scoped_queued, rebound = initial_state
        else:
            scoped_keys = []
            scoped_queued = []
            rebound = False
        stopped = False
        for sibling in getattr(container, 'children', ()):
            if stopped:
                break
            if sibling.end_pos <= start_pos or sibling.start_pos >= end_pos:
                continue
            # Parso already parsed the document; reject unrelated statements cheaply.
            if sibling.type == 'simple_stmt':
                candidates = sibling.children
            elif sibling.type == 'error_node':
                # Only inspect completed semicolon-delimited prefix statements
                # so inner/nested expressions inside error_node cannot leak.
                candidates = []
                children = sibling.children
                for idx in range(0, len(children) - 1, 2):
                    sep = children[idx + 1]
                    if sep.type != 'operator' or sep.value != ';':
                        break
                    candidates.append(children[idx])
            else:
                candidates = (sibling,)
            for candidate in candidates:
                if candidate.type not in ('atom_expr', 'expr_stmt'):
                    continue
                if not (start_pos <= candidate.start_pos and candidate.end_pos <= end_pos):
                    continue

                if candidate.type == 'atom_expr':
                    leaf = candidate.get_first_leaf()
                    if leaf is None or leaf.value != target_parts[0]:
                        continue
                    matched = 1
                    while matched < len(target_parts):
                        dot = leaf.get_next_leaf()
                        if dot is None or dot.value != '.':
                            break
                        next_part = dot.get_next_leaf()
                        if next_part is None or next_part.value != target_parts[matched]:
                            break
                        leaf = next_part
                        matched += 1
                    if matched != len(target_parts):
                        continue
                    after = leaf.get_next_leaf()
                    if after is None or after.value != '.':
                        continue
                    method = after.get_next_leaf()
                    if method is None or method.value not in ('update', 'setdefault'):
                        continue
                    candidate_code = candidate.get_code(include_prefix=False)
                    try:
                        statements = ast.parse(candidate_code).body
                    except (SyntaxError, ValueError):
                        continue
                    stmt_lines = re.split(r'\r\n|\r|\n', candidate_code)
                    local_override = self._make_local_override(
                        target_parts, scoped_keys, scoped_queued, rebound
                    )
                    for stmt_node in statements:
                        call = stmt_node.value if isinstance(stmt_node, ast.Expr) else None
                        if not (isinstance(call, ast.Call)
                                and isinstance(call.func, ast.Attribute)
                                and self._dotted_name_parts(call.func.value) == target_parts):
                            continue
                        if call.func.attr == 'update':
                            for kw in call.keywords:
                                if kw.arg:
                                    scoped_keys.append(kw.arg)
                                else:
                                    self._extract_rhs_keys(
                                        kw.value,
                                        candidate.start_pos,
                                        stmt_lines,
                                        script,
                                        scoped_keys,
                                        scoped_queued,
                                        upper_pos=candidate.start_pos,
                                        local_override=local_override,
                                    )
                            for arg in call.args:
                                self._extract_mapping_arg_keys(
                                    arg,
                                    candidate.start_pos,
                                    stmt_lines,
                                    script,
                                    scoped_keys,
                                    scoped_queued,
                                    upper_pos=candidate.start_pos,
                                    local_override=local_override,
                                )
                        elif call.func.attr == 'setdefault' and call.args:
                            try:
                                key = ast.literal_eval(call.args[0])
                            except (ValueError, TypeError):
                                key = None
                            if isinstance(key, str):
                                scoped_keys.append(key)
                    continue

                if not self._parso_lhs_mentions_name(candidate, target_parts[0]):
                    continue
                candidate_code = candidate.get_code(include_prefix=False)
                try:
                    statements = ast.parse(candidate_code).body
                except (SyntaxError, ValueError):
                    continue
                if len(statements) != 1:
                    continue
                node = statements[0]
                stmt_lines = re.split(r'\r\n|\r|\n', candidate_code)
                if isinstance(node, ast.Assign):
                    assigned_parts = []
                    for target in node.targets:
                        assigned_parts.extend(self._assigned_dotted_targets(target))
                    reassigned_exact = any(p == target_parts for p in assigned_parts)
                    reassigned_prefix = any(
                        target_parts[:len(p)] == p for p in assigned_parts
                    )
                    if reassigned_prefix:
                        if reset_on_assign:
                            local_override = self._make_local_override(
                                target_parts,
                                scoped_keys,
                                scoped_queued,
                                rebound,
                                include_unrebound=True,
                            )
                            scoped_keys.clear()
                            scoped_queued.clear()
                            rebound = reassigned_exact
                            if reassigned_exact:
                                for target in node.targets:
                                    matched_val, rhs_val = self._extract_assigned_value(
                                        target, node.value, target_parts
                                    )
                                    if matched_val and rhs_val is not None:
                                        self._extract_rhs_keys(
                                            rhs_val,
                                            candidate.start_pos,
                                            stmt_lines,
                                            script,
                                            scoped_keys,
                                            scoped_queued,
                                            upper_pos=candidate.start_pos,
                                            local_override=local_override,
                                        )
                                        break
                            continue
                        stopped = True
                        break
                    for target in node.targets:
                        if (isinstance(target, ast.Subscript)
                                and self._dotted_name_parts(target.value) == target_parts):
                            try:
                                key = ast.literal_eval(
                                    self._subscript_slice_node(target.slice)
                                )
                            except (ValueError, TypeError):
                                key = None
                            if isinstance(key, str):
                                scoped_keys.append(key)
                elif isinstance(node, ast.AnnAssign):
                    target_p = self._dotted_name_parts(node.target)
                    if target_p is not None and target_parts[:len(target_p)] == target_p:
                        if node.value is not None:
                            if reset_on_assign:
                                local_override = self._make_local_override(
                                    target_parts,
                                    scoped_keys,
                                    scoped_queued,
                                    rebound,
                                    include_unrebound=True,
                                )
                                scoped_keys.clear()
                                scoped_queued.clear()
                                rebound = target_p == target_parts
                                if rebound:
                                    self._extract_rhs_keys(
                                        node.value,
                                        candidate.start_pos,
                                        stmt_lines,
                                        script,
                                        scoped_keys,
                                        scoped_queued,
                                        upper_pos=candidate.start_pos,
                                        local_override=local_override,
                                    )
                                continue
                            stopped = True
                            break
                    elif (node.value is not None
                          and isinstance(node.target, ast.Subscript)
                          and self._dotted_name_parts(node.target.value) == target_parts):
                        try:
                            key = ast.literal_eval(
                                self._subscript_slice_node(node.target.slice)
                            )
                        except (ValueError, TypeError):
                            key = None
                        if isinstance(key, str):
                            scoped_keys.append(key)
                elif isinstance(node, ast.AugAssign):
                    if (isinstance(node.target, ast.Subscript)
                            and self._dotted_name_parts(node.target.value) == target_parts):
                        try:
                            key = ast.literal_eval(
                                self._subscript_slice_node(node.target.slice)
                            )
                        except (ValueError, TypeError):
                            key = None
                        if isinstance(key, str):
                            scoped_keys.append(key)
                    elif (isinstance(node.op, ast.BitOr)
                          and self._dotted_name_parts(node.target) == target_parts):
                        local_override = self._make_local_override(
                            target_parts, scoped_keys, scoped_queued, rebound
                        )
                        self._extract_rhs_keys(
                            node.value,
                            candidate.start_pos,
                            stmt_lines,
                            script,
                            scoped_keys,
                            scoped_queued,
                            upper_pos=candidate.start_pos,
                            local_override=local_override,
                        )
        if initial_state is None:
            queue.extend(scoped_queued)
        return scoped_keys, rebound

    def _static_dict_keys(
        self,
        sub_script,
        line,
        receiver_end,
        fallback_script=None,
        receiver_parts=None,
    ):
        keys = []
        try:
            sub_comps = sub_script.complete(
                line=line, column=receiver_end + 1, fuzzy=False
            )
            for comp in sub_comps:
                if comp.type != 'string':
                    continue
                try:
                    key = ast.literal_eval(comp.name)
                except (ValueError, SyntaxError):
                    continue
                if isinstance(key, str):
                    keys.append(key)
        except Exception:
            pass
        script = fallback_script if fallback_script is not None else sub_script
        cursor_pos = (line, receiver_end)
        cursor_containers = []
        cursor_leaf = None
        module_node = getattr(script, '_module_node', None)
        if module_node is not None and receiver_parts:
            try:
                cursor_leaf = module_node.get_leaf_for_position(
                    (line, max(receiver_end - 1, 0))
                )
                node_iter = cursor_leaf
                while node_iter is not None:
                    if node_iter.type == 'lambdef':
                        # Lambdas are deferred callables, so enclosing module/function
                        # scopes may legally define referenced globals after the lambda.
                        break
                    if node_iter.type in ('file_input', 'suite'):
                        cursor_containers.append(node_iter)
                        parent_type = (
                            node_iter.parent.type
                            if node_iter.parent is not None else None
                        )
                        if node_iter.type == 'file_input' or parent_type in ('funcdef', 'classdef'):
                            break
                    node_iter = node_iter.parent
                cursor_containers.reverse()
            except Exception:
                cursor_containers = []
                cursor_leaf = None

        try:
            queue = [
                (defn, cursor_pos)
                for defn in script.goto(line=line, column=receiver_end)
            ]
        except Exception:
            return keys
        visited_max_pos = {}
        scanned_max_pos = {}
        subscript_keys = []
        cursor_mutations = []
        cursor_rebound = False

        # Drop same-container definitions positioned at or after the cursor
        # (e.g. later self.data = ... in __init__) so future keys do not leak.
        container_index_by_id = {id(c): i for i, c in enumerate(cursor_containers)}
        if container_index_by_id and queue:
            filtered_queue = []
            had_post_cursor_def = False
            post_cursor_def_cls = None
            for defn, up in queue:
                if defn.module_path == script.path:
                    tn = getattr(defn._name, 'tree_name', None)
                    defn_stmt = tn.get_definition() if tn is not None else None
                    defn_container = self._definition_container(defn_stmt)
                    if (defn_stmt is not None
                            and id(defn_container) in container_index_by_id
                            and defn_stmt.start_pos >= cursor_pos):
                        had_post_cursor_def = True
                        post_cursor_def_cls = type(defn)
                        continue
                filtered_queue.append((defn, up))
            if had_post_cursor_def:
                keys = []
                queue = filtered_queue
                if (not queue and receiver_parts and len(receiver_parts) > 1
                        and cursor_leaf is not None and post_cursor_def_cls is not None):
                    dot = cursor_leaf.get_previous_leaf()
                    owner_leaf = (
                        dot.get_previous_leaf()
                        if dot is not None and dot.value == '.' else None
                    )
                    if owner_leaf is not None:
                        owner_line, owner_col = owner_leaf.end_pos
                        fallback_defs = self._resolve_owner_attr_definitions(
                            script,
                            owner_line,
                            owner_col,
                            receiver_parts[-1],
                            post_cursor_def_cls,
                            skip_after_pos=cursor_pos,
                            skip_containers=container_index_by_id,
                        )
                        for defn in fallback_defs:
                            queue.append((defn, cursor_pos))

        # Scan enclosing cursor containers for receiver mutations. If a non-augmented
        # definition lives in an outer container (e.g. module or __init__), still scan
        # strictly deeper active suites (e.g. if/for/with/try) up to cursor_pos.
        deepest_def_idx = -1
        if cursor_containers and receiver_parts:
            for defn, _ in queue:
                if defn.module_path != script.path:
                    continue
                tn = getattr(defn._name, 'tree_name', None)
                if tn is None:
                    continue
                defn_stmt = tn.get_definition()
                defn_pos = defn_stmt.start_pos if defn_stmt is not None else tn.start_pos
                if defn_pos >= cursor_pos:
                    continue
                if defn_stmt is not None:
                    try:
                        defn_code = defn_stmt.get_code(include_prefix=False)
                        if defn_stmt.type == 'param':
                            defn_code = defn_code.rstrip().rstrip(',')
                        defn_node = ast.parse(defn_code).body[0]
                    except (SyntaxError, IndexError):
                        defn_node = None
                    if isinstance(defn_node, ast.AugAssign):
                        continue
                    defn_container = self._definition_container(defn_stmt)
                    idx = container_index_by_id.get(id(defn_container), -1)
                    if idx == -1 and len(receiver_parts) == 1:
                        # Bare-variable bindings inside nested branches (e.g. if/for)
                        # belong to their enclosing cursor container; do not re-scan
                        # that outer container with reset_on_assign=True.
                        for c_idx, c in enumerate(cursor_containers):
                            if c.start_pos <= defn_pos <= c.end_pos:
                                idx = c_idx
                elif len(receiver_parts) == 1:
                    # Subscript assignments (e.g. d['k'] = 1) have defn_stmt is None;
                    # map to the deepest enclosing cursor container so earlier opaque
                    # bindings in that container are not wiped.
                    idx = -1
                    for c_idx, c in enumerate(cursor_containers):
                        if c.start_pos <= defn_pos <= c.end_pos:
                            idx = c_idx
                else:
                    idx = -1
                if idx > deepest_def_idx:
                    deepest_def_idx = idx

        containers_to_scan = (
            cursor_containers[deepest_def_idx + 1:]
            if (cursor_containers and receiver_parts)
            else []
        )
        if containers_to_scan:
            scoped_keys = []
            cursor_queue = []
            rebound = False
            for container in containers_to_scan:
                bound_parts = self._suite_header_bound_parts(container)
                if any(receiver_parts[:len(p)] == p for p in bound_parts):
                    scoped_keys.clear()
                    cursor_queue.clear()
                    rebound = False
                _, rebound = self._collect_scope_mutations(
                    container,
                    receiver_parts,
                    (0, 0),
                    cursor_pos,
                    script,
                    cursor_queue,
                    reset_on_assign=True,
                    initial_state=(scoped_keys, cursor_queue, rebound),
                )
            cursor_mutations = scoped_keys
            cursor_rebound = rebound
            if cursor_rebound:
                keys = []
                queue = cursor_queue
            else:
                queue.extend(cursor_queue)

        while queue:
            definition, upper_pos = queue.pop(0)
            if definition.module_path != script.path:
                continue
            pos = (definition.line, definition.column)
            prev_max = visited_max_pos.get(pos)
            if prev_max is not None and upper_pos <= prev_max:
                continue
            visited_max_pos[pos] = upper_pos
            tree_name = getattr(definition._name, 'tree_name', None)
            if tree_name is None:
                continue
            stmt = tree_name.get_definition()
            if stmt is None:
                if prev_max is not None:
                    continue
                # Walk backward across subscript mutations (=, +=, |=, annassign,
                # chained assignments) so dict subclasses reach their constructor.
                parent = tree_name.parent
                atom = parent.parent if (parent is not None and parent.type == 'trailer') else parent
                if (atom is not None and atom.type == 'atom_expr'
                        and atom.parent is not None and atom.parent.type == 'expr_stmt'):
                    siblings = atom.parent.children
                    atom_idx = siblings.index(atom)
                    after = siblings[atom_idx + 1:]
                    has_assign_op = any(
                        child.type == 'operator' and child.value in self._ASSIGN_OPERATORS
                        for child in after
                    )
                    annassign = next(
                        (child for child in after if child.type == 'annassign'), None
                    )
                    is_lhs = has_assign_op or annassign is not None
                    assigns_key = has_assign_op or (
                        annassign is not None
                        and any(
                            child.type == 'operator' and child.value == '='
                            for child in annassign.children
                        )
                    )
                    if is_lhs:
                        if assigns_key:
                            target_dump, key = self._extract_subscript_key(atom)
                            if key is not None:
                                subscript_keys.append(key)
                            if target_dump is not None:
                                # Also collect earlier chained LHS subscripts targeting
                                # the same dict in this expr_stmt (e.g. c['a'] = c['b'] = 1).
                                for prev in reversed(siblings[:atom_idx]):
                                    if prev.type != 'atom_expr':
                                        continue
                                    prev_dump, prev_key = self._extract_subscript_key(prev)
                                    if prev_dump == target_dump and prev_key is not None:
                                        subscript_keys.append(prev_key)
                        try:
                            for prev_def in script.goto(
                                line=definition.line,
                                column=definition.column + len(tree_name.value),
                            ):
                                queue.append((prev_def, upper_pos))
                        except Exception:
                            pass
                continue

            stmt_container = self._definition_container(stmt)
            if (id(stmt_container) in container_index_by_id
                    and stmt.start_pos >= upper_pos):
                continue

            stmt_target_parts = None
            if tree_name.parent is None or tree_name.parent.type != 'trailer':
                stmt_target_parts = (tree_name.value,)
            else:
                atom = tree_name.parent.parent
                if atom is not None and atom.type == 'atom_expr':
                    try:
                        atom_ast = ast.parse(
                            atom.get_code(include_prefix=False), mode='eval'
                        ).body
                        stmt_target_parts = self._dotted_name_parts(atom_ast)
                    except SyntaxError:
                        stmt_target_parts = None

            if prev_max is None:
                stmt_code = stmt.get_code(include_prefix=False)
                if stmt.type == 'param':
                    stmt_code = stmt_code.rstrip().rstrip(',')
                node = None
                try:
                    node = ast.parse(stmt_code).body[0]
                except (SyntaxError, IndexError):
                    node = None

                if node is not None:
                    # Match ast.parse line splitting (\r\n, \r, \n only) before
                    # converting AST UTF-8 byte offsets to Unicode columns.
                    stmt_lines = re.split(r'\r\n|\r|\n', stmt_code)
                    rhs = None
                    self_assign_context = None
                    if isinstance(node, ast.Assign) and node.targets:
                        if all(isinstance(target, (ast.Name, ast.Attribute)) for target in node.targets):
                            rhs = node.value
                        elif stmt_target_parts is not None:
                            for target in node.targets:
                                matched_val, rhs_val = self._extract_assigned_value(
                                    target, node.value, stmt_target_parts
                                )
                                if matched_val and rhs_val is not None:
                                    rhs = rhs_val
                                    break
                        if stmt_target_parts is not None and len(stmt_target_parts) > 1:
                            skip_containers = set(container_index_by_id)
                            if stmt_container is not None:
                                skip_containers.add(id(stmt_container))
                            self_assign_context = (
                                stmt, stmt_target_parts, skip_containers, type(definition)
                            )
                    elif isinstance(node, ast.AnnAssign) and node.value is not None:
                        rhs = node.value
                        if stmt_target_parts is not None and len(stmt_target_parts) > 1:
                            skip_containers = set(container_index_by_id)
                            if stmt_container is not None:
                                skip_containers.add(id(stmt_container))
                            self_assign_context = (
                                stmt, stmt_target_parts, skip_containers, type(definition)
                            )
                    elif (isinstance(node, ast.AugAssign)
                            and isinstance(node.op, ast.BitOr)
                            and isinstance(node.target, (ast.Name, ast.Attribute))):
                        rhs = node.value
                        if isinstance(node.target, ast.Name):
                            # Resolve before the mutation; Script.goto on its LHS returns itself.
                            previous = definition._name.parent_context.goto(
                                tree_name, position=stmt.start_pos
                            )
                            queue.extend(
                                (type(definition)(script._inference_state, name), stmt.start_pos)
                                for name in previous
                            )
                        elif isinstance(node.target, ast.Attribute):
                            owner_end = self._ast_node_end_pos(
                                stmt.start_pos, stmt_lines, node.target.value
                            )
                            if owner_end is not None:
                                skip_containers = set(container_index_by_id)
                                if stmt_container is not None:
                                    skip_containers.add(id(stmt_container))
                                prev_defs = self._resolve_owner_attr_definitions(
                                    script,
                                    owner_end[0],
                                    owner_end[1],
                                    node.target.attr,
                                    type(definition),
                                    skip_aug=True,
                                    skip_after_pos=stmt.start_pos,
                                    skip_containers=skip_containers or None,
                                )
                                for prev_def in prev_defs:
                                    queue.append((prev_def, stmt.start_pos))
                    if rhs is not None:
                        self._extract_rhs_keys(
                            rhs,
                            stmt.start_pos,
                            stmt_lines,
                            script,
                            keys,
                            queue,
                            upper_pos=stmt.start_pos,
                            self_assign_context=self_assign_context,
                        )

            # Read later literal updates in the same scope without calling user code.
            container = stmt_container if stmt_target_parts is not None else None
            if container is not None and container.type in ('file_input', 'suite'):
                in_container = (
                    container.start_pos <= upper_pos <= container.end_pos
                )
                scan_end = upper_pos if in_container else container.end_pos
                scan_key = (id(container), stmt_target_parts, stmt.end_pos)
                prev_scan_end = scanned_max_pos.get(scan_key)
                delta_start = (
                    max(stmt.end_pos, prev_scan_end)
                    if prev_scan_end is not None else stmt.end_pos
                )
                if delta_start < scan_end:
                    scanned_max_pos[scan_key] = scan_end
                    scope_keys, _ = self._collect_scope_mutations(
                        container,
                        stmt_target_parts,
                        delta_start,
                        scan_end,
                        script,
                        queue,
                        reset_on_assign=False,
                    )
                    keys.extend(scope_keys)

        if cursor_mutations:
            keys.extend(cursor_mutations)
        if subscript_keys:
            keys.extend(reversed(subscript_keys))
        return keys

    def get_completions(self, text, line, column, namespace=None, fuzzy=True, context=None, prefer_single_quotes=False, runtime_only=False, static_only=False, search_paths=None):
        """
        Returns a list of CompletionItem objects.
        """
        comp_items = []
        lines = text.split('\n')
        before = lines[line - 1][:column]
        key_match, is_subscript = self._find_dict_key_match(lines, line, column)
        if key_match:
            receiver = before[:key_match.start()]
            receiver_end = len(receiver.rstrip())
            receiver_expr = receiver[:receiver_end]
            name = re.search(r'(?<!\.)\b([^\W\d]\w*(?:\.[^\W\d]\w*)*)$', receiver_expr)
            if name and receiver_expr[:name.start()].rstrip().endswith('.'):
                name = None
            parts = name.group(1).split('.') if name else []
            live = bool(parts and namespace and parts[0] in namespace)
            value = namespace[parts[0]] if live else None
            live_attr_error = False
            if live:
                try:
                    for part in parts[1:]:
                        value = inspect.getattr_static(value, part)
                except (AttributeError, TypeError):
                    if not is_subscript:
                        return None if runtime_only else []
                    live_attr_error = True
            is_dict = isinstance(value, dict) if (live and not live_attr_error) else False
            if live and not is_dict:
                if not is_subscript:
                    return None if runtime_only else []
            else:
                sub_script = None
                fallback_script = None
                if not live and not runtime_only:
                    try:
                        jedi = self._get_jedi()
                        project = (
                            jedi.Project(os.getcwd(), added_sys_path=search_paths)
                            if search_paths is not None else None
                        )
                        # Analyze the equivalent subscript without executing .get(),
                        # balancing enclosing delimiters on the cursor line and using
                        # an isolated virtual path to avoid mutating shared parso cache.
                        cursor_line = lines[line - 1]
                        initial_quote = (
                            self._open_multiline_quote(lines[:line - 1])
                            if ('"""' in cursor_line or "'''" in cursor_line
                                or '\\{' in cursor_line[:receiver_end]) else None
                        )
                        sub_lines = list(lines)
                        sub_lines[line - 1] = self._replace_get_with_subscript(
                            cursor_line,
                            receiver_end,
                            column=column,
                            initial_quote=initial_quote,
                            open_char='[' if is_subscript else '(',
                            close_char=']' if is_subscript else ')',
                        )
                        sub_text = '\n'.join(sub_lines)
                        sub_script = jedi.Script(
                            code=sub_text, path='__mse_dict_subscript__.py', project=project
                        )
                        inferred = sub_script.infer(line=line, column=receiver_end)
                        is_dict = bool(inferred) and all(
                            any(self._is_builtins_dict_class(val.py__class__())
                                for val in item._name.infer())
                            for item in inferred)
                        if not inferred:
                            fallback_script = jedi.Script(code=text, project=project)
                            inferred = fallback_script.infer(line=line, column=receiver_end)
                            is_dict = bool(inferred) and all(
                                any(self._is_builtins_dict_class(val.py__class__())
                                    for val in item._name.infer())
                                for item in inferred)
                    except Exception:
                        is_dict = False
                if is_dict:
                    argument = (
                        before[key_match.start() + 1:].lstrip()
                        if is_subscript
                        else before[key_match.start():].split('(', 1)[1].lstrip()
                    )
                    keys = (
                        list(dict.keys(value))
                        if live else self._static_dict_keys(
                            sub_script,
                            line,
                            receiver_end,
                            fallback_script=fallback_script,
                            receiver_parts=tuple(parts) if parts else None,
                        )
                    )
                    quote = argument[:1] or ("'" if prefer_single_quotes else '"')
                    prefix = argument[1:] if argument else ''
                    items = []
                    for key in (keys if live else dict.fromkeys(keys)):
                        if not isinstance(key, str):
                            continue
                        literal = json.dumps(key, ensure_ascii=False)
                        if quote == "'":
                            literal = "'" + literal[1:-1].replace('\\"', '"').replace("'", "\\'") + "'"
                        letters = iter(literal[1:-1].lower())
                        matches = (all(char in letters for char in prefix.lower())
                                   if fuzzy else literal[1:-1].startswith(prefix))
                        if matches:
                            items.append(CompletionItem(
                                literal, None, 'string', prefix_length=len(argument)))
                    return items or (None if live and runtime_only else [])
                elif not is_subscript:
                    return []
        context_completer = False

        preferred_quote = "'" if prefer_single_quotes else '"'
        other_quote = '"' if prefer_single_quotes else "'"
        if runtime_only and context not in managers.contextCompleters:
            runtime_items = self._runtime_completions(text, line, column, namespace or {})
            if runtime_items:
                return runtime_items
        current_line = text.split('\n')[line - 1][:column] if text else ''
        needs_runtime = context or re.search(r'\.|^\s*from\s', current_line)
        namespace = (
            self._completion_namespace(text, line, namespace)
            if not static_only and (not runtime_only or needs_runtime)
            else dict(namespace or {})
        )

        def format_quotes(name, complete, comp_type):
            if comp_type == 'string' or (len(name) >= 2 and name[0] in ('"', "'") and name[-1] in ('"', "'")):
                # Convert quotes in name
                if len(name) >= 2 and name[0] == other_quote and name[-1] == other_quote:
                    name = preferred_quote + name[1:-1] + preferred_quote
                # Convert quotes in complete
                if complete:
                    if len(complete) >= 2 and complete[0] == other_quote and complete[-1] == other_quote:
                        complete = preferred_quote + complete[1:-1] + preferred_quote
                    elif complete[0] == other_quote:
                        complete = preferred_quote + complete[1:]
                    elif complete[-1] == other_quote:
                        complete = complete[:-1] + preferred_quote
            return name, complete

        # 1. Try Context-Specific Completers (e.g., Maya, Nuke specific cmds)
        if not static_only and context and context in managers.contextCompleters:
            current_line_text = text.split('\n')[line - 1] if text else ''
            # We don't have exact cursor offset here easily, but managers used it roughly
            # The original code passed `line` string to contextCompleters.
            try:
                comp, extra = managers.contextCompleters[context](current_line_text, namespace)
            except ImportError:
                comp, extra = None, None
            if comp or extra:
                context_completer = True
                for name, complete, end_char in (comp or []) + (extra or []):
                    name, complete = format_quotes(
                        name,
                        complete,
                        'statement',
                    )
                    comp_items.append(CompletionItem(
                        name,
                        complete,
                        'statement',
                        end_char=end_char,
                    ))
                
                if comp_items:
                    return comp_items

        if not static_only and context == 'maya':
            call_ctx = self._find_call_kwarg_context(text, line, column)
            if call_ctx:
                cmd_name = self._resolve_maya_command_name(call_ctx[0], namespace, context)
                if cmd_name:
                    flag_items = self._get_mel_provider().get_python_flag_completions(
                        cmd_name,
                        prefix=call_ctx[1],
                        fuzzy=fuzzy,
                    )
                    if flag_items:
                        return flag_items
        elif not static_only and context in self._DOC_KWARG_CONTEXTS:
            call_ctx = self._find_call_kwarg_context(text, line, column)
            if call_ctx:
                doc_items = self._get_doc_kwarg_completions(
                    call_ctx[0],
                    call_ctx[1],
                    namespace,
                    fuzzy=fuzzy,
                )
                if doc_items:
                    return doc_items

        runtime_items = [] if static_only else self._runtime_completions(
            text,
            line,
            column,
            namespace,
        )
        if runtime_items:
            return runtime_items

        # Complex live expressions must stay in the application's interpreter.
        live_roots = re.findall(r'\b([A-Za-z_]\w*)(?=[.\[(])', current_line)
        if runtime_only and not any(name in namespace for name in live_roots):
            return []

        # 2. Fallback to Jedi Autocompletion
        if not context_completer:
            jedi = self._get_jedi()
            project = None
            if search_paths is not None:
                project = jedi.Project(os.getcwd(), added_sys_path=search_paths)
            
            # Prepend autoImports if necessary
            offs = 0
            if context and context in managers.autoImport:
                autoImp = managers.autoImport.get(context, '')
                text = autoImp + text
                offs = len(autoImp.split('\n')) - 1
            
            # Shift the line number due to autoImports
            jedi_line = line + offs
            
            try:
                if namespace:
                    script = jedi.Interpreter(
                        text,
                        namespaces=[namespace],
                        project=project,
                    )
                else:
                    script = jedi.Script(code=text, project=project)
                    
                jedi_comps = script.complete(line=jedi_line, column=column, fuzzy=fuzzy)
                if context in self._DOC_KWARG_CONTEXTS and self._find_call_kwarg_context(text, jedi_line, column):
                    param_comps = [
                        c for c in jedi_comps
                        if c.type == 'param' or c.name.endswith('=')
                    ]
                    if param_comps:
                        jedi_comps = param_comps
                
                for c in jedi_comps:
                    # Filter out 'mro' as original code did
                    if c.name == 'mro':
                        continue
                    
                    prefix_len = 0
                    if hasattr(c, 'get_completion_prefix_length'):
                        prefix_len = c.get_completion_prefix_length()

                    name, complete = format_quotes(c.name, c.complete, c.type)

                    comp_items.append(CompletionItem(
                        name=name,
                        complete=complete,
                        comp_type=c.type,
                        prefix_length=prefix_len,
                        docstring_loader=c.docstring,
                    ))
            except Exception:
                pass

        # Filter completions for dictionary keys if inside brackets
        current_line_text = text.split('\n')[line - 1] if text else ''
        prefix = current_line_text[:column]
        if re.search(r'(?:\w+|\)|\]|\})\s*\[\s*[\'"]?\s*\w*$', prefix):
            string_comps = [c for c in comp_items if c.type == 'string' or (len(c.name) >= 2 and c.name[0] in ('"', "'") and c.name[-1] in ('"', "'"))]
            if string_comps:
                comp_items = string_comps

        return self._sort_completions_by_visibility(comp_items)
