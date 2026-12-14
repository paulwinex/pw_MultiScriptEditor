import builtins
import re
import sys
import threading
import webbrowser
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from multi_script_editor.vendor import Qt
from multi_script_editor import managers

_QT_DOC_VERSION, _PYSIDE_MAJOR = ("6", "6") if Qt.IsPySide6 else ("5", "2")
QtWidgets_url = f"https://doc.qt.io/qtforpython-{_QT_DOC_VERSION}/PySide{_PYSIDE_MAJOR}/QtWidgets"
QtGui_url = f"https://doc.qt.io/qtforpython-{_QT_DOC_VERSION}/PySide{_PYSIDE_MAJOR}/QtGui"
QtCore_url = f"https://doc.qt.io/qtforpython-{_QT_DOC_VERSION}/PySide{_PYSIDE_MAJOR}/QtCore"

_MAYA_API_CLASS_URL = "https://help.autodesk.com/cloudhelp/2027/ENU/MAYA-API-REF/cpp_ref/class_{0}.html"
_MAYA_API_GROUPS = {
    "OpenMaya": "https://help.autodesk.com/cloudhelp/2027/ENU/MAYA-API-REF/cpp_ref/group___open_maya.html",
    "OpenMayaAnim": "https://help.autodesk.com/cloudhelp/2027/ENU/MAYA-API-REF/cpp_ref/group___open_maya_anim.html",
    "OpenMayaRender": "https://help.autodesk.com/cloudhelp/2027/ENU/MAYA-API-REF/cpp_ref/group___open_maya_render.html",
    "OpenMayaUI": "https://help.autodesk.com/cloudhelp/2027/ENU/MAYA-API-REF/cpp_ref/group___open_maya_u_i.html",
}
_MAYA_CMD_URL = "https://help.autodesk.com/cloudhelp/2027/ENU/Maya-Tech-Docs/CommandsPython/{0}.html"
_CAMEL_PARTS_RE = re.compile(r"[A-Z][^A-Z]*")

PYTHON_VERSION = f"{sys.version_info.major}.{sys.version_info.minor}"
built_ins = frozenset(
    name for name in dir(builtins) if not name.startswith("_") and not name[0].isupper()
)
_URL_TIMEOUT = 2.0


def url_exists(url, timeout=_URL_TIMEOUT):
    for method in ("HEAD", "GET"):
        request = Request(url, method=method)
        try:
            with urlopen(request, timeout=timeout) as response:
                return getattr(response, "status", getattr(response, "code", None)) == 200
        except HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405):
                continue
            return False
        except Exception:
            return False
    return False


def _resolve_help_url(text):
    text = (text or "").strip()
    if not text:
        return None

    direct_modules = {
        "QtWidgets": f"{QtWidgets_url}/index.html",
        "QtGui": f"{QtGui_url}/index.html",
        "QtCore": f"{QtCore_url}/index.html",
    }
    if text in direct_modules:
        return direct_modules[text]

    if text in _MAYA_API_GROUPS:
        return _MAYA_API_GROUPS[text]

    if text.startswith("Q"):
        for base in (QtWidgets_url, QtGui_url, QtCore_url):
            candidate = f"{base}/{text}.html"
            if url_exists(candidate):
                return candidate
        return None

    if text.startswith("M"):
        class_html_name = "_".join(_CAMEL_PARTS_RE.findall(text)).lower()
        candidate = _MAYA_API_CLASS_URL.format(class_html_name)
        if url_exists(candidate):
            return candidate

    candidates = []
    if managers.context == "maya":
        candidates.append(_MAYA_CMD_URL.format(text))
    candidates.append(f"https://docs.python.org/{PYTHON_VERSION}/library/{text}.html")
    if text in built_ins:
        candidates.append(f"https://docs.python.org/{PYTHON_VERSION}/library/functions.html#{text}")

    for candidate in candidates:
        if url_exists(candidate):
            return candidate
    return None


def _open_resolved_help(text):
    url = _resolve_help_url(text)
    if url:
        webbrowser.open(url)


def get_help(text, background=True):
    text = (text or "").strip()
    if not text:
        return
    if background:
        threading.Thread(
            target=_open_resolved_help,
            args=(text,),
            name="MSE Quick Help",
            daemon=True,
        ).start()
    else:
        _open_resolved_help(text)
