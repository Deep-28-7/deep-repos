"""
Telegram Video Downloader Bot — PRO v3 (fixed)
"""

import asyncio
import base64
import json
import os
import random
import re
import sys
import time
from urllib.parse import quote as urlquote

import aiohttp
from aiohttp import web

from pyrogram import Client, filters, enums, idle
from pyrogram.errors import FloodWait, RPCError
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

try:
    import segno
    HAS_SEGNO = True
except ImportError:
    HAS_SEGNO = False
    print("⚠️ segno nahi hai — pip install segno karo (QR ke liye)")

# ======================================================================
# CONFIG
# ======================================================================
def load_env(path=".env"):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


load_env()

API_ID = int(os.environ.get("API_ID", "0") or 0)
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
USER_SESSION = os.environ.get("USER_SESSION", "")
OWNER_ID = int(os.environ.get("OWNER_ID", "0") or 0)
MONGO_URL = os.environ.get("MONGO_URL", "")
FREE_TOKENS = int(os.environ.get("FREE_TOKENS", "5"))
UPI_ID = os.environ.get("UPI_ID", "acharjee-1@ptaxis")
UPI_NAME = os.environ.get("UPI_NAME", "VIDEO BOT PRO")
KEEPALIVE_PORT = int(os.environ.get("PORT", "8080"))
REF_RANGE = (int(os.environ.get("REF_MIN", "10000000") or 10000000),
             int(os.environ.get("REF_MAX", "100000000") or 100000000))

PLANS = {
    "1d":   {"label": "1 Din",    "days": 1,    "price": 15},
    "3d":   {"label": "3 Din",    "days": 3,    "price": 30},
    "20d":  {"label": "20 Din",   "days": 20,   "price": 110},
    "30d":  {"label": "30 Din",   "days": 30,   "price": 130},
    "life": {"label": "Lifetime", "days": None, "price": 1500},
}

TMP = "tmp_downloads"
os.makedirs(TMP, exist_ok=True)

if not API_ID or not API_HASH or not BOT_TOKEN:
    print("❌ API_ID, API_HASH, BOT_TOKEN .env me chahiye")
    sys.exit(1)

# ======================================================================
# DESIGN HELPERS
# ======================================================================
LINE = "━━━━━━━━━━━━━━━━━━━━━━━"


def card(title, body):
    return f"{LINE}\n<b>{title}</b>\n{LINE}\n{body}\n{LINE}"


def btn(text, data=None, url=None):
    return InlineKeyboardButton(text, callback_data=data, url=url)


def kb(rows):
    return InlineKeyboardMarkup(rows)


def plans_keyboard():
    return [
        [btn("🔥 1 Din · ₹15", "buy:1d"),   btn("⚡ 3 Din · ₹30", "buy:3d")],
        [btn("📦 20 Din · ₹110", "buy:20d"), btn("🌟 30 Din · ₹130", "buy:30d")],
        [btn("♾ LIFETIME · ₹1500", "buy:life")],
    ]


def status_line(u):
    if u.get("plan") == "life":
        plan = "♾ <b>LIFETIME</b>"
    elif has_active_plan(u):
        p = PLANS.get(u["plan"], {})
        left = (u["expiry"] - now()) // 3600
        plan = f"⏳ <b>{p.get('label','?')}</b> · {left} ghante bache"
    else:
        plan = "🚫 <b>Plan khatam</b>"
    tk = u.get("tokens", 0)
    t = f"🎁 Free tokens: <b>{tk}</b>" if tk > 0 else "🎁 Tokens: <b>0</b> — ab PAID"
    return f"{plan}\n{t}"


def paid_wall(u):
    return (card("🔒  ACCESS  LOCKED",
                 f"🎁 Aapke <b>5 free tokens</b> khatam ho gaye!\n"
                 f"Ab har video ke liye plan chahiye 👇\n\n"
                 f"💰 1D <b>₹15</b> · 3D <b>₹30</b> · 20D <b>₹110</b>\n"
                 f"· 30D <b>₹130</b> · Lifetime <b>₹1500</b>"),
            kb(plans_keyboard() + [[btn("🎁 Mere tokens dekho", "tokens")]]))


# ======================================================================
# STORAGE (MongoDB > JSON)
# ======================================================================
class JsonStore:
    def __init__(self, path="db.json"):
        self.path = path
        self.data = {"users": {}, "pending": {}, "settings": {}}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self.data.update(json.load(f))
            except Exception:
                pass

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)

    def get_user(self, uid):
        return self.data["users"].get(str(uid), {"_id": str(uid)})

    def set_user(self, uid, doc):
        doc["_id"] = str(uid)
        self.data["users"][str(uid)] = doc
        self._save()

    def all_users(self):
        return list(self.data["users"].values())

    def del_user(self, uid):
        self.data["users"].pop(str(uid), None)
        self._save()

    def add_pending(self, doc):
        self.data["pending"][doc["ref"]] = doc
        self._save()

    def get_pending(self, ref):
        return self.data["pending"].get(str(ref))

    def update_pending(self, ref, **fields):
        d = self.data["pending"].get(str(ref))
        if d:
            d.update(fields)
            self._save()

    def del_pending(self, ref):
        self.data["pending"].pop(str(ref), None)
        self._save()

    def all_pending(self):
        return list(self.data["pending"].values())

    def set_setting(self, key, val):
        self.data["settings"][key] = val
        self._save()

    def get_setting(self, key, default=None):
        return self.data["settings"].get(key, default)


