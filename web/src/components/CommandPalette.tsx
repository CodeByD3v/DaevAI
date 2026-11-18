import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSymbols } from "@/api/hooks";
import { NAV } from "@/components/nav";
import { Icon } from "./Icon";

interface Item { id: string; label: string; hint: string; go: string }

/** Cmd/Ctrl+K. Two things only: pages and symbols. Arrow keys + Enter; Escape closes. */
export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
    const [q, setQ] = useState("");
    const [active, setActive] = useState(0);
    const input = useRef<HTMLInputElement>(null);
    const nav = useNavigate();
    const symbols = useSymbols().data?.rows ?? [];

    const items = useMemo<Item[]>(() => {
        const all: Item[] = [
            ...NAV.map((n) => ({ id: `p-${n.to}`, label: n.label, hint: "Page", go: n.to })),
            ...symbols.map((s) => ({ id: `s-${s.symbol}`, label: s.symbol, hint: "Symbol", go: `/market?symbol=${s.symbol}` })),
        ];
        const needle = q.trim().toLowerCase();
        return needle ? all.filter((i) => i.label.toLowerCase().includes(needle)) : all;
    }, [q, symbols]);

    useEffect(() => { if (open) { setQ(""); setActive(0); input.current?.focus(); } }, [open]);
    useEffect(() => { setActive(0); }, [q]);

    if (!open) return null;

    const choose = (i: Item | undefined) => { if (i) { nav(i.go); onClose(); } };
    const onKey = (e: React.KeyboardEvent) => {
        if (e.key === "Escape") onClose();
        else if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, items.length - 1)); }
        else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
        else if (e.key === "Enter") choose(items[active]);
    };

    return (
        <div className="fixed inset-0 z-50 grid place-items-start justify-items-center bg-black/60 px-4 pt-[12vh]" onMouseDown={onClose}>
            <div
                role="dialog" aria-modal="true" aria-label="Search pages and symbols"
                className="panel w-full max-w-xl p-3" onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey}
            >
                <div className="flex items-center gap-3 px-3">
                    <Icon name="search" className="text-muted" />
                    <input
                        ref={input} value={q} onChange={(e) => setQ(e.target.value)}
                        placeholder="Type a symbol or a page name"
                        aria-label="Search" className="h-12 w-full bg-transparent text-base text-ink outline-none placeholder:text-faint"
                    />
                </div>
                <ul className="mt-2 max-h-80 overflow-auto border-t border-line pt-2">
                    {items.length === 0 && <li className="px-3 py-4 text-sm text-muted">Nothing matches “{q}”.</li>}
                    {items.map((i, idx) => (
                        <li key={i.id}>
                            <button
                                onClick={() => choose(i)} onMouseEnter={() => setActive(idx)}
                                className={`flex min-h-11 w-full items-center justify-between rounded-2xl px-3 text-left ${idx === active ? "bg-panel-2" : ""}`}
                            >
                                <span className="text-ink">{i.label}</span>
                                <span className="text-sm text-faint">{i.hint}</span>
                            </button>
                        </li>
                    ))}
                </ul>
            </div>
        </div>
    );
}