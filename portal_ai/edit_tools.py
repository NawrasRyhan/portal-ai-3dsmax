"""Interactive Nano Banana 3 edit tools: visual markup, prompt builders, and layer split dialog."""

from __future__ import annotations

from dataclasses import dataclass, replace as dc_replace
import math
from typing import Any, Dict, List, Optional, Tuple

from .dpi import dp, fit_dialog_to_screen, scale_qss
from .gemini_client import estimate_cost_usd
from .mask_tools import compute_feather_px_from_bbox, compute_mask_bbox, crop_rect_from_bbox
from .qt_compat import (
    Qt,
    QtCore,
    QtGui,
    QtWidgets,
    grayscale_to_alpha8,
    qimage_readonly_view,
)

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    np = None  # type: ignore
    _HAS_NUMPY = False

DEFAULT_ARCHVIZ_LAYERS: List[str] = [
    "Clean, fully inpainted architectural room/exterior background with all foreground movable subjects removed",
    "Primary foreground furniture / seating group isolated at exact original position and scale on a transparent background",
    "Lighting fixtures, lamps, and decor accents isolated at exact original position and scale on a transparent background",
    "Plants, trees, and secondary props isolated at exact original position and scale on a transparent background",
]


@dataclass
class PendingEditOp:
    """Single queued interactive edit operation for one-shot Nano Banana 3 execution."""

    op_id: int
    kind: str  # "move" | "remove" | "recolor" | "replace"
    sel_box: Optional[QtCore.QRectF] = None
    target_box: Optional[QtCore.QRectF] = None
    mask_img: Optional[QtGui.QImage] = None
    cutout_pix: Optional[QtGui.QPixmap] = None
    scale_x: float = 1.0
    scale_y: float = 1.0
    flip_h: bool = False
    rotate_deg: int = 0
    color_hex: str = ""
    note: str = ""
    object_count: int = 1

    def _truncated_note(self, max_chars: int) -> str:
        clean = " ".join((self.note or "").split())
        if not clean:
            return ""
        if len(clean) <= max_chars:
            return clean
        return clean[: max(1, max_chars - 1)].rstrip() + "…"

    def short_label(self, *, include_note: bool = False, max_note_chars: int = 18) -> str:
        cnt_tag = f"{self.object_count} objs" if self.object_count > 1 else ""
        if self.kind == "move":
            tags = [cnt_tag] if cnt_tag else []
            avg_s = (self.scale_x + self.scale_y) * 0.5
            if abs(self.scale_x - 1.0) > 0.05 or abs(self.scale_y - 1.0) > 0.05:
                tags.append(f"{round(avg_s * 100)}%")
            if self.flip_h:
                tags.append("Flip H")
            if self.rotate_deg != 0:
                tags.append(f"{self.rotate_deg:+d}°")
            extra = f" ({', '.join(tags)})" if tags else ""
            base = f"#{self.op_id} Move{extra}"
        elif self.kind == "remove":
            extra = f" ({cnt_tag})" if cnt_tag else ""
            base = f"#{self.op_id} Remove{extra}"
        elif self.kind == "recolor":
            hx = (self.color_hex or "").strip()
            extra = f" ({cnt_tag})" if cnt_tag else ""
            base = f"#{self.op_id} Recolor{extra} {hx}".strip()
        elif self.kind == "replace":
            extra = f" ({cnt_tag})" if cnt_tag else ""
            base = f"#{self.op_id} Prompt{extra}"
        else:
            base = f"#{self.op_id} {self.kind.title()}"
        if include_note:
            snip = self._truncated_note(max_note_chars)
            if snip:
                sep = ": " if self.kind == "replace" else " · "
                return f"{base}{sep}{snip}"
        return base

    def canvas_label(self, max_note_chars: int = 28) -> str:
        snip = self._truncated_note(max_note_chars)
        if self.kind == "move":
            base = self.short_label()
            return f"{base} · {snip}" if snip else base
        if self.kind == "remove":
            cnt_tag = f" ({self.object_count} objs)" if self.object_count > 1 else ""
            base = f"#{self.op_id} REMOVE{cnt_tag}"
            return f"{base}: {snip}" if snip else base
        if self.kind == "recolor":
            base = self.short_label()
            return f"{base} · {snip}" if snip else base
        if self.kind == "replace":
            cnt_tag = f" ({self.object_count} objs)" if self.object_count > 1 else ""
            base = f"#{self.op_id} PROMPT{cnt_tag}"
            return f"{base}: {snip}" if snip else base
        return self.short_label(include_note=True, max_note_chars=max_note_chars)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize JSON-safe geometry and metadata for History persistence."""
        def _rect_list(r: Optional[QtCore.QRectF]) -> Optional[List[float]]:
            if r is None or r.isNull():
                return None
            return [
                round(float(r.x()), 6),
                round(float(r.y()), 6),
                round(float(r.width()), 6),
                round(float(r.height()), 6),
            ]

        return {
            "op_id": int(self.op_id),
            "kind": str(self.kind or ""),
            "sel_box": _rect_list(self.sel_box),
            "target_box": _rect_list(self.target_box),
            "scale_x": float(self.scale_x),
            "scale_y": float(self.scale_y),
            "flip_h": bool(self.flip_h),
            "rotate_deg": int(self.rotate_deg),
            "color_hex": str(self.color_hex or ""),
            "note": str(self.note or ""),
            "object_count": max(1, int(self.object_count or 1)),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Optional["PendingEditOp"]:
        """Reconstruct a PendingEditOp from a serialized dict, or None if invalid."""
        if not isinstance(data, dict):
            return None
        kind = str(data.get("kind", "") or "").strip()
        if kind not in ("move", "remove", "recolor", "replace"):
            return None

        def _parse_rect(raw: Any) -> Optional[QtCore.QRectF]:
            if isinstance(raw, (list, tuple)) and len(raw) == 4:
                try:
                    x, y, w, h = float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3])
                    if w > 0.0 and h > 0.0:
                        return QtCore.QRectF(x, y, w, h)
                except (TypeError, ValueError):
                    return None
            return None

        try:
            op_id = int(data.get("op_id", 1) or 1)
        except (TypeError, ValueError):
            op_id = 1
        try:
            scale_x = float(data.get("scale_x", 1.0) or 1.0)
        except (TypeError, ValueError):
            scale_x = 1.0
        try:
            scale_y = float(data.get("scale_y", 1.0) or 1.0)
        except (TypeError, ValueError):
            scale_y = 1.0
        try:
            rotate_deg = int(data.get("rotate_deg", 0) or 0)
        except (TypeError, ValueError):
            rotate_deg = 0
        try:
            object_count = max(1, int(data.get("object_count", 1) or 1))
        except (TypeError, ValueError):
            object_count = 1

        sel_box = _parse_rect(data.get("sel_box"))
        target_box = _parse_rect(data.get("target_box"))
        if sel_box is None and target_box is None:
            return None

        return cls(
            op_id=op_id,
            kind=kind,
            sel_box=sel_box,
            target_box=target_box,
            scale_x=scale_x,
            scale_y=scale_y,
            flip_h=bool(data.get("flip_h", False)),
            rotate_deg=rotate_deg,
            color_hex=str(data.get("color_hex", "") or ""),
            note=str(data.get("note", "") or ""),
            object_count=object_count,
        )


def _tint_mask_rgba(
    mask_img: QtGui.QImage,
    rgba: Tuple[int, int, int, int],
) -> QtGui.QImage:
    """Convert a grayscale mask (>127 white) into a translucent RGBA tint QImage."""
    g = mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    w, h = g.width(), g.height()
    r, gr, b, a = rgba
    if _HAS_NUMPY:
        stride = g.bytesPerLine()
        buf = np.frombuffer(qimage_readonly_view(g), dtype=np.uint8).reshape((h, stride))[:, :w]
        active = buf > 127
        out = np.zeros((h, w, 4), dtype=np.uint8)
        out[active] = [r, gr, b, a]
        out_c = np.ascontiguousarray(out)
        return QtGui.QImage(out_c.data, w, h, w * 4, QtGui.QImage.Format_RGBA8888).copy()
    out_img = QtGui.QImage(w, h, QtGui.QImage.Format_RGBA8888)
    out_img.fill(QtGui.QColor(0, 0, 0, 0))
    fill_c = QtGui.QColor(r, gr, b, a)
    for y in range(h):
        for x in range(w):
            if g.pixelColor(x, y).red() > 127:
                out_img.setPixelColor(x, y, fill_c)
    return out_img


def _draw_arrow(
    painter: QtGui.QPainter,
    p1: QtCore.QPointF,
    p2: QtCore.QPointF,
    color: QtGui.QColor,
    stroke: int,
) -> None:
    line = QtCore.QLineF(p1, p2)
    if line.length() < 8.0:
        return
    arrow_pen = QtGui.QPen(color, stroke, Qt.SolidLine, Qt.RoundCap)
    painter.setPen(arrow_pen)
    painter.drawLine(line)

    head_len = max(14.0, stroke * 3.5)
    angle_rad = line.angle() * math.pi / 180.0
    ux = math.cos(angle_rad)
    uy = -math.sin(angle_rad)
    base_c = QtCore.QPointF(p2.x() - ux * head_len, p2.y() - uy * head_len)
    perp_x, perp_y = -uy * (head_len * 0.45), ux * (head_len * 0.45)
    tri = QtGui.QPolygonF(
        [
            p2,
            QtCore.QPointF(base_c.x() + perp_x, base_c.y() + perp_y),
            QtCore.QPointF(base_c.x() - perp_x, base_c.y() - perp_y),
        ]
    )
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    painter.drawPolygon(tri)


def _draw_markup_badge(
    painter: QtGui.QPainter,
    anchor: QtCore.QRectF,
    text: str,
    bg_color: QtGui.QColor,
    border_color: QtGui.QColor,
    text_color: QtGui.QColor,
    img_w: int,
    img_h: int,
    stroke: int,
) -> None:
    painter.save()
    font = painter.font()
    font.setPixelSize(max(13, min(32, stroke * 4)))
    font.setBold(True)
    painter.setFont(font)
    fm = painter.fontMetrics()
    tw = fm.horizontalAdvance(text) + 14 if hasattr(fm, "horizontalAdvance") else fm.width(text) + 14
    th = fm.height() + 8
    px = max(4.0, min(float(img_w) - tw - 4.0, anchor.x()))
    py = anchor.y() - th - 4.0 if anchor.y() - th - 4.0 >= 4.0 else min(float(img_h) - th - 4.0, anchor.y() + 4.0)
    pill = QtCore.QRectF(px, py, tw, th)
    painter.setBrush(bg_color)
    painter.setPen(QtGui.QPen(border_color, max(1, stroke // 2)))
    painter.drawRoundedRect(pill, 4, 4)
    painter.setPen(text_color)
    painter.drawText(pill, Qt.AlignCenter, text)
    painter.restore()


def render_visual_markup(
    base_img: QtGui.QImage,
    sel_box: Optional[QtCore.QRectF],
    target_box: Optional[QtCore.QRectF] = None,
    *,
    flip_h: bool = False,
    rotate_deg: int = 0,
) -> QtGui.QImage:
    """Return a copy of base_img annotated with red selection box and optional cyan move/transform box/arrow."""
    if base_img.isNull():
        raise ValueError("Cannot render visual markup on a null image.")
    annotated = base_img.convertToFormat(QtGui.QImage.Format_RGB888).copy()
    w, h = annotated.width(), annotated.height()
    stroke = max(3, min(12, min(w, h) // 180))

    painter = QtGui.QPainter(annotated)
    painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

    if sel_box is not None and not sel_box.isEmpty():
        red_pen = QtGui.QPen(QtGui.QColor(255, 32, 32), stroke)
        red_pen.setJoinStyle(Qt.MiterJoin)
        painter.setPen(red_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(sel_box)

        if target_box is not None and not target_box.isEmpty():
            cyan_color = QtGui.QColor(0, 229, 255)
            cyan_pen = QtGui.QPen(cyan_color, stroke, Qt.DashLine)
            cyan_pen.setJoinStyle(Qt.MiterJoin)
            painter.setPen(cyan_pen)
            if rotate_deg != 0:
                painter.save()
                painter.translate(target_box.center())
                painter.rotate(float(rotate_deg))
                painter.drawRect(
                    QtCore.QRectF(
                        -target_box.width() * 0.5,
                        -target_box.height() * 0.5,
                        target_box.width(),
                        target_box.height(),
                    )
                )
                painter.restore()
            else:
                painter.drawRect(target_box)

            _draw_arrow(painter, sel_box.center(), target_box.center(), cyan_color, stroke)

            sx = target_box.width() / sel_box.width() if sel_box.width() > 0 else 1.0
            sy = target_box.height() / sel_box.height() if sel_box.height() > 0 else 1.0
            tags = []
            if abs(sx - 1.0) > 0.05 or abs(sy - 1.0) > 0.05:
                tags.append(f"SCALE {round(((sx + sy) * 0.5) * 100)}%")
            if flip_h:
                tags.append("FLIP H")
            if rotate_deg != 0:
                tags.append(f"ROT {rotate_deg:+d}°")
            if tags:
                _draw_markup_badge(
                    painter,
                    target_box,
                    " | ".join(tags),
                    QtGui.QColor(12, 34, 42, 220),
                    cyan_color,
                    QtGui.QColor(185, 250, 255),
                    w,
                    h,
                    stroke,
                )

    painter.end()
    return annotated


def render_multi_edit_markup(
    base_img: QtGui.QImage,
    ops: List[PendingEditOp],
) -> QtGui.QImage:
    """Render one annotated visual guide image containing all queued multi-edit operations."""
    if base_img.isNull():
        raise ValueError("Cannot render visual markup on a null image.")
    annotated = base_img.convertToFormat(QtGui.QImage.Format_RGB888).copy()
    w, h = annotated.width(), annotated.height()
    stroke = max(3, min(12, min(w, h) // 180))

    painter = QtGui.QPainter(annotated)
    painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

    for op in ops:
        if op.kind == "move":
            if op.mask_img is not None and not op.mask_img.isNull():
                tint = _tint_mask_rgba(op.mask_img, (255, 48, 48, 70))
                painter.drawImage(0, 0, tint)
            if op.sel_box is not None and not op.sel_box.isEmpty():
                red_pen = QtGui.QPen(QtGui.QColor(255, 38, 38), stroke)
                red_pen.setJoinStyle(Qt.MiterJoin)
                painter.setPen(red_pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(op.sel_box)
                _draw_markup_badge(
                    painter,
                    op.sel_box,
                    f"#{op.op_id} FROM",
                    QtGui.QColor(48, 12, 12, 225),
                    QtGui.QColor(255, 70, 70),
                    QtGui.QColor(255, 215, 215),
                    w,
                    h,
                    stroke,
                )
            if op.target_box is not None and not op.target_box.isEmpty():
                if op.cutout_pix is not None and not op.cutout_pix.isNull():
                    cut_img = op.cutout_pix.toImage()
                    painter.save()
                    painter.setOpacity(0.95)
                    painter.translate(op.target_box.center())
                    if op.rotate_deg != 0:
                        painter.rotate(float(op.rotate_deg))
                    if op.flip_h:
                        painter.scale(-1.0, 1.0)
                    painter.drawImage(
                        QtCore.QRectF(
                            -op.target_box.width() * 0.5,
                            -op.target_box.height() * 0.5,
                            op.target_box.width(),
                            op.target_box.height(),
                        ),
                        cut_img,
                        QtCore.QRectF(cut_img.rect()),
                    )
                    painter.restore()
                cyan = QtGui.QColor(0, 229, 255)
                cyan_pen = QtGui.QPen(cyan, stroke, Qt.DashLine)
                cyan_pen.setJoinStyle(Qt.MiterJoin)
                painter.setPen(cyan_pen)
                painter.setBrush(Qt.NoBrush)
                if op.rotate_deg != 0:
                    painter.save()
                    painter.translate(op.target_box.center())
                    painter.rotate(float(op.rotate_deg))
                    painter.drawRect(
                        QtCore.QRectF(
                            -op.target_box.width() * 0.5,
                            -op.target_box.height() * 0.5,
                            op.target_box.width(),
                            op.target_box.height(),
                        )
                    )
                    painter.restore()
                else:
                    painter.drawRect(op.target_box)
                if op.sel_box is not None and not op.sel_box.isEmpty():
                    _draw_arrow(painter, op.sel_box.center(), op.target_box.center(), cyan, stroke)
                tags = [f"#{op.op_id} TO"]
                if abs(op.scale_x - 1.0) > 0.05 or abs(op.scale_y - 1.0) > 0.05:
                    tags.append(f"SCALE {round(((op.scale_x + op.scale_y) * 0.5) * 100)}%")
                if op.flip_h:
                    tags.append("FLIP H")
                if op.rotate_deg != 0:
                    tags.append(f"ROT {op.rotate_deg:+d}°")
                _draw_markup_badge(
                    painter,
                    op.target_box,
                    " | ".join(tags),
                    QtGui.QColor(12, 34, 42, 225),
                    cyan,
                    QtGui.QColor(185, 250, 255),
                    w,
                    h,
                    stroke,
                )
        elif op.kind == "remove":
            if op.mask_img is not None and not op.mask_img.isNull():
                painter.drawImage(0, 0, _tint_mask_rgba(op.mask_img, (255, 42, 42, 95)))
            box = op.sel_box
            if box is not None and not box.isEmpty():
                red = QtGui.QColor(255, 48, 48)
                painter.setPen(QtGui.QPen(red, stroke))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(box)
                painter.drawLine(box.topLeft(), box.bottomRight())
                painter.drawLine(box.topRight(), box.bottomLeft())
                _draw_markup_badge(
                    painter,
                    box,
                    f"#{op.op_id} REMOVE",
                    QtGui.QColor(48, 12, 12, 225),
                    red,
                    QtGui.QColor(255, 220, 220),
                    w,
                    h,
                    stroke,
                )
        elif op.kind == "recolor":
            amber = QtGui.QColor(245, 158, 11)
            swatch = QtGui.QColor(op.color_hex) if op.color_hex else amber
            if op.mask_img is not None and not op.mask_img.isNull():
                painter.drawImage(
                    0,
                    0,
                    _tint_mask_rgba(op.mask_img, (swatch.red(), swatch.green(), swatch.blue(), 105)),
                )
            box = op.sel_box
            if box is not None and not box.isEmpty():
                painter.setPen(QtGui.QPen(amber, stroke))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(box)
                lbl = f"#{op.op_id} RECOLOR {op.color_hex}".strip()
                _draw_markup_badge(
                    painter,
                    box,
                    lbl,
                    QtGui.QColor(40, 26, 8, 225),
                    amber,
                    QtGui.QColor(255, 232, 180),
                    w,
                    h,
                    stroke,
                )
        elif op.kind == "replace":
            violet = QtGui.QColor(192, 132, 252)
            if op.mask_img is not None and not op.mask_img.isNull():
                painter.drawImage(0, 0, _tint_mask_rgba(op.mask_img, (192, 132, 252, 85)))
            box = op.sel_box
            if box is not None and not box.isEmpty():
                painter.setPen(QtGui.QPen(violet, stroke))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(box)
                _draw_markup_badge(
                    painter,
                    box,
                    f"#{op.op_id} PROMPT",
                    QtGui.QColor(34, 16, 48, 225),
                    violet,
                    QtGui.QColor(238, 215, 255),
                    w,
                    h,
                    stroke,
                )

    painter.end()
    return annotated


def _dilate_mask_qt(mask_rgb: QtGui.QImage, radius_px: int) -> QtGui.QImage:
    """Fast pure-Qt separable 1D dilation using C++ QPainter CompositionMode_Lighten."""
    r = max(0, int(radius_px))
    if r <= 0 or mask_rgb.isNull():
        return mask_rgb
    step = 1 if r <= 6 else (2 if r <= 16 else max(2, r // 8))
    offsets = list(range(-r, r + 1, step))
    if r not in offsets:
        offsets.append(r)
    if -r not in offsets:
        offsets.append(-r)

    h_dil = mask_rgb.copy()
    p = QtGui.QPainter(h_dil)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
    for dx in offsets:
        if dx != 0:
            p.drawImage(dx, 0, mask_rgb)
    p.end()

    v_dil = h_dil.copy()
    p = QtGui.QPainter(v_dil)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
    for dy in offsets:
        if dy != 0:
            p.drawImage(0, dy, h_dil)
    p.end()
    return v_dil


def compute_edit_ops_bbox(
    image_size: QtCore.QSize,
    ops: List[PendingEditOp],
) -> Optional[Tuple[int, int, int, int]]:
    """Return the union pixel bbox (min_x, max_x, min_y, max_y) covering all Edit Studio ops."""
    w, h = int(image_size.width()), int(image_size.height())
    if w <= 0 or h <= 0 or not ops:
        return None
    min_x, min_y = w, h
    max_x, max_y = -1, -1

    def _expand(x0: float, y0: float, x1: float, y1: float) -> None:
        nonlocal min_x, min_y, max_x, max_y
        ix0 = max(0, min(w - 1, int(math.floor(x0))))
        iy0 = max(0, min(h - 1, int(math.floor(y0))))
        ix1 = max(0, min(w - 1, int(math.ceil(x1))))
        iy1 = max(0, min(h - 1, int(math.ceil(y1))))
        if ix1 >= ix0 and iy1 >= iy0:
            min_x = min(min_x, ix0)
            min_y = min(min_y, iy0)
            max_x = max(max_x, ix1)
            max_y = max(max_y, iy1)

    for op in ops:
        if op.mask_img is not None and not op.mask_img.isNull():
            m = (
                op.mask_img
                if op.mask_img.size() == image_size
                else op.mask_img.scaled(image_size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
            )
            mb = compute_mask_bbox(m)
            if mb is not None:
                _expand(mb[0], mb[2], mb[1], mb[3])
        if op.sel_box is not None and not op.sel_box.isEmpty():
            r = op.sel_box
            _expand(r.left(), r.top(), r.right(), r.bottom())
        if op.kind == "move" and op.target_box is not None and not op.target_box.isEmpty():
            r = op.target_box
            if op.rotate_deg != 0:
                ang = math.radians(abs(int(op.rotate_deg)))
                c, s = abs(math.cos(ang)), abs(math.sin(ang))
                hw = (r.width() * c + r.height() * s) * 0.5
                hh = (r.width() * s + r.height() * c) * 0.5
                cx, cy = r.center().x(), r.center().y()
                _expand(cx - hw, cy - hh, cx + hw, cy + hh)
            else:
                _expand(r.left(), r.top(), r.right(), r.bottom())

    if max_x < min_x or max_y < min_y:
        return None
    return min_x, max_x, min_y, max_y


def compute_edit_ops_feather_px(
    image_size: QtCore.QSize,
    ops: List[PendingEditOp],
    *,
    feather_pct: float = 6.0,
) -> int:
    """Compute a selection-proportional feather radius in pixels for Edit Studio ops (5-10% ideal)."""
    pct = max(0.0, float(feather_pct))
    if pct <= 0.0:
        return 0
    bbox = compute_edit_ops_bbox(image_size, ops)
    return compute_feather_px_from_bbox(bbox, pct, min_px=2, max_px=240)


def build_edit_ops_crop_rect(
    image_size: QtCore.QSize,
    ops: List[PendingEditOp],
    *,
    pad_ratio: float = 0.35,
    feather_px: int = 12,
    max_area_ratio: float = 0.80,
) -> Optional[QtCore.QRect]:
    """Compute an in-bounds 1:1 square local crop around Edit Studio ops (offset-free for NanoBanana)."""
    w, h = int(image_size.width()), int(image_size.height())
    if w <= 0 or h <= 0 or not ops:
        return None
    bbox = compute_edit_ops_bbox(image_size, ops)
    if bbox is None:
        return None
    # Expand bbox slightly to include protection mask margin + shadow bleed
    pad_extra = max(8, int(feather_px))
    eb = (
        max(0, bbox[0] - pad_extra),
        min(w - 1, bbox[1] + pad_extra),
        max(0, bbox[2] - pad_extra),
        min(h - 1, bbox[3] + pad_extra),
    )
    rect = crop_rect_from_bbox(
        eb,
        w,
        h,
        pad_ratio=pad_ratio,
        min_size=min(512, min(w, h)),
        feather_px=feather_px,
    )
    if rect is None or rect.isEmpty():
        return None
    if (rect.width() * rect.height()) > (w * h * float(max_area_ratio)):
        return None
    return rect


def crop_edit_ops_to_rect(
    ops: List[PendingEditOp],
    crop_rect: QtCore.QRect,
    full_size: Optional[QtCore.QSize] = None,
) -> List[PendingEditOp]:
    """Return a copy of ops with boxes and segment masks translated into crop_rect local coordinates."""
    ox, oy = float(crop_rect.x()), float(crop_rect.y())
    cropped_ops: List[PendingEditOp] = []
    for op in ops:
        new_sel = (
            op.sel_box.translated(-ox, -oy)
            if (op.sel_box is not None and not op.sel_box.isEmpty())
            else None
        )
        new_tgt = (
            op.target_box.translated(-ox, -oy)
            if (op.target_box is not None and not op.target_box.isEmpty())
            else None
        )
        new_mask = None
        if op.mask_img is not None and not op.mask_img.isNull():
            m = op.mask_img
            if full_size is not None and full_size.isValid() and m.size() != full_size:
                m = m.scaled(full_size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
            new_mask = m.copy(crop_rect)
        cropped_ops.append(
            dc_replace(op, sel_box=new_sel, target_box=new_tgt, mask_img=new_mask)
        )
    return cropped_ops


def build_edit_ops_protection_mask(
    image_size: QtCore.QSize,
    ops: List[PendingEditOp],
    *,
    dilate_px: Optional[int] = None,
    feather_pct: float = 6.0,
) -> Optional[QtGui.QImage]:
    """Build a Grayscale8 composite mask (white=edited, black=protected original) for Edit Studio ops."""
    w, h = int(image_size.width()), int(image_size.height())
    if w <= 0 or h <= 0 or not ops:
        return None

    if dilate_px is not None:
        margin = max(0, int(dilate_px))
    else:
        margin = compute_edit_ops_feather_px(image_size, ops, feather_pct=feather_pct)
    canvas = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
    canvas.fill(QtGui.QColor(0, 0, 0))
    painter = QtGui.QPainter(canvas)
    painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QtGui.QColor(255, 255, 255))
    has_region = False

    def _draw_box_expanded(rect: Optional[QtCore.QRectF], pad: float, rotate_deg: int = 0) -> None:
        nonlocal has_region
        if rect is None or rect.isEmpty():
            return
        has_region = True
        radius = pad * 0.35 if pad > 0 else 0.0
        if rotate_deg != 0:
            painter.save()
            painter.translate(rect.center())
            painter.rotate(float(rotate_deg))
            hw = rect.width() * 0.5 + pad
            hh = rect.height() * 0.5 + pad
            if radius > 0:
                painter.drawRoundedRect(QtCore.QRectF(-hw, -hh, hw * 2.0, hh * 2.0), radius, radius)
            else:
                painter.drawRect(QtCore.QRectF(-hw, -hh, hw * 2.0, hh * 2.0))
            painter.restore()
        else:
            exp = rect.adjusted(-pad, -pad, pad, pad).intersected(QtCore.QRectF(0.0, 0.0, float(w), float(h)))
            if radius > 0:
                painter.drawRoundedRect(exp, radius, radius)
            else:
                painter.drawRect(exp)

    for op in ops:
        if op.mask_img is not None and not op.mask_img.isNull():
            m_src = (
                op.mask_img
                if op.mask_img.size() == image_size
                else op.mask_img.scaled(image_size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
            ).convertToFormat(QtGui.QImage.Format_RGB32)
            m_dil = _dilate_mask_qt(m_src, margin) if margin > 0 else m_src
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
            painter.drawImage(0, 0, m_dil)
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
            has_region = True
        elif op.sel_box is not None and not op.sel_box.isEmpty():
            _draw_box_expanded(op.sel_box, float(margin))

        if op.kind == "move" and op.target_box is not None and not op.target_box.isEmpty():
            # Allow extra margin around destination for cast shadows & ambient occlusion
            _draw_box_expanded(op.target_box, float(margin) * 1.5, rotate_deg=int(op.rotate_deg or 0))

    painter.end()
    if not has_region:
        return None
    return canvas.convertToFormat(QtGui.QImage.Format_Grayscale8)


def _describe_move_transforms(
    scale_x: float,
    scale_y: float,
    flip_h: bool,
    rotate_deg: int,
) -> List[str]:
    clauses: List[str] = []
    if abs(scale_x - 1.0) > 0.05 or abs(scale_y - 1.0) > 0.05:
        sx_pct = round(scale_x * 100)
        sy_pct = round(scale_y * 100)
        if abs(sx_pct - sy_pct) <= 4:
            clauses.append(f"resize/scale the object to ~{sx_pct}% to fill the dashed cyan target box")
        else:
            clauses.append(f"resize/scale the object to ~{sx_pct}% width by ~{sy_pct}% height to fill the dashed cyan target box")
    if flip_h:
        clauses.append("mirror/flip the object horizontally (left-to-right)")
    if rotate_deg != 0:
        direction = "clockwise" if rotate_deg > 0 else "counter-clockwise"
        clauses.append(f"rotate the object {direction} by {abs(rotate_deg)} degrees")
    return clauses


def build_move_prompt(
    extra_notes: str = "",
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    flip_h: bool = False,
    rotate_deg: int = 0,
    moved: bool = True,
) -> str:
    """Build Nano Banana 3 dual-image Select & Move / Transform prompt."""
    xforms = _describe_move_transforms(scale_x, scale_y, flip_h, rotate_deg)
    has_scale = abs(scale_x - 1.0) > 0.05 or abs(scale_y - 1.0) > 0.05
    scale_phrase = "materials, and perspective" if has_scale else "scale, and perspective"
    xform_text = (" Also " + ", and ".join(xforms) + ".") if xforms else ""
    if moved:
        base = (
            "Image 1 is the clean original scene. Image 2 has a solid red box marking the object to move, "
            "a cyan arrow showing the movement vector, and a dashed cyan box marking the destination position. "
            f"Move ONLY the object inside the red box from Image 1 to the dashed cyan box position, keeping its "
            f"exact geometry, {scale_phrase}.{xform_text} Cleanly inpaint the vacated area behind it to match "
            "surrounding surfaces, and cast realistic contact shadows and reflections at the new location. "
            "Do NOT include the red box, cyan box, arrow, or labels, and keep the rest of the scene completely unchanged."
        )
    else:
        base = (
            "Image 1 is the clean original scene. Image 2 has a solid red box and dashed cyan target box marking "
            f"the object to transform in place.{xform_text} Keep the object's materials and lighting consistent with the room, "
            "cleanly inpaint any exposed background around it, and cast natural contact shadows. "
            "Do NOT include any boxes, arrows, or labels, and keep the rest of the scene completely unchanged."
        )
    notes = (extra_notes or "").strip()
    return f"{base}\n\nAdditional notes: {notes}" if notes else base


def build_multi_edit_prompt(
    ops: List[PendingEditOp],
    global_notes: str = "",
) -> str:
    """Build one combined Nano Banana 3 prompt executing all queued edits together."""
    if not ops:
        raise ValueError("No queued edits to build a multi-edit prompt.")
    lines: List[str] = []
    has_composite_preview = False
    for op in ops:
        obj_phrase = (
            f"all {op.object_count} selected objects"
            if op.object_count > 1
            else "the object"
        )
        if op.kind == "move":
            if op.cutout_pix is not None and not op.cutout_pix.isNull():
                has_composite_preview = True
            moved = True
            if op.sel_box is not None and op.target_box is not None:
                dx = abs(op.target_box.center().x() - op.sel_box.center().x())
                dy = abs(op.target_box.center().y() - op.sel_box.center().y())
                moved = dx >= 4.0 or dy >= 4.0
            xforms = _describe_move_transforms(op.scale_x, op.scale_y, op.flip_h, op.rotate_deg)
            xform_part = ("; " + ", and ".join(xforms)) if xforms else ""
            note_part = f" ({op.note.strip()})" if op.note.strip() else ""
            group_hint = " together as a cohesive group, preserving their relative spacing" if op.object_count > 1 else ""
            if moved:
                lines.append(
                    f"#{op.op_id} MOVE: Move {obj_phrase} marked '#{op.op_id} FROM' (red box) to the "
                    f"'#{op.op_id} TO' (dashed cyan box) position{group_hint}{xform_part}{note_part}; "
                    "cleanly inpaint the vacated area and cast natural contact shadows."
                )
            else:
                lines.append(
                    f"#{op.op_id} TRANSFORM: Transform {obj_phrase} marked '#{op.op_id} TO' in place"
                    f"{group_hint}{xform_part}{note_part}; cleanly inpaint any exposed edges."
                )
        elif op.kind == "remove":
            note_part = f" ({op.note.strip()})" if op.note.strip() else ""
            if op.sel_box is not None:
                lines.append(
                    f"#{op.op_id} REMOVE: Completely remove {obj_phrase} marked '#{op.op_id} REMOVE' (red box/X){note_part} "
                    "and seamlessly inpaint the floor, walls, and shadows behind it."
                )
            else:
                lines.append(
                    f"#{op.op_id} REMOVE: Cleanly remove {op.note.strip() or obj_phrase} and seamlessly inpaint behind it."
                )
        elif op.kind == "recolor":
            hx = (op.color_hex or "#C46D4E").strip()
            mat = f" ({op.note.strip()})" if op.note.strip() else ""
            if op.sel_box is not None:
                lines.append(
                    f"#{op.op_id} RECOLOR: Recolor and refinish ONLY {obj_phrase} marked '#{op.op_id} RECOLOR' (amber box) "
                    f"to {hx}{mat}, preserving exact shape, texture grain, reflections, and shadows."
                )
            else:
                lines.append(
                    f"#{op.op_id} RECOLOR: Recolor the target subject to {hx}{mat}, preserving geometry and lighting."
                )
        elif op.kind == "replace":
            desc = (op.note or "").strip() or "the requested replacement object"
            if op.sel_box is not None:
                lines.append(
                    f"#{op.op_id} PROMPT: Inside the region marked '#{op.op_id} PROMPT' (violet box), "
                    f"replace any existing object or seamlessly add: {desc}, matching the scene's perspective, "
                    "scale, lighting, and contact shadows."
                )
            else:
                lines.append(
                    f"#{op.op_id} PROMPT: Apply: {desc}, matching perspective and lighting."
                )

    composite_note = (
        "Image 2 also composites a rough visual preview of the moved/transformed object(s) at their exact destination, "
        "scale, flip, and rotation — render them photorealistically at that exact placement with accurate lighting, "
        "reflections, and contact shadows, and cleanly inpaint the vacated red areas. "
        if has_composite_preview
        else ""
    )
    header = (
        "Image 1 is the clean original architectural scene. Image 2 is a numbered visual edit guide "
        "showing all requested edits (#1, #2, ...) with colored boxes, arrows, X marks, and labels. "
        f"{composite_note}"
        "Apply ALL of the following edits together in a single coherent photorealistic pass:\n"
    )
    footer = (
        "\n\nIMPORTANT: Make sure EVERY numbered edit listed above is visibly executed in the final output image. "
        "Preserve all unedited areas, architectural geometry, camera perspective, and lighting identically. "
        "Do NOT draw any boxes, arrows, X marks, masks, or '#N' text labels in the final output image."
    )
    prompt = header + "\n".join(lines) + footer
    g_notes = (global_notes or "").strip()
    if g_notes and not any((op.note or "").strip() == g_notes for op in ops):
        prompt += f"\n\nAdditional scene notes: {g_notes}"
    return prompt


def build_remove_prompt(*, has_mask: bool, has_box: bool, extra_notes: str = "") -> str:
    """Build Nano Banana 3 object removal / clean inpainting prompt."""
    notes = (extra_notes or "").strip()
    if has_mask:
        base = (
            "Remove the object(s) inside the white region of the mask cleanly and seamlessly inpaint "
            "the area behind them so floor, walls, shadows, and textures continue naturally. "
            "Preserve all unmasked regions, geometry, and lighting identically."
        )
    elif has_box:
        base = (
            "Image 1 is the clean original scene. Image 2 has a solid red box marking the object to remove. "
            "Remove ONLY the object inside the red box from Image 1 and seamlessly inpaint the background, "
            "floor, and shadows behind it. Do NOT include the red box and keep everything outside it unchanged."
        )
    else:
        target = notes if notes else "the unwanted foreground clutter/object"
        base = (
            f"Cleanly remove {target} from this architectural image and seamlessly inpaint the surfaces "
            "and lighting behind it while keeping all remaining geometry, furniture, and perspective intact."
        )
        return base
    return f"{base}\n\nAdditional notes: {notes}" if notes else base


def build_recolor_prompt(
    color_hex: str, *, has_mask: bool, has_box: bool, extra_notes: str = ""
) -> str:
    """Build Nano Banana 3 material/object recolor prompt."""
    clean_hex = (color_hex or "#C46D4E").strip()
    notes = (extra_notes or "").strip()
    mat_hint = f" ({notes})" if notes else ""
    if has_mask:
        return (
            f"Recolor and refinish ONLY the subject inside the white region of the mask to color {clean_hex}{mat_hint}. "
            "Preserve exact geometry, texture grain, surface reflections, folds, highlights, and shadows. "
            "Keep all unmasked areas completely unchanged."
        )
    if has_box:
        return (
            "Image 1 is the clean original scene. Image 2 has a solid red box marking the target object. "
            f"Recolor and refinish ONLY the object indicated by the red box in Image 1 to color {clean_hex}{mat_hint}, "
            "preserving its exact shape, texture detail, highlights, and natural shadows. "
            "Do NOT include the red box and keep the rest of the scene completely unchanged."
        )
    return (
        f"Recolor the specified surface/object to {clean_hex}{mat_hint}, preserving exact geometry, "
        "surface texture, lighting, and natural reflections."
    )


def build_replace_prompt(replacement_text: str, *, has_mask: bool, has_box: bool) -> str:
    """Build Nano Banana 3 targeted object replacement prompt."""
    desc = (replacement_text or "").strip()
    if not desc:
        raise ValueError("Enter what you want to replace the selected object with in the Prompt box.")
    if has_mask:
        return (
            f"Replace ONLY the object inside the white region of the mask with: {desc}. "
            "Match the scene's exact camera perspective, scale, architectural lighting, bounce light, "
            "and contact shadows. Keep all unmasked regions completely unchanged."
        )
    if has_box:
        return (
            "Image 1 is the clean original scene. Image 2 has a solid red box marking the object to replace. "
            f"Replace ONLY the object inside the red box in Image 1 with: {desc}. "
            "Match the room's exact perspective, scale, lighting, and contact shadows. "
            "Do NOT include the red box and keep everything else completely unchanged."
        )
    return (
        f"Modify this scene according to: {desc}. Preserve exact room geometry, camera perspective, "
        "and natural architectural lighting."
    )


def build_cutout_prompt(*, has_mask: bool, has_box: bool, target_text: str = "") -> str:
    """Build Nano Banana 3 transparent object segmentation prompt."""
    desc = (target_text or "").strip()
    if has_box:
        return (
            "Image 1 is the clean original image. Image 2 has a solid red box around one specific object. "
            "Segment and extract ONLY the object indicated by the red box from Image 1 onto a transparent "
            "RGBA background, keeping its original canvas position, scale, lighting, and crisp edge detail. "
            "Do NOT include the red box, background, or any neighboring objects."
        )
    if has_mask:
        return (
            "Segment and extract ONLY the subject inside the white region of the mask onto a transparent "
            "RGBA background, keeping the object at its exact original canvas position, scale, lighting, and "
            "fine edge detail. Remove all background, cast shadows, and unmasked objects."
        )
    subject = desc if desc else "the main foreground furniture/subject"
    return (
        f"Segment and extract ONLY {subject} onto a transparent RGBA background, keeping the object at its "
        "original canvas position, scale, lighting, and crisp edge detail. Remove all background and other objects."
    )


def build_layer_decompose_prompt(layer_descriptions: List[str]) -> str:
    """Build Nano Banana 3 full-canvas registered layer decomposition prompt (3 to 6 layers)."""
    cleaned = [d.strip() for d in layer_descriptions if d and d.strip()]
    if len(cleaned) < 2:
        raise ValueError("Provide at least 2 layer descriptions for Layer Decomposition.")
    items = []
    for idx, desc in enumerate(cleaned, start=1):
        if idx == 1:
            items.append(f"({idx}) {desc}")
        else:
            items.append(
                f"({idx}) {desc} isolated at its exact original position and size on a transparent background"
            )
    return (
        f"Decompose this image into {len(cleaned)} separate full-canvas registered layers, "
        "keeping every element at its EXACT original pixel coordinates and scale "
        "(do not re-center, enlarge, or crop any layer): "
        + ", ".join(items)
        + "."
    )


def build_dense_map_prompt(map_kind: str) -> str:
    """Return official Nano Banana 3 promptable dense visual perception prompts."""
    kind = (map_kind or "").strip().lower()
    if kind == "depth":
        return (
            "Produce a metric depth map of this image using a continuous rainbow gradient: "
            "black at 0m, dark red at 0.38m, red at 0.80m, orange at 1.28m, yellow at 1.83m, "
            "yellow-green at 2.47m, green at 3.23m, aquamarine at 4.14m, cyan at 5.28m, "
            "sky blue at 6.73m, blue at 8.71m, violet at 11.6m, magenta at 16.5m, pink at 27.4m, "
            "pale pink at 50m, and white at infinity. Blend depth smoothly without original colors, "
            "textures, or shadows. For transparent surfaces like glass, ignore them and predict the "
            "depth of the scene behind them."
        )
    if kind == "normals":
        return (
            "Generate a camera-space 3D surface normal map aligned 1:1 with every pixel of this image "
            "(+x right, +y up, +z toward viewer; R = (1 - nx)/2 * 255, G = (1 + ny)/2 * 255, "
            "B = (1 + nz)/2 * 255): camera-facing (+Z) is light blue (128, 128, 255), "
            "left-facing (-X) is pinkish red (255, 128, 128), right-facing (+X) is teal (0, 128, 128), "
            "upward-facing (+Y) is light green (128, 255, 128), downward-facing (-Y) is purple (128, 0, 128), "
            "blending smoothly across curves while stripping away all lighting, shadows, and textures."
        )
    if kind == "instances":
        return (
            "Segment each distinct object and furniture piece in this scene in a distinct flat solid color; "
            "the background walls/floor will be solid black. No gradients, no borders, just crisp solid colors."
        )
    raise ValueError(f"Unsupported dense map kind: {map_kind!r}")


class LayerDecomposeDialog(QtWidgets.QDialog):
    """Configure 3 to 6 full-canvas layers for Nano Banana 3 Layer Decomposition."""

    def __init__(
        self,
        default_resolution: str = "2K",
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nano Banana 3 — Split into Editable Layers")
        fit_dialog_to_screen(self, 520, 380)

        layout = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "Splits the image into registered full-canvas PNG layers in one Nano Banana 3 call.\n"
            "Layer 1 is the clean inpainted background; Layers 2–N are transparent RGBA cutouts."
        )
        info.setWordWrap(True)
        info.setStyleSheet(scale_qss("color: #d4d4d8; padding: 6px 8px; background: #27272a; border-radius: 4px;"))
        layout.addWidget(info)

        top_row = QtWidgets.QHBoxLayout()
        top_row.addWidget(QtWidgets.QLabel("Layers:"))
        self.count_spin = QtWidgets.QSpinBox()
        self.count_spin.setRange(3, 6)
        self.count_spin.setValue(4)
        self.count_spin.valueChanged.connect(self._on_count_changed)
        top_row.addWidget(self.count_spin)

        top_row.addSpacing(12)
        top_row.addWidget(QtWidgets.QLabel("Resolution:"))
        self.res_combo = QtWidgets.QComboBox()
        self.res_combo.addItems(["1K", "2K", "4K"])
        self.res_combo.setCurrentText(
            default_resolution if default_resolution in ("1K", "2K", "4K") else "2K"
        )
        self.res_combo.currentTextChanged.connect(self._update_cost)
        top_row.addWidget(self.res_combo)
        top_row.addStretch(1)
        layout.addLayout(top_row)

        self._edits: List[QtWidgets.QLineEdit] = []
        self._rows: List[QtWidgets.QWidget] = []
        form_widget = QtWidgets.QWidget()
        form_layout = QtWidgets.QVBoxLayout(form_widget)
        form_layout.setContentsMargins(0, 4, 0, 4)
        form_layout.setSpacing(6)

        extras = [
            "Wall art, curtains, or window framing",
            "Rug, floor decor, or foreground accessories",
        ]
        defaults = list(DEFAULT_ARCHVIZ_LAYERS) + extras
        for i in range(6):
            row_w = QtWidgets.QWidget()
            r_lay = QtWidgets.QHBoxLayout(row_w)
            r_lay.setContentsMargins(0, 0, 0, 0)
            lbl = QtWidgets.QLabel(f"Layer {i + 1}:")
            lbl.setFixedWidth(dp(56))
            edit = QtWidgets.QLineEdit(defaults[i])
            r_lay.addWidget(lbl)
            r_lay.addWidget(edit, 1)
            form_layout.addWidget(row_w)
            self._edits.append(edit)
            self._rows.append(row_w)

        layout.addWidget(form_widget, 1)

        self.cost_label = QtWidgets.QLabel("")
        layout.addWidget(self.cost_label)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        start_btn = QtWidgets.QPushButton("Split Layers")
        start_btn.setDefault(True)
        start_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(start_btn)
        layout.addLayout(btn_row)

        self._on_count_changed(self.count_spin.value())

    def _on_count_changed(self, count: int) -> None:
        for i, row_w in enumerate(self._rows):
            row_w.setVisible(i < count)
        self._update_cost()

    def _update_cost(self) -> None:
        n = int(self.count_spin.value())
        res = self.res_combo.currentText()
        est = estimate_cost_usd("gemini-nano-banana-3", res, n)
        self.cost_label.setText(f"Est. ~${est:.2f} ({n} output layers @ {res}, Nano Banana 3)")

    def selected_spec(self) -> Tuple[List[str], str]:
        """Return (layer_descriptions, resolution)."""
        n = int(self.count_spin.value())
        descs = [self._edits[i].text().strip() or f"Layer {i + 1}" for i in range(n)]
        return descs, self.res_combo.currentText()


class SegmentMapIndex:
    """Fast hover & click-to-select index over a Nano Banana 3 Instance Segmentation map."""

    def __init__(self, seg_img: QtGui.QImage, source_img: QtGui.QImage) -> None:
        if seg_img.isNull() or source_img.isNull():
            raise ValueError("Segmentation and source images must be non-null.")
        self.source_size = source_img.size()
        self._source_rgb = source_img.convertToFormat(QtGui.QImage.Format_RGBA8888_Premultiplied)
        self._full_seg = (
            seg_img
            if seg_img.size() == self.source_size
            else seg_img.scaled(self.source_size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        ).convertToFormat(QtGui.QImage.Format_RGB888)

        w, h = self.source_size.width(), self.source_size.height()
        if max(w, h) > 512:
            self._hover_seg = self._full_seg.scaled(
                512, 512, Qt.KeepAspectRatio, Qt.FastTransformation
            ).convertToFormat(QtGui.QImage.Format_RGB888)
        else:
            self._hover_seg = self._full_seg
        self._hover_cache: Dict[Tuple[int, int, int], QtGui.QImage] = {}

    @staticmethod
    def quantize_key(rgb: Tuple[int, int, int]) -> Tuple[int, int, int]:
        return (rgb[0] // 16, rgb[1] // 16, rgb[2] // 16)

    def pick_color_at(self, x: float, y: float) -> Optional[Tuple[int, int, int]]:
        w, h = self.source_size.width(), self.source_size.height()
        if w <= 0 or h <= 0:
            return None
        ix = max(0, min(w - 1, int(x)))
        iy = max(0, min(h - 1, int(y)))
        c = self._full_seg.pixelColor(ix, iy)
        r, g, b = c.red(), c.green(), c.blue()
        if max(r, g, b) <= 22:
            return None
        return (r, g, b)

    def _match_mask_array(
        self, img: QtGui.QImage, rgb: Tuple[int, int, int], tolerance: int
    ) -> "np.ndarray":
        w, h = img.width(), img.height()
        stride = img.bytesPerLine()
        arr = (
            np.frombuffer(qimage_readonly_view(img), dtype=np.uint8)
            .reshape((h, stride))[:, : w * 3]
            .reshape((h, w, 3))
            .astype(np.int16)
        )
        r0, g0, b0 = int(rgb[0]), int(rgb[1]), int(rgb[2])
        dist = np.abs(arr[:, :, 0] - r0) + np.abs(arr[:, :, 1] - g0) + np.abs(arr[:, :, 2] - b0)
        non_bg = np.max(arr, axis=2) > 22
        return (dist <= tolerance) & non_bg

    def build_hover_overlay(
        self,
        rgb: Tuple[int, int, int],
        tolerance: int = 42,
        tint_rgba: Tuple[int, int, int, int] = (0, 210, 255, 95),
    ) -> QtGui.QImage:
        key = (rgb[0] // 16, rgb[1] // 16, rgb[2] // 16, int(tint_rgba[0]))
        if key[:3] in self._hover_cache and tint_rgba[0] == 0:
            return self._hover_cache[key[:3]]

        hw, hh = self._hover_seg.width(), self._hover_seg.height()
        if _HAS_NUMPY:
            hit = self._match_mask_array(self._hover_seg, rgb, tolerance)
            out = np.zeros((hh, hw, 4), dtype=np.uint8)
            out[hit] = np.array(tint_rgba, dtype=np.uint8)
            out_c = np.ascontiguousarray(out)
            overlay = QtGui.QImage(out_c.data, hw, hh, hw * 4, QtGui.QImage.Format_RGBA8888).copy()
        else:
            overlay = QtGui.QImage(hw, hh, QtGui.QImage.Format_RGBA8888)
            overlay.fill(QtGui.QColor(0, 0, 0, 0))
            r0, g0, b0 = rgb
            tint = QtGui.QColor(*tint_rgba)
            for yy in range(hh):
                for xx in range(hw):
                    c = self._hover_seg.pixelColor(xx, yy)
                    if max(c.red(), c.green(), c.blue()) > 22 and (
                        abs(c.red() - r0) + abs(c.green() - g0) + abs(c.blue() - b0) <= tolerance
                    ):
                        overlay.setPixelColor(xx, yy, tint)

        if tint_rgba[0] == 0:
            if len(self._hover_cache) >= 24:
                self._hover_cache.clear()
            self._hover_cache[key[:3]] = overlay
        return overlay

    def extract_segments(
        self,
        rgbs: List[Tuple[int, int, int]],
        tolerance: int = 42,
        tint_rgba: Tuple[int, int, int, int] = (255, 56, 56, 85),
    ) -> Optional[Tuple[QtGui.QImage, QtCore.QRectF, QtGui.QImage, QtGui.QImage]]:
        """Extract union (mask_gray8, bbox_rectf, cutout_rgba8888, hover_res_tint_rgba8888) for multiple segments."""
        if not rgbs:
            return None
        w, h = self._full_seg.width(), self._full_seg.height()
        hw, hh = self._hover_seg.width(), self._hover_seg.height()

        if _HAS_NUMPY:
            hit = np.zeros((h, w), dtype=bool)
            hover_hit = np.zeros((hh, hw), dtype=bool)
            for rgb in rgbs:
                hit |= self._match_mask_array(self._full_seg, rgb, tolerance)
                hover_hit |= self._match_mask_array(self._hover_seg, rgb, tolerance)
            if int(np.count_nonzero(hit)) < 16:
                return None
            ys, xs = np.where(hit)
            x0, x1 = int(xs.min()), int(xs.max())
            y0, y1 = int(ys.min()), int(ys.max())
            mask_u8 = np.where(hit, np.uint8(255), np.uint8(0))
            mask_c = np.ascontiguousarray(mask_u8)
            mask_img = QtGui.QImage(mask_c.data, w, h, w, QtGui.QImage.Format_Grayscale8).copy()

            t_out = np.zeros((hh, hw, 4), dtype=np.uint8)
            t_out[hover_hit] = np.array(tint_rgba, dtype=np.uint8)
            t_c = np.ascontiguousarray(t_out)
            tint_img = QtGui.QImage(t_c.data, hw, hh, hw * 4, QtGui.QImage.Format_RGBA8888).copy()
        else:
            mask_img = QtGui.QImage(w, h, QtGui.QImage.Format_Grayscale8)
            mask_img.fill(0)
            x0, y0, x1, y1 = w, h, -1, -1
            cnt = 0
            for yy in range(h):
                for xx in range(w):
                    c = self._full_seg.pixelColor(xx, yy)
                    if max(c.red(), c.green(), c.blue()) > 22 and any(
                        abs(c.red() - r0) + abs(c.green() - g0) + abs(c.blue() - b0) <= tolerance
                        for r0, g0, b0 in rgbs
                    ):
                        mask_img.setPixelColor(xx, yy, QtGui.QColor(255, 255, 255))
                        cnt += 1
                        x0 = min(x0, xx)
                        y0 = min(y0, yy)
                        x1 = max(x1, xx)
                        y1 = max(y1, yy)
            if cnt < 16 or x1 < x0 or y1 < y0:
                return None
            tint_img = QtGui.QImage(hw, hh, QtGui.QImage.Format_RGBA8888)
            tint_img.fill(QtGui.QColor(0, 0, 0, 0))
            tc = QtGui.QColor(*tint_rgba)
            for yy in range(hh):
                for xx in range(hw):
                    c = self._hover_seg.pixelColor(xx, yy)
                    if max(c.red(), c.green(), c.blue()) > 22 and any(
                        abs(c.red() - r0) + abs(c.green() - g0) + abs(c.blue() - b0) <= tolerance
                        for r0, g0, b0 in rgbs
                    ):
                        tint_img.setPixelColor(xx, yy, tc)

        bbox = QtCore.QRectF(float(x0), float(y0), float(x1 - x0 + 1), float(y1 - y0 + 1))
        box_i = QtCore.QRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        cutout = self._source_rgb.copy(box_i)
        mask_crop = mask_img.copy(box_i)
        p = QtGui.QPainter(cutout)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, grayscale_to_alpha8(mask_crop))
        p.end()
        return mask_img, bbox, cutout.convertToFormat(QtGui.QImage.Format_RGBA8888), tint_img

    def extract_segment(
        self, x: float, y: float, tolerance: int = 42
    ) -> Optional[Tuple[QtGui.QImage, QtCore.QRectF, QtGui.QImage]]:
        """Extract (full_binary_mask_gray8, tight_bbox_rectf, cropped_rgba_cutout) at (x, y)."""
        rgb = self.pick_color_at(x, y)
        if rgb is None:
            return None
        res = self.extract_segments([rgb], tolerance=tolerance)
        if res is None:
            return None
        mask_img, bbox, cutout_rgba, _tint = res
        return mask_img, bbox, cutout_rgba
