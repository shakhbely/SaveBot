"""
Telegram Video + Audio Downloader & Song-Finder Bot
=================================================

- YouTube / Instagram / TikTok’dan video yuklab beradi (yt-dlp).
- Inline tugma orqali videodagi qo‘shiqni topadi (ACRCloud).
- Admin panel: majburiy obuna kanalini sozlash va adminlarni boshqarish.
"""

import os
import json
import time
import uuid
import tempfile
import hmac
import hashlib
import base64
from urllib.parse import urlparse
import asyncio
import requests
import yt_dlp as ytdl
from aiogram import Bot, Dispatcher, types
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils import exceptions, executor

# ---------------- ENV VARIABLES ----------------
BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
BOT_OWNER_ID = int(os.getenv('BOT_OWNER_ID') or 0)
ACR_HOST = os.getenv('ACR_HOST')
ACR_ACCESS_KEY = os.getenv('ACR_ACCESS_KEY')
ACR_ACCESS_SECRET = os.getenv('ACR_ACCESS_SECRET')
INITIAL_FORCE_SUBSCRIBE = os.getenv('INITIAL_FORCE_SUBSCRIBE')

if not BOT_TOKEN:
    raise SystemExit('❌ TELEGRAM_BOT_TOKEN topilmadi! Render panelida Environment Variables qo‘shing.')

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(bot)

CONFIG_PATH = 'config.json'
PENDING = {}

# ---------------- CONFIG HELPERS ----------------
def load_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    cfg = {'force_subscribe': INITIAL_FORCE_SUBSCRIBE or '', 'admins': [BOT_OWNER_ID] if BOT_OWNER_ID else []}
    save_config(cfg)
    return cfg

def save_config(cfg):
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

CONFIG = load_config()

def is_admin(user_id: int) -> bool:
    return user_id == BOT_OWNER_ID or (user_id in CONFIG.get('admins', []))

# ---------------- FORCE SUBSCRIBE CHECK ----------------
async def check_force_subscribe(user_id: int):
    chat = CONFIG.get('force_subscribe')
    if not chat:
        return True, None
    try:
        member = await bot.get_chat_member(chat, user_id)
        if member.status in ('creator', 'administrator', 'member'):
            return True, None
        else:
            return False, f"Iltimos avvalo {chat} kanaliga obuna bo‘ling."
    except exceptions.TelegramAPIError:
        return False, "❌ Kanalni tekshirib bo‘lmadi. Botni kanalga admin qiling."

# ---------------- YT-DLP DOWNLOAD ----------------
def download_with_yt_dlp(url: str, tmpdir: str) -> str:
    opts = {
        'outtmpl': os.path.join(tmpdir, '%(id)s.%(ext)s'),
        'format': 'bestvideo+bestaudio/best',
        'merge_output_format': 'mp4',
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
    }
    with ytdl.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        if not os.path.exists(filename):
            alt = filename + '.mp4'
            if os.path.exists(alt):
                filename = alt
        return filename

# ---------------- FFMPEG EXTRACT ----------------
def extract_audio(video_path: str, out_path: str, duration: int = 30) -> str:
    cmd = f"ffmpeg -y -i \"{video_path}\" -t {duration} -vn -acodec libmp3lame -ar 44100 -ac 2 \"{out_path}\""
    rc = os.system(cmd)
    if rc != 0:
        raise RuntimeError('ffmpeg audio ajrata olmadi')
    return out_path

# ---------------- ACRCLOUD RECOGNIZE ----------------
def recognize_acrcloud(file_path: str) -> dict:
    if not (ACR_HOST and ACR_ACCESS_KEY and ACR_ACCESS_SECRET):
        return {'error': 'ACRCloud sozlamalari topilmadi'}
    http_method = 'POST'
    http_uri = '/v1/identify'
    data_type = 'audio'
    signature_version = '1'
    timestamp = str(int(time.time()))
    string_to_sign = '\n'.join([http_method, http_uri, ACR_ACCESS_KEY, data_type, signature_version, timestamp])
    sign = base64.b64encode(hmac.new(ACR_ACCESS_SECRET.encode('utf-8'), string_to_sign.encode('utf-8'), digestmod=hashlib.sha1).digest()).decode('utf-8')
    files = {'sample': open(file_path, 'rb')}
    data = {'access_key': ACR_ACCESS_KEY, 'data_type': data_type, 'signature': sign, 'signature_version': signature_version, 'timestamp': timestamp}
    url = f'https://{ACR_HOST}{http_uri}'
    resp = requests.post(url, files=files, data=data, timeout=30)
    try:
        return resp.json()
    except Exception:
        return {'error': f'ACRCloud javobida xato: {resp.status_code} {resp.text}'}

# ---------------- COMMAND HANDLERS ----------------
@dp.message_handler(commands=['start', 'help'])
async def cmd_start(message: types.Message):
    await message.reply("👋 Salom! Menga YouTube / TikTok / Instagram link yuboring.\nAdmin bo‘lsangiz: /admin")

