"""Vizmaker-style Atmosphere Mixer dialog (Time of Day + Weather + Season)."""

from __future__ import annotations

import html
import math
import random
from typing import Dict, List, Optional, Tuple

from .dpi import dp, scale_qss
from .qt_compat import Qt, QtCore, QtGui, QtWidgets, Signal, exec_dialog


TIME_OF_DAY_OPTIONS: Tuple[str, ...] = (
    "early morning",
    "morning",
    "noon",
    "afternoon",
    "golden hour",
    "evening",
    "blue hour",
    "night",
    "no change",
)

WEATHER_OPTIONS: Tuple[str, ...] = (
    "clear sky",
    "sunny",
    "partly cloudy",
    "cloudy",
    "overcast",
    "light rain",
    "foggy",
    "misty",
    "no change",
)

SEASON_OPTIONS: Tuple[str, ...] = (
    "winter",
    "spring",
    "summer",
    "autumn",
    "no change",
)

_NO_CHANGE = "no change"
_PIXMAP_CACHE: Dict[Tuple[str, str, int, int], QtGui.QPixmap] = {}
_CACHE_HOOKED = False


def _clear_pixmap_cache() -> None:
    _PIXMAP_CACHE.clear()


def _ensure_atmo_cache_cleanup_hook() -> None:
    global _CACHE_HOOKED
    if _CACHE_HOOKED:
        return
    app = QtWidgets.QApplication.instance()
    if app is not None:
        # Use a Python function (not bound dict.clear) — PySide2 hashes slot.__self__ on connect
        app.aboutToQuit.connect(_clear_pixmap_cache)
        _CACHE_HOOKED = True


def build_atmosphere_prompt(
    time_of_day: str = _NO_CHANGE,
    weather: str = _NO_CHANGE,
    season: str = _NO_CHANGE,
) -> str:
    """Build the clean natural-language atmosphere prompt from the 3 selected slots."""
    parts: List[str] = []
    tod = (time_of_day or "").strip().lower()
    wth = (weather or "").strip().lower()
    sea = (season or "").strip().lower()
    if tod and tod != _NO_CHANGE:
        parts.append(f"Set the time of day to {tod}.")
    if wth and wth != _NO_CHANGE:
        parts.append(f"Set the weather to {wth}.")
    if sea and sea != _NO_CHANGE:
        parts.append(f"Set the season to {sea}.")
    return " ".join(parts)


def build_atmosphere_preview_html(
    time_of_day: str = _NO_CHANGE,
    weather: str = _NO_CHANGE,
    season: str = _NO_CHANGE,
) -> str:
    """Build highlighted rich-text preview HTML matching the mixer bar."""
    parts: List[str] = []
    tod = (time_of_day or "").strip().lower()
    wth = (weather or "").strip().lower()
    sea = (season or "").strip().lower()
    accent = "#38d9e8"
    if tod and tod != _NO_CHANGE:
        parts.append(
            f'Set the time of day to <span style="color:{accent};font-weight:bold;">{html.escape(tod)}</span>.'
        )
    if wth and wth != _NO_CHANGE:
        parts.append(
            f'Set the weather to <span style="color:{accent};font-weight:bold;">{html.escape(wth)}</span>.'
        )
    if sea and sea != _NO_CHANGE:
        parts.append(
            f'Set the season to <span style="color:{accent};font-weight:bold;">{html.escape(sea)}</span>.'
        )
    if not parts:
        return '<span style="color:#888888;">Select a time of day, weather, or season to build an atmosphere prompt.</span>'
    return " ".join(parts)


# ---------------------------------------------------------------------------
# High-DPI Vector Illustration Renderer for Time of Day, Weather, and Season
# ---------------------------------------------------------------------------
def _draw_horizon_arc(p: QtGui.QPainter, color_top: str, color_bot: str, y_base: float = 54.0) -> None:
    grad = QtGui.QLinearGradient(0, y_base - 12, 0, y_base + 8)
    grad.setColorAt(0.0, QtGui.QColor(color_top))
    grad.setColorAt(1.0, QtGui.QColor(color_bot))
    path = QtGui.QPainterPath()
    path.moveTo(14, y_base + 4)
    path.quadTo(48, y_base - 12, 82, y_base + 4)
    path.quadTo(48, y_base - 2, 14, y_base + 4)
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawPath(path)


