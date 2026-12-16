"""Capture live, isolated Portal AI v1.30 UI screenshots for the User Guide PDF."""

from __future__ import annotations

import os
import sys
import tempfile
import time

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

SAMPLE_IMAGE_PATH = (
    r"C:\Users\PC\.gemini\antigravity\brain\fd9c005e-e042-4a31-b6cc-9ab7e025d7e2"
    r"\.user_uploaded\media_1796808139627_75b1b763.jpg"
)
ASSETS_DIR = os.path.join(ROOT_DIR, "docs_assets")


def _pump(app: QtWidgets.QApplication, cycles: int = 8) -> None:
    for _ in range(cycles):
        app.processEvents(QtCore.QEventLoop.AllEvents, 50)
        time.sleep(0.015)


def _crop_sample_render(path: str) -> QtGui.QImage:
    src = QtGui.QImage(path)
    if src.isNull():
        raise RuntimeError(f"Failed to load sample image: {path}")
    # Clean interior render region inside the old v1.10 window capture
    crop = src.copy(QtCore.QRect(272, 98, 554, 724))
    return crop.scaled(1108, 1448, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation).convertToFormat(
        QtGui.QImage.Format_RGB888
    )


def _make_clay_contours_input(render_img: QtGui.QImage) -> QtGui.QImage:
    """Synthesize a crisp 3ds Max 'Clean Flat + Contours' clay viewport pass from the render."""
    rgb = render_img.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    bpl = rgb.bytesPerLine()
    arr = (
        np.frombuffer(rgb.constBits(), dtype=np.uint8)
        .reshape((h, bpl))[:, : w * 3]
        .reshape((h, w, 3))
        .astype(np.float32)
    )

    # Lightly smooth fine surface grain so clay shading looks clean
    small = (
        rgb.scaled(w // 3, h // 3, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
        .scaled(w, h, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
        .convertToFormat(QtGui.QImage.Format_RGB888)
    )
    sbpl = small.bytesPerLine()
    sarr = (
        np.frombuffer(small.constBits(), dtype=np.uint8)
        .reshape((h, sbpl))[:, : w * 3]
        .reshape((h, w, 3))
        .astype(np.float32)
    )

    lum = 0.299 * sarr[:, :, 0] + 0.587 * sarr[:, :, 1] + 0.114 * sarr[:, :, 2]
    # Map luminance into a bright architectural clay palette (135..238)
    clay_val = np.clip(112.0 + lum * 0.52, 118.0, 240.0)
    clay = np.stack(
        [
            np.clip(clay_val * 1.01, 0, 255),
            np.clip(clay_val * 1.00, 0, 255),
            np.clip(clay_val * 0.97, 0, 255),
        ],
        axis=2,
    )

    # Extract crisp 1px architectural contours from smoothed luminance + color gradients
    grad = np.zeros((h, w), dtype=np.float32)
    dx = np.max(np.abs(sarr[:, 1:, :] - sarr[:, :-1, :]), axis=2)
    dy = np.max(np.abs(sarr[1:, :, :] - sarr[:-1, :, :]), axis=2)
    grad[:, :-1] = dx
    grad[:-1, :] = np.maximum(grad[:-1, :], dy)

    # Also add subtle edge sharpness from full-res luminance
    flum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    fdx = np.abs(flum[:, 1:] - flum[:, :-1])
    fdy = np.abs(flum[1:, :] - flum[:-1, :])
    fgrad = np.zeros((h, w), dtype=np.float32)
    fgrad[:, :-1] = fdx
    fgrad[:-1, :] = np.maximum(fgrad[:-1, :], fdy)

    combined = np.maximum(grad * 0.85, fgrad * 0.55)
    edge_alpha = np.clip((combined - 9.0) / 18.0, 0.0, 0.82)

    line_col = np.array([32.0, 32.0, 38.0], dtype=np.float32)
    out = clay * (1.0 - edge_alpha[..., None]) + line_col * edge_alpha[..., None]
    out_u8 = np.ascontiguousarray(np.clip(out, 0, 255).astype(np.uint8))
    return QtGui.QImage(out_u8.data, w, h, w * 3, QtGui.QImage.Format_RGB888).copy()


def _make_variant_render(
    base_img: QtGui.QImage,
    *,
    tint_rgb: tuple[float, float, float] = (1.0, 1.0, 1.0),
    brightness: float = 1.0,
    saturation: float = 1.0,
) -> QtGui.QImage:
    rgb = base_img.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    bpl = rgb.bytesPerLine()
    arr = (
        np.frombuffer(rgb.constBits(), dtype=np.uint8)
        .reshape((h, bpl))[:, : w * 3]
        .reshape((h, w, 3))
        .astype(np.float32)
    )
    lum = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2])[..., None]
    sat_arr = lum + (arr - lum) * saturation
    tinted = sat_arr * np.array(tint_rgb, dtype=np.float32) * brightness
    out_u8 = np.ascontiguousarray(np.clip(tinted, 0, 255).astype(np.uint8))
    return QtGui.QImage(out_u8.data, w, h, w * 3, QtGui.QImage.Format_RGB888).copy()


