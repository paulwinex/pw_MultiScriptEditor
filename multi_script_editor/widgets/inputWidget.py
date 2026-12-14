import os
import io
import re
import tokenize
import webbrowser
from bisect import bisect_right

from multi_script_editor import managers
from multi_script_editor.core import line_operations
from multi_script_editor.core.base_text_widget import BaseTextWidgetMixin, configure_tab_stops, resolve_font_family
from multi_script_editor.core.language_registry import COMPLETION_EXTENSIONS, PYTHON_COMPLETION_EXTENSIONS, get_language_spec
from multi_script_editor.core.mel_autocomplete import MelAutocompleteProvider
from multi_script_editor.core.multi_cursor import MultiCursorManager
from multi_script_editor.core.search_service import SearchService
from multi_script_editor.core.settings_model import FileStateModel, SettingsModel
from multi_script_editor.vendor.Qt.QtCore import QPoint, Qt, QTimer, Signal
from multi_script_editor.vendor.Qt.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QKeySequence,
    QTextBlockUserData,
    QTextCursor,
    QTextFormat,
)
from multi_script_editor.vendor.Qt.QtWidgets import QAction, QApplication, QMessageBox, QPlainTextEdit, QTextEdit
from multi_script_editor.widgets import completeWidget
from multi_script_editor.widgets.bookmarkWidget import BookmarkWidget
from multi_script_editor.widgets.clipboardWidget import ClipboardManager, ClipboardWidget
from multi_script_editor.widgets.markdown_preview import MarkdownPreviewEdit
from multi_script_editor.widgets.message_box_utils import enable_message_box_keyboard_navigation
from multi_script_editor.widgets.pythonSyntax import design, extraSyntaxes, syntaxHighLighter

addEndBracket = True

indentLen = 4
minimumFontSize = 8
escapeButtons = [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Delete, Qt.Key_Insert, Qt.Key_Escape]
font_name = 'Consolas'

QUOTED_TEXT_PATTERN = re.compile(
    r"('''[\s\S]*?'''|\"\"\"[\s\S]*?\"\"\"|"
    r"'(?:[^\\']|\\.)*?'|\"(?:[^\\\"]|\\.)*?\")"
)


class BlockUserData(QTextBlockUserData):
    def __init__(self):
        super(BlockUserData, self).__init__()
        self.folded = False
        self.bookmarked = False


