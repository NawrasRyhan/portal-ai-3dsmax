"""Full Presets Manager dialog: add, edit, duplicate, delete, reorder, restore."""

from __future__ import annotations

from typing import Dict, Optional

from .dpi import fit_dialog_to_screen
from .presets import DEFAULT_ARCHVIZ_PRESETS
from .qt_compat import Qt, QtWidgets


class PresetsManagerDialog(QtWidgets.QDialog):
    """Manage, edit, and reorder saved ArchViz prompt presets."""

    def __init__(
        self,
        saved_prompts: Dict[str, str],
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Presets Manager")
        fit_dialog_to_screen(self, 740, 480)

        self._load_row: Optional[int] = None
        self._append_mode: bool = False
        self._syncing = False

        root = QtWidgets.QVBoxLayout(self)
        split = QtWidgets.QHBoxLayout()
        split.setSpacing(8)

        left_col = QtWidgets.QVBoxLayout()
        left_col.addWidget(QtWidgets.QLabel("Saved Presets (drag or use Up/Down to reorder):"))

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.list_widget.setDefaultDropAction(Qt.MoveAction)
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        left_col.addWidget(self.list_widget, 1)

        row1 = QtWidgets.QHBoxLayout()
        self.new_btn = QtWidgets.QPushButton("+ New")
        self.dup_btn = QtWidgets.QPushButton("Duplicate")
        self.del_btn = QtWidgets.QPushButton("Delete")
        self.new_btn.clicked.connect(self._on_new)
        self.dup_btn.clicked.connect(self._on_duplicate)
        self.del_btn.clicked.connect(self._on_delete)
        row1.addWidget(self.new_btn)
        row1.addWidget(self.dup_btn)
        row1.addWidget(self.del_btn)
        left_col.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        self.up_btn = QtWidgets.QPushButton("▲ Up")
        self.down_btn = QtWidgets.QPushButton("▼ Down")
        self.restore_btn = QtWidgets.QPushButton("Restore Defaults")
        self.up_btn.clicked.connect(lambda: self._move_current(-1))
        self.down_btn.clicked.connect(lambda: self._move_current(1))
        self.restore_btn.clicked.connect(self._on_restore_defaults)
        row2.addWidget(self.up_btn)
        row2.addWidget(self.down_btn)
        row2.addWidget(self.restore_btn)
        left_col.addLayout(row2)

        split.addLayout(left_col, 2)

        right_col = QtWidgets.QVBoxLayout()
        right_col.addWidget(QtWidgets.QLabel("Preset Name:"))
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.textEdited.connect(self._on_name_edited)
        right_col.addWidget(self.name_edit)

        right_col.addWidget(QtWidgets.QLabel("Prompt Text:"))
        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.textChanged.connect(self._on_text_edited)
        right_col.addWidget(self.text_edit, 1)

        split.addLayout(right_col, 3)
        root.addLayout(split, 1)

        bottom = QtWidgets.QHBoxLayout()
        self.info_label = QtWidgets.QLabel("")
        bottom.addWidget(self.info_label)
        bottom.addStretch(1)

        self.append_btn = QtWidgets.QPushButton("Save && Append")
        self.append_btn.setToolTip("Save presets and append the selected preset to your current prompt")
        self.append_btn.clicked.connect(self._on_save_and_append)
        self.load_btn = QtWidgets.QPushButton("Save && Load Selected")
        self.load_btn.clicked.connect(self._on_save_and_load)
        self.save_btn = QtWidgets.QPushButton("Save && Close")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.accept)
        cancel_btn = QtWidgets.QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(self.append_btn)
        bottom.addWidget(self.load_btn)
        bottom.addWidget(self.save_btn)
        bottom.addWidget(cancel_btn)
        root.addLayout(bottom)

        for name, text in saved_prompts.items():
            self._append_item(name, text)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        else:
            self._on_row_changed(-1)
        self._update_count()

    def _append_item(self, name: str, text: str) -> QtWidgets.QListWidgetItem:
        item = QtWidgets.QListWidgetItem(name)
        item.setData(Qt.UserRole, text)
        self.list_widget.addItem(item)
        return item

    def _existing_names(self, exclude_row: int = -1) -> set[str]:
        names = set()
        for i in range(self.list_widget.count()):
            if i == exclude_row:
                continue
            names.add(self.list_widget.item(i).text())
        return names

    def _unique_name(self, base: str) -> str:
        existing = self._existing_names()
        if base not in existing:
            return base
        n = 2
        while f"{base} ({n})" in existing:
            n += 1
        return f"{base} ({n})"

    def _update_count(self) -> None:
        self.info_label.setText(f"{self.list_widget.count()} preset(s)")

    def _on_row_changed(self, row: int) -> None:
        self._syncing = True
        try:
            item = self.list_widget.item(row) if row >= 0 else None
            has = item is not None
            self.name_edit.setEnabled(has)
            self.text_edit.setEnabled(has)
            self.dup_btn.setEnabled(has)
            self.del_btn.setEnabled(has)
            self.append_btn.setEnabled(has)
            self.load_btn.setEnabled(has)
            self.save_btn.setEnabled(True)
            self.up_btn.setEnabled(has and row > 0)
            self.down_btn.setEnabled(has and row < self.list_widget.count() - 1)
            if item is not None:
                self.name_edit.setText(item.text())
                self.text_edit.setPlainText(str(item.data(Qt.UserRole) or ""))
            else:
                self.name_edit.clear()
                self.text_edit.clear()
        finally:
            self._syncing = False

    def _on_name_edited(self, text: str) -> None:
        if self._syncing:
            return
        row = self.list_widget.currentRow()
        if row < 0:
            return
        clean = text.strip()
        if not clean:
            self.info_label.setText("Preset name cannot be empty.")
            self.append_btn.setEnabled(False)
            self.load_btn.setEnabled(False)
            self.save_btn.setEnabled(False)
            return
        self.append_btn.setEnabled(True)
        self.load_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        if clean in self._existing_names(exclude_row=row):
            self.info_label.setText(f"Warning: duplicate name '{clean}' will be auto-numbered on save.")
        else:
            self._update_count()
        self.list_widget.item(row).setText(clean)

    def _on_text_edited(self) -> None:
        if self._syncing:
            return
        row = self.list_widget.currentRow()
        if row < 0:
            return
        self.list_widget.item(row).setData(Qt.UserRole, self.text_edit.toPlainText())

    def _on_new(self) -> None:
        name = self._unique_name("New Preset")
        self._append_item(name, "")
        self.list_widget.setCurrentRow(self.list_widget.count() - 1)
        self.name_edit.setFocus()
        self.name_edit.selectAll()
        self._update_count()

    def _on_duplicate(self) -> None:
        row = self.list_widget.currentRow()
        if row < 0:
            return
        src = self.list_widget.item(row)
        name = self._unique_name(src.text() + " Copy")
        self._append_item(name, str(src.data(Qt.UserRole) or ""))
        self.list_widget.setCurrentRow(self.list_widget.count() - 1)
        self._update_count()

    def _on_delete(self) -> None:
        row = self.list_widget.currentRow()
        if row < 0:
            return
        self.list_widget.takeItem(row)
        self._on_row_changed(self.list_widget.currentRow())
        self._update_count()

    def _move_current(self, delta: int) -> None:
        row = self.list_widget.currentRow()
        new_row = row + delta
        if row < 0 or new_row < 0 or new_row >= self.list_widget.count():
            return
        item = self.list_widget.takeItem(row)
        self.list_widget.insertItem(new_row, item)
        self.list_widget.setCurrentRow(new_row)

    def _on_restore_defaults(self) -> None:
        existing = self._existing_names()
        added = 0
        for name, text in DEFAULT_ARCHVIZ_PRESETS.items():
            if name not in existing:
                self._append_item(name, text)
                added += 1
        self._on_row_changed(self.list_widget.currentRow())
        self.info_label.setText(
            f"Restored {added} default preset(s)." if added else "All default presets already present."
        )

    def _on_save_and_load(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self._load_row = row
            self._append_mode = False
        self.accept()

    def _on_save_and_append(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self._load_row = row
            self._append_mode = True
        self.accept()

    def is_append_mode(self) -> bool:
        return self._append_mode

    def _resolve_ordered_with_row_map(self) -> tuple[Dict[str, str], Dict[int, str]]:
        result: Dict[str, str] = {}
        row_to_name: Dict[int, str] = {}
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            name = item.text().strip()
            if not name:
                continue
            if name in result:
                n = 2
                while f"{name} ({n})" in result:
                    n += 1
                name = f"{name} ({n})"
            result[name] = str(item.data(Qt.UserRole) or "")
            row_to_name[i] = name
        return result, row_to_name

    def ordered_prompts(self) -> Dict[str, str]:
        result, _ = self._resolve_ordered_with_row_map()
        return result

    def load_selected_name(self) -> Optional[str]:
        if self._load_row is None:
            return None
        _, row_to_name = self._resolve_ordered_with_row_map()
        return row_to_name.get(self._load_row)
