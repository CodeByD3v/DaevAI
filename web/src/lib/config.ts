/** Public runtime settings. VITE_* values are visible in the browser, so they hold no secrets. */
const isDesktopRuntime = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
export const API_BASE: string = import.meta.env.VITE_API_BASE ?? (isDesktopRuntime ? "http://127.0.0.1:8000/api/v1" : "/api/v1");
export const MOCK: boolean = (import.meta.env.VITE_MOCK ?? "true") === "true";
