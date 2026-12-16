"""
Portal AI v1.30 — UI Prototype: Concept A (Nordic Matte Studio)
Figma / Linear-inspired deep matte graphite workspace for Autodesk 3ds Max.

Self-contained prototype (stdlib + PySide6 with PySide2 fallback).
Zero imports from production `portal_ai`.
"""

from __future__ import annotations

import math
import os
import sys
from typing import Callable, Dict, List, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
    from PySide6.QtGui import (
        QAction,
        QColor,
        QCursor,
        QFont,
        QFontMetrics,
        QIcon,
        QImage,
        QKeySequence,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QShortcut,
    )

    PYSIDE_VERSION = 6
except ImportError:  # pragma: no cover - PySide2 fallback for older 3ds Max
    from PySide2 import QtCore, QtGui, QtWidgets
    from PySide2.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
    from PySide2.QtGui import (
        QColor,
        QCursor,
        QFont,
        QFontMetrics,
        QIcon,
        QImage,
        QKeySequence,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
    )
    from PySide2.QtWidgets import QAction, QShortcut

    PYSIDE_VERSION = 2


# ---------------------------------------------------------------------------
# Constants & Palette (Nordic Matte Studio)
# ---------------------------------------------------------------------------

SAMPLE_IMAGE_PATH = (
    r"C:\Users\PC\.gemini\antigravity\brain\fd9c005e-e042-4a31-b6cc-9ab7e025d7e2"
    r"\.user_uploaded\media_1796808139627_75b1b763.jpg"
)

PALETTE = {
    "bg_canvas": "#141518",
    "bg_rail": "#181A1E",
    "bg_panel": "#1C1E22",
    "bg_card": "#23262C",
    "bg_input": "#17191D",
    "bg_hover": "#2A2E36",
    "bg_active": "#323741",
    "border": "#2E323A",
    "border_strong": "#3E4450",
    "text_primary": "#ECEEF2",
    "text_secondary": "#9DA3AE",
    "text_muted": "#6D737E",
    "cta_bg": "#F3F1EC",
    "cta_hover": "#FFFFFF",
    "cta_pressed": "#DFDDD6",
    "cta_text": "#141518",
    "accent_sage": "#689F84",
    "accent_terracotta": "#C46D4E",
    "accent_slate": "#6D8EB5",
    "accent_amber": "#C9A25E",
    "danger": "#B85C5C",
}

_WINDOW: Optional["NordicStudioWindow"] = None


def _exec_dialog(dialog: QtWidgets.QDialog) -> int:
    """Execute a QDialog compatibly across PySide6 and PySide2."""
    return dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()


def _event_pos(event: QtGui.QMouseEvent) -> QPoint:
    """Extract QPoint from mouse events compatibly across PySide6/PySide2."""
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


def _get_3dsmax_main_window() -> Optional[QtWidgets.QWidget]:
    """Return 3ds Max QMainWindow if running inside 3ds Max, else None."""
    try:
        import qtmax  # type: ignore

        return qtmax.GetQMaxMainWindow()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Crisp Procedural Vector Icons (Zero external asset dependency)
# ---------------------------------------------------------------------------


