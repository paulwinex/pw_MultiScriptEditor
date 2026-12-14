## Nuke Install

  - extract module `multi_script_editor` to PYTHONPATH

    Example: `{HOME}/.nuke/multi_script_editor`
  - Add next code to menu.py:

```python

import multi_script_editor

# add to menu
menubar = nuke.menu("Nuke")
toolMenu = menubar.addMenu('&Tools')
toolMenu.addCommand("Multi Script Editor", multi_script_editor.show)

# create new floating window
multi_script_editor.show()

# or register as a Nuke panel
# multi_script_editor.show(panel=True)
```
