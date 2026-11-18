import clsx from "clsx";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useEvents, useFreshness, useSystem } from "@/api/hooks";
import { formatClock } from "@/lib/format";
import { summarize } from "@/lib/status";
import { usePrefs } from "@/store/prefs";
import { CommandPalette } from "./CommandPalette";
import { ThemeToggle, TimezoneToggle } from "./Controls";
import { Icon } from "./Icon";
import { NAV } from "./nav";
import { StatusBadge } from "./StatusBadge";

function Logo() {
    return <span className="display text-3xl tracking-wide text-ink">DAEVAI</span>;
}

/** The ONE overall status area (sidebar). Everything else on the page gives detail. */
function SystemPill() {
    const tz = usePrefs((s) => s.tz);
    const sys = useSystem(), fresh = useFreshness(), ev = useEvents();
    const ready = sys.data && fresh.data && ev.data;
    const summary = ready ? summarize(sys.data!, fresh.data!.rows, ev.data!.items) : null;
    return (
        <div className="panel p-4">
            {!summary ? (
                <StatusBadge kind={sys.isError ? "unavailable" : "loading"} />
            ) : (
                <>
                    <StatusBadge kind={summary.level === "ok" ? "fresh" : "delayed"} label={summary.level === "ok" ? "All normal" : "Needs attention"} />
                    <p className="mt-1 text-sm text-muted">{sys.data ? formatClock(sys.data.asOfMs, tz) : ""}</p>
                </>
            )}
        </div>
    );
}

function EnvBadge({ env }: { env: string }) {
    // Read-only on purpose: the UI only SHOWS the environment, it can never switch it.
    const live = env === "live";
    return (
        <span
            className={clsx("pill inline-flex min-h-9 items-center gap-2 px-3.5 text-sm font-medium", live ? "border-down text-down" : "text-ink")}
            title="The environment the system is running in. This cannot be changed from here."
        >
            <Icon name="paper" size={16} className="text-muted" />
            {env.toUpperCase()}
        </span>
    );
}

function TopBar({ onSearch }: { onSearch: () => void }) {
    const { pathname } = useLocation();
    const tz = usePrefs((s) => s.tz);
    const sys = useSystem(), ev = useEvents();
    const page = NAV.find((n) => (n.to === "/" ? pathname === "/" : pathname.startsWith(n.to))) ?? NAV[0];
    const problems = ev.data?.items.filter((e) => e.severity === "problem").length ?? 0;
    const ageMs = sys.data ? Date.now() - sys.data.asOfMs : null;
    const fresh = ageMs !== null && ageMs < 30_000;

    return (
        <header className="flex flex-wrap items-start justify-between gap-4 px-1">
            <div className="min-w-0">
                <h1 className="display text-4xl leading-none text-ink">{page.title}</h1>
                <p className="mt-2 max-w-xl text-sm text-muted">{page.subtitle}</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
                <button onClick={onSearch} className="pill flex h-11 items-center gap-3 px-4 text-muted hover:text-ink" aria-label="Search pages and symbols (Ctrl K)">
                    <Icon name="search" size={18} />
                    <span className="hidden text-sm sm:inline">Search</span>
                    <kbd className="hidden rounded-md border border-line px-1.5 text-xs sm:inline">Ctrl K</kbd>
                </button>
                {sys.data && <EnvBadge env={sys.data.environment} />}
                {sys.data && (
                    <span className="hidden items-center gap-3 text-sm text-muted md:flex">
                        <StatusBadge kind={fresh ? "fresh" : sys.isError ? "unavailable" : "delayed"} />
                        Data as of {formatClock(sys.data.asOfMs, tz)}
                    </span>
                )}
                <TimezoneToggle />
                <ThemeToggle />
                <span className="pill relative grid h-11 w-11 place-items-center text-muted" title={problems ? `${problems} problem(s) in the event log` : "No problems"} role="img" aria-label={problems ? `${problems} problems` : "No problems"}>
                    <Icon name="bell" />
                    {problems > 0 && <span className="absolute right-2.5 top-2.5 h-2.5 w-2.5 rounded-full bg-down" />}
                </span>
            </div>
        </header>
    );
}

export function Layout() {
    const [palette, setPalette] = useState(false);
    const trigger = useRef<Element | null>(null);
    const theme = usePrefs((s) => s.theme);

    useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);

    useEffect(() => {
        const onKey = (e: KeyboardEvent) => {
            if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
                e.preventDefault();
                trigger.current = document.activeElement;
                setPalette((p) => !p);
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, []);

    const close = () => { setPalette(false); (trigger.current as HTMLElement | null)?.focus?.(); };
    const open = () => { trigger.current = document.activeElement; setPalette(true); };

    return (
        <div className="flex min-h-full">
            <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col justify-between border-r border-line p-5 lg:flex">
                <div>
                    <div className="mb-8 px-2 pt-2"><Logo /></div>
                    <nav aria-label="Main" className="flex flex-col gap-1">
                        {NAV.map((n) => (
                            <NavLink
                                key={n.to} to={n.to} end={n.to === "/"}
                                className={({ isActive }) => clsx(
                                    "flex min-h-12 items-center gap-3 rounded-2xl px-4 text-[15px] transition-colors",
                                    isActive ? "panel text-ink" : "text-muted hover:text-ink",
                                )}
                            >
                                <Icon name={n.icon} />
                                {n.label}
                            </NavLink>
                        ))}
                    </nav>
                </div>
                <SystemPill />
            </aside>

            <div className="min-w-0 flex-1 px-4 py-5 sm:px-8 sm:py-8">
                {/* On phones the sidebar becomes a scrolling row of labelled pills. */}
                <div className="mb-5 flex items-center justify-between lg:hidden"><Logo /></div>
                <nav aria-label="Main (mobile)" className="-mx-4 mb-5 flex gap-2 overflow-x-auto px-4 pb-1 lg:hidden">
                    {NAV.map((n) => (
                        <NavLink
                            key={n.to} to={n.to} end={n.to === "/"}
                            className={({ isActive }) => clsx("pill min-h-11 shrink-0 px-4 py-2 text-sm", isActive ? "bg-accent text-accent-ink" : "text-muted")}
                        >
                            {n.label}
                        </NavLink>
                    ))}
                </nav>
                <TopBar onSearch={open} />
                <main className="mt-8"><Outlet /></main>
            </div>
            <CommandPalette open={palette} onClose={close} />
        </div>
    );
}