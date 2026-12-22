# Frontend Redesign: Light SaaS Wizard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the current always-visible dark "Obsidian Precision" single-page layout with a light, minimal, indigo-accented 4-step wizard (Category → Price → Analysis → Results), and simplify the Chain Hunt results screen to lead with a plain-language headline.

**Architecture:** Pure frontend visual/structural refactor. `index.css` design tokens are swapped from dark to light (component CSS mostly cascades automatically since it already consumes tokens via `var(--...)`). `App.jsx` gains `currentStep`/`furthestStep`/`activeTool` state that gates which existing component renders. Two new presentational components (`StepIndicator`, `ToolChoice`) are added; `UrlInput`, `PriceInput`, `SurgicalStrike`, `ChainHuntResults` keep their data-fetching logic and are edited in place. No backend, API, or algorithm changes.

**Tech Stack:** React 18 + Vite, plain CSS (custom properties, no framework/preprocessor), no test runner configured for the frontend.

## Global Constraints

- No backend/API contract changes — every task in this plan touches only `frontend/`.
- No dark-mode toggle — this is a one-way theme replacement (per the approved spec, `docs/superpowers/specs/2026-07-16-frontend-redesign-design.md`).
- No automated frontend test suite exists. Every task's verification step is a manual check using the Vite dev server (`npm run dev` in `frontend/`), per spec section 5. Do not invent a test framework to satisfy this — follow the manual steps as written.
- Reuse existing CSS custom-property tokens (`--surface-*`, `--ink-*`, `--primary*`, `--success*`, `--amber*`, `--danger*`, `--glass*`, `--space-*`, `--radius-*`, `--shadow-*`) rather than introducing new ad-hoc colors — component rules consume these tokens, so retheming `:root` cascades automatically almost everywhere.
- Accent color is indigo `#4F46E5` (see spec section 1) — do not substitute a different hue.

---

## Task 1: Global light-theme CSS retheme

**Files:**
- Modify: `frontend/src/index.css`

**Interfaces:**
- Produces: the full set of light-theme token values in `:root` (`--surface-*`, `--ink-*`, `--primary*`, `--success*`, `--amber*`, `--danger*`, `--glass*`, `--font-mono`) that every later task's new CSS relies on.

This task retunes the design tokens from dark to light and sweeps hardcoded dark-theme color literals scattered through the file (most component rules already use `var(--token)` and will retheme automatically once `:root` changes). No JSX/component files are touched in this task — verification is a full visual pass over the *current* (pre-wizard) single-page app.

- [ ] **Step 1: Replace the Google Fonts import**

In `frontend/src/index.css` line 1, replace:

```css
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&family=JetBrains+Mono:wght@400;500;600;700&display=swap');
```

with:

```css
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&display=swap');
```

- [ ] **Step 2: Replace the `:root` design-token block**

Replace the entire `:root { ... }` block (currently lines 12–97, from `:root {` through its closing `}` right before `/* ── Base ── */`) with:

```css
:root {
  /* Surface layers (light theme) */
  --surface-lowest:  #FAFAFB;
  --surface-low:     #FFFFFF;
  --surface-base:    #FFFFFF;
  --surface-1:       #F5F5F7;
  --surface-2:       #EEEEF1;
  --surface-3:       #E5E7EB;
  --surface-4:       #D8D8DE;
  --surface-bright:  #FFFFFF;

  /* Text hierarchy (verified ≥4.5:1 contrast against surface-base) */
  --ink:             #1A1A1F;
  --ink-muted:       #4B4B57;
  --ink-subtle:      #7A7A87;
  --ink-ghost:       #B8B8C2;

  /* Brand: Primary Indigo */
  --primary:          #4F46E5;
  --primary-bright:   #6366F1;
  --primary-dim:      #4338CA;
  --primary-glow:     #EEF2FF;

  /* Semantic: Success (Green) */
  --success:          #16A34A;
  --success-bright:   #22C55E;
  --success-glow:     #F0FDF4;

  /* Semantic: Warning/Highlight (Amber) */
  --amber:            #D97706;
  --amber-bright:     #F59E0B;
  --amber-glow:       #FFFBEB;

  /* Semantic: Danger/Competitor (Red) */
  --danger:           #DC2626;
  --danger-bright:    #EF4444;
  --danger-glow:      #FEF2F2;

  /* Flat surfaces (no glass/blur effects in the light theme) */
  --glass:            #FFFFFF;
  --glass-border:     #E5E7EB;
  --glass-hover:      #F5F5F7;
  --glass-active:     #EEEEF1;

  /* Typography */
  --font-body:   'Inter', system-ui, -apple-system, sans-serif;
  --font-mono:   var(--font-body);

  /* Radii */
  --radius-xs:   4px;
  --radius-sm:   8px;
  --radius:      12px;
  --radius-lg:   16px;
  --radius-pill: 999px;

  /* Spacing (4px unit) */
  --space-1:   4px;
  --space-2:   8px;
  --space-3:   12px;
  --space-4:   16px;
  --space-5:   20px;
  --space-6:   24px;
  --space-8:   32px;
  --space-10:  40px;
  --space-12:  48px;

  /* Shadows (flat at rest; only used on hover per component rules) */
  --shadow-sm:  0 1px 2px rgba(0, 0, 0, 0.04);
  --shadow-md:  0 4px 16px rgba(0, 0, 0, 0.06);
  --shadow-lg:  0 12px 32px rgba(0, 0, 0, 0.10);

  /* Motion */
  --ease-out:    cubic-bezier(0.16, 1, 0.3, 1);
  --ease-in-out: cubic-bezier(0.65, 0, 0.35, 1);
  --duration-sm: 150ms;
  --duration-md: 250ms;
  --duration-lg: 400ms;

  /* Z-index scale (semantic) */
  --z-base:     1;
  --z-dropdown: 100;
  --z-sticky:   200;
  --z-overlay:  300;
  --z-modal:    400;
  --z-toast:    500;
}
```

- [ ] **Step 3: Remove the ambient glow background effect**

Delete the `body::before` and `body::after` rules entirely (the "Ambient background radials" comment and both rules, currently just above the `/* ── Animations ── */` section):

```css
/* Ambient background radials */
body::before {
  content: '';
  position: fixed;
  top: -35%;
  left: -15%;
  width: 60%;
  height: 60%;
  background: radial-gradient(ellipse, rgba(108, 92, 231, 0.05) 0%, transparent 65%);
  pointer-events: none;
  z-index: 0;
}

body::after {
  content: '';
  position: fixed;
  bottom: -25%;
  right: -10%;
  width: 50%;
  height: 50%;
  background: radial-gradient(ellipse, rgba(0, 206, 201, 0.03) 0%, transparent 65%);
  pointer-events: none;
  z-index: 0;
}
```

Delete this block entirely — the light theme has no ambient glow.

- [ ] **Step 4: Remove the glow keyframe animation**

In the `@keyframes` block, delete `pulseGlow` entirely:

```css
@keyframes pulseGlow {
  0%, 100% { box-shadow: 0 0 12px var(--primary-glow); }
  50%      { box-shadow: 0 0 28px var(--primary-glow); }
}
```

(If any rule elsewhere references `animation: pulseGlow`, remove that `animation` declaration too — search for `pulseGlow` to confirm; as of this plan it is defined but not referenced by any selector, so deleting the keyframes alone is sufficient.)

