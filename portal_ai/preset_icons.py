"""Crisp vector QPainter icons for ArchViz & VizMaker prompt presets."""

from __future__ import annotations

from typing import Dict, Tuple

from .dpi import ui_scale
from .presets import classify_preset
from .qt_compat import Qt, QtCore, QtGui, QtWidgets

_CATEGORY_COLORS: Dict[str, Tuple[str, str]] = {
    # (badge background tint, stroke/glyph accent)
    "Lighting & Sky": ("#3f3524", "#eab052"),
    "Weather & Seasons": ("#243844", "#63c0ed"),
    "Add & Populate": ("#243d32", "#5fd196"),
    "Materials & Cleanup": ("#402f29", "#e8926b"),
    "Render & Styles": ("#352c45", "#b394f0"),
    "Custom": ("#273647", "#74aaf0"),
}

_ICON_CACHE: Dict[Tuple[str, str], QtGui.QIcon] = {}
_CACHE_HOOKED = False


def _clear_icon_cache() -> None:
    _ICON_CACHE.clear()


def _ensure_cache_cleanup_hook() -> None:
    global _CACHE_HOOKED
    if _CACHE_HOOKED:
        return
    app = QtWidgets.QApplication.instance()
    if app is not None:
        # Use a Python function (not bound dict.clear) — PySide2 hashes slot.__self__ on connect
        app.aboutToQuit.connect(_clear_icon_cache)
        _CACHE_HOOKED = True


def _pick_glyph(name: str) -> str:
    low = (name or "").lower()
    if any(k in low for k in ("remove", "clean up", "erase")):
        return "eraser"
    if any(k in low for k in ("sunset", "dusk")):
        return "sunset"
    if any(k in low for k in ("winter", "snow", "frost")):
        return "snow"
    if any(k in low for k in ("rain", "wet")):
        return "rain"
    if any(k in low for k in ("volumetric", "sunbeam")):
        return "rays"
    if any(k in low for k in ("fog", "mist")):
        return "fog"
    if any(k in low for k in ("blue hour", "night", "evening")):
        return "moon"
    if any(k in low for k in ("animal", "pet", "dog", "cat", "bird")):
        return "paw"
    if any(k in low for k in ("overcast", "cloud", "sky")):
        return "cloud"
    if any(
        k in low
        for k in (
            "close-up",
            "close up",
            "macro",
            "bokeh",
            "drone",
            "aerial",
            "lens",
            "tilt-shift",
            "low angle",
            "frog",
        )
    ):
        return "camera"
    if any(k in low for k in ("golden", "midday", "daylight", "day", "bright")):
        return "sun"
    if any(k in low for k in ("indoor plant", "greenery")):
        return "plant"
    if any(k in low for k in ("car", "street", "vehicle")):
        return "car"
    if any(k in low for k in ("landscap", "tree", "autumn")):
        return "tree"
    if any(k in low for k in ("people", "person", "populate", "plaza", "courtyard")):
        return "people"
    if any(k in low for k in ("glass", "curtain", "drapery", "window")):
        return "window"
    if any(k in low for k in ("reference", "match", "paint", "restyle", "moodboard")):
        return "palette"
    if any(k in low for k in ("stage", "interior", "furniture", "sofa")):
        return "sofa"
    if any(k in low for k in ("floor", "oak", "travertine", "stone", "concrete", "facade", "plaster")):
        return "swatch"
    if any(k in low for k in ("lighting", "lamp", "accent")):
        return "lamp"
    if any(k in low for k in ("mockup", "axonometr", "exonometr", "model")):
        return "cube"
    if any(k in low for k in ("blueprint", "technical")):
        return "blueprint"
    if any(k in low for k in ("sketch", "draw")):
        return "pen"
    if any(k in low for k in ("realism", "view to render", "enhance", "texture")):
        return "sparkles"
    return "star"


