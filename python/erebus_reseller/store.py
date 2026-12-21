from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Mapping

from .sdk import ErebusResellerClient
from .truemoney import TrueMoneyClient, normalize_voucher_code


class StoreError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


def create_pricing_config(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    source = os.environ if env is None else env
    overrides: dict[str, Any] = {}
    raw_overrides = source.get("PRICE_OVERRIDES_JSON", "")
    if raw_overrides:
        try:
            parsed = json.loads(raw_overrides)
            if isinstance(parsed, dict):
                overrides = parsed
        except json.JSONDecodeError:
            pass
    return {
        "strategy": "markup" if source.get("PRICE_STRATEGY") == "markup" else "regular",
        "markup_thb": max(0.0, float(source.get("PRICE_MARKUP_THB", "0") or 0)),
        "markup_pct": max(0.0, float(source.get("PRICE_MARKUP_PCT", "0") or 0)),
        "overrides": overrides,
    }


def compute_sell_price(plan: dict[str, Any], pricing: dict[str, Any]) -> int:
    overrides = pricing.get("overrides") or {}
    override = overrides.get(plan.get("id")) or overrides.get(plan.get("slug"))
    if override is not None:
        try:
            val = float(override)
            if val > 0:
                return math.ceil(val)
        except (TypeError, ValueError):
            pass

    if pricing.get("strategy") == "markup":
        base = float(plan.get("reseller_price_thb") or 0)
        with_pct = base * (1.0 + float(pricing.get("markup_pct") or 0) / 100.0)
        return max(1, math.ceil(with_pct + float(pricing.get("markup_thb") or 0)))

    return max(1, math.ceil(float(plan.get("regular_price_thb") or plan.get("reseller_price_thb") or 1)))


def _hash_voucher(code: str) -> str:
    return hashlib.sha256(f"erebus:tm:{code}".encode("utf-8")).hexdigest()


class _SqliteWalletDb:
    def __init__(self, db_path: str = "./data/reseller.db") -> None:
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode = WAL;")
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                platform_user_id TEXT NOT NULL,
                balance_thb INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE(platform, platform_user_id)
            );
            CREATE TABLE IF NOT EXISTS topups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                voucher_hash TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES users(id),
                amount_thb INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                erebus_order_no TEXT NOT NULL,
                plan_id TEXT NOT NULL,
                plan_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                sell_total_thb INTEGER NOT NULL,
                keys_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            """
        )

    def ensure_user(self, platform: str, platform_user_id: str) -> dict[str, Any]:
        p, uid = str(platform), str(platform_user_id)
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO users (platform, platform_user_id) VALUES (?, ?)",
                (p, uid),
            )
        row = self.conn.execute(
            "SELECT id, platform, platform_user_id, balance_thb FROM users WHERE platform = ? AND platform_user_id = ?",
            (p, uid),
        ).fetchone()
        return dict(row)

    def get_balance(self, platform: str, platform_user_id: str) -> int:
        return int(self.ensure_user(platform, platform_user_id)["balance_thb"])

    def has_voucher_hash(self, voucher_hash: str) -> bool:
        row = self.conn.execute("SELECT id FROM topups WHERE voucher_hash = ?", (voucher_hash,)).fetchone()
        return row is not None

    def credit_topup(self, *, platform: str, platform_user_id: str, voucher_hash: str, amount_thb: int) -> int:
        user = self.ensure_user(platform, platform_user_id)
        with self.conn:
            self.conn.execute(
                "INSERT INTO topups (voucher_hash, user_id, amount_thb) VALUES (?, ?, ?)",
                (voucher_hash, user["id"], amount_thb),
            )
            self.conn.execute(
                "UPDATE users SET balance_thb = balance_thb + ? WHERE id = ?",
                (amount_thb, user["id"]),
            )
            row = self.conn.execute("SELECT balance_thb FROM users WHERE id = ?", (user["id"],)).fetchone()
            return int(row["balance_thb"])

    def deduct_balance(self, user_id: int, amount_thb: int) -> tuple[bool, int]:
        with self.conn:
            row = self.conn.execute("SELECT balance_thb FROM users WHERE id = ?", (user_id,)).fetchone()
            current = int(row["balance_thb"]) if row else 0
            if current < amount_thb:
                return False, current
            self.conn.execute("UPDATE users SET balance_thb = balance_thb - ? WHERE id = ?", (amount_thb, user_id))
            return True, current - amount_thb

    def refund_balance(self, user_id: int, amount_thb: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE users SET balance_thb = balance_thb + ? WHERE id = ?", (amount_thb, user_id))

    def record_order(
        self,
        *,
        user_id: int,
        erebus_order_no: str,
        plan_id: str,
        plan_name: str,
        quantity: int,
        sell_total_thb: int,
        keys: list[dict[str, Any]],
    ) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO orders (user_id, erebus_order_no, plan_id, plan_name, quantity, sell_total_thb, keys_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, erebus_order_no, plan_id, plan_name, quantity, sell_total_thb, json.dumps(keys)),
            )

    def get_user_orders(self, platform: str, platform_user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        user = self.ensure_user(platform, platform_user_id)
        rows = self.conn.execute(
            """SELECT erebus_order_no, plan_id, plan_name, quantity, sell_total_thb, keys_json, created_at
               FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?""",
            (user["id"], max(1, min(50, int(limit or 10)))),
        ).fetchall()
        return [
            {
                "order_no": r["erebus_order_no"],
                "plan_id": r["plan_id"],
                "plan_name": r["plan_name"],
                "quantity": r["quantity"],
                "sell_total_thb": r["sell_total_thb"],
                "keys": json.loads(r["keys_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def close(self) -> None:
        self.conn.close()


class ResellerStore:
    """Configurable reseller store: STORE_MODE=stateless (default, no DB) or sqlite."""

    def __init__(
        self,
        *,
        sdk: ErebusResellerClient,
        truemoney: TrueMoneyClient,
        mode: str = "stateless",
        sqlite_path: str = "./data/reseller.db",
        pricing: dict[str, Any] | None = None,
    ) -> None:
        self.sdk = sdk
        self.truemoney = truemoney
        self.mode = "sqlite" if mode == "sqlite" else "stateless"
        self.pricing = pricing or create_pricing_config({})
        self.db = _SqliteWalletDb(sqlite_path) if self.mode == "sqlite" else None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ResellerStore:
        source = os.environ if env is None else env
        return cls(
            sdk=ErebusResellerClient.from_env(source),
            truemoney=TrueMoneyClient.from_env(source),
            mode="sqlite" if source.get("STORE_MODE") == "sqlite" else "stateless",
            sqlite_path=source.get("SQLITE_PATH", "./data/reseller.db"),
            pricing=create_pricing_config(source),
        )

    @property
    def has_wallet(self) -> bool:
        return self.mode == "sqlite" and self.db is not None

    def get_catalog(self) -> list[dict[str, Any]]:
        data = self.sdk.get_products()
        products = []
        for product in data.get("products", []):
            plans = []
            for plan in product.get("plans", []):
                plans.append({**plan, "sell_price_thb": compute_sell_price(plan, self.pricing)})
            products.append({**product, "plans": plans})
        return products

    def _find_plan(self, plan_id_or_slug: str) -> tuple[dict[str, Any], dict[str, Any]]:
        for product in self.get_catalog():
            for plan in product["plans"]:
                if plan.get("id") == plan_id_or_slug or plan.get("slug") == plan_id_or_slug:
                    return product, plan
        raise StoreError("PLAN_NOT_FOUND", "ไม่พบแพ็กเกจสินค้าที่เลือก")

    def _tag_keys_best_effort(self, keys: list[dict[str, Any]], buyer_label: str) -> None:
        if not buyer_label:
            return
        for k in keys:
            try:
                self.sdk.update_note(k["license_id"], buyer_label)
            except Exception:
                pass

    def buy_with_angpao(
        self,
        *,
        voucher: str,
        plan_id: str,
        quantity: int = 1,
        platform: str = "guest",
        platform_user_id: str = "guest",
        buyer_label: str = "",
    ) -> dict[str, Any]:
        qty = max(1, min(20, int(quantity or 1)))
        product, plan = self._find_plan(plan_id)

        if int(plan.get("stock") or 0) < qty:
            raise StoreError("OUT_OF_STOCK", f"สต็อกแพ็กเกจ {plan['name']} ไม่พอ (เหลือ {plan['stock']} คีย์)")

        total_sell_thb = int(plan["sell_price_thb"]) * qty

        if self.has_wallet:
            topup = self.topup_with_angpao(
                platform=platform, platform_user_id=platform_user_id, voucher=voucher
            )
            if topup["balance_thb"] < total_sell_thb:
                raise StoreError(
                    "INSUFFICIENT_USER_BALANCE",
                    f"เติมเงินสำเร็จ +฿{topup['amount_thb']} (ยอดรวม ฿{topup['balance_thb']}) แต่ยังไม่พอจ่าย ฿{total_sell_thb}",
                    {
                        "paid_thb": topup["amount_thb"],
                        "balance_thb": topup["balance_thb"],
                        "required_thb": total_sell_thb,
                    },
                )
            order = self.buy_from_balance(
                platform=platform,
                platform_user_id=platform_user_id,
                plan_id=plan["id"],
                quantity=qty,
                buyer_label=buyer_label,
            )
            return {**order, "topup_amount_thb": topup["amount_thb"]}

        code = normalize_voucher_code(voucher)
        redeemed = self.truemoney.redeem(code)
        if redeemed["amount_thb"] < total_sell_thb:
            raise StoreError(
                "INSUFFICIENT_VOUCHER_AMOUNT",
                f"ยอดซอง ฿{redeemed['amount_thb']} น้อยกว่าราคาสินค้า ฿{total_sell_thb} (รับเงินแล้ว กรุณาติดต่อร้าน)",
                {
                    "paid_thb": redeemed["amount_thb"],
                    "required_thb": total_sell_thb,
                    "voucher_id": redeemed.get("voucher_id"),
                },
            )

        idempotency_key = f"tm-{_hash_voucher(code)[:32]}"
        order = self.sdk.create_order(
            plan_id=plan["id"], quantity=qty, idempotency_key=idempotency_key
        )
        self._tag_keys_best_effort(order.get("keys", []), buyer_label)
        return {
            "ok": True,
            "mode": "stateless",
            "product_name": product["name"],
            "plan_name": plan["name"],
            "quantity": qty,
            "paid_thb": redeemed["amount_thb"],
            "sell_total_thb": total_sell_thb,
            "order_no": order["order_no"],
            "keys": order["keys"],
            "replayed": order.get("replayed", False),
        }

    def get_balance(self, *, platform: str, platform_user_id: str) -> int:
        if not self.has_wallet or self.db is None:
            raise StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)")
        return self.db.get_balance(platform, platform_user_id)

    def topup_with_angpao(self, *, platform: str, platform_user_id: str, voucher: str) -> dict[str, Any]:
        if not self.has_wallet or self.db is None:
            raise StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)")
        code = normalize_voucher_code(voucher)
        v_hash = _hash_voucher(code)
        if self.db.has_voucher_hash(v_hash):
            raise StoreError("DUPLICATE_VOUCHER", "ซองนี้ถูกใช้เติมเครดิตไปแล้ว")

        redeemed = self.truemoney.redeem(code)
        balance_thb = self.db.credit_topup(
            platform=platform,
            platform_user_id=platform_user_id,
            voucher_hash=v_hash,
            amount_thb=redeemed["amount_thb"],
        )
        return {
            "ok": True,
            "amount_thb": redeemed["amount_thb"],
            "balance_thb": balance_thb,
            "voucher_id": redeemed.get("voucher_id"),
        }

    def buy_from_balance(
        self,
        *,
        platform: str,
        platform_user_id: str,
        plan_id: str,
        quantity: int = 1,
        buyer_label: str = "",
    ) -> dict[str, Any]:
        if not self.has_wallet or self.db is None:
            raise StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)")
        qty = max(1, min(20, int(quantity or 1)))
        product, plan = self._find_plan(plan_id)

        if int(plan.get("stock") or 0) < qty:
            raise StoreError("OUT_OF_STOCK", f"สต็อกแพ็กเกจ {plan['name']} ไม่พอ (เหลือ {plan['stock']} คีย์)")

        total_sell_thb = int(plan["sell_price_thb"]) * qty
        user = self.db.ensure_user(platform, platform_user_id)
        ok, new_balance = self.db.deduct_balance(user["id"], total_sell_thb)
        if not ok:
            raise StoreError(
                "INSUFFICIENT_USER_BALANCE",
                f"เครดิตไม่พอ (มี ฿{new_balance} ต้องการ ฿{total_sell_thb})",
                {"balance_thb": new_balance, "required_thb": total_sell_thb},
            )

        try:
            order = self.sdk.create_order(
                plan_id=plan["id"],
                quantity=qty,
                idempotency_key=f"w-{user['id']}-{uuid.uuid4()}",
            )
        except Exception:
            self.db.refund_balance(user["id"], total_sell_thb)
            raise

        self.db.record_order(
            user_id=user["id"],
            erebus_order_no=order["order_no"],
            plan_id=plan["id"],
            plan_name=plan["name"],
            quantity=qty,
            sell_total_thb=total_sell_thb,
            keys=order["keys"],
        )
        self._tag_keys_best_effort(order.get("keys", []), buyer_label)
        return {
            "ok": True,
            "mode": "sqlite",
            "product_name": product["name"],
            "plan_name": plan["name"],
            "quantity": qty,
            "sell_total_thb": total_sell_thb,
            "balance_thb": new_balance,
            "order_no": order["order_no"],
            "keys": order["keys"],
        }

    def get_user_orders(self, *, platform: str, platform_user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        if not self.has_wallet or self.db is None:
            raise StoreError("WALLET_DISABLED", "ร้านนี้เปิดใช้งานโหมดไม่มี DB (stateless)")
        return self.db.get_user_orders(platform, platform_user_id, limit)

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
