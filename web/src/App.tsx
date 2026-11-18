import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "@/components/Layout";
import { Market } from "@/pages/Market";
import { Overview } from "@/pages/Overview";
import { Planned } from "@/pages/Planned";
import { Settings } from "@/pages/Settings";

export function App() {
    return (
        <Routes>
            <Route element={<Layout />}>
                <Route index element={<Overview />} />
                <Route path="market" element={<Market />} />
                <Route path="settings" element={<Settings />} />
                <Route path="data-health" element={<Planned phase="F1" endpoints={["/data/runs", "/data/freshness", "/data/gaps", "/data/coverage", "/data/tables", "/data/backfill"]}
                    what={["Collector runs and heartbeat", "Freshness per timeframe", "Stream gaps and missing candles", "Storage and backfill progress"]} />} />
                <Route path="backtests" element={<Planned phase="F3" endpoints={["/backtests", "/backtests/{id}", "/backtests/{id}/equity", "/backtests/{id}/trades"]}
                    what={["Result card per run with the costs verdict", "Equity curve next to buy-and-hold", "Every assumption the run used", "Trades table"]} />} />
                <Route path="paper" element={<Planned phase="F4" endpoints={["/paper/account", "/paper/positions", "/paper/signals", "/paper/outcomes", "/paper/funnel"]}
                    what={["Equity and open positions", "Why signals did or did not become trades", "Outcomes with where each verdict came from"]} />} />
                <Route path="risk" element={<Planned phase="F5" endpoints={["/risk/limits", "/risk/exposure"]}
                    what={["Configured limits and how much is used", "Exposure by symbol", "Breach history"]} />} />
                <Route path="models" element={<Planned phase="F7" endpoints={["/models"]}
                    what={["Each model: loaded, inactive or fallback", "Whether it actually contributes to decisions", "Validation record"]} />} />
                <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
        </Routes>
    );
}