class MongoStore:
    def __init__(self, url):
        from pymongo import MongoClient
        db = MongoClient(url, serverSelectionTimeoutMS=8000)["tg_video_bot"]
        self.users, self.pending, self.settings = db.users, db.pending, db.settings

    def get_user(self, uid):
        return self.users.find_one({"_id": str(uid)}) or {"_id": str(uid)}

    def set_user(self, uid, doc):
        doc["_id"] = str(uid)
        self.users.replace_one({"_id": str(uid)}, doc, upsert=True)

    def all_users(self):
        return list(self.users.find({}))

    def del_user(self, uid):
        self.users.delete_one({"_id": str(uid)})

    def add_pending(self, doc):
        self.pending.replace_one({"_id": doc["ref"]}, doc, upsert=True)

    def get_pending(self, ref):
        return self.pending.find_one({"_id": str(ref)})

    def update_pending(self, ref, **fields):
        self.pending.update_one({"_id": str(ref)}, {"$set": fields})

    def del_pending(self, ref):
        self.pending.delete_one({"_id": str(ref)})

    def all_pending(self):
        return list(self.pending.find({}))

    def set_setting(self, key, val):
        self.settings.update_one({"_id": key}, {"$set": {"v": val}}, upsert=True)

    def get_setting(self, key, default=None):
        d = self.settings.find_one({"_id": key})
        return d["v"] if d else default


def make_store():
    if MONGO_URL:
        try:
            s = MongoStore(MONGO_URL)
            print("🗄 MongoDB connected")
            return s
        except Exception as e:
            print(f"⚠️ Mongo fail ({e}) → JSON storage")
    return JsonStore()


STORE = make_store()


# ======================================================================
# HELPERS
# ======================================================================
def now():
    return int(time.time())


def get_user(uid):
    u = STORE.get_user(uid)
    u.setdefault("tokens", FREE_TOKENS)
    u.setdefault("plan", "none")
    u.setdefault("expiry", 0)
    u.setdefault("created", now())
    return u


def save_user(u):
    STORE.set_user(u["_id"], u)


def has_active_plan(u):
    return u.get("plan") == "life" or (u.get("expiry") or 0) > now()


def activate_plan(u, plan_key):
    p = PLANS[plan_key]
    if p["days"] is None:
        u["plan"] = "life"
        u["expiry"] = 0
    else:
        u["plan"] = plan_key
        u["expiry"] = max(u.get("expiry") or 0, now()) + p["days"] * 86400
    u["last_paid"] = now()
    save_user(u)


def get_owner():
    return OWNER_ID or int(STORE.get_setting("owner_id", 0) or 0)


def is_owner(uid):
    return get_owner() == uid


def gen_ref():
    used = {p["ref"] for p in STORE.all_pending()}
    for _ in range(50):
        r = str(random.randint(*REF_RANGE))
        if r not in used:
            return r
    return str(random.randint(REF_RANGE[0], REF_RANGE[1] * 10))


def parse_link(text: str):
    m = re.search(r"t\.me/c/(\d+)/(\d+)", text)
    if m:
        return -int(m.group(1)), int(m.group(2))
    m = re.search(r"t\.me/([A-Za-z0-9_]{4,})/(\d+)", text)
    if m:
        return m.group(1), int(m.group(2))
    m = re.search(r"c\.me/(\d+)/(\d+)", text)
    if m:
        return -int(m.group(1)), int(m.group(2))
    m = re.search(r"t\.me/([A-Za-z0-9_]{4,})$", text)
    if m:
        return m.group(1), None
    return None, None


def upi_uri(amount, ref):
    return (f"upi://pay?pa={UPI_ID}&pn={urlquote(UPI_NAME)}"
            f"&am={amount}&cu=INR&tn=Ref{ref}&tr={ref}")


def make_qr_png(amount, ref):
    if not HAS_SEGNO:
        return None
    path = os.path.join(TMP, f"qr_{ref}.png")
    code = segno.make(upi_uri(amount, ref), error="m")
    code.save(path, kind="png", scale=10, border=3, dark="#0d1b2a", light="#ffffff")
    return path


# ======================================================================
# CLIENTS
# ======================================================================
bot = Client("bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN,
             workers=8, sleep_threshold=240)
user_client = None
if USER_SESSION:
    try:
        user_client = Client("dl", api_id=API_ID, api_hash=API_HASH,
                             session_string=USER_SESSION, workers=4,
                             sleep_threshold=240, no_updates=True)
    except Exception as e:
        print(f"⚠️ USER_SESSION load fail: {e}")


