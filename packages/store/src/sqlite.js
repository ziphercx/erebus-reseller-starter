import { mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { DatabaseSync } from "node:sqlite";

export class SqliteWalletDb {
  constructor(dbPath = "./data/reseller.db") {
    if (dbPath !== ":memory:") {
      mkdirSync(dirname(dbPath), { recursive: true });
    }
    this.db = new DatabaseSync(dbPath);
    this.db.exec("PRAGMA journal_mode = WAL;");
    this.db.exec("PRAGMA foreign_keys = ON;");
    this.#initSchema();
  }

  #initSchema() {
    this.db.exec(`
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
    `);
  }

  ensureUser(platform, platformUserId) {
    const p = String(platform);
    const uid = String(platformUserId);
    this.db
      .prepare(
        "INSERT OR IGNORE INTO users (platform, platform_user_id) VALUES (?, ?)",
      )
      .run(p, uid);
    return this.db
      .prepare(
        "SELECT id, platform, platform_user_id, balance_thb FROM users WHERE platform = ? AND platform_user_id = ?",
      )
      .get(p, uid);
  }

  getBalance(platform, platformUserId) {
    const user = this.ensureUser(platform, platformUserId);
    return user.balance_thb;
  }

  hasVoucherHash(voucherHash) {
    const row = this.db
      .prepare("SELECT id FROM topups WHERE voucher_hash = ?")
      .get(voucherHash);
    return Boolean(row);
  }

  creditTopup({ platform, platformUserId, voucherHash, amountThb }) {
    const user = this.ensureUser(platform, platformUserId);
    this.db.exec("BEGIN IMMEDIATE");
    try {
      this.db
        .prepare(
          "INSERT INTO topups (voucher_hash, user_id, amount_thb) VALUES (?, ?, ?)",
        )
        .run(voucherHash, user.id, amountThb);
      this.db
        .prepare("UPDATE users SET balance_thb = balance_thb + ? WHERE id = ?")
        .run(amountThb, user.id);
      const updated = this.db
        .prepare("SELECT balance_thb FROM users WHERE id = ?")
        .get(user.id);
      this.db.exec("COMMIT");
      return { userId: user.id, balanceThb: updated.balance_thb };
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  deductBalance(userId, amountThb) {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const row = this.db
        .prepare("SELECT balance_thb FROM users WHERE id = ?")
        .get(userId);
      if (!row || row.balance_thb < amountThb) {
        this.db.exec("ROLLBACK");
        return { ok: false, balanceThb: row?.balance_thb ?? 0 };
      }
      this.db
        .prepare("UPDATE users SET balance_thb = balance_thb - ? WHERE id = ?")
        .run(amountThb, userId);
      this.db.exec("COMMIT");
      return { ok: true, balanceThb: row.balance_thb - amountThb };
    } catch (err) {
      this.db.exec("ROLLBACK");
      throw err;
    }
  }

  refundBalance(userId, amountThb) {
    this.db
      .prepare("UPDATE users SET balance_thb = balance_thb + ? WHERE id = ?")
      .run(amountThb, userId);
  }

  recordOrder({ userId, erebusOrderNo, planId, planName, quantity, sellTotalThb, keys }) {
    this.db
      .prepare(
        `INSERT INTO orders (user_id, erebus_order_no, plan_id, plan_name, quantity, sell_total_thb, keys_json)
         VALUES (?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        userId,
        erebusOrderNo,
        planId,
        planName,
        quantity,
        sellTotalThb,
        JSON.stringify(keys),
      );
  }

  getUserOrders(platform, platformUserId, limit = 10) {
    const user = this.ensureUser(platform, platformUserId);
    const rows = this.db
      .prepare(
        `SELECT erebus_order_no, plan_id, plan_name, quantity, sell_total_thb, keys_json, created_at
         FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?`,
      )
      .all(user.id, Math.max(1, Math.min(50, Number(limit) || 10)));
    return rows.map((r) => ({
      orderNo: r.erebus_order_no,
      planId: r.plan_id,
      planName: r.plan_name,
      quantity: r.quantity,
      sellTotalThb: r.sell_total_thb,
      keys: JSON.parse(r.keys_json),
      createdAt: r.created_at,
    }));
  }

  close() {
    this.db.close();
  }
}
