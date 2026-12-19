/* Job Radar PWA — Client logic (offline-first, Android installable, instant filtering) */

const STORAGE_KEYS = {
  saved: "jr_saved_ids",
  applied: "jr_applied_ids",
  hidden: "jr_hidden_ids",
  seen: "jr_seen_ids",
  filters: "jr_custom_filters",
  theme: "jr_theme",
  ntfyTopic: "jr_ntfy_topic",
  vapidKey: "jr_vapid_public_key",
  openInApps: "jr_open_in_apps",
};

const ANDROID_APP_PACKAGES = [
  { match: /(^|\.)work\.ua$/i, pkg: "com.workua.app" },
  { match: /(^|\.)robota\.ua$/i, pkg: "ua.com.jobs.robota" },
  { match: /(^|\.)djinni\.co$/i, pkg: "co.djinni.app" },
  { match: /(^|\.)linkedin\.com$/i, pkg: "com.linkedin.android" },
];

const IS_ANDROID = /Android/i.test(navigator.userAgent || "");

const DEFAULT_FILTERS = {
  include_keywords: ["qa", "qc", "quality assurance", "manual", "tester", "тестувальник", "тестировщик", "testing"],
  boost_keywords: [
    "manual", "web", "saas", "functional", "regression", "smoke", "ui/ux",
    "cross-browser", "responsive", "sql", "postgresql", "rest api", "api",
    "postman", "swagger", "devtools", "grafana", "jira", "agile", "scrum",
    "google analytics", "crm", "hotjar", "pixel", "utm"
  ],
  exclude_keywords: ["lead qa", "head of qa", "qa director", "architect", "1c", "1с"],
  locations: ["kyiv", "київ", "kiev", "remote", "віддалено", "удаленно", "ukraine", "україна", "anywhere"],
  remote_only: false,
  min_salary_usd: 0,
  min_match_score: 0,
};

const state = {
  vacancies: [],
  meta: null,
  sourceFilter: "all",
  search: "",
  sort: "newest",
  newOnly: false,
  remoteOnly: false,
  savedSegment: "saved",
  savedIds: new Set(loadJson(STORAGE_KEYS.saved, [])),
  appliedIds: new Set(loadJson(STORAGE_KEYS.applied, [])),
  hiddenIds: new Set(loadJson(STORAGE_KEYS.hidden, [])),
  seenIds: new Set(loadJson(STORAGE_KEYS.seen, [])),
  filters: { ...DEFAULT_FILTERS, ...loadJson(STORAGE_KEYS.filters, {}) },
  openInApps: loadJson(STORAGE_KEYS.openInApps, true),
  deferredInstallPrompt: null,
  swRegistration: null,
};

function getAndroidPackage(urlStr) {
  try {
    const parsed = new URL(urlStr);
    const hit = ANDROID_APP_PACKAGES.find((entry) => entry.match.test(parsed.hostname));
    return hit ? hit.pkg : null;
  } catch {
    return null;
  }
}

function buildJobLink(urlStr) {
  const safeUrl = String(urlStr || "");
  if (!safeUrl || !IS_ANDROID || !state.openInApps) {
    return { href: safeUrl, useIntent: false, pkg: null };
  }
  const pkg = getAndroidPackage(safeUrl);
  if (!pkg) {
    return { href: safeUrl, useIntent: false, pkg: null };
  }
  try {
    const parsed = new URL(safeUrl);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      return { href: safeUrl, useIntent: false, pkg: null };
    }
    const scheme = parsed.protocol.slice(0, -1);
    const pathAndQuery = `${parsed.host}${parsed.pathname}${parsed.search}${parsed.hash}`;
    const fallback = encodeURIComponent(safeUrl);
    const intentUrl = `intent://${pathAndQuery}#Intent;scheme=${scheme};action=android.intent.action.VIEW;category=android.intent.category.BROWSABLE;package=${pkg};S.browser_fallback_url=${fallback};end`;
    return { href: intentUrl, useIntent: true, pkg };
  } catch {
    return { href: safeUrl, useIntent: false, pkg: null };
  }
}

function loadJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function saveJson(key, val) {
  try {
    localStorage.setItem(key, JSON.stringify(val));
  } catch {
    /* ignore storage quota */
  }
}

function persistSets() {
  saveJson(STORAGE_KEYS.saved, [...state.savedIds]);
  saveJson(STORAGE_KEYS.applied, [...state.appliedIds]);
  saveJson(STORAGE_KEYS.hidden, [...state.hiddenIds]);
  saveJson(STORAGE_KEYS.seen, [...state.seenIds].slice(-1500));
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatRelativeTime(iso) {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  const diffMin = Math.floor((Date.now() - dt.getTime()) / 60000);
  if (diffMin < 1) return "щойно";
  if (diffMin < 60) return `${diffMin} хв тому`;
  const diffH = Math.floor(diffMin / 60);
  if (diffH < 24) return `${diffH} год тому`;
  const diffD = Math.floor(diffH / 24);
  if (diffD === 1) return "вчора";
  if (diffD < 7) return `${diffD} дн тому`;
  return dt.toLocaleDateString("uk-UA", { day: "2-digit", month: "short" });
}

function keywordHit(kw, text) {
  const clean = kw.trim().toLowerCase();
  if (!clean) return false;
  if (clean.length <= 3 && /^[a-zа-яіїє0-9]+$/i.test(clean)) {
    const escaped = clean.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`(?<![a-zа-яіїє0-9])${escaped}(?![a-zа-яіїє0-9])`, "i").test(text);
  }
  return text.includes(clean);
}

function evaluateVacancy(v, filters) {
  const titleL = (v.title || "").toLowerCase();
  const locL = (v.location || "").toLowerCase();
  const bodyL = `${v.title} ${v.company} ${v.location} ${v.summary}`.toLowerCase();

  if ((filters.exclude_keywords || []).some((k) => keywordHit(k, titleL))) return null;

  const inc = (filters.include_keywords || []).filter((k) => k.trim());
  const incHits = inc.filter((k) => keywordHit(k, bodyL));
  if (inc.length && !incHits.length) return null;

  if (filters.remote_only && !v.remote) return null;

  const locs = (filters.locations || []).map((l) => l.trim().toLowerCase()).filter(Boolean);
  if (locs.length && !v.remote && v.location) {
    const generic = ["", "україна", "ukraine", "не вказано"].includes(locL);
    if (!generic && !locs.some((l) => locL.includes(l) || titleL.includes(l))) return null;
  }

  const minSal = Number(filters.min_salary_usd || 0);
  if (minSal > 0 && v.salary_usd != null && v.salary_usd < minSal) return null;

  let score = 0;
  const tags = [];
  if (incHits.length) {
    const titleHits = inc.filter((k) => keywordHit(k, titleL));
    score += titleHits.length ? 35 : 20;
    for (const h of titleHits.slice(0, 2)) {
      const label = h.length <= 3 ? h.toUpperCase() : h[0].toUpperCase() + h.slice(1);
      if (!tags.includes(label)) tags.push(label);
    }
  }
  if (v.remote) {
    score += 10;
    if (!tags.includes("Remote")) tags.push("Remote");
  }
  for (const kw of filters.boost_keywords || []) {
    if (keywordHit(kw, bodyL)) {
      score += keywordHit(kw, titleL) ? 9 : 5;
      const kl = kw.toLowerCase();
      let label = kw[0].toUpperCase() + kw.slice(1);
      if (["qa", "qc", "sql", "api", "crm", "utm", "rest api"].includes(kl)) label = kw.toUpperCase();
      else if (kl === "saas") label = "SaaS";
      else if (kl === "ui/ux") label = "UI/UX";
      if (!tags.includes(label) && tags.length < 6) tags.push(label);
    }
  }
  if (locL.includes("kyiv") || locL.includes("київ") || locL.includes("kiev")) score += 8;
  if (v.salary_usd != null) score += 5;
  if (/\b(senior|sr\.?)\b/i.test(titleL)) score = Math.max(0, score - 10);

  score = Math.min(100, score);
  if (score < Number(filters.min_match_score || 0)) return null;

  return { ...v, match_score: score, matched_tags: tags };
}

