/** A small set of stroke icons (24x24). Always decorative: the visible text label carries the meaning. */
const PATHS = {
    overview: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
    health: "M3 12h4l3-8 4 16 3-8h4",
    market: "M5 20V10M12 20V4M19 20v-7",
    backtests: "M12 3 3 8l9 5 9-5-9-5zM3 13l9 5 9-5",
    paper: "M4 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4zM4 7l12-3v3M16 14h2",
    risk: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z",
    models: "M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3zM12 12l8-4.5M12 12v9M12 12 4 7.5",
    settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06-1.5 2.6-.08-.03a1.65 1.65 0 0 0-1.78.33l-.06.06h-3l-.03-.08a1.65 1.65 0 0 0-1.28-1.18l-.08-.01-1.5-2.6.06-.06A1.65 1.65 0 0 0 10 14l-.08.03-2.6-1.5.03-.08a1.65 1.65 0 0 0-.33-1.78l-.06-.06 1.5-2.6.08.03a1.65 1.65 0 0 0 1.78-.33l.06-.06h3l.03.08a1.65 1.65 0 0 0 1.28 1.18l.08.01 1.5 2.6-.06.06A1.65 1.65 0 0 0 19.4 15z",
    search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3",
    bell: "M6 16V11a6 6 0 1 1 12 0v5l2 2H4l2-2zM10 21h4",
    sun: "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 1v3M12 20v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M1 12h3M20 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1",
    moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
    database: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    server: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
    wallet: "M3 7a2 2 0 0 1 2-2h13v4M3 7v11a2 2 0 0 0 2 2h15V9H5a2 2 0 0 1-2-2zM16 14h2",
    list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
    info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01",
    pulse: "M3 12h4l2-6 4 12 3-8 2 2h3",
    chart: "M4 20V10M12 20V4M20 20v-7M2 20h20",
    flask: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3M8 15h8",
    bolt: "m13 2-9 12h7l-1 8 10-13h-7z",
    network: "M6 5h3v3H6zM15 5h3v3h-3zM10.5 16h3v3h-3zM9 6.5h6M7.5 8v5l4.5 3M16.5 8v5L12 16",
    pie: "M12 3v9h9A9 9 0 1 1 12 3zM15 3.5A8.5 8.5 0 0 1 20.5 9H15z",
    plus: "M12 5v14M5 12h14",
    link: "M10 13a5 5 0 0 0 7.1.1l2-2a5 5 0 0 0-7.1-7.1l-1.1 1.1M14 11a5 5 0 0 0-7.1-.1l-2 2a5 5 0 1 0 7.1 7.1l1.1-1.1",
    expand: "M8 3H3v5M16 3h5v5M21 16v5h-5M3 16v5h5",
    collapse: "M8 3v5H3M16 3v5h5M21 16h-5v5M3 16h5v5",
    chevron: "m7 10 5 5 5-5",
    play: "m9 5 10 7-10 7z",
    pause: "M8 5v14M16 5v14",
    panel: "M4 4h16v16H4zM15 4v16M8 8h3M8 12h3M8 16h3",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 20, className }: { name: IconName; size?: number; className?: string }) {
    return (
        <svg
            width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={className}
        >
            <path d={PATHS[name]} />
        </svg>
    );
}
