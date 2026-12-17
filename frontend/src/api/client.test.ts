import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, kindFor, onUnauthorized } from "./client";

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown = {}) {
  const fn = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("client", () => {
  it.each([
    [401, "unauthorized"],
    [403, "forbidden"],
    [423, "locked"],
    [409, "conflict"],
    [422, "validation"],
    [500, "server"],
    [503, "unavailable"],
    [502, "server"],
  ] as const)("status %i → %s", (status, kind) => {
    expect(kindFor(status)).toBe(kind);
  });

  it("401 ở API thường → báo hết phiên", async () => {
    stubFetch(401);
    const fn = vi.fn();
    const off = onUnauthorized(fn);
    await expect(api.status()).rejects.toBeInstanceOf(ApiError);
    expect(fn).toHaveBeenCalledOnce();
    off();
  });

  it("401 khi đăng nhập / nhập lại mật khẩu (sai mật khẩu) → KHÔNG coi là hết phiên", async () => {
    stubFetch(401);
    const fn = vi.fn();
    const off = onUnauthorized(fn);
    await expect(api.login("x")).rejects.toMatchObject({ kind: "unauthorized" });
    await expect(api.reauth("x")).rejects.toMatchObject({ kind: "unauthorized" });
    expect(fn).not.toHaveBeenCalled();
    off();
  });

  it("gửi đúng body, cùng origin, không tự thêm header bí mật", async () => {
    const fn = stubFetch(200, { authenticated: true });
    await api.login("mat-khau-123456");
    const [url, init] = fn.mock.calls[0];
    expect(url).toBe("/api/auth/login");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
    expect(JSON.parse(init.body)).toEqual({ password: "mat-khau-123456" });
    expect(Object.keys(init.headers)).toEqual(["Content-Type"]);
  });

  it("lỗi mạng → kind network", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("x")));
    await expect(api.status()).rejects.toMatchObject({ kind: "network", status: null });
  });
});
