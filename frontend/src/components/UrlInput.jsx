import { CheckCircle, ArrowRight } from "@phosphor-icons/react";

export default function UrlInput({
  gemUrl,
  setGemUrl,
  scrapeStatus,
  onScrape,
  scrapeError,
  scrapedData
}) {
  return (
    <div className="card fade-in">
      <div className="card-hdr">
        <div>
          <div className="card-title">Category URL</div>
          <div className="card-desc">
            Drop in a category link from mkp.gem.gov.in.
          </div>
        </div>
      </div>
      <div className="input-row">
        <input
          type="text"
          value={gemUrl}
          onChange={(e) => setGemUrl(e.target.value)}
          placeholder="mkp.gem.gov.in/.../search or mkp.gemorion.org/.../search#/?q=..."
          onKeyDown={(e) => e.key === "Enter" && onScrape()}
          id="gem-url-input"
        />
        <button
          className="btn btn-primary"
          onClick={onScrape}
          disabled={scrapeStatus === "loading" || !gemUrl.trim()}
          id="scrape-btn"
        >
          {scrapeStatus === "loading" ? (
            <>
              <span className="spin" />
              Scanning...
            </>
          ) : (
            <>Scan Category <ArrowRight size={15} weight="bold" /></>
          )}
        </button>
      </div>
      {scrapeStatus === "loading" && (
        <div className="loading">
          <span className="spin spin-muted" />
          Reading the category · pulling golden filters
          <br />
          <span className="card-desc">
            Fetching live data from GeM
          </span>
        </div>
      )}
      {scrapeError && <div className="err-box">{scrapeError}</div>}
      {scrapeStatus === "done" && scrapedData && (
        <div className="info-box">
          <CheckCircle size={14} weight="fill" className="inline-icon" />{" "}
          <strong>{scrapedData.filters.filter((f) => f.isGolden).length} golden filters</strong> found across{" "}
          <strong>{scrapedData.totalResults.toLocaleString()} products</strong>
        </div>
      )}
    </div>
  );
}
