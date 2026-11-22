import { useMemo, useState } from "react";
import { useCandles, usePaperAccount, useSymbols, useSystem } from "@/api/hooks";
import { CandleChart } from "@/components/CandleChart";
import { Icon } from "@/components/Icon";
import { formatPct, formatPrice } from "@/lib/format";

const FRAMES = ["1m", "5m", "15m", "1h", "4h"] as const;
const STRATEGIES = [["Momentum Pro", "BTC, ETH", "+12.46%", false], ["Mean Reversion", "SOL, XRP", "+6.21%", false], ["Breakout Scalper", "BNB, ADA", "+4.98%", false], ["Volatility Edge", "ETH", "-1.24%", true]] as const;
const asset = (symbol: string) => symbol.replace(/(USDT|USD|BUSD)$/i, "/$1");

function Coin({ symbol }: { symbol: string }) { return <span className="asset-badge">{symbol.slice(0, 1)}</span>; }
function StrategyGlyph({ paused }: { paused: boolean }) {
    return paused
        ? <span className="strategy-glyph-pause" aria-hidden="true"><i /><i /></span>
        : <span className="strategy-glyph-play" aria-hidden="true" />;
}

export function Overview() {
    const symbols = useSymbols(); const paper = usePaperAccount(); const system = useSystem();
    const selected = "BTCUSDT";
    const [frame, setFrame] = useState<(typeof FRAMES)[number]>("4h");
    const [strategiesExpanded, setStrategiesExpanded] = useState(true);
    const row = useMemo(() => symbols.data?.rows.find((item) => item.symbol === selected) ?? symbols.data?.rows[0], [selected, symbols.data]);
    const activeSymbol = row?.symbol ?? selected;
    const candles = useCandles(activeSymbol, frame);
    const operational = Boolean(system.data?.api.ok && system.data.collector.state === "active");

    return <div className="terminal-dashboard">
        <div className="terminal-left-column">
            <section className="market-chart-card">
                <div className="market-toolbar">
                    <div className="symbol-select" aria-label="Selected perpetual contract"><Coin symbol={activeSymbol} /><strong>{activeSymbol} Perpetual</strong></div>
                    <div className="market-price"><strong>${formatPrice(row?.last, row?.pricePrecision ?? 2)}</strong>{row && <span className={row.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(row.change24hPct)} ▲</span>}</div>
                    <div className="timeframe-tabs">{FRAMES.map((value) => <button key={value} onClick={() => setFrame(value)} className={frame === value ? "selected" : ""}>{value.toUpperCase()}</button>)}<button className="frame-day" disabled title="Daily candles are not currently supplied by the API">1D</button><button className="expand-button" aria-label="Expand chart" title="Expand chart"><Icon name="expand" size={18} /></button></div>
                </div>
                <div className="market-chart-area">{candles.data ? <CandleChart candles={candles.data.candles} precision={row?.pricePrecision ?? 2} className="reference-candle-chart" /> : <div className="chart-loading">Loading market chart…</div>}</div>
            </section>
            <section className="positions-card"><div className="positions-toolbar"><div className="position-tabs"><button className="active"><i />Positions</button><button>Orders</button><button>History</button></div><button className="new-trade" title="Trade placement remains intentionally unavailable from this view"><Icon name="plus" size={19} />New Trade</button></div><div className="positions-empty"><Icon name="backtests" size={38} /><strong>{paper.data?.openPositions ? `${paper.data.openPositions} open positions` : "No open positions"}</strong><span>{paper.data?.openPositions ? "Your simulated positions are being monitored." : "Connect your exchange and start trading with AI strategies."}</span></div></section>
        </div>
        <aside className="terminal-right-column">
            <section className="watchlist-card"><div className="side-card-heading"><h2>Market Watchlist</h2><div><button aria-label="Add symbol"><Icon name="plus" size={20} /></button><button aria-label="More options">···</button></div></div><div className="watchlist-labels"><span>Symbol</span><span>Price</span><span>24h %</span></div><div className="watchlist-rows">{symbols.data?.rows.slice(0, 5).map((item) => <div className="watchlist-row" key={item.symbol}><div><Coin symbol={item.symbol} /><span>{asset(item.symbol)}</span></div><span>{formatPrice(item.last, item.pricePrecision)}</span><b className={item.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(item.change24hPct)}</b></div>) ?? Array.from({ length: 5 }).map((_, index) => <div className="watchlist-row is-loading" key={index}><div><i /><span /></div><span /><b /></div>)}</div></section>
            <section className={`strategies-card ${strategiesExpanded ? "" : "is-collapsed"}`}><div className="side-card-heading"><h2>Active Strategies</h2><div className="strategies-heading-actions"><em className="strategy-count">4</em><button>View All</button><button className="strategy-collapse" onClick={() => setStrategiesExpanded((expanded) => !expanded)} aria-expanded={strategiesExpanded} aria-label={strategiesExpanded ? "Collapse strategies" : "Expand strategies"} title={strategiesExpanded ? "Collapse strategies" : "Expand strategies"}><Icon name="chevron" size={17} /></button></div></div>{strategiesExpanded && STRATEGIES.map(([name, pairs, result, negative]) => <div className="strategy-row" key={name}><button className="strategy-play" aria-label={`${negative ? "Resume" : "Pause"} ${name}`}><StrategyGlyph paused={negative} /></button><div><strong>{name}</strong><span>{pairs}</span></div><svg className={negative ? "negative" : "positive"} viewBox="0 0 64 28" aria-hidden="true"><polyline points={negative ? "1,7 9,5 15,1 23,6 30,5 38,13 45,12 53,20 63,23" : "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1"} /></svg><b className={negative ? "negative" : "positive"}>{result}</b></div>)}</section>
            <section className="operational-card"><div><i className={operational ? "is-online" : "is-offline"} /><strong>Operational</strong></div><span>{operational ? "All systems online" : "Review system status"}</span><Icon name="pulse" size={21} /></section>
        </aside>
    </div>;
}
