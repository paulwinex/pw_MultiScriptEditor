import importlib
import ast
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multi_script_editor.vendor import Qt as qt
from multi_script_editor.vendor.Qt.QtCore import QObject, QProcess, QTimer, Qt
from multi_script_editor.vendor.Qt.QtGui import QTextCursor, QInputMethodEvent
from multi_script_editor.vendor.Qt.QtWidgets import QApplication
from multi_script_editor.core.autocomplete_process import AutocompleteProcess
from multi_script_editor.core.autocomplete_provider import CompletionItem
from multi_script_editor import managers
from multi_script_editor.scriptEditor import scriptEditorClass

QTest = importlib.import_module(qt.__binding__ + '.QtTest').QTest


class ExternalModuleWorkerTests(unittest.TestCase):
    def test_pythonpath_modules_are_analyzed_without_polluting_worker_startup(self):
        app = QApplication.instance() or QApplication([])
        parent = QObject()
        service = AutocompleteProcess(parent)
        errors = []
        service.failed.connect(errors.append)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            marker = folder / 'executed.txt'
            side_effect = 'open(%r, "w").close()\n' % str(marker)
            (folder / 'sitecustomize.py').write_text(side_effect)
            (folder / 'external_pipeline_probe.py').write_text(
                side_effect + 'def external_function():\n    pass\n')
            with patch.dict(os.environ, PYTHONPATH=directory,
                            PYTHONHOME=str(folder / 'invalid_python_home')):
                try:
                    for text, expected in (
                        ('import external_pipeline_pr', 'external_pipeline_probe'),
                        ('import external_pipeline_probe\nexternal_pipeline_probe.external_f',
                         'external_function'),
                    ):
                        responses = []
                        service.submit(dict(text=text, line=text.count('\n') + 1,
                                            column=len(text.split('\n')[-1]), fuzzy=False),
                                       responses.append)
                        deadline = time.perf_counter() + 10
                        while not responses and time.perf_counter() < deadline:
                            app.processEvents()
                            time.sleep(.001)
                        self.assertFalse(errors)
                        self.assertTrue(responses, 'Worker did not reply')
                        self.assertIn(expected, [item.name for item in responses[0]])
                    environment = service.process.processEnvironment()
                    self.assertFalse(environment.contains('PYTHONPATH'))
                    self.assertFalse(environment.contains('PYTHONHOME'))
                    self.assertFalse(marker.exists())
                finally:
                    service.close()


class AutocompleteProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.window = scriptEditorClass(settings_dir=self.folder.name)
        self.window.namespace = {}
        self.window.show()
        self.window.activateWindow()
        self.edit = self.window.tab.current()
        self.window.autocomplete_act.setChecked(True)
        self.window.highlightAllOccurrences_act.setChecked(False)
        self.window.show_docstrings_act.setChecked(False)
        self.pump(.4)
        self.prepare('pr')

    def tearDown(self):
        self.edit.blockSignals(True)
        for index in range(self.window.tab.count()):
            self.window.tab.widget(index).edit.document().setModified(False)
        self.window.close()
        self.window.saveSession = lambda *args, **kwargs: None
        self.window.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def pump(self, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            time.sleep(.001)

    def until(self, condition, seconds=10):
        end = time.perf_counter() + seconds
        while not condition() and time.perf_counter() < end:
            self.app.processEvents()
            time.sleep(.001)
        self.assertTrue(condition())

    def test_prose_and_numeric_typing_never_requests_completion(self):
        for source, typed in (
            ('# pr', 'i'), ('value = "pr', 'i'), ("value = 'pr", 'i'),
            ('"""documentation\npr', 'i'), ('value = 12', '3'),
            ('value = 1.', '2'),
        ):
            with self.subTest(source=source):
                self.prepare(source)
                with patch.object(self.window._presenter, 'request_autocomplete') as request:
                    QTest.keyClicks(self.edit, typed)
                    self.pump(.3)
                    request.assert_not_called()
                    self.assertFalse(self.edit.completer.isVisible())

    def test_replacing_selection_and_empty_ime_do_not_request_completion(self):
        for ime in (False, True):
            with self.subTest(ime=ime):
                self.prepare('print')
                cursor = self.edit.textCursor()
                cursor.select(QTextCursor.WordUnderCursor)
                self.edit.setTextCursor(cursor)
                with patch.object(self.window._presenter, 'request_autocomplete') as request:
                    if ime:
                        event = QInputMethodEvent()
                        event.setCommitString('pr')
                        QApplication.sendEvent(self.edit, event)
                    else:
                        QTest.keyClicks(self.edit, 'p')
                    self.pump(.3)
                    request.assert_not_called()
                    self.assertFalse(self.edit.completer.isVisible())
        self.prepare('pr')
        with patch.object(self.window._presenter, 'request_autocomplete') as request:
            QApplication.sendEvent(self.edit, QInputMethodEvent())
            self.pump(.3)
            request.assert_not_called()

    def test_dictionary_keys_and_normal_ime_still_complete(self):
        self.window.namespace = {'config': {'alpha': 1}}
        self.window.fuzzy_autocomplete_act.setChecked(False)
        for quote in ("'", '"'):
            self.prepare('config[' + quote + 'a')
            QTest.keyClicks(self.edit, 'l')
            self.until(lambda: self.edit.completer.isVisible())
            self.assertIn('alpha', str(self.edit.completer.item(0).text()))
        self.prepare('pr')
        event = QInputMethodEvent()
        event.setCommitString('i')
        QApplication.sendEvent(self.edit, event)
        self.until(lambda: self.edit.completer.isVisible())

    def test_unclosed_string_on_previous_line_does_not_block_code(self):
        self.prepare('value = "broken\npr')
        QTest.keyClicks(self.edit, 'i')
        self.until(lambda: self.edit.completer.isVisible())

    def test_get_first_argument_keys_with_default_and_static_dictionary(self):
        self.window.namespace = {'config': {'alpha': 1}}
        for source in ("config.get('a", 'config.get("a',
                       "config = {'alpha': 1}\nconfig.get('a"):
            with self.subTest(source=source):
                self.prepare(source + "', None)")
                cursor = self.edit.textCursor()
                cursor.setPosition(len(source))
                self.edit.setTextCursor(cursor)
                QTest.keyClicks(self.edit, 'l')
                self.until(lambda: self.edit.completer.isVisible())
                self.assertIn('alpha', self.edit.completer.item(0).text())
        for source in ("config.get('alpha', 'a", "print('a"):
            self.prepare(source)
            with patch.object(self.window._presenter, 'request_autocomplete') as request:
                QTest.keyClicks(self.edit, 'l')
                self.pump(.3)
                request.assert_not_called()

    def test_get_empty_argument_manual_completion_requires_dictionary(self):
        for namespace, source in (
            ({'config': {'alpha': 1}}, 'config.get('),
            ({}, "config = {'alpha': 1}\nconfig.get("),
        ):
            self.window.namespace = namespace
            self.prepare(source + ')')
            cursor = self.edit.textCursor()
            cursor.setPosition(len(source))
            self.edit.setTextCursor(cursor)
            QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
            self.until(lambda: self.edit.completer.isVisible())
            self.assertIn('alpha', self.edit.completer.item(0).text())
        class Other:
            def get(self, key):
                raise AssertionError('Must not execute get')
        self.window.namespace = {'config': Other()}
        for source in ('config.get(', "config.get('al"):
            self.prepare(source)
            QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
            self.pump(.4)
            self.assertFalse(self.edit.completer.isVisible())

    def test_get_receiver_subclass_and_live_rejection(self):
        for namespace, source in (
            ({'obj': SimpleNamespace(data={'alpha': 1}), 'data': []}, 'obj.data.get('),
            ({}, 'from collections import defaultdict\nconfig = defaultdict(int, alpha=1)\nconfig.get('),
            ({}, "class Custom(dict):\n    pass\nconfig = Custom(alpha=1)\nconfig.get("),
        ):
            self.window.namespace = namespace
            self.prepare(source)
            QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
            self.until(lambda: self.edit.completer.isVisible())
            self.assertIn('alpha', self.edit.completer.item(0).text())
        for namespace, source in (
            ({'config': []}, "config = {'alpha': 1}\nconfig.get("),
            ({'obj': SimpleNamespace(data=[]), 'data': {'alpha': 1}}, 'obj.data.get('),
        ):
            self.window.namespace = namespace
            self.prepare(source)
            with patch.object(AutocompleteProcess, 'submit') as submit:
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.pump(.4)
                submit.assert_not_called()
                self.assertFalse(self.edit.completer.isVisible())

    def test_get_escaped_keys_insertion_and_fuzzy(self):
        for quote in ("'", '"'):
            for key in ('a"b', "a'b", 'a\\b', 'a\nb'):
                self.window.namespace = {'config': {key: 1}}
                source = 'config.get(' + quote + 'a'
                self.prepare(source)
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.until(lambda: self.edit.completer.isVisible())
                QTest.keyClick(self.edit.completer, Qt.Key_Return)
                literal = self.edit.toPlainText().split('get(', 1)[1].rstrip(')')
                self.assertEqual(ast.literal_eval(literal), key)
        self.window.namespace = {'config': {'alpha': 1}}
        self.window.fuzzy_autocomplete_act.setChecked(True)
        self.prepare("config.get('ap")
        QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
        self.until(lambda: self.edit.completer.isVisible())
        QTest.keyClick(self.edit.completer, Qt.Key_Return)
        self.assertEqual(ast.literal_eval(self.edit.toPlainText().split('get(', 1)[1]), 'alpha')

    def test_get_reassignments_positional_keys_and_inherited_attributes(self):
        class Holder:
            data = {'alpha': 1}
        for namespace, source, expected in (
            ({'obj': Holder()}, 'obj.data.get(', 'alpha'),
            ({}, "config = dict(alpha=1)\nconfig = {'beta': 2}\nconfig.get(", 'beta'),
            ({}, "config = dict({'alpha': 1})\nconfig.get(", 'alpha'),
            ({}, "from collections import defaultdict\nconfig = defaultdict(int, {'alpha': 1})\nconfig.get(", 'alpha'),
        ):
            self.window.namespace = namespace
            self.prepare(source)
            QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
            self.until(lambda: self.edit.completer.isVisible())
            self.assertIn(expected, self.edit.completer.item(0).text())
            QTest.keyClick(self.edit.completer, Qt.Key_Return)
            self.assertEqual(ast.literal_eval(self.edit.toPlainText().split('get(', 1)[1]), expected)

    def test_get_constructor_duplicate_keys_appear_once(self):
        self.window.namespace = {}
        self.prepare("config = dict({'alpha': 1}, alpha=2)\nconfig.get(")
        QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
        self.until(lambda: self.edit.completer.isVisible())
        self.assertEqual(self.edit.completer.count(), 1)
        self.assertEqual(ast.literal_eval(self.edit.completer.item(0).text()), 'alpha')
        QTest.keyClick(self.edit.completer, Qt.Key_Return)
        self.assertEqual(ast.literal_eval(self.edit.toPlainText().split('get(', 1)[1]), 'alpha')

    def test_get_live_keys_are_not_hashed_or_compared(self):
        calls = []
        armed = False

        class Key:
            def __hash__(self):
                if armed:
                    calls.append('hash')
                    raise AssertionError('Completion hashed a live key')
                return 0

            def __eq__(self, other):
                if armed:
                    calls.append('eq')
                    raise AssertionError('Completion compared a live key')
                return self is other

        dictionary = {Key(): 1, Key(): 2, 'alpha': 3}
        armed = True
        self.window.namespace = {'config': dictionary}
        self.prepare('config.get(')
        QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
        self.until(lambda: self.edit.completer.isVisible())
        self.assertEqual(calls, [])
        self.assertEqual(self.edit.completer.count(), 1)
        QTest.keyClick(self.edit.completer, Qt.Key_Return)
        self.assertEqual(ast.literal_eval(self.edit.toPlainText().split('get(', 1)[1]), 'alpha')
        self.assertEqual(calls, [])

    def test_get_static_calls_scopes_compound_receivers_and_user_dict(self):
        for namespace, source, expected in (
            ({}, "def make_config(flag=True):\n    return {'alpha': 1}\nconfig = make_config(flag=True)\nconfig.get(", ['alpha']),
            ({}, "def make_config():\n    return {'alpha': 1}\nconfig = make_config()\nconfig.get(", ['alpha']),
            ({}, "base = {'alpha': 1}\nconfig = dict(base)\nconfig.get(", ['alpha']),
            ({}, "config = dict(alpha=1)\nconfig['beta'] = 2\nconfig.get(", ['alpha', 'beta']),
            ({}, "config = dict(outer=1)\ndef inner():\n    config = {'inner': 2}\n    config.get(", ['inner']),
            ({}, "config = dict(outer=1)\nif True:\n    config = {'inner': 2}\nconfig.get(", ['inner']),
            ({}, "config = dict(alpha=1)\nconfig, other = {'beta': 2}, 1\nconfig.get(", ['beta']),
            ({}, "config = dict(alpha=1)\nconfig: dict = {'beta': 2}\nconfig.get(", ['beta']),
            ({'data': {'wrong': 1}}, "class H:\n    data = {'real': 1}\ndef f():\n    return H()\nf().data.get(", ['real']),
            ({'data': []}, "class H:\n    data = {'real': 1}\ndef f():\n    return H()\nf().data.get(", ['real']),
            ({}, "class H:\n    data = {'real': 1}\ndata = dict(wrong=1)\nhs = [H()]\nhs[0].data.get(", ['real']),
            ({}, "class H:\n    data = {'real': 1}\ndata = dict(wrong=1)\nh = H()\n(h).data.get(", ['real']),
            ({}, "from collections import defaultdict\ncafé = defaultdict(int, alpha=1)\ncafé.get(", ['alpha']),
            ({}, "class Dicté(dict):\n    pass\nconfiguración = Dicté(alpha=1)\nconfiguración.get(", ['alpha']),
            ({}, "from collections import defaultdict\nconfig = defaultdict(int, alpha=1)\nconfig['beta'] = 2\nconfig['gamma'] = 3\nconfig.get(", ['alpha', 'beta', 'gamma']),
            ({}, "from collections import defaultdict\ncounts = defaultdict(int, alpha=1)\ncounts['beta'] = 2\ncounts['gamma'] += 1\ncounts.get(", ['alpha', 'beta', 'gamma']),
            ({}, "from collections import defaultdict\ngroups = defaultdict(set, alpha=set())\ngroups['beta'] = set()\ngroups['gamma'] |= {'x'}\ngroups.get(", ['alpha', 'beta', 'gamma']),
            ({}, "from collections import defaultdict\nconfig = defaultdict(int, alpha=1)\nconfig['beta']: int = 2\nconfig.get(", ['alpha', 'beta']),
            ({}, "from collections import defaultdict\nconfig = defaultdict(int, alpha=1)\nconfig['beta']: int\nconfig.get(", ['alpha']),
            ({}, "from collections import defaultdict\nconfig = defaultdict(int, alpha=1)\nconfig['beta'] = config['gamma'] = 2\nconfig.get(", ['alpha', 'beta', 'gamma']),
            ({}, "from collections import defaultdict\ncfg = (  # a\x0cééééééééééééééé\n  defaultdict\n)(int, alpha=1)\ncfg.get(", ['alpha']),
            ({}, "from collections import defaultdict\ncfg = \x0c defaultdict(int, alpha=1)\ncfg.get(", ['alpha']),
            ({}, "from collections import OrderedDict\nconfig = OrderedDict(alpha=1)\nconfig['beta'] = 2\nconfig.get(", ['alpha', 'beta']),
            ({}, "class Custom(dict):\n    pass\nconfig = Custom(alpha=1)\nconfig['beta'] = 2\nconfig.get(", ['alpha', 'beta']),
        ):
            with self.subTest(source=source, namespace=namespace):
                self.window.namespace = namespace
                self.prepare(source)
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.until(lambda: self.edit.completer.isVisible())
                shown = [ast.literal_eval(self.edit.completer.item(i).text())
                         for i in range(self.edit.completer.count())]
                self.assertEqual(shown, expected)

        for source, marker, expected in (
            ("def run():\n    CFG.get()\n\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("from collections import defaultdict\ndef run():\n    CFG.get()\n\nCFG = defaultdict(int, alpha=1)\n", 'CFG.get(', ['alpha']),
            ("class A:\n    def f(self):\n        self.cfg.get()\n    def __init__(self):\n        self.cfg = {'alpha': 1}\n", 'self.cfg.get(', ['alpha']),
            ("def use():\n    cfg = make_cfg()\n    cfg.get()\n\ndef make_cfg():\n    return {'alpha': 1}\n", 'cfg.get(', ['alpha']),
            ("def make_cfg():\n    return {'alpha': 1}\ndef use():\n    print(CFG.get())\nCFG = make_cfg()\n", 'CFG.get(', ['alpha']),
            ("def make_cfg():\n    return {'alpha': 1}\ndef use():\n    return [CFG.get()]\nCFG = make_cfg()\n", 'CFG.get(', ['alpha']),
            ("def make_cfg():\n    return {'alpha': 1}\ndef use():\n    print(CFG.get()  # comment\nCFG = make_cfg()\n", 'CFG.get(', ['alpha']),
            ("def make_cfg():\n    return {'alpha': 1}\ndef use():\n    print(f'{CFG.get()}'  # comment\nCFG = make_cfg()\n", 'CFG.get(', ['alpha']),
            ("def use():\n    print(f'{CFG.get()} # tag')\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("def use():\n    print(f'{CFG.get():#x}')\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("def use():\n    s = f'''hello\n{CFG.get()} # tag'''\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("def use():\n    s = f'''hello\n{CFG.get():#x}'''\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("def use():\n    s = \"\"\"hello\n(world\"\"\" + CFG.get() + \"\"\"# tail\"\"\"\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("def use():\n    print(f\"{CFG.get('a)}\")\nCFG = {'alpha': 1}\n", "CFG.get('a", ['alpha']),
            ("def use():\n    print(f\"{CFG.get('a}\")\nCFG = {'alpha': 1}\n", "CFG.get('a", ['alpha']),
            ("def make_cfg():\n    return {'alpha': 1}\ndef use():\n    s = f'''hello\n{CFG.get('a)}'''\nCFG = make_cfg()\n", "CFG.get('a", ['alpha']),
            ("base = {'alpha': 1}\ndef use():\n    print(f'''{CFG.get('a)}''')\nCFG = dict(base)\n", "CFG.get('a", ['alpha']),
            ("def use():\n    s = CFG.get('a) + '''hello\nworld'''\nCFG = {'alpha': 1}\n", "CFG.get('a", ['alpha']),
            ("f = lambda cfg={'alpha': 1}: cfg.get()\n", 'cfg.get(', ['alpha']),
            ("from collections import defaultdict\nf = lambda cfg=defaultdict(int, alpha=1), x=1: cfg.get()\n", 'cfg.get(', ['alpha']),
            ("f = lambda: CFG.get()\nCFG = {'alpha': 1}\n", 'CFG.get(', ['alpha']),
            ("base = {'alpha': 1}\ndef use():\n    print(CFG.get())\nCFG = dict(base)\n", 'CFG.get(', ['alpha']),
        ):
            with self.subTest(forward=source):
                self.window.namespace = {}
                self.prepare(source)
                cursor = self.edit.textCursor()
                cursor.setPosition(source.index(marker) + len(marker))
                self.edit.setTextCursor(cursor)
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.until(lambda: self.edit.completer.isVisible())
                shown = [ast.literal_eval(self.edit.completer.item(i).text())
                         for i in range(self.edit.completer.count())]
                self.assertEqual(shown, expected)

        for source in (
            "class dict:\n    def __init__(self, **kw):\n        pass\n    def get(self, key):\n        pass\nconfig = dict(alpha=1)\nconfig.get(",
            "class dict:\n    def __init__(self, **kw):\n        pass\n    def get(self, key):\n        pass\nclass Sub(dict):\n    pass\nconfig = Sub(alpha=1)\nconfig.get(",
        ):
            with self.subTest(source=source):
                self.window.namespace = {}
                self.prepare(source)
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.pump(.4)
                self.assertFalse(self.edit.completer.isVisible())

    def test_get_empty_or_unmatched_live_dict_never_falls_back_to_static(self):
        for namespace, source in (
            ({'config': {}}, "config = {'stale': 1}\nconfig.get("),
            ({'config': {'live': 1}}, "config = {'stale': 1}\nconfig.get('s"),
        ):
            with self.subTest(namespace=namespace, source=source):
                self.window.namespace = namespace
                self.prepare(source)
                with patch.object(AutocompleteProcess, 'submit') as submit:
                    QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                    self.pump(.4)
                    submit.assert_not_called()
                    self.assertFalse(self.edit.completer.isVisible())

    def test_get_static_update_keys(self):
        self.window.namespace = {}
        for constructor in ('dict(alpha=1)', "{'alpha': 1}"):
            for update in ("config.update({'beta': 2})", 'config.update(beta=2)',
                           "config.update([('beta', 2)])",
                           "config.update([['beta', 2]])",
                           "unrelated = 1; config.update([('beta', 2)])"):
                self.prepare('config = ' + constructor + '\n' + update + '\nconfig.get(')
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.until(lambda: self.edit.completer.isVisible())
                keys = [ast.literal_eval(self.edit.completer.item(i).text())
                        for i in range(self.edit.completer.count())]
                self.assertEqual(set(keys), {'alpha', 'beta'})
                self.assertEqual(len(keys), 2)
                self.edit.completer.setCurrentRow(keys.index('beta'))
                QTest.keyClick(self.edit.completer, Qt.Key_Return)
                self.assertEqual(ast.literal_eval(self.edit.toPlainText().split('get(', 1)[1]), 'beta')

    def test_bracket_object_attribute_updates_and_autoclosed_quote_insertion(self):
        self.window.namespace = {}
        self.window.fuzzy_autocomplete_act.setChecked(False)
        for source, cursor_offset, expected_keys in (
            (
                'class Test():\n    data = {"name": "carlos", "surname": "rico adega"}\nt = Test()\nt.data[]',
                -1,
                {'name', 'surname'},
            ),
            (
                "aconfig = dict(alpha=1)\naconfig.update({'beta': 2})\naconfig[]",
                -1,
                {'alpha', 'beta'},
            ),
            (
                "aconfig = dict(alpha=1)\naconfig |= {'beta': 2}\naconfig[]",
                -1,
                {'alpha', 'beta'},
            ),
        ):
            with self.subTest(source=source):
                self.prepare(source)
                cursor = self.edit.textCursor()
                cursor.setPosition(len(source) + cursor_offset)
                self.edit.setTextCursor(cursor)
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.until(lambda: self.edit.completer.isVisible())
                keys = {ast.literal_eval(self.edit.completer.item(i).text())
                        for i in range(self.edit.completer.count())}
                self.assertEqual(keys, expected_keys)

        # Accepting a completion inside auto-closed quotes must not duplicate the closing quote.
        for source, insert_pos, expected_result in (
            (
                "class Test():\n    data = {'name': 'carlos'}\nt = Test()\nt.data['n']",
                len("class Test():\n    data = {'name': 'carlos'}\nt = Test()\nt.data['n"),
                "class Test():\n    data = {'name': 'carlos'}\nt = Test()\nt.data['name']",
            ),
            (
                "config = {'alpha': 1}\nconfig.get('a', None)",
                len("config = {'alpha': 1}\nconfig.get('a"),
                "config = {'alpha': 1}\nconfig.get('alpha', None)",
            ),
        ):
            with self.subTest(autoclose=source):
                self.window.namespace = {'alpha_unrelated': 1, 'name_unrelated': 2}
                self.prepare(source)
                cursor = self.edit.textCursor()
                cursor.setPosition(insert_pos)
                self.edit.setTextCursor(cursor)
                QTest.keyClick(self.edit, Qt.Key_Space, Qt.ControlModifier)
                self.until(lambda: self.edit.completer.isVisible())
                names = [self.edit.completer.item(i).text()
                         for i in range(self.edit.completer.count())]
                self.assertNotIn('alpha_unrelated', names)
                self.assertNotIn('name_unrelated', names)
                QTest.keyClick(self.edit.completer, Qt.Key_Return)
                self.assertEqual(self.edit.toPlainText(), expected_result)

    def test_filter_cost_does_not_grow_with_document_lines(self):
        for lines in (1000, 5000, 15000):
            self.prepare('x = 123\n' * lines + 'pr')
            self.pump(.05)
            samples = []
            for _ in range(30):
                start = time.perf_counter()
                self.edit._schedule_autocomplete()
                samples.append((time.perf_counter() - start) * 1000)
                self.edit.autocomplete_timer.stop()
            print('FILTER %s %s lines median=%.3fms max=%.3fms' % (
                qt.__binding__, lines, sorted(samples)[15], max(samples)))
            self.assertLess(max(samples), 20)

    def test_executable_accepts_maya_python_and_rejects_store_alias(self):
        mayapy_path = r'C:\maya\bin\mayapy.exe' if os.name == 'nt' else '/opt/maya/bin/mayapy'
        maya_exe = r'C:\maya\bin\maya.exe' if os.name == 'nt' else '/opt/maya/bin/maya'
        maya_prefix = r'C:\maya' if os.name == 'nt' else '/opt/maya'
        with patch.object(sys, 'executable', mayapy_path), \
                patch('multi_script_editor.core.autocomplete_process.os.path.isfile', return_value=True):
            self.assertEqual(AutocompleteProcess._executable(), mayapy_path)

        with patch.object(sys, 'executable', maya_exe), \
                patch.object(sys, 'base_prefix', maya_prefix), \
                patch('multi_script_editor.core.autocomplete_process.shutil.which',
                      return_value=r'C:\WindowsApps\python.exe'), \
                patch('multi_script_editor.core.autocomplete_process.os.path.isfile', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'No Python executable'):
                AutocompleteProcess._executable()

    def prepare(self, text):
        self.edit._cancel_pending_autocomplete()
        self.edit.multi_cursor_manager.clear()
        self.edit.setPlainText(text)
        cursor = self.edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.edit.setTextCursor(cursor)
        self.edit.setFocus()

    def test_real_worker_persists_preserves_items_docs_and_uses_no_threads(self):
        self.window.fuzzy_autocomplete_act.setChecked(False)
        self.window.namespace = {'unserializable': lambda: None}
        threads = {t.ident for t in threading.enumerate()}
        provider = self.window._presenter.autocomplete_provider
        with patch.object(provider, '_get_jedi', side_effect=AssertionError('Jedi ran in UI')):
            QTest.keyClicks(self.edit, 'i')
            self.until(lambda: self.edit.completer.isVisible())
            service = self.window._presenter._autocomplete_process
            pid = service.process.processId()
            self.assertNotEqual(pid, os.getpid())
            self.assertGreater(pid, 0)
            names = [self.edit.completer.item(i).text() for i in range(self.edit.completer.count())]
            self.assertIn('print', names)
            self.assertEqual({t.ident for t in threading.enumerate()}, threads)
            comp = self.edit.completer.item(names.index('print')).data(Qt.UserRole)
            self.assertEqual(comp.get_completion_prefix_length(), 3)
            self.assertEqual(comp.complete, 'nt')
            self.window.show_docstrings_act.setChecked(True)
            self.edit.completer.setCurrentRow(names.index('print'))
            self.edit.completer.onItemChanged(self.edit.completer.currentItem(), None)
            self.until(lambda: bool(comp.docstring()))
            self.assertTrue(self.edit.completer.doc_tooltip.isVisible())
            self.prepare('str.upp')
            QTest.keyClicks(self.edit, 'e')
            self.until(lambda: self.edit.completer.isVisible())
            self.assertEqual(service.process.processId(), pid)
            self.assertIn('upper', [self.edit.completer.item(i).text() for i in range(self.edit.completer.count())])
            self.window.namespace['printer'] = object()
            self.prepare('pr')
            QTest.keyClicks(self.edit, 'i')
            self.until(lambda: any(self.edit.completer.item(i).text() == 'print'
                                  for i in range(self.edit.completer.count())))
            self.assertIn('printer', [self.edit.completer.item(i).text() for i in range(self.edit.completer.count())])
            service.close()
            self.assertEqual(service.process.state(), QProcess.NotRunning)

    def test_real_inflight_completion_is_discarded_after_copy(self):
        self.prepare('\n'.join('v%d = %d' % (i, i) for i in range(3000)) + '\npri')
        self.edit.parseText(force=True)
        service = self.window._presenter._autocomplete_process
        self.until(lambda: service._active is not None)
        responsive = []
        QTimer.singleShot(0, lambda: responsive.append(service._active is not None))
        self.until(lambda: bool(responsive))
        self.assertTrue(responsive[0])
        self.edit.copy()
        self.until(lambda: service._active is None)
        self.assertFalse(self.edit.completer.isVisible())
        self.assertFalse(self.edit.completer.doc_tooltip.isVisible())

    def test_delayed_results_preserve_keyboard_selection_and_insertion(self):
        self.window.namespace = {'printer': object(), 'private': object()}
        self.window.fuzzy_autocomplete_act.setChecked(False)
        self.prepare('pri')
        with patch.object(AutocompleteProcess, 'submit') as submit:
            self.edit.parseText(force=True)
            callback = submit.call_args.args[1]
            completer = self.edit.completer
            QTest.keyClick(self.edit, Qt.Key_Down)
            self.app.setActiveWindow(completer)
            completer.setFocus()
            self.assertTrue(completer.hasFocus())
            self.assertEqual(completer.currentItem().text(), 'private')

            callback([CompletionItem('print', 'nt', 'function', prefix_length=3)])

            self.assertEqual(completer.count(), 3)
            self.assertEqual(completer.currentItem().text(), 'private')
            QTest.keyClick(completer, Qt.Key_Return)
            self.assertEqual(self.edit.toPlainText(), 'private')

    def test_delayed_replies_cannot_reopen_cancelled_popup(self):
        presenter = self.window._presenter
        with patch.object(AutocompleteProcess, 'submit') as submit:
            for action in ('copy', 'cut', 'paste', 'move', 'select', 'multi', 'tab', 'escape', 'change_tab'):
                with self.subTest(action=action):
                    self.prepare('pri')
                    self.edit.parseText(force=True)
                    callback = submit.call_args.args[1]
                    if action in ('copy', 'cut', 'paste'):
                        self.app.clipboard().setText('text')
                        getattr(self.edit, action)()
                    elif action == 'move':
                        QTest.keyClick(self.edit, Qt.Key_Left)
                    elif action == 'select':
                        self.edit.selectAll()
                    elif action == 'multi':
                        cursor = self.edit.textCursor()
                        cursor.setPosition(0)
                        self.edit.multi_cursor_manager.add_cursor_at(cursor)
                    elif action == 'tab':
                        QTest.keyClick(self.edit, Qt.Key_Tab)
                    elif action == 'escape':
                        QTest.keyClick(self.edit, Qt.Key_Escape)
                    elif action == 'change_tab':
                        self.window.tab.addNewTab('Other', '')
                    callback([CompletionItem('print', 'nt', 'function', prefix_length=3)])
                    self.assertFalse(self.edit.completer.isVisible())
                    if action == 'change_tab':
                        self.window.tab.setCurrentIndex(0)
            self.prepare('pri')
            self.edit.parseText(force=True)
            first = submit.call_args.args[1]
            self.edit.parseText(force=True)
            latest = submit.call_args.args[1]
            first([CompletionItem('old', '', 'statement')])
            self.assertFalse(self.edit.completer.isVisible())
            latest([CompletionItem('new', '', 'statement')])
            self.assertEqual(self.edit.completer.item(0).text(), 'new')

    def test_runtime_objects_and_dcc_completers_stay_in_ui(self):
        calls = []

        class Live:
            @property
            def __dict__(self):
                calls.append(threading.get_ident())
                return {'member': 1}

            def __dir__(self):
                calls.append(threading.get_ident())
                return ['member']

        self.window.namespace = {'live': Live()}
        self.prepare('live.me')
        with patch.object(AutocompleteProcess, 'submit') as submit:
            self.edit.parseText(force=True)
            self.assertEqual(self.edit.completer.item(0).text(), 'member')
            self.assertTrue(calls)
            self.assertEqual(set(calls), {threading.get_ident()})
            submit.assert_not_called()
            self.window.namespace['config'] = {'alpha': 1}
            self.prepare("config['al")
            self.edit.parseText(force=True)
            self.assertTrue(any('alpha' in self.edit.completer.item(i).text()
                                for i in range(self.edit.completer.count())))
            submit.assert_not_called()
            def dcc(line, namespace):
                self.assertEqual(threading.get_ident(), calls[0])
                return [('Node', 'de', None)], []
            with patch.dict(managers.contextCompleters, test=dcc), patch.object(managers, 'context', 'test'):
                self.prepare('No')
                self.edit.parseText(force=True)
                self.assertEqual(self.edit.completer.item(0).text(), 'Node')
                submit.assert_not_called()

    def test_queue_keeps_only_latest_request_and_restarts_after_failure(self):
        service = AutocompleteProcess(self.window)
        errors = []
        service.failed.connect(errors.append)
        responses = []
        args = dict(text='pri', line=1, column=3)
        service.submit(args, lambda items: responses.append('old'))
        self.until(lambda: service._active is not None)
        service.submit(args, lambda items: responses.append('discarded'))
        service.submit(args, lambda items: responses.append('latest'))
        self.until(lambda: bool(responses))
        self.assertEqual(responses, ['latest'])
        service.process.kill()
        self.until(lambda: service.process.state() == QProcess.NotRunning)
        self.pump(.1)
        self.assertTrue(errors)
        service.submit(args, lambda items: responses.append('restarted' if items else 'empty'))
        self.until(lambda: len(responses) == 2)
        self.assertEqual(responses[-1], 'restarted')
        service.close()


if __name__ == '__main__':
    unittest.main()
