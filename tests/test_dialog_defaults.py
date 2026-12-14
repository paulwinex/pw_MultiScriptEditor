import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402
from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402


class QuestionHost(QWidget):
    def _apply_dialog_font(self, dialog):
        pass


class WindowStyleHost:
    def __init__(self):
        self._current_settings = {'theme': 'Multi Script Editor'}
        self.splitter = Mock()
        self.horizontal_splitter = Mock()
        self.setStyleSheet = Mock()
        self.setWindowIcon = Mock()


class DeferredStyleHost:
    def __init__(self):
        self.setWindowStyle = Mock()


class DialogDefaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_general_question_defaults_to_yes(self):
        host = QuestionHost()
        default_button = []

        def capture_default(msg_box):
            default_button.append(
                msg_box.standardButton(msg_box.defaultButton())
            )
            return QMessageBox.No

        exec_attr = "exec" if hasattr(QMessageBox, "exec") else "exec_"
        with patch.object(QMessageBox, exec_attr, new=capture_default):
            result = scriptEditorClass.show_question_msg(
                host,
                "Question",
                "Continue?",
            )

        self.assertEqual(result, QMessageBox.No)
        self.assertEqual(default_button, [QMessageBox.Yes])
        host.deleteLater()

    def test_window_style_sets_splitter_handle_width_explicitly(self):
        host = WindowStyleHost()

        with patch(
            'multi_script_editor.scriptEditor.design.applyColorToMainStyle',
            return_value='main-style',
        ):
            scriptEditorClass.setWindowStyle(host, {})

        host.setStyleSheet.assert_called_once_with('main-style')
        host.splitter.setHandleWidth.assert_called_once_with(3)
        host.horizontal_splitter.setHandleWidth.assert_called_once_with(3)


if __name__ == "__main__":
    unittest.main()
