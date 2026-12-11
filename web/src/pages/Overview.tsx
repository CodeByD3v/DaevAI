import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCandles, usePaperAccount, useSymbols, useSystem } from "@/api/hooks";
import { CandleChart } from "@/components/CandleChart";
import { Icon } from "@/components/Icon";
import { formatPct, formatPrice } from "@/lib/format";
import { usePrefs, type Timeframe, type Workspace, type WorkspacePanel } from "@/store/prefs";

const FRAMES: Timeframe[] = ["1m", "5m", "15m", "1h", "4h"];
const WORKSPACES: { id: Workspace; label: string; panel: WorkspacePanel }[] = [
    { id: "overview", label: "Overview", panel: "watchlist" },
    { id: "research", label: "Research", panel: "orderbook" },
    { id: "paper", label: "Paper desk", panel: "risk" },
    { id: "backtest", label: "Backtesting", panel: "strategies" },
];
const PANELS: { id: WorkspacePanel; label: string }[] = [
    { id: "watchlist", label: "Markets" },
    { id: "orderbook", label: "Depth" },
    { id: "strategies", label: "Strategies" },
    { id: "risk", label: "Risk" },
];
const STRATEGIES = [
    { name: "Momentum Pro", pairs: "BTC · ETH", result: "+12.46%", trend: "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1", down: false },
    { name: "Mean Reversion", pairs: "SOL · XRP", result: "+6.21%", trend: "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1", down: false },
    { name: "Breakout Scalper", pairs: "BNB · ADA", result: "+4.98%", trend: "1,22 8,18 14,19 21,10 28,14 35,6 42,11 50,5 56,10 63,1", down: false },
    { name: "Volatility Edge", pairs: "ETH", result: "−1.24%", trend: "1,7 9,5 15,1 23,6 30,5 38,13 45,12 53,20 63,23", down: true },
] as const;

