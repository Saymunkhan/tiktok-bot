import os
import logging
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

# ================= CONFIG =================
TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")

# আপনার Telegram Numeric ID
OWNER_ID = 5550745890
OWNER_USERNAME = "@DT_SAYMUN"
BOT_NAME = "ST UPLOADER"
# ==========================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

# মেমোরি ডাটাবেস
users = {}

# ---------------- কীবোর্ড ----------------
def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎥 Upload Video", callback_data="upload_video")],
        [InlineKeyboardButton("🖼️ Upload Photo", callback_data="upload_photo")],
        [
            InlineKeyboardButton("🔧 API & Account", callback_data="api_account"),
            InlineKeyboardButton("📊 My Status", callback_data="my_status")
        ],
        [InlineKeyboardButton("❓ Help & Guide", callback_data="help")]
    ])

def api_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Set API Key", callback_data="set_api")],
        [InlineKeyboardButton("⚡ Anti Lag Upload: OFF", callback_data="toggle_anti")],
        [InlineKeyboardButton("🧪 Test Connection", callback_data="test_conn")],
        [
            InlineKeyboardButton("⬅️ Back", callback_data="back_main"),
            InlineKeyboardButton("🏠 Main Menu", callback_data="back_main")
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")]
    ])

def set_api_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")],
        [InlineKeyboardButton("🏠 Main Menu", callback_data="back_main")],
        [InlineKeyboardButton("⬅️ Back", callback_data="api_account")]
    ])

def back_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back", callback_data="back_main")],
        [InlineKeyboardButton("🏠 Main Menu", callback_data="back_main")]
    ])

def no_access_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💎 Buy Premium", callback_data="buy_premium")],
        [InlineKeyboardButton("📞 Contact Owner", url="https://t.me/DT_SAYMUN")]
    ])

def owner_panel_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👥 User List", callback_data="owner_users")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back_main")]
    ])

def grant_duration_menu(target_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("7 Days Trial", callback_data=f"grant_7_{target_id}")],
        [InlineKeyboardButton("30 Days Premium", callback_data=f"grant_30_{target_id}")],
        [InlineKeyboardButton("♾️ Lifetime", callback_data=f"grant_life_{target_id}")],
        [InlineKeyboardButton("❌ Remove Access", callback_data=f"grant_0_{target_id}")],
        [InlineKeyboardButton("⬅️ Back", callback_data="owner_users")]
    ])

# ---------------- হেল্পার ----------------
def get_user(user_id, first_name):
    if user_id not in users:
        users[user_id] = {
            "name": first_name,
            "plan": "NONE",
            "expiry": None,
            "api_key": None,
            "anti_lag": False,
            "default_account": None,
            "connected": 0,
            "awaiting_api": False
        }
    return users[user_id]

def is_owner(user_id):
    return user_id == OWNER_ID

def has_active_access(user_id):
    if is_owner(user_id):
        return True
    user = users.get(user_id)
    if not user:
        return False
    if user["plan"] == "LIFETIME":
        return True
    if user["expiry"] and datetime.now() < user["expiry"]:
        return True
    return False

def remaining_text(user):
    if user["plan"] == "LIFETIME":
        return "∞ Lifetime"
    if not user["expiry"]:
        return "0 DAY"
    delta = user["expiry"] - datetime.now()
    if delta.total_seconds() <= 0:
        return "EXPIRED"
    days = delta.days
    hours = delta.seconds // 3600
    return f"{days} DAY {hours} HR"

