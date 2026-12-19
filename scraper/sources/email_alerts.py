"""Optional IMAP reader for LinkedIn / Indeed job alert emails (stdlib imaplib)."""

from __future__ import annotations

import email
import imaplib
import os
import re
from email.header import decode_header
from typing import Any

from ..models import Vacancy, normalize_vacancy, strip_html
from .common import parse_rss_date

LINKEDIN_JOB_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/(?:comm/)?jobs/view/(\d+)[^\s\"'<>]*")
INDEED_JOB_RE = re.compile(r"https?://(?:[a-z]{2}\.)?indeed\.com/(?:rc/clk|viewjob)\?[^\s\"'<>]+")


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
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype in {"text/html", "text/plain"}:
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return ""


def fetch_email_alerts(cfg: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    if not cfg.get("enabled", False):
        return [], {"status": "disabled", "count": 0}

    host = os.environ.get("IMAP_HOST", "").strip()
    user = os.environ.get("IMAP_USER", "").strip()
    password = os.environ.get("IMAP_PASSWORD", "").strip()
    if not (host and user and password):
        return [], {"status": "skipped", "count": 0, "note": "Не задано IMAP_HOST / IMAP_USER / IMAP_PASSWORD"}

    senders = [s.lower() for s in (cfg.get("senders") or ["jobalerts-noreply@linkedin.com", "alert@indeed.com"])]
    max_emails = int(cfg.get("max_emails") or 20)
    vacancies: list[Vacancy] = []
    seen_urls: set[str] = set()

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
                sender = _decode_str(msg.get("From", "")).lower()
                if senders and not any(s in sender for s in senders):
                    continue
                subject = _decode_str(msg.get("Subject", ""))
                pub_at = parse_rss_date(msg.get("Date"))
                body = _extract_body(msg)

                if "linkedin" in sender:
                    for m in LINKEDIN_JOB_RE.finditer(body):
                        job_id = m.group(1)
                        url = f"https://www.linkedin.com/jobs/view/{job_id}/"
                        if url in seen_urls:
                            continue
                        seen_urls.add(url)
                        vacancies.append(
                            normalize_vacancy(
                                source="linkedin",
                                source_label="LinkedIn",
                                title=strip_html(subject, max_len=140) or f"LinkedIn QA #{job_id}",
                                company="LinkedIn Alert",
                                url=url,
                                summary="Із листа сповіщень LinkedIn Job Alerts",
                                published_at=pub_at,
                            )
                        )
                elif "indeed" in sender:
                    for m in INDEED_JOB_RE.finditer(body):
                        url = m.group(0)
                        if url in seen_urls:
                            continue
                        seen_urls.add(url)
                        vacancies.append(
                            normalize_vacancy(
                                source="indeed",
                                source_label="Indeed",
                                title=strip_html(subject, max_len=140) or "Indeed Job Alert",
                                company="Indeed Alert",
                                url=url,
                                summary="Із листа сповіщень Indeed Alerts",
                                published_at=pub_at,
                            )
                        )
    except Exception as exc:
        return [], {"status": "error", "count": 0, "note": str(exc)}

    return vacancies, {"status": "ok", "count": len(vacancies), "note": ""}
