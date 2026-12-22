"""
Tests for niche_search.find_l1_niches against an in-memory stand-in for GeM.

The fake answers a filtered query the way GeM does -- exact count and the
cheapest listings over the whole category -- so the search logic can be
checked without the network: combination discovery, the blocker pruning,
broadest-win selection, and the product-page price check.
"""
import sys

import crawler
import niche_search

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def listing(i, price, page_price=None, **specs):
    return {"url": f"https://mkp.gem.gov.in/x/p-1-{i}-cat.html", "price": price,
            "page": page_price if page_price is not None else price,
            "seller": f"s{i}", "specs": specs}


class FakeGeM:
    """Stands in for GeMCrawler: answers filtered queries from `CATALOG`."""
    CATALOG = []
    queries = []

    def __init__(self):
        pass

    def _normalize_url(self, url):
        return url, {}

    def _resolve_canonical_category(self, url):
        return None

    def crawl_filtered_prices(self, url, filters, location="", seller_price=None, max_pages=2):
        FakeGeM.queries.append(dict(filters))
        hits = [l for l in self.CATALOG if all(l["specs"].get(k) == v for k, v in filters.items())]
        hits.sort(key=lambda l: l["price"])
        shown = hits[:12 * max_pages]
        return {
            "min_price": hits[0]["price"] if hits else None,
            "total": len(hits),
            "product_count": len(shown),
            "seller_count": len({l["seller"] for l in shown}),
            "products": [{"url": l["url"], "price": l["price"], "name": l["url"],
                          "brand": l["seller"], "seller": l["seller"], "seller_id": l["seller"]}
                         for l in shown],
            "error": False,
            "ignored": False,
        }

    pages_read = []

    def live_pages(self, urls):
        FakeGeM.pages_read.extend(urls)
        by_url = {l["url"]: l for l in self.CATALOG}
        return {u: {"price": by_url[u]["page"], "specs": dict(by_url[u]["specs"])} for u in urls}


def run(catalog, target, golden, fresh=True, **kw):
    FakeGeM.CATALOG = catalog
    FakeGeM.queries = []
    FakeGeM.pages_read = []
    if fresh:
        niche_search.clear_caches()
    return niche_search.find_l1_niches("https://mkp.gem.gov.in/x/search", target, golden, **kw)


def golden(key, *values):
    return {"filterKey": key, "filterName": key, "isGolden": True,
            "type": "MultiselectOr", "values": list(values)}


REAL_CRAWLER = crawler.GeMCrawler
crawler.GeMCrawler = FakeGeM
niche_search.BLOCK_PAUSE = 0
niche_search._discover_values = lambda *a, **k: ({}, {})

# ── 1. A win that only exists as a combination ───────────────────────────────
print("\nA combination wins where neither filter wins alone")
cat = [
    listing(1, 100, colour="red", size="L"),     # blocks red
    listing(2, 100, colour="blue", size="M"),    # blocks M
    listing(3, 300, colour="red", size="M"),     # the red+M niche: 300 and up
    listing(4, 350, colour="red", size="M"),
    listing(5, 400, colour="blue", size="L"),
]
res = run(cat, 200, [golden("colour", "red", "blue"), golden("size", "L", "M")])
wins = [p for p in res["winningPaths"] if p["status"] == "WIN"]
check("finds red + M", any(p["activeFilters"] == {"colour": "red", "size": "M"} for p in wins),
      [p["activeFilters"] for p in wins])
check("its floor is the niche's cheapest listing", any(p["nicheMinPrice"] == 300 for p in wins))
check("reports GeM's count, not a sample", res["searchedListings"] == 5)
steps = next(p for p in wins if p["activeFilters"] == {"colour": "red", "size": "M"})["iterations"]
check("each step is GeM's live count, never growing",
      all(b["newTotal"] <= a["newTotal"] for a, b in zip(steps, steps[1:])) and steps[-1]["newTotal"] == 2,
      [s["newTotal"] for s in steps])

# ── 2. Broadest win only ─────────────────────────────────────────────────────
print("\nA narrower win is dropped when a broader one already wins")
cat = [
    listing(1, 100, colour="blue", size="L"),
    listing(2, 300, colour="red", size="M"),
    listing(3, 320, colour="red", size="L"),
]
res = run(cat, 200, [golden("colour", "red", "blue"), golden("size", "L", "M")])
filters = [p["activeFilters"] for p in res["winningPaths"] if p["status"] == "WIN"]
check("red alone wins", {"colour": "red"} in filters, filters)
check("red + M is not also reported", {"colour": "red", "size": "M"} not in filters, filters)

