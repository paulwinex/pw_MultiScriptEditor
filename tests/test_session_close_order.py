"""Same-name tabs must survive the real shutdown of independent editors."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EDITOR_PROCESS = r'''
import json
import sys
from pathlib import Path

from multi_script_editor.scriptEditor import scriptEditorClass
from multi_script_editor.vendor.Qt.QtWidgets import QApplication

app = QApplication([])
editor = scriptEditorClass(settings_dir=sys.argv[1])
text = json.loads(sys.argv[3])
if text is not None:
    editor.tab.current().setPlainText(text)
Path(sys.argv[2]).write_text(
    json.dumps(editor._get_tabs_data(save_full_text=True)), encoding='utf-8'
)
if sys.stdin.readline().strip() != 'close':
    raise RuntimeError('Expected close command')
if not editor.close():
    raise RuntimeError('Editor rejected close')
app.processEvents()
if not getattr(editor, '_session_shutdown_saved', False):
    raise RuntimeError('Session was not saved on close')
'''


class SessionCloseOrderTests(unittest.TestCase):
    def test_empty_new_1_tabs_survive_both_close_orders(self):
        self._assert_both_close_orders('')

    def test_identical_new_1_tabs_survive_both_close_orders(self):
        self._assert_both_close_orders('same content\nsecond line\n')

    def _assert_both_close_orders(self, text):
        for order in ((0, 1), (1, 0)):
            with self.subTest(close_order=order), tempfile.TemporaryDirectory() as folder:
                settings = str(Path(folder) / 'settings')
                processes = []

                def start(label, initial_text):
                    ready = Path(folder) / (label + '.json')
                    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
                    process = subprocess.Popen(
                        [sys.executable, '-u', '-c', EDITOR_PROCESS,
                         settings, str(ready), json.dumps(initial_text)],
                        cwd=str(PROJECT_ROOT), env=env, text=True,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    processes.append(process)
                    deadline = time.monotonic() + 30
                    while not ready.exists():
                        if process.poll() is not None:
                            output, errors = process.communicate()
                            self.fail('Editor exited before ready:\n' + output + errors)
                        if time.monotonic() >= deadline:
                            self.fail('Editor did not become ready within 30 seconds')
                        time.sleep(.02)
                    # The child can still be writing after the file is created.
                    while True:
                        try:
                            tabs = json.loads(ready.read_text(encoding='utf-8'))
                            return process, tabs
                        except json.JSONDecodeError:
                            if time.monotonic() >= deadline:
                                self.fail('Editor did not finish writing its state')
                            time.sleep(.02)

                def close(process):
                    output, errors = process.communicate('close\n', timeout=30)
                    self.assertEqual(0, process.returncode, output + errors)

                try:
                    first, first_tabs = start('first', text)
                    second, second_tabs = start('second', text)
                    for tabs in (first_tabs, second_tabs):
                        self.assertEqual(['New 1'], [tab['name'] for tab in tabs])
                    expected_ids = {
                        first_tabs[0]['session_id'], second_tabs[0]['session_id']
                    }
                    self.assertEqual(2, len(expected_ids))
                    editors = (first, second)
                    for index in order:
                        close(editors[index])

                    for label in ('reopened', 'reopened_again'):
                        process, tabs = start(label, None)
                        self.assertEqual(2, len(tabs))
                        self.assertEqual(['New 1', 'New 1'], [t['name'] for t in tabs])
                        self.assertEqual([text, text], [t['text'] for t in tabs])
                        self.assertEqual(expected_ids, {t['session_id'] for t in tabs})
                        close(process)
                finally:
                    for process in processes:
                        if process.poll() is None:
                            process.kill()
                        process.communicate(timeout=10)


if __name__ == '__main__':
    unittest.main()
