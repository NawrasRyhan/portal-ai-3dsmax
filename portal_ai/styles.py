"""Modern minimal neutral dark charcoal/grey stylesheet for Portal AI."""

from __future__ import annotations

import math
import os
import struct
import tempfile
import zlib

from .dpi import scale_qss, ui_scale


def _make_chevron_png_bytes(rgb: tuple[int, int, int], size: int = 16) -> bytes:
    """Build a crisp antialiased downward chevron PNG using stdlib only."""
    r, g, b = rgb
    # Design grid is 16x16; scale its geometry to the requested pixel size.
    sc = max(1.0, float(size)) / 16.0
    p0 = (3.2 * sc, 5.6 * sc)
    p1 = (8.0 * sc, 10.6 * sc)
    p2 = (12.8 * sc, 5.6 * sc)
    half_stroke = 0.95 * sc

    def _dist_seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        vx, vy = bx - ax, by - ay
        wx, wy = px - ax, py - ay
        denom = vx * vx + vy * vy
        t = max(0.0, min(1.0, (wx * vx + wy * vy) / denom)) if denom > 0 else 0.0
        dx, dy = px - (ax + t * vx), py - (ay + t * vy)
        return math.hypot(dx, dy)

    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type None
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            d = min(_dist_seg(px, py, *p0, *p1), _dist_seg(px, py, *p1, *p2))
            cov = max(0.0, min(1.0, half_stroke + 0.5 - d))
            a = int(round(cov * 255))
            rows.extend((r, g, b, a))

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _make_checkmark_png_bytes(rgb: tuple[int, int, int], size: int = 16) -> bytes:
    """Build a crisp antialiased checkmark PNG using stdlib only."""
    r, g, b = rgb
    sc = max(1.0, float(size)) / 16.0
    p0 = (3.2 * sc, 8.3 * sc)
    p1 = (6.6 * sc, 11.7 * sc)
    p2 = (12.8 * sc, 4.5 * sc)
    half_stroke = 1.15 * sc

    def _dist_seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
        vx, vy = bx - ax, by - ay
        wx, wy = px - ax, py - ay
        denom = vx * vx + vy * vy
        t = max(0.0, min(1.0, (wx * vx + wy * vy) / denom)) if denom > 0 else 0.0
        dx, dy = px - (ax + t * vx), py - (ay + t * vy)
        return math.hypot(dx, dy)

    rows = bytearray()
    for y in range(size):
        rows.append(0)
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            d = min(_dist_seg(px, py, *p0, *p1), _dist_seg(px, py, *p1, *p2))
            cov = max(0.0, min(1.0, half_stroke + 0.5 - d))
            a = int(round(cov * 255))
            rows.extend((r, g, b, a))

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _ensure_ui_icon(name: str, data_fn) -> str:
    """Write a generated UI PNG once into local app cache and return Qt QSS url path."""
    local_app = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    icon_dir = os.path.join(local_app, "PortalAI", "ui_icons")
    path = os.path.join(icon_dir, name)
    try:
        if not os.path.isfile(path):
            os.makedirs(icon_dir, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data_fn())
        return path.replace("\\", "/")
    except OSError:
        try:
            fallback = os.path.join(tempfile.gettempdir(), f"portal_ai_{name}")
            if not os.path.isfile(fallback):
                with open(fallback, "wb") as fh:
                    fh.write(data_fn())
            return fallback.replace("\\", "/")
        except OSError:
            return ""


def _ensure_chevron_icon(name: str, rgb: tuple[int, int, int], size: int) -> str:
    """Write chevron PNG once into local app cache and return Qt QSS url path."""
    return _ensure_ui_icon(name, lambda: _make_chevron_png_bytes(rgb, size=size))


def _ensure_checkmark_icon(name: str, rgb: tuple[int, int, int], size: int) -> str:
    """Write checkmark PNG once into local app cache and return Qt QSS url path."""
    return _ensure_ui_icon(name, lambda: _make_checkmark_png_bytes(rgb, size=size))


_CHEVRON_CACHE: dict[int, tuple[str, str]] = {}
_CHECKMARK_CACHE: dict[int, tuple[str, str]] = {}
_STYLESHEET_CACHE: dict[float, str] = {}

