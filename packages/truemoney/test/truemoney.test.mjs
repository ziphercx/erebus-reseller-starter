import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  TrueMoneyClient,
  TrueMoneyError,
  normalizePhone,
  normalizeVoucherCode,
} from "../src/index.js";

describe("@erebus/truemoney", () => {
  it("extracts voucher code from full gift.truemoney.com URL", () => {
    const code = normalizeVoucherCode(
      "https://gift.truemoney.com/campaign/?v=019a1234567890abcdef1234567890",
    );
    assert.equal(code, "019a1234567890abcdef1234567890");
  });

  it("rejects non-truemoney URLs", () => {
    assert.throws(
      () => normalizeVoucherCode("https://evil.com/campaign/?v=019a1234567890abcdef1234567890"),
      (err) => err instanceof TrueMoneyError && err.code === "INVALID_VOUCHER",
    );
  });

  it("validates Thai phone numbers", () => {
    assert.equal(normalizePhone("081-234-5678"), "0812345678");
    assert.throws(
      () => normalizePhone("12345"),
      (err) => err instanceof TrueMoneyError && err.code === "TRUEMONEY_PHONE_INVALID",
    );
  });

  it("redeems in mock mode without network", async () => {
    const tm = new TrueMoneyClient({ mode: "mock", mockAmount: 59 });
    const res = await tm.redeem("019a1234567890abcdef1234567890");
    assert.equal(res.ok, true);
    assert.equal(res.amountThb, 59);
    assert.equal(res.mode, "mock");
  });

  it("redeems via custom fetch and caches success on retry", async () => {
    let calls = 0;
    const tm = new TrueMoneyClient({
      mode: "live",
      phone: "0812345678",
      fetch: async () => {
        calls++;
        return {
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              status: { code: "SUCCESS" },
              data: {
                voucher: { voucher_id: "v123", member: 1, redeemed: 1 },
                my_ticket: { amount_baht: "50" },
                owner_profile: { full_name: "Test Payer" },
              },
            }),
        };
      },
    });

    const first = await tm.redeem("019a1234567890abcdef1234567890");
    const second = await tm.redeem("019a1234567890abcdef1234567890");
    assert.equal(calls, 1);
    assert.equal(first.amountThb, 50);
    assert.equal(first.cached, false);
    assert.equal(second.cached, true);
  });
});
