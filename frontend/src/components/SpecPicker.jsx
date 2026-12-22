import { useState } from "react";
import { X, CaretUp, CaretDown, CaretRight, Check } from "@phosphor-icons/react";

/** Chips of chosen filter values, and a dropdown to add one per filter. */
export default function SpecPicker({ filters, selected, setSelected, label }) {
  const [open, setOpen] = useState(false);
  const [openKey, setOpenKey] = useState(null);

  const choose = (filter, value) => {
    setSelected((prev) => [
      ...prev.filter((s) => s.filterKey !== filter.filterKey),
      { filterKey: filter.filterKey, filterName: filter.filterName, value, isGolden: true },
    ]);
    setOpen(false);
    setOpenKey(null);
  };

  return (
    <>
      {selected.length > 0 && (
        <div className="chips-container">
          {selected.map((s, idx) => (
            <div key={s.filterKey} className="chip-item" style={{ "--stagger-i": idx }}>
              <span className="chip-label">{s.filterName}:</span>
              <strong className="chip-value">{s.value}</strong>
              <button
                type="button"
                aria-label={`Remove ${s.filterName}`}
                onClick={() => setSelected((prev) => prev.filter((_, i) => i !== idx))}
                className="chip-close"
              >
                <X size={11} weight="bold" />
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="dropdown-wrap">
        <button type="button" className="btn dropdown-btn" onClick={() => setOpen(!open)} data-active={open}>
          {label}{" "}
          <span className="dropdown-caret">
            {open ? <CaretUp size={12} weight="bold" /> : <CaretDown size={12} weight="bold" />}
          </span>
        </button>

        {open && (
          <div className="dropdown-menu custom-scrollbar">
            {filters
              .filter((f) => f.isGolden && f.filterKey !== "mse_applicable" && f.values.length > 0)
              .map((filter) => {
                const expanded = openKey === filter.filterKey;
                return (
                  <div key={filter.filterKey} className="dropdown-item-wrapper">
                    <div
                      className="dropdown-item-header"
                      data-active={expanded}
                      onClick={() => setOpenKey(expanded ? null : filter.filterKey)}
                    >
                      <span className="dropdown-item-title">{filter.filterName}</span>
                      <span className="dropdown-chevron-icon" data-active={expanded}>
                        <CaretRight size={12} weight="bold" />
                      </span>
                    </div>
                    {expanded && (
                      <div className="dropdown-values-list custom-scrollbar">
                        {filter.values.map((val) => {
                          const isSelected = selected.some(
                            (s) => s.filterKey === filter.filterKey && s.value === val
                          );
                          return (
                            <div
                              key={val}
                              onClick={() => choose(filter, val)}
                              className="dropdown-value-item"
                              data-selected={isSelected}
                            >
                              <span>{val}</span>
                              {isSelected && <span className="selected-check"><Check size={13} weight="bold" /></span>}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
          </div>
        )}
      </div>
    </>
  );
}
