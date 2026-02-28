#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🍌 NanaBanana Pro v1 — Luxury AI Image Studio
واجهة ويب فاخرة مع لوحة تحكم متكاملة
"""

import os, re, time, sqlite3, base64, json
from datetime import datetime

import requests
from flask import (Flask, request, jsonify, render_template_string,
                   redirect, session, abort, Response)
from core import generate as core_generate, parse_proxy_string

app = Flask(__name__)
app.secret_key = "NB_PRO_SECRET_2025_X9Z_LUXURY"

ADMIN_IP          = "188.248.73.49"
ADMIN_USER        = "admin"
ADMIN_PASS        = "79576086"
DB_PATH           = "nanobanana.db"
IMG_SECRET        = "NBP_IMG_TOKEN_SECRET_2025"
SPAM_LIMIT        = 7
SPAM_WINDOW_SEC   = 3600
BAN_DURATION_DAYS = 1

ARAB_COUNTRIES = {
    "DZ","BH","KM","DJ","EG","IQ","JO","KW","LB","LY",
    "MR","MA","OM","PS","QA","SA","SO","SD","SY","TN","AE","YE"
}

VALID_RESOLUTIONS   = {"1K","2K","4K"}
VALID_ASPECT_RATIOS = {"Auto","1:1","9:16","16:9","3:4","4:3","3:2","2:3"}
VALID_FORMATS       = {"png","jpg","webp"}

# ══════ DB ══════

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            ip TEXT PRIMARY KEY,
            country TEXT,
            created_at REAL DEFAULT (unixepoch()),
            is_banned INTEGER DEFAULT 0,
            ban_until REAL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_ip TEXT,
            token TEXT UNIQUE,
            original_url TEXT,
            prompt TEXT,
            mode TEXT,
            settings TEXT,
            created_at REAL DEFAULT (unixepoch())
        );
        CREATE TABLE IF NOT EXISTS proxies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            proxy_str TEXT NOT NULL,
            added_at REAL DEFAULT (unixepoch()),
            in_use INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS generation_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_ip TEXT,
            created_at REAL DEFAULT (unixepoch())
        );
        """)

init_db()

# ══════ Helpers ══════

def get_real_ip():
    for h in ("X-Forwarded-For","X-Real-IP","CF-Connecting-IP"):
        v = request.headers.get(h)
        if v:
            return v.split(",")[0].strip()
    return request.remote_addr or "0.0.0.0"

def check_ip_country(ip):
    try:
        r = requests.get(f"http://ip-api.com/json/{ip}?fields=countryCode,country,status", timeout=5)
        data = r.json()
        if data.get("status") == "success":
            return {"code": data.get("countryCode","??"), "name": data.get("country","Unknown")}
    except:
        pass
    return {"code":"??","name":"Unknown"}

def encode_url(url):
    raw = f"{url}|||{IMG_SECRET}"
    return base64.urlsafe_b64encode(raw.encode()).decode()

def decode_url(token):
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        parts = raw.rsplit("|||", 1)
        if len(parts) == 2 and parts[1] == IMG_SECRET:
            return parts[0]
    except:
        pass
    return None

def get_or_register_user(ip):
    with get_db() as db:
        row = db.execute("SELECT * FROM users WHERE ip=?", (ip,)).fetchone()
        if row:
            return dict(row)
        country = check_ip_country(ip)
        if country["code"] not in ARAB_COUNTRIES:
            return None
        db.execute("INSERT INTO users (ip, country) VALUES (?,?)", (ip, country["name"]))
        return {"ip": ip, "country": country["name"], "is_banned": 0, "ban_until": 0}

def is_user_banned(ip):
    with get_db() as db:
        row = db.execute("SELECT is_banned, ban_until FROM users WHERE ip=?", (ip,)).fetchone()
        if not row:
            return False, ""
        if row["is_banned"] and row["ban_until"] > time.time():
            until = datetime.fromtimestamp(row["ban_until"]).strftime("%Y-%m-%d %H:%M")
            return True, until
        if row["is_banned"] and row["ban_until"] <= time.time():
            db.execute("UPDATE users SET is_banned=0, ban_until=0 WHERE ip=?", (ip,))
    return False, ""

def check_spam(ip):
    cutoff = time.time() - SPAM_WINDOW_SEC
    with get_db() as db:
        count = db.execute(
            "SELECT COUNT(*) FROM generation_log WHERE user_ip=? AND created_at>?",
            (ip, cutoff)
        ).fetchone()[0]
        if count >= SPAM_LIMIT:
            ban_until = time.time() + (BAN_DURATION_DAYS * 86400)
            db.execute("UPDATE users SET is_banned=1, ban_until=? WHERE ip=?", (ban_until, ip))
            return True
    return False

def log_generation(ip):
    with get_db() as db:
        db.execute("INSERT INTO generation_log (user_ip) VALUES (?)", (ip,))

def save_image(ip, original_url, prompt, mode, settings):
    token = encode_url(original_url)
    with get_db() as db:
        db.execute(
            "INSERT OR IGNORE INTO images (user_ip, token, original_url, prompt, mode, settings) VALUES (?,?,?,?,?,?)",
            (ip, token, original_url, prompt, mode, json.dumps(settings))
        )
    return token

def get_random_proxy():
    with get_db() as db:
        row = db.execute("SELECT id, proxy_str FROM proxies WHERE in_use=0 ORDER BY RANDOM() LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE proxies SET in_use=1 WHERE id=?", (row["id"],))
            return row["id"], row["proxy_str"]
    return None, None

def release_proxy(proxy_id, delete=True):
    with get_db() as db:
        if delete:
            db.execute("DELETE FROM proxies WHERE id=?", (proxy_id,))
        else:
            db.execute("UPDATE proxies SET in_use=0 WHERE id=?", (proxy_id,))

