import ast
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.outline_parser import OutlineParser


class OutlineParserTests(unittest.TestCase):
    def test_definitions_inside_guards_with_fresh_and_reused_ast(self):
        cases = (
            ('if True:\n    def main():\n        pass\n', 'main', 2),
            ('try:\n    class Widget:\n        pass\nexcept ImportError:\n    pass\n', 'Widget', 2),
        )
        for code, name, line in cases:
            for tree in (None, ast.parse(code)):
                with self.subTest(name=name, reused_ast=tree is not None):
                    symbols = OutlineParser.flatten_symbols(
                        OutlineParser.parse(code, '.py', tree=tree))
                    self.assertEqual([symbol['raw_name'] for symbol in symbols], [name])
                    self.assertEqual(symbols[0]['line'], line)


if __name__ == '__main__':
    unittest.main()
