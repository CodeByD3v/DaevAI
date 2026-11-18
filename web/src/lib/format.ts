/** Number and time formatting. All money/price strings arrive from the API as decimal STRINGS. */

const dash = "—";

/** Price with a fixed number of decimals (use the symbol's tick precision). */
export function formatPrice(value: string | number | null | undefined, decimals = 2): string {
    if (value === null || value === undefined || value === "") return dash;
    const n = Number(value);
    if (!Number.isFinite(n)) return dash;
    return n.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

/** "+8.74%" / "-0.23%": explicit sign, two decimals, and always a % so the unit is clear. */
export function formatPct(value: number | null | undefined, decimals = 2): string {
    if (value === null || value === undefined || !Number.isFinite(value)) return dash;
    const sign = value > 0 ? "+" : value < 0 ? "-" : "";
    return `${sign}${Math.abs(value).toFixed(decimals)}%`;
}

export function formatUsd(value: string | number | null | undefined, decimals = 2): string {
    const p = formatPrice(value, decimals);
    return p === dash ? dash : `$${p}`;
}

export function formatBytes(bytes: number): string {
    const gb = bytes / 1024 ** 3;
    return gb >= 1 ? `${gb.toFixed(0)} GB` : `${(bytes / 1024 ** 2).toFixed(0)} MB`;
}

/** "12 s ago", "3 min ago", "2 h ago", "4 d ago". */
export function formatAge(ms: number): string {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return `${s} s ago`;
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 48) return `${h} h ago`;
    return `${Math.round(h / 24)} d ago`;
}

export function formatDuration(ms: number): string {
    const totalMin = Math.floor(ms / 60_000);
    const d = Math.floor(totalMin / 1440);
    const h = Math.floor((totalMin % 1440) / 60);
    const m = totalMin % 60;
    if (d > 0) return `${d}d ${h}h`;
    if (h > 0) return `${h}h ${m}m`;
    return `${m}m`;
}

export type Tz = "UTC" | "IST";
const TZ_ID: Record<Tz, string> = { UTC: "UTC", IST: "Asia/Kolkata" };

/** Clock time, e.g. "16:42:18 UTC". The API sends UTC epoch milliseconds. */
export function formatClock(ms: number, tz: Tz): string {
    const t = new Date(ms).toLocaleTimeString("en-GB", { timeZone: TZ_ID[tz], hour12: false });
    return `${t} ${tz}`;
}

export function formatDateTime(ms: number, tz: Tz): string {
    const d = new Date(ms).toLocaleDateString("en-GB", { timeZone: TZ_ID[tz], day: "2-digit", month: "short" });
    return `${d} ${formatClock(ms, tz)}`;
}