def _draw_glyph(p: QtGui.QPainter, glyph: str, accent: QtGui.QColor) -> None:
    """Draw a clean 28x28 vector glyph centered in a 32x32 coordinate space."""
    pen = QtGui.QPen(accent, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if glyph == "sun":
        p.drawEllipse(QtCore.QPointF(16, 16), 4.5, 4.5)
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (0.7, -0.7), (-0.7, -0.7), (0.7, 0.7), (-0.7, 0.7)):
            p.drawLine(
                QtCore.QPointF(16 + dx * 7.2, 16 + dy * 7.2),
                QtCore.QPointF(16 + dx * 10.0, 16 + dy * 10.0),
            )
    elif glyph == "moon":
        path = QtGui.QPainterPath()
        path.addEllipse(QtCore.QPointF(16, 16), 7.5, 7.5)
        cut = QtGui.QPainterPath()
        cut.addEllipse(QtCore.QPointF(19.5, 13.5), 6.2, 6.2)
        crescent = path.subtracted(cut)
        p.setBrush(accent)
        p.setPen(Qt.NoPen)
        p.drawPath(crescent)
    elif glyph == "sunset":
        p.drawLine(QtCore.QPointF(6, 21), QtCore.QPointF(26, 21))
        p.drawArc(QtCore.QRectF(10, 15, 12, 12), 0, 180 * 16)
        p.drawLine(QtCore.QPointF(16, 8), QtCore.QPointF(16, 12))
        p.drawLine(QtCore.QPointF(9, 12), QtCore.QPointF(11.5, 14.5))
        p.drawLine(QtCore.QPointF(23, 12), QtCore.QPointF(20.5, 14.5))
    elif glyph == "cloud":
        p.drawRoundedRect(QtCore.QRectF(7, 15, 18, 7), 3.5, 3.5)
        p.drawArc(QtCore.QRectF(11, 10, 10, 10), 0, 180 * 16)
    elif glyph == "snow":
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (0.7, -0.7), (-0.7, -0.7), (0.7, 0.7), (-0.7, 0.7)):
            p.drawLine(QtCore.QPointF(16, 16), QtCore.QPointF(16 + dx * 8.5, 16 + dy * 8.5))
    elif glyph == "rain":
        p.drawRoundedRect(QtCore.QRectF(8, 9, 16, 7), 3.5, 3.5)
        for rx in (11, 16, 21):
            p.drawLine(QtCore.QPointF(rx, 19), QtCore.QPointF(rx - 1.5, 24))
    elif glyph == "fog":
        for ry, x1, x2 in ((11, 7, 23), (16, 9, 25), (21, 7, 21)):
            p.drawLine(QtCore.QPointF(x1, ry), QtCore.QPointF(x2, ry))
    elif glyph == "rays":
        p.drawLine(QtCore.QPointF(7, 7), QtCore.QPointF(15, 25))
        p.drawLine(QtCore.QPointF(12, 7), QtCore.QPointF(21, 25))
        p.drawLine(QtCore.QPointF(18, 7), QtCore.QPointF(25, 21))
    elif glyph == "tree":
        p.drawLine(QtCore.QPointF(16, 18), QtCore.QPointF(16, 25))
        poly = QtGui.QPolygonF([QtCore.QPointF(16, 7), QtCore.QPointF(9, 19), QtCore.QPointF(23, 19)])
        p.drawPolygon(poly)
    elif glyph == "plant":
        p.drawRect(QtCore.QRectF(11.5, 19, 9, 6))
        p.drawLine(QtCore.QPointF(16, 19), QtCore.QPointF(16, 10))
        p.drawArc(QtCore.QRectF(9, 10, 8, 7), 0, 180 * 16)
        p.drawArc(QtCore.QRectF(15, 11, 8, 7), 0, 180 * 16)
    elif glyph == "people":
        p.drawEllipse(QtCore.QPointF(12.5, 11), 2.6, 2.6)
        p.drawArc(QtCore.QRectF(8, 15, 9, 9), 0, 180 * 16)
        p.drawEllipse(QtCore.QPointF(20.5, 12), 2.2, 2.2)
        p.drawArc(QtCore.QRectF(16.5, 16, 8, 8), 0, 180 * 16)
    elif glyph == "paw":
        p.setBrush(accent)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QtCore.QPointF(16, 19), 4.5, 3.8)
        for px, py in ((10.5, 13.5), (14, 11), (18, 11), (21.5, 13.5)):
            p.drawEllipse(QtCore.QPointF(px, py), 1.7, 2.1)
    elif glyph == "car":
        p.drawRoundedRect(QtCore.QRectF(7, 15, 18, 6), 2, 2)
        p.drawLine(QtCore.QPointF(10, 15), QtCore.QPointF(12.5, 11))
        p.drawLine(QtCore.QPointF(12.5, 11), QtCore.QPointF(19.5, 11))
        p.drawLine(QtCore.QPointF(19.5, 11), QtCore.QPointF(22, 15))
        p.drawEllipse(QtCore.QPointF(11, 22), 2, 2)
        p.drawEllipse(QtCore.QPointF(21, 22), 2, 2)
    elif glyph == "eraser":
        poly = QtGui.QPolygonF([
            QtCore.QPointF(14, 9),
            QtCore.QPointF(24, 15),
            QtCore.QPointF(18, 23),
            QtCore.QPointF(8, 17),
        ])
        p.drawPolygon(poly)
        p.drawLine(QtCore.QPointF(11, 13), QtCore.QPointF(21, 19))
    elif glyph == "sofa":
        p.drawRoundedRect(QtCore.QRectF(8, 12, 16, 6), 2, 2)
        p.drawRect(QtCore.QRectF(7, 16, 18, 5))
        p.drawLine(QtCore.QPointF(9, 21), QtCore.QPointF(9, 24))
        p.drawLine(QtCore.QPointF(23, 21), QtCore.QPointF(23, 24))
    elif glyph == "swatch":
        p.drawRect(QtCore.QRectF(8, 8, 16, 16))
        p.drawLine(QtCore.QPointF(16, 8), QtCore.QPointF(16, 24))
        p.drawLine(QtCore.QPointF(8, 16), QtCore.QPointF(24, 16))
    elif glyph == "lamp":
        p.drawEllipse(QtCore.QPointF(16, 13.5), 5.2, 5.2)
        p.drawLine(QtCore.QPointF(13.5, 20.5), QtCore.QPointF(18.5, 20.5))
        p.drawLine(QtCore.QPointF(14.5, 23.5), QtCore.QPointF(17.5, 23.5))
    elif glyph == "window":
        p.drawRect(QtCore.QRectF(8, 8, 16, 16))
        p.drawLine(QtCore.QPointF(16, 8), QtCore.QPointF(16, 24))
        p.drawLine(QtCore.QPointF(11, 13), QtCore.QPointF(14, 10))
    elif glyph == "palette":
        p.drawEllipse(QtCore.QPointF(16, 16), 8.2, 7.2)
        p.setBrush(accent)
        p.setPen(Qt.NoPen)
        for px, py in ((12, 14), (15.5, 11.5), (19.5, 13.5), (19, 18)):
            p.drawEllipse(QtCore.QPointF(px, py), 1.4, 1.4)
    elif glyph == "camera":
        p.drawRoundedRect(QtCore.QRectF(7, 11, 18, 13), 2, 2)
        p.drawEllipse(QtCore.QPointF(16, 17.5), 3.6, 3.6)
        p.drawLine(QtCore.QPointF(12, 11), QtCore.QPointF(14, 8.5))
        p.drawLine(QtCore.QPointF(14, 8.5), QtCore.QPointF(18, 8.5))
        p.drawLine(QtCore.QPointF(18, 8.5), QtCore.QPointF(20, 11))
    elif glyph == "cube":
        p.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(16, 7), QtCore.QPointF(24, 11.5),
            QtCore.QPointF(24, 20.5), QtCore.QPointF(16, 25),
            QtCore.QPointF(8, 20.5), QtCore.QPointF(8, 11.5),
        ]))
        p.drawLine(QtCore.QPointF(8, 11.5), QtCore.QPointF(16, 16))
        p.drawLine(QtCore.QPointF(24, 11.5), QtCore.QPointF(16, 16))
        p.drawLine(QtCore.QPointF(16, 16), QtCore.QPointF(16, 25))
    elif glyph == "blueprint":
        p.drawRect(QtCore.QRectF(8, 8, 16, 16))
        p.drawLine(QtCore.QPointF(8, 14), QtCore.QPointF(18, 14))
        p.drawLine(QtCore.QPointF(18, 8), QtCore.QPointF(18, 24))
        p.drawLine(QtCore.QPointF(13, 14), QtCore.QPointF(13, 24))
    elif glyph == "pen":
        p.drawLine(QtCore.QPointF(9, 23), QtCore.QPointF(22, 10))
        p.drawLine(QtCore.QPointF(19, 8), QtCore.QPointF(24, 13))
        p.drawLine(QtCore.QPointF(8, 24), QtCore.QPointF(12, 23))
    elif glyph == "sparkles":
        p.drawLine(QtCore.QPointF(14, 8), QtCore.QPointF(14, 22))
        p.drawLine(QtCore.QPointF(7, 15), QtCore.QPointF(21, 15))
        p.drawLine(QtCore.QPointF(22, 10), QtCore.QPointF(22, 16))
        p.drawLine(QtCore.QPointF(19, 13), QtCore.QPointF(25, 13))
        p.drawLine(QtCore.QPointF(21, 20), QtCore.QPointF(21, 24))
        p.drawLine(QtCore.QPointF(19, 22), QtCore.QPointF(23, 22))
    else:  # star
        pts = [
            QtCore.QPointF(16, 8), QtCore.QPointF(18.4, 13.2),
            QtCore.QPointF(24, 13.8), QtCore.QPointF(19.8, 17.6),
            QtCore.QPointF(21, 23.2), QtCore.QPointF(16, 20.3),
            QtCore.QPointF(11, 23.2), QtCore.QPointF(12.2, 17.6),
            QtCore.QPointF(8, 13.8), QtCore.QPointF(13.6, 13.2),
        ]
        p.drawPolygon(QtGui.QPolygonF(pts))


