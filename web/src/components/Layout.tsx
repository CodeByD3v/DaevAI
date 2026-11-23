import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useSymbols } from "@/api/hooks";
import { formatPct, formatPrice } from "@/lib/format";
import { usePrefs } from "@/store/prefs";
import { CommandPalette } from "./CommandPalette";
import { Icon } from "./Icon";
import { NAV } from "./nav";

const NAV_GROUPS = [
    { label: "MONITOR", items: NAV.slice(0, 2) },
    { label: "RESEARCH", items: NAV.slice(2, 5) },
    { label: "PAPER DESK", items: NAV.slice(5, 7) },
    { label: "PREFERENCES", items: NAV.slice(7) },
];

export function Layout() {
    const [palette, setPalette] = useState(false);
    const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
    const trigger = useRef<Element | null>(null);
    const location = useLocation();
    const page = NAV.find((n) => n.to === location.pathname) ?? NAV[0];
    const symbols = useSymbols().data?.rows ?? [];
    const theme = usePrefs((s) => s.theme);
    const setTheme = usePrefs((s) => s.setTheme);

    useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
    useEffect(() => {
        const toggleFullscreen = async () => {
            const tauriWindow = (window as Window & {
                __TAURI__?: {
                    window?: {
                        getCurrentWindow?: () => {
                            isFullscreen: () => Promise<boolean>;
                            setFullscreen: (fullscreen: boolean) => Promise<void>;
                        };
                    };
                };
            }).__TAURI__?.window?.getCurrentWindow?.();

            if (tauriWindow) {
                await tauriWindow.setFullscreen(!(await tauriWindow.isFullscreen()));
            } else if (document.fullscreenElement) {
                await document.exitFullscreen();
            } else {
                await document.documentElement.requestFullscreen();
            }
        };
        const onKey = (event: KeyboardEvent) => {
            if (event.key === "F11") {
                event.preventDefault();
                event.stopPropagation();
                void toggleFullscreen().catch(() => {});
            } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
                event.preventDefault(); event.stopPropagation(); trigger.current = document.activeElement; setPalette((value) => !value);
            } else if (((event.ctrlKey && !event.altKey) || (event.altKey && !event.ctrlKey)) && (event.code === "KeyB" || event.key.toLowerCase() === "b")) {
                event.preventDefault(); event.stopPropagation(); setSidebarCollapsed((collapsed) => !collapsed);
            }
        };
        document.addEventListener("keydown", onKey, true);
        return () => document.removeEventListener("keydown", onKey, true);
    }, []);
    const close = () => { setPalette(false); (trigger.current as HTMLElement | null)?.focus?.(); };
    const open = () => { trigger.current = document.activeElement; setPalette(true); };
    const toggleTheme = (event: React.MouseEvent<HTMLButtonElement>) => {
        const next = theme === "dark" ? "light" : "dark";
        const rect = event.currentTarget.getBoundingClientRect();
        const root = document.documentElement;
        root.style.setProperty("--theme-origin-x", `${rect.left + rect.width / 2}px`);
        root.style.setProperty("--theme-origin-y", `${rect.top + rect.height / 2}px`);
        const transitionDocument = document as Document & { startViewTransition?: (update: () => void) => unknown };
        if (transitionDocument.startViewTransition) transitionDocument.startViewTransition(() => setTheme(next));
        else setTheme(next);
    };

    return <div className={`terminal-app ${sidebarCollapsed ? "sidebar-collapsed" : "sidebar-expanded"}`}>
        <aside className="terminal-sidebar">
            <div className="terminal-brand">DAEVAI<span /></div>
            <nav className="terminal-nav" aria-label="Primary navigation">
                {NAV_GROUPS.map((group) => <div className="terminal-nav-group" key={group.label}>
                    <span className="terminal-nav-group-label">{group.label}</span>
                    {group.items.map((item) => <NavLink key={`${item.to}-${item.label}`} to={item.to} end={item.to === "/"} className={({ isActive }) => `terminal-nav-link ${isActive ? "is-active" : ""}`}>
                        <Icon name={item.icon} size={21} /><span>{item.label}</span>
                    </NavLink>)}
                </div>)}
            </nav>
            <div className="terminal-sidebar-footer"><div className="sidebar-speckles" /></div>
        </aside>
        <div className="terminal-main">
            <header className={`terminal-header ${location.pathname === "/" ? "is-overview" : ""}`}>
                <div className="terminal-page-title">{location.pathname !== "/" && <h1>{page.title}</h1>}</div>
                <div className="market-ticker" aria-label="Live market prices">
                    {symbols.length > 0 && <div className="market-ticker-track">{[0, 1].map((copy) => <div className="market-ticker-group" key={copy} aria-hidden={copy === 1}>{symbols.map((item) => <span className="market-ticker-item" key={`${copy}-${item.symbol}`}><b>{item.symbol}</b><span>{formatPrice(item.last, item.pricePrecision)}</span><strong className={item.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(item.change24hPct)}</strong></span>)}</div>)}</div>}
                </div>
                <div className="terminal-actions"><button className="terminal-orb" onClick={open} aria-label="Search symbols and strategies" title="Search (Ctrl K)"><Icon name="search" size={20} /></button><button className="terminal-orb notification-action has-notice" aria-label="Notifications"><Icon name="bell" size={19} /></button><Link className="terminal-orb settings-action" to="/settings" aria-label="Settings" title="Settings"><Icon name="settings" size={20} /></Link><button className="terminal-orb theme-action" onClick={toggleTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`} title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}><Icon name={theme === "dark" ? "sun" : "moon"} size={20} /></button></div>
            </header>
            <main className="terminal-content"><Outlet /></main>
        </div>
        <CommandPalette open={palette} onClose={close} />
    </div>;
}
