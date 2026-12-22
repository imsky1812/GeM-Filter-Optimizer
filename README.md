# 🚀 GeM Filter Optimizer

[![License](https://img.shields.io/badge/License-Commercial-blue.svg)](#license)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/Frontend-React%2018-61DAFB.svg)](https://reactjs.org/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](https://www.docker.com/)

**Find the filter combinations that make your listing the cheapest one buyers see on the Government e-Marketplace (GeM).**

---

## 🎯 Overview

GeM ranks listings by price within a filtered set of specifications. Pick the right combination of "golden filters" and your price becomes the lowest valid one (**L1**) in that niche.

This tool scans a GeM category for its golden filters, then asks GeM itself how many listings match each filter combination and what the cheapest one costs. Before reporting a win, it checks the cheapest listings' prices on their own product pages, because GeM's search results can show out-of-date prices.

## 💎 What it does

- 🕷️ **Category scan**: reads products and golden filters through GeM's JSON API, up to 50 pages per category. Short category links from GeM's homepage are followed to the real category automatically.
- 🧠 **Chain hunt**: searches combinations of up to 4 golden filters across the whole category and reports the widest niches where you would be L1. See [How the chain hunt works](#-how-the-chain-hunt-works).
- 🎯 **Surgical strike**: paste a competitor's listing URL. It reads their specs, matches them to golden filters, and tests other filter values that would exclude them. Claimed wins are re-priced from product pages, and values GeM doesn't recognise are labelled as such rather than shown as empty niches.
- 🛡️ **WAF-aware fetching**: one long-lived headless Chromium, at most 8 pages in flight, retries with backoff, slower retry rounds when GeM throttles product pages, and a cookie refresh when GeM expires the session.
- ⚡ **Caching**: scans for 30 minutes (up to 100 entries), filter queries for 10 minutes and product pages for 20 minutes. Trying a second price in the same category reuses most of the first search.

---

## 🧠 How the chain hunt works

The engine is `backend/niche_search.py`:

1. **Start from your product.** It reads your GeM listing (or takes the specs you pick) and only searches filter values your product has. Your own listing is never counted as a rival.
2. **Measure every value.** Each one is queried once. GeM returns the exact number of matching listings and the cheapest of them.
3. **Combine filters.** It tries the most promising combinations first, up to 4 filters deep and up to 220 combination queries. It skips a combination when a listing at or below your price is known to match it too.
4. **Check real prices.** In up to 4 rounds, it opens the product pages of the cheapest listings in each candidate niche. The true prices and specs it finds guide the next round.
5. **Read whole niches.** Niches of up to 100 listings are read in full, up to about 300 extra pages per search. That is what confirms a win.
6. **Report.** Confirmed wins come first, then likely ones, widest niche first, up to 25.

| Status | Meaning |
|---|---|
| `WIN` | Confirmed: every rival in the niche was priced from its own product page, and all cost more than you |
| `LIKELY` | The 24 cheapest were opened, at least 80% could be priced, and none undercut you. The rest weren't checked |
| `UNVERIFIED` | Search prices put you first, but too few pages could be read. Listed separately, never as a win |
| `PARTIAL` | Someone is at or below your price; the closest niches are shown |
| `UNREACHABLE` | GeM didn't answer or kept refusing requests, so there is no verdict |

**Re-check now** reads one niche again without using any cached prices. Use it right before acting on a result.

If GeM starts refusing requests, the search pauses once, then stops and says so.

Measured in December 2026: 75 seconds for a printer (263 listings) and about 2 minutes for a chair (46,735 listings). Products with more winning niches take longer, because more pages are read.

---

## 📁 Technical Architecture

```
GeM-Filter-Optimizer/
├── Dockerfile                 # Single-container image (frontend build + backend + Chromium)
├── docker-compose.yml         # Runs that image on port 8000
├── run_production.bat         # Windows launcher for non-technical users
├── DEPLOYMENT_GUIDE.md        # Hosting on Vercel + Oracle Cloud
├── backend/
│   ├── main.py                # FastAPI entry point, routes, search jobs, URL validation, static mounting
│   ├── niche_search.py        # Chain hunt engine: GeM-measured niches + product-page price checks
│   ├── crawler.py             # BrowserManager (shared async Playwright) + GeMCrawler
│   ├── scraper.py             # GeMScraper: surgical strike
│   ├── chain_hunt.py          # Previous engine, no longer routed; niche_search.py reuses its price helpers
│   ├── l1_surpasser.py        # Standalone sequential L1 elimination engine (CLI + /api/l1-surpass)
│   ├── gem_utils.py           # Shared helpers: name matching, price/URL/spec parsing, seller ids
│   ├── test_*.py              # Regression tests
│   ├── Dockerfile             # API-only image, for hosting the backend separately
│   └── requirements.txt
├── deploy/oracle/             # Oracle Cloud VM setup: setup.sh, docker-compose.yml, Caddyfile (HTTPS)
├── docs/runbook.html          # Status and remaining steps for hosting and the location filter
└── frontend/
    ├── src/
    │   ├── App.jsx             # Landing page, then wizard (Category → Price → Analysis → Results)
    │   ├── components/         # Landing, UrlInput, PriceInput, ToolChoice, ChainHuntResults,
    │   │                       # SpecPicker, SurgicalStrike, CompetitorSpecsModal, Header, StepIndicator
    │   ├── usePointerSpotlight.js  # Cursor glow effect
    │   └── index.css           # Design tokens, dark/light theme, motion, layout
    └── vite.config.js
```

---

## 🛠️ Tech Stack

**Backend**
- [FastAPI](https://fastapi.tiangolo.com/) + Uvicorn: API server
- [Playwright](https://playwright.dev/python/) (Chromium, headless): the fetch layer. GeM's WAF blocks plain HTTP clients, so every request goes through a real browser context, managed by a single long-lived `BrowserManager` (dedicated asyncio event loop, page pool, cookie refresh)
- BeautifulSoup4 + lxml: product-page spec parsing
- Pydantic: request models

**Frontend**
- React 18 + Vite 5, with no state library; wizard state lives in `App.jsx`
- Plain CSS with a token system (`index.css`); theme switching via a `data-theme` attribute on `:root`
- [@phosphor-icons/react](https://phosphoricons.com/): icon set
- Google Fonts: **Cormorant Garamond** (headings), **Jost** (body), **Karla** (small text), **Playfair Display** (numbers), **Space Mono** (monospace)

---

## 🚀 Deployment Scenarios

### Scenario A: Automated Local Launch (Windows)
Requires Python and Node.js.
1. Download or clone this repository.
2. Double-click **`run_production.bat`**.
3. It builds the frontend, creates a Python virtual environment, installs dependencies **and headless Chromium**, then serves the app at `http://localhost:8000`.

### Scenario B: Docker, everything in one container
```bash
docker-compose up --build -d
```
The image installs Chromium during the build and serves the app on port `:8000`.

Run **one worker**. Each worker process starts its own Chromium, its own caches, its own search jobs and its own 8-page budget against GeM, so extra workers multiply memory use and request bursts, and a search started on one worker can't be found by another.

### Scenario C: Standard Dev Setup
```bash
# Terminal 1: Backend
cd backend
pip install -r requirements.txt
playwright install chromium        # one-time: Playwright ships no browser itself
uvicorn main:app --reload --port 8000

# Terminal 2: Frontend (http://localhost:3000)
cd frontend
npm install
npm run dev
```

### Scenario D: Hosted on the internet
Frontend on Vercel, backend as a Docker container on a VM (Oracle Cloud's Always Free tier fits). The backend can't run on Vercel itself: it needs a real Chromium and searches take minutes. See **[DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)**.

### Tests
The tests use stand-ins for GeM. They need `pytest` and `httpx`, which `requirements.txt` doesn't include:

```bash
cd backend
pip install pytest httpx
python -m pytest -q --ignore=test_niche_search.py --ignore=test_chain_hunt_jobs.py
python test_niche_search.py
python test_chain_hunt_jobs.py
```

The last two are plain scripts that exit when they finish, which crashes pytest if it tries to collect them. Every other test file can also be run directly with `python <file>`.

---

## 🔌 API

All routes live under `/api`. Interactive docs are at `/api/docs`.

| Method | Route | Purpose |
|---|---|---|
| GET | `/` | Service name and version |
| GET | `/health` | Service status and whether the browser is alive |
| GET | `/locations` | States/UTs (not used by the UI) |
| POST | `/scrape` | Scan a category: products + golden filters |
| POST | `/chain-hunt/jobs` | Start a chain hunt in the background; returns a `jobId` (used by the UI) |
| GET | `/chain-hunt/jobs/{job_id}` | Job status (`queued`, `running`, `done`, `error`) and the result |
| POST | `/chain-hunt/recheck` | Re-read one niche with fresh prices; polled like a search |
| POST | `/my-product` | The seller's own listing: its price and golden-filter values |
| POST | `/chain-hunt` | The same search as one request, held open until it finishes |
| POST | `/surgical-strike` | Counter-filters against one competitor listing |
| POST | `/product-specs` | Live specs for a single product |
| POST | `/l1-surpass` | Standalone sequential elimination engine (not used by the UI) |
| DELETE | `/cache` | Clear the scan cache (not the chain hunt's caches) |

Two background searches run at a time and others wait in a queue. Jobs are kept in memory for an hour after they start, and a server restart loses them.

Every URL these endpoints accept is opened by the server's own browser, so only GeM hosts (`gem.gov.in`, `mkp.gem.gov.in`, `mkp.gemorion.org`, and their subdomains) are allowed.

---

## 🔧 Configuration

- `VITE_API_ORIGIN`: read when the frontend is **built**. Set it to the backend's origin when the two are hosted separately. Unset, the frontend calls `/api` on its own origin, which Vite proxies to `:8000` in dev.
- `ALLOWED_ORIGINS`: comma-separated origins allowed to call the API from another domain. Unset, the default, means same-origin only.
- `PORT`: port for the API-only image in `backend/Dockerfile` (default `8000`).

The server logs its fetches, failed checks and WAF-blocked responses, so a "no path found" result can be traced back to real data rather than a swallowed failure.

---

## ⚠️ Known limitations

- **No location filter.** GeM ignored the location value the tool used to send: every state returned the same listing count. GeM fills in its own location filter only for logged-in users, so the dropdown was removed. See [`docs/runbook.html`](docs/runbook.html).
- **A search isn't always exhaustive.** Large categories can use up the 220 combination queries, and filter values the tool never saw can't be tried. The results page lists these gaps under "Limits of this search".
- **GeM rejects some filter values.** Some values shown on product pages return zero results when searched. They are reported as unrecognised and not used.
- **A likely win isn't a sure one.** Listings beyond the ones opened may have dropped their price. Prices can also change after any search, so re-check before acting.
- **Your other listings count as rivals.** Only the listing you paste is left out.
- **Some short category links may not resolve.** If a scan returns 422, open the category on GeM and copy the full URL from the address bar.
- **GeM may refuse cloud servers.** Hosting outside a home or office connection hasn't been proven yet.
- **`/l1-surpass` has never completed a real end-to-end run** and no part of the UI calls it. Treat it as unverified.

---

## 🗓️ Recent Updates

- **Reliable wins.** Searches start from your own product, wins are marked confirmed or likely, and any niche can be re-checked.
- **New chain hunt engine.** GeM counts and prices each combination across the whole category, replacing the in-memory search of a sample.
- **Prices checked on product pages.** GeM's search results lag behind price cuts, which made some reported wins wrong.
- **Searches run as background jobs**, so a proxy timeout can't cut off a search that takes minutes.
- **Category aliases are followed** to the real category URL.
- **Redesigned results page**, including where prices came from and the limits of each search.
- **Hosting setup** for Vercel and Oracle Cloud.

See the git history for earlier changes.

---

<a id="license"></a>

## ⚖️ Legal & Licensing
Commercial software, all rights reserved. The source being visible does not grant an open-source license; contact the repository owner for permission to use, copy or redistribute it.

This software is a competitive analysis instrument. It reads publicly accessible, unauthenticated data feeds published by the destination web resources for information synthesis only. The user assumes adherence to target domain guidelines.

***

**Built for Scale. Created for Results.** 📈
