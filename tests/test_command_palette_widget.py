import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.dcc_log import DCCLogMenuController  # noqa: E402
from multi_script_editor.vendor.Qt.QtCore import Qt  # noqa: E402
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QApplication, QMenu, QMenuBar  # noqa: E402
from multi_script_editor.widgets.commandPaletteWidget import (  # noqa: E402
    CommandPaletteWidget,
    record_menu_action_recent,
)


class CommandPaletteWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = CommandPaletteWidget(colors={})
        self.widget.actions_data = [
            {
                "category": "Recent",
                "orig_category": "Edit",
                "title": "Duplicate Line",
                "shortcut": "Ctrl+D",
                "action": None,
            },
            {"is_separator": True},
            {
                "category": "Edit",
                "title": "Duplicate Line",
                "shortcut": "Ctrl+D",
                "action": None,
            },
            {
                "category": "View",
                "title": "Toggle Output",
                "shortcut": "",
                "action": None,
            },
        ]
        self.widget.populate_list("")

    def tearDown(self):
        self.widget.deleteLater()
        self.app.processEvents()

    def test_filter_reuses_rendered_items(self):
        original_items = dict(self.widget._items_by_action_id)

        self.widget.populate_list("toggle")
        self.assertEqual(self.widget.list_widget.count(), 1)
        self.widget.populate_list("")

        self.assertEqual(self.widget.list_widget.count(), 4)
        self.assertEqual(self.widget._items_by_action_id, original_items)

    def test_separator_only_appears_with_matching_recent_item(self):
        self.widget.populate_list("view")

        self.assertEqual(self.widget.list_widget.count(), 1)
        self.assertTrue(
            self.widget.list_widget.currentItem().flags() & Qt.ItemIsSelectable
        )

        self.widget.populate_list("duplicate")
        self.assertEqual(self.widget.list_widget.count(), 3)
        self.assertFalse(
            self.widget.list_widget.item(1).flags() & Qt.ItemIsSelectable
        )

    def test_dcc_log_toggle_action_appears_in_command_palette(self):
        for dcc_name, capture_label in (("Maya", "Show Maya output"), ("Nuke", "Show Nuke output")):
            parent_menu = QMenu(dcc_name)
            ctrl = DCCLogMenuController(
                parent_menu,
                None,
                title=f"{dcc_name} Output Log",
                capture_label=capture_label,
                levels_spec=(("info", "Info", "Show info"),),
            )
            parent_menu._log_controller = ctrl
            editor = SimpleNamespace(
                menubar=None,
                _current_settings={},
                context_menu=parent_menu,
            )
            palette = CommandPaletteWidget(colors={}, editor=editor)
            try:
                palette.populate_list(dcc_name.lower())
                self.assertEqual(palette.list_widget.count(), 1)
                item = palette.list_widget.item(0)
                act_data = item.data(Qt.UserRole)
                self.assertEqual(act_data["category"], dcc_name)
                self.assertEqual(act_data["title"], capture_label)
                self.assertFalse(ctrl.capture_act.isChecked())
                palette.on_item_clicked(item)
                self.assertTrue(ctrl.capture_act.isChecked())
            finally:
                palette.deleteLater()
                parent_menu.deleteLater()
                self.app.processEvents()

    def test_shortcut_has_non_collapsing_spacing(self):
        item_html = self.widget.list_widget.item(0).text()

        self.assertIn("&nbsp;&nbsp;&nbsp;&nbsp;Ctrl+D", item_html)

    def test_popup_uses_its_theme_colors(self):
        colors = {
            "window": (1, 2, 3),
            "background": (4, 5, 6),
            "border": (7, 8, 9),
            "default": (10, 11, 12),
            "completer_selected_background": (13, 14, 15),
            "completer_hover_background": (16, 17, 18),
        }
        widget = CommandPaletteWidget(colors=colors)
        self.addCleanup(widget.deleteLater)

        stylesheet = widget.styleSheet()
        self.assertIn("background-color: #010203", stylesheet)
        self.assertIn("background-color: #040506", stylesheet)
        self.assertIn("border: 1px solid #070809", stylesheet)
        self.assertIn("background-color: #0d0e0f", stylesheet)
        self.assertIn("background-color: #101112", stylesheet)

    def test_theme_editor_command_searches_and_triggers_existing_action(self):
        action = QAction("Edit ...", self.widget)
        action.setShortcut("Ctrl+Shift+T")
        triggered = mock.Mock()
        action.triggered.connect(triggered)
        editor = SimpleNamespace(menubar=None, editTheme_act=action, _current_settings={})
        widget = CommandPaletteWidget(colors={}, editor=editor)
        self.addCleanup(widget.deleteLater)

        widget.populate_list("theme editor")
        self.assertEqual(widget.list_widget.count(), 1)
        command = widget.list_widget.currentItem().data(Qt.UserRole)
        self.assertEqual(command["shortcut"], "Ctrl+Shift+T")
        widget.on_item_clicked(widget.list_widget.currentItem())
        triggered.assert_called_once()

    @mock.patch("multi_script_editor.widgets.gitPopupWidget.GitManager.get_file_status")
    def test_load_commands_includes_git_actions_when_enabled(
        self,
        get_file_status,
    ):
        get_file_status.return_value = {
            "in_repo": True,
            "branch": "main",
            "status_text": "Modified",
            "relative_path": "tests/test_command_palette_widget.py",
            "is_modified": True,
            "is_staged": False,
        }
        edit_menu = QMenu("Edit")
        edit_menu.addAction(QAction("Git action", edit_menu))
        tab = SimpleNamespace(
            currentIndex=lambda: 0,
            widget=lambda _index: SimpleNamespace(file_path=__file__),
        )
        editor = SimpleNamespace(
            menubar=None,
            tools_menu=edit_menu,
            tab=tab,
            _version_control_enabled=True,
            _current_settings={},
        )
        widget = CommandPaletteWidget(colors={}, editor=editor)
        self.addCleanup(widget.deleteLater)

        git_items = [
            item for item in widget.actions_data if item.get("category") == "Git"
        ]
        self.assertEqual(
            [item["title"] for item in git_items],
            [
                "Commit File...",
                "Copy Path Relative to Repo",
                "Discard Changes...",
                "File History / Log...",
                "Git Diff (vs HEAD)",
                "Stage File",
            ],
        )
        self.assertTrue(all(callable(item["action"]) for item in git_items))

    def test_record_menu_action_recent_records_allowed_menu_and_submenu_actions(self):
        menubar = QMenuBar()
        self.addCleanup(menubar.deleteLater)

        options_menu = QMenu("&Options", menubar)
        menubar.addMenu(options_menu)
        quick_tab = QAction("Quick tab switching", options_menu)
        options_menu.addAction(quick_tab)

        edit_menu = QMenu("&Edit", menubar)
        menubar.addMenu(edit_menu)
        comment_menu = QMenu("Comment", edit_menu)
        edit_menu.addMenu(comment_menu)
        toggle_comment = QAction("Toggle Comment", comment_menu)
        toggle_comment.setShortcut("Ctrl+/")
        comment_menu.addAction(toggle_comment)

        file_menu = QMenu("&File", menubar)
        menubar.addMenu(file_menu)
        save_act = QAction("Save", file_menu)
        file_menu.addAction(save_act)

        theme_menu = QMenu("&Theme", menubar)
        menubar.addMenu(theme_menu)
        edit_theme_act = QAction("Edit ...", theme_menu)
        edit_theme_act.setShortcut("Ctrl+Shift+T")
        theme_menu.addAction(edit_theme_act)

        command_palette_act = QAction("Command palette...", edit_menu)
        edit_menu.addAction(command_palette_act)

        save_calls = []
        editor = SimpleNamespace(
            menubar=menubar,
            editTheme_act=edit_theme_act,
            commandPalette_act=command_palette_act,
            _current_settings={"recent_commands": []},
            saveSettings=lambda: save_calls.append(True),
        )
        menubar.triggered.connect(lambda act: record_menu_action_recent(editor, act))

        # Triggering an allowed top-level menu action
        quick_tab.trigger()
        self.assertEqual(
            editor._current_settings["recent_commands"],
            ["Options, Quick tab switching"],
        )

        # Triggering a submenu action
        toggle_comment.trigger()
        self.assertEqual(
            editor._current_settings["recent_commands"],
            ["Edit > Comment, Toggle Comment, Ctrl+/", "Options, Quick tab switching"],
        )

        # Triggering Theme -> Edit ... records as Theme: Theme Editor...
        edit_theme_act.trigger()
        self.assertEqual(
            editor._current_settings["recent_commands"][0],
            "Theme, Theme Editor..., Ctrl+Shift+T",
        )

        # Triggering File -> Save (not in Command Palette) or Command palette... is ignored
        save_act.trigger()
        command_palette_act.trigger()
        self.assertEqual(len(editor._current_settings["recent_commands"]), 3)
        self.assertEqual(len(save_calls), 3)

        # Opening CommandPaletteWidget shows those recent commands at the top
        palette = CommandPaletteWidget(colors={}, editor=editor)
        self.addCleanup(palette.deleteLater)
        recent_titles = [
            item["title"]
            for item in palette.actions_data
            if item.get("category") == "Recent"
        ]
        self.assertEqual(
            recent_titles,
            ["Theme Editor...", "Toggle Comment", "Quick tab switching"],
        )

    def test_record_menu_action_recent_skips_while_loading_settings(self):
        menubar = QMenuBar()
        self.addCleanup(menubar.deleteLater)
        view_menu = QMenu("&View", menubar)
        menubar.addMenu(view_menu)
        compact_act = QAction("Compact mode", view_menu)
        view_menu.addAction(compact_act)

        editor = SimpleNamespace(
            menubar=menubar,
            _loading_settings=True,
            _current_settings={"recent_commands": []},
            saveSettings=mock.Mock(),
        )

        record_menu_action_recent(editor, compact_act)
        self.assertEqual(editor._current_settings["recent_commands"], [])
        editor.saveSettings.assert_not_called()


if __name__ == "__main__":
    unittest.main()
