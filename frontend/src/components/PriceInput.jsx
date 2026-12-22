import { useState } from "react";
import { ArrowRight, CheckCircle } from "@phosphor-icons/react";
import SpecPicker from "./SpecPicker.jsx";

export default function PriceInput({
  sellerPrice,
  setSellerPrice,
  scrapedData,
  minCatPrice,
  priceNum,
  onContinue,
  mandatoryFilters,
  setMandatoryFilters,
  productUrl,
  setProductUrl,
  product,
  setProduct,
  productStatus,
  productError,
  onReadProduct,
  ownSpecs,
  setOwnSpecs,
}) {
  const [byHand, setByHand] = useState(ownSpecs.length > 0);
  const productKnown = Boolean(product) || (byHand && ownSpecs.length > 0);
  const loading = productStatus === "loading";

  return (
    <div className="card fade-in fade-in-d1 relative-z-50">
      <div className="card-hdr">
        <div>
          <div className="card-title">Your Product</div>
          <div className="card-desc">
            We only look for niches your product really belongs in.
          </div>
        </div>
      </div>

      {!byHand && (
        <div className="input-row">
          <input
            type="text"
            value={productUrl}
            onChange={(e) => { setProductUrl(e.target.value); setProduct(null); }}
            onKeyDown={(e) => e.key === "Enter" && onReadProduct()}
            placeholder="Your product's GeM link (ends in -cat.html)"
            aria-label="Your product's GeM link"
            id="product-url-input"
          />
          <button className="btn btn-primary" onClick={onReadProduct} disabled={loading || !productUrl.trim()}>
            {loading ? <><span className="spin" /> Reading...</> : "Read my product"}
          </button>
        </div>
      )}
      {!byHand && productStatus === "error" && <div className="err-box" role="alert">{productError}</div>}

      {!byHand && product && (
        <div className="own-product">
          <div className="own-product-head">
            <CheckCircle size={15} weight="fill" /> Read from your listing
            {product.price != null && <> · listed at ₹{product.price.toLocaleString()}</>}
          </div>
          <div className="chips-container">
            {product.specs.map((s) => (
              <div key={`${s.filterKey}-${s.value}`} className="chip-item">
                <span className="chip-label">{s.filterName}:</span>
                <strong className="chip-value">{s.value}</strong>
              </div>
            ))}
          </div>
          {product.missing.length > 0 && (
            <div className="mandatory-desc">
              Not on your listing, or not applicable, so not used: {product.missing.join(", ")}.
            </div>
          )}
        </div>
      )}

      {byHand && (
        <SpecPicker
          filters={scrapedData.filters}
          selected={ownSpecs}
          setSelected={setOwnSpecs}
          label="+ Add a spec your product has"
        />
      )}

      <button
        type="button"
        className="res-text-btn own-product-toggle"
        onClick={() => { setByHand((v) => !v); setProduct(null); setOwnSpecs([]); }}
      >
        {byHand ? "My product is on GeM: use its link" : "Not listed on GeM yet? Pick its specs"}
      </button>

      <div className="card-title own-price-title">Your Price</div>
      <div className="flex-align-center-gap-16">
        <div className="price-wrap">
          <span className="price-sym">₹</span>
          <input
            type="number"
            value={sellerPrice}
            onChange={(e) => setSellerPrice(e.target.value)}
            placeholder={minCatPrice.toLocaleString()}
            aria-label="Your price"
            id="price-input"
          />
        </div>
        {priceNum > 0 && (
          <div className="flex-gap-12-ml-auto">
            <button
              className="chain-hunt-trigger"
              onClick={onContinue}
              disabled={!productKnown}
              title={productKnown ? undefined : "Add your product first"}
            >
              Find my L1 path <ArrowRight size={16} weight="bold" />
            </button>
          </div>
        )}
      </div>

      <details className="mandatory-filters-section mandatory-section">
        <summary className="mandatory-title">Lock in required specs</summary>
        <div className="mandatory-desc">
          Specs the buyer won't budge on. We'll build the rest of the path to L1 around them.
        </div>
        <SpecPicker
          filters={scrapedData.filters}
          selected={mandatoryFilters}
          setSelected={setMandatoryFilters}
          label="+ Add Required Spec"
        />
      </details>
    </div>
  );
}
