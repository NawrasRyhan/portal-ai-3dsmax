"""3ds Max renderer bridge for V-Ray VFB2, Chaos Corona VFB, and Viewport."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import math
import os
import re
from typing import Dict, Iterator, List, Optional, Tuple

from .qt_compat import QtCore, QtGui, qimage_bytes, qimage_readonly_view

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    np = None  # type: ignore
    _HAS_NUMPY = False


VRAY_CHANNELS = [
    "Current VFB view",
    "Flat Base (Diffuse × AO)",
]

CORONA_FLAT_BASE_LABEL = "Flat Base (SourceColor × AO)"

VIEWPORT_CHANNELS = [
    "Clean + Contours (Fast)",
    "Clean Flat + Contours",
    "Clean Flat (No Contours)",
    "Active Viewport (Safe Frame)",
]


@dataclass
class ContourSettings:
    strength: float = 0.72
    threshold: float = 8.0
    contrast: float = 26.0
    thickness: int = 1
    color_hex: str = "#202026"
    keep_splines: bool = False
    viewport_ao: bool = False
    silhouettes_only: bool = False


def _parse_hex_rgb(
    hex_str: str, default: Tuple[float, float, float] = (32.0, 32.0, 38.0)
) -> Tuple[float, float, float]:
    """Parse a #RRGGBB hex string into (R, G, B) floats, falling back to default."""
    clean = (hex_str or "").strip()
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", clean):
        return (
            float(int(clean[1:3], 16)),
            float(int(clean[3:5], 16)),
            float(int(clean[5:7], 16)),
        )
    return default


@dataclass
class GrabResult:
    raw_path: str
    alpha_path: Optional[str]
    width: int
    height: int
    source: str
    channel: str
    raw_image: Optional[QtGui.QImage] = None
    alpha_image: Optional[QtGui.QImage] = None
    vp_color_pass: Optional[QtGui.QImage] = None
    vp_objid_pass: Optional[QtGui.QImage] = None


def multiply_images(
    base_img: QtGui.QImage, ao_img: QtGui.QImage, ao_strength: float = 0.85
) -> QtGui.QImage:
    """Multiply base_img RGB by ao_img grayscale luminance, preserving base_img alpha."""
    if base_img.isNull():
        raise ValueError("Base image is null.")
    if ao_img.isNull():
        return base_img

    rgba = base_img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    w, h = rgba.width(), rgba.height()
    ao_scaled = (
        ao_img
        if ao_img.size() == rgba.size()
        else ao_img.scaled(rgba.size(), QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
    ).convertToFormat(QtGui.QImage.Format_Grayscale8)

    strength = max(0.0, min(1.0, float(ao_strength)))
    inv_strength = 1.0 - strength

    if _HAS_NUMPY:
        r_stride = rgba.bytesPerLine()
        a_stride = ao_scaled.bytesPerLine()
        rgb_buf = np.array(
            np.frombuffer(qimage_readonly_view(rgba), dtype=np.uint8).reshape((h, r_stride))[:, : w * 4].reshape((h, w, 4)),
            copy=True,
        )
        ao_buf = np.frombuffer(qimage_readonly_view(ao_scaled), dtype=np.uint8).reshape((h, a_stride))[:, :w]
        factor = (inv_strength + strength * (ao_buf.astype(np.float32) / 255.0))[..., None]
        rgb_buf[:, :, :3] = np.clip(rgb_buf[:, :, :3].astype(np.float32) * factor, 0, 255).astype(np.uint8)
        out_c = np.ascontiguousarray(rgb_buf)
        return QtGui.QImage(out_c.data, w, h, w * 4, QtGui.QImage.Format_RGBA8888).copy()

    # Zero-dependency C++ QPainter multiply fallback
    ao_tinted = QtGui.QImage(w, h, QtGui.QImage.Format_RGB888)
    ao_tinted.fill(QtGui.QColor(255, 255, 255))
    ap = QtGui.QPainter(ao_tinted)
    ap.setOpacity(strength)
    ap.drawImage(0, 0, ao_scaled)
    ap.end()

    out = rgba.copy()
    p = QtGui.QPainter(out)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Multiply)
    p.drawImage(0, 0, ao_tinted)
    p.end()
    return out


def compose_input_image(
    rgb_image: QtGui.QImage,
    alpha_image: Optional[QtGui.QImage],
    background_on: bool,
) -> QtGui.QImage:
    """Build the exact image to preview and send based on Background ON/OFF."""
    if rgb_image.isNull():
        raise ValueError("Cannot compose a null RGB image.")

    if background_on:
        if rgb_image.format() == QtGui.QImage.Format_RGB888:
            return rgb_image.copy()
        if rgb_image.format() in (
            QtGui.QImage.Format_ARGB32_Premultiplied,
            QtGui.QImage.Format_RGBA8888_Premultiplied,
        ):
            return rgb_image.convertToFormat(QtGui.QImage.Format_RGBA8888).convertToFormat(
                QtGui.QImage.Format_RGB888
            )
        return rgb_image.convertToFormat(QtGui.QImage.Format_RGB888)

    rgba = rgb_image.convertToFormat(QtGui.QImage.Format_RGBA8888)
    if alpha_image is None or alpha_image.isNull():
        return rgba

    if alpha_image.size() != rgba.size():
        alpha_scaled = alpha_image.scaled(
            rgba.size(), QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation
        )
    else:
        alpha_scaled = alpha_image
    gray = alpha_scaled.convertToFormat(QtGui.QImage.Format_Grayscale8)

    w, h = rgba.width(), rgba.height()
    rgba_stride = rgba.bytesPerLine()
    gray_stride = gray.bytesPerLine()
    rgba_bytes = qimage_bytes(rgba)
    gray_bytes = qimage_bytes(gray)

    if _HAS_NUMPY:
        r_arr = np.frombuffer(rgba_bytes, dtype=np.uint8).reshape((h, rgba_stride))
        g_arr = np.frombuffer(gray_bytes, dtype=np.uint8).reshape((h, gray_stride))
        r_arr[:, 3 : w * 4 : 4] = g_arr[:, :w]
        return QtGui.QImage(rgba_bytes, w, h, rgba_stride, QtGui.QImage.Format_RGBA8888).copy()

    for y in range(h):
        r_off = y * rgba_stride
        g_off = y * gray_stride
        rgba_bytes[r_off + 3 : r_off + w * 4 : 4] = gray_bytes[g_off : g_off + w]
    return QtGui.QImage(rgba_bytes, w, h, rgba_stride, QtGui.QImage.Format_RGBA8888).copy()


def is_blank_or_black_image(image: Optional[QtGui.QImage], *, max_luma: int = 3) -> bool:
    """Return True if image is null or solid pure-black (e.g. minimized 3ds Max viewport)."""
    if image is None or image.isNull() or image.width() <= 0 or image.height() <= 0:
        return True
    sample = image
    if sample.width() > 64 or sample.height() > 64:
        sample = sample.scaled(64, 64, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.FastTransformation)
    rgb = (
        sample
        if sample.format() == QtGui.QImage.Format_RGB888
        else sample.convertToFormat(QtGui.QImage.Format_RGB888)
    )
    w, h = rgb.width(), rgb.height()
    stride = rgb.bytesPerLine()
    raw = bytes(qimage_readonly_view(rgb))
    row_len = w * 3
    peak = 0
    for y in range(h):
        off = y * stride
        row = raw[off : off + row_len]
        if row:
            rmax = max(row)
            if rmax > peak:
                peak = rmax
                if peak > max_luma:
                    return False
    return peak <= max_luma


