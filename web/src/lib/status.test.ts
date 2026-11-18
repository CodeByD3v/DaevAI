import { describe, expect, it } from "vitest";
import type { FreshnessRow, SystemStatus } from "@/api/types";
import { mockSystem } from "@/api/mock";
import { freshnessKind, summarize } from "./status";

const row = (timeframe: FreshnessRow["timeframe"], lagMs: number): FreshnessRow => ({ timeframe, latestOpenMs: 0, lagMs });

describe("status", () => {
    it("grades freshness by missed bars, not raw seconds", () => {
        expect(freshnessKind(row("1m", 30_000))).toBe("fresh");
        expect(freshnessKind(row("1m", 3 * 60_000))).toBe("delayed");
        expect(freshnessKind(row("1m", 10 * 60_000))).toBe("problem");
        expect(freshnessKind(row("4h", 30 * 60_000))).toBe("fresh"); // 30 min is normal for a 4h bar
    });
    it("answers with one sentence and lists what needs attention", () => {
        const sys: SystemStatus = mockSystem();
        expect(summarize(sys, [row("1h", 10_000)], []).sentence).toBe("Everything is working.");
        const down = { ...sys, collector: { ...sys.collector, state: "inactive" as const } };
        const s = summarize(down, [row("1m", 10 * 60_000)], []);
        expect(s.level).toBe("attention");
        expect(s.sentence).toBe("2 things need attention.");
    });
});