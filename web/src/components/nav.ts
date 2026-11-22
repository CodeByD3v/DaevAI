import type { IconName } from "./Icon";

/** The whole navigation: 8 items, each with a text label (docs/FRONTEND.md §20). */
export const NAV: { to: string; label: string; icon: IconName; title: string; subtitle: string }[] = [
    { to: "/", label: "Overview", icon: "overview", title: "Overview", subtitle: "Markets, opportunities and active strategies at a glance." },
    { to: "/market", label: "Market Scanner", icon: "market", title: "Market Scanner", subtitle: "Prices and charts from the data we collect." },
    { to: "/data-health", label: "Market Analysis", icon: "chart", title: "Market Analysis", subtitle: "Is the collected market data complete and up to date?" },
    { to: "/models", label: "Research Lab", icon: "flask", title: "Research Lab", subtitle: "Which prediction models exist and what they actually do." },
    { to: "/backtests", label: "Backtesting", icon: "backtests", title: "Backtesting", subtitle: "How a strategy would have done on past data." },
    { to: "/paper", label: "Execution", icon: "bolt", title: "Execution", subtitle: "A practice account that trades live prices with no real money." },
    { to: "/risk", label: "Strategy Builder", icon: "network", title: "Strategy Builder", subtitle: "Limits and how much of them is being used." },
    { to: "/settings", label: "Settings", icon: "settings", title: "Settings", subtitle: "Theme, time zone and dashboard display preferences." },
];
