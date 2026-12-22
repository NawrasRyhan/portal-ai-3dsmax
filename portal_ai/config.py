"""Persistent INI configuration manager for Portal AI."""

from __future__ import annotations

import base64
import configparser
import ctypes
from ctypes import wintypes
import io
import json
import math
import os
import re
import shutil
import sys
from typing import Dict, List, Optional

from .presets import DEFAULT_ARCHVIZ_PRESETS, PRESETS_VERSION


MAX_RECENT_FOLDERS = 15

PROVIDER_GEMINI = "gemini"
PROVIDER_RUNNINGHUB = "runninghub"
PROVIDER_ANTIGRAVITY = "antigravity"
PROVIDER_GFLOW = "gflow"
SUPPORTED_PROVIDERS = [
    (PROVIDER_GEMINI, "Gemini API"),
    (PROVIDER_RUNNINGHUB, "RunningHub"),
    (PROVIDER_ANTIGRAVITY, "Antigravity CLI (Pro)"),
    (PROVIDER_GFLOW, "Google Flow (gflow)"),
]

NANO_BANANA_3_MODEL = "gemini-nano-banana-3"
DEFAULT_MODEL = NANO_BANANA_3_MODEL
ANTIGRAVITY_CLI_MODEL = "antigravity-cli"
RH_NANO_BANANA_3_MODEL = "rh:nano-banana-3"
RH_NANO_BANANA_21_MODEL = "rh:nano-banana-2.1"
RH_NANO_BANANA_2_LITE_MODEL = "rh:nano-banana-2-lite"
GFLOW_NANO_BANANA_3_MODEL = "gflow:nano3"
GFLOW_NANO_BANANA_21_MODEL = "gflow:nano2"
GFLOW_NANO_BANANA_PRO_MODEL = "gflow:nano-pro"
GFLOW_NANO_BANANA_2_LITE_MODEL = "gflow:nano2-lite"

GEMINI_MODELS = [
    (NANO_BANANA_3_MODEL, "Nano Banana 3"),
    ("gemini-nano-banana-2.1", "Nano Banana 2.1"),
    ("gemini-3-pro-image", "Nano Banana Pro"),
    ("gemini-3.1-flash-lite-image", "Nano Banana 2 Lite"),
]
RUNNINGHUB_MODELS = [
    (RH_NANO_BANANA_3_MODEL, "Nano Banana 3"),
    (RH_NANO_BANANA_21_MODEL, "Nano Banana 2.1"),
    (RH_NANO_BANANA_2_LITE_MODEL, "Nano Banana 2 Lite"),
]
ANTIGRAVITY_MODELS = [
    (ANTIGRAVITY_CLI_MODEL, "Antigravity CLI (No API Key)"),
]
GFLOW_MODELS = [
    (GFLOW_NANO_BANANA_3_MODEL, "Nano Banana 3 (gflow)"),
    (GFLOW_NANO_BANANA_21_MODEL, "Nano Banana 2.1 (gflow)"),
    (GFLOW_NANO_BANANA_PRO_MODEL, "Nano Banana Pro (gflow)"),
    (GFLOW_NANO_BANANA_2_LITE_MODEL, "Nano Banana 2 Lite (gflow)"),
]
SUPPORTED_MODELS = GEMINI_MODELS + RUNNINGHUB_MODELS + ANTIGRAVITY_MODELS + GFLOW_MODELS


def models_for_provider(provider: str) -> List[tuple[str, str]]:
    p = (provider or "").strip().lower()
    if p == PROVIDER_RUNNINGHUB:
        return list(RUNNINGHUB_MODELS)
    if p == PROVIDER_ANTIGRAVITY:
        return list(ANTIGRAVITY_MODELS)
    if p == PROVIDER_GFLOW:
        return list(GFLOW_MODELS)
    return list(GEMINI_MODELS)


def provider_for_model(model: str) -> str:
    m = (model or "").strip()
    if m.startswith("rh:"):
        return PROVIDER_RUNNINGHUB
    if m.startswith("gflow:"):
        return PROVIDER_GFLOW
    if m == ANTIGRAVITY_CLI_MODEL:
        return PROVIDER_ANTIGRAVITY
    return PROVIDER_GEMINI


