# -*- coding: utf-8 -*-
"""
Portal AI v1.30 — Concept C: Pro DCC Bento Workstation (UI Prototype)
=====================================================================
Standalone, clickable PySide6/PySide2 UI prototype for Autodesk 3ds Max.
Palette: Warm neutral architectural charcoal (#1A1A1C / #222225 / #2B2B30 / #36363C)
with restrained cool-steel blue (#4B89FF) for active selection & primary Generate CTA.
"""

from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
    from PySide6.QtGui import (
        QAction,
        QBrush,
        QColor,
        QFont,
        QImage,
        QKeySequence,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QRadialGradient,
        QShortcut,
    )
    PYSIDE_VERSION = 6
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore
    from PySide2.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal  # type: ignore
    from PySide2.QtGui import (  # type: ignore
        QBrush,
        QColor,
        QFont,
        QImage,
        QKeySequence,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QRadialGradient,
    )
    from PySide2.QtWidgets import QAction, QShortcut  # type: ignore
    PYSIDE_VERSION = 2


# ---------------------------------------------------------------------------
# Constants & Design Tokens
# ---------------------------------------------------------------------------

DEFAULT_IMAGE_PATH = (
    r"C:\Users\PC\.gemini\antigravity\brain\fd9c005e-e042-4a31-b6cc-9ab7e025d7e2"
    r"\.user_uploaded\media_1796808139627_75b1b763.jpg"
)

COLORS = {
    "bg_base": "#1A1A1C",
    "bg_card": "#222225",
    "bg_elevated": "#2B2B30",
    "bg_hover": "#34343B",
    "bg_recessed": "#151517",
    "border": "#36363C",
    "border_subtle": "#2C2C32",
    "text_primary": "#EAECEF",
    "text_secondary": "#A1A6B2",
    "text_muted": "#6E7380",
    "accent": "#4B89FF",
    "accent_hover": "#5F97FF",
    "accent_pressed": "#3A74E2",
    "accent_soft": "rgba(75, 137, 255, 0.16)",
    "success": "#38B27B",
    "warning": "#E5A93B",
    "danger": "#E05A5A",
}

EDIT_PALETTE = [
    "#4B89FF",
    "#E5A93B",
    "#38B27B",
    "#C76BFF",
    "#FF6E6E",
    "#3AC7D6",
]

_WINDOW = None


def _exec_qt(obj):
    """Cross-compatible PySide6/PySide2 exec helper."""
    return obj.exec() if hasattr(obj, "exec") else obj.exec_()


def _event_pos(event) -> QPoint:
    """Cross-compatible QMouseEvent position helper."""
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class EditBoxItem:
    item_id: int
    kind: str  # "box" or "point"
    rect_norm: QRectF
    action: str  # "Recolor", "Replace", "Move", "Remove", "Prompt", "Cutout"
    color: str
    prompt: str
    swatch: str = "#D9CFC1"
    enabled: bool = True
    flip_h: bool = False
    rotation: int = 0


@dataclass
class LayerItem:
    name: str
    layer_type: str
    blend_mode: str
    opacity: int = 100
    feather: int = 0
    visible: bool = True
    tint_color: Optional[str] = None


@dataclass
class HistoryEntry:
    entry_id: int
    title: str
    model: str
    resolution: str
    category: str  # "Base", "Edits", "Layers"
    starred: bool = False
    timestamp: str = "12:41"
    prompt: str = ""
    grade_tint: Tuple[int, int, int, int] = (0, 0, 0, 0)
    contrast_boost: float = 1.0
    warmth: int = 0


@dataclass
class PresetItem:
    title: str
    category: str
    subtitle: str
    prompt_snippet: str
    badge_color: str


@dataclass
class ReferenceItem:
    title: str
    weight: int
    active: bool
    colors: Tuple[str, str, str]
    pixmap: Optional[QPixmap] = None


# ---------------------------------------------------------------------------
# Responsive FlowLayout (prevents cropped buttons / clipped ribbons)
# ---------------------------------------------------------------------------

class FlowLayout(QtWidgets.QLayout):
    """Clean responsive flow layout so button bars never clip at narrower widths."""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6):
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
        return Qt.Orientations(0) if PYSIDE_VERSION == 2 else Qt.Orientation(0)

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
        effective = rect.adjusted(l, t, -r, -b)
        x = effective.x()
        y = effective.y()
        line_height = 0

        for item in self._items:
            widget = item.widget()
            if widget is not None and not widget.isVisibleTo(widget.parentWidget()):
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_space
                next_x = x + hint.width() + self._h_space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + b


# ---------------------------------------------------------------------------
# Procedural Image Helpers & Architectural Fallback
# ---------------------------------------------------------------------------

def build_architectural_fallback(width: int = 1024, height: int = 881) -> QPixmap:
    """Paint a rich modern architectural interior QPixmap if the sample file isn't found."""
    pix = QPixmap(width, height)
    pix.fill(QColor("#242220"))
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    # Warm daylight wall & floor backdrop
    wall_grad = QLinearGradient(0, 0, width, height * 0.68)
    wall_grad.setColorAt(0.0, QColor("#CFC8BE"))
    wall_grad.setColorAt(0.55, QColor("#DFD8CE"))
    wall_grad.setColorAt(1.0, QColor("#B9B0A4"))
    p.fillRect(0, 0, width, int(height * 0.68), wall_grad)

    floor_grad = QLinearGradient(0, height * 0.68, 0, height)
    floor_grad.setColorAt(0.0, QColor("#8D7863"))
    floor_grad.setColorAt(1.0, QColor("#614F3F"))
    p.fillRect(0, int(height * 0.68), width, int(height * 0.32), floor_grad)

    # Tall panoramic window with warm sunlight glow
    win_rect = QRectF(width * 0.64, height * 0.08, width * 0.30, height * 0.56)
    sky_grad = QLinearGradient(win_rect.topLeft(), win_rect.bottomRight())
    sky_grad.setColorAt(0.0, QColor("#DDEBF4"))
    sky_grad.setColorAt(0.6, QColor("#F5EFE2"))
    sky_grad.setColorAt(1.0, QColor("#C6D5C9"))
    p.fillRect(win_rect, sky_grad)
    p.setPen(QPen(QColor("#2D2B29"), 6))
    p.drawRect(win_rect)
    p.drawLine(
        QPointF(win_rect.center().x(), win_rect.top()),
        QPointF(win_rect.center().x(), win_rect.bottom()),
    )

    # Diagonal sunbeam across wall and floor
    beam = QPainterPath()
    beam.moveTo(win_rect.left(), win_rect.bottom())
    beam.lineTo(win_rect.right(), win_rect.bottom())
    beam.lineTo(width * 0.45, height)
    beam.lineTo(width * 0.18, height)
    beam.closeSubpath()
    p.fillPath(beam, QColor(255, 244, 214, 48))

    # Architectural wood slat feature wall
    p.setPen(Qt.NoPen)
    slat_area = QRectF(width * 0.07, height * 0.12, width * 0.25, height * 0.56)
    p.fillRect(slat_area, QColor("#544335"))
    for i in range(14):
        sx = slat_area.left() + 6 + i * (slat_area.width() / 14.0)
        p.fillRect(QRectF(sx, slat_area.top(), 8, slat_area.height()), QColor("#7A614B"))

    # Minimalist pendant chandelier
    p.setPen(QPen(QColor("#2F2D2A"), 3))
    p.drawLine(QPointF(width * 0.44, 0), QPointF(width * 0.44, height * 0.24))
    p.drawLine(QPointF(width * 0.53, 0), QPointF(width * 0.53, height * 0.24))
    p.setBrush(QColor("#C89D5C"))
    p.setPen(QPen(QColor("#8E6B38"), 2))
    p.drawRoundedRect(QRectF(width * 0.35, height * 0.24, width * 0.26, 14), 7, 7)

    # Sculptural low-profile sofa
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(35, 30, 26, 70))
    p.drawRoundedRect(QRectF(width * 0.22, height * 0.69, width * 0.48, 30), 14, 14)

    p.setBrush(QColor("#CFC8BE"))
    p.drawRoundedRect(QRectF(width * 0.23, height * 0.52, width * 0.45, height * 0.18), 16, 16)
    p.setBrush(QColor("#DED8CE"))
    p.drawRoundedRect(QRectF(width * 0.25, height * 0.58, width * 0.20, height * 0.11), 10, 10)
    p.drawRoundedRect(QRectF(width * 0.46, height * 0.58, width * 0.20, height * 0.11), 10, 10)

    # Travertine coffee table
    p.setBrush(QColor("#B5AAA0"))
    p.drawRoundedRect(QRectF(width * 0.34, height * 0.75, width * 0.24, height * 0.09), 8, 8)
    p.setBrush(QColor("#8E8379"))
    p.drawRoundedRect(QRectF(width * 0.38, height * 0.81, width * 0.16, height * 0.06), 4, 4)

    # Subtle architectural floor plank lines
    p.setPen(QPen(QColor(50, 40, 30, 45), 1))
    for i in range(6):
        y = height * (0.72 + i * 0.05)
        p.drawLine(QPointF(0, y), QPointF(width, y))

    p.end()
    return pix


def make_clay_input_pixmap(source: QPixmap) -> QPixmap:
    """Create a realistic desaturated 3ds Max Clay/AO pass from the source render."""
    gray = source.toImage().convertToFormat(QImage.Format_Grayscale8)
    rgba = gray.convertToFormat(QImage.Format_ARGB32)

    result = QPixmap(rgba.size())
    result.fill(QColor("#D8D3CA"))
    p = QPainter(result)
    p.drawImage(0, 0, rgba)
    # Warm clay tint + subtle viewport AO vignette
    p.fillRect(result.rect(), QColor(214, 208, 198, 65))
    grad = QRadialGradient(result.width() * 0.5, result.height() * 0.5, result.width() * 0.72)
    grad.setColorAt(0.0, QColor(0, 0, 0, 0))
    grad.setColorAt(1.0, QColor(18, 18, 22, 72))
    p.fillRect(result.rect(), grad)
    p.end()
    return result


def make_graded_variation(
    source: QPixmap,
    grade_tint: Tuple[int, int, int, int] = (0, 0, 0, 0),
    warmth: int = 0,
) -> QPixmap:
    """Create a subtle lighting/color variation of the base render for History items."""
    if grade_tint[3] == 0 and warmth == 0:
        return source
    out = QPixmap(source)
    p = QPainter(out)
    if grade_tint[3] > 0:
        p.fillRect(out.rect(), QColor(*grade_tint))
    if warmth != 0:
        if warmth > 0:
            p.fillRect(out.rect(), QColor(255, 185, 110, min(80, warmth)))
        else:
            p.fillRect(out.rect(), QColor(100, 155, 255, min(80, -warmth)))
    p.end()
    return out


def make_reference_swatch_pixmap(colors: Tuple[str, str, str], title: str) -> QPixmap:
    """Generate a crisp visual moodboard reference thumbnail."""
    pix = QPixmap(180, 108)
    pix.fill(QColor(colors[0]))
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, 180, 108)
    grad.setColorAt(0.0, QColor(colors[0]))
    grad.setColorAt(0.65, QColor(colors[1]))
    grad.setColorAt(1.0, QColor(colors[2]))
    p.fillRect(pix.rect(), grad)

    # Architectural material swatch bars
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(colors[1]))
    p.drawRoundedRect(12, 12, 62, 62, 8, 8)
    p.setBrush(QColor(colors[2]))
    p.drawRoundedRect(82, 12, 42, 42, 8, 8)
    p.setBrush(QColor(255, 255, 255, 40))
    p.drawRoundedRect(130, 12, 38, 62, 8, 8)

    p.fillRect(0, 78, 180, 30, QColor(18, 18, 22, 170))
    p.setPen(QColor("#EAECEF"))
    f = QFont("Segoe UI", 9)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRect(10, 78, 160, 30), Qt.AlignVCenter | Qt.AlignLeft, title)
    p.end()
    return pix


# ---------------------------------------------------------------------------
# Reusable Bento & Widget Building Blocks
# ---------------------------------------------------------------------------

