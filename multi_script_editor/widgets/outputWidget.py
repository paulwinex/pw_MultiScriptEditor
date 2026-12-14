import os
import time

from multi_script_editor.core.base_text_widget import BaseTextWidgetMixin, configure_tab_stops
from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.vendor.Qt.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from multi_script_editor.icons import icons
from multi_script_editor.vendor.Qt.QtGui import QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPixmap, QTextCursor, QTextDocument, QTextFormat
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QComboBox, QHBoxLayout, QLabel, QPlainTextEdit, QTextEdit, QToolButton, QWidget
from multi_script_editor.widgets.pythonSyntax import design, syntaxHighLighter
from multi_script_editor.widgets.pythonSyntax.extraSyntaxes import MelHighlighterClass

font_name = 'monospace'


def _theme_color(value, fallback):
    if isinstance(value, QColor) and value.isValid():
        return value
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return QColor(*value[:4])
    if isinstance(value, str):
        color = QColor(value)
        if color.isValid():
            return color
    return QColor(*fallback)


def format_elapsed(elapsed):
    elapsed = max(0.0, float(elapsed))
    tenths_ms = round(elapsed * 10000)
    if tenths_ms < 10000:
        return '{:.1f} ms'.format(tenths_ms / 10)
    total_ms = round(elapsed * 1000)
    if total_ms < 60000:
        return '{:.3f} s'.format(total_ms / 1000)
    seconds, milliseconds = divmod(total_ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return '{:02d}:{:02d}:{:02d}.{:03d}'.format(hours, minutes, seconds, milliseconds)


def execution_summary(record):
    parts = [record['tab_label']]
    if record['elapsed'] is not None:
        parts.append('Elapsed ' + format_elapsed(record['elapsed']))
    if record['time'] is not None:
        parts.append('Start ' + record['time'].strftime('%H:%M:%S'))
    if record['end_time'] is not None:
        parts.append('End ' + record['end_time'].strftime('%H:%M:%S'))
    if record['success'] is None:
        parts.append('Paused…' if record.get('paused', False) else 'Running…')
    elif record['success'] == 'stopped':
        parts.append('Stopped')
    elif not record['success']:
        parts.append('Failed')
    return ' · '.join(parts)


class ExecutionStopButton(QToolButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.active_count = 0
        self.setAutoRaise(True)
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.setIconSize(QSize(22, 22))
        self.set_active_count(0)

    def set_active_count(self, count):
        self.active_count = count
        self.setText(str(count))
        self.setEnabled(count > 0)
        action = getattr(self, '_toolbar_action', None)
        if action is not None:
            try:
                action.setEnabled(count > 0)
            except RuntimeError:
                self._toolbar_action = None
        tip = 'Stop current execution ({} active); paused executions will continue'.format(count)
        self.setToolTip(tip)
        self.setStatusTip(tip)
        self.setAccessibleName(tip)
        self._refresh_icon()

    def showEvent(self, event):
        super().showEvent(event)
        # The toolbar's widget action re-enables the button when it is shown; restore the real state
        self.setEnabled(self.active_count > 0)

    def set_toolbar_action(self, action):
        """Keep the toolbar widget action in sync, since it overrides the widget's enabled state."""
        self._toolbar_action = action
        action.setEnabled(self.active_count > 0)
        self.setEnabled(self.active_count > 0)

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, 'active_count') and event.type() in (QEvent.FontChange, QEvent.PaletteChange, QEvent.StyleChange):
            self._refresh_icon()

    def _refresh_icon(self):
        icon = QIcon()
        size = self.iconSize()
        if self.active_count <= 0:
            # Idle: tint the circle silhouette with the theme's disabled color so it looks inactive
            idle_source = QPixmap(icons['stop_execution'])
            disabled_color = self.palette().color(QPalette.Disabled, QPalette.ButtonText)
            for scale in (1, 2, 3):
                pixmap = QPixmap(size * scale)
                pixmap.setDevicePixelRatio(scale)
                pixmap.fill(Qt.transparent)
                painter = QPainter(pixmap)
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                scaled = idle_source.scaled(size * scale, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                scaled.setDevicePixelRatio(scale)
                painter.drawPixmap(0, 0, scaled)
                painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
                painter.fillRect(QRectF(0, 0, size.width(), size.height()), disabled_color)
                painter.end()
                icon.addPixmap(pixmap, QIcon.Normal)
                icon.addPixmap(pixmap, QIcon.Disabled)
            self.setIcon(icon)
            return
        text = str(self.active_count)
        font = QFont(self.font())
        font.setBold(True)
        bounds = QFontMetrics(font).boundingRect(text)
        inner_width = max(1, size.width() - 10)
        inner_height = max(1, size.height() - 10)
        factor = min(1., inner_width / max(1, bounds.width()), inner_height / max(1, bounds.height()))
        if font.pixelSize() > 0:
            font.setPixelSize(max(1, int(font.pixelSize() * factor)))
        else:
            font.setPointSizeF(max(1., font.pointSizeF() * factor))
        source = QPixmap(icons['stop_execution'])
        text_color = self.palette().color(QPalette.ButtonText)
        for scale in (1, 2, 3):
            pixmap = QPixmap(size * scale)
            pixmap.setDevicePixelRatio(scale)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            scaled = source.scaled(size * scale, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(scale)
            painter.drawPixmap(0, 0, scaled)
            painter.setPen(text_color)
            painter.setFont(font)
            painter.drawText(QRectF(0, 0, size.width(), size.height()), Qt.AlignCenter, text)
            painter.end()
            icon.addPixmap(pixmap, QIcon.Normal)
        self.setIcon(icon)


class ExecutionNavigation(QWidget):
    def __init__(self, output):
        super().__init__(output)
        self.output = output
        self._query_range = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        self.start_button = QToolButton(self)
        self.start_button.setCheckable(True)
        self.start_button.setIcon(QIcon(icons['unfold']))
        self.start_button.clicked.connect(self._toggle_execution)
        self.selector = QComboBox(self)
        self.selector.setMinimumContentsLength(12)
        self.selector.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setToolTip('Select an execution to navigate to its end')
        self.selector.setStatusTip(self.selector.toolTip())
        self.selector.setAccessibleName('Output executions')
        self._scope_dedicated = False
        self._scope_colors = None
        self.scope_label = QLabel(self)
        self.scope_label.setObjectName('outputScopeLabel')
        self.scope_label.setTextFormat(Qt.PlainText)
        self.scope_label.setAlignment(Qt.AlignCenter)
        self.set_scope_indicator(
            'Shared',
            dedicated=False,
            tooltip='Shared output window for tabs without a dedicated output',
        )
        layout.addWidget(self.start_button)
        layout.addWidget(self.selector, 1)
        layout.addWidget(self.scope_label)
        self.selector.currentIndexChanged.connect(self._select_execution)
        self.selector.activated.connect(self._select_execution)
        output.execution_changed.connect(self._update_execution)
        self._update_buttons()

    def set_scope_indicator(self, text, dedicated=False, tooltip=None):
        self._scope_dedicated = bool(dedicated)
        self.scope_label.setText(text or '')
        tip = tooltip or text or ''
        self.scope_label.setToolTip(tip)
        self.scope_label.setStatusTip(tip)
        self.scope_label.setAccessibleName(tip)
        self.scope_label.setVisible(self._scope_dedicated and bool(text))
        self.apply_scope_style(self._scope_colors)

    def apply_scope_style(self, colors=None):
        if colors is not None:
            self._scope_colors = colors
        palette_colors = self._scope_colors or design.defaultColors
        if self._scope_dedicated:
            bg_color = _theme_color(
                palette_colors.get('tab_selected_background', palette_colors.get('window')),
                (70, 70, 70),
            )
            border_color = _theme_color(
                palette_colors.get('tab_selected_border', palette_colors.get('border')),
                (95, 95, 95),
            )
            text_color = _theme_color(
                palette_colors.get('tab_selected_text', palette_colors.get('default')),
                (205, 205, 205),
            )
            bg = 'rgba({}, {}, {}, 165)'.format(
                bg_color.red(), bg_color.green(), bg_color.blue()
            )
            border = 'rgba({}, {}, {}, 180)'.format(
                border_color.red(), border_color.green(), border_color.blue()
            )
        else:
            border_color = _theme_color(
                palette_colors.get('tab_border', palette_colors.get('border')),
                (85, 85, 85),
            )
            text_color = _theme_color(
                palette_colors.get('tab_text', palette_colors.get('comment')),
                (140, 140, 140),
            )
            bg = 'transparent'
            border = 'rgba({}, {}, {}, 110)'.format(
                border_color.red(), border_color.green(), border_color.blue()
            )
        style = (
            'QLabel#outputScopeLabel {{'
            ' color: rgb({tr}, {tg}, {tb});'
            ' background-color: {bg};'
            ' border: 1px solid {border};'
            ' border-radius: 3px;'
            ' padding: 1px 7px;'
            '}}'.format(
                tr=text_color.red(),
                tg=text_color.green(),
                tb=text_color.blue(),
                bg=bg,
                border=border,
            )
        )
        if self.scope_label.styleSheet() != style:
            self.scope_label.setStyleSheet(style)

    def _update_execution(self, index):
        self.selector.blockSignals(True)
        if index < 0:
            self.selector.clear()
            self._query_range = None
            self.start_button.setChecked(False)
        else:
            record = self.output.executions[index]
            text = '#{} · {}'.format(index + 1, execution_summary(record))
            if index == self.selector.count():
                self._query_range = None
                self.selector.addItem(text)
                self.selector.setCurrentIndex(index)
                self.start_button.setChecked(False)
            else:
                self.selector.setItemText(index, text)
        self.selector.blockSignals(False)
        self._update_buttons()

    def _select_execution(self, index):
        self._query_range = None
        self.output.jump_to_execution(index, end=True)
        self.start_button.setChecked(False)
        self._update_buttons()

    def set_query_range(self, start, end, at_start=False):
        self._query_range = (QTextCursor(start), QTextCursor(end))
        for cursor in self._query_range:
            cursor.clearSelection()
            cursor.setKeepPositionOnInsert(True)
        blocked = self.selector.blockSignals(True)
        self.selector.setCurrentIndex(-1)
        self.selector.blockSignals(blocked)
        self.start_button.setChecked(at_start)
        self._update_buttons()

    def _toggle_execution(self, checked):
        if self._query_range is not None:
            cursor = QTextCursor(self._query_range[0 if checked else 1])
            cursor.clearSelection()
            self.output.setTextCursor(cursor)
            self.output.ensureCursorVisible()
        else:
            self.output.jump_to_execution(self.selector.currentIndex(), end=not checked)
        self._update_buttons()

    def _update_buttons(self):
        index = self.selector.currentIndex()
        self.selector.setEnabled(bool(self.selector.count()))
        self.start_button.setEnabled(index >= 0 or self._query_range is not None)
        at_start = self.start_button.isChecked()
        target = 'latest query output' if self._query_range is not None else 'selected execution'
        tip = 'Go to the {} of the {}'.format('end' if at_start else 'start', target)
        self.start_button.setToolTip(tip)
        self.start_button.setStatusTip(tip)
        self.start_button.setAccessibleName(tip)


class OutputHighlighterClass(syntaxHighLighter.PythonHighlighterClass):
    """Output panel highlighter combining Python, MEL rules, and DCC severity prefixes."""

    def __init__(self, document, colors=None):
        super().__init__(document, colors)
        self._maya_error_format = self.getStyle((235, 115, 115), bold=False)
        self._maya_warning_format = self.getStyle(
            self.colors.get('string', (245, 185, 75)),
            bold=False,
        )
        self._maya_result_format = self.getStyle(
            self.colors.get('methods', (120, 190, 205)),
            bold=False,
        )
        self._maya_info_format = self.getStyle(
            self.colors.get('keywords', (152, 195, 121)),
            bold=False,
        )
        self._mel_rules = [
            (
                compiled_re,
                group_index,
                self.getStyle(self.colors.get(color_key, fallback), bold),
            )
            for compiled_re, group_index, color_key, fallback, bold in MelHighlighterClass._OUTPUT_OVERLAY_SPECS
        ]
        self._maya_prefix_formats = (
            ('// Error:', self._maya_error_format),
            ('# Error:', self._maya_error_format),
            ('// Warning:', self._maya_warning_format),
            ('# Warning:', self._maya_warning_format),
            ('// Result:', self._maya_result_format),
            ('# Result:', self._maya_result_format),
            ('// Info:', self._maya_info_format),
            ('# Info:', self._maya_info_format),
        )

    def highlightBlock(self, text):
        stripped = text.lstrip()
        for prefix, fmt in self._maya_prefix_formats:
            if stripped.startswith(prefix):
                self.setFormat(0, len(text), fmt)
                self.setCurrentBlockState(0)
                if ' ' in text or '\t' in text:
                    for match in self.whitespace_regex.finditer(text):
                        start, end = match.span()
                        self.setFormat(start, end - start, self.whitespace_format)
                return
        if stripped.startswith('//'):
            self.setFormat(0, len(text), self.comment_format)
            self.setCurrentBlockState(0)
            if ' ' in text or '\t' in text:
                for match in self.whitespace_regex.finditer(text):
                    start, end = match.span()
                    self.setFormat(start, end - start, self.whitespace_format)
            return
        super().highlightBlock(text)

        if not stripped.startswith('#'):
            for expression, nth, text_format in self._mel_rules:
                for match in expression.finditer(text):
                    index = match.start(nth)
                    length = match.end(nth) - index
                    if length > 0:
                        self.setFormat(index, length, text_format)
            if '//' in text and (' ' in text or '\t' in text):
                for match in self.whitespace_regex.finditer(text):
                    start, end = match.span()
                    self.setFormat(start, end - start, self.whitespace_format)


class outputClass(BaseTextWidgetMixin, QPlainTextEdit):
    execution_changed = Signal(int)
    stop_requested = Signal()
    font_size_changed = Signal(int)

    def __init__(self, theme='Multi Script Editor', settings_dir=None, stop_button=None, isolated=False):
        self.settings_dir = settings_dir
        self._isolated = bool(isolated)
        super(outputClass, self).__init__()
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setReadOnly(True)
        font = QFont(font_name)
        font.setStyleHint(QFont.Monospace)
        font.setFixedPitch(True)
        self.setFont(font)
        self.fs = 14
        default_font = QFont(font_name, self.fs)
        default_font.setStyleHint(QFont.Monospace)
        self.document().setDefaultFont(default_font)
        configure_tab_stops(self)
        self.setMouseTracking(1)
        self.setAcceptDrops(True)
        self._highlight_word_cache = None
        self._execution_generation = 0
        self._active_execution_count = 0
        self._execution_stack = []
        self._discarded = False
        self.executions = []
        self._selection_highlight_timer = QTimer(self)
        self._selection_highlight_timer.setSingleShot(True)
        self._selection_highlight_timer.timeout.connect(
            self._apply_selection_highlight
        )
        self._navigation_highlight_timer = QTimer(self)
        self._navigation_highlight_timer.setSingleShot(True)
        self._navigation_highlight_timer.timeout.connect(self._apply_selection_highlight)
        self.selectionChanged.connect(self._on_selection_changed)
        self.execution_navigation = ExecutionNavigation(self)
        self.execution_navigation.installEventFilter(self)
        if stop_button is None:
            self.stop_button = ExecutionStopButton(self)
            self.stop_button.hide()
            self.stop_button.clicked.connect(self.stop_requested)
        else:
            self.stop_button = stop_button
        self.applyHightLighter(theme)
        self.horizontalScrollBar().installEventFilter(self)
        self.verticalScrollBar().installEventFilter(self)
        self.sync_navigation_font()

    def set_scope(self, text, dedicated=False, tooltip=None):
        self.execution_navigation.set_scope_indicator(
            text,
            dedicated=dedicated,
            tooltip=tooltip,
        )

    def apply_scope_theme(self, colors):
        self.execution_navigation.apply_scope_style(colors)

    def mark_discarded(self):
        self._discarded = True
        if self._active_execution_count <= 0:
            self.deleteLater()

    def set_active_execution_count(self, count):
        self.stop_button.set_active_count(count)

    def setFontSize(self, size):
        if size >= 8:
            prev = self.getFontSize()
            super().setFontSize(size)
            new_size = self.getFontSize()
            if new_size != prev:
                self.font_size_changed.emit(new_size)

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, 'execution_navigation') and event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self.sync_navigation_font()

    def sync_navigation_font(self):
        font = self.font()
        navigation = self.execution_navigation
        navigation.setFont(font)
        for widget in navigation.findChildren(QWidget):
            widget.setFont(font)
        navigation.selector.view().setFont(font)
        if getattr(self, 'stop_button', None) is not None:
            self.stop_button.setFont(font)
        self._layout_execution_navigation()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'execution_navigation'):
            self._layout_execution_navigation()

    def eventFilter(self, watched, event):
        if watched in (self.horizontalScrollBar(), self.verticalScrollBar()) and event.type() in (QEvent.Show, QEvent.Hide):
            self._layout_execution_navigation()
        if watched is getattr(self, 'execution_navigation', None) and event.type() in (
                QEvent.LayoutRequest, QEvent.FontChange, QEvent.StyleChange,
                QEvent.Show, QEvent.Hide):
            self._layout_execution_navigation()
        return super().eventFilter(watched, event)

    def _layout_execution_navigation(self):
        navigation = self.execution_navigation
        height = 0 if navigation.isHidden() else navigation.sizeHint().height()
        bottom = 0 if self.horizontalScrollBar().isVisibleTo(self) else self.horizontalScrollBar().sizeHint().height()
        right = 0 if self.verticalScrollBar().isVisibleTo(self) else self.verticalScrollBar().sizeHint().width()
        if self.viewportMargins().top() != height or self.viewportMargins().bottom() != bottom or self.viewportMargins().right() != right:
            self.setViewportMargins(0, height, right, bottom)
        viewport = self.viewport().geometry()
        navigation.setGeometry(viewport.left(), viewport.top() - height, viewport.width(), height)

    def clear(self):
        self._execution_generation += 1
        self.executions.clear()
        self._navigation_highlight_timer.stop()
        self._highlight_word_cache = None
        self.setExtraSelections([])
        super().clear()
        self.execution_changed.emit(-1)

    def begin_execution(self, start, tab_label, show_timestamps=True, execution_stack=None, comment_prefix='#'):
        self._active_execution_count += 1
        index = len(self.executions)
        cursor = QTextCursor(self.document().lastBlock())
        cursor.setKeepPositionOnInsert(True)
        # Register first: textChanged handlers can start another execution.
        stack = self._execution_stack if execution_stack is None else execution_stack
        record = dict(generation=self._execution_generation, index=index, paused=False,
                      execution_stack=stack, comment_prefix=comment_prefix,
                      start=cursor, end=None, start_chars=self.document().characterCount(),
                      time=start, end_time=None, elapsed=None, success=None,
                      tab_label=tab_label, show_timestamps=show_timestamps)
        self.executions.append(record)
        stack.append((self, record))
        self._update_execution_states(stack, first=(self, record))
        if (show_timestamps and start is not None and not self._discarded
                and record['generation'] == self._execution_generation):
            if comment_prefix == '#':
                banner = '#{} · {} · Start {}'.format(
                    index + 1, tab_label, start.strftime('%H:%M:%S'))
            else:
                banner = '{} #{} · {} · Start {}'.format(
                    comment_prefix, index + 1, tab_label, start.strftime('%H:%M:%S'))
            self.showMessage(banner)
        return record

    @staticmethod
    def _remove_from_execution_stack(record):
        stack = record.pop('execution_stack', None)
        if stack is None:
            return None
        for index, (_, active_record) in enumerate(stack):
            if active_record is record:
                del stack[index]
                break
        return stack

    def _update_execution_states(self, stack, first=None):
        changed = []
        active = [(output, record) for output, record in stack if record['success'] is None]
        for index, (output, record) in enumerate(active):
            paused = index < len(active) - 1
            if record['paused'] != paused:
                record['paused'] = paused
                changed.append((output, record))
        first_record = first[1] if first is not None else None
        if first is not None:
            changed.insert(0, first)
        # Synchronize existing rows before inserting the new row or notifying reentrant slots.
        for output, record in reversed(changed):
            if (not output._discarded and record['generation'] == output._execution_generation
                    and (record['success'] is None or record is first_record)):
                output.execution_navigation._update_execution(record['index'])
        for output, record in changed:
            if (not output._discarded and record['generation'] == output._execution_generation
                    and (record['success'] is None or record is first_record)):
                output.execution_changed.emit(record['index'])

    def finish_execution(self, record, end, elapsed, success):
        stack = None
        notified = False
        try:
            stack = self._remove_from_execution_stack(record)
            if self._discarded or record['generation'] != self._execution_generation:
                return
            record.update(end_time=end, elapsed=elapsed, success=success, paused=False)
            # Synchronize the finished row before inserting the footer so reentrant
            # textChanged slots do not observe a completed run still marked Running.
            self.execution_navigation._update_execution(record['index'])
            block = self.document().lastBlock()
            if record['show_timestamps'] and (end is not None or elapsed is not None):
                cursor = QTextCursor(block)
                cursor.setKeepPositionOnInsert(True)
                comment_prefix = record.get('comment_prefix', '#')
                if comment_prefix == '#':
                    footer = '#{} · {}\n'.format(record['index'] + 1, execution_summary(record))
                else:
                    footer = '{} #{} · {}\n'.format(comment_prefix, record['index'] + 1, execution_summary(record))
                self.showMessage(footer)
            elif self.document().characterCount() <= record.get('start_chars', 0):
                # Silent runs with hidden timestamps and disabled code echo produce no output block.
                record['start'] = None
                cursor = None
            else:
                if not block.text() and block.previous().isValid():
                    block = block.previous()
                cursor = QTextCursor(block)
                cursor.setKeepPositionOnInsert(True)
            # textChanged can clear or discard the output while the footer is inserted.
            if self._discarded or record['generation'] != self._execution_generation:
                return
            record['end'] = cursor
            if stack is not None:
                notified = True
                self._update_execution_states(stack, first=(self, record))
            else:
                self.execution_changed.emit(record['index'])
        finally:
            if stack is None:
                stack = self._remove_from_execution_stack(record)
            if stack is not None and not notified:
                self._update_execution_states(stack)
            # Keep the active execution guard until all reentrant notifications unwind.
            self._active_execution_count = max(0, self._active_execution_count - 1)
            if self._discarded and self._active_execution_count == 0:
                self.deleteLater()

    def jump_to_execution(self, index, end=False):
        if not 0 <= index < len(self.executions):
            return
        record = self.executions[index]
        if (record['success'] is None
                and self.document().characterCount() <= record.get('start_chars', 0)):
            return
        cursor = record['end' if end else 'start']
        if cursor is None and end and record['success'] is None:
            block = self.document().lastBlock()
            if not block.text() and block.previous().isValid():
                block = block.previous()
            cursor = QTextCursor(block)
        if cursor is None:
            return
        cursor = QTextCursor(cursor.block())
        self.setTextCursor(cursor)
        self.centerCursor()
        selection = QTextEdit.ExtraSelection()
        selection.cursor = QTextCursor(cursor)
        color = self.palette().highlight().color()
        color.setAlpha(90)
        selection.format.setBackground(color)
        selection.format.setProperty(QTextFormat.FullWidthSelection, True)
        self._highlight_word_cache = None
        self.setExtraSelections([selection])
        self._navigation_highlight_timer.start(900)

    def _on_selection_changed(self):
        self._selection_highlight_timer.start(75)

    def _apply_selection_highlight(self):
        if self._navigation_highlight_timer.isActive():
            return
        cursor = self.textCursor()
        if cursor.hasSelection():
            text = cursor.selectedText()
            if text and '\u2029' not in text and text.strip():
                self.highlight_word(text)
            else:
                self.highlight_word("")
        else:
            self.highlight_word("")

    def _highlight_occurrences_enabled(self):
        action = getattr(
            self.window(),
            'highlightAllOccurrences_act',
            None,
        )
        if action is not None:
            return action.isChecked()
        data = SettingsModel(owner=self).read_settings() or {}
        return data.get('highlight_all_occurrences', True)

    def highlight_word(self, word):
        doc = self.document()
        highlight_all = (
            bool(word)
            and self._highlight_occurrences_enabled()
        )
        cache_key = (word, doc.revision(), highlight_all)
        if cache_key == self._highlight_word_cache:
            return

        selections = []
        if highlight_all:
            cursor = QTextCursor(doc)
            highlight_color = QColor(128, 128, 255, 180)
            max_occurrences = 500
            while len(selections) < max_occurrences:
                cursor = doc.find(word, cursor)
                if cursor.isNull():
                    break
                sel = QTextEdit.ExtraSelection()
                sel.cursor = cursor
                sel.format.setBackground(highlight_color)
                selections.append(sel)
        self.setExtraSelections(selections)
        self._highlight_word_cache = cache_key

    def showMessage(self, msg):
        if self._discarded:
            return
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(str(msg)+'\n')
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def showMessages(self, messages):
        """Append a batch of messages in one edit block while preserving scroll if scrolled up."""
        if self._discarded or not messages:
            return
        sb = self.verticalScrollBar()
        was_at_bottom = sb.value() >= sb.maximum() - 4
        prev_scroll = sb.value()
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        cursor.beginEditBlock()
        cursor.insertText('\n'.join(str(m) for m in messages) + '\n')
        cursor.endEditBlock()
        if was_at_bottom:
            self.setTextCursor(cursor)
            self.ensureCursorVisible()
        else:
            sb.setValue(prev_scroll)

    def _populate_output_context_menu(self, menu, main_window):
        if hasattr(main_window, 'menubar'):
            menubar_font = None
            menubar_style = None
            try:
                menubar_font = main_window.menubar.font()
                menubar_style = main_window.menubar.styleSheet()
            except RuntimeError:
                pass
            if menubar_font is not None:
                menu.setFont(menubar_font)
            if menubar_style is not None:
                menu.setStyleSheet(menubar_style)

        first_action = menu.actions()[0] if menu.actions() else None
        cursor = self.textCursor()
        insert_before = first_action
        if cursor.hasSelection():
            selected_text = cursor.selectedText().replace('\u2029', '\n')
            action = QAction("Selection to tab", menu)
            action.setStatusTip("Copy the selected output text to a new tab")
            action.setToolTip(action.statusTip())
            if 'save_output_to_tab' in icons:
                action.setIcon(QIcon(icons['save_output_to_tab']))

            def create_selection_tab():
                current_time = time.strftime("%H:%M:%S")
                tab_name = f"selection {current_time}"
                if hasattr(main_window, 'tab') and hasattr(main_window.tab, 'addNewTab'):
                    curr_idx = main_window.tab.currentIndex()
                    insert_idx = curr_idx + 1 if curr_idx >= 0 else None
                    main_window.tab.addNewTab(
                        tab_name,
                        selected_text,
                        insert_index=insert_idx,
                    )

            action.triggered.connect(create_selection_tab)
            if first_action:
                menu.insertAction(first_action, action)
                insert_before = first_action
            else:
                menu.addAction(action)

        output_to_tab = QAction("Output to tab", menu)
        output_to_tab.setStatusTip("Copy the output panel text to a new tab")
        output_to_tab.setToolTip(output_to_tab.statusTip())
        if 'save_output_to_tab' in icons:
            output_to_tab.setIcon(QIcon(icons['save_output_to_tab']))
        if hasattr(main_window, 'saveOutputToTab'):
            output_to_tab.triggered.connect(main_window.saveOutputToTab)

        save_output = QAction("Save output to...", menu)
        save_output.setStatusTip("Save the output panel text to a file")
        save_output.setToolTip(save_output.statusTip())
        if 'save_output_as' in icons:
            save_output.setIcon(QIcon(icons['save_output_as']))
        if hasattr(main_window, 'saveOutputAs'):
            save_output.triggered.connect(main_window.saveOutputAs)

        if first_action:
            menu.insertAction(insert_before, output_to_tab)
            menu.insertAction(insert_before, save_output)
            menu.insertSeparator(first_action)
        else:
            menu.addAction(output_to_tab)
            menu.addAction(save_output)

    def contextMenuEvent(self, event):
        global_pos = event.globalPos() if hasattr(event, 'globalPos') else QCursor.pos()
        main_window = self.window()
        if not hasattr(main_window, 'menubar') and getattr(self, 'p', None) is not None:
            main_window = self.p
        try:
            menu = self.createStandardContextMenu()
        except RuntimeError:
            menu = None
        if menu is not None:
            try:
                self._populate_output_context_menu(menu, main_window)
            except RuntimeError:
                try:
                    menu.deleteLater()
                except RuntimeError:
                    pass
                menu = None
        used_fallback = False
        if menu is None:
            menu = self._build_fallback_context_menu()
            self._populate_output_context_menu(menu, main_window)
            used_fallback = True

        self._active_context_menu = menu
        try:
            try:
                menu.exec_(global_pos)
            except RuntimeError:
                if used_fallback:
                    return
                try:
                    menu.deleteLater()
                except RuntimeError:
                    pass
                menu = self._build_fallback_context_menu()
                self._populate_output_context_menu(menu, main_window)
                self._active_context_menu = menu
                try:
                    menu.exec_(global_pos)
                except RuntimeError:
                    return
        finally:
            self._active_context_menu = None
            try:
                menu.deleteLater()
            except RuntimeError:
                pass

    def search(self, text=None, case_sensitive=False):
        if text:
            if not hasattr(self, 'lastSearch'):
                self.lastSearch = [text, 0, case_sensitive]

            if text == self.lastSearch[0] and case_sensitive == self.lastSearch[2]:
                self.lastSearch[1] += 1
            else:
                self.lastSearch = [text, 0, case_sensitive]

            options = QTextDocument.FindCaseSensitively if case_sensitive else QTextDocument.FindFlags()
            found = self.find(text, options)
            if not found:
                cursor = self.textCursor()
                cursor.movePosition(QTextCursor.Start)
                self.setTextCursor(cursor)
                self.find(text, options)

    def wheelEvent(self, event):
        if event.modifiers() == Qt.ControlModifier:
            delta = event.angleDelta().y() if hasattr(event, 'angleDelta') else event.delta()
            if delta > 0:
                self.changeFontSize(True)
            else:
                self.changeFontSize(False)
        QPlainTextEdit.wheelEvent(self, event)

    def applyHightLighter(self, theme=None, qss=None, colors=None):
        self.blockSignals(True)
        if colors is None and (theme or not theme == 'Multi Script Editor'):
            colors = design.getColors(theme, owner=self)
        previous = getattr(self, 'hgl', None)
        if previous is None or getattr(self, '_applied_highlighter_colors', None) != colors:
            if previous is not None:
                previous.setDocument(None)
                previous.deleteLater()
            self.hgl = OutputHighlighterClass(self.document(), colors)
            self._applied_highlighter_colors = dict(colors) if isinstance(colors, dict) else colors
        st = qss if qss is not None else design.editorStyle(theme, owner=self)
        if self.styleSheet() != st:
            self.setStyleSheet(st)
        if hasattr(self, 'execution_navigation'):
            self.apply_scope_theme(colors)
        self.blockSignals(False)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            QPlainTextEdit.dragEnterEvent(self, event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            QPlainTextEdit.dragMoveEvent(self, event)

    def dragLeaveEvent(self, event):
        event.accept()
        QPlainTextEdit.dragLeaveEvent(self, event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            main_window = self.window()
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = url.toLocalFile()
                    if os.path.isfile(file_path):
                        if hasattr(main_window, 'openRecentFile'):
                            main_window.openRecentFile(file_path)
            return
        QPlainTextEdit.dropEvent(self, event)
