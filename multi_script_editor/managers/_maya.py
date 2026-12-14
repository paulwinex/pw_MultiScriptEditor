import os
import re

import maya.OpenMayaUI as omui

from maya import cmds, mel
from multi_script_editor.core.dcc_log import DCCLogMenuController
from multi_script_editor.icons import icons
from multi_script_editor.managers._maya_log import MAYA_LOG_LEVELS, MayaLogBridge, capture_mel_output
from multi_script_editor.vendor.Qt.QtCompat import wrapInstance
from multi_script_editor.vendor.Qt.QtCore import QSize, Qt
from multi_script_editor.vendor.Qt.QtGui import QIcon
from multi_script_editor.vendor.Qt.QtWidgets import (
    QAbstractItemView,
    QAction,
    QDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

main = __import__('__main__')
ns = main.__dict__

def getMayaWindow():
    return wrapInstance(int(omui.MQtUtil.mainWindow()), QWidget)


def eval_mel(command):
    """Evaluate a MEL script string inside Maya."""
    return mel.eval(command)

def show(dock=False):
    if dock:
        showDockControl()
    else:
        showWindow()

def showWindow():
    from multi_script_editor import scriptEditor

    editor = scriptEditor.create_editor_instance(parent=getMayaWindow())
    editor.show()


dockName = 'pw_scriptEditorDock'
name = 'pw_scriptEditor'

def clearDoc():
    if hasattr(cmds, 'workspaceControl') and cmds.workspaceControl(dockName, query=True, exists=True):
        cmds.deleteUI(dockName, control=True)
    elif hasattr(cmds, 'dockControl') and cmds.dockControl(dockName, q=1, ex=1):
        cmds.deleteUI(dockName)

def showDockControl():
    if cmds.window(name, q=1, ex=1):
        cmds.deleteUI(name)

    from multi_script_editor import scriptEditor
    clearDoc()
    if hasattr(cmds, 'workspaceControl'):
        control = cmds.workspaceControl(
            dockName,
            label='Multi Script Editor',
            initialWidth=700,
            retain=False,
        )
        control_ptr = omui.MQtUtil.findControl(control)
        if control_ptr is not None:
            container = wrapInstance(int(control_ptr), QWidget)
            layout = container.layout() or QVBoxLayout(container)
            layout.setContentsMargins(0, 0, 0, 0)
            editor = scriptEditor.create_editor_instance(parent=container)
            # Clear the top-level window flag so QMainWindow embeds inside the workspaceControl layout.
            editor.setWindowFlags(Qt.Widget)
            layout.addWidget(editor)
            editor.show()
            return editor
        # Remove the workspaceControl created above before falling back to avoid dockName collision.
        clearDoc()

    editor = scriptEditor.create_editor_instance(parent=getMayaWindow())
    if hasattr(cmds, 'dockControl'):
        cmds.dockControl(
            dockName,
            area='left',
            content=editor.objectName(),
            width=700,
            label='Multi Script Editor',
            allowedArea=['right', 'left'],
        )
    else:
        editor.show()
    return editor


_nodes = None


def _get_node_types():
    global _nodes
    if _nodes is None:
        _nodes = cmds.allNodeTypes()
    return _nodes


def completer(line, ns):
    # create node
    p = r"createNode\(['\"](\w*)$"
    m = re.search(p, line)
    if m:
        name = m.group(1)
        if name:
            node_types = _get_node_types()
            auto = [x for x in node_types if x.lower().startswith(name.lower())]
            prefix_len = len(name)
            return [(x, x[prefix_len:], True) for x in auto], None
    # exists nodes
    p = r"PyNode\(['\"](\w*)$"
    m = re.search(p, line)
    if m:
        name = m.group(1)
        existsNodes = sorted(cmds.ls())
        prefix_len = len(name)
        if name:
            auto = [x for x in existsNodes if x.lower().startswith(name.lower())]
            return [(x, x[prefix_len:], True) for x in auto], None
        else:
            return [(x, x, True) for x in existsNodes], None
    return None, None

# drop event

def wrapDroppedText(namespace, text, event):
    if event.keyboardModifiers() == Qt.AltModifier:
        # pymel with namespace
        for k, m in namespace.items():
            if hasattr(m, '__name__'):
                if m.__name__ == 'pymel.core' and not k == 'm':
                    syntax = []
                    for node in text.split():
                        if namespace[k].objExists(node):
                            syntax.append(k+'.PyNode("%s")' % node)
                        else:
                            syntax.append(node)
                    return '\n'.join(syntax)
        # pymel no namespace
        if 'PyNode' in namespace.keys():
            syntax = []
            for node in text.split():
                if namespace['objExists'](node):
                    syntax.append('PyNode("%s")' % node)
                else:
                    syntax.append(node)
            return '\n'.join(syntax)

        # cmds with namespace
        for k, m in namespace.items():
            if hasattr(m, '__name__'):
                if m.__name__ == 'maya.cmds' and not k == 'm':
                    syntax = []
                    for node in text.split():
                        if namespace[k].objExists(node):
                            syntax.append('"%s"' % node)
                        else:
                            syntax.append(node)
                    return '\n'.join(syntax)
        # cmds without namespace
        if 'about' in namespace.keys():
            try:
                syntax = []
                for node in text.split():
                    if namespace['objExists'](node):
                        syntax.append('"%s"' % node)
                    else:
                        syntax.append(node)
                return '\n'.join(syntax)
            except Exception:
                pass
    return text

def contextMenu(parent):
    m = mayaMenuClass(parent)
    return m

class mayaMenuClass(QMenu):
    dcc_log_label = 'Maya Log'

    def __init__(self, parent):
        super(mayaMenuClass, self).__init__('Maya', parent)
        self.par = parent
        self._log_bridge = None
        self.setTearOffEnabled(1)
        self.setWindowTitle('MSE %s Maya' % self.par.ver)
        self.new_mel_tab_act = QAction(
            QIcon(icons.get('maya_color', icons['maya'])),
            'New MEL Tab',
            parent,
            triggered=self.createNewMelTab,
        )
        self.new_mel_tab_act.setStatusTip("Create a new tab configured for Maya MEL execution")
        self.addAction(self.new_mel_tab_act)
        self.addSeparator()

        a = QAction('Save to shelf', parent, triggered=self.saveToShelfDialog)
        a.setStatusTip("Save the current script to a Maya shelf button")
        self.addAction(a)

        self._log_controller = DCCLogMenuController(
            self,
            self.par,
            title='Maya Output Log',
            capture_label='Show Maya output',
            levels_spec=MAYA_LOG_LEVELS,
            echo_label='Echo all commands (Maya)',
            echo_tip='Toggle Maya global Echo All Commands state (cmds.commandEcho)',
        )
        self.maya_log_menu = self._log_controller.menu
        self.dcc_log_menu = self._log_controller.menu
        self.capture_maya_log_act = self._log_controller.capture_act
        self.echo_all_commands_act = self._log_controller.echo_all_act
        self.show_all_logs_act = self._log_controller.show_all_act
        self.warnings_errors_logs_act = self._log_controller.warnings_errors_act
        self.errors_only_logs_act = self._log_controller.errors_only_act
        self.log_level_actions = self._log_controller.level_actions
        self.addMenu(self.maya_log_menu)

    def create_log_bridge(self, output_getter):
        """Create, start background capture, and attach a MayaLogBridge for the parent editor."""
        bridge = MayaLogBridge(output_getter, parent=self.par)
        bridge.start_capture()
        self.attach_log_bridge(bridge)
        return bridge

    def attach_log_bridge(self, bridge):
        """Connect menu actions to a MayaLogBridge instance."""
        self._log_bridge = bridge
        self._log_controller.attach_bridge(bridge)

    def sync_from_bridge(self, *_args):
        self._log_controller.sync_from_bridge(*_args)

    def createNewMelTab(self):
        if hasattr(self.par, 'tab') and hasattr(self.par.tab, 'addNewMelTab'):
            self.par.tab.addNewMelTab()

    def saveToShelfDialog(self):
        self.dial = saveToShelfClass(self.par)
        self.dial.show()


class mayaIconsClass(QListWidget):
    def __init__(self, parent, auto_load=True):
        super(mayaIconsClass, self).__init__()
        self.par = parent
        self._loaded = False
        self.setWindowFlags(Qt.Tool)
        self.setViewMode(QListView.IconMode)
        self.setIconSize(QSize(32,32))
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        if auto_load:
            self.ensureLoaded()

    def ensureLoaded(self):
        """Populate the icon list once on demand."""
        if self._loaded:
            return
        self._loaded = True
        self.fillIcons()

    def fillIcons(self):
        self._loaded = True
        res, files = self.getIcons()
        self.par.out.showMessage( "%s icons found" % len(res+files))
        for ico in sorted(res):
            item = QListWidgetItem(self)
            item.setIcon(QIcon(':/'+ico))
            item.setData(Qt.UserRole, ':/'+ico)
            item.setToolTip(ico)
            self.addItem(item)
        for f in sorted(files, key=lambda x: os.path.splitext(x)[0]):
            item = QListWidgetItem(self)
            item.setIcon(QIcon(f))
            item.setData(Qt.UserRole, f)
            item.setToolTip(f)
            self.addItem(item)


    def getIcons(self):
        res = [
            x
            for x in (cmds.resourceManager(nameFilter="*") or [])
            if os.path.splitext(x)[1] in ['.png', '.svg']
        ]
        files = []
        for env in 'XBMLANGPATH', 'MAYA_FILE_ICON_PATH':
            if os.getenv(env):
                paths = os.getenv(env).split(os.pathsep)
                for p in paths:
                    files += self.findInPath(p)
        return res, files

    def findInPath(self, path):
        result = []
        for path, dirs, files in os.walk(path):
            for f in files:
                if os.path.splitext(f)[1] in ['.png', '.svg'] :
                    result.append(os.path.join(path, f).replace('\\','/'))
        return result

    def print_name(self, item):
        print(item.data(Qt.UserRole))

class saveToShelfClass(QDialog):
    def __init__(self, parent):
        super(saveToShelfClass, self).__init__(parent)
        self.par = parent
        self.setWindowFlags(Qt.Tool)
        self.setObjectName('maya_create_shelfButton')
        self.setWindowTitle('Save script to shelf')
        self.verticalLayout = QVBoxLayout(self)
        self.gridLayout = QGridLayout()
        self.label = QLabel('Label')
        self.gridLayout.addWidget(self.label, 0, 0, 1, 1)
        self.lineEdit = QLineEdit(self)
        self.gridLayout.addWidget(self.lineEdit, 0, 1, 1, 1)
        self.verticalLayout.addLayout(self.gridLayout)

        self.iconButton = QPushButton('Choose icon...', self)
        self.iconButton.setStatusTip('Show Maya icons to choose a shelf button icon')
        self.iconButton.clicked.connect(self.toggleIconPicker)
        self.verticalLayout.addWidget(self.iconButton)

        self.listWidget = mayaIconsClass(parent, auto_load=False)
        self.listWidget.hide()
        self.listWidget.itemClicked.connect(self._onIconSelected)
        self.verticalLayout.addWidget(self.listWidget)

        self.pushButton = QPushButton('Save to shelf')
        self.pushButton.setStatusTip('Create a Maya shelf button from the current script')
        self.verticalLayout.addWidget(self.pushButton)

        self.pushButton.clicked.connect(self.createButton)

        self.resize(360, 0)
        self.adjustSize()
        self._centerOnParent()

    def _centerOnParent(self):
        if self.par is None:
            return
        parent_center = self.par.mapToGlobal(self.par.rect().center())
        geo = self.frameGeometry()
        geo.moveCenter(parent_center)
        self.move(geo.topLeft())

    def toggleIconPicker(self):
        """Lazily load and toggle visibility of the Maya icon picker."""
        if not self.listWidget.isHidden():
            self.listWidget.hide()
            self.iconButton.setText('Choose icon...')
            self.resize(360, 0)
            self.adjustSize()
        else:
            self.listWidget.ensureLoaded()
            self.listWidget.show()
            self.iconButton.setText('Hide icons')
            self.resize(450, 400)

    def _onIconSelected(self, item):
        self.iconButton.setIcon(item.icon())

    def createButton(self):
        topShelf = mel.eval('$nul = $gShelfTopLevel')
        currentShelf = cmds.tabLayout(topShelf, q=1, st=1)

        current_widget = self.par.tab.currentWidget() if hasattr(self.par, 'tab') else None
        is_mel = False
        if current_widget is not None:
            if hasattr(current_widget, 'is_mel') and callable(current_widget.is_mel):
                is_mel = current_widget.is_mel() is True
            else:
                file_path = getattr(current_widget, 'file_path', None)
                is_mel = bool(file_path and os.path.splitext(file_path)[1].lower() == '.mel')

        label = self.lineEdit.text()
        sel = self.listWidget.selectedItems()
        if sel:
            icon = sel[0].data(Qt.UserRole)
        else:
            icon = 'commandButton.png' if is_mel else 'pythonFamily.png'
        command = self.par.tab.getCurrentText()
        cmds.shelfButton (
            parent=currentShelf,
            command=command,
            sourceType="mel" if is_mel else "python",
            label=label,
            imageOverlayLabel=label,
            image1=icon,
            style=cmds.shelfLayout(currentShelf, query=1, style=1),
            width=cmds.shelfLayout(currentShelf,query=1, cellWidth=1),
            height=cmds.shelfLayout(currentShelf, query=1, cellHeight=1)
            )
        self.accept()
        self.close()
