"""Interactive 60fps zoom/pan/A|B split & direct-C++ mask-painting preview canvas."""

from __future__ import annotations

from typing import Optional, Tuple
import os
import zlib

from .dpi import dp
from .mask_tools import (
    _build_red_overlay,
    compute_feather_px_from_bbox,
    compute_mask_bbox,
    crop_rect_from_bbox,
)
from .qt_compat import (
    Qt,
    QtCore,
    QtGui,
    QtWidgets,
    event_pos_f,
    font_text_width,
    qimage_readonly_view,
)

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    np = None  # type: ignore
    _HAS_NUMPY = False


def _build_checkerboard_brush(square_size: int = 10) -> QtGui.QBrush:
    """Create a dark-gray checkerboard QBrush for transparent image regions."""
    pix = QtGui.QPixmap(square_size * 2, square_size * 2)
    pix.fill(QtGui.QColor("#1a1a1c"))
    p = QtGui.QPainter(pix)
    light = QtGui.QColor("#222225")
    p.fillRect(0, 0, square_size, square_size, light)
    p.fillRect(square_size, square_size, square_size, square_size, light)
    p.end()
    return QtGui.QBrush(pix)


class PreviewCanvas(QtWidgets.QWidget):
    """Zoomable, pannable image viewer with custom A|B slots, QPixmap caching, and mask painting."""

    mask_changed = QtCore.Signal()
    edit_selection_changed = QtCore.Signal()
    auto_commit_move_requested = QtCore.Signal()
    queued_edit_activated = QtCore.Signal(int)
    override_cleared = QtCore.Signal()
    zoom_changed = QtCore.Signal(float)
    brush_radius_changed = QtCore.Signal(int)
    image_file_dropped = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._drag_hover_active: bool = False
        self.setMinimumSize(dp(320), dp(240))
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )

        self._input_img: Optional[QtGui.QImage] = None
        self._input_pix: Optional[QtGui.QPixmap] = None
        self._result_img: Optional[QtGui.QImage] = None
        self._result_pix: Optional[QtGui.QPixmap] = None
        self._compare_a_img: Optional[QtGui.QImage] = None
        self._compare_a_pix: Optional[QtGui.QPixmap] = None
        self._compare_b_img: Optional[QtGui.QImage] = None
        self._compare_b_pix: Optional[QtGui.QPixmap] = None
        self._label_a: str = "Input"
        self._label_b: str = "Result"

        self._override_img: Optional[QtGui.QImage] = None
        self._override_pix: Optional[QtGui.QPixmap] = None
        self._override_label: str = ""

        self._mode: str = "input"  # "input" | "result" | "ab" | "ghost" | "diff"
        self._diff_pix: Optional[QtGui.QPixmap] = None

        self._zoom: float = 1.0
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._fit_pending: bool = True
        self._zooming_active: bool = False
        self._zoom_settle_timer = QtCore.QTimer(self)
        self._zoom_settle_timer.setSingleShot(True)
        self._zoom_settle_timer.setInterval(120)
        self._zoom_settle_timer.timeout.connect(self._on_zoom_settled)

        self._split_pos: float = 0.5
        self._dragging_split: bool = False
        self._panning: bool = False
        self._last_mouse_pos: QtCore.QPointF = QtCore.QPointF()

        # Mask painting state
        self._mask_img: Optional[QtGui.QImage] = None
        self._mask_overlay: Optional[QtGui.QImage] = None
        self._mask_overlay_pix: Optional[QtGui.QPixmap] = None
        self._mask_has_content: bool = False
        self._mask_paint_enabled: bool = False
        self._show_mask_overlay: bool = True
        self._mask_eraser: bool = False
        self._brush_radius: int = 36
        self._painting_mask: bool = False
        self._active_erase_stroke: bool = False
        self._last_mask_pt: Optional[QtCore.QPointF] = None
        self._hover_pos: Optional[QtCore.QPointF] = None
        self._prev_hover_pos: Optional[QtCore.QPointF] = None
        self._cached_mask_bbox: Optional[Tuple[int, int, int, int]] = None
        self._cached_crop_rect: Optional[QtCore.QRect] = None
        self._locked_crop_rect: Optional[QtCore.QRect] = None
        self._crop_feather_px: int = 8
        self._crop_feather_pct: Optional[float] = 5.0
        self._crop_pad_ratio: float = 0.35
        self._mask_undo_stack: list[Optional[Tuple[int, int, int, bytes]]] = []
        self._mask_redo_stack: list[Optional[Tuple[int, int, int, bytes]]] = []

        # Interactive Nano Banana 3 Box Select / Select & Move / Segment Click state
        self._edit_mode: str = "none"  # "none" | "box" | "move" | "segment"
        self._sel_box: Optional[QtCore.QRectF] = None
        self._move_target_box: Optional[QtCore.QRectF] = None
        self._move_flip_h: bool = False
        self._move_rotate_deg: int = 0
        self._dragging_sel_box: bool = False
        self._dragging_move_target: bool = False
        self._resizing_handle: Optional[str] = None
        self._resizing_box_kind: str = ""
        self._resize_start_rect: Optional[QtCore.QRectF] = None
        self._drag_origin_img: Optional[QtCore.QPointF] = None
        self._move_grab_offset: QtCore.QPointF = QtCore.QPointF()

        # Google Flow-style instance segmentation hover & click-to-drag state
        self._segment_index = None
        self._hover_seg_key: Optional[Tuple[int, int, int]] = None
        self._hover_seg_pix: Optional[QtGui.QPixmap] = None
        self._selected_seg_mask: Optional[QtGui.QImage] = None
        self._selected_seg_tint_pix: Optional[QtGui.QPixmap] = None
        self._selected_seg_cutout_pix: Optional[QtGui.QPixmap] = None
        self._selected_seg_colors: list[Tuple[int, int, int]] = []
        self._queued_edits: list = []
        self._queued_edits_visible: bool = True
        self._queued_edits_mode: Optional[str] = None
        self._queued_edits_source_size: Optional[QtCore.QSize] = None
        self._highlighted_edit_op_id: Optional[int] = None
        self._queued_pill_rects: list[Tuple[int, QtCore.QRectF]] = []

        self._checker_brush = _build_checkerboard_brush(10)

    def _on_zoom_settled(self) -> None:
        self._zooming_active = False
        self.update()

    # ------------------------------------------------------------------ Interactive Edit Selection
    def set_mask_paint_enabled(self, enabled: bool) -> None:
        """Backward-compatible alias for set_mask_paint_mode."""
        self.set_mask_paint_mode(enabled, eraser=self._mask_eraser)

    def set_edit_mode(self, mode: str) -> None:
        clean = mode if mode in ("none", "box", "move", "segment") else "none"
        if self._edit_mode != clean:
            self._edit_mode = clean
            if clean in ("box", "move", "segment"):
                self._mask_paint_enabled = False
            if clean != "segment":
                self._hover_seg_key = None
                self._hover_seg_pix = None
            self._dragging_sel_box = False
            self._dragging_move_target = False
            self._resizing_handle = None
            self._resize_start_rect = None
            self.update()

    def get_edit_mode(self) -> str:
        return self._edit_mode

    def get_selection_box(self) -> Optional[QtCore.QRectF]:
        if self._sel_box is None or self._sel_box.isEmpty():
            return None
        return QtCore.QRectF(self._sel_box)

    def get_move_target_box(self) -> Optional[QtCore.QRectF]:
        if self._move_target_box is None or self._move_target_box.isEmpty():
            return None
        return QtCore.QRectF(self._move_target_box)

    def has_edit_selection(self) -> bool:
        return self._sel_box is not None and not self._sel_box.isEmpty()

    def has_move_target(self) -> bool:
        return self._move_target_box is not None and not self._move_target_box.isEmpty()

    def has_segment_map(self) -> bool:
        return self._segment_index is not None

    def has_segment_selection(self) -> bool:
        return self._selected_seg_mask is not None and not self._selected_seg_mask.isNull()

    def get_segment_mask(self) -> Optional[QtGui.QImage]:
        return self._selected_seg_mask

    def set_segment_map(
        self, seg_img: Optional[QtGui.QImage], source_img: Optional[QtGui.QImage]
    ) -> None:
        if seg_img is None or seg_img.isNull() or source_img is None or source_img.isNull():
            self.clear_segment_map()
            return
        from .edit_tools import SegmentMapIndex

        self._segment_index = SegmentMapIndex(seg_img, source_img)
        self._hover_seg_key = None
        self._hover_seg_pix = None
        self.clear_edit_selection()

    def set_queued_edits(
        self,
        ops: list,
        *,
        target_mode: Optional[str] = None,
        source_size: Optional[QtCore.QSize] = None,
    ) -> None:
        self._queued_edits = list(ops) if ops else []
        if not self._queued_edits:
            self._queued_pill_rects = []
            self._highlighted_edit_op_id = None
            self._queued_edits_mode = None
            self._queued_edits_source_size = None
        else:
            if target_mode in ("input", "result"):
                self._queued_edits_mode = target_mode
            if source_size is not None and not source_size.isEmpty():
                self._queued_edits_source_size = QtCore.QSize(source_size)
        self.update()

    def set_queued_edits_visible(self, visible: bool) -> None:
        self._queued_edits_visible = bool(visible)
        if not self._queued_edits_visible:
            self._queued_pill_rects = []
        self.update()

    def are_queued_edits_visible(self) -> bool:
        return self._queued_edits_visible

    def _should_show_queued_edits(self) -> bool:
        if not self._queued_edits or not self._queued_edits_visible:
            return False
        if self._queued_edits_mode in ("input", "result") and self._mode != self._queued_edits_mode:
            return False
        return True

    def set_highlighted_edit_op(self, op_id: Optional[int]) -> None:
        self._highlighted_edit_op_id = op_id
        self.update()

    def get_queued_edits(self) -> list:
        return list(self._queued_edits)

    def _hit_test_queued_pill(self, pos: QtCore.QPointF) -> Optional[int]:
        for op_id, r in reversed(self._queued_pill_rects):
            if r.contains(pos):
                return op_id
        return None

    def _hit_test_queued_box(self, img_pt: Optional[QtCore.QPointF]) -> Optional[int]:
        if img_pt is None or not self._queued_edits:
            return None
        matches: list[Tuple[float, int]] = []
        for op in self._queued_edits:
            op_id = int(getattr(op, "op_id", 0) or 0)
            for b in (getattr(op, "target_box", None), getattr(op, "sel_box", None)):
                if b is not None and not b.isEmpty() and b.contains(img_pt):
                    matches.append((b.width() * b.height(), op_id))
                    break
        if not matches:
            return None
        matches.sort(key=lambda t: t[0])
        return matches[0][1]

    def clear_segment_map(self) -> None:
        self._segment_index = None
        self._hover_seg_key = None
        self._hover_seg_pix = None
        self.clear_edit_selection()

    def get_selected_object_count(self) -> int:
        if self._selected_seg_colors:
            return len(self._selected_seg_colors)
        return 1 if self.has_edit_selection() else 0

    def select_segment_at(
        self, img_x: float, img_y: float, *, toggle_multi: bool = False
    ) -> bool:
        if self._segment_index is None:
            return False
        rgb = self._segment_index.pick_color_at(img_x, img_y)
        if rgb is None:
            return False
        if toggle_multi:
            qkey = self._segment_index.quantize_key(rgb)
            existing_idx = next(
                (
                    i
                    for i, c in enumerate(self._selected_seg_colors)
                    if self._segment_index.quantize_key(c) == qkey
                ),
                -1,
            )
            if existing_idx >= 0:
                self._selected_seg_colors.pop(existing_idx)
            else:
                self._selected_seg_colors.append(rgb)
            if not self._selected_seg_colors:
                self.clear_edit_selection()
                return False
        else:
            self._selected_seg_colors = [rgb]

        extracted = self._segment_index.extract_segments(self._selected_seg_colors)
        if extracted is None:
            return False
        mask_img, bbox, cutout_img, tint_img = extracted
        self._selected_seg_mask = mask_img
        self._selected_seg_tint_pix = QtGui.QPixmap.fromImage(tint_img)
        self._selected_seg_cutout_pix = QtGui.QPixmap.fromImage(cutout_img)
        self._sel_box = QtCore.QRectF(bbox)
        self._move_target_box = None
        self._move_flip_h = False
        self._move_rotate_deg = 0
        self._resizing_handle = None
        self._resize_start_rect = None
        self.edit_selection_changed.emit()
        self.update()
        return True

    def clear_edit_selection(self) -> None:
        had_any = (
            self._sel_box is not None
            or self._move_target_box is not None
            or self._selected_seg_mask is not None
            or bool(self._selected_seg_colors)
            or self._move_flip_h
            or self._move_rotate_deg != 0
        )
        self._sel_box = None
        self._move_target_box = None
        self._move_flip_h = False
        self._move_rotate_deg = 0
        self._selected_seg_mask = None
        self._selected_seg_tint_pix = None
        self._selected_seg_cutout_pix = None
        self._selected_seg_colors = []
        self._dragging_sel_box = False
        self._dragging_move_target = False
        self._resizing_handle = None
        self._resize_start_rect = None
        if had_any:
            self.edit_selection_changed.emit()
            self.update()

    def set_edit_selection(
        self,
        sel_box: Optional[QtCore.QRectF],
        target_box: Optional[QtCore.QRectF] = None,
    ) -> None:
        self._sel_box = QtCore.QRectF(sel_box) if (sel_box is not None and not sel_box.isEmpty()) else None
        self._move_target_box = (
            QtCore.QRectF(target_box) if (target_box is not None and not target_box.isEmpty()) else None
        )
        self._selected_seg_colors = []
        self._move_flip_h = False
        self._move_rotate_deg = 0
        self._resizing_handle = None
        self._resize_start_rect = None
        self.edit_selection_changed.emit()
        self.update()

    def _ensure_move_target_for_transform(self) -> bool:
        if self._sel_box is None or self._sel_box.isEmpty():
            return False
        if self._move_target_box is None or self._move_target_box.isEmpty():
            self._move_target_box = QtCore.QRectF(self._sel_box)
        return True

    def get_move_flip_h(self) -> bool:
        return self._move_flip_h

    def set_move_flip_h(self, flipped: bool) -> None:
        if not self._ensure_move_target_for_transform():
            return
        self._move_flip_h = bool(flipped)
        self.edit_selection_changed.emit()
        self.update()

    def toggle_move_flip_h(self) -> bool:
        if not self._ensure_move_target_for_transform():
            return False
        self._move_flip_h = not self._move_flip_h
        self.edit_selection_changed.emit()
        self.update()
        return self._move_flip_h

    def get_move_rotate_deg(self) -> int:
        return self._move_rotate_deg

    def set_move_rotate_deg(self, deg: int) -> None:
        if not self._ensure_move_target_for_transform():
            return
        val = int(deg)
        while val > 180:
            val -= 360
        while val <= -180:
            val += 360
        self._move_rotate_deg = val
        self.edit_selection_changed.emit()
        self.update()

    def rotate_move_by(self, delta_deg: int) -> int:
        if not self._ensure_move_target_for_transform():
            return 0
        self.set_move_rotate_deg(self._move_rotate_deg + int(delta_deg))
        return self._move_rotate_deg

    def reset_move_transform(self) -> None:
        if self._sel_box is not None and not self._sel_box.isEmpty() and self._move_target_box is not None:
            center = self._move_target_box.center()
            new_dst = QtCore.QRectF(0.0, 0.0, self._sel_box.width(), self._sel_box.height())
            new_dst.moveCenter(center)
            ref = self._active_edit_image_size()
            if ref is not None:
                nx = max(0.0, min(float(ref.width()) - new_dst.width(), new_dst.x()))
                ny = max(0.0, min(float(ref.height()) - new_dst.height(), new_dst.y()))
                new_dst.moveTopLeft(QtCore.QPointF(nx, ny))
            self._move_target_box = new_dst
        self._move_flip_h = False
        self._move_rotate_deg = 0
        self.edit_selection_changed.emit()
        self.update()

    def get_move_transform(self) -> Tuple[float, float, bool, int]:
        """Return (scale_x, scale_y, flip_h, rotate_deg) comparing move target box to selection box."""
        sx, sy = 1.0, 1.0
        if (
            self._sel_box is not None
            and not self._sel_box.isEmpty()
            and self._move_target_box is not None
            and not self._move_target_box.isEmpty()
            and self._sel_box.width() > 0.0
            and self._sel_box.height() > 0.0
        ):
            sx = self._move_target_box.width() / self._sel_box.width()
            sy = self._move_target_box.height() / self._sel_box.height()
        return (sx, sy, self._move_flip_h, self._move_rotate_deg)

    def _active_edit_image_size(self) -> Optional[QtCore.QSize]:
        if self._mode == "result" and self._result_img is not None and not self._result_img.isNull():
            return self._result_img.size()
        return self._reference_size()

    def _widget_to_edit_image_pos(self, pos: QtCore.QPointF) -> Optional[QtCore.QPointF]:
        rect = self._target_rect()
        ref = self._active_edit_image_size()
        if rect is None or ref is None or rect.width() <= 0 or rect.height() <= 0:
            return None
        ix = max(0.0, min(float(ref.width()), (pos.x() - rect.x()) / rect.width() * ref.width()))
        iy = max(0.0, min(float(ref.height()), (pos.y() - rect.y()) / rect.height() * ref.height()))
        return QtCore.QPointF(ix, iy)

    def set_input_image(self, image: Optional[QtGui.QImage], reset_view: bool = False) -> None:
        had_ref = self._reference_size() is not None
        new_img = image if (image is not None and not image.isNull()) else None
        size_changed = (
            new_img is not None
            and (
                (self._input_img is not None and new_img.size() != self._input_img.size())
                or (self._mask_img is not None and new_img.size() != self._mask_img.size())
            )
        )
        self._input_img = new_img
        self._input_pix = QtGui.QPixmap.fromImage(new_img) if new_img is not None else None
        self._diff_pix = None
        self._override_img = None
        self._override_pix = None
        self._override_label = ""
        if new_img is None or size_changed:
            self.reset_mask_history()
            self.clear_mask(record_undo=False)
        if reset_view or not had_ref:
            self._fit_pending = True
        self.update()

    def set_result_image(
        self,
        image: Optional[QtGui.QImage],
        reset_view: bool = False,
        *,
        preserve_override: bool = False,
    ) -> None:
        had_ref = self._reference_size() is not None
        new_img = image if (image is not None and not image.isNull()) else None
        self._result_img = new_img
        self._result_pix = QtGui.QPixmap.fromImage(new_img) if new_img is not None else None
        self._diff_pix = None
        if not (preserve_override and self._override_img is not None):
            self._override_img = None
            self._override_pix = None
            self._override_label = ""
        if reset_view or not had_ref:
            self._fit_pending = True
        self.update()

    def set_compare_a(self, image: Optional[QtGui.QImage], label: str = "A") -> None:
        new_img = image if (image is not None and not image.isNull()) else None
        self._compare_a_img = new_img
        self._compare_a_pix = QtGui.QPixmap.fromImage(new_img) if new_img is not None else None
        self._diff_pix = None
        self._label_a = label if new_img is not None else "Input"
        self._override_img = None
        self._override_pix = None
        self._override_label = ""
        self._fit_pending = True
        self.update()

    def set_compare_b(self, image: Optional[QtGui.QImage], label: str = "B") -> None:
        new_img = image if (image is not None and not image.isNull()) else None
        self._compare_b_img = new_img
        self._compare_b_pix = QtGui.QPixmap.fromImage(new_img) if new_img is not None else None
        self._diff_pix = None
        self._label_b = label if new_img is not None else "Result"
        self._override_img = None
        self._override_pix = None
        self._override_label = ""
        self._fit_pending = True
        self.update()

    def clear_custom_compare(self) -> None:
        self._compare_a_img = None
        self._compare_a_pix = None
        self._compare_b_img = None
        self._compare_b_pix = None
        self._diff_pix = None
        self._label_a = "Input"
        self._label_b = "Result"
        self.update()

    def set_compare_overlay_mode(self, mode: str) -> None:
        if mode in ("ghost", "diff"):
            self._mode = mode
            self.update()
        elif mode == "split" and self._mode in ("ghost", "diff"):
            self._mode = "ab"
            self.update()

    def compare_overlay_mode(self) -> str:
        return self._mode if self._mode in ("ghost", "diff") else "split"

    def has_single_override(self) -> bool:
        return self._override_img is not None

    def set_single_override(self, image: Optional[QtGui.QImage], label: str = "") -> None:
        new_img = image if (image is not None and not image.isNull()) else None
        self._override_img = new_img
        self._override_pix = QtGui.QPixmap.fromImage(new_img) if new_img is not None else None
        self._override_label = f"{label} (Esc or click Input/Result to exit)" if label else ""
        self._fit_pending = True
        self.setFocus()
        self.update()

    def clear_single_override(self) -> None:
        if self._override_img is not None:
            self._override_img = None
            self._override_pix = None
            self._override_label = ""
            self.override_cleared.emit()
            self.update()

    def set_mode(self, mode: str) -> None:
        if mode in ("input", "result", "ab", "ghost", "diff"):
            self._override_img = None
            self._override_pix = None
            self._override_label = ""
            self._mode = mode
            self.update()

    def mode(self) -> str:
        return self._mode

    # ------------------------------------------------------------------ Mask API
    def set_mask_paint_mode(self, enabled: bool, eraser: bool = False) -> None:
        self._mask_paint_enabled = bool(enabled)
        self._mask_eraser = bool(eraser)
        if self._mask_paint_enabled and self._reference_size() is not None and self._mask_img is None:
            self._ensure_mask_buffer()
        self.update()

    def set_mask_overlay_visible(self, visible: bool) -> None:
        self._show_mask_overlay = bool(visible)
        self.update()

    def is_mask_overlay_visible(self) -> bool:
        return self._show_mask_overlay

    def set_brush_radius(self, radius: int) -> None:
        self._brush_radius = max(2, int(radius))
        self.update()

    def set_crop_feather_px(self, feather_px: int) -> None:
        self._crop_feather_pct = None
        self._crop_feather_px = max(0, int(feather_px))
        self._refresh_crop_rect()
        self.update()

    def set_crop_feather_pct(self, feather_pct: float) -> None:
        self._crop_feather_pct = max(0.0, min(25.0, float(feather_pct)))
        self._refresh_crop_rect()
        self.update()

    def set_crop_pad_ratio(self, pad_ratio: float) -> None:
        self._crop_pad_ratio = max(0.0, min(1.0, float(pad_ratio)))
        self._refresh_crop_rect()
        self.update()

    def set_locked_crop_rect(self, rect: Optional[QtCore.QRect]) -> None:
        self._locked_crop_rect = QtCore.QRect(rect) if (rect is not None and not rect.isEmpty()) else None
        self.update()

    def get_crop_preview_rect(self) -> Optional[QtCore.QRect]:
        if self._locked_crop_rect is not None and not self._locked_crop_rect.isEmpty():
            return QtCore.QRect(self._locked_crop_rect)
        if self._cached_crop_rect is not None and not self._cached_crop_rect.isEmpty():
            return QtCore.QRect(self._cached_crop_rect)
        return None

    def _refresh_crop_rect(self) -> None:
        if self._mask_has_content and self._mask_img is not None and not self._mask_img.isNull():
            if self._cached_mask_bbox is None:
                self._cached_mask_bbox = compute_mask_bbox(self._mask_img)
            eff_feather = (
                compute_feather_px_from_bbox(self._cached_mask_bbox, self._crop_feather_pct)
                if self._crop_feather_pct is not None
                else self._crop_feather_px
            )
            self._cached_crop_rect = crop_rect_from_bbox(
                self._cached_mask_bbox,
                self._mask_img.width(),
                self._mask_img.height(),
                pad_ratio=self._crop_pad_ratio,
                feather_px=eff_feather,
            )
        else:
            self._cached_mask_bbox = None
            self._cached_crop_rect = None

    @staticmethod
    def _encode_mask_snap(mask_img: Optional[QtGui.QImage]) -> Optional[Tuple[int, int, int, bytes]]:
        if mask_img is None or mask_img.isNull():
            return None
        gray = (
            mask_img
            if mask_img.format() == QtGui.QImage.Format_Grayscale8
            else mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
        )
        return (
            gray.width(),
            gray.height(),
            gray.bytesPerLine(),
            zlib.compress(bytes(qimage_readonly_view(gray)), level=1),
        )

    @staticmethod
    def _decode_mask_snap(snap: Optional[Tuple[int, int, int, bytes]]) -> Optional[QtGui.QImage]:
        if snap is None:
            return None
        w, h, stride, comp = snap
        raw = zlib.decompress(comp)
        return QtGui.QImage(raw, w, h, stride, QtGui.QImage.Format_Grayscale8).copy()

    def _push_mask_undo(self) -> None:
        self._mask_undo_stack.append(self._encode_mask_snap(self._mask_img))
        if len(self._mask_undo_stack) > 20:
            self._mask_undo_stack.pop(0)
        self._mask_redo_stack.clear()

    def _restore_mask_snapshot(self, snap: Optional[Tuple[int, int, int, bytes]]) -> None:
        img = self._decode_mask_snap(snap)
        if img is None or img.isNull():
            self._mask_img = None
            self._mask_overlay = None
            self._mask_overlay_pix = None
            self._mask_has_content = False
            self._cached_mask_bbox = None
            self._cached_crop_rect = None
        else:
            self._mask_img = img
            self._cached_mask_bbox = compute_mask_bbox(self._mask_img)
            self._mask_has_content = self._cached_mask_bbox is not None
            self._refresh_crop_rect()
            self._rebuild_mask_overlay()
        self.mask_changed.emit()
        self.update()

    def can_undo_mask(self) -> bool:
        return bool(self._mask_undo_stack)

    def can_redo_mask(self) -> bool:
        return bool(self._mask_redo_stack)

    def reset_mask_history(self) -> None:
        self._mask_undo_stack.clear()
        self._mask_redo_stack.clear()

    def undo_mask(self) -> bool:
        if not self._mask_undo_stack:
            return False
        self._mask_redo_stack.append(self._encode_mask_snap(self._mask_img))
        prev = self._mask_undo_stack.pop()
        self._restore_mask_snapshot(prev)
        return True

    def redo_mask(self) -> bool:
        if not self._mask_redo_stack:
            return False
        self._mask_undo_stack.append(self._encode_mask_snap(self._mask_img))
        nxt = self._mask_redo_stack.pop()
        self._restore_mask_snapshot(nxt)
        return True

    def set_mask_image(self, mask: Optional[QtGui.QImage], *, record_undo: bool = False) -> None:
        if record_undo:
            self._push_mask_undo()
        if mask is None or mask.isNull():
            self.clear_mask(record_undo=False)
            return
        ref = (
            self._input_img.size()
            if (self._input_img is not None and not self._input_img.isNull())
            else self._reference_size()
        )
        if ref is not None and mask.size() != ref:
            mask = mask.scaled(ref, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        self._mask_img = mask.convertToFormat(QtGui.QImage.Format_Grayscale8).copy()
        self._cached_mask_bbox = compute_mask_bbox(self._mask_img)
        self._mask_has_content = self._cached_mask_bbox is not None
        self._refresh_crop_rect()
        self._rebuild_mask_overlay()
        self.mask_changed.emit()
        self.update()

    def get_mask_image(self) -> Optional[QtGui.QImage]:
        if self._mask_img is None or self._mask_img.isNull() or not self.has_mask():
            return None
        return self._mask_img.copy()

    def has_mask(self) -> bool:
        return self._mask_has_content

    def clear_mask(self, *, record_undo: bool = True) -> None:
        if record_undo and self._mask_has_content:
            self._push_mask_undo()
        self._mask_img = None
        self._mask_overlay = None
        self._mask_overlay_pix = None
        self._mask_has_content = False
        self._cached_mask_bbox = None
        self._cached_crop_rect = None
        self.mask_changed.emit()
        self.update()

    def invert_mask(self) -> None:
        if self._reference_size() is None:
            return
        self._push_mask_undo()
        self._ensure_mask_buffer()
        if self._mask_img is not None:
            self._mask_img.invertPixels(QtGui.QImage.InvertRgb)
            self._cached_mask_bbox = compute_mask_bbox(self._mask_img)
            self._mask_has_content = self._cached_mask_bbox is not None
            self._refresh_crop_rect()
            self._rebuild_mask_overlay()
            self.mask_changed.emit()
            self.update()

    def _ensure_mask_buffer(self) -> None:
        ref = (
            self._input_img.size()
            if (self._input_img is not None and not self._input_img.isNull())
            else self._reference_size()
        )
        if ref is None:
            return
        if self._mask_img is None or self._mask_img.size() != ref:
            self._mask_img = QtGui.QImage(ref, QtGui.QImage.Format_Grayscale8)
            self._mask_img.fill(0)
            self._mask_overlay = QtGui.QImage(ref, QtGui.QImage.Format_ARGB32_Premultiplied)
            self._mask_overlay.fill(QtGui.QColor(0, 0, 0, 0))
            self._mask_overlay_pix = None
            self._mask_has_content = False
            self._cached_mask_bbox = None

    def _rebuild_mask_overlay(self) -> None:
        """Rebuild translucent red overlay in C++ via QPainter (zero Python pixel loops)."""
        if self._mask_img is None or self._mask_img.isNull():
            self._mask_overlay = None
            self._mask_overlay_pix = None
            return
        overlay = _build_red_overlay(self._mask_img, opacity=130 / 255.0)
        self._mask_overlay = overlay
        self._mask_overlay_pix = QtGui.QPixmap.fromImage(overlay)

    def _widget_to_image_pos(self, pos: QtCore.QPointF) -> Optional[QtCore.QPointF]:
        rect = self._target_rect()
        ref = (
            self._input_img.size()
            if (self._input_img is not None and not self._input_img.isNull())
            else self._reference_size()
        )
        if rect is None or ref is None or rect.width() <= 0 or rect.height() <= 0:
            return None
        ix = (pos.x() - rect.x()) / rect.width() * ref.width()
        iy = (pos.y() - rect.y()) / rect.height() * ref.height()
        return QtCore.QPointF(ix, iy)

    def _paint_mask_segment(
        self, p1: QtCore.QPointF, p2: QtCore.QPointF, erase: bool
    ) -> None:
        """Paint stroke into _mask_img and directly into _mask_overlay in C++ (<1ms)."""
        self._ensure_mask_buffer()
        if self._mask_img is None or self._mask_overlay is None:
            return

        # 1. Paint binary mask
        mp = QtGui.QPainter(self._mask_img)
        mp.setRenderHint(QtGui.QPainter.Antialiasing, True)
        m_color = QtGui.QColor(0, 0, 0) if erase else QtGui.QColor(255, 255, 255)
        mp.setPen(QtGui.QPen(m_color, self._brush_radius * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        mp.drawLine(p1, p2)
        mp.end()

        # 2. Paint directly into overlay using CompositionMode_Source (no full-image rebuild!)
        op = QtGui.QPainter(self._mask_overlay)
        op.setRenderHint(QtGui.QPainter.Antialiasing, True)
        op.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
        o_color = QtGui.QColor(0, 0, 0, 0) if erase else QtGui.QColor(235, 55, 55, 130)
        op.setPen(QtGui.QPen(o_color, self._brush_radius * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        op.drawLine(p1, p2)
        op.end()

        self._mask_overlay_pix = None  # invalidate cached pixmap until stroke finishes or draws
        if not erase:
            self._mask_has_content = True
        self.update()

    # ------------------------------------------------------------------ View API
    def _compute_fit_zoom(self) -> float:
        ref = self._reference_size()
        if ref is None or self.width() <= 0 or self.height() <= 0:
            return 1.0
        rw, rh = ref.width(), ref.height()
        if rw <= 0 or rh <= 0:
            return 1.0
        margin = 16.0
        avail_w = max(1.0, self.width() - margin * 2.0)
        avail_h = max(1.0, self.height() - margin * 2.0)
        return min(avail_w / rw, avail_h / rh)

    def fit_to_view(self) -> None:
        if self._reference_size() is None or self.width() <= 0 or self.height() <= 0:
            self._fit_pending = True
            return
        self._zoom = self._compute_fit_zoom()
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._fit_pending = False
        self.zoom_changed.emit(self._zoom)
        self.update()

    def zoom_100(self) -> None:
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._fit_pending = False
        self.zoom_changed.emit(self._zoom)
        self.update()

    def current_zoom(self) -> float:
        return self._zoom

    def _effective_ab_pixmaps(
        self,
    ) -> tuple[Optional[QtGui.QPixmap], Optional[QtGui.QPixmap], bool, bool]:
        left_pix = self._compare_a_pix if self._compare_a_pix is not None else self._input_pix
        right_pix = self._compare_b_pix if self._compare_b_pix is not None else self._result_pix
        left_alpha = (
            self._compare_a_img.hasAlphaChannel()
            if self._compare_a_img is not None
            else (self._input_img.hasAlphaChannel() if self._input_img is not None else False)
        )
        right_alpha = (
            self._compare_b_img.hasAlphaChannel()
            if self._compare_b_img is not None
            else (self._result_img.hasAlphaChannel() if self._result_img is not None else False)
        )
        return left_pix, right_pix, left_alpha, right_alpha

    def _reference_size(self) -> Optional[QtCore.QSize]:
        if self._override_img is not None and not self._override_img.isNull():
            return self._override_img.size()
        if self._mode in ("ab", "ghost", "diff"):
            left = self._compare_a_img if self._compare_a_img is not None else self._input_img
            right = self._compare_b_img if self._compare_b_img is not None else self._result_img
            if left is not None and not left.isNull():
                return left.size()
            if right is not None and not right.isNull():
                return right.size()
        if self._input_img is not None and not self._input_img.isNull():
            return self._input_img.size()
        if self._result_img is not None and not self._result_img.isNull():
            return self._result_img.size()
        return None

    def _target_rect(self) -> Optional[QtCore.QRectF]:
        ref = self._reference_size()
        if ref is None:
            return None
        w = ref.width() * self._zoom
        h = ref.height() * self._zoom
        cx = self.width() * 0.5 + self._pan_x
        cy = self.height() * 0.5 + self._pan_y
        return QtCore.QRectF(cx - w * 0.5, cy - h * 0.5, w, h)

    def _split_x(self) -> float:
        return max(0.0, min(float(self.width()), self._split_pos * self.width()))

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._fit_pending:
            self._zoom = self._compute_fit_zoom()
            self._pan_x = 0.0
            self._pan_y = 0.0

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape and self._override_img is not None:
            self.clear_single_override()
            event.accept()
            return
        super().keyPressEvent(event)

    def _draw_badge(self, painter: QtGui.QPainter, text: str, align_right: bool = False) -> None:
        if not text:
            return
        fm = painter.fontMetrics()
        tw = font_text_width(fm, text) + 14
        th = fm.height() + 8
        x = (self.width() - tw - 10) if align_right else 10
        y = 10
        rect = QtCore.QRectF(x, y, tw, th)
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setBrush(QtGui.QColor(22, 22, 24, 215))
        painter.setPen(QtGui.QPen(QtGui.QColor(82, 82, 90, 180), 1))
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(QtGui.QColor("#e8e8ec"))
        painter.drawText(rect, Qt.AlignCenter, text)
        painter.restore()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        smooth = not (self._panning or self._dragging_split or self._painting_mask or self._zooming_active)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, smooth)
        painter.fillRect(self.rect(), QtGui.QColor("#121214"))

        if self._fit_pending and self._reference_size() is not None:
            self._zoom = self._compute_fit_zoom()
            self._pan_x = 0.0
            self._pan_y = 0.0
            self._fit_pending = False
            self.zoom_changed.emit(self._zoom)

        rect = self._target_rect()
        if rect is None:
            painter.setPen(QtGui.QColor("#8a8a8a"))
            painter.drawText(
                self.rect(),
                Qt.AlignCenter,
                "Click Grab, Load File, or drop an image to set Input",
            )
            self._draw_drag_hover_overlay(painter)
            painter.end()
            return

        if self._override_pix is not None and self._override_img is not None:
            self._draw_pixmap_rect(painter, rect, self._override_pix, self._override_img.hasAlphaChannel())
            self._draw_badge(painter, self._override_label, align_right=False)
            self._draw_drag_hover_overlay(painter)
            painter.end()
            return

        if self._mode == "input":
            if self._input_pix is not None and self._input_img is not None:
                self._draw_pixmap_rect(painter, rect, self._input_pix, self._input_img.hasAlphaChannel())
                if self._show_mask_overlay:
                    self._draw_mask_overlay(painter, rect)
                self._draw_edit_selection_overlay(painter, rect)
            else:
                self._draw_missing_label(painter, "No Input image grabbed yet")
        elif self._mode == "result":
            if self._result_pix is not None and self._result_img is not None:
                self._draw_pixmap_rect(painter, rect, self._result_pix, self._result_img.hasAlphaChannel())
                if self._show_mask_overlay:
                    self._draw_mask_overlay(painter, rect)
                self._draw_edit_selection_overlay(painter, rect)
            else:
                self._draw_missing_label(painter, "No Result generated yet")
        elif self._mode in ("ab", "ghost", "diff"):
            left_pix, right_pix, left_alpha, right_alpha = self._effective_ab_pixmaps()
            overlay = self.compare_overlay_mode()
            if overlay == "ghost":
                if left_pix is not None:
                    self._draw_pixmap_rect(painter, rect, left_pix, left_alpha)
                if right_pix is not None:
                    painter.save()
                    painter.setOpacity(0.5)
                    self._draw_pixmap_rect(painter, rect, right_pix, False)
                    painter.restore()
                self._draw_badge(
                    painter, f"Ghost 50%: {self._label_a} + {self._label_b}", align_right=False
                )
            elif overlay == "diff":
                diff_pix = self._get_or_build_diff_pixmap()
                if diff_pix is not None:
                    self._draw_pixmap_rect(painter, rect, diff_pix, False)
                else:
                    self._draw_missing_label(painter, "Need both A and B images for Diff")
                self._draw_badge(
                    painter, f"Diff (2x): |{self._label_a} - {self._label_b}|", align_right=False
                )
            else:
                sx = self._split_x()
                painter.save()
                painter.setClipRect(QtCore.QRectF(0.0, 0.0, sx, float(self.height())))
                if left_pix is not None:
                    self._draw_pixmap_rect(painter, rect, left_pix, left_alpha)
                else:
                    self._draw_missing_label(painter, "No A Image")
                painter.restore()

                painter.save()
                painter.setClipRect(
                    QtCore.QRectF(sx, 0.0, max(0.0, self.width() - sx), float(self.height()))
                )
                if right_pix is not None:
                    self._draw_pixmap_rect(painter, rect, right_pix, right_alpha)
                else:
                    self._draw_missing_label(painter, "No B Image")
                painter.restore()

                painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
                painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 210), 1.5))
                painter.drawLine(QtCore.QPointF(sx, 0.0), QtCore.QPointF(sx, float(self.height())))

                cy = self.height() * 0.5
                pill = QtCore.QRectF(sx - 12.0, cy - 12.0, 24.0, 24.0)
                painter.setBrush(QtGui.QColor(35, 35, 35, 220))
                painter.setPen(QtGui.QPen(QtGui.QColor(235, 235, 235, 230), 1.5))
                painter.drawEllipse(pill)
                painter.drawText(pill, Qt.AlignCenter, "↔")

                self._draw_badge(painter, f"A: {self._label_a}", align_right=False)
                self._draw_badge(painter, f"B: {self._label_b}", align_right=True)

        if (
            self._mode in ("input", "result")
            and self._mask_paint_enabled
            and self._show_mask_overlay
            and self._hover_pos is not None
        ):
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            r_px = max(2.0, self._brush_radius * self._zoom)
            pen_color = QtGui.QColor(255, 255, 255, 220) if not self._mask_eraser else QtGui.QColor(120, 200, 255, 220)
            painter.setPen(QtGui.QPen(pen_color, 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(self._hover_pos, r_px, r_px)

        self._draw_drag_hover_overlay(painter)
        painter.end()

    def _draw_drag_hover_overlay(self, painter: QtGui.QPainter) -> None:
        if not self._drag_hover_active:
            return
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QtGui.QColor(18, 22, 28, 150))
        pen = QtGui.QPen(QtGui.QColor(225, 225, 232, 220), 2.0, Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(self.rect().adjusted(10, 10, -10, -10), 10, 10)
        painter.setPen(QtGui.QColor(240, 240, 245))
        f = painter.font()
        f.setPointSize(11)
        f.setBold(True)
        painter.setFont(f)
        painter.drawText(self.rect(), Qt.AlignCenter, "Drop image to load as Input")
        painter.restore()

    def _draw_mask_overlay(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        if self._mask_overlay is None:
            return
        if self._mask_overlay_pix is not None:
            painter.drawPixmap(rect, self._mask_overlay_pix, QtCore.QRectF(self._mask_overlay_pix.rect()))
        else:
            painter.drawImage(rect, self._mask_overlay, QtCore.QRectF(self._mask_overlay.rect()))

        crop_rect = self.get_crop_preview_rect() if self._mask_has_content else None
        if crop_rect is not None and self._mask_img is not None and not self._mask_img.isNull():
            mw = max(1.0, float(self._mask_img.width()))
            mh = max(1.0, float(self._mask_img.height()))
            sx = rect.width() / mw
            sy = rect.height() / mh
            box = QtCore.QRectF(
                rect.x() + crop_rect.x() * sx,
                rect.y() + crop_rect.y() * sy,
                crop_rect.width() * sx,
                crop_rect.height() * sy,
            )
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            painter.setPen(QtGui.QPen(QtGui.QColor(80, 220, 255, 210), 1.5, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(box)

            tag = "Layer Patch" if self._locked_crop_rect is not None else "1:1 Crop"
            label = f"{tag}: {crop_rect.width()}×{crop_rect.height()}"
            fm = painter.fontMetrics()
            tw = font_text_width(fm, label) + 10
            th = fm.height() + 4
            pill_y = box.y() - th - 2 if box.y() - th - 2 >= 4.0 else box.y() + 4.0
            pill_x = max(4.0, min(self.width() - tw - 4.0, box.x()))
            pill_rect = QtCore.QRectF(pill_x, pill_y, tw, th)
            painter.setBrush(QtGui.QColor(15, 28, 36, 200))
            painter.setPen(QtGui.QPen(QtGui.QColor(80, 220, 255, 190), 1))
            painter.drawRoundedRect(pill_rect, 3, 3)
            painter.setPen(QtGui.QColor(175, 240, 255))
            painter.drawText(pill_rect, Qt.AlignCenter, label)
            painter.restore()

    def _draw_edit_selection_overlay(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        if (
            self._edit_mode == "segment"
            and self._hover_seg_pix is not None
            and not self._hover_seg_pix.isNull()
        ):
            painter.drawPixmap(rect, self._hover_seg_pix, QtCore.QRectF(self._hover_seg_pix.rect()))

        if self._selected_seg_tint_pix is not None and not self._selected_seg_tint_pix.isNull():
            painter.drawPixmap(
                rect, self._selected_seg_tint_pix, QtCore.QRectF(self._selected_seg_tint_pix.rect())
            )

        ref = self._active_edit_image_size()
        if ref is None or ref.width() <= 0 or ref.height() <= 0:
            return
        sx = rect.width() / float(ref.width())
        sy = rect.height() / float(ref.height())

        def _map_rect(r: QtCore.QRectF) -> QtCore.QRectF:
            return QtCore.QRectF(
                rect.x() + r.x() * sx,
                rect.y() + r.y() * sy,
                r.width() * sx,
                r.height() * sy,
            )

        fm = painter.fontMetrics()
        th = fm.height() + 4

        def _draw_pill(
            anchor: QtCore.QRectF,
            text: str,
            bg: QtGui.QColor,
            bd: QtGui.QColor,
            fg: QtGui.QColor,
        ) -> QtCore.QRectF:
            tw = font_text_width(fm, text) + 10
            py = max(4.0, anchor.y() - th - 2) if anchor.y() - th - 2 >= 4.0 else anchor.y() + 4.0
            px = max(4.0, min(self.width() - tw - 4.0, anchor.x()))
            pill = QtCore.QRectF(px, py, tw, th)
            painter.setBrush(bg)
            painter.setPen(QtGui.QPen(bd, 1))
            painter.drawRoundedRect(pill, 3, 3)
            painter.setPen(fg)
            painter.drawText(pill, Qt.AlignCenter, text)
            return pill

        self._queued_pill_rects = []
        if self._should_show_queued_edits():
            q_ref = self._queued_edits_source_size or ref
            qsx = rect.width() / float(q_ref.width()) if q_ref.width() > 0 else sx
            qsy = rect.height() / float(q_ref.height()) if q_ref.height() > 0 else sy

            def _map_q_rect(r: QtCore.QRectF) -> QtCore.QRectF:
                return QtCore.QRectF(
                    rect.x() + r.x() * qsx,
                    rect.y() + r.y() * qsy,
                    r.width() * qsx,
                    r.height() * qsy,
                )

            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            for op in self._queued_edits:
                kind = getattr(op, "kind", "")
                op_id = getattr(op, "op_id", 0)
                is_hi = self._highlighted_edit_op_id == op_id
                s_box = getattr(op, "sel_box", None)
                t_box = getattr(op, "target_box", None)
                lbl_txt = (
                    op.canvas_label()
                    if hasattr(op, "canvas_label")
                    else op.short_label()
                )
                if kind == "move":
                    if s_box is not None and not s_box.isEmpty():
                        ws = _map_q_rect(s_box)
                        painter.setPen(QtGui.QPen(QtGui.QColor(255, 68, 68, 190), 1.5, Qt.DashDotLine))
                        painter.setBrush(QtGui.QColor(255, 48, 48, 22))
                        painter.drawRect(ws)
                        p_from = _draw_pill(ws, f"#{op_id} FROM", QtGui.QColor(42, 14, 14, 200), QtGui.QColor(255, 70, 70, 190), QtGui.QColor(255, 205, 205))
                        self._queued_pill_rects.append((op_id, p_from))
                    if t_box is not None and not t_box.isEmpty():
                        wd = _map_q_rect(t_box)
                        c_pix = getattr(op, "cutout_pix", None)
                        rot = int(getattr(op, "rotate_deg", 0) or 0)
                        flp = bool(getattr(op, "flip_h", False))
                        if c_pix is not None and not c_pix.isNull():
                            painter.save()
                            painter.setOpacity(0.85)
                            painter.translate(wd.center())
                            if rot != 0:
                                painter.rotate(float(rot))
                            if flp:
                                painter.scale(-1.0, 1.0)
                            painter.drawPixmap(
                                QtCore.QRectF(-wd.width() * 0.5, -wd.height() * 0.5, wd.width(), wd.height()),
                                c_pix,
                                QtCore.QRectF(c_pix.rect()),
                            )
                            painter.restore()
                        cyan = QtGui.QColor(0, 229, 255, 210)
                        painter.setPen(QtGui.QPen(cyan, 1.75, Qt.DashLine))
                        painter.setBrush(Qt.NoBrush)
                        if rot != 0:
                            painter.save()
                            painter.translate(wd.center())
                            painter.rotate(float(rot))
                            painter.drawRect(QtCore.QRectF(-wd.width() * 0.5, -wd.height() * 0.5, wd.width(), wd.height()))
                            painter.restore()
                        else:
                            painter.drawRect(wd)
                        if is_hi:
                            painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 2.75))
                            painter.drawRect(wd.adjusted(-2, -2, 2, 2))
                        if s_box is not None and not s_box.isEmpty():
                            ws = _map_q_rect(s_box)
                            painter.setPen(QtGui.QPen(cyan, 2.0, Qt.SolidLine, Qt.RoundCap))
                            painter.drawLine(ws.center(), wd.center())
                        p_to = _draw_pill(wd, lbl_txt, QtGui.QColor(14, 34, 42, 220), QtGui.QColor(255, 255, 255) if is_hi else cyan, QtGui.QColor(185, 248, 255))
                        self._queued_pill_rects.append((op_id, p_to))
                elif kind == "remove" and s_box is not None and not s_box.isEmpty():
                    ws = _map_q_rect(s_box)
                    red = QtGui.QColor(255, 68, 68, 215)
                    painter.setPen(QtGui.QPen(red, 1.75))
                    painter.setBrush(QtGui.QColor(255, 42, 42, 30))
                    painter.drawRect(ws)
                    if is_hi:
                        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 2.75))
                        painter.setBrush(Qt.NoBrush)
                        painter.drawRect(ws.adjusted(-2, -2, 2, 2))
                    painter.setPen(QtGui.QPen(red, 1.75))
                    painter.drawLine(ws.topLeft(), ws.bottomRight())
                    painter.drawLine(ws.topRight(), ws.bottomLeft())
                    p_rm = _draw_pill(ws, lbl_txt, QtGui.QColor(48, 12, 12, 220), QtGui.QColor(255, 255, 255) if is_hi else red, QtGui.QColor(255, 215, 215))
                    self._queued_pill_rects.append((op_id, p_rm))
                elif kind == "recolor" and s_box is not None and not s_box.isEmpty():
                    ws = _map_q_rect(s_box)
                    amber = QtGui.QColor(245, 158, 11, 220)
                    hx = getattr(op, "color_hex", "") or "#F59E0B"
                    sw = QtGui.QColor(hx)
                    painter.setPen(QtGui.QPen(amber, 1.75))
                    painter.setBrush(QtGui.QColor(sw.red(), sw.green(), sw.blue(), 42))
                    painter.drawRect(ws)
                    if is_hi:
                        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 2.75))
                        painter.setBrush(Qt.NoBrush)
                        painter.drawRect(ws.adjusted(-2, -2, 2, 2))
                    p_rc = _draw_pill(ws, lbl_txt, QtGui.QColor(40, 26, 8, 220), QtGui.QColor(255, 255, 255) if is_hi else amber, QtGui.QColor(255, 232, 180))
                    self._queued_pill_rects.append((op_id, p_rc))
                elif kind == "replace" and s_box is not None and not s_box.isEmpty():
                    ws = _map_q_rect(s_box)
                    violet = QtGui.QColor(192, 132, 252, 220)
                    painter.setPen(QtGui.QPen(violet, 1.75))
                    painter.setBrush(QtGui.QColor(192, 132, 252, 32))
                    painter.drawRect(ws)
                    if is_hi:
                        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 2.75))
                        painter.setBrush(Qt.NoBrush)
                        painter.drawRect(ws.adjusted(-2, -2, 2, 2))
                    p_rp = _draw_pill(ws, lbl_txt, QtGui.QColor(34, 16, 48, 220), QtGui.QColor(255, 255, 255) if is_hi else violet, QtGui.QColor(238, 215, 255))
                    self._queued_pill_rects.append((op_id, p_rp))
            painter.restore()

        if self._sel_box is None or self._sel_box.isEmpty():
            return

        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        w_sel = _map_rect(self._sel_box)
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 56, 56, 235), 2.0))
        painter.setBrush(QtGui.QColor(255, 48, 48, 20 if self._selected_seg_tint_pix is not None else 28))
        painter.drawRect(w_sel)

        fm = painter.fontMetrics()
        n_sel = len(self._selected_seg_colors)
        cnt_suffix = f" ({n_sel} objs)" if n_sel > 1 else ""
        from_lbl = f"FROM{cnt_suffix}" if self._move_target_box is not None else f"SELECTED{cnt_suffix}"
        tw = font_text_width(fm, from_lbl) + 10
        th = fm.height() + 4
        py = max(4.0, w_sel.y() - th - 2) if w_sel.y() - th - 2 >= 4.0 else w_sel.y() + 4.0
        px = max(4.0, min(self.width() - tw - 4.0, w_sel.x()))
        pill = QtCore.QRectF(px, py, tw, th)
        painter.setBrush(QtGui.QColor(45, 12, 12, 210))
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 70, 70, 210), 1))
        painter.drawRoundedRect(pill, 3, 3)
        painter.setPen(QtGui.QColor(255, 200, 200))
        painter.drawText(pill, Qt.AlignCenter, from_lbl)

        if self._move_target_box is not None and not self._move_target_box.isEmpty():
            w_dst = _map_rect(self._move_target_box)
            if (
                self._selected_seg_cutout_pix is not None
                and not self._selected_seg_cutout_pix.isNull()
            ):
                painter.save()
                painter.setOpacity(0.92)
                painter.translate(w_dst.center())
                if self._move_rotate_deg != 0:
                    painter.rotate(float(self._move_rotate_deg))
                if self._move_flip_h:
                    painter.scale(-1.0, 1.0)
                local_rect = QtCore.QRectF(
                    -w_dst.width() * 0.5,
                    -w_dst.height() * 0.5,
                    w_dst.width(),
                    w_dst.height(),
                )
                painter.drawPixmap(
                    local_rect,
                    self._selected_seg_cutout_pix,
                    QtCore.QRectF(self._selected_seg_cutout_pix.rect()),
                )
                painter.restore()
            cyan = QtGui.QColor(0, 229, 255, 235)
            painter.setPen(QtGui.QPen(cyan, 2.0, Qt.DashLine))
            painter.setBrush(
                Qt.NoBrush if self._selected_seg_cutout_pix is not None else QtGui.QColor(0, 229, 255, 28)
            )
            if self._move_rotate_deg != 0:
                painter.save()
                painter.translate(w_dst.center())
                painter.rotate(float(self._move_rotate_deg))
                painter.drawRect(
                    QtCore.QRectF(
                        -w_dst.width() * 0.5,
                        -w_dst.height() * 0.5,
                        w_dst.width(),
                        w_dst.height(),
                    )
                )
                painter.restore()
                painter.save()
                painter.setPen(QtGui.QPen(QtGui.QColor(0, 229, 255, 95), 1.0, Qt.DotLine))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(w_dst)
                painter.restore()
            else:
                painter.drawRect(w_dst)

            p1 = w_sel.center()
            p2 = w_dst.center()
            line = QtCore.QLineF(p1, p2)
            if line.length() >= 8.0:
                import math

                painter.setPen(QtGui.QPen(cyan, 2.5, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(line)
                head_len = 11.0
                ang = line.angle() * math.pi / 180.0
                ux, uy = math.cos(ang), -math.sin(ang)
                base_c = QtCore.QPointF(p2.x() - ux * head_len, p2.y() - uy * head_len)
                perp_x, perp_y = -uy * 5.0, ux * 5.0
                tri = QtGui.QPolygonF(
                    [
                        p2,
                        QtCore.QPointF(base_c.x() + perp_x, base_c.y() + perp_y),
                        QtCore.QPointF(base_c.x() - perp_x, base_c.y() - perp_y),
                    ]
                )
                painter.setPen(Qt.NoPen)
                painter.setBrush(cyan)
                painter.drawPolygon(tri)

            sx_r, sy_r, flip_h, rot_deg = self.get_move_transform()
            parts = ["TO"]
            avg_s = (sx_r + sy_r) * 0.5
            if abs(sx_r - 1.0) > 0.03 or abs(sy_r - 1.0) > 0.03:
                parts.append(f"{round(avg_s * 100)}%")
            if flip_h:
                parts.append("Flip H")
            if rot_deg != 0:
                parts.append(f"{rot_deg:+d}°")
            to_lbl = " · ".join(parts)
            tw2 = font_text_width(fm, to_lbl) + 12
            py2 = max(4.0, w_dst.y() - th - 2) if w_dst.y() - th - 2 >= 4.0 else w_dst.y() + 4.0
            px2 = max(4.0, min(self.width() - tw2 - 4.0, w_dst.x()))
            pill2 = QtCore.QRectF(px2, py2, tw2, th)
            painter.setBrush(QtGui.QColor(14, 34, 42, 215))
            painter.setPen(QtGui.QPen(cyan, 1))
            painter.drawRoundedRect(pill2, 3, 3)
            painter.setPen(QtGui.QColor(180, 248, 255))
            painter.drawText(pill2, Qt.AlignCenter, to_lbl)

            self._draw_box_handles(painter, w_dst, QtGui.QColor(0, 229, 255))
        else:
            self._draw_box_handles(painter, w_sel, QtGui.QColor(255, 80, 80))

        painter.restore()

    def _draw_box_handles(
        self,
        painter: QtGui.QPainter,
        w_rect: QtCore.QRectF,
        border_color: QtGui.QColor,
    ) -> None:
        if w_rect.width() < 12.0 or w_rect.height() < 12.0:
            return
        painter.save()
        painter.setPen(QtGui.QPen(border_color, 1.5))
        painter.setBrush(QtGui.QColor(248, 248, 250))
        half = 3.5
        for pt in self._box_handles_widget(w_rect).values():
            painter.drawRect(QtCore.QRectF(pt.x() - half, pt.y() - half, half * 2.0, half * 2.0))
        painter.restore()

    @staticmethod
    def _box_handles_widget(w_rect: QtCore.QRectF) -> dict[str, QtCore.QPointF]:
        cx = w_rect.x() + w_rect.width() * 0.5
        cy = w_rect.y() + w_rect.height() * 0.5
        return {
            "nw": QtCore.QPointF(w_rect.left(), w_rect.top()),
            "n": QtCore.QPointF(cx, w_rect.top()),
            "ne": QtCore.QPointF(w_rect.right(), w_rect.top()),
            "e": QtCore.QPointF(w_rect.right(), cy),
            "se": QtCore.QPointF(w_rect.right(), w_rect.bottom()),
            "s": QtCore.QPointF(cx, w_rect.bottom()),
            "sw": QtCore.QPointF(w_rect.left(), w_rect.bottom()),
            "w": QtCore.QPointF(w_rect.left(), cy),
        }

    @staticmethod
    def _cursor_for_handle(handle: str) -> Qt.CursorShape:
        if handle in ("nw", "se"):
            return Qt.SizeFDiagCursor
        if handle in ("ne", "sw"):
            return Qt.SizeBDiagCursor
        if handle in ("n", "s"):
            return Qt.SizeVerCursor
        return Qt.SizeHorCursor

    def _image_rect_to_widget(self, img_rect: QtCore.QRectF) -> Optional[QtCore.QRectF]:
        rect = self._target_rect()
        ref = self._active_edit_image_size()
        if rect is None or ref is None or ref.width() <= 0 or ref.height() <= 0:
            return None
        sx = rect.width() / float(ref.width())
        sy = rect.height() / float(ref.height())
        return QtCore.QRectF(
            rect.x() + img_rect.x() * sx,
            rect.y() + img_rect.y() * sy,
            img_rect.width() * sx,
            img_rect.height() * sy,
        )

    def _hit_test_edit_handle(self, pos: QtCore.QPointF) -> Optional[Tuple[str, str]]:
        """Return (box_kind, handle_name) where box_kind is 'dst' or 'src' if near a handle."""
        tol = 9.0
        candidates = []
        if self._move_target_box is not None and not self._move_target_box.isEmpty():
            candidates.append(("dst", self._move_target_box))
        elif self._sel_box is not None and not self._sel_box.isEmpty():
            candidates.append(("src", self._sel_box))
        for kind, img_rect in candidates:
            w_rect = self._image_rect_to_widget(img_rect)
            if w_rect is None:
                continue
            for name, pt in self._box_handles_widget(w_rect).items():
                if abs(pos.x() - pt.x()) <= tol and abs(pos.y() - pt.y()) <= tol:
                    return (kind, name)
        return None

    def _apply_resize_drag(
        self,
        img_pt: QtCore.QPointF,
        keep_aspect: bool,
    ) -> None:
        if self._resizing_handle is None or self._resize_start_rect is None:
            return
        ref = self._active_edit_image_size()
        if ref is None or ref.width() <= 0 or ref.height() <= 0:
            return
        max_w, max_h = float(ref.width()), float(ref.height())
        min_dim = max(12.0, min(max_w, max_h) * 0.02)
        h = self._resizing_handle
        orig = self._resize_start_rect
        left, top, right, bottom = orig.left(), orig.top(), orig.right(), orig.bottom()

        if "w" in h:
            left = max(0.0, min(right - min_dim, img_pt.x()))
        if "e" in h:
            right = min(max_w, max(left + min_dim, img_pt.x()))
        if "n" in h:
            top = max(0.0, min(bottom - min_dim, img_pt.y()))
        if "s" in h:
            bottom = min(max_h, max(top + min_dim, img_pt.y()))

        if keep_aspect and len(h) == 2 and orig.height() > 0.0 and orig.width() > 0.0:
            aspect = orig.width() / orig.height()
            cur_w = right - left
            cur_h = bottom - top
            if cur_w / max(1.0, cur_h) > aspect:
                new_h = cur_w / aspect
                if "n" in h:
                    top = max(0.0, bottom - new_h)
                    cur_h = bottom - top
                    cur_w = cur_h * aspect
                    if "w" in h:
                        left = right - cur_w
                    else:
                        right = left + cur_w
                else:
                    bottom = min(max_h, top + new_h)
                    cur_h = bottom - top
                    cur_w = cur_h * aspect
                    if "w" in h:
                        left = right - cur_w
                    else:
                        right = left + cur_w
            else:
                new_w = cur_h * aspect
                if "w" in h:
                    left = max(0.0, right - new_w)
                    cur_w = right - left
                    cur_h = cur_w / aspect
                    if "n" in h:
                        top = bottom - cur_h
                    else:
                        bottom = top + cur_h
                else:
                    right = min(max_w, left + new_w)
                    cur_w = right - left
                    cur_h = cur_w / aspect
                    if "n" in h:
                        top = bottom - cur_h
                    else:
                        bottom = top + cur_h

        new_rect = QtCore.QRectF(left, top, max(min_dim, right - left), max(min_dim, bottom - top))
        if self._resizing_box_kind == "dst":
            self._move_target_box = new_rect
        else:
            self._sel_box = new_rect
        self.update()

    def _draw_pixmap_rect(
        self,
        painter: QtGui.QPainter,
        rect: QtCore.QRectF,
        pixmap: QtGui.QPixmap,
        has_alpha: bool,
    ) -> None:
        vis = rect.intersected(QtCore.QRectF(self.rect()))
        if vis.isEmpty():
            return
        if has_alpha:
            painter.fillRect(vis, self._checker_brush)
        if rect.width() > 0 and rect.height() > 0:
            sx = pixmap.width() / rect.width()
            sy = pixmap.height() / rect.height()
            src = QtCore.QRectF(
                (vis.x() - rect.x()) * sx,
                (vis.y() - rect.y()) * sy,
                vis.width() * sx,
                vis.height() * sy,
            )
            painter.drawPixmap(vis, pixmap, src)
        else:
            painter.drawPixmap(rect, pixmap, QtCore.QRectF(pixmap.rect()))

    def _draw_missing_label(self, painter: QtGui.QPainter, text: str) -> None:
        painter.setPen(QtGui.QColor("#8a8a8a"))
        painter.drawText(self.rect(), Qt.AlignCenter, text)

    def _get_or_build_diff_pixmap(self) -> Optional[QtGui.QPixmap]:
        if self._diff_pix is not None:
            return self._diff_pix
        img_a = self._compare_a_img if self._compare_a_img is not None else self._input_img
        img_b = self._compare_b_img if self._compare_b_img is not None else self._result_img
        if img_a is None or img_b is None or img_a.isNull() or img_b.isNull():
            return None
        # Compute diff at preview-friendly size (max 1400px) so it stays instantaneous on 4K images
        target = img_a.size()
        if max(target.width(), target.height()) > 1400:
            a_work = img_a.scaled(1400, 1400, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            a_work = img_a
        b_work = (
            img_b
            if img_b.size() == a_work.size()
            else img_b.scaled(a_work.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
        a_rgb = a_work.convertToFormat(QtGui.QImage.Format_RGB888)
        b_rgb = b_work.convertToFormat(QtGui.QImage.Format_RGB888)
        w, h = a_rgb.width(), a_rgb.height()
        if _HAS_NUMPY:
            sa, sb = a_rgb.bytesPerLine(), b_rgb.bytesPerLine()
            aa = np.frombuffer(qimage_readonly_view(a_rgb), dtype=np.uint8).reshape((h, sa))[:, : w * 3].reshape((h, w, 3)).astype(np.int16)
            bb = np.frombuffer(qimage_readonly_view(b_rgb), dtype=np.uint8).reshape((h, sb))[:, : w * 3].reshape((h, w, 3)).astype(np.int16)
            diff = np.clip(np.abs(aa - bb) * 2, 0, 255).astype(np.uint8)
            diff_c = np.ascontiguousarray(diff)
            out_img = QtGui.QImage(diff_c.data, w, h, w * 3, QtGui.QImage.Format_RGB888).copy()
        else:
            out_img = a_rgb.copy()
            p = QtGui.QPainter(out_img)
            p.setCompositionMode(QtGui.QPainter.CompositionMode_Difference)
            p.drawImage(0, 0, b_rgb)
            p.end()
        self._diff_pix = QtGui.QPixmap.fromImage(out_img)
        return self._diff_pix

    def _near_split_line(self, pos_x: float) -> bool:
        if self._mode != "ab" or self._override_img is not None:
            return False
        return abs(pos_x - self._split_x()) <= 10.0

    def _can_paint_now(self) -> bool:
        return (
            self._mode in ("input", "result")
            and self._mask_paint_enabled
            and self._show_mask_overlay
            and self._override_img is None
            and self._reference_size() is not None
        )

    def _can_edit_select_now(self) -> bool:
        return (
            self._mode in ("input", "result")
            and self._edit_mode in ("box", "move", "segment")
            and not self._can_paint_now()
            and self._override_img is None
            and self._active_edit_image_size() is not None
        )

    def _update_segment_hover(self, img_pt: Optional[QtCore.QPointF]) -> bool:
        if self._edit_mode != "segment" or self._segment_index is None or img_pt is None:
            if self._hover_seg_key is not None:
                self._hover_seg_key = None
                self._hover_seg_pix = None
                self.update()
            return False
        rgb = self._segment_index.pick_color_at(img_pt.x(), img_pt.y())
        if rgb is None:
            if self._hover_seg_key is not None:
                self._hover_seg_key = None
                self._hover_seg_pix = None
                self.update()
            return False
        key = self._segment_index.quantize_key(rgb)
        if key != self._hover_seg_key:
            self._hover_seg_key = key
            ov = self._segment_index.build_hover_overlay(rgb)
            self._hover_seg_pix = QtGui.QPixmap.fromImage(ov)
            self.update()
        return True

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event_pos_f(event)
        if event.button() == Qt.LeftButton and self._should_show_queued_edits():
            pill_op_id = self._hit_test_queued_pill(pos)
            if pill_op_id is not None:
                self.queued_edit_activated.emit(pill_op_id)
                super().mousePressEvent(event)
                return
        if self._can_paint_now() and event.button() in (Qt.LeftButton, Qt.RightButton):
            img_pt = self._widget_to_image_pos(pos)
            if img_pt is not None:
                self._push_mask_undo()
                self._painting_mask = True
                self._active_erase_stroke = (event.button() == Qt.RightButton) or self._mask_eraser
                self._last_mask_pt = img_pt
                self._paint_mask_segment(img_pt, img_pt, self._active_erase_stroke)
                super().mousePressEvent(event)
                return

        if self._can_edit_select_now():
            if event.button() == Qt.RightButton:
                self.clear_edit_selection()
                super().mousePressEvent(event)
                return
            if event.button() == Qt.LeftButton and not self._near_split_line(pos.x()):
                img_pt = self._widget_to_edit_image_pos(pos)
                if img_pt is not None:
                    hit = self._hit_test_edit_handle(pos)
                    if hit is not None:
                        box_kind, handle_name = hit
                        if (
                            box_kind == "src"
                            and self._edit_mode in ("move", "segment")
                            and self._sel_box is not None
                        ):
                            self._move_target_box = QtCore.QRectF(self._sel_box)
                            box_kind = "dst"
                        src_rect = self._move_target_box if box_kind == "dst" else self._sel_box
                        if src_rect is not None:
                            self._resizing_handle = handle_name
                            self._resizing_box_kind = box_kind
                            self._resize_start_rect = QtCore.QRectF(src_rect)
                            self._drag_origin_img = img_pt
                            self.setCursor(self._cursor_for_handle(handle_name))
                            self.update()
                            super().mousePressEvent(event)
                            return
                    if self._edit_mode == "segment":
                        is_multi = bool(event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier))
                        if is_multi:
                            if self._move_target_box is not None:
                                self.auto_commit_move_requested.emit()
                                self.select_segment_at(img_pt.x(), img_pt.y(), toggle_multi=False)
                            else:
                                self.select_segment_at(img_pt.x(), img_pt.y(), toggle_multi=True)
                        elif (
                            self._move_target_box is not None
                            and self._move_target_box.contains(img_pt)
                        ):
                            self._dragging_move_target = True
                            self._drag_origin_img = img_pt
                            self._move_grab_offset = img_pt - self._move_target_box.topLeft()
                        elif self._move_target_box is not None:
                            self.auto_commit_move_requested.emit()
                            if self.select_segment_at(img_pt.x(), img_pt.y(), toggle_multi=False) and self._sel_box is not None:
                                self._dragging_move_target = True
                                self._drag_origin_img = img_pt
                                self._move_grab_offset = img_pt - self._sel_box.topLeft()
                        elif (
                            self._sel_box is not None
                            and self._selected_seg_mask is not None
                            and self._sel_box.contains(img_pt)
                        ):
                            ix = max(0, min(self._selected_seg_mask.width() - 1, int(img_pt.x())))
                            iy = max(0, min(self._selected_seg_mask.height() - 1, int(img_pt.y())))
                            on_sel_mask = self._selected_seg_mask.pixelColor(ix, iy).red() > 127
                            clicked_rgb = (
                                self._segment_index.pick_color_at(img_pt.x(), img_pt.y())
                                if self._segment_index is not None
                                else None
                            )
                            is_other_seg = (
                                not on_sel_mask
                                and clicked_rgb is not None
                                and self._segment_index is not None
                                and all(
                                    self._segment_index.quantize_key(c) != self._segment_index.quantize_key(clicked_rgb)
                                    for c in self._selected_seg_colors
                                )
                            )
                            if is_other_seg:
                                if self.select_segment_at(img_pt.x(), img_pt.y(), toggle_multi=False) and self._sel_box is not None:
                                    self._dragging_move_target = True
                                    self._drag_origin_img = img_pt
                                    self._move_grab_offset = img_pt - self._sel_box.topLeft()
                            else:
                                self._dragging_move_target = True
                                self._drag_origin_img = img_pt
                                self._move_grab_offset = img_pt - self._sel_box.topLeft()
                        elif self.select_segment_at(img_pt.x(), img_pt.y(), toggle_multi=False) and self._sel_box is not None:
                            self._dragging_move_target = True
                            self._drag_origin_img = img_pt
                            self._move_grab_offset = img_pt - self._sel_box.topLeft()
                        else:
                            self.clear_edit_selection()
                        self.update()
                        super().mousePressEvent(event)
                        return
                    if (
                        self._edit_mode == "move"
                        and self._move_target_box is not None
                        and self._move_target_box.contains(img_pt)
                    ):
                        self._dragging_move_target = True
                        self._drag_origin_img = img_pt
                        self._move_grab_offset = img_pt - self._move_target_box.topLeft()
                    elif (
                        self._edit_mode == "move"
                        and self._sel_box is not None
                        and self._sel_box.contains(img_pt)
                    ):
                        self._dragging_move_target = True
                        self._drag_origin_img = img_pt
                        self._move_grab_offset = img_pt - self._sel_box.topLeft()
                        self._move_target_box = QtCore.QRectF(self._sel_box)
                    else:
                        if self._edit_mode == "move" and self._move_target_box is not None:
                            self.auto_commit_move_requested.emit()
                        self._selected_seg_mask = None
                        self._selected_seg_tint_pix = None
                        self._selected_seg_cutout_pix = None
                        self._selected_seg_colors = []
                        self._dragging_sel_box = True
                        self._drag_origin_img = img_pt
                        self._sel_box = QtCore.QRectF(img_pt, img_pt)
                        self._move_target_box = None
                    self.update()
                    super().mousePressEvent(event)
                    return

        if event.button() == Qt.LeftButton and self._near_split_line(pos.x()):
            self._dragging_split = True
            self.setCursor(Qt.SplitHCursor)
        elif event.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._panning = True
            self._last_mouse_pos = pos
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event_pos_f(event)
        self._hover_pos = pos
        if self._painting_mask:
            img_pt = self._widget_to_image_pos(pos)
            if img_pt is not None and self._last_mask_pt is not None:
                self._paint_mask_segment(self._last_mask_pt, img_pt, self._active_erase_stroke)
                self._last_mask_pt = img_pt
        elif self._resizing_handle is not None:
            img_pt = self._widget_to_edit_image_pos(pos)
            if img_pt is not None:
                self._apply_resize_drag(img_pt, bool(event.modifiers() & Qt.ShiftModifier))
        elif self._dragging_move_target and self._sel_box is not None:
            img_pt = self._widget_to_edit_image_pos(pos)
            ref = self._active_edit_image_size()
            if img_pt is not None and ref is not None:
                moved_far = (
                    self._move_target_box is not None
                    or self._drag_origin_img is None
                    or (
                        abs(img_pt.x() - self._drag_origin_img.x()) >= 4.0
                        or abs(img_pt.y() - self._drag_origin_img.y()) >= 4.0
                    )
                )
                if moved_far:
                    w = self._move_target_box.width() if self._move_target_box is not None else self._sel_box.width()
                    h = self._move_target_box.height() if self._move_target_box is not None else self._sel_box.height()
                    nx = max(0.0, min(float(ref.width()) - w, img_pt.x() - self._move_grab_offset.x()))
                    ny = max(0.0, min(float(ref.height()) - h, img_pt.y() - self._move_grab_offset.y()))
                    self._move_target_box = QtCore.QRectF(nx, ny, w, h)
                    self.update()
        elif self._dragging_sel_box and self._drag_origin_img is not None:
            img_pt = self._widget_to_edit_image_pos(pos)
            if img_pt is not None:
                self._sel_box = QtCore.QRectF(self._drag_origin_img, img_pt).normalized()
                self.update()
        elif self._dragging_split and self.width() > 0:
            self._split_pos = max(0.0, min(1.0, pos.x() / float(self.width())))
            self.update()
        elif self._panning:
            delta = pos - self._last_mouse_pos
            self._pan_x += delta.x()
            self._pan_y += delta.y()
            self._last_mouse_pos = pos
            self._fit_pending = False
            self.update()
        else:
            if self._can_paint_now():
                self.setCursor(Qt.CrossCursor)
                r_px = max(4.0, self._brush_radius * self._zoom) + 4.0
                dirty = QtCore.QRectF(pos.x() - r_px, pos.y() - r_px, r_px * 2.0, r_px * 2.0)
                if self._prev_hover_pos is not None:
                    dirty = dirty.united(
                        QtCore.QRectF(
                            self._prev_hover_pos.x() - r_px,
                            self._prev_hover_pos.y() - r_px,
                            r_px * 2.0,
                            r_px * 2.0,
                        )
                    )
                self._prev_hover_pos = pos
                self.update(dirty.toAlignedRect())
            elif self._should_show_queued_edits() and self._hit_test_queued_pill(pos) is not None:
                self.setCursor(Qt.PointingHandCursor)
            elif self._can_edit_select_now():
                img_pt = self._widget_to_edit_image_pos(pos)
                hit = self._hit_test_edit_handle(pos)
                if hit is not None:
                    self.setCursor(self._cursor_for_handle(hit[1]))
                elif self._edit_mode == "segment":
                    over_sel = img_pt is not None and (
                        (self._move_target_box is not None and self._move_target_box.contains(img_pt))
                        or (self._sel_box is not None and self._sel_box.contains(img_pt))
                    )
                    over_seg = self._update_segment_hover(img_pt)
                    if over_sel:
                        self.setCursor(Qt.SizeAllCursor)
                    elif over_seg:
                        self.setCursor(Qt.PointingHandCursor)
                    else:
                        self.setCursor(Qt.ArrowCursor)
                elif (
                    self._edit_mode == "move"
                    and img_pt is not None
                    and (
                        (self._move_target_box is not None and self._move_target_box.contains(img_pt))
                        or (self._sel_box is not None and self._sel_box.contains(img_pt))
                    )
                ):
                    self.setCursor(Qt.SizeAllCursor)
                else:
                    self.setCursor(Qt.CrossCursor)
            elif self._near_split_line(pos.x()):
                self.setCursor(Qt.SplitHCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._painting_mask and event.button() in (Qt.LeftButton, Qt.RightButton):
            self._painting_mask = False
            self._last_mask_pt = None
            if self._mask_overlay is not None:
                self._mask_overlay_pix = QtGui.QPixmap.fromImage(self._mask_overlay)
            self._cached_mask_bbox = compute_mask_bbox(self._mask_img)
            self._mask_has_content = self._cached_mask_bbox is not None
            self._refresh_crop_rect()
            self.mask_changed.emit()
            self.update()
        if (
            self._dragging_sel_box or self._dragging_move_target or self._resizing_handle is not None
        ) and event.button() == Qt.LeftButton:
            if self._dragging_sel_box and self._sel_box is not None:
                if self._sel_box.width() < 6.0 or self._sel_box.height() < 6.0:
                    self._sel_box = None
                    self._move_target_box = None
            self._dragging_sel_box = False
            self._dragging_move_target = False
            self._resizing_handle = None
            self._resizing_box_kind = ""
            self._resize_start_rect = None
            self._drag_origin_img = None
            self.edit_selection_changed.emit()
            self.update()
        if event.button() in (Qt.LeftButton, Qt.MiddleButton):
            was_dragging = self._panning or self._dragging_split
            self._dragging_split = False
            self._panning = False
            pos = event_pos_f(event)
            if self._can_paint_now() or self._can_edit_select_now():
                self.setCursor(Qt.CrossCursor)
            else:
                self.setCursor(Qt.SplitHCursor if self._near_split_line(pos.x()) else Qt.ArrowCursor)
            if was_dragging:
                self.update()  # trigger final smooth-transformed paint
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._should_show_queued_edits():
            pos = event_pos_f(event)
            hit_id = self._hit_test_queued_pill(pos)
            if hit_id is None:
                hit_id = self._hit_test_queued_box(self._widget_to_edit_image_pos(pos))
            if hit_id is not None:
                self.queued_edit_activated.emit(hit_id)
                super().mouseDoubleClickEvent(event)
                return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event: QtCore.QEvent) -> None:
        self._hover_pos = None
        if self._can_paint_now():
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if (event.modifiers() & Qt.ShiftModifier) and self._can_paint_now():
            step = 4 if delta > 0 else -4
            new_r = max(5, min(150, self._brush_radius + step))
            if new_r != self._brush_radius:
                self._brush_radius = new_r
                self.brush_radius_changed.emit(new_r)
                self.update()
            return
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        new_zoom = max(0.05, min(16.0, self._zoom * factor))
        if new_zoom == self._zoom:
            return

        pos = event_pos_f(event)
        cx = self.width() * 0.5 + self._pan_x
        cy = self.height() * 0.5 + self._pan_y
        rel_x = pos.x() - cx
        rel_y = pos.y() - cy

        scale_change = new_zoom / self._zoom
        self._pan_x -= rel_x * (scale_change - 1.0)
        self._pan_y -= rel_y * (scale_change - 1.0)
        self._zoom = new_zoom
        self._fit_pending = False
        self._zooming_active = True
        self._zoom_settle_timer.start()
        self.zoom_changed.emit(self._zoom)
        self.update()

    @staticmethod
    def _first_dropped_image_path(mime_data: QtCore.QMimeData) -> str:
        if mime_data is None or not mime_data.hasUrls():
            return ""
        valid_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
        for url in mime_data.urls():
            if url.isLocalFile():
                p = url.toLocalFile()
                if p and os.path.isfile(p) and os.path.splitext(p)[1].lower() in valid_exts:
                    return p
        return ""

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if self._first_dropped_image_path(event.mimeData()):
            self._drag_hover_active = True
            self.update()
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event: QtGui.QDragLeaveEvent) -> None:
        if self._drag_hover_active:
            self._drag_hover_active = False
            self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        self._drag_hover_active = False
        self.update()
        path = self._first_dropped_image_path(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.image_file_dropped.emit(path)
            return
        event.ignore()
