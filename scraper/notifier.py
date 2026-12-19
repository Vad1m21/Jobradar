"""Push notification dispatcher: ntfy.sh (Android), Web Push (VAPID/PWA), and optional Telegram."""

from __future__ import annotations

import json
import os
from typing import Any

import requests

from .models import Vacancy


def format_notification(v: Vacancy) -> tuple[str, str]:
    salary_part = f" • {v.salary}" if v.salary else ""
    remote_part = " • Remote" if v.remote else (f" • {v.location}" if v.location else "")
    title = f"[{v.source_label}] {v.title}"
    body_lines = [
        f"{v.company}{salary_part}{remote_part}",
        f"Збіг: {v.match_score}%" + (f" · {', '.join(v.matched_tags[:4])}" if v.matched_tags else ""),
    ]
    if v.summary:
        body_lines.append(v.summary[:160])
    return title[:120], "\n".join(body_lines)


def send_ntfy(
    vacancies: list[Vacancy],
    cfg: dict[str, Any],
    app_url: str = "",
) -> dict[str, Any]:
    if not cfg.get("enabled", True):
        return {"status": "disabled", "sent": 0}
    env_key = cfg.get("topic_env") or "NTFY_TOPIC"
    topic = (os.environ.get(env_key) or cfg.get("default_topic") or "").strip()
    if not topic:
        return {"status": "skipped", "sent": 0, "note": f"Не задано {env_key}"}
    # Allow full ntfy URL if accidentally pasted in secret
    if "/" in topic:
        topic = topic.rstrip("/").rsplit("/", 1)[-1].strip()

    server = (cfg.get("server") or "https://ntfy.sh").rstrip("/") + "/"
    priority_map = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}
    prio = priority_map.get(str(cfg.get("priority", "high")).lower(), 4)

    sent = 0
    errors: list[str] = []
    for v in vacancies:
        title, message = format_notification(v)
        actions = [{"action": "view", "label": "Відкрити вакансію", "url": v.url}]
        if app_url:
            actions.append({"action": "view", "label": "Відкрити Job Radar", "url": app_url})
        payload = {
            "topic": topic,
            "title": title,
            "message": message,
            "priority": prio,
            "tags": ["briefcase", v.source],
            "click": v.url,
            "actions": actions,
        }
        try:
            resp = requests.post(server, json=payload, timeout=12)
            resp.raise_for_status()
            sent += 1
        except Exception as exc:
            errors.append(str(exc))

    return {
        "status": "ok" if sent or not errors else "error",
        "sent": sent,
        "note": "; ".join(errors[:3]),
    }


def send_web_push(
    vacancies: list[Vacancy],
    cfg: dict[str, Any],
    app_url: str = "",
) -> dict[str, Any]:
    if not cfg.get("enabled", True):
        return {"status": "disabled", "sent": 0}
    private_key = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    subs_raw = os.environ.get("PUSH_SUBSCRIPTIONS", "").strip()
    subject = os.environ.get("VAPID_SUBJECT", "mailto:job-radar@example.com").strip()
    if not (private_key and subs_raw):
        return {"status": "skipped", "sent": 0, "note": "Не задано VAPID_PRIVATE_KEY / PUSH_SUBSCRIPTIONS"}

    try:
        from pywebpush import webpush  # type: ignore
    except ImportError:
        return {"status": "skipped", "sent": 0, "note": "Пакет pywebpush не встановлено"}

    try:
        subscriptions = json.loads(subs_raw)
        if isinstance(subscriptions, dict):
            subscriptions = [subscriptions]
    except Exception as exc:
        return {"status": "error", "sent": 0, "note": f"Невірний JSON PUSH_SUBSCRIPTIONS: {exc}"}

    sent = 0
    errors: list[str] = []
    for v in vacancies:
        title, body = format_notification(v)
        data = json.dumps(
            {
                "title": title,
                "body": body,
                "url": v.url,
                "appUrl": app_url,
                "tag": f"job-{v.id}",
                "source": v.source_label,
                "score": v.match_score,
            },
            ensure_ascii=False,
        )
        for sub in subscriptions:
            try:
                webpush(
                    subscription_info=sub,
                    data=data,
                    vapid_private_key=private_key,
                    vapid_claims={"sub": subject},
                )
                sent += 1
            except Exception as exc:
                errors.append(str(exc))

    return {
        "status": "ok" if sent or not errors else "error",
        "sent": sent,
        "note": "; ".join(errors[:3]),
    }


def send_telegram(vacancies: list[Vacancy], cfg: dict[str, Any]) -> dict[str, Any]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not cfg.get("enabled", False) and not (token and chat_id):
        return {"status": "disabled", "sent": 0}
    if not (token and chat_id):
        return {"status": "skipped", "sent": 0, "note": "Не задано TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID"}

    api = f"https://api.telegram.org/bot{token}/sendMessage"
    sent = 0
    errors: list[str] = []
    for v in vacancies:
        title, body = format_notification(v)
        text = f"<b>{_escape_html(title)}</b>\n{_escape_html(body)}\n\n<a href=\"{_escape_html(v.url)}\">Відкрити вакансію →</a>"
        try:
            resp = requests.post(
                api,
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": False,
                },
                timeout=12,
            )
            resp.raise_for_status()
            sent += 1
        except Exception as exc:
            errors.append(str(exc))

    return {
        "status": "ok" if sent or not errors else "error",
        "sent": sent,
        "note": "; ".join(errors[:3]),
    }


def _escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def dispatch_notifications(
    vacancies: list[Vacancy],
    config: dict[str, Any],
    app_url: str = "",
) -> dict[str, Any]:
    if not vacancies:
        return {"status": "idle", "sent_total": 0}
    notif_cfg = config.get("notifications") or {}
    max_n = int((config.get("filters") or {}).get("max_notifications_per_run") or 10)
    batch = sorted(vacancies, key=lambda x: (x.match_score, x.published_at), reverse=True)[:max_n]

    ntfy_res = send_ntfy(batch, notif_cfg.get("ntfy") or {}, app_url=app_url)
    wp_res = send_web_push(batch, notif_cfg.get("web_push") or {}, app_url=app_url)
    tg_res = send_telegram(batch, notif_cfg.get("telegram") or {})

    return {
        "attempted": len(batch),
        "ntfy": ntfy_res,
        "web_push": wp_res,
        "telegram": tg_res,
        "sent_total": ntfy_res.get("sent", 0) + wp_res.get("sent", 0) + tg_res.get("sent", 0),
    }
