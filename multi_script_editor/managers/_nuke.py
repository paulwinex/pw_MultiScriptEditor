import re

main = __import__('__main__')
ns = main.__dict__
exec('import nuke', ns)
exec('import nukescripts', ns)
nuke = ns['nuke']
import nukescripts

nuke_nodes = dir(nuke.nodes)

from multi_script_editor.core.dcc_log import DCCLogMenuController
from multi_script_editor.managers._nuke_log import NUKE_LOG_LEVELS, NukeLogBridge
from multi_script_editor.vendor.Qt import QtCompat
from multi_script_editor.vendor.Qt.QtCore import QEvent, QTimer, Qt
from multi_script_editor.vendor.Qt.QtWidgets import (
    QAbstractItemView,
    QAction,
    QApplication,
    QDialog,
    QFrame,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from multi_script_editor import managers, scriptEditor

def getMainWindow():
    app = QApplication.instance()
    if app is None:
        return None
    for widget in app.topLevelWidgets():
        if widget.inherits('Foundry::UI::DockMainWindow'):
            return widget

_nuke_window = None

_NUKE_PANEL_STOP_CLASSES = ('Dock', 'MainWindow', 'TabWidget', 'Splitter')


def _clear_layout_margins(layout):
    """Zero margins and spacing on a layout and its direct child sub-layouts."""
    if layout is None:
        return
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None:
            continue
        sub_layout = item.layout()
        if sub_layout is not None:
            _clear_layout_margins(sub_layout)


def clear_nuke_panel_margins(widget, max_depth=8):
    """Strip outer margins/frames from Nuke's intermediate panel wrappers."""
    if widget is None:
        return
    parent = widget.parentWidget()
    depth = 0
    while parent is not None and depth < max_depth:
        if parent.isWindow() or isinstance(
            parent,
            (QStackedWidget, QTabWidget, QSplitter, QMainWindow),
        ):
            break
        class_name = parent.metaObject().className()
        if any(token in class_name for token in _NUKE_PANEL_STOP_CLASSES):
            break

        parent.setContentsMargins(0, 0, 0, 0)
        if isinstance(parent, QFrame):
            parent.setFrameShape(QFrame.NoFrame)
        if isinstance(parent, QScrollArea):
            if hasattr(parent, 'setViewportMargins'):
                parent.setViewportMargins(0, 0, 0, 0)
            viewport = parent.viewport()
            if viewport is not None:
                viewport.setContentsMargins(0, 0, 0, 0)
        if parent.layout() is not None:
            _clear_layout_margins(parent.layout())

        margins = parent.contentsMargins()
        if (
            margins.left()
            or margins.top()
            or margins.right()
            or margins.bottom()
        ) and not parent.styleSheet().strip():
            parent.setStyleSheet('margin: 0px; padding: 0px; border: none;')

        parent = parent.parentWidget()
        depth += 1


class NukeScriptEditorPanel(QWidget):
    """Zero-margin wrapper widget registered with Nuke's panel system."""

    def __init__(self, parent=None):
        super(NukeScriptEditorPanel, self).__init__(parent)
        self.setObjectName('pw_nukeScriptEditorPanel')
        self.setContentsMargins(0, 0, 0, 0)
        self.setStyleSheet(
            'QWidget#pw_nukeScriptEditorPanel '
            '{ margin: 0px; padding: 0px; border: none; }'
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.editor = scriptEditor.create_editor_instance(parent=self, embedded=True)
        self.editor.setWindowFlags(Qt.Widget)
        if self.editor.statusBar() is not None:
            self.editor.statusBar().setSizeGripEnabled(False)
        layout.addWidget(self.editor)

    def _sync_panel_margins(self):
        clear_nuke_panel_margins(self)

    def showEvent(self, event):
        super(NukeScriptEditorPanel, self).showEvent(event)
        self._sync_panel_margins()
        QTimer.singleShot(0, self._sync_panel_margins)

    def changeEvent(self, event):
        super(NukeScriptEditorPanel, self).changeEvent(event)
        if event.type() in (QEvent.ParentChange, QEvent.Polish):
            self._sync_panel_margins()
            QTimer.singleShot(0, self._sync_panel_margins)

    def closeEvent(self, event):
        if getattr(self, 'editor', None) is not None:
            if not self.editor.close():
                event.ignore()
                return
        super(NukeScriptEditorPanel, self).closeEvent(event)


def show(panel=False):
    if panel:
        nukescripts.panels.registerWidgetAsPanel(
            "multi_script_editor.managers._nuke.NukeScriptEditorPanel",
            "Multi Script Editor",
            "pw_multi_script_editor",
        )
    else:
        return showWindow()


def showWindow():
    global _nuke_window
    if _nuke_window is not None:
        try:
            if not getattr(_nuke_window, '_session_shutdown_saved', False):
                _nuke_window.show()
                _nuke_window.raise_()
                _nuke_window.activateWindow()
                return _nuke_window
        except RuntimeError:
            pass
    se = scriptEditor.create_editor_instance(getMainWindow())
    if managers._s == 'l':
        flags = QtCompat.enumValue(se.windowFlags())
        mask = QtCompat.enumValue(Qt.WindowType_Mask)
        dialog_flag = QtCompat.enumValue(Qt.Dialog)
        se.setWindowFlags(Qt.WindowFlags((flags & ~mask) | dialog_flag))
    se.setAttribute(Qt.WA_DeleteOnClose, True)
    _nuke_window = se
    se.show()
    return se


############ COMPLETER

def completer(line, ns):
    # node types
    p1 = r"nuke\.createNode\(\w*['\"](\w*)$"
    m = re.search(p1, line)
    if m:
        name = m.group(1)
        prefix_len = len(name)
        if name:
            auto = [x for x in nuke_nodes if x.lower().startswith(name.lower())]
        else:
            auto = nuke_nodes
        return [(x, x[prefix_len:], True) for x in auto], None

    funcs = ['allNodes', 'selectedNodes']
    for f in funcs:
        p2 = r"nuke\." + f + r"\(\w*(filter=)*['\"]{1}(\w*)$"
        m = re.search(p2, line)
        if m:
            name = m.group(2)
            prefix_len = len(name)
            if name:
                auto = [x for x in nuke_nodes if x.lower().startswith(name.lower())]
            else:
                auto = nuke_nodes
            return [(x, x[prefix_len:], True) for x in auto], None

    # exists nodes
    p3 = r"nuke\.toNode\(\w*['\"](\w*)$"
    m = re.search(p3, line)
    if m:
        name = m.group(1)
        nodes = [x.name() for x in nuke.allNodes()] + ['preferences', 'root']
        if name:
            result = [x for x in nodes if x.lower().startswith(name.lower())]
        else:
            result = nodes
        prefix_len = len(name)
        return [(x, x[prefix_len:], True) for x in result], None
    # node knobs
    p4 = r"(\w+)\[['\"]{1}(\w*)$"
    m = re.search(p4, line)
    if m:
        node = m.group(1)
        name = m.group(2)

        if node in ns:
            if hasattr(ns[node], 'allKnobs'):
                names = [x.name() for x in ns[node].allKnobs()]
                if name:
                    result = [x for x in names if x.lower().startswith(name.lower())]
                else:
                    result = names
                prefix_len = len(name)
                return [(x, x[prefix_len:], True) for x in result if x], None
    return None, None

################  CONTEXT MENU

def contextMenu(parent):
    m = nukeContextMenu(parent)
    return m

class nukeContextMenu(QMenu):
    dcc_log_label = 'Nuke Log'

    def __init__(self, parent):
        super(nukeContextMenu, self).__init__('Nuke', parent)
        self.par = parent
        self._log_bridge = None
        self.setTearOffEnabled(1)
        self.setWindowTitle('MSE %s Nuke' % self.par.ver)
        act_read = QAction('Read PyScript Knob', parent, triggered=self.readPyScriptKnob)
        act_read.setStatusTip("Read python script from a node's PyScript knob")
        self.addAction(act_read)

        act_save = QAction('Save To PyScript Knob', parent, triggered=self.saveToKnob)
        act_save.setStatusTip("Save the current script to a node's PyScript knob")
        self.addAction(act_save)

        self.addSeparator()

        act_selected = QAction('From Selected', parent, triggered=self.nodeToCode)
        act_selected.setStatusTip("Generate code to get the selected node")
        self.addAction(act_selected)

        act_clipboard = QAction('From Clipboard', parent, triggered=self.nodesFromClipboard)
        act_clipboard.setStatusTip("Generate node code from clipboard contents")
        self.addAction(act_clipboard)

        self.addSeparator()
        self._log_controller = DCCLogMenuController(
            self,
            self.par,
            title='Nuke Output Log',
            capture_label='Show Nuke output',
            levels_spec=NUKE_LOG_LEVELS,
            echo_label='Echo all commands (Nuke)',
            echo_tip='Toggle Nuke Preferences echoPythonCommands state',
        )
        self.dcc_log_menu = self._log_controller.menu
        self.addMenu(self.dcc_log_menu)

    def create_log_bridge(self, output_getter):
        """Create, start background capture, and attach a NukeLogBridge for the parent editor."""
        bridge = NukeLogBridge(output_getter, parent=self.par)
        bridge.start_capture()
        self._log_bridge = bridge
        self._log_controller.attach_bridge(bridge)
        return bridge

    def sync_from_bridge(self, *_args):
        self._log_controller.sync_from_bridge(*_args)

    def nodeToCode(self):
        nodes = nuke.selectedNodes()
        names = [x.name() for x in nodes]
        result = '\n'.join(["nuke.toNode('%s')" % x for x in names])
        self.par.insertText(result)

    def getPyKnob(self, title):
        s = nuke.selectedNodes()
        if s:
            s = s[0]
            pyKnobs = [x for x in s.knobs().values() if x.Class() in ['PyScript_Knob','PythonCustomKnob']]
            if pyKnobs:
                result = {}
                for k in pyKnobs:
                    result[k.name()] = k
                if result:
                    curr = self.par.tab.currentTabName()
                    selected = curr.split('|')[-1].strip()
                    dial = selectDialog(result.keys(), title, selected, parent=self.par)
                    accepted = dial.exec() if hasattr(dial, 'exec') else dial.exec_()
                    if accepted:
                        current_item = dial.list.currentItem()
                        if current_item is not None:
                            name = current_item.text()
                            knob = result[name]
                            return knob
            else:
                nuke.message('Python Knobs not found')
        else:
            nuke.message('Select one node')

    def readPyScriptKnob(self):
        knob = self.getPyKnob('Select Python Knob to Read')
        if knob:
            text = knob.value()
            self.par.tab.addNewTab(knob.node().name()+' | '+knob.name(), text)

    def saveToKnob(self):
        knob = self.getPyKnob('Select Python Knob to Save')
        if knob:
            text = self.par.tab.getCurrentText()
            knob.setValue(text)

    def nodesFromClipboard(self):
        text = QApplication.clipboard().text()
        nodes = []
        if text:
            for line in text.splitlines():
                match = re.search(r'(?:^|\s)name\s+(\w+)\s*$', line)
                if match:
                    nodes.append(match.group(1))
        for n in nodes:
            self.par.tab.addToCurrent('nuke.toNode("%s")\n' % n)

class selectDialog(QDialog):
    def __init__(self, items, title, sel=None, parent=None):
        super(selectDialog, self).__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.Tool)
        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.itemDoubleClicked.connect(self.accept)
        self.ly = QVBoxLayout(self)
        self.setLayout(self.ly)
        self.ly.addWidget(self.list)
        self.btn = QPushButton('Select')
        self.btn.setStatusTip('Select the highlighted Python knob')
        self.ly.addWidget(self.btn)
        self.btn.clicked.connect(self.accept)
        selected = None
        for i in items:
            item = QListWidgetItem(i)
            item.setData(Qt.UserRole, i)
            self.list.addItem(item)
            if i == sel:
                selected = item
        if selected:
            self.list.setCurrentIndex(self.list.indexFromItem(selected))
        elif self.list.count() > 0:
            self.list.setCurrentRow(0)



    def closeEvent(self, *args, **kwargs):
        self.reject()
        super(selectDialog, self).closeEvent( *args, **kwargs)
