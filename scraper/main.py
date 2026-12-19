"""Main CLI entry point for Job Radar scraper & notification pipeline."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .demo_data import build_demo_vacancies
from .models import Vacancy, now_iso, score_and_filter
from .notifier import dispatch_notifications
from .sources.common import make_session
from .sources.djinni import fetch_djinni
from .sources.dou import fetch_dou
from .sources.email_alerts import fetch_email_alerts
from .sources.robotaua import fetch_robotaua
from .sources.rss_custom import fetch_custom_rss
from .sources.workua import fetch_workua

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT_DIR / "config" / "filters.json"
DEFAULT_OUTPUT = ROOT_DIR / "docs" / "data" / "vacancies.json"
DEFAULT_STATE = ROOT_DIR / "data" / "seen.json"


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _parse_iso(ts: str) -> datetime:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


def run_scrape(config: dict[str, Any]) -> tuple[list[Vacancy], dict[str, Any]]:
    session = make_session()
    sources_cfg = config.get("sources") or {}
    collected: list[Vacancy] = []
    source_statuses: dict[str, Any] = {}

    jobs = [
        ("djinni", lambda: fetch_djinni(session, sources_cfg.get("djinni") or {})),
        ("dou", lambda: fetch_dou(session, sources_cfg.get("dou") or {})),
        ("workua", lambda: fetch_workua(session, sources_cfg.get("workua") or {})),
        ("robotaua", lambda: fetch_robotaua(session, sources_cfg.get("robotaua") or {})),
        ("custom_rss", lambda: fetch_custom_rss(session, sources_cfg.get("custom_rss") or {})),
        ("email_alerts", lambda: fetch_email_alerts(sources_cfg.get("email_alerts") or {})),
    ]

    for name, fn in jobs:
        try:
            vacs, status = fn()
            collected.extend(vacs)
            source_statuses[name] = status
        except Exception as exc:
            source_statuses[name] = {"status": "error", "count": 0, "note": str(exc)}

    return collected, source_statuses


def merge_and_filter(
    fetched: list[Vacancy],
    existing_items: list[dict[str, Any]],
    seen_ids: set[str],
    config: dict[str, Any],
    is_demo: bool = False,
) -> tuple[list[dict[str, Any]], list[Vacancy]]:
    filters = config.get("filters") or {}
    max_age_days = int(filters.get("max_age_days") or 14)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    max_stored = int((config.get("app") or {}).get("max_vacancies_stored") or 250)

    by_id: dict[str, dict[str, Any]] = {}
    # Keep previously stored live items if we are not replacing demo data
    for item in existing_items:
        if not item.get("id"):
            continue
        if not is_demo and item.get("is_demo"):
            continue
        if _parse_iso(item.get("published_at", "")) >= cutoff:
            existing_copy = dict(item)
            existing_copy["is_new"] = False
            by_id[item["id"]] = existing_copy

    new_matching: list[Vacancy] = []
    new_ids_batch: set[str] = set()
    for vac in fetched:
        if _parse_iso(vac.published_at) < cutoff:
            continue
        if not score_and_filter(vac, filters):
            continue
        is_brand_new = vac.id not in seen_ids
        vac.is_new = is_brand_new
        record = vac.to_dict()
        if is_demo:
            record["is_demo"] = True
        if vac.id not in by_id:
            by_id[vac.id] = record
        else:
            # Refresh dynamic metadata while preserving original fetched_at
            record["fetched_at"] = by_id[vac.id].get("fetched_at", record["fetched_at"])
            record["is_new"] = is_brand_new or bool(by_id[vac.id].get("is_new"))
            by_id[vac.id] = record
        if is_brand_new and vac.id not in new_ids_batch:
            new_ids_batch.add(vac.id)
            new_matching.append(vac)

    items = sorted(
        by_id.values(),
        key=lambda x: (x.get("published_at", ""), x.get("match_score", 0)),
        reverse=True,
    )[:max_stored]
    return items, new_matching


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Job Radar scraper & push notifier")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--demo", action="store_true", help="Generate realistic demo dataset for local UI preview")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print stats without writing files or notifying")
    parser.add_argument("--notify", action="store_true", help="Dispatch push notifications for new matching vacancies")
    parser.add_argument("--test-notify", action="store_true", help="Send a test push notification and exit")
    parser.add_argument("--app-url", type=str, default=os.environ.get("APP_URL", ""))
    args = parser.parse_args(argv)

    config = load_json(args.config, {})
    if not config:
        print(f"Config not found or empty: {args.config}", file=sys.stderr)
        return 1

    if args.test_notify:
        sample = build_demo_vacancies(config.get("filters") or {})[:1]
        sample[0].title = "Тестове сповіщення — Job Radar працює!"
        res = dispatch_notifications(sample, config, app_url=args.app_url)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    existing_payload = load_json(args.output, {"vacancies": []})
    existing_items = existing_payload.get("vacancies") or []
    seen_payload = load_json(args.state, {"seen_ids": []})
    seen_ids: set[str] = set(seen_payload.get("seen_ids") or [])

    if args.demo:
        fetched = build_demo_vacancies(config.get("filters") or {})
        statuses = {
            "djinni": {"status": "demo", "count": 2, "note": "Демо-режим"},
            "dou": {"status": "demo", "count": 1, "note": "Демо-режим"},
            "workua": {"status": "demo", "count": 1, "note": "Демо-режим"},
            "robotaua": {"status": "demo", "count": 1, "note": "Демо-режим"},
            "custom_rss": {"status": "demo", "count": 1, "note": "Демо-режим"},
        }
        is_demo = True
        items, new_matching = merge_and_filter(fetched, [], set(), config, is_demo=True)
    else:
        fetched, statuses = run_scrape(config)
        is_demo = False
        items, new_matching = merge_and_filter(fetched, existing_items, seen_ids, config, is_demo=False)

    notify_min_score = int((config.get("filters") or {}).get("notify_min_score") or 25)
    to_notify = [v for v in new_matching if v.match_score >= notify_min_score]

    # On very first real run (empty seen_ids), cap notifications to top 3 so user isn't spammed
    first_real_run = (not is_demo) and (len(seen_ids) == 0)
    if first_real_run and len(to_notify) > 3:
        to_notify = sorted(to_notify, key=lambda x: (x.match_score, x.published_at), reverse=True)[:3]

    notif_summary: dict[str, Any] = {"status": "skipped", "sent_total": 0}
    if args.notify and not args.dry_run and not is_demo and to_notify:
        notif_summary = dispatch_notifications(to_notify, config, app_url=args.app_url)

    payload = {
        "meta": {
            "app_title": (config.get("app") or {}).get("title", "Job Radar — QA Вакансії"),
            "profile_name": config.get("profile_name", "QA Engineer"),
            "last_run": now_iso(),
            "is_demo": is_demo,
            "total_vacancies": len(items),
            "new_this_run": len(new_matching),
            "fetched_raw": len(fetched),
            "check_interval_minutes": (config.get("app") or {}).get("check_interval_minutes", 15),
            "sources": statuses,
            "notifications": notif_summary,
            "filters_snapshot": config.get("filters") or {},
        },
        "vacancies": items,
    }

    if args.dry_run:
        print(json.dumps(payload["meta"], ensure_ascii=False, indent=2))
        print(f"Matched sample: {len(items)} stored, {len(new_matching)} new")
        return 0

    save_json(args.output, payload)
    if not is_demo:
        updated_seen = list(dict.fromkeys([*seen_payload.get("seen_ids", []), *[v.id for v in new_matching]]))
        # Keep the last 2500 seen IDs to keep repo state tiny
        save_json(args.state, {"updated_at": now_iso(), "seen_ids": updated_seen[-2500:]})

    print(
        f"[Job Radar] done: raw={len(fetched)} stored={len(items)} new={len(new_matching)} "
        f"notified={notif_summary.get('sent_total', 0)} demo={is_demo}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