class BentoCard(QtWidgets.QFrame):
    """Collapsible Pro DCC Bento Card with crisp header, badge, and smooth collapse."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        badge_text: str = "",
        badge_color: str = COLORS["accent"],
        collapsed: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("BentoCard")
        self._collapsed = collapsed

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header button bar
        self.header_btn = QtWidgets.QFrame()
        self.header_btn.setObjectName("BentoHeader")
        self.header_btn.setCursor(Qt.PointingHandCursor)
        self.header_btn.setMinimumHeight(34)
        hl = QtWidgets.QHBoxLayout(self.header_btn)
        hl.setContentsMargins(12, 6, 10, 6)
        hl.setSpacing(8)

        self.chevron_lbl = QtWidgets.QLabel("▾" if not collapsed else "▸")
        self.chevron_lbl.setObjectName("BentoChevron")
        self.chevron_lbl.setFixedWidth(14)
        hl.addWidget(self.chevron_lbl)

        self.title_lbl = QtWidgets.QLabel(title)
        self.title_lbl.setObjectName("BentoTitle")
        hl.addWidget(self.title_lbl)

        hl.addStretch(1)

        if badge_text:
            self.badge_lbl = QtWidgets.QLabel(badge_text)
            self.badge_lbl.setObjectName("BentoBadge")
            self.badge_lbl.setStyleSheet(
                f"color: {badge_color}; background: rgba(255,255,255,0.05);"
                f"border: 1px solid {COLORS['border']}; border-radius: 4px;"
                f"padding: 1px 7px; font-size: 11px; font-weight: 600;"
            )
            hl.addWidget(self.badge_lbl)

        outer.addWidget(self.header_btn)

        # Content container
        self.body = QtWidgets.QWidget()
        self.body.setObjectName("BentoBody")
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(12, 8, 12, 12)
        self.body_layout.setSpacing(9)
        self.body.setVisible(not collapsed)
        outer.addWidget(self.body)

        self.header_btn.mousePressEvent = self._on_header_click

    def _on_header_click(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.body.setVisible(not collapsed)
        self.chevron_lbl.setText("▸" if collapsed else "▾")
        self.toggled.emit(collapsed)


class ResizablePromptEdit(QtWidgets.QWidget):
    """Prompt QPlainTextEdit with an integrated bottom drag-handle for smooth resizing."""

    textChanged = Signal()

    def __init__(self, initial_text: str = "", parent=None):
        super().__init__(parent)
        self._prompt_height = 96
        self._dragging = False
        self._drag_start_y = 0
        self._drag_start_h = 96

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        self.editor = QtWidgets.QPlainTextEdit(initial_text)
        self.editor.setObjectName("PromptEditor")
        self.editor.setPlaceholderText("Describe lighting, materials, atmosphere, camera mood...")
        self.editor.setFixedHeight(self._prompt_height)
        self.editor.textChanged.connect(self.textChanged.emit)
        layout.addWidget(self.editor)

        self.grip = QtWidgets.QFrame()
        self.grip.setObjectName("PromptResizeGrip")
        self.grip.setFixedHeight(8)
        self.grip.setCursor(Qt.SizeVerCursor)
        self.grip.setToolTip("Drag vertically to resize prompt box")
        grip_l = QtWidgets.QHBoxLayout(self.grip)
        grip_l.setContentsMargins(0, 2, 0, 2)
        bar = QtWidgets.QFrame()
        bar.setFixedSize(36, 3)
        bar.setStyleSheet(f"background: {COLORS['border']}; border-radius: 1px;")
        grip_l.addStretch(1)
        grip_l.addWidget(bar)
        grip_l.addStretch(1)
        layout.addWidget(self.grip)

        self.grip.mousePressEvent = self._grip_press
        self.grip.mouseMoveEvent = self._grip_move
        self.grip.mouseReleaseEvent = self._grip_release

    def _grip_press(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._drag_start_y = event.globalPos().y() if hasattr(event, "globalPos") else int(event.globalPosition().y())
            self._drag_start_h = self._prompt_height

    def _grip_move(self, event) -> None:
        if self._dragging:
            gy = event.globalPos().y() if hasattr(event, "globalPos") else int(event.globalPosition().y())
            delta = gy - self._drag_start_y
            self._prompt_height = max(66, min(260, self._drag_start_h + delta))
            self.editor.setFixedHeight(self._prompt_height)

    def _grip_release(self, _event) -> None:
        self._dragging = False

    def text(self) -> str:
        return self.editor.toPlainText()

    def set_text(self, value: str) -> None:
        self.editor.setPlainText(value)


class SegmentedToggleGroup(QtWidgets.QFrame):
    """Crisp DCC segmented control (e.g., 1K | 2K | 4K | 8K or Input | Result | A|B | Ghost)."""

    changed = Signal(str)

    def __init__(self, options: List[str], default: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("SegmentedContainer")
        self._buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)

        for opt in options:
            btn = QtWidgets.QPushButton(opt)
            btn.setObjectName("SegButton")
            btn.setCheckable(True)
            btn.setMinimumHeight(26)
            btn.setCursor(Qt.PointingHandCursor)
            self._group.addButton(btn)
            layout.addWidget(btn)
            self._buttons[opt] = btn
            btn.clicked.connect(lambda _checked=False, val=opt: self.changed.emit(val))

        target = default if default in self._buttons else options[0]
        self._buttons[target].setChecked(True)

    def current(self) -> str:
        for opt, btn in self._buttons.items():
            if btn.isChecked():
                return opt
        return ""

    def set_current(self, value: str, emit: bool = False) -> None:
        if value in self._buttons:
            self._buttons[value].setChecked(True)
            if emit:
                self.changed.emit(value)


# ---------------------------------------------------------------------------
# Interactive Preview Canvas
# ---------------------------------------------------------------------------

class PreviewCanvas(QtWidgets.QWidget):
    """
    Interactive ArchViz viewport supporting:
    - Input (desaturated clay) / Result (full color) / A|B draggable split / Ghost blend
    - Smooth Zoom & Pan (wheel + middle/space drag)
    - Interactive Mask painting (Brush / Erase / Feather / Invert / Clear / WireColor)
    - Interactive Edit Studio bounding boxes & pins (Click / Box / Move / two-way selection)
    """

    zoomChanged = Signal(float)
    editBoxSelected = Signal(int)
    editBoxCreated = Signal(str, QRectF)  # kind, norm_rect
    editBoxMoved = Signal(int, QRectF)
    maskModified = Signal(bool)  # has_mask
    statusToast = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewCanvas")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(280, 220)

        # Load base architectural image
        if os.path.isfile(DEFAULT_IMAGE_PATH):
            base_pix = QPixmap(DEFAULT_IMAGE_PATH)
            if base_pix.isNull():
                base_pix = build_architectural_fallback()
        else:
            base_pix = build_architectural_fallback()

        self._base_result = base_pix
        self._result_pixmap = QPixmap(base_pix)
        self._input_pixmap = make_clay_input_pixmap(base_pix)
        self._compare_a_pixmap: Optional[QPixmap] = None
        self._compare_a_label = "Input Clay"

        # Viewport transform
        self._view_mode = "Result"  # Input | Result | A|B | Ghost
        self._split_ratio = 0.50
        self._ghost_opacity = 0.50
        self._zoom = 1.0
        self._fit_mode = True
        self._pan_offset = QPointF(0.0, 0.0)
        self._panning = False
        self._pan_start = QPoint()
        self._pan_origin = QPointF()
        self._dragging_split = False

        # Mask overlay state
        self._mask_mode = False
        self._show_mask = True
        self._mask_tool = "Brush"  # Brush | Erase
        self._mask_size = 36
        self._mask_feather = 18
        self._mask_margin = 6
        self._mask_image = QImage(self._base_result.size(), QImage.Format_ARGB32_Premultiplied)
        self._mask_image.fill(Qt.transparent)
        self._mask_undo: List[QImage] = []
        self._mask_redo: List[QImage] = []
        self._painting_mask = False
        self._last_mask_pt: Optional[QPointF] = None
        self._hover_pos: Optional[QPoint] = None

        # Edit boxes state
        self._edit_mode = False
        self._show_boxes = True
        self._edit_tool = "Box"  # Click | Box | Move
        self._edit_boxes: List[EditBoxItem] = []
        self._selected_edit_id: Optional[int] = None
        self._drawing_box = False
        self._box_start_norm: Optional[QPointF] = None
        self._box_curr_norm: Optional[QPointF] = None
        self._moving_box_id: Optional[int] = None
        self._move_start_norm: Optional[QPointF] = None
        self._move_orig_rect: Optional[QRectF] = None

        # Subtle layer tint preview
        self._layer_tint: Optional[QColor] = None
        self._layer_tint_opacity: float = 0.0

        # Sky BG & Contour preview toggles
        self._sky_bg_enabled = False
        self._contour_enabled = False

        # Generation progress overlay
        self._is_generating = False
        self._gen_progress = 0

    # --- Public State Setters ---

    def image_size(self) -> QSize:
        return self._base_result.size()

    def base_pixmap(self) -> QPixmap:
        return self._base_result

    def result_pixmap(self) -> QPixmap:
        return self._result_pixmap

    def set_result_pixmap(self, pix: QPixmap) -> None:
        self._result_pixmap = pix
        self.update()

    def set_compare_a_source(self, pix: Optional[QPixmap], label: str = "Input Clay") -> None:
        self._compare_a_pixmap = pix
        self._compare_a_label = label
        self.update()

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        self.update()

    def view_mode(self) -> str:
        return self._view_mode

    def set_zoom_fit(self) -> None:
        self._fit_mode = True
        self._pan_offset = QPointF(0.0, 0.0)
        self._recompute_fit_zoom()
        self.update()

    def set_zoom_100(self) -> None:
        self._fit_mode = False
        self._zoom = 1.0
        self._pan_offset = QPointF(0.0, 0.0)
        self.zoomChanged.emit(self._zoom)
        self.update()

    def set_mask_mode(self, active: bool) -> None:
        self._mask_mode = active
        self.update()

    def set_show_mask(self, show: bool) -> None:
        self._show_mask = show
        self.update()

    def set_mask_tool(self, tool: str) -> None:
        self._mask_tool = tool
        self.update()

    def set_mask_params(self, size: int, feather: int, margin: int) -> None:
        self._mask_size = size
        self._mask_feather = feather
        self._mask_margin = margin
        self.update()

    def set_edit_mode(self, active: bool) -> None:
        self._edit_mode = active
        self.update()

    def set_show_boxes(self, show: bool) -> None:
        self._show_boxes = show
        self.update()

    def set_edit_tool(self, tool: str) -> None:
        self._edit_tool = tool
        self.update()

    def set_edit_boxes(self, boxes: List[EditBoxItem], selected_id: Optional[int]) -> None:
        self._edit_boxes = boxes
        self._selected_edit_id = selected_id
        self.update()

    def set_selected_edit_id(self, item_id: Optional[int]) -> None:
        self._selected_edit_id = item_id
        self.update()

    def set_sky_bg(self, enabled: bool) -> None:
        self._sky_bg_enabled = enabled
        self.update()

    def set_contour_preview(self, enabled: bool) -> None:
        self._contour_enabled = enabled
        self.update()

    def set_generating(self, active: bool, progress: int = 0) -> None:
        self._is_generating = active
        self._gen_progress = progress
        self.update()

    # --- Mask Actions ---

    def _push_mask_undo(self) -> None:
        self._mask_undo.append(self._mask_image.copy())
        if len(self._mask_undo) > 20:
            self._mask_undo.pop(0)
        self._mask_redo.clear()

    def undo_mask(self) -> None:
        if not self._mask_undo:
            self.statusToast.emit("Mask Undo stack is empty")
            return
        self._mask_redo.append(self._mask_image.copy())
        self._mask_image = self._mask_undo.pop()
        self.maskModified.emit(True)
        self.update()

    def redo_mask(self) -> None:
        if not self._mask_redo:
            self.statusToast.emit("Mask Redo stack is empty")
            return
        self._mask_undo.append(self._mask_image.copy())
        self._mask_image = self._mask_redo.pop()
        self.maskModified.emit(True)
        self.update()

    def clear_mask(self) -> None:
        self._push_mask_undo()
        self._mask_image.fill(Qt.transparent)
        self.maskModified.emit(False)
        self.update()
        self.statusToast.emit("Mask cleared")

    def invert_mask(self) -> None:
        self._push_mask_undo()
        w, h = self._mask_image.width(), self._mask_image.height()
        inv = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        inv.fill(QColor(232, 78, 102, 155))
        p = QPainter(inv)
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        p.drawImage(0, 0, self._mask_image)
        p.end()
        self._mask_image = inv
        self._show_mask = True
        self.maskModified.emit(True)
        self.update()
        self.statusToast.emit("Mask inverted")

    def apply_wirecolor_demo_mask(self) -> None:
        """Simulate picking a 3ds Max WireColor ID (sofa region) into the mask."""
        self._push_mask_undo()
        w, h = self._mask_image.width(), self._mask_image.height()
        p = QPainter(self._mask_image)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(232, 78, 102, 150))
        p.drawRoundedRect(QRectF(w * 0.21, h * 0.51, w * 0.48, h * 0.21), 24, 24)
        p.end()
        self._show_mask = True
        self.maskModified.emit(True)
        self.update()
        self.statusToast.emit("WireColor ID #04 (Sofa_Main) added to Mask")

    # --- Coordinate Helpers ---

    def _recompute_fit_zoom(self) -> None:
        iw, ih = max(1, self._base_result.width()), max(1, self._base_result.height())
        avail_w = max(80, self.width() - 32)
        avail_h = max(80, self.height() - 32)
        self._zoom = min(avail_w / iw, avail_h / ih)
        self.zoomChanged.emit(self._zoom)

    def _image_rect(self) -> QRectF:
        iw = self._base_result.width() * self._zoom
        ih = self._base_result.height() * self._zoom
        cx = self.width() * 0.5 + self._pan_offset.x()
        cy = self.height() * 0.5 + self._pan_offset.y()
        return QRectF(cx - iw * 0.5, cy - ih * 0.5, iw, ih)

    def _widget_to_image(self, pt: QPoint) -> QPointF:
        r = self._image_rect()
        if r.width() <= 0 or r.height() <= 0:
            return QPointF(0, 0)
        nx = (pt.x() - r.left()) / r.width()
        ny = (pt.y() - r.top()) / r.height()
        return QPointF(nx * self._base_result.width(), ny * self._base_result.height())

    def _widget_to_norm(self, pt: QPoint) -> QPointF:
        r = self._image_rect()
        if r.width() <= 0 or r.height() <= 0:
            return QPointF(0.5, 0.5)
        nx = max(0.0, min(1.0, (pt.x() - r.left()) / r.width()))
        ny = max(0.0, min(1.0, (pt.y() - r.top()) / r.height()))
        return QPointF(nx, ny)

    def _norm_to_widget_rect(self, nr: QRectF) -> QRectF:
        r = self._image_rect()
        return QRectF(
            r.left() + nr.x() * r.width(),
            r.top() + nr.y() * r.height(),
            nr.width() * r.width(),
            nr.height() * r.height(),
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_mode:
            self._recompute_fit_zoom()

    # --- Mask Painting ---

    def _paint_mask_dab(self, img_pt: QPointF) -> None:
        p = QPainter(self._mask_image)
        p.setRenderHint(QPainter.Antialiasing)
        radius = max(2.0, self._mask_size * 0.5 / max(0.25, self._zoom))
        feather_ratio = max(0.0, min(0.95, self._mask_feather / 100.0))

        if self._mask_tool == "Erase":
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            grad = QRadialGradient(img_pt, radius)
            grad.setColorAt(0.0, QColor(0, 0, 0, 255))
            grad.setColorAt(max(0.05, 1.0 - feather_ratio), QColor(0, 0, 0, 220))
            grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawEllipse(img_pt, radius, radius)
        else:
            grad = QRadialGradient(img_pt, radius)
            grad.setColorAt(0.0, QColor(232, 78, 102, 165))
            grad.setColorAt(max(0.05, 1.0 - feather_ratio), QColor(232, 78, 102, 145))
            grad.setColorAt(1.0, QColor(232, 78, 102, 0))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawEllipse(img_pt, radius, radius)
        p.end()

    # --- Mouse & Wheel Events ---

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        self._fit_mode = False
        factor = 1.12 if delta > 0 else 1.0 / 1.12
        new_zoom = max(0.2, min(4.0, self._zoom * factor))
        self._zoom = new_zoom
        self.zoomChanged.emit(self._zoom)
        self.update()

    def mousePressEvent(self, event) -> None:
        pos = _event_pos(event)
        if event.button() == Qt.MiddleButton or (
            event.button() == Qt.LeftButton and (event.modifiers() & Qt.AltModifier)
        ):
            self._panning = True
            self._pan_start = pos
            self._pan_origin = QPointF(self._pan_offset)
            self.setCursor(Qt.ClosedHandCursor)
            return

        if event.button() != Qt.LeftButton:
            return

        # Priority 1: Split handle in A|B mode
        img_rect = self._image_rect()
        if self._view_mode == "A|B":
            split_x = img_rect.left() + img_rect.width() * self._split_ratio
            if abs(pos.x() - split_x) <= 14:
                self._dragging_split = True
                self.setCursor(Qt.SplitHCursor)
                return

        # Priority 2: Mask brush painting
        if self._mask_mode:
            self._push_mask_undo()
            self._painting_mask = True
            img_pt = self._widget_to_image(pos)
            self._paint_mask_dab(img_pt)
            self._last_mask_pt = img_pt
            self.maskModified.emit(True)
            self.update()
            return

        # Priority 3: Edit Studio interactive canvas
        if (self._edit_mode or self._show_boxes) and img_rect.contains(pos):
            norm_pt = self._widget_to_norm(pos)
            hit_box = self._hit_test_box(norm_pt)

            if self._edit_tool == "Move":
                if hit_box is not None:
                    self._selected_edit_id = hit_box.item_id
                    self._moving_box_id = hit_box.item_id
                    self._move_start_norm = norm_pt
                    self._move_orig_rect = QRectF(hit_box.rect_norm)
                    self.editBoxSelected.emit(hit_box.item_id)
                    self.update()
                    return
            elif self._edit_tool == "Click":
                if hit_box is not None:
                    self._selected_edit_id = hit_box.item_id
                    self.editBoxSelected.emit(hit_box.item_id)
                    self.update()
                    return
                if self._edit_mode:
                    box_r = QRectF(
                        max(0.02, norm_pt.x() - 0.045),
                        max(0.02, norm_pt.y() - 0.045),
                        0.09,
                        0.09,
                    )
                    self.editBoxCreated.emit("point", box_r)
                    return
            elif self._edit_tool == "Box":
                if hit_box is not None and not self._edit_mode:
                    self._selected_edit_id = hit_box.item_id
                    self.editBoxSelected.emit(hit_box.item_id)
                    self.update()
                    return
                if self._edit_mode:
                    # Clicking inside existing box selects it; dragging creates a new box
                    self._drawing_box = True
                    self._box_start_norm = norm_pt
                    self._box_curr_norm = norm_pt
                    if hit_box is not None:
                        self._selected_edit_id = hit_box.item_id
                        self.editBoxSelected.emit(hit_box.item_id)
                    self.update()
                    return
                elif hit_box is not None:
                    self._selected_edit_id = hit_box.item_id
                    self.editBoxSelected.emit(hit_box.item_id)
                    self.update()
                    return

        # Fallback: Ghost opacity scrub or click-drag pan
        if self._view_mode == "Ghost" and img_rect.contains(pos):
            self._ghost_opacity = max(0.05, min(0.95, (pos.x() - img_rect.left()) / max(1.0, img_rect.width())))
            self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = _event_pos(event)
        self._hover_pos = pos

        if self._panning:
            delta = pos - self._pan_start
            self._pan_offset = self._pan_origin + QPointF(delta.x(), delta.y())
            self.update()
            return

        if self._dragging_split:
            r = self._image_rect()
            if r.width() > 0:
                self._split_ratio = max(0.04, min(0.96, (pos.x() - r.left()) / r.width()))
                self.update()
            return

        if self._painting_mask:
            img_pt = self._widget_to_image(pos)
            if self._last_mask_pt is not None:
                dist = math.hypot(img_pt.x() - self._last_mask_pt.x(), img_pt.y() - self._last_mask_pt.y())
                steps = max(1, int(dist / 6.0))
                for i in range(1, steps + 1):
                    t = i / steps
                    interp = QPointF(
                        self._last_mask_pt.x() + (img_pt.x() - self._last_mask_pt.x()) * t,
                        self._last_mask_pt.y() + (img_pt.y() - self._last_mask_pt.y()) * t,
                    )
                    self._paint_mask_dab(interp)
            else:
                self._paint_mask_dab(img_pt)
            self._last_mask_pt = img_pt
            self.update()
            return

        if self._moving_box_id is not None and self._move_start_norm is not None and self._move_orig_rect is not None:
            curr = self._widget_to_norm(pos)
            dx = curr.x() - self._move_start_norm.x()
            dy = curr.y() - self._move_start_norm.y()
            nx = max(0.0, min(1.0 - self._move_orig_rect.width(), self._move_orig_rect.x() + dx))
            ny = max(0.0, min(1.0 - self._move_orig_rect.height(), self._move_orig_rect.y() + dy))
            new_rect = QRectF(nx, ny, self._move_orig_rect.width(), self._move_orig_rect.height())
            self.editBoxMoved.emit(self._moving_box_id, new_rect)
            self.update()
            return

        if self._drawing_box and self._box_start_norm is not None:
            self._box_curr_norm = self._widget_to_norm(pos)
            self.update()
            return

        # Hover cursors
        if self._view_mode == "A|B":
            r = self._image_rect()
            split_x = r.left() + r.width() * self._split_ratio
            if abs(pos.x() - split_x) <= 14:
                self.setCursor(Qt.SplitHCursor)
                self.update()
                return
        if self._mask_mode:
            self.setCursor(Qt.CrossCursor)
            self.update()
            return
        self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
        if self._dragging_split:
            self._dragging_split = False
            self.setCursor(Qt.ArrowCursor)
        if self._painting_mask:
            self._painting_mask = False
            self._last_mask_pt = None
        if self._moving_box_id is not None:
            self._moving_box_id = None
        if self._drawing_box:
            self._drawing_box = False
            if self._box_start_norm is not None and self._box_curr_norm is not None:
                rect = QRectF(self._box_start_norm, self._box_curr_norm).normalized()
                if rect.width() > 0.03 and rect.height() > 0.03:
                    self.editBoxCreated.emit("box", rect)
            self._box_start_norm = None
            self._box_curr_norm = None
            self.update()

    def leaveEvent(self, _event) -> None:
        self._hover_pos = None
        self.update()

    def _hit_test_box(self, norm_pt: QPointF) -> Optional[EditBoxItem]:
        for item in reversed(self._edit_boxes):
            if item.enabled and item.rect_norm.contains(norm_pt):
                return item
        return None

    # --- Rendering ---

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        # Dark architectural viewport canvas with subtle grid dots
        p.fillRect(self.rect(), QColor("#141416"))
        p.setPen(QColor("#232327"))
        step = 24
        for gx in range(12, self.width(), step):
            for gy in range(12, self.height(), step):
                p.drawPoint(gx, gy)

        r = self._image_rect()

        # Drop shadow under render frame
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(r.adjusted(-2, 2, 4, 8), 6, 6)

        # Draw main image based on View Mode
        p.save()
        clip_path = QPainterPath()
        clip_path.addRoundedRect(r, 4, 4)
        p.setClipPath(clip_path)

        a_pix = self._compare_a_pixmap if self._compare_a_pixmap is not None else self._input_pixmap
        b_pix = self._result_pixmap

        if self._view_mode == "Input":
            p.drawPixmap(r.toRect(), self._input_pixmap)
        elif self._view_mode == "Result":
            p.drawPixmap(r.toRect(), b_pix)
        elif self._view_mode == "A|B":
            split_x = r.left() + r.width() * self._split_ratio
            p.save()
            p.setClipRect(QRectF(r.left(), r.top(), split_x - r.left(), r.height()))
            p.drawPixmap(r.toRect(), a_pix)
            p.restore()

            p.save()
            p.setClipRect(QRectF(split_x, r.top(), r.right() - split_x, r.height()))
            p.drawPixmap(r.toRect(), b_pix)
            p.restore()
        elif self._view_mode == "Ghost":
            p.drawPixmap(r.toRect(), a_pix)
            p.setOpacity(self._ghost_opacity)
            p.drawPixmap(r.toRect(), b_pix)
            p.setOpacity(1.0)

        # Optional Sky BG atmospheric hint
        if self._sky_bg_enabled and self._view_mode != "Input":
            sky_grad = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.38))
            sky_grad.setColorAt(0.0, QColor(115, 175, 240, 38))
            sky_grad.setColorAt(1.0, QColor(115, 175, 240, 0))
            p.fillRect(r, sky_grad)

        # Optional Contour overlay simulation
        if self._contour_enabled:
            p.setPen(QPen(QColor(75, 137, 255, 85), 1))
            p.drawRect(r.adjusted(10, 10, -10, -10))

        # Mask Overlay
        if self._show_mask:
            p.drawImage(r.toRect(), self._mask_image)

        p.restore()

        # Frame border
        p.setPen(QPen(QColor(COLORS["border"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 4, 4)

        # A|B Split Handle
        if self._view_mode == "A|B":
            split_x = r.left() + r.width() * self._split_ratio
            p.setPen(QPen(QColor(COLORS["accent"]), 2))
            p.drawLine(QPointF(split_x, r.top()), QPointF(split_x, r.bottom()))

            cy = r.center().y()
            p.setBrush(QColor(COLORS["bg_card"]))
            p.setPen(QPen(QColor(COLORS["accent"]), 2))
            p.drawEllipse(QPointF(split_x, cy), 14, 14)
            p.setPen(QColor(COLORS["text_primary"]))
            f = QFont("Segoe UI", 8)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(split_x - 14, cy - 10, 28, 20), Qt.AlignCenter, "◂▸")

            self._draw_hud_pill(p, QPointF(r.left() + 12, r.top() + 12), f"A: {self._compare_a_label}")
            self._draw_hud_pill(p, QPointF(r.right() - 88, r.top() + 12), "B: Result", accent=True)
        elif self._view_mode == "Input":
            self._draw_hud_pill(p, QPointF(r.left() + 12, r.top() + 12), "INPUT • CLAY PASS")
        elif self._view_mode == "Ghost":
            pct = int(self._ghost_opacity * 100)
            self._draw_hud_pill(p, QPointF(r.left() + 12, r.top() + 12), f"GHOST BLEND {pct}% (Drag)")

        # Edit Studio Bounding Boxes
        if self._show_boxes or self._edit_mode:
            for item in self._edit_boxes:
                if not item.enabled:
                    continue
                br = self._norm_to_widget_rect(item.rect_norm)
                is_sel = item.item_id == self._selected_edit_id
                c = QColor(item.color)

                fill_c = QColor(c)
                fill_c.setAlpha(46 if is_sel else 20)
                p.setBrush(fill_c)
                pen = QPen(c, 2.2 if is_sel else 1.4)
                if not is_sel:
                    pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.drawRoundedRect(br, 6, 6)

                # Tag pill in top-left of box
                tag = f"#{item.item_id} {item.action}"
                f = QFont("Segoe UI", 8)
                f.setBold(True)
                p.setFont(f)
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(tag) + 14 if hasattr(fm, "horizontalAdvance") else fm.width(tag) + 14
                tag_rect = QRectF(br.left(), max(r.top() + 4, br.top() - 21), tw, 19)
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawRoundedRect(tag_rect, 4, 4)
                p.setPen(QColor("#FFFFFF"))
                p.drawText(tag_rect, Qt.AlignCenter, tag)

                # Pin center marker if point kind
                if item.kind == "point":
                    p.setBrush(c)
                    p.setPen(QPen(QColor("#FFFFFF"), 1.5))
                    p.drawEllipse(br.center(), 5, 5)

            # Live rubber-band box while dragging
            if self._drawing_box and self._box_start_norm is not None and self._box_curr_norm is not None:
                live_norm = QRectF(self._box_start_norm, self._box_curr_norm).normalized()
                live_r = self._norm_to_widget_rect(live_norm)
                p.setPen(QPen(QColor(COLORS["accent"]), 2, Qt.DashLine))
                p.setBrush(QColor(75, 137, 255, 36))
                p.drawRoundedRect(live_r, 6, 6)

        # Live Mask Brush Cursor
        if self._mask_mode and self._hover_pos is not None and r.contains(self._hover_pos):
            rad = max(3.0, self._mask_size * 0.5)
            p.setBrush(Qt.NoBrush)
            col = QColor("#EAECEF") if self._mask_tool == "Brush" else QColor("#E5A93B")
            p.setPen(QPen(col, 1.5))
            p.drawEllipse(QPointF(self._hover_pos), rad, rad)

        # Simulated Generation Progress Overlay
        if self._is_generating:
            p.fillRect(r, QColor(14, 14, 18, 125))
            card_w, card_h = 270, 68
            cx = r.center().x() - card_w * 0.5
            cy = r.center().y() - card_h * 0.5
            box_r = QRectF(cx, cy, card_w, card_h)
            p.setBrush(QColor(COLORS["bg_card"]))
            p.setPen(QPen(QColor(COLORS["accent"]), 1.2))
            p.drawRoundedRect(box_r, 8, 8)
            p.setPen(QColor(COLORS["text_primary"]))
            f = QFont("Segoe UI", 9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(
                QRectF(cx + 14, cy + 10, card_w - 28, 22),
                Qt.AlignLeft | Qt.AlignVCenter,
                f"Rendering AI Variation... {self._gen_progress}%",
            )
            bar_bg = QRectF(cx + 14, cy + 40, card_w - 28, 10)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(COLORS["bg_recessed"]))
            p.drawRoundedRect(bar_bg, 5, 5)
            bar_fg = QRectF(cx + 14, cy + 40, (card_w - 28) * (self._gen_progress / 100.0), 10)
            p.setBrush(QColor(COLORS["accent"]))
            p.drawRoundedRect(bar_fg, 5, 5)

        p.end()

    def _draw_hud_pill(self, p: QPainter, top_left: QPointF, text: str, accent: bool = False) -> None:
        f = QFont("Segoe UI", 8)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text) + 18 if hasattr(fm, "horizontalAdvance") else fm.width(text) + 18
        rect = QRectF(top_left.x(), top_left.y(), tw, 22)
        p.setPen(QPen(QColor(COLORS["accent"] if accent else COLORS["border"]), 1))
        p.setBrush(QColor(22, 22, 26, 215))
        p.drawRoundedRect(rect, 5, 5)
        p.setPen(QColor(COLORS["text_primary"]))
        p.drawText(rect, Qt.AlignCenter, text)


# ---------------------------------------------------------------------------
# Inspector Cards & Filmstrip Thumbnail Widget
# ---------------------------------------------------------------------------

class QueuedEditCard(QtWidgets.QFrame):
    """Vertical Edit Studio card with #id, color badge, and inline editable prompt field."""

    selected = Signal(int)
    deleted = Signal(int)
    toggled = Signal(int, bool)
    promptChanged = Signal(int, str)

    def __init__(self, item: EditBoxItem, is_selected: bool = False, parent=None):
        super().__init__(parent)
        self.item_id = item.item_id
        self.setObjectName("QueuedEditCard")
        self.setProperty("selected", is_selected)
        self.setCursor(Qt.PointingHandCursor)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 9)
        layout.setSpacing(6)

        # Header row
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)

        dot = QtWidgets.QFrame()
        dot.setFixedSize(10, 10)
        dot.setStyleSheet(f"background: {item.color}; border-radius: 5px;")
        top.addWidget(dot)

        id_lbl = QtWidgets.QLabel(f"#{item.item_id}")
        id_lbl.setStyleSheet(f"color: {item.color}; font-weight: 700; font-size: 12px;")
        top.addWidget(id_lbl)

        action_lbl = QtWidgets.QLabel(item.action)
        action_lbl.setObjectName("MiniPillBadge")
        top.addWidget(action_lbl)

        if item.action == "Recolor":
            sw = QtWidgets.QFrame()
            sw.setFixedSize(14, 14)
            sw.setStyleSheet(f"background: {item.swatch}; border: 1px solid #555; border-radius: 3px;")
            top.addWidget(sw)

        top.addStretch(1)

        self.enable_cb = QtWidgets.QCheckBox()
        self.enable_cb.setChecked(item.enabled)
        self.enable_cb.setToolTip("Toggle edit box active")
        self.enable_cb.toggled.connect(lambda c: self.toggled.emit(self.item_id, c))
        top.addWidget(self.enable_cb)

        del_btn = QtWidgets.QPushButton("×")
        del_btn.setObjectName("MicroIconBtn")
        del_btn.setFixedSize(22, 22)
        del_btn.setToolTip("Remove edit item")
        del_btn.clicked.connect(lambda: self.deleted.emit(self.item_id))
        top.addWidget(del_btn)

        layout.addLayout(top)

        # Inline editable prompt field right inside the card
        self.prompt_input = QtWidgets.QLineEdit(item.prompt)
        self.prompt_input.setObjectName("InlineEditPrompt")
        self.prompt_input.setPlaceholderText("Describe change for this region...")
        self.prompt_input.setMinimumHeight(28)
        self.prompt_input.textChanged.connect(lambda txt: self.promptChanged.emit(self.item_id, txt))
        layout.addWidget(self.prompt_input)

        # Subtle coordinates footer
        r = item.rect_norm
        meta = QtWidgets.QLabel(
            f"{item.kind.title()} • x:{int(r.x()*100)}% y:{int(r.y()*100)}% • "
            f"{'Flip H • ' if item.flip_h else ''}{item.rotation}°"
        )
        meta.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
        layout.addWidget(meta)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.item_id)
        super().mousePressEvent(event)

    def set_selected(self, sel: bool) -> None:
        self.setProperty("selected", sel)
        self.style().unpolish(self)
        self.style().polish(self)


