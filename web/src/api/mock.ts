/**
 * Sample data so the UI runs with no backend (VITE_MOCK=true). The numbers are shaped like the real
 * server's (a 2 GB machine, 114 GB database, a backfill in progress) but are NOT real measurements.
 */
import type {
    Candle, CandlesResponse, EventsResponse, FreshnessResponse, PaperAccount, SymbolRow, SymbolsResponse,
    SystemStatus,
} from "./types";

const MIN = 60_000;
const GB = 1024 ** 3;
const TF_MS: Record<string, number> = { "1m": MIN, "5m": 5 * MIN, "15m": 15 * MIN, "1h": 60 * MIN, "4h": 240 * MIN };

/** Small deterministic random generator so charts look the same on every reload. */
function rng(seed: number) {
    let s = seed >>> 0;
    return () => {
        s = (s * 1664525 + 1013904223) >>> 0;
        return s / 0xffffffff;
    };
}

const SYMBOLS: SymbolRow[] = [
    { symbol: "BTCUSDT", pricePrecision: 2, last: "97417.05", change24hPct: 8.74 },
    { symbol: "ETHUSDT", pricePrecision: 2, last: "3865.12", change24hPct: 1.39 },
    { symbol: "SOLUSDT", pricePrecision: 2, last: "229.56", change24hPct: 2.81 },
    { symbol: "BNBUSDT", pricePrecision: 2, last: "688.55", change24hPct: -0.23 },
    { symbol: "XRPUSDT", pricePrecision: 4, last: "2.5800", change24hPct: 2.3 },
    { symbol: "DOGEUSDT", pricePrecision: 5, last: "0.38210", change24hPct: -1.12 },
];

export function mockCandles(symbol: string, timeframe: string, count = 160): CandlesResponse {
    const now = Date.now();
    const step = TF_MS[timeframe] ?? 60 * MIN;
    const lastOpen = Math.floor(now / step) * step - step; // newest CLOSED bar
    const base = Number(SYMBOLS.find((s) => s.symbol === symbol)?.last ?? 100);
    const r = rng(symbol.length * 7919 + (TF_MS[timeframe] ?? 1) / MIN);
    const candles: Candle[] = [];
    let price = base * 0.86;
    const drift = (base - price) / count;
    for (let i = 0; i < count; i++) {
        const o = price;
        const move = (r() - 0.47) * base * 0.012 + drift;
        const c = Math.max(o + move, base * 0.2);
        const h = Math.max(o, c) + r() * base * 0.004;
        const l = Math.min(o, c) - r() * base * 0.004;
        candles.push({ t: lastOpen - (count - 1 - i) * step, o, h, l, c, v: 200 + r() * 800 });
        price = c;
    }
    // Scale so the newest close equals the symbol's quoted price (keeps the sample consistent).
    const k = base / candles[candles.length - 1].c;
    for (const x of candles) { x.o *= k; x.h *= k; x.l *= k; x.c *= k; }
    return { asOfMs: now, symbol, timeframe, priceType: "last", candles };
}

export function mockSystem(): SystemStatus {
    const now = Date.now();
    return {
        asOfMs: now,
        environment: "paper",
        network: "mainnet",
        collector: { state: "active", restarts: 0, sinceMs: now - 5 * 24 * 60 * MIN, lastHeartbeatMs: now - 12_000 },
        api: { ok: true, uptimeMs: 12.6 * 60 * MIN },
        db: { ok: true, sizeBytes: 114 * GB },
        machine: { memUsedMb: 1063, memTotalMb: 1834, swapUsedMb: 232, swapTotalMb: 2047, diskUsedGb: 125, diskTotalGb: 290 },
        paper: { enabled: true },
        backfill: { running: true, stage: "mark_price 1m", doneStages: 6, totalStages: 8 },
    };
}

export function mockFreshness(): FreshnessResponse {
    const now = Date.now();
    const rows = (["1m", "5m", "15m", "1h", "4h"] as const).map((tf) => {
        const step = TF_MS[tf];
        const latestOpen = Math.floor(now / step) * step - step;
        return { timeframe: tf, latestOpenMs: latestOpen, lagMs: now - (latestOpen + step) + 2_000 };
    });
    return { asOfMs: now, rows };
}

export function mockEvents(): EventsResponse {
    const now = Date.now();
    return {
        asOfMs: now,
        items: [
            { tsMs: now - 40_000, severity: "info", text: "Collector: candle batch stored" },
            { tsMs: now - 5 * MIN, severity: "warning", text: "Market data: one update arrived 5 s late" },
            { tsMs: now - 38 * MIN, severity: "info", text: "Backfill: candles 1m finished" },
            { tsMs: now - 95 * MIN, severity: "info", text: "Backtest: 4h run finished, return -36.0% after costs" },
            { tsMs: now - 6 * 60 * MIN, severity: "info", text: "Collector: run is healthy, no restarts" },
        ],
    };
}

export function mockPaper(): PaperAccount {
    return {
        asOfMs: Date.now(),
        enabled: true,
        equity: "10000.00",
        balance: "10000.00",
        unrealizedPnl: "0.00",
        change24hPct: 0,
        openPositions: 0,
        lastSignalMs: null,
        equityHistory: Array.from({ length: 24 }, () => 10000),
    };
}

export function mockSymbols(): SymbolsResponse {
    return { asOfMs: Date.now(), rows: SYMBOLS };
}

/** Routes a GET path to sample data. */
export function mockGet(path: string): unknown {
    const url = new URL(path, "http://mock");
    switch (url.pathname) {
        case "/system": return mockSystem();
        case "/data/freshness": return mockFreshness();
        case "/data/events": return mockEvents();
        case "/paper/account": return mockPaper();
        case "/market/symbols": return mockSymbols();
        case "/market/candles":
            return mockCandles(url.searchParams.get("symbol") ?? "BTCUSDT", url.searchParams.get("timeframe") ?? "1h");
        default: throw new Error(`No sample data for ${url.pathname}`);
    }
}