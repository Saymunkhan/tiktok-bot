import os
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

# ================= CONFIG =================
TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
OWNER_USERNAME = "@Soikat69x"
# ==========================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

# ইন-মেমোরি ডাটাবেস (Deplexo-তে ডিস্ক এফেমেরাল, তাই মেমোরিতে রাখা হলো)
# প্রোডাকশনে বাইরের DB ব্যবহার করবেন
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

# ---------------- ইউজার হেল্পার ----------------
def get_user(user_id, first_name):
    if user_id not in users:
        users[user_id] = {
            "name": first_name,
            "api_key": None,
            "anti_lag": False,
            "default_account": None,
            "connected": 0,
            "awaiting_api": False
        }
    return users[user_id]

# ---------------- হ্যান্ডলার ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    get_user(user.id, user.first_name)

    await update.message.reply_text("✅ You already have active access.")

    text = (
        "🎬 **TT : XPEOM UPLOADER**\n"
        "_Premium TikTok publishing panel_\n\n"
        f"Welcome back, **{user.first_name}** 👋\n\n"
        "🔐 Access: **ACTIVE**\n"
        "💎 Plan: **7 DAY TRIAL**\n"
        "⏳ Remaining: **7 DAY | 1 WEEK | 0 MONTH**\n"
        "🔌 API & Account: **SETUP REQUIRED**\n\n"
        "Select an action below. Video and photo upload are available directly from this menu.\n\n"
        f"👤 Owner: {OWNER_USERNAME}"
    )
    await update.message.reply_text(text, reply_markup=main_menu(), parse_mode="Markdown")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    uid = query.from_user.id
    user = get_user(uid, query.from_user.first_name)

    if data == "api_account":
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
        await query.answer(f"Anti Lag Upload: {'ON' if user['anti_lag'] else 'OFF'}")
        # রিফ্রেশ API মেনু
        key_status = user["api_key"] if user["api_key"] else "NOT SET"
        anti = "ON" if user["anti_lag"] else "OFF"
        text = (
            "🔌 **API & Account Settings**\n\n"
            f"🔑 API Key: **{key_status}**\n"
            f"⚡ Anti Lag Upload: **{anti}**\n"
            "_ON = apply automatically; OFF = ask during upload._\n\n"
            "🎯 Default TikTok Account: **Not set**\n\n"
            "📱 **Connected TikTok Accounts (0)**\n"
            "Set your Zernio API Key to load connected accounts."
        )
        await query.edit_message_text(text, reply_markup=api_menu(), parse_mode="Markdown")

    elif data == "test_conn":
        if not user["api_key"]:
            await query.message.reply_text("❌ API Key সেট করা নেই। আগে API Key সেট করুন।")
        else:
            # এখানে Zernio API-তে রিকোয়েস্ট পাঠিয়ে যাচাই করবেন
            await query.message.reply_text("🧪 Testing connection... API Key ফরম্যাট ঠিক আছে। (Zernio এন্ডপয়েন্ট যুক্ত করতে হবে)")

    elif data == "back_main":
        text = (
            "🎬 **TT : XPEOM UPLOADER**\n"
            "_Premium TikTok publishing panel_\n\n"
            f"Welcome back, **{user['name']}** 👋\n\n"
            "🔐 Access: **ACTIVE**\n"
            "💎 Plan: **7 DAY TRIAL**\n"
            "⏳ Remaining: **7 DAY | 1 WEEK | 0 MONTH**\n"
            "🔌 API & Account: **SETUP REQUIRED**\n\n"
            "Select an action below.\n\n"
            f"👤 Owner: {OWNER_USERNAME}"
        )
        await query.edit_message_text(text, reply_markup=main_menu(), parse_mode="Markdown")

    elif data == "my_status":
        await query.edit_message_text(
            "📊 **My Status**\n\n"
            "Access: ACTIVE\n"
            "Plan: 7 DAY TRIAL\n"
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

async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid, update.effective_user.first_name)

    if user.get("awaiting_api"):
        api_key = update.message.text.strip()
        user["api_key"] = api_key
        user["awaiting_api"] = False
        await update.message.reply_text(
            f"✅ API Key সেভ হয়েছে!\n\n🔑 `{api_key}`",
            parse_mode="Markdown",
            reply_markup=back_menu()
        )
    else:
        await update.message.reply_text(
            "দয়া করে মেনু থেকে একটি অপশন সিলেক্ট করুন।",
            reply_markup=back_menu()
        )

# ---------------- মেইন ----------------
def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    app.run_polling()

if __name__ == "__main__":
    main()