# Erebus Reseller Starter

ชุดโค้ดต้นแบบและ SDK อย่างเป็นทางการสำหรับตัวแทนจำหน่าย (**Reseller**) ที่ต้องการเชื่อมต่อ [Erebus Reseller Partner API](https://erebus.zipher.space/docs/reseller-api) เพื่อเปิดบอทขายคีย์อัตโนมัติ 24 ชม. บน **Discord** และ **Telegram** (พร้อมรองรับระบบรับซอง TrueMoney Angpao ในตัว)

---

## เริ่มต้นใช้งานใน 3 ขั้นตอน (ง่ายที่สุด)

### 1. ตั้งค่าไฟล์ `.env`
คัดลอก `.env.example` เป็น `.env` แล้วใส่ค่าหลัก 3 อย่าง:
- `EREBUS_API_KEY` — สร้างได้จาก `https://erebus.zipher.space/dashboard` (แท็บ **API**)
- `TRUEMONEY_PHONE` — เบอร์รับซอง TrueMoney ของร้านคุณ (10 หลัก)
- `DISCORD_BOT_TOKEN` และ/หรือ `TELEGRAM_BOT_TOKEN`

### 2. เปิดบอทได้เลย
- **Windows:** ดับเบิลคลิกไฟล์ `start.bat` (ระบบจะสร้าง `.venv` และติดตั้งแพ็กเกจให้อัตโนมัติในครั้งแรก)
- **Linux / macOS / VPS:**
  ```bash
  chmod +x start.sh
  ./start.sh
  ```
- **สั่งรันตรงผ่าน CLI:**
  ```bash
  ./start.sh check     # ทดสอบว่า API Key ใช้งานได้จริง
  ./start.sh discord   # เปิดบอท Discord
  ./start.sh telegram  # เปิดบอท Telegram
  ```

---

## โหมดจัดเก็บข้อมูล (`STORE_MODE` ใน `.env`)
| ค่า | การทำงาน | เหมาะกับใคร |
|---|---|---|
| `stateless` *(ค่าเริ่มต้น)* | **ไม่ต้องใช้ Database** ลูกค้าเลือกแพ็กเกจ → วางลิงก์ซอง TrueMoney → ได้คีย์ทันที | ร้านที่อยากเปิดไวที่สุด ดูแลง่าย ไม่ต้องเก็บยอดค้าง |
| `sqlite` | สร้างไฟล์ `data/reseller.db` อัตโนมัติ มีระบบเติมเครดิตสะสม, เช็คยอด, ดูประวัติซื้อ และคืนเงินอัตโนมัติถ้า API ล้มเหลว | ร้านที่อยากให้ลูกค้าเติมเงินทิ้งไว้แล้วค่อยกดซื้อหลายรอบ |

---

## คำสั่งในบอท

### Discord Bot (`bots/discord/bot.py`)
- `/setup [channel] [log_channel]` — ติดตั้ง **แผงร้านค้าถาวร (Persistent Panel)** ในห้องที่เลือก (ปุ่มกดไม่หมดอายุแม้รีสตาร์ทบอท) + ตั้งห้องแจ้งเตือนออเดอร์สำหรับแอดมิน
- `/shop` — เปิดเมนูเลือกซื้อคีย์แบบส่วนตัว
- `/stock` — เช็คสต็อกและราคาขายล่าสุด
- `/topup` / `/balance` — เติมเงินและเช็คเครดิต *(เฉพาะโหมด `sqlite`)*
- `/admin` — เช็คยอดเครดิต Erebus และสถิติร้าน *(สำหรับแอดมินเซิร์ฟเวอร์ หรือ `DISCORD_ADMIN_IDS`)*

### Telegram Bot (`bots/telegram/bot.py`)
- `/start` หรือ `/shop` — เปิดหน้าร้านแบบปุ่มกด Inline Keyboard (กดคัดลอกคีย์ได้ทันที)
- `/topup <ลิงก์ซอง>` / `/balance` — เติมเงินและเช็คเครดิต *(เฉพาะโหมด `sqlite`)*
- `/admin` — เช็คยอดเครดิต Erebus และสถิติร้าน *(เฉพาะ `TELEGRAM_ADMIN_IDS`)*

---

## โครงสร้างโปรเจกต์

| โฟลเดอร์ | ภาษา | หน้าที่ |
|---|---|---|
| `run.py`, `start.bat`, `start.sh` | Launcher | ตัวรันมาตรฐาน สร้าง `.venv` + ตรวจ `.env` + เมนูเลือกเปิดบอท |
| `python/erebus_reseller` | Python 3.10+ | แกนหลัก: `sdk.py`, `truemoney.py` (`curl_cffi` ปลอม TLS ผ่าน Cloudflare), `store.py` (`stateless` / `sqlite3`) |
| `bots/discord` | Python (`discord.py`) | บอท Discord Slash Commands + Interactive UI |
| `bots/telegram` | Python (`python-telegram-bot`) | บอท Telegram Inline Keyboard |
| `packages/` | Node.js 22.5+ | `@erebus/reseller-sdk`, `@erebus/truemoney` (`impit`), `@erebus/reseller-store` (สำหรับต่อเว็บ Next.js) |
