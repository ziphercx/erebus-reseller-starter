from __future__ import annotations

import os
import re
import time
import urllib.parse
from typing import Any, Callable, Mapping

CACHE_TTL_SECONDS = 600

TRUEMONEY_ERROR_MESSAGES: dict[str, str] = {
    "INVALID_VOUCHER": "ลิงก์หรือรหัสซอง TrueMoney ไม่ถูกต้อง",
    "TRUEMONEY_PHONE_INVALID": "เบอร์รับเงิน TrueMoney ตั้งค่าไม่ถูกต้อง (ต้องเป็นเบอร์ไทย 10 หลัก)",
    "TRUEMONEY_DISABLED": "ระบบรับซอง TrueMoney ถูกปิดใช้งานอยู่",
    "TARGET_USER_REDEEMED": "เบอร์ร้านรับซองนี้ไปแล้ว ไม่สามารถรับซ้ำได้",
    "VOUCHER_OUT_OF_STOCK": "ซองนี้ถูกรับเงินครบแล้ว",
    "VOUCHER_EXPIRED": "ซอง TrueMoney นี้หมดอายุแล้ว",
    "VOUCHER_NOT_FOUND": "ไม่พบซองนี้ในระบบ TrueMoney กรุณาตรวจสอบลิงก์",
    "CANNOT_GET_OWN_VOUCHER": "ไม่สามารถรับซองที่สร้างจากเบอร์ร้านเองได้",
    "TARGET_USER_NOT_FOUND": "ไม่พบเบอร์รับเงินของร้านในระบบ TrueMoney",
    "INTERNAL_ERROR": "ระบบ TrueMoney ขัดข้องชั่วคราว",
    "TRUEMONEY_REQUEST_BLOCKED": "TrueMoney/Cloudflare บล็อกคำขอ (HTTP 403) — ลองเปลี่ยน browser หรือตั้งค่า TRUEMONEY_PROXY_URL",
    "TRUEMONEY_RATE_LIMITED": "TrueMoney จำกัดคำขอ (HTTP 429) กรุณารอสักครู่",
    "TRUEMONEY_TIMEOUT": "การเชื่อมต่อ TrueMoney หมดเวลา",
    "TRUEMONEY_NETWORK_ERROR": "ไม่สามารถเชื่อมต่อ TrueMoney ได้",
    "TRUEMONEY_BAD_RESPONSE": "TrueMoney ตอบกลับผิดรูปแบบ",
    "TRUEMONEY_INVALID_SUCCESS_AMOUNT": "รับซองสำเร็จแต่ไม่พบยอดเงินที่ถูกต้อง",
    "TRUEMONEY_UNSUPPORTED_AMOUNT": "รองรับเฉพาะยอดเงินเป็นจำนวนบาทเต็ม",
}


def get_truemoney_error_message(code: str, provider_message: str | None = None) -> str:
    base = TRUEMONEY_ERROR_MESSAGES.get(code) or f"TrueMoney error: {code}"
    return f"{base} ({provider_message})" if provider_message else base


