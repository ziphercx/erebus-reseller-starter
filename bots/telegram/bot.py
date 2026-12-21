from __future__ import annotations

import asyncio
import html
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
PYTHON_PKG_DIR = ROOT_DIR / "python"
if str(PYTHON_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_PKG_DIR))

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from erebus_reseller import (
    ErebusApiError,
    ResellerStore,
    StoreError,
    TrueMoneyError,
    setup_logger,
)

load_dotenv(ROOT_DIR / ".env")
log = setup_logger("telegram", log_dir=ROOT_DIR / os.getenv("LOG_DIR", "logs"))

SHOP_NAME = os.getenv("SHOP_NAME", "Erebus Reseller Shop")
ADMIN_IDS = {
    x.strip() for x in os.getenv("TELEGRAM_ADMIN_IDS", "").split(",") if x.strip()
}

store = ResellerStore.from_env()


def build_shop_message(catalog: list[dict]) -> tuple[str, InlineKeyboardMarkup]:
    mode_label = "เครดิต (SQLite)" if store.has_wallet else "ซอง TrueMoney (รับคีย์ทันที)"
    lines = [
        f"🛒 <b>{html.escape(SHOP_NAME)}</b>",
        f"โหมดชำระเงิน: <b>{mode_label}</b>",
        "",
    ]
    keyboard: list[list[InlineKeyboardButton]] = []

    for product in catalog:
        lines.append(f"📦 <b>{html.escape(product['name'])}</b>")
        for plan in product["plans"]:
            stock = int(plan.get("stock") or 0)
            status = f"เหลือ {stock}" if stock > 0 else "หมด"
            lines.append(f"• {html.escape(plan['name'])} — <b>฿{plan['sell_price_thb']}</b> ({status})")
            if stock > 0:
                keyboard.append(
                    [
                        InlineKeyboardButton(
                            f"ซื้อ {plan['name']} — ฿{plan['sell_price_thb']} (เหลือ {stock})",
                            callback_data=f"buy:{plan['id']}",
                        )
                    ]
                )
        lines.append("")

    actions = [InlineKeyboardButton("🔄 รีเฟรชสต็อก", callback_data="refresh")]
    if store.has_wallet:
        actions.append(InlineKeyboardButton("💰 เช็คเครดิต", callback_data="balance"))
    keyboard.append(actions)

    return "\n".join(lines).strip(), InlineKeyboardMarkup(keyboard)


def format_order_html(order: dict) -> str:
    keys_html = "\n".join(f"<code>{html.escape(k['key_code'])}</code>" for k in order["keys"])
    text = (
        f"✅ <b>สั่งซื้อสำเร็จ!</b>\n"
        f"{html.escape(order['product_name'])} — {html.escape(order['plan_name'])} × {order['quantity']}\n"
        f"เลขออเดอร์: <code>{html.escape(order['order_no'])}</code>\n"
        f"ยอดชำระ: <b>฿{order['sell_total_thb']}</b>\n\n"
        f"🔑 <b>คีย์ของคุณ (แตะเพื่อคัดลอก):</b>\n{keys_html}"
    )
    if "balance_thb" in order:
        text += f"\n\n💰 เครดิตคงเหลือ: <b>฿{order['balance_thb']}</b>"
    return text


async def cmd_shop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        catalog = await asyncio.to_thread(store.get_catalog)
        text, markup = build_shop_message(catalog)
        await update.effective_message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=markup
        )
    except ErebusApiError as err:
        await update.effective_message.reply_text(f"❌ โหลดสินค้าไม่สำเร็จ: {err}")