async def get_downloader(m):
    if user_client:
        try:
            if not getattr(user_client, "is_connected", False):
                await user_client.start()
            return user_client, True
        except Exception as e:
            await m.reply_text(f"⚠️ Downloader account nahi connected: {e}")
    return bot, False


# ======================================================================
# USER COMMANDS
# ======================================================================
@bot.on_message(filters.private & filters.command("start"))
async def cmd_start(c, m):
    try:
        u = get_user(m.from_user.id)
        if not u.get("registered"):
            u["registered"] = True
            u["name"] = m.from_user.first_name
            if not get_owner():
                STORE.set_setting("owner_id", m.from_user.id)
                u["role"] = "owner"
                save_user(u)
                await m.reply_text("👑 <b>Aap OWNER ho!</b>\n\n"
                                   "Commands: /pending /approve /reject /broadcast\n"
                                   "/users /addtoken /design /setinvite\n\n"
                                   "Neeche normal menu 👇")
        u = get_user(m.from_user.id)
        invite = STORE.get_setting("invite_link")
        inv = f"\n🔗 <b>Join:</b> {invite}" if invite else ""
        body = (f"Premium groups/channels se <b>video download</b>, seedha aapke DM me.\n\n"
                f"🆔 <code>{m.from_user.id}</code>\n"
                f"{status_line(u)}{inv}\n\n"
                f"👇 Plan chuno — UPI QR scan karo, bas!")
        await m.reply_text(card("🎬  𝗩𝗜𝗗𝗘𝗢  𝗕𝗢𝗧  𝗣𝗥𝗢", body),
                           reply_markup=kb(plans_keyboard() + [
                               [btn("📊 My Status", "status"), btn("🎁 Tokens", "tokens"),
                                btn("❓ Help", "help")]]))
    except Exception as e:
        import traceback
        traceback.print_exc()
        await m.reply_text("Start mein error: " + str(e))


@bot.on_message(filters.private & filters.command("help"))
async def cmd_help(c, m):
    await m.reply_text(card("❓  KAISE KAAM KARTA HAI",
        "1️⃣ Plan lo → QR scan → pay (note me <b>Ref</b>)\n"
        "2️⃣ Screenshot bhejo → owner approve → active\n"
        "3️⃣ <code>/dl</code> post-link ya <code>/recent</code> chat\n\n"
        f"🎁 Shuru me <b>5 free</b>, uske baad plan zaroori."))


@bot.on_message(filters.private & filters.command(["plans", "buy", "shop", "vip"]))
async def cmd_plans(c, m):
    u = get_user(m.from_user.id)
    await m.reply_text(card("💳  PLANS & PRICES",
                            f"Upar se chuno 👇\n\n{status_line(u)}\n\n"
                            f"🏦 UPI: <code>{UPI_ID}</code>"),
                       reply_markup=kb(plans_keyboard()))


@bot.on_message(filters.private & filters.command("status"))
async def cmd_status(c, m):
    u = get_user(m.from_user.id)
    await m.reply_text(card("📊  AAPKA STATUS",
        f"🆔 <code>{m.from_user.id}</code>\n{status_line(u)}"),
        reply_markup=kb(plans_keyboard() + [[btn("🏠 Home", "menu")]]))


@bot.on_message(filters.private & filters.command(["tokens", "token"]))
async def cmd_tokens(c, m):
    u = get_user(m.from_user.id)
    tk = u.get("tokens", 0)
    txt = (f"🎁 <b>{tk}</b> free tokens bache hain.\n" if tk > 0 else
           "🎁 Free tokens <b>khatam (0/5)</b>.\nAb sirf plan se download milega 💳\n")
    await m.reply_text(card("🎁  TOKENS", txt + "\n1 video = 1 token · Plan me unlimited"),
                       reply_markup=kb(plans_keyboard() + [[btn("🏠 Home", "menu")]]))


