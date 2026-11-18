import type { IconName } from "./Icon";

/** The whole navigation: 8 items, each with a text label (docs/FRONTEND.md §20). */
export const NAV: { to: string; label: string; icon: IconName; title: string; subtitle: string }[] = [
    { to: "/", label: "Overview", icon: "overview", title: "Overview", subtitle: "Is everything working? A quick look at health, data and the paper account." },
    { to: "/data-health", label: "Data health", icon: "health", title: "Data health", subtitle: "Is the collected market data complete and up to date?" },
    { to: "/market", label: "Market", icon: "market", title: "Market", subtitle: "Prices and charts from the data we collect." },
    { to: "/backtests", label: "Backtests", icon: "backtests", title: "Backtests", subtitle: "How a strategy would have done on past data." },
    { to: "/paper", label: "Paper trading", icon: "paper", title: "Paper trading", subtitle: "A practice account that trades live prices with no real money." },
    { to: "/risk", label: "Risk", icon: "risk", title: "Risk", subtitle: "Limits and how much of them is being used." },
    { to: "/models", label: "Models", icon: "models", title: "Models", subtitle: "Which prediction models exist and what they actually do." },
    { to: "/settings", label: "Settings", icon: "settings", title: "Settings", subtitle: "How this dashboard looks and behaves." },
];