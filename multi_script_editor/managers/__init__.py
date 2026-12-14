import os
import platform
import re
import sys

main = __import__('__main__')

#######  COMPLETERS  ##############################################

# NUKE
def nukeCompleter(*args):
    from . import _nuke
    return _nuke.completer(*args)

def getNukeContextMenu(*args):
    from . import _nuke
    return _nuke.contextMenu(*args)
###################################################################

# HOUDINI
def houdiniCompleter(*args):
    from . import _houdini
    return _houdini.completer(*args)
def getHoudiniContextMenu(*args):
    from . import _houdini
    return _houdini.contextMenu(*args)
def houdiniDropEvent(*args):
    from . import _houdini
    return _houdini.wrapDroppedText(*args)
###################################################################

# MAYA
def mayaCompleter(*args):
    from . import _maya
    return _maya.completer(*args)

def mayaDropEvent(*args):
    from . import _maya
    return _maya.wrapDroppedText(*args)
def getMayaContextMenu(*args):
    from . import _maya
    return _maya.contextMenu(*args)
###################################################################


contextCompleters = dict(
    nuke=nukeCompleter,
    hou=houdiniCompleter,
    maya=mayaCompleter
)

contextMenus = dict(
    hou=getHoudiniContextMenu,
    nuke=getNukeContextMenu,
    maya=getMayaContextMenu
)

dropEvents = dict(
    maya=mayaDropEvent,
    hou=houdiniDropEvent
)

autoImport = dict(
    hou='import hou\n',
    nuke='import nuke\n',
    blender='import bpy\n'
)
context = None


exec_name = os.path.basename(sys.executable).lower()

if 'hou' in main.__dict__ or 'houdini' in exec_name or 'hindie' in exec_name or 'hython' in exec_name:
    context = 'hou'
    from . import _houdini
elif 'cmds' in main.__dict__ or 'maya' in exec_name:
    context = 'maya'
    from . import _maya
elif 'nuke' in main.__dict__ or 'nuke' in exec_name:
    context = 'nuke'
    from . import _nuke
elif 'bpy' in sys.modules or 'blender' in exec_name:
    context = 'blender'
    from . import _blender as _blender




_s = {
    'windows': 'w',
    'darwin': 'x',
}.get(platform.system().lower(), 'l')


def get_dcc_folder_name(dcc_context=None):
    """Return the unified settings subfolder name for the given or active DCC."""
    active = context if dcc_context is None else dcc_context
    if active in ('maya', 'hou', 'nuke', 'blender'):
        return active
    return 'standalone'


def normalize_dcc_version(dcc_context, raw_version):
    """Normalize a host DCC version to a stable major/minor folder-safe key."""
    if dcc_context not in ('maya', 'hou', 'nuke', 'blender') or raw_version is None:
        return None
    if isinstance(raw_version, (tuple, list)):
        if len(raw_version) >= 2:
            text = '{}.{}'.format(raw_version[0], raw_version[1])
        elif len(raw_version) == 1:
            text = str(raw_version[0])
        else:
            return None
    else:
        text = str(raw_version).strip()
    if not text:
        return None

    if dcc_context == 'maya':
        match = re.search(r'(?<!\d)(\d{4})(?!\d)', text) or re.search(r'(\d+(?:\.\d+)?)', text)
    else:
        match = re.search(r'(\d+\.\d+)', text) or re.search(r'(\d+)', text)
    if not match:
        return None

    normalized = re.sub(r'[^0-9A-Za-z._-]', '_', match.group(1)).strip('._-')
    return normalized or None


def get_dcc_version(dcc_context=None):
    """Query and normalize the running DCC version, or None for standalone."""
    active = context if dcc_context is None else dcc_context
    if active in (None, 'standalone'):
        return None

    raw = None
    try:
        if active == 'maya':
            import maya.cmds as cmds
            raw = cmds.about(version=True)
        elif active == 'hou':
            import hou
            raw = hou.applicationVersionString()
        elif active == 'nuke':
            import nuke
            if hasattr(nuke, 'NUKE_VERSION_MAJOR') and hasattr(nuke, 'NUKE_VERSION_MINOR'):
                raw = '{}.{}'.format(nuke.NUKE_VERSION_MAJOR, nuke.NUKE_VERSION_MINOR)
            else:
                raw = getattr(nuke, 'NUKE_VERSION_STRING', '')
        elif active == 'blender':
            import bpy
            raw = bpy.app.version
    except Exception:
        return None

    return normalize_dcc_version(active, raw)