def _make_sofa_mask(size: QtCore.QSize) -> QtGui.QImage:
    """Create a clean painted mask region over the right cognac leather sofa."""
    mask = QtGui.QImage(size, QtGui.QImage.Format_Grayscale8)
    mask.fill(0)
    p = QtGui.QPainter(mask)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor(255, 255, 255))
    w, h = size.width(), size.height()
    # Organic brush-like strokes covering the right modular sofa
    p.drawRoundedRect(QtCore.QRectF(w * 0.61, h * 0.64, w * 0.34, h * 0.21), 46, 46)
    p.drawEllipse(QtCore.QPointF(w * 0.66, h * 0.76), w * 0.08, h * 0.08)
    p.drawEllipse(QtCore.QPointF(w * 0.87, h * 0.72), w * 0.09, h * 0.08)
    p.end()
    return mask


def _save_grab(widget: QtWidgets.QWidget, filename: str) -> str:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    out_path = os.path.join(ASSETS_DIR, filename)
    pix = widget.grab()
    if pix.isNull():
        raise RuntimeError(f"Grabbed null pixmap for {filename}")
    if not pix.save(out_path, "PNG"):
        raise RuntimeError(f"Failed to save screenshot {out_path}")
    print(f"Captured {filename} ({pix.width()}x{pix.height()}) -> {out_path}")
    return out_path


def _apply_max_dark_palette(app: QtWidgets.QApplication) -> None:
    """Match Autodesk 3ds Max's dark Fusion palette so all labels render cleanly."""
    app.setStyle("Fusion")
    pal = QtGui.QPalette()
    pal.setColor(QtGui.QPalette.Window, QtGui.QColor("#181819"))
    pal.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#ececef"))
    pal.setColor(QtGui.QPalette.Base, QtGui.QColor("#141416"))
    pal.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor("#212123"))
    pal.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor("#212123"))
    pal.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor("#ececef"))
    pal.setColor(QtGui.QPalette.Text, QtGui.QColor("#ececef"))
    pal.setColor(QtGui.QPalette.Button, QtGui.QColor("#2c2c30"))
    pal.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#ececef"))
    pal.setColor(QtGui.QPalette.BrightText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.Highlight, QtGui.QColor("#52525b"))
    pal.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.WindowText, QtGui.QColor("#6e6e78"))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Text, QtGui.QColor("#6e6e78"))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.ButtonText, QtGui.QColor("#6e6e78"))
    app.setPalette(pal)