function isVacancyNew(v) {
  if (v.is_new && !state.seenIds.has(v.id)) return true;
  if (state.seenIds.size > 0 && !state.seenIds.has(v.id)) return true;
  return false;
}

function renderCard(v) {
  const saved = state.savedIds.has(v.id);
  const applied = state.appliedIds.has(v.id);
  const hidden = state.hiddenIds.has(v.id);
  const fresh = isVacancyNew(v);
  const srcClass = `badge-${escapeHtml(v.source || "rss")}`;
  const tagsHtml = (v.matched_tags || [])
    .map((t) => `<span class="tag">${escapeHtml(t)}</span>`)
    .join("");
  const link = buildJobLink(v.url);
  const linkAttrs = link.useIntent
    ? `href="${escapeHtml(link.href)}"`
    : `href="${escapeHtml(link.href)}" target="_blank" rel="noopener noreferrer"`;
  const openLabel = link.useIntent ? "У додаток" : "Відкрити";

  return `
    <article class="card job-card ${fresh ? "is-new" : ""}" data-id="${escapeHtml(v.id)}">
      <div class="job-top">
        <div class="job-badges">
          <span class="badge ${srcClass}">${escapeHtml(v.source_label || v.source)}</span>
          <span class="badge badge-emerald">${v.match_score || 0}% збіг</span>
          ${fresh ? '<span class="badge badge-new">НОВА</span>' : ""}
        </div>
        <span class="job-time">${escapeHtml(formatRelativeTime(v.published_at))}</span>
      </div>
      <h3 class="job-title">
        <a ${linkAttrs} data-action="open">${escapeHtml(v.title)}</a>
      </h3>
      <div class="job-meta">
        <span class="job-company">${escapeHtml(v.company)}</span>
        ${v.salary ? `<span class="job-salary">${escapeHtml(v.salary)}</span>` : ""}
        <span>${v.remote ? "🌍 " : "📍 "}${escapeHtml(v.location || (v.remote ? "Remote" : "Україна"))}</span>
      </div>
      ${v.summary ? `<p class="job-summary">${escapeHtml(v.summary)}</p>` : ""}
      ${tagsHtml ? `<div class="tags-row">${tagsHtml}</div>` : ""}
      <div class="job-actions">
        <button class="action-btn ${saved ? "active-save" : ""}" data-action="save" type="button">
          ${saved ? "★ Збер." : "☆ Зберегти"}
        </button>
        <button class="action-btn ${applied ? "active-applied" : ""}" data-action="applied" type="button">
          ${applied ? "✓ Відгук" : "Відгук"}
        </button>
        <button class="action-btn" data-action="hide" type="button">
          ${hidden ? "Повернути" : "Сховати"}
        </button>
        <a class="action-btn action-btn-open" ${linkAttrs} data-action="open">
          ${openLabel}
        </a>
      </div>
    </article>
  `;
}

function getFilteredVacancies() {
  const q = state.search.trim().toLowerCase();
  const list = [];

  for (const raw of state.vacancies) {
    if (state.hiddenIds.has(raw.id)) continue;
    const v = evaluateVacancy(raw, state.filters);
    if (!v) continue;
    if (state.sourceFilter !== "all") {
      if (state.sourceFilter === "linkedin") {
        if (!["linkedin", "indeed", "rss"].includes(v.source)) continue;
      } else if (v.source !== state.sourceFilter) {
        continue;
      }
    }
    if (state.newOnly && !isVacancyNew(v)) continue;
    if (state.remoteOnly && !v.remote) continue;
    if (q) {
      const hay = `${v.title} ${v.company} ${v.summary} ${v.location} ${v.source_label}`.toLowerCase();
      if (!hay.includes(q)) continue;
    }
    list.push(v);
  }

  if (state.sort === "score") {
    list.sort((a, b) => (b.match_score - a.match_score) || String(b.published_at).localeCompare(String(a.published_at)));
  } else if (state.sort === "salary") {
    list.sort((a, b) => ((b.salary_usd || 0) - (a.salary_usd || 0)) || (b.match_score - a.match_score));
  } else {
    list.sort((a, b) => String(b.published_at).localeCompare(String(a.published_at)));
  }
  return list;
}

