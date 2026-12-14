from multi_script_editor import managers
from multi_script_editor.vendor.Qt.QtCore import QSize, Qt, QTimer
from multi_script_editor.vendor.Qt.QtGui import QBrush, QColor, QFont, QFontMetrics
from multi_script_editor.vendor.Qt.QtWidgets import QApplication, QLabel, QListWidget, QListWidgetItem

from .outline_utils import get_symbol_type_icon
from .pythonSyntax import design


_COMPLETION_SYMBOL_TYPES = {
    'class': 'class',
    'function': 'function',
    'method': 'method',
    'module': 'constant',
    'keyword': 'constant',
    'instance': 'variable',
    'param': 'variable',
    'path': 'variable',
    'property': 'variable',
    'statement': 'variable',
    'string': 'variable',
}


class completeMenuClass(QListWidget):
    def __init__(self, parent=None, editor=None):
        super(completeMenuClass, self).__init__(parent)
        self.setAlternatingRowColors(1)
        self.setIconSize(QSize(20, 20))
        self.setUniformItemSizes(True)
        self.lineHeight = 24
        self.e = editor
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if managers._s == 'x':
            self.setWindowFlags(Qt.FramelessWindowHint |  Qt.Window | Qt.WindowStaysOnTopHint)
        elif managers._s == 'l':
            self.setWindowFlags(Qt.FramelessWindowHint |  Qt.Tool)
        else:
            self.setWindowFlags(Qt.FramelessWindowHint |  Qt.Window)

        self.doc_tooltip = QLabel(self)
        self.doc_tooltip.setObjectName("docTooltip")
        if managers._s == 'l':
            self.doc_tooltip.setWindowFlags(Qt.ToolTip)
        else:
            self.doc_tooltip.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        self.doc_tooltip.setAttribute(Qt.WA_ShowWithoutActivating)
        self.doc_tooltip.setTextFormat(Qt.PlainText)
        self.doc_tooltip.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.doc_tooltip.setWordWrap(True)
        self.doc_tooltip.setContentsMargins(4, 4, 4, 4)
        self._pending_style = None
        self._completion_colors = {}

        def doc_tooltip_focusOutEvent(event):
            QLabel.focusOutEvent(self.doc_tooltip, event)


            def _check_focus():
                fw = QApplication.focusWidget()
                if fw and (fw == self or self.isAncestorOf(fw) or fw == self.doc_tooltip):
                    return
                self.hideMe()

            QTimer.singleShot(10, _check_focus)

        self.doc_tooltip.focusOutEvent = doc_tooltip_focusOutEvent

        self._icon_cache = {}

        @self.itemDoubleClicked.connect
        def insertSelected(item):
            if item:
                comp = item.data(Qt.UserRole)
                self.sendText(comp)
                self.hideMe()
        self.currentItemChanged.connect(self.onItemChanged)

    def onItemChanged(self, current, previous):
        if not current or not self.isVisible():
            if hasattr(self, 'doc_tooltip'):
                self.doc_tooltip.hide()
            return

        show_docstrings = False
        try:
            if hasattr(self.e, 'p') and hasattr(self.e.p, 'show_docstrings_act'):
                show_docstrings = self.e.p.show_docstrings_act.isChecked()
        except Exception:
            pass

        if show_docstrings:
            comp = current.data(Qt.UserRole)
            if hasattr(comp, 'docstring'):
                try:
                    if hasattr(comp, 'request_docstring'):
                        def refresh():
                            try:
                                if self.isVisible() and self.currentItem() is current:
                                    self.onItemChanged(current, None)
                            except RuntimeError:
                                pass  # The popup may have been deleted before the reply.
                        comp.request_docstring(refresh)
                    doc = comp.docstring()
                    if doc and str(doc).strip():
                        # Limit doc length
                        if len(doc) > 800:
                            doc = doc[:800] + '...'

                        # Show tooltip near the right side of the list
                        pos = self.mapToGlobal(self.rect().topRight())
                        pos.setX(pos.x() + 10)

                        self.doc_tooltip.setText(doc)
                        self.doc_tooltip.adjustSize()
                        self.doc_tooltip.move(pos)
                        self.doc_tooltip.show()
                    else:
                        self.doc_tooltip.hide()
                except Exception:
                    self.doc_tooltip.hide()
            else:
                self.doc_tooltip.hide()
        else:
            self.doc_tooltip.hide()

    def updateStyle(self, colors=None, style=None):
        text = style
        if text is None:
            text = (
                design.applyColorToMainStyle(colors)
                if colors is not None
                else design.editorStyle(owner=self)
            )
        if colors is not None:
            self._completion_colors = colors
        self._pending_style = text if text != self.styleSheet() else None
        if self.isVisible():
            self._apply_pending_style()
        if hasattr(self, 'e') and self.e:
            use_theme_font = True
            if colors and 'use_theme_font_on_completer' in colors:
                use_theme_font = colors['use_theme_font_on_completer']
            elif hasattr(self.e, 'p') and hasattr(self.e.p, '_current_colors_cache'):
                use_theme_font = self.e.p._current_colors_cache.get('use_theme_font_on_completer', True)

            if use_theme_font:
                new_font = QFont(self.e.font())
            else:
                new_font = QApplication.font("QListWidget")

            completer_size = self.font().pointSize()
            if completer_size > 0:
                new_font.setPointSize(completer_size)
            self.setFont(new_font)
            if hasattr(self, 'doc_tooltip'):
                self.doc_tooltip.setFont(new_font)

    def _apply_pending_style(self):
        if self._pending_style is not None:
            self.setStyleSheet(self._pending_style)
            self._pending_style = None

    @staticmethod
    def _make_brush(color_value):
        if color_value is None:
            return None
        if isinstance(color_value, (list, tuple)):
            return QBrush(QColor(*color_value))
        return QBrush(color_value)

    def updateCompleteList(self, lines=None, extra=None, preserve_selection=False):
        current = self.currentItem() if preserve_selection and self.isVisible() else None
        selected_name = current.text() if current is not None else None
        self.setUpdatesEnabled(False)
        try:
            self.clear()
            if not (lines or extra):
                self.hideMe()
                return

            all_items = (lines or []) + (extra or [])
            even_brush = self._make_brush(self._completion_colors.get('completer_background'))
            odd_brush = self._make_brush(self._completion_colors.get('completer_alt_background'))
            icon_cache = self._icon_cache
            max_len = 0
            selected_row = 0

            for row, i in enumerate(all_items):
                name = i.name
                if name == selected_name:
                    selected_row = row
                if len(name) > max_len:
                    max_len = len(name)
                item = QListWidgetItem(name)
                item.setData(Qt.UserRole, i)
                brush = even_brush if row % 2 == 0 else odd_brush
                if brush is not None:
                    item.setBackground(brush)

                item_type = getattr(i, 'type', None)
                if item_type:
                    symbol_type = _COMPLETION_SYMBOL_TYPES.get(
                        item_type,
                        'variable',
                    )
                    icon = icon_cache.get(symbol_type)
                    if icon is None:
                        icon = icon_cache[symbol_type] = get_symbol_type_icon(
                            symbol_type
                        )
                    item.setIcon(icon)

                self.addItem(item)

            self._apply_pending_style()
            self.ensurePolished()
            fm = QFontMetrics(self.font())
            char_width = (
                fm.horizontalAdvance(' ')
                if hasattr(fm, 'horizontalAdvance')
                else fm.width(' ')
            )
            width = char_width * max_len + 40

            self.resize(max(250, width), 250)
        finally:
            self.setUpdatesEnabled(True)
        self.showMe()
        previous_row = self.currentRow()
        self.setCurrentRow(selected_row)
        if previous_row == selected_row:
            self.onItemChanged(self.currentItem(), None)

    def applyCurrentComplete(self):
        i = self.selectedItems()
        if i:
            comp = i[0].data(Qt.UserRole)
            self.sendText(comp)
        self.hideMe()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            self.hideMe()
            self.editor().setFocus()
            self.editor()._suppress_autocomplete = True
            return
        elif event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            self.editor().setFocus()
            self.applyCurrentComplete()
            return event
        elif event.key() == Qt.Key_Up:
            sel = self.selectedItems()
            if sel:
                i = self.row(sel[0])
                if i == 0:
                    QListWidget.keyPressEvent(self, event)
                    self.setCurrentRow(self.count()-1)
                    return
        elif event.key() == Qt.Key_Down:
            sel = self.selectedItems()
            if sel:
                i = self.row(sel[0])
                if i+1 == self.count():
                    QListWidget.keyPressEvent(self, event)
                    self.setCurrentRow(0)
                    return
        elif event.key() == Qt.Key_Backspace:
            self.editor().setFocus()
            self.editor().activateWindow()
        elif event.text():
            self.editor().keyPressEvent(event)
            return

        QListWidget.keyPressEvent(self, event)

    def updateDocTooltipPosition(self):
        if hasattr(self, 'doc_tooltip') and self.doc_tooltip.isVisible():
            pos = self.mapToGlobal(self.rect().topRight())
            pos.setX(pos.x() + 10)
            self.doc_tooltip.move(pos)

    def moveEvent(self, event):
        super(completeMenuClass, self).moveEvent(event)
        self.updateDocTooltipPosition()

    def resizeEvent(self, event):
        super(completeMenuClass, self).resizeEvent(event)
        self.updateDocTooltipPosition()

    def sendText(self, comp):
        self.editor().insertText(comp)

    def editor(self):
        return self.e

    def activateCompleter(self, key=False):
        self.activateWindow()
        if not key==Qt.Key_Up:
            self.setCurrentRow(min(1, self.count()-1))
        else:
            self.setCurrentRow(self.count()-1)

    def showMe(self):
        self._apply_pending_style()
        self.show()
        self.e.moveCompleter()

    def focusOutEvent(self, event):
        super(completeMenuClass, self).focusOutEvent(event)


        def _check_focus():
            fw = QApplication.focusWidget()
            if fw and (fw == self or self.isAncestorOf(fw) or fw == getattr(self, 'doc_tooltip', None)):
                return
            self.hideMe()

        QTimer.singleShot(10, _check_focus)

    def hideMe(self):
        self.hide()
        if hasattr(self, 'doc_tooltip'):
            self.doc_tooltip.hide()
