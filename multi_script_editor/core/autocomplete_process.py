"""One persistent worker driven by Qt process events, without worker threads."""

import json
import os
import shutil
import sys

from multi_script_editor.vendor.Qt.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from multi_script_editor.core.autocomplete_provider import CompletionItem


class AutocompleteProcess(QObject):
    failed = Signal(str)

    def __init__(self, parent):
        super(AutocompleteProcess, self).__init__(parent)
        self.process = QProcess(self)
        self.process.started.connect(self._dispatch)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self._read_errors)
        self.process.errorOccurred.connect(self._process_error)
        self.process.finished.connect(self._finished)
        self._buffer = b''
        self._serial = 0
        self._active = None
        self._pending = None
        self._documentation = None
        self._closing = False
        self._stderr = ''
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(lambda: self._fail('Autocomplete worker timed out'))
        parent.destroyed.connect(self.close)

    @staticmethod
    def _executable():
        if (os.path.basename(sys.executable).lower().startswith(('python', 'pypy', 'mayapy'))
                and os.path.isfile(sys.executable)):
            return sys.executable
        for candidate in (
            os.path.join(sys.base_prefix, 'python.exe'),
            os.path.join(sys.base_prefix, 'bin', 'python3'),
            shutil.which('python3'), shutil.which('python'),
        ):
            if (candidate and os.path.isfile(candidate)
                    and 'windowsapps' not in os.path.normcase(candidate)):
                return candidate
        raise RuntimeError('No Python executable available for static autocomplete')

    def submit(self, arguments, callback):
        self.cancel()
        self._serial += 1
        ticket = self._serial

        def completed(result):
            items = []
            for index, data in enumerate(result or []):
                item = CompletionItem(**data)
                item.request_docstring = (
                    lambda ready, i=index, comp=item:
                    self._request_docstring(ticket, i, comp, ready)
                )
                items.append(item)
            callback(items)

        # Analysis paths are data, never the worker's interpreter search path.
        search_paths = [os.path.abspath(path) for path in sys.path if isinstance(path, str)]
        search_paths.extend(os.path.abspath(path) for path in
                            os.environ.get('PYTHONPATH', '').split(os.pathsep) if path)
        arguments = dict(arguments, search_paths=search_paths)
        self._pending = (dict(id=ticket, kind='complete', arguments=arguments), completed)
        self._closing = False
        if self.process.state() == QProcess.NotRunning:
            try:
                executable = self._executable()
            except RuntimeError as error:
                self._fail(str(error))
                return
            self._buffer = b''
            self._stderr = ''
            environment = QProcessEnvironment.systemEnvironment()
            environment.insert('PYTHONIOENCODING', 'utf-8')
            # Do not leak Maya's host Python paths into the standalone worker.
            environment.remove('PYTHONPATH')
            environment.remove('PYTHONHOME')
            self.process.setProcessEnvironment(environment)
            self.process.start(executable, ['-u', '-B', os.path.join(
                os.path.dirname(__file__), 'autocomplete_worker.py')])
        else:
            self._dispatch()

    def _request_docstring(self, ticket, index, item, ready):
        if getattr(item, '_doc_loaded', False) or getattr(item, '_doc_requested', False):
            return
        if ticket != self._serial or self.process.state() != QProcess.Running:
            return
        if self._documentation is not None:
            self._documentation[1](None)
        item._doc_requested = True

        def completed(result):
            item._doc_requested = False
            if result is not None:
                item._docstring = result
                item._doc_loaded = True
                ready()

        self._documentation = (
            dict(id=ticket, kind='doc', completion_id=ticket, index=index), completed)
        self._dispatch()

    def _dispatch(self):
        if self._active is not None or self.process.state() != QProcess.Running:
            return
        if self._pending is not None:
            self._active, self._pending = self._pending, None
        elif self._documentation is not None:
            self._active, self._documentation = self._documentation, None
        else:
            return
        self.process.write((json.dumps(self._active[0], ensure_ascii=True) + '\n').encode('utf-8'))
        self._timeout.start(30000)

    def _read(self):
        self._buffer += bytes(self.process.readAllStandardOutput())
        while b'\n' in self._buffer:
            line, self._buffer = self._buffer.split(b'\n', 1)
            try:
                response = json.loads(line.decode('utf-8'))
                if self._active is None or response['id'] != self._active[0]['id']:
                    raise ValueError('Unexpected autocomplete response')
                job, self._active = self._active, None
                self._timeout.stop()
                if 'error' in response:
                    self.failed.emit(response['error'])
                if job[1] is not None:
                    job[1](response.get('result'))
                self._dispatch()
            except (ValueError, KeyError, TypeError) as error:
                self._fail(str(error))
                return

    def cancel(self):
        self._serial += 1
        self._pending = None
        self._documentation = None
        if self._active is not None:
            self._active = (self._active[0], None)

    def _read_errors(self):
        self._stderr = (self._stderr + bytes(self.process.readAllStandardError()).decode(
            'utf-8', errors='replace'))[-2000:]

    def _process_error(self, error):
        if not self._closing:
            self._fail(self.process.errorString())

    def _finished(self, *args):
        if not self._closing:
            self._fail(self._stderr or 'Autocomplete worker exited')

    def _fail(self, message):
        jobs = (self._active, self._pending)
        self.close()
        self.failed.emit(message)
        for job in jobs:
            if job is not None and job[1] is not None:
                job[1](None)

    def close(self, *args):
        self._closing = True
        self.cancel()
        self._active = None
        self._timeout.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(500):
                self.process.kill()
                self.process.waitForFinished(500)
