import ast
import re


_PY_CLASS_RE = re.compile(r'^(\s*)class\s+(\w+)')
_PY_DEF_RE = re.compile(r'^(\s*)(?:async\s+)?def\s+(\w+)')
_PY_CONST_RE = re.compile(r'^([A-Z_][A-Z0-9_]+)\s*=')

_JS_CLASS_RE = re.compile(r'^(\s*)class\s+(\w+)')
_JS_FUNC_RE = re.compile(r'^(\s*)(?:async\s+)?function\s+(\w+)')
_JS_ARROW_RE = re.compile(
    r'^(\s*)(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:\([^)]*\)|[a-zA-Z0-9_]+)\s*=>'
)

_CPP_CLASS_RE = re.compile(r'^(\s*)(?:class|struct)\s+(\w+)')
_CPP_FUNC_RE = re.compile(r'^(\s*)[\w\:]+\s+(\w+)\s*\([^)]*\)\s*(?:const\s*)?\{')
_CPP_CONTROL_KEYWORDS = frozenset(('if', 'while', 'for', 'switch', 'catch'))

_MEL_PROC_RE = re.compile(r'^(\s*)(?:global\s+)?proc\s+(?:[\w\[\]]+\s+)?(\w+)\s*\(')
_HTML_TAG_ID_RE = re.compile(r'^\s*<([a-zA-Z0-9\-]+)(?:[^>]*)id=["\']([^"\']+)["\']')
_CSS_RULE_RE = re.compile(r'^\s*([\.#a-zA-Z0-9\-_:,\s]+)\s*\{')
_MD_HEADING_RE = re.compile(r'^(#{1,6})\s+(.*)')
_YAML_KEY_RE = re.compile(r'^(\s*)([a-zA-Z0-9_\-]+)\s*:')
_USD_DECL_RE = re.compile(r'^(\s*)(def|class|over)\s+([^{]+)')
_JSON_KEY_RE = re.compile(r'^(\s*)"([^"\\]*(?:\\.[^"\\]*)*)"\s*:')
_XML_TAG_RE = re.compile(r'^(\s*)<([a-zA-Z0-9_\-\.:]+)')
_INI_SECTION_RE = re.compile(r'^(\s*)\[([^\]]+)\]')
_INI_KEY_RE = re.compile(r'^(\s*)([^=;#\[\]]+?)\s*=')