def fmt_time(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "—"

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if get_real_ip() != ADMIN_IP:
            abort(403)
        if not session.get("admin_logged"):
            return redirect("/admin/login")
        return f(*args, **kwargs)
    return decorated

def check_access():
    ip = get_real_ip()
    if ip == ADMIN_IP:
        with get_db() as db:
            db.execute("INSERT OR IGNORE INTO users (ip, country) VALUES (?,?)", (ip, "Admin"))
        return {"ip": ip, "country": "Admin"}, None
    user = get_or_register_user(ip)
    if user is None:
        resp = render_template_string(FORBIDDEN_T, style=STYLE,
            title="غير مصرح بالوصول",
            message="عذراً، هذه المنصة متاحة للمستخدمين من الدول العربية فقط.")
        return None, (resp, 403)
    banned, until = is_user_banned(ip)
    if banned:
        resp = render_template_string(FORBIDDEN_T, style=STYLE,
            title="حسابك محظور مؤقتاً",
            message=f"تم تعليق وصولك بسبب الإفراط في الاستخدام. سيُرفع الحظر في: {until}")
        return None, (resp, 429)
    return user, None


# ══════ CSS Style ══════
STYLE = """
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,300;0,400;0,600;1,300;1,400&family=Montserrat:wght@300;400;500;600;700&display=swap');

*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

:root {
  --gold: #C9A84C; --gold-lt: #E8D08A; --gold-dk: #8B6914;
  --dark: #07080A; --dark2: #0E0F14; --dark3: #161820; --dark4: #1D1F28;
  --white: #F0EBE0; --muted: #7A7565;
  --border: rgba(201,168,76,0.16); --glow: rgba(201,168,76,0.09);
}

html { scroll-behavior: smooth; }
body {
  background: var(--dark); color: var(--white);
  font-family: 'Montserrat', sans-serif; min-height: 100vh; overflow-x: hidden;
}
body::before {
  content: ''; position: fixed; inset: 0; z-index: -2;
  background:
    radial-gradient(ellipse 80% 60% at 50% -10%, rgba(201,168,76,0.07) 0%, transparent 65%),
    radial-gradient(ellipse 50% 40% at 85% 85%, rgba(201,168,76,0.04) 0%, transparent 55%);
}
body::after {
  content: ''; position: fixed; inset: 0; z-index: -1;
  background-image: url("data:image/svg+xml,%3Csvg width='80' height='80' viewBox='0 0 80 80' xmlns='http://www.w3.org/2000/svg'%3E%3Cg fill='%23C9A84C' fill-opacity='0.012'%3E%3Cpath d='M0 0h40v40H0V0zm40 40h40v40H40V40z'/%3E%3C/g%3E%3C/svg%3E");
}

/* Scrollbar */
::-webkit-scrollbar { width: 6px; } ::-webkit-scrollbar-track { background: var(--dark2); }
::-webkit-scrollbar-thumb { background: var(--gold-dk); border-radius: 3px; }

/* ─── Nav ─── */
nav {
  position: sticky; top: 0; z-index: 100;
  background: rgba(7,8,10,0.88); backdrop-filter: blur(24px);
  border-bottom: 1px solid var(--border);
  padding: 0 48px; height: 72px;
  display: flex; align-items: center; justify-content: space-between;
}
.nav-brand {
  font-family: 'Cormorant Garamond', serif; font-size: 1.75rem; font-weight: 600;
  color: var(--gold); letter-spacing: 0.04em; text-decoration: none;
  display: flex; align-items: center; gap: 10px;
}
.nav-brand span { color: var(--white); }
.nav-links { display: flex; align-items: center; gap: 32px; }
.nav-links a {
  color: var(--muted); text-decoration: none; font-size: 0.78rem; font-weight: 600;
  letter-spacing: 0.14em; text-transform: uppercase; transition: color 0.3s;
}
.nav-links a:hover, .nav-links a.active { color: var(--gold); }
.nav-badge {
  background: linear-gradient(135deg, var(--gold-dk), var(--gold));
  color: #05030A; font-size: 0.63rem; font-weight: 700;
  padding: 3px 9px; border-radius: 20px; letter-spacing: 0.1em; text-transform: uppercase;
}

/* ─── Hero ─── */
.hero { text-align: center; padding: 90px 20px 50px; }
.hero-tag {
  display: inline-block; border: 1px solid var(--border); color: var(--gold);
  font-size: 0.68rem; font-weight: 700; letter-spacing: 0.28em; text-transform: uppercase;
  padding: 7px 22px; border-radius: 30px; margin-bottom: 32px;
  background: rgba(201,168,76,0.05);
}
.hero h1 {
  font-family: 'Cormorant Garamond', serif; font-size: clamp(3rem, 7vw, 5.8rem);
  font-weight: 300; line-height: 1.08; color: var(--white); margin-bottom: 20px;
}
.hero h1 em { font-style: italic; color: var(--gold); }
.hero p {
  color: var(--muted); font-size: 0.92rem; font-weight: 300; letter-spacing: 0.04em;
  max-width: 480px; margin: 0 auto 56px; line-height: 1.9;
}

/* ─── Tabs ─── */
.tab-bar {
  display: flex; justify-content: center;
  background: var(--dark3); border: 1px solid var(--border);
  border-radius: 50px; padding: 5px;
  max-width: 360px; margin: 0 auto 52px;
}
.tab-btn {
  flex: 1; padding: 12px 30px; border: none; background: transparent;
  color: var(--muted); font-family: 'Montserrat', sans-serif; font-size: 0.78rem;
  font-weight: 600; letter-spacing: 0.12em; text-transform: uppercase;
  cursor: pointer; border-radius: 40px; transition: all 0.3s;
}
.tab-btn.active { background: linear-gradient(135deg, var(--gold-dk), var(--gold)); color: var(--dark); }

/* ─── Card ─── */
.card {
  background: var(--dark2); border: 1px solid var(--border);
  border-radius: 22px; padding: 42px;
  max-width: 840px; margin: 0 auto 30px; position: relative; overflow: hidden;
}
.card::before {
  content: ''; position: absolute; top: 0; left: 0; right: 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--gold), transparent);
}

/* ─── Form ─── */
label {
  display: block; font-size: 0.7rem; font-weight: 600; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--gold); margin-bottom: 10px;
}
textarea, input[type=text], select {
  width: 100%; background: var(--dark3); border: 1px solid var(--border);
  border-radius: 12px; color: var(--white); font-family: 'Montserrat', sans-serif;
  font-size: 0.88rem; padding: 15px 18px; transition: all 0.3s; resize: none; outline: none;
}
textarea:focus, input[type=text]:focus, select:focus {
  border-color: var(--gold); box-shadow: 0 0 0 3px var(--glow);
}
select option { background: var(--dark3); }
.form-row { display: grid; grid-template-columns: repeat(3,1fr); gap: 16px; margin-top: 22px; }
.char-count { text-align: right; font-size: 0.7rem; color: var(--muted); margin-top: 6px; }

/* ─── Upload ─── */
.upload-zone {
  border: 2px dashed var(--border); border-radius: 16px; padding: 42px 20px;
  text-align: center; cursor: pointer; transition: all 0.3s; position: relative;
}
.upload-zone:hover, .upload-zone.dragover { border-color: var(--gold); background: var(--glow); }
.upload-zone input[type=file] { position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; height: 100%; }
.upload-icon { font-size: 2.6rem; margin-bottom: 14px; opacity: 0.5; }
.upload-zone p { color: var(--muted); font-size: 0.84rem; }
.upload-zone strong { color: var(--gold); }
.preview-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(95px,1fr)); gap: 10px; margin-top: 16px; }
.preview-item { position: relative; aspect-ratio: 1; border-radius: 10px; overflow: hidden; border: 1px solid var(--border); }
.preview-item img { width: 100%; height: 100%; object-fit: cover; }
.remove-btn {
  position: absolute; top: 4px; right: 4px; background: rgba(0,0,0,0.75);
  border: none; color: #ff5555; width: 22px; height: 22px; border-radius: 50%;
  cursor: pointer; font-size: 13px; display: flex; align-items: center; justify-content: center;
}

/* ─── Button ─── */
.btn-generate {
  width: 100%; margin-top: 32px; padding: 22px;
  background: linear-gradient(135deg, #7A5C10 0%, #C9A84C 48%, #E8D08A 100%);
  border: none; border-radius: 14px; color: #07040A;
  font-family: 'Montserrat', sans-serif; font-size: 0.92rem; font-weight: 700;
  letter-spacing: 0.22em; text-transform: uppercase;
  cursor: pointer; position: relative; overflow: hidden; transition: all 0.35s;
}
.btn-generate:hover { transform: translateY(-2px); box-shadow: 0 14px 50px rgba(201,168,76,0.45); }
.btn-generate:active { transform: translateY(0); }
.btn-generate:disabled { opacity: 0.45; cursor: not-allowed; transform: none; box-shadow: none; }
.btn-generate span { position: relative; z-index: 1; }

/* ─── Result ─── */
#result-area { max-width: 840px; margin: 0 auto 70px; }
.result-card {
  background: var(--dark2); border: 1px solid rgba(201,168,76,0.45);
  border-radius: 20px; overflow: hidden; animation: fadeUp 0.6s ease;
}
@keyframes fadeUp { from { opacity:0; transform: translateY(30px); } to { opacity:1; transform: translateY(0); } }
.result-img { width: 100%; display: block; max-height: 620px; object-fit: contain; background: var(--dark3); cursor: zoom-in; }
.result-meta {
  padding: 24px 30px; display: flex; align-items: center;
  justify-content: space-between; border-top: 1px solid var(--border); flex-wrap: wrap; gap: 12px;
}
.result-info { font-size: 0.8rem; color: var(--muted); line-height: 1.7; }
.result-info strong { color: var(--gold); }
.btn-download {
  display: inline-flex; align-items: center; gap: 8px; padding: 12px 24px;
  background: var(--dark3); border: 1px solid var(--border); border-radius: 10px;
  color: var(--gold); text-decoration: none; font-size: 0.78rem; font-weight: 600;
  letter-spacing: 0.12em; text-transform: uppercase; transition: all 0.3s;
}
.btn-download:hover { border-color: var(--gold); background: var(--glow); }

/* ─── Loading ─── */
.loading-overlay {
  display: none; position: fixed; inset: 0; z-index: 500;
  background: rgba(7,8,10,0.88); backdrop-filter: blur(12px);
  align-items: center; justify-content: center; flex-direction: column; gap: 28px;
}
.loading-overlay.show { display: flex; }
.loader-ring {
  width: 90px; height: 90px; position: relative;
}
.loader-ring::before, .loader-ring::after {
  content: ''; position: absolute; border-radius: 50%;
}
.loader-ring::before {
  inset: 0; border: 2px solid var(--border); 
}
.loader-ring::after {
  inset: 0; border: 2px solid transparent; border-top-color: var(--gold);
  animation: spin 1.1s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.loading-text { font-family: 'Cormorant Garamond', serif; font-size: 1.6rem; color: var(--gold); font-style: italic; }
.loading-sub { color: var(--muted); font-size: 0.78rem; letter-spacing: 0.12em; text-transform: uppercase; }

/* ─── Gallery ─── */
.section-title { font-family: 'Cormorant Garamond', serif; font-size: 2.6rem; font-weight: 300; text-align: center; margin-bottom: 44px; }
.section-title em { color: var(--gold); font-style: italic; }
.gallery-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px,1fr)); gap: 20px; max-width: 1200px; margin: 0 auto; padding: 0 20px 80px; }
.gallery-item { border-radius: 16px; overflow: hidden; border: 1px solid var(--border); background: var(--dark2); transition: transform 0.3s, border-color 0.3s, box-shadow 0.3s; cursor: pointer; }
.gallery-item:hover { transform: translateY(-5px); border-color: rgba(201,168,76,0.5); box-shadow: 0 20px 60px rgba(0,0,0,0.4); }
.gallery-item img { width: 100%; aspect-ratio: 1; object-fit: cover; display: block; }
.gallery-item-meta { padding: 14px 16px; }
.gallery-prompt { font-size: 0.78rem; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gallery-date { font-size: 0.68rem; color: var(--gold-dk); margin-top: 5px; }

/* ─── Toast ─── */
.toast {
  position: fixed; bottom: 30px; right: 30px;
  background: var(--dark3); border: 1px solid var(--gold); border-radius: 12px;
  padding: 16px 24px; color: var(--white); font-size: 0.85rem;
  z-index: 1000; animation: slideIn 0.4s ease; max-width: 340px;
}
.toast.error { border-color: #f44; color: #f88; }
@keyframes slideIn { from { transform: translateX(100px); opacity: 0; } to { transform: translateX(0); opacity: 1; } }

/* ─── Forbidden ─── */
.forbidden-page { min-height: 100vh; display: flex; align-items: center; justify-content: center; flex-direction: column; text-align: center; padding: 40px; }
.forbidden-icon { font-size: 5rem; margin-bottom: 30px; opacity: 0.35; }
.forbidden-page h1 { font-family: 'Cormorant Garamond', serif; font-size: 4rem; color: var(--gold); font-weight: 300; margin-bottom: 20px; }
.forbidden-page p { color: var(--muted); font-size: 1rem; max-width: 420px; line-height: 1.9; }

/* ─── Lightbox ─── */
.lightbox { display: none; position: fixed; inset: 0; z-index: 999; background: rgba(0,0,0,0.93); align-items: center; justify-content: center; }
.lightbox.show { display: flex; }
.lightbox img { max-width: 92vw; max-height: 92vh; border-radius: 10px; }
.lb-close { position: fixed; top: 20px; right: 24px; color: var(--gold); font-size: 2rem; cursor: pointer; background: none; border: none; line-height: 1; }

/* ─── Admin ─── */
.admin-nav {
  background: var(--dark2); border-bottom: 1px solid var(--border);
  padding: 0 30px; height: 58px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
}
.admin-nav a { color: var(--muted); text-decoration: none; font-size: 0.75rem; font-weight: 600; letter-spacing: 0.1em; text-transform: uppercase; padding: 8px 14px; border-radius: 8px; transition: all 0.2s; }
.admin-nav a:hover, .admin-nav a.active { background: var(--glow); color: var(--gold); }
.admin-container { max-width: 1380px; margin: 0 auto; padding: 30px 20px; }
.admin-title { font-family: 'Cormorant Garamond', serif; font-size: 2rem; color: var(--gold); margin-bottom: 22px; font-weight: 400; }
.stats-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px,1fr)); gap: 14px; margin-bottom: 32px; }
.stat-card { background: var(--dark2); border: 1px solid var(--border); border-radius: 14px; padding: 22px; text-align: center; }
.stat-value { font-family: 'Cormorant Garamond', serif; font-size: 2.6rem; color: var(--gold); font-weight: 300; }
.stat-label { font-size: 0.68rem; color: var(--muted); letter-spacing: 0.15em; text-transform: uppercase; margin-top: 5px; }
.data-table { width: 100%; border-collapse: collapse; background: var(--dark2); border: 1px solid var(--border); border-radius: 14px; overflow: hidden; margin-bottom: 30px; }
.data-table th { background: var(--dark3); padding: 13px 15px; font-size: 0.68rem; font-weight: 600; letter-spacing: 0.16em; text-transform: uppercase; color: var(--gold); text-align: left; }
.data-table td { padding: 11px 15px; font-size: 0.82rem; color: var(--white); border-top: 1px solid rgba(201,168,76,0.06); vertical-align: middle; word-break: break-all; }
.data-table tr:hover td { background: var(--glow); }
.badge { display: inline-block; padding: 3px 10px; border-radius: 20px; font-size: 0.67rem; font-weight: 700; letter-spacing: 0.08em; }
.badge-active { background: rgba(80,220,80,0.12); color: #6fc; border: 1px solid rgba(80,220,80,0.25); }
.badge-banned { background: rgba(255,60,60,0.12); color: #f88; border: 1px solid rgba(255,60,60,0.25); }
.badge-t2i { background: rgba(201,168,76,0.12); color: var(--gold); border: 1px solid var(--border); }
.badge-i2i { background: rgba(100,140,255,0.12); color: #aaf; border: 1px solid rgba(100,140,255,0.25); }
.admin-img-thumb { width: 58px; height: 58px; object-fit: cover; border-radius: 8px; border: 1px solid var(--border); cursor: pointer; }
.btn-admin {
  display: inline-flex; align-items: center; gap: 7px; padding: 10px 20px;
  border: 1px solid var(--gold); border-radius: 9px; background: transparent;
  color: var(--gold); font-family: 'Montserrat', sans-serif; font-size: 0.77rem;
  font-weight: 600; letter-spacing: 0.1em; text-transform: uppercase;
  cursor: pointer; transition: all 0.3s; text-decoration: none;
}
.btn-admin:hover { background: var(--glow); }
.btn-admin.danger { border-color: #f44; color: #f44; }
.btn-admin.danger:hover { background: rgba(255,60,60,0.1); }
.proxy-textarea { width: 100%; background: var(--dark3); border: 1px solid var(--border); border-radius: 12px; color: var(--white); font-family: 'Courier New', monospace; font-size: 0.82rem; padding: 14px; height: 200px; resize: vertical; outline: none; }
.proxy-textarea:focus { border-color: var(--gold); }
.warn-box { background: rgba(201,168,76,0.06); border: 1px solid var(--border); border-radius: 12px; padding: 18px; margin-bottom: 18px; color: var(--muted); font-size: 0.84rem; line-height: 1.7; }
.admin-login-wrap { min-height: 100vh; display: flex; align-items: center; justify-content: center; }
.admin-login-card { background: var(--dark2); border: 1px solid var(--border); border-radius: 20px; padding: 48px 40px; width: 380px; text-align: center; position: relative; }
.admin-login-card::before { content: ''; position: absolute; top: 0; left: 0; right: 0; height: 1px; background: linear-gradient(90deg, transparent, var(--gold), transparent); }
.admin-login-card h2 { font-family: 'Cormorant Garamond', serif; font-size: 2rem; color: var(--gold); margin-bottom: 6px; }
.admin-login-card > p { color: var(--muted); font-size: 0.78rem; margin-bottom: 28px; }
.form-group { text-align: left; margin-bottom: 18px; }
.form-group input { background: var(--dark3); border: 1px solid var(--border); border-radius: 10px; color: var(--white); font-family: 'Montserrat', sans-serif; font-size: 0.88rem; padding: 14px 16px; width: 100%; outline: none; transition: border-color 0.3s; }
.form-group input:focus { border-color: var(--gold); }
.btn-login { width: 100%; padding: 15px; background: linear-gradient(135deg, var(--gold-dk), var(--gold)); border: none; border-radius: 10px; color: var(--dark); font-family: 'Montserrat', sans-serif; font-weight: 700; font-size: 0.88rem; letter-spacing: 0.16em; text-transform: uppercase; cursor: pointer; transition: opacity 0.3s; }
.btn-login:hover { opacity: 0.88; }
.error-msg { background: rgba(255,60,60,0.1); border: 1px solid rgba(255,60,60,0.3); border-radius: 8px; padding: 12px; color: #f88; font-size: 0.82rem; margin-bottom: 18px; }
.pagination { display: flex; gap: 8px; justify-content: center; margin: 18px 0; }
.pagination a, .pagination span { padding: 8px 14px; border-radius: 8px; font-size: 0.78rem; text-decoration: none; border: 1px solid var(--border); color: var(--muted); }
.pagination a:hover { border-color: var(--gold); color: var(--gold); }
.pagination .current { background: var(--glow); color: var(--gold); border-color: var(--gold); }
@media (max-width: 640px) { nav { padding: 0 16px; } .card { padding: 24px 16px; } .form-row { grid-template-columns: 1fr 1fr; } .hero h1 { font-size: 2.6rem; } }
"""


# ══════ Templates ══════

FORBIDDEN_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>محظور</title>
<style>{{ style }}</style></head><body>
<div class="forbidden-page">
<div class="forbidden-icon">⛔</div>
<h1>{{ title }}</h1>
<p>{{ message }}</p>
</div></body></html>"""

MAIN_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Nano Banana Pro v1 — مولّد الصور بالذكاء الاصطناعي</title>
<style>{{ style }}</style>
</head><body>
<nav>
  <a href="/" class="nav-brand">🍌 <span>Nano Banana</span> Pro</a>
  <div class="nav-links">
    <a href="/" class="active">الاستوديو</a>
    <a href="/library">مكتبتي</a>
    <span class="nav-badge">v1</span>
  </div>
</nav>
<div class="hero">
  <div class="hero-tag">✦ &nbsp; Nano Banana Pro v1 &nbsp; ✦</div>
  <h1>الذكاء الاصطناعي<br><em>في خدمة إبداعك</em></h1>
  <p>أنشئ صوراً استثنائية بأعلى دقة من نص أو صور مرجعية تصل إلى ٨ صور مرجعية وموضوع يصل إلى ٢٠٠٠٠ حرف</p>
</div>
<div class="tab-bar">
  <button class="tab-btn active" onclick="switchTab('t2i',this)">من نص</button>
  <button class="tab-btn" onclick="switchTab('i2i',this)">من صور</button>
</div>
<!-- T2I -->
<div id="tab-t2i">
  <div class="card">
    <label>وصف الصورة</label>
    <textarea id="t2i-prompt" rows="6" maxlength="20000" placeholder="صِف ما تريد رؤيته بأدق التفاصيل — كل كلمة تُضيف جمالاً..."></textarea>
    <div class="char-count"><span id="t2i-count">0</span> / 20,000 حرف</div>
    <div class="form-row">
      <div><label>الدقة</label>
        <select id="t2i-res"><option value="2K">2K — متوازنة</option><option value="1K">1K — سريعة</option><option value="4K">4K — فائقة</option></select></div>
      <div><label>نسبة الأبعاد</label>
        <select id="t2i-ar"><option value="Auto">Auto</option><option value="1:1">1:1 مربع</option><option value="16:9">16:9 أفقي</option><option value="9:16">9:16 عمودي</option><option value="4:3">4:3</option><option value="3:4">3:4</option><option value="3:2">3:2</option><option value="2:3">2:3</option></select></div>
      <div><label>الصيغة</label>
        <select id="t2i-fmt"><option value="png">PNG</option><option value="jpg">JPG</option><option value="webp">WebP</option></select></div>
    </div>
    <button class="btn-generate" onclick="generateT2I()"><span>✦ &nbsp; إنشاء الصورة الآن &nbsp; ✦</span></button>
  </div>
</div>
<!-- I2I -->
<div id="tab-i2i" style="display:none">
  <div class="card">
    <label>الصور المرجعية (حتى ٨ صور)</label>
    <div class="upload-zone" id="drop-zone">
      <input type="file" id="file-input" accept="image/*" multiple onchange="handleFiles(this.files)">
      <div class="upload-icon">🖼</div>
      <p>اسحب الصور هنا أو <strong>انقر للاختيار</strong></p>
      <p style="margin-top:7px;font-size:0.74rem">JPG · PNG · WebP · GIF — حتى 20MB لكل صورة</p>
    </div>
    <div class="preview-grid" id="preview-grid"></div>
    <div style="margin-top:26px">
      <label>وصف التعديل المطلوب</label>
      <textarea id="i2i-prompt" rows="5" maxlength="20000" placeholder="صِف التعديل أو التحويل الذي تريده..."></textarea>
      <div class="char-count"><span id="i2i-count">0</span> / 20,000 حرف</div>
    </div>
    <div class="form-row">
      <div><label>الدقة</label>
        <select id="i2i-res"><option value="2K">2K</option><option value="1K">1K</option><option value="4K">4K</option></select></div>
      <div><label>نسبة الأبعاد</label>
        <select id="i2i-ar"><option value="Auto">Auto</option><option value="1:1">1:1</option><option value="16:9">16:9</option><option value="9:16">9:16</option><option value="4:3">4:3</option><option value="3:4">3:4</option></select></div>
      <div><label>الصيغة</label>
        <select id="i2i-fmt"><option value="png">PNG</option><option value="jpg">JPG</option><option value="webp">WebP</option></select></div>
    </div>
    <button class="btn-generate" onclick="generateI2I()"><span>✦ &nbsp; إنشاء الصورة الآن &nbsp; ✦</span></button>
  </div>
</div>
<div id="result-area"></div>
<!-- Loader -->
<div class="loading-overlay" id="loader">
  <div class="loader-ring"></div>
  <div class="loading-text">جاري الإبداع...</div>
  <div class="loading-sub">قد تستغرق العملية من ثوانٍ إلى دقيقتين</div>
</div>
<!-- Lightbox -->
<div class="lightbox" id="lb" onclick="closeLb()">
  <button class="lb-close" onclick="closeLb()">✕</button>
  <img id="lb-img" src="" alt="">
</div>
<script>
let files=[];
function switchTab(t,btn){
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('tab-t2i').style.display=t==='t2i'?'block':'none';
  document.getElementById('tab-i2i').style.display=t==='i2i'?'block':'none';
}
document.getElementById('t2i-prompt').addEventListener('input',function(){document.getElementById('t2i-count').textContent=this.value.length;});
document.getElementById('i2i-prompt').addEventListener('input',function(){document.getElementById('i2i-count').textContent=this.value.length;});
function handleFiles(fl){
  for(let i=0;i<fl.length&&files.length<8;i++){
    if(!fl[i].type.startsWith('image/'))continue;
    files.push(fl[i]);
  }
  renderPreviews();
}
function renderPreviews(){
  const g=document.getElementById('preview-grid');g.innerHTML='';
  files.forEach((f,idx)=>{
    const r=new FileReader();
    r.onload=e=>{
      const d=document.createElement('div');d.className='preview-item';
      d.innerHTML=`<img src="${e.target.result}"><button class="remove-btn" onclick="rmFile(${idx})">✕</button>`;
      g.appendChild(d);
    };r.readAsDataURL(f);
  });
}
function rmFile(i){files.splice(i,1);renderPreviews();}
const dz=document.getElementById('drop-zone');
dz.addEventListener('dragover',e=>{e.preventDefault();dz.classList.add('dragover');});
dz.addEventListener('dragleave',()=>dz.classList.remove('dragover'));
dz.addEventListener('drop',e=>{e.preventDefault();dz.classList.remove('dragover');handleFiles(e.dataTransfer.files);});
async function generateT2I(){
  const prompt=document.getElementById('t2i-prompt').value.trim();
  if(!prompt){toast('اكتب وصف الصورة أولاً','error');return;}
  loader(true);
  try{
    const r=await fetch('/generate',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({mode:'text-to-image',prompt,
        resolution:document.getElementById('t2i-res').value,
        aspect_ratio:document.getElementById('t2i-ar').value,
        format:document.getElementById('t2i-fmt').value})});
    const d=await r.json();loader(false);
    if(d.success)showResult(d);else toast(d.error||'حدث خطأ','error');
  }catch(e){loader(false);toast('خطأ في الاتصال','error');}
}
async function generateI2I(){
  const prompt=document.getElementById('i2i-prompt').value.trim();
  if(!prompt){toast('اكتب وصف التعديل','error');return;}
  if(!files.length){toast('أرفق صورة واحدة على الأقل','error');return;}
  const fd=new FormData();
  fd.append('mode','image-to-image');fd.append('prompt',prompt);
  fd.append('resolution',document.getElementById('i2i-res').value);
  fd.append('aspect_ratio',document.getElementById('i2i-ar').value);
  fd.append('format',document.getElementById('i2i-fmt').value);
  files.forEach(f=>fd.append('images',f));
  loader(true);
  try{
    const r=await fetch('/generate',{method:'POST',body:fd});
    const d=await r.json();loader(false);
    if(d.success)showResult(d);else toast(d.error||'حدث خطأ','error');
  }catch(e){loader(false);toast('خطأ في الاتصال','error');}
}
function showResult(d){
  const area=document.getElementById('result-area');
  const src='/img/'+d.token;
  area.innerHTML=`<div class="result-card">
    <img class="result-img" src="${src}" alt="الصورة" onclick="openLb('${src}')">
    <div class="result-meta">
      <div class="result-info">
        الدقة: <strong>${d.settings.resolution}</strong> &nbsp;·&nbsp;
        الأبعاد: <strong>${d.settings.aspect_ratio}</strong>
        ${d.mode==='image-to-image'?`<br>صور مرجعية: <strong>${d.images_used}</strong>`:''}
      </div>
      <a href="/img/${d.token}?dl=1" class="btn-download">⬇ &nbsp;تحميل</a>
    </div>
  </div>`;
  area.scrollIntoView({behavior:'smooth',block:'nearest'});
}
function loader(s){document.getElementById('loader').classList.toggle('show',s);}
function toast(msg,type){
  const t=document.createElement('div');t.className='toast'+(type==='error'?' error':'');
  t.textContent=msg;document.body.appendChild(t);setTimeout(()=>t.remove(),4200);
}
function openLb(src){document.getElementById('lb-img').src=src;document.getElementById('lb').classList.add('show');}
function closeLb(){document.getElementById('lb').classList.remove('show');}
</script></body></html>"""

LIBRARY_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>مكتبتي — Nano Banana Pro</title>
<style>{{ style }}</style>
</head><body>
<nav>
  <a href="/" class="nav-brand">🍌 <span>Nano Banana</span> Pro</a>
  <div class="nav-links"><a href="/">الاستوديو</a><a href="/library" class="active">مكتبتي</a></div>
</nav>
<div style="padding:60px 20px 20px;text-align:center;">
  <h2 class="section-title">صوري <em>الخاصة</em></h2>
  {% if not images %}<p style="color:var(--muted)">لم تُنشئ أي صور بعد. <a href="/" style="color:var(--gold)">ابدأ الآن ✦</a></p>{% endif %}
</div>
{% if images %}
<div class="gallery-grid">
  {% for img in images %}
  <div class="gallery-item" onclick="openLb('/img/{{ img.token }}')">
    <img src="/img/{{ img.token }}" alt="{{ img.prompt[:40] }}" loading="lazy">
    <div class="gallery-item-meta">
      <div class="gallery-prompt">{{ img.prompt[:65] }}{% if img.prompt|length > 65 %}...{% endif %}</div>
      <div class="gallery-date">{{ img.mode }} &nbsp;·&nbsp; {{ img.created_str }}</div>
    </div>
  </div>
  {% endfor %}
</div>
{% endif %}
<div class="lightbox" id="lb" onclick="closeLb()">
  <button class="lb-close" onclick="closeLb()">✕</button>
  <img id="lb-img" src="" alt="">
</div>
<script>
function openLb(s){document.getElementById('lb-img').src=s;document.getElementById('lb').classList.add('show');}
function closeLb(){document.getElementById('lb').classList.remove('show');}
</script></body></html>"""

ADMIN_LOGIN_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><title>لوحة التحكم — دخول</title>
<style>{{ style }}</style></head><body>
<div class="admin-login-wrap"><div class="admin-login-card">
  <h2>🍌 لوحة التحكم</h2><p>Nano Banana Pro v1 — المسؤول فقط</p>
  {% if error %}<div class="error-msg">{{ error }}</div>{% endif %}
  <form method="POST">
    <div class="form-group"><label>اسم المستخدم</label><input type="text" name="username" required></div>
    <div class="form-group"><label>كلمة المرور</label><input type="password" name="password" required></div>
    <button type="submit" class="btn-login">دخول</button>
  </form>
</div></div></body></html>"""

ADMIN_HOME_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><title>لوحة التحكم</title>
<style>{{ style }}</style></head><body>
<div class="admin-nav">
  <a href="/admin" class="active">الرئيسية</a>
  <a href="/admin/users">الحسابات</a>
  <a href="/admin/images">الصور</a>
  <a href="/admin/proxies">البروكسيات</a>
  <a href="/admin/logout" style="margin-right:auto;color:#f44">خروج</a>
</div>
<div class="admin-container">
  <div class="admin-title">📊 لوحة المراقبة</div>
  <div class="stats-grid">
    <div class="stat-card"><div class="stat-value">{{ stats.users }}</div><div class="stat-label">مستخدمين</div></div>
    <div class="stat-card"><div class="stat-value">{{ stats.images }}</div><div class="stat-label">صور منشأة</div></div>
    <div class="stat-card"><div class="stat-value">{{ stats.proxies }}</div><div class="stat-label">بروكسي جاهز</div></div>
    <div class="stat-card"><div class="stat-value">{{ stats.banned }}</div><div class="stat-label">محظورون</div></div>
    <div class="stat-card"><div class="stat-value">{{ stats.today }}</div><div class="stat-label">صور اليوم</div></div>
  </div>
  <div class="admin-title" style="font-size:1.4rem">آخر الصور المنشأة</div>
  <table class="data-table"><thead><tr>
    <th>الصورة</th><th>IP</th><th>الوضع</th><th>الموضوع</th><th>التاريخ</th>
  </tr></thead><tbody>
  {% for img in recent %}
  <tr>
    <td><img class="admin-img-thumb" src="/img/{{ img.token }}" onclick="openLb('/img/{{ img.token }}')"></td>
    <td><code>{{ img.user_ip }}</code></td>
    <td><span class="badge badge-{{ 't2i' if img.mode=='text-to-image' else 'i2i' }}">{{ img.mode }}</span></td>
    <td style="max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ img.prompt[:80] }}</td>
    <td style="white-space:nowrap">{{ img.created_str }}</td>
  </tr>
  {% endfor %}
  </tbody></table>
</div>
<div class="lightbox" id="lb" onclick="closeLb()">
  <button class="lb-close" onclick="closeLb()">✕</button><img id="lb-img" src="" alt="">
</div>
<script>
function openLb(s){document.getElementById('lb-img').src=s;document.getElementById('lb').classList.add('show');}
function closeLb(){document.getElementById('lb').classList.remove('show');}
</script></body></html>"""

ADMIN_USERS_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><title>الحسابات</title>
<style>{{ style }}</style></head><body>
<div class="admin-nav">
  <a href="/admin">الرئيسية</a><a href="/admin/users" class="active">الحسابات</a>
  <a href="/admin/images">الصور</a><a href="/admin/proxies">البروكسيات</a>
  <a href="/admin/logout" style="margin-right:auto;color:#f44">خروج</a>
</div>
<div class="admin-container">
  <div class="admin-title">👥 جميع الحسابات</div>
  <table class="data-table"><thead><tr>
    <th>IP</th><th>الدولة</th><th>الحالة</th>
    <th>الصور</th><th>متوسط الوقت (دق)</th><th>تاريخ التسجيل</th><th>إجراءات</th>
  </tr></thead><tbody>
  {% for u in users %}
  <tr>
    <td><code>{{ u.ip }}</code></td>
    <td>{{ u.country }}</td>
    <td>{% if u.is_banned and u.ban_until > now %}
      <span class="badge badge-banned">محظور: {{ u.ban_str }}</span>
      {% else %}<span class="badge badge-active">نشط</span>{% endif %}</td>
    <td>{{ u.img_count }}</td>
    <td>{{ u.avg_interval }}</td>
    <td>{{ u.created_str }}</td>
    <td>
      {% if u.is_banned %}<a href="/admin/unban/{{ u.ip }}" class="btn-admin" style="font-size:0.7rem;padding:6px 10px">رفع حظر</a>
      {% else %}<a href="/admin/ban/{{ u.ip }}" class="btn-admin danger" style="font-size:0.7rem;padding:6px 10px">حظر</a>{% endif %}
      <a href="/admin/images?ip={{ u.ip }}" class="btn-admin" style="font-size:0.7rem;padding:6px 10px;margin-right:4px">صوره</a>
    </td>
  </tr>
  {% endfor %}
  </tbody></table>
</div></body></html>"""

ADMIN_IMAGES_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><title>الصور</title>
<style>{{ style }}</style></head><body>
<div class="admin-nav">
  <a href="/admin">الرئيسية</a><a href="/admin/users">الحسابات</a>
  <a href="/admin/images" class="active">الصور</a><a href="/admin/proxies">البروكسيات</a>
  <a href="/admin/logout" style="margin-right:auto;color:#f44">خروج</a>
</div>
<div class="admin-container">
  <div class="admin-title">🖼 {% if filter_ip %}صور {{ filter_ip }}{% else %}جميع الصور{% endif %}</div>
  {% if filter_ip %}<a href="/admin/images" class="btn-admin" style="margin-bottom:18px;display:inline-flex">← كل الصور</a>{% endif %}
  <table class="data-table"><thead><tr>
    <th>الصورة</th><th>IP</th><th>الوضع</th><th>الموضوع</th><th>الإعدادات</th><th>التاريخ</th>
  </tr></thead><tbody>
  {% for img in images %}
  <tr>
    <td><img class="admin-img-thumb" src="/img/{{ img.token }}" onclick="openLb('/img/{{ img.token }}')"></td>
    <td><code>{{ img.user_ip }}</code></td>
    <td><span class="badge badge-{{ 't2i' if img.mode=='text-to-image' else 'i2i' }}">{{ img.mode }}</span></td>
    <td style="max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ img.prompt }}</td>
    <td style="font-size:0.73rem;color:var(--muted)">{{ img.settings }}</td>
    <td style="white-space:nowrap">{{ img.created_str }}</td>
  </tr>
  {% endfor %}
  </tbody></table>
  <div class="pagination">
    {% if page > 1 %}<a href="?page={{ page-1 }}{% if filter_ip %}&ip={{ filter_ip }}{% endif %}">السابق</a>{% endif %}
    <span class="current">{{ page }}</span>
    {% if has_next %}<a href="?page={{ page+1 }}{% if filter_ip %}&ip={{ filter_ip }}{% endif %}">التالي</a>{% endif %}
  </div>
</div>
<div class="lightbox" id="lb" onclick="closeLb()">
  <button class="lb-close" onclick="closeLb()">✕</button><img id="lb-img" src="" alt="">
</div>
<script>
function openLb(s){document.getElementById('lb-img').src=s;document.getElementById('lb').classList.add('show');}
function closeLb(){document.getElementById('lb').classList.remove('show');}
</script></body></html>"""

ADMIN_PROXIES_T = """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head>
<meta charset="UTF-8"><title>البروكسيات</title>
<style>{{ style }}</style></head><body>
<div class="admin-nav">
  <a href="/admin">الرئيسية</a><a href="/admin/users">الحسابات</a>
  <a href="/admin/images">الصور</a><a href="/admin/proxies" class="active">البروكسيات</a>
  <a href="/admin/logout" style="margin-right:auto;color:#f44">خروج</a>
</div>
<div class="admin-container">
  <div class="admin-title">🔌 إدارة البروكسيات</div>
  {% if message %}<div class="warn-box" style="border-color:var(--gold)">{{ message }}</div>{% endif %}
  <div class="card" style="margin:0 0 28px">
    <div class="warn-box">
      <strong style="color:var(--gold)">إضافة بروكسيات</strong><br>
      سطر لكل بروكسي — الصيغ المقبولة:<br>
      <code style="color:var(--gold-lt)">user:pass@host:port</code> &nbsp;·&nbsp; <code style="color:var(--gold-lt)">host:port:user:pass</code><br>
      يمكنك إضافة آلاف البروكسيات دفعة واحدة. كل طلب يختار بروكسي عشوائياً ويُحذف تلقائياً بعد الاستخدام.
    </div>
    <form method="POST" action="/admin/proxies/add">
      <label>البروكسيات (سطر لكل بروكسي)</label>
      <textarea class="proxy-textarea" name="proxies" placeholder="user:pass@1.2.3.4:8080&#10;user:pass@5.6.7.8:3128&#10;host:port:user:pass&#10;..."></textarea>
      <div style="margin-top:14px;display:flex;gap:12px;align-items:center;flex-wrap:wrap">
        <button type="submit" class="btn-admin">+ إضافة</button>
        <span style="color:var(--muted);font-size:0.83rem">البروكسيات الحالية: <strong style="color:var(--gold)">{{ proxy_count }}</strong></span>
      </div>
    </form>
  </div>
  <div style="display:flex;gap:12px;align-items:center;margin-bottom:18px">
    <div class="admin-title" style="font-size:1.3rem;margin:0">القائمة ({{ proxy_count }})</div>
    <form method="POST" action="/admin/proxies/clear" onsubmit="return confirm('حذف جميع البروكسيات؟')">
      <button type="submit" class="btn-admin danger">🗑 حذف الكل</button>
    </form>
  </div>
  <table class="data-table"><thead><tr>
    <th>#</th><th>البروكسي</th><th>الحالة</th><th>تاريخ الإضافة</th><th>حذف</th>
  </tr></thead><tbody>
  {% for p in proxies %}
  <tr>
    <td>{{ p.id }}</td>
    <td><code style="font-size:0.78rem">{{ p.proxy_str[:55] }}{% if p.proxy_str|length > 55 %}...{% endif %}</code></td>
    <td>{% if p.in_use %}
      <span class="badge" style="background:rgba(255,200,0,.12);color:#fd0;border-color:rgba(255,200,0,.25)">قيد الاستخدام</span>
      {% else %}<span class="badge badge-active">جاهز</span>{% endif %}</td>
    <td style="font-size:0.76rem;color:var(--muted)">{{ p.added_str }}</td>
    <td><form method="POST" action="/admin/proxies/delete/{{ p.id }}" style="display:inline">
      <button type="submit" class="btn-admin danger" style="padding:5px 10px;font-size:0.7rem">حذف</button>
    </form></td>
  </tr>
  {% endfor %}
  </tbody></table>
</div></body></html>"""


# ══════ Routes ══════

@app.route("/", methods=["GET"])
def index():
    user, err = check_access()
    if err: return err
    return render_template_string(MAIN_T, style=STYLE)

@app.route("/library", methods=["GET"])
def library():
    user, err = check_access()
    if err: return err
    ip = get_real_ip()
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM images WHERE user_ip=? ORDER BY created_at DESC LIMIT 200", (ip,)
        ).fetchall()
    images = [{"token":r["token"],"prompt":r["prompt"],"mode":r["mode"],"created_str":fmt_time(r["created_at"])} for r in rows]
    return render_template_string(LIBRARY_T, style=STYLE, images=images)

@app.route("/generate", methods=["POST"])
def generate_route():
    user, err = check_access()
    if err: return jsonify({"success":False,"error":"وصول مرفوض"}), 403

    ip = get_real_ip()
    if check_spam(ip):
        return jsonify({"success":False,"error":"⛔ تم حظرك مؤقتاً لمدة 24 ساعة بسبب الإفراط في الاستخدام"}), 429

    proxy_id, proxy_str = get_random_proxy()
    if proxy_id is None:
        return jsonify({"success":False,"error":"لا توجد بروكسيات متاحة. يرجى المحاولة لاحقاً"}), 503

    try:
        is_multi = request.content_type and "multipart" in request.content_type
        if is_multi:
            mode    = request.form.get("mode","image-to-image")
            prompt  = request.form.get("prompt","").strip()
            res     = request.form.get("resolution","2K").upper()
            ar      = request.form.get("aspect_ratio","Auto")
            fmt     = request.form.get("format","png").lower()
        else:
            data    = request.get_json(silent=True) or {}
            mode    = data.get("mode","text-to-image")
            prompt  = data.get("prompt","").strip()
            res     = data.get("resolution","2K").upper()
            ar      = data.get("aspect_ratio","Auto")
            fmt     = data.get("format","png").lower()

        if not prompt:
            release_proxy(proxy_id, delete=False)
            return jsonify({"success":False,"error":"الوصف مطلوب"}), 400
        if res not in VALID_RESOLUTIONS: res = "2K"
        if ar not in VALID_ASPECT_RATIOS: ar = "Auto"
        if fmt not in VALID_FORMATS: fmt = "png"

        image_files = []
        ALLOWED = {"image/jpeg","image/jpg","image/png","image/webp","image/gif"}
        if mode == "image-to-image" and is_multi:
            for f in request.files.getlist("images")[:8]:
                if f and f.filename:
                    ct = (f.content_type or "image/jpeg").split(";")[0].strip()
                    if ct in ALLOWED:
                        b = f.read()
                        if len(b) <= 20*1024*1024:
                            image_files.append((b, ct))

        result = core_generate(
            prompt=prompt,
            proxy_str=proxy_str,
            resolution=res,
            aspect_ratio=ar,
            output_format=fmt,
            reference_image_files=image_files if image_files else None,
        )
        release_proxy(proxy_id, delete=True)
        log_generation(ip)
        token = save_image(ip, result["image_url"], prompt, result["mode"], result.get("settings",{}))
        return jsonify({"success":True,"token":token,"mode":result["mode"],
                        "images_used":result.get("images_used",0),"settings":result.get("settings",{})})
    except Exception as e:
        release_proxy(proxy_id, delete=False)
        s = str(e)
        if "402" in s or "رصيد" in s: return jsonify({"success":False,"error":"⚠️ رصيد البروكسي غير كافٍ"}), 402
        if "401" in s: return jsonify({"success":False,"error":"⚠️ انتهت الجلسة، أعد المحاولة"}), 401
        if "429" in s: return jsonify({"success":False,"error":"⚠️ تجاوز حد الطلبات"}), 429
        return jsonify({"success":False,"error":f"خطأ: {s[:180]}"}), 500

@app.route("/img/<token>")
def serve_image(token):
    url = decode_url(token)
    if not url: abort(404)
    try:
        r = requests.get(url, timeout=30, stream=True)
        ct = r.headers.get("Content-Type","image/png")
        hdrs = {"Content-Type": ct}
        if request.args.get("dl") == "1":
            ext = ct.split("/")[-1].split(";")[0] or "png"
            hdrs["Content-Disposition"] = f'attachment; filename="nanobanana.{ext}"'
        return Response(r.content, headers=hdrs)
    except:
        abort(502)

# ══════ Admin ══════

@app.route("/admin/login", methods=["GET","POST"])
def admin_login():
    if get_real_ip() != ADMIN_IP: abort(403)
    error = None
    if request.method == "POST":
        if request.form.get("username") == ADMIN_USER and request.form.get("password") == ADMIN_PASS:
            session["admin_logged"] = True
            return redirect("/admin")
        error = "بيانات الدخول خاطئة"
    return render_template_string(ADMIN_LOGIN_T, style=STYLE, error=error)

@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_logged", None)
    return redirect("/admin/login")

@app.route("/admin")
@admin_required
def admin_home():
    now = time.time()
    today = datetime.now().replace(hour=0,minute=0,second=0).timestamp()
    with get_db() as db:
        stats = {
            "users":   db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "images":  db.execute("SELECT COUNT(*) FROM images").fetchone()[0],
            "proxies": db.execute("SELECT COUNT(*) FROM proxies WHERE in_use=0").fetchone()[0],
            "banned":  db.execute("SELECT COUNT(*) FROM users WHERE is_banned=1 AND ban_until>?", (now,)).fetchone()[0],
            "today":   db.execute("SELECT COUNT(*) FROM images WHERE created_at>?", (today,)).fetchone()[0],
        }
        rows = db.execute("SELECT * FROM images ORDER BY created_at DESC LIMIT 20").fetchall()
    recent = [dict(r)|{"created_str":fmt_time(r["created_at"])} for r in rows]
    return render_template_string(ADMIN_HOME_T, style=STYLE, stats=stats, recent=recent)

@app.route("/admin/users")
@admin_required
def admin_users():
    now = time.time()
    with get_db() as db:
        rows = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    users = []
    for r in rows:
        ip = r["ip"]
        with get_db() as db:
            cnt = db.execute("SELECT COUNT(*) FROM images WHERE user_ip=?", (ip,)).fetchone()[0]
            ts_rows = db.execute("SELECT created_at FROM generation_log WHERE user_ip=? ORDER BY created_at", (ip,)).fetchall()
        ts = [t["created_at"] for t in ts_rows]
        ivs = [(ts[i]-ts[i-1])/60 for i in range(1,len(ts))]
        avg = f"{sum(ivs)/len(ivs):.1f}" if ivs else "—"
        users.append({"ip":ip,"country":r["country"],"is_banned":r["is_banned"],"ban_until":r["ban_until"],
                      "ban_str":fmt_time(r["ban_until"]),"img_count":cnt,"avg_interval":avg,"created_str":fmt_time(r["created_at"])})
    return render_template_string(ADMIN_USERS_T, style=STYLE, users=users, now=now)

@app.route("/admin/ban/<path:ip>")
@admin_required
def admin_ban(ip):
    with get_db() as db:
        db.execute("UPDATE users SET is_banned=1, ban_until=? WHERE ip=?", (time.time()+86400, ip))
    return redirect("/admin/users")

@app.route("/admin/unban/<path:ip>")
@admin_required
def admin_unban(ip):
    with get_db() as db:
        db.execute("UPDATE users SET is_banned=0, ban_until=0 WHERE ip=?", (ip,))
    return redirect("/admin/users")

@app.route("/admin/images")
@admin_required
def admin_images():
    PAGE = 50
    page = int(request.args.get("page",1))
    fip  = request.args.get("ip","")
    off  = (page-1)*PAGE
    with get_db() as db:
        if fip:
            rows  = db.execute("SELECT * FROM images WHERE user_ip=? ORDER BY created_at DESC LIMIT ? OFFSET ?", (fip,PAGE,off)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM images WHERE user_ip=?", (fip,)).fetchone()[0]
        else:
            rows  = db.execute("SELECT * FROM images ORDER BY created_at DESC LIMIT ? OFFSET ?", (PAGE,off)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM images").fetchone()[0]
    imgs = [dict(r)|{"created_str":fmt_time(r["created_at"])} for r in rows]
    return render_template_string(ADMIN_IMAGES_T, style=STYLE, images=imgs, page=page,
                                   has_next=(off+PAGE<total), filter_ip=fip)

@app.route("/admin/proxies", methods=["GET"])
@admin_required
def admin_proxies():
    msg = request.args.get("msg","")
    with get_db() as db:
        rows  = db.execute("SELECT * FROM proxies ORDER BY added_at DESC LIMIT 500").fetchall()
        count = db.execute("SELECT COUNT(*) FROM proxies").fetchone()[0]
    proxies = [dict(r)|{"added_str":fmt_time(r["added_at"])} for r in rows]
    return render_template_string(ADMIN_PROXIES_T, style=STYLE, proxies=proxies, proxy_count=count, message=msg)

@app.route("/admin/proxies/add", methods=["POST"])
@admin_required
def admin_proxies_add():
    lines = [l.strip() for l in request.form.get("proxies","").splitlines() if l.strip()]
    added = 0
    with get_db() as db:
        for line in lines:
            try:
                parse_proxy_string(line)
                db.execute("INSERT INTO proxies (proxy_str) VALUES (?)", (line,))
                added += 1
            except: pass
    return redirect(f"/admin/proxies?msg=✅ تم إضافة {added} بروكسي من أصل {len(lines)}")

@app.route("/admin/proxies/delete/<int:pid>", methods=["POST"])
@admin_required
def admin_proxy_delete(pid):
    with get_db() as db:
        db.execute("DELETE FROM proxies WHERE id=?", (pid,))
    return redirect("/admin/proxies")

@app.route("/admin/proxies/clear", methods=["POST"])
@admin_required
def admin_proxies_clear():
    with get_db() as db:
        db.execute("DELETE FROM proxies WHERE in_use=0")
    return redirect("/admin/proxies?msg=✅ تم حذف جميع البروكسيات الجاهزة")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port, debug=False)
