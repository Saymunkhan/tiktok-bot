import os
import json
import asyncio
import logging
import tempfile
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)
from telethon import TelegramClient

# ================= CONFIG =================
TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
OWNER_ID = 5550745890
OWNER_USERNAME = "@DT_SAYMUN"
BOT_NAME = "SAYMUN EDITOR"

API_ID = int(os.environ.get("TELEGRAM_API_ID") or os.environ.get("API_ID") or 0)
API_HASH = os.environ.get("TELEGRAM_API_HASH") or os.environ.get("API_HASH") or ""

DATABASE_URL = os.environ.get("DATABASE_URL", "")
ZERNIO_BASE = "https://zernio.com/api/v1"
# ==========================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

tg_client = None
active_uploads = {}  # uid -> {"cancelled": bool, "stage": str, "percent": int, "done": bool}

# ---------------- Progress Helpers ----------------
def make_bar(percent: int, length: int = 10) -> str:
    percent = max(0, min(100, int(percent)))
    filled = int(percent / 100 * length)
    return "█" * filled + "░" * (length - filled)

def progress_text(stage: str, percent: int) -> str:
    bar = make_bar(percent)
    return (
        "🎬 TikTok Publisher\n\n"
        f"⚡ {stage}\n"
        f"{bar} {int(percent)}%\n\n"
        "🔄 Live processing • please keep this chat open"
    )

def upload_cancel_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Cancel Upload", callback_data="cancel_upload", style="danger")]
    ])

class ProgressFileWrapper:
    def __init__(self, file_path, uid):
        self.f = open(file_path, "rb")
        self.total = os.path.getsize(file_path)
        self.read_bytes = 0
        self.uid = uid

    def read(self, size=-1):
        state = active_uploads.get(self.uid)
        if not state or state.get("cancelled"):
            raise Exception("Cancelled by user")
        if size is None or size < 0:
            size = 1024 * 512
        chunk = self.f.read(size)
        if chunk:
            self.read_bytes += len(chunk)
            if self.total > 0:
                pct = min(100, int((self.read_bytes / self.total) * 100))
                state["stage"] = "Publishing to TikTok"
                state["percent"] = pct
        return chunk

    def __len__(self):
        return self.total

    def close(self):
        try:
            self.f.close()
        except Exception:
            pass

async def live_progress_loop(bot, chat_id, msg_id, uid):
    last_pct = -1
    last_stage = None
    while True:
        await asyncio.sleep(1.5)
        state = active_uploads.get(uid)
        if not state or state.get("done") or state.get("cancelled"):
            break
        pct = state.get("percent", 0)
        stage = state.get("stage", "Processing")
        if pct == last_pct and stage == last_stage:
            continue
        last_pct = pct
        last_stage = stage
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=progress_text(stage, pct),
                reply_markup=upload_cancel_menu()
            )
        except Exception:
            pass

