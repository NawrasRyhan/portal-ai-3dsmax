"""Zero-dependency layered Adobe Photoshop (.psd) exporter for Portal AI edit stacks."""

from __future__ import annotations

import os
import struct
from typing import List, Optional, Tuple

from .layer_stack import EditLayer, _scale_crop_rect, composite_layer_stack, render_layer_to_rgba
from .qt_compat import Qt, QtCore, QtGui, qimage_readonly_view

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    np = None  # type: ignore
    _HAS_NUMPY = False

_MAX_PSD_BYTES = 2 * 1024 * 1024 * 1024 - 1


def _extract_rgba_planes(img: QtGui.QImage) -> Tuple[bytes, bytes, bytes, bytes]:
    """Return planar (R, G, B, A) byte buffers for an RGBA8888 QImage."""
    rgba = (
        img
        if img.format() == QtGui.QImage.Format_RGBA8888
        else img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    )
    w, h = rgba.width(), rgba.height()
    stride = rgba.bytesPerLine()
    raw = qimage_readonly_view(rgba)

    if _HAS_NUMPY:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, stride))[:, : w * 4].reshape((h, w, 4))
        return (
            np.ascontiguousarray(arr[:, :, 0]).tobytes(),
            np.ascontiguousarray(arr[:, :, 1]).tobytes(),
            np.ascontiguousarray(arr[:, :, 2]).tobytes(),
            np.ascontiguousarray(arr[:, :, 3]).tobytes(),
        )

    raw_bytes = bytes(raw)
    r_b = bytearray(w * h)
    g_b = bytearray(w * h)
    b_b = bytearray(w * h)
    a_b = bytearray(w * h)
    row_span = w * 4
    for y in range(h):
        src_off = y * stride
        dst_off = y * w
        row_slice = raw_bytes[src_off : src_off + row_span]
        r_b[dst_off : dst_off + w] = row_slice[0::4]
        g_b[dst_off : dst_off + w] = row_slice[1::4]
        b_b[dst_off : dst_off + w] = row_slice[2::4]
        a_b[dst_off : dst_off + w] = row_slice[3::4]
    return bytes(r_b), bytes(g_b), bytes(b_b), bytes(a_b)


def _extract_gray_plane(img: QtGui.QImage) -> bytes:
    """Return a single 8-bit grayscale byte buffer (w * h bytes) for a mask QImage."""
    gray = (
        img
        if img.format() == QtGui.QImage.Format_Grayscale8
        else img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    )
    w, h = gray.width(), gray.height()
    stride = gray.bytesPerLine()
    raw = qimage_readonly_view(gray)

    if _HAS_NUMPY:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, stride))[:, :w]
        return np.ascontiguousarray(arr).tobytes()

    raw_bytes = bytes(raw)
    out = bytearray(w * h)
    for y in range(h):
        src_off = y * stride
        dst_off = y * w
        out[dst_off : dst_off + w] = raw_bytes[src_off : src_off + w]
    return bytes(out)


def _encode_pascal_name(name: str) -> bytes:
    """Encode layer name as Pascal string padded to a multiple of 4 bytes."""
    raw = (name or "Layer").encode("latin-1", errors="replace")[:255]
    out = bytes([len(raw)]) + raw
    rem = len(out) % 4
    if rem != 0:
        out += b"\x00" * (4 - rem)
    return out


def _encode_unicode_name_block(name: str) -> bytes:
    """Encode Photoshop '8BIMluni' UTF-16BE Additional Layer Information block."""
    text = name or "Layer"
    utf16 = text.encode("utf-16-be")
    data = struct.pack(">I", len(text)) + utf16
    if len(data) % 4 != 0:
        data += b"\x00" * (4 - (len(data) % 4))
    return b"8BIMluni" + struct.pack(">I", len(data)) + data


def _layer_bounds(base_size: QtCore.QSize, layer: Optional[EditLayer]) -> Tuple[int, int, int, int]:
    """Return (top, left, bottom, right) bounds in document coordinates."""
    w, h = base_size.width(), base_size.height()
    if layer is None or layer.crop_rect is None or layer.crop_rect.isEmpty():
        return 0, 0, h, w
    ref_size = (
        layer.crop_base_size
        if (layer.crop_base_size is not None and layer.crop_base_size.isValid())
        else base_size
    )
    dst = _scale_crop_rect(layer.crop_rect, ref_size, base_size)
    if dst.isEmpty():
        return 0, 0, h, w
    shifted = QtCore.QRect(
        dst.x() + int(layer.offset_x),
        dst.y() + int(layer.offset_y),
        dst.width(),
        dst.height(),
    ).intersected(QtCore.QRect(0, 0, w, h))
    if shifted.isEmpty():
        return 0, 0, 0, 0
    return shifted.y(), shifted.x(), shifted.y() + shifted.height(), shifted.x() + shifted.width()


