"""RunningHub OpenAPI V2 client for Nano Banana 3 (Edit & Upsample) and Nano Banana 2.1."""

from __future__ import annotations

import base64
import http.client
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    NANO_BANANA_3_MODEL,
    RH_NANO_BANANA_21_MODEL,
    RH_NANO_BANANA_2_LITE_MODEL,
    RH_NANO_BANANA_3_MODEL,
)

RUNNINGHUB_BASE_URL = "https://www.runninghub.ai"
RUNNINGHUB_QUERY_URL = f"{RUNNINGHUB_BASE_URL}/openapi/v2/query"

RH_NB3_EDIT_PATH = "/openapi/v2/google/nano-banana-3/edit"
RH_NB3_UPSAMPLE_PATH = "/openapi/v2/google/nano-banana-3/upsample"
RH_NB21_EDIT_PATH = "/openapi/v2/rhart-image-n-nb21-official/image-to-image"
RH_NB2_LITE_PATH = "/openapi/v2/rhart-image-n-g31-flash-lite/image-to-image"

_SSL_CONTEXT = ssl.create_default_context()
_SSL_CONTEXT.minimum_version = ssl.TLSVersion.TLSv1_2

_POLL_INTERVAL_SEC = 2.5
_POLL_TIMEOUT_SEC = 360.0
_REQ_TIMEOUT_SEC = 60.0
_MAX_DOWNLOAD_BYTES = 180 * 1024 * 1024
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")


class RunningHubError(RuntimeError):
    """Raised on RunningHub HTTP or task status errors."""


