"""Shared HTTP and RSS/Atom parsing helpers (stdlib XML only)."""

from __future__ import annotations

import email.utils
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import requests

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7",
}


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    return session


def fetch_text(session: requests.Session, url: str, timeout: int = 18) -> str:
    resp = session.get(url, timeout=timeout)
    resp.raise_for_status()
    if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def parse_rss_date(raw: str | None) -> str:
    if not raw:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    text = raw.strip()
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except Exception:
        pass
    # Try ISO-8601
    try:
        iso = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except Exception:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed_items(xml_text: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 or Atom XML into normalized dictionaries."""
    # Strip invalid control characters that occasionally break XML parsers
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", xml_text.strip())
    root = ET.fromstring(cleaned)
    root_name = _local_name(root.tag)
    items: list[dict[str, Any]] = []

    if root_name == "rss" or root_name == "rdf":
        nodes = [el for el in root.iter() if _local_name(el.tag) == "item"]
        for node in nodes:
            data: dict[str, Any] = {"categories": []}
            for child in node:
                name = _local_name(child.tag)
                text = "".join(child.itertext()).strip()
                if name == "title":
                    data["title"] = text
                elif name == "link":
                    data["link"] = text or child.attrib.get("href", "")
                elif name == "description" or name == "encoded":
                    if name == "description" or not data.get("description"):
                        data["description"] = text
                elif name == "pubdate" or name == "date":
                    data["published_at"] = parse_rss_date(text)
                elif name == "author" or name == "creator":
                    data["author"] = text
                elif name == "category" and text:
                    data["categories"].append(text)
            if data.get("title") and data.get("link"):
                items.append(data)
    elif root_name == "feed":
        for node in [el for el in root.iter() if _local_name(el.tag) == "entry"]:
            data = {"categories": []}
            for child in node:
                name = _local_name(child.tag)
                text = "".join(child.itertext()).strip()
                if name == "title":
                    data["title"] = text
                elif name == "link":
                    href = child.attrib.get("href", "")
                    rel = child.attrib.get("rel", "alternate")
                    if href and (rel == "alternate" or not data.get("link")):
                        data["link"] = href
                elif name in {"summary", "content"}:
                    if not data.get("description") or name == "summary":
                        data["description"] = text
                elif name in {"published", "updated"}:
                    if not data.get("published_at") or name == "published":
                        data["published_at"] = parse_rss_date(text)
                elif name == "author":
                    for sub in child:
                        if _local_name(sub.tag) == "name" and sub.text:
                            data["author"] = sub.text.strip()
                elif name == "category":
                    term = child.attrib.get("term") or text
                    if term:
                        data["categories"].append(term)
            if data.get("title") and data.get("link"):
                items.append(data)
    return items
