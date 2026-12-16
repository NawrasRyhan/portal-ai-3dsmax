"""Portal AI v1.30 — Concept B: Canvas-First Floating HUD (UI Prototype).

Standalone, self-contained PySide6 / PySide2 prototype inspired by Google Flow
and DaVinci Resolve: cinema-obsidian viewport, warm tungsten-amber primary CTA,
floating top pill bar, contextual Edit Studio / Mask ribbon, bottom-center
composer dock, and collapsible 3ds Max Link & Gallery drawers.
"""

from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Qt Compatibility Layer (PySide6 primary, PySide2 fallback)
# ---------------------------------------------------------------------------
try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtGui import QAction

    QT_LIB = "PySide6"
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore
    from PySide2.QtWidgets import QAction  # type: ignore

    QT_LIB = "PySide2"

Qt = QtCore.Qt


def _exec_dialog(dlg: QtWidgets.QDialog) -> int:
    if hasattr(dlg, "exec"):
        return dlg.exec()
    return dlg.exec_()


def _event_pos(event: QtGui.QMouseEvent) -> QtCore.QPointF:
    if hasattr(event, "position"):
        return event.position()
    return QtCore.QPointF(event.pos())


# ---------------------------------------------------------------------------
# Constants & Theme Tokens (Concept B: Cinema Obsidian + Tungsten Amber)
# ---------------------------------------------------------------------------
WINDOW_TITLE = "Concept B — Canvas-First Floating HUD (Portal AI UI Prototype)"
DEFAULT_IMAGE_PATH = (
    r"C:\Users\PC\.gemini\antigravity\brain\fd9c005e-e042-4a31-b6cc-9ab7e025d7e2"
    r"\.user_uploaded\media_1796808139627_75b1b763.jpg"
)

THEME = {
    "obsidian": "#0E0F12",
    "card": "#181A1F",
    "card_alt": "#14161B",
    "elevated": "#21242C",
    "elevated_hover": "#2A2E38",
    "border": "#262932",
    "border_strong": "#363B48",
    "amber": "#E2A44F",
    "amber_hover": "#ECB567",
    "amber_pressed": "#C88C39",
    "amber_dark_text": "#141210",
    "cyan": "#5BA4CF",
    "emerald": "#52C48A",
    "coral": "#E06C75",
    "text": "#ECEEF2",
    "text_dim": "#9EA5B3",
    "text_muted": "#676E7D",
}

_WINDOW: Optional[QtWidgets.QMainWindow] = None


# ---------------------------------------------------------------------------
# Stylesheet Builder
# ---------------------------------------------------------------------------
def build_stylesheet() -> str:
    t = THEME
    return f"""
    QMainWindow, QDialog {{
        background-color: {t["obsidian"]};
        color: {t["text"]};
        font-family: "Segoe UI", "Inter", sans-serif;
        font-size: 12px;
    }}
    QWidget {{
        color: {t["text"]};
        font-family: "Segoe UI", "Inter", sans-serif;
        font-size: 12px;
    }}
    QFrame#FloatingCard {{
        background-color: {t["card"]};
        border: 1px solid {t["border"]};
        border-radius: 12px;
    }}
    QFrame#TopPillBar {{
        background-color: {t["card"]};
        border: 1px solid {t["border_strong"]};
        border-radius: 19px;
    }}
    QFrame#ContextualRibbon {{
        background-color: {t["card_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 12px;
    }}
    QFrame#ComposerDock {{
        background-color: {t["card"]};
        border: 1px solid {t["border_strong"]};
        border-radius: 16px;
    }}
    QFrame#ResultStrip {{
        background-color: {t["card_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
    }}
    QFrame#SectionBox {{
        background-color: {t["card_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
    }}
    QFrame#VDivider {{
        background-color: {t["border"]};
        min-width: 1px;
        max-width: 1px;
    }}
    QFrame#HDivider {{
        background-color: {t["border"]};
        min-height: 1px;
        max-height: 1px;
    }}
    QLabel#SectionTitle {{
        color: {t["text_dim"]};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.7px;
    }}
    QLabel#MutedLabel {{
        color: {t["text_muted"]};
        font-size: 11px;
    }}
    QLabel#CostBadge {{
        color: {t["text_dim"]};
        background-color: {t["card_alt"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        padding: 3px 8px;
        font-family: "Consolas", "Cascadia Mono", monospace;
        font-size: 11px;
    }}
    QPushButton {{
        background-color: {t["elevated"]};
        color: {t["text"]};
        border: 1px solid {t["border"]};
        border-radius: 7px;
        padding: 5px 9px;
        font-weight: 500;
    }}
    QPushButton:hover {{
        background-color: {t["elevated_hover"]};
        border-color: {t["border_strong"]};
    }}
    QPushButton:pressed {{
        background-color: {t["card_alt"]};
    }}
    QPushButton:disabled {{
        color: {t["text_muted"]};
        background-color: {t["card_alt"]};
        border-color: {t["border"]};
    }}
    QPushButton:checked {{
        background-color: {t["amber"]};
        color: {t["amber_dark_text"]};
        border-color: {t["amber"]};
        font-weight: 700;
    }}
    QPushButton#PillBtn {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 13px;
        padding: 4px 10px;
        color: {t["text_dim"]};
        font-weight: 600;
    }}
    QPushButton#PillBtn:hover {{
        background-color: {t["elevated"]};
        color: {t["text"]};
    }}
    QPushButton#PillBtn:checked {{
        background-color: {t["amber"]};
        color: {t["amber_dark_text"]};
        border-color: {t["amber"]};
        font-weight: 700;
    }}
    QPushButton#StudioToggleBtn {{
        background-color: {t["elevated"]};
        border: 1px solid {t["border"]};
        border-radius: 13px;
        padding: 4px 11px;
        color: {t["text"]};
        font-weight: 600;
    }}
    QPushButton#StudioToggleBtn:hover {{
        border-color: {t["cyan"]};
    }}
    QPushButton#StudioToggleBtn:checked {{
        background-color: rgba(91, 164, 207, 45);
        color: #9AD3F5;
        border: 1px solid {t["cyan"]};
    }}
    QPushButton#PrimaryCTA {{
        background-color: {t["amber"]};
        color: {t["amber_dark_text"]};
        border: 1px solid {t["amber_hover"]};
        border-radius: 10px;
        padding: 8px 16px;
        font-size: 13px;
        font-weight: 700;
    }}
    QPushButton#PrimaryCTA:hover {{
        background-color: {t["amber_hover"]};
    }}
    QPushButton#PrimaryCTA:pressed {{
        background-color: {t["amber_pressed"]};
    }}
    QPushButton#EnhanceBtn {{
        background-color: rgba(226, 164, 79, 28);
        color: {t["amber_hover"]};
        border: 1px solid rgba(226, 164, 79, 110);
        border-radius: 8px;
        padding: 5px 10px;
        font-weight: 600;
    }}
    QPushButton#EnhanceBtn:hover {{
        background-color: rgba(226, 164, 79, 50);
    }}
    QPushButton#DangerBtn {{
        background-color: rgba(224, 108, 117, 28);
        color: #F29AA1;
        border: 1px solid rgba(224, 108, 117, 90);
        border-radius: 7px;
        padding: 4px 10px;
        font-weight: 600;
    }}
    QPushButton#DangerBtn:hover {{
        background-color: rgba(224, 108, 117, 55);
    }}
    QPushButton#CompactBtn {{
        padding: 4px 8px;
        font-size: 11.5px;
        border-radius: 6px;
    }}
    QPushButton#CompactBtn:checked {{
        background-color: {t["amber"]};
        color: {t["amber_dark_text"]};
        border-color: {t["amber"]};
    }}
    QPushButton#TabPill {{
        background-color: transparent;
        border: none;
        border-radius: 7px;
        padding: 6px 8px;
        color: {t["text_dim"]};
        font-weight: 600;
    }}
    QPushButton#TabPill:hover {{
        background-color: {t["elevated"]};
        color: {t["text"]};
    }}
    QPushButton#TabPill:checked {{
        background-color: {t["elevated_hover"]};
        color: {t["amber"]};
        border-bottom: 2px solid {t["amber"]};
    }}
    QLineEdit, QComboBox, QTextEdit, QPlainTextEdit {{
        background-color: {t["card_alt"]};
        color: {t["text"]};
        border: 1px solid {t["border"]};
        border-radius: 8px;
        padding: 4px 8px;
        selection-background-color: {t["amber"]};
        selection-color: {t["amber_dark_text"]};
    }}
    QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{
        border-color: {t["amber"]};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 18px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t["card"]};
        color: {t["text"]};
        border: 1px solid {t["border_strong"]};
        selection-background-color: {t["amber"]};
        selection-color: {t["amber_dark_text"]};
    }}
    QSlider::groove:horizontal {{
        background: {t["elevated"]};
        height: 4px;
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: {t["amber"]};
        height: 4px;
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: {t["text"]};
        border: 2px solid {t["amber"]};
        width: 12px;
        height: 12px;
        margin: -5px 0;
        border-radius: 7px;
    }}
    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    QScrollArea > QWidget > QWidget {{
        background-color: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {t["border_strong"]};
        border-radius: 3px;
        min-height: 24px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {t["text_muted"]};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 6px;
    }}
    QScrollBar::handle:horizontal {{
        background: {t["border_strong"]};
        border-radius: 3px;
    }}
    QProgressBar {{
        background-color: {t["card_alt"]};
        border: none;
        border-radius: 2px;
        height: 4px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background-color: {t["amber"]};
        border-radius: 2px;
    }}
    QSplitter::handle {{
        background-color: {t["obsidian"]};
        width: 6px;
    }}
    QSplitter::handle:hover {{
        background-color: {t["border_strong"]};
    }}
    QCheckBox {{
        spacing: 6px;
        color: {t["text_dim"]};
    }}
    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border-radius: 4px;
        border: 1px solid {t["border_strong"]};
        background: {t["card_alt"]};
    }}
    QCheckBox::indicator:checked {{
        background: {t["amber"]};
        border-color: {t["amber"]};
    }}
    QToolTip {{
        background-color: {t["card"]};
        color: {t["text"]};
        border: 1px solid {t["border_strong"]};
        padding: 4px 8px;
        border-radius: 6px;
    }}
    """


# ---------------------------------------------------------------------------
# Responsive FlowLayout (prevents horizontal clipping on narrow widths)
# ---------------------------------------------------------------------------
class FlowLayout(QtWidgets.QLayout):
    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 5, v_spacing: int = 5):
        super().__init__(parent)
        self._items: List[QtWidgets.QLayoutItem] = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item: QtWidgets.QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QtWidgets.QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Optional[QtWidgets.QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QtCore.QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QtCore.QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QtCore.QSize:
        l, t, r, b = self.getContentsMargins()
        total_w = (
            sum(item.sizeHint().width() for item in self._items)
            + max(0, len(self._items) - 1) * self._h_space
            + l
            + r
        )
        max_h = max((item.sizeHint().height() for item in self._items), default=24) + t + b
        return QtCore.QSize(total_w, max_h)

    def minimumSize(self) -> QtCore.QSize:
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        l, t, r, b = self.getContentsMargins()
        size += QtCore.QSize(l + r, t + b)
        return size

    def _do_layout(self, rect: QtCore.QRect, test_only: bool) -> int:
        l, t, r, b = self.getContentsMargins()
        eff = rect.adjusted(l, t, -r, -b)
        x = eff.x()
        y = eff.y()
        line_h = 0

        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() and line_h > 0:
                x = eff.x()
                y += line_h + self._v_space
                next_x = x + hint.width() + self._h_space
                line_h = 0
            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x = next_x
            line_h = max(line_h, hint.height())

        return y + line_h - rect.y() + b


def _configure_scroll(scroll: QtWidgets.QScrollArea, body: QtWidgets.QWidget) -> None:
    """Keep scroll area viewports dark-transparent without white Qt defaults."""
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
    scroll.viewport().setAutoFillBackground(False)
    scroll.viewport().setStyleSheet("background: transparent;")
    body.setAutoFillBackground(False)
    body.setStyleSheet("background: transparent;")
    scroll.setWidget(body)


# ---------------------------------------------------------------------------
# Image Loading, Fallback Painting & Simulated Clay+Contours Input Pass
# ---------------------------------------------------------------------------
def _paint_fallback_interior(width: int = 760, height: int = 960) -> QtGui.QImage:
    """Paint a rich warm Mediterranean interior if the demo image is missing."""
    img = QtGui.QImage(width, height, QtGui.QImage.Format_ARGB32)
    img.fill(QtGui.QColor("#2B231B"))
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)

    wall_grad = QtGui.QLinearGradient(0, 0, width, height * 0.7)
    wall_grad.setColorAt(0.0, QtGui.QColor("#785E45"))
    wall_grad.setColorAt(0.55, QtGui.QColor("#B69877"))
    wall_grad.setColorAt(1.0, QtGui.QColor("#8C6F52"))
    p.fillRect(0, 0, width, int(height * 0.7), wall_grad)

    floor_grad = QtGui.QLinearGradient(0, height * 0.65, width, height)
    floor_grad.setColorAt(0.0, QtGui.QColor("#9E876E"))
    floor_grad.setColorAt(0.5, QtGui.QColor("#C8B39A"))
    floor_grad.setColorAt(1.0, QtGui.QColor("#A38C73"))
    p.fillRect(0, int(height * 0.65), width, int(height * 0.35), floor_grad)

    for idx in range(6):
        x0 = 40 + idx * 125
        poly = QtGui.QPolygonF(
            [
                QtCore.QPointF(x0, 0),
                QtCore.QPointF(x0 + 48, 0),
                QtCore.QPointF(width * 0.5 + (idx - 2.5) * 70 + 22, height * 0.24),
                QtCore.QPointF(width * 0.5 + (idx - 2.5) * 70 - 12, height * 0.24),
            ]
        )
        p.setBrush(QtGui.QColor("#4B311E"))
        p.setPen(QtCore.Qt.NoPen)
        p.drawPolygon(poly)

    p.setBrush(QtGui.QColor("#D9E4EC"))
    p.drawRoundedRect(int(width * 0.56), int(height * 0.43), 90, 145, 45, 45)

    sun_poly = QtGui.QPolygonF(
        [
            QtCore.QPointF(width * 0.14, height * 0.68),
            QtCore.QPointF(width * 0.48, height * 0.68),
            QtCore.QPointF(width * 0.65, height * 0.96),
            QtCore.QPointF(width * 0.08, height * 0.96),
        ]
    )
    p.setBrush(QtGui.QColor(255, 236, 200, 75))
    p.drawPolygon(sun_poly)

    p.setBrush(QtGui.QColor("#9B5324"))
    p.drawRoundedRect(int(width * 0.36), int(height * 0.58), 250, 78, 18, 18)
    p.setBrush(QtGui.QColor("#AD5E2A"))
    p.drawRoundedRect(int(width * 0.62), int(height * 0.64), 195, 115, 22, 22)

    p.setBrush(QtGui.QColor("#DFD7CB"))
    p.drawRoundedRect(int(width * 0.14), int(height * 0.72), 130, 115, 26, 26)
    p.end()
    return img


