"""Compact non-modal dialog for tuning Clean Flat + Contours and Viewport Capture settings."""

from __future__ import annotations

from typing import Optional

from .dpi import dp, fit_dialog_to_screen, scale_qss
from .qt_compat import Qt, QtGui, QtWidgets, Signal, Slot
from .renderer_bridge import ContourSettings


class ContourSettingsDialog(QtWidgets.QDialog):
    """Non-modal settings popover for viewport contour extraction and capture options."""

    settings_changed = Signal(object)
    regrab_requested = Signal()

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        initial: Optional[ContourSettings] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Contour & Viewport Settings")
        self.setModal(False)
        fit_dialog_to_screen(self, 335, 360, 320, 0)

        self._loading = False
        self._color_hex = "#202026"

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # --- Section 1: Contour Lines (live preview) ---
        lines_hdr = QtWidgets.QLabel("CONTOUR LINES (LIVE PREVIEW)")
        lines_hdr.setObjectName("MutedLabel")
        root.addWidget(lines_hdr)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)

        # Strength (0..100 -> 0.00..1.00)
        grid.addWidget(QtWidgets.QLabel("Strength"), 0, 0)
        self.strength_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.strength_slider.setRange(0, 100)
        self.strength_val_lbl = QtWidgets.QLabel("72%")
        self.strength_val_lbl.setFixedWidth(dp(36))
        self.strength_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(self.strength_slider, 0, 1)
        grid.addWidget(self.strength_val_lbl, 0, 2)

        # Threshold (1..40)
        grid.addWidget(QtWidgets.QLabel("Threshold"), 1, 0)
        self.threshold_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.threshold_slider.setRange(1, 40)
        self.threshold_val_lbl = QtWidgets.QLabel("8")
        self.threshold_val_lbl.setFixedWidth(dp(36))
        self.threshold_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(self.threshold_slider, 1, 1)
        grid.addWidget(self.threshold_val_lbl, 1, 2)

        # Softness / Contrast (5..60)
        grid.addWidget(QtWidgets.QLabel("Softness"), 2, 0)
        self.contrast_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.contrast_slider.setRange(5, 60)
        self.contrast_val_lbl = QtWidgets.QLabel("26")
        self.contrast_val_lbl.setFixedWidth(dp(36))
        self.contrast_val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(self.contrast_slider, 2, 1)
        grid.addWidget(self.contrast_val_lbl, 2, 2)

        # Thickness (1px / 2px)
        grid.addWidget(QtWidgets.QLabel("Thickness"), 3, 0)
        thick_row = QtWidgets.QHBoxLayout()
        thick_row.setSpacing(6)
        self.thick_1_btn = QtWidgets.QPushButton("1 px")
        self.thick_1_btn.setObjectName("AccentToggle")
        self.thick_1_btn.setCheckable(True)
        self.thick_2_btn = QtWidgets.QPushButton("2 px")
        self.thick_2_btn.setObjectName("AccentToggle")
        self.thick_2_btn.setCheckable(True)
        thick_row.addWidget(self.thick_1_btn, 1)
        thick_row.addWidget(self.thick_2_btn, 1)
        grid.addLayout(thick_row, 3, 1, 1, 2)

        # Color swatch
        grid.addWidget(QtWidgets.QLabel("Color"), 4, 0)
        self.color_btn = QtWidgets.QPushButton("#202026")
        self.color_btn.setCursor(Qt.PointingHandCursor)
        self.color_btn.setMinimumHeight(dp(24))
        grid.addWidget(self.color_btn, 4, 1, 1, 2)

        root.addLayout(grid)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        sep.setFrameShadow(QtWidgets.QFrame.Sunken)
        root.addWidget(sep)

        # --- Section 2: Viewport Capture (next Grab) ---
        cap_hdr = QtWidgets.QLabel("VIEWPORT CAPTURE (APPLIED ON GRAB)")
        cap_hdr.setObjectName("MutedLabel")
        root.addWidget(cap_hdr)

        self.keep_splines_chk = QtWidgets.QCheckBox("Keep Splines / Shapes")
        self.keep_splines_chk.setToolTip(
            "Include 2D/3D splines and shape objects (railings, cables, CAD lines) in viewport grabs."
        )
        self.viewport_ao_chk = QtWidgets.QCheckBox("Viewport Ambient Occlusion")
        self.viewport_ao_chk.setToolTip(
            "Enable subtle Nitrous contact AO on the Flat Color pass (contours remain clean)."
        )
        self.silhouettes_only_chk = QtWidgets.QCheckBox(
            "Silhouettes Only (no internal creases)"
        )
        self.silhouettes_only_chk.setToolTip(
            "Capture unlit flat object-IDs so only object outlines are drawn, omitting internal face creases."
        )
        root.addWidget(self.keep_splines_chk)
        root.addWidget(self.viewport_ao_chk)
        root.addWidget(self.silhouettes_only_chk)

        self.hint_lbl = QtWidgets.QLabel(
            "Grab from Viewport to preview contour line changes live."
        )
        self.hint_lbl.setObjectName("MutedLabel")
        self.hint_lbl.setWordWrap(True)
        root.addWidget(self.hint_lbl)

        root.addStretch(1)

        # --- Footer buttons ---
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(6)
        self.reset_btn = QtWidgets.QPushButton("Reset Defaults")
        self.regrab_btn = QtWidgets.QPushButton("Re-grab")
        self.regrab_btn.setObjectName("AccentToggle")
        self.close_btn = QtWidgets.QPushButton("Close")
        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.regrab_btn)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

        # Signals
        self.strength_slider.valueChanged.connect(self._on_control_changed)
        self.threshold_slider.valueChanged.connect(self._on_control_changed)
        self.contrast_slider.valueChanged.connect(self._on_control_changed)
        self.thick_1_btn.clicked.connect(lambda: self._select_thickness(1))
        self.thick_2_btn.clicked.connect(lambda: self._select_thickness(2))
        self.color_btn.clicked.connect(self._on_pick_color)
        self.keep_splines_chk.toggled.connect(self._on_control_changed)
        self.viewport_ao_chk.toggled.connect(self._on_control_changed)
        self.silhouettes_only_chk.toggled.connect(self._on_control_changed)
        self.reset_btn.clicked.connect(self._on_reset_defaults)
        self.regrab_btn.clicked.connect(self.regrab_requested.emit)
        self.close_btn.clicked.connect(self.close)

        self.set_settings(initial or ContourSettings(), emit_signal=False)

    def _update_color_button(self) -> None:
        col = QtGui.QColor(self._color_hex)
        if not col.isValid():
            col = QtGui.QColor("#202026")
            self._color_hex = "#202026"
        lum = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
        fg = "#111111" if lum > 140 else "#F0F0F0"
        self.color_btn.setText(self._color_hex.upper())
        self.color_btn.setStyleSheet(
            scale_qss(
                f"QPushButton {{ background-color: {self._color_hex}; color: {fg}; "
                f"border: 1px solid #4A4A52; border-radius: 4px; font-weight: 600; }}"
            )
        )

    def _update_value_labels(self) -> None:
        self.strength_val_lbl.setText(f"{self.strength_slider.value()}%")
        self.threshold_val_lbl.setText(str(self.threshold_slider.value()))
        self.contrast_val_lbl.setText(str(self.contrast_slider.value()))

    def _select_thickness(self, px: int) -> None:
        self.thick_1_btn.setChecked(px <= 1)
        self.thick_2_btn.setChecked(px >= 2)
        if not self._loading:
            self._emit_settings()

    @Slot()
    def _on_pick_color(self) -> None:
        chosen = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self._color_hex), self, "Select Contour Line Color"
        )
        if chosen.isValid():
            self._color_hex = chosen.name().upper()
            self._update_color_button()
            if not self._loading:
                self._emit_settings()

    @Slot()
    def _on_control_changed(self) -> None:
        self._update_value_labels()
        if not self._loading:
            self._emit_settings()

    @Slot()
    def _on_reset_defaults(self) -> None:
        self.set_settings(ContourSettings(), emit_signal=True)

    def _emit_settings(self) -> None:
        self.settings_changed.emit(self.current_settings())

    def current_settings(self) -> ContourSettings:
        return ContourSettings(
            strength=round(self.strength_slider.value() / 100.0, 2),
            threshold=float(self.threshold_slider.value()),
            contrast=float(self.contrast_slider.value()),
            thickness=2 if self.thick_2_btn.isChecked() else 1,
            color_hex=self._color_hex.upper(),
            keep_splines=self.keep_splines_chk.isChecked(),
            viewport_ao=self.viewport_ao_chk.isChecked(),
            silhouettes_only=self.silhouettes_only_chk.isChecked(),
        )

    def set_settings(self, cs: ContourSettings, emit_signal: bool = False) -> None:
        self._loading = True
        try:
            self.strength_slider.setValue(max(0, min(100, int(round(cs.strength * 100)))))
            self.threshold_slider.setValue(max(1, min(40, int(round(cs.threshold)))))
            self.contrast_slider.setValue(max(5, min(60, int(round(cs.contrast)))))
            self.thick_1_btn.setChecked(int(cs.thickness) <= 1)
            self.thick_2_btn.setChecked(int(cs.thickness) >= 2)
            col = QtGui.QColor(cs.color_hex or "#202026")
            self._color_hex = col.name().upper() if col.isValid() else "#202026"
            self._update_color_button()
            self.keep_splines_chk.setChecked(bool(cs.keep_splines))
            self.viewport_ao_chk.setChecked(bool(cs.viewport_ao))
            self.silhouettes_only_chk.setChecked(bool(cs.silhouettes_only))
            self._update_value_labels()
        finally:
            self._loading = False
        if emit_signal:
            self._emit_settings()

    def set_live_preview_available(self, available: bool) -> None:
        if available:
            self.hint_lbl.setText(
                "Live preview active — slider changes update Input immediately."
            )
        else:
            self.hint_lbl.setText(
                "Grab from Viewport to preview contour line changes live."
            )

    def set_regrab_enabled(self, enabled: bool) -> None:
        self.regrab_btn.setEnabled(bool(enabled))
