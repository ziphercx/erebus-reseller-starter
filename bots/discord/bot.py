from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
PYTHON_PKG_DIR = ROOT_DIR / "python"
if str(PYTHON_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_PKG_DIR))

import discord
from discord import app_commands

from erebus_reseller import (
    ErebusApiError,
    ResellerStore,
    StoreError,
    TrueMoneyError,
    setup_logger,
)

load_dotenv(ROOT_DIR / ".env")
log = setup_logger("discord", log_dir=ROOT_DIR / os.getenv("LOG_DIR", "logs"))

SHOP_NAME = os.getenv("SHOP_NAME", "Erebus Reseller Shop")
ADMIN_IDS = {
    x.strip() for x in os.getenv("DISCORD_ADMIN_IDS", "").split(",") if x.strip()
}
CONFIG_PATH = ROOT_DIR / "data" / "discord_config.json"

COLOR_PRIMARY = 0x8B5CF6
COLOR_SUCCESS = 0x22C55E
COLOR_ERROR = 0xEF4444
COLOR_INFO = 0x38BDF8

store = ResellerStore.from_env()


def load_bot_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_bot_config(data: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def is_admin(interaction: discord.Interaction) -> bool:
    if str(interaction.user.id) in ADMIN_IDS:
        return True
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and (perms.administrator or perms.manage_guild))


def format_panel_embed() -> discord.Embed:
    mode_desc = (
        "1. กดปุ่ม **🧧 เติมเงิน** เพื่อเติมเครดิตด้วยซอง TrueMoney\n"
        "2. กดปุ่ม **🛒 ซื้อคีย์** แล้วเลือกแพ็กเกจที่ต้องการ\n"
        "3. รับคีย์ทันทีแบบส่วนตัว + ส่งสำรองเข้า DM"
        if store.has_wallet
        else (
            "1. กดปุ่ม **🛒 ซื้อคีย์** แล้วเลือกแพ็กเกจที่ต้องการ\n"
            "2. วางลิงก์ซองของขวัญ TrueMoney ในหน้าต่างที่เด้งขึ้นมา\n"
            "3. รับคีย์ทันทีแบบส่วนตัว + ส่งสำรองเข้า DM"
        )
    )
    embed = discord.Embed(
        title=f"🛒 {SHOP_NAME}",
        description=f"ระบบสั่งซื้อคีย์อัตโนมัติ 24 ชม.\n\n**วิธีสั่งซื้อ:**\n{mode_desc}",
        color=COLOR_PRIMARY,
    )
    embed.set_footer(text=f"Mode: {store.mode} • Powered by Erebus Reseller API")
    return embed


def format_catalog_embed(catalog: list[dict]) -> discord.Embed:
    embed = discord.Embed(
        title=f"📦 รายการสินค้าและสต็อก — {SHOP_NAME}",
        color=COLOR_PRIMARY,
    )
    for product in catalog:
        lines = []
        for plan in product["plans"]:
            stock = int(plan.get("stock") or 0)
            badge = f"เหลือ `{stock}` คีย์" if stock > 0 else "หมดชั่วคราว"
            lines.append(f"• **{plan['name']}** — **฿{plan['sell_price_thb']}** ({badge})")
        embed.add_field(
            name=f"{product['name']} ({product.get('platform', 'Android')})",
            value="\n".join(lines) or "ยังไม่มีแพ็กเกจ",
            inline=False,
        )
    embed.set_footer(text="ราคาและสต็อกอัปเดตแบบเรียลไทม์")
    return embed


