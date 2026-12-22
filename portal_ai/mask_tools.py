"""Fast mask feathering, compositing, and WireColor object mask picker."""

from __future__ import annotations

from typing import List, Optional, Tuple
import zlib

from .dpi import dp, fit_dialog_to_screen
from .qt_compat import (
    Qt,
    QtCore,
    QtGui,
    QtWidgets,
    event_pos_f,
    grayscale_to_alpha8,
    qimage_readonly_view,
)

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    np = None  # type: ignore
    _HAS_NUMPY = False

try:
    from PIL import Image, ImageFilter  # type: ignore

    _HAS_PIL = True
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageFilter = None  # type: ignore
    _HAS_PIL = False


def feather_mask(mask_img: QtGui.QImage, radius: int) -> QtGui.QImage:
    """Apply a fast box blur to a grayscale mask (PIL -> numpy -> Qt pyramid fallback)."""
    if mask_img.isNull():
        return mask_img
    gray = (
        mask_img
        if mask_img.format() == QtGui.QImage.Format_Grayscale8
        else mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    )
    w, h = gray.width(), gray.height()
    r = max(0, int(radius))
    if r <= 0 or w <= 0 or h <= 0:
        return gray.copy()

    stride = gray.bytesPerLine()
    raw = qimage_readonly_view(gray)

    if _HAS_PIL:
        pil_src = Image.frombuffer("L", (w, h), raw, "raw", "L", stride, 1)
        blurred = pil_src.filter(ImageFilter.BoxBlur(r))
        out_bytes = blurred.tobytes()
        return QtGui.QImage(out_bytes, w, h, w, QtGui.QImage.Format_Grayscale8).copy()

    if _HAS_NUMPY:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, stride))[:, :w].astype(np.int32)
        win = r * 2 + 1
        padded_x = np.pad(arr, ((0, 0), (r, r)), mode="edge")
        cs_x = np.pad(np.cumsum(padded_x, axis=1, dtype=np.int32), ((0, 0), (1, 0)), mode="constant")
        horiz = (cs_x[:, win:] - cs_x[:, :-win]) // win
        padded_y = np.pad(horiz, ((r, r), (0, 0)), mode="edge")
        cs_y = np.pad(np.cumsum(padded_y, axis=0, dtype=np.int32), ((1, 0), (0, 0)), mode="constant")
        vert = ((cs_y[win:, :] - cs_y[:-win, :]) // win).astype(np.uint8)
        out_c = np.ascontiguousarray(vert)
        return QtGui.QImage(out_c.data, w, h, w, QtGui.QImage.Format_Grayscale8).copy()

    scale_div = max(2, r)
    dw = max(1, w // scale_div)
    dh = max(1, h // scale_div)
    return gray.scaled(dw, dh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(
        w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
    )


def compute_mask_bbox(mask_img: Optional[QtGui.QImage]) -> Optional[Tuple[int, int, int, int]]:
    """Return (min_x, max_x, min_y, max_y) of non-zero pixels in mask_img, or None if empty."""
    if mask_img is None or mask_img.isNull():
        return None
    w, h = mask_img.width(), mask_img.height()
    if w <= 0 or h <= 0:
        return None

    gray = (
        mask_img
        if mask_img.format() == QtGui.QImage.Format_Grayscale8
        else mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    )
    stride = gray.bytesPerLine()
    raw = qimage_readonly_view(gray)

    if _HAS_NUMPY:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, stride))[:, :w]
        row_any = np.any(arr, axis=1)
        if not np.any(row_any):
            return None
        col_any = np.any(arr, axis=0)
        min_y = int(np.argmax(row_any))
        max_y = int(h - 1 - np.argmax(row_any[::-1]))
        min_x = int(np.argmax(col_any))
        max_x = int(w - 1 - np.argmax(col_any[::-1]))
        return min_x, max_x, min_y, max_y

    min_x, max_x = w, -1
    min_y, max_y = h, -1
    for y in range(h):
        row_off = y * stride
        row_bytes = bytes(raw[row_off : row_off + w])
        if not row_bytes.strip(b"\x00"):
            continue
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y
        for x in range(w):
            if row_bytes[x]:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
    if max_x < min_x or max_y < min_y:
        return None
    return min_x, max_x, min_y, max_y


def compute_feather_px_from_bbox(
    bbox: Optional[Tuple[int, int, int, int]],
    feather_pct: float,
    *,
    min_px: int = 1,
    max_px: int = 160,
) -> int:
    """Resolve a selection-proportional blur radius from a percentage (5-10% total visual feather)."""
    pct = max(0.0, float(feather_pct))
    if pct <= 0.0:
        return 0
    if bbox is None:
        return max(min_px, int(round(pct * 0.75)))
    min_x, max_x, min_y, max_y = bbox
    bw = max(1, max_x - min_x + 1)
    bh = max(1, max_y - min_y + 1)
    ref_span = min(bw, bh)
    # BoxBlur(r) transitions across 2*r+1 px; 0.25 maps 5-10% to a crisp, bleed-free radius across 1K-12K
    px = int(round(ref_span * (pct / 100.0) * 0.25))
    return max(min_px, min(max_px, px))


def compute_feather_px_from_mask(
    mask_img: Optional[QtGui.QImage],
    feather_pct: float,
    *,
    min_px: int = 2,
    max_px: int = 240,
) -> int:
    """Resolve a selection-proportional feather radius in pixels from a Grayscale8 mask."""
    pct = max(0.0, float(feather_pct))
    if pct <= 0.0 or mask_img is None or mask_img.isNull():
        return 0
    bbox = compute_mask_bbox(mask_img)
    return compute_feather_px_from_bbox(bbox, pct, min_px=min_px, max_px=max_px)


def crop_rect_from_bbox(
    bbox: Optional[Tuple[int, int, int, int]],
    w: int,
    h: int,
    *,
    pad_ratio: float = 0.35,
    min_size: int = 512,
    feather_px: int = 8,
) -> Optional[QtCore.QRect]:
    """Compute an in-bounds 1:1 square crop rect from a precomputed mask bounding box."""
    if bbox is None or w <= 0 or h <= 0:
        return None
    min_x, max_x, min_y, max_y = bbox
    bw = max_x - min_x + 1
    bh = max_y - min_y + 1
    max_square = min(w, h)
    if bw > max_square or bh > max_square:
        return None

    pr = max(0.0, float(pad_ratio))
    if pr <= 0.0:
        pad = max(0, int(feather_px)) * 2
    else:
        pad = max(64, int(round(max(bw, bh) * pr)), max(0, int(feather_px)) * 3)
    desired_side = max(bw + pad * 2, bh + pad * 2, min(int(min_size), max_square))
    side = min(desired_side, max_square)

    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0

    lo_x = max(0, max_x + 1 - side)
    hi_x = min(w - side, min_x)
    x = max(lo_x, min(hi_x, int(round(cx - side / 2.0))))

    lo_y = max(0, max_y + 1 - side)
    hi_y = min(h - side, min_y)
    y = max(lo_y, min(hi_y, int(round(cy - side / 2.0))))

    if x == 0 and y == 0 and side == w and side == h:
        return None
    return QtCore.QRect(x, y, side, side)


def compute_mask_crop_rect(
    mask_img: Optional[QtGui.QImage],
    *,
    pad_ratio: float = 0.35,
    min_size: int = 512,
    feather_px: int = 8,
) -> Optional[QtCore.QRect]:
    """Compute an in-bounds 1:1 square crop rect enclosing the mask with context padding."""
    if mask_img is None or mask_img.isNull():
        return None
    bbox = compute_mask_bbox(mask_img)
    return crop_rect_from_bbox(
        bbox,
        mask_img.width(),
        mask_img.height(),
        pad_ratio=pad_ratio,
        min_size=min_size,
        feather_px=feather_px,
    )


def composite_masked_result(
    original_img: QtGui.QImage,
    result_img: QtGui.QImage,
    mask_img: QtGui.QImage,
    feather_px: int = 8,
    crop_rect: Optional[QtCore.QRect] = None,
    crop_base_size: Optional[QtCore.QSize] = None,
) -> QtGui.QImage:
    """Blend result_img over original_img strictly inside white mask regions."""
    if result_img.isNull():
        raise ValueError("Result image is null.")
    if original_img.isNull() or mask_img.isNull():
        return result_img

    from .layer_stack import blend_layer_onto

    if crop_rect is not None and not crop_rect.isEmpty():
        return blend_layer_onto(
            original_img,
            result_img,
            mask_img,
            feather_px,
            1.0,
            crop_rect=crop_rect,
            crop_base_size=crop_base_size or original_img.size(),
        )

    # Always preserve original_img's full resolution (4K/5K/8K/12K) on masked edits;
    # never downgrade the untouched base canvas down to a 1K AI patch.
    return blend_layer_onto(original_img, result_img, mask_img, feather_px, 1.0)


def extract_color_mask(
    wire_img: QtGui.QImage, target_color: QtGui.QColor, tolerance: int = 12
) -> QtGui.QImage:
    """Create a binary Grayscale8 mask for pixels matching target_color within tolerance."""
    if wire_img.isNull():
        return QtGui.QImage()
    rgba = (
        wire_img
        if wire_img.format() == QtGui.QImage.Format_RGBA8888
        else wire_img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    )
    w, h = rgba.width(), rgba.height()
    stride = rgba.bytesPerLine()
    raw = qimage_readonly_view(rgba)

    tr, tg, tb = target_color.red(), target_color.green(), target_color.blue()
    tol = max(0, int(tolerance))
    lo_r, hi_r = max(0, tr - tol), min(255, tr + tol)
    lo_g, hi_g = max(0, tg - tol), min(255, tg + tol)
    lo_b, hi_b = max(0, tb - tol), min(255, tb + tol)

    if _HAS_NUMPY:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, stride))[:, : w * 4].reshape((h, w, 4))
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        match = (
            (r >= lo_r) & (r <= hi_r)
            & (g >= lo_g) & (g <= hi_g)
            & (b >= lo_b) & (b <= hi_b)
        )
        out = np.ascontiguousarray(np.where(match, np.uint8(255), np.uint8(0)))
        return QtGui.QImage(out.data, w, h, w, QtGui.QImage.Format_Grayscale8).copy()

    out_b = bytearray(w * h)
    for y in range(h):
        r_off = y * stride
        d_off = y * w
        for x in range(w):
            pi = r_off + x * 4
            if (
                lo_r <= raw[pi] <= hi_r
                and lo_g <= raw[pi + 1] <= hi_g
                and lo_b <= raw[pi + 2] <= hi_b
            ):
                out_b[d_off + x] = 255
    return QtGui.QImage(out_b, w, h, w, QtGui.QImage.Format_Grayscale8).copy()


