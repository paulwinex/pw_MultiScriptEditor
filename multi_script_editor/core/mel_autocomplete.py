import re

from multi_script_editor.core.autocomplete_provider import CompletionItem

MEL_KEYWORDS = (
    'proc',
    'global',
    'source',
    'eval',
    'evalDeferred',
    'catch',
    'catchQuiet',
    'int',
    'float',
    'string',
    'vector',
    'matrix',
    'if',
    'else',
    'for',
    'while',
    'do',
    'switch',
    'case',
    'default',
    'break',
    'continue',
    'return',
    'in',
    'true',
    'false',
    'on',
    'off',
    'yes',
    'no',
)

MEL_BUILTINS = (
    'print',
    'warning',
    'error',
    'whatIs',
    'env',
    'size',
    'clear',
    'tokenize',
    'substitute',
    'match',
    'gmatch',
    'startsWith',
    'endsWith',
    'sort',
    'stringArrayContains',
    'stringArrayRemove',
    'stringArrayRemoveDuplicates',
    'stringArrayCatenate',
    'stringArrayToString',
    'stringToStringArray',
)

MAX_MEL_COMPLETIONS = 150

_PROC_PATTERN = re.compile(
    r'^\s*(?:global\s+)?proc\s+(?:(?:int|float|string|vector|matrix)(?:\s*\[\s*\])?\s+)?([A-Za-z_]\w*)\s*\(([^)]*)\)',
    re.MULTILINE,
)
_VAR_PATTERN = re.compile(r'\$[A-Za-z_]\w*')
_HELP_FLAG_PATTERN = re.compile(
    r'^\s*(-[A-Za-z][A-Za-z0-9_]*)(?:\s+(-[A-Za-z][A-Za-z0-9_]*))?(?:\s+(.*))?$'
)


