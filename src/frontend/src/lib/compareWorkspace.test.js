import { describe, expect, test } from "vitest";

import {
  buildStructuredDiffRows,
  formatConfidencePercent,
  formatQueueSurfaceBadge,
  formatRiskLevelMeta,
  summarizeWordDelta
} from "./compareWorkspace";

describe("compareWorkspace redesign helpers", () => {
  test("buildStructuredDiffRows converts changed_columns into structured row objects and handles malformed input", () => {
    const rows = buildStructuredDiffRows({
      changed_columns: [
        {
          column_key: "title",
          header_text: "Title",
          old_value: "Login",
          new_value: "Secure Login"
        },
        {
          column_key: "fee",
          header_text: "",
          old_value: "",
          new_value: "$12,500"
        }
      ]
    });

    expect(rows).toEqual([
      {
        key: "title-0",
        label: "Title",
        oldValue: "Login",
        newValue: "Secure Login",
        summaryText: "Title: Login -> Secure Login"
      },
      {
        key: "fee-1",
        label: "fee",
        oldValue: "empty",
        newValue: "$12,500",
        summaryText: "fee: empty -> $12,500"
      }
    ]);

    expect(buildStructuredDiffRows(null)).toEqual([]);
    expect(buildStructuredDiffRows({ changed_columns: "invalid" })).toEqual([]);
  });

  test("summarizeWordDelta counts added and removed words while ignoring pure whitespace parts", () => {
    const counts = summarizeWordDelta([
      { value: "Liability cap is " },
      { removed: true, value: "twelve (12) months" },
      { added: true, value: "six (6)" },
      { added: true, value: "   " },
      { value: " prior to claim." }
    ]);

    expect(counts).toEqual({ addedWords: 2, removedWords: 3 });
    expect(summarizeWordDelta([])).toEqual({ addedWords: 0, removedWords: 0 });
  });

  test("formatRiskLevelMeta maps risk levels to capitalized labels and semantic tones", () => {
    expect(formatRiskLevelMeta("high")).toEqual({ label: "High risk", tone: "high" });
    expect(formatRiskLevelMeta("MEDIUM")).toEqual({ label: "Medium risk", tone: "medium" });
    expect(formatRiskLevelMeta("low")).toEqual({ label: "Low risk", tone: "low" });
    expect(formatRiskLevelMeta("")).toEqual({ label: "AI analysis", tone: "neutral" });
    expect(formatRiskLevelMeta(null)).toEqual({ label: "AI analysis", tone: "neutral" });
  });

  test("formatQueueSurfaceBadge prioritizes table key, hides default body-main when section title exists", () => {
    expect(
      formatQueueSurfaceBadge({
        section_title: "Pricing",
        surface_type: "body",
        surface_key: "body-main",
        table_key: "tbl-0000"
      })
    ).toBe("Table tbl-0000");

    expect(
      formatQueueSurfaceBadge({
        section_title: "Requirements",
        surface_type: "body",
        surface_key: "body-main",
        table_key: null
      })
    ).toBeNull();

    expect(
      formatQueueSurfaceBadge({
        section_title: "Cover",
        surface_type: "header",
        surface_key: "header-section-1",
        table_key: null
      })
    ).toBe("Header");

    expect(
      formatQueueSurfaceBadge({
        section_title: null,
        surface_type: "body",
        surface_key: "body-main",
        table_key: null
      })
    ).toBe("body-main");
  });

  test("formatConfidencePercent normalizes decimals and clamped percentages safely", () => {
    expect(formatConfidencePercent(0.934)).toBe(93);
    expect(formatConfidencePercent(82)).toBe(82);
    expect(formatConfidencePercent(120)).toBe(100);
    expect(formatConfidencePercent(-5)).toBe(0);
    expect(formatConfidencePercent(null)).toBeNull();
    expect(formatConfidencePercent(undefined)).toBeNull();
    expect(formatConfidencePercent("nope")).toBeNull();
  });
});
