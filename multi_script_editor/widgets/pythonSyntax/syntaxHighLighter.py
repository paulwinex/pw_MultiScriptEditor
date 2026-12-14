import re

from multi_script_editor.vendor.Qt.QtGui import QBrush, QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from multi_script_editor.widgets.pythonSyntax import design, keywords
from multi_script_editor.widgets.pythonSyntax.highlighter_utils import apply_multiline_highlighting


_TRI_SINGLE_RE = re.compile("'''")
_TRI_DOUBLE_RE = re.compile('"""')
_WHITESPACE_RE = re.compile(r"\s+")


def _build_python_token_regex():
    kw_pat = '|'.join(re.escape(kw) for kw in keywords.syntax['keywords'])
    def_pat = '|'.join(re.escape(kw) for kw in keywords.syntax['definition'])
    extra_pat = '|'.join(re.escape(kw) for kw in keywords.syntax['extras'])
    return re.compile(
        r'(?P<comment>#[^\n]*)'
        r'|(?P<string>(?:[rRbBuUfF]{1,2})?(?:"[^"\\]*(?:\\.[^"\\]*)*"|\'[^\'\\]*(?:\\.[^\'\\]*)*\'))'
        r'|(?P<definition>\b(?:' + def_pat + r')\b)'
        r'|(?P<keyword>\b(?:' + kw_pat + r')\b)'
        r'|(?P<extra>(?<!\.)\b(?:' + extra_pat + r')\b)'
        r'|(?P<method>\b[A-Za-z_]\w*(?=\())'
        r'|(?P<digit>\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d[\d_]*)?)\b)'
        r'|(?P<brace>[\{\}\(\)\[\]])'
        r'|(?P<operator>[~!@$%^&*()\-+=])'
    )


_PYTHON_TOKEN_RE = _build_python_token_regex()


class PythonHighlighterClass(QSyntaxHighlighter):
    def __init__(self, document, colors=None):
        if colors:
            self.colors = colors
        else:
            self.colors = design.getColors()

        # Multi-line strings / docstrings
        docstring_format = self.getStyle(self.colors['docstring'])
        self.tri_single = (_TRI_SINGLE_RE, 1, docstring_format)
        self.tri_double = (_TRI_DOUBLE_RE, 2, docstring_format)

        # Cache formats used in highlightBlock
        self.default_format = self.getStyle(self.colors['default'])
        self.comment_format = self.getStyle(self.colors['comment'])
        self.whitespace_regex = _WHITESPACE_RE
        self.whitespace_format = self.getStyle(self.colors['whitespace'])

        self._group_formats = {
            'comment': self.comment_format,
            'string': self.getStyle(self.colors['string']),
            'definition': self.getStyle(self.colors['definition'], True),
            'keyword': self.getStyle(self.colors['keywords'], True),
            'extra': self.getStyle(self.colors['extra']),
            'method': self.getStyle(self.colors['methods'], False),
            'digit': self.getStyle(self.colors['digits']),
            'brace': self.getStyle(self.colors['brace']),
            'operator': self.getStyle(self.colors['operator']),
            'whitespace': self.whitespace_format,
        }

        QSyntaxHighlighter.__init__(self, document)

    def getStyle(self, color, bold=False):
        brush = QBrush(QColor(*color))
        f = QTextCharFormat()
        if bold:
            f.setFontWeight(QFont.Bold)
        f.setForeground(brush)
        return f

    def highlightBlock(self, text):
        """Apply syntax highlighting to the given block of text."""
        self.setFormat(0, len(text), self.default_format)

        group_formats = self._group_formats
        for match in _PYTHON_TOKEN_RE.finditer(text):
            start, end = match.span()
            if end > start:
                self.setFormat(start, end - start, group_formats[match.lastgroup])

        self.setCurrentBlockState(0)

        prev_state = self.previousBlockState()
        has_tri_single = "'''" in text
        has_tri_double = '"""' in text
        touched_multiline = False

        if prev_state == 1 or has_tri_single:
            in_multiline = apply_multiline_highlighting(
                self,
                text,
                *self.tri_single,
            )
            touched_multiline = True
        else:
            in_multiline = False

        if not in_multiline and (prev_state == 2 or has_tri_double):
            apply_multiline_highlighting(
                self,
                text,
                *self.tri_double,
            )
            touched_multiline = True

        # Apply whitespace formatting once per contiguous run (including inside strings/comments/docstrings)
        if ' ' in text or '\t' in text or touched_multiline:
            for match in self.whitespace_regex.finditer(text):
                start, end = match.span()
                self.setFormat(start, end - start, self.whitespace_format)