class OutlineParser:
    @staticmethod
    def parse(code, ext='.py', tree=None):
        if ext == '.py':
            try:
                if tree is None:
                    tree = ast.parse(code)
                symbols = OutlineParser._parse_ast(tree)
                return symbols or OutlineParser._parse_regex(code, ext)
            except Exception:
                return OutlineParser._parse_regex(code, ext)
        return OutlineParser._parse_regex(code, ext)

    @staticmethod
    def _parse_ast(tree):
        def _process_body(body_nodes, parent_type=None):
            node_symbols = []
            for node in body_nodes:
                if isinstance(node, ast.ClassDef):
                    class_item = {
                        'name': f'class {node.name}',
                        'raw_name': node.name,
                        'line': node.lineno,
                        'indent': getattr(node, 'col_offset', 0) // 4,
                        'type': 'class',
                        'children': _process_body(node.body, parent_type='class'),
                    }
                    node_symbols.append(class_item)

                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    prefix = 'async def' if isinstance(node, ast.AsyncFunctionDef) else 'def'
                    sym_type = 'method' if parent_type == 'class' else 'function'
                    func_item = {
                        'name': f'{prefix} {node.name}()',
                        'raw_name': node.name,
                        'line': node.lineno,
                        'indent': getattr(node, 'col_offset', 0) // 4,
                        'type': sym_type,
                        'children': _process_body(node.body, parent_type=sym_type),
                    }
                    node_symbols.append(func_item)

                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        var_name = OutlineParser._get_target_name(target)
                        if var_name:
                            is_const = var_name.isupper() and len(var_name) > 1
                            sym_type = 'constant' if is_const else 'variable'
                            node_symbols.append({
                                'name': f'{var_name} =',
                                'raw_name': var_name,
                                'line': node.lineno,
                                'indent': getattr(node, 'col_offset', 0) // 4,
                                'type': sym_type,
                                'children': [],
                            })

                elif isinstance(node, ast.AnnAssign):
                    var_name = OutlineParser._get_target_name(node.target)
                    if var_name:
                        is_const = var_name.isupper() and len(var_name) > 1
                        sym_type = 'constant' if is_const else 'variable'
                        node_symbols.append({
                            'name': f'{var_name} :',
                            'raw_name': var_name,
                            'line': node.lineno,
                            'indent': getattr(node, 'col_offset', 0) // 4,
                            'type': sym_type,
                            'children': [],
                        })

            return node_symbols

        symbols = _process_body(tree.body, parent_type=None)
        symbols.sort(key=lambda x: x['line'])
        return symbols

    @staticmethod
    def _get_target_name(target):
        if isinstance(target, ast.Name):
            name = target.id
            if (
                name.startswith('__')
                and name.endswith('__')
                and name not in ('__all__', '__version__', '__author__')
            ):
                return None
            return name
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id in ('self', 'cls')
        ):
            return f'{target.value.id}.{target.attr}'
        return None

    @staticmethod
    def flatten_symbols(symbols):
        """
        Recursively flattens a tree of symbols into a list sorted by line number.
        """
        flat = []
        for sym in symbols:
            sym_copy = dict(sym)
            children = sym_copy.pop('children', [])
            flat.append(sym_copy)
            if children:
                flat.extend(OutlineParser.flatten_symbols(children))
        return flat

    @staticmethod
    def build_tree_from_indent(flat_symbols):
        """
        Converts a list of flat symbols with 'indent' attributes into a nested tree structure.
        """
        if not flat_symbols:
            return []

        root_symbols = []
        stack = []  # tuple of (indent_level, symbol_dict)

        for sym in flat_symbols:
            sym_item = dict(sym)
            sym_item['children'] = []
            indent = sym_item.get('indent', 0)

            while stack and stack[-1][0] >= indent:
                stack.pop()

            if stack:
                stack[-1][1]['children'].append(sym_item)
            else:
                root_symbols.append(sym_item)

            stack.append((indent, sym_item))

        return root_symbols

    @staticmethod
    def _parse_regex(code, ext):
        symbols = []
        lines = code.split('\n')
        for i, line in enumerate(lines):
            line_num = i + 1

            if ext == '.py':
                class_match = _PY_CLASS_RE.match(line)
                if class_match:
                    indent = len(class_match.group(1)) // 4
                    name = class_match.group(2)
                    symbols.append({'name': f'class {name}', 'raw_name': name, 'line': line_num, 'indent': indent, 'type': 'class'})
                    continue
                def_match = _PY_DEF_RE.match(line)
                if def_match:
                    indent = len(def_match.group(1)) // 4
                    name = def_match.group(2)
                    sym_type = 'method' if indent > 0 else 'function'
                    symbols.append({'name': f'def {name}()', 'raw_name': name, 'line': line_num, 'indent': indent, 'type': sym_type})
                    continue
                var_match = _PY_CONST_RE.match(line)
                if var_match:
                    name = var_match.group(1)
                    symbols.append({'name': f'{name} =', 'raw_name': name, 'line': line_num, 'indent': 0, 'type': 'constant'})
                    continue

            elif ext in ('.js', '.jsx', '.ts', '.tsx'):
                class_match = _JS_CLASS_RE.search(line)
                if class_match:
                    symbols.append({'name': f'class {class_match.group(2)}', 'raw_name': class_match.group(2), 'line': line_num, 'indent': len(class_match.group(1)) // 4, 'type': 'class'})
                    continue
                func_match = _JS_FUNC_RE.search(line)
                if func_match:
                    symbols.append({'name': f'function {func_match.group(2)}()', 'raw_name': func_match.group(2), 'line': line_num, 'indent': len(func_match.group(1)) // 4, 'type': 'function'})
                    continue
                arrow_match = _JS_ARROW_RE.search(line)
                if arrow_match:
                    symbols.append({'name': f'{arrow_match.group(2)}()', 'raw_name': arrow_match.group(2), 'line': line_num, 'indent': len(arrow_match.group(1)) // 4, 'type': 'function'})
                    continue

            elif ext in ('.cpp', '.c', '.h', '.hpp', '.vex'):
                class_match = _CPP_CLASS_RE.search(line)
                if class_match:
                    kind = 'class' if 'class' in line else 'struct'
                    symbols.append({'name': f'{kind} {class_match.group(2)}', 'raw_name': class_match.group(2), 'line': line_num, 'indent': len(class_match.group(1)) // 4, 'type': 'class'})
                    continue
                func_match = _CPP_FUNC_RE.search(line)
                if func_match:
                    name = func_match.group(2)
                    if name not in _CPP_CONTROL_KEYWORDS:
                        symbols.append({'name': f'{name}()', 'raw_name': name, 'line': line_num, 'indent': len(func_match.group(1)) // 4, 'type': 'function'})
                    continue

            elif ext == '.mel':
                proc_match = _MEL_PROC_RE.search(line)
                if proc_match:
                    symbols.append({'name': f'proc {proc_match.group(2)}()', 'raw_name': proc_match.group(2), 'line': line_num, 'indent': len(proc_match.group(1)) // 4, 'type': 'function'})
                    continue

            elif ext in ('.html', '.htm'):
                tag_match = _HTML_TAG_ID_RE.search(line)
                if tag_match:
                    symbols.append({'name': f'<{tag_match.group(1)}> #{tag_match.group(2)}', 'raw_name': tag_match.group(2), 'line': line_num, 'indent': 0, 'type': 'class'})
                    continue

            elif ext in ('.css', '.scss', '.less'):
                rule_match = _CSS_RULE_RE.search(line)
                if rule_match:
                    name = rule_match.group(1).strip()
                    symbols.append({'name': name, 'raw_name': name, 'line': line_num, 'indent': 0, 'type': 'function'})
                    continue

            elif ext in ('.md', '.markdown'):
                md_match = _MD_HEADING_RE.search(line)
                if md_match:
                    level = len(md_match.group(1)) - 1
                    name = md_match.group(2).strip()
                    symbols.append({'name': name, 'raw_name': name, 'line': line_num, 'indent': level, 'type': 'class'})
                    continue

            elif ext in ('.yaml', '.yml'):
                yaml_match = _YAML_KEY_RE.match(line)
                if yaml_match:
                    indent = len(yaml_match.group(1)) // 2
                    name = yaml_match.group(2)
                    symbols.append({'name': name, 'raw_name': name, 'line': line_num, 'indent': indent, 'type': 'yaml'})
                    continue

            elif ext in ('.usd', '.usda'):
                usd_match = _USD_DECL_RE.match(line)
                if usd_match:
                    indent = len(usd_match.group(1)) // 4
                    kw = usd_match.group(2)
                    decl = usd_match.group(3).strip()
                    symbols.append({'name': f'{kw} {decl}', 'raw_name': decl, 'line': line_num, 'indent': indent, 'type': 'usd'})
                    continue

            elif ext == '.json':
                json_match = _JSON_KEY_RE.match(line)
                if json_match:
                    indent = len(json_match.group(1)) // 2
                    name = json_match.group(2)
                    symbols.append({'name': name, 'raw_name': name, 'line': line_num, 'indent': indent, 'type': 'json'})
                    continue

            elif ext == '.xml':
                tag_match = _XML_TAG_RE.match(line)
                if tag_match:
                    indent = len(tag_match.group(1)) // 4
                    raw = tag_match.group(2)
                    symbols.append({'name': f'<{raw}>', 'raw_name': raw, 'line': line_num, 'indent': indent, 'type': 'xml'})
                    continue

            elif ext == '.ini':
                section_match = _INI_SECTION_RE.match(line)
                if section_match:
                    indent = len(section_match.group(1)) // 4
                    raw = section_match.group(2)
                    symbols.append({'name': f'[{raw}]', 'raw_name': raw, 'line': line_num, 'indent': indent, 'type': 'ini_section'})
                    continue
                key_match = _INI_KEY_RE.match(line)
                if key_match:
                    indent = (len(key_match.group(1)) // 4) + 1
                    name = key_match.group(2).strip()
                    symbols.append({'name': name, 'raw_name': name, 'line': line_num, 'indent': indent, 'type': 'ini_key'})
                    continue

        return OutlineParser.build_tree_from_indent(symbols)
