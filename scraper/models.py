"""Data models, normalization, deduplication, filtering, and scoring."""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
REMOTE_RE = re.compile(
    r"\b(remote|віддален[оаій]|удаленн[оа]|work\s*from\s*home|wfh|дистанційн[оа])\b",
    re.IGNORECASE,
)
UAH_TO_USD_APPROX = 41.5
EUR_TO_USD_APPROX = 1.08

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "fbclid",
    "gclid",
}


def strip_html(text: str | None, max_len: int = 420) -> str:
    if not text:
        return ""
    cleaned = html.unescape(text)
    cleaned = re.sub(r"<(br|p|div|li)[^>]*>", " ", cleaned, flags=re.IGNORECASE)
    cleaned = TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = WS_RE.sub(" ", cleaned).strip()
    if max_len and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip(" ,.;:-") + "…"
    return cleaned


def clean_url(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") or parts.path, urlencode(query), ""))


def stable_id(source: str, url: str, title: str = "", company: str = "") -> str:
    norm_url = clean_url(url).lower()
    seed = norm_url if norm_url else f"{source}|{title.lower().strip()}|{company.lower().strip()}"
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_salary_usd(salary_text: str | None) -> int | None:
    if not salary_text:
        return None
    text = salary_text.replace("\u00a0", " ").replace("\u202f", " ").replace(",", "")
    nums = [int(m.group(0).replace(" ", "")) for m in re.finditer(r"\d[\d ]{2,6}", text)]
    nums = [n for n in nums if 100 <= n <= 500000]
    if not nums:
        return None

    low = text.lower()
    if "€" in text or "eur" in low or "євро" in low:
        rate = EUR_TO_USD_APPROX
    elif "₴" in text or "грн" in low or "uah" in low:
        rate = 1.0 / UAH_TO_USD_APPROX
    elif "$" in text or "usd" in low:
        rate = 1.0
    else:
        # Heuristic: Ukrainian IT salaries under 20,000 are typically USD; higher are UAH
        rate = 1.0 if max(nums) < 15000 else 1.0 / UAH_TO_USD_APPROX

    # Use upper bound of a range when provided, or single number
    val = nums[-1] if len(nums) >= 2 else nums[0]
    return round(val * rate)


def detect_remote(text: str) -> bool:
    return bool(REMOTE_RE.search(text or ""))


@dataclass
class Vacancy:
    id: str
    source: str
    source_label: str
    title: str
    company: str
    url: str
    location: str = ""
    remote: bool = False
    salary: str = ""
    salary_usd: int | None = None
    summary: str = ""
    published_at: str = ""
    fetched_at: str = ""
    match_score: int = 0
    matched_tags: list[str] = field(default_factory=list)
    is_new: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_vacancy(
    *,
    source: str,
    source_label: str,
    title: str,
    url: str,
    company: str = "",
    location: str = "",
    salary: str = "",
    summary: str = "",
    published_at: str = "",
    remote: bool | None = None,
) -> Vacancy:
    clean_title = strip_html(title, max_len=180)
    clean_company = strip_html(company, max_len=120) or "Не вказано"
    clean_location = strip_html(location, max_len=120)
    clean_salary = strip_html(salary, max_len=80)
    clean_summary = strip_html(summary, max_len=360)
    final_url = clean_url(url)

    is_remote = (
        remote
        if remote is not None
        else detect_remote(f"{clean_title} {clean_location} {clean_summary}")
    )

    return Vacancy(
        id=stable_id(source, final_url, clean_title, clean_company),
        source=source,
        source_label=source_label,
        title=clean_title,
        company=clean_company,
        url=final_url,
        location=clean_location or ("Remote" if is_remote else "Україна"),
        remote=is_remote,
        salary=clean_salary,
        salary_usd=parse_salary_usd(clean_salary),
        summary=clean_summary,
        published_at=published_at or now_iso(),
        fetched_at=now_iso(),
    )


def _keyword_in_text(keyword: str, text: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    # For very short tokens like "qa" or "qc" or "1c", require word boundaries
    if len(kw) <= 3 and re.fullmatch(r"[a-zа-яіїє0-9]+", kw):
        return bool(re.search(rf"(?<![a-zа-яіїє0-9]){re.escape(kw)}(?![a-zа-яіїє0-9])", text))
    return kw in text


def score_and_filter(vacancy: Vacancy, filters: dict[str, Any]) -> bool:
    """Compute match score and matched tags; return True if vacancy passes hard filters."""
    title_l = vacancy.title.lower()
    loc_l = vacancy.location.lower()
    body_l = f"{vacancy.title} {vacancy.company} {vacancy.location} {vacancy.summary}".lower()

    exclude_kws = filters.get("exclude_keywords") or []
    for kw in exclude_kws:
        if _keyword_in_text(kw, title_l):
            return False

    include_kws = [k for k in (filters.get("include_keywords") or []) if k.strip()]
    include_hits = [k for k in include_kws if _keyword_in_text(k, body_l)]
    if include_kws and not include_hits:
        return False

    if filters.get("remote_only") and not vacancy.remote:
        return False

    locations = [l.strip().lower() for l in (filters.get("locations") or []) if l.strip()]
    if locations and not vacancy.remote and vacancy.location:
        loc_match = any(loc in loc_l or loc in title_l for loc in locations)
        # Allow vacancies with generic location ("Україна" / empty) through
        generic = loc_l in {"", "україна", "ukraine", "не вказано"}
        if not loc_match and not generic:
            return False

    min_salary = int(filters.get("min_salary_usd") or 0)
    if min_salary > 0 and vacancy.salary_usd is not None and vacancy.salary_usd < min_salary:
        return False

    # Scoring (0..100)
    score = 0
    matched_tags: list[str] = []

    if include_hits:
        title_hits = [k for k in include_kws if _keyword_in_text(k, title_l)]
        score += 35 if title_hits else 20
        for h in title_hits[:2]:
            label = h.upper() if len(h) <= 3 else h.title()
            if label not in matched_tags:
                matched_tags.append(label)

    if vacancy.remote:
        score += 10
        if "Remote" not in matched_tags:
            matched_tags.append("Remote")

    boost_kws = filters.get("boost_keywords") or []
    boost_hits = 0
    for kw in boost_kws:
        if _keyword_in_text(kw, body_l):
            boost_hits += 1
            score += 9 if _keyword_in_text(kw, title_l) else 5
            kw_l = kw.lower()
            if kw_l in {"qa", "qc", "sql", "api", "crm", "utm", "rest api"}:
                label = kw.upper()
            elif kw_l == "saas":
                label = "SaaS"
            elif kw_l == "ui/ux":
                label = "UI/UX"
            else:
                label = kw.title()
            if label not in matched_tags and len(matched_tags) < 6:
                matched_tags.append(label)

    if "kyiv" in loc_l or "київ" in loc_l or "kiev" in loc_l:
        score += 8

    if vacancy.salary_usd is not None:
        score += 5

    # Penalize pure senior/automation mismatch softly unless user asks for them
    if re.search(r"\b(senior|sr\.?)\b", title_l):
        score = max(0, score - 10)

    vacancy.match_score = min(100, score)
    vacancy.matched_tags = matched_tags

    min_score = int(filters.get("min_match_score") or 0)
    return vacancy.match_score >= min_score