_DARK_STYLESHEET_TEMPLATE = """
QMainWindow, QWidget#CentralRoot, QDialog {
    background-color: #181819;
    color: #ececef;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 12.5px;
}
QStatusBar {
    background-color: #141416;
    color: #a8a8b2;
    border-top: 1px solid #2c2c30;
    font-size: 12px;
    padding: 3px 8px;
}
QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollBar:vertical {
    background-color: transparent;
    width: 6px;
    margin: 2px 0;
}
QScrollBar::handle:vertical {
    background-color: #3a3a40;
    min-height: 28px;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background-color: #52525a;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    height: 0px;
    background: none;
}
QScrollBar:horizontal {
    background-color: transparent;
    height: 6px;
    margin: 0 2px;
}
QScrollBar::handle:horizontal {
    background-color: #3a3a40;
    min-width: 28px;
    border-radius: 3px;
}
QScrollBar::handle:horizontal:hover {
    background-color: #52525a;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    width: 0px;
    background: none;
}
QFrame#SectionCard, QFrame#TopBar, QFrame#ActionStrip {
    background-color: #212123;
    border: 1px solid #303034;
    border-radius: 8px;
}
QFrame#ActionStrip {
    background-color: #1c1c1e;
    border-radius: 7px;
}
QFrame#MaskBar, QFrame#EditBar {
    background-color: #1e1e20;
    border: 1px solid #38383e;
    border-radius: 8px;
}
QFrame#SegContainer {
    background-color: #141416;
    border: 1px solid #2e2e33;
    border-radius: 6px;
}
QFrame#VDivider {
    background-color: #34343a;
    min-width: 1px;
    max-width: 1px;
    margin: 2px 2px;
}
QFrame#PromptResizeHandle {
    background-color: transparent;
    border: none;
}
QFrame#PromptResizeGrip {
    background-color: #3d3d44;
    border-radius: 2px;
}
QFrame#PromptResizeHandle:hover QFrame#PromptResizeGrip {
    background-color: #888894;
}
QLabel#SectionTitle {
    color: #a1a1aa;
    font-size: 11px;
    font-weight: 700;
}
QLabel#MutedLabel, QLabel#StatusLabel {
    color: #a8a8b2;
    font-size: 12px;
}
QPushButton#RolloutHeader {
    background-color: #252528;
    color: #e4e4e8;
    border: 1px solid #323237;
    border-radius: 7px;
    padding: 7px 10px;
    text-align: left;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#RolloutHeader:hover {
    background-color: #2d2d31;
    border-color: #424248;
}
QFrame#RolloutBody {
    background-color: #212123;
    border: 1px solid #303034;
    border-top: none;
    border-bottom-left-radius: 7px;
    border-bottom-right-radius: 7px;
}
QGroupBox {
    border: 1px solid #303034;
    border-radius: 8px;
    margin-top: 10px;
    padding: 14px 8px 8px 8px;
    font-weight: 600;
    color: #d8d8de;
    background-color: #212123;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 5px;
    background-color: #212123;
    color: #a8a8b2;
}
QPushButton {
    background-color: #2c2c30;
    color: #e6e6ea;
    border: 1px solid #3b3b41;
    border-radius: 6px;
    padding: 5px 11px;
    min-height: 24px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #36363b;
    border-color: #4c4c54;
}
QPushButton:pressed {
    background-color: #232327;
}
QPushButton:disabled {
    background-color: #1c1c1f;
    color: #606068;
    border: 1px solid #28282d;
}
QPushButton#GhostBtn {
    background-color: transparent;
    color: #b0b0b8;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 9px;
    min-height: 22px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#GhostBtn:hover {
    background-color: #2e2e33;
    border: 1px solid #3c3c44;
    color: #f2f2f5;
}
QPushButton#GhostBtn:disabled {
    color: #585860;
    background-color: transparent;
    border-color: transparent;
}
QPushButton#IconBtn {
    background-color: #28282c;
    color: #dcdce2;
    border: 1px solid #38383f;
    border-radius: 6px;
    padding: 0px;
    min-width: 26px;
    max-width: 26px;
    min-height: 24px;
    max-height: 24px;
}
QPushButton#IconBtn:hover {
    background-color: #35353b;
    border-color: #4c4c54;
    color: #ffffff;
}
QPushButton#IconBtn:pressed {
    background-color: #222226;
}
QPushButton#IconBtn:disabled {
    background-color: #1c1c1f;
    border-color: #28282d;
    color: #585860;
}
QPushButton#CompactBtn {
    background-color: #28282c;
    color: #dcdce2;
    border: 1px solid #38383f;
    border-radius: 6px;
    padding: 3px 7px;
    min-height: 24px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#CompactBtn:hover {
    background-color: #35353b;
    border-color: #4c4c54;
    color: #ffffff;
}
QPushButton#CompactBtn:pressed {
    background-color: #222226;
}
QPushButton#CompactBtn:disabled {
    background-color: #1c1c1f;
    border-color: #28282d;
    color: #585860;
}
QPushButton#AccentToggle, QPushButton#FilterPill {
    background-color: #29292d;
    color: #d8d8de;
    border: 1px solid #38383f;
    border-radius: 6px;
    padding: 5px 12px;
    min-height: 24px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#AccentToggle:hover, QPushButton#FilterPill:hover {
    background-color: #333338;
    border-color: #4b4b54;
}
QPushButton#AccentToggle:checked {
    background-color: #45454c;
    border: 1px solid #74747e;
    color: #ffffff;
    font-weight: 500;
}
QPushButton#FilterPill:checked {
    background-color: #e4e4e7;
    border: 1px solid #e4e4e7;
    color: #141416;
    font-weight: 500;
}
QPushButton#AccentToggle:disabled {
    background-color: #1c1c1f;
    color: #5c5c64;
    border: 1px solid #28282d;
}
QPushButton#PrimaryButton {
    background-color: #e4e4e7;
    color: #141416;
    border: 1px solid #e4e4e7;
    border-radius: 7px;
    font-size: 12.5px;
    font-weight: 600;
    min-height: 30px;
    padding: 5px 13px;
}
QPushButton#PrimaryButton:hover {
    background-color: #f4f4f6;
    border-color: #f4f4f6;
}
QPushButton#PrimaryButton:pressed {
    background-color: #cfd0d6;
    border-color: #cfd0d6;
}
QPushButton#PrimaryButton:disabled {
    background-color: #27272b;
    border: 1px solid #313136;
    color: #666670;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background-color: #141416;
    color: #ececef;
    border: 1px solid #2e2e33;
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    selection-background-color: #52525b;
    selection-color: #ffffff;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled {
    background-color: #1b1b1e;
    color: #606068;
    border: 1px solid #28282d;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #787882;
}
QComboBox {
    padding-right: 22px;
    min-height: 22px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border: none;
    background-color: transparent;
}
QComboBox::down-arrow {
    image: url("__CHEVRON_DOWN__");
    width: 11px;
    height: 11px;
}
QComboBox::down-arrow:disabled {
    image: url("__CHEVRON_DOWN_DISABLED__");
    width: 11px;
    height: 11px;
}
QComboBox:disabled {
    background-color: #1b1b1e;
    color: #606068;
    border: 1px solid #28282d;
}
QComboBox QAbstractItemView {
    background-color: #212123;
    color: #ececef;
    selection-background-color: #3f3f46;
    selection-color: #ffffff;
    border: 1px solid #38383e;
    outline: none;
}
QRadioButton, QCheckBox {
    color: #d8d8de;
    spacing: 6px;
    font-size: 12px;
}
QRadioButton:disabled, QCheckBox:disabled {
    color: #606068;
}
QRadioButton::indicator {
    width: 13px;
    height: 13px;
    border-radius: 7px;
    border: 1px solid #585862;
    background-color: #141416;
}
QRadioButton::indicator:checked {
    border: 4px solid #d4d4d8;
    background-color: #181819;
}
QRadioButton::indicator:disabled {
    border: 1px solid #323238;
    background-color: #1b1b1e;
}
QRadioButton#SegRadio {
    background-color: transparent;
    color: #a4a4ae;
    border: none;
    border-radius: 5px;
    padding: 4px 11px;
    spacing: 0px;
    min-height: 20px;
    font-size: 12px;
    font-weight: 500;
}
QRadioButton#SegRadio::indicator {
    width: 0px;
    height: 0px;
    border: none;
}
QRadioButton#SegRadio:hover {
    color: #f0f0f3;
    background-color: #28282d;
}
QRadioButton#SegRadio:checked {
    background-color: #e4e4e7;
    color: #141416;
    font-weight: 500;
}
QRadioButton#SegRadio:disabled {
    color: #54545c;
    background-color: transparent;
}
QCheckBox::indicator, QAbstractItemView::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #5c5c66;
    background-color: #141416;
}
QCheckBox::indicator:hover, QAbstractItemView::indicator:hover {
    border: 1px solid #8c8c98;
    background-color: #1d1d21;
}
QCheckBox::indicator:checked, QAbstractItemView::indicator:checked {
    border: 1px solid #e4e4e7;
    background-color: #e4e4e7;
    image: url("__CHECKMARK__");
}
QCheckBox::indicator:checked:hover, QAbstractItemView::indicator:checked:hover {
    border: 1px solid #ffffff;
    background-color: #f4f4f5;
    image: url("__CHECKMARK__");
}
QCheckBox::indicator:disabled, QAbstractItemView::indicator:disabled {
    border: 1px solid #323238;
    background-color: #1b1b1e;
}
QCheckBox::indicator:checked:disabled, QAbstractItemView::indicator:checked:disabled {
    border: 1px solid #45454e;
    background-color: #3a3a42;
    image: url("__CHECKMARK_DISABLED__");
}
QSlider::groove:horizontal {
    height: 4px;
    background: #303036;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #9ca3af;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #f4f4f5;
    border: 2px solid #71717a;
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 7px;
}
QTabWidget::pane {
    border: 1px solid #303034;
    border-radius: 8px;
    background-color: #212123;
    top: -1px;
}
QTabBar::tab {
    background-color: transparent;
    color: #9ca3af;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 12px;
    font-size: 12px;
    font-weight: 600;
}
QTabBar::tab:hover {
    color: #e4e4e7;
}
QTabBar::tab:selected {
    color: #ffffff;
    background-color: #212123;
    border-bottom: 2px solid #d4d4d8;
}
QListWidget {
    background-color: #141416;
    border: 1px solid #2c2c30;
    border-radius: 7px;
    outline: none;
    color: #e4e4e7;
    padding: 3px;
    font-size: 12px;
}
QListWidget::item {
    padding: 4px;
    margin: 2px;
    border: 1px solid transparent;
    border-radius: 6px;
}
QListWidget::item:hover {
    background-color: #242428;
}
QListWidget::item:selected {
    background-color: #34343a;
    border: 1px solid #71717a;
    color: #ffffff;
}
QMenu {
    background-color: #212123;
    color: #ececef;
    border: 1px solid #38383e;
    border-radius: 6px;
    padding: 4px;
    font-size: 12px;
}
QMenu::item {
    padding: 5px 14px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #3f3f46;
    color: #ffffff;
}
QSplitter::handle {
    background-color: #26262a;
    width: 3px;
    border-radius: 1px;
}
QSplitter::handle:hover {
    background-color: #71717a;
}
"""


