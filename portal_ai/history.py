"""Per-output-folder generation history with atomic writes, path containment, and cached listing."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from typing import Any, List, Optional, Tuple

from .config import get_default_output_folder
from .qt_compat import Qt, QtCore, QtGui, load_scaled_qimage


MAX_CACHED_INPUTS: Optional[int] = None
HISTORY_FILENAME = "PortalAI_history.txt"


def _is_within_dir(path: str, root_dir: str, *, allow_equal: bool = False) -> bool:
    """Return True iff path resolves strictly inside root_dir (rejecting symlinks & traversal)."""
    if not path or not root_dir:
        return False
    try:
        if os.path.islink(path):
            return False
        rp = os.path.normcase(os.path.realpath(path))
        rr = os.path.normcase(os.path.realpath(root_dir))
        if os.path.commonpath([rp, rr]) != rr:
            return False
        return allow_equal or rp != rr
    except (ValueError, OSError):
        return False


def _is_safe_history_path(path: str, allowed_roots: Tuple[str, ...]) -> bool:
    """Reject UNC paths (unless an allowed root shares the same UNC host/share) & outside paths."""
    if not path:
        return False
    if path.startswith("\\\\") or path.startswith("//"):
        norm_p = os.path.normcase(os.path.abspath(path))
        if not any(
            norm_p.startswith(os.path.normcase(os.path.abspath(r)))
            for r in allowed_roots
            if r and (r.startswith("\\\\") or r.startswith("//"))
        ):
            return False
    return any(_is_within_dir(path, root) for root in allowed_roots if root)


@dataclass
class HistoryEntry:
    index: int
    timestamp: str
    result_path: str
    input_cache_path: str
    thumb_path: str
    prompt: str
    photorealism: bool
    background: bool
    resolution: str
    model: str
    source: str
    channel: str
    input_width: int
    input_height: int
    interaction_id: str = ""
    layers_path: str = ""
    starred: bool = False
    edit_ops_json: str = ""

    @property
    def has_edit_ops(self) -> bool:
        return bool(self.edit_ops_json)

    @property
    def result_exists(self) -> bool:
        return bool(self.result_path and os.path.isfile(self.result_path))

    @property
    def input_exists(self) -> bool:
        return bool(self.input_cache_path and os.path.isfile(self.input_cache_path))

    @property
    def has_layers(self) -> bool:
        return bool(self.layers_path and os.path.isfile(self.layers_path))


def get_default_cache_root() -> str:
    """Return per-user local cache dir (%LOCALAPPDATA%/PortalAI/cache on Windows, else ~/.portal_ai/history_cache)."""
    candidates: List[str] = []
    if sys.platform.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            candidates.append(os.path.join(local_app, "PortalAI", "cache"))
    candidates.append(os.path.join(os.path.expanduser("~"), ".portal_ai", "history_cache"))

    for cand in candidates:
        try:
            os.makedirs(cand, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cand, prefix=".probe_", delete=True):
                pass
            return cand
        except OSError:
            continue
    return candidates[-1]


class HistoryManager:
    """Tracks generations in <output_folder>/PortalAI_history.txt and caches thumbs/inputs."""

    def __init__(
        self,
        output_folder: str,
        cache_root: Optional[str] = None,
        max_cached_inputs: Optional[int] = None,
    ) -> None:
        clean_folder = (output_folder or "").strip() or get_default_output_folder()
        self.output_folder = os.path.abspath(clean_folder)
        self.cache_root = os.path.abspath(cache_root or get_default_cache_root())
        self._max_cached_inputs: Optional[int] = (
            max_cached_inputs if max_cached_inputs is not None else MAX_CACHED_INPUTS
        )
        folder_hash = hashlib.md5(
            os.path.normcase(self.output_folder).encode("utf-8")
        ).hexdigest()[:16]
        self.cache_dir = os.path.join(self.cache_root, folder_hash)
        self.thumbs_dir = os.path.join(self.cache_dir, "thumbs")
        self.inputs_dir = os.path.join(self.cache_dir, "inputs")
        self.layers_dir = os.path.join(self.cache_dir, "layers")
        self.history_file = os.path.join(self.output_folder, HISTORY_FILENAME)
        self._cache_stat: Optional[Tuple[int, int]] = None
        self._cached_entries: List[HistoryEntry] = []
        self._migrate_legacy_cache_if_needed(folder_hash)

    def _migrate_legacy_cache_if_needed(self, folder_hash: str) -> None:
        """One-time safe copy of legacy <plugin_dir>/history_cache/<hash> files into the user cache."""
        legacy_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "history_cache", folder_hash)
        try:
            if not os.path.isdir(legacy_dir) or os.path.islink(legacy_dir):
                return
            if os.path.normcase(os.path.realpath(legacy_dir)) == os.path.normcase(os.path.realpath(self.cache_dir)):
                return
        except OSError:
            return

        for sub_name, dst_dir in (("thumbs", self.thumbs_dir), ("inputs", self.inputs_dir)):
            src_sub = os.path.join(legacy_dir, sub_name)
            if not os.path.isdir(src_sub) or os.path.islink(src_sub):
                continue
            try:
                os.makedirs(dst_dir, exist_ok=True)
                for fname in os.listdir(src_sub):
                    src_f = os.path.join(src_sub, fname)
                    dst_f = os.path.join(dst_dir, fname)
                    if (
                        not os.path.islink(src_f)
                        and os.path.isfile(src_f)
                        and not os.path.exists(dst_f)
                    ):
                        try:
                            shutil.copy2(src_f, dst_f)
                        except OSError:
                            pass
            except OSError:
                pass

        src_layers = os.path.join(legacy_dir, "layers")
        if os.path.isdir(src_layers) and not os.path.islink(src_layers):
            try:
                os.makedirs(self.layers_dir, exist_ok=True)
                for sub in os.listdir(src_layers):
                    src_lsub = os.path.join(src_layers, sub)
                    dst_lsub = os.path.join(self.layers_dir, sub)
                    if not os.path.isdir(src_lsub) or os.path.islink(src_lsub):
                        continue
                    os.makedirs(dst_lsub, exist_ok=True)
                    for fname in os.listdir(src_lsub):
                        src_f = os.path.join(src_lsub, fname)
                        dst_f = os.path.join(dst_lsub, fname)
                        if (
                            not os.path.islink(src_f)
                            and os.path.isfile(src_f)
                            and not os.path.exists(dst_f)
                        ):
                            try:
                                shutil.copy2(src_f, dst_f)
                            except OSError:
                                pass
            except OSError:
                pass

    def _ensure_dirs(self) -> None:
        os.makedirs(self.output_folder, exist_ok=True)
        os.makedirs(self.thumbs_dir, exist_ok=True)
        os.makedirs(self.inputs_dir, exist_ok=True)
        os.makedirs(self.layers_dir, exist_ok=True)

    def _invalidate_cache(self) -> None:
        self._cache_stat = None

    def _sanitize_loaded_paths(self, entry: HistoryEntry) -> HistoryEntry:
        if entry.thumb_path and not _is_safe_history_path(entry.thumb_path, (self.thumbs_dir,)):
            base = os.path.basename(entry.thumb_path)
            cand = os.path.join(self.thumbs_dir, base) if base else ""
            entry.thumb_path = cand if (cand and _is_within_dir(cand, self.thumbs_dir) and os.path.isfile(cand)) else ""
        if entry.input_cache_path and not _is_safe_history_path(entry.input_cache_path, (self.inputs_dir,)):
            base = os.path.basename(entry.input_cache_path)
            cand = os.path.join(self.inputs_dir, base) if base else ""
            entry.input_cache_path = cand if (cand and _is_within_dir(cand, self.inputs_dir) and os.path.isfile(cand)) else ""
        if entry.layers_path and not _is_safe_history_path(entry.layers_path, (self.layers_dir,)):
            remapped = ""
            if os.path.basename(entry.layers_path) == "layers.json":
                sub = os.path.basename(os.path.dirname(entry.layers_path))
                cand = os.path.join(self.layers_dir, sub, "layers.json") if sub else ""
                if cand and _is_within_dir(cand, self.layers_dir) and os.path.isfile(cand):
                    remapped = cand
            entry.layers_path = remapped
        if entry.result_path and not _is_safe_history_path(
            entry.result_path, (self.output_folder, self.cache_root)
        ):
            entry.result_path = ""
        return entry

    def ensure_thumbnail(self, entry: HistoryEntry) -> str:
        """Return a valid cached thumbnail path, regenerating one from result_path if needed."""
        if entry.thumb_path and _is_within_dir(entry.thumb_path, self.thumbs_dir) and os.path.isfile(entry.thumb_path):
            return entry.thumb_path
        if (
            not entry.result_path
            or not _is_safe_history_path(entry.result_path, (self.output_folder, self.cache_root))
            or not os.path.isfile(entry.result_path)
        ):
            return ""
        safe_ts = re.sub(r"[^0-9A-Za-z_-]+", "_", entry.timestamp or "0") or "0"
        cand_jpg = os.path.join(self.thumbs_dir, f"{entry.index:04d}_{safe_ts}.jpg")
        if _is_within_dir(cand_jpg, self.thumbs_dir) and os.path.isfile(cand_jpg):
            entry.thumb_path = cand_jpg
            return cand_jpg
        try:
            os.makedirs(self.thumbs_dir, exist_ok=True)
            thumb = load_scaled_qimage(entry.result_path, 160)
            if thumb.isNull():
                return ""
            if thumb.convertToFormat(QtGui.QImage.Format_RGB888).save(cand_jpg, "JPEG", 88):
                entry.thumb_path = cand_jpg
                return cand_jpg
            cand_png = os.path.join(self.thumbs_dir, f"{entry.index:04d}_{safe_ts}.png")
            if thumb.save(cand_png, "PNG"):
                entry.thumb_path = cand_png
                return cand_png
        except OSError:
            pass
        return ""

    def _write_entries_atomic(self, entries: List[HistoryEntry]) -> bool:
        tmp_path = self.history_file + ".tmp"
        try:
            os.makedirs(self.output_folder, exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as fh:
                for e in entries:
                    fh.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")
            os.replace(tmp_path, self.history_file)
            self._invalidate_cache()
            return True
        except OSError:
            if os.path.isfile(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            return False

    def list_entries(self) -> List[HistoryEntry]:
        """Load all history entries for the current output folder (mtime-cached, OSError-safe)."""
        try:
            st = os.stat(self.history_file)
            sig = (st.st_mtime_ns, st.st_size)
            if sig == self._cache_stat:
                return list(self._cached_entries)
        except OSError:
            self._cache_stat = None
            self._cached_entries = []
            return []

        entries: List[HistoryEntry] = []
        try:
            with open(self.history_file, "r", encoding="utf-8") as fh:
                for line in fh:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        data = json.loads(raw)
                        if not isinstance(data, dict):
                            continue
                        entry = HistoryEntry(
                            index=int(data.get("index", len(entries) + 1)),
                            timestamp=str(data.get("timestamp", "")),
                            result_path=str(data.get("result_path", "")),
                            input_cache_path=str(data.get("input_cache_path", "")),
                            thumb_path=str(data.get("thumb_path", "")),
                            prompt=str(data.get("prompt", "")),
                            photorealism=bool(data.get("photorealism", True)),
                            background=bool(data.get("background", False)),
                            resolution=str(data.get("resolution", "2K")),
                            model=str(data.get("model", "")),
                            source=str(data.get("source", "")),
                            channel=str(data.get("channel", "")),
                            input_width=int(data.get("input_width", 0)),
                            input_height=int(data.get("input_height", 0)),
                            interaction_id=str(data.get("interaction_id", "")),
                            layers_path=str(data.get("layers_path", "")),
                            starred=bool(data.get("starred", False)),
                            edit_ops_json=str(data.get("edit_ops_json", "")),
                        )
                        entries.append(self._sanitize_loaded_paths(entry))
                    except Exception:
                        continue
        except OSError:
            return []

        self._cache_stat = sig
        self._cached_entries = entries
        return list(entries)

    def add_entry(
        self,
        *,
        timestamp: str,
        result_path: str,
        input_qimage: Optional[QtGui.QImage],
        result_qimage: Optional[QtGui.QImage],
        prompt: str,
        photorealism: bool,
        background: bool,
        resolution: str,
        model: str,
        source: str,
        channel: str,
        input_width: int,
        input_height: int,
        interaction_id: str = "",
        layers: Optional[List[Any]] = None,
        reuse_input_file: Optional[str] = None,
        edit_ops_json: str = "",
    ) -> HistoryEntry:
        """Record a new generation, save thumbnail, input cache, optional layers, and prune old inputs."""
        self._ensure_dirs()
        existing = self.list_entries()
        next_index = max((e.index for e in existing), default=0) + 1
        safe_ts = re.sub(r"[^0-9A-Za-z_-]+", "_", timestamp or "0") or "0"

        thumb_path = ""
        if result_qimage is not None and not result_qimage.isNull():
            thumb = result_qimage.scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if not thumb.isNull():
                candidate_jpg = os.path.join(self.thumbs_dir, f"{next_index:04d}_{safe_ts}.jpg")
                if thumb.convertToFormat(QtGui.QImage.Format_RGB888).save(candidate_jpg, "JPEG", 88):
                    thumb_path = candidate_jpg
                else:
                    candidate_png = os.path.join(self.thumbs_dir, f"{next_index:04d}_{safe_ts}.png")
                    if thumb.save(candidate_png, "PNG"):
                        thumb_path = candidate_png

        input_cache_path = ""
        candidate_input = os.path.join(self.inputs_dir, f"{next_index:04d}_{safe_ts}.png")
        if reuse_input_file and os.path.isfile(reuse_input_file):
            try:
                os.link(reuse_input_file, candidate_input)
                input_cache_path = candidate_input
            except OSError:
                try:
                    shutil.copyfile(reuse_input_file, candidate_input)
                    input_cache_path = candidate_input
                except OSError:
                    input_cache_path = ""
        if not input_cache_path and input_qimage is not None and not input_qimage.isNull():
            if input_qimage.save(candidate_input, "PNG"):
                input_cache_path = candidate_input

        layers_path = ""
        if layers:
            entry_layers_dir = os.path.join(self.layers_dir, f"{next_index:04d}_{safe_ts}")
            os.makedirs(entry_layers_dir, exist_ok=True)
            manifest: List[dict] = []
            for idx_l, lay in enumerate(layers):
                res_img = getattr(lay, "result_img", None)
                if res_img is None or res_img.isNull():
                    continue
                res_fname = f"layer_{idx_l:02d}_result.png"
                res_fpath = os.path.join(entry_layers_dir, res_fname)
                if not res_img.save(res_fpath, "PNG"):
                    continue
                mask_fname = ""
                mask_img = getattr(lay, "mask_img", None)
                if mask_img is not None and not mask_img.isNull():
                    m_gray = (
                        mask_img
                        if mask_img.format() == QtGui.QImage.Format_Grayscale8
                        else mask_img.convertToFormat(QtGui.QImage.Format_Grayscale8)
                    )
                    m_cand = f"layer_{idx_l:02d}_mask.png"
                    if m_gray.save(os.path.join(entry_layers_dir, m_cand), "PNG"):
                        mask_fname = m_cand
                cr = getattr(lay, "crop_rect", None)
                cbs = getattr(lay, "crop_base_size", None)
                manifest.append(
                    {
                        "name": str(getattr(lay, "name", f"Layer {idx_l + 1}")),
                        "result_file": res_fname,
                        "mask_file": mask_fname,
                        "feather_px": int(getattr(lay, "feather_px", 8)),
                        "opacity": float(getattr(lay, "opacity", 1.0)),
                        "enabled": bool(getattr(lay, "enabled", True)),
                        "prompt": str(getattr(lay, "prompt", "")),
                        "result_path": str(getattr(lay, "result_path", "")),
                        "crop_rect": (
                            [cr.x(), cr.y(), cr.width(), cr.height()]
                            if (cr is not None and not cr.isEmpty())
                            else None
                        ),
                        "crop_base_size": (
                            [cbs.width(), cbs.height()]
                            if (cbs is not None and cbs.isValid())
                            else None
                        ),
                        "offset_x": int(getattr(lay, "offset_x", 0)),
                        "offset_y": int(getattr(lay, "offset_y", 0)),
                    }
                )
            if manifest:
                manifest_path = os.path.join(entry_layers_dir, "layers.json")
                with open(manifest_path, "w", encoding="utf-8") as lfh:
                    json.dump(manifest, lfh, ensure_ascii=False, indent=2)
                layers_path = manifest_path
            else:
                shutil.rmtree(entry_layers_dir, ignore_errors=True)

        entry = HistoryEntry(
            index=next_index,
            timestamp=safe_ts,
            result_path=os.path.abspath(result_path) if result_path else "",
            input_cache_path=input_cache_path,
            thumb_path=thumb_path,
            prompt=prompt,
            photorealism=photorealism,
            background=background,
            resolution=resolution,
            model=model,
            source=source,
            channel=channel,
            input_width=input_width,
            input_height=input_height,
            interaction_id=interaction_id,
            layers_path=layers_path,
            edit_ops_json=edit_ops_json,
        )

        with open(self.history_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")

        self._invalidate_cache()
        self._prune_old_inputs(existing + [entry])
        return entry

    def load_entry_layers(self, entry: HistoryEntry) -> List[Any]:
        """Reconstruct EditLayer objects for a HistoryEntry that saved layer state."""
        if not entry.has_layers or not _is_within_dir(entry.layers_path, self.layers_dir):
            return []
        try:
            with open(entry.layers_path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
        except Exception:
            return []
        if not isinstance(manifest, list):
            return []

        from .layer_stack import EditLayer

        base_dir = os.path.dirname(entry.layers_path)
        restored: List[EditLayer] = []
        for idx, item in enumerate(manifest, start=1):
            if not isinstance(item, dict):
                continue
            res_file = str(item.get("result_file", ""))
            if not res_file or os.path.basename(res_file) != res_file:
                continue
            res_full = os.path.join(base_dir, res_file)
            if not _is_within_dir(res_full, base_dir):
                continue
            res_img = QtGui.QImage(res_full)
            if res_img.isNull():
                continue
            mask_img = None
            mask_file = str(item.get("mask_file", ""))
            if mask_file and os.path.basename(mask_file) == mask_file:
                mask_full = os.path.join(base_dir, mask_file)
                if _is_within_dir(mask_full, base_dir):
                    m_loaded = QtGui.QImage(mask_full)
                    if not m_loaded.isNull():
                        mask_img = m_loaded.convertToFormat(QtGui.QImage.Format_Grayscale8).copy()
            try:
                cr_data = item.get("crop_rect")
                crop_rect = (
                    QtCore.QRect(int(cr_data[0]), int(cr_data[1]), int(cr_data[2]), int(cr_data[3]))
                    if (isinstance(cr_data, list) and len(cr_data) == 4)
                    else None
                )
                cbs_data = item.get("crop_base_size")
                crop_base_size = (
                    QtCore.QSize(int(cbs_data[0]), int(cbs_data[1]))
                    if (isinstance(cbs_data, list) and len(cbs_data) == 2)
                    else None
                )
                restored.append(
                    EditLayer(
                        layer_id=idx,
                        name=str(item.get("name", f"Layer {idx}")),
                        result_img=res_img,
                        mask_img=mask_img,
                        feather_px=int(item.get("feather_px", 8)),
                        opacity=float(item.get("opacity", 1.0)),
                        enabled=bool(item.get("enabled", True)),
                        prompt=str(item.get("prompt", "")),
                        result_path=str(item.get("result_path", "")),
                        crop_rect=crop_rect,
                        crop_base_size=crop_base_size,
                        offset_x=int(item.get("offset_x", 0)),
                        offset_y=int(item.get("offset_y", 0)),
                    )
                )
            except (TypeError, ValueError):
                continue
        return restored

    def set_starred(self, entry_index: int, starred: bool) -> bool:
        """Atomically toggle the starred/favorite flag on a HistoryEntry."""
        entries = self.list_entries()
        found = False
        for e in entries:
            if e.index == entry_index:
                e.starred = bool(starred)
                found = True
                break
        if not found:
            return False
        return self._write_entries_atomic(entries)

    def remove_entry(self, entry_index: int, delete_result_file: bool = False) -> bool:
        """Atomically remove an entry by index from PortalAI_history.txt and clean its contained cache."""
        entries = self.list_entries()
        kept: List[HistoryEntry] = []
        removed: Optional[HistoryEntry] = None
        for e in entries:
            if e.index == entry_index and removed is None:
                removed = e
            else:
                kept.append(e)

        if removed is None:
            return False

        if not self._write_entries_atomic(kept):
            return False

        still_referenced = {
            os.path.normcase(os.path.realpath(e.input_cache_path))
            for e in kept
            if e.input_cache_path
        }
        if (
            removed.thumb_path
            and _is_within_dir(removed.thumb_path, self.thumbs_dir)
            and os.path.isfile(removed.thumb_path)
        ):
            try:
                os.remove(removed.thumb_path)
            except OSError:
                pass
        if (
            removed.input_cache_path
            and _is_within_dir(removed.input_cache_path, self.inputs_dir)
            and os.path.isfile(removed.input_cache_path)
            and os.path.normcase(os.path.realpath(removed.input_cache_path)) not in still_referenced
        ):
            try:
                os.remove(removed.input_cache_path)
            except OSError:
                pass

        still_layer_dirs = {
            os.path.normcase(os.path.realpath(os.path.dirname(e.layers_path)))
            for e in kept
            if e.layers_path
        }
        if removed.layers_path and _is_within_dir(removed.layers_path, self.layers_dir):
            rem_ldir = os.path.dirname(removed.layers_path)
            rem_ldir_real = os.path.normcase(os.path.realpath(rem_ldir))
            if (
                _is_within_dir(rem_ldir, self.layers_dir)
                and not os.path.islink(rem_ldir)
                and os.path.isdir(rem_ldir)
                and rem_ldir_real not in still_layer_dirs
            ):
                shutil.rmtree(rem_ldir, ignore_errors=True)

        if (
            delete_result_file
            and removed.result_path
            and _is_safe_history_path(removed.result_path, (self.output_folder, self.cache_root))
            and os.path.isfile(removed.result_path)
        ):
            try:
                os.remove(removed.result_path)
            except OSError:
                pass
        return True

    def set_max_cached_inputs(self, limit: Optional[int]) -> None:
        """Update per-folder cached input retention limit (None or <=0 keeps all)."""
        self._max_cached_inputs = int(limit) if (limit is not None and int(limit) > 0) else None

    def get_cache_size_bytes(self) -> int:
        """Return total disk size in bytes of this output folder's local cache directory."""
        total = 0
        if not os.path.isdir(self.cache_dir):
            return 0
        for root, _, files in os.walk(self.cache_dir):
            for fname in files:
                fpath = os.path.join(root, fname)
                try:
                    if not os.path.islink(fpath):
                        total += os.path.getsize(fpath)
                except OSError:
                    pass
        return total

    def _prune_old_inputs(self, entries: List[HistoryEntry]) -> None:
        """Keep all cached Input images and layer stacks when limit is None/<=0."""
        limit = self._max_cached_inputs
        if not limit or limit <= 0 or len(entries) <= limit:
            return
        keep_paths = {
            os.path.normcase(os.path.realpath(e.input_cache_path))
            for e in entries[-limit:]
            if e.input_cache_path
        }
        if os.path.isdir(self.inputs_dir):
            for fname in os.listdir(self.inputs_dir):
                full = os.path.join(self.inputs_dir, fname)
                if _is_within_dir(full, self.inputs_dir) and os.path.normcase(os.path.realpath(full)) not in keep_paths:
                    try:
                        os.remove(full)
                    except OSError:
                        pass

        keep_layer_dirs = {
            os.path.normcase(os.path.realpath(os.path.dirname(e.layers_path)))
            for e in entries[-limit:]
            if e.layers_path
        }
        if os.path.isdir(self.layers_dir):
            for dname in os.listdir(self.layers_dir):
                full_d = os.path.join(self.layers_dir, dname)
                if (
                    _is_within_dir(full_d, self.layers_dir)
                    and not os.path.islink(full_d)
                    and os.path.isdir(full_d)
                    and os.path.normcase(os.path.realpath(full_d)) not in keep_layer_dirs
                ):
                    shutil.rmtree(full_d, ignore_errors=True)