def _to_data_uri(img_bytes: bytes, mime_type: str = "image/png") -> str:
    mime = (mime_type or "image/png").strip().lower()
    if not mime.startswith("image/"):
        mime = "image/png"
    b64 = base64.b64encode(img_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _raise_for_api_error(data: Dict[str, Any], context: str) -> None:
    if not isinstance(data, dict):
        raise RunningHubError(f"{context} returned unexpected response.")
    code = data.get("code")
    if code not in (None, 0, "0"):
        msg = data.get("msg") or data.get("message") or data.get("errorMessage") or str(data)
        raise RunningHubError(f"RunningHub {context} failed [{code}]: {msg}")
    err_code = data.get("errorCode")
    if err_code not in (None, "", 0, "0"):
        msg = data.get("errorMessage") or data.get("failedReason") or str(data)
        raise RunningHubError(f"RunningHub {context} failed [{err_code}]: {msg}")


def _extract_result_urls(data: Any) -> List[Tuple[str, str]]:
    """Extract (url, output_ext) pairs from RunningHub query response."""
    found: List[Tuple[str, str]] = []
    seen = set()

    def _add(url: str, out_type: str = "") -> None:
        u = (url or "").strip()
        if not u or not (u.startswith("http://") or u.startswith("https://")) or u in seen:
            return
        seen.add(u)
        ext = ""
        ot = (out_type or "").strip().lower().lstrip(".")
        if ot in ("png", "jpg", "jpeg", "webp"):
            ext = ".jpg" if ot == "jpeg" else f".{ot}"
        else:
            low = u.split("?", 1)[0].lower()
            for e in _IMAGE_EXTS:
                if low.endswith(e):
                    ext = ".jpg" if e == ".jpeg" else e
                    break
        found.append((u, ext or ".png"))

    if isinstance(data, dict):
        for key in ("results", "outputs"):
            items = data.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and item.get("url"):
                        _add(str(item["url"]), str(item.get("outputType", "")))
        if not found and isinstance(data.get("fileUrl"), str):
            _add(data["fileUrl"])
        inner = data.get("data")
        if not found and isinstance(inner, (dict, list)):
            for u, e in _extract_result_urls(inner):
                _add(u, e)

    if not found:
        # Recursive fallback for any image URL string in nested structures
        def _walk(obj: Any) -> None:
            if isinstance(obj, str):
                low = obj.split("?", 1)[0].lower()
                if (obj.startswith("http://") or obj.startswith("https://")) and any(
                    low.endswith(e) for e in _IMAGE_EXTS
                ):
                    _add(obj)
            elif isinstance(obj, dict):
                for v in obj.values():
                    _walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    _walk(v)

        _walk(data)
    return found


def build_runninghub_request(
    *,
    model: str,
    image_png_bytes: bytes,
    image_mime_type: str,
    prompt_text: str,
    aspect_ratio: str,
    resolution: str,
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    mask_png_bytes: Optional[bytes] = None,
    geo_ref_png_bytes: Optional[bytes] = None,
    geo_ref_mime_type: str = "image/png",
    markup_png_bytes: Optional[bytes] = None,
    upscale_mode: bool = False,
    nb3_task: Optional[str] = None,
    thinking_level: Optional[str] = None,
    background_mode: Optional[str] = None,
    force_png_output: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """Build (endpoint_path, payload_dict) for RunningHub Standard Model API V2."""
    is_nb3 = model == RH_NANO_BANANA_3_MODEL
    is_upsample = is_nb3 and (upscale_mode or nb3_task == "upsample")

    image_urls: List[str] = [_to_data_uri(image_png_bytes, image_mime_type)]

    if is_upsample:
        res_u = (resolution or "2K").upper()
        if res_u not in ("2K", "4K", "8K"):
            res_u = "2K"
        return RH_NB3_UPSAMPLE_PATH, {
            "imageUrls": image_urls,
            "resolution": res_u,
        }

    if markup_png_bytes:
        image_urls.append(_to_data_uri(markup_png_bytes, "image/png"))
    if geo_ref_png_bytes:
        image_urls.append(_to_data_uri(geo_ref_png_bytes, geo_ref_mime_type))
    if reference_images:
        for ref_bytes, ref_mime in reference_images:
            if len(image_urls) >= 14:
                break
            if ref_bytes:
                image_urls.append(_to_data_uri(ref_bytes, ref_mime))

    if is_nb3:
        res_u = (resolution or "2K").upper()
        if res_u not in ("1K", "2K", "4K", "8K"):
            res_u = "2K"
        bg = (background_mode or "auto").strip().lower()
        if bg not in ("auto", "transparent", "opaque"):
            bg = "auto"
        tl = (thinking_level or "medium").strip().lower()
        if tl not in ("minimal", "medium", "high"):
            tl = "medium"
        out_fmt = "png" if (force_png_output or bg == "transparent" or mask_png_bytes) else "png"

        payload: Dict[str, Any] = {
            "prompt": prompt_text,
            "imageUrls": image_urls,
            "resolution": res_u,
            "background": bg,
            "outputFormat": out_fmt,
            "thinkingLevel": tl,
        }
        if aspect_ratio and aspect_ratio.lower() != "none":
            payload["aspectRatio"] = aspect_ratio
        if mask_png_bytes:
            payload["maskUrl"] = _to_data_uri(mask_png_bytes, "image/png")
        return RH_NB3_EDIT_PATH, payload

    if model == RH_NANO_BANANA_2_LITE_MODEL:
        payload_lite: Dict[str, Any] = {
            "prompt": prompt_text,
            "imageUrls": image_urls[:10],
        }
        if aspect_ratio and aspect_ratio.lower() != "none":
            payload_lite["aspectRatio"] = aspect_ratio
        return RH_NB2_LITE_PATH, payload_lite

    # Nano Banana 2.1 Official (rh:nano-banana-2.1 -> rhart-image-n-nb21-official/image-to-image)
    res_l = (resolution or "2K").strip().lower()
    if res_l == "8k":
        res_l = "4k"
    if res_l not in ("1k", "2k", "4k"):
        res_l = "2k"
    tl_21 = (thinking_level or "medium").strip().lower()
    if tl_21 not in ("minimal", "medium", "high"):
        tl_21 = "medium"

    payload_21: Dict[str, Any] = {
        "prompt": prompt_text,
        "imageUrls": image_urls,
        "resolution": res_l,
        "thinkingLevel": tl_21,
    }
    if aspect_ratio and aspect_ratio.lower() != "none":
        payload_21["aspectRatio"] = aspect_ratio
    return RH_NB21_EDIT_PATH, payload_21


def _http_post_json(
    url: str,
    api_key: str,
    payload: Dict[str, Any],
    timeout: float = _REQ_TIMEOUT_SEC,
    conn_holder: Optional[List[Optional[http.client.HTTPSConnection]]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or "www.runninghub.ai"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    conn: http.client.HTTPConnection = (
        http.client.HTTPSConnection(host, port, timeout=timeout, context=_SSL_CONTEXT)
        if parsed.scheme == "https"
        else http.client.HTTPConnection(host, port, timeout=timeout)
    )
    if conn_holder is not None:
        conn_holder[0] = conn  # type: ignore[assignment]
    try:
        if cancel_event is not None and cancel_event.is_set():
            raise RunningHubError("Cancelled")
        conn.request("POST", path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(2 * 1024 * 1024)
        status = int(resp.status)
        if status < 200 or status >= 300:
            err_body = raw[:4096].decode("utf-8", errors="replace")
            raise RunningHubError(f"HTTP {status}: {err_body or resp.reason}")
        return json.loads(raw.decode("utf-8", errors="replace"))
    except RunningHubError:
        raise
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise RunningHubError("Cancelled") from exc
        raise RunningHubError(f"Network error contacting RunningHub: {exc}") from exc
    finally:
        if conn_holder is not None:
            conn_holder[0] = None
        try:
            conn.close()
        except Exception:
            pass


def _http_download_bytes(
    url: str,
    timeout: float = 90.0,
    conn_holder: Optional[List[Optional[http.client.HTTPSConnection]]] = None,
) -> Tuple[bytes, str]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise RunningHubError("Invalid RunningHub result URL.")
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CONTEXT) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            chunks: List[bytes] = []
            total = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > _MAX_DOWNLOAD_BYTES:
                    raise RunningHubError("Downloaded image exceeded maximum allowed size.")
                chunks.append(chunk)
            ext = ".png"
            if "jpeg" in ctype or "jpg" in ctype:
                ext = ".jpg"
            elif "webp" in ctype:
                ext = ".webp"
            return b"".join(chunks), ext
    except urllib.error.HTTPError as exc:
        raise RunningHubError(f"Failed downloading result image (HTTP {exc.code}).") from exc
    except urllib.error.URLError as exc:
        raise RunningHubError(f"Network error downloading result: {exc.reason}") from exc


def _sleep_cancelable(seconds: float, cancel_event: Optional[threading.Event]) -> bool:
    """Sleep in short slices; return True if cancelled."""
    deadline = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < deadline:
        if cancel_event is not None and cancel_event.is_set():
            return True
        time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
    return bool(cancel_event is not None and cancel_event.is_set())


def generate_via_runninghub(
    *,
    api_key: str,
    model: str,
    image_png_bytes: bytes,
    image_mime_type: str,
    prompt_text: str,
    aspect_ratio: str,
    resolution: str,
    reference_images: Optional[List[Tuple[bytes, str]]] = None,
    mask_png_bytes: Optional[bytes] = None,
    geo_ref_png_bytes: Optional[bytes] = None,
    geo_ref_mime_type: str = "image/png",
    markup_png_bytes: Optional[bytes] = None,
    upscale_mode: bool = False,
    nb3_task: Optional[str] = None,
    thinking_level: Optional[str] = None,
    background_mode: Optional[str] = None,
    force_png_output: bool = False,
    cancel_event: Optional[threading.Event] = None,
    conn_holder: Optional[List[Optional[http.client.HTTPSConnection]]] = None,
) -> Tuple[bytes, str, Dict[str, Any]]:
    """Submit a RunningHub V2 image task, poll until completion, and download result image(s)."""
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise RunningHubError("RunningHub API key is missing. Enter and save your RunningHub key first.")

    if cancel_event is not None and cancel_event.is_set():
        raise RunningHubError("Cancelled")

    endpoint_path, payload = build_runninghub_request(
        model=model,
        image_png_bytes=image_png_bytes,
        image_mime_type=image_mime_type,
        prompt_text=prompt_text,
        aspect_ratio=aspect_ratio,
        resolution=resolution,
        reference_images=reference_images,
        mask_png_bytes=mask_png_bytes,
        geo_ref_png_bytes=geo_ref_png_bytes,
        geo_ref_mime_type=geo_ref_mime_type,
        markup_png_bytes=markup_png_bytes,
        upscale_mode=upscale_mode,
        nb3_task=nb3_task,
        thinking_level=thinking_level,
        background_mode=background_mode,
        force_png_output=force_png_output,
    )

    submit_url = f"{RUNNINGHUB_BASE_URL}{endpoint_path}"
    submit_resp = _http_post_json(
        submit_url, clean_key, payload, conn_holder=conn_holder, cancel_event=cancel_event
    )
    _raise_for_api_error(submit_resp, "submit")

    task_id = str(
        submit_resp.get("taskId")
        or (submit_resp.get("data") or {}).get("taskId", "")
        or ""
    ).strip()
    if not task_id:
        raise RunningHubError(f"RunningHub did not return a taskId: {submit_resp}")

    # Poll /openapi/v2/query until SUCCESS or FAILED
    deadline = time.monotonic() + _POLL_TIMEOUT_SEC
    last_resp: Dict[str, Any] = {}
    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise RunningHubError("Cancelled")
        if time.monotonic() > deadline:
            raise RunningHubError(f"RunningHub task {task_id} timed out after {int(_POLL_TIMEOUT_SEC)}s.")

        if _sleep_cancelable(_POLL_INTERVAL_SEC, cancel_event):
            raise RunningHubError("Cancelled")

        query_resp = _http_post_json(
            RUNNINGHUB_QUERY_URL,
            clean_key,
            {"taskId": task_id},
            conn_holder=conn_holder,
            cancel_event=cancel_event,
        )
        _raise_for_api_error(query_resp, "query")
        last_resp = query_resp

        inner = query_resp.get("data") if isinstance(query_resp.get("data"), dict) else query_resp
        status = str(inner.get("status") or query_resp.get("status") or "").strip().upper()
        if status in ("SUCCESS", "SUCCEEDED"):
            break
        if status in ("FAILED", "ERROR"):
            err_msg = (
                inner.get("errorMessage")
                or query_resp.get("errorMessage")
                or inner.get("failedReason")
                or query_resp.get("msg")
                or f"Task {task_id} failed"
            )
            raise RunningHubError(f"RunningHub task failed: {err_msg}")

    urls = _extract_result_urls(last_resp)
    if not urls:
        raise RunningHubError(f"RunningHub task {task_id} succeeded but returned no image URLs.")

    # Task already succeeded and was billed on RunningHub — finish downloading even if cancelled late
    cancelled_late = bool(cancel_event is not None and cancel_event.is_set())
    all_images: List[Tuple[bytes, str]] = []
    for url, url_ext in urls:
        img_bytes, dl_ext = _http_download_bytes(url, conn_holder=conn_holder)
        ext = url_ext if url_ext in (".png", ".jpg", ".webp") else dl_ext
        all_images.append((img_bytes, ext))
    if cancel_event is not None and cancel_event.is_set():
        cancelled_late = True

    first_bytes, first_ext = all_images[0]
    meta: Dict[str, Any] = {
        "interaction_id": "",
        "task_id": task_id,
        "provider": "runninghub",
        "model": model,
        "resolution": resolution,
        "aspect_ratio": aspect_ratio,
        "image_count": len(all_images),
        "all_images": all_images,
        "usage": last_resp.get("usage") or {},
        "cancelled_late": cancelled_late,
    }
    return first_bytes, first_ext, meta
