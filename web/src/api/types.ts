/**
 * API response shapes. They mirror docs/FRONTEND.md §5.2. Later (spec decision D8) these are generated
 * from the backend's OpenAPI schema; until then, keep them in step by hand.
 * Times are UTC epoch milliseconds. Prices and money are decimal STRINGS.
 */
export type Environment = "local" | "paper" | "testnet" | "live";

export interface SystemStatus {
    asOfMs: number;
    environment: Environment;
    network: "mainnet" | "testnet";
    collector: { state: "active" | "inactive"; restarts: number; sinceMs: number; lastHeartbeatMs: number };
    api: { ok: boolean; uptimeMs: number };
    db: { ok: boolean; sizeBytes: number };
    machine: {
        memUsedMb: number; memTotalMb: number;
        swapUsedMb: number; swapTotalMb: number;
        diskUsedGb: number; diskTotalGb: number;
    };
    paper: { enabled: boolean };
    backfill: { running: boolean; stage: string | null; doneStages: number; totalStages: number };
}

export interface FreshnessRow {
    timeframe: "1m" | "5m" | "15m" | "1h" | "4h";
    latestOpenMs: number;
    lagMs: number; // time since the latest stored bar closed
}

export interface FreshnessResponse { asOfMs: number; rows: FreshnessRow[] }

export type Severity = "info" | "warning" | "problem";
export interface EventItem { tsMs: number; severity: Severity; text: string }
export interface EventsResponse { asOfMs: number; items: EventItem[] }

export interface PaperAccount {
    asOfMs: number;
    enabled: boolean;
    equity: string;
    balance: string;
    unrealizedPnl: string;
    change24hPct: number;
    openPositions: number;
    lastSignalMs: number | null;
    equityHistory: number[]; // recent equity values for the sparkline
}

export interface SymbolRow {
    symbol: string;
    pricePrecision: number;
    last: string;
    change24hPct: number;
}
export interface SymbolsResponse { asOfMs: number; rows: SymbolRow[] }

export interface Candle { t: number; o: number; h: number; l: number; c: number; v: number } // t = open time (ms)
export interface CandlesResponse {
    asOfMs: number;
    symbol: string;
    timeframe: string;
    priceType: "last" | "mark";
    candles: Candle[];
}