import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ApiError, apiGet, apiPost, errorMessage, setToken, setUnauthorizedHandler, withQuery } from "./client";

const fetchMock = vi.fn<typeof fetch>();

function answer(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status });
}
const failure = (code: string, details = {}) => ({ error: { code, message: "No.", details, request_id: "r1" } });

beforeEach(() => {
  const store = new Map<string, string>();
  vi.stubGlobal("sessionStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  setToken(null);
  setUnauthorizedHandler(null);
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

test("sends the token and JSON body", async () => {
  setToken("abc");
  fetchMock.mockResolvedValue(answer(201, { id: 1 }));

  await expect(apiPost("/things", { a: 1 }, { "Idempotency-Key": "k" })).resolves.toEqual({ id: 1 });

  const [url, init] = fetchMock.mock.calls[0]!;
  expect(url).toBe("/api/v1/things");
  expect(init).toMatchObject({
    method: "POST",
    body: '{"a":1}',
    headers: { Authorization: "Bearer abc", "Content-Type": "application/json", "Idempotency-Key": "k" },
  });
});

test("turns the error envelope into an ApiError", async () => {
  fetchMock.mockResolvedValue(answer(409, failure("CONFLICT", { current: 3 })));

  const error = await apiGet("/x").catch((reason: unknown) => reason);

  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({ status: 409, code: "CONFLICT", requestId: "r1", details: { current: 3 } });
});

test("survives an error page that isn't JSON, and a server that can't be reached", async () => {
  fetchMock.mockResolvedValueOnce(new Response("<html>", { status: 502 }));
  await expect(apiGet("/x")).rejects.toMatchObject({ status: 502, code: "HTTP_ERROR" });
  fetchMock.mockRejectedValueOnce(new TypeError("fetch failed"));
  await expect(apiGet("/x")).rejects.toMatchObject({ code: "NETWORK_ERROR" });
});

test("a refused token ends the session, but only while it is still the current one", async () => {
  const expired = vi.fn();
  setUnauthorizedHandler(expired);

  setToken("old");
  fetchMock.mockResolvedValueOnce(answer(401, failure("INVALID_TOKEN")));
  await apiGet("/x").catch(() => null);
  expect(expired).toHaveBeenCalledTimes(1);

  // The answer to an old request arrives after logging in again.
  fetchMock.mockImplementationOnce(async () => {
    setToken("new");
    return answer(401, failure("INVALID_TOKEN"));
  });
  await apiGet("/x").catch(() => null);
  expect(expired).toHaveBeenCalledTimes(1);
});

test("a wrong password while logged out is not an expired session", async () => {
  const expired = vi.fn();
  setUnauthorizedHandler(expired);
  fetchMock.mockResolvedValue(answer(401, failure("INVALID_CREDENTIALS")));

  await apiPost("/auth/login").catch(() => null);

  expect(expired).not.toHaveBeenCalled();
});

test("queries leave out empty filters but keep false and zero", () => {
  expect(withQuery("/trips", { a: "", b: null, c: undefined })).toBe("/trips");
  expect(withQuery("/trips", { is_simulated: false, n: 0, q: "a b" })).toBe("/trips?is_simulated=false&n=0&q=a+b");
});

test("validation errors name the fields", () => {
  const error = new ApiError(422, "VALIDATION_ERROR", "Request validation failed.", null, {
    errors: [{ loc: ["body", "occurred_at"], msg: "must not be in the future" }],
  });
  expect(errorMessage(error)).toBe("Request validation failed. occurred at: must not be in the future");
});