class inputClass(BaseTextWidgetMixin, QPlainTextEdit):
    executeSignal = Signal()
    messageSignal = Signal(str)

    def __init__(self, parent, desk=None, file_extension=None):

        # https://github.com/davidhalter/jedi
        # http://jedi.jedidjah.ch/en/latest/
        super(inputClass, self).__init__(parent)

        self.setMouseTracking(True)  # Enable mouse tracking

        self.p = parent
        self.desk = desk
        self.search_service = SearchService(self)
        self.multi_cursor_manager = MultiCursorManager(self)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        if managers.context == 'hou':
            self.setCursorWidth(2)
        font = QFont(font_name)
        font.setStyleHint(QFont.Monospace)
        font.setFixedPitch(True)
        default_font = QFont(font_name, minimumFontSize)
        default_font.setStyleHint(QFont.Monospace)
        self.document().setDefaultFont(default_font)
        configure_tab_stops(self)
        self.setAcceptDrops(True)
        self.fs = 12
        self.completer = completeWidget.completeMenuClass(parent, self)
        self._highlight_color_cache = None
        self._last_highlight_cursor_state = None
        self._last_highlight_multi_selections = None
        self.data = (
            getattr(parent, '_current_settings', None)
            or SettingsModel(owner=self).read_settings()
        )
        theme_name = self.data.get('theme')
        theme_colors = getattr(parent, '_current_colors_cache', None)
        theme_style = getattr(parent, '_current_editor_style_cache', None)
        self.applyHightLighter(
            theme_name,
            ext=file_extension,
            colors=theme_colors,
            style=theme_style,
        )
        font_data = theme_colors.get('font') if theme_colors else None
        self.set_start_font(font_data or self.data.get('font'))
        self.highlight_current_line()

        # Performance optimization: Use a debounced timer for jedi autocompletion parsing to prevent UI lag on fast typing
        self.autocomplete_timer = QTimer(self)
        self.autocomplete_timer.setSingleShot(True)
        self.autocomplete_timer.timeout.connect(self.parseText)
        self.syntax_errors = {}

        self.open_browser_preview_action = QAction(
            "Open in browser / Markdown Preview",
            self,
        )
        self.open_browser_preview_action.setShortcut(
            QKeySequence("Ctrl+Alt+Shift+B")
        )
        self.open_browser_preview_action.setShortcutContext(
            Qt.WidgetShortcut
        )
        self.open_browser_preview_action.triggered.connect(
            self.open_browser_or_markdown_preview
        )
        self.addAction(self.open_browser_preview_action)

        self._lint_timer = QTimer(self)
        self._lint_timer.setSingleShot(True)
        self._lint_timer.timeout.connect(self.runLinter)
        self._last_lint_key = None

        self._occurrence_selection_timer = QTimer(self)
        self._occurrence_selection_timer.setSingleShot(True)
        self._occurrence_selection_timer.timeout.connect(
            self._apply_auto_select_all_occurrences
        )

        self.textChanged.connect(self._on_text_changed)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.cursorPositionChanged.connect(self.ensure_current_line_visible)
        self.cursorPositionChanged.connect(self._cancel_pending_autocomplete)

        self.selectionChanged.connect(self.auto_select_all_occurrences)
        self.selectionChanged.connect(self._cancel_pending_autocomplete)

        # Flag to prevent recursion
        self._is_auto_selecting = False
        self._is_undo_redo = False
        self._line_move_history = []
        self.document().undoAvailable.connect(self._on_undo_availability_changed)

        self.folding_regions = {}
        self._folding_region_starts = []
        self.folding_timer = QTimer(self)
        self.folding_timer.setSingleShot(True)
        self.folding_timer.timeout.connect(self.on_folding_timer_timeout)
        self.recompute_folding_regions()
        self.document().contentsChange.connect(
            self._on_folding_contents_change
        )

        # Initialize Clipboard Manager
        self.clipboard_manager = ClipboardManager.for_owner(self)
        if not (
            getattr(self.p, '_isolated', False)
            or getattr(getattr(self.p, 'p', None), '_isolated', False)
        ):
            self.clipboard_manager.init()

    def _on_text_changed(self):
        self._document_text_cache = None
        self._lint_timer.start(500)
        self._cancel_pending_autocomplete()

    def _schedule_autocomplete(self):
        ext = self._current_file_extension()
        cursor = self.textCursor()
        prefix_cursor = QTextCursor(cursor.block())
        prefix_cursor.setPosition(cursor.position(), QTextCursor.KeepAnchor)
        source = prefix_cursor.selectedText()
        if ext == '.mel':
            if MelAutocompleteProvider.is_in_comment_or_string(source):
                return
            if re.search(r'(?:^|[^\w$-])\d+(?:\.\d*)?$', source):
                return
        else:
            # Reuse the highlighter's multiline state instead of rescanning the document.
            state = cursor.block().previous().userState()
            if state in (1, 2):
                source = ("'''" if state == 1 else '"""') + source
            end = (1, len(source))
            key_get = re.search(r'''\.get\(\s*['"][^'"\n]*$''', source)
            previous = None
            try:
                for token in tokenize.generate_tokens(io.StringIO(source).readline):
                    if token.type == tokenize.COMMENT:
                        if token.start[0] == 1:
                            return
                    if token.type == tokenize.ERRORTOKEN and token.string in ('"', "'"):
                        if not key_get and (previous is None or previous.string != '['):
                            return
                        break
                    if token.type == tokenize.STRING and token.end == end:
                        return
                    if token.type == tokenize.NUMBER and token.end == end:
                        return
                    if token.type not in (tokenize.INDENT, tokenize.DEDENT, tokenize.NL,
                                          tokenize.NEWLINE, tokenize.ENDMARKER):
                        previous = token
            except (tokenize.TokenError, IndentationError) as error:
                # An unfinished multiline string is prose; unfinished brackets are code.
                if 'multi-line string' in str(error) or 'unterminated string' in str(error):
                    if not key_get and not re.search(r'''\[\s*['"][^'"\n]*$''', source):
                        return
        if self.textCursor().hasSelection():
            return
        if getattr(self, '_suppress_autocomplete', False):
            return
        if (
            hasattr(self, 'multi_cursor_manager')
            and self.multi_cursor_manager.has_cursors()
        ):
            return
        if getattr(self, '_is_undo_redo', False):
            return
        if (
            hasattr(self.p, 'autocomplete_act')
            and not self.p.autocomplete_act.isChecked()
        ):
            return
        if (
            hasattr(self.p, '_presenter')
            and ext not in COMPLETION_EXTENSIONS
        ):
            return
        self.autocomplete_timer.start(200)

    def _cancel_pending_autocomplete(self):
        self._autocomplete_request_token = None
        presenter = getattr(getattr(self, 'p', None), '_presenter', None)
        cancel = getattr(presenter, 'cancel_autocomplete', None)
        if cancel is not None:
            cancel(self)
        timer = getattr(self, 'autocomplete_timer', None)
        if timer is not None:
            timer.stop()
        self._skip_autocomplete_once = False
        completer = getattr(self, 'completer', None)
        if completer is not None:
            completer.hide()
            tooltip = getattr(completer, 'doc_tooltip', None)
            if tooltip is not None:
                tooltip.hide()

    @staticmethod
    def _folding_signature(text):
        content = text.lstrip()
        if not content:
            return None
        return len(text) - len(content)

    def _on_folding_contents_change(
        self,
        position,
        _chars_removed,
        chars_added,
    ):
        signatures = getattr(self, '_folding_signatures', ())
        doc = self.document()
        if doc.blockCount() != len(signatures):
            self.folding_timer.start(200)
            return

        start_block = doc.findBlock(position)
        end_position = min(
            position + max(chars_added, 1),
            doc.characterCount() - 1,
        )
        end_block = doc.findBlock(end_position)
        block = start_block
        while block.isValid():
            if (
                self._folding_signature(block.text())
                != signatures[block.blockNumber()]
            ):
                self.folding_timer.start(200)
                return
            if block == end_block:
                break
            block = block.next()

    def recompute_folding_regions(self):
        doc = self.document()
        block_count = doc.blockCount()
        folding_timer = getattr(self, 'folding_timer', None)
        if folding_timer is not None:
            folding_timer.stop()

        # 1. Determine indentation of each block
        indents = []
        empty_lines = []
        signatures = []
        last_indent = 0
        visibility_update_needed = False
        block = doc.firstBlock()
        while block.isValid():
            text = block.text()
            signature = self._folding_signature(text)
            signatures.append(signature)
            if signature is None:
                indents.append(last_indent)
                empty_lines.append(True)
            else:
                leading = signature
                indents.append(leading)
                empty_lines.append(False)
                last_indent = leading

            data = block.userData()
            visibility_update_needed = (
                visibility_update_needed
                or not block.isVisible()
                or bool(data and getattr(data, 'folded', False))
            )
            block = block.next()

        # 2. Find folding regions
        next_lower_or_equal = [block_count] * block_count
        stack = []
        for i in range(block_count - 1, -1, -1):
            indent_current = indents[i]
            while stack and indents[stack[-1]] > indent_current:
                stack.pop()
            if stack:
                next_lower_or_equal[i] = stack[-1]
            stack.append(i)

        folding_regions = {}
        for i in range(block_count - 1):
            indent_current = indents[i]
            next_idx = i + 1
            indent_next = indents[next_idx]
            if indent_next <= indent_current:
                continue

            end_idx = next_lower_or_equal[i] - 1

            # Leave up to 2 trailing empty lines unfolded
            empty_count = 0
            while end_idx > i + 1 and empty_count < 2:
                if empty_lines[end_idx]:
                    end_idx -= 1
                    empty_count += 1
                else:
                    break

            folding_regions[i] = (i + 1, end_idx)

        self.folding_regions = folding_regions
        self._folding_region_starts = list(folding_regions)
        self._folding_signatures = signatures
        self._folding_visibility_update_needed = visibility_update_needed

    def _fold_region_for_line(self, line_number):
        starts = self._folding_region_starts
        index = bisect_right(starts, line_number) - 1
        while index >= 0:
            region_start = starts[index]
            _, region_end = self.folding_regions[region_start]
            if line_number <= region_end:
                return region_start
            index -= 1
        return -1

    def apply_folding_visibility(self):
        self.setUpdatesEnabled(False)
        try:
            doc = self.document()
            hide_until = -1
            visibility_changed = False
            block_num = 0
            block = doc.firstBlock()

            while block.isValid():
                should_be_visible = block_num > hide_until
                if block.isVisible() != should_be_visible:
                    block.setVisible(should_be_visible)
                    visibility_changed = True

                region = self.folding_regions.get(block_num)
                if should_be_visible and region:
                    data = block.userData()
                    if data and getattr(data, 'folded', False):
                        _, end_idx = region
                        if end_idx > hide_until:
                            hide_until = end_idx

                block = block.next()
                block_num += 1

            if visibility_changed:
                doc.markContentsDirty(0, doc.characterCount())
        finally:
            self.setUpdatesEnabled(True)
            self.viewport().update()

        # Ensure the cursor is visible (never stranded on a hidden line)
        cursor = self.textCursor()
        if not cursor.block().isVisible():
            curr_block = cursor.block()
            while curr_block.isValid() and not curr_block.isVisible():
                curr_block = curr_block.previous()
            if curr_block.isValid():
                new_cursor = self.textCursor()
                new_cursor.setPosition(curr_block.position())
                self.setTextCursor(new_cursor)

        # Update line number bar if present
        if hasattr(self.parent(), 'lineNum'):
            self.parent().lineNum.update()
        elif hasattr(self, 'parentWidget') and hasattr(self.parentWidget(), 'lineNum'):
            self.parentWidget().lineNum.update()

    def ensure_current_line_visible(self):
        cursor = self.textCursor()
        block = cursor.block()
        if not block.isValid():
            return

        block_num = block.blockNumber()
        if not block.isVisible():
            doc = self.document()
            changed = False
            for parent_idx, (start_idx, end_idx) in self.folding_regions.items():
                if start_idx <= block_num <= end_idx:
                    parent_block = doc.findBlockByNumber(parent_idx)
                    if parent_block.isValid():
                        data = parent_block.userData()
                        if data and getattr(data, 'folded', False):
                            data.folded = False
                            changed = True
            if changed:
                self.apply_folding_visibility()

    def fold_current(self):
        cursor = self.textCursor()
        curr_block_num = cursor.blockNumber()
        target_block_num = self._fold_region_for_line(curr_block_num)

        if target_block_num != -1:
            doc = self.document()
            block = doc.findBlockByNumber(target_block_num)
            if block.isValid():
                data = block.userData()
                if not data:
                    data = BlockUserData()
                    block.setUserData(data)
                data.folded = True
                self.apply_folding_visibility()

    def unfold_current(self):
        cursor = self.textCursor()
        curr_block_num = cursor.blockNumber()
        target_block_num = self._fold_region_for_line(curr_block_num)

        if target_block_num != -1:
            doc = self.document()
            block = doc.findBlockByNumber(target_block_num)
            if block.isValid():
                data = block.userData()
                if data:
                    data.folded = False
                    self.apply_folding_visibility()

    def toggle_fold(self, block_num, recursive=False):
        doc = self.document()
        block = doc.findBlockByNumber(block_num)
        if not block.isValid():
            return

        data = block.userData()
        if not data:
            data = BlockUserData()
            block.setUserData(data)

        new_state = not data.folded
        data.folded = new_state

        if recursive and block_num in self.folding_regions:
            start_idx, end_idx = self.folding_regions[block_num]
            first = bisect_right(self._folding_region_starts, start_idx - 1)
            last = bisect_right(self._folding_region_starts, end_idx)
            for child_idx in self._folding_region_starts[first:last]:
                child_block = doc.findBlockByNumber(child_idx)
                if child_block.isValid():
                    child_data = child_block.userData()
                    if not child_data:
                        child_data = BlockUserData()
                        child_block.setUserData(child_data)
                    child_data.folded = new_state

        self.apply_folding_visibility()
        self.save_file_state()

    def get_folded_blocks(self):
        folded = []
        block = self.document().firstBlock()
        block_number = 0
        while block.isValid():
            data = block.userData()
            if data and getattr(data, 'folded', False):
                folded.append(block_number)
            block = block.next()
            block_number += 1
        return ",".join(str(x) for x in folded)

    def set_folded_blocks(self, folded_data):
        if not folded_data:
            return
        try:
            folded_list = [int(x) for x in str(folded_data).split(',') if x.strip().isdigit()]
        except (TypeError, ValueError):
            return
        doc = self.document()
        for i in folded_list:
            block = doc.findBlockByNumber(i)
            if block.isValid():
                data = block.userData()
                if not data:
                    data = BlockUserData()
                    block.setUserData(data)
                data.folded = True
        self.apply_folding_visibility()

    def fold_all(self):
        doc = self.document()
        for i in self.folding_regions.keys():
            block = doc.findBlockByNumber(i)
            if block.isValid():
                data = block.userData()
                if not data:
                    data = BlockUserData()
                    block.setUserData(data)
                data.folded = True
        self.apply_folding_visibility()
        self.save_file_state()

    def unfold_all(self):
        doc = self.document()
        for i in self.folding_regions.keys():
            block = doc.findBlockByNumber(i)
            if block.isValid():
                data = block.userData()
                if data:
                    data.folded = False
        self.apply_folding_visibility()
        self.save_file_state()

    def on_folding_timer_timeout(self):
        self.recompute_folding_regions()
        if self._folding_visibility_update_needed:
            self.apply_folding_visibility()

    def set_start_font(self, font_d=None):
        if not font_d:
            self.data = SettingsModel(owner=self).read_settings()
            theme_name = self.data.get('theme', 'Multi Script Editor')
            colors = design.getColors(theme_name, owner=self)
            font_d = colors.get('font')
            if not font_d:
                font_d = self.data.get('font', {})
        family = font_d.get('family', 'monospace')
        pointSize = font_d.get('pointSize', 10)
        italic = font_d.get('italic', False)
        weight = font_d.get('weight', 1.0)


        family = resolve_font_family(family)
        font_key = (family, pointSize, italic, weight)
        if getattr(self, '_applied_start_font_key', None) == font_key:
            return

        editor_font = QFont(family, pointSize, weight, italic)
        editor_font.setStyleHint(QFont.Monospace)
        self.blockSignals(True)
        self.setFont(editor_font)
        self._applied_start_font_key = font_key
        if hasattr(self, 'fs'):
            self.fs = pointSize
        self.blockSignals(False)

    def setFont(self, font):
        self._applied_start_font_key = None
        super(inputClass, self).setFont(font)
        if hasattr(self, 'completer') and self.completer:
            use_theme_font = True
            colors = {}
            if hasattr(self, 'p') and self.p and hasattr(self.p, '_current_colors_cache'):
                colors = self.p._current_colors_cache
                use_theme_font = colors.get('use_theme_font_on_completer', True)
            if use_theme_font:
                new_font = QFont(font)
            else:
                new_font = QApplication.font("QListWidget")

            if 'completer_text_size' in colors:
                new_font.setPointSize(max(1, int(colors['completer_text_size'])))
            else:
                new_font.setPointSize(max(1, int(font.pointSize() * 0.9)))

            self.completer.setFont(new_font)
            if hasattr(self.completer, 'doc_tooltip') and self.completer.doc_tooltip:
                self.completer.doc_tooltip.setFont(new_font)

    def focusOutEvent(self, event):
        QPlainTextEdit.focusOutEvent(self,event)
        QTimer.singleShot(10, self._check_focus_loss)

    def _check_focus_loss(self):
        focus_w = QApplication.focusWidget()
        main_window = self.window()

        # Hide symbol widget if focus didn't move to it
        is_symbol = False
        if hasattr(main_window, 'symbol_widget') and main_window.symbol_widget:
            if focus_w and (focus_w == main_window.symbol_widget or main_window.symbol_widget.isAncestorOf(focus_w)):
                is_symbol = True

        if not is_symbol and hasattr(main_window, 'symbol_widget') and main_window.symbol_widget:
            main_window.symbol_widget.hide()

        # Hide completer and docstrings
        is_completer = False
        if hasattr(self, 'completer') and self.completer:
            if focus_w and (focus_w == self.completer or self.completer.isAncestorOf(focus_w) or focus_w == getattr(self.completer, 'doc_tooltip', None)):
                is_completer = True

        if not is_completer and focus_w is not self:
            self._cancel_pending_autocomplete()

    def hideEvent(self, event):
        self._cancel_pending_autocomplete()
        self.completer.updateCompleteList()
        try:
            QPlainTextEdit.hideEvent(self,event)
        except Exception:
            pass

    _HIGHLIGHTER_CLASSES = {
        'PythonHighlighterClass': syntaxHighLighter.PythonHighlighterClass,
        'JavascriptHighlighterClass': extraSyntaxes.JavascriptHighlighterClass,
        'HtmlHighlighterClass': extraSyntaxes.HtmlHighlighterClass,
        'YamlHighlighterClass': extraSyntaxes.YamlHighlighterClass,
        'MarkdownHighlighterClass': extraSyntaxes.MarkdownHighlighterClass,
        'CssHighlighterClass': extraSyntaxes.CssHighlighterClass,
        'TextHighlighterClass': extraSyntaxes.TextHighlighterClass,
        'LogHighlighterClass': extraSyntaxes.LogHighlighterClass,
        'UsdHighlighterClass': extraSyntaxes.UsdHighlighterClass,
        'JsonHighlighterClass': extraSyntaxes.JsonHighlighterClass,
        'BatchHighlighterClass': extraSyntaxes.BatchHighlighterClass,
        'BashHighlighterClass': extraSyntaxes.BashHighlighterClass,
        'IniHighlighterClass': extraSyntaxes.IniHighlighterClass,
        'MelHighlighterClass': extraSyntaxes.MelHighlighterClass,
    }

    def _get_highlighter_config(self, ext):
        spec = get_language_spec(ext)
        if spec is not None:
            highlighter_class = self._HIGHLIGHTER_CLASSES.get(
                spec.highlighter_name,
                syntaxHighLighter.PythonHighlighterClass,
            )
            return highlighter_class, spec.comment_prefix, spec.comment_suffix
        return syntaxHighLighter.PythonHighlighterClass, '#', ''

    def applyHightLighter(
        self,
        theme=None,
        ext=None,
        colors=None,
        style=None,
    ):
        self.blockSignals(True)
        if colors is None:
            colors = design.getColors(theme, owner=self)
        if self.completer:
            self.completer.updateStyle(colors, style=style)
        self._highlight_color_cache = colors.get('highlight_line', (85,85,85)) if colors else None
        self._line_num_text_cache = colors.get('line_num_text', colors.get('tab_selected_text', (200,200,200))) if colors else None
        self._line_num_size_cache = colors.get('line_numbers_text_size', None) if colors else None
        if not ext:
            parent = self.parent()
            if hasattr(parent, 'effective_extension'):
                ext = parent.effective_extension() or None
            elif hasattr(parent, 'file_path') and parent.file_path:
                ext = os.path.splitext(parent.file_path)[1]

        highlighter_class, self.comment_prefix, self.comment_suffix = self._get_highlighter_config(ext)
        colors_snapshot = dict(colors) if isinstance(colors, dict) else colors
        highlighter_key = (highlighter_class, colors_snapshot)
        previous = getattr(self, 'hgl', None)
        if previous is None or getattr(self, '_applied_highlighter_key', None) != highlighter_key:
            if previous is not None:
                previous.setDocument(None)
                previous.deleteLater()
            self.hgl = highlighter_class(self.document(), colors)
            self._applied_highlighter_key = highlighter_key
        st = design.editorStyle(theme, owner=self) if style is None else style
        if self.styleSheet() != st:
            self.setStyleSheet(st)
        self.blockSignals(False)
        self.highlight_current_line()

    def applyPreviewStyle(self, colors):
        self.blockSignals(True)
        self._highlight_color_cache = colors.get('highlight_line', (85,85,85)) if colors else None
        self._line_num_text_cache = colors.get('line_num_text', colors.get('tab_selected_text', (200,200,200))) if colors else None
        self._line_num_size_cache = colors.get('line_numbers_text_size', None) if colors else None
        previous = getattr(self, 'hgl', None)
        if previous is not None:
            previous.setDocument(None)
            previous.deleteLater()
        self._applied_highlighter_key = None
        self.hgl = syntaxHighLighter.PythonHighlighterClass(self.document(), colors)
        qss = design.applyColorToMainStyle(colors)
        self.setStyleSheet(qss)
        self.completer.setStyleSheet(qss)
        self.blockSignals(False)
        self.highlight_current_line()

    def _current_file_extension(self):
        file_path = getattr(self, 'file_path', None)
        parent = self.parent()
        if not file_path:
            file_path = getattr(parent, 'file_path', None)
        if file_path:
            return os.path.splitext(file_path)[1].lower()
        if hasattr(parent, 'effective_extension'):
            effective_ext = parent.effective_extension()
            if effective_ext:
                return effective_ext
        return '.py'

    def _document_text(self):
        revision = self.document().revision()
        cached = getattr(self, '_document_text_cache', None)
        if cached is not None and cached[0] == revision:
            return cached[1]
        text = self.toPlainText()
        self._document_text_cache = (revision, text)
        return text

    def parseText(self, force=False):
        if self.completer:
            if self.textCursor().hasSelection() or self.multi_cursor_manager.has_cursors():
                self._cancel_pending_autocomplete()
                return
            if not force and hasattr(self.p, 'autocomplete_act') and not self.p.autocomplete_act.isChecked():
                self.completer.hide()
                return
            if getattr(self, '_suppress_autocomplete', False) and not force:
                self.completer.hide()
                return
            if getattr(self, '_skip_autocomplete_once', False):
                self._skip_autocomplete_once = False
                self.completer.hide()
                return
            tc = self.textCursor()
            pos = tc.position()
            pos_in_block = tc.positionInBlock()
            block_text = tc.block().text()
            ext = self._current_file_extension()
            trigger_pattern = '[a-zA-Z0-9_$-]' if ext == '.mel' else '[a-zA-Z0-9_.]'
            should_complete = force or (
                pos > 0
                and pos_in_block > 0
                and re.match(trigger_pattern, block_text[pos_in_block - 1])
            )

            if should_complete:
                if (
                    hasattr(self.p, '_presenter')
                    and ext not in COMPLETION_EXTENSIONS
                ):
                    self.completer.updateCompleteList([])
                    return
                text = self._document_text()
                self.moveCompleter()
                bl = tc.blockNumber() + 1
                col = pos_in_block
                namespace = self.p.namespace if hasattr(self.p, 'namespace') else None
                use_fuzzy = self.p.fuzzy_autocomplete_act.isChecked() if hasattr(self.p, 'fuzzy_autocomplete_act') else True

                try:
                    if hasattr(self.p, '_presenter'):
                        token = self._autocomplete_request_token = object()
                        revision = self.document().revision()

                        def ready(items):
                            try:
                                if (
                                    self._autocomplete_request_token is token
                                    and self.document().revision() == revision
                                    and self.textCursor().position() == pos
                                    and not self.textCursor().hasSelection()
                                    and not self.multi_cursor_manager.has_cursors()
                                    and self.p.tab.current() is self
                                    and (self.hasFocus() or self.completer.hasFocus())
                                    and self._current_file_extension() in COMPLETION_EXTENSIONS
                                    and (force or self.p.autocomplete_act.isChecked())
                                ):
                                    self.completer.updateCompleteList(items, preserve_selection=True)
                            except RuntimeError:
                                pass  # The tab may have been deleted while the worker was busy.

                        comps = self.p._presenter.request_autocomplete(
                            text=text,
                            line=bl,
                            column=col,
                            namespace=namespace,
                            fuzzy=use_fuzzy,
                            context=managers.context,
                            on_ready=ready,
                        )
                        self.completer.updateCompleteList(comps)
                    else:
                        self.completer.updateCompleteList()
                except Exception as e:
                    print(e)
                    self.completer.updateCompleteList()
            else:
                self.completer.updateCompleteList()

    def runLinter(self):
        main_win = self.p
        tab_widget = getattr(main_win, 'tab', None)
        if (
            tab_widget is not None
            and hasattr(tab_widget, 'current')
            and tab_widget.current() is not self
        ):
            return

        check_syntax = True
        if hasattr(main_win, 'syntaxCheck_act'):
            check_syntax = main_win.syntaxCheck_act.isChecked()

        extension = self._current_file_extension()
        lint_key = (
            self.document().revision(),
            bool(check_syntax),
            extension,
        )
        if lint_key == getattr(self, '_last_lint_key', None):
            return

        if not check_syntax:
            self.syntax_errors = {}
            if hasattr(self.p, 'show_syntax_errors'):
                self.p.show_syntax_errors({})
            self._last_lint_key = lint_key
            return

        if hasattr(self.p, '_presenter') and extension != '.py':
            self.syntax_errors = {}
            if hasattr(self.p, 'show_syntax_errors'):
                self.p.show_syntax_errors({})
            self._last_lint_key = lint_key
            return

        code = self._document_text()
        if code.strip():
            # Delegate linting to the presenter
            if hasattr(self.p, '_presenter'):
                self.p._presenter.request_lint(code)
        else:
            # Clear errors if check_syntax is disabled or code is empty
            self.syntax_errors = {}
            if hasattr(self.p, 'show_syntax_errors'):
                self.p.show_syntax_errors({})
        self._last_lint_key = lint_key

    def moveCompleter(self):
        rec = self.cursorRect()
        pt = self.mapToGlobal(rec.bottomRight())
        y=x=0
        if self.completer.isVisible():
            screen = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
            currentScreen = screen.geometry() if screen is not None else self.geometry()
            futureCompGeo = self.completer.geometry()
            futureCompGeo.moveTo(pt)
            if not currentScreen.contains(futureCompGeo):
                try:
                    i = currentScreen.intersect(futureCompGeo)
                except AttributeError:
                    i = currentScreen.intersected(futureCompGeo)
                x = futureCompGeo.width() - i.width()
                y = futureCompGeo.height()+self.completer.lineHeight if (futureCompGeo.height()-i.height())>0 else 0

        pt = self.mapToGlobal(rec.bottomRight()) + QPoint(10-x, -y)
        self.completer.move(pt)

    def charBeforeCursor(self, cursor):
        if cursor.position() == 0:
            return None

        position_in_block = cursor.positionInBlock()
        if position_in_block == 0:
            return '\n'
        return cursor.block().text()[position_in_block - 1]

    def getCurrentIndent(self):
        cursor = self.textCursor()
        position_in_block = cursor.positionInBlock()
        auto = self.charBeforeCursor(cursor) == ':'
        cursor.movePosition(QTextCursor.MoveOperation.StartOfLine)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfLine,QTextCursor.KeepAnchor)
        line = cursor.selectedText()
        result = ''
        if line.strip():
            p = r"(^\s*)"
            m = re.search(p, line[:position_in_block])
            if m:
                result = m.group(0)
            if auto:
                result += '    '
        return result

    def toggle_bookmark(self, block_num=None):
        """
        Toggle bookmark on a specific block number or current cursor block if None.
        """
        doc = self.document()
        if block_num is None:
            block_num = self.textCursor().blockNumber()

        block = doc.findBlockByNumber(block_num)
        if block.isValid():
            data = block.userData()
            if not data:
                data = BlockUserData()
                block.setUserData(data)

            data.bookmarked = not data.bookmarked
            self.save_file_state()

            # Trigger repaint on line number bar
            if hasattr(self.parent(), 'lineNum'):
                self.parent().lineNum.update()
            elif hasattr(self, 'parentWidget') and hasattr(self.parentWidget(), 'lineNum'):
                self.parentWidget().lineNum.update()

    def _iter_blocks(self):
        block = self.document().begin()
        while block.isValid():
            yield block
            block = block.next()

    def save_file_state(self):
        path = getattr(self, '_shared_state_path', None)
        if (path and not self.document().isModified()
                and not getattr(self, '_restoring_file_state', False)):
            self._file_state_model.write_file_state(
                path, self.get_bookmarks(), self.get_folded_blocks()
            )
            self._loaded_file_state = None
            self._session_file_state = False

    def restore_file_state(self, path):
        if (getattr(self, '_session_file_state', False)
                and (self.document().isModified()
                     or getattr(self, 'needs_loading_modified', False))):
            return
        self._shared_state_path = None
        self._restoring_file_state = True
        try:
            self._file_state_model = FileStateModel(owner=self)
            state = self._file_state_model.read_file_state(path) if path else None
            if getattr(self, '_loaded_file_state', None) == (path, state):
                return
            if state is not None:
                for block in self._iter_blocks():
                    data = block.userData()
                    if data:
                        data.bookmarked = False
                        data.folded = False
                self.set_bookmarks(state.get('bookmarks', ''))
                self.set_folded_blocks(state.get('folds', ''))
                self.apply_folding_visibility()
            self._loaded_file_state = (path, state)
        finally:
            self._restoring_file_state = False
            self._shared_state_path = path

    def _is_bookmarked_block(self, block):
        data = block.userData()
        return data and getattr(data, 'bookmarked', False)

    def get_bookmarks(self):
        """
        Returns a comma-separated string of 1-based line numbers of all bookmarks.
        """
        return ",".join(
            str(block.blockNumber() + 1)
            for block in self._iter_blocks()
            if self._is_bookmarked_block(block)
        )

    def set_bookmarks(self, lines):
        """
        Restore bookmarks on the specified 1-based line numbers.
        """
        if not lines:
            return
        try:
            lines_list = [int(x) for x in str(lines).split(',') if x.strip().isdigit()]
        except (TypeError, ValueError):
            return
        doc = self.document()
        for line in lines_list:
            block = doc.findBlockByNumber(line - 1)
            if block.isValid():
                data = block.userData()
                if not data:
                    data = BlockUserData()
                    block.setUserData(data)
                data.bookmarked = True

    def clear_bookmarks(self):
        """
        Clear all bookmarks in the current document.
        """
        if not any(self._is_bookmarked_block(block) for block in self._iter_blocks()):
            return

        msg_box = QMessageBox(self)
        msg_box.setWindowTitle('Clear Bookmarks')
        msg_box.setText("Are you sure you want to clear all bookmarks in the current document?")
        msg_box.setIcon(QMessageBox.Question)
        msg_box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        msg_box.setDefaultButton(QMessageBox.No)
        msg_box.button(QMessageBox.No).setFocus()
        msg_box.setFont(self.font())
        if hasattr(self.p, 'theme_font'):
            msg_box.setFont(self.p.theme_font)
            msg_box.setStyleSheet(f"* {{ font-family: '{self.p.theme_font.family()}'; }}")
            for btn in msg_box.buttons():
                btn.setFont(self.p.theme_font)

        enable_message_box_keyboard_navigation(
            msg_box,
            default_button=msg_box.button(QMessageBox.No),
        )
        reply = msg_box.exec_()
        if reply != QMessageBox.Yes:
            return

        for block in self._iter_blocks():
            data = block.userData()
            if data:
                data.bookmarked = False
        self.save_file_state()
        # Trigger repaint on line number bar
        if hasattr(self.parent(), 'lineNum'):
            self.parent().lineNum.update()
        elif hasattr(self, 'parentWidget') and hasattr(self.parentWidget(), 'lineNum'):
            self.parentWidget().lineNum.update()

    def next_bookmark(self):
        """
        Jump to the next bookmark below the current cursor position.
        """
        curr_line = self.textCursor().blockNumber()
        doc = self.document()
        block = doc.findBlockByNumber(curr_line).next()

        while block.isValid():
            data = block.userData()
            if data and getattr(data, 'bookmarked', False):
                self.jump_to_block(block)
                return
            block = block.next()

        # Wrap around to the beginning
        block = doc.begin()
        while block.isValid() and block.blockNumber() <= curr_line:
            data = block.userData()
            if data and getattr(data, 'bookmarked', False):
                self.jump_to_block(block)
                return
            block = block.next()

    def prev_bookmark(self):
        """
        Jump to the previous bookmark above the current cursor position.
        """
        curr_line = self.textCursor().blockNumber()
        doc = self.document()
        block = doc.findBlockByNumber(curr_line).previous()

        while block.isValid():
            data = block.userData()
            if data and getattr(data, 'bookmarked', False):
                self.jump_to_block(block)
                return
            block = block.previous()

        # Wrap around to the end
        block = doc.lastBlock()
        while block.isValid() and block.blockNumber() >= curr_line:
            data = block.userData()
            if data and getattr(data, 'bookmarked', False):
                self.jump_to_block(block)
                return
            block = block.previous()

    def jump_to_block(self, block):
        """
        Move the cursor to a specific block and center the view.
        """
        cursor = self.textCursor()
        cursor.setPosition(block.position())
        self.setTextCursor(cursor)
        self.centerCursor()

    def _search_popup_style_args(self):
        parent = getattr(self, 'p', None)
        qss = parent.styleSheet() if parent and hasattr(parent, 'styleSheet') else ""
        colors = getattr(parent, '_current_colors_cache', None)
        if colors is None:
            settings = SettingsModel(owner=self).read_settings()
            theme = settings.get('theme', 'Multi Script Editor')
            colors = design.getColors(theme, owner=self)

        if colors.get('use_theme_font_on_symbols', True):
            font_data = colors.get('font')
            if font_data:
                popup_font = QFont(
                    font_data.get('family', ''),
                    font_data.get('pointSize', 10),
                    font_data.get('weight', -1),
                    font_data.get('italic', False),
                )
            else:
                popup_font = QFont(self.font())
        else:
            popup_font = QApplication.font("QListWidget")

        if 'symbols_text_size' in colors:
            popup_font.setPointSize(max(1, int(colors['symbols_text_size'])))
        else:
            popup_font.setPointSize(max(1, int(popup_font.pointSize() * 0.9)))

        return qss, colors, popup_font

    def show_bookmarks_popup(self):
        """
        Show the BookmarkWidget popup to search and navigate bookmarks.
        """
        bookmarks = [
            {
                'line': block.blockNumber() + 1,
                'text': block.text(),
            }
            for block in self._iter_blocks()
            if self._is_bookmarked_block(block)
        ]

        if not bookmarks:
            if hasattr(self, 'messageSignal'):
                self.messageSignal.emit("No bookmarks in this document.")
            return

        qss, colors, popup_font = self._search_popup_style_args()
        highlighter_class = None
        if hasattr(self, 'hgl'):
            highlighter_class = self.hgl.__class__

        popup = BookmarkWidget(
            bookmarks,
            parent=self.window(),
            center_widget=self,
            qss=qss,
            font=popup_font,
            colors=colors,
            highlighter_class=highlighter_class
        )

        doc = self.document()

        def on_selected(line_num):
            b = doc.findBlockByNumber(line_num - 1)
            if b.isValid():
                self.jump_to_block(b)

        def on_deleted(line_num):
            self.toggle_bookmark(line_num - 1)
            popup.remove_item_by_data(line_num)
            if not popup.bookmarks:
                popup.close()

        popup.bookmarkSelected.connect(on_selected)
        popup.bookmarkDeleted.connect(on_deleted)
        popup.exec_()

    def show_clipboard_popup(self):
        """
        Show the ClipboardWidget popup to search and paste previously copied text.
        """
        if (
            getattr(self.p, '_isolated', False)
            or getattr(getattr(self.p, 'p', None), '_isolated', False)
        ):
            return
        self.clipboard_manager.init()

        if not self.clipboard_manager._history:
            if hasattr(self, 'messageSignal'):
                self.messageSignal.emit("Clipboard history is empty.")
            return

        qss, colors, popup_font = self._search_popup_style_args()

        popup = ClipboardWidget(
            self.clipboard_manager._history,
            parent=self.window(),
            center_widget=self,
            qss=qss,
            font=popup_font,
            colors=colors,
            manager=self.clipboard_manager,
        )

        def on_selected(text):
            if self.isReadOnly():
                return
            cursor = self.textCursor()
            cursor.insertText(text)
            self.setTextCursor(cursor)
            QApplication.clipboard().setText(text)

        popup.textSelected.connect(on_selected)
        popup.exec_()

    def open_browser_or_markdown_preview(self):
        file_path = getattr(self, 'file_path', None)
        if not file_path:
            file_path = getattr(self.parent(), 'file_path', None)
        if not file_path or not os.path.exists(file_path):
            return

        extension = os.path.splitext(file_path)[1].lower()
        if extension in ('.html', '.htm'):
            webbrowser.open(file_path)
        elif extension == '.md':
            self.show_markdown_preview()

    def show_markdown_preview(self):

        """
        Instantiate the MarkdownPreviewEdit overlay to show a formatted
        preview of the markdown content of this editor.
        """
        if hasattr(self, 'markdown_preview_widget') and self.markdown_preview_widget:
            self.markdown_preview_widget.close_preview()
            return
        self.markdown_preview_widget = MarkdownPreviewEdit(self)
        self.markdown_preview_widget.setMarkdown(self._document_text())
        self.markdown_preview_widget.show()
        self.markdown_preview_widget.setFocus()

    def _cycle_tab(self, offset):
        tab_widget = getattr(self.p, 'tab', None)
        if tab_widget is None:
            return
        tab_count = tab_widget.count()
        if tab_count:
            tab_widget.setCurrentIndex(
                (tab_widget.currentIndex() + offset) % tab_count
            )

    def createStandardContextMenu(self):
        menu = super(inputClass, self).createStandardContextMenu()
        if menu is None:
            return None
        handlers = {
            'Cut': self.cut,
            'Copy': self.copy,
            'Paste': self.paste,
        }
        try:
            actions = menu.actions()
        except RuntimeError:
            return None
        for action in actions:
            name = action.text().replace('&', '').split('\t', 1)[0]
            handler = handlers.get(name)
            if handler is None:
                continue
            try:
                action.triggered.disconnect()
            except (RuntimeError, TypeError):
                pass
            action.triggered.connect(handler)
        return menu

    def keyPressEvent(self, event):
        revision = self.document().revision()
        replacing_selection = self.textCursor().hasSelection()
        # unsuppress autocomplete if alphanumeric or dot/underscore
        text = event.text()
        if text and (text.isalnum() or text in ['.', '_']):
            self._suppress_autocomplete = False
        else:
            completer = getattr(self, 'completer', None)
            if not (
                completer and completer.isVisible()
                and event.key() in (Qt.Key_Tab, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Up, Qt.Key_Down)
            ):
                self._cancel_pending_autocomplete()

        # Multi-cursor interception
        if self.multi_cursor_manager.handle_key_press(event):
            return

        if event.matches(QKeySequence.Copy):
            self.copy()
            return
        if event.matches(QKeySequence.Cut):
            self.cut()
            return
        if event.matches(QKeySequence.Paste):
            self.paste()
            return
        if event.matches(QKeySequence.Undo):
            self.undo()
            return
        if event.matches(QKeySequence.Redo):
            self.redo()
            return

        # apply complete
        if event.modifiers() == Qt.NoModifier and event.key() in [Qt.Key_Return , Qt.Key_Enter]:
            if self.completer and self.completer.isVisible():
                self._skip_autocomplete_once = True
                self.completer.applyCurrentComplete()
                return

            self._skip_autocomplete_once = True

            # auto indent
            add = self.getCurrentIndent()

            if hasattr(self.p, 'trimAutoWhitespace_act') and self.p.trimAutoWhitespace_act.isChecked():
                cursor = self.textCursor()
                block = cursor.block()
                text = block.text()
                stripped = text.rstrip(' \t')
                diff = len(text) - len(stripped)
                if diff > 0:
                    c = QTextCursor(block)
                    c.movePosition(QTextCursor.EndOfBlock)
                    c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, diff)
                    c.removeSelectedText()

            if add:
                QPlainTextEdit.keyPressEvent(self, event)
                cursor = self.textCursor()
                cursor.insertText(add)
                self.setTextCursor(cursor)
                return
        # remove 4 spaces
        elif event.modifiers() == Qt.NoModifier and event.key() == Qt.Key_Backspace:
            if not self.isReadOnly():
                cursor = self.textCursor()
                if not cursor.hasSelection():
                    cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.KeepAnchor)
                    line = cursor.selectedText()
                    if line:
                        p = r"    $"
                        m = re.search(p, line)
                        if m:
                            cursor.removeSelectedText()
                            line = line[:-3]
                            cursor.insertText(line)
                            self.setTextCursor(cursor)
        # execute all/selected on pressing Enter key (numpad)
        elif (
            event.key() == Qt.Key_Enter
            and 'Enter' in (
                self.p.execAll_act.property('activeContextualShortcuts') or []
            )
        ):
            selection = self.getSelection()
            if selection:
                self.executeSignal.emit()
            else:
                self.p.executeAll()
            event.ignore()
            return
        # focus previous tab with Ctrl+Shift+Tab
        elif (event.modifiers() & Qt.ControlModifier) and (event.modifiers() & Qt.ShiftModifier) and event.key() == Qt.Key_Backtab:
            self._cycle_tab(-1)
            return
        # focus previous tab with Ctrl+PageUp
        elif event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_PageUp:
            self._cycle_tab(-1)
            return
        # focus next tab with Ctrl+PageDown
        elif event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_PageDown:
            self._cycle_tab(1)
            return
        # ignore Shift + Enter
        elif event.modifiers() == Qt.ShiftModifier and event.key() in [Qt.Key_Return , Qt.Key_Enter]:
            return
        # increase indent
        elif event.key() == Qt.Key_Tab:
            if self.isReadOnly():
                return
            if self.completer:
                if self.completer.isVisible():
                    self._skip_autocomplete_once = True
                    self.completer.applyCurrentComplete()
                    return
            if self.textCursor().selection().toPlainText():
                self.selectBlocks()
                self.moveSelected(True)
                return
            else:
                self.insertPlainText (' ' * indentLen)
                return
        # decrease indent
        elif event.key() == Qt.Key_Backtab:
            if self.isReadOnly():
                return
            if self.textCursor().hasSelection():
                self.selectBlocks()
                self.moveSelected(False)
            else:
                self._outdent_current_line()
            if self.completer:
                self.completer.updateCompleteList()
            return
        # smart home
        elif event.key() == Qt.Key_Home and not (event.modifiers() & Qt.ControlModifier):
            cursor = self.textCursor()
            mode = QTextCursor.KeepAnchor if (event.modifiers() & Qt.ShiftModifier) else QTextCursor.MoveAnchor
            block_text = cursor.block().text()
            first_non_space = len(block_text) - len(block_text.lstrip(' \t'))
            current_pos_in_block = cursor.positionInBlock()

            if current_pos_in_block == first_non_space:
                cursor.setPosition(cursor.block().position(), mode)
            else:
                cursor.setPosition(cursor.block().position() + first_non_space, mode)

            self.setTextCursor(cursor)

            if self.completer:
                self.completer.updateCompleteList()
            self.setFocus()
            self.highlight_current_line()
            return
        # close completer
        elif event.key() in escapeButtons:
            if event.key() == Qt.Key_Escape:
                self._suppress_autocomplete = True
            if self.completer:
                self.completer.updateCompleteList()
            self.setFocus()
        # go to completer
        elif event.key() == Qt.Key_Down or event.key() == Qt.Key_Up:
            if getattr(self, 'completer', None) and self.completer.isVisible():
                self.completer.activateCompleter(event.key())
                self.completer.setFocus()
                return
        # just close completer
        elif not event.modifiers() == Qt.NoModifier and not event.modifiers() == Qt.ShiftModifier:
            if getattr(self, 'completer', None):
                self.completer.updateCompleteList()

        auto_close = True
        if hasattr(self.p, 'autoCloseDelimiters_act'):
            auto_close = self.p.autoCloseDelimiters_act.isChecked()

        if auto_close and not self.isReadOnly():
            delimiters = {'(': ')', '[': ']', '{': '}', '"': '"', "'": "'"}
            if event.text() in delimiters:
                cursor = self.textCursor()
                if cursor.hasSelection():
                    start = cursor.selectionStart()
                    end = cursor.selectionEnd()

                    cursor.beginEditBlock()
                    cursor.setPosition(end)
                    cursor.insertText(delimiters[event.text()])
                    cursor.setPosition(start)
                    cursor.insertText(event.text())
                    cursor.endEditBlock()

                    cursor.setPosition(start + 1)
                    cursor.setPosition(end + 1, QTextCursor.KeepAnchor)
                    self.setTextCursor(cursor)
                    return
                else:
                    QPlainTextEdit.keyPressEvent(self, event)
                    cursor = self.textCursor()
                    cursor.insertText(delimiters[event.text()])
                    cursor.movePosition(QTextCursor.Left)
                    self.setTextCursor(cursor)
                    self.highlight_current_line()
                    return

        QPlainTextEdit.keyPressEvent(self, event)
        trigger_chars = ('.', '_', '$', '-') if self._current_file_extension() == '.mel' else ('.', '_')
        if (
            text and (text.isalnum() or text in trigger_chars)
            and self.document().revision() != revision
            and not replacing_selection
        ):
            self._schedule_autocomplete()

    def inputMethodEvent(self, event):
        revision = self.document().revision()
        replacing_selection = self.textCursor().hasSelection()
        QPlainTextEdit.inputMethodEvent(self, event)
        text = event.commitString()
        trigger_chars = '._$-' if self._current_file_extension() == '.mel' else '._'
        if (text and (text[-1].isalnum() or text[-1] in trigger_chars)
                and self.document().revision() != revision and not replacing_selection):
            self._suppress_autocomplete = False
            self._schedule_autocomplete()

    def move_line_up(self):
        if self._move_multi_cursor_lines(-1):
            return
        self.move_selected_lines(-1)

    def move_line_down(self):
        if self._move_multi_cursor_lines(1):
            return
        self.move_selected_lines(1)

    def select_line(self):
        self._run_manual_multi_select(self._select_line)

    def _select_line(self):
        document = self.document()
        manager = self.multi_cursor_manager
        if manager.is_auto_populated:
            manager.clear()
        cursors = manager.multi_cursors if manager.has_cursors() else [self.textCursor()]
        selections = []

        for cursor in cursors:
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            if cursor.hasSelection() and end > start:
                end -= 1

            start_block = document.findBlock(start)
            end_block = document.findBlock(end)
            if not start_block.isValid() or not end_block.isValid():
                continue

            selection = QTextCursor(document)
            selection.setPosition(start_block.position())
            selection.setPosition(
                end_block.position() + len(end_block.text()),
                QTextCursor.KeepAnchor,
            )
            selections.append(selection)

        if not selections:
            return

        if manager.has_cursors():
            manager.multi_cursors = selections
            manager.is_auto_populated = False
            manager.deduplicate_and_sort_cursors()
            self.setTextCursor(manager.multi_cursors[0])
        else:
            self.setTextCursor(selections[0])
        self.highlight_current_line()

    def _multi_cursor_line_numbers(self):
        document = self.document()
        line_numbers = set()
        for cursor in self.multi_cursor_manager.multi_cursors:
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            end_lookup = end - 1 if cursor.hasSelection() and end > start else end
            start_line = document.findBlock(start).blockNumber()
            end_line = document.findBlock(end_lookup).blockNumber()
            line_numbers.update(range(start_line, end_line + 1))
        return sorted(line_numbers)

    def _multi_cursor_line_groups(self):
        groups = []
        for line in self._multi_cursor_line_numbers():
            if groups and line == groups[-1][1] + 1:
                groups[-1] = (groups[-1][0], line)
            else:
                groups.append((line, line))
        return groups

    def _has_full_line_multi_selections(self):
        document = self.document()
        cursors = self.multi_cursor_manager.multi_cursors
        if not cursors or not all(cursor.hasSelection() for cursor in cursors):
            return False

        for cursor in cursors:
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            start_block = document.findBlock(start)
            end_block = document.findBlock(end - 1)
            if (
                start != start_block.position()
                or end != end_block.position() + len(end_block.text())
            ):
                return False
        return True

    def _finish_multi_cursor_edit(self):
        manager = self.multi_cursor_manager
        manager.deduplicate_and_sort_cursors()
        if manager.multi_cursors:
            self._run_manual_multi_select(
                lambda: self.setTextCursor(manager.multi_cursors[0])
            )
        self._cancel_pending_autocomplete()
        self.highlight_current_line()

    def _replace_multi_cursor_selections(self, transform):
        if self.isReadOnly():
            return
        manager = self.multi_cursor_manager
        if not manager.has_manual_cursors():
            return False
        cursors = sorted(
            manager.multi_cursors,
            key=lambda cursor: cursor.selectionStart(),
        )
        if not cursors or not all(cursor.hasSelection() for cursor in cursors):
            return False

        edit_cursor = self.textCursor()
        edit_cursor.beginEditBlock()
        try:
            for cursor in reversed(cursors):
                cursor.insertText(
                    transform(cursor.selection().toPlainText())
                )
        finally:
            edit_cursor.endEditBlock()
        self._finish_multi_cursor_edit()
        return True

    def _capture_multi_cursor_states(self):
        document = self.document()

        def line_column(position):
            block = document.findBlock(position)
            return block.blockNumber(), position - block.position()

        return [
            (
                line_column(cursor.position()),
                line_column(cursor.anchor()),
            )
            for cursor in self.multi_cursor_manager.multi_cursors
        ]

    def _restore_multi_cursor_states(self, states, transform):
        document = self.document()
        restored = []
        for position_state, anchor_state in states:
            position_line, position_column = transform(*position_state)
            anchor_line, anchor_column = transform(*anchor_state)
            position_block = document.findBlockByNumber(position_line)
            anchor_block = document.findBlockByNumber(anchor_line)
            if not position_block.isValid() or not anchor_block.isValid():
                continue

            position = position_block.position() + min(
                position_column,
                position_block.length() - 1,
            )
            anchor = anchor_block.position() + min(
                anchor_column,
                anchor_block.length() - 1,
            )
            cursor = QTextCursor(document)
            cursor.setPosition(anchor)
            cursor.setPosition(position, QTextCursor.KeepAnchor)
            restored.append(cursor)

        manager = self.multi_cursor_manager
        manager.multi_cursors = restored
        manager.deduplicate_and_sort_cursors()
        if manager.multi_cursors:
            self._run_manual_multi_select(
                lambda: self.setTextCursor(manager.multi_cursors[0])
            )
        self.highlight_current_line()

    def _move_multi_cursor_lines(self, direction):
        if self.isReadOnly():
            return
        manager = self.multi_cursor_manager
        if not manager.has_manual_cursors():
            return False

        states = self._capture_multi_cursor_states()
        selected_lines = set(self._multi_cursor_line_numbers())
        start_line = min(selected_lines)
        end_line = max(selected_lines)
        last_line = self.document().blockCount() - 1
        affected_start_line = max(0, start_line - (direction < 0))
        affected_end_line = min(last_line, end_line + (direction > 0))
        if affected_start_line == affected_end_line:
            return True

        document = self.document()
        start_block = document.findBlockByNumber(affected_start_line)
        end_block = document.findBlockByNumber(affected_end_line)
        block_items = []
        block = start_block
        while block.isValid():
            line = block.blockNumber()
            block_items.append(
                [line, block.text(), self._capture_block_state(block)]
            )
            if block == end_block:
                break
            block = block.next()

        selected_flags = [item[0] in selected_lines for item in block_items]
        moved = False
        indices = (
            range(1, len(block_items))
            if direction < 0
            else range(len(block_items) - 2, -1, -1)
        )
        for index in indices:
            adjacent = index - 1 if direction < 0 else index + 1
            if selected_flags[index] and not selected_flags[adjacent]:
                moved = True
                block_items[index], block_items[adjacent] = (
                    block_items[adjacent],
                    block_items[index],
                )
                selected_flags[index], selected_flags[adjacent] = (
                    selected_flags[adjacent],
                    selected_flags[index],
                )

        if not moved:
            return True

        line_mapping = {
            old_line: affected_start_line + index
            for index, (old_line, _text, _state) in enumerate(block_items)
        }
        after_affected = end_block.next()
        has_trailing_block = after_affected.isValid()
        trailing_states = (
            [self._capture_block_state(after_affected)]
            if has_trailing_block
            else []
        )
        before_states = [
            self._capture_block_state(
                document.findBlockByNumber(line)
            )
            for line in range(affected_start_line, affected_end_line + 1)
        ] + trailing_states
        after_states = [item[2] for item in block_items] + trailing_states
        before_cursor = (
            self.textCursor().anchor(),
            self.textCursor().position(),
        )
        replacement_end = (
            after_affected.position()
            if has_trailing_block
            else document.characterCount() - 1
        )
        replacement = '\n'.join(item[1] for item in block_items)
        if has_trailing_block:
            replacement += '\n'

        edit_cursor = QTextCursor(document)
        edit_cursor.beginEditBlock()
        try:
            edit_cursor.setPosition(start_block.position())
            edit_cursor.setPosition(replacement_end, QTextCursor.KeepAnchor)
            edit_cursor.insertText(replacement)
            self._restore_block_states(affected_start_line, after_states)
        finally:
            edit_cursor.endEditBlock()

        self._restore_multi_cursor_states(
            states,
            lambda line, column: (line_mapping.get(line, line), column),
        )
        after_cursor = self.textCursor()
        self._record_line_move(
            before_cursor,
            (after_cursor.anchor(), after_cursor.position()),
            affected_start_line,
            before_states,
            after_states,
        )
        self._cancel_pending_autocomplete()
        return True

    def selected_line_range(self):
        cursor = self.textCursor()
        document = self.document()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        end_lookup = end
        if cursor.hasSelection() and end > start:
            end_lookup = end - 1
        start_block = document.findBlock(start)
        end_block = document.findBlock(end_lookup)
        return start_block.blockNumber(), end_block.blockNumber()

    def _capture_block_state(self, block):
        data = block.userData()
        if data is None:
            return None
        return (
            getattr(data, 'folded', False),
            getattr(data, 'bookmarked', False),
        )

    def _restore_block_states(self, first_block_number, states):
        block = self.document().findBlockByNumber(first_block_number)
        for state in states:
            if not block.isValid():
                break
            block.setUserData(None)
            if state is not None:
                data = BlockUserData()
                data.folded, data.bookmarked = state
                block.setUserData(data)
            block = block.next()

    def _restore_cursor_state(self, state):
        anchor, position = state
        max_position = self.document().characterCount() - 1
        cursor = self.textCursor()
        cursor.setPosition(min(anchor, max_position))
        cursor.setPosition(
            min(position, max_position),
            QTextCursor.KeepAnchor,
        )
        self.setTextCursor(cursor)

    def _capture_scroll_state(self):
        return (
            self.verticalScrollBar().value(),
            self.horizontalScrollBar().value(),
        )

    def _restore_scroll_state(self, state):
        vertical, horizontal = state
        self.verticalScrollBar().setValue(vertical)
        self.horizontalScrollBar().setValue(horizontal)

    def reset_horizontal_scroll_for_cursor(self):
        horizontal = self.horizontalScrollBar()
        horizontal.setValue(0)

        cursor_rect = self.cursorRect(self.textCursor())
        viewport_width = self.viewport().width()
        if cursor_rect.right() > viewport_width:
            target = cursor_rect.right() - viewport_width + 4
            horizontal.setValue(min(horizontal.maximum(), target))

    def _record_line_move(self, before_cursor, after_cursor, first_block,
                          before_states, after_states):
        if not hasattr(self, '_line_move_history'):
            self._line_move_history = []
        self._line_move_history.append({
            'undo_steps': self.document().availableUndoSteps(),
            'redo_steps': None,
            'before_cursor': before_cursor,
            'after_cursor': after_cursor,
            'first_block': first_block,
            'before_states': before_states,
            'after_states': after_states,
            'undone': False,
        })

    def _line_move_for_undo(self):
        undo_steps = self.document().availableUndoSteps()
        for entry in reversed(getattr(self, '_line_move_history', [])):
            if not entry['undone'] and entry['undo_steps'] == undo_steps:
                return entry
        return None

    def _line_move_for_redo(self):
        redo_steps = self.document().availableRedoSteps()
        for entry in getattr(self, '_line_move_history', []):
            if entry['undone'] and entry['redo_steps'] == redo_steps:
                return entry
        return None

    def _on_undo_availability_changed(self, available):
        if not available and not getattr(self, '_is_undo_redo', False):
            self._line_move_history = []

    def move_selected_lines(self, direction):
        if self.isReadOnly():
            return
        start_line, end_line = self.selected_line_range()
        document = self.document()
        start_block = document.findBlockByNumber(start_line)
        end_block = document.findBlockByNumber(end_line)

        if direction < 0:
            adjacent_block = start_block.previous()
            if not adjacent_block.isValid():
                self._skip_autocomplete_once = False
                return
            affected_start = adjacent_block
            affected_end = end_block
        else:
            adjacent_block = end_block.next()
            if not adjacent_block.isValid():
                self._skip_autocomplete_once = False
                return

            affected_start = start_block
            affected_end = adjacent_block

        block_items = []
        block = affected_start
        while block.isValid():
            block_items.append((block.text(), self._capture_block_state(block)))
            if block == affected_end:
                break
            block = block.next()

        after_affected = affected_end.next()
        has_trailing_block = after_affected.isValid()
        trailing_states = (
            [self._capture_block_state(after_affected)]
            if has_trailing_block
            else []
        )
        before_states = [
            state for _, state in block_items
        ] + trailing_states

        if direction < 0:
            block_items = block_items[1:] + block_items[:1]
        else:
            block_items = block_items[-1:] + block_items[:-1]
        after_states = [
            state for _, state in block_items
        ] + trailing_states

        # Save cursor details relative to their blocks to restore position and selection correctly
        cursor = self.textCursor()
        has_selection = cursor.hasSelection()
        anchor = cursor.anchor()
        position = cursor.position()
        before_cursor = (anchor, position)

        anchor_block = document.findBlock(anchor)
        anchor_col = anchor - anchor_block.position()
        anchor_block_num = anchor_block.blockNumber()

        pos_block = document.findBlock(position)
        pos_col = position - pos_block.position()
        pos_block_num = pos_block.blockNumber()

        affected_start_number = affected_start.blockNumber()
        replacement_start = affected_start.position()
        replacement_end = (
            after_affected.position()
            if has_trailing_block
            else document.characterCount() - 1
        )
        replacement = '\n'.join(
            text for text, _ in block_items
        ) + ('\n' if has_trailing_block else '')

        edit_cursor = QTextCursor(document)
        edit_cursor.beginEditBlock()
        try:
            edit_cursor.setPosition(replacement_start)
            edit_cursor.setPosition(replacement_end, QTextCursor.KeepAnchor)
            edit_cursor.insertText(replacement)
            self._restore_block_states(
                affected_start_number,
                after_states,
            )
        finally:
            edit_cursor.endEditBlock()

        # Reconstruct cursor with original selection and column position shifted by direction
        new_cursor = self.textCursor()
        new_anchor_block = document.findBlockByNumber(anchor_block_num + direction)
        new_pos_block = document.findBlockByNumber(pos_block_num + direction)

        if new_anchor_block.isValid() and new_pos_block.isValid():
            new_anchor = new_anchor_block.position() + anchor_col
            new_pos = new_pos_block.position() + pos_col
            new_cursor.setPosition(new_anchor)
            new_cursor.setPosition(new_pos, QTextCursor.KeepAnchor)
            self.setTextCursor(new_cursor)
        elif has_selection and direction > 0:
            last_block = document.lastBlock()
            if not new_pos_block.isValid() and pos_col == 0 and new_anchor_block.isValid():
                new_anchor = new_anchor_block.position() + anchor_col
                new_pos = last_block.position() + max(0, last_block.length() - 1)
                new_cursor.setPosition(new_anchor)
                new_cursor.setPosition(new_pos, QTextCursor.KeepAnchor)
                self.setTextCursor(new_cursor)
            elif not new_anchor_block.isValid() and anchor_col == 0 and new_pos_block.isValid():
                new_anchor = last_block.position() + max(0, last_block.length() - 1)
                new_pos = new_pos_block.position() + pos_col
                new_cursor.setPosition(new_anchor)
                new_cursor.setPosition(new_pos, QTextCursor.KeepAnchor)
                self.setTextCursor(new_cursor)

        after_cursor = self.textCursor()
        self._record_line_move(
            before_cursor,
            (after_cursor.anchor(), after_cursor.position()),
            affected_start_number,
            before_states,
            after_states,
        )
        self._cancel_pending_autocomplete()

    def highlight_current_line(self):
        cursor = self.textCursor()

        if getattr(self, '_highlight_color_cache', None) is None:
            data = SettingsModel(owner=self).read_settings() or {}
            theme = data.get('theme', 'Multi Script Editor')
            theme_colors = data.get("colors", {}).get(theme, {})
            self._highlight_color_cache = theme_colors.get('highlight_line', (85,85,85))

        block = cursor.block()
        block_layout = block.layout()
        visual_line_count = block_layout.lineCount() if block_layout else 0
        if block_layout and visual_line_count:
            visual_line_starts = tuple(
                block_layout.lineAt(index).textStart()
                for index in range(visual_line_count)
            )
        else:
            visual_line_starts = (cursor.position() - block.position(),)

        multi_selections = self.multi_cursor_manager.get_extra_selections()
        cursor_state = (
            cursor.position(),
            cursor.anchor(),
            self._highlight_color_cache,
            visual_line_starts,
        )
        if (
            cursor_state == getattr(
                self,
                '_last_highlight_cursor_state',
                None,
            )
            and multi_selections is getattr(
                self,
                '_last_highlight_multi_selections',
                None,
            )
        ):
            return

        selections = []
        for text_start in visual_line_starts:
            highlight_cursor = QTextCursor(cursor)
            highlight_cursor.setPosition(block.position() + text_start)

            selection = QTextEdit.ExtraSelection()
            selection.format.setProperty(QTextFormat.FullWidthSelection, True)
            selection.format.setBackground(
                QColor.fromRgb(*self._highlight_color_cache)
            )
            selection.cursor = highlight_cursor
            selections.append(selection)

        selections.extend(multi_selections)
        self.setExtraSelections(selections)
        self._last_highlight_cursor_state = cursor_state
        self._last_highlight_multi_selections = multi_selections

    def moveSelected(self, inc):
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return

        position = cursor.position()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()

        cursor.setPosition(start)
        cursor.movePosition(QTextCursor.StartOfBlock)
        block_start = cursor.position()
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        text = cursor.selection().toPlainText()
        new_text = self.addTabs(text) if inc else self.removeTabs(text)

        cursor.beginEditBlock()
        try:
            cursor.insertText(new_text)
        finally:
            cursor.endEditBlock()

        new_end = block_start + self._utf16_len(new_text)
        if position == end:
            cursor.setPosition(block_start)
            cursor.setPosition(new_end, QTextCursor.KeepAnchor)
        else:
            cursor.setPosition(new_end)
            cursor.setPosition(block_start, QTextCursor.KeepAnchor)
        self.setTextCursor(cursor)
        self._cancel_pending_autocomplete()
        self.update()

    def _outdent_current_line(self):
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        block = cursor.block()
        text = block.text()
        new_text = self.removeTabs(text)
        if new_text == text:
            return

        column = cursor.positionInBlock()
        old_content = text.lstrip(' \t')
        new_content = new_text.lstrip(' \t')
        old_indent_length = len(text) - len(old_content)
        new_indent_length = len(new_text) - len(new_content)
        if column >= old_indent_length:
            new_column = new_indent_length + column - old_indent_length
        else:
            visual_column = len(text[:column].expandtabs(indentLen))
            new_column = min(
                new_indent_length,
                max(0, visual_column - indentLen),
            )

        edit_cursor = QTextCursor(block)
        edit_cursor.movePosition(
            QTextCursor.EndOfBlock,
            QTextCursor.KeepAnchor,
        )
        edit_cursor.beginEditBlock()
        edit_cursor.insertText(new_text)
        edit_cursor.endEditBlock()
        edit_cursor.setPosition(block.position() + new_column)
        self.setTextCursor(edit_cursor)
        self._cancel_pending_autocomplete()
        self.update()

    def addQuotesSelected(self, prefer_single_quotes=False):
        if self.isReadOnly():
            return
        quote_char = "'" if prefer_single_quotes else '"'
        if self._replace_multi_cursor_selections(
            lambda text: (
                text
                if (
                    len(text) >= 2
                    and text[:1] == text[-1:]
                    and text[:1] in ('"', "'")
                )
                else quote_char + text + quote_char
            )
        ):
            return

        cursor = self.textCursor()

        if cursor.hasSelection():
            text = cursor.selection().toPlainText()
            is_quoted = False
            if len(text) >= 6 and (text.startswith("'''") and text.endswith("'''") or text.startswith('"""') and text.endswith('"""')):
                is_quoted = True
            elif len(text) >= 2 and (text.startswith("'") and text.endswith("'") or text.startswith('"') and text.endswith('"')):
                is_quoted = True

            if not is_quoted:
                doc = self.document()
                start = cursor.selectionStart()
                end = cursor.selectionEnd()

                cursor_copy = QTextCursor(cursor)
                text_before_3 = ""
                text_after_3 = ""
                if start >= 3:
                    cursor_copy.setPosition(start - 3)
                    cursor_copy.setPosition(start, QTextCursor.KeepAnchor)
                    text_before_3 = cursor_copy.selectedText()
                if end <= doc.characterCount() - 1 - 3:
                    cursor_copy.setPosition(end)
                    cursor_copy.setPosition(end + 3, QTextCursor.KeepAnchor)
                    text_after_3 = cursor_copy.selectedText()

                if (text_before_3 == '"""' and text_after_3 == '"""') or \
                   (text_before_3 == "'''" and text_after_3 == "'''"):
                    is_quoted = True
                else:
                    text_before_1 = ""
                    text_after_1 = ""
                    if start >= 1:
                        cursor_copy.setPosition(start - 1)
                        cursor_copy.setPosition(start, QTextCursor.KeepAnchor)
                        text_before_1 = cursor_copy.selectedText()
                    if end <= doc.characterCount() - 1 - 1:
                        cursor_copy.setPosition(end)
                        cursor_copy.setPosition(end + 1, QTextCursor.KeepAnchor)
                        text_after_1 = cursor_copy.selectedText()

                    if (text_before_1 == '"' and text_after_1 == '"') or \
                       (text_before_1 == "'" and text_after_1 == "'"):
                        is_quoted = True

            if not is_quoted:
                self.document().documentLayout().blockSignals(True)
                cursor.insertText(quote_char + text + quote_char)
                self.document().documentLayout().blockSignals(False)
                self.setTextCursor(cursor)
                self.update()
            return

        block = cursor.block()
        best_match = self._quoted_inner_range(
            block.text(),
            cursor.positionInBlock(),
            block.position(),
        )
        previous_block = block.previous()
        multiline_state = block.userState() in (1, 2)
        if previous_block.isValid():
            multiline_state = (
                multiline_state
                or previous_block.userState() in (1, 2)
            )
        block_text = block.text()
        if (
            best_match is None
            and (
                multiline_state
                or "'''" in block_text
                or '"""' in block_text
            )
        ):
            best_match = self._quoted_inner_range(
                self.toPlainText(),
                cursor.position(),
            )

        if best_match:
            inner_start, inner_end = best_match
            cursor.setPosition(inner_start)
            cursor.setPosition(inner_end, QTextCursor.KeepAnchor)
            self.setTextCursor(cursor)
        else:
            self.document().documentLayout().blockSignals(True)
            cursor.select(QTextCursor.WordUnderCursor)
            sel_text = cursor.selection().toPlainText()
            if sel_text:
                quote_char = "'" if prefer_single_quotes else '"'
                cursor.insertText(quote_char + sel_text + quote_char)
            self.document().documentLayout().blockSignals(False)
            self.setTextCursor(cursor)
            self.update()

    @staticmethod
    def _quoted_inner_range(text, position, offset=0):
        for match in QUOTED_TEXT_PATTERN.finditer(text):
            start, end = match.span()
            if start <= position <= end:
                if match.group(1).startswith("'''") or match.group(1).startswith('"""'):
                    inner_start, inner_end = start + 3, end - 3
                else:
                    inner_start, inner_end = start + 1, end - 1
                return offset + inner_start, offset + inner_end
        return None

    def fStringSelected(self, prefer_single_quotes=False):
        if self.isReadOnly():
            return
        quote_char = "'" if prefer_single_quotes else '"'
        if self._replace_multi_cursor_selections(
            lambda text: 'f{0}{{{1}}}{0}'.format(quote_char, text)
        ):
            return

        cursor = self.textCursor()
        text_to_format = ""
        has_selection = cursor.hasSelection()

        if has_selection:
            text_to_format = cursor.selection().toPlainText()
        else:
            clipboard = QApplication.clipboard()
            text_to_format = clipboard.text()

        new_text = f'f{quote_char}{{{text_to_format}}}{quote_char}'

        self.document().documentLayout().blockSignals(True)
        cursor.beginEditBlock()
        if has_selection:
            cursor.removeSelectedText()
        cursor.insertText(new_text)

        if not text_to_format:
            cursor.movePosition(QTextCursor.Left, QTextCursor.MoveAnchor, 2)

        cursor.endEditBlock()
        self.document().documentLayout().blockSignals(False)
        self.setTextCursor(cursor)
        self.update()

    def commentSelected(self):
        if self.isReadOnly():
            return
        if self.multi_cursor_manager.has_manual_cursors():
            self._comment_multi_cursor_lines()
            self._finish_comment_edit()
            return

        cursor = self.textCursor()
        pos = cursor.position()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        has_selection = cursor.hasSelection()

        cursor.setPosition(start)
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        block_start = cursor.position()
        cursor.setPosition(end,QTextCursor.KeepAnchor)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,QTextCursor.KeepAnchor)
        text = cursor.selection().toPlainText()

        new_text, _offset, shifts = self.addRemoveComments(text)
        lines = text.split('\n')
        new_lines = new_text.split('\n')
        old_line_starts = [0]
        new_line_starts = [0]
        for i in range(len(lines) - 1):
            old_line_starts.append(
                old_line_starts[-1] + self._utf16_len(lines[i]) + 1
            )
            new_line_starts.append(
                new_line_starts[-1] + self._utf16_len(new_lines[i]) + 1
            )

        def map_pos(p):
            rel_p = p - block_start
            line_index = min(
                bisect_right(old_line_starts, rel_p) - 1,
                len(lines) - 1,
            )
            offset_in_line = rel_p - old_line_starts[line_index]
            idx, shift = shifts[line_index]
            if idx != -1 and offset_in_line > idx:
                offset_in_line = max(idx, offset_in_line + shift)
            return (
                block_start
                + new_line_starts[line_index]
                + offset_in_line
            )

        new_start = map_pos(start)
        new_end = map_pos(end)
        new_pos = map_pos(pos)

        cursor.beginEditBlock()
        cursor.insertText(new_text)
        cursor.endEditBlock()

        if has_selection:
            if pos == end:
                cursor.setPosition(new_start)
                cursor.setPosition(new_end, QTextCursor.KeepAnchor)
            else:
                cursor.setPosition(new_end)
                cursor.setPosition(new_start, QTextCursor.KeepAnchor)
        else:
            cursor.setPosition(new_pos)

        self.setTextCursor(cursor)

        self._finish_comment_edit()

    def _comment_multi_cursor_lines(self):
        if self.isReadOnly():
            return
        states = self._capture_multi_cursor_states()
        document = self.document()
        line_numbers = set()
        for cursor in self.multi_cursor_manager.multi_cursors:
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            end_lookup = end - 1 if cursor.hasSelection() and end > start else end
            start_line = document.findBlock(start).blockNumber()
            end_line = document.findBlock(end_lookup).blockNumber()
            line_numbers.update(range(start_line, end_line + 1))

        ordered_lines = sorted(line_numbers)
        source_lines = [
            document.findBlockByNumber(line).text()
            for line in ordered_lines
        ]
        new_text, _offset, shifts = self.addRemoveComments(
            '\n'.join(source_lines)
        )
        replacement_lines = new_text.split('\n')

        edit_cursor = QTextCursor(document)
        edit_cursor.beginEditBlock()
        for line, replacement in reversed(
            list(zip(ordered_lines, replacement_lines))
        ):
            block = document.findBlockByNumber(line)
            line_cursor = QTextCursor(block)
            line_cursor.movePosition(
                QTextCursor.EndOfBlock,
                QTextCursor.KeepAnchor,
            )
            line_cursor.insertText(replacement)
        edit_cursor.endEditBlock()

        shifts_by_line = dict(zip(ordered_lines, shifts))

        def transform(line, column):
            index, shift = shifts_by_line.get(line, (-1, 0))
            if index != -1 and column > index:
                column = max(index, column + shift)
            return line, column

        self._restore_multi_cursor_states(states, transform)

    def _finish_comment_edit(self):
        self._cancel_pending_autocomplete()
        self.update()

    def addRemoveComments(self, text):
        prefix = getattr(self, 'comment_prefix', '#')
        suffix = getattr(self, 'comment_suffix', '')

        result = text
        ofs = 0
        shifts = []
        if text.strip():
            lines = text.split('\n')
            ind = 0
            while ind < len(lines) and not lines[ind].strip():
                ind += 1

            is_commented = False
            if ind < len(lines):
                stripped = lines[ind].strip()
                if stripped.startswith(prefix):
                    is_commented = True
                    # Check if suffix is needed and present
                    if suffix and not stripped.endswith(suffix):
                        is_commented = False

            if is_commented: # remove comment
                new_lines = []
                for i, x in enumerate(lines):
                    idx = x.find(prefix)
                    shift = 0
                    if idx != -1:
                        # remove suffix if exists
                        if suffix:
                            sidx = x.rfind(suffix)
                            if sidx != -1:
                                if sidx > 0 and x[sidx-1] == ' ':
                                    x = x[:sidx-1] + x[sidx+len(suffix):]
                                else:
                                    x = x[:sidx] + x[sidx+len(suffix):]

                        if len(x) > idx + len(prefix) and x[idx+len(prefix)] == ' ':
                            new_lines.append(x[:idx] + x[idx+len(prefix)+1:])
                            shift = -(len(prefix) + 1)
                            if i == ind:
                                ofs = shift
                        else:
                            new_lines.append(x[:idx] + x[idx+len(prefix):])
                            shift = -len(prefix)
                            if i == ind:
                                ofs = shift
                    else:
                        new_lines.append(x)
                    shifts.append((idx, shift))
                result = '\n'.join(new_lines)
            else:   # add comment
                new_lines = []
                for x in lines:
                    new_line = prefix + ' ' + x
                    if suffix:
                        new_line += ' ' + suffix
                    new_lines.append(new_line)
                result = '\n'.join(new_lines)
                shifts = [(0, len(prefix) + 1)] * len(lines)
                ofs = len(prefix) + 1
        else:
            shifts = [(0, 0)] * (text.count('\n') + 1)
        return result, ofs, shifts

    def insertText(self, comp):
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        self.document().documentLayout().blockSignals(True)
        if comp.complete:
            cursor.insertText(comp.complete)
        cursor = self.fixLine(cursor, comp)
        self.document().documentLayout().blockSignals(False)
        self.setTextCursor(cursor)
        self.update()

    def fixLine(self, cursor, comp):
        if self.isReadOnly():
            return cursor
        pos = cursor.position()
        linePos = cursor.positionInBlock()

        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.KeepAnchor)
        line = cursor.selectedText()
        cursor.removeSelectedText()

        start = line[:linePos]
        end = line[linePos:]
        to_remove = len(comp.name)
        if hasattr(comp, 'get_completion_prefix_length'):
            comp_len = len(comp.complete) if comp.complete else 0
            to_remove = comp.get_completion_prefix_length() + comp_len

        before = start[:-to_remove] if to_remove > 0 else start
        removed = start[len(before):]
        # Avoid duplicating an auto-closed quote when accepting a quoted string key.
        if (
            getattr(comp, 'type', None) == 'string'
            and len(comp.name) >= 2
            and comp.name[0] in ('"', "'")
            and comp.name[-1] == comp.name[0]
            and removed.startswith(comp.name[0])
            and end.startswith(comp.name[-1])
        ):
            end = end[1:]
        br = ''
        ofs = 0
        if hasattr(comp, 'end_char'):
            if addEndBracket and before and comp.end_char:
                brackets = {'"':'"', "'":"'"}#, '(':')', '[':']'}
                if before[-1] in brackets:
                    # Respect preferred quote style from settings
                    prefer_single_quotes = self.p.preferSingleQuotes_act.isChecked() if hasattr(self.p, 'preferSingleQuotes_act') else False
                    preferred_quote = "'" if prefer_single_quotes else '"'

                    # Convert the opening quote if it does not match preference
                    if before[-1] != preferred_quote:
                        before = before[:-1] + preferred_quote

                    ofs = 1
                    br = preferred_quote

                    # Convert or match the closing quote in end if it exists
                    if end and end[0] in brackets:
                        end = preferred_quote + end[1:]
                        br = ''

        # Auto-add parenthesis for Python functions/methods/classes
        if (
            hasattr(comp, 'type')
            and comp.type in ('function', 'class', 'method')
            and self._current_file_extension() != '.mel'
        ):
            is_import = bool(re.match(r'^\s*(from|import)\b', start))
            if not end.startswith('(') and not is_import:
                br += '()'
                ofs += 1 # Move cursor inside the parenthesis
        elif (
            hasattr(comp, 'type')
            and comp.type in ('function', 'method', 'param', 'keyword')
            and self._current_file_extension() == '.mel'
        ):
            if not end[:1].isspace():
                br += ' '
                ofs += 1

        res = before + comp.name + br + end

        cursor.beginEditBlock()
        cursor.insertText(res)
        cursor.endEditBlock()
        cursor.clearSelection()
        new_pos = pos - linePos + len(before) + len(comp.name) + ofs
        cursor.setPosition(new_pos, QTextCursor.MoveAnchor)
        return cursor

    def duplicate(self):
        if self.isReadOnly():
            return
        manager = self.multi_cursor_manager
        if manager.has_manual_cursors():
            groups = self._multi_cursor_line_groups()
            states = self._capture_multi_cursor_states()
            document = self.document()
            edit_cursor = QTextCursor(document)
            edit_cursor.beginEditBlock()
            try:
                for start_line, end_line in reversed(groups):
                    lines = [
                        document.findBlockByNumber(line).text()
                        for line in range(start_line, end_line + 1)
                    ]
                    insertion = QTextCursor(
                        document.findBlockByNumber(end_line)
                    )
                    insertion.movePosition(QTextCursor.EndOfBlock)
                    insertion.insertText('\n' + '\n'.join(lines))
            finally:
                edit_cursor.endEditBlock()

            def duplicate_position(line, column):
                offset = 0
                for start_line, end_line in groups:
                    length = end_line - start_line + 1
                    if start_line <= line <= end_line:
                        return line + offset + length, column
                    if end_line < line:
                        offset += length
                return line + offset, column

            self._restore_multi_cursor_states(states, duplicate_position)
            self._cancel_pending_autocomplete()
            return

        cursor = self.textCursor()
        current_cursor_pos = cursor.position()

        if cursor.hasSelection(): # duplicate selected
            sel = cursor.selectedText()
            end = cursor.selectionEnd()
            cursor.setPosition(end)
            cursor.insertText(sel)
            cursor.setPosition(end,QTextCursor.KeepAnchor)
            self.setTextCursor(cursor)
        else: # duplicate line
            block = cursor.block()
            line = block.text()
            column = current_cursor_pos - block.position()
            insertion_pos = block.position() + block.length() - 1
            cursor.setPosition(insertion_pos)
            cursor.insertText('\n'+line)
            cursor.setPosition(insertion_pos + 1 + min(column, self._utf16_len(line)))
            self.setTextCursor(cursor)

        self._cancel_pending_autocomplete()
        self.highlight_current_line()

    def deleteLine(self):
        if self.isReadOnly():
            return
        manager = self.multi_cursor_manager
        if manager.has_manual_cursors():
            groups = self._multi_cursor_line_groups()
            cursor_targets = []
            for cursor in manager.multi_cursors:
                line = self.document().findBlock(
                    cursor.selectionStart()
                ).blockNumber()
                column = 0 if cursor.hasSelection() else cursor.positionInBlock()
                for start_line, end_line in groups:
                    if start_line <= line <= end_line:
                        deleted_before = sum(
                            group_end - group_start + 1
                            for group_start, group_end in groups
                            if group_end < start_line
                        )
                        cursor_targets.append(
                            (start_line - deleted_before, column)
                        )
                        break

            document = self.document()
            edit_cursor = QTextCursor(document)
            edit_cursor.beginEditBlock()
            try:
                for start_line, end_line in reversed(groups):
                    start_block = document.findBlockByNumber(start_line)
                    end_block = document.findBlockByNumber(end_line)
                    after_block = end_block.next()
                    deletion = QTextCursor(document)
                    if after_block.isValid():
                        deletion.setPosition(start_block.position())
                        deletion.setPosition(
                            after_block.position(),
                            QTextCursor.KeepAnchor,
                        )
                    elif start_block.previous().isValid():
                        previous = start_block.previous()
                        deletion.setPosition(
                            previous.position() + len(previous.text())
                        )
                        deletion.setPosition(
                            document.characterCount() - 1,
                            QTextCursor.KeepAnchor,
                        )
                    else:
                        deletion.setPosition(0)
                        deletion.setPosition(
                            document.characterCount() - 1,
                            QTextCursor.KeepAnchor,
                        )
                    deletion.removeSelectedText()
            finally:
                edit_cursor.endEditBlock()

            last_line = document.blockCount() - 1
            manager.multi_cursors = []
            for line, column in cursor_targets:
                block = document.findBlockByNumber(min(line, last_line))
                cursor = QTextCursor(document)
                cursor.setPosition(
                    block.position() + min(column, len(block.text()))
                )
                manager.multi_cursors.append(cursor)
            self._finish_multi_cursor_edit()
            return

        cursor = self.textCursor()
        cursor.beginEditBlock()

        if cursor.hasSelection():
            start = cursor.selectionStart()
            end = cursor.selectionEnd()

            if end > start:
                cursor.setPosition(end)
                if cursor.atBlockStart():
                    end -= 1

            cursor.setPosition(start)
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.setPosition(end, QTextCursor.KeepAnchor)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.KeepAnchor)

            cursor.removeSelectedText()
            if cursor.atEnd() and cursor.position() > 0:
                cursor.deletePreviousChar()
            else:
                cursor.deleteChar()
        else:
            column = cursor.positionInBlock()
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.KeepAnchor)

            cursor.removeSelectedText()
            if cursor.atEnd() and cursor.position() > 0:
                cursor.deletePreviousChar()
            else:
                cursor.deleteChar()

            block = cursor.block()
            cursor.setPosition(
                block.position() + min(column, self._utf16_len(block.text()))
            )

        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self._cancel_pending_autocomplete()
        self.highlight_current_line()

    def removeTabs(self, text):
        new_lines = []
        for line in text.split('\n'):
            content = line.lstrip(' \t')
            leading_length = len(line) - len(content)
            indentation = line[:leading_length].expandtabs(indentLen)
            new_lines.append(indentation[indentLen:] + content)
        return '\n'.join(new_lines)

    def addTabs(self, text):
        lines = [(' '*indentLen)+x for x in text.split('\n')]
        return '\n'.join(lines)

    def selectBlocks(self):
        self.document().documentLayout().blockSignals(True)
        try:
            cursor = self.textCursor()
            start, end = cursor.selectionStart(), cursor.selectionEnd()
            cursor.setPosition(start)
            cursor.movePosition(QTextCursor.StartOfBlock)
            cursor.setPosition(end, QTextCursor.KeepAnchor)
            cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            self.setTextCursor(cursor)
        finally:
            self.document().documentLayout().blockSignals(False)

    def getSelection(self):
        cursor = self.textCursor()
        text = cursor.selection().toPlainText()
        return text

    def addText(self, text):
        if self.completer:
                self.completer.updateCompleteList()
        self.blockSignals(True)
        self.setPlainText(text)
        self.document().clearUndoRedoStacks()
        self.blockSignals(False)
        self.recompute_folding_regions()
        self.apply_folding_visibility()

    ########################### DROP
    def dragEnterEvent(self, event):
        event.acceptProposedAction()
        QPlainTextEdit.dragEnterEvent(self,event)

    def dragMoveEvent(self, event):
        event.acceptProposedAction()
        QPlainTextEdit.dragMoveEvent(self,event)

    def dragLeaveEvent(self, event):
        event.accept()
        QPlainTextEdit.dragLeaveEvent(self,event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = url.toLocalFile()
                    if os.path.isfile(file_path):
                        if hasattr(self.p, 'openRecentFile'):
                            self.p.openRecentFile(file_path)
            return

        event.acceptProposedAction()
        if managers.context in managers.dropEvents and event.mimeData().hasText():
            mim = event.mimeData()
            text = mim.text()
            namespace = self.p.namespace
            text = managers.dropEvents[managers.context](namespace, text, event)
            mim.setText(text)
            QPlainTextEdit.dropEvent(self,event)
        else:
            QPlainTextEdit.dropEvent(self,event)

    def wheelEvent(self, event):
        if event.modifiers() == Qt.ControlModifier:
            if self.completer:
                self.completer.updateCompleteList()
            if event.angleDelta().y() > 0:
                self.changeFontSize(True)
            else:
                self.changeFontSize(False)
        else:
            QPlainTextEdit.wheelEvent(self, event)


    def insertFromMimeData (self, source ):
        self._cancel_pending_autocomplete()
        self._suppress_autocomplete = True
        text = source.text()
        self.insertPlainText(text)

    def mousePressEvent(self, event):
        self._cancel_pending_autocomplete()
        if not hasattr(event, 'button'):
            return

        if event.modifiers() & Qt.ControlModifier:
            # Add cursor on Ctrl+Click
            cursor = self.cursorForPosition(event.pos())
            self.multi_cursor_manager.add_cursor_at(cursor)
            self.highlight_current_line()
            return

        cleared_multi_cursors = (
            event.button() == Qt.LeftButton
            and self.multi_cursor_manager.has_cursors()
        )
        if cleared_multi_cursors:
            self.multi_cursor_manager.clear()

        super(inputClass, self).mousePressEvent(event)
        if cleared_multi_cursors:
            self.highlight_current_line()

    def function_cmd(self, function):
        selectedText = self.get_current_word()
        if self._current_file_extension() == '.mel' and function in ('help', 'print'):
            expr = selectedText.strip().rstrip(';').strip()
            if not expr:
                return ''
            if function == 'help':
                return f'help {expr};'
            return f'print({expr});'
        cmd = '{0}({1})'.format(function, selectedText)
        return cmd

    def get_current_word(self):
        cursor = self.textCursor()
        selectedText = cursor.selection().toPlainText()
        if not selectedText:
            cursor.select(QTextCursor.WordUnderCursor)
            if self._current_file_extension() == '.mel':
                start = cursor.selectionStart()
                if start > 0 and self.document().characterAt(start - 1) == '$':
                    end = cursor.selectionEnd()
                    cursor.setPosition(start - 1, QTextCursor.MoveAnchor)
                    cursor.setPosition(end, QTextCursor.KeepAnchor)
            self.setTextCursor(cursor)
            selectedText = cursor.selection().toPlainText()
        return selectedText

    def selectWord(self, pattern, number, replace=None, case_sensitive=False):
        return self.search_service.select_word(pattern, number, replace, case_sensitive)

    def replaceAll(self, find, rep, case_sensitive=False):
        self.search_service.replace_all(find, rep, case_sensitive)

    # --- Multi-Cursor / Multi-Selection Support ---
    def _run_manual_multi_select(self, callback):
        self._cancel_pending_autocomplete()
        timer = getattr(self, '_occurrence_selection_timer', None)
        if timer is not None:
            timer.stop()
        self._is_manual_multi_selecting = True
        try:
            callback()
        finally:
            self._is_manual_multi_selecting = False

    def select_next_occurrence(self):
        self._run_manual_multi_select(self.multi_cursor_manager.select_next_occurrence)

    def select_all_occurrences(self):
        self._run_manual_multi_select(self.multi_cursor_manager.select_all_occurrences)

    def next_selection(self):
        self._run_manual_multi_select(self.multi_cursor_manager.next_selection)

    def previous_selection(self):
        self._run_manual_multi_select(self.multi_cursor_manager.previous_selection)

    def add_cursors_to_line_ends(self):
        self._run_manual_multi_select(self.multi_cursor_manager.add_cursors_to_line_ends)

    def add_cursor_above(self):
        self._run_manual_multi_select(self.multi_cursor_manager.add_cursor_above)

    def add_cursor_below(self):
        self._run_manual_multi_select(self.multi_cursor_manager.add_cursor_below)


    def auto_select_all_occurrences(self):
        if self._is_auto_selecting or getattr(self, '_is_manual_multi_selecting', False):
            timer = getattr(self, '_occurrence_selection_timer', None)
            if timer is not None:
                timer.stop()
            return

        if not self._highlight_all_occurrences_enabled():
            timer = getattr(self, '_occurrence_selection_timer', None)
            if timer is not None:
                timer.stop()
            return

        timer = getattr(self, '_occurrence_selection_timer', None)
        if timer is None:
            self._apply_auto_select_all_occurrences()
        else:
            timer.start(75)

    def _highlight_all_occurrences_enabled(self):
        action = getattr(
            getattr(self, 'p', None),
            'highlightAllOccurrences_act',
            None,
        )
        if action is not None:
            return action.isChecked()
        data = getattr(self, 'data', {}) or {}
        return data.get('highlight_all_occurrences', True)

    def _apply_auto_select_all_occurrences(self):
        if (
            self._is_auto_selecting
            or getattr(self, '_is_manual_multi_selecting', False)
            or not self._highlight_all_occurrences_enabled()
        ):
            return

        cursor = self.textCursor()
        if cursor.hasSelection():
            # Avoid selecting just empty spaces
            text = cursor.selectedText()
            if text and '\u2029' not in text and text.strip():
                self._is_auto_selecting = True
                try:
                    self.select_all_occurrences()
                finally:
                    self._is_auto_selecting = False
                if hasattr(self.p, 'out') and hasattr(self.p.out, 'highlight_word'):
                    self.p.out.highlight_word(text)
            else:
                if hasattr(self.p, 'out') and hasattr(self.p.out, 'highlight_word'):
                    self.p.out.highlight_word("")
        else:
            if hasattr(self.p, 'out') and hasattr(self.p.out, 'highlight_word'):
                self.p.out.highlight_word("")
            if (
                self.multi_cursor_manager.has_cursors()
                and getattr(
                    self.multi_cursor_manager,
                    'is_auto_populated',
                    False,
                )
            ):
                self.multi_cursor_manager.clear()
                self.highlight_current_line()

    # Clear multi-cursor selections on standard clipboard and undo/redo operations
    def undo(self):
        if self.multi_cursor_manager.has_cursors():
            self.multi_cursor_manager.clear()
        line_move = self._line_move_for_undo()
        scroll_state = (
            self._capture_scroll_state()
            if line_move is not None
            else None
        )
        self._is_undo_redo = True
        try:
            super(inputClass, self).undo()
            if line_move is not None:
                self._restore_block_states(
                    line_move['first_block'],
                    line_move['before_states'],
                )
                self._restore_cursor_state(line_move['before_cursor'])
                self._restore_scroll_state(scroll_state)
                line_move['undone'] = True
                line_move['redo_steps'] = self.document().availableRedoSteps()
        finally:
            self._is_undo_redo = False

    def redo(self):
        if self.multi_cursor_manager.has_cursors():
            self.multi_cursor_manager.clear()
        line_move = self._line_move_for_redo()
        scroll_state = (
            self._capture_scroll_state()
            if line_move is not None
            else None
        )
        self._is_undo_redo = True
        try:
            super(inputClass, self).redo()
            if line_move is not None:
                self._restore_block_states(
                    line_move['first_block'],
                    line_move['after_states'],
                )
                self._restore_cursor_state(line_move['after_cursor'])
                self._restore_scroll_state(scroll_state)
                line_move['undone'] = False
                line_move['undo_steps'] = self.document().availableUndoSteps()
                line_move['redo_steps'] = None
        finally:
            self._is_undo_redo = False

    def cut(self):
        if self.isReadOnly():
            return
        self._cancel_pending_autocomplete()
        self._suppress_autocomplete = True
        manager = self.multi_cursor_manager
        if manager.has_manual_cursors():
            full_lines = self._has_full_line_multi_selections()
            self.copy()
            if full_lines:
                self.deleteLine()
                return

            cursors = sorted(
                manager.multi_cursors,
                key=lambda cursor: cursor.selectionStart(),
                reverse=True,
            )
            edit_cursor = self.textCursor()
            edit_cursor.beginEditBlock()
            try:
                for cursor in cursors:
                    if cursor.hasSelection():
                        cursor.removeSelectedText()
            finally:
                edit_cursor.endEditBlock()
            self._finish_multi_cursor_edit()
            return
        super(inputClass, self).cut()

    def copy(self):
        self._cancel_pending_autocomplete()
        self._suppress_autocomplete = True
        manager = self.multi_cursor_manager
        if manager.has_manual_cursors():
            cursors = sorted(
                manager.multi_cursors,
                key=lambda cursor: cursor.selectionStart(),
            )
            parts = [
                cursor.selection().toPlainText()
                for cursor in cursors
                if cursor.hasSelection()
            ]
            if parts:
                clipboard_text = '\n'.join(parts)
                self._multi_cursor_clipboard_parts = tuple(parts)
                self._multi_cursor_clipboard_text = clipboard_text
                self._multi_cursor_clipboard_full_lines = (
                    self._has_full_line_multi_selections()
                )
                QApplication.clipboard().setText(clipboard_text)
            return
        self._multi_cursor_clipboard_parts = None
        self._multi_cursor_clipboard_text = None
        self._multi_cursor_clipboard_full_lines = False
        super(inputClass, self).copy()

    def paste(self):
        if self.isReadOnly():
            return
        self._cancel_pending_autocomplete()
        self._suppress_autocomplete = True
        manager = self.multi_cursor_manager
        if manager.has_manual_cursors():
            clipboard_text = QApplication.clipboard().text()
            cursors = sorted(
                manager.multi_cursors,
                key=lambda cursor: cursor.selectionStart(),
            )
            stored_parts = getattr(self, '_multi_cursor_clipboard_parts', None)
            stored_text = getattr(self, '_multi_cursor_clipboard_text', None)
            if (
                stored_text == clipboard_text
                and stored_parts is not None
                and len(stored_parts) == len(cursors)
            ):
                if (
                    getattr(
                        self,
                        '_multi_cursor_clipboard_full_lines',
                        False,
                    )
                    and not any(cursor.hasSelection() for cursor in cursors)
                ):
                    replacements = tuple(part + '\n' for part in stored_parts)
                else:
                    replacements = stored_parts
            else:
                replacements = (clipboard_text,) * len(cursors)

            edit_cursor = self.textCursor()
            edit_cursor.beginEditBlock()
            try:
                for cursor, text in reversed(
                    list(zip(cursors, replacements))
                ):
                    cursor.insertText(text)
            finally:
                edit_cursor.endEditBlock()
            self._finish_multi_cursor_edit()
            return
        super(inputClass, self).paste()

    @staticmethod
    def _utf16_len(text):
        return len(text.encode('utf-16-le')) // 2

    def has_line_selection(self):
        return bool(self.textCursor().hasSelection())

    def _apply_line_transform(self, transform_fn, whole_document=False):
        if self.isReadOnly():
            return
        doc = self.document()
        cursor = self.textCursor()
        original_pos = cursor.position()

        edit_cursor = QTextCursor(doc)
        if whole_document:
            if self.multi_cursor_manager.has_manual_cursors():
                self.multi_cursor_manager.clear()
            edit_cursor.movePosition(QTextCursor.Start)
            edit_cursor.movePosition(QTextCursor.End, QTextCursor.KeepAnchor)
            block_start = 0
        else:
            if not cursor.hasSelection():
                return False
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            if end > start and end == doc.findBlock(end).position():
                end -= 1
            edit_cursor.setPosition(start)
            edit_cursor.movePosition(QTextCursor.StartOfBlock)
            block_start = edit_cursor.position()
            edit_cursor.setPosition(end, QTextCursor.KeepAnchor)
            edit_cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)

        text = edit_cursor.selection().toPlainText()
        new_lines = transform_fn(text.split('\n'))
        if not new_lines and not whole_document:
            end_block = doc.findBlock(edit_cursor.selectionEnd())
            if end_block.next().isValid():
                edit_cursor.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor)
            elif block_start > 0:
                new_end = edit_cursor.selectionEnd()
                edit_cursor.setPosition(block_start - 1)
                edit_cursor.setPosition(new_end, QTextCursor.KeepAnchor)
                block_start = block_start - 1
            if not whole_document and self.multi_cursor_manager.has_manual_cursors():
                self.multi_cursor_manager.clear()
            edit_cursor.beginEditBlock()
            edit_cursor.removeSelectedText()
            edit_cursor.endEditBlock()
            edit_cursor.setPosition(min(block_start, max(0, doc.characterCount() - 1)))
            self.setTextCursor(edit_cursor)
            self._cancel_pending_autocomplete()
            self.update()
            return True

        new_text = '\n'.join(new_lines)
        if new_text == text:
            return False

        if not whole_document and self.multi_cursor_manager.has_manual_cursors():
            self.multi_cursor_manager.clear()
        edit_cursor.beginEditBlock()
        edit_cursor.insertText(new_text)
        end_after_insert = edit_cursor.position()
        edit_cursor.endEditBlock()

        if whole_document:
            max_pos = max(0, doc.characterCount() - 1)
            restore_cursor = QTextCursor(doc)
            restore_cursor.setPosition(min(original_pos, max_pos))
            self.setTextCursor(restore_cursor)
        else:
            edit_cursor.setPosition(block_start)
            edit_cursor.setPosition(end_after_insert, QTextCursor.KeepAnchor)
            self.setTextCursor(edit_cursor)

        self._cancel_pending_autocomplete()
        self.update()
        return True

    def sort_lines(
        self,
        reverse=False,
        case_sensitive=False,
        natural=False,
        by_length=False,
        whole_document=False,
    ):
        return self._apply_line_transform(
            lambda lines: line_operations.sort_lines(
                lines,
                reverse=reverse,
                case_sensitive=case_sensitive,
                natural=natural,
                by_length=by_length,
            ),
            whole_document=whole_document,
        )

    def reverse_lines(self, whole_document=False):
        return self._apply_line_transform(
            line_operations.reverse_lines,
            whole_document=whole_document,
        )

    def remove_duplicate_lines(self, whole_document=False):
        return self._apply_line_transform(
            line_operations.remove_duplicate_lines,
            whole_document=whole_document,
        )

    def remove_empty_lines(self, whole_document=False):
        return self._apply_line_transform(
            line_operations.remove_empty_lines,
            whole_document=whole_document,
        )

    def collapse_blank_lines(self, whole_document=False):
        return self._apply_line_transform(
            line_operations.collapse_blank_lines,
            whole_document=whole_document,
        )

    def align_lines(self, separator, whole_document=False):
        return self._apply_line_transform(
            lambda lines: line_operations.align_lines(lines, separator),
            whole_document=whole_document,
        )

    def join_lines(self):
        if self.isReadOnly():
            return
        doc = self.document()
        if self.multi_cursor_manager.has_manual_cursors():
            raw_groups = self._multi_cursor_line_groups()
            if not raw_groups:
                return False
            expanded = []
            last_line = doc.blockCount() - 1
            for start_line, end_line in raw_groups:
                if start_line == end_line and start_line < last_line:
                    end_line = start_line + 1
                if expanded and start_line <= expanded[-1][1]:
                    expanded[-1] = (expanded[-1][0], max(expanded[-1][1], end_line))
                else:
                    expanded.append((start_line, end_line))

            existing_cursors = list(self.multi_cursor_manager.multi_cursors)
            edit_cursor = QTextCursor(doc)
            edit_cursor.beginEditBlock()
            new_cursors = []
            changed = False
            try:
                for start_line, end_line in reversed(expanded):
                    if start_line == end_line:
                        for mc in reversed(existing_cursors):
                            if doc.findBlock(mc.position()).blockNumber() == start_line:
                                new_cursors.append(QTextCursor(mc))
                        continue
                    start_block = doc.findBlockByNumber(start_line)
                    end_block = doc.findBlockByNumber(end_line)
                    if not start_block.isValid() or not end_block.isValid():
                        continue
                    start_pos = start_block.position()
                    join_col = self._utf16_len(start_block.text().rstrip())
                    range_cursor = QTextCursor(doc)
                    range_cursor.setPosition(start_pos)
                    range_cursor.setPosition(end_block.position(), QTextCursor.KeepAnchor)
                    range_cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                    joined = line_operations.join_lines(
                        range_cursor.selection().toPlainText().split('\n')
                    )
                    range_cursor.insertText(joined)
                    changed = True
                    pos_cursor = QTextCursor(doc)
                    pos_cursor.setPosition(
                        start_pos + min(join_col, self._utf16_len(joined))
                    )
                    new_cursors.append(pos_cursor)
            finally:
                edit_cursor.endEditBlock()
            if changed:
                self.multi_cursor_manager.multi_cursors = list(reversed(new_cursors))
                self.multi_cursor_manager.deduplicate_and_sort_cursors()
                self._finish_multi_cursor_edit()
            return changed

        cursor = self.textCursor()
        if cursor.hasSelection():
            start_block = doc.findBlock(cursor.selectionStart()).blockNumber()
            end = cursor.selectionEnd()
            if end > cursor.selectionStart() and end == doc.findBlock(end).position():
                end -= 1
            end_block = doc.findBlock(end).blockNumber()
            if end_block > start_block:
                return self._apply_line_transform(
                    lambda lines: [line_operations.join_lines(lines)],
                    whole_document=False,
                )

        block = cursor.block()
        next_block = block.next()
        if not next_block.isValid():
            return False

        block_pos = block.position()
        join_col = self._utf16_len(block.text().rstrip())
        joined = line_operations.join_lines([block.text(), next_block.text()])
        edit_cursor = QTextCursor(doc)
        edit_cursor.setPosition(block_pos)
        edit_cursor.setPosition(next_block.position(), QTextCursor.KeepAnchor)
        edit_cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        edit_cursor.beginEditBlock()
        edit_cursor.insertText(joined)
        edit_cursor.endEditBlock()

        edit_cursor.setPosition(block_pos + min(join_col, self._utf16_len(joined)))
        self.setTextCursor(edit_cursor)
        self._cancel_pending_autocomplete()
        self.update()
        return True

    def _insert_blank_line_above_block(self, doc, block):
        block_text = block.text()
        indent = block_text[:len(block_text) - len(block_text.lstrip(' \t'))]
        block_pos = block.position()
        saved_state = self._capture_block_state(block)

        edit_cursor = QTextCursor(doc)
        edit_cursor.setPosition(block_pos)
        edit_cursor.insertText(indent + '\n')

        new_blank_block = doc.findBlock(block_pos)
        new_blank_block.setUserData(None)
        shifted_block = new_blank_block.next()
        if shifted_block.isValid():
            self._restore_block_states(shifted_block.blockNumber(), [saved_state])
        return block_pos + self._utf16_len(indent)

    def insert_line_above(self):
        if self.isReadOnly():
            return
        doc = self.document()
        if self.multi_cursor_manager.has_manual_cursors():
            line_numbers = sorted(
                {doc.findBlock(c.position()).blockNumber() for c in self.multi_cursor_manager.multi_cursors}
            )
            edit_cursor = QTextCursor(doc)
            edit_cursor.beginEditBlock()
            new_cursors = []
            try:
                for line_num in reversed(line_numbers):
                    block = doc.findBlockByNumber(line_num)
                    if block.isValid():
                        target_pos = self._insert_blank_line_above_block(doc, block)
                        c = QTextCursor(doc)
                        c.setPosition(target_pos)
                        new_cursors.append(c)
            finally:
                edit_cursor.endEditBlock()
            if new_cursors:
                self.multi_cursor_manager.multi_cursors = list(reversed(new_cursors))
                self.multi_cursor_manager.deduplicate_and_sort_cursors()
                self._finish_multi_cursor_edit()
            return

        block = self.textCursor().block()
        edit_cursor = QTextCursor(doc)
        edit_cursor.beginEditBlock()
        target_pos = self._insert_blank_line_above_block(doc, block)
        edit_cursor.endEditBlock()

        edit_cursor.setPosition(target_pos)
        self.setTextCursor(edit_cursor)
        self._cancel_pending_autocomplete()
        self.update()

    def insert_line_below(self):
        if self.isReadOnly():
            return
        doc = self.document()
        if self.multi_cursor_manager.has_manual_cursors():
            line_numbers = sorted(
                {doc.findBlock(c.position()).blockNumber() for c in self.multi_cursor_manager.multi_cursors}
            )
            edit_cursor = QTextCursor(doc)
            edit_cursor.beginEditBlock()
            new_cursors = []
            try:
                for line_num in reversed(line_numbers):
                    block = doc.findBlockByNumber(line_num)
                    if not block.isValid():
                        continue
                    block_text = block.text()
                    indent = block_text[:len(block_text) - len(block_text.lstrip(' \t'))]
                    c = QTextCursor(doc)
                    c.setPosition(block.position())
                    c.movePosition(QTextCursor.EndOfBlock)
                    c.insertText('\n' + indent)
                    new_cursors.append(c)
            finally:
                edit_cursor.endEditBlock()
            if new_cursors:
                self.multi_cursor_manager.multi_cursors = list(reversed(new_cursors))
                self.multi_cursor_manager.deduplicate_and_sort_cursors()
                self._finish_multi_cursor_edit()
            return

        block = self.textCursor().block()
        block_text = block.text()
        indent = block_text[:len(block_text) - len(block_text.lstrip(' \t'))]

        edit_cursor = QTextCursor(doc)
        edit_cursor.setPosition(block.position())
        edit_cursor.movePosition(QTextCursor.EndOfBlock)
        edit_cursor.beginEditBlock()
        edit_cursor.insertText('\n' + indent)
        edit_cursor.endEditBlock()

        self.setTextCursor(edit_cursor)
        self._cancel_pending_autocomplete()
        self.update()

    def transform_case(self, mode):
        if self.isReadOnly():
            return
        if self.multi_cursor_manager.has_manual_cursors():
            if self._replace_multi_cursor_selections(
                lambda text: line_operations.transform_case(text, mode)
            ):
                return
            doc = self.document()
            cursors = []
            for mc in self.multi_cursor_manager.multi_cursors:
                work = QTextCursor(mc)
                word_range = None
                rel_offset = None
                if not work.hasSelection():
                    orig_pos = work.position()
                    work.select(QTextCursor.WordUnderCursor)
                    word_range = (work.selectionStart(), work.selectionEnd())
                    rel_offset = orig_pos - work.selectionStart()
                cursors.append((work, word_range, rel_offset))
            edit_cursor = QTextCursor(doc)
            edit_cursor.beginEditBlock()
            updated = []
            transformed_words = {}
            try:
                for work, word_range, rel_offset in reversed(cursors):
                    if word_range is not None:
                        if word_range not in transformed_words:
                            word_start = work.selectionStart()
                            text = work.selection().toPlainText()
                            transformed = line_operations.transform_case(text, mode)
                            if text and transformed != text:
                                work.insertText(transformed)
                            start_cursor = QTextCursor(doc)
                            start_cursor.setPosition(word_start)
                            transformed_words[word_range] = (
                                start_cursor, self._utf16_len(transformed)
                            )
                        start_cursor, word_length = transformed_words[word_range]
                        res = QTextCursor(doc)
                        res.setPosition(start_cursor.position() + min(rel_offset, word_length))
                        updated.append(res)
                    else:
                        start = work.selectionStart()
                        end_after = work.selectionEnd()
                        text = work.selection().toPlainText()
                        transformed = line_operations.transform_case(text, mode)
                        if transformed != text:
                            work.insertText(transformed)
                            end_after = work.position()
                        res = QTextCursor(doc)
                        res.setPosition(start)
                        res.setPosition(end_after, QTextCursor.KeepAnchor)
                        updated.append(res)
            finally:
                edit_cursor.endEditBlock()
            if updated:
                self.multi_cursor_manager.multi_cursors = list(reversed(updated))
                self.multi_cursor_manager.deduplicate_and_sort_cursors()
                self._finish_multi_cursor_edit()
            return

        cursor = self.textCursor()
        if cursor.hasSelection():
            selected = cursor.selection().toPlainText()
            transformed = line_operations.transform_case(selected, mode)
            if transformed == selected:
                return
            start = cursor.selectionStart()
            cursor.beginEditBlock()
            cursor.insertText(transformed)
            end_after = cursor.position()
            cursor.endEditBlock()
            cursor.setPosition(start)
            cursor.setPosition(end_after, QTextCursor.KeepAnchor)
            self.setTextCursor(cursor)
            self._cancel_pending_autocomplete()
            self.update()
            return

        original_pos = cursor.position()
        word_cursor = QTextCursor(cursor)
        word_cursor.select(QTextCursor.WordUnderCursor)
        word_text = word_cursor.selection().toPlainText()
        if not word_text:
            return
        transformed = line_operations.transform_case(word_text, mode)
        if transformed == word_text:
            return
        word_start = word_cursor.selectionStart()
        rel_offset = max(0, original_pos - word_start)
        word_cursor.beginEditBlock()
        word_cursor.insertText(transformed)
        word_cursor.endEditBlock()

        restore_cursor = QTextCursor(self.document())
        restore_cursor.setPosition(word_start + min(rel_offset, self._utf16_len(transformed)))
        self.setTextCursor(restore_cursor)
        self._cancel_pending_autocomplete()
        self.update()

    def _indent_or_unindent_multi_cursor(self, indent):
        doc = self.document()
        states = self._capture_multi_cursor_states()
        line_numbers = self._multi_cursor_line_numbers()
        deltas = {}
        edit_cursor = QTextCursor(doc)
        edit_cursor.beginEditBlock()
        try:
            for line_num in reversed(line_numbers):
                block = doc.findBlockByNumber(line_num)
                if not block.isValid():
                    continue
                old_text = block.text()
                new_text = self.addTabs(old_text) if indent else self.removeTabs(old_text)
                if new_text == old_text:
                    continue
                c = QTextCursor(block)
                c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                c.insertText(new_text)
                deltas[line_num] = self._utf16_len(new_text) - self._utf16_len(old_text)
        finally:
            edit_cursor.endEditBlock()

        def _transform(line, col):
            delta = deltas.get(line, 0)
            return line, max(0, col + delta)

        self._restore_multi_cursor_states(states, _transform)
        self._cancel_pending_autocomplete()

    def indent_lines(self):
        if self.isReadOnly():
            return
        if self.multi_cursor_manager.has_manual_cursors():
            self._indent_or_unindent_multi_cursor(True)
            return
        cursor = self.textCursor()
        if cursor.hasSelection():
            self.moveSelected(True)
            return

        block = cursor.block()
        column = cursor.positionInBlock()
        indent_str = ' ' * indentLen
        edit_cursor = QTextCursor(block)
        edit_cursor.beginEditBlock()
        edit_cursor.insertText(indent_str)
        edit_cursor.endEditBlock()

        edit_cursor.setPosition(block.position() + column + indentLen)
        self.setTextCursor(edit_cursor)
        self._cancel_pending_autocomplete()
        self.update()

    def unindent_lines(self):
        if self.isReadOnly():
            return
        if self.multi_cursor_manager.has_manual_cursors():
            self._indent_or_unindent_multi_cursor(False)
            return
        if self.textCursor().hasSelection():
            self.moveSelected(False)
            return
        self._outdent_current_line()
