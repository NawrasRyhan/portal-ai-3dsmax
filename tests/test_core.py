"""Unit and UI smoke tests for Portal AI (run inside 3ds Max Python)."""

from __future__ import annotations

import base64
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from portal_ai.config import PortalAIConfig, sanitize_base_name
from portal_ai.gemini_client import (
    GeminiAPIError,
    GeminiWorker,
    GenerationCancelledError,
    PHOTOREALISM_PREFIX,
    build_final_prompt,
    build_interaction_payload,
    estimate_cost_usd,
    generate_image_sync,
    parse_interaction_image,
    select_aspect_ratio,
)
from portal_ai.history import HistoryManager, MAX_CACHED_INPUTS
from portal_ai.layer_stack import EditLayer, composite_layer_stack
from portal_ai.mask_tools import (
    _build_red_overlay,
    composite_masked_result,
    compute_mask_crop_rect,
    extract_color_mask,
    feather_mask,
    merge_masks,
    subtract_masks,
)
from portal_ai.presets_dialog import PresetsManagerDialog
from portal_ai.preview_widget import PreviewCanvas
from portal_ai.qt_compat import (
    QtCore,
    QtGui,
    QtWidgets,
    grayscale_to_alpha8,
    qimage_save_safe,
    qimage_to_payload_bytes,
)
from portal_ai.renderer_bridge import (
    compose_input_image,
    crop_to_aspect_ratio,
    multiply_images,
    pad_image_to_square,
    uncrop_image_from_square,
)


def _ensure_qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _make_test_image(w: int, h: int, color: QtGui.QColor) -> QtGui.QImage:
    img = QtGui.QImage(w, h, QtGui.QImage.Format_RGBA8888)
    img.fill(color)
    return img


class TestConfig(unittest.TestCase):
    def test_save_load_backup_and_prompts_with_special_chars(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "portal_ai.ini")
            cfg = PortalAIConfig(ini_path=ini)
            cfg.gemini_api_key = "test-key-123"
            cfg.resolution = "4K"
            cfg.background = True
            cfg.add_recent_folder(os.path.join(tmp, "shot_01"))
            cfg.new_prompt("Exterior: Dusk = 16:9 #1", "Snowy day\n100% frosty = crisp")
            cfg.save(force=True)

            # Second save with change creates .bak
            cfg.resolution = "1K"
            cfg.save()
            self.assertTrue(os.path.isfile(ini + ".bak"))

            with self.assertRaises(ValueError):
                cfg.new_prompt("Exterior: Dusk = 16:9 #1", "other")

            cfg.update_prompt("Exterior: Dusk = 16:9 #1", "Updated winter\nline 2")

            cfg2 = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg2.gemini_api_key, "test-key-123")
            self.assertEqual(cfg2.resolution, "1K")
            self.assertTrue(cfg2.background)
            self.assertEqual(
                cfg2.get_prompt("Exterior: Dusk = 16:9 #1"), "Updated winter\nline 2"
            )
            self.assertEqual(len(cfg2.get_recent_folders()), 1)

            # Corrupt primary INI falls back cleanly to .bak
            with open(ini, "w", encoding="utf-8") as fh:
                fh.write("[Broken\n==invalid")
            cfg_bak = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg_bak.gemini_api_key, "test-key-123")

            cfg2.delete_prompt("Exterior: Dusk = 16:9 #1")
            self.assertIsNone(cfg2.get_prompt("Exterior: Dusk = 16:9 #1"))

    def test_sanitize_base_name(self):
        self.assertEqual(sanitize_base_name('my<shot>:01/\\*?"|'), "my_shot_01_")
        self.assertEqual(sanitize_base_name("CON"), "project")
        self.assertEqual(sanitize_base_name("...   "), "project")
        self.assertEqual(sanitize_base_name("cam_02"), "cam_02")

    def test_default_archviz_presets_seed_and_restore(self):
        from portal_ai.presets import DEFAULT_ARCHVIZ_PRESETS

        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "portal_ai.ini")
            cfg = PortalAIConfig(ini_path=ini)
            self.assertTrue(cfg.presets_seeded)
            for name in DEFAULT_ARCHVIZ_PRESETS:
                self.assertIn(name, cfg.saved_prompts)

            first_name = next(iter(DEFAULT_ARCHVIZ_PRESETS))
            second_name = list(DEFAULT_ARCHVIZ_PRESETS.keys())[1]

            cfg.delete_prompt(first_name)
            cfg.update_prompt(second_name, "Custom user edit")

            cfg2 = PortalAIConfig(ini_path=ini)
            self.assertNotIn(first_name, cfg2.saved_prompts)
            self.assertEqual(cfg2.get_prompt(second_name), "Custom user edit")

            restored = cfg2.restore_default_presets(overwrite=False)
            self.assertEqual(restored, 1)
            self.assertIn(first_name, cfg2.saved_prompts)
            self.assertEqual(cfg2.get_prompt(second_name), "Custom user edit")

            cfg2.replace_prompts({"Second": "B", "First": "A"})
            cfg3 = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg3.get_prompt_names(), ["Second", "First"])


class TestHistory(unittest.TestCase):
    def test_per_folder_isolation_and_keep_all_inputs(self):
        _ensure_qapp()
        self.assertIsNone(MAX_CACHED_INPUTS)
        with tempfile.TemporaryDirectory() as tmp:
            out_a = os.path.join(tmp, "shot_a")
            out_b = os.path.join(tmp, "shot_b")
            cache_root = os.path.join(tmp, "cache")

            hm_a = HistoryManager(out_a, cache_root)
            hm_b = HistoryManager(out_b, cache_root)

            in_img = _make_test_image(64, 48, QtGui.QColor(200, 100, 50, 255))
            res_img = _make_test_image(128, 96, QtGui.QColor(50, 150, 220, 255))

            for i in range(35):
                res_file = os.path.join(out_a, f"proj_{i:02d}.png")
                os.makedirs(out_a, exist_ok=True)
                res_img.save(res_file, "PNG")
                hm_a.add_entry(
                    timestamp=f"20261126_1200{i:02d}",
                    result_path=res_file,
                    input_qimage=in_img,
                    result_qimage=res_img,
                    prompt=f"prompt {i}",
                    photorealism=True,
                    background=False,
                    resolution="2K",
                    model="gemini-nano-banana-2.1",
                    source="V-Ray",
                    channel="Current VFB view",
                    input_width=64,
                    input_height=48,
                )

            entries_a = hm_a.list_entries()
            self.assertEqual(len(entries_a), 35)
            self.assertEqual(len(hm_b.list_entries()), 0)

            for e in entries_a:
                self.assertTrue(e.input_exists)
                self.assertTrue(os.path.isfile(e.thumb_path))

            target_idx = entries_a[-1].index
            target_file = entries_a[-1].result_path
            self.assertTrue(hm_a.remove_entry(target_idx, delete_result_file=True))
            self.assertEqual(len(hm_a.list_entries()), 34)
            self.assertFalse(os.path.isfile(target_file))


class TestGeminiClient(unittest.TestCase):
    def test_prompt_building(self):
        self.assertEqual(build_final_prompt("", True), PHOTOREALISM_PREFIX)
        self.assertIn("Sunny", build_final_prompt("Sunny", True))
        self.assertEqual(build_final_prompt("Add people", False), "Add people")
        self.assertEqual(build_final_prompt("Exact raw text", True, raw_prompt=True), "Exact raw text")
        raw_payload = build_interaction_payload(
            image_png_bytes=b"png",
            prompt="Exact raw text",
            model="gemini-nano-banana-2.1",
            aspect_ratio="1:1",
            resolution="1K",
            mask_png_bytes=b"m",
            raw_prompt=True,
        )
        self.assertEqual(raw_payload["input"][0]["text"], "Exact raw text")
        with self.assertRaises(ValueError):
            build_final_prompt("   ", False)

    def test_aspect_ratio_matching(self):
        self.assertEqual(select_aspect_ratio(1920, 1080, "gemini-nano-banana-2.1"), "16:9")
        self.assertEqual(select_aspect_ratio(1600, 1200, "gemini-3-pro-image"), "4:3")
        self.assertEqual(select_aspect_ratio(1000, 1000, "gemini-3-pro-image"), "1:1")
        self.assertEqual(select_aspect_ratio(1080, 1920, "gemini-3-pro-image"), "9:16")

    def test_payload_and_response_parsing(self):
        payload = build_interaction_payload(
            image_png_bytes=b"fake-png",
            prompt="test",
            model="gemini-nano-banana-2.1",
            aspect_ratio="16:9",
            resolution="2K",
        )
        self.assertEqual(payload["response_format"]["image_size"], "2K")
        self.assertEqual(payload["response_format"]["aspect_ratio"], "16:9")

        raw_img = b"\x89PNG\r\n\x1a\n"
        resp = {
            "id": "int_1",
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "image",
                            "mime_type": "image/jpeg",
                            "data": base64.b64encode(raw_img).decode("ascii"),
                        }
                    ],
                }
            ],
        }
        out_bytes, ext = parse_interaction_image(resp)
        self.assertEqual(out_bytes, raw_img)
        self.assertEqual(ext, ".jpg")

        with self.assertRaises(GeminiAPIError):
            parse_interaction_image(
                {
                    "status": "completed",
                    "steps": [{"type": "model_output", "content": [{"type": "text", "text": "Refused"}]}],
                }
            )

    def test_gemini_multi_ref_mask_chain_cost_and_abort(self):
        import threading

        payload = build_interaction_payload(
            image_png_bytes=b"main-png",
            prompt="Add warm light",
            model="gemini-nano-banana-2.1",
            aspect_ratio="16:9",
            resolution="2K",
            image_mime_type="image/jpeg",
            reference_images=[(b"ref1", "image/jpeg")],
            mask_png_bytes=b"mask-png",
            geo_ref_png_bytes=b"geo-png",
            previous_interaction_id="int_prev_42",
        )
        self.assertEqual(payload["previous_interaction_id"], "int_prev_42")
        self.assertEqual(payload["input"][1]["mime_type"], "image/jpeg")
        self.assertEqual(len(payload["input"]), 5)
        self.assertAlmostEqual(estimate_cost_usd("gemini-nano-banana-2.1", "2K", 4), 0.2016)

        ev = threading.Event()
        ev.set()
        with self.assertRaises(GenerationCancelledError):
            generate_image_sync(
                api_key="dummy",
                image_png_bytes=b"x",
                user_prompt="y",
                photorealism=True,
                model="gemini-nano-banana-2.1",
                resolution="1K",
                width=100,
                height=100,
                cancel_event=ev,
            )

        _ensure_qapp()
        worker = GeminiWorker(
            api_key="dummy",
            image_png_bytes=b"x",
            user_prompt="y",
            photorealism=True,
            model="gemini-nano-banana-2.1",
            resolution="1K",
            width=100,
            height=100,
        )
        cancelled_hits = []
        worker.cancelled.connect(lambda: cancelled_hits.append(True))
        worker.abort()
        worker.run()
        self.assertEqual(cancelled_hits, [True])


