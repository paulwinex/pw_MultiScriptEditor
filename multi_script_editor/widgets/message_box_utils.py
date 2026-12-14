from multi_script_editor.vendor.Qt.QtCore import QEvent, QObject, QPoint, Qt
from multi_script_editor.vendor.Qt.QtWidgets import (
    QAbstractButton,
    QApplication,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QWidget,
)


_NAV_KEYS = (
    Qt.Key_Left,
    Qt.Key_Right,
    Qt.Key_Up,
    Qt.Key_Down,
    Qt.Key_Tab,
    Qt.Key_Backtab,
)

_ACTION_KEYS = (
    Qt.Key_Return,
    Qt.Key_Enter,
    Qt.Key_Space,
    Qt.Key_Escape,
)


class _MessageBoxKeyboardNavFilter(QObject):
    """Ensure QMessageBox buttons support Tab and arrow-key navigation in DCC hosts."""

    def __init__(self, msg_box, default_button=None):
        super(_MessageBoxKeyboardNavFilter, self).__init__(msg_box)
        self._msg_box = msg_box
        self._default_button = default_button
        self._app_filter_installed = False
        self._filtered_buttons = set()

    def _sync_buttons(self):
        msg_box = self._msg_box
        if msg_box is None:
            return
        for btn in msg_box.buttons():
            if not isinstance(btn, QAbstractButton):
                continue
            btn.setFocusPolicy(Qt.StrongFocus)
            if isinstance(btn, QPushButton):
                btn.setAutoDefault(True)
            btn_id = id(btn)
            if btn_id not in self._filtered_buttons:
                btn.installEventFilter(self)
                self._filtered_buttons.add(btn_id)

    def _install_app_filter(self):
        if self._app_filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            # Qt dispatches app-level event filters in LIFO order, so installing on
            # Show places this filter ahead of host DCC global hotkey filters.
            app.installEventFilter(self)
            self._app_filter_installed = True

    def _remove_app_filter(self):
        if not self._app_filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except RuntimeError:
                pass
        self._app_filter_installed = False

    def _is_target_in_msg_box(self, obj):
        msg_box = self._msg_box
        if msg_box is None:
            return False
        if obj is msg_box:
            return True
        if isinstance(obj, QWidget) and msg_box.isAncestorOf(obj):
            return True
        win_handle = msg_box.windowHandle()
        return win_handle is not None and obj is win_handle

    def _navigable_buttons(self):
        msg_box = self._msg_box
        if msg_box is None:
            return []
        visible = msg_box.isVisible()
        buttons = [
            btn
            for btn in msg_box.buttons()
            if isinstance(btn, QAbstractButton)
            and btn.isEnabled()
            and (btn.isVisible() if visible else not btn.isHidden())
        ]
        if visible and len(buttons) > 1:
            buttons = [
                btn
                for _, btn in sorted(
                    enumerate(buttons),
                    key=lambda item: (
                        item[1].mapTo(msg_box, QPoint(0, 0)).x(),
                        item[1].mapTo(msg_box, QPoint(0, 0)).y(),
                        item[0],
                    ),
                )
            ]
        return buttons

    def _move_focus(self, step):
        msg_box = self._msg_box
        if msg_box is None:
            return False
        self._sync_buttons()
        buttons = self._navigable_buttons()
        if len(buttons) < 2:
            return False

        focus_widget = QApplication.focusWidget()
        if focus_widget in buttons:
            current_index = buttons.index(focus_widget)
        elif msg_box.defaultButton() in buttons:
            current_index = buttons.index(msg_box.defaultButton())
        else:
            current_index = 0 if step < 0 else -1

        target = buttons[(current_index + step) % len(buttons)]
        if isinstance(target, QPushButton):
            msg_box.setDefaultButton(target)
        target.setFocus(Qt.TabFocusReason)
        return True

    def _focus_default_button(self):
        msg_box = self._msg_box
        if msg_box is None:
            return
        target = self._default_button
        if not (isinstance(target, QAbstractButton) and target.isEnabled()):
            target = msg_box.defaultButton()
        if not (isinstance(target, QAbstractButton) and target.isEnabled()):
            buttons = self._navigable_buttons()
            target = buttons[0] if buttons else None
        if target is not None:
            if isinstance(target, QPushButton):
                msg_box.setDefaultButton(target)
            target.setFocus(Qt.OtherFocusReason)

    def eventFilter(self, obj, event):
        try:
            msg_box = self._msg_box
            if msg_box is None:
                return False
            event_type = event.type()

            if obj is msg_box:
                if event_type == QEvent.Show:
                    self._sync_buttons()
                    self._install_app_filter()
                    msg_box.raise_()
                    msg_box.activateWindow()
                    focus_widget = QApplication.focusWidget()
                    if not (
                        isinstance(focus_widget, QAbstractButton)
                        and msg_box.isAncestorOf(focus_widget)
                    ):
                        self._focus_default_button()
                elif event_type in (QEvent.Hide, QEvent.DeferredDelete):
                    self._remove_app_filter()
                elif event_type == QEvent.Polish:
                    self._sync_buttons()

            if event_type in (QEvent.ShortcutOverride, QEvent.KeyPress):
                if not msg_box.isVisible() or not self._is_target_in_msg_box(obj):
                    return False

                focus_widget = QApplication.focusWidget()
                if focus_widget is not None:
                    if not (focus_widget is msg_box or msg_box.isAncestorOf(focus_widget)):
                        return False
                    if isinstance(focus_widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                        return False

                mods = event.modifiers()
                if mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
                    return False

                key = event.key()
                if event_type == QEvent.ShortcutOverride:
                    if key in _NAV_KEYS or key in _ACTION_KEYS:
                        event.accept()
                        return True
                    return False

                if event_type == QEvent.KeyPress:
                    if key in (Qt.Key_Right, Qt.Key_Down) or (
                        key == Qt.Key_Tab and not (mods & Qt.ShiftModifier)
                    ):
                        self._move_focus(1)
                        event.accept()
                        return True
                    if key in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Backtab) or (
                        key == Qt.Key_Tab and (mods & Qt.ShiftModifier)
                    ):
                        self._move_focus(-1)
                        event.accept()
                        return True
        except RuntimeError:
            self._remove_app_filter()
            return False

        return False


def enable_message_box_keyboard_navigation(msg_box, default_button=None):
    """Install keyboard navigation and focus handling on a QMessageBox."""
    nav_filter = _MessageBoxKeyboardNavFilter(msg_box, default_button=default_button)
    msg_box._keyboard_nav_filter = nav_filter
    msg_box.installEventFilter(nav_filter)
    nav_filter._sync_buttons()
    if msg_box.isVisible():
        nav_filter._install_app_filter()
    return nav_filter
