"""DOU (jobs.dou.ua) scraper (RSS primary, HTML fallback)."""

from __future__ import annotations

import re
from typing import Any

import requests

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import fetch_text, parse_feed_items

SALARY_RE = re.compile(r"(\$\s*\d[\d\s]*(?:[-–]\s*\$?\s*\d[\d\s]*)?|до\s*\$\d[\d\s]*|від\s*\$\d[\d\s]*)", re.IGNORECASE)
CARD_RE = re.compile(r'<li[^>]*class="[^"]*l-vacancy[^"]*"[^>]*>(.*?)</li>', re.DOTALL | re.IGNORECASE)
LINK_RE = re.compile(r'<a[^>]*class="[^"]*vt[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
COMPANY_RE = re.compile(r'<a[^>]*class="[^"]*company[^"]*"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
CITY_RE = re.compile(r'<span[^>]*class="[^"]*cities[^"]*"[^>]*>(.*?)</span>', re.DOTALL | re.IGNORECASE)
SAL_SPAN_RE = re.compile(r'<span[^>]*class="[^"]*salary[^"]*"[^>]*>(.*?)</span>', re.DOTALL | re.IGNORECASE)
DESC_RE = re.compile(r'<div[^>]*class="[^"]*sh-info[^"]*"[^>]*>(.*?)</div>', re.DOTALL | re.IGNORECASE)


def _parse_dou_title(raw_title: str) -> tuple[str, str, str, str]:
    """DOU RSS title often looks like: 'QA Engineer в Acme, $2000–3000, Київ, віддалено'."""
    clean = strip_html(raw_title, max_len=240)
    salary = ""
    location = ""
    company = ""

    sal_m = SALARY_RE.search(clean)
    if sal_m:
        salary = sal_m.group(1).strip()

    parts = [p.strip() for p in clean.split(",")]
    head = parts[0]
    if len(parts) > 1:
        loc_parts = [p for p in parts[1:] if not SALARY_RE.search(p)]
        location = ", ".join(loc_parts)

    m = re.match(r"^(.*?)\s+(?:в|at|in)\s+(.+)$", head, flags=re.IGNORECASE)
    if m:
        title, company = m.group(1).strip(), m.group(2).strip()
    else:
        title = head
    return title, company, salary, location


def parse_dou_rss(xml_text: str) -> list[Vacancy]:
    items = parse_feed_items(xml_text)
    vacancies: list[Vacancy] = []
    for item in items:
        title, company, salary, location = _parse_dou_title(item.get("title", ""))
        summary = strip_html(item.get("description", ""), max_len=360)
        vacancies.append(
            normalize_vacancy(
                source="dou",
                source_label="DOU",
                title=title,
                company=company,
                url=item["link"],
                location=location,
                salary=salary,
                summary=summary,
                published_at=item.get("published_at", ""),
            )
        )
    return vacancies


def parse_dou_html(html_text: str) -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    for block in CARD_RE.findall(html_text):
        m = LINK_RE.search(block)
        if not m:
            continue
        url, raw_title = m.group(1), m.group(2)
        comp_m = COMPANY_RE.search(block)
        city_m = CITY_RE.search(block)
        sal_m = SAL_SPAN_RE.search(block)
        desc_m = DESC_RE.search(block)
        vacancies.append(
            normalize_vacancy(
                source="dou",
                source_label="DOU",
                title=strip_html(raw_title, max_len=180),
                company=strip_html(comp_m.group(1), max_len=100) if comp_m else "",
                url=url,
                location=strip_html(city_m.group(1), max_len=100) if city_m else "",
                salary=strip_html(sal_m.group(1), max_len=60) if sal_m else "",
                summary=strip_html(desc_m.group(1), max_len=340) if desc_m else "",
            )
        )
    return vacancies


def fetch_dou(session: requests.Session, cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    if not cfg.get("enabled", True):
        return [], {"status": "disabled", "count": 0}
    results: list[Vacancy] = []
    errors: list[str] = []

    for url in cfg.get("rss_urls") or []:
        try:
            text = fetch_text(session, url)
            results.extend(parse_dou_rss(text))
        except Exception as exc:
            errors.append(f"RSS {url}: {exc}")

    if not results:
        for url in cfg.get("html_urls") or []:
            try:
                text = fetch_text(session, url)
                results.extend(parse_dou_html(text))
            except Exception as exc:
                errors.append(f"HTML {url}: {exc}")

    if results:
        return results, {"status": "ok", "count": len(results), "note": "; ".join(errors) if errors else ""}
    return [], {"status": "error", "count": 0, "note": "; ".join(errors) or "Порожня відповідь"}
