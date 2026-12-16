"""Batch multi-mood / variation queue dialog for Portal AI."""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from .config import (
    RH_NANO_BANANA_2_LITE_MODEL,
    SUPPORTED_MODELS,
    is_gflow_model,
    is_nb3_model,
    models_for_provider,
    provider_for_model,
)
from .dpi import dp, fit_dialog_to_screen, scale_qss
from .gemini_client import estimate_cost_usd
from .preset_icons import get_preset_icon
from .presets import PRESET_GROUPS, classify_preset, short_preset_label
from .qt_compat import Qt, QtCore, QtWidgets, Signal

_MODEL_LABELS = dict(SUPPORTED_MODELS)

_CATEGORIES: List[Tuple[str, str]] = [
    ("All", "All"),
    ("Lighting & Sky", "Lighting"),
    ("Weather & Seasons", "Weather"),
    ("Add & Populate", "Populate"),
    ("Materials & Cleanup", "Materials"),
    ("Render & Styles", "Styles"),
    ("Custom", "Custom"),
]


class BatchQueueDialog(QtWidgets.QDialog):
    """Non-modal searchable, categorized batch prompt & variation queue dialog."""

    model_changed = Signal(str)
    batch_requested = Signal(object, str)

    def __init__(
        self,
        saved_prompts: Dict[str, str],
        model: str,
        default_resolution: str = "2K",
        context_summary: str = "",
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Batch Mood & Variations Queue")
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        fit_dialog_to_screen(self, 540, 640, 460, 520)

        self._saved_prompts: Dict[str, str] = dict(saved_prompts)
        self._model: str = model
        self._preferred_res: str = default_resolution
        self._active_category: str = "All"
        self._checked_names: Set[str] = set()
        self._cat_buttons: Dict[str, QtWidgets.QPushButton] = {}
        self._rebuilding: bool = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.ctx_label = QtWidgets.QLabel("")
        self.ctx_label.setWordWrap(True)
        self.ctx_label.setStyleSheet(
            scale_qss(
                "color: #d4d4d8; padding: 7px 9px; background: #252528; "
                "border: 1px solid #34343a; border-radius: 6px;"
            )
        )
        layout.addWidget(self.ctx_label)
        self.set_context_summary(context_summary)

        # Live Search Bar
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Search presets by name or prompt...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._rebuild_list)
        layout.addWidget(self.search_edit)

        # Category Filter Pills (2 compact rows matching PresetsBrowserPanel)
        cat_row1 = QtWidgets.QHBoxLayout()
        cat_row1.setSpacing(4)
        cat_row2 = QtWidgets.QHBoxLayout()
        cat_row2.setSpacing(4)
        for idx, (cat_key, label) in enumerate(_CATEGORIES):
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("FilterPill")
            btn.setCheckable(True)
            btn.setChecked(cat_key == "All")
            btn.setMinimumWidth(0)
            btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            btn.clicked.connect(lambda _c=False, k=cat_key: self._select_category(k))
            self._cat_buttons[cat_key] = btn
            if idx < 4:
                cat_row1.addWidget(btn)
            else:
                cat_row2.addWidget(btn)
        layout.addLayout(cat_row1)
        layout.addLayout(cat_row2)

        # Selection Action Row
        sel_row = QtWidgets.QHBoxLayout()
        sel_row.setSpacing(6)
        self.select_all_btn = QtWidgets.QPushButton("Select Visible")
        self.select_all_btn.clicked.connect(lambda: self._set_visible_checked(True))
        self.select_none_btn = QtWidgets.QPushButton("Select None")
        self.select_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        self.selected_count_label = QtWidgets.QLabel("0 selected")
        self.selected_count_label.setObjectName("MutedLabel")
        sel_row.addWidget(self.select_all_btn)
        sel_row.addWidget(self.select_none_btn)
        sel_row.addStretch(1)
        sel_row.addWidget(self.selected_count_label)
        layout.addLayout(sel_row)

        # Iconized Checkable Prompt List
        self.prompt_list = QtWidgets.QListWidget()
        self.prompt_list.setIconSize(QtCore.QSize(dp(24), dp(24)))
        self.prompt_list.setSpacing(2)
        self.prompt_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.prompt_list.itemChanged.connect(self._on_item_changed)
        self.prompt_list.itemDoubleClicked.connect(self._toggle_item)
        layout.addWidget(self.prompt_list, 1)

        # Built-in Model Switcher (syncs with main UI)
        model_row = QtWidgets.QHBoxLayout()
        model_row.setSpacing(8)
        m_lbl = QtWidgets.QLabel("Model:")
        m_lbl.setObjectName("MutedLabel")
        model_row.addWidget(m_lbl)
        self.model_combo = QtWidgets.QComboBox()
        for model_id, label in models_for_provider(provider_for_model(model)):
            self.model_combo.addItem(label, model_id)
        m_idx = self.model_combo.findData(model)
        if m_idx >= 0:
            self.model_combo.setCurrentIndex(m_idx)
        self.model_combo.currentIndexChanged.connect(self._on_model_combo_changed)
        model_row.addWidget(self.model_combo, 1)
        layout.addLayout(model_row)

        # Resolution & Variations Row
        opts_row = QtWidgets.QHBoxLayout()
        opts_row.setSpacing(8)
        r_lbl = QtWidgets.QLabel("Resolution:")
        r_lbl.setObjectName("MutedLabel")
        opts_row.addWidget(r_lbl)
        self.res_combo = QtWidgets.QComboBox()
        self.res_combo.currentTextChanged.connect(self._on_resolution_changed)
        opts_row.addWidget(self.res_combo)

        opts_row.addSpacing(8)
        v_lbl = QtWidgets.QLabel("Variations each:")
        v_lbl.setObjectName("MutedLabel")
        opts_row.addWidget(v_lbl)
        self.var_combo = QtWidgets.QComboBox()
        self.var_combo.addItem("1x", 1)
        self.var_combo.addItem("2x", 2)
        self.var_combo.addItem("4x", 4)
        self.var_combo.currentIndexChanged.connect(self._update_summary)
        opts_row.addWidget(self.var_combo)
        opts_row.addStretch(1)
        layout.addLayout(opts_row)

        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setStyleSheet("color: #d4d4d8; font-weight: 500;")
        self.summary_label.setToolTip(
            "Estimated from standard Google Gemini API image output rates per generated image."
        )
        layout.addWidget(self.summary_label)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Close")
        cancel_btn.clicked.connect(self.reject)
        self.start_btn = QtWidgets.QPushButton("Start Batch")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self._on_start_clicked)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.start_btn)
        layout.addLayout(btn_row)

        self._refresh_resolution_options()
        self._rebuild_list()

    def set_context_summary(self, text: str) -> None:
        clean = (text or "").strip()
        self.ctx_label.setVisible(bool(clean))
        if clean:
            self.ctx_label.setText(f"Active Settings: {clean}")

    def set_prompts(self, prompts: Dict[str, str]) -> None:
        self._saved_prompts = dict(prompts)
        self._checked_names.intersection_update(self._saved_prompts.keys())
        self._rebuild_list()

    def selected_model(self) -> str:
        return str(self.model_combo.currentData() or self._model)

    def set_model(self, model: str, *, emit_signal: bool = False) -> None:
        idx = self.model_combo.findData(model)
        if idx < 0:
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            for model_id, label in models_for_provider(provider_for_model(model)):
                self.model_combo.addItem(label, model_id)
            self.model_combo.blockSignals(False)
            idx = self.model_combo.findData(model)
        if idx < 0:
            return
        self._model = model
        self.model_combo.blockSignals(True)
        self.model_combo.setCurrentIndex(idx)
        self.model_combo.blockSignals(False)
        self._refresh_resolution_options()
        self._update_summary()
        if emit_signal:
            self.model_changed.emit(model)

    def _on_model_combo_changed(self, _idx: int) -> None:
        new_model = str(self.model_combo.currentData() or self._model)
        if new_model == self._model:
            return
        self._model = new_model
        self._refresh_resolution_options()
        self._update_summary()
        self.model_changed.emit(new_model)

    def _on_resolution_changed(self, text: str) -> None:
        if text in ("1K", "2K", "4K", "8K") and self.res_combo.isEnabled():
            self._preferred_res = text
        self._update_summary()

    def _refresh_resolution_options(self) -> None:
        self.res_combo.blockSignals(True)
        self.res_combo.clear()
        if (
            self._model in ("gemini-3.1-flash-lite-image", RH_NANO_BANANA_2_LITE_MODEL, "antigravity-cli")
            or is_gflow_model(self._model)
        ):
            self.res_combo.addItems(["1K"])
            self.res_combo.setCurrentText("1K")
            self.res_combo.setEnabled(False)
            self.res_combo.setToolTip(
                "Google Flow (gflow) outputs ~1K — switch to Gemini API or RunningHub for 2K/4K/8K"
                if is_gflow_model(self._model)
                else (
                    "Antigravity CLI outputs ~1K — switch to Nano Banana 3, 2.1, or Pro (API Key) for higher resolutions"
                    if self._model == "antigravity-cli"
                    else "Nano Banana 2 Lite supports 1K only — switch to Nano Banana 3, 2.1, or Pro for higher resolutions"
                )
            )
        elif is_nb3_model(self._model):
            self.res_combo.addItems(["1K", "2K", "4K", "8K"])
            target = self._preferred_res if self._preferred_res in ("1K", "2K", "4K", "8K") else "2K"
            self.res_combo.setCurrentText(target)
            self.res_combo.setEnabled(True)
            self.res_combo.setToolTip("Output resolution per generated image")
        else:
            self.res_combo.addItems(["1K", "2K", "4K"])
            target = self._preferred_res if self._preferred_res in ("1K", "2K", "4K") else "2K"
            self.res_combo.setCurrentText(target)
            self.res_combo.setEnabled(True)
            self.res_combo.setToolTip("Output resolution per generated image")
        self.res_combo.blockSignals(False)

    def _select_category(self, category: str) -> None:
        self._active_category = category
        for key, btn in self._cat_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == category)
            btn.blockSignals(False)
        self._rebuild_list()

    def _rebuild_list(self) -> None:
        query = self.search_edit.text().strip().lower()
        self._rebuilding = True
        self.prompt_list.blockSignals(True)
        self.prompt_list.clear()

        grouped: Dict[str, List[Tuple[str, str]]] = {g: [] for g in PRESET_GROUPS}
        for name, text in self._saved_prompts.items():
            cat = classify_preset(name)
            if self._active_category != "All" and cat != self._active_category:
                continue
            if query and query not in name.lower() and query not in (text or "").lower():
                continue
            grouped.setdefault(cat, []).append((name, text))

        for group_name in PRESET_GROUPS:
            for name, text in grouped.get(group_name) or []:
                short = short_preset_label(name)
                item = QtWidgets.QListWidgetItem(get_preset_icon(name, group_name), short)
                item.setData(Qt.UserRole, name)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if name in self._checked_names else Qt.Unchecked)
                item.setSizeHint(QtCore.QSize(0, 32))
                snippet = (text or "").strip().replace("\n", " ")
                if len(snippet) > 240:
                    snippet = snippet[:237] + "..."
                item.setToolTip(f"{name}  [{group_name}]\n\n{snippet}")
                self.prompt_list.addItem(item)

        self.prompt_list.blockSignals(False)
        self._rebuilding = False
        self._update_summary()

    def _on_item_changed(self, item: QtWidgets.QListWidgetItem) -> None:
        if self._rebuilding:
            return
        name = str(item.data(Qt.UserRole) or item.text())
        if item.checkState() == Qt.Checked:
            self._checked_names.add(name)
        else:
            self._checked_names.discard(name)
        self._update_summary()

    def _toggle_item(self, item: QtWidgets.QListWidgetItem) -> None:
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def _set_visible_checked(self, checked: bool) -> None:
        state = Qt.Checked if checked else Qt.Unchecked
        self.prompt_list.blockSignals(True)
        for i in range(self.prompt_list.count()):
            item = self.prompt_list.item(i)
            item.setCheckState(state)
            name = str(item.data(Qt.UserRole) or item.text())
            if checked:
                self._checked_names.add(name)
            else:
                self._checked_names.discard(name)
        self.prompt_list.blockSignals(False)
        self._update_summary()

    def _set_all_checked(self, checked: bool) -> None:
        if not checked:
            self._checked_names.clear()
        else:
            self._checked_names = set(self._saved_prompts.keys())
        self._set_visible_checked(checked)

    def _update_summary(self) -> None:
        selected = len(self._checked_names)
        self.selected_count_label.setText(f"{selected} selected")
        var_count = int(self.var_combo.currentData() or 1)
        total_jobs = selected * var_count
        res = self.res_combo.currentText() or "2K"
        est = estimate_cost_usd(self._model, res, total_jobs)
        model_label = _MODEL_LABELS.get(self._model, self._model)
        if self._model == "antigravity-cli":
            self.summary_label.setText(
                f"{total_jobs} generation(s) queued  ·  Pro quota ({model_label}, ~1K)"
            )
        else:
            self.summary_label.setText(
                f"{total_jobs} generation(s) queued  ·  Est. ~${est:.2f} ({model_label}, {res})"
            )
        self.start_btn.setEnabled(total_jobs > 0)

    def _on_start_clicked(self) -> None:
        jobs = self.selected_jobs()
        if not jobs:
            return
        self.batch_requested.emit(jobs, self.selected_model())
        self.accept()

    def selected_jobs(self) -> List[Tuple[str, str, str, int]]:
        """Return list of (prompt_name, prompt_text, resolution, variations)."""
        res = self.res_combo.currentText() or "2K"
        var_count = int(self.var_combo.currentData() or 1)
        out: List[Tuple[str, str, str, int]] = []
        for name, text in self._saved_prompts.items():
            if name in self._checked_names:
                out.append((name, text, res, var_count))
        return out
