/** Public runtime settings. VITE_* values are visible in the browser, so they hold no secrets. */
export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "/api/v1";
export const MOCK: boolean = (import.meta.env.VITE_MOCK ?? "true") === "true";