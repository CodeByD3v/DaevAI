import { QueryClient, useQuery } from "@tanstack/react-query";
import { ApiError, getJson } from "./client";
import type {
    CandlesResponse, EventsResponse, FreshnessResponse, PaperAccount, SymbolsResponse, SystemStatus,
} from "./types";

/** Defaults from docs/FRONTEND.md §19.1: fresh 10 s, no retry on permanent 4xx, never refetch on focus. */
export const queryClient = new QueryClient({
    defaultOptions: {
        queries: {
            staleTime: 10_000,
            gcTime: 5 * 60_000,
            refetchOnWindowFocus: false,
            refetchIntervalInBackground: false, // stop polling in hidden tabs
            retry: (count, error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 1,
        },
    },
});

export const useSystem = () =>
    useQuery({ queryKey: ["system"], queryFn: () => getJson<SystemStatus>("/system"), refetchInterval: 5_000 });

export const useFreshness = () =>
    useQuery({ queryKey: ["freshness"], queryFn: () => getJson<FreshnessResponse>("/data/freshness"), refetchInterval: 10_000 });

export const useEvents = () =>
    useQuery({ queryKey: ["events"], queryFn: () => getJson<EventsResponse>("/data/events"), refetchInterval: 15_000 });

export const usePaperAccount = () =>
    useQuery({ queryKey: ["paper-account"], queryFn: () => getJson<PaperAccount>("/paper/account"), refetchInterval: 5_000 });

export const useSymbols = () =>
    useQuery({ queryKey: ["symbols"], queryFn: () => getJson<SymbolsResponse>("/market/symbols"), refetchInterval: 15_000 });

export const useCandles = (symbol: string, timeframe: string) =>
    useQuery({
        queryKey: ["candles", symbol, timeframe],
        queryFn: () => getJson<CandlesResponse>(`/market/candles?symbol=${symbol}&timeframe=${timeframe}`),
        refetchInterval: 15_000,
    });