class MelAutocompleteProvider:
    """Provide synchronous MEL completions for keywords, script symbols, and live Maya commands."""

    def __init__(self, cmds_module=None, mel_module=None):
        self._cmds_module = cmds_module
        self._mel_module = mel_module
        self._maya_commands_cache = None
        self._maya_env_vars_cache = None
        self._command_help_cache = {}
        self._command_flags_cache = {}

    def _get_maya_modules(self):
        if self._cmds_module is not None or self._mel_module is not None:
            return self._cmds_module, self._mel_module
        try:
            from maya import cmds, mel
            return cmds, mel
        except ImportError:
            return None, None

    @staticmethod
    def is_in_comment_or_string(line_prefix):
        """Return True if the cursor at the end of line_prefix is inside a // comment or unclosed string."""
        in_string = False
        escaped = False
        i = 0
        length = len(line_prefix)
        while i < length:
            ch = line_prefix[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == '\\':
                    escaped = True
                elif ch == '"':
                    in_string = False
                i += 1
                continue
            if ch == '"':
                in_string = True
                i += 1
                continue
            if ch == '/' and i + 1 < length and line_prefix[i + 1] == '/':
                return True
            i += 1
        return in_string

    @staticmethod
    def _match_score(name, prefix, fuzzy):
        if not prefix:
            return (0, name.lower())
        if name.startswith(prefix):
            return (0, name.lower())
        if name.lower().startswith(prefix.lower()):
            return (1, name.lower())
        if fuzzy:
            letters = iter(name.lower())
            if all(char in letters for char in prefix.lower()):
                return (2, name.lower())
        return None

    @staticmethod
    def _make_item(name, prefix, comp_type, docstring_val="", docstring_loader=None):
        complete = name[len(prefix):] if name.startswith(prefix) else ''
        return CompletionItem(
            name,
            complete,
            comp_type,
            docstring_val=docstring_val,
            prefix_length=len(prefix),
            docstring_loader=docstring_loader,
        )

    @staticmethod
    def _extract_script_vars(text, prefix):
        counts = {}
        for match in _VAR_PATTERN.finditer(text or ''):
            name = match.group(0)
            counts[name] = counts.get(name, 0) + 1
        if prefix in counts and counts[prefix] <= 1:
            del counts[prefix]
        return sorted(counts.keys())

    @staticmethod
    def _extract_script_procs(text):
        procs = {}
        for match in _PROC_PATTERN.finditer(text or ''):
            name = match.group(1)
            if name not in procs:
                procs[name] = match.group(0).strip()
        return procs

    @staticmethod
    def _normalize_string_list(raw):
        if raw is None:
            return []
        if isinstance(raw, str):
            return raw.split()
        return [str(item).strip() for item in raw if item and str(item).strip()]

    def _get_maya_commands(self):
        if self._maya_commands_cache is not None:
            return self._maya_commands_cache
        cmds, mel = self._get_maya_modules()
        commands = []
        if cmds is not None and hasattr(cmds, 'help'):
            try:
                commands = self._normalize_string_list(cmds.help(list='*'))
            except Exception:
                commands = []
        if not commands and mel is not None and hasattr(mel, 'eval'):
            try:
                commands = self._normalize_string_list(mel.eval('help -list "*"'))
            except Exception:
                commands = []
        if not commands and cmds is not None:
            try:
                commands = [name for name in dir(cmds) if name and not name.startswith('_')]
            except Exception:
                commands = []
        self._maya_commands_cache = sorted(set(commands))
        return self._maya_commands_cache

    def _get_maya_env_vars(self):
        if self._maya_env_vars_cache is not None:
            return self._maya_env_vars_cache
        _, mel = self._get_maya_modules()
        if mel is None or not hasattr(mel, 'eval'):
            self._maya_env_vars_cache = []
            return self._maya_env_vars_cache
        try:
            raw = self._normalize_string_list(mel.eval('env'))
            env_vars = sorted({
                item if item.startswith('$') else f'${item}'
                for item in raw
            })
        except Exception:
            env_vars = []
        self._maya_env_vars_cache = env_vars
        return self._maya_env_vars_cache

    def _get_command_help(self, cmd_name):
        if cmd_name in self._command_help_cache:
            return self._command_help_cache[cmd_name]
        cmds, _ = self._get_maya_modules()
        help_text = ''
        if cmds is not None and hasattr(cmds, 'help'):
            try:
                help_text = str(cmds.help(cmd_name) or '')
            except Exception:
                help_text = ''
        self._command_help_cache[cmd_name] = help_text
        return help_text

    @staticmethod
    def _parse_help_flags(cmd_name, help_text):
        flags = []
        seen = set()
        for line in (help_text or '').splitlines():
            match = _HELP_FLAG_PATTERN.match(line)
            if not match:
                continue
            first_flag, second_flag, arg_info = match.groups()
            arg_info = (arg_info or '').strip()
            if second_flag:
                doc = f'{cmd_name}  {first_flag} / {second_flag}  {arg_info}'.strip()
                flag_names = (second_flag, first_flag)
            else:
                doc = f'{cmd_name}  {first_flag}  {arg_info}'.strip()
                flag_names = (first_flag,)
            for flag_name in flag_names:
                if flag_name not in seen:
                    seen.add(flag_name)
                    flags.append((flag_name, doc))
        return flags

    def _get_command_flags(self, cmd_name):
        if cmd_name not in self._command_flags_cache:
            help_text = self._get_command_help(cmd_name)
            self._command_flags_cache[cmd_name] = self._parse_help_flags(cmd_name, help_text)
        return self._command_flags_cache[cmd_name]

    @staticmethod
    def _active_statement_command(line_before_flag):
        segment = re.split(r'[;{}`]', line_before_flag)[-1]
        match = re.match(r'^\s*([A-Za-z_]\w*)\b', segment)
        return match.group(1) if match else None

    def get_completions(self, text, line, column, fuzzy=True, context=None):
        """Return ranked MEL CompletionItem objects for the given cursor position."""
        lines = (text or '').splitlines()
        if 1 <= line <= len(lines):
            current_line = lines[line - 1][:max(column, 0)]
        else:
            current_line = ''

        if self.is_in_comment_or_string(current_line):
            return []

        var_match = re.search(r'(\$[A-Za-z0-9_]*)$', current_line)
        if var_match:
            prefix = var_match.group(1)
            candidates = list(self._extract_script_vars(text, prefix))
            if context == 'maya':
                candidates.extend(self._get_maya_env_vars())
            return self._rank_and_build(
                ((name, 'instance', '', None) for name in candidates),
                prefix,
                fuzzy,
            )

        flag_match = re.search(r'(?:^|\s)(-[A-Za-z0-9_]*)$', current_line)
        if flag_match:
            prefix = flag_match.group(1)
            cmd_name = self._active_statement_command(current_line[:flag_match.start(1)])
            if not cmd_name or context != 'maya':
                return []
            flags = self._get_command_flags(cmd_name)
            return self._rank_and_build(
                ((flag_name, 'param', doc, None) for flag_name, doc in flags),
                prefix,
                fuzzy,
            )

        ident_match = re.search(r'([A-Za-z_]\w*)$', current_line)
        prefix = ident_match.group(1) if ident_match else ''

        def iter_identifier_candidates():
            for proc_name, sig in self._extract_script_procs(text).items():
                yield proc_name, 'method', sig, None
            for kw in MEL_KEYWORDS:
                yield kw, 'keyword', '', None
            for builtin in MEL_BUILTINS:
                yield builtin, 'function', '', None
            if context == 'maya':
                for cmd_name in self._get_maya_commands():
                    yield (
                        cmd_name,
                        'function',
                        '',
                        lambda name=cmd_name: self._get_command_help(name),
                    )

        return self._rank_and_build(iter_identifier_candidates(), prefix, fuzzy)

    def get_python_flag_completions(self, cmd_name, prefix='', fuzzy=True):
        """Return Python kwarg-style CompletionItems (e.g. 'radius=') for a Maya command."""
        flags = self._get_command_flags(cmd_name)
        if not flags:
            return []
        candidates = (
            (f"{flag_name.lstrip('-')}=", 'param', doc, None)
            for flag_name, doc in flags
        )
        return self._rank_and_build(candidates, prefix or '', fuzzy)

    def _rank_and_build(self, candidates, prefix, fuzzy):
        seen = set()
        scored = []
        for name, comp_type, docstring_val, docstring_loader in candidates:
            if name in seen:
                continue
            score = self._match_score(name, prefix, fuzzy)
            if score is None:
                continue
            seen.add(name)
            scored.append((score, name, comp_type, docstring_val, docstring_loader))
        scored.sort(key=lambda entry: entry[0])
        return [
            self._make_item(name, prefix, comp_type, docstring_val, docstring_loader)
            for _, name, comp_type, docstring_val, docstring_loader in scored[:MAX_MEL_COMPLETIONS]
        ]