async def cmd_balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not store.has_wallet:
        await update.effective_message.reply_text(
            "ℹ️ ร้านนี้เปิดโหมดซื้อตรงด้วยซอง TrueMoney ใช้คำสั่ง /shop เพื่อเลือกแพ็กเกจได้เลยครับ"
        )
        return
    uid = str(update.effective_user.id)
    bal = await asyncio.to_thread(store.get_balance, platform="telegram", platform_user_id=uid)
    orders = await asyncio.to_thread(
        store.get_user_orders, platform="telegram", platform_user_id=uid, limit=5
    )
    lines = [f"💰 เครดิตคงเหลือของคุณ: <b>฿{bal}</b>"]
    if orders:
        lines.append("\n<b>ประวัติซื้อล่าสุด:</b>")
        for o in orders:
            lines.append(f"• <code>{o['order_no']}</code> — {o['plan_name']} (฿{o['sell_total_thb']})")
    lines.append("\nเติมเงิน: พิมพ์ <code>/topup ลิงก์ซองTrueMoney</code>")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def cmd_topup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not store.has_wallet:
        await update.effective_message.reply_text(
            "ℹ️ โหมดไม่มี DB (stateless) กดเลือกแพ็กเกจจาก /shop แล้วส่งลิงก์ซองได้เลยครับ"
        )
        return
    if not context.args:
        await update.effective_message.reply_text(
            "🧧 วิธีเติมเงิน: พิมพ์ <code>/topup https://gift.truemoney.com/campaign/?v=...</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    uid = str(update.effective_user.id)
    try:
        res = await asyncio.to_thread(
            store.topup_with_angpao,
            platform="telegram",
            platform_user_id=uid,
            voucher=context.args[0],
        )
        log.info("TOPUP_OK user=%s amount=%s balance=%s", uid, res["amount_thb"], res["balance_thb"])
        await update.effective_message.reply_text(
            f"✅ เติมเงินสำเร็จ <b>+฿{res['amount_thb']}</b>\n💰 เครดิตคงเหลือ: <b>฿{res['balance_thb']}</b>",
            parse_mode=ParseMode.HTML,
        )
    except (StoreError, TrueMoneyError) as err:
        log.warning("TOPUP_FAIL user=%s code=%s msg=%s", uid, getattr(err, "code", "UNKNOWN"), err)
        await update.effective_message.reply_text(f"❌ เติมเงินไม่สำเร็จ: {err}")


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if str(update.effective_user.id) not in ADMIN_IDS:
        await update.effective_message.reply_text("⛔ คำสั่งนี้สำหรับแอดมินร้านเท่านั้น")
        return
    try:
        me = await asyncio.to_thread(store.sdk.get_me)
        r = me["reseller"]
        text = (
            f"🛡️ <b>สถานะบัญชี Reseller</b>\n"
            f"• เครดิต Erebus: <b>฿{r.get('balance_thb', 0):,}</b>\n"
            f"• ใช้จ่ายวันนี้: <b>฿{r.get('today_spent_thb', 0):,}</b>\n"
            f"• ส่วนลด Reseller: <b>{r.get('reseller_discount_pct', 0)}%</b>\n"
            f"• คีย์ทั้งหมด / ใช้งานอยู่: <b>{r.get('total_keys', 0)} / {r.get('active_keys', 0)}</b>\n"
            f"• Store Mode: <code>{store.mode}</code>"
        )
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)
    except ErebusApiError as err:
        await update.effective_message.reply_text(f"❌ ดึงข้อมูลไม่สำเร็จ: {err}")


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    uid = str(query.from_user.id)
    username = query.from_user.username or query.from_user.full_name

    if data == "refresh":
        catalog = await asyncio.to_thread(store.get_catalog)
        text, markup = build_shop_message(catalog)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
        return

    if data == "balance" and store.has_wallet:
        bal = await asyncio.to_thread(store.get_balance, platform="telegram", platform_user_id=uid)
        await query.message.reply_text(f"💰 เครดิตคงเหลือของคุณ: <b>฿{bal}</b>", parse_mode=ParseMode.HTML)
        return

    if data.startswith("buy:"):
        plan_id = data.split(":", 1)[1]
        if store.has_wallet:
            try:
                order = await asyncio.to_thread(
                    store.buy_from_balance,
                    platform="telegram",
                    platform_user_id=uid,
                    plan_id=plan_id,
                    quantity=1,
                    buyer_label=f"Telegram @{username} ({uid})",
                )
                log.info(
                    "WALLET_ORDER_OK user=%s(%s) order=%s plan=%s total=%s",
                    username,
                    uid,
                    order["order_no"],
                    order["plan_name"],
                    order["sell_total_thb"],
                )
                await query.message.reply_text(format_order_html(order), parse_mode=ParseMode.HTML)
            except (StoreError, ErebusApiError) as err:
                log.warning(
                    "WALLET_ORDER_FAIL user=%s(%s) plan=%s code=%s msg=%s",
                    username,
                    uid,
                    plan_id,
                    getattr(err, "code", "UNKNOWN"),
                    err,
                )
                await query.message.reply_text(f"❌ {err}")
            return

        # Stateless mode: remember selected plan and ask for Angpao link
        context.user_data["pending_plan_id"] = plan_id
        await query.message.reply_text(
            "🧧 ส่ง<b>ลิงก์ซองของขวัญ TrueMoney</b> มาในแชทนี้ได้เลยครับ ระบบจะตรวจยอดและส่งคีย์ให้ทันที",
            parse_mode=ParseMode.HTML,
        )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.effective_message.text or "").strip()
    if "gift.truemoney.com" not in text and not context.user_data.get("pending_plan_id"):
        return

    uid = str(update.effective_user.id)
    username = update.effective_user.username or update.effective_user.full_name
    pending_plan = context.user_data.pop("pending_plan_id", None)

    if pending_plan:
        try:
            order = await asyncio.to_thread(
                store.buy_with_angpao,
                voucher=text,
                plan_id=pending_plan,
                quantity=1,
                platform="telegram",
                platform_user_id=uid,
                buyer_label=f"Telegram @{username} ({uid})",
            )
            log.info(
                "ORDER_OK user=%s(%s) order=%s plan=%s total=%s",
                username,
                uid,
                order["order_no"],
                order["plan_name"],
                order["sell_total_thb"],
            )
            await update.effective_message.reply_text(
                format_order_html(order), parse_mode=ParseMode.HTML
            )
        except (StoreError, TrueMoneyError, ErebusApiError) as err:
            log.warning(
                "ORDER_FAIL user=%s(%s) plan=%s code=%s msg=%s",
                username,
                uid,
                pending_plan,
                getattr(err, "code", "UNKNOWN"),
                err,
            )
            await update.effective_message.reply_text(f"❌ {err}")
        return

    if store.has_wallet and "gift.truemoney.com" in text:
        try:
            res = await asyncio.to_thread(
                store.topup_with_angpao,
                platform="telegram",
                platform_user_id=uid,
                voucher=text,
            )
            await update.effective_message.reply_text(
                f"✅ เติมเงินสำเร็จ <b>+฿{res['amount_thb']}</b>\n💰 เครดิตคงเหลือ: <b>฿{res['balance_thb']}</b>",
                parse_mode=ParseMode.HTML,
            )
        except (StoreError, TrueMoneyError) as err:
            await update.effective_message.reply_text(f"❌ เติมเงินไม่สำเร็จ: {err}")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("Unhandled Telegram error: %s", context.error)


