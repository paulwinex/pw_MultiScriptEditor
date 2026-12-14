import html
from multi_script_editor.core.settings_model import ClipboardModel, settings_directory
from multi_script_editor.vendor.Qt.QtCore import Qt, Signal
from multi_script_editor.vendor.Qt.QtGui import QFontMetrics, QIcon
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QListWidgetItem
from multi_script_editor.widgets.searchPopupWidget import SearchPopupWidget
from multi_script_editor.widgets.outline_utils import HtmlDelegate, rgb_to_hex
from multi_script_editor.icons import icons

MAX_ENTRIES = 30

class ClipboardManager(object):
    _history = []
    _initialized = False
    _settings_dir = None
    _scoped_managers = {}

    @classmethod
    def for_owner(cls, owner):
        directory = settings_directory(owner)
        if directory is None:
            return cls
        if directory not in cls._scoped_managers:
            cls._scoped_managers[directory] = type('ScopedClipboardManager', (cls,), {
                '_history': [], '_initialized': False, '_settings_dir': directory,
            })
        return cls._scoped_managers[directory]

    @classmethod
    def init(cls):
        """
        Initialize the ClipboardManager by loading the saved history from disk
        and connecting to the system clipboard's dataChanged signal.
        """
        if cls._initialized:
            return
        try:
            model = ClipboardModel(settings_dir=cls._settings_dir, read_only=True)
            data = model.read_settings()
            cls._history = data.get('history', [])
        except Exception:
            cls._history = []

        clipboard = QApplication.clipboard()
        clipboard.dataChanged.connect(cls._on_clipboard_changed)
        cls._initialized = True

    @classmethod
    def _on_clipboard_changed(cls):
        """
        Triggered when the system clipboard changes. Reads the text and appends it to the history.
        """
        clipboard = QApplication.clipboard()
        mime_data = clipboard.mimeData()
        if mime_data and mime_data.hasText():
            text = mime_data.text()
            cls.add_text(text)

    @classmethod
    def add_text(cls, text):
        """
        Add text to the history, preventing duplicates and keeping up to MAX_ENTRIES entries.
        """
        if not text or not text.strip():
            return
        if text in cls._history:
            cls._history.remove(text)
        cls._history.insert(0, text)
        if len(cls._history) > MAX_ENTRIES:
            cls._history = cls._history[:MAX_ENTRIES]
        cls.save_history()

    @classmethod
    def save_history(cls):
        """
        Write the current history back to disk.
        """
        try:
            model = ClipboardModel(settings_dir=cls._settings_dir)
            model.write_settings({'history': cls._history})
        except Exception:
            pass


class ClipboardWidget(SearchPopupWidget):
    textSelected = Signal(str)

    def __init__(self, history, parent=None, center_widget=None, qss=None, font=None, colors=None, manager=None):
        """
        Constructor for ClipboardWidget.
        history: list of strings containing previously copied texts.
        """
        super(ClipboardWidget, self).__init__(
            parent, center_widget, qss, font, colors, placeholder_text="Search clipboard history..."
        )
        self.history = history
        self._manager = manager or ClipboardManager
        self.allow_delete = True

        self.list_widget.setItemDelegate(HtmlDelegate(self.list_widget))

        # Calculate dynamic size based on the longest item preview
        fm = QFontMetrics(font) if font else QFontMetrics(self.font())
        max_text_width = 0
        for idx, text in enumerate(self.history):
            preview = text.replace('\n', ' ↵ ').replace('\r', '').strip()
            if len(preview) > 100:
                preview = preview[:97] + "..."
            
            label = f"{idx + 1}: {preview}"
            w = fm.horizontalAdvance(label) if hasattr(fm, 'horizontalAdvance') else fm.width(label)
            w += 40 # Icon and margin padding
            if w > max_text_width:
                max_text_width = w

        self.resize_and_move(max_text_width)
        self.populate_list("")

    def populate_list(self, filter_text):
        """
        Filter and populate the list of clipboard entries.
        """
        self.list_widget.clear()
        filter_text = filter_text.lower()

        c_line = rgb_to_hex(self.colors.get('methods', (120, 190, 205))) if self.colors else "#78becd"
        c_text = rgb_to_hex(self.colors.get('default', (210, 210, 210))) if self.colors else "#d2d2d2"

        for idx, text in enumerate(self.history):
            preview = text.replace('\n', ' ↵ ').replace('\r', '').strip()
            # Search both in preview (with arrows) and original text
            if filter_text in preview.lower() or filter_text in text.lower():
                item = QListWidgetItem()
                item.setData(Qt.UserRole, text)

                display_text = preview
                if len(display_text) > 100:
                    display_text = display_text[:97] + "..."

                num = idx + 1
                escaped_text = html.escape(display_text)
                html_text = f'<span style="color:{c_line}">{num}:</span> &nbsp;<span style="color:{c_text}">{escaped_text}</span>'

                item.setText(html_text)
                
                if 'paste' in icons:
                    item.setIcon(QIcon(icons['paste']))

                if self._font:
                    item.setFont(self._font)
                self.list_widget.addItem(item)

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def on_item_clicked(self, item):
        """
        Handle item selection by emitting the selected text signal and closing the dialog.
        """
        text = item.data(Qt.UserRole)
        self.textSelected.emit(text)
        self.accept()

    def keyPressEvent(self, event):
        """
        Handle Key Press Events. Support deleting entries with the Delete key.
        """
        if event.key() == Qt.Key_Delete and self.allow_delete:
            item = self.list_widget.currentItem()
            if item:
                text = item.data(Qt.UserRole)
                if text in self.history:
                    self.history.remove(text)
                # Persist to disk
                self._manager.save_history()

                # Remove from QListWidget
                row = self.list_widget.row(item)
                self.list_widget.takeItem(row)

                if not self.history:
                    self.reject()
                else:
                    new_row = min(row, self.list_widget.count() - 1)
                    if new_row >= 0:
                        self.list_widget.setCurrentRow(new_row)
            return
        super(ClipboardWidget, self).keyPressEvent(event)