# ── 3. Exact pruning ─────────────────────────────────────────────────────────
print("\nA combination a blocker survives is never queried")
cat = [
    listing(1, 100, colour="red", size="M"),     # blocks red, M, and red+M
    listing(2, 400, colour="blue", size="L"),
    listing(3, 150, colour="blue", size="M"),
]
res = run(cat, 200, [golden("colour", "red", "blue"), golden("size", "L", "M")])
check("red + M was never asked of GeM", {"colour": "red", "size": "M"} not in FakeGeM.queries,
      FakeGeM.queries)

# ── 4. The page price decides ────────────────────────────────────────────────
print("\nA stale search price can't make a win")
cat = [
    listing(1, 100, colour="blue"),
    listing(2, 500, page_price=150, colour="red"),   # search 500, page sells at 150
    listing(3, 600, colour="red"),
]
res = run(cat, 200, [golden("colour", "red", "blue")])
red = next(p for p in res["winningPaths"] if p["activeFilters"] == {"colour": "red"})
check("red is not a win once page-priced", red["status"] != "WIN", red["status"])
check("its floor is the page price", red["nicheMinPrice"] == 150, red["nicheMinPrice"])
check("the correction is counted", (red["priceCheck"] or {}).get("corrected") == 1, red["priceCheck"])
check("overall status is not WIN", res["status"] != "WIN", res["status"])

# ── 5. Values GeM doesn't recognise, and coverage ────────────────────────────
print("\nValues GeM returns nothing for, and how much of the category is covered")
cat = [listing(1, 300, colour="red"), listing(2, 350, colour="blue"), listing(3, 380, colour="green")]
res = run(cat, 200, [golden("colour", "red", "purple")])
check("purple is reported unrecognised",
      any(u["value"] == "purple" for u in res["unrecognizedValues"]), res["unrecognizedValues"])
cov = {c["filterKey"]: c["share"] for c in res["filterCoverage"]}
check("known values cover 1 of 3 listings", abs(cov.get("colour", 0) - 0.333) < 0.01, cov)

# ── 6. Already L1 with no filter ─────────────────────────────────────────────
print("\nA price under the whole market wins without any filter")
cat = [listing(1, 300, colour="red"), listing(2, 400, colour="blue")]
res = run(cat, 200, [golden("colour", "red", "blue")])
check("status WIN", res["status"] == "WIN", res["status"])
check("the win is the whole category, no filters",
      res["winningPaths"] and res["winningPaths"][0]["activeFilters"] == {},
      [p["activeFilters"] for p in res["winningPaths"]])

# ── 7. A demoted niche is refined, not abandoned ─────────────────────────────
print("\nA niche the page check demotes is refined into a real win")
cat = [
    listing(1, 100, colour="blue", size="M"),
    # Search says 500, the page sells at 150: "red" looks like a win and isn't.
    listing(2, 500, page_price=150, colour="red", size="L"),
    listing(3, 600, colour="red", size="M"),
    listing(4, 650, colour="red", size="M"),
]
res = run(cat, 200, [golden("colour", "red", "blue"), golden("size", "L", "M")])
wins = {tuple(sorted(p["activeFilters"].items())) for p in res["winningPaths"] if p["status"] == "WIN"}
check("red alone is not reported as a win", (("colour", "red"),) not in wins, wins)
check("red + M, which drops the stale listing, is found",
      (("colour", "red"), ("size", "M")) in wins, wins)
win = next((p for p in res["winningPaths"] if p["activeFilters"] == {"colour": "red", "size": "M"}), None)
check("its floor is the real one", win and win["nicheMinPrice"] == 600, win and win["nicheMinPrice"])

# ── 8. Every reported win was page-read ──────────────────────────────────────
print("\nNo win is reported without its listings being page-read")
for p in res["winningPaths"]:
    if p["status"] == "WIN":
        pc = p["priceCheck"] or {}
        check(f"{p['activeFilters']} fully page-checked",
              pc.get("checked") == pc.get("fetched") and pc.get("checked", 0) > 0, pc)

