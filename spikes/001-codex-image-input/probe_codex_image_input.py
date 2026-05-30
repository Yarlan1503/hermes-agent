#!/usr/bin/env python3
"""Probe ChatGPT/Codex Responses image input + image_generation support.

This is a throwaway spike script. It intentionally avoids OPENAI_API_KEY and
reuses Hermes' Codex OAuth reader/header builder so the request path matches the
bundled `plugins/image_gen/openai-codex` provider as closely as possible.

It writes:
- a generated PNG when the backend returns image_generation base64;
- a JSON report with request shape (data URLs redacted), event types, status,
  and error body if any.
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import hashlib
import importlib
import json
import mimetypes
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx

# Ensure imports work when launched directly from this spike directory.
REPO_ROOT = Path(__file__).resolve().parents[2]
import sys
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent.auxiliary_client import _codex_cloudflare_headers, _read_codex_access_token  # noqa: E402

codex_plugin = importlib.import_module("plugins.image_gen.openai-codex")

DEFAULT_PROMPT = (
    "Using the provided reference image, create a new editorial portrait that "
    "preserves the subject identity and comic-paper illustration style, but "
    "changes only the background to a neutral archival newspaper texture. No text."
)

OUT_DIR = Path(__file__).resolve().parent / "out"
CODEX_BASE_URL = getattr(codex_plugin, "_CODEX_BASE_URL", "https://chatgpt.com/backend-api/codex")
CODEX_CHAT_MODEL = getattr(codex_plugin, "_CODEX_CHAT_MODEL", "gpt-5.4")
API_MODEL = getattr(codex_plugin, "API_MODEL", "gpt-image-2")


def _now_slug() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def _mime_for_path(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(str(path))
    if guessed in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
        return guessed
    suffix = path.suffix.lower()
    if suffix == ".png":
        return "image/png"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    if suffix == ".gif":
        return "image/gif"
    raise ValueError(f"Unsupported image extension for {path}")


def _path_to_data_url(path: str, *, max_bytes: int = 25 * 1024 * 1024) -> Tuple[str, Dict[str, Any]]:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"Input image not found: {p}")
    if not p.is_file():
        raise ValueError(f"Input image is not a file: {p}")
    size = p.stat().st_size
    if size > max_bytes:
        raise ValueError(f"Input image exceeds {max_bytes} bytes: {p} ({size} bytes)")
    mime = _mime_for_path(p)
    raw = p.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    return (
        f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}",
        {"path": str(p), "mime": mime, "bytes": size, "sha256": digest},
    )


def _redact_payload(value: Any) -> Any:
    """Return a report-safe copy: no base64 blobs, no credentials."""
    if isinstance(value, dict):
        return {k: _redact_payload(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_payload(v) for v in value]
    if isinstance(value, str) and value.startswith("data:image/"):
        header, _, data = value.partition(",")
        return f"{header},<redacted base64 chars={len(data)}>"
    return value


def _event_type(payload: Any) -> str:
    if isinstance(payload, dict):
        typ = payload.get("type")
        if isinstance(typ, str) and typ:
            return typ
        item = payload.get("item")
        if isinstance(item, dict) and isinstance(item.get("type"), str):
            return f"item:{item['type']}"
    return type(payload).__name__


def build_payload(
    *,
    prompt: str,
    data_urls: List[str],
    action: str,
    size: str,
    quality: str,
    variant: str,
) -> Dict[str, Any]:
    content: List[Dict[str, Any]] = [{"type": "input_text", "text": prompt}]
    for data_url in data_urls:
        content.append({"type": "input_image", "image_url": data_url})

    tool: Dict[str, Any] = {
        "type": "image_generation",
        "size": size,
        "quality": quality,
        "output_format": "png",
        "background": "opaque",
        "partial_images": 1,
    }

    if variant != "omit-tool-model":
        tool["model"] = API_MODEL
    if variant != "omit-action" and action:
        tool["action"] = action

    payload: Dict[str, Any] = {
        "model": CODEX_CHAT_MODEL,
        "store": False,
        "instructions": (
            "You are an assistant that must fulfill image editing/generation "
            "requests by using the image_generation tool when provided."
        ),
        "input": [{"type": "message", "role": "user", "content": content}],
        "tools": [tool],
        "tool_choice": {
            "type": "allowed_tools",
            "mode": "required",
            "tools": [{"type": "image_generation"}],
        },
        "stream": True,
    }
    return payload


def run_probe(args: argparse.Namespace) -> Dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = _now_slug()

    image_refs = []
    data_urls = []
    for image_path in args.image:
        data_url, meta = _path_to_data_url(image_path, max_bytes=args.max_bytes)
        data_urls.append(data_url)
        image_refs.append(meta)

    payload = build_payload(
        prompt=args.prompt,
        data_urls=data_urls,
        action=args.action,
        size=args.size,
        quality=args.quality,
        variant=args.variant,
    )

    token = _read_codex_access_token()
    if not token:
        raise RuntimeError("No Codex OAuth token available. Run `hermes auth codex` first.")

    headers = _codex_cloudflare_headers(token)
    headers.update({
        "Accept": "text/event-stream",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    })

    report: Dict[str, Any] = {
        "timestamp": ts,
        "endpoint": f"{CODEX_BASE_URL}/responses",
        "codex_chat_model": CODEX_CHAT_MODEL,
        "image_api_model": API_MODEL,
        "variant": args.variant,
        "action": args.action,
        "size": args.size,
        "quality": args.quality,
        "input_images": image_refs,
        "request_payload_redacted": _redact_payload(payload),
        "http_status": None,
        "event_types": [],
        "image_b64_found": False,
        "output_image": None,
        "error": None,
        "error_body": None,
    }

    timeout = httpx.Timeout(args.timeout, connect=30.0, read=args.timeout, write=30.0, pool=30.0)
    image_b64: Optional[str] = None

    try:
        with httpx.Client(timeout=timeout, headers=headers) as http:
            with http.stream("POST", f"{CODEX_BASE_URL}/responses", json=payload) as response:
                report["http_status"] = response.status_code
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    exc.response.read()
                    report["error"] = f"HTTP {exc.response.status_code}"
                    report["error_body"] = exc.response.text[:2000]
                    return report

                event_type_counts: Dict[str, int] = {}
                for event in codex_plugin._iter_sse_json(response):
                    et = _event_type(event)
                    event_type_counts[et] = event_type_counts.get(et, 0) + 1
                    found = codex_plugin._extract_image_b64(event)
                    if found:
                        image_b64 = found
                report["event_types"] = [
                    {"type": key, "count": count}
                    for key, count in sorted(event_type_counts.items())
                ]
    except Exception as exc:  # noqa: BLE001 - spike should capture full failure
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report

    if image_b64:
        report["image_b64_found"] = True
        out_path = OUT_DIR / f"codex_image_input_{args.variant}_{args.action}_{ts}.png"
        out_path.write_bytes(base64.b64decode(image_b64))
        report["output_image"] = str(out_path)
        report["output_sha256"] = hashlib.sha256(out_path.read_bytes()).hexdigest()
        report["output_bytes"] = out_path.stat().st_size
    else:
        report["error"] = "No image_generation base64 found in SSE events"

    return report


def parse_args(argv: Optional[Iterable[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", action="append", required=True, help="Local image path. Repeat for multiple refs.")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--action", default="edit", choices=["edit", "auto", "generate", ""])
    parser.add_argument("--variant", default="baseline", choices=["baseline", "omit-action", "omit-tool-model"])
    parser.add_argument("--size", default="1024x1024")
    parser.add_argument("--quality", default="medium", choices=["low", "medium", "high", "auto"])
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--max-bytes", type=int, default=25 * 1024 * 1024)
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = run_probe(args)
    report_path = OUT_DIR / f"report_{report.get('variant', 'unknown')}_{report.get('action', 'unknown')}_{report.get('timestamp', _now_slug())}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "report": str(report_path),
        "http_status": report.get("http_status"),
        "image_b64_found": report.get("image_b64_found"),
        "output_image": report.get("output_image"),
        "error": report.get("error"),
        "event_types": report.get("event_types"),
    }, ensure_ascii=False, indent=2))
    return 0 if report.get("image_b64_found") else 2


if __name__ == "__main__":
    raise SystemExit(main())