# ---------------- /start ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_tg = update.effective_user
    uid = user_tg.id
    user = get_user(uid, user_tg.first_name)

    if is_owner(uid):
        await update.message.reply_text("👑 Welcome Boss! You have full access.")
        text = (
            f"🎬 **TT : {BOT_NAME}**\n"
            "_Premium TikTok publishing panel_\n\n"
            f"Welcome back, **{user_tg.first_name}** 👋\n\n"
            "🔐 Access: **OWNER (LIFETIME)**\n"
            "💎 Plan: **OWNER**\n"
            "⏳ Remaining: **∞**\n"
            "🔌 API & Account: **SETUP REQUIRED**\n\n"
            "Select an action below.\n\n"
            f"👤 Owner: {OWNER_USERNAME}"
        )
        await update.message.reply_text(text, reply_markup=main_menu(), parse_mode="Markdown")
        return

    if not has_active_access(uid):
        text = (
            f"🎬 **TT : {BOT_NAME}**\n"
            "_Premium TikTok publishing panel_\n\n"
            "❌ **You don't have active access!**\n\n"
            "To use this bot, you need a premium plan:\n"
            "• 7 Days Trial\n"
            "• 30 Days Premium\n"
            "• Lifetime Access\n\n"
            f"📞 Contact Owner: {OWNER_USERNAME}"
        )
        await update.message.reply_text(text, reply_markup=no_access_menu(), parse_mode="Markdown")
        return

    remaining = remaining_text(user)
    await update.message.reply_text("✅ You already have active access.")
    text = (
        f"🎬 **TT : {BOT_NAME}**\n"
        "_Premium TikTok publishing panel_\n\n"
        f"Welcome back, **{user_tg.first_name}** 👋\n\n"
        "🔐 Access: **ACTIVE**\n"
        f"💎 Plan: **{user['plan']}**\n"
        f"⏳ Remaining: **{remaining}**\n"
        "🔌 API & Account: **SETUP REQUIRED**\n\n"
        "Select an action below.\n\n"
        f"👤 Owner: {OWNER_USERNAME}"
    )
    await update.message.reply_text(text, reply_markup=main_menu(), parse_mode="Markdown")

# ---------------- OWNER COMMANDS ----------------
async def grant_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_owner(uid):
        await update.message.reply_text("❌ Only owner can use this command.")
        return

    if len(context.args) < 2:
        await update.message.reply_text(
            "⚠️ ব্যবহার: `/grant <user_id> <days|life>`\n"
            "উদাহরণ: `/grant 123456789 7` অথবা `/grant 123456789 life`",
            parse_mode="Markdown"
        )
        return

    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ User ID সংখ্যা হতে হবে।")
        return

    duration = context.args[1].lower()
    target_user = users.get(target_id)
    if not target_user:
        await update.message.reply_text("❌ এই ইউজার এখনো বটে /start করেনি।")
        return

    if duration == "life":
        target_user["plan"] = "LIFETIME"
        target_user["expiry"] = None
        await update.message.reply_text(f"✅ {target_user['name']} ({target_id}) কে Lifetime অ্যাক্সেস দেওয়া হলো।")
    else:
        try:
            days = int(duration)
        except ValueError:
            await update.message.reply_text("❌ Duration সংখ্যা অথবা 'life' হতে হবে।")
            return
        target_user["plan"] = f"{days} DAY"
        target_user["expiry"] = datetime.now() + timedelta(days=days)
        await update.message.reply_text(f"✅ {target_user['name']} ({target_id}) কে {days} দিনের অ্যাক্সেস দেওয়া হলো।")

