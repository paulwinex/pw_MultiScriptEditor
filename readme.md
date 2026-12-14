# Multi Script Editor
<img width="1460" height="1259" alt="imagen" src="https://github.com/user-attachments/assets/db52c051-eda2-4241-bdaa-550e4f711901" />




## [Original code from Paul Winex](https://github.com/paulwinex/pw_MultiScriptEditor)

## [Tutorials](https://vimeo.com/channels/multiscripteditor)

This is a cross application, cross platform and open source Python editor, which can be run as a standalone application
or embedded in another application. The main purpose for integration - the ability to script in Python.

See [multi_script_editor/docs/mse.html](multi_script_editor/docs/mse.html) (or **Help » Documentation** inside the editor) for the complete user guide and menu/shortcut reference.

### Key features

  - Preserve and restore tabs, sessions, crash backups, and shared per-file bookmarks and code folds
  - Interactive Python execution (`Ctrl + Return`, `Ctrl + Shift + Return`, `Alt + Return`, or `Numpad Enter`), plus MEL execution inside Maya, with toolbar Stop control, execution timing/navigation, live Maya & Nuke DCC log capture with priority filters, and hybrid shared or per-tab dedicated output windows
  - Live runtime + isolated background-process [jedi](https://github.com/davidhalter/jedi) autocompletion, dictionary key completion, Maya `cmds`/`pymel` flag completion, MEL completion, DCC docstring kwarg completions, fuzzy matching, visibility-sorted Python suggestions, lazy docstrings, and live syntax checking
  - Context completion for DCC scene nodes, paths, parameters, and knobs
  - File Explorer, Outline, Breadcrumbs, Command Palette, multi-cursor editing, `Line Operations` submenu (sort, clean, align, transform case, join/indent/insert), bookmarks, snippets, and persistent clipboard history
  - Optional Git integration (status badges, diff, stage/unstage, commit, history, discard) and external file/folder comparison
  - Real-time Theme Editor (with custom themes shared across all DCCs), unified `~/.config/mse/` per-DCC and per-version settings, Shortcut Manager with custom profiles, Startup Script, and Compact mode (`F11`) for distraction-free editing or Qt embedding

### Existing integration modules
  - Blender 5+ (requires PySide6)
  - Houdini 19+
  - Nuke 15+
  - Maya 2024+

If necessary, you can extend this to make your own integration module.
The main precondition: Python 3.7+ with PySide2, PySide6, or PyQt5.


### Blender features
  - Single-instance launch via `multi_script_editor.show()` or `multi_script_editor.showBlender()` with automatic `bpy` namespace import
  - Persistent `bpy.app.timers` Qt event integration without blocking Blender
  - Native window parenting on Windows and Linux X11, native Blender window icon, and High DPI scaling support

### Houdini features
  - Code completion from the live `hou` runtime environment
  - Context completion for `createNode`, `createInputNode`, and `createOutputNode` with existing Houdini node types
  - Context completion string for absolute Houdini internal path and node parameters. To use this completion start string with `"/` or `'/`.
  - Drag&Drop Houdini nodes and parameters fills in their path. Use Alt modifier to wrap node or parameter as code like in Houdini Python Shell.
  - Reading and writing PythonSOP code, asset sections, and `hou.session` source

### Nuke features
  - Code completion from the live `nuke` runtime environment
  - Context completion for `createNode`, `allNodes`, and `selectedNodes` with existing Nuke node types
  - Context completion for `toNode` with existing nodes in current script and knob names in node-index expressions
  - Converting selected nodes to code with function `nuke.toNode`
  - Searching and converting nodes to code from clipboard
  - Reading and writing from `PyScript_Knob` / `PythonCustomKnob` code
  - Floating-window and registered-panel launch modes (`multi_script_editor.show(panel=True)`), host window parenting (staying above Nuke on Linux), and aligned floating/panel margins
  - Live Nuke Output Log capture (`Nuke » Nuke Output Log`) with priority filters and `Echo all commands`

### Maya features
  - Save Python or MEL code to shelf (`Save to shelf`) and accept dropped shelf button code, like default Maya script editor
  - Drag&Drop Maya nodes fills in their names. Use Alt modifier to wrap node as code.
  - Context completion for `PyNode` with existing nodes in current scene
  - Context completion for `pm.createNode` and `cmds.createNode` with existing Maya node types, plus `cmds` and `pymel` flag completion in Python calls
  - Full MEL support: `Maya » New MEL Tab` (`MEL #` with colored Maya tab icon), MEL syntax highlighting/execution (including bare `$variable` printing and `Run » help()` / `print()`), and MEL autocomplete (commands, `-` flags, `$` variables)
  - Live Maya Output Log capture (`Maya » Maya Output Log`) with priority filters and `Echo all commands`
  - Floating and docked `workspaceControl` launch modes (`multi_script_editor.show(dock=True)`)


# How to install

- [Standalone](readme_standalone.md)
- [Blender install](readme_blender.md)
- [Houdini install](readme_houdini.md)
- [Maya install](readme_maya.md)
- [Nuke install](readme_nuke.md)

You can install as a package (`pip install .` and run `mse` or `python -m multi_script_editor`) or use a single-module installation for each app. To install manually, extract the `multi_script_editor` directory to a path without spaces or non-ASCII characters and add its parent directory to `PYTHONPATH` before starting your app.

For example:

Extract to `'/home/username/myscripts/multi_script_editor'`

Add this path to PYTHONPATH environment variable

Windows:

`set PYTHONPATH=c:/users/username/myscripts`

Linux

`export PYTHONPATH=/home/username/myscripts`

Python

`os.environ['PYTHONPATH'] = '/home/username/myscripts'`

Do this for each app.

# License

This project is licensed under the MIT License