# ======================================================================
# CALLBACK QUERIES
# ======================================================================
@bot.on_callback_query()
async def on_cb(c, q):
    d = q.data or ""
    uid = q.from_user.id
    u = get_user(uid)

    try:
        if d == "menu":
            await q.message.edit_reply_markup(kb(plans_keyboard() +
                [[btn("📊 My Status", "status"), btn("🎁 Tokens", "tokens"), btn("❓ Help", "help")]]))
        elif d == "tokens":
            await q.message.edit_text(card("🎁  TOKENS",
                f"🎁 Bache: <b>{u.get('tokens',0)}</b> (max 5 free)\n"
                + ("Plan le lo → unlimited 👇" if u.get("tokens", 0) <= 0 else "1 video = 1 token")),
                reply_markup=kb(plans_keyboard() + [[btn("🏠 Home", "menu")]]))
        elif d == "status":
            await q.message.edit_text(card("📊  AAPKA STATUS", status_line(u)),
                                      reply_markup=kb(plans_keyboard() + [[btn("🏠 Home", "menu")]]))
        elif d == "help":
            await q.message.edit_text(card("❓  HELLO",
                "Plan lo → QR scan → pay (note me Ref) → screenshot → approve → <b>/dl link</b> 🎬"),
                reply_markup=kb([[btn("🏠 Home", "menu")]]))

        elif d.startswith("buy:"):
            pk = d.split(":", 1)[1]
            if pk not in PLANS:
                return await q.answer("Plan nahi mila", show_alert=True)
            ref = gen_ref()
            p = PLANS[pk]
            STORE.add_pending({"ref": ref, "uid": str(uid), "uname": q.from_user.first_name or "",
                               "plan": pk, "amount": p["price"], "status": "created",
                               "created": now()})
            await show_payment_card(c, q.message, ref, pk)
            await q.answer("Order ready — QR scan karo 📲")

        elif d.startswith("ready:"):
            ref = d.split(":", 1)[1]
            p = STORE.get_pending(ref)
            if not p or p["uid"] != str(uid):
                return await q.answer("Order nahi mila", show_alert=True)
            STORE.update_pending(ref, status="awaiting_screenshot")
            await q.message.reply_text(
                card("📸  FINAL STEP",
                     f"Ab payment ka <b>screenshot</b> (photo) is chat me bhejo.\n"
                     f"Ref: <code>{ref}</code>\n\nOwner approve karega → plan active 🎉"))
            await q.answer()

        elif d.startswith("cancel:"):
            ref = d.split(":", 1)[1]
            p = STORE.get_pending(ref)
            if p and (p["uid"] == str(uid) or is_owner(uid)):
                STORE.del_pending(ref)
                await q.message.delete()
                await q.message.reply_text(card("❌  CANCEL", f"Order <code>{ref}</code> cancel ho gaya."))
            await q.answer()

        elif d.startswith("ap:"):
            if not is_owner(uid):
                return await q.answer("Sirf owner ✅", show_alert=True)
            await approve_payment(c, d.split(":", 1)[1])
            await q.answer("Approved ✅")
        elif d.startswith("rj:"):
            if not is_owner(uid):
                return await q.answer("Sirf owner", show_alert=True)
            await reject_payment(c, d.split(":", 1)[1])
            await q.answer("Rejected ❌")
    except Exception as e:
        import traceback
        traceback.print_exc()
        try:
            await q.answer("Error: " + str(e), show_alert=True)
        except Exception:
            pass


async def show_payment_card(c, msg, ref, pk):
    p = PLANS[pk]
    qr_path = make_qr_png(p["price"], ref)
    caption = (
        f"💳 <b>PAY ₹{p['price']}</b> — {p['label']}\n{LINE}\n\n"
        f"📲 <b>QR scan karo</b> (GPay/PhonePe/Paytm/BHIM)\n"
        f"   Amount <b>₹{p['price']}</b> apne aap bhar jayega\n\n"
        f"🏦 UPI: <code>{UPI_ID}</code>\n"
        f"🔢 NOTE me likho: <b><code>{ref}</code></b>\n\n"
        f"⚠️ Ref ke bina payment approve nahi hoga!\n"
        f"Pay hone par neeche <b>[📸 Screenshot]</b> dabao."
    )
    buttons = kb([[btn("📸 Maine pay kiya — Screenshot bhejo", f"ready:{ref}")],
                  [btn("❌ Cancel", f"cancel:{ref}")]])
    try:
        if qr_path and os.path.exists(qr_path):
            sent = await msg.reply_photo(qr_path, caption=caption, reply_markup=buttons)
            try:
                os.remove(qr_path)
            except OSError:
                pass
            return sent
        else:
            return await msg.reply_text(
                caption + f"\n\n🔗 <a href='{upi_uri(p['price'], ref)}'>UPI app kholo</a>",
                reply_markup=buttons, disable_web_page_preview=True)
    except RPCError as e:
        return await msg.reply_text(f"QR bhejne me dikkat: {e}\n\n" + re.sub(r"<[^>]+>", "", caption),
                                    reply_markup=buttons)


# ======================================================================
# PAYMENT ACTIONS
# ======================================================================
async def approve_payment(c, ref):
    p = STORE.get_pending(ref)
    if not p or p["status"] == "approved":
        return
    u = get_user(int(p["uid"]))
    activate_plan(u, p["plan"])
    STORE.update_pending(ref, status="approved", decided=now())
    label = PLANS[p["plan"]]["label"]
    try:
        if p["plan"] == "life":
            valid = "♾ Hamesha ke liye!"
        else:
            valid = "⏰ Valid: " + time.strftime("%d-%m-%Y  %I:%M %p", time.localtime(u["expiry"]))
        await c.send_message(int(p["uid"]),
            card("🎉  PAYMENT  APPROVED",
                 f"Ref: <code>{ref}</code>\n"
                 f"📦 Plan: <b>{label}</b> — <b>ACTIVE</b> 💚\n{valid}\n\n"
                 f"Ab bhejo: <code>/dl</code> <i>post-link</i> ya <code>/recent</code> <i>chat</i> 🎬"),
            reply_markup=kb([[btn("🚀 Pehla video lo", "help")]]))
    except Exception:
        pass