class HistoryThumbCard(QtWidgets.QFrame):
    """Horizontal filmstrip card showing thumbnail, index/model badge, and star toggle."""

    clicked = Signal(int)
    starToggled = Signal(int)

    def __init__(self, entry: HistoryEntry, thumb_pix: QPixmap, selected: bool = False, parent=None):
        super().__init__(parent)
        self.entry_id = entry.entry_id
        self.setObjectName("HistoryThumbCard")
        self.setProperty("selected", selected)
        self.setFixedSize(134, 82)
        self.setCursor(Qt.PointingHandCursor)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(3)

        # Thumbnail container
        img_wrap = QtWidgets.QWidget()
        img_wrap.setFixedHeight(52)
        img_l = QtWidgets.QGridLayout(img_wrap)
        img_l.setContentsMargins(0, 0, 0, 0)

        thumb_lbl = QtWidgets.QLabel()
        thumb_lbl.setAlignment(Qt.AlignCenter)
        scaled = thumb_pix.scaled(124, 52, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        thumb_lbl.setPixmap(scaled)
        thumb_lbl.setStyleSheet("border-radius: 4px; background: #141416;")
        img_l.addWidget(thumb_lbl, 0, 0)

        # Overlay row (index + star)
        ov = QtWidgets.QHBoxLayout()
        ov.setContentsMargins(4, 3, 4, 3)
        idx_lbl = QtWidgets.QLabel(f"#{entry.entry_id:02d}")
        idx_lbl.setStyleSheet(
            "background: rgba(16,16,20,0.82); color: #EAECEF; border-radius: 3px;"
            "padding: 1px 4px; font-size: 10px; font-weight: 700;"
        )
        ov.addWidget(idx_lbl, 0, Qt.AlignTop | Qt.AlignLeft)
        ov.addStretch(1)

        self.star_btn = QtWidgets.QPushButton("★" if entry.starred else "☆")
        self.star_btn.setFixedSize(18, 18)
        self.star_btn.setStyleSheet(
            f"background: rgba(16,16,20,0.82); border: none; border-radius: 3px;"
            f"color: {'#E5A93B' if entry.starred else '#A1A6B2'}; font-size: 11px; padding: 0px;"
        )
        self.star_btn.clicked.connect(lambda: self.starToggled.emit(self.entry_id))
        ov.addWidget(self.star_btn, 0, Qt.AlignTop | Qt.AlignRight)

        ov_widget = QtWidgets.QWidget()
        ov_widget.setLayout(ov)
        ov_widget.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        img_l.addWidget(ov_widget, 0, 0)
        layout.addWidget(img_wrap)

        # Footer meta
        foot = QtWidgets.QLabel(f"{entry.title} • {entry.resolution}")
        foot.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 10.5px;")
        foot.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(foot)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.entry_id)
        super().mousePressEvent(event)

    def set_selected(self, sel: bool) -> None:
        self.setProperty("selected", sel)
        self.style().unpolish(self)
        self.style().polish(self)


# ---------------------------------------------------------------------------
# Dialogs (Settings, Contour, Batch, Help)
# ---------------------------------------------------------------------------

