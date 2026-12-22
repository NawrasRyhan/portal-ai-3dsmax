"""Google Gemini Interactions API client with interruptible HTTPS and cost estimation."""

from __future__ import annotations

import base64
import http.client
import json
import math
import re
import socket
import ssl
import threading
from typing import Any, Dict, List, Optional, Tuple

from .qt_compat import QtCore, Signal, Slot


API_HOST = "generativelanguage.googleapis.com"
INTERACTIONS_PATH = "/v1beta/interactions"
API_REVISION = "2026-05-20"

_SSL_CONTEXT = ssl.create_default_context()
_SSL_CONTEXT.minimum_version = ssl.TLSVersion.TLSv1_2

_MAX_IMAGE_RESP_BYTES = 180 * 1024 * 1024
_MAX_TEXT_RESP_BYTES = 1 * 1024 * 1024
_MAX_B64_IMAGE_CHARS = 240 * 1024 * 1024
_INVALID_KEY_CHARS_RE = re.compile(r"[\x00-\x20\x7f-\xff]")
_KEY_PATTERN_RE = re.compile(r"AIza[0-9A-Za-z_-]{20,}")

PHOTOREALISM_PREFIX = (
    "Convert this 3D architectural render into a real, unedited architectural photograph "
    "with physically accurate materials and subtle natural imperfections. "
    "Preserve the exact building geometry, proportions, and camera perspective."
)

UPSCALE_4K_PROMPT = (
    "Upscale and refine this architectural image to crisp 4K photographic detail. "
    "Use the second image as the exact geometric and perspective anchor so all building edges, "
    "openings, and proportions stay locked while sharpening textures, foliage, glass, and lighting "
    "from the first image."
)

RATIOS_NANO_BANANA_2 = [
    "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
    "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1",
]
RATIOS_PRO_IMAGE = [
    "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9",
]

MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}

PROMPT_ENHANCE_MODEL = "gemini-3.5-flash-lite"

PROMPT_ENHANCE_SYSTEM = (
    "You are an expert architectural visualization (ArchViz) prompt engineer for a 3ds Max AI "
    "image-to-image renderer (Nano Banana). Your job is to transform a user's short, simple prompt "
    "into a rich, vivid, physically grounded architectural photography prompt.\n"
    "Rules:\n"
    "1. Preserve the user's exact creative intent and every specific object, mood, or change they asked for.\n"
    "2. If a reference image of the 3D scene is attached, tailor your lighting, materials, and atmosphere "
    "details to match the actual spaces, surfaces, and framing visible in the scene.\n"
    "3. Emphasize strict preservation of existing building geometry, proportions, and camera perspective "
    "(unless the user explicitly asked for a different camera angle like drone, low angle, or close-up).\n"
    "4. Describe natural lighting direction, color temperature (e.g., 2700K warm interior glow, golden hour, "
    "soft overcast daylight), physically accurate material textures, subtle realistic imperfections, "
    "reflections, shadows, and photographic dynamic range.\n"
    "5. Keep it concise and punchy: 2 to 4 crisp sentences (about 45-90 words).\n"
    "6. Output ONLY the final enhanced prompt text—no quotes, no bullet points, no markdown, and no explanation."
)

MODEL_PRICING_USD = {
    "gemini-nano-banana-3": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113, "8K": 0.3402},
    "gemini-3-pro-image": {"1K": 0.134, "2K": 0.134, "4K": 0.24},
    "gemini-nano-banana-2.1": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113},
    "gemini-3.1-flash-lite-image": {"1K": 0.0336},
    "rh:nano-banana-3": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113, "8K": 0.3402},
    "rh:nano-banana-2.1": {"1K": 0.027, "2K": 0.027, "4K": 0.043},
    "rh:nano-banana-2-lite": {"1K": 0.015},
    "gflow:nano3": {"1K": 0.0},
    "gflow:nano2": {"1K": 0.0},
    "gflow:nano-pro": {"1K": 0.0},
    "gflow:nano2-lite": {"1K": 0.0},
    "antigravity-cli": {"1K": 0.0},
}


def estimate_cost_usd(model: str, resolution: str, count: int = 1) -> float:
    """Return estimated USD cost for count image generations."""
    if model == "antigravity-cli":
        return 0.0
    if model == "gemini-3.1-flash-lite-image":
        effective_res = "1K"
    elif resolution == "8K" and model not in ("gemini-nano-banana-3", "rh:nano-banana-3"):
        effective_res = "4K"
    else:
        effective_res = resolution
    per_res = MODEL_PRICING_USD.get(model, MODEL_PRICING_USD["gemini-nano-banana-2.1"])
    unit = per_res.get(effective_res, next(iter(per_res.values()), 0.10))
    return round(unit * max(0, int(count)), 4)


class GeminiAPIError(RuntimeError):
    """Raised when the Gemini Interactions API returns an error or invalid response."""


class GenerationCancelledError(RuntimeError):
    """Raised when the user cancels an in-flight generation."""