def format_order_embed(order: dict) -> discord.Embed:
    keys_text = "\n".join(f"`{k['key_code']}`" for k in order["keys"])
    embed = discord.Embed(
        title="✅ สั่งซื้อสำเร็จ!",
        description=f"**{order['product_name']} — {order['plan_name']}** × {order['quantity']}\n\n**คีย์ของคุณ:**\n{keys_text}",
        color=COLOR_SUCCESS,
    )
    embed.add_field(name="เลขออเดอร์", value=f"`{order['order_no']}`", inline=True)
    embed.add_field(name="ยอดชำระ", value=f"฿{order['sell_total_thb']}", inline=True)
    if "balance_thb" in order:
        embed.add_field(name="เครดิตคงเหลือ", value=f"฿{order['balance_thb']}", inline=True)
    embed.set_footer(text="กรุณาเก็บคีย์นี้ไว้เป็นความลับ")
    return embed


async def send_dm_backup(user: discord.abc.User, embed: discord.Embed) -> None:
    try:
        await user.send(embed=embed)
    except Exception:
        pass


async def send_admin_log(guild: discord.Guild | None, title: str, fields: list[tuple[str, str]], color: int = COLOR_INFO) -> None:
    cfg = load_bot_config()
    guild_cfg = cfg.get(str(guild.id), {}) if guild else {}
    channel_id = guild_cfg.get("log_channel_id") or os.getenv("DISCORD_LOG_CHANNEL_ID", "").strip()
    if not channel_id or not str(channel_id).isdigit():
        return
    channel = client.get_channel(int(channel_id))
    if channel is None:
        try:
            channel = await client.fetch_channel(int(channel_id))
        except Exception:
            return
    embed = discord.Embed(title=title, color=color)
    for name, value in fields:
        embed.add_field(name=name, value=value, inline=True)
    try:
        await channel.send(embed=embed)
    except Exception as err:
        log.warning("Failed to send admin log to channel %s: %s", channel_id, err)