- [ ] **Step 5: Flatten `.card` (remove glassmorphism blur)**

Replace:

```css
.card {
  background: var(--glass);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  padding: var(--space-6);
  margin-bottom: var(--space-4);
  box-shadow: var(--shadow-sm);
  transition: border-color var(--duration-md) var(--ease-out);
}

.card:hover {
  border-color: rgba(255, 255, 255, 0.12);
}
```

with:

```css
.card {
  background: var(--surface-base);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  padding: var(--space-6);
  margin-bottom: var(--space-4);
  box-shadow: var(--shadow-sm);
  transition: box-shadow var(--duration-md) var(--ease-out);
}

.card:hover {
  box-shadow: var(--shadow-md);
}
```

- [ ] **Step 6: Delete the dead legacy mandatory-filters/dropdown CSS block**

The section from the `/* ── Mandatory Filters Section ── */` comment through the end of the `/* ── Filter Dropdown ── */` section (the block containing `.mandatory-section`, `.mandatory-section-title`, `.mandatory-section-desc`, `.filter-chips`, `.filter-chip*`, `.filter-dropdown-*` selectors — roughly 180 lines, ending right before the `/* ── Chain Hunt Results ── */` comment) is dead code: the actual JSX in `PriceInput.jsx` uses a *different* set of class names (`.mandatory-title`, `.chip-item`, `.dropdown-wrap`, etc.) defined later in the file under `/* ── Custom Layout & Component Helpers ── */`. Confirm this before deleting by running:

```
grep -n "mandatory-section-title\|filter-chip\|filter-dropdown-" frontend/src/index.css
```

Expected: all matches fall within the one contiguous block described above (none inside `UrlInput.jsx`, `PriceInput.jsx`, or `SurgicalStrike.jsx` reference these exact class names — you can confirm with `grep -rn "filter-chip\|filter-dropdown" frontend/src/components` which should return no results). Delete the whole block.

- [ ] **Step 7: Sweep remaining hardcoded color literals**

Run:

```
grep -noE "rgba\([0-9]+, [0-9]+, [0-9]+, [0-9.]+\)|#[0-9a-fA-F]{3,6}" frontend/src/index.css | sort | uniq -c | sort -rn
```

For every remaining hardcoded literal *outside* the `:root` block, apply these rules (all are mechanical, based on which brand color family the literal belongs to):

