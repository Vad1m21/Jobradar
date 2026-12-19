"""Work.ua HTML search parser (stdlib regex/HTML)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

import requests

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import fetch_text

CARD_RE = re.compile(
    r'<div[^>]*class="[^"]*job-link[^"]*"[^>]*>(.*?)(?=<div[^>]*class="[^"]*job-link[^"]*"|</section|<nav[^>]*aria-label="Pagination"|$)',
    re.DOTALL | re.IGNORECASE,
)
JOB_LINK_RE = re.compile(r'<h2[^>]*>.*?<a[^>]*href="(/jobs/\d+/?)"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
SALARY_RE = re.compile(r'(\d[\d\s\u00a0]*(?:[-–]\s*\d[\d\s\u00a0]*)?\s*(?:грн|₴|\$|USD|€))', re.IGNORECASE)
COMPANY_RE = re.compile(r'<span[^>]*class="[^"]*strong-600[^"]*"[^>]*>(.*?)</span>', re.DOTALL | re.IGNORECASE)
DESC_RE = re.compile(r'<p[^>]*class="[^"]*ellipsis[^"]*"[^>]*>(.*?)</p>', re.DOTALL | re.IGNORECASE)


def parse_workua_html(html_text: str, default_location: str = "", base_url: str = "https://www.work.ua") -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    seen_urls: set[str] = set()

    for block in CARD_RE.findall(html_text):
        m = JOB_LINK_RE.search(block)
        if not m:
            continue
        href, raw_title = m.group(1), m.group(2)
        url = urljoin(base_url, href)
        if url in seen_urls:
            continue
        seen_urls.add(url)

        comp_m = COMPANY_RE.search(block)
        desc_m = DESC_RE.search(block)
        plain = strip_html(block, max_len=500)
        sal_m = SALARY_RE.search(plain)

        location = default_location
        if "дистанційн" in plain.lower() or "remote" in plain.lower() or "віддален" in plain.lower():
            location = "Remote" if not default_location else f"{default_location}, Remote"
        elif "київ" in plain.lower():
            location = "Київ"

        vacancies.append(
            normalize_vacancy(
                source="workua",
                source_label="Work.ua",
                title=strip_html(raw_title, max_len=180),
                company=strip_html(comp_m.group(1), max_len=100) if comp_m else "",
                url=url,
                location=location,
                salary=sal_m.group(1).strip() if sal_m else "",
                summary=strip_html(desc_m.group(1), max_len=320) if desc_m else plain[:260],
            )
        )
    return vacancies


def fetch_workua(session: requests.Session, cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    if not cfg.get("enabled", True):
        return [], {"status": "disabled", "count": 0}
    results: list[Vacancy] = []
    errors: list[str] = []

    for url in cfg.get("urls") or []:
        default_loc = "Remote" if "remote" in url.lower() else ("Київ" if "kyiv" in url.lower() else "")
        try:
            text = fetch_text(session, url)
            parsed = parse_workua_html(text, default_location=default_loc)
            results.extend(parsed)
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    if results:
        return results, {"status": "ok", "count": len(results), "note": "; ".join(errors) if errors else ""}
    joined = "; ".join(errors)
    if "403" in joined:
        return [], {
            "status": "blocked",
            "count": 0,
            "note": "Work.ua блокує прямі запити з серверів GitHub (403). Увімкни підписку на листи Work.ua через Email Alerts (IMAP) — працюватиме стабільно 24/7.",
        }
    return [], {"status": "error", "count": 0, "note": joined or "Не знайдено карток"}