def main() -> int:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    _apply_max_dark_palette(app)

    with tempfile.TemporaryDirectory(prefix="portal_ai_docs_") as tmp_dir:
        ini_path = os.path.join(tmp_dir, "portal_ai.ini")
        renders_dir = os.path.join(tmp_dir, "Renders")
        cache_dir = os.path.join(tmp_dir, "cache")
        os.makedirs(renders_dir, exist_ok=True)
        os.makedirs(cache_dir, exist_ok=True)

        # Isolate config, cache, history, and 3ds Max camera queries completely
        import portal_ai.config as cfg_mod
        import portal_ai.history as hist_mod
        import portal_ai.main_window as mw_mod
        from portal_ai.camera_batch_dialog import CameraBatchDialog
        from portal_ai.contour_dialog import ContourSettingsDialog
        from portal_ai.edit_tools import PendingEditOp
        from portal_ai.layer_stack import EditLayer
        from portal_ai.renderer_bridge import ContourSettings
        from portal_ai.settings_dialog import SettingsDialog
        from portal_ai.styles import DARK_STYLESHEET

        cfg_mod.get_default_ini_path = lambda: ini_path
        cfg_mod.get_default_output_folder = lambda: renders_dir
        hist_mod.get_default_cache_root = lambda: cache_dir
        mw_mod.get_default_cache_root = lambda: cache_dir
        mw_mod.list_scene_cameras = lambda: ["Cam_Living", "Cam_Kitchen", "Cam_Facade"]
        mw_mod.get_active_viewport_camera = lambda: "Cam_Living"

        # Seed isolated INI config before creating PortalAIWindow
        seed_cfg = cfg_mod.PortalAIConfig(ini_path=ini_path)
        seed_cfg.gemini_api_key = "AIzaSyPortalAIDocsPlaceholderKey00001"
        seed_cfg.model = cfg_mod.NANO_BANANA_3_MODEL
        seed_cfg.source = "Viewport"
        seed_cfg.channel = "Clean Flat + Contours"
        seed_cfg.resolution = "2K"
        seed_cfg.photorealism = True
        seed_cfg.pad_square = True
        seed_cfg.api_section_expanded = False
        seed_cfg.refs_section_expanded = False
        seed_cfg.output_folder = renders_dir
        seed_cfg.base_name = "villa_living"
        seed_cfg.total_spend_usd = 1.84
        seed_cfg.last_prompt = (
            "Warm Mediterranean living room interior, sunlit travertine floor tiles, "
            "natural oak ceiling beams, cognac leather modular sofa, soft morning "
            "daylight through tall casement windows, realistic architectural photography."
        )
        seed_cfg.save(force=True)

        result_img = _crop_sample_render(SAMPLE_IMAGE_PATH)
        input_img = _make_clay_contours_input(result_img)

        win = mw_mod.PortalAIWindow()
        win.resize(1280, 780)
        win.main_splitter.setSizes([322, 698, 260])
        win.api_section.set_expanded(False)

        # Populate 5 realistic History entries (#1 .. #5) so gallery looks rich
        history_specs = [
            (
                "20261210_091500",
                "Minimalist limestone living room, soft overcast north light",
                _make_variant_render(result_img, tint_rgb=(0.94, 0.96, 1.03), brightness=0.96, saturation=0.72),
                False,
            ),
            (
                "20261210_093200",
                "Moody twilight interior, warm amber floor lamps and fireplace glow",
                _make_variant_render(result_img, tint_rgb=(1.04, 0.92, 0.84), brightness=0.80, saturation=1.10),
                True,
            ),
            (
                "20261210_100400",
                "Bright Mediterranean daylight, whitewashed plaster and travertine",
                _make_variant_render(result_img, tint_rgb=(1.01, 1.01, 0.99), brightness=1.08, saturation=0.88),
                False,
            ),
            (
                "20261210_102800",
                "Golden hour sunbeams across oak beams and leather seating",
                _make_variant_render(result_img, tint_rgb=(1.06, 0.98, 0.88), brightness=0.97, saturation=1.15),
                True,
            ),
            (
                "20261210_110500",
                seed_cfg.last_prompt,
                result_img,
                True,
            ),
        ]

        saved_paths = []
        for idx, (ts, prompt_txt, img_var, starred) in enumerate(history_specs, start=1):
            out_file = os.path.join(renders_dir, f"villa_living_{idx:03d}.png")
            img_var.save(out_file, "PNG")
            saved_paths.append(out_file)
            entry = win._history_manager.add_entry(
                timestamp=ts,
                result_path=out_file,
                input_qimage=input_img,
                result_qimage=img_var,
                prompt=prompt_txt,
                photorealism=True,
                background=False,
                resolution="2K",
                model=cfg_mod.NANO_BANANA_3_MODEL,
                source="Viewport",
                channel="Clean Flat + Contours",
                input_width=input_img.width(),
                input_height=input_img.height(),
            )
            if starred:
                win._history_manager.set_starred(entry.index, True)

        # Set active Input & Result images
        win._raw_input_img = input_img
        win._composed_input_img = input_img
        win._vp_color_pass_img = input_img
        win._vp_objid_pass_img = input_img
        win._current_input_size = (input_img.width(), input_img.height())
        win._result_img = result_img
        win._last_raw_result_img = result_img
        win._current_result_path = saved_paths[-1]
        win._session_spend_usd = 0.25

        win.preview_canvas.set_input_image(input_img, reset_view=True)
        win.preview_canvas.set_result_image(result_img, reset_view=True)
        win._refresh_history_list(select_last=True)
        win._update_action_states()
        win._update_cost_label()

        # ------------------------------------------------------------------
        # 1. Main Workspace (Result mode + History gallery + Prompt)
        # ------------------------------------------------------------------
        win.right_tabs.setCurrentIndex(0)
        win._switch_to_mode("result")
        win.show()
        _pump(app, 10)
        win.preview_canvas.fit_to_view()
        win._set_status("Generated 2K result (#5) · Est. $0.05 · Saved villa_living_005.png")
        _pump(app, 8)
        _save_grab(win, "01_main_workspace.png")

        # ------------------------------------------------------------------
        # 2. ContourSettingsDialog
        # ------------------------------------------------------------------
        contour_dlg = ContourSettingsDialog(
            win,
            initial=ContourSettings(
                strength=0.72,
                threshold=8.0,
                contrast=26.0,
                thickness=1,
                color_hex="#202026",
                keep_splines=False,
                viewport_ao=True,
                silhouettes_only=False,
            ),
        )
        contour_dlg.setStyleSheet(DARK_STYLESHEET)
        contour_dlg.set_live_preview_available(True)
        contour_dlg.set_regrab_enabled(True)
        contour_dlg.show()
        _pump(app, 8)
        _save_grab(contour_dlg, "02_contour_settings.png")
        contour_dlg.close()
        contour_dlg.deleteLater()

        # ------------------------------------------------------------------
        # 3. CameraBatchDialog
        # ------------------------------------------------------------------
        cam_dlg = CameraBatchDialog(
            ["Cam_Living", "Cam_Kitchen", "Cam_Facade"],
            win._history_manager.list_entries(),
            current_model=cfg_mod.NANO_BANANA_3_MODEL,
            current_resolution="2K",
            existing_ref_count=0,
            refresh_cameras_fn=lambda: ["Cam_Living", "Cam_Kitchen", "Cam_Facade"],
            parent=win,
        )
        cam_dlg.mode_auto_first_rb.setChecked(True)
        cam_dlg.show()
        _pump(app, 8)
        _save_grab(cam_dlg, "03_camera_batch.png")
        cam_dlg.close()
        cam_dlg.deleteLater()

        # ------------------------------------------------------------------
        # 4. Nano Banana 3 Edit Studio (Input mode + 4 queued ops + inline editor on #4)
        # ------------------------------------------------------------------
        w_img, h_img = input_img.width(), input_img.height()
        win._switch_to_mode("input")
        win.edit_tools_toggle_btn.setChecked(True)

        op1 = PendingEditOp(
            op_id=1,
            kind="move",
            sel_box=QtCore.QRectF(w_img * 0.10, h_img * 0.72, w_img * 0.22, h_img * 0.19),
            target_box=QtCore.QRectF(w_img * 0.03, h_img * 0.74, w_img * 0.22, h_img * 0.19),
            rotate_deg=15,
            note="Angle chair",
        )
        op2 = PendingEditOp(
            op_id=2,
            kind="remove",
            sel_box=QtCore.QRectF(w_img * 0.35, h_img * 0.65, w_img * 0.17, h_img * 0.12),
            note="Coffee table",
        )
        op3 = PendingEditOp(
            op_id=3,
            kind="recolor",
            sel_box=QtCore.QRectF(w_img * 0.63, h_img * 0.61, w_img * 0.32, h_img * 0.22),
            color_hex="#6E7F6E",
            note="Sage linen",
        )
        op4 = PendingEditOp(
            op_id=4,
            kind="replace",
            sel_box=QtCore.QRectF(w_img * 0.32, h_img * 0.42, w_img * 0.16, h_img * 0.16),
            note="Arched brass wall sconce",
        )
        win._edit_queue = [op1, op2, op3, op4]
        win._next_edit_op_id = 5
        win._queue_target_mode = "input"
        win._sync_canvas_queued_edits()
        win._update_edit_tools_ui()
        win._on_edit_queued_op(4)
        win.preview_canvas.fit_to_view()
        win._set_status("Edit Studio: 4 edits queued for one-shot Nano Banana 3 generation.")
        _pump(app, 10)
        _save_grab(win, "04_edit_studio.png")

        # Clean up edit studio state for next shot
        win._clear_edit_queue()
        win.edit_tools_toggle_btn.setChecked(False)

        # ------------------------------------------------------------------
        # 5. Mask & Layers (Mask bar open + painted red mask + Layers tab with 3 EditLayers)
        # ------------------------------------------------------------------
        sofa_mask = _make_sofa_mask(input_img.size())
        arch_mask = QtGui.QImage(input_img.size(), QtGui.QImage.Format_Grayscale8)
        arch_mask.fill(0)
        ap = QtGui.QPainter(arch_mask)
        ap.setPen(QtCore.Qt.NoPen)
        ap.setBrush(QtGui.QColor(255, 255, 255))
        ap.drawRoundedRect(QtCore.QRectF(w_img * 0.51, h_img * 0.44, w_img * 0.16, h_img * 0.17), 24, 24)
        ap.end()

        win._layers = [
            EditLayer(
                layer_id=1,
                name="Base AI Render",
                result_img=result_img,
                mask_img=None,
                feather_px=0,
                opacity=1.0,
                enabled=True,
                prompt=seed_cfg.last_prompt,
                result_path=saved_paths[-1],
            ),
            EditLayer(
                layer_id=2,
                name="Stone Archway 1:1",
                result_img=_make_variant_render(result_img, tint_rgb=(1.04, 0.99, 0.94), brightness=1.02),
                mask_img=arch_mask,
                feather_px=10,
                opacity=0.88,
                enabled=True,
                prompt="Warm sunlit limestone masonry",
                crop_rect=QtCore.QRect(int(w_img * 0.45), int(h_img * 0.39), int(w_img * 0.28), int(w_img * 0.28)),
                crop_base_size=input_img.size(),
            ),
            EditLayer(
                layer_id=3,
                name="Cognac Sofa Polish",
                result_img=_make_variant_render(result_img, tint_rgb=(1.05, 0.97, 0.91), saturation=1.12),
                mask_img=sofa_mask,
                feather_px=12,
                opacity=0.92,
                enabled=True,
                prompt="Rich saddle leather patina",
            ),
        ]
        win._next_layer_id = 4
        win._refresh_layers_list(select_layer_id=3)
        win.right_tabs.setCurrentIndex(1)
        win._recomposite_layers(full_res=True, ensure_result_view=True)

        win.mask_toggle_btn.setChecked(True)
        win.preview_canvas.set_mask_image(sofa_mask, record_undo=False)
        win.preview_canvas.set_mask_overlay_visible(True)
        win._on_canvas_mask_changed()
        win.preview_canvas.fit_to_view()
        win._set_status("Mask active (1:1 Crop ROI) · 3 Edit Layers composited.")
        _pump(app, 10)
        _save_grab(win, "05_mask_and_layers.png")

        # ------------------------------------------------------------------
        # 6. A|B Split Compare (Input clay vs Result photoreal)
        # ------------------------------------------------------------------
        win.mask_toggle_btn.setChecked(False)
        win.preview_canvas.clear_mask()
        win.preview_canvas.clear_custom_compare()
        win._result_img = result_img
        win.preview_canvas.set_result_image(result_img, reset_view=False)
        win.right_tabs.setCurrentIndex(0)
        win.ab_btn.setChecked(True)
        win.preview_canvas._split_pos = 0.50
        win.preview_canvas.fit_to_view()
        win.preview_canvas.update()
        win._set_status("A|B Split Compare — Input (Clean Flat + Contours) vs Result (Nano Banana 3).")
        _pump(app, 10)
        _save_grab(win, "06_ab_compare.png")

        # ------------------------------------------------------------------
        # 7. SettingsDialog (General tab)
        # ------------------------------------------------------------------
        settings_dlg = SettingsDialog(
            win.config,
            cache_size_bytes=int(18.4 * 1024 * 1024),
            session_spend_usd=0.25,
            parent=win,
        )
        settings_dlg.tabs.setCurrentIndex(0)
        settings_dlg.show()
        _pump(app, 8)
        _save_grab(settings_dlg, "07_settings_dialog.png")
        settings_dlg.close()
        settings_dlg.deleteLater()

        win.close()
        win.deleteLater()
        _pump(app, 4)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