def load_render_pair() -> Tuple[QtGui.QImage, QtGui.QImage]:
    """Load the demo render (cropping old v1.10 UI chrome if present) + clay Input pass."""
    raw = QtGui.QImage(DEFAULT_IMAGE_PATH)
    if raw.isNull():
        result_img = _paint_fallback_interior()
    else:
        if raw.width() == 1024 and raw.height() == 881:
            result_img = raw.copy(270, 96, 556, 725).convertToFormat(QtGui.QImage.Format_ARGB32)
        else:
            result_img = raw.convertToFormat(QtGui.QImage.Format_ARGB32)

    if result_img.width() < 700:
        result_img = result_img.scaledToWidth(760, Qt.SmoothTransformation)

    clay_img = build_clay_input_image(result_img)
    return clay_img, result_img


def build_clay_input_image(src: QtGui.QImage) -> QtGui.QImage:
    """Create a 3ds Max 'Clean Flat + Contours' clay preview from the color render."""
    w, h = src.width(), src.height()
    small = src.scaled(max(160, w // 2), max(160, h // 2), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    sw, sh = small.width(), small.height()
    out = QtGui.QImage(sw, sh, QtGui.QImage.Format_ARGB32)

    lum = [[0] * sw for _ in range(sh)]
    for y in range(sh):
        for x in range(sw):
            c = small.pixelColor(x, y)
            lum[y][x] = (77 * c.red() + 150 * c.green() + 29 * c.blue()) >> 8

    for y in range(sh):
        y_prev = y - 1 if y > 0 else 0
        for x in range(sw):
            x_prev = x - 1 if x > 0 else 0
            g = lum[y][x]
            edge = abs(g - lum[y][x_prev]) + abs(g - lum[y_prev][x])
            clay = max(35, min(230, int(130 + (g - 128) * 0.52)))
            if edge > 24:
                darken = min(85, int((edge - 24) * 1.4))
                r = max(24, clay - darken)
                gg = max(26, clay - darken)
                b = max(30, clay - darken + 4)
            else:
                r = min(235, clay + 3)
                gg = clay
                b = max(20, clay - 4)
            out.setPixelColor(x, y, QtGui.QColor(r, gg, b))

    return out.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def make_variant_thumbnail(base: QtGui.QImage, tint: QtGui.QColor, badge: str = "") -> QtGui.QPixmap:
    """Generate a compact square thumbnail pixmap for History cards."""
    thumb = base.scaled(96, 72, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    cx = max(0, (thumb.width() - 96) // 2)
    cy = max(0, (thumb.height() - 72) // 2)
    crop = thumb.copy(cx, cy, 96, 72)
    p = QtGui.QPainter(crop)
    p.fillRect(crop.rect(), QtGui.QColor(tint.red(), tint.green(), tint.blue(), 42))
    if badge:
        p.setBrush(QtGui.QColor(14, 15, 18, 200))
        p.setPen(QtCore.Qt.NoPen)
        p.drawRoundedRect(5, 5, 38, 16, 4, 4)
        p.setPen(QtGui.QColor("#ECEEF2"))
        f = p.font()
        f.setPointSize(7)
        f.setBold(True)
        p.setFont(f)
        p.drawText(5, 5, 38, 16, Qt.AlignCenter, badge)
    p.end()
    return QtGui.QPixmap.fromImage(crop)


# ---------------------------------------------------------------------------
# Interactive Hero Preview Canvas
# ---------------------------------------------------------------------------
class PreviewCanvas(QtWidgets.QWidget):
    """Gallery-grade interactive viewport supporting Input/Result/A|B/Ghost,
    Edit bounding boxes, box drawing, box moving, and Mask painting."""

    boxSelected = QtCore.Signal(int)
    boxesChanged = QtCore.Signal()
    statusMessage = QtCore.Signal(str)
    zoomChanged = QtCore.Signal(float)

    def __init__(self, input_img: QtGui.QImage, result_img: QtGui.QImage, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 220)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        self.input_img = input_img
        self.result_img = result_img
        self.input_pix = QtGui.QPixmap.fromImage(input_img)
        self.result_pix = QtGui.QPixmap.fromImage(result_img)

        self.view_mode = "A|B"
        self.split_ratio = 0.46
        self.ghost_alpha = 0.50
        self.fit_mode = True
        self.zoom_factor = 1.0
        self.pan_offset = QtCore.QPointF(0.0, 0.0)

        self.edit_studio_active = True
        self.mask_studio_active = False
        self.show_boxes = True
        self.active_edit_tool = "Click"
        self.active_mask_tool = "Brush"
        self.mask_brush_size = 28
        self.mask_opacity = 0.55
        self.mask_target = "Result"

        self.layer_sunbeam_alpha = 1.0

        self.edit_boxes: List[Dict] = [
            {
                "id": 1,
                "label": "Boucle Chair",
                "rect": QtCore.QRectF(0.11, 0.67, 0.25, 0.24),
                "op": "Recolor",
                "color": "#C86D44",
                "prompt": "Warm terracotta boucle fabric, soft natural weave",
                "offset": QtCore.QPointF(0.0, 0.0),
                "flip_h": False,
                "angle": 0,
            },
            {
                "id": 2,
                "label": "Leather Sofa",
                "rect": QtCore.QRectF(0.35, 0.55, 0.54, 0.28),
                "op": "Prompt",
                "color": "#5BA4CF",
                "prompt": "Deep aged cognac saddle leather with tailored tufting",
                "offset": QtCore.QPointF(0.0, 0.0),
                "flip_h": False,
                "angle": 0,
            },
            {
                "id": 3,
                "label": "Timber Beams",
                "rect": QtCore.QRectF(0.08, 0.08, 0.85, 0.16),
                "op": "Move",
                "color": "#E2A44F",
                "prompt": "Reclaimed European oak ceiling beams, subtle grain",
                "offset": QtCore.QPointF(0.02, 0.0),
                "flip_h": False,
                "angle": 0,
            },
        ]
        self.selected_box_id: Optional[int] = 1
        self._next_box_id = 4

        self.mask_img = QtGui.QImage(self.result_img.size(), QtGui.QImage.Format_ARGB32)
        self.mask_img.fill(QtGui.QColor(0, 0, 0, 0))
        self._seed_demo_mask()

        self._dragging_split = False
        self._panning = False
        self._drawing_box = False
        self._moving_box = False
        self._painting_mask = False
        self._drag_start = QtCore.QPointF()
        self._pan_start = QtCore.QPointF()
        self._temp_box_rect: Optional[QtCore.QRectF] = None
        self._move_start_offset = QtCore.QPointF()
        self._click_marker: Optional[QtCore.QPointF] = None
        self._last_mask_pt: Optional[QtCore.QPointF] = None
        self._hover_pos: Optional[QtCore.QPointF] = None

    def _seed_demo_mask(self) -> None:
        p = QtGui.QPainter(self.mask_img)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(224, 108, 117, 160))
        cx = int(self.mask_img.width() * 0.23)
        cy = int(self.mask_img.height() * 0.78)
        p.drawEllipse(QtCore.QPoint(cx, cy), 44, 34)
        p.end()

    def _image_rect(self) -> QtCore.QRectF:
        cw, ch = float(self.width()), float(self.height())
        iw, ih = float(self.result_pix.width()), float(self.result_pix.height())
        if iw <= 0 or ih <= 0:
            return QtCore.QRectF(0, 0, cw, ch)

        pad = 22.0
        avail_w = max(40.0, cw - pad * 2)
        avail_h = max(40.0, ch - pad * 2)

        if self.fit_mode:
            scale = min(avail_w / iw, avail_h / ih)
            self.zoom_factor = scale
        else:
            scale = self.zoom_factor

        dw, dh = iw * scale, ih * scale
        cx = cw * 0.5 + (0.0 if self.fit_mode else self.pan_offset.x())
        cy = ch * 0.5 + (0.0 if self.fit_mode else self.pan_offset.y())
        return QtCore.QRectF(cx - dw * 0.5, cy - dh * 0.5, dw, dh)

    def _norm_to_widget(self, rect_norm: QtCore.QRectF, img_rect: QtCore.QRectF) -> QtCore.QRectF:
        return QtCore.QRectF(
            img_rect.left() + rect_norm.left() * img_rect.width(),
            img_rect.top() + rect_norm.top() * img_rect.height(),
            rect_norm.width() * img_rect.width(),
            rect_norm.height() * img_rect.height(),
        )

    def _widget_to_norm(self, pt: QtCore.QPointF, img_rect: QtCore.QRectF) -> QtCore.QPointF:
        if img_rect.width() <= 0 or img_rect.height() <= 0:
            return QtCore.QPointF(0.5, 0.5)
        nx = max(0.0, min(1.0, (pt.x() - img_rect.left()) / img_rect.width()))
        ny = max(0.0, min(1.0, (pt.y() - img_rect.top()) / img_rect.height()))
        return QtCore.QPointF(nx, ny)

    def set_view_mode(self, mode: str) -> None:
        self.view_mode = mode
        self.update()

    def set_fit_mode(self, fit: bool) -> None:
        self.fit_mode = fit
        if fit:
            self.pan_offset = QtCore.QPointF(0.0, 0.0)
        else:
            self.zoom_factor = 1.0
        self.update()
        self.zoomChanged.emit(self.zoom_factor)

    def set_images(self, input_img: QtGui.QImage, result_img: QtGui.QImage) -> None:
        self.input_img = input_img
        self.result_img = result_img
        self.input_pix = QtGui.QPixmap.fromImage(input_img)
        self.result_pix = QtGui.QPixmap.fromImage(result_img)
        self.update()

    def clear_mask(self) -> None:
        self.mask_img.fill(QtGui.QColor(0, 0, 0, 0))
        self.update()
        self.statusMessage.emit("Mask cleared")

    def invert_mask(self) -> None:
        w, h = self.mask_img.width(), self.mask_img.height()
        for y in range(h):
            for x in range(w):
                a = self.mask_img.pixelColor(x, y).alpha()
                new_a = 170 if a < 40 else 0
                self.mask_img.setPixelColor(x, y, QtGui.QColor(224, 108, 117, new_a))
        self.update()
        self.statusMessage.emit("Mask inverted")

    def add_edit_box(
        self,
        label: str,
        rect_norm: QtCore.QRectF,
        op: str = "Prompt",
        color: str = "#5BA4CF",
        prompt: str = "",
    ) -> int:
        bid = self._next_box_id
        self._next_box_id += 1
        self.edit_boxes.append(
            {
                "id": bid,
                "label": label,
                "rect": rect_norm,
                "op": op,
                "color": color,
                "prompt": prompt or f"Refine {label.lower()} material & lighting",
                "offset": QtCore.QPointF(0.0, 0.0),
                "flip_h": False,
                "angle": 0,
            }
        )
        self.selected_box_id = bid
        self.boxesChanged.emit()
        self.boxSelected.emit(bid)
        self.update()
        return bid

    def get_selected_box(self) -> Optional[Dict]:
        for b in self.edit_boxes:
            if b["id"] == self.selected_box_id:
                return b
        return None

    def remove_box(self, bid: int) -> None:
        self.edit_boxes = [b for b in self.edit_boxes if b["id"] != bid]
        if self.selected_box_id == bid:
            self.selected_box_id = self.edit_boxes[0]["id"] if self.edit_boxes else None
        self.boxesChanged.emit()
        if self.selected_box_id is not None:
            self.boxSelected.emit(self.selected_box_id)
        self.update()

    def clear_boxes(self) -> None:
        self.edit_boxes.clear()
        self.selected_box_id = None
        self.boxesChanged.emit()
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        p.fillRect(self.rect(), QtGui.QColor(THEME["obsidian"]))
        radial = QtGui.QRadialGradient(
            self.width() * 0.5, self.height() * 0.45, max(self.width(), self.height()) * 0.65
        )
        radial.setColorAt(0.0, QtGui.QColor(28, 30, 38, 120))
        radial.setColorAt(1.0, QtGui.QColor(14, 15, 18, 0))
        p.fillRect(self.rect(), radial)

        img_rect = self._image_rect()

        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 125))
        p.drawRoundedRect(img_rect.adjusted(-2, 4, 2, 8), 6, 6)

        if self.view_mode == "Input":
            p.drawPixmap(img_rect.toRect(), self.input_pix)
        elif self.view_mode == "Result":
            p.drawPixmap(img_rect.toRect(), self.result_pix)
        elif self.view_mode == "Ghost":
            p.drawPixmap(img_rect.toRect(), self.input_pix)
            p.save()
            p.setOpacity(self.ghost_alpha)
            p.drawPixmap(img_rect.toRect(), self.result_pix)
            p.restore()
        elif self.view_mode == "A|B":
            split_x = img_rect.left() + img_rect.width() * self.split_ratio
            p.save()
            p.setClipRect(QtCore.QRectF(img_rect.left(), img_rect.top(), split_x - img_rect.left(), img_rect.height()))
            p.drawPixmap(img_rect.toRect(), self.input_pix)
            p.restore()

            p.save()
            p.setClipRect(QtCore.QRectF(split_x, img_rect.top(), img_rect.right() - split_x, img_rect.height()))
            p.drawPixmap(img_rect.toRect(), self.result_pix)
            p.restore()

            p.setPen(QtGui.QPen(QtGui.QColor(THEME["amber"]), 2.0))
            p.drawLine(QtCore.QPointF(split_x, img_rect.top()), QtCore.QPointF(split_x, img_rect.bottom()))

            handle_y = img_rect.center().y()
            p.setBrush(QtGui.QColor(THEME["amber"]))
            p.setPen(QtGui.QPen(QtGui.QColor(THEME["obsidian"]), 2.0))
            p.drawEllipse(QtCore.QPointF(split_x, handle_y), 14, 14)
            p.setPen(QtGui.QColor(THEME["amber_dark_text"]))
            f = p.font()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QtCore.QRectF(split_x - 14, handle_y - 14, 28, 28), Qt.AlignCenter, "◂▸")

            self._draw_badge(p, img_rect.left() + 8, img_rect.top() + 8, "INPUT · CLAY", "#181A1F", "#9EA5B3")
            self._draw_badge(p, img_rect.right() - 96, img_rect.top() + 8, "RESULT · AI", "#181A1F", THEME["amber"])

        if self.layer_sunbeam_alpha < 0.99 and self.view_mode != "Input":
            p.fillRect(
                img_rect.toRect(),
                QtGui.QColor(18, 22, 30, int((1.0 - self.layer_sunbeam_alpha) * 95)),
            )

        p.setBrush(QtCore.Qt.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor(THEME["border_strong"]), 1.0))
        p.drawRect(img_rect)

        if self.mask_studio_active:
            p.save()
            p.setOpacity(self.mask_opacity)
            p.drawImage(img_rect, self.mask_img)
            p.restore()
            if self._hover_pos and img_rect.contains(self._hover_pos):
                scale = img_rect.width() / max(1, self.mask_img.width())
                r = max(4.0, self.mask_brush_size * 0.5 * scale)
                p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), 1.2, Qt.DashLine))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawEllipse(self._hover_pos, r, r)

        if self.edit_studio_active and self.show_boxes:
            self._paint_edit_boxes(p, img_rect)

        if self._drawing_box and self._temp_box_rect is not None:
            wr = self._norm_to_widget(self._temp_box_rect, img_rect)
            p.setPen(QtGui.QPen(QtGui.QColor(THEME["amber"]), 2.0, Qt.DashLine))
            p.setBrush(QtGui.QColor(226, 164, 79, 32))
            p.drawRoundedRect(wr, 4, 4)

        if self._click_marker is not None and self.edit_studio_active:
            wx = img_rect.left() + self._click_marker.x() * img_rect.width()
            wy = img_rect.top() + self._click_marker.y() * img_rect.height()
            p.setPen(QtGui.QPen(QtGui.QColor(THEME["cyan"]), 2.0))
            p.setBrush(QtGui.QColor(91, 164, 207, 80))
            p.drawEllipse(QtCore.QPointF(wx, wy), 9, 9)
            p.drawEllipse(QtCore.QPointF(wx, wy), 2.5, 2.5)

        zoom_pct = int(round(self.zoom_factor * 100))
        res_txt = f"{self.result_img.width()}×{self.result_img.height()} · {zoom_pct}%"
        self._draw_badge(p, 10, self.height() - 28, res_txt, "#14161B", THEME["text_dim"])

        mode_hint = (
            "Mask Brush · LMB paint"
            if self.mask_studio_active
            else (
                f"Edit Tool: {self.active_edit_tool}"
                if self.edit_studio_active
                else (
                    f"A|B Split {int(self.split_ratio * 100)}% · Drag divider"
                    if self.view_mode == "A|B"
                    else f"View: {self.view_mode}"
                )
            )
        )
        f = p.font()
        f.setPointSize(8)
        f.setBold(True)
        hint_w = QtGui.QFontMetrics(f).horizontalAdvance(mode_hint) + 16
        self._draw_badge(p, self.width() - hint_w - 10, self.height() - 28, mode_hint, "#14161B", THEME["text_dim"])

    def _draw_badge(
        self, p: QtGui.QPainter, x: float, y: float, text: str, bg_hex: str, fg_hex: str
    ) -> None:
        f = p.font()
        f.setPointSize(8)
        f.setBold(True)
        p.setFont(f)
        tw = QtGui.QFontMetrics(f).horizontalAdvance(text) + 14
        rect = QtCore.QRectF(x, y, tw, 20)
        bg = QtGui.QColor(bg_hex)
        bg.setAlpha(215)
        p.setBrush(bg)
        p.setPen(QtGui.QPen(QtGui.QColor(THEME["border"]), 1.0))
        p.drawRoundedRect(rect, 6, 6)
        p.setPen(QtGui.QColor(fg_hex))
        p.drawText(rect, Qt.AlignCenter, text)

    def _paint_edit_boxes(self, p: QtGui.QPainter, img_rect: QtCore.QRectF) -> None:
        for b in self.edit_boxes:
            is_sel = b["id"] == self.selected_box_id
            wr = self._norm_to_widget(b["rect"], img_rect)
            off: QtCore.QPointF = b["offset"]
            wr_shifted = wr.translated(off.x() * img_rect.width(), off.y() * img_rect.height())

            accent = QtGui.QColor(THEME["amber"] if is_sel else b.get("color", THEME["cyan"]))
            fill = QtGui.QColor(accent)
            fill.setAlpha(38 if is_sel else 18)

            if abs(off.x()) > 0.002 or abs(off.y()) > 0.002:
                p.setPen(QtGui.QPen(accent, 1.2, Qt.DashLine))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawRoundedRect(wr, 4, 4)
                p.drawLine(wr.center(), wr_shifted.center())

            p.setPen(QtGui.QPen(accent, 2.0 if is_sel else 1.4))
            p.setBrush(fill)
            p.drawRoundedRect(wr_shifted, 5, 5)

            tag = f"#{b['id']} {b['label']} · {b['op']}"
            if b["flip_h"]:
                tag += " · ⇄"
            if b["angle"]:
                tag += f" · {b['angle']}°"
            f = p.font()
            f.setPointSize(8)
            f.setBold(True)
            p.setFont(f)
            tag_w = QtGui.QFontMetrics(f).horizontalAdvance(tag) + 12

            # Place tag below the box if the box sits right beneath the top A|B badges
            if wr_shifted.top() - img_rect.top() < 34:
                tag_y = wr_shifted.bottom() + 3
            else:
                tag_y = wr_shifted.top() - 21
            tag_rect = QtCore.QRectF(wr_shifted.left(), tag_y, tag_w, 19)
            p.setBrush(accent if is_sel else QtGui.QColor(20, 22, 27, 232))
            p.setPen(QtGui.QPen(accent, 1.0))
            p.drawRoundedRect(tag_rect, 4, 4)
            p.setPen(QtGui.QColor(THEME["amber_dark_text"] if is_sel else "#ECEEF2"))
            p.drawText(tag_rect, Qt.AlignCenter, tag)

            if is_sel:
                p.setBrush(QtGui.QColor("#FFFFFF"))
                p.setPen(QtGui.QPen(accent, 1.5))
                for pt in (
                    wr_shifted.topLeft(),
                    wr_shifted.topRight(),
                    wr_shifted.bottomLeft(),
                    wr_shifted.bottomRight(),
                ):
                    p.drawRect(QtCore.QRectF(pt.x() - 3.5, pt.y() - 3.5, 7, 7))

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = _event_pos(event)
        img_rect = self._image_rect()

        if event.button() == Qt.MiddleButton or (
            event.button() == Qt.LeftButton and (event.modifiers() & Qt.AltModifier)
        ):
            self._panning = True
            self.fit_mode = False
            self._pan_start = pos - self.pan_offset
            self.setCursor(Qt.ClosedHandCursor)
            return

        if event.button() != Qt.LeftButton:
            return

        if self.mask_studio_active and img_rect.contains(pos):
            self._painting_mask = True
            self._paint_mask_at(pos, img_rect)
            return

        if self.view_mode == "A|B" and img_rect.contains(pos):
            split_x = img_rect.left() + img_rect.width() * self.split_ratio
            if abs(pos.x() - split_x) <= 16:
                self._dragging_split = True
                self.setCursor(Qt.SplitHCursor)
                return

        if self.edit_studio_active and img_rect.contains(pos):
            if self.active_edit_tool == "Box":
                self._drawing_box = True
                self._drag_start = self._widget_to_norm(pos, img_rect)
                self._temp_box_rect = QtCore.QRectF(self._drag_start, self._drag_start)
                return

            hit_id = self._hit_test_box(pos, img_rect)
            if hit_id is not None:
                self.selected_box_id = hit_id
                self.boxSelected.emit(hit_id)
                if self.active_edit_tool == "Move":
                    self._moving_box = True
                    self._drag_start = pos
                    box = self.get_selected_box()
                    if box:
                        self._move_start_offset = QtCore.QPointF(box["offset"])
                    self.setCursor(Qt.SizeAllCursor)
                self.update()
                return

            if self.active_edit_tool == "Click":
                self._click_marker = self._widget_to_norm(pos, img_rect)
                self.statusMessage.emit(
                    f"Object target sampled at ({self._click_marker.x():.2f}, {self._click_marker.y():.2f})"
                )
                self.update()
                return

        if self.view_mode == "A|B" and img_rect.contains(pos):
            self._dragging_split = True
            self._update_split(pos, img_rect)
            self.setCursor(Qt.SplitHCursor)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = _event_pos(event)
        self._hover_pos = pos
        img_rect = self._image_rect()

        if self._panning:
            self.pan_offset = pos - self._pan_start
            self.update()
            return
        if self._painting_mask:
            self._paint_mask_at(pos, img_rect)
            return
        if self._dragging_split:
            self._update_split(pos, img_rect)
            return
        if self._drawing_box and self._temp_box_rect is not None:
            cur = self._widget_to_norm(pos, img_rect)
            self._temp_box_rect = QtCore.QRectF(self._drag_start, cur).normalized()
            self.update()
            return
        if self._moving_box:
            box = self.get_selected_box()
            if box and img_rect.width() > 0 and img_rect.height() > 0:
                dx = (pos.x() - self._drag_start.x()) / img_rect.width()
                dy = (pos.y() - self._drag_start.y()) / img_rect.height()
                box["offset"] = QtCore.QPointF(
                    self._move_start_offset.x() + dx,
                    self._move_start_offset.y() + dy,
                )
                self.update()
            return

        if self.mask_studio_active and img_rect.contains(pos):
            self.setCursor(Qt.CrossCursor)
            self.update()
        elif self.view_mode == "A|B" and img_rect.contains(pos):
            split_x = img_rect.left() + img_rect.width() * self.split_ratio
            if abs(pos.x() - split_x) <= 14:
                self.setCursor(Qt.SplitHCursor)
            elif self.edit_studio_active and self.active_edit_tool == "Box":
                self.setCursor(Qt.CrossCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
        if self._dragging_split:
            self._dragging_split = False
            self.setCursor(Qt.ArrowCursor)
        if self._painting_mask:
            self._painting_mask = False
            self._last_mask_pt = None
        if self._moving_box:
            self._moving_box = False
            self.setCursor(Qt.ArrowCursor)
            self.boxesChanged.emit()
        if self._drawing_box and self._temp_box_rect is not None:
            self._drawing_box = False
            r = self._temp_box_rect
            self._temp_box_rect = None
            if r.width() > 0.03 and r.height() > 0.03:
                self.add_edit_box(
                    label=f"Region {self._next_box_id}",
                    rect_norm=r,
                    op="Prompt",
                    color=THEME["cyan"],
                    prompt="Custom architectural region edit",
                )
                self.statusMessage.emit("Added custom Edit Box")
            self.update()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        self.fit_mode = False
        self.zoom_factor = max(0.25, min(3.5, self.zoom_factor * (1.12 if delta > 0 else 0.89)))
        self.zoomChanged.emit(self.zoom_factor)
        self.update()

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        self.set_fit_mode(True)

    def _update_split(self, pos: QtCore.QPointF, img_rect: QtCore.QRectF) -> None:
        if img_rect.width() > 0:
            self.split_ratio = max(0.03, min(0.97, (pos.x() - img_rect.left()) / img_rect.width()))
            self.update()

    def _hit_test_box(self, pos: QtCore.QPointF, img_rect: QtCore.QRectF) -> Optional[int]:
        for b in reversed(self.edit_boxes):
            wr = self._norm_to_widget(b["rect"], img_rect).translated(
                b["offset"].x() * img_rect.width(), b["offset"].y() * img_rect.height()
            )
            if wr.contains(pos):
                return b["id"]
        return None

    def _paint_mask_at(self, pos: QtCore.QPointF, img_rect: QtCore.QRectF) -> None:
        norm = self._widget_to_norm(pos, img_rect)
        cur = QtCore.QPointF(norm.x() * self.mask_img.width(), norm.y() * self.mask_img.height())
        p = QtGui.QPainter(self.mask_img)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        if self.active_mask_tool == "Eraser":
            p.setCompositionMode(QtGui.QPainter.CompositionMode_Clear)
            pen_color = QtGui.QColor(0, 0, 0, 255)
        else:
            pen_color = QtGui.QColor(224, 108, 117, 175)
        p.setPen(QtGui.QPen(pen_color, float(self.mask_brush_size), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self._last_mask_pt is not None:
            p.drawLine(self._last_mask_pt, cur)
        else:
            p.drawPoint(cur)
        p.end()
        self._last_mask_pt = cur
        self.update()


# ---------------------------------------------------------------------------
# Modal Dialogs (Settings, Contour Settings, Batch Cameras)
# ---------------------------------------------------------------------------
class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Portal AI Settings")
        self.setMinimumWidth(460)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 18, 18, 18)

        title = QtWidgets.QLabel("Portal AI · Studio Configuration")
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        layout.addWidget(title)

        api_box = QtWidgets.QFrame()
        api_box.setObjectName("SectionBox")
        api_lay = QtWidgets.QVBoxLayout(api_box)
        api_lay.setSpacing(8)
        hdr = QtWidgets.QHBoxLayout()
        hdr.addWidget(QtWidgets.QLabel("Gemini / Nano Banana API Key"))
        status = QtWidgets.QLabel("● Connected")
        status.setStyleSheet(f"color: {THEME['emerald']}; font-weight: 600;")
        hdr.addStretch()
        hdr.addWidget(status)
        api_lay.addLayout(hdr)

        key_row = QtWidgets.QHBoxLayout()
        self.key_edit = QtWidgets.QLineEdit("AIzaSyD9-mock-portal-key-8842xK")
        self.key_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.show_btn = QtWidgets.QPushButton("Show")
        self.show_btn.setCheckable(True)
        self.show_btn.toggled.connect(
            lambda chk: self.key_edit.setEchoMode(
                QtWidgets.QLineEdit.Normal if chk else QtWidgets.QLineEdit.Password
            )
        )
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(self.show_btn)
        api_lay.addLayout(key_row)

        key_btns = QtWidgets.QHBoxLayout()
        save_key_btn = QtWidgets.QPushButton("Save Key")
        save_key_btn.setObjectName("PrimaryCTA")
        save_key_btn.clicked.connect(lambda: status.setText("● Saved"))
        rem_key_btn = QtWidgets.QPushButton("Remove Key")
        rem_key_btn.setObjectName("DangerBtn")
        rem_key_btn.clicked.connect(lambda: (self.key_edit.clear(), status.setText("○ Cleared")))
        key_btns.addWidget(save_key_btn)
        key_btns.addWidget(rem_key_btn)
        key_btns.addStretch()
        api_lay.addLayout(key_btns)
        layout.addWidget(api_box)

        pref_box = QtWidgets.QFrame()
        pref_box.setObjectName("SectionBox")
        form = QtWidgets.QFormLayout(pref_box)
        form.setSpacing(10)
        def_model = QtWidgets.QComboBox()
        def_model.addItems(["Nano Banana 3", "Nano Banana Pro", "Flux ArchViz v2"])
        def_res = QtWidgets.QComboBox()
        def_res.addItems(["1K", "2K", "4K", "8K"])
        def_res.setCurrentText("2K")
        sync_mode = QtWidgets.QComboBox()
        sync_mode.addItems(["Live Camera Sync", "Manual Grab Only"])
        autosave = QtWidgets.QCheckBox("Auto-save every generated render to Output folder")
        autosave.setChecked(True)
        vfb_push = QtWidgets.QCheckBox("Auto-send 4K/8K finals to V-Ray / Corona VFB")
        form.addRow("Default Model:", def_model)
        form.addRow("Default Resolution:", def_res)
        form.addRow("3ds Max Viewport Link:", sync_mode)
        form.addRow("", autosave)
        form.addRow("", vfb_push)
        layout.addWidget(pref_box)

        foot = QtWidgets.QHBoxLayout()
        clear_cache = QtWidgets.QPushButton("Clear Preview Cache (42 MB)")
        clear_cache.clicked.connect(lambda: clear_cache.setText("Cache Cleared ✓"))
        close_btn = QtWidgets.QPushButton("Done")
        close_btn.setObjectName("PrimaryCTA")
        close_btn.clicked.connect(self.accept)
        foot.addWidget(clear_cache)
        foot.addStretch()
        foot.addWidget(close_btn)
        layout.addLayout(foot)


class ContourSettingsDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Contour & Pass Extraction Settings")
        self.setMinimumWidth(360)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(16, 16, 16, 16)

        lay.addWidget(QtWidgets.QLabel("3ds Max Clean Flat + Contours"))
        form = QtWidgets.QFormLayout()
        w_slider = QtWidgets.QSlider(Qt.Horizontal)
        w_slider.setRange(1, 5)
        w_slider.setValue(2)
        t_slider = QtWidgets.QSlider(Qt.Horizontal)
        t_slider.setRange(5, 60)
        t_slider.setValue(24)
        crease = QtWidgets.QSpinBox()
        crease.setRange(10, 90)
        crease.setValue(35)
        crease.setSuffix("°")
        aa = QtWidgets.QCheckBox("Sub-pixel anti-aliased contours")
        aa.setChecked(True)
        form.addRow("Line Weight:", w_slider)
        form.addRow("Edge Threshold:", t_slider)
        form.addRow("Crease Angle:", crease)
        form.addRow("", aa)
        lay.addLayout(form)

        ok = QtWidgets.QPushButton("Apply Contour Settings")
        ok.setObjectName("PrimaryCTA")
        ok.clicked.connect(self.accept)
        lay.addWidget(ok, 0, Qt.AlignRight)


class BatchCamerasDialog(QtWidgets.QDialog):
    def __init__(self, cameras: List[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Batch Render 3ds Max Cameras")
        self.setMinimumWidth(380)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.addWidget(QtWidgets.QLabel("Select scene cameras to capture & render sequentially:"))

        box = QtWidgets.QFrame()
        box.setObjectName("SectionBox")
        bl = QtWidgets.QVBoxLayout(box)
        for idx, cam in enumerate(cameras):
            cb = QtWidgets.QCheckBox(f"{cam}  (1600×1200 · Active Pass)")
            cb.setChecked(idx < 2)
            bl.addWidget(cb)
        lay.addWidget(box)

        row = QtWidgets.QHBoxLayout()
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        go = QtWidgets.QPushButton("Queue Selected Cameras")
        go.setObjectName("PrimaryCTA")
        go.clicked.connect(self.accept)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(go)
        lay.addLayout(row)


# ---------------------------------------------------------------------------
# Main Prototype Window (Concept B — Canvas-First Floating HUD)
# ---------------------------------------------------------------------------
class PortalConceptBWindow(QtWidgets.QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(1320, 840)
        self.setMinimumSize(860, 600)
        self.setStyleSheet(build_stylesheet())

        self.input_img, self.result_img = load_render_pair()

        self._prompt_history_stack: List[str] = []
        self._session_cost = 0.28
        self._is_generating = False
        self._gen_timer = QtCore.QTimer(self)
        self._gen_timer.timeout.connect(self._tick_generation)
        self._gen_progress = 0
        self._prompt_expanded = False
        self._references: List[Dict] = [
            {"name": "Cognac Saddle", "color": QtGui.QColor("#9E5124")},
            {"name": "Warm Travertine", "color": QtGui.QColor("#CBB89D")},
        ]
        self._history_items: List[Dict] = [
            {
                "id": 143,
                "label": "Golden Hour",
                "tag": "2K",
                "starred": True,
                "kind": "all",
                "tint": QtGui.QColor("#E2A44F"),
                "prompt": "Warm Mediterranean afternoon sunlight streaming across travertine tiles, cognac leather modular sofa, exposed oak beams, architectural photography.",
            },
            {
                "id": 142,
                "label": "Chair Tint",
                "tag": "Edit",
                "starred": True,
                "kind": "edits",
                "tint": QtGui.QColor("#C86D44"),
                "prompt": "Recolor foreground boucle armchair to warm terracotta linen while preserving soft weave and floor shadows.",
            },
            {
                "id": 141,
                "label": "Scene Cutouts",
                "tag": "Layer",
                "starred": False,
                "kind": "layers",
                "tint": QtGui.QColor("#5BA4CF"),
                "prompt": "Split foreground chair, modular sofa, and travertine floor into clean transparent PNG layers.",
            },
            {
                "id": 140,
                "label": "Nordic Day",
                "tag": "2K",
                "starred": False,
                "kind": "all",
                "tint": QtGui.QColor("#8FB8D0"),
                "prompt": "Soft diffused overcast Nordic daylight, cool limestone floor, muted natural oak beams.",
            },
            {
                "id": 139,
                "label": "Tungsten Eve",
                "tag": "4K",
                "starred": True,
                "kind": "all",
                "tint": QtGui.QColor("#B56E38"),
                "prompt": "Evening architectural interior lit by warm 2700K floor globe lamps and soft hearth glow.",
            },
            {
                "id": 138,
                "label": "Clay Pass",
                "tag": "Edit",
                "starred": False,
                "kind": "edits",
                "tint": QtGui.QColor("#787E8A"),
                "prompt": "3ds Max Clean Flat + Contours base pass from Cam_Living.",
            },
        ]
        self._presets: List[Dict] = [
            {
                "title": "Golden Hour Mediterranean",
                "accent": "#E2A44F",
                "desc": "Low afternoon sunbeams, warm plaster, rich cognac leather & travertine",
                "prompt": "Photorealistic Mediterranean architectural interior, golden hour sunlight raking across honed travertine stone floor, warm lime plaster walls, reclaimed oak ceiling beams, 35mm tilt-shift lens.",
            },
            {
                "title": "Nordic Overcast Minimal",
                "accent": "#7EAAC4",
                "desc": "Soft diffused sky light, desaturated oak & matte boucle textures",
                "prompt": "Soft overcast Scandinavian daylight, calm neutral limestone, pale brushed oak beams, matte cream boucle upholstery, crisp architectural shadows, editorial Kinfolk aesthetic.",
            },
            {
                "title": "Tungsten Evening Lounge",
                "accent": "#D47A42",
                "desc": "2700K practical globe lamps, deep dusk twilight outside arch window",
                "prompt": "Intimate evening interior, warm 2700K glass orb lamps casting soft pools of tungsten light, cool blue dusk through arched stone window, rich leather specular highlights.",
            },
            {
                "title": "Editorial ArchDigest",
                "accent": "#52C48A",
                "desc": "Balanced studio contrast, crisp material micro-detail, zero haze",
                "prompt": "Architectural Digest editorial photography, ultra-clean natural bounce light, crisp travertine joint lines, tactile linen and leather micro-detail, Phase One IQ4 150MP.",
            },
        ]

        self._build_ui()
        self._refresh_edit_chips()
        self._sync_selected_box_editor()
        self._update_cost_estimate()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        # Keep center canvas spacious when shrinking down to 860x600 minimum size
        old_w = event.oldSize().width()
        new_w = event.size().width()
        if old_w >= 1060 and new_w < 1060:
            self.right_toggle_btn.setChecked(False)
            if new_w < 960:
                self.left_toggle_btn.setChecked(False)

    # -----------------------------------------------------------------------
    # UI Construction
    # -----------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QHBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(0)

        self.splitter = QtWidgets.QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(True)
        root.addWidget(self.splitter)

        self.left_drawer = self._build_left_drawer()
        self.splitter.addWidget(self.left_drawer)

        self.center_theater = self._build_center_theater()
        self.splitter.addWidget(self.center_theater)

        self.right_drawer = self._build_right_drawer()
        self.splitter.addWidget(self.right_drawer)

        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([275, 770, 275])

    # -- Left Utility Drawer -------------------------------------------------
    def _build_left_drawer(self) -> QtWidgets.QFrame:
        card = QtWidgets.QFrame()
        card.setObjectName("FloatingCard")
        card.setMinimumWidth(240)
        card.setMaximumWidth(340)

        outer = QtWidgets.QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        hdr = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(hdr)
        hl.setContentsMargins(12, 10, 12, 8)
        title = QtWidgets.QLabel("3DS MAX LINK")
        title.setObjectName("SectionTitle")
        self.max_sync_dot = QtWidgets.QLabel("● Synced")
        self.max_sync_dot.setStyleSheet(f"color: {THEME['emerald']}; font-size: 11px; font-weight: 600;")
        hl.addWidget(title)
        hl.addStretch()
        hl.addWidget(self.max_sync_dot)
        outer.addWidget(hdr)

        div = QtWidgets.QFrame()
        div.setObjectName("HDivider")
        outer.addWidget(div)

        scroll = QtWidgets.QScrollArea()
        body = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        # Source & Pass Section
        src_box = QtWidgets.QFrame()
        src_box.setObjectName("SectionBox")
        sl = QtWidgets.QVBoxLayout(src_box)
        sl.setContentsMargins(10, 9, 10, 10)
        sl.setSpacing(7)
        sl.addWidget(self._section_label("SOURCE & PASS"))

        src_row = QtWidgets.QHBoxLayout()
        src_row.setSpacing(6)
        src_lbl = QtWidgets.QLabel("Source")
        src_lbl.setFixedWidth(42)
        self.source_combo = QtWidgets.QComboBox()
        self.source_combo.addItems(["Viewport", "V-Ray", "Corona"])
        self.source_combo.currentTextChanged.connect(
            lambda txt: self._notify(f"3ds Max Source switched to {txt}")
        )
        src_row.addWidget(src_lbl)
        src_row.addWidget(self.source_combo, 1)
        sl.addLayout(src_row)

        pass_row = QtWidgets.QHBoxLayout()
        pass_row.setSpacing(6)
        pass_lbl = QtWidgets.QLabel("Pass")
        pass_lbl.setFixedWidth(42)
        self.pass_combo = QtWidgets.QComboBox()
        self.pass_combo.addItems(
            [
                "Clean Flat + Contours",
                "Beauty + Wireframe",
                "Clay + Ambient Occlusion",
                "Z-Depth + Normals",
            ]
        )
        self.contour_btn = QtWidgets.QPushButton("⚙")
        self.contour_btn.setFixedWidth(28)
        self.contour_btn.setToolTip("Contour & Pass Settings")
        self.contour_btn.clicked.connect(self._open_contour_settings)
        pass_row.addWidget(pass_lbl)
        pass_row.addWidget(self.pass_combo, 1)
        pass_row.addWidget(self.contour_btn)
        sl.addLayout(pass_row)

        # 3ds Max Camera Switcher
        sl.addWidget(QtWidgets.QLabel("Camera"))
        cam_row = QtWidgets.QHBoxLayout()
        cam_row.setSpacing(5)
        self.cam_combo = QtWidgets.QComboBox()
        self.cam_combo.addItems(["Cam_Living", "Cam_Kitchen", "Cam_Dining_Arch", "Cam_Terrace"])
        self.cam_combo.currentTextChanged.connect(
            lambda c: self._notify(f"Active 3ds Max Camera → {c}")
        )
        cam_refresh = QtWidgets.QPushButton("↻")
        cam_refresh.setFixedWidth(28)
        cam_refresh.setToolTip("Refresh 3ds Max Scene Cameras")
        cam_refresh.clicked.connect(lambda: self._notify("Refreshed 4 cameras from 3ds Max"))
        cam_row.addWidget(self.cam_combo, 1)
        cam_row.addWidget(cam_refresh)
        sl.addLayout(cam_row)

        batch_cams_btn = QtWidgets.QPushButton("Batch Cams...")
        batch_cams_btn.setObjectName("CompactBtn")
        batch_cams_btn.clicked.connect(self._open_batch_cameras)
        sl.addWidget(batch_cams_btn)

        # Capture Actions 2x3 Grid (roomy, zero text clipping)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(5)
        cap_actions = [
            ("Grab", "Grab current 3ds Max source"),
            ("Load...", "Load image from disk"),
            ("Paste", "Paste clipboard image"),
            ("Refresh", "Re-grab active pass"),
            ("Setup Passes", "Configure render elements"),
            ("Sky BG", "Grab / replace sky backdrop"),
        ]
        for idx, (label, tip) in enumerate(cap_actions):
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("CompactBtn")
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, l=label: self._on_capture_action(l))
            grid.addWidget(btn, idx // 2, idx % 2)
        sl.addLayout(grid)
        lay.addWidget(src_box)

        # References Section
        ref_box = QtWidgets.QFrame()
        ref_box.setObjectName("SectionBox")
        rl = QtWidgets.QVBoxLayout(ref_box)
        rl.setContentsMargins(10, 9, 10, 10)
        rl.setSpacing(7)
        self.ref_title = self._section_label(f"REFERENCES ({len(self._references)})")
        rl.addWidget(self.ref_title)

        self.ref_strip = QtWidgets.QHBoxLayout()
        self.ref_strip.setSpacing(6)
        rl.addLayout(self.ref_strip)
        self._rebuild_references()

        ref_grid = QtWidgets.QGridLayout()
        ref_grid.setSpacing(5)
        for idx, label in enumerate(("Add...", "Paste", "Remove", "Clear")):
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("CompactBtn")
            btn.clicked.connect(lambda _=False, l=label: self._on_ref_action(l))
            ref_grid.addWidget(btn, idx // 2, idx % 2)
        rl.addLayout(ref_grid)
        lay.addWidget(ref_box)

        # Output Section
        out_box = QtWidgets.QFrame()
        out_box.setObjectName("SectionBox")
        ol = QtWidgets.QVBoxLayout(out_box)
        ol.setContentsMargins(10, 9, 10, 10)
        ol.setSpacing(6)
        ol.addWidget(self._section_label("OUTPUT"))

        self.output_dir_edit = QtWidgets.QLineEdit(r"C:\Users\PC\Documents\PortalAI\Renders")
        ol.addWidget(self.output_dir_edit)

        path_btns = QtWidgets.QHBoxLayout()
        path_btns.setSpacing(5)
        browse_btn = QtWidgets.QPushButton("Browse...")
        browse_btn.setObjectName("CompactBtn")
        browse_btn.clicked.connect(lambda: self._notify("Selected output folder"))
        open_btn = QtWidgets.QPushButton("Open Folder")
        open_btn.setObjectName("CompactBtn")
        open_btn.clicked.connect(lambda: self._notify("Opened output folder in Explorer"))
        path_btns.addWidget(browse_btn, 1)
        path_btns.addWidget(open_btn, 1)
        ol.addLayout(path_btns)

        name_row = QtWidgets.QHBoxLayout()
        name_row.setSpacing(6)
        name_row.addWidget(QtWidgets.QLabel("Base"))
        self.base_name_edit = QtWidgets.QLineEdit("med_living_v03")
        name_row.addWidget(self.base_name_edit, 1)
        ol.addLayout(name_row)
        lay.addWidget(out_box)

        lay.addStretch(1)
        _configure_scroll(scroll, body)
        outer.addWidget(scroll, 1)

        ver = QtWidgets.QLabel("Portal AI v1.30 · Nano Banana 3 Engine")
        ver.setObjectName("MutedLabel")
        ver.setAlignment(Qt.AlignCenter)
        ver.setContentsMargins(8, 6, 8, 8)
        outer.addWidget(ver)

        return card

    # -- Center Theater ------------------------------------------------------
    def _build_center_theater(self) -> QtWidgets.QWidget:
        theater = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(theater)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(6)

        self.canvas = PreviewCanvas(self.input_img, self.result_img)
        self.canvas.boxSelected.connect(self._on_canvas_box_selected)
        self.canvas.boxesChanged.connect(self._refresh_edit_chips)
        self.canvas.statusMessage.connect(self._notify)
        self.canvas.zoomChanged.connect(self._on_zoom_changed)

        top_wrap = QtWidgets.QHBoxLayout()
        top_wrap.setContentsMargins(0, 0, 0, 0)
        top_wrap.addStretch(1)
        top_wrap.addWidget(self._build_top_pill_bar())
        top_wrap.addStretch(1)
        lay.addLayout(top_wrap)

        self.contextual_ribbon = self._build_contextual_ribbon()
        lay.addWidget(self.contextual_ribbon)

        lay.addWidget(self.canvas, 1)

        self.result_strip = self._build_result_strip()
        lay.addWidget(self.result_strip, 0, Qt.AlignHCenter)

        dock_wrap = QtWidgets.QHBoxLayout()
        dock_wrap.addStretch(1)
        self.composer_dock = self._build_composer_dock()
        dock_wrap.addWidget(self.composer_dock, 10)
        dock_wrap.addStretch(1)
        lay.addLayout(dock_wrap)

        return theater

    def _build_top_pill_bar(self) -> QtWidgets.QFrame:
        bar = QtWidgets.QFrame()
        bar.setObjectName("TopPillBar")
        hl = QtWidgets.QHBoxLayout(bar)
        hl.setContentsMargins(8, 4, 8, 4)
        hl.setSpacing(4)

        self.left_toggle_btn = QtWidgets.QPushButton("◀ Scene")
        self.left_toggle_btn.setObjectName("PillBtn")
        self.left_toggle_btn.setCheckable(True)
        self.left_toggle_btn.setChecked(True)
        self.left_toggle_btn.toggled.connect(self._toggle_left_drawer)
        hl.addWidget(self.left_toggle_btn)

        hl.addWidget(self._vdivider())

        self.mode_group = QtWidgets.QButtonGroup(self)
        self.mode_group.setExclusive(True)
        for mode in ("Input", "Result", "A|B", "Ghost"):
            btn = QtWidgets.QPushButton(mode)
            btn.setObjectName("PillBtn")
            btn.setCheckable(True)
            if mode == "A|B":
                btn.setChecked(True)
            btn.clicked.connect(lambda _=False, m=mode: self.canvas.set_view_mode(m))
            self.mode_group.addButton(btn)
            hl.addWidget(btn)

        hl.addWidget(self._vdivider())

        self.mask_toggle_btn = QtWidgets.QPushButton("Mask")
        self.mask_toggle_btn.setObjectName("StudioToggleBtn")
        self.mask_toggle_btn.setCheckable(True)
        self.mask_toggle_btn.setChecked(False)
        self.mask_toggle_btn.toggled.connect(self._on_mask_toggled)

        self.edit_toggle_btn = QtWidgets.QPushButton("Edit")
        self.edit_toggle_btn.setObjectName("StudioToggleBtn")
        self.edit_toggle_btn.setCheckable(True)
        self.edit_toggle_btn.setChecked(True)
        self.edit_toggle_btn.toggled.connect(self._on_edit_toggled)

        hl.addWidget(self.mask_toggle_btn)
        hl.addWidget(self.edit_toggle_btn)

        hl.addWidget(self._vdivider())

        self.fit_btn = QtWidgets.QPushButton("Fit")
        self.fit_btn.setObjectName("PillBtn")
        self.fit_btn.setCheckable(True)
        self.fit_btn.setChecked(True)
        self.fit_btn.clicked.connect(lambda: self._set_zoom_preset(True))

        self.zoom_100_btn = QtWidgets.QPushButton("100%")
        self.zoom_100_btn.setObjectName("PillBtn")
        self.zoom_100_btn.setCheckable(True)
        self.zoom_100_btn.clicked.connect(lambda: self._set_zoom_preset(False))

        hl.addWidget(self.fit_btn)
        hl.addWidget(self.zoom_100_btn)

        hl.addWidget(self._vdivider())

        settings_btn = QtWidgets.QPushButton("⚙")
        settings_btn.setObjectName("PillBtn")
        settings_btn.setToolTip("Portal AI Settings")
        settings_btn.clicked.connect(self._open_settings)

        help_btn = QtWidgets.QPushButton("?")
        help_btn.setObjectName("PillBtn")
        help_btn.setToolTip("Shortcuts & Studio Guide")
        help_btn.clicked.connect(self._open_help)

        hl.addWidget(settings_btn)
        hl.addWidget(help_btn)

        hl.addWidget(self._vdivider())

        self.right_toggle_btn = QtWidgets.QPushButton("Gallery ▶")
        self.right_toggle_btn.setObjectName("PillBtn")
        self.right_toggle_btn.setCheckable(True)
        self.right_toggle_btn.setChecked(True)
        self.right_toggle_btn.toggled.connect(self._toggle_right_drawer)
        hl.addWidget(self.right_toggle_btn)

        return bar

    def _build_contextual_ribbon(self) -> QtWidgets.QFrame:
        ribbon = QtWidgets.QFrame()
        ribbon.setObjectName("ContextualRibbon")
        outer = QtWidgets.QVBoxLayout(ribbon)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(5)

        self.ribbon_stack = QtWidgets.QStackedWidget()
        outer.addWidget(self.ribbon_stack)

        # Page 0: Edit Studio (Nano Banana 3 Tools)
        edit_page = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(edit_page)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(5)

        # Row 1: Selection & Transform (FlowLayout so nothing crushes)
        r1 = FlowLayout(h_spacing=4, v_spacing=4)
        analyze_btn = QtWidgets.QPushButton("✦ Analyze")
        analyze_btn.setObjectName("EnhanceBtn")
        analyze_btn.clicked.connect(self._on_analyze_scene)
        r1.addWidget(analyze_btn)

        self.edit_tool_group = QtWidgets.QButtonGroup(self)
        self.edit_tool_group.setExclusive(True)
        for tool in ("Click", "Box", "Move"):
            tb = QtWidgets.QPushButton(tool)
            tb.setObjectName("CompactBtn")
            tb.setCheckable(True)
            if tool == "Click":
                tb.setChecked(True)
            tb.clicked.connect(lambda _=False, t=tool: self._set_edit_tool(t))
            self.edit_tool_group.addButton(tb)
            r1.addWidget(tb)

        flip_btn = QtWidgets.QPushButton("Flip H")
        flip_btn.setObjectName("CompactBtn")
        flip_btn.clicked.connect(self._flip_selected_box)
        rot_l = QtWidgets.QPushButton("⟲")
        rot_l.setObjectName("CompactBtn")
        rot_l.clicked.connect(lambda: self._rotate_selected_box(-15))
        rot_0 = QtWidgets.QPushButton("0°")
        rot_0.setObjectName("CompactBtn")
        rot_0.clicked.connect(lambda: self._rotate_selected_box(0, reset=True))
        rot_r = QtWidgets.QPushButton("⟳")
        rot_r.setObjectName("CompactBtn")
        rot_r.clicked.connect(lambda: self._rotate_selected_box(15))
        add_move = QtWidgets.QPushButton("+ Move")
        add_move.setObjectName("CompactBtn")
        add_move.clicked.connect(lambda: self._set_selected_op("Move"))
        clear_boxes = QtWidgets.QPushButton("Clear")
        clear_boxes.setObjectName("CompactBtn")
        clear_boxes.clicked.connect(self.canvas.clear_boxes)

        self.show_boxes_btn = QtWidgets.QPushButton("Show Boxes")
        self.show_boxes_btn.setObjectName("CompactBtn")
        self.show_boxes_btn.setCheckable(True)
        self.show_boxes_btn.setChecked(True)
        self.show_boxes_btn.toggled.connect(
            lambda chk: (setattr(self.canvas, "show_boxes", chk), self.canvas.update())
        )

        rem_btn = QtWidgets.QPushButton("+ Remove")
        rem_btn.setObjectName("CompactBtn")
        rem_btn.clicked.connect(lambda: self._set_selected_op("Remove"))

        self.recolor_swatch = QtWidgets.QPushButton()
        self.recolor_swatch.setFixedSize(22, 22)
        self._swatch_color = QtGui.QColor("#C86D44")
        self._update_swatch_style()
        self.recolor_swatch.setToolTip("Pick Recolor Swatch")
        self.recolor_swatch.clicked.connect(self._pick_recolor_swatch)

        recolor_btn = QtWidgets.QPushButton("+ Recolor")
        recolor_btn.setObjectName("CompactBtn")
        recolor_btn.clicked.connect(lambda: self._set_selected_op("Recolor", self._swatch_color.name()))

        add_prompt_btn = QtWidgets.QPushButton("+ Prompt")
        add_prompt_btn.setObjectName("CompactBtn")
        add_prompt_btn.clicked.connect(lambda: self._set_selected_op("Prompt"))

        cutout_btn = QtWidgets.QPushButton("Cutout")
        cutout_btn.setObjectName("CompactBtn")
        cutout_btn.clicked.connect(lambda: self._set_selected_op("Cutout"))

        split_layers_btn = QtWidgets.QPushButton("Split Layers")
        split_layers_btn.setObjectName("CompactBtn")
        split_layers_btn.clicked.connect(lambda: self._notify("Split Layers queued (6 architectural elements)"))

        maps_btn = QtWidgets.QPushButton("Maps ▾")
        maps_btn.setObjectName("CompactBtn")
        maps_menu = QtWidgets.QMenu(maps_btn)
        for m in ("Depth Map", "Normal Map", "Roughness Map", "Albedo Clean"):
            act = QAction(m, maps_menu)
            act.triggered.connect(lambda _=False, name=m: self._notify(f"Extracted {name}"))
            maps_menu.addAction(act)
        maps_btn.setMenu(maps_menu)

        up8k_btn = QtWidgets.QPushButton("8K")
        up8k_btn.setObjectName("CompactBtn")
        up8k_btn.clicked.connect(lambda: self._select_resolution("8K"))

        for w in (
            flip_btn, rot_l, rot_0, rot_r, add_move, clear_boxes, self.show_boxes_btn,
            rem_btn, self.recolor_swatch, recolor_btn, add_prompt_btn, cutout_btn,
            split_layers_btn, maps_btn, up8k_btn,
        ):
            r1.addWidget(w)
        el.addLayout(r1)

        # Row 2: Dedicated Inline Selected Box Prompt Editor (always spacious)
        r2 = QtWidgets.QHBoxLayout()
        r2.setSpacing(6)
        self.box_tag_lbl = QtWidgets.QLabel("#1 Boucle Chair")
        self.box_tag_lbl.setStyleSheet(f"color: {THEME['amber']}; font-weight: 700; font-size: 11.5px;")
        self.box_prompt_edit = QtWidgets.QLineEdit()
        self.box_prompt_edit.setPlaceholderText("Edit instruction for selected object box...")
        apply_box_btn = QtWidgets.QPushButton("Apply Box Edit")
        apply_box_btn.setObjectName("CompactBtn")
        apply_box_btn.clicked.connect(self._apply_box_prompt)

        r2.addWidget(self.box_tag_lbl)
        r2.addWidget(self.box_prompt_edit, 1)
        r2.addWidget(apply_box_btn)
        el.addLayout(r2)
        self.ribbon_stack.addWidget(edit_page)

        # Page 1: Mask Studio Ribbon
        mask_page = QtWidgets.QWidget()
        ml = QtWidgets.QHBoxLayout(mask_page)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(8)

        self.mask_tool_group = QtWidgets.QButtonGroup(self)
        self.mask_tool_group.setExclusive(True)
        for mtool in ("Brush", "Eraser"):
            mb = QtWidgets.QPushButton(mtool)
            mb.setObjectName("CompactBtn")
            mb.setCheckable(True)
            if mtool == "Brush":
                mb.setChecked(True)
            mb.clicked.connect(lambda _=False, t=mtool: setattr(self.canvas, "active_mask_tool", t))
            self.mask_tool_group.addButton(mb)
            ml.addWidget(mb)

        ml.addWidget(QtWidgets.QLabel("Size"))
        size_slider = QtWidgets.QSlider(Qt.Horizontal)
        size_slider.setRange(6, 90)
        size_slider.setValue(28)
        size_slider.setFixedWidth(85)
        size_val = QtWidgets.QLabel("28px")
        size_slider.valueChanged.connect(
            lambda v: (setattr(self.canvas, "mask_brush_size", v), size_val.setText(f"{v}px"))
        )
        ml.addWidget(size_slider)
        ml.addWidget(size_val)

        ml.addWidget(QtWidgets.QLabel("Feather"))
        f_slider = QtWidgets.QSlider(Qt.Horizontal)
        f_slider.setRange(0, 100)
        f_slider.setValue(40)
        f_slider.setFixedWidth(70)
        ml.addWidget(f_slider)

        inv_btn = QtWidgets.QPushButton("Invert")
        inv_btn.setObjectName("CompactBtn")
        inv_btn.clicked.connect(self.canvas.invert_mask)
        clr_btn = QtWidgets.QPushButton("Clear Mask")
        clr_btn.setObjectName("CompactBtn")
        clr_btn.clicked.connect(self.canvas.clear_mask)

        target_combo = QtWidgets.QComboBox()
        target_combo.addItems(["Target: Result", "Target: Input"])
        target_combo.currentTextChanged.connect(
            lambda t: setattr(self.canvas, "mask_target", t.split(": ")[1])
        )

        ml.addWidget(inv_btn)
        ml.addWidget(clr_btn)
        ml.addStretch()
        ml.addWidget(target_combo)
        self.ribbon_stack.addWidget(mask_page)

        self.ribbon_stack.setCurrentIndex(0)
        return ribbon

    def _build_result_strip(self) -> QtWidgets.QFrame:
        strip = QtWidgets.QFrame()
        strip.setObjectName("ResultStrip")
        strip.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Fixed)
        hl = QtWidgets.QHBoxLayout(strip)
        hl.setContentsMargins(8, 3, 8, 3)
        hl.setSpacing(4)

        actions = [
            ("→ Input", "Promote Result to Input"),
            ("→ Ref", "Add Result to References"),
            ("Upscale 4K", "Upscale active render to 4K"),
            ("Send to VFB", "Push Result into 3ds Max VFB"),
            ("Save...", "Save Result to disk"),
            ("Copy", "Copy image to clipboard"),
            ("+ History", "Snapshot into History"),
        ]
        for label, tip in actions:
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("CompactBtn")
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, l=label: self._on_result_action(l))
            hl.addWidget(btn)

        for toggle_lbl in ("Original", "Render Size"):
            tb = QtWidgets.QPushButton(toggle_lbl)
            tb.setObjectName("CompactBtn")
            tb.setCheckable(True)
            tb.toggled.connect(lambda chk, l=toggle_lbl: self._notify(f"{l}: {'ON' if chk else 'OFF'}"))
            hl.addWidget(tb)

        return strip

    def _build_composer_dock(self) -> QtWidgets.QFrame:
        dock = QtWidgets.QFrame()
        dock.setObjectName("ComposerDock")
        dock.setMaximumWidth(880)
        dl = QtWidgets.QVBoxLayout(dock)
        dl.setContentsMargins(12, 8, 12, 9)
        dl.setSpacing(6)

        self.gen_progress_bar = QtWidgets.QProgressBar()
        self.gen_progress_bar.setRange(0, 100)
        self.gen_progress_bar.setValue(0)
        self.gen_progress_bar.setTextVisible(False)
        self.gen_progress_bar.setFixedHeight(4)
        self.gen_progress_bar.setVisible(False)
        dl.addWidget(self.gen_progress_bar)

        # Row 1: Mode & Generation Toggles + Cost (uncluttered)
        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(5)

        self.photoreal_btn = QtWidgets.QPushButton("Photoreal")
        self.photoreal_btn.setObjectName("CompactBtn")
        self.photoreal_btn.setCheckable(True)
        self.photoreal_btn.setChecked(True)
        self.photoreal_btn.toggled.connect(
            lambda chk: self.photoreal_btn.setText("Photoreal" if chk else "Raw Prompt")
        )

        clear_prompt_btn = QtWidgets.QPushButton("Clear")
        clear_prompt_btn.setObjectName("CompactBtn")
        clear_prompt_btn.clicked.connect(lambda: self.prompt_edit.clear())

        save_preset_btn = QtWidgets.QPushButton("Save Preset...")
        save_preset_btn.setObjectName("CompactBtn")
        save_preset_btn.clicked.connect(self._save_current_preset)

        self.think_combo = QtWidgets.QComboBox()
        self.think_combo.addItems(["Think: Off", "Think: Low", "Think: Med", "Think: High"])
        self.think_combo.setCurrentIndex(2)
        self.think_combo.currentIndexChanged.connect(self._update_cost_estimate)

        self.bg_combo = QtWidgets.QComboBox()
        self.bg_combo.addItems(["BG: Auto", "BG: Keep", "BG: Sky", "BG: Studio"])

        self.lock_align_btn = QtWidgets.QPushButton("Lock Align")
        self.lock_align_btn.setObjectName("CompactBtn")
        self.lock_align_btn.setCheckable(True)
        self.lock_align_btn.setChecked(True)

        self.chain_turn_btn = QtWidgets.QPushButton("Chain Turn")
        self.chain_turn_btn.setObjectName("CompactBtn")
        self.chain_turn_btn.setCheckable(True)

        self.cost_badge = QtWidgets.QLabel("Est $0.04 · $0.28")
        self.cost_badge.setObjectName("CostBadge")

        top_row.addWidget(self.photoreal_btn)
        top_row.addWidget(clear_prompt_btn)
        top_row.addWidget(save_preset_btn)
        top_row.addStretch(1)
        top_row.addWidget(self.think_combo)
        top_row.addWidget(self.bg_combo)
        top_row.addWidget(self.lock_align_btn)
        top_row.addWidget(self.chain_turn_btn)
        top_row.addWidget(self.cost_badge)
        dl.addLayout(top_row)

        # Row 2: Dedicated Queued Edit Chips Bar (full width, never squeezed)
        self.chips_row_widget = QtWidgets.QWidget()
        self.chips_layout = FlowLayout(margin=0, h_spacing=5, v_spacing=4)
        self.chips_row_widget.setLayout(self.chips_layout)
        dl.addWidget(self.chips_row_widget)

        # Row 3: Resizable Prompt + Enhance/Undo + Generate CTA
        mid_row = QtWidgets.QHBoxLayout()
        mid_row.setSpacing(8)

        self.prompt_edit = QtWidgets.QTextEdit()
        self.prompt_edit.setPlaceholderText(
            "Describe lighting, architectural materials, lens & mood — or click a Preset..."
        )
        self.prompt_edit.setPlainText(
            "Warm Mediterranean afternoon sunlight raking across honed travertine tiles, "
            "cognac leather modular sofa, reclaimed timber ceiling beams, architectural photography."
        )
        self.prompt_edit.setFixedHeight(56)
        mid_row.addWidget(self.prompt_edit, 1)

        util_col = QtWidgets.QVBoxLayout()
        util_col.setSpacing(4)
        self.enhance_btn = QtWidgets.QPushButton("✨ Enhance")
        self.enhance_btn.setObjectName("EnhanceBtn")
        self.enhance_btn.setFixedHeight(27)
        self.enhance_btn.clicked.connect(self._enhance_prompt)

        undo_row = QtWidgets.QHBoxLayout()
        undo_row.setSpacing(4)
        self.undo_prompt_btn = QtWidgets.QPushButton("Undo")
        self.undo_prompt_btn.setObjectName("CompactBtn")
        self.undo_prompt_btn.setFixedHeight(25)
        self.undo_prompt_btn.setEnabled(False)
        self.undo_prompt_btn.clicked.connect(self._undo_prompt)

        self.expand_prompt_btn = QtWidgets.QPushButton("⇕")
        self.expand_prompt_btn.setObjectName("CompactBtn")
        self.expand_prompt_btn.setFixedSize(28, 25)
        self.expand_prompt_btn.setToolTip("Expand / Collapse Prompt Box")
        self.expand_prompt_btn.clicked.connect(self._toggle_prompt_height)

        undo_row.addWidget(self.undo_prompt_btn, 1)
        undo_row.addWidget(self.expand_prompt_btn)
        util_col.addWidget(self.enhance_btn)
        util_col.addLayout(undo_row)
        mid_row.addLayout(util_col)

        cta_col = QtWidgets.QVBoxLayout()
        cta_col.setSpacing(4)
        self.generate_btn = QtWidgets.QPushButton("Generate Edits (3)")
        self.generate_btn.setObjectName("PrimaryCTA")
        self.generate_btn.setMinimumWidth(148)
        self.generate_btn.setFixedHeight(32)
        self.generate_btn.clicked.connect(self._start_generation)

        self.cancel_gen_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_gen_btn.setObjectName("DangerBtn")
        self.cancel_gen_btn.setFixedHeight(24)
        self.cancel_gen_btn.setEnabled(False)
        self.cancel_gen_btn.clicked.connect(self._cancel_generation)

        cta_col.addWidget(self.generate_btn)
        cta_col.addWidget(self.cancel_gen_btn)
        mid_row.addLayout(cta_col)
        dl.addLayout(mid_row)

        # Row 4: Bottom quick-pills row
        bot_row = QtWidgets.QHBoxLayout()
        bot_row.setSpacing(6)

        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.addItems(["Nano Banana 3", "Nano Banana Pro", "Flux ArchViz v2", "Imagen 4 Studio"])
        self.model_combo.currentIndexChanged.connect(self._update_cost_estimate)
        bot_row.addWidget(self.model_combo)

        bot_row.addWidget(self._vdivider())

        self.res_group = QtWidgets.QButtonGroup(self)
        self.res_group.setExclusive(True)
        for res in ("1K", "2K", "4K", "8K"):
            rb = QtWidgets.QPushButton(res)
            rb.setObjectName("CompactBtn")
            rb.setCheckable(True)
            if res == "2K":
                rb.setChecked(True)
            rb.clicked.connect(self._update_cost_estimate)
            self.res_group.addButton(rb)
            bot_row.addWidget(rb)

        bot_row.addWidget(self._vdivider())

        self.var_combo = QtWidgets.QComboBox()
        self.var_combo.addItems(["1x", "2x", "4x"])
        self.var_combo.currentIndexChanged.connect(self._update_cost_estimate)
        bot_row.addWidget(self.var_combo)

        self.batch_btn = QtWidgets.QPushButton("Batch")
        self.batch_btn.setObjectName("CompactBtn")
        self.batch_btn.clicked.connect(self._open_batch_cameras)
        bot_row.addWidget(self.batch_btn)

        bot_row.addStretch()
        self.status_lbl = QtWidgets.QLabel("Ready · Edit Studio active")
        self.status_lbl.setObjectName("MutedLabel")
        bot_row.addWidget(self.status_lbl)

        dl.addLayout(bot_row)
        return dock

    # -- Right Gallery Drawer ------------------------------------------------
    def _build_right_drawer(self) -> QtWidgets.QFrame:
        card = QtWidgets.QFrame()
        card.setObjectName("FloatingCard")
        card.setMinimumWidth(240)
        card.setMaximumWidth(340)

        outer = QtWidgets.QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        tab_bar = QtWidgets.QWidget()
        tl = QtWidgets.QHBoxLayout(tab_bar)
        tl.setContentsMargins(8, 7, 8, 6)
        tl.setSpacing(4)
        self.gallery_tab_group = QtWidgets.QButtonGroup(self)
        self.gallery_tab_group.setExclusive(True)
        for idx, tname in enumerate(("History", "Layers", "Presets")):
            tb = QtWidgets.QPushButton(tname)
            tb.setObjectName("TabPill")
            tb.setCheckable(True)
            if idx == 0:
                tb.setChecked(True)
            tb.clicked.connect(lambda _=False, i=idx: self.gallery_stack.setCurrentIndex(i))
            self.gallery_tab_group.addButton(tb)
            tl.addWidget(tb, 1)
        outer.addWidget(tab_bar)

        div = QtWidgets.QFrame()
        div.setObjectName("HDivider")
        outer.addWidget(div)

        self.gallery_stack = QtWidgets.QStackedWidget()
        self.gallery_stack.addWidget(self._build_history_tab())
        self.gallery_stack.addWidget(self._build_layers_tab())
        self.gallery_stack.addWidget(self._build_presets_tab())
        outer.addWidget(self.gallery_stack, 1)

        return card

    def _build_history_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(7)

        frow = QtWidgets.QHBoxLayout()
        frow.setSpacing(4)
        self.hist_filter = "all"
        self.hist_filter_group = QtWidgets.QButtonGroup(self)
        self.hist_filter_group.setExclusive(True)
        for label, key in (("All", "all"), ("★", "starred"), ("Layers", "layers"), ("Edits", "edits")):
            fb = QtWidgets.QPushButton(label)
            fb.setObjectName("CompactBtn")
            fb.setCheckable(True)
            if key == "all":
                fb.setChecked(True)
            fb.clicked.connect(lambda _=False, k=key: self._set_history_filter(k))
            self.hist_filter_group.addButton(fb)
            frow.addWidget(fb, 1)
        lay.addLayout(frow)

        self.hist_search = QtWidgets.QLineEdit()
        self.hist_search.setPlaceholderText("Filter history by prompt...")
        self.hist_search.textChanged.connect(lambda _t: self._rebuild_history_grid())
        lay.addWidget(self.hist_search)

        arow = QtWidgets.QHBoxLayout()
        arow.setSpacing(4)
        for albl in ("Load Img", "Load Prompt", "A|B"):
            ab = QtWidgets.QPushButton(albl)
            ab.setObjectName("CompactBtn")
            ab.clicked.connect(lambda _=False, l=albl: self._notify(f"History: {l}"))
            arow.addWidget(ab, 1)
        lay.addLayout(arow)

        scroll = QtWidgets.QScrollArea()
        self.hist_grid_host = QtWidgets.QWidget()
        self.hist_grid = QtWidgets.QGridLayout(self.hist_grid_host)
        self.hist_grid.setContentsMargins(0, 2, 2, 2)
        self.hist_grid.setSpacing(6)
        _configure_scroll(scroll, self.hist_grid_host)
        lay.addWidget(scroll, 1)

        self._rebuild_history_grid()
        return w

    def _build_layers_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)

        hdr = QtWidgets.QHBoxLayout()
        hdr.addWidget(self._section_label("SCENE LAYERS (6)"))
        hdr.addStretch()
        export_l = QtWidgets.QPushButton("Export PNGs")
        export_l.setObjectName("CompactBtn")
        export_l.clicked.connect(lambda: self._notify("Exported 6 cutout PNG layers"))
        hdr.addWidget(export_l)
        lay.addLayout(hdr)

        scroll = QtWidgets.QScrollArea()
        host = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(host)
        ll.setContentsMargins(0, 0, 2, 0)
        ll.setSpacing(6)

        layers_data = [
            ("Atmospheric Sunbeams", "Atmosphere", 100, True),
            ("Boucle Armchair", "Recolor", 100, True),
            ("Cognac Modular Sofa", "Cutout", 100, True),
            ("Walnut Sideboard", "Cutout", 100, True),
            ("Oak Ceiling Beams", "Structure", 100, True),
            ("Travertine Base", "Base", 100, True),
        ]
        for name, kind, op, vis in layers_data:
            card = QtWidgets.QFrame()
            card.setObjectName("SectionBox")
            cl = QtWidgets.QVBoxLayout(card)
            cl.setContentsMargins(8, 7, 8, 7)
            cl.setSpacing(5)

            top = QtWidgets.QHBoxLayout()
            eye = QtWidgets.QPushButton("👁")
            eye.setObjectName("CompactBtn")
            eye.setCheckable(True)
            eye.setChecked(vis)
            eye.setFixedWidth(28)

            nm = QtWidgets.QLabel(name)
            nm.setStyleSheet("font-weight: 600;")
            tag = QtWidgets.QLabel(kind)
            tag.setObjectName("MutedLabel")

            top.addWidget(eye)
            top.addWidget(nm, 1)
            top.addWidget(tag)
            cl.addLayout(top)

            bot = QtWidgets.QHBoxLayout()
            sl = QtWidgets.QSlider(Qt.Horizontal)
            sl.setRange(0, 100)
            sl.setValue(op)
            val_lbl = QtWidgets.QLabel(f"{op}%")
            val_lbl.setFixedWidth(34)
            val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            sl.valueChanged.connect(lambda v, l=val_lbl: l.setText(f"{v}%"))

            if "Sunbeams" in name:
                eye.toggled.connect(self._on_sunbeam_layer_toggle)
                sl.valueChanged.connect(
                    lambda v: (setattr(self.canvas, "layer_sunbeam_alpha", v / 100.0), self.canvas.update())
                )
            else:
                eye.toggled.connect(lambda chk, n=name: self._notify(f"Layer '{n}' {'shown' if chk else 'hidden'}"))

            bot.addWidget(QtWidgets.QLabel("Opacity"))
            bot.addWidget(sl, 1)
            bot.addWidget(val_lbl)
            cl.addLayout(bot)
            ll.addWidget(card)

        ll.addStretch()
        _configure_scroll(scroll, host)
        lay.addWidget(scroll, 1)
        return w

    def _build_presets_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)

        self.preset_search = QtWidgets.QLineEdit()
        self.preset_search.setPlaceholderText("Search lighting & style presets...")
        self.preset_search.textChanged.connect(lambda _t: self._rebuild_presets_list())
        lay.addWidget(self.preset_search)

        scroll = QtWidgets.QScrollArea()
        self.presets_host = QtWidgets.QWidget()
        self.presets_layout = QtWidgets.QVBoxLayout(self.presets_host)
        self.presets_layout.setContentsMargins(0, 0, 2, 0)
        self.presets_layout.setSpacing(7)
        _configure_scroll(scroll, self.presets_host)
        lay.addWidget(scroll, 1)

        self._rebuild_presets_list()
        return w

    # -----------------------------------------------------------------------
    # Dynamic Rebuilders & Helpers
    # -----------------------------------------------------------------------
    def _vdivider(self) -> QtWidgets.QFrame:
        d = QtWidgets.QFrame()
        d.setObjectName("VDivider")
        d.setFixedHeight(18)
        return d

    def _section_label(self, text: str) -> QtWidgets.QLabel:
        lbl = QtWidgets.QLabel(text)
        lbl.setObjectName("SectionTitle")
        return lbl

    def _rebuild_references(self) -> None:
        while self.ref_strip.count():
            item = self.ref_strip.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self.ref_title.setText(f"REFERENCES ({len(self._references)})")
        if not self._references:
            empty = QtWidgets.QLabel("No style/material refs")
            empty.setObjectName("MutedLabel")
            self.ref_strip.addWidget(empty)
        else:
            for ref in self._references:
                card = QtWidgets.QPushButton()
                card.setFixedSize(44, 44)
                card.setToolTip(ref["name"])
                c: QtGui.QColor = ref["color"]
                card.setStyleSheet(
                    f"background-color: {c.name()}; border: 1px solid {THEME['border_strong']}; border-radius: 7px;"
                )
                card.clicked.connect(lambda _=False, n=ref["name"]: self._notify(f"Reference selected: {n}"))
                self.ref_strip.addWidget(card)
        self.ref_strip.addStretch()

    def _rebuild_history_grid(self) -> None:
        while self.hist_grid.count():
            item = self.hist_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        q = self.hist_search.text().strip().lower() if hasattr(self, "hist_search") else ""
        filtered = []
        for item in self._history_items:
            if self.hist_filter == "starred" and not item["starred"]:
                continue
            if self.hist_filter in ("layers", "edits") and item["kind"] != self.hist_filter:
                continue
            if q and q not in item["label"].lower() and q not in item["prompt"].lower():
                continue
            filtered.append(item)

        for idx, item in enumerate(filtered):
            card = QtWidgets.QFrame()
            card.setObjectName("SectionBox")
            card.setMinimumWidth(0)
            cl = QtWidgets.QVBoxLayout(card)
            cl.setContentsMargins(5, 5, 5, 5)
            cl.setSpacing(4)

            thumb_btn = QtWidgets.QPushButton()
            thumb_btn.setFixedHeight(64)
            thumb_btn.setMinimumWidth(0)
            pix = make_variant_thumbnail(self.result_img, item["tint"], item["tag"])
            thumb_btn.setIcon(QtGui.QIcon(pix))
            thumb_btn.setIconSize(QtCore.QSize(84, 58))
            thumb_btn.setStyleSheet("padding: 0px; border-radius: 6px;")
            thumb_btn.clicked.connect(lambda _=False, it=item: self._load_history_item(it))
            cl.addWidget(thumb_btn)

            bot = QtWidgets.QHBoxLayout()
            bot.setSpacing(2)
            lbl = QtWidgets.QLabel(f"#{item['id']} {item['label']}")
            lbl.setStyleSheet("font-size: 10.5px; font-weight: 600;")
            lbl.setMinimumWidth(0)
            star_btn = QtWidgets.QPushButton("★" if item["starred"] else "☆")
            star_btn.setObjectName("CompactBtn")
            star_btn.setFixedSize(18, 18)
            star_btn.setStyleSheet(
                f"padding: 0px; color: {THEME['amber'] if item['starred'] else THEME['text_muted']}; border: none; background: transparent;"
            )
            star_btn.clicked.connect(lambda _=False, it=item: self._toggle_history_star(it))
            bot.addWidget(lbl, 1)
            bot.addWidget(star_btn)
            cl.addLayout(bot)

            self.hist_grid.addWidget(card, idx // 2, idx % 2)

        self.hist_grid.setColumnStretch(0, 1)
        self.hist_grid.setColumnStretch(1, 1)

    def _rebuild_presets_list(self) -> None:
        while self.presets_layout.count():
            item = self.presets_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        q = self.preset_search.text().strip().lower() if hasattr(self, "preset_search") else ""
        for p_item in self._presets:
            if q and q not in p_item["title"].lower() and q not in p_item["desc"].lower():
                continue
            btn = QtWidgets.QFrame()
            btn.setObjectName("SectionBox")
            bl = QtWidgets.QVBoxLayout(btn)
            bl.setContentsMargins(9, 8, 9, 8)
            bl.setSpacing(4)

            top = QtWidgets.QHBoxLayout()
            dot = QtWidgets.QLabel("●")
            dot.setStyleSheet(f"color: {p_item['accent']}; font-size: 11px;")
            title = QtWidgets.QLabel(p_item["title"])
            title.setStyleSheet("font-weight: 700;")
            apply_btn = QtWidgets.QPushButton("Use")
            apply_btn.setObjectName("CompactBtn")
            apply_btn.clicked.connect(lambda _=False, pr=p_item: self._apply_preset(pr))
            top.addWidget(dot)
            top.addWidget(title, 1)
            top.addWidget(apply_btn)
            bl.addLayout(top)

            desc = QtWidgets.QLabel(p_item["desc"])
            desc.setObjectName("MutedLabel")
            desc.setWordWrap(True)
            bl.addWidget(desc)
            self.presets_layout.addWidget(btn)

        self.presets_layout.addStretch()

    def _refresh_edit_chips(self) -> None:
        while self.chips_layout.count():
            item = self.chips_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        boxes = self.canvas.edit_boxes
        self.chips_row_widget.setVisible(self.canvas.edit_studio_active and len(boxes) > 0)

        for b in boxes:
            is_sel = b["id"] == self.canvas.selected_box_id
            chip = QtWidgets.QFrame()
            chip_bg = "rgba(226, 164, 79, 38)" if is_sel else THEME["elevated"]
            chip_bd = THEME["amber"] if is_sel else THEME["border_strong"]
            chip.setStyleSheet(
                f"background-color: {chip_bg}; border: 1px solid {chip_bd}; border-radius: 10px;"
            )
            cl = QtWidgets.QHBoxLayout(chip)
            cl.setContentsMargins(8, 2, 5, 2)
            cl.setSpacing(4)

            sel_btn = QtWidgets.QPushButton(f"#{b['id']} {b['label']} · {b['op']}")
            sel_btn.setStyleSheet("border: none; background: transparent; padding: 1px 2px; font-size: 11px;")
            sel_btn.clicked.connect(lambda _=False, bid=b["id"]: self._select_box_from_chip(bid))

            del_btn = QtWidgets.QPushButton("×")
            del_btn.setFixedSize(16, 16)
            del_btn.setStyleSheet(
                f"border: none; background: transparent; color: {THEME['text_dim']}; padding: 0px; font-weight: 700;"
            )
            del_btn.clicked.connect(lambda _=False, bid=b["id"]: self.canvas.remove_box(bid))

            cl.addWidget(sel_btn)
            cl.addWidget(del_btn)
            self.chips_layout.addWidget(chip)

        if self.canvas.edit_studio_active and boxes:
            self.generate_btn.setText(f"Generate Edits ({len(boxes)})")
        else:
            self.generate_btn.setText("Generate AI")

    # -----------------------------------------------------------------------
    # Signal Slots & Interactive Behaviors
    # -----------------------------------------------------------------------
    def _notify(self, msg: str) -> None:
        self.status_lbl.setText(msg)

    def _toggle_left_drawer(self, checked: bool) -> None:
        self.left_drawer.setVisible(checked)

    def _toggle_right_drawer(self, checked: bool) -> None:
        self.right_drawer.setVisible(checked)

    def _on_mask_toggled(self, checked: bool) -> None:
        self.canvas.mask_studio_active = checked
        if checked:
            self.edit_toggle_btn.setChecked(False)
            self.canvas.edit_studio_active = False
            self.ribbon_stack.setCurrentIndex(1)
            self.contextual_ribbon.setVisible(True)
            self._notify("Mask Studio active · Paint mask on canvas")
        else:
            self.contextual_ribbon.setVisible(self.edit_toggle_btn.isChecked())
        self._refresh_edit_chips()
        self.canvas.update()

    def _on_edit_toggled(self, checked: bool) -> None:
        self.canvas.edit_studio_active = checked
        if checked:
            self.mask_toggle_btn.setChecked(False)
            self.canvas.mask_studio_active = False
            self.ribbon_stack.setCurrentIndex(0)
            self.contextual_ribbon.setVisible(True)
            self._notify("Edit Studio active")
        else:
            self.contextual_ribbon.setVisible(self.mask_toggle_btn.isChecked())
        self._refresh_edit_chips()
        self.canvas.update()

    def _set_zoom_preset(self, fit: bool) -> None:
        self.fit_btn.setChecked(fit)
        self.zoom_100_btn.setChecked(not fit)
        self.canvas.set_fit_mode(fit)

    def _on_zoom_changed(self, zoom: float) -> None:
        self.fit_btn.setChecked(self.canvas.fit_mode)
        self.zoom_100_btn.setChecked(not self.canvas.fit_mode and abs(zoom - 1.0) < 0.05)

    def _set_edit_tool(self, tool: str) -> None:
        self.canvas.active_edit_tool = tool
        self._notify(f"Edit tool: {tool}")

    def _on_canvas_box_selected(self, _bid: int) -> None:
        self._refresh_edit_chips()
        self._sync_selected_box_editor()

    def _select_box_from_chip(self, bid: int) -> None:
        self.canvas.selected_box_id = bid
        self.canvas.update()
        self._refresh_edit_chips()
        self._sync_selected_box_editor()

    def _sync_selected_box_editor(self) -> None:
        box = self.canvas.get_selected_box()
        if box is None:
            self.box_tag_lbl.setText("No box selected")
            self.box_prompt_edit.clear()
            self.box_prompt_edit.setEnabled(False)
        else:
            self.box_tag_lbl.setText(f"#{box['id']} {box['label']}")
            self.box_prompt_edit.setEnabled(True)
            self.box_prompt_edit.setText(box["prompt"])

    def _apply_box_prompt(self) -> None:
        box = self.canvas.get_selected_box()
        if box is not None:
            box["prompt"] = self.box_prompt_edit.text().strip()
            self._notify(f"Updated #{box['id']} {box['label']} edit prompt")

    def _set_selected_op(self, op: str, color: Optional[str] = None) -> None:
        box = self.canvas.get_selected_box()
        if box is None:
            self._notify("Select or draw an Edit Box first")
            return
        box["op"] = op
        if color:
            box["color"] = color
        self._refresh_edit_chips()
        self.canvas.update()
        self._notify(f"Box #{box['id']} set to {op}")

    def _flip_selected_box(self) -> None:
        box = self.canvas.get_selected_box()
        if box:
            box["flip_h"] = not box["flip_h"]
            self.canvas.update()
            self._notify(f"Flipped #{box['id']} horizontally")

    def _rotate_selected_box(self, delta: int, reset: bool = False) -> None:
        box = self.canvas.get_selected_box()
        if box:
            box["angle"] = 0 if reset else (box["angle"] + delta) % 360
            self.canvas.update()

    def _on_analyze_scene(self) -> None:
        if not self.canvas.edit_boxes:
            self.canvas.add_edit_box("Boucle Chair", QtCore.QRectF(0.11, 0.67, 0.25, 0.24), "Recolor", "#C86D44")
            self.canvas.add_edit_box("Leather Sofa", QtCore.QRectF(0.35, 0.55, 0.54, 0.28), "Prompt", "#5BA4CF")
        self._notify("✦ Scene analyzed: architectural objects detected")

    def _update_swatch_style(self) -> None:
        self.recolor_swatch.setStyleSheet(
            f"background-color: {self._swatch_color.name()}; border: 1px solid #ECEEF2; border-radius: 5px;"
        )

    def _pick_recolor_swatch(self) -> None:
        color = QtWidgets.QColorDialog.getColor(self._swatch_color, self, "Pick Recolor Target")
        if color.isValid():
            self._swatch_color = color
            self._update_swatch_style()
            self._set_selected_op("Recolor", color.name())

    def _select_resolution(self, target: str) -> None:
        for btn in self.res_group.buttons():
            if btn.text() == target:
                btn.setChecked(True)
                break
        self._update_cost_estimate()
        self._notify(f"Resolution set to {target}")

    def _update_cost_estimate(self) -> None:
        res_btn = self.res_group.checkedButton()
        res = res_btn.text() if res_btn else "2K"
        res_cost = {"1K": 0.02, "2K": 0.04, "4K": 0.09, "8K": 0.18}.get(res, 0.04)
        mult = int(self.var_combo.currentText().replace("x", ""))
        est = res_cost * mult
        self.cost_badge.setText(f"Est ${est:.2f} · ${self._session_cost:.2f}")

    def _enhance_prompt(self) -> None:
        cur = self.prompt_edit.toPlainText().strip()
        self._prompt_history_stack.append(cur)
        self.undo_prompt_btn.setEnabled(True)
        enhanced = (
            (cur.rstrip(".") + ". ") if cur else ""
        ) + "Shot on 24mm tilt-shift architectural lens, physically accurate Corona bounce lighting, subtle dust motes in afternoon sunbeams, tactile material micro-roughness."
        self.prompt_edit.setPlainText(enhanced)
        self._notify("✨ Prompt enhanced with architectural cinematography")

    def _undo_prompt(self) -> None:
        if self._prompt_history_stack:
            self.prompt_edit.setPlainText(self._prompt_history_stack.pop())
            self.undo_prompt_btn.setEnabled(len(self._prompt_history_stack) > 0)
            self._notify("Prompt reverted")

    def _toggle_prompt_height(self) -> None:
        self._prompt_expanded = not self._prompt_expanded
        self.prompt_edit.setFixedHeight(120 if self._prompt_expanded else 56)

    def _save_current_preset(self) -> None:
        txt = self.prompt_edit.toPlainText().strip()
        if not txt:
            return
        self._presets.insert(
            0,
            {
                "title": f"Custom Preset #{len(self._presets) + 1}",
                "accent": THEME["amber"],
                "desc": txt[:75] + ("…" if len(txt) > 75 else ""),
                "prompt": txt,
            },
        )
        self._rebuild_presets_list()
        self._notify("Saved current prompt to Presets")

    def _start_generation(self) -> None:
        if self._is_generating:
            return
        self._is_generating = True
        self._gen_progress = 0
        self.gen_progress_bar.setValue(0)
        self.gen_progress_bar.setVisible(True)
        self.generate_btn.setEnabled(False)
        self.cancel_gen_btn.setEnabled(True)
        self._notify("Generating with Nano Banana 3...")
        self._gen_timer.start(45)

    def _tick_generation(self) -> None:
        self._gen_progress += 5
        self.gen_progress_bar.setValue(self._gen_progress)
        if self._gen_progress >= 100:
            self._gen_timer.stop()
            self._is_generating = False
            self.gen_progress_bar.setVisible(False)
            self.generate_btn.setEnabled(True)
            self.cancel_gen_btn.setEnabled(False)
            self._session_cost += 0.04
            self._update_cost_estimate()
            self._notify("Generation complete · Saved to History #144")

    def _cancel_generation(self) -> None:
        self._gen_timer.stop()
        self._is_generating = False
        self.gen_progress_bar.setVisible(False)
        self.generate_btn.setEnabled(True)
        self.cancel_gen_btn.setEnabled(False)
        self._notify("Generation cancelled")

    def _on_capture_action(self, action: str) -> None:
        if action == "Load...":
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Load Input Image", "", "Images (*.png *.jpg *.jpeg *.exr *.tif)"
            )
            if path:
                img = QtGui.QImage(path)
                if not img.isNull():
                    self.result_img = img
                    self.input_img = build_clay_input_image(img)
                    self.canvas.set_images(self.input_img, self.result_img)
                    self._notify(f"Loaded {os.path.basename(path)}")
        else:
            self._notify(f"3ds Max Capture: {action} ({self.source_combo.currentText()})")

    def _on_ref_action(self, action: str) -> None:
        if action in ("Add...", "Paste"):
            palette = [QtGui.QColor("#4F7362"), QtGui.QColor("#7E6B5D"), QtGui.QColor("#3E4A59")]
            idx = len(self._references) % len(palette)
            self._references.append({"name": f"Material Ref #{len(self._references) + 1}", "color": palette[idx]})
            self._rebuild_references()
            self._notify(f"Reference {action.rstrip('.')}ed")
        elif action == "Remove" and self._references:
            self._references.pop()
            self._rebuild_references()
        elif action == "Clear":
            self._references.clear()
            self._rebuild_references()

    def _on_result_action(self, action: str) -> None:
        if action == "+ History":
            new_id = self._history_items[0]["id"] + 1
            self._history_items.insert(
                0,
                {
                    "id": new_id,
                    "label": "Snapshot",
                    "tag": "2K",
                    "starred": False,
                    "kind": "all",
                    "tint": QtGui.QColor("#E2A44F"),
                    "prompt": self.prompt_edit.toPlainText().strip(),
                },
            )
            self._rebuild_history_grid()
        self._notify(f"Result action: {action}")

    def _set_history_filter(self, key: str) -> None:
        self.hist_filter = key
        self._rebuild_history_grid()

    def _toggle_history_star(self, item: Dict) -> None:
        item["starred"] = not item["starred"]
        self._rebuild_history_grid()

    def _load_history_item(self, item: Dict) -> None:
        self.prompt_edit.setPlainText(item["prompt"])
        self._notify(f"Loaded History #{item['id']} · {item['label']}")

    def _apply_preset(self, preset: Dict) -> None:
        self.prompt_edit.setPlainText(preset["prompt"])
        self._notify(f"Applied preset: {preset['title']}")

    def _on_sunbeam_layer_toggle(self, checked: bool) -> None:
        self.canvas.layer_sunbeam_alpha = 1.0 if checked else 0.25
        self.canvas.update()

    def _open_settings(self) -> None:
        _exec_dialog(SettingsDialog(self))

    def _open_contour_settings(self) -> None:
        _exec_dialog(ContourSettingsDialog(self))

    def _open_batch_cameras(self) -> None:
        cams = [self.cam_combo.itemText(i) for i in range(self.cam_combo.count())]
        if _exec_dialog(BatchCamerasDialog(cams, self)) == QtWidgets.QDialog.Accepted:
            self._notify("Batch camera render queued")

    def _open_help(self) -> None:
        QtWidgets.QMessageBox.information(
            self,
            "Portal AI v1.30 — Concept B HUD",
            "Concept B: Canvas-First Floating HUD\n\n"
            "• Drag the A|B divider anywhere on the canvas to compare Clay+Contours vs AI Result.\n"
            "• Toggle 'Edit' for Nano Banana 3 object boxes (click to select, or pick 'Box' to draw new ones).\n"
            "• Toggle 'Mask' to paint or erase regional masks directly on the preview.\n"
            "• Use '◀ Scene' and 'Gallery ▶' in the top pill bar to collapse drawers into full theater mode.\n"
            "• Mouse wheel zooms; double-click resets to Fit.",
        )


# ---------------------------------------------------------------------------
# Entrypoint (3ds Max & Standalone Safe)
# ---------------------------------------------------------------------------
def launch() -> PortalConceptBWindow:
    """Create and display the Concept B prototype window safely inside 3ds Max or standalone."""
    global _WINDOW

    parent = None
    try:
        import qtmax  # type: ignore

        parent = qtmax.GetQMaxMainWindow()
    except Exception:
        parent = None

    if _WINDOW is not None:
        try:
            _WINDOW.close()
            _WINDOW.deleteLater()
        except Exception:
            pass

    _WINDOW = PortalConceptBWindow(parent=parent)
    _WINDOW.show()
    _WINDOW.raise_()
    _WINDOW.activateWindow()
    return _WINDOW


if __name__ == "__main__":
    app = QtWidgets.QApplication.instance()
    created_app = app is None
    if app is None:
        app = QtWidgets.QApplication(sys.argv)
    win = launch()
    if created_app:
        sys.exit(app.exec() if hasattr(app, "exec") else app.exec_())