def get_dark_stylesheet() -> str:
    """Return the dark stylesheet scaled dynamically for the current UI scale factor."""
    sc = ui_scale()
    cached = _STYLESHEET_CACHE.get(sc)
    if cached is not None:
        return cached
    chev_px = max(7, int(round(11 * sc)))
    urls = _CHEVRON_CACHE.get(chev_px)
    if urls is None:
        urls = (
            _ensure_chevron_icon(f"chevron_down_v2_{chev_px}.png", (176, 176, 186), chev_px),
            _ensure_chevron_icon(
                f"chevron_down_disabled_v2_{chev_px}.png", (92, 92, 100), chev_px
            ),
        )
        _CHEVRON_CACHE[chev_px] = urls
    chk_px = max(10, int(round(13 * sc)))
    chk_urls = _CHECKMARK_CACHE.get(chk_px)
    if chk_urls is None:
        chk_urls = (
            _ensure_checkmark_icon(f"checkbox_check_v1_{chk_px}.png", (20, 20, 24), chk_px),
            _ensure_checkmark_icon(
                f"checkbox_check_disabled_v1_{chk_px}.png", (128, 128, 138), chk_px
            ),
        )
        _CHECKMARK_CACHE[chk_px] = chk_urls
    raw = (
        _DARK_STYLESHEET_TEMPLATE.replace("__CHEVRON_DOWN__", urls[0])
        .replace("__CHEVRON_DOWN_DISABLED__", urls[1])
        .replace("__CHECKMARK__", chk_urls[0])
        .replace("__CHECKMARK_DISABLED__", chk_urls[1])
    )
    scaled = scale_qss(raw)
    _STYLESHEET_CACHE[sc] = scaled
    return scaled


# Backward-compatible module constant (prefer get_dark_stylesheet() in widgets/dialogs)
_CHEVRON_DOWN_URL = _ensure_chevron_icon("chevron_down_v2_11.png", (176, 176, 186), 11)
DARK_STYLESHEET = get_dark_stylesheet()
