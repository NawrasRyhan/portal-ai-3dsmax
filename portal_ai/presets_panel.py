"""Visual categorized Presets Browser tab with search, category pills, and vector icon cards."""

from __future__ import annotations

from typing import Dict, List, Optional

from .dpi import dp
from .preset_icons import get_preset_icon
from .presets import PRESET_GROUPS, classify_preset, short_preset_label
from .qt_compat import Qt, QtCore, QtGui, QtWidgets, Signal, exec_menu

_CATEGORIES: List[tuple[str, str]] = [
    ("All", "All"),
    ("Lighting & Sky", "Lighting"),
    ("Weather & Seasons", "Weather"),
    ("Add & Populate", "Populate"),
    ("Materials & Cleanup", "Materials"),
    ("Render & Styles", "Styles"),
    ("Custom", "Custom"),
]


class PresetsBrowserPanel(QtWidgets.QWidget):
    """Searchable, categorized visual preset card grid for the right-hand tab panel."""

    preset_clicked = Signal(str)  # respects main Append toggle
    preset_load_requested = Signal(str)  # explicit replace
    preset_append_requested = Signal(str)  # explicit append
    manage_requested = Signal()
    atmosphere_mixer_requested = Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._prompts: Dict[str, str] = {}
        self._active_category: str = "All"
        self._cat_buttons: Dict[str, QtWidgets.QPushButton] = {}

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(5)

        self.atmosphere_btn = QtWidgets.QPushButton("☀ Atmosphere Mixer...")
        self.atmosphere_btn.setObjectName("PrimaryButton")
        self.atmosphere_btn.setToolTip(
            "Open visual Time of Day + Weather + Season Atmosphere Mixer"
        )
        self.atmosphere_btn.clicked.connect(self.atmosphere_mixer_requested.emit)
        layout.addWidget(self.atmosphere_btn)

        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Search presets...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._rebuild_grid)
        layout.addWidget(self.search_edit)

        cat_row1 = QtWidgets.QHBoxLayout()
        cat_row1.setSpacing(3)
        cat_row2 = QtWidgets.QHBoxLayout()
        cat_row2.setSpacing(3)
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

        self.grid_list = QtWidgets.QListWidget()
        self.grid_list.setViewMode(QtWidgets.QListView.ListMode)
        self.grid_list.setMovement(QtWidgets.QListView.Static)
        self.grid_list.setWordWrap(False)
        self.grid_list.setIconSize(QtCore.QSize(dp(26), dp(26)))
        self.grid_list.setSpacing(2)
        self.grid_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid_list.itemClicked.connect(self._on_item_clicked)
        self.grid_list.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.grid_list, 1)

        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(4)
        self.append_btn = QtWidgets.QPushButton("Append Mode")
        self.append_btn.setObjectName("AccentToggle")
        self.append_btn.setCheckable(True)
        self.append_btn.setToolTip(
            "When ON, clicking a preset card appends it to your prompt instead of replacing"
        )
        self.manage_btn = QtWidgets.QPushButton("Manage...")
        self.manage_btn.setToolTip("Open Presets Manager to add, edit, reorder, or restore presets")
        self.manage_btn.clicked.connect(self.manage_requested.emit)
        for b in (self.append_btn, self.manage_btn):
            b.setMinimumWidth(0)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        bottom.addWidget(self.append_btn)
        bottom.addWidget(self.manage_btn)
        layout.addLayout(bottom)

    def set_prompts(self, prompts: Dict[str, str]) -> None:
        self._prompts = dict(prompts)
        self._rebuild_grid()

    def _select_category(self, category: str) -> None:
        self._active_category = category
        for key, btn in self._cat_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == category)
            btn.blockSignals(False)
        self._rebuild_grid()

    def _rebuild_grid(self) -> None:
        query = self.search_edit.text().strip().lower()
        self.grid_list.clear()

        grouped: Dict[str, List[tuple[str, str]]] = {g: [] for g in PRESET_GROUPS}
        for name, text in self._prompts.items():
            cat = classify_preset(name)
            if self._active_category != "All" and cat != self._active_category:
                continue
            if query and query not in name.lower() and query not in text.lower():
                continue
            grouped.setdefault(cat, []).append((name, text))

        show_headers = self._active_category == "All"
        header_font = QtGui.QFont()
        header_font.setBold(True)
        header_font.setPointSize(8)

        for group_name in PRESET_GROUPS:
            items = grouped.get(group_name) or []
            if not items:
                continue
            if show_headers:
                hdr = QtWidgets.QListWidgetItem(f"{group_name.upper()}  ({len(items)})")
                hdr.setFlags(Qt.NoItemFlags)
                hdr.setFont(header_font)
                hdr.setForeground(QtGui.QColor("#9ec4f0"))
                hdr.setBackground(QtGui.QColor("#363636"))
                hdr.setSizeHint(QtCore.QSize(0, 22))
                self.grid_list.addItem(hdr)

            for name, text in items:
                short = short_preset_label(name)
                item = QtWidgets.QListWidgetItem(get_preset_icon(name, group_name), short)
                item.setData(Qt.UserRole, name)
                item.setSizeHint(QtCore.QSize(0, 34))
                snippet = text.strip().replace("\n", " ")
                if len(snippet) > 220:
                    snippet = snippet[:217] + "..."
                item.setToolTip(
                    f"{name}  [{group_name}]\n\n{snippet}\n\nClick to apply · Right-click for Replace / Append"
                )
                self.grid_list.addItem(item)

    def preset_item_count(self) -> int:
        """Return count of clickable preset items currently displayed (excluding group headers)."""
        count = 0
        for i in range(self.grid_list.count()):
            if self.grid_list.item(i).data(Qt.UserRole):
                count += 1
        return count

    def _on_item_clicked(self, item: QtWidgets.QListWidgetItem) -> None:
        name = str(item.data(Qt.UserRole) or "")
        if name:
            self.preset_clicked.emit(name)

    def _on_context_menu(self, pos: QtCore.QPoint) -> None:
        item = self.grid_list.itemAt(pos)
        if item is None:
            return
        name = str(item.data(Qt.UserRole) or "")
        if not name:
            return
        menu = QtWidgets.QMenu(self)
        act_replace = menu.addAction("Load (Replace Prompt)")
        act_append = menu.addAction("Append to Prompt")
        menu.addSeparator()
        act_mgr = menu.addAction("Open Presets Manager...")
        chosen = exec_menu(menu, self.grid_list.mapToGlobal(pos))
        if chosen == act_replace:
            self.preset_load_requested.emit(name)
        elif chosen == act_append:
            self.preset_append_requested.emit(name)
        elif chosen == act_mgr:
            self.manage_requested.emit()
