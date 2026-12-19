# Job Radar — Android PWA + 24/7 моніторинг QA вакансій

Зручний мобільний **PWA-додаток для Android**, який автоматично (кожні 15 хв, **безкоштовно 24/7** через GitHub Actions) перевіряє нові вакансії на:

- **Djinni** (`djinni.co`)
- **DOU** (`jobs.dou.ua`)
- **Work.ua** (`work.ua`)
- **Robota.ua** (`robota.ua`)
- **LinkedIn / Indeed / Google Alerts** (через RSS або email-сповіщення IMAP)

Базовий профіль уже налаштовано під **QA Engineer (Manual & Web), Kyiv / Remote** (ключові слова: `Manual`, `Web`, `SaaS`, `Functional`, `Regression`, `SQL`, `PostgreSQL`, `REST API`, `Postman`, `DevTools`, `Grafana`, `Jira`, `Analytics`, `CRM`).

---

## Швидкий запуск 24/7 (≈ 5 хвилин, безкоштовно)

### 1. Залий проект у приватний або публічний репозиторій GitHub
> ⚠️ Якщо хочеш хостити PWA на безкоштовному **GitHub Pages**, створи **публічний** репозиторій — і **не коміть** файли резюме, якщо не хочеш, щоб вони були публічними (`Vadym_Povar_QA_Engineer_CV.*`).

```bash
git add .github config docs scraper requirements.txt requirements-push.txt tests README.md .gitignore
git commit -m "feat: add Job Radar PWA and 24/7 monitor"
git branch -M main
git remote add origin https://github.com/<ТВІЙ_ЛОГІН>/job-radar.git
git push -u origin main
```

### 2. Увімкни GitHub Pages (це буде твій Android-додаток)
1. Відкрий репозиторій → **Settings → Pages**.
2. **Source**: `Deploy from a branch`.
3. **Branch**: `main`, папка **`/docs`**, натисни **Save**.
4. Через 1 хвилину додаток буде доступний за адресою:
   `https://<ТВІЙ_ЛОГІН>.github.io/job-radar/`

### 3. Встанови додаток на головний екран Android
1. Відкрий посилання в **Chrome** на Android.
2. Натисни **«Встановити»** у банері або **⋮ → Додати на головний екран / Установити додаток**.
3. Додаток відкриватиметься як нативний (повноекранний, з власною іконкою, офлайн-кешем і темною темою).

### 4. Увімкни миттєві push-сповіщення 24/7

#### Варіант А (найпростіший): **ntfy.sh**
1. Встанови безкоштовний додаток **ntfy** з Google Play.
2. У **Job Radar** відкрий вкладку **Сповіщення** → скопіюй згенеровану тему (наприклад `job-radar-qa-8f3c1a2b90`).
3. У додатку **ntfy** натисни **+** і підпишись на цю тему.
4. У GitHub репозиторії відкрий **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `NTFY_TOPIC`
   - Secret: твоя тема (`job-radar-qa-8f3c1a2b90`)
5. Запусти **Actions → Job Radar Monitor → Run workflow** (можна поставити галочку `test_notify`, щоб одразу перевірити пуш на телефоні).

#### Варіант Б: Нативний Web Push прямо у PWA (VAPID)
- Згенеруй ключі (`npx web-push generate-vapid-keys` або `pywebpush`).
- Додай `VAPID_PUBLIC_KEY` у вкладку **Сповіщення** в додатку → скопіюй `PushSubscription JSON`.
- Додай GitHub Secrets: `VAPID_PRIVATE_KEY`, `PUSH_SUBSCRIPTIONS`, `VAPID_SUBJECT` (`mailto:you@example.com`).

#### Варіант В (опційно): Telegram-бот
- Додай GitHub Secrets `TELEGRAM_BOT_TOKEN` і `TELEGRAM_CHAT_ID` — бот автоматично дублюватиме сповіщення.

---

## Як додати LinkedIn / Indeed

LinkedIn блокує прямий парсинг без авторизації, тому в проекті передбачено 2 безпечні способи:
1. **Email Alerts (IMAP)**: увімкни сповіщення про вакансії на окрему пошту Gmail (app password) → додай secrets `IMAP_HOST=imap.gmail.com`, `IMAP_USER`, `IMAP_PASSWORD` і постав `"enabled": true` у `config/filters.json → sources.email_alerts`.
2. **RSS-посилання**: встав RSS-лінк у `config/filters.json → sources.custom_rss.feeds` та увімкни `"enabled": true`.

---

## Локальний запуск і перевірка

```bash
# Згенерувати демо-стрічку для перегляду інтерфейсу
python -m scraper.main --demo

# Запустити локальний веб-сервер для PWA
python -m http.server 8000 --directory docs

# Запустити реальну перевірку сайтів без запису
python -m scraper.main --dry-run

# Запустити автотести
python -m unittest discover -s tests -v
```

> Примітка: на Windows **Service Worker** працює на `http://localhost:8000` (та на будь-якому `https://` домені, включно з GitHub Pages). Деякі сайти (наприклад, Work.ua або Robota.ua) періодично можуть обмежувати запити з дата-центрів — у такому разі у вкладці **Сповіщення → Стан джерел** буде видно статус кожного сайту без падіння всього моніторингу.
