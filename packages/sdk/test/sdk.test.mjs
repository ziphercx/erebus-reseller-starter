import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ErebusApiError, ErebusResellerClient } from "../src/index.js";

function mockFetch(handler) {
  return async (url, init) => {
    const res = await handler(new URL(url), init);
    return {
      ok: (res.status ?? 200) >= 200 && (res.status ?? 200) < 300,
      status: res.status ?? 200,
      text: async () => JSON.stringify(res.body),
    };
  };
}

describe("@erebus/reseller-sdk", () => {
  it("sends Authorization header and parses getMe()", async () => {
    const client = new ErebusResellerClient({
      apiKey: "erb_live_testkey",
      fetch: mockFetch((url, init) => {
        assert.equal(url.pathname, "/api/v1/reseller/me");
        assert.equal(init.headers.Authorization, "Bearer erb_live_testkey");
        return { body: { ok: true, reseller: { balance_thb: 500 } } };
      }),
    });

    const data = await client.getMe();
    assert.equal(data.reseller.balance_thb, 500);
  });

  it("auto-generates Idempotency-Key on createOrder()", async () => {
    let seenKey = null;
    const client = new ErebusResellerClient({
      apiKey: "erb_live_testkey",
      fetch: mockFetch((url, init) => {
        assert.equal(url.pathname, "/api/v1/reseller/orders");
        assert.equal(init.method, "POST");
        seenKey = init.headers["Idempotency-Key"];
        const body = JSON.parse(init.body);
        assert.deepEqual(body, { plan_id: "plan-1d", quantity: 2 });
        return {
          body: {
            ok: true,
            order_no: "ERB-TEST-1",
            keys: [{ key_code: "EREBUS-AAAA" }, { key_code: "EREBUS-BBBB" }],
          },
        };
      }),
    });

    const order = await client.createOrder({ planId: "plan-1d", quantity: 2 });
    assert.ok(seenKey && seenKey.startsWith("erb-"));
    assert.equal(order.keys.length, 2);
  });

  it("throws ErebusApiError with Thai message on API error", async () => {
    const client = new ErebusResellerClient({
      apiKey: "erb_live_testkey",
      fetch: mockFetch(() => ({
        status: 409,
        body: { ok: false, error: "INSUFFICIENT_BALANCE" },
      })),
    });

    await assert.rejects(
      () => client.createOrder({ planId: "plan-1d", quantity: 1 }),
      (err) => {
        assert.ok(err instanceof ErebusApiError);
        assert.equal(err.code, "INSUFFICIENT_BALANCE");
        assert.equal(err.status, 409);
        assert.match(err.message, /เครดิต/);
        return true;
      },
    );
  });
});