def is_runninghub_model(model: str) -> bool:
    return (model or "").strip().startswith("rh:")


def is_gflow_model(model: str) -> bool:
    return (model or "").strip().startswith("gflow:")


def is_nb3_model(model: str) -> bool:
    return (model or "").strip() in (NANO_BANANA_3_MODEL, RH_NANO_BANANA_3_MODEL)

_RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_DPAPI_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _protect_secret(plaintext: str) -> str:
    """Encrypt API key with Windows DPAPI (per-user, per-machine) when available."""
    clean = (plaintext or "").strip()
    if not clean:
        return ""
    if not sys.platform.startswith("win"):
        return clean
    try:
        raw = clean.encode("utf-8")
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
        out_blob = _DATA_BLOB()
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "PortalAI",
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            return clean
        try:
            encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return _DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return clean


def _unprotect_secret(stored: str) -> str:
    """Decrypt DPAPI-protected secret, or transparently return legacy plaintext."""
    clean = (stored or "").strip()
    if not clean:
        return ""
    if not clean.startswith(_DPAPI_PREFIX):
        return clean
    if not sys.platform.startswith("win"):
        return ""
    try:
        raw = base64.b64decode(clean[len(_DPAPI_PREFIX) :].encode("ascii"), validate=True)
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
        out_blob = _DATA_BLOB()
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            return ""
        try:
            decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return decrypted.decode("utf-8", errors="ignore").strip()
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return ""


