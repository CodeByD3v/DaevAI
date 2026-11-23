import { create } from "zustand";
import type { Tz } from "@/lib/format";

/** Display and workspace preferences only. Nothing sensitive is stored in the browser. */
export type Theme = "dark" | "light";
export type Detail = "simple" | "detailed";
export type Workspace = "overview" | "research" | "paper" | "backtest";
export type WorkspacePanel = "watchlist" | "orderbook" | "strategies" | "risk";
export type Timeframe = "1m" | "5m" | "15m" | "1h" | "4h";

export interface WorkspaceLayout {
    symbol: string;
    timeframe: Timeframe;
    panel: WorkspacePanel;
}

type WorkspaceLayouts = Record<Workspace, WorkspaceLayout>;

interface Prefs {
    tz: Tz;
    theme: Theme;
    detail: Detail;
    workspace: Workspace;
    workspaceLayouts: WorkspaceLayouts;
    setTz: (tz: Tz) => void;
    setTheme: (t: Theme) => void;
    setDetail: (d: Detail) => void;
    setWorkspace: (workspace: Workspace) => void;
    setWorkspaceLayout: (workspace: Workspace, patch: Partial<WorkspaceLayout>) => void;
}

const KEY = "daevai-prefs-v1";
const DEFAULT_LAYOUTS: WorkspaceLayouts = {
    overview: { symbol: "BTCUSDT", timeframe: "4h", panel: "watchlist" },
    research: { symbol: "BTCUSDT", timeframe: "1h", panel: "orderbook" },
    paper: { symbol: "BTCUSDT", timeframe: "15m", panel: "risk" },
    backtest: { symbol: "BTCUSDT", timeframe: "4h", panel: "strategies" },
};
const WORKSPACES: Workspace[] = ["overview", "research", "paper", "backtest"];
const PANELS: WorkspacePanel[] = ["watchlist", "orderbook", "strategies", "risk"];
const TIMEFRAMES: Timeframe[] = ["1m", "5m", "15m", "1h", "4h"];

function normalizeLayouts(value: unknown): WorkspaceLayouts {
    const result = structuredClone(DEFAULT_LAYOUTS);
    if (!value || typeof value !== "object") return result;
    const input = value as Partial<Record<Workspace, Partial<WorkspaceLayout>>>;
    for (const workspace of WORKSPACES) {
        const candidate = input[workspace];
        if (!candidate) continue;
        result[workspace] = {
            symbol: typeof candidate.symbol === "string" && candidate.symbol.length > 0 ? candidate.symbol : result[workspace].symbol,
            timeframe: TIMEFRAMES.includes(candidate.timeframe as Timeframe) ? candidate.timeframe as Timeframe : result[workspace].timeframe,
            panel: PANELS.includes(candidate.panel as WorkspacePanel) ? candidate.panel as WorkspacePanel : result[workspace].panel,
        };
    }
    return result;
}

function load(): Partial<Pick<Prefs, "tz" | "theme" | "detail" | "workspace" | "workspaceLayouts">> {
    try {
        const raw = localStorage.getItem(KEY);
        if (!raw) return {};
        const parsed = JSON.parse(raw) as Partial<Prefs>;
        return { ...parsed, workspaceLayouts: normalizeLayouts(parsed.workspaceLayouts) };
    } catch {
        return {}; // storage can be unavailable (private window etc.); the app works without it
    }
}

function save(p: Pick<Prefs, "tz" | "theme" | "detail" | "workspace" | "workspaceLayouts">) {
    try {
        localStorage.setItem(KEY, JSON.stringify(p));
    } catch {
        /* ignore */
    }
}

const initial = load();

export const usePrefs = create<Prefs>((set, get) => {
    const persist = () => save({
        tz: get().tz,
        theme: get().theme,
        detail: get().detail,
        workspace: get().workspace,
        workspaceLayouts: get().workspaceLayouts,
    });
    return {
        tz: initial.tz === "IST" ? "IST" : "UTC",
        theme: initial.theme === "light" ? "light" : "dark",
        detail: initial.detail === "detailed" ? "detailed" : "simple",
        workspace: initial.workspace === "research" || initial.workspace === "paper" || initial.workspace === "backtest" ? initial.workspace : "overview",
        workspaceLayouts: initial.workspaceLayouts ?? structuredClone(DEFAULT_LAYOUTS),
        setTz: (tz) => { set({ tz }); persist(); },
        setTheme: (theme) => { set({ theme }); persist(); },
        setDetail: (detail) => { set({ detail }); persist(); },
        setWorkspace: (workspace) => { set({ workspace }); persist(); },
        setWorkspaceLayout: (workspace, patch) => {
            set((state) => ({ workspaceLayouts: { ...state.workspaceLayouts, [workspace]: { ...state.workspaceLayouts[workspace], ...patch } } }));
            persist();
        },
    };
});
