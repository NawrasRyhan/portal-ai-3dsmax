"""Multi-Camera Batch dialog with Look-Lock reference selection for 3ds Max scenes."""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

from .dpi import dp, fit_dialog_to_screen
from .gemini_client import estimate_cost_usd
from .history import HistoryEntry
from .qt_compat import Qt, QtCore, QtGui, QtWidgets, Slot
from .styles import get_dark_stylesheet


class CameraBatchDialog(QtWidgets.QDialog):
    """Select multiple 3ds Max scene cameras and lock the visual style across all shots."""

    def __init__(
        self,
        cameras: List[str],
        history_entries: List[HistoryEntry],
        *,
        current_model: str,
        current_resolution: str = "2K",
        existing_ref_count: int = 0,
        refresh_cameras_fn: Optional[Callable[[], List[str]]] = None,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cameras = list(cameras)
        self._history_entries = list(history_entries)
        self._current_model = current_model
        self._current_resolution = current_resolution if current_resolution in ("1K", "2K", "4K", "8K") else "2K"
        self._existing_ref_count = max(0, int(existing_ref_count))
        self._refresh_cameras_fn = refresh_cameras_fn
        self._extra_disk_refs: List[str] = []

        self.setWindowTitle("Batch Render 3ds Max Cameras")
        fit_dialog_to_screen(self, 520, 560, 520, 560)
        self.setStyleSheet(get_dark_stylesheet())
        self._build_ui()
        self._populate_cameras(self._cameras)
        self._populate_history_refs()
        self._update_summary()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        # ---- Section 1: Scene Cameras ----
        cam_hdr = QtWidgets.QHBoxLayout()
        cam_title = QtWidgets.QLabel("1. Select 3ds Max Cameras to Render")
        cam_title.setStyleSheet("font-weight: 600;")
        cam_hdr.addWidget(cam_title, 1)

        sel_all_btn = QtWidgets.QPushButton("All")
        sel_all_btn.setObjectName("GhostBtn")
        sel_all_btn.clicked.connect(lambda: self._set_all_cameras(True))
        sel_none_btn = QtWidgets.QPushButton("None")
        sel_none_btn.setObjectName("GhostBtn")
        sel_none_btn.clicked.connect(lambda: self._set_all_cameras(False))
        refresh_btn = QtWidgets.QPushButton("↻ Refresh")
        refresh_btn.setObjectName("GhostBtn")
        refresh_btn.clicked.connect(self._on_refresh_cameras)
        cam_hdr.addWidget(sel_all_btn)
        cam_hdr.addWidget(sel_none_btn)
        cam_hdr.addWidget(refresh_btn)
        root.addLayout(cam_hdr)

        self.camera_list = QtWidgets.QListWidget()
        self.camera_list.setMaximumHeight(dp(165))
        self.camera_list.itemChanged.connect(self._update_summary)
        root.addWidget(self.camera_list)

        # ---- Section 2: Look-Lock Reference Mode ----
        lock_card = QtWidgets.QFrame()
        lock_card.setObjectName("SectionCard")
        ll = QtWidgets.QVBoxLayout(lock_card)
        ll.setContentsMargins(10, 8, 10, 8)
        ll.setSpacing(6)

        lock_title = QtWidgets.QLabel("2. Look-Lock Reference (Consistent Style Across All Shots)")
        lock_title.setStyleSheet("font-weight: 600;")
        ll.addWidget(lock_title)

        self.mode_auto_first_rb = QtWidgets.QRadioButton(
            "Auto-Lock from First Camera's Result (render Cam #1, then lock look for Cam #2..N)"
        )
        self.mode_selected_refs_rb = QtWidgets.QRadioButton(
            "Lock using Selected Generated / Image Reference(s) below"
        )
        self.mode_current_refs_rb = QtWidgets.QRadioButton(
            f"Use Current References Panel only ({self._existing_ref_count} loaded)"
        )
        self.mode_auto_first_rb.setChecked(True)
        for rb in (self.mode_auto_first_rb, self.mode_selected_refs_rb, self.mode_current_refs_rb):
            rb.toggled.connect(self._on_mode_changed)
            ll.addWidget(rb)

        ref_hdr = QtWidgets.QHBoxLayout()
        ref_lbl = QtWidgets.QLabel("Optional / Additional Reference Images (check 1 or more):")
        ref_lbl.setObjectName("MutedLabel")
        ref_hdr.addWidget(ref_lbl, 1)
        self.add_ref_file_btn = QtWidgets.QPushButton("+ Add Image...")
        self.add_ref_file_btn.setObjectName("GhostBtn")
        self.add_ref_file_btn.clicked.connect(self._on_add_ref_file)
        ref_hdr.addWidget(self.add_ref_file_btn)
        ll.addLayout(ref_hdr)

        self.ref_list = QtWidgets.QListWidget()
        self.ref_list.setIconSize(QtCore.QSize(dp(44), dp(44)))
        self.ref_list.setMaximumHeight(dp(165))
        self.ref_list.itemChanged.connect(self._update_summary)
        ll.addWidget(self.ref_list)
        root.addWidget(lock_card, 1)

        # ---- Section 3: Resolution & Variations ----
        opts = QtWidgets.QHBoxLayout()
        opts.addWidget(QtWidgets.QLabel("Resolution:"))
        self.res_combo = QtWidgets.QComboBox()
        for r in ("1K", "2K", "4K", "8K"):
            self.res_combo.addItem(r, r)
        idx_r = self.res_combo.findData(self._current_resolution)
        self.res_combo.setCurrentIndex(idx_r if idx_r >= 0 else 1)
        self.res_combo.currentIndexChanged.connect(self._update_summary)
        opts.addWidget(self.res_combo)

        opts.addSpacing(12)
        opts.addWidget(QtWidgets.QLabel("Variations per Camera:"))
        self.var_combo = QtWidgets.QComboBox()
        for v in (1, 2, 4):
            self.var_combo.addItem(f"{v}x", v)
        self.var_combo.currentIndexChanged.connect(self._update_summary)
        opts.addWidget(self.var_combo)
        opts.addStretch(1)
        root.addLayout(opts)

        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setObjectName("MutedLabel")
        root.addWidget(self.summary_label)

        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self.start_btn = QtWidgets.QPushButton("Start Camera Batch")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self.accept)
        foot.addWidget(cancel_btn)
        foot.addWidget(self.start_btn)
        root.addLayout(foot)

    def _populate_cameras(self, names: List[str]) -> None:
        self.camera_list.blockSignals(True)
        self.camera_list.clear()
        for nm in names:
            item = QtWidgets.QListWidgetItem(nm)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.camera_list.addItem(item)
        self.camera_list.blockSignals(False)

    def _populate_history_refs(self) -> None:
        self.ref_list.blockSignals(True)
        self.ref_list.clear()
        recent = list(reversed(self._history_entries[-24:]))
        for entry in recent:
            if not entry.result_exists:
                continue
            snip = (entry.prompt or "").strip().replace("\n", " ")[:48]
            label = f"#{entry.index} — {snip or os.path.basename(entry.result_path)}"
            item = QtWidgets.QListWidgetItem(label)
            item.setData(Qt.UserRole, entry.result_path)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            if entry.thumb_path and os.path.isfile(entry.thumb_path):
                item.setIcon(QtGui.QIcon(entry.thumb_path))
            self.ref_list.addItem(item)
        self.ref_list.blockSignals(False)

    def _set_all_cameras(self, checked: bool) -> None:
        state = Qt.Checked if checked else Qt.Unchecked
        self.camera_list.blockSignals(True)
        for i in range(self.camera_list.count()):
            self.camera_list.item(i).setCheckState(state)
        self.camera_list.blockSignals(False)
        self._update_summary()

    @Slot()
    def _on_refresh_cameras(self) -> None:
        if self._refresh_cameras_fn is not None:
            self._cameras = list(self._refresh_cameras_fn() or [])
            self._populate_cameras(self._cameras)
            self._update_summary()

    @Slot()
    def _on_mode_changed(self) -> None:
        allow_refs = not self.mode_current_refs_rb.isChecked()
        self.ref_list.setEnabled(allow_refs)
        self.add_ref_file_btn.setEnabled(allow_refs)
        self._update_summary()

    @Slot()
    def _on_add_ref_file(self) -> None:
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "Select Reference Image(s)",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not paths:
            return
        for p in paths:
            if not p or not os.path.isfile(p) or p in self._extra_disk_refs:
                continue
            self._extra_disk_refs.append(p)
            item = QtWidgets.QListWidgetItem(f"[File] {os.path.basename(p)}")
            item.setData(Qt.UserRole, p)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            item.setIcon(QtGui.QIcon(p))
            self.ref_list.insertItem(0, item)
        self._update_summary()

    def selected_cameras(self) -> List[str]:
        out: List[str] = []
        for i in range(self.camera_list.count()):
            it = self.camera_list.item(i)
            if it.checkState() == Qt.Checked:
                out.append(it.text())
        return out

    def selected_ref_paths(self) -> List[str]:
        if self.mode_current_refs_rb.isChecked():
            return []
        out: List[str] = []
        for i in range(self.ref_list.count()):
            it = self.ref_list.item(i)
            if it.checkState() == Qt.Checked:
                p = str(it.data(Qt.UserRole) or "")
                if p and p not in out:
                    out.append(p)
        return out

    def look_lock_mode(self) -> str:
        if self.mode_auto_first_rb.isChecked():
            return "auto_first"
        if self.mode_selected_refs_rb.isChecked():
            return "selected_refs"
        return "current_refs"

    @Slot()
    def _update_summary(self) -> None:
        cams = self.selected_cameras()
        refs = self.selected_ref_paths()
        res = str(self.res_combo.currentData() or "2K")
        var = int(self.var_combo.currentData() or 1)
        total_imgs = len(cams) * var
        cost = estimate_cost_usd(self._current_model, res, total_imgs) if total_imgs > 0 else 0.0
        mode = self.look_lock_mode()
        if mode == "auto_first":
            lock_txt = "Auto-Lock from Cam #1" + (f" + {len(refs)} extra ref(s)" if refs else "")
        elif mode == "selected_refs":
            lock_txt = f"{len(refs)} selected ref(s)"
        else:
            lock_txt = f"{self._existing_ref_count} panel ref(s)"
        self.summary_label.setText(
            f"{len(cams)} camera(s) × {var} = {total_imgs} image(s) · {lock_txt} · Est. ~${cost:.2f}"
        )
        can_start = len(cams) > 0 and (mode != "selected_refs" or len(refs) > 0 or self._existing_ref_count > 0)
        self.start_btn.setEnabled(can_start)

    def result_payload(self) -> Dict[str, Any]:
        return {
            "cameras": self.selected_cameras(),
            "look_lock_mode": self.look_lock_mode(),
            "extra_ref_paths": self.selected_ref_paths(),
            "resolution": str(self.res_combo.currentData() or "2K"),
            "variations": int(self.var_combo.currentData() or 1),
        }
