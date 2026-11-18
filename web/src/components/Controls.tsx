import clsx from "clsx";
import { usePrefs } from "@/store/prefs";
import { Icon } from "./Icon";

/** A small segmented switch, e.g. UTC | IST. */
export function Segmented<T extends string>({
    value, options, onChange, label,
}: { value: T; options: { value: T; text: string }[]; onChange: (v: T) => void; label: string }) {
    return (
        <div role="group" aria-label={label} className="pill inline-flex p-1">
            {options.map((o) => (
                <button
                    key={o.value}
                    onClick={() => onChange(o.value)}
                    aria-pressed={value === o.value}
                    className={clsx(
                        "min-h-9 rounded-full px-3.5 text-sm font-medium transition-colors",
                        value === o.value ? "bg-accent text-accent-ink" : "text-muted hover:text-ink",
                    )}
                >
                    {o.text}
                </button>
            ))}
        </div>
    );
}

export function TimezoneToggle() {
    const { tz, setTz } = usePrefs();
    return (
        <Segmented label="Time zone" value={tz} onChange={setTz} options={[{ value: "UTC", text: "UTC" }, { value: "IST", text: "IST" }]} />
    );
}

export function DetailToggle() {
    const { detail, setDetail } = usePrefs();
    return (
        <Segmented
            label="Amount of detail" value={detail} onChange={setDetail}
            options={[{ value: "simple", text: "Simple" }, { value: "detailed", text: "Detailed" }]}
        />
    );
}

export function ThemeToggle() {
    const { theme, setTheme } = usePrefs();
    const next = theme === "dark" ? "light" : "dark";
    return (
        <button
            onClick={() => setTheme(next)}
            aria-label={`Switch to ${next} theme`}
            title={`Switch to ${next} theme`}
            className="pill grid h-11 w-11 place-items-center text-muted hover:text-ink"
        >
            <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
    );
}