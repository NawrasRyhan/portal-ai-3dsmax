"""DPI-aware UI scaling helpers and screen-fit window geometry for Portal AI.

PySide dialogs running inside 3ds Max do not always receive Qt's automatic
high-DPI scaling (Qt must be told before the host QApplication is created).
Portal AI's UI is authored in 96-DPI logical pixels, so when Qt scaling is
not active we scale that design by the Windows system DPI, and we always
clamp windows/restored geometry to the current screen's work area.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from typing import Optional

from .qt_compat import QtCore, QtGui, QtWidgets

_scale_cache: Optional[float] = None
_user_scale_override: str = "auto"
_PX_RE = re.compile(r"(?<![\w.-])(\d+(?:\.\d+)?)px")


def reset_scale_cache() -> None:
    """Forget the cached scale (used by tests / QA / Settings overrides)."""
    global _scale_cache
    _scale_cache = None


def set_user_scale_override(mode: str) -> None:
    """Set user-configured UI scale ('auto' or numeric string like '1.25') and clear cache."""
    global _user_scale_override
    clean = str(mode or "auto").strip().lower()
    _user_scale_override = clean or "auto"
    reset_scale_cache()


def get_user_scale_override() -> str:
    return _user_scale_override


def _process_dpi_unaware() -> bool:
    """True when Windows already bitmap-stretches this process (DPI unaware)."""
    try:
        awareness = ctypes.c_uint(0)
        # GetAwarenessFromDpiAwarenessContext(hContext) -> DPI_AWARENESS
        func = ctypes.windll.user32.GetAwarenessFromDpiAwarenessContext
        func.restype = ctypes.c_int
        func.argtypes = [ctypes.c_void_p]
        get_ctx = ctypes.windll.user32.GetThreadDpiAwarenessContext
        get_ctx.restype = ctypes.c_void_p
        ctx = get_ctx()
        if ctx:
            awareness = func(ctx)
            # DPI_AWARENESS_UNAWARE == 0; INVALID == -1
            return int(awareness) == 0
    except Exception:
        pass
    return False


def _system_dpi_scale() -> float:
    """Return the Windows system DPI scale (1.0 = 96 DPI / 100%)."""
    if not sys.platform.startswith("win"):
        return 1.0
    if _process_dpi_unaware():
        # The OS scales our bitmap automatically; manual scaling would double it.
        return 1.0
    try:
        get_dpi_for_system = ctypes.windll.user32.GetDpiForSystem
        get_dpi_for_system.restype = ctypes.c_uint
        dpi = int(get_dpi_for_system())
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hdc = user32.GetDC(0)
        if hdc:
            try:
                dpi = int(gdi32.GetDeviceCaps(hdc, 88))  # LOGPIXELSX
            finally:
                user32.ReleaseDC(0, hdc)
            if dpi > 0:
                return dpi / 96.0
    except Exception:
        pass
    return 1.0


def _active_screen(app: QtWidgets.QApplication) -> Optional[QtGui.QScreen]:
    """Return the screen hosting 3ds Max's main window (or cursor/primary fallback)."""
    try:
        from .qt_compat import get_max_main_window

        max_win = get_max_main_window()
        if max_win is not None:
            if hasattr(max_win, "screen"):
                scr = max_win.screen()
                if scr is not None:
                    return scr
            scr = app.screenAt(max_win.frameGeometry().center())
            if scr is not None:
                return scr
    except Exception:
        pass
    try:
        scr = app.screenAt(QtGui.QCursor.pos())
        if scr is not None:
            return scr
    except Exception:
        pass
    try:
        return app.primaryScreen()
    except Exception:
        return None


def _env_scale_gt_one(raw: str) -> bool:
    """True if a QT_SCALE_FACTOR / QT_SCREEN_SCALE_FACTORS string specifies a scale > 1.0."""
    text = (raw or "").strip()
    if not text:
        return False
    for part in text.split(";"):
        token = part.split("=")[-1].strip()
        try:
            if float(token) > 1.001:
                return True
        except ValueError:
            continue
    return False