# ---------------- POSTGRES ----------------
def get_conn():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    if not DATABASE_URL:
        logging.warning("DATABASE_URL not set — using memory only!")
        return
    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                name TEXT,
                plan TEXT DEFAULT 'NONE',
                start_time TIMESTAMP,
                expiry TIMESTAMP,
                api_key TEXT,
                anti_lag BOOLEAN DEFAULT FALSE,
                awaiting_api BOOLEAN DEFAULT FALSE,
                awaiting_caption BOOLEAN DEFAULT FALSE,
                pending_file_id TEXT,
                pending_file_type TEXT,
                pending_chat_id BIGINT,
                pending_message_id BIGINT,
                connected_accounts JSONB DEFAULT '[]',
                default_account TEXT,
                last_msg_id BIGINT
            )
        """)
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS start_time TIMESTAMP")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS pending_chat_id BIGINT")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS pending_message_id BIGINT")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_msg_id BIGINT")
        conn.commit()
        cur.close()
        conn.close()
        logging.info("✅ DB initialized successfully")
    except Exception as e:
        logging.error(f"❌ DB init error: {e}")

def db_get_user(user_id, first_name):
    if not DATABASE_URL:
        return None
    try:
        conn = get_conn()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row:
            return row
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO users (user_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (user_id, first_name)
        )
        conn.commit()
        cur.close()
        conn.close()
        conn = get_conn()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT * FROM users WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        return row
    except Exception as e:
        logging.error(f"db_get_user error: {e}")
        return None

def db_update(user_id, **kwargs):
    if not DATABASE_URL or not kwargs:
        return
    try:
        conn = get_conn()
        cur = conn.cursor()
        sets = []
        vals = []
        for k, v in kwargs.items():
            sets.append(f"{k} = %s")
            vals.append(v)
        vals.append(user_id)
        cur.execute(f"UPDATE users SET {', '.join(sets)} WHERE user_id = %s", vals)
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        logging.error(f"db_update error: {e}")

users_mem = {}

def get_user(user_id, first_name):
    if DATABASE_URL:
        row = db_get_user(user_id, first_name)
        if row:
            return row
    if user_id not in users_mem:
        users_mem[user_id] = {
            "user_id": user_id,
            "name": first_name,
            "plan": "NONE",
            "start_time": None,
            "expiry": None,
            "api_key": None,
            "anti_lag": False,
            "awaiting_api": False,
            "awaiting_caption": False,
            "pending_file_id": None,
            "pending_file_type": None,
            "pending_chat_id": None,
            "pending_message_id": None,
            "connected_accounts": [],
            "default_account": None,
            "last_msg_id": None
        }
    return users_mem[user_id]

def save_user(user, **kwargs):
    uid = user["user_id"]
    if DATABASE_URL:
        db_update(uid, **kwargs)
    else:
        users_mem[uid].update(kwargs)
    user.update(kwargs)

# ---------------- Old Bot Message Cleanup ----------------
async def delete_last_bot_msg(context, chat_id, user):
    mid = user.get("last_msg_id")
    if mid:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=int(mid))
        except Exception:
            pass
        save_user(user, last_msg_id=None)

async def send_clean_message(context, chat_id, user, text, reply_markup=None):
    await delete_last_bot_msg(context, chat_id, user)
    sent = await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)
    save_user(user, last_msg_id=sent.message_id)
    return sent

def is_owner(user_id):
    return user_id == OWNER_ID

def has_active_access(user_id):
    if is_owner(user_id):
        return True
    user = get_user(user_id, "")
    if not user:
        return False
    if user.get("plan") == "LIFETIME":
        return True
    expiry = user.get("expiry")
    if isinstance(expiry, str):
        try:
            expiry = datetime.fromisoformat(expiry)
        except Exception:
            expiry = None
    if expiry and datetime.utcnow() < expiry:
        return True
    return False

def remaining_text(user):
    if user.get("plan") == "LIFETIME":
        return "∞ Lifetime"
    expiry = user.get("expiry")
    if isinstance(expiry, str):
        try:
            expiry = datetime.fromisoformat(expiry)
        except Exception:
            expiry = None
    if not expiry:
        return "0 DAY"
    delta = expiry - datetime.utcnow()
    if delta.total_seconds() <= 0:
        return "EXPIRED"
    return f"{delta.days} DAY {delta.seconds // 3600} HR"

# ---------------- Subscription Notification ----------------
async def send_subscription_notice(bot, target_id, plan_label, start_dt, expire_dt):
    start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    expire_str = "∞ Lifetime" if expire_dt is None else expire_dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    text = (
        "✅ You have received a subscription.\n\n"
        f"Subscription: {plan_label}\n"
        "Status: ACTIVE\n"
        f"Start: {start_str}\n"
        f"Expire: {expire_str}\n\n"
        f"{OWNER_USERNAME}\n"
        "Use /start for get access the menu."
    )
    try:
        await bot.send_message(chat_id=target_id, text=text)
    except Exception as e:
        logging.error(f"Subscription notice error for {target_id}: {e}")

# ---------------- Account helpers ----------------
def get_acc_id(a):
    return str(a.get("_id") or a.get("id") or a.get("accountId") or "")

def get_acc_username(a):
    return a.get("username") or a.get("handle") or a.get("name") or "Unknown"

def get_acc_name(a):
    return a.get("displayName") or a.get("display_name") or a.get("nickname") or get_acc_username(a)

def parse_accounts(user):
    accounts = user.get("connected_accounts") or []
    if isinstance(accounts, str):
        try:
            accounts = json.loads(accounts)
        except Exception:
            accounts = []
    if not isinstance(accounts, list):
        accounts = []
    return accounts

# ---------------- ZERNIO API ----------------
def zernio_headers(api_key):
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

def zernio_list_accounts(api_key):
    try:
        r = requests.get(
            f"{ZERNIO_BASE}/accounts",
            headers=zernio_headers(api_key),
            params={"platform": "tiktok"},
            timeout=30
        )
        if r.status_code == 200:
            data = r.json()
            accounts = data.get("accounts", [])
            if not accounts and isinstance(data, list):
                accounts = data
            return accounts, None
        return None, f"HTTP {r.status_code}: {r.text[:200]}"
    except Exception as e:
        return None, str(e)

def zernio_upload_media_threadsafe(api_key, file_path, filename, content_type, uid):
    try:
        r = requests.post(
            f"{ZERNIO_BASE}/media/presign",
            headers=zernio_headers(api_key),
            json={"filename": filename, "contentType": content_type},
            timeout=60
        )
        if r.status_code != 200:
            return None, f"Presign failed: HTTP {r.status_code}: {r.text[:200]}"

        data = r.json()
        upload_url = data.get("uploadUrl")
        public_url = data.get("publicUrl")
        if not upload_url or not public_url:
            return None, "Presign response missing URLs"

        wrapper = ProgressFileWrapper(file_path, uid)
        try:
            put_r = requests.put(
                upload_url,
                data=wrapper,
                headers={
                    "Content-Type": content_type,
                    "Content-Length": str(wrapper.total)
                },
                timeout=(60, 600)
            )
        finally:
            wrapper.close()

        if put_r.status_code not in (200, 201):
            return None, f"Storage PUT failed: HTTP {put_r.status_code}: {put_r.text[:200]}"

        return public_url, None
    except Exception as e:
        return None, str(e)

def zernio_create_post(api_key, caption, media_url, account_id):
    try:
        payload = {
            "content": caption or "",
            "platforms": [{"platform": "tiktok", "accountId": account_id}],
            "mediaItems": [{"type": "video", "url": media_url}],
            "publishNow": True
        }
        r = requests.post(
            f"{ZERNIO_BASE}/posts",
            headers=zernio_headers(api_key),
            json=payload,
            timeout=120
        )
        if r.status_code in (200, 201):
            return r.json(), None
        return None, f"HTTP {r.status_code}: {r.text[:300]}"
    except Exception as e:
        return None, str(e)

# ---------------- Menus ----------------
def build_api_text(user):
    key_status = user.get("api_key") if user.get("api_key") else "NOT SET"
    anti = "ON" if user.get("anti_lag") else "OFF"
    accounts = parse_accounts(user)
    default_id = user.get("default_account")
    default_acc = next((a for a in accounts if get_acc_id(a) == default_id), None)

    if default_acc:
        default_str = f"{get_acc_name(default_acc)} (@{get_acc_username(default_acc)})"
    else:
        default_str = "Not set"

    if accounts:
        acc_section = "Tap an account to set it as default. Tap the green account again to remove the default."
    else:
        acc_section = "Set your Zernio API Key to load connected accounts."

    return (
        "🔌 API & Account Settings\n\n"
        f"🔑 API Key:\n{key_status}\n"
        f"⚡ Anti Lag Upload: {anti}\n"
        "ON = apply automatically; OFF = ask during upload.\n\n"
        f"🎯 Default TikTok Account: {default_str}\n\n"
        f"📱 Connected TikTok Accounts ({len(accounts)})\n"
        f"{acc_section}"
    )

def api_menu(user):
    rows = []
    has_key = bool(user.get("api_key"))
    if has_key:
        rows.append([InlineKeyboardButton("🗑️ Remove API Key", callback_data="remove_api", style="danger")])
    else:
        rows.append([InlineKeyboardButton("➕ Set API Key", callback_data="set_api", style="success")])

    anti_on = bool(user.get("anti_lag"))
    anti_text = "⚡ Anti Lag Upload: ON" if anti_on else "⚡ Anti Lag Upload: OFF"
    anti_style = "success" if anti_on else "danger"
    rows.append([InlineKeyboardButton(anti_text, callback_data="toggle_anti", style=anti_style)])

    accounts = parse_accounts(user)
    default_id = user.get("default_account")
    for a in accounts:
        aid = get_acc_id(a)
        uname = get_acc_username(a)
        dname = get_acc_name(a)
        is_def = (aid == default_id)
        label = f"{'✅ ' if is_def else ''}{dname} (@{uname})"
        style = "success" if is_def else "primary"
        rows.append([InlineKeyboardButton(label, callback_data=f"set_def_{aid}", style=style)])

    rows.append([InlineKeyboardButton("🧪 Test Connection", callback_data="test_conn", style="primary")])
    rows.append([
        InlineKeyboardButton("⬅️ Back", callback_data="back_main", style="primary"),
        InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")
    ])
    rows.append([InlineKeyboardButton("❌ Cancel", callback_data="cancel", style="danger")])
    return InlineKeyboardMarkup(rows)

def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎥 Upload Video", callback_data="upload_video", style="primary")],
        [InlineKeyboardButton("🖼️ Upload Photo", callback_data="upload_photo", style="primary")],
        [
            InlineKeyboardButton("🔧 API & Account", callback_data="api_account", style="primary"),
            InlineKeyboardButton("📊 My Status", callback_data="my_status", style="success")
        ],
        [InlineKeyboardButton("❓ Help & Guide", callback_data="help", style="primary")]
    ])

def set_api_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("❌ Cancel", callback_data="cancel", style="danger"),
            InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")
        ],
        [InlineKeyboardButton("⬅️ Back", callback_data="api_account", style="primary")]
    ])

def no_api_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔧 API & Account", callback_data="api_account", style="primary"),
            InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")
        ]
    ])

def caption_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏭️ Skip Caption", callback_data="skip_caption", style="primary")],
        [
            InlineKeyboardButton("⬅️ Back", callback_data="back_main", style="primary"),
            InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel", style="danger")]
    ])

def back_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⬅️ Back", callback_data="back_main", style="primary"),
            InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")
        ]
    ])

def no_access_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💎 Buy Premium", callback_data="buy_premium", style="primary"),
            InlineKeyboardButton("📞 Contact Owner", url="https://t.me/DT_SAYMUN", style="success")
        ]
    ])

def test_result_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔧 API & Account", callback_data="api_account", style="primary"),
            InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")
        ]
    ])

def grant_duration_menu(target_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("3 Days", callback_data=f"grant_3_{target_id}", style="primary"),
            InlineKeyboardButton("7 Days", callback_data=f"grant_7_{target_id}", style="primary")
        ],
        [
            InlineKeyboardButton("30 Days", callback_data=f"grant_30_{target_id}", style="success"),
            InlineKeyboardButton("♾️ Lifetime", callback_data=f"grant_life_{target_id}", style="success")
        ],
        [InlineKeyboardButton("❌ Remove", callback_data=f"grant_0_{target_id}", style="danger")],
        [InlineKeyboardButton("⬅️ Back", callback_data="owner_users", style="primary")]
    ])

def premium_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ 7 Days", callback_data="plan_7", style="primary"),
            InlineKeyboardButton("🔥 30 Days", callback_data="plan_30", style="success")
        ],
        [InlineKeyboardButton("👑 Lifetime", callback_data="plan_life", style="primary")],
        [
            InlineKeyboardButton("📞 Contact Owner", url="https://t.me/DT_SAYMUN", style="success"),
            InlineKeyboardButton("⬅️ Back", callback_data="back_main", style="primary")
        ]
    ])

def build_main_text(user_tg, user, is_owner_flag=False):
    api_ready = "READY" if user.get("api_key") else "SETUP REQUIRED"
    if is_owner_flag:
        return (
            f"👑 Welcome Boss! You have full access.\n\n"
            f"🎬 TT : {BOT_NAME}\nPremium TikTok publishing panel\n\n"
            f"Welcome back, {user_tg.first_name} 👋\n\n"
            "🔐 Access: OWNER (LIFETIME)\n💎 Plan: OWNER\n⏳ Remaining: ∞\n"
            f"🔌 API & Account: {api_ready}\n\n"
            "Select an action below.\n\n"
            f"👤 Owner: {OWNER_USERNAME}"
        )
    return (
        f"🎬 TT : {BOT_NAME}\nPremium TikTok publishing panel\n\n"
        f"Welcome back, {user_tg.first_name} 👋\n\n"
        f"🔐 Access: ACTIVE\n💎 Plan: {user.get('plan')}\n⏳ Remaining: {remaining_text(user)}\n"
        f"🔌 API & Account: {api_ready}\n\n"
        "Select an action below.\n\n"
        f"👤 Owner: {OWNER_USERNAME}"
    )

# ---------------- /start ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_tg = update.effective_user
    uid = user_tg.id
    user = get_user(uid, user_tg.first_name)

    await delete_last_bot_msg(context, update.effective_chat.id, user)
    try:
        await context.bot.delete_message(chat_id=update.message.chat_id, message_id=update.message.message_id)
    except Exception:
        pass

    if is_owner(uid):
        sent = await update.message.reply_text(build_main_text(user_tg, user, True), reply_markup=main_menu())
        save_user(user, last_msg_id=sent.message_id)
        return

    if not has_active_access(uid):
        text = (
            f"🎬 TT : {BOT_NAME}\nPremium TikTok publishing panel\n\n"
            "❌ You don't have active access!\n\n"
            "To use this bot, you need a premium plan:\n• 7 Days Trial\n• 30 Days Premium\n• Lifetime Access\n\n"
            f"📞 Contact Owner: {OWNER_USERNAME}"
        )
        sent = await update.message.reply_text(text, reply_markup=no_access_menu())
        save_user(user, last_msg_id=sent.message_id)
        return

    sent = await update.message.reply_text(build_main_text(user_tg, user), reply_markup=main_menu())
    save_user(user, last_msg_id=sent.message_id)

# ---------------- OWNER COMMANDS ----------------
async def grant_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_owner(uid):
        return
    if len(context.args) < 2:
        await update.message.reply_text("⚠️ ব্যবহার: /grant <user_id> <days|life>")
        return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ User ID সংখ্যা হতে হবে।")
        return
    duration = context.args[1].lower()
    target_user = get_user(target_id, "")
    if not target_user or not target_user.get("name"):
        await update.message.reply_text("❌ এই ইউজার এখনো বটে /start করেনি।")
        return

    start_dt = datetime.utcnow()
    if duration == "life":
        save_user(target_user, plan="LIFETIME", start_time=start_dt, expiry=None)
        await update.message.reply_text(f"✅ {target_user['name']} ({target_id}) কে Lifetime অ্যাক্সেস দেওয়া হলো।")
        await send_subscription_notice(context.bot, target_id, "LIFETIME", start_dt, None)
    else:
        try:
            days = int(duration)
        except ValueError:
            await update.message.reply_text("❌ Duration সংখ্যা অথবা 'life' হতে হবে।")
            return
        expire_dt = start_dt + timedelta(days=days)
        plan_label = f"{days} DAY TRIAL" if days <= 7 else f"{days} DAYS PREMIUM"
        save_user(target_user, plan=plan_label, start_time=start_dt, expiry=expire_dt)
        await update.message.reply_text(f"✅ {target_user['name']} ({target_id}) কে {days} দিনের অ্যাক্সেস দেওয়া হলো।")
        await send_subscription_notice(context.bot, target_id, plan_label, start_dt, expire_dt)

async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return
    if DATABASE_URL:
        try:
            conn = get_conn()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute("SELECT user_id, name, plan, expiry FROM users")
            rows = cur.fetchall()
            cur.close()
            conn.close()
        except Exception as e:
            await update.message.reply_text(f"DB error: {e}")
            return
        if not rows:
            await update.message.reply_text("কোনো ইউজার নেই।")
            return
        lines = ["👥 User List\n"]
        for r in rows:
            status = "LIFETIME" if r["plan"] == "LIFETIME" else f"{r['plan']} ({remaining_text(r)})"
            lines.append(f"• {r['user_id']} — {r['name']} — {status}")
        await update.message.reply_text("\n".join(lines))

# ---------------- CALLBACK ----------------
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    uid = query.from_user.id
    user = get_user(uid, query.from_user.first_name)

    save_user(user, last_msg_id=query.message.message_id)

    if data == "cancel_upload":
        state = active_uploads.get(uid)
        if state:
            state["cancelled"] = True
        try:
            await query.edit_message_text("❌ Upload cancelled.", reply_markup=back_menu())
        except Exception:
            pass
        return

    if data not in ("buy_premium", "plan_7", "plan_30", "plan_life") and not has_active_access(uid):
        await query.edit_message_text(
            f"❌ আপনার অ্যাক্সেস নেই।\n\n📞 যোগাযোগ করুন: {OWNER_USERNAME}",
            reply_markup=no_access_menu()
        )
        return

    if data == "buy_premium":
        premium_text = (
            "💎 PREMIUM PLANS\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            "⚡ 7 DAYS TRIAL\n• Unlimited Video Upload\n• Photo Upload\n• Fast Publishing\n\n"
            "🔥 30 DAYS PREMIUM\n• All Trial Features\n• Priority Support\n• Anti Lag Upload\n\n"
            "👑 LIFETIME ACCESS\n• Everything Unlimited\n• Never Expires\n• Lifetime Updates\n\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📞 Contact Owner: {OWNER_USERNAME}"
        )
        await query.edit_message_text(premium_text, reply_markup=premium_menu())
        return

    elif data == "plan_7":
        await query.edit_message_text(
            f"⚡ 7 DAYS TRIAL\n\nএই প্ল্যান নিতে যোগাযোগ করুন:\n📞 {OWNER_USERNAME}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Message Owner", url="https://t.me/DT_SAYMUN", style="success")],
                [InlineKeyboardButton("⬅️ Back", callback_data="buy_premium", style="primary")]
            ])
        )
        return

    elif data == "plan_30":
        await query.edit_message_text(
            f"🔥 30 DAYS PREMIUM\n\nএই প্ল্যান নিতে যোগাযোগ করুন:\n📞 {OWNER_USERNAME}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Message Owner", url="https://t.me/DT_SAYMUN", style="success")],
                [InlineKeyboardButton("⬅️ Back", callback_data="buy_premium", style="primary")]
            ])
        )
        return

    elif data == "plan_life":
        await query.edit_message_text(
            f"👑 LIFETIME ACCESS\n\nএই প্ল্যান নিতে যোগাযোগ করুন:\n📞 {OWNER_USERNAME}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Message Owner", url="https://t.me/DT_SAYMUN", style="success")],
                [InlineKeyboardButton("⬅️ Back", callback_data="buy_premium", style="primary")]
            ])
        )
        return

    elif data == "api_account":
        await query.edit_message_text(build_api_text(user), reply_markup=api_menu(user))

    elif data == "set_api":
        save_user(user, awaiting_api=True)
        await query.edit_message_text("🔑 Set API Key\n\nSend your Zernio API key now.", reply_markup=set_api_menu())

    elif data == "remove_api":
        save_user(user, api_key=None, connected_accounts=json.dumps([]), default_account=None, anti_lag=False)
        user = get_user(uid, query.from_user.first_name)
        await query.edit_message_text("✅ API Key removed.\n\n" + build_api_text(user), reply_markup=api_menu(user))

    elif data == "toggle_anti":
        new_val = not user.get("anti_lag", False)
        save_user(user, anti_lag=new_val)
        user = get_user(uid, query.from_user.first_name)
        await query.edit_message_text(build_api_text(user), reply_markup=api_menu(user))

    elif data.startswith("set_def_"):
        aid = data[len("set_def_"):]
        current = user.get("default_account")
        new_def = None if current == aid else aid
        save_user(user, default_account=new_def)
        user = get_user(uid, query.from_user.first_name)
        await query.edit_message_text(build_api_text(user), reply_markup=api_menu(user))

    elif data == "test_conn":
        if not user.get("api_key"):
            await query.edit_message_text("❌ API Key সেট করা নেই।", reply_markup=test_result_menu())
        else:
            await query.edit_message_text("🧪 Testing connection...")
            accounts, err = zernio_list_accounts(user["api_key"])
            if err:
                await query.edit_message_text(f"❌ Connection failed: {err}", reply_markup=test_result_menu())
            else:
                save_user(user, connected_accounts=json.dumps(accounts))
                await query.edit_message_text(
                    f"✅ Connection OK!\n\n📱 Connected TikTok Accounts: {len(accounts)}",
                    reply_markup=test_result_menu()
                )

    elif data == "back_main":
        text = build_main_text(query.from_user, user, is_owner_flag=is_owner(uid))
        await query.edit_message_text(text, reply_markup=main_menu())

    elif data == "my_status":
        await query.edit_message_text(
            f"📊 My Status\n\nAccess: ACTIVE\nPlan: {user.get('plan')}\nRemaining: {remaining_text(user)}\nAPI Key: " + ("SET" if user.get("api_key") else "NOT SET"),
            reply_markup=back_menu()
        )

    elif data == "help":
        await query.edit_message_text(
            "❓ Help & Guide\n\n1. API & Account → Set API Key দিন।\n2. Test Connection ক্লিক করুন।\n3. সরাসরি ভিডিও/ছবি পাঠান অথবা Upload Video/Photo মেনু ব্যবহার করুন।\n4. Caption দিন অথবা Skip Caption চাপুন।",
            reply_markup=back_menu()
        )

    elif data == "upload_video":
        await query.edit_message_text("🎥 Upload Video\n\nঅনুগ্রহ করে আপনার ভিডিও ফাইলটি পাঠান। (সর্বোচ্চ ২ GB)", reply_markup=back_menu())

    elif data == "upload_photo":
        await query.edit_message_text("🖼️ Upload Photo\n\nঅনুগ্রহ করে আপনার ছবি ফাইলটি পাঠান।", reply_markup=back_menu())

    elif data == "skip_caption":
        if not user.get("pending_file_id"):
            await query.edit_message_text("❌ কোনো ফাইল পাওয়া যায়নি। আগে ভিডিও/ছবি পাঠান।", reply_markup=back_menu())
            return
        if not user.get("api_key"):
            await query.edit_message_text(
                "❌ Zernio API Key is not set. Set the API Key in API & Account, then upload the media again.",
                reply_markup=no_api_menu()
            )
            return
        save_user(user, awaiting_caption=False, last_msg_id=query.message.message_id)
        await run_upload_flow(context, update.effective_chat.id, user, caption="", status_msg=query.message)
        save_user(user, pending_file_id=None, pending_file_type=None)

    elif data == "cancel":
        save_user(user, awaiting_api=False, awaiting_caption=False, pending_file_id=None)
        await query.edit_message_text("❌ বাতিল করা হয়েছে।", reply_markup=back_menu())

    # ---------- OWNER PANEL ----------
    elif data == "owner_users" and is_owner(uid):
        if DATABASE_URL:
            conn = get_conn()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute("SELECT user_id, name, plan FROM users WHERE user_id != %s", (OWNER_ID,))
            rows = cur.fetchall()
            cur.close()
            conn.close()
            if not rows:
                await query.edit_message_text("কোনো ইউজার নেই।")
                return
            keyboard = []
            for r in rows:
                keyboard.append([InlineKeyboardButton(f"{r['name']} ({r['user_id']}) — {r['plan']}", callback_data=f"pick_{r['user_id']}")])
            keyboard.append([InlineKeyboardButton("⬅️ Back", callback_data="back_main", style="primary")])
            await query.edit_message_text("👥 Select a user:", reply_markup=InlineKeyboardMarkup(keyboard))

    elif data.startswith("pick_") and is_owner(uid):
        target_id = int(data.split("_")[1])
        target = get_user(target_id, "")
        if not target or not target.get("name"):
            await query.edit_message_text("ইউজার পাওয়া যায়নি।")
            return
        await query.edit_message_text(
            f"👤 {target['name']}\n🆔 {target_id}\n💎 Plan: {target['plan']}\n⏳ {remaining_text(target)}",
            reply_markup=grant_duration_menu(target_id)
        )

    elif data.startswith("grant_") and is_owner(uid):
        parts = data.split("_")
        days_str = parts[1]
        target_id = int(parts[2])
        target = get_user(target_id, "")
        if not target:
            return
        start_dt = datetime.utcnow()
        if days_str == "0":
            save_user(target, plan="NONE", start_time=None, expiry=None)
            msg = "❌ অ্যাক্সেস বাতিল করা হয়েছে।"
        elif days_str == "life":
            save_user(target, plan="LIFETIME", start_time=start_dt, expiry=None)
            msg = "✅ Lifetime অ্যাক্সেস দেওয়া হলো।"
            await send_subscription_notice(context.bot, target_id, "LIFETIME", start_dt, None)
        else:
            days = int(days_str)
            expire_dt = start_dt + timedelta(days=days)
            plan_label = f"{days} DAY TRIAL" if days <= 7 else f"{days} DAYS PREMIUM"
            save_user(target, plan=plan_label, start_time=start_dt, expiry=expire_dt)
            msg = f"✅ {days} দিনের অ্যাক্সেস দেওয়া হলো।"
            await send_subscription_notice(context.bot, target_id, plan_label, start_dt, expire_dt)
        await query.edit_message_text(msg, reply_markup=back_menu())

# ---------------- Telethon Progress Download ----------------
async def download_telegram_file(user, anti_lag):
    uid = user["user_id"]
    if tg_client is None or not API_ID or not API_HASH:
        return None, "API_ID / API_HASH missing!"
    chat_id = user.get("pending_chat_id")
    message_id = user.get("pending_message_id")
    file_type = user.get("pending_file_type")
    if not chat_id or not message_id:
        return None, "Message info missing!"

    suffix = ".mp4" if file_type == "video" else ".jpg"
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp_path = tmp.name
    tmp.close()

    stage_name = "Anti Lag pass 1/2 (attempt 1)" if anti_lag else "Downloading media"

    def tg_cb(received, total):
        state = active_uploads.get(uid)
        if not state or state.get("cancelled"):
            raise Exception("Cancelled by user")
        if total and total > 0:
            state["stage"] = stage_name
            state["percent"] = int((received / total) * 100)

    try:
        msg = await tg_client.get_messages(chat_id, ids=message_id)
        if not msg or not msg.media:
            return None, "Media not found in message"
        await tg_client.download_media(msg, file=tmp_path, progress_callback=tg_cb)
        return tmp_path, None
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return None, str(e)

# ---------------- Upload Flow ----------------
async def run_upload_flow(context, chat_id, user, caption="", status_msg=None):
    uid = user["user_id"]
    api_key = user.get("api_key")
    if not api_key:
        if status_msg:
            await status_msg.edit_text(
                "❌ Zernio API Key is not set. Set the API Key in API & Account, then upload the media again.",
                reply_markup=no_api_menu()
            )
        return

    if not status_msg:
        status_msg = await context.bot.send_message(
            chat_id=chat_id,
            text=progress_text("Preparing...", 0),
            reply_markup=upload_cancel_menu()
        )
        save_user(user, last_msg_id=status_msg.message_id)

    active_uploads[uid] = {
        "cancelled": False,
        "stage": "Anti Lag pass 1/2 (attempt 1)" if user.get("anti_lag") else "Downloading media",
        "percent": 0,
        "done": False
    }

    progress_task = asyncio.create_task(live_progress_loop(context.bot, chat_id, status_msg.message_id, uid))
    tmp_path = None

    try:
        accounts, err = await asyncio.to_thread(zernio_list_accounts, api_key)
        if err:
            raise Exception(f"Failed to load TikTok accounts: {err}")
        if not accounts:
            raise Exception("No TikTok account connected. Connect a TikTok account in Zernio first.")

        default_acc = user.get("default_account")
        account_id = None
        if default_acc:
            for a in accounts:
                if get_acc_id(a) == default_acc:
                    account_id = default_acc
                    break
        if not account_id:
            account_id = get_acc_id(accounts[0])
            save_user(user, default_account=account_id, connected_accounts=json.dumps(accounts))

        file_type = user.get("pending_file_type")
        tg_chat_id = user.get("pending_chat_id")
        tg_msg_id = user.get("pending_message_id")

        tmp_path, dl_err = await download_telegram_file(user, bool(user.get("anti_lag")))
        if dl_err:
            raise Exception(dl_err)

        if active_uploads[uid].get("cancelled"):
            raise Exception("Cancelled by user")

        # মিডিয়া মেসেজ ডিলিট (ডাউনলোড শেষ হলে)
        if tg_chat_id and tg_msg_id:
            try:
                await context.bot.delete_message(chat_id=tg_chat_id, message_id=tg_msg_id)
            except Exception:
                pass

        active_uploads[uid]["stage"] = "Publishing to TikTok"
        active_uploads[uid]["percent"] = 0

        filename = f"upload.{'mp4' if file_type == 'video' else 'jpg'}"
        content_type = "video/mp4" if file_type == "video" else "image/jpeg"

        media_url, media_err = await asyncio.to_thread(
            zernio_upload_media_threadsafe, api_key, tmp_path, filename, content_type, uid
        )
        if media_err:
            raise Exception(media_err)

        if active_uploads[uid].get("cancelled"):
            raise Exception("Cancelled by user")

        active_uploads[uid]["stage"] = "Publishing to TikTok"
        active_uploads[uid]["percent"] = 95

        result, post_err = await asyncio.to_thread(
            zernio_create_post, api_key, caption, media_url, account_id
        )
        if post_err:
            raise Exception(post_err)

        active_uploads[uid]["percent"] = 100
        active_uploads[uid]["done"] = True

        progress_task.cancel()
        await status_msg.edit_text(
            f"✅ Successfully posted to TikTok!\n\n"
            f"📝 Caption: {caption if caption else '(empty)'}\n"
            f"📱 Account: {get_acc_username(accounts[0])}\n\n"
            "Use /start to open the menu.",
            reply_markup=back_menu()
        )
    except Exception as e:
        active_uploads[uid]["done"] = True
        progress_task.cancel()
        err_msg = str(e)
        if "Cancelled" in err_msg:
            await status_msg.edit_text("❌ Upload cancelled.", reply_markup=back_menu())
        else:
            await status_msg.edit_text(f"❌ Upload failed: {err_msg}", reply_markup=back_menu())
    finally:
        active_uploads.pop(uid, None)
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

# ---------------- মিডিয়া হ্যান্ডলার ----------------
async def media_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid, update.effective_user.first_name)
    chat_id = update.effective_chat.id

    if not has_active_access(uid):
        await delete_last_bot_msg(context, chat_id, user)
        sent = await update.message.reply_text(
            f"❌ আপনার অ্যাক্সেস নেই।\n📞 যোগাযোগ করুন: {OWNER_USERNAME}",
            reply_markup=no_access_menu()
        )
        save_user(user, last_msg_id=sent.message_id)
        return

    if not user.get("api_key"):
        await delete_last_bot_msg(context, chat_id, user)
        sent = await update.message.reply_text(
            "❌ Zernio API Key is not set. Set the API Key in API & Account, then upload the media again.",
            reply_markup=no_api_menu()
        )
        save_user(user, last_msg_id=sent.message_id)
        return

    file_id = None
    file_type = None
    file_size = 0

    if update.message.video:
        file_id = update.message.video.file_id
        file_type = "video"
        file_size = update.message.video.file_size or 0
    elif update.message.photo:
        file_id = update.message.photo[-1].file_id
        file_type = "photo"
        file_size = update.message.photo[-1].file_size or 0
    elif update.message.document:
        file_id = update.message.document.file_id
        file_type = "document"
        file_size = update.message.document.file_size or 0
    else:
        return

    if file_size > 2000 * 1024 * 1024:
        sent = await update.message.reply_text("❌ ফাইলটি ২ GB-এর বেশি!")
        save_user(user, last_msg_id=sent.message_id)
        return

    msg_id = update.message.message_id
    attached_caption = (update.message.caption or "").strip()

    await delete_last_bot_msg(context, chat_id, user)
    save_user(
        user,
        pending_file_id=file_id,
        pending_file_type=file_type,
        pending_chat_id=chat_id,
        pending_message_id=msg_id,
        awaiting_caption=(not bool(attached_caption))
    )

    if attached_caption:
        # ভিডিওর সাথে ক্যাপশন দেওয়া থাকলে সরাসরি আপলোড শুরু
        status_msg = await context.bot.send_message(
            chat_id=chat_id,
            text=progress_text("Preparing...", 0),
            reply_markup=upload_cancel_menu()
        )
        save_user(user, last_msg_id=status_msg.message_id)
        await run_upload_flow(context, chat_id, user, caption=attached_caption, status_msg=status_msg)
        save_user(user, pending_file_id=None, pending_file_type=None)
    else:
        sent = await update.message.chat.send_message(
            "📝 Caption\n\nNow send the caption for this post.\nYou can also skip caption and publish directly.",
            reply_markup=caption_menu()
        )
        save_user(user, last_msg_id=sent.message_id)

# ---------------- টেক্সট হ্যান্ডলার ----------------
async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid, update.effective_user.first_name)
    chat_id = update.effective_chat.id

    if not has_active_access(uid):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=update.message.message_id)
        except Exception:
            pass
        await delete_last_bot_msg(context, chat_id, user)
        sent = await update.message.chat.send_message(
            f"❌ আপনার অ্যাক্সেস নেই।\n📞 যোগাযোগ করুন: {OWNER_USERNAME}",
            reply_markup=no_access_menu()
        )
        save_user(user, last_msg_id=sent.message_id)
        return

    if user.get("awaiting_api"):
        api_key = update.message.text.strip()
        save_user(user, api_key=api_key, awaiting_api=False)

        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=update.message.message_id)
        except Exception:
            pass

        await delete_last_bot_msg(context, chat_id, user)

        accounts, err = zernio_list_accounts(api_key)
        if err:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=f"⚠️ API Key সেভ হয়েছে, কিন্তু সংযোগ যাচাই করা যায়নি:\n{err}\n\n"
                     "API & Account থেকে Test Connection ক্লিক করুন।",
                reply_markup=back_menu()
            )
            save_user(user, last_msg_id=sent.message_id)
        else:
            save_user(user, connected_accounts=json.dumps(accounts))
            user = get_user(uid, update.effective_user.first_name)
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=f"✅ API key saved. Your sent message was deleted where Telegram permissions allowed it.\n\n📱 Connected TikTok Accounts: {len(accounts)}",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔧 API & Account", callback_data="api_account", style="primary")],
                    [InlineKeyboardButton("🏠 Main Menu", callback_data="back_main", style="success")]
                ])
            )
            save_user(user, last_msg_id=sent.message_id)
        return

    if user.get("awaiting_caption"):
        caption = update.message.text.strip()
        save_user(user, awaiting_caption=False)

        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=update.message.message_id)
        except Exception:
            pass

        if not user.get("api_key"):
            await delete_last_bot_msg(context, chat_id, user)
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="❌ Zernio API Key is not set. Set the API Key in API & Account, then upload the media again.",
                reply_markup=no_api_menu()
            )
            save_user(user, last_msg_id=sent.message_id)
            return

        await delete_last_bot_msg(context, chat_id, user)
        status_msg = await context.bot.send_message(
            chat_id=chat_id,
            text=progress_text("Preparing...", 0),
            reply_markup=upload_cancel_menu()
        )
        save_user(user, last_msg_id=status_msg.message_id)

        await run_upload_flow(context, chat_id, user, caption=caption, status_msg=status_msg)
        save_user(user, pending_file_id=None, pending_file_type=None)
        return

    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=update.message.message_id)
    except Exception:
        pass
    await send_clean_message(
        context, chat_id, user,
        "দয়া করে মেনু থেকে একটি অপশন সিলেক্ট করুন।",
        reply_markup=back_menu()
    )

# ---------------- মেইন ----------------
async def post_init(application):
    global tg_client
    if API_ID and API_HASH:
        try:
            tg_client = TelegramClient(None, API_ID, API_HASH)
            await tg_client.start(bot_token=TOKEN)
            logging.info("✅ Telethon MTProto client started")
        except Exception as e:
            logging.error(f"Telethon start error: {e}")
    else:
        logging.warning("API_ID / API_HASH not set — large file download disabled!")

async def post_shutdown(application):
    global tg_client
    if tg_client:
        try:
            await tg_client.disconnect()
        except Exception:
            pass

def main():
    init_db()
    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("grant", grant_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.VIDEO | filters.PHOTO | filters.Document.ALL, media_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    app.run_polling()

if __name__ == "__main__":
    main()
