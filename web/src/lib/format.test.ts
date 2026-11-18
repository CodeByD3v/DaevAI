import { describe, expect, it } from "vitest";
import { formatAge, formatPct, formatPrice } from "./format";

describe("format", () => {
    it("shows a dash for missing values, never zero", () => {
        expect(formatPrice(null)).toBe("—");
        expect(formatPrice("abc")).toBe("—");
        expect(formatPct(undefined)).toBe("—");
    });
    it("keeps the requested decimals and an explicit sign", () => {
        expect(formatPrice("97417.05", 2)).toBe("97,417.05");
        expect(formatPrice("2.58", 4)).toBe("2.5800");
        expect(formatPct(8.74)).toBe("+8.74%");
        expect(formatPct(-0.23)).toBe("-0.23%");
    });
    it("says how old something is", () => {
        expect(formatAge(12_000)).toBe("12 s ago");
        expect(formatAge(5 * 60_000)).toBe("5 min ago");
    });
});