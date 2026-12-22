"""
L1 niche search, measured by GeM itself.

The question: which combination of golden filters leaves the seller as the
cheapest listing (L1) at their price?

The old engine answered it from a sample: it read a few hundred of the
cheapest listings, opened product pages for ~40 of them to learn their specs,
and searched filter combinations in memory. A listing whose specs it hadn't
read passed every filter, so on a big category (48k chairs) almost every
cheap listing blocked every niche, and it reported "no path" for combinations
it could not actually evaluate.

This engine asks GeM instead. One filtered query returns GeM's exact count of
matching listings and the cheapest of them, across the entire category, with
GeM applying the filter to every listing's specs. So:

1. Every golden-filter value is queried once (level 1).
2. Combinations are explored best-first, one filter at a time, up to
   MAX_DEPTH deep, within a query budget. A combination is pruned without a
   query when one of its parent niche's blockers (a listing at or under the
   seller's price) also appears in the single-value niche being added: that
   listing survives the intersection, so the combination cannot win.
3. A winning niche is dropped if a broader one (a subset of its filters)
   already wins -- a seller wants the widest niche they lead.
4. Finalists are priced from product pages before any verdict, because GeM's
   search index lags behind price cuts (see chain_hunt._reprice_from_pages).

Given the seller's product, only filter values that product has are searched,
and its own listing is never counted as a rival. A niche is a WIN only when
every rival in it was priced from its page; see _judge.
"""
import copy
import heapq
import itertools
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from chain_hunt import (
    LIVE_PRICE_DEPTH,
    _reprice_from_pages,
    _unreachable_result,
    extract_competitor_insights,
)
from gem_utils import (
    build_product_url,
    listing_id,
    make_name_resolver,
    normalize_filter_value,
    query_values_for,
)

logger = logging.getLogger("gem-niche-search")

MAX_DEPTH = 4
# Live niche queries spent on combinations, on top of one per filter value.
COMBINATION_BUDGET = 220
QUERY_CONCURRENCY = 4
PARTIALS_SHOWN = 5
MAX_REPORTED = 25
# Search / page-check rounds, and how much each round page-checks.
MAX_ROUNDS = 4
# Cumulative share of COMBINATION_BUDGET each round may have spent by its end.
ROUND_BUDGET_SHARE = (0.4, 0.6, 0.8, 1.0)
VERIFY_PER_ROUND = 10
PROBE_NEAR_MISSES = 4
PROBE_BLOCKERS = 6
# A niche this small is read in full, which is what a confirmed win takes.
FULL_CHECK_LIMIT = 100
CONFIRM_PAGE_BUDGET = 300   # product pages spent on reading niches in full
CONFIRM_TARGET = 8          # enough confirmed wins; stop reading more
# Of the cheapest listings opened, the share that must yield a price before
# the niche may be called a likely win.
LIKELY_READ_SHARE = 0.8
# GeM refusing requests: this many failed queries in a row, or a batch of
# pages that almost all fail, earns one pause; the next time, the search stops.
BLOCK_QUERY_FAILURES = 8
BLOCK_PAGE_BATCH = 10
BLOCK_PAUSE = 20
UNVERIFIED_SHOWN = 5
_SMALLEST_PAGE = 10         # GeM serves 12 or 30 listings a page
# Neither GeM's count for a niche nor a listing's product page depends on the
# seller's target price, so both are kept briefly across runs: trying a
# second price, or re-running a category, reuses nearly everything. Short
# lifetimes keep prices fresh -- they change, which is the whole problem.
NICHE_CACHE_TTL = 10 * 60
PAGE_CACHE_TTL = 20 * 60
_CACHE_MAX = 20000
_niche_cache = {}     # (category, location, filters) -> (time, result)
_page_cache = {}      # listing url -> (time, {"price", "specs"})
_cache_lock = threading.Lock()


def clear_caches():
    with _cache_lock:
        _niche_cache.clear()
        _page_cache.clear()


def _cache_get(cache, key, ttl):
    with _cache_lock:
        hit = cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            # Callers annotate results (page prices, checks); never hand
            # out the stored object itself.
            return copy.deepcopy(hit[1])
        cache.pop(key, None)
        return None


