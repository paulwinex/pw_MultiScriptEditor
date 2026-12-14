import builtins
import keyword


_DEFINITION_KEYWORDS = ('class', 'def', 'lambda')
_PYTHON_KEYWORDS = sorted(
    kw for kw in keyword.kwlist if kw not in _DEFINITION_KEYWORDS
)
_PYTHON_BUILTINS = sorted(
    name
    for name in dir(builtins)
    if not name.startswith('_') and name[0].islower()
)

syntax = {
    'extension': ['py', 'pyw', 'pyx'],
    'comment': ['#'],
    'string': ['"', "'"],
    'operators': [
        '=',
        '!=', '<', '>',
        '+', r'\-', '*', '/', '%',
        '^', '|', '&',
    ],
    'keywords': _PYTHON_KEYWORDS,
    'definition': list(_DEFINITION_KEYWORDS),
    'boolean': ['True', 'False'],
    'extras': _PYTHON_BUILTINS,
    'braces': [r'\{', r'\}', r'\(', r'\)', r'\[', r'\]'],
}
