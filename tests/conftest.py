import sys
from pathlib import Path

import pytest

PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from multi_script_editor.core.settings_model import (
    ClipboardModel,
    SettingsModel,
    SnippetsModel,
    ThemesModel,
)
from multi_script_editor.vendor.Qt.QtCore import Qt
from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.widgets.clipboardWidget import ClipboardManager
from multi_script_editor.widgets.completeWidget import completeMenuClass


def _reset_settings_caches():
    for cls in (SettingsModel, SnippetsModel, ThemesModel, ClipboardModel):
        cls._cached_settings = None
    SettingsModel._directory_caches.clear()
    SettingsModel._version_caches.clear()
    SettingsModel._migrated_dirs.clear()
    ThemesModel._file_signatures.clear()
    ClipboardManager._history = []
    ClipboardManager._initialized = False
    ClipboardManager._scoped_managers.clear()


@pytest.fixture(autouse=True)
def _isolate_mse_settings_dir(tmp_path, monkeypatch):
    """Prevent any pytest run from reading or overwriting the user's real ~/.config/mse."""
    fake_home = tmp_path / "mse_home"
    fake_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.delenv("MSE_SETTINGS_DIR", raising=False)

    orig_completer_init = completeMenuClass.__init__

    def _offscreen_safe_completer_init(self, *args, **kwargs):
        orig_completer_init(self, *args, **kwargs)
        app = QApplication.instance()
        if app is not None and app.platformName() == "offscreen":
            # Qt offscreen ignores WA_ShowWithoutActivating for Window/Tool flags,
            # stealing focus from the editor and hiding the completer 10ms later.
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.ToolTip)
            if hasattr(self, "doc_tooltip") and self.doc_tooltip is not None:
                self.doc_tooltip.setWindowFlags(Qt.ToolTip)

    monkeypatch.setattr(completeMenuClass, "__init__", _offscreen_safe_completer_init)
    _reset_settings_caches()
    yield
    _reset_settings_caches()
