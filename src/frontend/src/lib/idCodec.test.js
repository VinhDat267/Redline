import { describe, expect, test } from "vitest";

import { decodeId, encodeId } from "./idCodec";

describe("idCodec", () => {
  test("encodeId and decodeId round-trip positive integer IDs", () => {
    for (const id of [1, 13, 42, 100, 9999]) {
      const encoded = encodeId(id);
      expect(typeof encoded).toBe("string");
      expect(encoded.length).toBeGreaterThanOrEqual(6);
      expect(decodeId(encoded)).toBe(id);
    }
  });

  test("decodeId supports plain positive integer strings for backward compatibility", () => {
    expect(decodeId("1")).toBe(1);
    expect(decodeId("13")).toBe(13);
    expect(decodeId("250")).toBe(250);
  });

  test("decodeId rejects non-canonical strings, zero, negative numbers, and empty values with null", () => {
    expect(decodeId("uk")).toBeNull();
    expect(decodeId("foobar")).toBeNull();
    expect(decodeId("13abc")).toBeNull();
    expect(decodeId("0")).toBeNull();
    expect(decodeId("-5")).toBeNull();
    expect(decodeId("")).toBeNull();
    expect(decodeId(null)).toBeNull();
    expect(decodeId(undefined)).toBeNull();
    expect(decodeId(encodeId(0))).toBeNull();
  });
});
