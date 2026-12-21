import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ErebusResellerClient } from "@erebus/reseller-sdk";
import { TrueMoneyClient } from "@erebus/truemoney";
import { ResellerStore, StoreError } from "../src/index.js";

function createMockSdk({ failOrder = false } = {}) {
  return new ErebusResellerClient({
    apiKey: "erb_live_mock",
    fetch: async (url, init) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/reseller/products") {
        return {
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              ok: true,
              reseller_discount_pct: 70,
              products: [
                {
                  id: "prod-1",
                  slug: "erebus-onestate",
                  name: "Erebus OneState",
                  platform: "Android",
                  plans: [
                    {
                      id: "plan-1d",
                      slug: "1d",
                      name: "1 วัน",
                      duration_hours: 24,
                      regular_price_thb: 59,
                      reseller_price_thb: 20,
                      stock: 10,
                      max_per_order: 10,
                    },
                  ],
                },
              ],
            }),
        };
      }
      if (path === "/api/v1/reseller/orders" && init.method === "POST") {
        if (failOrder) {
          return {
            ok: false,
            status: 409,
            text: async () => JSON.stringify({ ok: false, error: "INSUFFICIENT_BALANCE" }),
          };
        }
        return {
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              ok: true,
              replayed: false,
              order_id: "ord-1",
              order_no: "ERB-2026-001",
              total_thb: 20,
              new_balance_thb: 980,
              keys: [{ license_id: "lic-1", key_code: "EREBUS-MOCK-KEY1" }],
            }),
        };
      }
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ ok: true }),
      };
    },
  });
}

describe("@erebus/reseller-store", () => {
  it("buys key directly in stateless mode (default, no DB)", async () => {
    const store = new ResellerStore({
      sdk: createMockSdk(),
      truemoney: new TrueMoneyClient({ mode: "mock", mockAmount: 60 }),
      mode: "stateless",
    });

    assert.equal(store.hasWallet, false);
    const res = await store.buyWithAngpao({
      voucher: "019a1234567890abcdef1234567890",
      planId: "1d",
      quantity: 1,
    });

    assert.equal(res.ok, true);
    assert.equal(res.mode, "stateless");
    assert.equal(res.keys[0].key_code, "EREBUS-MOCK-KEY1");
    assert.equal(res.sellTotalThb, 59);
  });

  it("tops up, buys from wallet, and refunds on Erebus API error in sqlite mode", async () => {
    const store = new ResellerStore({
      sdk: createMockSdk(),
      truemoney: new TrueMoneyClient({ mode: "mock", mockAmount: 100 }),
      mode: "sqlite",
      sqlitePath: ":memory:",
    });

    assert.equal(store.hasWallet, true);
    const topup = await store.topupWithAngpao({
      platform: "discord",
      platformUserId: "u123",
      voucher: "019a1234567890abcdef1234567890",
    });
    assert.equal(topup.balanceThb, 100);

    // Duplicate voucher must fail
    await assert.rejects(
      () =>
        store.topupWithAngpao({
          platform: "discord",
          platformUserId: "u123",
          voucher: "019a1234567890abcdef1234567890",
        }),
      (err) => err instanceof StoreError && err.code === "DUPLICATE_VOUCHER",
    );

    const order = await store.buyFromBalance({
      platform: "discord",
      platformUserId: "u123",
      planId: "plan-1d",
      quantity: 1,
    });
    assert.equal(order.balanceThb, 41);
    assert.equal(order.keys[0].key_code, "EREBUS-MOCK-KEY1");

    const history = store.getUserOrders({ platform: "discord", platformUserId: "u123" });
    assert.equal(history.length, 1);
    store.close();

    // Test auto-refund when Erebus API fails
    const failingStore = new ResellerStore({
      sdk: createMockSdk({ failOrder: true }),
      truemoney: new TrueMoneyClient({ mode: "mock", mockAmount: 100 }),
      mode: "sqlite",
      sqlitePath: ":memory:",
    });
    await failingStore.topupWithAngpao({
      platform: "telegram",
      platformUserId: "tg1",
      voucher: "019b1234567890abcdef1234567890",
    });
    await assert.rejects(() =>
      failingStore.buyFromBalance({
        platform: "telegram",
        platformUserId: "tg1",
        planId: "1d",
      }),
    );
    assert.equal(
      failingStore.getBalance({ platform: "telegram", platformUserId: "tg1" }),
      100,
    );
    failingStore.close();
  });
});