def pad_image_to_aspect_ratio(
    image: QtGui.QImage,
    target_ratio_str: str,
    *,
    tolerance: float = 0.006,
) -> Tuple[QtGui.QImage, Optional[Tuple[int, int, int, int, int, int]]]:
    """Center an image on the minimal solid-black canvas matching target_ratio_str (e.g. '16:9').

    Returns (padded_image, pad_info) where pad_info is
    (pad_x, pad_y, orig_w, orig_h, canvas_w, canvas_h), or (image, None) if already within tolerance.
    """
    if image.isNull():
        return image, None
    w, h = image.width(), image.height()
    if w <= 0 or h <= 0:
        return image, None

    try:
        parts = (target_ratio_str or "1:1").strip().split(":")
        rw = float(parts[0])
        rh = float(parts[1])
        if rw <= 0 or rh <= 0:
            return image, None
        target_ratio = rw / rh
    except Exception:
        return image, None

    src_ratio = w / float(h)
    if abs(src_ratio - target_ratio) / target_ratio <= max(0.0, float(tolerance)):
        return image, None

    if src_ratio > target_ratio:
        canvas_w = w
        canvas_h = max(h, int(round(w / target_ratio)))
    else:
        canvas_h = h
        canvas_w = max(w, int(round(h * target_ratio)))

    if canvas_w == w and canvas_h == h:
        return image, None

    pad_x = (canvas_w - w) // 2
    pad_y = (canvas_h - h) // 2

    if image.format() == QtGui.QImage.Format_Grayscale8:
        canvas = QtGui.QImage(canvas_w, canvas_h, QtGui.QImage.Format_Grayscale8)
        canvas.fill(0)
        p = QtGui.QPainter(canvas)
        p.drawImage(pad_x, pad_y, image)
        p.end()
    elif image.hasAlphaChannel():
        canvas = QtGui.QImage(canvas_w, canvas_h, QtGui.QImage.Format_RGBA8888)
        canvas.fill(QtGui.QColor(0, 0, 0, 255))
        p = QtGui.QPainter(canvas)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
        p.drawImage(pad_x, pad_y, image)
        p.end()
    else:
        canvas = QtGui.QImage(canvas_w, canvas_h, QtGui.QImage.Format_RGB888)
        canvas.fill(QtGui.QColor(0, 0, 0))
        p = QtGui.QPainter(canvas)
        p.drawImage(pad_x, pad_y, image)
        p.end()

    return canvas, (pad_x, pad_y, w, h, canvas_w, canvas_h)


def pad_image_to_square(
    image: QtGui.QImage,
) -> Tuple[QtGui.QImage, Optional[Tuple[int, int, int, int, int]]]:
    """Center a non-square image on a solid black 1:1 square canvas.

    Returns (padded_image, pad_info) where pad_info is (pad_x, pad_y, orig_w, orig_h, side),
    or (image, None) if the image is already square or null.
    """
    if image.isNull():
        return image, None
    w, h = image.width(), image.height()
    if w <= 0 or h <= 0 or w == h:
        return image, None
    padded, info6 = pad_image_to_aspect_ratio(image, "1:1", tolerance=0.0)
    if info6 is None:
        return image, None
    pad_x, pad_y, orig_w, orig_h, canvas_w, _canvas_h = info6
    return padded, (pad_x, pad_y, orig_w, orig_h, canvas_w)


def uncrop_image_from_padding(
    result_img: QtGui.QImage,
    pad_info: Optional[tuple],
) -> QtGui.QImage:
    """Crop the central content region back out of a padded AI result (1:1 or aspect-ratio padded)."""
    if result_img.isNull() or pad_info is None:
        return result_img
    if len(pad_info) == 5:
        pad_x, pad_y, orig_w, orig_h, side = pad_info
        canvas_w, canvas_h = side, side
    elif len(pad_info) >= 6:
        pad_x, pad_y, orig_w, orig_h, canvas_w, canvas_h = pad_info[:6]
    else:
        return result_img
    if canvas_w <= 0 or canvas_h <= 0 or orig_w <= 0 or orig_h <= 0:
        return result_img
    rw, rh = result_img.width(), result_img.height()
    if rw <= 0 or rh <= 0:
        return result_img

    rx = max(0, min(rw - 1, int(round((pad_x / float(canvas_w)) * rw))))
    ry = max(0, min(rh - 1, int(round((pad_y / float(canvas_h)) * rh))))
    rcw = max(1, int(round((orig_w / float(canvas_w)) * rw)))
    rch = max(1, int(round((orig_h / float(canvas_h)) * rh)))
    if rx + rcw > rw:
        rcw = rw - rx
    if ry + rch > rh:
        rch = rh - ry
    return result_img.copy(rx, ry, max(1, rcw), max(1, rch))


def uncrop_image_from_square(
    result_img: QtGui.QImage,
    pad_info: Optional[tuple],
) -> QtGui.QImage:
    """Backward-compatible alias for uncrop_image_from_padding()."""
    return uncrop_image_from_padding(result_img, pad_info)


def _get_rt():
    import pymxs  # type: ignore

    return pymxs.runtime


def _require_callable(rt, attr_name: str, missing_msg: str):
    fn = getattr(rt, attr_name, None)
    if fn is None or not callable(fn):
        raise RuntimeError(missing_msg)
    return fn


def _prepare_grab_paths(cache_dir: str) -> Tuple[str, str]:
    os.makedirs(cache_dir, exist_ok=True)
    raw_path = os.path.join(cache_dir, "last_grab_raw.png")
    alpha_path = os.path.join(cache_dir, "last_grab_alpha.png")
    for p in (raw_path, alpha_path):
        if os.path.isfile(p):
            try:
                os.remove(p)
            except OSError:
                pass
    return raw_path, alpha_path


def _save_max_bitmap(bmp, dest_path: str) -> bool:
    """Save a 3ds Max Bitmap safely, skipping pngio for .bmp and freeing Max memory."""
    rt = _get_rt()
    is_bmp = dest_path.lower().endswith(".bmp")
    prev_alpha = None
    prev_type = None
    try:
        if not is_bmp and hasattr(rt, "pngio"):
            try:
                prev_alpha = bool(rt.pngio.getAlpha())
                prev_type = rt.pngio.getType()
                rt.pngio.setType(rt.Name("true24"))
                rt.pngio.setAlpha(True)
            except Exception:
                pass
        bmp.filename = dest_path
        rt.save(bmp)
        return os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0
    finally:
        if prev_type is not None:
            try:
                rt.pngio.setType(prev_type)
            except Exception:
                pass
        if prev_alpha is not None:
            try:
                rt.pngio.setAlpha(prev_alpha)
            except Exception:
                pass
        try:
            rt.close(bmp)
        except Exception:
            pass
        try:
            rt.free(bmp)
        except Exception:
            pass


def _apply_ao_to_raw(raw_img: QtGui.QImage, raw_path: str, ao_bmp, cache_dir: str) -> QtGui.QImage:
    ao_tmp = os.path.join(cache_dir, "last_grab_ao_tmp.bmp")
    if ao_bmp is not None and _save_max_bitmap(ao_bmp, ao_tmp):
        ao_img = QtGui.QImage(ao_tmp)
        try:
            os.remove(ao_tmp)
        except OSError:
            pass
        if not ao_img.isNull():
            comp = multiply_images(raw_img, ao_img)
            comp.save(raw_path, "PNG")
            return comp
    return raw_img


def detect_active_renderer() -> str:
    """Return 'Corona' if Corona is the active renderer, else 'V-Ray'."""
    try:
        rt = _get_rt()
        name = str(rt.renderers.current).lower()
        if "corona" in name:
            return "Corona"
    except Exception:
        pass
    return "V-Ray"


def _list_scene_render_elements(include_disabled: bool = False) -> List[Tuple[int, str, bool]]:
    """Return list of (active_or_raw_idx, elementName, enabled) matching Corona VFB slots."""
    items: List[Tuple[int, str, bool]] = []
    try:
        rt = _get_rt()
        re_mgr = rt.maxOps.getCurRenderElementMgr()
        if re_mgr is None:
            return items
        active_idx = 0
        count = int(re_mgr.numRenderElements())
        for i in range(count):
            el = re_mgr.getRenderElement(i)
            if el is None:
                continue
            enabled = bool(getattr(el, "enabled", True))
            el_name = str(getattr(el, "elementName", "") or f"Element {i + 1}")
            if include_disabled:
                items.append((i, el_name, enabled))
            elif enabled:
                items.append((active_idx, el_name, True))
                active_idx += 1
    except Exception as exc:
        print(f"[Portal AI] Failed to enumerate render elements: {exc}")
    return items