def _combine_masks(
    mask_a: Optional[QtGui.QImage], mask_b: QtGui.QImage, *, subtract: bool
) -> Optional[QtGui.QImage]:
    if mask_a is None or mask_a.isNull():
        if subtract:
            return None
        return mask_b.convertToFormat(QtGui.QImage.Format_Grayscale8).copy()
    if mask_b.isNull():
        return mask_a.convertToFormat(QtGui.QImage.Format_Grayscale8).copy()

    ga = (
        mask_a
        if mask_a.format() == QtGui.QImage.Format_Grayscale8
        else mask_a.convertToFormat(QtGui.QImage.Format_Grayscale8)
    )
    gb = mask_b
    if gb.size() != ga.size():
        gb = gb.scaled(ga.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
    gb = (
        gb
        if gb.format() == QtGui.QImage.Format_Grayscale8
        else gb.convertToFormat(QtGui.QImage.Format_Grayscale8)
    )

    w, h = ga.width(), ga.height()
    if _HAS_NUMPY:
        sa, sb = ga.bytesPerLine(), gb.bytesPerLine()
        aa = np.frombuffer(qimage_readonly_view(ga), dtype=np.uint8).reshape((h, sa))[:, :w]
        ab = np.frombuffer(qimage_readonly_view(gb), dtype=np.uint8).reshape((h, sb))[:, :w]
        res = np.where(ab > 127, np.uint8(0), aa) if subtract else np.maximum(aa, ab)
        out = np.ascontiguousarray(res)
        return QtGui.QImage(out.data, w, h, w, QtGui.QImage.Format_Grayscale8).copy()

    # C++ QPainter fallback (zero Python pixel loops)
    if subtract:
        argb = ga.convertToFormat(QtGui.QImage.Format_ARGB32_Premultiplied)
        # Convert mask_b into Alpha8 and subtract using DestinationOut
        alpha_b = grayscale_to_alpha8(gb)
        p = QtGui.QPainter(argb)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationOut)
        p.drawImage(0, 0, alpha_b)
        p.end()
        return argb.convertToFormat(QtGui.QImage.Format_Grayscale8)
    out_img = ga.copy()
    p = QtGui.QPainter(out_img)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
    p.drawImage(0, 0, gb)
    p.end()
    return out_img