@dp.message_handler(commands=['admin'])
async def cmd_admin(message: types.Message):
    if not is_admin(message.from_user.id):
        await message.reply('❌ Siz admin emassiz.')
        return
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton('📌 Kanalni o‘rnatish', callback_data='admin:set_channel'))
    kb.add(InlineKeyboardButton('❌ Kanalni o‘chirish', callback_data='admin:unset_channel'))
    kb.add(InlineKeyboardButton('⚙️ Konfiguratsiyani ko‘rish', callback_data='admin:show_config'))
    kb.add(InlineKeyboardButton('➕ Admin qo‘shish', callback_data='admin:add_admin'))
    kb.add(InlineKeyboardButton('➖ Admin o‘chirish', callback_data='admin:remove_admin'))
    await message.reply('Admin panel:', reply_markup=kb)

@dp.callback_query_handler(lambda c: c.data and c.data.startswith('admin:'))
async def admin_callback(cb: types.CallbackQuery):
    action = cb.data.split(':', 1)[1]
    if not is_admin(cb.from_user.id):
        await cb.answer('❌ Siz admin emassiz.', show_alert=True)
        return
    if action == 'set_channel':
        await cb.message.answer("Kanal username yuboring: /set_channel @kanal")
    elif action == 'unset_channel':
        CONFIG['force_subscribe'] = ''
        save_config(CONFIG)
        await cb.message.answer("✅ Kanal o‘chirildi.")
    elif action == 'show_config':
        await cb.message.answer("⚙️ Hozirgi konfiguratsiya:\n" + json.dumps(CONFIG, indent=2, ensure_ascii=False))
    elif action == 'add_admin':
        await cb.message.answer("Yangi admin qo‘shish: /add_admin <user_id>")
    elif action == 'remove_admin':
        await cb.message.answer("Adminni o‘chirish: /remove_admin <user_id>")
    await cb.answer()

@dp.message_handler(commands=['set_channel'])
async def cmd_set_channel(message: types.Message):
    if not is_admin(message.from_user.id):
        return await message.reply('❌ Siz admin emassiz.')
    parts = message.text.split()
    if len(parts) < 2:
        return await message.reply('Foydalanish: /set_channel @kanal')
    channel = parts[1].strip()
    CONFIG['force_subscribe'] = channel
    save_config(CONFIG)
    await message.reply(f"✅ Majburiy kanal: {channel}")

# ---------------- MAIN PROCESS ----------------
@dp.message_handler(content_types=types.ContentType.TEXT)
async def handle_text(message: types.Message):
    ok, err = await check_force_subscribe(message.from_user.id)
    if not ok:
        return await message.reply(err)
    text = message.text.strip()
    parsed = urlparse(text)
    if parsed.scheme and parsed.netloc:
        await message.reply("📥 Yuklanmoqda, kuting...")
        await process_url_and_send(message, text)
    else:
        await message.reply("❌ Faqat YouTube / TikTok / Instagram URL yuboring.")

async def process_url_and_send(message: types.Message, url: str):
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = await asyncio.get_event_loop().run_in_executor(None, lambda: download_with_yt_dlp(url, tmpdir))
    except Exception as e:
        return await message.reply(f"❌ Yuklashda xato: {e}")
    cid = str(uuid.uuid4())
    PENDING[cid] = filepath
    kb = InlineKeyboardMarkup().add(InlineKeyboardButton("🎵 Qo‘shiqni yuklab olish", callback_data=f'song:{cid}'))
    await message.answer_video(open(filepath, 'rb'), caption="✅ Videoni yukladim. Tugmani bosing.", reply_markup=kb)

@dp.callback_query_handler(lambda c: c.data and c.data.startswith('song:'))
async def callback_song(callback_query: types.CallbackQuery):
    await callback_query.answer("🎵 Qo‘shiq qidirilmoqda...")
    cid = callback_query.data.split(':', 1)[1]
    if cid not in PENDING:
        return await callback_query.message.reply("❌ Fayl topilmadi.")
    video_path = PENDING[cid]
    tmp_audio = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4()}.mp3")
    try:
        extract_audio(video_path, tmp_audio, duration=30)
        result = await asyncio.get_event_loop().run_in_executor(None, lambda: recognize_acrcloud(tmp_audio))
    except Exception as e:
        return await callback_query.message.reply(f"❌ Audio xatosi: {e}")
    if result.get('error'):
        return await callback_query.message.reply(f"❌ Aniqlash xatosi: {result['error']}")
    status = result.get('status', {})
    if status.get('msg') == 'Success' and result.get('metadata'):
        music = result['metadata'].get('music', [])
        if music:
            top = music[0]
            title = top.get('title', 'Noma’lum')
            artists = ', '.join([a.get('name') for a in top.get('artists', [])])
            album = top.get('album', {}).get('name') if top.get('album') else None
            msg = f"🎵 Topildi:\n<b>{title}</b> — {artists}\n"
            if album: msg += f"Album: {album}\n"
            await callback_query.message.reply(msg, parse_mode='HTML')
            try:
                await callback_query.message.reply_audio(open(tmp_audio, 'rb'), caption="🎧 30 soniyalik audio namuna")
            except Exception:
                pass
            return
    await callback_query.message.reply("❌ Qo‘shiq topilmadi.")

# ---------------- START BOT ----------------
if __name__ == '__main__':
    print("✅ Bot ishga tushdi...")
    executor.start_polling(dp, skip_updates=True)
