"""Robota.ua scraper (public JSON endpoint with HTML fallback)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

import requests

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import fetch_text, parse_rss_date

API_URL = "https://api.robota.ua/vacancy/search"
ALT_LINK_RE = re.compile(r'<a[^>]*href="([^"]*company\d+/vacancy\d+[^"]*)"[^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)


def _format_salary(doc: dict[str, Any]) -> str:
    sal_from = doc.get("salaryFrom") or 0
    sal_to = doc.get("salaryTo") or 0
    sal = doc.get("salary") or 0
    if sal_from and sal_to:
        return f"{sal_from}–{sal_to} грн"
    if sal_from:
        return f"від {sal_from} грн"
    if sal_to:
        return f"до {sal_to} грн"
    if sal:
        return f"{sal} грн"
    return ""


def parse_robotaua_json(payload: dict[str, Any]) -> list[Vacancy]:
    docs = payload.get("documents") or []
    vacancies: list[Vacancy] = []
    for doc in docs:
        vid = doc.get("id")
        company_id = doc.get("notebookId") or doc.get("companyId") or ""
        title = doc.get("name") or ""
        if not title or not vid:
            continue
        url = f"https://robota.ua/company{company_id}/vacancy{vid}" if company_id else f"https://robota.ua/vacancy/{vid}"
        city = doc.get("cityName") or ""
        schedule_ids = doc.get("schedules") or []
        is_remote = any(
            isinstance(s, dict) and "віддален" in str(s.get("name", "")).lower()
            for s in schedule_ids
        ) or ("віддален" in str(doc.get("shortDescription", "")).lower())
        vacancies.append(
            normalize_vacancy(
                source="robotaua",
                source_label="Robota.ua",
                title=title,
                company=doc.get("companyName") or "",
                url=url,
                location=city or ("Remote" if is_remote else "Україна"),
                salary=_format_salary(doc),
                summary=doc.get("shortDescription") or "",
                published_at=parse_rss_date(doc.get("date")),
                remote=True if is_remote else None,
            )
        )
    return vacancies


def parse_robotaua_html(html_text: str, base_url: str = "https://robota.ua") -> list[Vacancy]:
    vacancies: list[Vacancy] = []
    seen: set[str] = set()
    for href, raw_title in ALT_LINK_RE.findall(html_text):
        title = strip_html(raw_title, max_len=160)
        if len(title) < 4:
            continue
        url = urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        vacancies.append(
            normalize_vacancy(
                source="robotaua",
                source_label="Robota.ua",
                title=title,
                url=url,
            )
        )
    return vacancies


def fetch_robotaua(session: requests.Session, cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    if not cfg.get("enabled", True):
        return [], {"status": "disabled", "count": 0}
    results: list[Vacancy] = []
    errors: list[str] = []
    keywords = cfg.get("keywords") or ["QA Engineer"]
    city_id = cfg.get("city_id", 1)

    for kw in keywords:
        try:
            params: dict[str, Any] = {"keyWords": kw, "count": 25}
            if city_id and not cfg.get("include_remote", True):
                params["cityId"] = city_id
            resp = session.get(API_URL, params=params, timeout=18)
            resp.raise_for_status()
            payload = resp.json()
            results.extend(parse_robotaua_json(payload))
        except Exception as exc:
            errors.append(f"API '{kw}': {exc}")

    if not results:
        try:
            html_text = fetch_text(session, "https://robota.ua/zapros/qa/ukraine")
            results.extend(parse_robotaua_html(html_text))
        except Exception as exc:
            errors.append(f"HTML fallback: {exc}")

    if results:
        return results, {"status": "ok", "count": len(results), "note": "; ".join(errors) if errors else ""}
    joined = "; ".join(errors)
    if "403" in joined:
        return [], {
            "status": "blocked",
            "count": 0,
            "note": "Robota.ua блокує прямі запити з серверів GitHub (403). Увімкни підписку на листи Robota.ua через Email Alerts (IMAP) — працюватиме стабільно 24/7.",
        }
    return [], {"status": "error", "count": 0, "note": joined or "Порожня відповідь"}