class AngpaoBuyModal(discord.ui.Modal):
    def __init__(self, plan_id: str, plan_label: str, sell_price: int) -> None:
        super().__init__(title=f"ซื้อ {plan_label} (฿{sell_price})")
        self.plan_id = plan_id
        self.voucher_input = discord.ui.TextInput(
            label="ลิงก์ซองของขวัญ TrueMoney",
            placeholder="https://gift.truemoney.com/campaign/?v=...",
            required=True,
            max_length=200,
        )
        self.add_item(self.voucher_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            order = await asyncio.to_thread(
                store.buy_with_angpao,
                voucher=self.voucher_input.value.strip(),
                plan_id=self.plan_id,
                quantity=1,
                platform="discord",
                platform_user_id=str(interaction.user.id),
                buyer_label=f"Discord {interaction.user.name} ({interaction.user.id})",
            )
            embed = format_order_embed(order)
            log.info(
                "ORDER_OK user=%s(%s) order=%s plan=%s qty=%s paid=%s",
                interaction.user.name,
                interaction.user.id,
                order["order_no"],
                order["plan_name"],
                order["quantity"],
                order["sell_total_thb"],
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            await send_dm_backup(interaction.user, embed)
            await send_admin_log(
                interaction.guild,
                "🛒 มีคำสั่งซื้อใหม่ (TrueMoney)",
                [
                    ("ผู้ซื้อ", f"<@{interaction.user.id}> (`{interaction.user.name}`)"),
                    ("แพ็กเกจ", f"{order['plan_name']} × {order['quantity']}"),
                    ("ยอดชำระ", f"฿{order['sell_total_thb']}"),
                    ("เลขออเดอร์", f"`{order['order_no']}`"),
                ],
                color=COLOR_SUCCESS,
            )
        except (StoreError, TrueMoneyError, ErebusApiError) as err:
            log.warning(
                "ORDER_FAIL user=%s(%s) plan=%s code=%s msg=%s",
                interaction.user.name,
                interaction.user.id,
                self.plan_id,
                getattr(err, "code", "UNKNOWN"),
                err,
            )
            await interaction.followup.send(
                embed=discord.Embed(title="❌ ไม่สามารถสั่งซื้อได้", description=str(err), color=COLOR_ERROR),
                ephemeral=True,
            )


class TopupModal(discord.ui.Modal, title="เติมเครดิตด้วยซอง TrueMoney"):
    voucher_input = discord.ui.TextInput(
        label="ลิงก์ซองของขวัญ TrueMoney",
        placeholder="https://gift.truemoney.com/campaign/?v=...",
        required=True,
        max_length=200,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            res = await asyncio.to_thread(
                store.topup_with_angpao,
                platform="discord",
                platform_user_id=str(interaction.user.id),
                voucher=self.voucher_input.value.strip(),
            )
            log.info(
                "TOPUP_OK user=%s(%s) amount=%s balance=%s",
                interaction.user.name,
                interaction.user.id,
                res["amount_thb"],
                res["balance_thb"],
            )
            embed = discord.Embed(
                title="✅ เติมเงินสำเร็จ!",
                description=f"ได้รับเครดิต **+฿{res['amount_thb']}**\nยอดเครดิตคงเหลือ: **฿{res['balance_thb']}**",
                color=COLOR_SUCCESS,
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            await send_admin_log(
                interaction.guild,
                "🧧 มีการเติมเครดิตใหม่",
                [
                    ("ผู้ใช้", f"<@{interaction.user.id}> (`{interaction.user.name}`)"),
                    ("จำนวนเงิน", f"+฿{res['amount_thb']}"),
                    ("ยอดคงเหลือ", f"฿{res['balance_thb']}"),
                ],
                color=COLOR_INFO,
            )
        except (StoreError, TrueMoneyError) as err:
            log.warning(
                "TOPUP_FAIL user=%s(%s) code=%s msg=%s",
                interaction.user.name,
                interaction.user.id,
                getattr(err, "code", "UNKNOWN"),
                err,
            )
            await interaction.followup.send(
                embed=discord.Embed(title="❌ เติมเงินไม่สำเร็จ", description=str(err), color=COLOR_ERROR),
                ephemeral=True,
            )


class PlanSelect(discord.ui.Select):
    def __init__(self, plans: list[dict]) -> None:
        self.plan_map = {p["id"]: p for p in plans}
        options = [
            discord.SelectOption(
                label=f"{p['name']} — ฿{p['sell_price_thb']}",
                description=f"{p['_product_name']} | เหลือ {p['stock']} คีย์",
                value=p["id"],
            )
            for p in plans[:25]
        ]
        super().__init__(
            placeholder="เลือกแพ็กเกจที่ต้องการซื้อ...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        plan = self.plan_map[self.values[0]]
        if not store.has_wallet:
            await interaction.response.send_modal(
                AngpaoBuyModal(plan["id"], plan["name"], plan["sell_price_thb"])
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            order = await asyncio.to_thread(
                store.buy_from_balance,
                platform="discord",
                platform_user_id=str(interaction.user.id),
                plan_id=plan["id"],
                quantity=1,
                buyer_label=f"Discord {interaction.user.name} ({interaction.user.id})",
            )
            embed = format_order_embed(order)
            log.info(
                "WALLET_ORDER_OK user=%s(%s) order=%s plan=%s total=%s bal=%s",
                interaction.user.name,
                interaction.user.id,
                order["order_no"],
                order["plan_name"],
                order["sell_total_thb"],
                order.get("balance_thb"),
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            await send_dm_backup(interaction.user, embed)
            await send_admin_log(
                interaction.guild,
                "🛒 มีคำสั่งซื้อใหม่ (เครดิต)",
                [
                    ("ผู้ซื้อ", f"<@{interaction.user.id}> (`{interaction.user.name}`)"),
                    ("แพ็กเกจ", f"{order['plan_name']} × {order['quantity']}"),
                    ("ยอดชำระ", f"฿{order['sell_total_thb']}"),
                    ("เลขออเดอร์", f"`{order['order_no']}`"),
                ],
                color=COLOR_SUCCESS,
            )
        except (StoreError, ErebusApiError) as err:
            log.warning(
                "WALLET_ORDER_FAIL user=%s(%s) plan=%s code=%s msg=%s",
                interaction.user.name,
                interaction.user.id,
                plan["id"],
                getattr(err, "code", "UNKNOWN"),
                err,
            )
            await interaction.followup.send(
                embed=discord.Embed(title="❌ ไม่สามารถสั่งซื้อได้", description=str(err), color=COLOR_ERROR),
                ephemeral=True,
            )


class BuySelectView(discord.ui.View):
    def __init__(self, catalog: list[dict]) -> None:
        super().__init__(timeout=180)
        flat_plans = [
            {**plan, "_product_name": product["name"]}
            for product in catalog
            for plan in product["plans"]
            if int(plan.get("stock") or 0) > 0
        ]
        if flat_plans:
            self.add_item(PlanSelect(flat_plans))


class PersistentShopView(discord.ui.View):
    """Persistent panel buttons that survive bot restarts."""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        if not store.has_wallet:
            self.remove_item(self.btn_topup)
            self.remove_item(self.btn_balance)

    @discord.ui.button(
        label="ซื้อคีย์",
        emoji="🛒",
        style=discord.ButtonStyle.primary,
        custom_id="erebus:shop:buy",
    )
    async def btn_buy(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            catalog = await asyncio.to_thread(store.get_catalog)
            view = BuySelectView(catalog)
            if not view.children:
                await interaction.followup.send("⚠️ ขณะนี้สต็อกสินค้าหมดชั่วคราวครับ", ephemeral=True)
                return
            await interaction.followup.send(
                embed=format_catalog_embed(catalog), view=view, ephemeral=True
            )
        except ErebusApiError as err:
            await interaction.followup.send(f"❌ โหลดรายการสินค้าไม่สำเร็จ: {err}", ephemeral=True)

    @discord.ui.button(
        label="เช็คสต็อก",
        emoji="📦",
        style=discord.ButtonStyle.secondary,
        custom_id="erebus:shop:stock",
    )
    async def btn_stock(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            catalog = await asyncio.to_thread(store.get_catalog)
            await interaction.followup.send(embed=format_catalog_embed(catalog), ephemeral=True)
        except ErebusApiError as err:
            await interaction.followup.send(f"❌ โหลดสต็อกไม่สำเร็จ: {err}", ephemeral=True)

    @discord.ui.button(
        label="เติมเงิน",
        emoji="🧧",
        style=discord.ButtonStyle.success,
        custom_id="erebus:shop:topup",
    )
    async def btn_topup(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not store.has_wallet:
            await interaction.response.send_message("ℹ️ โหมดนี้ไม่ต้องเติมเงิน กดปุ่มซื้อคีย์ได้เลยครับ", ephemeral=True)
            return
        await interaction.response.send_modal(TopupModal())

    @discord.ui.button(
        label="เช็คเครดิต",
        emoji="💰",
        style=discord.ButtonStyle.secondary,
        custom_id="erebus:shop:balance",
    )
    async def btn_balance(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not store.has_wallet:
            await interaction.response.send_message("ℹ️ โหมด stateless ไม่เก็บยอดเครดิตค้างครับ", ephemeral=True)
            return
        bal = await asyncio.to_thread(
            store.get_balance, platform="discord", platform_user_id=str(interaction.user.id)
        )
        orders = await asyncio.to_thread(
            store.get_user_orders, platform="discord", platform_user_id=str(interaction.user.id), limit=5
        )
        lines = [
            f"• `{o['order_no']}` — {o['plan_name']} × {o['quantity']} (฿{o['sell_total_thb']})"
            for o in orders
        ]
        embed = discord.Embed(title="💰 บัญชีของคุณ", description=f"เครดิตคงเหลือ: **฿{bal}**", color=COLOR_PRIMARY)
        if lines:
            embed.add_field(name="ประวัติซื้อล่าสุด", value="\n".join(lines), inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class ErebusBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        self.add_view(PersistentShopView())
        guild_id = os.getenv("DISCORD_GUILD_ID", "").strip()
        if guild_id.isdigit():
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("Synced slash commands to guild %s", guild_id)
        else:
            await self.tree.sync()
            log.info("Synced global slash commands")


client = ErebusBot()


@client.event
async def on_ready() -> None:
    invite_url = (
        f"https://discord.com/oauth2/authorize?client_id={client.user.id}"
        "&permissions=2147568640&scope=bot%20applications.commands"
    )
    log.info("Logged in as %s (ID: %s) | Servers: %s | STORE_MODE=%s", client.user, client.user.id, len(client.guilds), store.mode)
    print("\n============================================================")
    print(f"  ✅ Discord Bot พร้อมใช้งานแล้ว: {client.user}")
    print(f"  • ร้านค้า: {SHOP_NAME} | โหมด: {store.mode} | TrueMoney: {store.truemoney.mode}")
    print(f"  • ลิงก์เชิญบอทเข้าเซิร์ฟเวอร์:\n    {invite_url}")
    print("  • วิธีติดตั้งแผงร้านค้าถาวร: พิมพ์คำสั่ง /setup ในห้อง Discord ที่ต้องการ")
    print("  • คำสั่งทั้งหมด: /setup, /shop, /stock, /topup, /balance, /admin")
    print("============================================================\n")


@client.tree.command(name="setup", description="ติดตั้งแผงร้านค้าถาวรในห้องนี้ + ตั้งห้องแจ้งเตือนออเดอร์ (แอดมิน)")
@app_commands.describe(
    channel="ห้องที่ต้องการวางแผงร้านค้า (เว้นว่าง = ห้องปัจจุบัน)",
    log_channel="ห้องแจ้งเตือนออเดอร์และเติมเงินสำหรับแอดมิน (ไม่บังคับ)",
)
async def cmd_setup(
    interaction: discord.Interaction,
    channel: discord.TextChannel | None = None,
    log_channel: discord.TextChannel | None = None,
) -> None:
    if not is_admin(interaction):
        await interaction.response.send_message(
            "⛔ เฉพาะแอดมินเซิร์ฟเวอร์หรือผู้ที่มีชื่อใน `DISCORD_ADMIN_IDS` เท่านั้น", ephemeral=True
        )
        return

    target_ch = channel or interaction.channel
    await interaction.response.defer(ephemeral=True)
    try:
        msg = await target_ch.send(embed=format_panel_embed(), view=PersistentShopView())
        cfg = load_bot_config()
        guild_key = str(interaction.guild_id)
        entry = cfg.get(guild_key, {})
        entry["shop_channel_id"] = target_ch.id
        entry["shop_message_id"] = msg.id
        if log_channel is not None:
            entry["log_channel_id"] = log_channel.id
        cfg[guild_key] = entry
        save_bot_config(cfg)

        log.info(
            "SETUP_OK guild=%s by=%s(%s) shop_ch=%s log_ch=%s",
            interaction.guild_id,
            interaction.user.name,
            interaction.user.id,
            target_ch.id,
            entry.get("log_channel_id"),
        )
        summary = f"✅ ติดตั้งแผงร้านค้าถาวรที่ {target_ch.mention} เรียบร้อยแล้ว!"
        if entry.get("log_channel_id"):
            summary += f"\n📋 ห้องแจ้งเตือนออเดอร์: <#{entry['log_channel_id']}>"
        await interaction.followup.send(summary, ephemeral=True)
    except Exception as err:
        log.exception("SETUP_FAIL: %s", err)
        await interaction.followup.send(f"❌ ติดตั้งไม่สำเร็จ (ตรวจสอบสิทธิ์ส่งข้อความของบอทในห้องนั้น): {err}", ephemeral=True)


@client.tree.command(name="shop", description="เปิดเมนูเลือกซื้อคีย์อัตโนมัติ (แบบส่วนตัว)")
async def cmd_shop(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        catalog = await asyncio.to_thread(store.get_catalog)
        await interaction.followup.send(
            embed=format_catalog_embed(catalog), view=BuySelectView(catalog), ephemeral=True
        )
    except ErebusApiError as err:
        await interaction.followup.send(f"❌ โหลดรายการสินค้าไม่สำเร็จ: {err}", ephemeral=True)


@client.tree.command(name="stock", description="เช็คสต็อกและราคาแพ็กเกจล่าสุด")
async def cmd_stock(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        catalog = await asyncio.to_thread(store.get_catalog)
        await interaction.followup.send(embed=format_catalog_embed(catalog), ephemeral=True)
    except ErebusApiError as err:
        await interaction.followup.send(f"❌ โหลดสต็อกไม่สำเร็จ: {err}", ephemeral=True)


@client.tree.command(name="topup", description="เติมเครดิตด้วยซอง TrueMoney (เฉพาะโหมด sqlite)")
async def cmd_topup(interaction: discord.Interaction) -> None:
    if not store.has_wallet:
        await interaction.response.send_message(
            "ℹ️ ร้านนี้เปิดโหมดซื้อตรงด้วยซอง TrueMoney กดปุ่ม **ซื้อคีย์** หรือใช้คำสั่ง `/shop` ได้เลยครับ",
            ephemeral=True,
        )
        return
    await interaction.response.send_modal(TopupModal())


@client.tree.command(name="balance", description="เช็คเครดิตและประวัติคีย์ที่ซื้อ (เฉพาะโหมด sqlite)")
async def cmd_balance(interaction: discord.Interaction) -> None:
    if not store.has_wallet:
        await interaction.response.send_message(
            "ℹ️ โหมดไม่มี DB (stateless) ไม่มีการเก็บยอดเครดิตค้างครับ", ephemeral=True
        )
        return
    bal = await asyncio.to_thread(
        store.get_balance, platform="discord", platform_user_id=str(interaction.user.id)
    )
    orders = await asyncio.to_thread(
        store.get_user_orders, platform="discord", platform_user_id=str(interaction.user.id), limit=5
    )
    lines = [
        f"• `{o['order_no']}` — {o['plan_name']} × {o['quantity']} (฿{o['sell_total_thb']})"
        for o in orders
    ]
    embed = discord.Embed(title="💰 บัญชีของคุณ", description=f"เครดิตคงเหลือ: **฿{bal}**", color=COLOR_PRIMARY)
    if lines:
        embed.add_field(name="ประวัติซื้อล่าสุด", value="\n".join(lines), inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@client.tree.command(name="admin", description="เช็คยอดเครดิตและสถานะบัญชี Reseller (แอดมิน)")
async def cmd_admin(interaction: discord.Interaction) -> None:
    if not is_admin(interaction):
        await interaction.response.send_message("⛔ คำสั่งนี้สำหรับแอดมินร้านเท่านั้น", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        me = await asyncio.to_thread(store.sdk.get_me)
        r = me["reseller"]
        embed = discord.Embed(title="🛡️ สถานะบัญชี Reseller", color=COLOR_PRIMARY)
        embed.add_field(name="เครดิต Erebus", value=f"฿{r.get('balance_thb', 0):,}", inline=True)
        embed.add_field(name="ใช้จ่ายวันนี้", value=f"฿{r.get('today_spent_thb', 0):,}", inline=True)
        embed.add_field(name="ส่วนลด Reseller", value=f"{r.get('reseller_discount_pct', 0)}%", inline=True)
        embed.add_field(name="คีย์ทั้งหมด / ใช้งานอยู่", value=f"{r.get('total_keys', 0)} / {r.get('active_keys', 0)}", inline=True)
        embed.add_field(name="Store Mode", value=f"`{store.mode}`", inline=True)
        await interaction.followup.send(embed=embed, ephemeral=True)
    except ErebusApiError as err:
        await interaction.followup.send(f"❌ ดึงข้อมูลไม่สำเร็จ: {err}", ephemeral=True)


def main() -> None:
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        log.error("DISCORD_BOT_TOKEN is missing in .env")
        sys.exit(1)
    client.run(token, log_handler=None)


if __name__ == "__main__":
    main()