def make_icon(kind: str, color: str = "#9DA3AE", size: int = 18) -> QIcon:
    """Paint a crisp geometric monochrome icon into a QIcon."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    s = float(size)
    m = 3.0

    if kind == "camera":
        p.drawRoundedRect(QRectF(2.5, 5.0, s - 5.0, s - 8.0), 2.0, 2.0)
        p.drawLine(QPointF(6.0, 5.0), QPointF(7.2, 3.0))
        p.drawLine(QPointF(7.2, 3.0), QPointF(s - 7.2, 3.0))
        p.drawLine(QPointF(s - 7.2, 3.0), QPointF(s - 6.0, 5.0))
        p.drawEllipse(QPointF(s / 2.0, s / 2.0 + 1.0), 2.7, 2.7)
    elif kind == "sparkle":
        cx, cy = s / 2.0, s / 2.0
        path = QPainterPath()
        r_out = 6.2
        r_in = 1.9
        for i in range(8):
            ang = i * math.pi / 4.0 - math.pi / 2.0
            r = r_out if i % 2 == 0 else r_in
            pt = QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r)
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "refs":
        p.drawRoundedRect(QRectF(2.5, 4.5, 9.5, 9.5), 1.6, 1.6)
        p.drawLine(QPointF(6.5, 2.5), QPointF(14.0, 2.5))
        p.drawLine(QPointF(14.0, 2.5), QPointF(14.0, 10.5))
        p.drawEllipse(QPointF(5.5, 7.8), 1.1, 1.1)
        p.drawLine(QPointF(4.0, 12.0), QPointF(7.2, 9.2))
        p.drawLine(QPointF(7.2, 9.2), QPointF(10.5, 11.8))
    elif kind == "output":
        p.drawRoundedRect(QRectF(3.0, 3.0, s - 6.0, s - 6.0), 2.0, 2.0)
        p.drawLine(QPointF(s / 2.0, 11.5), QPointF(s / 2.0, 5.5))
        p.drawLine(QPointF(s / 2.0 - 2.8, 8.2), QPointF(s / 2.0, 5.5))
        p.drawLine(QPointF(s / 2.0 + 2.8, 8.2), QPointF(s / 2.0, 5.5))
    elif kind == "settings":
        cx, cy = s / 2.0, s / 2.0
        p.drawEllipse(QPointF(cx, cy), 2.4, 2.4)
        for i in range(8):
            ang = i * math.pi / 4.0
            p.drawLine(
                QPointF(cx + math.cos(ang) * 4.3, cy + math.sin(ang) * 4.3),
                QPointF(cx + math.cos(ang) * 6.3, cy + math.sin(ang) * 6.3),
            )
    elif kind == "help":
        p.drawEllipse(QRectF(2.5, 2.5, s - 5.0, s - 5.0))
        f = QFont("Segoe UI", 9, QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "?")
    elif kind == "panel_left":
        p.drawRoundedRect(QRectF(2.5, 3.5, s - 5.0, s - 7.0), 1.8, 1.8)
        p.drawLine(QPointF(6.5, 3.5), QPointF(6.5, s - 3.5))
    elif kind == "panel_right":
        p.drawRoundedRect(QRectF(2.5, 3.5, s - 5.0, s - 7.0), 1.8, 1.8)
        p.drawLine(QPointF(s - 6.5, 3.5), QPointF(s - 6.5, s - 3.5))
    elif kind == "mask":
        p.drawEllipse(QRectF(3.0, 3.0, s - 6.0, s - 6.0))
        p.drawLine(QPointF(m + 2.0, s - m - 2.0), QPointF(s - m - 2.0, m + 2.0))
    elif kind == "edit":
        p.drawLine(QPointF(4.0, s - 4.0), QPointF(12.8, 5.2))
        p.drawLine(QPointF(10.8, 3.6), QPointF(14.4, 7.2))
    else:
        p.drawRect(QRectF(4, 4, s - 8, s - 8))

    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------------------
# Wrapping FlowLayout for Edit Chips & Studio Toolbars
# ---------------------------------------------------------------------------


class FlowLayout(QtWidgets.QLayout):
    """Standard Qt wrapping flow layout for chips and compact toolbars."""

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        margin: int = 0,
        h_spacing: int = 6,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: List[QtWidgets.QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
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

    def expandingDirections(self) -> Qt.Orientations:
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        l, t, r, b = self.getContentsMargins()
        size += QSize(l + r, t + b)
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        l, t, r, b = self.getContentsMargins()
        eff = rect.adjusted(l, t, -r, -b)
        x = eff.x()
        y = eff.y()
        line_h = 0

        for item in self._items:
            wid = item.widget()
            if wid is not None and not wid.isVisible():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_h = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))

            x = next_x
            line_h = max(line_h, hint.height())

        return y + line_h - rect.y() + b


# ---------------------------------------------------------------------------
# Architectural Image Loader & Clay-Input Generator
# ---------------------------------------------------------------------------


def _paint_architectural_fallback(width: int = 1200, height: int = 800) -> QPixmap:
    """Paint a warm Nordic architectural interior scene if sample image is absent."""
    pm = QPixmap(width, height)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    # Warm sunlit wall & ceiling gradient
    wall_grad = QLinearGradient(0, 0, width, height)
    wall_grad.setColorAt(0.0, QColor("#DDD6CA"))
    wall_grad.setColorAt(0.55, QColor("#C8BEB0"))
    wall_grad.setColorAt(1.0, QColor("#9F9588"))
    p.fillRect(0, 0, width, height, wall_grad)

    # Floor plane
    floor_grad = QLinearGradient(0, height * 0.65, 0, height)
    floor_grad.setColorAt(0.0, QColor("#8D7862"))
    floor_grad.setColorAt(1.0, QColor("#614F3E"))
    p.fillRect(QRectF(0, height * 0.65, width, height * 0.35), floor_grad)

    # Tall sunlit window on left
    p.fillRect(QRectF(90, 80, 290, 440), QColor("#F3EFE6"))
    p.setPen(QPen(QColor("#4D4842"), 6))
    p.drawRect(QRectF(90, 80, 290, 440))
    p.drawLine(QPointF(235, 80), QPointF(235, 520))

    # Sunbeam cast on floor
    beam = QPainterPath()
    beam.moveTo(90, 520)
    beam.lineTo(380, 520)
    beam.lineTo(740, height)
    beam.lineTo(220, height)
    beam.closeSubpath()
    p.fillPath(beam, QColor(255, 244, 222, 65))

    # Minimalist Sofa
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#B6856C"))
    p.drawRoundedRect(QRectF(470, 440, 420, 120), 14, 14)
    p.setBrush(QColor("#A37058"))
    p.drawRoundedRect(QRectF(485, 390, 390, 68), 10, 10)

    # Lounge Chair
    p.setBrush(QColor("#D8D1C5"))
    p.drawRoundedRect(QRectF(230, 470, 165, 110), 12, 12)
    p.setBrush(QColor("#6E543D"))
    p.drawRect(QRectF(255, 578, 12, 42))
    p.drawRect(QRectF(360, 578, 12, 42))

    # Low Coffee Table + Vase
    p.setBrush(QColor("#5C4838"))
    p.drawRoundedRect(QRectF(520, 585, 260, 26), 6, 6)
    p.setBrush(QColor("#3E3B37"))
    p.drawRoundedRect(QRectF(615, 540, 36, 46), 8, 8)

    # Framed wall art
    p.setBrush(QColor("#F2EFE9"))
    p.setPen(QPen(QColor("#544E46"), 4))
    p.drawRect(QRectF(575, 155, 190, 160))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#C46D4E"))
    p.drawEllipse(QPointF(670, 235), 42, 42)

    p.end()
    return pm


def build_studio_pixmaps() -> tuple[QPixmap, QPixmap]:
    """Load temp architectural image as Result and synthesize a clay Input version."""
    if os.path.exists(SAMPLE_IMAGE_PATH):
        raw = QPixmap(SAMPLE_IMAGE_PATH)
        if not raw.isNull():
            if raw.width() > 1600 or raw.height() > 1600:
                raw = raw.scaled(1600, 1600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            result_pm = raw
        else:
            result_pm = _paint_architectural_fallback()
    else:
        result_pm = _paint_architectural_fallback()

    # Create cool desaturated clay/shaded Input pass from Result
    gray_img = result_pm.toImage().convertToFormat(QImage.Format_Grayscale8)
    clay_img = gray_img.convertToFormat(QImage.Format_ARGB32)

    input_pm = QPixmap.fromImage(clay_img)
    p = QPainter(input_pm)
    # Cool architectural clay wash + subtle viewport wireframe grid hint
    p.fillRect(input_pm.rect(), QColor(186, 194, 208, 48))
    p.setPen(QPen(QColor(255, 255, 255, 16), 1))
    step = max(48, input_pm.width() // 18)
    for x in range(0, input_pm.width(), step):
        p.drawLine(x, 0, x, input_pm.height())
    for y in range(0, input_pm.height(), step):
        p.drawLine(0, y, input_pm.width(), y)
    p.end()

    return input_pm, result_pm


# ---------------------------------------------------------------------------
# Interactive Preview Canvas (Input / Result / A|B / Ghost + Edit Boxes + Mask)
# ---------------------------------------------------------------------------


class InteractivePreviewCanvas(QtWidgets.QWidget):
    """Interactive architectural preview canvas with split compare, boxes, and mask paint."""

    editBoxSelected = Signal(int)
    editBoxAdded = Signal(QRectF)
    editBoxMoved = Signal(int, QPointF)
    zoomChanged = Signal(int)
    statusHint = Signal(str)

    def __init__(
        self,
        input_pm: QPixmap,
        result_pm: QPixmap,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumSize(260, 200)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        self._input_pm = input_pm
        self._result_pm = result_pm

        # View state
        self._view_mode = "A|B"  # "Input" | "Result" | "A|B" | "Ghost"
        self._split_ratio = 0.52
        self._ghost_opacity = 0.50
        self._fit_mode = True
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)

        # Drag / Interaction state
        self._dragging_split = False
        self._panning = False
        self._last_mouse = QPoint()

        # Edit Studio overlay
        self._show_boxes = True
        self._active_tool = "Click"  # Click, Box, Move, Brush, Erase
        self._selected_edit_id = 1
        self._edit_boxes: List[dict] = [
            {
                "id": 1,
                "label": "#1 Move",
                "color": "#689F84",
                "rect": QRectF(0.16, 0.52, 0.20, 0.28),
                "rotation": 0,
            },
            {
                "id": 2,
                "label": "#2 Recolor #C46D4E",
                "color": "#C46D4E",
                "rect": QRectF(0.41, 0.48, 0.34, 0.25),
                "rotation": 0,
            },
            {
                "id": 3,
                "label": "#3 Prompt: oak chair",
                "color": "#6D8EB5",
                "rect": QRectF(0.68, 0.20, 0.19, 0.24),
                "rotation": 0,
            },
        ]
        self._box_draw_start: Optional[QPointF] = None
        self._box_draw_current: Optional[QPointF] = None
        self._moving_box_idx: Optional[int] = None
        self._move_last_norm: Optional[QPointF] = None

        # Mask Studio overlay
        self._mask_mode_open = False
        self._show_mask = True
        self._brush_size = 28
        self._brush_feather = 20
        self._mask_img = QImage(
            self._input_pm.size(), QImage.Format_ARGB32_Premultiplied
        )
        self._mask_img.fill(Qt.transparent)
        self._seed_demo_mask()
        self._mask_undo_stack: List[QImage] = []
        self._mask_redo_stack: List[QImage] = []
        self._painting_mask = False
        self._cursor_pos: Optional[QPoint] = None

    def _seed_demo_mask(self) -> None:
        """Paint a subtle initial mask stroke around the sofa region."""
        p = QPainter(self._mask_img)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(196, 109, 78, 120))
        w, h = self._mask_img.width(), self._mask_img.height()
        p.drawRoundedRect(QRectF(w * 0.43, h * 0.51, w * 0.30, h * 0.20), 28, 28)
        p.end()

    # -- Public API ---------------------------------------------------------

    def set_pixmaps(self, input_pm: QPixmap, result_pm: QPixmap) -> None:
        self._input_pm = input_pm
        self._result_pm = result_pm
        self.update()

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        self.update()

    def view_mode(self) -> str:
        return self._view_mode

    def set_show_boxes(self, show: bool) -> None:
        self._show_boxes = show
        self.update()

    def set_active_tool(self, tool: str) -> None:
        self._active_tool = tool
        if tool in ("Brush", "Erase"):
            self.setCursor(Qt.CrossCursor)
        elif tool == "Box":
            self.setCursor(Qt.CrossCursor)
        elif tool == "Move":
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.setCursor(Qt.ArrowCursor)
        self.update()

    def set_mask_panel_open(self, open_: bool) -> None:
        self._mask_mode_open = open_
        self.update()

    def set_show_mask(self, show: bool) -> None:
        self._show_mask = show
        self.update()

    def set_brush_size(self, size: int) -> None:
        self._brush_size = max(4, size)
        self.update()

    def set_brush_feather(self, feather: int) -> None:
        self._brush_feather = feather

    def set_ghost_opacity(self, alpha: float) -> None:
        self._ghost_opacity = max(0.0, min(1.0, alpha))
        self.update()

    def set_edit_boxes(self, boxes: List[dict], selected_id: Optional[int] = None) -> None:
        self._edit_boxes = boxes
        if selected_id is not None:
            self._selected_edit_id = selected_id
        self.update()

    def set_selected_edit_id(self, edit_id: int) -> None:
        self._selected_edit_id = edit_id
        self.update()

    def zoom_fit(self) -> None:
        self._fit_mode = True
        self._pan = QPointF(0.0, 0.0)
        self.zoomChanged.emit(self.current_zoom_percent())
        self.update()

    def zoom_100(self) -> None:
        self._fit_mode = False
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.zoomChanged.emit(100)
        self.update()

    def zoom_step(self, factor: float) -> None:
        if self._fit_mode:
            self._zoom = self._compute_fit_scale()
            self._fit_mode = False
        self._zoom = max(0.15, min(4.0, self._zoom * factor))
        self.zoomChanged.emit(self.current_zoom_percent())
        self.update()

    def current_zoom_percent(self) -> int:
        scale = self._compute_fit_scale() if self._fit_mode else self._zoom
        return int(round(scale * 100))

    def mask_undo(self) -> None:
        if self._mask_undo_stack:
            self._mask_redo_stack.append(self._mask_img.copy())
            self._mask_img = self._mask_undo_stack.pop()
            self.update()

    def mask_redo(self) -> None:
        if self._mask_redo_stack:
            self._mask_undo_stack.append(self._mask_img.copy())
            self._mask_img = self._mask_redo_stack.pop()
            self.update()

    def mask_clear(self) -> None:
        self._mask_undo_stack.append(self._mask_img.copy())
        self._mask_redo_stack.clear()
        self._mask_img.fill(Qt.transparent)
        self.update()

    def mask_invert(self) -> None:
        self._mask_undo_stack.append(self._mask_img.copy())
        self._mask_redo_stack.clear()
        inv = QImage(self._mask_img.size(), QImage.Format_ARGB32_Premultiplied)
        inv.fill(QColor(196, 109, 78, 125))
        p = QPainter(inv)
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        p.drawImage(0, 0, self._mask_img)
        p.end()
        self._mask_img = inv
        self.update()

    # -- Geometry Helpers ---------------------------------------------------

    def _compute_fit_scale(self) -> float:
        pm = self._result_pm
        if pm.isNull() or pm.width() == 0 or pm.height() == 0:
            return 1.0
        pad = 36.0
        avail_w = max(80.0, self.width() - pad)
        avail_h = max(80.0, self.height() - pad)
        return min(avail_w / pm.width(), avail_h / pm.height())

    def _image_rect(self) -> QRectF:
        pm = self._result_pm
        scale = self._compute_fit_scale() if self._fit_mode else self._zoom
        w = pm.width() * scale
        h = pm.height() * scale
        cx = self.width() / 2.0 + self._pan.x()
        cy = self.height() / 2.0 + self._pan.y()
        return QRectF(cx - w / 2.0, cy - h / 2.0, w, h)

    def _widget_to_norm(self, pt: QPointF, img_rect: QRectF) -> QPointF:
        nx = (pt.x() - img_rect.left()) / max(1.0, img_rect.width())
        ny = (pt.y() - img_rect.top()) / max(1.0, img_rect.height())
        return QPointF(max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))

    # -- Painting -----------------------------------------------------------

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # Deep matte graphite studio background + subtle dot grid
        p.fillRect(self.rect(), QColor(PALETTE["bg_canvas"]))
        p.setPen(QColor(255, 255, 255, 14))
        grid = 28
        for gx in range(14, self.width(), grid):
            for gy in range(14, self.height(), grid):
                p.drawPoint(gx, gy)

        img_rect = self._image_rect()

        # Subtle elevation frame under image
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawRoundedRect(img_rect.adjusted(-2, 4, 2, 8), 6, 6)

        # Render image according to view mode
        if self._view_mode == "Input":
            p.drawPixmap(img_rect, self._input_pm, QRectF(self._input_pm.rect()))
        elif self._view_mode == "Result":
            p.drawPixmap(img_rect, self._result_pm, QRectF(self._result_pm.rect()))
        elif self._view_mode == "Ghost":
            p.drawPixmap(img_rect, self._input_pm, QRectF(self._input_pm.rect()))
            p.setOpacity(self._ghost_opacity)
            p.drawPixmap(img_rect, self._result_pm, QRectF(self._result_pm.rect()))
            p.setOpacity(1.0)
        elif self._view_mode == "A|B":
            split_x = img_rect.left() + img_rect.width() * self._split_ratio
            # Left side = Input
            p.save()
            p.setClipRect(QRectF(img_rect.left(), img_rect.top(), split_x - img_rect.left(), img_rect.height()))
            p.drawPixmap(img_rect, self._input_pm, QRectF(self._input_pm.rect()))
            p.restore()
            # Right side = Result
            p.save()
            p.setClipRect(QRectF(split_x, img_rect.top(), img_rect.right() - split_x, img_rect.height()))
            p.drawPixmap(img_rect, self._result_pm, QRectF(self._result_pm.rect()))
            p.restore()

            # Split divider line & grab handle
            p.setPen(QPen(QColor(PALETTE["cta_bg"]), 1.5))
            p.drawLine(QPointF(split_x, img_rect.top()), QPointF(split_x, img_rect.bottom()))
            cy = img_rect.center().y()
            p.setBrush(QColor(PALETTE["bg_panel"]))
            p.setPen(QPen(QColor(PALETTE["cta_bg"]), 1.5))
            p.drawEllipse(QPointF(split_x, cy), 14, 14)
            p.setPen(QPen(QColor(PALETTE["cta_bg"]), 1.4))
            p.drawLine(QPointF(split_x - 6, cy), QPointF(split_x - 3, cy - 3))
            p.drawLine(QPointF(split_x - 6, cy), QPointF(split_x - 3, cy + 3))
            p.drawLine(QPointF(split_x + 6, cy), QPointF(split_x + 3, cy - 3))
            p.drawLine(QPointF(split_x + 6, cy), QPointF(split_x + 3, cy + 3))

        # Subtle 1px border around canvas frame
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(PALETTE["border_strong"]), 1))
        p.drawRect(img_rect)

        # Mask overlay
        if self._show_mask and (self._mask_mode_open or self._active_tool in ("Brush", "Erase")):
            p.drawImage(img_rect, self._mask_img)

        # Edit boxes overlay (visible on Input, A|B left/full, or whenever Show Boxes is on in Input/Edit)
        if self._show_boxes and self._view_mode in ("Input", "A|B", "Ghost"):
            self._paint_edit_boxes(p, img_rect)

        # Live drawing box
        if self._box_draw_start and self._box_draw_current:
            r = QRectF(self._box_draw_start, self._box_draw_current).normalized()
            p.setPen(QPen(QColor(PALETTE["cta_bg"]), 1.5, Qt.DashLine))
            p.setBrush(QColor(243, 241, 236, 26))
            p.drawRect(r)

        # Brush cursor circle when painting mask
        if self._cursor_pos and self._active_tool in ("Brush", "Erase") and img_rect.contains(self._cursor_pos):
            scale = img_rect.width() / max(1.0, float(self._input_pm.width()))
            radius = max(4.0, (self._brush_size * scale) / 2.0)
            p.setBrush(Qt.NoBrush)
            col = QColor(PALETTE["accent_terracotta"] if self._active_tool == "Brush" else "#E2E4EA")
            p.setPen(QPen(col, 1.3))
            p.drawEllipse(QPointF(self._cursor_pos), radius, radius)

        # Corner badges
        self._paint_corner_badges(p, img_rect)
        p.end()

    def _paint_edit_boxes(self, p: QPainter, img_rect: QRectF) -> None:
        font = QFont("Segoe UI", 9, QFont.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)

        for box in self._edit_boxes:
            nr: QRectF = box["rect"]
            r = QRectF(
                img_rect.left() + nr.left() * img_rect.width(),
                img_rect.top() + nr.top() * img_rect.height(),
                nr.width() * img_rect.width(),
                nr.height() * img_rect.height(),
            )
            col = QColor(box["color"])
            selected = box["id"] == self._selected_edit_id

            fill_col = QColor(col)
            fill_col.setAlpha(44 if selected else 24)
            p.setBrush(fill_col)
            p.setPen(QPen(col, 2.2 if selected else 1.4))
            p.drawRoundedRect(r, 4, 4)

            # Corner handles when selected
            if selected:
                p.setBrush(QColor(PALETTE["cta_bg"]))
                p.setPen(QPen(QColor("#141518"), 1))
                for corner in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                    p.drawRect(QRectF(corner.x() - 3.5, corner.y() - 3.5, 7, 7))

            # Crisp label tag
            label = box["label"]
            tw = fm.horizontalAdvance(label) + 14
            th = 20
            tag_rect = QRectF(r.left(), max(img_rect.top() + 4, r.top() - th - 4), tw, th)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 21, 24, 225))
            p.drawRoundedRect(tag_rect, 4, 4)
            p.setPen(QPen(col, 1))
            p.drawRoundedRect(tag_rect, 4, 4)
            p.setPen(QColor(PALETTE["text_primary"]))
            p.drawText(tag_rect, Qt.AlignCenter, label)

    def _paint_corner_badges(self, p: QPainter, img_rect: QRectF) -> None:
        font = QFont("Segoe UI", 9, QFont.Medium)
        p.setFont(font)
        fm = QFontMetrics(font)

        def draw_pill(x: float, y: float, text: str, dot_color: Optional[str] = None) -> None:
            tw = fm.horizontalAdvance(text) + (26 if dot_color else 16)
            rect = QRectF(x, y, tw, 22)
            p.setPen(QPen(QColor(PALETTE["border_strong"]), 1))
            p.setBrush(QColor(20, 21, 24, 210))
            p.drawRoundedRect(rect, 5, 5)
            tx = x + 8
            if dot_color:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(dot_color))
                p.drawEllipse(QPointF(x + 11, y + 11), 3.2, 3.2)
                tx += 10
            p.setPen(QColor(PALETTE["text_primary"]))
            p.drawText(QRectF(tx, y, tw - (tx - x), 22), Qt.AlignVCenter | Qt.AlignLeft, text)

        if self._view_mode == "Input":
            draw_pill(img_rect.left() + 10, img_rect.top() + 10, "INPUT · V-Ray Clay", PALETTE["accent_slate"])
        elif self._view_mode == "Result":
            draw_pill(img_rect.left() + 10, img_rect.top() + 10, "RESULT · Nano Banana 3", PALETTE["accent_sage"])
        elif self._view_mode == "A|B":
            draw_pill(img_rect.left() + 10, img_rect.top() + 10, "INPUT", PALETTE["accent_slate"])
            right_label = "RESULT · Nano Banana 3"
            rw = fm.horizontalAdvance(right_label) + 26
            draw_pill(img_rect.right() - rw - 10, img_rect.top() + 10, right_label, PALETTE["accent_sage"])
        elif self._view_mode == "Ghost":
            pct = int(round(self._ghost_opacity * 100))
            draw_pill(img_rect.left() + 10, img_rect.top() + 10, f"GHOST BLEND · {pct}%", PALETTE["accent_amber"])

    # -- Mouse & Wheel Events -----------------------------------------------

    def _paint_mask_stroke(self, pos: QPointF, img_rect: QRectF) -> None:
        if not img_rect.contains(pos):
            return
        nx = (pos.x() - img_rect.left()) / max(1.0, img_rect.width())
        ny = (pos.y() - img_rect.top()) / max(1.0, img_rect.height())
        ix = nx * self._mask_img.width()
        iy = ny * self._mask_img.height()

        p = QPainter(self._mask_img)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        if self._active_tool == "Erase":
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.setBrush(Qt.transparent)
        else:
            p.setBrush(QColor(196, 109, 78, 125))
        r = self._brush_size / 2.0
        p.drawEllipse(QPointF(ix, iy), r, r)
        p.end()
        self.update()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = _event_pos(event)
        img_rect = self._image_rect()

        # Middle button or Alt+Left pans
        if event.button() == Qt.MiddleButton or (
            event.button() == Qt.LeftButton and (event.modifiers() & Qt.AltModifier)
        ):
            self._panning = True
            self._last_mouse = pos
            self.setCursor(Qt.ClosedHandCursor)
            return

        if event.button() != Qt.LeftButton:
            return

        # Check A|B split handle hit
        if self._view_mode == "A|B":
            split_x = img_rect.left() + img_rect.width() * self._split_ratio
            if abs(pos.x() - split_x) <= 14 and img_rect.top() <= pos.y() <= img_rect.bottom():
                self._dragging_split = True
                self.setCursor(Qt.SplitHCursor)
                return

        # Mask paint
        if self._active_tool in ("Brush", "Erase") and img_rect.contains(pos):
            self._mask_undo_stack.append(self._mask_img.copy())
            self._mask_redo_stack.clear()
            self._painting_mask = True
            self._paint_mask_stroke(QPointF(pos), img_rect)
            return

        # Draw new box
        if self._active_tool == "Box" and img_rect.contains(pos):
            self._box_draw_start = QPointF(pos)
            self._box_draw_current = QPointF(pos)
            self.update()
            return

        # Hit test edit boxes for Click or Move
        if self._show_boxes and self._view_mode in ("Input", "A|B", "Ghost"):
            norm_pt = self._widget_to_norm(QPointF(pos), img_rect)
            for idx in range(len(self._edit_boxes) - 1, -1, -1):
                box = self._edit_boxes[idx]
                if box["rect"].contains(norm_pt):
                    self._selected_edit_id = box["id"]
                    self.editBoxSelected.emit(box["id"])
                    if self._active_tool == "Move":
                        self._moving_box_idx = idx
                        self._move_last_norm = norm_pt
                        self.setCursor(Qt.ClosedHandCursor)
                    self.update()
                    return

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = _event_pos(event)
        self._cursor_pos = pos
        img_rect = self._image_rect()

        if self._panning:
            delta = pos - self._last_mouse
            self._last_mouse = pos
            self._pan += QPointF(delta.x(), delta.y())
            self.update()
            return

        if self._dragging_split:
            ratio = (pos.x() - img_rect.left()) / max(1.0, img_rect.width())
            self._split_ratio = max(0.05, min(0.95, ratio))
            self.update()
            return

        if self._painting_mask:
            self._paint_mask_stroke(QPointF(pos), img_rect)
            return

        if self._box_draw_start is not None:
            self._box_draw_current = QPointF(
                max(img_rect.left(), min(img_rect.right(), float(pos.x()))),
                max(img_rect.top(), min(img_rect.bottom(), float(pos.y()))),
            )
            self.update()
            return

        if self._moving_box_idx is not None and self._move_last_norm is not None:
            norm_pt = self._widget_to_norm(QPointF(pos), img_rect)
            dx = norm_pt.x() - self._move_last_norm.x()
            dy = norm_pt.y() - self._move_last_norm.y()
            self._move_last_norm = norm_pt
            box = self._edit_boxes[self._moving_box_idx]
            r = QRectF(box["rect"])
            r.translate(dx, dy)
            box["rect"] = r
            self.editBoxMoved.emit(box["id"], QPointF(dx, dy))
            self.update()
            return

        # Hover cursor feedback for A|B handle
        if self._view_mode == "A|B":
            split_x = img_rect.left() + img_rect.width() * self._split_ratio
            if abs(pos.x() - split_x) <= 12 and img_rect.top() <= pos.y() <= img_rect.bottom():
                self.setCursor(Qt.SplitHCursor)
            elif self._active_tool in ("Brush", "Erase", "Box"):
                self.setCursor(Qt.CrossCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
        elif self._active_tool in ("Brush", "Erase"):
            self.update()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        img_rect = self._image_rect()
        if self._panning:
            self._panning = False
            self.set_active_tool(self._active_tool)
            return
        if self._dragging_split:
            self._dragging_split = False
            self.set_active_tool(self._active_tool)
            return
        if self._painting_mask:
            self._painting_mask = False
            self.statusHint.emit("Mask stroke updated")
            return
        if self._box_draw_start and self._box_draw_current:
            r = QRectF(self._box_draw_start, self._box_draw_current).normalized()
            self._box_draw_start = None
            self._box_draw_current = None
            if r.width() > 14 and r.height() > 14:
                nx1 = (r.left() - img_rect.left()) / max(1.0, img_rect.width())
                ny1 = (r.top() - img_rect.top()) / max(1.0, img_rect.height())
                nw = r.width() / max(1.0, img_rect.width())
                nh = r.height() / max(1.0, img_rect.height())
                self.editBoxAdded.emit(QRectF(nx1, ny1, nw, nh))
            self.update()
            return
        if self._moving_box_idx is not None:
            self._moving_box_idx = None
            self._move_last_norm = None
            self.set_active_tool(self._active_tool)
            self.statusHint.emit("Moved edit region")

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom_step(1.12)
        elif delta < 0:
            self.zoom_step(0.89)


# ---------------------------------------------------------------------------
# Reusable Nordic UI Building Blocks
# ---------------------------------------------------------------------------


def make_section_label(text: str) -> QtWidgets.QLabel:
    lbl = QtWidgets.QLabel(text.upper())
    lbl.setObjectName("SectionLabel")
    return lbl


def make_divider() -> QtWidgets.QFrame:
    line = QtWidgets.QFrame()
    line.setFrameShape(QtWidgets.QFrame.HLine)
    line.setFixedHeight(1)
    line.setObjectName("Hairline")
    return line


class SegmentedControl(QtWidgets.QWidget):
    """Linear/Figma-style single-row segmented button group."""

    changed = Signal(str)

    def __init__(
        self,
        options: List[str],
        initial: Optional[str] = None,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SegmentedContainer")
        self._buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)

        for opt in options:
            btn = QtWidgets.QPushButton(opt)
            btn.setCheckable(True)
            btn.setObjectName("SegmentBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(24)
            btn.clicked.connect(lambda checked=False, o=opt: self._on_click(o))
            self._group.addButton(btn)
            self._buttons[opt] = btn
            lay.addWidget(btn)

        target = initial if initial in self._buttons else options[0]
        self._buttons[target].setChecked(True)
        self._current = target

    def _on_click(self, option: str) -> None:
        self._current = option
        self.changed.emit(option)

    def current(self) -> str:
        return self._current

    def set_current(self, option: str, emit: bool = False) -> None:
        if option in self._buttons:
            self._buttons[option].setChecked(True)
            self._current = option
            if emit:
                self.changed.emit(option)


class EditChipWidget(QtWidgets.QFrame):
    """Clickable queued edit chip with color dot, label, and remove button."""

    selected = Signal(int)
    removed = Signal(int)

    def __init__(
        self,
        edit_id: int,
        label: str,
        color: str,
        is_selected: bool = False,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.edit_id = edit_id
        self.setObjectName("EditChipSelected" if is_selected else "EditChip")
        self.setCursor(Qt.PointingHandCursor)

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 5, 3)
        lay.setSpacing(6)

        dot = QtWidgets.QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(
            f"background-color: {color}; border-radius: 4px; border: none;"
        )
        lay.addWidget(dot)

        text_lbl = QtWidgets.QLabel(label)
        text_lbl.setObjectName("ChipText")
        lay.addWidget(text_lbl)

        close_btn = QtWidgets.QPushButton("×")
        close_btn.setObjectName("ChipCloseBtn")
        close_btn.setFixedSize(16, 16)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(lambda: self.removed.emit(self.edit_id))
        lay.addWidget(close_btn)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.edit_id)
        super().mousePressEvent(event)


# ---------------------------------------------------------------------------
# Settings, Shortcuts & Contour Modals
# ---------------------------------------------------------------------------


class SettingsDialog(QtWidgets.QDialog):
    """Nordic matte Settings modal (Auto-Grab, Save Size, Notifications, Cache)."""

    saveSizeChanged = Signal(str)

    def __init__(
        self,
        current_save_size: str,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Portal AI Settings")
        self.setModal(True)
        self.setMinimumWidth(440)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)

        title = QtWidgets.QLabel("Studio Settings")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)

        form = QtWidgets.QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.auto_grab_cb = QtWidgets.QCheckBox("Auto-grab 3ds Max VFB on render completion")
        self.auto_grab_cb.setChecked(True)
        form.addRow("Capture:", self.auto_grab_cb)

        self.save_size_combo = QtWidgets.QComboBox()
        self.save_size_combo.addItems(["Original (Native)", "2K (2048px)", "4K (3840px)", "8K (7680px)"])
        idx = self.save_size_combo.findText(current_save_size)
        if idx >= 0:
            self.save_size_combo.setCurrentIndex(idx)
        form.addRow("Save Size:", self.save_size_combo)

        self.notif_cb = QtWidgets.QCheckBox("Play subtle chime & toast on generation finish")
        self.notif_cb.setChecked(True)
        form.addRow("Notifications:", self.notif_cb)

        cache_row = QtWidgets.QHBoxLayout()
        self.cache_spin = QtWidgets.QSpinBox()
        self.cache_spin.setRange(250, 20000)
        self.cache_spin.setSingleStep(250)
        self.cache_spin.setValue(4096)
        self.cache_spin.setSuffix(" MB")
        clear_cache_btn = QtWidgets.QPushButton("Clear Cache (312 MB)")
        clear_cache_btn.clicked.connect(
            lambda: clear_cache_btn.setText("Cache Cleared (0 MB)")
        )
        cache_row.addWidget(self.cache_spin)
        cache_row.addWidget(clear_cache_btn)
        form.addRow("History Cache:", cache_row)

        lay.addLayout(form)
        lay.addWidget(make_divider())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QtWidgets.QPushButton("Save Preferences")
        save_btn.setObjectName("PrimaryCta")
        save_btn.clicked.connect(self._accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        lay.addLayout(btn_row)

    def _accept(self) -> None:
        self.saveSizeChanged.emit(self.save_size_combo.currentText())
        self.accept()


class ShortcutsDialog(QtWidgets.QDialog):
    """Clean keyboard shortcuts reference modal."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Portal AI Shortcuts")
        self.setModal(True)
        self.setMinimumWidth(420)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        title = QtWidgets.QLabel("Keyboard Shortcuts")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)

        shortcuts = [
            ("1 / 2 / 3 / 4", "Switch View: Input / Result / A|B / Ghost"),
            ("E", "Toggle Edit Studio Bar"),
            ("M", "Toggle Mask Tools Bar"),
            ("B / X", "Mask Brush / Erase"),
            ("F", "Fit Canvas to Viewport"),
            ("Ctrl + 0", "Zoom 100%"),
            ("Alt + Drag / Mid-Drag", "Pan Preview Canvas"),
            ("Ctrl + Enter", "Run Generate AI / Edits"),
        ]

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(8)
        for row, (keys, desc) in enumerate(shortcuts):
            k_lbl = QtWidgets.QLabel(keys)
            k_lbl.setObjectName("KeycapBadge")
            d_lbl = QtWidgets.QLabel(desc)
            grid.addWidget(k_lbl, row, 0)
            grid.addWidget(d_lbl, row, 1)
        lay.addLayout(grid)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QtWidgets.QPushButton("Close")
        ok_btn.setObjectName("PrimaryCta")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        lay.addLayout(btn_row)


