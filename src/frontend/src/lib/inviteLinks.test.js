import { describe, expect, test } from "vitest";

import { decodeId } from "./idCodec";
import { buildInviteLink, readInviteTokenFromHash } from "./inviteLinks";

describe("inviteLinks", () => {
  test("puts an encoded invitation id in the path and the token in the fragment", () => {
    const link = buildInviteLink(41, "abc-DEF_123", "https://redline.example");
    const url = new URL(link);

    expect(url.origin).toBe("https://redline.example");
    expect(url.search).toBe("");
    const [, segment, encodedId] = url.pathname.split("/");
    expect(segment).toBe("invitations");
    expect(decodeId(encodedId)).toBe(41);
    expect(readInviteTokenFromHash(url.hash)).toBe("abc-DEF_123");
  });

  test("round-trips tokens that need URL escaping", () => {
    const link = buildInviteLink(7, "a+b/c=d&e", "https://redline.example");
    expect(readInviteTokenFromHash(new URL(link).hash)).toBe("a+b/c=d&e");
  });

  test.each([undefined, null, "", "#", "#token=", "#other=value", "token=abc"])(
    "returns null for a hash without a usable token: %s",
    (hash) => {
      expect(readInviteTokenFromHash(hash)).toBeNull();
    }
  );
});
