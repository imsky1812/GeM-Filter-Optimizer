"""
crawler.py — Playwright-based GeM Category Crawler (async-Playwright backed)

Architecture:
  BrowserManager — runs ONE async_playwright() browser on a single dedicated
                   background thread with its own asyncio event loop. All
                   real browser I/O happens as coroutines there, so many
                   pages can be in flight at once with genuine network
                   overlap (await page.goto() yields control back to the
                   loop while waiting on the network).
  GeMCrawler     — high-level category/product crawling.

Playwright's *sync* API can only be driven from the exact OS thread that
created it — calling page.goto() from a ThreadPoolExecutor worker thread
raises "Cannot switch to a different thread". The async API doesn't have
that restriction as long as everything runs on the loop that owns it, which
is exactly what BrowserManager provides.

Every other module in this app (scraper.py, l1_surpasser.py, chain_hunt.py,
main.py) stays fully synchronous and unaware of any of this: GeMCrawler and
BrowserManager expose plain, thread-safe, *blocking* methods that submit a
coroutine to the background loop (via asyncio.run_coroutine_threadsafe) and
block the calling thread for the result. Callers can keep firing off many
concurrent requests from a ThreadPoolExecutor exactly as before — each one
safely bridges into the shared event loop, where the actual page operations
genuinely interleave instead of serializing or crashing.
"""

import re
import html
import json
import time
import random
import logging
import asyncio
import threading
from typing import Optional
from urllib.parse import urlencode, urlparse, parse_qs

from bs4 import BeautifulSoup

from gem_utils import (
    HTML_PARSER,
    build_product_url,
    extract_inline_specs,
    extract_specs_from_soup,
    make_name_resolver,
    normalize_filter_value,
    parse_fragment_params,
    parse_price,
    pull_facet_values,
    live_price_from_page,
    seller_key,
    to_key,
)

logger = logging.getLogger("gem-crawler")

# Unfiltered result count per category, so a filtered query can be checked
# against it (see _unfiltered_total_async). {(base_url, location, base_params): (ts, total)}
_baseline_cache: dict = {}
_BASELINE_TTL = 900

# Substrings seen in real crashes of the underlying Playwright driver
# connection (e.g. the Chromium process dying mid-session). Playwright's own
# Browser.is_connected() does NOT reliably flip to False for these -- it's
# only updated by an explicit close, not by the transport pipe dying -- so
# BrowserManager tracks this itself instead of trusting is_connected().
_DRIVER_CRASH_SIGNATURES = (
    "Connection closed while reading from the driver",
    "Target page, context or browser has been closed",
    "Browser has been closed",
)


def _is_driver_crash_error(e: Exception) -> bool:
    msg = str(e)
    return any(sig in msg for sig in _DRIVER_CRASH_SIGNATURES)


def _looks_like_login_redirect(current_url: str) -> bool:
    """True if a page navigation landed on GeM's homepage/login instead of
    the requested page -- the signature of an expired/invalid session."""
    final_url = current_url.strip("/")
    return "mkp.gem.gov.in" in final_url and (
        final_url == "https://mkp.gem.gov.in" or "login" in final_url.lower()
    )


async def _page_body(page, response) -> str:
    """
    The raw body of a navigation's response, falling back to the rendered DOM.

    Never read JSON through page.content() alone: Chromium shows a JSON
    response inside its viewer's <pre>, and serializing the DOM HTML-escapes
    &, < and > in that text -- "Steel & Aluminium" comes back as
    "Steel &amp; Aluminium", corrupting names and filter values.
    """
    if response is not None:
        try:
            return await response.text()
        except Exception:
            pass
    return await page.content()