def _validate_api_key(api_key: str) -> str:
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise GeminiAPIError("Missing Gemini API key. Enter and save your API key first.")
    if _INVALID_KEY_CHARS_RE.search(clean_key):
        raise GeminiAPIError("Invalid characters in Gemini API key.")
    return clean_key


def _redact_secret(text: str, secret: str = "", max_len: int = 500) -> str:
    out = text or ""
    if secret and len(secret) >= 6:
        out = out.replace(secret, "[REDACTED]")
    out = _KEY_PATTERN_RE.sub("[REDACTED]", out)
    if max_len > 0 and len(out) > max_len:
        out = out[:max_len] + "..."
    return out


def _abort_connection(
    cancel_event: threading.Event,
    conn_holder: List[Optional[http.client.HTTPSConnection]],
) -> None:
    """Signal cancellation and immediately shut down/close any active HTTPS socket."""
    cancel_event.set()
    conn = conn_holder[0]
    if conn is not None:
        try:
            sock = getattr(conn, "sock", None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                sock.close()
            conn.close()
        except Exception:
            pass


def _post_interaction_json(
    clean_key: str,
    payload: Dict[str, Any],
    *,
    cancel_event: Optional[threading.Event],
    conn_holder: Optional[List[Optional[http.client.HTTPSConnection]]],
    timeout: int,
    max_response_bytes: int,
) -> Tuple[int, str]:
    """Send an interruptible HTTPS POST to /v1beta/interactions with bounded response reads."""
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "x-goog-api-key": clean_key,
        "Content-Type": "application/json",
        "Api-Revision": API_REVISION,
    }
    conn = http.client.HTTPSConnection(API_HOST, timeout=timeout, context=_SSL_CONTEXT)
    if conn_holder is not None:
        conn_holder[0] = conn

    try:
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelledError("Cancelled before connect.")
        conn.request("POST", INTERACTIONS_PATH, body=body, headers=headers)
        del body
        resp = conn.getresponse()
        status_code = resp.status
        raw_bytes = resp.read(max_response_bytes + 1)
        if len(raw_bytes) > max_response_bytes:
            raise GeminiAPIError(
                f"Gemini response exceeded maximum allowed size ({max_response_bytes // (1024 * 1024)} MB)."
            )
        raw_body = raw_bytes.decode("utf-8", errors="replace")
    except (GenerationCancelledError, GeminiAPIError):
        raise
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelledError("Cancelled during request.") from exc
        safe_err = _redact_secret(str(exc), clean_key)
        print(f"[Portal AI] Network/HTTP error: {safe_err}")
        raise GeminiAPIError(f"Network error: {safe_err}") from exc
    finally:
        if conn_holder is not None:
            conn_holder[0] = None
        try:
            conn.close()
        except Exception:
            pass

    return status_code, raw_body


def _raise_http_error(status_code: int, raw_body: str, clean_key: str) -> None:
    safe_body = _redact_secret(raw_body, clean_key)
    print(f"[Portal AI] Gemini HTTP {status_code}: {safe_body}")
    detail = safe_body
    try:
        err_json = json.loads(raw_body)
        if isinstance(err_json, dict) and isinstance(err_json.get("error"), dict):
            msg = err_json["error"].get("message")
            if isinstance(msg, str) and msg.strip():
                detail = _redact_secret(msg, clean_key)
    except Exception:
        pass
    raise GeminiAPIError(f"HTTP {status_code}: {detail}")


def build_final_prompt(
    user_prompt: str,
    photorealism: bool,
    upscale_mode: bool = False,
    raw_prompt: bool = False,
) -> str:
    """Combine the Photorealism or Upscale prefix with the user's prompt (or raw verbatim)."""
    clean = (user_prompt or "").strip()
    if raw_prompt:
        if not clean:
            raise ValueError("Prompt cannot be empty in Raw Prompt mode.")
        return clean
    if upscale_mode:
        if clean:
            return f"{UPSCALE_4K_PROMPT}\n\nAdditional notes: {clean}"
        return UPSCALE_4K_PROMPT
    if photorealism:
        if clean:
            return f"{PHOTOREALISM_PREFIX}\n\n{clean}"
        return PHOTOREALISM_PREFIX
    if not clean:
        raise ValueError("Prompt cannot be empty when Photorealism is OFF.")
    return clean


def select_aspect_ratio(width: int, height: int, model: str) -> str:
    """Pick the closest supported Gemini aspect ratio for the given dimensions."""
    if width <= 0 or height <= 0:
        return "16:9"
    target = width / float(height)
    candidates = RATIOS_PRO_IMAGE if model == "gemini-3-pro-image" else RATIOS_NANO_BANANA_2
    best_ratio = "1:1"
    best_err = float("inf")
    for ratio_str in candidates:
        rw, rh = ratio_str.split(":")
        r_val = float(rw) / float(rh)
        err = abs(math.log(target / r_val))
        if err < best_err:
            best_err = err
            best_ratio = ratio_str
    return best_ratio