export function Overview() {
    const navigate = useNavigate();
    const chartCard = useRef<HTMLElement>(null);
    const symbols = useSymbols();
    const paper = usePaperAccount();
    const system = useSystem();
    const workspace = usePrefs((state) => state.workspace);
    const workspaceLayouts = usePrefs((state) => state.workspaceLayouts);
    const setWorkspace = usePrefs((state) => state.setWorkspace);
    const setWorkspaceLayout = usePrefs((state) => state.setWorkspaceLayout);
    const savedLayout = workspaceLayouts[workspace];
    const [selected, setSelected] = useState(savedLayout.symbol);
    const [frame, setFrame] = useState<Timeframe>(savedLayout.timeframe);
    const [panel, setPanel] = useState<WorkspacePanel>(savedLayout.panel);
    const [chartExpanded, setChartExpanded] = useState(false);

    const row = useMemo(
        () => symbols.data?.rows.find((item) => item.symbol === selected) ?? symbols.data?.rows[0],
        [selected, symbols.data],
    );
    const activeSymbol = row?.symbol ?? selected;
    const candles = useCandles(activeSymbol, frame);
    const operational = Boolean(system.data?.api.ok && system.data.collector.state === "active");
    const candleRows = candles.data?.candles ?? [];
    const candleHigh = candleRows.length ? Math.max(...candleRows.map((candle) => candle.h)) : undefined;
    const candleLow = candleRows.length ? Math.min(...candleRows.map((candle) => candle.l)) : undefined;
    const updatedAt = candles.data?.asOfMs
        ? new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(candles.data.asOfMs)
        : "—";

    useEffect(() => {
        setSelected(savedLayout.symbol);
        setFrame(savedLayout.timeframe);
        setPanel(savedLayout.panel);
    }, [workspace, savedLayout.symbol, savedLayout.timeframe, savedLayout.panel]);

    useEffect(() => {
        const onFullscreenChange = () => setChartExpanded(document.fullscreenElement === chartCard.current);
        document.addEventListener("fullscreenchange", onFullscreenChange);
        return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
    }, []);

    const chooseWorkspace = (next: Workspace) => {
        const preset = workspaceLayouts[next];
        setWorkspace(next);
        setSelected(preset.symbol);
        setFrame(preset.timeframe);
        setPanel(preset.panel);
    };

    const choosePanel = (next: WorkspacePanel) => {
        setPanel(next);
        setWorkspaceLayout(workspace, { panel: next });
    };

    const changeSymbol = (next: string) => {
        setSelected(next);
        setWorkspaceLayout(workspace, { symbol: next });
    };

    const changeFrame = (next: Timeframe) => {
        setFrame(next);
        setWorkspaceLayout(workspace, { timeframe: next });
    };

    return <div className="terminal-dashboard">
        <div className="terminal-left-column">
            <section className={`market-chart-card ${chartExpanded ? "is-expanded" : ""}`} ref={chartCard}>
                <div className="workspace-toolbar" aria-label="Saved workspaces">
                    <span className="eyebrow">WORKSPACE</span>
                    <div className="workspace-presets" role="tablist" aria-label="Choose workspace">
                        {WORKSPACES.map((item) => <button
                            type="button"
                            key={item.id}
                            role="tab"
                            aria-selected={workspace === item.id}
                            className={workspace === item.id ? "is-selected" : ""}
                            onClick={() => chooseWorkspace(item.id)}
                        >{item.label}</button>)}
                    </div>
                </div>
                <div className="market-toolbar">
                    <div className="symbol-select" aria-label="Selected perpetual contract"><strong>{activeSymbol} Perpetual</strong></div>
                    <div className="market-price">
                        <strong className="price-value">${formatPrice(row?.last, row?.pricePrecision ?? 2)}</strong>
                        {row && <span className={`price-change ${row.change24hPct >= 0 ? "positive" : "negative"}`}>{formatPct(row.change24hPct)} ▲</span>}
                    </div>
                    <div className="timeframe-tabs">{FRAMES.map((value) => <button key={value} onClick={() => changeFrame(value)} className={frame === value ? "selected" : ""}>{value.toUpperCase()}</button>)}<button className="frame-day" disabled title="Daily candles are not currently supplied by the API">1D</button><button className="expand-button" onClick={async () => {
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

        <aside className="terminal-right-column" aria-label="Market context">
            <section className="context-rail">
                <div className="context-rail-heading">
                    <div><span className="eyebrow">SYMBOL CONTEXT</span><h2>Context</h2></div>
                    <span className="context-symbol">{activeSymbol}</span>
                </div>
                <div className="context-tabs" role="tablist" aria-label="Context panels">
                    {PANELS.map((item) => <button type="button" role="tab" aria-selected={panel === item.id} className={panel === item.id ? "is-selected" : ""} key={item.id} onClick={() => choosePanel(item.id)}>{item.label}</button>)}
                </div>
                <div className="context-panel" role="tabpanel">
                    {panel === "watchlist" && <div className="context-watchlist">
                        <div className="watchlist-labels"><span>CONTRACT</span><span>LAST</span><span>24H</span></div>
                        <div className="watchlist-rows">{symbols.data?.rows.map((item) => <button className={`watchlist-row ${item.symbol === activeSymbol ? "is-selected" : ""}`} aria-current={item.symbol === activeSymbol ? "true" : undefined} onClick={() => changeSymbol(item.symbol)} key={item.symbol}><div><span><strong>{item.symbol}</strong><small>PERPETUAL</small></span></div><span>{formatPrice(item.last, item.pricePrecision)}</span><b className={item.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(item.change24hPct)}</b></button>) ?? Array.from({ length: 5 }).map((_, index) => <div className="watchlist-row is-loading" key={index}><div><i /><span /></div><span /><b /></div>)}</div>
                    </div>}

                    {panel === "orderbook" && <div className="context-empty-state">
                        <span className="context-state-icon"><Icon name="chart" size={21} /></span>
                        <strong>Depth view isn’t connected yet</strong>
                        <p>The current market API provides prices and candles, but no order-book feed. No depth values are fabricated here.</p>
                    </div>}

                    {panel === "strategies" && <div className="context-strategies">
                        <div className="strategy-sample-note"><span>ILLUSTRATIVE · NOT LIVE PERFORMANCE</span></div>
                        {STRATEGIES.map((strategy) => <div className="strategy-row" key={strategy.name}><span className="strategy-state is-running" aria-label="Sample strategy"><i /></span><div><strong>{strategy.name}</strong><span>{strategy.pairs}</span></div><svg className={strategy.down ? "negative" : "positive"} viewBox="0 0 64 28" aria-hidden="true"><polyline points={strategy.trend} /></svg><b className={strategy.down ? "negative" : "positive"}>{strategy.result}</b></div>)}
                        <button className="context-link" onClick={() => navigate("/backtests")}>Open backtesting <span aria-hidden="true">↗</span></button>
                    </div>}

                    {panel === "risk" && <div className="context-risk">
                        <div className="risk-account-state"><span className={paper.data?.enabled ? "is-online" : "is-offline"} /><span>{paper.data?.enabled ? "Paper account ready" : "Paper account unavailable"}</span></div>
                        <div className="risk-metrics">
                            <div><span>Equity</span><strong>{paper.data ? `$${formatPrice(paper.data.equity, 2)}` : "—"}</strong></div>
                            <div><span>Available balance</span><strong>{paper.data ? `$${formatPrice(paper.data.balance, 2)}` : "—"}</strong></div>
                            <div><span>Open positions</span><strong>{paper.data?.openPositions ?? "—"}</strong></div>
                            <div><span>Unrealized P&amp;L</span><strong className={(Number(paper.data?.unrealizedPnl ?? 0)) < 0 ? "negative" : "positive"}>{paper.data ? `$${formatPrice(paper.data.unrealizedPnl, 2)}` : "—"}</strong></div>
                        </div>
                        <div className="risk-notice"><strong>Risk limits</strong><span>Limit configuration isn’t exposed by the current API.</span></div>
                        <button className="context-primary-action" onClick={() => navigate("/paper")}>Review paper execution <Icon name="expand" size={14} /></button>
                    </div>}
                </div>
            </section>
            <section className="operational-card"><div><i className={operational ? "is-online" : "is-offline"} /><strong>Operational</strong></div><span>{operational ? "All systems online" : "Review system status"}</span><Icon name="pulse" size={21} /></section>
        </aside>
    </div>;
}
