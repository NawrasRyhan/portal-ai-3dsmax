"""Tabbed Settings dialog for Portal AI preferences, notifications, capture, and storage."""

from __future__ import annotations

from typing import Optional

from .config import PortalAIConfig, models_for_provider
from .dpi import detected_auto_scale, dp, fit_dialog_to_screen, scale_qss
from .qt_compat import Qt, QtCore, QtGui, QtWidgets, Signal, Slot
from .styles import get_dark_stylesheet
from .updater import GITHUB_RELEASES_URL


class SettingsDialog(QtWidgets.QDialog):
    """Centralized Settings dialog keeping optional preferences out of the main UI."""

    settings_changed = Signal()
    open_contour_settings_requested = Signal()
    clear_temp_cache_requested = Signal()
    reset_session_spend_requested = Signal()
    reset_lifetime_spend_requested = Signal()
    check_updates_requested = Signal()

    def __init__(
        self,
        config: PortalAIConfig,
        *,
        cache_size_bytes: int = 0,
        session_spend_usd: float = 0.0,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._cache_size_bytes = max(0, int(cache_size_bytes))
        self._session_spend_usd = max(0.0, float(session_spend_usd))

        self.setWindowTitle("Portal AI — Settings")
        self.setStyleSheet(get_dark_stylesheet())
        self._build_ui()
        self._load_from_config()
        fit_dialog_to_screen(self, 520, 500, min_w=480, min_h=420)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        self.tabs = QtWidgets.QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- Tab 1: General & Workflow ----
        gen_tab = QtWidgets.QWidget()
        gen_lay = QtWidgets.QVBoxLayout(gen_tab)
        gen_lay.setContentsMargins(12, 12, 12, 12)
        gen_lay.setSpacing(10)

        self.auto_grab_cb = QtWidgets.QCheckBox("Auto-Grab before Generate")
        self.auto_grab_cb.setToolTip(
            "Automatically capture the latest 3ds Max Viewport/VFB frame when clicking Generate AI"
        )
        self.auto_grab_cb.toggled.connect(self._on_auto_grab_toggled)
        gen_lay.addWidget(self.auto_grab_cb)

        self.auto_grab_vp_only_cb = QtWidgets.QCheckBox(
            "Viewport only (skip V-Ray / Corona VFB auto-grab)"
        )
        self.auto_grab_vp_only_cb.setStyleSheet(scale_qss("margin-left: 20px;"))
        gen_lay.addWidget(self.auto_grab_vp_only_cb)

        self.cam_auto_grab_cb = QtWidgets.QCheckBox(
            "Auto-Grab when switching 3ds Max Camera"
        )
        gen_lay.addWidget(self.cam_auto_grab_cb)

        self.confirm_layers_cb = QtWidgets.QCheckBox(
            "Confirm before discarding unsaved Edit Layers"
        )
        gen_lay.addWidget(self.confirm_layers_cb)

        # Save Size group
        save_box = QtWidgets.QFrame()
        save_box.setObjectName("SectionCard")
        sb_lay = QtWidgets.QVBoxLayout(save_box)
        sb_lay.setContentsMargins(10, 8, 10, 8)
        sb_lay.setSpacing(6)
        sb_hdr = QtWidgets.QLabel("Saved Output Size")
        sb_hdr.setStyleSheet("font-weight: 600;")
        sb_lay.addWidget(sb_hdr)

        self.save_size_combo = QtWidgets.QComboBox()
        self.save_size_combo.addItem("Full AI resolution (2K / 4K / 8K)", "original")
        self.save_size_combo.addItem("Match 3ds Max grab size (for 1:1 compositing)", "render_size")
        sb_lay.addWidget(self.save_size_combo)

        sb_note = QtWidgets.QLabel(
            "Full AI resolution saves the raw 2K/4K/8K output. Match 3ds Max grab size scales "
            "the saved image back to your exact 3ds Max viewport/VFB dimensions."
        )
        sb_note.setObjectName("MutedLabel")
        sb_note.setWordWrap(True)
        sb_lay.addWidget(sb_note)
        gen_lay.addWidget(save_box)

        # Startup Model & Resolution
        def_row = QtWidgets.QFormLayout()
        def_row.setSpacing(8)
        self.default_model_combo = QtWidgets.QComboBox()
        for mid, mlabel in models_for_provider(self._config.provider):
            self.default_model_combo.addItem(mlabel, mid)
        def_row.addRow("Default Model:", self.default_model_combo)

        self.default_res_combo = QtWidgets.QComboBox()
        for r in ("1K", "2K", "4K", "8K"):
            self.default_res_combo.addItem(r, r)
        def_row.addRow("Default Resolution:", self.default_res_combo)

        self.ui_scale_combo = QtWidgets.QComboBox()
        auto_pct = int(round(detected_auto_scale() * 100))
        self.ui_scale_combo.addItem(f"Auto ({auto_pct}% detected)", "auto")
        self.ui_scale_combo.addItem("50% (Extra Compact)", "0.5")
        self.ui_scale_combo.addItem("75% (Compact)", "0.75")
        self.ui_scale_combo.addItem("100% (Default)", "1.0")
        self.ui_scale_combo.addItem("125%", "1.25")
        self.ui_scale_combo.addItem("150%", "1.5")
        self.ui_scale_combo.addItem("175%", "1.75")
        self.ui_scale_combo.addItem("200% (Large)", "2.0")
        self.ui_scale_combo.setToolTip(
            "Adjust Portal AI interface scaling on high-DPI / 4K monitors (reopen Portal AI to apply full layout)"
        )
        def_row.addRow("UI Scale:", self.ui_scale_combo)
        gen_lay.addLayout(def_row)

        # Updates section
        upd_row = QtWidgets.QHBoxLayout()
        upd_row.setSpacing(dp(6))
        self.check_updates_cb = QtWidgets.QCheckBox("Check GitHub for updates on startup")
        self.check_updates_cb.setToolTip(
            "Automatically check GitHub Releases for newer Portal AI versions (max once per 12h)"
        )
        upd_row.addWidget(self.check_updates_cb, 1)
        self.check_now_btn = QtWidgets.QPushButton("Check Now")
        self.check_now_btn.setObjectName("CompactBtn")
        self.check_now_btn.setToolTip("Check GitHub Releases right now")
        self.check_now_btn.clicked.connect(self._on_check_updates_now)
        self.view_releases_btn = QtWidgets.QPushButton("GitHub Releases")
        self.view_releases_btn.setObjectName("CompactBtn")
        self.view_releases_btn.setToolTip(GITHUB_RELEASES_URL)
        self.view_releases_btn.clicked.connect(
            lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(GITHUB_RELEASES_URL))
        )
        upd_row.addWidget(self.check_now_btn)
        upd_row.addWidget(self.view_releases_btn)
        gen_lay.addLayout(upd_row)

        gen_lay.addStretch(1)
        self.tabs.addTab(gen_tab, "General")

        # ---- Tab 2: Notifications ----
        notif_tab = QtWidgets.QWidget()
        notif_lay = QtWidgets.QVBoxLayout(notif_tab)
        notif_lay.setContentsMargins(12, 12, 12, 12)
        notif_lay.setSpacing(10)

        self.elapsed_timer_cb = QtWidgets.QCheckBox(
            "Show live elapsed timer while generating (e.g. Generating 4K · 18s)"
        )
        notif_lay.addWidget(self.elapsed_timer_cb)

        self.notify_sound_cb = QtWidgets.QCheckBox(
            "Play subtle completion sound when generation finishes"
        )
        notif_lay.addWidget(self.notify_sound_cb)

        self.notify_flash_cb = QtWidgets.QCheckBox(
            "Flash Windows taskbar when finished in the background"
        )
        notif_lay.addWidget(self.notify_flash_cb)

        self.notify_batch_each_cb = QtWidgets.QCheckBox(
            "Notify on every Batch image (off = notify once when batch completes)"
        )
        notif_lay.addWidget(self.notify_batch_each_cb)
        notif_lay.addStretch(1)
        self.tabs.addTab(notif_tab, "Notifications")

        # ---- Tab 3: Capture & Contours ----
        cap_tab = QtWidgets.QWidget()
        cap_lay = QtWidgets.QVBoxLayout(cap_tab)
        cap_lay.setContentsMargins(12, 12, 12, 12)
        cap_lay.setSpacing(10)

        cap_card = QtWidgets.QFrame()
        cap_card.setObjectName("SectionCard")
        cc_lay = QtWidgets.QVBoxLayout(cap_card)
        cc_lay.setContentsMargins(10, 10, 10, 10)
        cc_lay.setSpacing(8)
        cc_title = QtWidgets.QLabel("Viewport Contour & Capture Defaults")
        cc_title.setStyleSheet("font-weight: 600;")
        cc_lay.addWidget(cc_title)

        self.contour_summary_label = QtWidgets.QLabel("")
        self.contour_summary_label.setObjectName("MutedLabel")
        self.contour_summary_label.setWordWrap(True)
        cc_lay.addWidget(self.contour_summary_label)

        self.open_contour_btn = QtWidgets.QPushButton("Open Live Contour & Viewport Settings...")
        self.open_contour_btn.clicked.connect(self.open_contour_settings_requested.emit)
        cc_lay.addWidget(self.open_contour_btn)
        cap_lay.addWidget(cap_card)
        cap_lay.addStretch(1)
        self.tabs.addTab(cap_tab, "Capture")

        # ---- Tab 4: Storage & Cost ----
        stor_tab = QtWidgets.QWidget()
        stor_lay = QtWidgets.QVBoxLayout(stor_tab)
        stor_lay.setContentsMargins(12, 12, 12, 12)
        stor_lay.setSpacing(10)

        ret_form = QtWidgets.QFormLayout()
        ret_form.setSpacing(8)
        self.cache_retention_combo = QtWidgets.QComboBox()
        self.cache_retention_combo.addItem("Keep All (Unlimited)", 0)
        self.cache_retention_combo.addItem("Keep Last 30 Inputs", 30)
        self.cache_retention_combo.addItem("Keep Last 100 Inputs", 100)
        self.cache_retention_combo.addItem("Keep Last 250 Inputs", 250)
        ret_form.addRow("Cached Input Retention:", self.cache_retention_combo)
        stor_lay.addLayout(ret_form)

        cache_row = QtWidgets.QHBoxLayout()
        self.cache_size_label = QtWidgets.QLabel("")
        self.cache_size_label.setObjectName("MutedLabel")
        cache_row.addWidget(self.cache_size_label, 1)
        self.clear_cache_btn = QtWidgets.QPushButton("Clear Temp Cache")
        self.clear_cache_btn.clicked.connect(self._on_clear_cache_clicked)
        cache_row.addWidget(self.clear_cache_btn)
        stor_lay.addLayout(cache_row)

        cost_card = QtWidgets.QFrame()
        cost_card.setObjectName("SectionCard")
        cost_lay = QtWidgets.QVBoxLayout(cost_card)
        cost_lay.setContentsMargins(10, 8, 10, 8)
        cost_lay.setSpacing(8)
        self.show_cost_cb = QtWidgets.QCheckBox("Show Cost Estimate under Generate button")
        cost_lay.addWidget(self.show_cost_cb)

        self.spend_summary_label = QtWidgets.QLabel("")
        self.spend_summary_label.setObjectName("MutedLabel")
        cost_lay.addWidget(self.spend_summary_label)

        spend_btns = QtWidgets.QHBoxLayout()
        self.reset_session_btn = QtWidgets.QPushButton("Reset Session Spend")
        self.reset_session_btn.clicked.connect(self._on_reset_session)
        self.reset_lifetime_btn = QtWidgets.QPushButton("Reset Lifetime Spend")
        self.reset_lifetime_btn.clicked.connect(self._on_reset_lifetime)
        spend_btns.addWidget(self.reset_session_btn)
        spend_btns.addWidget(self.reset_lifetime_btn)
        cost_lay.addLayout(spend_btns)
        stor_lay.addWidget(cost_card)
        stor_lay.addStretch(1)
        self.tabs.addTab(stor_tab, "Storage && Cost")

        # ---- Footer buttons ----
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QtWidgets.QPushButton("Save Settings")
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.clicked.connect(self._on_save_clicked)
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.save_btn)
        root.addLayout(foot)

    def _load_from_config(self) -> None:
        c = self._config
        self.auto_grab_cb.setChecked(bool(c.auto_grab_on_generate))
        self.auto_grab_vp_only_cb.setChecked(bool(c.auto_grab_viewport_only))
        self.auto_grab_vp_only_cb.setEnabled(bool(c.auto_grab_on_generate))
        self.cam_auto_grab_cb.setChecked(bool(c.camera_switch_auto_grab))
        self.confirm_layers_cb.setChecked(bool(c.confirm_discard_layers))

        idx_sz = self.save_size_combo.findData(c.save_size_mode)
        self.save_size_combo.setCurrentIndex(idx_sz if idx_sz >= 0 else 0)

        idx_m = self.default_model_combo.findData(c.model)
        self.default_model_combo.setCurrentIndex(idx_m if idx_m >= 0 else 0)

        idx_r = self.default_res_combo.findData(c.resolution)
        self.default_res_combo.setCurrentIndex(idx_r if idx_r >= 0 else 1)

        idx_sc = self.ui_scale_combo.findData(str(c.ui_scale or "auto"))
        self.ui_scale_combo.setCurrentIndex(idx_sc if idx_sc >= 0 else 0)
        self.check_updates_cb.setChecked(bool(c.check_updates_on_startup))

        self.elapsed_timer_cb.setChecked(bool(c.show_elapsed_timer))
        self.notify_sound_cb.setChecked(bool(c.notify_sound))
        self.notify_flash_cb.setChecked(bool(c.notify_taskbar_flash))
        self.notify_batch_each_cb.setChecked(bool(c.notify_every_batch_item))

        self.contour_summary_label.setText(
            f"Strength: {int(round(c.contour_strength * 100))}% · "
            f"Thickness: {c.contour_thickness}px · Color: {c.contour_color} · "
            f"AO: {'ON' if c.contour_viewport_ao else 'OFF'} · "
            f"Silhouettes Only: {'ON' if c.contour_silhouettes_only else 'OFF'}"
        )

        idx_ret = self.cache_retention_combo.findData(int(c.max_cached_inputs))
        self.cache_retention_combo.setCurrentIndex(idx_ret if idx_ret >= 0 else 0)

        mb = self._cache_size_bytes / (1024.0 * 1024.0)
        self.cache_size_label.setText(f"Current folder cache: {mb:.1f} MB")

        self.show_cost_cb.setChecked(bool(c.show_cost_label))
        self._refresh_spend_label()

    def _refresh_spend_label(self) -> None:
        self.spend_summary_label.setText(
            f"Session: ${self._session_spend_usd:.2f} · Lifetime: ${self._config.total_spend_usd:.2f}"
        )

    @Slot(bool)
    def _on_auto_grab_toggled(self, checked: bool) -> None:
        self.auto_grab_vp_only_cb.setEnabled(bool(checked))

    @Slot()
    def _on_clear_cache_clicked(self) -> None:
        self.clear_temp_cache_requested.emit()
        self.cache_size_label.setText("Temp cache cleared.")

    @Slot()
    def _on_reset_session(self) -> None:
        self._session_spend_usd = 0.0
        self.reset_session_spend_requested.emit()
        self._refresh_spend_label()

    @Slot()
    def _on_reset_lifetime(self) -> None:
        self._config.total_spend_usd = 0.0
        self.reset_lifetime_spend_requested.emit()
        self._refresh_spend_label()

    @Slot()
    def _on_check_updates_now(self) -> None:
        self.check_updates_requested.emit()

    def apply_to_config(self) -> None:
        c = self._config
        c.auto_grab_on_generate = self.auto_grab_cb.isChecked()
        c.auto_grab_viewport_only = self.auto_grab_vp_only_cb.isChecked()
        c.camera_switch_auto_grab = self.cam_auto_grab_cb.isChecked()
        c.confirm_discard_layers = self.confirm_layers_cb.isChecked()
        c.save_size_mode = str(self.save_size_combo.currentData() or "render_size")
        c.model = str(self.default_model_combo.currentData() or c.model)
        c.resolution = str(self.default_res_combo.currentData() or c.resolution)
        c.show_elapsed_timer = self.elapsed_timer_cb.isChecked()
        c.notify_sound = self.notify_sound_cb.isChecked()
        c.notify_taskbar_flash = self.notify_flash_cb.isChecked()
        c.notify_every_batch_item = self.notify_batch_each_cb.isChecked()
        c.max_cached_inputs = int(self.cache_retention_combo.currentData() or 0)
        c.show_cost_label = self.show_cost_cb.isChecked()
        c.ui_scale = str(self.ui_scale_combo.currentData() or "auto")
        c.check_updates_on_startup = self.check_updates_cb.isChecked()
        c.save()

    @Slot()
    def _on_save_clicked(self) -> None:
        self.apply_to_config()
        self.settings_changed.emit()
        self.accept()