class ContourSettingsDialog(QtWidgets.QDialog):
    """Contour / Pass Settings popover modal triggered from Source & Capture."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Contour & Pass Settings")
        self.setModal(True)
        self.setMinimumWidth(360)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        title = QtWidgets.QLabel("Contour & Geometry Pass")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)

        form = QtWidgets.QFormLayout()
        form.setSpacing(10)
        thickness = QtWidgets.QSlider(Qt.Horizontal)
        thickness.setRange(1, 10)
        thickness.setValue(3)
        form.addRow("Line Weight:", thickness)

        thresh = QtWidgets.QSlider(Qt.Horizontal)
        thresh.setRange(5, 95)
        thresh.setValue(35)
        form.addRow("Normal Angle:", thresh)

        mat_id = QtWidgets.QCheckBox("Include Material ID edges")
        mat_id.setChecked(True)
        form.addRow("WireColor:", mat_id)
        lay.addLayout(form)

        row = QtWidgets.QHBoxLayout()
        row.addStretch()
        done_btn = QtWidgets.QPushButton("Apply")
        done_btn.setObjectName("PrimaryCta")
        done_btn.clicked.connect(self.accept)
        row.addWidget(done_btn)
        lay.addLayout(row)


# ---------------------------------------------------------------------------
# History / Layers / Presets Right Sidebar
# ---------------------------------------------------------------------------


class RightStudioSidebar(QtWidgets.QWidget):
    """Collapsible right sidebar with History grid, Layers stack, and Presets."""

    historySelected = Signal(str, str)
    presetApplied = Signal(str, str)
    statusMessage = Signal(str)

    def __init__(
        self,
        result_pm: QPixmap,
        input_pm: QPixmap,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StudioPanel")
        self.setMinimumWidth(240)
        self._result_pm = result_pm
        self._input_pm = input_pm

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        self.tab_switch = SegmentedControl(["History", "Layers", "Presets"], "History")
        self.tab_switch.changed.connect(self._on_tab_changed)
        root.addWidget(self.tab_switch)

        self.stack = QtWidgets.QStackedWidget()
        root.addWidget(self.stack, 1)

        self.stack.addWidget(self._build_history_page())
        self.stack.addWidget(self._build_layers_page())
        self.stack.addWidget(self._build_presets_page())

    def _on_tab_changed(self, name: str) -> None:
        idx = {"History": 0, "Layers": 1, "Presets": 2}.get(name, 0)
        self.stack.setCurrentIndex(idx)

    # -- History Tab --------------------------------------------------------

    def _build_history_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.hist_search = QtWidgets.QLineEdit()
        self.hist_search.setPlaceholderText("Search renders & variations...")
        self.hist_search.textChanged.connect(self._populate_history_grid)
        lay.addWidget(self.hist_search)

        self.hist_filter = SegmentedControl(
            ["All", "★ Starred", "Layers", "Edits"], "All"
        )
        self.hist_filter.changed.connect(self._populate_history_grid)
        lay.addWidget(self.hist_filter)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setObjectName("TransparentScroll")

        self.hist_grid_host = QtWidgets.QWidget()
        self.hist_grid = QtWidgets.QGridLayout(self.hist_grid_host)
        self.hist_grid.setContentsMargins(0, 2, 2, 2)
        self.hist_grid.setSpacing(8)
        scroll.setWidget(self.hist_grid_host)
        lay.addWidget(scroll, 1)

        self._history_items = [
            {"id": 1, "title": "Oak Lounge v3", "tag": "NB3 · 4K", "cat": "Edits", "star": True, "tint": None},
            {"id": 2, "title": "Terracotta Sofa", "tag": "NB3 · 4K", "cat": "Edits", "star": True, "tint": "#C46D4E"},
            {"id": 3, "title": "Daylight Pass", "tag": "NB3 · 2K", "cat": "Layers", "star": False, "tint": "#D8CFC0"},
            {"id": 4, "title": "Clay Base Grab", "tag": "V-Ray", "cat": "Layers", "star": False, "tint": "clay"},
            {"id": 5, "title": "Warm Evening", "tag": "NB2.1 · 4K", "cat": "Edits", "star": True, "tint": "#B88C5A"},
            {"id": 6, "title": "Alabaster Cut", "tag": "NB3 · 2K", "cat": "Layers", "star": False, "tint": "#7C91A6"},
        ]
        self._populate_history_grid()
        return page

    def add_history_entry(self, title: str, tag: str = "NB3 · 4K") -> None:
        new_id = len(self._history_items) + 1
        self._history_items.insert(
            0,
            {"id": new_id, "title": title, "tag": tag, "cat": "Edits", "star": True, "tint": None},
        )
        self._populate_history_grid()

    def _make_thumb(self, tint: Optional[str]) -> QPixmap:
        base = self._input_pm if tint == "clay" else self._result_pm
        pm = base.scaled(160, 106, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        crop = pm.copy(0, 0, min(160, pm.width()), min(106, pm.height()))
        if tint and tint != "clay":
            p = QPainter(crop)
            c = QColor(tint)
            c.setAlpha(46)
            p.fillRect(crop.rect(), c)
            p.end()
        return crop

    def _populate_history_grid(self, *_: object) -> None:
        while self.hist_grid.count():
            item = self.hist_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        query = self.hist_search.text().strip().lower()
        filt = self.hist_filter.current()

        filtered = []
        for entry in self._history_items:
            if filt == "★ Starred" and not entry["star"]:
                continue
            if filt in ("Layers", "Edits") and entry["cat"] != filt:
                continue
            if query and query not in entry["title"].lower() and query not in entry["tag"].lower():
                continue
            filtered.append(entry)

        for idx, entry in enumerate(filtered):
            card = QtWidgets.QFrame()
            card.setObjectName("StudioCard")
            card.setCursor(Qt.PointingHandCursor)
            c_lay = QtWidgets.QVBoxLayout(card)
            c_lay.setContentsMargins(6, 6, 6, 6)
            c_lay.setSpacing(5)

            thumb_lbl = QtWidgets.QLabel()
            thumb_lbl.setFixedHeight(78)
            thumb_lbl.setAlignment(Qt.AlignCenter)
            thumb_lbl.setPixmap(self._make_thumb(entry["tint"]))
            thumb_lbl.setStyleSheet("border-radius: 4px; background: #141518;")
            c_lay.addWidget(thumb_lbl)

            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            t_lbl = QtWidgets.QLabel(entry["title"])
            t_lbl.setObjectName("CardTitle")
            row.addWidget(t_lbl, 1)

            star_btn = QtWidgets.QPushButton("★" if entry["star"] else "☆")
            star_btn.setObjectName("IconFlatBtn")
            star_btn.setFixedSize(20, 20)
            star_btn.clicked.connect(lambda _=False, e=entry: self._toggle_star(e))
            row.addWidget(star_btn)
            c_lay.addLayout(row)

            meta = QtWidgets.QLabel(entry["tag"])
            meta.setObjectName("MutedMeta")
            c_lay.addWidget(meta)

            card.mousePressEvent = lambda ev, e=entry: self.historySelected.emit(e["title"], e["tag"])
            self.hist_grid.addWidget(card, idx // 2, idx % 2)

        self.hist_grid.setRowStretch((len(filtered) + 1) // 2 + 1, 1)

    def _toggle_star(self, entry: dict) -> None:
        entry["star"] = not entry["star"]
        self._populate_history_grid()

    # -- Layers Tab ---------------------------------------------------------

    def _build_layers_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        op_card = QtWidgets.QFrame()
        op_card.setObjectName("StudioCard")
        op_lay = QtWidgets.QVBoxLayout(op_card)
        op_lay.setContentsMargins(10, 8, 10, 8)
        op_lay.setSpacing(6)

        op_head = QtWidgets.QHBoxLayout()
        op_head.addWidget(QtWidgets.QLabel("Selected Layer Opacity"))
        self.layer_op_val = QtWidgets.QLabel("100%")
        self.layer_op_val.setObjectName("MutedMeta")
        op_head.addStretch()
        op_head.addWidget(self.layer_op_val)
        op_lay.addLayout(op_head)

        self.layer_op_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.layer_op_slider.setRange(0, 100)
        self.layer_op_slider.setValue(100)
        self.layer_op_slider.valueChanged.connect(
            lambda v: self.layer_op_val.setText(f"{v}%")
        )
        op_lay.addWidget(self.layer_op_slider)
        lay.addWidget(op_card)

        self.layers_list = QtWidgets.QListWidget()
        self.layers_list.setObjectName("LayersList")
        layers = [
            ("Atmospheric Sunbeams", "Screen", "#C9A25E", True, 78),
            ("Nordic Oak Chair (#3)", "Normal", "#6D8EB5", True, 100),
            ("Sofa Terracotta Recolor (#2)", "Color", "#C46D4E", True, 92),
            ("Armchair Reposition (#1)", "Normal", "#689F84", True, 100),
            ("Base Architecture (V-Ray)", "Normal", "#9DA3AE", True, 100),
        ]
        for name, blend, col, vis, op in layers:
            item = QtWidgets.QListWidgetItem()
            item.setSizeHint(QSize(200, 44))
            row_w = QtWidgets.QWidget()
            r_lay = QtWidgets.QHBoxLayout(row_w)
            r_lay.setContentsMargins(8, 4, 8, 4)
            r_lay.setSpacing(8)

            cb = QtWidgets.QCheckBox()
            cb.setChecked(vis)
            cb.toggled.connect(
                lambda chk, n=name: self.statusMessage.emit(
                    f"Layer '{n}' {'shown' if chk else 'hidden'}"
                )
            )
            r_lay.addWidget(cb)

            dot = QtWidgets.QLabel()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(f"background:{col}; border-radius:4px;")
            r_lay.addWidget(dot)

            n_lbl = QtWidgets.QLabel(name)
            r_lay.addWidget(n_lbl, 1)

            b_lbl = QtWidgets.QLabel(blend)
            b_lbl.setObjectName("KeycapBadge")
            r_lay.addWidget(b_lbl)

            self.layers_list.addItem(item)
            self.layers_list.setItemWidget(item, row_w)
            item.setData(Qt.UserRole, op)

        self.layers_list.currentItemChanged.connect(self._on_layer_selected)
        self.layers_list.setCurrentRow(0)
        lay.addWidget(self.layers_list, 1)

        btn_row = QtWidgets.QHBoxLayout()
        new_btn = QtWidgets.QPushButton("+ Layer")
        new_btn.clicked.connect(lambda: self.statusMessage.emit("Added empty adjustment layer"))
        merge_btn = QtWidgets.QPushButton("Flatten Visible")
        merge_btn.clicked.connect(lambda: self.statusMessage.emit("Flattened visible layers to Result"))
        btn_row.addWidget(new_btn)
        btn_row.addWidget(merge_btn)
        lay.addLayout(btn_row)
        return page

    def _on_layer_selected(self, curr: Optional[QtWidgets.QListWidgetItem]) -> None:
        if curr is not None:
            op = curr.data(Qt.UserRole) or 100
            self.layer_op_slider.setValue(int(op))

    # -- Presets Tab --------------------------------------------------------

    def _build_presets_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.preset_search = QtWidgets.QLineEdit()
        self.preset_search.setPlaceholderText("Search presets...")
        self.preset_search.textChanged.connect(self._populate_presets)
        lay.addWidget(self.preset_search)

        self.preset_cat = SegmentedControl(
            ["All", "Interior", "Lighting", "Material"], "All"
        )
        self.preset_cat.changed.connect(self._populate_presets)
        lay.addWidget(self.preset_cat)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setObjectName("TransparentScroll")

        self.preset_host = QtWidgets.QWidget()
        self.preset_list_lay = QtWidgets.QVBoxLayout(self.preset_host)
        self.preset_list_lay.setContentsMargins(0, 2, 2, 2)
        self.preset_list_lay.setSpacing(8)
        scroll.setWidget(self.preset_host)
        lay.addWidget(scroll, 1)

        self._presets_data = [
            (
                "Nordic Overcast Daylight",
                "Interior",
                "Soft diffused Scandinavian daylight, pale whitewashed oak floors, natural linen textiles, crisp architectural shadow falloff.",
            ),
            (
                "Warm Golden Hour Bounce",
                "Lighting",
                "Low late-afternoon sun streaming diagonally across plaster walls, warm 3400K GI bounce, subtle dust motes.",
            ),
            (
                "Japandi Tactile Plaster",
                "Material",
                "Matte limewash walls, smoked ash joinery, bouclé upholstery, muted earthy stone accents, editorial depth of field.",
            ),
            (
                "Evening Architectural Cove",
                "Lighting",
                "Dusk exterior blue hour through glazing balanced with warm 2700K concealed linear cove LEDs.",
            ),
            (
                "Gallery Minimal Concrete",
                "Interior",
                "Board-formed architectural concrete, brushed anodized aluminum trims, museum-grade track lighting.",
            ),
        ]
        self._populate_presets()
        return page

    def _populate_presets(self, *_: object) -> None:
        while self.preset_list_lay.count():
            item = self.preset_list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        q = self.preset_search.text().strip().lower()
        cat = self.preset_cat.current()

        for title, pcat, prompt in self._presets_data:
            if cat != "All" and pcat != cat:
                continue
            if q and q not in title.lower() and q not in prompt.lower():
                continue

            card = QtWidgets.QFrame()
            card.setObjectName("StudioCard")
            c_lay = QtWidgets.QVBoxLayout(card)
            c_lay.setContentsMargins(10, 8, 10, 8)
            c_lay.setSpacing(4)

            top = QtWidgets.QHBoxLayout()
            t_lbl = QtWidgets.QLabel(title)
            t_lbl.setObjectName("CardTitle")
            badge = QtWidgets.QLabel(pcat)
            badge.setObjectName("KeycapBadge")
            top.addWidget(t_lbl, 1)
            top.addWidget(badge)
            c_lay.addLayout(top)

            desc = QtWidgets.QLabel(prompt)
            desc.setWordWrap(True)
            desc.setObjectName("MutedMeta")
            c_lay.addWidget(desc)

            apply_btn = QtWidgets.QPushButton("Apply Preset")
            apply_btn.setCursor(Qt.PointingHandCursor)
            apply_btn.clicked.connect(
                lambda _=False, t=title, pr=prompt: self.presetApplied.emit(t, pr)
            )
            c_lay.addWidget(apply_btn)

            self.preset_list_lay.addWidget(card)

        self.preset_list_lay.addStretch()


# ---------------------------------------------------------------------------
# Main Window: Concept A — Nordic Matte Studio
# ---------------------------------------------------------------------------


class NordicStudioWindow(QtWidgets.QMainWindow):
    """Main prototype window for Portal AI v1.30 — Concept A."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Concept A — Nordic Matte Studio (Portal AI UI Prototype)")
        self.resize(1320, 840)
        self.setMinimumSize(860, 600)

        self._input_pm, self._result_pm = build_studio_pixmaps()
        self._save_size = "4K (3840px)"
        self._session_cost = 0.12
        self._prompt_undo_history: List[str] = []
        self._recolor_hex = "#C46D4E"
        self._rotation_deg = 0
        self._queued_edits: List[dict] = [
            {
                "id": 1,
                "kind": "Move",
                "label": "#1 Move",
                "color": PALETTE["accent_sage"],
                "prompt": "Reposition armchair +24px left toward window light",
                "rect": QRectF(0.16, 0.52, 0.20, 0.28),
            },
            {
                "id": 2,
                "kind": "Recolor",
                "label": "#2 Recolor #C46D4E",
                "color": PALETTE["accent_terracotta"],
                "prompt": "Change sofa upholstery to warm terracotta bouclé #C46D4E",
                "rect": QRectF(0.41, 0.48, 0.34, 0.25),
            },
            {
                "id": 3,
                "kind": "Prompt",
                "label": "#3 Prompt: oak chair",
                "color": PALETTE["accent_slate"],
                "prompt": "Minimalist Nordic white oak lounge chair with natural linen cushion",
                "rect": QRectF(0.68, 0.20, 0.19, 0.24),
            },
        ]
        self._selected_edit_id = 3

        self._apply_stylesheet()
        self._build_ui()
        self._setup_shortcuts()
        self._sync_edit_chips()
        self._update_cost_and_cta()

    # -- Stylesheet ---------------------------------------------------------

    def _apply_stylesheet(self) -> None:
        p = PALETTE
        self.setStyleSheet(
            f"""
            QMainWindow, QDialog {{
                background-color: {p['bg_canvas']};
                color: {p['text_primary']};
                font-family: "Inter", "Segoe UI", sans-serif;
                font-size: 12px;
            }}
            QWidget {{
                color: {p['text_primary']};
                font-family: "Inter", "Segoe UI", sans-serif;
                font-size: 12px;
            }}
            #TopBar, #ContextBar, #BottomActionBar {{
                background-color: {p['bg_panel']};
                border-bottom: 1px solid {p['border']};
            }}
            #BottomActionBar {{
                border-bottom: none;
                border-top: 1px solid {p['border']};
            }}
            #LeftRail {{
                background-color: {p['bg_rail']};
                border-right: 1px solid {p['border']};
            }}
            #StudioPanel {{
                background-color: {p['bg_panel']};
                border-right: 1px solid {p['border']};
            }}
            #RightSidebarHost {{
                background-color: {p['bg_panel']};
                border-left: 1px solid {p['border']};
            }}
            #StudioCard {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border']};
                border-radius: 6px;
            }}
            #StudioCard:hover {{
                border: 1px solid {p['border_strong']};
            }}
            #BrandTitle {{
                font-size: 12px;
                font-weight: 700;
                letter-spacing: 0.08em;
                color: {p['text_primary']};
            }}
            #VersionBadge {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border']};
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 11px;
                color: {p['text_secondary']};
            }}
            #SectionLabel {{
                font-size: 11px;
                font-weight: 600;
                letter-spacing: 0.07em;
                color: {p['text_muted']};
                padding-top: 2px;
            }}
            #PanelHeaderTitle {{
                font-size: 13px;
                font-weight: 600;
                color: {p['text_primary']};
            }}
            #DialogTitle {{
                font-size: 15px;
                font-weight: 600;
                color: {p['text_primary']};
            }}
            #CardTitle {{
                font-size: 12px;
                font-weight: 600;
                color: {p['text_primary']};
            }}
            #MutedMeta {{
                font-size: 11px;
                color: {p['text_secondary']};
            }}
            #KeycapBadge {{
                background-color: {p['bg_input']};
                border: 1px solid {p['border']};
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 11px;
                color: {p['text_secondary']};
            }}
            #Hairline {{
                background-color: {p['border']};
                border: none;
                max-height: 1px;
            }}
            #TransparentScroll, #TransparentScroll > QWidget > QWidget {{
                background: transparent;
            }}
            QPushButton {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border']};
                border-radius: 5px;
                padding: 5px 10px;
                min-height: 22px;
                color: {p['text_primary']};
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {p['bg_hover']};
                border-color: {p['border_strong']};
            }}
            QPushButton:pressed {{
                background-color: {p['bg_active']};
            }}
            QPushButton:checked {{
                background-color: {p['bg_active']};
                border-color: {p['cta_bg']};
                color: {p['cta_bg']};
            }}
            QPushButton#PrimaryCta {{
                background-color: {p['cta_bg']};
                color: {p['cta_text']};
                border: 1px solid {p['cta_bg']};
                font-weight: 600;
                padding: 7px 14px;
                min-height: 26px;
            }}
            QPushButton#PrimaryCta:hover {{
                background-color: {p['cta_hover']};
            }}
            QPushButton#PrimaryCta:pressed {{
                background-color: {p['cta_pressed']};
            }}
            QPushButton#RailBtn {{
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton#RailBtn:hover {{
                background-color: {p['bg_hover']};
            }}
            QPushButton#RailBtn:checked {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border_strong']};
            }}
            QPushButton#IconFlatBtn {{
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 5px;
                padding: 3px 6px;
            }}
            QPushButton#IconFlatBtn:hover {{
                background-color: {p['bg_hover']};
                border-color: {p['border']};
            }}
            QPushButton#IconFlatBtn:checked {{
                background-color: {p['bg_active']};
                border-color: {p['border_strong']};
            }}
            #SegmentedContainer {{
                background-color: {p['bg_input']};
                border: 1px solid {p['border']};
                border-radius: 6px;
            }}
            QPushButton#SegmentBtn {{
                background-color: transparent;
                border: none;
                border-radius: 4px;
                padding: 3px 9px;
                min-height: 20px;
                color: {p['text_secondary']};
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton#SegmentBtn:hover {{
                color: {p['text_primary']};
                background-color: {p['bg_hover']};
            }}
            QPushButton#SegmentBtn:checked {{
                background-color: {p['bg_active']};
                color: {p['cta_bg']};
                font-weight: 600;
            }}
            #EditChip {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border']};
                border-radius: 12px;
            }}
            #EditChipSelected {{
                background-color: {p['bg_active']};
                border: 1px solid {p['cta_bg']};
                border-radius: 12px;
            }}
            #ChipText {{
                font-size: 11px;
                font-weight: 500;
                color: {p['text_primary']};
            }}
            QPushButton#ChipCloseBtn {{
                background: transparent;
                border: none;
                border-radius: 8px;
                padding: 0px;
                min-height: 14px;
                color: {p['text_secondary']};
                font-weight: 700;
            }}
            QPushButton#ChipCloseBtn:hover {{
                background-color: {p['bg_hover']};
                color: {p['cta_bg']};
            }}
            QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {{
                background-color: {p['bg_input']};
                border: 1px solid {p['border']};
                border-radius: 5px;
                padding: 5px 8px;
                color: {p['text_primary']};
                selection-background-color: {p['bg_active']};
            }}
            QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus {{
                border-color: {p['border_strong']};
            }}
            QComboBox::drop-down {{
                border: none;
                width: 20px;
            }}
            QComboBox QAbstractItemView {{
                background-color: {p['bg_card']};
                border: 1px solid {p['border_strong']};
                selection-background-color: {p['bg_active']};
                color: {p['text_primary']};
            }}
            QSlider::groove:horizontal {{
                height: 4px;
                background: {p['bg_input']};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {p['cta_bg']};
                width: 12px;
                height: 12px;
                margin: -4px 0;
                border-radius: 6px;
            }}
            QCheckBox {{
                spacing: 6px;
                color: {p['text_primary']};
            }}
            QCheckBox::indicator {{
                width: 15px;
                height: 15px;
                border-radius: 3px;
                border: 1px solid {p['border_strong']};
                background-color: {p['bg_input']};
            }}
            QCheckBox::indicator:checked {{
                background-color: {p['cta_bg']};
                border-color: {p['cta_bg']};
            }}
            QListWidget#LayersList {{
                background-color: {p['bg_input']};
                border: 1px solid {p['border']};
                border-radius: 6px;
                outline: none;
            }}
            QListWidget#LayersList::item {{
                border-bottom: 1px solid {p['border']};
                padding: 2px;
            }}
            QListWidget#LayersList::item:selected {{
                background-color: {p['bg_active']};
            }}
            QSplitter::handle {{
                background-color: {p['border']};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                margin: 2px;
            }}
            QScrollBar::handle:vertical {{
                background: {p['border_strong']};
                border-radius: 3px;
                min-height: 24px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            """
        )

    # -- Build UI -----------------------------------------------------------

    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        main_v = QtWidgets.QVBoxLayout(central)
        main_v.setContentsMargins(0, 0, 0, 0)
        main_v.setSpacing(0)

        main_v.addWidget(self._build_top_bar())
        main_v.addWidget(self._build_mask_bar())
        main_v.addWidget(self._build_edit_studio_bar())

        # Body: 48px Rail + 3-pane Splitter (Left Panel | Center Canvas+Bottom Bar | Right Sidebar)
        body_h = QtWidgets.QHBoxLayout()
        body_h.setContentsMargins(0, 0, 0, 0)
        body_h.setSpacing(0)

        body_h.addWidget(self._build_left_rail())

        self.main_splitter = QtWidgets.QSplitter(Qt.Horizontal)
        self.main_splitter.setHandleWidth(1)
        self.main_splitter.setChildrenCollapsible(False)

        self.left_panel = self._build_left_panel()
        self.center_area = self._build_center_area()
        self.right_sidebar = RightStudioSidebar(self._result_pm, self._input_pm)
        self.right_sidebar.setObjectName("RightSidebarHost")
        self.right_sidebar.historySelected.connect(self._on_history_selected)
        self.right_sidebar.presetApplied.connect(self._on_preset_applied)
        self.right_sidebar.statusMessage.connect(self._set_status)

        self.main_splitter.addWidget(self.left_panel)
        self.main_splitter.addWidget(self.center_area)
        self.main_splitter.addWidget(self.right_sidebar)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([315, 700, 290])

        self.toggle_left_btn.toggled.connect(self.left_panel.setVisible)
        self.toggle_right_btn.toggled.connect(self.right_sidebar.setVisible)

        body_h.addWidget(self.main_splitter, 1)
        main_v.addLayout(body_h, 1)

        # Default active studio bars: Edit Studio open, Mask closed
        self.mask_bar.setVisible(False)
        self.edit_bar.setVisible(True)
        self.edit_toggle_btn.setChecked(True)

    # -- Top Bar ------------------------------------------------------------

    def _build_top_bar(self) -> QtWidgets.QWidget:
        bar = QtWidgets.QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(44)

        lay = QtWidgets.QHBoxLayout(bar)
        lay.setContentsMargins(10, 0, 8, 0)
        lay.setSpacing(6)

        brand = QtWidgets.QLabel("PORTAL AI")
        brand.setObjectName("BrandTitle")
        ver = QtWidgets.QLabel("v1.30")
        ver.setObjectName("VersionBadge")
        lay.addWidget(brand)
        lay.addWidget(ver)

        lay.addStretch(1)

        # View mode segmented control
        self.view_mode_seg = SegmentedControl(["Input", "Result", "A|B", "Ghost"], "A|B")
        self.view_mode_seg.changed.connect(self._on_view_mode_changed)
        lay.addWidget(self.view_mode_seg)

        # Ghost opacity slider (only visible in Ghost mode)
        self.ghost_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.ghost_slider.setRange(0, 100)
        self.ghost_slider.setValue(50)
        self.ghost_slider.setFixedWidth(74)
        self.ghost_slider.setToolTip("Ghost blend opacity")
        self.ghost_slider.setVisible(False)
        self.ghost_slider.valueChanged.connect(
            lambda v: self.canvas.set_ghost_opacity(v / 100.0)
        )
        lay.addWidget(self.ghost_slider)

        # Studio Mode Toggles: Mask & Edit
        self.mask_toggle_btn = QtWidgets.QPushButton(" Mask")
        self.mask_toggle_btn.setIcon(make_icon("mask", PALETTE["text_primary"], 15))
        self.mask_toggle_btn.setCheckable(True)
        self.mask_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.mask_toggle_btn.toggled.connect(self._on_toggle_mask_bar)
        lay.addWidget(self.mask_toggle_btn)

        self.edit_toggle_btn = QtWidgets.QPushButton(" Edit")
        self.edit_toggle_btn.setIcon(make_icon("edit", PALETTE["text_primary"], 15))
        self.edit_toggle_btn.setCheckable(True)
        self.edit_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.edit_toggle_btn.toggled.connect(self._on_toggle_edit_bar)
        lay.addWidget(self.edit_toggle_btn)

        lay.addStretch(1)

        # Zoom controls
        zoom_wrap = QtWidgets.QHBoxLayout()
        zoom_wrap.setSpacing(4)
        fit_btn = QtWidgets.QPushButton("Fit")
        fit_btn.setCursor(Qt.PointingHandCursor)
        fit_btn.clicked.connect(lambda: self.canvas.zoom_fit())

        z100_btn = QtWidgets.QPushButton("100%")
        z100_btn.setCursor(Qt.PointingHandCursor)
        z100_btn.clicked.connect(lambda: self.canvas.zoom_100())

        z_out = QtWidgets.QPushButton("−")
        z_out.setFixedWidth(26)
        z_out.clicked.connect(lambda: self.canvas.zoom_step(0.88))

        self.zoom_readout = QtWidgets.QLabel("Fit")
        self.zoom_readout.setMinimumWidth(34)
        self.zoom_readout.setAlignment(Qt.AlignCenter)
        self.zoom_readout.setObjectName("MutedMeta")

        z_in = QtWidgets.QPushButton("+")
        z_in.setFixedWidth(26)
        z_in.clicked.connect(lambda: self.canvas.zoom_step(1.14))

        zoom_wrap.addWidget(fit_btn)
        zoom_wrap.addWidget(z100_btn)
        zoom_wrap.addWidget(z_out)
        zoom_wrap.addWidget(self.zoom_readout)
        zoom_wrap.addWidget(z_in)
        lay.addLayout(zoom_wrap)

        # Right utility icons
        self.toggle_left_btn = QtWidgets.QPushButton()
        self.toggle_left_btn.setObjectName("IconFlatBtn")
        self.toggle_left_btn.setFixedSize(28, 28)
        self.toggle_left_btn.setIcon(make_icon("panel_left", PALETTE["text_primary"]))
        self.toggle_left_btn.setCheckable(True)
        self.toggle_left_btn.setChecked(True)
        self.toggle_left_btn.setToolTip("Toggle Left Panel")

        self.toggle_right_btn = QtWidgets.QPushButton()
        self.toggle_right_btn.setObjectName("IconFlatBtn")
        self.toggle_right_btn.setFixedSize(28, 28)
        self.toggle_right_btn.setIcon(make_icon("panel_right", PALETTE["text_primary"]))
        self.toggle_right_btn.setCheckable(True)
        self.toggle_right_btn.setChecked(True)
        self.toggle_right_btn.setToolTip("Toggle Right Sidebar")

        settings_btn = QtWidgets.QPushButton()
        settings_btn.setObjectName("IconFlatBtn")
        settings_btn.setFixedSize(28, 28)
        settings_btn.setIcon(make_icon("settings", PALETTE["text_primary"]))
        settings_btn.setToolTip("Settings")
        settings_btn.clicked.connect(self._open_settings)

        help_btn = QtWidgets.QPushButton()
        help_btn.setObjectName("IconFlatBtn")
        help_btn.setFixedSize(28, 28)
        help_btn.setIcon(make_icon("help", PALETTE["text_primary"]))
        help_btn.setToolTip("Keyboard Shortcuts")
        help_btn.clicked.connect(self._open_shortcuts)

        lay.addWidget(settings_btn)
        lay.addWidget(help_btn)
        lay.addWidget(self.toggle_left_btn)
        lay.addWidget(self.toggle_right_btn)
        return bar

    # -- Contextual Mask Bar ------------------------------------------------

    def _build_mask_bar(self) -> QtWidgets.QWidget:
        self.mask_bar = QtWidgets.QFrame()
        self.mask_bar.setObjectName("ContextBar")

        flow = FlowLayout(self.mask_bar, margin=8, h_spacing=6, v_spacing=6)
        self.mask_bar.setLayout(flow)

        tag = QtWidgets.QLabel("MASK")
        tag.setObjectName("SectionLabel")
        tag.setMinimumWidth(42)
        flow.addWidget(tag)

        self.mask_brush_btn = QtWidgets.QPushButton("Brush")
        self.mask_brush_btn.setCheckable(True)
        self.mask_brush_btn.clicked.connect(lambda: self._select_canvas_tool("Brush"))
        flow.addWidget(self.mask_brush_btn)

        self.mask_erase_btn = QtWidgets.QPushButton("Erase")
        self.mask_erase_btn.setCheckable(True)
        self.mask_erase_btn.clicked.connect(lambda: self._select_canvas_tool("Erase"))
        flow.addWidget(self.mask_erase_btn)

        show_mask_cb = QtWidgets.QCheckBox("Show Mask")
        show_mask_cb.setChecked(True)
        show_mask_cb.toggled.connect(lambda c: self.canvas.set_show_mask(c))
        flow.addWidget(show_mask_cb)

        wire_btn = QtWidgets.QPushButton("WireColor...")
        wire_btn.clicked.connect(self._pick_wirecolor_mask)
        flow.addWidget(wire_btn)

        for label, cb in [
            ("Undo", lambda: self.canvas.mask_undo()),
            ("Redo", lambda: self.canvas.mask_redo()),
            ("Invert", lambda: self.canvas.mask_invert()),
            ("Clear", lambda: self.canvas.mask_clear()),
        ]:
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(cb)
            flow.addWidget(b)

        # Size / Feather / Margin sliders
        flow.addWidget(self._make_slider_pill("Size", 4, 96, 28, "px", lambda v: self.canvas.set_brush_size(v)))
        flow.addWidget(self._make_slider_pill("Feather", 0, 100, 20, "%", lambda v: self.canvas.set_brush_feather(v)))
        flow.addWidget(self._make_slider_pill("Margin", 0, 48, 8, "px", lambda v: self._set_status(f"Mask margin: {v}px")))

        return self.mask_bar

    def _make_slider_pill(
        self,
        name: str,
        mn: int,
        mx: int,
        val: int,
        unit: str,
        callback: Callable[[int], None],
    ) -> QtWidgets.QWidget:
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("SegmentedContainer")
        h = QtWidgets.QHBoxLayout(wrap)
        h.setContentsMargins(8, 2, 8, 2)
        h.setSpacing(6)

        lbl = QtWidgets.QLabel(name)
        lbl.setObjectName("MutedMeta")
        sl = QtWidgets.QSlider(Qt.Horizontal)
        sl.setRange(mn, mx)
        sl.setValue(val)
        sl.setFixedWidth(74)
        val_lbl = QtWidgets.QLabel(f"{val}{unit}")
        val_lbl.setMinimumWidth(34)
        val_lbl.setObjectName("MutedMeta")

        def on_chg(v: int) -> None:
            val_lbl.setText(f"{v}{unit}")
            callback(v)

        sl.valueChanged.connect(on_chg)
        h.addWidget(lbl)
        h.addWidget(sl)
        h.addWidget(val_lbl)
        return wrap

    # -- Contextual Edit Studio Bar -----------------------------------------

    def _build_edit_studio_bar(self) -> QtWidgets.QWidget:
        self.edit_bar = QtWidgets.QFrame()
        self.edit_bar.setObjectName("ContextBar")

        outer = QtWidgets.QVBoxLayout(self.edit_bar)
        outer.setContentsMargins(10, 7, 10, 8)
        outer.setSpacing(7)

        # Row 1: Wrapping Edit Studio tools
        tools_host = QtWidgets.QWidget()
        flow = FlowLayout(tools_host, margin=0, h_spacing=5, v_spacing=5)

        studio_lbl = QtWidgets.QLabel("EDIT STUDIO")
        studio_lbl.setObjectName("SectionLabel")
        flow.addWidget(studio_lbl)

        analyze_btn = QtWidgets.QPushButton("✦ Analyze")
        analyze_btn.clicked.connect(
            lambda: self._set_status("Nano Banana 3 detected 4 editable architectural zones")
        )
        flow.addWidget(analyze_btn)

        self.tool_click_btn = QtWidgets.QPushButton("Click")
        self.tool_box_btn = QtWidgets.QPushButton("Box")
        self.tool_move_btn = QtWidgets.QPushButton("Move")
        for tname, tbtn in [
            ("Click", self.tool_click_btn),
            ("Box", self.tool_box_btn),
            ("Move", self.tool_move_btn),
        ]:
            tbtn.setCheckable(True)
            tbtn.clicked.connect(lambda _=False, n=tname: self._select_canvas_tool(n))
            flow.addWidget(tbtn)
        self.tool_click_btn.setChecked(True)

        flip_btn = QtWidgets.QPushButton("Flip H")
        flip_btn.clicked.connect(lambda: self._set_status("Flipped selected element horizontally"))
        flow.addWidget(flip_btn)

        # Rotate cluster
        rot_wrap = QtWidgets.QFrame()
        rot_wrap.setObjectName("SegmentedContainer")
        r_lay = QtWidgets.QHBoxLayout(rot_wrap)
        r_lay.setContentsMargins(3, 2, 3, 2)
        r_lay.setSpacing(4)
        rot_ccw = QtWidgets.QPushButton("⟲")
        rot_ccw.setObjectName("SegmentBtn")
        self.rot_lbl = QtWidgets.QLabel("0°")
        self.rot_lbl.setMinimumWidth(30)
        self.rot_lbl.setAlignment(Qt.AlignCenter)
        rot_cw = QtWidgets.QPushButton("⟳")
        rot_cw.setObjectName("SegmentBtn")
        rot_ccw.clicked.connect(lambda: self._rotate_selected(-15))
        rot_cw.clicked.connect(lambda: self._rotate_selected(15))
        r_lay.addWidget(rot_ccw)
        r_lay.addWidget(self.rot_lbl)
        r_lay.addWidget(rot_cw)
        flow.addWidget(rot_wrap)

        plus_move = QtWidgets.QPushButton("+ Move")
        plus_move.clicked.connect(lambda: self._add_edit_chip("Move", "Reposition selected region", PALETTE["accent_sage"]))
        flow.addWidget(plus_move)

        clear_edits = QtWidgets.QPushButton("Clear")
        clear_edits.clicked.connect(self._clear_all_edits)
        flow.addWidget(clear_edits)

        self.show_boxes_cb = QtWidgets.QCheckBox("Show Boxes")
        self.show_boxes_cb.setChecked(True)
        self.show_boxes_cb.toggled.connect(lambda c: self.canvas.set_show_boxes(c))
        flow.addWidget(self.show_boxes_cb)

        restore_btn = QtWidgets.QPushButton("↺ Restore")
        restore_btn.clicked.connect(lambda: self._set_status("Restored original region pixels"))
        flow.addWidget(restore_btn)

        plus_remove = QtWidgets.QPushButton("+ Remove")
        plus_remove.clicked.connect(lambda: self._add_edit_chip("Remove", "Remove selected object cleanly", "#B85C5C"))
        flow.addWidget(plus_remove)

        # Color swatch + + Recolor
        self.swatch_btn = QtWidgets.QPushButton()
        self.swatch_btn.setFixedSize(24, 24)
        self.swatch_btn.setToolTip("Pick Recolor Swatch")
        self.swatch_btn.setStyleSheet(
            f"background-color: {self._recolor_hex}; border: 1px solid #ECEEF2; border-radius: 4px;"
        )
        self.swatch_btn.clicked.connect(self._pick_recolor_swatch)
        flow.addWidget(self.swatch_btn)

        plus_recolor = QtWidgets.QPushButton("+ Recolor")
        plus_recolor.clicked.connect(
            lambda: self._add_edit_chip(
                f"Recolor {self._recolor_hex}",
                f"Recolor material to {self._recolor_hex}",
                self._recolor_hex,
            )
        )
        flow.addWidget(plus_recolor)

        plus_prompt = QtWidgets.QPushButton("+ Prompt")
        plus_prompt.clicked.connect(
            lambda: self._add_edit_chip("Prompt: custom", "Custom localized edit prompt", PALETTE["accent_slate"])
        )
        flow.addWidget(plus_prompt)

        cutout_btn = QtWidgets.QPushButton("Cutout")
        cutout_btn.clicked.connect(lambda: self._set_status("Extracted clean alpha cutout of active box"))
        flow.addWidget(cutout_btn)

        split_btn = QtWidgets.QPushButton("Split Layers...")
        split_btn.clicked.connect(self._on_split_layers)
        flow.addWidget(split_btn)

        maps_btn = QtWidgets.QPushButton("Maps ▾")
        maps_menu = QtWidgets.QMenu(maps_btn)
        for m in ("Depth Map", "Surface Normal", "Albedo Diffuse", "Roughness", "WireColor ID"):
            act = maps_menu.addAction(m)
            act.triggered.connect(lambda _=False, name=m: self._set_status(f"Generated {name} preview"))
        maps_btn.setMenu(maps_menu)
        flow.addWidget(maps_btn)

        self.edit_8k_btn = QtWidgets.QPushButton("8K")
        self.edit_8k_btn.setCheckable(True)
        self.edit_8k_btn.toggled.connect(
            lambda c: self._set_status("Edit Studio 8K upscale pass enabled" if c else "Edit Studio standard pass")
        )
        flow.addWidget(self.edit_8k_btn)

        outer.addWidget(tools_host)

        # Row 2: Queued edit chips + Inline box prompt editor
        chips_row = QtWidgets.QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(8)

        self.chips_host = QtWidgets.QWidget()
        self.chips_flow = FlowLayout(self.chips_host, margin=0, h_spacing=6, v_spacing=4)
        chips_row.addWidget(self.chips_host, 1)

        editor_wrap = QtWidgets.QHBoxLayout()
        editor_wrap.setSpacing(4)
        self.inline_box_prompt = QtWidgets.QLineEdit()
        self.inline_box_prompt.setPlaceholderText("Inline box prompt...")
        self.inline_box_prompt.setMinimumWidth(220)
        self.inline_box_prompt.returnPressed.connect(self._apply_inline_box_prompt)
        apply_inline = QtWidgets.QPushButton("Update Box")
        apply_inline.clicked.connect(self._apply_inline_box_prompt)
        editor_wrap.addWidget(self.inline_box_prompt)
        editor_wrap.addWidget(apply_inline)
        chips_row.addLayout(editor_wrap)

        outer.addLayout(chips_row)
        return self.edit_bar

    # -- Left 48px Vertical Icon Rail ---------------------------------------

    def _build_left_rail(self) -> QtWidgets.QWidget:
        rail = QtWidgets.QFrame()
        rail.setObjectName("LeftRail")
        rail.setFixedWidth(48)

        lay = QtWidgets.QVBoxLayout(rail)
        lay.setContentsMargins(6, 10, 6, 10)
        lay.setSpacing(8)

        self._rail_group = QtWidgets.QButtonGroup(self)
        self._rail_group.setExclusive(True)
        self._rail_buttons: Dict[int, QtWidgets.QPushButton] = {}

        items = [
            (0, "camera", "Source & Camera Capture"),
            (1, "sparkle", "Prompt & Generate"),
            (2, "refs", "Style & Material References"),
            (3, "output", "Output & Save Settings"),
        ]
        for idx, icon_kind, tip in items:
            btn = QtWidgets.QPushButton()
            btn.setObjectName("RailBtn")
            btn.setCheckable(True)
            btn.setFixedSize(36, 36)
            btn.setIcon(make_icon(icon_kind, PALETTE["cta_bg"], 18))
            btn.setIconSize(QSize(18, 18))
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._on_rail_clicked(i))
            self._rail_group.addButton(btn)
            self._rail_buttons[idx] = btn
            lay.addWidget(btn)

        self._rail_buttons[1].setChecked(True)  # Prompt & Generate active on launch
        lay.addStretch(1)
        return rail

    # -- Expandable Left Panel ----------------------------------------------

    def _build_left_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QFrame()
        panel.setObjectName("StudioPanel")
        panel.setMinimumWidth(255)

        outer = QtWidgets.QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Panel header
        hdr = QtWidgets.QWidget()
        hdr.setFixedHeight(38)
        h_lay = QtWidgets.QHBoxLayout(hdr)
        h_lay.setContentsMargins(12, 0, 8, 0)
        self.left_panel_title = QtWidgets.QLabel("Prompt & Generate")
        self.left_panel_title.setObjectName("PanelHeaderTitle")
        collapse_btn = QtWidgets.QPushButton("‹")
        collapse_btn.setObjectName("IconFlatBtn")
        collapse_btn.setFixedSize(24, 24)
        collapse_btn.setToolTip("Collapse Panel")
        collapse_btn.clicked.connect(lambda: self.toggle_left_btn.setChecked(False))
        h_lay.addWidget(self.left_panel_title)
        h_lay.addStretch()
        h_lay.addWidget(collapse_btn)
        outer.addWidget(hdr)
        outer.addWidget(make_divider())

        self.left_stack = QtWidgets.QStackedWidget()
        outer.addWidget(self.left_stack, 1)

        self.left_stack.addWidget(self._wrap_scroll(self._build_capture_page()))
        self.left_stack.addWidget(self._wrap_scroll(self._build_prompt_page()))
        self.left_stack.addWidget(self._wrap_scroll(self._build_references_page()))
        self.left_stack.addWidget(self._wrap_scroll(self._build_output_page()))
        self.left_stack.setCurrentIndex(1)
        return panel

    def _wrap_scroll(self, widget: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
        sc = QtWidgets.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.NoFrame)
        sc.setObjectName("TransparentScroll")
        sc.setWidget(widget)
        return sc

    # -- Page 0: Source & Camera Capture ------------------------------------

    def _build_capture_page(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 14)
        lay.setSpacing(10)

        lay.addWidget(make_section_label("Render Source"))
        self.source_seg = SegmentedControl(["V-Ray", "Corona", "Viewport"], "V-Ray")
        self.source_seg.changed.connect(lambda s: self._set_status(f"Active source switched to {s}"))
        lay.addWidget(self.source_seg)

        lay.addWidget(make_section_label("Render Pass & Contour"))
        pass_row = QtWidgets.QHBoxLayout()
        pass_row.setSpacing(6)
        self.pass_combo = QtWidgets.QComboBox()
        self.pass_combo.addItems(
            ["Beauty + ZDepth + WireColor", "Clay + Contour", "Raw Lighting", "Viewport Shaded"]
        )
        contour_btn = QtWidgets.QPushButton()
        contour_btn.setIcon(make_icon("settings", PALETTE["text_primary"], 15))
        contour_btn.setFixedSize(30, 28)
        contour_btn.setToolTip("Contour Settings")
        contour_btn.clicked.connect(lambda: _exec_dialog(ContourSettingsDialog(self)))
        pass_row.addWidget(self.pass_combo, 1)
        pass_row.addWidget(contour_btn)
        lay.addLayout(pass_row)

        lay.addWidget(make_section_label("3ds Max Camera Switcher"))
        cam_row = QtWidgets.QHBoxLayout()
        cam_row.setSpacing(5)
        self.cam_combo = QtWidgets.QComboBox()
        self.cam_combo.addItems(["Cam_Living", "Cam_Kitchen", "Cam_Facade"])
        self.cam_combo.currentTextChanged.connect(
            lambda c: self._set_status(f"3ds Max viewport synced to {c}")
        )
        cam_refresh = QtWidgets.QPushButton("↻")
        cam_refresh.setFixedWidth(28)
        cam_refresh.setToolTip("Refresh Scene Cameras")
        cam_refresh.clicked.connect(lambda: self._set_status("Refreshed 3 scene cameras from 3ds Max"))
        batch_cams = QtWidgets.QPushButton("Batch Cams...")
        batch_cams.clicked.connect(lambda: self._set_status("Queued batch render across 3 scene cameras"))
        cam_row.addWidget(self.cam_combo, 1)
        cam_row.addWidget(cam_refresh)
        cam_row.addWidget(batch_cams)
        lay.addLayout(cam_row)

        lay.addWidget(make_divider())
        lay.addWidget(make_section_label("Capture Actions"))

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(6)
        actions = [
            ("Grab", "Grabbed active 3ds Max VFB frame"),
            ("Load...", "Opened image file browser"),
            ("Paste", "Pasted image from clipboard"),
            ("Refresh", "Refreshed input pass buffer"),
            ("Setup Passes", "Configured ZDepth & WireColor elements"),
            ("Sky BG", "Toggled procedural HDRI Sky background"),
        ]
        for i, (lbl, msg) in enumerate(actions):
            btn = QtWidgets.QPushButton(lbl)
            if lbl == "Sky BG":
                btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, m=msg: self._set_status(m))
            grid.addWidget(btn, i // 2, i % 2)
        lay.addLayout(grid)

        lay.addStretch(1)
        return w

    # -- Page 1: Prompt & Generate ------------------------------------------

    def _build_prompt_page(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 14)
        lay.setSpacing(10)

        lay.addWidget(make_section_label("Architectural Prompt"))

        # Resizable prompt splitter inside Prompt page
        prompt_split = QtWidgets.QSplitter(Qt.Vertical)
        prompt_split.setHandleWidth(4)

        self.prompt_edit = QtWidgets.QPlainTextEdit()
        self.prompt_edit.setMinimumHeight(88)
        self.prompt_edit.setPlainText(
            "Scandinavian minimalist living space, pale whitewashed oak flooring, "
            "warm terracotta bouclé sofa, soft overcast morning daylight through tall "
            "steel-framed windows, photorealistic architectural digest photography."
        )
        prompt_split.addWidget(self.prompt_edit)

        lower_controls = QtWidgets.QWidget()
        l_lay = QtWidgets.QVBoxLayout(lower_controls)
        l_lay.setContentsMargins(0, 6, 0, 0)
        l_lay.setSpacing(9)

        # Enhance / Undo / Photorealism row
        p_tools = QtWidgets.QHBoxLayout()
        p_tools.setSpacing(5)
        enhance_btn = QtWidgets.QPushButton("✨ Enhance Prompt")
        enhance_btn.clicked.connect(self._enhance_prompt)
        undo_p_btn = QtWidgets.QPushButton("Undo")
        undo_p_btn.clicked.connect(self._undo_prompt)
        self.photo_btn = QtWidgets.QPushButton("Photorealism")
        self.photo_btn.setCheckable(True)
        self.photo_btn.setChecked(True)
        p_tools.addWidget(enhance_btn, 1)
        p_tools.addWidget(undo_p_btn)
        p_tools.addWidget(self.photo_btn)
        l_lay.addLayout(p_tools)

        # Model Selector
        l_lay.addWidget(make_section_label("AI Engine"))
        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.addItems(["Nano Banana 3", "Nano Banana 2.1", "Antigravity CLI"])
        self.model_combo.currentTextChanged.connect(self._update_cost_and_cta)
        l_lay.addWidget(self.model_combo)

        # Resolution pills
        l_lay.addWidget(make_section_label("Resolution"))
        self.res_seg = SegmentedControl(["1K", "2K", "4K", "8K"], "4K")
        self.res_seg.changed.connect(self._update_cost_and_cta)
        l_lay.addWidget(self.res_seg)

        # Variations & Think
        row_vt = QtWidgets.QHBoxLayout()
        row_vt.setSpacing(6)
        v_col = QtWidgets.QVBoxLayout()
        v_col.setSpacing(4)
        v_col.addWidget(make_section_label("Variations"))
        self.var_seg = SegmentedControl(["1x", "2x", "4x"], "1x")
        self.var_seg.changed.connect(self._update_cost_and_cta)
        v_col.addWidget(self.var_seg)

        t_col = QtWidgets.QVBoxLayout()
        t_col.setSpacing(4)
        t_col.addWidget(make_section_label("Think"))
        self.think_seg = SegmentedControl(["Minimal", "Medium", "High"], "Medium")
        t_col.addWidget(self.think_seg)

        row_vt.addLayout(v_col, 1)
        row_vt.addLayout(t_col, 2)
        l_lay.addLayout(row_vt)

        # BG Mode
        l_lay.addWidget(make_section_label("Background Mode"))
        self.bg_seg = SegmentedControl(["Auto", "Opaque", "Transparent"], "Auto")
        l_lay.addWidget(self.bg_seg)

        # Lock Alignment & Chain Turn
        toggles_row = QtWidgets.QHBoxLayout()
        self.lock_align_cb = QtWidgets.QCheckBox("Lock Alignment")
        self.lock_align_cb.setChecked(True)
        self.chain_turn_cb = QtWidgets.QCheckBox("Chain Turn")
        toggles_row.addWidget(self.lock_align_cb)
        toggles_row.addWidget(self.chain_turn_cb)
        toggles_row.addStretch()
        l_lay.addLayout(toggles_row)

        l_lay.addWidget(make_divider())

        # Primary CTA
        self.generate_btn = QtWidgets.QPushButton("Generate Edits (3)")
        self.generate_btn.setObjectName("PrimaryCta")
        self.generate_btn.setCursor(Qt.PointingHandCursor)
        self.generate_btn.clicked.connect(self._run_generate)
        l_lay.addWidget(self.generate_btn)

        sec_row = QtWidgets.QHBoxLayout()
        sec_row.setSpacing(6)
        batch_btn = QtWidgets.QPushButton("Batch...")
        batch_btn.clicked.connect(lambda: self._set_status("Opened Batch Queue dialog"))
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(lambda: self._set_status("Idle — no active generation to cancel"))
        sec_row.addWidget(batch_btn, 1)
        sec_row.addWidget(cancel_btn, 1)
        l_lay.addLayout(sec_row)

        self.cost_lbl = QtWidgets.QLabel("Est: ~$0.03 | Session: $0.12")
        self.cost_lbl.setObjectName("MutedMeta")
        self.cost_lbl.setAlignment(Qt.AlignCenter)
        l_lay.addWidget(self.cost_lbl)
        l_lay.addStretch(1)

        prompt_split.addWidget(lower_controls)
        prompt_split.setSizes([115, 420])
        lay.addWidget(prompt_split, 1)
        return w

    # -- Page 2: References -------------------------------------------------

    def _build_references_page(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 14)
        lay.setSpacing(10)

        lay.addWidget(make_section_label("Reference Strip"))

        self.refs_list = QtWidgets.QListWidget()
        self.refs_list.setObjectName("LayersList")
        self.refs_list.setMinimumHeight(210)
        self._seed_references()
        lay.addWidget(self.refs_list, 1)

        btn_grid = QtWidgets.QGridLayout()
        btn_grid.setSpacing(6)
        add_btn = QtWidgets.QPushButton("Add...")
        paste_btn = QtWidgets.QPushButton("Paste")
        rem_btn = QtWidgets.QPushButton("Remove")
        clr_btn = QtWidgets.QPushButton("Clear")

        add_btn.clicked.connect(lambda: self._add_mock_ref("Nordic_Limewash_Ref.png", "Material"))
        paste_btn.clicked.connect(lambda: self._add_mock_ref("Clipboard_Mood_01.png", "Lighting"))
        rem_btn.clicked.connect(self._remove_selected_ref)
        clr_btn.clicked.connect(lambda: self.refs_list.clear())

        btn_grid.addWidget(add_btn, 0, 0)
        btn_grid.addWidget(paste_btn, 0, 1)
        btn_grid.addWidget(rem_btn, 1, 0)
        btn_grid.addWidget(clr_btn, 1, 1)
        lay.addLayout(btn_grid)
        return w

    def _seed_references(self) -> None:
        self._add_mock_ref("Oak_Herringbone_Ref.jpg", "Material", "#C9A25E")
        self._add_mock_ref("Soft_Scandi_Overcast.exr", "Lighting", "#6D8EB5")

    def _add_mock_ref(self, name: str, role: str, color: str = "#689F84") -> None:
        item = QtWidgets.QListWidgetItem()
        item.setSizeHint(QSize(200, 56))
        card = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(card)
        h.setContentsMargins(8, 6, 8, 6)
        h.setSpacing(8)

        swatch = QtWidgets.QLabel()
        swatch.setFixedSize(40, 40)
        thumb = self._result_pm.scaled(40, 40, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        swatch.setPixmap(thumb.copy(0, 0, 40, 40))
        swatch.setStyleSheet(f"border: 1px solid {color}; border-radius: 4px;")
        h.addWidget(swatch)

        info = QtWidgets.QVBoxLayout()
        info.setSpacing(2)
        n_lbl = QtWidgets.QLabel(name)
        n_lbl.setObjectName("CardTitle")
        r_lbl = QtWidgets.QLabel(f"Role: {role} · Weight 0.75")
        r_lbl.setObjectName("MutedMeta")
        info.addWidget(n_lbl)
        info.addWidget(r_lbl)
        h.addLayout(info, 1)

        self.refs_list.addItem(item)
        self.refs_list.setItemWidget(item, card)

    def _remove_selected_ref(self) -> None:
        row = self.refs_list.currentRow()
        if row >= 0:
            self.refs_list.takeItem(row)

    # -- Page 3: Output & Diagnostics ---------------------------------------

    def _build_output_page(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 14)
        lay.setSpacing(10)

        lay.addWidget(make_section_label("Export & VFB Routing"))

        card = QtWidgets.QFrame()
        card.setObjectName("StudioCard")
        c_lay = QtWidgets.QVBoxLayout(card)
        c_lay.setContentsMargins(10, 10, 10, 10)
        c_lay.setSpacing(6)

        self.output_save_size_lbl = QtWidgets.QLabel(f"Save Size: {self._save_size}")
        self.output_save_size_lbl.setObjectName("CardTitle")
        hint = QtWidgets.QLabel(
            "Output dimensions and auto-grab preferences are managed in Studio Settings."
        )
        hint.setWordWrap(True)
        hint.setObjectName("MutedMeta")
        open_set = QtWidgets.QPushButton("Open Studio Settings...")
        open_set.clicked.connect(self._open_settings)

        c_lay.addWidget(self.output_save_size_lbl)
        c_lay.addWidget(hint)
        c_lay.addWidget(open_set)
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    # -- Center Canvas + Bottom Result Action Bar ---------------------------

    def _build_center_area(self) -> QtWidgets.QWidget:
        wrap = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.canvas = InteractivePreviewCanvas(self._input_pm, self._result_pm)
        self.canvas.editBoxSelected.connect(self._on_canvas_box_selected)
        self.canvas.editBoxAdded.connect(self._on_canvas_box_added)
        self.canvas.editBoxMoved.connect(self._on_canvas_box_moved)
        self.canvas.zoomChanged.connect(lambda z: self.zoom_readout.setText(f"{z}%"))
        self.canvas.statusHint.connect(self._set_status)
        v.addWidget(self.canvas, 1)

        # Bottom Result Action Bar (Save Size excluded per spec)
        bottom = QtWidgets.QFrame()
        bottom.setObjectName("BottomActionBar")
        b_flow = FlowLayout(bottom, margin=8, h_spacing=6, v_spacing=6)
        bottom.setLayout(b_flow)

        actions = [
            ("→ Input", self._send_result_to_input),
            ("→ Ref", lambda: self._on_add_result_to_ref()),
            ("Upscale 4K", lambda: self._set_status("Queued 4K crisp architectural upscale")),
            ("Send to VFB", lambda: self._set_status("Pushed Result frame to 3ds Max V-Ray VFB")),
            ("Save...", lambda: self._set_status(f"Saved Result ({self._save_size})")),
            ("Copy", lambda: self._set_status("Copied Result image to system clipboard")),
            ("+ History", self._push_to_history),
        ]
        for lbl, cb in actions:
            btn = QtWidgets.QPushButton(lbl)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(cb)
            b_flow.addWidget(btn)

        v.addWidget(bottom)

        # Sleek Studio Status Strip
        status_bar = QtWidgets.QFrame()
        status_bar.setObjectName("LeftRail")
        status_bar.setFixedHeight(24)
        s_lay = QtWidgets.QHBoxLayout(status_bar)
        s_lay.setContentsMargins(10, 0, 10, 0)
        self.status_lbl = QtWidgets.QLabel("Ready · Drag A|B divider or click Edit boxes")
        self.status_lbl.setObjectName("MutedMeta")
        self.status_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred
        )
        scene_meta = QtWidgets.QLabel("3ds Max · V-Ray · Cam_Living")
        scene_meta.setObjectName("MutedMeta")
        s_lay.addWidget(self.status_lbl, 1)
        s_lay.addWidget(scene_meta)
        v.addWidget(status_bar)
        return wrap

    # -- Interactive Logic --------------------------------------------------

    def _on_rail_clicked(self, idx: int) -> None:
        titles = {
            0: "Source & Camera Capture",
            1: "Prompt & Generate",
            2: "References",
            3: "Output & Save",
        }
        if self.left_panel.isVisible() and self.left_stack.currentIndex() == idx:
            self.toggle_left_btn.setChecked(False)
            return
        self.toggle_left_btn.setChecked(True)
        self.left_stack.setCurrentIndex(idx)
        self.left_panel_title.setText(titles.get(idx, "Studio"))

    def _on_view_mode_changed(self, mode: str) -> None:
        self.canvas.set_view_mode(mode)
        self.ghost_slider.setVisible(mode == "Ghost")
        self._set_status(f"View mode: {mode}")

    def _on_toggle_mask_bar(self, checked: bool) -> None:
        self.mask_bar.setVisible(checked)
        self.canvas.set_mask_panel_open(checked)
        if checked:
            self._select_canvas_tool("Brush")

    def _on_toggle_edit_bar(self, checked: bool) -> None:
        self.edit_bar.setVisible(checked)
        if checked:
            self._select_canvas_tool("Click")

    def _select_canvas_tool(self, tool: str) -> None:
        self.tool_click_btn.setChecked(tool == "Click")
        self.tool_box_btn.setChecked(tool == "Box")
        self.tool_move_btn.setChecked(tool == "Move")
        self.mask_brush_btn.setChecked(tool == "Brush")
        self.mask_erase_btn.setChecked(tool == "Erase")
        self.canvas.set_active_tool(tool)
        self._set_status(f"Active canvas tool: {tool}")

    def _sync_edit_chips(self) -> None:
        while self.chips_flow.count():
            item = self.chips_flow.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for ed in self._queued_edits:
            chip = EditChipWidget(
                ed["id"],
                ed["label"],
                ed["color"],
                is_selected=(ed["id"] == self._selected_edit_id),
            )
            chip.selected.connect(self._on_chip_selected)
            chip.removed.connect(self._remove_edit_chip)
            self.chips_flow.addWidget(chip)

        # Sync inline box prompt editor & canvas boxes
        sel = next((e for e in self._queued_edits if e["id"] == self._selected_edit_id), None)
        if sel is not None:
            self.inline_box_prompt.setText(sel["prompt"])
        else:
            self.inline_box_prompt.clear()

        self.canvas.set_edit_boxes(self._queued_edits, self._selected_edit_id)
        self._update_cost_and_cta()

    def _on_chip_selected(self, edit_id: int) -> None:
        self._selected_edit_id = edit_id
        self._sync_edit_chips()

    def _on_canvas_box_selected(self, edit_id: int) -> None:
        self._selected_edit_id = edit_id
        self._sync_edit_chips()
        self._set_status(f"Selected Edit Box #{edit_id}")

    def _on_canvas_box_added(self, rect: QRectF) -> None:
        new_id = (max((e["id"] for e in self._queued_edits), default=0)) + 1
        self._queued_edits.append(
            {
                "id": new_id,
                "kind": "Prompt",
                "label": f"#{new_id} Prompt: box",
                "color": PALETTE["accent_slate"],
                "prompt": "Custom architectural detail in drawn region",
                "rect": rect,
            }
        )
        self._selected_edit_id = new_id
        self._sync_edit_chips()
        self._set_status(f"Added Edit Box #{new_id}")

    def _on_canvas_box_moved(self, edit_id: int, delta: QPointF) -> None:
        for e in self._queued_edits:
            if e["id"] == edit_id and e["kind"] == "Move":
                e["label"] = f"#{edit_id} Move"

    def _add_edit_chip(self, kind_label: str, prompt: str, color: str) -> None:
        new_id = (max((e["id"] for e in self._queued_edits), default=0)) + 1
        offset = ((new_id - 1) % 4) * 0.05
        self._queued_edits.append(
            {
                "id": new_id,
                "kind": kind_label,
                "label": f"#{new_id} {kind_label}",
                "color": color,
                "prompt": prompt,
                "rect": QRectF(0.28 + offset, 0.30 + offset, 0.22, 0.24),
            }
        )
        self._selected_edit_id = new_id
        self._sync_edit_chips()
        self._set_status(f"Queued edit #{new_id}: {kind_label}")

    def _remove_edit_chip(self, edit_id: int) -> None:
        self._queued_edits = [e for e in self._queued_edits if e["id"] != edit_id]
        if self._selected_edit_id == edit_id:
            self._selected_edit_id = self._queued_edits[0]["id"] if self._queued_edits else -1
        self._sync_edit_chips()

    def _clear_all_edits(self) -> None:
        self._queued_edits.clear()
        self._selected_edit_id = -1
        self._sync_edit_chips()
        self._set_status("Cleared all queued edits")

    def _apply_inline_box_prompt(self) -> None:
        txt = self.inline_box_prompt.text().strip()
        if not txt:
            return
        for e in self._queued_edits:
            if e["id"] == self._selected_edit_id:
                e["prompt"] = txt
                short = txt[:16] + ("…" if len(txt) > 16 else "")
                e["label"] = f"#{e['id']} Prompt: {short}"
                break
        self._sync_edit_chips()
        self._set_status(f"Updated Edit #{self._selected_edit_id} prompt")

    def _rotate_selected(self, delta: int) -> None:
        self._rotation_deg = (self._rotation_deg + delta) % 360
        self.rot_lbl.setText(f"{self._rotation_deg}°")
        self._set_status(f"Rotated selection to {self._rotation_deg}°")

    def _pick_recolor_swatch(self) -> None:
        col = QtWidgets.QColorDialog.getColor(QColor(self._recolor_hex), self, "Pick Recolor Swatch")
        if col.isValid():
            self._recolor_hex = col.name().upper()
            self.swatch_btn.setStyleSheet(
                f"background-color: {self._recolor_hex}; border: 1px solid #ECEEF2; border-radius: 4px;"
            )
            self._set_status(f"Selected recolor swatch {self._recolor_hex}")

    def _pick_wirecolor_mask(self) -> None:
        col = QtWidgets.QColorDialog.getColor(QColor("#689F84"), self, "Select WireColor ID to Mask")
        if col.isValid():
            self._set_status(f"Masked WireColor ID {col.name().upper()}")

    def _on_split_layers(self) -> None:
        self.right_sidebar.setVisible(True)
        self.toggle_right_btn.setChecked(True)
        self.right_sidebar.tab_switch.set_current("Layers", emit=True)
        self._set_status("Split foreground objects into non-destructive Layers")

    def _enhance_prompt(self) -> None:
        curr = self.prompt_edit.toPlainText().strip()
        self._prompt_undo_history.append(curr)
        enhanced = (
            curr.rstrip(".")
            + ", subtle physical light bounce, crisp chamfered joinery, "
            "Hasselblad 35mm architectural lens, balanced highlights."
        )
        self.prompt_edit.setPlainText(enhanced)
        self._set_status("Enhanced prompt for architectural realism")

    def _undo_prompt(self) -> None:
        if self._prompt_undo_history:
            self.prompt_edit.setPlainText(self._prompt_undo_history.pop())
            self._set_status("Reverted prompt text")

    def _update_cost_and_cta(self, *_: object) -> None:
        res_mult = {"1K": 0.01, "2K": 0.02, "4K": 0.03, "8K": 0.07}[self.res_seg.current()]
        var_mult = int(self.var_seg.current().replace("x", ""))
        model_mult = 1.0 if "3" in self.model_combo.currentText() else 0.75
        est = res_mult * var_mult * model_mult
        self.cost_lbl.setText(f"Est: ~${est:.2f} | Session: ${self._session_cost:.2f}")

        n_edits = len(self._queued_edits)
        if n_edits > 0:
            self.generate_btn.setText(f"Generate Edits ({n_edits})")
        else:
            self.generate_btn.setText("Generate AI")

    def _run_generate(self) -> None:
        res_mult = {"1K": 0.01, "2K": 0.02, "4K": 0.03, "8K": 0.07}[self.res_seg.current()]
        var_mult = int(self.var_seg.current().replace("x", ""))
        self._session_cost += res_mult * var_mult
        self._update_cost_and_cta()
        self.view_mode_seg.set_current("Result", emit=True)
        self.right_sidebar.add_history_entry(
            f"Render {self.res_seg.current()}", f"{self.model_combo.currentText()[:3]} · {self.res_seg.current()}"
        )
        self._set_status(
            f"Generated {self.var_seg.current()} @ {self.res_seg.current()} using {self.model_combo.currentText()}"
        )

    def _send_result_to_input(self) -> None:
        self.canvas.set_pixmaps(self._result_pm, self._result_pm)
        self.view_mode_seg.set_current("Input", emit=True)
        self._set_status("Promoted Result to Input buffer for iterative pass")

    def _on_add_result_to_ref(self) -> None:
        self._on_rail_clicked(2)
        self._add_mock_ref("Result_Capture.png", "Style", PALETTE["accent_sage"])
        self._set_status("Added Result to Reference strip")

    def _push_to_history(self) -> None:
        self.right_sidebar.add_history_entry("Saved Snapshot", f"NB3 · {self.res_seg.current()}")
        self._set_status("Added current Result to History grid")

    def _on_history_selected(self, title: str, tag: str) -> None:
        self.view_mode_seg.set_current("Result", emit=True)
        self._set_status(f"Loaded '{title}' ({tag}) into Result canvas")

    def _on_preset_applied(self, title: str, prompt: str) -> None:
        self._prompt_undo_history.append(self.prompt_edit.toPlainText())
        self.prompt_edit.setPlainText(prompt)
        self._set_status(f"Applied preset: {title}")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._save_size, self)
        dlg.saveSizeChanged.connect(self._on_save_size_changed)
        _exec_dialog(dlg)

    def _on_save_size_changed(self, size_str: str) -> None:
        self._save_size = size_str
        self.output_save_size_lbl.setText(f"Save Size: {size_str}")
        self._set_status(f"Save Size set to {size_str}")

    def _open_shortcuts(self) -> None:
        _exec_dialog(ShortcutsDialog(self))

    def _set_status(self, msg: str) -> None:
        self.status_lbl.setText(msg)

    # -- Shortcuts ----------------------------------------------------------

    def _setup_shortcuts(self) -> None:
        bindings = [
            ("1", lambda: self.view_mode_seg.set_current("Input", emit=True)),
            ("2", lambda: self.view_mode_seg.set_current("Result", emit=True)),
            ("3", lambda: self.view_mode_seg.set_current("A|B", emit=True)),
            ("4", lambda: self.view_mode_seg.set_current("Ghost", emit=True)),
            ("E", lambda: self.edit_toggle_btn.toggle()),
            ("M", lambda: self.mask_toggle_btn.toggle()),
            ("F", lambda: self.canvas.zoom_fit()),
            ("Ctrl+0", lambda: self.canvas.zoom_100()),
            ("Ctrl+Return", self._run_generate),
        ]
        for key, fn in bindings:
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(fn)


# ---------------------------------------------------------------------------
# Entry Points
# ---------------------------------------------------------------------------


def launch() -> NordicStudioWindow:
    """Create and display the Portal AI Concept A window (safe in 3ds Max or standalone)."""
    global _WINDOW
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(sys.argv)

    max_parent = _get_3dsmax_main_window()
    _WINDOW = NordicStudioWindow(parent=max_parent)
    _WINDOW.show()
    _WINDOW.raise_()
    _WINDOW.activateWindow()
    return _WINDOW


if __name__ == "__main__":
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    win = launch()
    sys.exit(app.exec() if hasattr(app, "exec") else app.exec_())
