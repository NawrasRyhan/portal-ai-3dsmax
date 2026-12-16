"""Portal AI for Autodesk 3ds Max."""

from __future__ import annotations

__version__ = "1.5.2"

_WINDOW_INSTANCE = None


def launch():
    """Launch or raise the singleton Portal AI window inside 3ds Max."""
    global _WINDOW_INSTANCE

    from .config import PortalAIConfig
    from .dpi import set_user_scale_override, ui_scale
    from .qt_compat import QtCore, get_max_main_window
    from .main_window import PortalAIWindow

    if _WINDOW_INSTANCE is not None:
        try:
            cfg = PortalAIConfig()
            set_user_scale_override(cfg.ui_scale)
            target_scale = ui_scale()
            cur_scale = float(getattr(_WINDOW_INSTANCE, "_applied_ui_scale", target_scale))
            if abs(cur_scale - target_scale) > 0.005:
                old = _WINDOW_INSTANCE
                _WINDOW_INSTANCE = None
                try:
                    if hasattr(old, "config"):
                        old.config.ui_scale = cfg.ui_scale
                    old.close()
                    old.deleteLater()
                except RuntimeError:
                    pass
            else:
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
