#!/usr/bin/env python3
"""Shared helpers for the Cultivarium ``full-circle-labs`` skill.

A thin, **stdlib-only** HTTP client for the Full Circle Labs ordering API
(``https://api.fcl.bio/v1``). Centralises auth/base-url/output-dir resolution,
the single ``request`` helper every command uses, error handling, and the
small formatting utilities (GBP-pence rendering, list extraction, tables).

There are no third-party dependencies, so ``query.py`` runs under the system
``python3`` with no venv or ``uv`` step. Authentication is read from
``FCL_API_KEY``; FASTA downloads land under ``$FCL_OUTPUT_DIR`` (or
``./fcl-orders`` by default).
"""
from __future__ import annotations

import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://api.fcl.bio/v1"
DEFAULT_OUTPUT_SUBDIR = "fcl-orders"

# Shown when no API key is in the environment. Every live FCL call needs a
# bearer token; generate one in the FCL web app and expose it as FCL_API_KEY.
MISSING_KEY_MESSAGE = (
    "ERROR: FCL_API_KEY is not set. This skill calls the Full Circle Labs API, which "
    "requires a bearer token. Generate one in the FCL web app (toolbox icon -> 'API Keys'), "
    "then expose it as FCL_API_KEY in the environment (a .env file, your shell, or the `env` "
    "block in ~/.claude/settings.json). The key is shown only once at creation. See 'Setup' "
    "in SKILL.md. (FULL_CIRCLE_API_KEY is also accepted.)"
)


class FCLError(RuntimeError):
    """An HTTP or transport error from the FCL API, carrying the response body."""

    def __init__(self, status: int, reason: str, body: str) -> None:
        self.status = status
        self.reason = reason
        self.body = body
        super().__init__(f"HTTP {status} {reason}: {body[:500]}" if status else f"request failed: {reason}")


# The documented HTTP 409 error codes (from the FCL API REFERENCE), mapped to a
# plain-language hint plus the usual next step. Used to turn a raw 409 body into
# actionable guidance instead of a JSON blob.
ERROR_HINTS = {
    "account_not_found": "the API key isn't linked to an FCL account.",
    "product_not_found": "unknown product code or id — check `products`.",
    "cart_not_found": "no active cart — build one with `cart` first.",
    "cart_id_conflict": ("the --cart-id doesn't match the current cart. FCL keeps ONE cart per account, "
                         "so rebuild the cart immediately before ordering and use the id it returns."),
    "virtual_card_not_found": "card id not found or not accessible — check `cards`.",
    "insufficient_balance": "the card balance is too low for this order — top up at fcl.bio or use another card.",
    "missing_billing_address": "the account has no billing address — set one in the FCL web app, then retry.",
    "order_not_found": "no order with that number.",
    "invalid_virtual_card_payment": "VC001 (account credit) can't be ordered via the API — top up on the website.",
}


def error_code(exc: "FCLError") -> str | None:
    """Return the API error ``code`` from a JSON error body, or ``None``.

    FCL is inconsistent: some bodies wrap it as ``{"error": {"code": …}}`` and
    others put it at the top level as ``{"code": …}``. Handle both.
    """
    try:
        data = json.loads(exc.body)
    except Exception:  # noqa: BLE001 - non-JSON body
        return None
    if not isinstance(data, dict):
        return None
    wrapped = data.get("error")
    if isinstance(wrapped, dict) and wrapped.get("code"):
        return wrapped["code"]
    return data.get("code")


def friendly_error(exc: "FCLError") -> str | None:
    """Return an actionable one-line explanation for a known error, else ``None``."""
    code = error_code(exc)
    if code in ERROR_HINTS:
        return f"{code}: {ERROR_HINTS[code]}"
    if exc.status == 401:
        return "authentication failed (401) — check FCL_API_KEY is set and valid (Bearer, `aud=api`)."
    return None


