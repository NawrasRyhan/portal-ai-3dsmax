"""Non-destructive edit layer stack with cached feathering and fast vectorized compositing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .mask_tools import feather_mask
from .qt_compat import (
    Qt,
    QtCore,
    QtGui,
    grayscale_to_alpha8,
    qimage_readonly_view,
)

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    np = None  # type: ignore
    _HAS_NUMPY = False


@dataclass
class EditLayer:
    layer_id: int
    name: str
    result_img: QtGui.QImage
    mask_img: Optional[QtGui.QImage] = None
    feather_px: int = 8
    opacity: float = 1.0  # 0.0 .. 1.0
    enabled: bool = True
    prompt: str = ""
    result_path: str = ""
    crop_rect: Optional[QtCore.QRect] = None
    crop_base_size: Optional[QtCore.QSize] = None
    offset_x: int = 0
    offset_y: int = 0
    _cached_feather_key: Optional[Tuple[int, int, int]] = field(
        default=None, init=False, repr=False, compare=False
    )
    _cached_feathered_mask: Optional[QtGui.QImage] = field(
        default=None, init=False, repr=False, compare=False
    )

    def invalidate_mask_cache(self) -> None:
        self._cached_feather_key = None
        self._cached_feathered_mask = None

    def get_feathered_mask(self, target_size: QtCore.QSize, feather_px: int) -> Optional[QtGui.QImage]:
        if self.mask_img is None or self.mask_img.isNull():
            return None
        key = (max(0, int(feather_px)), target_size.width(), target_size.height())
        if self._cached_feather_key == key and self._cached_feathered_mask is not None:
            return self._cached_feathered_mask

        m_scaled = (
            self.mask_img
            if self.mask_img.size() == target_size
            else self.mask_img.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
        feathered = feather_mask(m_scaled, key[0])
        self._cached_feather_key = key
        self._cached_feathered_mask = feathered
        return feathered


def _scale_crop_rect(
    crop_rect: QtCore.QRect,
    base_size: QtCore.QSize,
    target_size: QtCore.QSize,
) -> QtCore.QRect:
    """Map crop_rect proportionally from base_size to target_size and clamp inside target_size."""
    bw = max(1, base_size.width())
    bh = max(1, base_size.height())
    tw = max(0, target_size.width())
    th = max(0, target_size.height())
    if tw == 0 or th == 0 or crop_rect.isEmpty():
        return QtCore.QRect()
    sx = tw / float(bw)
    sy = th / float(bh)
    x = max(0, min(tw - 1, int(round(crop_rect.x() * sx))))
    y = max(0, min(th - 1, int(round(crop_rect.y() * sy))))
    w = max(1, int(round(crop_rect.width() * sx)))
    h = max(1, int(round(crop_rect.height() * sy)))
    if x + w > tw:
        w = tw - x
    if y + h > th:
        h = th - y
    return QtCore.QRect(x, y, max(0, w), max(0, h))


def _shift_image_rgba(img: QtGui.QImage, ox: int, oy: int) -> QtGui.QImage:
    """Shift an RGBA8888 image by (ox, oy) pixels with transparent empty edges."""
    if ox == 0 and oy == 0:
        return img
    out = QtGui.QImage(img.size(), QtGui.QImage.Format_RGBA8888_Premultiplied)
    out.fill(QtGui.QColor(0, 0, 0, 0))
    p = QtGui.QPainter(out)
    p.drawImage(ox, oy, img)
    p.end()
    return out.convertToFormat(QtGui.QImage.Format_RGBA8888)


def render_layer_to_rgba(
    target_size: QtCore.QSize,
    layer: EditLayer,
    *,
    apply_mask: bool = True,
) -> QtGui.QImage:
    """Render an EditLayer onto a transparent full-size RGBA8888 image.

    When apply_mask is False, the layer's full uncut pixels (with offset/crop placement)
    are rendered without baking the mask into alpha—ideal for exporting separate
    editable Layer Masks to Photoshop (.psd).
    """
    w, h = target_size.width(), target_size.height()
    if layer.result_img.isNull() or w <= 0 or h <= 0:
        out = QtGui.QImage(max(1, w), max(1, h), QtGui.QImage.Format_RGBA8888)
        out.fill(QtGui.QColor(0, 0, 0, 0))
        return out

    out = QtGui.QImage(w, h, QtGui.QImage.Format_RGBA8888_Premultiplied)
    out.fill(QtGui.QColor(0, 0, 0, 0))

    ox = int(layer.offset_x)
    oy = int(layer.offset_y)
    p = QtGui.QPainter(out)
    if layer.crop_rect is not None and not layer.crop_rect.isEmpty():
        ref_size = (
            layer.crop_base_size
            if (layer.crop_base_size is not None and layer.crop_base_size.isValid())
            else target_size
        )
        dst = _scale_crop_rect(layer.crop_rect, ref_size, target_size)
        if not dst.isEmpty():
            sub = (
                layer.result_img
                if layer.result_img.size() == dst.size()
                else layer.result_img.scaled(dst.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            )
            p.drawImage(dst.x() + ox, dst.y() + oy, sub)
    else:
        scaled = (
            layer.result_img
            if layer.result_img.size() == target_size
            else layer.result_img.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
        p.drawImage(ox, oy, scaled)

    if apply_mask:
        feathered = layer.get_feathered_mask(target_size, layer.feather_px)
        if feathered is not None and not feathered.isNull():
            p.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
            p.drawImage(0, 0, grayscale_to_alpha8(feathered))
    p.end()
    return out.convertToFormat(QtGui.QImage.Format_RGBA8888)


def _qimage_rgba_view(img: QtGui.QImage) -> "np.ndarray":
    h, w = img.height(), img.width()
    stride = img.bytesPerLine()
    return np.frombuffer(qimage_readonly_view(img), dtype=np.uint8).reshape((h, stride))[:, : w * 4].reshape((h, w, 4))


def _qimage_gray_view(img: QtGui.QImage) -> "np.ndarray":
    gray = img if img.format() == QtGui.QImage.Format_Grayscale8 else img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    h, w = gray.height(), gray.width()
    stride = gray.bytesPerLine()
    return np.frombuffer(qimage_readonly_view(gray), dtype=np.uint8).reshape((h, stride))[:, :w]


def _blend_rgba_region_inplace(
    dst_arr: "np.ndarray",
    src_arr: "np.ndarray",
    mask_arr: Optional["np.ndarray"],
    op: float,
) -> None:
    """Porter-Duff SourceOver blend of src_arr onto dst_arr in-place using uint16 math."""
    op_u16 = np.uint16(int(round(op * 255.0)))
    src_a = src_arr[:, :, 3].astype(np.uint16)
    if mask_arr is not None:
        eff_a = (((src_a * mask_arr.astype(np.uint16)) // 255) * op_u16) // 255
    else:
        eff_a = (src_a * op_u16) // 255

    eff_a3 = eff_a[..., None]
    inv_a3 = np.uint16(255) - eff_a3
    dst_a3 = dst_arr[:, :, 3:4].astype(np.uint16)
    dst_contrib = (dst_a3 * inv_a3) // 255
    out_a = eff_a3 + dst_contrib
    denom = np.maximum(out_a, np.uint16(1))

    out_rgb = (src_arr[:, :, :3].astype(np.uint16) * eff_a3 + dst_arr[:, :, :3].astype(np.uint16) * dst_contrib) // denom
    dst_arr[:, :, :3] = out_rgb.astype(np.uint8)
    dst_arr[:, :, 3:4] = out_a.astype(np.uint8)


def _blend_layer_onto_array(
    dst_arr: "np.ndarray",
    target_size: QtCore.QSize,
    layer_img: QtGui.QImage,
    mask_img: Optional[QtGui.QImage],
    feather_px: int,
    opacity: float,
    *,
    precomputed_feathered: Optional[QtGui.QImage] = None,
    crop_rect: Optional[QtCore.QRect] = None,
    crop_base_size: Optional[QtCore.QSize] = None,
    offset_x: int = 0,
    offset_y: int = 0,
) -> None:
    """In-place NumPy blend onto an existing (H, W, 4) uint8 RGBA array."""
    op = max(0.0, min(1.0, float(opacity)))
    if op <= 0.0 or layer_img.isNull():
        return

    w, h = target_size.width(), target_size.height()
    ox, oy = int(offset_x), int(offset_y)

    feathered = precomputed_feathered
    if feathered is not None and feathered.size() != target_size:
        feathered = feathered.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if feathered is None and mask_img is not None and not mask_img.isNull():
        m_scaled = (
            mask_img
            if mask_img.size() == target_size
            else mask_img.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
        feathered = feather_mask(m_scaled, max(0, int(feather_px)))

    if crop_rect is not None and not crop_rect.isEmpty():
        ref_size = (
            crop_base_size
            if (crop_base_size is not None and crop_base_size.isValid())
            else (mask_img.size() if (mask_img is not None and not mask_img.isNull()) else target_size)
        )
        dst = _scale_crop_rect(crop_rect, ref_size, target_size)
        if dst.isEmpty():
            return
        shifted_dst = QtCore.QRect(dst.x() + ox, dst.y() + oy, dst.width(), dst.height())
        clipped = shifted_dst.intersected(QtCore.QRect(0, 0, w, h))
        if clipped.isEmpty():
            return
        res_full_sub = (
            layer_img
            if layer_img.size() == dst.size()
            else layer_img.scaled(dst.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        ).convertToFormat(QtGui.QImage.Format_RGBA8888)
        src_x = clipped.x() - shifted_dst.x()
        src_y = clipped.y() - shifted_dst.y()
        res_sub = (
            res_full_sub
            if (src_x == 0 and src_y == 0 and clipped.size() == dst.size())
            else res_full_sub.copy(src_x, src_y, clipped.width(), clipped.height())
        )
        rx, ry, rw, rh = clipped.x(), clipped.y(), clipped.width(), clipped.height()
        m_slice = (
            _qimage_gray_view(feathered)[ry : ry + rh, rx : rx + rw]
            if feathered is not None
            else None
        )
        _blend_rgba_region_inplace(
            dst_arr[ry : ry + rh, rx : rx + rw],
            _qimage_rgba_view(res_sub),
            m_slice,
            op,
        )
        return

    res_rgba = (
        layer_img
        if layer_img.size() == target_size
        else layer_img.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    ).convertToFormat(QtGui.QImage.Format_RGBA8888)
    if ox != 0 or oy != 0:
        res_rgba = _shift_image_rgba(res_rgba, ox, oy)
    m_arr = _qimage_gray_view(feathered) if feathered is not None else None
    _blend_rgba_region_inplace(dst_arr, _qimage_rgba_view(res_rgba), m_arr, op)


def blend_layer_onto(
    canvas: QtGui.QImage,
    layer_img: QtGui.QImage,
    mask_img: Optional[QtGui.QImage],
    feather_px: int,
    opacity: float,
    *,
    precomputed_feathered: Optional[QtGui.QImage] = None,
    crop_rect: Optional[QtCore.QRect] = None,
    crop_base_size: Optional[QtCore.QSize] = None,
    offset_x: int = 0,
    offset_y: int = 0,
) -> QtGui.QImage:
    """Blend layer_img onto canvas using mask, offset & opacity (fast numpy/QPainter C++ paths)."""
    if canvas.isNull():
        return canvas
    op = max(0.0, min(1.0, float(opacity)))
    if op <= 0.0 or layer_img.isNull():
        return canvas

    target_size = canvas.size()
    w, h = target_size.width(), target_size.height()
    base_rgba = canvas.convertToFormat(QtGui.QImage.Format_RGBA8888)

    if _HAS_NUMPY:
        dst_arr = np.array(_qimage_rgba_view(base_rgba), copy=True)
        _blend_layer_onto_array(
            dst_arr,
            target_size,
            layer_img,
            mask_img,
            feather_px,
            op,
            precomputed_feathered=precomputed_feathered,
            crop_rect=crop_rect,
            crop_base_size=crop_base_size,
            offset_x=offset_x,
            offset_y=offset_y,
        )
        out_c = np.ascontiguousarray(dst_arr)
        return QtGui.QImage(out_c.data, w, h, w * 4, QtGui.QImage.Format_RGBA8888).copy()

    # Zero-dependency C++ QPainter fallback
    ox, oy = int(offset_x), int(offset_y)
    feathered = precomputed_feathered
    if feathered is not None and feathered.size() != target_size:
        feathered = feathered.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if feathered is None and mask_img is not None and not mask_img.isNull():
        m_scaled = (
            mask_img
            if mask_img.size() == target_size
            else mask_img.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
        feathered = feather_mask(m_scaled, max(0, int(feather_px)))

    out_img = base_rgba.convertToFormat(QtGui.QImage.Format_RGBA8888_Premultiplied)
    p = QtGui.QPainter(out_img)
    p.setOpacity(op)
    if crop_rect is not None and not crop_rect.isEmpty():
        ref_size = (
            crop_base_size
            if (crop_base_size is not None and crop_base_size.isValid())
            else (mask_img.size() if (mask_img is not None and not mask_img.isNull()) else target_size)
        )
        dst = _scale_crop_rect(crop_rect, ref_size, target_size)
        if not dst.isEmpty():
            res_sub = (
                layer_img
                if layer_img.size() == dst.size()
                else layer_img.scaled(dst.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            ).convertToFormat(QtGui.QImage.Format_RGBA8888_Premultiplied)
            if feathered is not None:
                feathered_sub = feathered.copy(QtCore.QRect(dst.x() + ox, dst.y() + oy, dst.width(), dst.height()).intersected(QtCore.QRect(0, 0, w, h)))
                masked = res_sub.copy()
                mp = QtGui.QPainter(masked)
                mp.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
                mp.drawImage(0, 0, grayscale_to_alpha8(feathered_sub))
                mp.end()
                p.drawImage(dst.x() + ox, dst.y() + oy, masked)
            else:
                p.drawImage(dst.x() + ox, dst.y() + oy, res_sub)
    else:
        res_rgba = (
            layer_img
            if layer_img.size() == target_size
            else layer_img.scaled(target_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        ).convertToFormat(QtGui.QImage.Format_RGBA8888)
        if ox != 0 or oy != 0:
            res_rgba = _shift_image_rgba(res_rgba, ox, oy)
        if feathered is None:
            p.drawImage(0, 0, res_rgba)
        else:
            masked_layer = res_rgba.copy()
            mp = QtGui.QPainter(masked_layer)
            mp.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
            mp.drawImage(0, 0, grayscale_to_alpha8(feathered))
            mp.end()
            p.drawImage(0, 0, masked_layer)
    p.end()
    return out_img.convertToFormat(QtGui.QImage.Format_RGBA8888)


def composite_layer_stack(
    base_img: QtGui.QImage,
    layers: List[EditLayer],
    *,
    max_preview_dim: Optional[int] = None,
) -> QtGui.QImage:
    """Composite all enabled layers bottom-to-top onto base_img (single working buffer)."""
    if base_img.isNull():
        return QtGui.QImage()

    work_base = base_img
    if max_preview_dim is not None and max_preview_dim > 0:
        if max(work_base.width(), work_base.height()) > max_preview_dim:
            work_base = work_base.scaled(
                max_preview_dim, max_preview_dim, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )

    base_rgba = work_base.convertToFormat(QtGui.QImage.Format_RGBA8888)
    target_size = base_rgba.size()
    w, h = target_size.width(), target_size.height()
    scale = w / float(max(1, base_img.width()))

    if _HAS_NUMPY:
        dst_arr = np.array(_qimage_rgba_view(base_rgba), copy=True)
        for layer in layers:
            if not layer.enabled or layer.result_img.isNull():
                continue
            eff_feather = (
                int(round(layer.feather_px * scale)) if scale < 0.999 else layer.feather_px
            )
            eff_ox = int(round(layer.offset_x * scale)) if scale < 0.999 else layer.offset_x
            eff_oy = int(round(layer.offset_y * scale)) if scale < 0.999 else layer.offset_y
            feathered = layer.get_feathered_mask(target_size, eff_feather)
            _blend_layer_onto_array(
                dst_arr,
                target_size,
                layer.result_img,
                layer.mask_img,
                eff_feather,
                layer.opacity,
                precomputed_feathered=feathered,
                crop_rect=layer.crop_rect,
                crop_base_size=layer.crop_base_size or base_img.size(),
                offset_x=eff_ox,
                offset_y=eff_oy,
            )
        out_c = np.ascontiguousarray(dst_arr)
        return QtGui.QImage(out_c.data, w, h, w * 4, QtGui.QImage.Format_RGBA8888).copy()

    current = base_rgba.copy()
    for layer in layers:
        if not layer.enabled or layer.result_img.isNull():
            continue
        eff_feather = (
            int(round(layer.feather_px * scale)) if scale < 0.999 else layer.feather_px
        )
        eff_ox = int(round(layer.offset_x * scale)) if scale < 0.999 else layer.offset_x
        eff_oy = int(round(layer.offset_y * scale)) if scale < 0.999 else layer.offset_y
        feathered = layer.get_feathered_mask(target_size, eff_feather)
        current = blend_layer_onto(
            current,
            layer.result_img,
            layer.mask_img,
            eff_feather,
            layer.opacity,
            precomputed_feathered=feathered,
            crop_rect=layer.crop_rect,
            crop_base_size=layer.crop_base_size or base_img.size(),
            offset_x=eff_ox,
            offset_y=eff_oy,
        )
    return current
