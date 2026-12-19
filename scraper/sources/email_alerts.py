"""Official IMAP reader for job alert emails (Work.ua, Robota.ua, LinkedIn, Indeed)."""

from __future__ import annotations

import email
import imaplib
import os
import re
from email.header import decode_header
from typing import Any

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import parse_rss_date

ANCHOR_RE = re.compile(r'<a[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.DOTALL | re.IGNORECASE)
LINKEDIN_JOB_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/(?:comm/)?jobs/view/(\d+)[^\s\"'<>]*", re.IGNORECASE)
INDEED_JOB_RE = re.compile(r"https?://(?:[a-z]{2}\.)?indeed\.com/(?:rc/clk|viewjob)\?[^\s\"'<>]+", re.IGNORECASE)
WORKUA_JOB_RE = re.compile(r"https?://(?:www\.)?work\.ua/jobs/(\d+)/?", re.IGNORECASE)
ROBOTAUA_JOB_RE = re.compile(
    r"https?://(?:www\.)?(?:robota|rabota)\.ua/(?:company\d+/vacancy\d+|vacancy/\d+)[^\s\"'<>]*",
    re.IGNORECASE,
)

GENERIC_LINK_LABELS = {
    "переглянути",
    "відкрити",
    "детальніше",
    "відгукнутися",
    "view job",
    "apply",
    "see job",
    "подробнее",
    "откликнуться",
}


def _decode_str(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out: list[str] = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(chunk)
    return "".join(out)


def _extract_body(msg: email.message.Message) -> str:
    html_parts: list[str] = []
    text_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            decoded = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/html":
                html_parts.append(decoded)
            elif ctype == "text/plain":
                text_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                text_parts.append(decoded)
    return "\n".join(html_parts or text_parts)


def _collect_anchor_titles(body: str) -> dict[str, str]:
    titles: dict[str, str] = {}
    for href, raw_label in ANCHOR_RE.findall(body):
        label = strip_html(raw_label, max_len=160).strip()
        if len(label) < 4 or label.lower() in GENERIC_LINK_LABELS:
            continue
        prev = titles.get(href, "")
        if len(label) > len(prev):
            titles[href] = label
    return titles


def parse_alert_email(sender: str, subject: str, body: str, pub_at: str) -> list[Vacancy]:
    sender_l = sender.lower()
    clean_subject = strip_html(subject, max_len=140)
    anchor_titles = _collect_anchor_titles(body)
    found: list[Vacancy] = []
    seen_urls: set[str] = set()

    def _title_for(raw_url: str, fallback: str) -> str:
        for href, label in anchor_titles.items():
            if raw_url in href or href in raw_url:
                return label
        return fallback

    if "work.ua" in sender_l or WORKUA_JOB_RE.search(body):
        for m in WORKUA_JOB_RE.finditer(body):
            raw_url = m.group(0)
            job_id = m.group(1)
            url = f"https://www.work.ua/jobs/{job_id}"
            if url in seen_urls:
                continue
            seen_urls.add(url)
            found.append(
                normalize_vacancy(
                    source="workua",
                    source_label="Work.ua",
                    title=_title_for(raw_url, clean_subject or f"Work.ua #{job_id}"),
                    company="Work.ua Alert",
                    url=url,
                    summary="Із офіційного email-сповіщення Work.ua",
                    published_at=pub_at,
                )
            )

    if "robota.ua" in sender_l or "rabota.ua" in sender_l or ROBOTAUA_JOB_RE.search(body):
        for m in ROBOTAUA_JOB_RE.finditer(body):
            raw_url = m.group(0).split("?", 1)[0].replace("rabota.ua", "robota.ua")
            if raw_url in seen_urls:
                continue
            seen_urls.add(raw_url)
            found.append(
                normalize_vacancy(
                    source="robotaua",
                    source_label="Robota.ua",
                    title=_title_for(m.group(0), clean_subject or "Robota.ua вакансія"),
                    company="Robota.ua Alert",
                    url=raw_url,
                    summary="Із офіційного email-сповіщення Robota.ua",
                    published_at=pub_at,
                )
            )

    if "linkedin" in sender_l:
        for m in LINKEDIN_JOB_RE.finditer(body):
            job_id = m.group(1)
            url = f"https://www.linkedin.com/jobs/view/{job_id}/"
            if url in seen_urls:
                continue
            seen_urls.add(url)
            found.append(
                normalize_vacancy(
                    source="linkedin",
                    source_label="LinkedIn",
                    title=_title_for(m.group(0), clean_subject or f"LinkedIn QA #{job_id}"),
                    company="LinkedIn Alert",
                    url=url,
                    summary="Із офіційного email-сповіщення LinkedIn Job Alerts",
                    published_at=pub_at,
                )
            )

    if "indeed" in sender_l:
        for m in INDEED_JOB_RE.finditer(body):
            raw_url = m.group(0)
            if raw_url in seen_urls:
                continue
            seen_urls.add(raw_url)
            found.append(
                normalize_vacancy(
                    source="indeed",
                    source_label="Indeed",
                    title=_title_for(raw_url, clean_subject or "Indeed Job Alert"),
                    company="Indeed Alert",
                    url=raw_url,
                    summary="Із офіційного email-сповіщення Indeed Alerts",
                    published_at=pub_at,
                )
            )

    return found


def fetch_email_alerts(cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    host = os.environ.get("IMAP_HOST", "").strip()
    user = os.environ.get("IMAP_USER", "").strip()
    password = os.environ.get("IMAP_PASSWORD", "").strip()
    # Auto-activate whenever credentials are configured in GitHub Secrets
    if not cfg.get("enabled", False) and not (host and user and password):
        return [], {"status": "disabled", "count": 0}
    if not (host and user and password):
        return [], {"status": "skipped", "count": 0, "note": "Не задано IMAP_HOST / IMAP_USER / IMAP_PASSWORD"}

    senders = [
        s.lower()
        for s in (
            cfg.get("senders")
            or [
                "work.ua",
                "robota.ua",
                "rabota.ua",
                "jobalerts-noreply@linkedin.com",
                "alert@indeed.com",
            ]
        )
    ]
    max_emails = int(cfg.get("max_emails") or 30)
    vacancies: list[Vacancy] = []

    try:
        with imaplib.IMAP4_SSL(host) as mail:
            mail.login(user, password)
            mail.select("INBOX")
            _, data = mail.search(None, "ALL")
            ids = (data[0] or b"").split()[-max_emails:]
            for msg_id in reversed(ids):
                _, msg_data = mail.fetch(msg_id, "(RFC822)")
                if not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                sender = _decode_str(msg.get("From", ""))
                sender_l = sender.lower()
                if senders and not any(s in sender_l for s in senders):
                    continue
                subject = _decode_str(msg.get("Subject", ""))
                pub_at = parse_rss_date(msg.get("Date"))
                body = _extract_body(msg)
                vacancies.extend(parse_alert_email(sender, subject, body, pub_at))
    except Exception as exc:
        return [], {"status": "error", "count": 0, "note": str(exc)}

    return vacancies, {"status": "ok", "count": len(vacancies), "note": ""}
