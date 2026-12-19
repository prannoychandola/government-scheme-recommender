# Sarkari Saathi — Scheme Discovery & Application Workspace

[![Tests](https://github.com/prannoychandola/government-scheme-recommender/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/prannoychandola/government-scheme-recommender/actions/workflows/tests.yml)

A full-stack Python web application for discovering, comparing and tracking Indian public schemes. Built with **Flask, SQLite, HTML/CSS and JavaScript**, with a transparent rule-based recommendation engine.

**[Live Flask + SQLite application](https://government-scheme-recommender.onrender.com/)** · **[Instant browser demo](https://prannoychandola.github.io/government-scheme-recommender/)** · **[Automated checks](https://github.com/prannoychandola/government-scheme-recommender/actions)** · **[Deployment implementation commit](https://github.com/prannoychandola/government-scheme-recommender/commit/a3a5675842e4da7fe042dbc5a7fea2b74cac3a0b)**

> Independent educational project, not a government service. Catalogue records are directory-level entries, not independently verified eligibility rules. Confirm current terms on official portals. Do not enter Aadhaar numbers, bank details, passwords or other sensitive identifiers.

![Sarkari Saathi dashboard running locally](docs/dashboard-preview.jpg)

## Quick product tour

**Current deployment:** the database-backed release was successfully deployed to Render on 18 December 2026 (IST). The public dashboard returned 100 catalogue entries in 9 focus areas, and a live save/remove smoke check confirmed server-side shortlist writes. The temporary verification entry was removed.

1. Open **Explore**; search, choose a focus area or browse the catalogue pages.
2. Open a scheme's details and select up to three records to compare.
3. Open **Find matches** and follow the guided questions to inspect explainable recommendations.
4. Save a candidate to **My shortlist** and update its self-reported tracking status.

The demo requires no account. It does not submit applications, determine eligibility, or synchronize with government services.

## Product workflows

- **Explore:** searchable, paginated catalogue of 100 distinct scheme records across nine focus areas; sort by name, filter by category, inspect detailed criteria.
- **Find matches:** guided nine-step questionnaire, with eight optional questions, backend validation and explainable rule-based recommendations. Unknown criteria are flagged, rather than treated as confirmed matches.
- **Compare:** choose two or three schemes and inspect requirements and benefits side by side.
- **My shortlist:** save schemes to a private server-side workspace, track progress as saved, researching, ready to apply, or applied, and remove individual entries or the entire shortlist. Statuses are user-reported, not synchronized with government portals.
- **Responsive UI:** desktop and mobile layouts, loading, empty and retry states, form labels, keyboard-operable controls, accessible native dialogs and reduced-motion support.

## Architecture

```text
Browser (HTML / CSS / JS)
  ├─ Catalogue search, filters and comparison
  ├─ Guided matching state (temporary)
  └─ Shortlist UI
            │ JSON REST API + signed session cookie
            ▼
Flask application (app.py)
  ├─ Chat workflow + profile validation (backend/chatbot.py)
  ├─ Rule-based ranking (backend/recommender.py)
  └─ SQLite data access (backend/database.py)
            │ parameterized queries / transactions
            ▼
SQLite database
  ├─ categories      (1) ── (N) schemes
  ├─ workspaces      (1) ── (N) saved_schemes
  └─ schemes         (1) ── (N) saved_schemes
            ▲
            │ validated, transactional catalogue import
CSV source — data/government_schemes.csv
```

| Layer | Technology / rationale |
| --- | --- |
| Frontend | Flask-rendered HTML shell, CSS, vanilla JavaScript and Fetch; no build chain required |
| Backend | Python 3.11+, Flask application factory and JSON API |
| Storage | SQLite with foreign keys, transactions, WAL, indexes and versioned schema |
| Data ingestion | CSV validation, stable scheme IDs, SHA-256 fingerprint, idempotent reseeding |
| Matching | Deterministic filters and relative rule-match ranking |
| Deployment | Gunicorn, Render blueprint, health endpoint |
| Quality | Python unittest integration & unit tests; GitHub Actions; Playwright smoke test |

### Database design and ownership

| Table | Key and purpose |
| --- | --- |
| `categories` | Category name primary key |
| `schemes` | Scheme ID primary key; category FK, all original catalogue fields, ordering, active flag |
| `workspaces` | Random anonymous workspace ID; last change timestamp |
| `saved_schemes` | Composite key (workspace ID, scheme ID), both foreign keys; status, created and updated timestamps |
| `metadata` | Catalogue fingerprint to avoid unnecessary reseeds |

Workspace IDs and CSRF tokens are generated server-side and carried in a signed, HttpOnly, SameSite cookie. Every write is scoped to the current workspace and checks the CSRF token. Parameterized SQL prevents user input from being interpreted as SQL. A repeated save is idempotent and does not reset tracking status. Catalogue updates mark removed records inactive without breaking saved-record references.

There is no account authentication or cross-device sync. Questionnaire answers are sent for calculation but are not written to SQLite or the session cookie. Workspaces logically expire after 30 days since the last change, with expired rows removed on startup or subsequent write operations. The application does not provide audit logging of sensitive input.

## API

All endpoints return JSON; API responses use `Cache-Control: no-store`.

| Method | Route | Behavior |
| --- | --- | --- |
| GET | `/api/health` | Database readiness and scheme count |
| GET | `/api/categories` | Focus areas and their counts |
| GET | `/api/schemes?q=scholarship&category=Education+and+scholarships&page=1&limit=12&sort=name` | Search, filter, sort, page and total count |
| GET | `/api/scheme/<id>` | Full scheme record |
| GET | `/api/compare?id=EDU001&id=EDU002` | Ordered comparison of 2–3 different records |
| POST | `/api/chat` | Validate current answer and return next question or candidates |
| POST | `/api/recommend` | Return ranked candidates for a supplied profile |
| GET | `/api/workspace` | Current browser's shortlist, status counts, CSRF token |
| PUT | `/api/workspace/schemes/<id>` | Idempotently save a scheme |
| PATCH | `/api/workspace/schemes/<id>` | Update status with `{"status":"researching"}` |
| DELETE | `/api/workspace/schemes/<id>` | Remove a saved scheme |
| DELETE | `/api/workspace` | Delete all saves and rotate workspace identity |

Workspace mutations require the browser session cookie and the `X-CSRF-Token` header obtained from `GET /api/workspace`. Invalid inputs return structured errors with appropriate 400, 403, 404 or 413 responses. For backward compatibility, catalogue requests without a page or limit return all matching records.

### Example

```bash
curl 'http://127.0.0.1:5000/api/schemes?q=scholarship&page=1&limit=5'
curl 'http://127.0.0.1:5000/api/compare?id=EDU001&id=EDU002'
curl -X POST http://127.0.0.1:5000/api/recommend \
  -H 'Content-Type: application/json' \
  -d '{"profile":{"interests":["Education and scholarships"],"age":21,"employment_status":"Student"}}'
```

## Recommendation approach

The catalogue is matched against the supplied focus area and explicit known eligibility fields. Known conflicts can exclude a scheme. Relevant fields contribute to a relative score, while missing rules or incomplete answers generate verification notes. The engine produces reasons and a verification status for each candidate. It does **not** use an LLM or a trained ML model; the score is not an approval probability. Catalogue quality limits recommendation quality.

## Local development

```bash
git clone https://github.com/prannoychandola/government-scheme-recommender.git
cd government-scheme-recommender
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. The application initializes its database and private development signing key in the ignored `instance/` directory. Configure `DATABASE_PATH` and `SECRET_KEY` for a stable production environment; set `SESSION_COOKIE_SECURE=true` when using HTTPS.

## Testing

```bash
python -m unittest discover -s tests -v
```

The 30-test Python suite covers catalogue contracts, recommendation rules and validation, chat transitions, filtered and paginated queries, comparisons, workspace CRUD/idempotency, cross-browser isolation, CSRF validation, restart persistence, catalogue reseeding, expiry and security headers.

To exercise the frontend in Chromium:

```bash
python -m pip install playwright
python -m playwright install chromium
python scripts/browser_smoke.py
```

The browser smoke test starts an isolated temporary application server and runs desktop and mobile workflows. GitHub Actions runs the Python suite on Python 3.11 and 3.12 and the browser smoke test on Chromium.

## Deployment and trade-offs

The free Render blueprint runs Gunicorn with a health check. The local SQLite file and signing key are ignored by Git; **Render free web services do not provide persistent local disks**, so a restart or redeploy may lose saved workspaces. For durable single-instance deployment, configure a persistent volume and point `DATABASE_PATH` to it; use a stable secret. For horizontally scaled deployments, migrate to a shared managed relational database (such as PostgreSQL) and add operational monitoring and authentication if cross-device accounts are needed. This project does not claim those capabilities are already deployed.

SQLite and ordinary indexed filters are appropriate for a 100-record catalogue and lightweight anonymous tracking. There are no external API dependencies for normal discovery, no AI inference cost, and no fake live government application tracking. The dataset is not real-time; improvements to scheme-specific source verification remain necessary.

## Project layout

```text
app.py                    Flask API, cookies, validation, security headers
backend/database.py       SQLite schema, ingestion, reads and writes
backend/chatbot.py        Guided questionnaire
backend/recommender.py    Catalogue contract, matching engine
data/                     CSV seed catalogue
templates/index.html      Application shell
static/css/style.css      Responsive design
static/js/script.js       Browser navigation, networking and state
tests/                    Python unit and integration tests
scripts/browser_smoke.py   Real-browser workflow smoke test
.github/workflows/         CI
render.yaml               Deployment configuration
```

## Instant GitHub Pages fallback

The static deployment builds from the same public CSV and guided-question constants as the Flask application. It uses the same interface for browsing, filtering, comparison, guided rule matching and shortlist tracking. No Python or database is running on Pages: JavaScript performs the matching locally and stores only saved scheme IDs and statuses in browser storage, separate from the live workspace. Answers remain in tab memory. Browser-only demo parity is checked against the Python engine across 221 test profiles and 36 guided responses, plus catalogue, comparison and workspace tests; the same desktop/mobile UI smoke test runs on the generated site.

    python scripts/test_static_parity.py
    python scripts/build_pages.py _site
    python -m http.server 8000 --directory _site

The static demo is intended for instant portfolio exploration during Render cold starts; the live application remains the canonical backend and database demonstration. The catalogue is a bundled educational snapshot, not a verified government eligibility determination.

**Verified 19 December 2026 (IST):** [Backend tests](https://github.com/prannoychandola/government-scheme-recommender/actions/runs/50495408377) and [static build, parity tests, desktop/mobile smoke, and Pages deployment](https://github.com/prannoychandola/government-scheme-recommender/actions/runs/50495408375) passed. The deployed static catalogue loaded all 100 records in nine categories, and the guided browser-only flow returned 12 example candidates. The live Flask health endpoint also returned ready with SQLite and 100 schemes.
