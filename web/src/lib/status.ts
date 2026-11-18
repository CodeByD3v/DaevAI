import type { EventItem, FreshnessRow, SystemStatus } from "@/api/types";

/** The shared status vocabulary (docs/FRONTEND.md §20.2). Same words everywhere. */
export type StatusKind =
    | "fresh" | "delayed" | "cached" | "loading" | "unavailable" | "off" | "setup" | "problem";

export const STATUS_LABEL: Record<StatusKind, string> = {
    fresh: "Fresh",
    delayed: "Delayed",
    cached: "Cached",
    loading: "Loading",
    unavailable: "Unavailable",
    off: "Off",
    setup: "Needs setup",
    problem: "Problem",
};

export const STATUS_HELP: Record<StatusKind, string> = {
    fresh: "Data arrived within its expected time.",
    delayed: "Data exists but is later than expected.",
    cached: "Showing the last known value; no live source right now.",
    loading: "Request in progress.",
    unavailable: "The source could not be reached.",
    off: "Intentionally not running.",
    setup: "Needs configuration before it can work.",
    problem: "The last operation failed and needs attention.",
};

export const TIMEFRAME_MS: Record<string, number> = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000,
};

/** Fresh within 2 bars, Delayed up to 5 bars, otherwise Problem. Lag = time since the bar closed. */
export function freshnessKind(row: FreshnessRow): StatusKind {
    const bars = row.lagMs / (TIMEFRAME_MS[row.timeframe] ?? 60_000);
    if (bars < 2) return "fresh";
    if (bars < 5) return "delayed";
    return "problem";
}

export interface Summary {
    level: "ok" | "attention";
    sentence: string;
    items: string[];
}

/** One plain sentence answering "is everything OK?", built from the numbers (never hand-written). */
export function summarize(system: SystemStatus, freshness: FreshnessRow[], events: EventItem[]): Summary {
    const items: string[] = [];
    if (system.collector.state !== "active") items.push("The data collector is not running.");
    if (!system.db.ok) items.push("The database cannot be reached.");
    for (const row of freshness) {
        const k = freshnessKind(row);
        if (k !== "fresh") items.push(`${row.timeframe} candles are ${STATUS_LABEL[k].toLowerCase()}.`);
    }
    const m = system.machine;
    if (m.swapUsedMb > 500) items.push("The server is using a lot of swap memory.");
    if (m.diskUsedGb / m.diskTotalGb > 0.85) items.push("The server disk is almost full.");
    const problems = events.filter((e) => e.severity === "problem").length;
    if (problems > 0) items.push(`${problems} recent ${problems === 1 ? "problem" : "problems"} in the event log.`);

    if (items.length === 0) return { level: "ok", sentence: "Everything is working.", items };
    const n = items.length;
    return { level: "attention", sentence: `${n} ${n === 1 ? "thing needs" : "things need"} attention.`, items };
}