def augment_prompt_for_inputs(
    prompt: str,
    *,
    raw_prompt: bool = False,
    has_mask: bool = False,
    has_markup: bool = False,
    reference_count: int = 0,
    square_padded: bool = False,
    padded_ratio: str = "",
) -> str:
    """Attach consistent mask, style-reference, and alignment-padding instructions across providers."""
    prompt_text = prompt
    if not raw_prompt:
        if has_mask and not has_markup:
            prompt_text = (
                f"{prompt_text}\n\n"
                "IMPORTANT: The second image is a black-and-white inpainting mask. "
                "Only modify areas inside the white region of the mask; keep black regions, "
                "surrounding lighting, perspective, and edges completely unchanged for seamless compositing."
            )
        if reference_count > 0:
            prompt_text = (
                f"{prompt_text}\n\n"
                f"Use the {reference_count} provided reference image(s) ONLY for mood, lighting, "
                "and material style while strictly preserving the camera angle, framing, and geometry of the first image."
            )
    if square_padded:
        ratio_lbl = (padded_ratio or "1:1").strip()
        frame_desc = "1:1 square frame" if ratio_lbl == "1:1" else f"{ratio_lbl} frame"
        prompt_text = (
            f"{prompt_text}\n\n"
            f"IMPORTANT: The input image is centered inside a {frame_desc} with solid pure black "
            "bars padding the edges. Keep those solid pure black bars completely black, straight, and "
            "unchanged at their exact borders; only edit inside the central image area with zero zoom, "
            "crop, or spatial offset."
        )
    return prompt_text


def build_interaction_payload(
    *,
    image_png_bytes: bytes,
    prompt: str,
    model: str,
    aspect_ratio: str,
    resolution: str,
    image_mime_type: str = "image/png",
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    mask_png_bytes: Optional[bytes] = None,
    geo_ref_png_bytes: Optional[bytes] = None,
    geo_ref_mime_type: str = "image/png",
    previous_interaction_id: Optional[str] = None,
    raw_prompt: bool = False,
    square_padded: bool = False,
    padded_ratio: str = "",
    markup_png_bytes: Optional[bytes] = None,
    thinking_level: Optional[str] = None,
    background_mode: Optional[str] = None,
    force_png_output: bool = False,
    nb3_task: Optional[str] = None,
) -> Dict[str, Any]:
    """Construct the JSON body for POST /v1beta/interactions."""
    is_nb3 = model == "gemini-nano-banana-3"
    if model == "gemini-3.1-flash-lite-image":
        effective_res = "1K"
    elif resolution == "8K" and not is_nb3:
        effective_res = "4K"
    else:
        effective_res = resolution

    if is_nb3 and nb3_task == "upscale":
        up_res = effective_res if effective_res in ("2K", "4K", "8K") else "4K"
        return {
            "model": model,
            "input": [
                {
                    "type": "image",
                    "mime_type": image_mime_type or "image/png",
                    "data": base64.b64encode(image_png_bytes).decode("ascii"),
                }
            ],
            "generation_config": {"image_config": {"task": "upscale"}},
            "response_format": {
                "type": "image",
                "image_size": up_res,
                "mime_type": "image/png",
            },
        }

    input_parts: List[Dict[str, Any]] = []

    prompt_text = augment_prompt_for_inputs(
        prompt,
        raw_prompt=raw_prompt,
        has_mask=(mask_png_bytes is not None),
        has_markup=(markup_png_bytes is not None),
        reference_count=len(reference_images) if reference_images else 0,
        square_padded=square_padded,
        padded_ratio=padded_ratio or aspect_ratio,
    )

    if markup_png_bytes is not None:
        input_parts.append(
            {
                "type": "image",
                "mime_type": image_mime_type or "image/png",
                "data": base64.b64encode(image_png_bytes).decode("ascii"),
            }
        )
        input_parts.append(
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base64.b64encode(markup_png_bytes).decode("ascii"),
            }
        )
        input_parts.append({"type": "text", "text": prompt_text})
    else:
        input_parts.append({"type": "text", "text": prompt_text})
        input_parts.append(
            {
                "type": "image",
                "mime_type": image_mime_type or "image/png",
                "data": base64.b64encode(image_png_bytes).decode("ascii"),
            }
        )
        if mask_png_bytes is not None:
            input_parts.append(
                {
                    "type": "image",
                    "mime_type": "image/png",
                    "data": base64.b64encode(mask_png_bytes).decode("ascii"),
                }
            )

    if geo_ref_png_bytes is not None:
        input_parts.append(
            {
                "type": "image",
                "mime_type": geo_ref_mime_type or "image/png",
                "data": base64.b64encode(geo_ref_png_bytes).decode("ascii"),
            }
        )

    if reference_images:
        for ref_bytes, ref_mime in reference_images:
            input_parts.append(
                {
                    "type": "image",
                    "mime_type": ref_mime or "image/png",
                    "data": base64.b64encode(ref_bytes).decode("ascii"),
                }
            )

    resp_fmt: Dict[str, Any] = {
        "type": "image",
        "aspect_ratio": aspect_ratio,
        "image_size": effective_res,
    }
    if is_nb3 and background_mode in ("opaque", "transparent"):
        resp_fmt["background"] = background_mode
    if force_png_output or mask_png_bytes is not None or (is_nb3 and background_mode == "transparent"):
        resp_fmt["mime_type"] = "image/png"

    payload: Dict[str, Any] = {
        "model": model,
        "input": input_parts,
        "response_format": resp_fmt,
    }
    if is_nb3 and thinking_level in ("minimal", "medium", "high"):
        payload["generation_config"] = {"thinking_level": thinking_level}
    if previous_interaction_id:
        payload["previous_interaction_id"] = previous_interaction_id
    return payload


