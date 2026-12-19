"""Djinni.co scraper (RSS primary, HTML fallback)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

import requests

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import fetch_text, parse_feed_items

SALARY_RE = re.compile(r"(\$\s*\d[\d\s]*(?:[-–]\s*\$?\s*\d[\d\s]*)?|\d[\d\s]*\s*USD|від\s*\$?\d[\d\s]*|до\s*\$?\d[\d\s]*)", re.IGNORECASE)
CARD_RE = re.compile(r'<li[^>]*id="job-item-\d+"[^>]*>(.*?)</li>', re.DOTALL | re.IGNORECASE)
TITLE_LINK_RE = re.compile(r'<a[^>]*class="[^"]*job-item__title-link[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
ALT_LINK_RE = re.compile(r'<a[^>]*href="(/jobs/\d+[^"]*)"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
COMPANY_RE = re.compile(r'<a[^>]*class="[^"]*text-body[^"]*"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
SALARY_SPAN_RE = re.compile(r'<span[^>]*class="[^"]*public-salary-item[^"]*"[^>]*>(.*?)</span>', re.DOTALL | re.IGNORECASE)


def _split_title_company(raw_title: str) -> tuple[str, str]:
    clean = strip_html(raw_title, max_len=200)
    for sep in (" — ", " | ", " at ", " в "):
        if sep in clean:
            left, right = clean.rsplit(sep, 1)
            if len(left) >= 4 and 2 <= len(right) <= 60:
                return left.strip(), right.strip()
    return clean, ""


def parse_djinni_rss(xml_text: str) -> list[Vacancy]:
    items = parse_feed_items(xml_text)
    vacancies: list[Vacancy] = []
    for item in items:
        title, company = _split_title_company(item.get("title", ""))
        desc = item.get("description", "")
        plain_desc = strip_html(desc, max_len=400)
        sal_m = SALARY_RE.search(f"{title} {plain_desc}")
        salary = sal_m.group(1).strip() if sal_m else ""
        if not company and item.get("author"):
            company = strip_html(item["author"], max_len=80)
        vacancies.append(
            normalize_vacancy(
                source="djinni",
                source_label="Djinni",
                title=title,
                company=company,
                url=item["link"],
                salary=salary,
                summary=plain_desc,
                published_at=item.get("published_at", ""),
            )
        )
    return vacancies


def parse_djinni_html(html_text: str, base_url: str = "https://djinni.co") -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    seen_urls: set[str] = set()
    blocks = CARD_RE.findall(html_text)
    if not blocks:
        # Fallback: extract job links directly
        for href, raw_title in ALT_LINK_RE.findall(html_text):
            title = strip_html(raw_title, max_len=160)
            if len(title) < 4:
                continue
            url = urljoin(base_url, href)
            if url in seen_urls:
                continue
            seen_urls.add(url)
            vacancies.append(
                normalize_vacancy(
                    source="djinni",
                    source_label="Djinni",
                    title=title,
                    url=url,
                )
            )
        return vacancies

    for block in blocks:
        m = TITLE_LINK_RE.search(block) or ALT_LINK_RE.search(block)
        if not m:
            continue
        href, raw_title = m.group(1), m.group(2)
        url = urljoin(base_url, href)
        if url in seen_urls:
            continue
        seen_urls.add(url)
        comp_m = COMPANY_RE.search(block)
        sal_m = SALARY_SPAN_RE.search(block) or SALARY_RE.search(strip_html(block, max_len=500))
        summary = strip_html(block, max_len=320)
        vacancies.append(
            normalize_vacancy(
                source="djinni",
                source_label="Djinni",
                title=strip_html(raw_title, max_len=180),
                company=strip_html(comp_m.group(1), max_len=100) if comp_m else "",
                url=url,
                salary=strip_html(sal_m.group(1), max_len=60) if sal_m else "",
                summary=summary,
            )
        )
    return vacancies


def fetch_djinni(session: requests.Session, cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    if not cfg.get("enabled", True):
        return [], {"status": "disabled", "count": 0}
    results: list[Vacancy] = []
    errors: list[str] = []

    for url in cfg.get("rss_urls") or []:
        try:
            text = fetch_text(session, url)
            results.extend(parse_djinni_rss(text))
        except Exception as exc:
            errors.append(f"RSS {url}: {exc}")

    if not results:
        for url in cfg.get("html_urls") or []:
            try:
                text = fetch_text(session, url)
                results.extend(parse_djinni_html(text))
            except Exception as exc:
                errors.append(f"HTML {url}: {exc}")

    if results:
        return results, {"status": "ok", "count": len(results), "note": "; ".join(errors) if errors else ""}
    return [], {"status": "error", "count": 0, "note": "; ".join(errors) or "Порожня відповідь"}