def _draw_glowing_sun(
    p: QtGui.QPainter,
    cx: float,
    cy: float,
    radius: float,
    core_col: str,
    edge_col: str,
    glow_col: str,
    rays: int = 0,
) -> None:
    glow = QtGui.QRadialGradient(cx, cy, radius * 2.1)
    gc = QtGui.QColor(glow_col)
    gc.setAlpha(155)
    glow.setColorAt(0.0, gc)
    gc2 = QtGui.QColor(glow_col)
    gc2.setAlpha(0)
    glow.setColorAt(1.0, gc2)
    p.setPen(Qt.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QtCore.QPointF(cx, cy), radius * 2.1, radius * 2.1)

    if rays > 0:
        ray_pen = QtGui.QPen(QtGui.QColor(edge_col), 1.8, Qt.SolidLine, Qt.RoundCap)
        p.setPen(ray_pen)
        for i in range(rays):
            ang = (2.0 * math.pi * i) / rays
            r1 = radius + 2.5
            r2 = radius + (8.0 if i % 2 == 0 else 5.0)
            p.drawLine(
                QtCore.QPointF(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1),
                QtCore.QPointF(cx + math.cos(ang) * r2, cy + math.sin(ang) * r2),
            )

    body = QtGui.QRadialGradient(cx - radius * 0.25, cy - radius * 0.25, radius * 1.2)
    body.setColorAt(0.0, QtGui.QColor(core_col))
    body.setColorAt(1.0, QtGui.QColor(edge_col))
    p.setPen(Qt.NoPen)
    p.setBrush(body)
    p.drawEllipse(QtCore.QPointF(cx, cy), radius, radius)


def _draw_crescent_moon(p: QtGui.QPainter, cx: float, cy: float, r: float, bright: str, shadow: str) -> None:
    outer = QtGui.QPainterPath()
    outer.addEllipse(QtCore.QPointF(cx, cy), r, r)
    cut = QtGui.QPainterPath()
    cut.addEllipse(QtCore.QPointF(cx - r * 0.42, cy - r * 0.12), r * 0.88, r * 0.88)
    crescent = outer.subtracted(cut)

    grad = QtGui.QLinearGradient(cx - r, cy - r, cx + r, cy + r)
    grad.setColorAt(0.0, QtGui.QColor(bright))
    grad.setColorAt(1.0, QtGui.QColor(shadow))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawPath(crescent)


def _draw_cloud(
    p: QtGui.QPainter,
    cx: float,
    cy: float,
    scale: float,
    top_col: str,
    bot_col: str,
) -> None:
    p.save()
    p.translate(cx, cy)
    p.scale(scale, scale)
    path = QtGui.QPainterPath()
    path.setFillRule(Qt.WindingFill)
    path.addRoundedRect(QtCore.QRectF(-26, -2, 52, 16), 8, 8)
    path.addEllipse(QtCore.QPointF(-12, -5), 12, 11)
    path.addEllipse(QtCore.QPointF(3, -10), 15, 14)
    path.addEllipse(QtCore.QPointF(16, -3), 10, 9)
    grad = QtGui.QLinearGradient(0, -24, 0, 14)
    grad.setColorAt(0.0, QtGui.QColor(top_col))
    grad.setColorAt(1.0, QtGui.QColor(bot_col))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawPath(path)
    p.restore()


