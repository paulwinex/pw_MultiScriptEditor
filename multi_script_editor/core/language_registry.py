from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    dialog_group: str
    extensions: tuple
    highlighter_name: str
    comment_prefix: str = '#'
    comment_suffix: str = ''
    explorer_color: str = '#98c379'
    executable: bool = False
    executable_contexts: tuple = ()
    python_completion: bool = False


LANGUAGE_SPECS = (
    LanguageSpec(
        name='Bash',
        dialog_group='Bash',
        extensions=('.sh',),
        highlighter_name='BashHighlighterClass',
        comment_prefix='#',
        explorer_color='#98c379',
    ),
    LanguageSpec(
        name='Batch',
        dialog_group='Batch',
        extensions=('.bat', '.cmd'),
        highlighter_name='BatchHighlighterClass',
        comment_prefix='REM ',
        explorer_color='#98c379',
    ),
    LanguageSpec(
        name='PowerShell',
        dialog_group='PowerShell',
        extensions=('.ps1',),
        highlighter_name='BashHighlighterClass',
        comment_prefix='#',
        explorer_color='#98c379',
    ),
    LanguageSpec(
        name='CSS',
        dialog_group='CSS',
        extensions=('.css',),
        highlighter_name='CssHighlighterClass',
        comment_prefix='/*',
        comment_suffix='*/',
        explorer_color='#56b6c2',
    ),
    LanguageSpec(
        name='CSV',
        dialog_group='CSV',
        extensions=('.csv',),
        highlighter_name='TextHighlighterClass',
        comment_prefix='#',
        explorer_color='#d19a66',
    ),
    LanguageSpec(
        name='HTML',
        dialog_group='HTML',
        extensions=('.html', '.htm'),
        highlighter_name='HtmlHighlighterClass',
        comment_prefix='<!--',
        comment_suffix='-->',
        explorer_color='#e06c75',
    ),
    LanguageSpec(
        name='INI',
        dialog_group='INI',
        extensions=('.ini',),
        highlighter_name='IniHighlighterClass',
        comment_prefix=';',
        explorer_color='#d19a66',
    ),
    LanguageSpec(
        name='JavaScript',
        dialog_group='JavaScript',
        extensions=('.js',),
        highlighter_name='JavascriptHighlighterClass',
        comment_prefix='//',
        explorer_color='#e5c07b',
    ),
    LanguageSpec(
        name='JSON',
        dialog_group='JSON',
        extensions=('.json',),
        highlighter_name='JsonHighlighterClass',
        comment_prefix='//',
        explorer_color='#d19a66',
    ),
    LanguageSpec(
        name='Log',
        dialog_group='Log',
        extensions=('.log',),
        highlighter_name='LogHighlighterClass',
        comment_prefix='#',
        explorer_color='#abb2bf',
    ),
    LanguageSpec(
        name='Markdown',
        dialog_group='Markdown',
        extensions=('.md',),
        highlighter_name='MarkdownHighlighterClass',
        comment_prefix='<!--',
        comment_suffix='-->',
        explorer_color='#98c379',
    ),
    LanguageSpec(
        name='MEL',
        dialog_group='MEL',
        extensions=('.mel',),
        highlighter_name='MelHighlighterClass',
        comment_prefix='//',
        explorer_color='#56b6c2',
        executable=True,
        executable_contexts=('maya',),
    ),
    LanguageSpec(
        name='Python',
        dialog_group='Python',
        extensions=('.py', '.pyw', '.pyx'),
        highlighter_name='PythonHighlighterClass',
        comment_prefix='#',
        explorer_color='#61afef',
        executable=True,
        python_completion=True,
    ),
    LanguageSpec(
        name='reStructuredText',
        dialog_group='reStructuredText',
        extensions=('.rst',),
        highlighter_name='TextHighlighterClass',
        comment_prefix='.. ',
        explorer_color='#98c379',
    ),
    LanguageSpec(
        name='Plain Text',
        dialog_group='Text',
        extensions=('.txt',),
        highlighter_name='TextHighlighterClass',
        comment_prefix='#',
        explorer_color='#98c379',
    ),
    LanguageSpec(
        name='TOML',
        dialog_group='TOML',
        extensions=('.toml',),
        highlighter_name='IniHighlighterClass',
        comment_prefix='#',
        explorer_color='#d19a66',
    ),
    LanguageSpec(
        name='USD',
        dialog_group='USD',
        extensions=('.usd', '.usda'),
        highlighter_name='UsdHighlighterClass',
        comment_prefix='#',
        explorer_color='#e5c07b',
    ),
    LanguageSpec(
        name='XML',
        dialog_group='XML',
        extensions=('.xml',),
        highlighter_name='HtmlHighlighterClass',
        comment_prefix='<!--',
        comment_suffix='-->',
        explorer_color='#d19a66',
    ),
    LanguageSpec(
        name='YAML',
        dialog_group='YAML',
        extensions=('.yaml', '.yml'),
        highlighter_name='YamlHighlighterClass',
        comment_prefix='#',
        explorer_color='#d19a66',
    ),
)

LANGUAGE_BY_EXTENSION = {
    ext: spec
    for spec in LANGUAGE_SPECS
    for ext in spec.extensions
}

SUPPORTED_FILE_TYPES = {
    spec.dialog_group: list(spec.extensions)
    for spec in LANGUAGE_SPECS
}

SUPPORTED_EXTENSIONS = set(LANGUAGE_BY_EXTENSION.keys())

FILE_TYPE_COLORS = {
    ext: spec.explorer_color
    for ext, spec in LANGUAGE_BY_EXTENSION.items()
}

PYTHON_COMPLETION_EXTENSIONS = frozenset(
    ext
    for ext, spec in LANGUAGE_BY_EXTENSION.items()
    if spec.python_completion
)

COMPLETION_EXTENSIONS = PYTHON_COMPLETION_EXTENSIONS | frozenset(('.mel',))

LANGUAGE_NAME_BY_EXTENSION = {
    ext: ('Shell' if spec.name == 'Bash' else spec.name)
    for ext, spec in LANGUAGE_BY_EXTENSION.items()
}


def get_language_spec(extension):
    if not extension:
        return None
    ext = extension.lower()
    if not ext.startswith('.'):
        ext = '.' + ext
    return LANGUAGE_BY_EXTENSION.get(ext)


def is_extension_executable(extension, context=None):
    if not extension:
        return True
    spec = get_language_spec(extension)
    if not spec or not spec.executable:
        return False
    if spec.executable_contexts:
        return context in spec.executable_contexts
    return True


def build_file_dialog_filter():
    all_ext_str = ' '.join(f'*{ext}' for ext in sorted(SUPPORTED_EXTENSIONS))
    category_filters = [f'All Supported Files ({all_ext_str})']
    for cat_name in sorted(SUPPORTED_FILE_TYPES.keys()):
        exts_str = ' '.join(f'*{ext}' for ext in sorted(SUPPORTED_FILE_TYPES[cat_name]))
        category_filters.append(f'{cat_name} Files ({exts_str})')
    category_filters.append('All Files (*.*)')
    return ';;'.join(category_filters)
