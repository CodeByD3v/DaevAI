import { Link } from "react-router-dom";
import { useEvents, useFreshness, usePaperAccount, useSymbols, useSystem } from "@/api/hooks";
import type { Severity } from "@/api/types";
import { DetailToggle } from "@/components/Controls";
import { EmptyState, ErrorState, Panel, Skeleton } from "@/components/Panel";
import { Ring } from "@/components/Ring";
import { Sparkline } from "@/components/Sparkline";
import { StatusBadge } from "@/components/StatusBadge";
import {
    formatAge, formatBytes, formatClock, formatDuration, formatPct, formatUsd,
} from "@/lib/format";
import { freshnessKind, summarize, type StatusKind } from "@/lib/status";
import { usePrefs } from "@/store/prefs";

const SEVERITY_KIND: Record<Severity, StatusKind> = { info: "fresh", warning: "delayed", problem: "problem" };
const SEVERITY_WORD: Record<Severity, string> = { info: "OK", warning: "Warning", problem: "Problem" };

function Headline() {
    const sys = useSystem(), fresh = useFreshness(), ev = useEvents();
    if (sys.isError) return <Panel><ErrorState message={(sys.error as Error).message} onRetry={() => sys.refetch()} /></Panel>;
    if (!sys.data || !fresh.data || !ev.data) return <Panel><Skeleton className="h-16 w-2/3" /></Panel>;
    const s = summarize(sys.data, fresh.data.rows, ev.data.items);
    return (
        <Panel>
            <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                    <StatusBadge kind={s.level === "ok" ? "fresh" : "delayed"} label={s.level === "ok" ? "All good" : "Needs attention"} />
                    <p className="mt-2 text-3xl font-semibold text-ink">{s.sentence}</p>
                    {s.items.length > 0 && (
                        <ul className="mt-3 list-disc space-y-1 pl-5 text-muted">
                            {s.items.map((i) => <li key={i}>{i}</li>)}
                        </ul>
                    )}
                </div>
                <DetailToggle />
            </div>
        </Panel>
    );
}

function HealthTiles() {
    const tz = usePrefs((s) => s.tz);
    const sys = useSystem(), fresh = useFreshness();
    if (!sys.data || !fresh.data) return <Skeleton className="h-28 w-full" />;
    const d = sys.data;
    const worst = fresh.data.rows.map(freshnessKind).reduce<StatusKind>((w, k) => (k === "problem" || (k === "delayed" && w === "fresh") ? k : w), "fresh");
    const m = d.machine;
    return (
        <div className="grid gap-4 md:grid-cols-3">
            <Panel title="Data collector" icon="database">
                <StatusBadge kind={d.collector.state === "active" ? "fresh" : "problem"} label={d.collector.state === "active" ? "Running" : "Stopped"} />
                <p className="mt-2 text-sm text-muted">Last heartbeat {formatAge(Date.now() - d.collector.lastHeartbeatMs)} · up {formatDuration(Date.now() - d.collector.sinceMs)}</p>
                <p className="text-sm text-muted">Last check {formatClock(d.asOfMs, tz)}</p>
            </Panel>
            <Panel title="Market data" icon="health">
                <StatusBadge kind={worst} />
                <p className="mt-2 text-sm text-muted">
                    {worst === "fresh" ? "All timeframes are up to date." : "At least one timeframe is behind. See the list below."}
                </p>
            </Panel>
            <Panel title="Server" icon="server">
                <StatusBadge kind={m.swapUsedMb > 500 || m.diskUsedGb / m.diskTotalGb > 0.85 ? "delayed" : "fresh"} label={m.swapUsedMb > 500 || m.diskUsedGb / m.diskTotalGb > 0.85 ? "Getting full" : "Healthy"} />
                <p className="mt-2 text-sm text-muted">Database {formatBytes(d.db.sizeBytes)} · swap {m.swapUsedMb} MB</p>
            </Panel>
        </div>
    );
}

function Freshness() {
    const f = useFreshness();
    return (
        <Panel title="How fresh is the market data?" icon="clock" right={<span className="text-sm text-muted">Time since each candle closed</span>}>
            {f.isError ? <ErrorState message={(f.error as Error).message} onRetry={() => f.refetch()} /> : !f.data ? <Skeleton className="h-20 w-full" /> : (
                <ul className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                    {f.data.rows.map((r) => (
                        <li key={r.timeframe} className="rounded-2xl border border-line p-3">
                            <p className="text-lg font-semibold text-ink">{r.timeframe}</p>
                            <p className="text-sm text-muted">{formatAge(r.lagMs)}</p>
                            <StatusBadge kind={freshnessKind(r)} className="mt-1" />
                        </li>
                    ))}
                </ul>
            )}
        </Panel>
    );
}