class SettingsDialog(QtWidgets.QDialog):
    """Clean Pro DCC Settings dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Portal AI Settings")
        self.setMinimumWidth(420)
        self.setStyleSheet(_build_stylesheet())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        hdr = QtWidgets.QLabel("Portal AI Workstation Preferences")
        hdr.setStyleSheet("font-size: 14px; font-weight: 700; color: #EAECEF;")
        layout.addWidget(hdr)

        form = QtWidgets.QFormLayout()
        form.setSpacing(10)

        self.auto_grab = QtWidgets.QCheckBox("Auto-Grab VFB on render completion")
        self.auto_grab.setChecked(True)
        form.addRow("Scene Sync:", self.auto_grab)

        self.save_size = QtWidgets.QComboBox()
        self.save_size.addItems(["Original Render Size", "Force 2K (2048px)", "Force 4K (4096px)"])
        form.addRow("Save Size:", self.save_size)

        self.notifications = QtWidgets.QCheckBox("Show toast & subtle chime on completion")
        self.notifications.setChecked(True)
        form.addRow("Notifications:", self.notifications)

        cache_row = QtWidgets.QHBoxLayout()
        self.cache_spin = QtWidgets.QSpinBox()
        self.cache_spin.setRange(1, 50)
        self.cache_spin.setValue(8)
        self.cache_spin.setSuffix(" GB")
        clear_btn = QtWidgets.QPushButton("Clear Cache (1.4 GB)")
        clear_btn.clicked.connect(lambda: clear_btn.setText("Cache Cleared (0 MB)"))
        cache_row.addWidget(self.cache_spin)
        cache_row.addWidget(clear_btn)
        form.addRow("Disk Cache:", cache_row)

        layout.addLayout(form)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class ContourDialog(QtWidgets.QDialog):
    """Contour & Geometry Edge Extraction settings dialog."""

    def __init__(self, contour_enabled: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Contour & Edge Conditioning")
        self.setMinimumWidth(360)
        self.setStyleSheet(_build_stylesheet())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.enable_cb = QtWidgets.QCheckBox("Overlay Geometry Contour Guidance in Viewport")
        self.enable_cb.setChecked(contour_enabled)
        layout.addWidget(self.enable_cb)

        form = QtWidgets.QFormLayout()
        s1 = QtWidgets.QSlider(Qt.Horizontal)
        s1.setRange(1, 10)
        s1.setValue(4)
        s2 = QtWidgets.QSlider(Qt.Horizontal)
        s2.setRange(5, 100)
        s2.setValue(45)
        form.addRow("Line Weight:", s1)
        form.addRow("Edge Threshold:", s2)
        layout.addLayout(form)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class HelpDialog(QtWidgets.QDialog):
    """Quick Shortcuts & Concept C Workflow Guide."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Portal AI v1.30 — Shortcuts & Guide")
        self.setMinimumWidth(420)
        self.setStyleSheet(_build_stylesheet())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        txt = QtWidgets.QLabel(
            "<b>Concept C — Pro DCC Bento Workstation</b><br><br>"
            "• <b>1 / 2 / 3 / 4</b> — Switch Input / Result / A|B Split / Ghost<br>"
            "• <b>M</b> — Toggle Mask Studio Ribbon (Brush / Erase / WireColor)<br>"
            "• <b>E</b> — Toggle Edit Studio Boxes on Canvas<br>"
            "• <b>F</b> — Fit Viewport &nbsp;&nbsp;|&nbsp;&nbsp; <b>Wheel</b> — Zoom &nbsp;&nbsp;|&nbsp;&nbsp; <b>Mid-Drag</b> — Pan<br>"
            "• <b>Ctrl+G</b> — Generate AI Variation<br><br>"
            "<span style='color:#9EA3AE;'>Edit Boxes drawn on the canvas automatically create "
            "inline-editable Queued Edit Cards in the Right Inspector.</span>"
        )
        txt.setWordWrap(True)
        layout.addWidget(txt)

        ok = QtWidgets.QPushButton("Got It")
        ok.setObjectName("PrimaryCTA")
        ok.clicked.connect(self.accept)
        layout.addWidget(ok, 0, Qt.AlignRight)


# ---------------------------------------------------------------------------
# Main Window — Concept C: Pro DCC Bento Workstation
# ---------------------------------------------------------------------------