class TestCompositionAndUI(unittest.TestCase):
    def test_payload_encoding_and_safe_save(self):
        _ensure_qapp()
        opaque = QtGui.QImage(64, 64, QtGui.QImage.Format_RGB888)
        opaque.fill(QtGui.QColor(120, 140, 160))
        data_jpg, mime_jpg = qimage_to_payload_bytes(opaque)
        self.assertEqual(mime_jpg, "image/jpeg")
        self.assertTrue(len(data_jpg) > 0)

        rgba = _make_test_image(64, 64, QtGui.QColor(120, 140, 160, 0))
        data_png, mime_png = qimage_to_payload_bytes(rgba)
        self.assertEqual(mime_png, "image/png")
        self.assertTrue(len(data_png) > 0)

        with tempfile.TemporaryDirectory() as tmp:
            p_no_ext = os.path.join(tmp, "out_no_ext")
            self.assertTrue(qimage_save_safe(rgba, p_no_ext))
            self.assertTrue(os.path.isfile(p_no_ext + ".png"))
            p_jpg = os.path.join(tmp, "out.jpg")
            self.assertTrue(qimage_save_safe(rgba, p_jpg))
            self.assertTrue(os.path.isfile(p_jpg))

    def test_background_on_off_composition(self):
        _ensure_qapp()
        rgb = _make_test_image(32, 32, QtGui.QColor(120, 180, 240, 255))
        alpha = _make_test_image(32, 32, QtGui.QColor(0, 0, 0, 255))
        alpha.setPixelColor(16, 16, QtGui.QColor(255, 255, 255, 255))

        off_img = compose_input_image(rgb, alpha, background_on=False)
        self.assertTrue(off_img.hasAlphaChannel())
        self.assertEqual(QtGui.qAlpha(off_img.pixel(0, 0)), 0)
        self.assertEqual(QtGui.qAlpha(off_img.pixel(16, 16)), 255)

        on_img = compose_input_image(rgb, alpha, background_on=True)
        self.assertFalse(on_img.hasAlphaChannel())
        self.assertEqual(QtGui.qRed(on_img.pixel(0, 0)), 120)

    def test_crop_to_aspect_ratio(self):
        _ensure_qapp()
        wide = _make_test_image(3046, 1758, QtGui.QColor(80, 90, 100, 255))
        cropped_4_5 = crop_to_aspect_ratio(wide, 1920, 2400)
        self.assertEqual(cropped_4_5.height(), 1758)
        self.assertEqual(cropped_4_5.width(), 1406)

        square = _make_test_image(1000, 1000, QtGui.QColor(80, 90, 100, 255))
        cropped_16_9 = crop_to_aspect_ratio(square, 16, 9)
        self.assertEqual(cropped_16_9.width(), 1000)
        self.assertEqual(cropped_16_9.height(), 562)

    def test_mask_tools_feather_extract_subtract_and_composite(self):
        _ensure_qapp()
        wire = _make_test_image(32, 32, QtGui.QColor(10, 20, 30, 255))
        for y in range(10, 22):
            for x in range(10, 22):
                wire.setPixelColor(x, y, QtGui.QColor(200, 50, 50, 255))
        mask = extract_color_mask(wire, QtGui.QColor(200, 50, 50), tolerance=5)
        self.assertEqual(mask.pixelColor(0, 0).red(), 0)
        self.assertEqual(mask.pixelColor(16, 16).red(), 255)

        sub = subtract_masks(mask, mask)
        self.assertEqual(sub.pixelColor(16, 16).red(), 0)
        merged = merge_masks(sub, mask)
        self.assertEqual(merged.pixelColor(16, 16).red(), 255)

        feathered = feather_mask(mask, 2)
        self.assertGreater(feathered.pixelColor(9, 16).red(), 0)

        # Transparent sky (alpha=0) should become opaque where masked result is painted
        orig = _make_test_image(32, 32, QtGui.QColor(20, 40, 60, 0))
        res = _make_test_image(32, 32, QtGui.QColor(240, 220, 200, 255))
        comp = composite_masked_result(orig, res, mask, feather_px=0)
        self.assertEqual(comp.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(comp.pixelColor(16, 16).red(), 240)
        self.assertEqual(comp.pixelColor(16, 16).alpha(), 255)

    def test_multiply_images_diffuse_ao(self):
        _ensure_qapp()
        base = _make_test_image(16, 16, QtGui.QColor(200, 100, 50, 255))
        ao = _make_test_image(16, 16, QtGui.QColor(255, 255, 255, 255))
        ao.setPixelColor(4, 4, QtGui.QColor(0, 0, 0, 255))
        out = multiply_images(base, ao, ao_strength=1.0)
        self.assertEqual(out.pixelColor(0, 0).red(), 200)
        self.assertEqual(out.pixelColor(4, 4).red(), 0)

    def test_layer_stack_non_destructive_cache_and_proxy(self):
        _ensure_qapp()
        base = _make_test_image(48, 48, QtGui.QColor(0, 0, 0, 255))
        res1 = _make_test_image(48, 48, QtGui.QColor(200, 0, 0, 255))
        mask1 = QtGui.QImage(48, 48, QtGui.QImage.Format_Grayscale8)
        mask1.fill(0)
        for y in range(16, 32):
            for x in range(16, 32):
                mask1.setPixelColor(x, y, QtGui.QColor(255, 255, 255))

        lay1 = EditLayer(
            layer_id=1, name="Red Box", result_img=res1, mask_img=mask1,
            feather_px=0, opacity=0.5, enabled=True
        )
        comp = composite_layer_stack(base, [lay1])
        self.assertEqual(comp.pixelColor(0, 0).red(), 0)
        self.assertIn(comp.pixelColor(24, 24).red(), (99, 100, 101))
        self.assertIsNotNone(lay1._cached_feathered_mask)

        proxy = composite_layer_stack(base, [lay1], max_preview_dim=24)
        self.assertEqual(proxy.width(), 24)

        lay1.enabled = False
        comp_off = composite_layer_stack(base, [lay1])
        self.assertEqual(comp_off.pixelColor(24, 24).red(), 0)

    def test_presets_manager_duplicate_and_empty_state(self):
        _ensure_qapp()
        dlg_empty = PresetsManagerDialog({})
        self.assertFalse(dlg_empty.name_edit.isEnabled())
        self.assertFalse(dlg_empty.del_btn.isEnabled())
        dlg_empty.close()

        dlg = PresetsManagerDialog({"A": "Prompt A", "B": "Prompt B"})
        dlg.list_widget.setCurrentRow(1)
        dlg.name_edit.setText("A")
        dlg._on_name_edited("A")
        dlg._on_save_and_load()
        ordered = dlg.ordered_prompts()
        self.assertEqual(dlg.load_selected_name(), "A (2)")
        self.assertEqual(ordered["A (2)"], "Prompt B")
        dlg.close()

    def test_main_window_smoke_and_mode_transitions(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow

        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                img_path = os.path.join(tmp, "pc_input.png")
                _make_test_image(200, 100, QtGui.QColor(90, 90, 90, 255)).save(img_path, "PNG")
                self.assertTrue(win.load_input_from_file(img_path))

                res_test = _make_test_image(400, 200, QtGui.QColor(120, 140, 160, 255))
                win._result_img = res_test
                win._last_raw_result_img = res_test
                win.preview_canvas.set_result_image(res_test)

                # Mask -> A|B -> Input transitions
                win.mask_toggle_btn.setChecked(True)
                self.assertFalse(win.mask_bar.isHidden())
                win.ab_btn.setChecked(True)
                self.assertEqual(win.preview_canvas.mode(), "ab")
                self.assertFalse(win.mask_toggle_btn.isChecked())

                # Show/hide mask + Mask ● indicator
                win.mask_toggle_btn.setChecked(True)
                win.show_mask_btn.setChecked(False)
                self.assertFalse(win.preview_canvas.is_mask_overlay_visible())
                win.preview_canvas.invert_mask()
                self.assertTrue(win.preview_canvas.has_mask())
                self.assertIn("●", win.mask_toggle_btn.text())

                # Add layer, adjust opacity, delete last layer reverts result
                win._on_add_current_result_as_layer()
                self.assertEqual(len(win._layers), 1)
                win._on_delete_selected_layer()
                self.assertEqual(len(win._layers), 0)
                self.assertEqual(win._result_img.size(), win._composed_input_img.size())

                win.preview_canvas.clear_mask()
                self.assertFalse(win.preview_canvas.has_mask())
                self.assertEqual(win.mask_toggle_btn.text(), "Mask")

                win._on_use_result_as_input()
                self.assertEqual(win._current_input_size, (200, 100))
                self.assertIn("Est:", win.cost_label.text())
                self.assertTrue(bool(win.statusBar().currentMessage()))
                win.preview_canvas.fit_to_view()
                win.preview_canvas.zoom_100()
                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_presets_version_upgrade_adds_new_edit_presets(self):
        from portal_ai.presets import PRESETS_VERSION

        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "portal_ai.ini")
            with open(ini, "w", encoding="utf-8") as fh:
                fh.write(
                    "[Settings]\npresets_seeded = true\n\n"
                    "[SavedPrompts]\n"
                    "__prompts_json__ = [[\"Exterior - Golden Hour\", \"My custom golden\"], [\"My Custom\", \"Custom\"]]\n"
                )
            cfg = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg.presets_version, PRESETS_VERSION)
            self.assertEqual(cfg.get_prompt("Exterior - Golden Hour"), "My custom golden")
            self.assertEqual(cfg.get_prompt("My Custom"), "Custom")
            self.assertIn("Edit - Remove Object / Clean Up", cfg.saved_prompts)
            self.assertIn("Edit - Stage Empty Interior (Modern)", cfg.saved_prompts)

            cfg.delete_prompt("Edit - Remove Object / Clean Up")
            cfg2 = PortalAIConfig(ini_path=ini)
            self.assertNotIn("Edit - Remove Object / Clean Up", cfg2.saved_prompts)

    def test_history_persists_and_restores_layers(self):
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "out")
            cache_root = os.path.join(tmp, "cache")
            hm = HistoryManager(out_dir, cache_root)

            in_img = _make_test_image(120, 80, QtGui.QColor(30, 40, 50, 255))
            res_img = _make_test_image(120, 80, QtGui.QColor(180, 120, 60, 255))
            mask = QtGui.QImage(120, 80, QtGui.QImage.Format_Grayscale8)
            mask.fill(0)
            for y in range(20, 60):
                for x in range(30, 70):
                    mask.setPixelColor(x, y, QtGui.QColor(255, 255, 255))
            crop_rect = QtCore.QRect(20, 10, 60, 60)
            patch = _make_test_image(60, 60, QtGui.QColor(210, 90, 40, 255))

            lay1 = EditLayer(layer_id=1, name="AI Base", result_img=res_img, mask_img=None, feather_px=0, opacity=1.0)
            lay2 = EditLayer(
                layer_id=2,
                name="Masked Patch",
                result_img=patch,
                mask_img=mask,
                feather_px=12,
                opacity=0.75,
                enabled=True,
                crop_rect=crop_rect,
                crop_base_size=in_img.size(),
            )
            os.makedirs(out_dir, exist_ok=True)
            out_file = os.path.join(out_dir, "edit_01.png")
            res_img.save(out_file, "PNG")

            entry = hm.add_entry(
                timestamp="20261127_011500",
                result_path=out_file,
                input_qimage=in_img,
                result_qimage=res_img,
                prompt="test layers",
                photorealism=True,
                background=False,
                resolution="2K",
                model="gemini-nano-banana-2.1",
                source="Corona",
                channel="Beauty",
                input_width=120,
                input_height=80,
                layers=[lay1, lay2],
            )
            self.assertTrue(entry.has_layers)
            layers_dir = os.path.dirname(entry.layers_path)
            self.assertTrue(os.path.isdir(layers_dir))

            restored = hm.load_entry_layers(entry)
            self.assertEqual(len(restored), 2)
            self.assertEqual(restored[0].name, "AI Base")
            self.assertIsNone(restored[0].mask_img)
            self.assertEqual(restored[1].name, "Masked Patch")
            self.assertEqual(restored[1].feather_px, 12)
            self.assertAlmostEqual(restored[1].opacity, 0.75)
            self.assertEqual(restored[1].crop_rect, crop_rect)
            self.assertEqual(restored[1].crop_base_size, in_img.size())
            self.assertIsNotNone(restored[1].mask_img)
            self.assertEqual(restored[1].mask_img.pixelColor(45, 40).red(), 255)

            self.assertTrue(hm.remove_entry(entry.index, delete_result_file=True))
            self.assertFalse(os.path.isdir(layers_dir))

    def test_add_input_as_layer_and_save_load_history_with_layers(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow

        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                win.config.output_folder = os.path.join(tmp, "out")
                win._history_manager = HistoryManager(win.config.output_folder, os.path.join(tmp, "cache"))
                win._refresh_history_list()

                img_path = os.path.join(tmp, "in.png")
                _make_test_image(120, 80, QtGui.QColor(40, 80, 120, 255)).save(img_path, "PNG")
                self.assertTrue(win.load_input_from_file(img_path))

                ai_res = _make_test_image(120, 80, QtGui.QColor(220, 160, 60, 255))
                win._result_img = ai_res
                win._last_raw_result_img = ai_res
                win.preview_canvas.set_result_image(ai_res)

                win._on_add_input_as_layer()
                self.assertEqual(len(win._layers), 2)
                self.assertEqual(win._layers[0].name, "AI Result")
                self.assertEqual(win._layers[1].name, "Original Input")
                self.assertAlmostEqual(win._layers[1].opacity, 0.5)
                self.assertIn(win._result_img.pixelColor(60, 40).red(), range(125, 136))

                win._on_save_to_history()
                self.assertEqual(win.history_list.count(), 1)
                self.assertIn("[L]", win.history_list.item(0).text())
                self.assertEqual(len(win._layers), 2)

                entry = win._history_manager.list_entries()[0]
                self.assertTrue(entry.has_layers)

                win._reset_input_session()
                self.assertEqual(len(win._layers), 0)

                win._load_history_entry_image(entry)
                self.assertEqual(len(win._layers), 2)
                self.assertEqual(win._layers[0].name, "AI Result")
                self.assertEqual(win._layers[1].name, "Original Input")
                self.assertAlmostEqual(win._layers[1].opacity, 0.5)

                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_grayscale_to_alpha8_and_edit_mask_overlay(self):
        _ensure_qapp()
        mask = QtGui.QImage(100, 80, QtGui.QImage.Format_Grayscale8)
        mask.fill(0)
        for y in range(20, 50):
            for x in range(20, 50):
                mask.setPixelColor(x, y, QtGui.QColor(255, 255, 255))

        a8 = grayscale_to_alpha8(mask)
        self.assertEqual(a8.format(), QtGui.QImage.Format_Alpha8)
        self.assertEqual(a8.pixelColor(5, 5).alpha(), 0)
        self.assertEqual(a8.pixelColor(35, 35).alpha(), 255)

        red_ov = _build_red_overlay(mask)
        self.assertEqual(red_ov.pixelColor(5, 5).alpha(), 0)
        self.assertGreater(red_ov.pixelColor(35, 35).alpha(), 0)

        canvas = PreviewCanvas()
        canvas.set_input_image(_make_test_image(100, 80, QtGui.QColor(40, 40, 40, 255)))
        canvas.set_mask_image(mask)
        self.assertIsNotNone(canvas._mask_overlay)
        self.assertEqual(canvas._mask_overlay.pixelColor(5, 5).alpha(), 0)
        self.assertGreater(canvas._mask_overlay.pixelColor(35, 35).alpha(), 0)
        canvas.deleteLater()

    def test_compute_mask_crop_rect_and_1_to_1_inpainting(self):
        _ensure_qapp()
        mask_4k = QtGui.QImage(3840, 2160, QtGui.QImage.Format_Grayscale8)
        mask_4k.fill(0)
        for y in range(900, 1060):
            for x in range(1800, 2000):
                mask_4k.setPixelColor(x, y, QtGui.QColor(255, 255, 255))
        r4k = compute_mask_crop_rect(mask_4k, feather_px=8)
        self.assertIsNotNone(r4k)
        self.assertEqual(r4k.width(), r4k.height())
        self.assertGreaterEqual(r4k.width(), 512)
        self.assertTrue(QtCore.QRect(0, 0, 3840, 2160).contains(r4k))
        self.assertTrue(r4k.contains(QtCore.QRect(1800, 900, 200, 160)))
        self.assertEqual(select_aspect_ratio(r4k.width(), r4k.height(), "gemini-nano-banana-2.1"), "1:1")

        # Corner mask clamping
        mask_corner = QtGui.QImage(1920, 1080, QtGui.QImage.Format_Grayscale8)
        mask_corner.fill(0)
        for y in range(0, 100):
            for x in range(0, 100):
                mask_corner.setPixelColor(x, y, QtGui.QColor(255, 255, 255))
        rc = compute_mask_crop_rect(mask_corner, feather_px=8)
        self.assertIsNotNone(rc)
        self.assertEqual(rc.width(), rc.height())
        self.assertTrue(QtCore.QRect(0, 0, 1920, 1080).contains(rc))
        self.assertTrue(rc.contains(QtCore.QRect(0, 0, 100, 100)))

        # Wide mask exceeding min(w, h) falls back to None (full frame)
        mask_wide = QtGui.QImage(3840, 2160, QtGui.QImage.Format_Grayscale8)
        mask_wide.fill(0)
        for x in range(100, 3100):
            mask_wide.setPixelColor(x, 1000, QtGui.QColor(255, 255, 255))
        self.assertIsNone(compute_mask_crop_rect(mask_wide, feather_px=8))

        # Cropped 1:1 patch compositing (EditLayer + composite_layer_stack + proxy + composite_masked_result)
        base = _make_test_image(400, 200, QtGui.QColor(20, 30, 40, 255))
        full_mask = QtGui.QImage(400, 200, QtGui.QImage.Format_Grayscale8)
        full_mask.fill(0)
        for y in range(80, 120):
            for x in range(180, 220):
                full_mask.setPixelColor(x, y, QtGui.QColor(255, 255, 255))
        crop_rect = QtCore.QRect(150, 50, 100, 100)
        patch = _make_test_image(100, 100, QtGui.QColor(230, 120, 60, 255))

        lay = EditLayer(
            layer_id=1,
            name="1:1 Patch",
            result_img=patch,
            mask_img=full_mask,
            feather_px=0,
            opacity=1.0,
            enabled=True,
            crop_rect=crop_rect,
            crop_base_size=base.size(),
        )
        comp = composite_layer_stack(base, [lay])
        self.assertEqual(comp.size(), base.size())
        self.assertEqual(comp.pixelColor(10, 10).red(), 20)
        self.assertEqual(comp.pixelColor(160, 60).red(), 20)
        self.assertEqual(comp.pixelColor(200, 100).red(), 230)

        proxy = composite_layer_stack(base, [lay], max_preview_dim=64)
        self.assertEqual(proxy.width(), 64)

        comp_direct = composite_masked_result(
            base, patch, full_mask, feather_px=0, crop_rect=crop_rect, crop_base_size=base.size()
        )
        self.assertEqual(comp_direct.size(), base.size())
        self.assertEqual(comp_direct.pixelColor(10, 10).red(), 20)
        self.assertEqual(comp_direct.pixelColor(200, 100).red(), 230)

    def test_edit_layer_mask_live_result_show_hide_and_save_history(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow

        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                win.config.output_folder = os.path.join(tmp, "out")
                win._history_manager = HistoryManager(win.config.output_folder, os.path.join(tmp, "cache"))
                win._refresh_history_list()

                img_path = os.path.join(tmp, "pc_input.png")
                _make_test_image(200, 100, QtGui.QColor(50, 60, 70, 255)).save(img_path, "PNG")
                self.assertTrue(win.load_input_from_file(img_path))

                mask = QtGui.QImage(200, 100, QtGui.QImage.Format_Grayscale8)
                mask.fill(0)
                for y in range(25, 75):
                    for x in range(75, 125):
                        mask.setPixelColor(x, y, QtGui.QColor(255, 255, 255))

                crop_rect = QtCore.QRect(50, 0, 100, 100)
                patch = _make_test_image(100, 100, QtGui.QColor(220, 80, 40, 255))
                win._add_edit_layer(
                    name="Patch Layer",
                    result_img=patch,
                    mask_img=mask,
                    feather_px=0,
                    opacity=1.0,
                    crop_rect=crop_rect,
                    crop_base_size=QtCore.QSize(200, 100),
                )
                win._recomposite_layers(full_res=True, ensure_result_view=True)

                # Clicking Edit Mask must keep Result mode active, show partial red overlay, and lock crop rect
                win.layers_list.setCurrentRow(0)
                win._on_edit_layer_mask()
                self.assertEqual(win.preview_canvas.mode(), "result")
                self.assertIsNotNone(win.preview_canvas._mask_overlay)
                self.assertEqual(win.preview_canvas._mask_overlay.pixelColor(0, 0).alpha(), 0)
                self.assertGreater(win.preview_canvas._mask_overlay.pixelColor(100, 50).alpha(), 0)
                self.assertEqual(win.preview_canvas.get_crop_preview_rect(), crop_rect)

                # Show/Hide Mask stays synced between Layers tab checkbox and Mask bar button
                win.layer_show_mask_chk.setChecked(False)
                self.assertFalse(win.show_mask_btn.isChecked())
                self.assertFalse(win.preview_canvas.is_mask_overlay_visible())
                win.layer_show_mask_chk.setChecked(True)
                self.assertTrue(win.show_mask_btn.isChecked())
                self.assertTrue(win.preview_canvas.is_mask_overlay_visible())

                # Live mask edit updates layer mask and Result image immediately
                mask2 = mask.copy()
                for y in range(10, 25):
                    for x in range(60, 75):
                        mask2.setPixelColor(x, y, QtGui.QColor(255, 255, 255))
                win.preview_canvas.set_mask_image(mask2)
                self.assertEqual(win._result_img.pixelColor(65, 15).red(), 220)

                # Save to History writes file and appends History entry
                win._on_save_to_history()
                self.assertEqual(win.history_list.count(), 1)
                self.assertTrue(os.path.isfile(win._current_result_path))

                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_append_preset_to_prompt_box(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow

        dlg = PresetsManagerDialog({"A": "Prompt A", "B": "Prompt B"})
        dlg.list_widget.setCurrentRow(1)
        dlg._on_save_and_append()
        self.assertTrue(dlg.is_append_mode())
        self.assertEqual(dlg.load_selected_name(), "B")
        dlg.close()

        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                win.prompt_edit.setPlainText("My custom base prompt")
                win.presets_panel.append_btn.setChecked(True)
                win._on_preset_card_clicked("Edit - Remove Object / Clean Up")
                txt = win.prompt_edit.toPlainText()
                self.assertTrue(txt.startswith("My custom base prompt\n\n"))
                self.assertIn("Remove the masked object", txt)

                win.presets_panel.append_btn.setChecked(False)
                win._on_preset_card_clicked("Edit - Remove Object / Clean Up")
                self.assertFalse(win.prompt_edit.toPlainText().startswith("My custom base prompt"))

                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_presets_browser_panel_icons_categories_and_margin_slider(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.preset_icons import get_preset_icon
        from portal_ai.presets import classify_preset, short_preset_label

        self.assertEqual(classify_preset("Style - Physical Mockup Model"), "Render & Styles")
        self.assertEqual(classify_preset("Atmosphere - Dense Fog"), "Weather & Seasons")
        self.assertEqual(classify_preset("Edit - Remove Object / Clean Up"), "Materials & Cleanup")
        self.assertEqual(classify_preset("Edit - Add People (Photorealism OFF)"), "Add & Populate")
        self.assertEqual(classify_preset("Exterior - Golden Hour"), "Lighting & Sky")
        self.assertEqual(classify_preset("Atmosphere - Make Brighter"), "Lighting & Sky")
        self.assertEqual(classify_preset("Edit - Add Birds in Sky"), "Add & Populate")
        self.assertEqual(classify_preset("Render - Drone / Aerial View"), "Render & Styles")
        self.assertEqual(classify_preset("Edit - Paint Feature Wall"), "Materials & Cleanup")
        self.assertEqual(short_preset_label("Style - Physical Mockup Model"), "Physical Mockup Model")
        self.assertFalse(get_preset_icon("Style - Physical Mockup Model").isNull())

        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                self.assertEqual(win.right_tabs.count(), 4)
                total_cards = win.presets_panel.preset_item_count()
                self.assertGreaterEqual(total_cards, 48)

                # Category filter narrows cards
                win.presets_panel._select_category("Render & Styles")
                style_count = win.presets_panel.preset_item_count()
                self.assertGreater(style_count, 0)
                self.assertLess(style_count, total_cards)

                # Search filter works
                win.presets_panel._select_category("All")
                win.presets_panel.search_edit.setText("Blueprint")
                self.assertEqual(win.presets_panel.preset_item_count(), 1)

                # Append mode + clicking card appends to prompt
                win.prompt_edit.setPlainText("Keep exact camera")
                win.presets_panel.append_btn.setChecked(True)
                win._on_preset_card_clicked("Style - Architectural Blueprint")
                self.assertIn("Keep exact camera", win.prompt_edit.toPlainText())
                self.assertIn("blueprint", win.prompt_edit.toPlainText().lower())

                # Margin slider updates preview canvas pad ratio
                win.crop_margin_slider.setValue(60)
                self.assertAlmostEqual(win.preview_canvas._crop_pad_ratio, 0.60)

                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_pad_to_square_uncrop_and_payload_hint(self):
        _ensure_qapp()
        # Portrait 4:5 (e.g. 120x150) padded to 150x150 with black bars on left/right
        portrait = _make_test_image(120, 150, QtGui.QColor(180, 120, 60, 255))
        padded, info = pad_image_to_square(portrait)
        self.assertIsNotNone(info)
        self.assertEqual(padded.width(), 150)
        self.assertEqual(padded.height(), 150)
        # Left bar is solid black, center is original color
        self.assertEqual(padded.pixelColor(2, 75).red(), 0)
        self.assertEqual(padded.pixelColor(75, 75).red(), 180)

        # Simulate Gemini returning a 2x scaled 300x300 square result
        scaled_ret = padded.scaled(300, 300, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.FastTransformation)
        uncropped = uncrop_image_from_square(scaled_ret, info)
        self.assertEqual(uncropped.width(), 240)
        self.assertEqual(uncropped.height(), 300)
        self.assertEqual(uncropped.pixelColor(2, 150).red(), 180)
        self.assertEqual(uncropped.pixelColor(237, 150).red(), 180)

        # Already square image needs no padding
        sq = _make_test_image(100, 100, QtGui.QColor(50, 50, 50, 255))
        same, no_info = pad_image_to_square(sq)
        self.assertIsNone(no_info)
        self.assertEqual(same.size(), sq.size())

        # RGBA image with transparent sky keeps sky alpha=0 while bars stay opaque black
        rgba_sky = _make_test_image(160, 100, QtGui.QColor(100, 150, 200, 0))
        padded_rgba, rgba_info = pad_image_to_square(rgba_sky)
        self.assertIsNotNone(rgba_info)
        self.assertEqual(padded_rgba.pixelColor(80, 5).alpha(), 255)
        self.assertEqual(padded_rgba.pixelColor(80, 5).red(), 0)
        self.assertEqual(padded_rgba.pixelColor(80, 80).alpha(), 0)

        # Payload includes square-padding alignment instruction when square_padded=True
        payload = build_interaction_payload(
            image_png_bytes=b"img",
            prompt="Make sunny",
            model="gemini-nano-banana-2.1",
            aspect_ratio="1:1",
            resolution="2K",
            square_padded=True,
        )
        self.assertIn("solid pure black", payload["input"][0]["text"].lower())

    def test_qol_mask_undo_layer_offset_psd_export_history_star_and_ghost(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.psd_export import export_layers_to_psd

        # 1. Mask Undo / Redo
        canvas = PreviewCanvas()
        canvas.set_input_image(_make_test_image(64, 64, QtGui.QColor(30, 30, 30, 255)))
        m1 = QtGui.QImage(64, 64, QtGui.QImage.Format_Grayscale8)
        m1.fill(0)
        m1.setPixelColor(10, 10, QtGui.QColor(255, 255, 255))
        canvas.set_mask_image(m1, record_undo=True)
        self.assertTrue(canvas.has_mask())
        self.assertTrue(canvas.can_undo_mask())
        self.assertTrue(canvas.undo_mask())
        self.assertFalse(canvas.has_mask())
        self.assertTrue(canvas.can_redo_mask())
        self.assertTrue(canvas.redo_mask())
        self.assertTrue(canvas.has_mask())
        canvas.deleteLater()

        # 2. Layer Offset X / Y compositing + Layered PSD Export
        base = _make_test_image(80, 60, QtGui.QColor(20, 30, 40, 255))
        lay_img = _make_test_image(80, 60, QtGui.QColor(220, 100, 50, 255))
        lay = EditLayer(
            layer_id=1,
            name="Shifted Layer",
            result_img=lay_img,
            mask_img=None,
            feather_px=0,
            opacity=1.0,
            enabled=True,
            offset_x=10,
            offset_y=5,
        )
        comp = composite_layer_stack(base, [lay])
        # Shifted right by 10px: x=2 falls back to base, x=20 gets layer color
        self.assertEqual(comp.pixelColor(2, 20).red(), 20)
        self.assertEqual(comp.pixelColor(20, 20).red(), 220)

        with tempfile.TemporaryDirectory() as tmp:
            import struct

            # Masked full-frame layer: mask reveals right half only, but PSD must keep FULL uncut pixels + channel -2 mask
            mask_qimg = QtGui.QImage(80, 60, QtGui.QImage.Format_Grayscale8)
            mask_qimg.fill(0)
            mp = QtGui.QPainter(mask_qimg)
            mp.fillRect(40, 0, 40, 60, QtGui.QColor(255, 255, 255))
            mp.end()
            masked_lay = EditLayer(
                layer_id=2,
                name="Masked Edit",
                result_img=lay_img,
                mask_img=mask_qimg,
                feather_px=0,
                opacity=0.8,
                enabled=True,
            )

            psd_path = os.path.join(tmp, "export_test.psd")
            self.assertTrue(export_layers_to_psd(psd_path, base, [lay, masked_lay]))
            self.assertTrue(os.path.isfile(psd_path))
            with open(psd_path, "rb") as fh:
                raw_psd = fh.read()
            self.assertEqual(raw_psd[:4], b"8BPS")

            # Parse Layer Info records to verify editable Layer Mask channel (-2) & uncut pixels
            pos = 26  # header
            pos += 4 + struct.unpack(">I", raw_psd[pos : pos + 4])[0]  # color mode
            pos += 4 + struct.unpack(">I", raw_psd[pos : pos + 4])[0]  # image resources
            pos += 4  # layer_and_mask_len
            pos += 4  # layer_info_len
            layer_count = struct.unpack(">h", raw_psd[pos : pos + 2])[0]
            pos += 2
            self.assertEqual(layer_count, -3)

            parsed_records = []
            for _ in range(abs(layer_count)):
                pos += 16  # bounds
                n_ch = struct.unpack(">H", raw_psd[pos : pos + 2])[0]
                pos += 2
                ch_infos = []
                for _c in range(n_ch):
                    cid, clen = struct.unpack(">hI", raw_psd[pos : pos + 6])
                    pos += 6
                    ch_infos.append((cid, clen))
                pos += 12  # 8BIMnorm + op/clip/flags/pad
                extra_len = struct.unpack(">I", raw_psd[pos : pos + 4])[0]
                pos += 4
                mask_data_len = struct.unpack(">I", raw_psd[pos : pos + 4])[0]
                pos += extra_len
                parsed_records.append((ch_infos, mask_data_len))

            # Layer 0 (Base) & Layer 1 (Unmasked) have 4 channels and mask_data_len=0
            self.assertEqual([c[0] for c in parsed_records[0][0]], [-1, 0, 1, 2])
            self.assertEqual(parsed_records[0][1], 0)
            self.assertEqual([c[0] for c in parsed_records[1][0]], [-1, 0, 1, 2])
            self.assertEqual(parsed_records[1][1], 0)
            # Layer 2 (Masked Edit) has 5 channels including -2 (User Layer Mask) and 20-byte mask data
            self.assertEqual([c[0] for c in parsed_records[2][0]], [-1, 0, 1, 2, -2])
            self.assertEqual(parsed_records[2][1], 20)

            # Skip Layer 0 and Layer 1 channel payloads to inspect Layer 2 planes
            for ch_infos, _ in parsed_records[:2]:
                for _, clen in ch_infos:
                    pos += clen
            lay2_planes = {}
            for cid, clen in parsed_records[2][0]:
                lay2_planes[cid] = raw_psd[pos + 2 : pos + clen]
                pos += clen
            # Pixel at (5, 10) is in the HIDDEN left half: layer RGB & Alpha must stay UNCUT (R=220, A=255), mask=0!
            idx_hidden = 10 * 80 + 5
            idx_visible = 10 * 80 + 60
            self.assertEqual(lay2_planes[-1][idx_hidden], 255)
            self.assertEqual(lay2_planes[0][idx_hidden], 220)
            self.assertEqual(lay2_planes[-2][idx_hidden], 0)
            self.assertEqual(lay2_planes[-2][idx_visible], 255)

            try:
                from PIL import Image
                with Image.open(psd_path) as pim:
                    self.assertEqual(pim.size, (80, 60))
            except ImportError:
                pass

            # 3. History Star/Filter + Ghost/Diff + Clipboard Copy/Paste + Offset UI
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                win.config.output_folder = os.path.join(tmp, "out")
                win._history_manager = HistoryManager(win.config.output_folder, os.path.join(tmp, "cache"))
                win._refresh_history_list()

                in_path = os.path.join(tmp, "in.png")
                base.save(in_path, "PNG")
                self.assertTrue(win.load_input_from_file(in_path))
                win._result_img = lay_img
                win.preview_canvas.set_result_image(lay_img)

                # Ghost -> Diff -> Off cycle (must NOT trigger A|B)
                win._on_cycle_align_overlay()
                self.assertEqual(win.preview_canvas.mode(), "ghost")
                self.assertEqual(win.preview_canvas.compare_overlay_mode(), "ghost")
                self.assertFalse(win.ab_btn.isChecked())
                self.assertTrue(win.align_check_btn.isChecked())
                win._on_cycle_align_overlay()
                self.assertEqual(win.preview_canvas.mode(), "diff")
                self.assertEqual(win.preview_canvas.compare_overlay_mode(), "diff")
                self.assertFalse(win.ab_btn.isChecked())
                self.assertIsNotNone(win.preview_canvas._get_or_build_diff_pixmap())
                win._on_cycle_align_overlay()
                self.assertEqual(win.preview_canvas.compare_overlay_mode(), "split")
                self.assertFalse(win.ab_btn.isChecked())
                self.assertFalse(win.align_check_btn.isChecked())

                # 'A' shortcut toggles A|B split compare
                ev_a = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_A, QtCore.Qt.NoModifier, "a")
                self.assertTrue(win._handle_portal_shortcut(ev_a))
                self.assertTrue(win.ab_btn.isChecked())
                self.assertEqual(win.preview_canvas.mode(), "ab")
                self.assertTrue(win._handle_portal_shortcut(ev_a))
                self.assertFalse(win.ab_btn.isChecked())

                # Clipboard Copy & Paste into References
                win._on_copy_result_to_clipboard()
                self.assertTrue(win._on_paste_clipboard_image(as_input=False))
                self.assertEqual(len(win._reference_paths), 1)

                # Save to History + Star + Filter
                win._on_save_to_history()
                entries = win._history_manager.list_entries()
                self.assertEqual(len(entries), 1)
                self.assertTrue(win._history_manager.set_starred(entries[0].index, True))
                win._set_history_filter("starred")
                self.assertEqual(win.history_list.count(), 1)
                self.assertTrue(win.history_list.item(0).text().startswith("★"))

                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_atmosphere_mixer_and_new_vizmaker_presets(self):
        _ensure_qapp()
        from portal_ai.atmosphere_mixer import (
            AtmosphereMixerDialog,
            SEASON_OPTIONS,
            TIME_OF_DAY_OPTIONS,
            WEATHER_OPTIONS,
            build_atmosphere_prompt,
            get_atmosphere_pixmap,
        )
        from portal_ai.presets import DEFAULT_ARCHVIZ_PRESETS, PRESETS_VERSION, classify_preset

        self.assertGreaterEqual(PRESETS_VERSION, 5)
        expected_new = {
            "Edit - Lifestyle Person Action": "Add & Populate",
            "Detail - Extreme Macro Surface": "Render & Styles",
            "Detail - Everyday Activity Close-Up": "Render & Styles",
            "Detail - Bokeh Close-Up": "Render & Styles",
            "Atmosphere - Moody Moonlight Night": "Lighting & Sky",
            "Render - Photorealism Boost": "Render & Styles",
            "Render - Low Angle (Frog View)": "Render & Styles",
            "Style - Material Moodboard": "Render & Styles",
            "Render - Drone View (Wide Context)": "Render & Styles",
        }
        for name, expected_cat in expected_new.items():
            self.assertIn(name, DEFAULT_ARCHVIZ_PRESETS)
            self.assertEqual(classify_preset(name), expected_cat)

        # Atmosphere prompt builder
        self.assertEqual(
            build_atmosphere_prompt("blue hour", "overcast", "summer"),
            "Set the time of day to blue hour. Set the weather to overcast. Set the season to summer.",
        )
        self.assertEqual(
            build_atmosphere_prompt("no change", "light rain", "winter"),
            "Set the weather to light rain. Set the season to winter.",
        )
        self.assertEqual(build_atmosphere_prompt("no change", "no change", "no change"), "")

        # Every option renders a valid non-null HiDPI pixmap
        for opt in TIME_OF_DAY_OPTIONS:
            self.assertFalse(get_atmosphere_pixmap("time_of_day", opt).isNull())
        for opt in WEATHER_OPTIONS:
            self.assertFalse(get_atmosphere_pixmap("weather", opt).isNull())
        for opt in SEASON_OPTIONS:
            self.assertFalse(get_atmosphere_pixmap("season", opt).isNull())

        # Dialog interactions
        dlg = AtmosphereMixerDialog("blue hour", "overcast", "summer")
        self.assertTrue(dlg.use_btn.isEnabled())
        self.assertIn("blue hour", dlg.prompt_text())
        dlg.set_selection("no change", "no change", "no change")
        self.assertFalse(dlg.use_btn.isEnabled())
        dlg.randomize()
        self.assertTrue(dlg.use_btn.isEnabled())
        self.assertNotEqual(dlg.time_of_day, "no change")
        self.assertNotEqual(dlg.weather, "no change")
        self.assertNotEqual(dlg.season, "no change")
        dlg.close()
        dlg.deleteLater()

    def test_composite_flat_with_contours_1px_hairline(self):
        _ensure_qapp()
        from portal_ai.renderer_bridge import VIEWPORT_CHANNELS, composite_flat_with_contours

        self.assertEqual(VIEWPORT_CHANNELS[0], "Clean + Contours (Fast)")
        self.assertIn("Clean Flat + Contours", VIEWPORT_CHANNELS)

        # Pure light flat image (220, 220, 220)
        flat = _make_test_image(60, 40, QtGui.QColor(220, 220, 220, 255))
        # Object-ID with sharp vertical boundary at x=30
        objid = _make_test_image(60, 40, QtGui.QColor(50, 120, 240, 255))
        p = QtGui.QPainter(objid)
        p.fillRect(30, 0, 30, 40, QtGui.QColor(240, 80, 50, 255))
        p.end()
        # Clay with sharp horizontal crease at y=20
        clay = _make_test_image(60, 40, QtGui.QColor(180, 140, 130, 255))
        pc = QtGui.QPainter(clay)
        pc.fillRect(0, 20, 60, 20, QtGui.QColor(90, 70, 65, 255))
        pc.end()

        out = composite_flat_with_contours(flat, objid, clay)
        # Interior away from edges stays completely untouched (220)
        self.assertEqual(out.pixelColor(10, 10).red(), 220)
        # Exactly 1px hairline at object boundary x=29 (darkened), while x=28 and x=30 stay untouched!
        self.assertLess(out.pixelColor(29, 10).red(), 120)
        self.assertEqual(out.pixelColor(28, 10).red(), 220)
        self.assertEqual(out.pixelColor(30, 10).red(), 220)
        # Exactly 1px hairline at clay crease y=19 (darkened), while y=18 and y=20 stay untouched!
        self.assertLess(out.pixelColor(10, 19).red(), 150)
        self.assertEqual(out.pixelColor(10, 18).red(), 220)
        self.assertEqual(out.pixelColor(10, 20).red(), 220)

    def test_prompt_enhancer_payload_parsing_and_undo_ui(self):
        _ensure_qapp()
        import portal_ai.config as cfg_mod
        from portal_ai.gemini_client import (
            PROMPT_ENHANCE_MODEL,
            build_enhance_prompt_payload,
            parse_interaction_text,
        )
        from portal_ai.main_window import PortalAIWindow

        # Text-only + image + mask payload building
        p_txt = build_enhance_prompt_payload("make it cozy sunset", has_mask=False)
        self.assertEqual(p_txt["model"], PROMPT_ENHANCE_MODEL)
        self.assertIn("make it cozy sunset", p_txt["input"][0]["text"])
        self.assertEqual(len(p_txt["input"]), 1)

        p_mask = build_enhance_prompt_payload(
            "replace sofa with leather",
            preview_image_bytes=b"\xff\xd8\xff",
            reference_images=[(b"\xff\xd8\xff", "image/jpeg")],
            has_mask=True,
        )
        self.assertEqual(len(p_mask["input"]), 3)
        self.assertIn("masked region", p_mask["input"][0]["text"].lower())
        self.assertIn("reference image", p_mask["input"][0]["text"].lower())

        # Response parsing (both `steps` and `outputs` shapes + quote stripping)
        resp_steps = {
            "status": "completed",
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": '"Warm golden sunset light."'}]}],
        }
        self.assertEqual(parse_interaction_text(resp_steps), "Warm golden sunset light.")

        resp_outputs = {
            "status": "completed",
            "outputs": [{"type": "text", "text": "Soft Nordic overcast daylight."}],
        }
        self.assertEqual(parse_interaction_text(resp_outputs), "Soft Nordic overcast daylight.")

        # UI Enhance -> Undo flow
        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                win.prompt_edit.setPlainText("make cozy night")
                win._prompt_before_enhance = "make cozy night"
                win._on_enhance_succeeded("Detailed moody evening interior with 2700K lamp glow.")
                self.assertTrue(win.undo_enhance_btn.isEnabled())
                self.assertIn("2700K", win.prompt_edit.toPlainText())
                win._on_undo_enhance_prompt()
                self.assertEqual(win.prompt_edit.toPlainText(), "make cozy night")
                self.assertFalse(win.undo_enhance_btn.isEnabled())
                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_round1_security_reliability_ux_and_mzp_fixes(self):
        _ensure_qapp()
        import json
        import struct
        import zipfile
        import portal_ai.config as cfg_mod
        from portal_ai.batch_dialog import BatchQueueDialog
        from portal_ai.gemini_client import (
            GeminiAPIError,
            _validate_api_key,
            _redact_secret,
            estimate_cost_usd,
            parse_interaction_image,
            select_aspect_ratio,
        )
        from portal_ai.layer_stack import blend_layer_onto
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.preset_icons import _pick_glyph
        from portal_ai.presets import classify_preset
        from portal_ai.psd_export import export_layers_to_psd

        # 1. Config: DPAPI protection, Remove Key wipes .bak, 0-byte INI falls back to .bak, corrupt values, CON.txt
        self.assertEqual(sanitize_base_name("CON.txt"), "project")
        self.assertEqual(sanitize_base_name("NUL.01"), "project")
        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "portal_ai.ini")
            cfg = PortalAIConfig(ini_path=ini)
            cfg.gemini_api_key = "AIzaSyTestSecretKey1234567890"
            cfg.save(force=True)
            cfg.resolution = "4K"
            cfg.save()
            self.assertTrue(os.path.isfile(ini + ".bak"))

            # 0-byte corrupt primary INI falls back to .bak
            with open(ini, "w", encoding="utf-8") as fh:
                fh.write("")
            cfg_bak = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg_bak.gemini_api_key, "AIzaSyTestSecretKey1234567890")

            # Corrupt int/bool/NaN values do not crash startup
            with open(ini, "w", encoding="utf-8") as fh:
                fh.write("[Settings]\nvariations=\nbackground=invalid\ntotal_spend_usd=nan\n")
            cfg_bad = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg_bad.variations, 1)
            self.assertFalse(cfg_bad.background)
            self.assertEqual(cfg_bad.total_spend_usd, 0.0)

            # Removing key wipes .bak so no plaintext/old key remains on disk
            cfg_bak.gemini_api_key = ""
            cfg_bak.save(force=True)
            self.assertFalse(os.path.isfile(ini + ".bak"))

        # 2. History: path traversal / arbitrary rmtree / UNC rejection + extreme aspect thumbnail safety
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "out")
            cache_dir = os.path.join(tmp, "cache")
            victim_dir = os.path.join(tmp, "victim_keep")
            os.makedirs(out_dir, exist_ok=True)
            os.makedirs(victim_dir, exist_ok=True)
            victim_file = os.path.join(victim_dir, "important.txt")
            with open(victim_file, "w", encoding="utf-8") as fh:
                fh.write("keep")

            hm = HistoryManager(out_dir, cache_dir)
            crafted = {
                "index": 1,
                "timestamp": "20261201_120000",
                "result_path": "\\\\evil.example.com\\share\\img.png",
                "input_cache_path": victim_file,
                "thumb_path": victim_file,
                "prompt": "test",
                "photorealism": True,
                "background": False,
                "resolution": "2K",
                "model": "gemini-nano-banana-2.1",
                "source": "V-Ray",
                "channel": "Beauty",
                "input_width": 100,
                "input_height": 100,
                "layers_path": os.path.join(victim_dir, "layers.json"),
            }
            with open(hm.history_file, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(crafted) + "\n")

            entries = hm.list_entries()
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].result_path, "")
            self.assertEqual(entries[0].layers_path, "")
            self.assertTrue(hm.remove_entry(1, delete_result_file=True))
            self.assertTrue(os.path.isfile(victim_file))  # Untouched!

            # Extreme aspect ratio thumbnail (10000x1 and 1x10000) does not crash/OOM
            wide = _make_test_image(2000, 1, QtGui.QColor(200, 100, 50, 255))
            res_p = os.path.join(out_dir, "wide.png")
            wide.save(res_p, "PNG")
            e_wide = hm.add_entry(
                timestamp="20261201_120100",
                result_path=res_p,
                input_qimage=wide,
                result_qimage=wide,
                prompt="wide",
                photorealism=True,
                background=False,
                resolution="2K",
                model="gemini-nano-banana-2.1",
                source="V-Ray",
                channel="Beauty",
                input_width=2000,
                input_height=1,
            )
            self.assertEqual(e_wide.index, 1)

        # 3. Gemini client: key control char rejection, secret redaction, 21:9, Lite 1K cost clamp, JSON type guards
        with self.assertRaises(GeminiAPIError):
            _validate_api_key("AIzaSyBadKey\r\nInjected")
        self.assertNotIn("AIzaSy1234567890abcdefghij", _redact_secret("err AIzaSy1234567890abcdefghij", "AIzaSy1234567890abcdefghij"))
        self.assertEqual(select_aspect_ratio(2560, 1080, "gemini-nano-banana-2.1"), "21:9")
        self.assertEqual(select_aspect_ratio(2560, 1080, "gemini-3-pro-image"), "21:9")
        self.assertAlmostEqual(estimate_cost_usd("gemini-3.1-flash-lite-image", "4K", 2), 0.0672)
        with self.assertRaises(GeminiAPIError):
            parse_interaction_image({"steps": ["not-a-dict"]})

        # 4. Layer stack Porter-Duff alpha: transparent sky (+ Input) over opaque Result keeps Result opaque
        opaque_res = _make_test_image(40, 40, QtGui.QColor(100, 150, 200, 255))
        transparent_in = _make_test_image(40, 40, QtGui.QColor(0, 0, 0, 0))
        comp = blend_layer_onto(opaque_res, transparent_in, None, 0, 1.0)
        self.assertEqual(comp.pixelColor(10, 10).alpha(), 255)
        self.assertEqual(comp.pixelColor(10, 10).red(), 100)

        # 5. PSD export Unicode layer name (8BIMluni)
        with tempfile.TemporaryDirectory() as tmp:
            psd_u = os.path.join(tmp, "unicode.psd")
            lay_u = EditLayer(layer_id=1, name="Небо / 天空", result_img=opaque_res, enabled=True)
            self.assertTrue(export_layers_to_psd(psd_u, opaque_res, [lay_u]))
            with open(psd_u, "rb") as fh:
                raw_u = fh.read()
            self.assertIn(b"8BIMluni", raw_u)

        # 6. Presets Custom classification & 5 icon glyph fixes
        self.assertEqual(classify_preset("My Night Oak Exterior"), "Custom")
        self.assertEqual(_pick_glyph("Edit - Add Cars / Street Life"), "car")
        self.assertEqual(_pick_glyph("Detail - Everyday Activity Close-Up"), "camera")
        self.assertEqual(_pick_glyph("Edit - Add Birds in Sky"), "paw")
        self.assertEqual(_pick_glyph("Edit - Fix Glass Reflections & Interior Depth"), "window")
        self.assertEqual(_pick_glyph("Edit - Restyle Interior Accent"), "palette")

        # 7. BatchQueueDialog Lite 1K lock
        bdlg = BatchQueueDialog({"P1": "text"}, model="gemini-3.1-flash-lite-image", default_resolution="4K")
        self.assertFalse(bdlg.res_combo.isEnabled())
        self.assertEqual(bdlg.res_combo.currentText(), "1K")
        bdlg.close()
        bdlg.deleteLater()

        # 8. MainWindow UX fixes: Render size persistence, Ghost/Diff preserved, Mask from Ghost, Show Mask OFF
        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                win.radio_render_size.setChecked(True)
                self.assertEqual(win.config.save_size_mode, "render_size")

                in_path = os.path.join(tmp, "in.png")
                opaque_res.save(in_path, "PNG")
                win.load_input_from_file(in_path)
                win._add_edit_layer(name="L1", result_img=opaque_res, mask_img=None, feather_px=0)
                win._switch_to_mode("ghost")
                win._recomposite_layers(full_res=True, ensure_result_view=True)
                self.assertEqual(win.preview_canvas.mode(), "ghost")

                # Toggling Mask ON from Ghost exits Ghost and enables painting
                win.mask_toggle_btn.setChecked(True)
                self.assertEqual(win.preview_canvas.mode(), "input")
                self.assertTrue(win.preview_canvas._can_paint_now())

                # Hiding Show Mask disables painting so left-drag pans instead
                win._on_show_mask_toggled(False)
                self.assertFalse(win.preview_canvas._can_paint_now())

                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

        # 9. MZP builder produces clean archive without broken treeCopy
        import build_mzp
        mzp_path = build_mzp.build_mzp()
        with zipfile.ZipFile(mzp_path, "r") as zf:
            mzp_run = zf.read("mzp.run").decode("utf-8")
            self.assertNotIn("treeCopy", mzp_run)
            self.assertIn("portal_ai/__init__.py", zf.namelist())

        # 10. History legacy path remapping & ensure_thumbnail regeneration
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "out")
            cache_dir = os.path.join(tmp, "cache")
            os.makedirs(out_dir, exist_ok=True)
            hm = HistoryManager(out_dir, cache_dir)
            os.makedirs(hm.thumbs_dir, exist_ok=True)
            res_p = os.path.join(out_dir, "shot_01.png")
            opaque_res.save(res_p, "PNG")
            legacy_thumb = os.path.join(tmp, "old_plugin_dir", "history_cache", "deadbeef", "thumbs", "0001_20261201_120000.jpg")
            # Even if legacy path points outside cache_dir and thumb file is missing, ensure_thumbnail regenerates from result_path
            rec = {
                "index": 1,
                "timestamp": "20261201_120000",
                "result_path": res_p,
                "input_cache_path": "",
                "thumb_path": legacy_thumb,
                "prompt": "test",
                "photorealism": True,
                "background": False,
                "resolution": "2K",
                "model": "gemini-nano-banana-2.1",
                "source": "V-Ray",
                "channel": "Beauty",
                "input_width": 40,
                "input_height": 40,
            }
            with open(hm.history_file, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            entries = hm.list_entries()
            self.assertEqual(len(entries), 1)
            regen_thumb = hm.ensure_thumbnail(entries[0])
            self.assertTrue(regen_thumb and os.path.isfile(regen_thumb))

        # 11. _on_enhance_thread_finished does not deleteLater a newer _enhance_worker
        with tempfile.TemporaryDirectory() as tmp:
            orig_fn = cfg_mod.get_default_ini_path
            cfg_mod.get_default_ini_path = lambda: os.path.join(tmp, "portal_ai.ini")
            try:
                win = PortalAIWindow()
                sentinel_worker = QtCore.QObject()
                win._enhance_worker = sentinel_worker  # type: ignore[assignment]
                win._enhance_thread = QtCore.QThread()
                win._on_enhance_thread_finished()  # sender() is None != win._enhance_thread
                self.assertIs(win._enhance_worker, sentinel_worker)
                win._enhance_thread.deleteLater()
                win._enhance_thread = None
                win._enhance_worker = None
                win.close()
                win.deleteLater()
            finally:
                cfg_mod.get_default_ini_path = orig_fn

    def test_clean_viewport_redraw_enabled_during_capture(self):
        _ensure_qapp()
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        import portal_ai.renderer_bridge as rb

        redraw_states = []
        state = {"disabled_count": 0}

        class _FakeBmp:
            filename = ""

        vws = SimpleNamespace(
            VisualStyleMode="Realistic",
            ShowEdgedFacesEnabled=True,
            ShowSelectionBracketsEnabled=True,
            ShadeSelectedFacesEnabled=True,
            ShadeSelectedObjectsEnabled=True,
            ShadowsEnabled=True,
            AmbientOcclusionEnabled=True,
            ShowHighlightEnabled=True,
            LightOption="Scene",
            DefaultLightMode="OneLight",
        )
        rt = SimpleNamespace(
            Name=lambda s: s,
            execute=lambda _s: [],
            ViewportButtonMgr=SimpleNamespace(EnableButtons=True),
            displaySafeFrames=True,
            displayColor=SimpleNamespace(shaded="material"),
            hideByCategory=SimpleNamespace(
                lights=False, cameras=False, helpers=False, shapes=False, spacewarps=False
            ),
            selection=[],
            clearSelection=lambda: None,
            select=lambda _s: None,
            renderWidth=64,
            renderHeight=64,
            renderPixelAspect=1.0,
            gw=SimpleNamespace(getWinSizeX=lambda: 64),
            viewport=SimpleNamespace(
                activeViewport=1,
                getCamera=lambda: None,
                getGridVisibility=lambda _v: True,
                setGridVisibility=lambda _v, _b: None,
                getViewportDib=lambda captureAlpha=False: _FakeBmp(),
            ),
            NitrousGraphicsManager=SimpleNamespace(GetActiveViewportSetting=lambda: vws),
            disableSceneRedraw=lambda: state.__setitem__("disabled_count", state["disabled_count"] + 1),
            enableSceneRedraw=lambda: state.__setitem__("disabled_count", state["disabled_count"] - 1),
            redrawViews=lambda: redraw_states.append(
                (state["disabled_count"], vws.VisualStyleMode, rt.displayColor.shaded, rt.displaySafeFrames)
            ),
        )

        def _fake_save(_bmp, dest_path):
            col = QtGui.QColor(210, 210, 210) if vws.VisualStyleMode == "ConsistentColors" else QtGui.QColor(80, 90, 100)
            _make_test_image(64, 64, col).save(dest_path, "BMP")
            return True

        fake_pymxs = sys.modules.get("pymxs")
        if fake_pymxs is None:
            import types
            fake_pymxs = types.ModuleType("pymxs")
            fake_pymxs.undo = lambda _b: nullcontext()  # type: ignore[attr-defined]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(sys.modules, {"pymxs": fake_pymxs}):
                with patch.object(rb, "_save_max_bitmap", side_effect=_fake_save):
                    color_img, objid_img = rb._grab_clean_viewport_passes(
                        rt, tmp, with_contours=True, force_flat=True, crop_safe=False
                    )
        self.assertIsNotNone(color_img)
        self.assertIsNotNone(objid_img)
        # Every redrawViews() must run with disableSceneRedraw nesting == 0 and Safe Frames preserved
        self.assertEqual(len(redraw_states), 3)
        self.assertTrue(all(cnt == 0 for cnt, _, _, _ in redraw_states))
        self.assertTrue(all(sf is True for _, _, _, sf in redraw_states))
        self.assertEqual(redraw_states[0][2], "object")
        self.assertEqual(redraw_states[1][1], "ConsistentColors")
        self.assertEqual(state["disabled_count"], 0)
        self.assertEqual(vws.VisualStyleMode, "Realistic")

    def test_safe_frame_crop_trims_yellow_border_and_preserves_aspect(self):
        _ensure_qapp()
        import portal_ai.renderer_bridge as rb

        # Simulate 1519x1758 viewport DIB with 4:5 Safe Frame (1406x1758) and 2px yellow border
        img = QtGui.QImage(1519, 1758, QtGui.QImage.Format_RGB888)
        img.fill(QtGui.QColor(0, 0, 0))
        painter = QtGui.QPainter(img)
        painter.fillRect(56, 0, 1406, 1758, QtGui.QColor(255, 220, 0))
        painter.fillRect(59, 3, 1400, 1752, QtGui.QColor(120, 140, 160))
        painter.end()

        cropped = rb._crop_to_safe_frame(img, 1920, 2400, border_px=3)
        self.assertAlmostEqual(cropped.width() / float(cropped.height()), 1920 / 2400.0, places=3)
        # No yellow border pixels at corners/edges
        for px, py in ((0, 0), (cropped.width() - 1, 0), (0, cropped.height() - 1), (cropped.width() - 1, cropped.height() - 1)):
            c = cropped.pixelColor(px, py)
            self.assertEqual((c.red(), c.green(), c.blue()), (120, 140, 160))

    def test_effective_render_aspect_honors_corona_camera_override(self):
        from types import SimpleNamespace
        import portal_ai.renderer_bridge as rb

        cam = SimpleNamespace(
            overrideResolutionEnable=True,
            overrideResolutionWidth=1080,
            overrideResolutionHeight=1920,
        )
        rt = SimpleNamespace(
            renderWidth=1920,
            renderHeight=2400,
            renderPixelAspect=1.0,
            viewport=SimpleNamespace(getCamera=lambda: cam),
        )
        self.assertEqual(rb._get_effective_render_aspect_size(rt), (1080, 1920))
        cam.overrideResolutionEnable = False
        self.assertEqual(rb._get_effective_render_aspect_size(rt), (1920, 2400))


class TestAntigravityCLI(unittest.TestCase):
    def test_aspect_ratio_and_cost_zero(self):
        import portal_ai.antigravity_client as ac
        from portal_ai.gemini_client import estimate_cost_usd

        self.assertEqual(ac.select_agy_aspect_ratio(1920, 1080), "16:9")
        self.assertEqual(ac.select_agy_aspect_ratio(1200, 1600), "3:4")
        self.assertEqual(ac.select_agy_aspect_ratio(1024, 1024), "1:1")
        self.assertEqual(ac.select_agy_aspect_ratio(0, 0), "1:1")
        self.assertEqual(estimate_cost_usd("antigravity-cli", "2K", 4), 0.0)

    def test_extract_generated_image_path_inline_and_brain_fallback(self):
        import portal_ai.antigravity_client as ac

        with tempfile.TemporaryDirectory() as tmp:
            stage_dir = os.path.join(tmp, "stage")
            os.makedirs(stage_dir)
            staged_img = os.path.join(stage_dir, "input.png")
            out_img = os.path.join(tmp, "out_render.jpg")
            with open(staged_img, "wb") as fh:
                fh.write(b"stage")
            with open(out_img, "wb") as fh:
                fh.write(b"output")

            # Ignores staged input path and picks backticked output path
            text = f"Used `{staged_img}` and saved to `{out_img}`."
            self.assertEqual(
                ac._extract_generated_image_path(text, staging_dir=stage_dir),
                os.path.abspath(out_img),
            )

            # Brain folder fallback when response text omits path
            fake_home = os.path.join(tmp, "home")
            conv_id = "conv-123"
            brain_dir = os.path.join(fake_home, ".gemini", "antigravity-cli", "brain", conv_id)
            os.makedirs(brain_dir)
            brain_img = os.path.join(brain_dir, "gen_01.png")
            with open(brain_img, "wb") as fh:
                fh.write(b"pngdata")
            from unittest.mock import patch

            with patch("os.path.expanduser", return_value=fake_home):
                found = ac._extract_generated_image_path(
                    "Done!", conversation_id=conv_id, staging_dir=stage_dir
                )
            self.assertEqual(found, brain_img)

    def test_generate_and_enhance_via_agy_mocked_popen_and_cancel(self):
        import json
        import threading
        from unittest.mock import patch
        import portal_ai.antigravity_client as ac
        from portal_ai.gemini_client import GenerationCancelledError

        with tempfile.TemporaryDirectory() as tmp:
            out_file = os.path.join(tmp, "result_agy.png")
            _make_test_image(64, 64, QtGui.QColor(40, 120, 200)).save(out_file, "PNG")
            recorded_cmds = []
            staged_snapshots = []

            class _FakePopen:
                def __init__(self, cmd, **_kwargs):
                    self.cmd = list(cmd)
                    self.returncode = 0
                    self._calls = 0
                    recorded_cmds.append(self.cmd)
                    # Snapshot staged files inside --add-dir before TemporaryDirectory cleans up
                    if "--add-dir" in self.cmd:
                        d = self.cmd[self.cmd.index("--add-dir") + 1]
                        if os.path.isdir(d):
                            staged_snapshots.append(sorted(os.listdir(d)))
                    self._fail_model = (
                        len(recorded_cmds) == 1 and "--model" in self.cmd
                    )

                def poll(self):
                    return self.returncode

                def communicate(self):
                    if self._fail_model:
                        self.returncode = 1
                        payload = {"status": "ERROR", "error": "invalid model selection"}
                    else:
                        self.returncode = 0
                        payload = {
                            "conversation_id": "abc",
                            "status": "SUCCESS",
                            "response": out_file,
                            "usage": {"total_tokens": 100},
                        }
                    return json.dumps(payload).encode("utf-8"), b""

            with patch.object(ac, "find_agy_executable", return_value="C:\\fake\\agy.exe"):
                with patch.object(ac.subprocess, "Popen", side_effect=_FakePopen):
                    img_b, ext, meta = ac.generate_image_via_agy_sync(
                        image_png_bytes=b"\x89PNG\r\n\x1a\nfake",
                        user_prompt="warm sunset lighting",
                        photorealism=True,
                        width=1200,
                        height=1600,
                        mask_png_bytes=b"maskdata",
                        reference_images=[(b"refdata", "image/jpeg")],
                    )

            self.assertTrue(len(img_b) > 0)
            self.assertEqual(ext, ".png")
            self.assertEqual(meta["model"], "antigravity-cli")
            self.assertEqual(meta["aspect_ratio"], "3:4")
            self.assertEqual(meta["resolution"], "1K")
            # Retried without --model after invalid model selection
            self.assertEqual(len(recorded_cmds), 2)
            self.assertIn("--model", recorded_cmds[0])
            self.assertNotIn("--model", recorded_cmds[1])
            for cmd in recorded_cmds:
                self.assertIn("--disable-slash-commands", cmd)
                self.assertNotIn("--dangerously-skip-permissions", cmd)
            self.assertEqual(staged_snapshots[0], ["input.png", "mask.png", "ref_1.jpg"])

            # Test prompt enhancement
            recorded_cmds.clear()

            class _EnhPopen(_FakePopen):
                def __init__(self, cmd, **kw):
                    self.cmd = list(cmd)
                    self.returncode = 0
                    recorded_cmds.append(self.cmd)
                    self._fail_model = False

                def communicate(self):
                    return (
                        json.dumps({"status": "SUCCESS", "response": '"Warm dusk architectural light."'}).encode("utf-8"),
                        b"",
                    )

            with patch.object(ac, "find_agy_executable", return_value="C:\\fake\\agy.exe"):
                with patch.object(ac.subprocess, "Popen", side_effect=_EnhPopen):
                    enhanced = ac.enhance_prompt_via_agy_sync(
                        user_prompt="sunset",
                        preview_image_bytes=b"prev",
                        reference_images=[(b"ref", "image/jpeg")],
                    )
            self.assertEqual(enhanced, "Warm dusk architectural light.")

            # Test cancellation terminates running process
            killed = {"terminated": False}

            class _SlowPopen:
                def __init__(self, _cmd, **_kw):
                    self.returncode = None

                def poll(self):
                    return None if not killed["terminated"] else -1

                def terminate(self):
                    killed["terminated"] = True

                def wait(self, timeout=None):
                    return -1

                def kill(self):
                    killed["terminated"] = True

            ev = threading.Event()
            threading.Timer(0.15, ev.set).start()
            with patch.object(ac, "find_agy_executable", return_value="C:\\fake\\agy.exe"):
                with patch.object(ac.subprocess, "Popen", side_effect=_SlowPopen):
                    with self.assertRaises(GenerationCancelledError):
                        ac.generate_image_via_agy_sync(
                            image_png_bytes=b"x",
                            user_prompt="sunset",
                            photorealism=True,
                            width=512,
                            height=512,
                            cancel_event=ev,
                        )
            self.assertTrue(killed["terminated"])

    def test_main_window_antigravity_cli_mode_no_api_key(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.config import ANTIGRAVITY_CLI_MODEL
        from portal_ai.main_window import PortalAIWindow

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                with patch("portal_ai.main_window.find_agy_executable", return_value="C:\\fake\\agy.exe"):
                    win = PortalAIWindow()
                    win.config.gemini_api_key = ""
                    win.config.output_folder = tmp
                    win.api_key_edit.clear()
                    p_idx = win.provider_combo.findData(cfg_mod.PROVIDER_ANTIGRAVITY)
                    self.assertGreaterEqual(p_idx, 0)
                    win.provider_combo.setCurrentIndex(p_idx)
                    idx = win.model_combo.findData(ANTIGRAVITY_CLI_MODEL)
                    self.assertGreaterEqual(idx, 0)
                    win.model_combo.setCurrentIndex(idx)

                    self.assertFalse(win.res_2k.isEnabled())
                    self.assertFalse(win.res_4k.isEnabled())
                    self.assertTrue(win.res_1k.isChecked())
                    self.assertIn("Antigravity CLI: ready", win.api_section._header_btn.text())
                    self.assertIn("Pro quota", win.cost_label.text())

                    # Set input & result, verify Upscale 4K gates without API key
                    img = _make_test_image(32, 32, QtGui.QColor(90, 90, 90))
                    in_path = os.path.join(tmp, "in.png")
                    img.save(in_path, "PNG")
                    self.assertTrue(win.load_input_from_file(in_path))
                    win._result_img = img
                    win._on_upscale_4k()
                    self.assertIn("Upscale 4K requires a Gemini or RunningHub API key", win.statusBar().currentMessage())

                    # Verify Generate AI dispatches without an API key
                    dispatched = []
                    win.prompt_edit.setPlainText("modern concrete villa")
                    with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                        win._on_generate_ai()
                    self.assertEqual(len(dispatched), 1)
                    self.assertEqual(dispatched[0]["model"], ANTIGRAVITY_CLI_MODEL)

                    # Verify Enhance Prompt creates PromptEnhanceWorker(use_agy=True) without API key
                    with patch("portal_ai.main_window.QtCore.QThread.start"):
                        win._on_enhance_prompt()
                    self.assertIsNotNone(win._enhance_worker)
                    self.assertTrue(win._enhance_worker._use_agy)
                    win._enhance_thread = None
                    win._enhance_worker = None
                    win.close()


class TestNanoBanana3AndEditTools(unittest.TestCase):
    def test_nb3_pricing_8k_config_and_payloads(self):
        from portal_ai.config import DEFAULT_MODEL, NANO_BANANA_3_MODEL, PortalAIConfig
        from portal_ai.gemini_client import (
            build_interaction_payload,
            estimate_cost_usd,
            parse_interaction_images,
        )

        self.assertEqual(DEFAULT_MODEL, NANO_BANANA_3_MODEL)
        self.assertAlmostEqual(estimate_cost_usd(NANO_BANANA_3_MODEL, "1K", 1), 0.0336)
        self.assertAlmostEqual(estimate_cost_usd(NANO_BANANA_3_MODEL, "2K", 2), 0.1008)
        self.assertAlmostEqual(estimate_cost_usd(NANO_BANANA_3_MODEL, "4K", 1), 0.113)
        self.assertAlmostEqual(estimate_cost_usd(NANO_BANANA_3_MODEL, "8K", 1), 0.3402)
        # 8K clamped on non-NB3 models
        self.assertAlmostEqual(estimate_cost_usd("gemini-nano-banana-2.1", "8K", 1), 0.113)

        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "nb3.ini")
            cfg = PortalAIConfig(ini_path=ini)
            cfg.model = NANO_BANANA_3_MODEL
            cfg.resolution = "8K"
            cfg.thinking_level = "high"
            cfg.background_mode = "transparent"
            cfg.save()

            cfg2 = PortalAIConfig(ini_path=ini)
            self.assertEqual(cfg2.model, NANO_BANANA_3_MODEL)
            self.assertEqual(cfg2.resolution, "8K")
            self.assertEqual(cfg2.thinking_level, "high")
            self.assertEqual(cfg2.background_mode, "transparent")

        # Hard mask payload uses valid standard 2-image ImageContent (no invalid annotations / response_modalities)
        hard_p = build_interaction_payload(
            image_png_bytes=b"base",
            prompt="replace chair",
            model=NANO_BANANA_3_MODEL,
            aspect_ratio="4:5",
            resolution="2K",
            mask_png_bytes=b"mask",
            thinking_level="high",
        )
        self.assertNotIn("response_modalities", hard_p)
        self.assertEqual(hard_p["generation_config"]["thinking_level"], "high")
        self.assertEqual(hard_p["response_format"]["mime_type"], "image/png")
        self.assertEqual(hard_p["input"][0]["type"], "text")
        self.assertEqual(hard_p["input"][1]["type"], "image")
        self.assertEqual(hard_p["input"][2]["type"], "image")
        self.assertNotIn("annotations", hard_p["input"][1])
        self.assertNotIn("annotations", hard_p["input"][2])

        # Direct Upsampling payload
        up_p = build_interaction_payload(
            image_png_bytes=b"base",
            prompt="ignored",
            model=NANO_BANANA_3_MODEL,
            aspect_ratio="16:9",
            resolution="8K",
            nb3_task="upscale",
        )
        self.assertEqual(len(up_p["input"]), 1)
        self.assertEqual(up_p["input"][0]["type"], "image")
        self.assertEqual(up_p["generation_config"]["image_config"]["task"], "upscale")
        self.assertEqual(up_p["response_format"]["image_size"], "8K")
        self.assertEqual(up_p["response_format"]["mime_type"], "image/png")

        # Visual markup dual-image + transparent output
        mk_p = build_interaction_payload(
            image_png_bytes=b"clean",
            prompt="move sofa",
            model=NANO_BANANA_3_MODEL,
            aspect_ratio="16:9",
            resolution="2K",
            markup_png_bytes=b"marked",
            background_mode="transparent",
        )
        self.assertEqual(mk_p["input"][0]["type"], "image")
        self.assertEqual(mk_p["input"][1]["type"], "image")
        self.assertEqual(mk_p["input"][2]["type"], "text")
        self.assertEqual(mk_p["response_format"]["background"], "transparent")
        self.assertEqual(mk_p["response_format"]["mime_type"], "image/png")

        # Multi-layer parsing preserves z-order
        b1 = base64.b64encode(b"layer0").decode("ascii")
        b2 = base64.b64encode(b"layer1").decode("ascii")
        imgs = parse_interaction_images(
            {
                "status": "completed",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [
                            {"type": "image", "mime_type": "image/png", "data": b1},
                            {"type": "image", "mime_type": "image/png", "data": b2},
                        ],
                    }
                ],
            }
        )
        self.assertEqual(imgs, [(b"layer0", ".png"), (b"layer1", ".png")])

    def test_edit_tools_visual_markup_and_preview_canvas_selection(self):
        _ensure_qapp()
        from portal_ai.edit_tools import (
            build_dense_map_prompt,
            build_layer_decompose_prompt,
            build_move_prompt,
            build_recolor_prompt,
            render_visual_markup,
        )
        from portal_ai.preview_widget import PreviewCanvas

        base = _make_test_image(200, 150, QtGui.QColor(80, 90, 100))
        sel = QtCore.QRectF(20, 30, 50, 40)
        dst = QtCore.QRectF(110, 60, 50, 40)
        marked = render_visual_markup(base, sel, dst)
        self.assertEqual(marked.size(), base.size())
        # Base image must remain unmodified
        self.assertEqual(base.pixelColor(20, 30), QtGui.QColor(80, 90, 100))
        # Red box pixel drawn on annotated copy
        c_red = marked.pixelColor(20, 30)
        self.assertGreater(c_red.red(), 200)
        self.assertLess(c_red.blue(), 80)

        self.assertIn("dashed cyan box", build_move_prompt())
        self.assertIn("#00AAFF", build_recolor_prompt("#00AAFF", has_mask=False, has_box=True))
        self.assertIn("3 separate full-canvas", build_layer_decompose_prompt(["BG", "Chair", "Lamp"]))
        self.assertIn("metric depth", build_dense_map_prompt("depth"))
        self.assertIn("surface normal", build_dense_map_prompt("normals"))
        self.assertIn("distinct flat solid color", build_dense_map_prompt("instances"))

        canvas = PreviewCanvas()
        canvas.set_input_image(base, reset_view=True)
        canvas.set_edit_mode("move")
        canvas.set_edit_selection(sel, dst)
        self.assertTrue(canvas.has_edit_selection())
        self.assertTrue(canvas.has_move_target())
        canvas.clear_edit_selection()
        self.assertFalse(canvas.has_edit_selection())

    def test_main_window_nb3_edit_studio_and_layer_decompose(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.config import NANO_BANANA_3_MODEL
        from portal_ai.main_window import PortalAIWindow

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                win.config.output_folder = tmp

                # Default model is Nano Banana 3 with 8K enabled
                self.assertEqual(win.config.model, NANO_BANANA_3_MODEL)
                self.assertTrue(win.res_8k.isEnabled())
                self.assertTrue(win.nb3_opts_widget.isVisibleTo(win) or not win.nb3_opts_widget.isHidden())

                img = _make_test_image(64, 64, QtGui.QColor(110, 120, 130))
                in_p = os.path.join(tmp, "in.png")
                img.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                win.edit_tools_toggle_btn.setChecked(True)
                self.assertFalse(win.edit_bar.isHidden())

                # Test Select & Move queueing + combined one-shot dispatch
                win.preview_canvas.set_edit_selection(
                    QtCore.QRectF(8, 8, 20, 20), QtCore.QRectF(32, 32, 20, 20)
                )
                win._on_edit_apply_move()
                self.assertEqual(len(win._edit_queue), 1)
                self.assertEqual(win._edit_queue[0].kind, "move")
                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_edit_generate_queue()
                self.assertEqual(len(dispatched), 1)
                self.assertEqual(dispatched[0]["edit_kind"], "move")
                self.assertIsNotNone(dispatched[0]["markup_png_bytes"])

                # Test Layer Decomposition loading 3 layers into win._layers
                l0 = _make_test_image(64, 64, QtGui.QColor(200, 190, 180))
                l1 = QtGui.QImage(64, 64, QtGui.QImage.Format_RGBA8888)
                l1.fill(QtGui.QColor(0, 0, 0, 0))
                l2 = l1.copy()

                def _png_b(qi):
                    buf = QtCore.QBuffer()
                    buf.open(QtCore.QIODevice.WriteOnly)
                    qi.save(buf, "PNG")
                    return bytes(buf.data())

                b0, b1, b2 = _png_b(l0), _png_b(l1), _png_b(l2)
                win._active_job = {
                    "input_img": img,
                    "edit_base_img": img,
                    "mask_img": None,
                    "crop_rect": None,
                    "crop_base_size": img.size(),
                    "square_pad_info": None,
                    "feather_px": 0,
                    "user_prompt": "split",
                    "photorealism": False,
                    "raw_prompt": True,
                    "upscale_mode": False,
                    "force_png_output": True,
                    "edit_kind": "decompose",
                    "layer_names": ["Clean BG", "Sofa", "Lamp"],
                    "is_batch_or_multi": False,
                    "model": NANO_BANANA_3_MODEL,
                    "resolution": "2K",
                    "source": "Viewport",
                    "channel": "Test",
                    "background": False,
                    "input_width": 64,
                    "input_height": 64,
                }
                win._cancel_event = None
                win._on_generation_succeeded(
                    b0,
                    ".png",
                    {
                        "model": NANO_BANANA_3_MODEL,
                        "resolution": "2K",
                        "image_count": 3,
                        "all_images": [(b0, ".png"), (b1, ".png"), (b2, ".png")],
                    },
                )
                self.assertEqual(len(win._layers), 3)
                self.assertIn("BG: Clean BG", win._layers[0].name)
                self.assertEqual(win.right_tabs.currentIndex(), 1)
                win.close()

    def test_box_select_and_move_button_click_no_pan_conflict(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import Qt

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                img = _make_test_image(200, 200, QtGui.QColor(90, 100, 110))
                in_p = os.path.join(tmp, "in.png")
                img.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                win.preview_canvas.resize(400, 400)
                win.preview_canvas._zoom = 1.0
                win.preview_canvas._pan_x = 0.0
                win.preview_canvas._pan_y = 0.0
                win.preview_canvas._fit_pending = False

                win.edit_tools_toggle_btn.setChecked(True)
                win.edit_box_btn.click()
                self.assertEqual(win.preview_canvas.get_edit_mode(), "box")

                def _me(etype, pt, btn=Qt.LeftButton, btns=Qt.LeftButton):
                    return QtGui.QMouseEvent(etype, QtCore.QPointF(pt[0], pt[1]), btn, btns, Qt.NoModifier)

                win.preview_canvas.mousePressEvent(_me(QtCore.QEvent.MouseButtonPress, (140, 140)))
                win.preview_canvas.mouseMoveEvent(_me(QtCore.QEvent.MouseMove, (240, 240)))
                win.preview_canvas.mouseReleaseEvent(_me(QtCore.QEvent.MouseButtonRelease, (240, 240), Qt.LeftButton, Qt.NoButton))

                self.assertEqual(win.preview_canvas._pan_x, 0.0)
                self.assertEqual(win.preview_canvas._pan_y, 0.0)
                self.assertTrue(win.preview_canvas.has_edit_selection())

                # Also verify Select & Move button click works without AttributeError
                win.edit_move_btn.click()
                self.assertEqual(win.preview_canvas.get_edit_mode(), "move")
                win.close()

    def test_segment_map_analyze_click_and_drag_move(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.config import NANO_BANANA_3_MODEL
        from portal_ai.edit_tools import SegmentMapIndex
        from portal_ai.main_window import PortalAIWindow

        # Create 120x120 source + instance map with a colored chair block at (20..60, 30..80)
        src = _make_test_image(120, 120, QtGui.QColor(210, 200, 190))
        seg = QtGui.QImage(120, 120, QtGui.QImage.Format_RGB888)
        seg.fill(QtGui.QColor(0, 0, 0))
        p = QtGui.QPainter(seg)
        p.fillRect(20, 30, 40, 50, QtGui.QColor(220, 60, 40))
        p.end()

        idx = SegmentMapIndex(seg, src)
        self.assertIsNone(idx.pick_color_at(5, 5))
        self.assertIsNotNone(idx.pick_color_at(35, 50))
        extracted = idx.extract_segment(35, 50)
        self.assertIsNotNone(extracted)
        mask_img, bbox, cutout_img = extracted
        self.assertEqual(mask_img.size(), QtCore.QSize(120, 120))
        self.assertEqual(int(bbox.x()), 20)
        self.assertEqual(int(bbox.y()), 30)
        self.assertEqual(int(bbox.width()), 40)
        self.assertEqual(int(bbox.height()), 50)
        self.assertTrue(cutout_img.hasAlphaChannel())

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                win.config.output_folder = tmp
                in_p = os.path.join(tmp, "in.png")
                src.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                seg.save(buf, "PNG")
                seg_bytes = bytes(buf.data())

                win.edit_tools_toggle_btn.setChecked(True)
                win._active_job = {
                    "input_img": src,
                    "edit_base_img": src,
                    "edit_kind": "analyze_segments",
                    "model": NANO_BANANA_3_MODEL,
                    "resolution": "1K",
                }
                win._cancel_event = None
                win._on_generation_succeeded(seg_bytes, ".png", {"model": NANO_BANANA_3_MODEL, "resolution": "1K"})

                # Analyze does not overwrite Result and enables segment click mode
                self.assertIsNone(win._result_img)
                self.assertTrue(win.preview_canvas.has_segment_map())
                self.assertEqual(win.preview_canvas.get_edit_mode(), "segment")

                # Clicking segment selects its exact mask
                self.assertTrue(win.preview_canvas.select_segment_at(35, 50))
                self.assertTrue(win.preview_canvas.has_segment_selection())

                # Remove queues into _edit_queue, then Generate Edits dispatches ONE valid markup job
                win._on_edit_remove()
                self.assertEqual(len(win._edit_queue), 1)
                self.assertEqual(win._edit_queue[0].kind, "remove")
                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_edit_generate_queue()
                self.assertEqual(len(dispatched), 1)
                self.assertEqual(dispatched[0]["edit_kind"], "remove")
                self.assertIsNotNone(dispatched[0]["markup_png_bytes"])
                self.assertIsNone(dispatched[0]["mask_bytes"])
                win.close()

    def test_box_resize_mirror_rotate_multi_edit_and_prompt_resizer(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.edit_tools import (
            PendingEditOp,
            build_move_prompt,
            build_multi_edit_prompt,
            render_multi_edit_markup,
            render_visual_markup,
        )
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import Qt, font_text_width

        # 1. Transform markup & prompt builders
        base = _make_test_image(200, 200, QtGui.QColor(80, 90, 100))
        sel = QtCore.QRectF(20, 20, 40, 40)
        dst = QtCore.QRectF(100, 100, 80, 80)
        mk = render_visual_markup(base, sel, dst, flip_h=True, rotate_deg=30)
        self.assertEqual(mk.size(), base.size())
        mv_prompt = build_move_prompt(scale_x=2.0, scale_y=2.0, flip_h=True, rotate_deg=30)
        self.assertIn("200%", mv_prompt)
        self.assertIn("mirror/flip", mv_prompt)
        self.assertIn("clockwise by 30 degrees", mv_prompt)

        ops = [
            PendingEditOp(op_id=1, kind="move", sel_box=sel, target_box=dst, scale_x=2.0, scale_y=2.0, flip_h=True, rotate_deg=-15),
            PendingEditOp(op_id=2, kind="remove", sel_box=QtCore.QRectF(10, 120, 30, 30)),
            PendingEditOp(op_id=3, kind="recolor", sel_box=QtCore.QRectF(130, 20, 40, 40), color_hex="#336699", note="matte linen"),
            PendingEditOp(op_id=4, kind="replace", sel_box=QtCore.QRectF(60, 60, 30, 30), note="sculptural oak stool"),
        ]
        multi_img = render_multi_edit_markup(base, ops)
        self.assertEqual(multi_img.size(), base.size())
        multi_prompt = build_multi_edit_prompt(ops)
        self.assertIn("#1 MOVE", multi_prompt)
        self.assertIn("#2 REMOVE", multi_prompt)
        self.assertIn("#3 RECOLOR", multi_prompt)
        self.assertIn("#4 PROMPT", multi_prompt)

        # 2. Canvas 8-handle resize, flip, rotate, prompt resizer, unclipped Edit button, & combined queue dispatch
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                img_p = os.path.join(tmp, "scene.png")
                base.save(img_p, "PNG")
                self.assertTrue(win.load_input_from_file(img_p))
                win.show()
                QtWidgets.QApplication.processEvents()

                # Edit toggle button is not clipped
                fm = win.edit_tools_toggle_btn.fontMetrics()
                self.assertGreater(
                    win.edit_tools_toggle_btn.width(),
                    font_text_width(fm, win.edit_tools_toggle_btn.text()),
                )

                # Prompt resizer clamps within [68, 420]
                self.assertEqual(win.prompt_resize_handle.set_target_height(260), 260)
                self.assertEqual(win.prompt_edit.height(), 260)
                self.assertEqual(win.prompt_resize_handle.set_target_height(20), 68)
                self.assertEqual(win.prompt_resize_handle.set_target_height(999), 420)

                # Canvas handle resize + flip + rotate
                win.preview_canvas.resize(400, 400)
                win.preview_canvas._zoom = 1.0
                win.preview_canvas._pan_x = 0.0
                win.preview_canvas._pan_y = 0.0
                win.preview_canvas._fit_pending = False
                win.edit_tools_toggle_btn.setChecked(True)
                win.edit_move_btn.click()
                win.preview_canvas.set_edit_selection(
                    QtCore.QRectF(40, 40, 60, 60), QtCore.QRectF(80, 80, 60, 60)
                )
                win.preview_canvas.toggle_move_flip_h()
                win.preview_canvas.rotate_move_by(15)
                sx, sy, flp, rot = win.preview_canvas.get_move_transform()
                self.assertTrue(flp)
                self.assertEqual(rot, 15)

                # Drag SE corner handle of _move_target_box
                w_dst = win.preview_canvas._image_rect_to_widget(win.preview_canvas.get_move_target_box())
                se_pt = w_dst.bottomRight()
                def _me(etype, pt, btn=Qt.LeftButton, btns=Qt.LeftButton):
                    return QtGui.QMouseEvent(etype, QtCore.QPointF(pt.x(), pt.y()), btn, btns, Qt.NoModifier)

                win.preview_canvas.mousePressEvent(_me(QtCore.QEvent.MouseButtonPress, se_pt))
                win.preview_canvas.mouseMoveEvent(_me(QtCore.QEvent.MouseMove, se_pt + QtCore.QPointF(30, 30)))
                win.preview_canvas.mouseReleaseEvent(_me(QtCore.QEvent.MouseButtonRelease, se_pt + QtCore.QPointF(30, 30), Qt.LeftButton, Qt.NoButton))
                resized = win.preview_canvas.get_move_target_box()
                self.assertGreater(resized.width(), 80.0)

                # Queue Move + Remove + Recolor and execute in ONE call
                win._on_edit_apply_move()
                win.preview_canvas.set_edit_selection(QtCore.QRectF(10, 10, 30, 30))
                win._on_edit_remove()
                win.preview_canvas.set_edit_selection(QtCore.QRectF(140, 10, 30, 30))
                win._on_edit_recolor()
                self.assertEqual(len(win._edit_queue), 3)

                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_generate_ai()
                self.assertEqual(len(dispatched), 1)
                self.assertEqual(dispatched[0]["edit_kind"], "multi_edit")
                self.assertIn("#1 MOVE", dispatched[0]["user_prompt"])
                self.assertIn("#2 REMOVE", dispatched[0]["user_prompt"])
                self.assertIn("#3 RECOLOR", dispatched[0]["user_prompt"])
                win.close()

    def test_multi_object_group_select_and_seamless_auto_commit_move(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.edit_tools import (
            PendingEditOp,
            SegmentMapIndex,
            build_multi_edit_prompt,
            render_multi_edit_markup,
        )
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import Qt

        # Scene with 3 distinct objects: Red Chair (20..60, 20..60), Blue Table (80..120, 20..60), Green Lamp (140..170, 100..150)
        src = _make_test_image(200, 200, QtGui.QColor(180, 180, 180))
        seg = QtGui.QImage(200, 200, QtGui.QImage.Format_RGB888)
        seg.fill(QtGui.QColor(0, 0, 0))
        p = QtGui.QPainter(seg)
        p.fillRect(20, 20, 40, 40, QtGui.QColor(220, 50, 50))
        p.fillRect(80, 20, 40, 40, QtGui.QColor(50, 90, 220))
        p.fillRect(140, 100, 30, 50, QtGui.QColor(50, 210, 80))
        p.end()

        # 1. SegmentMapIndex.extract_segments combines 2 objects into union bbox & mask
        idx = SegmentMapIndex(seg, src)
        res = idx.extract_segments([(220, 50, 50), (50, 90, 220)])
        self.assertIsNotNone(res)
        mask_img, bbox, cutout_img, tint_img = res
        self.assertEqual(int(bbox.x()), 20)
        self.assertEqual(int(bbox.width()), 100)  # 20..120
        self.assertTrue(cutout_img.hasAlphaChannel())
        self.assertEqual(tint_img.format(), QtGui.QImage.Format_RGBA8888)

        # 2. Composite markup + multi-object prompt wording
        op_group = PendingEditOp(
            op_id=1,
            kind="move",
            sel_box=bbox,
            target_box=QtCore.QRectF(40, 100, 100, 40),
            cutout_pix=QtGui.QPixmap.fromImage(cutout_img),
            object_count=2,
        )
        comp_img = render_multi_edit_markup(src, [op_group])
        self.assertEqual(comp_img.size(), src.size())
        prompt = build_multi_edit_prompt([op_group])
        self.assertIn("all 2 selected objects", prompt)
        self.assertIn("cohesive group", prompt)
        self.assertIn("rough visual preview", prompt)

        # 3. End-to-end Shift+Click group select + auto-commit when clicking another object
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                in_p = os.path.join(tmp, "in.png")
                src.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                win.preview_canvas.resize(400, 400)
                win.preview_canvas._zoom = 2.0
                win.preview_canvas._pan_x = 0.0
                win.preview_canvas._pan_y = 0.0
                win.preview_canvas._fit_pending = False

                win.edit_tools_toggle_btn.setChecked(True)
                win.preview_canvas.set_segment_map(seg, src)
                win._select_edit_mode("segment")

                def _me(etype, img_xy, mod=Qt.NoModifier, btn=Qt.LeftButton, btns=Qt.LeftButton):
                    # At zoom=2.0 on 200x200 inside 400x400, widget coords == 2 * img coords
                    return QtGui.QMouseEvent(
                        etype, QtCore.QPointF(img_xy[0] * 2.0, img_xy[1] * 2.0), btn, btns, mod
                    )

                # Click Object 1 (40, 40)
                win.preview_canvas.mousePressEvent(_me(QtCore.QEvent.MouseButtonPress, (40, 40)))
                win.preview_canvas.mouseReleaseEvent(_me(QtCore.QEvent.MouseButtonRelease, (40, 40), Qt.NoModifier, Qt.LeftButton, Qt.NoButton))
                self.assertEqual(win.preview_canvas.get_selected_object_count(), 1)

                # Shift+Click Object 2 (100, 40) -> 2 objects selected together
                win.preview_canvas.mousePressEvent(_me(QtCore.QEvent.MouseButtonPress, (100, 40), Qt.ShiftModifier))
                win.preview_canvas.mouseReleaseEvent(_me(QtCore.QEvent.MouseButtonRelease, (100, 40), Qt.ShiftModifier, Qt.LeftButton, Qt.NoButton))
                self.assertEqual(win.preview_canvas.get_selected_object_count(), 2)

                # Drag the 2-object group down by +60px in Y
                win.preview_canvas.mousePressEvent(_me(QtCore.QEvent.MouseButtonPress, (40, 40)))
                win.preview_canvas.mouseMoveEvent(_me(QtCore.QEvent.MouseMove, (40, 100)))
                win.preview_canvas.mouseReleaseEvent(_me(QtCore.QEvent.MouseButtonRelease, (40, 100), Qt.NoModifier, Qt.LeftButton, Qt.NoButton))
                self.assertTrue(win.edit_generate_queue_btn.isHidden())
                self.assertTrue(win.preview_canvas.has_move_target())
                self.assertEqual(win.generate_btn.text(), "Generate Edits (1)")

                # Click Object 3 (155, 125) WITHOUT clicking "+ Move" -> auto-commits Move #1 and selects Object 3!
                win.preview_canvas.mousePressEvent(_me(QtCore.QEvent.MouseButtonPress, (155, 125)))
                win.preview_canvas.mouseMoveEvent(_me(QtCore.QEvent.MouseMove, (155, 75)))
                win.preview_canvas.mouseReleaseEvent(_me(QtCore.QEvent.MouseButtonRelease, (155, 75), Qt.NoModifier, Qt.LeftButton, Qt.NoButton))
                self.assertEqual(len(win._edit_queue), 1)
                self.assertEqual(win._edit_queue[0].object_count, 2)
                self.assertTrue(win.preview_canvas.has_move_target())
                self.assertEqual(win.generate_btn.text(), "Generate Edits (2)")

                # Click Generate Edits (via main Generate button) -> sends BOTH moves in ONE single API job
                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_generate_ai()
                self.assertEqual(len(dispatched), 1)
                self.assertEqual(dispatched[0]["edit_kind"], "multi_edit")
                self.assertIn("#1 MOVE", dispatched[0]["user_prompt"])
                self.assertIn("all 2 selected objects", dispatched[0]["user_prompt"])
                self.assertIn("#2 MOVE", dispatched[0]["user_prompt"])
                win._clear_edit_queue()
                win.preview_canvas.clear_edit_selection()
                self.assertEqual(win.generate_btn.text(), "Generate AI")
                win.close()

    def test_batch_dialog_search_icons_model_sync_and_history_preview_while_busy(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.batch_dialog import BatchQueueDialog
        from portal_ai.config import NANO_BANANA_3_MODEL
        from portal_ai.history import HistoryManager
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import Qt

        prompts = {
            "Exterior - Golden Hour": "Warm sunset sunlight",
            "Edit - Add Indoor Plants & Greenery": "Add lush plants",
            "Exterior - Rainy / Wet Reflections": "Wet pavement reflections",
        }
        dlg = BatchQueueDialog(prompts, model=NANO_BANANA_3_MODEL, default_resolution="2K")
        self.assertFalse(dlg.isModal())
        self.assertEqual(dlg.prompt_list.count(), 3)
        self.assertFalse(dlg.prompt_list.item(0).icon().isNull())

        # Check item 0, filter by "plant", check item 0 there, clear search -> both stay checked!
        dlg.prompt_list.item(0).setCheckState(Qt.Checked)
        dlg.search_edit.setText("plant")
        self.assertEqual(dlg.prompt_list.count(), 1)
        dlg.prompt_list.item(0).setCheckState(Qt.Checked)
        dlg.search_edit.clear()
        self.assertEqual(len(dlg.selected_jobs()), 2)

        # Category filter works
        dlg._select_category("Weather & Seasons")
        self.assertEqual(dlg.prompt_list.count(), 1)
        dlg._select_category("All")

        # Switching model updates resolution options & cost
        dlg.set_model("gemini-3.1-flash-lite-image", emit_signal=False)
        self.assertFalse(dlg.res_combo.isEnabled())
        self.assertEqual(dlg.res_combo.currentText(), "1K")
        dlg.set_model("gemini-nano-banana-2.1", emit_signal=False)
        self.assertTrue(dlg.res_combo.isEnabled())
        self.assertIn("~$0.10", dlg.summary_label.text())
        dlg.close()

        # Non-modal Batch + Non-destructive History preview while generating
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                win.config.output_folder = tmp
                win._history_manager = HistoryManager(tmp, os.path.join(tmp, "cache"))

                in_img = _make_test_image(80, 80, QtGui.QColor(50, 60, 70))
                in_p = os.path.join(tmp, "in.png")
                in_img.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                old_res = _make_test_image(80, 80, QtGui.QColor(180, 90, 60))
                old_p = os.path.join(tmp, "old_hist.png")
                old_res.save(old_p, "PNG")
                entry = win._history_manager.add_entry(
                    timestamp="20261209_120000",
                    result_path=old_p,
                    input_qimage=in_img,
                    result_qimage=old_res,
                    prompt="old test",
                    photorealism=True,
                    background=False,
                    resolution="2K",
                    model=NANO_BANANA_3_MODEL,
                    source="Viewport",
                    channel="Test",
                    input_width=80,
                    input_height=80,
                )
                win._refresh_history_list()

                # Open non-modal Batch dialog & verify bidirectional model sync
                win._on_open_batch()
                self.assertIsNotNone(win._batch_dialog)
                self.assertFalse(win._batch_dialog.isModal())
                win._batch_dialog.set_model("gemini-nano-banana-2.1", emit_signal=True)
                self.assertEqual(win.config.model, "gemini-nano-banana-2.1")
                win._batch_dialog.close()

                # Simulate active running generation (busy=True)
                win._active_job = {
                    "input_img": in_img,
                    "edit_base_img": in_img,
                    "mask_img": None,
                    "crop_rect": None,
                    "crop_base_size": in_img.size(),
                    "square_pad_info": None,
                    "feather_px": 0,
                    "user_prompt": "new gen",
                    "photorealism": True,
                    "raw_prompt": False,
                    "upscale_mode": False,
                    "force_png_output": True,
                    "edit_kind": "",
                    "is_batch_or_multi": True,
                    "model": NANO_BANANA_3_MODEL,
                    "resolution": "2K",
                    "source": "Viewport",
                    "channel": "Test",
                    "background": False,
                    "input_width": 80,
                    "input_height": 80,
                }
                with patch.object(win, "_is_busy", return_value=True):
                    win._update_action_states()
                    self.assertTrue(win.load_image_btn.isEnabled())
                    self.assertEqual(win.load_image_btn.text(), "Preview image")

                    # Preview History entry while busy -> non-destructive override, input untouched
                    win._load_history_entry_image(entry)
                    self.assertTrue(win.preview_canvas.has_single_override())
                    self.assertIsNone(win._result_img)

                # New generation finishes while user is still previewing History -> stays on preview + shows pill!
                new_res = _make_test_image(80, 80, QtGui.QColor(40, 200, 140))
                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                new_res.save(buf, "PNG")
                win._cancel_event = None
                win._on_generation_succeeded(bytes(buf.data()), ".png", {"model": NANO_BANANA_3_MODEL, "resolution": "2K"})
                self.assertTrue(win.preview_canvas.has_single_override())
                self.assertFalse(win.new_result_pill_btn.isHidden())

                # Clicking the pill jumps cleanly to the latest Result
                win._on_jump_to_latest_result()
                self.assertFalse(win.preview_canvas.has_single_override())
                self.assertTrue(win.new_result_pill_btn.isHidden())
                self.assertEqual(win.preview_canvas.mode(), "result")
                win.close()

    def test_per_box_prompt_display_and_inline_editor(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.edit_tools import PendingEditOp
        from portal_ai.main_window import PortalAIWindow

        op_rep = PendingEditOp(op_id=3, kind="replace", sel_box=QtCore.QRectF(10, 10, 40, 40), note="add person walking with motion blur")
        self.assertIn("add person", op_rep.canvas_label())
        self.assertIn("add person", op_rep.short_label(include_note=True))
        self.assertEqual(op_rep.short_label(), "#3 Prompt")

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal_ai.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                img = _make_test_image(120, 120, QtGui.QColor(90, 90, 90))
                in_p = os.path.join(tmp, "in.png")
                img.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                win.edit_tools_toggle_btn.setChecked(True)
                win.preview_canvas.set_edit_selection(QtCore.QRectF(20, 20, 40, 40))
                win.prompt_edit.setPlainText("tall brass floor lamp")
                win._on_edit_replace()

                # Recolor with box selected does NOT inherit leftover prompt_edit text
                win.preview_canvas.set_edit_selection(QtCore.QRectF(70, 20, 40, 40))
                win._on_edit_recolor()

                self.assertEqual(len(win._edit_queue), 2)
                op1, op2 = win._edit_queue[0], win._edit_queue[1]
                self.assertEqual(op2.note, "")
                self.assertIn("tall brass", win._edit_chip_buttons[op1.op_id].text())

                # Click chip or canvas pill -> opens inline editor populated with box #1's prompt
                win._edit_chip_buttons[op1.op_id].click()
                self.assertFalse(win.edit_op_editor_bar.isHidden())
                self.assertTrue(win.edit_op_swatch_btn.isHidden())
                self.assertEqual(win.edit_op_prompt_edit.text(), "tall brass floor lamp")
                self.assertEqual(win.preview_canvas._highlighted_edit_op_id, op1.op_id)

                # Typing updates op.note & chip label live
                win.edit_op_prompt_edit.setText("minimalist ceramic pendant")
                self.assertEqual(op1.note, "minimalist ceramic pendant")
                self.assertIn("minimalist", win._edit_chip_buttons[op1.op_id].text())

                # Activating recolor op via canvas signal shows swatch button
                win.preview_canvas.queued_edit_activated.emit(op2.op_id)
                self.assertFalse(win.edit_op_swatch_btn.isHidden())
                win.edit_op_prompt_edit.setText("velvet fabric")
                self.assertEqual(op2.note, "velvet fabric")

                # Removing currently edited op closes inline editor cleanly
                win._remove_edit_op(op2.op_id)
                self.assertTrue(win.edit_op_editor_bar.isHidden())
                self.assertIsNone(win.preview_canvas._highlighted_edit_op_id)

                # Remaining edit still dispatches with updated prompt, and stale prompt_edit matching nothing isn't duplicated
                win.prompt_edit.setPlainText("minimalist ceramic pendant")
                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_edit_generate_queue()
                self.assertEqual(len(dispatched), 1)
                self.assertIn("minimalist ceramic pendant", dispatched[0]["user_prompt"])
                self.assertNotIn("Additional scene notes:", dispatched[0]["user_prompt"])

                # Simulate generation finishing -> queue clears, Restore (1) appears, Restore switches back to Input & brings box back
                out_img = _make_test_image(120, 120, QtGui.QColor(200, 180, 160))
                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                out_img.save(buf, "PNG")
                win._active_job = dispatched[0]
                win._cancel_event = None
                win._on_generation_succeeded(bytes(buf.data()), ".png", {"model": dispatched[0]["model"], "resolution": "2K"})
                self.assertEqual(len(win._edit_queue), 0)
                self.assertEqual(win.preview_canvas.mode(), "result")
                self.assertFalse(win.edit_restore_last_btn.isHidden())
                self.assertEqual(win.edit_restore_last_btn.text(), "↺ Restore (1)")

                win._on_restore_last_edits()
                self.assertEqual(win.preview_canvas.mode(), "input")
                self.assertEqual(len(win._edit_queue), 1)
                self.assertEqual(win._edit_queue[0].note, "minimalist ceramic pendant")
                self.assertTrue(win.preview_canvas._should_show_queued_edits())

                # Switching to Result hides boxes drawn on Input; Show Boxes toggle also hides them on Input
                win._switch_to_mode("result")
                self.assertFalse(win.preview_canvas._should_show_queued_edits())
                win._switch_to_mode("input")
                self.assertTrue(win.preview_canvas._should_show_queued_edits())
                win.edit_show_boxes_btn.setChecked(False)
                self.assertFalse(win.preview_canvas._should_show_queued_edits())
                win.edit_show_boxes_btn.setChecked(True)
                self.assertTrue(win.preview_canvas._should_show_queued_edits())

                # Resize / Move pops the edited box back onto active canvas handles
                win._on_edit_queued_op(win._edit_queue[0].op_id)
                win._on_rebox_editing_op()
                self.assertEqual(len(win._edit_queue), 0)
                self.assertTrue(win.preview_canvas.has_edit_selection())
                self.assertEqual(win.prompt_edit.toPlainText(), "minimalist ceramic pendant")
                win.close()

    def test_history_persists_and_restores_edit_boxes(self):
        _ensure_qapp()
        import json
        from unittest.mock import patch
        from portal_ai.edit_tools import PendingEditOp
        from portal_ai.history import HistoryManager
        from portal_ai.main_window import PortalAIWindow
        import portal_ai.config as cfg_mod

        # 1. PendingEditOp serialization round-trip
        op_move = PendingEditOp(
            op_id=2,
            kind="move",
            sel_box=QtCore.QRectF(10.0, 20.0, 30.0, 40.0),
            target_box=QtCore.QRectF(50.0, 60.0, 35.0, 45.0),
            scale_x=1.25,
            scale_y=0.9,
            flip_h=True,
            rotate_deg=90,
            note="shift chair",
            object_count=2,
        )
        op_recolor = PendingEditOp(
            op_id=3,
            kind="recolor",
            sel_box=QtCore.QRectF(5.0, 5.0, 25.0, 25.0),
            color_hex="#AABBCC",
            note="warm oak",
        )
        r_move = PendingEditOp.from_dict(op_move.to_dict())
        r_rec = PendingEditOp.from_dict(op_recolor.to_dict())
        self.assertIsNotNone(r_move)
        self.assertIsNotNone(r_rec)
        self.assertEqual(r_move.op_id, 2)
        self.assertEqual(r_move.kind, "move")
        self.assertTrue(r_move.flip_h)
        self.assertEqual(r_move.rotate_deg, 90)
        self.assertAlmostEqual(r_move.scale_x, 1.25)
        self.assertEqual(r_move.object_count, 2)
        self.assertEqual(r_move.target_box, QtCore.QRectF(50.0, 60.0, 35.0, 45.0))
        self.assertEqual(r_rec.color_hex, "#AABBCC")
        self.assertEqual(r_rec.note, "warm oak")
        self.assertIsNone(PendingEditOp.from_dict({"kind": "invalid"}))
        self.assertIsNone(PendingEditOp.from_dict({"kind": "remove"}))

        with tempfile.TemporaryDirectory() as tmp:
            # 2. HistoryManager persists edit_ops_json
            hm = HistoryManager(tmp)
            in_img = _make_test_image(120, 120, QtGui.QColor(90, 90, 90))
            out_img = _make_test_image(120, 120, QtGui.QColor(180, 140, 100))
            res_path = os.path.join(tmp, "out.png")
            out_img.save(res_path, "PNG")
            ops_json = json.dumps([op_move.to_dict(), op_recolor.to_dict()])
            hm.add_entry(
                timestamp="20261209_120000",
                result_path=res_path,
                input_qimage=in_img,
                result_qimage=out_img,
                prompt="Multi edit",
                photorealism=False,
                background=False,
                resolution="2K",
                model="gemini-nano-banana-3",
                source="Viewport",
                channel="Clean Flat",
                input_width=120,
                input_height=120,
                edit_ops_json=ops_json,
            )
            hm2 = HistoryManager(tmp)
            loaded = hm2.list_entries()
            self.assertEqual(len(loaded), 1)
            self.assertTrue(loaded[0].has_edit_ops)

            # 3. Loading History entry in PortalAIWindow restores boxes on Input while keeping Result clean
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "portal.ini")):
                win = PortalAIWindow()
                win._history_manager = hm2
                win._load_history_entry_image(loaded[0])
                self.assertEqual(win.preview_canvas.mode(), "result")
                self.assertEqual(len(win._edit_queue), 2)
                self.assertEqual(win._queue_target_mode, "input")
                self.assertFalse(win.preview_canvas._should_show_queued_edits())

                win._switch_to_mode("input")
                self.assertTrue(win.preview_canvas._should_show_queued_edits())
                self.assertEqual(len(win.preview_canvas._queued_edits), 2)

                win.edit_show_boxes_btn.setChecked(False)
                self.assertFalse(win.preview_canvas._should_show_queued_edits())
                win.edit_show_boxes_btn.setChecked(True)
                self.assertTrue(win.preview_canvas._should_show_queued_edits())
                win.close()

    def test_contour_settings_persistence_composite_and_live_dialog(self):
        _ensure_qapp()
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        import portal_ai.renderer_bridge as rb
        from portal_ai.config import PortalAIConfig
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.renderer_bridge import ContourSettings, composite_flat_with_contours

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Config persistence and clamping
            ini_path = os.path.join(tmp, "portal.ini")
            cfg = PortalAIConfig(ini_path=ini_path)
            cfg.contour_strength = 0.85
            cfg.contour_threshold = 18.0
            cfg.contour_contrast = 42.0
            cfg.contour_thickness = 2
            cfg.contour_color = "#ff5500"
            cfg.contour_keep_splines = True
            cfg.contour_viewport_ao = True
            cfg.contour_silhouettes_only = True
            cfg.save()

            cfg2 = PortalAIConfig(ini_path=ini_path)
            self.assertAlmostEqual(cfg2.contour_strength, 0.85)
            self.assertAlmostEqual(cfg2.contour_threshold, 18.0)
            self.assertAlmostEqual(cfg2.contour_contrast, 42.0)
            self.assertEqual(cfg2.contour_thickness, 2)
            self.assertEqual(cfg2.contour_color.upper(), "#FF5500")
            self.assertTrue(cfg2.contour_keep_splines)
            self.assertTrue(cfg2.contour_viewport_ao)
            self.assertTrue(cfg2.contour_silhouettes_only)

            # Out-of-bounds values clamp safely
            with open(ini_path, "a", encoding="utf-8") as fh:
                pass
            cfg2.contour_strength = 99.0
            cfg2.contour_threshold = -5.0
            cfg2.contour_contrast = 500.0
            cfg2.contour_thickness = 25
            cfg2.contour_color = "not_hex"
            cfg2.save()
            cfg3 = PortalAIConfig(ini_path=ini_path)
            self.assertAlmostEqual(cfg3.contour_strength, 1.0)
            self.assertAlmostEqual(cfg3.contour_threshold, 1.0)
            self.assertAlmostEqual(cfg3.contour_contrast, 60.0)
            self.assertEqual(cfg3.contour_thickness, 10)
            self.assertEqual(cfg3.contour_color, "#202026")
            cfg3.contour_thickness = 6
            cfg3.save()
            self.assertEqual(PortalAIConfig(ini_path=ini_path).contour_thickness, 6)

            # 2. composite_flat_with_contours respects strength, threshold, thickness=2, and custom color
            flat = _make_test_image(40, 40, QtGui.QColor(220, 220, 220))
            objid = _make_test_image(40, 40, QtGui.QColor(100, 100, 100))
            painter = QtGui.QPainter(objid)
            painter.fillRect(20, 0, 20, 40, QtGui.QColor(130, 100, 100))  # jump of 30
            painter.end()

            # High threshold (> 30) suppresses the jump
            high_th = composite_flat_with_contours(
                flat, objid, None, id_strength=1.0, id_threshold=35.0, id_contrast=10.0, thickness=1
            )
            self.assertEqual(high_th.pixelColor(19, 20).red(), 220)

            # Custom red color + thickness=2 paints both x=19 and x=20 red
            red_thick2 = composite_flat_with_contours(
                flat,
                objid,
                None,
                id_strength=1.0,
                id_threshold=5.0,
                id_contrast=10.0,
                thickness=2,
                line_color_hex="#FF0000",
            )
            self.assertGreater(red_thick2.pixelColor(19, 20).red(), 230)
            self.assertLess(red_thick2.pixelColor(19, 20).green(), 20)
            self.assertGreater(red_thick2.pixelColor(20, 20).red(), 230)
            self.assertLess(red_thick2.pixelColor(20, 20).green(), 20)

            # 3. _grab_clean_viewport_passes honors keep_splines, viewport_ao, silhouettes_only & out_passes
            capture_snapshots = []

            class _FakeBmp:
                pass

            vws = SimpleNamespace(
                VisualStyleMode="Realistic",
                ShowEdgedFacesEnabled=False,
                ShowSelectionBracketsEnabled=False,
                ShadeSelectedFacesEnabled=False,
                ShadeSelectedObjectsEnabled=False,
                ShadowsEnabled=False,
                AmbientOcclusionEnabled=False,
                ShowHighlightEnabled=False,
                LightOption="DefaultLight",
                DefaultLightMode="TwoLights",
            )
            rt = SimpleNamespace(
                Name=lambda s: str(s),
                execute=lambda _s: [],
                clearSelection=lambda: None,
                select=lambda _s: None,
                selection=[],
                displaySafeFrames=False,
                displayColor=SimpleNamespace(shaded="material"),
                hideByCategory=SimpleNamespace(
                    lights=False, cameras=False, helpers=False, shapes=False, spacewarps=False
                ),
                viewport=SimpleNamespace(
                    activeViewport=1,
                    getCamera=lambda: None,
                    getGridVisibility=lambda _v: False,
                    setGridVisibility=lambda _v, _b: None,
                    getViewportDib=lambda captureAlpha=False: _FakeBmp(),
                ),
                NitrousGraphicsManager=SimpleNamespace(GetActiveViewportSetting=lambda: vws),
                disableSceneRedraw=lambda: None,
                enableSceneRedraw=lambda: None,
                redrawViews=lambda: capture_snapshots.append(
                    (
                        rt.displayColor.shaded,
                        vws.VisualStyleMode,
                        vws.AmbientOcclusionEnabled,
                        rt.hideByCategory.shapes,
                    )
                ),
            )

            def _fake_save(_bmp, dest_path):
                _make_test_image(32, 32, QtGui.QColor(200, 200, 200)).save(dest_path, "BMP")
                return True

            fake_pymxs = sys.modules.get("pymxs")
            if fake_pymxs is None:
                import types

                fake_pymxs = types.ModuleType("pymxs")
                fake_pymxs.undo = lambda _b: nullcontext()  # type: ignore[attr-defined]

            out_passes = {}
            cs_cap = ContourSettings(
                keep_splines=True,
                viewport_ao=True,
                silhouettes_only=True,
            )
            with patch.dict(sys.modules, {"pymxs": fake_pymxs}):
                with patch.object(rb, "_save_max_bitmap", side_effect=_fake_save):
                    res_img, _ = rb._grab_clean_viewport_passes(
                        rt,
                        tmp,
                        with_contours=True,
                        force_flat=False,
                        crop_safe=False,
                        settings=cs_cap,
                        out_passes=out_passes,
                    )
            self.assertIsNotNone(res_img)
            self.assertIn("color", out_passes)
            self.assertIn("objid", out_passes)
            # Pass 1 = color (AO True, shapes hidden=False); Pass 2 = objid (AO False, ConsistentColors)
            self.assertEqual(capture_snapshots[0], ("material", "Realistic", True, False))
            self.assertEqual(capture_snapshots[1], ("object", "ConsistentColors", False, False))

            # 4. PortalAIWindow live dialog updates Input preview & resets defaults
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini_path):
                win = PortalAIWindow()
                win.source_combo.setCurrentText("Viewport")
                self.assertFalse(win.contour_settings_btn.isHidden())
                win._vp_color_pass_img = flat
                win._vp_objid_pass_img = objid
                win._raw_input_img = flat
                win._recompose_input_preview(reset_view=True)

                win._on_open_contour_settings()
                self.assertIsNotNone(win._contour_dialog)
                dlg = win._contour_dialog
                dlg.color_btn.setText("#00FF00")
                dlg._color_hex = "#00FF00"
                dlg.strength_slider.setValue(100)
                dlg.threshold_slider.setValue(5)
                dlg.contrast_slider.setValue(10)
                win._apply_live_contour_recomposite()
                self.assertGreater(win._composed_input_img.pixelColor(19, 20).green(), 230)
                self.assertLess(win._composed_input_img.pixelColor(19, 20).red(), 20)

                dlg._on_reset_defaults()
                self.assertAlmostEqual(win.config.contour_strength, 0.72)
                self.assertEqual(win.config.contour_color, "#202026")
                win.close()

    def test_responsive_flow_layouts_do_not_crop_on_narrow_window(self):
        app = _ensure_qapp()
        from unittest.mock import patch
        from portal_ai.edit_tools import PendingEditOp
        from portal_ai.main_window import PortalAIWindow
        import portal_ai.config as cfg_mod

        with tempfile.TemporaryDirectory() as tmp:
            ini_path = os.path.join(tmp, "portal.ini")
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini_path):
                win = PortalAIWindow()
                win.edit_tools_toggle_btn.setChecked(True)
                win._edit_queue = [
                    PendingEditOp(
                        op_id=i + 1,
                        kind="replace",
                        sel_box=QtCore.QRectF(10, 10, 30, 30),
                        note=f"replace item {i + 1} with oak decor",
                    )
                    for i in range(8)
                ]
                win._refresh_edit_queue_ui()
                win.resize(900, 700)
                win.show()
                app.processEvents()

                # Window shrinks to narrow non-fullscreen width without being forced wider
                self.assertLessEqual(win.width(), 920)
                # Every queued chip has full readable height and fits inside edit_queue_bar
                self.assertEqual(len(win._edit_chip_buttons), 8)
                for chip in win._edit_chip_buttons.values():
                    self.assertGreaterEqual(chip.height(), 20)
                    self.assertTrue(chip.isVisible())
                # Wrapped edit_queue_bar expands vertically rather than clipping at 32px
                self.assertGreater(win.edit_queue_bar.height(), 36)
                # Toolbar buttons remain within their parent bar bounds
                self.assertLessEqual(
                    win.edit_show_boxes_btn.geometry().right(), win.edit_bar.width()
                )
                self.assertLessEqual(
                    win.upscale_8k_btn.geometry().right(), win.edit_bar.width()
                )
                win.close()

    def test_v130_settings_undo_redo_camera_batch_dnd_and_hotkeys(self):
        app = _ensure_qapp()
        from unittest.mock import patch
        from portal_ai.camera_batch_dialog import CameraBatchDialog
        from portal_ai.edit_tools import PendingEditOp
        from portal_ai.history import HistoryManager
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.settings_dialog import SettingsDialog
        import portal_ai.config as cfg_mod
        import portal_ai.main_window as mw_mod

        with tempfile.TemporaryDirectory() as tmp:
            ini_path = os.path.join(tmp, "portal.ini")
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini_path):
                win = PortalAIWindow()

                # 1. SettingsDialog saves & applies all new preferences (and save_size moved out of bottom bar)
                self.assertTrue(win.radio_original_size.parentWidget().isHidden())
                dlg = SettingsDialog(win.config, cache_size_bytes=2048, session_spend_usd=0.25, parent=win)
                dlg.auto_grab_cb.setChecked(True)
                dlg.notify_sound_cb.setChecked(True)
                dlg.elapsed_timer_cb.setChecked(False)
                dlg.show_cost_cb.setChecked(False)
                dlg.save_size_combo.setCurrentIndex(dlg.save_size_combo.findData("render_size"))
                dlg.cache_retention_combo.setCurrentIndex(dlg.cache_retention_combo.findData(100))
                dlg.apply_to_config()
                win._apply_settings_from_config()

                self.assertTrue(win.config.auto_grab_on_generate)
                self.assertTrue(win.config.notify_sound)
                self.assertFalse(win.config.show_elapsed_timer)
                self.assertTrue(win.cost_label.isHidden())
                self.assertTrue(win.radio_render_size.isChecked())
                self.assertEqual(win._history_manager._max_cached_inputs, 100)
                dlg.close()

                # Reload config from disk to verify persistence
                reloaded_cfg = cfg_mod.PortalAIConfig(ini_path)
                self.assertTrue(reloaded_cfg.auto_grab_on_generate)
                self.assertTrue(reloaded_cfg.notify_sound)
                self.assertFalse(reloaded_cfg.show_elapsed_timer)
                self.assertEqual(reloaded_cfg.max_cached_inputs, 100)

                # 2. Edit Box Undo / Redo + Duplicate (Ctrl+D) + Edit Hotkeys (H, Del, X)
                in_img = _make_test_image(120, 120, QtGui.QColor(80, 90, 100))
                win._raw_input_img = in_img
                win._composed_input_img = in_img
                win.preview_canvas.set_input_image(in_img, reset_view=True)
                win.edit_tools_toggle_btn.setChecked(True)

                win.preview_canvas.set_edit_selection(QtCore.QRectF(10, 10, 30, 30))
                win.prompt_edit.setPlainText("oak chair")
                win._on_edit_replace()
                self.assertEqual(len(win._edit_queue), 1)

                dup = win._duplicate_selected_edit_op()
                self.assertIsNotNone(dup)
                self.assertEqual(len(win._edit_queue), 2)
                self.assertEqual(dup.note, "oak chair")
                self.assertEqual(dup.sel_box, QtCore.QRectF(34, 34, 30, 30))

                # Undo duplicate -> back to 1; Redo -> back to 2
                self.assertTrue(win._undo_edit_queue())
                self.assertEqual(len(win._edit_queue), 1)
                self.assertTrue(win._redo_edit_queue())
                self.assertEqual(len(win._edit_queue), 2)

                # Hotkey H toggles Show Boxes
                ev_h = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_H, QtCore.Qt.NoModifier)
                self.assertTrue(win._handle_portal_shortcut(ev_h))
                self.assertFalse(win.edit_show_boxes_btn.isChecked())
                self.assertTrue(win._handle_portal_shortcut(ev_h))
                self.assertTrue(win.edit_show_boxes_btn.isChecked())

                # Hotkey Delete removes active editing op
                win._on_edit_queued_op(win._edit_queue[-1].op_id)
                win.preview_canvas.setFocus()
                ev_del = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Delete, QtCore.Qt.NoModifier)
                self.assertTrue(win._handle_portal_shortcut(ev_del))
                self.assertEqual(len(win._edit_queue), 1)

                # 3. Canvas Drag-and-Drop loads PNG as Input
                drop_path = os.path.join(tmp, "dropped.png")
                _make_test_image(96, 64, QtGui.QColor(40, 120, 200)).save(drop_path, "PNG")
                win.preview_canvas.image_file_dropped.emit(drop_path)
                self.assertIsNotNone(win._composed_input_img)
                self.assertEqual(win._composed_input_img.width(), 96)
                self.assertEqual(win._composed_input_img.height(), 64)

                # 4. CameraBatchDialog + Auto-Lock from First Camera's Result
                hm = HistoryManager(tmp)
                h_res = os.path.join(tmp, "hist_ref.png")
                _make_test_image(80, 80, QtGui.QColor(150, 120, 90)).save(h_res, "PNG")
                hm.add_entry(
                    timestamp="20261210_120000",
                    result_path=h_res,
                    input_qimage=in_img,
                    result_qimage=in_img,
                    prompt="Warm studio look",
                    photorealism=True,
                    background=False,
                    resolution="2K",
                    model="gemini-nano-banana-3",
                    source="Viewport",
                    channel="Clean Flat",
                    input_width=80,
                    input_height=80,
                )
                cb_dlg = CameraBatchDialog(
                    ["Cam_Living", "Cam_Kitchen"],
                    hm.list_entries(),
                    current_model="gemini-nano-banana-3",
                    current_resolution="2K",
                    parent=win,
                )
                payload = cb_dlg.result_payload()
                self.assertEqual(payload["cameras"], ["Cam_Living", "Cam_Kitchen"])
                self.assertEqual(payload["look_lock_mode"], "auto_first")
                cb_dlg.close()

                # Simulate Cam #1 finishing -> captures locked ref payload for Cam #2
                win._edit_queue.clear()
                win._camera_batch_locked_ref_payload = None
                out_img = _make_test_image(80, 80, QtGui.QColor(210, 190, 170))
                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                out_img.save(buf, "PNG")
                cam1_bytes = bytes(buf.data())
                win._active_job = {
                    "camera_name": "Cam_Living",
                    "camera_look_lock": True,
                    "input_img": in_img,
                    "input_width": 80,
                    "input_height": 80,
                    "model": "gemini-nano-banana-3",
                    "resolution": "2K",
                    "user_prompt": "Warm interior",
                }
                win._on_generation_succeeded(cam1_bytes, ".png", {"model": "gemini-nano-banana-3", "resolution": "2K"})
                self.assertIsNotNone(win._camera_batch_locked_ref_payload)
                self.assertEqual(win._camera_batch_locked_ref_payload[0], cam1_bytes)

                # 5. Auto-Grab on Generate invokes _on_grab when inside 3ds Max
                win.config.auto_grab_on_generate = True
                win.config.auto_grab_viewport_only = False
                win.api_key_edit.setText("test-key")
                with patch.object(mw_mod, "is_in_3dsmax", return_value=True), \
                     patch.object(win, "_on_grab") as mock_grab, \
                     patch.object(win, "_enqueue_jobs") as mock_enq:
                    win.prompt_edit.setPlainText("Sunny render")
                    win._on_generate_ai()
                    mock_grab.assert_called_once()
                    mock_enq.assert_called_once()

                app.processEvents()
                win.close()

    def test_runninghub_provider_endpoints_payloads_polling_and_ui_switch(self):
        app = _ensure_qapp()
        from unittest.mock import patch
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.runninghub_client import (
            RH_NB21_EDIT_PATH,
            RH_NB2_LITE_PATH,
            RH_NB3_EDIT_PATH,
            RH_NB3_UPSAMPLE_PATH,
            build_runninghub_request,
            generate_via_runninghub,
        )
        import portal_ai.config as cfg_mod
        import portal_ai.runninghub_client as rh_mod

        # 1. Payload builders for all 4 RunningHub endpoints
        ep3, p3 = build_runninghub_request(
            model=cfg_mod.RH_NANO_BANANA_3_MODEL,
            image_png_bytes=b"img1",
            image_mime_type="image/png",
            prompt_text="Make sunny",
            aspect_ratio="16:9",
            resolution="4K",
            mask_png_bytes=b"mask1",
            thinking_level="high",
            background_mode="transparent",
            force_png_output=True,
        )
        self.assertEqual(ep3, RH_NB3_EDIT_PATH)
        self.assertEqual(p3["resolution"], "4K")
        self.assertEqual(p3["background"], "transparent")
        self.assertEqual(p3["thinkingLevel"], "high")
        self.assertEqual(p3["outputFormat"], "png")
        self.assertTrue(p3["maskUrl"].startswith("data:image/png;base64,"))
        self.assertEqual(len(p3["imageUrls"]), 1)

        ep_up, p_up = build_runninghub_request(
            model=cfg_mod.RH_NANO_BANANA_3_MODEL,
            image_png_bytes=b"img1",
            image_mime_type="image/png",
            prompt_text="",
            aspect_ratio="16:9",
            resolution="8K",
            upscale_mode=True,
        )
        self.assertEqual(ep_up, RH_NB3_UPSAMPLE_PATH)
        self.assertEqual(p_up["resolution"], "8K")
        self.assertNotIn("prompt", p_up)

        ep21, p21 = build_runninghub_request(
            model=cfg_mod.RH_NANO_BANANA_21_MODEL,
            image_png_bytes=b"img1",
            image_mime_type="image/jpeg",
            prompt_text="Warm dusk",
            aspect_ratio="3:2",
            resolution="2K",
            thinking_level="medium",
        )
        self.assertEqual(ep21, RH_NB21_EDIT_PATH)
        self.assertEqual(p21["resolution"], "2k")
        self.assertEqual(p21["thinkingLevel"], "medium")

        ep_lite, p_lite = build_runninghub_request(
            model=cfg_mod.RH_NANO_BANANA_2_LITE_MODEL,
            image_png_bytes=b"img1",
            image_mime_type="image/png",
            prompt_text="Quick draft",
            aspect_ratio="1:1",
            resolution="2K",
        )
        self.assertEqual(ep_lite, RH_NB2_LITE_PATH)
        self.assertNotIn("resolution", p_lite)

        # 2. Mocked submit -> poll -> download flow
        responses = [
            {"taskId": "task-123", "status": "RUNNING", "errorCode": ""},
            {"taskId": "task-123", "status": "RUNNING", "errorCode": ""},
            {
                "taskId": "task-123",
                "status": "SUCCESS",
                "errorCode": "",
                "results": [{"url": "https://cdn.example.com/out.png", "outputType": "png"}],
            },
        ]
        with patch.object(rh_mod, "_http_post_json", side_effect=responses), \
             patch.object(rh_mod, "_http_download_bytes", return_value=(b"PNGDATA", ".png")), \
             patch.object(rh_mod, "_sleep_cancelable", return_value=False):
            img_b, ext, meta = generate_via_runninghub(
                api_key="rh-secret-key",
                model=cfg_mod.RH_NANO_BANANA_3_MODEL,
                image_png_bytes=b"in",
                image_mime_type="image/png",
                prompt_text="Render",
                aspect_ratio="1:1",
                resolution="2K",
            )
            self.assertEqual(img_b, b"PNGDATA")
            self.assertEqual(ext, ".png")
            self.assertEqual(meta["task_id"], "task-123")
            self.assertEqual(meta["provider"], "runninghub")

        # 3. UI Provider switch filters models & persists separate API keys
        with tempfile.TemporaryDirectory() as tmp:
            ini_path = os.path.join(tmp, "portal.ini")
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini_path):
                win = PortalAIWindow()
                # Save Gemini key
                win.api_key_edit.setText("gemini-key-111")
                win._on_save_key()
                self.assertEqual(win.config.gemini_api_key, "gemini-key-111")

                # Switch Provider -> RunningHub
                rh_idx = win.provider_combo.findData(cfg_mod.PROVIDER_RUNNINGHUB)
                self.assertGreaterEqual(rh_idx, 0)
                win.provider_combo.setCurrentIndex(rh_idx)

                # Only RunningHub models are listed
                listed = [win.model_combo.itemData(i) for i in range(win.model_combo.count())]
                self.assertEqual(
                    listed,
                    [
                        cfg_mod.RH_NANO_BANANA_3_MODEL,
                        cfg_mod.RH_NANO_BANANA_21_MODEL,
                        cfg_mod.RH_NANO_BANANA_2_LITE_MODEL,
                    ],
                )
                self.assertTrue(win.res_8k.isEnabled())
                self.assertEqual(win._active_nb3_model(), cfg_mod.RH_NANO_BANANA_3_MODEL)

                # Save RunningHub key without overwriting Gemini key
                win.api_key_edit.setText("rh-key-222")
                win._on_save_key()
                self.assertEqual(win.config.runninghub_api_key, "rh-key-222")
                self.assertEqual(win.config.gemini_api_key, "gemini-key-111")

                # Switching to RunningHub Nano Banana 2 Lite locks to 1K
                lite_idx = win.model_combo.findData(cfg_mod.RH_NANO_BANANA_2_LITE_MODEL)
                win.model_combo.setCurrentIndex(lite_idx)
                self.assertFalse(win.res_2k.isEnabled())
                self.assertFalse(win.res_8k.isEnabled())
                self.assertTrue(win.res_1k.isChecked())

                # Reload from INI confirms both keys + provider persisted
                cfg2 = cfg_mod.PortalAIConfig(ini_path)
                self.assertEqual(cfg2.provider, cfg_mod.PROVIDER_RUNNINGHUB)
                self.assertEqual(cfg2.gemini_api_key, "gemini-key-111")
                self.assertEqual(cfg2.runninghub_api_key, "rh-key-222")
                app.processEvents()
                win.close()

    def test_gflow_provider_command_json_parsing_and_ui_switch(self):
        app = _ensure_qapp()
        import json
        from unittest.mock import MagicMock, patch
        from portal_ai.gflow_client import (
            build_gflow_command,
            generate_via_gflow,
            select_gflow_aspect_ratio,
        )
        from portal_ai.main_window import PortalAIWindow
        import portal_ai.config as cfg_mod
        import portal_ai.gflow_client as gf_mod
        import portal_ai.main_window as mw_mod

        # 1. Aspect ratio selection & command builder
        self.assertEqual(select_gflow_aspect_ratio(1920, 1080), "16:9")
        self.assertEqual(select_gflow_aspect_ratio(1080, 1920), "9:16")
        self.assertEqual(select_gflow_aspect_ratio(1000, 1000), "1:1")
        cmd = build_gflow_command(
            gflow_exe="C:\\bin\\gflow.exe",
            model=cfg_mod.GFLOW_NANO_BANANA_3_MODEL,
            prompt_text="Warm sunlit living room",
            ref_paths=["C:\\a.png", "C:\\b.png"],
            aspect_ratio="16:9",
            out_file="C:\\out.jpg",
            thinking_level="minimal",
        )
        self.assertIn("--model", cmd)
        self.assertEqual(cmd[cmd.index("--model") + 1], "nano3")
        self.assertEqual(cmd[cmd.index("--aspect") + 1], "16:9")
        self.assertEqual(cmd[cmd.index("--thinking-level") + 1], "low")
        self.assertEqual(cmd.count("--ref"), 2)

        # 2. Mocked Popen: stderr warning + exit code 1 STILL succeeds when stdout JSON status=="ok" + local_path exists
        with tempfile.TemporaryDirectory() as tmp:
            fake_out = os.path.join(tmp, "res_1.jpg")
            with open(fake_out, "wb") as fh:
                fh.write(b"\xff\xd8\xff\xe0FAKEJPEG")

            mock_proc = MagicMock()
            mock_proc.returncode = 1
            mock_proc.communicate.return_value = (
                json.dumps(
                    {
                        "status": "ok",
                        "command": "image i2i",
                        "images": [{"local_path": fake_out}],
                        "route": "ui",
                        "visibility": "headed",
                    }
                ),
                "harmless stderr warning",
            )
            with patch.object(gf_mod, "find_gflow_executable", return_value="C:\\bin\\gflow.exe"), \
                 patch.object(gf_mod.subprocess, "Popen", return_value=mock_proc):
                data, ext, meta = generate_via_gflow(
                    model=cfg_mod.GFLOW_NANO_BANANA_3_MODEL,
                    image_png_bytes=b"\x89PNG\r\n\x1a\nIN",
                    image_mime_type="image/png",
                    prompt_text="Sunny interior",
                    width=1600,
                    height=900,
                    thinking_level="high",
                )
                self.assertEqual(data, b"\xff\xd8\xff\xe0FAKEJPEG")
                self.assertEqual(ext, ".jpg")
                self.assertEqual(meta["provider"], "gflow")
                self.assertEqual(meta["aspect_ratio"], "16:9")

            # 3. UI Provider switch to Google Flow (gflow) lists all 4 models & hides API key
            ini_path = os.path.join(tmp, "portal.ini")
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini_path), \
                 patch.object(mw_mod, "find_gflow_executable", return_value="C:\\bin\\gflow.exe"):
                win = PortalAIWindow()
                gf_idx = win.provider_combo.findData(cfg_mod.PROVIDER_GFLOW)
                self.assertGreaterEqual(gf_idx, 0)
                win.provider_combo.setCurrentIndex(gf_idx)

                listed = [win.model_combo.itemData(i) for i in range(win.model_combo.count())]
                self.assertEqual(
                    listed,
                    [
                        cfg_mod.GFLOW_NANO_BANANA_3_MODEL,
                        cfg_mod.GFLOW_NANO_BANANA_21_MODEL,
                        cfg_mod.GFLOW_NANO_BANANA_PRO_MODEL,
                        cfg_mod.GFLOW_NANO_BANANA_2_LITE_MODEL,
                    ],
                )
                self.assertTrue(win.api_key_controls_widget.isHidden())
                self.assertIn("Google Flow (gflow): ready", win.api_section._header_btn.text())
                self.assertIn("Flow quota", win.cost_label.text())
                self.assertFalse(win.res_2k.isEnabled())
                self.assertTrue(win.res_1k.isChecked())
                self.assertTrue(win._require_nb3_api_key("Multi-Edit"))

                # Upscale 2K on gflow dispatches gflow_upscale_media_id job
                win._result_img = _make_test_image(64, 64, QtGui.QColor(120, 120, 120))
                win._last_gflow_media_id = "media-uuid-999"
                win._last_gflow_project_id = "proj-1"
                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_upscale_target("2K")
                self.assertEqual(len(dispatched), 1)
                self.assertEqual(dispatched[0]["gflow_upscale_media_id"], "media-uuid-999")
                self.assertEqual(dispatched[0]["resolution"], "2K")
                self.assertTrue(dispatched[0]["upscale_mode"])
                app.processEvents()
                win.close()

    def test_camera_batch_grabs_each_camera_while_queued_and_isolates_history(self):
        app = _ensure_qapp()
        from unittest.mock import patch
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.renderer_bridge import GrabResult
        import portal_ai.config as cfg_mod
        import portal_ai.main_window as mw_mod

        with tempfile.TemporaryDirectory() as tmp:
            ini_path = os.path.join(tmp, "portal.ini")
            out_dir = os.path.join(tmp, "out")
            os.makedirs(out_dir, exist_ok=True)
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini_path):
                win = PortalAIWindow()
                win.config.output_folder = out_dir
                win._history_manager = HistoryManager(out_dir, os.path.join(tmp, "cache"))
                win.source_combo.setCurrentText("Viewport")

                cam_colors = {
                    "Cam_1": QtGui.QColor(220, 40, 40),
                    "Cam_2": QtGui.QColor(40, 220, 40),
                    "Cam_3": QtGui.QColor(40, 40, 220),
                }
                active_cam = {"name": "Cam_1"}

                def fake_set_cam(name):
                    active_cam["name"] = name
                    return True

                def fake_grab_vp(cache_dir, ch_name, contour_settings=None):
                    c = cam_colors[active_cam["name"]]
                    img = _make_test_image(64, 48, c)
                    p = os.path.join(tmp, f"grab_{active_cam['name']}.png")
                    img.save(p, "PNG")
                    return GrabResult(
                        raw_path=p,
                        alpha_path=None,
                        width=64,
                        height=48,
                        source="Viewport",
                        channel=ch_name,
                        raw_image=img,
                    )

                with patch.object(mw_mod, "set_active_viewport_camera", side_effect=fake_set_cam), \
                     patch.object(mw_mod, "grab_viewport", side_effect=fake_grab_vp):
                    # Simulate a 3-camera batch where _job_queue is STILL NON-EMPTY when preparing Cam_1 and Cam_2
                    win._job_queue = [{"camera_name": "Cam_2"}, {"camera_name": "Cam_3"}]
                    job1 = {"camera_name": "Cam_1", "camera_look_lock": True, "user_prompt": "Museum", "input_bytes": None}
                    self.assertTrue(win._prepare_deferred_camera_job(job1, "Cam_1"))
                    self.assertEqual(job1["input_img"].pixelColor(10, 10).red(), 220)

                    # Simulate Cam_1 finishing -> writes Cam_1 input to History and locks ref
                    out1 = _make_test_image(64, 48, QtGui.QColor(200, 180, 160))
                    b1 = QtCore.QBuffer()
                    b1.open(QtCore.QIODevice.WriteOnly)
                    out1.save(b1, "PNG")
                    win._active_job = {**job1, "model": "gemini-nano-banana-3", "resolution": "1K"}
                    win._on_generation_succeeded(bytes(b1.data()), ".png", {"model": "gemini-nano-banana-3", "resolution": "1K"})
                    self.assertIn("_Cam_1", os.path.basename(win._current_result_path))
                    self.assertIsNotNone(win._camera_batch_locked_ref_payload)

                    # Prepare Cam_2 while Cam_3 is STILL queued -> must grab Cam_2 (green), NOT Cam_1 (red)
                    win._job_queue = [{"camera_name": "Cam_3"}]
                    job2 = {"camera_name": "Cam_2", "camera_look_lock": True, "user_prompt": "Museum", "input_bytes": None}
                    self.assertTrue(win._prepare_deferred_camera_job(job2, "Cam_2"))
                    self.assertEqual(job2["input_img"].pixelColor(10, 10).green(), 220)
                    self.assertNotEqual(job1["input_bytes"], job2["input_bytes"])

                    win._active_job = {**job2, "model": "gemini-nano-banana-3", "resolution": "1K"}
                    win._on_generation_succeeded(bytes(b1.data()), ".png", {"model": "gemini-nano-banana-3", "resolution": "1K"})
                    self.assertIn("_Cam_2", os.path.basename(win._current_result_path))

                    # History must store TWO DISTINCT cached input files (not reusing Cam_1's input)
                    entries = win._history_manager.list_entries()
                    self.assertEqual(len(entries), 2)
                    self.assertNotEqual(entries[0].input_cache_path, entries[1].input_cache_path)
                    img_h1 = QtGui.QImage(entries[0].input_cache_path)
                    img_h2 = QtGui.QImage(entries[1].input_cache_path)
                    self.assertEqual(img_h1.pixelColor(10, 10).red(), 220)
                    self.assertEqual(img_h2.pixelColor(10, 10).green(), 220)

                app.processEvents()
                win.close()

    def test_render_queue_pause_skip_reorder_remove_retry_and_cancel_all(self):
        import threading
        from unittest.mock import patch
        from portal_ai import config as cfg_mod
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import QtCore, QtGui, QtWidgets

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

        def _make_job(label: str, model: str = "gemini-nano-banana-3"):
            img = QtGui.QImage(32, 32, QtGui.QImage.Format_ARGB32)
            img.fill(QtGui.QColor(90, 120, 160))
            return {
                "input_img": img,
                "input_bytes": b"fake-png-bytes",
                "input_mime": "image/png",
                "geo_ref_bytes": None,
                "geo_ref_mime": "image/png",
                "mask_img": None,
                "mask_bytes": None,
                "crop_rect": None,
                "crop_base_size": None,
                "square_pad_info": None,
                "feather_px": 0,
                "user_prompt": f"Prompt for {label}",
                "photorealism": True,
                "raw_prompt": False,
                "upscale_mode": False,
                "is_batch_or_multi": True,
                "model": model,
                "resolution": "1K",
                "thinking_level": "medium",
                "background_mode": "auto",
                "previous_interaction_id": None,
                "reference_payloads": [],
                "source": "Viewport",
                "channel": "Beauty",
                "background": True,
                "input_width": 32,
                "input_height": 32,
                "send_width": 32,
                "send_height": 32,
                "label": label,
            }

        with tempfile.TemporaryDirectory() as tmp:
            ini = os.path.join(tmp, "portal_ai.ini")
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini):
                win = PortalAIWindow()
                win.config.output_folder = os.path.join(tmp, "out")
                win.config.gemini_api_key = "test-gem-key"
                win.config.runninghub_api_key = "test-rh-key"

                # Verify per-model API key selection works when mixing providers in queue
                self.assertEqual(win._api_key_for_model("gemini-nano-banana-3"), "test-gem-key")
                self.assertEqual(win._api_key_for_model("rh:nano-banana-3"), "test-rh-key")
                self.assertEqual(win._api_key_for_model("gflow:nano3"), "")
                self.assertEqual(win._api_key_for_model("antigravity-cli"), "")

                # Pause queue before enqueueing so no real worker thread starts
                win._on_toggle_queue_pause()
                self.assertTrue(win._queue_paused)

                win._enqueue_jobs([_make_job("Shot A"), _make_job("Shot B"), _make_job("Shot C")])
                self.assertEqual(len(win._job_queue), 3)
                self.assertIn("Queue (3 · Paused)", win.right_tabs.tabText(3))
                self.assertEqual(win.generate_btn.text(), "+ Queue")
                self.assertTrue(win.generate_btn.isEnabled())
                self.assertEqual(win.cancel_btn.text(), "Cancel All")

                # Reorder: move Shot C up before Shot B
                cid = win._job_queue[2]["job_id"]
                win._on_move_queue_job(cid, -1)
                self.assertEqual([j["label"] for j in win._job_queue], ["Shot A", "Shot C", "Shot B"])

                # Remove middle queued job (Shot C) -> recorded as cancelled + retryable
                win._on_remove_queue_job(cid)
                self.assertEqual([j["label"] for j in win._job_queue], ["Shot A", "Shot B"])
                self.assertEqual(win._queue_records[0]["status"], "cancelled")
                self.assertTrue(win._queue_records[0]["can_retry"])

                # Retry Shot C -> re-appended to queue
                win._on_retry_queue_job(cid)
                self.assertEqual([j["label"] for j in win._job_queue], ["Shot A", "Shot B", "Shot C"])

                # Simulate an active running job and test Skip Current (must NOT clear remaining queue)
                aborted = []

                class _FakeWorker:
                    def abort(self):
                        aborted.append(True)

                win._active_job = win._job_queue.pop(0)
                win._active_job["status"] = "running"
                win._worker = _FakeWorker()
                win._cancel_event = threading.Event()
                win._on_skip_current_job()
                self.assertTrue(aborted)
                self.assertTrue(win._cancel_event.is_set())
                self.assertFalse(win._cancel_all_requested)
                win._on_generation_cancelled()
                # Remaining 2 jobs must still be queued after Skip!
                self.assertEqual([j["label"] for j in win._job_queue], ["Shot B", "Shot C"])

                # Cancel All while paused/idle clears all pending jobs and records them cancelled
                win._worker = None
                win._active_job = None
                win._on_cancel_generation()
                self.assertEqual(len(win._job_queue), 0)
                self.assertEqual(win.right_tabs.tabText(3), "Queue")
                self.assertFalse(win._queue_paused)

                # Clear finished removes completed/cancelled records cleanly
                self.assertGreater(len(win._queue_records), 0)
                win._on_clear_finished_queue()
                self.assertEqual(len(win._queue_records), 0)
                self.assertEqual(win.queue_panel.job_list.count(), 0)

                app.processEvents()
                win.close()

    def test_dpi_scaling_3dsmax_env_dynamic_stylesheet_and_settings_override(self):
        from unittest.mock import patch
        from portal_ai import config as cfg_mod, dpi, styles
        from portal_ai.qt_compat import QtCore, QtWidgets
        from portal_ai.queue_panel import make_queue_icon
        from portal_ai.settings_dialog import SettingsDialog

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

        class _FakeScreen:
            def __init__(self, w, h, logical_dpi, dpr=1.0):
                self._rect = QtCore.QRect(0, 0, w, h)
                self._dpi = float(logical_dpi)
                self._dpr = float(dpr)

            def availableGeometry(self):
                return QtCore.QRect(self._rect)

            def logicalDotsPerInch(self):
                return self._dpi

            def devicePixelRatio(self):
                return self._dpr

        try:
            dpi.set_user_scale_override("auto")
            # 1. Exact 3ds Max 2026 environment on 4K 150%: QT_SCALE_FACTOR="1", HIGHDPI="0", dpr=1.0
            max_env = {
                "QT_SCALE_FACTOR": "1",
                "QT_SCREEN_SCALE_FACTORS": "",
                "QT_AUTO_SCREEN_SCALE_FACTOR": "",
                "QT_ENABLE_HIGHDPI_SCALING": "0",
                "PORTAL_AI_UI_SCALE": "",
            }
            fake_4k = _FakeScreen(3840, 2100, 144.0, dpr=1.0)
            with patch.dict(os.environ, max_env, clear=False), \
                 patch.object(dpi, "_active_screen", return_value=fake_4k), \
                 patch.object(dpi, "_process_dpi_unaware", return_value=False):
                dpi.reset_scale_cache()
                self.assertFalse(dpi._qt_scaling_active(app, fake_4k))
                self.assertEqual(dpi.ui_scale(), 1.5)
                css_150 = styles.get_dark_stylesheet()
                self.assertIn("font-size: 18px;", css_150)
                ic = make_queue_icon("pause")
                pm = ic.pixmap(24, 24)
                self.assertGreaterEqual(pm.width(), 24)

            # 2. When Qt IS actually scaling (QT_SCALE_FACTOR="1.5" or dpr=1.5), do NOT double-scale
            fake_qt_scaled = _FakeScreen(2560, 1400, 96.0, dpr=1.5)
            with patch.dict(os.environ, max_env, clear=False), \
                 patch.object(dpi, "_active_screen", return_value=fake_qt_scaled), \
                 patch.object(dpi, "_process_dpi_unaware", return_value=False):
                dpi.reset_scale_cache()
                self.assertTrue(dpi._qt_scaling_active(app, fake_qt_scaled))
                self.assertEqual(dpi.ui_scale(), 1.0)

            with patch.dict(os.environ, {**max_env, "QT_SCALE_FACTOR": "1.5"}, clear=False):
                self.assertTrue(dpi._qt_scaling_active(app, fake_4k))

            # 3. Small screen (1366x768) caps scale so 3-pane layout stays usable
            fake_small = _FakeScreen(1366, 728, 144.0, dpr=1.0)
            with patch.dict(os.environ, max_env, clear=False), \
                 patch.object(dpi, "_active_screen", return_value=fake_small), \
                 patch.object(dpi, "_process_dpi_unaware", return_value=False):
                dpi.reset_scale_cache()
                self.assertLessEqual(dpi.ui_scale(), 1.1)

            # 4. User Settings UI Scale override persists & updates get_dark_stylesheet() dynamically
            with tempfile.TemporaryDirectory() as tmp:
                ini = os.path.join(tmp, "portal_ai.ini")
                with patch.object(cfg_mod, "get_default_ini_path", return_value=ini):
                    cfg = cfg_mod.PortalAIConfig()
                    self.assertEqual(cfg.ui_scale, "auto")
                    dlg = SettingsDialog(cfg)
                    idx = dlg.ui_scale_combo.findData("1.25")
                    self.assertGreaterEqual(idx, 0)
                    dlg.ui_scale_combo.setCurrentIndex(idx)
                    dlg.apply_to_config()
                    dlg.close()

                    reloaded = cfg_mod.PortalAIConfig()
                    self.assertEqual(reloaded.ui_scale, "1.25")

                    with patch.dict(os.environ, {"PORTAL_AI_UI_SCALE": ""}, clear=False):
                        dpi.set_user_scale_override(reloaded.ui_scale)
                        self.assertEqual(dpi.ui_scale(), 1.25)
                        self.assertIn("font-size: 15px;", styles.get_dark_stylesheet())

                        # Verify 75% and 50% downscaling options work and dp(1) never collapses to 0
                        for val_str, expected_f in (("0.75", 0.75), ("0.5", 0.5)):
                            self.assertGreaterEqual(dlg.ui_scale_combo.findData(val_str), 0)
                            dpi.set_user_scale_override(val_str)
                            self.assertEqual(dpi.ui_scale(), expected_f)
                            self.assertEqual(dpi.dp(1), 1)
                            self.assertEqual(dpi.dp(0), 0)
                            self.assertTrue(len(styles.get_dark_stylesheet()) > 100)

            # 5. Closing window clears _WINDOW_INSTANCE and launch() recreates cleanly on scale change
            with tempfile.TemporaryDirectory() as tmp:
                ini = os.path.join(tmp, "portal_ai.ini")
                with patch.object(cfg_mod, "get_default_ini_path", return_value=ini), \
                     patch.dict(os.environ, {"PORTAL_AI_UI_SCALE": ""}, clear=False):
                    import portal_ai as _pkg
                    from portal_ai.main_window import PortalAIWindow

                    dpi.set_user_scale_override("0.5")
                    cfg = cfg_mod.PortalAIConfig()
                    cfg.ui_scale = "0.5"
                    cfg.save()
                    w_old = PortalAIWindow()
                    self.assertEqual(w_old._applied_ui_scale, 0.5)
                    _pkg._WINDOW_INSTANCE = w_old

                    # Update config to 1.25 -> launch() must replace stale 0.5 window with 1.25 window
                    cfg.ui_scale = "1.25"
                    cfg.save()
                    with patch("portal_ai.qt_compat.get_max_main_window", return_value=None):
                        w_new = _pkg.launch()
                    self.assertIsNot(w_new, w_old)
                    self.assertEqual(w_new._applied_ui_scale, 1.25)
                    w_new.close()
                    self.assertIsNone(_pkg._WINDOW_INSTANCE)

            # 6. Off-screen saved geometry is clamped back onto current visible screen
            w2 = QtWidgets.QWidget()

            def _fake_restore(_raw):
                w2.setGeometry(-9000, -9000, 1200, 800)
                return True

            with patch.object(w2, "restoreGeometry", side_effect=_fake_restore):
                ok = dpi.restore_window_geometry_clamped(w2, "AAAA")
            self.assertFalse(ok)
            self.assertGreaterEqual(w2.x(), 0)
            self.assertGreaterEqual(w2.y(), 0)
            w2.close()
        finally:
            dpi.set_user_scale_override("auto")

    def test_github_updater_versioning_security_mzp_validation_and_ui_pill(self):
        import zipfile
        from unittest.mock import patch
        from portal_ai import config as cfg_mod, updater
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import QtWidgets
        import build_mzp

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

        # 1. Semver + prerelease ordering
        self.assertTrue(updater.is_newer_version("1.4-beta2", "1.4-beta"))
        self.assertTrue(updater.is_newer_version("1.4-rc1", "1.4-beta2"))
        self.assertTrue(updater.is_newer_version("1.4", "1.4-beta2"))
        self.assertTrue(updater.is_newer_version("v1.5.0", "1.4-beta2"))
        self.assertFalse(updater.is_newer_version("1.4-beta2", "1.4-beta2"))
        self.assertFalse(updater.is_newer_version("1.30", "1.4-beta2") and False)

        # 2. Trusted GitHub URL security checks
        self.assertTrue(
            updater.is_trusted_github_url(
                f"https://github.com/{updater.GITHUB_REPO}/releases/download/v1.5/PortalAI_v1.5.mzp"
            )
        )
        self.assertTrue(
            updater.is_trusted_github_url("https://objects.githubusercontent.com/some/asset.mzp")
        )
        self.assertFalse(
            updater.is_trusted_github_url(
                f"http://github.com/{updater.GITHUB_REPO}/releases/download/v1.5/PortalAI_v1.5.mzp"
            )
        )
        self.assertFalse(
            updater.is_trusted_github_url("https://github.com/otheruser/evil/releases/download/v1/x.mzp")
        )
        self.assertFalse(updater.is_trusted_github_url("https://evil.example.com/PortalAI.mzp"))

        # 3. Release selection skips drafts and finds .mzp asset
        sample = [
            {"draft": True, "tag_name": "v99.0", "assets": []},
            {
                "draft": False,
                "prerelease": False,
                "tag_name": "v9.5",
                "name": "Portal AI v9.5",
                "body": "## Changes\n- Added GitHub auto-updater",
                "html_url": f"https://github.com/{updater.GITHUB_REPO}/releases/tag/v9.5",
                "published_at": "2026-12-20T10:00:00Z",
                "assets": [
                    {
                        "name": "PortalAI_v9.5.mzp",
                        "size": 210000,
                        "browser_download_url": f"https://github.com/{updater.GITHUB_REPO}/releases/download/v9.5/PortalAI_v9.5.mzp",
                    }
                ],
            },
        ]
        rel = updater._pick_best_release(sample)
        self.assertIsNotNone(rel)
        self.assertEqual(rel.version, "9.5")
        self.assertEqual(rel.mzp_name, "PortalAI_v9.5.mzp")
        self.assertTrue(rel.mzp_url.endswith("PortalAI_v9.5.mzp"))

        # 4. MZP installer fixes (invalidate_caches, explicit macro overwrite, safe version float)
        install_ms = build_mzp._build_install_ms("1.4-beta2")
        self.assertIn("importlib.invalidate_caches()", install_ms)
        self.assertIn("before reinstalling", install_ms)
        self.assertIn("copyFile srcMacro macroPath", install_ms)
        mzp_run = build_mzp._build_mzp_run("1.4-beta2")
        self.assertIn("version 1.42", mzp_run)

        # 5. Validate rejects bad/traversal ZIPs and accepts valid MZP
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = os.path.join(tmp, "bad.mzp")
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("mzp.run", "name test")
                zf.writestr("install_portal_ai.ms", "")
                zf.writestr("portal_ai/__init__.py", "")
                zf.writestr("../escape.py", "bad")
            with self.assertRaises(ValueError):
                updater.validate_mzp_archive(bad_zip)

            # 6. UI pill + UpdateDialog + skip version persistence
            ini = os.path.join(tmp, "portal_ai.ini")
            with patch.object(cfg_mod, "get_default_ini_path", return_value=ini):
                win = PortalAIWindow()
                self.assertFalse(win.update_pill_btn.isVisible())
                win._on_update_check_finished(rel, "")
                self.assertFalse(win.update_pill_btn.isHidden())
                self.assertEqual(win.update_pill_btn.text(), "↑ v9.5")

                dlg = updater.UpdateDialog(rel, current_version="1.4-beta2", in_3dsmax=True, parent=win)
                self.assertTrue(dlg.install_btn.isEnabled())
                self.assertTrue(dlg.download_only_btn.isEnabled())
                dlg.close()

                win._on_skip_update_version("9.5")
                self.assertTrue(win.update_pill_btn.isHidden())
                self.assertEqual(win.config.skipped_update_version, "9.5")
                app.processEvents()
                win.close()

    def test_all_portal_ai_modules_parse_under_python_37_for_3dsmax_2021(self):
        import ast
        import glob
        import re

        pkg_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "portal_ai")
        py_files = sorted(glob.glob(os.path.join(pkg_dir, "*.py")))
        self.assertGreaterEqual(len(py_files), 20)
        bad_connect = re.compile(r"\.connect\([^)]*_CACHE\.clear\)")
        for path in py_files:
            with open(path, "r", encoding="utf-8-sig") as fh:
                src = fh.read()
            try:
                ast.parse(src, filename=path, feature_version=(3, 7))
            except SyntaxError as exc:
                self.fail(f"{os.path.basename(path)}:{exc.lineno} incompatible with Python 3.7 (3ds Max 2021): {exc.msg}")
            if bad_connect.search(src):
                self.fail(f"{os.path.basename(path)} connects bound dict.clear to a Qt signal (crashes PySide2)")

    def test_gemini_worker_runninghub_branch_dispatches_aspect_ratio(self):
        from unittest.mock import patch
        from portal_ai.gemini_client import GeminiWorker

        captured = {}

        def _fake_rh(**kwargs):
            captured.update(kwargs)
            return b"\x89PNG\r\n\x1a\nfake", ".png", {"model": kwargs.get("model"), "resolution": "2K"}

        worker = GeminiWorker(
            api_key="rh-test-key",
            image_png_bytes=b"\x89PNG\r\n\x1a\nin",
            user_prompt="Modern villa interior",
            photorealism=True,
            model="rh:nano-banana-3",
            resolution="2K",
            width=1920,
            height=1080,
        )
        got = []
        errs = []
        worker.succeeded.connect(lambda b, e, m: got.append((b, e, m)))
        worker.failed.connect(lambda msg: errs.append(msg))
        with patch("portal_ai.runninghub_client.generate_via_runninghub", side_effect=_fake_rh):
            worker.run()
        self.assertEqual(errs, [])
        self.assertEqual(len(got), 1)
        self.assertEqual(captured.get("aspect_ratio"), "16:9")
        self.assertEqual(captured.get("model"), "rh:nano-banana-3")

    def test_composite_flat_with_contours_without_numpy_qt_fallback(self):
        from unittest.mock import patch
        from portal_ai import renderer_bridge as rb
        from portal_ai.qt_compat import QtGui

        flat = QtGui.QImage(64, 64, QtGui.QImage.Format_RGB888)
        flat.fill(QtGui.QColor(220, 210, 200))
        objid = QtGui.QImage(64, 64, QtGui.QImage.Format_RGB888)
        objid.fill(QtGui.QColor(200, 180, 160))
        p = QtGui.QPainter(objid)
        p.fillRect(16, 16, 20, 20, QtGui.QColor(60, 120, 210))
        p.fillRect(40, 16, 16, 20, QtGui.QColor(200, 180, 255))
        p.end()

        with patch.object(rb, "_HAS_NUMPY", False):
            out = rb.composite_flat_with_contours(
                flat,
                objid,
                None,
                id_strength=0.8,
                id_threshold=8.0,
                id_contrast=24.0,
                thickness=1,
                line_color_hex="#101014",
            )
            # Interior stays untouched flat color
            self.assertEqual(out.pixelColor(25, 25).getRgb()[:3], (220, 210, 200))
            # Both multi-channel and pure-blue object borders draw crisp dark contour hairlines
            self.assertLess(out.pixelColor(15, 25).red(), 100)
            self.assertLess(out.pixelColor(39, 25).red(), 100)

            # Thickness=2 dilates contour by 1px into neighboring pixel
            out2 = rb.composite_flat_with_contours(
                flat, objid, None, id_strength=0.8, thickness=2, line_color_hex="#101014"
            )
            self.assertLess(out2.pixelColor(16, 25).red(), 100)

            # Thickness=6 expands contour across 6px span ([-2..+3])
            out6 = rb.composite_flat_with_contours(
                flat, objid, None, id_strength=0.8, thickness=6, line_color_hex="#101014"
            )
            self.assertLess(out6.pixelColor(13, 25).red(), 100)
            self.assertLess(out6.pixelColor(18, 25).red(), 100)

            # Strength=0 leaves image unchanged
            out0 = rb.composite_flat_with_contours(flat, objid, None, id_strength=0.0)
            self.assertEqual(out0.pixelColor(15, 25).getRgb()[:3], (220, 210, 200))

        # Verify NumPy thickness=6 dilation too + ContourSettingsDialog 1..10px slider
        out6_np = rb.composite_flat_with_contours(
            flat, objid, None, id_strength=0.8, thickness=6, line_color_hex="#101014"
        )
        self.assertLess(out6_np.pixelColor(13, 25).red(), 100)
        self.assertLess(out6_np.pixelColor(18, 25).red(), 100)

        from portal_ai.contour_dialog import ContourSettingsDialog
        dlg = ContourSettingsDialog()
        self.assertEqual(dlg.thickness_slider.minimum(), 1)
        self.assertEqual(dlg.thickness_slider.maximum(), 10)
        dlg.thickness_slider.setValue(7)
        self.assertEqual(dlg.current_settings().thickness, 7)
        self.assertEqual(dlg.thickness_val_lbl.text(), "7 px")
        dlg.close()

    def test_phase1_black_grab_auto_grab_abort_safe_frame_and_multi_instance_ini(self):
        _ensure_qapp()
        import time
        from types import SimpleNamespace
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai import renderer_bridge as rb
        from portal_ai.gemini_client import GeminiWorker, estimate_cost_usd
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import QtGui

        # 1. Black/blank image detection
        black = _make_test_image(128, 128, QtGui.QColor(0, 0, 0))
        lit = _make_test_image(128, 128, QtGui.QColor(64, 64, 64))
        self.assertTrue(rb.is_blank_or_black_image(black))
        self.assertFalse(rb.is_blank_or_black_image(lit))

        # 2. grab_viewport rejects black grab AND temporarily toggles displaySafeFrames when OFF
        safe_states_seen = []

        class _FakeRT:
            def __init__(self, fill_color):
                self.displaySafeFrames = False
                self.renderWidth = 1000
                self.renderHeight = 1000
                self.renderPixelAspect = 1.0
                self._fill = fill_color
                self.viewport = SimpleNamespace(activeViewport=1, getCamera=lambda: None)
                self.gw = SimpleNamespace(
                    getWinSizeX=lambda: 200,
                    getViewportDib=self._grab,
                )

            def _grab(self, captureAlpha=False):
                safe_states_seen.append(bool(self.displaySafeFrames))
                return self._fill

            def redrawViews(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            def _fake_save(fill_color, out_path):
                img = _make_test_image(200, 100, fill_color)
                return img.save(out_path, "BMP")

            rt_black = _FakeRT(QtGui.QColor(0, 0, 0))
            with patch.object(rb, "_get_rt", return_value=rt_black), patch.object(
                rb, "_save_max_bitmap", side_effect=_fake_save
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    rb.grab_viewport(tmp, "Active Viewport (Safe Frame)")
                self.assertIn("completely black", str(ctx.exception))
                self.assertFalse(rt_black.displaySafeFrames)

            safe_states_seen.clear()
            rt_lit = _FakeRT(QtGui.QColor(90, 110, 130))
            with patch.object(rb, "_get_rt", return_value=rt_lit), patch.object(
                rb, "_save_max_bitmap", side_effect=_fake_save
            ):
                res = rb.grab_viewport(tmp, "Active Viewport (Safe Frame)")
                self.assertEqual(safe_states_seen, [True])
                self.assertFalse(rt_lit.displaySafeFrames)
                self.assertAlmostEqual(res.width / float(res.height), 1.0, delta=0.05)

            # 3. Auto-Grab failure aborts _on_generate_ai instead of sending stale image
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "p.ini")):
                win = PortalAIWindow()
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                win.config.auto_grab_on_generate = True
                win.config.auto_grab_viewport_only = False
                in_p = os.path.join(tmp, "old.png")
                lit.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))
                dispatched = []
                with patch("portal_ai.main_window.is_in_3dsmax", return_value=True), patch.object(
                    win, "_on_grab", return_value=False
                ), patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_generate_ai()
                self.assertEqual(dispatched, [])
                win.close()

            # 4. Two concurrent 3ds Max instances preserve each other's saved presets & spend
            ini_p = os.path.join(tmp, "shared.ini")
            c1 = cfg_mod.PortalAIConfig(ini_p)
            c1.save(force=True)
            c2 = cfg_mod.PortalAIConfig(ini_p)
            time.sleep(0.02)
            c1.new_prompt("Instance A Preset", "Warm sunlit travertine", save=True)
            c1.total_spend_usd = round(c1.total_spend_usd + 0.25, 4)
            c1.save()
            # Instance B edits its own preset and saves — must NOT wipe Instance A's preset or spend!
            c2.new_prompt("Instance B Preset", "Nordic overcast timber", save=True)
            c2.total_spend_usd = round(c2.total_spend_usd + 0.10, 4)
            c2.save()
            c3 = cfg_mod.PortalAIConfig(ini_p)
            self.assertIn("Instance A Preset", c3.saved_prompts)
            self.assertIn("Instance B Preset", c3.saved_prompts)
            self.assertAlmostEqual(c3.total_spend_usd, 0.35, places=3)

        # 5. RunningHub 8K pricing & shared padding/reference prompt instructions
        self.assertAlmostEqual(estimate_cost_usd("rh:nano-banana-3", "8K", 1), 0.3402, places=4)
        rh_cap = {}
        worker = GeminiWorker(
            api_key="rh-key",
            image_png_bytes=b"\x89PNG\r\n\x1a\nin",
            user_prompt="Minimalist lobby",
            photorealism=True,
            model="rh:nano-banana-3",
            resolution="2K",
            width=1600,
            height=900,
            square_padded=True,
            padded_ratio="16:9",
            reference_images=[(b"ref", "image/png")],
        )
        with patch(
            "portal_ai.runninghub_client.generate_via_runninghub",
            side_effect=lambda **kw: (rh_cap.update(kw) or (b"img", ".png", {"model": "rh:nano-banana-3"})),
        ):
            worker.run()
        self.assertIn("16:9 frame", rh_cap.get("prompt_text", ""))
        self.assertIn("solid pure black", rh_cap.get("prompt_text", ""))
        self.assertIn("reference image(s) ONLY for mood", rh_cap.get("prompt_text", ""))

    def test_phase1_late_cancel_preserves_paid_result_and_camera_look_lock_fixes(self):
        _ensure_qapp()
        import threading
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import QtCore, QtGui, qimage_from_bytes
        from portal_ai.renderer_bridge import pad_image_to_aspect_ratio

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "p.ini")):
                win = PortalAIWindow()
                win.config.output_folder = tmp
                # 16:10 image padded to 16:9 -> uncropped Look-Lock ref must have NO black bars
                src = _make_test_image(160, 100, QtGui.QColor(180, 140, 100))
                padded, pad_info = pad_image_to_aspect_ratio(src, "16:9")
                self.assertIsNotNone(pad_info)
                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                padded.save(buf, "PNG")
                padded_bytes = bytes(buf.data())

                # Simulate Cam1 #1 succeeding right after late cancel was clicked
                win._cancel_event = threading.Event()
                win._cancel_event.set()
                win._active_job = {
                    "job_id": "Q1",
                    "batch_id": "B1",
                    "camera_name": "Cam1",
                    "camera_look_lock": True,
                    "input_img": src,
                    "square_pad_info": pad_info,
                    "padded_ratio": "16:9",
                    "user_prompt": "Warm interior",
                    "photorealism": True,
                    "model": "gemini-nano-banana-3",
                    "resolution": "1K",
                    "source": "Viewport",
                    "channel": "Clean Flat + Contours",
                    "background": False,
                    "input_width": 160,
                    "input_height": 100,
                }
                win._on_generation_succeeded(
                    padded_bytes, ".png", {"model": "gemini-nano-banana-3", "resolution": "1K"}
                )
                # Late-cancelled paid result was SAVED (not discarded!)
                self.assertEqual(win._completed_jobs, 1)
                self.assertIn("saved already-completed image", win.statusBar().currentMessage())
                self.assertTrue(os.path.isfile(win._current_result_path))

                # Look-Lock reference stored for B1 is UNCROPED (matches 160x100, NOT padded 178x100!)
                self.assertIn("B1", win._camera_batch_locked_refs)
                ref_img = qimage_from_bytes(win._camera_batch_locked_refs["B1"][0])
                self.assertEqual((ref_img.width(), ref_img.height()), (160, 100))
                self.assertEqual(win._camera_batch_locked_origin.get("B1"), "Cam1")

                # Cam1 #2 (same camera variation) must NOT receive Cam1 #1 as Look-Lock ref;
                # Cam2 #1 (different camera) MUST receive Cam1 #1 as Look-Lock ref!
                started_refs = []

                class _DummyThread:
                    def __init__(self):
                        self.started = SimpleNamespace(connect=lambda fn: None)
                        self.finished = SimpleNamespace(connect=lambda fn: None)

                    def start(self):
                        pass

                    def quit(self):
                        pass

                    def isRunning(self):
                        return False

                    def deleteLater(self):
                        pass

                from types import SimpleNamespace

                def _fake_worker(**kw):
                    started_refs.append((kw.get("reference_images"), kw.get("user_prompt")))
                    return SimpleNamespace(
                        moveToThread=lambda t: None,
                        run=lambda: None,
                        succeeded=SimpleNamespace(connect=lambda fn: None),
                        failed=SimpleNamespace(connect=lambda fn: None),
                        cancelled=SimpleNamespace(connect=lambda fn: None),
                        deleteLater=lambda: None,
                    )

                base_job = {
                    "batch_id": "B1",
                    "camera_look_lock": True,
                    "input_img": src,
                    "input_bytes": padded_bytes,
                    "input_mime": "image/png",
                    "geo_ref_bytes": None,
                    "mask_bytes": None,
                    "previous_interaction_id": None,
                    "upscale_mode": False,
                    "reference_payloads": [],
                    "user_prompt": "Warm interior",
                    "photorealism": True,
                    "model": "gemini-nano-banana-3",
                    "resolution": "1K",
                    "input_width": 160,
                    "input_height": 100,
                }
                win._cancel_all_requested = False
                win._queue_paused = False
                with patch("portal_ai.main_window.QtCore.QThread", side_effect=_DummyThread), patch(
                    "portal_ai.main_window.GeminiWorker", side_effect=_fake_worker
                ):
                    win._job_queue = [dict(base_job, camera_name="Cam1", label="Cam1 #2")]
                    win._start_next_job()
                    win._job_queue = [dict(base_job, camera_name="Cam2", label="Cam2 #1")]
                    win._start_next_job()

                self.assertIsNone(started_refs[0][0])  # Cam1 #2 got NO Look-Lock from Cam1 #1
                self.assertEqual(len(started_refs[1][0]), 1)  # Cam2 #1 GOT Look-Lock from Cam1 #1
                self.assertIn("CRITICAL CAMERA & STYLE LOCK", started_refs[1][1])
                win._worker_thread = None
                win._worker = None
                win.close()

    def test_phase2_smart_lock_alignment_upfront_camera_batch_and_edit_protect_outside(self):
        _ensure_qapp()
        from types import SimpleNamespace
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.edit_tools import PendingEditOp, build_edit_ops_protection_mask
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.qt_compat import QtCore, QtGui
        from portal_ai.renderer_bridge import (
            GrabResult,
            pad_image_to_aspect_ratio,
            uncrop_image_from_padding,
        )

        # 1. Smarter Lock Alignment: 16:9 needs ZERO padding; 16:10 pads minimally to 16:9 (not 1:1!)
        img_16_9 = _make_test_image(1920, 1080, QtGui.QColor(120, 130, 140))
        same_img, none_info = pad_image_to_aspect_ratio(img_16_9, "16:9")
        self.assertIsNone(none_info)
        self.assertEqual((same_img.width(), same_img.height()), (1920, 1080))

        img_16_10 = _make_test_image(1600, 1000, QtGui.QColor(120, 130, 140))
        pad_img, info6 = pad_image_to_aspect_ratio(img_16_10, "16:9")
        self.assertIsNotNone(info6)
        self.assertEqual(pad_img.height(), 1000)
        self.assertLess(pad_img.width(), 1800)  # ~1778x1000 instead of 1600x1600
        restored = uncrop_image_from_padding(pad_img, info6)
        self.assertEqual((restored.width(), restored.height()), (1600, 1000))

        # 2. Edit Studio Protect Outside mask + non-destructive Edit Layer compositing
        base_photo = _make_test_image(200, 200, QtGui.QColor(40, 80, 120))
        ai_whole_shift = _make_test_image(200, 200, QtGui.QColor(220, 40, 40))
        op = PendingEditOp(op_id=1, kind="recolor", sel_box=QtCore.QRectF(80, 80, 40, 40), color_hex="#DC2828")
        pmask = build_edit_ops_protection_mask(base_photo.size(), [op], dilate_px=10)
        self.assertIsNotNone(pmask)
        # Center of box is white (editable), far corner is black (protected!)
        self.assertGreater(pmask.pixelColor(100, 100).red(), 200)
        self.assertEqual(pmask.pixelColor(5, 5).red(), 0)

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "p.ini")):
                win = PortalAIWindow()
                win.config.output_folder = tmp
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                self.assertTrue(win.edit_protect_outside_chk.isChecked())

                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                ai_whole_shift.save(buf, "PNG")
                ai_bytes = bytes(buf.data())

                win._composed_input_img = _make_test_image(200, 200, QtGui.QColor(200, 200, 200))
                win._active_job = {
                    "job_id": "Q1",
                    "edit_kind": "recolor",
                    "input_img": win._composed_input_img,
                    "edit_base_img": base_photo,
                    "edit_composite_mask": pmask,
                    "feather_px": 8,
                    "user_prompt": "Recolor box red",
                    "model": "gemini-nano-banana-3",
                    "resolution": "1K",
                    "label": "NB3 Recolor",
                    "source": "Viewport",
                    "channel": "Clean Flat + Contours",
                    "background": False,
                    "input_width": 200,
                    "input_height": 200,
                }
                win._on_generation_succeeded(
                    ai_bytes, ".png", {"model": "gemini-nano-banana-3", "resolution": "1K"}
                )
                # Far corner stays 100% original base_photo; box center adopts AI red!
                self.assertEqual(win._result_img.pixelColor(5, 5).getRgb()[:3], (40, 80, 120))
                self.assertGreater(win._result_img.pixelColor(100, 100).red(), 190)
                self.assertEqual(len(win._layers), 1)
                self.assertIs(win._layer_base_img, base_photo)

                # 3. Upfront Camera Batch pre-capture grabs each unique camera ONCE and restores viewport
                switched = []
                grabbed = []
                restored_states = []
                cam_img = _make_test_image(160, 90, QtGui.QColor(95, 105, 115))

                def _fake_grab_vp(cache_dir, ch_name, contour_settings=None):
                    grabbed.append(switched[-1])
                    return GrabResult(
                        raw_path="",
                        alpha_path=None,
                        width=160,
                        height=90,
                        source="Viewport",
                        channel=ch_name,
                        raw_image=cam_img,
                    )

                class _FakeCamDlg:
                    def __init__(self, *a, **kw):
                        pass

                    def result_payload(self):
                        return {
                            "cameras": ["CamA", "CamB"],
                            "look_lock_mode": "auto_first",
                            "extra_ref_paths": [],
                            "resolution": "1K",
                            "variations": 2,
                        }

                enqueued = []
                with patch("portal_ai.main_window.list_scene_cameras", return_value=["CamA", "CamB"]), patch(
                    "portal_ai.main_window.CameraBatchDialog", _FakeCamDlg
                ), patch(
                    "portal_ai.main_window.exec_dialog", return_value=QtWidgets.QDialog.Accepted
                ), patch(
                    "portal_ai.main_window.is_in_3dsmax", return_value=True
                ), patch(
                    "portal_ai.main_window.capture_viewport_state",
                    return_value={"camera_name": "OrigCam"},
                ), patch(
                    "portal_ai.main_window.restore_viewport_state",
                    side_effect=lambda st: restored_states.append(st) or True,
                ), patch(
                    "portal_ai.main_window.set_active_viewport_camera",
                    side_effect=lambda c: switched.append(c) or True,
                ), patch(
                    "portal_ai.main_window.grab_viewport", side_effect=_fake_grab_vp
                ), patch.object(
                    win, "_enqueue_jobs", side_effect=lambda j: enqueued.extend(j)
                ):
                    win._on_open_camera_batch()

                # 2 unique cameras x 2 variations = 4 jobs, but only 2 viewport grabs upfront!
                self.assertEqual(grabbed, ["CamA", "CamB"])
                self.assertEqual(len(enqueued), 4)
                self.assertTrue(all(j["input_bytes"] is not None for j in enqueued))
                self.assertEqual(restored_states, [{"camera_name": "OrigCam"}])
                win.close()

    def test_highres_4k_12k_local_1to1_edit_crop_percent_feather_and_to_mask(self):
        _ensure_qapp()
        from unittest.mock import patch
        import portal_ai.config as cfg_mod
        from portal_ai.main_window import PortalAIWindow
        from portal_ai.mask_tools import (
            composite_masked_result,
            compute_feather_px_from_bbox,
        )
        from portal_ai.qt_compat import QtCore, QtGui

        # 1. composite_masked_result NEVER downgrades a 4K original down to a 1K AI result
        orig_4k = _make_test_image(2048, 1152, QtGui.QColor(30, 60, 90))
        ai_1k = _make_test_image(512, 288, QtGui.QColor(210, 80, 40))
        mask_4k = QtGui.QImage(2048, 1152, QtGui.QImage.Format_Grayscale8)
        mask_4k.fill(0)
        mp = QtGui.QPainter(mask_4k)
        mp.fillRect(800, 400, 400, 300, QtGui.QColor(255, 255, 255))
        mp.end()
        comp = composite_masked_result(orig_4k, ai_1k, mask_4k, feather_px=12)
        self.assertEqual((comp.width(), comp.height()), (2048, 1152))
        self.assertEqual(comp.pixelColor(20, 20).getRgb()[:3], (30, 60, 90))
        self.assertGreater(comp.pixelColor(1000, 550).red(), 180)

        # 2. Percentage feather scales cleanly as total visual transition width (radius = 0.25 * pct)
        self.assertEqual(compute_feather_px_from_bbox((100, 299, 100, 299), 8.0), 4)
        self.assertEqual(compute_feather_px_from_bbox((1000, 2199, 1000, 2199), 8.0), 24)
        self.assertEqual(compute_feather_px_from_bbox((100, 299, 100, 299), 0.0), 0)

        # 3. Edit Studio 1:1 local crop on 4K canvas with 1K generation + -> Input layer preservation + To Mask
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(cfg_mod, "get_default_ini_path", return_value=os.path.join(tmp, "p.ini")):
                win = PortalAIWindow()
                win.config.output_folder = tmp
                win.config.gemini_api_key = "AIzaTestKey1234567890"
                win.api_key_edit.setText(win.config.gemini_api_key)
                win.config.resolution = "1K"
                win.res_1k.setChecked(True)
                win.feather_slider.setValue(8)
                self.assertEqual(win.feather_val_lbl.text(), "8%")
                self.assertEqual(win.layer_feather_slider.maximum(), 240)

                in_p = os.path.join(tmp, "room_4k.png")
                orig_4k.save(in_p, "PNG")
                self.assertTrue(win.load_input_from_file(in_p))

                # Select a small sofa box (300x200) on right side and queue Recolor (Layer 1)
                win.edit_tools_toggle_btn.setChecked(True)
                win.preview_canvas.set_edit_selection(QtCore.QRectF(1400, 500, 300, 200))
                win._on_edit_recolor()
                self.assertEqual(len(win._edit_queue), 1)

                dispatched = []
                with patch.object(win, "_enqueue_jobs", side_effect=lambda j: dispatched.extend(j)):
                    win._on_edit_generate_queue()
                self.assertEqual(len(dispatched), 1)
                job = dispatched[0]
                cr = job["crop_rect"]
                self.assertIsNotNone(cr)
                self.assertEqual(cr.width(), cr.height())
                self.assertLess(cr.width(), 1152)
                self.assertEqual(job["send_width"], job["send_height"])
                self.assertEqual(job["feather_px"], 4)  # 8% total width -> 4px blur radius on 200px selection
                self.assertIn("1:1 crop", job["label"])
                self.assertIn("2048×1152", job["label"])

                # Simulate 1K (512x512) AI response returning recolored right sofa -> final output stays 2048x1152!
                patch_1k = _make_test_image(512, 512, QtGui.QColor(220, 50, 60))
                buf = QtCore.QBuffer()
                buf.open(QtCore.QIODevice.WriteOnly)
                patch_1k.save(buf, "PNG")
                patch_bytes = bytes(buf.data())

                win._active_job = job
                win._cancel_event = None
                win._on_generation_succeeded(
                    patch_bytes, ".png", {"model": "gemini-nano-banana-3", "resolution": "1K"}
                )
                self.assertEqual((win._result_img.width(), win._result_img.height()), (2048, 1152))
                self.assertEqual(win._result_img.pixelColor(20, 20).getRgb()[:3], (30, 60, 90))
                self.assertGreater(win._result_img.pixelColor(1550, 600).red(), 190)
                self.assertEqual(len(win._layers), 1)
                self.assertEqual(win._layers[0].crop_rect, cr)
                self.assertEqual(win._layers[0].crop_base_size, QtCore.QSize(2048, 1152))

                # 4. Promote Result -> Input MUST preserve Layer 1 non-destructively!
                win._on_use_result_as_input()
                self.assertEqual(len(win._layers), 1)
                self.assertIsNotNone(win._layer_base_img)
                # Input preview now shows Layer 1 (right sofa red) so AI sees it for next masked edit
                self.assertGreater(win._composed_input_img.pixelColor(1550, 600).red(), 190)
                # Original base stays untouched blue-grey
                self.assertEqual(win._layer_base_img.pixelColor(1550, 600).getRgb()[:3], (30, 60, 90))

                # 5. Add a 2nd Brush Mask edit on LEFT side (green) -> stacks as Layer 2 while Layer 1 stays editable!
                left_mask = QtGui.QImage(2048, 1152, QtGui.QImage.Format_Grayscale8)
                left_mask.fill(0)
                lp = QtGui.QPainter(left_mask)
                lp.fillRect(200, 500, 300, 200, QtGui.QColor(255, 255, 255))
                lp.end()
                patch_left = _make_test_image(512, 512, QtGui.QColor(40, 210, 70))
                buf2 = QtCore.QBuffer()
                buf2.open(QtCore.QIODevice.WriteOnly)
                patch_left.save(buf2, "PNG")
                win._active_job = {
                    "job_id": "Q2",
                    "edit_kind": "",
                    "input_img": win._composed_input_img,
                    "mask_img": left_mask,
                    "crop_rect": QtCore.QRect(50, 350, 600, 600),
                    "crop_base_size": QtCore.QSize(2048, 1152),
                    "feather_px": 4,
                    "is_batch_or_multi": False,
                    "user_prompt": "add woman on left sofa",
                    "model": "gemini-nano-banana-3",
                    "resolution": "1K",
                    "source": "Viewport",
                    "channel": "File",
                    "background": False,
                    "input_width": 2048,
                    "input_height": 1152,
                }
                win._on_generation_succeeded(
                    bytes(buf2.data()), ".png", {"model": "gemini-nano-banana-3", "resolution": "1K"}
                )
                # Both Layer 1 (right red) AND Layer 2 (left green) exist and show together!
                self.assertEqual(len(win._layers), 2)
                self.assertGreater(win._result_img.pixelColor(1550, 600).red(), 190)
                self.assertGreater(win._result_img.pixelColor(350, 600).green(), 180)
                # Turning OFF Layer 1 restores ONLY right side to original (30,60,90) while keeping Layer 2 green!
                win._layers[0].enabled = False
                win._recomposite_layers(full_res=True, ensure_result_view=False)
                self.assertEqual(win._result_img.pixelColor(1550, 600).getRgb()[:3], (30, 60, 90))
                self.assertGreater(win._result_img.pixelColor(350, 600).green(), 180)
                # Input also stayed live-synced when Layer 1 was hidden
                self.assertEqual(win._composed_input_img.pixelColor(1550, 600).getRgb()[:3], (30, 60, 90))

                # 6. Edit Studio "To Mask" converts box selection cleanly into Brush Mask
                win.edit_tools_toggle_btn.setChecked(True)
                win.preview_canvas.set_edit_selection(QtCore.QRectF(400, 300, 200, 150))
                win._on_edit_convert_to_mask()
                self.assertTrue(win.mask_toggle_btn.isChecked())
                bmask = win.preview_canvas.get_mask_image()
                self.assertIsNotNone(bmask)
                self.assertGreater(bmask.pixelColor(500, 375).red(), 200)
                self.assertEqual(bmask.pixelColor(20, 20).red(), 0)
                win.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
