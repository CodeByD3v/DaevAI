import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCandles, usePaperAccount, useSymbols, useSystem } from "@/api/hooks";
import { CandleChart } from "@/components/CandleChart";
import { Icon } from "@/components/Icon";
import { formatPct, formatPrice } from "@/lib/format";

const FRAMES = ["1m", "5m", "15m", "1h", "4h"] as const;
const STRATEGIES = [
    { name: "Momentum Pro", pairs: "BTC · ETH", result: "+12.46%", trend: "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1", down: false, paused: false },
    { name: "Mean Reversion", pairs: "SOL · XRP", result: "+6.21%", trend: "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1", down: false, paused: false },
    { name: "Breakout Scalper", pairs: "BNB · ADA", result: "+4.98%", trend: "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1", down: false, paused: true },
    { name: "Volatility Edge", pairs: "ETH", result: "−1.24%", trend: "1,7 9,5 15,1 23,6 30,5 38,13 45,12 53,20 63,23", down: true, paused: false },
] as const;
function Coin({ symbol }: { symbol: string }) { return <span className="asset-badge">{symbol.slice(0, 1)}</span>; }
export function Overview() {
    const navigate = useNavigate();
    const chartCard = useRef<HTMLElement>(null);
    const symbols = useSymbols(); const paper = usePaperAccount(); const system = useSystem();
    const [selected, setSelected] = useState("BTCUSDT");
    const [frame, setFrame] = useState<(typeof FRAMES)[number]>("4h");
    const [strategiesExpanded, setStrategiesExpanded] = useState(true);
    const [chartExpanded, setChartExpanded] = useState(false);
    const row = useMemo(() => symbols.data?.rows.find((item) => item.symbol === selected) ?? symbols.data?.rows[0], [selected, symbols.data]);
    const activeSymbol = row?.symbol ?? selected;
    const candles = useCandles(activeSymbol, frame);
    const operational = Boolean(system.data?.api.ok && system.data.collector.state === "active");
    useEffect(() => {
        const onFullscreenChange = () => setChartExpanded(document.fullscreenElement === chartCard.current);
        document.addEventListener("fullscreenchange", onFullscreenChange);
        return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
    }, []);
    const candleRows = candles.data?.candles ?? [];
    const candleHigh = candleRows.length ? Math.max(...candleRows.map((candle) => candle.h)) : undefined;
    const candleLow = candleRows.length ? Math.min(...candleRows.map((candle) => candle.l)) : undefined;
    const updatedAt = candles.data?.asOfMs ? new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(candles.data.asOfMs) : "—";

    return <div className="terminal-dashboard">
        <div className="terminal-left-column">
            <section className={`market-chart-card ${chartExpanded ? "is-expanded" : ""}`} ref={chartCard}>
                <div className="market-toolbar">
                    <div className="symbol-select" aria-label="Selected perpetual contract"><Coin symbol={activeSymbol} /><strong>{activeSymbol} Perpetual</strong></div>
                    <div className="market-price"><strong>${formatPrice(row?.last, row?.pricePrecision ?? 2)}</strong>{row && <span className={row.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(row.change24hPct)} ▲</span>}</div>
                    <div className="timeframe-tabs">{FRAMES.map((value) => <button key={value} onClick={() => setFrame(value)} className={frame === value ? "selected" : ""}>{value.toUpperCase()}</button>)}<button className="frame-day" disabled title="Daily candles are not currently supplied by the API">1D</button><button className="expand-button" onClick={async () => {
                        if (document.fullscreenElement === chartCard.current) { await document.exitFullscreen(); return; }
                        if (chartExpanded) { setChartExpanded(false); return; }
                        try { await chartCard.current?.requestFullscreen(); } catch { setChartExpanded(true); }
                    }} aria-label={chartExpanded ? "Exit fullscreen chart" : "Expand chart"} title={chartExpanded ? "Exit fullscreen chart" : "Expand chart"}><Icon name={chartExpanded ? "collapse" : "expand"} size={18} /></button></div>
                </div>
                <div className="market-context-strip" aria-label="Selected contract context">
                    <div><span>24H CHANGE</span><strong className={row && row.change24hPct < 0 ? "negative" : "positive"}>{row ? formatPct(row.change24hPct) : "—"}</strong></div>
                    <div><span>{frame.toUpperCase()} RANGE</span><strong>{candleHigh !== undefined && candleLow !== undefined ? `${formatPrice(candleLow, row?.pricePrecision ?? 2)} — ${formatPrice(candleHigh, row?.pricePrecision ?? 2)}` : "—"}</strong></div>
                    <div><span>PRICE SOURCE</span><strong>{candles.data?.priceType === "mark" ? "Mark price" : candles.data ? "Last trade" : "Loading"}</strong></div>
                    <div className="market-updated"><span>LAST SYNC</span><strong>{updatedAt}</strong></div>
                </div>
                <div className="market-chart-area">{candles.data ? <CandleChart candles={candles.data.candles} precision={row?.pricePrecision ?? 2} className="reference-candle-chart" /> : <div className="chart-loading">Loading market chart…</div>}</div>
            </section>
            <section className="positions-card" aria-label="Paper account snapshot">
                <div className="positions-toolbar"><div className="positions-title"><span className="eyebrow">PAPER ACCOUNT</span><strong>Account snapshot</strong></div><button className="new-trade" onClick={() => navigate("/market")}><span>Explore markets</span><Icon name="expand" size={15} /></button></div>
                <div className="paper-summary">
                    <div><span>Equity</span><strong>{paper.data ? `$${formatPrice(paper.data.equity, 2)}` : "—"}</strong></div>
                    <div><span>24H return</span><strong className={(paper.data?.change24hPct ?? 0) < 0 ? "negative" : "positive"}>{paper.data ? formatPct(paper.data.change24hPct) : "—"}</strong></div>
                    <div><span>Open positions</span><strong>{paper.data?.openPositions ?? "—"}</strong></div>
                    <div className="paper-summary-note"><span>UNREALIZED P&L</span><strong>{paper.data ? `$${formatPrice(paper.data.unrealizedPnl, 2)}` : "—"}</strong></div>
                </div>
            </section>
        </div>
        <aside className="terminal-right-column">
            <section className="watchlist-card"><div className="side-card-heading"><div><span className="eyebrow">MARKETS</span><h2>Watchlist</h2></div><span className="watchlist-count">{String(symbols.data?.rows.length ?? 0).padStart(2, "0")}</span></div><div className="watchlist-labels"><span>CONTRACT</span><span>LAST</span><span>24H</span></div><div className="watchlist-rows">{symbols.data?.rows.slice(0, 6).map((item) => <button className={`watchlist-row ${item.symbol === activeSymbol ? "is-selected" : ""}`} aria-current={item.symbol === activeSymbol ? "true" : undefined} onClick={() => setSelected(item.symbol)} key={item.symbol}><div><Coin symbol={item.symbol} /><span><strong>{item.symbol}</strong><small>PERPETUAL</small></span></div><span>{formatPrice(item.last, item.pricePrecision)}</span><b className={item.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(item.change24hPct)}</b></button>) ?? Array.from({ length: 5 }).map((_, index) => <div className="watchlist-row is-loading" key={index}><div><i /><span /></div><span /><b /></div>)}</div></section>
            <section className={`strategies-card ${strategiesExpanded ? "" : "is-collapsed"}`}><div className="side-card-heading"><div><span className="eyebrow">STRATEGY DESK</span><h2>Active Strategies</h2></div><div className="strategies-heading-actions"><em className="strategy-count">04</em><button className="strategy-collapse" onClick={() => setStrategiesExpanded((expanded) => !expanded)} aria-expanded={strategiesExpanded} aria-label={strategiesExpanded ? "Collapse strategies" : "Expand strategies"} title={strategiesExpanded ? "Collapse strategies" : "Expand strategies"}><Icon name="chevron" size={17} /></button></div></div>{strategiesExpanded && <><div className="strategy-sample-note"><span>ILLUSTRATIVE · NOT LIVE PERFORMANCE</span></div>{STRATEGIES.map((strategy) => <div className="strategy-row" key={strategy.name}><span className={`strategy-state ${strategy.paused ? "is-paused" : "is-running"}`} aria-label={strategy.paused ? "Sample strategy paused" : "Sample strategy running"}><i /></span><div><strong>{strategy.name}</strong><span>{strategy.pairs}</span></div><svg className={strategy.down ? "negative" : "positive"} viewBox="0 0 64 28" aria-hidden="true"><polyline points={strategy.trend} /></svg><b className={strategy.down ? "negative" : "positive"}>{strategy.result}</b></div>)}</>}</section>
            <section className="operational-card"><div><i className={operational ? "is-online" : "is-offline"} /><strong>Operational</strong></div><span>{operational ? "All systems online" : "Review system status"}</span><Icon name="pulse" size={21} /></section>
        </aside>
    </div>;
}
