import { describe, expect, test, vi } from "vitest";

import { ApiError } from "./api";
import { parseSseFrames, streamChatAttempt } from "./contractChatStream";

function streamResponse(chunks) {
  const encoder = new TextEncoder();
  return {
    ok: true,
    status: 200,
    body: new ReadableStream({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(encoder.encode(chunk));
        }
        controller.close();
      }
    })
  };
}

describe("parseSseFrames", () => {
  test("parses complete SSE events and keeps incomplete buffer", () => {
    const result = parseSseFrames(
      "event: status\ndata: {\"sequence\":1,\"status\":\"grounding\"}\n\n" +
      "event: delta\ndata: {\"sequence\":2,\"content\":\"Hello\"}\n\n" +
      "event: delta\ndata:"
    );

    expect(result.events).toEqual([
      { event: "status", data: { sequence: 1, status: "grounding" } },
      { event: "delta", data: { sequence: 2, content: "Hello" } }
    ]);
    expect(result.remainingBuffer).toBe("event: delta\ndata:");
  });

  test("normalizes CRLF line endings before splitting frames", () => {
    const result = parseSseFrames(
      "event: status\r\ndata: {\"sequence\":1,\"status\":\"grounding\"}\r\n\r\n" +
      "event: delta\r\ndata: {\"sequence\":2,\"content\":\"World\"}\r\n\r\n" +
      "event: done\r\ndata: {\"sequence\":3}"
    );

    expect(result.events).toEqual([
      { event: "status", data: { sequence: 1, status: "grounding" } },
      { event: "delta", data: { sequence: 2, content: "World" } }
    ]);
    expect(result.remainingBuffer).toBe("event: done\ndata: {\"sequence\":3}");
  });

  test("skips malformed JSON payloads without crashing surviving frames", () => {
    const result = parseSseFrames(
      "event: status\ndata: {\"sequence\":1,\"status\":\"grounding\"}\n\n" +
      "event: delta\ndata: {not-valid-json\n\n" +
      "event: done\ndata: {\"sequence\":3,\"ok\":true}\n\n"
    );

    expect(result.events).toEqual([
      { event: "status", data: { sequence: 1, status: "grounding" } },
      { event: "done", data: { sequence: 3, ok: true } }
    ]);
    expect(result.remainingBuffer).toBe("");
  });
});

describe("streamChatAttempt", () => {
  test("streams authenticated events in order", async () => {
    const onEvent = vi.fn();
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        streamResponse([
          "event: metadata\ndata: {\"attempt_id\":901,\"sequence\":1}\n\n",
          "event: delta\ndata: {\"attempt_id\":901,\"sequence\":2,\"content\":\"The cap\"}\n\n",
          "event: done\ndata: {\"attempt_id\":901,\"sequence\":3}\n\n"
        ])
      )
    );

    await streamChatAttempt({
      token: "token-123",
      endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
      fetchImpl: fetchMock,
      onEvent
    });

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/contracts/10/chat/sessions/701/attempts/901/stream"),
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        headers: expect.objectContaining({
          "X-CSRF-Token": "token-123",
          Accept: "text/event-stream"
        })
      })
    );
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBeUndefined();
    expect(onEvent.mock.calls.map(([event]) => event.event)).toEqual(["metadata", "delta", "done"]);
  });

  test("raises a friendly ApiError when the stream handshake is rejected", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve({
        ok: false,
        status: 401,
        json: async () => ({ detail: "Your session has expired. Please sign in again." })
      })
    );

    await expect(
      streamChatAttempt({
        token: "expired-csrf",
        endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
        fetchImpl: fetchMock,
        onEvent: vi.fn()
      })
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      message: "Your session has expired. Please sign in again."
    });
    await expect(streamChatAttempt({
      token: "expired-csrf",
      endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
      fetchImpl: fetchMock,
      onEvent: vi.fn()
    })).rejects.toBeInstanceOf(ApiError);
  });

  test("flushes trailing decoder state and remaining frame on stream end", async () => {
    const encoder = new TextEncoder();
    const decodeSpy = vi.spyOn(TextDecoder.prototype, "decode");
    const fullBytes = encoder.encode(
      "event: delta\r\ndata: {\"content\":\"Cap is €1M\"}\r\n\r\n" +
      "event: done\r\ndata: {\"sequence\":2,\"content\":\"🚀\"}"
    );
    const euroByteOffset = fullBytes.indexOf(0xe2);
    const split1 = fullBytes.slice(0, euroByteOffset + 1);
    const split2 = fullBytes.slice(euroByteOffset + 1);

    const onEvent = vi.fn();
    const fetchMock = vi.fn(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        body: new ReadableStream({
          start(controller) {
            controller.enqueue(split1);
            controller.enqueue(split2);
            controller.close();
          }
        })
      })
    );

    await streamChatAttempt({
      token: "token-123",
      endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
      fetchImpl: fetchMock,
      onEvent
    });

    expect(onEvent).toHaveBeenCalledTimes(2);
    expect(onEvent.mock.calls.map(([evt]) => evt)).toEqual([
      { event: "delta", data: { content: "Cap is €1M" } },
      { event: "done", data: { sequence: 2, content: "🚀" } }
    ]);
    expect(decodeSpy).toHaveBeenCalledWith();
    decodeSpy.mockRestore();
  });

  test("always calls reader.releaseLock() when onEvent throws or read aborts", async () => {
    const releaseLockOnCallbackError = vi.fn();
    const bodyWithThrowingCallback = {
      getReader() {
        let count = 0;
        const encoder = new TextEncoder();
        return {
          read: vi.fn(async () => {
            count += 1;
            if (count === 1) {
              return {
                done: false,
                value: encoder.encode("event: delta\ndata: {\"content\":\"hi\"}\n\n")
              };
            }
            return { done: true, value: undefined };
          }),
          releaseLock: releaseLockOnCallbackError
        };
      }
    };

    await expect(
      streamChatAttempt({
        token: "token-123",
        endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
        fetchImpl: vi.fn().mockResolvedValue({ ok: true, status: 200, body: bodyWithThrowingCallback }),
        onEvent: () => {
          throw new Error("callback exploded");
        }
      })
    ).rejects.toThrow("callback exploded");
    expect(releaseLockOnCallbackError).toHaveBeenCalledTimes(1);

    const releaseLockOnAbort = vi.fn();
    const abortError = new Error("Aborted");
    abortError.name = "AbortError";
    const bodyWithAbort = {
      getReader() {
        return {
          read: vi.fn(async () => {
            throw abortError;
          }),
          releaseLock: releaseLockOnAbort
        };
      }
    };

    await expect(
      streamChatAttempt({
        token: "token-123",
        endpoint: "/api/v1/contracts/10/chat/sessions/701/attempts/901/stream",
        fetchImpl: vi.fn().mockResolvedValue({ ok: true, status: 200, body: bodyWithAbort }),
        onEvent: vi.fn()
      })
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(releaseLockOnAbort).toHaveBeenCalledTimes(1);
  });
});
