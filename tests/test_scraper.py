"""Unit tests for Job Radar parsers, filtering/scoring, and notification formatting."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scraper.main import merge_and_filter
from scraper.models import normalize_vacancy, parse_salary_usd, score_and_filter
from scraper.notifier import format_notification
from scraper.sources.djinni import parse_djinni_html, parse_djinni_rss
from scraper.sources.dou import parse_dou_html, parse_dou_rss
from scraper.sources.email_alerts import parse_alert_email
from scraper.sources.robotaua import parse_robotaua_json
from scraper.sources.rss_custom import parse_custom_rss
from scraper.sources.workua import parse_workua_html

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "filters.json"


class TestModelsAndFilters(unittest.TestCase):
    def setUp(self) -> None:
        self.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        self.filters = self.config["filters"]

    def test_parse_salary_usd(self) -> None:
        self.assertEqual(parse_salary_usd("$1500–2200"), 2200)
        self.assertEqual(parse_salary_usd("від $1800"), 1800)
        uah = parse_salary_usd("41 500–83 000 грн")
        self.assertIsNotNone(uah)
        self.assertGreater(uah, 1900)
        self.assertLess(uah, 2100)
        eur = parse_salary_usd("€2000")
        self.assertIsNotNone(eur)
        self.assertGreater(eur, 2100)

    def test_score_and_filter_matches_qa_profile(self) -> None:
        v = normalize_vacancy(
            source="djinni",
            source_label="Djinni",
            title="Middle Manual QA Engineer (Web / SaaS)",
            company="TestCorp",
            url="https://djinni.co/jobs/12345/?utm_source=test",
            location="Kyiv",
            salary="$1800–2300",
            summary="Regression, functional testing, Chrome DevTools, PostgreSQL, Postman REST API, Jira.",
            remote=True,
        )
        ok = score_and_filter(v, self.filters)
        self.assertTrue(ok)
        self.assertGreaterEqual(v.match_score, 70)
        self.assertNotIn("utm_source", v.url)
        self.assertIn("Remote", v.matched_tags)

    def test_exclude_stop_words(self) -> None:
        v = normalize_vacancy(
            source="dou",
            source_label="DOU",
            title="Head of QA / QA Director",
            company="BigCorp",
            url="https://jobs.dou.ua/companies/big/vacancies/1/",
            location="Remote",
        )
        self.assertFalse(score_and_filter(v, self.filters))

    def test_word_boundary_for_short_keyword(self) -> None:
        v = normalize_vacancy(
            source="workua",
            source_label="Work.ua",
            title="Менеджер з продажу",
            company="Shop",
            url="https://www.work.ua/jobs/999/",
            location="Київ",
            summary="Спілкування з клієнтами, CRM",
        )
        self.assertFalse(score_and_filter(v, self.filters))


class TestParsers(unittest.TestCase):
    def test_djinni_rss(self) -> None:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Manual QA Engineer — SaaSify</title>
            <link>https://djinni.co/jobs/777777-manual-qa/</link>
            <description><![CDATA[<p>Remote, $1500-2000. Postman, SQL, Jira, Grafana.</p>]]></description>
            <pubDate>Sat, 19 Dec 2026 10:00:00 +0000</pubDate>
          </item>
        </channel></rss>"""
        items = parse_djinni_rss(xml)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Manual QA Engineer")
        self.assertEqual(items[0].company, "SaaSify")
        self.assertTrue(items[0].remote)
        self.assertEqual(items[0].salary_usd, 2000)

    def test_djinni_html_fallback(self) -> None:
        html = """<ul><li id="job-item-42">
          <a class="job-item__title-link" href="/jobs/42-qa/">QA Engineer</a>
          <a class="text-body" href="/jobs/company-x/">Acme</a>
          <span class="public-salary-item">$1700</span>
          <div>Remote, manual web testing</div>
        </li></ul>"""
        items = parse_djinni_html(html)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].company, "Acme")
        self.assertEqual(items[0].url, "https://djinni.co/jobs/42-qa")

    def test_dou_rss(self) -> None:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>QA Engineer в NovaTech, $1600–2100, Київ, віддалено</title>
            <link>https://jobs.dou.ua/companies/novatech/vacancies/12345/</link>
            <description>Web testing, API, SQL PostgreSQL.</description>
            <pubDate>Sat, 19 Dec 2026 12:00:00 +0000</pubDate>
          </item>
        </channel></rss>"""
        items = parse_dou_rss(xml)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "QA Engineer")
        self.assertEqual(items[0].company, "NovaTech")
        self.assertTrue(items[0].remote)
        self.assertIn("Київ", items[0].location)

    def test_dou_html_fallback(self) -> None:
        html = """<ul><li class="l-vacancy">
          <a class="vt" href="https://jobs.dou.ua/companies/a/vacancies/55/">Manual QA</a>
          <a class="company">CloudUA</a>
          <span class="cities">віддалено</span>
          <span class="salary">$1500</span>
          <div class="sh-info">Functional &amp; regression testing</div>
        </li></ul>"""
        items = parse_dou_html(html)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].company, "CloudUA")
        self.assertTrue(items[0].remote)

    def test_workua_html(self) -> None:
        html = """<section>
          <div class="card card-hover job-link">
            <h2><a href="/jobs/5551234/">Тестувальник ПЗ (QA)</a></h2>
            <span class="strong-600">WebStudio</span>
            <span>60 000 грн, Київ, Дистанційна робота</span>
            <p class="ellipsis">Manual testing of websites, Google Analytics, Hotjar.</p>
          </div>
        </section>"""
        items = parse_workua_html(html, default_location="Київ")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].company, "WebStudio")
        self.assertEqual(items[0].url, "https://www.work.ua/jobs/5551234")
        self.assertTrue(items[0].remote)

    def test_robotaua_json(self) -> None:
        payload = {
            "documents": [
                {
                    "id": 98765,
                    "notebookId": 123,
                    "name": "Middle QA Engineer",
                    "companyName": "FinTech UA",
                    "cityName": "Київ",
                    "salaryFrom": 50000,
                    "salaryTo": 75000,
                    "shortDescription": "Manual web testing, REST API, SQL",
                    "date": "2026-12-19T14:00:00Z",
                    "schedules": [{"name": "Віддалена робота"}],
                }
            ]
        }
        items = parse_robotaua_json(payload)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].company, "FinTech UA")
        self.assertTrue(items[0].remote)
        self.assertIn("75000", items[0].salary)

    def test_custom_atom_feed(self) -> None:
        atom = """<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>QA Engineer - EuroSaaS</title>
            <link rel="alternate" href="https://www.linkedin.com/jobs/view/424242/" />
            <summary>Remote role, €1900, web application testing</summary>
            <updated>2026-12-19T15:00:00Z</updated>
          </entry>
        </feed>"""
        items = parse_custom_rss(atom, source_key="linkedin", source_label="LinkedIn")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].company, "EuroSaaS")
        self.assertTrue(items[0].remote)

    def test_email_alerts_work_robota_linkedin(self) -> None:
        work_html = '<a href="https://www.work.ua/jobs/6123456/">Тестувальник QA (Manual)</a><a href="https://www.work.ua/jobs/6123456/">Переглянути</a>'
        work_items = parse_alert_email("noreply@work.ua", "Нові вакансії", work_html, "2026-12-19T18:00:00Z")
        self.assertEqual(len(work_items), 1)
        self.assertEqual(work_items[0].source, "workua")
        self.assertEqual(work_items[0].title, "Тестувальник QA (Manual)")

        robota_html = '<a href="https://robota.ua/company123/vacancy999888?utm_source=email">Middle QA Engineer (Web)</a>'
        robota_items = parse_alert_email("noreply@robota.ua", "Підбірка вакансій", robota_html, "2026-12-19T18:00:00Z")
        self.assertEqual(len(robota_items), 1)
        self.assertEqual(robota_items[0].source, "robotaua")
        self.assertEqual(robota_items[0].url, "https://robota.ua/company123/vacancy999888")

        li_html = '<a href="https://www.linkedin.com/comm/jobs/view/777888999/?trackingId=abc">QA Engineer Remote</a>'
        li_items = parse_alert_email("jobalerts-noreply@linkedin.com", "QA Engineer alert", li_html, "2026-12-19T18:00:00Z")
        self.assertEqual(len(li_items), 1)
        self.assertEqual(li_items[0].source, "linkedin")
        self.assertEqual(li_items[0].url, "https://www.linkedin.com/jobs/view/777888999")


class TestMergeAndNotify(unittest.TestCase):
    def test_deduplication_and_notification_format(self) -> None:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        v1 = normalize_vacancy(
            source="djinni",
            source_label="Djinni",
            title="Manual QA Engineer",
            company="Alpha",
            url="https://djinni.co/jobs/111/",
            salary="$1800",
            summary="Web SaaS testing, SQL, Postman.",
            remote=True,
        )
        items, new_vacs = merge_and_filter([v1, v1], [], set(), config)
        self.assertEqual(len(items), 1)
        self.assertEqual(len(new_vacs), 1)

        # Second run with v1 already seen
        items2, new_vacs2 = merge_and_filter([v1], items, {v1.id}, config)
        self.assertEqual(len(items2), 1)
        self.assertEqual(len(new_vacs2), 0)

        title, body = format_notification(v1)
        self.assertIn("[Djinni]", title)
        self.assertIn("Alpha", body)
        self.assertIn("Remote", body)


if __name__ == "__main__":
    unittest.main()