def _qt_scaling_active(
    app: QtWidgets.QApplication,
    screen: Optional[QtGui.QScreen] = None,
) -> bool:
    """True when Qt itself is already scaling widget coordinates (> 1.0x)."""
    # Numeric scale env vars: 3ds Max 2026 sets QT_SCALE_FACTOR="1" (a 1.0x no-op)
    # alongside QT_ENABLE_HIGHDPI_SCALING="0", so "1" must NOT count as active scaling.
    if _env_scale_gt_one(os.environ.get("QT_SCALE_FACTOR") or ""):
        return True
    if _env_scale_gt_one(os.environ.get("QT_SCREEN_SCALE_FACTORS") or ""):
        return True
    try:
        target = screen or _active_screen(app) or app.primaryScreen()
        if target is not None and float(target.devicePixelRatio()) > 1.001:
            return True
    except Exception:
        pass
    # Only trust boolean high-DPI env flags when not explicitly disabled AND DPR wasn't forced to 1.0
    for key in ("QT_AUTO_SCREEN_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING"):
        val = (os.environ.get(key) or "").strip().lower()
        if val in ("1", "true", "yes", "on"):
            # If the host really enabled high-DPI scaling on a high-DPI monitor, DPR > 1.0 above;
            # on a 100% monitor scale is 1.0 either way.
            return True
    return False


def _screen_fit_cap(screen: Optional[QtGui.QScreen]) -> float:
    """Largest manual scale whose default 3-pane layout still fits the screen."""
    if screen is None:
        return 3.0
    try:
        avail = screen.availableGeometry()
        if avail.isValid() and avail.width() > 0 and avail.height() > 0:
            # Design needs ~1240px wide for the center toolbar to stay readable
            # and ~680px high for the toolbars plus a usable preview area.
            return max(1.0, min(avail.width() / 1240.0, avail.height() / 680.0))
    except Exception:
        pass
    return 3.0


def detected_auto_scale() -> float:
    """Compute the automatic DPI scale factor ignoring any user Settings override."""
    app = QtWidgets.QApplication.instance()
    if app is None:
        return 1.0

    scale = 1.0
    try:
        screen = _active_screen(app)
        if not _qt_scaling_active(app, screen):
            if _process_dpi_unaware():
                scale = 1.0
            elif screen is not None:
                qdpi = float(screen.logicalDotsPerInch() or 0.0)
                if qdpi > 0.0:
                    scale = qdpi / 96.0
                else:
                    scale = _system_dpi_scale()
                # DPI scaling must never outgrow the actual screen: a 125%/150%
                # display that is only 1366x768 logical pixels cannot fit the
                # 3-pane layout at full scale, so cap it to the work area.
                scale = min(scale, _screen_fit_cap(screen))
            else:
                scale = _system_dpi_scale()
    except Exception:
        scale = 1.0
    return max(1.0, min(3.0, round(scale * 100.0) / 100.0))


def ui_scale() -> float:
    """Return the active manual UI scale factor (1.0 when Qt already scales)."""
    global _scale_cache
    if _scale_cache is not None:
        return _scale_cache

    override = (os.environ.get("PORTAL_AI_UI_SCALE") or "").strip()
    if override:
        try:
            val = float(override)
            if 0.5 <= val <= 4.0:
                _scale_cache = val
                return val
        except Exception:
            pass

    if _user_scale_override and _user_scale_override != "auto":
        try:
            val = float(_user_scale_override)
            if 0.5 <= val <= 2.5:
                _scale_cache = round(val * 100.0) / 100.0
                return _scale_cache
        except Exception:
            pass

    app = QtWidgets.QApplication.instance()
    if app is None:
        # Cannot tell yet whether Qt will scale; assume Qt handles it without caching 1.0.
        return 1.0

    scale = detected_auto_scale()
    _scale_cache = scale
    return scale