# --------------------------------------------------------------------------- #
# Environment resolution
# --------------------------------------------------------------------------- #


def resolve_api_key() -> str | None:
    """Return the API key from the environment (``FCL_API_KEY`` preferred)."""
    return os.environ.get("FCL_API_KEY") or os.environ.get("FULL_CIRCLE_API_KEY")


def resolve_base_url(cli_value: str | None) -> str:
    """Resolve the API base URL: ``--base-url``, then ``$FCL_BASE_URL``, then the default."""
    return (cli_value or os.environ.get("FCL_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def resolve_output_dir(cli_value: str | None) -> Path:
    """Resolve the artifact output root: ``--output-dir``, ``$FCL_OUTPUT_DIR``, then ``./fcl-orders``."""
    candidate = cli_value or os.environ.get("FCL_OUTPUT_DIR")
    if not candidate:
        candidate = str(Path.cwd() / DEFAULT_OUTPUT_SUBDIR)
    return Path(candidate).expanduser().resolve()


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #


def request(
    method: str,
    base_url: str,
    path: str,
    api_key: str,
    *,
    body: dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
    accept: str = "application/json",
    timeout: int = 60,
) -> tuple[int, str, bytes]:
    """Issue one request and return ``(status, content_type, raw_bytes)``.

    Raises :class:`FCLError` on any non-2xx response (with the body attached)
    or transport failure. ``path`` is appended to ``base_url`` and should start
    with ``/`` (e.g. ``/products``).
    """
    url = base_url + path
    if query:
        clean = {k: v for k, v in query.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    headers = {"Authorization": f"Bearer {api_key}", "Accept": accept}
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        raw = b""
        try:
            raw = exc.read()
        except Exception:  # noqa: BLE001 - body may be unreadable
            pass
        raise FCLError(exc.code, exc.reason, raw.decode("utf-8", "replace")) from exc
    except urllib.error.URLError as exc:
        raise FCLError(0, str(exc.reason), "") from exc


def request_json(method: str, base_url: str, path: str, api_key: str, **kwargs: Any) -> Any:
    """Issue a request and parse the JSON response body (``None`` if empty)."""
    _status, _ctype, raw = request(method, base_url, path, api_key, **kwargs)
    if not raw.strip():
        return None
    return json.loads(raw.decode("utf-8"))


def paginate(method: str, base_url: str, path: str, api_key: str,
             *, query: dict[str, Any] | None = None, max_pages: int = 50) -> list[Any]:
    """Fetch every item across FCL's cursor pagination.

    FCL list endpoints return ``{"items": [...], "next": "<cursor>|null"}``; the
    ``next`` value is passed back as ``?cursor=`` to fetch the following page.
    Follows the chain (capped at ``max_pages``) and returns the flattened items.
    """
    items: list[Any] = []
    cursor: Any = None
    for _ in range(max_pages):
        q = dict(query or {})
        if cursor:
            q["cursor"] = cursor
        payload = request_json(method, base_url, path, api_key, query=q)
        items.extend(extract_items(payload))
        cursor = payload.get("next") if isinstance(payload, dict) else None
        if not cursor:
            break
    return items


# --------------------------------------------------------------------------- #
# Response shaping
# --------------------------------------------------------------------------- #


def extract_items(payload: Any) -> list[Any]:
    """Return the list of records from a list response.

    FCL list endpoints return ``{"items": [...], "next": "<cursor>|null"}``; some
    may return a bare array. Handle both, plus an empty/None payload.
    """
    if payload is None:
        return []
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "data", "results"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def fasta_records_to_text(records: list[Any]) -> str:
    """Format the ``/fasta`` JSON array as FASTA text.

    The endpoint returns ``[{"sample_name", "length", "sequence"}, ...]`` — JSON,
    not a FASTA file — so we build the FASTA ourselves: a ``>`` header per record
    (name + length) with the sequence wrapped at 70 columns.
    """
    lines: list[str] = []
    for rec in records:
        name = getval(rec, "sample_name") or getval(rec, "name") or "sequence"
        length = getval(rec, "length")
        seq = getval(rec, "sequence") or ""
        lines.append(f">{name}" + (f" length={length}" if length is not None else ""))
        for i in range(0, len(seq), 70):
            lines.append(seq[i:i + 70])
    return ("\n".join(lines) + "\n") if lines else ""


def fmt_gbp_p(pence: Any) -> str:
    """Render a ``*_gbp_p`` integer (pence) as ``£12.34``; pass through if not numeric."""
    if pence is None:
        return ""
    try:
        return f"£{int(pence) / 100:,.2f}"
    except (TypeError, ValueError):
        return str(pence)


def getval(obj: Any, key: str, default: Any = None) -> Any:
    """Read ``key`` from a dict (or return ``default``)."""
    return obj.get(key, default) if isinstance(obj, dict) else default


# --------------------------------------------------------------------------- #
# Geolocation / distance (for drop-off ranking)
# --------------------------------------------------------------------------- #


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two lat/lon points, in kilometres."""
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def geolocate_ip(timeout: int = 15) -> tuple[float, float, str]:
    """Return ``(lat, lon, label)`` for this machine's public IP via ipinfo.io.

    Raises :class:`FCLError` if the lookup fails or returns no coordinates. This
    is the only outbound call the skill makes that is not to the FCL API.
    """
    try:
        with urllib.request.urlopen("https://ipinfo.io/json", timeout=timeout) as resp:
            info = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - network/parse failures handled uniformly
        raise FCLError(0, f"IP geolocation failed: {exc}", "") from exc
    loc = info.get("loc", "")
    if "," not in loc:
        raise FCLError(0, "IP geolocation returned no coordinates", json.dumps(info))
    lat_s, lon_s = loc.split(",", 1)
    label = ", ".join(p for p in (info.get("city"), info.get("region"), info.get("country")) if p)
    return float(lat_s), float(lon_s), label or "your IP location"


def resolve_origin(near: str) -> tuple[float, float, str]:
    """Resolve a ``--near`` value to ``(lat, lon, label)``.

    ``"auto"`` geolocates this machine's IP; otherwise the value must be
    ``"LAT,LON"`` (e.g. ``"51.5085,-0.1257"``).
    """
    if near.strip().lower() == "auto":
        return geolocate_ip()
    parts = near.split(",")
    if len(parts) != 2:
        raise SystemExit("--near must be 'auto' or 'LAT,LON' (e.g. 51.5085,-0.1257)")
    try:
        return float(parts[0].strip()), float(parts[1].strip()), f"{parts[0].strip()},{parts[1].strip()}"
    except ValueError:
        raise SystemExit(f"--near coordinates not numeric: {near!r}")


def load_dropoff_coords() -> dict[str, dict[str, Any]]:
    """Load the curated id -> {name, city, lat, lon, type} drop-off coordinate table."""
    path = Path(__file__).resolve().parent / "dropoff_locations.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if isinstance(v, dict) and not k.startswith("_")}


def print_table(rows: list[dict[str, Any]], cols: list[str]) -> None:
    """Print a fixed-width table of ``rows`` restricted to ``cols`` to stdout."""
    if not rows:
        sys.stdout.write("(none)\n")
        return
    def cell(row: dict[str, Any], col: str) -> str:
        return "" if row.get(col) is None else str(row.get(col))
    widths = {c: max(len(c), max(len(cell(r, c)) for r in rows)) for c in cols}
    sys.stdout.write("  ".join(c.ljust(widths[c]) for c in cols) + "\n")
    sys.stdout.write("  ".join("-" * widths[c] for c in cols) + "\n")
    for row in rows:
        sys.stdout.write("  ".join(cell(row, c).ljust(widths[c]) for c in cols) + "\n")
