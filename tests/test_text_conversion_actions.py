import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / 'multi_script_editor'
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.scriptEditor import scriptEditorClass  # noqa: E402


class FakeDocument:
    def __init__(self):
        self.modified = False

    def setModified(self, modified):
        self.modified = modified


class FakeEdit:
    def __init__(self):
        self._document = FakeDocument()

    def document(self):
        return self._document


class FakeTabs:
    def __init__(self, text):
        self.text = text
        self.container = SimpleNamespace(edit=FakeEdit())
        self.set_text_calls = 0

    def getCurrentText(self):
        return self.text

    def setCurrentText(self, text):
        self.text = text
        self.set_text_calls += 1

    def currentIndex(self):
        return 0

    def widget(self, _index):
        return self.container


class TextConversionActionTests(unittest.TestCase):
    def test_tabs_to_spaces_marks_document_modified(self):
        host = SimpleNamespace(tab=FakeTabs('\tvalue'))

        scriptEditorClass.tabsToSpaces(host)

        self.assertEqual(host.tab.text, '    value')
        self.assertTrue(host.tab.container.edit.document().modified)

    def test_spaces_to_tabs_marks_document_modified(self):
        host = SimpleNamespace(tab=FakeTabs('    value'))

        scriptEditorClass.spacesToTabs(host)

        self.assertEqual(host.tab.text, '\tvalue')
        self.assertTrue(host.tab.container.edit.document().modified)

    def test_conversion_without_replacements_does_not_modify_document(self):
        tabs = FakeTabs('value')
        host = SimpleNamespace(tab=tabs)

        scriptEditorClass.tabsToSpaces(host)
        scriptEditorClass.spacesToTabs(host)

        self.assertEqual(tabs.set_text_calls, 0)
        self.assertFalse(tabs.container.edit.document().modified)


if __name__ == '__main__':
    unittest.main()
