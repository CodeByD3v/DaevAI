import clsx from "clsx";
import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export function Panel({
    title, icon, right, children, className,
}: { title?: string; icon?: IconName; right?: ReactNode; children: ReactNode; className?: string }) {
    return (
        <section className={clsx("panel p-5 sm:p-6", className)}>
            {(title || right) && (
                <header className="mb-4 flex items-center justify-between gap-3">
                    <h2 className="flex items-center gap-2.5 text-base font-medium text-ink">
                        {icon && <Icon name={icon} size={20} className="text-muted" />}
                        {title}
                    </h2>
                    {right}
                </header>
            )}
            {children}
        </section>
    );
}

export function Skeleton({ className }: { className?: string }) {
    return <div className={clsx("animate-pulse rounded-xl bg-line", className)} />;
}

/** Shown when a request fails: says what happened and offers a retry (never a blank panel). */
export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
    return (
        <div className="rounded-2xl border border-line p-4 text-sm">
            <p className="text-down">▲ {message}</p>
            {onRetry && (
                <button onClick={onRetry} className="mt-3 min-h-11 rounded-full border border-line-strong px-4 text-ink hover:bg-panel-2">
                    Try again
                </button>
            )}
        </div>
    );
}

export function EmptyState({ title, hint }: { title: string; hint: string }) {
    return (
        <div className="py-6 text-center">
            <p className="text-ink">{title}</p>
            <p className="mt-1 text-sm text-muted">{hint}</p>
        </div>
    );
}