function renderFeed() {
  const list = getFilteredVacancies();
  const newCount = list.filter((v) => isVacancyNew(v)).length;
  document.getElementById("feedCountBadge").textContent = `${list.length} вакансій`;
  const navDot = document.getElementById("navNewBadge");
  if (newCount > 0) {
    navDot.textContent = newCount > 99 ? "99+" : String(newCount);
    navDot.classList.remove("hidden");
  } else {
    navDot.classList.add("hidden");
  }

  const container = document.getElementById("feedList");
  if (!list.length) {
    container.innerHTML = `
      <div class="empty-state">
        <h3>Нічого не знайдено</h3>
        <p>Спробуй послабити фільтри або очистити пошуковий запит.</p>
      </div>
    `;
    return;
  }
  container.innerHTML = list.map(renderCard).join("");
}

function renderSaved() {
  document.getElementById("savedCount").textContent = String(state.savedIds.size);
  document.getElementById("appliedCount").textContent = String(state.appliedIds.size);
  document.getElementById("hiddenCount").textContent = String(state.hiddenIds.size);

  const clearHiddenBtn = document.getElementById("clearHiddenBtn");
  clearHiddenBtn.classList.toggle("hidden", state.savedSegment !== "hidden" || state.hiddenIds.size === 0);

  let set = state.savedIds;
  let emptyTitle = "Ще немає збережених вакансій";
  if (state.savedSegment === "applied") {
    set = state.appliedIds;
    emptyTitle = "Ще немає відмічених відгуків";
  } else if (state.savedSegment === "hidden") {
    set = state.hiddenIds;
    emptyTitle = "Схованих вакансій немає";
  }

  const list = state.vacancies
    .filter((v) => set.has(v.id))
    .map((v) => evaluateVacancy(v, { ...DEFAULT_FILTERS, include_keywords: [], exclude_keywords: [], locations: [], min_match_score: 0 }) || v);

  const container = document.getElementById("savedList");
  container.innerHTML = list.length
    ? list.map(renderCard).join("")
    : `<div class="empty-state"><h3>${emptyTitle}</h3><p>Натискай кнопки на картках у стрічці, щоб організувати пошук роботи.</p></div>`;
}

function renderSources() {
  const meta = state.meta || {};
  const lastRunEl = document.getElementById("lastRunBadge");
  lastRunEl.textContent = meta.last_run ? formatRelativeTime(meta.last_run) : "Невідомо";

  const sub = document.getElementById("subtitleText");
  if (meta.is_demo) {
    sub.textContent = "Демо-режим • налаштуй GitHub Actions";
  } else if (meta.last_run) {
    sub.textContent = `Оновлено ${formatRelativeTime(meta.last_run)} • ${state.vacancies.length} шт.`;
  } else {
    sub.textContent = "Готово до запуску";
  }

  const sources = meta.sources || {};
  const labels = {
    djinni: "Djinni (djinni.co)",
    dou: "DOU (jobs.dou.ua)",
    workua: "Work.ua",
    robotaua: "Robota.ua",
    custom_rss: "LinkedIn / Indeed RSS",
    email_alerts: "Email Alerts (IMAP)",
  };
  const container = document.getElementById("sourcesStatusList");
  const keys = Object.keys(sources);
  if (!keys.length) {
    container.innerHTML = `<p class="muted">Дані з'являться після першого запуску моніторингу.</p>`;
    return;
  }
  container.innerHTML = keys
    .map((k) => {
      const info = sources[k] || {};
      const st = info.status || "skipped";
      const stLabel =
        st === "blocked" ? "обмежено 403" : st === "skipped" ? "вимкнено/пропущено" : st;
      const dotCls = st === "ok" ? "dot-ok" : st === "error" ? "dot-error" : st === "demo" ? "dot-demo" : "dot-skip";
      const note = info.note ? ` · ${escapeHtml(info.note)}` : "";
      return `
        <div class="source-item">
          <div><span class="source-dot ${dotCls}"></span><strong>${escapeHtml(labels[k] || k)}</strong><div class="muted" style="margin:0;font-size:.73rem">${escapeHtml(stLabel)}${note}</div></div>
          <span class="badge">${info.count || 0} шт.</span>
        </div>
      `;
    })
    .join("");
}

