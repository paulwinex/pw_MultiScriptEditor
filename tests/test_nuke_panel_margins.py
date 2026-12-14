from contextlib import contextmanager
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.settings_model import SettingsModel  # noqa: E402
from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402
from multi_script_editor.vendor.Qt.QtCore import QMargins, QPoint  # noqa: E402
from multi_script_editor.vendor.Qt.QtGui import QCloseEvent  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QGridLayout,
    QMainWindow,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


@contextmanager
def _import_nuke_adapter(register_callback=None):
    nuke = ModuleType("nuke")
    nuke.nodes = SimpleNamespace(Blur=object(), Grade=object())
    nuke.allNodes = lambda: []
    nuke.selectedNodes = lambda: []
    nukescripts = ModuleType("nukescripts")
    nukescripts.panels = SimpleNamespace(
        registerWidgetAsPanel=register_callback or (lambda *args: None)
    )
    prev_nuke_mod = sys.modules.pop("multi_script_editor.managers._nuke", None)
    try:
        with patch.dict(sys.modules, {"nuke": nuke, "nukescripts": nukescripts}):
            yield importlib.import_module("multi_script_editor.managers._nuke")
    finally:
        sys.modules.pop("multi_script_editor.managers._nuke", None)
        if prev_nuke_mod is not None:
            sys.modules["multi_script_editor.managers._nuke"] = prev_nuke_mod


class NukePanelMarginsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _create_editor(self, folder):
        settings = SettingsModel(settings_dir=folder)
        data = settings.read_settings()
        data.update(
            maximized=False,
            startup_script_enabled=False,
            show_explorer=False,
            show_outline=False,
        )
        settings.write_settings(data)
        editor = scriptEditorClass(settings_dir=folder)
        editor.saveSession = lambda *args, **kwargs: None
        return editor

    def test_host_qss_does_not_add_margins_compared_to_standalone(self):
        host_qss = (
            "QFrame { padding: 4px; margin: 2px; } "
            "QSplitter { padding: 4px; margin: 2px; } "
            "QTabWidget { padding: 4px; margin: 2px; } "
            "QTabWidget::pane { padding: 6px; margin: 4px; } "
            "QStatusBar { padding: 6px 4px 2px 4px; margin-top: 4px; } "
            "QStatusBar::item { border: 1px solid #555; margin: 4px; } "
            "QLabel { margin: 2px; padding: 2px; }"
        )
        try:
            self.app.setStyleSheet("")
            with tempfile.TemporaryDirectory() as folder:
                standalone = self._create_editor(folder)
                try:
                    standalone.show()
                    self.app.processEvents()
                    standalone_line_x = standalone.tab.currentWidget().lineNum.mapTo(
                        standalone, QPoint(0, 0)
                    ).x()
                    standalone_frame_cm = standalone.frame_2.contentsMargins()
                    standalone_splitter_cm = standalone.splitter.contentsMargins()
                    standalone_hsplitter_cm = standalone.horizontal_splitter.contentsMargins()
                    standalone_sb_height = standalone.statusBar().height()
                    standalone_lbl_y = standalone.lbl_cursor.y()
                finally:
                    standalone.close()
                    standalone.deleteLater()
                    self.app.processEvents()

            self.app.setStyleSheet(host_qss)
            with tempfile.TemporaryDirectory() as folder:
                hosted = self._create_editor(folder)
                try:
                    hosted.show()
                    self.app.processEvents()
                    hosted_line_x = hosted.tab.currentWidget().lineNum.mapTo(
                        hosted, QPoint(0, 0)
                    ).x()
                    self.assertLessEqual(hosted_line_x, standalone_line_x)
                    self.assertLessEqual(
                        hosted.frame_2.contentsMargins().left(),
                        standalone_frame_cm.left(),
                    )
                    self.assertEqual(hosted.splitter.contentsMargins(), standalone_splitter_cm)
                    self.assertEqual(
                        hosted.horizontal_splitter.contentsMargins(),
                        standalone_hsplitter_cm,
                    )
                    self.assertEqual(hosted.statusBar().height(), standalone_sb_height)
                    self.assertEqual(hosted.lbl_cursor.y(), standalone_lbl_y)
                finally:
                    hosted.close()
                    hosted.deleteLater()
                    self.app.processEvents()
        finally:
            self.app.setStyleSheet("")

    def test_nuke_panel_wrapper_clears_intermediate_nuke_margins(self):
        with _import_nuke_adapter() as nuke_mod:
            main_win = QMainWindow()
        stack = QStackedWidget(main_win)
        stack.setContentsMargins(5, 5, 5, 5)
        main_win.setCentralWidget(stack)

        page = QWidget(stack)
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(11, 11, 11, 11)
        page_layout.setSpacing(6)
        stack.addWidget(page)

        scroll = QScrollArea(page)
        scroll.setFrameShape(QFrame.Box)
        scroll.setContentsMargins(9, 9, 9, 9)
        page_layout.addWidget(scroll)

        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(11, 11, 11, 11)
        grid.setSpacing(6)
        inner_box = QVBoxLayout()
        inner_box.setContentsMargins(8, 8, 8, 8)
        inner_box.setSpacing(4)
        grid.addLayout(inner_box, 0, 0)
        scroll.setWidget(content)

        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {"MSE_SETTINGS_DIR": folder}):
                panel = nuke_mod.NukeScriptEditorPanel()
                panel.editor.saveSession = lambda *args, **kwargs: None
                inner_box.addWidget(panel)
                main_win.show()
                for _ in range(3):
                    self.app.processEvents()

                try:
                    zero = QMargins(0, 0, 0, 0)
                    self.assertEqual(panel.contentsMargins(), zero)
                    self.assertEqual(panel.layout().contentsMargins(), zero)
                    self.assertEqual(content.contentsMargins(), zero)
                    self.assertEqual(grid.contentsMargins(), zero)
                    self.assertEqual(inner_box.contentsMargins(), zero)
                    self.assertEqual(scroll.contentsMargins(), zero)
                    self.assertEqual(scroll.frameShape(), QFrame.NoFrame)
                    self.assertEqual(page.contentsMargins(), zero)
                    self.assertEqual(page_layout.contentsMargins(), zero)
                    self.assertEqual(stack.contentsMargins(), QMargins(5, 5, 5, 5))
                finally:
                    panel.close()
                    main_win.close()
                    main_win.deleteLater()
                    self.app.processEvents()

    def test_show_panel_registers_nuke_panel_wrapper(self):
        calls = []
        with _import_nuke_adapter(
            register_callback=lambda *args: calls.append(args)
        ) as nuke_mod:
            nuke_mod.show(panel=True)
        self.assertEqual(
            calls,
            [(
                "multi_script_editor.managers._nuke.NukeScriptEditorPanel",
                "Multi Script Editor",
                "pw_multi_script_editor",
            )],
        )

    def test_nuke_panel_close_event_ignores_when_editor_cancels(self):
        with _import_nuke_adapter() as nuke_mod:
            with tempfile.TemporaryDirectory() as folder:
                with patch.dict(os.environ, {"MSE_SETTINGS_DIR": folder}):
                    panel = nuke_mod.NukeScriptEditorPanel()
                    panel.editor.saveSession = lambda *args, **kwargs: None
                    panel.editor.checkUnsavedChanges = lambda: False
                    try:
                        ev = QCloseEvent()
                        panel.closeEvent(ev)
                        self.assertFalse(ev.isAccepted())
                    finally:
                        panel.editor.checkUnsavedChanges = lambda: True
                        panel.close()
                        panel.deleteLater()
                        self.app.processEvents()

    def test_nuke_panel_embedded_ignores_maximized_setting(self):
        with _import_nuke_adapter() as nuke_mod:
            with tempfile.TemporaryDirectory() as folder:
                settings = SettingsModel(settings_dir=folder)
                data = settings.read_settings()
                data.update(maximized=True, startup_script_enabled=False)
                settings.write_settings(data)
                with patch.dict(os.environ, {"MSE_SETTINGS_DIR": folder}):
                    panel = nuke_mod.NukeScriptEditorPanel()
                    panel.editor.saveSession = lambda *args, **kwargs: None
                    try:
                        self.assertFalse(panel.editor.isWindow())
                        self.assertFalse(panel.editor.isMaximized())
                    finally:
                        panel.close()
                        panel.deleteLater()
                        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