async def reject_payment(c, ref):
    p = STORE.get_pending(ref)
    if not p:
        return
    STORE.update_pending(ref, status="rejected", decided=now())
    try:
        await c.send_message(int(p["uid"]),
            card("😔  PAYMENT  REJECTED",
                 f"Ref: <code>{ref}</code> approve nahi hua\n\n"
                 f"Dobara try karo 👇"))
    except Exception:
        pass


# ======================================================================
# SCREENSHOT RECEIVER
# ======================================================================
@bot.on_message(filters.private & (filters.photo | filters.document))
async def on_screenshot(c, m):
    uid = m.from_user.id
    if is_owner(uid):
        return
    pend = [p for p in STORE.all_pending() if p["uid"] == str(uid)
            and p["status"] in ("created", "awaiting_screenshot")]
    if not pend:
        await m.reply_text("Aapka koi pending order nahi hai 🤔\n"
                           "Pehle plan chuno: <b>/start</b> → QR → pay → fir screenshot bhejo.")
        return
    p = pend[-1]
    ref = p["ref"]
    path = await m.download(file_name=os.path.join(TMP, f"shot_{ref}.dat"))
    if not path:
        return await m.reply_text("Photo padh nahi paya — dobara bhejo 🙏")
    STORE.update_pending(ref, status="pending_review", shot_at=now())
    ow = get_owner()
    ids = []
    if ow:
        cap = (f"🧾 <b>PAYMENT REQUEST</b>\n{LINE}\n"
               f"🔢 Ref: <code>{ref}</code>\n"
               f"👤 User: <code>{p['uid']}</code> · {p.get('uname','')}\n"
               f"📦 Plan: <b>{PLANS[p['plan']]['label']}</b>\n"
               f"💰 Amount: <b>₹{p['amount']}</b>\n"
               f"🕒 {time.strftime('%d-%m %I:%M %p', time.localtime(now()))}\n{LINE}")
        try:
            s1 = await c.send_document(ow, path, caption=cap)
            ids.append(s1.id)
            s2 = await c.send_message(ow, f"⚖️ Ref <code>{ref}</code> — faisala:",
                reply_markup=kb([[btn("✅ APPROVE", f"ap:{ref}"), btn("❌ REJECT", f"rj:{ref}")]]))
            ids.append(s2.id)
        except Exception as e:
            await m.reply_text(f"⚠️ Owner tak nahi pahuncha ({e}). Owner ko bot me /start karne ko bolo.")
    try:
        os.remove(path)
    except OSError:
        pass
    await m.reply_text(card("📤  BHEJ DIYA",
        f"Ref <code>{ref}</code> ka screenshot owner ko pahunch gaya ✅\n"
        f"⏳ Thoda intezaar karo — approve hote hi yahi message aa jayega 🎉"))


# ======================================================================
# DOWNLOAD (5 free tokens → phir paid)
# ======================================================================
async def charge(u, kind):
    if has_active_plan(u):
        return True
    if u.get("tokens", 0) > 0:
        u["tokens"] -= 1
        save_user(u)
        return True
    return False


async def send_media_back(c, m, msg):
    path = None
    try:
        path = await c.download_media(msg, file_name=os.path.join(TMP, f"v_{int(time.time())}.dat"))
        if path:
            await m.reply_document(path, caption="🎬 Download complete")
            return True
    except FloodWait as e:
        await m.reply_text(f"⏳ Telegram limit: {e.value}s ruk jao")
    except RPCError as e:
        await m.reply_text(f"❌ Fail: {e}")
    finally:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
    return False


@bot.on_message(filters.private & filters.command("dl"))
async def cmd_dl(c, m):
    u = get_user(m.from_user.id)
    if not await charge(u, "dl"):
        txt, keys = paid_wall(u)
        return await m.reply_text(txt, reply_markup=keys)
    text = (m.text or "").replace("/dl", "", 1).strip()
    if not text:
        return await m.reply_text("Format: <code>/dl https://t.me/channel/123</code>")
    peer, mid = parse_link(text)
    if peer is None or mid is None:
        return await m.reply_text("Poora <b>post ka link</b> chahiye (end me number ho).\n"
                                  "Example: <code>/dl https://t.me/c/1234567/89</code>")
    dc, real = await get_downloader(m)
    if not real:
        return await m.reply_text("⚠️ Owner ka downloader account (USER_SESSION) laga nahi — "
                                  "sirf public limited chalega.")
    try:
        msg = await dc.get_messages(peer, message_ids=mid)
    except FloodWait as e:
        return await m.reply_text(f"⏳ {e.value}s ruk ke dobara try karo")
    except Exception as e:
        return await m.reply_text(f"❌ Access nahi: {e}\n(Private group → account uska member ho)")
    if msg is None or not (msg.video or msg.document or msg.animation or msg.audio or msg.photo):
        return await m.reply_text("Is message me koi file nahi hai 🤷")
    waiting = await m.reply_text(f"⬇️ Download ho rahi hai… ⏳\n{LINE}")
    ok = await send_media_back(dc, m, msg)
    if ok:
        await waiting.edit_text(f"✅ <b>Done!</b>  🎬")
    else:
        u["tokens"] += 1
        save_user(u)
        await waiting.edit_text("❌ Kuch galat hua — <b>token wapas</b> de diya.")