def parse_interaction_images(resp_json: Dict[str, Any]) -> List[Tuple[bytes, str]]:
    """Extract all generated image bytes and extensions in z-order from an Interaction response."""
    if not isinstance(resp_json, dict):
        raise GeminiAPIError("Gemini response JSON must be an object.")
    status = str(resp_json.get("status", "")).lower()
    errors = resp_json.get("errors")
    if errors:
        raise GeminiAPIError(f"Gemini API returned errors: {_redact_secret(json.dumps(errors))}")
    if status in ("failed", "cancelled"):
        raise GeminiAPIError(f"Gemini interaction ended with status '{status}'.")

    steps = resp_json.get("steps")
    if not isinstance(steps, list):
        steps = []
    images: List[Tuple[bytes, str]] = []
    text_notes: List[str] = []

    for step in steps:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        content = step.get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "image" and item.get("data"):
                b64_data = item["data"]
                if not isinstance(b64_data, str) or len(b64_data) > _MAX_B64_IMAGE_CHARS:
                    raise GeminiAPIError("Gemini returned invalid or oversized image payload.")
                mime = str(item.get("mime_type", "image/png")).lower()
                ext = MIME_TO_EXT.get(mime, ".png")
                try:
                    raw = base64.b64decode(b64_data, validate=True)
                except Exception as exc:
                    raise GeminiAPIError(f"Failed to decode base64 image: {exc}") from exc
                images.append((raw, ext))
            elif item.get("type") == "text" and item.get("text"):
                text_notes.append(str(item["text"]))

    if images:
        return images
    if text_notes:
        raise GeminiAPIError(
            "Gemini returned text instead of an image: " + " ".join(text_notes)
        )
    raise GeminiAPIError("Gemini response did not contain any generated image.")


def parse_interaction_image(resp_json: Dict[str, Any]) -> Tuple[bytes, str]:
    """Extract the final generated image bytes and file extension from an Interaction response."""
    return parse_interaction_images(resp_json)[-1]