# ── 9. A second price reuses what GeM already answered ───────────────────────
print("\nTrying another price in the same category reuses GeM's answers")
first = run(cat, 200, [golden("colour", "red", "blue"), golden("size", "L", "M")])
asked_first, read_first = len(FakeGeM.queries), len(FakeGeM.pages_read)
second = run(cat, 250, [golden("colour", "red", "blue"), golden("size", "L", "M")], fresh=False)
check("first run asked GeM", asked_first > 0 and read_first > 0, (asked_first, read_first))
check("second run asked GeM (almost) nothing new",
      len(FakeGeM.queries) <= 1, FakeGeM.queries)
check("and re-read no product pages", len(FakeGeM.pages_read) == 0, FakeGeM.pages_read)
check("the answer is still right at the new price",
      any(p["activeFilters"] == {"colour": "red", "size": "M"} and p["status"] == "WIN"
          for p in second["winningPaths"]),
      [(p["activeFilters"], p["status"]) for p in second["winningPaths"]])
check("reported floors are page prices, not a cached annotation leaking",
      all(p["nicheMinPrice"] == q["nicheMinPrice"]
          for p in second["winningPaths"] for q in first["winningPaths"]
          if p["activeFilters"] == q["activeFilters"]))

# ── 10. Your own product decides what is searched ────────────────────────────
print("\nOnly niches the seller's product belongs in, and never against itself")
URL = "https://mkp.gem.gov.in/x/p-1-{}-cat.html"
G2 = [golden("colour", "red", "blue"), golden("size", "L", "M")]
cat = [
    listing(1, 200, colour="red", size="M"),     # the seller's own listing
    listing(2, 300, colour="red", size="M"),
    listing(3, 150, colour="red", size="L"),
    listing(4, 400, colour="blue", size="L"),    # a win, but not for this product
    listing(5, 150, colour="blue", size="M"),
]
res = run(cat, 200, G2, product_url=URL.format(1))
wins = [p for p in res["winningPaths"] if p["status"] == "WIN"]
check("the product's own niche is a confirmed win",
      [p["activeFilters"] for p in wins] == [{"colour": "red", "size": "M"}], wins)
check("next listing is the rival, not itself", wins and wins[0]["nicheMinPrice"] == 300)
check("a value the product lacks is never queried",
      not any(q.get("colour") == "blue" or q.get("size") == "L" for q in FakeGeM.queries), FakeGeM.queries)
check("the product's specs are reported back",
      {s["filterKey"]: s["value"] for s in res["product"]["specs"]} == {"colour": "red", "size": "M"}, res["product"])

res = run(cat, 200, G2, own_specs=[{"filterKey": "colour", "value": "blue"}, {"filterKey": "size", "value": "L"}])
check("an unlisted product works from hand-picked specs",
      any(p["status"] == "WIN" and p["activeFilters"] == {"colour": "blue", "size": "L"} for p in res["winningPaths"]),
      res["winningPaths"])


def refused(**kw):
    try:
        run(cat, 200, G2, **kw)
    except niche_search.SearchInputError:
        return True
    return False


real_pages = FakeGeM.live_pages
FakeGeM.live_pages = lambda self, urls: {u: {"price": None, "specs": {}} for u in urls}
check("an unreadable product stops the search", refused(product_url=URL.format(1)))
FakeGeM.live_pages = real_pages
check("a required spec the product lacks stops the search",
      refused(product_url=URL.format(1), mandatory_filters=[{"filterKey": "colour", "value": "blue"}]))

check("'Not Applicable' isn't a spec to filter by",
      niche_search._match_specs({"colour": "Not Applicable", "size": "M"}, G2) == {"size": ["M"]})
kept = REAL_CRAWLER._rebuild_filter_values(None, [], [
    {"filterName": "size", "isGolden": True, "values": []}, {"filterName": "trays", "isGolden": False, "values": []}])
check("a golden filter the scan saw no values for is kept", [f["filterName"] for f in kept] == ["size"], kept)

# ── 11. Alone in a niche ─────────────────────────────────────────────────────
cat = [listing(1, 200, colour="red"), listing(2, 100, colour="blue")]
res = run(cat, 200, [golden("colour", "red", "blue")], product_url=URL.format(1))
check("a niche holding only the seller is reported as such, not as a win",
      res["status"] != "WIN" and res["aloneIn"] == [{"colour": "red"}], (res["status"], res["aloneIn"]))

