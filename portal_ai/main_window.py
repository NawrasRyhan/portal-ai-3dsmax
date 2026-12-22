"""Main Portal AI v1.4-beta2 PySide window with Layers, Presets Manager, Masking, and A|B Compare."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace as dc_replace
from datetime import datetime
import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import __version__
from .antigravity_client import find_agy_executable
from .gflow_client import find_gflow_executable
from .atmosphere_mixer import open_atmosphere_mixer
from .batch_dialog import BatchQueueDialog
from .camera_batch_dialog import CameraBatchDialog
from .collapsible_section import CollapsibleSection
from .dpi import (
    dp,
    fit_window_to_screen,
    restore_window_geometry_clamped,
    scale_qss,
    set_user_scale_override,
    ui_scale,
)
from .contour_dialog import ContourSettingsDialog
from .settings_dialog import SettingsDialog
from .config import (
    ANTIGRAVITY_CLI_MODEL,
    GFLOW_NANO_BANANA_3_MODEL,
    NANO_BANANA_3_MODEL,
    PROVIDER_ANTIGRAVITY,
    PROVIDER_GEMINI,
    PROVIDER_GFLOW,
    PROVIDER_RUNNINGHUB,
    PortalAIConfig,
    RH_NANO_BANANA_2_LITE_MODEL,
    RH_NANO_BANANA_3_MODEL,
    SUPPORTED_MODELS,
    SUPPORTED_PROVIDERS,
    is_gflow_model,
    is_nb3_model,
    is_runninghub_model,
    models_for_provider,
    provider_for_model,
    sanitize_base_name,
)
from .edit_tools import (
    LayerDecomposeDialog,
    PendingEditOp,
    build_cutout_prompt,
    build_dense_map_prompt,
    build_layer_decompose_prompt,
    build_move_prompt,
    build_multi_edit_prompt,
    build_edit_ops_crop_rect,
    build_edit_ops_protection_mask,
    build_recolor_prompt,
    build_remove_prompt,
    build_replace_prompt,
    compute_edit_ops_feather_px,
    crop_edit_ops_to_rect,
    render_multi_edit_markup,
    render_visual_markup,
)
from .gemini_client import (
    GeminiWorker,
    PromptEnhanceWorker,
    estimate_cost_usd,
    select_aspect_ratio,
)
from .history import HistoryEntry, HistoryManager, get_default_cache_root
from .layer_stack import EditLayer, composite_layer_stack
from .mask_tools import (
    WireColorMaskDialog,
    compute_feather_px_from_mask,
    compute_mask_crop_rect,
)
from .presets_dialog import PresetsManagerDialog
from .presets_panel import PresetsBrowserPanel
from .preview_widget import PreviewCanvas
from .psd_export import export_layers_to_psd
from .queue_panel import RenderQueuePanel, make_queue_icon
from .qt_compat import (
    Qt,
    QtCore,
    QtGui,
    QtWidgets,
    Signal,
    Slot,
    exec_dialog,
    exec_menu,
    load_scaled_icon,
    load_scaled_qimage,
    qimage_from_bytes,
    qimage_save_safe,
    qimage_to_payload_bytes,
)
from .renderer_bridge import (
    VIEWPORT_CHANNELS,
    VRAY_CHANNELS,
    ContourSettings,
    capture_viewport_state,
    compose_input_image,
    composite_flat_with_contours,
    detect_active_renderer,
    get_active_viewport_camera,
    get_corona_channels,
    grab_corona,
    grab_viewport,
    grab_vray,
    grab_wirecolor_pass,
    is_in_3dsmax,
    list_scene_cameras,
    pad_image_to_aspect_ratio,
    pad_image_to_square,
    restore_viewport_state,
    send_to_vray_vfb,
    set_active_viewport_camera,
    setup_render_elements,
    uncrop_image_from_padding,
    uncrop_image_from_square,
)
from .styles import get_dark_stylesheet
from .updater import (
    GITHUB_RELEASES_URL,
    UPDATE_CHECK_INTERVAL_SEC,
    ReleaseInfo,
    UpdateCheckWorker,
    UpdateDialog,
    extract_mzp_for_install,
    is_newer_version,
)


_ACTIVE_THREADS: set[QtCore.QThread] = set()

_REF_EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_VK_TO_QT_KEY = {
    0x08: Qt.Key_Backspace,
    0x0D: Qt.Key_Return,
    0x1B: Qt.Key_Escape,
    0x2E: Qt.Key_Delete,
    0x5A: Qt.Key_Z,
    0x59: Qt.Key_Y,
    0x43: Qt.Key_C,
    0x44: Qt.Key_D,
    0x48: Qt.Key_H,
    0x56: Qt.Key_V,
    0x58: Qt.Key_X,
    0xDB: Qt.Key_BracketLeft,
    0xDD: Qt.Key_BracketRight,
    0x41: Qt.Key_A,
    0x42: Qt.Key_B,
    0x45: Qt.Key_E,
    0x4D: Qt.Key_M,
    0x46: Qt.Key_F,
    0x31: Qt.Key_1,
    0x32: Qt.Key_2,
    0xDC: Qt.Key_Backslash,
    0xC0: Qt.Key_QuoteLeft,
}
_KNOWN_SHORTCUT_KEYS = frozenset(_VK_TO_QT_KEY.values()) | {Qt.Key_Enter}
_CTRL_SHORTCUT_KEYS = frozenset({Qt.Key_Z, Qt.Key_Y, Qt.Key_C, Qt.Key_V, Qt.Key_D})
_PLAIN_SHORTCUT_KEYS = frozenset(
    {
        Qt.Key_BracketLeft,
        Qt.Key_BracketRight,
        Qt.Key_A,
        Qt.Key_B,
        Qt.Key_C,
        Qt.Key_E,
        Qt.Key_H,
        Qt.Key_M,
        Qt.Key_X,
        Qt.Key_F,
        Qt.Key_1,
        Qt.Key_2,
        Qt.Key_Backslash,
        Qt.Key_QuoteLeft,
        Qt.Key_Delete,
        Qt.Key_Backspace,
    }
)


class _PsdExportWorker(QtCore.QObject):
    """Background worker for non-blocking layered PSD export."""

    finished = Signal(bool, str, int)  # ok, path, layer_count

    def __init__(self, path: str, base_img: QtGui.QImage, layers: List[EditLayer]) -> None:
        super().__init__()
        self._path = path
        self._base_img = base_img
        self._layers = layers

    @Slot()
    def run(self) -> None:
        ok = export_layers_to_psd(
            self._path,
            self._base_img,
            self._layers,
            flattened_override=None,
        )
        self.finished.emit(bool(ok), self._path, len(self._layers) + 1)


class ReferenceListWidget(QtWidgets.QListWidget):
    """Drag-and-drop list widget for mood/material reference images."""

    files_dropped = QtCore.Signal(list)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setIconSize(QtCore.QSize(dp(36), dp(36)))
        self.setMaximumHeight(dp(96))

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        if event.mimeData().hasUrls():
            paths = []
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local and os.path.splitext(local)[1].lower() in _REF_EXT_TO_MIME:
                    paths.append(local)
            if paths:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


def _compact_combo(combo: QtWidgets.QComboBox) -> QtWidgets.QComboBox:
    combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(6)
    combo.setMinimumWidth(dp(40))
    combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    return combo


def _equal_btns(*buttons: QtWidgets.QPushButton) -> None:
    for b in buttons:
        b.setMinimumWidth(dp(0))
        b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)


class _FlowLayout(QtWidgets.QLayout):
    """Responsive wrapping layout so toolbar rows and edit chips wrap cleanly on narrow windows."""

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        h_spacing: int = 5,
        v_spacing: int = 4,
    ) -> None:
        super().__init__(parent)
        self._items: List[QtWidgets.QLayoutItem] = []
        self._h_space = max(0, dp(h_spacing))
        self._v_space = max(0, dp(v_spacing))

    def addItem(self, item: QtWidgets.QLayoutItem) -> None:
        self._items.append(item)

    def addSpacing(self, size: int) -> None:
        self.addItem(QtWidgets.QSpacerItem(max(0, dp(size)), 1))

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QtWidgets.QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Optional[QtWidgets.QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations() if hasattr(Qt, "Orientations") else Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QtCore.QRect(0, 0, max(1, int(width)), 0), test_only=True)

    def setGeometry(self, rect: QtCore.QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSize()

    def minimumSize(self) -> QtCore.QSize:
        size = QtCore.QSize(0, 0)
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QtCore.QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        row_items: List[Tuple[QtWidgets.QLayoutItem, int, QtCore.QSize]] = []

        def _flush_row(row_y: int, row_height: int) -> None:
            if test_only or not row_items:
                return
            for it, ix, isz in row_items:
                iy = row_y + max(0, (row_height - isz.height()) // 2)
                it.setGeometry(QtCore.QRect(QtCore.QPoint(ix, iy), isz))

        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            sz = item.sizeHint()
            next_x = x + sz.width() + self._h_space
            if next_x - self._h_space > eff.right() + 1 and line_h > 0:
                _flush_row(y, line_h)
                row_items.clear()
                x = eff.x()
                y = y + line_h + self._v_space
                next_x = x + sz.width() + self._h_space
                line_h = 0
            row_items.append((item, x, sz))
            x = next_x
            line_h = max(line_h, sz.height())

        _flush_row(y, line_h)
        return (y + line_h - rect.y()) + m.bottom()


class _PromptResizeHandle(QtWidgets.QFrame):
    """Sleek draggable vertical resize handle for the Prompt text box."""

    def __init__(
        self,
        target: QtWidgets.QPlainTextEdit,
        min_height: int = 68,
        max_height: int = 420,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._target = target
        self._min_h = dp(min_height)
        self._max_h = dp(max_height)
        self._dragging = False
        self._start_y = 0
        self._start_h = target.height()

        self.setObjectName("PromptResizeHandle")
        self.setFixedHeight(dp(10))
        self.setCursor(Qt.SplitVCursor)
        self.setToolTip("Drag up or down to resize Prompt box")

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 3, 0, 3)
        lay.addStretch(1)
        grip = QtWidgets.QFrame(self)
        grip.setObjectName("PromptResizeGrip")
        grip.setFixedSize(dp(36), dp(3))
        lay.addWidget(grip)
        lay.addStretch(1)

    def set_target_height(self, height: int) -> int:
        clamped = max(self._min_h, min(self._max_h, int(height)))
        self._target.setFixedHeight(clamped)
        return clamped

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._start_y = int(event.globalPosition().y() if hasattr(event, "globalPosition") else event.globalY())
            self._start_h = self._target.height() or self._target.minimumHeight()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._dragging:
            cur_y = int(event.globalPosition().y() if hasattr(event, "globalPosition") else event.globalY())
            self.set_target_height(self._start_h + (cur_y - self._start_y))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.LeftButton:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class PortalAIWindow(QtWidgets.QMainWindow):
    """Main Portal AI window with Left Controls, Center Preview/Mask, and Right History/Layers."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        self._app_filter_installed: bool = False
        super().__init__(parent)
        self._loading_ui = True
        self.config = PortalAIConfig()
        set_user_scale_override(self.config.ui_scale)
        self._applied_ui_scale: float = ui_scale()

        self.setWindowTitle(f"Portal AI  v{__version__}")
        self.resize(dp(1360), dp(860))
        self.setMinimumSize(dp(860), dp(600))
        self.setFocusPolicy(Qt.ClickFocus)
        self.setProperty("NoMaxAccelerators", True)
        try:
            import qtmax  # type: ignore

            qtmax.DisableMaxAcceleratorsOnFocus(self, True)
        except Exception:
            pass
        self.setStyleSheet(get_dark_stylesheet())

        self._cache_root = get_default_cache_root()
        os.makedirs(self._cache_root, exist_ok=True)
        self._history_manager = HistoryManager(
            self.config.output_folder,
            self._cache_root,
            max_cached_inputs=(self.config.max_cached_inputs or None),
        )

        self._raw_input_img: Optional[QtGui.QImage] = None
        self._alpha_input_img: Optional[QtGui.QImage] = None
        self._composed_input_img: Optional[QtGui.QImage] = None
        self._result_img: Optional[QtGui.QImage] = None
        self._last_raw_result_img: Optional[QtGui.QImage] = None
        self._last_raw_crop_rect: Optional[QtCore.QRect] = None
        self._last_raw_crop_base_size: Optional[QtCore.QSize] = None
        self._current_result_path: str = ""
        self._current_input_size: tuple[int, int] = (0, 0)
        self._last_grab_channel: str = "Current VFB view"
        self._last_interaction_id: str = ""
        self._last_gflow_media_id: str = ""
        self._last_gflow_project_id: str = ""
        self._reference_paths: List[str] = []

        # Non-destructive Edit Layers (bottom-to-top order)
        self._layers: List[EditLayer] = []
        self._layer_base_img: Optional[QtGui.QImage] = None
        self._layers_synced_to_input: bool = False
        self._next_layer_id: int = 1
        self._layers_dirty: bool = False
        self._result_is_proxy: bool = False
        self._syncing_layer_ui: bool = False
        self._editing_mask_layer_id: Optional[int] = None
        self._suppress_live_mask_recomp: bool = False
        self._history_filter_mode: str = "all"  # "all" | "starred" | "layers"
        self._thumb_icon_cache: Dict[str, QtGui.QIcon] = {}
        self._status_is_error: Optional[bool] = None
        self._grabbing: bool = False

        # Queued multi-edit operations for one-shot Nano Banana 3 generation
        self._edit_queue: List[PendingEditOp] = []
        self._last_edit_queue: List[PendingEditOp] = []
        self._queue_target_mode: str = "input"
        self._last_edit_target_mode: str = "input"
        self._next_edit_op_id: int = 1
        self._editing_op_id: Optional[int] = None
        self._edit_queue_undo_stack: List[Tuple[str, List[PendingEditOp]]] = []
        self._edit_queue_redo_stack: List[Tuple[str, List[PendingEditOp]]] = []
        self._camera_batch_lock_ref_active: bool = False
        self._edit_chip_buttons: Dict[int, QtWidgets.QPushButton] = {}
        self._batch_dialog: Optional[BatchQueueDialog] = None
        self._vp_color_pass_img: Optional[QtGui.QImage] = None
        self._vp_objid_pass_img: Optional[QtGui.QImage] = None
        self._contour_dialog: Optional[ContourSettingsDialog] = None

        self._session_spend_usd: float = 0.0
        self._job_queue: List[Dict[str, Any]] = []
        self._active_job: Optional[Dict[str, Any]] = None
        self._queue_records: List[Dict[str, Any]] = []
        self._retry_payloads: Dict[str, Dict[str, Any]] = {}
        self._next_job_seq: int = 1
        self._next_batch_seq: int = 1
        self._queue_paused: bool = False
        self._cancel_all_requested: bool = False
        self._camera_batch_locked_refs: Dict[str, Tuple[bytes, str]] = {}
        self._camera_batch_locked_origin: Dict[str, str] = {}
        self._batch_input_cache_paths: Dict[str, str] = {}
        self._camera_batch_locked_ref_payload: Optional[Tuple[bytes, str]] = None
        self._camera_batch_locked_origin_cam: str = ""
        self._batch_input_cache_path: str = ""
        self._total_jobs: int = 0
        self._completed_jobs: int = 0
        self._failed_jobs: int = 0
        self._cancel_event: Optional[threading.Event] = None
        self._job_start_time: float = 0.0
        self._update_thread: Optional[QtCore.QThread] = None
        self._update_worker: Optional[UpdateCheckWorker] = None
        self._latest_release: Optional[ReleaseInfo] = None
        self._manual_update_check: bool = False

        self._elapsed_timer = QtCore.QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._on_elapsed_tick)

        self._save_debounce_timer = QtCore.QTimer(self)
        self._save_debounce_timer.setSingleShot(True)
        self._save_debounce_timer.setInterval(500)
        self._save_debounce_timer.timeout.connect(self.config.save)

        self._contour_recomposite_timer = QtCore.QTimer(self)
        self._contour_recomposite_timer.setSingleShot(True)
        self._contour_recomposite_timer.setInterval(40)
        self._contour_recomposite_timer.timeout.connect(
            self._apply_live_contour_recomposite
        )

        self._layer_recomp_timer = QtCore.QTimer(self)
        self._layer_recomp_timer.setSingleShot(True)
        self._layer_recomp_timer.setInterval(60)
        self._layer_recomp_timer.timeout.connect(self._on_debounced_layer_recomposite)

        self._layer_settle_timer = QtCore.QTimer(self)
        self._layer_settle_timer.setSingleShot(True)
        self._layer_settle_timer.setInterval(250)
        self._layer_settle_timer.timeout.connect(self._on_layer_slider_released)

        self._hist_search_timer = QtCore.QTimer(self)
        self._hist_search_timer.setSingleShot(True)
        self._hist_search_timer.setInterval(150)
        self._hist_search_timer.timeout.connect(self._apply_history_filters_inplace)

        self._worker_thread: Optional[QtCore.QThread] = None
        self._worker: Optional[GeminiWorker] = None
        self._enhance_thread: Optional[QtCore.QThread] = None
        self._enhance_worker: Optional[PromptEnhanceWorker] = None
        self._psd_thread: Optional[QtCore.QThread] = None
        self._psd_worker: Optional[_PsdExportWorker] = None
        self._prompt_before_enhance: Optional[str] = None
        self._pending_prompt_before_enhance: Optional[str] = None

        self._build_ui()
        self._load_state_into_ui()
        self._loading_ui = False
        self._prune_temp_cache_files()
        self._restore_last_grab()
        self._refresh_history_list()
        self._update_cost_label()
        self._startup_update_timer = QtCore.QTimer(self)
        self._startup_update_timer.setSingleShot(True)
        self._startup_update_timer.setInterval(1500)
        self._startup_update_timer.timeout.connect(self._maybe_check_for_updates_on_startup)
        self._startup_update_timer.start()

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)

        main_layout = QtWidgets.QHBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 6)
        main_layout.setSpacing(6)

        self._saved_left_width: int = dp(332)
        self._saved_right_width: int = dp(286)

        self.main_splitter = QtWidgets.QSplitter(Qt.Horizontal)
        self.main_splitter.setChildrenCollapsible(True)
        self.main_splitter.setHandleWidth(4)

        self.left_sidebar = self._build_left_sidebar()
        center_widget = QtWidgets.QWidget()
        center_widget.setLayout(self._build_center_preview())
        center_widget.setMinimumWidth(dp(340))
        self.right_tabs = self._build_right_tabs()

        self.main_splitter.addWidget(self.left_sidebar)
        self.main_splitter.addWidget(center_widget)
        self.main_splitter.addWidget(self.right_tabs)
        self.main_splitter.setCollapsible(0, True)
        self.main_splitter.setCollapsible(1, False)
        self.main_splitter.setCollapsible(2, True)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([dp(332), dp(760), dp(286)])
        self.main_splitter.splitterMoved.connect(self._on_splitter_moved)

        main_layout.addWidget(self.main_splitter, 1)

        sb = self.statusBar()
        sb.setSizeGripEnabled(True)
        self._set_status("Ready.")
        self._setup_shortcuts()

    def _build_left_sidebar(self) -> QtWidgets.QScrollArea:
        left_scroll = QtWidgets.QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        left_scroll.setMinimumWidth(dp(260))
        left_scroll.setMaximumWidth(dp(520))

        left_container = QtWidgets.QWidget()
        left_container.setObjectName("CentralRoot")
        left_container.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred
        )
        left_layout = QtWidgets.QVBoxLayout(left_container)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.setSpacing(8)

        # 1. API Provider & Key Section
        self.api_section = CollapsibleSection(
            "API Key", expanded=self.config.api_section_expanded
        )
        self.api_section.toggled.connect(self._on_api_section_toggled)
        api_body = self.api_section.body_layout()

        prov_row = QtWidgets.QHBoxLayout()
        prov_row.setSpacing(6)
        prov_lbl = QtWidgets.QLabel("Provider")
        prov_lbl.setObjectName("MutedLabel")
        prov_lbl.setFixedWidth(dp(52))
        prov_row.addWidget(prov_lbl)
        self.provider_combo = _compact_combo(QtWidgets.QComboBox())
        for prov_id, prov_label in SUPPORTED_PROVIDERS:
            self.provider_combo.addItem(prov_label, prov_id)
        self.provider_combo.setToolTip("Select API backend: Gemini API, RunningHub, or Antigravity CLI (Pro)")
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        prov_row.addWidget(self.provider_combo, 1)
        api_body.addLayout(prov_row)

        self.api_key_controls_widget = QtWidgets.QWidget()
        ak_lay = QtWidgets.QVBoxLayout(self.api_key_controls_widget)
        ak_lay.setContentsMargins(0, 0, 0, 0)
        ak_lay.setSpacing(5)

        key_top_row = QtWidgets.QHBoxLayout()
        self.api_key_label = QtWidgets.QLabel("Gemini API:")
        key_top_row.addWidget(self.api_key_label)
        self.show_key_btn = QtWidgets.QPushButton("Show")
        self.show_key_btn.setObjectName("GhostBtn")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.setFixedWidth(dp(56))
        self.show_key_btn.toggled.connect(self._on_toggle_show_key)
        key_top_row.addStretch(1)
        key_top_row.addWidget(self.show_key_btn)
        ak_lay.addLayout(key_top_row)

        self.api_key_edit = QtWidgets.QLineEdit()
        self.api_key_edit.setMinimumWidth(dp(0))
        self.api_key_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.api_key_edit.setPlaceholderText("Paste Gemini API key...")
        ak_lay.addWidget(self.api_key_edit)

        key_btn_row = QtWidgets.QHBoxLayout()
        key_btn_row.setSpacing(6)
        self.save_key_btn = QtWidgets.QPushButton("Save Key")
        self.remove_key_btn = QtWidgets.QPushButton("Remove")
        _equal_btns(self.save_key_btn, self.remove_key_btn)
        self.save_key_btn.clicked.connect(self._on_save_key)
        self.remove_key_btn.clicked.connect(self._on_remove_key)
        key_btn_row.addWidget(self.save_key_btn)
        key_btn_row.addWidget(self.remove_key_btn)
        ak_lay.addLayout(key_btn_row)
        api_body.addWidget(self.api_key_controls_widget)

        self.agy_status_label = QtWidgets.QLabel("")
        self.agy_status_label.setWordWrap(True)
        self.agy_status_label.setStyleSheet(scale_qss("color: #6ee7b7; font-size: 11px;"))
        self.agy_status_label.setVisible(False)
        api_body.addWidget(self.agy_status_label)

        left_layout.addWidget(self.api_section)

        # 2. Primary Generate Card
        gen_card = QtWidgets.QFrame()
        gen_card.setObjectName("SectionCard")
        gen_layout = QtWidgets.QVBoxLayout(gen_card)
        gen_layout.setContentsMargins(10, 10, 10, 10)
        gen_layout.setSpacing(7)

        prompt_hdr_row = QtWidgets.QHBoxLayout()
        prompt_hdr_row.setSpacing(4)
        gen_title = QtWidgets.QLabel("PROMPT & GENERATE")
        gen_title.setObjectName("SectionTitle")
        prompt_hdr_row.addWidget(gen_title)
        prompt_hdr_row.addStretch(1)
        self.clear_prompt_btn = QtWidgets.QPushButton("Clear")
        self.clear_prompt_btn.setObjectName("GhostBtn")
        self.clear_prompt_btn.setToolTip("Clear prompt box")
        self.clear_prompt_btn.clicked.connect(self._on_clear_prompt)
        self.save_preset_btn = QtWidgets.QPushButton("Save Preset...")
        self.save_preset_btn.setObjectName("GhostBtn")
        self.save_preset_btn.setToolTip("Save current prompt text as a new Custom preset")
        self.save_preset_btn.clicked.connect(self._on_save_prompt_as_preset)
        prompt_hdr_row.addWidget(self.clear_prompt_btn)
        prompt_hdr_row.addWidget(self.save_preset_btn)
        gen_layout.addLayout(prompt_hdr_row)

        self.prompt_edit = QtWidgets.QPlainTextEdit()
        self.prompt_edit.setMinimumWidth(dp(0))
        self.prompt_edit.setFixedHeight(dp(112))
        self.prompt_edit.setPlaceholderText(
            "Describe lighting, mood, or edits — or pick a Preset on the right..."
        )
        self.prompt_edit.textChanged.connect(self._on_prompt_text_changed)
        gen_layout.addWidget(self.prompt_edit)

        self.prompt_resize_handle = _PromptResizeHandle(self.prompt_edit)
        gen_layout.addWidget(self.prompt_resize_handle)

        enhance_row = QtWidgets.QHBoxLayout()
        enhance_row.setSpacing(6)
        self.enhance_prompt_btn = QtWidgets.QPushButton("✨ Enhance Prompt")
        self.enhance_prompt_btn.setObjectName("AccentToggle")
        self.enhance_prompt_btn.setToolTip(
            "Expand your prompt into detailed ArchViz prose using your scene, References, and active mask"
        )
        self.enhance_prompt_btn.clicked.connect(self._on_enhance_prompt)
        self.undo_enhance_btn = QtWidgets.QPushButton("Undo")
        self.undo_enhance_btn.setObjectName("GhostBtn")
        self.undo_enhance_btn.setFixedWidth(dp(54))
        self.undo_enhance_btn.setEnabled(False)
        self.undo_enhance_btn.setToolTip("Revert prompt back to your original text before AI Enhance")
        self.undo_enhance_btn.clicked.connect(self._on_undo_enhance_prompt)
        enhance_row.addWidget(self.enhance_prompt_btn, 1)
        enhance_row.addWidget(self.undo_enhance_btn)
        gen_layout.addLayout(enhance_row)

        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setSpacing(6)
        self.photoreal_btn = QtWidgets.QPushButton("Photorealism")
        self.photoreal_btn.setObjectName("AccentToggle")
        self.photoreal_btn.setCheckable(True)
        self.photoreal_btn.setToolTip(
            "Prepend a baseline architectural photography instruction before your prompt"
        )
        self.photoreal_btn.toggled.connect(self._on_photoreal_toggled)
        self.photoreal_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed
        )

        # Kept hidden for API/test backward-compatibility; Photorealism OFF already sends your exact prompt
        self.raw_prompt_btn = QtWidgets.QPushButton("Raw Prompt")
        self.raw_prompt_btn.setObjectName("AccentToggle")
        self.raw_prompt_btn.setCheckable(True)
        self.raw_prompt_btn.setVisible(False)
        self.raw_prompt_btn.toggled.connect(self._on_raw_prompt_toggled)
        mode_row.addWidget(self.photoreal_btn)
        gen_layout.addLayout(mode_row)

        model_row = QtWidgets.QHBoxLayout()
        model_row.setSpacing(6)
        m_lbl = QtWidgets.QLabel("Model")
        m_lbl.setObjectName("MutedLabel")
        m_lbl.setFixedWidth(dp(44))
        model_row.addWidget(m_lbl)
        self.model_combo = _compact_combo(QtWidgets.QComboBox())
        for model_id, label in models_for_provider(self.config.provider):
            self.model_combo.addItem(label, model_id)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        model_row.addWidget(self.model_combo, 1)
        gen_layout.addLayout(model_row)

        res_row = QtWidgets.QHBoxLayout()
        res_row.setSpacing(6)
        res_seg = QtWidgets.QFrame()
        res_seg.setObjectName("SegContainer")
        res_seg_lay = QtWidgets.QHBoxLayout(res_seg)
        res_seg_lay.setContentsMargins(3, 3, 3, 3)
        res_seg_lay.setSpacing(2)
        self.res_group = QtWidgets.QButtonGroup(self)
        self.res_1k = QtWidgets.QRadioButton("1K")
        self.res_2k = QtWidgets.QRadioButton("2K")
        self.res_4k = QtWidgets.QRadioButton("4K")
        self.res_8k = QtWidgets.QRadioButton("8K")
        self.res_8k.setToolTip("Native 8K output (Nano Banana 3 only)")
        for rb in (self.res_1k, self.res_2k, self.res_4k, self.res_8k):
            rb.setObjectName("SegRadio")
            self.res_group.addButton(rb)
            res_seg_lay.addWidget(rb)
            rb.toggled.connect(self._on_resolution_changed)
        res_row.addWidget(res_seg, 1)
        self.var_combo = QtWidgets.QComboBox()
        self.var_combo.setFixedWidth(dp(70))
        self.var_combo.addItem("1x", 1)
        self.var_combo.addItem("2x", 2)
        self.var_combo.addItem("4x", 4)
        self.var_combo.setToolTip("Number of variations to generate")
        self.var_combo.currentIndexChanged.connect(self._on_variations_changed)
        res_row.addWidget(self.var_combo)
        gen_layout.addLayout(res_row)

        self.nb3_opts_widget = QtWidgets.QWidget()
        nb3_row = QtWidgets.QHBoxLayout(self.nb3_opts_widget)
        nb3_row.setContentsMargins(0, 0, 0, 0)
        nb3_row.setSpacing(6)
        t_lbl = QtWidgets.QLabel("Think")
        t_lbl.setObjectName("MutedLabel")
        nb3_row.addWidget(t_lbl)
        self.thinking_combo = _compact_combo(QtWidgets.QComboBox())
        self.thinking_combo.addItem("Minimal", "minimal")
        self.thinking_combo.addItem("Medium", "medium")
        self.thinking_combo.addItem("High", "high")
        self.thinking_combo.setToolTip("Nano Banana 3 reasoning depth (High = best geometry & layout registration)")
        self.thinking_combo.currentIndexChanged.connect(self._on_thinking_level_changed)
        nb3_row.addWidget(self.thinking_combo, 1)

        b_lbl = QtWidgets.QLabel("BG")
        b_lbl.setObjectName("MutedLabel")
        nb3_row.addWidget(b_lbl)
        self.bg_mode_combo = _compact_combo(QtWidgets.QComboBox())
        self.bg_mode_combo.addItem("Auto", "auto")
        self.bg_mode_combo.addItem("Opaque", "opaque")
        self.bg_mode_combo.addItem("Transparent", "transparent")
        self.bg_mode_combo.setToolTip("Nano Banana 3 background mode (Transparent outputs RGBA PNG)")
        self.bg_mode_combo.currentIndexChanged.connect(self._on_background_mode_changed)
        nb3_row.addWidget(self.bg_mode_combo, 1)
        gen_layout.addWidget(self.nb3_opts_widget)

        chk_row = QtWidgets.QHBoxLayout()
        chk_row.setSpacing(8)
        self.pad_square_chk = QtWidgets.QCheckBox("Lock Alignment")
        self.pad_square_chk.setToolTip(
            "Pads minimally to the nearest supported aspect ratio to prevent zoom/crop drift "
            "(0% padding if your render already matches a standard ratio like 16:9)"
        )
        self.pad_square_chk.toggled.connect(self._on_pad_square_toggled)
        self.chain_turn_chk = QtWidgets.QCheckBox("Chain Turn")
        self.chain_turn_chk.setToolTip(
            "Continue from the previous Gemini interaction ID (enabled after a generation)"
        )
        self.chain_turn_chk.setEnabled(False)
        chk_row.addWidget(self.pad_square_chk)
        chk_row.addWidget(self.chain_turn_chk)
        chk_row.addStretch(1)
        gen_layout.addLayout(chk_row)

        act_row = QtWidgets.QHBoxLayout()
        act_row.setSpacing(6)
        self.generate_btn = QtWidgets.QPushButton("Generate AI")
        self.generate_btn.setObjectName("PrimaryButton")
        self.generate_btn.setMinimumWidth(dp(0))
        self.generate_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed
        )
        self.generate_btn.clicked.connect(self._on_generate_ai)
        self.batch_btn = QtWidgets.QPushButton("Batch...")
        self.batch_btn.setToolTip("Queue multiple saved presets & variations")
        self.batch_btn.clicked.connect(self._on_open_batch)
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_generation)
        act_row.addWidget(self.generate_btn, 1)
        act_row.addWidget(self.batch_btn)
        act_row.addWidget(self.cancel_btn)
        gen_layout.addLayout(act_row)

        # Compact live Queue strip (hidden when queue is idle)
        self.queue_strip = QtWidgets.QFrame()
        self.queue_strip.setObjectName("ActionStrip")
        qs_layout = QtWidgets.QHBoxLayout(self.queue_strip)
        qs_layout.setContentsMargins(8, 5, 6, 5)
        qs_layout.setSpacing(5)
        self.queue_strip_label = QtWidgets.QLabel("Queue: idle")
        self.queue_strip_label.setObjectName("MutedLabel")
        qs_layout.addWidget(self.queue_strip_label, 1)
        self._queue_icon_pause = make_queue_icon("pause", "#dcdce2")
        self._queue_icon_play = make_queue_icon("play", "#dcdce2")
        self._queue_icon_skip = make_queue_icon("skip", "#dcdce2")
        self.queue_strip_pause_btn = QtWidgets.QPushButton()
        self.queue_strip_pause_btn.setObjectName("IconBtn")
        self.queue_strip_pause_btn.setFixedSize(dp(26), dp(24))
        self.queue_strip_pause_btn.setIcon(self._queue_icon_pause)
        self.queue_strip_pause_btn.setIconSize(QtCore.QSize(dp(13), dp(13)))
        self.queue_strip_pause_btn.setToolTip("Pause / Resume render queue")
        self.queue_strip_pause_btn.clicked.connect(self._on_toggle_queue_pause)
        self.queue_strip_skip_btn = QtWidgets.QPushButton()
        self.queue_strip_skip_btn.setObjectName("IconBtn")
        self.queue_strip_skip_btn.setFixedSize(dp(26), dp(24))
        self.queue_strip_skip_btn.setIcon(self._queue_icon_skip)
        self.queue_strip_skip_btn.setIconSize(QtCore.QSize(dp(13), dp(13)))
        self.queue_strip_skip_btn.setToolTip("Skip active job and move to next queued job")
        self.queue_strip_skip_btn.clicked.connect(self._on_skip_current_job)
        self.queue_strip_open_btn = QtWidgets.QPushButton("Queue")
        self.queue_strip_open_btn.setObjectName("CompactBtn")
        self.queue_strip_open_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed
        )
        self.queue_strip_open_btn.setToolTip("Open the Render Queue panel")
        self.queue_strip_open_btn.clicked.connect(self._on_open_queue_tab)
        qs_layout.addWidget(self.queue_strip_pause_btn)
        qs_layout.addWidget(self.queue_strip_skip_btn)
        qs_layout.addWidget(self.queue_strip_open_btn)
        self.queue_strip.setVisible(False)
        gen_layout.addWidget(self.queue_strip)

        self.cost_label = QtWidgets.QLabel("Est: ~$0.05 | Session: $0.00")
        self.cost_label.setObjectName("StatusLabel")
        gen_layout.addWidget(self.cost_label)

        left_layout.addWidget(gen_card)

        # 3. Source Card
        src_card = QtWidgets.QFrame()
        src_card.setObjectName("SectionCard")
        src_layout = QtWidgets.QVBoxLayout(src_card)
        src_layout.setContentsMargins(10, 10, 10, 10)
        src_layout.setSpacing(7)

        src_title = QtWidgets.QLabel("SOURCE CAPTURE")
        src_title.setObjectName("SectionTitle")
        src_layout.addWidget(src_title)

        s_row = QtWidgets.QHBoxLayout()
        s_row.setSpacing(6)
        s_lbl = QtWidgets.QLabel("Source")
        s_lbl.setObjectName("MutedLabel")
        s_lbl.setFixedWidth(dp(44))
        s_row.addWidget(s_lbl)
        self.source_combo = _compact_combo(QtWidgets.QComboBox())
        self.source_combo.addItems(["V-Ray", "Corona", "Viewport"])
        self.source_combo.currentTextChanged.connect(self._on_source_changed)
        s_row.addWidget(self.source_combo, 1)
        src_layout.addLayout(s_row)

        c_row = QtWidgets.QHBoxLayout()
        c_row.setSpacing(6)
        c_lbl = QtWidgets.QLabel("Pass")
        c_lbl.setObjectName("MutedLabel")
        c_lbl.setFixedWidth(dp(44))
        c_row.addWidget(c_lbl)
        self.channel_combo = _compact_combo(QtWidgets.QComboBox())
        self.channel_combo.currentTextChanged.connect(self._on_channel_changed)
        c_row.addWidget(self.channel_combo, 1)
        self.contour_settings_btn = QtWidgets.QPushButton("⚙")
        self.contour_settings_btn.setFixedSize(dp(30), dp(30))
        self.contour_settings_btn.setStyleSheet(scale_qss("padding: 0px; font-size: 15px;"))
        self.contour_settings_btn.setToolTip("Contour & Viewport Capture Settings")
        self.contour_settings_btn.clicked.connect(self._on_open_contour_settings)
        c_row.addWidget(self.contour_settings_btn)
        src_layout.addLayout(c_row)

        cam_row = QtWidgets.QHBoxLayout()
        cam_row.setSpacing(5)
        cam_lbl = QtWidgets.QLabel("Cam")
        cam_lbl.setObjectName("MutedLabel")
        cam_lbl.setFixedWidth(dp(44))
        cam_row.addWidget(cam_lbl)
        self.camera_combo = _compact_combo(QtWidgets.QComboBox())
        self.camera_combo.setToolTip("Switch active 3ds Max viewport camera")
        self.camera_combo.currentIndexChanged.connect(self._on_camera_combo_changed)
        cam_row.addWidget(self.camera_combo, 1)
        self.refresh_cams_btn = QtWidgets.QPushButton("↻")
        self.refresh_cams_btn.setFixedSize(dp(28), dp(28))
        self.refresh_cams_btn.setStyleSheet(scale_qss("padding: 0px; font-size: 14px;"))
        self.refresh_cams_btn.setToolTip("Refresh 3ds Max scene cameras")
        self.refresh_cams_btn.clicked.connect(self._refresh_scene_cameras)
        cam_row.addWidget(self.refresh_cams_btn)
        self.batch_cams_btn = QtWidgets.QPushButton("Batch...")
        self.batch_cams_btn.setToolTip(
            "Batch render multiple 3ds Max cameras with Look-Lock style reference"
        )
        self.batch_cams_btn.clicked.connect(self._on_open_camera_batch)
        cam_row.addWidget(self.batch_cams_btn)
        src_layout.addLayout(cam_row)

        grab_row = QtWidgets.QHBoxLayout()
        grab_row.setSpacing(5)
        self.grab_btn = QtWidgets.QPushButton("Grab")
        self.grab_btn.setObjectName("AccentToggle")
        self.grab_btn.setChecked(True)
        self.load_file_btn = QtWidgets.QPushButton("Load...")
        self.load_file_btn.setToolTip("Load an image from your PC to use as Input")
        self.paste_input_btn = QtWidgets.QPushButton("Paste")
        self.paste_input_btn.setToolTip("Paste image from clipboard directly as Input (Ctrl+Shift+V)")
        _equal_btns(self.grab_btn, self.load_file_btn, self.paste_input_btn)
        self.grab_btn.clicked.connect(self._on_grab)
        self.load_file_btn.clicked.connect(self._on_load_input_file)
        self.paste_input_btn.clicked.connect(lambda: self._on_paste_clipboard_image(as_input=True))
        grab_row.addWidget(self.grab_btn)
        grab_row.addWidget(self.load_file_btn)
        grab_row.addWidget(self.paste_input_btn)
        src_layout.addLayout(grab_row)

        ch_btn_row = QtWidgets.QHBoxLayout()
        ch_btn_row.setSpacing(5)
        self.refresh_channels_btn = QtWidgets.QPushButton("Refresh")
        self.setup_passes_btn = QtWidgets.QPushButton("Setup Passes")
        self.setup_passes_btn.setToolTip(
            "Automatically add/enable SourceColor/Diffuse, AO, and WireColor render elements"
        )
        self.background_btn = QtWidgets.QPushButton("Sky BG")
        self.background_btn.setObjectName("AccentToggle")
        self.background_btn.setCheckable(True)
        self.background_btn.setToolTip(
            "OFF: keep sky transparent so AI invents sky (good for Diffuse/SourceColor).\n"
            "ON: send rendered sky pixels as opaque."
        )
        _equal_btns(self.refresh_channels_btn, self.setup_passes_btn, self.background_btn)
        self.refresh_channels_btn.clicked.connect(self._refresh_channels)
        self.setup_passes_btn.clicked.connect(self._on_setup_passes)
        self.background_btn.toggled.connect(self._on_background_toggled)
        ch_btn_row.addWidget(self.refresh_channels_btn)
        ch_btn_row.addWidget(self.setup_passes_btn)
        ch_btn_row.addWidget(self.background_btn)
        src_layout.addLayout(ch_btn_row)

        left_layout.addWidget(src_card)

        # 4. Multi-Reference Section
        self.refs_section = CollapsibleSection(
            "References (0)", expanded=self.config.refs_section_expanded
        )
        self.refs_section.toggled.connect(self._on_refs_section_toggled)
        refs_body = self.refs_section.body_layout()

        self.refs_list = ReferenceListWidget()
        self.refs_list.files_dropped.connect(self.add_reference_paths)
        self.refs_list.itemDoubleClicked.connect(self._on_preview_selected_ref)
        self.refs_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.refs_list.customContextMenuRequested.connect(self._on_refs_context_menu)
        refs_body.addWidget(self.refs_list)

        refs_btn_row = QtWidgets.QHBoxLayout()
        refs_btn_row.setSpacing(4)
        self.add_ref_btn = QtWidgets.QPushButton("Add...")
        self.paste_ref_btn = QtWidgets.QPushButton("Paste")
        self.paste_ref_btn.setToolTip("Paste image from clipboard as Reference (Ctrl+V)")
        self.remove_ref_btn = QtWidgets.QPushButton("Remove")
        self.clear_ref_btn = QtWidgets.QPushButton("Clear")
        _equal_btns(self.add_ref_btn, self.paste_ref_btn, self.remove_ref_btn, self.clear_ref_btn)
        self.add_ref_btn.clicked.connect(self._on_add_ref)
        self.paste_ref_btn.clicked.connect(lambda: self._on_paste_clipboard_image(as_input=False))
        self.remove_ref_btn.clicked.connect(self._on_remove_ref)
        self.clear_ref_btn.clicked.connect(self._on_clear_refs)
        refs_btn_row.addWidget(self.add_ref_btn)
        refs_btn_row.addWidget(self.paste_ref_btn)
        refs_btn_row.addWidget(self.remove_ref_btn)
        refs_btn_row.addWidget(self.clear_ref_btn)
        refs_body.addLayout(refs_btn_row)

        left_layout.addWidget(self.refs_section)

        # 5. Output Section (collapsible to reduce clutter)
        self.output_section = CollapsibleSection("Output", expanded=False)
        out_layout = self.output_section.body_layout()

        out_lbl = QtWidgets.QLabel("Save folder")
        out_lbl.setObjectName("MutedLabel")
        out_layout.addWidget(out_lbl)
        self.folder_combo = _compact_combo(QtWidgets.QComboBox())
        self.folder_combo.activated.connect(self._on_folder_activated)
        out_layout.addWidget(self.folder_combo)

        out_row2 = QtWidgets.QHBoxLayout()
        out_row2.setSpacing(6)
        bn_lbl = QtWidgets.QLabel("Name")
        bn_lbl.setObjectName("MutedLabel")
        out_row2.addWidget(bn_lbl)
        self.base_name_edit = QtWidgets.QLineEdit()
        self.base_name_edit.setMinimumWidth(dp(0))
        self.base_name_edit.editingFinished.connect(self._on_base_name_changed)
        out_row2.addWidget(self.base_name_edit, 1)
        self.open_loc_btn = QtWidgets.QPushButton("Open")
        self.open_loc_btn.setToolTip("Open output folder in Explorer")
        self.open_loc_btn.clicked.connect(self._on_open_location)
        out_row2.addWidget(self.open_loc_btn)
        out_layout.addLayout(out_row2)

        left_layout.addWidget(self.output_section)

        footer = QtWidgets.QLabel(f"Portal AI  v{__version__}")
        footer.setAlignment(Qt.AlignCenter)
        footer.setStyleSheet(scale_qss("color: #71717a; font-size: 11px; padding: 4px 0;"))
        left_layout.addWidget(footer)

        left_layout.addStretch(1)
        left_scroll.setWidget(left_container)
        return left_scroll

    def _build_center_preview(self) -> QtWidgets.QVBoxLayout:
        center_col = QtWidgets.QVBoxLayout()
        center_col.setContentsMargins(0, 0, 0, 0)
        center_col.setSpacing(6)

        def _vdiv() -> QtWidgets.QFrame:
            d = QtWidgets.QFrame()
            d.setObjectName("VDivider")
            d.setFixedHeight(dp(18))
            return d

        top_bar = QtWidgets.QFrame()
        top_bar.setObjectName("TopBar")
        toolbar1 = QtWidgets.QHBoxLayout(top_bar)
        toolbar1.setContentsMargins(8, 6, 8, 6)
        toolbar1.setSpacing(6)

        self.toggle_left_panel_btn = QtWidgets.QPushButton("◀")
        self.toggle_left_panel_btn.setObjectName("GhostBtn")
        self.toggle_left_panel_btn.setFixedWidth(dp(28))
        self.toggle_left_panel_btn.setToolTip("Collapse / Expand Left Controls Panel")
        self.toggle_left_panel_btn.clicked.connect(self._on_toggle_left_panel)
        toolbar1.addWidget(self.toggle_left_panel_btn)

        view_seg = QtWidgets.QFrame()
        view_seg.setObjectName("SegContainer")
        view_seg_lay = QtWidgets.QHBoxLayout(view_seg)
        view_seg_lay.setContentsMargins(3, 3, 3, 3)
        view_seg_lay.setSpacing(2)
        self.view_mode_group = QtWidgets.QButtonGroup(self)
        self.radio_input = QtWidgets.QRadioButton("Input")
        self.radio_result = QtWidgets.QRadioButton("Result")
        for rb in (self.radio_input, self.radio_result):
            rb.setObjectName("SegRadio")
            rb.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
            self.view_mode_group.addButton(rb)
            view_seg_lay.addWidget(rb)
        self.radio_input.setChecked(True)
        self.radio_input.clicked.connect(self._on_radio_input_clicked)
        self.radio_result.clicked.connect(self._on_radio_result_clicked)
        toolbar1.addWidget(view_seg)

        self.new_result_pill_btn = QtWidgets.QPushButton("✦ New Result ready")
        self.new_result_pill_btn.setObjectName("PrimaryButton")
        self.new_result_pill_btn.setVisible(False)
        self.new_result_pill_btn.setToolTip(
            "A newly generated Result is ready — click to exit History preview and view it"
        )
        self.new_result_pill_btn.clicked.connect(self._on_jump_to_latest_result)
        toolbar1.addWidget(self.new_result_pill_btn)

        self.ab_btn = QtWidgets.QPushButton("A|B")
        self.ab_btn.setObjectName("AccentToggle")
        self.ab_btn.setCheckable(True)
        self.ab_btn.toggled.connect(self._on_ab_toggled)
        toolbar1.addWidget(self.ab_btn)

        self.align_check_btn = QtWidgets.QPushButton("Ghost")
        self.align_check_btn.setObjectName("AccentToggle")
        self.align_check_btn.setCheckable(True)
        self.align_check_btn.setToolTip(
            "Cycle alignment overlay independently of A|B: Ghost 50% → Diff |A - B| → Off"
        )
        self.align_check_btn.clicked.connect(self._on_cycle_align_overlay)
        toolbar1.addWidget(self.align_check_btn)

        toolbar1.addWidget(_vdiv())

        self.mask_toggle_btn = QtWidgets.QPushButton("Mask")
        self.mask_toggle_btn.setObjectName("AccentToggle")
        self.mask_toggle_btn.setCheckable(True)
        self.mask_toggle_btn.setToolTip("Toggle mask painting tools and red overlay")
        self.mask_toggle_btn.toggled.connect(self._on_mask_toggled)
        toolbar1.addWidget(self.mask_toggle_btn)

        self.edit_tools_toggle_btn = QtWidgets.QPushButton("Edit")
        self.edit_tools_toggle_btn.setObjectName("AccentToggle")
        self.edit_tools_toggle_btn.setCheckable(True)
        self.edit_tools_toggle_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Minimum, QtWidgets.QSizePolicy.Fixed
        )
        self.edit_tools_toggle_btn.setToolTip(
            "Nano Banana 3 Edit Studio: Analyze & Click, Box, Move/Resize/Flip/Rotate, Queue Multiple Edits, Cutout, Layers, Maps & 8K"
        )
        self.edit_tools_toggle_btn.toggled.connect(self._on_edit_tools_toggled)
        toolbar1.addWidget(self.edit_tools_toggle_btn)

        toolbar1.addStretch(1)

        self.fit_btn = QtWidgets.QPushButton("Fit")
        self.fit_btn.setObjectName("GhostBtn")
        self.fit_btn.clicked.connect(lambda: self.preview_canvas.fit_to_view())
        toolbar1.addWidget(self.fit_btn)

        self.zoom_100_btn = QtWidgets.QPushButton("100%")
        self.zoom_100_btn.setObjectName("GhostBtn")
        self.zoom_100_btn.clicked.connect(lambda: self.preview_canvas.zoom_100())
        toolbar1.addWidget(self.zoom_100_btn)

        self.zoom_label = QtWidgets.QLabel("100%")
        self.zoom_label.setObjectName("StatusLabel")
        self.zoom_label.setFixedWidth(dp(46))
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_label.setToolTip("Current preview zoom percentage")
        toolbar1.addWidget(self.zoom_label)

        self.update_pill_btn = QtWidgets.QPushButton("↑ Update")
        self.update_pill_btn.setObjectName("CompactBtn")
        self.update_pill_btn.setVisible(False)
        self.update_pill_btn.setToolTip("A newer version of Portal AI is available on GitHub")
        self.update_pill_btn.clicked.connect(self._on_open_update_dialog)
        toolbar1.addWidget(self.update_pill_btn)

        self.settings_btn = QtWidgets.QPushButton("⚙")
        self.settings_btn.setObjectName("GhostBtn")
        self.settings_btn.setFixedSize(dp(30), dp(30))
        self.settings_btn.setStyleSheet(scale_qss("padding: 0px; font-size: 15px;"))
        self.settings_btn.setToolTip("Portal AI Settings (Auto-Grab, Save Size, Notifications, Cache)")
        self.settings_btn.clicked.connect(self._on_open_settings_dialog)
        toolbar1.addWidget(self.settings_btn)

        self.shortcuts_btn = QtWidgets.QPushButton("?")
        self.shortcuts_btn.setObjectName("GhostBtn")
        self.shortcuts_btn.setFixedWidth(dp(30))
        self.shortcuts_btn.setToolTip("Keyboard Shortcuts")
        self.shortcuts_btn.clicked.connect(self._on_show_shortcuts_dialog)
        toolbar1.addWidget(self.shortcuts_btn)

        self.toggle_right_panel_btn = QtWidgets.QPushButton("▶")
        self.toggle_right_panel_btn.setObjectName("GhostBtn")
        self.toggle_right_panel_btn.setFixedWidth(dp(30))
        self.toggle_right_panel_btn.setToolTip("Collapse / Expand Right Panel (History / Layers / Presets)")
        self.toggle_right_panel_btn.clicked.connect(self._on_toggle_right_panel)
        toolbar1.addWidget(self.toggle_right_panel_btn)
        center_col.addWidget(top_bar)

        action_strip = QtWidgets.QFrame()
        action_strip.setObjectName("ActionStrip")
        toolbar2 = _FlowLayout(action_strip, h_spacing=5, v_spacing=5)
        toolbar2.setContentsMargins(8, 5, 8, 5)

        self.use_result_btn = QtWidgets.QPushButton("→ Input")
        self.use_result_btn.setToolTip("Promote current Result to Input for iterative refinement")
        self.use_result_btn.clicked.connect(self._on_use_result_as_input)
        toolbar2.addWidget(self.use_result_btn)

        self.result_to_ref_btn = QtWidgets.QPushButton("→ Ref")
        self.result_to_ref_btn.setToolTip(
            "Add current Result to References to lock this look & mood for other camera shots"
        )
        self.result_to_ref_btn.clicked.connect(self._on_use_result_as_reference)
        toolbar2.addWidget(self.result_to_ref_btn)

        self.upscale_4k_btn = QtWidgets.QPushButton("Upscale ▾")
        self.upscale_4k_btn.setToolTip(
            "Upscale current Result on demand (2K / 4K / 8K — supports Google Flow gflow 2K/4K, RunningHub NB3 upsample, and Gemini API)"
        )
        upscale_menu = QtWidgets.QMenu(self.upscale_4k_btn)
        upscale_menu.addAction("Upscale 2K", lambda: self._on_upscale_target("2K"))
        upscale_menu.addAction("Upscale 4K", lambda: self._on_upscale_target("4K"))
        upscale_menu.addAction("Upscale 8K (Nano Banana 3)", self._on_upscale_8k)
        self.upscale_4k_btn.setMenu(upscale_menu)
        toolbar2.addWidget(self.upscale_4k_btn)

        self.send_vfb_btn = QtWidgets.QPushButton("Send to VFB")
        self.send_vfb_btn.clicked.connect(self._on_send_to_vfb)
        toolbar2.addWidget(self.send_vfb_btn)

        toolbar2.addWidget(_vdiv())

        self.save_result_btn = QtWidgets.QPushButton("Save...")
        self.save_result_btn.clicked.connect(self._on_save_result_as)
        toolbar2.addWidget(self.save_result_btn)

        self.copy_result_btn = QtWidgets.QPushButton("Copy")
        self.copy_result_btn.setToolTip("Copy current Result image to clipboard (Ctrl+C)")
        self.copy_result_btn.clicked.connect(self._on_copy_result_to_clipboard)
        toolbar2.addWidget(self.copy_result_btn)

        self.save_history_btn = QtWidgets.QPushButton("+ History")
        self.save_history_btn.setToolTip(
            "Save current edited/feathered Result as a new History entry"
        )
        self.save_history_btn.clicked.connect(self._on_save_to_history)
        toolbar2.addWidget(self.save_history_btn)

        size_seg = QtWidgets.QFrame()
        size_seg.setObjectName("SegContainer")
        size_seg_lay = QtWidgets.QHBoxLayout(size_seg)
        size_seg_lay.setContentsMargins(2, 2, 2, 2)
        size_seg_lay.setSpacing(2)
        self.save_size_group = QtWidgets.QButtonGroup(self)
        self.radio_original_size = QtWidgets.QRadioButton("Original")
        self.radio_original_size.setToolTip("Export at full AI-generated resolution")
        self.radio_render_size = QtWidgets.QRadioButton("Render")
        self.radio_render_size.setToolTip("Scale exported result to match Input render dimensions")
        for rb in (self.radio_original_size, self.radio_render_size):
            rb.setObjectName("SegRadio")
            self.save_size_group.addButton(rb)
            size_seg_lay.addWidget(rb)
        self.radio_original_size.toggled.connect(self._on_save_size_changed)
        self.radio_render_size.toggled.connect(self._on_save_size_changed)
        size_seg.setVisible(False)
        toolbar2.addWidget(size_seg)

        # Conditional 2-Row Compact Mask Sub-Bar (never clips at 1020px)
        self.mask_bar = QtWidgets.QFrame()
        self.mask_bar.setObjectName("MaskBar")
        self.mask_bar.setVisible(False)
        mb_outer = QtWidgets.QVBoxLayout(self.mask_bar)
        mb_outer.setContentsMargins(6, 4, 6, 4)
        mb_outer.setSpacing(4)

        mb_row1 = _FlowLayout(h_spacing=6, v_spacing=4)
        mb_row1.setContentsMargins(0, 0, 0, 0)
        self.brush_btn = QtWidgets.QPushButton("Brush")
        self.brush_btn.setObjectName("AccentToggle")
        self.brush_btn.setCheckable(True)
        self.brush_btn.setChecked(True)
        self.erase_btn = QtWidgets.QPushButton("Erase")
        self.erase_btn.setObjectName("AccentToggle")
        self.erase_btn.setCheckable(True)
        self.show_mask_btn = QtWidgets.QPushButton("Show Mask")
        self.show_mask_btn.setObjectName("AccentToggle")
        self.show_mask_btn.setCheckable(True)
        self.show_mask_btn.setChecked(True)
        self.show_mask_btn.setMinimumWidth(dp(104))
        self.show_mask_btn.setToolTip("Show/hide red mask overlay while keeping the mask active")
        self.brush_btn.clicked.connect(lambda: self._select_mask_tool(False))
        self.erase_btn.clicked.connect(lambda: self._select_mask_tool(True))
        self.show_mask_btn.toggled.connect(self._on_show_mask_toggled)
        mb_row1.addWidget(self.brush_btn)
        mb_row1.addWidget(self.erase_btn)
        mb_row1.addWidget(self.show_mask_btn)

        self.wirecolor_btn = QtWidgets.QPushButton("WireColor...")
        self.wirecolor_btn.clicked.connect(self._on_wirecolor_mask)
        self.mask_undo_btn = QtWidgets.QPushButton("Undo")
        self.mask_undo_btn.setEnabled(False)
        self.mask_undo_btn.setToolTip("Undo last mask stroke (Ctrl+Z)")
        self.mask_undo_btn.clicked.connect(lambda: self.preview_canvas.undo_mask())
        self.mask_redo_btn = QtWidgets.QPushButton("Redo")
        self.mask_redo_btn.setEnabled(False)
        self.mask_redo_btn.setToolTip("Redo mask stroke (Ctrl+Y)")
        self.mask_redo_btn.clicked.connect(lambda: self.preview_canvas.redo_mask())
        self.invert_mask_btn = QtWidgets.QPushButton("Invert")
        self.invert_mask_btn.clicked.connect(lambda: self.preview_canvas.invert_mask())
        self.clear_mask_btn = QtWidgets.QPushButton("Clear")
        self.clear_mask_btn.clicked.connect(lambda: self.preview_canvas.clear_mask())
        mb_row1.addWidget(self.wirecolor_btn)
        mb_row1.addWidget(self.mask_undo_btn)
        mb_row1.addWidget(self.mask_redo_btn)
        mb_row1.addWidget(self.invert_mask_btn)
        mb_row1.addWidget(self.clear_mask_btn)
        mb_outer.addLayout(mb_row1)

        mb_row2 = _FlowLayout(h_spacing=6, v_spacing=4)
        mb_row2.setContentsMargins(0, 0, 0, 0)
        mb_row2.addWidget(QtWidgets.QLabel("Brush Size:"))
        self.brush_size_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.brush_size_slider.setRange(5, 150)
        self.brush_size_slider.setValue(36)
        self.brush_size_slider.setFixedWidth(dp(100))
        self.brush_size_val_lbl = QtWidgets.QLabel("36 px")
        self.brush_size_val_lbl.setFixedWidth(dp(40))
        self.brush_size_slider.valueChanged.connect(self._on_brush_size_changed)
        mb_row2.addWidget(self.brush_size_slider)
        mb_row2.addWidget(self.brush_size_val_lbl)

        mb_row2.addSpacing(8)
        mb_row2.addWidget(QtWidgets.QLabel("Feather:"))
        self.feather_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.feather_slider.setRange(0, 20)
        self.feather_slider.setValue(5)
        self.feather_slider.setFixedWidth(dp(84))
        self.feather_slider.setToolTip(
            "Feather width as a percentage of the selection size (5–10% recommended — scales automatically from 1K to 12K)"
        )
        self.feather_val_lbl = QtWidgets.QLabel("5%")
        self.feather_val_lbl.setFixedWidth(dp(36))
        self.feather_slider.valueChanged.connect(self._on_feather_slider_changed)
        mb_row2.addWidget(self.feather_slider)
        mb_row2.addWidget(self.feather_val_lbl)

        mb_row2.addSpacing(6)
        mb_row2.addWidget(QtWidgets.QLabel("Margin:"))
        self.crop_margin_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.crop_margin_slider.setRange(0, 80)
        self.crop_margin_slider.setValue(35)
        self.crop_margin_slider.setFixedWidth(dp(68))
        self.crop_margin_slider.setToolTip(
            "Context padding around the painted mask for the 1:1 cloud crop box"
        )
        self.crop_margin_val_lbl = QtWidgets.QLabel("35%")
        self.crop_margin_val_lbl.setFixedWidth(dp(34))
        self.crop_margin_slider.valueChanged.connect(self._on_crop_margin_changed)
        mb_row2.addWidget(self.crop_margin_slider)
        mb_row2.addWidget(self.crop_margin_val_lbl)
        self.mask_target_label = QtWidgets.QLabel("")
        self.mask_target_label.setStyleSheet("color: #b4b4bc; font-weight: 600;")
        mb_row2.addWidget(self.mask_target_label)
        mb_outer.addLayout(mb_row2)

        center_col.addWidget(self.mask_bar)

        # Conditional 2-Row Nano Banana 3 Interactive Edit Studio Bar
        self._recolor_hex: str = "#C46D4E"
        self.edit_bar = QtWidgets.QFrame()
        self.edit_bar.setObjectName("EditBar")
        self.edit_bar.setVisible(False)
        eb_outer = QtWidgets.QVBoxLayout(self.edit_bar)
        eb_outer.setContentsMargins(8, 6, 8, 6)
        eb_outer.setSpacing(6)

        eb_row1 = _FlowLayout(h_spacing=5, v_spacing=4)
        eb_row1.setContentsMargins(0, 0, 0, 0)
        self.edit_analyze_btn = QtWidgets.QPushButton("✦ Analyze")
        self.edit_analyze_btn.setObjectName("PrimaryButton")
        self.edit_analyze_btn.setToolTip(
            "Analyze scene objects with Nano Banana 3 so you can hover, click, and drag objects like Google Flow (~$0.03)"
        )
        self.edit_analyze_btn.clicked.connect(self._on_edit_analyze_scene)

        self.edit_segment_btn = QtWidgets.QPushButton("Click")
        self.edit_segment_btn.setObjectName("AccentToggle")
        self.edit_segment_btn.setCheckable(True)
        self.edit_segment_btn.setEnabled(False)
        self.edit_segment_btn.setToolTip(
            "Click any object to select & drag-move; Shift+Click to select multiple objects together; click another object to auto-queue"
        )
        self.edit_segment_btn.clicked.connect(
            lambda checked: self._select_edit_mode("segment" if checked else "none")
        )

        self.edit_box_btn = QtWidgets.QPushButton("Box")
        self.edit_box_btn.setObjectName("AccentToggle")
        self.edit_box_btn.setCheckable(True)
        self.edit_box_btn.setToolTip("Drag a red box around an object to Remove, Recolor, Replace, or Cutout")
        self.edit_box_btn.clicked.connect(lambda checked: self._select_edit_mode("box" if checked else "none"))

        self.edit_move_btn = QtWidgets.QPushButton("Move")
        self.edit_move_btn.setObjectName("AccentToggle")
        self.edit_move_btn.setCheckable(True)
        self.edit_move_btn.setToolTip("1) Drag red box around object  2) Drag it to new cyan target position  3) Click Apply Move")
        self.edit_move_btn.clicked.connect(lambda checked: self._select_edit_mode("move" if checked else "none"))

        self.edit_apply_move_btn = QtWidgets.QPushButton("+ Move")
        self.edit_apply_move_btn.setToolTip("Queue this Move / Resize / Flip / Rotate edit for the next generation")
        self.edit_apply_move_btn.clicked.connect(self._on_edit_apply_move)

        self.edit_flip_h_btn = QtWidgets.QPushButton("Flip H")
        self.edit_flip_h_btn.setObjectName("AccentToggle")
        self.edit_flip_h_btn.setCheckable(True)
        self.edit_flip_h_btn.setToolTip("Mirror selected object horizontally")
        self.edit_flip_h_btn.clicked.connect(self._on_edit_flip_h)

        self.edit_rot_ccw_btn = QtWidgets.QPushButton("⟲")
        self.edit_rot_ccw_btn.setFixedWidth(dp(32))
        self.edit_rot_ccw_btn.setToolTip("Rotate selected object -15°")
        self.edit_rot_ccw_btn.clicked.connect(lambda: self._on_edit_rotate_delta(-15))

        self.edit_rot_reset_btn = QtWidgets.QPushButton("0°")
        self.edit_rot_reset_btn.setObjectName("GhostBtn")
        self.edit_rot_reset_btn.setToolTip("Reset object rotation & flip")
        self.edit_rot_reset_btn.clicked.connect(self._on_edit_rotate_reset)

        self.edit_rot_cw_btn = QtWidgets.QPushButton("⟳")
        self.edit_rot_cw_btn.setFixedWidth(dp(32))
        self.edit_rot_cw_btn.setToolTip("Rotate selected object +15°")
        self.edit_rot_cw_btn.clicked.connect(lambda: self._on_edit_rotate_delta(15))

        self.edit_clear_btn = QtWidgets.QPushButton("Clear")
        self.edit_clear_btn.setObjectName("GhostBtn")
        self.edit_clear_btn.setToolTip("Clear active red/cyan selection box")
        self.edit_clear_btn.clicked.connect(lambda: self.preview_canvas.clear_edit_selection())

        self.edit_target_label = QtWidgets.QLabel("Target: Input")
        self.edit_target_label.setStyleSheet(scale_qss("color: #a8a8b2; font-weight: 600; padding-left: 6px;"))

        for w in (
            self.edit_analyze_btn,
            self.edit_segment_btn,
            self.edit_box_btn,
            self.edit_move_btn,
        ):
            eb_row1.addWidget(w)
        eb_row1.addWidget(_vdiv())
        for w in (
            self.edit_flip_h_btn,
            self.edit_rot_ccw_btn,
            self.edit_rot_reset_btn,
            self.edit_rot_cw_btn,
        ):
            eb_row1.addWidget(w)
        eb_row1.addWidget(_vdiv())
        eb_row1.addWidget(self.edit_apply_move_btn)
        eb_row1.addWidget(self.edit_clear_btn)
        self.edit_restore_last_btn = QtWidgets.QPushButton("↺ Restore (0)")
        self.edit_restore_last_btn.setObjectName("AccentToggle")
        self.edit_restore_last_btn.setVisible(False)
        self.edit_restore_last_btn.setToolTip(
            "Restore the boxes & prompts from your last Edit generation so you can tweak and re-run"
        )
        self.edit_restore_last_btn.clicked.connect(self._on_restore_last_edits)
        eb_row1.addWidget(self.edit_restore_last_btn)
        self.edit_show_boxes_btn = QtWidgets.QPushButton("Show Boxes")
        self.edit_show_boxes_btn.setObjectName("AccentToggle")
        self.edit_show_boxes_btn.setCheckable(True)
        self.edit_show_boxes_btn.setChecked(True)
        self.edit_show_boxes_btn.setToolTip("Show or hide queued edit boxes on the canvas")
        self.edit_show_boxes_btn.toggled.connect(lambda checked: self.preview_canvas.set_queued_edits_visible(checked))
        eb_row1.addWidget(self.edit_show_boxes_btn)

        self.edit_to_mask_btn = QtWidgets.QPushButton("To Mask")
        self.edit_to_mask_btn.setObjectName("GhostBtn")
        self.edit_to_mask_btn.setToolTip(
            "Convert the current Edit Studio box/selection (or queued boxes) into a Brush Mask so you can refine edges by hand"
        )
        self.edit_to_mask_btn.clicked.connect(self._on_edit_convert_to_mask)
        eb_row1.addWidget(self.edit_to_mask_btn)
        eb_row1.addWidget(_vdiv())

        self.edit_protect_outside_chk = QtWidgets.QCheckBox("Protect Outside")
        self.edit_protect_outside_chk.setToolTip(
            "Recommended ON: keeps untouched 4K–12K pixels 100% original using a focused 1:1 crop "
            "and saves your edit as a non-destructive Edit Layer"
        )
        self.edit_protect_outside_chk.toggled.connect(self._on_edit_protect_outside_toggled)
        eb_row1.addWidget(self.edit_protect_outside_chk)
        eb_outer.addLayout(eb_row1)

        eb_row2 = _FlowLayout(h_spacing=5, v_spacing=4)
        eb_row2.setContentsMargins(0, 0, 0, 0)
        self.edit_remove_btn = QtWidgets.QPushButton("+ Remove")
        self.edit_remove_btn.setToolTip("Queue Remove for selected object/box/mask into the next generation")
        self.edit_remove_btn.clicked.connect(self._on_edit_remove)

        self.recolor_swatch_btn = QtWidgets.QPushButton("")
        self.recolor_swatch_btn.setFixedSize(dp(24), dp(24))
        self.recolor_swatch_btn.setToolTip("Pick target recolor swatch")
        self._apply_recolor_swatch_style()
        self.recolor_swatch_btn.clicked.connect(self._on_pick_recolor_color)

        self.edit_recolor_btn = QtWidgets.QPushButton("+ Recolor")
        self.edit_recolor_btn.setToolTip("Queue Recolor for selected object/box/mask (+ optional Prompt material note)")
        self.edit_recolor_btn.clicked.connect(self._on_edit_recolor)

        self.edit_replace_btn = QtWidgets.QPushButton("+ Prompt")
        self.edit_replace_btn.setToolTip("Queue a Prompt edit (add or replace anything inside the selected box/mask)")
        self.edit_replace_btn.clicked.connect(self._on_edit_replace)

        self.edit_cutout_btn = QtWidgets.QPushButton("Cutout")
        self.edit_cutout_btn.setToolTip("Extract selected object onto a transparent RGBA PNG and add it to Layers")
        self.edit_cutout_btn.clicked.connect(self._on_edit_cutout)

        self.edit_split_layers_btn = QtWidgets.QPushButton("Split Layers...")
        self.edit_split_layers_btn.setToolTip("Decompose scene into 3–6 registered transparent RGBA layers (Nano Banana 3)")
        self.edit_split_layers_btn.clicked.connect(self._on_edit_split_layers)

        self.edit_maps_btn = QtWidgets.QPushButton("Maps ▾")
        self.edit_maps_btn.setToolTip("Generate dense perception passes (Depth, 3D Normals, Instance Segmentation)")
        maps_menu = QtWidgets.QMenu(self.edit_maps_btn)
        maps_menu.addAction("Depth Map (Metric)", lambda: self._on_edit_dense_map("depth"))
        maps_menu.addAction("3D Surface Normals", lambda: self._on_edit_dense_map("normals"))
        maps_menu.addAction("Instance Segmentation", lambda: self._on_edit_dense_map("instances"))
        self.edit_maps_btn.setMenu(maps_menu)

        self.upscale_8k_btn = QtWidgets.QPushButton("8K")
        self.upscale_8k_btn.setToolTip("Direct 8K upsampling via Nano Banana 3 (preserves exact composition)")
        self.upscale_8k_btn.clicked.connect(self._on_upscale_8k)

        for w in (
            self.edit_remove_btn,
            self.recolor_swatch_btn,
            self.edit_recolor_btn,
            self.edit_replace_btn,
        ):
            eb_row2.addWidget(w)
        eb_row2.addWidget(_vdiv())
        eb_row2.addWidget(self.edit_cutout_btn)
        eb_row2.addWidget(self.edit_split_layers_btn)
        eb_row2.addWidget(self.edit_maps_btn)
        eb_row2.addWidget(self.upscale_8k_btn)
        eb_outer.addLayout(eb_row2)

        # Row 3: Pending Multi-Edit Queue strip (wraps chips cleanly across rows with zero scrollbar clipping)
        self.edit_queue_bar = QtWidgets.QFrame()
        self.edit_queue_bar.setVisible(False)
        eq_row = QtWidgets.QHBoxLayout(self.edit_queue_bar)
        eq_row.setContentsMargins(0, 2, 0, 0)
        eq_row.setSpacing(6)
        q_lbl = QtWidgets.QLabel("Queued:")
        q_lbl.setObjectName("MutedLabel")
        eq_row.addWidget(q_lbl, 0, Qt.AlignTop)

        chips_host = QtWidgets.QWidget()
        chips_host.setStyleSheet("background: transparent;")
        self.edit_queue_chips_layout = _FlowLayout(chips_host, h_spacing=4, v_spacing=4)
        self.edit_queue_chips_layout.setContentsMargins(0, 0, 0, 0)
        eq_row.addWidget(chips_host, 1)

        self.edit_clear_queue_btn = QtWidgets.QPushButton("Clear Queue")
        self.edit_clear_queue_btn.setObjectName("GhostBtn")
        self.edit_clear_queue_btn.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
        self.edit_clear_queue_btn.clicked.connect(self._clear_edit_queue)
        eq_row.addWidget(self.edit_clear_queue_btn, 0, Qt.AlignTop)

        self.edit_generate_queue_btn = QtWidgets.QPushButton("Generate Edits (0)")
        self.edit_generate_queue_btn.setObjectName("PrimaryButton")
        self.edit_generate_queue_btn.setVisible(False)
        self.edit_generate_queue_btn.clicked.connect(self._on_edit_generate_queue)
        eb_outer.addWidget(self.edit_queue_bar)

        # Row 4: Inline per-box prompt & recolor editor (opens when clicking any chip or canvas box)
        self.edit_op_editor_bar = QtWidgets.QFrame()
        self.edit_op_editor_bar.setVisible(False)
        eop_row = QtWidgets.QHBoxLayout(self.edit_op_editor_bar)
        eop_row.setContentsMargins(0, 2, 0, 0)
        eop_row.setSpacing(6)
        self.edit_op_editor_label = QtWidgets.QLabel("Edit #1:")
        self.edit_op_editor_label.setObjectName("MutedLabel")
        eop_row.addWidget(self.edit_op_editor_label)

        self.edit_op_swatch_btn = QtWidgets.QPushButton("")
        self.edit_op_swatch_btn.setFixedSize(dp(24), dp(24))
        self.edit_op_swatch_btn.setVisible(False)
        self.edit_op_swatch_btn.setToolTip("Change recolor target color for this box")
        self.edit_op_swatch_btn.clicked.connect(self._on_pick_editing_op_color)
        eop_row.addWidget(self.edit_op_swatch_btn)

        self.edit_op_prompt_edit = QtWidgets.QLineEdit()
        self.edit_op_prompt_edit.setPlaceholderText("Prompt / notes for this box...")
        self.edit_op_prompt_edit.textChanged.connect(self._on_editing_op_prompt_changed)
        self.edit_op_prompt_edit.returnPressed.connect(self._close_edit_op_editor)
        eop_row.addWidget(self.edit_op_prompt_edit, 1)

        self.edit_op_rebox_btn = QtWidgets.QPushButton("Resize / Move")
        self.edit_op_rebox_btn.setObjectName("GhostBtn")
        self.edit_op_rebox_btn.setToolTip(
            "Pop this box back onto active canvas handles so you can move or resize it"
        )
        self.edit_op_rebox_btn.clicked.connect(self._on_rebox_editing_op)
        eop_row.addWidget(self.edit_op_rebox_btn)

        self.edit_op_done_btn = QtWidgets.QPushButton("Done")
        self.edit_op_done_btn.setObjectName("GhostBtn")
        self.edit_op_done_btn.clicked.connect(self._close_edit_op_editor)
        eop_row.addWidget(self.edit_op_done_btn)
        eb_outer.addWidget(self.edit_op_editor_bar)

        eb_outer.addWidget(self.edit_target_label)

        center_col.addWidget(self.edit_bar)

        self.preview_canvas = PreviewCanvas()
        self.preview_canvas.mask_changed.connect(self._on_canvas_mask_changed)
        self.preview_canvas.edit_selection_changed.connect(self._update_edit_tools_ui)
        self.preview_canvas.auto_commit_move_requested.connect(self._on_auto_commit_move)
        self.preview_canvas.queued_edit_activated.connect(self._on_edit_queued_op)
        self.preview_canvas.override_cleared.connect(self._on_override_cleared)
        self.preview_canvas.zoom_changed.connect(self._on_canvas_zoom_changed)
        self.preview_canvas.brush_radius_changed.connect(self._on_canvas_brush_radius_changed)
        self.preview_canvas.image_file_dropped.connect(self._on_canvas_image_dropped)
        center_col.addWidget(self.preview_canvas, 1)
        center_col.addWidget(action_strip)
        return center_col

    def _build_right_tabs(self) -> QtWidgets.QTabWidget:
        self.right_tabs = QtWidgets.QTabWidget()
        self.right_tabs.setMinimumWidth(dp(220))
        self.right_tabs.setMaximumWidth(dp(520))

        # Tab 1: History (2-column modern thumbnail gallery)
        hist_tab = QtWidgets.QWidget()
        hist_layout = QtWidgets.QVBoxLayout(hist_tab)
        hist_layout.setContentsMargins(6, 6, 6, 6)
        hist_layout.setSpacing(6)

        h_row1 = QtWidgets.QHBoxLayout()
        h_row1.setSpacing(5)
        self.load_image_btn = QtWidgets.QPushButton("Load image")
        self.load_prompt_btn = QtWidgets.QPushButton("Load prompt")
        _equal_btns(self.load_image_btn, self.load_prompt_btn)
        self.load_image_btn.clicked.connect(self._on_load_history_image)
        self.load_prompt_btn.clicked.connect(self._on_load_history_prompt)
        h_row1.addWidget(self.load_image_btn)
        h_row1.addWidget(self.load_prompt_btn)
        hist_layout.addLayout(h_row1)

        self.compare_hist_btn = QtWidgets.QPushButton("Compare Selected (A|B)")
        self.compare_hist_btn.setToolTip(
            "Ctrl+click 2 History items and click to compare them side-by-side in A|B"
        )
        self.compare_hist_btn.clicked.connect(self._on_compare_selected_history)
        hist_layout.addWidget(self.compare_hist_btn)

        self.history_search_edit = QtWidgets.QLineEdit()
        self.history_search_edit.setPlaceholderText("Filter history by prompt...")
        self.history_search_edit.setClearButtonEnabled(True)
        self.history_search_edit.textChanged.connect(lambda _t: self._hist_search_timer.start())
        hist_layout.addWidget(self.history_search_edit)

        hf_row = QtWidgets.QHBoxLayout()
        hf_row.setSpacing(4)
        self.hist_filter_all_btn = QtWidgets.QPushButton("All")
        self.hist_filter_star_btn = QtWidgets.QPushButton("★ Starred")
        self.hist_filter_layers_btn = QtWidgets.QPushButton("Layers")
        for btn, mode in (
            (self.hist_filter_all_btn, "all"),
            (self.hist_filter_star_btn, "starred"),
            (self.hist_filter_layers_btn, "layers"),
        ):
            btn.setObjectName("FilterPill")
            btn.setCheckable(True)
            btn.setChecked(mode == "all")
            btn.clicked.connect(lambda _c=False, m=mode: self._set_history_filter(m))
        _equal_btns(self.hist_filter_all_btn, self.hist_filter_star_btn, self.hist_filter_layers_btn)
        hf_row.addWidget(self.hist_filter_all_btn)
        hf_row.addWidget(self.hist_filter_star_btn)
        hf_row.addWidget(self.hist_filter_layers_btn)
        hist_layout.addLayout(hf_row)

        self.history_list = QtWidgets.QListWidget()
        self.history_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.history_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history_list.customContextMenuRequested.connect(self._on_history_context_menu)
        self.history_list.setViewMode(QtWidgets.QListView.IconMode)
        self.history_list.setFlow(QtWidgets.QListView.LeftToRight)
        self.history_list.setWrapping(True)
        self.history_list.setResizeMode(QtWidgets.QListView.Adjust)
        self.history_list.setMovement(QtWidgets.QListView.Static)
        self.history_list.setIconSize(QtCore.QSize(dp(108), dp(82)))
        self.history_list.setGridSize(QtCore.QSize(124, 110))
        self.history_list.setSpacing(4)
        self.history_list.itemDoubleClicked.connect(lambda _item: self._on_load_history_image())
        hist_layout.addWidget(self.history_list, 1)

        self.right_tabs.addTab(hist_tab, "History")

        # Tab 2: Layers
        layers_tab = QtWidgets.QWidget()
        lay_layout = QtWidgets.QVBoxLayout(layers_tab)
        lay_layout.setContentsMargins(6, 6, 6, 6)
        lay_layout.setSpacing(6)

        add_lay_row = QtWidgets.QHBoxLayout()
        add_lay_row.setSpacing(4)
        self.add_result_layer_btn = QtWidgets.QPushButton("+ Result")
        self.add_result_layer_btn.setToolTip(
            "Add raw Result (with active canvas mask if any) as a non-destructive edit layer"
        )
        self.add_result_layer_btn.clicked.connect(self._on_add_current_result_as_layer)
        self.add_input_layer_btn = QtWidgets.QPushButton("+ Input")
        self.add_input_layer_btn.setToolTip(
            "Add original Input image as a layer to mix/mask with the AI output"
        )
        self.add_input_layer_btn.clicked.connect(self._on_add_input_as_layer)
        _equal_btns(self.add_result_layer_btn, self.add_input_layer_btn)
        add_lay_row.addWidget(self.add_result_layer_btn)
        add_lay_row.addWidget(self.add_input_layer_btn)
        lay_layout.addLayout(add_lay_row)

        self.layers_list = QtWidgets.QListWidget()
        self.layers_list.itemChanged.connect(self._on_layer_item_changed)
        self.layers_list.currentRowChanged.connect(self._on_layer_selected)
        self.layers_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.layers_list.customContextMenuRequested.connect(self._on_layers_context_menu)
        lay_layout.addWidget(self.layers_list, 1)

        self.layer_opacity_label = QtWidgets.QLabel("Opacity: —")
        lay_layout.addWidget(self.layer_opacity_label)
        self.layer_opacity_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.layer_opacity_slider.setRange(0, 100)
        self.layer_opacity_slider.setValue(100)
        self.layer_opacity_slider.valueChanged.connect(self._on_layer_opacity_changed)
        self.layer_opacity_slider.sliderReleased.connect(self._on_layer_slider_released)
        lay_layout.addWidget(self.layer_opacity_slider)

        self.layer_feather_label = QtWidgets.QLabel("Feather: —")
        lay_layout.addWidget(self.layer_feather_label)
        self.layer_feather_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.layer_feather_slider.setRange(0, 240)
        self.layer_feather_slider.setValue(8)
        self.layer_feather_slider.valueChanged.connect(self._on_layer_feather_changed)
        self.layer_feather_slider.sliderReleased.connect(self._on_layer_slider_released)
        lay_layout.addWidget(self.layer_feather_slider)

        off_row = QtWidgets.QHBoxLayout()
        off_row.setSpacing(4)
        off_row.addWidget(QtWidgets.QLabel("Offset X:"))
        self.layer_offset_x_spin = QtWidgets.QSpinBox()
        self.layer_offset_x_spin.setRange(-2000, 2000)
        self.layer_offset_x_spin.setSuffix("px")
        self.layer_offset_x_spin.setToolTip("Horizontal pixel nudge for micro-aligning this layer")
        self.layer_offset_x_spin.valueChanged.connect(self._on_layer_offset_changed)
        off_row.addWidget(self.layer_offset_x_spin, 1)
        off_row.addWidget(QtWidgets.QLabel("Y:"))
        self.layer_offset_y_spin = QtWidgets.QSpinBox()
        self.layer_offset_y_spin.setRange(-2000, 2000)
        self.layer_offset_y_spin.setSuffix("px")
        self.layer_offset_y_spin.setToolTip("Vertical pixel nudge for micro-aligning this layer")
        self.layer_offset_y_spin.valueChanged.connect(self._on_layer_offset_changed)
        off_row.addWidget(self.layer_offset_y_spin, 1)
        lay_layout.addLayout(off_row)

        self.layer_show_mask_chk = QtWidgets.QCheckBox("Show Mask Overlay")
        self.layer_show_mask_chk.setChecked(True)
        self.layer_show_mask_chk.setToolTip(
            "Show or hide the red mask overlay while inspecting or editing Result"
        )
        self.layer_show_mask_chk.toggled.connect(self._on_show_mask_toggled)
        lay_layout.addWidget(self.layer_show_mask_chk)

        mask_edit_row = QtWidgets.QHBoxLayout()
        self.layer_edit_mask_btn = QtWidgets.QPushButton("Edit Mask")
        self.layer_apply_mask_btn = QtWidgets.QPushButton("Apply Mask")
        _equal_btns(self.layer_edit_mask_btn, self.layer_apply_mask_btn)
        self.layer_edit_mask_btn.clicked.connect(self._on_edit_layer_mask)
        self.layer_apply_mask_btn.clicked.connect(self._on_apply_layer_mask)
        mask_edit_row.addWidget(self.layer_edit_mask_btn)
        mask_edit_row.addWidget(self.layer_apply_mask_btn)
        lay_layout.addLayout(mask_edit_row)

        lay_btn_row = QtWidgets.QHBoxLayout()
        self.layer_up_btn = QtWidgets.QPushButton("▲")
        self.layer_down_btn = QtWidgets.QPushButton("▼")
        self.layer_del_btn = QtWidgets.QPushButton("Delete")
        _equal_btns(self.layer_up_btn, self.layer_down_btn, self.layer_del_btn)
        self.layer_up_btn.clicked.connect(lambda: self._move_selected_layer(1))
        self.layer_down_btn.clicked.connect(lambda: self._move_selected_layer(-1))
        self.layer_del_btn.clicked.connect(self._on_delete_selected_layer)
        lay_btn_row.addWidget(self.layer_up_btn)
        lay_btn_row.addWidget(self.layer_down_btn)
        lay_btn_row.addWidget(self.layer_del_btn)
        lay_layout.addLayout(lay_btn_row)

        save_exp_row = QtWidgets.QHBoxLayout()
        save_exp_row.setSpacing(4)
        self.layer_save_hist_btn = QtWidgets.QPushButton("Save History")
        self.layer_save_hist_btn.setToolTip(
            "Save current edited/feathered Result and layer stack as a new History entry"
        )
        self.layer_save_hist_btn.clicked.connect(self._on_save_to_history)
        self.layer_export_psd_btn = QtWidgets.QPushButton("Export PSD...")
        self.layer_export_psd_btn.setToolTip(
            "Export Base Input + all Edit Layers with masks & opacity as a layered Photoshop (.psd) file"
        )
        self.layer_export_psd_btn.clicked.connect(self._on_export_psd)
        _equal_btns(self.layer_save_hist_btn, self.layer_export_psd_btn)
        save_exp_row.addWidget(self.layer_save_hist_btn)
        save_exp_row.addWidget(self.layer_export_psd_btn)
        lay_layout.addLayout(save_exp_row)

        self.right_tabs.addTab(layers_tab, "Layers (0)")

        # Tab 3: Visual Categorized Presets Browser
        self.presets_panel = PresetsBrowserPanel()
        self.presets_panel.preset_clicked.connect(self._on_preset_card_clicked)
        self.presets_panel.preset_load_requested.connect(
            lambda n: self._on_preset_card_clicked(n, force_append=False)
        )
        self.presets_panel.preset_append_requested.connect(
            lambda n: self._on_preset_card_clicked(n, force_append=True)
        )
        self.presets_panel.manage_requested.connect(self._on_open_presets_manager)
        self.presets_panel.atmosphere_mixer_requested.connect(self._on_open_atmosphere_mixer)
        self.right_tabs.addTab(self.presets_panel, "Presets")

        # Tab 4: Render Queue Manager
        self.queue_panel = RenderQueuePanel()
        self.queue_panel.pause_toggled.connect(self._on_toggle_queue_pause)
        self.queue_panel.skip_current_requested.connect(self._on_skip_current_job)
        self.queue_panel.cancel_all_requested.connect(self._on_cancel_generation)
        self.queue_panel.remove_job_requested.connect(self._on_remove_queue_job)
        self.queue_panel.move_job_requested.connect(self._on_move_queue_job)
        self.queue_panel.retry_job_requested.connect(self._on_retry_queue_job)
        self.queue_panel.clear_finished_requested.connect(self._on_clear_finished_queue)
        self.queue_panel.open_result_requested.connect(self._on_open_queue_result)
        self.right_tabs.addTab(self.queue_panel, "Queue")
        return self.right_tabs

    # ------------------------------------------------------------------ State Sync
    def _load_state_into_ui(self) -> None:
        prov_idx = self.provider_combo.findData(self.config.provider)
        self.provider_combo.blockSignals(True)
        self.provider_combo.setCurrentIndex(prov_idx if prov_idx >= 0 else 0)
        self.provider_combo.blockSignals(False)

        self._populate_models_for_provider(self.config.provider, preferred_model=self.config.model)
        self._load_active_provider_key_into_input()
        self._update_api_header()

        if not self.config._has_saved_source:
            self.config.source = detect_active_renderer()
        src_idx = self.source_combo.findText(self.config.source)
        if src_idx >= 0:
            self.source_combo.setCurrentIndex(src_idx)
        self._refresh_channels()

        self.background_btn.setChecked(self.config.background)
        self._populate_folder_combo()
        self.base_name_edit.setText(self.config.base_name)

        self.raw_prompt_btn.setChecked(False)
        self.photoreal_btn.setChecked(self.config.photorealism)
        self.pad_square_chk.setChecked(self.config.pad_square)
        self.edit_protect_outside_chk.setChecked(bool(self.config.edit_protect_outside))

        self.presets_panel.set_prompts(self.config.saved_prompts)
        self.prompt_edit.setPlainText(self.config.last_prompt)

        if self.config.resolution == "1K":
            self.res_1k.setChecked(True)
        elif self.config.resolution == "4K":
            self.res_4k.setChecked(True)
        elif self.config.resolution == "8K":
            self.res_8k.setChecked(True)
        else:
            self.res_2k.setChecked(True)

        t_idx = self.thinking_combo.findData(self.config.thinking_level)
        if t_idx >= 0:
            self.thinking_combo.setCurrentIndex(t_idx)
        bg_idx = self.bg_mode_combo.findData(self.config.background_mode)
        if bg_idx >= 0:
            self.bg_mode_combo.setCurrentIndex(bg_idx)
        self._sync_model_resolution_constraints()

        v_idx = self.var_combo.findData(self.config.variations)
        if v_idx >= 0:
            self.var_combo.setCurrentIndex(v_idx)

        if self.config.save_size_mode == "render_size":
            self.radio_render_size.setChecked(True)
        else:
            self.radio_original_size.setChecked(True)

        if self.config.window_geometry:
            restore_window_geometry_clamped(self, self.config.window_geometry)
        else:
            fit_window_to_screen(self)
        self._refresh_scene_cameras(quiet=True)

        self._sync_layer_controls()
        self._update_action_states()

    def _schedule_config_save(self) -> None:
        if not self._loading_ui:
            self._save_debounce_timer.start()

    def _using_agy(self) -> bool:
        return self.config.provider == PROVIDER_ANTIGRAVITY or self.config.model == ANTIGRAVITY_CLI_MODEL

    def _using_runninghub(self) -> bool:
        return self.config.provider == PROVIDER_RUNNINGHUB or is_runninghub_model(self.config.model)

    def _using_gflow(self) -> bool:
        return self.config.provider == PROVIDER_GFLOW or is_gflow_model(self.config.model)

    def _active_nb3_model(self) -> str:
        if self._using_runninghub():
            return RH_NANO_BANANA_3_MODEL
        if self._using_gflow():
            return GFLOW_NANO_BANANA_3_MODEL
        return NANO_BANANA_3_MODEL

    def _get_active_api_key(self) -> str:
        if self._using_agy() or self._using_gflow():
            return ""
        if self._using_runninghub():
            return self.api_key_edit.text().strip() or self.config.runninghub_api_key.strip()
        return self.api_key_edit.text().strip() or self.config.gemini_api_key.strip()

    def _load_active_provider_key_into_input(self) -> None:
        if self._using_runninghub():
            self.api_key_label.setText("RunningHub API:")
            self.api_key_edit.setPlaceholderText("Paste RunningHub API key...")
            self.api_key_edit.setText(self.config.runninghub_api_key)
            self.api_key_controls_widget.setVisible(True)
        elif self._using_agy() or self._using_gflow():
            self.api_key_controls_widget.setVisible(False)
        else:
            self.api_key_label.setText("Gemini API:")
            self.api_key_edit.setPlaceholderText("Paste Gemini API key...")
            self.api_key_edit.setText(self.config.gemini_api_key)
            self.api_key_controls_widget.setVisible(True)

    def _populate_models_for_provider(
        self, provider: str, preferred_model: Optional[str] = None
    ) -> None:
        models = models_for_provider(provider)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for model_id, label in models:
            self.model_combo.addItem(label, model_id)
        target_idx = self.model_combo.findData(preferred_model) if preferred_model else -1
        if target_idx < 0:
            target_idx = 0
        self.model_combo.setCurrentIndex(target_idx)
        chosen = self.model_combo.currentData()
        if chosen:
            self.config.model = str(chosen)
        self.model_combo.blockSignals(False)

    @Slot(int)
    def _on_provider_changed(self, _index: int) -> None:
        if self._loading_ui:
            return
        prov = str(self.provider_combo.currentData() or PROVIDER_GEMINI)
        if prov == self.config.provider:
            return
        self.config.provider = prov
        self._last_interaction_id = ""
        self.chain_turn_chk.setChecked(False)
        self.chain_turn_chk.setEnabled(False)
        self._populate_models_for_provider(prov)
        self._load_active_provider_key_into_input()
        self._sync_model_resolution_constraints()
        self._update_api_header()
        self._update_cost_label()
        self._sync_batch_dialog()
        self._schedule_config_save()

    def _update_api_header(self) -> None:
        if self._using_agy():
            self.api_key_controls_widget.setVisible(False)
            agy_path = find_agy_executable()
            if agy_path:
                self.api_section.set_title("Antigravity CLI: ready")
                self.agy_status_label.setStyleSheet(scale_qss("color: #86efac; font-size: 11.5px;"))
                self.agy_status_label.setText("Antigravity CLI detected (Google Pro — no API key needed).")
                self.agy_status_label.setToolTip(agy_path)
            else:
                self.api_section.set_title("(!) Antigravity CLI: not found")
                self.agy_status_label.setStyleSheet(scale_qss("color: #fca5a5; font-size: 11.5px;"))
                self.agy_status_label.setText(
                    "Install Antigravity CLI (`agy`) and run `agy` once to sign in, or switch to Gemini / RunningHub."
                )
                self.agy_status_label.setToolTip("")
                self.api_section.set_expanded(True)
            self.agy_status_label.setVisible(True)
            return

        if self._using_gflow():
            self.api_key_controls_widget.setVisible(False)
            gf_path = find_gflow_executable()
            if gf_path:
                self.api_section.set_title("Google Flow (gflow): ready")
                self.agy_status_label.setStyleSheet(scale_qss("color: #86efac; font-size: 11.5px;"))
                self.agy_status_label.setText(
                    "Google Flow CLI detected (uses your Flow credits/quota — no API key needed)."
                )
                self.agy_status_label.setToolTip(gf_path)
            else:
                self.api_section.set_title("(!) Google Flow (gflow): not found")
                self.agy_status_label.setStyleSheet(scale_qss("color: #fca5a5; font-size: 11.5px;"))
                self.agy_status_label.setText(
                    "Install `gflow-cli` (`uv tool install gflow-cli`) and run `gflow auth login`, or switch provider."
                )
                self.agy_status_label.setToolTip("")
                self.api_section.set_expanded(True)
            self.agy_status_label.setVisible(True)
            return

        self.api_key_controls_widget.setVisible(True)
        self.agy_status_label.setVisible(False)
        if self._using_runninghub():
            has_key = bool(self.config.runninghub_api_key.strip())
            self.api_section.set_title(
                "RunningHub Key: saved" if has_key else "(!) RunningHub Key: missing"
            )
        else:
            has_key = bool(self.config.gemini_api_key.strip())
            self.api_section.set_title("API Key: saved" if has_key else "(!) API Key: missing")
        if not has_key:
            self.api_section.set_expanded(True)

    def _populate_folder_combo(self) -> None:
        self.folder_combo.blockSignals(True)
        self.folder_combo.clear()
        for folder in self.config.get_recent_folders():
            self.folder_combo.addItem(folder, folder)
        self.folder_combo.addItem("Browse...", "__BROWSE__")
        cur_idx = self.folder_combo.findData(self.config.output_folder)
        self.folder_combo.setCurrentIndex(cur_idx if cur_idx >= 0 else 0)
        self.folder_combo.blockSignals(False)
        if hasattr(self, "output_section"):
            leaf = os.path.basename(os.path.normpath(self.config.output_folder)) if self.config.output_folder else "Folder"
            self.output_section.set_title(f"Output · {leaf}")

    def _is_busy(self) -> bool:
        return self._worker_thread is not None or bool(self._job_queue)

    def _update_action_states(self) -> None:
        is_vray = self.source_combo.currentText() == "V-Ray"
        is_viewport = self.source_combo.currentText() == "Viewport"
        has_result = self._result_img is not None and not self._result_img.isNull()
        has_input = self._composed_input_img is not None and not self._composed_input_img.isNull()
        busy = self._is_busy()
        psd_busy = self._psd_thread is not None

        self.setup_passes_btn.setEnabled(not is_viewport)
        if hasattr(self, "contour_settings_btn"):
            self.contour_settings_btn.setVisible(is_viewport)
            self.contour_settings_btn.setEnabled(is_viewport)
        if getattr(self, "_contour_dialog", None) is not None:
            has_vp_passes = (
                self._vp_color_pass_img is not None
                and not self._vp_color_pass_img.isNull()
                and self._vp_objid_pass_img is not None
                and not self._vp_objid_pass_img.isNull()
            )
            self._contour_dialog.set_live_preview_available(has_vp_passes)
            self._contour_dialog.set_regrab_enabled(
                is_viewport and not busy and not self._grabbing
            )
        self.save_result_btn.setEnabled(has_result)
        self.copy_result_btn.setEnabled(has_result)
        self.save_history_btn.setEnabled(has_result and not busy)
        self.layer_save_hist_btn.setEnabled(has_result and not busy)
        self.layer_export_psd_btn.setEnabled(has_input and (has_result or bool(self._layers)) and not psd_busy)
        self.send_vfb_btn.setEnabled(is_vray and has_result)
        self.send_vfb_btn.setToolTip(
            "Send Result to V-Ray Frame Buffer (VFB2) as an 'AI Result' layer"
            if is_vray
            else "Send to VFB is only available when Source is V-Ray"
        )
        self.mask_undo_btn.setEnabled(self.preview_canvas.can_undo_mask())
        self.mask_redo_btn.setEnabled(self.preview_canvas.can_redo_mask())
        self.grab_btn.setEnabled(not busy and not self._grabbing)
        self.load_file_btn.setEnabled(not busy)
        self.paste_input_btn.setEnabled(not busy)
        self.load_image_btn.setEnabled(True)
        self.load_image_btn.setText("Preview image" if busy else "Load image")
        self.load_image_btn.setToolTip(
            "Preview selected History image non-destructively while generation runs"
            if busy
            else "Load selected History entry (Input + Result + Layers)"
        )
        self._sync_batch_dialog()
        self.use_result_btn.setEnabled(has_result and not busy)
        self.result_to_ref_btn.setEnabled(has_result and not busy)
        self.upscale_4k_btn.setEnabled(has_result and has_input and not busy)
        if hasattr(self, "upscale_8k_btn"):
            self.upscale_8k_btn.setEnabled((has_result or has_input) and not busy)
        if hasattr(self, "edit_bar"):
            for btn in (
                self.edit_analyze_btn,
                self.edit_box_btn,
                self.edit_move_btn,
                self.edit_apply_move_btn,
                self.edit_remove_btn,
                self.recolor_swatch_btn,
                self.edit_recolor_btn,
                self.edit_replace_btn,
                self.edit_cutout_btn,
                self.edit_clear_btn,
                self.edit_split_layers_btn,
                self.edit_maps_btn,
            ):
                btn.setEnabled((has_input or has_result) and not busy)
            self.edit_segment_btn.setEnabled(
                (has_input or has_result) and not busy and self.preview_canvas.has_segment_map()
            )
            self._update_edit_tools_ui()
        self.add_result_layer_btn.setEnabled(has_result and has_input)
        self.add_input_layer_btn.setEnabled(has_input)
        self.chain_turn_chk.setEnabled(bool(self._last_interaction_id))
        if not self._last_interaction_id:
            self.chain_turn_chk.setChecked(False)
        self.generate_btn.setEnabled(not self._grabbing)
        has_m = self.preview_canvas.has_mask()
        if busy:
            self.generate_btn.setText("+ Queue (Masked)" if has_m else "+ Queue")
            self.generate_btn.setToolTip("Add this render to the queue behind active jobs")
        else:
            self.generate_btn.setText("Generate AI (Masked)" if has_m else "Generate AI")
            self.generate_btn.setToolTip("Generate AI render with current prompt & settings")
        self.batch_btn.setEnabled(not self._grabbing)
        self.cancel_btn.setEnabled(busy)
        self.cancel_btn.setText("Cancel All" if len(self._job_queue) > 0 else "Cancel")
        self.cancel_btn.setToolTip(
            "Stop the active render and cancel all queued jobs"
            if len(self._job_queue) > 0
            else "Cancel the active render"
        )
        if hasattr(self, "queue_panel"):
            self._refresh_queue_ui()

    def _update_cost_label(self) -> None:
        self.cost_label.setVisible(bool(self.config.show_cost_label))
        if self._using_agy():
            self.cost_label.setText(
                f"Est: Pro quota | Session: ${self._session_spend_usd:.2f}"
            )
            self.cost_label.setToolTip(
                f"Uses your signed-in Google Pro / Antigravity quota (no per-image API billing).\n"
                f"All-time tracked API spend: ${self.config.total_spend_usd:.2f}"
            )
            return
        if self._using_gflow():
            self.cost_label.setText(
                f"Est: Flow quota | Session: ${self._session_spend_usd:.2f}"
            )
            self.cost_label.setToolTip(
                f"Uses your signed-in Google Flow credits & daily model quota (no per-image API billing).\n"
                f"All-time tracked API spend: ${self.config.total_spend_usd:.2f}"
            )
            return
        var_count = int(self.var_combo.currentData() or 1)
        est = estimate_cost_usd(self.config.model, self.config.resolution, var_count)
        self.cost_label.setText(
            f"Est: ~${est:.2f} | Session: ${self._session_spend_usd:.2f}"
        )
        self.cost_label.setToolTip(
            f"All-time tracked spend: ${self.config.total_spend_usd:.2f}"
        )

    # ------------------------------------------------------------------ References (#1, #6)
    @Slot(bool)
    def _on_refs_section_toggled(self, expanded: bool) -> None:
        if self._loading_ui:
            return
        self.config.refs_section_expanded = expanded
        self._schedule_config_save()

    @Slot(list)
    def add_reference_paths(self, paths: List[str]) -> int:
        added = 0
        for path in paths:
            norm = os.path.abspath(path)
            if not os.path.isfile(norm) or norm in self._reference_paths:
                continue
            if len(self._reference_paths) >= 8:
                self._set_status("Maximum 8 reference images reached.")
                break
            self._reference_paths.append(norm)
            item = QtWidgets.QListWidgetItem(os.path.basename(norm))
            item.setData(Qt.UserRole, norm)
            item.setToolTip(f"{norm}\nDouble-click to preview · Right-click to compare")
            icon = load_scaled_icon(norm, 36)
            if not icon.isNull():
                item.setIcon(icon)
            self.refs_list.addItem(item)
            added += 1
        self.refs_section.set_title(f"References ({len(self._reference_paths)})")
        return added

    @Slot()
    def _on_add_ref(self) -> None:
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "Select Reference Images",
            self.config.output_folder if os.path.isdir(self.config.output_folder) else os.path.expanduser("~"),
            "Images (*.png *.jpg *.jpeg *.webp)",
        )
        if paths:
            self.add_reference_paths(paths)

    @Slot()
    def _on_remove_ref(self) -> None:
        row = self.refs_list.currentRow()
        if row < 0:
            return
        item = self.refs_list.takeItem(row)
        if item is not None:
            path = item.data(Qt.UserRole)
            if path in self._reference_paths:
                self._reference_paths.remove(path)
        self.refs_section.set_title(f"References ({len(self._reference_paths)})")

    @Slot()
    def _on_clear_refs(self) -> None:
        self.refs_list.clear()
        self._reference_paths.clear()
        self.refs_section.set_title("References (0)")

    def _selected_ref_path(self) -> Optional[str]:
        item = self.refs_list.currentItem()
        if item is None:
            return None
        path = str(item.data(Qt.UserRole) or "")
        return path if os.path.isfile(path) else None

    def _on_preview_selected_ref(self, _item=None) -> None:
        path = self._selected_ref_path()
        if not path:
            return
        img = QtGui.QImage(path)
        if not img.isNull():
            self.preview_canvas.set_single_override(img, f"Ref: {os.path.basename(path)}")
            self._set_status(f"Previewing reference: {os.path.basename(path)} (press Esc to exit)")

    def _on_override_cleared(self) -> None:
        if hasattr(self, "new_result_pill_btn"):
            self.new_result_pill_btn.setVisible(False)
        self._set_status("Exited preview.")

    def _on_refs_context_menu(self, pos: QtCore.QPoint) -> None:
        item = self.refs_list.itemAt(pos)
        if item is None:
            return
        self.refs_list.setCurrentItem(item)
        path = str(item.data(Qt.UserRole) or "")
        if not os.path.isfile(path):
            return
        name = os.path.basename(path)

        menu = QtWidgets.QMenu(self)
        act_prev = menu.addAction("Preview Reference")
        act_cmp_res = menu.addAction("Compare vs Result (A|B)")
        act_cmp_res.setEnabled(self._result_img is not None and not self._result_img.isNull())
        act_set_a = menu.addAction("Set as A (Left)")
        act_set_b = menu.addAction("Set as B (Right)")
        menu.addSeparator()
        act_rem = menu.addAction("Remove Reference")

        chosen = exec_menu(menu, self.refs_list.mapToGlobal(pos))
        if chosen is None:
            return
        img = QtGui.QImage(path)
        if img.isNull():
            return
        if chosen == act_prev:
            self.preview_canvas.set_single_override(img, f"Ref: {name}")
        elif chosen == act_cmp_res:
            self.preview_canvas.set_compare_a(img, f"Ref: {name}")
            self.preview_canvas.set_compare_b(self._result_img, "Result")
            self._activate_ab_mode()
        elif chosen == act_set_a:
            self.preview_canvas.set_compare_a(img, f"Ref: {name}")
            self._activate_ab_mode()
        elif chosen == act_set_b:
            self.preview_canvas.set_compare_b(img, f"Ref: {name}")
            self._activate_ab_mode()
        elif chosen == act_rem:
            self._on_remove_ref()

    def _load_reference_payloads(self) -> List[Tuple[bytes, str]]:
        out: List[Tuple[bytes, str]] = []
        for path in self._reference_paths:
            if not os.path.isfile(path):
                continue
            img = load_scaled_qimage(path, 1536)
            if img.isNull():
                continue
            try:
                data, mime = qimage_to_payload_bytes(img, max_dim=1536, jpeg_quality=90)
                out.append((data, mime))
            except Exception:
                continue
        return out

    # ------------------------------------------------------------------ API Key Slots
    @Slot(bool)
    def _on_api_section_toggled(self, expanded: bool) -> None:
        if self._loading_ui:
            return
        if not expanded and self.show_key_btn.isChecked():
            self.show_key_btn.setChecked(False)
        self.config.api_section_expanded = expanded
        self._schedule_config_save()

    @Slot(bool)
    def _on_toggle_show_key(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QtWidgets.QLineEdit.Normal if checked else QtWidgets.QLineEdit.Password
        )
        self.show_key_btn.setText("Hide" if checked else "Show")

    @Slot()
    def _on_save_key(self) -> None:
        val = self.api_key_edit.text().strip()
        if self._using_runninghub():
            self.config.runninghub_api_key = val
            label = "RunningHub API key"
        else:
            self.config.gemini_api_key = val
            label = "Gemini API key"
        self.config.save()
        if self.show_key_btn.isChecked():
            self.show_key_btn.setChecked(False)
        self._update_api_header()
        self._set_status(f"{label} saved." if val else f"{label} cleared.")

    @Slot()
    def _on_remove_key(self) -> None:
        is_rh = self._using_runninghub()
        cur_val = self.config.runninghub_api_key.strip() if is_rh else self.config.gemini_api_key.strip()
        label = "RunningHub API key" if is_rh else "Gemini API key"
        if cur_val:
            reply = QtWidgets.QMessageBox.question(
                self,
                "Remove API Key?",
                f"Remove your saved {label} from disk?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if reply != QtWidgets.QMessageBox.Yes:
                return
        self.api_key_edit.clear()
        if self.show_key_btn.isChecked():
            self.show_key_btn.setChecked(False)
        if is_rh:
            self.config.runninghub_api_key = ""
        else:
            self.config.gemini_api_key = ""
        self.config.save()
        self._update_api_header()
        self._set_status(f"{label} removed.")

    def _sync_model_resolution_constraints(self) -> None:
        is_agy = self._using_agy()
        is_gflow = self._using_gflow()
        is_lite = self.config.model in ("gemini-3.1-flash-lite-image", RH_NANO_BANANA_2_LITE_MODEL)
        is_nb3 = is_nb3_model(self.config.model)
        is_1k_only = is_lite or is_agy or is_gflow
        self.res_2k.setEnabled(not is_1k_only)
        self.res_4k.setEnabled(not is_1k_only)
        self.res_8k.setEnabled(is_nb3)
        if is_gflow:
            tip = "Google Flow (gflow) outputs ~1K — switch to Gemini API or RunningHub for 2K/4K/8K"
        elif is_agy:
            tip = "Antigravity CLI outputs ~1K — switch to Nano Banana 3, 2.1, or Pro (API Key) for higher resolutions"
        elif is_lite:
            tip = "Nano Banana 2 Lite supports 1K only — switch to Nano Banana 3, 2.1, or Pro for higher resolutions"
        else:
            tip = ""
        self.res_2k.setToolTip(tip)
        self.res_4k.setToolTip(tip)
        self.res_8k.setToolTip(
            "Native 8K output (Nano Banana 3)"
            if is_nb3
            else "8K is available only on Nano Banana 3 (Gemini API / RunningHub)"
        )
        self.nb3_opts_widget.setVisible(is_nb3 or self.config.model == GFLOW_NANO_BANANA_3_MODEL)
        if is_1k_only and not self.res_1k.isChecked():
            self.res_1k.blockSignals(True)
            self.res_1k.setChecked(True)
            self.res_1k.blockSignals(False)
            self.config.resolution = "1K"
        elif not is_nb3 and self.res_8k.isChecked():
            self.res_4k.blockSignals(True)
            self.res_4k.setChecked(True)
            self.res_4k.blockSignals(False)
            self.config.resolution = "4K"

    @Slot(int)
    def _on_model_changed(self, _index: int) -> None:
        if self._loading_ui:
            return
        model_id = self.model_combo.currentData()
        if model_id:
            self.config.model = str(model_id)
            self._last_interaction_id = ""
            self.chain_turn_chk.setChecked(False)
            self.chain_turn_chk.setEnabled(False)
            self._sync_model_resolution_constraints()
            self._update_api_header()
            self._schedule_config_save()
            self._update_cost_label()
            self._sync_batch_dialog()

    # ------------------------------------------------------------------ Source / Grab / Load File
    @contextmanager
    def _busy_cursor(self, status_msg: Optional[str] = None) -> Iterator[None]:
        if status_msg:
            self._set_status(status_msg)
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        QtWidgets.QApplication.processEvents()
        try:
            yield
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def _reset_input_session(
        self, *, interaction_id: str = "", clear_mask: bool = True
    ) -> None:
        self._layers.clear()
        self._layer_base_img = None
        self._layers_synced_to_input = False
        self._layers_dirty = False
        self._result_is_proxy = False
        self._editing_mask_layer_id = None
        self._last_raw_result_img = None
        self._last_raw_crop_rect = None
        self._last_raw_crop_base_size = None
        self._last_interaction_id = interaction_id
        self.mask_target_label.setText("")
        self.preview_canvas.set_locked_crop_rect(None)
        self._refresh_layers_list()
        if clear_mask:
            self.preview_canvas.reset_mask_history()
            self.preview_canvas.clear_mask(record_undo=False)

    def _confirm_discard_layers_if_needed(self) -> bool:
        if not self.config.confirm_discard_layers:
            return True
        if not (self._layers and self._layers_dirty and self.isVisible()):
            return True
        reply = QtWidgets.QMessageBox.question(
            self,
            "Discard Unsaved Edit Layers?",
            f"You have {len(self._layers)} unsaved edit layer(s). Replacing the Input will discard them.\n\nContinue?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        return reply == QtWidgets.QMessageBox.Yes

    @Slot(str)
    def _on_source_changed(self, source: str) -> None:
        if self._loading_ui:
            return
        self.config.source = source
        self._schedule_config_save()
        self._refresh_channels()
        self._update_action_states()

    @Slot(str)
    def _on_channel_changed(self, channel: str) -> None:
        if self._loading_ui:
            return
        if channel:
            self.config.channel = channel
            self._schedule_config_save()

    def _current_contour_settings(self) -> ContourSettings:
        return ContourSettings(
            strength=self.config.contour_strength,
            threshold=self.config.contour_threshold,
            contrast=self.config.contour_contrast,
            thickness=self.config.contour_thickness,
            color_hex=self.config.contour_color,
            keep_splines=self.config.contour_keep_splines,
            viewport_ao=self.config.contour_viewport_ao,
            silhouettes_only=self.config.contour_silhouettes_only,
        )

    @Slot()
    def _on_open_contour_settings(self) -> None:
        if self._contour_dialog is None:
            dlg = ContourSettingsDialog(self, initial=self._current_contour_settings())
            dlg.settings_changed.connect(self._on_contour_settings_changed)
            dlg.regrab_requested.connect(self._on_grab)
            self._contour_dialog = dlg
        else:
            self._contour_dialog.set_settings(
                self._current_contour_settings(), emit_signal=False
            )
        has_vp_passes = (
            self._vp_color_pass_img is not None
            and not self._vp_color_pass_img.isNull()
            and self._vp_objid_pass_img is not None
            and not self._vp_objid_pass_img.isNull()
        )
        self._contour_dialog.set_live_preview_available(has_vp_passes)
        self._contour_dialog.set_regrab_enabled(
            self.source_combo.currentText() == "Viewport"
            and not self._is_busy()
            and not self._grabbing
        )
        self._contour_dialog.show()
        self._contour_dialog.raise_()
        self._contour_dialog.activateWindow()

    @Slot(object)
    def _on_contour_settings_changed(self, cs: ContourSettings) -> None:
        if not isinstance(cs, ContourSettings):
            return
        self.config.contour_strength = max(0.0, min(1.0, float(cs.strength)))
        self.config.contour_threshold = max(1.0, min(40.0, float(cs.threshold)))
        self.config.contour_contrast = max(5.0, min(60.0, float(cs.contrast)))
        self.config.contour_thickness = max(1, min(10, int(cs.thickness)))
        self.config.contour_color = (cs.color_hex or "#202026").upper()
        self.config.contour_keep_splines = bool(cs.keep_splines)
        self.config.contour_viewport_ao = bool(cs.viewport_ao)
        self.config.contour_silhouettes_only = bool(cs.silhouettes_only)
        self._schedule_config_save()
        if (
            self._vp_color_pass_img is not None
            and not self._vp_color_pass_img.isNull()
            and self._vp_objid_pass_img is not None
            and not self._vp_objid_pass_img.isNull()
            and not self._is_busy()
        ):
            self._contour_recomposite_timer.start()

    @Slot()
    def _apply_live_contour_recomposite(self) -> None:
        if (
            self._is_busy()
            or self._vp_color_pass_img is None
            or self._vp_color_pass_img.isNull()
            or self._vp_objid_pass_img is None
            or self._vp_objid_pass_img.isNull()
        ):
            return
        cs = self._current_contour_settings()
        updated = composite_flat_with_contours(
            self._vp_color_pass_img,
            self._vp_objid_pass_img,
            None,
            id_strength=cs.strength,
            id_threshold=cs.threshold,
            id_contrast=cs.contrast,
            thickness=cs.thickness,
            line_color_hex=cs.color_hex,
        )
        self._raw_input_img = updated
        self._recompose_input_preview(reset_view=False)
        self._set_status(
            f"Updated contour preview (Strength {int(round(cs.strength * 100))}%, Thresh {int(round(cs.threshold))})."
        )

    @Slot()
    def _refresh_channels(self) -> None:
        source = self.source_combo.currentText()
        self.channel_combo.blockSignals(True)
        self.channel_combo.clear()
        if source == "V-Ray":
            self.channel_combo.addItems(VRAY_CHANNELS)
            self.channel_combo.setEnabled(True)
            self.refresh_channels_btn.setEnabled(False)
        elif source == "Viewport":
            self.channel_combo.addItems(VIEWPORT_CHANNELS)
            self.channel_combo.setEnabled(True)
            self.refresh_channels_btn.setEnabled(False)
        else:
            channels = get_corona_channels()
            self.channel_combo.addItems(channels)
            self.channel_combo.setEnabled(True)
            self.refresh_channels_btn.setEnabled(True)
        idx = self.channel_combo.findText(self.config.channel)
        if idx >= 0:
            self.channel_combo.setCurrentIndex(idx)
        self.channel_combo.blockSignals(False)

    @Slot()
    def _on_setup_passes(self) -> None:
        source = self.source_combo.currentText()
        try:
            added = setup_render_elements(source)
            self._refresh_channels()
            if added:
                self._set_status(
                    f"Added/enabled {source} passes: {', '.join(added)}. Render to populate them."
                )
            else:
                self._set_status(f"All required {source} passes are already active.")
        except Exception as exc:
            self._set_status(f"Setup Passes failed: {exc}", is_error=True)

    @Slot()
    def _on_grab(
        self, *, allow_while_queued: bool = False, confirm_layers: bool = True
    ) -> bool:
        busy = (self._worker_thread is not None) if allow_while_queued else self._is_busy()
        if busy or self._grabbing:
            return False
        if confirm_layers and not self._confirm_discard_layers_if_needed():
            return False
        self._grabbing = True
        self._update_action_states()
        source = self.source_combo.currentText()
        try:
            with self._busy_cursor(f"Grabbing from {source}..."):
                if source == "V-Ray":
                    ch_name = self.channel_combo.currentText() or VRAY_CHANNELS[0]
                    res = grab_vray(self._cache_root, ch_name)
                elif source == "Viewport":
                    ch_name = self.channel_combo.currentText() or VIEWPORT_CHANNELS[0]
                    res = grab_viewport(
                        self._cache_root,
                        ch_name,
                        contour_settings=self._current_contour_settings(),
                    )
                else:
                    ch_idx = max(0, self.channel_combo.currentIndex())
                    ch_name = self.channel_combo.currentText() or "Beauty (tone mapped)"
                    res = grab_corona(self._cache_root, ch_idx, ch_name)

            raw_img = res.raw_image if res.raw_image is not None else QtGui.QImage(res.raw_path)
            alpha_img = (
                res.alpha_image
                if res.alpha_image is not None
                else (QtGui.QImage(res.alpha_path) if res.alpha_path else None)
            )
            self._vp_color_pass_img = res.vp_color_pass
            self._vp_objid_pass_img = res.vp_objid_pass
            self._raw_input_img = raw_img
            self._alpha_input_img = alpha_img if (alpha_img and not alpha_img.isNull()) else None
            self._current_input_size = (res.width, res.height)
            self._last_grab_channel = res.channel

            self._reset_input_session(interaction_id="", clear_mask=True)
            self.preview_canvas.clear_custom_compare()
            self._recompose_input_preview(reset_view=True)
            self._switch_to_mode("input")
            self._set_status(f"Grabbed {res.source} ({res.channel}) — {res.width}x{res.height}")
            return True
        except Exception as exc:
            self._set_status(f"Grab failed: {exc}", is_error=True)
            return False
        finally:
            self._grabbing = False
            self._update_action_states()

    def _apply_loaded_input_qimage(self, img: QtGui.QImage, channel_label: str) -> None:
        self._vp_color_pass_img = None
        self._vp_objid_pass_img = None
        self._raw_input_img = img
        self._alpha_input_img = None
        self._current_input_size = (img.width(), img.height())
        self._last_grab_channel = channel_label
        self._reset_input_session(interaction_id="", clear_mask=True)
        self._last_edit_queue.clear()
        self._clear_edit_queue()
        self.preview_canvas.clear_custom_compare()
        self._recompose_input_preview(reset_view=True)
        self._switch_to_mode("input")
        self._update_action_states()

    def load_input_from_file(self, path: str, *, confirm_layers: bool = False) -> bool:
        """Load an image file from disk directly as the Input image."""
        if self._is_busy() or not path or not os.path.isfile(path):
            return False
        if confirm_layers and not self._confirm_discard_layers_if_needed():
            return False
        img = QtGui.QImage(path)
        if img.isNull():
            self._set_status(f"Could not open image: {os.path.basename(path)}", is_error=True)
            return False
        self._apply_loaded_input_qimage(img, f"File: {os.path.basename(path)}")
        self._set_status(f"Loaded input file: {os.path.basename(path)} ({img.width()}x{img.height()})")
        return True

    @Slot()
    def _on_load_input_file(self) -> None:
        if self._is_busy():
            return
        start_dir = (
            self.config.output_folder
            if os.path.isdir(self.config.output_folder)
            else os.path.expanduser("~")
        )
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Load Input Image from PC",
            start_dir,
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;All Files (*.*)",
        )
        if path:
            self.load_input_from_file(path, confirm_layers=True)

    def _restore_last_grab(self) -> None:
        raw_path = os.path.join(self._cache_root, "last_grab_raw.png")
        alpha_path = os.path.join(self._cache_root, "last_grab_alpha.png")
        if not os.path.isfile(raw_path):
            legacy_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "history_cache")
            for fname, dst in (("last_grab_raw.png", raw_path), ("last_grab_alpha.png", alpha_path)):
                src = os.path.join(legacy_root, fname)
                if os.path.isfile(src) and not os.path.islink(src) and not os.path.exists(dst):
                    try:
                        import shutil

                        os.makedirs(self._cache_root, exist_ok=True)
                        shutil.copy2(src, dst)
                    except OSError:
                        pass
        if os.path.isfile(raw_path):
            raw_img = QtGui.QImage(raw_path)
            if not raw_img.isNull():
                self._raw_input_img = raw_img
                self._current_input_size = (raw_img.width(), raw_img.height())
                if os.path.isfile(alpha_path):
                    a_img = QtGui.QImage(alpha_path)
                    if not a_img.isNull():
                        self._alpha_input_img = a_img
                self._recompose_input_preview(reset_view=True)
        self._update_action_states()

    def _recompose_input_preview(self, reset_view: bool = False) -> None:
        if self._raw_input_img is None or self._raw_input_img.isNull():
            return
        composed = compose_input_image(
            self._raw_input_img,
            self._alpha_input_img,
            self.background_btn.isChecked(),
        )
        self._composed_input_img = composed
        self.preview_canvas.clear_segment_map()
        self.preview_canvas.set_input_image(composed, reset_view=reset_view)

    @Slot(bool)
    def _on_background_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self.config.background = checked
        self._schedule_config_save()
        self._recompose_input_preview(reset_view=False)
        if self._layers:
            self._recomposite_layers(full_res=True)

    # ------------------------------------------------------------------ Mask (#1, #2)
    def _on_brush_size_changed(self, value: int) -> None:
        self.brush_size_val_lbl.setText(f"{value} px")
        self.preview_canvas.set_brush_radius(value)

    @Slot(int)
    def _on_feather_slider_changed(self, value: int) -> None:
        self.feather_val_lbl.setText(f"{value}%")
        self.preview_canvas.set_crop_feather_pct(float(value))
        self._update_mask_status_label()

    @Slot(int)
    def _on_crop_margin_changed(self, value: int) -> None:
        self.crop_margin_val_lbl.setText(f"{value}%")
        self.preview_canvas.set_crop_pad_ratio(value / 100.0)
        self._update_mask_status_label()

    @Slot(bool)
    def _on_show_mask_toggled(self, checked: bool) -> None:
        for w in (self.show_mask_btn, self.layer_show_mask_chk):
            w.blockSignals(True)
            w.setChecked(checked)
            w.blockSignals(False)
        self.preview_canvas.set_mask_overlay_visible(checked)

    def _update_mask_status_label(self) -> None:
        if self._editing_mask_layer_id is not None:
            lay = next((l for l in self._layers if l.layer_id == self._editing_mask_layer_id), None)
            self.mask_target_label.setText(f"Editing: {lay.name}" if lay is not None else "")
            return
        if not self.preview_canvas.has_mask():
            self.mask_target_label.setText("")
            return
        crop_rect = self.preview_canvas.get_crop_preview_rect()
        if crop_rect is not None:
            self.mask_target_label.setText(f"1:1 Crop: {crop_rect.width()}×{crop_rect.height()}")
        else:
            self.mask_target_label.setText("Full Frame")

    @Slot()
    def _on_canvas_mask_changed(self) -> None:
        has_m = self.preview_canvas.has_mask()
        self.mask_toggle_btn.setText("Mask ●" if has_m else "Mask")
        if not self._is_busy():
            self.generate_btn.setText("Generate AI (Masked)" if has_m else "Generate AI")
        self.mask_undo_btn.setEnabled(self.preview_canvas.can_undo_mask())
        self.mask_redo_btn.setEnabled(self.preview_canvas.can_redo_mask())
        self._update_mask_status_label()

        if self._editing_mask_layer_id is not None and not self._suppress_live_mask_recomp:
            lay = next((l for l in self._layers if l.layer_id == self._editing_mask_layer_id), None)
            if lay is not None:
                cur_mask = self.preview_canvas.get_mask_image()
                if cur_mask is None and self._composed_input_img is not None and not self._composed_input_img.isNull():
                    # Erasing/clearing all pixels during Edit Mask hides the layer (all-black mask)
                    cur_mask = QtGui.QImage(self._composed_input_img.size(), QtGui.QImage.Format_Grayscale8)
                    cur_mask.fill(0)
                lay.mask_img = cur_mask
                lay.invalidate_mask_cache()
                self._layers_dirty = True
                self._sync_layer_controls()
                self._recomposite_layers(full_res=False, ensure_result_view=False)
                self._layer_settle_timer.start()

    def _finish_layer_mask_editing(self) -> None:
        if self._editing_mask_layer_id is None:
            return
        self._editing_mask_layer_id = None
        self.preview_canvas.set_locked_crop_rect(None)
        self._update_mask_status_label()
        self._sync_layer_controls()

    @Slot(bool)
    def _on_mask_toggled(self, checked: bool) -> None:
        self.mask_bar.setVisible(checked)
        if checked:
            self.preview_canvas.set_edit_mode("none")
            self.edit_segment_btn.setChecked(False)
            self.edit_box_btn.setChecked(False)
            self.edit_move_btn.setChecked(False)
            self._on_show_mask_toggled(True)
            if self.preview_canvas.mode() in ("ab", "ghost", "diff"):
                target_mode = (
                    "result"
                    if (
                        self._editing_mask_layer_id is not None
                        and self._result_img is not None
                        and not self._result_img.isNull()
                    )
                    else "input"
                )
                self._switch_to_mode(target_mode)
        else:
            self._finish_layer_mask_editing()
        self.preview_canvas.set_mask_paint_mode(checked, eraser=self.erase_btn.isChecked())

    def _select_mask_tool(self, eraser: bool) -> None:
        self.brush_btn.setChecked(not eraser)
        self.erase_btn.setChecked(eraser)
        if self.mask_toggle_btn.isChecked():
            self.preview_canvas.set_edit_mode("none")
            self.edit_segment_btn.setChecked(False)
            self.edit_box_btn.setChecked(False)
            self.edit_move_btn.setChecked(False)
            self._on_show_mask_toggled(True)
        self.preview_canvas.set_mask_paint_mode(
            self.mask_toggle_btn.isChecked(), eraser=eraser
        )

    @Slot()
    def _on_wirecolor_mask(self) -> None:
        source = self.source_combo.currentText()
        wire_path = ""
        try:
            with self._busy_cursor(f"Capturing {source} WireColor pass..."):
                wire_path = grab_wirecolor_pass(source, self._cache_root)
                wire_img = QtGui.QImage(wire_path)
            if wire_path and os.path.isfile(wire_path):
                try:
                    os.remove(wire_path)
                except OSError:
                    pass
            if wire_img.isNull():
                raise RuntimeError("WireColor image is empty.")
            dlg = WireColorMaskDialog(
                wire_img,
                existing_mask=self.preview_canvas.get_mask_image(),
                parent=self,
            )
            if exec_dialog(dlg):
                self.preview_canvas.set_mask_image(dlg.mask_image(), record_undo=True)
                self._set_status("Applied WireColor object mask.")
        except Exception as exc:
            self._set_status(f"WireColor mask: {exc}", is_error=True)

    # ------------------------------------------------------------------ Non-Destructive Layers (#2)
    def _add_edit_layer(
        self,
        *,
        name: str,
        result_img: QtGui.QImage,
        mask_img: Optional[QtGui.QImage],
        feather_px: int,
        opacity: float = 1.0,
        prompt: str = "",
        result_path: str = "",
        crop_rect: Optional[QtCore.QRect] = None,
        crop_base_size: Optional[QtCore.QSize] = None,
    ) -> EditLayer:
        layer = EditLayer(
            layer_id=self._next_layer_id,
            name=name,
            result_img=result_img,
            mask_img=mask_img.copy() if (mask_img is not None and not mask_img.isNull()) else None,
            feather_px=max(0, int(feather_px)),
            opacity=max(0.0, min(1.0, float(opacity))),
            enabled=True,
            prompt=prompt,
            result_path=result_path,
            crop_rect=QtCore.QRect(crop_rect) if (crop_rect is not None and not crop_rect.isEmpty()) else None,
            crop_base_size=(
                QtCore.QSize(crop_base_size)
                if (crop_base_size is not None and crop_base_size.isValid())
                else None
            ),
        )
        self._next_layer_id += 1
        self._layers.append(layer)
        self._layers_dirty = True
        self._refresh_layers_list(select_layer_id=layer.layer_id)
        return layer

    def _refresh_layers_list(self, select_layer_id: Optional[int] = None) -> None:
        self._syncing_layer_ui = True
        try:
            prev_id = select_layer_id
            if prev_id is None:
                cur = self._selected_layer()
                prev_id = cur.layer_id if cur is not None else None
            self.layers_list.clear()
            for layer in reversed(self._layers):
                if layer.mask_img is not None:
                    tag = "[Masked 1:1]" if layer.crop_rect is not None else "[Masked]"
                else:
                    tag = "[Full]"
                item = QtWidgets.QListWidgetItem(f"{tag} {layer.name}")
                item.setData(Qt.UserRole, layer.layer_id)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if layer.enabled else Qt.Unchecked)
                crop_info = (
                    f"\n1:1 Patch: {layer.crop_rect.width()}×{layer.crop_rect.height()}"
                    if layer.crop_rect is not None
                    else ""
                )
                item.setToolTip(
                    f"{layer.name} ({tag})\n"
                    f"Opacity: {int(round(layer.opacity * 100))}%  Feather: {layer.feather_px}px"
                    f"{crop_info}\n"
                    "Double-click to rename"
                )
                self.layers_list.addItem(item)
                if prev_id is not None and layer.layer_id == prev_id:
                    self.layers_list.setCurrentItem(item)
            if self.layers_list.currentRow() < 0 and self.layers_list.count() > 0:
                self.layers_list.setCurrentRow(0)
            self.right_tabs.setTabText(1, f"Layers ({len(self._layers)})")
        finally:
            self._syncing_layer_ui = False
        self._sync_layer_controls()

    def _selected_layer(self) -> Optional[EditLayer]:
        item = self.layers_list.currentItem()
        if item is None:
            return None
        lid = item.data(Qt.UserRole)
        for lay in self._layers:
            if lay.layer_id == lid:
                return lay
        return None

    def _sync_layer_controls(self) -> None:
        lay = self._selected_layer()
        has = lay is not None
        row = self.layers_list.currentRow()
        count = self.layers_list.count()

        self.layer_opacity_slider.setEnabled(has)
        self.layer_feather_slider.setEnabled(has and lay.mask_img is not None)
        self.layer_offset_x_spin.setEnabled(has)
        self.layer_offset_y_spin.setEnabled(has)
        self.layer_edit_mask_btn.setEnabled(has)
        self.layer_apply_mask_btn.setEnabled(
            has and self._editing_mask_layer_id == (lay.layer_id if lay else -1)
        )
        self.layer_up_btn.setEnabled(has and row > 0)
        self.layer_down_btn.setEnabled(has and row < count - 1)
        self.layer_del_btn.setEnabled(has)

        self._syncing_layer_ui = True
        try:
            if lay is not None:
                op_pct = int(round(lay.opacity * 100))
                self.layer_opacity_slider.setValue(op_pct)
                self.layer_opacity_label.setText(f"Opacity: {op_pct}%")
                self.layer_feather_slider.setValue(lay.feather_px)
                self.layer_feather_label.setText(f"Feather: {lay.feather_px} px")
                self.layer_offset_x_spin.setValue(int(lay.offset_x))
                self.layer_offset_y_spin.setValue(int(lay.offset_y))
            else:
                self.layer_opacity_label.setText("Opacity: —")
                self.layer_feather_label.setText("Feather: —")
                self.layer_offset_x_spin.setValue(0)
                self.layer_offset_y_spin.setValue(0)
        finally:
            self._syncing_layer_ui = False

    def _active_layer_base_img(self) -> Optional[QtGui.QImage]:
        if self._layer_base_img is not None and not self._layer_base_img.isNull():
            return self._layer_base_img
        return self._composed_input_img

    def _recomposite_layers(self, *, full_res: bool = True, ensure_result_view: bool = False) -> None:
        base_img = self._active_layer_base_img()
        if base_img is None or base_img.isNull():
            return
        if not self._layers:
            return
        max_dim = None if full_res else 1280
        comp = composite_layer_stack(base_img, self._layers, max_preview_dim=max_dim)
        if not comp.isNull():
            self._result_img = comp
            self._result_is_proxy = not full_res
            if full_res:
                self._current_result_path = ""
                if self._layers_synced_to_input:
                    self._raw_input_img = comp
                    self._composed_input_img = comp
                    self._current_input_size = (comp.width(), comp.height())
                    self.preview_canvas.set_input_image(comp, reset_view=False)
            self.preview_canvas.set_result_image(comp, reset_view=False)
            if ensure_result_view and self.preview_canvas.mode() not in ("ab", "ghost", "diff"):
                self._switch_to_mode("result")
            self._update_action_states()

    @Slot()
    def _on_debounced_layer_recomposite(self) -> None:
        self._recomposite_layers(full_res=False, ensure_result_view=True)
        if not (self.layer_opacity_slider.isSliderDown() or self.layer_feather_slider.isSliderDown()):
            self._layer_settle_timer.start()

    @Slot()
    def _on_layer_slider_released(self) -> None:
        self._layer_recomp_timer.stop()
        self._layer_settle_timer.stop()
        self._recomposite_layers(full_res=True, ensure_result_view=True)

    @Slot(object)
    def _on_layer_item_changed(self, item: QtWidgets.QListWidgetItem) -> None:
        if self._syncing_layer_ui:
            return
        lid = item.data(Qt.UserRole)
        for lay in self._layers:
            if lay.layer_id == lid:
                lay.enabled = item.checkState() == Qt.Checked
                self._layers_dirty = True
                break
        self._recomposite_layers(full_res=True, ensure_result_view=True)

    @Slot(int)
    def _on_layer_selected(self, _row: int) -> None:
        if self._syncing_layer_ui:
            return
        lay = self._selected_layer()
        if (
            self._editing_mask_layer_id is not None
            and (lay is None or lay.layer_id != self._editing_mask_layer_id)
        ):
            self._finish_layer_mask_editing()
        self._sync_layer_controls()

    @Slot(object)
    def _on_rename_layer(self, _item: Optional[QtWidgets.QListWidgetItem] = None) -> None:
        lay = self._selected_layer()
        if lay is None:
            return
        new_name, ok = QtWidgets.QInputDialog.getText(
            self, "Rename Layer", "Layer name:", text=lay.name
        )
        if ok and new_name.strip():
            lay.name = new_name.strip()
            self._layers_dirty = True
            self._refresh_layers_list(select_layer_id=lay.layer_id)

    @Slot(QtCore.QPoint)
    def _on_layers_context_menu(self, pos: QtCore.QPoint) -> None:
        item = self.layers_list.itemAt(pos)
        if item is None:
            return
        self.layers_list.setCurrentItem(item)
        lay = self._selected_layer()
        if lay is None:
            return
        idx = self._layers.index(lay)
        menu = QtWidgets.QMenu(self)
        act_rename = menu.addAction("Rename Layer...")
        act_toggle = menu.addAction("Hide Layer" if lay.enabled else "Show Layer")
        if self._editing_mask_layer_id == lay.layer_id:
            act_mask = menu.addAction("Apply Layer Mask")
        else:
            act_mask = menu.addAction("Edit Layer Mask")
        menu.addSeparator()
        act_up = menu.addAction("Move Up")
        act_up.setEnabled(idx < len(self._layers) - 1)
        act_down = menu.addAction("Move Down")
        act_down.setEnabled(idx > 0)
        act_reset_off = None
        if lay.offset_x != 0 or lay.offset_y != 0:
            act_reset_off = menu.addAction("Reset Offset (0, 0)")
        menu.addSeparator()
        act_delete = menu.addAction("Delete Layer")

        chosen = exec_menu(menu, self.layers_list.mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == act_rename:
            self._on_rename_layer(item)
        elif chosen == act_toggle:
            item.setCheckState(Qt.Unchecked if lay.enabled else Qt.Checked)
        elif chosen == act_mask:
            if self._editing_mask_layer_id == lay.layer_id:
                self._on_apply_layer_mask()
            else:
                self._on_edit_layer_mask()
        elif chosen == act_up:
            self._move_selected_layer(1)
        elif chosen == act_down:
            self._move_selected_layer(-1)
        elif act_reset_off is not None and chosen == act_reset_off:
            lay.offset_x = 0
            lay.offset_y = 0
            self._layers_dirty = True
            self._sync_layer_controls()
            self._recomposite_layers(full_res=True, ensure_result_view=True)
        elif chosen == act_delete:
            self._on_delete_selected_layer()

    @Slot(int)
    def _on_layer_opacity_changed(self, value: int) -> None:
        self.layer_opacity_label.setText(f"Opacity: {value}%")
        if self._syncing_layer_ui:
            return
        lay = self._selected_layer()
        if lay is not None:
            lay.opacity = value / 100.0
            self._layers_dirty = True
            self._layer_recomp_timer.start()

    @Slot(int)
    def _on_layer_feather_changed(self, value: int) -> None:
        self.layer_feather_label.setText(f"Feather: {value} px")
        if self._syncing_layer_ui:
            return
        lay = self._selected_layer()
        if lay is not None:
            lay.feather_px = value
            self._layers_dirty = True
            self._layer_recomp_timer.start()

    @Slot(int)
    def _on_layer_offset_changed(self, _value: int) -> None:
        if self._syncing_layer_ui:
            return
        lay = self._selected_layer()
        if lay is not None:
            lay.offset_x = int(self.layer_offset_x_spin.value())
            lay.offset_y = int(self.layer_offset_y_spin.value())
            self._layers_dirty = True
            self._layer_recomp_timer.start()

    @Slot()
    def _on_edit_layer_mask(self) -> None:
        lay = self._selected_layer()
        if lay is None:
            return
        self._editing_mask_layer_id = lay.layer_id
        self.mask_target_label.setText(f"Editing: {lay.name}")
        self.preview_canvas.set_locked_crop_rect(lay.crop_rect)
        target_mode = (
            "result"
            if (self._result_img is not None and not self._result_img.isNull())
            else "input"
        )
        self._switch_to_mode(target_mode)
        self._suppress_live_mask_recomp = True
        try:
            self.preview_canvas.reset_mask_history()
            self.preview_canvas.set_mask_image(lay.mask_img, record_undo=False)
        finally:
            self._suppress_live_mask_recomp = False
        self.mask_toggle_btn.setChecked(True)
        self._on_show_mask_toggled(True)
        self.preview_canvas.set_mask_paint_mode(True, eraser=self.erase_btn.isChecked())
        self._sync_layer_controls()
        self._set_status(
            f"Editing mask for '{lay.name}' on {target_mode.title()}. "
            "Paint/erase live, toggle Show Mask to inspect, then click Apply Mask."
        )

    @Slot()
    def _on_apply_layer_mask(self) -> None:
        target_id = self._editing_mask_layer_id
        lay = next((l for l in self._layers if l.layer_id == target_id), None)
        if lay is None:
            self._finish_layer_mask_editing()
            return
        cur_mask = self.preview_canvas.get_mask_image()
        if cur_mask is None and self._composed_input_img is not None and not self._composed_input_img.isNull():
            cur_mask = QtGui.QImage(self._composed_input_img.size(), QtGui.QImage.Format_Grayscale8)
            cur_mask.fill(0)
        lay.mask_img = cur_mask
        lay.invalidate_mask_cache()
        self._layers_dirty = True
        self._editing_mask_layer_id = None
        self.preview_canvas.set_locked_crop_rect(None)
        self._suppress_live_mask_recomp = True
        try:
            self.preview_canvas.reset_mask_history()
            self.preview_canvas.clear_mask(record_undo=False)
        finally:
            self._suppress_live_mask_recomp = False
        self._update_mask_status_label()
        self.mask_toggle_btn.setChecked(False)
        self._refresh_layers_list(select_layer_id=lay.layer_id)
        self._recomposite_layers(full_res=True, ensure_result_view=True)
        self._set_status(f"Applied mask to '{lay.name}'.")

    def _move_selected_layer(self, delta: int) -> None:
        lay = self._selected_layer()
        if lay is None:
            return
        idx = self._layers.index(lay)
        new_idx = idx + delta
        if new_idx < 0 or new_idx >= len(self._layers):
            return
        self._layers.pop(idx)
        self._layers.insert(new_idx, lay)
        self._layers_dirty = True
        self._refresh_layers_list(select_layer_id=lay.layer_id)
        self._recomposite_layers(full_res=True, ensure_result_view=True)

    @Slot()
    def _on_delete_selected_layer(self) -> None:
        lay = self._selected_layer()
        if lay is None:
            return
        if self._editing_mask_layer_id == lay.layer_id:
            self._finish_layer_mask_editing()
        self._layers.remove(lay)
        self._layers_dirty = bool(self._layers)
        self._refresh_layers_list()
        if self._layers:
            self._recomposite_layers(full_res=True, ensure_result_view=True)
        else:
            # Revert result cleanly when last layer is removed
            base_clean = self._active_layer_base_img()
            self._result_img = base_clean
            if self._layers_synced_to_input and base_clean is not None and not base_clean.isNull():
                self._raw_input_img = base_clean
                self._composed_input_img = base_clean
                self._current_input_size = (base_clean.width(), base_clean.height())
                self.preview_canvas.set_input_image(base_clean, reset_view=False)
            self._layer_base_img = None
            self._layers_synced_to_input = False
            self._result_is_proxy = False
            self._current_result_path = ""
            self.preview_canvas.set_result_image(self._result_img, reset_view=False)
            self._update_action_states()
        self._set_status(f"Deleted layer '{lay.name}'.")

    @Slot()
    def _on_add_current_result_as_layer(self) -> None:
        use_raw = self._last_raw_result_img is not None and not self._last_raw_result_img.isNull()
        src_img = self._last_raw_result_img if use_raw else self._result_img
        if src_img is None or src_img.isNull():
            self._set_status("No Result image to add as layer.")
            return
        mask = self.preview_canvas.get_mask_image()
        name = f"Edit {self._next_layer_id}"
        self._add_edit_layer(
            name=name,
            result_img=src_img,
            mask_img=mask,
            feather_px=compute_feather_px_from_mask(mask, float(self.feather_slider.value())),
            opacity=1.0,
            prompt=self.prompt_edit.toPlainText(),
            result_path=self._current_result_path,
            crop_rect=self._last_raw_crop_rect if use_raw else None,
            crop_base_size=self._last_raw_crop_base_size if use_raw else None,
        )
        self._recomposite_layers(full_res=True, ensure_result_view=True)
        self.right_tabs.setCurrentIndex(1)
        self._set_status(f"Added '{name}' to Layers stack.")

    @Slot()
    def _on_add_input_as_layer(self) -> None:
        if self._composed_input_img is None or self._composed_input_img.isNull():
            self._set_status("No Input image to add as layer.")
            return
        if not self._layers and self._result_img is not None and not self._result_img.isNull():
            self._add_edit_layer(
                name="AI Result",
                result_img=self._result_img,
                mask_img=None,
                feather_px=0,
                opacity=1.0,
                prompt=self.prompt_edit.toPlainText(),
                result_path=self._current_result_path,
            )
        mask = self.preview_canvas.get_mask_image()
        default_opacity = 1.0 if mask is not None else 0.5
        self._add_edit_layer(
            name="Original Input",
            result_img=self._composed_input_img,
            mask_img=mask,
            feather_px=compute_feather_px_from_mask(mask, float(self.feather_slider.value())),
            opacity=default_opacity,
            prompt="Original Input",
        )
        self._recomposite_layers(full_res=True, ensure_result_view=True)
        self.right_tabs.setCurrentIndex(1)
        self._set_status(
            "Added 'Original Input' layer. Adjust Opacity or click Edit Mask to mix with Output."
        )

    @Slot()
    def _on_save_to_history(self) -> None:
        if self._result_img is None or self._result_img.isNull():
            self._set_status("No Result image to save to History.")
            return
        with self._busy_cursor("Saving to History..."):
            base_img = self._active_layer_base_img()
            if (
                self._layers
                and self._result_is_proxy
                and base_img is not None
                and not base_img.isNull()
            ):
                comp = composite_layer_stack(base_img, self._layers)
            else:
                comp = self._result_img
            if comp.isNull():
                self._set_status("Failed to composite Result for History.", is_error=True)
                return

            base = sanitize_base_name(self.config.base_name)
            out_path = ""
            saved_ok = False
            for target_dir in (self.config.output_folder, self._cache_root):
                try:
                    os.makedirs(target_dir, exist_ok=True)
                    out_path = self._unique_output_path(target_dir, base, "_edit", ".png")
                    saved_ok = bool(comp.save(out_path, "PNG"))
                    if saved_ok:
                        break
                except OSError:
                    continue

            if not saved_ok:
                self._set_status("Failed to write edited image to disk.", is_error=True)
                return

            active_layers = [l.name for l in self._layers if l.enabled]
            prompt_note = (self.prompt_edit.toPlainText() or "").strip()
            if active_layers:
                layer_summary = f"[Layers: {', '.join(active_layers)}]"
                prompt_text = f"{layer_summary} {prompt_note}".strip()
            else:
                prompt_text = prompt_note or "Edited Result"

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            in_ref = self._composed_input_img if (self._composed_input_img is not None and not self._composed_input_img.isNull()) else comp
            try:
                entry = self._history_manager.add_entry(
                    timestamp=ts,
                    result_path=out_path,
                    input_qimage=in_ref,
                    result_qimage=comp,
                    prompt=prompt_text,
                    photorealism=self.photoreal_btn.isChecked(),
                    background=self.background_btn.isChecked(),
                    resolution=self.config.resolution,
                    model=self.config.model,
                    source=self.source_combo.currentText(),
                    channel=self._last_grab_channel,
                    input_width=in_ref.width(),
                    input_height=in_ref.height(),
                    interaction_id=self._last_interaction_id,
                    layers=self._layers or None,
                )
            except OSError as exc:
                self._set_status(f"Saved image, but History write failed: {exc}", is_error=True)
                return

            self._layers_dirty = False
            self._result_img = comp
            self._result_is_proxy = False
            self._current_result_path = out_path
            self.preview_canvas.set_result_image(comp, reset_view=False)
            self._append_history_item(entry, select=True)
            self._update_action_states()
            if self._layers:
                self._set_status(
                    f"Saved to History #{entry.index} ({len(self._layers)} layer(s)): {os.path.basename(out_path)}"
                )
            else:
                self._set_status(f"Saved to History #{entry.index}: {os.path.basename(out_path)}")

    @Slot()
    def _on_export_psd(self) -> None:
        if self._psd_thread is not None:
            return
        if self._composed_input_img is None or self._composed_input_img.isNull():
            self._set_status("Grab or load an Input image before exporting PSD.")
            return
        export_layers = [
            EditLayer(
                layer_id=l.layer_id,
                name=l.name,
                result_img=l.result_img.copy(),
                mask_img=l.mask_img.copy() if (l.mask_img is not None and not l.mask_img.isNull()) else None,
                feather_px=l.feather_px,
                opacity=l.opacity,
                enabled=l.enabled,
                prompt=l.prompt,
                result_path=l.result_path,
                crop_rect=QtCore.QRect(l.crop_rect) if (l.crop_rect is not None and not l.crop_rect.isEmpty()) else None,
                crop_base_size=QtCore.QSize(l.crop_base_size) if (l.crop_base_size is not None and l.crop_base_size.isValid()) else None,
                offset_x=l.offset_x,
                offset_y=l.offset_y,
            )
            for l in self._layers
        ]
        if not export_layers and self._result_img is not None and not self._result_img.isNull():
            export_layers = [
                EditLayer(
                    layer_id=1,
                    name="AI Result",
                    result_img=self._result_img.copy(),
                    mask_img=None,
                    feather_px=0,
                    opacity=1.0,
                    enabled=True,
                )
            ]
        base = sanitize_base_name(self.config.base_name)
        default_path = os.path.join(self.config.output_folder, f"{base}_layers.psd")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Layered Photoshop PSD",
            default_path,
            "Photoshop PSD (*.psd)",
        )
        if not path:
            return
        if not path.lower().endswith(".psd"):
            path = path + ".psd"

        self._set_status(f"Exporting layered PSD ({len(export_layers) + 1} layers)...")
        thread = QtCore.QThread()
        worker = _PsdExportWorker(path, self._composed_input_img.copy(), export_layers)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_psd_export_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(self._on_psd_thread_finished)
        self._psd_thread = thread
        self._psd_worker = worker
        _ACTIVE_THREADS.add(thread)
        self._update_action_states()
        thread.start()

    @Slot(bool, str, int)
    def _on_psd_export_finished(self, ok: bool, path: str, layer_count: int) -> None:
        if ok:
            self._set_status(f"Exported layered PSD ({layer_count} layers): {os.path.basename(path)}")
        else:
            self._set_status("Failed to export PSD file.", is_error=True)

    @Slot()
    def _on_psd_thread_finished(self) -> None:
        t = self._psd_thread
        w = self._psd_worker
        self._psd_thread = None
        self._psd_worker = None
        if t is not None:
            _ACTIVE_THREADS.discard(t)
            t.deleteLater()
        if w is not None:
            w.deleteLater()
        self._update_action_states()

    # ------------------------------------------------------------------ Iterative & Upscale (#3, #6)
    @Slot()
    def _on_use_result_as_input(self) -> None:
        if self._is_busy():
            return
        if self._result_img is None or self._result_img.isNull():
            return

        if self._layers:
            # Non-destructive promotion: keep original base + all Edit Layers live so user can
            # stack more edits AND still toggle, tweak feather/offset/mask, or delete earlier layers!
            if self._editing_mask_layer_id is not None:
                self._on_apply_layer_mask()
            base_img = self._active_layer_base_img()
            if base_img is not None and not base_img.isNull():
                self._layer_base_img = base_img
            if self._result_is_proxy:
                self._recomposite_layers(full_res=True, ensure_result_view=False)
            promoted = self._result_img
            if promoted is None or promoted.isNull():
                return
            self._vp_color_pass_img = None
            self._vp_objid_pass_img = None
            self._raw_input_img = promoted
            self._alpha_input_img = None
            self._composed_input_img = promoted
            self._current_input_size = (promoted.width(), promoted.height())
            self._layers_synced_to_input = True
            self.preview_canvas.clear_custom_compare()
            self.preview_canvas.reset_mask_history()
            self.preview_canvas.clear_mask(record_undo=False)
            self.preview_canvas.set_input_image(promoted, reset_view=False)
            self._switch_to_mode("input")
            self._update_action_states()
            self._set_status(
                f"Result promoted to Input — {len(self._layers)} Edit Layer(s) preserved."
            )
            return

        self._vp_color_pass_img = None
        self._vp_objid_pass_img = None
        self._raw_input_img = self._result_img
        self._alpha_input_img = None
        self._composed_input_img = self._raw_input_img
        self._current_input_size = (self._raw_input_img.width(), self._raw_input_img.height())
        self._reset_input_session(interaction_id=self._last_interaction_id, clear_mask=True)
        self.preview_canvas.clear_custom_compare()
        self.preview_canvas.set_input_image(self._composed_input_img, reset_view=False)
        self._switch_to_mode("input")
        self._update_action_states()
        self._set_status("Result promoted to Input for iterative refinement.")

    @Slot()
    def _on_upscale_4k(self) -> None:
        self._on_upscale_target("4K")

    @Slot(str)
    def _on_upscale_target(self, target_res: str = "4K") -> None:
        if self._is_busy():
            return
        res_u = (target_res or "4K").strip().upper()
        if res_u not in ("2K", "4K"):
            res_u = "4K"
        if self._result_img is None or self._result_img.isNull():
            self._set_status("Generate or load a Result first before upscaling.")
            return

        if self._using_gflow():
            if not find_gflow_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    "Google Flow CLI ('gflow') not found. Install `gflow-cli` and run `gflow auth login`.",
                    is_error=True,
                )
                return
            if not self._last_gflow_media_id:
                self._set_status(
                    "Google Flow upscale only works on images generated with Google Flow (gflow).",
                    is_error=True,
                )
                return
            job = {
                "input_img": self._result_img,
                "input_bytes": b"",
                "input_mime": "image/png",
                "geo_ref_bytes": None,
                "geo_ref_mime": "image/png",
                "mask_img": None,
                "mask_bytes": None,
                "square_pad_info": None,
                "feather_px": 0,
                "user_prompt": self.prompt_edit.toPlainText(),
                "photorealism": False,
                "raw_prompt": False,
                "upscale_mode": True,
                "is_batch_or_multi": False,
                "model": self.config.model,
                "resolution": res_u,
                "gflow_upscale_media_id": self._last_gflow_media_id,
                "gflow_upscale_project_id": self._last_gflow_project_id,
                "previous_interaction_id": None,
                "reference_payloads": [],
                "source": self.source_combo.currentText(),
                "channel": self._last_grab_channel,
                "background": self.background_btn.isChecked(),
                "input_width": self._result_img.width(),
                "input_height": self._result_img.height(),
                "send_width": self._result_img.width(),
                "send_height": self._result_img.height(),
                "label": f"gflow Upscale {res_u}",
            }
            self._enqueue_jobs([job])
            return

        if self._composed_input_img is None or self._composed_input_img.isNull():
            self._set_status("Original Grab input is required as geometry anchor.")
            return
        api_key = self._get_active_api_key()
        if not api_key:
            self.api_section.set_expanded(True)
            if self._using_agy():
                msg = f"Upscale {res_u} requires a Gemini or RunningHub API key (Antigravity CLI outputs ~1K)."
            elif self._using_runninghub():
                msg = "Enter and save your RunningHub API key first."
            else:
                msg = "Enter and save your Gemini API key first."
            self._set_status(msg, is_error=True)
            return

        if is_nb3_model(self.config.model):
            self._run_nb3_direct_upscale(res_u, self._result_img)
            return

        send_res = self._result_img
        send_geo = self._composed_input_img
        pad_info = None
        pad_ratio = ""
        upscale_model = (
            "gemini-nano-banana-2.1"
            if self.config.model in ("gemini-3.1-flash-lite-image", ANTIGRAVITY_CLI_MODEL)
            else self.config.model
        )
        try:
            with self._busy_cursor(f"Preparing {res_u} upscale payload..."):
                if self.pad_square_chk.isChecked():
                    send_res, pad_info, pad_ratio = self._pad_for_model(send_res, upscale_model)
                    if pad_info is not None:
                        send_geo, _ = pad_image_to_aspect_ratio(send_geo, pad_ratio, tolerance=0.0)
                in_bytes, in_mime = qimage_to_payload_bytes(send_res)
                geo_bytes, geo_mime = qimage_to_payload_bytes(send_geo)
                refs = self._load_reference_payloads()
        except Exception as exc:
            self._set_status(f"Failed to prepare upscale payload: {exc}", is_error=True)
            return

        job = {
            "input_img": self._result_img,
            "input_bytes": in_bytes,
            "input_mime": in_mime,
            "geo_ref_bytes": geo_bytes,
            "geo_ref_mime": geo_mime,
            "mask_img": None,
            "mask_bytes": None,
            "square_pad_info": pad_info,
            "padded_ratio": pad_ratio if pad_info is not None else "",
            "feather_px": 0,
            "user_prompt": self.prompt_edit.toPlainText(),
            "photorealism": False,
            "raw_prompt": False,
            "upscale_mode": True,
            "is_batch_or_multi": False,
            "model": upscale_model,
            "resolution": res_u,
            "previous_interaction_id": None,
            "reference_payloads": refs,
            "source": self.source_combo.currentText(),
            "channel": self._last_grab_channel,
            "background": self.background_btn.isChecked(),
            "input_width": self._result_img.width(),
            "input_height": self._result_img.height(),
            "send_width": send_res.width(),
            "send_height": send_res.height(),
            "label": "4K Upscale (Aligned)" if pad_info is not None else "4K Upscale",
        }
        self._enqueue_jobs([job])

    @Slot()
    def _on_upscale_8k(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab, load, or generate an image first before upscaling to 8K.", is_error=True)
            return
        if not self._require_nb3_api_key("Upscale 8K"):
            return
        self._run_nb3_direct_upscale("8K", target)

    def _run_nb3_direct_upscale(self, target_res: str, source_img: QtGui.QImage) -> None:
        try:
            with self._busy_cursor(f"Preparing Nano Banana 3 {target_res} direct upscale..."):
                in_bytes, in_mime = qimage_to_payload_bytes(source_img, force_png=True)
        except Exception as exc:
            self._set_status(f"Failed to prepare {target_res} upscale payload: {exc}", is_error=True)
            return

        job = {
            "input_img": self._composed_input_img if self._composed_input_img is not None else source_img,
            "input_bytes": in_bytes,
            "input_mime": in_mime,
            "geo_ref_bytes": None,
            "geo_ref_mime": "image/png",
            "mask_img": None,
            "mask_bytes": None,
            "markup_png_bytes": None,
            "crop_rect": None,
            "crop_base_size": source_img.size(),
            "square_pad_info": None,
            "feather_px": 0,
            "user_prompt": f"Direct {target_res} Upscale",
            "photorealism": False,
            "raw_prompt": True,
            "upscale_mode": True,
            "nb3_task": "upscale",
            "thinking_level": self.config.thinking_level,
            "background_mode": "auto",
            "force_png_output": True,
            "multi_output": False,
            "edit_kind": "upscale",
            "is_batch_or_multi": False,
            "model": self._active_nb3_model(),
            "resolution": target_res,
            "previous_interaction_id": None,
            "reference_payloads": [],
            "source": self.source_combo.currentText(),
            "channel": self._last_grab_channel,
            "background": self.background_btn.isChecked(),
            "input_width": source_img.width(),
            "input_height": source_img.height(),
            "send_width": source_img.width(),
            "send_height": source_img.height(),
            "label": f"{target_res} Upscale (NB3)",
        }
        self._enqueue_jobs([job])

    # ------------------------------------------------------------------ Nano Banana 3 Edit Studio
    def _apply_recolor_swatch_style(self) -> None:
        self.recolor_swatch_btn.setStyleSheet(
            f"background-color: {self._recolor_hex}; border: 1px solid #d0d0d0; border-radius: 3px;"
        )

    @Slot(bool)
    def _on_edit_tools_toggled(self, checked: bool) -> None:
        self.edit_bar.setVisible(checked)
        if checked:
            if self.preview_canvas.mode() in ("ab", "ghost", "diff"):
                target_mode = (
                    "result"
                    if (self._result_img is not None and not self._result_img.isNull())
                    else "input"
                )
                self._switch_to_mode(target_mode)
            self._update_edit_tools_ui()
        else:
            self.preview_canvas.set_edit_mode("none")
            self.edit_segment_btn.setChecked(False)
            self.edit_box_btn.setChecked(False)
            self.edit_move_btn.setChecked(False)

    def _select_edit_mode(self, mode: str) -> None:
        self.edit_segment_btn.setChecked(mode == "segment")
        self.edit_box_btn.setChecked(mode == "box")
        self.edit_move_btn.setChecked(mode == "move")
        if mode in ("box", "move", "segment"):
            self.preview_canvas.set_mask_paint_mode(False)
            if self.preview_canvas.mode() in ("ab", "ghost", "diff"):
                target_mode = (
                    "result"
                    if (self._result_img is not None and not self._result_img.isNull())
                    else "input"
                )
                self._switch_to_mode(target_mode)
        self.preview_canvas.set_edit_mode(mode)
        self._update_edit_tools_ui()

    def _get_edit_target_image(self) -> Optional[QtGui.QImage]:
        if (
            self.preview_canvas.mode() == "result"
            and self._result_img is not None
            and not self._result_img.isNull()
        ):
            return self._result_img
        if self._composed_input_img is not None and not self._composed_input_img.isNull():
            return self._composed_input_img
        if self._result_img is not None and not self._result_img.isNull():
            return self._result_img
        return None

    def _update_edit_tools_ui(self) -> None:
        if not hasattr(self, "edit_target_label"):
            return
        is_result = (
            self.preview_canvas.mode() == "result"
            and self._result_img is not None
            and not self._result_img.isNull()
        )
        tgt = "Result" if is_result else "Input"
        has_sel = self.preview_canvas.has_edit_selection()
        has_move = self.preview_canvas.has_move_target()
        has_seg_sel = self.preview_canvas.has_segment_selection()
        has_seg_map = self.preview_canvas.has_segment_map()
        has_mask = self.preview_canvas.has_mask()
        sx, sy, flip_h, rot_deg = self.preview_canvas.get_move_transform()
        has_xform = flip_h or rot_deg != 0 or abs(sx - 1.0) > 0.03 or abs(sy - 1.0) > 0.03
        q_count = len(self._edit_queue)

        if has_move:
            hint = "Move ready — click another object to auto-queue, or click Generate Edits"
        elif has_seg_sel:
            n_obj = self.preview_canvas.get_selected_object_count()
            obj_txt = f"{n_obj} objects selected" if n_obj > 1 else "Object selected"
            hint = f"{obj_txt} — drag/resize, Shift+Click more, or + Remove / + Recolor"
        elif has_sel:
            hint = "Box active — drag corners to resize or click + Remove / + Recolor / + Replace"
        elif has_mask:
            hint = "Mask active — click + Remove / + Recolor / + Replace to queue"
        elif self.preview_canvas.get_edit_mode() == "segment" and has_seg_map:
            hint = "Click an object (Shift+Click for multi-select)"
        elif q_count > 0:
            hint = f"{q_count} edit(s) queued — select more or click Generate Edits"
        else:
            hint = "Analyze Scene, Draw Box, or Mask"
        self.edit_target_label.setText(f"Target: {tgt} · {hint}")

        if hasattr(self, "edit_flip_h_btn"):
            self.edit_flip_h_btn.blockSignals(True)
            self.edit_flip_h_btn.setChecked(flip_h)
            self.edit_flip_h_btn.blockSignals(False)
            self.edit_flip_h_btn.setEnabled(has_sel and not self._is_busy())
        if hasattr(self, "edit_rot_ccw_btn"):
            self.edit_rot_ccw_btn.setEnabled(has_sel and not self._is_busy())
            self.edit_rot_cw_btn.setEnabled(has_sel and not self._is_busy())
            self.edit_rot_reset_btn.setEnabled((has_xform or has_move) and not self._is_busy())
            self.edit_rot_reset_btn.setText(f"{rot_deg:+d}°" if rot_deg != 0 else "0°")

        if hasattr(self, "edit_apply_move_btn") and not self._is_busy():
            can_queue_move = has_sel and (has_move or has_xform) and self._get_edit_target_image() is not None
            self.edit_apply_move_btn.setEnabled(can_queue_move)
            self.edit_clear_btn.setEnabled(has_sel or has_move)
            self.edit_segment_btn.setEnabled(has_seg_map and self._get_edit_target_image() is not None)
        self._refresh_edit_queue_ui()

    @Slot()
    def _on_edit_flip_h(self) -> None:
        if not self.preview_canvas.has_edit_selection():
            self.edit_flip_h_btn.setChecked(False)
            self._set_status("Select an object or draw a Box first to mirror it.", is_error=True)
            return
        self.preview_canvas.toggle_move_flip_h()
        self._update_edit_tools_ui()

    def _on_edit_rotate_delta(self, delta_deg: int) -> None:
        if not self.preview_canvas.has_edit_selection():
            self._set_status("Select an object or draw a Box first to rotate it.", is_error=True)
            return
        self.preview_canvas.rotate_move_by(delta_deg)
        self._update_edit_tools_ui()

    @Slot()
    def _on_edit_rotate_reset(self) -> None:
        self.preview_canvas.reset_move_transform()
        self._update_edit_tools_ui()

    def _sync_canvas_queued_edits(self) -> None:
        if not self._edit_queue:
            self.preview_canvas.set_queued_edits([])
            return
        q_mode = self._queue_target_mode
        if q_mode == "result" and self._result_img is not None and not self._result_img.isNull():
            q_size = self._result_img.size()
        elif self._composed_input_img is not None and not self._composed_input_img.isNull():
            q_size = self._composed_input_img.size()
        else:
            q_size = None
        self.preview_canvas.set_queued_edits(
            self._edit_queue, target_mode=q_mode, source_size=q_size
        )

    def _ensure_queue_target_mode(self) -> None:
        if not self._edit_queue:
            self._queue_target_mode = (
                "result"
                if (
                    self.preview_canvas.mode() == "result"
                    and self._result_img is not None
                    and not self._result_img.isNull()
                )
                else "input"
            )

    @staticmethod
    def _clone_edit_ops(ops: List[PendingEditOp]) -> List[PendingEditOp]:
        return [
            dc_replace(
                op,
                sel_box=QtCore.QRectF(op.sel_box) if op.sel_box is not None else None,
                target_box=QtCore.QRectF(op.target_box) if op.target_box is not None else None,
            )
            for op in ops
        ]

    def _push_edit_queue_undo(self) -> None:
        snap = (self._queue_target_mode, self._clone_edit_ops(self._edit_queue))
        self._edit_queue_undo_stack.append(snap)
        if len(self._edit_queue_undo_stack) > 40:
            self._edit_queue_undo_stack.pop(0)
        self._edit_queue_redo_stack.clear()

    def _undo_edit_queue(self) -> bool:
        if not self._edit_queue_undo_stack:
            return False
        self._edit_queue_redo_stack.append(
            (self._queue_target_mode, self._clone_edit_ops(self._edit_queue))
        )
        mode, ops = self._edit_queue_undo_stack.pop()
        self._queue_target_mode = mode
        self._edit_queue = self._clone_edit_ops(ops)
        if self._edit_queue:
            self._next_edit_op_id = max(
                self._next_edit_op_id, max(op.op_id for op in self._edit_queue) + 1
            )
        self._close_edit_op_editor()
        self._sync_canvas_queued_edits()
        self._refresh_edit_queue_ui()
        self._set_status(f"Undid edit box change ({len(self._edit_queue)} queued).")
        return True

    def _redo_edit_queue(self) -> bool:
        if not self._edit_queue_redo_stack:
            return False
        self._edit_queue_undo_stack.append(
            (self._queue_target_mode, self._clone_edit_ops(self._edit_queue))
        )
        mode, ops = self._edit_queue_redo_stack.pop()
        self._queue_target_mode = mode
        self._edit_queue = self._clone_edit_ops(ops)
        if self._edit_queue:
            self._next_edit_op_id = max(
                self._next_edit_op_id, max(op.op_id for op in self._edit_queue) + 1
            )
        self._close_edit_op_editor()
        self._sync_canvas_queued_edits()
        self._refresh_edit_queue_ui()
        self._set_status(f"Redid edit box change ({len(self._edit_queue)} queued).")
        return True

    def _duplicate_selected_edit_op(self) -> Optional[PendingEditOp]:
        if self._is_busy() or not self._edit_queue:
            return None
        src = self._find_queued_op(self._editing_op_id) or self._edit_queue[-1]
        self._push_edit_queue_undo()
        offset = QtCore.QPointF(24.0, 24.0)
        new_sel = QtCore.QRectF(src.sel_box).translated(offset) if src.sel_box is not None else None
        new_tgt = QtCore.QRectF(src.target_box).translated(offset) if src.target_box is not None else None
        dup = dc_replace(
            src,
            op_id=self._next_edit_op_id,
            sel_box=new_sel,
            target_box=new_tgt,
        )
        self._next_edit_op_id += 1
        self._edit_queue.append(dup)
        self._sync_canvas_queued_edits()
        self._refresh_edit_queue_ui()
        self._on_edit_queued_op(dup.op_id)
        self._set_status(f"Duplicated #{src.op_id} as #{dup.op_id} — click Resize / Move to reposition.")
        return dup

    def _clear_edit_queue(self) -> None:
        if self._edit_queue:
            self._push_edit_queue_undo()
        self._edit_queue.clear()
        self._next_edit_op_id = 1
        self._queue_target_mode = "input"
        self._close_edit_op_editor()
        self.preview_canvas.set_queued_edits([])
        self._refresh_edit_queue_ui()

    def _remove_edit_op(self, op_id: int) -> None:
        if any(op.op_id == op_id for op in self._edit_queue):
            self._push_edit_queue_undo()
        self._edit_queue = [op for op in self._edit_queue if op.op_id != op_id]
        if self._editing_op_id == op_id:
            self._close_edit_op_editor()
        self._sync_canvas_queued_edits()
        self._refresh_edit_queue_ui()

    def _find_queued_op(self, op_id: Optional[int]) -> Optional[PendingEditOp]:
        if op_id is None:
            return None
        return next((op for op in self._edit_queue if op.op_id == op_id), None)

    @Slot(int)
    def _on_edit_queued_op(self, op_id: int) -> None:
        op = self._find_queued_op(op_id)
        if op is None:
            return
        self._editing_op_id = op_id
        kind_lbl = "Prompt" if op.kind == "replace" else op.kind.title()
        self.edit_op_editor_label.setText(f"Editing #{op.op_id} {kind_lbl}:")
        if op.kind == "recolor":
            hx = op.color_hex or self._recolor_hex
            self.edit_op_swatch_btn.setStyleSheet(
                f"background-color: {hx}; border: 1px solid #d0d0d0; border-radius: 3px;"
            )
            self.edit_op_swatch_btn.setVisible(True)
        else:
            self.edit_op_swatch_btn.setVisible(False)
        self.edit_op_prompt_edit.blockSignals(True)
        self.edit_op_prompt_edit.setText(op.note)
        self.edit_op_prompt_edit.blockSignals(False)
        self.edit_op_editor_bar.setVisible(True)
        self.edit_op_prompt_edit.setFocus()
        self.edit_op_prompt_edit.selectAll()
        self.preview_canvas.set_highlighted_edit_op(op_id)
        for oid, btn in self._edit_chip_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(oid == op_id)
            btn.blockSignals(False)

    @Slot(str)
    def _on_editing_op_prompt_changed(self, text: str) -> None:
        op = self._find_queued_op(self._editing_op_id)
        if op is None:
            return
        op.note = text.strip()
        btn = self._edit_chip_buttons.get(op.op_id)
        if btn is not None:
            btn.setText(op.short_label(include_note=True))
            note_tip = f"\nPrompt: {op.note}" if op.note else "\n(no box prompt yet)"
            btn.setToolTip(f"{op.short_label()}{note_tip}\nClick to edit this box's prompt")
        self.preview_canvas.update()

    @Slot()
    def _on_pick_editing_op_color(self) -> None:
        op = self._find_queued_op(self._editing_op_id)
        if op is None or op.kind != "recolor":
            return
        chosen = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(op.color_hex or self._recolor_hex), self, "Select Box Recolor Hue"
        )
        if chosen.isValid():
            op.color_hex = chosen.name().upper()
            self.edit_op_swatch_btn.setStyleSheet(
                f"background-color: {op.color_hex}; border: 1px solid #d0d0d0; border-radius: 3px;"
            )
            btn = self._edit_chip_buttons.get(op.op_id)
            if btn is not None:
                btn.setText(op.short_label(include_note=True))
            self.preview_canvas.update()

    @Slot()
    def _on_rebox_editing_op(self) -> None:
        op = self._find_queued_op(self._editing_op_id)
        if op is None or op.sel_box is None:
            return
        sel_b = QtCore.QRectF(op.sel_box)
        tgt_b = QtCore.QRectF(op.target_box) if op.target_box is not None else None
        kind = op.kind
        note = op.note
        flip_h = op.flip_h
        rot_deg = op.rotate_deg
        if kind == "recolor" and op.color_hex:
            self._recolor_hex = op.color_hex
            self._apply_recolor_swatch_style()

        self._remove_edit_op(op.op_id)
        self._select_edit_mode("move" if kind == "move" else "box")
        self.preview_canvas.set_edit_selection(sel_b, tgt_b)
        if kind == "move":
            if flip_h:
                self.preview_canvas.set_move_flip_h(True)
            if rot_deg != 0:
                self.preview_canvas.set_move_rotate_deg(rot_deg)
        if kind == "replace" and note:
            self.prompt_edit.setPlainText(note)
        self._update_edit_tools_ui()
        kind_lbl = "Prompt" if kind == "replace" else kind.title()
        self._set_status(
            f"Editing #{op.op_id} box handles — move/resize it, then click + {kind_lbl} to re-queue."
        )

    @Slot()
    def _on_restore_last_edits(self) -> None:
        if self._is_busy() or not self._last_edit_queue:
            return
        self._edit_queue = [
            dc_replace(
                op,
                sel_box=QtCore.QRectF(op.sel_box) if op.sel_box is not None else None,
                target_box=QtCore.QRectF(op.target_box) if op.target_box is not None else None,
            )
            for op in self._last_edit_queue
        ]
        self._queue_target_mode = self._last_edit_target_mode
        self._next_edit_op_id = max(op.op_id for op in self._edit_queue) + 1
        self._close_edit_op_editor()
        if not self.edit_tools_toggle_btn.isChecked():
            self.edit_tools_toggle_btn.setChecked(True)
        if self._last_edit_target_mode in ("input", "result"):
            self._switch_to_mode(self._last_edit_target_mode)
        self._sync_canvas_queued_edits()
        self._refresh_edit_queue_ui()
        self._set_status(
            f"Restored {len(self._edit_queue)} edit box(es) on {self._last_edit_target_mode.title()} — click any box to edit and re-run."
        )

    @Slot()
    def _close_edit_op_editor(self) -> None:
        self._editing_op_id = None
        if hasattr(self, "edit_op_editor_bar"):
            self.edit_op_editor_bar.setVisible(False)
        if hasattr(self, "preview_canvas"):
            self.preview_canvas.set_highlighted_edit_op(None)
        for btn in getattr(self, "_edit_chip_buttons", {}).values():
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(False)

    def _refresh_edit_queue_ui(self) -> None:
        if not hasattr(self, "edit_queue_bar"):
            return
        self._edit_chip_buttons.clear()
        while self.edit_queue_chips_layout.count():
            item = self.edit_queue_chips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for op in self._edit_queue:
            pill = QtWidgets.QFrame()
            pill_lay = QtWidgets.QHBoxLayout(pill)
            pill_lay.setContentsMargins(0, 0, 0, 0)
            pill_lay.setSpacing(1)

            chip = QtWidgets.QPushButton(op.short_label(include_note=True))
            chip.setObjectName("AccentToggle")
            chip.setCheckable(True)
            chip.setChecked(op.op_id == self._editing_op_id)
            chip.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
            note_tip = f"\nPrompt: {op.note}" if op.note else "\n(no box prompt yet)"
            chip.setToolTip(f"{op.short_label()}{note_tip}\nClick to edit this box's prompt")
            oid = op.op_id
            chip.clicked.connect(lambda _=False, _oid=oid: self._on_edit_queued_op(_oid))
            self._edit_chip_buttons[oid] = chip

            rm_btn = QtWidgets.QPushButton("×")
            rm_btn.setObjectName("GhostBtn")
            rm_btn.setFixedWidth(dp(22))
            rm_btn.setToolTip(f"Remove #{oid} from queue")
            rm_btn.clicked.connect(lambda _=False, _oid=oid: self._remove_edit_op(_oid))

            pill_lay.addWidget(chip)
            pill_lay.addWidget(rm_btn)
            self.edit_queue_chips_layout.addWidget(pill)

        active_move_ready = (
            self.preview_canvas.has_edit_selection() and self.preview_canvas.has_move_target()
        )
        if active_move_ready:
            active_chip = QtWidgets.QPushButton("Active Move (ready)")
            active_chip.setObjectName("GhostBtn")
            active_chip.setEnabled(False)
            active_chip.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
            self.edit_queue_chips_layout.addWidget(active_chip)

        q_count = len(self._edit_queue)
        total_ops = q_count + (1 if active_move_ready else 0)
        self.edit_queue_bar.setVisible(total_ops > 0)
        self.edit_generate_queue_btn.setText(f"Generate Edits ({total_ops})")
        self.edit_generate_queue_btn.setEnabled(total_ops > 0 and not self._is_busy())
        self.edit_clear_queue_btn.setEnabled(q_count > 0 and not self._is_busy())
        if hasattr(self, "generate_btn") and not self._is_busy():
            self.generate_btn.setText(
                f"Generate Edits ({total_ops})" if total_ops > 0 else "Generate AI"
            )
        if hasattr(self, "edit_restore_last_btn"):
            can_restore = bool(self._last_edit_queue) and len(self._edit_queue) == 0
            self.edit_restore_last_btn.setVisible(can_restore)
            self.edit_restore_last_btn.setText(f"↺ Restore ({len(self._last_edit_queue)})")
            self.edit_restore_last_btn.setEnabled(can_restore and not self._is_busy())

    def _capture_selection_for_queue(self, target: QtGui.QImage) -> Tuple[Optional[QtCore.QRectF], Optional[QtGui.QImage]]:
        """Extract active selection box and/or mask resized to target dimensions, then clear active selection."""
        sel_box = self.preview_canvas.get_selection_box()
        seg_mask = self.preview_canvas.get_segment_mask()
        paint_mask = self.preview_canvas.get_mask_image() if self.preview_canvas.has_mask() else None
        mask_img = seg_mask if seg_mask is not None else paint_mask
        if mask_img is not None and not mask_img.isNull() and mask_img.size() != target.size():
            mask_img = mask_img.scaled(target.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        if sel_box is None and mask_img is not None:
            from .mask_tools import compute_mask_bbox

            bbox = compute_mask_bbox(mask_img)
            if bbox is not None:
                x0, y0, x1, y1 = bbox
                sel_box = QtCore.QRectF(float(x0), float(y0), float(x1 - x0), float(y1 - y0))
        return sel_box, mask_img

    def _require_nb3_api_key(self, action_name: str) -> bool:
        if self._using_gflow():
            if not find_gflow_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    f"{action_name} requires `gflow` CLI (`uv tool install gflow-cli` + `gflow auth login`).",
                    is_error=True,
                )
                return False
            return True
        api_key = self._get_active_api_key()
        if not api_key:
            self.api_section.set_expanded(True)
            prov_lbl = "RunningHub" if self._using_runninghub() else "Gemini"
            self._set_status(
                f"{action_name} uses Nano Banana 3 and requires a {prov_lbl} API key.",
                is_error=True,
            )
            return False
        return True

    @Slot()
    def _on_pick_recolor_color(self) -> None:
        chosen = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self._recolor_hex), self, "Select Target Recolor Hue"
        )
        if chosen.isValid():
            self._recolor_hex = chosen.name().upper()
            self._apply_recolor_swatch_style()

    def _dispatch_nb3_edit_job(
        self,
        *,
        target_img: QtGui.QImage,
        prompt_text: str,
        label: str,
        edit_kind: str,
        resolution: Optional[str] = None,
        thinking_level: str = "high",
        background_mode: str = "auto",
        force_png_output: bool = True,
        multi_output: bool = False,
        layer_names: Optional[List[str]] = None,
        use_box_markup: bool = False,
        use_hard_mask: bool = False,
        include_refs: bool = False,
    ) -> None:
        sel_box = self.preview_canvas.get_selection_box()
        move_box = self.preview_canvas.get_move_target_box()
        seg_mask = self.preview_canvas.get_segment_mask() if use_hard_mask else None
        mask_img = seg_mask if seg_mask is not None else (self.preview_canvas.get_mask_image() if use_hard_mask else None)
        if mask_img is not None and not mask_img.isNull() and mask_img.size() != target_img.size():
            mask_img = mask_img.scaled(target_img.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)

        markup_bytes: Optional[bytes] = None
        mask_bytes: Optional[bytes] = None
        try:
            with self._busy_cursor(f"Preparing {label}..."):
                in_bytes, in_mime = qimage_to_payload_bytes(target_img, force_png=True)
                if use_box_markup and sel_box is not None:
                    marked = render_visual_markup(target_img, sel_box, move_box)
                    markup_bytes, _ = qimage_to_payload_bytes(marked, force_png=True)
                elif mask_img is not None:
                    mask_bytes, _ = qimage_to_payload_bytes(mask_img, force_png=True)
                refs = self._load_reference_payloads() if include_refs else []
        except Exception as exc:
            self._set_status(f"Failed to prepare {label} payload: {exc}", is_error=True)
            return

        res = resolution or (
            self.config.resolution
            if self.config.resolution in ("1K", "2K", "4K", "8K")
            else "2K"
        )
        job = {
            "input_img": self._composed_input_img if self._composed_input_img is not None else target_img,
            "edit_base_img": target_img,
            "input_bytes": in_bytes,
            "input_mime": in_mime,
            "geo_ref_bytes": None,
            "geo_ref_mime": "image/png",
            "mask_img": mask_img,
            "mask_bytes": mask_bytes,
            "markup_png_bytes": markup_bytes,
            "crop_rect": None,
            "crop_base_size": target_img.size(),
            "square_pad_info": None,
            "feather_px": self.feather_slider.value(),
            "user_prompt": prompt_text,
            "photorealism": False,
            "raw_prompt": True,
            "upscale_mode": False,
            "nb3_task": None,
            "thinking_level": thinking_level,
            "background_mode": background_mode,
            "force_png_output": force_png_output,
            "multi_output": multi_output,
            "edit_kind": edit_kind,
            "layer_names": layer_names or [],
            "is_batch_or_multi": False,
            "model": self._active_nb3_model(),
            "resolution": res,
            "previous_interaction_id": None,
            "reference_payloads": refs,
            "source": self.source_combo.currentText(),
            "channel": self._last_grab_channel,
            "background": self.background_btn.isChecked(),
            "input_width": target_img.width(),
            "input_height": target_img.height(),
            "send_width": target_img.width(),
            "send_height": target_img.height(),
            "label": label,
        }
        self._enqueue_jobs([job])

    @Slot()
    def _on_edit_analyze_scene(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        if not self._require_nb3_api_key("Analyze Scene"):
            return
        prompt = build_dense_map_prompt("instances")
        self._dispatch_nb3_edit_job(
            target_img=target,
            prompt_text=prompt,
            label="NB3 Analyze Objects",
            edit_kind="analyze_segments",
            resolution="1K",
            thinking_level="high",
            force_png_output=True,
        )

    def _commit_active_move_to_queue(self, *, quiet: bool = False) -> Optional[PendingEditOp]:
        target = self._get_edit_target_image()
        if target is None:
            if not quiet:
                self._set_status("Grab or load an image first.", is_error=True)
            return None
        sel_box = self.preview_canvas.get_selection_box()
        move_box = self.preview_canvas.get_move_target_box()
        sx, sy, flip_h, rot_deg = self.preview_canvas.get_move_transform()
        has_xform = flip_h or rot_deg != 0 or abs(sx - 1.0) > 0.03 or abs(sy - 1.0) > 0.03
        if sel_box is None or (move_box is None and not has_xform):
            if not quiet:
                self._set_status(
                    "Select an object, then drag/resize/flip/rotate it before clicking + Move.",
                    is_error=True,
                )
            return None
        if move_box is None:
            move_box = QtCore.QRectF(sel_box)
        seg_mask = self.preview_canvas.get_segment_mask()
        if seg_mask is not None and not seg_mask.isNull() and seg_mask.size() != target.size():
            seg_mask = seg_mask.scaled(target.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        cutout_pix = self.preview_canvas._selected_seg_cutout_pix
        obj_cnt = self.preview_canvas.get_selected_object_count()
        op = PendingEditOp(
            op_id=self._next_edit_op_id,
            kind="move",
            sel_box=sel_box,
            target_box=move_box,
            mask_img=seg_mask,
            cutout_pix=cutout_pix,
            scale_x=sx,
            scale_y=sy,
            flip_h=flip_h,
            rotate_deg=rot_deg,
            note="",
            object_count=obj_cnt,
        )
        self._ensure_queue_target_mode()
        self._push_edit_queue_undo()
        self._next_edit_op_id += 1
        self._edit_queue.append(op)
        self._sync_canvas_queued_edits()
        self.preview_canvas.clear_edit_selection()
        self._refresh_edit_queue_ui()
        prefix = "Auto-queued" if quiet else "Queued"
        self._set_status(
            f"{prefix} {op.short_label()} — keep editing or click Generate Edits ({len(self._edit_queue)})."
        )
        return op

    @Slot()
    def _on_auto_commit_move(self) -> None:
        if not self._is_busy():
            self._commit_active_move_to_queue(quiet=True)

    @Slot()
    def _on_edit_apply_move(self) -> None:
        if self._is_busy():
            return
        self._commit_active_move_to_queue(quiet=False)

    @Slot()
    def _on_edit_remove(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        obj_cnt = self.preview_canvas.get_selected_object_count()
        sel_box, mask_img = self._capture_selection_for_queue(target)
        notes = self.prompt_edit.toPlainText().strip()
        if sel_box is None and mask_img is None and not notes:
            self._set_status(
                "Click an object, draw a Box, paint a Mask, or type what to remove in the Prompt box.",
                is_error=True,
            )
            return
        op_note = notes if (sel_box is None and mask_img is None) else ""
        op = PendingEditOp(
            op_id=self._next_edit_op_id,
            kind="remove",
            sel_box=sel_box,
            mask_img=mask_img,
            note=op_note,
            object_count=obj_cnt,
        )
        self._ensure_queue_target_mode()
        self._push_edit_queue_undo()
        self._next_edit_op_id += 1
        self._edit_queue.append(op)
        self._sync_canvas_queued_edits()
        self.preview_canvas.clear_edit_selection()
        if self.preview_canvas.has_mask():
            self.preview_canvas.clear_mask()
        self._refresh_edit_queue_ui()
        self._set_status(
            f"Queued {op.short_label()} — add more edits or click Generate Edits ({len(self._edit_queue)})."
        )

    @Slot()
    def _on_edit_recolor(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        obj_cnt = self.preview_canvas.get_selected_object_count()
        sel_box, mask_img = self._capture_selection_for_queue(target)
        notes = self.prompt_edit.toPlainText().strip()
        if sel_box is None and mask_img is None and not notes:
            self._set_status(
                "Click an object, draw a Box, paint a Mask, or describe the target surface in the Prompt box.",
                is_error=True,
            )
            return
        op_note = notes if (sel_box is None and mask_img is None) else ""
        op = PendingEditOp(
            op_id=self._next_edit_op_id,
            kind="recolor",
            sel_box=sel_box,
            mask_img=mask_img,
            color_hex=self._recolor_hex,
            note=op_note,
            object_count=obj_cnt,
        )
        self._ensure_queue_target_mode()
        self._push_edit_queue_undo()
        self._next_edit_op_id += 1
        self._edit_queue.append(op)
        self._sync_canvas_queued_edits()
        self.preview_canvas.clear_edit_selection()
        if self.preview_canvas.has_mask():
            self.preview_canvas.clear_mask()
        self._refresh_edit_queue_ui()
        self._set_status(
            f"Queued {op.short_label()} — add more edits or click Generate Edits ({len(self._edit_queue)})."
        )

    @Slot()
    def _on_edit_replace(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        desc = self.prompt_edit.toPlainText().strip()
        obj_cnt = self.preview_canvas.get_selected_object_count()
        sel_box, mask_img = self._capture_selection_for_queue(target)
        if not desc and sel_box is None and mask_img is None:
            self._set_status(
                "Draw a Box/Mask or enter what to replace with in the Prompt box.",
                is_error=True,
            )
            return
        op = PendingEditOp(
            op_id=self._next_edit_op_id,
            kind="replace",
            sel_box=sel_box,
            mask_img=mask_img,
            note=desc,
            object_count=obj_cnt,
        )
        self._ensure_queue_target_mode()
        self._push_edit_queue_undo()
        self._next_edit_op_id += 1
        self._edit_queue.append(op)
        self._sync_canvas_queued_edits()
        self.preview_canvas.clear_edit_selection()
        if self.preview_canvas.has_mask():
            self.preview_canvas.clear_mask()
        self._refresh_edit_queue_ui()
        if not desc:
            self._on_edit_queued_op(op.op_id)
            self._set_status(f"Queued #{op.op_id} Prompt — type what to add/replace in the box editor above.")
        else:
            self._set_status(
                f"Queued {op.short_label()} — add more edits or click Generate Edits ({len(self._edit_queue)})."
            )

    @Slot()
    def _on_edit_convert_to_mask(self) -> None:
        """Convert active Edit Studio box/segment selection (or queued edit boxes) into a Brush Mask."""
        target = self._get_edit_target_image()
        if target is None or target.isNull():
            self._set_status("Grab or load an image first.", is_error=True)
            return
        ops: List[PendingEditOp] = []
        if self.preview_canvas.has_edit_selection():
            sel_box = self.preview_canvas.get_selection_box()
            seg_mask = self.preview_canvas.get_segment_mask()
            if seg_mask is not None and not seg_mask.isNull() and seg_mask.size() != target.size():
                seg_mask = seg_mask.scaled(target.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
            ops.append(
                PendingEditOp(
                    op_id=0,
                    kind="replace",
                    sel_box=sel_box,
                    mask_img=seg_mask,
                )
            )
        elif self._edit_queue:
            ops = list(self._edit_queue)

        if not ops:
            self._set_status("Draw a box, click a segment, or queue an edit first.", is_error=True)
            return

        mask_img = build_edit_ops_protection_mask(target.size(), ops, dilate_px=0)
        if mask_img is None or mask_img.isNull():
            self._set_status("Could not build a mask from the current selection.", is_error=True)
            return

        self.preview_canvas.set_mask_image(mask_img, record_undo=True)
        self._on_show_mask_toggled(True)
        self.edit_tools_toggle_btn.setChecked(False)
        self.mask_toggle_btn.setChecked(True)
        self._update_mask_status_label()
        self._set_status("Converted Edit selection into Brush Mask — paint or erase to refine edges.")

    @staticmethod
    def _payload_max_dim_for_resolution(resolution: str) -> Optional[int]:
        """Cap ONLY temporary upload dimensions for huge 5K-12K inputs without touching full-res canvas."""
        res_u = (resolution or "2K").strip().upper()
        if res_u == "1K":
            return 2048
        if res_u == "2K":
            return 2560
        if res_u == "4K":
            return 4096
        return None

    @Slot()
    def _on_edit_generate_queue(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        if not self._require_nb3_api_key("Generate Edits"):
            return

        ops = list(self._edit_queue)
        # Also include an un-queued active move/transform if present on canvas
        if self.preview_canvas.has_edit_selection() and self.preview_canvas.has_move_target():
            sx, sy, flip_h, rot_deg = self.preview_canvas.get_move_transform()
            sel_box = self.preview_canvas.get_selection_box()
            move_box = self.preview_canvas.get_move_target_box()
            seg_mask = self.preview_canvas.get_segment_mask()
            if seg_mask is not None and not seg_mask.isNull() and seg_mask.size() != target.size():
                seg_mask = seg_mask.scaled(target.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
            ops.append(
                PendingEditOp(
                    op_id=self._next_edit_op_id,
                    kind="move",
                    sel_box=sel_box,
                    target_box=move_box,
                    mask_img=seg_mask,
                    cutout_pix=self.preview_canvas._selected_seg_cutout_pix,
                    scale_x=sx,
                    scale_y=sy,
                    flip_h=flip_h,
                    rotate_deg=rot_deg,
                    note="",
                    object_count=self.preview_canvas.get_selected_object_count(),
                )
            )

        if not ops:
            self._set_status("Queue at least one edit (+ Move, + Remove, + Recolor, + Replace) first.", is_error=True)
            return

        self._last_edit_target_mode = (
            "result"
            if (
                self.preview_canvas.mode() == "result"
                and self._result_img is not None
                and not self._result_img.isNull()
            )
            else "input"
        )
        self._last_edit_queue = [
            dc_replace(
                op,
                sel_box=QtCore.QRectF(op.sel_box) if op.sel_box is not None else None,
                target_box=QtCore.QRectF(op.target_box) if op.target_box is not None else None,
            )
            for op in ops
        ]

        g_notes = self.prompt_edit.toPlainText().strip()
        if g_notes and any((op.note or "").strip() == g_notes for op in ops):
            g_notes = ""

        res = (
            self.config.resolution
            if self.config.resolution in ("1K", "2K", "4K", "8K")
            else "2K"
        )
        protect_outside = self.edit_protect_outside_chk.isChecked()
        if not protect_outside:
            res_max_px = {"1K": 1280, "2K": 2200, "4K": 4200, "8K": 8400}.get(res, 2200)
            will_downgrade = max(target.width(), target.height()) > int(res_max_px * 1.35)
            will_clear_layers = bool(self._layers)
            if will_downgrade or will_clear_layers:
                reasons: List[str] = []
                if will_downgrade:
                    reasons.append(
                        f"replace your {target.width()}×{target.height()} image with a full-frame {res} render"
                    )
                if will_clear_layers:
                    reasons.append(f"clear {len(self._layers)} active Edit Layer(s)")
                box = QtWidgets.QMessageBox(self)
                box.setIcon(QtWidgets.QMessageBox.Warning)
                box.setWindowTitle("Protect Outside is OFF")
                box.setText(
                    f"Running Edit Studio at {res} with 'Protect Outside' OFF will "
                    f"{' and '.join(reasons)}.\n\n"
                    "Enable 'Protect Outside' to keep your full original resolution and stack this edit as a layer?"
                )
                btn_enable = box.addButton("Enable Protect Outside", QtWidgets.QMessageBox.AcceptRole)
                btn_full = box.addButton("Continue Full Frame", QtWidgets.QMessageBox.DestructiveRole)
                btn_cancel = box.addButton("Cancel", QtWidgets.QMessageBox.RejectRole)
                box.setDefaultButton(btn_enable)
                exec_dialog(box)
                clicked = box.clickedButton()
                if clicked is btn_cancel or clicked is None:
                    return
                if clicked is btn_enable:
                    self.edit_protect_outside_chk.setChecked(True)
                    protect_outside = True
                elif clicked is not btn_full:
                    return
        feather_pct = float(self.feather_slider.value())
        pad_ratio = self.crop_margin_slider.value() / 100.0
        upload_cap = self._payload_max_dim_for_resolution(res)

        try:
            with self._busy_cursor(f"Preparing {len(ops)} edit(s)..."):
                eff_feather_px = compute_edit_ops_feather_px(
                    target.size(), ops, feather_pct=feather_pct
                )
                protect_mask = (
                    build_edit_ops_protection_mask(
                        target.size(),
                        ops,
                        dilate_px=max(8, eff_feather_px),
                    )
                    if protect_outside
                    else None
                )
                edit_crop_rect = (
                    build_edit_ops_crop_rect(
                        target.size(),
                        ops,
                        pad_ratio=pad_ratio,
                        feather_px=eff_feather_px,
                    )
                    if protect_outside
                    else None
                )
                if edit_crop_rect is not None:
                    send_target = target.copy(edit_crop_rect)
                    crop_ops = crop_edit_ops_to_rect(ops, edit_crop_rect, full_size=target.size())
                    marked = render_multi_edit_markup(send_target, crop_ops)
                else:
                    send_target = target
                    marked = render_multi_edit_markup(target, ops)

                in_bytes, in_mime = qimage_to_payload_bytes(
                    send_target, max_dim=upload_cap, force_png=False
                )
                markup_bytes, _ = qimage_to_payload_bytes(
                    marked, max_dim=upload_cap, force_png=True
                )
                prompt_text = build_multi_edit_prompt(ops, global_notes=g_notes)
                has_replace = any(op.kind == "replace" for op in ops)
                refs = self._load_reference_payloads() if has_replace else []
        except Exception as exc:
            self._set_status(f"Failed to prepare edits: {exc}", is_error=True)
            return

        edit_kind = "multi_edit" if len(ops) > 1 else ops[0].kind
        base_lbl = f"NB3 Multi-Edit ({len(ops)} ops)" if len(ops) > 1 else f"NB3 {ops[0].kind.title()}"
        if edit_crop_rect is not None:
            label = f"{base_lbl} ({res} 1:1 crop {edit_crop_rect.width()}×{edit_crop_rect.height()} → {target.width()}×{target.height()})"
        else:
            label = f"{base_lbl} ({res})"
        job = {
            "input_img": self._composed_input_img if self._composed_input_img is not None else target,
            "edit_base_img": target,
            "input_bytes": in_bytes,
            "input_mime": in_mime,
            "geo_ref_bytes": None,
            "geo_ref_mime": "image/png",
            "mask_img": None,
            "mask_bytes": None,
            "edit_composite_mask": protect_mask,
            "markup_png_bytes": markup_bytes,
            "crop_rect": edit_crop_rect,
            "crop_base_size": target.size(),
            "square_pad_info": None,
            "padded_ratio": "",
            "feather_px": eff_feather_px,
            "user_prompt": prompt_text,
            "photorealism": False,
            "raw_prompt": True,
            "upscale_mode": False,
            "nb3_task": None,
            "thinking_level": "high",
            "background_mode": "auto",
            "force_png_output": True,
            "multi_output": False,
            "edit_kind": edit_kind,
            "layer_names": [],
            "is_batch_or_multi": False,
            "model": self._active_nb3_model(),
            "resolution": res,
            "previous_interaction_id": None,
            "reference_payloads": refs,
            "source": self.source_combo.currentText(),
            "channel": self._last_grab_channel,
            "background": self.background_btn.isChecked(),
            "input_width": target.width(),
            "input_height": target.height(),
            "send_width": send_target.width(),
            "send_height": send_target.height(),
            "edit_ops_json": json.dumps([op.to_dict() for op in ops], ensure_ascii=False),
            "label": label,
        }
        self._enqueue_jobs([job])

    @Slot()
    def _on_edit_cutout(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        if not self._require_nb3_api_key("Cutout (PNG)"):
            return
        has_seg = self.preview_canvas.has_segment_selection()
        has_box = self.preview_canvas.has_edit_selection() and not has_seg
        has_mask = has_seg or (self.preview_canvas.has_mask() and not has_box)
        prompt = build_cutout_prompt(
            has_mask=has_mask,
            has_box=has_box,
            target_text=self.prompt_edit.toPlainText(),
        )
        self._dispatch_nb3_edit_job(
            target_img=target,
            prompt_text=prompt,
            label="NB3 Transparent Cutout",
            edit_kind="cutout",
            thinking_level="high",
            background_mode="transparent",
            force_png_output=True,
            use_box_markup=has_box,
            use_hard_mask=has_mask,
        )

    @Slot()
    def _on_edit_split_layers(self) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        if not self._require_nb3_api_key("Split Layers"):
            return
        dlg = LayerDecomposeDialog(
            default_resolution=self.config.resolution, parent=self
        )
        if not exec_dialog(dlg):
            return
        descs, res = dlg.selected_spec()
        prompt = build_layer_decompose_prompt(descs)
        self._dispatch_nb3_edit_job(
            target_img=target,
            prompt_text=prompt,
            label=f"NB3 Split ({len(descs)} layers)",
            edit_kind="decompose",
            resolution=res,
            thinking_level="high",
            background_mode="auto",
            force_png_output=True,
            multi_output=True,
            layer_names=descs,
        )

    def _on_edit_dense_map(self, map_kind: str) -> None:
        if self._is_busy():
            return
        target = self._get_edit_target_image()
        if target is None:
            self._set_status("Grab or load an image first.", is_error=True)
            return
        if not self._require_nb3_api_key("Dense Perception Map"):
            return
        titles = {
            "depth": "NB3 Metric Depth Map",
            "normals": "NB3 3D Surface Normals",
            "instances": "NB3 Instance Segmentation",
        }
        prompt = build_dense_map_prompt(map_kind)
        self._dispatch_nb3_edit_job(
            target_img=target,
            prompt_text=prompt,
            label=titles.get(map_kind, "NB3 Map"),
            edit_kind="map",
            thinking_level="high",
            force_png_output=True,
        )

    # ------------------------------------------------------------------ Output
    @Slot(int)
    def _on_folder_activated(self, index: int) -> None:
        data = self.folder_combo.itemData(index)
        if data == "__BROWSE__":
            start_dir = (
                self.config.output_folder
                if os.path.isdir(self.config.output_folder)
                else os.path.expanduser("~")
            )
            chosen = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Select Output Folder", start_dir
            )
            if chosen:
                self.config.add_recent_folder(chosen)
                self.config.save()
            self._populate_folder_combo()
        elif data:
            self.config.add_recent_folder(str(data))
            self.config.save()
            self._populate_folder_combo()
        self._history_manager = HistoryManager(
            self.config.output_folder,
            self._cache_root,
            max_cached_inputs=(self.config.max_cached_inputs or None),
        )
        self._last_interaction_id = ""
        self._refresh_history_list()
        self._update_action_states()

    @Slot()
    def _on_open_location(self) -> None:
        folder = os.path.abspath(self.config.output_folder)
        try:
            os.makedirs(folder, exist_ok=True)
            if not os.path.isdir(folder):
                raise OSError("Output path is not a directory.")
            if sys.platform.startswith("win"):
                os.startfile(folder)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", folder])
        except OSError as exc:
            self._set_status(f"Cannot open folder: {exc}", is_error=True)

    @Slot()
    def _on_base_name_changed(self) -> None:
        val = sanitize_base_name(self.base_name_edit.text())
        self.base_name_edit.setText(val)
        self.config.base_name = val
        self._schedule_config_save()

    # ------------------------------------------------------------------ Prompts & Presets Manager (#3, #4)
    @Slot(bool)
    def _on_photoreal_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        if checked and self.raw_prompt_btn.isChecked():
            self.raw_prompt_btn.blockSignals(True)
            self.raw_prompt_btn.setChecked(False)
            self.raw_prompt_btn.blockSignals(False)
            self.config.raw_prompt = False
        self.config.photorealism = checked
        self._schedule_config_save()

    @Slot(bool)
    def _on_raw_prompt_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self.config.raw_prompt = checked
        if checked and self.photoreal_btn.isChecked():
            self.photoreal_btn.blockSignals(True)
            self.photoreal_btn.setChecked(False)
            self.photoreal_btn.blockSignals(False)
            self.config.photorealism = False
        self._schedule_config_save()
        self._sync_batch_dialog()

    @Slot(bool)
    def _on_pad_square_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self.config.pad_square = checked
        self._schedule_config_save()
        self._sync_batch_dialog()

    @Slot()
    def _on_clear_prompt(self) -> None:
        self.prompt_edit.clear()
        self.config.last_prompt = ""
        self.config.last_prompt_name = ""
        self._prompt_before_enhance = None
        self.undo_enhance_btn.setEnabled(False)
        self._schedule_config_save()
        self._set_status("Prompt cleared.")

    @Slot()
    def _on_undo_enhance_prompt(self) -> None:
        if self._prompt_before_enhance is None:
            return
        orig = self._prompt_before_enhance
        self._prompt_before_enhance = None
        self.undo_enhance_btn.setEnabled(False)
        self.prompt_edit.setPlainText(orig)
        self._set_status("Reverted prompt to original text.")

    @Slot()
    def _on_enhance_prompt(self) -> None:
        if self._enhance_thread is not None:
            try:
                if self._enhance_thread.isRunning():
                    if self._enhance_worker is not None:
                        self._enhance_worker.abort()
                    self.enhance_prompt_btn.setEnabled(False)
                    self._set_status("Cancelling prompt enhancement...")
                    return
            except RuntimeError:
                self._enhance_thread = None

        use_agy = self._using_agy()
        api_key = (
            self.config.gemini_api_key.strip()
            if self._using_runninghub()
            else (self.api_key_edit.text().strip() or self.config.gemini_api_key.strip())
        )
        if use_agy:
            if not find_agy_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    "Antigravity CLI ('agy') not found. Run `agy` to sign in or switch to a Gemini API Key model.",
                    is_error=True,
                )
                return
        elif not api_key:
            self.api_section.set_expanded(True)
            msg = (
                "Enhance Prompt uses Gemini API — enter a Gemini API key under Provider: Gemini API (or switch to Antigravity CLI)."
                if self._using_runninghub()
                else "Enter and save your Gemini API key first."
            )
            self._set_status(msg, is_error=True)
            return

        raw_prompt = self.prompt_edit.toPlainText().strip()
        has_img = self._composed_input_img is not None and not self._composed_input_img.isNull()
        has_refs = any(os.path.isfile(p) for p in self._reference_paths)
        if not raw_prompt and not has_img and not has_refs:
            self._set_status("Write a short prompt or grab/attach an image first to enhance.")
            return

        self._pending_prompt_before_enhance = self.prompt_edit.toPlainText()
        self.prompt_edit.setReadOnly(True)
        self.enhance_prompt_btn.setText("Cancel Enhance")
        self._set_status("AI Assistant: preparing prompt context...")
        QtWidgets.QApplication.processEvents()

        preview_bytes: Optional[bytes] = None
        if has_img and self._composed_input_img is not None:
            try:
                preview_bytes, _ = qimage_to_payload_bytes(
                    self._composed_input_img.convertToFormat(QtGui.QImage.Format_RGB888),
                    max_dim=512,
                    jpeg_quality=80,
                )
            except Exception:
                preview_bytes = None

        ref_thumbs: List[Tuple[bytes, str]] = []
        for ref_path in self._reference_paths[:4]:
            if not os.path.isfile(ref_path):
                continue
            r_img = load_scaled_qimage(ref_path, 512)
            if not r_img.isNull():
                try:
                    r_bytes, _ = qimage_to_payload_bytes(
                        r_img.convertToFormat(QtGui.QImage.Format_RGB888),
                        max_dim=512,
                        jpeg_quality=80,
                    )
                    ref_thumbs.append((r_bytes, "image/jpeg"))
                except Exception:
                    continue

        if ref_thumbs:
            self._set_status(f"AI Assistant: enhancing prompt with {len(ref_thumbs)} reference(s)...")
        else:
            self._set_status("AI Assistant: enhancing prompt...")

        thread = QtCore.QThread()
        worker = PromptEnhanceWorker(
            api_key=api_key,
            user_prompt=raw_prompt,
            preview_image_bytes=preview_bytes,
            preview_mime_type="image/jpeg",
            reference_images=ref_thumbs or None,
            has_mask=self.preview_canvas.has_mask(),
            use_agy=use_agy,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_enhance_succeeded)
        worker.failed.connect(self._on_enhance_failed)
        worker.cancelled.connect(self._on_enhance_cancelled)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._on_enhance_thread_finished)

        self._enhance_thread = thread
        self._enhance_worker = worker
        _ACTIVE_THREADS.add(thread)
        thread.start()

    @Slot()
    def _on_enhance_thread_finished(self) -> None:
        t = self.sender()
        if isinstance(t, QtCore.QThread):
            _ACTIVE_THREADS.discard(t)
            t.deleteLater()
        if t is self._enhance_thread:
            self._enhance_thread = None
            self._enhance_worker = None

    @Slot(str)
    def _on_enhance_succeeded(self, enhanced_text: str) -> None:
        self._enhance_thread = None
        self._enhance_worker = None
        if self._pending_prompt_before_enhance is not None:
            self._prompt_before_enhance = self._pending_prompt_before_enhance
            self._pending_prompt_before_enhance = None
        self.prompt_edit.setReadOnly(False)
        self.enhance_prompt_btn.setEnabled(True)
        self.enhance_prompt_btn.setText("✨ Enhance Prompt")
        self.undo_enhance_btn.setEnabled(self._prompt_before_enhance is not None)
        self.prompt_edit.setPlainText(enhanced_text)
        self.config.last_prompt = enhanced_text
        self._schedule_config_save()
        self._set_status("Prompt enhanced by Gemini AI (click Undo to revert).")

    @Slot(str)
    def _on_enhance_failed(self, err_msg: str) -> None:
        self._enhance_thread = None
        self._enhance_worker = None
        self._pending_prompt_before_enhance = None
        self.prompt_edit.setReadOnly(False)
        self.enhance_prompt_btn.setEnabled(True)
        self.enhance_prompt_btn.setText("✨ Enhance Prompt")
        self._set_status(f"Prompt Enhance failed: {err_msg}", is_error=True)

    @Slot()
    def _on_enhance_cancelled(self) -> None:
        self._enhance_thread = None
        self._enhance_worker = None
        self._pending_prompt_before_enhance = None
        self.prompt_edit.setReadOnly(False)
        self.enhance_prompt_btn.setEnabled(True)
        self.enhance_prompt_btn.setText("✨ Enhance Prompt")
        self._set_status("Prompt enhancement cancelled.")

    def _on_preset_card_clicked(
        self, name: str, force_append: Optional[bool] = None
    ) -> None:
        text = self.config.get_prompt(name)
        if text is None:
            return
        self._apply_preset_text(name, text, force_append=force_append)

    def _apply_preset_text(
        self, name: str, text: str, *, force_append: Optional[bool] = None
    ) -> None:
        append = (
            self.presets_panel.append_btn.isChecked()
            if force_append is None
            else bool(force_append)
        )
        self._prompt_before_enhance = None
        self.undo_enhance_btn.setEnabled(False)
        if append:
            existing = self.prompt_edit.toPlainText().strip()
            combined = f"{existing}\n\n{text}" if existing else text
            self.prompt_edit.setPlainText(combined)
            cursor = self.prompt_edit.textCursor()
            cursor.movePosition(QtGui.QTextCursor.End)
            self.prompt_edit.setTextCursor(cursor)
            self.prompt_edit.setFocus()
            self._set_status(f"Appended preset: {name}")
        else:
            self.prompt_edit.setPlainText(text)
            self._set_status(f"Loaded preset: {name}")
        self.config.last_prompt_name = name
        self._schedule_config_save()

    @Slot()
    def _on_open_atmosphere_mixer(self) -> None:
        last_tod, last_wth, last_sea = getattr(
            self, "_last_atmo_selection", ("blue hour", "overcast", "summer")
        )
        append_on = self.presets_panel.append_btn.isChecked()
        res = open_atmosphere_mixer(
            parent=self,
            time_of_day=last_tod,
            weather=last_wth,
            season=last_sea,
            append_mode=append_on,
        )
        if res is None:
            return
        prompt, tod, wth, sea = res
        self._last_atmo_selection = (tod, wth, sea)
        self._apply_preset_text("Atmosphere Mixer", prompt)

    @Slot()
    def _on_save_prompt_as_preset(self) -> None:
        text = self.prompt_edit.toPlainText().strip()
        if not text:
            self._set_status("Write a prompt first before saving it as a preset.")
            return
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Save Preset", "Preset name:"
        )
        if not ok or not name.strip():
            return
        clean_name = name.strip()
        try:
            self.config.new_prompt(clean_name, text)
            self.config.last_prompt_name = clean_name
            self.presets_panel.set_prompts(self.config.saved_prompts)
            self._set_status(f"Saved preset: {clean_name}")
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Preset Exists", str(exc))

    @Slot()
    def _on_open_presets_manager(self) -> None:
        dlg = PresetsManagerDialog(self.config.saved_prompts, parent=self)
        if not exec_dialog(dlg):
            return
        ordered = dlg.ordered_prompts()
        load_name = dlg.load_selected_name()
        if load_name and load_name in ordered:
            self.config.last_prompt_name = load_name
        self.config.replace_prompts(ordered)
        self.presets_panel.set_prompts(self.config.saved_prompts)
        if load_name and load_name in ordered:
            self._apply_preset_text(
                load_name,
                ordered[load_name],
                force_append=dlg.is_append_mode(),
            )
        else:
            self._set_status(f"Saved {len(ordered)} presets.")

    @Slot()
    def _on_prompt_text_changed(self) -> None:
        if not self._loading_ui:
            self.config.last_prompt = self.prompt_edit.toPlainText()

    @Slot(bool)
    def _on_resolution_changed(self, checked: bool) -> None:
        if self._loading_ui or not checked:
            return
        if self.res_1k.isChecked():
            self.config.resolution = "1K"
        elif self.res_4k.isChecked():
            self.config.resolution = "4K"
        elif self.res_8k.isChecked():
            self.config.resolution = "8K"
        else:
            self.config.resolution = "2K"
        self._schedule_config_save()
        self._update_cost_label()

    @Slot(int)
    def _on_thinking_level_changed(self, _index: int) -> None:
        if self._loading_ui:
            return
        tl = str(self.thinking_combo.currentData() or "medium")
        if tl in ("minimal", "medium", "high"):
            self.config.thinking_level = tl
            self._schedule_config_save()

    @Slot(int)
    def _on_background_mode_changed(self, _index: int) -> None:
        if self._loading_ui:
            return
        bg = str(self.bg_mode_combo.currentData() or "auto")
        if bg in ("auto", "opaque", "transparent"):
            self.config.background_mode = bg
            self._schedule_config_save()

    @Slot(int)
    def _on_variations_changed(self, _index: int) -> None:
        if self._loading_ui:
            return
        self.config.variations = int(self.var_combo.currentData() or 1)
        self._schedule_config_save()
        self._update_cost_label()

    @Slot(bool)
    def _on_edit_protect_outside_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self.config.edit_protect_outside = bool(checked)
        self.config.save()

    def _target_ratio_for_model(self, width: int, height: int, model: str) -> str:
        """Return the closest supported aspect ratio string for the active model/provider."""
        if is_gflow_model(model):
            from .gflow_client import select_gflow_aspect_ratio

            return select_gflow_aspect_ratio(width, height)
        if model == ANTIGRAVITY_CLI_MODEL:
            from .antigravity_client import select_agy_aspect_ratio

            return select_agy_aspect_ratio(width, height)
        if is_runninghub_model(model):
            equiv = "gemini-nano-banana-3" if model == RH_NANO_BANANA_3_MODEL else "gemini-nano-banana-2.1"
            return select_aspect_ratio(width, height, equiv)
        return select_aspect_ratio(width, height, model)

    def _pad_for_model(
        self, img: QtGui.QImage, model: str
    ) -> Tuple[QtGui.QImage, Optional[tuple], str]:
        """Minimally pad img to the closest supported aspect ratio for model (0% if exact match)."""
        ratio_str = self._target_ratio_for_model(img.width(), img.height(), model)
        padded, pad_info = pad_image_to_aspect_ratio(img, ratio_str)
        return padded, pad_info, (ratio_str if pad_info is not None else "")

    # ------------------------------------------------------------------ Generate & Batch Queue
    def _prepare_generation_payload(
        self, mask_img: Optional[QtGui.QImage], *, model: Optional[str] = None
    ) -> Tuple[
        Optional[QtGui.QImage],
        Optional[QtCore.QRect],
        Optional[tuple],
        str,
        int,
        bytes,
        str,
        Optional[bytes],
        int,
        int,
    ]:
        """Prepare input/mask images, 1:1 crop or smart alignment padding, and encoded payload bytes."""
        assert self._composed_input_img is not None
        in_img = self._composed_input_img
        if mask_img is not None and not mask_img.isNull() and mask_img.size() != in_img.size():
            mask_img = mask_img.scaled(in_img.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)

        feather_pct = float(self.feather_slider.value())
        feather_px = compute_feather_px_from_mask(mask_img, feather_pct) if mask_img is not None else 0
        pad_ratio = self.crop_margin_slider.value() / 100.0
        crop_rect = (
            compute_mask_crop_rect(mask_img, pad_ratio=pad_ratio, feather_px=feather_px)
            if mask_img is not None
            else None
        )
        pad_info = None
        padded_ratio = ""
        active_model = model or self.config.model
        if crop_rect is not None and mask_img is not None:
            send_input_img = in_img.copy(crop_rect)
            send_mask_img: Optional[QtGui.QImage] = mask_img.copy(crop_rect)
        else:
            send_input_img = in_img
            send_mask_img = mask_img
            if self.pad_square_chk.isChecked():
                send_input_img, pad_info, padded_ratio = self._pad_for_model(
                    send_input_img, active_model
                )
                if pad_info is not None and send_mask_img is not None:
                    send_mask_img, _ = pad_image_to_aspect_ratio(
                        send_mask_img, padded_ratio, tolerance=0.0
                    )

        upload_cap = self._payload_max_dim_for_resolution(self.config.resolution)
        in_bytes, in_mime = qimage_to_payload_bytes(send_input_img, max_dim=upload_cap)
        mask_bytes, _ = (
            qimage_to_payload_bytes(send_mask_img, max_dim=upload_cap, force_png=True)
            if send_mask_img is not None
            else (None, "")
        )
        return (
            mask_img,
            crop_rect,
            pad_info,
            padded_ratio,
            feather_px,
            in_bytes,
            in_mime,
            mask_bytes,
            send_input_img.width(),
            send_input_img.height(),
        )

    def _build_job_dict(
        self,
        *,
        in_bytes: bytes,
        in_mime: str,
        mask_img: Optional[QtGui.QImage],
        mask_bytes: Optional[bytes],
        crop_rect: Optional[QtCore.QRect],
        pad_info: Optional[tuple],
        padded_ratio: str = "",
        feather_px: int,
        user_prompt: str,
        photorealism: bool,
        raw_prompt: bool,
        is_batch_or_multi: bool,
        model: str,
        resolution: str,
        previous_interaction_id: Optional[str],
        reference_payloads: List[Tuple[bytes, str]],
        send_w: int,
        send_h: int,
        label: str,
    ) -> Dict[str, Any]:
        assert self._composed_input_img is not None
        return {
            "input_img": self._composed_input_img,
            "input_bytes": in_bytes,
            "input_mime": in_mime,
            "geo_ref_bytes": None,
            "geo_ref_mime": "image/png",
            "mask_img": mask_img,
            "mask_bytes": mask_bytes,
            "crop_rect": crop_rect,
            "crop_base_size": self._composed_input_img.size(),
            "square_pad_info": pad_info,
            "padded_ratio": padded_ratio,
            "feather_px": feather_px,
            "user_prompt": user_prompt,
            "photorealism": photorealism,
            "raw_prompt": raw_prompt,
            "upscale_mode": False,
            "nb3_task": None,
            "thinking_level": self.config.thinking_level if is_nb3_model(model) else None,
            "background_mode": self.config.background_mode if is_nb3_model(model) else "auto",
            "force_png_output": (is_nb3_model(model) and self.config.background_mode == "transparent"),
            "multi_output": False,
            "edit_kind": "",
            "is_batch_or_multi": is_batch_or_multi,
            "model": model,
            "resolution": resolution,
            "previous_interaction_id": previous_interaction_id,
            "reference_payloads": reference_payloads,
            "source": self.source_combo.currentText(),
            "channel": self._last_grab_channel,
            "background": self.background_btn.isChecked(),
            "input_width": self._composed_input_img.width(),
            "input_height": self._composed_input_img.height(),
            "send_width": send_w,
            "send_height": send_h,
            "label": label,
        }

    @Slot()
    def _on_generate_ai(self) -> None:
        has_active_move = (
            self.edit_tools_toggle_btn.isChecked()
            and self.preview_canvas.has_edit_selection()
            and self.preview_canvas.has_move_target()
        )
        if (self._edit_queue or has_active_move) and not self._is_busy():
            self._on_edit_generate_queue()
            return

        api_key = self._get_active_api_key()
        if self._using_agy():
            if not find_agy_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    "Antigravity CLI ('agy') not found. Run `agy` to sign in or switch provider.",
                    is_error=True,
                )
                return
        elif self._using_gflow():
            if not find_gflow_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    "Google Flow CLI ('gflow') not found. Install `gflow-cli` and run `gflow auth login`, or switch provider.",
                    is_error=True,
                )
                return
        elif not api_key:
            self.api_section.set_expanded(True)
            msg = (
                "Enter and save your RunningHub API key first."
                if self._using_runninghub()
                else "Enter and save your Gemini API key first."
            )
            self._set_status(msg, is_error=True)
            return

        if self.config.auto_grab_on_generate and is_in_3dsmax() and not self._is_busy():
            if not self.config.auto_grab_viewport_only or self.source_combo.currentText() == "Viewport":
                if not self._on_grab():
                    return

        if self._composed_input_img is None or self._composed_input_img.isNull():
            self._set_status("Nothing grabbed or loaded yet. Click Grab or Load File first.", is_error=True)
            return

        user_prompt = self.prompt_edit.toPlainText()
        raw_mode = self.raw_prompt_btn.isChecked()
        photoreal = False if raw_mode else self.photoreal_btn.isChecked()
        if (raw_mode or not photoreal) and not user_prompt.strip():
            self._set_status("Enter a prompt (or turn Photorealism ON).", is_error=True)
            return

        self.config.last_prompt = user_prompt
        self.config.base_name = sanitize_base_name(self.base_name_edit.text())
        self.base_name_edit.setText(self.config.base_name)
        self.config.save()

        var_count = int(self.var_combo.currentData() or 1)
        prev_id = self._last_interaction_id if self.chain_turn_chk.isChecked() else None

        try:
            with self._busy_cursor("Preparing images for Gemini..."):
                (
                    mask_img,
                    crop_rect,
                    pad_info,
                    padded_ratio,
                    feather_px,
                    in_bytes,
                    in_mime,
                    mask_bytes,
                    send_w,
                    send_h,
                ) = self._prepare_generation_payload(self.preview_canvas.get_mask_image())
                refs = self._load_reference_payloads()
        except Exception as exc:
            self._set_status(f"Failed to prepare image payload: {exc}", is_error=True)
            return

        if crop_rect is not None:
            job_label = f"{self.config.resolution} (1:1 crop {send_w}x{send_h})"
        elif pad_info is not None:
            job_label = f"{self.config.resolution} (Aligned {padded_ratio})"
        else:
            job_label = self.config.resolution

        jobs = [
            self._build_job_dict(
                in_bytes=in_bytes,
                in_mime=in_mime,
                mask_img=mask_img,
                mask_bytes=mask_bytes,
                crop_rect=crop_rect,
                pad_info=pad_info,
                padded_ratio=padded_ratio,
                feather_px=feather_px,
                user_prompt=user_prompt,
                photorealism=photoreal,
                raw_prompt=raw_mode,
                is_batch_or_multi=var_count > 1,
                model=self.config.model,
                resolution=self.config.resolution,
                previous_interaction_id=prev_id if idx == 0 else None,
                reference_payloads=refs,
                send_w=send_w,
                send_h=send_h,
                label=job_label,
            )
            for idx in range(var_count)
        ]
        self._enqueue_jobs(jobs)

    def _build_batch_context_summary(self) -> str:
        mask_img = self.preview_canvas.get_mask_image()
        if (
            mask_img is not None
            and not mask_img.isNull()
            and self._composed_input_img is not None
            and mask_img.size() != self._composed_input_img.size()
        ):
            mask_img = mask_img.scaled(
                self._composed_input_img.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation
            )
        feather_px = (
            compute_feather_px_from_mask(mask_img, float(self.feather_slider.value()))
            if mask_img is not None
            else 0
        )
        pad_ratio = self.crop_margin_slider.value() / 100.0
        crop_rect = (
            compute_mask_crop_rect(mask_img, pad_ratio=pad_ratio, feather_px=feather_px)
            if mask_img is not None
            else None
        )
        raw_mode = self.raw_prompt_btn.isChecked()
        photoreal = False if raw_mode else self.photoreal_btn.isChecked()
        mode_lbl = (
            "Raw Prompt"
            if raw_mode
            else ("Photorealism ON" if photoreal else "Photorealism OFF")
        )
        if crop_rect is not None:
            mask_lbl = f"1:1 Crop ({crop_rect.width()}×{crop_rect.height()})"
        elif mask_img is not None:
            mask_lbl = "Full Frame"
        else:
            mask_lbl = "None"
        pad_lbl = (
            " · Lock Alignment"
            if (self.pad_square_chk.isChecked() and crop_rect is None)
            else ""
        )
        return f"{mode_lbl} · Mask: {mask_lbl}{pad_lbl} · Refs: {len(self._reference_paths)}"

    def _sync_batch_dialog(self) -> None:
        dlg = getattr(self, "_batch_dialog", None)
        if dlg is None or not dlg.isVisible():
            return
        if dlg.selected_model() != self.config.model:
            dlg.set_model(self.config.model, emit_signal=False)
        dlg.set_context_summary(self._build_batch_context_summary())

    @Slot(str)
    def _on_batch_dialog_model_changed(self, model_id: str) -> None:
        idx = self.model_combo.findData(model_id)
        if idx >= 0 and self.model_combo.currentIndex() != idx:
            self.model_combo.setCurrentIndex(idx)

    @Slot()
    def _on_open_batch(self) -> None:
        if self._composed_input_img is None or self._composed_input_img.isNull():
            self._set_status("Nothing grabbed or loaded yet. Click Grab or Load File first.", is_error=True)
            return
        if not self.config.saved_prompts:
            self._set_status("No saved prompts available for batch.")
            return

        ctx = self._build_batch_context_summary()
        if self._batch_dialog is None:
            dlg = BatchQueueDialog(
                self.config.saved_prompts,
                model=self.config.model,
                default_resolution=self.config.resolution,
                context_summary=ctx,
                parent=self,
            )
            dlg.model_changed.connect(self._on_batch_dialog_model_changed)
            dlg.batch_requested.connect(self._on_batch_start_requested)
            self._batch_dialog = dlg
        else:
            self._batch_dialog.set_prompts(self.config.saved_prompts)
            self._batch_dialog.set_model(self.config.model, emit_signal=False)
            self._batch_dialog.set_context_summary(ctx)

        self._batch_dialog.show()
        self._batch_dialog.raise_()
        self._batch_dialog.activateWindow()

    def _on_batch_start_requested(self, selected_jobs: list, selected_model: str) -> None:
        if selected_model and selected_model != self.config.model:
            self._on_batch_dialog_model_changed(selected_model)
        if self._composed_input_img is None or self._composed_input_img.isNull():
            self._set_status("Nothing grabbed or loaded yet. Click Grab or Load File first.", is_error=True)
            return
        api_key = self._get_active_api_key()
        if self._using_agy():
            if not find_agy_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    "Antigravity CLI ('agy') not found. Run `agy` to sign in or switch provider.",
                    is_error=True,
                )
                return
        elif self._using_gflow():
            if not find_gflow_executable():
                self.api_section.set_expanded(True)
                self._set_status(
                    "Google Flow CLI ('gflow') not found. Install `gflow-cli` and run `gflow auth login`, or switch provider.",
                    is_error=True,
                )
                return
        elif not api_key:
            self.api_section.set_expanded(True)
            msg = (
                "Enter and save your RunningHub API key first."
                if self._using_runninghub()
                else "Enter and save your Gemini API key first."
            )
            self._set_status(msg, is_error=True)
            return

        mask_img = self.preview_canvas.get_mask_image()
        if mask_img is not None and not mask_img.isNull() and mask_img.size() != self._composed_input_img.size():
            mask_img = mask_img.scaled(self._composed_input_img.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        raw_mode = self.raw_prompt_btn.isChecked()
        photoreal = False if raw_mode else self.photoreal_btn.isChecked()

        try:
            with self._busy_cursor("Preparing batch images..."):
                (
                    mask_img,
                    crop_rect,
                    pad_info,
                    padded_ratio,
                    feather_px,
                    in_bytes,
                    in_mime,
                    mask_bytes,
                    send_w,
                    send_h,
                ) = self._prepare_generation_payload(mask_img)
                refs = self._load_reference_payloads()
        except Exception as exc:
            self._set_status(f"Failed to prepare batch payload: {exc}", is_error=True)
            return

        jobs: List[Dict[str, Any]] = []
        skipped_empty = 0
        for name, text, res, var_count in selected_jobs:
            if (raw_mode or not photoreal) and not (text or "").strip():
                skipped_empty += 1
                continue
            label = (
                f"{name} ({res}, 1:1 crop {send_w}x{send_h})"
                if crop_rect is not None
                else (
                    f"{name} ({res}, Aligned)"
                    if pad_info is not None
                    else f"{name} ({res})"
                )
            )
            for _ in range(var_count):
                jobs.append(
                    self._build_job_dict(
                        in_bytes=in_bytes,
                        in_mime=in_mime,
                        mask_img=mask_img,
                        mask_bytes=mask_bytes,
                        crop_rect=crop_rect,
                        pad_info=pad_info,
                        padded_ratio=padded_ratio,
                        feather_px=feather_px,
                        user_prompt=text,
                        photorealism=photoreal,
                        raw_prompt=raw_mode,
                        is_batch_or_multi=True,
                        model=self.config.model,
                        resolution=res,
                        previous_interaction_id=None,
                        reference_payloads=refs,
                        send_w=send_w,
                        send_h=send_h,
                        label=label,
                    )
                )
        if jobs:
            if skipped_empty:
                self._set_status(f"Skipped {skipped_empty} empty prompt(s); starting batch...")
            self._enqueue_jobs(jobs)
        elif skipped_empty:
            self._set_status("All selected batch prompts were empty.", is_error=True)

    def _api_key_for_model(self, model: str) -> str:
        if is_runninghub_model(model):
            return self.config.runninghub_api_key.strip()
        if model == ANTIGRAVITY_CLI_MODEL or is_gflow_model(model):
            return ""
        return self.config.gemini_api_key.strip()

    def _record_finished_job(
        self,
        job: Optional[Dict[str, Any]],
        status: str,
        *,
        error_msg: str = "",
        output_path: str = "",
        elapsed_s: Optional[float] = None,
    ) -> None:
        if not job:
            return
        jid = str(job.get("job_id") or "")
        if not jid:
            jid = f"Q{self._next_job_seq}"
            self._next_job_seq += 1
            job["job_id"] = jid
        job["status"] = status
        can_retry = False
        if status in ("failed", "cancelled") and (
            job.get("input_bytes") is not None or bool(job.get("camera_name"))
        ):
            retry_copy = dict(job)
            retry_copy.pop("job_id", None)
            retry_copy["status"] = "queued"
            retry_copy["error_msg"] = ""
            retry_copy["output_path"] = ""
            retry_copy["elapsed_s"] = 0.0
            self._retry_payloads[jid] = retry_copy
            # Keep memory strictly bounded to at most 10 retryable payloads
            while len(self._retry_payloads) > 10:
                oldest_key = next(iter(self._retry_payloads))
                self._retry_payloads.pop(oldest_key, None)
            can_retry = True

        rec = {
            "job_id": jid,
            "batch_id": str(job.get("batch_id", "")),
            "status": status,
            "label": str(job.get("label") or job.get("camera_name") or job.get("resolution") or "Render"),
            "camera_name": str(job.get("camera_name", "") or ""),
            "model": str(job.get("model", self.config.model)),
            "resolution": str(job.get("resolution", self.config.resolution)),
            "user_prompt": str(job.get("user_prompt", "") or ""),
            "photorealism": bool(job.get("photorealism", False)),
            "error_msg": str(error_msg or ""),
            "output_path": str(output_path or ""),
            "elapsed_s": float(elapsed_s or 0.0),
            "can_retry": can_retry,
        }
        self._queue_records = [r for r in self._queue_records if r.get("job_id") != jid]
        self._queue_records.insert(0, rec)
        if len(self._queue_records) > 100:
            dropped = self._queue_records[100:]
            self._queue_records = self._queue_records[:100]
            for d in dropped:
                self._retry_payloads.pop(str(d.get("job_id", "")), None)

    def _refresh_queue_ui(self) -> None:
        if not hasattr(self, "queue_panel"):
            return
        active_elapsed: Optional[int] = None
        ordered: List[Dict[str, Any]] = []
        if self._active_job is not None:
            active_elapsed = int(max(0.0, time.monotonic() - self._job_start_time))
            ordered.append(self._active_job)
        ordered.extend(self._job_queue)
        ordered.extend(self._queue_records)

        self.queue_panel.refresh(
            ordered,
            paused=self._queue_paused,
            active_elapsed_s=active_elapsed,
        )

        active_cnt = (1 if self._active_job is not None else 0) + len(self._job_queue)
        if hasattr(self, "right_tabs") and self.right_tabs.count() > 3:
            if self._queue_paused and len(self._job_queue) > 0:
                self.right_tabs.setTabText(3, f"Queue ({active_cnt} · Paused)")
            elif active_cnt > 0:
                self.right_tabs.setTabText(3, f"Queue ({active_cnt})")
            else:
                self.right_tabs.setTabText(3, "Queue")

        if hasattr(self, "queue_strip"):
            show_strip = active_cnt > 0 or self._queue_paused
            self.queue_strip.setVisible(show_strip)
            if show_strip:
                if self._queue_paused and self._active_job is None:
                    self.queue_strip_label.setText(f"Queue paused · {len(self._job_queue)} waiting")
                elif self._queue_paused and self._active_job is not None:
                    self.queue_strip_label.setText(
                        f"Pausing after current · {len(self._job_queue)} waiting"
                    )
                elif len(self._job_queue) > 0:
                    self.queue_strip_label.setText(
                        f"Queue: 1 running · {len(self._job_queue)} waiting"
                    )
                else:
                    lbl = str((self._active_job or {}).get("label") or "Render")
                    self.queue_strip_label.setText(f"Running: {lbl}")
                self.queue_strip_pause_btn.setIcon(
                    self._queue_icon_play if self._queue_paused else self._queue_icon_pause
                )
                self.queue_strip_pause_btn.setToolTip(
                    "Resume render queue" if self._queue_paused else "Pause after current job"
                )
                self.queue_strip_skip_btn.setEnabled(self._active_job is not None)

    @Slot()
    def _on_open_queue_tab(self) -> None:
        if hasattr(self, "right_tabs") and self.right_tabs.count() > 3:
            if self.right_tabs.isHidden():
                self._toggle_right_panel()
            self.right_tabs.setCurrentIndex(3)

    @Slot()
    def _on_toggle_queue_pause(self) -> None:
        self._queue_paused = not self._queue_paused
        if not self._queue_paused:
            self._cancel_all_requested = False
            if self._worker_thread is None and self._job_queue:
                self._set_status(f"Resuming queue ({len(self._job_queue)} waiting)...")
                self._start_next_job()
                return
            self._set_status("Queue resumed.")
        else:
            if self._worker_thread is not None:
                self._set_status(
                    f"Queue paused — active job will finish ({len(self._job_queue)} waiting)."
                )
            else:
                self._set_status(f"Queue paused ({len(self._job_queue)} waiting).")
        self._update_action_states()

    @Slot()
    def _on_skip_current_job(self) -> None:
        if self._worker is None or self._active_job is None:
            return
        self._cancel_all_requested = False
        if self._cancel_event is not None:
            self._cancel_event.set()
        self._worker.abort()
        lbl = str(self._active_job.get("label") or "active job")
        self._set_status(f"Skipping '{lbl}'...")

    @Slot(str)
    def _on_remove_queue_job(self, job_id: str) -> None:
        if self._active_job is not None and str(self._active_job.get("job_id", "")) == job_id:
            self._on_skip_current_job()
            return
        for idx, pending in enumerate(self._job_queue):
            if str(pending.get("job_id", "")) == job_id:
                removed = self._job_queue.pop(idx)
                self._record_finished_job(removed, "cancelled", error_msg="Removed from queue")
                if self._total_jobs > 0:
                    self._total_jobs -= 1
                self._update_action_states()
                self._set_status(f"Removed '{removed.get('label', job_id)}' from queue.")
                return
        self._queue_records = [r for r in self._queue_records if str(r.get("job_id", "")) != job_id]
        self._retry_payloads.pop(job_id, None)
        self._refresh_queue_ui()

    @Slot(str, int)
    def _on_move_queue_job(self, job_id: str, delta: int) -> None:
        idx = next(
            (i for i, j in enumerate(self._job_queue) if str(j.get("job_id", "")) == job_id),
            -1,
        )
        if idx < 0:
            return
        new_idx = idx + int(delta)
        if not (0 <= new_idx < len(self._job_queue)):
            return
        self._job_queue[idx], self._job_queue[new_idx] = (
            self._job_queue[new_idx],
            self._job_queue[idx],
        )
        self._refresh_queue_ui()

    @Slot(str)
    def _on_retry_queue_job(self, job_id: str) -> None:
        saved = self._retry_payloads.get(job_id)
        if not saved:
            self._set_status("This job can no longer be retried (payload cleared).", is_error=True)
            return
        cloned = dict(saved)
        cloned.pop("job_id", None)
        if cloned.get("camera_name"):
            cloned["input_bytes"] = None
            cloned["input_img"] = None
        self._enqueue_jobs([cloned])

    @Slot()
    def _on_clear_finished_queue(self) -> None:
        self._queue_records.clear()
        self._retry_payloads.clear()
        self._refresh_queue_ui()

    @Slot(str)
    def _on_open_queue_result(self, output_path: str) -> None:
        if not output_path:
            return
        norm_target = os.path.normcase(os.path.abspath(output_path))
        for i in range(self.history_list.count()):
            item = self.history_list.item(i)
            entry = item.data(Qt.UserRole) if item is not None else None
            if entry is not None and entry.result_path:
                if os.path.normcase(os.path.abspath(entry.result_path)) == norm_target:
                    self.history_list.setCurrentItem(item)
                    if self._is_busy():
                        self._on_load_history_image()
                    else:
                        self._on_load_history_image()
                    return
        if os.path.isfile(output_path):
            img = load_scaled_qimage(output_path, 0)
            if img is not None and not img.isNull():
                self.preview_canvas.set_single_override_image(img)
                self._set_status(f"Previewing: {os.path.basename(output_path)}")

    def _enqueue_jobs(self, jobs: List[Dict[str, Any]]) -> None:
        if not jobs:
            return
        batch_id = f"B{self._next_batch_seq}"
        self._next_batch_seq += 1
        was_idle = self._worker_thread is None and self._active_job is None and not self._job_queue

        for j in jobs:
            if not j.get("job_id"):
                j["job_id"] = f"Q{self._next_job_seq}"
                self._next_job_seq += 1
            j.setdefault("batch_id", batch_id)
            j["status"] = "queued"
            j["error_msg"] = ""
            j["output_path"] = ""
            j["elapsed_s"] = 0.0
            self._job_queue.append(j)

        if was_idle:
            self._total_jobs = len(jobs)
            self._completed_jobs = 0
            self._failed_jobs = 0
            self._batch_input_cache_path = ""
            self._camera_batch_locked_ref_payload = None
            self._camera_batch_locked_origin_cam = ""
            self._cancel_all_requested = False
        else:
            self._total_jobs += len(jobs)
            self._cancel_all_requested = False

        if self._worker_thread is None and not self._queue_paused:
            self._start_next_job()
        else:
            self._update_action_states()
            state_note = " (paused)" if self._queue_paused else ""
            self._set_status(
                f"Added {len(jobs)} job(s) to queue — {len(self._job_queue)} waiting{state_note}."
            )

    def _start_next_job(self) -> None:
        if self._cancel_all_requested:
            while self._job_queue:
                pending = self._job_queue.pop(0)
                self._record_finished_job(pending, "cancelled", error_msg="Cancelled")
            self._active_job = None
            self._elapsed_timer.stop()
            self._update_action_states()
            self._set_status("Cancelled.")
            return

        if self._queue_paused:
            self._active_job = None
            self._elapsed_timer.stop()
            self._update_action_states()
            if self._job_queue:
                self._set_status(f"Queue paused ({len(self._job_queue)} waiting).")
            return

        if not self._job_queue:
            self._active_job = None
            self._elapsed_timer.stop()
            self._update_action_states()
            return

        job = self._job_queue.pop(0)
        if not job.get("job_id"):
            job["job_id"] = f"Q{self._next_job_seq}"
            self._next_job_seq += 1
        job["status"] = "running"
        batch_id = str(job.get("batch_id", "") or "")
        cam_name = str(job.get("camera_name", "") or "").strip()
        if cam_name and job.get("input_bytes") is None:
            if not self._prepare_deferred_camera_job(job, cam_name):
                self._failed_jobs += 1
                self._record_finished_job(
                    job, "failed", error_msg=f"Failed to capture camera '{cam_name}'"
                )
                self._start_next_job()
                return
        locked_ref = (
            self._camera_batch_locked_refs.get(batch_id)
            if batch_id
            else getattr(self, "_camera_batch_locked_ref_payload", None)
        )
        locked_origin = (
            self._camera_batch_locked_origin.get(batch_id, "")
            if batch_id
            else getattr(self, "_camera_batch_locked_origin_cam", "")
        )
        if locked_ref is None and not batch_id:
            locked_ref = getattr(self, "_camera_batch_locked_ref_payload", None)
            locked_origin = getattr(self, "_camera_batch_locked_origin_cam", "")
        same_origin_cam = bool(cam_name and locked_origin and cam_name == locked_origin)
        if job.get("camera_look_lock") and locked_ref is not None and not same_origin_cam:
            refs = list(job.get("reference_payloads") or [])
            if locked_ref not in refs:
                refs.insert(0, locked_ref)
            job["reference_payloads"] = refs
            if not job.get("raw_prompt") and "CRITICAL CAMERA & STYLE LOCK" not in str(job.get("user_prompt", "")):
                base_p = str(job.get("user_prompt", "") or "").strip()
                lock_note = (
                    "CRITICAL CAMERA & STYLE LOCK: Render strictly from the EXACT camera angle, "
                    "perspective, framing, and 3D object geometry shown in the FIRST image. "
                    "Use the attached reference image(s) ONLY to match the exact lighting, materials, "
                    "surface finishes, colors, and atmosphere from another angle of the same scene — "
                    "DO NOT copy the camera angle or framing from the reference image(s)."
                )
                job["user_prompt"] = f"{base_p}\n\n{lock_note}" if base_p else lock_note

        api_key = self._api_key_for_model(str(job.get("model", self.config.model)))
        self._cancel_event = threading.Event()
        self._active_job = job
        self._job_start_time = time.monotonic()
        self._elapsed_timer.start()
        self._update_action_states()
        self._on_elapsed_tick()

        thread = QtCore.QThread()
        worker = GeminiWorker(
            api_key=api_key,
            image_png_bytes=job["input_bytes"],
            image_mime_type=job["input_mime"],
            user_prompt=job["user_prompt"],
            photorealism=job["photorealism"],
            model=job["model"],
            resolution=job["resolution"],
            width=job.get("send_width", job["input_width"]),
            height=job.get("send_height", job["input_height"]),
            reference_images=job["reference_payloads"] or None,
            mask_png_bytes=job["mask_bytes"],
            geo_ref_png_bytes=job["geo_ref_bytes"],
            geo_ref_mime_type=job.get("geo_ref_mime", "image/png"),
            previous_interaction_id=job["previous_interaction_id"],
            upscale_mode=job["upscale_mode"],
            raw_prompt=bool(job.get("raw_prompt", False)),
            square_padded=job.get("square_pad_info") is not None,
            padded_ratio=str(job.get("padded_ratio", "") or ""),
            markup_png_bytes=job.get("markup_png_bytes"),
            thinking_level=job.get("thinking_level"),
            background_mode=job.get("background_mode"),
            force_png_output=bool(job.get("force_png_output", False)),
            nb3_task=job.get("nb3_task"),
            multi_output=bool(job.get("multi_output", False)),
            gflow_upscale_media_id=str(job.get("gflow_upscale_media_id", "") or ""),
            gflow_upscale_project_id=str(job.get("gflow_upscale_project_id", "") or ""),
            cancel_event=self._cancel_event,
        )
        worker.moveToThread(thread)
        _ACTIVE_THREADS.add(thread)

        self._worker_thread = thread
        self._worker = worker

        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_generation_succeeded)
        worker.failed.connect(self._on_generation_failed)
        worker.cancelled.connect(self._on_generation_cancelled)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_worker_thread_finished)
        thread.start()

    @Slot()
    def _on_elapsed_tick(self) -> None:
        if self._active_job is None:
            return
        elapsed = int(max(0.0, time.monotonic() - self._job_start_time))
        idx = self._completed_jobs + self._failed_jobs + 1
        label = self._active_job.get("label", self.config.resolution)
        time_part = f" — {elapsed}s" if self.config.show_elapsed_timer else ""
        if self._total_jobs > 1:
            self._set_status(f"Generating {label} ({idx}/{self._total_jobs}){time_part}...")
        else:
            self._set_status(f"Generating {label}{time_part}...")
        if hasattr(self, "queue_panel"):
            self.queue_panel.update_running_elapsed(
                str(self._active_job.get("job_id", "")), elapsed
            )

    @Slot()
    def _on_cancel_generation(self) -> None:
        self._cancel_all_requested = True
        self._queue_paused = False
        while self._job_queue:
            pending = self._job_queue.pop(0)
            self._record_finished_job(pending, "cancelled", error_msg="Cancelled")
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._worker is not None:
            self._worker.abort()
            self.cancel_btn.setEnabled(False)
            self._refresh_queue_ui()
            self._set_status("Cancelling...")
        else:
            self._active_job = None
            self._elapsed_timer.stop()
            self._update_action_states()
            self._set_status("Cancelled queued jobs.")

    def _unique_output_path(self, out_dir: str, base: str, suffix: str, ext: str) -> str:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        candidate = os.path.join(out_dir, f"{base}_{ts}{suffix}{ext}")
        counter = 1
        while os.path.exists(candidate):
            candidate = os.path.join(out_dir, f"{base}_{ts}_{counter:02d}{suffix}{ext}")
            counter += 1
        return candidate

    @Slot(bytes, str, dict)
    def _on_generation_succeeded(self, img_bytes: bytes, ext: str, meta: dict) -> None:
        self._elapsed_timer.stop()
        was_cancelled_late = bool(
            (self._cancel_event is not None and self._cancel_event.is_set())
            or (isinstance(meta, dict) and meta.get("cancelled_late"))
        )

        job = self._active_job or {}
        try:
            raw_result_img = qimage_from_bytes(img_bytes)
        except Exception as exc:
            self._failed_jobs += 1
            self._record_finished_job(
                job,
                "failed",
                error_msg=f"Failed to decode image: {exc}",
                elapsed_s=max(0.0, time.monotonic() - self._job_start_time),
            )
            self._refresh_queue_ui()
            self._set_status(f"Failed to decode Gemini image: {exc}", is_error=True)
            return

        edit_kind = str(job.get("edit_kind", "") or "")
        if edit_kind == "analyze_segments":
            base_for_seg = job.get("edit_base_img") or job["input_img"]
            self.preview_canvas.set_segment_map(raw_result_img, base_for_seg)
            self._select_edit_mode("segment")
            used_model = str(meta.get("model", job.get("model", self.config.model)))
            used_res = str(meta.get("resolution", job.get("resolution", "1K")))
            cost = estimate_cost_usd(used_model, used_res, 1)
            self._session_spend_usd = round(self._session_spend_usd + cost, 4)
            self.config.total_spend_usd = round(self.config.total_spend_usd + cost, 4)
            self.config.save()
            self._update_cost_label()
            self._completed_jobs += 1
            self._record_finished_job(
                job,
                "done",
                elapsed_s=max(0.0, time.monotonic() - self._job_start_time),
            )
            self._update_action_states()
            self._set_status(
                "Scene analyzed — hover and click any object to select, drag to move, or Remove / Recolor / Cutout!"
            )
            return

        pad_info = job.get("square_pad_info")
        was_square_padded = pad_info is not None
        if was_square_padded:
            raw_result_img = uncrop_image_from_padding(raw_result_img, pad_info)
            ext = ".png"

        self._last_raw_result_img = raw_result_img
        self._last_raw_crop_rect = job.get("crop_rect")
        self._last_raw_crop_base_size = job.get("crop_base_size")
        final_img = raw_result_img
        edit_comp_mask = job.get("edit_composite_mask")
        is_edit_protected = (
            edit_comp_mask is not None
            and not edit_comp_mask.isNull()
            and edit_kind in ("move", "remove", "recolor", "replace", "multi_edit")
        )
        is_masked = (
            job.get("mask_img") is not None
            and edit_kind not in ("cutout", "decompose", "remove", "recolor", "replace", "multi_edit")
        )
        all_images = meta.get("all_images") or []

        if edit_kind == "decompose" and all_images:
            self._finish_layer_mask_editing()
            self._layers.clear()
            layer_names = list(job.get("layer_names") or [])
            for idx_l, (lb_bytes, _le) in enumerate(all_images):
                try:
                    l_img = qimage_from_bytes(lb_bytes)
                except Exception:
                    continue
                short_nm = (layer_names[idx_l] if idx_l < len(layer_names) else f"Layer {idx_l + 1}")[:26]
                tag = "BG" if idx_l == 0 else f"L{self._next_layer_id}"
                self._add_edit_layer(
                    name=f"{tag}: {short_nm}",
                    result_img=l_img,
                    mask_img=None,
                    feather_px=0,
                    opacity=1.0,
                    prompt=short_nm,
                )
            if self._layers:
                base_for_comp = job.get("edit_base_img") or job["input_img"]
                self._layer_base_img = base_for_comp
                final_img = composite_layer_stack(base_for_comp, self._layers)
                self._layers_dirty = True
                self.right_tabs.setCurrentIndex(1)
            ext = ".png"
        elif edit_kind == "cutout":
            snippet = (self.prompt_edit.toPlainText().strip() or "Cutout")[:22]
            self._add_edit_layer(
                name=f"Cutout {self._next_layer_id}: {snippet}",
                result_img=raw_result_img,
                mask_img=None,
                feather_px=0,
                opacity=1.0,
                prompt=snippet,
            )
            self.right_tabs.setCurrentIndex(1)
            ext = ".png"
        elif not is_masked and not is_edit_protected and self._layers and edit_kind not in ("map",):
            # Clear stale masked edit layers when a full-frame Generate or Upscale replaces Result
            self._finish_layer_mask_editing()
            self._layers.clear()
            self._layer_base_img = None
            self._layers_synced_to_input = False
            self._layers_dirty = False
            self._refresh_layers_list()

        if is_edit_protected:
            base_for_comp = job.get("edit_base_img") or job["input_img"]
            if self._layer_base_img is None:
                if self._layers and base_for_comp is not job["input_img"]:
                    self._finish_layer_mask_editing()
                    self._layers.clear()
                self._layer_base_img = base_for_comp
            snippet = str(job.get("label", "") or f"Edit {edit_kind.title()}")[:26]
            self._add_edit_layer(
                name=f"E{self._next_layer_id}: {snippet}",
                result_img=raw_result_img,
                mask_img=edit_comp_mask,
                feather_px=max(0, int(job.get("feather_px", 10))),
                opacity=1.0,
                prompt=str(job.get("user_prompt", "")),
                crop_rect=job.get("crop_rect"),
                crop_base_size=job.get("crop_base_size"),
            )
            final_img = composite_layer_stack(self._layer_base_img, self._layers)
            ext = ".png"

        if is_masked:
            if not job.get("is_batch_or_multi"):
                if self._layer_base_img is None:
                    self._layer_base_img = job["input_img"]
                snippet = (str(job.get("user_prompt", "")).strip() or "Masked Edit")[:24]
                self._add_edit_layer(
                    name=f"L{self._next_layer_id}: {snippet}",
                    result_img=raw_result_img,
                    mask_img=job["mask_img"],
                    feather_px=int(job.get("feather_px", 8)),
                    opacity=1.0,
                    prompt=str(job.get("user_prompt", "")),
                    crop_rect=job.get("crop_rect"),
                    crop_base_size=job.get("crop_base_size"),
                )
                final_img = composite_layer_stack(self._layer_base_img, self._layers)
            else:
                from .mask_tools import composite_masked_result

                final_img = composite_masked_result(
                    job["input_img"],
                    raw_result_img,
                    job["mask_img"],
                    feather_px=int(job.get("feather_px", 8)),
                    crop_rect=job.get("crop_rect"),
                    crop_base_size=job.get("crop_base_size"),
                )
            ext = ".png"

        if edit_kind in ("move", "remove", "recolor", "replace", "multi_edit"):
            self.preview_canvas.clear_segment_map()
            self._clear_edit_queue()
        elif edit_kind == "" or edit_kind == "decompose":
            self.preview_canvas.clear_segment_map()

        base = sanitize_base_name(self.config.base_name)
        upscale_res = str(meta.get("resolution", job.get("resolution", "4K")))
        suffix = f"_{upscale_res}" if (job.get("upscale_mode") and upscale_res in ("2K", "4K", "8K")) else ""
        if edit_kind in ("cutout", "decompose", "map"):
            suffix = f"_{edit_kind}"
        elif job.get("camera_name"):
            suffix = f"_{sanitize_base_name(str(job['camera_name']))}"
        out_dir = self.config.output_folder
        out_path = ""
        saved_ok = False
        preserve_png = (
            is_masked
            or is_edit_protected
            or was_square_padded
            or bool(job.get("force_png_output"))
            or final_img.hasAlphaChannel()
        )
        if preserve_png:
            ext = ".png"
        for target_dir in (out_dir, self._cache_root):
            try:
                os.makedirs(target_dir, exist_ok=True)
                out_path = self._unique_output_path(target_dir, base, suffix, ext)
                if preserve_png:
                    saved_ok = bool(final_img.save(out_path, "PNG"))
                else:
                    saved_ok = qimage_save_safe(final_img, out_path)
                if saved_ok:
                    break
            except OSError:
                continue

        interaction_id = str(meta.get("interaction_id", "") or "")
        if interaction_id:
            self._last_interaction_id = interaction_id
        self._last_gflow_media_id = str(meta.get("gflow_media_id", "") or "")
        self._last_gflow_project_id = str(meta.get("gflow_project_id", "") or "")

        used_model = str(meta.get("model", job.get("model", self.config.model)))
        used_res = str(meta.get("resolution", job.get("resolution", self.config.resolution)))
        img_cnt = max(1, int(meta.get("image_count", 1) or 1))
        cost = estimate_cost_usd(used_model, used_res, img_cnt)
        self._session_spend_usd = round(self._session_spend_usd + cost, 4)
        self.config.total_spend_usd = round(self.config.total_spend_usd + cost, 4)
        self.config.save()
        self._update_cost_label()

        entry: Optional[HistoryEntry] = None
        history_err: Optional[str] = None
        if saved_ok:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            save_layers = (
                self._layers
                if (
                    (is_masked or is_edit_protected or edit_kind in ("decompose", "cutout"))
                    and not job.get("is_batch_or_multi")
                    and self._layers
                )
                else None
            )
            hist_input_img = (
                self._layer_base_img
                if (save_layers and self._layer_base_img is not None and not self._layer_base_img.isNull())
                else job.get("input_img", self._composed_input_img)
            )
            try:
                entry = self._history_manager.add_entry(
                    timestamp=ts,
                    result_path=out_path,
                    input_qimage=hist_input_img,
                    result_qimage=final_img,
                    prompt=str(job.get("user_prompt", self.prompt_edit.toPlainText())),
                    photorealism=bool(job.get("photorealism", self.photoreal_btn.isChecked())),
                    background=bool(job.get("background", self.background_btn.isChecked())),
                    resolution=used_res,
                    model=used_model,
                    source=str(job.get("source", self.source_combo.currentText())),
                    channel=str(job.get("channel", self._last_grab_channel)),
                    input_width=int(job.get("input_width", self._current_input_size[0])),
                    input_height=int(job.get("input_height", self._current_input_size[1])),
                    interaction_id=interaction_id,
                    layers=save_layers,
                    reuse_input_file=(
                        None
                        if (job.get("camera_name") or save_layers)
                        else (
                            self._batch_input_cache_paths.get(str(job.get("batch_id", "")), "")
                            or getattr(self, "_batch_input_cache_path", "")
                            or None
                        )
                    ),
                    edit_ops_json=str(job.get("edit_ops_json", "") or ""),
                )
                if entry.input_cache_path and not job.get("camera_name"):
                    bid = str(job.get("batch_id", "") or "")
                    if bid and bid not in self._batch_input_cache_paths:
                        self._batch_input_cache_paths[bid] = entry.input_cache_path
                    if not getattr(self, "_batch_input_cache_path", ""):
                        self._batch_input_cache_path = entry.input_cache_path
            except OSError as exc:
                history_err = str(exc)

        self._completed_jobs += 1
        self._result_img = final_img
        self._result_is_proxy = False
        self._current_result_path = out_path if saved_ok else ""
        keep_preview = self.preview_canvas.has_single_override()
        self.preview_canvas.clear_custom_compare()
        self.preview_canvas.set_result_image(
            final_img, reset_view=False, preserve_override=keep_preview
        )
        if is_masked:
            self._on_show_mask_toggled(False)
        if keep_preview:
            pill_txt = f"✦ New #{entry.index} ready" if entry is not None else "✦ New Result ready"
            self.new_result_pill_btn.setText(pill_txt)
            self.new_result_pill_btn.setVisible(True)
        else:
            self.new_result_pill_btn.setVisible(False)
            self._switch_to_mode("result")

        if job.get("camera_look_lock") and final_img is not None and not final_img.isNull():
            bid = str(job.get("batch_id", "") or "")
            origin_cam = str(job.get("camera_name", "") or "").strip()
            need_bid = bool(bid and bid not in self._camera_batch_locked_refs)
            need_global = getattr(self, "_camera_batch_locked_ref_payload", None) is None
            if need_bid or need_global:
                try:
                    # Encode the uncropped final_img so Lock Alignment black bars never leak into Look-Lock
                    clean_ref_bytes, clean_ref_mime = qimage_to_payload_bytes(
                        final_img, force_png=False
                    )
                except Exception:
                    clean_ref_bytes = img_bytes
                    clean_ref_mime = "image/png" if str(ext or "").lower() == ".png" else "image/jpeg"
                if need_bid:
                    self._camera_batch_locked_refs[bid] = (clean_ref_bytes, clean_ref_mime)
                    self._camera_batch_locked_origin[bid] = origin_cam
                if need_global:
                    self._camera_batch_locked_ref_payload = (clean_ref_bytes, clean_ref_mime)
                    self._camera_batch_locked_origin_cam = origin_cam

        self._record_finished_job(
            job,
            "done",
            output_path=out_path if saved_ok else "",
            elapsed_s=max(0.0, time.monotonic() - self._job_start_time),
        )
        self._refresh_queue_ui()

        if entry is not None:
            self._append_history_item(entry, select=not keep_preview)
        if was_cancelled_late:
            if saved_ok:
                self._set_status(
                    f"Cancelled — saved already-completed image to History ({os.path.basename(out_path)})."
                )
            else:
                self._set_status("Cancelled — received already-completed result.", is_error=True)
        elif not saved_ok:
            self._set_status("Generated image (warning: could not write to output folder).", is_error=True)
        elif history_err:
            self._set_status(
                f"Saved: {os.path.basename(out_path)} (History write failed: {history_err})",
                is_error=True,
            )
        else:
            self._set_status(f"Saved: {os.path.basename(out_path)}")
        self._notify_generation_complete(is_batch_end=was_cancelled_late or not bool(self._job_queue))

    @Slot(str)
    def _on_generation_failed(self, err_msg: str) -> None:
        self._elapsed_timer.stop()
        self._failed_jobs += 1
        self._record_finished_job(
            self._active_job,
            "failed",
            error_msg=err_msg,
            elapsed_s=max(0.0, time.monotonic() - self._job_start_time),
        )
        self._refresh_queue_ui()
        if not self._job_queue:
            self._set_status(f"API error: {err_msg}", is_error=True)
        else:
            self._set_status(f"Job failed ({err_msg}); continuing queue...", is_error=True)

    @Slot()
    def _on_generation_cancelled(self) -> None:
        self._elapsed_timer.stop()
        self._record_finished_job(
            self._active_job,
            "cancelled",
            error_msg="Cancelled" if self._cancel_all_requested else "Skipped",
            elapsed_s=max(0.0, time.monotonic() - self._job_start_time),
        )
        if self._cancel_all_requested:
            while self._job_queue:
                pending = self._job_queue.pop(0)
                self._record_finished_job(pending, "cancelled", error_msg="Cancelled")
            self._set_status("Cancelled.")
        else:
            self._set_status("Skipped job; moving to next..." if self._job_queue else "Cancelled.")
        self._refresh_queue_ui()

    @Slot()
    def _on_worker_thread_finished(self) -> None:
        thread = self.sender()
        if isinstance(thread, QtCore.QThread):
            _ACTIVE_THREADS.discard(thread)
        if thread is not self._worker_thread:
            return
        self._worker = None
        self._worker_thread = None

        cancel_all = bool(self._cancel_all_requested)
        if self._job_queue and not cancel_all and not self._queue_paused:
            self._start_next_job()
        else:
            self._active_job = None
            self._elapsed_timer.stop()
            self._cancel_all_requested = False
            self._update_action_states()
            if self._queue_paused and self._job_queue:
                self._set_status(f"Queue paused ({len(self._job_queue)} waiting).")
            elif not cancel_all and self._total_jobs > 1:
                self._set_status(
                    f"Queue finished: {self._completed_jobs}/{self._total_jobs} succeeded"
                    + (f", {self._failed_jobs} failed." if self._failed_jobs else ".")
                )

    # ------------------------------------------------------------------ Preview & Save
    def _switch_to_mode(self, mode: str) -> None:
        self.preview_canvas.clear_single_override()
        is_ab = mode == "ab"
        is_align = mode in ("ghost", "diff")
        self.ab_btn.blockSignals(True)
        self.ab_btn.setChecked(is_ab)
        self.ab_btn.blockSignals(False)
        self.align_check_btn.blockSignals(True)
        self.align_check_btn.setChecked(is_align)
        self.align_check_btn.setText("Diff" if mode == "diff" else "Ghost")
        self.align_check_btn.blockSignals(False)

        if is_ab or is_align:
            self._finish_layer_mask_editing()
            if self.mask_toggle_btn.isChecked():
                self.mask_toggle_btn.blockSignals(True)
                self.mask_toggle_btn.setChecked(False)
                self.mask_toggle_btn.blockSignals(False)
                self.mask_bar.setVisible(False)
                self.preview_canvas.set_mask_paint_mode(False)
            self.preview_canvas.set_mode(mode)
        else:
            target = "result" if mode == "result" else "input"
            if target == "result":
                self.radio_result.setChecked(True)
            else:
                self.radio_input.setChecked(True)
            self.preview_canvas.set_mode(target)
            if self.mask_toggle_btn.isChecked() and self.preview_canvas.get_edit_mode() == "none":
                self.preview_canvas.set_mask_paint_mode(True, eraser=self.erase_btn.isChecked())
            self._update_edit_tools_ui()

    def _activate_ab_mode(self) -> None:
        self._switch_to_mode("ab")

    @Slot()
    def _on_jump_to_latest_result(self) -> None:
        self.new_result_pill_btn.setVisible(False)
        self.preview_canvas.clear_single_override()
        self._switch_to_mode("result")
        self._set_status("Switched to latest generated Result.")

    @Slot()
    def _on_radio_input_clicked(self) -> None:
        self.new_result_pill_btn.setVisible(False)
        self.preview_canvas.clear_custom_compare()
        self._switch_to_mode("input")

    @Slot()
    def _on_radio_result_clicked(self) -> None:
        self.new_result_pill_btn.setVisible(False)
        self.preview_canvas.clear_custom_compare()
        self._switch_to_mode("result")

    @Slot(bool)
    def _on_ab_toggled(self, checked: bool) -> None:
        if checked:
            self._switch_to_mode("ab")
        else:
            self._switch_to_mode("result" if self.radio_result.isChecked() else "input")

    @Slot()
    def _on_cycle_align_overlay(self) -> None:
        cur_mode = self.preview_canvas.mode()
        if cur_mode == "ghost":
            self._switch_to_mode("diff")
            self._set_status("Alignment check: 2x Difference overlay (click again to exit).")
        elif cur_mode == "diff":
            self._switch_to_mode("result" if self.radio_result.isChecked() else "input")
            self._set_status("Exited alignment overlay.")
        else:
            self._switch_to_mode("ghost")
            self._set_status("Alignment check: 50% Ghost overlay (click again for Diff).")

    @Slot(float)
    def _on_canvas_zoom_changed(self, zoom: float) -> None:
        pct = max(1, int(round(zoom * 100.0)))
        self.zoom_label.setText(f"{pct}%")

    @Slot(int)
    def _on_canvas_brush_radius_changed(self, radius: int) -> None:
        self.brush_size_slider.blockSignals(True)
        self.brush_size_slider.setValue(radius)
        self.brush_size_slider.blockSignals(False)
        self.brush_size_val_lbl.setText(f"{radius} px")

    @Slot()
    def _on_copy_result_to_clipboard(self) -> None:
        if self._result_img is None or self._result_img.isNull():
            self._set_status("No Result image to copy.")
            return
        QtWidgets.QApplication.clipboard().setImage(self._result_img)
        self._set_status(
            f"Copied Result ({self._result_img.width()}×{self._result_img.height()}) to clipboard."
        )

    @Slot()
    def _on_paste_clipboard_image(self, as_input: bool = False) -> bool:
        if as_input and self._is_busy():
            return False
        cb = QtWidgets.QApplication.clipboard()
        img = cb.image()
        if img.isNull():
            mime = cb.mimeData()
            if mime is not None and mime.hasUrls():
                paths = [
                    u.toLocalFile()
                    for u in mime.urls()
                    if u.toLocalFile() and os.path.splitext(u.toLocalFile())[1].lower() in _REF_EXT_TO_MIME
                ]
                if paths:
                    if as_input:
                        return self.load_input_from_file(paths[0], confirm_layers=True)
                    added = self.add_reference_paths(paths)
                    if added > 0:
                        self.refs_section.set_expanded(True)
                        self._set_status(f"Pasted {added} reference image(s) from clipboard.")
                    return added > 0
            self._set_status("Clipboard does not contain an image.")
            return False

        if as_input:
            if not self._confirm_discard_layers_if_needed():
                return False
            self._apply_loaded_input_qimage(img, "Clipboard")
            self._set_status(f"Pasted clipboard image as Input ({img.width()}x{img.height()}).")
            return True

        clip_dir = os.path.join(self._cache_root, "clipboard")
        os.makedirs(clip_dir, exist_ok=True)
        clip_path = os.path.join(clip_dir, f"clip_{int(time.time() * 1000)}.png")
        if not img.save(clip_path, "PNG"):
            self._set_status("Failed to save clipboard image.", is_error=True)
            return False

        added = self.add_reference_paths([clip_path])
        if added > 0:
            self.refs_section.set_expanded(True)
            self._set_status("Pasted clipboard image into References.")
        return added > 0

    def _install_app_event_filter(self) -> None:
        app = QtWidgets.QApplication.instance()
        if app is not None and not self._app_filter_installed:
            app.installEventFilter(self)
            self._app_filter_installed = True

    def _remove_app_event_filter(self) -> None:
        if self._app_filter_installed:
            app = QtWidgets.QApplication.instance()
            if app is not None:
                try:
                    app.removeEventFilter(self)
                except Exception:
                    pass
            self._app_filter_installed = False

    def _setup_shortcuts(self) -> None:
        self.preview_canvas.setProperty("NoMaxAccelerators", True)
        if self.isActiveWindow():
            self._install_app_event_filter()

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if self.isActiveWindow():
            self._install_app_event_filter()

    @Slot()
    def _on_show_shortcuts_dialog(self) -> None:
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"Portal AI v{__version__} — Keyboard Shortcuts")
        dlg.setMinimumWidth(dp(460))
        dlg.setStyleSheet(get_dark_stylesheet())

        lay = QtWidgets.QVBoxLayout(dlg)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(10)

        rows = [
            ("Actions & Clipboard", None),
            ("Ctrl + Enter", "Generate AI (works while typing in Prompt)"),
            ("Ctrl + C", "Copy Result image to clipboard"),
            ("Ctrl + Shift + V", "Paste clipboard image as Input"),
            ("Ctrl + V", "Paste clipboard image into References"),
            ("Preview & Compare", None),
            ("A", "Toggle A|B split compare"),
            ("1 / 2", "Switch to Input / Result view"),
            ("\\  or  `", "Flip between Input and Result"),
            ("F", "Fit image to view"),
            ("Mouse Wheel / Drag", "Zoom in/out · Pan image"),
            ("Esc", "Exit reference preview"),
            ("Mask Painting", None),
            ("B / E", "Switch to Mask Brush / Eraser"),
            ("[  /  ]  or  Shift + Wheel", "Decrease / Increase brush size"),
            ("M", "Show / Hide red mask overlay (when not in Edit mode)"),
            ("Ctrl + Z / Ctrl + Y", "Undo / Redo mask stroke (also Ctrl+Shift+Z)"),
            ("Edit Studio (when Edit mode is active)", None),
            ("C / X / M", "Switch Edit tool: Click / Box / Move"),
            ("H", "Show / Hide queued edit boxes"),
            ("Ctrl + D", "Duplicate selected edit box & prompt"),
            ("Delete / Backspace", "Remove selected edit box or clear active box"),
            ("Ctrl + Z / Ctrl + Y", "Undo / Redo edit box changes"),
        ]

        html_parts = [
            f"<table width='100%' cellspacing='0' cellpadding='5' style='font-size:{dp(12)}px;'>"
        ]
        for key_txt, desc in rows:
            if desc is None:
                html_parts.append(
                    f"<tr><td colspan='2' style='padding-top:{dp(10)}px;padding-bottom:{dp(3)}px;"
                    f"color:#7cb7ff;font-weight:bold;border-bottom:1px solid #4c4c4c;'>"
                    f"{key_txt}</td></tr>"
                )
            else:
                html_parts.append(
                    f"<tr><td width='42%' style='color:#f0f0f0;font-weight:bold;"
                    f"font-family:Consolas,monospace;'>{key_txt}</td>"
                    f"<td style='color:#cfcfcf;'>{desc}</td></tr>"
                )
        html_parts.append("</table>")

        lbl = QtWidgets.QLabel("".join(html_parts))
        lbl.setTextFormat(Qt.RichText)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        note = QtWidgets.QLabel(
            "Single-key shortcuts are automatically disabled while typing in text fields, "
            "and only intercept 3ds Max hotkeys while Portal AI is the active window."
        )
        note.setWordWrap(True)
        note.setStyleSheet(scale_qss("color:#9a9a9a; font-size:11px; padding-top:4px;"))
        lay.addWidget(note)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.setObjectName("PrimaryButton")
        close_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        exec_dialog(dlg)

    def _is_text_widget_focused(self) -> bool:
        w = QtWidgets.QApplication.focusWidget()
        return isinstance(
            w,
            (
                QtWidgets.QLineEdit,
                QtWidgets.QPlainTextEdit,
                QtWidgets.QTextEdit,
                QtWidgets.QAbstractSpinBox,
            ),
        )

    @staticmethod
    def _normalized_shortcut_key(event: QtGui.QKeyEvent) -> int:
        """Resolve Qt key with Windows virtual-key fallback (handles non-Latin keyboard layouts)."""
        key = event.key()
        if key in _KNOWN_SHORTCUT_KEYS:
            return key
        try:
            vk = int(event.nativeVirtualKey())
        except Exception:
            vk = 0
        return _VK_TO_QT_KEY.get(vk, key)

    def _is_portal_shortcut_key(self, event: QtGui.QKeyEvent) -> bool:
        mods = event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier)
        key = self._normalized_shortcut_key(event)
        if key == Qt.Key_Escape and mods == Qt.NoModifier and self.preview_canvas.has_single_override():
            return True
        if (mods & Qt.ControlModifier) and not (mods & Qt.AltModifier) and key in (
            Qt.Key_Return,
            Qt.Key_Enter,
        ):
            return True
        if self._is_text_widget_focused():
            return False
        if (mods & Qt.ControlModifier) and not (mods & Qt.AltModifier) and key in _CTRL_SHORTCUT_KEYS:
            return True
        if mods == Qt.NoModifier and key in _PLAIN_SHORTCUT_KEYS:
            return True
        return False

    def _handle_portal_shortcut(self, event: QtGui.QKeyEvent) -> bool:
        mods = event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier)
        key = self._normalized_shortcut_key(event)

        if key == Qt.Key_Escape and mods == Qt.NoModifier and self.preview_canvas.has_single_override():
            self.preview_canvas.clear_single_override()
            return True

        if (mods & Qt.ControlModifier) and not (mods & Qt.AltModifier) and key in (
            Qt.Key_Return,
            Qt.Key_Enter,
        ):
            self._on_generate_ai()
            return True

        if self._is_text_widget_focused():
            return False

        if (mods & Qt.ControlModifier) and not (mods & Qt.AltModifier):
            if key == Qt.Key_Z:
                if self.mask_toggle_btn.isChecked() and self.show_mask_btn.isChecked():
                    ok = self.preview_canvas.redo_mask() if (mods & Qt.ShiftModifier) else self.preview_canvas.undo_mask()
                    if ok:
                        self._set_status("Redid mask stroke." if (mods & Qt.ShiftModifier) else "Undid mask stroke.")
                    return True
                if self.edit_tools_toggle_btn.isChecked():
                    return self._redo_edit_queue() if (mods & Qt.ShiftModifier) else self._undo_edit_queue()
                return False
            if key == Qt.Key_Y:
                if self.mask_toggle_btn.isChecked() and self.show_mask_btn.isChecked():
                    if self.preview_canvas.redo_mask():
                        self._set_status("Redid mask stroke.")
                    return True
                if self.edit_tools_toggle_btn.isChecked():
                    return self._redo_edit_queue()
                return False
            if key == Qt.Key_D:
                if self.edit_tools_toggle_btn.isChecked() and self._edit_queue:
                    self._duplicate_selected_edit_op()
                    return True
                return False
            if key == Qt.Key_C:
                self._on_copy_result_to_clipboard()
                return True
            if key == Qt.Key_V:
                self._on_paste_clipboard_image(as_input=bool(mods & Qt.ShiftModifier))
                return True

        if mods == Qt.NoModifier:
            if self.edit_tools_toggle_btn.isChecked():
                if key == Qt.Key_H:
                    self.edit_show_boxes_btn.setChecked(not self.edit_show_boxes_btn.isChecked())
                    return True
                if key in (Qt.Key_Delete, Qt.Key_Backspace):
                    if self._editing_op_id is not None:
                        self._remove_edit_op(self._editing_op_id)
                        return True
                    if self.preview_canvas.has_edit_selection():
                        self.preview_canvas.clear_edit_selection()
                        return True
                    return False
                if key == Qt.Key_C and self.edit_segment_btn.isEnabled():
                    self._select_edit_mode("segment")
                    return True
                if key == Qt.Key_X:
                    self._select_edit_mode("box")
                    return True
                if key == Qt.Key_M:
                    self._select_edit_mode("move")
                    return True
            if key == Qt.Key_BracketLeft:
                self.brush_size_slider.setValue(max(5, self.brush_size_slider.value() - 5))
                return True
            if key == Qt.Key_BracketRight:
                self.brush_size_slider.setValue(min(150, self.brush_size_slider.value() + 5))
                return True
            if key == Qt.Key_A:
                self.ab_btn.setChecked(not self.ab_btn.isChecked())
                return True
            if key == Qt.Key_B:
                if not self.mask_toggle_btn.isChecked():
                    self.mask_toggle_btn.setChecked(True)
                self._select_mask_tool(False)
                return True
            if key == Qt.Key_E:
                if not self.mask_toggle_btn.isChecked():
                    self.mask_toggle_btn.setChecked(True)
                self._select_mask_tool(True)
                return True
            if key == Qt.Key_M:
                self._on_show_mask_toggled(not self.show_mask_btn.isChecked())
                return True
            if key == Qt.Key_F:
                self.preview_canvas.fit_to_view()
                return True
            if key == Qt.Key_1:
                self._switch_to_mode("input")
                return True
            if key == Qt.Key_2:
                self._switch_to_mode("result")
                return True
            if key in (Qt.Key_Backslash, Qt.Key_QuoteLeft):
                target = "input" if self.preview_canvas.mode() == "result" else "result"
                self._switch_to_mode(target)
                return True
        return False

    def eventFilter(self, obj: QtCore.QObject, ev: QtCore.QEvent) -> bool:
        ev_type = ev.type()
        if ev_type in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress):
            if (
                self.isVisible()
                and self.isActiveWindow()
                and isinstance(obj, QtWidgets.QWidget)
                and (obj is self or self.isAncestorOf(obj))
                and isinstance(ev, QtGui.QKeyEvent)
            ):
                if ev_type == QtCore.QEvent.ShortcutOverride:
                    if self._is_portal_shortcut_key(ev):
                        ev.accept()
                        return True
                elif ev_type == QtCore.QEvent.KeyPress:
                    if self._handle_portal_shortcut(ev):
                        ev.accept()
                        return True
        return super().eventFilter(obj, ev)

    def event(self, ev: QtCore.QEvent) -> bool:
        ev_type = ev.type()
        if ev_type == QtCore.QEvent.WindowActivate:
            self._install_app_event_filter()
        elif ev_type in (QtCore.QEvent.WindowDeactivate, QtCore.QEvent.Hide):
            self._remove_app_event_filter()
        elif (
            not self._app_filter_installed
            and ev_type == QtCore.QEvent.ShortcutOverride
            and isinstance(ev, QtGui.QKeyEvent)
            and self._is_portal_shortcut_key(ev)
        ):
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if not self._app_filter_installed and self._handle_portal_shortcut(event):
            event.accept()
            return
        super().keyPressEvent(event)

    @Slot(bool)
    def _on_save_size_changed(self, checked: bool) -> None:
        if self._loading_ui or not checked:
            return
        self.config.save_size_mode = (
            "render_size" if self.radio_render_size.isChecked() else "original"
        )
        self._schedule_config_save()

    @Slot()
    def _on_save_result_as(self) -> None:
        if self._result_img is None or self._result_img.isNull():
            self._set_status("No Result image to save.")
            return

        default_ext = os.path.splitext(self._current_result_path)[1] or ".png"
        base = sanitize_base_name(self.config.base_name)
        default_name = os.path.join(self.config.output_folder, f"{base}_export{default_ext}")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Save Result",
            default_name,
            "Images (*.png *.jpg *.jpeg *.webp);;All Files (*.*)",
        )
        if not path:
            return

        img_to_save = self._result_img
        if (
            self.radio_render_size.isChecked()
            and self._current_input_size[0] > 0
            and self._current_input_size[1] > 0
        ):
            tw, th = self._current_input_size
            img_to_save = self._result_img.scaled(
                tw, th, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
            )

        if qimage_save_safe(img_to_save, path):
            self._set_status(f"Exported: {os.path.basename(path)}")
        else:
            self._set_status("Failed to save result image.", is_error=True)

    def _sync_splitter_arrows(self) -> None:
        sizes = self.main_splitter.sizes()
        if len(sizes) >= 3:
            self.toggle_left_panel_btn.setText("◀" if sizes[0] > 0 else "▶")
            self.toggle_right_panel_btn.setText("▶" if sizes[2] > 0 else "◀")
            if sizes[0] > 0:
                self._saved_left_width = sizes[0]
            if sizes[2] > 0:
                self._saved_right_width = sizes[2]

    @Slot()
    def _on_toggle_left_panel(self) -> None:
        sizes = self.main_splitter.sizes()
        if len(sizes) < 3:
            return
        if sizes[0] > 0:
            self._saved_left_width = max(dp(260), sizes[0])
            sizes[1] += sizes[0]
            sizes[0] = 0
        else:
            restore_w = max(dp(260), self._saved_left_width)
            sizes[0] = restore_w
            sizes[1] = max(dp(320), sizes[1] - restore_w)
        self.main_splitter.setSizes(sizes)
        self._sync_splitter_arrows()

    @Slot()
    def _on_toggle_right_panel(self) -> None:
        sizes = self.main_splitter.sizes()
        if len(sizes) < 3:
            return
        if sizes[2] > 0:
            self._saved_right_width = max(dp(220), sizes[2])
            sizes[1] += sizes[2]
            sizes[2] = 0
        else:
            restore_w = max(dp(220), self._saved_right_width)
            sizes[2] = restore_w
            sizes[1] = max(dp(320), sizes[1] - restore_w)
        self.main_splitter.setSizes(sizes)
        self._sync_splitter_arrows()

    @Slot(int, int)
    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        self._sync_splitter_arrows()

    def _prune_temp_cache_files(self) -> None:
        """Delete unreferenced temporary clipboard/result_ref/vfb_send PNGs."""
        active_refs = {os.path.normcase(os.path.abspath(p)) for p in self._reference_paths}
        clip_dir = os.path.join(self._cache_root, "clipboard")
        for folder, prefix in (
            (clip_dir, "clip_"),
            (self._cache_root, "result_ref_"),
            (self._cache_root, "vfb_send_"),
        ):
            if not os.path.isdir(folder):
                continue
            try:
                for fname in os.listdir(folder):
                    if not (fname.startswith(prefix) and fname.endswith(".png")):
                        continue
                    full = os.path.join(folder, fname)
                    if os.path.normcase(os.path.abspath(full)) not in active_refs:
                        try:
                            os.remove(full)
                        except OSError:
                            pass
            except OSError:
                pass

    @Slot()
    def _on_use_result_as_reference(self) -> None:
        if self._result_img is None or self._result_img.isNull():
            self._set_status("No Result image to add as Reference.")
            return
        ref_path = self._current_result_path
        if not ref_path or not os.path.isfile(ref_path):
            ts = int(time.time() * 1000)
            ref_path = os.path.join(self._cache_root, f"result_ref_{ts}.png")
            if not self._result_img.save(ref_path, "PNG"):
                self._set_status("Failed to save Result as Reference image.", is_error=True)
                return
        added = self.add_reference_paths([ref_path])
        if added > 0:
            self.refs_section.set_expanded(True)
            sizes = self.main_splitter.sizes()
            if len(sizes) >= 3 and sizes[0] == 0:
                self._on_toggle_left_panel()
            self._set_status("Added Result to References to lock look for other shots.")
        elif os.path.abspath(ref_path) in self._reference_paths:
            self._set_status("This Result is already in References.")

    @Slot()
    def _on_send_to_vfb(self) -> None:
        if self._result_img is None or self._result_img.isNull():
            self._set_status("No Result image to send to VFB.")
            return
        path = self._current_result_path
        if not path or not os.path.isfile(path):
            try:
                os.makedirs(self._cache_root, exist_ok=True)
                for fname in os.listdir(self._cache_root):
                    if fname.startswith("vfb_send_") and fname.endswith(".png"):
                        try:
                            os.remove(os.path.join(self._cache_root, fname))
                        except OSError:
                            pass
            except OSError:
                pass
            ts = int(time.time() * 1000)
            path = os.path.join(self._cache_root, f"vfb_send_{ts}.png")
            if not self._result_img.save(path, "PNG"):
                self._set_status("Failed to write temp PNG for VFB.", is_error=True)
                return
        try:
            send_to_vray_vfb(path, layer_name="AI Result")
            self._set_status("Sent to V-Ray VFB as 'AI Result' layer.")
        except Exception as exc:
            self._set_status(f"Send to VFB failed: {exc}", is_error=True)

    # ------------------------------------------------------------------ History (#7, #8)
    def _set_history_filter(self, mode: str) -> None:
        self._history_filter_mode = mode
        for btn, m in (
            (self.hist_filter_all_btn, "all"),
            (self.hist_filter_star_btn, "starred"),
            (self.hist_filter_layers_btn, "layers"),
        ):
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)
        entries = self._history_manager.list_entries()
        if len(entries) != self.history_list.count() or any(
            getattr(self.history_list.item(i).data(Qt.UserRole), "starred", None) != entries[i].starred
            for i in range(len(entries))
        ):
            self._refresh_history_list()
        else:
            self._apply_history_filters_inplace()

    def _apply_history_filters_inplace(self) -> None:
        self.history_list.setUpdatesEnabled(False)
        try:
            for i in range(self.history_list.count()):
                item = self.history_list.item(i)
                entry = item.data(Qt.UserRole)
                if isinstance(entry, HistoryEntry):
                    item.setHidden(not self._entry_matches_history_filter(entry))
        finally:
            self.history_list.setUpdatesEnabled(True)

    def _entry_matches_history_filter(self, entry: HistoryEntry) -> bool:
        if self._history_filter_mode == "starred" and not entry.starred:
            return False
        if self._history_filter_mode == "layers" and not entry.has_layers:
            return False
        q = self.history_search_edit.text().strip().lower() if hasattr(self, "history_search_edit") else ""
        if q and q not in (entry.prompt or "").lower() and q not in f"#{entry.index}":
            return False
        return True

    def _format_history_item(self, item: QtWidgets.QListWidgetItem, entry: HistoryEntry) -> None:
        star_prefix = "★ " if entry.starred else ""
        layer_suffix = " [L]" if entry.has_layers else ""
        item.setText(f"{star_prefix}#{entry.index}{layer_suffix}")
        item.setData(Qt.UserRole, entry)
        item.setTextAlignment(Qt.AlignCenter)
        snippet = (entry.prompt or "").strip().replace("\n", " ")
        if len(snippet) > 140:
            snippet = snippet[:137] + "..."
        layer_note = "\nEditable Layers saved (loads full layer stack)" if entry.has_layers else ""
        ops_note = "\nEdit boxes saved (restored on Input)" if entry.has_edit_ops else ""
        tip = (
            f"#{entry.index} | {entry.timestamp} | {entry.resolution}\n"
            f"Photorealism: {'ON' if entry.photorealism else 'OFF'}\n"
            f"{snippet or '(no custom prompt)'}"
            f"{layer_note}{ops_note}\n"
            "Right-click for Star / Compare / Options · Ctrl+click 2 items for A|B"
        )
        item.setToolTip(tip)

    def _build_history_item(self, entry: HistoryEntry) -> QtWidgets.QListWidgetItem:
        item = QtWidgets.QListWidgetItem()
        self._format_history_item(item, entry)
        thumb_path = self._history_manager.ensure_thumbnail(entry)
        if thumb_path:
            icon = self._thumb_icon_cache.get(thumb_path)
            if icon is None and os.path.isfile(thumb_path):
                icon = QtGui.QIcon(thumb_path)
                if not icon.isNull():
                    self._thumb_icon_cache[thumb_path] = icon
            if icon is not None and not icon.isNull():
                item.setIcon(icon)
        return item

    def _append_history_item(self, entry: HistoryEntry, select: bool = False) -> None:
        item = self._build_history_item(entry)
        self.history_list.addItem(item)
        item.setHidden(not self._entry_matches_history_filter(entry))
        if select and not item.isHidden():
            self.history_list.setCurrentItem(item)
            self.history_list.scrollToItem(item)

    def _refresh_history_list(self, select_last: bool = False) -> None:
        self.history_list.setUpdatesEnabled(False)
        try:
            self.history_list.clear()
            for entry in self._history_manager.list_entries():
                item = self._build_history_item(entry)
                self.history_list.addItem(item)
                item.setHidden(not self._entry_matches_history_filter(entry))
            if select_last and self.history_list.count() > 0:
                self.history_list.setCurrentRow(self.history_list.count() - 1)
        finally:
            self.history_list.setUpdatesEnabled(True)

    def _selected_history_entries(self) -> List[HistoryEntry]:
        out: List[HistoryEntry] = []
        for item in self.history_list.selectedItems():
            entry = item.data(Qt.UserRole)
            if isinstance(entry, HistoryEntry):
                out.append(entry)
        return out

    def _selected_history_entry(self) -> Optional[HistoryEntry]:
        item = self.history_list.currentItem()
        if item is None:
            selected = self._selected_history_entries()
            return selected[0] if selected else None
        entry = item.data(Qt.UserRole)
        return entry if isinstance(entry, HistoryEntry) else None

    @Slot()
    def _on_compare_selected_history(self) -> None:
        entries = self._selected_history_entries()
        if len(entries) >= 2:
            e_a, e_b = entries[0], entries[1]
            if not (e_a.result_exists and e_b.result_exists):
                self._set_status("One of the selected History image files is missing.", is_error=True)
                return
            img_a = QtGui.QImage(e_a.result_path)
            img_b = QtGui.QImage(e_b.result_path)
            if img_a.isNull() or img_b.isNull():
                self._set_status("Could not load selected History images.", is_error=True)
                return
            self.preview_canvas.set_compare_a(img_a, f"#{e_a.index}")
            self.preview_canvas.set_compare_b(img_b, f"#{e_b.index}")
            self._activate_ab_mode()
            self._set_status(f"Comparing #{e_a.index} (A) vs #{e_b.index} (B).")
        elif len(entries) == 1:
            self._load_history_entry_image(entries[0])
            self._activate_ab_mode()
            self._set_status(
                f"Comparing #{entries[0].index} Input vs Result (Ctrl+click 2 items to compare two results)."
            )
        else:
            self._set_status("Ctrl+click 2 History items, then click Compare Selected (A|B).")

    def _on_history_context_menu(self, pos: QtCore.QPoint) -> None:
        item = self.history_list.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.history_list.setCurrentItem(item)
        entry = item.data(Qt.UserRole)
        if not isinstance(entry, HistoryEntry):
            return
        selected = self._selected_history_entries()
        file_ok = entry.result_exists
        has_input = self._composed_input_img is not None and not self._composed_input_img.isNull()

        menu = QtWidgets.QMenu(self)
        act_star = menu.addAction(
            f"☆ Unstar #{entry.index}" if entry.starred else f"★ Star #{entry.index}"
        )
        menu.addSeparator()
        act_load = menu.addAction(
            f"Preview #{entry.index} (while generating)"
            if self._is_busy()
            else f"Load #{entry.index} (Input + Result)"
        )
        act_load.setEnabled(file_ok)
        act_prompt = menu.addAction(f"Load Prompt from #{entry.index}")
        menu.addSeparator()
        act_set_a = menu.addAction(f"Set #{entry.index} as A (Left)")
        act_set_a.setEnabled(file_ok)
        act_set_b = menu.addAction(f"Set #{entry.index} as B (Right)")
        act_set_b.setEnabled(file_ok)
        act_cmp = menu.addAction("Compare Selected (A|B)")
        act_cmp.setEnabled(len(selected) >= 2)
        menu.addSeparator()
        act_layer = menu.addAction(f"Add #{entry.index} as Edit Layer")
        act_layer.setEnabled(file_ok and has_input)
        act_as_input = menu.addAction(f"Use #{entry.index} as Input")
        act_as_input.setEnabled(file_ok and not self._is_busy())
        act_as_ref = menu.addAction(f"Use #{entry.index} as Reference")
        act_as_ref.setEnabled(file_ok)
        act_explorer = menu.addAction("Open File in Explorer")
        act_explorer.setEnabled(file_ok)
        menu.addSeparator()
        act_rm = menu.addAction(f"Remove #{entry.index} from History")
        act_rm_file = menu.addAction(f"Delete #{entry.index} File && History...")

        chosen = exec_menu(menu, self.history_list.mapToGlobal(pos))
        if chosen is None:
            return

        if chosen == act_star:
            new_state = not entry.starred
            if self._history_manager.set_starred(entry.index, new_state):
                entry.starred = new_state
                self._format_history_item(item, entry)
                item.setHidden(not self._entry_matches_history_filter(entry))
                self._set_status(
                    f"Starred #{entry.index}." if new_state else f"Unstarred #{entry.index}."
                )
        elif chosen == act_load:
            self._load_history_entry_image(entry)
        elif chosen == act_prompt:
            self._load_history_entry_prompt(entry)
        elif chosen == act_set_a:
            img = QtGui.QImage(entry.result_path)
            if img.isNull():
                self._set_status(f"Could not load #{entry.index} image.", is_error=True)
            else:
                self.preview_canvas.set_compare_a(img, f"#{entry.index}")
                self._activate_ab_mode()
                self._set_status(f"Set #{entry.index} as A (Left).")
        elif chosen == act_set_b:
            img = QtGui.QImage(entry.result_path)
            if img.isNull():
                self._set_status(f"Could not load #{entry.index} image.", is_error=True)
            else:
                self.preview_canvas.set_compare_b(img, f"#{entry.index}")
                self._activate_ab_mode()
                self._set_status(f"Set #{entry.index} as B (Right).")
        elif chosen == act_cmp:
            self._on_compare_selected_history()
        elif chosen == act_layer:
            img = QtGui.QImage(entry.result_path)
            if not img.isNull():
                self._add_edit_layer(
                    name=f"History #{entry.index}",
                    result_img=img,
                    mask_img=self.preview_canvas.get_mask_image(),
                    feather_px=compute_feather_px_from_mask(
                        self.preview_canvas.get_mask_image(), float(self.feather_slider.value())
                    ),
                    opacity=1.0,
                    prompt=entry.prompt,
                    result_path=entry.result_path,
                )
                self._recomposite_layers(full_res=True, ensure_result_view=True)
                self.right_tabs.setCurrentIndex(1)
                self._set_status(f"Added #{entry.index} to Layers.")
        elif chosen == act_as_input:
            self.load_input_from_file(entry.result_path, confirm_layers=True)
        elif chosen == act_as_ref:
            added = self.add_reference_paths([entry.result_path])
            if added > 0:
                self.refs_section.set_expanded(True)
                self._set_status(f"Added History #{entry.index} to References.")
        elif chosen == act_explorer:
            abs_p = os.path.abspath(entry.result_path)
            ext = os.path.splitext(abs_p)[1].lower()
            if (
                sys.platform.startswith("win")
                and os.path.isfile(abs_p)
                and ext in _REF_EXT_TO_MIME
                and "," not in abs_p
                and not abs_p.startswith("/")
            ):
                subprocess.Popen(["explorer.exe", f"/select,{abs_p}"])
            else:
                self._on_open_location()
        elif chosen == act_rm:
            self._history_manager.remove_entry(entry.index, delete_result_file=False)
            self._refresh_history_list()
            self._set_status(f"Removed #{entry.index} from History (image file kept).")
        elif chosen == act_rm_file:
            reply = QtWidgets.QMessageBox.question(
                self,
                "Delete Image File?",
                f"Permanently delete #{entry.index} from History AND delete its file on disk?\n\n{entry.result_path}",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if reply == QtWidgets.QMessageBox.Yes:
                self._history_manager.remove_entry(entry.index, delete_result_file=True)
                self._refresh_history_list()
                self._set_status(f"Deleted #{entry.index} and its file.")

    def _load_history_entry_image(self, entry: HistoryEntry) -> None:
        if not entry.result_exists:
            self._set_status(f"Result file missing: {entry.result_path}", is_error=True)
            return
        if self._is_busy():
            prev_img = QtGui.QImage(entry.result_path)
            if prev_img.isNull():
                self._set_status("Could not load Result image from disk.", is_error=True)
                return
            self.preview_canvas.set_single_override(
                prev_img, f"History #{entry.index} (Preview)"
            )
            self._set_status(
                f"Previewing History #{entry.index} while generating — press Esc or click Result to view latest."
            )
            return
        if not self._confirm_discard_layers_if_needed():
            return

        res_img = QtGui.QImage(entry.result_path)
        if res_img.isNull():
            self._set_status("Could not load Result image from disk.", is_error=True)
            return

        self._reset_input_session(interaction_id=entry.interaction_id, clear_mask=True)
        self._vp_color_pass_img = None
        self._vp_objid_pass_img = None
        self._result_img = res_img
        self._last_raw_result_img = res_img
        self._current_result_path = entry.result_path
        if entry.input_width > 0 and entry.input_height > 0:
            self._current_input_size = (entry.input_width, entry.input_height)

        if entry.input_exists:
            in_img = QtGui.QImage(entry.input_cache_path)
            if not in_img.isNull():
                self._raw_input_img = in_img
                self._alpha_input_img = None
                self._composed_input_img = in_img
            else:
                self._raw_input_img = None
                self._alpha_input_img = None
                self._composed_input_img = None
        else:
            self._raw_input_img = None
            self._alpha_input_img = None
            self._composed_input_img = None

        restored_layers = (
            self._history_manager.load_entry_layers(entry) if entry.has_layers else []
        )
        if restored_layers:
            for lay in restored_layers:
                lay.layer_id = self._next_layer_id
                self._next_layer_id += 1
            self._layers = restored_layers
            self._layer_base_img = None
            self._layers_synced_to_input = False
            self._refresh_layers_list()

        restored_ops: List[PendingEditOp] = []
        if entry.has_edit_ops:
            try:
                raw_ops = json.loads(entry.edit_ops_json)
            except Exception:
                raw_ops = []
            if isinstance(raw_ops, list):
                for item in raw_ops:
                    op_obj = PendingEditOp.from_dict(item)
                    if op_obj is not None:
                        restored_ops.append(op_obj)

        self._edit_queue.clear()
        self._last_edit_queue.clear()
        self._editing_op_id = None
        if restored_ops:
            self._next_edit_op_id = max(
                self._next_edit_op_id,
                max(op.op_id for op in restored_ops) + 1,
            )
            self._queue_target_mode = "input"
            self._edit_queue = list(restored_ops)
            self._last_edit_queue = [
                dc_replace(
                    op,
                    sel_box=QtCore.QRectF(op.sel_box) if op.sel_box is not None else None,
                    target_box=QtCore.QRectF(op.target_box) if op.target_box is not None else None,
                )
                for op in restored_ops
            ]
            self._last_edit_target_mode = "input"

        self.preview_canvas.clear_custom_compare()
        self.preview_canvas.set_input_image(self._composed_input_img, reset_view=False)
        self.preview_canvas.set_result_image(res_img, reset_view=True)
        self._sync_canvas_queued_edits()
        self._refresh_edit_queue_ui()
        self._switch_to_mode("result")
        self._update_action_states()

        if self._composed_input_img is None:
            self._set_status(
                f"Loaded #{entry.index} (Result only; cached input unavailable)."
            )
        elif restored_layers:
            self._set_status(
                f"Loaded #{entry.index} (Input + Result + {len(restored_layers)} layer(s))."
            )
        elif restored_ops:
            self._set_status(
                f"Loaded #{entry.index} (Input + Result + {len(restored_ops)} edit box(es) on Input)."
            )
        else:
            self._set_status(f"Loaded #{entry.index} (Input + Result).")

    def _load_history_entry_prompt(self, entry: HistoryEntry) -> None:
        self._prompt_before_enhance = None
        self.undo_enhance_btn.setEnabled(False)
        self.raw_prompt_btn.setChecked(False)
        self.photoreal_btn.setChecked(entry.photorealism)
        self.prompt_edit.setPlainText(entry.prompt)
        self._set_status(f"Loaded prompt from #{entry.index}.")

    @Slot()
    def _on_load_history_image(self) -> None:
        entry = self._selected_history_entry()
        if entry is None:
            self._set_status("Select a History item first.")
            return
        self._load_history_entry_image(entry)

    @Slot()
    def _on_load_history_prompt(self) -> None:
        entry = self._selected_history_entry()
        if entry is None:
            self._set_status("Select a History item first.")
            return
        self._load_history_entry_prompt(entry)

    # ------------------------------------------------------------------ Helpers
    def _set_status(self, text: str, is_error: bool = False) -> None:
        sb = self.statusBar()
        if is_error != self._status_is_error:
            sb.setStyleSheet(
                scale_qss("QStatusBar { background-color: #2d161a; color: #fda4af; border-top: 1px solid #7f1d1d; padding: 2px 8px; }")
                if is_error
                else ""
            )
            self._status_is_error = is_error
        sb.showMessage(text)

    # ------------------------------------------------------------------ Settings, Cameras, DnD & Alerts (v1.30)
    @Slot()
    def _on_open_settings_dialog(self) -> None:
        dlg = SettingsDialog(
            self.config,
            cache_size_bytes=self._history_manager.get_cache_size_bytes(),
            session_spend_usd=self._session_spend_usd,
            parent=self,
        )
        dlg.settings_changed.connect(self._apply_settings_from_config)
        dlg.open_contour_settings_requested.connect(self._on_open_contour_settings)
        dlg.clear_temp_cache_requested.connect(self._prune_temp_cache_files)
        dlg.reset_session_spend_requested.connect(self._on_reset_session_spend)
        dlg.reset_lifetime_spend_requested.connect(self._on_reset_lifetime_spend)
        dlg.check_updates_requested.connect(lambda: self._start_update_check(manual=True))
        exec_dialog(dlg)

    @Slot()
    def _maybe_check_for_updates_on_startup(self) -> None:
        if not self.config.check_updates_on_startup:
            return
        if not is_in_3dsmax() and not os.environ.get("PORTAL_AI_FORCE_UPDATE_CHECK"):
            return
        now = time.time()
        if (now - float(self.config.last_update_check_ts or 0.0)) < UPDATE_CHECK_INTERVAL_SEC:
            return
        self._start_update_check(manual=False)

    def _start_update_check(self, *, manual: bool = False) -> None:
        if self._update_thread is not None:
            if manual:
                self._set_status("Already checking GitHub for updates...")
            return
        self._manual_update_check = bool(manual)
        if manual:
            self._set_status("Checking GitHub Releases for updates...")

        thread = QtCore.QThread()
        worker = UpdateCheckWorker(no_cache=bool(manual))
        worker.moveToThread(thread)
        _ACTIVE_THREADS.add(thread)
        self._update_thread = thread
        self._update_worker = worker

        thread.started.connect(worker.run)
        worker.finished.connect(self._on_update_check_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_update_thread_finished)
        thread.start()

    @Slot(object, str)
    def _on_update_check_finished(self, rel: Optional[ReleaseInfo], err: str) -> None:
        manual = self._manual_update_check
        self._manual_update_check = False
        if err:
            if manual:
                self._set_status(f"Update check failed: {err}", is_error=True)
            return

        self.config.last_update_check_ts = time.time()
        self.config.save()

        if rel is None or not is_newer_version(rel.version, __version__):
            self._latest_release = rel
            if hasattr(self, "update_pill_btn"):
                self.update_pill_btn.setVisible(False)
            if manual:
                self._set_status(f"Portal AI v{__version__} is up to date.")
            return

        self._latest_release = rel
        if not manual and self.config.skipped_update_version == rel.version:
            return

        if hasattr(self, "update_pill_btn"):
            self.update_pill_btn.setText(f"↑ v{rel.version}")
            self.update_pill_btn.setToolTip(
                f"Portal AI v{rel.version} is available on GitHub — click to view changelog & update"
            )
            self.update_pill_btn.setVisible(True)
        self._set_status(f"Update available: Portal AI v{rel.version} (click ↑ v{rel.version} to view).")
        if manual:
            self._on_open_update_dialog()

    @Slot()
    def _on_update_thread_finished(self) -> None:
        thread = self.sender()
        if isinstance(thread, QtCore.QThread):
            _ACTIVE_THREADS.discard(thread)
        if thread is self._update_thread:
            self._update_thread = None
            self._update_worker = None

    @Slot()
    def _on_open_update_dialog(self) -> None:
        rel = self._latest_release
        if rel is None:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(GITHUB_RELEASES_URL))
            return
        dlg = UpdateDialog(
            rel,
            current_version=__version__,
            in_3dsmax=is_in_3dsmax(),
            parent=self,
        )
        dlg.skip_version_requested.connect(self._on_skip_update_version)
        dlg.install_requested.connect(self._on_install_downloaded_mzp)
        exec_dialog(dlg)

    @Slot(str)
    def _on_skip_update_version(self, version: str) -> None:
        self.config.skipped_update_version = str(version or "").strip()
        self.config.save()
        if hasattr(self, "update_pill_btn"):
            self.update_pill_btn.setVisible(False)
        self._set_status(f"Skipped update notification for v{version}.")

    @Slot(str)
    def _on_install_downloaded_mzp(self, mzp_path: str) -> None:
        if self._is_busy():
            self._set_status(
                "Finish or cancel active renders before installing the update.",
                is_error=True,
            )
            return
        try:
            install_ms = extract_mzp_for_install(mzp_path)
        except Exception as exc:
            self._set_status(f"Update install failed: {exc}", is_error=True)
            return
        if not is_in_3dsmax():
            self._set_status(f"Update ready at {mzp_path} — drag and drop into 3ds Max to install.")
            return

        def _run_installer() -> None:
            try:
                import pymxs  # type: ignore

                pymxs.runtime.fileIn(install_ms)
            except Exception as exc:
                self._set_status(f"Failed to run updater script: {exc}", is_error=True)

        QtCore.QTimer.singleShot(150, _run_installer)

    @Slot()
    def _on_reset_session_spend(self) -> None:
        self._session_spend_usd = 0.0
        self._update_cost_label()

    @Slot()
    def _on_reset_lifetime_spend(self) -> None:
        self.config.total_spend_usd = 0.0
        self.config.save()
        self._update_cost_label()

    @Slot()
    def _apply_settings_from_config(self) -> None:
        self._loading_ui = True
        try:
            if self.config.save_size_mode == "render_size":
                self.radio_render_size.setChecked(True)
            else:
                self.radio_original_size.setChecked(True)
            m_idx = self.model_combo.findData(self.config.model)
            if m_idx >= 0:
                self.model_combo.setCurrentIndex(m_idx)
            if self.config.resolution == "1K":
                self.res_1k.setChecked(True)
            elif self.config.resolution == "4K":
                self.res_4k.setChecked(True)
            elif self.config.resolution == "8K":
                self.res_8k.setChecked(True)
            else:
                self.res_2k.setChecked(True)
        finally:
            self._loading_ui = False
        self._history_manager.set_max_cached_inputs(self.config.max_cached_inputs or None)
        set_user_scale_override(self.config.ui_scale)
        new_scale = ui_scale()
        scale_changed = abs(new_scale - getattr(self, "_applied_ui_scale", new_scale)) > 0.005
        self._sync_model_resolution_constraints()
        self._update_cost_label()
        self._update_action_states()
        if scale_changed:
            if not self._is_busy():
                self._set_status(f"Applying UI Scale {int(round(new_scale * 100))}%...")
                QtCore.QTimer.singleShot(50, self._relaunch_for_scale_change)
            else:
                self._set_status(
                    f"Settings saved (UI Scale {int(round(new_scale * 100))}%) — reopen Portal AI after active render finishes."
                )
        else:
            self._set_status("Settings saved.")

    @Slot()
    def _relaunch_for_scale_change(self) -> None:
        """Cleanly recreate PortalAIWindow so every widget, icon, and layout uses the new UI scale."""
        if self._is_busy():
            return
        try:
            import portal_ai as _pkg

            if not self.isMaximized():
                self._reset_geometry_on_close = True
            if getattr(_pkg, "_WINDOW_INSTANCE", None) is self:
                _pkg._WINDOW_INSTANCE = None
            self.close()
            self.deleteLater()
            _pkg.launch()
        except Exception as exc:
            self._set_status(f"Saved UI Scale — please reopen Portal AI manually ({exc}).")

    @Slot(str)
    def _on_canvas_image_dropped(self, path: str) -> None:
        if self._is_busy():
            self._set_status("Cannot load Input while generating.", is_error=True)
            return
        self.load_input_from_file(path, confirm_layers=True)

    @Slot()
    def _refresh_scene_cameras(self, quiet: bool = False) -> None:
        if not hasattr(self, "camera_combo"):
            return
        cams = list_scene_cameras()
        active_cam = get_active_viewport_camera()
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        if not cams:
            self.camera_combo.addItem("(No scene cameras)", "")
            self.camera_combo.setEnabled(False)
        else:
            self.camera_combo.setEnabled(True)
            for nm in cams:
                self.camera_combo.addItem(nm, nm)
            if active_cam:
                idx = self.camera_combo.findData(active_cam)
                if idx >= 0:
                    self.camera_combo.setCurrentIndex(idx)
        self.camera_combo.blockSignals(False)
        if not quiet:
            self._set_status(
                f"Found {len(cams)} scene camera(s)." if cams else "No cameras found in active 3ds Max scene."
            )

    @Slot(int)
    def _on_camera_combo_changed(self, index: int) -> None:
        if self._loading_ui or index < 0 or self._is_busy():
            return
        cam_name = str(self.camera_combo.itemData(index) or "").strip()
        if not cam_name:
            return
        if set_active_viewport_camera(cam_name):
            self._set_status(f"Switched viewport to camera: {cam_name}")
            if self.config.camera_switch_auto_grab:
                if self.source_combo.currentText() != "Viewport":
                    self.source_combo.setCurrentText("Viewport")
                self._on_grab()
        else:
            self._set_status(f"Could not switch to camera: {cam_name}", is_error=True)

    def _load_reference_payloads_for_paths(self, paths: List[str]) -> List[Tuple[bytes, str]]:
        payloads: List[Tuple[bytes, str]] = []
        for p in paths:
            if not p or not os.path.isfile(p):
                continue
            ext = os.path.splitext(p)[1].lower()
            mime = _REF_EXT_TO_MIME.get(ext, "image/png")
            try:
                with open(p, "rb") as fh:
                    data = fh.read()
                if data:
                    payloads.append((data, mime))
            except OSError:
                continue
        return payloads

    @Slot()
    def _on_open_camera_batch(self) -> None:
        cams = list_scene_cameras()
        dlg = CameraBatchDialog(
            cams,
            self._history_manager.list_entries(),
            current_model=self.config.model,
            current_resolution=self.config.resolution,
            existing_ref_count=len(self._reference_paths),
            refresh_cameras_fn=list_scene_cameras,
            parent=self,
        )
        if exec_dialog(dlg) != QtWidgets.QDialog.Accepted:
            return

        payload = dlg.result_payload()
        sel_cams = list(payload.get("cameras") or [])
        if not sel_cams:
            return
        look_mode = str(payload.get("look_lock_mode", "auto_first"))
        extra_paths = list(payload.get("extra_ref_paths") or [])
        res = str(payload.get("resolution", self.config.resolution))
        var_count = max(1, int(payload.get("variations", 1) or 1))

        user_prompt = self.prompt_edit.toPlainText()
        raw_mode = self.raw_prompt_btn.isChecked()
        photoreal = False if raw_mode else self.photoreal_btn.isChecked()
        if (raw_mode or not photoreal) and not user_prompt.strip():
            self._set_status("Enter a prompt (or turn Photorealism ON) before Camera Batch.", is_error=True)
            return

        base_refs = self._load_reference_payloads()
        extra_refs = self._load_reference_payloads_for_paths(extra_paths)
        combined_refs = list(base_refs)
        for r in extra_refs:
            if r not in combined_refs:
                combined_refs.append(r)

        vp_channel = (
            self.channel_combo.currentText()
            if self.source_combo.currentText() == "Viewport"
            else VIEWPORT_CHANNELS[0]
        ) or VIEWPORT_CHANNELS[0]
        contour_cfg = self._current_contour_settings()
        use_align = self.pad_square_chk.isChecked()
        active_model = self.config.model

        # Pre-capture all unique selected cameras upfront, then immediately restore user's viewport
        captured_by_cam: Dict[str, Dict[str, Any]] = {}
        failed_cams: List[str] = []
        orig_vp_state = capture_viewport_state() if is_in_3dsmax() else None
        try:
            if is_in_3dsmax():
                with self._busy_cursor(f"Capturing {len(sel_cams)} camera(s)..."):
                    for cam_name in sel_cams:
                        if cam_name in captured_by_cam:
                            continue
                        if not set_active_viewport_camera(cam_name):
                            failed_cams.append(f"{cam_name} (switch failed)")
                            continue
                        QtWidgets.QApplication.processEvents()
                        try:
                            grab_res = grab_viewport(
                                self._cache_root,
                                vp_channel,
                                contour_settings=contour_cfg,
                            )
                            cam_img = (
                                grab_res.raw_image
                                if grab_res.raw_image is not None
                                else QtGui.QImage(grab_res.raw_path)
                            )
                            if cam_img is None or cam_img.isNull():
                                raise RuntimeError("empty capture")
                            send_img = cam_img
                            pad_info = None
                            pad_ratio = ""
                            if use_align:
                                send_img, pad_info, pad_ratio = self._pad_for_model(
                                    cam_img, active_model
                                )
                            in_bytes, in_mime = qimage_to_payload_bytes(send_img, force_png=False)
                            captured_by_cam[cam_name] = {
                                "input_img": cam_img,
                                "input_bytes": in_bytes,
                                "input_mime": in_mime,
                                "square_pad_info": pad_info,
                                "padded_ratio": pad_ratio,
                                "channel": grab_res.channel,
                                "input_width": cam_img.width(),
                                "input_height": cam_img.height(),
                                "send_width": send_img.width(),
                                "send_height": send_img.height(),
                            }
                        except Exception as exc:
                            failed_cams.append(f"{cam_name} ({exc})")
        finally:
            if orig_vp_state is not None:
                restore_viewport_state(orig_vp_state)

        if is_in_3dsmax() and not captured_by_cam:
            detail = failed_cams[0] if failed_cams else "unknown error"
            self._set_status(f"Camera Batch aborted — failed to capture cameras: {detail}", is_error=True)
            return

        jobs: List[Dict[str, Any]] = []
        for cam_name in sel_cams:
            if is_in_3dsmax() and cam_name not in captured_by_cam:
                continue
            cap = captured_by_cam.get(cam_name)
            for v_idx in range(var_count):
                var_tag = f" #{v_idx + 1}" if var_count > 1 else ""
                jobs.append(
                    {
                        "camera_name": cam_name,
                        "camera_look_lock": (look_mode == "auto_first"),
                        "input_img": cap["input_img"] if cap else None,
                        "input_bytes": cap["input_bytes"] if cap else None,
                        "input_mime": cap["input_mime"] if cap else "image/png",
                        "geo_ref_bytes": None,
                        "geo_ref_mime": "image/png",
                        "mask_img": None,
                        "mask_bytes": None,
                        "crop_rect": None,
                        "crop_base_size": None,
                        "square_pad_info": cap["square_pad_info"] if cap else None,
                        "padded_ratio": cap["padded_ratio"] if cap else "",
                        "feather_px": self.feather_slider.value(),
                        "user_prompt": user_prompt,
                        "photorealism": photoreal,
                        "raw_prompt": raw_mode,
                        "upscale_mode": False,
                        "is_batch_or_multi": True,
                        "model": active_model,
                        "resolution": res,
                        "thinking_level": self.config.thinking_level,
                        "background_mode": self.config.background_mode,
                        "previous_interaction_id": None,
                        "reference_payloads": list(combined_refs),
                        "source": "Viewport",
                        "channel": cap["channel"] if cap else vp_channel,
                        "background": self.background_btn.isChecked(),
                        "input_width": cap["input_width"] if cap else 0,
                        "input_height": cap["input_height"] if cap else 0,
                        "send_width": cap["send_width"] if cap else 0,
                        "send_height": cap["send_height"] if cap else 0,
                        "label": f"{cam_name}{var_tag}",
                    }
                )
        if jobs:
            if failed_cams:
                self._set_status(
                    f"Captured {len(captured_by_cam)} camera(s) (skipped {len(failed_cams)} failed) — starting batch..."
                )
            self._enqueue_jobs(jobs)

    def _prepare_deferred_camera_job(self, job: Dict[str, Any], camera_name: str) -> bool:
        """Fallback deferred capture if a queued camera job has no pre-captured payload."""
        orig_vp_state = capture_viewport_state() if is_in_3dsmax() else None
        try:
            if not set_active_viewport_camera(camera_name):
                self._set_status(f"Camera Batch: failed to switch to '{camera_name}'.", is_error=True)
                return False
            QtWidgets.QApplication.processEvents()
            if self.source_combo.currentText() != "Viewport":
                self.source_combo.setCurrentText("Viewport")
            if not self._on_grab(allow_while_queued=True, confirm_layers=False):
                self._set_status(f"Camera Batch: failed to grab '{camera_name}'.", is_error=True)
                return False
            img = self._composed_input_img
            if img is None or img.isNull():
                self._set_status(f"Camera Batch: empty grab for '{camera_name}'.", is_error=True)
                return False
            send_img = img
            pad_info = None
            pad_ratio = ""
            try:
                if self.pad_square_chk.isChecked():
                    send_img, pad_info, pad_ratio = self._pad_for_model(
                        img, str(job.get("model", self.config.model))
                    )
                in_bytes, in_mime = qimage_to_payload_bytes(send_img, force_png=False)
            except Exception as exc:
                self._set_status(f"Camera Batch encode error ({camera_name}): {exc}", is_error=True)
                return False
            job["input_img"] = img
            job["input_bytes"] = in_bytes
            job["input_mime"] = in_mime
            job["square_pad_info"] = pad_info
            job["padded_ratio"] = pad_ratio
            job["channel"] = self._last_grab_channel
            job["input_width"] = img.width()
            job["input_height"] = img.height()
            job["send_width"] = send_img.width()
            job["send_height"] = send_img.height()
            return True
        finally:
            if orig_vp_state is not None:
                restore_viewport_state(orig_vp_state)

    def _notify_generation_complete(self, *, is_batch_end: bool) -> None:
        if not is_batch_end and not self.config.notify_every_batch_item:
            return
        if self.config.notify_sound and sys.platform.startswith("win"):
            try:
                import winsound

                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass
        if self.config.notify_taskbar_flash and not self.isActiveWindow():
            try:
                QtWidgets.QApplication.alert(self, 0)
            except Exception:
                pass

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        running = False
        if self._worker_thread is not None:
            try:
                running = self._worker_thread.isRunning()
            except RuntimeError:
                running = False

        if getattr(self, "_batch_dialog", None) is not None:
            try:
                self._batch_dialog.close()
            except Exception:
                pass
        if getattr(self, "_contour_dialog", None) is not None:
            try:
                self._contour_dialog.close()
            except Exception:
                pass
        if running:
            reply = QtWidgets.QMessageBox.question(
                self,
                "Generation In Progress",
                "An AI generation is currently running. Cancel it and close?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if reply != QtWidgets.QMessageBox.Yes:
                event.ignore()
                return
            self._cancel_all_requested = True
            self._job_queue.clear()
            self._retry_payloads.clear()
            if self._cancel_event is not None:
                self._cancel_event.set()
            if self._worker is not None:
                try:
                    self._worker.succeeded.disconnect(self._on_generation_succeeded)
                    self._worker.failed.disconnect(self._on_generation_failed)
                    self._worker.cancelled.disconnect(self._on_generation_cancelled)
                except Exception:
                    pass
                self._worker.abort()
            if self._worker_thread is not None:
                try:
                    self._worker_thread.quit()
                    self._worker_thread.wait(1500)
                except RuntimeError:
                    pass

        self._elapsed_timer.stop()
        self._startup_update_timer.stop()
        self._layer_recomp_timer.stop()
        self._layer_settle_timer.stop()
        self._hist_search_timer.stop()
        self._save_debounce_timer.stop()
        self._contour_recomposite_timer.stop()

        if self._enhance_worker is not None:
            try:
                self._enhance_worker.succeeded.disconnect(self._on_enhance_succeeded)
                self._enhance_worker.failed.disconnect(self._on_enhance_failed)
                self._enhance_worker.cancelled.disconnect(self._on_enhance_cancelled)
            except Exception:
                pass
            try:
                self._enhance_worker.abort()
            except Exception:
                pass
        if self._enhance_thread is not None:
            try:
                self._enhance_thread.quit()
                self._enhance_thread.wait(800)
            except RuntimeError:
                pass
        self._enhance_thread = None
        self._enhance_worker = None
        self._pending_prompt_before_enhance = None
        self.prompt_edit.setReadOnly(False)
        self.enhance_prompt_btn.setEnabled(True)
        self.enhance_prompt_btn.setText("✨ Enhance Prompt")

        if self._psd_thread is not None:
            try:
                self._psd_thread.quit()
                self._psd_thread.wait(3000)
            except RuntimeError:
                pass

        if self._update_worker is not None:
            try:
                self._update_worker.finished.disconnect(self._on_update_check_finished)
            except Exception:
                pass
        if self._update_thread is not None:
            try:
                self._update_thread.quit()
                self._update_thread.wait(500)
            except RuntimeError:
                pass
        self._update_thread = None
        self._update_worker = None

        self._remove_app_event_filter()
        self._prune_temp_cache_files()
        try:
            if getattr(self, "_reset_geometry_on_close", False):
                self.config.window_geometry = ""
            else:
                geom_b64 = bytes(self.saveGeometry().toBase64()).decode("ascii")
                self.config.window_geometry = geom_b64
            self.config.last_prompt = self.prompt_edit.toPlainText()
            self.config.save()
        except Exception:
            pass
        try:
            import portal_ai as _pkg

            if getattr(_pkg, "_WINDOW_INSTANCE", None) is self:
                _pkg._WINDOW_INSTANCE = None
        except Exception:
            pass
        super().closeEvent(event)