def get_preset_icon(name: str, category: str | None = None) -> QtGui.QIcon:
    """Return a cached crisp vector badge QIcon for the given preset name."""
    _ensure_cache_cleanup_hook()
    cat = category or classify_preset(name)
    glyph = _pick_glyph(name)
    key = (cat, glyph)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    bg_hex, fg_hex = _CATEGORY_COLORS.get(cat, _CATEGORY_COLORS["Custom"])
    # Render at 2x density for razor-sharp 32x32 logical badge icons, scaled
    # to the current manual UI scale so icons stay crisp on HiDPI displays.
    s = max(1.0, ui_scale())
    side = max(1, int(round(64 * s)))
    pix = QtGui.QPixmap(side, side)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.transparent)

    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.scale(s, s)
    p.setBrush(QtGui.QColor(bg_hex))
    border = QtGui.QColor(fg_hex)
    border.setAlpha(110)
    p.setPen(QtGui.QPen(border, 1.2))
    p.drawRoundedRect(QtCore.QRectF(1.5, 1.5, 29.0, 29.0), 6.5, 6.5)

    _draw_glyph(p, glyph, QtGui.QColor(fg_hex))
    p.end()

    icon = QtGui.QIcon(pix)
    _ICON_CACHE[key] = icon
    return icon