def _extract_json_text(body: str) -> Optional[str]:
    """
    Return the JSON text in a response body, or None if it isn't JSON.
    Also accepts Chromium's rendered JSON viewer, undoing its HTML escaping.
    """
    stripped = body.strip()
    if stripped.startswith("{"):
        return stripped
    m = re.search(r"<pre[^>]*>(.*?)</pre>", body, re.DOTALL)
    if m:
        text = html.unescape(m.group(1)).strip()
        if text.startswith("{"):
            return text
    return None


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# BROWSER MANAGER — async Playwright on a dedicated background event loop
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class BrowserManager:
    """
    Thread-safe singleton owning a persistent async Playwright Chromium
    instance on a dedicated background thread. Exposes a synchronous,
    blocking facade (`run`, `fetch`, `fetch_many`, ...) so the rest of the
    app never has to know or care that Playwright is async underneath.
    """

    _instance = None
    _lock = threading.Lock()

    # Max pages kept warm / in flight at once (also the real concurrency
    # ceiling — GeM's WAF tends to flag bursts above ~8 simultaneous requests)
    _POOL_SIZE = 8

    _VIEWPORTS = [
        {"width": 1920, "height": 1080},
        {"width": 1366, "height": 768},
        {"width": 1536, "height": 864},
        {"width": 1440, "height": 900},
        {"width": 1280, "height": 720},
    ]

    _USER_AGENTS = [
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
    ]

    def __init__(self):
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._loop_ready = threading.Event()

        self._playwright = None
        self._browser = None
        self._context = None
        self._initialized = False
        # Set by _fetch_one_async when it observes a driver-crash signature.
        # is_connected() doesn't reliably detect this, so we track it
        # ourselves and force a relaunch on the next _ensure_initialized_async.
        self._crash_detected = False

        # asyncio primitives — must be created on (or after) the loop starts
        self._init_lock: Optional[asyncio.Lock] = None
        self._pool_lock: Optional[asyncio.Lock] = None
        self._page_slots: Optional[asyncio.Semaphore] = None
        self._page_pool: list = []
        self._cookie_refresh_lock: Optional[asyncio.Lock] = None

    @classmethod
    def get_instance(cls) -> "BrowserManager":
        """Get or create the singleton BrowserManager."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    # ── Background event loop lifecycle ───────────────────────────────────

    def _ensure_loop(self):
        """
        Start the dedicated background thread + event loop, once.

        Thread.is_alive() goes True the instant .start() runs — well before
        _run_loop() below has actually assigned self._loop — so a thread
        that only takes the fast path on is_alive() can race ahead of
        initialization and call run_coroutine_threadsafe(coro, None). Every
        caller (fast path or not) must wait on _loop_ready before
        proceeding; the wait is a no-op once it's already set.
        """
        if self._loop_thread and self._loop_thread.is_alive():
            self._loop_ready.wait(timeout=10)
            return
        with BrowserManager._lock:
            if self._loop_thread and self._loop_thread.is_alive():
                self._loop_ready.wait(timeout=10)
                return

            self._loop_ready.clear()

            def _run_loop():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                self._init_lock = asyncio.Lock()
                self._pool_lock = asyncio.Lock()
                self._page_slots = asyncio.Semaphore(self._POOL_SIZE)
                self._cookie_refresh_lock = asyncio.Lock()
                self._loop_ready.set()
                loop.run_forever()

            self._loop_thread = threading.Thread(
                target=_run_loop, daemon=True, name="playwright-loop"
            )
            self._loop_thread.start()
            self._loop_ready.wait(timeout=10)

    # Longest a caller thread waits on one bridged coroutine. Generous (a big
    # fetch_many batch legitimately takes minutes), but finite so a hung
    # browser can't pin request threads forever.
    _RUN_TIMEOUT = 600

    def run(self, coro, timeout: float = _RUN_TIMEOUT):
        """
        Thread-safe bridge: submit a coroutine to the background event loop
        and block the calling thread until it completes. Safe to call from
        any thread, including ThreadPoolExecutor workers — this is the only
        supported way to touch Playwright from outside the loop thread.
        Raises TimeoutError (and cancels the coroutine) after `timeout` seconds.
        """
        self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout=timeout)
        except TimeoutError:
            fut.cancel()
            raise

    # ── Browser lifecycle (executes ON the background loop) ───────────────

    async def _ensure_initialized_async(self):
        if self._initialized and self._browser and self._browser.is_connected() and not self._crash_detected:
            return

        async with self._init_lock:
            if self._initialized and self._browser and self._browser.is_connected() and not self._crash_detected:
                return

            logger.info("[BrowserManager] Launching Chromium...")
            try:
                from playwright.async_api import async_playwright

                if self._playwright:
                    try:
                        await self._playwright.stop()
                    except Exception:
                        pass

                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--disable-dev-shm-usage",
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-features=VizDisplayCompositor",
                    ],
                )

                viewport = random.choice(self._VIEWPORTS)
                ua = random.choice(self._USER_AGENTS)

                self._context = await self._browser.new_context(
                    viewport=viewport,
                    user_agent=ua,
                    locale="en-IN",
                    timezone_id="Asia/Kolkata",
                    java_script_enabled=True,
                    ignore_https_errors=True,
                    extra_http_headers={
                        "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8",
                        "Accept-Encoding": "gzip, deflate, br",
                        "Upgrade-Insecure-Requests": "1",
                    },
                )

                # Apply stealth: override webdriver detection
                await self._context.add_init_script("""
                    Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                    Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
                    Object.defineProperty(navigator, 'languages', {get: () => ['en-IN', 'en', 'hi']});
                    window.chrome = {runtime: {}};
                """)

                # Everything we read -- JSON, and the server-rendered HTML that
                # carries specs and prices -- arrives in the document itself.
                # Images, media and fonts are pure memory cost: a burst of
                # product-page checks that loaded them exhausted Chromium on a
                # low-memory machine (net::ERR_INSUFFICIENT_RESOURCES).
                async def _skip_heavy(route):
                    if route.request.resource_type in ("image", "media", "font"):
                        await route.abort()
                    else:
                        await route.continue_()
                await self._context.route("**/*", _skip_heavy)

                # Warm up: navigate to GeM homepage to establish cookies.
                # One-time cost at startup, not per-request, so a fixed
                # settle wait here is fine (unlike the old per-fetch sleep).
                page = await self._context.new_page()
                try:
                    await page.goto("https://mkp.gem.gov.in/", timeout=30000, wait_until="domcontentloaded")
                    await page.wait_for_timeout(2000)
                    cookies = await self._context.cookies()
                    logger.info(f"[BrowserManager] Warmed up. Cookies: {len(cookies)}")
                except Exception as e:
                    logger.warning(f"[BrowserManager] Warmup partial: {e}")
                finally:
                    await page.close()

                async with self._pool_lock:
                    self._page_pool = []
                self._initialized = True
                self._crash_detected = False
                logger.info("[BrowserManager] Chromium ready.")

            except Exception as e:
                logger.error(f"[BrowserManager] Failed to launch: {e}")
                raise RuntimeError(
                    "Playwright browser launch failed. "
                    "Run: pip install playwright && playwright install chromium"
                ) from e

    async def acquire_page_async(self):
        """Acquire a page for one operation, reusing a warm one when available."""
        await self._ensure_initialized_async()
        await self._page_slots.acquire()
        async with self._pool_lock:
            if self._page_pool:
                page = self._page_pool.pop()
                if not page.is_closed():
                    return page
        try:
            return await asyncio.wait_for(self._context.new_page(), timeout=20)
        except BaseException:
            # BaseException, not Exception: a cancelled fetch raises
            # CancelledError here, and must not walk off holding a slot.
            self._page_slots.release()
            raise

    async def release_page_async(self, page, discard: bool = False):
        """
        Return a page to the pool for reuse, or close it if the pool is full,
        the page is dead, or `discard` says the page just failed or hung.
        """
        try:
            async with self._pool_lock:
                keep = (not discard and len(self._page_pool) < self._POOL_SIZE
                        and not page.is_closed())
                if keep:
                    self._page_pool.append(page)
            # Close OUTSIDE the lock, and never wait on it for long. A starved
            # renderer can hang page.close(); awaited under the lock, that one
            # hang blocked every other acquire and release, and the whole hunt
            # stalled with no error.
            if not keep:
                await asyncio.wait_for(page.close(), timeout=5)
        except Exception:
            pass
        finally:
            self._page_slots.release()

    async def refresh_cookies_async(self):
        await self._ensure_initialized_async()
        # Serialize refreshes: this opens a page outside the _page_slots
        # pool (a refresh can be triggered by a caller that's already
        # holding a slot, so gating it on the same semaphore risks
        # deadlock). The lock instead caps concurrent refreshes to one at
        # a time, so a session expiry hitting many in-flight fetches at
        # once can't spawn an unbounded number of extra pages simultaneously.
        async with self._cookie_refresh_lock:
            page = await self._context.new_page()
            try:
                await page.goto("https://mkp.gem.gov.in/", timeout=30000, wait_until="domcontentloaded")
                cookies = await self._context.cookies()
                logger.info(f"[BrowserManager] Cookies refreshed: {len(cookies)}")
            except Exception as e:
                logger.warning(f"[BrowserManager] Cookie refresh failed: {e}")
            finally:
                try:
                    await asyncio.wait_for(page.close(), timeout=5)
                except Exception:
                    pass

    # ── Low-level fetch primitive (used by scraper.py / l1_surpasser.py) ──

    async def _fetch_one_async(self, url: str, timeout: int, retries: int) -> str:
        """
        Fetch a URL, returning its text content. Retries transient failures
        with backoff, refreshes cookies on a redirect-to-login, and -- only
        for non-JSON (real HTML) responses -- waits briefly for client-side
        content to render. No blind sleep for JSON: it needs no JS
        execution, so domcontentloaded is already enough.

        Each attempt runs under one deadline. Playwright bounds page.goto,
        but not response.text() or page.content(), and a starved renderer
        can sit in either forever while holding one of the pool's few page
        slots; once they were all held, every fetch in the process waited
        and a hunt stalled with no error at all. A page that fails or times
        out is closed rather than pooled, so the next fetch never inherits
        a wedged tab.
        """
        attempt_budget = timeout / 1000 + 15

        async def _attempt(page):
            response = await page.goto(url, timeout=timeout, wait_until="domcontentloaded")
            json_text = _extract_json_text(await _page_body(page, response))
            if json_text is not None:
                return "ok", json_text
            # Detect GeM redirecting us to the homepage/login (session invalid)
            if _looks_like_login_redirect(page.url):
                return "login", page.url
            # A real HTML page: give client-rendered content a moment to appear.
            try:
                await page.wait_for_selector(
                    "h1, #feature_groups, .specifications, #search-result-items",
                    timeout=3000,
                )
            except Exception:
                pass
            return "ok", await page.content()

        last_err = None
        for attempt in range(retries):
            page = await self.acquire_page_async()
            failed = False
            try:
                outcome, value = await asyncio.wait_for(_attempt(page), attempt_budget)
                if outcome == "ok":
                    return value
                # outcome == "login"
                if attempt < retries - 1:
                    logger.warning(f"[Crawler] Redirect detected to {value}, refreshing session cookies...")
                    try:
                        await asyncio.wait_for(self.refresh_cookies_async(), 45)
                    except Exception as e:
                        logger.warning(f"[Crawler] Cookie refresh didn't finish: {e}")
                    continue
                # Last attempt: don't return the login page as if it were
                # valid content -- raise so the caller sees a real failure.
                raise RuntimeError(f"GeM redirected to login/homepage on final attempt: {value}")
            except Exception as e:
                failed = True
                last_err = e if str(e) else TimeoutError(f"no response within {attempt_budget:.0f}s")
                logger.warning(f"[Crawler] Fetch attempt {attempt + 1}/{retries} failed for {url}: {last_err}")
                if _is_driver_crash_error(e):
                    logger.error(
                        "[BrowserManager] Driver crash detected -- marking browser dead "
                        "so the next request forces a relaunch instead of reusing it."
                    )
                    self._crash_detected = True
                if attempt < retries - 1:
                    await asyncio.sleep(1 * (attempt + 1))
            finally:
                await self.release_page_async(page, discard=failed)
        raise RuntimeError(f"Fetch failed after {retries} attempts: {last_err}")

    async def fetch_async(self, url: str, timeout: int = 30000, retries: int = 3) -> str:
        """Awaitable fetch for code already running on the background loop."""
        return await self._fetch_one_async(url, timeout, retries)

    def fetch(self, url: str, timeout: int = 30000, retries: int = 3) -> str:
        """Synchronous, thread-safe single-URL fetch. Blocks the caller."""
        return self.run(self._fetch_one_async(url, timeout, retries))

    def fetch_many(self, urls: list, timeout: int = 15000, retries: int = 2,
                   concurrency: Optional[int] = None) -> list:
        """
        Synchronous, thread-safe multi-URL fetch with GENUINE concurrent
        network I/O (all URLs are in flight on the background loop at once,
        via asyncio.gather). Returns a list aligned with `urls`; failed
        entries are None instead of raising, so one bad page doesn't sink
        the batch.
        """
        # Bound each URL's whole retry cycle, so one wedged page costs that
        # URL rather than the batch. The clock starts once the URL holds a
        # turn, not while it queues behind the rest of the batch -- otherwise
        # a long batch times out its own tail before fetching it.
        # Cancellation still runs the fetch's finally-block, which hands its
        # page slot back.
        per_url = (timeout / 1000) * retries + 10

        async def _gather():
            turns = asyncio.Semaphore(min(concurrency or self._POOL_SIZE, self._POOL_SIZE))

            async def one(u):
                async with turns:
                    return await asyncio.wait_for(
                        self._fetch_one_async(u, timeout, retries), per_url)

            return await asyncio.gather(*(one(u) for u in urls), return_exceptions=True)
        results = self.run(_gather())
        return [r if not isinstance(r, Exception) else None for r in results]

    # ── Public sync facade ──────────────────────────────────────────────

    def refresh_cookies(self):
        self.run(self.refresh_cookies_async())

    def warm_up(self):
        """Launch Chromium and establish GeM session cookies now, instead of on the first request."""
        self.run(self._ensure_initialized_async())

    def shutdown(self):
        """Gracefully close the browser and stop the background loop."""
        if self._loop_thread and self._loop_thread.is_alive():
            async def _shutdown_async():
                try:
                    if self._context:
                        await self._context.close()
                    if self._browser:
                        await self._browser.close()
                    if self._playwright:
                        await self._playwright.stop()
                except Exception:
                    pass

            try:
                self.run(_shutdown_async())
            except Exception:
                pass
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
                self._loop_thread.join(timeout=5)
            except Exception:
                pass

        self._initialized = False
        self._context = None
        self._browser = None
        self._playwright = None
        self._page_pool = []
        self._loop = None
        self._loop_thread = None
        logger.info("[BrowserManager] Shutdown complete.")

    @property
    def is_alive(self) -> bool:
        return bool(
            self._initialized and self._browser and self._browser.is_connected()
            and not self._crash_detected
        )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# GEM CRAWLER — High-level crawling API (sync facade over the async core)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class GeMCrawler:
    """
    GeM category and product page crawler. Every public method here is a
    plain, thread-safe, blocking call — safe to invoke from a
    ThreadPoolExecutor worker, a FastAPI sync route, or anywhere else.
    Internally, work that touches Playwright is defined as a coroutine and
    submitted to BrowserManager's background loop.

    Provides three core methods:
      crawl_category()   — Full category scrape with products + filters
      crawl_product()    — Single product page spec extraction
      crawl_filtered_prices() — Category scrape with golden filters applied
    """

    # All 36 Indian States and Union Territories
    INDIAN_STATES = [
        "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh",
        "Assam", "Bihar", "Chandigarh", "Chhattisgarh",
        "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa",
        "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir",
        "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep",
        "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
        "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim",
        "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
        "West Bengal",
    ]

    def __init__(self):
        self._bm = BrowserManager.get_instance()

    # ── Category Crawl (JSON-first, Playwright-fallback) ──────────────────────

    def crawl_category(
        self,
        url: str,
        location: str = "",
        max_pages: int = 50,
        extra_filters: Optional[dict] = None,
    ) -> dict:
        """
        Crawl a GeM category listing page.

        Strategy (Hybrid):
          1. Try JSON API first (fast, and now genuinely parallel across pages)
          2. If JSON fails or returns incomplete data, fall back to Playwright DOM extraction
          3. Extract golden filters from facets (API) or sidebar (DOM)
          4. Enrich product specs via product detail pages where needed

        Returns:
        {
            "products": [...],
            "filters": [...],
            "productCount": N,
            "filterCount": N,
            "totalResults": N,
            "url": str,
            "location": str,
            "crawlMethod": "json" | "playwright" | "hybrid",
        }
        """
        url = url.strip()
        if not url.startswith("http"):
            url = "https://" + url

        base_url, fragment_params = self._normalize_url(url)
        if extra_filters:
            fragment_params.update(extra_filters)

        # ── Attempt 1: JSON API (fast path) ──────────────────────────────────
        json_result = self._try_json_crawl(base_url, fragment_params, location, max_pages)

        # ── Attempt 1b: the URL may be one of GeM's short category aliases ───
        if not (json_result and json_result.get("products")):
            canonical = self._resolve_canonical_category(base_url)
            if canonical:
                logger.info(f"[Crawler] {base_url} looks like an alias; following canonical {canonical}")
                alt = self._try_json_crawl(canonical, fragment_params, location, max_pages)
                if alt and alt.get("products"):
                    json_result = alt
                    base_url = canonical

        if json_result and json_result.get("products"):
            products = json_result["products"]
            filters = json_result["filters"]

            # Check spec completeness — if > 70% have empty specs, we need Playwright enrichment
            specs_populated = sum(1 for p in products if p.get("specs"))
            spec_ratio = specs_populated / len(products) if products else 0

            if spec_ratio < 0.3 and len(products) > 0:
                logger.info(
                    f"[Crawler] JSON specs sparse ({spec_ratio:.0%}). "
                    f"Enriching top products via Playwright..."
                )
                products = self._enrich_products_playwright(products, filters)
                json_result["products"] = products
                json_result["crawlMethod"] = "hybrid"

            # Rebuild filter values from enriched specs
            if filters:
                filters = self._rebuild_filter_values(products, filters)
                json_result["filters"] = filters
                json_result["filterCount"] = len(filters)

            return json_result

        # ── Attempt 2: Playwright full render (fallback) ─────────────────────
        logger.info("[Crawler] JSON API failed. Falling back to Playwright rendering...")
        return self._playwright_crawl(base_url, fragment_params, location, max_pages)

    _CANONICAL_RE = re.compile(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)', re.I)

    def _resolve_canonical_category(self, url: str) -> Optional[str]:
        """
        Follow a short GeM category link to the real category URL.

        The links on GeM's own homepage (e.g. /computer-printer-0901print/search)
        are aliases: they serve the single-page app instead of JSON, so a scrape
        of one finds nothing. The rendered page names the real category in
        <link rel="canonical">, which does serve JSON.
        """
        try:
            html = self._bm.fetch(url, timeout=30000, retries=2)
        except Exception as e:
            logger.warning(f"[Crawler] Could not load {url} to look for a canonical link: {e}")
            return None

        m = self._CANONICAL_RE.search(html)
        if not m:
            return None

        canonical = m.group(1).strip().split("#")[0].split("?")[0].rstrip("/")
        host = (urlparse(canonical).hostname or "").lower()
        if not (host.endswith("gem.gov.in") or host.endswith("gemorion.org")):
            return None
        if not canonical.endswith("/search"):
            canonical += "/search"
        return None if canonical.rstrip("/") == url.rstrip("/") else canonical

    # ── Product Detail Crawl ─────────────────────────────────────────────────

    def crawl_product(self, product_url: str) -> dict:
        """Crawl a single product detail page. Extracts full specs from the rendered DOM."""
        try:
            return self._bm.run(self._crawl_product_async(product_url))
        except Exception as e:
            logger.error(f"[Crawler] Product crawl failed for {product_url}: {e}")
            return {"name": "", "price": 0, "specs": {}, "brand": "", "url": product_url}

    async def _crawl_product_async(self, product_url: str) -> dict:
        page = await self._bm.acquire_page_async()
        try:
            await page.goto(product_url, timeout=25000, wait_until="domcontentloaded")

            if _looks_like_login_redirect(page.url):
                logger.warning(
                    f"[Crawler] Product page redirected to login ({page.url}), "
                    "refreshing session cookies and retrying once..."
                )
                await self._bm.refresh_cookies_async()
                await page.goto(product_url, timeout=25000, wait_until="domcontentloaded")
                if _looks_like_login_redirect(page.url):
                    raise RuntimeError(
                        f"GeM redirected to login even after cookie refresh: {page.url}"
                    )

            # Wait for spec tables to load (event-driven — returns as soon
            # as they appear instead of always blocking for a fixed duration)
            try:
                await page.wait_for_selector(
                    "#feature_groups, .specifications, .product-specification", timeout=8000
                )
            except Exception:
                pass

            specs = await self._extract_specs_from_dom_async(page)
            name = ""
            price = 0
            brand = ""

            try:
                name_el = await page.query_selector("h1, .product-name, .product-title")
                if name_el:
                    name = (await name_el.inner_text()).strip()[:150]
            except Exception:
                pass

            try:
                for sel in [".final-price", ".offer_price", ".our_price", "[class*='price']"]:
                    price_el = await page.query_selector(sel)
                    if price_el:
                        price = self._parse_price(await price_el.inner_text()) or 0
                        if price > 0:
                            break
            except Exception:
                pass

            try:
                brand_el = await page.query_selector(".brand-name, [class*='brand']")
                if brand_el:
                    brand = (await brand_el.inner_text()).strip()
            except Exception:
                pass

            return {
                "name": name,
                "price": price,
                "specs": specs,
                "brand": brand,
                "url": product_url,
            }
        finally:
            await self._bm.release_page_async(page)

    # ── Filtered Category Crawl (for chain hunt verification) ────────────────

    def crawl_filtered_prices(
        self,
        url: str,
        filters: dict,
        location: str = "",
        seller_price: Optional[int] = None,
        max_pages: int = 2,
    ) -> dict:
        """
        Fast price-only crawl with filters applied.
        Returns min price, total count, and seller count.
        Used by chain hunt and L1 surpasser for verification.

        `max_pages=1` reads only the cheapest page: enough for GeM's exact
        count and floor, at half the requests, for exploring many niches.
        """
        try:
            return self._bm.run(self._crawl_filtered_prices_async(url, filters, location, max_pages))
        except Exception as e:
            logger.error(f"[Crawler] Filtered crawl failed: {e}")
            return {"min_price": None, "total": 0, "product_count": 0, "seller_count": 0, "error": True}

    async def _unfiltered_total_async(self, base_url: str, location: str, base_params: dict):
        """
        Result count for this category with no spec filters applied, cached
        per category. Used to spot a filter GeM silently ignored: an
        unrecognised key is dropped rather than rejected, and the response
        then describes the whole category while looking like a real answer.
        """
        key = (base_url, (location or "").lower(), tuple(sorted(base_params.items())))
        cached = _baseline_cache.get(key)
        if cached and time.time() - cached[0] < _BASELINE_TTL:
            return cached[1]

        query = {"page": 1, "format": "json"}
        for k, v in base_params.items():
            if k.lower() not in ("page", "format", "sort_type"):
                query[k] = normalize_filter_value(v)
        if location and location.lower() not in ("", "all india", "all"):
            query["localized_search"] = location

        try:
            json_text = _extract_json_text(
                await self._bm.fetch_async(f"{base_url}?{urlencode(query)}", timeout=20000, retries=3)
            )
            if json_text is None:
                return None
            total = json.loads(json_text).get("number_of_results", 0)
        except Exception as e:
            logger.warning(f"[Crawler] Baseline total fetch failed for {base_url}: {e}")
            return None

        _baseline_cache[key] = (time.time(), total)
        return total

    async def _crawl_filtered_prices_async(self, url: str, filters: dict, location: str,
                                           max_pages: int = 2) -> dict:
        """
        Every request here goes through BrowserManager.fetch_async, which
        retries with backoff. GeM aborts a navigation now and then
        (net::ERR_ABORTED); doing a bare page.goto meant one such abort threw
        the whole verification away, and the chain hunt silently dropped that
        candidate path as if it had been checked and rejected.
        """
        base_url, fragment_params = self._normalize_url(url)
        base_params = {k: v for k, v in fragment_params.items() if k not in filters}
        fragment_params.update(filters)

        query_params = {"page": 1, "format": "json", "sort_type": "price_in_asc"}
        for k, v in fragment_params.items():
            if k.lower() not in ("page", "format", "sort_type"):
                query_params[k] = self._normalize_filter_value(v)
        if location and location.lower() not in ("", "all india", "all"):
            query_params["localized_search"] = location

        failed = {"min_price": None, "total": 0, "product_count": 0,
                  "seller_count": 0, "error": True}

        api_url = f"{base_url}?{urlencode(query_params)}"
        try:
            text = await self._bm.fetch_async(api_url, timeout=20000, retries=3)
        except Exception as e:
            logger.warning(f"[Crawler] Filtered-price fetch failed after retries for {api_url}: {e}")
            return failed

        json_text = _extract_json_text(text)
        if json_text is None:
            # A WAF block page, login redirect, or captcha interstitial also
            # fails this parse -- that is NOT the same thing as GeM telling us
            # the niche is genuinely empty. Callers rely on `error` to tell
            # "0 real results" apart from "couldn't even read a response".
            logger.warning(
                f"[Crawler] Filtered-price response wasn't JSON for {api_url} "
                f"-- treating as a failed verification, not a real 0. "
                f"First 200 chars: {text[:200]!r}"
            )
            return failed

        data = json.loads(json_text)
        total = data.get("number_of_results", 0)
        catalogs = data.get("catalogs", [])

        prices = []
        sellers = set()
        products_out = []

        def collect(items):
            for cat in items:
                price = int(cat.get("final_price", {}).get("value", 0))
                if price <= 0:
                    continue
                prices.append(price)
                sid = seller_key(cat.get("seller", {}))
                if sid:
                    sellers.add(sid)
                products_out.append({
                    "id": str(cat.get("id", "")),
                    "name": cat.get("title", ""),
                    "price": price,
                    "seller": cat.get("seller", {}).get("name", ""),
                    "seller_id": sid,
                    "brand": cat.get("brand", ""),
                    "url": self._build_product_url(cat),
                })

        collect(catalogs)

        # Further pages. Optional: a failure here leaves what was read intact
        # rather than sinking the verification.
        page, got = 1, len(catalogs)
        while page < max_pages and got < total:
            page += 1
            try:
                query_params["page"] = page
                more_text = _extract_json_text(
                    await self._bm.fetch_async(f"{base_url}?{urlencode(query_params)}",
                                               timeout=15000, retries=2)
                )
                more = json.loads(more_text).get("catalogs", []) if more_text else []
            except Exception as e:
                logger.info(f"[Crawler] Page {page} skipped for {base_url}: {e}")
                break
            if not more:
                break
            collect(more)
            got += len(more)

        # Did GeM actually apply our filters? An unrecognised key is silently
        # dropped, and the response then describes the whole category -- a
        # wrong answer that looks like a real one.
        ignored = False
        if filters:
            baseline = await self._unfiltered_total_async(base_url, location, base_params)
            if baseline and total == baseline:
                logger.warning(
                    f"[Crawler] Filters {list(filters)} returned the unfiltered category "
                    f"total ({total}) -- GeM ignored them, so this is not a verification."
                )
                ignored = True

        return {
            "min_price": min(prices) if prices else None,
            "total": total,
            "product_count": len(prices),
            "seller_count": len(sellers),
            "products": products_out,
            "error": False,
            "ignored": ignored,
        }

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # INTERNAL: JSON API Crawl (fast path)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def _try_json_crawl(
        self, base_url: str, extra_params: dict, location: str, max_pages: int
    ) -> Optional[dict]:
        """Try to crawl via JSON API. Returns None if JSON is unavailable."""
        try:
            query_params = {"page": 1, "format": "json"}
            for k, v in extra_params.items():
                if k.lower() not in ("page", "format"):
                    query_params[k] = v
            if location and location.lower() not in ("", "all india", "all"):
                query_params["localized_search"] = location

            api_url = f"{base_url}?{urlencode(query_params)}"
            logger.info(f"[Crawler] JSON attempt: {api_url}")

            text1 = self._bm.fetch(api_url)
            if not text1.strip().startswith("{"):
                return None
            data1 = json.loads(text1)

            total_results = data1.get("number_of_results", 0)
            catalogs1 = data1.get("catalogs", [])
            facets = data1.get("facets", {})

            if not catalogs1:
                return None

            per_page = max(len(catalogs1), 10)
            total_pages = max(1, -(-total_results // per_page))
            total_pages = min(total_pages, max_pages)

            # Parse page 1 products
            all_products = []
            for cat in catalogs1:
                p = self._parse_catalog_item(cat)
                if p:
                    all_products.append(p)

            # Fetch remaining pages — GENUINELY concurrent (all in flight on
            # the background event loop at once via asyncio.gather)
            if total_pages > 1:
                page_urls = []
                for pg in range(2, total_pages + 1):
                    params = dict(query_params)
                    params["page"] = pg
                    page_urls.append(f"{base_url}?{urlencode(params)}")

                page_texts = self._bm.fetch_many(page_urls, timeout=15000, retries=2)
                for pg, text in zip(range(2, total_pages + 1), page_texts):
                    if not text or not text.strip().startswith("{"):
                        continue
                    try:
                        pg_data = json.loads(text)
                    except json.JSONDecodeError:
                        logger.warning(f"[Crawler] JSON page {pg}: invalid JSON")
                        continue
                    for cat in pg_data.get("catalogs", []):
                        p = self._parse_catalog_item(cat)
                        if p:
                            all_products.append(p)

            # Parse filters from facets
            filters = self._parse_facets(facets)

            return {
                "products": all_products,
                "filters": filters,
                "productCount": len(all_products),
                "filterCount": len(filters),
                "totalResults": total_results,
                "url": base_url,
                "location": location or "All India",
                "crawlMethod": "json",
            }
        except Exception as e:
            logger.warning(f"[Crawler] JSON crawl failed: {e}")
            return None

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # INTERNAL: Playwright Full Render (fallback)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def _playwright_crawl(
        self, base_url: str, extra_params: dict, location: str, max_pages: int
    ) -> dict:
        """Full Playwright render-based crawl for when JSON API is unavailable."""
        try:
            return self._bm.run(self._playwright_crawl_async(base_url, extra_params, location))
        except Exception as e:
            logger.error(f"[Crawler] Playwright crawl failed: {e}")
            return {
                "products": [],
                "filters": [],
                "productCount": 0,
                "filterCount": 0,
                "totalResults": 0,
                "url": base_url,
                "location": location or "All India",
                "crawlMethod": "playwright",
                "error": str(e),
            }

    async def _playwright_crawl_async(self, base_url: str, extra_params: dict, location: str) -> dict:
        page = await self._bm.acquire_page_async()
        try:
            url = base_url
            if extra_params:
                qs = urlencode({k: v for k, v in extra_params.items()
                               if k.lower() not in ("format",)})
                if qs:
                    url += "?" + qs

            logger.info(f"[Crawler] Playwright render: {url}")
            await page.goto(url, timeout=30000, wait_until="networkidle")

            if _looks_like_login_redirect(page.url):
                logger.warning(
                    f"[Crawler] Playwright render redirected to login ({page.url}), "
                    "refreshing session cookies and retrying once..."
                )
                await self._bm.refresh_cookies_async()
                await page.goto(url, timeout=30000, wait_until="networkidle")
                if _looks_like_login_redirect(page.url):
                    raise RuntimeError(
                        f"GeM redirected to login even after cookie refresh: {page.url}"
                    )

            products = await self._extract_products_from_dom_async(page)
            filters = await self._extract_filters_from_dom_async(page)

            return {
                "products": products,
                "filters": filters,
                "productCount": len(products),
                "filterCount": len(filters),
                "totalResults": len(products),
                "url": base_url,
                "location": location or "All India",
                "crawlMethod": "playwright",
            }
        finally:
            await self._bm.release_page_async(page)

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # INTERNAL: Playwright Enrichment
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def _enrich_products_playwright(self, products: list, filters: list) -> list:
        """
        Enrich products that have empty specs by visiting their detail pages.
        Only enriches the cheapest 15 products (most relevant for L1 analysis).
        Runs all detail-page visits concurrently via asyncio.gather.
        """
        golden_names = {f["filterName"] for f in filters if f.get("isGolden")}
        to_enrich = []

        for p in sorted(products, key=lambda x: x["price"]):
            if len(to_enrich) >= 15:
                break
            if not p.get("specs") and p.get("productUrl"):
                to_enrich.append(p)
            elif p.get("specs") and golden_names:
                spec_keys_lower = {k.lower() for k in p["specs"].keys()}
                golden_covered = sum(1 for gn in golden_names if gn.lower() in spec_keys_lower)
                if golden_covered < len(golden_names) * 0.3 and p.get("productUrl"):
                    to_enrich.append(p)

        if not to_enrich:
            return products

        logger.info(f"[Crawler] Enriching {len(to_enrich)} products (concurrent)...")

        async def _enrich_all():
            async def enrich_one(product):
                url = product.get("productUrl", "")
                if not url:
                    return product
                try:
                    detail = await self._crawl_product_async(url)
                    if detail.get("specs"):
                        product["specs"] = {**product.get("specs", {}), **detail["specs"]}
                except Exception as e:
                    logger.warning(f"[Crawler] Enrich failed for {url}: {e}")
                return product

            return await asyncio.gather(*(enrich_one(p) for p in to_enrich), return_exceptions=True)

        try:
            self._bm.run(_enrich_all())
        except Exception as e:
            logger.warning(f"[Crawler] Enrichment batch failed: {e}")

        return products

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # DOM EXTRACTION HELPERS (async — run on the background loop)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    async def _extract_products_from_dom_async(self, page) -> list:
        """Extract products from the fully rendered category page DOM."""
        products = []

        cards = await page.query_selector_all(
            "#search-result-items li, "
            ".product-wrapper, .catalog-item, .product-card, "
            ".product-item, .product_card, .product-tuple, "
            ".product-grid-item"
        )

        if not cards:
            links = await page.query_selector_all("a[href*='/p-']")
            seen = set()
            card_candidates = []
            for link in links:
                href = await link.get_attribute("href") or ""
                if re.search(r'/p-\d+-\d+-cat\.html', href):
                    parent = await link.evaluate_handle(
                        "el => el.closest('li, div.product-card, div[class*=product]') || el.parentElement.parentElement"
                    )
                    parent_el = parent.as_element()
                    if parent_el:
                        key = await parent_el.evaluate("el => el.outerHTML.substring(0, 100)")
                        if key not in seen:
                            seen.add(key)
                            card_candidates.append(parent_el)
            cards = card_candidates

        for card in cards:
            try:
                link_el = await card.query_selector("a[href*='/p-']")
                if not link_el:
                    continue

                href = await link_el.get_attribute("href") or ""
                product_url = href if href.startswith("http") else f"https://mkp.gem.gov.in{href}"

                m = re.search(r'/p-(\d+)-(\d+)-cat\.html', product_url)
                if not m:
                    continue

                variant_id = f"{m.group(1)}-{m.group(2)}"

                name_el = await card.query_selector(".product-title, .title, .product-name, h5, h4, [class*='title']")
                if not name_el:
                    name_el = link_el
                name = ((await name_el.inner_text()) if name_el else "").strip()[:150]

                price = 0
                price_el = await card.query_selector(".final-price, .price, .offer_price, [class*='price']")
                if price_el:
                    price = self._parse_price(await price_el.inner_text()) or 0
                if price <= 0:
                    continue

                brand_el = await card.query_selector(".brand, .brand-name, [class*='brand']")
                brand = ((await brand_el.inner_text()) if brand_el else "").strip()

                seller_el = await card.query_selector(".seller-name, .seller, [class*='seller']")
                seller = ((await seller_el.inner_text()) if seller_el else "").strip()

                products.append({
                    "id": variant_id,
                    "name": name,
                    "price": price,
                    "brand": brand,
                    "seller": seller,
                    "sellerType": "",
                    "productUrl": product_url,
                    "specs": {},
                })
            except Exception as e:
                logger.warning(f"[Crawler] DOM card parse error: {e}")
                continue

        return products

    async def _extract_filters_from_dom_async(self, page) -> list:
        """Extract golden filters from the rendered sidebar."""
        filters = []

        sidebar = await page.query_selector(
            "#facets, #filters, .facets-container, .sidebar, "
            "#search-facets, .filter-sidebar"
        )
        if not sidebar:
            return filters

        facet_blocks = await sidebar.query_selector_all(
            ".facet, .filter-section, .facet-list, [class*='filter-group']"
        )

        for block in facet_blocks:
            try:
                title_el = await block.query_selector("h5, h6, .facet-title, [class*='title']")
                if not title_el:
                    continue
                filter_name = (await title_el.inner_text()).strip().replace(":", "")
                if not filter_name or len(filter_name) > 80:
                    continue

                classes = await block.get_attribute("class") or ""
                is_golden = "golden" in classes.lower()
                if not is_golden:
                    title_classes = await title_el.get_attribute("class") or ""
                    is_golden = "golden" in title_classes.lower()
                if not is_golden:
                    name_lower = filter_name.lower()
                    is_golden = any(k in name_lower for k in ("make in india", "mse", "startup", "pac"))

                filter_key = await block.get_attribute("id") or await block.get_attribute("data-facet") or self._to_key(filter_name)
                vals = []
                val_elements = await block.query_selector_all("label, .facet-values li, [class*='option']")
                for vel in val_elements:
                    val_text = (await vel.inner_text()).strip()
                    val_text = re.sub(r'\s*\(\d+\)\s*$', '', val_text).strip()
                    if val_text and val_text.lower() not in ("true", "false", "null", "all", ""):
                        if val_text not in vals:
                            vals.append(val_text)

                if not vals:
                    continue

                filters.append({
                    "filterName": filter_name,
                    "filterKey": filter_key,
                    "values": vals[:20],
                    "isGolden": is_golden,
                    "type": "spec" if not is_golden else "golden",
                })
            except Exception as e:
                logger.warning(f"[Crawler] Filter block parse error: {e}")
                continue

        return filters

    async def _extract_specs_from_dom_async(self, page) -> dict:
        """Extract all specifications from a rendered product detail page."""
        specs = {}

        # Method 1: Feature groups table
        try:
            feature_groups = await page.query_selector("#feature_groups")
            if feature_groups:
                rows = await feature_groups.query_selector_all("tr")
                for row in rows:
                    cells = await row.query_selector_all("td, th")
                    if len(cells) >= 2:
                        name = (await cells[0].inner_text()).strip()
                        value = (await cells[1].inner_text()).strip()
                        if name and value and len(value) < 200:
                            specs[name] = value
        except Exception:
            pass

        # Method 2: Specifications div
        try:
            specs_div = await page.query_selector(".specifications, .product-specification")
            if specs_div:
                params = await specs_div.query_selector_all(".param-container, .spec-row, tr")
                for param in params:
                    key_el = await param.query_selector(".key_name, .spec-name, td:first-child")
                    val_el = await param.query_selector(".key_value, .spec-value, td:nth-child(2)")
                    if key_el and val_el:
                        name = (await key_el.inner_text()).strip()
                        value = (await val_el.inner_text()).strip()
                        if name and value and name not in specs and len(value) < 200:
                            specs[name] = value
        except Exception:
            pass

        # Method 3: Generic key-value divs
        try:
            kv_rows = await page.query_selector_all("[class*='specification'] [class*='row'], [class*='spec'] [class*='row']")
            for row in kv_rows:
                children = await row.query_selector_all("div, span, td")
                if len(children) >= 2:
                    name = (await children[0].inner_text()).strip()
                    value = (await children[1].inner_text()).strip()
                    if name and value and name not in specs and len(value) < 200:
                        specs[name] = value
        except Exception:
            pass

        return specs

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # CATALOG/FACET PARSING (pure Python — no Playwright involved)
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def _parse_catalog_item(self, cat: dict) -> Optional[dict]:
        """Parse a single catalog JSON item into a normalized product dict."""
        price = int(cat.get("final_price", {}).get("value", 0))
        if price <= 0:
            return None

        specs = extract_inline_specs(cat)

        return {
            "id": str(cat.get("id", "")),
            "catalogue_id": str(cat.get("id", "")),
            "name": cat.get("title", ""),
            "price": price,
            "brand": cat.get("brand", ""),
            "seller": cat.get("seller", {}).get("name", ""),
            "seller_name": cat.get("seller", {}).get("name", ""),
            "seller_id": seller_key(cat.get("seller", {})),
            "sellerType": cat.get("seller", {}).get("display_sold_as", ""),
            "rating": cat.get("seller", {}).get("rating", ""),
            "listPrice": int(cat.get("list_price", {}).get("value", 0)),
            "discount": cat.get("discount_percent", 0),
            "imgUrl": cat.get("img_url", ""),
            "productUrl": self._build_product_url(cat),
            "oem_id": str(cat.get("oem_id", "")),
            "specs": specs,
        }

    _build_product_url = staticmethod(build_product_url)

    def live_prices(self, urls: list) -> dict:
        """
        Price each listing from its own product page, concurrently.

        Returns {url: price or None}. None means the page couldn't be read
        or didn't clearly price this listing -- callers keep the search
        price for those and must not count them as checked.
        """
        return {u: info["price"] for u, info in self.live_pages(urls).items()}

    def live_pages(self, urls: list) -> dict:
        """
        Read each listing's own product page: {url: {"price", "specs"}}.

        Specs come along for free -- the page is already open -- and tell a
        search which filter values a blocking listing has. "price" is None
        when the page couldn't be read or didn't clearly price this listing.
        """
        urls = [u for u in dict.fromkeys(urls) if u]
        if not urls:
            return {}

        # A burst of product-page requests gets throttled in a way the
        # redirect check can't see: GeM answers AT the product URL with its
        # homepage. Such a page has no product variant id, so no price is
        # read from it (correctly), but it isn't an answer either -- retry
        # those listings in smaller, slower rounds.
        out = {}
        pending = urls
        for round_no, concurrency in enumerate((4, 2, 1)):
            if round_no:
                time.sleep(3 * round_no)
            pages = self._bm.fetch_many(pending, timeout=20000, retries=2, concurrency=concurrency)
            throttled = []
            for u, html in zip(pending, pages):
                price = live_price_from_page(u, html)
                specs = {}
                if html and "default_variant_id" in html:
                    try:
                        specs = extract_specs_from_soup(BeautifulSoup(html, HTML_PARSER))
                    except Exception:
                        specs = {}
                out[u] = {"price": price, "specs": specs}
                if price is None and html and "default_variant_id" not in html:
                    throttled.append(u)
            if not throttled:
                break
            logger.info(f"[Crawler] {len(throttled)} product pages came back as GeM's homepage "
                        f"(throttled); retrying at concurrency {(4, 2, 1)[min(round_no + 1, 2)]}")
            pending = throttled

        read = sum(v["price"] is not None for v in out.values())
        if read < len(urls):
            logger.info(f"[Crawler] Page prices: {read}/{len(urls)} read")
        return out

    def _parse_facets(self, facets: dict) -> list:
        """Parse facets JSON into a list of filter definitions."""
        filters = []

        spec_facets = facets.get("product specifications", {}).get("facet_list", [])
        for facet in spec_facets:
            name = facet.get("name", "")
            code = facet.get("code", "")
            css_class = facet.get("css_class", "")
            if len(name) > 200 or not code:
                continue

            values = self._pull_facet_values(facet)
            filters.append({
                "filterName": name,
                "filterKey": code,
                "isGolden": css_class == "golden",
                "values": values[:20],
                "type": facet.get("type", ""),
            })

        admin_facets = facets.get("administrative", {}).get("facet_list", [])
        for facet in admin_facets:
            name = facet.get("name", "")
            code = facet.get("code", "")
            name_lower = name.lower()
            is_golden = any(k in name_lower for k in ("make in india", "mse", "startup", "pac"))
            if is_golden or name in ("Make in India", "Lead Time for Dispatch"):
                values = self._pull_facet_values(facet)
                filters.append({
                    "filterName": name,
                    "filterKey": code,
                    "isGolden": is_golden,
                    "values": values[:20],
                    "type": facet.get("type", ""),
                })

        return filters

    _pull_facet_values = staticmethod(pull_facet_values)

    def _rebuild_filter_values(self, products: list, filters: list) -> list:
        """Rebuild filter values from enriched product specs."""
        filter_by_name = {}
        for f in filters:
            filter_by_name.setdefault(f["filterName"], f)
        seen_values = {name: set(f["values"]) for name, f in filter_by_name.items()}
        resolve_name = make_name_resolver(filter_by_name)

        for product in products:
            for spec_name, spec_value in product.get("specs", {}).items():
                if not spec_value or len(spec_value) > 150:
                    continue
                filter_name = resolve_name(spec_name)
                if filter_name and spec_value not in seen_values[filter_name]:
                    seen_values[filter_name].add(spec_value)
                    filter_by_name[filter_name]["values"].append(spec_value)

        # A golden filter stays even when the sampled pages showed no value for
        # it: dropping it hides a real GeM filter from the search, which can
        # learn its values from the seller's product or from other listings.
        return [f for f in filters if f.get("values") or f.get("isGolden")]

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # UTILITIES
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def _normalize_url(self, url: str) -> tuple:
        """Normalize a GeM URL: extract base URL and fragment/query params."""
        url = url.strip()
        if not url.startswith("http"):
            url = "https://" + url

        parsed = urlparse(url)
        extra_params = parse_fragment_params(parsed.fragment)

        # Parse standard query params
        if parsed.query:
            std_params = parse_qs(parsed.query, keep_blank_values=True)
            for k, v_list in std_params.items():
                if k.lower() not in ("format", "page"):
                    extra_params[k] = v_list[0] if len(v_list) == 1 else v_list

        clean_url = parsed._replace(fragment="", query="").geturl()
        if not clean_url.endswith("/search"):
            clean_url = clean_url.rstrip("/")

        return clean_url, extra_params

    _parse_price = staticmethod(parse_price)
    _to_key = staticmethod(to_key)
    _normalize_filter_value = staticmethod(normalize_filter_value)
