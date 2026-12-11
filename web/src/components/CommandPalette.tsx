import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSymbols } from "@/api/hooks";
import { NAV } from "@/components/nav";
import { Icon } from "./Icon";

interface Item { id: string; label: string; hint: string; go: string }

/** Cmd/Ctrl+K. Two things only: pages and symbols. Arrow keys + Enter; Escape closes. */
export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
    const [q, setQ] = useState("");
    const [active, setActive] = useState(0);
    const dialog = useRef<HTMLDialogElement>(null);
    const input = useRef<HTMLInputElement>(null);
    const selected = useRef<HTMLLIElement>(null);
    const nav = useNavigate();
    const symbols = useSymbols().data?.rows ?? [];
    const resultsId = "terminal-search-results";

    const needle = q.trim().toLowerCase();
    const items: Item[] = [
        ...NAV.map((n) => ({ id: `p-${n.to}`, label: n.label, hint: "Page", go: n.to })),
        ...symbols.map((s) => ({ id: `s-${s.symbol}`, label: s.symbol, hint: "Symbol", go: `/market?symbol=${s.symbol}` })),
    ].filter((item) => item.label.toLowerCase().includes(needle));

    useEffect(() => {
        const element = dialog.current;
        if (!element) return;
        if (open) {
            setQ("");
            setActive(0);
            if (!element.open) element.showModal();
            input.current?.focus();
        } else if (element.open) {
            element.close();
        }
    }, [open]);

    useEffect(() => {
        if (open) selected.current?.scrollIntoView({ block: "nearest" });
    }, [active, open, q]);

    const choose = (i: Item | undefined) => { if (i) { nav(i.go); onClose(); } };
    const onKey = (event: React.KeyboardEvent<HTMLInputElement>) => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            const step = event.key === "ArrowDown" ? 1 : -1;
            setActive((index) => Math.max(0, Math.min(index + step, items.length - 1)));
        } else if (event.key === "Enter") {
            choose(items[active]);
        }
    };

    return (
        <dialog id="terminal-search" ref={dialog} className="terminal-search-dialog" aria-label="Search pages and symbols"
            onCancel={(event) => { event.preventDefault(); onClose(); }}
            onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
            <div className="terminal-search-field">
                <Icon name="search" />
                <input ref={input} type="text" role="combobox" aria-label="Search pages and symbols"
                    aria-expanded={open} aria-controls={resultsId} aria-autocomplete="list"
                    aria-activedescendant={items[active] ? `${resultsId}-${active}` : undefined}
                    value={q} onChange={(event) => { setQ(event.target.value); setActive(0); }} onKeyDown={onKey}
                    placeholder="Search pages or symbols" />
                <button type="button" onClick={onClose} aria-label="Close search"><kbd>Esc</kbd></button>
            </div>
            <div className="terminal-search-results">
                {items.length === 0 && <p role="status">Nothing matches “{q}”.</p>}
                <ul id={resultsId} role="listbox" aria-label="Search results">
                    {items.map((item, index) => (
                        <li key={item.id} id={`${resultsId}-${index}`} role="option" aria-selected={index === active}
                            ref={index === active ? selected : null} onPointerMove={() => setActive(index)} onClick={() => choose(item)}>
                            <span>{item.label}</span><span>{item.hint}</span>
                        </li>
                    ))}
                </ul>
            </div>
        </dialog>
    );
}
