"""Render Queue panel for Portal AI — inspect, pause, skip, reorder, cancel, and retry jobs."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import SUPPORTED_MODELS
from .dpi import dp
from .qt_compat import Qt, QtCore, QtGui, QtWidgets, Signal, Slot, exec_menu


_MODEL_LABELS = {mid: label for label, mid in SUPPORTED_MODELS}


_STATUS_BADGE = {
    "running": ("● RUN", "#f4f4f6"),
    "queued": ("○ WAIT", "#a8a8b2"),
    "done": ("✓ DONE", "#c6d4ca"),
    "failed": ("✕ FAIL", "#d49a9a"),
    "cancelled": ("— STOP", "#7e7e88"),
}


def make_queue_icon(kind: str, color: str = "#dcdce2") -> QtGui.QIcon:
    """Render a crisp monochrome vector icon for Queue controls (DPI-scaled, no OS emojis)."""
    sz = max(16, dp(16))
    sc = sz / 16.0
    pm = QtGui.QPixmap(sz, sz)
    pm.fill(Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QtGui.QColor(color))
    if kind == "pause":
        p.drawRoundedRect(QtCore.QRectF(3.5 * sc, 3.0 * sc, 3.0 * sc, 10.0 * sc), 0.9 * sc, 0.9 * sc)
        p.drawRoundedRect(QtCore.QRectF(9.5 * sc, 3.0 * sc, 3.0 * sc, 10.0 * sc), 0.9 * sc, 0.9 * sc)
    elif kind == "play":
        poly = QtGui.QPolygonF(
            [
                QtCore.QPointF(4.5 * sc, 2.8 * sc),
                QtCore.QPointF(13.0 * sc, 8.0 * sc),
                QtCore.QPointF(4.5 * sc, 13.2 * sc),
            ]
        )
        p.drawPolygon(poly)
    elif kind == "skip":
        poly = QtGui.QPolygonF(
            [
                QtCore.QPointF(2.5 * sc, 3.2 * sc),
                QtCore.QPointF(9.5 * sc, 8.0 * sc),
                QtCore.QPointF(2.5 * sc, 12.8 * sc),
            ]
        )
        p.drawPolygon(poly)
        p.drawRoundedRect(QtCore.QRectF(10.8 * sc, 3.2 * sc, 2.4 * sc, 9.6 * sc), 0.8 * sc, 0.8 * sc)
    p.end()
    return QtGui.QIcon(pm)


def _short_model_name(model_id: str) -> str:
    m = str(model_id or "").strip()
    if m in _MODEL_LABELS:
        return _MODEL_LABELS[m]
    if m.startswith("gflow:"):
        return f"Flow · {m.split(':', 1)[1]}"
    if m.startswith("rh:"):
        return f"RH · {m.split(':', 1)[1]}"
    if m == "antigravity-cli":
        return "AGY Pro"
    return m or "AI"


class RenderQueuePanel(QtWidgets.QWidget):
    """Dockable panel displaying active, pending, and finished render queue jobs."""

    pause_toggled = Signal()
    skip_current_requested = Signal()
    cancel_all_requested = Signal()
    remove_job_requested = Signal(str)
    move_job_requested = Signal(str, int)
    retry_job_requested = Signal(str)
    clear_finished_requested = Signal()
    open_result_requested = Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._records_by_id: Dict[str, Dict[str, Any]] = {}
        self._paused: bool = False
        self._has_running: bool = False
        self._queued_count: int = 0
        self._finished_count: int = 0

        layout = QtWidgets.QVBoxLayout(self)
        m = dp(6)
        layout.setContentsMargins(m, m, m, m)
        layout.setSpacing(m)

        # Summary header
        self.summary_label = QtWidgets.QLabel("Queue idle")
        self.summary_label.setObjectName("MutedLabel")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        # Top control row: Pause/Resume, Skip Current, Cancel All
        ctrl_row = QtWidgets.QHBoxLayout()
        ctrl_row.setSpacing(dp(4))
        self.pause_btn = QtWidgets.QPushButton("Pause")
        self.pause_btn.setToolTip(
            "Pause starting the next queued job (current running job finishes safely)"
        )
        self.pause_btn.clicked.connect(self.pause_toggled.emit)

        self.skip_btn = QtWidgets.QPushButton("Skip")
        self.skip_btn.setToolTip("Cancel only the active running job and move to the next queued job")
        self.skip_btn.clicked.connect(self.skip_current_requested.emit)

        self.cancel_all_btn = QtWidgets.QPushButton("Cancel All")
        self.cancel_all_btn.setToolTip("Stop the active job and cancel all pending queued jobs")
        self.cancel_all_btn.clicked.connect(self.cancel_all_requested.emit)

        for b in (self.pause_btn, self.skip_btn, self.cancel_all_btn):
            b.setObjectName("CompactBtn")
            b.setMinimumWidth(0)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            ctrl_row.addWidget(b)
        layout.addLayout(ctrl_row)

        # Queue job list
        self.job_list = QtWidgets.QListWidget()
        self.job_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.job_list.setUniformItemSizes(False)
        self.job_list.setWordWrap(True)
        self.job_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.job_list.customContextMenuRequested.connect(self._on_context_menu)
        self.job_list.itemSelectionChanged.connect(self._update_item_buttons)
        self.job_list.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self.job_list, 1)

        # Item actions row: Up, Down, Remove/Cancel, Retry
        item_row = QtWidgets.QHBoxLayout()
        item_row.setSpacing(dp(4))
        self.move_up_btn = QtWidgets.QPushButton("▲")
        self.move_up_btn.setToolTip("Move selected queued job earlier in the queue")
        self.move_up_btn.clicked.connect(lambda: self._emit_move(-1))

        self.move_down_btn = QtWidgets.QPushButton("▼")
        self.move_down_btn.setToolTip("Move selected queued job later in the queue")
        self.move_down_btn.clicked.connect(lambda: self._emit_move(1))

        self.remove_btn = QtWidgets.QPushButton("Remove")
        self.remove_btn.setToolTip("Cancel/remove the selected job from the queue")
        self.remove_btn.clicked.connect(self._emit_remove)

        self.retry_btn = QtWidgets.QPushButton("Retry")
        self.retry_btn.setToolTip("Re-queue a failed or cancelled job")
        self.retry_btn.clicked.connect(self._emit_retry)

        for b in (self.move_up_btn, self.move_down_btn, self.remove_btn, self.retry_btn):
            b.setObjectName("CompactBtn")
            b.setMinimumWidth(0)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            item_row.addWidget(b)
        layout.addLayout(item_row)

        # Footer row: Clear Finished
        self.clear_done_btn = QtWidgets.QPushButton("Clear Finished")
        self.clear_done_btn.setObjectName("CompactBtn")
        self.clear_done_btn.setToolTip("Clear completed, failed, and cancelled jobs from the list")
        self.clear_done_btn.clicked.connect(self.clear_finished_requested.emit)
        layout.addWidget(self.clear_done_btn)

        self._update_control_states()

    # ------------------------------------------------------------------ Public API
    def refresh(
        self,
        records: List[Dict[str, Any]],
        *,
        paused: bool = False,
        active_elapsed_s: Optional[int] = None,
    ) -> None:
        """Rebuild the queue view from ordered job records while preserving selection."""
        selected_id = self._selected_job_id()
        self._paused = bool(paused)
        self._records_by_id = {}

        running_cnt = 0
        queued_cnt = 0
        done_cnt = 0
        failed_cnt = 0
        cancelled_cnt = 0

        self.job_list.blockSignals(True)
        self.job_list.clear()

        queue_pos = 0
        for rec in records:
            jid = str(rec.get("job_id", ""))
            status = str(rec.get("status", "queued"))
            self._records_by_id[jid] = rec

            if status == "running":
                running_cnt += 1
            elif status == "queued":
                queued_cnt += 1
                queue_pos += 1
            elif status == "done":
                done_cnt += 1
            elif status == "failed":
                failed_cnt += 1
            elif status == "cancelled":
                cancelled_cnt += 1

            badge, color_hex = _STATUS_BADGE.get(status, ("○ WAIT", "#a8a8b2"))
            label = str(rec.get("label") or rec.get("camera_name") or rec.get("resolution") or "Render")
            if status == "queued":
                head = f"{badge} #{queue_pos} · {label}"
            elif status == "running" and active_elapsed_s is not None:
                head = f"{badge} · {label} ({active_elapsed_s}s)"
            elif status == "done" and rec.get("elapsed_s"):
                head = f"{badge} · {label} ({int(rec['elapsed_s'])}s)"
            else:
                head = f"{badge} · {label}"

            model_short = _short_model_name(str(rec.get("model", "")))
            res = str(rec.get("resolution", "") or "")
            sub_parts = [p for p in (model_short, res) if p]
            cam = str(rec.get("camera_name", "") or "").strip()
            if cam and cam not in label:
                sub_parts.append(cam)

            err_msg = str(rec.get("error_msg", "") or "").strip()
            prompt_snippet = " ".join(str(rec.get("user_prompt", "") or "").split())
            if status == "failed" and err_msg:
                detail = err_msg[:80] + ("…" if len(err_msg) > 80 else "")
            elif prompt_snippet:
                detail = prompt_snippet[:64] + ("…" if len(prompt_snippet) > 64 else "")
            else:
                detail = "Photorealism" if rec.get("photorealism") else ""

            lines = [head, " · ".join(sub_parts)]
            if detail:
                lines.append(detail)

            item = QtWidgets.QListWidgetItem("\n".join(lines))
            item.setData(Qt.UserRole, jid)
            item.setForeground(QtGui.QBrush(QtGui.QColor(color_hex)))
            if status == "running":
                f = item.font()
                f.setBold(True)
                item.setFont(f)

            tip_lines = [
                f"Job: {label} ({jid})",
                f"Status: {status.upper()}",
                f"Model: {model_short} ({res})",
            ]
            if cam:
                tip_lines.append(f"Camera: {cam}")
            if prompt_snippet:
                tip_lines.append(f"Prompt: {prompt_snippet[:240]}")
            if err_msg:
                tip_lines.append(f"Error: {err_msg}")
            if rec.get("output_path"):
                tip_lines.append(f"Saved: {rec['output_path']}")
                tip_lines.append("Double-click to preview result")
            item.setToolTip("\n".join(tip_lines))
            self.job_list.addItem(item)
            if jid and jid == selected_id:
                self.job_list.setCurrentItem(item)

        self.job_list.blockSignals(False)

        self._has_running = running_cnt > 0
        self._queued_count = queued_cnt
        self._finished_count = done_cnt + failed_cnt + cancelled_cnt

        parts: List[str] = []
        if paused and queued_cnt > 0:
            parts.append(f"Paused ({queued_cnt} waiting)")
        else:
            if running_cnt:
                parts.append(f"Running {running_cnt}")
            if queued_cnt:
                parts.append(f"Queued {queued_cnt}")
        if done_cnt:
            parts.append(f"Done {done_cnt}")
        if failed_cnt:
            parts.append(f"Failed {failed_cnt}")
        if cancelled_cnt:
            parts.append(f"Stopped {cancelled_cnt}")
        self.summary_label.setText(" · ".join(parts) if parts else "Queue idle — jobs you run appear here")
        self._update_control_states()

    def update_running_elapsed(self, job_id: str, elapsed_s: int) -> None:
        """Lightweight tick update for the active running item without rebuilding the whole list."""
        for i in range(self.job_list.count()):
            item = self.job_list.item(i)
            if item is not None and item.data(Qt.UserRole) == job_id:
                rec = self._records_by_id.get(job_id)
                if rec is None or rec.get("status") != "running":
                    return
                lines = item.text().splitlines()
                if not lines:
                    return
                label = str(rec.get("label") or rec.get("camera_name") or rec.get("resolution") or "Render")
                lines[0] = f"● RUN · {label} ({int(elapsed_s)}s)"
                item.setText("\n".join(lines))
                return

    # ------------------------------------------------------------------ Internal
    def _selected_job_id(self) -> str:
        item = self.job_list.currentItem()
        if item is None:
            return ""
        return str(item.data(Qt.UserRole) or "")

    def _update_control_states(self) -> None:
        has_active_or_queued = self._has_running or self._queued_count > 0
        self.pause_btn.setText("Resume" if self._paused else "Pause")
        self.pause_btn.setEnabled(has_active_or_queued or self._paused)
        self.skip_btn.setEnabled(self._has_running)
        self.cancel_all_btn.setEnabled(has_active_or_queued)
        self.clear_done_btn.setEnabled(self._finished_count > 0)
        self._update_item_buttons()

    @Slot()
    def _update_item_buttons(self) -> None:
        jid = self._selected_job_id()
        rec = self._records_by_id.get(jid)
        if rec is None:
            self.move_up_btn.setEnabled(False)
            self.move_down_btn.setEnabled(False)
            self.remove_btn.setEnabled(False)
            self.remove_btn.setText("Remove")
            self.retry_btn.setEnabled(False)
            return

        status = str(rec.get("status", ""))
        is_queued = status == "queued"
        is_running = status == "running"
        can_retry = status in ("failed", "cancelled") and bool(rec.get("can_retry", False))
        self.move_up_btn.setEnabled(is_queued and self._queued_count > 1)
        self.move_down_btn.setEnabled(is_queued and self._queued_count > 1)
        self.remove_btn.setEnabled(True)
        self.remove_btn.setText("Cancel" if (is_running or is_queued) else "Remove")
        self.retry_btn.setEnabled(can_retry)

    def _emit_move(self, delta: int) -> None:
        jid = self._selected_job_id()
        if jid:
            self.move_job_requested.emit(jid, int(delta))

    def _emit_remove(self) -> None:
        jid = self._selected_job_id()
        if jid:
            self.remove_job_requested.emit(jid)

    def _emit_retry(self) -> None:
        jid = self._selected_job_id()
        if jid:
            self.retry_job_requested.emit(jid)

    @Slot(QtWidgets.QListWidgetItem)
    def _on_item_double_clicked(self, item: QtWidgets.QListWidgetItem) -> None:
        jid = str(item.data(Qt.UserRole) or "")
        rec = self._records_by_id.get(jid)
        if rec and rec.get("output_path"):
            self.open_result_requested.emit(str(rec["output_path"]))

    @Slot(QtCore.QPoint)
    def _on_context_menu(self, pos: QtCore.QPoint) -> None:
        item = self.job_list.itemAt(pos)
        if item is None:
            return
        self.job_list.setCurrentItem(item)
        jid = str(item.data(Qt.UserRole) or "")
        rec = self._records_by_id.get(jid)
        if rec is None:
            return
        status = str(rec.get("status", ""))

        menu = QtWidgets.QMenu(self)
        act_open = None
        act_up = None
        act_down = None
        act_retry = None
        act_remove = None

        if rec.get("output_path"):
            act_open = menu.addAction("Preview Result")
        if status == "queued" and self._queued_count > 1:
            act_up = menu.addAction("Move Up")
            act_down = menu.addAction("Move Down")
        if status in ("failed", "cancelled") and rec.get("can_retry"):
            act_retry = menu.addAction("Retry Job")
        act_remove = menu.addAction(
            "Cancel Active Job (Skip)" if status == "running" else (
                "Cancel Queued Job" if status == "queued" else "Remove from List"
            )
        )

        chosen = exec_menu(menu, self.job_list.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is act_open and rec.get("output_path"):
            self.open_result_requested.emit(str(rec["output_path"]))
        elif chosen is act_up:
            self.move_job_requested.emit(jid, -1)
        elif chosen is act_down:
            self.move_job_requested.emit(jid, 1)
        elif chosen is act_retry:
            self.retry_job_requested.emit(jid)
        elif chosen is act_remove:
            self.remove_job_requested.emit(jid)
