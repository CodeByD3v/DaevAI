import { create } from "zustand";
import type { Tz } from "@/lib/format";

/** Display preferences only. Nothing sensitive is ever stored in the browser. */
export type Theme = "dark" | "light";
export type Detail = "simple" | "detailed";

interface Prefs {
    tz: Tz;
    theme: Theme;
    detail: Detail;
    setTz: (tz: Tz) => void;
    setTheme: (t: Theme) => void;
    setDetail: (d: Detail) => void;
}

const KEY = "daevai-prefs-v1";

function load(): Partial<Pick<Prefs, "tz" | "theme" | "detail">> {
    try {
        const raw = localStorage.getItem(KEY);
        return raw ? (JSON.parse(raw) as Partial<Prefs>) : {};
    } catch {
        return {}; // storage can be unavailable (private window etc.); the app works without it
    }
}

function save(p: Pick<Prefs, "tz" | "theme" | "detail">) {
    try {
        localStorage.setItem(KEY, JSON.stringify(p));
    } catch {
        /* ignore */
    }
}

const initial = load();

export const usePrefs = create<Prefs>((set, get) => {
    const persist = () => save({ tz: get().tz, theme: get().theme, detail: get().detail });
    return {
        tz: initial.tz === "IST" ? "IST" : "UTC",
        theme: initial.theme === "light" ? "light" : "dark",
        detail: initial.detail === "detailed" ? "detailed" : "simple",
        setTz: (tz) => { set({ tz }); persist(); },
        setTheme: (theme) => { set({ theme }); persist(); },
        setDetail: (detail) => { set({ detail }); persist(); },
    };
});