import { Impit } from "impit";
import {
  TrueMoneyError,
  normalizePhone,
  normalizeVoucherCode,
  parseTrueMoneyResponse,
} from "./parser.js";

export {
  TRUEMONEY_ERROR_MESSAGES,
  TrueMoneyError,
  getTrueMoneyErrorMessage,
  normalizePhone,
  normalizeVoucherCode,
  parseTrueMoneyResponse,
} from "./parser.js";

const CACHE_TTL_MS = 10 * 60 * 1000;

export class TrueMoneyClient {
  /**
   * @param {object} options
   * @param {string} [options.phone] - 10-digit Thai phone number receiving Angpao
   * @param {"live"|"mock"|"disabled"} [options.mode="live"]
   * @param {number} [options.mockAmount=100]
   * @param {"chrome"|"firefox"} [options.browser="chrome"] - Browser TLS fingerprint
   * @param {string} [options.proxyUrl] - Optional HTTP/SOCKS proxy URL
   * @param {number} [options.timeoutMs=15000]
   * @param {typeof fetch} [options.fetch] - Optional custom fetch (for testing)
   */
  constructor({
    phone = "",
    mode = "live",
    mockAmount = 100,
    browser = "chrome",
    proxyUrl = "",
    timeoutMs = 15_000,
    fetch: customFetch = null,
  } = {}) {
    this.mode = mode;
    this.phone = phone;
    this.mockAmount = Number(mockAmount) || 100;
    this.browser = browser === "firefox" ? "firefox" : "chrome";
    this.proxyUrl = proxyUrl || undefined;
    this.timeoutMs = timeoutMs;
    this.customFetch = customFetch;
    this.#impit = null;
    this.#successCache = new Map();
  }

  #impit;
  #successCache;

  static fromEnv(env = process.env) {
    return new TrueMoneyClient({
      phone: env.TRUEMONEY_PHONE || "",
      mode: env.TRUEMONEY_MODE || "live",
      mockAmount: Number(env.TRUEMONEY_MOCK_AMOUNT || 100),
      browser: env.TRUEMONEY_BROWSER || "chrome",
      proxyUrl: env.TRUEMONEY_PROXY_URL || "",
    });
  }

  #getFetcher() {
    if (this.customFetch) return this.customFetch;
    if (!this.#impit) {
      this.#impit = new Impit({
        browser: this.browser,
        ...(this.proxyUrl ? { proxyUrl: this.proxyUrl } : {}),
      });
    }
    return (url, init) => this.#impit.fetch(url, init);
  }

  #getCached(key) {
    const entry = this.#successCache.get(key);
    if (!entry) return null;
    if (Date.now() > entry.expiresAt) {
      this.#successCache.delete(key);
      return null;
    }
    return entry.value;
  }

  #setCached(key, value) {
    this.#successCache.set(key, { value, expiresAt: Date.now() + CACHE_TTL_MS });
  }

  /**
   * Redeem a TrueMoney Angpao voucher URL or raw code.
   * @param {string} voucher - Full gift.truemoney.com URL or voucher code
   * @param {{ phone?: string }} [override]
   */
  async redeem(voucher, override = {}) {
    if (this.mode === "disabled") {
      throw new TrueMoneyError("TRUEMONEY_DISABLED");
    }

    const code = normalizeVoucherCode(voucher);

    if (this.mode === "mock") {
      return {
        ok: true,
        mode: "mock",
        voucherCode: code,
        amountThb: this.mockAmount,
        voucherId: `mock_${code.slice(0, 12)}`,
        ownerFullName: "Mock User",
        cached: false,
      };
    }

    const mobile = normalizePhone(override.phone || this.phone);
    const cacheKey = `${code}:${mobile}`;
    const cached = this.#getCached(cacheKey);
    if (cached) {
      return { ...cached, cached: true };
    }

    const url = `https://gift.truemoney.com/campaign/vouchers/${code}/redeem`;
    const fetcher = this.#getFetcher();

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const res = await fetcher(url, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Accept-Language": "en-US,en;q=0.9,th;q=0.8",
          "Content-Type": "application/json",
          Origin: "https://gift.truemoney.com",
          Referer: "https://gift.truemoney.com/campaign/card",
          "Sec-Fetch-Dest": "empty",
          "Sec-Fetch-Mode": "cors",
          "Sec-Fetch-Site": "same-origin",
        },
        body: JSON.stringify({ mobile }),
        signal: controller.signal,
      });

      const text = await res.text();
      let body = null;
      try {
        body = text ? JSON.parse(text) : null;
      } catch {
        body = null;
      }

      const parsed = parseTrueMoneyResponse(res.status, res.ok, body);
      const result = {
        ok: true,
        mode: "live",
        voucherCode: code,
        ...parsed,
        cached: false,
      };
      this.#setCached(cacheKey, result);
      return result;
    } catch (err) {
      if (err instanceof TrueMoneyError) throw err;
      if (err?.name === "AbortError") {
        throw new TrueMoneyError("TRUEMONEY_TIMEOUT", { status: 504 });
      }
      throw new TrueMoneyError("TRUEMONEY_NETWORK_ERROR", {
        details: err?.message,
      });
    } finally {
      clearTimeout(timer);
    }
  }
}
