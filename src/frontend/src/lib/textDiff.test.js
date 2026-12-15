import { describe, expect, test } from "vitest";

import { computeWordDiff, normalizeNfc } from "./textDiff";

describe("textDiff", () => {
  test("normalizeNfc composes NFD Vietnamese text and handles nullish inputs", () => {
    const composed = "Điều khoản phạt chậm thanh toán.";
    const decomposed = composed.normalize("NFD");
    expect(decomposed).not.toBe(composed);
    expect(normalizeNfc(decomposed)).toBe(composed);
    expect(normalizeNfc(null)).toBe("");
    expect(normalizeNfc(undefined)).toBe("");
    expect(normalizeNfc("")).toBe("");
  });

  test("computeWordDiff yields no added or removed parts for NFC vs NFD of the same Vietnamese sentence", () => {
    const sentenceNfc = "Điều 5: Phạt chậm thanh toán được tính sau mười ngày.";
    const sentenceNfd = sentenceNfc.normalize("NFD");
    expect(sentenceNfc).not.toBe(sentenceNfd);

    const parts = computeWordDiff(sentenceNfc, sentenceNfd);
    expect(parts.length).toBeGreaterThan(0);
    expect(parts.some((part) => part.added || part.removed)).toBe(false);
    expect(parts.map((part) => part.value).join("")).toBe(sentenceNfc);
  });

  test("computeWordDiff reports real Vietnamese word changes with whole words", () => {
    const parts = computeWordDiff(
      "Thời hạn thanh toán là mười ngày.",
      "Thời hạn thanh toán là ba mươi ngày."
    );

    const removed = parts.filter((part) => part.removed).map((part) => part.value);
    const added = parts.filter((part) => part.added).map((part) => part.value);
    expect(removed).toEqual(["mười"]);
    expect(added).toEqual(["ba mươi"]);
  });

  test("computeWordDiff handles null, undefined, and empty strings safely", () => {
    expect(computeWordDiff(null, undefined)).toEqual([]);
    expect(computeWordDiff("", "")).toEqual([]);
  });
});
