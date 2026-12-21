from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Mapping

DEFAULT_BASE_URL = "https://erebus.zipher.space"
DEFAULT_TIMEOUT = 15.0

EREBUS_ERROR_MESSAGES: dict[str, str] = {
    "IDEMPOTENCY_KEY_REQUIRED": "จำเป็นต้องส่ง Idempotency-Key สำหรับการสั่งซื้อ",
    "MAX_QTY_EXCEEDED": "สั่งซื้อได้สูงสุด 20 คีย์ต่อออเดอร์",
    "INVALID_API_KEY": "API Key ไม่ถูกต้องหรือรูปแบบผิด",
    "API_KEY_DISABLED": "API Key ถูกปิดใช้งานหรือบัญชีถูกถอดสิทธิ์ Reseller",
    "IP_NOT_ALLOWED": "IP เซิร์ฟเวอร์ไม่อยู่ใน IP Allowlist",
    "INSUFFICIENT_SCOPE": "API Key นี้ไม่ได้เปิดสิทธิ์ (Scope) สำหรับคำสั่งนี้",
    "DAILY_SPEND_LIMIT_EXCEEDED": "ยอดซื้อเกินวงเงินต่อวันที่ตั้งไว้",
    "INSUFFICIENT_BALANCE": "เครดิตในบัญชี Erebus ของร้านไม่พอ กรุณาเติมเงินที่ /topup",
    "OUT_OF_STOCK": "สต็อกแพ็กเกจนี้หมดชั่วคราว",
    "RATE_LIMITED": "เรียก API ถี่เกินกำหนด กรุณารอสักครู่",
    "COOLDOWN_ACTIVE": "คีย์นี้ติดคูลดาวน์รีเซ็ต HWID (12 ชม.)",
    "NETWORK_ERROR": "ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ Erebus ได้",
    "REQUEST_TIMEOUT": "การเชื่อมต่อเซิร์ฟเวอร์ Erebus หมดเวลา",
}


def get_erebus_error_message(code: str, fallback: str | None = None) -> str:
    return EREBUS_ERROR_MESSAGES.get(code) or fallback or code or "UNKNOWN_ERROR"


class ErebusApiError(Exception):
    def __init__(
        self,
        code: str,
        *,
        status: int = 0,
        details: Any = None,
        message: str | None = None,
    ) -> None:
        super().__init__(message or get_erebus_error_message(code))
        self.code = code or "UNKNOWN_ERROR"
        self.status = status
        self.details = details


def _default_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, str]:
    req = urllib.request.Request(url=url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", errors="replace")
    except TimeoutError as err:
        raise ErebusApiError("REQUEST_TIMEOUT", status=408) from err
    except urllib.error.URLError as err:
        if isinstance(err.reason, TimeoutError):
            raise ErebusApiError("REQUEST_TIMEOUT", status=408) from err
        raise ErebusApiError("NETWORK_ERROR", status=0, details=str(err.reason)) from err


class ErebusResellerClient:
    """Zero-dependency Python SDK for Erebus Reseller Partner API v1."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, str]] | None = None,
    ) -> None:
        if not api_key or not isinstance(api_key, str):
            raise ValueError("EREBUS_API_KEY is required")
        self.api_key = api_key.strip()
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self._transport = transport or _default_transport

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ErebusResellerClient:
        source = os.environ if env is None else env
        return cls(
            api_key=source.get("EREBUS_API_KEY", ""),
            base_url=source.get("EREBUS_BASE_URL", DEFAULT_BASE_URL),
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if query:
            clean = {k: str(v) for k, v in query.items() if v is not None and v != ""}
            if clean:
                url = f"{url}?{urllib.parse.urlencode(clean)}"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": "erebus-reseller-python/1.0",
        }
        body: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        if extra_headers:
            headers.update(extra_headers)

        status, text = self._transport(method, url, headers, body, self.timeout)
        try:
            data = json.loads(text) if text else None
        except json.JSONDecodeError:
            data = None

        if status < 200 or status >= 300 or not isinstance(data, dict) or not data.get("ok"):
            code = (
                data.get("error")
                if isinstance(data, dict) and data.get("error")
                else ("RATE_LIMITED" if status == 429 else f"HTTP_{status}")
            )
            raise ErebusApiError(
                code,
                status=status,
                details=data,
                message=data.get("message") if isinstance(data, dict) else None,
            )
        return data

    def get_me(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/reseller/me")

    def get_products(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/reseller/products")

    def create_order(
        self,
        *,
        plan_id: str | None = None,
        quantity: int = 1,
        items: list[dict[str, Any]] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        key = idempotency_key or f"erb-{uuid.uuid4()}"
        if items is not None:
            payload: dict[str, Any] = {
                "items": [
                    {"plan_id": item["plan_id"], "quantity": int(item.get("quantity", 1))}
                    for item in items
                ]
            }
        else:
            payload = {"plan_id": plan_id, "quantity": int(quantity)}
        return self._request(
            "POST",
            "/api/v1/reseller/orders",
            payload=payload,
            extra_headers={"Idempotency-Key": key},
        )

    def get_orders(self, *, order_no: str | None = None, limit: int | None = None) -> dict[str, Any]:
        return self._request(
            "GET",
            "/api/v1/reseller/orders",
            query={"order_no": order_no, "limit": limit},
        )

    def get_keys(
        self,
        *,
        status: str | None = None,
        search: str | None = None,
        include_logs: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "GET",
            "/api/v1/reseller/keys",
            query={
                "status": status,
                "search": search,
                "include_logs": "true" if include_logs else None,
                "limit": limit,
            },
        )

    def reset_hwid(self, license_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/reseller/keys",
            payload={"action": "reset_hwid", "license_id": license_id},
        )

    def update_note(self, license_id: str, note: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/reseller/keys",
            payload={"action": "update_note", "license_id": license_id, "note": str(note or "")[:180]},
        )

    def ban_key(self, license_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/reseller/keys",
            payload={"action": "ban", "license_id": license_id},
        )

    def unban_key(self, license_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/reseller/keys",
            payload={"action": "unban", "license_id": license_id},
        )