async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_owner(uid):
        return
    if not users:
        await update.message.reply_text("কোনো ইউজার নেই।")
        return
    lines = ["👥 **User List**\n"]
    for u_id, u in users.items():
        status = "LIFETIME" if u["plan"] == "LIFETIME" else f"{u['plan']} ({remaining_text(u)})"
        lines.append(f"• `{u_id}` — {u['name']} — {status}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

# ---------------- CALLBACK ----------------
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    uid = query.from_user.id
    user = get_user(uid, query.from_user.first_name)

    if data not in ("buy_premium",) and not has_active_access(uid):
        await query.edit_message_text(
            f"❌ আপনার অ্যাক্সেস নেই।\n\n📞 যোগাযোগ করুন: {OWNER_USERNAME}",
            reply_markup=no_access_menu(),
            parse_mode="Markdown"
        )
        return

    if data == "buy_premium":
        await query.edit_message_text(
            f"💎 **Premium Plans**\n\n"
            "• 7 Days Trial\n"
            "• 30 Days Premium\n"
            "• Lifetime Access\n\n"
            f"📞 Contact Owner: {OWNER_USERNAME}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📞 Contact Owner", url="https://t.me/DT_SAYMUN")],
                [InlineKeyboardButton("⬅️ Back", callback_data="back_main")]
            ]),
            parse_mode="Markdown"
        )

    elif data == "api_account":
        key_status = user["api_key"] if user["api_key"] else "NOT SET"
        anti = "ON" if user["anti_lag"] else "OFF"
        text = (
            "🔌 **API & Account Settings**\n\n"
            f"🔑 API Key: **{key_status}**\n"
            f"⚡ Anti Lag Upload: **{anti}**\n"
            "_ON = apply automatically; OFF = ask during upload._\n\n"
            f"🎯 Default TikTok Account: **{user['default_account'] or 'Not set'}**\n\n"
            f"📱 **Connected TikTok Accounts ({user['connected']})**\n"
            "Set your Zernio API Key to load connected accounts."
        )
        await query.edit_message_text(text, reply_markup=api_menu(), parse_mode="Markdown")

    elif data == "set_api":
        user["awaiting_api"] = True
        text = (
            "🔑 **Set API Key**\n\n"
            "Send your Zernio API key now.\n"
            "It will replace any previously saved key and will be shown in full in API & Account Settings."
        )
        await query.edit_message_text(text, reply_markup=set_api_menu(), parse_mode="Markdown")

    elif data == "toggle_anti":
        user["anti_lag"] = not user["anti_lag"]
        key_status = user["api_key"] if user["api_key"] else "NOT SET"
        anti = "ON" if user["anti_lag"] else "OFF"
        text = (
            "🔌 **API & Account Settings**\n\n"
            f"🔑 API Key: **{key_status}**\n"
            f"⚡ Anti Lag Upload: **{anti}**\n"
            "_ON = apply automatically; OFF = ask during upload._\n\n"
            f"🎯 Default TikTok Account: **{user['default_account'] or 'Not set'}**\n\n"
            f"📱 **Connected TikTok Accounts ({user['connected']})**\n"
            "Set your Zernio API Key to load connected accounts."
        )
        await query.edit_message_text(text, reply_markup=api_menu(), parse_mode="Markdown")

    elif data == "test_conn":
        if not user["api_key"]:
            await query.message.reply_text("❌ API Key সেট করা নেই। আগে API Key সেট করুন।")
        else:
            await query.message.reply_text("🧪 Testing connection... API Key ফরম্যাট ঠিক আছে। (Zernio এন্ডপয়েন্ট যুক্ত করতে হবে)")

    elif data == "back_main":
        remaining = remaining_text(user)
        text = (
            f"🎬 **TT : {BOT_NAME}**\n"
            "_Premium TikTok publishing panel_\n\n"
            f"Welcome back, **{user['name']}** 👋\n\n"
            f"🔐 Access: **ACTIVE**\n"
            f"💎 Plan: **{user['plan']}**\n"
            f"⏳ Remaining: **{remaining}**\n"
            "🔌 API & Account: **SETUP REQUIRED**\n\n"
            "Select an action below.\n\n"
            f"👤 Owner: {OWNER_USERNAME}"
        )
        await query.edit_message_text(text, reply_markup=main_menu(), parse_mode="Markdown")

    elif data == "my_status":
        remaining = remaining_text(user)
        await query.edit_message_text(
            "📊 **My Status**\n\n"
            f"Access: ACTIVE\n"
            f"Plan: {user['plan']}\n"
            f"Remaining: {remaining}\n"
            "API Key: " + ("SET" if user["api_key"] else "NOT SET"),
            reply_markup=back_menu(),
            parse_mode="Markdown"
        )

    elif data == "help":
        await query.edit_message_text(
            "❓ **Help & Guide**\n\n"
            "1. API & Account মেনুতে যান।\n"
            "2. Set API Key ক্লিক করে আপনার Zernio API Key দিন।\n"
            "3. Test Connection ক্লিক করে যাচাই করুন।\n"
            "4. Upload Video/Photo থেকে ফাইল পাঠান।",
            reply_markup=back_menu(),
            parse_mode="Markdown"
        )

    elif data == "upload_video":
        await query.edit_message_text(
            "🎥 **Upload Video**\n\n"
            "অনুগ্রহ করে আপনার ভিডিও ফাইল বা ভিডিও লিংক পাঠান।",
            reply_markup=back_menu()
        )

    elif data == "upload_photo":
        await query.edit_message_text(
            "🖼️ **Upload Photo**\n\n"
            "অনুগ্রহ করে আপনার ছবি ফাইল পাঠান।",
            reply_markup=back_menu()
        )

    elif data == "cancel":
        user["awaiting_api"] = False
        await query.edit_message_text("❌ বাতিল করা হয়েছে।", reply_markup=back_menu())

    # ---------- OWNER PANEL ----------
    elif data == "owner_users" and is_owner(uid):
        if not users:
            await query.edit_message_text("কোনো ইউজার নেই।", reply_markup=owner_panel_menu())
            return
        keyboard = []
        for u_id, u in users.items():
            if u_id == OWNER_ID:
                continue
            label = f"{u['name']} ({u_id}) — {u['plan']}"
            keyboard.append([InlineKeyboardButton(label, callback_data=f"pick_{u_id}")])
        keyboard.append([InlineKeyboardButton("⬅️ Back", callback_data="back_main")])
        await query.edit_message_text("👥 **Select a user to manage:**", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

    elif data.startswith("pick_") and is_owner(uid):
        target_id = int(data.split("_")[1])
        target = users.get(target_id)
        if not target:
            await query.edit_message_text("ইউজার পাওয়া যায়নি।")
            return
        await query.edit_message_text(
            f"👤 **{target['name']}**\n🆔 `{target_id}`\n💎 Plan: {target['plan']}\n⏳ {remaining_text(target)}\n\nকী করতে চান?",
            reply_markup=grant_duration_menu(target_id),
            parse_mode="Markdown"
        )

    elif data.startswith("grant_") and is_owner(uid):
        parts = data.split("_")
        days_str = parts[1]
        target_id = int(parts[2])
        target = users.get(target_id)
        if not target:
            await query.edit_message_text("ইউজার পাওয়া যায়নি।")
            return
        if days_str == "0":
            target["plan"] = "NONE"
            target["expiry"] = None
            msg = "❌ অ্যাক্সেস বাতিল করা হয়েছে।"
        elif days_str == "life":
            target["plan"] = "LIFETIME"
            target["expiry"] = None
            msg = "✅ Lifetime অ্যাক্সেস দেওয়া হলো।"
        else:
            days = int(days_str)
            target["plan"] = f"{days} DAY"
            target["expiry"] = datetime.now() + timedelta(days=days)
            msg = f"✅ {days} দিনের অ্যাক্সেস দেওয়া হলো।"
        await query.edit_message_text(msg, reply_markup=owner_panel_menu())

# ---------------- মেসেজ হ্যান্ডলার ----------------
async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid, update.effective_user.first_name)

    if not has_active_access(uid):
        await update.message.reply_text(
            f"❌ আপনার অ্যাক্সেস নেই।\n\n📞 যোগাযোগ করুন: {OWNER_USERNAME}",
            reply_markup=no_access_menu()
        )
        return

    if user.get("awaiting_api"):
        api_key = update.message.text.strip()
        user["api_key"] = api_key
        user["awaiting_api"] = False
        await update.message.reply_text(
            f"✅ API Key সেভ হয়েছে!\n\n🔑 `{api_key}`",
            parse_mode="Markdown",
            reply_markup=back_menu()
        )
    else:
        await update.message.reply_text(
            "দয়া করে মেনু থেকে একটি অপশন সিলেক্ট করুন।",
            reply_markup=back_menu()
        )

# ---------------- মেইন ----------------
def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("grant", grant_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    app.run_polling()

if __name__ == "__main__":
    main()