def merge_masks(mask_a: Optional[QtGui.QImage], mask_b: QtGui.QImage) -> QtGui.QImage:
    """Return pixel-wise maximum union of two Grayscale8 masks."""
    res = _combine_masks(mask_a, mask_b, subtract=False)
    assert res is not None
    return res


def subtract_masks(mask_a: Optional[QtGui.QImage], mask_b: QtGui.QImage) -> Optional[QtGui.QImage]:
    """Subtract white pixels of mask_b from mask_a."""
    return _combine_masks(mask_a, mask_b, subtract=True)


def _build_red_overlay(mask_img: QtGui.QImage, opacity: float = 0.52) -> QtGui.QImage:
    """Create a translucent red ARGB32_Premultiplied overlay from a Grayscale8 mask in C++."""
    alpha_mask = grayscale_to_alpha8(mask_img)
    overlay = QtGui.QImage(mask_img.size(), QtGui.QImage.Format_ARGB32_Premultiplied)
    overlay.fill(QtGui.QColor(235, 55, 55, int(round(255 * opacity))))
    p = QtGui.QPainter(overlay)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, alpha_mask)
    p.end()
    return overlay


class _WireColorCanvas(QtWidgets.QLabel):
    """Clickable WireColor display label (Left-click adds, Right-click subtracts)."""

    clicked_at = QtCore.Signal(int, int, bool)  # x, y, is_subtract

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.CrossCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            pos = event_pos_f(event)
            self.clicked_at.emit(int(pos.x()), int(pos.y()), event.button() == Qt.RightButton)
        super().mousePressEvent(event)


