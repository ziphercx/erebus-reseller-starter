import { randomUUID } from "node:crypto";
import { ErebusApiError } from "./errors.js";

export {
  EREBUS_ERROR_MESSAGES,
  ErebusApiError,
  getErebusErrorMessage,
} from "./errors.js";

const DEFAULT_BASE_URL = "https://erebus.zipher.space";
const DEFAULT_TIMEOUT_MS = 15_000;

export class ErebusResellerClient {
  /**
   * @param {object} options
   * @param {string} options.apiKey - Reseller API key (erb_live_...)
   * @param {string} [options.baseUrl] - Base URL (default: https://erebus.zipher.space)
   * @param {number} [options.timeoutMs] - Request timeout in ms (default: 15000)
   * @param {typeof fetch} [options.fetch] - Custom fetch implementation
   */
  constructor({
    apiKey,
    baseUrl = DEFAULT_BASE_URL,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    fetch: fetchImpl = globalThis.fetch,
  } = {}) {
    if (!apiKey || typeof apiKey !== "string") {
      throw new Error("EREBUS_API_KEY is required");
    }
    this.apiKey = apiKey.trim();
    this.baseUrl = String(baseUrl || DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
    this.fetch = fetchImpl;
  }

  /**
   * Create a client directly from environment variables.
   * Reads EREBUS_API_KEY and optional EREBUS_BASE_URL.
   */
  static fromEnv(env = process.env) {
    return new ErebusResellerClient({
      apiKey: env.EREBUS_API_KEY,
      baseUrl: env.EREBUS_BASE_URL || DEFAULT_BASE_URL,
    });
  }

  async #request(method, path, { query, body, headers = {} } = {}) {
    const url = new URL(`${this.baseUrl}${path}`);
    if (query) {
      for (const [key, val] of Object.entries(query)) {
        if (val !== undefined && val !== null && val !== "") {
          url.searchParams.set(key, String(val));
        }
      }
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const res = await this.fetch(url.href, {
        method,
        headers: {
          Authorization: `Bearer ${this.apiKey}`,
          Accept: "application/json",
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
          ...headers,
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });

      const text = await res.text();
      let data = null;
      try {
        data = text ? JSON.parse(text) : null;
      } catch {
        data = null;
      }

      if (!res.ok || !data?.ok) {
        const code =
          data?.error ||
          (res.status === 429 ? "RATE_LIMITED" : `HTTP_${res.status}`);
        throw new ErebusApiError(code, {
          status: res.status,
          details: data,
          message: data?.message,
        });
      }

      return data;
    } catch (err) {
      if (err instanceof ErebusApiError) throw err;
      if (err?.name === "AbortError") {
        throw new ErebusApiError("REQUEST_TIMEOUT", { status: 408 });
      }
      throw new ErebusApiError("NETWORK_ERROR", {
        status: 0,
        details: err?.message,
      });
    } finally {
      clearTimeout(timer);
    }
  }

  /** GET /api/v1/reseller/me */
  getMe() {
    return this.#request("GET", "/api/v1/reseller/me");
  }

  /** GET /api/v1/reseller/products */
  getProducts() {
    return this.#request("GET", "/api/v1/reseller/products");
  }

  /**
   * POST /api/v1/reseller/orders
   * @param {object} params
   * @param {string} [params.planId] - Single plan UUID
   * @param {number} [params.quantity=1] - Quantity for single plan
   * @param {Array<{ plan_id?: string, planId?: string, quantity: number }>} [params.items] - Multi-plan items
   * @param {string} [params.idempotencyKey] - Unique key (8-128 chars). Auto-generated if omitted.
   */
  createOrder({ planId, quantity = 1, items, idempotencyKey } = {}) {
    const key = idempotencyKey || `erb-${randomUUID()}`;
    const payload = Array.isArray(items)
      ? {
          items: items.map((item) => ({
            plan_id: item.plan_id ?? item.planId,
            quantity: Number(item.quantity ?? 1),
          })),
        }
      : {
          plan_id: planId,
          quantity: Number(quantity),
        };

    return this.#request("POST", "/api/v1/reseller/orders", {
      body: payload,
      headers: { "Idempotency-Key": key },
    });
  }

  /**
   * GET /api/v1/reseller/orders
   * @param {{ orderNo?: string, limit?: number }} [params]
   */
  getOrders({ orderNo, limit } = {}) {
    return this.#request("GET", "/api/v1/reseller/orders", {
      query: { order_no: orderNo, limit },
    });
  }

  /**
   * GET /api/v1/reseller/keys
   * @param {{ status?: string, search?: string, includeLogs?: boolean, limit?: number }} [params]
   */
  getKeys({ status, search, includeLogs, limit } = {}) {
    return this.#request("GET", "/api/v1/reseller/keys", {
      query: {
        status,
        search,
        include_logs: includeLogs ? "true" : undefined,
        limit,
      },
    });
  }

  /** POST /api/v1/reseller/keys — reset_hwid */
  resetHwid(licenseId) {
    return this.#request("POST", "/api/v1/reseller/keys", {
      body: { action: "reset_hwid", license_id: licenseId },
    });
  }

  /** POST /api/v1/reseller/keys — update_note */
  updateNote(licenseId, note) {
    return this.#request("POST", "/api/v1/reseller/keys", {
      body: { action: "update_note", license_id: licenseId, note: String(note ?? "").slice(0, 180) },
    });
  }

  /** POST /api/v1/reseller/keys — ban */
  banKey(licenseId) {
    return this.#request("POST", "/api/v1/reseller/keys", {
      body: { action: "ban", license_id: licenseId },
    });
  }

  /** POST /api/v1/reseller/keys — unban */
  unbanKey(licenseId) {
    return this.#request("POST", "/api/v1/reseller/keys", {
      body: { action: "unban", license_id: licenseId },
    });
  }
}
