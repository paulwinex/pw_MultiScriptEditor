## Houdini install

### Houdini 19+

  - extract module `multi_script_editor` to PYTHONPATH

    Example: `{HOME}/Documents/Houdini19.X/scripts/python/multi_script_editor`
  - create new tool on shelf

```python
import multi_script_editor
multi_script_editor.show()
```
