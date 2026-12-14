import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core import base_text_widget  # noqa: E402


class BaseTextWidgetTests(unittest.TestCase):
    def test_font_families_are_loaded_once(self):
        base_text_widget.get_font_families.cache_clear()

        with patch.object(
            base_text_widget.QFontDatabase,
            "families",
            return_value=["Consolas", "Courier New"],
        ) as families:
            first = base_text_widget.get_font_families()
            second = base_text_widget.get_font_families()

        self.assertEqual(first, frozenset({"Consolas", "Courier New"}))
        self.assertIs(second, first)
        families.assert_called_once_with()
        base_text_widget.get_font_families.cache_clear()

    def test_resolve_font_family_uses_available_nerd_font_alias(self):
        with patch.object(
            base_text_widget,
            "get_font_families",
            return_value=frozenset({"JetBrainsMono Nerd Font Mono"}),
        ):
            family = base_text_widget.resolve_font_family("JetBrainsMono NFM")

        self.assertEqual(family, "JetBrainsMono Nerd Font Mono")

    def test_resolve_font_family_keeps_unknown_family(self):
        with patch.object(
            base_text_widget,
            "get_font_families",
            return_value=frozenset({"Consolas"}),
        ):
            family = base_text_widget.resolve_font_family("Missing Font")

        self.assertEqual(family, "Missing Font")


if __name__ == "__main__":
    unittest.main()