def get_corona_channels() -> List[str]:
    """Return ['Beauty (tone mapped)', 'Flat Base (SourceColor × AO)', ...enabled elements]."""
    channels = ["Beauty (tone mapped)", CORONA_FLAT_BASE_LABEL]
    for _, name, _ in _list_scene_render_elements(include_disabled=False):
        channels.append(name)
    return channels


def setup_render_elements(source: str) -> List[str]:
    """Auto-add or re-enable Diffuse/SourceColor, AO, and WireColor render elements."""
    rt = _get_rt()
    re_mgr = rt.maxOps.getCurRenderElementMgr()
    if re_mgr is None:
        raise RuntimeError("Could not access 3ds Max RenderElementMgr.")

    try:
        re_mgr.SetElementsActive(True)
    except Exception:
        pass

    all_els = _list_scene_render_elements(include_disabled=True)
    changed: List[str] = []

    def _find_and_enable(keywords: Tuple[str, ...]) -> bool:
        for raw_idx, name, enabled in all_els:
            if any(k in name.lower() for k in keywords):
                if not enabled:
                    el = re_mgr.getRenderElement(raw_idx)
                    if el is not None:
                        el.enabled = True
                        changed.append(f"{name} (enabled)")
                return True
        return False

    if source == "Corona":
        if not _find_and_enable(("sourcecolor",)):
            cls = _require_callable(rt, "CShading_SourceColor", "Chaos Corona is not installed.")
            el = cls()
            el.elementName = "CShading_SourceColor"
            re_mgr.addRenderElement(el)
            changed.append("CShading_SourceColor")
        if not _find_and_enable(("ao", "ambient")):
            ctex = _require_callable(rt, "CTexmap", "Chaos Corona is not installed.")
            cao = _require_callable(rt, "CoronaAO", "Chaos Corona is not installed.")
            el = ctex()
            el.elementName = "Corona_AO"
            el.texmap = cao()
            re_mgr.addRenderElement(el)
            changed.append("Corona_AO")
        if not _find_and_enable(("wirecolor", "cmasking_id")):
            cls = _require_callable(rt, "CMasking_WireColor", "Chaos Corona is not installed.")
            el = cls()
            el.elementName = "CMasking_WireColor"
            re_mgr.addRenderElement(el)
            changed.append("CMasking_WireColor")
        return changed

    if source == "V-Ray":
        if not _find_and_enable(("diffuse",)):
            cls = _require_callable(rt, "VRayDiffuseFilter", "Chaos V-Ray is not installed.")
            el = cls()
            el.elementName = "VRayDiffuseFilter"
            re_mgr.addRenderElement(el)
            changed.append("VRayDiffuseFilter")
        if not _find_and_enable(("ao", "ambient", "extratex")):
            vex = _require_callable(rt, "VRayExtraTex", "Chaos V-Ray is not installed.")
            vdirt = _require_callable(rt, "VRayDirt", "Chaos V-Ray is not installed.")
            el = vex()
            el.elementName = "VRayAO"
            el.texture = vdirt()
            re_mgr.addRenderElement(el)
            changed.append("VRayAO")
        if not _find_and_enable(("wirecolor",)):
            cls = _require_callable(rt, "VRayWireColor", "Chaos V-Ray is not installed.")
            el = cls()
            el.elementName = "VRayWireColor"
            re_mgr.addRenderElement(el)
            changed.append("VRayWireColor")
        return changed

    raise RuntimeError("Setup Passes is available for Corona and V-Ray sources.")


def _find_vray_channel_index(num_channels: int, keywords: Tuple[str, ...]) -> Optional[int]:
    rt = _get_rt()
    get_name = getattr(rt, "vrayVFBGetChannelName", None)
    if get_name is None:
        return None
    for idx in range(1, num_channels + 1):
        try:
            ch_name = str(get_name(idx) or "").strip().lower()
        except Exception:
            continue
        if any(k in ch_name for k in keywords):
            return idx
    return None


def grab_vray(cache_dir: str, channel_name: str = "Current VFB view") -> GrabResult:
    """Capture the V-Ray VFB view or Flat Base (Diffuse × AO) and Alpha channel."""
    rt = _get_rt()
    vfb_ctl = _require_callable(rt, "vfbControl", "Chaos V-Ray is not installed.")
    raw_path, alpha_path = _prepare_grab_paths(cache_dir)

    num_channels = 0
    get_num = getattr(rt, "vrayVFBGetNumChannels", None)
    if callable(get_num):
        try:
            raw_n = get_num()
            num_channels = int(raw_n) if raw_n is not None else 0
        except Exception:
            num_channels = 0

    if channel_name == "Flat Base (Diffuse × AO)":
        if num_channels <= 0:
            raise RuntimeError("V-Ray VFB has no rendered channels. Render a frame first.")
        get_bmp = _require_callable(rt, "vrayVFBGetChannelBitmap", "V-Ray VFB bitmap API unavailable.")
        diff_idx = _find_vray_channel_index(num_channels, ("vraydiffusefilter", "diffuse"))
        if diff_idx is None:
            raise RuntimeError("No V-Ray Diffuse channel found in VFB. Click Setup Passes and render first.")
        diff_bmp = get_bmp(diff_idx)
        if diff_bmp is None or not _save_max_bitmap(diff_bmp, raw_path):
            raise RuntimeError("Failed to read V-Ray Diffuse channel bitmap.")
        img = QtGui.QImage(raw_path)
        if img.isNull():
            raise RuntimeError("V-Ray Diffuse channel image is empty.")

        ao_idx = _find_vray_channel_index(num_channels, ("vrayao", "ambient", "ao", "extratex"))
        if ao_idx is not None:
            img = _apply_ao_to_raw(img, raw_path, get_bmp(ao_idx), cache_dir)
    else:
        try:
            vfb_ctl(rt.Name("saveimage"), raw_path)
        except Exception as exc:
            raise RuntimeError(f"Failed to grab from V-Ray VFB: {exc}") from exc
        if not os.path.isfile(raw_path) or os.path.getsize(raw_path) == 0:
            raise RuntimeError("Nothing to grab from V-Ray VFB. Render a frame first.")
        img = QtGui.QImage(raw_path)

    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        raise RuntimeError("V-Ray VFB image is empty. Render a frame first.")

    found_alpha: Optional[str] = None
    alpha_img: Optional[QtGui.QImage] = None
    if num_channels > 0 and callable(getattr(rt, "vrayVFBGetChannelBitmap", None)):
        alpha_idx = _find_vray_channel_index(num_channels, ("alpha",))
        if alpha_idx is not None:
            try:
                bmp = rt.vrayVFBGetChannelBitmap(alpha_idx)
                if bmp is not None and _save_max_bitmap(bmp, alpha_path):
                    candidate = QtGui.QImage(alpha_path)
                    if not candidate.isNull():
                        found_alpha = alpha_path
                        alpha_img = candidate
            except Exception as exc:
                print(f"[Portal AI] Could not read V-Ray Alpha channel: {exc}")

    return GrabResult(
        raw_path=raw_path,
        alpha_path=found_alpha,
        width=img.width(),
        height=img.height(),
        source="V-Ray",
        channel=channel_name,
        raw_image=img,
        alpha_image=alpha_img,
    )


def _get_corona_fp():
    rt = _get_rt()
    cr = getattr(rt, "CoronaRenderer", None)
    fp = getattr(cr, "CoronaFp", None) if cr is not None else None
    if fp is None:
        raise RuntimeError("Chaos Corona interface (CoronaRenderer.CoronaFp) is not available.")
    return fp


