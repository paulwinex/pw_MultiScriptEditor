import os
import re
import sys
import unittest
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtGui import QTextDocument  # noqa: E402
from multi_script_editor.widgets.pythonSyntax import design  # noqa: E402
from multi_script_editor.widgets.pythonSyntax.extraSyntaxes import (  # noqa: E402
    BaseHighlighterClass,
    UsdHighlighterClass,
)
from multi_script_editor.widgets.pythonSyntax.syntaxHighLighter import (  # noqa: E402
    PythonHighlighterClass,
)


class CountingPythonHighlighter(PythonHighlighterClass):
    def __init__(self, document, colors):
        self.format_calls = []
        super(CountingPythonHighlighter, self).__init__(document, colors)

    def setFormat(self, start, count, text_format):
        self.format_calls.append((start, count, text_format))
        super(CountingPythonHighlighter, self).setFormat(
            start,
            count,
            text_format,
        )


class CountingBaseHighlighter(BaseHighlighterClass):
    def __init__(self, document, colors):
        self.format_calls = []
        super(CountingBaseHighlighter, self).__init__(document, colors)

    def setFormat(self, start, count, text_format):
        self.format_calls.append((start, count, text_format))
        super(CountingBaseHighlighter, self).setFormat(
            start,
            count,
            text_format,
        )


class PythonHighlighterTests(unittest.TestCase):
    def test_multiline_state_is_shared_by_python_and_usd_highlighters(self):
        colors = dict(design.getColors())

        for highlighter_class in (PythonHighlighterClass, UsdHighlighterClass):
            with self.subTest(highlighter=highlighter_class.__name__):
                document = QTextDocument('"""first\nsecond"""')
                highlighter = highlighter_class(document, colors)

                highlighter.rehighlight()

                self.assertEqual(document.firstBlock().userState(), 2)
                self.assertEqual(document.lastBlock().userState(), 0)

    def test_whitespace_format_is_applied_once_per_run(self):
        text = "def value():\n    return 'a b' # note"
        colors = dict(design.getColors())
        colors["whitespace"] = (1, 2, 3)
        document = QTextDocument(text)
        highlighter = CountingPythonHighlighter(document, colors)
        highlighter.format_calls = []

        highlighter.rehighlight()

        whitespace_color = highlighter.whitespace_format.foreground().color()
        whitespace_calls = [
            call
            for call in highlighter.format_calls
            if call[2].foreground().color() == whitespace_color
        ]
        expected_chars = sum(
            char.isspace() and char not in "\r\n"
            for char in text
        )
        formatted_chars = sum(count for _start, count, _fmt in whitespace_calls)
        self.assertEqual(formatted_chars, expected_chars)
        self.assertLess(len(whitespace_calls), expected_chars)

    def test_python3_keywords_and_fstrings_are_highlighted(self):
        text = "async def run():\n    return f'val={True}'"
        colors = dict(design.getColors())
        colors["keywords"] = (11, 22, 33)
        colors["string"] = (44, 55, 66)
        document = QTextDocument(text)
        highlighter = CountingPythonHighlighter(document, colors)
        highlighter.format_calls = []

        highlighter.rehighlight()

        keyword_color = highlighter._group_formats["keyword"].foreground().color().name()
        string_color = highlighter._group_formats["string"].foreground().color().name()
        applied = {
            (start, count, fmt.foreground().color().name())
            for start, count, fmt in highlighter.format_calls
        }
        # 'async' at line 1 col 0..5
        self.assertIn((0, 5, keyword_color), applied)
        # f'val={True}' at line 2 col 11..24 (length 13)
        self.assertIn((11, 13, string_color), applied)

    def test_extra_highlighter_skips_invalid_capture_group_once(self):
        colors = dict(design.getColors())
        document = QTextDocument("valid invalid invalid")
        highlighter = CountingBaseHighlighter(document, colors)
        valid_format = highlighter.getStyle((10, 20, 30))
        invalid_format = highlighter.getStyle((40, 50, 60))
        highlighter.rules = [
            (re.compile(r"(valid)"), 1, valid_format),
            (re.compile(r"invalid"), 1, invalid_format),
        ]
        highlighter.format_calls = []

        highlighter.rehighlight()

        valid_color = valid_format.foreground().color()
        invalid_color = invalid_format.foreground().color()
        applied_colors = [
            text_format.foreground().color()
            for _start, _count, text_format in highlighter.format_calls
        ]
        self.assertIn(valid_color, applied_colors)
        self.assertNotIn(invalid_color, applied_colors)


if __name__ == "__main__":
    unittest.main()