def dp(value: float) -> int:
    """Scale a 96-DPI design pixel value to the current UI scale (never collapses >0 to 0)."""
    fval = float(value)
    if fval == 0.0:
        return 0
    scaled = int(round(fval * ui_scale()))
    if fval > 0.0:
        return max(1, scaled)
    return min(-1, scaled)


def dpf(value: float) -> float:
    """Float version of dp()."""
    return float(value) * ui_scale()


def _fmt_scaled(num: float) -> str:
    txt = f"{num:.2f}".rstrip("0").rstrip(".")
    return txt or "0"


def scale_qss(css: str) -> str:
    """Scale every px length in a Qt stylesheet by the current UI scale."""
    scale = ui_scale()
    if abs(scale - 1.0) < 0.001:
        return css

    def _rep(match: "re.Match[str]") -> str:
        raw = float(match.group(1))
        if raw == 0.0:
            return "0px"
        if raw <= 1.0:
            # Keep 1px hairlines/borders crisp; scale fractional values only.
            return match.group(0) if raw == 1.0 else f"{_fmt_scaled(raw * scale)}px"
        return f"{_fmt_scaled(raw * scale)}px"

    return _PX_RE.sub(_rep, css)


def _screens() -> list:
    app = QtWidgets.QApplication.instance()
    if app is None:
        return []
    try:
        return list(app.screens() or [])
    except Exception:
        return []


def _work_area_for_window(window: Optional[QtWidgets.QWidget]) -> QtCore.QRect:
    app = QtWidgets.QApplication.instance()
    fallback = QtCore.QRect(0, 0, 1920, 1080)
    if app is None:
        return fallback
    screen = None
    try:
        if window is not None:
            screen = app.screenAt(window.frameGeometry().center())
            if screen is None:
                parent = window.parentWidget()
                if parent is not None:
                    screen = app.screenAt(parent.window().frameGeometry().center())
        if screen is None:
            screen = app.screenAt(QtGui.QCursor.pos())
    except Exception:
        screen = None
    if screen is None:
        try:
            screen = app.primaryScreen()
        except Exception:
            screen = None
    if screen is None:
        return fallback
    try:
        avail = screen.availableGeometry()
        if avail.isValid() and avail.width() > 0 and avail.height() > 0:
            return QtCore.QRect(avail)
    except Exception:
        pass
    return fallback


def _available_rects() -> list:
    rects = []
    for scr in _screens():
        try:
            ag = scr.availableGeometry()
            if ag.isValid() and ag.width() > 0 and ag.height() > 0:
                rects.append(QtCore.QRect(ag))
        except Exception:
            continue
    return rects


def _safe_sizes(work: QtCore.QRect, default_w: int, default_h: int, min_w: int, min_h: int):
    max_w = max(200, work.width() - 24)
    max_h = max(150, work.height() - 56)
    want_w = dp(default_w)
    want_h = dp(default_h)
    # Never shrink width below the app's design minimum: the three panes are
    # laid out for at least dp(min_w) and squeezing further would clip toolbars.
    # Height may shrink below its minimum on short work areas (e.g. 768p at
    # 125% scaling) because the side panels scroll vertically.
    min_w_eff = dp(min_w)
    min_h_eff = min(dp(min_h), max_h)
    w = max(min_w_eff, min(want_w, max_w))
    h = max(min_h_eff, min(want_h, max_h))
    return w, h, min_w_eff, min_h_eff