function PaperCard() {
    const p = usePaperAccount();
    return (
        <Panel title="Paper account" icon="wallet" right={<Link to="/paper" className="text-sm text-muted underline-offset-4 hover:text-ink hover:underline">Open</Link>}>
            {p.isError ? <ErrorState message={(p.error as Error).message} onRetry={() => p.refetch()} /> : !p.data ? <Skeleton className="h-28 w-full" /> : !p.data.enabled ? (
                <EmptyState title="Paper trading is off" hint="Turn it on in the server settings (PAPER_TRADING_ENABLED). See docs/PAPER_TRADING.md." />
            ) : (
                <>
                    <div className="flex items-end justify-between gap-4">
                        <div>
                            <p className="text-3xl font-semibold text-ink">{formatUsd(p.data.equity)}</p>
                            <p className={p.data.change24hPct > 0 ? "text-up" : p.data.change24hPct < 0 ? "text-down" : "text-muted"}>
                                {formatPct(p.data.change24hPct)} in the last 24 hours
                            </p>
                        </div>
                        <Sparkline values={p.data.equityHistory} className="h-10 w-32 text-muted" />
                    </div>
                    <dl className="mt-5 grid grid-cols-2 gap-4 text-sm">
                        <div><dt className="text-muted">Open positions</dt><dd className="text-xl font-semibold text-ink">{p.data.openPositions}</dd></div>
                        <div><dt className="text-muted">Last signal</dt><dd className="text-xl font-semibold text-ink">{p.data.lastSignalMs ? formatAge(Date.now() - p.data.lastSignalMs) : "None yet"}</dd></div>
                    </dl>
                    {p.data.openPositions === 0 && <p className="mt-4 text-sm text-muted">No trades yet. The strategy only trades when a signal appears.</p>}
                </>
            )}
        </Panel>
    );
}

function Resources() {
    const s = useSystem();
    return (
        <Panel title="Server resources" icon="server">
            {!s.data ? <Skeleton className="h-28 w-full" /> : (() => {
                const m = s.data.machine;
                const mem = (m.memUsedMb / m.memTotalMb) * 100, disk = (m.diskUsedGb / m.diskTotalGb) * 100, swap = (m.swapUsedMb / m.swapTotalMb) * 100;
                return (
                    <div className="grid grid-cols-3 gap-2">
                        <Ring pct={mem} label={`${mem.toFixed(0)}%`} sub={`Memory ${m.memUsedMb} / ${m.memTotalMb} MB`} />
                        <Ring pct={disk} label={`${disk.toFixed(0)}%`} sub={`Disk ${m.diskUsedGb} / ${m.diskTotalGb} GB`} />
                        <Ring pct={swap} label={`${swap.toFixed(0)}%`} sub={`Swap ${m.swapUsedMb} MB`} />
                    </div>
                );
            })()}
        </Panel>
    );
}

function Events() {
    const e = useEvents();
    const tz = usePrefs((s) => s.tz);
    return (
        <Panel title="Recent events" icon="list">
            {e.isError ? <ErrorState message={(e.error as Error).message} onRetry={() => e.refetch()} /> : !e.data ? <Skeleton className="h-32 w-full" /> : e.data.items.length === 0 ? (
                <EmptyState title="Nothing to report" hint="Events appear here as the system runs." />
            ) : (
                <ul className="divide-y divide-line">
                    {e.data.items.slice(0, 5).map((i) => (
                        <li key={i.tsMs} className="flex items-start gap-3 py-3">
                            <span className="w-20 shrink-0 text-sm text-muted">{formatClock(i.tsMs, tz).slice(0, 8)}</span>
                            <span className="flex-1 text-ink">{i.text}</span>
                            <StatusBadge kind={SEVERITY_KIND[i.severity]} label={SEVERITY_WORD[i.severity]} />
                        </li>
                    ))}
                </ul>
            )}
        </Panel>
    );
}

function Snapshot() {
    const s = useSymbols();
    return (
        <Panel title="Market snapshot" icon="market" right={<span className="text-sm text-muted">Last price · 24 h change</span>}>
            {!s.data ? <Skeleton className="h-32 w-full" /> : (
                <ul className="divide-y divide-line">
                    {s.data.rows.slice(0, 5).map((r) => (
                        <li key={r.symbol}>
                            <Link to={`/market?symbol=${r.symbol}`} className="flex min-h-12 items-center justify-between hover:text-ink">
                                <span className="text-ink">{r.symbol}</span>
                                <span className="flex items-center gap-4">
                                    <span>{formatUsd(r.last, r.pricePrecision)}</span>
                                    <span className={r.change24hPct >= 0 ? "text-up" : "text-down"}>{r.change24hPct >= 0 ? "▲" : "▼"} {formatPct(r.change24hPct)}</span>
                                </span>
                            </Link>
                        </li>
                    ))}
                </ul>
            )}
        </Panel>
    );
}

/** Detailed mode only: backfill progress and a pointer to the full data page. */
function Backfill() {
    const s = useSystem();
    if (!s.data?.backfill.running) return null;
    const b = s.data.backfill;
    return (
        <Panel title="History download in progress" icon="database">
            <p className="text-ink">Now loading: {b.stage}</p>
            <div className="mt-3 h-2 rounded-full bg-line" role="progressbar" aria-valuenow={b.doneStages} aria-valuemax={b.totalStages} aria-label="Backfill progress">
                <div className="h-2 rounded-full bg-accent" style={{ width: `${(b.doneStages / b.totalStages) * 100}%` }} />
            </div>
            <p className="mt-2 text-sm text-muted">{b.doneStages} of {b.totalStages} steps done. Live collection keeps running meanwhile.</p>
        </Panel>
    );
}

export function Overview() {
    const detail = usePrefs((s) => s.detail);
    return (
        <div className="flex flex-col gap-5">
            <Headline />
            <HealthTiles />
            <Freshness />
            <div className="grid gap-5 xl:grid-cols-2"><PaperCard /><Resources /></div>
            <div className="grid gap-5 xl:grid-cols-2"><Events /><Snapshot /></div>
            {detail === "detailed" && <Backfill />}
        </div>
    );
}