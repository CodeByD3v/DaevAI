import {
    CandlestickSeries, ColorType, HistogramSeries, createChart, type IChartApi, type ISeriesApi, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Candle } from "@/api/types";
import { usePrefs } from "@/store/prefs";

function css(name: string): string {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Candlesticks + volume. Candle times arrive as ms; the chart wants seconds. */
export function CandleChart({ candles, precision, className }: { candles: Candle[]; precision: number; className?: string }) {
    const host = useRef<HTMLDivElement>(null);
    const chart = useRef<IChartApi | null>(null);
    const price = useRef<ISeriesApi<"Candlestick"> | null>(null);
    const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
    const theme = usePrefs((s) => s.theme);

    useEffect(() => {
        if (!host.current) return;
        const c = createChart(host.current, {
            autoSize: true,
            layout: {
                background: { type: ColorType.Solid, color: "transparent" },
                textColor: css("--muted"),
                fontFamily: getComputedStyle(host.current).fontFamily,
            },
            grid: { vertLines: { visible: false }, horzLines: { visible: false } },
            rightPriceScale: { borderColor: css("--line"), scaleMargins: { top: 0.06, bottom: 0.24 } },
            timeScale: { borderColor: css("--line"), timeVisible: true },
            crosshair: { mode: 1 },
            localization: { locale: "en-US" }, // a fixed, valid locale (some systems report an invalid one)
        });
        const candleUp = css("--candle-up") || css("--up");
        price.current = c.addSeries(CandlestickSeries, {
            upColor: candleUp, downColor: css("--down"), borderVisible: false,
            wickUpColor: candleUp, wickDownColor: css("--down"),
        });
        volume.current = c.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false, priceLineVisible: false });
        volume.current.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
        chart.current = c;
        return () => { c.remove(); chart.current = null; };
    }, []);

    // Re-colour when the theme changes.
    useEffect(() => {
        chart.current?.applyOptions({
            layout: { textColor: css("--muted") },
            grid: { vertLines: { visible: false }, horzLines: { visible: false } },
        });
        const candleUp = css("--candle-up") || css("--up");
        price.current?.applyOptions({ upColor: candleUp, downColor: css("--down"), wickUpColor: candleUp, wickDownColor: css("--down") });
    }, [theme]);

    useEffect(() => {
        if (!price.current || !volume.current) return;
        price.current.applyOptions({ priceFormat: { type: "price", precision, minMove: 1 / 10 ** precision } });
        const seen = new Set<number>();
        const clean = candles // sorted, no duplicate times, no malformed bars (docs/FRONTEND.md §19.1)
            .filter((k) => k.o > 0 && k.h > 0 && k.l > 0 && k.c > 0 && k.h >= k.l && !seen.has(k.t) && seen.add(k.t))
            .sort((a, b) => a.t - b.t);
        price.current.setData(clean.map((k) => ({ time: (k.t / 1000) as UTCTimestamp, open: k.o, high: k.h, low: k.l, close: k.c })));
        volume.current.setData(
            clean.map((k) => ({ time: (k.t / 1000) as UTCTimestamp, value: k.v, color: k.c >= k.o ? `${css("--candle-up") || css("--up")}55` : `${css("--down")}55` })),
        );
        chart.current?.timeScale().fitContent();
    }, [candles, precision]);

    return <div ref={host} className={className ?? "h-[26rem] w-full"} role="img" aria-label="Candlestick price chart" />;
}
