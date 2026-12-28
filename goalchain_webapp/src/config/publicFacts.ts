/**
 * Public product facts shown on the /dashboard welcome hero.
 *
 * Every value here is verified against its real data source by
 * `npm run check:dashboard-facts` (scripts/check-dashboard-facts.mjs):
 *   - GENESIS_PLAYERS_TOTAL == length of public/assets/data/players.json
 *     (the Genesis Squad source of truth, same file the /coleccion gallery renders)
 *   - SAGA_BOOKS_TOTAL      == THE_NEURAL_WARS_BOOKS.length (src/ui/booksData.ts)
 *   - SAGA_CHAPTERS_TOTAL   == sum of the per-book chapter counts in booksData.ts
 *
 * Never hand-edit these numbers without updating the underlying data source —
 * the gate fails the build otherwise. This module exists so the hero can show
 * real figures without pulling the heavy booksData/players.json payloads into
 * the main chunk.
 */
export const GENESIS_PLAYERS_TOTAL = 528;
export const SAGA_BOOKS_TOTAL = 2;
export const SAGA_CHAPTERS_TOTAL = 35;
