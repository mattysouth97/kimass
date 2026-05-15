"""Figma REST API wrapper (read-mostly).

Reads FIGMA_ACCESS_TOKEN from the environment.
All requests use X-Figma-Token header auth (not Bearer).
Timeout: 30s on every request.
"""

import os
import re

import requests

_FIGMA_TOKEN_RE = re.compile(r"\bfigd_[A-Za-z0-9_-]+")
_URL_RE = re.compile(r"https?://\S+")
_BASE = "https://api.figma.com"


def _token() -> str:
    t = os.environ.get("FIGMA_ACCESS_TOKEN", "")
    if not t:
        raise RuntimeError("FIGMA_ACCESS_TOKEN가 .env에 설정되지 않았습니다.")
    return t


def _headers() -> dict:
    return {"X-Figma-Token": _token()}


def _sanitize_error(msg: str) -> str:
    """Strip Figma PATs and URLs from error messages."""
    msg = _FIGMA_TOKEN_RE.sub("[token-redacted]", str(msg))
    msg = _URL_RE.sub("[url-redacted]", msg)
    return msg


def _raise_for_status(resp: requests.Response) -> None:
    if resp.status_code == 200:
        return
    body = _sanitize_error(resp.text[:400])
    raise RuntimeError(f"Figma API {resp.status_code}: {body}")


def get_file(file_key: str, *, depth: int | None = None) -> dict:
    """GET /v1/files/{key} — returns the file's document tree."""
    params: dict = {}
    if depth is not None:
        params["depth"] = depth
    resp = requests.get(
        f"{_BASE}/v1/files/{file_key}",
        headers=_headers(),
        params=params,
        timeout=30,
    )
    _raise_for_status(resp)
    return resp.json()


def get_nodes(file_key: str, node_ids: list[str]) -> dict:
    """GET /v1/files/{key}/nodes?ids=... — focused subset of nodes."""
    resp = requests.get(
        f"{_BASE}/v1/files/{file_key}/nodes",
        headers=_headers(),
        params={"ids": ",".join(node_ids)},
        timeout=30,
    )
    _raise_for_status(resp)
    return resp.json()


def get_image_urls(
    file_key: str,
    node_ids: list[str],
    *,
    scale: float = 1.0,
    format: str = "png",
) -> dict[str, str]:
    """GET /v1/images/{key}?ids=...&scale=...&format=... — {node_id: url}."""
    resp = requests.get(
        f"{_BASE}/v1/images/{file_key}",
        headers=_headers(),
        params={"ids": ",".join(node_ids), "scale": scale, "format": format},
        timeout=30,
    )
    _raise_for_status(resp)
    return resp.json().get("images", {})


def get_team_components(team_id: str) -> list[dict]:
    """GET /v1/teams/{team_id}/components — published component list."""
    resp = requests.get(
        f"{_BASE}/v1/teams/{team_id}/components",
        headers=_headers(),
        timeout=30,
    )
    _raise_for_status(resp)
    return resp.json().get("meta", {}).get("components", [])


def post_comment(
    file_key: str,
    message: str,
    node_id: str | None = None,
) -> dict:
    """POST /v1/files/{key}/comments — add a comment, optionally anchored."""
    body: dict = {"message": message}
    if node_id is not None:
        body["client_meta"] = {"node_id": node_id}
    resp = requests.post(
        f"{_BASE}/v1/files/{file_key}/comments",
        headers=_headers(),
        json=body,
        timeout=30,
    )
    _raise_for_status(resp)
    return resp.json()