def fit_window_to_screen(
    window: QtWidgets.QWidget,
    default_w: int = 1360,
    default_h: int = 860,
    min_w: int = 860,
    min_h: int = 600,
) -> None:
    """Size and center a window so it always fits the current screen work area."""
    work = _work_area_for_window(window)
    if work.width() < dp(min_w):
        # Screen is narrower than the layout's design minimum (only tiny
        # screens/headless test surfaces). Keep the default layout size rather
        # than squeezing the center toolbar and clipping its buttons.
        window.setMinimumSize(dp(min_w), dp(min_h))
        window.resize(dp(default_w), dp(default_h))
        return
    w, h, mw, mh = _safe_sizes(work, default_w, default_h, min_w, min_h)
    window.setMinimumSize(mw, mh)
    window.resize(w, h)
    x = work.x() + max(0, (work.width() - w) // 2)
    y = work.y() + max(0, (work.height() - h) // 2)
    window.move(x, y)


def restore_window_geometry_clamped(
    window: QtWidgets.QWidget,
    geometry_b64: str,
    default_w: int = 1360,
    default_h: int = 860,
    min_w: int = 860,
    min_h: int = 600,
) -> bool:
    """Restore saved geometry, then validate/clamp it against current screens.

    Returns True when saved geometry was usable; otherwise the window is fitted
    to a default centered size on the current screen.
    """
    restored = False
    if geometry_b64:
        try:
            raw = QtCore.QByteArray.fromBase64(geometry_b64.encode("ascii"))
            if not raw.isEmpty():
                restored = bool(window.restoreGeometry(raw))
        except Exception:
            restored = False

    if not restored:
        fit_window_to_screen(window, default_w, default_h, min_w, min_h)
        return False

    rects = _available_rects()
    if not rects:
        fit_window_to_screen(window, default_w, default_h, min_w, min_h)
        return True

    # Work area where the restored window is most visible.
    frame = window.frameGeometry()
    work = max(
        rects,
        key=lambda ag: (
            ag.intersected(frame).width() * ag.intersected(frame).height()
            if ag.intersected(frame).isValid()
            else 0
        ),
    )
    inter = work.intersected(frame)
    visible_w = inter.width() if inter.isValid() else 0
    visible_h = inter.height() if inter.isValid() else 0
    if visible_w < 160 or visible_h < 100:
        fit_window_to_screen(window, default_w, default_h, min_w, min_h)
        return False

    max_w = max(200, work.width() - 24)
    max_h = max(150, work.height() - 56)
    mw = dp(min_w)
    mh = min(dp(min_h), max_h)
    window.setMinimumSize(mw, mh)

    if window.isMaximized() or window.isFullScreen():
        # Qt will maximize on the current screen; just keep min size sane.
        return True

    geo = window.geometry()
    new_w = max(mw, min(geo.width(), max(max_w, mw)))
    new_h = max(mh, min(geo.height(), max_h))
    new_x = work.x() + max(0, (work.width() - new_w) // 2)
    new_y = work.y() + max(0, (work.height() - new_h) // 2)
    if new_w <= max_w and new_h <= max_h:
        new_x = min(max(geo.x(), work.x()), work.x() + work.width() - new_w)
        new_y = min(max(geo.y(), work.y()), work.y() + work.height() - new_h)
    if (new_w, new_h, new_x, new_y) != (geo.width(), geo.height(), geo.x(), geo.y()):
        window.setGeometry(new_x, new_y, new_w, new_h)
    return True


def fit_dialog_to_screen(
    dialog: QtWidgets.QWidget,
    width: int,
    height: int,
    min_w: int = 0,
    min_h: int = 0,
) -> None:
    """Resize/position a dialog within the current screen work area."""
    work = _work_area_for_window(dialog)
    max_w = max(220, work.width() - 32)
    max_h = max(160, work.height() - 64)
    w = max(min(dp(min_w), max_w) if min_w else 0, min(dp(width), max_w))
    h = max(min(dp(min_h), max_h) if min_h else 0, min(dp(height), max_h))
    if min_w:
        dialog.setMinimumWidth(min(dp(min_w), max_w))
    if min_h:
        dialog.setMinimumHeight(min(dp(min_h), max_h))
    dialog.resize(w, h)
    parent = dialog.parentWidget()
    if parent is not None and parent.isVisible():
        center = parent.window().frameGeometry().center()
        x = center.x() - w // 2
        y = center.y() - h // 2
    else:
        x = work.x() + (work.width() - w) // 2
        y = work.y() + (work.height() - h) // 2
    x = min(max(x, work.x()), work.x() + work.width() - w)
    y = min(max(y, work.y()), work.y() + work.height() - h)
    dialog.move(x, y)
