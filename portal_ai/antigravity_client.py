"""Headless Antigravity CLI (`agy`) backend for image generation and prompt enhancement."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .gemini_client import (
    _MAX_IMAGE_RESP_BYTES,
    GeminiAPIError,
    GenerationCancelledError,
    MIME_TO_EXT,
    PROMPT_ENHANCE_SYSTEM,
    build_final_prompt,
)

ANTIGRAVITY_CLI_MODEL = "antigravity-cli"
AGY_SUPPORTED_RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9"]
AGY_DEFAULT_ORCHESTRATOR_MODEL = "gemini-4-hydrogen-low"
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")

_PATH_CANDIDATE_RE = re.compile(
    r'(?:[A-Za-z]:[\\/][^\r\n"\'`<>|*?]+?\.(?:png|jpe?g|webp))'
    r'|(?:[/][^\r\n"\'`<>|*?]+?\.(?:png|jpe?g|webp))',
    re.IGNORECASE,
)


def find_agy_executable() -> Optional[str]:
    """Locate the Antigravity CLI (`agy` / `agy.exe`) executable on this machine."""
    for name in ("agy", "agy.exe"):
        found = shutil.which(name)
        if found and os.path.isfile(found):
            return os.path.abspath(found)

    candidates: List[str] = []
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(os.path.join(local_app, "agy", "bin", "agy.exe"))
    home = os.path.expanduser("~")
    if home:
        candidates.append(os.path.join(home, "AppData", "Local", "agy", "bin", "agy.exe"))
        candidates.append(os.path.join(home, ".local", "bin", "agy.exe"))
        candidates.append(os.path.join(home, ".local", "bin", "agy"))

    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    return None


def select_agy_aspect_ratio(width: int, height: int) -> str:
    """Pick the closest aspect ratio supported by Antigravity `image-generator`."""
    if width <= 0 or height <= 0:
        return "1:1"
    target = width / float(height)
    best_ratio = "1:1"
    best_err = float("inf")
    for ratio_str in AGY_SUPPORTED_RATIOS:
        rw, rh = ratio_str.split(":")
        r_val = float(rw) / float(rh)
        err = abs(math.log(target / r_val))
        if err < best_err:
            best_err = err
            best_ratio = ratio_str
    return best_ratio


def _abort_process(
    cancel_event: threading.Event,
    proc_holder: List[Optional[subprocess.Popen]],
) -> None:
    """Signal cancellation and terminate/kill any active `agy` subprocess."""
    cancel_event.set()
    proc = proc_holder[0] if proc_holder else None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _extract_generated_image_path(
    response_text: str,
    conversation_id: str = "",
    staging_dir: str = "",
) -> Optional[str]:
    """Find the generated image path from `agy` text output or its brain folder."""
    staging_norm = os.path.normcase(os.path.abspath(staging_dir)) if staging_dir else ""
    matches: List[str] = []

    for m in _PATH_CANDIDATE_RE.finditer(response_text or ""):
        raw_p = m.group(0).strip().strip("\"'`.,;)")
        if not raw_p:
            continue
        norm_p = os.path.abspath(raw_p)
        if staging_norm and os.path.normcase(norm_p).startswith(staging_norm + os.sep):
            continue
        if os.path.isfile(norm_p):
            matches.append(norm_p)

    if matches:
        return matches[-1]

    if conversation_id:
        brain_dir = os.path.join(
            os.path.expanduser("~"),
            ".gemini",
            "antigravity-cli",
            "brain",
            conversation_id,
        )
        if os.path.isdir(brain_dir):
            candidates: List[Tuple[float, str]] = []
            try:
                for entry in os.listdir(brain_dir):
                    if entry == ".system_generated":
                        continue
                    full = os.path.join(brain_dir, entry)
                    if os.path.isfile(full) and entry.lower().endswith(_IMAGE_EXTS):
                        try:
                            candidates.append((os.path.getmtime(full), full))
                        except OSError:
                            continue
            except OSError:
                pass
            if candidates:
                candidates.sort(key=lambda item: item[0], reverse=True)
                return candidates[0][1]
    return None


def _run_agy_json(
    agy_exe: str,
    prompt_text: str,
    *,
    add_dirs: List[str],
    cwd: str,
    timeout_s: int,
    cancel_event: Optional[threading.Event] = None,
    proc_holder: Optional[List[Optional[subprocess.Popen]]] = None,
    orchestrator_model: Optional[str] = AGY_DEFAULT_ORCHESTRATOR_MODEL,
) -> Dict[str, Any]:
    """Execute `agy -p ... --output-format json` with cancel polling and no permission bypass."""
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelledError("Cancelled before launching Antigravity CLI.")

    cmd: List[str] = [
        agy_exe,
        "-p",
        prompt_text,
        "--output-format",
        "json",
        "--disable-slash-commands",
        "--print-timeout",
        f"{max(10, int(timeout_s))}s",
    ]
    if orchestrator_model:
        cmd.extend(["--model", orchestrator_model])
    for d in add_dirs:
        if d:
            cmd.extend(["--add-dir", d])

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            cwd=cwd or None,
            shell=False,
            creationflags=creationflags,
        )
    except Exception as exc:
        raise GeminiAPIError(f"Failed to launch Antigravity CLI: {exc}") from exc

    if proc_holder is not None:
        proc_holder[0] = proc

    deadline = time.monotonic() + max(15, int(timeout_s)) + 15
    try:
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except Exception:
                        pass
                raise GenerationCancelledError("Cancelled Antigravity CLI request.")
            if time.monotonic() > deadline:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
                raise GeminiAPIError(
                    f"Antigravity CLI timed out after {timeout_s}s."
                )
            time.sleep(0.1)

        stdout_b, stderr_b = proc.communicate()
    finally:
        if proc_holder is not None:
            proc_holder[0] = None

    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelledError("Cancelled Antigravity CLI request.")

    stdout_txt = (stdout_b or b"").decode("utf-8", errors="replace").strip()
    stderr_txt = (stderr_b or b"").decode("utf-8", errors="replace").strip()

    parsed: Optional[Dict[str, Any]] = None
    if stdout_txt:
        try:
            obj = json.loads(stdout_txt)
            if isinstance(obj, dict):
                parsed = obj
        except Exception:
            for line in reversed(stdout_txt.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict):
                            parsed = obj
                            break
                    except Exception:
                        continue

    err_msg = ""
    status = ""
    if parsed is not None:
        status = str(parsed.get("status", "")).upper()
        err_msg = str(parsed.get("error", "") or "").strip()
    if not err_msg and stderr_txt:
        err_msg = stderr_txt

    if (
        orchestrator_model
        and "invalid model selection" in err_msg.lower()
    ):
        return _run_agy_json(
            agy_exe,
            prompt_text,
            add_dirs=add_dirs,
            cwd=cwd,
            timeout_s=timeout_s,
            cancel_event=cancel_event,
            proc_holder=proc_holder,
            orchestrator_model=None,
        )

    if status != "SUCCESS" or (parsed is None and proc.returncode != 0):
        low = err_msg.lower()
        if "authentication required" in low or "sign in" in low or "login" in low:
            raise GeminiAPIError(
                "Antigravity CLI is not signed in. Open a terminal, run `agy` once to sign in "
                "with your Google Pro account, then try again."
            )
        detail = err_msg or stdout_txt[:300] or f"exit code {proc.returncode}"
        raise GeminiAPIError(f"Antigravity CLI failed: {detail[:400]}")

    return parsed or {}


def _mime_ext(mime_type: str) -> str:
    return MIME_TO_EXT.get((mime_type or "").lower().strip(), ".png")


def generate_image_via_agy_sync(
    *,
    image_png_bytes: bytes,
    user_prompt: str,
    photorealism: bool,
    width: int,
    height: int,
    image_mime_type: str = "image/png",
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    mask_png_bytes: Optional[bytes] = None,
    geo_ref_png_bytes: Optional[bytes] = None,
    geo_ref_mime_type: str = "image/png",
    upscale_mode: bool = False,
    raw_prompt: bool = False,
    square_padded: bool = False,
    padded_ratio: str = "",
    cancel_event: Optional[threading.Event] = None,
    proc_holder: Optional[List[Optional[subprocess.Popen]]] = None,
    timeout: int = 240,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """Generate or edit an image using headless Antigravity CLI (`image-generator` subagent)."""
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelledError("Cancelled before starting Antigravity CLI.")

    agy_exe = find_agy_executable()
    if not agy_exe:
        raise GeminiAPIError(
            "Antigravity CLI ('agy') was not found. Install Antigravity CLI and run 'agy' "
            "once to sign in, or switch to a Gemini API Key model."
        )

    final_prompt = build_final_prompt(
        user_prompt, photorealism, upscale_mode=upscale_mode, raw_prompt=raw_prompt
    )
    aspect_ratio = select_agy_aspect_ratio(width, height)

    with tempfile.TemporaryDirectory(prefix="portal_ai_agy_") as stage_dir:
        staged_paths: List[str] = []

        in_path = os.path.join(stage_dir, f"input{_mime_ext(image_mime_type)}")
        with open(in_path, "wb") as fh:
            fh.write(image_png_bytes)
        staged_paths.append(in_path)

        mask_path: Optional[str] = None
        if mask_png_bytes is not None:
            mask_path = os.path.join(stage_dir, "mask.png")
            with open(mask_path, "wb") as fh:
                fh.write(mask_png_bytes)
            staged_paths.append(mask_path)

        geo_path: Optional[str] = None
        if geo_ref_png_bytes is not None:
            geo_path = os.path.join(stage_dir, f"geo_ref{_mime_ext(geo_ref_mime_type)}")
            with open(geo_path, "wb") as fh:
                fh.write(geo_ref_png_bytes)
            staged_paths.append(geo_path)

        ref_paths: List[str] = []
        if reference_images:
            for idx, (ref_bytes, ref_mime) in enumerate(reference_images, start=1):
                if not ref_bytes:
                    continue
                rp = os.path.join(stage_dir, f"ref_{idx}{_mime_ext(ref_mime)}")
                with open(rp, "wb") as fh:
                    fh.write(ref_bytes)
                ref_paths.append(rp)
                staged_paths.append(rp)

        extra_notes: List[str] = []
        if mask_path:
            extra_notes.append(
                f"- `{mask_path}` is a black-and-white inpainting mask: ONLY modify areas inside the white "
                "region and keep black regions, perspective, lighting, and edges untouched."
            )
        if geo_path:
            extra_notes.append(
                f"- `{geo_path}` is the exact geometric and perspective anchor."
            )
        if ref_paths:
            extra_notes.append(
                f"- {', '.join(f'`{p}`' for p in ref_paths)} are style/mood/material reference image(s)."
            )
        if square_padded:
            r_lbl = (padded_ratio or aspect_ratio or "1:1").strip()
            frame_desc = "1:1 square" if r_lbl == "1:1" else f"{r_lbl} frame"
            extra_notes.append(
                f"- The input image is centered inside a {frame_desc} with solid pure black padding bars. "
                "Keep those solid pure black bars completely black and straight at their exact borders; "
                "only edit inside the central image area with zero zoom or offset."
            )

        notes_block = ("\n" + "\n".join(extra_notes)) if extra_notes else ""
        paths_list = ", ".join(f'"{p}"' for p in staged_paths)
        brief = (
            f"Use the `image-generator` subagent ONCE to edit `{in_path}`.\n"
            f"Instruct `image-generator` to call `generate_image` with:\n"
            f"- ImagePaths: [{paths_list}]\n"
            f"- AspectRatio: \"{aspect_ratio}\"\n"
            f"- Prompt: {final_prompt}{notes_block}\n\n"
            "Do NOT run extra passes or retry different aspect ratios. "
            "Reply ONLY with the exact saved output image file path."
        )

        resp = _run_agy_json(
            agy_exe,
            brief,
            add_dirs=[stage_dir],
            cwd=stage_dir,
            timeout_s=timeout,
            cancel_event=cancel_event,
            proc_holder=proc_holder,
        )

        conv_id = str(resp.get("conversation_id", "") or "")
        resp_text = str(resp.get("response", "") or "")
        out_path = _extract_generated_image_path(
            resp_text, conversation_id=conv_id, staging_dir=stage_dir
        )
        if not out_path or not os.path.isfile(out_path):
            raise GeminiAPIError(
                "Antigravity CLI finished without returning a readable output image path."
            )

        size = os.path.getsize(out_path)
        if size <= 0:
            raise GeminiAPIError("Antigravity CLI produced an empty image file.")
        if size > _MAX_IMAGE_RESP_BYTES:
            raise GeminiAPIError("Antigravity CLI output image exceeded maximum allowed size.")

        with open(out_path, "rb") as fh:
            img_bytes = fh.read()

        ext = os.path.splitext(out_path)[1].lower()
        if ext == ".jpeg":
            ext = ".jpg"
        if ext not in (".png", ".jpg", ".webp"):
            ext = ".png"

    meta = {
        "interaction_id": "",
        "model": ANTIGRAVITY_CLI_MODEL,
        "aspect_ratio": aspect_ratio,
        "resolution": "1K",
        "usage": resp.get("usage", {}),
        "conversation_id": conv_id,
    }
    return img_bytes, ext, meta


def enhance_prompt_via_agy_sync(
    *,
    user_prompt: str,
    preview_image_bytes: Optional[bytes] = None,
    preview_mime_type: str = "image/jpeg",
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    has_mask: bool = False,
    cancel_event: Optional[threading.Event] = None,
    proc_holder: Optional[List[Optional[subprocess.Popen]]] = None,
    timeout: int = 60,
) -> str:
    """Enhance a user prompt using headless Antigravity CLI without a Gemini API key."""
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelledError("Cancelled before starting prompt enhancement.")

    clean = (user_prompt or "").strip()
    refs = reference_images or []
    if not clean and not preview_image_bytes and not refs:
        raise ValueError("Write a short prompt (or grab/attach an image) before clicking Enhance.")

    agy_exe = find_agy_executable()
    if not agy_exe:
        raise GeminiAPIError(
            "Antigravity CLI ('agy') was not found. Install Antigravity CLI and run 'agy' "
            "once to sign in, or switch to a Gemini API Key model."
        )

    mode_note = (
        "The user has painted a localized mask on the image. Write an inpainting prompt that "
        "modifies ONLY the masked region and blends seamlessly with surrounding materials, "
        "perspective, shadows, and lighting."
        if has_mask
        else "Write a full-frame architectural render enhancement prompt that keeps the scene's "
        "geometry and perspective intact."
    )

    with tempfile.TemporaryDirectory(prefix="portal_ai_agy_enh_") as stage_dir:
        inspect_paths: List[str] = []
        if preview_image_bytes:
            prev_p = os.path.join(stage_dir, f"preview{_mime_ext(preview_mime_type)}")
            with open(prev_p, "wb") as fh:
                fh.write(preview_image_bytes)
            inspect_paths.append(prev_p)

        ref_paths: List[str] = []
        for idx, (ref_b, ref_m) in enumerate(refs[:4], start=1):
            if not ref_b:
                continue
            rp = os.path.join(stage_dir, f"ref_{idx}{_mime_ext(ref_m)}")
            with open(rp, "wb") as fh:
                fh.write(ref_b)
            ref_paths.append(rp)
            inspect_paths.append(rp)

        img_desc = ""
        if inspect_paths:
            img_desc = (
                "\nInspect these staged image(s) with `read_file` before writing the prompt:\n"
                + (f"- Scene image: `{inspect_paths[0]}`\n" if preview_image_bytes else "")
                + (
                    "- Reference image(s): " + ", ".join(f"`{p}`" for p in ref_paths) + "\n"
                    if ref_paths
                    else ""
                )
            )

        user_part = (
            f"User's simple prompt:\n{clean}\n"
            if clean
            else "Analyze the attached image(s) and write a detailed photorealistic architectural visualization prompt.\n"
        )

        full_prompt = (
            f"{PROMPT_ENHANCE_SYSTEM}\n\n"
            f"{mode_note}\n"
            f"{img_desc}\n"
            f"{user_part}\n"
            "Do NOT invoke any subagents and do NOT write or modify any files. "
            "Output ONLY the final enhanced prompt text (2 to 4 crisp sentences, no quotes or markdown)."
        )

        resp = _run_agy_json(
            agy_exe,
            full_prompt,
            add_dirs=[stage_dir] if inspect_paths else [],
            cwd=stage_dir,
            timeout_s=timeout,
            cancel_event=cancel_event,
            proc_holder=proc_holder,
        )

    text = str(resp.get("response", "") or "").strip()
    if len(text) >= 2 and ((text[0] == '"' and text[-1] == '"') or (text[0] == "'" and text[-1] == "'")):
        text = text[1:-1].strip()
    if not text:
        raise GeminiAPIError("Antigravity CLI Prompt Enhancer returned an empty response.")
    return text