def grab_corona(cache_dir: str, channel_index: int, channel_name: str) -> GrabResult:
    """Capture Beauty, Flat Base (SourceColor × AO), or a named Render Element from Corona VFB."""
    rt = _get_rt()
    raw_path, alpha_path = _prepare_grab_paths(cache_dir)
    corona_fp = _get_corona_fp()

    re_mgr = rt.maxOps.getCurRenderElementMgr()
    if channel_name != "Beauty (tone mapped)" and re_mgr is not None:
        try:
            if not bool(re_mgr.GetElementsActive()):
                raise RuntimeError(
                    "Render Elements are disabled in Render Setup. Enable Render Elements and render first."
                )
        except AttributeError:
            pass

    elements = _list_scene_render_elements(include_disabled=False)

    if channel_name == CORONA_FLAT_BASE_LABEL:
        src_idx = next((idx for idx, n, _ in elements if "sourcecolor" in n.lower()), None)
        if src_idx is None:
            raise RuntimeError(
                "No enabled CShading_SourceColor render element found. Click Setup Passes and render first."
            )
        bmp = corona_fp.getVfbContent(src_idx + 2, False, False)
        if bmp is None or not _save_max_bitmap(bmp, raw_path):
            raise RuntimeError("Failed to grab CShading_SourceColor from Corona VFB.")
        img = QtGui.QImage(raw_path)
        if img.isNull():
            raise RuntimeError("CShading_SourceColor image is empty.")

        ao_idx = next(
            (idx for idx, n, _ in elements if any(k in n.lower() for k in ("ao", "ambient"))),
            None,
        )
        if ao_idx is not None:
            img = _apply_ao_to_raw(
                img, raw_path, corona_fp.getVfbContent(ao_idx + 2, False, False), cache_dir
            )
    else:
        if channel_name == "Beauty (tone mapped)" or channel_index <= 0:
            corona_idx = 0
        else:
            matched = next((idx for idx, n, _ in elements if n == channel_name), None)
            if matched is None:
                raise RuntimeError(f"Enabled render element '{channel_name}' not found. Click Refresh.")
            corona_idx = matched + 2

        try:
            bmp = corona_fp.getVfbContent(corona_idx, True, False)
        except Exception as exc:
            raise RuntimeError(f"Corona VFB grab failed: {exc}") from exc

        if bmp is None or not _save_max_bitmap(bmp, raw_path):
            raise RuntimeError(
                f"Nothing to grab from Corona VFB for '{channel_name}'. Render a frame first."
            )
        img = QtGui.QImage(raw_path)

    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        raise RuntimeError("Corona VFB image is empty. Render a frame first.")

    found_alpha: Optional[str] = None
    alpha_img: Optional[QtGui.QImage] = None
    try:
        alpha_bmp = corona_fp.getVfbContent(1, False, False)
        if alpha_bmp is not None and _save_max_bitmap(alpha_bmp, alpha_path):
            candidate = QtGui.QImage(alpha_path)
            if not candidate.isNull():
                found_alpha = alpha_path
                alpha_img = candidate
    except Exception as exc:
        print(f"[Portal AI] Could not read Corona Alpha channel: {exc}")

    return GrabResult(
        raw_path=raw_path,
        alpha_path=found_alpha,
        width=img.width(),
        height=img.height(),
        source="Corona",
        channel=channel_name,
        raw_image=img,
        alpha_image=alpha_img,
    )


def grab_wirecolor_pass(source: str, cache_dir: str) -> str:
    """Grab a WireColor / ID render element from V-Ray or Corona for object masking."""
    rt = _get_rt()
    os.makedirs(cache_dir, exist_ok=True)
    wire_path = os.path.join(cache_dir, "wirecolor_temp.png")
    if os.path.isfile(wire_path):
        try:
            os.remove(wire_path)
        except OSError:
            pass

    if source == "Corona":
        corona_fp = _get_corona_fp()
        elements = _list_scene_render_elements(include_disabled=False)
        wire_idx = next(
            (idx for idx, n, _ in elements if any(k in n.lower() for k in ("wirecolor", "cmasking_id"))),
            None,
        )
        if wire_idx is None:
            raise RuntimeError(
                "No enabled CMasking_WireColor or CMasking_ID pass found. Click Setup Passes and render first."
            )
        bmp = corona_fp.getVfbContent(wire_idx + 2, False, False)
        if bmp is None or not _save_max_bitmap(bmp, wire_path):
            raise RuntimeError("WireColor pass is empty. Render a frame first.")
        return wire_path

    if source == "V-Ray":
        get_num = _require_callable(rt, "vrayVFBGetNumChannels", "Chaos V-Ray is not installed.")
        get_bmp = _require_callable(rt, "vrayVFBGetChannelBitmap", "V-Ray VFB bitmap API unavailable.")
        raw_n = get_num()
        num_channels = int(raw_n) if raw_n is not None else 0
        if num_channels <= 0:
            raise RuntimeError("V-Ray VFB has no rendered channels. Render a frame first.")
        wire_idx = _find_vray_channel_index(
            num_channels, ("wirecolor", "cryptomatte", "multimatte")
        )
        if wire_idx is None:
            raise RuntimeError(
                "No VRayWireColor, Cryptomatte, or MultiMatte channel found. Click Setup Passes and render first."
            )
        bmp = get_bmp(wire_idx)
        if bmp is None or not _save_max_bitmap(bmp, wire_path):
            raise RuntimeError("V-Ray WireColor channel is empty.")
        return wire_path

    if source == "Viewport":
        _, objid_img = _grab_clean_viewport_passes(
            rt,
            cache_dir,
            with_contours=False,
            force_flat=False,
            crop_safe=True,
            only_objid=True,
        )
        if objid_img is None or objid_img.isNull() or not objid_img.save(wire_path, "PNG"):
            raise RuntimeError("Failed to capture Viewport Object-ID WireColor pass.")
        return wire_path

    raise RuntimeError("WireColor mask picker requires V-Ray, Corona, or Viewport source.")


