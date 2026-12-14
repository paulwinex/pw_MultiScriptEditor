import re

import hou

from multi_script_editor import managers
from multi_script_editor.vendor.Qt.QtCore import Qt
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QMenu

from multi_script_editor import scriptEditor

_houdini_window = None

def getMainWindow():
    return hou.qt.mainWindow()

def show(*args, **kwargs):
    global _houdini_window

    if _houdini_window is None:
        parent = getMainWindow()
        editor = scriptEditor.create_editor_instance(parent)

        if managers._s == "l":
            editor.setParent(parent, Qt.Dialog)

        _houdini_window = editor
    else:
        editor = _houdini_window

    editor.show()
    return editor


###################### CONTEXT FUNCTIONS

def get_all_definitions():
    names = set()
    for category in hou.nodeTypeCategories().values():
        names.update(category.nodeTypes().keys())
    return list(names)


roots = ['obj', 'stage', 'mat', 'ch', 'vex', 'img', 'cop', 'tasks', 'out']
_nodes = None


def _get_node_types():
    global _nodes
    if _nodes is None:
        _nodes = get_all_definitions()
    return _nodes


def _get_root_contexts():
    root_node = hou.node('/')
    if root_node is not None:
        children = [child.name() for child in root_node.children()]
        if children:
            return children
    return roots


def completer(line, ns):
    # node types
    func = ['createNode', 'createInputNode', 'createOutputNode']
    for f in func:
        p = r"\.%s\(.*['\"](\w*)$" % f
        m = re.search(p, line)
        if m:
            name = m.group(1)
            node_types = _get_node_types()
            if name:
                auto = [x for x in node_types if x.lower().startswith(name.lower())]
            else:
                auto = node_types
            prefix_len = len(name)
            return [(x, x[prefix_len:], True) for x in auto], None
    # absolute path
    p = r"(?<=['\"]{1})(/[\w/]*)$"
    m = re.search(p, line)
    if m:
        name = m.group(0)
        auto, add = getChildrenFromPath(name)
        if auto or add:
            return auto, add
    return None, None

def getChildrenFromPath(path):
    sp = path.rsplit('/', 1)
    if not sp[0]: # rootOnly
        root_contexts = _get_root_contexts()
        if sp[1]:
            nodes = [(x, x[len(sp[1]):], None) for x in root_contexts if x.startswith(sp[1])]
            return nodes, None
        else:
            nodes = [(x, x, None) for x in root_contexts]
            return nodes, None
    # add parms
    else:
        node = hou.node(sp[0][1:])
        if node:
            nd = list(set([x.name() for x in node.children()]))
            nodes = [(x, x[len(sp[1]):], None) for x in sorted(nd) if x.startswith(sp[1])]
            ch = list(set([x.name() for x in node.parms()] + [x.name() for x in node.parmTuples()]))
            channels = [(x, x[len(sp[1]):], None) for x in sorted(ch) if x.startswith(sp[1])]
            return nodes, channels
    return None, None

def contextMenu(parent):
    m = houdiniMenuClass(parent)
    return m

class houdiniMenuClass(QMenu):
    def __init__(self, parent):
        super(houdiniMenuClass, self).__init__('Houdini', parent)
        self.par = parent
        self.setTearOffEnabled(1)
        self.setWindowTitle('MSE %s Houdini' % getattr(self.par, 'ver', ''))
        act_read = QAction('Read From Node', parent, triggered=self.readFromNode)
        act_read.setStatusTip("Read code from the selected Houdini node")
        self.addAction(act_read)

        act_save = QAction('Save To Node', parent, triggered=self.saveToNode)
        act_save.setStatusTip("Save the current script to the selected Houdini node")
        self.addAction(act_save)

        self.addSeparator()

        act_read_session = QAction('Read from hou.session Source', parent, triggered=self.readFromSession)
        act_read_session.setStatusTip("Read code from hou.session module source")
        self.addAction(act_read_session)

        act_save_session = QAction('Save to hou.session', parent, triggered=self.saveToSession)
        act_save_session.setStatusTip("Save the current script to hou.session module source")
        self.addAction(act_save_session)



    def readFromNode(self):
        sel = hou.selectedNodes()
        if sel:
            res = self.getSectionsFromNode(sel[0])
            if not res:
                hou.ui.displayMessage('Sections not found')
                return
            keys = list(res.keys())
            s = hou.ui.selectFromList(keys, exclusive=1)
            if s:
                source = res[keys[s[0]]]
                text = '#Empty'
                if isinstance(source, hou.Parm):
                    text = source.eval()
                elif isinstance(source, hou.HDASection):
                    text = source.contents()
                self.par.tab.addNewTab(sel[0].name()+'|'+source.name(), text)
        else:
            hou.ui.displayMessage('Select One Node')

    def saveToNode(self):
        sel = hou.selectedNodes()
        if sel:
            res = self.getSectionsFromNode(sel[0])
            if res:
                text = self.par.tab.getCurrentText()
                curr = self.par.tab.currentTabName()
                section = curr.split('|')[-1]
                keys = list(res.keys())
                if section in keys:
                    d = (keys.index(section),)
                elif section == 'python' and 'PythonSOP' in keys:
                    d = (keys.index('PythonSOP'),)
                else:
                    d = ()
                s = hou.ui.selectFromList(keys,  default_choices=d,exclusive=1)
                if s:
                    source = res[keys[s[0]]]
                    if isinstance(source, hou.Parm):
                        source.set(text)
                    elif isinstance(source, hou.HDASection):
                        source.setContents(text.strip())
            else:
                hou.ui.displayMessage('Sections not found')
                return
        else:
            hou.ui.displayMessage('Select One Node')

    def getSectionsFromNode(self, node):
        default = ['Help', 'TypePropertiesOptions', 'ExtraFileOptions',  'Tools.shelf', 'InternalFileOptions', 'Contents.gz', 'CreateScript', 'DialogScript']
        res = {}
        Def = node.type().definition()
        if Def:
            sections = Def.sections()
            for s in sections:
                if sections[s].name() not in default:
                    res[s] = sections[s]
        pySop = hou.parm(node.path() + '/python')
        if pySop:
            res['PythonSOP'] = pySop
        return res

    def readFromSession(self):
        source = hou.sessionModuleSource()
        self.par.tab.addNewTab('hou.session', source)

    def saveToSession(self):
        text = self.par.tab.getCurrentText()
        hou.setSessionModuleSource(text)



def wrapDroppedText(namespace, text, event):
    if event.keyboardModifiers() == Qt.AltModifier:
        syntax = []
        #node
        for node_parm in text.split(','):
            node = hou.node(node_parm)
            if node:
                syntax.append('hou.node("%s")' % node_parm)

        #parmTuple
        spl = text.split(',')
        if len(list(set([x[:-1] for x in spl]))) == 1:
            parmTuple = hou.parmTuple(spl[0][:-1])
            if parmTuple:
                syntax.append('hou.parmTuple("%s")' % spl[0][:-1])
        # parm
        if not syntax:
            for node_parm in text.split(','):
                parm = hou.parm(node_parm)
                if parm:
                    syntax.append('hou.parm("%s")' % node_parm)
        if syntax:
            return '\n'.join(syntax)

    return text
