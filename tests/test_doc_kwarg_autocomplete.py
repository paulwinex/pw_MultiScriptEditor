import math
import sys
import types

import pytest

from multi_script_editor.core.autocomplete_provider import AutocompleteProvider


@pytest.fixture(autouse=True)
def _stub_hou_module(monkeypatch):
    if "hou" not in sys.modules:
        monkeypatch.setitem(sys.modules, "hou", types.SimpleNamespace())


def _make_callable(doc):
    def _fn(*args, **kwargs):
        return None

    _fn.__doc__ = doc
    return _fn


def test_houdini_doc_kwarg_completion():
    provider = AutocompleteProvider()
    hou = types.SimpleNamespace(
        node=_make_callable(
            "createNode(self, node_type_name, node_name=None, run_init_scripts=True) -> Node\n"
            "Create a new node."
        )
    )
    text = "hou.node(node_"
    items = provider.get_completions(
        text,
        1,
        len(text),
        namespace={"hou": hou},
        context="hou",
    )
    names = [item.name for item in items]
    assert "node_type_name=" in names
    assert "node_name=" in names
    assert "self=" not in names
    by_name = {item.name: item for item in items}
    assert by_name["node_name="].complete == "name="
    assert by_name["node_name="].get_completion_prefix_length() == len("node_")


def test_nuke_doc_kwarg_completion(monkeypatch):
    provider = AutocompleteProvider()
    nuke = types.SimpleNamespace(
        nodes=types.SimpleNamespace(),
        createNode=_make_callable(
            "createNode(node, args, inpanel) -> Node.\nCreate a node."
        ),
    )
    monkeypatch.setitem(sys.modules, "nuke", nuke)
    monkeypatch.setitem(sys.modules, "nukescripts", types.SimpleNamespace())
    text = "nuke.createNode("
    items = provider.get_completions(
        text,
        1,
        len(text),
        namespace={"nuke": nuke},
        context="nuke",
    )
    assert [item.name for item in items] == ["node=", "args=", "inpanel="]


def test_blender_doc_kwarg_completion_with_tuple_defaults():
    provider = AutocompleteProvider()
    bpy = types.SimpleNamespace(
        ops=types.SimpleNamespace(
            mesh=types.SimpleNamespace(
                primitive_cube_add=_make_callable(
                    "bpy.ops.mesh.primitive_cube_add(size=2.0, enter_editmode=False, "
                    "align='WORLD', location=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0))\n"
                    "Construct a cube mesh"
                )
            )
        )
    )
    text = "bpy.ops.mesh.primitive_cube_add(loc"
    items = provider.get_completions(
        text,
        1,
        len(text),
        namespace={"bpy": bpy},
        context="blender",
    )
    assert [item.name for item in items] == ["location="]
    assert items[0].complete == "ation="


def test_houdini_jedi_kwarg_filters_non_params():
    provider = AutocompleteProvider()
    text = (
        "class Node:\n"
        "    def addMessage(self, message):\n"
        "        pass\n"
        "node = Node()\n"
        "node.addMessage(me"
    )
    items = provider.get_completions(
        text,
        5,
        len("node.addMessage(me"),
        namespace={},
        context="hou",
    )
    assert [item.name for item in items] == ["message="]


def test_houdini_jedi_kwarg_empty_prefix_filters_non_params():
    provider = AutocompleteProvider()
    text = (
        "class Node:\n"
        "    def addMessage(self, message):\n"
        "        pass\n"
        "node = Node()\n"
        "node.addMessage("
    )
    items = provider.get_completions(
        text,
        5,
        len("node.addMessage("),
        namespace={},
        context="hou",
    )
    assert [item.name for item in items] == ["message="]


def test_doc_kwarg_inspect_signature_fallback():
    provider = AutocompleteProvider()

    def custom_fn(alpha, beta=1, *args, **kwargs):
        """Plain docstring without signature."""
        return None

    text = "custom_fn(be"
    items = provider.get_completions(
        text,
        1,
        len(text),
        namespace={"custom_fn": custom_fn},
        context="hou",
    )
    assert [item.name for item in items] == ["beta="]
    assert items[0].complete == "ta="


def test_doc_kwarg_excludes_builtin_positional_only_parameter():
    provider = AutocompleteProvider()
    assert provider._get_doc_kwarg_completions("sqrt", "", {"sqrt": math.sqrt}) == []


def test_doc_kwarg_signature_fallback_keeps_keyword_parameters():
    def mixed(positional, /, optional=None, *, keyword=True):
        return None

    provider = AutocompleteProvider()
    items = provider._get_doc_kwarg_completions("mixed", "", {"mixed": mixed})
    assert [item.name for item in items] == ["optional=", "keyword="]


def test_doc_kwarg_slash_marker_keeps_only_keyword_parameters():
    provider = AutocompleteProvider()
    mixed = _make_callable("mixed(first, second, /, optional=None, *, keyword=True)")
    items = provider._get_doc_kwarg_completions("mixed", "", {"mixed": mixed})
    assert [item.name for item in items] == ["optional=", "keyword="]


def test_main_presenter_async_hou_kwarg_filters_non_params(monkeypatch):
    from multi_script_editor.core.autocomplete_provider import CompletionItem
    from multi_script_editor.presenters.main_presenter import MainPresenter

    submitted = {}

    class FakeProcess:
        def __init__(self, view):
            self.failed = types.SimpleNamespace(connect=lambda cb: None)

        def cancel(self):
            pass

        def submit(self, args, callback):
            submitted["args"] = args
            submitted["callback"] = callback

        def close(self):
            pass

    monkeypatch.setattr(
        "multi_script_editor.presenters.main_presenter.AutocompleteProcess",
        FakeProcess,
    )
    monkeypatch.setattr(
        "multi_script_editor.presenters.main_presenter.QApplication",
        types.SimpleNamespace(
            instance=lambda: types.SimpleNamespace(
                aboutToQuit=types.SimpleNamespace(connect=lambda cb: None)
            )
        ),
    )

    presenter = MainPresenter.__new__(MainPresenter)
    presenter.view = types.SimpleNamespace(
        tab=types.SimpleNamespace(
            currentIndex=lambda: 0,
            widget=lambda idx: types.SimpleNamespace(edit=None),
        ),
        out=types.SimpleNamespace(showMessage=lambda msg: None),
    )
    presenter.autocomplete_provider = AutocompleteProvider()
    presenter._container_extension = lambda edit, default=".py": ".py"

    received = []
    text = "node.addMessage("
    presenter.request_autocomplete(
        text,
        1,
        len(text),
        namespace={},
        fuzzy=True,
        context="hou",
        on_ready=lambda items: received.extend(items),
    )

    submitted["callback"]([
        CompletionItem("abs", "abs", "function"),
        CompletionItem("message=", "message=", "param"),
        CompletionItem("memoryview", "memoryview", "class"),
    ])
    assert [item.name for item in received] == ["message="]