def _draw_tree(
    p: QtGui.QPainter,
    season: str,
) -> None:
    # Trunk & branches
    trunk_col = "#6e4e35" if season != "winter" else "#5c5652"
    p.setPen(Qt.NoPen)
    p.setBrush(QtGui.QColor(trunk_col))
    trunk = QtGui.QPainterPath()
    trunk.moveTo(44, 62)
    trunk.lineTo(46, 38)
    trunk.lineTo(50, 38)
    trunk.lineTo(52, 62)
    trunk.closeSubpath()
    p.drawPath(trunk)

    # Small ground shadow
    p.setBrush(QtGui.QColor(0, 0, 0, 75))
    p.drawEllipse(QtCore.QPointF(48, 63), 14, 3.5)

    if season == "winter":
        branch_pen = QtGui.QPen(QtGui.QColor("#787470"), 2.0, Qt.SolidLine, Qt.RoundCap)
        p.setPen(branch_pen)
        branches = (
            ((48, 42), (34, 28)),
            ((48, 40), (62, 26)),
            ((48, 38), (48, 16)),
            ((41, 35), (28, 34)),
            ((55, 33), (68, 32)),
            ((48, 28), (37, 20)),
            ((48, 26), (59, 19)),
        )
        for (x1, y1), (x2, y2) in branches:
            p.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))
        # Snow puffs on twigs
        p.setPen(Qt.NoPen)
        p.setBrush(QtGui.QColor("#e8f0f8"))
        for bx, by, br in (
            (34, 27, 4.5), (62, 25, 4.5), (48, 15, 5.0),
            (28, 33, 3.8), (68, 31, 3.8), (39, 20, 4.2),
            (58, 19, 4.2), (48, 26, 4.0), (42, 30, 3.5), (54, 29, 3.5),
        ):
            p.drawEllipse(QtCore.QPointF(bx, by), br, br * 0.72)
        return

    palettes = {
        "summer": ("#3a7a28", "#5da832", "#88cc44"),
        "spring": ("#4c8834", "#78b548", "#f3a8c8"),
        "autumn": ("#a63a16", "#d96b1e", "#f2a634"),
    }
    dark_c, mid_c, hi_c = palettes.get(season, palettes["summer"])
    clusters = (
        (36, 36, 12, dark_c),
        (60, 36, 12, dark_c),
        (48, 22, 13, mid_c),
        (38, 26, 11, mid_c),
        (58, 26, 11, mid_c),
        (48, 34, 13, mid_c),
        (44, 20, 8, hi_c),
        (54, 24, 7, hi_c),
        (39, 31, 6, hi_c),
    )
    p.setPen(Qt.NoPen)
    for cx, cy, cr, col in clusters:
        p.setBrush(QtGui.QColor(col))
        p.drawEllipse(QtCore.QPointF(cx, cy), cr, cr * 0.92)
    if season == "spring":
        p.setBrush(QtGui.QColor("#ffd2e4"))
        for px, py in ((38, 24), (49, 17), (57, 26), (44, 33), (53, 34), (34, 34)):
            p.drawEllipse(QtCore.QPointF(px, py), 2.3, 2.3)


