import "./Results.css";
import { useState } from "react";
import {
  Lightning,
  CheckCircle,
  Warning,
  XCircle,
  Lightbulb,
  ArrowClockwise,
  CaretLeft,
  CaretRight,
  ArrowRight,
} from "@phosphor-icons/react";

const money = (n) => (n == null ? "—" : `₹${n.toLocaleString()}`);

/** GeM filter names trail a long parenthetical spec range; the title keeps it. */
const shortName = (s) => (s || "").replace(/\s*\([^)]*\)\s*$/, "");

const VERDICT = {
  WIN: "Confirmed",
  LIKELY: "Likely",
  UNVERIFIED: "Not verified",
  PARTIAL: "Undercut",
};

const filterLine = (activeFilters, filters) =>
  Object.entries(activeFilters || {})
    .map(([key, val]) => {
      const gf = filters?.find((f) => f.filterKey === key);
      return `${shortName(gf?.filterName || key)}: ${val}`;
    })
    .join("  ·  ");

/** One elimination step: the filter applied, and what it did to the floor. */
function Step({ step, index, isLast }) {
  const lifted =
    step.newMinPrice != null && step.prevMinPrice != null && step.newMinPrice > step.prevMinPrice;

  return (
    <li className="res-step">
      <span className="res-step-rail" aria-hidden="true">
        <span className="res-step-node">{index + 1}</span>
        {!isLast && <span className="res-step-line" />}
      </span>

      <div className="res-step-body">
        <div className="res-step-filter">
          <span className="res-step-name" title={step.filterApplied?.filterName}>
            {shortName(step.filterApplied?.filterName)}
          </span>
          <ArrowRight size={13} weight="bold" className="res-step-arrow" />
          <span className="res-step-value">{step.filterApplied?.value}</span>
        </div>

        <dl className="res-step-effect">
          <div>
            <dt>Floor</dt>
            <dd className={lifted ? "is-up" : ""}>
              {money(step.newMinPrice)}
              {lifted && <span className="res-delta">+{(step.newMinPrice - step.prevMinPrice).toLocaleString()}</span>}
            </dd>
          </div>
          <div>
            <dt>Products</dt>
            <dd>{step.newTotal?.toLocaleString() ?? "—"}</dd>
          </div>
          <div>
            <dt>Sellers</dt>
            <dd>{step.sellerCount ?? "—"}</dd>
          </div>
        </dl>
      </div>
    </li>
  );
}

function CompetitorCard({ role, competitor, onOpen }) {
  if (!competitor) return null;
  // GeM prefixes listing titles with the seller name, which we already show below.
  const brand = competitor.brand || "";
  const name =
    brand && competitor.name?.startsWith(brand)
      ? competitor.name.slice(brand.length).replace(/^[\s\-–—]+/, "")
      : competitor.name;
  return (
    <button type="button" className="res-rival" onClick={() => onOpen(competitor, role)}>
      <span className="res-rival-role">{role}</span>
      <span className="res-rival-name" title={competitor.name}>{name}</span>
      <span className="res-rival-meta">
        <span className="res-rival-brand">{brand || "Unknown seller"}</span>
        <span className="res-rival-price">{money(competitor.price)}</span>
      </span>
      {competitor.pricePageChecked && competitor.searchPrice !== competitor.price && (
        <span className="res-rival-stale">
          GeM search still lists <s>{money(competitor.searchPrice)}</s>
        </span>
      )}
    </button>
  );
}

