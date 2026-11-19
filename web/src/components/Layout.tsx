import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useSymbols } from "@/api/hooks";
import { formatPct, formatPrice } from "@/lib/format";
import { CommandPalette } from "./CommandPalette";
import { Icon } from "./Icon";
import { NAV } from "./nav";

export function Layout() {
    const [palette, setPalette] = useState(false);
    const trigger = useRef<Element | null>(null);
    const location = useLocation();
    const page = NAV.find((n) => n.to === location.pathname) ?? NAV[0];
    const symbols = useSymbols().data?.rows ?? [];

    useEffect(() => { document.documentElement.dataset.theme = "dark"; }, []);
    useEffect(() => {
        const onKey = (event: KeyboardEvent) => {
            if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
                event.preventDefault(); trigger.current = document.activeElement; setPalette((value) => !value);
            }
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, []);
    const close = () => { setPalette(false); (trigger.current as HTMLElement | null)?.focus?.(); };
    const open = () => { trigger.current = document.activeElement; setPalette(true); };

    return <div className="terminal-app">
        <aside className="terminal-sidebar">
            <div className="terminal-brand">DAEVAI<span /></div>
            <nav className="terminal-nav" aria-label="Primary navigation">
                {NAV.map((item) => <NavLink key={`${item.to}-${item.label}`} to={item.to} end={item.to === "/"} className={({ isActive }) => `terminal-nav-link ${isActive ? "is-active" : ""}`}>
                    <Icon name={item.icon} size={24} /><span>{item.label}</span>
                </NavLink>)}
            </nav>
            <div className="terminal-sidebar-footer"><div className="sidebar-speckles" /></div>
        </aside>
        <div className="terminal-main">
            <header className={`terminal-header ${location.pathname === "/" ? "is-overview" : ""}`}>
                <div className="terminal-page-title">{location.pathname !== "/" && <h1>{page.title}</h1>}</div>
                <div className="market-ticker" aria-label="Live market prices">
                    {symbols.length > 0 && <div className="market-ticker-track">{[0, 1].map((copy) => <div className="market-ticker-group" key={copy} aria-hidden={copy === 1}>{symbols.map((item) => <span className="market-ticker-item" key={`${copy}-${item.symbol}`}><b>{item.symbol}</b><span>{formatPrice(item.last, item.pricePrecision)}</span><strong className={item.change24hPct >= 0 ? "positive" : "negative"}>{formatPct(item.change24hPct)}</strong></span>)}</div>)}</div>}
                </div>
                <div className="terminal-actions"><button className="terminal-orb" onClick={open} aria-label="Search symbols and strategies" title="Search (Ctrl K)"><Icon name="search" size={20} /></button><button className="terminal-orb has-notice" aria-label="Notifications"><Icon name="bell" size={19} /></button><button className="terminal-orb" aria-label="Settings"><Icon name="settings" size={20} /></button><div className="terminal-avatar">RJ</div></div>
            </header>
            <main className="terminal-content"><Outlet /></main>
        </div>
        <CommandPalette open={palette} onClose={close} />
    </div>;
}
