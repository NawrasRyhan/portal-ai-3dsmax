"""Portal AI for Autodesk 3ds Max."""

from __future__ import annotations

__version__ = "1.4-beta2"

_WINDOW_INSTANCE = None


def launch():
    """Launch or raise the singleton Portal AI window inside 3ds Max."""
    global _WINDOW_INSTANCE

    from .qt_compat import QtCore, get_max_main_window
    from .main_window import PortalAIWindow

    if _WINDOW_INSTANCE is not None:
        try:
            _WINDOW_INSTANCE.show()
            state = _WINDOW_INSTANCE.windowState()
            if state & QtCore.Qt.WindowMinimized:
                _WINDOW_INSTANCE.setWindowState(state & ~QtCore.Qt.WindowMinimized)
            _WINDOW_INSTANCE.raise_()
            _WINDOW_INSTANCE.activateWindow()
            return _WINDOW_INSTANCE
        except RuntimeError:
            _WINDOW_INSTANCE = None

    parent = get_max_main_window()
    _WINDOW_INSTANCE = PortalAIWindow(parent=parent)
    _WINDOW_INSTANCE.show()
    _WINDOW_INSTANCE.raise_()
    _WINDOW_INSTANCE.activateWindow()
    return _WINDOW_INSTANCE
