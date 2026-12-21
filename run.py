#!/usr/bin/env python3
"""Standard launcher for Erebus Reseller Starter bots.

Usage:
  python run.py            # Interactive menu (loops until exit)
  python run.py discord    # Start Discord bot directly
  python run.py telegram   # Start Telegram bot directly
  python run.py check      # Verify .env & Erebus API connection
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
ENV_FILE = ROOT_DIR / ".env"
ENV_EXAMPLE = ROOT_DIR / ".env.example"
PYTHON_PKG_DIR = ROOT_DIR / "python"

if str(PYTHON_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_PKG_DIR))

from erebus_reseller import setup_logger

log = setup_logger("launcher", log_dir=ROOT_DIR / os.getenv("LOG_DIR", "logs"))


def ensure_env() -> bool:
    if not ENV_FILE.exists():
        shutil.copyfile(ENV_EXAMPLE, ENV_FILE)
        print("[Info] สร้างไฟล์ .env จาก .env.example ให้แล้ว!")
        print("-> กรุณาเปิดไฟล์ .env แล้วใส่ EREBUS_API_KEY, TRUEMONEY_PHONE และ Token ของบอท")
        return False

    try:
        from dotenv import load_dotenv
    except ImportError:
        print("[Error] ยังไม่ได้ติดตั้งแพ็กเกจ Python กรุณารัน: pip install -r requirements.txt")
        return False

    load_dotenv(ENV_FILE, override=True)
    api_key = os.getenv("EREBUS_API_KEY", "").strip()
    if not api_key or api_key.startswith("erb_live_xxxx"):
        print("[Error] กรุณาใส่ EREBUS_API_KEY จริงในไฟล์ .env")
        print("-> สร้างคีย์ได้ที่: https://erebus.zipher.space/dashboard (แท็บ API)")
        return False
    return True


def run_check() -> int:
    if not ensure_env():
        return 1
    from erebus_reseller import ErebusApiError, ResellerStore

    store = None
    try:
        store = ResellerStore.from_env()
        print(f"[Check] กำลังทดสอบเชื่อมต่อ {store.sdk.base_url} ...")
        me = store.sdk.get_me()
        catalog = store.get_catalog()
        r = me.get("reseller", {})
        print("[OK] เชื่อมต่อ Erebus API สำเร็จ!")
        print(f"  • บัญชี: {r.get('global_name') or r.get('username')} (ส่วนลด {r.get('reseller_discount_pct', 0)}%)")
        print(f"  • เครดิตคงเหลือ: ฿{r.get('balance_thb', 0):,}")
        print(f"  • โหมดร้านค้า: {store.mode} | TrueMoney: {store.truemoney.mode}")
        print(f"  • จำนวนสินค้า: {len(catalog)} รายการ")
        log.info(
            "API check OK | user=%s balance=%s mode=%s products=%s",
            r.get("global_name") or r.get("username"),
            r.get("balance_thb", 0),
            store.mode,
            len(catalog),
        )
        return 0
    except ErebusApiError as err:
        log.error("API check failed (%s): %s", err.code, err)
        return 1
    except Exception as err:
        log.exception("Unexpected error during API check: %s", err)
        return 1
    finally:
        if store is not None:
            try:
                store.close()
            except Exception:
                pass


def run_bot(target: str) -> int:
    if not ensure_env():
        return 1

    if target == "discord":
        if not os.getenv("DISCORD_BOT_TOKEN", "").strip():
            print("[Error] กรุณาใส่ DISCORD_BOT_TOKEN ในไฟล์ .env ก่อนเปิดบอท Discord")
            return 1
        script = ROOT_DIR / "bots" / "discord" / "bot.py"
    elif target == "telegram":
        if not os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
            print("[Error] กรุณาใส่ TELEGRAM_BOT_TOKEN ในไฟล์ .env ก่อนเปิดบอท Telegram")
            return 1
        script = ROOT_DIR / "bots" / "telegram" / "bot.py"
    else:
        print(f"[Error] ไม่รู้จักคำสั่ง: {target} (ใช้ได้เฉพาะ discord, telegram, check)")
        return 1

    log.info("Starting %s bot", target)
    try:
        code = subprocess.call([sys.executable, str(script)])
        if code != 0:
            log.error("%s bot exited with code %s (ดูรายละเอียดใน logs/%s.log)", target, code, target)
        return code
    except KeyboardInterrupt:
        log.info("Stopped %s bot by user", target)
        return 0
    except Exception as err:
        log.exception("Failed to start %s bot: %s", target, err)
        return 1


def pause_for_menu() -> None:
    print()
    try:
        input("กด Enter เพื่อกลับหน้าเมนู...")
    except (EOFError, KeyboardInterrupt):
        pass


def interactive_menu() -> int:
    while True:
        print()
        print("==========================================")
        print("  Erebus Reseller Starter — Bot Launcher  ")
        print("==========================================")
        print("  1) เปิดบอท Discord")
        print("  2) เปิดบอท Telegram")
        print("  3) ทดสอบการเชื่อมต่อ Erebus API (check)")
        print("  0) ออก")
        print("------------------------------------------")
        try:
            choice = input("เลือกหมายเลข (1/2/3/0): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nออกเรียบร้อยครับ")
            return 0

        print()
        try:
            if choice == "1":
                run_bot("discord")
                pause_for_menu()
            elif choice == "2":
                run_bot("telegram")
                pause_for_menu()
            elif choice == "3":
                run_check()
                pause_for_menu()
            elif choice == "0":
                print("ออกเรียบร้อยครับ")
                return 0
            else:
                print("[Error] กรุณาเลือกหมายเลข 1, 2, 3 หรือ 0 เท่านั้น")
                pause_for_menu()
        except Exception as err:
            print(f"[Error] เกิดข้อผิดพลาดไม่คาดคิด: {err}")
            traceback.print_exc()
            pause_for_menu()


def main() -> int:
    if len(sys.argv) < 2:
        return interactive_menu()
    cmd = sys.argv[1].strip().lower()
    if cmd == "check":
        return run_check()
    return run_bot(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
