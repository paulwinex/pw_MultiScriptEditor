import re

from multi_script_editor.vendor.Qt.QtGui import QBrush, QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from multi_script_editor.widgets.pythonSyntax import design
from multi_script_editor.widgets.pythonSyntax.highlighter_utils import apply_multiline_highlighting


_WHITESPACE_RE = re.compile(r"\s+")
_TRI_DOUBLE_RE = re.compile('"""')


def _compile_pattern_specs(specs, flags=0):
    return tuple(
        (re.compile(pattern, flags), group_index, color_key, fallback, bold)
        for pattern, group_index, color_key, fallback, bold in specs
    )


class BaseHighlighterClass(QSyntaxHighlighter):
    _COMPILED_RULE_SPECS = ()

    def __init__(self, document, colors=None):
        if colors:
            self.colors = colors
        else:
            self.colors = design.getColors(owner=document.parent())

        self.default_format = self.getStyle(self.colors.get('default', (200, 200, 200)))
        self.whitespace_format = self.getStyle(self.colors.get('whitespace', (100, 100, 100)))
        self.whitespace_regex = _WHITESPACE_RE

        self.rules = [
            (
                compiled_re,
                group_index,
                self.getStyle(self.colors.get(color_key, fallback), bold),
            )
            for compiled_re, group_index, color_key, fallback, bold in self._COMPILED_RULE_SPECS
        ]
        self._init_extra_state()
        QSyntaxHighlighter.__init__(self, document)

    def _init_extra_state(self):
        pass

    def getStyle(self, color, bold=False):
        brush = QBrush(QColor(*color))
        f = QTextCharFormat()
        if bold:
            f.setFontWeight(QFont.Bold)
        f.setForeground(brush)
        return f

    def highlightBlock(self, text):
        self.setFormat(0, len(text), self.default_format)

        if hasattr(self, 'whitespace_regex'):
            for match in self.whitespace_regex.finditer(text):
                start, end = match.span()
                self.setFormat(start, end - start, self.whitespace_format)

        for expression, nth, text_format in self.rules:
            if not 0 <= nth <= expression.groups:
                continue
            for match in expression.finditer(text):
                index = match.start(nth)
                length = match.end(nth) - index
                if length > 0:
                    self.setFormat(index, length, text_format)

        self.applyExtraHighlighting(text)

    def applyExtraHighlighting(self, text):
        pass


class JavascriptHighlighterClass(BaseHighlighterClass):
    _JS_KEYWORDS = (
        'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger',
        'default', 'delete', 'do', 'else', 'export', 'extends', 'finally',
        'for', 'function', 'if', 'import', 'in', 'instanceof', 'new', 'return',
        'super', 'switch', 'this', 'throw', 'try', 'typeof', 'var', 'void',
        'while', 'with', 'yield', 'let', 'static', 'enum', 'await', 'async',
    )
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'\b(' + '|'.join(_JS_KEYWORDS) + r')\b', 0, 'keywords', (255, 128, 0), True),
        (r'\b(true|false|null|undefined)\b', 0, 'extra', (0, 128, 255), False),
        (r'\b[A-Za-z0-9_]+(?=\()', 0, 'methods', (0, 255, 0), False),
        (r'\b[\d.]+\b', 0, 'digits', (255, 255, 0), False),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'`.*?`', 0, 'string', (128, 255, 128), False),
        (r'//.*', 0, 'comment', (128, 128, 128), False),
    ))


class HtmlHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'<[/]?[A-Za-z0-9_]+', 0, 'keywords', (255, 128, 0), True),
        (r'[/]?>', 0, 'keywords', (255, 128, 0), True),
        (r'\b[A-Za-z0-9_\-]+(?=\=)', 0, 'methods', (0, 255, 0), False),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'<!--.*?-->', 0, 'comment', (128, 128, 128), False),
    ))


class YamlHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'^\s*([\w\-]+\s*:)', 1, 'keywords', (255, 128, 0), True),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'\b(true|false|null)\b', 0, 'extra', (0, 128, 255), False),
        (r'\b[\d.]+\b', 0, 'digits', (255, 255, 0), False),
        (r'#.*', 0, 'comment', (128, 128, 128), False),
    ))


