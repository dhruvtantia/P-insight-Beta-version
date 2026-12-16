# Landing page design (2026-12-15)

`/` is now a public landing page (it used to redirect to `/market`).

## Directions considered
1. **Centred hero + tool grid** (closest to Tickertape): simple, but says little about portfolios and the connect step is buried.
2. **Split hero: copy and sample health on the left, "Get your portfolio in" panel on the right** (chosen): the broker route is the first thing a visitor can act on, and the sample preview shows the product without needing an account.
3. **Stepper onboarding hero**: strong for first-time users, awkward for returning ones.

## Decisions
- Market strip sits above the hero, as on Tickertape. It shows **Unavailable** for every instrument: no feed is approved. `buildMarketStrip(snapshot)` in `src/lib/marketStrip.ts` renders real values the moment a `MarketSnapshot` is passed to `<MarketStrip snapshot={…}/>`. No sample numbers on purpose, so nobody mistakes them for quotes.
- Zerodha link and Google sign-in are disabled buttons labelled "Coming soon". Upload stays as the secondary route.
- Signed-in visitors are not redirected away from `/`; the header and panel show "Open dashboard". Login still goes to `/dashboard`. `/` joins the public paths in `src/lib/publicRoutes.ts`.
- Sample preview uses invented companies and the dashboard's own `computeRiskSnapshot`, weighted by cost. Labelled "invented data".
- Extra elements kept modest: how-it-works (3 steps) and trust notes (India data residency phrased as a requirement, read-only, not advice). No testimonials, pricing or stats.
- "Create account" goes to `/signup`, which is invite-only today; the panel says so.

## Open for the owner
- Wording of the data-residency claim (currently hedged: not yet certified).
- Whether the broker panel should name other brokers once they are chosen.
- Which feed backs the strip when one is approved (the personal local feed is not for a public page).
