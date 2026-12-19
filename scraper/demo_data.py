"""Realistic demo vacancies used only before the first live cloud fetch."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .models import Vacancy, normalize_vacancy, score_and_filter


def build_demo_vacancies(filters: dict) -> list[Vacancy]:
    now = datetime.now(timezone.utc)

    def ts(minutes_ago: int) -> str:
        return (now - timedelta(minutes=minutes_ago)).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    raw = [
        dict(
            source="djinni",
            source_label="Djinni",
            title="Middle Manual QA Engineer (Web / SaaS)",
            company="BrightStack SaaS",
            url="https://djinni.co/jobs/",
            location="Kyiv / Remote",
            salary="$1600–2200",
            summary="Functional, regression & cross-browser testing of a responsive SaaS web platform. Chrome DevTools, REST API (Postman), PostgreSQL verification, Jira, Agile/Scrum.",
            published_at=ts(18),
            remote=True,
        ),
        dict(
            source="dou",
            source_label="DOU",
            title="QA Engineer (Manual + API)",
            company="NovaCloud Systems",
            url="https://jobs.dou.ua/vacancies/?category=QA",
            location="Київ, віддалено",
            salary="$1500–2000",
            summary="Шукаємо уважного QA Engineer для тестування веб-додатку: smoke/regression чеклісти, Swagger, Postman, аналіз логів у Grafana, SQL-запити (PostgreSQL).",
            published_at=ts(65),
            remote=True,
        ),
        dict(
            source="workua",
            source_label="Work.ua",
            title="Тестувальник веб-сайтів (Manual QA)",
            company="Digital Craft Studio",
            url="https://www.work.ua/jobs-kyiv-qa/",
            location="Київ",
            salary="55 000–70 000 грн",
            summary="UI/UX та адаптивне тестування сайтів, перевірка Google Analytics, Facebook Pixel, Hotjar, UTM-міток та CRM інтеграцій. Робота в офісі або гібридно.",
            published_at=ts(190),
            remote=False,
        ),
        dict(
            source="robotaua",
            source_label="Robota.ua",
            title="Junior+/Middle QA Engineer (Remote)",
            company="FinFlow Ukraine",
            url="https://robota.ua/zapros/qa/ukraine",
            location="Віддалено",
            salary="60 000–85 000 грн",
            summary="Тестування фінтех веб-платформи: баг-репорти в Jira, тест-кейси, інтеграційне тестування REST API, робота з логами та SQL базою даних.",
            published_at=ts(320),
            remote=True,
        ),
        dict(
            source="djinni",
            source_label="Djinni",
            title="Manual QA Specialist (Product Team)",
            company="Pagely Labs",
            url="https://djinni.co/jobs/?primary_keyword=QA",
            location="Remote (Ukraine)",
            salary="$1400–1900",
            summary="Тестування конструктора сайтів (website builder), cross-browser перевірки, Chrome DevTools Network/Console, тісна співпраця з розробниками та продакт-менеджерами.",
            published_at=ts(540),
            remote=True,
        ),
        dict(
            source="linkedin",
            source_label="LinkedIn",
            title="QA Engineer — Web Applications (Remote EU/UA)",
            company="EuroWeb Analytics",
            url="https://www.linkedin.com/jobs/",
            location="Remote",
            salary="€1800–2400",
            summary="Manual functional & regression testing for web analytics SaaS. Event tracking, CRM connectors, Jira, Postman, basic SQL.",
            published_at=ts(980),
            remote=True,
        ),
    ]

    result: list[Vacancy] = []
    for item in raw:
        v = normalize_vacancy(**item)
        score_and_filter(v, filters)
        result.append(v)
    return result
