/** Circular gauge with the value as TEXT in the middle (so it is readable without the colour). */
export function Ring({ pct, label, sub, tone = "text-ink" }: { pct: number; label: string; sub: string; tone?: string }) {
    const r = 34, c = 2 * Math.PI * r;
    const v = Math.max(0, Math.min(100, pct));
    return (
        <div className="flex flex-col items-center gap-2 text-center">
            <div className="relative h-24 w-24">
                <svg viewBox="0 0 80 80" className="h-24 w-24 -rotate-90" aria-hidden="true">
                    <circle cx="40" cy="40" r={r} fill="none" stroke="var(--line)" strokeWidth="6" />
                    <circle
                        cx="40" cy="40" r={r} fill="none" stroke="currentColor" strokeWidth="6" strokeLinecap="round"
                        strokeDasharray={`${(v / 100) * c} ${c}`} className={tone}
                    />
                </svg>
                <span className="absolute inset-0 grid place-items-center text-lg font-semibold">{label}</span>
            </div>
            <span className="text-sm text-muted">{sub}</span>
        </div>
    );
}