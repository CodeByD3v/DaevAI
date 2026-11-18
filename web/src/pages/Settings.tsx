import { DetailToggle, ThemeToggle, TimezoneToggle } from "@/components/Controls";
import { Panel } from "@/components/Panel";
import { MOCK } from "@/lib/config";

function Row({ title, hint, children }: { title: string; hint: string; children: React.ReactNode }) {
    return (
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-line py-4 last:border-0">
            <div><p className="text-ink">{title}</p><p className="text-sm text-muted">{hint}</p></div>
            {children}
        </div>
    );
}

export function Settings() {
    return (
        <div className="grid gap-5 lg:grid-cols-2">
            <Panel title="Display" icon="settings">
                <Row title="Time zone" hint="How clock times are shown."><TimezoneToggle /></Row>
                <Row title="Theme" hint="Dark is easier on the eyes for long sessions."><ThemeToggle /></Row>
                <Row title="Amount of detail" hint="Simple shows the headline numbers. Detailed adds the extra panels."><DetailToggle /></Row>
            </Panel>
            <Panel title="About" icon="info">
                <dl className="space-y-3 text-sm">
                    <div className="flex justify-between"><dt className="text-muted">Data source</dt><dd className="text-ink">{MOCK ? "Sample data (no backend)" : "Live API"}</dd></div>
                    <div className="flex justify-between"><dt className="text-muted">Access</dt><dd className="text-ink">Read-only</dd></div>
                </dl>
                <p className="mt-4 text-sm text-muted">Preferences are stored only in this browser. Nothing sensitive is ever saved here.</p>
            </Panel>
        </div>
    );
}