import logging
import os
import uuid
from datetime import datetime, timedelta
from dotenv import load_dotenv
from fpdf import FPDF
import requests

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    PreCheckoutQueryHandler, filters, ContextTypes
)
from telegram.constants import ParseMode

from supabase import create_client, Client
import openai
from runwayml import RunwayML  # pip install runwayml
import replicate  # for music alternative

load_dotenv()

# ========================= CONFIG =========================
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
CHAPA_SECRET_KEY = os.getenv("CHAPA_SECRET_KEY")
RUNWAY_CLIENT = RunwayML(api_key=os.getenv("RUNWAY_API_KEY"))
REPLICATE_CLIENT = replicate.Client(api_token=os.getenv("REPLICATE_API_KEY"))

openai.api_key = OPENAI_API_KEY
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

logging.basicConfig(level=logging.INFO)
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_TELEGRAM_IDS", "").split(",") if x]

# ======================= HELPERS =======================
def get_or_create_user(telegram_id, username, full_name):
    data = supabase.table("users").select("*").eq("telegram_id", telegram_id).execute().data
    if not data:
        supabase.table("users").insert({
            "telegram_id": telegram_id, "username": username, "full_name": full_name,
            "credits": 20, "is_premium": False, "language": "en"
        }).execute()
    return supabase.table("users").select("*").eq("telegram_id", telegram_id).execute().data[0]

def deduct_credit(telegram_id, amount=1):
    user = get_or_create_user(telegram_id, None, None)
    if not user.get("is_premium"):
        new_credits = max(0, user.get("credits", 0) - amount)
        supabase.table("users").update({"credits": new_credits}).eq("telegram_id", telegram_id).execute()

def save_generation(telegram_id, tool_type, prompt, result, file_url=None):
    supabase.table("generations").insert({
        "telegram_id": telegram_id, "tool_type": tool_type, "prompt": prompt,
        "result": result[:1000], "file_url": file_url
    }).execute()

def generate_pdf(title: str, content: str) -> str:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", "B", 16)
    pdf.cell(0, 10, title, ln=1, align="C")
    pdf.set_font("Arial", size=12)
    pdf.multi_cell(0, 10, content)
    filename = f"output_{uuid.uuid4().hex[:8]}.pdf"
    pdf.output(filename)
    return filename

# ======================= KEYBOARDS =======================
def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👤 Account", callback_data="account"), InlineKeyboardButton("💎 Premium", callback_data="premium")],
        [InlineKeyboardButton("⚽ Live Football", callback_data="football")],
        [InlineKeyboardButton("🎬 Video", callback_data="video_gen"), InlineKeyboardButton("🎵 Music", callback_data="music_gen")],
        [InlineKeyboardButton("🧠 AI Tools", callback_data="ai_tools"), InlineKeyboardButton("🌐 Language", callback_data="lang")],
    ])

# ======================= START =======================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    get_or_create_user(user.id, user.username, user.full_name)
    await update.message.reply_text(
        "🌍 **Africa AI Bot v4.0 Final** — Addis Ababa Built 🇪🇹\n"
        "Full AI + Payments + Voice + PDF\nAmharic • Afaan Oromoo • English",
        reply_markup=main_menu(), parse_mode=ParseMode.MARKDOWN
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    db_user = get_or_create_user(user.id, None, None)
    lang = db_user.get("language", "en")

    if query.data == "premium":
        keyboard = [
            [InlineKeyboardButton("💰 Chapa (ETB 299)", callback_data="pay_chapa")],
            [InlineKeyboardButton("Telebirr / CBE Birr", callback_data="pay_telebirr")],
            [InlineKeyboardButton("Bank Transfer", callback_data="pay_bank")]
        ]
        await query.edit_message_text("💎 Choose Payment Method (Premium - ETB 299/month):", reply_markup=InlineKeyboardMarkup(keyboard))

    elif query.data == "pay_chapa":
        # Chapa integration
        tx_ref = f"ai_{user.id}_{int(datetime.now().timestamp())}"
        # In production: create Chapa session and send payment link
        await query.edit_message_text(f"🔗 Chapa Payment Link (tx_ref: {tx_ref})\nComplete payment then /paid {tx_ref}")

    elif query.data.startswith("pay_"):
        await query.edit_message_text("📲 Contact @youradmin for Telebirr/CBE/Ebirr/Bank details or manual verification.")

    elif query.data == "video_gen":
        await query.edit_message_text("🎬 Send video prompt (English works best):")
        context.user_data["awaiting"] = "video_gen"

    elif query.data == "music_gen":
        await query.edit_message_text("🎵 Describe music (e.g. 'Amharic traditional with modern trap, krar instrument'):")
        context.user_data["awaiting"] = "music_gen"

    elif query.data == "ai_tools":
        await query.edit_message_text("📝 Text / 📊 Business / 📄 CV (PDF export supported)", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data="main")]]))

    elif query.data == "football":
        # API-Football
        headers = {"x-apisports-key": os.getenv("API_FOOTBALL_KEY")}
        r = requests.get("https://v3.football.api-sports.io/fixtures?live=all", headers=headers)
        matches = r.json().get("response", [])
        text = "⚽ Live Matches:\n" + "\n".join([f"{m['teams']['home']['name']} vs {m['teams']['away']['name']}" for m in matches[:6]])
        await query.edit_message_text(text or "No live matches", reply_markup=main_menu())

    elif query.data == "lang":
        keyboard = [[InlineKeyboardButton(lang_name, callback_data=f"setlang_{code}")] for code, lang_name in [("en","English"), ("am","አማርኛ"), ("om","Afaan Oromoo")]]
        await query.edit_message_text("🌐 Choose Language:", reply_markup=InlineKeyboardMarkup(keyboard))