def _cache_put(cache, key, value):
    with _cache_lock:
        if len(cache) >= _CACHE_MAX:
            for k in sorted(cache, key=lambda k: cache[k][0])[:_CACHE_MAX // 10]:
                del cache[k]
        cache[key] = (time.time(), copy.deepcopy(value))


def read_pages(crawler, urls):
    """
    Product pages for `urls` as {url: {"price", "specs"}} -- from the cache
    where fresh, from GeM otherwise. Returns (pages, how many were fetched).
    """
    out, todo = {}, []
    for u in dict.fromkeys(urls):
        if not u:
            continue
        hit = _cache_get(_page_cache, u, PAGE_CACHE_TTL)
        if hit is None:
            todo.append(u)
        else:
            out[u] = hit
    if todo:
        for u, info in crawler.live_pages(todo).items():
            out[u] = info
            # An unreadable page isn't an answer; let the next run retry it.
            if info.get("price") is not None:
                _cache_put(_page_cache, u, info)
    return out, len(todo)


class SearchInputError(ValueError):
    """The seller's product or required specs make a trustworthy search impossible."""


# Spec-table entries that say the spec doesn't apply; no buyer filters by them.
_NO_VALUE = ("not applicable", "na", "n/a", "-")


def _match_specs(specs: dict, golden_filters: list) -> dict:
    """{filterKey: [values to query]} for the golden filters a spec table answers."""
    golden = [f for f in golden_filters
              if f.get("isGolden") and f.get("filterKey") and f["filterKey"] != "mse_applicable"]
    resolve = make_name_resolver([f.get("filterName", f["filterKey"]) for f in golden])
    by_name = {f.get("filterName", f["filterKey"]): f for f in golden}
    out = {}
    for name, value in specs.items():
        f = by_name.get(resolve(name))
        if f and value and value.strip().lower() not in _NO_VALUE and f["filterKey"] not in out:
            out[f["filterKey"]] = query_values_for(value, f.get("type", ""))
    return out


def read_product(product_url: str, golden_filters: list) -> dict:
    """
    The seller's own listing: its price, and which golden-filter values it
    has. Raises SearchInputError rather than guess -- a search on the wrong
    specs recommends niches the product isn't in.
    """
    from crawler import GeMCrawler

    if not listing_id(product_url):
        raise SearchInputError("That isn't a GeM product link. Open your product on GeM and copy the "
                               "address; it ends in -cat.html.")
    url = product_url.split("#")[0].split("?")[0]
    pages, _ = read_pages(GeMCrawler(), [url])
    info = pages.get(url) or {}
    if not info.get("specs"):
        raise SearchInputError("Couldn't read your product's page on GeM. Try again in a minute, "
                               "or pick its specs by hand.")
    matched = _match_specs(info["specs"], golden_filters)
    if not matched:
        raise SearchInputError("None of this category's filters appear on that product's page. "
                               "Check that the product belongs to this category.")
    golden = [f for f in golden_filters if f.get("isGolden") and f.get("filterKey") != "mse_applicable"]
    return {
        "url": url,
        "price": info.get("price"),
        "specs": [{"filterKey": f["filterKey"], "filterName": f.get("filterName", f["filterKey"]), "value": v}
                  for f in golden for v in matched.get(f["filterKey"], [])],
        "missing": [f.get("filterName", f["filterKey"]) for f in golden if f["filterKey"] not in matched],
    }


def _without_own(res: dict, own_id) -> dict:
    """
    A query result with the seller's own listing taken out, and repeats
    dropped (listings can shift between pages while they are being read).
    "rivals" is how many listings other than the seller's GeM counts.
    """
    if res.get("error"):
        return res
    products, seen, own = [], set(), 0
    for p in res.get("products") or []:
        if own_id and listing_id(p.get("url")) == own_id:
            own = 1
            continue
        if p.get("url") and p["url"] in seen:
            continue
        seen.add(p.get("url"))
        products.append(p)
    if own:
        res["min_price"] = min((p["price"] for p in products), default=None)
    res["products"] = products
    res["rivals"] = res["total"] - own
    return res


def _judge(res: dict, page_price, target_price: int) -> str:
    """
    What may be claimed about a niche. page_price(url) is the price read from
    a listing's own page, or None.

    WIN         every rival was priced from its page, and all cost more
    LIKELY      the cheapest listings were priced and cost more, but part of
                the niche was not read
    UNVERIFIED  search prices say so, too few pages could be read to tell
    PARTIAL     someone is at or under the target
    """
    products = sorted(res.get("products") or [], key=lambda p: p.get("searchPrice", p["price"]))
    if res.get("error") or res.get("ignored") or not products:
        return "PARTIAL"
    pages = [page_price(p.get("url")) for p in products]
    if any((page if page is not None else p["price"]) <= target_price for p, page in zip(products, pages)):
        return "PARTIAL"
    if len(products) >= res["rivals"] and None not in pages:
        return "WIN"
    top = pages[:LIVE_PRICE_DEPTH]
    # A niche with more to show than we fetched needs a full first look.
    deep_enough = len(top) >= min(res["rivals"], LIVE_PRICE_DEPTH) or len(top) >= _SMALLEST_PAGE
    read = sum(x is not None for x in top)
    return "LIKELY" if deep_enough and read >= LIKELY_READ_SHARE * len(top) else "UNVERIFIED"


def recheck_niche(category_url: str, target_price: int, filters: dict, product_url: str = "") -> dict:
    """One niche again, straight from GeM: nothing cached is used."""
    from crawler import GeMCrawler

    crawler = GeMCrawler()
    own_id = listing_id(product_url)
    pages = math.ceil(FULL_CHECK_LIMIT / _SMALLEST_PAGE)
    res = crawler.crawl_filtered_prices(category_url, dict(filters), "", max_pages=pages)
    if res.get("error") or res.get("ignored"):
        return {"status": "UNREACHABLE", "checkedAt": time.time()}
    res = _without_own(res, own_id)
    listings = sorted(res["products"], key=lambda p: p["price"])
    if res["rivals"] > FULL_CHECK_LIMIT:
        listings = listings[:LIVE_PRICE_DEPTH]
    read = crawler.live_pages([p["url"] for p in listings if p.get("url")])
    for u, info in read.items():
        if info.get("price") is not None:
            _cache_put(_page_cache, u, info)
    prices = {u: info.get("price") for u, info in read.items()}
    status = _judge(res, prices.get, target_price)
    _reprice_from_pages(res, prices)
    res["priceCheck"]["listings"] = res["rivals"]
    return {
        "status": status,
        "nicheMinPrice": min((p["price"] for p in res["products"]), default=None),
        "totalProducts": res["total"],
        "sellerCount": res.get("seller_count", 0),
        "priceCheck": res["priceCheck"],
        "competitorInsights": extract_competitor_insights(res["products"], target_price),
        "checkedAt": time.time(),
    }


# Product pages read to learn filter values the category scan didn't see.
DISCOVERY_PAGES = 24


def _discover_values(crawler, category_url: str, location: str, filter_meta: dict) -> dict:
    """
    Learn golden-filter values from a spread of listings across the category.

    The scan reads specs from the ~15 cheapest listings, so which values it
    finds depends on which 15 those were -- two scans of the same chairs
    category produced 6 and 13 values. Reading listings from the cheap end,
    the expensive end and GeM's default order sees far more of what sellers
    actually list. Returns {filterKey: {value, ...}}.
    """
    import json
    from urllib.parse import urlencode
    from crawler import _extract_json_text

    base_url = crawler._normalize_url(category_url)[0]
    extra = {"localized_search": location} if location and location.lower() not in ("", "all india", "all") else {}
    pages = [{"page": 1, "sort_type": "price_in_asc"}, {"page": 1, "sort_type": "price_in_desc"},
             {"page": 1}, {"page": 3}, {"page": 8}]
    listing_pages = crawler._bm.fetch_many(
        [f"{base_url}?{urlencode({**q, 'format': 'json', **extra})}" for q in pages],
        timeout=20000, retries=2, concurrency=2)

    urls = []
    for text in listing_pages:
        body = _extract_json_text(text or "")
        if not body:
            continue
        for cat in json.loads(body).get("catalogs", []):
            u = build_product_url(cat)
            if u and u not in urls:
                urls.append(u)
    # Take evenly from each source rather than the first page's worth.
    picked = urls[::max(1, len(urls) // DISCOVERY_PAGES)][:DISCOVERY_PAGES]

    resolve = make_name_resolver([m["name"] for m in filter_meta.values()])
    key_for = {m["name"]: k for k, m in filter_meta.items()}
    found = {k: set() for k in filter_meta}
    # Through the page cache: the prices these pages carry are as useful to
    # the search as their specs are to discovery.
    pages, _ = read_pages(crawler, picked)
    for info in pages.values():
        for spec_name, value in (info.get("specs") or {}).items():
            name = resolve(spec_name)
            if name and value and len(value) <= 150:
                found[key_for[name]].add(value.strip())
    return found, pages


def find_l1_niches(category_url: str, target_price: int, golden_filters: list,
                   location: str = "", excluded_filter_keys: list = None,
                   mandatory_filters: list = None, product_url: str = "",
                   own_specs: list = None) -> dict:
    """
    `product_url` is the seller's own listing; `own_specs` ([{filterKey,
    value}]) describes a product that isn't listed yet. With either, only
    niches the product belongs in are searched.
    """
    from crawler import GeMCrawler

    t_start = time.time()
    crawler = GeMCrawler()
    calls = [0]

    excluded = set(excluded_filter_keys or []) | {"mse_applicable"}
    start_filters = {mf["filterKey"]: mf["value"] for mf in (mandatory_filters or [])
                     if mf.get("filterKey") and mf.get("value")}

    product, own_id, own_values = None, None, None
    if product_url:
        product = read_product(product_url, golden_filters)
        own_id = listing_id(product["url"])
        calls[0] += 1
    elif own_specs:
        names = {f.get("filterKey"): f.get("filterName") for f in golden_filters}
        product = {"url": "", "price": None, "missing": [],
                   "specs": [{"filterKey": o["filterKey"], "value": o["value"],
                              "filterName": names.get(o["filterKey"]) or o["filterKey"]}
                             for o in own_specs if o.get("filterKey") and o.get("value")]}
    if product:
        types = {f.get("filterKey"): f.get("type", "") for f in golden_filters}
        own_values = {}
        for spec in product["specs"]:
            own_values.setdefault(spec["filterKey"], []).extend(
                query_values_for(spec["value"], types.get(spec["filterKey"], "")))
        for key, value in start_filters.items():
            has = {normalize_filter_value(v).lower() for v in own_values.get(key, [])}
            if has and normalize_filter_value(value).lower() not in has:
                raise SearchInputError(f"You asked for \"{value}\", but your product has "
                                       f"\"{', '.join(own_values[key])}\". It can't appear in that niche.")

    cache_hits = [0]
    health = {"failures": 0, "paused": False, "blocked": False}

    def trouble():
        """GeM is refusing us: back off once, then stop asking."""
        health["failures"] = 0
        if health["paused"]:
            health["blocked"] = True
            logger.warning("[Niche] GeM is still refusing requests; stopping the search")
        else:
            health["paused"] = True
            logger.warning(f"[Niche] GeM is refusing requests; pausing {BLOCK_PAUSE}s")
            time.sleep(BLOCK_PAUSE)

    def query(filters: dict, pages: int = 1) -> dict:
        full = {**start_filters, **filters}
        key = (crawler._normalize_url(category_url)[0], (location or "").lower(),
               frozenset(full.items()))
        hit = _cache_get(_niche_cache, key, NICHE_CACHE_TTL)
        # A two-page answer also serves a one-page question, not the reverse.
        if hit is not None and (pages == 1 or hit.get("_pages", 1) >= pages):
            cache_hits[0] += 1
            return _without_own(hit, own_id)
        if health["blocked"]:
            return {"error": True, "min_price": None, "total": 0}
        calls[0] += 1
        res = crawler.crawl_filtered_prices(category_url, full, location, max_pages=pages)
        if not res.get("error"):
            res["_pages"] = pages
            _cache_put(_niche_cache, key, res)
            health["failures"] = 0
        else:
            health["failures"] += 1
            if health["failures"] >= BLOCK_QUERY_FAILURES:
                trouble()
        return _without_own(res, own_id)

    # ── The category itself ──────────────────────────────────────────────
    base = query({})
    if base.get("error"):
        # GeM's homepage links are aliases that serve the app, not JSON.
        canonical = crawler._resolve_canonical_category(crawler._normalize_url(category_url)[0])
        if canonical:
            logger.info(f"[Niche] Following canonical category {canonical}")
            category_url = canonical
            base = query({})
    if base.get("error"):
        return _unreachable_result(calls[0], len(golden_filters), t_start, target_price,
                                   "GeM didn't return a readable listing for this category")

    category_total = base["total"]
    market_floor = base["min_price"]
    logger.info(f"[Niche] {category_total} listings, floor {market_floor}, target {target_price}")

    # ── Level 1: every golden value, measured by GeM ─────────────────────
    options = []          # (filterKey, value)
    filter_meta = {}      # filterKey -> {name, type}
    for f in golden_filters:
        key = f.get("filterKey")
        if not f.get("isGolden") or not key or key in excluded or key in start_filters:
            continue
        if own_values is not None and key not in own_values:
            continue        # the product doesn't say; don't claim it fits
        filter_meta[key] = {"name": f.get("filterName", key), "type": f.get("type", ""),
                            "values": list(f.get("values", []) if own_values is None else own_values[key])}

    discovered, discovery_pages = ({}, {})
    if filter_meta and own_values is None:
        discovered, discovery_pages = _discover_values(crawler, category_url, location, filter_meta)
        calls[0] += 5 + DISCOVERY_PAGES
    learned = 0
    for key, meta in filter_meta.items():
        known = {v.lower() for v in meta["values"]}
        for v in sorted(discovered.get(key, ())):
            if v.lower() not in known:
                meta["values"].append(v)
                known.add(v.lower())
                learned += 1
        seen = set()
        for v in meta["values"]:
            for qv in query_values_for(v, meta["type"]):
                if qv.lower() not in seen:
                    seen.add(qv.lower())
                    options.append((key, qv))
    logger.info(f"[Niche] {learned} filter values learned beyond the scan; {len(options)} to measure")

    stats = {}            # frozenset({(k, v), ...}) -> query result
    parent = {}           # state -> (parent_state, (k, v)) that produced it
    root = frozenset()
    stats[root] = base

    with ThreadPoolExecutor(max_workers=QUERY_CONCURRENCY) as pool:
        for opt, res in zip(options, pool.map(lambda o: query({o[0]: o[1]}), options)):
            state = frozenset([opt])
            stats[state] = res
            parent[state] = (root, opt)

    unrecognized, ignored_keys, usable = [], set(), []
    for opt in options:
        res = stats[frozenset([opt])]
        if res.get("error"):
            continue
        if res.get("ignored"):
            ignored_keys.add(opt[0])
        elif res["total"] == 0:
            unrecognized.append({"filterKey": opt[0], "filterName": filter_meta[opt[0]]["name"],
                                 "value": opt[1]})
        else:
            usable.append(opt)
    usable = [o for o in usable if o[0] not in ignored_keys]

    # How much of the category do the values we know about account for? On a
    # single-choice filter the listings across its values should add up to
    # the category; a shortfall means values exist that the scan never saw.
    coverage = []
    for key, meta in filter_meta.items() if own_values is None else ():
        if key in ignored_keys or meta["type"] == "MultiselectAnd":
            continue
        counted = sum(stats[frozenset([o])]["total"] for o in usable if o[0] == key)
        if category_total:
            coverage.append({"filterKey": key, "filterName": meta["name"],
                             "share": round(min(1.0, counted / category_total), 3)})

    # ── Combinations: search and page checks as one loop ────────────────
    #
    # GeM's counts say which niches look winnable; product pages say which
    # listings really are cheap, and what specs they have. Each round
    # searches on everything known so far, page-checks the candidate wins
    # cheapest-first, and feeds what the pages revealed -- true prices of
    # stale listings, and the specs of the listings that block -- back into
    # the next round's search. A candidate the pages demote is not a dead
    # end: one more filter may exclude exactly the listings that demoted it.
    names = [m["name"] for m in filter_meta.values()]
    resolve_spec = make_name_resolver(names)
    key_for = {m["name"]: k for k, m in filter_meta.items()}
    page_info = {}        # url -> {"price": int|None, "specs": {filterKey: value}}

    def remember(pages):
        for u, info in pages.items():
            specs = {}
            for name, value in (info.get("specs") or {}).items():
                resolved = resolve_spec(name)
                if resolved and value:
                    specs[key_for[resolved]] = value.strip().lower()
            page_info[u] = {"price": info.get("price"), "specs": specs}

    def page_check(urls, retry_unread=False):
        """Read these listings' pages. Returns how many were fetched from GeM."""
        todo = [u for u in dict.fromkeys(urls) if u and
                (u not in page_info or (retry_unread and page_info[u]["price"] is None))]
        if not todo or health["blocked"]:
            return 0
        pages, fetched = read_pages(crawler, todo)
        remember(pages)
        calls[0] += fetched
        read = sum(1 for u in todo if (pages.get(u) or {}).get("price") is not None)
        if fetched >= BLOCK_PAGE_BATCH and read < 0.2 * len(todo):
            trouble()
        return fetched

    def page_price(url):
        info = page_info.get(url)
        return info["price"] if info else None

    # The pages discovery read are already priced; don't read them twice.
    remember(discovery_pages)

    def listings(state):
        return sorted(stats[state].get("products") or [], key=lambda p: p["price"])

    def eff_price(p):
        info = page_info.get(p.get("url"))
        return info["price"] if info and info["price"] is not None else p["price"]

    def usable_state(state):
        r = stats[state]
        return not r.get("error") and not r.get("ignored") and r["total"] > 0

    def floor(state):
        prices = [eff_price(p) for p in listings(state)]
        return min(prices) if prices else stats[state].get("min_price")

    def wins(state):
        f = floor(state)
        return usable_state(state) and f is not None and f > target_price

    def checked(state):
        """Every listing we can see for this niche has been opened, readable or not."""
        return all(p.get("url") in page_info for p in listings(state)[:LIVE_PRICE_DEPTH])

    def verdict(state):
        return _judge(stats[state], page_price, target_price)

    def confirmed(state):
        return verdict(state) == "WIN"

    def real_win(state):
        return verdict(state) in ("WIN", "LIKELY")

    def blockers(state):
        return [p for p in listings(state) if eff_price(p) <= target_price]

    single_urls = {o: {p["url"] for p in stats[frozenset([o])].get("products") or [] if p.get("url")}
                   for o in usable}

    frontier, tick, queued = [], itertools.count(), set()

    def push_children(state):
        # An unchecked win might still be demoted; expand it only once it is.
        # A likely win too big to read in full is narrowed until it isn't.
        refine = wins(state) and real_win(state) and stats[state]["rivals"] > FULL_CHECK_LIMIT
        if len(state) >= MAX_DEPTH or not usable_state(state) or not listings(state) \
                or (wins(state) and not refine):
            return
        used = {k for k, _ in state}
        blocking = blockers(state)
        block_urls = {p["url"] for p in blocking if p.get("url")}
        known = [page_info[p["url"]]["specs"] for p in blocking if p.get("url") in page_info]
        for opt in usable:
            key, value = opt
            if key in used:
                continue
            child = state | {opt}
            if child in stats or child in queued:
                continue
            # A blocker that has this value survives the intersection.
            if block_urls & single_urls[opt]:
                continue
            if any(specs.get(key) == value.lower() for specs in known):
                continue
            # A broader niche already wins for real with this value alone.
            if confirmed(frozenset([opt])) or (not refine and real_win(frozenset([opt]))):
                continue
            # Prefer values that knock out blockers whose specs we know, then
            # children whose floor starts closest to the target, then bigger
            # niches.
            excludes = sum(1 for specs in known if key in specs and specs[key] != value.lower())
            bound = max((x for x in (floor(state), floor(frozenset([opt]))) if x is not None),
                        default=0)
            # Narrowing a win comes after finding wins, smallest filter first.
            order = (1, stats[frozenset([opt])]["total"]) if refine else (0, 0)
            heapq.heappush(frontier, (*order, -excludes, -bound, len(child),
                                      -stats[frozenset([opt])]["total"], next(tick), state, opt))
            queued.add(child)

    def verify(candidates):
        """Page-check candidate wins cheapest-first, dropping each at its first real blocker."""
        for depth in (6, 12, LIVE_PRICE_DEPTH):
            standing = [s for s in candidates if wins(s)]
            if not standing:
                return
            if depth > 12:
                # Past the first page: read each survivor's second page too.
                for s in standing:
                    if stats[s].get("product_count", 0) < min(stats[s]["rivals"], LIVE_PRICE_DEPTH):
                        fuller = query(dict(s), pages=2)
                        if not fuller.get("error") and not fuller.get("ignored"):
                            stats[s] = fuller
            page_check([p["url"] for s in standing for p in listings(s)[:depth] if p.get("url")])

    def probe_blockers(states):
        """Read the blockers of near-miss niches, to learn which values exclude them."""
        urls = []
        for s in states:
            urls += [p["url"] for p in blockers(s)[:PROBE_BLOCKERS] if p.get("url")]
        page_check(urls)

    # Already the cheapest in the whole category: no filter needed.
    if wins(root):
        verify([root])
    spent = 0
    if not real_win(root):
        with ThreadPoolExecutor(max_workers=QUERY_CONCURRENCY) as pool:
            for round_no in range(MAX_ROUNDS):
                for s in list(stats):
                    push_children(s)
                # Hold budget back for later rounds: the page checks between
                # rounds are what reveal the real blockers, so the refining
                # rounds find the real wins and must not arrive with nothing.
                round_cap = int(COMBINATION_BUDGET * ROUND_BUDGET_SHARE[round_no])
                while frontier and spent < round_cap:
                    batch = []
                    while frontier and len(batch) < QUERY_CONCURRENCY:
                        *_, state, opt = heapq.heappop(frontier)
                        child = state | {opt}
                        queued.discard(child)
                        if child not in stats:
                            batch.append((child, state, opt))
                    if not batch:
                        break
                    results = pool.map(lambda b: query(dict(b[0])), batch)
                    for (child, state, opt), res in zip(batch, results):
                        stats[child] = res
                        parent[child] = (state, opt)
                        spent += 1
                        push_children(child)

                pending = [s for s in stats if wins(s) and not checked(s)]
                pending = [s for s in pending if not any(real_win(o) for o in stats if o < s)]
                pending.sort(key=lambda s: -stats[s]["total"])
                near = [s for s in stats if s and usable_state(s) and not wins(s)
                        and any(p.get("url") not in page_info for p in blockers(s)[:PROBE_BLOCKERS])]
                near.sort(key=lambda s: -(floor(s) or 0))
                near = near[:PROBE_NEAR_MISSES]
                if not pending and not near:
                    break
                verify(pending[:VERIFY_PER_ROUND])
                probe_blockers(near)
                logger.info(f"[Niche] round {round_no + 1}: {spent} combination queries, "
                            f"{sum(1 for s in stats if real_win(s))} page-verified wins, "
                            f"{len(page_info)} product pages read")

    # ── Read whole niches ────────────────────────────────────────────────
    # The cheapest listings by search price aren't the only ones that can be
    # stale: any listing in the niche may have dropped under the target. Only
    # reading all of them confirms a win, so do that where it is affordable,
    # widest niche first.
    pages_left = CONFIRM_PAGE_BUDGET
    small = sorted((s for s in stats if wins(s) and stats[s]["rivals"] <= FULL_CHECK_LIMIT),
                   key=lambda s: -stats[s]["total"])
    for s in small:
        if health["blocked"] or pages_left <= 0 or sum(map(confirmed, stats)) >= CONFIRM_TARGET:
            break
        if any(o < s and confirmed(o) for o in stats):
            continue
        if len(stats[s]["products"]) < stats[s]["rivals"]:
            fuller = query(dict(s), pages=math.ceil(stats[s]["total"] / _SMALLEST_PAGE))
            if fuller.get("error") or fuller.get("ignored"):
                continue
            stats[s] = fuller
        urls = [p["url"] for p in listings(s) if p.get("url")]
        for i in range(0, len(urls), LIVE_PRICE_DEPTH):
            if not wins(s):
                break           # someone undercuts; no need to read the rest
            pages_left -= page_check(urls[i:i + LIVE_PRICE_DEPTH], retry_unread=True)

    # Stopped with combinations still queued: more wins may exist, and the
    # result must not read as if the search were exhaustive.
    budget_exhausted = bool(frontier) and spent >= COMBINATION_BUDGET
    logger.info(f"[Niche] {len(options)} single-value and {spent} combination queries; "
                f"{sum(1 for s in stats if real_win(s))} page-verified wins"
                + (f"; budget spent with {len(frontier)} combinations unexplored" if budget_exhausted else ""))

    # ── Pick what to report ─────────────────────────────────────────────
    # Broadest only -- but a likely win doesn't hide a narrower confirmed one.
    sure = [s for s in stats if confirmed(s)]
    winning = [s for s in sure if not any(o < s for o in sure)]
    likely = [s for s in stats if verdict(s) == "LIKELY"]
    winning += [s for s in likely if not any(o < s for o in sure + likely)]
    # Confirmed first, then most buyers: a bigger niche is more search traffic led.
    winning.sort(key=lambda s: (not confirmed(s), -stats[s]["total"], -(floor(s) - target_price), len(s)))
    winning = winning[:MAX_REPORTED]

    unverified = [s for s in stats if verdict(s) == "UNVERIFIED"]
    unverified = [s for s in unverified if not any(o < s for o in sure + likely + unverified)]
    unverified.sort(key=lambda s: -stats[s]["total"])
    unverified = unverified[:UNVERIFIED_SHOWN]
    # Niches where the seller's listing is the only one: nobody to beat.
    alone = [s for s in stats if s and usable_state(s) and own_id and stats[s]["rivals"] == 0]
    alone = [{**start_filters, **dict(s)} for s in alone if not any(o < s for o in alone)]

    failed = sum(1 for s in stats if stats[s].get("error"))
    partial = []
    if not winning:
        beaten = [s for s in stats if s and usable_state(s) and listings(s) and not wins(s)]
        beaten.sort(key=lambda s: (-(floor(s) or 0), len(s)))
        partial = beaten[:PARTIALS_SHOWN]
        page_check([p["url"] for s in partial for p in listings(s)[:LIVE_PRICE_DEPTH] if p.get("url")])

    chosen = winning + partial
    verdicts = {s: verdict(s) for s in chosen}
    page_prices = {u: info["price"] for u, info in page_info.items()}
    for s in chosen + unverified:
        real_floor = floor(s)
        _reprice_from_pages(stats[s], page_prices)
        stats[s]["min_price"] = real_floor
        stats[s]["priceCheck"]["listings"] = stats[s]["rivals"]

    # ── Assemble the answer ─────────────────────────────────────────────
    def path_order(state):
        steps, cur = [], state
        while cur:
            prev, opt = parent[cur]
            steps.append((prev, cur, opt))
            cur = prev
        return list(reversed(steps))

    def iterations(state, won):
        out = []
        for i, (prev, cur, (key, val)) in enumerate(path_order(state)):
            before, after = floor(prev) if prev else market_floor, stats[cur].get("min_price")
            if cur == state and won:
                result = "L1_WIN"
            elif after is not None and before is not None and after <= before:
                result = "LATERAL"
            else:
                result = "ELIMINATED"
            out.append({
                "iteration": i + 1,
                "prevMinPrice": before,
                "filterApplied": {"filterKey": key, "filterName": filter_meta[key]["name"], "value": val},
                "result": result,
                # Every step is GeM's own count over the whole category, on
                # the search index's prices -- one scale from first row to last.
                "newMinPrice": after,
                "newTotal": stats[cur]["total"],
                "sellerCount": stats[cur].get("seller_count", 0),
                "scope": "live",
            })
        return out

    paths = []
    for s in chosen:
        r = stats[s]
        won = verdicts[s] in ("WIN", "LIKELY")
        paths.append({
            "iterations": iterations(s, won),
            "activeFilters": {**start_filters, **dict(s)},
            "status": verdicts[s] if won else "PARTIAL",
            "isUntapped": False,
            "nicheMinPrice": r["min_price"],
            "totalProducts": r["total"],
            "sellerCount": r.get("seller_count", 0),
            "priceCheck": r.get("priceCheck"),
            "chainLength": len(s) + len(start_filters),
            "competitorInsights": extract_competitor_insights(r.get("products") or [], target_price),
        })
    found = {p["status"] for p in paths}
    status = ("WIN" if "WIN" in found else "LIKELY" if "LIKELY" in found
              else "UNREACHABLE" if health["blocked"]
              else "UNVERIFIED" if unverified else "PARTIAL")

    floors = [p["nicheMinPrice"] for p in paths if p["nicheMinPrice"]]
    return {
        "winningPaths": paths,
        "totalPaths": len(paths),
        "unconfirmedPaths": [{
            "activeFilters": {**start_filters, **dict(s)},
            "nicheMinPrice": stats[s]["min_price"],
            "totalProducts": stats[s]["total"],
            "priceCheck": stats[s]["priceCheck"],
        } for s in unverified],
        "aloneIn": alone[:PARTIALS_SHOWN],
        "product": product,
        "blocked": health["blocked"],
        "checkedAt": time.time(),
        "totalApiCalls": calls[0],
        "status": status,
        **({"error": True, "errorReason": "GeM started refusing requests partway through the search. "
                                          "Wait a few minutes and try again."}
           if status == "UNREACHABLE" else {}),
        "goldenFilterCount": len(filter_meta),
        "elapsed": round(time.time() - t_start, 1),
        "bestAchievablePrice": max(floors) if floors else None,
        "marketMinPrice": market_floor,
        "targetPrice": target_price,
        "engine": "gem-filter-search",
        "searchedListings": category_total,
        "sampleSize": category_total,
        "nicheQueries": len(options) + spent,
        "failedQueries": failed,
        "unrecognizedValues": unrecognized,
        "ignoredFilterKeys": sorted(ignored_keys),
        "filterCoverage": coverage,
        "valuesLearned": learned,
        "cacheHits": cache_hits[0],
        "budgetExhausted": budget_exhausted,
        "unexploredCombinations": len(frontier) if budget_exhausted else 0,
        "verifiedWins": sum(1 for s in stats if real_win(s)),
    }