function hydrateFilterForm() {
  document.getElementById("fInclude").value = (state.filters.include_keywords || []).join(", ");
  document.getElementById("fBoost").value = (state.filters.boost_keywords || []).join(", ");
  document.getElementById("fExclude").value = (state.filters.exclude_keywords || []).join(", ");
  document.getElementById("fLocations").value = (state.filters.locations || []).join(", ");
  document.getElementById("fMinSalary").value = String(state.filters.min_salary_usd || 0);
  document.getElementById("fMinScore").value = String(state.filters.min_match_score || 0);
  document.getElementById("fMinScoreVal").textContent = String(state.filters.min_match_score || 0);
  document.getElementById("fRemoteOnly").checked = Boolean(state.filters.remote_only);
}

function parseList(val) {
  return val
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function handleCardAction(e) {
  const btn = e.target.closest("[data-action]");
  if (!btn) return;
  const card = btn.closest(".job-card");
  if (!card) return;
  const id = card.dataset.id;
  const action = btn.dataset.action;

  if (action === "open") {
    state.seenIds.add(id);
    persistSets();
    setTimeout(() => {
      renderFeed();
      renderSaved();
    }, 100);
    return;
  }

  e.preventDefault();
  if (action === "save") {
    if (state.savedIds.has(id)) {
      state.savedIds.delete(id);
      showToast("Прибрано зі збережених");
    } else {
      state.savedIds.add(id);
      state.hiddenIds.delete(id);
      showToast("Збережено ★");
    }
  } else if (action === "applied") {
    if (state.appliedIds.has(id)) {
      state.appliedIds.delete(id);
    } else {
      state.appliedIds.add(id);
      state.savedIds.add(id);
      state.seenIds.add(id);
      showToast("Позначено як відгук ✓");
    }
  } else if (action === "hide") {
    if (state.hiddenIds.has(id)) {
      state.hiddenIds.delete(id);
      showToast("Повернуто у стрічку");
    } else {
      state.hiddenIds.add(id);
      state.seenIds.add(id);
      showToast("Сховано");
    }
  }
  persistSets();
  renderFeed();
  renderSaved();
}

async function loadVacancies(manual = false) {
  const btn = document.getElementById("refreshBtn");
  if (manual) btn.classList.add("spin");
  try {
    const res = await fetch(`./data/vacancies.json?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const prevKnown = new Set(state.seenIds);
    const hadPrevious = prevKnown.size > 0;

    state.meta = data.meta || {};
    state.vacancies = Array.isArray(data.vacancies) ? data.vacancies : [];

    document.getElementById("demoBanner").classList.toggle("hidden", !state.meta.is_demo);

    // Notify in browser when fresh items arrive on refresh
    if (hadPrevious && !state.meta.is_demo) {
      const fresh = getFilteredVacancies().filter((v) => !prevKnown.has(v.id));
      if (fresh.length > 0 && "Notification" in window && Notification.permission === "granted") {
        notifyBrowser(
          `Job Radar: +${fresh.length} нових вакансій`,
          `${fresh[0].title} (${fresh[0].company})`,
          fresh[0].url
        );
      }
    }

    renderFeed();
    renderSaved();
    renderSources();
    if (manual) showToast(`Оновлено: ${state.vacancies.length} вакансій`);
  } catch (err) {
    if (manual) showToast("Не вдалося оновити (перевір інтернет)");
    document.getElementById("subtitleText").textContent = "Офлайн-режим";
    console.warn("Load vacancies failed:", err);
  } finally {
    if (manual) setTimeout(() => btn.classList.remove("spin"), 350);
  }
}

function notifyBrowser(title, body, url = "./index.html") {
  if (state.swRegistration && state.swRegistration.showNotification) {
    state.swRegistration.showNotification(title, {
      body,
      icon: "./icons/icon-192.png",
      badge: "./icons/badge-96.png",
      data: { url },
      vibrate: [150, 70, 150],
    });
  } else if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body, icon: "./icons/icon-192.png" });
  }
}

function updateNotifBadge() {
  const badge = document.getElementById("webNotifBadge");
  if (!("Notification" in window)) {
    badge.textContent = "Не підтримується";
    return;
  }
  if (Notification.permission === "granted") {
    badge.textContent = "Увімкнено";
    badge.className = "badge badge-emerald";
  } else if (Notification.permission === "denied") {
    badge.textContent = "Заблоковано";
    badge.className = "badge";
  } else {
    badge.textContent = "Не налаштовано";
    badge.className = "badge";
  }
}

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

function generateTopic() {
  const rand = Array.from(crypto.getRandomValues(new Uint8Array(5)))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  return `job-radar-qa-${rand}`;
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  document.getElementById("themeIconSun").style.display = theme === "dark" ? "block" : "none";
  document.getElementById("themeIconMoon").style.display = theme === "light" ? "block" : "none";
  document.getElementById("metaThemeColor").setAttribute("content", theme === "dark" ? "#0f172a" : "#ffffff");
  saveJson(STORAGE_KEYS.theme, theme);
}

function exportFiltersJson() {
  const full = {
    profile_name: "QA Engineer (Manual & Web)",
    filters: state.filters,
    note: "Встав секцію filters у config/filters.json в GitHub-репозиторії.",
  };
  const blob = new Blob([JSON.stringify(full, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "filters.json";
  a.click();
  URL.revokeObjectURL(a.href);
  showToast("Файл filters.json завантажено");
}

function exportSavedCsv() {
  const set = state.savedSegment === "applied" ? state.appliedIds : state.savedIds;
  const rows = [["Джерело", "Посада", "Компанія", "Зарплата", "Локація", "Збіг %", "Посилання"]];
  for (const v of state.vacancies) {
    if (!set.has(v.id)) continue;
    rows.push([v.source_label, v.title, v.company, v.salary || "", v.location || "", String(v.match_score || 0), v.url]);
  }
  const csv = rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `job-radar-${state.savedSegment}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
  showToast("CSV експортовано");
}

function switchTab(tab) {
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach((n) => n.classList.remove("active"));
  document.getElementById(`tab-${tab}`)?.classList.add("active");
  document.querySelector(`.nav-item[data-tab="${tab}"]`)?.classList.add("active");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function initEvents() {
  // Bottom nav
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Theme & refresh
  document.getElementById("themeBtn").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  });
  document.getElementById("refreshBtn").addEventListener("click", () => loadVacancies(true));

  // Search & sort
  const searchInput = document.getElementById("searchInput");
  const clearBtn = document.getElementById("clearSearchBtn");
  searchInput.addEventListener("input", () => {
    state.search = searchInput.value;
    clearBtn.classList.toggle("hidden", !state.search);
    renderFeed();
  });
  clearBtn.addEventListener("click", () => {
    searchInput.value = "";
    state.search = "";
    clearBtn.classList.add("hidden");
    renderFeed();
  });
  document.getElementById("sortSelect").addEventListener("change", (e) => {
    state.sort = e.target.value;
    renderFeed();
  });

  // Source chips
  document.getElementById("sourceChips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    document.querySelectorAll("#sourceChips .chip").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    state.sourceFilter = chip.dataset.source;
    renderFeed();
  });

  // Quick toggles
  document.getElementById("toggleNewOnly").addEventListener("click", (e) => {
    state.newOnly = !state.newOnly;
    e.currentTarget.classList.toggle("active", state.newOnly);
    renderFeed();
  });
  document.getElementById("toggleRemoteOnly").addEventListener("click", (e) => {
    state.remoteOnly = !state.remoteOnly;
    e.currentTarget.classList.toggle("active", state.remoteOnly);
    renderFeed();
  });

  // Card delegation
  document.getElementById("feedList").addEventListener("click", handleCardAction);
  document.getElementById("savedList").addEventListener("click", handleCardAction);

  // Saved segments
  ["saved", "applied", "hidden"].forEach((seg) => {
    const btnId = seg === "saved" ? "segSaved" : seg === "applied" ? "segApplied" : "segHidden";
    document.getElementById(btnId).addEventListener("click", (e) => {
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      e.currentTarget.classList.add("active");
      state.savedSegment = seg;
      renderSaved();
    });
  });
  document.getElementById("exportSavedCsvBtn").addEventListener("click", exportSavedCsv);
  document.getElementById("clearHiddenBtn").addEventListener("click", () => {
    state.hiddenIds.clear();
    persistSets();
    renderFeed();
    renderSaved();
    showToast("Всі сховані вакансії повернено");
  });

  // Filters form
  document.getElementById("fMinScore").addEventListener("input", (e) => {
    document.getElementById("fMinScoreVal").textContent = e.target.value;
  });
  document.getElementById("saveFiltersBtn").addEventListener("click", () => {
    state.filters = {
      include_keywords: parseList(document.getElementById("fInclude").value),
      boost_keywords: parseList(document.getElementById("fBoost").value),
      exclude_keywords: parseList(document.getElementById("fExclude").value),
      locations: parseList(document.getElementById("fLocations").value),
      min_salary_usd: Number(document.getElementById("fMinSalary").value || 0),
      min_match_score: Number(document.getElementById("fMinScore").value || 0),
      remote_only: document.getElementById("fRemoteOnly").checked,
    };
    saveJson(STORAGE_KEYS.filters, state.filters);
    renderFeed();
    showToast("Фільтри застосовано ✓");
    switchTab("feed");
  });
  document.getElementById("exportFiltersBtn").addEventListener("click", exportFiltersJson);
  document.getElementById("resetFiltersBtn").addEventListener("click", () => {
    state.filters = { ...DEFAULT_FILTERS };
    saveJson(STORAGE_KEYS.filters, state.filters);
    hydrateFilterForm();
    renderFeed();
    showToast("Скинуто до базових фільтрів QA");
  });

  // Open-in-Android-apps toggle
  const openAppsToggle = document.getElementById("openInAppsToggle");
  if (openAppsToggle) {
    openAppsToggle.checked = Boolean(state.openInApps);
    openAppsToggle.addEventListener("change", () => {
      state.openInApps = openAppsToggle.checked;
      saveJson(STORAGE_KEYS.openInApps, state.openInApps);
      renderFeed();
      renderSaved();
      showToast(state.openInApps ? "Вакансії відкриватимуться в додатках" : "Вакансії відкриватимуться в браузері");
    });
  }

  // ntfy.sh controls
  const topicInput = document.getElementById("ntfyTopicInput");
  const savedTopic = loadJson(STORAGE_KEYS.ntfyTopic, "") || generateTopic();
  topicInput.value = savedTopic;
  saveJson(STORAGE_KEYS.ntfyTopic, savedTopic);
  topicInput.addEventListener("change", () => saveJson(STORAGE_KEYS.ntfyTopic, topicInput.value.trim()));

  document.getElementById("genTopicBtn").addEventListener("click", () => {
    const t = generateTopic();
    topicInput.value = t;
    saveJson(STORAGE_KEYS.ntfyTopic, t);
    showToast("Згенеровано нову приватну тему");
  });
  document.getElementById("copyTopicBtn").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(topicInput.value.trim());
      showToast("Тему скопійовано ✓");
    } catch {
      topicInput.select();
      showToast("Виділено — натисни Копіювати");
    }
  });
  document.getElementById("testNtfyBtn").addEventListener("click", async () => {
    const topic = topicInput.value.trim();
    const status = document.getElementById("ntfyStatus");
    if (!topic) {
      status.textContent = "Спочатку вкажи тему ntfy.";
      return;
    }
    status.textContent = "Надсилаю тест...";
    try {
      const resp = await fetch("https://ntfy.sh/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic,
          title: "Job Radar — Тестове сповіщення",
          message: "Якщо ти бачиш це на Android, push-сповіщення працюють ідеально!",
          priority: 4,
          tags: ["briefcase", "white_check_mark"],
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      status.textContent = "✓ Надіслано! Перевір додаток ntfy на телефоні.";
    } catch (err) {
      status.textContent = `Не вдалося надіслати: ${err.message}`;
    }
  });

  // Web Notifications & VAPID
  const vapidInput = document.getElementById("vapidPublicKeyInput");
  vapidInput.value = loadJson(STORAGE_KEYS.vapidKey, "");
  vapidInput.addEventListener("change", () => saveJson(STORAGE_KEYS.vapidKey, vapidInput.value.trim()));

  document.getElementById("enableNotifBtn").addEventListener("click", async () => {
    const status = document.getElementById("webNotifStatus");
    if (!("Notification" in window)) {
      status.textContent = "Цей браузер не підтримує Notifications API.";
      return;
    }
    const perm = await Notification.requestPermission();
    updateNotifBadge();
    status.textContent = perm === "granted" ? "✓ Дозвіл надано!" : "Дозвіл не надано.";
  });
  document.getElementById("testWebNotifBtn").addEventListener("click", () => {
    if ("Notification" in window && Notification.permission === "granted") {
      notifyBrowser("Job Radar — Тест", "Сповіщення всередині Android PWA працюють!");
      document.getElementById("webNotifStatus").textContent = "✓ Тестове сповіщення показано.";
    } else {
      showToast("Спочатку натисни «Увімкнути сповіщення»");
    }
  });
  document.getElementById("subscribePushBtn").addEventListener("click", async () => {
    const status = document.getElementById("webNotifStatus");
    const pubKey = vapidInput.value.trim();
    if (!pubKey) {
      status.textContent = "Вкажи VAPID Public Key.";
      return;
    }
    if (!state.swRegistration) {
      status.textContent = "Service Worker ще не готовий.";
      return;
    }
    try {
      const sub = await state.swRegistration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(pubKey),
      });
      const json = JSON.stringify([sub]);
      await navigator.clipboard.writeText(json);
      status.textContent = "✓ PushSubscription скопійовано! Додай у GitHub Secret PUSH_SUBSCRIPTIONS.";
    } catch (err) {
      status.textContent = `Помилка підписки: ${err.message}`;
    }
  });

  // Banners
  document.getElementById("dismissDemoBtn").addEventListener("click", () => {
    document.getElementById("demoBanner").classList.add("hidden");
  });
  document.getElementById("dismissInstallBtn").addEventListener("click", () => {
    document.getElementById("installBanner").classList.add("hidden");
  });
  document.getElementById("installBtn").addEventListener("click", async () => {
    if (!state.deferredInstallPrompt) return;
    state.deferredInstallPrompt.prompt();
    await state.deferredInstallPrompt.userChoice;
    state.deferredInstallPrompt = null;
    document.getElementById("installBanner").classList.add("hidden");
  });

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstallPrompt = e;
    document.getElementById("installBanner").classList.remove("hidden");
  });
}

async function registerSW() {
  if (!("serviceWorker" in navigator)) return;
  try {
    state.swRegistration = await navigator.serviceWorker.register("./sw.js");
  } catch (err) {
    console.warn("SW registration skipped:", err);
  }
}

function init() {
  const savedTheme = loadJson(STORAGE_KEYS.theme, null);
  const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  applyTheme(savedTheme || (prefersDark ? "dark" : "light"));

  hydrateFilterForm();
  initEvents();
  updateNotifBadge();
  registerSW();

  const hash = window.location.hash.replace("#", "");
  if (["feed", "saved", "filters", "alerts"].includes(hash)) {
    switchTab(hash);
  }

  loadVacancies(false);
}

document.addEventListener("DOMContentLoaded", init);