# ======================= MESSAGE & VOICE HANDLER =======================
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db_user = get_or_create_user(user.id, None, None)
    text = update.message.text or ""
    awaiting = context.user_data.get("awaiting")

    if not db_user.get("is_premium") and db_user.get("credits", 0) < 1:
        await update.message.reply_text("❌ No credits. Upgrade to Premium!")
        return

    # Voice handling
    if update.message.voice or update.message.audio:
        file = await update.message.voice.get_file() if update.message.voice else await update.message.audio.get_file()
        file_bytes = await file.download_as_bytearray()
        transcript = openai.audio.transcriptions.create(
            model="whisper-1",
            file=("voice.ogg", bytes(file_bytes)),
            language=None  # auto-detect (supports Amharic reasonably)
        ).text
        text = transcript
        await update.message.reply_text(f"🎙 Transcribed ({db_user['language']}): {text[:200]}...")

    if awaiting == "video_gen":
        await update.message.reply_text("🎬 Generating with Runway Gen-4...")
        # Real Runway call
        task = RUNWAY_CLIENT.image_to_video.create(
            model="gen-4",
            prompt=text,
            duration=5
        )
        # Poll for result in production
        await update.message.reply_text(f"✅ Video task created: {task.id}\nCheck later or use webhook.")

    elif awaiting == "music_gen":
        await update.message.reply_text("🎵 Generating music...")
        # Replicate / MusicGen alternative (Suno no public API)
        output = replicate.run(
            "meta/musicgen:large",
            input={"prompt": text, "duration": 15}
        )
        await update.message.reply_audio(audio=output[0], title="AI Music - Africa AI Bot")

    elif "cv" in text.lower() or "business" in text.lower():
        result = openai.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "system", "content": f"Respond in {db_user['language']}"}, {"role": "user", "content": text}]
        ).choices[0].message.content
        
        pdf_path = generate_pdf("Africa AI Document", result)
        await update.message.reply_document(open(pdf_path, "rb"), caption="📄 PDF Ready!")
        os.remove(pdf_path)
        save_generation(user.id, "document", text, result)

    else:
        response = openai.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "system", "content": f"You are helpful. Reply in {db_user.get('language', 'en')}"}, {"role": "user", "content": text}]
        ).choices[0].message.content
        await update.message.reply_text(response)

    deduct_credit(user.id)
    context.user_data["awaiting"] = None

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    # Simple admin stats
    users = supabase.table("users").select("count").execute()
    await update.message.reply_text(f"👑 Admin Dashboard\nTotal Users: {users.data[0]['count']}\nPremium: Check Supabase")

# ======================= MAIN =======================
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT | filters.VOICE | filters.AUDIO, handle_message))

    print("🚀 Africa AI Bot v4.0 FULLY RUNNING - Addis Ababa, Ethiopia")
    app.run_polling()

if __name__ == "__main__":
    main()
