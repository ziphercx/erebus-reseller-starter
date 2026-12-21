import { createHash, randomUUID } from "node:crypto";
import { ErebusResellerClient } from "@erebus/reseller-sdk";
import { TrueMoneyClient, normalizeVoucherCode } from "@erebus/truemoney";
import { computeSellPrice, createPricingConfig } from "./pricing.js";
import { SqliteWalletDb } from "./sqlite.js";

export { computeSellPrice, createPricingConfig } from "./pricing.js";

export class StoreError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = "StoreError";
    this.code = code;
    this.details = details;
  }
}

function hashVoucher(code) {
  return createHash("sha256").update(`erebus:tm:${code}`, "utf8").digest("hex");
}

export class ResellerStore {
  /**
   * @param {object} options
   * @param {ErebusResellerClient} options.sdk
   * @param {TrueMoneyClient} options.truemoney
   * @param {"stateless"|"sqlite"} [options.mode="stateless"]
   * @param {string} [options.sqlitePath="./data/reseller.db"]
   * @param {ReturnType<typeof createPricingConfig>} [options.pricing]
   */
  constructor({
    sdk,
    truemoney,
    mode = "stateless",
    sqlitePath = "./data/reseller.db",
    pricing = createPricingConfig({}),
  }) {
    this.sdk = sdk;
    this.truemoney = truemoney;
    this.mode = mode === "sqlite" ? "sqlite" : "stateless";
    this.pricing = pricing;
    this.db = this.mode === "sqlite" ? new SqliteWalletDb(sqlitePath) : null;
  }

  static fromEnv(env = process.env) {
    return new ResellerStore({
      sdk: ErebusResellerClient.fromEnv(env),
      truemoney: TrueMoneyClient.fromEnv(env),
      mode: env.STORE_MODE === "sqlite" ? "sqlite" : "stateless",
      sqlitePath: env.SQLITE_PATH || "./data/reseller.db",
      pricing: createPricingConfig(env),
    });
  }

  get hasWallet() {
    return this.mode === "sqlite" && this.db !== null;
  }

  /** Fetch products with computed customer selling prices. */
  async getCatalog() {
    const data = await this.sdk.getProducts();
    return data.products.map((product) => ({
      ...product,
      plans: product.plans.map((plan) => ({
        ...plan,
        sell_price_thb: computeSellPrice(plan, this.pricing),
      })),
    }));
  }