class UsdHighlighterClass(BaseHighlighterClass):
    _USD_KEYWORDS = (
        'def', 'class', 'over', 'rel', 'custom', 'uniform', 'variantSet', 'asset',
        'token', 'int', 'float', 'double', 'string', 'bool', 'matrix4d', 'double3',
        'float3', 'color3f', 'quatf', 'timecode', 'dictionary', 'references',
        'payload', 'inherits', 'specializes', 'subLayers', 'upAxis', 'metersPerUnit',
        'defaultPrim', 'doc', 'config',
    )
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'\b(' + '|'.join(_USD_KEYWORDS) + r')\b', 0, 'keywords', (255, 128, 0), True),
        (r'\b(?:def|class|over)\s+([A-Za-z0-9_]+)', 1, 'methods', (0, 255, 0), False),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'\b[-+]?[\d.]+\b', 0, 'digits', (255, 255, 0), False),
        (r'#.*', 0, 'comment', (128, 128, 128), False),
    ))

    def _init_extra_state(self):
        self.tri_double = (
            _TRI_DOUBLE_RE,
            2,
            self.getStyle(self.colors.get('string', (128, 255, 128))),
        )

    def highlightBlock(self, text):
        super().highlightBlock(text)

        self.setCurrentBlockState(0)
        if self.previousBlockState() == 2 or '"""' in text:
            apply_multiline_highlighting(
                self,
                text,
                *self.tri_double,
            )
            if hasattr(self, 'whitespace_regex'):
                for match in self.whitespace_regex.finditer(text):
                    start, end = match.span()
                    self.setFormat(start, end - start, self.whitespace_format)


class MarkdownHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'^#{1,6}\s.*', 0, 'keywords', (255, 128, 0), True),
        (r'(\*\*|__).*?\1', 0, 'methods', (0, 255, 0), True),
        (r'(\*|_).*?\1', 0, 'extra', (0, 128, 255), False),
        (r'\[.*?\]\(.*?\)', 0, 'string', (128, 255, 128), False),
        (r'`.*?`', 0, 'digits', (255, 255, 0), False),
        (r'^>.*', 0, 'comment', (128, 128, 128), False),
    ))


class CssHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'^\s*([^\{]+?)(?=\{)', 1, 'keywords', (255, 128, 0), True),
        (r'\b[a-zA-Z\-]+(?=\s*:)', 0, 'methods', (0, 255, 0), False),
        (r'\b[\d.]+(px|em|rem|%|vh|vw|s)?\b', 0, 'digits', (255, 255, 0), False),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'#[0-9a-fA-F]{3,6}\b', 0, 'extra', (0, 128, 255), False),
    ))


class TextHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = ()


class LogHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs(
        (
            (r'\b(ERROR|CRITICAL|FATAL|Exception|Failed)\b', 0, 'error', (255, 80, 80), True),
            (r'\b(WARNING|WARN)\b', 0, 'warning', (255, 165, 0), True),
            (r'\b(INFO|DEBUG|TRACE)\b', 0, 'info', (0, 200, 255), False),
            (r'\b\d{4}[-/]\d{2}[-/]\d{2}\b', 0, 'digits', (255, 255, 0), False),
            (r'\b\d{2}:\d{2}:\d{2}(?:[,.]\d{3})?\b', 0, 'digits', (255, 255, 0), False),
            (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
            (r'\b\d+\b', 0, 'digits', (255, 255, 0), False),
        ),
        flags=re.IGNORECASE,
    )


class JsonHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'"[^"\\]*(?:\\.[^"\\]*)*"', 0, 'string', (128, 255, 128), False),
        (r'("[^"\\]*(?:\\.[^"\\]*)*")\s*:', 1, 'keywords', (255, 128, 0), True),
        (r'\b(true|false|null)\b', 0, 'extra', (0, 128, 255), False),
        (r'\b-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?\b', 0, 'digits', (255, 255, 0), False),
        (r'//.*', 0, 'comment', (128, 128, 128), False),
    ))


