import clsx from "clsx";
import { useSearchParams } from "react-router-dom";
import { useCandles, useSymbols } from "@/api/hooks";
import { CandleChart } from "@/components/CandleChart";
import { ErrorState, Panel, Skeleton } from "@/components/Panel";
import { StatusBadge } from "@/components/StatusBadge";
import { formatPct, formatPrice } from "@/lib/format";
import { usePrefs } from "@/store/prefs";

const TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h"] as const;

export function Market() {
    const [params, setParams] = useSearchParams();
    const symbol = params.get("symbol") ?? "BTCUSDT";
    const tf = (TIMEFRAMES as readonly string[]).includes(params.get("tf") ?? "") ? (params.get("tf") as string) : "1h";
    const detail = usePrefs((s) => s.detail);
    const symbols = useSymbols();
    const candles = useCandles(symbol, tf);
    const row = symbols.data?.rows.find((r) => r.symbol === symbol);
    const precision = row?.pricePrecision ?? 2;
    const set = (patch: Record<string, string>) => setParams({ symbol, tf, ...patch });

    return (
        <div className="grid gap-5 xl:grid-cols-[1fr_22rem]">
            <Panel className="flex min-h-[34rem] flex-col">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-4">
                    <div className="flex flex-wrap items-center gap-5">
                        <label className="pill flex h-12 items-center px-4">
                            <span className="sr-only">Symbol</span>
                            <select value={symbol} onChange={(e) => set({ symbol: e.target.value })} className="bg-transparent text-base font-medium text-ink outline-none">
                                {(symbols.data?.rows ?? [{ symbol }]).map((r) => <option key={r.symbol} value={r.symbol} className="bg-panel">{r.symbol}</option>)}
                            </select>
                        </label>
                        {row && (
                            <div>
                                <span className="text-3xl font-semibold text-ink">${formatPrice(row.last, precision)}</span>
                                <span className={clsx("ml-3 text-lg", row.change24hPct >= 0 ? "text-up" : "text-down")}>
                                    {row.change24hPct >= 0 ? "▲" : "▼"} {formatPct(row.change24hPct)} <span className="text-sm text-muted">24 h</span>
                                </span>
                            </div>
                        )}
                    </div>
                    <div role="group" aria-label="Candle length" className="pill inline-flex p-1">
                        {TIMEFRAMES.map((t) => (
                            <button key={t} onClick={() => set({ tf: t })} aria-pressed={tf === t}
                                className={clsx("min-h-10 rounded-full px-4 text-sm font-medium", tf === t ? "bg-accent text-accent-ink" : "text-muted hover:text-ink")}>
                                {t}
                            </button>
                        ))}
                    </div>
                </div>
                <p className="mb-2 text-sm text-muted">{symbol} · {tf} candles · last-traded price · times shown in the chart are UTC</p>
                <div className="min-h-0 flex-1">
                    {candles.isError ? <ErrorState message={(candles.error as Error).message} onRetry={() => candles.refetch()} />
                        : !candles.data ? <Skeleton className="h-96 w-full" />
                            : <CandleChart candles={candles.data.candles} precision={precision} />}
                </div>
                <div className="mt-3 flex items-center gap-4 text-sm text-muted">
                    <StatusBadge kind={candles.isError ? "unavailable" : candles.data ? "fresh" : "loading"} />
                    <span>{candles.data ? `${candles.data.candles.length} candles shown` : ""}</span>
                </div>
            </Panel>

            <div className="flex flex-col gap-5">
                <Panel title="Watchlist" icon="list" right={<span className="text-sm text-muted">24 h change</span>}>
                    {!symbols.data ? <Skeleton className="h-48 w-full" /> : (
                        <ul className="divide-y divide-line">
                            {symbols.data.rows.map((r) => (
                                <li key={r.symbol}>
                                    <button onClick={() => set({ symbol: r.symbol })} aria-current={r.symbol === symbol}
                                        className={clsx("flex min-h-12 w-full items-center justify-between rounded-xl px-2 text-left", r.symbol === symbol && "bg-panel-2")}>
                                        <span className="text-ink">{r.symbol}</span>
                                        <span className="flex items-center gap-3">
                                            <span>{formatPrice(r.last, r.pricePrecision)}</span>
                                            <span className={clsx("w-20 text-right", r.change24hPct >= 0 ? "text-up" : "text-down")}>{r.change24hPct >= 0 ? "▲" : "▼"} {formatPct(r.change24hPct)}</span>
                                        </span>
                                    </button>
                                </li>
                            ))}
                        </ul>
                    )}
                </Panel>
                {detail === "detailed" && (
                    <Panel title="Coming next" icon="info">
                        <p className="text-sm text-muted">Funding rate, open interest, liquidations and the mark-price layer will appear here (docs/FRONTEND.md §6.3).</p>
                    </Panel>
                )}
            </div>
        </div>
    );
}