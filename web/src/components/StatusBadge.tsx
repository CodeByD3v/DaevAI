import clsx from "clsx";
import { STATUS_HELP, STATUS_LABEL, type StatusKind } from "@/lib/status";

/** Shape + word + colour: a state is never shown by colour alone. */
const SHAPE: Record<StatusKind, string> = {
    fresh: "●", delayed: "◐", cached: "○", loading: "…", unavailable: "△", off: "▮▮", setup: "⚙", problem: "▲",
};
const TONE: Record<StatusKind, string> = {
    fresh: "text-up", delayed: "text-warn", cached: "text-muted", loading: "text-muted",
    unavailable: "text-warn", off: "text-muted", setup: "text-info", problem: "text-down",
};

export function StatusBadge({ kind, label, className }: { kind: StatusKind; label?: string; className?: string }) {
    return (
        <span className={clsx("inline-flex items-center gap-1.5 text-sm font-medium", TONE[kind], className)} title={STATUS_HELP[kind]}>
            <span aria-hidden="true" className="text-[0.7em] leading-none">{SHAPE[kind]}</span>
            {label ?? STATUS_LABEL[kind]}
        </span>
    );
}