def crop_to_aspect_ratio(
    image: QtGui.QImage, target_w: int, target_h: int
) -> QtGui.QImage:
    """Center-crop image to match target_w:target_h aspect ratio."""
    if image.isNull() or target_w <= 0 or target_h <= 0:
        return image
    w, h = image.width(), image.height()
    if w <= 0 or h <= 0:
        return image
    src_ratio = w / float(h)
    dst_ratio = target_w / float(target_h)
    if abs(src_ratio - dst_ratio) < 1e-4:
        return image
    if src_ratio > dst_ratio:
        new_w = max(1, int(round(h * dst_ratio)))
        new_h = h
    else:
        new_w = w
        new_h = max(1, int(round(w / dst_ratio)))
    x = max(0, (w - new_w) // 2)
    y = max(0, (h - new_h) // 2)
    return image.copy(x, y, new_w, new_h)


def _get_effective_render_aspect_size(rt) -> Tuple[int, int]:
    """Return effective (width, height) for Safe Frame aspect, honoring Corona Camera overrides."""
    rw = float(getattr(rt, "renderWidth", 1) or 1)
    rh = float(getattr(rt, "renderHeight", 1) or 1)
    try:
        cam = rt.viewport.getCamera()
    except Exception:
        cam = None
    if cam is not None:
        try:
            if bool(getattr(cam, "overrideResolutionEnable", False)):
                ow = float(getattr(cam, "overrideResolutionWidth", 0) or 0)
                oh = float(getattr(cam, "overrideResolutionHeight", 0) or 0)
                if ow > 0 and oh > 0:
                    rw, rh = ow, oh
        except Exception:
            pass
    try:
        pixel_aspect = float(getattr(rt, "renderPixelAspect", 1.0) or 1.0)
    except Exception:
        pixel_aspect = 1.0
    if pixel_aspect > 0 and abs(pixel_aspect - 1.0) > 1e-4:
        return max(1, int(round(rw * pixel_aspect * 1000.0))), max(1, int(round(rh * 1000.0)))
    return max(1, int(round(rw))), max(1, int(round(rh)))


def _safe_frame_border_px(rt, image: Optional[QtGui.QImage]) -> int:
    """Estimate Safe Frame outline thickness in physical pixels (2..4 px)."""
    if image is None or image.isNull() or image.width() <= 0:
        return 3
    try:
        gw_win_w = int(rt.gw.getWinSizeX())
    except Exception:
        gw_win_w = 0
    if gw_win_w <= 0:
        return 3
    scale = image.width() / float(gw_win_w)
    return max(2, min(4, int(math.ceil(scale * 1.5))))


def _crop_to_safe_frame(
    image: QtGui.QImage,
    target_w: int,
    target_h: int,
    border_px: int = 3,
) -> QtGui.QImage:
    """Crop image to Safe Frame aspect ratio and trim the yellow Safe Frame outline."""
    cropped = crop_to_aspect_ratio(image, target_w, target_h)
    if cropped.isNull():
        return cropped
    pad = max(0, int(border_px))
    if pad > 0 and cropped.width() > pad * 2 + 16 and cropped.height() > pad * 2 + 16:
        cropped = cropped.copy(pad, pad, cropped.width() - pad * 2, cropped.height() - pad * 2)
        cropped = crop_to_aspect_ratio(cropped, target_w, target_h)
    return cropped


def _qt_edge_map(img: QtGui.QImage, target_size: QtCore.QSize) -> QtGui.QImage:
    """Compute 1px forward-difference edge magnitude via C++ QPainter (zero NumPy)."""
    src = (
        img
        if img.size() == target_size
        else img.scaled(target_size, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
    ).convertToFormat(QtGui.QImage.Format_RGB32)
    w, h = src.width(), src.height()

    dx = src.copy()
    p = QtGui.QPainter(dx)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Difference)
    p.drawImage(-1, 0, src)
    p.fillRect(w - 1, 0, 1, h, QtGui.QColor(0, 0, 0))
    p.end()

    dy = src.copy()
    p = QtGui.QPainter(dy)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Difference)
    p.drawImage(0, -1, src)
    p.fillRect(0, h - 1, w, 1, QtGui.QColor(0, 0, 0))
    p.end()

    p = QtGui.QPainter(dx)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
    p.drawImage(0, 0, dy)
    p.end()
    return dx


def _qt_edges_to_overlay(
    edge_rgb: QtGui.QImage,
    *,
    strength: float,
    threshold: float,
    contrast: float,
    thickness: int,
    line_rgb: Tuple[int, int, int],
) -> QtGui.QImage:
    """Map an RGB edge magnitude image into a tinted Indexed8 alpha overlay via LUT."""
    w, h = edge_rgb.width(), edge_rgb.height()
    t = max(1, min(10, int(thickness)))
    if t >= 2 and w >= 2 and h >= 2:
        neg = (t - 1) // 2
        pos = t // 2
        # Separable 1D horizontal then vertical max dilation (fast C++ QPainter)
        h_dil = edge_rgb.copy()
        p = QtGui.QPainter(h_dil)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
        for dx_off in range(-neg, pos + 1):
            if dx_off != 0:
                p.drawImage(dx_off, 0, edge_rgb)
        p.end()
        v_dil = h_dil.copy()
        p = QtGui.QPainter(v_dil)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
        for dy_off in range(-neg, pos + 1):
            if dy_off != 0:
                p.drawImage(0, dy_off, h_dil)
        p.end()
        edge_rgb = v_dil

    gray = edge_rgb.convertToFormat(QtGui.QImage.Format_Grayscale8)
    # Grayscale luminance attenuates single-channel jumps relative to RGB channel-max
    t_eff = max(0.0, float(threshold) * 0.55)
    r_eff = max(1.0, float(contrast) * 0.55)
    s_clamped = max(0.0, min(1.0, float(strength)))
    lr, lg, lb = line_rgb
    lut = [
        QtGui.qRgba(
            lr,
            lg,
            lb,
            int(round(max(0.0, min(1.0, (v - t_eff) / r_eff)) * s_clamped * 255.0)),
        )
        for v in range(256)
    ]

    bpl = gray.bytesPerLine()
    raw = bytes(qimage_readonly_view(gray))[: bpl * h]
    overlay = QtGui.QImage(raw, w, h, bpl, QtGui.QImage.Format_Indexed8).copy()
    overlay.setColorTable(lut)
    return overlay


def _composite_flat_with_contours_qt(
    rgb_img: QtGui.QImage,
    objid_img: Optional[QtGui.QImage],
    clay_img: Optional[QtGui.QImage],
    *,
    id_strength: float,
    clay_strength: float,
    id_threshold: float,
    id_contrast: float,
    thickness: int,
    line_color_hex: str,
) -> QtGui.QImage:
    """Pure-Qt C++ fallback for contour compositing on 3ds Max installs without NumPy."""
    size = rgb_img.size()
    line_rgb = _parse_hex_rgb(line_color_hex)
    out = rgb_img.convertToFormat(QtGui.QImage.Format_ARGB32_Premultiplied)
    p = QtGui.QPainter(out)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
    try:
        if objid_img is not None and not objid_img.isNull() and float(id_strength) > 0.0:
            id_edges = _qt_edge_map(objid_img, size)
            p.drawImage(
                0,
                0,
                _qt_edges_to_overlay(
                    id_edges,
                    strength=id_strength,
                    threshold=id_threshold,
                    contrast=id_contrast,
                    thickness=thickness,
                    line_rgb=line_rgb,
                ),
            )
        if clay_img is not None and not clay_img.isNull() and float(clay_strength) > 0.0:
            clay_edges = _qt_edge_map(clay_img, size)
            p.drawImage(
                0,
                0,
                _qt_edges_to_overlay(
                    clay_edges,
                    strength=clay_strength,
                    threshold=11.0,
                    contrast=28.0,
                    thickness=thickness,
                    line_rgb=line_rgb,
                ),
            )
    finally:
        p.end()
    return out.convertToFormat(QtGui.QImage.Format_RGB888)


def composite_flat_with_contours(
    flat_img: QtGui.QImage,
    objid_img: Optional[QtGui.QImage],
    clay_img: Optional[QtGui.QImage],
    *,
    id_strength: float = 0.72,
    clay_strength: float = 0.55,
    id_threshold: float = 8.0,
    id_contrast: float = 26.0,
    thickness: int = 1,
    line_color_hex: str = "#202026",
) -> QtGui.QImage:
    """Composite crisp 1px hairline architectural contours onto a clean flat viewport color image.

    Uses 1-pixel forward differences (avoiding double-wide 3x3 Sobel thickening) from:
      - objid_img: flat object-color pass for exact object silhouette boundaries
      - clay_img: uniform clay pass for internal 3D creases and corners without texture noise
    """
    if flat_img.isNull():
        raise ValueError("Flat viewport image is null.")
    if objid_img is None and clay_img is None:
        return flat_img.convertToFormat(QtGui.QImage.Format_RGB888)

    rgb_img = flat_img.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h = rgb_img.width(), rgb_img.height()
    if w < 2 or h < 2:
        return rgb_img

    if not _HAS_NUMPY:
        return _composite_flat_with_contours_qt(
            rgb_img,
            objid_img,
            clay_img,
            id_strength=id_strength,
            clay_strength=clay_strength,
            id_threshold=id_threshold,
            id_contrast=id_contrast,
            thickness=thickness,
            line_color_hex=line_color_hex,
        )

    def _to_rgb_i16(img: QtGui.QImage) -> "np.ndarray":
        scaled = (
            img
            if img.size() == rgb_img.size()
            else img.scaled(rgb_img.size(), QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
        ).convertToFormat(QtGui.QImage.Format_RGB888)
        st = scaled.bytesPerLine()
        return (
            np.frombuffer(qimage_readonly_view(scaled), dtype=np.uint8)
            .reshape((h, st))[:, : w * 3]
            .reshape((h, w, 3))
            .astype(np.int16)
        )

    def _fwd_diff_1px(arr_i16: "np.ndarray") -> "np.ndarray":
        mag = np.zeros((h, w), dtype=np.float32)
        if arr_i16.ndim == 3:
            dx = np.max(np.abs(arr_i16[:, 1:, :] - arr_i16[:, :-1, :]), axis=2).astype(np.float32)
            dy = np.max(np.abs(arr_i16[1:, :, :] - arr_i16[:-1, :, :]), axis=2).astype(np.float32)
            mag[:, :-1] = dx
            mag[:-1, :] = np.maximum(mag[:-1, :], dy)
        else:
            dx = np.abs(arr_i16[:, 1:] - arr_i16[:, :-1]).astype(np.float32)
            dy = np.abs(arr_i16[1:, :] - arr_i16[:-1, :]).astype(np.float32)
            mag[:, :-1] = dx
            mag[:-1, :] = np.maximum(mag[:-1, :], dy)
        return mag

    contour = np.zeros((h, w), dtype=np.float32)

    strength = max(0.0, min(1.0, float(id_strength)))
    thresh = max(0.0, float(id_threshold))
    ramp = max(1.0, float(id_contrast))

    if objid_img is not None and not objid_img.isNull():
        id_mag = _fwd_diff_1px(_to_rgb_i16(objid_img))
        id_thin = np.clip((id_mag - thresh) / ramp, 0.0, 1.0)
        contour = np.maximum(contour, id_thin * strength)

    if clay_img is not None and not clay_img.isNull():
        clay_rgb = _to_rgb_i16(clay_img).astype(np.int32)
        clay_lum = (
            (306 * clay_rgb[:, :, 0] + 601 * clay_rgb[:, :, 1] + 117 * clay_rgb[:, :, 2]) >> 10
        ).astype(np.int16)
        clay_mag = _fwd_diff_1px(clay_lum)
        clay_thin = np.clip((clay_mag - 11.0) / 28.0, 0.0, 1.0)
        contour = np.maximum(contour, clay_thin * float(clay_strength))

    contour = np.clip(contour, 0.0, 1.0)
    t = max(1, min(10, int(thickness)))
    if t >= 2 and h >= 2 and w >= 2:
        neg = (t - 1) // 2
        pos = t // 2
        # Separable 1D horizontal then vertical max dilation (centered for t>=3; +1 for t==2)
        h_dil = contour.copy()
        for k in range(1, pos + 1):
            if k < w:
                h_dil[:, k:] = np.maximum(h_dil[:, k:], contour[:, :-k])
        for k in range(1, neg + 1):
            if k < w:
                h_dil[:, :-k] = np.maximum(h_dil[:, :-k], contour[:, k:])
        v_dil = h_dil.copy()
        for k in range(1, pos + 1):
            if k < h:
                v_dil[k:, :] = np.maximum(v_dil[k:, :], h_dil[:-k, :])
        for k in range(1, neg + 1):
            if k < h:
                v_dil[:-k, :] = np.maximum(v_dil[:-k, :], h_dil[k:, :])
        contour = v_dil

    r_stride = rgb_img.bytesPerLine()
    out_buf = np.array(
        np.frombuffer(qimage_readonly_view(rgb_img), dtype=np.uint8)
        .reshape((h, r_stride))[:, : w * 3]
        .reshape((h, w, 3)),
        copy=True,
    )
    r_c, g_c, b_c = _parse_hex_rgb(line_color_hex)
    line_col = np.array([r_c, g_c, b_c], dtype=np.float32)
    blended = out_buf.astype(np.float32) * (1.0 - contour[..., None]) + line_col * contour[..., None]
    out_buf[:, :, :] = np.clip(blended, 0.0, 255.0).astype(np.uint8)
    out_c = np.ascontiguousarray(out_buf)
    return QtGui.QImage(out_c.data, w, h, w * 3, QtGui.QImage.Format_RGB888).copy()


def _grab_clean_viewport_passes(
    rt,
    cache_dir: str,
    *,
    with_contours: bool,
    force_flat: bool,
    crop_safe: bool,
    only_objid: bool = False,
    settings: Optional[ContourSettings] = None,
    out_passes: Optional[Dict[str, Optional[QtGui.QImage]]] = None,
) -> Tuple[Optional[QtGui.QImage], Optional[QtGui.QImage]]:
    """Non-destructively capture clean UI-free Nitrous viewport passes.

    When force_flat is False ('Clean + Contours (Fast)'), we NEVER switch VisualStyleMode
    away from the viewport's current shading mode—avoiding 3ds Max's ~12s Corona/Realistic
    shader recompile—and extract both object silhouettes AND 3D creases from a single fast
    Shaded Object-ID pass (~0.5-1.0s total).
    """
    active_vp = int(rt.viewport.activeViewport or 0)
    if active_vp <= 0:
        raise RuntimeError("No active 3ds Max viewport found.")

    vws = rt.NitrousGraphicsManager.GetActiveViewportSetting()
    if vws is None:
        raise RuntimeError(
            "Active viewport is not a standard Nitrous 3D viewport. Click a 3D viewport and try again."
        )

    try:
        open_heads = list(rt.execute("for o in helpers where isOpenGroupHead o collect o") or [])
    except Exception:
        open_heads = []

    has_vbm = hasattr(rt, "ViewportButtonMgr")
    prev_vbm = bool(rt.ViewportButtonMgr.EnableButtons) if has_vbm else None
    has_viewcube = hasattr(rt, "ViewCubeOps")
    try:
        prev_viewcube = bool(rt.ViewCubeOps.Visibility) if has_viewcube else None
    except Exception:
        prev_viewcube = None
    has_maxops_axis = hasattr(rt, "maxOps") and hasattr(rt.maxOps, "showWorldAxis")
    try:
        prev_world_axis = bool(rt.maxOps.showWorldAxis) if has_maxops_axis else None
    except Exception:
        prev_world_axis = None
    has_prefs_gizmo = hasattr(rt, "preferences") and hasattr(rt.preferences, "useTransformGizmos")
    try:
        prev_transform_gizmo = bool(rt.preferences.useTransformGizmos) if has_prefs_gizmo else None
    except Exception:
        prev_transform_gizmo = None
    prev_safe_frames = bool(rt.displaySafeFrames)
    enabled_safe_frames_temp = False

    saved = {
        "visual_style": vws.VisualStyleMode,
        "edged_faces": vws.ShowEdgedFacesEnabled,
        "sel_brackets": vws.ShowSelectionBracketsEnabled,
        "shade_sel_faces": vws.ShadeSelectedFacesEnabled,
        "shade_sel_objs": vws.ShadeSelectedObjectsEnabled,
        "shadows": vws.ShadowsEnabled,
        "ao": vws.AmbientOcclusionEnabled,
        "highlight": vws.ShowHighlightEnabled,
        "light_opt": vws.LightOption,
        "def_light_mode": vws.DefaultLightMode,
        "disp_shaded": rt.displayColor.shaded,
        "grid": bool(rt.viewport.getGridVisibility(active_vp)),
        "hide_lights": bool(rt.hideByCategory.lights),
        "hide_cameras": bool(rt.hideByCategory.cameras),
        "hide_helpers": bool(rt.hideByCategory.helpers),
        "hide_shapes": bool(rt.hideByCategory.shapes),
        "hide_spacewarps": bool(rt.hideByCategory.spacewarps),
        "selection": list(rt.selection),
        "open_heads_hidden": [(o, bool(o.isHidden)) for o in open_heads],
    }

    # Use uncompressed .bmp for temp passes (50x faster disk I/O than PNG compression)
    p_color = os.path.join(cache_dir, "_vp_clean_color.bmp")
    p_objid = os.path.join(cache_dir, "_vp_clean_objid.bmp")

    def _capture_pass(out_path: str) -> QtGui.QImage:
        rt.redrawViews()
        dib = rt.viewport.getViewportDib(captureAlpha=False)
        if dib is None:
            raise RuntimeError("viewport.getViewportDib returned None.")
        if not _save_max_bitmap(dib, out_path):
            raise RuntimeError(f"Failed to save viewport pass: {os.path.basename(out_path)}")
        img = QtGui.QImage(out_path)
        if img.isNull():
            raise RuntimeError(f"Captured viewport pass is empty: {os.path.basename(out_path)}")
        return img

    def _safe_restore(fn) -> None:
        try:
            fn()
        except Exception:
            pass

    @contextmanager
    def _redraw_disabled() -> Iterator[None]:
        disabled = False
        try:
            rt.disableSceneRedraw()
            disabled = True
        except Exception:
            pass
        try:
            yield
        finally:
            if disabled:
                _safe_restore(rt.enableSceneRedraw)

    cfg = settings or ContourSettings()
    color_img: Optional[QtGui.QImage] = None
    objid_img: Optional[QtGui.QImage] = None
    visual_style_changed = False

    import pymxs  # type: ignore

    try:
        with pymxs.undo(False):
            with _redraw_disabled():
                if has_vbm:
                    rt.ViewportButtonMgr.EnableButtons = False
                if prev_viewcube is not None:
                    _safe_restore(lambda: setattr(rt.ViewCubeOps, "Visibility", False))
                if prev_world_axis is not None:
                    _safe_restore(lambda: setattr(rt.maxOps, "showWorldAxis", False))
                if prev_transform_gizmo is not None:
                    _safe_restore(lambda: setattr(rt.preferences, "useTransformGizmos", False))
                if crop_safe and not prev_safe_frames:
                    try:
                        rt.displaySafeFrames = True
                        enabled_safe_frames_temp = True
                    except Exception:
                        enabled_safe_frames_temp = False
                rt.viewport.setGridVisibility(active_vp, False)
                vws.ShowSelectionBracketsEnabled = False
                vws.ShadeSelectedFacesEnabled = False
                vws.ShadeSelectedObjectsEnabled = False
                vws.ShowEdgedFacesEnabled = False
                rt.hideByCategory.lights = True
                rt.hideByCategory.cameras = True
                rt.hideByCategory.helpers = True
                rt.hideByCategory.shapes = not bool(cfg.keep_splines)
                rt.hideByCategory.spacewarps = True
                rt.clearSelection()
                for o in open_heads:
                    o.isHidden = True

                vws.LightOption = rt.Name("DefaultLight")
                vws.DefaultLightMode = rt.Name("TwoLights")
                vws.ShadowsEnabled = False
                vws.AmbientOcclusionEnabled = False
                vws.ShowHighlightEnabled = False

            if only_objid:
                rt.displayColor.shaded = rt.Name("object")
                vws.VisualStyleMode = rt.Name("ConsistentColors")
                visual_style_changed = True
                objid_img = _capture_pass(p_objid)
            else:
                if with_contours and not force_flat:
                    # Fast path: stay in current shaded VisualStyleMode (zero 12s shader recompile!)
                    vws.AmbientOcclusionEnabled = bool(cfg.viewport_ao)
                    rt.displayColor.shaded = rt.Name("material")
                    color_img = _capture_pass(p_color)
                    vws.AmbientOcclusionEnabled = False
                    if cfg.silhouettes_only:
                        vws.VisualStyleMode = rt.Name("ConsistentColors")
                        visual_style_changed = True
                    rt.displayColor.shaded = rt.Name("object")
                    objid_img = _capture_pass(p_objid)
                else:
                    if with_contours:
                        vws.AmbientOcclusionEnabled = False
                        if cfg.silhouettes_only:
                            vws.VisualStyleMode = rt.Name("ConsistentColors")
                            visual_style_changed = True
                        rt.displayColor.shaded = rt.Name("object")
                        objid_img = _capture_pass(p_objid)
                    vws.AmbientOcclusionEnabled = bool(cfg.viewport_ao)
                    rt.displayColor.shaded = rt.Name("material")
                    vws.VisualStyleMode = rt.Name("ConsistentColors")
                    visual_style_changed = True
                    color_img = _capture_pass(p_color)
    finally:
        with pymxs.undo(False):
            with _redraw_disabled():
                if has_vbm and prev_vbm is not None:
                    _safe_restore(lambda: setattr(rt.ViewportButtonMgr, "EnableButtons", prev_vbm))
                if prev_viewcube is not None:
                    _safe_restore(lambda: setattr(rt.ViewCubeOps, "Visibility", prev_viewcube))
                if prev_world_axis is not None:
                    _safe_restore(lambda: setattr(rt.maxOps, "showWorldAxis", prev_world_axis))
                if prev_transform_gizmo is not None:
                    _safe_restore(
                        lambda: setattr(rt.preferences, "useTransformGizmos", prev_transform_gizmo)
                    )
                if enabled_safe_frames_temp:
                    _safe_restore(lambda: setattr(rt, "displaySafeFrames", prev_safe_frames))
                if visual_style_changed:
                    _safe_restore(lambda: setattr(vws, "VisualStyleMode", saved["visual_style"]))
                for attr, key in (
                    ("ShowEdgedFacesEnabled", "edged_faces"),
                    ("ShowSelectionBracketsEnabled", "sel_brackets"),
                    ("ShadeSelectedFacesEnabled", "shade_sel_faces"),
                    ("ShadeSelectedObjectsEnabled", "shade_sel_objs"),
                    ("ShadowsEnabled", "shadows"),
                    ("AmbientOcclusionEnabled", "ao"),
                    ("ShowHighlightEnabled", "highlight"),
                    ("LightOption", "light_opt"),
                    ("DefaultLightMode", "def_light_mode"),
                ):
                    _safe_restore(lambda a=attr, k=key: setattr(vws, a, saved[k]))
                _safe_restore(lambda: setattr(rt.displayColor, "shaded", saved["disp_shaded"]))
                _safe_restore(lambda: rt.viewport.setGridVisibility(active_vp, saved["grid"]))
                for attr, key in (
                    ("lights", "hide_lights"),
                    ("cameras", "hide_cameras"),
                    ("helpers", "hide_helpers"),
                    ("shapes", "hide_shapes"),
                    ("spacewarps", "hide_spacewarps"),
                ):
                    _safe_restore(lambda a=attr, k=key: setattr(rt.hideByCategory, a, saved[k]))
                for o, was_hidden in saved["open_heads_hidden"]:
                    _safe_restore(lambda obj=o, wh=was_hidden: setattr(obj, "isHidden", wh))
                if saved["selection"]:
                    _safe_restore(lambda: rt.select(saved["selection"]))
        _safe_restore(rt.redrawViews)
        for tmp_p in (p_color, p_objid):
            try:
                if os.path.isfile(tmp_p):
                    os.remove(tmp_p)
            except OSError:
                pass

    if crop_safe:
        rw, rh = _get_effective_render_aspect_size(rt)
        safe_frames_were_on = prev_safe_frames or enabled_safe_frames_temp
        border_px = _safe_frame_border_px(rt, color_img or objid_img) if safe_frames_were_on else 0
        if color_img is not None:
            color_img = _crop_to_safe_frame(color_img, rw, rh, border_px=border_px)
        if objid_img is not None:
            objid_img = _crop_to_safe_frame(objid_img, rw, rh, border_px=border_px)

    if out_passes is not None:
        out_passes["color"] = color_img
        out_passes["objid"] = objid_img

    if only_objid or color_img is None:
        return None, objid_img

    if with_contours:
        result_img = composite_flat_with_contours(
            color_img,
            objid_img,
            None,
            id_strength=cfg.strength,
            id_threshold=cfg.threshold,
            id_contrast=cfg.contrast,
            thickness=cfg.thickness,
            line_color_hex=cfg.color_hex,
        )
    else:
        result_img = color_img.convertToFormat(QtGui.QImage.Format_RGB888)

    return result_img, objid_img


def grab_viewport(
    cache_dir: str,
    channel_name: str = "Clean + Contours (Fast)",
    contour_settings: Optional[ContourSettings] = None,
) -> GrabResult:
    """Capture the active 3ds Max viewport (Clean + Contours or standard viewport)."""
    rt = _get_rt()
    raw_path, _ = _prepare_grab_paths(cache_dir)

    active_vp = int(rt.viewport.activeViewport or 0)
    if active_vp <= 0:
        raise RuntimeError("No active 3ds Max viewport found.")

    if channel_name in (
        "Clean + Contours (Fast)",
        "Clean Flat + Contours",
        "Clean Flat (No Contours)",
    ):
        with_contours = channel_name != "Clean Flat (No Contours)"
        raw_passes: Dict[str, Optional[QtGui.QImage]] = {}
        img, _ = _grab_clean_viewport_passes(
            rt,
            cache_dir,
            with_contours=with_contours,
            force_flat=(channel_name != "Clean + Contours (Fast)"),
            crop_safe=True,
            settings=contour_settings,
            out_passes=raw_passes,
        )
        if img is None or img.isNull():
            raise RuntimeError("Failed to capture clean viewport image.")
        if is_blank_or_black_image(img):
            raise RuntimeError(
                "Viewport capture is completely black — make sure 3ds Max is not minimized and a 3D viewport is visible."
            )
        if img.hasAlphaChannel():
            img = img.convertToFormat(QtGui.QImage.Format_RGB888)
        if not img.save(raw_path, "PNG"):
            raise RuntimeError("Failed to save clean viewport capture to PNG.")
        return GrabResult(
            raw_path=raw_path,
            alpha_path=None,
            width=img.width(),
            height=img.height(),
            source="Viewport",
            channel=channel_name,
            raw_image=img,
            alpha_image=None,
            vp_color_pass=raw_passes.get("color") if with_contours else None,
            vp_objid_pass=raw_passes.get("objid") if with_contours else None,
        )

    crop_safe = channel_name == "Active Viewport (Safe Frame)"
    tmp_bmp_path = os.path.join(cache_dir, "_vp_active_tmp.bmp")
    prev_safe_frames = bool(getattr(rt, "displaySafeFrames", False))
    enabled_safe_frames_temp = False
    try:
        if crop_safe and not prev_safe_frames:
            try:
                rt.displaySafeFrames = True
                enabled_safe_frames_temp = True
                rt.redrawViews()
            except Exception:
                enabled_safe_frames_temp = False
        bmp = rt.gw.getViewportDib(captureAlpha=False)
        if bmp is None:
            raise RuntimeError("gw.getViewportDib returned None.")
        if not _save_max_bitmap(bmp, tmp_bmp_path):
            raise RuntimeError("Failed to save viewport capture.")
        img = QtGui.QImage(tmp_bmp_path)
    finally:
        if enabled_safe_frames_temp:
            try:
                rt.displaySafeFrames = prev_safe_frames
                rt.redrawViews()
            except Exception:
                pass
        if os.path.isfile(tmp_bmp_path):
            try:
                os.remove(tmp_bmp_path)
            except OSError:
                pass

    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        raise RuntimeError("Viewport capture image is empty.")
    if is_blank_or_black_image(img):
        raise RuntimeError(
            "Viewport capture is completely black — make sure 3ds Max is not minimized and a 3D viewport is visible."
        )

    # Force opaque RGB888 so Nitrous never produces alpha=0 checkerboard when Background is OFF
    if img.hasAlphaChannel():
        img = img.convertToFormat(QtGui.QImage.Format_RGB888)

    if crop_safe:
        rw, rh = _get_effective_render_aspect_size(rt)
        safe_frames_were_on = prev_safe_frames or enabled_safe_frames_temp
        border_px = _safe_frame_border_px(rt, img) if safe_frames_were_on else 0
        cropped = _crop_to_safe_frame(img, rw, rh, border_px=border_px)
        if not cropped.isNull() and cropped.size() != img.size():
            img = cropped

    if not img.save(raw_path, "PNG"):
        raise RuntimeError("Failed to save viewport capture to PNG.")

    return GrabResult(
        raw_path=raw_path,
        alpha_path=None,
        width=img.width(),
        height=img.height(),
        source="Viewport",
        channel=channel_name,
        raw_image=img,
        alpha_image=None,
    )


def send_to_vray_vfb(image_path: str, layer_name: str = "AI Result") -> None:
    """Create or update an 'AI Result' image layer in the V-Ray Frame Buffer."""
    if not image_path or not os.path.isfile(image_path):
        raise FileNotFoundError(f"Result image not found: {image_path}")

    rt = _get_rt()
    vfb_ctl = _require_callable(rt, "vfbControl", "Chaos V-Ray is not installed.")
    abs_path = os.path.abspath(image_path)

    mgr_res = vfb_ctl(rt.Name("getLayerMgr"))
    mgr = mgr_res[0] if hasattr(mgr_res, "__len__") and len(mgr_res) > 0 else mgr_res
    if mgr is None:
        raise RuntimeError("Could not access V-Ray VFB Layer Manager.")

    dc_layer = getattr(mgr, "displayCorrectionLayer", None)
    if dc_layer is None:
        raise RuntimeError("V-Ray VFB Display Correction layer not found.")

    target_layer = None
    layer_ids = mgr.getAllLayerIDs() or []
    for lid in layer_ids:
        lay = mgr.getLayer(int(lid))
        if lay is None:
            continue
        try:
            cls_name = str(rt.getProperty(lay, rt.Name("class")))
        except Exception:
            cls_name = ""
        try:
            nm = str(lay.name)
        except Exception:
            nm = ""
        if cls_name == "chaos.ref.external" and nm == layer_name:
            target_layer = lay
            break

    if target_layer is None:
        target_layer = mgr.createLayer(int(dc_layer.id), "chaos.ref.external")
    if target_layer is None:
        raise RuntimeError("Failed to create 'AI Result' layer in V-Ray VFB.")

    target_layer.name = layer_name
    target_layer.use_color = False
    target_layer.use_image = True
    target_layer.image = abs_path
    target_layer.as_foreground = True
    target_layer.image_fit_cmd = 1
    target_layer.opacity = 1.0
    target_layer.enabled = True

    try:
        vfb_ctl(rt.Name("show"), True)
    except Exception:
        pass


def is_in_3dsmax() -> bool:
    """Return True when running inside Autodesk 3ds Max with pymxs available."""
    try:
        _get_rt()
        return True
    except Exception:
        return False


def list_scene_cameras() -> List[str]:
    """Return sorted list of valid camera node names in the active 3ds Max scene."""
    if not is_in_3dsmax():
        return []
    try:
        rt = _get_rt()
        names: List[str] = []
        seen = set()
        for obj in list(rt.cameras or []):
            try:
                if not rt.isValidNode(obj):
                    continue
                if rt.superClassOf(obj) != rt.camera:
                    continue
                nm = str(obj.name or "").strip()
                if nm and nm not in seen:
                    seen.add(nm)
                    names.append(nm)
            except Exception:
                continue
        names.sort(key=lambda s: s.lower())
        return names
    except Exception:
        return []


def get_active_viewport_camera() -> str:
    """Return the active viewport camera's name, or empty string if not a camera view."""
    if not is_in_3dsmax():
        return ""
    try:
        rt = _get_rt()
        cam = rt.viewport.getCamera()
        if cam is not None and rt.isValidNode(cam):
            return str(cam.name or "").strip()
    except Exception:
        pass
    return ""


def set_active_viewport_camera(camera_name: str) -> bool:
    """Switch the active 3ds Max viewport to the named camera node and redraw."""
    target = (camera_name or "").strip()
    if not target or not is_in_3dsmax():
        return False
    try:
        rt = _get_rt()
        cam_node = None
        for obj in list(rt.cameras or []):
            try:
                if rt.isValidNode(obj) and rt.superClassOf(obj) == rt.camera and str(obj.name) == target:
                    cam_node = obj
                    break
            except Exception:
                continue
        if cam_node is None:
            return False
        rt.viewport.setCamera(cam_node)
        try:
            rt.completeRedraw()
        except Exception:
            pass
        return True
    except Exception:
        return False


def capture_viewport_state() -> Dict[str, Any]:
    """Snapshot the active 3ds Max viewport camera or view transform so it can be restored."""
    state: Dict[str, Any] = {"camera_name": "", "vp_type": None, "vp_tm": None, "vp_fov": None}
    if not is_in_3dsmax():
        return state
    try:
        rt = _get_rt()
        cam_name = get_active_viewport_camera()
        if cam_name:
            state["camera_name"] = cam_name
            return state
        try:
            state["vp_type"] = rt.viewport.getType()
        except Exception:
            pass
        try:
            state["vp_tm"] = rt.viewport.getTM()
        except Exception:
            pass
        try:
            state["vp_fov"] = float(rt.viewport.getFOV())
        except Exception:
            pass
    except Exception:
        pass
    return state


def restore_viewport_state(state: Optional[Dict[str, Any]]) -> bool:
    """Restore a previously captured viewport camera or view transform."""
    if not state or not is_in_3dsmax():
        return False
    cam_name = str(state.get("camera_name", "") or "").strip()
    if cam_name:
        return set_active_viewport_camera(cam_name)
    try:
        rt = _get_rt()
        vp_type = state.get("vp_type")
        if vp_type is not None:
            rt.viewport.setType(vp_type)
        vp_tm = state.get("vp_tm")
        if vp_tm is not None:
            rt.viewport.setTM(vp_tm)
        vp_fov = state.get("vp_fov")
        if vp_fov is not None:
            try:
                rt.viewport.setFOV(float(vp_fov))
            except Exception:
                pass
        try:
            rt.completeRedraw()
        except Exception:
            pass
        return True
    except Exception:
        return False
