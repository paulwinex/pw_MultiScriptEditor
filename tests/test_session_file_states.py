"""Session snapshots retain file state only when the text needs recovery."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.core.settings_model import FileStateModel
from multi_script_editor.scriptEditor import QFileDialog, scriptEditorClass
from multi_script_editor.vendor.Qt.QtWidgets import QApplication


class SessionFileStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = self.root / 'source.py'
        self.source.write_text('def example():\n    return 1\n\nvalue = example()\n')
        self.editor = scriptEditorClass(settings_dir=self.root / 'settings')
        self.states = FileStateModel(owner=self.editor)

    def tearDown(self):
        self.editor.saveSession = lambda *args, **kwargs: None
        self.editor.autosave_timer.stop()
        self.editor.session_save_timer.stop()
        self.editor.deleteLater()
        self.app.processEvents()
        self.temporary.cleanup()

    def tab(self, **overrides):
        data = dict(name='source.py', file_path=str(self.source), active=True,
                    modified=False, bookmarks='2', folds='0')
        data.update(overrides)
        return data

    def test_legacy_state_migrates_for_active_and_deferred_files(self):
        for active in (True, False):
            with self.subTest(active=active):
                self.editor.loadSession([self.tab(active=active)])
                self.assertEqual(self.states.read_file_state(self.source),
                                 {'bookmarks': '2', 'folds': '0'})
                for full_text in (False, True):
                    saved = self.editor._get_tabs_data(save_full_text=full_text)[0]
                    self.assertNotIn('bookmarks', saved)
                    self.assertNotIn('folds', saved)
                self.editor.tab.setCurrentIndex(0)
                self.editor.tab.onTabChanged(0)
                self.assertEqual(self.editor.tab.current().get_bookmarks(), '2')
                self.assertEqual(self.editor.tab.current().get_folded_blocks(), '0')
                self.editor.saveSession()
                self.assertNotIn('bookmarks', self.editor._presenter.session_model.readSession()[0])

    def test_migration_does_not_overwrite_existing_shared_state(self):
        self.states.write_file_state(self.source, '4', '')
        self.editor.loadSession([self.tab()])
        self.assertEqual(self.editor.tab.current().get_bookmarks(), '4')
        self.assertEqual(self.editor.tab.current().get_folded_blocks(), '')
        self.assertEqual(self.states.read_file_state(self.source),
                         {'bookmarks': '4', 'folds': ''})

    def test_unsaved_text_keeps_session_state_active_and_deferred(self):
        self.states.write_file_state(self.source, '4', '')
        for active in (True, False):
            with self.subTest(active=active):
                self.editor.loadSession([self.tab(active=active, modified=True,
                                                  text=self.source.read_text() + '# unsaved\n')])
                saved = self.editor._get_tabs_data()[0]
                self.assertEqual(saved['bookmarks'], '2')
                self.assertEqual(saved['folds'], '0')
                self.editor.tab.onTabChanged(0)
                edit = self.editor.tab.current()
                self.assertTrue(edit.document().isModified())
                self.assertEqual(edit.get_bookmarks(), '2')
                self.assertEqual(edit.get_folded_blocks(), '0')
                edit.save_file_state()
                self.assertEqual(self.states.read_file_state(self.source),
                                 {'bookmarks': '4', 'folds': ''})

    def test_untitled_state_stays_in_session(self):
        self.editor.loadSession([self.tab(file_path=None, text=self.source.read_text())])
        saved = self.editor._get_tabs_data()[0]
        self.assertEqual(saved['bookmarks'], '2')
        self.assertEqual(saved['folds'], '0')
        self.assertFalse(Path(self.states.path).exists())

    def test_saving_recovered_file_transfers_state_to_shared_store(self):
        self.editor.loadSession([self.tab(modified=True, text=self.source.read_text())])
        self.editor.saveScript()
        self.assertEqual(self.states.read_file_state(self.source),
                         {'bookmarks': '2', 'folds': '0'})
        self.assertNotIn('bookmarks', self.editor._get_tabs_data()[0])

    def test_saving_untitled_file_transfers_its_state(self):
        self.editor.loadSession([self.tab(file_path=None, text=self.source.read_text())])
        path = self.root / 'saved.py'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
            self.editor.saveScript()
        self.assertEqual(self.states.read_file_state(path),
                         {'bookmarks': '2', 'folds': '0'})
        self.assertNotIn('bookmarks', self.editor._get_tabs_data()[0])

    def test_dirty_tab_keeps_local_marks_when_switching_tabs(self):
        self.editor.loadSession([self.tab()])
        edit = self.editor.tab.current()
        edit.insertPlainText('# unsaved\n')
        edit.set_bookmarks('4')
        expected = edit.get_bookmarks()
        self.editor.tab.addNewTab('other', 'other')
        self.editor.tab.setCurrentIndex(0)
        self.assertEqual(edit.get_bookmarks(), expected)
        self.assertEqual(self.editor._get_tabs_data()[0]['bookmarks'], expected)

    def test_named_sessions_and_backups_migrate_on_restore(self):
        model = self.editor._presenter.session_model
        for kind in ('backup', 'named'):
            with self.subTest(kind=kind):
                source = self.root / (kind + '.py')
                source.write_text(self.source.read_text())
                tabs = [self.tab(file_path=str(source))]
                if kind == 'backup':
                    model.writeBackup(tabs)
                    restored = model.readBackup()
                else:
                    model.writeNamedSession('legacy', tabs)
                    restored = model.readNamedSession('legacy')
                self.editor.loadSession(restored)
                self.assertEqual(self.states.read_file_state(source),
                                 {'bookmarks': '2', 'folds': '0'})
                self.assertNotIn('folds', self.editor._get_tabs_data()[0])

    def test_failed_migration_leaves_legacy_session_available(self):
        model = self.editor._presenter.session_model
        model.writeSession([self.tab()])
        before = Path(model.path).read_bytes()
        with patch.object(FileStateModel, '_write_json_file', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.editor.loadSession()
        self.assertEqual(Path(model.path).read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
