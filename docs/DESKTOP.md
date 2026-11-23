# DaevAI desktop shell

## Boundary

Tauri packages the existing React dashboard in a native window. React remains the presentation layer; the Python
services remain responsible for market data, research, risk, paper trading, and execution. The desktop shell must not
be treated as a trading engine or a background market monitor.

The repository currently has only `dashboard/__init__.py`; the FastAPI dashboard API described in
[`FRONTEND.md`](FRONTEND.md) is not implemented yet. The web app defaults to mock data (`VITE_MOCK=true`). A packaged
desktop build therefore opens the sample-data dashboard until the API work is complete. There is no bundled Python
sidecar or service manager in this phase.

## Included in the Tauri foundation

- Existing `web/` React application loads from Vite in development and `web/dist` in production.
- Native Windows window with DaevAI app icon and installer targets (NSIS and MSI).
- System-tray menu to reopen or quit the app; a left click reopens it.
- Closing the main window hides it to the tray so a later background service can continue independently.
- Tauri notification plugin is registered, and `web/src/lib/desktop.ts` provides a permission-aware bridge for future
  signal, order, and risk events.
- Browser mode stays unchanged. Tauri mode selects `http://127.0.0.1:8000/api/v1` as the API base unless
  `VITE_API_BASE` overrides it.

Notifications are infrastructure only: no current API or WebSocket emits trading events to the UI. Do not describe
the app as monitoring signals while it is hidden until the backend service and event stream exist and are running.

## Development and packaging

Requirements: Node.js, Rust 1.90 or newer, Tauri CLI v2, and the [Tauri Windows prerequisites](https://v2.tauri.app/start/prerequisites/).

```powershell
cargo install tauri-cli --version "^2.0.0" --locked
cd web
npm install
npm run desktop:dev
npm run desktop:build
```

`desktop:build` creates the Windows bundles under the Tauri target directory. Windows native notifications should be
validated from an installed build; development notifications are not representative of the installed app identity.

## Next integration steps

1. Implement and stabilize the read-only FastAPI dashboard API, including health and WebSocket/SSE status events.
2. Add a backend lifecycle that starts and stops the local API safely; decide whether it is a packaged sidecar or an
   independently installed service before enabling auto-start.
3. Connect only verified signal, execution, and risk events to `sendDesktopNotification`.
4. Add local file dialogs for report export/import when those workflows exist.
5. Configure signing and update delivery after the installer and backend lifecycle are stable.
