## Blender Install

### Blender 5+ (requires PySide6)

  - Install `PySide6` in Blender's bundled Python environment if it is not already available:

    `<blender_python> -m pip install PySide6`
  - Extract the `multi_script_editor` directory to a path on `PYTHONPATH` (or append its parent directory to `sys.path`)
  - Run from Blender's Scripting workspace or startup script:

```python
import multi_script_editor
multi_script_editor.show()
# Or explicitly:
# multi_script_editor.showBlender()
```
