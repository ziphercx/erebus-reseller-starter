import json
import unittest
import urllib.parse

from erebus_reseller import (
    ErebusApiError,
    ErebusResellerClient,
    ResellerStore,
    StoreError,
    TrueMoneyClient,
    TrueMoneyError,
    normalize_phone,
    normalize_voucher_code,
)


def make_mock_sdk(*, fail_order: bool = False) -> ErebusResellerClient:
    def transport(method, url, headers, body, timeout):
        path = urllib.parse.urlparse(url).path
        if path == "/api/v1/reseller/products":
            return 200, json.dumps(
                {
                    "ok": True,
                    "reseller_discount_pct": 70,
                    "products": [
                        {
                            "id": "prod-1",
                            "slug": "erebus-onestate",
                            "name": "Erebus OneState",
                            "platform": "Android",
                            "plans": [
                                {
                                    "id": "plan-1d",
                                    "slug": "1d",
                                    "name": "1 วัน",
                                    "duration_hours": 24,
                                    "regular_price_thb": 59,
                                    "reseller_price_thb": 20,
                                    "stock": 10,
                                    "max_per_order": 10,
                                }
                            ],
                        }
                    ],
                }
            )
        if path == "/api/v1/reseller/orders" and method == "POST":
            if fail_order:
                return 409, json.dumps({"ok": False, "error": "INSUFFICIENT_BALANCE"})
            return 200, json.dumps(
                {
                    "ok": True,
                    "replayed": False,
                    "order_id": "ord-1",
                    "order_no": "ERB-2026-PY1",
                    "total_thb": 20,
                    "new_balance_thb": 980,
                    "keys": [{"license_id": "lic-1", "key_code": "EREBUS-PY-KEY1"}],
                }
            )
        return 200, json.dumps({"ok": True})

    return ErebusResellerClient("erb_live_mock", transport=transport)


class TestErebusPythonCore(unittest.TestCase):
    def test_voucher_and_phone_validation(self):
        code = normalize_voucher_code(
            "https://gift.truemoney.com/campaign/?v=019a1234567890abcdef1234567890"
        )
        self.assertEqual(code, "019a1234567890abcdef1234567890")
        self.assertEqual(normalize_phone("081-234-5678"), "0812345678")
        with self.assertRaises(TrueMoneyError):
            normalize_voucher_code("https://evil.com/?v=019a1234567890abcdef1234567890")

    def test_stateless_buy_with_angpao(self):
        store = ResellerStore(
            sdk=make_mock_sdk(),
            truemoney=TrueMoneyClient(mode="mock", mock_amount=60),
            mode="stateless",
        )
        self.assertFalse(store.has_wallet)
        res = store.buy_with_angpao(
            voucher="019a1234567890abcdef1234567890",
            plan_id="1d",
            quantity=1,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "stateless")
        self.assertEqual(res["keys"][0]["key_code"], "EREBUS-PY-KEY1")

    def test_sqlite_wallet_topup_buy_and_refund(self):
        store = ResellerStore(
            sdk=make_mock_sdk(),
            truemoney=TrueMoneyClient(mode="mock", mock_amount=100),
            mode="sqlite",
            sqlite_path=":memory:",
        )
        self.assertTrue(store.has_wallet)
        topup = store.topup_with_angpao(
            platform="discord",
            platform_user_id="u1",
            voucher="019a1234567890abcdef1234567890",
        )
        self.assertEqual(topup["balance_thb"], 100)

        with self.assertRaises(StoreError) as ctx:
            store.topup_with_angpao(
                platform="discord",
                platform_user_id="u1",
                voucher="019a1234567890abcdef1234567890",
            )
        self.assertEqual(ctx.exception.code, "DUPLICATE_VOUCHER")

        order = store.buy_from_balance(
            platform="discord",
            platform_user_id="u1",
            plan_id="1d",
        )
        self.assertEqual(order["balance_thb"], 41)
        self.assertEqual(len(store.get_user_orders(platform="discord", platform_user_id="u1")), 1)
        store.close()

        failing = ResellerStore(
            sdk=make_mock_sdk(fail_order=True),
            truemoney=TrueMoneyClient(mode="mock", mock_amount=100),
            mode="sqlite",
            sqlite_path=":memory:",
        )
        failing.topup_with_angpao(
            platform="telegram",
            platform_user_id="tg1",
            voucher="019b1234567890abcdef1234567890",
        )
        with self.assertRaises(ErebusApiError):
            failing.buy_from_balance(platform="telegram", platform_user_id="tg1", plan_id="1d")
        self.assertEqual(failing.get_balance(platform="telegram", platform_user_id="tg1"), 100)
        failing.close()


if __name__ == "__main__":
    unittest.main()
