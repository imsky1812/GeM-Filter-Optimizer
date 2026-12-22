# Reliable wins: design

**Why:** a seller acts on a reported win. A wrong one costs money, or tempts
them to claim specs their product doesn't have. Products are usually already
listed on GeM. Approved in conversation, 2026-12-23.

**Problems reproduced:** the engine recommends niches the product isn't in;
counts the seller's own listing as a rival; says WIN when no product page
could be read; says WIN after checking 24 listings of a much larger niche.

**Design**
- The seller pastes their product's GeM link (or picks its specs if it isn't
  listed). Only filter values the product has are searched, and its own
  listing is never a rival.
- Verdicts: `WIN` = every rival in the niche was priced from its page.
  `LIKELY` = the 24 cheapest were opened and at least 80% could be priced.
  Anything less goes under "not verified", never as a win.
- Confirmed wins first, then likely ones. A likely win doesn't hide a
  narrower confirmed one. Niches of up to 100 listings are read in full,
  within a page budget.
- "Re-check now" re-reads one niche, skipping the caches.
- The location dropdown is removed until GeM's filter can be made to work.
- When GeM starts refusing requests: pause once, then stop and say so.

**Approaches considered:** (1) warnings on the old results: cheap, but the
search still spends its budget on unusable niches; (2) filter results after
the search: same waste; (3) search only the product's own values: chosen, as
it is both correct and a far smaller search.

**Out of scope:** access limits on the server (needed before hosting), other
listings by the same seller (still counted as rivals).