@bot.on_message(filters.private & filters.command("recent"))
async def cmd_recent(c, m):
    u = get_user(m.from_user.id)
    if not await charge(u, "recent"):
        txt, keys = paid_wall(u)
        return await m.reply_text(txt, reply_markup=keys)
    text = (m.text or "").replace("/recent", "", 1).strip()
    if not text:
        return await m.reply_text("Karo: <code>/recent @channelname</code>  ya  <code>/recent -1001234567890</code>")
    dc, _ = await get_downloader(m)
    peer, _x = parse_link(text)
    if peer is None:
        try:
            peer = int(text)
        except ValueError:
            peer = text.lstrip("@")
    try:
        vids = []
        async for mm in dc.get_chat_history(peer, limit=30):
            if mm.video or mm.animation or mm.document or mm.video_note:
                vids.append(mm)
            if len(vids) >= 10:
                break
    except FloodWait as e:
        return await m.reply_text(f"⏳ {e.value}s ruk jao")
    except Exception as e:
        return await m.reply_text(f"❌ {e}\n(Private group me member bano pehle)")
    if not vids:
        return await m.reply_text("🔍 Recent messages me koi video nahi mili.")
    await m.reply_text(card("🎯  MILENGI", f"<b>{len(vids)}</b> files — ek-ek karke bhej raha hoon…"))
    for i, mm in enumerate(vids, 1):
        await m.reply_text(f"[{i}/{len(vids)}] ⬇️")
        await send_media_back(dc, m, mm)
        await asyncio.sleep(2)


@bot.on_message(filters.private & filters.command("groups"))
async def cmd_groups(c, m):
    dc, real = await get_downloader(m)
    if not real:
        return await m.reply_text("⚠️ USER_SESSION nahi laga — list available nahi.")
    lines = []
    try:
        async for d in dc.get_dialogs():
            if d.chat.type in (enums.ChatType.GROUP, enums.ChatType.SUPERGROUP, enums.ChatType.CHANNEL):
                lines.append(f"• {d.chat.title}\n  <code>/recent {d.chat.id}</code>")
            if len(lines) >= 30:
                break
    except Exception as e:
        return await m.reply_text(f"Error: {e}")
    await m.reply_text(card("📂  MERI GROUPS", "\n".join(lines or ["(kuch nahi)"])))


# Sirf link bhejo (koi command nahi) → auto /dl
@bot.on_message(filters.private & filters.regex(r"https?://t\.me/") &
                ~filters.command(["dl", "recent", "start", "help", "status", "plans", "buy",
                                  "token", "tokens", "use", "groups", "shop", "vip",
                                  "broadcast", "bc", "send", "msg", "design", "addtoken",
                                  "pending", "users", "deluser", "approve", "reject", "setinvite"]))
async def auto_link(c, m):
    m.text = "/dl " + m.text
    await cmd_dl(c, m)


# ======================================================================
# OWNER COMMANDS
# ======================================================================
def need_owner(m):
    if not is_owner(m.from_user.id):
        asyncio.create_task(m.reply_text("🔒 Ye command sirf OWNER ke liye hai."))
        return False
    return True


@bot.on_message(filters.command("pending"))
async def owner_pending(c, m):
    if not need_owner(m):
        return
    ps = [p for p in STORE.all_pending()
          if p["status"] in ("pending_review", "awaiting_screenshot", "created")]
    if not ps:
        return await m.reply_text("✨ Koi pending payment nahi.")
    body = "\n\n".join(
        f"🔢 <code>{p['ref']}</code> · {p['uid']} · {PLANS[p['plan']]['label']} ₹{p['amount']} · {p['status']}"
        for p in ps)
    await m.reply_text(card("⏳  PENDING", body))


@bot.on_message(filters.command("approve"))
async def owner_approve_text(c, m):
    if not need_owner(m):
        return
    ref = (m.text or "").split()[-1] if len((m.text or "").split()) > 1 else ""
    if ref and STORE.get_pending(ref):
        await approve_payment(c, ref)
        await m.reply_text(f"✅ <code>{ref}</code> approved — plan active!")
    else:
        await m.reply_text("Ref nahi mila. /pending dekho.")


@bot.on_message(filters.command("reject"))
async def owner_reject_text(c, m):
    if not need_owner(m):
        return
    ref = (m.text or "").split()[-1] if len((m.text or "").split()) > 1 else ""
    if ref and STORE.get_pending(ref):
        await reject_payment(c, ref)
        await m.reply_text(f"❌ <code>{ref}</code> rejected.")
    else:
        await m.reply_text("Ref nahi mila.")