| Literal family | Replace with |
|---|---|
| `rgba(255, 255, 255, 0.0X)` (white glass tints) | `var(--glass-hover)` if used as a hover/active background; `var(--glass-border)` if used as a border/divider |
| `rgba(108, 92, 231, *)` (old purple) | `var(--primary-glow)` for backgrounds, `var(--primary)` for borders/text |
| `rgba(0, 206, 201, *)` (old teal success) | `var(--success-glow)` for backgrounds, `var(--success)` for borders/text |
| `rgba(240, 191, 99, *)` (amber tints) | `var(--amber-glow)` for backgrounds, `var(--amber)` for borders/text |
| `rgba(239, 68, 68, *)` (danger tints) | `var(--danger-glow)` for backgrounds, `var(--danger)` for borders/text |
| `rgba(14, 13, 21, 0.9X)` / `rgba(10, 11, 15, *)` (dark panel backgrounds, e.g. `.dropdown-menu`, `.filter-dropdown-menu`) | `var(--surface-base)` — dropdown panels are now solid white cards with a border + `var(--shadow-lg)`, not translucent dark panels |
| `#8b7cf7`, `#e8a940` (gradient end-stops on `.btn-primary`, `.chain-hunt-trigger`) | Delete the gradient; use a flat `background: var(--primary)` or `background: var(--amber)` respectively — flat color, no gradient, per the "no glow" visual system |
| `#ffdea7`, `#ffb4ab`, `#c6bfff` | `var(--amber-bright)`, `var(--danger-bright)`, `var(--primary-bright)` respectively |
| `#c9982e`, `#c8c4d7`, `#e5e0ed` | Nearest matching token by role (muted/subtle text → `var(--ink-muted)`/`var(--ink-subtle)`; amber accent → `var(--amber)`) — check the surrounding rule's purpose before picking |
| Any `box-shadow` whose sole purpose is a colored ambient glow (e.g. `.chain-hunt-trigger`'s `box-shadow: 0 0 24px var(--amber-glow), 0 2px 12px rgba(0, 0, 0, 0.3)`) | A single flat shadow: `box-shadow: var(--shadow-sm);` at rest, `box-shadow: var(--shadow-md);` on `:hover` |
| `backdrop-filter: blur(...)` on `.dropdown-menu` / `.filter-dropdown-menu` (already deleted in Step 6) | Remove — flat surfaces don't need blur. **Keep** `backdrop-filter: blur(8px)` on `.modal-overlay` — a dimmed scrim behind a modal is still correct in a light theme. |
| `#0a0b0f` used as a fixed near-black text color on a colored button (e.g. `.chain-hunt-trigger`'s `color: #0a0b0f`) | Leave as-is — it's a deliberate high-contrast text color on a bright button background, not a theme surface color |
| `rgba(0, 0, 0, 0.XX)` used purely as a neutral shadow (not a colored tint) | Leave as-is, or retune the alpha down slightly (≤0.10) to match the new flat `--shadow-*` tokens if it looks too heavy on white |

- [ ] **Step 8: Verify no theme-colored literals remain**

Run:

```
grep -noE "rgba\(255, 255, 255|rgba\(108, 92, 231|rgba\(0, 206, 201|rgba\(240, 191, 99|rgba\(239, 68, 68|rgba\(14, 13, 21|rgba\(10, 11, 15" frontend/src/index.css
```

Expected: no output (zero matches). Then run:

```
grep -n "backdrop-filter" frontend/src/index.css
```

Expected: exactly one match, inside the `.modal-overlay` rule.

- [ ] **Step 9: Manual visual check**

```
cd frontend && npm run dev
```

Open the printed local URL in a browser. Confirm:
- Page background is light (not black/dark navy).
- Cards are white with a thin gray border, no blur/glass haze.
- The header, URL input, price input, and (after scraping) chain hunt results all render in light gray/white/indigo — no leftover dark-navy panels or neon-purple glow.
- No visual regressions in layout/spacing (only colors should have changed at this point — the wizard restructuring happens in later tasks).

- [ ] **Step 10: Commit**

```bash
git add frontend/src/index.css
git commit -m "Retheme to light SaaS palette (indigo accent, flat cards, no glow effects)"
```

---

## Task 2: StepIndicator component + wizard state (steps 1–2)

**Files:**
- Create: `frontend/src/components/StepIndicator.jsx`
- Modify: `frontend/src/index.css` (append new section)
- Modify: `frontend/src/App.jsx`

**Interfaces:**
- Produces: `StepIndicator({ currentStep, furthestStep, onStepClick })` — a presentational component with no internal state.
- Produces (in `App.jsx`): `currentStep` (number, 1–4), `furthestStep` (number, 1–4), and a `goToStep(step)` helper (`setCurrentStep(step)` + grows `furthestStep` to `max(furthestStep, step)`) that later tasks (3, 4) call.
- Consumes: nothing from other tasks.

This task adds the step progress bar and gates Step 1 (`UrlInput`) / Step 2 (`PriceInput`) rendering behind `currentStep`. `SurgicalStrike` and `ChainHuntResults` are intentionally left rendering exactly as they do today (unconditionally, once `scrapedData`/`chainStatus` allow) — that unconditional rendering is replaced in Task 4. This is expected and non-breaking: today's "Smart L1 Hunt" button still triggers the hunt directly in this task, unchanged.

- [ ] **Step 1: Create `StepIndicator.jsx`**

```jsx
const STEPS = [
  { id: 1, label: "Category" },
  { id: 2, label: "Price" },
  { id: 3, label: "Analysis" },
  { id: 4, label: "Results" },
];

export default function StepIndicator({ currentStep, furthestStep, onStepClick }) {
  return (
    <div className="step-indicator">
      {STEPS.map((step, idx) => {
        const isCompleted = step.id < currentStep;
        const isCurrent = step.id === currentStep;
        const isClickable = step.id <= furthestStep && !isCurrent;
        const state = isCurrent ? "current" : isCompleted ? "done" : "upcoming";

        return (
          <div className="step-indicator-item" key={step.id}>
            <button
              type="button"
              className="step-indicator-node"
              data-state={state}
              onClick={() => isClickable && onStepClick(step.id)}
              disabled={!isClickable}
            >
              {isCompleted ? "✓" : step.id}
            </button>
            <span className="step-indicator-label" data-state={state}>
              {step.label}
            </span>
            {idx < STEPS.length - 1 && (
              <span className="step-indicator-line" data-state={isCompleted ? "done" : "upcoming"} />
            )}
          </div>
        );
      })}
    </div>
  );
}
```

- [ ] **Step 2: Add StepIndicator CSS**

Append to `frontend/src/index.css` (after the `/* ── Header ── */` section):

```css
/* ── Step Indicator ─────────────────────────────────────────────────────────── */
.step-indicator {
  display: flex;
  align-items: center;
  margin-bottom: var(--space-10);
}

.step-indicator-item {
  display: flex;
  align-items: center;
  flex: 1;
}

.step-indicator-item:last-child {
  flex: 0;
}

.step-indicator-node {
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  border-radius: 50%;
  border: 1px solid var(--glass-border);
  background: var(--surface-base);
  color: var(--ink-subtle);
  font-size: 0.8125rem;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: not-allowed;
  transition: all var(--duration-md) var(--ease-out);
}

.step-indicator-node[data-state="current"] {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}

.step-indicator-node[data-state="done"] {
  background: var(--success-glow);
  border-color: var(--success);
  color: var(--success);
  cursor: pointer;
}

.step-indicator-node[data-state="done"]:hover {
  background: var(--success);
  color: #fff;
}

.step-indicator-label {
  margin-left: var(--space-2);
  margin-right: var(--space-3);
  font-size: 0.8125rem;
  font-weight: 600;
  color: var(--ink-subtle);
  white-space: nowrap;
}

.step-indicator-label[data-state="current"] {
  color: var(--ink);
}

.step-indicator-label[data-state="done"] {
  color: var(--success);
}

.step-indicator-line {
  flex: 1;
  height: 1px;
  background: var(--glass-border);
  margin-right: var(--space-3);
}

.step-indicator-line[data-state="done"] {
  background: var(--success);
}

@media (max-width: 640px) {
  .step-indicator-label {
    display: none;
  }
}
```

- [ ] **Step 3: Wire wizard state into `App.jsx`**

In `frontend/src/App.jsx`, add the import:

```jsx
import StepIndicator from "./components/StepIndicator.jsx";
```

Add new state right after the existing `chainPathIdx` state declaration:

```jsx
  const [chainPathIdx, setChainPathIdx] = useState(0);

  // Wizard step state
  const [currentStep, setCurrentStep] = useState(1);
  const [furthestStep, setFurthestStep] = useState(1);

  const goToStep = (step) => {
    setCurrentStep(step);
    setFurthestStep((f) => Math.max(f, step));
  };
```

- [ ] **Step 4: Reset/advance step state in `handleScrape`**

In `handleScrape`, find:

```jsx
    setScrapeStatus("loading");
    setScrapeError("");
    setScrapedData(null);
    // Reset all modes when re-scraping
    setChainStatus("idle");
    setChainResults(null);
    setStrikeStatus("idle");
    setStrikeResults(null);
```

Replace with:

```jsx
    setScrapeStatus("loading");
    setScrapeError("");
    setScrapedData(null);
    // Reset all modes when re-scraping
    setChainStatus("idle");
    setChainResults(null);
    setStrikeStatus("idle");
    setStrikeResults(null);
    setFurthestStep(1);
```

Then find the success branch:

```jsx
      const parsed = await res.json();
      setScrapedData(parsed);
      setScrapeStatus("done");
```

Replace with:

```jsx
      const parsed = await res.json();
      setScrapedData(parsed);
      setScrapeStatus("done");
      goToStep(2);
```

- [ ] **Step 5: Gate Step 1 / Step 2 rendering and render the indicator**

Find:

```jsx
  return (
    <div className="app">
      <Header />

      <UrlInput
        gemUrl={gemUrl}
        setGemUrl={setGemUrl}
        selectedLocation={selectedLocation}
        setSelectedLocation={setSelectedLocation}
        locations={locations}
        scrapeStatus={scrapeStatus}
        onScrape={handleScrape}
        scrapeError={scrapeError}
        scrapedData={scrapedData}
      />

      {scrapedData && (
        <PriceInput
```

Replace with:

```jsx
  return (
    <div className="app">
      <Header />

      <StepIndicator
        currentStep={currentStep}
        furthestStep={furthestStep}
        onStepClick={setCurrentStep}
      />

      {currentStep === 1 && (
        <UrlInput
          gemUrl={gemUrl}
          setGemUrl={setGemUrl}
          selectedLocation={selectedLocation}
          setSelectedLocation={setSelectedLocation}
          locations={locations}
          scrapeStatus={scrapeStatus}
          onScrape={handleScrape}
          scrapeError={scrapeError}
          scrapedData={scrapedData}
        />
      )}

      {currentStep === 2 && scrapedData && (
        <PriceInput
```

(The rest of the `<PriceInput ... />` prop list and its closing `)}` stay exactly as they are for this task — only the opening condition changes from `{scrapedData && (` to `{currentStep === 2 && scrapedData && (`.)

- [ ] **Step 6: Manual verification**

```
cd frontend && npm run dev
```

- Paste a GeM category URL, click Scrape. Confirm: after scraping completes, the step indicator's "Category" node shows a checkmark, "Price" node is highlighted indigo, and the `PriceInput` card appears (the old `UrlInput` card is gone).
- Click the "Category" step in the indicator. Confirm: `UrlInput` reappears, `PriceInput` is hidden.
- Click "Category" checkmark again to return, confirm `PriceInput` reappears without re-scraping.
- Enter a price and click "⚡ Smart L1 Hunt" (unchanged in this task) — confirm chain hunt still runs and results still appear below, exactly as before this task (this old behavior is intentionally not yet wizard-gated; that's Task 4).

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/StepIndicator.jsx frontend/src/index.css frontend/src/App.jsx
git commit -m "Add step indicator and wizard state, gate steps 1-2 behind it"
```

---

## Task 3: Step 2 CTA change + collapsed advanced options

**Files:**
- Modify: `frontend/src/components/PriceInput.jsx`
- Modify: `frontend/src/index.css` (append new section)

**Interfaces:**
- Consumes: none new.
- Produces: `PriceInput` now takes an `onContinue` prop (replacing `chainStatus` and `onChainHunt`) called when the user clicks the Step 2 CTA.

**Note on interim state:** after this task, clicking "Find my L1 path →" sets `currentStep` to 3 via `App.jsx`'s `goToStep(3)`, but no content renders for step 3 yet (that's Task 4) — the screen will show the step indicator with "Analysis" highlighted and a blank area below. This is expected and resolved in Task 4.

- [ ] **Step 1: Remove the `step-num` badge and simplify the card description**

In `frontend/src/components/PriceInput.jsx`, replace:

```jsx
      <div className="card-hdr">
        <div className="step-num">02</div>
        <div>
          <div className="card-title">Your Product Price</div>
          <div className="card-desc">
            Enter your selling price and launch Smart L1 Hunt to find golden filter paths
          </div>
        </div>
      </div>
```

with:

```jsx
      <div className="card-hdr">
        <div>
          <div className="card-title">Your Product Price</div>
          <div className="card-desc">
            Enter your price, then continue to choose an analysis.
          </div>
        </div>
      </div>
```

- [ ] **Step 2: Change the CTA to advance the wizard instead of running the hunt directly**

Replace the props destructuring at the top of the file:

```jsx
export default function PriceInput({
  sellerPrice,
  setSellerPrice,
  scrapedData,
  minCatPrice,
  priceNum,
  chainStatus,
  onChainHunt,
  mandatoryFilters,
  setMandatoryFilters,
  isFilterDropdownOpen,
  setIsFilterDropdownOpen,
  hoveredFilterKey,
  setHoveredFilterKey
}) {
```

with:

```jsx
export default function PriceInput({
  sellerPrice,
  setSellerPrice,
  scrapedData,
  minCatPrice,
  priceNum,
  onContinue,
  mandatoryFilters,
  setMandatoryFilters,
  isFilterDropdownOpen,
  setIsFilterDropdownOpen,
  hoveredFilterKey,
  setHoveredFilterKey
}) {
```

Then replace the CTA button block:

```jsx
        {priceNum > 0 && (
          <div className="flex-gap-12-ml-auto">
            <button
              className="chain-hunt-trigger"
              onClick={onChainHunt}
              disabled={chainStatus === "loading"}
            >
              {chainStatus === "loading" ? (
                <>
                  <span className="spin" /> Hunting...
                </>
              ) : (
                "⚡ Smart L1 Hunt"
              )}
            </button>
          </div>
        )}
```

with:

```jsx
        {priceNum > 0 && (
          <div className="flex-gap-12-ml-auto">
            <button className="chain-hunt-trigger" onClick={onContinue}>
              Find my L1 path →
            </button>
          </div>
        )}
```

- [ ] **Step 3: Wrap the mandatory filters section in a collapsed-by-default disclosure**

Replace:

```jsx
      {/* Mandatory Filters Section */}
      <div className="mandatory-filters-section mandatory-section">
        <div className="mandatory-title">
          Mandatory Spec Requirements (Optional)
        </div>
        <div className="mandatory-desc">
          Select any specific features the buyer absolutely requires. The deep search will start from these filters and find the remaining golden filters needed for L1.
        </div>
```

with:

```jsx
      {/* Mandatory Filters Section */}
      <details className="mandatory-filters-section mandatory-section">
        <summary className="mandatory-title">
          Advanced: required specs
        </summary>
        <div className="mandatory-desc">
          Select any specific features the buyer absolutely requires. The deep search will start from these filters and find the remaining golden filters needed for L1.
        </div>
```

And replace the section's closing tag — find the last `</div>` that closes the section (immediately after the closing `</div>` of `.dropdown-wrap`, i.e. the outermost closing tag of this JSX block, currently rendered as plain `</div>` at the very end of the component's returned JSX before the final `</div>` of the card) — the current file ends with:

```jsx
        </div>
      </div>
    </div>
  );
}
```

Replace with:

```jsx
        </div>
      </details>
    </div>
  );
}
```

- [ ] **Step 4: Add disclosure-arrow CSS**

Append to `frontend/src/index.css` (right after the `.mandatory-desc` rule, inside the `/* ── Custom Layout & Component Helpers ── */` section):

```css
.mandatory-filters-section > summary.mandatory-title {
  cursor: pointer;
  list-style: none;
  display: flex;
  align-items: center;
}

.mandatory-filters-section > summary.mandatory-title::-webkit-details-marker {
  display: none;
}

.mandatory-filters-section > summary.mandatory-title::before {
  content: '▸';
  display: inline-block;
  margin-right: var(--space-2);
  color: var(--ink-subtle);
  transition: transform var(--duration-sm) var(--ease-out);
}

.mandatory-filters-section[open] > summary.mandatory-title::before {
  transform: rotate(90deg);
}
```

- [ ] **Step 5: Update the `App.jsx` call site**

In `frontend/src/App.jsx`, find the `<PriceInput ... />` call (from Task 2, Step 5) and replace its prop list:

```jsx
        <PriceInput
          sellerPrice={sellerPrice}
          setSellerPrice={setSellerPrice}
          scrapedData={scrapedData}
          minCatPrice={minCatPrice}
          priceNum={priceNum}
          chainStatus={chainStatus}
          onChainHunt={handleChainHunt}
          mandatoryFilters={mandatoryFilters}
          setMandatoryFilters={setMandatoryFilters}
          isFilterDropdownOpen={isFilterDropdownOpen}
          setIsFilterDropdownOpen={setIsFilterDropdownOpen}
          hoveredFilterKey={hoveredFilterKey}
          setHoveredFilterKey={setHoveredFilterKey}
        />
```

with:

```jsx
        <PriceInput
          sellerPrice={sellerPrice}
          setSellerPrice={setSellerPrice}
          scrapedData={scrapedData}
          minCatPrice={minCatPrice}
          priceNum={priceNum}
          onContinue={() => goToStep(3)}
          mandatoryFilters={mandatoryFilters}
          setMandatoryFilters={setMandatoryFilters}
          isFilterDropdownOpen={isFilterDropdownOpen}
          setIsFilterDropdownOpen={setIsFilterDropdownOpen}
          hoveredFilterKey={hoveredFilterKey}
          setHoveredFilterKey={setHoveredFilterKey}
        />
```

- [ ] **Step 6: Manual verification**

```
cd frontend && npm run dev
```

- Scrape a category, reach Step 2. Confirm the "Advanced: required specs" row is collapsed by default; clicking it expands the mandatory-filter picker (chevron rotates), clicking again collapses it.
- Enter a price. Confirm the button reads "Find my L1 path →" (not "⚡ Smart L1 Hunt").
- Click it. Confirm the step indicator's "Analysis" node becomes current — and confirm (as documented above) that no content renders below yet. This is expected; do not treat it as a bug.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/PriceInput.jsx frontend/src/index.css frontend/src/App.jsx
git commit -m "Change Step 2 CTA to advance wizard; collapse advanced options by default"
```

---

## Task 4: ToolChoice (Step 3) + Step 4 results wiring

**Files:**
- Create: `frontend/src/components/ToolChoice.jsx`
- Modify: `frontend/src/index.css` (append new section)
- Modify: `frontend/src/components/ChainHuntResults.jsx`
- Modify: `frontend/src/App.jsx`

**Interfaces:**
- Consumes: `goToStep` from Task 2; `onContinue` wiring from Task 3.
- Produces: `ToolChoice({ onChooseChainHunt, chainStatus, strikeUrl, setStrikeUrl, strikeStatus, setStrikeStatus, strikeResults, strikeError, onSurgicalStrike, priceNum })`. Produces `activeTool` state (`null | "chainHunt" | "strike"`) and `handleStartOver` in `App.jsx`, consumed by no other task (this is the last piece of wizard plumbing).
- `ChainHuntResults` no longer takes a `setChainStatus` prop (removed in this task, since its only use — an internal "Back" button — is replaced by a shared Step 4 toolbar in `App.jsx`).

This task completes the wizard: after it, the full flow (URL → scrape → price → choose analysis → results) works end-to-end, including "Back" and "Start over".

- [ ] **Step 1: Create `ToolChoice.jsx`**

```jsx
import { useState } from "react";
import SurgicalStrike from "./SurgicalStrike.jsx";

export default function ToolChoice({
  onChooseChainHunt,
  chainStatus,
  strikeUrl,
  setStrikeUrl,
  strikeStatus,
  setStrikeStatus,
  strikeResults,
  strikeError,
  onSurgicalStrike,
  priceNum,
}) {
  const [strikeExpanded, setStrikeExpanded] = useState(false);

  return (
    <div className="card fade-in">
      <div className="card-hdr">
        <div>
          <div className="card-title">Choose an analysis</div>
          <div className="card-desc">
            Pick what you want to find out about this category
          </div>
        </div>
      </div>

      <button
        type="button"
        className="tool-choice-card tool-choice-primary"
        onClick={onChooseChainHunt}
        disabled={chainStatus === "loading"}
      >
        <div className="tool-choice-icon">⚡</div>
        <div className="tool-choice-body">
          <div className="tool-choice-title">Sequential Chain Hunt</div>
          <div className="tool-choice-desc">
            Find filter combinations that make your product the cheapest (L1) in this category.
          </div>
        </div>
        <div className="tool-choice-arrow">→</div>
      </button>

      {!strikeExpanded ? (
        <button
          type="button"
          className="tool-choice-card tool-choice-secondary"
          onClick={() => setStrikeExpanded(true)}
        >
          <div className="tool-choice-icon">🎯</div>
          <div className="tool-choice-body">
            <div className="tool-choice-title">Analyze a specific competitor</div>
            <div className="tool-choice-desc">
              Paste a competitor's product URL to find filters that exclude them.
            </div>
          </div>
          <div className="tool-choice-arrow">→</div>
        </button>
      ) : (
        <SurgicalStrike
          strikeUrl={strikeUrl}
          setStrikeUrl={setStrikeUrl}
          strikeStatus={strikeStatus}
          setStrikeStatus={setStrikeStatus}
          strikeResults={strikeResults}
          strikeError={strikeError}
          onSurgicalStrike={onSurgicalStrike}
          priceNum={priceNum}
        />
      )}
    </div>
  );
}
```

- [ ] **Step 2: Add ToolChoice CSS**

Append to `frontend/src/index.css`:

```css
/* ── Tool Choice (Step 3) ───────────────────────────────────────────────────── */
.tool-choice-card {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  width: 100%;
  text-align: left;
  background: var(--surface-base);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius);
  padding: var(--space-5);
  cursor: pointer;
  transition: all var(--duration-md) var(--ease-out);
  font-family: var(--font-body);
}

.tool-choice-card + .tool-choice-card,
.tool-choice-card + div {
  margin-top: var(--space-4);
}

.tool-choice-card:hover:not(:disabled) {
  border-color: var(--primary);
  box-shadow: var(--shadow-md);
}

.tool-choice-card:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.tool-choice-primary {
  border-color: var(--primary);
  background: var(--primary-glow);
}

.tool-choice-icon {
  font-size: 1.5rem;
  flex-shrink: 0;
  width: 48px;
  height: 48px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--surface-1);
  border-radius: var(--radius);
}

.tool-choice-body {
  flex: 1;
}

.tool-choice-title {
  font-size: 0.9375rem;
  font-weight: 700;
  color: var(--ink);
}

.tool-choice-desc {
  font-size: 0.8125rem;
  color: var(--ink-subtle);
  margin-top: 2px;
  line-height: 1.5;
}

.tool-choice-arrow {
  font-size: 1.125rem;
  color: var(--ink-ghost);
  flex-shrink: 0;
}

.tool-choice-secondary {
  padding: var(--space-4) var(--space-5);
}

.tool-choice-secondary .tool-choice-icon {
  width: 40px;
  height: 40px;
  font-size: 1.25rem;
}

/* ── Step 4 toolbar (shared by both result types) ──────────────────────────── */
.step4-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--space-4);
}
```

- [ ] **Step 3: Remove `ChainHuntResults`'s internal Back button and `setChainStatus` prop**

In `frontend/src/components/ChainHuntResults.jsx`, replace the props destructuring:

```jsx
export default function ChainHuntResults({
  chainStatus,
  setChainStatus,
  chainResults,
  chainError,
  onChainHunt,
  priceNum,
  chainPathIdx,
  setChainPathIdx,
  scrapedData,
  onFetchCompetitorSpecs
}) {
```

with:

```jsx
export default function ChainHuntResults({
  chainStatus,
  chainResults,
  chainError,
  onChainHunt,
  priceNum,
  chainPathIdx,
  setChainPathIdx,
  scrapedData,
  onFetchCompetitorSpecs
}) {
```

Replace the error-state block:

```jsx
        {chainStatus === "error" && (
          <div className="err-box margin-top-16">
            {chainError}
            <div className="flex-row-gap-16">
              <button className="btn btn-primary flex-1" onClick={onChainHunt}>
                Retry
              </button>
              <button className="btn flex-1" onClick={() => setChainStatus("idle")}>
                ← Back
              </button>
            </div>
          </div>
        )}
```

with:

```jsx
        {chainStatus === "error" && (
          <div className="err-box margin-top-16">
            {chainError}
            <div className="flex-row-gap-16">
              <button className="btn btn-primary flex-1" onClick={onChainHunt}>
                Retry
              </button>
            </div>
          </div>
        )}
```

Replace the "done" header block:

```jsx
        {chainStatus === "done" && chainResults && (
          <>
            <div className="flex-space-between-align-center margin-bottom-16">
              <button
                onClick={() => setChainStatus("idle")}
                className="btn-back"
              >
                <span>←</span> Back
              </button>
              <div className="text-xs-subtle">
                ⚡ Sequential Chain Elimination
              </div>
            </div>
```

with:

```jsx
        {chainStatus === "done" && chainResults && (
          <>
            <div className="text-xs-subtle margin-bottom-16">
              ⚡ Sequential Chain Elimination
            </div>
```

- [ ] **Step 4: Wire `activeTool`, Step 3/4 rendering, and Start Over into `App.jsx`**

Add `activeTool` state next to the other wizard state (from Task 2, Step 3):

```jsx
  const [currentStep, setCurrentStep] = useState(1);
  const [furthestStep, setFurthestStep] = useState(1);
  const [activeTool, setActiveTool] = useState(null); // null | "chainHunt" | "strike"

  const goToStep = (step) => {
    setCurrentStep(step);
    setFurthestStep((f) => Math.max(f, step));
  };

  const handleStartOver = () => {
    setGemUrl("");
    setSellerPrice("");
    setScrapedData(null);
    setScrapeStatus("idle");
    setScrapeError("");
    setChainStatus("idle");
    setChainResults(null);
    setChainError("");
    setChainPathIdx(0);
    setStrikeUrl("");
    setStrikeStatus("idle");
    setStrikeResults(null);
    setStrikeError("");
    setMandatoryFilters([]);
    setActiveTool(null);
    setCurrentStep(1);
    setFurthestStep(1);
  };
```

In `handleChainHunt`, find the top of the function:

```jsx
  const handleChainHunt = async () => {
    if (!gemUrl.trim() || !priceNum) return;
    setChainStatus("loading");
    setChainResults(null);
    setChainError("");
    setChainPathIdx(0);
```

Replace with:

```jsx
  const handleChainHunt = async () => {
    if (!gemUrl.trim() || !priceNum) return;
    setActiveTool("chainHunt");
    goToStep(4);
    setChainStatus("loading");
    setChainResults(null);
    setChainError("");
    setChainPathIdx(0);
```

In `handleSurgicalStrike`, find the top of the function:

```jsx
  const handleSurgicalStrike = async () => {
    if (!strikeUrl.trim() || !gemUrl.trim() || !priceNum) return;
    setStrikeStatus("loading");
    setStrikeResults(null);
    setStrikeError("");
```

Replace with:

```jsx
  const handleSurgicalStrike = async () => {
    if (!strikeUrl.trim() || !gemUrl.trim() || !priceNum) return;
    setActiveTool("strike");
    goToStep(4);
    setStrikeStatus("loading");
    setStrikeResults(null);
    setStrikeError("");
```

Now replace the old unconditional `SurgicalStrike` and `ChainHuntResults` render blocks. Find:

```jsx
      {scrapedData && priceNum > 0 && (
        <SurgicalStrike
          strikeUrl={strikeUrl}
          setStrikeUrl={setStrikeUrl}
          strikeStatus={strikeStatus}
          setStrikeStatus={setStrikeStatus}
          strikeResults={strikeResults}
          strikeError={strikeError}
          onSurgicalStrike={handleSurgicalStrike}
          priceNum={priceNum}
        />
      )}

      {chainStatus !== "idle" && (
        <ChainHuntResults
          chainStatus={chainStatus}
          setChainStatus={setChainStatus}
          chainResults={chainResults}
          chainError={chainError}
          onChainHunt={handleChainHunt}
          priceNum={priceNum}
          chainPathIdx={chainPathIdx}
          setChainPathIdx={setChainPathIdx}
          scrapedData={scrapedData}
          onFetchCompetitorSpecs={handleFetchCompetitorSpecs}
        />
      )}
```

with:

```jsx
      {currentStep === 3 && scrapedData && priceNum > 0 && (
        <ToolChoice
          onChooseChainHunt={handleChainHunt}
          chainStatus={chainStatus}
          strikeUrl={strikeUrl}
          setStrikeUrl={setStrikeUrl}
          strikeStatus={strikeStatus}
          setStrikeStatus={setStrikeStatus}
          strikeResults={strikeResults}
          strikeError={strikeError}
          onSurgicalStrike={handleSurgicalStrike}
          priceNum={priceNum}
        />
      )}

      {currentStep === 4 && (
        <>
          <div className="step4-toolbar">
            <button className="btn-back" onClick={() => setCurrentStep(3)}>
              <span>←</span> Back
            </button>
            <button className="btn" onClick={handleStartOver}>
              Start over
            </button>
          </div>

          {activeTool === "chainHunt" && (
            <ChainHuntResults
              chainStatus={chainStatus}
              chainResults={chainResults}
              chainError={chainError}
              onChainHunt={handleChainHunt}
              priceNum={priceNum}
              chainPathIdx={chainPathIdx}
              setChainPathIdx={setChainPathIdx}
              scrapedData={scrapedData}
              onFetchCompetitorSpecs={handleFetchCompetitorSpecs}
            />
          )}

          {activeTool === "strike" && (
            <SurgicalStrike
              strikeUrl={strikeUrl}
              setStrikeUrl={setStrikeUrl}
              strikeStatus={strikeStatus}
              setStrikeStatus={setStrikeStatus}
              strikeResults={strikeResults}
              strikeError={strikeError}
              onSurgicalStrike={handleSurgicalStrike}
              priceNum={priceNum}
            />
          )}
        </>
      )}
```

Add the `ToolChoice` import at the top of the file, next to the other component imports:

```jsx
import ToolChoice from "./components/ToolChoice.jsx";
```

- [ ] **Step 5: Manual verification**

```
cd frontend && npm run dev
```

- Full happy path: scrape → enter price → "Find my L1 path →" → Step 3 shows the two option cards → click "Sequential Chain Hunt" → step indicator jumps to "Results" (current), a loading state appears, then results render with the shared toolbar ("← Back" / "Start over") above them.
- Click "← Back" — confirm Step 3 (`ToolChoice`) reappears.
- Click "Analyze a specific competitor" — confirm it expands to the `SurgicalStrike` URL input inline, in Step 3.
- Submit a competitor URL — confirm it advances to Step 4 and renders `SurgicalStrike`'s results (not `ChainHuntResults`).
- Click "Start over" — confirm the entire app resets to Step 1 with all fields cleared.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/ToolChoice.jsx frontend/src/components/ChainHuntResults.jsx frontend/src/index.css frontend/src/App.jsx
git commit -m "Wire Step 3 tool choice and Step 4 results; add Back/Start over"
```

---

## Task 5: Simplify Chain Hunt results (headline + collapsible detail)

**Files:**
- Modify: `frontend/src/components/ChainHuntResults.jsx`
- Modify: `frontend/src/index.css` (append new section)

**Interfaces:**
- Consumes: same props as produced by Task 4 (no signature change in this task).

This task replaces the always-visible stat grid, stuck banner, and timeline with: a one-line plain-language headline, an always-visible chip row of the selected path's active filters, path tabs (only when there's more than one path), and a collapsed-by-default "View elimination steps" disclosure containing everything that used to be always-visible (stat grid, stuck banner, full timeline, victory/partial card, competitor insights). No data is removed from what can be displayed.

- [ ] **Step 1: Replace the entire "done" render block**

In `frontend/src/components/ChainHuntResults.jsx`, replace everything from the `{chainStatus === "done" && chainResults && (` line through its matching closing `)}` (this is the large block that currently contains the summary stats, stuck banner, path tabs, and timeline — everything between the header you already simplified in Task 4 and the closing `</>` / `)}` of the component's `return`) with:

```jsx
        {chainStatus === "done" && chainResults && (
          <>
            <div className="text-xs-subtle margin-bottom-16">
              ⚡ Sequential Chain Elimination
            </div>

            {(() => {
              const hasPaths = !!(chainResults.winningPaths && chainResults.winningPaths.length > 0);
              const isWin = chainResults.status === "WIN";
              const selectedPath = hasPaths
                ? (chainResults.winningPaths[chainPathIdx] || chainResults.winningPaths[0])
                : null;

              const headlineTone = isWin ? "success" : hasPaths ? "amber" : "danger";
              const headlineIcon = isWin ? "✓" : hasPaths ? "⚠" : "✗";
              const headlineText = isWin
                ? "You can be L1 for this category."
                : hasPaths
                ? `Best floor reachable: ₹${(chainResults.bestAchievablePrice ?? 0).toLocaleString()} — above your price of ₹${priceNum.toLocaleString()}.`
                : `No path found — all golden filters exhausted at ₹${priceNum.toLocaleString()}.`;

              return (
                <>
                  <div className={`chain-headline chain-headline-${headlineTone}`}>
                    <span className="chain-headline-icon">{headlineIcon}</span>
                    <span>{headlineText}</span>
                  </div>

                  {selectedPath && (
                    <div className="chain-active-filters margin-top-12">
                      {Object.entries(selectedPath.activeFilters || {}).map(([key, val]) => {
                        const gf = scrapedData?.filters?.find(f => f.filterKey === key);
                        return (
                          <div key={key} className="chain-filter-chip">
                            {gf?.filterName || key}: <strong>{val}</strong>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {chainResults.winningPaths && chainResults.winningPaths.length > 1 && (
                    <div className="chain-path-tabs margin-top-12">
                      {chainResults.winningPaths.map((path, idx) => (
                        <button
                          key={idx}
                          className={`chain-path-tab ${chainPathIdx === idx ? "chain-path-tab-active" : ""}`}
                          onClick={() => setChainPathIdx(idx)}
                        >
                          Path {idx + 1}
                          <span className="chain-path-badge">
                            {path.iterations?.length ?? 0} step{(path.iterations?.length ?? 0) !== 1 ? "s" : ""}
                          </span>
                          {path.isUntapped && <span className="color-amber text-xs">★</span>}
                        </button>
                      ))}
                    </div>
                  )}

                  {hasPaths && (
                    <details className="chain-detail-toggle margin-top-16">
                      <summary className="chain-detail-summary">View elimination steps</summary>

                      <div className="chain-summary margin-top-16">
                        <div className="chain-stat chain-stat-win">
                          <div className="chain-stat-val">{chainResults.winningPaths?.length ?? 0}</div>
                          <div className="chain-stat-lbl">Paths Found</div>
                        </div>
                        <div className="chain-stat chain-stat-api">
                          <div className="chain-stat-val">{chainResults.totalApiCalls ?? 0}</div>
                          <div className="chain-stat-lbl">API Calls</div>
                        </div>
                        <div className="chain-stat">
                          <div className="chain-stat-val">{chainResults.goldenFilterCount ?? 0}</div>
                          <div className="chain-stat-lbl">Golden Filters</div>
                        </div>
                        <div className="chain-stat">
                          <div className={chainResults.status === "WIN" ? "chain-stat-val color-success" : "chain-stat-val color-amber"}>
                            {chainResults.status === "WIN" ? "✓ WIN" : "⚠ PARTIAL"}
                          </div>
                          <div className="chain-stat-lbl">Status</div>
                        </div>
                      </div>

                      {!isWin && (
                        <div className="stuck-banner">
                          <div className="stuck-banner-header">
                            <div className="stuck-banner-icon">🚫</div>
                            <div>
                              <div className="stuck-banner-title">
                                No Path to L1 at ₹{priceNum.toLocaleString()}
                              </div>
                              <div className="stuck-banner-desc">
                                All golden filters exhausted — no combination can make your product the cheapest.
                              </div>
                            </div>
                          </div>

                          <div className="stuck-stats">
                            <div className="stuck-stat">
                              <div className="stuck-stat-label">Your Price</div>
                              <div className="stuck-stat-value">₹{priceNum.toLocaleString()}</div>
                            </div>
                            <div className="stuck-stat">
                              <div className="stuck-stat-label">Best Achievable Floor</div>
                              <div className="stuck-stat-value color-amber">
                                ₹{(chainResults.bestAchievablePrice ?? 0).toLocaleString()}
                              </div>
                            </div>
                            <div className="stuck-stat">
                              <div className="stuck-stat-label">Gap (Unreachable)</div>
                              <div className="stuck-stat-value color-danger">
                                ₹{(priceNum - (chainResults.bestAchievablePrice ?? 0)).toLocaleString()}
                              </div>
                            </div>
                          </div>
                        </div>
                      )}

                      <div className="chain-timeline">
                        {(selectedPath?.iterations || []).map((step, idx) => (
                          <div key={idx} className="chain-step">
                            <div className="chain-node chain-node-blocker">{idx + 1}</div>
                            <div className="chain-blocker-card">
                              <div className="chain-blocker-header">
                                <div className="chain-blocker-tag">⛔ Competitors at Floor Price</div>
                                <div className="chain-blocker-price">₹{step.prevMinPrice?.toLocaleString()}</div>
                              </div>
                              <div className="chain-blocker-name">
                                Current market minimum price
                              </div>
                              <div className="chain-filter-action">
                                <div className="chain-filter-icon">🎯</div>
                                <div className="chain-filter-text">
                                  Apply <strong>"{step.filterApplied?.filterName}"</strong> = <strong>"{step.filterApplied?.value}"</strong>
                                </div>
                              </div>
                              {step.result === "LATERAL" ? (
                                <div className="chain-new-l1-lateral">
                                  → Pool narrowed to <strong>{step.newTotal}</strong> products
                                  <span className="chain-badge">LATERAL</span>
                                </div>
                              ) : step.newMinPrice !== null && step.newMinPrice !== undefined && (
                                <div className="chain-new-l1">
                                  → Price floor raised to: <strong>₹{step.newMinPrice?.toLocaleString()}</strong>
                                  <span className="chain-badge-text">
                                    {step.newTotal} products remain
                                  </span>
                                </div>
                              )}
                              {step.result === "UNTAPPED" && (
                                <div className="chain-new-l1 color-amber">
                                  → Niche is now <strong>untapped</strong> — zero competitors!
                                </div>
                              )}
                            </div>
                          </div>
                        ))}

                        {selectedPath && (
                          <div className="chain-step chain-step-final">
                            <div className={`chain-node ${selectedPath.isUntapped ? "chain-node-untapped" : selectedPath.status === "PARTIAL" ? "chain-node-partial" : "chain-node-victory"}`}>
                              {selectedPath.status === "PARTIAL" ? "⚠" : "✓"}
                            </div>
                            <div className="chain-victory-card" data-status={selectedPath.status === "PARTIAL" ? "PARTIAL" : "WIN"}>
                              <div className="chain-victory-header">
                                <div className="chain-victory-tag">
                                  {selectedPath.isUntapped
                                    ? "🏆 Untapped Niche"
                                    : selectedPath.status === "PARTIAL"
                                        ? "⚠ Stuck - Cannot Reach Target"
                                        : "🏆 You Are L1!"}
                                </div>
                                <div className="chain-victory-price">
                                  {selectedPath.isUntapped
                                    ? "No Competitors"
                                    : `Max Price Reached: ₹${selectedPath.nicheMinPrice?.toLocaleString() ?? "?"}`}
                                </div>
                              </div>
                              <div className="chain-victory-detail">
                                {selectedPath.status === "PARTIAL" ? (
                                  <>
                                    After <strong>{(selectedPath.iterations || []).length} elimination{(selectedPath.iterations || []).length !== 1 ? "s" : ""}</strong>,
                                    the highest price floor reachable is <strong>₹{selectedPath.nicheMinPrice?.toLocaleString() ?? "?"}</strong>.
                                    No further filters can raise the price above your target of <strong>₹{priceNum.toLocaleString()}</strong>.
                                  </>
                                ) : (
                                  <>
                                    After <strong>{(selectedPath.iterations || []).length} elimination{(selectedPath.iterations || []).length !== 1 ? "s" : ""}</strong>,
                                    your product at <strong>₹{priceNum.toLocaleString()}</strong> is now the cheapest.
                                    {!selectedPath.isUntapped && selectedPath.nicheMinPrice && (
                                      <> Price gap: <strong>₹{(selectedPath.nicheMinPrice - priceNum).toLocaleString()}</strong></>
                                    )}
                                    {selectedPath.totalProducts > 0 && (
                                      <> · <strong>{selectedPath.totalProducts}</strong> products in niche</>
                                    )}
                                  </>
                                )}
                              </div>

                              {selectedPath.competitorInsights && (
                                <div className="competitor-insights-container">
                                  <div className="competitor-insights-header">
                                    <span className="competitor-insights-icon">🕵️</span>
                                    <span className="competitor-insights-title">Competitor Insights</span>
                                  </div>
                                  <div className="competitor-insights-msg">
                                    {selectedPath.competitorInsights.message}
                                  </div>

                                  {(selectedPath.competitorInsights.l2 || selectedPath.competitorInsights.l3) && (
                                    <div className="competitor-insights-grid">
                                      {selectedPath.competitorInsights.l2 && (
                                        <div
                                          className="competitor-insights-card"
                                          onClick={() => onFetchCompetitorSpecs(selectedPath.competitorInsights.l2, "L2")}
                                        >
                                          <div className="competitor-insights-card-header">
                                            <span>L2 Product</span>
                                            <span className="competitor-insights-card-hint">Click to view specs</span>
                                          </div>
                                          <div className="competitor-insights-card-title" title={selectedPath.competitorInsights.l2.name}>
                                            {selectedPath.competitorInsights.l2.name}
                                          </div>
                                          <div className="competitor-insights-card-footer">
                                            <span className="competitor-insights-card-brand">
                                              {selectedPath.competitorInsights.l2.brand || "Unknown Brand"}
                                            </span>
                                            <span className="competitor-insights-card-price">
                                              ₹{selectedPath.competitorInsights.l2.price.toLocaleString()}
                                            </span>
                                          </div>
                                        </div>
                                      )}
                                      {selectedPath.competitorInsights.l3 && (
                                        <div
                                          className="competitor-insights-card"
                                          onClick={() => onFetchCompetitorSpecs(selectedPath.competitorInsights.l3, "L3")}
                                        >
                                          <div className="competitor-insights-card-header">
                                            <span>L3 Product</span>
                                            <span className="competitor-insights-card-hint">Click to view specs</span>
                                          </div>
                                          <div className="competitor-insights-card-title" title={selectedPath.competitorInsights.l3.name}>
                                            {selectedPath.competitorInsights.l3.name}
                                          </div>
                                          <div className="competitor-insights-card-footer">
                                            <span className="competitor-insights-card-brand">
                                              {selectedPath.competitorInsights.l3.brand || "Unknown Brand"}
                                            </span>
                                            <span className="competitor-insights-card-price">
                                              ₹{selectedPath.competitorInsights.l3.price.toLocaleString()}
                                            </span>
                                          </div>
                                        </div>
                                      )}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </details>
                  )}
                </>
              );
            })()}

            <button className="chain-hunt-trigger margin-top-24" onClick={onChainHunt}>
              🔄 Re-run Chain Hunt
            </button>
          </>
        )}
```

- [ ] **Step 2: Add headline and detail-disclosure CSS**

Append to `frontend/src/index.css`:

```css
/* ── Result Headline (simplified default view) ─────────────────────────────── */
.chain-headline {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-radius: var(--radius);
  font-size: 0.9375rem;
  font-weight: 600;
  line-height: 1.5;
}

.chain-headline-icon {
  font-size: 1.125rem;
  flex-shrink: 0;
}

.chain-headline-success {
  background: var(--success-glow);
  color: var(--success);
}

.chain-headline-amber {
  background: var(--amber-glow);
  color: var(--amber);
}

.chain-headline-danger {
  background: var(--danger-glow);
  color: var(--danger);
}

.chain-detail-toggle {
  margin-top: var(--space-4);
}

.chain-detail-summary {
  cursor: pointer;
  list-style: none;
  font-size: 0.8125rem;
  font-weight: 600;
  color: var(--primary);
}

.chain-detail-summary::-webkit-details-marker {
  display: none;
}

.chain-detail-summary::after {
  content: ' →';
}

.chain-detail-toggle[open] .chain-detail-summary::after {
  content: ' ↓';
}
```

- [ ] **Step 3: Manual verification**

```
cd frontend && npm run dev
```

Run the Chain Hunt against three scenarios and confirm each renders the right headline:
- A category/price combo where you can be L1 → green "✓ You can be L1 for this category." headline, chip row visible, "View elimination steps" expands to show the full timeline/stats/victory card exactly as before.
- A category/price combo that's PARTIAL (some paths returned but none reach WIN) → amber "⚠ Best floor reachable: ₹X..." headline.
- A category/price combo with truly zero paths → red "✗ No path found..." headline, no chip row, no tabs, no "View elimination steps" link (since there's nothing to expand).
- With more than one winning path, confirm the path tabs appear and switching tabs updates both the chip row and (once expanded) the timeline.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/ChainHuntResults.jsx frontend/src/index.css
git commit -m "Simplify Chain Hunt results: plain-language headline, collapsible detail"
```

---

## Task 6: End-to-end manual verification pass

**Files:** none (verification only).

- [ ] **Step 1: Invoke the `run` skill (or run manually) and drive the full flow**

Start the frontend dev server (and backend, if not already running per the earlier bugfix session) and, in a browser, walk through:
1. Fresh load → Step 1 only is visible, indicator shows step 1 current, steps 2–4 dimmed and not clickable.
2. Paste a GeM category URL → Scrape → auto-advances to Step 2.
3. Enter a price → expand "Advanced: required specs", add one, collapse it again → click "Find my L1 path →" → Step 3.
4. Click "Sequential Chain Hunt" → Step 4 shows loading then results with the correct headline for whatever the real result is.
5. Click "← Back" → Step 3 reappears with the same price/mandatory-filter state intact (not reset).
6. From Step 3, expand "Analyze a specific competitor", paste a competitor product URL, submit → Step 4 shows Surgical Strike results instead.
7. Click "Start over" → back to a fully blank Step 1.
8. Click each completed step in the indicator at various points to confirm back-navigation never crashes or shows stale data.

- [ ] **Step 2: Responsive check**

Resize the browser to a narrow width (~375px) and confirm the layout doesn't break (step indicator labels hide per the `@media (max-width: 640px)` rule from Task 2; cards remain readable; no horizontal scroll). This app is desktop-first — only confirm nothing is obviously broken, don't build new mobile-specific layouts.

- [ ] **Step 3: Final check — no leftover dark-theme literals**

```
grep -noE "rgba\(255, 255, 255|rgba\(108, 92, 231|rgba\(0, 206, 201|rgba\(240, 191, 99|rgba\(239, 68, 68|rgba\(14, 13, 21|rgba\(10, 11, 15" frontend/src/index.css
```

Expected: no output.

- [ ] **Step 4: Report**

Summarize what was tested and any issues found. If everything passes, this plan is complete — no commit needed for this task (verification-only).