export default function ChainHuntResults({
  chainStatus,
  chainResults,
  chainError,
  onChainHunt,
  priceNum,
  chainPathIdx,
  setChainPathIdx,
  scrapedData,
  onFetchCompetitorSpecs,
  onRecheck,
  recheckingIdx,
  recheckError,
}) {
  const [showAllPaths, setShowAllPaths] = useState(false);
  if (chainStatus === "idle") return null;

  if (chainStatus === "loading") {
    return (
      <div className="card fade-in fade-in-d2">
        <div className="chain-loading">
          <span className="spin spin-amber" />
          <div className="chain-loading-title">
            <Lightning size={16} weight="fill" className="inline-icon" /> Hunting your L1 path
          </div>
          <div className="chain-loading-sub">
            Searching only niches your product belongs in. This can take a few minutes.
          </div>
          <div className="chain-loading-bar"><div className="chain-loading-fill" /></div>
          <ol className="run-phases">
            <li className="run-phase is-on"><span className="tag">scan</span><span className="txt">Reading the category and its golden filters</span></li>
            <li className="run-phase is-on"><span className="tag">hunt</span><span className="txt">Asking GeM to count every filter combination, up to four deep</span></li>
            <li className="run-phase is-on"><span className="tag">verify</span><span className="txt">Pricing the deciding listings from their product pages</span></li>
            <li className="run-phase"><span className="tag">result</span><span className="txt">Ranking the paths that clear your price</span></li>
          </ol>
        </div>
      </div>
    );
  }

  if (chainStatus === "error") {
    return (
      <div className="card fade-in fade-in-d2">
        <div className="err-box">
          {chainError}
          <div className="flex-row-gap-16">
            <button className="btn btn-primary flex-1" onClick={onChainHunt}>Retry</button>
          </div>
        </div>
      </div>
    );
  }

  if (!chainResults) return null;

  // "We couldn't read the category" is not "no path exists". Reporting the
  // first as the second tells a seller their price is unwinnable when nothing
  // was ever searched.
  if (chainResults.status === "UNREACHABLE") {
    return (
      <div className="card fade-in fade-in-d2">
        <div className="err-box">
          GeM didn't return a readable response for this category, so nothing was
          searched — this is not a verdict on your price.
          {chainResults.errorReason && (
            <div className="res-foot-meta" style={{ marginTop: 8 }}>
              {chainResults.errorReason}
            </div>
          )}
          <div className="flex-row-gap-16">
            <button className="btn btn-primary flex-1" onClick={onChainHunt}>Try again</button>
          </div>
        </div>
      </div>
    );
  }

  const paths = chainResults.winningPaths || [];
  const unconfirmed = chainResults.unconfirmedPaths || [];
  const unrecognized = chainResults.unrecognizedValues || [];
  // Only worth flagging when the known values clearly miss part of the category.
  const gaps = (chainResults.filterCoverage || []).filter((c) => c.share < 0.9);
  const hasPaths = paths.length > 0;
  const path = hasPaths ? paths[chainPathIdx] || paths[0] : null;
  // A re-check can change one niche's verdict, so the headline follows the
  // niche on screen rather than the search as a whole.
  const verdict = path?.status || chainResults.status;
  const isWin = verdict === "WIN";
  const isLikely = verdict === "LIKELY";
  const alone = chainResults.aloneIn || [];
  const product = chainResults.product;
  const steps = path?.iterations || [];
  const gap = path?.nicheMinPrice != null ? path.nicheMinPrice - priceNum : null;

  const HeadIcon = isWin ? CheckCircle : hasPaths ? Warning : XCircle;
  const tone = isWin ? "win" : hasPaths || unconfirmed.length ? "partial" : "none";
  const headline = isWin
    ? "Confirmed: your price is the cheapest in this niche."
    : isLikely
    ? "Likely win: the cheapest listings here cost more than yours, but not every listing was checked."
    : verdict === "UNVERIFIED"
    ? "Not verified: too few product pages could be read to call this a win."
    : hasPaths
    ? `Not a win: a listing here sells at ${money(path.nicheMinPrice)}, against your ${money(priceNum)}.`
    : `No filter combination makes you L1 at ${money(priceNum)}.`;

  return (
    <div className="card fade-in fade-in-d2">
      {/* ── The answer ─────────────────────────────────────────── */}
      <header className="res-head" data-tone={tone}>
        <HeadIcon size={20} weight="fill" className="res-head-icon" />
        <h2 className="res-headline">{headline}</h2>
      </header>

      {product ? (
        <p className="res-provenance">
          Searched for your product: {product.specs.map((s) => `${shortName(s.filterName)}: ${s.value}`).join(" · ")}
        </p>
      ) : (
        <p className="res-provenance">
          Your product wasn't given, so check that it has these specs before using a niche.
        </p>
      )}
      {chainResults.blocked && (
        <p className="res-provenance">
          <strong>GeM started refusing requests</strong>, so this search stopped early. Wait a few minutes and run it again.
        </p>
      )}

      {path && (
        <dl className="res-summary" data-scope="live">
          <div>
            <dt>Your price</dt>
            <dd>{money(priceNum)}</dd>
          </div>
          <div>
            <dt>Next listing</dt>
            <dd>{money(path.nicheMinPrice)}</dd>
          </div>
          {gap != null && (
            <div>
              <dt>Gap</dt>
              <dd className={gap > 0 ? "is-up" : ""}>{gap > 0 ? `+${gap.toLocaleString()}` : gap.toLocaleString()}</dd>
            </div>
          )}
          <div>
            <dt>In niche</dt>
            <dd>{path.totalProducts?.toLocaleString() ?? "—"}</dd>
          </div>
          <div>
            <dt>Sellers</dt>
            <dd>{path.sellerCount ?? "—"}</dd>
          </div>
        </dl>
      )}

      {path?.priceCheck && (
        <p className="res-provenance">
          {path.priceCheck.checked >= path.priceCheck.listings
            ? `Every rival listing in this niche was priced from its own product page`
            : `Priced from the product pages of ${path.priceCheck.checked} of the ${path.priceCheck.listings.toLocaleString()} listings in this niche, cheapest first`}
          {path.priceCheck.corrected > 0 && (
            <> · <strong>{path.priceCheck.corrected}</strong> had a stale price in GeM's search and were corrected</>
          )}
        </p>
      )}

      {path && (
        <div className="res-recheck">
          <button
            type="button" className="btn" disabled={recheckingIdx != null}
            onClick={() => onRecheck(chainPathIdx)}
          >
            {recheckingIdx === chainPathIdx ? <><span className="spin" /> Reading fresh prices...</> : "Re-check now"}
          </button>
          <span className="res-foot-meta">
            {recheckError || `Prices as of ${new Date((path.checkedAt || chainResults.checkedAt) * 1000).toLocaleTimeString()}. Re-check before you act on them.`}
          </span>
        </div>
      )}

      {/* ── Which path ─────────────────────────────────────────── */}
      {hasPaths && (
        <section className="res-paths">
          <div className="res-paths-bar">
            <span className="res-paths-label">
              Path <strong>{chainPathIdx + 1}</strong> of {paths.length}
              <span className="res-paths-steps">{steps.length} filter{steps.length !== 1 ? "s" : ""}</span>
            </span>
            <div className="res-paths-nav">
              <button
                type="button" className="res-icon-btn" aria-label="Previous path"
                disabled={chainPathIdx === 0}
                onClick={() => setChainPathIdx(Math.max(0, chainPathIdx - 1))}
              >
                <CaretLeft size={14} weight="bold" />
              </button>
              <button
                type="button" className="res-icon-btn" aria-label="Next path"
                disabled={chainPathIdx >= paths.length - 1}
                onClick={() => setChainPathIdx(Math.min(paths.length - 1, chainPathIdx + 1))}
              >
                <CaretRight size={14} weight="bold" />
              </button>
              {paths.length > 1 && (
                <button type="button" className="res-text-btn" onClick={() => setShowAllPaths((v) => !v)}>
                  {showAllPaths ? "Hide" : "All paths"}
                </button>
              )}
            </div>
          </div>

          {showAllPaths && (
            <ul className="res-path-list">
              {paths.map((p, i) => (
                <li key={i}>
                  <button
                    type="button"
                    className="res-path-row"
                    aria-current={i === chainPathIdx}
                    onClick={() => { setChainPathIdx(i); setShowAllPaths(false); }}
                  >
                    <span className="res-path-n">{i + 1}</span>
                    <span className="res-path-filters">
                      {filterLine(p.activeFilters, scrapedData?.filters)}
                    </span>
                    <span className="res-path-verdict" data-verdict={p.status}>{VERDICT[p.status]}</span>
                    <span className="res-path-floor">{money(p.nicheMinPrice)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* ── How it got there ───────────────────────────────────── */}
      {steps.length > 0 && (
        <section className="res-section">
          <h3 className="res-section-title">
            Elimination steps
            <span className="res-section-note">
              GeM's own counts across all {chainResults.searchedListings?.toLocaleString() ?? ""} listings,
              at search-index prices; the verdict above is priced from product pages
            </span>
          </h3>
          <ol className="res-steps">
            {steps.map((step, i) => (
              <Step key={i} step={step} index={i} isLast={i === steps.length - 1} />
            ))}
          </ol>
          {path?.isUntapped && (
            <p className="res-note">No competitors remain in this niche at all — it's untapped.</p>
          )}
        </section>
      )}

      {/* ── Who you'd be up against ────────────────────────────── */}
      {path?.competitorInsights && (path.competitorInsights.l2 || path.competitorInsights.l3) && (
        <section className="res-section">
          <h3 className="res-section-title">
            Who you'd sit above
            <span className="res-section-note">
              Prices read from each listing's own page, the price a buyer pays
            </span>
          </h3>
          <div className="res-rivals">
            <CompetitorCard role="L2" competitor={path.competitorInsights.l2} onOpen={onFetchCompetitorSpecs} />
            <CompetitorCard role="L3" competitor={path.competitorInsights.l3} onOpen={onFetchCompetitorSpecs} />
          </div>
        </section>
      )}

      {/* ── When nothing clears the price ──────────────────────── */}
      {verdict === "PARTIAL" && chainResults.status === "PARTIAL" && chainResults.bestAchievablePrice && (
        <p className="res-advice">
          <Lightbulb size={15} weight="fill" />
          List below <strong>{money(chainResults.bestAchievablePrice)}</strong> to take L1 — that's the
          highest floor these filters can reach.
        </p>
      )}

      {alone.length > 0 && (
        <p className="res-note">
          Your listing is the only one in: {alone.map((a) => filterLine(a, scrapedData?.filters)).join("; ")}.
          There is nobody to beat there, but buyers often need several sellers to compare.
        </p>
      )}

      {/* ── Leads GeM wouldn't confirm ─────────────────────────── */}
      {unconfirmed.length > 0 && (
        <section className="res-section">
          <h3 className="res-section-title">
            {unconfirmed.length} niche{unconfirmed.length !== 1 ? "s" : ""} not verified
            <span className="res-section-note">Not wins</span>
          </h3>
          <p className="res-note">
            GeM's search prices put you first here, but too few product pages could be read to
            trust that. Run the search again later, or check them by hand.
          </p>
          <ul className="res-lead-list">
            {unconfirmed.map((lead, i) => (
              <li key={i} className="res-lead">
                <span className="res-lead-filters">
                  {filterLine(lead.activeFilters, scrapedData?.filters)}
                </span>
                <span className="res-lead-meta">
                  {lead.totalProducts?.toLocaleString()} listings · {lead.priceCheck?.checked ?? 0} read
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* ── What the search couldn't see ─────────────────────── */}
      {(gaps.length > 0 || unrecognized.length > 0 || chainResults.budgetExhausted) && (
        <section className="res-section">
          <h3 className="res-section-title">
            Limits of this search
            <span className="res-section-note">Niches it could not measure</span>
          </h3>
          {chainResults.budgetExhausted && (
            <p className="res-note">
              The search stopped at its budget of {chainResults.nicheQueries} niches with{" "}
              {chainResults.unexploredCombinations} combinations still unexplored, so more winning
              niches may exist than the {chainResults.totalPaths} shown.
            </p>
          )}
          {gaps.length > 0 && (
            <p className="res-note">
              Some filters have values the category scan never saw, so niches built on them weren't
              tried: {gaps.map((g) => `${shortName(g.filterName)} (known values cover ${Math.round(g.share * 100)}% of listings)`).join("; ")}.
            </p>
          )}
          {unrecognized.length > 0 && (
            <p className="res-note">
              GeM's search returns nothing for {unrecognized.length} filter value
              {unrecognized.length !== 1 ? "s" : ""} even though listings carry them, so niches using them
              can't be checked: {unrecognized.map((u) => `${shortName(u.filterName)}: ${u.value}`).join("; ")}.
            </p>
          )}
        </section>
      )}

      {/* ── Provenance ─────────────────────────────────────────── */}
      <footer className="res-foot">
        <span className="res-foot-meta">
          {chainResults.totalPaths} path{chainResults.totalPaths !== 1 ? "s" : ""} ·{" "}
          {chainResults.nicheQueries != null && <>{chainResults.nicheQueries} niches measured · </>}
          {chainResults.totalApiCalls} requests · {chainResults.goldenFilterCount} golden filters ·{" "}
          {chainResults.elapsed}s · market floor {money(chainResults.marketMinPrice)}
        </span>
        <button type="button" className="res-text-btn" onClick={onChainHunt}>
          <ArrowClockwise size={14} weight="bold" /> Run again
        </button>
      </footer>
    </div>
  );
}