@bot.on_message(filters.command("users"))
async def owner_users(c, m):
    if not need_owner(m):
        return
    us = STORE.all_users()
    act = sum(1 for x in us if has_active_plan(get_user(int(x["_id"]))))
    earn = sum(p.get("amount", 0) for p in STORE.all_pending() if p["status"] == "approved")
    await m.reply_text(card("👥  STATS",
        f"Users: <b>{len(us)}</b>\nActive plans: <b>{act}</b>\n"
        f"Total earnings (approved): <b>₹{earn}</b>"))


@bot.on_message(filters.command("addtoken"))
async def owner_addtoken(c, m):
    if not need_owner(m):
        return
    args = (m.text or "").split()
    if len(args) < 3:
        return await m.reply_text("Use: <code>/addtoken user_id kitne</code>")
    uid, n = int(args[1]), int(args[2])
    u = get_user(uid)
    u["tokens"] += n
    save_user(u)
    await m.reply_text(f"🎁 <code>{uid}</code> ko +{n} tokens (ab {u['tokens']})")
    try:
        await c.send_message(uid, f"🎁 Owner ne <b>+{n} tokens</b> de diye! Total: <b>{u['tokens']}</b>")
    except Exception:
        pass


@bot.on_message(filters.command("deluser"))
async def owner_deluser(c, m):
    if not need_owner(m):
        return
    args = (m.text or "").split()
    if len(args) < 2:
        return await m.reply_text("Use: /deluser <user_id>")
    STORE.del_user(args[1])
    await m.reply_text(f"🗑 User <code>{args[1]}</code> delete.")


@bot.on_message(filters.command("setinvite"))
async def owner_setinvite(c, m):
    if not need_owner(m):
        return
    url = (m.text or "").replace("/setinvite", "").strip()
    if url:
        STORE.set_setting("invite_link", url)
        await m.reply_text("✅ Invite link save ho gaya.")


# ---------- DESIGN ----------
@bot.on_message(filters.command("design"))
async def owner_design(c, m):
    if not need_owner(m):
        return
    if "remove" in (m.text or "").lower():
        STORE.set_setting("design_b64", None)
        return await m.reply_text("🗑 Design remove ho gaya.")
    r = m.reply_to_message
    if not r or not (r.photo or r.animation or r.video or r.document or r.sticker):
        return await m.reply_text("Kisi <b>photo/GIF/video</b> ko reply karke likho <code>/design</code>\n"
                                  "Hatane ke liye: <code>/design remove</code>")
    path = await r.download(file_name=os.path.join(TMP, "design.dat"))
    if not path:
        return await m.reply_text("File nahi pad paya.")
    with open(path, "rb") as f:
        STORE.set_setting("design_b64", base64.b64encode(f.read()).decode())
    kind = "photo" if r.photo else "gif" if r.animation else "video" if r.video else "file"
    STORE.set_setting("design_kind", kind)
    os.remove(path)
    await m.reply_text(f"🎨 Design saved ({kind}) — ab har broadcast ke saath ye chalegi.")


async def design_path():
    b64 = STORE.get_setting("design_b64")
    if not b64:
        return None
    p = os.path.join(TMP, "design_cache.dat")
    if not os.path.exists(p):
        with open(p, "wb") as f:
            f.write(base64.b64decode(b64))
    return p


@bot.on_message(filters.command(["broadcast", "bc"]))
async def owner_broadcast(c, m):
    if not need_owner(m):
        return
    parts = (m.text or "").split(maxsplit=2)
    text = parts[2] if len(parts) > 2 else ""
    if not m.reply_to_message and not text:
        return await m.reply_text("Use: <code>/bc aapka message</code>\nYa kisi media ko reply karke <code>/bc message</code>")
    users = [int(x["_id"]) for x in STORE.all_users()]
    dp = await design_path()
    dkind = STORE.get_setting("design_kind", "photo")
    n = 0
    r = m.reply_to_message
    for uid in users:
        try:
            if r and r.photo:
                await c.send_photo(uid, r.photo.file_id, caption=text)
            elif r and r.animation:
                await c.send_animation(uid, r.animation.file_id, caption=text)
            elif dp and dkind == "gif":
                await c.send_animation(uid, dp, caption=text)
            elif dp:
                await c.send_photo(uid, dp, caption=text)
            else:
                await c.send_message(uid, text or "(photo dekhein 👇)")
            n += 1
            await asyncio.sleep(0.06)
        except FloodWait as e:
            await asyncio.sleep(min(e.value, 30))
        except Exception:
            continue
    await m.reply_text(card("📢  BROADCAST DONE", f"<b>{n}</b>/{len(users)} users tak pahuncha."))