class WireColorMaskDialog(QtWidgets.QDialog):
    """Interactive dialog to pick/subtract object masks from a WireColor / ID render pass."""

    def __init__(
        self,
        wire_img: QtGui.QImage,
        existing_mask: Optional[QtGui.QImage] = None,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("WireColor Object Mask Picker")
        fit_dialog_to_screen(self, 820, 620)
        self._wire_img = wire_img.convertToFormat(QtGui.QImage.Format_RGBA8888)
        self._scaled_wire_target: Optional[QtCore.QSize] = None
        self._scaled_wire_img: Optional[QtGui.QImage] = None
        self._mask_img: Optional[QtGui.QImage] = (
            existing_mask.copy() if (existing_mask is not None and not existing_mask.isNull()) else None
        )
        self._undo_stack: List[Optional[Tuple[int, int, int, bytes]]] = []
        self._disp_rect = QtCore.QRect()

        self._resize_timer = QtCore.QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(40)
        self._resize_timer.timeout.connect(self._refresh_preview)

        layout = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(
            QtWidgets.QLabel("Left-click: add object  ·  Right-click: subtract object")
        )
        top.addStretch(1)
        top.addWidget(QtWidgets.QLabel("Tolerance:"))
        self.tol_spin = QtWidgets.QSpinBox()
        self.tol_spin.setRange(2, 50)
        self.tol_spin.setValue(12)
        top.addWidget(self.tol_spin)
        layout.addLayout(top)

        self.canvas = _WireColorCanvas()
        self.canvas.setMinimumSize(dp(320), dp(240))
        self.canvas.clicked_at.connect(self._on_canvas_clicked)
        layout.addWidget(self.canvas, 1)

        btns = QtWidgets.QHBoxLayout()
        self.undo_btn = QtWidgets.QPushButton("Undo")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._on_undo)
        clear_btn = QtWidgets.QPushButton("Clear Mask")
        clear_btn.clicked.connect(self._on_clear)
        btns.addWidget(self.undo_btn)
        btns.addWidget(clear_btn)
        btns.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QtWidgets.QPushButton("Apply Mask")
        apply_btn.setDefault(True)
        apply_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(apply_btn)
        layout.addLayout(btns)

        self._refresh_preview()

    def mask_image(self) -> Optional[QtGui.QImage]:
        return self._mask_img

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._resize_timer.start()

    def _refresh_preview(self) -> None:
        if self._wire_img.isNull():
            return
        target = self.canvas.size()
        if target.width() <= 0 or target.height() <= 0:
            return
        if self._scaled_wire_img is None or self._scaled_wire_target != target:
            self._scaled_wire_img = self._wire_img.scaled(
                target, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            self._scaled_wire_target = target
        scaled_wire = self._scaled_wire_img.copy()
        if self._mask_img is not None and not self._mask_img.isNull():
            m_scaled = self._mask_img.scaled(
                scaled_wire.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation
            )
            overlay = _build_red_overlay(m_scaled, opacity=0.52)
            p = QtGui.QPainter(scaled_wire)
            p.drawImage(0, 0, overlay)
            p.end()

        pix = QtGui.QPixmap.fromImage(scaled_wire)
        self._disp_rect = QtCore.QRect(
            (target.width() - pix.width()) // 2,
            (target.height() - pix.height()) // 2,
            pix.width(),
            pix.height(),
        )
        self.canvas.setPixmap(pix)

    def _push_undo(self) -> None:
        if self._mask_img is not None and not self._mask_img.isNull():
            gray = (
                self._mask_img
                if self._mask_img.format() == QtGui.QImage.Format_Grayscale8
                else self._mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
            )
            snap: Optional[Tuple[int, int, int, bytes]] = (
                gray.width(),
                gray.height(),
                gray.bytesPerLine(),
                zlib.compress(bytes(qimage_readonly_view(gray)), level=1),
            )
        else:
            snap = None
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        self.undo_btn.setEnabled(True)

    def _on_undo(self) -> None:
        if not self._undo_stack:
            return
        snap = self._undo_stack.pop()
        if snap is None:
            self._mask_img = None
        else:
            w, h, stride, comp = snap
            raw = zlib.decompress(comp)
            self._mask_img = QtGui.QImage(raw, w, h, stride, QtGui.QImage.Format_Grayscale8).copy()
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self._refresh_preview()

    def _on_canvas_clicked(self, x: int, y: int, is_subtract: bool) -> None:
        if self._wire_img.isNull() or not self._disp_rect.contains(x, y):
            return
        nx = (x - self._disp_rect.x()) / float(max(1, self._disp_rect.width()))
        ny = (y - self._disp_rect.y()) / float(max(1, self._disp_rect.height()))
        ix = min(self._wire_img.width() - 1, max(0, int(nx * self._wire_img.width())))
        iy = min(self._wire_img.height() - 1, max(0, int(ny * self._wire_img.height())))
        color = self._wire_img.pixelColor(ix, iy)
        picked = extract_color_mask(self._wire_img, color, tolerance=self.tol_spin.value())

        self._push_undo()
        if is_subtract:
            self._mask_img = subtract_masks(self._mask_img, picked)
        else:
            self._mask_img = merge_masks(self._mask_img, picked)
        self._refresh_preview()

    def _on_clear(self) -> None:
        if self._mask_img is None:
            return
        self._push_undo()
        self._mask_img = None
        self._refresh_preview()