def get_atmosphere_pixmap(category: str, value: str, width: int = 96, height: int = 72) -> QtGui.QPixmap:
    """Return a cached HiDPI QPixmap illustrating the given atmosphere option."""
    key = (category, value, width, height)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached

    dpr = 2
    pm = QtGui.QPixmap(width * dpr, height * dpr)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(float(dpr))

    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.scale(width / 96.0, height / 72.0)

    val = (value or "").strip().lower()
    if val == _NO_CHANGE:
        pen = QtGui.QPen(QtGui.QColor("#666666"), 2.0, Qt.DashLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QtCore.QPointF(48, 36), 16, 16)
        p.setPen(QtGui.QPen(QtGui.QColor("#777777"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QtCore.QPointF(38, 46), QtCore.QPointF(58, 26))
    elif category == "time_of_day":
        if val == "early morning":
            _draw_glowing_sun(p, 48, 43, 10, "#fff2d6", "#f2a679", "#f29d6b")
            _draw_horizon_arc(p, "#6e86a8", "#35455c", y_base=52)
            _draw_cloud(p, 32, 46, 0.45, "#a6b7cc", "#64768f")
            _draw_cloud(p, 66, 46, 0.42, "#a6b7cc", "#64768f")
        elif val == "morning":
            _draw_glowing_sun(p, 48, 38, 13, "#fffce0", "#f7cb5e", "#f7cb5e")
            _draw_horizon_arc(p, "#6d88a8", "#3b4f68", y_base=55)
        elif val == "noon":
            _draw_glowing_sun(p, 48, 24, 10, "#ffffff", "#ffd24d", "#ffcf40", rays=12)
            _draw_horizon_arc(p, "#537aa8", "#273f5e", y_base=57)
        elif val == "afternoon":
            _draw_glowing_sun(p, 56, 26, 11, "#fff8c2", "#f5b027", "#f5b027", rays=10)
            _draw_cloud(p, 40, 38, 0.65, "#edf2f7", "#9aaec4")
            _draw_horizon_arc(p, "#617c56", "#314231", y_base=57)
        elif val == "golden hour":
            _draw_glowing_sun(p, 48, 41, 13, "#fff0a6", "#f08a24", "#f07c18", rays=8)
            _draw_horizon_arc(p, "#8c5733", "#402617", y_base=56)
        elif val == "evening":
            _draw_glowing_sun(p, 48, 40, 12, "#ff9955", "#d94126", "#e04c24")
            _draw_horizon_arc(p, "#5e3345", "#291824", y_base=54)
            _draw_cloud(p, 36, 43, 0.48, "#cc6652", "#6e3338")
            _draw_cloud(p, 62, 45, 0.44, "#b85549", "#5c2b33")
        elif val == "blue hour":
            _draw_crescent_moon(p, 50, 29, 13, "#e6f2ff", "#7fa8d4")
            p.setBrush(QtGui.QColor("#a8d4ff"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QtCore.QPointF(34, 22), 1.5, 1.5)
            _draw_horizon_arc(p, "#3a87d4", "#152b47", y_base=55)
        elif val == "night":
            _draw_crescent_moon(p, 48, 35, 17, "#f0f5fa", "#8899ad")
            p.setBrush(QtGui.QColor("#d9e6f5"))
            p.setPen(Qt.NoPen)
            for sx, sy, sr in ((30, 22, 1.4), (66, 20, 1.2), (62, 46, 1.0), (32, 48, 1.1)):
                p.drawEllipse(QtCore.QPointF(sx, sy), sr, sr)
    elif category == "weather":
        if val == "clear sky":
            _draw_glowing_sun(p, 48, 36, 17, "#fff4c2", "#f5a224", "#f59d18", rays=0)
        elif val == "sunny":
            _draw_glowing_sun(p, 48, 36, 14, "#fffbe0", "#ff9e1b", "#ffaa1c", rays=16)
        elif val == "partly cloudy":
            _draw_glowing_sun(p, 38, 28, 12, "#fff5bd", "#f5a320", "#f5a320", rays=8)
            _draw_cloud(p, 52, 42, 0.92, "#f2f6fa", "#9fb0c4")
        elif val == "cloudy":
            _draw_cloud(p, 40, 32, 0.72, "#dce4ed", "#8d9bad")
            _draw_cloud(p, 52, 42, 0.88, "#f2f6fa", "#a3b1c2")
        elif val == "overcast":
            _draw_cloud(p, 48, 31, 0.82, "#87909c", "#4c535c")
            _draw_cloud(p, 48, 43, 0.98, "#727b87", "#3d434a")
        elif val == "light rain":
            _draw_cloud(p, 48, 29, 0.88, "#dce3eb", "#7f8d9e")
            p.setPen(Qt.NoPen)
            p.setBrush(QtGui.QColor("#66c2ff"))
            for dx, dy in ((35, 48), (44, 54), (53, 47), (61, 53), (48, 45)):
                drop = QtGui.QPainterPath()
                drop.moveTo(dx, dy - 4)
                drop.quadTo(dx + 3.2, dy + 2, dx, dy + 4)
                drop.quadTo(dx - 3.2, dy + 2, dx, dy - 4)
                p.drawPath(drop)
        elif val == "foggy":
            _draw_cloud(p, 48, 26, 0.75, "#cfd6de", "#86909c")
            pen = QtGui.QPen(QtGui.QColor("#b8c2cc"), 3.2, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            for ry, x1, x2 in ((42, 20, 74), (49, 26, 78), (56, 18, 68)):
                p.drawLine(QtCore.QPointF(x1, ry), QtCore.QPointF(x2, ry))
        elif val == "misty":
            for ry, x1, x2, alpha in (
                (24, 24, 72, 120),
                (33, 18, 78, 175),
                (42, 22, 74, 210),
                (51, 28, 70, 145),
            ):
                c = QtGui.QColor(185, 210, 232, alpha)
                p.setPen(QtGui.QPen(c, 3.6, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QtCore.QPointF(x1, ry), QtCore.QPointF(x2, ry))
    elif category == "season":
        _draw_tree(p, val)

    p.end()
    _ensure_atmo_cache_cleanup_hook()
    _PIXMAP_CACHE[key] = pm
    return pm


# ---------------------------------------------------------------------------
# Reusable Visual Card + Popup Picker
# ---------------------------------------------------------------------------
class _AtmosphereCardButton(QtWidgets.QFrame):
    """Clickable visual card showing title, illustration, and category pill."""

    clicked = Signal()

    def __init__(
        self,
        category_key: str,
        badge_text: str,
        value: str,
        *,
        compact: bool = False,
        selected: bool = False,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._category_key = category_key
        self._compact = compact
        self._selected = selected

        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("AtmoCard")
        self.setProperty("selected", selected)
        if compact:
            self.setFixedSize(dp(124), dp(122))
        else:
            self.setMinimumSize(dp(184), dp(170))
            self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4 if compact else 8)
        layout.setAlignment(Qt.AlignCenter)

        self.title_lbl = QtWidgets.QLabel(value)
        self.title_lbl.setAlignment(Qt.AlignCenter)
        self.title_lbl.setStyleSheet(
            scale_qss(
                "color: #ededed; font-weight: bold; font-size: 11px; background: transparent; border: none;"
                if compact
                else "color: #f0f0f0; font-weight: bold; font-size: 12px; background: transparent; border: none;"
            )
        )
        layout.addWidget(self.title_lbl)

        self.icon_lbl = QtWidgets.QLabel()
        self.icon_lbl.setAlignment(Qt.AlignCenter)
        self.icon_lbl.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(self.icon_lbl, 1)

        self.badge_lbl = QtWidgets.QLabel(badge_text.upper())
        self.badge_lbl.setAlignment(Qt.AlignCenter)
        self.badge_lbl.setStyleSheet(
            scale_qss(
                "QLabel { background-color: #252525; color: #b5b5b5; border-radius: 3px; "
                "padding: 2px 8px; font-size: 9px; font-weight: bold; border: none; }"
            )
        )
        badge_wrap = QtWidgets.QHBoxLayout()
        badge_wrap.addStretch(1)
        badge_wrap.addWidget(self.badge_lbl)
        badge_wrap.addStretch(1)
        layout.addLayout(badge_wrap)

        self.set_value(value)

    def set_value(self, value: str) -> None:
        self.title_lbl.setText(value)
        w, h = (dp(76), dp(56)) if self._compact else (dp(108), dp(80))
        self.icon_lbl.setPixmap(get_atmosphere_pixmap(self._category_key, value, w, h))

    def set_selected(self, selected: bool) -> None:
        sel = bool(selected)
        if self._selected == sel:
            return
        self._selected = sel
        self.setProperty("selected", self._selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class _OptionPickerPopup(QtWidgets.QFrame):
    """3-column visual icon grid popup anchored below the active Atmosphere card."""

    option_chosen = Signal(str)
    closed = Signal()

    def __init__(
        self,
        category_key: str,
        badge_text: str,
        options: Tuple[str, ...],
        current_value: str,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("AtmoPopup")
        self.setStyleSheet(
            scale_qss(
            """
            QFrame#AtmoPopup {
                background-color: #252525;
                border: 1px solid #555555;
                border-radius: 6px;
            }
            QFrame#AtmoCard {
                background-color: #363636;
                border: 1px solid #4d4d4d;
                border-radius: 6px;
            }
            QFrame#AtmoCard:hover {
                background-color: #424242;
                border: 1px solid #787878;
            }
            QFrame#AtmoCard[selected="true"] {
                background-color: #3a4450;
                border: 1px solid #2b9ce0;
            }
            """
            )
        )

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(6)

        for idx, opt in enumerate(options):
            card = _AtmosphereCardButton(
                category_key,
                badge_text,
                opt,
                compact=True,
                selected=(opt == current_value),
                parent=self,
            )
            card.clicked.connect(lambda o=opt: self._pick(o))
            grid.addWidget(card, idx // 3, idx % 3)

        outer.addLayout(grid)

    def _pick(self, value: str) -> None:
        self.option_chosen.emit(value)
        self.close()

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        super().hideEvent(event)
        self.closed.emit()


# ---------------------------------------------------------------------------
# Main Atmosphere Mixer Dialog
# ---------------------------------------------------------------------------
class AtmosphereMixerDialog(QtWidgets.QDialog):
    """Vizmaker-style 3-slot visual Atmosphere Mixer (Time of Day, Weather, Season)."""

    def __init__(
        self,
        time_of_day: str = "blue hour",
        weather: str = "overcast",
        season: str = "summer",
        *,
        append_mode: bool = False,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Portal AI — Atmosphere Mixer")
        self.setMinimumWidth(dp(640))
        self.setStyleSheet(
            scale_qss(
            """
            QDialog {
                background-color: #2c2c2c;
                color: #e6e6e6;
            }
            QFrame#AtmoCard {
                background-color: #3a3a3a;
                border: 1px solid #525252;
                border-radius: 7px;
            }
            QFrame#AtmoCard:hover {
                background-color: #444444;
                border: 1px solid #7a7a7a;
            }
            QFrame#AtmoCard[selected="true"] {
                background-color: #3e4650;
                border: 1px solid #2b9ce0;
            }
            QFrame#PreviewBox {
                background-color: #333333;
                border: 1px solid #4c4c4c;
                border-radius: 6px;
            }
            QPushButton#MixBtn {
                background-color: #404040;
                color: #e6e6e6;
                border: 1px solid #5a5a5a;
                border-radius: 4px;
                padding: 6px 18px;
                font-weight: bold;
            }
            QPushButton#MixBtn:hover {
                background-color: #4d4d4d;
            }
            QPushButton#UseBtn {
                background-color: #16b8c4;
                color: #102022;
                border: 1px solid #22d3e0;
                border-radius: 4px;
                padding: 6px 26px;
                font-weight: bold;
            }
            QPushButton#UseBtn:hover {
                background-color: #25cdd9;
            }
            QPushButton#UseBtn:disabled {
                background-color: #3c484a;
                color: #7c8c8e;
                border-color: #4c585a;
            }
            """
            )
        )

        self._time_of_day = time_of_day if time_of_day in TIME_OF_DAY_OPTIONS else "blue hour"
        self._weather = weather if weather in WEATHER_OPTIONS else "overcast"
        self._season = season if season in SEASON_OPTIONS else "summer"

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        cards_row = QtWidgets.QHBoxLayout()
        cards_row.setSpacing(12)

        self.tod_card = _AtmosphereCardButton(
            "time_of_day", "Time of Day", self._time_of_day, parent=self
        )
        self.tod_card.clicked.connect(
            lambda: self._open_picker("time_of_day", "Time of Day", TIME_OF_DAY_OPTIONS, self.tod_card)
        )
        self.weather_card = _AtmosphereCardButton(
            "weather", "Weather", self._weather, parent=self
        )
        self.weather_card.clicked.connect(
            lambda: self._open_picker("weather", "Weather", WEATHER_OPTIONS, self.weather_card)
        )
        self.season_card = _AtmosphereCardButton(
            "season", "Season", self._season, parent=self
        )
        self.season_card.clicked.connect(
            lambda: self._open_picker("season", "Season", SEASON_OPTIONS, self.season_card)
        )

        cards_row.addWidget(self.tod_card, 1)
        cards_row.addWidget(self.weather_card, 1)
        cards_row.addWidget(self.season_card, 1)
        root.addLayout(cards_row)

        preview_box = QtWidgets.QFrame()
        preview_box.setObjectName("PreviewBox")
        prev_lay = QtWidgets.QHBoxLayout(preview_box)
        prev_lay.setContentsMargins(12, 10, 12, 10)
        self.preview_lbl = QtWidgets.QLabel()
        self.preview_lbl.setWordWrap(True)
        self.preview_lbl.setTextFormat(Qt.RichText)
        self.preview_lbl.setStyleSheet(
            scale_qss("color: #e6e6e6; font-size: 12px; background: transparent; border: none;")
        )
        prev_lay.addWidget(self.preview_lbl, 1)
        root.addWidget(preview_box)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(8)
        hint_lbl = QtWidgets.QLabel("Click any card to change Time of Day, Weather, or Season.")
        hint_lbl.setStyleSheet(scale_qss("color: #9a9a9a; font-size: 11px;"))
        btn_row.addWidget(hint_lbl)
        btn_row.addStretch(1)

        self.mix_btn = QtWidgets.QPushButton("↻ Mix")
        self.mix_btn.setObjectName("MixBtn")
        self.mix_btn.setToolTip("Randomize Time of Day, Weather, and Season")
        self.mix_btn.clicked.connect(self.randomize)
        btn_row.addWidget(self.mix_btn)

        self.use_btn = QtWidgets.QPushButton("Use (Append)" if append_mode else "Use (Replace)")
        self.use_btn.setObjectName("UseBtn")
        self.use_btn.setToolTip(
            "Append this atmosphere prompt to your current prompt"
            if append_mode
            else "Replace your current prompt with this atmosphere prompt"
        )
        self.use_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.use_btn)
        root.addLayout(btn_row)

        self._refresh_preview()

    # ------------------------------------------------------------------ Public API
    @property
    def time_of_day(self) -> str:
        return self._time_of_day

    @property
    def weather(self) -> str:
        return self._weather

    @property
    def season(self) -> str:
        return self._season

    def prompt_text(self) -> str:
        return build_atmosphere_prompt(self._time_of_day, self._weather, self._season)

    def set_selection(self, time_of_day: str, weather: str, season: str) -> None:
        if time_of_day in TIME_OF_DAY_OPTIONS:
            self._time_of_day = time_of_day
            self.tod_card.set_value(time_of_day)
        if weather in WEATHER_OPTIONS:
            self._weather = weather
            self.weather_card.set_value(weather)
        if season in SEASON_OPTIONS:
            self._season = season
            self.season_card.set_value(season)
        self._refresh_preview()

    def randomize(self) -> None:
        tod_choices = [v for v in TIME_OF_DAY_OPTIONS if v != _NO_CHANGE]
        wth_choices = [v for v in WEATHER_OPTIONS if v != _NO_CHANGE]
        sea_choices = [v for v in SEASON_OPTIONS if v != _NO_CHANGE]
        self.set_selection(
            random.choice(tod_choices),
            random.choice(wth_choices),
            random.choice(sea_choices),
        )

    # ------------------------------------------------------------------ Internals
    def _open_picker(
        self,
        category_key: str,
        badge_text: str,
        options: Tuple[str, ...],
        anchor_card: _AtmosphereCardButton,
    ) -> None:
        current = {
            "time_of_day": self._time_of_day,
            "weather": self._weather,
            "season": self._season,
        }[category_key]

        for c in (self.tod_card, self.weather_card, self.season_card):
            c.set_selected(c is anchor_card)

        popup = _OptionPickerPopup(category_key, badge_text, options, current, parent=self)
        popup.setAttribute(Qt.WA_DeleteOnClose, True)
        popup.option_chosen.connect(lambda val, k=category_key: self._on_option_chosen(k, val))
        popup.closed.connect(self._clear_card_highlights)

        pos = anchor_card.mapToGlobal(QtCore.QPoint(0, anchor_card.height() + 4))
        popup.adjustSize()
        screen = QtWidgets.QApplication.screenAt(pos) or QtWidgets.QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if pos.x() + popup.width() > avail.right():
                pos.setX(max(avail.left(), avail.right() - popup.width()))
            if pos.y() + popup.height() > avail.bottom():
                pos.setY(max(avail.top(), anchor_card.mapToGlobal(QtCore.QPoint(0, 0)).y() - popup.height() - 4))
        popup.move(pos)
        popup.show()

    def _clear_card_highlights(self) -> None:
        for c in (self.tod_card, self.weather_card, self.season_card):
            c.set_selected(False)

    def _on_option_chosen(self, category_key: str, value: str) -> None:
        if category_key == "time_of_day":
            self._time_of_day = value
            self.tod_card.set_value(value)
        elif category_key == "weather":
            self._weather = value
            self.weather_card.set_value(value)
        elif category_key == "season":
            self._season = value
            self.season_card.set_value(value)
        self._clear_card_highlights()
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        self.preview_lbl.setText(
            build_atmosphere_preview_html(self._time_of_day, self._weather, self._season)
        )
        self.use_btn.setEnabled(bool(self.prompt_text()))


def open_atmosphere_mixer(
    parent: Optional[QtWidgets.QWidget] = None,
    time_of_day: str = "blue hour",
    weather: str = "overcast",
    season: str = "summer",
    *,
    append_mode: bool = False,
) -> Optional[Tuple[str, str, str, str]]:
    """Open the Atmosphere Mixer modal and return (prompt, tod, weather, season) or None."""
    dlg = AtmosphereMixerDialog(
        time_of_day=time_of_day,
        weather=weather,
        season=season,
        append_mode=append_mode,
        parent=parent,
    )
    if exec_dialog(dlg) == QtWidgets.QDialog.Accepted:
        prompt = dlg.prompt_text()
        if prompt:
            return prompt, dlg.time_of_day, dlg.weather, dlg.season
    return None