@bot.on_message(filters.command(["send", "msg"]))
async def owner_send(c, m):
    if not need_owner(m):
        return
    mt = re.match(r"/(?:send|msg)\s+(\d+)\s+(.*)", (m.text or ""), re.S)
    if not mt:
        return await m.reply_text("Use: <code>/send user_id message</code>")
    uid, txt = int(mt.group(1)), mt.group(2)
    try:
        await c.send_message(uid, f"💬 <b>From Owner</b>\n{LINE}\n{txt}")
        await m.reply_text(f"✅ <code>{uid}</code> ko bhej diya.")
    except Exception as e:
        await m.reply_text(f"❌ Bhej nahi paya: {e} (user ne bot ko /start kiya ho to hi milega)")


# User ke normal messages owner ko forward
@bot.on_message(filters.private &
                ~filters.command(["start", "help", "plans", "buy", "status", "tokens", "token",
                                  "use", "dl", "recent", "groups", "approve", "reject", "pending",
                                  "users", "addtoken", "deluser", "design", "broadcast", "bc",
                                  "send", "msg", "setinvite", "shop", "vip"]) &
                ~filters.regex(r"https?://t\.me/") &
                ~filters.photo & ~filters.document)
async def reply_to_owner(c, m):
    uid = m.from_user.id
    if is_owner(uid) or not m.from_user:
        return
    u = get_user(uid)
    if not u.get("registered"):
        u["registered"] = True
        save_user(u)
    ow = get_owner()
    if ow and ow != uid and m.text:
        try:
            await c.send_message(ow,
                f"💬 <b>Reply se</b>\n👤 {m.from_user.first_name} <code>{uid}</code>\n{LINE}\n{m.text}")
        except Exception:
            pass


# ======================================================================
# SESSION LOGIN (mobile + OTP)
# ======================================================================
def print_session():
    temp = Client("login_helper", api_id=API_ID, api_hash=API_HASH)
    temp.start()
    me = temp.get_me()
    print(f"\n✅ Logged in as {me.first_name} (id {me.id})\n")
    print("Ye line .env / Render me paste karo:\n")
    print(f"USER_SESSION={temp.export_session_string()}\n")
    temp.stop()


# ======================================================================
# KEEPALIVE (Render)
# ======================================================================
async def keepalive():
    async def ping(r):
        html = f"<html><body style='background:#0d1b2a;color:#fff;font-family:sans-serif;text-align:center;padding-top:20%'><h1>🎬 Video Bot PRO</h1><p>✅ Running — {time.strftime('%d-%m-%Y %H:%M')}</p></body></html>"
        return web.Response(text=html, content_type="text/html")
    app = web.Application()
    app.router.add_get("/", ping)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", KEEPALIVE_PORT).start()
    print(f"💓 Keepalive on :{KEEPALIVE_PORT}")


# ======================================================================
# MAIN
# ======================================================================
async def main_async():
    print("=== BOOT: config check (values masked) ===")
    print(f"API_ID={API_ID or '(0!)'} API_HASH={str(API_HASH)[:3]}…{str(API_HASH)[-3:] if API_HASH else ''}")
    print(f"BOT_TOKEN={str(BOT_TOKEN)[:3]}…{str(BOT_TOKEN)[-3:] if BOT_TOKEN else ''}")
    print(f"USER_SESSION={'set ' + str(USER_SESSION)[:3] + '…' if USER_SESSION else '(nahi)'}, "
          f"MONGO_URL={'set' if MONGO_URL else '(nahi — JSON storage)'}")
    print(f"OWNER_ID={get_owner()}")

    await keepalive()
    print(">>> keepalive web server started, ab bot.start() ho raha hai...")

    await bot.start()
    me = await bot.get_me()
    print(f"🤖 Bot online: @{me.username} (id {me.id})")

    if user_client:
        try:
            await user_client.start()
            u = await user_client.get_me()
            print(f"👤 Downloader online: {u.first_name}")
            try:
                lk = await user_client.create_chat_invite_link(u.id, member_limit=None)
                STORE.set_setting("invite_link", lk.invite_link)
                print(f"🔗 Invite link: {lk.invite_link}")
            except Exception:
                pass
        except Exception as e:
            print(f"⚠️ Downloader connect fail: {e}")
    else:
        print("ℹ️ USER_SESSION nahi — sirf public links chalenge.")

    print(f"👑 Owner: {get_owner() or '(pehla /start wala)'}")
    print("✅ Bot ready — updates process ho rahe hain")

    await idle()
    await bot.stop()


if __name__ == "__main__":
    if "--login-session" in sys.argv:
        print_session()
    else:
        # Pyrogram creates its dispatcher tasks on the event loop captured
        # when Client is initialized. Reuse that same loop instead of
        # asyncio.run(), which creates a different loop and can cause:
        # "Task ... attached to a different loop" during bot.stop().
        loop = asyncio.get_event_loop()
        try:
            loop.run_until_complete(main_async())
        except KeyboardInterrupt:
            print("Bye 👋")
        except Exception:
            import traceback
            print("💥 BOT CRASH — poora error neeche:")
            traceback.print_exc()
            sys.stderr.flush()
            time.sleep(5)
            raise
        finally:
            if not loop.is_closed():
                loop.close()
