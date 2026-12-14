from multi_script_editor.vendor.Qt.QtCore import QEvent, QSize, Qt
from multi_script_editor.vendor.Qt.QtGui import QFontMetrics
from multi_script_editor.vendor.Qt.QtWidgets import QDialog, QLineEdit, QListWidget, QVBoxLayout
from multi_script_editor.widgets.outline_utils import color_to_str


class SearchPopupWidget(QDialog):
    def __init__(self, parent=None, center_widget=None, qss=None, font=None, colors=None,
                 placeholder_text="Search..."):
        super(SearchPopupWidget, self).__init__(parent)
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("searchPopupWidget")

        self.colors = colors
        self._font = font
        self.center_widget = center_widget

        # Layout
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(5, 5, 5, 5)
        self.main_layout.setSpacing(5)

        # Search field
        self.search_le = QLineEdit(self)
        self.search_le.setPlaceholderText(placeholder_text)
        self.search_le.textChanged.connect(self.filter_items)
        if font:
            self.search_le.setFont(font)
        self.search_le.installEventFilter(self)
        self.main_layout.addWidget(self.search_le)

        # List
        self.list_widget = QListWidget(self)
        self.list_widget.itemClicked.connect(self.on_item_clicked)
        if font:
            self.list_widget.setFont(font)
        self.main_layout.addWidget(self.list_widget)

        colors = colors or {}
        text = color_to_str(colors.get("tab_selected_text", colors.get("default")))
        background = color_to_str(colors.get("background"))
        window = color_to_str(colors.get("window"), background)
        border = "1px solid " + color_to_str(colors.get("border"), "#555555")
        selected = color_to_str(
            colors.get("completer_selected_background", colors.get("selection_background")),
            background,
        )
        hover = color_to_str(
            colors.get("completer_hover_background", colors.get("highlight_line")),
            selected,
        )
        self.setStyleSheet(
            (qss or "")
            + """
QDialog#searchPopupWidget { background-color: %s; color: %s; border: %s; }
QDialog#searchPopupWidget QLineEdit, QDialog#searchPopupWidget QListWidget {
    background-color: %s; color: %s; border: %s;
}
QDialog#searchPopupWidget QListWidget::item:selected { background-color: %s; color: %s; }
QDialog#searchPopupWidget QListWidget::item:hover { background-color: %s; color: %s; }
""" % (window, text, border, background, text, border, selected, text, hover, text)
        )

    def resize_and_move(self, max_text_width, item_count=None):
        h_margin = 40
        top_margin = 20
        bottom_margin = 20
        v_margin = top_margin + bottom_margin
        min_width = 480
        min_height = 200

        # Base padding: icon (16) + margins + scrollbar (20) + safe area
        calculated_width = max_text_width + 120

        if self.center_widget and self.center_widget.width() > 0:
            editor_w = self.center_widget.width()
            available_w = max(editor_w - h_margin, min(editor_w, 300))
            preferred_min_w = max(min_width, min(600, int(editor_w * 0.5)))
            final_width = min(max(calculated_width, preferred_min_w), available_w)
        else:
            final_width = max(calculated_width, min_width)

        # Estimate row height from the active font so it scales with font size
        fm = QFontMetrics(self._font) if self._font else QFontMetrics(self.font())
        row_height = max(fm.lineSpacing() + 10, 28)

        # Estimate non-list vertical chrome
        margins = self.main_layout.contentsMargins()
        search_visible = not self.search_le.isHidden()
        search_h = self.search_le.sizeHint().height() if search_visible else 0
        spacing = self.main_layout.spacing() if search_visible else 0
        frame = self.list_widget.frameWidth() * 2
        chrome_height = search_h + margins.top() + margins.bottom() + spacing + frame + 8

        if item_count is None and self.list_widget.count() > 0:
            effective_count = self.list_widget.count()
        else:
            effective_count = item_count

        if effective_count is not None:
            desired_height = chrome_height + (effective_count * row_height)
        else:
            desired_height = max(final_width / 2, chrome_height + 10 * row_height)

        # Clamp height to editor area
        if self.center_widget and self.center_widget.height() > 0:
            editor_h = self.center_widget.height()
            available_h = max(editor_h - v_margin, min(editor_h, min_height))
            final_height = min(max(desired_height, min_height), available_h)
        else:
            final_height = min(max(desired_height, min_height), 600)

        size = QSize(int(final_width), int(final_height))
        self.resize(size)
        self.setFixedSize(size)

        # Position near the top-center of the editor
        if self.center_widget:
            top_left = self.center_widget.mapToGlobal(self.center_widget.rect().topLeft())
            center = self.center_widget.mapToGlobal(self.center_widget.rect().center())
            my_geo = self.geometry()
            my_geo.moveCenter(center)
            top_offset = min(top_margin, max(0, (self.center_widget.height() - size.height()) // 2))
            my_geo.moveTop(top_left.y() + top_offset)
            self.move(my_geo.topLeft())

    def filter_items(self, text):
        self.populate_list(text)

    def populate_list(self, filter_text):
        pass

    def on_item_clicked(self, item):
        pass

    def eventFilter(self, obj, event):
        if obj == self.search_le and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End, Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
                self.keyPressEvent(event)
                return True
            elif event.key() == Qt.Key_Delete and getattr(self, 'allow_delete', False):
                self.keyPressEvent(event)
                return True
        return super(SearchPopupWidget, self).eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
        elif event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            self.handle_enter()
        elif event.key() == Qt.Key_Up:
            self.navigate_prev()
        elif event.key() == Qt.Key_Down:
            self.navigate_next()
        elif event.key() == Qt.Key_Tab and (event.modifiers() & Qt.ControlModifier):
            self.navigate_next(wrap=True)
            return
        elif event.key() == Qt.Key_Backtab and (event.modifiers() & Qt.ControlModifier):
            self.navigate_prev(wrap=True)
            return
        elif event.key() in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End):
            self.list_widget.keyPressEvent(event)
        else:
            # Pass other keys to the search line edit
            self.search_le.keyPressEvent(event)
            
    def navigate_next(self, wrap=False):
        row = self.list_widget.currentRow()
        if row < self.list_widget.count() - 1:
            self.list_widget.setCurrentRow(row + 1)
        elif wrap:
            self.list_widget.setCurrentRow(0)

    def navigate_prev(self, wrap=False):
        row = self.list_widget.currentRow()
        if row > 0:
            self.list_widget.setCurrentRow(row - 1)
        elif wrap:
            self.list_widget.setCurrentRow(self.list_widget.count() - 1)

    def handle_enter(self):
        item = self.list_widget.currentItem()
        if item:
            self.on_item_clicked(item)


def resize_popup_for_text(popup, font, labels, padding=0):
    label_list = list(labels)
    metrics = QFontMetrics(font or popup.font())
    measure = (
        metrics.horizontalAdvance
        if hasattr(metrics, 'horizontalAdvance')
        else metrics.width
    )
    max_width = max(
        (measure(label) + padding for label in label_list),
        default=0,
    )
    popup.resize_and_move(max_width, item_count=len(label_list))