class PortalWorkstationWindow(QtWidgets.QMainWindow):
    """Concept C — Pro DCC Bento Workstation for Portal AI v1.30."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PortalMainWindow")
        self.setWindowTitle("Concept C — Pro DCC Bento Workstation (Portal AI UI Prototype)")
        self.resize(1360, 860)
        self.setMinimumSize(860, 600)
        self.setStyleSheet(_build_stylesheet())

        # Internal Prototype State
        self._prompt_undo_stack: List[str] = []
        self._edit_counter = 3
        self._recolor_swatch = "#C7B299"
        self._selected_edit_id: Optional[int] = 1
        self._history_filter = "All"
        self._compare_ab_history = False
        self._selected_history_id = 8
        self._gen_timer = QTimer(self)
        self._gen_timer.timeout.connect(self._on_gen_tick)
        self._gen_progress = 0

        self._edit_boxes: List[EditBoxItem] = [
            EditBoxItem(
                item_id=1,
                kind="box",
                rect_norm=QRectF(0.22, 0.52, 0.45, 0.20),
                action="Recolor",
                color=EDIT_PALETTE[0],
                prompt="Warm oatmeal bouclé upholstery, tactile linen weave",
                swatch="#D7CEC2",
            ),
            EditBoxItem(
                item_id=2,
                kind="box",
                rect_norm=QRectF(0.35, 0.20, 0.26, 0.11),
                action="Replace",
                color=EDIT_PALETTE[1],
                prompt="Brushed brass linear architectural pendant, 2700K warm glow",
            ),
            EditBoxItem(
                item_id=3,
                kind="box",
                rect_norm=QRectF(0.16, 0.75, 0.62, 0.18),
                action="Prompt",
                color=EDIT_PALETTE[2],
                prompt="Wide-plank smoked European oak flooring, subtle matte oil finish",
            ),
        ]

        self._layers: List[LayerItem] = [
            LayerItem("Color Grade (ACES)", "Adjustment", "Normal", 85, 0, True),
            LayerItem("Sunbeam Volumetrics", "AI Lighting", "Screen", 72, 14, True),
            LayerItem("Furniture Relight #1", "Edit Pass", "Normal", 100, 8, True),
            LayerItem("Glass & Brass Specular", "Reflection", "Soft Light", 64, 4, True),
            LayerItem("Base Corona Render", "Background", "Normal", 100, 0, True),
        ]

        self._presets: List[PresetItem] = [
            PresetItem(
                "Nordic Daylight",
                "Interior",
                "Soft overcast sky, crisp natural oak & linen",
                "Scandinavian architectural daylight, diffused north window light, soft ambient shadows, pure white plaster, natural oak",
                "#4B89FF",
            ),
            PresetItem(
                "Golden Hour Villa",
                "Lighting",
                "Low 2900K sunbeams, rich travertine warmth",
                "Warm golden hour sunlight casting long architectural shadows across travertine stone and warm timber",
                "#E5A93B",
            ),
            PresetItem(
                "Moody Twilight",
                "Lighting",
                "Blue hour exterior contrast + 2700K interiors",
                "Architectural twilight dusk, deep cobalt exterior sky contrasting with warm 2700K recessed interior cove lighting",
                "#C76BFF",
            ),
            PresetItem(
                "Warm Minimalist",
                "Interior",
                "Limewash walls, bouclé, travertine surfaces",
                "Warm minimalist interior photography, tactile limewash plaster, travertine coffee table, bouclé sofa, Corona Renderer realism",
                "#38B27B",
            ),
            PresetItem(
                "Brutalist Concrete",
                "Material",
                "Board-formed concrete, anodized steel",
                "Architectural board-formed concrete walls, dark anodized aluminum mullions, dramatic chiaroscuro gallery lighting",
                "#9EA3AE",
            ),
            PresetItem(
                "Exterior Alpine Dusk",
                "Exterior",
                "Glazing reflections, subtle mist, cedar cladding",
                "Modern alpine residence at dusk, glowing floor-to-ceiling glazing, charred cedar facade, misty pine backdrop",
                "#3AC7D6",
            ),
        ]

        self._references: List[ReferenceItem] = [
            ReferenceItem("Travertine & Oak", 75, True, ("#C9BFA9", "#8E7A66", "#EAE4DA")),
            ReferenceItem("2700K Cove Glow", 60, True, ("#2C2520", "#E3A75A", "#F8DFB4")),
            ReferenceItem("Bouclé Weave", 45, False, ("#D9D3C7", "#B8B0A2", "#F2EFE9")),
        ]

        self._history: List[HistoryEntry] = []

        # Build main UI
        self._build_ui()
        self._populate_initial_history()
        self._refresh_edit_cards()
        self._refresh_layers_list()
        self._refresh_presets_list()
        self._refresh_references_grid()
        self._update_cost_readout()
        self._setup_shortcuts()

        # Fit canvas on first show
        QTimer.singleShot(50, self.canvas.set_zoom_fit)

    # -----------------------------------------------------------------------
    # UI Construction
    # -----------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)
        root.setContentsMargins(6, 6, 6, 4)
        root.setSpacing(6)

        # Main horizontal splitter: Left Column | Center Area | Right Inspector
        self.main_splitter = QtWidgets.QSplitter(Qt.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(5)

        self.left_panel = self._build_left_column()
        self.right_panel = self._build_right_inspector()
        self.center_panel = self._build_center_column()

        self.main_splitter.addWidget(self.left_panel)
        self.main_splitter.addWidget(self.center_panel)
        self.main_splitter.addWidget(self.right_panel)

        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([304, 744, 300])

        root.addWidget(self.main_splitter, 1)

        # Compact status bar
        self.status_bar = QtWidgets.QFrame()
        self.status_bar.setObjectName("BottomStatusBar")
        self.status_bar.setFixedHeight(24)
        sb_l = QtWidgets.QHBoxLayout(self.status_bar)
        sb_l.setContentsMargins(10, 0, 10, 0)
        sb_l.setSpacing(12)

        self.status_dot = QtWidgets.QFrame()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setStyleSheet(f"background: {COLORS['success']}; border-radius: 4px;")
        sb_l.addWidget(self.status_dot)

        self.status_lbl = QtWidgets.QLabel("Portal AI v1.30 Ready • Linked to 3ds Max VFB (Cam_Living_01)")
        self.status_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11.5px;")
        sb_l.addWidget(self.status_lbl)
        sb_l.addStretch(1)

        self.canvas_info_lbl = QtWidgets.QLabel("1024 × 881 px • Nano Banana 3 Pro")
        self.canvas_info_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11.5px;")
        sb_l.addWidget(self.canvas_info_lbl)

        root.addWidget(self.status_bar)

    # --- Left Production Column ---

    def _build_left_column(self) -> QtWidgets.QWidget:
        wrapper = QtWidgets.QWidget()
        wrapper.setMinimumWidth(268)
        wrapper.setMaximumWidth(380)
        wl = QtWidgets.QVBoxLayout(wrapper)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)

        content = QtWidgets.QWidget()
        cl = QtWidgets.QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 2, 0)
        cl.setSpacing(8)

        # 1) Scene & Camera Capture Card
        c_scene = BentoCard("SCENE & CAMERA CAPTURE", badge_text="VFB Live", badge_color=COLORS["success"])
        form_scene = QtWidgets.QGridLayout()
        form_scene.setHorizontalSpacing(6)
        form_scene.setVerticalSpacing(7)

        lbl_src = QtWidgets.QLabel("Source")
        lbl_src.setObjectName("FieldLabel")
        self.source_combo = QtWidgets.QComboBox()
        self.source_combo.addItems(["VFB Active", "Corona VFB", "Active Viewport", "File / Drop"])
        self.source_combo.currentTextChanged.connect(lambda t: self._set_status(f"Source switched to {t}"))

        lbl_pass = QtWidgets.QLabel("Pass")
        lbl_pass.setObjectName("FieldLabel")
        pass_row = QtWidgets.QHBoxLayout()
        pass_row.setSpacing(4)
        self.pass_combo = QtWidgets.QComboBox()
        self.pass_combo.addItems(["Beauty", "Clay / AO", "WireColor", "Z-Depth"])
        self.pass_combo.currentTextChanged.connect(self._on_pass_changed)
        self.contour_btn = QtWidgets.QPushButton("⚙ Contour")
        self.contour_btn.setToolTip("Configure Geometry Contour Guidance")
        self.contour_btn.setMinimumHeight(28)
        self.contour_btn.clicked.connect(self._open_contour_dialog)
        pass_row.addWidget(self.pass_combo, 1)
        pass_row.addWidget(self.contour_btn)

        lbl_cam = QtWidgets.QLabel("Camera")
        lbl_cam.setObjectName("FieldLabel")
        cam_row = QtWidgets.QHBoxLayout()
        cam_row.setSpacing(4)
        self.camera_combo = QtWidgets.QComboBox()
        self.camera_combo.addItems([
            "Cam_Living_01 (35mm)",
            "Cam_Kitchen_02 (28mm)",
            "Cam_Detail_03 (50mm)",
            "Persp_Active",
        ])
        self.camera_combo.currentTextChanged.connect(self._on_camera_changed)
        refresh_cam_btn = QtWidgets.QPushButton("↻")
        refresh_cam_btn.setFixedSize(28, 28)
        refresh_cam_btn.setToolTip("Refresh 3ds Max scene cameras")
        refresh_cam_btn.clicked.connect(lambda: self._set_status("Synced 4 cameras from active 3ds Max scene"))
        batch_cam_btn = QtWidgets.QPushButton("Batch Cams...")
        batch_cam_btn.setMinimumHeight(28)
        batch_cam_btn.clicked.connect(self._open_batch_cams_dialog)
        cam_row.addWidget(self.camera_combo, 1)
        cam_row.addWidget(refresh_cam_btn)

        form_scene.addWidget(lbl_src, 0, 0)
        form_scene.addWidget(self.source_combo, 0, 1)
        form_scene.addWidget(lbl_pass, 1, 0)
        form_scene.addLayout(pass_row, 1, 1)
        form_scene.addWidget(lbl_cam, 2, 0)
        form_scene.addLayout(cam_row, 2, 1)
        form_scene.addWidget(batch_cam_btn, 3, 1)
        form_scene.setColumnStretch(1, 1)
        c_scene.body_layout.addLayout(form_scene)

        # Grab / Load / Paste / Sky BG (2x2 clean grid so zero clipping!)
        cap_grid = QtWidgets.QGridLayout()
        cap_grid.setSpacing(6)
        self.grab_btn = QtWidgets.QPushButton("Grab")
        self.grab_btn.setMinimumHeight(29)
        self.grab_btn.clicked.connect(lambda: self._set_status("Grabbed latest frame from 3ds Max VFB"))
        self.load_btn = QtWidgets.QPushButton("Load...")
        self.load_btn.setMinimumHeight(29)
        self.load_btn.clicked.connect(self._on_load_image)
        self.paste_btn = QtWidgets.QPushButton("Paste")
        self.paste_btn.setMinimumHeight(29)
        self.paste_btn.clicked.connect(lambda: self._set_status("Checked clipboard for input image"))
        self.sky_bg_btn = QtWidgets.QPushButton("Sky BG")
        self.sky_bg_btn.setCheckable(True)
        self.sky_bg_btn.setMinimumHeight(29)
        self.sky_bg_btn.toggled.connect(self._on_sky_bg_toggled)

        cap_grid.addWidget(self.grab_btn, 0, 0)
        cap_grid.addWidget(self.load_btn, 0, 1)
        cap_grid.addWidget(self.paste_btn, 1, 0)
        cap_grid.addWidget(self.sky_bg_btn, 1, 1)
        c_scene.body_layout.addLayout(cap_grid)

        cl.addWidget(c_scene)

        # 2) Prompt & Engine Card
        c_prompt = BentoCard("PROMPT & ENGINE", badge_text="NB3", badge_color=COLORS["accent"])

        # Prompt header + Photorealism pill
        p_hdr = QtWidgets.QHBoxLayout()
        p_hdr.setSpacing(6)
        p_lbl = QtWidgets.QLabel("Prompt")
        p_lbl.setObjectName("FieldLabel")
        p_hdr.addWidget(p_lbl)
        p_hdr.addStretch(1)
        self.photo_btn = QtWidgets.QPushButton("Photorealism")
        self.photo_btn.setObjectName("ToggleChip")
        self.photo_btn.setCheckable(True)
        self.photo_btn.setChecked(True)
        self.photo_btn.setMinimumHeight(24)
        self.photo_btn.toggled.connect(lambda c: self._set_status(f"Photorealism mode {'ON' if c else 'OFF'}"))
        p_hdr.addWidget(self.photo_btn)
        c_prompt.body_layout.addLayout(p_hdr)

        self.prompt_widget = ResizablePromptEdit(
            "Modern architectural living room, warm morning sunbeams through floor-to-ceiling glazing, "
            "travertine coffee table, bouclé sofa, wide-plank smoked oak floor, Corona Renderer photorealism"
        )
        c_prompt.body_layout.addWidget(self.prompt_widget)

        # Prompt enhance + undo row
        p_tools = QtWidgets.QHBoxLayout()
        p_tools.setSpacing(6)
        self.enhance_btn = QtWidgets.QPushButton("✨ Enhance")
        self.enhance_btn.setMinimumHeight(28)
        self.enhance_btn.clicked.connect(self._on_enhance_prompt)
        self.prompt_undo_btn = QtWidgets.QPushButton("Undo")
        self.prompt_undo_btn.setMinimumHeight(28)
        self.prompt_undo_btn.setEnabled(False)
        self.prompt_undo_btn.clicked.connect(self._on_undo_prompt)
        p_tools.addWidget(self.enhance_btn, 1)
        p_tools.addWidget(self.prompt_undo_btn)
        c_prompt.body_layout.addLayout(p_tools)

        # Model combo
        m_row = QtWidgets.QHBoxLayout()
        m_row.setSpacing(8)
        m_lbl = QtWidgets.QLabel("Model")
        m_lbl.setObjectName("FieldLabel")
        m_lbl.setFixedWidth(56)
        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.addItems([
            "Nano Banana 3 Pro",
            "Portal ArchViz v4",
            "Flux Kontext Arch",
            "Corona-Sync Render",
        ])
        self.model_combo.currentTextChanged.connect(lambda _: self._update_cost_readout())
        m_row.addWidget(m_lbl)
        m_row.addWidget(self.model_combo, 1)
        c_prompt.body_layout.addLayout(m_row)

        # Resolution segmented bar
        res_row = QtWidgets.QHBoxLayout()
        res_row.setSpacing(8)
        r_lbl = QtWidgets.QLabel("Res")
        r_lbl.setObjectName("FieldLabel")
        r_lbl.setFixedWidth(56)
        self.res_group = SegmentedToggleGroup(["1K", "2K", "4K", "8K"], default="2K")
        self.res_group.changed.connect(lambda _: self._update_cost_readout())
        res_row.addWidget(r_lbl)
        res_row.addWidget(self.res_group, 1)
        c_prompt.body_layout.addLayout(res_row)

        # Variations segmented bar
        var_row = QtWidgets.QHBoxLayout()
        var_row.setSpacing(8)
        v_lbl = QtWidgets.QLabel("Vars")
        v_lbl.setObjectName("FieldLabel")
        v_lbl.setFixedWidth(56)
        self.vars_group = SegmentedToggleGroup(["1x", "2x", "4x"], default="1x")
        self.vars_group.changed.connect(lambda _: self._update_cost_readout())
        var_row.addWidget(v_lbl)
        var_row.addWidget(self.vars_group, 1)
        c_prompt.body_layout.addLayout(var_row)

        # Option toggles (2x2 clean grid)
        opt_grid = QtWidgets.QGridLayout()
        opt_grid.setSpacing(6)
        self.think_cb = QtWidgets.QCheckBox("Think")
        self.think_cb.setChecked(True)
        self.think_cb.toggled.connect(lambda _: self._update_cost_readout())
        self.bg_cb = QtWidgets.QCheckBox("BG")
        self.lock_cb = QtWidgets.QCheckBox("Lock Alignment")
        self.lock_cb.setChecked(True)
        self.chain_cb = QtWidgets.QCheckBox("Chain Turn")

        opt_grid.addWidget(self.think_cb, 0, 0)
        opt_grid.addWidget(self.bg_cb, 0, 1)
        opt_grid.addWidget(self.lock_cb, 1, 0)
        opt_grid.addWidget(self.chain_cb, 1, 1)
        c_prompt.body_layout.addLayout(opt_grid)

        # Primary Generate CTA + Batch + Cancel
        cta_row = QtWidgets.QHBoxLayout()
        cta_row.setSpacing(6)
        self.generate_btn = QtWidgets.QPushButton("Generate AI")
        self.generate_btn.setObjectName("PrimaryCTA")
        self.generate_btn.setMinimumHeight(34)
        self.generate_btn.clicked.connect(self._on_generate_ai)

        self.batch_btn = QtWidgets.QPushButton("Batch...")
        self.batch_btn.setMinimumHeight(34)
        self.batch_btn.clicked.connect(self._open_batch_cams_dialog)

        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.setMinimumHeight(34)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_generate)

        cta_row.addWidget(self.generate_btn, 2)
        cta_row.addWidget(self.batch_btn)
        cta_row.addWidget(self.cancel_btn)
        c_prompt.body_layout.addLayout(cta_row)

        # Cost & timing readout
        self.cost_lbl = QtWidgets.QLabel("Est. 0.08 cr • ~6.4s • 2048×1762")
        self.cost_lbl.setObjectName("CostReadout")
        self.cost_lbl.setAlignment(Qt.AlignCenter)
        c_prompt.body_layout.addWidget(self.cost_lbl)

        cl.addWidget(c_prompt)

        # 3) Output Card (collapsible, collapsed by default to prioritize Prompt)
        c_out = BentoCard("OUTPUT", badge_text="PNG 16b", collapsed=True)
        out_form = QtWidgets.QFormLayout()
        out_form.setSpacing(7)

        self.autosave_cb = QtWidgets.QCheckBox("Auto-save renders to project folder")
        self.autosave_cb.setChecked(True)
        c_out.body_layout.addWidget(self.autosave_cb)

        path_row = QtWidgets.QHBoxLayout()
        path_row.setSpacing(4)
        self.out_path_edit = QtWidgets.QLineEdit(r"D:\Projects\Villa_Living\renders\ai")
        browse_btn = QtWidgets.QPushButton("...")
        browse_btn.setFixedWidth(28)
        browse_btn.clicked.connect(self._on_browse_output)
        path_row.addWidget(self.out_path_edit, 1)
        path_row.addWidget(browse_btn)
        out_form.addRow("Folder:", path_row)

        self.out_fmt_combo = QtWidgets.QComboBox()
        self.out_fmt_combo.addItems(["PNG 16-bit", "EXR 32-bit", "JPG 95%"])
        self.out_fmt_combo.currentTextChanged.connect(lambda t: c_out.badge_lbl.setText(t))
        out_form.addRow("Format:", self.out_fmt_combo)

        self.out_cs_combo = QtWidgets.QComboBox()
        self.out_cs_combo.addItems(["sRGB", "ACEScg", "Linear Raw"])
        out_form.addRow("Space:", self.out_cs_combo)

        c_out.body_layout.addLayout(out_form)
        cl.addWidget(c_out)

        cl.addStretch(1)
        scroll.setWidget(content)
        wl.addWidget(scroll)
        return wrapper

    # --- Center Viewport + Bottom Horizontal History Filmstrip ---

    def _build_center_column(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # Vertical splitter: Viewport Card on top, History Filmstrip at bottom
        self.center_splitter = QtWidgets.QSplitter(Qt.Vertical)
        self.center_splitter.setChildrenCollapsible(False)
        self.center_splitter.setHandleWidth(5)

        # --- Viewport Container Card ---
        vp_card = QtWidgets.QFrame()
        vp_card.setObjectName("ViewportCard")
        vp_l = QtWidgets.QVBoxLayout(vp_card)
        vp_l.setContentsMargins(0, 0, 0, 0)
        vp_l.setSpacing(0)

        # 1. Center Top Toolbar (FlowLayout inside clean frame)
        top_bar = QtWidgets.QFrame()
        top_bar.setObjectName("CenterTopToolbar")
        tb_l = FlowLayout(top_bar, margin=6, h_spacing=6, v_spacing=6)

        self.toggle_left_btn = QtWidgets.QPushButton("◧")
        self.toggle_left_btn.setCheckable(True)
        self.toggle_left_btn.setChecked(True)
        self.toggle_left_btn.setFixedSize(28, 28)
        self.toggle_left_btn.setToolTip("Toggle Left Production Column")
        self.toggle_left_btn.toggled.connect(self.left_panel.setVisible)
        tb_l.addWidget(self.toggle_left_btn)

        self.view_mode_seg = SegmentedToggleGroup(["Input", "Result", "A|B", "Ghost"], default="Result")
        self.view_mode_seg.changed.connect(self._on_view_mode_changed)
        tb_l.addWidget(self.view_mode_seg)

        self.mask_toggle_btn = QtWidgets.QPushButton("Mask")
        self.mask_toggle_btn.setObjectName("ModeToggleBtn")
        self.mask_toggle_btn.setCheckable(True)
        self.mask_toggle_btn.setMinimumHeight(28)
        self.mask_toggle_btn.toggled.connect(self._on_mask_toggled)
        tb_l.addWidget(self.mask_toggle_btn)

        self.edit_toggle_btn = QtWidgets.QPushButton("Edit")
        self.edit_toggle_btn.setObjectName("ModeToggleBtn")
        self.edit_toggle_btn.setCheckable(True)
        self.edit_toggle_btn.setMinimumHeight(28)
        self.edit_toggle_btn.toggled.connect(self._on_edit_toggled)
        tb_l.addWidget(self.edit_toggle_btn)

        fit_btn = QtWidgets.QPushButton("Fit")
        fit_btn.setMinimumHeight(28)
        fit_btn.clicked.connect(lambda: self.canvas.set_zoom_fit())
        tb_l.addWidget(fit_btn)

        z100_btn = QtWidgets.QPushButton("100%")
        z100_btn.setMinimumHeight(28)
        z100_btn.clicked.connect(lambda: self.canvas.set_zoom_100())
        tb_l.addWidget(z100_btn)

        self.zoom_readout = QtWidgets.QLabel("100%")
        self.zoom_readout.setStyleSheet(f"color: {COLORS['text_secondary']}; padding: 0 4px; font-size: 12px;")
        self.zoom_readout.setMinimumHeight(28)
        tb_l.addWidget(self.zoom_readout)

        self.toggle_filmstrip_btn = QtWidgets.QPushButton("◫ History")
        self.toggle_filmstrip_btn.setCheckable(True)
        self.toggle_filmstrip_btn.setChecked(True)
        self.toggle_filmstrip_btn.setMinimumHeight(28)
        self.toggle_filmstrip_btn.setToolTip("Toggle Bottom History Filmstrip")
        self.toggle_filmstrip_btn.toggled.connect(self._on_toggle_filmstrip)
        tb_l.addWidget(self.toggle_filmstrip_btn)

        self.toggle_right_btn = QtWidgets.QPushButton("◨")
        self.toggle_right_btn.setCheckable(True)
        self.toggle_right_btn.setChecked(True)
        self.toggle_right_btn.setFixedSize(28, 28)
        self.toggle_right_btn.setToolTip("Toggle Right Smart Inspector")
        self.toggle_right_btn.toggled.connect(self.right_panel.setVisible)
        tb_l.addWidget(self.toggle_right_btn)

        settings_btn = QtWidgets.QPushButton("⚙ Settings")
        settings_btn.setMinimumHeight(28)
        settings_btn.clicked.connect(self._open_settings_dialog)
        tb_l.addWidget(settings_btn)

        help_btn = QtWidgets.QPushButton("?")
        help_btn.setFixedSize(28, 28)
        help_btn.setToolTip("Shortcuts & Workflow Guide")
        help_btn.clicked.connect(self._open_help_dialog)
        tb_l.addWidget(help_btn)

        vp_l.addWidget(top_bar)

        # 2. Toggleable Mask Studio Ribbon (hidden until Mask toggled ON)
        self.mask_ribbon = QtWidgets.QFrame()
        self.mask_ribbon.setObjectName("MaskRibbon")
        self.mask_ribbon.setVisible(False)
        mr_l = FlowLayout(self.mask_ribbon, margin=6, h_spacing=6, v_spacing=6)

        self.mask_tool_seg = SegmentedToggleGroup(["Brush", "Erase"], default="Brush")
        self.mask_tool_seg.changed.connect(self._on_mask_tool_changed)
        mr_l.addWidget(self.mask_tool_seg)

        self.show_mask_cb = QtWidgets.QCheckBox("Show Mask")
        self.show_mask_cb.setChecked(True)
        self.show_mask_cb.toggled.connect(lambda c: self.canvas.set_show_mask(c))
        mr_l.addWidget(self.show_mask_cb)

        wire_btn = QtWidgets.QPushButton("WireColor...")
        wire_btn.setMinimumHeight(26)
        wire_btn.clicked.connect(lambda: self.canvas.apply_wirecolor_demo_mask())
        mr_l.addWidget(wire_btn)

        m_undo = QtWidgets.QPushButton("Undo")
        m_undo.setMinimumHeight(26)
        m_undo.clicked.connect(lambda: self.canvas.undo_mask())
        mr_l.addWidget(m_undo)

        m_redo = QtWidgets.QPushButton("Redo")
        m_redo.setMinimumHeight(26)
        m_redo.clicked.connect(lambda: self.canvas.redo_mask())
        mr_l.addWidget(m_redo)

        m_inv = QtWidgets.QPushButton("Invert")
        m_inv.setMinimumHeight(26)
        m_inv.clicked.connect(lambda: self.canvas.invert_mask())
        mr_l.addWidget(m_inv)

        m_clr = QtWidgets.QPushButton("Clear")
        m_clr.setMinimumHeight(26)
        m_clr.clicked.connect(lambda: self.canvas.clear_mask())
        mr_l.addWidget(m_clr)

        mr_l.addWidget(self._make_compact_slider("Size", 6, 120, 36, self._on_mask_slider_changed))
        mr_l.addWidget(self._make_compact_slider("Feather", 0, 80, 18, self._on_mask_slider_changed))
        mr_l.addWidget(self._make_compact_slider("Margin", 0, 40, 6, self._on_mask_slider_changed))

        vp_l.addWidget(self.mask_ribbon)

        # 3. Slim Result Actions Bar
        actions_bar = QtWidgets.QFrame()
        actions_bar.setObjectName("ResultActionsBar")
        ab_l = FlowLayout(actions_bar, margin=6, h_spacing=6, v_spacing=4)

        result_actions = [
            ("→ Input", lambda: self._set_status("Copied current Result into Input buffer")),
            ("→ Ref", self._send_result_to_ref),
            ("Upscale 4K", lambda: self._set_status("Queued 4K detail upscale pass for active Result")),
            ("Send to VFB", lambda: self._set_status("Pushed active Result directly to 3ds Max VFB")),
            ("Save...", self._on_save_result),
            ("Copy", lambda: self._set_status("Copied Result image to system clipboard")),
            ("+ History", self._add_current_to_history),
        ]
        for label, cb in result_actions:
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("SlimActionBtn")
            btn.setMinimumHeight(25)
            btn.clicked.connect(cb)
            ab_l.addWidget(btn)

        vp_l.addWidget(actions_bar)

        # 4. Interactive Preview Canvas
        self.canvas = PreviewCanvas()
        self.canvas.zoomChanged.connect(lambda z: self.zoom_readout.setText(f"{int(round(z * 100))}%"))
        self.canvas.editBoxSelected.connect(self._on_canvas_box_selected)
        self.canvas.editBoxCreated.connect(self._on_canvas_box_created)
        self.canvas.editBoxMoved.connect(self._on_canvas_box_moved)
        self.canvas.statusToast.connect(self._set_status)
        self.canvas.set_edit_boxes(self._edit_boxes, self._selected_edit_id)
        vp_l.addWidget(self.canvas, 1)

        self.center_splitter.addWidget(vp_card)

        # --- Bottom Horizontal History Filmstrip ---
        self.filmstrip_card = self._build_bottom_filmstrip()
        self.center_splitter.addWidget(self.filmstrip_card)

        self.center_splitter.setStretchFactor(0, 1)
        self.center_splitter.setStretchFactor(1, 0)
        self.center_splitter.setSizes([660, 128])

        layout.addWidget(self.center_splitter)
        return panel

    def _make_compact_slider(
        self, label: str, minimum: int, maximum: int, value: int, callback
    ) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        l = QtWidgets.QHBoxLayout(w)
        l.setContentsMargins(2, 0, 2, 0)
        l.setSpacing(4)
        lbl = QtWidgets.QLabel(label)
        lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11.5px;")
        slider = QtWidgets.QSlider(Qt.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        slider.setFixedWidth(68)
        val_lbl = QtWidgets.QLabel(str(value))
        val_lbl.setFixedWidth(24)
        val_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 11.5px;")
        slider.valueChanged.connect(lambda v: (val_lbl.setText(str(v)), callback()))
        if not hasattr(self, "_mask_sliders"):
            self._mask_sliders: Dict[str, QtWidgets.QSlider] = {}
        self._mask_sliders[label] = slider
        l.addWidget(lbl)
        l.addWidget(slider)
        l.addWidget(val_lbl)
        return w

    def _build_bottom_filmstrip(self) -> QtWidgets.QFrame:
        card = QtWidgets.QFrame()
        card.setObjectName("FilmstripCard")
        card.setMinimumHeight(114)
        card.setMaximumHeight(180)
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)

        # Filmstrip Header Row
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(8)
        title = QtWidgets.QLabel("HISTORY")
        title.setObjectName("BentoTitle")
        hdr.addWidget(title)

        self.hist_filter_seg = SegmentedToggleGroup(["All", "★", "Layers", "Edits"], default="All")
        self.hist_filter_seg.changed.connect(self._on_history_filter_changed)
        hdr.addWidget(self.hist_filter_seg)

        self.hist_search = QtWidgets.QLineEdit()
        self.hist_search.setPlaceholderText("Search renders...")
        self.hist_search.setFixedWidth(145)
        self.hist_search.setMinimumHeight(26)
        self.hist_search.textChanged.connect(lambda _: self._refresh_history_strip())
        hdr.addWidget(self.hist_search)

        hdr.addStretch(1)

        self.compare_ab_btn = QtWidgets.QPushButton("Compare A|B")
        self.compare_ab_btn.setCheckable(True)
        self.compare_ab_btn.setMinimumHeight(26)
        self.compare_ab_btn.toggled.connect(self._on_compare_ab_toggled)
        hdr.addWidget(self.compare_ab_btn)

        layout.addLayout(hdr)

        # Horizontal thumbnail scroll strip
        self.hist_scroll = QtWidgets.QScrollArea()
        self.hist_scroll.setWidgetResizable(True)
        self.hist_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.hist_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.hist_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.hist_scroll.setFixedHeight(88)

        self.hist_strip_widget = QtWidgets.QWidget()
        self.hist_strip_layout = QtWidgets.QHBoxLayout(self.hist_strip_widget)
        self.hist_strip_layout.setContentsMargins(0, 0, 0, 0)
        self.hist_strip_layout.setSpacing(8)
        self.hist_strip_layout.addStretch(1)

        self.hist_scroll.setWidget(self.hist_strip_widget)
        layout.addWidget(self.hist_scroll)
        return card

    # --- Smart Right Inspector (4 Tabs) ---

    def _build_right_inspector(self) -> QtWidgets.QWidget:
        frame = QtWidgets.QFrame()
        frame.setObjectName("RightInspector")
        frame.setMinimumWidth(272)
        frame.setMaximumWidth(400)
        layout = QtWidgets.QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.inspector_tabs = QtWidgets.QTabWidget()
        self.inspector_tabs.setObjectName("InspectorTabs")
        self.inspector_tabs.addTab(self._build_edit_studio_tab(), "Edit Studio")
        self.inspector_tabs.addTab(self._build_layers_tab(), "Layers")
        self.inspector_tabs.addTab(self._build_presets_tab(), "Presets")
        self.inspector_tabs.addTab(self._build_references_tab(), "References")

        layout.addWidget(self.inspector_tabs)
        return frame

    def _build_edit_studio_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Top row: Analyze + Tool Switch
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(6)
        self.analyze_btn = QtWidgets.QPushButton("✦ Analyze")
        self.analyze_btn.setObjectName("AccentOutlineBtn")
        self.analyze_btn.setMinimumHeight(28)
        self.analyze_btn.clicked.connect(self._on_analyze_scene)
        row1.addWidget(self.analyze_btn)

        self.edit_tool_seg = SegmentedToggleGroup(["Click", "Box", "Move"], default="Box")
        self.edit_tool_seg.changed.connect(self._on_edit_tool_changed)
        row1.addWidget(self.edit_tool_seg, 1)
        layout.addLayout(row1)

        # Transform row: Flip H, Rotate -15, 0°, +15
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(4)
        flip_btn = QtWidgets.QPushButton("Flip H")
        flip_btn.setMinimumHeight(27)
        flip_btn.clicked.connect(self._on_flip_selected_box)
        rot_l = QtWidgets.QPushButton("⟲ -15°")
        rot_l.setMinimumHeight(27)
        rot_l.clicked.connect(lambda: self._on_rotate_selected_box(-15))
        rot_0 = QtWidgets.QPushButton("0°")
        rot_0.setMinimumHeight(27)
        rot_0.clicked.connect(lambda: self._on_rotate_selected_box(0, reset=True))
        rot_r = QtWidgets.QPushButton("⟳ +15°")
        rot_r.setMinimumHeight(27)
        rot_r.clicked.connect(lambda: self._on_rotate_selected_box(15))
        row2.addWidget(flip_btn)
        row2.addWidget(rot_l)
        row2.addWidget(rot_0)
        row2.addWidget(rot_r)
        layout.addLayout(row2)

        # Quick Action Chips (FlowLayout so zero clipping!)
        chips_wrap = QtWidgets.QFrame()
        chips_wrap.setObjectName("SubtleInsetBox")
        chips_l = FlowLayout(chips_wrap, margin=6, h_spacing=5, v_spacing=5)

        chip_add_move = QtWidgets.QPushButton("+ Move")
        chip_add_move.setObjectName("ActionChip")
        chip_add_move.clicked.connect(lambda: self._add_quick_edit_item("Move", "Reposition element cleanly"))
        chips_l.addWidget(chip_add_move)

        chip_add_rem = QtWidgets.QPushButton("+ Remove")
        chip_add_rem.setObjectName("ActionChip")
        chip_add_rem.clicked.connect(lambda: self._add_quick_edit_item("Remove", "Remove object and inpaint background"))
        chips_l.addWidget(chip_add_rem)

        # Swatch + Recolor pair
        recolor_pair = QtWidgets.QWidget()
        rp_l = QtWidgets.QHBoxLayout(recolor_pair)
        rp_l.setContentsMargins(0, 0, 0, 0)
        rp_l.setSpacing(3)
        self.swatch_btn = QtWidgets.QPushButton()
        self.swatch_btn.setFixedSize(24, 24)
        self.swatch_btn.setToolTip("Pick target Recolor swatch")
        self.swatch_btn.setStyleSheet(
            f"background: {self._recolor_swatch}; border: 1px solid #555; border-radius: 4px;"
        )
        self.swatch_btn.clicked.connect(self._on_pick_swatch)
        chip_recolor = QtWidgets.QPushButton("+ Recolor")
        chip_recolor.setObjectName("ActionChip")
        chip_recolor.clicked.connect(
            lambda: self._add_quick_edit_item("Recolor", f"Match target finish {self._recolor_swatch}")
        )
        rp_l.addWidget(self.swatch_btn)
        rp_l.addWidget(chip_recolor)
        chips_l.addWidget(recolor_pair)

        chip_prompt = QtWidgets.QPushButton("+ Prompt")
        chip_prompt.setObjectName("ActionChip")
        chip_prompt.clicked.connect(lambda: self._add_quick_edit_item("Prompt", "Custom localized material & lighting"))
        chips_l.addWidget(chip_prompt)

        chip_cutout = QtWidgets.QPushButton("Cutout")
        chip_cutout.setObjectName("ActionChip")
        chip_cutout.clicked.connect(lambda: self._add_quick_edit_item("Cutout", "Isolate object with clean alpha"))
        chips_l.addWidget(chip_cutout)

        layout.addWidget(chips_wrap)

        # Pipeline actions row
        pipe_widget = QtWidgets.QWidget()
        pipe_l = FlowLayout(pipe_widget, margin=0, h_spacing=5, v_spacing=5)

        split_btn = QtWidgets.QPushButton("Split Layers...")
        split_btn.setMinimumHeight(26)
        split_btn.clicked.connect(self._on_split_layers)
        pipe_l.addWidget(split_btn)

        maps_btn = QtWidgets.QPushButton("Maps ▾")
        maps_btn.setMinimumHeight(26)
        maps_menu = QtWidgets.QMenu(maps_btn)
        for mname in ["Normal Map", "Roughness Map", "Z-Depth Map", "Ambient Occlusion", "Material ID"]:
            act = maps_menu.addAction(mname)
            act.triggered.connect(lambda _c=False, m=mname: self._set_status(f"Extracted {m} from active Result"))
        maps_btn.setMenu(maps_menu)
        pipe_l.addWidget(maps_btn)

        btn_8k = QtWidgets.QPushButton("8K")
        btn_8k.setCheckable(True)
        btn_8k.setMinimumHeight(26)
        btn_8k.toggled.connect(lambda c: self._set_status(f"Nano Banana 3 8K Edit Pass {'ON' if c else 'OFF'}"))
        pipe_l.addWidget(btn_8k)

        self.show_boxes_cb = QtWidgets.QCheckBox("Show Boxes")
        self.show_boxes_cb.setChecked(True)
        self.show_boxes_cb.toggled.connect(lambda c: self.canvas.set_show_boxes(c))
        pipe_l.addWidget(self.show_boxes_cb)

        restore_btn = QtWidgets.QPushButton("↺ Restore")
        restore_btn.setMinimumHeight(26)
        restore_btn.clicked.connect(self._on_restore_edits)
        pipe_l.addWidget(restore_btn)

        layout.addWidget(pipe_widget)

        # Section title for vertical Queued Edit Cards
        q_hdr = QtWidgets.QHBoxLayout()
        q_lbl = QtWidgets.QLabel("QUEUED EDIT CARDS")
        q_lbl.setObjectName("BentoTitle")
        self.edit_count_lbl = QtWidgets.QLabel("3 active")
        self.edit_count_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
        q_hdr.addWidget(q_lbl)
        q_hdr.addStretch(1)
        q_hdr.addWidget(self.edit_count_lbl)
        layout.addLayout(q_hdr)

        # Vertical scrollable list of Queued Edit Cards (no horizontal scroll!)
        self.edit_cards_scroll = QtWidgets.QScrollArea()
        self.edit_cards_scroll.setWidgetResizable(True)
        self.edit_cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.edit_cards_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)

        self.edit_cards_container = QtWidgets.QWidget()
        self.edit_cards_layout = QtWidgets.QVBoxLayout(self.edit_cards_container)
        self.edit_cards_layout.setContentsMargins(0, 0, 2, 0)
        self.edit_cards_layout.setSpacing(7)
        self.edit_cards_layout.addStretch(1)

        self.edit_cards_scroll.setWidget(self.edit_cards_container)
        layout.addWidget(self.edit_cards_scroll, 1)

        return tab

    def _build_layers_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        hdr = QtWidgets.QHBoxLayout()
        hdr_lbl = QtWidgets.QLabel("NON-DESTRUCTIVE STACK")
        hdr_lbl.setObjectName("BentoTitle")
        add_l_btn = QtWidgets.QPushButton("+ Layer")
        add_l_btn.setMinimumHeight(26)
        add_l_btn.clicked.connect(self._on_add_layer)
        hdr.addWidget(hdr_lbl)
        hdr.addStretch(1)
        hdr.addWidget(add_l_btn)
        layout.addLayout(hdr)

        self.layers_list = QtWidgets.QListWidget()
        self.layers_list.setObjectName("LayersList")
        self.layers_list.currentRowChanged.connect(self._on_layer_selected)
        layout.addWidget(self.layers_list, 1)

        # Layer Inspector Sliders
        insp = QtWidgets.QFrame()
        insp.setObjectName("SubtleInsetBox")
        il = QtWidgets.QFormLayout(insp)
        il.setContentsMargins(10, 10, 10, 10)
        il.setSpacing(8)

        self.layer_opacity_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.layer_opacity_slider.setRange(0, 100)
        self.layer_opacity_slider.setValue(100)
        self.layer_opacity_val = QtWidgets.QLabel("100%")
        self.layer_opacity_val.setFixedWidth(36)
        op_row = QtWidgets.QHBoxLayout()
        op_row.addWidget(self.layer_opacity_slider, 1)
        op_row.addWidget(self.layer_opacity_val)
        self.layer_opacity_slider.valueChanged.connect(self._on_layer_opacity_changed)
        il.addRow("Opacity:", op_row)

        self.layer_feather_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.layer_feather_slider.setRange(0, 50)
        self.layer_feather_slider.setValue(0)
        self.layer_feather_val = QtWidgets.QLabel("0px")
        self.layer_feather_val.setFixedWidth(36)
        ft_row = QtWidgets.QHBoxLayout()
        ft_row.addWidget(self.layer_feather_slider, 1)
        ft_row.addWidget(self.layer_feather_val)
        self.layer_feather_slider.valueChanged.connect(self._on_layer_feather_changed)
        il.addRow("Feather:", ft_row)

        layout.addWidget(insp)

        # Export PSD row
        psd_row = QtWidgets.QHBoxLayout()
        psd_row.setSpacing(6)
        merge_btn = QtWidgets.QPushButton("Flatten Preview")
        merge_btn.setMinimumHeight(30)
        merge_btn.clicked.connect(lambda: self._set_status("Flattened visible layers into Result buffer"))
        psd_btn = QtWidgets.QPushButton("Export PSD...")
        psd_btn.setObjectName("AccentOutlineBtn")
        psd_btn.setMinimumHeight(30)
        psd_btn.clicked.connect(lambda: self._set_status("Exported 5-layer 16-bit PSD stack"))
        psd_row.addWidget(merge_btn)
        psd_row.addWidget(psd_btn, 1)
        layout.addLayout(psd_row)

        return tab

    def _build_presets_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.preset_search = QtWidgets.QLineEdit()
        self.preset_search.setPlaceholderText("Search lighting, interiors, materials...")
        self.preset_search.setMinimumHeight(28)
        self.preset_search.textChanged.connect(lambda _: self._refresh_presets_list())
        layout.addWidget(self.preset_search)

        self.preset_cat_seg = SegmentedToggleGroup(["All", "Interior", "Lighting", "Material"], default="All")
        self.preset_cat_seg.changed.connect(lambda _: self._refresh_presets_list())
        layout.addWidget(self.preset_cat_seg)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)

        self.presets_container = QtWidgets.QWidget()
        self.presets_layout = QtWidgets.QVBoxLayout(self.presets_container)
        self.presets_layout.setContentsMargins(0, 0, 2, 0)
        self.presets_layout.setSpacing(7)
        self.presets_layout.addStretch(1)

        scroll.setWidget(self.presets_container)
        layout.addWidget(scroll, 1)
        return tab

    def _build_references_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        tb_w = QtWidgets.QWidget()
        tb = FlowLayout(tb_w, margin=0, h_spacing=5, v_spacing=5)

        for label, cb in [
            ("Add...", self._on_add_reference),
            ("Paste", self._on_paste_reference),
            ("Remove", self._on_remove_reference),
            ("Clear", self._on_clear_references),
        ]:
            b = QtWidgets.QPushButton(label)
            b.setMinimumHeight(27)
            b.clicked.connect(cb)
            tb.addWidget(b)
        layout.addWidget(tb_w)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)

        self.refs_container = QtWidgets.QWidget()
        self.refs_grid = QtWidgets.QGridLayout(self.refs_container)
        self.refs_grid.setContentsMargins(0, 0, 2, 0)
        self.refs_grid.setSpacing(8)

        scroll.setWidget(self.refs_container)
        layout.addWidget(scroll, 1)
        return tab

    # -----------------------------------------------------------------------
    # Population & Refresh Methods
    # -----------------------------------------------------------------------

    def _populate_initial_history(self) -> None:
        base = self.canvas.base_pixmap()
        specs = [
            (8, "Final Sunbeam", "NB3", "2K", "Base", True, (0, 0, 0, 0), 0),
            (7, "Sofa Bouclé", "NB3", "2K", "Edits", True, (255, 225, 195, 18), 16),
            (6, "Brass Pendant", "ArchViz4", "2K", "Edits", False, (255, 210, 140, 24), 24),
            (5, "Morning Mist", "NB3", "4K", "Layers", True, (165, 200, 255, 22), -22),
            (4, "Warm Oak", "Flux", "2K", "Edits", False, (240, 180, 120, 26), 28),
            (3, "Twilight 2700K", "NB3", "2K", "Layers", False, (35, 55, 110, 48), -32),
            (2, "Nordic Soft", "Corona", "2K", "Base", False, (215, 225, 235, 20), -12),
            (1, "Initial Grab", "NB3", "1K", "Base", False, (180, 175, 170, 25), 0),
        ]
        self._history = [
            HistoryEntry(
                entry_id=eid,
                title=title,
                model=model,
                resolution=res,
                category=cat,
                starred=star,
                grade_tint=tint,
                warmth=warmth,
            )
            for eid, title, model, res, cat, star, tint, warmth in specs
        ]
        self._history_pixmaps: Dict[int, QPixmap] = {
            e.entry_id: make_graded_variation(base, e.grade_tint, e.warmth) for e in self._history
        }
        self._refresh_history_strip()

    def _refresh_history_strip(self) -> None:
        while self.hist_strip_layout.count() > 1:
            item = self.hist_strip_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        flt = self.hist_filter_seg.current()
        query = self.hist_search.text().strip().lower()

        for entry in self._history:
            if flt == "★" and not entry.starred:
                continue
            if flt in ("Layers", "Edits") and entry.category != flt:
                continue
            if query and query not in entry.title.lower() and query not in entry.model.lower():
                continue
            pix = self._history_pixmaps.get(entry.entry_id, self.canvas.base_pixmap())
            card = HistoryThumbCard(entry, pix, selected=(entry.entry_id == self._selected_history_id))
            card.clicked.connect(self._on_history_clicked)
            card.starToggled.connect(self._on_history_star_toggled)
            self.hist_strip_layout.insertWidget(self.hist_strip_layout.count() - 1, card)

    def _refresh_edit_cards(self) -> None:
        while self.edit_cards_layout.count() > 1:
            item = self.edit_cards_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for box in self._edit_boxes:
            card = QueuedEditCard(box, is_selected=(box.item_id == self._selected_edit_id))
            card.selected.connect(self._on_edit_card_selected)
            card.deleted.connect(self._on_edit_card_deleted)
            card.toggled.connect(self._on_edit_card_toggled)
            card.promptChanged.connect(self._on_edit_card_prompt_changed)
            self.edit_cards_layout.insertWidget(self.edit_cards_layout.count() - 1, card)

        active_cnt = sum(1 for b in self._edit_boxes if b.enabled)
        self.edit_count_lbl.setText(f"{active_cnt} active / {len(self._edit_boxes)} total")
        self.canvas.set_edit_boxes(self._edit_boxes, self._selected_edit_id)

    def _refresh_layers_list(self) -> None:
        self.layers_list.clear()
        for layer in self._layers:
            eye = "●" if layer.visible else "○"
            item = QtWidgets.QListWidgetItem(
                f"  {eye}   {layer.name}   [{layer.blend_mode} • {layer.opacity}%]"
            )
            item.setSizeHint(QSize(0, 34))
            self.layers_list.addItem(item)
        if self._layers:
            self.layers_list.setCurrentRow(0)

    def _refresh_presets_list(self) -> None:
        while self.presets_layout.count() > 1:
            item = self.presets_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        cat = self.preset_cat_seg.current()
        query = self.preset_search.text().strip().lower()

        for preset in self._presets:
            if cat != "All" and preset.category != cat:
                continue
            if query and query not in preset.title.lower() and query not in preset.subtitle.lower():
                continue

            card = QtWidgets.QFrame()
            card.setObjectName("PresetCard")
            cl = QtWidgets.QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)

            top = QtWidgets.QHBoxLayout()
            t_lbl = QtWidgets.QLabel(preset.title)
            t_lbl.setStyleSheet("font-weight: 700; color: #EAECEF; font-size: 12.5px;")
            c_lbl = QtWidgets.QLabel(preset.category)
            c_lbl.setStyleSheet(
                f"color: {preset.badge_color}; background: rgba(255,255,255,0.05);"
                f"border: 1px solid {COLORS['border']}; border-radius: 4px; padding: 1px 6px; font-size: 10.5px;"
            )
            apply_btn = QtWidgets.QPushButton("Apply")
            apply_btn.setMinimumHeight(24)
            apply_btn.clicked.connect(lambda _c=False, p=preset: self._apply_preset(p))
            top.addWidget(t_lbl)
            top.addWidget(c_lbl)
            top.addStretch(1)
            top.addWidget(apply_btn)
            cl.addLayout(top)

            sub = QtWidgets.QLabel(preset.subtitle)
            sub.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11.5px;")
            sub.setWordWrap(True)
            cl.addWidget(sub)

            self.presets_layout.insertWidget(self.presets_layout.count() - 1, card)

    def _refresh_references_grid(self) -> None:
        while self.refs_grid.count():
            item = self.refs_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for idx, ref in enumerate(self._references):
            card = QtWidgets.QFrame()
            card.setObjectName("PresetCard")
            cl = QtWidgets.QVBoxLayout(card)
            cl.setContentsMargins(6, 6, 6, 6)
            cl.setSpacing(5)

            thumb = QtWidgets.QLabel()
            thumb.setAlignment(Qt.AlignCenter)
            pix = ref.pixmap or make_reference_swatch_pixmap(ref.colors, ref.title)
            thumb.setPixmap(pix.scaled(120, 72, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
            thumb.setFixedHeight(72)
            thumb.setStyleSheet("border-radius: 4px;")
            cl.addWidget(thumb)

            row = QtWidgets.QHBoxLayout()
            row.setSpacing(4)
            cb = QtWidgets.QCheckBox(f"{ref.weight}%")
            cb.setChecked(ref.active)
            cb.toggled.connect(lambda c, i=idx: self._toggle_reference(i, c))
            row.addWidget(cb)
            cl.addLayout(row)

            self.refs_grid.addWidget(card, idx // 2, idx % 2)

    # -----------------------------------------------------------------------
    # Interactive Callbacks
    # -----------------------------------------------------------------------

    def _set_status(self, message: str) -> None:
        self.status_lbl.setText(message)

    def _update_cost_readout(self) -> None:
        res_mult = {"1K": 0.5, "2K": 1.0, "4K": 2.2, "8K": 4.5}[self.res_group.current()]
        var_cnt = int(self.vars_group.current().replace("x", ""))
        think_mult = 1.25 if self.think_cb.isChecked() else 1.0
        cost = 0.064 * res_mult * var_cnt * think_mult
        secs = 4.8 * res_mult * var_cnt * (1.2 if self.think_cb.isChecked() else 1.0)
        px_map = {"1K": "1024×881", "2K": "2048×1762", "4K": "4096×3524", "8K": "8192×7048"}
        px_str = px_map[self.res_group.current()]
        self.cost_lbl.setText(f"Est. {cost:.2f} cr • ~{secs:.1f}s • {px_str}")
        self.canvas_info_lbl.setText(f"{px_str} px • {self.model_combo.currentText()}")

    def _on_view_mode_changed(self, mode: str) -> None:
        self.canvas.set_view_mode(mode)
        self._set_status(f"Viewport mode: {mode}")

    def _on_mask_toggled(self, active: bool) -> None:
        self.mask_ribbon.setVisible(active)
        self.canvas.set_mask_mode(active)
        if active and self.edit_toggle_btn.isChecked():
            self.edit_toggle_btn.setChecked(False)
        self._set_status("Mask Studio active — paint directly on canvas" if active else "Mask Studio closed")

    def _on_edit_toggled(self, active: bool) -> None:
        self.canvas.set_edit_mode(active)
        if active:
            self.inspector_tabs.setCurrentIndex(0)
            if self.mask_toggle_btn.isChecked():
                self.mask_toggle_btn.setChecked(False)
            if not self.show_boxes_cb.isChecked():
                self.show_boxes_cb.setChecked(True)
        self._set_status(
            f"Edit Studio canvas active ({self.edit_tool_seg.current()} tool)"
            if active
            else "Edit Studio canvas paused"
        )

    def _on_toggle_filmstrip(self, visible: bool) -> None:
        self.filmstrip_card.setVisible(visible)

    def _on_mask_tool_changed(self, tool: str) -> None:
        self.canvas.set_mask_tool(tool)
        self._set_status(f"Mask tool: {tool}")

    def _on_mask_slider_changed(self) -> None:
        size = self._mask_sliders["Size"].value()
        feather = self._mask_sliders["Feather"].value()
        margin = self._mask_sliders["Margin"].value()
        self.canvas.set_mask_params(size, feather, margin)

    def _on_pass_changed(self, pass_name: str) -> None:
        if pass_name == "Clay / AO":
            self.view_mode_seg.set_current("Input", emit=True)
        else:
            self.view_mode_seg.set_current("Result", emit=True)
        self._set_status(f"Scene pass switched to {pass_name}")

    def _on_camera_changed(self, cam: str) -> None:
        self._set_status(f"Linked camera: {cam}")

    def _on_sky_bg_toggled(self, checked: bool) -> None:
        self.canvas.set_sky_bg(checked)
        self._set_status(f"Sky BG atmospheric pass {'enabled' if checked else 'disabled'}")

    def _on_enhance_prompt(self) -> None:
        current = self.prompt_widget.text().strip()
        self._prompt_undo_stack.append(current)
        self.prompt_undo_btn.setEnabled(True)
        enhanced = (
            f"{current}, architectural photography on 35mm tilt-shift lens, crisp vertical lines, "
            "physically based global illumination, subtle dust motes in sunlight, rich tactile micro-textures"
        )
        self.prompt_widget.set_text(enhanced)
        self._set_status("Prompt enhanced with ArchViz lighting & optics descriptors")

    def _on_undo_prompt(self) -> None:
        if self._prompt_undo_stack:
            self.prompt_widget.set_text(self._prompt_undo_stack.pop())
            self.prompt_undo_btn.setEnabled(len(self._prompt_undo_stack) > 0)
            self._set_status("Restored previous prompt")

    def _on_generate_ai(self) -> None:
        if self._gen_timer.isActive():
            return
        self._gen_progress = 0
        self.generate_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.canvas.set_generating(True, 0)
        self._set_status(f"Generating {self.vars_group.current()} via {self.model_combo.currentText()}...")
        self._gen_timer.start(85)

    def _on_gen_tick(self) -> None:
        self._gen_progress += 10
        if self._gen_progress >= 100:
            self._gen_timer.stop()
            self.canvas.set_generating(False, 0)
            self.generate_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            self._finalize_generated_variation()
        else:
            self.canvas.set_generating(True, self._gen_progress)

    def _on_cancel_generate(self) -> None:
        self._gen_timer.stop()
        self.canvas.set_generating(False, 0)
        self.generate_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self._set_status("Generation cancelled")

    def _finalize_generated_variation(self) -> None:
        next_id = max([e.entry_id for e in self._history], default=0) + 1
        warm_delta = 18 if (next_id % 2 == 0) else -14
        tint = (255, 220, 175, 18) if warm_delta > 0 else (180, 210, 255, 18)
        new_pix = make_graded_variation(self.canvas.base_pixmap(), tint, warm_delta)
        self.canvas.set_result_pixmap(new_pix)
        self.view_mode_seg.set_current("Result", emit=True)

        entry = HistoryEntry(
            entry_id=next_id,
            title=f"Gen {self.res_group.current()}",
            model=self.model_combo.currentText().split()[0],
            resolution=self.res_group.current(),
            category="Edits" if any(b.enabled for b in self._edit_boxes) else "Base",
            starred=False,
            grade_tint=tint,
            warmth=warm_delta,
        )
        self._history.insert(0, entry)
        self._history_pixmaps[next_id] = new_pix
        self._selected_history_id = next_id
        self._refresh_history_strip()
        self._set_status(f"Render #{next_id:02d} complete — added to History filmstrip")

    # --- Edit Studio Handlers ---

    def _on_edit_tool_changed(self, tool: str) -> None:
        self.canvas.set_edit_tool(tool)
        if not self.edit_toggle_btn.isChecked():
            self.edit_toggle_btn.setChecked(True)

    def _on_canvas_box_selected(self, item_id: int) -> None:
        self._selected_edit_id = item_id
        self.inspector_tabs.setCurrentIndex(0)
        self._refresh_edit_cards()

    def _on_canvas_box_created(self, kind: str, rect_norm: QRectF) -> None:
        self._edit_counter += 1
        col = EDIT_PALETTE[(self._edit_counter - 1) % len(EDIT_PALETTE)]
        new_item = EditBoxItem(
            item_id=self._edit_counter,
            kind=kind,
            rect_norm=rect_norm,
            action="Prompt" if kind == "box" else "Replace",
            color=col,
            prompt="Describe localized edit for this region...",
        )
        self._edit_boxes.append(new_item)
        self._selected_edit_id = new_item.item_id
        self.inspector_tabs.setCurrentIndex(0)
        self._refresh_edit_cards()
        self._set_status(f"Created Edit Box #{new_item.item_id} — edit prompt inline in Right Inspector")

    def _on_canvas_box_moved(self, item_id: int, new_rect: QRectF) -> None:
        for b in self._edit_boxes:
            if b.item_id == item_id:
                b.rect_norm = new_rect
                break
        self.canvas.set_edit_boxes(self._edit_boxes, self._selected_edit_id)

    def _on_edit_card_selected(self, item_id: int) -> None:
        self._selected_edit_id = item_id
        for i in range(self.edit_cards_layout.count() - 1):
            w = self.edit_cards_layout.itemAt(i).widget()
            if isinstance(w, QueuedEditCard):
                w.set_selected(w.item_id == item_id)
        self.canvas.set_selected_edit_id(item_id)

    def _on_edit_card_deleted(self, item_id: int) -> None:
        self._edit_boxes = [b for b in self._edit_boxes if b.item_id != item_id]
        if self._selected_edit_id == item_id:
            self._selected_edit_id = self._edit_boxes[0].item_id if self._edit_boxes else None
        self._refresh_edit_cards()
        self._set_status(f"Removed Edit #{item_id}")

    def _on_edit_card_toggled(self, item_id: int, enabled: bool) -> None:
        for b in self._edit_boxes:
            if b.item_id == item_id:
                b.enabled = enabled
                break
        self.canvas.set_edit_boxes(self._edit_boxes, self._selected_edit_id)

    def _on_edit_card_prompt_changed(self, item_id: int, txt: str) -> None:
        for b in self._edit_boxes:
            if b.item_id == item_id:
                b.prompt = txt
                break

    def _add_quick_edit_item(self, action: str, default_prompt: str) -> None:
        self._edit_counter += 1
        col = EDIT_PALETTE[(self._edit_counter - 1) % len(EDIT_PALETTE)]
        offset = ((self._edit_counter - 1) % 4) * 0.06
        new_item = EditBoxItem(
            item_id=self._edit_counter,
            kind="box",
            rect_norm=QRectF(0.28 + offset, 0.34 + offset * 0.5, 0.24, 0.18),
            action=action,
            color=col,
            prompt=default_prompt,
            swatch=self._recolor_swatch,
        )
        self._edit_boxes.append(new_item)
        self._selected_edit_id = new_item.item_id
        self.show_boxes_cb.setChecked(True)
        self._refresh_edit_cards()
        self._set_status(f"Added {action} card #{new_item.item_id}")

    def _on_analyze_scene(self) -> None:
        if any(b.prompt.startswith("Limewash") for b in self._edit_boxes):
            self._set_status("Scene Analysis complete — 4 architectural elements mapped")
            return
        self._add_quick_edit_item("Prompt", "Limewash textured plaster accent wall with soft grazing light")
        self._edit_boxes[-1].rect_norm = QRectF(0.06, 0.10, 0.26, 0.52)
        self._refresh_edit_cards()
        self._set_status("✦ Nano Banana 3 detected Accent Wall & added Edit Box")

    def _on_flip_selected_box(self) -> None:
        for b in self._edit_boxes:
            if b.item_id == self._selected_edit_id:
                b.flip_h = not b.flip_h
                self._refresh_edit_cards()
                self._set_status(f"Toggled Flip H on Edit #{b.item_id}")
                return

    def _on_rotate_selected_box(self, delta: int, reset: bool = False) -> None:
        for b in self._edit_boxes:
            if b.item_id == self._selected_edit_id:
                b.rotation = 0 if reset else (b.rotation + delta) % 360
                self._refresh_edit_cards()
                self._set_status(f"Rotation on Edit #{b.item_id}: {b.rotation}°")
                return

    def _on_pick_swatch(self) -> None:
        col = QtWidgets.QColorDialog.getColor(QColor(self._recolor_swatch), self, "Pick Recolor Target")
        if col.isValid():
            self._recolor_swatch = col.name().upper()
            self.swatch_btn.setStyleSheet(
                f"background: {self._recolor_swatch}; border: 1px solid #555; border-radius: 4px;"
            )
            self._set_status(f"Recolor swatch set to {self._recolor_swatch}")

    def _on_split_layers(self) -> None:
        self._layers.insert(0, LayerItem("AI Object Split (Sofa)", "Cutout", "Normal", 100, 2, True))
        self._refresh_layers_list()
        self.inspector_tabs.setCurrentIndex(1)
        self._set_status("Split foreground furniture into non-destructive Layers stack")

    def _on_restore_edits(self) -> None:
        self.canvas.set_result_pixmap(self.canvas.base_pixmap())
        self._set_status("Restored original unedited Result frame")

    # --- Layers Handlers ---

    def _on_add_layer(self) -> None:
        idx = len(self._layers) + 1
        self._layers.insert(0, LayerItem(f"Grade Adjustment {idx}", "Adjustment", "Soft Light", 70, 6, True))
        self._refresh_layers_list()
        self._set_status("Added new non-destructive adjustment layer")

    def _on_layer_selected(self, row: int) -> None:
        if 0 <= row < len(self._layers):
            layer = self._layers[row]
            self.layer_opacity_slider.blockSignals(True)
            self.layer_feather_slider.blockSignals(True)
            self.layer_opacity_slider.setValue(layer.opacity)
            self.layer_opacity_val.setText(f"{layer.opacity}%")
            self.layer_feather_slider.setValue(layer.feather)
            self.layer_feather_val.setText(f"{layer.feather}px")
            self.layer_opacity_slider.blockSignals(False)
            self.layer_feather_slider.blockSignals(False)

    def _on_layer_opacity_changed(self, val: int) -> None:
        self.layer_opacity_val.setText(f"{val}%")
        row = self.layers_list.currentRow()
        if 0 <= row < len(self._layers):
            self._layers[row].opacity = val
            self._layers[row].visible = val > 0
            item = self.layers_list.item(row)
            l = self._layers[row]
            eye = "●" if l.visible else "○"
            item.setText(f"  {eye}   {l.name}   [{l.blend_mode} • {l.opacity}%]")

    def _on_layer_feather_changed(self, val: int) -> None:
        self.layer_feather_val.setText(f"{val}px")
        row = self.layers_list.currentRow()
        if 0 <= row < len(self._layers):
            self._layers[row].feather = val

    # --- Presets & References Handlers ---

    def _apply_preset(self, preset: PresetItem) -> None:
        self._prompt_undo_stack.append(self.prompt_widget.text())
        self.prompt_undo_btn.setEnabled(True)
        self.prompt_widget.set_text(preset.prompt_snippet)
        self._set_status(f"Applied preset '{preset.title}' to Prompt & Engine")

    def _on_add_reference(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select Reference Image", "", "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            pix = QPixmap(path)
            if not pix.isNull():
                name = os.path.basename(path)[:18]
                self._references.append(ReferenceItem(name, 65, True, ("#333", "#666", "#999"), pix))
                self._refresh_references_grid()
                self._set_status(f"Added reference image: {name}")
                return
        self._references.append(ReferenceItem("Limewash Plaster", 55, True, ("#CFC8BE", "#B2A89C", "#EBE6DF")))
        self._refresh_references_grid()
        self._set_status("Added architectural material reference card")

    def _on_paste_reference(self) -> None:
        self._references.append(ReferenceItem("Clipboard Mood", 60, True, ("#3A4654", "#697A8C", "#DCE4EC")))
        self._refresh_references_grid()
        self._set_status("Pasted moodboard reference card")

    def _on_remove_reference(self) -> None:
        if self._references:
            removed = self._references.pop()
            self._refresh_references_grid()
            self._set_status(f"Removed reference '{removed.title}'")

    def _on_clear_references(self) -> None:
        self._references.clear()
        self._refresh_references_grid()
        self._set_status("Cleared all visual references")

    def _toggle_reference(self, index: int, active: bool) -> None:
        if 0 <= index < len(self._references):
            self._references[index].active = active

    # --- History Filmstrip & Result Actions ---

    def _on_history_filter_changed(self, flt: str) -> None:
        self._history_filter = flt
        self._refresh_history_strip()

    def _on_history_clicked(self, entry_id: int) -> None:
        self._selected_history_id = entry_id
        pix = self._history_pixmaps.get(entry_id)
        if pix is not None:
            if self._compare_ab_history:
                self.canvas.set_compare_a_source(pix, f"Hist #{entry_id:02d}")
                self.view_mode_seg.set_current("A|B", emit=True)
            else:
                self.canvas.set_result_pixmap(pix)
                self.view_mode_seg.set_current("Result", emit=True)
        self._refresh_history_strip()
        self._set_status(f"Loaded History #{entry_id:02d}")

    def _on_history_star_toggled(self, entry_id: int) -> None:
        for e in self._history:
            if e.entry_id == entry_id:
                e.starred = not e.starred
                break
        self._refresh_history_strip()

    def _on_compare_ab_toggled(self, active: bool) -> None:
        self._compare_ab_history = active
        if active:
            pix = self._history_pixmaps.get(self._selected_history_id)
            self.canvas.set_compare_a_source(pix, f"Hist #{self._selected_history_id:02d}")
            self.view_mode_seg.set_current("A|B", emit=True)
            self._set_status("Comparing selected History item (A) vs active Result (B)")
        else:
            self.canvas.set_compare_a_source(None, "Input Clay")
            self._set_status("A|B Split reset to Input Clay vs Result")

    def _send_result_to_ref(self) -> None:
        self._references.append(
            ReferenceItem("Active Result", 50, True, ("#888", "#AAA", "#CCC"), self.canvas.result_pixmap())
        )
        self._refresh_references_grid()
        self.inspector_tabs.setCurrentIndex(3)
        self._set_status("Added active Result to References moodboard")

    def _add_current_to_history(self) -> None:
        next_id = max([e.entry_id for e in self._history], default=0) + 1
        pix = QPixmap(self.canvas.result_pixmap())
        entry = HistoryEntry(
            entry_id=next_id,
            title="Snapshot",
            model=self.model_combo.currentText().split()[0],
            resolution=self.res_group.current(),
            category="Base",
            starred=True,
        )
        self._history.insert(0, entry)
        self._history_pixmaps[next_id] = pix
        self._selected_history_id = next_id
        self._refresh_history_strip()
        self._set_status(f"Saved snapshot #{next_id:02d} to History filmstrip")

    def _on_load_image(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Load Input Render", "", "Images (*.png *.jpg *.jpeg *.exr *.tif)"
        )
        if path:
            pix = QPixmap(path)
            if not pix.isNull():
                self.canvas.set_result_pixmap(pix)
                self._set_status(f"Loaded image: {os.path.basename(path)}")

    def _on_save_result(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save AI Render", "Portal_Cam_Living_01.png", "PNG (*.png);;JPEG (*.jpg)"
        )
        if path:
            self.canvas.result_pixmap().save(path)
            self._set_status(f"Saved render to {path}")

    def _on_browse_output(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Output Folder", self.out_path_edit.text())
        if folder:
            self.out_path_edit.setText(folder)

    # --- Dialog Launchers & Shortcuts ---

    def _open_settings_dialog(self) -> None:
        dlg = SettingsDialog(self)
        _exec_qt(dlg)

    def _open_contour_dialog(self) -> None:
        dlg = ContourDialog(self.canvas._contour_enabled, self)
        if _exec_qt(dlg):
            self.canvas.set_contour_preview(dlg.enable_cb.isChecked())
            self._set_status(f"Contour guidance {'enabled' if dlg.enable_cb.isChecked() else 'disabled'}")

    def _open_batch_cams_dialog(self) -> None:
        QtWidgets.QMessageBox.information(
            self,
            "Batch Cameras Queue",
            "Queued 3 scene cameras for automated Portal AI rendering:\n\n"
            "• Cam_Living_01 (35mm) — 2K\n"
            "• Cam_Kitchen_02 (28mm) — 2K\n"
            "• Cam_Detail_03 (50mm) — 2K",
        )
        self._set_status("Batch Camera Queue inspected (3 cameras)")

    def _open_help_dialog(self) -> None:
        dlg = HelpDialog(self)
        _exec_qt(dlg)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("1"), self, lambda: self.view_mode_seg.set_current("Input", emit=True))
        QShortcut(QKeySequence("2"), self, lambda: self.view_mode_seg.set_current("Result", emit=True))
        QShortcut(QKeySequence("3"), self, lambda: self.view_mode_seg.set_current("A|B", emit=True))
        QShortcut(QKeySequence("4"), self, lambda: self.view_mode_seg.set_current("Ghost", emit=True))
        QShortcut(QKeySequence("M"), self, lambda: self.mask_toggle_btn.toggle())
        QShortcut(QKeySequence("E"), self, lambda: self.edit_toggle_btn.toggle())
        QShortcut(QKeySequence("F"), self, self.canvas.set_zoom_fit)
        QShortcut(QKeySequence("Ctrl+G"), self, self._on_generate_ai)


# ---------------------------------------------------------------------------
# QSS Theme — Warm Neutral Architectural Charcoal + Restrained Cool-Steel Blue
# ---------------------------------------------------------------------------

def _build_stylesheet() -> str:
    return f"""
    QMainWindow#PortalMainWindow, QDialog {{
        background-color: {COLORS['bg_base']};
        color: {COLORS['text_primary']};
        font-family: "Segoe UI", "Inter", sans-serif;
        font-size: 12.5px;
    }}
    QWidget {{
        color: {COLORS['text_primary']};
        font-family: "Segoe UI", "Inter", sans-serif;
        font-size: 12.5px;
    }}
    QSplitter::handle {{
        background-color: {COLORS['bg_base']};
    }}
    QSplitter::handle:hover {{
        background-color: {COLORS['accent']};
    }}

    /* Bento Cards & Panels */
    QFrame#BentoCard, QFrame#ViewportCard, QFrame#FilmstripCard, QFrame#RightInspector {{
        background-color: {COLORS['bg_card']};
        border: 1px solid {COLORS['border']};
        border-radius: 8px;
    }}
    QFrame#BentoHeader {{
        background-color: rgba(255, 255, 255, 0.02);
        border-bottom: 1px solid {COLORS['border_subtle']};
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
    }}
    QLabel#BentoTitle {{
        color: {COLORS['text_secondary']};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.6px;
    }}
    QLabel#BentoChevron {{
        color: {COLORS['text_muted']};
        font-size: 12px;
    }}
    QLabel#FieldLabel {{
        color: {COLORS['text_secondary']};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#CostReadout {{
        color: {COLORS['text_secondary']};
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border_subtle']};
        border-radius: 5px;
        padding: 5px 8px;
        font-size: 11.5px;
    }}

    /* Center Viewport Bars */
    QFrame#CenterTopToolbar {{
        background-color: {COLORS['bg_card']};
        border-bottom: 1px solid {COLORS['border']};
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
    }}
    QFrame#MaskRibbon {{
        background-color: #20232B;
        border-bottom: 1px solid {COLORS['border']};
    }}
    QFrame#ResultActionsBar {{
        background-color: #1D1D20;
        border-bottom: 1px solid {COLORS['border_subtle']};
    }}
    QFrame#BottomStatusBar {{
        background-color: {COLORS['bg_card']};
        border: 1px solid {COLORS['border_subtle']};
        border-radius: 6px;
    }}

    /* Buttons */
    QPushButton {{
        background-color: {COLORS['bg_elevated']};
        border: 1px solid {COLORS['border']};
        border-radius: 5px;
        color: {COLORS['text_primary']};
        padding: 4px 10px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton:hover {{
        background-color: {COLORS['bg_hover']};
        border-color: #4A4A54;
    }}
    QPushButton:pressed {{
        background-color: {COLORS['bg_recessed']};
    }}
    QPushButton:checked {{
        background-color: {COLORS['accent_soft']};
        border-color: {COLORS['accent']};
        color: #FFFFFF;
    }}
    QPushButton:disabled {{
        color: {COLORS['text_muted']};
        background-color: #202023;
        border-color: #2A2A2F;
    }}

    QPushButton#PrimaryCTA {{
        background-color: {COLORS['accent']};
        border: 1px solid {COLORS['accent_hover']};
        color: #FFFFFF;
        font-weight: 700;
        font-size: 12.5px;
        border-radius: 6px;
    }}
    QPushButton#PrimaryCTA:hover {{
        background-color: {COLORS['accent_hover']};
    }}
    QPushButton#PrimaryCTA:pressed {{
        background-color: {COLORS['accent_pressed']};
    }}

    QPushButton#AccentOutlineBtn {{
        background-color: rgba(75, 137, 255, 0.12);
        border: 1px solid rgba(75, 137, 255, 0.55);
        color: #DCE8FF;
        font-weight: 600;
    }}
    QPushButton#AccentOutlineBtn:hover {{
        background-color: rgba(75, 137, 255, 0.22);
        border-color: {COLORS['accent']};
    }}

    QPushButton#SlimActionBtn {{
        background-color: transparent;
        border: 1px solid {COLORS['border_subtle']};
        border-radius: 4px;
        padding: 2px 9px;
        color: {COLORS['text_secondary']};
        font-size: 11.5px;
    }}
    QPushButton#SlimActionBtn:hover {{
        background-color: {COLORS['bg_elevated']};
        color: {COLORS['text_primary']};
        border-color: {COLORS['border']};
    }}

    QPushButton#ActionChip, QPushButton#ToggleChip {{
        background-color: {COLORS['bg_elevated']};
        border: 1px solid {COLORS['border']};
        border-radius: 12px;
        padding: 3px 10px;
        font-size: 11.5px;
    }}
    QPushButton#ToggleChip:checked {{
        background-color: {COLORS['accent_soft']};
        border-color: {COLORS['accent']};
        color: #FFFFFF;
    }}

    QPushButton#MicroIconBtn {{
        background-color: transparent;
        border: none;
        color: {COLORS['text_muted']};
        font-weight: 700;
        font-size: 14px;
        padding: 0px;
    }}
    QPushButton#MicroIconBtn:hover {{
        color: {COLORS['danger']};
        background-color: rgba(224, 90, 90, 0.14);
        border-radius: 4px;
    }}

    /* Segmented Controls */
    QFrame#SegmentedContainer {{
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border']};
        border-radius: 6px;
    }}
    QPushButton#SegButton {{
        background-color: transparent;
        border: none;
        border-radius: 4px;
        color: {COLORS['text_secondary']};
        padding: 3px 9px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton#SegButton:hover {{
        color: {COLORS['text_primary']};
        background-color: rgba(255, 255, 255, 0.05);
    }}
    QPushButton#SegButton:checked {{
        background-color: {COLORS['accent']};
        color: #FFFFFF;
    }}

    /* Inputs & ComboBoxes */
    QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border']};
        border-radius: 5px;
        color: {COLORS['text_primary']};
        padding: 4px 8px;
        selection-background-color: {COLORS['accent']};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
        border-color: {COLORS['accent']};
    }}
    QComboBox {{
        min-height: 22px;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {COLORS['bg_elevated']};
        border: 1px solid {COLORS['border']};
        selection-background-color: {COLORS['accent']};
        color: {COLORS['text_primary']};
    }}

    /* Inspector Tabs */
    QTabWidget#InspectorTabs::pane {{
        border: none;
        border-top: 1px solid {COLORS['border']};
        background-color: {COLORS['bg_card']};
    }}
    QTabWidget#InspectorTabs QTabBar::tab {{
        background-color: transparent;
        color: {COLORS['text_secondary']};
        padding: 9px 11px;
        font-size: 12px;
        font-weight: 600;
        border-bottom: 2px solid transparent;
    }}
    QTabWidget#InspectorTabs QTabBar::tab:hover {{
        color: {COLORS['text_primary']};
    }}
    QTabWidget#InspectorTabs QTabBar::tab:selected {{
        color: #FFFFFF;
        border-bottom: 2px solid {COLORS['accent']};
        background-color: rgba(75, 137, 255, 0.08);
    }}

    /* Cards inside Right Inspector & Filmstrip */
    QFrame#SubtleInsetBox {{
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border_subtle']};
        border-radius: 6px;
    }}
    QFrame#QueuedEditCard, QFrame#PresetCard {{
        background-color: {COLORS['bg_elevated']};
        border: 1px solid {COLORS['border']};
        border-radius: 7px;
    }}
    QFrame#QueuedEditCard[selected="true"] {{
        border: 1.5px solid {COLORS['accent']};
        background-color: #2A2E38;
    }}
    QLabel#MiniPillBadge {{
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border']};
        border-radius: 4px;
        padding: 1px 6px;
        font-size: 11px;
        color: {COLORS['text_secondary']};
    }}
    QLineEdit#InlineEditPrompt {{
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border_subtle']};
        border-radius: 5px;
        padding: 4px 8px;
        font-size: 12px;
    }}
    QLineEdit#InlineEditPrompt:focus {{
        border-color: {COLORS['accent']};
    }}

    QFrame#HistoryThumbCard {{
        background-color: {COLORS['bg_elevated']};
        border: 1px solid {COLORS['border']};
        border-radius: 6px;
    }}
    QFrame#HistoryThumbCard:hover {{
        border-color: #565662;
    }}
    QFrame#HistoryThumbCard[selected="true"] {{
        border: 2px solid {COLORS['accent']};
        background-color: #2A2E38;
    }}

    /* Lists & Scrollbars */
    QListWidget#LayersList {{
        background-color: {COLORS['bg_recessed']};
        border: 1px solid {COLORS['border']};
        border-radius: 6px;
        outline: none;
    }}
    QListWidget#LayersList::item {{
        border-bottom: 1px solid {COLORS['border_subtle']};
        padding: 2px 4px;
    }}
    QListWidget#LayersList::item:selected {{
        background-color: {COLORS['accent_soft']};
        color: #FFFFFF;
    }}

    QScrollArea {{
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 7px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: #3D3D45;
        border-radius: 3px;
        min-height: 24px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #52525D;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 7px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: #3D3D45;
        border-radius: 3px;
        min-width: 24px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}

    QSlider::groove:horizontal {{
        height: 4px;
        background: {COLORS['bg_recessed']};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: {COLORS['accent']};
        width: 12px;
        height: 12px;
        margin: -4px 0;
        border-radius: 6px;
    }}
    QCheckBox {{
        spacing: 6px;
        color: {COLORS['text_primary']};
    }}
    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border-radius: 3px;
        border: 1px solid {COLORS['border']};
        background: {COLORS['bg_recessed']};
    }}
    QCheckBox::indicator:checked {{
        background: {COLORS['accent']};
        border-color: {COLORS['accent_hover']};
    }}
    """


# ---------------------------------------------------------------------------
# Entry Point (3ds Max & Standalone)
# ---------------------------------------------------------------------------

def launch():
    """Launch Portal AI Concept C window, parenting to 3ds Max main window when available."""
    global _WINDOW

    parent = None
    try:
        import qtmax  # type: ignore
        parent = qtmax.GetQMaxMainWindow()
    except Exception:
        parent = None

    app = QtWidgets.QApplication.instance()
    created_app = False
    if app is None:
        app = QtWidgets.QApplication(sys.argv)
        created_app = True

    if _WINDOW is not None:
        try:
            _WINDOW.close()
            _WINDOW.deleteLater()
        except Exception:
            pass

    _WINDOW = PortalWorkstationWindow(parent=parent)
    _WINDOW.show()
    _WINDOW.raise_()
    _WINDOW.activateWindow()

    if created_app:
        _exec_qt(app)
    return _WINDOW


if __name__ == "__main__":
    launch()