# ── 12. No prices read, no win ───────────────────────────────────────────────
print("\nA win needs prices that were actually read")
FakeGeM.live_pages = lambda self, urls: {u: {"price": None, "specs": {}} for u in urls}
cat = [listing(1, 100, colour="blue"), listing(2, 500, page_price=150, colour="red"), listing(3, 600, colour="red")]
res = run(cat, 200, [golden("colour", "red", "blue")])
FakeGeM.live_pages = real_pages
check("unreadable pages give no win", res["status"] == "UNVERIFIED"
      and not any(p["status"] in ("WIN", "LIKELY") for p in res["winningPaths"]), res["status"])
check("the niche is listed as not verified",
      any(p["activeFilters"] == {"colour": "red"} for p in res["unconfirmedPaths"]), res["unconfirmedPaths"])

# ── 13. The whole niche is read when it is small enough ──────────────────────
cat = [listing(1, 100, colour="blue")] + [listing(i, 300 + i, colour="red") for i in range(2, 32)]
hidden = listing(99, 900, page_price=150, colour="red")
res = run(cat + [hidden], 200, [golden("colour", "red", "blue")])
check("a stale rival past the 24 cheapest takes the win away",
      not any(p["status"] in ("WIN", "LIKELY") for p in res["winningPaths"]), res["winningPaths"][:1])
res = run(cat, 200, [golden("colour", "red", "blue")])
check("a fully read niche is confirmed", res["status"] == "WIN"
      and res["winningPaths"][0]["priceCheck"]["checked"] == 30, res["winningPaths"][:1])

# ── 14. Too big to read in full: likely, and refined to a confirmed one ──────
cat = [listing(1, 100, colour="blue", size="M")] + [
    listing(i, 300 + i, colour="red", size="M" if i % 4 == 0 else "L") for i in range(2, 162)]
res = run(cat, 200, [golden("colour", "red", "blue")])
check("a niche too big to read is only likely", res["status"] == "LIKELY", res["status"])
res = run(cat, 200, G2)
check("a narrower confirmed win is listed ahead of the likely one",
      [p["status"] for p in res["winningPaths"]][:2] == ["WIN", "LIKELY"]
      and res["winningPaths"][0]["activeFilters"] == {"colour": "red", "size": "M"},
      [(p["status"], p["activeFilters"]) for p in res["winningPaths"]])

# ── 15. GeM refusing requests stops the search ───────────────────────────────
print("\nWhen GeM refuses requests the search stops and says so")
real_query = FakeGeM.crawl_filtered_prices


def blocked_query(self, url, filters, *a, **k):
    if not filters:
        return real_query(self, url, filters, *a, **k)
    FakeGeM.queries.append(filters)
    return {"error": True, "min_price": None, "total": 0, "product_count": 0, "seller_count": 0}


FakeGeM.crawl_filtered_prices = blocked_query
res = run(cat, 200, [golden("colour", *[f"c{i}" for i in range(60)])])
FakeGeM.crawl_filtered_prices = real_query
check("it stops early", res["blocked"] and len(FakeGeM.queries) < 30, (res["blocked"], len(FakeGeM.queries)))
check("and is not a verdict on the price", res["status"] == "UNREACHABLE", res["status"])

# ── 16. Re-checking one niche reads fresh prices ─────────────────────────────
print("\nRe-check ignores what was cached")
cat = [listing(1, 100, colour="blue"), listing(2, 300, colour="red"), listing(3, 350, colour="red")]
run(cat, 200, [golden("colour", "red", "blue")])
cat[1]["page"] = 150
again = niche_search.recheck_niche("https://mkp.gem.gov.in/x/search", 200, {"colour": "red"})
check("a price cut since the search is caught", again["status"] == "PARTIAL" and again["nicheMinPrice"] == 150, again)
again = niche_search.recheck_niche("https://mkp.gem.gov.in/x/search", 200, {"colour": "red"}, product_url=URL.format(2))
check("the seller's own listing isn't a rival here either", again["status"] == "WIN", again)

print(f"\n{'=' * 60}\n{passed} passed, {failed} failed\n{'=' * 60}")
sys.exit(1 if failed else 0)
