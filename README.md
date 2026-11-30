# 🎬 Telegram Video Downloader Bot — PRO (payments + QR + tokens + owner)

Python + Pyrogram bot. Do hisse:

| Hissa | Kya hai | Kaam |
|---|---|---|
| **Bot** | @BotFather wala bot | Users se baat, plan, QR payment, screenshot, owner commands |
| **Downloader** | Aapka personal Telegram account (mobile + OTP login) | Public + private groups se video nikalna |

> ⚠️ Private group ka content sirf tabhi download hoga jab login wale account ko uska
> **access ho** (member ya invite link se join). Bina access ke ghusna possible nahi aur
> ye Telegram policy/kanoon ke khilaf hai. Sirf apni permitted chats use karein.

---

## 💳 Plans

| Plan | Daam |
|---|---|
| 1 Din | ₹15 |
| 3 Din | ₹30 |
| 20 Din | ₹110 |
| 30 Din | ₹130 |
| Lifetime | ₹1500 |

**UPI ID:** `acharjee-1@ptaxis`

**Payment flow (amount ke hisaab se LIVE QR):**
```
/start → plan button → bot us plan ke amount ka UPI QR bhejta hai
   (QR me: pa=aapki UPI, am=price, note=Ref — sab auto-filled)
   → user GPay/PhonePe/Paytm/BHIM se scan → amount bharā milega → pay
   → "📸 Maine pay kiya" → screenshot bhejo → owner ✅/❌ → approve = active 🎉
   Manual: /approve <ref> , /reject <ref>
```
QR = **segno** (pure Python → Render par guaranteed chalta hai). Na bane to tap-UPI-link fallback.

**Free tokens (strict):** har naye user ko sirf **5 free downloads**. Khatam → bot download
rok deta hai aur **"🔒 ACCESS LOCKED" card** dikhata hai jisme plan buttons hain — phir sab PAID.
(Owner `/addtoken <id> <n>` se extra de sakta hai.)

**Ref batch:** har order ka unique 8-digit Ref `1,00,00,000–10,00,00,000` range se
(`REF_MIN`/`REF_MAX` .env me badle).

---

## 📋 Owner commands (sirf aap)

| Command | Kaam |
|---|---|
| `/pending` | Pending payments ki list |
| `/approve <ref>` / `/reject <ref>` | Manual approve/reject (buttons bhi hain) |
| `/users` | Total users, active plans, total earnings |
| `/addtoken <user_id> <n>` | Kisi ko free tokens |
| `/deluser <user_id>` | User delete |
| `/broadcast msg` / `/bc msg` | Saare users ko message (design ke saath) |
| `/send <user_id> msg` | Ek user ko message |
| `/design` | Photo/GIF/video ko reply karke → har broadcast me lagega. `/design remove` |
| `/setinvite <link>` | Naye users ko dikhane wala join link |

Users ke normal messages aapko (owner ko) forward ho jaate hain — support ke liye.

---

## 🚀 Setup (local, test)

1. Python **3.12** install (https://python.org).  > "3.16" exist nahi karta; Render pe 3.12 best. Check: `python --version`
2. `pip install -r requirements.txt`
3. `.env.example` → `.env` copy, bharo: `API_ID`, `API_HASH`, `BOT_TOKEN`
4. `python bot.py`  → pehle `/start` karne wala = owner (ya `OWNER_ID` set karo)

## 🔑 Session login (private groups) — ek baar, apne PC pe
```
python bot.py --login-session
```
Phone (+91...) → Telegram pe aaya OTP → 2FA ho to password → `USER_SESSION=1.6.....`
print hoga → **.env / Render env** me paste karo. Ye aapka Telegram account hai — kisi ko mat dena.

---

## ☁️ Render deploy (step by step)

**A) MongoDB (free)** — Render disk har restart pe reset hoti hai, isliye DB zaroori:
mongodb.com/cloud/atlas → **M0 free** → Database user (user+pass) → Network Access `0.0.0.0/0`
→ Connect → Drivers → Python → `mongodb+srv://...` copy → ye `MONGO_URL`.

**B) GitHub** (do tareeke)
- **Upload:** github.com → New repo → **Private** → "uploading an existing file" →
  `bot.py, requirements.txt, render.yaml, .env.example, .gitignore, README.md` drag → Commit.
- **Git:** folder me → `git init` → `git add .` → `git commit -m "v2"` →
  `git branch -M main` → `git remote add origin https://github.com/<user>/<repo>.git` → `git push -u origin main`
- ⚠️ **`.env` push mat karo** (asli keys). `.gitignore` use rokta hai.

**C) Render** — render.com → New + → **Web Service** → apna private repo Connect
(Build `pip install -r requirements.txt`, Start `python bot.py` — render.yaml se auto).
**Environment Variables** daalo:
```
API_ID, API_HASH, BOT_TOKEN, OWNER_ID, USER_SESSION, MONGO_URL, UPI_ID, FREE_TOKENS, PYTHON_VERSION=3.12
```
**Deploy** → logs: `🤖 Bot online` + `👤 Downloader online`.

**D) Free plan 15 min me sota hai** ⚠️ → kisi free pinger (UptimeRobot/cron-job) se
`https://<aapki-url>.onrender.com/` ko **har 5 min** hit karwao. 24/7 chahiye to Render
paid (~$7/mo) ya sasta VPS behtar.

---

## 🧪 Test (payment ke bina, local pe)
User → `/start` → plan → Ref/QR dikhega → nakli "screenshot" bhejo → owner ke DM me
✅/❌ card aayega → `/approve <ref>` → user ko 🎉 active → `/dl <public post link>` → file.

## ❗ Common problems
| Problem | Hal |
|---|---|
| Screenshot owner tak nahi gaya | Owner ne bot ko `/start` kiya ho (bot pehle DM nahi kar sakta) |
| Render pe data gayab | `MONGO_URL` set nahi — ye Render pe **anivarya** hai |
| QR nahi aaya | `pip install segno` (ya `requirements.txt` me hai). Fallback: UPI link |
| Private "Access nahi" | `USER_SESSION` wala account us group ka member nahi |
| USER_SESSION invalid | Dobara `python bot.py --login-session`, nayi string paste |
| Flood wait | Telegram limit — ruk jao, ek saath 10 se zyada mat maango |
| Bot so gaya (Render) | Uptime pinger lagaao (section D) |

## ⚖️ Fair use
Bot sirf utna kar sakta hai jitna aapka Telegram app. Doosron ka private/copyright content
bina permission lena galat hai — ye aapki zimmedari hai.

## 📁 Files
```
telegram-video-bot/
├── bot.py            # poora bot (QR payment, 5-free-then-paid, owner, design)
├── requirements.txt  # pyrogram, tgcrypto, pymongo, aiohttp, segno
├── .env.example      # -> .env banao
├── render.yaml       # Render config (Python 3.12)
├── .gitignore        # .env/db ko GitHub se bachata hai
└── README.md         # ye file
```
