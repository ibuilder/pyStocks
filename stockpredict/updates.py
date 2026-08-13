"""Lightweight 'is there a newer release?' check against GitHub.

Best-effort and offline-safe: queries the latest-release tag, compares to the
running version, and returns download info if newer. Uses only the stdlib (no new
dependency for the packaged exe). Disable with STOCKPREDICT_NO_UPDATE_CHECK=1.
"""
from __future__ import annotations

import json
import os
import urllib.request

GITHUB_REPO = os.environ.get("STOCKPREDICT_REPO", "ibuilder/pyStocks")
_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
_RELEASES = f"https://github.com/{GITHUB_REPO}/releases/latest"
_ASSET = f"https://github.com/{GITHUB_REPO}/releases/latest/download/stockpredict.exe"


def _parse(v: str) -> tuple:
    """'v1.2.3' / '1.2.3-rc1' -> (1, 2, 3), tolerating junk."""
    core = str(v).lstrip("vV").split("-")[0].split("+")[0]
    out = []
    for part in core.split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out) or (0,)


def is_newer(latest: str, current: str) -> bool:
    return _parse(latest) > _parse(current)


def check_for_update(current_version: str, timeout: float = 4.0) -> dict | None:
    """Return {latest, url, download} if a newer release exists, else None."""
    if os.environ.get("STOCKPREDICT_NO_UPDATE_CHECK"):
        return None
    try:
        req = urllib.request.Request(
            _API, headers={"Accept": "application/vnd.github+json", "User-Agent": "stockpredict"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except Exception:
        return None
    tag = (data or {}).get("tag_name") or ""
    if tag and is_newer(tag, current_version):
        return {"latest": tag, "url": data.get("html_url") or _RELEASES, "download": _ASSET}
    return None
