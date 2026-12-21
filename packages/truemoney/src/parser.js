export const TRUEMONEY_ERROR_MESSAGES = {
  INVALID_VOUCHER: "ลิงก์หรือรหัสซอง TrueMoney ไม่ถูกต้อง",
  TRUEMONEY_PHONE_INVALID: "เบอร์รับเงิน TrueMoney ตั้งค่าไม่ถูกต้อง (ต้องเป็นเบอร์ไทย 10 หลัก)",
  TRUEMONEY_DISABLED: "ระบบรับซอง TrueMoney ถูกปิดใช้งานอยู่",
  TARGET_USER_REDEEMED: "เบอร์ร้านรับซองนี้ไปแล้ว ไม่สามารถรับซ้ำได้",
  VOUCHER_OUT_OF_STOCK: "ซองนี้ถูกรับเงินครบแล้ว",
  VOUCHER_EXPIRED: "ซอง TrueMoney นี้หมดอายุแล้ว",
  VOUCHER_NOT_FOUND: "ไม่พบซองนี้ในระบบ TrueMoney กรุณาตรวจสอบลิงก์",
  CANNOT_GET_OWN_VOUCHER: "ไม่สามารถรับซองที่สร้างจากเบอร์ร้านเองได้",
  TARGET_USER_NOT_FOUND: "ไม่พบเบอร์รับเงินของร้านในระบบ TrueMoney",
  INTERNAL_ERROR: "ระบบ TrueMoney ขัดข้องชั่วคราว",
  TRUEMONEY_REQUEST_BLOCKED: "TrueMoney/Cloudflare บล็อกคำขอ (HTTP 403) — ลองเปลี่ยน browser หรือตั้งค่า TRUEMONEY_PROXY_URL",
  TRUEMONEY_RATE_LIMITED: "TrueMoney จำกัดคำขอ (HTTP 429) กรุณารอสักครู่",
  TRUEMONEY_TIMEOUT: "การเชื่อมต่อ TrueMoney หมดเวลา",
  TRUEMONEY_NETWORK_ERROR: "ไม่สามารถเชื่อมต่อ TrueMoney ได้",
  TRUEMONEY_BAD_RESPONSE: "TrueMoney ตอบกลับผิดรูปแบบ",
  TRUEMONEY_INVALID_SUCCESS_AMOUNT: "รับซองสำเร็จแต่ไม่พบยอดเงินที่ถูกต้อง",
  TRUEMONEY_UNSUPPORTED_AMOUNT: "รองรับเฉพาะยอดเงินเป็นจำนวนบาทเต็ม",
};

export function getTrueMoneyErrorMessage(code, providerMessage) {
  const base = TRUEMONEY_ERROR_MESSAGES[code] || `TrueMoney error: ${code}`;
  return providerMessage ? `${base} (${providerMessage})` : base;
}

export class TrueMoneyError extends Error {
  constructor(code, { status = 0, providerMessage, details } = {}) {
    super(getTrueMoneyErrorMessage(code, providerMessage));
    this.name = "TrueMoneyError";
    this.code = code;
    this.status = status;
    this.providerMessage = providerMessage;
    this.details = details;
  }
}

export function normalizeVoucherCode(input) {
  const raw = String(input ?? "").trim().replaceAll(/\s/g, "");
  if (!raw) throw new TrueMoneyError("INVALID_VOUCHER");

  let code = raw;
  if (raw.startsWith("https://") || raw.startsWith("http://")) {
    let url;
    try {
      url = new URL(raw);
    } catch {
      throw new TrueMoneyError("INVALID_VOUCHER");
    }
    if (url.protocol !== "https:" || url.hostname !== "gift.truemoney.com") {
      throw new TrueMoneyError("INVALID_VOUCHER");
    }
    code = url.searchParams.get("v") || "";
  }

  if (!/^[A-Za-z0-9_-]{16,128}$/.test(code)) {
    throw new TrueMoneyError("INVALID_VOUCHER");
  }
  return code;
}

export function normalizePhone(phone) {
  const clean = String(phone ?? "").replace(/[\s-]/g, "");
  if (!/^0\d{9}$/.test(clean)) {
    throw new TrueMoneyError("TRUEMONEY_PHONE_INVALID");
  }
  return clean;
}

export function parseTrueMoneyResponse(httpStatus, ok, body) {
  const rawCode = typeof body?.status?.code === "string" ? body.status.code.toUpperCase() : null;
  const code = rawCode && /^[A-Z0-9_-]{1,100}$/.test(rawCode) ? rawCode : null;
  const providerMessage =
    typeof body?.status?.message === "string"
      ? body.status.message.replace(/\p{Cc}/gu, " ").trim().slice(0, 200) || undefined
      : undefined;

  if (code && code !== "SUCCESS") {
    throw new TrueMoneyError(code, { status: httpStatus, providerMessage });
  }
  if (!ok) {
    if (httpStatus === 403) throw new TrueMoneyError("TRUEMONEY_REQUEST_BLOCKED", { status: 403 });
    if (httpStatus === 429) throw new TrueMoneyError("TRUEMONEY_RATE_LIMITED", { status: 429 });
    throw new TrueMoneyError(`TRUEMONEY_HTTP_${httpStatus}`, { status: httpStatus });
  }
  if (code !== "SUCCESS") {
    throw new TrueMoneyError("TRUEMONEY_BAD_RESPONSE", { status: httpStatus });
  }

  const hasTicket = body?.data?.my_ticket != null;
  const isSingleRecipient =
    Number(body?.data?.voucher?.member) === 1 && Number(body?.data?.voucher?.redeemed) === 1;

  if (!hasTicket && !isSingleRecipient) {
    throw new TrueMoneyError("TRUEMONEY_INVALID_SUCCESS_AMOUNT", { status: httpStatus });
  }

  const rawAmount = hasTicket
    ? body.data.my_ticket.amount_baht
    : body?.data?.voucher?.redeemed_amount_baht;

  const valid =
    typeof rawAmount === "number" ||
    (typeof rawAmount === "string" && /^\d+(?:\.\d{1,2})?$/.test(rawAmount));
  const amount = valid ? Number(rawAmount) : Number.NaN;

  if (!Number.isFinite(amount) || amount <= 0 || amount > Number.MAX_SAFE_INTEGER) {
    throw new TrueMoneyError("TRUEMONEY_INVALID_SUCCESS_AMOUNT", { status: httpStatus });
  }
  if (!Number.isSafeInteger(amount)) {
    throw new TrueMoneyError("TRUEMONEY_UNSUPPORTED_AMOUNT", {
      status: httpStatus,
      details: { amount },
    });
  }

  return {
    amountThb: amount,
    voucherId: body?.data?.voucher?.voucher_id ?? null,
    ownerFullName: body?.data?.owner_profile?.full_name ?? null,
  };
}