def export_layers_to_psd(
    path: str,
    base_img: QtGui.QImage,
    layers: List[EditLayer],
    *,
    flattened_override: Optional[QtGui.QImage] = None,
) -> bool:
    """Stream base_img and all EditLayers into a standard 8-bit RGBA layered .psd file."""
    if base_img.isNull() or not path:
        return False

    base_rgba = base_img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    w, h = base_rgba.width(), base_rgba.height()
    if w <= 0 or h <= 0 or w > 30000 or h > 30000:
        return False

    # Collect lightweight layer descriptors first (render & stream 1 layer at a time)
    specs: List[Tuple[str, Optional[EditLayer], Tuple[int, int, int, int], bool, int, bool]] = [
        ("Base Input", None, (0, 0, h, w), False, 255, True)
    ]
    for lay in layers:
        if lay.result_img.isNull():
            continue
        bounds = _layer_bounds(base_rgba.size(), lay)
        has_mask = lay.mask_img is not None and not lay.mask_img.isNull()
        op_byte = max(0, min(255, int(round(lay.opacity * 255.0))))
        specs.append((lay.name, lay, bounds, has_mask, op_byte, bool(lay.enabled)))

    # Build Layer Records upfront (byte lengths are deterministic from bounds & mask flag)
    layer_records = bytearray()
    total_channel_bytes = 0
    for name, _lay, (top, left, bottom, right), has_mask, op_byte, visible in specs:
        lw = max(0, right - left)
        lh = max(0, bottom - top)
        pix_chan_len = 2 + (lw * lh)
        mask_chan_len = 2 + (w * h)

        layer_records += struct.pack(">iiii", top, left, bottom, right)
        cids = (-1, 0, 1, 2, -2) if has_mask else (-1, 0, 1, 2)
        layer_records += struct.pack(">H", len(cids))
        for cid in cids:
            clen = mask_chan_len if cid == -2 else pix_chan_len
            layer_records += struct.pack(">hI", cid, clen)
            total_channel_bytes += clen

        flags = 0x00 if visible else 0x02
        layer_records += b"8BIMnorm"
        layer_records += struct.pack(">BBBB", op_byte, 0, flags, 0)

        if has_mask:
            mask_data_block = struct.pack(">IiiiiBBH", 20, 0, 0, h, w, 0, 0, 0)
        else:
            mask_data_block = struct.pack(">I", 0)
        extra_data = (
            mask_data_block
            + struct.pack(">I", 0)
            + _encode_pascal_name(name)
            + _encode_unicode_name_block(name)
        )
        layer_records += struct.pack(">I", len(extra_data)) + extra_data

    # Negative layer count tells Photoshop that the 4th merged channel is document transparency
    layer_info_len = 2 + len(layer_records) + total_channel_bytes
    layer_info_pad = 1 if (layer_info_len % 2 != 0) else 0
    padded_layer_info_len = layer_info_len + layer_info_pad
    layer_and_mask_len = 4 + padded_layer_info_len + 4
    merged_data_len = 2 + 4 * (w * h)
    total_psd_bytes = 26 + 4 + 4 + 4 + layer_and_mask_len + merged_data_len
    if total_psd_bytes > _MAX_PSD_BYTES:
        return False

    tmp_path = path + ".tmp"
    try:
        with open(tmp_path, "wb") as fh:
            # 1. File Header (26 bytes)
            fh.write(struct.pack(">4sH6sHIIHH", b"8BPS", 1, b"\x00" * 6, 4, h, w, 8, 3))
            # 2. Color Mode Data Section (empty)
            fh.write(struct.pack(">I", 0))
            # 3. Image Resources Section (empty)
            fh.write(struct.pack(">I", 0))
            # 4. Layer and Mask Information Section
            fh.write(struct.pack(">I", layer_and_mask_len))
            fh.write(struct.pack(">I", padded_layer_info_len))
            fh.write(struct.pack(">h", -len(specs)))
            fh.write(layer_records)

            raw_hdr = struct.pack(">H", 0)
            for _name, lay, (top, left, bottom, right), has_mask, _op, _vis in specs:
                lw = max(0, right - left)
                lh = max(0, bottom - top)
                if lay is None:
                    img_rgba = base_rgba
                else:
                    full_rgba = render_layer_to_rgba(base_rgba.size(), lay, apply_mask=False)
                    if (top, left, bottom, right) == (0, 0, h, w):
                        img_rgba = full_rgba
                    elif lw == 0 or lh == 0:
                        img_rgba = None
                    else:
                        img_rgba = full_rgba.copy(left, top, lw, lh)

                if img_rgba is not None:
                    r_p, g_p, b_p, a_p = _extract_rgba_planes(img_rgba)
                else:
                    r_p = g_p = b_p = a_p = b""

                for plane in (a_p, r_p, g_p, b_p):
                    fh.write(raw_hdr)
                    if plane:
                        fh.write(plane)

                if has_mask and lay is not None:
                    feathered = lay.get_feathered_mask(base_rgba.size(), lay.feather_px)
                    mask_p = (
                        _extract_gray_plane(feathered)
                        if (feathered is not None and not feathered.isNull())
                        else bytes(w * h)
                    )
                    fh.write(raw_hdr)
                    fh.write(mask_p)

            if layer_info_pad:
                fh.write(b"\x00")
            fh.write(struct.pack(">I", 0))  # Global layer mask info length = 0

            # 5. Image Data Section (Flattened composite R, G, B, A)
            if flattened_override is not None and not flattened_override.isNull():
                comp = (
                    flattened_override
                    if flattened_override.size() == base_rgba.size()
                    else flattened_override.scaled(base_rgba.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                ).convertToFormat(QtGui.QImage.Format_RGBA8888)
            elif layers:
                comp = composite_layer_stack(base_rgba, layers)
            else:
                comp = base_rgba

            comp_r, comp_g, comp_b, comp_a = _extract_rgba_planes(comp)
            fh.write(raw_hdr)
            fh.write(comp_r)
            fh.write(comp_g)
            fh.write(comp_b)
            fh.write(comp_a)

        os.replace(tmp_path, path)
        return True
    except (OSError, struct.error):
        if os.path.isfile(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False
