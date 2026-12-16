"""PySide6 / PySide2 compatibility layer and fast Qt image helpers."""

from __future__ import annotations

import os
from typing import Optional, Tuple

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Signal, Slot

    PYSIDE_VERSION = 6
except ImportError:  # pragma: no cover - fallback for Max 2022-2024
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore
    from PySide2.QtCore import Signal, Slot  # type: ignore

    PYSIDE_VERSION = 2


Qt = QtCore.Qt

_ALLOWED_DECODE_FORMATS = {b"png", b"jpeg", b"jpg", b"webp"}
_MAX_DECODE_DIM = 16384


def exec_dialog(dialog: QtWidgets.QDialog) -> int:
    """Execute a QDialog across PySide6 (.exec) and PySide2 (.exec_)."""
    if hasattr(dialog, "exec"):
        return dialog.exec()
    return dialog.exec_()


def exec_menu(menu: QtWidgets.QMenu, global_pos: QtCore.QPoint):
    """Execute a QMenu across PySide6 (.exec) and PySide2 (.exec_)."""
    if hasattr(menu, "exec"):
        return menu.exec(global_pos)
    return menu.exec_(global_pos)


def event_pos_f(event) -> QtCore.QPointF:
    """Return QPointF mouse/wheel event position across PySide6 and PySide2."""
    if hasattr(event, "position"):
        return event.position()
    return QtCore.QPointF(event.pos())


def font_text_width(fm: QtGui.QFontMetrics, text: str) -> int:
    """Return text advance width across PySide6 and PySide2."""
    if hasattr(fm, "horizontalAdvance"):
        return fm.horizontalAdvance(text)
    return fm.width(text)


def qimage_byte_size(image: QtGui.QImage) -> int:
    """Return total byte size of a QImage across PySide6 and PySide2."""
    if hasattr(image, "sizeInBytes"):
        return image.sizeInBytes()
    return image.byteCount()


def qimage_readonly_view(image: QtGui.QImage):
    """Return a zero-copy read-only buffer/memoryview of image pixels when supported."""
    n = qimage_byte_size(image)
    if hasattr(image, "constBits"):
        ptr = image.constBits()
        try:
            mv = memoryview(ptr)
            return mv[:n]
        except TypeError:
            pass
    ptr = image.bits()
    try:
        mv = memoryview(ptr)
        return mv[:n]
    except TypeError:
        return ptr[:n] if hasattr(ptr, "__getitem__") else bytes(ptr)


def qimage_bytes(image: QtGui.QImage) -> bytearray:
    """Extract mutable copy of raw byte buffer from a QImage safely across PySide6 and PySide2."""
    ptr = image.bits()
    n = qimage_byte_size(image)
    return bytearray(ptr[:n] if hasattr(ptr, "__getitem__") else bytes(ptr))


def grayscale_to_alpha8(mask_img: QtGui.QImage) -> QtGui.QImage:
    """Reinterpret a Grayscale8 mask's luminance bytes directly as Format_Alpha8."""
    if mask_img.isNull():
        return QtGui.QImage()
    gray = (
        mask_img
        if mask_img.format() == QtGui.QImage.Format_Grayscale8
        else mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
    )
    raw = bytes(qimage_readonly_view(gray))
    return QtGui.QImage(
        raw, gray.width(), gray.height(), gray.bytesPerLine(), QtGui.QImage.Format_Alpha8
    ).copy()


def get_max_main_window():
    """Return the 3ds Max main QWidget if running inside 3ds Max, else None."""
    try:
        import qtmax  # type: ignore

        return qtmax.GetQMaxMainWindow()
    except Exception:
        return None


def qimage_to_payload_bytes(
    image: QtGui.QImage,
    *,
    max_dim: Optional[int] = None,
    jpeg_quality: int = 92,
    force_png: bool = False,
) -> Tuple[bytes, str]:
    """Encode a QImage efficiently for API upload: JPEG for opaque images, PNG for RGBA/masks."""
    if image.isNull():
        raise ValueError("Cannot encode a null QImage.")

    work = image
    if max_dim is not None and max_dim > 0:
        longest = max(work.width(), work.height())
        if longest > max_dim:
            work = work.scaled(
                max_dim, max_dim, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )

    use_png = force_png or work.hasAlphaChannel() or work.format() == QtGui.QImage.Format_Grayscale8
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.WriteOnly)
    if use_png:
        ok = work.save(buf, "PNG")
        mime = "image/png"
    else:
        rgb = work if work.format() == QtGui.QImage.Format_RGB888 else work.convertToFormat(QtGui.QImage.Format_RGB888)
        ok = rgb.save(buf, "JPEG", jpeg_quality)
        mime = "image/jpeg"
    buf.close()
    if not ok:
        raise RuntimeError(f"Failed to encode QImage as {mime}.")
    return bytes(buf.data()), mime


def qimage_save_safe(image: QtGui.QImage, path: str, jpeg_quality: int = 94) -> bool:
    """Save QImage safely, handling missing extensions and RGBA->RGB conversion for JPEG."""
    if image.isNull() or not path:
        return False
    ext = os.path.splitext(path)[1].lower()
    if not ext:
        path = path + ".png"
        ext = ".png"
    if ext in (".jpg", ".jpeg"):
        rgb = image.convertToFormat(QtGui.QImage.Format_RGB888)
        return bool(rgb.save(path, "JPEG", jpeg_quality))
    return bool(image.save(path))


def qimage_from_bytes(data: bytes) -> QtGui.QImage:
    """Decode raw image bytes (PNG/JPEG/WebP) into a QImage with format and dimension bounds."""
    if not data:
        raise ValueError("Failed to decode empty image bytes.")
    ba = QtCore.QByteArray(data)
    buf = QtCore.QBuffer(ba)
    buf.open(QtCore.QIODevice.ReadOnly)
    reader = QtGui.QImageReader(buf)
    fmt = bytes(reader.format()).lower()
    if fmt not in _ALLOWED_DECODE_FORMATS:
        raise ValueError(f"Unsupported image format: {fmt.decode('ascii', errors='replace') or 'unknown'}.")
    size = reader.size()
    if (
        not size.isValid()
        or size.width() <= 0
        or size.height() <= 0
        or size.width() > _MAX_DECODE_DIM
        or size.height() > _MAX_DECODE_DIM
    ):
        raise ValueError(f"Image dimensions out of allowed bounds: {size.width()}x{size.height()}.")
    img = reader.read()
    buf.close()
    if img.isNull():
        raise ValueError(f"Failed to decode image bytes into QImage: {reader.errorString()}")
    return img


def load_scaled_qimage(path: str, max_dim: int) -> QtGui.QImage:
    """Decode an image file scaled down during decode to avoid 4K/8K RAM spikes."""
    reader = QtGui.QImageReader(path)
    reader.setAutoTransform(True)
    orig = reader.size()
    if max_dim > 0 and orig.isValid() and max(orig.width(), orig.height()) > max_dim:
        reader.setScaledSize(orig.scaled(max_dim, max_dim, Qt.KeepAspectRatio))
    return reader.read()


def load_scaled_icon(path: str, size: int = 36) -> QtGui.QIcon:
    """Decode a thumbnail icon using QImageReader scaled decode to avoid full-res RAM spikes."""
    img = load_scaled_qimage(path, size)
    if img.isNull():
        return QtGui.QIcon()
    return QtGui.QIcon(QtGui.QPixmap.fromImage(img))