class TrueMoneyError(Exception):
    def __init__(
        self,
        code: str,
        *,
        status: int = 0,
        provider_message: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(get_truemoney_error_message(code, provider_message))
        self.code = code
        self.status = status
        self.provider_message = provider_message
        self.details = details


def normalize_voucher_code(raw_input: str) -> str:
    raw = re.sub(r"\s+", "", str(raw_input or "").strip())
    if not raw:
        raise TrueMoneyError("INVALID_VOUCHER")

    code = raw
    if raw.startswith("https://") or raw.startswith("http://"):
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme != "https" or parsed.hostname != "gift.truemoney.com":
            raise TrueMoneyError("INVALID_VOUCHER")
        qs = urllib.parse.parse_qs(parsed.query)
        code = (qs.get("v") or [""])[0]

    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", code):
        raise TrueMoneyError("INVALID_VOUCHER")
    return code


def normalize_phone(phone: str) -> str:
    clean = re.sub(r"[\s-]+", "", str(phone or ""))
    if not re.fullmatch(r"0\d{9}", clean):
        raise TrueMoneyError("TRUEMONEY_PHONE_INVALID")
    return clean


def parse_truemoney_response(status_code: int, body: Any) -> dict[str, Any]:
    raw_code = body.get("status", {}).get("code") if isinstance(body, dict) else None
    code = raw_code.upper() if isinstance(raw_code, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", raw_code) else None
    raw_msg = body.get("status", {}).get("message") if isinstance(body, dict) else None
    provider_msg = re.sub(r"[\x00-\x1f\x7f]", " ", raw_msg).strip()[:200] if isinstance(raw_msg, str) else None
    provider_msg = provider_msg or None

    if code and code != "SUCCESS":
        raise TrueMoneyError(code, status=status_code, provider_message=provider_msg)
    if status_code < 200 or status_code >= 300:
        if status_code == 403:
            raise TrueMoneyError("TRUEMONEY_REQUEST_BLOCKED", status=403)
        if status_code == 429:
            raise TrueMoneyError("TRUEMONEY_RATE_LIMITED", status=429)
        raise TrueMoneyError(f"TRUEMONEY_HTTP_{status_code}", status=status_code)
    if code != "SUCCESS":
        raise TrueMoneyError("TRUEMONEY_BAD_RESPONSE", status=status_code)

    data = body.get("data") if isinstance(body, dict) else {}
    voucher = data.get("voucher") if isinstance(data, dict) else {}
    my_ticket = data.get("my_ticket") if isinstance(data, dict) else None

    has_ticket = isinstance(my_ticket, dict)
    is_single = (
        isinstance(voucher, dict)
        and int(voucher.get("member") or 0) == 1
        and int(voucher.get("redeemed") or 0) == 1
    )

    if not has_ticket and not is_single:
        raise TrueMoneyError("TRUEMONEY_INVALID_SUCCESS_AMOUNT", status=status_code)

    raw_amount = my_ticket.get("amount_baht") if has_ticket else voucher.get("redeemed_amount_baht")
    if isinstance(raw_amount, (int, float)):
        amount = float(raw_amount)
    elif isinstance(raw_amount, str) and re.fullmatch(r"\d+(?:\.\d{1,2})?", raw_amount):
        amount = float(raw_amount)
    else:
        raise TrueMoneyError("TRUEMONEY_INVALID_SUCCESS_AMOUNT", status=status_code)

    if amount <= 0:
        raise TrueMoneyError("TRUEMONEY_INVALID_SUCCESS_AMOUNT", status=status_code)
    if not amount.is_integer():
        raise TrueMoneyError("TRUEMONEY_UNSUPPORTED_AMOUNT", status=status_code, details={"amount": amount})

    owner = data.get("owner_profile") if isinstance(data, dict) else {}
    return {
        "amount_thb": int(amount),
        "voucher_id": voucher.get("voucher_id") if isinstance(voucher, dict) else None,
        "owner_full_name": owner.get("full_name") if isinstance(owner, dict) else None,
    }


class TrueMoneyClient:
    """TrueMoney Angpao redeemer using curl_cffi browser TLS impersonation."""

    def __init__(
        self,
        *,
        phone: str = "",
        mode: str = "live",
        mock_amount: int = 100,
        browser: str = "chrome",
        proxy_url: str = "",
        timeout: float = 15.0,
        transport: Callable[[str, dict[str, str], dict[str, str]], tuple[int, Any]] | None = None,
    ) -> None:
        self.phone = phone
        self.mode = mode
        self.mock_amount = int(mock_amount or 100)
        self.browser = "firefox" if browser == "firefox" else "chrome"
        self.proxy_url = proxy_url or None
        self.timeout = timeout
        self._transport = transport
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> TrueMoneyClient:
        source = os.environ if env is None else env
        return cls(
            phone=source.get("TRUEMONEY_PHONE", ""),
            mode=source.get("TRUEMONEY_MODE", "live"),
            mock_amount=int(source.get("TRUEMONEY_MOCK_AMOUNT", "100") or 100),
            browser=source.get("TRUEMONEY_BROWSER", "chrome"),
            proxy_url=source.get("TRUEMONEY_PROXY_URL", ""),
        )

    def _post_json(self, url: str, headers: dict[str, str], payload: dict[str, str]) -> tuple[int, Any]:
        if self._transport is not None:
            return self._transport(url, headers, payload)

        try:
            from curl_cffi import requests as cffi_requests
        except ImportError as err:
            raise TrueMoneyError(
                "TRUEMONEY_NETWORK_ERROR",
                details="curl_cffi is not installed. Run: pip install curl_cffi",
            ) from err

        proxies = {"http": self.proxy_url, "https": self.proxy_url} if self.proxy_url else None
        try:
            resp = cffi_requests.post(
                url,
                json=payload,
                headers=headers,
                impersonate=self.browser,
                proxies=proxies,
                timeout=self.timeout,
            )
            try:
                body = resp.json()
            except ValueError:
                body = None
            return resp.status_code, body
        except TimeoutError as err:
            raise TrueMoneyError("TRUEMONEY_TIMEOUT", status=504) from err
        except Exception as err:
            if "timed out" in str(err).lower() or "timeout" in str(err).lower():
                raise TrueMoneyError("TRUEMONEY_TIMEOUT", status=504) from err
            raise TrueMoneyError("TRUEMONEY_NETWORK_ERROR", details=str(err)) from err

    def redeem(self, voucher: str, *, phone: str | None = None) -> dict[str, Any]:
        if self.mode == "disabled":
            raise TrueMoneyError("TRUEMONEY_DISABLED")

        code = normalize_voucher_code(voucher)

        if self.mode == "mock":
            return {
                "ok": True,
                "mode": "mock",
                "voucher_code": code,
                "amount_thb": self.mock_amount,
                "voucher_id": f"mock_{code[:12]}",
                "owner_full_name": "Mock User",
                "cached": False,
            }

        mobile = normalize_phone(phone or self.phone)
        cache_key = f"{code}:{mobile}"
        cached = self._cache.get(cache_key)
        if cached and time.monotonic() < cached[0]:
            return {**cached[1], "cached": True}

        url = f"https://gift.truemoney.com/campaign/vouchers/{code}/redeem"
        headers = {
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9,th;q=0.8",
            "Content-Type": "application/json",
            "Origin": "https://gift.truemoney.com",
            "Referer": "https://gift.truemoney.com/campaign/card",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
        }
        status_code, body = self._post_json(url, headers, {"mobile": mobile})
        parsed = parse_truemoney_response(status_code, body)
        result = {
            "ok": True,
            "mode": "live",
            "voucher_code": code,
            **parsed,
            "cached": False,
        }
        self._cache[cache_key] = (time.monotonic() + CACHE_TTL_SECONDS, result)
        return result
