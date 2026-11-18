# DaevAI web (frontend)

React 19 + TypeScript + Vite + Tailwind 4. This is the **starter**: the app shell, the dark theme, the shared building
blocks, and two real pages (Overview and Market) running on sample data. The other pages are placeholders that say what
they will show and which API endpoints feed them. The full specification is `docs/FRONTEND.md`.

## Run it (Windows PowerShell)

Needs Node 20 or 22 LTS (`node -v`).

```
cd C:\Users\LENOVO\Documents\BigPicture\DaevAI\web
npm install
npm run dev
```

Open http://localhost:5173. It uses built-in sample data (`VITE_MOCK=true`), so no backend or database is needed.

Other commands:

```
npm run typecheck     # TypeScript, no output files
npm test              # unit tests (Vitest)
npm run build         # typecheck + production build into dist/
npm run preview       # serve the production build on :4173
```

## Switching to the real API later

When the `dashboard/` API exists, set `VITE_MOCK=false` in `web/.env`. The dev server proxies `/api` to
`http://127.0.0.1:8000` (see `vite.config.ts`), so the app keeps calling relative URLs and the same build works through
the SSH tunnel in production.

## Where things are

```
src/
  styles/index.css      THE THEME: colours, fonts, the .panel / .pill look. Change the design here.
  components/           Layout (sidebar + top bar), Panel, StatusBadge, Ring, Sparkline, CandleChart,
                        CommandPalette (Ctrl+K), Controls (UTC/IST, theme, Simple/Detailed), nav.ts (the 8 pages)
  pages/                Overview, Market, Settings (built); Planned.tsx (placeholder used by the rest)
  api/                  types.ts (response shapes), client.ts (fetch or sample data), hooks.ts (queries), mock.ts (sample data)
  lib/                  format.ts (numbers/time), status.ts (the shared status words + the "is everything OK" sentence),
                        config.ts
  store/prefs.ts        display preferences (time zone, theme, detail level), the only thing saved in the browser
  App.tsx, main.tsx     routes and start-up
```

## Rules the code follows (docs/FRONTEND.md §20)

- Plain words, text at least 14 px, tap targets at least 44 px.
- One status vocabulary (Fresh, Delayed, Cached, Loading, Unavailable, Off, Needs setup, Problem) from `lib/status.ts`;
  a status always shows a word and a shape, never colour alone.
- Missing data shows "—", never 0. Prices and money are strings from the API; format them with `lib/format.ts`.
- Read-only: nothing in the UI changes anything. The environment badge only displays.
- Nothing sensitive is stored in the browser.

## Adding a page

1. Add it to `NAV` in `src/components/nav.ts` (label, icon, title, one-line subtitle).
2. Add a route in `src/App.tsx`.
3. Add its endpoint types to `src/api/types.ts`, a sample response to `src/api/mock.ts`, and a hook to `src/api/hooks.ts`.
4. Build the page from `Panel`, `StatusBadge` and friends; give every panel loading, empty and error states.