def generate_image_sync(
    *,
    api_key: str,
    image_png_bytes: bytes,
    user_prompt: str,
    photorealism: bool,
    model: str,
    resolution: str,
    width: int,
    height: int,
    image_mime_type: str = "image/png",
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    mask_png_bytes: Optional[bytes] = None,
    geo_ref_png_bytes: Optional[bytes] = None,
    geo_ref_mime_type: str = "image/png",
    previous_interaction_id: Optional[str] = None,
    upscale_mode: bool = False,
    raw_prompt: bool = False,
    square_padded: bool = False,
    padded_ratio: str = "",
    markup_png_bytes: Optional[bytes] = None,
    thinking_level: Optional[str] = None,
    background_mode: Optional[str] = None,
    force_png_output: bool = False,
    nb3_task: Optional[str] = None,
    multi_output: bool = False,
    cancel_event: Optional[threading.Event] = None,
    conn_holder: Optional[List[Optional[http.client.HTTPSConnection]]] = None,
    timeout: int = 240,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """Call Gemini Interactions API via interruptible HTTPSConnection."""
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelledError("Cancelled before sending request.")

    clean_key = _validate_api_key(api_key)
    final_prompt = build_final_prompt(
        user_prompt, photorealism, upscale_mode=upscale_mode, raw_prompt=raw_prompt
    )
    aspect_ratio = select_aspect_ratio(width, height, model)
    is_nb3 = model == "gemini-nano-banana-3"
    if model == "gemini-3.1-flash-lite-image":
        effective_res = "1K"
    elif resolution == "8K" and not is_nb3:
        effective_res = "4K"
    else:
        effective_res = resolution
    effective_timeout = max(timeout, 360) if (multi_output or effective_res == "8K") else timeout

    payload = build_interaction_payload(
        image_png_bytes=image_png_bytes,
        prompt=final_prompt,
        model=model,
        aspect_ratio=aspect_ratio,
        resolution=effective_res,
        image_mime_type=image_mime_type,
        reference_images=reference_images,
        mask_png_bytes=mask_png_bytes,
        geo_ref_png_bytes=geo_ref_png_bytes,
        geo_ref_mime_type=geo_ref_mime_type,
        previous_interaction_id=previous_interaction_id,
        raw_prompt=raw_prompt,
        square_padded=square_padded,
        padded_ratio=padded_ratio or aspect_ratio,
        markup_png_bytes=markup_png_bytes,
        thinking_level=thinking_level,
        background_mode=background_mode,
        force_png_output=force_png_output,
        nb3_task=nb3_task,
    )

    status_code, raw_body = _post_interaction_json(
        clean_key,
        payload,
        cancel_event=cancel_event,
        conn_holder=conn_holder,
        timeout=effective_timeout,
        max_response_bytes=_MAX_IMAGE_RESP_BYTES,
    )
    del payload

    if status_code in (400, 404) and previous_interaction_id:
        # Expired or cross-model interaction ID: retry once as a fresh unchained turn
        return generate_image_sync(
            api_key=api_key,
            image_png_bytes=image_png_bytes,
            user_prompt=user_prompt,
            photorealism=photorealism,
            model=model,
            resolution=effective_res,
            width=width,
            height=height,
            image_mime_type=image_mime_type,
            reference_images=reference_images,
            mask_png_bytes=mask_png_bytes,
            geo_ref_png_bytes=geo_ref_png_bytes,
            geo_ref_mime_type=geo_ref_mime_type,
            previous_interaction_id=None,
            upscale_mode=upscale_mode,
            raw_prompt=raw_prompt,
            square_padded=square_padded,
            padded_ratio=padded_ratio,
            markup_png_bytes=markup_png_bytes,
            thinking_level=thinking_level,
            background_mode=background_mode,
            force_png_output=force_png_output,
            nb3_task=nb3_task,
            multi_output=multi_output,
            cancel_event=cancel_event,
            conn_holder=conn_holder,
            timeout=timeout,
        )

    if status_code < 200 or status_code >= 300:
        _raise_http_error(status_code, raw_body, clean_key)

    try:
        resp_json = json.loads(raw_body)
        del raw_body
    except Exception as exc:
        raise GeminiAPIError(f"Invalid JSON from Gemini API: {exc}") from exc

    if multi_output:
        all_imgs = parse_interaction_images(resp_json)
        img_bytes, ext = all_imgs[0]
    else:
        img_bytes, ext = parse_interaction_image(resp_json)
        all_imgs = [(img_bytes, ext)]

    meta = {
        "interaction_id": resp_json.get("id", ""),
        "model": resp_json.get("model", model),
        "aspect_ratio": aspect_ratio,
        "resolution": effective_res,
        "usage": resp_json.get("usage", {}),
        "image_count": len(all_imgs),
        "cancelled_late": bool(cancel_event is not None and cancel_event.is_set()),
    }
    if multi_output:
        meta["all_images"] = all_imgs
    return img_bytes, ext, meta


class GeminiWorker(QtCore.QObject):
    """Background worker executed on a QThread with immediate socket-level abort()."""

    succeeded = Signal(bytes, str, dict)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        *,
        api_key: str,
        image_png_bytes: bytes,
        user_prompt: str,
        photorealism: bool,
        model: str,
        resolution: str,
        width: int,
        height: int,
        image_mime_type: str = "image/png",
        reference_images: Optional[List[Tuple[bytes, str]]] = None,
        mask_png_bytes: Optional[bytes] = None,
        geo_ref_png_bytes: Optional[bytes] = None,
        geo_ref_mime_type: str = "image/png",
        previous_interaction_id: Optional[str] = None,
        upscale_mode: bool = False,
        raw_prompt: bool = False,
        square_padded: bool = False,
        padded_ratio: str = "",
        markup_png_bytes: Optional[bytes] = None,
        thinking_level: Optional[str] = None,
        background_mode: Optional[str] = None,
        force_png_output: bool = False,
        nb3_task: Optional[str] = None,
        multi_output: bool = False,
        gflow_upscale_media_id: str = "",
        gflow_upscale_project_id: str = "",
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        super().__init__()
        self._conn_holder: List[Optional[http.client.HTTPSConnection]] = [None]
        self._proc_holder: List[Optional[Any]] = [None]
        self._cancel_event = cancel_event or threading.Event()
        self._gflow_upscale_media_id = str(gflow_upscale_media_id or "")
        self._gflow_upscale_project_id = str(gflow_upscale_project_id or "")
        self._kwargs: Dict[str, Any] = {
            "api_key": api_key,
            "image_png_bytes": image_png_bytes,
            "user_prompt": user_prompt,
            "photorealism": photorealism,
            "model": model,
            "resolution": resolution,
            "width": width,
            "height": height,
            "image_mime_type": image_mime_type,
            "reference_images": reference_images,
            "mask_png_bytes": mask_png_bytes,
            "geo_ref_png_bytes": geo_ref_png_bytes,
            "geo_ref_mime_type": geo_ref_mime_type,
            "previous_interaction_id": previous_interaction_id,
            "upscale_mode": upscale_mode,
            "raw_prompt": raw_prompt,
            "square_padded": square_padded,
            "padded_ratio": padded_ratio,
            "markup_png_bytes": markup_png_bytes,
            "thinking_level": thinking_level,
            "background_mode": background_mode,
            "force_png_output": force_png_output,
            "nb3_task": nb3_task,
            "multi_output": multi_output,
            "cancel_event": self._cancel_event,
            "conn_holder": self._conn_holder,
        }

    def abort(self) -> None:
        """Immediately cancel and close any active HTTPS socket or CLI subprocess."""
        _abort_connection(self._cancel_event, self._conn_holder)
        if self._proc_holder[0] is not None:
            from .antigravity_client import _abort_process

            _abort_process(self._cancel_event, self._proc_holder)

    @Slot()
    def run(self) -> None:
        try:
            if self._kwargs.get("model") == "antigravity-cli":
                from .antigravity_client import generate_image_via_agy_sync

                _skip = (
                    "api_key",
                    "model",
                    "resolution",
                    "previous_interaction_id",
                    "conn_holder",
                    "markup_png_bytes",
                    "thinking_level",
                    "background_mode",
                    "force_png_output",
                    "nb3_task",
                    "multi_output",
                )
                agy_kwargs = {
                    k: v
                    for k, v in self._kwargs.items()
                    if k not in _skip
                }
                agy_kwargs["proc_holder"] = self._proc_holder
                img_bytes, ext, meta = generate_image_via_agy_sync(**agy_kwargs)
            elif str(self._kwargs.get("model", "")).startswith("rh:"):
                from .runninghub_client import RunningHubError, generate_via_runninghub

                kw = self._kwargs
                ratio = select_aspect_ratio(
                    int(kw.get("width", 1024) or 1024),
                    int(kw.get("height", 1024) or 1024),
                    model="gemini-nano-banana-3"
                    if kw.get("model") == "rh:nano-banana-3"
                    else "gemini-nano-banana-2.1",
                )
                base_prompt = build_final_prompt(
                    kw.get("user_prompt", ""),
                    bool(kw.get("photorealism", True)),
                    upscale_mode=bool(kw.get("upscale_mode", False)),
                    raw_prompt=bool(kw.get("raw_prompt", False)),
                )
                prompt_text = augment_prompt_for_inputs(
                    base_prompt,
                    raw_prompt=bool(kw.get("raw_prompt", False)),
                    has_mask=(kw.get("mask_png_bytes") is not None),
                    has_markup=(kw.get("markup_png_bytes") is not None),
                    reference_count=len(kw.get("reference_images") or []),
                    square_padded=bool(kw.get("square_padded", False)),
                    padded_ratio=str(kw.get("padded_ratio") or ratio),
                )
                try:
                    img_bytes, ext, meta = generate_via_runninghub(
                        api_key=str(kw.get("api_key", "")),
                        model=str(kw.get("model", "")),
                        image_png_bytes=kw["image_png_bytes"],
                        image_mime_type=str(kw.get("image_mime_type", "image/png")),
                        prompt_text=prompt_text,
                        aspect_ratio=ratio,
                        resolution=str(kw.get("resolution", "2K")),
                        reference_images=kw.get("reference_images"),
                        mask_png_bytes=kw.get("mask_png_bytes"),
                        geo_ref_png_bytes=kw.get("geo_ref_png_bytes"),
                        geo_ref_mime_type=str(kw.get("geo_ref_mime_type", "image/png")),
                        markup_png_bytes=kw.get("markup_png_bytes"),
                        upscale_mode=bool(kw.get("upscale_mode", False)),
                        nb3_task=kw.get("nb3_task"),
                        thinking_level=kw.get("thinking_level"),
                        background_mode=kw.get("background_mode"),
                        force_png_output=bool(kw.get("force_png_output", False)),
                        cancel_event=kw.get("cancel_event"),
                        conn_holder=self._conn_holder,
                    )
                except RunningHubError as rh_exc:
                    if str(rh_exc).strip().lower() == "cancelled":
                        raise GenerationCancelledError("Cancelled") from rh_exc
                    raise
            elif str(self._kwargs.get("model", "")).startswith("gflow:"):
                from .gflow_client import (
                    GFlowError,
                    generate_via_gflow,
                    select_gflow_aspect_ratio,
                    upscale_via_gflow,
                )

                kw = self._kwargs
                try:
                    if kw.get("upscale_mode") and self._gflow_upscale_media_id:
                        img_bytes, ext, meta = upscale_via_gflow(
                            media_id=self._gflow_upscale_media_id,
                            scale=str(kw.get("resolution", "2K")).lower(),
                            project_id=self._gflow_upscale_project_id,
                            model=str(kw.get("model", "")),
                            cancel_event=kw.get("cancel_event"),
                            proc_holder=self._proc_holder,
                        )
                    else:
                        gf_ratio = str(
                            kw.get("padded_ratio")
                            or select_gflow_aspect_ratio(
                                int(kw.get("width", 1024) or 1024),
                                int(kw.get("height", 1024) or 1024),
                            )
                        )
                        base_prompt = build_final_prompt(
                            kw.get("user_prompt", ""),
                            bool(kw.get("photorealism", True)),
                            upscale_mode=bool(kw.get("upscale_mode", False)),
                            raw_prompt=bool(kw.get("raw_prompt", False)),
                        )
                        prompt_text = augment_prompt_for_inputs(
                            base_prompt,
                            raw_prompt=bool(kw.get("raw_prompt", False)),
                            has_mask=False,
                            has_markup=(kw.get("markup_png_bytes") is not None),
                            reference_count=len(kw.get("reference_images") or []),
                            square_padded=bool(kw.get("square_padded", False)),
                            padded_ratio=gf_ratio,
                        )
                        img_bytes, ext, meta = generate_via_gflow(
                            model=str(kw.get("model", "")),
                            image_png_bytes=kw["image_png_bytes"],
                            image_mime_type=str(kw.get("image_mime_type", "image/png")),
                            prompt_text=prompt_text,
                            width=int(kw.get("width", 1024) or 1024),
                            height=int(kw.get("height", 1024) or 1024),
                            reference_images=kw.get("reference_images"),
                            geo_ref_png_bytes=kw.get("geo_ref_png_bytes"),
                            geo_ref_mime_type=str(kw.get("geo_ref_mime_type", "image/png")),
                            markup_png_bytes=kw.get("markup_png_bytes"),
                            thinking_level=kw.get("thinking_level"),
                            cancel_event=kw.get("cancel_event"),
                            proc_holder=self._proc_holder,
                        )
                except GFlowError as gf_exc:
                    if str(gf_exc).strip().lower() == "cancelled":
                        raise GenerationCancelledError("Cancelled") from gf_exc
                    raise
            else:
                img_bytes, ext, meta = generate_image_sync(**self._kwargs)
            self.succeeded.emit(img_bytes, ext, meta)
        except GenerationCancelledError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(_redact_secret(str(exc)))
        finally:
            self._kwargs.clear()


def build_enhance_prompt_payload(
    user_prompt: str,
    *,
    preview_image_bytes: Optional[bytes] = None,
    preview_mime_type: str = "image/jpeg",
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    has_mask: bool = False,
    model: str = PROMPT_ENHANCE_MODEL,
) -> Dict[str, Any]:
    """Build a Gemini Interactions API payload to expand a simple prompt into detailed ArchViz prose."""
    clean = (user_prompt or "").strip()
    refs = reference_images or []
    if not clean and not preview_image_bytes and not refs:
        raise ValueError("Write a short prompt (or grab/attach an image) before clicking Enhance.")

    if has_mask:
        mode_note = (
            "The user has painted a localized mask on the image. Write an inpainting prompt that "
            "modifies ONLY the masked region and blends seamlessly with surrounding materials, "
            "perspective, shadows, and lighting."
        )
    else:
        mode_note = (
            "Write a full-frame architectural render enhancement prompt that keeps the scene's "
            "geometry and perspective intact."
        )

    img_notes: List[str] = []
    if preview_image_bytes and refs:
        img_notes.append(
            f"The first attached image is the 3D architectural scene to edit. "
            f"The following {len(refs)} attached image(s) are user reference image(s)—incorporate "
            f"their visual style, lighting mood, color palette, materials, or objects into the enhanced prompt "
            f"in accordance with the user's request."
        )
    elif preview_image_bytes:
        img_notes.append("The attached image is the 3D architectural scene to edit.")
    elif refs:
        img_notes.append(
            f"The {len(refs)} attached image(s) are reference image(s)—incorporate their style, "
            f"lighting, materials, or objects into the enhanced prompt."
        )
    img_context = ("\n" + " ".join(img_notes)) if img_notes else ""

    if clean:
        instruction = (
            f"{mode_note}{img_context}\n\n"
            f"User's simple prompt:\n{clean}\n\n"
            "Rewrite and expand this into a detailed, ready-to-use architectural visualization prompt."
        )
    else:
        instruction = (
            f"{mode_note}{img_context}\n\n"
            "Analyze the attached image(s) and write a detailed photorealistic "
            "architectural visualization prompt tailored to the scene, materials, references, and lighting."
        )

    inputs: List[Dict[str, Any]] = [{"type": "text", "text": instruction}]
    if preview_image_bytes:
        inputs.append(
            {
                "type": "image",
                "data": base64.b64encode(preview_image_bytes).decode("ascii"),
                "mime_type": preview_mime_type or "image/jpeg",
            }
        )
    for ref_bytes, ref_mime in refs:
        if ref_bytes:
            inputs.append(
                {
                    "type": "image",
                    "data": base64.b64encode(ref_bytes).decode("ascii"),
                    "mime_type": ref_mime or "image/jpeg",
                }
            )

    return {
        "model": model,
        "system_instruction": PROMPT_ENHANCE_SYSTEM,
        "input": inputs,
    }


def parse_interaction_text(resp_json: Dict[str, Any]) -> str:
    """Extract enhanced prompt text from a Gemini Interactions API response."""
    if not isinstance(resp_json, dict):
        raise GeminiAPIError("Gemini response JSON must be an object.")
    status = str(resp_json.get("status", "")).lower()
    errors = resp_json.get("errors")
    if errors:
        raise GeminiAPIError(f"Gemini API returned errors: {_redact_secret(json.dumps(errors))}")
    if status in ("failed", "cancelled"):
        raise GeminiAPIError(f"Gemini interaction ended with status '{status}'.")

    chunks: List[str] = []
    steps = resp_json.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content")
            if not isinstance(content, list):
                continue
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                    chunks.append(str(item["text"]))

    if not chunks:
        outputs = resp_json.get("outputs")
        if isinstance(outputs, list):
            for item in outputs:
                if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                    chunks.append(str(item["text"]))

    text = "\n".join(c.strip() for c in chunks if c.strip()).strip()
    if len(text) >= 2 and ((text[0] == '"' and text[-1] == '"') or (text[0] == "'" and text[-1] == "'")):
        text = text[1:-1].strip()
    if not text:
        raise GeminiAPIError("Gemini Prompt Enhancer returned an empty response.")
    return text


def enhance_prompt_sync(
    *,
    api_key: str,
    user_prompt: str,
    preview_image_bytes: Optional[bytes] = None,
    preview_mime_type: str = "image/jpeg",
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    has_mask: bool = False,
    model: str = PROMPT_ENHANCE_MODEL,
    cancel_event: Optional[threading.Event] = None,
    conn_holder: Optional[List[Optional[http.client.HTTPSConnection]]] = None,
    timeout: int = 45,
) -> str:
    """Call Gemini Interactions API to enhance a simple prompt into a detailed ArchViz prompt."""
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelledError("Cancelled before sending enhance request.")

    clean_key = _validate_api_key(api_key)
    payload = build_enhance_prompt_payload(
        user_prompt,
        preview_image_bytes=preview_image_bytes,
        preview_mime_type=preview_mime_type,
        reference_images=reference_images,
        has_mask=has_mask,
        model=model,
    )

    status_code, raw_body = _post_interaction_json(
        clean_key,
        payload,
        cancel_event=cancel_event,
        conn_holder=conn_holder,
        timeout=timeout,
        max_response_bytes=_MAX_TEXT_RESP_BYTES,
    )
    del payload

    if status_code < 200 or status_code >= 300:
        _raise_http_error(status_code, raw_body, clean_key)

    try:
        resp_json = json.loads(raw_body)
    except Exception as exc:
        raise GeminiAPIError(f"Invalid JSON from Gemini API: {exc}") from exc

    return parse_interaction_text(resp_json)


class PromptEnhanceWorker(QtCore.QObject):
    """Background QThread worker for non-blocking AI prompt enhancement."""

    succeeded = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        *,
        api_key: str,
        user_prompt: str,
        preview_image_bytes: Optional[bytes] = None,
        preview_mime_type: str = "image/jpeg",
        reference_images: Optional[List[Tuple[bytes, str]]] = None,
        has_mask: bool = False,
        model: str = PROMPT_ENHANCE_MODEL,
        cancel_event: Optional[threading.Event] = None,
        use_agy: bool = False,
    ) -> None:
        super().__init__()
        self._conn_holder: List[Optional[http.client.HTTPSConnection]] = [None]
        self._proc_holder: List[Optional[Any]] = [None]
        self._cancel_event = cancel_event or threading.Event()
        self._use_agy = bool(use_agy)
        self._kwargs: Dict[str, Any] = {
            "api_key": api_key,
            "user_prompt": user_prompt,
            "preview_image_bytes": preview_image_bytes,
            "preview_mime_type": preview_mime_type,
            "reference_images": reference_images,
            "has_mask": has_mask,
            "model": model,
            "cancel_event": self._cancel_event,
            "conn_holder": self._conn_holder,
        }

    def abort(self) -> None:
        _abort_connection(self._cancel_event, self._conn_holder)
        if self._proc_holder[0] is not None:
            from .antigravity_client import _abort_process

            _abort_process(self._cancel_event, self._proc_holder)

    @Slot()
    def run(self) -> None:
        try:
            if self._use_agy:
                from .antigravity_client import enhance_prompt_via_agy_sync

                agy_kwargs = {
                    k: v
                    for k, v in self._kwargs.items()
                    if k not in ("api_key", "model", "conn_holder")
                }
                agy_kwargs["proc_holder"] = self._proc_holder
                enhanced = enhance_prompt_via_agy_sync(**agy_kwargs)
            else:
                enhanced = enhance_prompt_sync(**self._kwargs)
            self.succeeded.emit(enhanced)
        except GenerationCancelledError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(_redact_secret(str(exc)))
        finally:
            self._kwargs.clear()