def sanitize_base_name(name: str) -> str:
    """Strip Windows-illegal filename characters, traversal, and reserved device names."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (name or "").strip())
    clean = clean[:80].strip(" .")
    stem = clean.split(".")[0].upper() if clean else ""
    if not clean or stem in _RESERVED_WIN_NAMES:
        return "project"
    return clean


def get_default_ini_path() -> str:
    """Return <userScripts>/portal_ai.ini inside 3ds Max, or ~/.portal_ai/portal_ai.ini."""
    try:
        import pymxs  # type: ignore

        rt = pymxs.runtime
        scripts_dir = str(rt.getDir(rt.Name("userScripts")))
        if scripts_dir and os.path.isdir(scripts_dir):
            return os.path.join(scripts_dir, "portal_ai.ini")
    except Exception:
        pass
    home_dir = os.path.join(os.path.expanduser("~"), ".portal_ai")
    os.makedirs(home_dir, exist_ok=True)
    return os.path.join(home_dir, "portal_ai.ini")


def get_default_output_folder() -> str:
    """Return a sensible default output folder."""
    return os.path.join(os.path.expanduser("~"), "Documents", "PortalAI_Output")


def _safe_getbool(cp: configparser.ConfigParser, section: str, option: str, fallback: bool) -> bool:
    try:
        return cp.getboolean(section, option, fallback=fallback)
    except (ValueError, TypeError):
        return fallback


def _safe_getint(cp: configparser.ConfigParser, section: str, option: str, fallback: int) -> int:
    try:
        return cp.getint(section, option, fallback=fallback)
    except (ValueError, TypeError):
        return fallback


def _safe_getfloat(cp: configparser.ConfigParser, section: str, option: str, fallback: float) -> float:
    try:
        val = cp.getfloat(section, option, fallback=fallback)
        return val if math.isfinite(val) else fallback
    except (ValueError, TypeError):
        return fallback


class PortalAIConfig:
    """Manages portal_ai.ini with automatic .bak backup and delimiter-safe prompt storage."""

    def __init__(self, ini_path: Optional[str] = None) -> None:
        self.ini_path = ini_path or get_default_ini_path()
        self.bak_path = self.ini_path + ".bak"
        self._last_saved_content: Optional[str] = None
        self._has_saved_source: bool = False
        self._loaded_mtime: float = 0.0
        self._baseline_saved_prompts: Dict[str, str] = {}
        self._baseline_recent_folders: List[str] = []
        self._baseline_total_spend_usd: float = 0.0

        # [API]
        self.provider: str = PROVIDER_GEMINI
        self.gemini_api_key: str = ""
        self.runninghub_api_key: str = ""
        self.model: str = DEFAULT_MODEL

        # [Settings]
        self.source: str = "V-Ray"
        self.channel: str = "Beauty (tone mapped)"
        self.background: bool = False
        self.photorealism: bool = True
        self.raw_prompt: bool = False
        self.pad_square: bool = False
        self.resolution: str = "2K"
        self.thinking_level: str = "medium"
        self.background_mode: str = "auto"
        self.base_name: str = "project"
        self.last_prompt: str = ""
        self.last_prompt_name: str = ""
        self.save_size_mode: str = "original"
        self.output_folder: str = get_default_output_folder()
        self.window_geometry: str = ""
        self.api_section_expanded: bool = True
        self.refs_section_expanded: bool = False
        self.presets_seeded: bool = False
        self.presets_version: int = 0
        self.variations: int = 1
        self.total_spend_usd: float = 0.0
        self.contour_strength: float = 0.72
        self.contour_threshold: float = 8.0
        self.contour_contrast: float = 26.0
        self.contour_thickness: int = 1
        self.contour_color: str = "#202026"
        self.contour_keep_splines: bool = False
        self.contour_viewport_ao: bool = False
        self.contour_silhouettes_only: bool = False
        self.auto_grab_on_generate: bool = False
        self.auto_grab_viewport_only: bool = True
        self.camera_switch_auto_grab: bool = True
        self.confirm_discard_layers: bool = True
        self.show_elapsed_timer: bool = True
        self.notify_sound: bool = False
        self.notify_taskbar_flash: bool = True
        self.notify_every_batch_item: bool = False
        self.show_cost_label: bool = True
        self.max_cached_inputs: int = 0
        self.ui_scale: str = "auto"
        self.check_updates_on_startup: bool = True
        self.skipped_update_version: str = ""
        self.last_update_check_ts: float = 0.0
        self.edit_protect_outside: bool = True

        # [RecentFolders]
        self.recent_folders: List[str] = []

        # [SavedPrompts]
        self.saved_prompts: Dict[str, str] = {}

        self.load()
        if not self.presets_seeded or self.presets_version < PRESETS_VERSION:
            self.restore_default_presets(overwrite=False)

    def load(self) -> None:
        """Load configuration from portal_ai.ini (or .bak if primary is corrupt or empty)."""
        candidates = []
        if os.path.isfile(self.ini_path):
            candidates.append(self.ini_path)
        if os.path.isfile(self.bak_path):
            candidates.append(self.bak_path)
        if not candidates:
            return

        cp = None
        loaded_path = ""
        for path in candidates:
            parser = configparser.ConfigParser(interpolation=None)
            parser.optionxform = str
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    parser.read_file(fh)
                if parser.sections():
                    cp = parser
                    loaded_path = path
                    break
            except Exception:
                continue
        if cp is None:
            return

        if cp.has_section("API"):
            self.gemini_api_key = _unprotect_secret(
                cp.get("API", "gemini_api_key", fallback="")
            )
            self.runninghub_api_key = _unprotect_secret(
                cp.get("API", "runninghub_api_key", fallback="")
            )
            model = cp.get("API", "model", fallback=DEFAULT_MODEL)
            valid_ids = {m[0] for m in SUPPORTED_MODELS}
            self.model = model if model in valid_ids else DEFAULT_MODEL
            raw_prov = cp.get("API", "provider", fallback="").strip().lower()
            valid_provs = {p[0] for p in SUPPORTED_PROVIDERS}
            if raw_prov in valid_provs:
                self.provider = raw_prov
            else:
                self.provider = provider_for_model(self.model)

        if cp.has_section("Settings"):
            self._has_saved_source = cp.has_option("Settings", "source")
            self.source = cp.get("Settings", "source", fallback="V-Ray")
            self.channel = cp.get("Settings", "channel", fallback="Beauty (tone mapped)")
            self.background = _safe_getbool(cp, "Settings", "background", False)
            self.photorealism = _safe_getbool(cp, "Settings", "photorealism", True)
            self.raw_prompt = _safe_getbool(cp, "Settings", "raw_prompt", False)
            self.pad_square = _safe_getbool(cp, "Settings", "pad_square", False)
            res = cp.get("Settings", "resolution", fallback="2K")
            self.resolution = res if res in ("1K", "2K", "4K", "8K") else "2K"
            tl = cp.get("Settings", "thinking_level", fallback="medium").strip().lower()
            self.thinking_level = tl if tl in ("minimal", "medium", "high") else "medium"
            bg = cp.get("Settings", "background_mode", fallback="auto").strip().lower()
            self.background_mode = bg if bg in ("auto", "opaque", "transparent") else "auto"
            self.base_name = sanitize_base_name(
                cp.get("Settings", "base_name", fallback="project")
            )
            self.last_prompt = self._decode_text(
                cp.get("Settings", "last_prompt", fallback="")
            )
            self.last_prompt_name = cp.get("Settings", "last_prompt_name", fallback="")
            mode = cp.get("Settings", "save_size_mode", fallback="original")
            self.save_size_mode = mode if mode in ("original", "render_size") else "original"
            folder = cp.get("Settings", "output_folder", fallback="").strip()
            self.output_folder = folder if folder else get_default_output_folder()
            self.window_geometry = cp.get("Settings", "window_geometry", fallback="")
            self.api_section_expanded = _safe_getbool(
                cp, "Settings", "api_section_expanded", not bool(self.gemini_api_key)
            )
            self.refs_section_expanded = _safe_getbool(
                cp, "Settings", "refs_section_expanded", False
            )
            self.presets_seeded = _safe_getbool(cp, "Settings", "presets_seeded", False)
            default_pv = 1 if self.presets_seeded else 0
            self.presets_version = _safe_getint(cp, "Settings", "presets_version", default_pv)
            var_val = _safe_getint(cp, "Settings", "variations", 1)
            self.variations = var_val if var_val in (1, 2, 4) else 1
            self.total_spend_usd = max(
                0.0, _safe_getfloat(cp, "Settings", "total_spend_usd", 0.0)
            )
            self.contour_strength = max(
                0.0, min(1.0, _safe_getfloat(cp, "Settings", "contour_strength", 0.72))
            )
            self.contour_threshold = max(
                1.0, min(40.0, _safe_getfloat(cp, "Settings", "contour_threshold", 8.0))
            )
            self.contour_contrast = max(
                5.0, min(60.0, _safe_getfloat(cp, "Settings", "contour_contrast", 26.0))
            )
            thick_val = _safe_getint(cp, "Settings", "contour_thickness", 1)
            self.contour_thickness = max(1, min(10, thick_val))
            raw_col = cp.get("Settings", "contour_color", fallback="#202026").strip()
            self.contour_color = (
                raw_col.upper() if re.fullmatch(r"#[0-9A-Fa-f]{6}", raw_col) else "#202026"
            )
            self.contour_keep_splines = _safe_getbool(
                cp, "Settings", "contour_keep_splines", False
            )
            self.contour_viewport_ao = _safe_getbool(
                cp, "Settings", "contour_viewport_ao", False
            )
            self.contour_silhouettes_only = _safe_getbool(
                cp, "Settings", "contour_silhouettes_only", False
            )
            self.auto_grab_on_generate = _safe_getbool(
                cp, "Settings", "auto_grab_on_generate", False
            )
            self.auto_grab_viewport_only = _safe_getbool(
                cp, "Settings", "auto_grab_viewport_only", True
            )
            self.camera_switch_auto_grab = _safe_getbool(
                cp, "Settings", "camera_switch_auto_grab", True
            )
            self.confirm_discard_layers = _safe_getbool(
                cp, "Settings", "confirm_discard_layers", True
            )
            self.show_elapsed_timer = _safe_getbool(
                cp, "Settings", "show_elapsed_timer", True
            )
            self.notify_sound = _safe_getbool(
                cp, "Settings", "notify_sound", False
            )
            self.notify_taskbar_flash = _safe_getbool(
                cp, "Settings", "notify_taskbar_flash", True
            )
            self.notify_every_batch_item = _safe_getbool(
                cp, "Settings", "notify_every_batch_item", False
            )
            self.show_cost_label = _safe_getbool(
                cp, "Settings", "show_cost_label", True
            )
            mci = _safe_getint(cp, "Settings", "max_cached_inputs", 0)
            self.max_cached_inputs = mci if mci in (0, 30, 100, 250) else max(0, mci)
            raw_scale = cp.get("Settings", "ui_scale", fallback="auto").strip().lower()
            self.ui_scale = (
                raw_scale
                if raw_scale in ("auto", "0.5", "0.75", "1.0", "1.25", "1.5", "1.75", "2.0")
                else "auto"
            )
            self.check_updates_on_startup = _safe_getbool(
                cp, "Settings", "check_updates_on_startup", True
            )
            self.skipped_update_version = cp.get(
                "Settings", "skipped_update_version", fallback=""
            ).strip()
            self.last_update_check_ts = max(
                0.0, _safe_getfloat(cp, "Settings", "last_update_check_ts", 0.0)
            )
            self.edit_protect_outside = _safe_getbool(
                cp, "Settings", "edit_protect_outside", True
            )

        if cp.has_section("RecentFolders"):
            folders = []
            for _, val in cp.items("RecentFolders"):
                val = val.strip()
                if val and val not in folders:
                    folders.append(val)
            self.recent_folders = folders[:MAX_RECENT_FOLDERS]

        if cp.has_section("SavedPrompts"):
            if cp.has_option("SavedPrompts", "__prompts_json__"):
                try:
                    pairs = json.loads(cp.get("SavedPrompts", "__prompts_json__"))
                    if isinstance(pairs, list):
                        parsed_prompts: Dict[str, str] = {}
                        for entry in pairs:
                            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                                k = str(entry[0])
                                if k.strip():
                                    parsed_prompts[k] = str(entry[1])
                        self.saved_prompts = parsed_prompts
                except Exception:
                    self.saved_prompts = {}
            else:
                prompts: Dict[str, str] = {}
                for name, raw_val in cp.items("SavedPrompts"):
                    prompts[name] = self._decode_text(raw_val)
                self.saved_prompts = prompts

        self._last_saved_content = self._serialize()
        self._baseline_saved_prompts = dict(self.saved_prompts)
        self._baseline_recent_folders = list(self.recent_folders)
        self._baseline_total_spend_usd = float(self.total_spend_usd)
        try:
            self._loaded_mtime = os.path.getmtime(loaded_path) if loaded_path else 0.0
        except OSError:
            self._loaded_mtime = 0.0

    def _serialize(self) -> str:
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str

        cp["API"] = {
            "provider": self.provider,
            "gemini_api_key": _protect_secret(self.gemini_api_key),
            "runninghub_api_key": _protect_secret(self.runninghub_api_key),
            "model": self.model,
        }

        cp["Settings"] = {
            "source": self.source,
            "channel": self.channel,
            "background": "true" if self.background else "false",
            "photorealism": "true" if self.photorealism else "false",
            "raw_prompt": "true" if self.raw_prompt else "false",
            "pad_square": "true" if self.pad_square else "false",
            "resolution": self.resolution,
            "thinking_level": self.thinking_level,
            "background_mode": self.background_mode,
            "base_name": sanitize_base_name(self.base_name),
            "last_prompt": json.dumps(self.last_prompt),
            "last_prompt_name": self.last_prompt_name,
            "save_size_mode": self.save_size_mode,
            "output_folder": self.output_folder or get_default_output_folder(),
            "window_geometry": self.window_geometry,
            "api_section_expanded": "true" if self.api_section_expanded else "false",
            "refs_section_expanded": "true" if self.refs_section_expanded else "false",
            "presets_seeded": "true" if self.presets_seeded else "false",
            "presets_version": str(self.presets_version),
            "variations": str(self.variations),
            "total_spend_usd": f"{self.total_spend_usd:.4f}",
            "contour_strength": f"{self.contour_strength:.2f}",
            "contour_threshold": f"{self.contour_threshold:.1f}",
            "contour_contrast": f"{self.contour_contrast:.1f}",
            "contour_thickness": str(self.contour_thickness),
            "contour_color": self.contour_color,
            "contour_keep_splines": "true" if self.contour_keep_splines else "false",
            "contour_viewport_ao": "true" if self.contour_viewport_ao else "false",
            "contour_silhouettes_only": "true" if self.contour_silhouettes_only else "false",
            "auto_grab_on_generate": "true" if self.auto_grab_on_generate else "false",
            "auto_grab_viewport_only": "true" if self.auto_grab_viewport_only else "false",
            "camera_switch_auto_grab": "true" if self.camera_switch_auto_grab else "false",
            "confirm_discard_layers": "true" if self.confirm_discard_layers else "false",
            "show_elapsed_timer": "true" if self.show_elapsed_timer else "false",
            "notify_sound": "true" if self.notify_sound else "false",
            "notify_taskbar_flash": "true" if self.notify_taskbar_flash else "false",
            "notify_every_batch_item": "true" if self.notify_every_batch_item else "false",
            "show_cost_label": "true" if self.show_cost_label else "false",
            "max_cached_inputs": str(max(0, int(self.max_cached_inputs))),
            "ui_scale": str(self.ui_scale or "auto"),
            "check_updates_on_startup": "true" if self.check_updates_on_startup else "false",
            "skipped_update_version": str(self.skipped_update_version or ""),
            "last_update_check_ts": f"{float(self.last_update_check_ts or 0.0):.0f}",
            "edit_protect_outside": "true" if self.edit_protect_outside else "false",
        }

        cp["RecentFolders"] = {
            f"folder_{i}": folder for i, folder in enumerate(self.recent_folders[:MAX_RECENT_FOLDERS])
        }

        cp["SavedPrompts"] = {
            "__prompts_json__": json.dumps(
                list(self.saved_prompts.items()), ensure_ascii=False
            )
        }

        buf = io.StringIO()
        cp.write(buf)
        return buf.getvalue()

    def _merge_external_changes_before_save(self) -> None:
        """Preserve presets, recent folders, and spend saved by another open 3ds Max instance."""
        if not os.path.isfile(self.ini_path):
            return
        try:
            disk_mtime = os.path.getmtime(self.ini_path)
        except OSError:
            return
        if self._loaded_mtime > 0.0 and disk_mtime <= self._loaded_mtime + 1e-6:
            return

        disk_cp = configparser.ConfigParser(interpolation=None)
        disk_cp.optionxform = str
        try:
            with open(self.ini_path, "r", encoding="utf-8") as fh:
                disk_cp.read_file(fh)
        except Exception:
            return

        # 3-way merge SavedPrompts so concurrent Max instances never wipe each other's presets
        if disk_cp.has_section("SavedPrompts"):
            disk_prompts: Dict[str, str] = {}
            if disk_cp.has_option("SavedPrompts", "__prompts_json__"):
                try:
                    pairs = json.loads(disk_cp.get("SavedPrompts", "__prompts_json__"))
                    if isinstance(pairs, list):
                        for entry in pairs:
                            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                                k = str(entry[0])
                                if k.strip():
                                    disk_prompts[k] = str(entry[1])
                except Exception:
                    disk_prompts = {}
            else:
                for name, raw_val in disk_cp.items("SavedPrompts"):
                    disk_prompts[name] = self._decode_text(raw_val)

            merged_prompts = dict(disk_prompts)
            for old_k in self._baseline_saved_prompts:
                if old_k not in self.saved_prompts:
                    merged_prompts.pop(old_k, None)
            for k, v in self.saved_prompts.items():
                if k not in self._baseline_saved_prompts or self._baseline_saved_prompts[k] != v:
                    merged_prompts[k] = v
            self.saved_prompts = merged_prompts

        # Merge RecentFolders keeping local recents first
        if disk_cp.has_section("RecentFolders"):
            disk_folders = [
                val.strip()
                for _, val in disk_cp.items("RecentFolders")
                if val and val.strip()
            ]
            merged_folders = list(self.recent_folders)
            seen_norm = {os.path.normcase(f) for f in merged_folders}
            for df in disk_folders:
                nk = os.path.normcase(df)
                if nk not in seen_norm:
                    seen_norm.add(nk)
                    merged_folders.append(df)
            self.recent_folders = merged_folders[:MAX_RECENT_FOLDERS]

        # Merge total spend monotonically across instances
        if disk_cp.has_section("Settings"):
            disk_spend = max(0.0, _safe_getfloat(disk_cp, "Settings", "total_spend_usd", 0.0))
            local_delta = max(0.0, float(self.total_spend_usd) - float(self._baseline_total_spend_usd))
            if disk_spend > self._baseline_total_spend_usd:
                self.total_spend_usd = round(disk_spend + local_delta, 4)

    def save(self, force: bool = False) -> None:
        """Atomically save configuration and maintain a .bak backup (never retaining removed keys)."""
        self._merge_external_changes_before_save()
        content = self._serialize()
        if not force and content == self._last_saved_content and os.path.isfile(self.ini_path):
            return

        parent = os.path.dirname(os.path.abspath(self.ini_path))
        os.makedirs(parent, exist_ok=True)

        tmp_path = f"{self.ini_path}.{os.getpid()}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                fh.write(content)

            if not self.gemini_api_key.strip() and not self.runninghub_api_key.strip():
                # Never leave a removed API key behind in .bak
                if os.path.isfile(self.bak_path):
                    try:
                        os.remove(self.bak_path)
                    except OSError:
                        pass
            elif os.path.isfile(self.ini_path) and os.path.getsize(self.ini_path) > 0:
                try:
                    shutil.copy2(self.ini_path, self.bak_path)
                except OSError:
                    pass

            os.replace(tmp_path, self.ini_path)
            self._last_saved_content = content
            self._baseline_saved_prompts = dict(self.saved_prompts)
            self._baseline_recent_folders = list(self.recent_folders)
            self._baseline_total_spend_usd = float(self.total_spend_usd)
            try:
                self._loaded_mtime = os.path.getmtime(self.ini_path)
            except OSError:
                self._loaded_mtime = 0.0
        except Exception:
            if os.path.isfile(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    @staticmethod
    def _decode_text(raw_val: str) -> str:
        if not raw_val:
            return ""
        try:
            decoded = json.loads(raw_val)
            if isinstance(decoded, str):
                return decoded
        except Exception:
            pass
        return raw_val

    def add_recent_folder(self, folder: str) -> None:
        clean = (folder or "").strip()
        if not clean:
            return
        norm = os.path.normpath(clean)
        updated = [norm] + [
            f for f in self.recent_folders if os.path.normcase(f) != os.path.normcase(norm)
        ]
        self.recent_folders = updated[:MAX_RECENT_FOLDERS]
        self.output_folder = norm

    def get_recent_folders(self) -> List[str]:
        folders = list(self.recent_folders)
        if self.output_folder and all(
            os.path.normcase(f) != os.path.normcase(self.output_folder) for f in folders
        ):
            folders.insert(0, self.output_folder)
        return folders[:MAX_RECENT_FOLDERS]

    def get_prompt_names(self) -> List[str]:
        return list(self.saved_prompts.keys())

    def get_prompt(self, name: str) -> Optional[str]:
        return self.saved_prompts.get(name)

    def new_prompt(self, name: str, text: str, save: bool = True) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Prompt name cannot be empty.")
        if clean_name in self.saved_prompts:
            raise ValueError(f"A saved prompt named '{clean_name}' already exists.")
        self.saved_prompts[clean_name] = text
        if save:
            self.save()

    def update_prompt(self, name: str, text: str, save: bool = True) -> None:
        clean_name = name.strip()
        if clean_name not in self.saved_prompts:
            raise KeyError(f"Saved prompt '{clean_name}' does not exist.")
        self.saved_prompts[clean_name] = text
        if save:
            self.save()

    def delete_prompt(self, name: str, save: bool = True) -> None:
        clean_name = name.strip()
        if clean_name in self.saved_prompts:
            del self.saved_prompts[clean_name]
            if save:
                self.save()

    def replace_prompts(self, ordered_prompts: Dict[str, str], save: bool = True) -> None:
        """Replace saved_prompts preserving exact insertion order."""
        self.saved_prompts = dict(ordered_prompts)
        self.presets_seeded = True
        self.presets_version = PRESETS_VERSION
        if save:
            self.save()

    def restore_default_presets(self, overwrite: bool = False, save: bool = True) -> int:
        """Seed built-in ArchViz presets into saved_prompts without overwriting custom ones."""
        count = 0
        for name, text in DEFAULT_ARCHVIZ_PRESETS.items():
            if overwrite or name not in self.saved_prompts:
                self.saved_prompts[name] = text
                count += 1
        self.presets_seeded = True
        self.presets_version = PRESETS_VERSION
        if save:
            self.save()
        return count