async def on_startup(app: Application) -> None:
    commands = [
        BotCommand("shop", "เปิดหน้าร้านเลือกซื้อคีย์"),
        BotCommand("balance", "เช็คเครดิตและประวัติซื้อ"),
        BotCommand("topup", "เติมเครดิตด้วยซอง TrueMoney"),
        BotCommand("admin", "เช็คสถานะบัญชี Reseller (แอดมิน)"),
    ]
    await app.bot.set_my_commands(commands)
    me = await app.bot.get_me()
    log.info("Telegram bot ready: @%s | STORE_MODE=%s", me.username, store.mode)
    print("\n============================================================")
    print(f"  ✅ Telegram Bot พร้อมใช้งานแล้ว: @{me.username}")
    print(f"  • ลิงก์เปิดบอท: https://t.me/{me.username}")
    print(f"  • ร้านค้า: {SHOP_NAME} | โหมด: {store.mode} | TrueMoney: {store.truemoney.mode}")
    print("  • คำสั่งทั้งหมด: /start, /shop, /topup, /balance, /admin")
    print("============================================================\n")


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        log.error("TELEGRAM_BOT_TOKEN is missing in .env")
        sys.exit(1)

    log.info("Starting Telegram bot | STORE_MODE=%s", store.mode)
    app = Application.builder().token(token).post_init(on_startup).build()
    app.add_handler(CommandHandler(["start", "shop"], cmd_shop))
    app.add_handler(CommandHandler("balance", cmd_balance))
    app.add_handler(CommandHandler("topup", cmd_topup))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
