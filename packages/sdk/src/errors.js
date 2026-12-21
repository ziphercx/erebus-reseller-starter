export const EREBUS_ERROR_MESSAGES = {
  IDEMPOTENCY_KEY_REQUIRED: "จำเป็นต้องส่ง Idempotency-Key สำหรับการสั่งซื้อ",
  MAX_QTY_EXCEEDED: "สั่งซื้อได้สูงสุด 20 คีย์ต่อออเดอร์",
  INVALID_API_KEY: "API Key ไม่ถูกต้องหรือรูปแบบผิด",
  API_KEY_DISABLED: "API Key ถูกปิดใช้งานหรือบัญชีถูกถอดสิทธิ์ Reseller",
  IP_NOT_ALLOWED: "IP เซิร์ฟเวอร์ไม่อยู่ใน IP Allowlist",
  INSUFFICIENT_SCOPE: "API Key นี้ไม่ได้เปิดสิทธิ์ (Scope) สำหรับคำสั่งนี้",
  DAILY_SPEND_LIMIT_EXCEEDED: "ยอดซื้อเกินวงเงินต่อวันที่ตั้งไว้",
  INSUFFICIENT_BALANCE: "เครดิตในบัญชี Erebus ของร้านไม่พอ กรุณาเติมเงินที่ /topup",
  OUT_OF_STOCK: "สต็อกแพ็กเกจนี้หมดชั่วคราว",
  RATE_LIMITED: "เรียก API ถี่เกินกำหนด กรุณารอสักครู่",
  COOLDOWN_ACTIVE: "คีย์นี้ติดคูลดาวน์รีเซ็ต HWID (12 ชม.)",
  NETWORK_ERROR: "ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ Erebus ได้",
  REQUEST_TIMEOUT: "การเชื่อมต่อเซิร์ฟเวอร์ Erebus หมดเวลา",
};

export function getErebusErrorMessage(code, fallback) {
  return EREBUS_ERROR_MESSAGES[code] || fallback || code || "UNKNOWN_ERROR";
}

export class ErebusApiError extends Error {
  constructor(code, { status = 0, details = null, message } = {}) {
    super(message || getErebusErrorMessage(code));
    this.name = "ErebusApiError";
    this.code = code || "UNKNOWN_ERROR";
    this.status = status;
    this.details = details;
  }
}