  async #findPlan(planIdOrSlug) {
    const catalog = await this.getCatalog();
    for (const product of catalog) {
      const plan = product.plans.find(
        (p) => p.id === planIdOrSlug || p.slug === planIdOrSlug,
      );
      if (plan) return { product, plan };
    }
    throw new StoreError("PLAN_NOT_FOUND", "ไม่พบแพ็กเกจสินค้าที่เลือก");
  }

  async #tagKeysBestEffort(keys, buyerLabel) {
    if (!buyerLabel || !Array.isArray(keys)) return;
    await Promise.allSettled(
      keys.map((k) => this.sdk.updateNote(k.license_id, buyerLabel)),
    );
  }

  /**
   * Pay-per-order with TrueMoney Angpao.
   * Works in BOTH stateless (default) and sqlite modes.
   * - In stateless mode: checks stock -> redeems voucher -> buys key immediately.
   * - In sqlite mode: credits voucher to user's wallet, then buys from balance (leftover stays in wallet).
   */
  async buyWithAngpao({
    voucher,
    planId,
    quantity = 1,
    platform = "guest",
    platformUserId = "guest",
    buyerLabel = "",
  }) {
    const qty = Math.max(1, Math.min(20, Math.floor(Number(quantity) || 1)));
    const { product, plan } = await this.#findPlan(planId);

    if (plan.stock < qty) {
      throw new StoreError("OUT_OF_STOCK", `สต็อกแพ็กเกจ ${plan.name} ไม่พอ (เหลือ ${plan.stock} คีย์)`, {
        stock: plan.stock,
        requested: qty,
      });
    }

    const totalSellThb = plan.sell_price_thb * qty;

    if (this.hasWallet) {
      const topup = await this.topupWithAngpao({ platform, platformUserId, voucher });
      if (topup.balanceThb < totalSellThb) {
        throw new StoreError(
          "INSUFFICIENT_USER_BALANCE",
          `เติมเงินสำเร็จ +฿${topup.amountThb} (ยอดรวม ฿${topup.balanceThb}) แต่ยังไม่พอจ่าย ฿${totalSellThb}`,
          {
            paidThb: topup.amountThb,
            balanceThb: topup.balanceThb,
            requiredThb: totalSellThb,
          },
        );
      }
      const order = await this.buyFromBalance({
        platform,
        platformUserId,
        planId: plan.id,
        quantity: qty,
        buyerLabel,
      });
      return { ...order, topupAmountThb: topup.amountThb };
    }

    // Stateless mode (no DB): deterministic idempotency key from voucher hash
    const code = normalizeVoucherCode(voucher);
    const redeemed = await this.truemoney.redeem(code);

    if (redeemed.amountThb < totalSellThb) {
      throw new StoreError(
        "INSUFFICIENT_VOUCHER_AMOUNT",
        `ยอดซอง ฿${redeemed.amountThb} น้อยกว่าราคาสินค้า ฿${totalSellThb} (รับเงินแล้ว กรุณาติดต่อร้าน)`,
        {
          paidThb: redeemed.amountThb,
          requiredThb: totalSellThb,
          voucherId: redeemed.voucherId,
        },
      );
    }

    const idempotencyKey = `tm-${hashVoucher(code).slice(0, 32)}`;
    const order = await this.sdk.createOrder({
      planId: plan.id,
      quantity: qty,
      idempotencyKey,
    });

    await this.#tagKeysBestEffort(order.keys, buyerLabel);

    return {
      ok: true,
      mode: "stateless",
      productName: product.name,
      planName: plan.name,
      quantity: qty,
      paidThb: redeemed.amountThb,
      sellTotalThb: totalSellThb,
      orderNo: order.order_no,
      keys: order.keys,
      replayed: order.replayed,
    };
  }

  /** Wallet-only (STORE_MODE=sqlite) */
  getBalance({ platform, platformUserId }) {
    if (!this.hasWallet) {
      throw new StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)");
    }
    return this.db.getBalance(platform, platformUserId);
  }

  /** Wallet-only (STORE_MODE=sqlite) */
  async topupWithAngpao({ platform, platformUserId, voucher }) {
    if (!this.hasWallet) {
      throw new StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)");
    }
    const code = normalizeVoucherCode(voucher);
    const voucherHash = hashVoucher(code);
    if (this.db.hasVoucherHash(voucherHash)) {
      throw new StoreError("DUPLICATE_VOUCHER", "ซองนี้ถูกใช้เติมเครดิตไปแล้ว");
    }

    const redeemed = await this.truemoney.redeem(code);
    const { balanceThb } = this.db.creditTopup({
      platform,
      platformUserId,
      voucherHash,
      amountThb: redeemed.amountThb,
    });

    return {
      ok: true,
      amountThb: redeemed.amountThb,
      balanceThb,
      voucherId: redeemed.voucherId,
    };
  }

  /** Wallet-only (STORE_MODE=sqlite) */
  async buyFromBalance({ platform, platformUserId, planId, quantity = 1, buyerLabel = "" }) {
    if (!this.hasWallet) {
      throw new StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)");
    }
    const qty = Math.max(1, Math.min(20, Math.floor(Number(quantity) || 1)));
    const { product, plan } = await this.#findPlan(planId);

    if (plan.stock < qty) {
      throw new StoreError("OUT_OF_STOCK", `สต็อกแพ็กเกจ ${plan.name} ไม่พอ (เหลือ ${plan.stock} คีย์)`);
    }

    const totalSellThb = plan.sell_price_thb * qty;
    const user = this.db.ensureUser(platform, platformUserId);
    const deduction = this.db.deductBalance(user.id, totalSellThb);

    if (!deduction.ok) {
      throw new StoreError(
        "INSUFFICIENT_USER_BALANCE",
        `เครดิตไม่พอ (มี ฿${deduction.balanceThb} ต้องการ ฿${totalSellThb})`,
        { balanceThb: deduction.balanceThb, requiredThb: totalSellThb },
      );
    }

    let order;
    try {
      order = await this.sdk.createOrder({
        planId: plan.id,
        quantity: qty,
        idempotencyKey: `w-${user.id}-${randomUUID()}`,
      });
    } catch (err) {
      // Refund user wallet if Erebus API fails
      this.db.refundBalance(user.id, totalSellThb);
      throw err;
    }

    this.db.recordOrder({
      userId: user.id,
      erebusOrderNo: order.order_no,
      planId: plan.id,
      planName: plan.name,
      quantity: qty,
      sellTotalThb: totalSellThb,
      keys: order.keys,
    });

    await this.#tagKeysBestEffort(order.keys, buyerLabel);

    return {
      ok: true,
      mode: "sqlite",
      productName: product.name,
      planName: plan.name,
      quantity: qty,
      sellTotalThb: totalSellThb,
      balanceThb: deduction.balanceThb,
      orderNo: order.order_no,
      keys: order.keys,
    };
  }

  /** Wallet-only (STORE_MODE=sqlite) */
  getUserOrders({ platform, platformUserId, limit = 10 }) {
    if (!this.hasWallet) {
      throw new StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)");
    }
    return this.db.getUserOrders(platform, platformUserId, limit);
  }

  close() {
    this.db?.close();
  }
}
