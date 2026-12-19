"""Generic RSS / Atom parser for LinkedIn, Indeed, Google Alerts, or custom feeds."""

from __future__ import annotations

import re
from typing import Any

import requests

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import fetch_text, parse_feed_items

SALARY_RE = re.compile(r"(\$\s*\d[\d,]*(?:\s*[-–]\s*\$?\s*\d[\d,]*)?|€\s*\d[\d,]*(?:\s*[-–]\s*€?\s*\d[\d,]*)?)", re.IGNORECASE)


def parse_custom_rss(xml_text: str, source_key: str = "linkedin", source_label: str = "RSS") -> list[Vacancy]:
    items = parse_feed_items(xml_text)
    vacancies: list[Vacancy] = []
    for item in items:
        raw_title = strip_html(item.get("title", ""), max_len=200)
        company = strip_html(item.get("author", ""), max_len=100)
        title = raw_title
        for sep in (" - ", " | ", " at ", " в "):
            if sep in raw_title and not company:
                left, right = raw_title.rsplit(sep, 1)
                if len(left) >= 4 and len(right) <= 60:
                    title, company = left.strip(), right.strip()
                    break
        summary = strip_html(item.get("description", ""), max_len=360)
        sal_m = SALARY_RE.search(f"{title} {summary}")
        vacancies.append(
            normalize_vacancy(
                source=source_key,
                source_label=source_label,
                title=title,
                company=company,
                url=item["link"],
                salary=sal_m.group(1).strip() if sal_m else "",
                summary=summary,
                published_at=item.get("published_at", ""),
            )
        )
    return vacancies


def fetch_custom_rss(session: requests.Session, cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    if not cfg.get("enabled", True):
        return [], {"status": "disabled", "count": 0}
    feeds = [f for f in (cfg.get("feeds") or []) if f.get("enabled") and f.get("url")]
    if not feeds:
        return [], {"status": "skipped", "count": 0, "note": "Немає активних RSS-посилань (LinkedIn/Indeed)"}

    results: list[Vacancy] = []
    errors: list[str] = []
    for feed in feeds:
        url = feed["url"].strip()
        label = feed.get("name") or "RSS"
        key = (feed.get("source") or "rss").lower()
        try:
            text = fetch_text(session, url)
            results.extend(parse_custom_rss(text, source_key=key, source_label=label))
        except Exception as exc:
            errors.append(f"{label}: {exc}")

    if results:
        return results, {"status": "ok", "count": len(results), "note": "; ".join(errors) if errors else ""}
    return [], {"status": "error", "count": 0, "note": "; ".join(errors) or "Порожня відповідь"}
