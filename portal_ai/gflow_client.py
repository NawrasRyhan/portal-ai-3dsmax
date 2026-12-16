"""Google Flow (`gflow` CLI) backend for Nano Banana 3, 2.1, Pro, and 2 Lite."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    GFLOW_NANO_BANANA_21_MODEL,
    GFLOW_NANO_BANANA_2_LITE_MODEL,
    GFLOW_NANO_BANANA_3_MODEL,
    GFLOW_NANO_BANANA_PRO_MODEL,
)

GFLOW_SUPPORTED_RATIOS = ["1:1", "16:9", "9:16", "4:3", "3:4"]

GFLOW_MODEL_META: Dict[str, Tuple[str, int]] = {
    GFLOW_NANO_BANANA_3_MODEL: ("nano3", 14),
    GFLOW_NANO_BANANA_21_MODEL: ("nano2", 10),
    GFLOW_NANO_BANANA_PRO_MODEL: ("nano-pro", 10),
    GFLOW_NANO_BANANA_2_LITE_MODEL: ("nano2-lite", 3),
}

_GFLOW_TIMEOUT_SEC = 240.0
_MAX_IMAGE_BYTES = 180 * 1024 * 1024


class GFlowError(RuntimeError):
    """Raised when `gflow` CLI is missing, fails, or returns invalid output."""


def find_gflow_executable() -> Optional[str]:
    """Locate the `gflow` (`gflow-cli`) executable on PATH or standard uv tool locations."""
    for name in ("gflow", "gflow.exe", "gflow-cli", "gflow-cli.exe"):
        found = shutil.which(name)
        if found and os.path.isfile(found):
            return os.path.abspath(found)

    home = os.path.expanduser("~")
    candidates: List[str] = []
    if home:
        candidates.extend(
            [
                os.path.join(home, ".local", "bin", "gflow.exe"),
                os.path.join(home, ".local", "bin", "gflow"),
                os.path.join(home, ".local", "bin", "gflow-cli.exe"),
            ]
        )
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(os.path.join(local_app, "uv", "tools", "gflow-cli", "Scripts", "gflow.exe"))

    for cand in candidates:
        if cand and os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


def select_gflow_aspect_ratio(width: int, height: int) -> str:
    """Pick the closest aspect ratio supported by `gflow` (1:1, 16:9, 9:16, 4:3, 3:4)."""
    if width <= 0 or height <= 0:
        return "1:1"
    target = width / float(height)
    best_ratio = "1:1"
    best_err = float("inf")
    for ratio_str in GFLOW_SUPPORTED_RATIOS:
        rw, rh = ratio_str.split(":")
        r_val = float(rw) / float(rh)
        err = abs(math.log(target / r_val))
        if err < best_err:
            best_err = err
            best_ratio = ratio_str
    return best_ratio


def _ext_for_mime(mime_type: str) -> str:
    m = (mime_type or "").strip().lower()
    if "jpeg" in m or "jpg" in m:
        return ".jpg"
    if "webp" in m:
        return ".webp"
    return ".png"


def _detect_image_ext(data: bytes, fallback: str = ".jpg") -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return fallback


def _parse_gflow_json(stdout_text: str) -> Optional[Dict[str, Any]]:
    """Extract the JSON object emitted by `gflow ... --json` from stdout."""
    text = (stdout_text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    # Fallback: scan lines from bottom up for the JSON payload line
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
    return None


def build_gflow_command(
    *,
    gflow_exe: str,
    model: str,
    prompt_text: str,
    ref_paths: List[str],
    aspect_ratio: str,
    out_file: str,
    thinking_level: Optional[str] = None,
) -> List[str]:
    """Construct the `gflow image i2i` CLI command list."""
    alias, max_refs = GFLOW_MODEL_META.get(model, ("nano2", 10))
    cmd: List[str] = [
        gflow_exe,
        "image",
        "i2i",
        prompt_text,
        "--model",
        alias,
        "--aspect",
        aspect_ratio or "1:1",
        "--out-file",
        out_file,
        "--json",
    ]
    for rp in ref_paths[:max_refs]:
        if rp:
            cmd.extend(["--ref", rp])
    if alias == "nano3" and thinking_level:
        tl = thinking_level.strip().lower()
        if tl == "minimal":
            tl = "low"
        if tl in ("low", "medium", "high"):
            cmd.extend(["--thinking-level", tl])
    return cmd


def generate_via_gflow(
    *,
    model: str,
    image_png_bytes: bytes,
    image_mime_type: str,
    prompt_text: str,
    width: int,
    height: int,
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    geo_ref_png_bytes: Optional[bytes] = None,
    geo_ref_mime_type: str = "image/png",
    markup_png_bytes: Optional[bytes] = None,
    thinking_level: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
    proc_holder: Optional[List[Optional[subprocess.Popen]]] = None,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """Run `gflow image i2i --json` and return (image_bytes, ext, meta)."""
    gflow_exe = find_gflow_executable()
    if not gflow_exe:
        raise GFlowError(
            "Google Flow CLI (`gflow`) not found on PATH. Install with `uv tool install gflow-cli` and run `gflow auth login`."
        )
    if cancel_event is not None and cancel_event.is_set():
        raise GFlowError("Cancelled")

    aspect = select_gflow_aspect_ratio(width, height)
    _, max_refs = GFLOW_MODEL_META.get(model, ("nano2", 10))

    with tempfile.TemporaryDirectory(prefix="portal_gflow_") as tmp_dir:
        ref_paths: List[str] = []

        in_path = os.path.join(tmp_dir, f"input{_ext_for_mime(image_mime_type)}")
        with open(in_path, "wb") as fh:
            fh.write(image_png_bytes)
        ref_paths.append(in_path)

        if markup_png_bytes and len(ref_paths) < max_refs:
            mk_path = os.path.join(tmp_dir, "markup.png")
            with open(mk_path, "wb") as fh:
                fh.write(markup_png_bytes)
            ref_paths.append(mk_path)

        if geo_ref_png_bytes and len(ref_paths) < max_refs:
            geo_path = os.path.join(tmp_dir, f"georef{_ext_for_mime(geo_ref_mime_type)}")
            with open(geo_path, "wb") as fh:
                fh.write(geo_ref_png_bytes)
            ref_paths.append(geo_path)

        if reference_images:
            for idx, (rb, rm) in enumerate(reference_images):
                if len(ref_paths) >= max_refs:
                    break
                if not rb:
                    continue
                rp = os.path.join(tmp_dir, f"ref_{idx}{_ext_for_mime(rm)}")
                with open(rp, "wb") as fh:
                    fh.write(rb)
                ref_paths.append(rp)

        out_file = os.path.join(tmp_dir, "gflow_out.jpg")
        cmd = build_gflow_command(
            gflow_exe=gflow_exe,
            model=model,
            prompt_text=prompt_text,
            ref_paths=ref_paths,
            aspect_ratio=aspect,
            out_file=out_file,
            thinking_level=thinking_level,
        )

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform.startswith("win") else 0
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
        except OSError as exc:
            raise GFlowError(f"Failed to launch gflow: {exc}") from exc

        if proc_holder is not None:
            proc_holder[0] = proc

        deadline = time.monotonic() + _GFLOW_TIMEOUT_SEC
        stdout_str = ""
        stderr_str = ""
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    raise GFlowError("Cancelled")

                if time.monotonic() > deadline:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    raise GFlowError(f"gflow timed out after {int(_GFLOW_TIMEOUT_SEC)}s.")

                try:
                    stdout_str, stderr_str = proc.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc_holder is not None:
                proc_holder[0] = None

        # Per gflow brief: judge success by JSON status=="ok" + local_path on disk, NOT exit code
        parsed = _parse_gflow_json(stdout_str)
        img_path = ""
        media_id = ""
        project_id = str((parsed or {}).get("project_id") or "").strip()
        if parsed and str(parsed.get("status", "")).strip().lower() == "ok":
            imgs = parsed.get("images") or []
            if isinstance(imgs, list):
                for item in imgs:
                    if isinstance(item, dict):
                        if not media_id:
                            media_id = str(item.get("media_name") or item.get("media_id") or "").strip()
                        lp = str(item.get("local_path") or "").strip()
                        if lp and os.path.isfile(lp):
                            img_path = lp
                            break
        if not img_path and os.path.isfile(out_file) and os.path.getsize(out_file) > 0:
            img_path = out_file

        if not img_path:
            err_detail = ""
            if parsed and (parsed.get("error") or parsed.get("message")):
                err_detail = str(parsed.get("error") or parsed.get("message"))
            else:
                err_detail = (stderr_str or stdout_str or f"Exit code {proc.returncode}").strip()[:320]
            raise GFlowError(f"gflow generation failed: {err_detail}")

        try:
            if os.path.getsize(img_path) > _MAX_IMAGE_BYTES:
                raise GFlowError("gflow output image exceeded maximum allowed size.")
            with open(img_path, "rb") as fh:
                out_bytes = fh.read()
        except OSError as exc:
            raise GFlowError(f"Could not read gflow output image: {exc}") from exc

        if not out_bytes:
            raise GFlowError("gflow produced an empty output file.")

        ext = _detect_image_ext(out_bytes, fallback=os.path.splitext(img_path)[1].lower() or ".jpg")
        meta: Dict[str, Any] = {
            "interaction_id": "",
            "provider": "gflow",
            "model": model,
            "resolution": "1K",
            "aspect_ratio": aspect,
            "image_count": 1,
            "all_images": [(out_bytes, ext)],
            "route": (parsed or {}).get("route", ""),
            "visibility": (parsed or {}).get("visibility", ""),
            "gflow_media_id": media_id,
            "gflow_project_id": project_id,
        }
        return out_bytes, ext, meta


def upscale_via_gflow(
    *,
    media_id: str,
    scale: str = "2k",
    project_id: str = "",
    model: str = GFLOW_NANO_BANANA_3_MODEL,
    cancel_event: Optional[threading.Event] = None,
    proc_holder: Optional[List[Optional[subprocess.Popen]]] = None,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """Upscale a Flow-generated image to 2K or 4K via `gflow image upscale`."""
    gflow_exe = find_gflow_executable()
    if not gflow_exe:
        raise GFlowError("Google Flow CLI (`gflow`) not found on PATH.")
    clean_mid = (media_id or "").strip()
    if not clean_mid:
        raise GFlowError("gflow upscale requires a Flow-generated image (missing media_id).")
    sc = (scale or "2k").strip().lower()
    if sc not in ("2k", "4k"):
        sc = "2k"
    if cancel_event is not None and cancel_event.is_set():
        raise GFlowError("Cancelled")

    with tempfile.TemporaryDirectory(prefix="portal_gflow_up_") as tmp_dir:
        cmd: List[str] = [
            gflow_exe,
            "image",
            "upscale",
            clean_mid,
            "--scale",
            sc,
            "--out",
            tmp_dir,
            "--json",
        ]
        if (project_id or "").strip():
            cmd.extend(["--project", project_id.strip()])

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform.startswith("win") else 0
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
        except OSError as exc:
            raise GFlowError(f"Failed to launch gflow upscale: {exc}") from exc

        if proc_holder is not None:
            proc_holder[0] = proc

        deadline = time.monotonic() + _GFLOW_TIMEOUT_SEC
        stdout_str = ""
        stderr_str = ""
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    raise GFlowError("Cancelled")
                if time.monotonic() > deadline:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    raise GFlowError(f"gflow upscale timed out after {int(_GFLOW_TIMEOUT_SEC)}s.")
                try:
                    stdout_str, stderr_str = proc.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc_holder is not None:
                proc_holder[0] = None

        parsed = _parse_gflow_json(stdout_str)
        img_path = ""
        if parsed and str(parsed.get("status", "")).strip().lower() == "ok":
            for key in ("local_path", "output_path", "path"):
                lp = str(parsed.get(key) or "").strip()
                if lp and os.path.isfile(lp):
                    img_path = lp
                    break
            if not img_path:
                imgs = parsed.get("images") or []
                if isinstance(imgs, list):
                    for item in imgs:
                        if isinstance(item, dict):
                            lp = str(item.get("local_path") or "").strip()
                            if lp and os.path.isfile(lp):
                                img_path = lp
                                break
        if not img_path:
            for fname in os.listdir(tmp_dir):
                cand = os.path.join(tmp_dir, fname)
                if os.path.isfile(cand) and os.path.splitext(fname)[1].lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    img_path = cand
                    break

        if not img_path:
            err_detail = ""
            if parsed and (parsed.get("error") or parsed.get("message")):
                err_detail = str(parsed.get("error") or parsed.get("message"))
            else:
                err_detail = (stderr_str or stdout_str or f"Exit code {proc.returncode}").strip()[:320]
            raise GFlowError(f"gflow upscale failed: {err_detail}")

        with open(img_path, "rb") as fh:
            out_bytes = fh.read()
        if not out_bytes:
            raise GFlowError("gflow upscale produced an empty file.")

        ext = _detect_image_ext(out_bytes, fallback=os.path.splitext(img_path)[1].lower() or ".jpg")
        meta: Dict[str, Any] = {
            "interaction_id": "",
            "provider": "gflow",
            "model": model,
            "resolution": sc.upper(),
            "image_count": 1,
            "all_images": [(out_bytes, ext)],
            "gflow_media_id": clean_mid,
            "gflow_project_id": project_id,
        }
        return out_bytes, ext, meta
