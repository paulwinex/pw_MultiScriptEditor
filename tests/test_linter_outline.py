import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.linter_provider import LinterProvider  # noqa: E402
from multi_script_editor.core.outline_parser import OutlineParser  # noqa: E402
from multi_script_editor.presenters.main_presenter import MainPresenter  # noqa: E402


class ViewStub:
    def __init__(self):
        self.outline_updates = []

    def set_outline_symbols(self, symbols, ext):
        self.outline_updates.append((symbols, ext))


class LinterOutlineTests(unittest.TestCase):
    def test_linter_preserves_compile_semantic_errors(self):
        provider = LinterProvider()

        errors = provider.check_syntax("return 1")

        self.assertEqual(errors, {1: "'return' outside function"})
        self.assertIsNone(provider.syntax_tree_for("return 1"))

    def test_presenter_reuses_linter_tree_for_same_code(self):
        code = "def alpha():\n    return 1"
        provider = LinterProvider()
        self.assertEqual(provider.check_syntax(code), {})
        presenter = MainPresenter.__new__(MainPresenter)
        presenter.linter_provider = provider
        presenter.view = ViewStub()

        with patch(
            "multi_script_editor.core.outline_parser.ast.parse",
            side_effect=AssertionError("outline should reuse the lint AST"),
        ):
            presenter.handle_update_outline(code, ".py")

        symbols, ext = presenter.view.outline_updates[0]
        self.assertEqual(ext, ".py")
        self.assertEqual(symbols[0]["raw_name"], "alpha")

    def test_outline_parses_again_when_code_changed(self):
        provider = LinterProvider()
        provider.check_syntax("def alpha():\n    pass")
        changed_code = "def beta():\n    pass"

        tree = provider.syntax_tree_for(changed_code)
        symbols = OutlineParser.parse(changed_code, ".py", tree=tree)

        self.assertIsNone(tree)
        self.assertEqual(symbols[0]["raw_name"], "beta")

    def test_outline_lists_self_and_cls_attribute_assignments(self):
        code = "\n".join([
            "class Editor:",
            "    def __init__(self):",
            "        self._exec_manager = None",
            "        other.value = None",
            "    @classmethod",
            "    def build(cls):",
            "        cls.registry = {}",
        ])

        symbols = OutlineParser.parse(code, ".py")
        flat_symbols = OutlineParser.flatten_symbols(symbols)
        variable_symbols = [
            sym for sym in flat_symbols if sym.get("type") == "variable"
        ]

        self.assertEqual(
            [sym["name"] for sym in variable_symbols],
            ["self._exec_manager =", "cls.registry ="],
        )
        self.assertEqual(
            [sym["raw_name"] for sym in variable_symbols],
            ["self._exec_manager", "cls.registry"],
        )

    def test_presenter_allows_python_completion_extensions(self):
        for extension in ('.pyw', '.pyx'):
            with self.subTest(extension=extension):
                presenter = MainPresenter.__new__(MainPresenter)
                presenter.autocomplete_provider = Mock()
                presenter.autocomplete_provider.get_completions.return_value = [
                    extension,
                ]
                presenter.view = SimpleNamespace(
                    tab=SimpleNamespace(
                        currentIndex=Mock(return_value=0),
                        widget=Mock(
                            return_value=SimpleNamespace(
                                file_path='module' + extension,
                            ),
                        ),
                    ),
                    preferSingleQuotes_act=SimpleNamespace(
                        isChecked=Mock(return_value=False),
                    ),
                )

                result = presenter.request_autocomplete(
                    text='alpha',
                    line=1,
                    column=5,
                    namespace=None,
                    fuzzy=True,
                    context=None,
                )

                self.assertEqual(result, [extension])
                presenter.autocomplete_provider.get_completions.assert_called_once()


if __name__ == "__main__":
    unittest.main()
