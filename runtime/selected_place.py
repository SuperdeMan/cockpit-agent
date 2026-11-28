"""One explicitly numbered place from the current session's last displayed list."""
from __future__ import annotations

import re

from runtime.cntime import cn_int
from runtime.external_text import plain_name


META_KEY = "focus_selected_destination"
_GO_TO = re.compile(r"(?:就去|去|带我去|导航去|导航到)\s*第\s*([一二两三四五六七八九十\d]{1,3})\s*(?:家|个|处)(?:吧)?[。！!]?\s*")


def selection_number(text: str) -> int:
    match = _GO_TO.fullmatch((text or "").strip())
    return (cn_int(match[1]) or 0) if match else 0


def place_point(item: dict | None, index: int) -> dict | None:
    if not index or not isinstance(item, dict) or not plain_name(item.get("name")):
        return None
    try:
        lat, lng = float(item["lat"]), float(item["lng"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if (isinstance(item["lat"], bool) or isinstance(item["lng"], bool)
            or not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat, lng) == (0, 0)):
        return None
    return {"index": index, "name": item["name"], "lat": lat, "lng": lng}
