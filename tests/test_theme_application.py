import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_PREFERRED_BINDING", "PySide6")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QFont  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QApplication  # noqa: E402
from multi_script_editor.widgets.pythonSyntax import design  # noqa: E402


class CountingFontSettings(dict):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.copy_calls = 0

    def copy(self):
        self.copy_calls += 1
        return dict(self)


class ThemeApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_theme_resolves_font_and_rebuilds_breadcrumbs_once(self):
        font_settings = CountingFontSettings(
            family="Courier New",
            pointSize=11,
        )
        editors = []
        containers = []
        for _index in range(2):
            editor = SimpleNamespace(
                applyHightLighter=Mock(),
                completer=SimpleNamespace(
                    setStyleSheet=Mock(),
                    hideMe=Mock(),
                ),
                setStyleSheet=Mock(),
                autocomplete_timer=SimpleNamespace(stop=Mock()),
            )
            container = SimpleNamespace(
                edit=editor,
                breadcrumbs=SimpleNamespace(apply_theme=Mock()),
            )
            editors.append(editor)
            containers.append(container)

        tab = SimpleNamespace(
            count=Mock(return_value=len(containers)),
            widget=Mock(side_effect=lambda index: containers[index]),
            apply_tab_style=Mock(),
            set_start_font=Mock(),
        )
        window = SimpleNamespace(
            ensurePolished=Mock(),
            _temporary_zoom_delta=0,
            _current_settings={"font": font_settings},
            menubar=SimpleNamespace(
                setStyleSheet=Mock(),
                setFont=Mock(),
                font=Mock(return_value=QFont('Courier New', 11)),
            ),
            output_navigation=SimpleNamespace(
                setStyleSheet=Mock(), setFont=Mock(), findChildren=Mock(return_value=[]),
                selector=SimpleNamespace(view=Mock(return_value=SimpleNamespace(setFont=Mock())))),
            findChildren=Mock(return_value=[]),
            out=SimpleNamespace(
                applyHightLighter=Mock(),
                setStyleSheet=Mock(),
                set_start_font=Mock(),
                sync_navigation_font=Mock(),
            ),
            outline_panel=SimpleNamespace(setStyleSheet=Mock()),
            theme_menu=SimpleNamespace(actions=Mock(return_value=[])),
            tab=tab,
            set_font_act=SimpleNamespace(
                setEnabled=Mock(),
                setText=Mock(),
            ),
            outline_widget=SimpleNamespace(apply_theme=Mock()),
            save_settings_requested=SimpleNamespace(emit=Mock()),
            statusBar=Mock(return_value=None),
            setWindowStyle=Mock(),
        )

        colors = {
            "window": (30, 30, 30),
            "tab_selected_text": (220, 220, 220),
        }
        with (
            patch.object(design, "editorStyle", side_effect=AssertionError("colors must be reused")),
            patch.object(design, "getColors", return_value=colors) as get_colors,
            patch.object(design, "applyColorToMainStyle", return_value="editor-qss") as apply_style,
            patch.object(design, "predefinedThemes", {"Test Theme"}),
        ):
            scriptEditorClass.applyTheme(window, "Test Theme")

        self.assertEqual(font_settings.copy_calls, 1)
        get_colors.assert_called_once_with("Test Theme", owner=window)
        apply_style.assert_called_once_with(colors)
        window.output_navigation.setStyleSheet.assert_called_once_with('editor-qss')
        window.out.sync_navigation_font.assert_called_once_with()
        window.setWindowStyle.assert_called_once_with(colors)
        window.outline_widget.apply_theme.assert_called_once_with(
            colors,
            window.current_outline_font,
        )
        for editor, container in zip(editors, containers):
            editor.applyHightLighter.assert_called_once_with(
                "Test Theme",
                colors=colors,
                style="editor-qss",
            )
            editor.completer.setStyleSheet.assert_not_called()
            editor.setStyleSheet.assert_not_called()
            container.breadcrumbs.apply_theme.assert_called_once_with(
                colors,
                window.current_outline_font,
            )

    def test_popup_style_reuses_current_theme_cache(self):
        colors = {
            "font": {"family": "Courier New", "pointSize": 11},
            "symbols_text_size": 9,
        }
        window = SimpleNamespace(
            _current_settings={"theme": "Test Theme"},
            _current_editor_style_cache="cached-qss",
            _current_colors_cache=colors,
        )

        with (
            patch.object(
                design,
                "editorStyle",
                side_effect=AssertionError("style must stay cached"),
            ),
            patch.object(
                design,
                "getColors",
                side_effect=AssertionError("colors must stay cached"),
            ),
        ):
            qss, actual_colors, font = scriptEditorClass._popup_style_args(
                window,
            )

        self.assertEqual(qss, "cached-qss")
        self.assertIs(actual_colors, colors)
        self.assertEqual(font.family(), "Courier New")
        self.assertEqual(font.pointSize(), 9)

    def test_popup_style_resolves_missing_cache_entries(self):
        colors = {
            "font": {"family": "Courier New", "pointSize": 11},
        }
        window = SimpleNamespace(
            _current_settings={"theme": "Test Theme"},
        )

        with (
            patch.object(
                design,
                "editorStyle",
                return_value="resolved-qss",
            ) as get_style,
            patch.object(
                design,
                "getColors",
                return_value=colors,
            ) as get_colors,
        ):
            qss, actual_colors, font = scriptEditorClass._popup_style_args(
                window,
            )

        get_style.assert_called_once_with("Test Theme", owner=window)
        get_colors.assert_called_once_with("Test Theme", owner=window)
        self.assertEqual(qss, "resolved-qss")
        self.assertIs(actual_colors, colors)
        self.assertEqual(font.family(), "Courier New")


if __name__ == "__main__":
    unittest.main()