class BatchHighlighterClass(BaseHighlighterClass):
    _BATCH_KEYWORDS = (
        'echo', 'set', 'if', 'else', 'for', 'in', 'do', 'goto', 'call', 'exit',
        'pause', 'shift', 'start', 'type', 'copy', 'del', 'ren', 'move', 'md',
        'cd', 'rd', 'rem',
    )
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'(?i)\b(' + '|'.join(_BATCH_KEYWORDS) + r')\b', 0, 'keywords', (255, 128, 0), True),
        (r'%.*?%|!.*?!', 0, 'extra', (0, 128, 255), False),
        (r'(?i)^\s*:[a-zA-Z0-9_]+', 0, 'methods', (0, 255, 0), False),
        (r'".*?"', 0, 'string', (128, 255, 128), False),
        (r'(?i)^\s*rem\s+.*|^\s*::.*', 0, 'comment', (128, 128, 128), False),
    ))


class BashHighlighterClass(BaseHighlighterClass):
    _BASH_KEYWORDS = (
        'if', 'then', 'else', 'elif', 'fi', 'for', 'while', 'in', 'do', 'done',
        'case', 'esac', 'function', 'return', 'exit', 'echo', 'export', 'set',
        'unset', 'source', 'alias', 'read', 'break', 'continue',
    )
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'\b(' + '|'.join(_BASH_KEYWORDS) + r')\b', 0, 'keywords', (255, 128, 0), True),
        (r'\$([a-zA-Z_][a-zA-Z0-9_]*|\{[^}]+\})', 0, 'extra', (0, 128, 255), False),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'\b[\d.]+\b', 0, 'digits', (255, 255, 0), False),
        (r'#.*', 0, 'comment', (128, 128, 128), False),
    ))


class IniHighlighterClass(BaseHighlighterClass):
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'^\s*\[[^\]]+\]', 0, 'keywords', (255, 128, 0), True),
        (r'^\s*([^=:]+?)(?=\s*[=:])', 1, 'methods', (0, 255, 0), False),
        (r'".*?"|\'.*?\'', 0, 'string', (128, 255, 128), False),
        (r'\b[\d.]+\b', 0, 'digits', (255, 255, 0), False),
        (r'[;#].*', 0, 'comment', (128, 128, 128), False),
    ))


class MelHighlighterClass(BaseHighlighterClass):
    _MEL_KEYWORDS = (
        'proc', 'global', 'source', 'eval', 'evalDeferred', 'catch', 'catchQuiet',
        'int', 'float', 'string', 'vector', 'matrix', 'if', 'else', 'for', 'while',
        'do', 'switch', 'case', 'default', 'break', 'continue', 'return', 'in',
        'true', 'false', 'on', 'off', 'yes', 'no',
    )
    _OUTPUT_OVERLAY_SPECS = _compile_pattern_specs((
        (r'^\s*([A-Za-z_]\w*)(?=(?:\s|;).*;\s*$)', 1, 'methods', (120, 190, 205), False),
        (r'\b(proc|global|source|evalDeferred|catchQuiet|vector|matrix|string)\b', 0, 'keywords', (65, 255, 130), True),
        (r'\$[A-Za-z_]\w*', 0, 'definition', (255, 160, 250), False),
        (r'(?<=\s)-[A-Za-z][A-Za-z0-9_]*\b', 0, 'extra', (110, 180, 230), False),
        (r'"[^"\\]*(?:\\.[^"\\]*)*"', 0, 'string', (245, 165, 18), False),
        (r'//[^\n]*', 0, 'comment', (110, 100, 100), False),
    ))
    _COMPILED_RULE_SPECS = _compile_pattern_specs((
        (r'^\s*([A-Za-z_]\w*)(?=(?:\s|;).*;\s*$)', 1, 'methods', (120, 190, 205), False),
        (r'\b(' + '|'.join(_MEL_KEYWORDS) + r')\b', 0, 'keywords', (65, 255, 130), True),
        (r'\$[A-Za-z_]\w*', 0, 'definition', (255, 160, 250), False),
        (r'(?<=\s)-[A-Za-z][A-Za-z0-9_]*\b', 0, 'extra', (110, 180, 230), False),
        (r'\b[-+]?\d+(?:\.\d+)?\b', 0, 'digits', (250, 255, 62), False),
        (r'"[^"\\]*(?:\\.[^"\\]*)*"', 0, 'string', (245, 165, 18), False),
        (r'//[^\n]*', 0, 'comment', (110, 100, 100), False),
    ))
