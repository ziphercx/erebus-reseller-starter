export interface ErebusClientOptions {
  apiKey: string;
  baseUrl?: string;
  timeoutMs?: number;
  fetch?: typeof fetch;
}

export interface ResellerPlan {
  id: string;
  slug: string;
  name: string;
  duration_hours: number;
  regular_price_thb: number;
  reseller_price_thb: number;
  stock: number;
  max_per_order: number;
}

export interface ResellerProduct {
  id: string;
  slug: string;
  name: string;
  platform: string;
  plans: ResellerPlan[];
}

export interface CreatedKey {
  license_id: string;
  key_code: string;
  duration_hours: number;
  plan_name: string;
  product_name: string;
}

export interface CreateOrderResponse {
  ok: true;
  replayed: boolean;
  order_id: string;
  order_no: string;
  total_thb: number;
  new_balance_thb: number;
  keys: CreatedKey[];
}

export declare const EREBUS_ERROR_MESSAGES: Record<string, string>;
export declare function getErebusErrorMessage(code: string, fallback?: string): string;

export declare class ErebusApiError extends Error {
  code: string;
  status: number;
  details: unknown;
  constructor(code: string, opts?: { status?: number; details?: unknown; message?: string });
}

export declare class ErebusResellerClient {
  apiKey: string;
  baseUrl: string;
  timeoutMs: number;
  constructor(options: ErebusClientOptions);
  static fromEnv(env?: NodeJS.ProcessEnv): ErebusResellerClient;
  getMe(): Promise<{ ok: true; reseller: Record<string, any>; api_key: Record<string, any> }>;
  getProducts(): Promise<{ ok: true; reseller_discount_pct: number; products: ResellerProduct[] }>;
  createOrder(params: {
    planId?: string;
    quantity?: number;
    items?: Array<{ plan_id?: string; planId?: string; quantity: number }>;
    idempotencyKey?: string;
  }): Promise<CreateOrderResponse>;
  getOrders(params?: { orderNo?: string; limit?: number }): Promise<{ ok: true; orders: any[] }>;
  getKeys(params?: {
    status?: "unused" | "active" | "paused" | "expired" | "banned";
    search?: string;
    includeLogs?: boolean;
    limit?: number;
  }): Promise<{ ok: true; keys: any[] }>;
  resetHwid(licenseId: string): Promise<{ ok: true } & Record<string, any>>;
  updateNote(licenseId: string, note: string): Promise<{ ok: true } & Record<string, any>>;
  banKey(licenseId: string): Promise<{ ok: true } & Record<string, any>>;
  unbanKey(licenseId: string): Promise<{ ok: true } & Record<string, any>>;
}
