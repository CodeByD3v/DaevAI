import { Panel } from "@/components/Panel";

/** Placeholder for a page that is specified but not built yet. Says what will be here and where the data comes from. */
export function Planned({ what, endpoints, phase }: { what: string[]; endpoints: string[]; phase: string }) {
    return (
        <div className="grid gap-5 lg:grid-cols-2">
            <Panel title="What this page will show" icon="info">
                <ul className="list-disc space-y-2 pl-5 text-ink">{what.map((w) => <li key={w}>{w}</li>)}</ul>
            </Panel>
            <Panel title="Where the data comes from" icon="database">
                <ul className="space-y-1 font-mono text-sm text-muted">{endpoints.map((e) => <li key={e}>GET /api/v1{e}</li>)}</ul>
                <p className="mt-4 text-sm text-muted">Build phase: {phase} (see docs/FRONTEND.md §15).</p>
            </Panel>
        </div>
    );
}