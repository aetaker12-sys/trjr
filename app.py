from flask import Flask, Response, render_template, request, jsonify, send_file, send_from_directory, session, g, redirect, url_for, has_request_context
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from markupsafe import escape
from datetime import datetime, date, timedelta
from pathlib import Path
from contextlib import contextmanager
from dotenv import load_dotenv
from html.parser import HTMLParser
import sqlite3, os, csv, io, hmac, shutil, json, hashlib, re, math, secrets, mimetypes, base64, binascii, time, threading
import urllib.request, urllib.parse, urllib.error

try:
    from pypdf import PdfReader
except ImportError:  # The app still starts; the import screen explains the missing parser.
    PdfReader=None
try:
    from openpyxl import load_workbook
except ImportError:
    load_workbook=None

ROOT=Path(__file__).resolve().parent
load_dotenv(ROOT/".env",override=False)
ENVIRONMENT=os.environ.get("TRADEDESK_ENV","development").strip().lower()
DATA_DIR=Path(os.environ.get("TRADEDESK_DATA_DIR",str(ROOT/"data"))).expanduser().resolve()
DB=DATA_DIR/"tradedesk_pro.db"
SHOTS=DATA_DIR/"screenshots"
IMPORTS=DATA_DIR/"imports"
VOICE=DATA_DIR/"voice"
DATA_DIR.mkdir(parents=True,exist_ok=True); SHOTS.mkdir(parents=True,exist_ok=True); IMPORTS.mkdir(parents=True,exist_ok=True); VOICE.mkdir(parents=True,exist_ok=True)
USERS_DB=DATA_DIR/"users.db"
MT5_DROP=Path(os.environ.get("TRADEDESK_MT5_DROP", str(Path(os.environ.get("APPDATA", str(Path.home())))/"MetaQuotes"/"Terminal"/"Common"/"Files"/"TradeDeskPro")))
AUTH_USER=os.environ.get("TRADEDESK_USERNAME","")
AUTH_PASSWORD=os.environ.get("TRADEDESK_PASSWORD","")
API_TOKEN=os.environ.get("TRADEDESK_API_TOKEN","")
AUTH_ENABLED=os.environ.get("TRADEDESK_AUTH_ENABLED","true" if ENVIRONMENT=="production" else "false").lower() in ("1","true","yes","on")
MULTIUSER_ENABLED=os.environ.get("TRADEDESK_MULTIUSER_ENABLED","false").lower() in ("1","true","yes","on")
ALLOW_REGISTRATION=os.environ.get("TRADEDESK_ALLOW_REGISTRATION","false").lower() in ("1","true","yes","on")
REGISTRATION_CODE=os.environ.get("TRADEDESK_REGISTRATION_CODE","")
ADMIN_USERS={item.strip().lower() for item in os.environ.get("TRADEDESK_ADMIN_USERS",AUTH_USER).split(",") if item.strip()}
TWELVE_DATA_API_KEY=os.environ.get("TRADEDESK_TWELVE_DATA_API_KEY","").strip()
ALLOWED_ORIGINS={item.strip().rstrip("/") for item in os.environ.get("TRADEDESK_ALLOWED_ORIGINS","").split(",") if item.strip()}
INITIALIZED_DATABASES=set()
DATABASE_INIT_LOCK=threading.Lock()
MARKET_CACHE={}
MARKET_CACHE_LOCK=threading.Lock()
if bool(AUTH_USER) != bool(AUTH_PASSWORD):
    raise RuntimeError("TRADEDESK_USERNAME and TRADEDESK_PASSWORD must be set together")
if ENVIRONMENT == "production" and AUTH_ENABLED and not (AUTH_USER and AUTH_PASSWORD):
    raise RuntimeError("Production requires TRADEDESK_USERNAME and TRADEDESK_PASSWORD")

app=Flask(__name__)
app.config["MAX_CONTENT_LENGTH"]=int(os.environ.get("TRADEDESK_MAX_UPLOAD_MB","30"))*1024*1024
app.secret_key=os.environ.get("TRADEDESK_SECRET_KEY") or (secrets.token_hex(32) if ENVIRONMENT!="production" else "")
if MULTIUSER_ENABLED and ENVIRONMENT=="production" and not app.secret_key:
    raise RuntimeError("Production multi-user mode requires TRADEDESK_SECRET_KEY")
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",SESSION_COOKIE_SECURE=ENVIRONMENT=="production",
  PERMANENT_SESSION_LIFETIME=timedelta(days=max(1,int(os.environ.get("TRADEDESK_REMEMBER_DAYS","30")))),SESSION_REFRESH_EACH_REQUEST=True)
if os.environ.get("TRADEDESK_TRUST_PROXY","").lower() in ("1","true","yes"):
    app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1,x_host=1)

def _same(left,right):
    return bool(left) and bool(right) and hmac.compare_digest(str(left).encode(),str(right).encode())

def _legacy_authorized():
    if not AUTH_ENABLED or not (AUTH_USER or API_TOKEN):
        return True
    auth=request.authorization
    if AUTH_USER and auth and auth.type.lower()=="basic" and _same(auth.username,AUTH_USER) and _same(auth.password,AUTH_PASSWORD):
        return True
    if API_TOKEN:
        header=request.headers.get("Authorization","")
        bearer=header[7:].strip() if header.lower().startswith("bearer ") else ""
        if _same(bearer,API_TOKEN) or _same(request.headers.get("X-API-Key",""),API_TOKEN):
            return True
    return False

@contextmanager
def identity_conn():
    c=sqlite3.connect(USERS_DB,timeout=30)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def init_identity_store():
    with identity_conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
          password_hash TEXT NOT NULL, api_key TEXT UNIQUE NOT NULL, data_key TEXT UNIQUE NOT NULL,
          created_at TEXT NOT NULL, active INTEGER DEFAULT 1)""")
        user_columns={row[1] for row in c.execute("PRAGMA table_info(users)").fetchall()}
        for name,decl in {
          "display_name":"TEXT DEFAULT ''","email":"TEXT DEFAULT ''","updated_at":"TEXT DEFAULT ''",
          "is_admin":"INTEGER DEFAULT 0","registration_ip":"TEXT DEFAULT ''",
          "registration_user_agent":"TEXT DEFAULT ''","last_login_at":"TEXT DEFAULT ''",
          "last_login_ip":"TEXT DEFAULT ''"
        }.items():
            if name not in user_columns: c.execute(f"ALTER TABLE users ADD COLUMN {name} {decl}")
        if AUTH_USER and AUTH_PASSWORD and not c.execute("SELECT 1 FROM users WHERE username=?",(AUTH_USER,)).fetchone():
            c.execute("INSERT INTO users(username,password_hash,api_key,data_key,created_at) VALUES(?,?,?,?,?)",
              (AUTH_USER,generate_password_hash(AUTH_PASSWORD),API_TOKEN or secrets.token_urlsafe(32),"legacy",datetime.now().isoformat(timespec="seconds")))
        for admin_username in ADMIN_USERS:
            c.execute("UPDATE users SET is_admin=1 WHERE LOWER(username)=?",(admin_username,))

def user_locations(user):
    if not user or user["data_key"]=="legacy":
        return {"db":DB,"screenshots":SHOTS,"imports":IMPORTS,"voice":VOICE}
    root=DATA_DIR/"users"/str(user["data_key"])
    locations={"db":root/"tradedesk_pro.db","screenshots":root/"screenshots","imports":root/"imports","voice":root/"voice"}
    root.mkdir(parents=True,exist_ok=True)
    for key in ("screenshots","imports","voice"): locations[key].mkdir(parents=True,exist_ok=True)
    return locations

def set_request_user(user):
    g.user=dict(user) if user else None
    g.locations=user_locations(user)

def user_from_api_key(value):
    if not value: return None
    with identity_conn() as c:
        rows=c.execute("SELECT * FROM users WHERE active=1").fetchall()
    return next((row for row in rows if _same(value,row["api_key"])),None)

def current_storage(kind):
    if has_request_context() and hasattr(g,"locations"):
        return Path(g.locations[kind])
    return {"db":DB,"screenshots":SHOTS,"imports":IMPORTS,"voice":VOICE}[kind]

@app.before_request
def require_authentication():
    public=request.path in ("/","/about","/healthz","/login","/register") or request.path.startswith(("/static/","/share/"))
    if MULTIUSER_ENABLED:
        header=request.headers.get("Authorization","")
        bearer=header[7:].strip() if header.lower().startswith("bearer ") else ""
        api_user=user_from_api_key(request.headers.get("X-API-Key","") or bearer)
        session_user=None
        if session.get("user_id"):
            with identity_conn() as c: session_user=c.execute("SELECT * FROM users WHERE id=? AND active=1",(session["user_id"],)).fetchone()
        if api_user or session_user:
            set_request_user(api_user or session_user)
        elif AUTH_ENABLED and _legacy_authorized():
            set_request_user(None)
        elif not public:
            if request.path.startswith("/api/"): return jsonify(error="authentication required"),401
            return redirect(url_for("login",next=request.full_path if request.query_string else request.path))
        else:
            set_request_user(None)
    else:
        set_request_user(None)
        if not public and not _legacy_authorized():
            return Response("Authentication required",401,{"WWW-Authenticate":'Basic realm="TradeDesk Pro", charset="UTF-8"'})
    ensure_current_database()
    origin=request.headers.get("Origin")
    if request.method in ("POST","PUT","PATCH","DELETE") and origin:
        fetch_site=request.headers.get("Sec-Fetch-Site","").strip().lower()
        # HTTPS reverse proxies (including PythonAnywhere) may expose the
        # internal request to Flask as HTTP. The browser's Origin host is still
        # authoritative for same-site CSRF validation, so compare hosts first
        # and use the explicit allowlist only for deliberate extra origins.
        # Modern browsers also send Sec-Fetch-Site, which remains reliable
        # when a PWA or hosting proxy rewrites the visible Origin.
        try: origin_host=urllib.parse.urlsplit(origin).netloc.lower()
        except ValueError: origin_host=""
        request_hosts={request.host.lower()}
        if os.environ.get("TRADEDESK_TRUST_PROXY","").lower() in ("1","true","yes"):
            forwarded=request.headers.get("X-Forwarded-Host","").split(",",1)[0].strip().lower()
            if forwarded: request_hosts.add(forwarded)
        trusted_browser_request=fetch_site=="same-origin"
        if not trusted_browser_request and origin_host not in request_hosts and origin.rstrip("/") not in ALLOWED_ORIGINS:
            return jsonify(error="cross-origin request rejected"),403
    return None

@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["Permissions-Policy"]="camera=(self), microphone=(self), geolocation=()"
    if request.path.startswith(("/api/","/screenshots/")):
        response.headers["Cache-Control"]="no-store"
    if request.is_secure:
        response.headers["Strict-Transport-Security"]="max-age=31536000; includeSubDomains"
    return response

@contextmanager
def conn():
    c=sqlite3.connect(current_storage("db"),timeout=30)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=30000")
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
def init():
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS trades(
          id INTEGER PRIMARY KEY AUTOINCREMENT, ticket TEXT UNIQUE, position_id TEXT,
          symbol TEXT NOT NULL, side TEXT, volume REAL DEFAULT 0, open_time TEXT, close_time TEXT,
          entry REAL DEFAULT 0, exit REAL DEFAULT 0, sl REAL DEFAULT 0, tp REAL DEFAULT 0,
          profit REAL DEFAULT 0, commission REAL DEFAULT 0, swap REAL DEFAULT 0,
          setup TEXT, session TEXT, timeframe TEXT, tags TEXT, thesis TEXT, review TEXT,
          emotion_before TEXT, emotion_after TEXT, mistake TEXT, rating INTEGER DEFAULT 0,
          screenshot TEXT, source TEXT DEFAULT 'manual', created_at TEXT);
        CREATE TABLE IF NOT EXISTS daily_reviews(
          day TEXT PRIMARY KEY, mood TEXT, focus INTEGER, discipline INTEGER, notes TEXT);
        CREATE TABLE IF NOT EXISTS goals(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, target REAL, current REAL,
          unit TEXT, due TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS checklist(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS notes(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, body TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS trade_notes(
          id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER NOT NULL,
          category TEXT DEFAULT 'Note', body TEXT NOT NULL, created_at TEXT,
          FOREIGN KEY(trade_id) REFERENCES trades(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS trade_screenshots(
          id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER NOT NULL,
          filename TEXT NOT NULL, caption TEXT DEFAULT '', created_at TEXT,
          FOREIGN KEY(trade_id) REFERENCES trades(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS deleted_screenshots(
          filename TEXT PRIMARY KEY, deleted_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS trade_events(
          id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER NOT NULL,
          event_type TEXT NOT NULL, title TEXT NOT NULL, details TEXT DEFAULT '{}',
          created_at TEXT NOT NULL,
          FOREIGN KEY(trade_id) REFERENCES trades(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS import_batches(
          id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, file_hash TEXT UNIQUE,
          source_type TEXT, status TEXT, imported_count INTEGER DEFAULT 0,
          duplicate_count INTEGER DEFAULT 0, rejected_count INTEGER DEFAULT 0,
          warnings TEXT DEFAULT '[]', created_at TEXT NOT NULL, undone_at TEXT);
        CREATE TABLE IF NOT EXISTS playbooks(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
          description TEXT DEFAULT '', rules TEXT DEFAULT '[]', active INTEGER DEFAULT 1,
          created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS accounts(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
          broker TEXT DEFAULT '', currency TEXT DEFAULT 'USD', initial_balance REAL DEFAULT 0,
          color TEXT DEFAULT '#35d6a3', is_default INTEGER DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS no_trade_days(
          day TEXT PRIMARY KEY, reason TEXT DEFAULT '', lesson TEXT DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS voice_notes(
          id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER, title TEXT DEFAULT '',
          filename TEXT NOT NULL, mime TEXT DEFAULT 'audio/webm', duration REAL DEFAULT 0,
          created_at TEXT NOT NULL,
          FOREIGN KEY(trade_id) REFERENCES trades(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS economic_events(
          id INTEGER PRIMARY KEY AUTOINCREMENT, event_time TEXT NOT NULL, currency TEXT DEFAULT '',
          impact TEXT DEFAULT 'medium', title TEXT NOT NULL, note TEXT DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS prop_challenges(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, account_id INTEGER,
          initial_balance REAL DEFAULT 0, profit_target REAL DEFAULT 0,
          max_daily_loss REAL DEFAULT 0, max_total_drawdown REAL DEFAULT 0,
          start_date TEXT, end_date TEXT, active INTEGER DEFAULT 1, created_at TEXT NOT NULL,
          FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE SET NULL);
        CREATE TABLE IF NOT EXISTS backtest_runs(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, symbol TEXT NOT NULL,
          timeframe TEXT DEFAULT 'M5', initial_balance REAL DEFAULT 10000,
          balance REAL DEFAULT 10000, candles TEXT NOT NULL DEFAULT '[]', status TEXT DEFAULT 'active',
          data_source TEXT DEFAULT 'manual', requested_from TEXT DEFAULT '', requested_to TEXT DEFAULT '',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS backtest_trades(
          id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, side TEXT NOT NULL,
          entry_index INTEGER NOT NULL, exit_index INTEGER, entry REAL NOT NULL, exit REAL,
          volume REAL DEFAULT 1, profit REAL DEFAULT 0, setup TEXT DEFAULT '', created_at TEXT NOT NULL,
          FOREIGN KEY(run_id) REFERENCES backtest_runs(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS coach_links(
          token TEXT PRIMARY KEY, expires_at TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS account_snapshots(
          id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, snapshot_time TEXT NOT NULL,
          balance REAL DEFAULT 0, equity REAL DEFAULT 0, credit REAL DEFAULT 0,
          deposits REAL DEFAULT 0, withdrawals REAL DEFAULT 0, currency TEXT DEFAULT 'USD', source TEXT DEFAULT 'MT5',
          FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS instrument_specs(
          symbol TEXT PRIMARY KEY, asset_class TEXT DEFAULT '', contract_size REAL DEFAULT 1,
          tick_size REAL DEFAULT 0, tick_value REAL DEFAULT 0, base_currency TEXT DEFAULT '',
          quote_currency TEXT DEFAULT 'USD', updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS strategy_versions(
          id INTEGER PRIMARY KEY AUTOINCREMENT, playbook_id INTEGER NOT NULL, version INTEGER NOT NULL,
          description TEXT DEFAULT '', rules TEXT DEFAULT '[]', valid_from TEXT DEFAULT '', valid_to TEXT DEFAULT '',
          created_at TEXT NOT NULL, UNIQUE(playbook_id,version),
          FOREIGN KEY(playbook_id) REFERENCES playbooks(id) ON DELETE CASCADE);
        """)
        # Migrate older local databases without deleting existing records.
        existing={r[1] for r in c.execute("PRAGMA table_info(trades)").fetchall()}
        for name, decl in {
          "market_condition":"TEXT", "confidence":"INTEGER DEFAULT 0",
          "plan_followed":"TEXT", "risk_percent":"REAL DEFAULT 0",
          "rr_planned":"REAL DEFAULT 0", "duration_minutes":"INTEGER DEFAULT 0",
          "news_context":"TEXT", "entry_reason":"TEXT", "exit_reason":"TEXT", "trade_status":"TEXT",
          "balance_before":"REAL DEFAULT 0", "balance_after":"REAL DEFAULT 0", "risk_amount":"REAL DEFAULT 0",
          "margin_used":"REAL DEFAULT 0", "emotion_during":"TEXT",
          "entry_trigger":"TEXT", "exit_type":"TEXT", "mistake_category":"TEXT",
          "execution_grade":"TEXT", "confluence_score":"INTEGER DEFAULT 0", "mfe":"REAL DEFAULT 0", "mae":"REAL DEFAULT 0"
          ,"import_batch_id":"INTEGER DEFAULT NULL", "import_confidence":"REAL DEFAULT 1",
          "account_name":"TEXT DEFAULT ''", "broker":"TEXT DEFAULT ''",
          "account_id":"INTEGER DEFAULT NULL", "bookmarked":"INTEGER DEFAULT 0",
          "deleted_at":"TEXT DEFAULT NULL", "broker_ticket":"TEXT DEFAULT ''", "strategy_version_id":"INTEGER DEFAULT NULL",
          "fx_rate":"REAL DEFAULT 1", "contract_multiplier":"REAL DEFAULT 1"
        }.items():
          if name not in existing: c.execute(f"ALTER TABLE trades ADD COLUMN {name} {decl}")
        notes_existing={r[1] for r in c.execute("PRAGMA table_info(notes)").fetchall()}
        for name,decl in {"category":"TEXT DEFAULT 'General'","pinned":"INTEGER DEFAULT 0","updated_at":"TEXT DEFAULT ''"}.items():
            if name not in notes_existing: c.execute(f"ALTER TABLE notes ADD COLUMN {name} {decl}")
        review_existing={r[1] for r in c.execute("PRAGMA table_info(daily_reviews)").fetchall()}
        for name,decl in {"sleep":"INTEGER DEFAULT 0","energy":"INTEGER DEFAULT 0","stress":"INTEGER DEFAULT 0","readiness":"INTEGER DEFAULT 0","lesson":"TEXT DEFAULT ''"}.items():
            if name not in review_existing: c.execute(f"ALTER TABLE daily_reviews ADD COLUMN {name} {decl}")
        account_existing={r[1] for r in c.execute("PRAGMA table_info(accounts)").fetchall()}
        for name,decl in {
          "mt_login":"TEXT DEFAULT ''","mt_server":"TEXT DEFAULT ''","mt_company":"TEXT DEFAULT ''",
          "mt_name":"TEXT DEFAULT ''","account_type":"TEXT DEFAULT ''","leverage":"INTEGER DEFAULT 0",
          "last_balance":"REAL DEFAULT 0","last_equity":"REAL DEFAULT 0","last_sync_at":"TEXT DEFAULT ''",
          "auto_detected":"INTEGER DEFAULT 0"
        }.items():
            if name not in account_existing: c.execute(f"ALTER TABLE accounts ADD COLUMN {name} {decl}")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_mt_identity ON accounts(mt_login,mt_server) WHERE COALESCE(mt_login,'')<>''")
        backtest_existing={r[1] for r in c.execute("PRAGMA table_info(backtest_runs)").fetchall()}
        for name,decl in {"data_source":"TEXT DEFAULT 'manual'","requested_from":"TEXT DEFAULT ''","requested_to":"TEXT DEFAULT ''"}.items():
            if name not in backtest_existing: c.execute(f"ALTER TABLE backtest_runs ADD COLUMN {name} {decl}")
        # Bring forward screenshots saved by earlier versions into the gallery.
        c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) SELECT id,screenshot,'Imported legacy screenshot',COALESCE(created_at,?) FROM trades WHERE COALESCE(screenshot,'')<>'' AND NOT EXISTS (SELECT 1 FROM trade_screenshots s WHERE s.trade_id=trades.id AND s.filename=trades.screenshot)",(datetime.now().isoformat(timespec="seconds"),))
        if not c.execute("SELECT COUNT(*) FROM checklist").fetchone()[0]:
            c.executemany("INSERT INTO checklist(title) VALUES(?)",[
             ("Higher-timeframe bias confirmed",),("Setup matches the trading plan",),
             ("Risk is within predefined limit",),("Entry, invalidation and target are clear",),
             ("No conflicting high-impact news",)])
        if not c.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]:
            c.execute("INSERT INTO accounts(name,currency,is_default,created_at) VALUES('Main account','USD',1,?)",(now_iso() if 'now_iso' in globals() else datetime.now().isoformat(timespec='seconds'),))
        default_account=c.execute("SELECT id FROM accounts ORDER BY is_default DESC,id LIMIT 1").fetchone()
        if default_account:
            c.execute("UPDATE trades SET account_id=? WHERE account_id IS NULL",(default_account[0],))
        # A position can close through multiple deals. Older builds keyed only by the
        # closing deal ticket and could therefore duplicate a partially closed position.
        # Consolidate those rows before enforcing position-level uniqueness.
        duplicate_positions=c.execute("""SELECT position_id FROM trades
          WHERE source='MT5' AND COALESCE(position_id,'')<>''
          GROUP BY position_id HAVING COUNT(*)>1""").fetchall()
        auto_fields=("symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp",
          "profit","commission","swap","balance_before","balance_after","risk_amount","risk_percent","margin_used",
          "rr_planned","duration_minutes","mfe","mae")
        for duplicate in duplicate_positions:
            rows=c.execute("SELECT * FROM trades WHERE source='MT5' AND position_id=? ORDER BY id",(duplicate[0],)).fetchall()
            keeper=rows[0]; donor=max(rows,key=lambda row: (bool(row["balance_before"] or row["balance_after"]),row["id"]))
            c.execute(f"UPDATE trades SET {','.join(f'{field}=?' for field in auto_fields)} WHERE id=?",
              [donor[field] for field in auto_fields]+[keeper["id"]])
            for extra in rows[1:]:
                c.execute("UPDATE trade_screenshots SET trade_id=? WHERE trade_id=?",(keeper["id"],extra["id"]))
                c.execute("UPDATE trade_events SET trade_id=? WHERE trade_id=?",(keeper["id"],extra["id"]))
                c.execute("UPDATE voice_notes SET trade_id=? WHERE trade_id=?",(keeper["id"],extra["id"]))
                c.execute("DELETE FROM trades WHERE id=?",(extra["id"],))
        c.execute("DROP INDEX IF EXISTS idx_mt5_position_unique")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_mt5_account_position_unique ON trades(account_id,position_id) WHERE source='MT5' AND COALESCE(position_id,'')<>''")
init_identity_store()
init()
INITIALIZED_DATABASES.add(str(DB))

def ensure_current_database():
    """Initialize each user's isolated database once per application worker."""
    database=str(current_storage("db"))
    if database in INITIALIZED_DATABASES:
        return
    with DATABASE_INIT_LOCK:
        if database not in INITIALIZED_DATABASES:
            init()
            INITIALIZED_DATABASES.add(database)
def rowdict(r): return dict(r)

def now_iso(): return datetime.now().isoformat(timespec="seconds")

def valid_username(value):
    value=str(value or "").strip()
    return value if 3<=len(value)<=80 and re.fullmatch(r"[A-Za-z0-9_.@+-]+",value) else ""

def client_ip():
    if os.environ.get("TRADEDESK_TRUST_PROXY","").lower() in ("1","true","yes"):
        forwarded=request.headers.get("X-Forwarded-For","").split(",",1)[0].strip()
        if forwarded: return forwarded[:80]
    return str(request.remote_addr or "")[:80]

def request_is_admin():
    user=getattr(g,"user",None)
    return bool(MULTIUSER_ENABLED and user and int(user.get("is_admin") or 0)==1)

def user_activity_stats(user):
    database=DB if user.get("data_key")=="legacy" else DATA_DIR/"users"/str(user.get("data_key") or "")/"tradedesk_pro.db"
    result={"trades":0,"accounts":0,"screenshots":0,"last_mt5_sync":""}
    if not database.is_file(): return result
    try:
        with sqlite3.connect(database,timeout=5) as database_conn:
            tables={row[0] for row in database_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "trades" in tables:
                result["trades"]=database_conn.execute("SELECT COUNT(*) FROM trades WHERE COALESCE(deleted_at,0)=0").fetchone()[0]
            if "accounts" in tables:
                result["accounts"]=database_conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
                sync_row=database_conn.execute("SELECT MAX(COALESCE(last_sync_at,'')) FROM accounts").fetchone()
                result["last_mt5_sync"]=(sync_row[0] or "") if sync_row else ""
            if "trade_screenshots" in tables:
                result["screenshots"]=database_conn.execute("SELECT COUNT(*) FROM trade_screenshots").fetchone()[0]
    except sqlite3.Error:
        result["unavailable"]=True
    return result

@app.route("/login",methods=["GET","POST"])
def login():
    if not MULTIUSER_ENABLED: return redirect(url_for("home"))
    error=""
    if request.method=="POST":
        username=valid_username(request.form.get("username")); password=request.form.get("password","")
        with identity_conn() as c:
            user=c.execute("SELECT * FROM users WHERE active=1 AND (username=? OR LOWER(email)=LOWER(?))",(username,username)).fetchone() if username else None
        if user and check_password_hash(user["password_hash"],password):
            with identity_conn() as c:
                c.execute("UPDATE users SET last_login_at=?,last_login_ip=? WHERE id=?",(now_iso(),client_ip(),user["id"]))
            remember=request.form.get("remember") in ("1","true","on","yes")
            session.clear(); session.permanent=remember; session["user_id"]=user["id"]
            target=request.args.get("next","")
            return redirect(target if target.startswith("/") and not target.startswith("//") else url_for("dashboard"))
        error="نام کاربری یا رمز عبور نادرست است."
    return render_template("auth.html",mode="login",error=error,registration_enabled=ALLOW_REGISTRATION,invite_required=bool(REGISTRATION_CODE))

@app.route("/register",methods=["GET","POST"])
def register():
    if not MULTIUSER_ENABLED or not ALLOW_REGISTRATION: return redirect(url_for("login"))
    error=""
    if request.method=="POST":
        username=valid_username(request.form.get("username")); password=request.form.get("password",""); confirmation=request.form.get("confirmation","")
        email=str(request.form.get("email") or "").strip().lower()[:160]
        display_name=str(request.form.get("display_name") or "").strip()[:80]
        if not username: error="نام کاربری باید حداقل ۳ حرف و فقط شامل حروف انگلیسی، عدد یا ایمیل باشد."
        elif email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email): error="ایمیل واردشده معتبر نیست."
        elif REGISTRATION_CODE and not _same(request.form.get("invite_code",""),REGISTRATION_CODE): error="کد دعوت معتبر نیست."
        elif len(password)<10: error="رمز عبور باید حداقل ۱۰ کاراکتر باشد."
        elif password!=confirmation: error="تکرار رمز عبور یکسان نیست."
        else:
            try:
                with identity_conn() as c:
                    if email and c.execute("SELECT 1 FROM users WHERE LOWER(email)=LOWER(?)",(email,)).fetchone():
                        raise sqlite3.IntegrityError("duplicate email")
                    created_at=now_iso()
                    cur=c.execute("""INSERT INTO users(username,password_hash,api_key,data_key,created_at,display_name,email,
                      registration_ip,registration_user_agent,last_login_at,last_login_ip) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                      (username,generate_password_hash(password),secrets.token_urlsafe(32),secrets.token_hex(12),created_at,
                       display_name,email,client_ip(),request.headers.get("User-Agent","")[:300],created_at,client_ip()))
                    user_id=cur.lastrowid
                    user=c.execute("SELECT * FROM users WHERE id=?",(user_id,)).fetchone()
                set_request_user(user); init(); session.clear(); session["user_id"]=user_id
                return redirect(url_for("dashboard"))
            except sqlite3.IntegrityError as exc:
                error="این ایمیل قبلاً ثبت شده است." if "email" in str(exc).lower() else "این نام کاربری قبلاً ثبت شده است."
    return render_template("auth.html",mode="register",error=error,registration_enabled=True,invite_required=bool(REGISTRATION_CODE))

@app.post("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.get("/api/profile")
def profile():
    if not MULTIUSER_ENABLED or not getattr(g,"user",None): return jsonify(username=AUTH_USER or "local",display_name=AUTH_USER or "Local user",email="",multiuser=MULTIUSER_ENABLED,api_key=API_TOKEN)
    with conn() as c:
        stats=c.execute("SELECT COUNT(*) trades,COUNT(DISTINCT account_id) active_accounts FROM trades WHERE deleted_at IS NULL").fetchone()
        accounts_count=c.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        screenshots_count=c.execute("SELECT COUNT(*) FROM trade_screenshots").fetchone()[0]
    return jsonify(username=g.user["username"],display_name=g.user.get("display_name") or g.user["username"],email=g.user.get("email") or "",
      multiuser=True,api_key=g.user["api_key"],created_at=g.user.get("created_at"),stats={"trades":stats["trades"],"accounts":accounts_count,"active_accounts":stats["active_accounts"],"screenshots":screenshots_count})

@app.post("/api/mt5/auth-check")
def mt5_auth_check():
    header=request.headers.get("Authorization","")
    bearer=header[7:].strip() if header.lower().startswith("bearer ") else ""
    api_user=user_from_api_key(request.headers.get("X-API-Key","") or bearer) if MULTIUSER_ENABLED else None
    if MULTIUSER_ENABLED and not api_user: return jsonify(error="invalid expert API key"),401
    if not MULTIUSER_ENABLED and not _legacy_authorized(): return jsonify(error="invalid expert API key"),401
    return jsonify(ok=True,account=api_user["username"] if api_user else (AUTH_USER or "local"))

@app.patch("/api/profile")
def update_profile():
    if not MULTIUSER_ENABLED or not getattr(g,"user",None): return jsonify(error="user account required"),400
    d=request.get_json(force=True); display_name=str(d.get("display_name") or "").strip()[:80]; email=str(d.get("email") or "").strip()[:160]
    if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email): return jsonify(error="invalid email"),400
    with identity_conn() as c: c.execute("UPDATE users SET display_name=?,email=?,updated_at=? WHERE id=?",(display_name,email,now_iso(),g.user["id"]))
    return jsonify(ok=True,display_name=display_name,email=email)

@app.post("/api/profile/api-key")
def rotate_api_key():
    if not MULTIUSER_ENABLED or not getattr(g,"user",None): return jsonify(error="user account required"),400
    token=secrets.token_urlsafe(32)
    with identity_conn() as c: c.execute("UPDATE users SET api_key=? WHERE id=?",(token,g.user["id"]))
    g.user["api_key"]=token
    return jsonify(ok=True,api_key=token)

@app.get("/downloads/TradeDeskPro_WebSync.ex5")
def download_websync_expert():
    expert=ROOT/"mt5"/"Experts"/"TradeDeskPro_WebSync.ex5"
    if not expert.is_file(): abort(404)
    return send_file(expert,as_attachment=True,download_name="TradeDeskPro_WebSync.ex5",mimetype="application/octet-stream")

def record_event(c,trade_id,event_type,title,details=None):
    c.execute("INSERT INTO trade_events(trade_id,event_type,title,details,created_at) VALUES(?,?,?,?,?)",
      (trade_id,event_type,title,json.dumps(details or {},ensure_ascii=False),now_iso()))

def clean_symbol(value):
    value=re.sub(r"[^A-Za-z0-9._-]","",str(value or "").upper())
    # Common broker suffixes are preserved in the raw trade but ignored for matching.
    return value

def canonical_symbol(value):
    symbol=clean_symbol(value)
    base=re.split(r"[._-]",symbol,1)[0]
    aliases={"GOLD":"XAUUSD","SILVER":"XAGUSD","DJ30":"US30","DJI":"US30","USTEC":"NAS100","NASDAQ":"NAS100"}
    return aliases.get(base,base)

def to_float(value,default=0.0):
    if value is None: return default
    text=str(value).strip().replace("\u00a0","").replace(" ","")
    text=re.sub(r"[^0-9,().+\-]","",text)
    if text.startswith("(") and text.endswith(")"): text="-"+text[1:-1]
    if text.count(",")==1 and "." not in text: text=text.replace(",",".")
    else: text=text.replace(",","")
    try: return float(text)
    except (ValueError,TypeError): return default

def normalize_time(value):
    text=str(value or "").strip()
    if not text: return ""
    text=text.replace(".","-").replace("/","-")
    for fmt in ("%Y-%m-%d %H:%M:%S","%Y-%m-%d %H:%M","%Y-%m-%d","%m-%d-%Y %H:%M:%S","%d-%m-%Y %H:%M:%S"):
        try: return datetime.strptime(text,fmt).isoformat(sep=" ",timespec="seconds")
        except ValueError: pass
    try: return datetime.fromisoformat(text.replace("Z","+00:00")).isoformat(sep=" ",timespec="seconds")
    except ValueError: return text
@app.get("/healthz")
def healthz():
    try:
        with conn() as c: c.execute("SELECT 1").fetchone()
        return jsonify(status="ok")
    except sqlite3.Error:
        return jsonify(status="unhealthy"),503
@app.get("/")
def home(): return render_template("landing.html")

@app.get("/about")
def about(): return render_template("about.html")

@app.get("/app")
def dashboard(): return render_template("index.html",is_admin=request_is_admin())

@app.get("/admin")
def admin_dashboard():
    if not request_is_admin(): return Response("Admin access required",403)
    return render_template("admin.html",admin_username=g.user.get("display_name") or g.user.get("username"))

@app.get("/api/admin/users")
def admin_users():
    if not request_is_admin(): return jsonify(error="admin access required"),403
    with identity_conn() as c:
        rows=c.execute("""SELECT id,username,display_name,email,created_at,updated_at,active,is_admin,data_key,
          registration_ip,registration_user_agent,last_login_at,last_login_ip
          FROM users ORDER BY datetime(created_at) DESC,id DESC""").fetchall()
    users=[]
    for row in rows:
        user=dict(row)
        user.update(user_activity_stats(user))
        user.pop("data_key",None)
        user["active"]=bool(user.get("active"))
        user["is_admin"]=bool(user.get("is_admin"))
        users.append(user)
    threshold=datetime.now()-timedelta(days=30)
    recent=0
    for user in users:
        try:
            if datetime.fromisoformat(str(user.get("created_at") or ""))>=threshold: recent+=1
        except ValueError: pass
    return jsonify(users=users,summary={
      "total":len(users),"active":sum(1 for user in users if user["active"]),
      "recent":recent,"connected":sum(1 for user in users if int(user.get("accounts") or 0)>0),
      "trades":sum(int(user.get("trades") or 0) for user in users)
    },generated_at=now_iso())
@app.get("/api/health")
def health():
    with conn() as c:
        return jsonify(ok=True,trades=c.execute("SELECT COUNT(*) FROM trades").fetchone()[0],
          mt5_trades=c.execute("SELECT COUNT(*) FROM trades WHERE source='MT5'").fetchone()[0], mt5_export_ready=(MT5_DROP/"history.csv").exists())
@app.get("/api/trades")
def get_trades():
    q=request.args.get("q","").strip(); setup=request.args.get("setup",""); symbol=request.args.get("symbol","")
    account_id=request.args.get("account_id","").strip(); trash=request.args.get("trash","").lower() in ("1","true","yes")
    bookmarked=request.args.get("bookmarked","").lower() in ("1","true","yes")
    sql="SELECT * FROM trades WHERE "+("deleted_at IS NOT NULL" if trash else "deleted_at IS NULL"); args=[]
    if q: sql+=" AND (symbol LIKE ? OR thesis LIKE ? OR review LIKE ? OR ticket LIKE ? OR tags LIKE ? OR emotion_before LIKE ? OR emotion_after LIKE ?)"; args += [f"%{q}%"]*7
    if setup: sql+=" AND setup=?"; args.append(setup)
    if symbol: sql+=" AND symbol=?"; args.append(symbol)
    if account_id: sql+=" AND account_id=?"; args.append(account_id)
    if bookmarked: sql+=" AND bookmarked=1"
    sql+=" ORDER BY COALESCE(close_time,open_time,created_at) DESC"
    with conn() as c: return jsonify([rowdict(x) for x in c.execute(sql,args).fetchall()])
@app.post("/api/trades")
def save_trade():
    d=request.get_json(force=True)
    fields=["ticket","broker_ticket","position_id","symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","setup","session","tags","thesis","review","emotion_before","emotion_after","mistake","rating","source","market_condition","confidence","plan_followed","risk_percent","rr_planned","duration_minutes","news_context","entry_reason","exit_reason","trade_status","balance_before","balance_after","risk_amount","margin_used","emotion_during","entry_trigger","exit_type","mistake_category","execution_grade","confluence_score","mfe","mae","account_id","strategy_version_id","fx_rate","contract_multiplier"]
    if not d.get("account_id"):
        with conn() as c:
            account=c.execute("SELECT id FROM accounts ORDER BY is_default DESC,id LIMIT 1").fetchone()
            if account: d["account_id"]=account[0]
    vals=[]
    for f in fields:
        v=d.get(f)
        if f in ("volume","entry","exit","sl","tp","profit","commission","swap","rating","balance_before","balance_after","risk_amount","margin_used","confluence_score","mfe","mae","account_id","strategy_version_id","fx_rate","contract_multiplier"):
            try: v=float(v or 0)
            except: v=0
        vals.append(v)
    vals.append(datetime.now().isoformat(timespec="seconds"))
    sql=f"INSERT INTO trades({','.join(fields)},created_at) VALUES({','.join(['?']*(len(fields)+1))})"
    with conn() as c:
        try: c.execute(sql,vals)
        except sqlite3.IntegrityError:
            return jsonify(ok=True,duplicate=True)
        trade_id=c.execute("SELECT last_insert_rowid()").fetchone()[0]
        record_event(c,trade_id,"created","Trade added to journal",{"source":d.get("source","manual")})
    return jsonify(ok=True,id=trade_id)
@app.patch("/api/trades/<int:tid>")
def update_trade(tid):
    d=request.get_json(force=True); allowed=["setup","session","timeframe","tags","thesis","review","emotion_before","emotion_after","mistake","rating","screenshot","market_condition","confidence","plan_followed","risk_percent","rr_planned","duration_minutes","news_context","entry_reason","exit_reason","trade_status","balance_before","balance_after","risk_amount","margin_used","emotion_during","entry_trigger","exit_type","mistake_category","execution_grade","confluence_score","mfe","mae","account_id","strategy_version_id","fx_rate","contract_multiplier","bookmarked"]
    sets=[]; vals=[]
    for k in allowed:
        if k in d: sets.append(k+"=?"); vals.append(d[k])
    if not sets: return jsonify(ok=False),400
    vals.append(tid)
    with conn() as c:
        before=c.execute("SELECT * FROM trades WHERE id=?",(tid,)).fetchone()
        if not before: return jsonify(error="trade not found"),404
        c.execute(f"UPDATE trades SET {','.join(sets)} WHERE id=?",vals)
        changes={k:{"from":before[k],"to":d[k]} for k in allowed if k in d and str(before[k] or "")!=str(d[k] or "")}
        if changes: record_event(c,tid,"review","Journal details updated",changes)
    return jsonify(ok=True)

@app.post("/api/trades/<int:tid>/trash")
def trash_trade(tid):
    with conn() as c:
        row=c.execute("SELECT id FROM trades WHERE id=?",(tid,)).fetchone()
        if not row: return jsonify(error="trade not found"),404
        c.execute("UPDATE trades SET deleted_at=? WHERE id=?",(now_iso(),tid))
        record_event(c,tid,"trash","Trade moved to trash")
    return jsonify(ok=True)

@app.post("/api/trades/<int:tid>/restore")
def restore_trade(tid):
    with conn() as c:
        row=c.execute("SELECT id FROM trades WHERE id=?",(tid,)).fetchone()
        if not row: return jsonify(error="trade not found"),404
        c.execute("UPDATE trades SET deleted_at=NULL WHERE id=?",(tid,))
        record_event(c,tid,"restore","Trade restored from trash")
    return jsonify(ok=True)

@app.delete("/api/trades/<int:tid>")
def permanently_delete_trade(tid):
    with conn() as c:
        row=c.execute("SELECT id FROM trades WHERE id=? AND deleted_at IS NOT NULL",(tid,)).fetchone()
        if not row: return jsonify(error="trashed trade not found"),404
        filenames=[x[0] for x in c.execute("SELECT filename FROM trade_screenshots WHERE trade_id=?",(tid,)).fetchall()]
        voice_files=[x[0] for x in c.execute("SELECT filename FROM voice_notes WHERE trade_id=?",(tid,)).fetchall()]
        c.execute("DELETE FROM trades WHERE id=?",(tid,))
    for filename in filenames+voice_files:
        target=current_storage("screenshots")/Path(filename).name
        if target.is_file(): target.unlink(missing_ok=True)
    return jsonify(ok=True)

def upsert_mt5_account(c,d):
    login=str(d.get("account_login") or "").strip(); server=str(d.get("account_server") or "").strip()[:160]
    if not login: return int(d.get("account_id") or 0) or None
    row=c.execute("SELECT * FROM accounts WHERE mt_login=? AND mt_server=?",(login,server)).fetchone()
    now=now_iso(); mt_name=str(d.get("account_name") or "MetaTrader").strip()[:100]; company=str(d.get("account_company") or "").strip()[:160]
    currency=str(d.get("account_currency") or "USD").strip()[:12] or "USD"; balance=to_float(d.get("account_balance")); equity=to_float(d.get("account_equity")); leverage=max(0,int(to_float(d.get("account_leverage"))))
    if not row:
        base=f"{mt_name} · {login}"; name=base; suffix=2
        while c.execute("SELECT 1 FROM accounts WHERE name=?",(name,)).fetchone(): name=f"{base} ({suffix})"; suffix+=1
        cur=c.execute("""INSERT INTO accounts(name,broker,currency,initial_balance,color,is_default,created_at,mt_login,mt_server,mt_company,mt_name,account_type,leverage,last_balance,last_equity,last_sync_at,auto_detected)
          VALUES(?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?,1)""",
          (name,company,currency,balance,"#c79a3b",now,login,server,company,mt_name,str(d.get("account_type") or "MT5"),leverage,balance,equity,now))
        account_id=cur.lastrowid
        record_account_snapshot(c,account_id,d,currency)
        return account_id
    c.execute("""UPDATE accounts SET broker=?,currency=?,mt_company=?,mt_name=?,account_type=?,leverage=?,last_balance=?,last_equity=?,last_sync_at=?,auto_detected=1 WHERE id=?""",
      (company or row["broker"],currency,company,mt_name,str(d.get("account_type") or "MT5"),leverage,balance,equity,now,row["id"]))
    record_account_snapshot(c,row["id"],d,currency)
    return row["id"]

def record_account_snapshot(c,account_id,d,currency="USD"):
    """Keep sparse account-value history for True P&L reconciliation."""
    balance=to_float(d.get("account_balance")); equity=to_float(d.get("account_equity"))
    if not account_id or (not balance and not equity): return
    last=c.execute("SELECT * FROM account_snapshots WHERE account_id=? ORDER BY id DESC LIMIT 1",(account_id,)).fetchone()
    if last and abs(float(last["balance"] or 0)-balance)<.00001 and abs(float(last["equity"] or 0)-equity)<.00001: return
    c.execute("""INSERT INTO account_snapshots(account_id,snapshot_time,balance,equity,credit,deposits,withdrawals,currency,source)
      VALUES(?,?,?,?,?,?,?,?,?)""",(account_id,now_iso(),balance,equity,to_float(d.get("account_credit")),
      to_float(d.get("account_deposits")),to_float(d.get("account_withdrawals")),currency,"MT5"))

@app.post("/api/mt5/connect")
def mt5_connect():
    d=request.get_json(force=True)
    if not d.get("account_login"): return jsonify(error="account_login required"),400
    with conn() as c: account_id=upsert_mt5_account(c,d)
    return jsonify(ok=True,account_id=account_id,detected=True)

@app.post("/api/mt5/deal")
def mt5_deal():
    d=request.get_json(force=True); d["source"]="MT5"
    if not d.get("ticket"): return jsonify(error="ticket required"),400
    for field in ("open_time","close_time"):
        if d.get(field): d[field]=normalize_time(d[field])
    position_id=str(d.get("position_id") or "").strip(); raw_ticket=str(d["ticket"]).strip()
    with conn() as c:
        account_id=upsert_mt5_account(c,d); d["account_id"]=account_id; d["broker_ticket"]=raw_ticket
        ticket=f"mt{account_id}:{raw_ticket}" if account_id else raw_ticket; d["ticket"]=ticket
        existing=c.execute("SELECT * FROM trades WHERE source='MT5' AND account_id=? AND position_id=?",(account_id,position_id)).fetchone() if position_id and account_id else None
        if not existing and position_id: existing=c.execute("SELECT * FROM trades WHERE source='MT5' AND position_id=?",(position_id,)).fetchone()
        if not existing: existing=c.execute("SELECT * FROM trades WHERE ticket IN (?,?)",(ticket,raw_ticket)).fetchone()
        if existing:
            automatic_fields=("ticket","broker_ticket","account_id","position_id","symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","balance_before","balance_after","risk_amount","risk_percent","margin_used","rr_planned","duration_minutes","mfe","mae","trade_status")
            changed={field:d.get(field) for field in automatic_fields if field in d and str(d.get(field) or "")!=str(existing[field] or "")}
            if changed:
                c.execute(f"UPDATE trades SET {','.join(field+'=?' for field in changed)} WHERE id=?",list(changed.values())+[existing["id"]])
                record_event(c,existing["id"],"sync","Trade updated from MT5 WebSync",{"fields":list(changed)})
            return jsonify(ok=True,id=existing["id"],updated=bool(changed))
    # New closed position. Later calls are idempotent and update this same row.
    return save_trade()

@app.post("/api/mt5/screenshot")
def mt5_screenshot():
    d=request.get_json(force=True); position_id=str(d.get("position_id") or "").strip(); frame=re.sub(r"[^A-Za-z0-9]","",str(d.get("timeframe") or "Chart").upper())[:12] or "Chart"
    encoded=str(d.get("image_base64") or "")
    if not position_id or not encoded: return jsonify(error="position_id and image_base64 required"),400
    if len(encoded)>12_000_000: return jsonify(error="screenshot too large"),413
    try: raw=base64.b64decode(encoded,validate=True)
    except (binascii.Error,ValueError): return jsonify(error="invalid base64 image"),400
    if raw.startswith(b"\x89PNG\r\n\x1a\n"): ext=".png"
    elif raw.startswith(b"\xff\xd8\xff"): ext=".jpg"
    else: return jsonify(error="only PNG or JPEG screenshots are accepted"),400
    with conn() as c:
        account_id=upsert_mt5_account(c,d) if d.get("account_login") else None
        trade=c.execute("SELECT id FROM trades WHERE source='MT5' AND account_id=? AND position_id=?",(account_id,position_id)).fetchone() if account_id else None
        if not trade: trade=c.execute("SELECT id FROM trades WHERE source='MT5' AND position_id=? ORDER BY id DESC",(position_id,)).fetchone()
        if not trade: return jsonify(error="trade not found; send deal first"),404
        filename=f"web_{trade['id']}_{secure_filename(position_id)}_{frame}{ext}"
        (current_storage("screenshots")/filename).write_bytes(raw)
        exists=c.execute("SELECT id FROM trade_screenshots WHERE trade_id=? AND filename=?",(trade["id"],filename)).fetchone()
        if not exists:
            c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) VALUES(?,?,?,?)",(trade["id"],filename,f"MT5 WebSync · {frame}",now_iso()))
            record_event(c,trade["id"],"screenshot",f"{frame} screenshot received from MT5",{"filename":filename})
        c.execute("UPDATE trades SET screenshot=? WHERE id=?",(filename,trade["id"]))
    return jsonify(ok=True,trade_id=trade["id"],filename=filename)

@app.post("/api/mt5/sync")
def mt5_sync():
    """Import the MT5 EA's history.csv and match automatically generated chart shots."""
    if MULTIUSER_ENABLED and getattr(g,"user",None) and g.user.get("data_key")!="legacy":
        return jsonify(ok=False,error="Use the WebSync Expert for hosted user accounts."),400
    folder=MT5_DROP
    manifest=folder/"history.csv"
    if not manifest.exists():
        return jsonify(ok=False, message=f"MT5 export not found: {manifest}", imported=0, screenshots=0), 404
    imported=0; attached=0; skipped=0
    try:
        with manifest.open("r",encoding="utf-8-sig",newline="") as fh:
            reader=csv.DictReader(fh)
            with conn() as c:
                for d in reader:
                    ticket=(d.get("ticket") or "").strip(); symbol=(d.get("symbol") or "").strip()
                    if not ticket or not symbol: skipped+=1; continue
                    position_id=(d.get("position_id") or "").strip()
                    exists=(c.execute("SELECT id FROM trades WHERE source='MT5' AND position_id=?",(position_id,)).fetchone() if position_id else None)
                    if not exists: exists=c.execute("SELECT id FROM trades WHERE ticket=?",(ticket,)).fetchone()
                    if not exists:
                        fields=["ticket","position_id","symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","balance_before","balance_after","risk_amount","risk_percent","margin_used","rr_planned","duration_minutes","mfe","mae","setup","session","source","trade_status"]
                        vals=[ticket,d.get("position_id"),symbol,d.get("timeframe") or "",d.get("side"),d.get("volume") or 0,d.get("open_time"),d.get("close_time"),d.get("entry") or 0,d.get("exit") or 0,d.get("sl") or 0,d.get("tp") or 0,d.get("profit") or 0,d.get("commission") or 0,d.get("swap") or 0,d.get("balance_before") or 0,d.get("balance_after") or 0,d.get("risk_amount") or 0,d.get("risk_percent") or 0,d.get("margin_used") or 0,d.get("rr_planned") or 0,d.get("duration_minutes") or 0,d.get("mfe") or 0,d.get("mae") or 0,"","", "MT5", "Closed"]
                        c.execute(f"INSERT INTO trades({','.join(fields)},created_at) VALUES({','.join(['?']*len(fields))},?)",vals+[datetime.now().isoformat(timespec="seconds")])
                        trade_id=c.execute("SELECT last_insert_rowid()").fetchone()[0]; imported+=1
                        record_event(c,trade_id,"import","Imported automatically from MT5",{"position_id":d.get("position_id"),"symbol":symbol})
                    else:
                        trade_id=exists[0]
                        automatic_fields=("ticket","position_id","symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","balance_before","balance_after","risk_amount","risk_percent","margin_used","rr_planned","duration_minutes","mfe","mae")
                        automatic_values=[]; automatic_sets=[]
                        for field in automatic_fields:
                            value=(d.get(field) or "").strip()
                            if value:
                                automatic_sets.append(f"{field}=?"); automatic_values.append(value)
                        if automatic_sets:
                            c.execute(f"UPDATE trades SET {','.join(automatic_sets)} WHERE id=?",automatic_values+[trade_id])
                    shot=(d.get("screenshot") or "").strip()
                    if shot:
                        for shot_name in [x.strip() for x in shot.split(";") if x.strip()]:
                            expected_prefix=f"position_{(d.get('position_id') or '').strip()}_"
                            safe_shot=Path(shot_name).name
                            # Never attach an arbitrary image merely because it is in the drop folder.
                            if safe_shot!=shot_name or not expected_prefix or not safe_shot.startswith(expected_prefix):
                                skipped+=1
                                continue
                            src=folder/safe_shot
                            if src.exists() and src.suffix.lower() in (".png",".jpg",".jpeg",".webp"):
                                target=f"mt5_{trade_id}_{src.name}"
                                if c.execute("SELECT 1 FROM deleted_screenshots WHERE filename=?",(target,)).fetchone():
                                    skipped+=1
                                    continue
                                dest=current_storage("screenshots")/target
                                if not dest.exists(): shutil.copy2(src,dest)
                                if not c.execute("SELECT 1 FROM trade_screenshots WHERE trade_id=? AND filename=?",(trade_id,target)).fetchone():
                                    frame="H1" if "_H1_" in shot_name.upper() else "M5" if "_M5_" in shot_name.upper() else (d.get("timeframe") or "")
                                    caption=f"MT5 verified chart context · {frame}".rstrip(" ·")
                                    if shot_name.endswith("_entry.png"): caption += " · Entry context"
                                    elif shot_name.endswith("_exit.png"): caption += " · Exit context"
                                    c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) VALUES(?,?,?,?)",(trade_id,target,caption,datetime.now().isoformat(timespec="seconds"))); attached+=1
                                    record_event(c,trade_id,"screenshot",f"{frame or 'Chart'} screenshot imported",{"filename":target,"verified":True})
                                c.execute("UPDATE trades SET screenshot=? WHERE id=? AND COALESCE(screenshot,'')=''",(target,trade_id))
    except Exception as e:
        return jsonify(ok=False,error=str(e)),500
    return jsonify(ok=True,imported=imported,screenshots=attached,skipped=skipped,folder=str(folder))

@app.get("/api/trades/<int:tid>/notes")
def get_trade_notes(tid):
    with conn() as c:
        return jsonify([rowdict(x) for x in c.execute(
            "SELECT * FROM trade_notes WHERE trade_id=? ORDER BY id DESC",(tid,)).fetchall()])
@app.post("/api/trades/<int:tid>/notes")
def add_trade_note(tid):
    d=request.get_json(force=True)
    body=(d.get("body") or "").strip()
    if not body: return jsonify(error="note body required"),400
    with conn() as c:
        if not c.execute("SELECT id FROM trades WHERE id=?",(tid,)).fetchone(): return jsonify(error="trade not found"),404
        cur=c.execute("INSERT INTO trade_notes(trade_id,category,body,created_at) VALUES(?,?,?,?)",
          (tid,d.get("category","Note"),body,datetime.now().isoformat(timespec="seconds")))
        record_event(c,tid,"note",f"{d.get('category','Note')} added",{"body":body[:300]})
        return jsonify(ok=True,id=cur.lastrowid)
@app.get("/api/trades/<int:tid>/events")
def get_trade_events(tid):
    with conn() as c:
        rows=c.execute("SELECT * FROM trade_events WHERE trade_id=? ORDER BY id DESC",(tid,)).fetchall()
    result=[]
    for row in rows:
        item=rowdict(row)
        try: item["details"]=json.loads(item.get("details") or "{}")
        except json.JSONDecodeError: item["details"]={}
        result.append(item)
    return jsonify(result)
@app.get("/api/trades/<int:tid>/screenshots")
def get_trade_screenshots(tid):
    with conn() as c:
        return jsonify([rowdict(x) for x in c.execute(
            "SELECT * FROM trade_screenshots WHERE trade_id=? ORDER BY id DESC",(tid,)).fetchall()])
@app.post("/api/upload/<int:tid>")
def upload(tid):
    files=request.files.getlist("files") or ([request.files["file"]] if "file" in request.files else [])
    files=[f for f in files if f and f.filename]
    if not files: return jsonify(error="image files required"),400
    saved=[]
    with conn() as c:
        if not c.execute("SELECT id FROM trades WHERE id=?",(tid,)).fetchone(): return jsonify(error="trade not found"),404
        for f in files:
            ext=Path(secure_filename(f.filename)).suffix.lower()
            if ext not in [".png",".jpg",".jpeg",".webp"]: continue
            name=f"trade_{tid}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
            f.save(current_storage("screenshots")/name)
            c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) VALUES(?,?,?,?)",
              (tid,name,"",datetime.now().isoformat(timespec="seconds")))
            record_event(c,tid,"screenshot","Screenshot added",{"filename":name})
            saved.append(name)
        if saved:
            c.execute("UPDATE trades SET screenshot=? WHERE id=?",(saved[0],tid))
    return jsonify(ok=bool(saved),files=saved)
@app.get("/screenshots/<path:name>")
def screenshot(name):
    safe=secure_filename(Path(name).name)
    target=current_storage("screenshots")/safe
    if not target.is_file(): return jsonify(error="screenshot not found"),404
    return send_from_directory(current_storage("screenshots"),safe)
@app.delete("/api/screenshots/<int:sid>")
def delete_screenshot(sid):
    with conn() as c:
        row=c.execute("SELECT id,trade_id,filename FROM trade_screenshots WHERE id=?",(sid,)).fetchone()
        if not row: return jsonify(ok=False,error="screenshot not found"),404
        c.execute("DELETE FROM trade_screenshots WHERE id=?",(sid,))
        c.execute("INSERT OR REPLACE INTO deleted_screenshots(filename,deleted_at) VALUES(?,?)",(row["filename"],datetime.now().isoformat(timespec="seconds")))
        c.execute("UPDATE trades SET screenshot=CASE WHEN screenshot=? THEN '' ELSE screenshot END WHERE id=?",(row["filename"],row["trade_id"]))
        record_event(c,row["trade_id"],"screenshot","Screenshot removed",{"filename":row["filename"]})
    target=current_storage("screenshots")/secure_filename(Path(row["filename"]).name)
    try:
        if target.is_file(): target.unlink()
    except OSError:
        return jsonify(ok=False,error="database entry deleted but file could not be removed"),500
    return jsonify(ok=True)

class TableCollector(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables=[]; self.table=None; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        tag=tag.lower()
        if tag=="table": self.table=[]
        elif tag=="tr" and self.table is not None: self.row=[]
        elif tag in ("td","th") and self.row is not None: self.cell=[]
    def handle_data(self,data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self,tag):
        tag=tag.lower()
        if tag in ("td","th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split())); self.cell=None
        elif tag=="tr" and self.row is not None:
            if any(self.row): self.table.append(self.row)
            self.row=None
        elif tag=="table" and self.table is not None:
            if self.table: self.tables.append(self.table)
            self.table=None

HEADER_ALIASES={
 "ticket":["ticket","deal","trade","trade id","deal id","شماره معامله"],
 "position_id":["position","position id","positionid","شناسه پوزیشن"],
 "symbol":["symbol","instrument","market","نماد"], "side":["side","type","direction","buy/sell","نوع"],
 "volume":["volume","size","lots","lot","quantity","حجم"], "open_time":["open time","entry time","time open","زمان باز شدن"],
 "close_time":["close time","exit time","time close","زمان بسته شدن","time"], "entry":["open price","entry price","price open","ورود"],
 "exit":["close price","exit price","price close","price","خروج"], "sl":["s/l","sl","stop loss"], "tp":["t/p","tp","take profit"],
 "profit":["profit","p/l","net pnl","net p/l","result","سود"], "commission":["commission","commissions","کمیسیون"],
 "swap":["swap","سوآپ"], "account_name":["account","account name"], "broker":["broker","company"]
}

def normalized_header(value): return re.sub(r"\s+"," ",str(value or "").strip().lower().replace("_"," "))

def map_row(row):
    normalized={normalized_header(k):v for k,v in row.items() if k is not None}
    result={}
    for field,aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if alias in normalized and str(normalized[alias]).strip(): result[field]=normalized[alias]; break
    return result

def rows_from_grid(grid):
    if len(grid)<2: return []
    # Find the most likely header instead of assuming reports start on row one.
    best=-1; score=-1
    known={a for aliases in HEADER_ALIASES.values() for a in aliases}
    for i,row in enumerate(grid[:40]):
        current=sum(normalized_header(x) in known for x in row)
        if current>score: best=i; score=current
    if score<2: return []
    headers=grid[best]
    return [{headers[i]:value for i,value in enumerate(row[:len(headers)])} for row in grid[best+1:] if any(str(x).strip() for x in row)]

def parse_pdf_rows(raw):
    if PdfReader is None: raise RuntimeError("PDF parser is not installed")
    reader=PdfReader(io.BytesIO(raw)); text="\n".join((p.extract_text() or "") for p in reader.pages)
    rows=[]
    # PDF layouts differ by broker. This conservative parser accepts only lines with
    # an unambiguous timestamp, side, symbol, volume and monetary result.
    pattern=re.compile(r"(?P<time>\d{4}[./-]\d{2}[./-]\d{2}\s+\d{2}:\d{2}(?::\d{2})?).*?\b(?P<side>buy|sell)\b.*?\b(?P<symbol>[A-Z][A-Z0-9._-]{2,14})\b.*?(?P<volume>\d+(?:[.,]\d+)?)\s+.*?(?P<profit>[+-]?\d+(?:[.,]\d+)?)\s*$",re.I)
    for line in text.splitlines():
        match=pattern.search(" ".join(line.split()))
        if match: rows.append({"close time":match["time"],"type":match["side"],"symbol":match["symbol"],"volume":match["volume"],"profit":match["profit"]})
    warnings=[]
    if not rows: warnings.append("This PDF contains summary charts but no reliable position rows. Use the MT5 HTML/XLSX report for exact trades.")
    return rows,warnings,{"pages":len(reader.pages),"text_length":len(text)}

def parse_mt5_positions(grid):
    """Read the canonical Positions section from MT5 desktop HTML/XLSX reports.
    Position rows already aggregate partial closes and include commission and swap,
    so they are the authoritative source for journal-level performance."""
    start=None; account_name=""; broker=""; report_net=None
    for index,row in enumerate(grid):
        first=normalized_header(row[0] if row else "").rstrip(":")
        if first=="name" and len(row)>1: account_name=next((str(x).strip() for x in row[1:] if str(x).strip()),"")
        elif first=="company" and len(row)>1: broker=next((str(x).strip() for x in row[1:] if str(x).strip()),"")
        elif first=="positions": start=index+2
        elif first=="total net profit" and len(row)>1:
            # Meta's XLSX export often leaves styled empty cells between the
            # label and value, while HTML puts the value in the next cell.
            report_net=to_float(next((value for value in row[1:] if str(value).strip()),0))
    if start is None: return [],{}
    result=[]
    for row in grid[start:]:
        if not row: continue
        marker=normalized_header(row[0])
        if marker in ("orders","deals","results"): break
        values=["" if value is None else str(value).strip() for value in row]
        offset=1 if len(values)>4 and not values[4] else 0
        if len(values)<13+offset: continue
        side=values[3].upper()
        if not values[1] or not values[2] or side not in ("BUY","SELL"): continue
        result.append({
          "position_id":values[1],"ticket":values[1],"symbol":values[2],"side":side,
          "volume":values[4+offset],"open_time":values[0],"entry":values[5+offset],
          "sl":values[6+offset],"tp":values[7+offset],"close_time":values[8+offset],
          "exit":values[9+offset],"commission":values[10+offset],"swap":values[11+offset],
          "profit":values[12+offset],"account_name":account_name,"broker":broker,"__source":"MT5 Report"})
    return result,{"report_net":report_net,"positions":len(result),"account_name":account_name,"broker":broker}

def parse_import_file(filename,raw):
    ext=Path(filename).suffix.lower(); warnings=[]; metadata={"format":ext.lstrip(".")}
    if ext in (".csv",".txt"):
        text=None
        for encoding in ("utf-8-sig","utf-16","cp1256","cp1252"):
            try: text=raw.decode(encoding); break
            except UnicodeDecodeError: pass
        if text is None: raise ValueError("Unsupported text encoding")
        sample=text[:4096]
        try: dialect=csv.Sniffer().sniff(sample,delimiters=",;\t|")
        except csv.Error: dialect=csv.excel
        rows=list(csv.DictReader(io.StringIO(text),dialect=dialect))
    elif ext==".xlsx":
        if load_workbook is None: raise RuntimeError("XLSX parser is not installed")
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        rows=[]
        for sheet in book.worksheets:
            grid=[["" if v is None else str(v) for v in row] for row in sheet.iter_rows(values_only=True)]
            mt5_rows,mt5_meta=parse_mt5_positions(grid)
            if mt5_rows:
                rows=mt5_rows; metadata.update(mt5_meta); metadata["sheet"]=sheet.title; metadata["detected_as"]="mt5_report"; break
            candidate=rows_from_grid(grid)
            if len(candidate)>len(rows): rows=candidate; metadata["sheet"]=sheet.title
    elif ext in (".htm",".html"):
        text=None
        for encoding in ("utf-8-sig","utf-16","cp1252","cp1256"):
            try: text=raw.decode(encoding); break
            except UnicodeDecodeError: pass
        parser=TableCollector(); parser.feed(text or raw.decode("utf-8",errors="replace"))
        mt5_candidates=[parse_mt5_positions(table) for table in parser.tables]
        mt5_rows,mt5_meta=max(mt5_candidates,key=lambda item:len(item[0]),default=([],{}))
        if mt5_rows:
            rows=mt5_rows; metadata.update(mt5_meta); metadata["detected_as"]="mt5_report"
        else:
            candidates=[rows_from_grid(table) for table in parser.tables]
            rows=max(candidates,key=len,default=[])
    elif ext==".pdf":
        return parse_pdf_rows(raw)
    else: raise ValueError("Supported files: CSV, XLSX, HTML, TXT and PDF")
    if not rows: warnings.append("No recognizable trade table was found in this file.")
    return rows,warnings,metadata

def normalized_import_trade(row,index,file_hash):
    d=map_row(row)
    symbol=clean_symbol(d.get("symbol")); side=str(d.get("side") or "").upper()
    side="BUY" if "BUY" in side else "SELL" if "SELL" in side else ""
    if not symbol or not side: return None,"Missing symbol or BUY/SELL direction"
    open_time=normalize_time(d.get("open_time")); close_time=normalize_time(d.get("close_time"))
    ticket=str(d.get("ticket") or d.get("position_id") or "").strip()
    if not ticket: ticket=f"file-{file_hash[:12]}-{index+1}"
    confidence=1.0
    if not d.get("ticket") and not d.get("position_id"): confidence-=.2
    if not open_time or not close_time: confidence-=.2
    if not d.get("entry") or not d.get("exit"): confidence-=.15
    return {
      "ticket":ticket,"position_id":str(d.get("position_id") or ""),"symbol":symbol,"side":side,
      "volume":to_float(d.get("volume")),"open_time":open_time,"close_time":close_time,
      "entry":to_float(d.get("entry")),"exit":to_float(d.get("exit")),"sl":to_float(d.get("sl")),"tp":to_float(d.get("tp")),
      "profit":to_float(d.get("profit")),"commission":to_float(d.get("commission")),"swap":to_float(d.get("swap")),
      "source":str(row.get("__source") or "File import"),"trade_status":"Closed","import_confidence":max(0,confidence),
      "account_name":str(d.get("account_name") or ""),"broker":str(d.get("broker") or "")
    },None

@app.post("/api/imports/preview")
def preview_import():
    upload=request.files.get("file")
    if not upload or not upload.filename: return jsonify(error="file required"),400
    raw=upload.read(); digest=hashlib.sha256(raw).hexdigest()
    try: rows,warnings,metadata=parse_import_file(upload.filename,raw)
    except (ValueError,RuntimeError) as exc: return jsonify(error=str(exc)),400
    trades=[]; rejected=[]
    for index,row in enumerate(rows):
        trade,error=normalized_import_trade(row,index,digest)
        if trade: trades.append(trade)
        else: rejected.append({"row":index+1,"reason":error})
    with conn() as c:
        duplicate_tickets={t["ticket"] for t in trades if c.execute("SELECT 1 FROM trades WHERE ticket=? OR (COALESCE(position_id,'')<>'' AND position_id=?)",(t["ticket"],t["position_id"])).fetchone()}
        already=c.execute("SELECT id,status FROM import_batches WHERE file_hash=?",(digest,)).fetchone()
    return jsonify(ok=True,filename=secure_filename(upload.filename),file_hash=digest,metadata=metadata,
      detected=len(trades),duplicates=len(duplicate_tickets),rejected=len(rejected),warnings=warnings,
      already_imported=rowdict(already) if already else None,preview=trades[:50],rejections=rejected[:20])

@app.post("/api/imports")
def commit_import():
    upload=request.files.get("file")
    if not upload or not upload.filename: return jsonify(error="file required"),400
    raw=upload.read(); digest=hashlib.sha256(raw).hexdigest(); safe=secure_filename(upload.filename)
    try: rows,warnings,metadata=parse_import_file(upload.filename,raw)
    except (ValueError,RuntimeError) as exc: return jsonify(error=str(exc)),400
    trades=[]; rejected=0
    for index,row in enumerate(rows):
        trade,error=normalized_import_trade(row,index,digest)
        if trade: trades.append(trade)
        else: rejected+=1
    imported=duplicates=0; imported_ids=[]
    with conn() as c:
        existing=c.execute("SELECT id,status FROM import_batches WHERE file_hash=?",(digest,)).fetchone()
        if existing: return jsonify(error="This exact file is already present in import history",batch_id=existing[0],status=existing[1]),409
        cur=c.execute("INSERT INTO import_batches(filename,file_hash,source_type,status,rejected_count,warnings,created_at) VALUES(?,?,?,?,?,?,?)",
          (safe,digest,metadata.get("format"),"processing",rejected,json.dumps(warnings),now_iso()))
        batch_id=cur.lastrowid
        fields=["ticket","position_id","symbol","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","source","trade_status","import_confidence","account_name","broker"]
        for trade in trades:
            if c.execute("SELECT 1 FROM trades WHERE ticket=? OR (COALESCE(position_id,'')<>'' AND position_id=?)",(trade["ticket"],trade["position_id"])).fetchone(): duplicates+=1; continue
            values=[trade.get(field) for field in fields]
            c.execute(f"INSERT INTO trades({','.join(fields)},import_batch_id,created_at) VALUES({','.join(['?']*len(fields))},?,?)",values+[batch_id,now_iso()])
            tid=c.execute("SELECT last_insert_rowid()").fetchone()[0]
            imported_ids.append(tid)
            record_event(c,tid,"import",f"Imported from {safe}",{"batch_id":batch_id,"confidence":trade["import_confidence"]})
            imported+=1
        status="completed" if imported or duplicates else "needs_review"
        c.execute("UPDATE import_batches SET status=?,imported_count=?,duplicate_count=? WHERE id=?",(status,imported,duplicates,batch_id))
    (current_storage("imports")/f"{batch_id}_{safe}").write_bytes(raw)
    return jsonify(ok=True,batch_id=batch_id,imported=imported,trade_ids=imported_ids,duplicates=duplicates,rejected=rejected,warnings=warnings)

@app.get("/api/imports")
def import_history():
    with conn() as c: rows=c.execute("SELECT * FROM import_batches ORDER BY id DESC").fetchall()
    result=[]
    for row in rows:
        item=rowdict(row)
        try: item["warnings"]=json.loads(item.get("warnings") or "[]")
        except json.JSONDecodeError: item["warnings"]=[]
        result.append(item)
    return jsonify(result)

@app.delete("/api/imports/<int:batch_id>")
def undo_import(batch_id):
    with conn() as c:
        batch=c.execute("SELECT * FROM import_batches WHERE id=?",(batch_id,)).fetchone()
        if not batch: return jsonify(error="import not found"),404
        count=c.execute("SELECT COUNT(*) FROM trades WHERE import_batch_id=?",(batch_id,)).fetchone()[0]
        c.execute("DELETE FROM trades WHERE import_batch_id=?",(batch_id,))
        c.execute("UPDATE import_batches SET status='undone',undone_at=? WHERE id=?",(now_iso(),batch_id))
    return jsonify(ok=True,removed=count)
@app.get("/api/summary")
def summary():
    account_id=request.args.get("account_id","").strip()
    sql="SELECT *,profit+commission+swap net FROM trades WHERE deleted_at IS NULL"; args=[]
    if account_id: sql+=" AND account_id=?"; args.append(account_id)
    sql+=" ORDER BY COALESCE(close_time,open_time,created_at)"
    with conn() as c: rows=c.execute(sql,args).fetchall()
    vals=[float(r["net"] or 0) for r in rows]; wins=[x for x in vals if x>0]; losses=[x for x in vals if x<0]
    gp=sum(wins); gl=abs(sum(losses)); net=sum(vals)
    equity=peak=drawdown=max_drawdown=0
    for value in vals:
        equity+=value; peak=max(peak,equity); drawdown=peak-equity; max_drawdown=max(max_drawdown,drawdown)
    r_values=[float(r["net"] or 0)/float(r["risk_amount"] or 1) for r in rows if float(r["risk_amount"] or 0)>0]
    planned=[r for r in rows if str(r["plan_followed"] or "").lower()=="yes"]
    return jsonify(count=len(vals),net=round(net,2),winrate=round(100*len(wins)/len(vals),1) if vals else 0,
      pf=round(gp/gl,2) if gl else (round(gp,2) if gp else 0),expectancy=round(net/len(vals),2) if vals else 0,
      avg_win=round(gp/len(wins),2) if wins else 0,avg_loss=round(gl/len(losses),2) if losses else 0,
      wins=len(wins),losses=len(losses),max_drawdown=round(max_drawdown,2),
      average_r=round(sum(r_values)/len(r_values),2) if r_values else 0,
      plan_adherence=round(len(planned)*100/len(rows),1) if rows else 0)
@app.get("/api/analytics")
def analytics():
    account_id=request.args.get("account_id","").strip()
    where="WHERE deleted_at IS NULL"+(" AND account_id=?" if account_id else "")
    args=[account_id] if account_id else []
    with conn() as c:
        setups=c.execute(f"SELECT COALESCE(NULLIF(setup,''),'Unclassified') name,COUNT(*) n,SUM(profit+commission+swap) pnl,AVG(CASE WHEN profit+commission+swap>0 THEN 1.0 ELSE 0.0 END)*100 wr FROM trades {where} GROUP BY name ORDER BY pnl DESC",args).fetchall()
        symbols=c.execute(f"SELECT symbol name,COUNT(*) n,SUM(profit+commission+swap) pnl FROM trades {where} GROUP BY symbol ORDER BY pnl DESC",args).fetchall()
        days=c.execute(f"SELECT substr(close_time,1,10) day,COUNT(*) n,SUM(profit+commission+swap) pnl FROM trades {where} AND close_time IS NOT NULL GROUP BY day ORDER BY day",args).fetchall()
        sessions=c.execute(f"SELECT COALESCE(NULLIF(session,''),'Unclassified') name,COUNT(*) n,SUM(profit+commission+swap) pnl,AVG(CASE WHEN profit+commission+swap>0 THEN 1.0 ELSE 0.0 END)*100 wr FROM trades {where} GROUP BY name ORDER BY pnl DESC",args).fetchall()
        emotions=c.execute(f"SELECT COALESCE(NULLIF(emotion_before,''),'Unlogged') name,COUNT(*) n,SUM(profit+commission+swap) pnl FROM trades {where} GROUP BY name ORDER BY n DESC",args).fetchall()
        mistakes=c.execute(f"SELECT COALESCE(NULLIF(mistake_category,''),'No mistake logged') name,COUNT(*) n,SUM(profit+commission+swap) pnl FROM trades {where} GROUP BY name ORDER BY pnl",args).fetchall()
        rows=c.execute(f"SELECT *,(profit+commission+swap) net FROM trades {where} ORDER BY COALESCE(close_time,open_time,created_at)",args).fetchall()
    nets=[float(r["net"] or 0) for r in rows]
    mean=sum(nets)/len(nets) if nets else 0
    variance=sum((x-mean)**2 for x in nets)/(len(nets)-1) if len(nets)>1 else 0
    std=math.sqrt(variance)
    sqn=math.sqrt(len(nets))*mean/std if std else 0
    returns=[float(r["net"] or 0)/float(r["balance_before"] or 1) for r in rows if float(r["balance_before"] or 0)>0]
    ret_mean=sum(returns)/len(returns) if returns else 0
    ret_std=math.sqrt(sum((x-ret_mean)**2 for x in returns)/(len(returns)-1)) if len(returns)>1 else 0
    downside=[x for x in returns if x<0]
    downside_std=math.sqrt(sum(x*x for x in downside)/len(downside)) if downside else 0
    sharpe=ret_mean/ret_std*math.sqrt(len(returns)) if ret_std else 0
    sortino=ret_mean/downside_std*math.sqrt(len(returns)) if downside_std else 0
    insights=[]
    for index,row in enumerate(rows):
        net=float(row["net"] or 0); volume=float(row["volume"] or 0)
        if index and float(rows[index-1]["net"] or 0)<0 and volume>float(rows[index-1]["volume"] or 0)*1.5:
            insights.append({"type":"risk_drift","severity":"high","trade_id":row["id"],"title":"Position size increased after a loss"})
        if index and float(rows[index-1]["net"] or 0)<0:
            try:
                gap=(datetime.fromisoformat(str(row["open_time"]).replace("Z","+00:00"))-datetime.fromisoformat(str(rows[index-1]["close_time"]).replace("Z","+00:00"))).total_seconds()/60
                if 0<=gap<=15: insights.append({"type":"rapid_reentry","severity":"medium","trade_id":row["id"],"title":"Rapid re-entry within 15 minutes of a loss"})
            except (ValueError,TypeError): pass
    if len(rows)<20: insights.append({"type":"sample","severity":"info","title":"Fewer than 20 trades: treat statistical conclusions as preliminary"})
    return jsonify(setups=[rowdict(x) for x in setups],symbols=[rowdict(x) for x in symbols],days=[rowdict(x) for x in days],
      sessions=[rowdict(x) for x in sessions],emotions=[rowdict(x) for x in emotions],mistakes=[rowdict(x) for x in mistakes],
      ratios={"sqn":round(sqn,2),"sharpe":round(sharpe,2),"sortino":round(sortino,2)},insights=insights[:30])

def _trade_time(row):
    value=row["close_time"] or row["open_time"] or row["created_at"]
    try: return datetime.fromisoformat(str(value).replace("Z","+00:00"))
    except (TypeError,ValueError): return None

def _group_metrics(rows,field,transform=None):
    groups={}
    for row in rows:
        raw=row[field] if field in row.keys() else None
        name=transform(row) if transform else (str(raw or "Unclassified").strip() or "Unclassified")
        item=groups.setdefault(name,{"name":name,"n":0,"pnl":0.0,"wins":0,"losses":0,"gross_profit":0.0,"gross_loss":0.0})
        net=float(row["net"] or 0); item["n"]+=1; item["pnl"]+=net
        if net>0: item["wins"]+=1; item["gross_profit"]+=net
        elif net<0: item["losses"]+=1; item["gross_loss"]+=abs(net)
    result=[]
    for item in groups.values():
        item["pnl"]=round(item["pnl"],2)
        item["wr"]=round(item["wins"]*100/item["n"],1) if item["n"] else 0
        item["pf"]=round(item["gross_profit"]/item["gross_loss"],2) if item["gross_loss"] else round(item["gross_profit"],2)
        item["expectancy"]=round(item["pnl"]/item["n"],2) if item["n"] else 0
        result.append(item)
    return sorted(result,key=lambda x:(x["pnl"],x["n"]),reverse=True)

@app.get("/api/analytics/advanced")
def advanced_analytics():
    account_id=request.args.get("account_id","").strip()
    sql="SELECT *,(profit+commission+swap) net FROM trades WHERE deleted_at IS NULL"; args=[]
    if account_id: sql+=" AND account_id=?"; args.append(account_id)
    sql+=" ORDER BY COALESCE(close_time,open_time,created_at)"
    with conn() as c: rows=c.execute(sql,args).fetchall()
    nets=[float(r["net"] or 0) for r in rows]
    equity=peak=0.0; max_dd=0.0; dd_start=None; longest_recovery=0; curve=[]; drawdowns=[]
    for index,(row,net) in enumerate(zip(rows,nets)):
        equity+=net
        if equity>=peak:
            if dd_start is not None:
                longest_recovery=max(longest_recovery,index-dd_start)
                drawdowns.append({"start":dd_start,"end":index,"depth":round(max_dd,2)})
                dd_start=None
            peak=equity
        else:
            if dd_start is None: dd_start=index
            max_dd=max(max_dd,peak-equity)
        curve.append({"index":index+1,"value":round(equity,2),"drawdown":round(peak-equity,2),"date":(_trade_time(row).date().isoformat() if _trade_time(row) else "")})
    wins=[x for x in nets if x>0]; losses=[x for x in nets if x<0]
    gross_profit=sum(wins); gross_loss=abs(sum(losses)); net=sum(nets)
    risk_values=[float(r["risk_percent"] or 0) for r in rows if float(r["risk_percent"] or 0)>0]
    r_values=[float(r["net"] or 0)/float(r["risk_amount"] or 1) for r in rows if float(r["risk_amount"] or 0)>0]
    mfe_values=[float(r["mfe"] or 0) for r in rows if float(r["mfe"] or 0)>0]
    mae_values=[float(r["mae"] or 0) for r in rows if float(r["mae"] or 0)>0]
    capture=[max(-3,min(3,float(r["net"] or 0)/float(r["mfe"]))) for r in rows if float(r["mfe"] or 0)>0]
    plan=[r for r in rows if str(r["plan_followed"] or "").lower()=="yes"]
    manual_exits=[r for r in rows if str(r["exit_type"] or "").lower() in ("manual","early","premature")]
    mistake_rows=[r for r in rows if str(r["mistake_category"] or "").strip() and str(r["mistake_category"]).lower() not in ("none","no mistake")]
    grade_map={"A+":100,"A":92,"B":78,"C":62,"D":40}
    grades=[grade_map.get(str(r["execution_grade"] or "").upper(),0) for r in rows if str(r["execution_grade"] or "").strip()]
    rr_eff=[float(r["net"] or 0)/float(r["risk_amount"] or 1) / float(r["rr_planned"] or 1) for r in rows if float(r["risk_amount"] or 0)>0 and float(r["rr_planned"] or 0)>0]
    top_positive=sorted((x for x in _group_metrics(rows,"symbol") if x["pnl"]>0),key=lambda x:x["pnl"],reverse=True)
    profit_sources=sum(x["pnl"] for x in top_positive)
    pareto_share=round(sum(x["pnl"] for x in top_positive[:max(1,math.ceil(len(top_positive)*.2))])*100/profit_sources,1) if profit_sources else 0
    ordered=sorted(nets)
    cut=max(1,math.ceil(len(ordered)*.1)) if ordered else 0
    without_worst=round(sum(ordered[cut:]),2) if ordered else 0
    without_mistakes=round(sum(float(r["net"] or 0) for r in rows if r not in mistake_rows),2)
    avg_risk=sum(risk_values)/len(risk_values) if risk_values else 0
    expectancy=net/len(nets) if nets else 0
    loss_rate=len(losses)/len(nets) if nets else 0
    loss_streak=0; current=0
    for value in nets:
        current=current+1 if value<0 else 0; loss_streak=max(loss_streak,current)
    survival=max(0,min(100,100-(avg_risk*loss_streak*3)-(35 if expectancy<0 else 0)-(loss_rate*10))) if rows else 0
    return jsonify(
      overview={"trades":len(rows),"net":round(net,2),"gross_profit":round(gross_profit,2),"gross_loss":round(gross_loss,2),
        "win_rate":round(len(wins)*100/len(rows),1) if rows else 0,"profit_factor":round(gross_profit/gross_loss,2) if gross_loss else round(gross_profit,2),
        "expectancy":round(expectancy,2),"average_r":round(sum(r_values)/len(r_values),2) if r_values else 0},
      equity={"curve":curve,"max_drawdown":round(max_dd,2),"current_drawdown":round((peak-equity),2),"longest_recovery_trades":longest_recovery,
        "recovery_factor":round(net/max_dd,2) if max_dd else 0},
      execution={"score":round(sum(grades)/len(grades),1) if grades else 0,"plan_adherence":round(len(plan)*100/len(rows),1) if rows else 0,
        "rr_efficiency":round(sum(rr_eff)*100/len(rr_eff),1) if rr_eff else 0,"mfe_capture":round(sum(capture)*100/len(capture),1) if capture else 0,
        "avg_mfe":round(sum(mfe_values)/len(mfe_values),2) if mfe_values else 0,"avg_mae":round(sum(mae_values)/len(mae_values),2) if mae_values else 0,
        "premature_exits":len(manual_exits)},
      risk={"average_risk_percent":round(avg_risk,2),"survival_score":round(survival,1),"max_loss_streak":loss_streak,
        "trades_to_20pct_drawdown":round(20/avg_risk) if avg_risk else 0,"costs":round(sum(abs(float(r["commission"] or 0))+abs(float(r["swap"] or 0)) for r in rows),2),
        "cost_impact":round(sum(abs(float(r["commission"] or 0))+abs(float(r["swap"] or 0)) for r in rows)*100/gross_profit,1) if gross_profit else 0},
      psychology={"mistake_count":len(mistake_rows),"mistake_cost":round(sum(float(r["net"] or 0) for r in mistake_rows),2),
        "shaky_hands_index":round(len(manual_exits)*100/len(rows),1) if rows else 0,"emotions":_group_metrics(rows,"emotion_before"),"mistakes":_group_metrics(rows,"mistake_category")},
      rankings={"setups":_group_metrics(rows,"setup"),"symbols":_group_metrics(rows,"symbol"),"sessions":_group_metrics(rows,"session"),
        "timeframes":_group_metrics(rows,"timeframe"),"directions":_group_metrics(rows,"side"),
        "weekdays":_group_metrics(rows,"close_time",lambda r: _trade_time(r).strftime("%A") if _trade_time(r) else "Unknown"),
        "hours":_group_metrics(rows,"close_time",lambda r: f"{_trade_time(r).hour:02d}:00" if _trade_time(r) else "Unknown")},
      insights={"pareto_profit_share":pareto_share,"without_worst_10_percent":without_worst,"without_mistakes":without_mistakes,
        "best_combo":((_group_metrics(rows,"setup") or [{"name":"—"}])[0]["name"]),"sample_reliable":len(rows)>=30})

@app.route("/api/accounts",methods=["GET","POST"])
def accounts():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); name=(d.get("name") or "").strip()
            if not name: return jsonify(error="account name required"),400
            try:
                cur=c.execute("INSERT INTO accounts(name,broker,currency,initial_balance,color,is_default,created_at) VALUES(?,?,?,?,?,?,?)",
                  (name,d.get("broker",""),d.get("currency","USD"),to_float(d.get("initial_balance")),d.get("color","#35d6a3"),int(bool(d.get("is_default"))),now_iso()))
            except sqlite3.IntegrityError: return jsonify(error="account name already exists"),409
            if d.get("is_default"): c.execute("UPDATE accounts SET is_default=CASE WHEN id=? THEN 1 ELSE 0 END",(cur.lastrowid,))
            return jsonify(ok=True,id=cur.lastrowid)
        rows=c.execute("""SELECT a.*,COUNT(t.id) trade_count,COALESCE(SUM(t.profit+t.commission+t.swap),0) pnl
          FROM accounts a LEFT JOIN trades t ON t.account_id=a.id AND t.deleted_at IS NULL GROUP BY a.id ORDER BY a.is_default DESC,a.id""").fetchall()
    return jsonify([rowdict(x) for x in rows])

@app.patch("/api/accounts/<int:account_id>")
def update_account(account_id):
    d=request.get_json(force=True); allowed=("name","broker","currency","initial_balance","color","is_default")
    sets=[]; values=[]
    for key in allowed:
        if key in d: sets.append(f"{key}=?"); values.append(int(bool(d[key])) if key=="is_default" else d[key])
    if not sets: return jsonify(error="nothing to update"),400
    with conn() as c:
        if d.get("is_default"): c.execute("UPDATE accounts SET is_default=0")
        c.execute(f"UPDATE accounts SET {','.join(sets)} WHERE id=?",values+[account_id])
    return jsonify(ok=True)

@app.get("/api/account-comparison")
def account_comparison():
    with conn() as c:
        rows=c.execute("""SELECT a.id,a.name,a.currency,a.initial_balance,COUNT(t.id) trades,
          COALESCE(SUM(t.profit+t.commission+t.swap),0) net,
          COALESCE(AVG(CASE WHEN t.profit+t.commission+t.swap>0 THEN 1.0 ELSE 0 END)*100,0) win_rate,
          COALESCE(AVG(t.risk_percent),0) average_risk
          FROM accounts a LEFT JOIN trades t ON t.account_id=a.id AND t.deleted_at IS NULL GROUP BY a.id ORDER BY net DESC""").fetchall()
    return jsonify([rowdict(x) for x in rows])

@app.route("/api/no-trade-days",methods=["GET","POST"])
def no_trade_days():
    if request.method=="POST":
        d=request.get_json(force=True); day=d.get("day") or date.today().isoformat()
        with conn() as c: c.execute("INSERT INTO no_trade_days(day,reason,lesson,created_at) VALUES(?,?,?,?) ON CONFLICT(day) DO UPDATE SET reason=excluded.reason,lesson=excluded.lesson",(day,d.get("reason",""),d.get("lesson",""),now_iso()))
        return jsonify(ok=True)
    with conn() as c: return jsonify([rowdict(x) for x in c.execute("SELECT * FROM no_trade_days ORDER BY day DESC")])

@app.delete("/api/no-trade-days/<day>")
def delete_no_trade_day(day):
    with conn() as c: c.execute("DELETE FROM no_trade_days WHERE day=?",(day,))
    return jsonify(ok=True)

@app.route("/api/notes",methods=["GET","POST"])
def professional_notes():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); title=(d.get("title") or "Untitled note").strip(); body=(d.get("body") or "").strip()
            cur=c.execute("INSERT INTO notes(title,body,category,pinned,created_at,updated_at) VALUES(?,?,?,?,?,?)",(title,body,d.get("category","General"),int(bool(d.get("pinned"))),now_iso(),now_iso()))
            return jsonify(ok=True,id=cur.lastrowid)
        rows=c.execute("SELECT * FROM notes ORDER BY pinned DESC,COALESCE(NULLIF(updated_at,''),created_at) DESC").fetchall()
    return jsonify([rowdict(x) for x in rows])

@app.patch("/api/notes/<int:note_id>")
def update_professional_note(note_id):
    d=request.get_json(force=True); allowed=("title","body","category","pinned"); sets=[]; values=[]
    for key in allowed:
        if key in d: sets.append(f"{key}=?"); values.append(int(bool(d[key])) if key=="pinned" else d[key])
    sets.append("updated_at=?"); values.extend([now_iso(),note_id])
    with conn() as c: c.execute(f"UPDATE notes SET {','.join(sets)} WHERE id=?",values)
    return jsonify(ok=True)

@app.delete("/api/notes/<int:note_id>")
def delete_professional_note(note_id):
    with conn() as c: c.execute("DELETE FROM notes WHERE id=?",(note_id,))
    return jsonify(ok=True)

@app.post("/api/voice")
def upload_voice():
    upload=request.files.get("file")
    if not upload or not upload.filename: return jsonify(error="audio file required"),400
    mime=(upload.mimetype or "audio/webm").lower()
    if not mime.startswith("audio/"): return jsonify(error="audio files only"),400
    ext={"audio/webm":".webm","audio/ogg":".ogg","audio/mpeg":".mp3","audio/mp4":".m4a","audio/wav":".wav"}.get(mime,Path(upload.filename).suffix.lower() or ".webm")
    if ext not in (".webm",".ogg",".mp3",".m4a",".wav"): return jsonify(error="unsupported audio format"),400
    filename=f"voice_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}{ext}"
    upload.save(current_storage("voice")/filename)
    trade_id=request.form.get("trade_id") or None
    with conn() as c:
        cur=c.execute("INSERT INTO voice_notes(trade_id,title,filename,mime,duration,created_at) VALUES(?,?,?,?,?,?)",(trade_id,request.form.get("title","Voice note"),filename,mime,to_float(request.form.get("duration")),now_iso()))
        if trade_id: record_event(c,int(trade_id),"voice","Voice note added",{"filename":filename})
    return jsonify(ok=True,id=cur.lastrowid,filename=filename)

@app.get("/api/voice")
def list_voice():
    trade_id=request.args.get("trade_id","").strip(); sql="SELECT * FROM voice_notes"; args=[]
    if trade_id: sql+=" WHERE trade_id=?"; args.append(trade_id)
    sql+=" ORDER BY id DESC"
    with conn() as c: return jsonify([rowdict(x) for x in c.execute(sql,args).fetchall()])

@app.get("/voice/<path:name>")
def voice_file(name): return send_from_directory(current_storage("voice"),Path(name).name,as_attachment=False)

@app.delete("/api/voice/<int:voice_id>")
def delete_voice(voice_id):
    with conn() as c:
        row=c.execute("SELECT filename FROM voice_notes WHERE id=?",(voice_id,)).fetchone()
        if not row: return jsonify(error="voice note not found"),404
        c.execute("DELETE FROM voice_notes WHERE id=?",(voice_id,))
    (current_storage("voice")/Path(row[0]).name).unlink(missing_ok=True)
    return jsonify(ok=True)

@app.route("/api/economic-events",methods=["GET","POST"])
def economic_events():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True)
            if not d.get("event_time") or not d.get("title"): return jsonify(error="time and title required"),400
            cur=c.execute("INSERT INTO economic_events(event_time,currency,impact,title,note,created_at) VALUES(?,?,?,?,?,?)",(d["event_time"],d.get("currency",""),d.get("impact","medium"),d["title"],d.get("note",""),now_iso()))
            return jsonify(ok=True,id=cur.lastrowid)
        rows=c.execute("SELECT * FROM economic_events ORDER BY event_time").fetchall()
    return jsonify([rowdict(x) for x in rows])

@app.delete("/api/economic-events/<int:event_id>")
def delete_economic_event(event_id):
    with conn() as c: c.execute("DELETE FROM economic_events WHERE id=?",(event_id,))
    return jsonify(ok=True)

@app.route("/api/prop-challenges",methods=["GET","POST"])
def prop_challenges():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); name=(d.get("name") or "Prop challenge").strip()
            cur=c.execute("INSERT INTO prop_challenges(name,account_id,initial_balance,profit_target,max_daily_loss,max_total_drawdown,start_date,end_date,active,created_at) VALUES(?,?,?,?,?,?,?,?,1,?)",
              (name,d.get("account_id"),to_float(d.get("initial_balance")),to_float(d.get("profit_target")),to_float(d.get("max_daily_loss")),to_float(d.get("max_total_drawdown")),d.get("start_date"),d.get("end_date"),now_iso()))
            return jsonify(ok=True,id=cur.lastrowid)
        challenges=c.execute("SELECT * FROM prop_challenges WHERE active=1 ORDER BY id DESC").fetchall(); result=[]
        for challenge in challenges:
            item=rowdict(challenge); args=[item["account_id"]]; date_clause=""
            if item.get("start_date"): date_clause+=" AND substr(COALESCE(close_time,open_time),1,10)>=?"; args.append(item["start_date"])
            if item.get("end_date"): date_clause+=" AND substr(COALESCE(close_time,open_time),1,10)<=?"; args.append(item["end_date"])
            trades=c.execute(f"SELECT profit+commission+swap net,substr(COALESCE(close_time,open_time),1,10) day FROM trades WHERE deleted_at IS NULL AND account_id=?{date_clause}",args).fetchall()
            net=sum(float(x["net"] or 0) for x in trades); daily={}
            for trade in trades: daily[trade["day"]]=daily.get(trade["day"],0)+float(trade["net"] or 0)
            worst_day=abs(min(daily.values())) if daily and min(daily.values())<0 else 0
            running=peak=max_dd=0
            for trade in trades: running+=float(trade["net"] or 0); peak=max(peak,running); max_dd=max(max_dd,peak-running)
            item.update(net=round(net,2),trade_count=len(trades),profit_progress=round(net*100/item["profit_target"],1) if item["profit_target"] else 0,
              worst_day=round(worst_day,2),max_drawdown=round(max_dd,2),status="passed" if item["profit_target"] and net>=item["profit_target"] else "failed" if (item["max_daily_loss"] and worst_day>item["max_daily_loss"]) or (item["max_total_drawdown"] and max_dd>item["max_total_drawdown"]) else "active")
            result.append(item)
    return jsonify(result)

def _validate_candles(items):
    candles=[]
    for index,item in enumerate(items[:20000]):
        try:
            o=float(item.get("open")); h=float(item.get("high")); low=float(item.get("low")); close=float(item.get("close"))
        except (TypeError,ValueError,AttributeError): continue
        if low>min(o,close) or h<max(o,close) or low>h: continue
        candles.append({"time":str(item.get("time") or index),"open":o,"high":h,"low":low,"close":close,"volume":to_float(item.get("volume"))})
    return candles

def twelve_data_symbol(value):
    symbol=canonical_symbol(value); compact=re.sub(r"[^A-Z0-9]","",symbol)
    quote_currencies=("USD","EUR","GBP","JPY","CHF","CAD","AUD","NZD","USDT","BTC","ETH")
    for quote in quote_currencies:
        if compact.endswith(quote) and len(compact)>len(quote): return compact[:-len(quote)]+"/"+quote
    return symbol

def fetch_online_candles(symbol,timeframe,start_date="",end_date="",outputsize=1000):
    if not TWELVE_DATA_API_KEY: raise RuntimeError("Online replay needs TRADEDESK_TWELVE_DATA_API_KEY on the server")
    intervals={"M1":"1min","M5":"5min","M15":"15min","M30":"30min","H1":"1h","H2":"2h","H4":"4h","D1":"1day"}
    frame=str(timeframe or "M5").upper()
    if frame not in intervals: raise ValueError("unsupported online timeframe")
    params={"symbol":twelve_data_symbol(symbol),"interval":intervals[frame],"outputsize":max(100,min(5000,int(outputsize or 1000))),"order":"asc","timezone":"UTC","apikey":TWELVE_DATA_API_KEY}
    if start_date: params["start_date"]=str(start_date)[:19]
    if end_date: params["end_date"]=str(end_date)[:19]
    url="https://api.twelvedata.com/time_series?"+urllib.parse.urlencode(params)
    try:
        request_object=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"TradeDeskPro/3.0"})
        with urllib.request.urlopen(request_object,timeout=20) as response: payload=json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError,TimeoutError,json.JSONDecodeError) as exc:
        raise RuntimeError("market data provider is temporarily unavailable") from exc
    if payload.get("status")=="error" or not isinstance(payload.get("values"),list): raise RuntimeError(str(payload.get("message") or "No candles returned for this symbol/date range"))
    values=payload["values"]
    candles=_validate_candles([{"time":x.get("datetime"),"open":x.get("open"),"high":x.get("high"),"low":x.get("low"),"close":x.get("close"),"volume":x.get("volume",0)} for x in values])
    candles.sort(key=lambda item:item["time"])
    return candles,{"provider":"Online Market Data","provider_symbol":params["symbol"],"interval":params["interval"]}

def _market_cache_get(key,max_age):
    with MARKET_CACHE_LOCK:
        item=MARKET_CACHE.get(key)
        return item[1] if item and time.monotonic()-item[0] <= max_age else None

def _market_cache_set(key,value):
    with MARKET_CACHE_LOCK: MARKET_CACHE[key]=(time.monotonic(),value)
    return value

def _twelve_json(endpoint,params):
    if not TWELVE_DATA_API_KEY:
        raise RuntimeError("Online market data is not configured")
    url="https://api.twelvedata.com/"+endpoint+"?"+urllib.parse.urlencode(params)
    request_object=urllib.request.Request(url,headers={"Accept":"application/json","Authorization":"apikey "+TWELVE_DATA_API_KEY,"User-Agent":"TradeDeskPro/3.13"})
    try:
        with urllib.request.urlopen(request_object,timeout=15) as response:
            payload=json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError,TimeoutError,json.JSONDecodeError) as exc:
        raise RuntimeError("market data provider is temporarily unavailable") from exc
    if isinstance(payload,dict) and payload.get("status")=="error":
        raise RuntimeError(str(payload.get("message") or "market data request failed"))
    return payload

@app.get("/api/market-watch/search")
def market_watch_search():
    query=str(request.args.get("q") or "").strip()[:40]
    if len(query)<1: return jsonify([])
    key=("search",query.upper()); cached=_market_cache_get(key,600)
    if cached is not None: return jsonify(cached)
    try: payload=_twelve_json("symbol_search",{"symbol":query,"outputsize":20})
    except RuntimeError as exc: return jsonify(error=str(exc)),503
    rows=payload.get("data",[]) if isinstance(payload,dict) else []
    result=[]; seen=set()
    for row in rows:
        symbol=str(row.get("symbol") or "").strip()
        instrument=str(row.get("instrument_name") or row.get("name") or symbol).strip()
        exchange=str(row.get("exchange") or row.get("country") or "").strip()
        if not symbol or symbol in seen: continue
        seen.add(symbol); result.append({"symbol":symbol,"name":instrument,"exchange":exchange,"type":str(row.get("instrument_type") or "")})
    return jsonify(_market_cache_set(key,result[:12]))

@app.get("/api/market-watch/quotes")
def market_watch_quotes():
    raw=[part.strip() for part in str(request.args.get("symbols") or "").split(",") if part.strip()]
    symbols=[]
    for symbol in raw:
        normalized=twelve_data_symbol(symbol)
        if normalized not in symbols: symbols.append(normalized)
    symbols=symbols[:10]
    if not symbols: return jsonify([])
    key=("quotes",tuple(symbols)); cached=_market_cache_get(key,30)
    if cached is not None: return jsonify(cached)
    try: payload=_twelve_json("quote",{"symbol":",".join(symbols)})
    except RuntimeError as exc: return jsonify(error=str(exc)),503
    candidates=[]
    if isinstance(payload,dict) and "symbol" in payload: candidates=[payload]
    elif isinstance(payload,dict): candidates=[value for value in payload.values() if isinstance(value,dict) and value.get("symbol")]
    result=[]
    for row in candidates:
        close=to_float(row.get("close") or row.get("price")); previous=to_float(row.get("previous_close")); change=to_float(row.get("change"),close-previous if previous else 0)
        percent=to_float(row.get("percent_change"),change*100/previous if previous else 0)
        result.append({"symbol":row.get("symbol"),"name":row.get("name") or row.get("instrument_name") or row.get("symbol"),"exchange":row.get("exchange") or "","price":close,"change":change,"percent_change":percent,"high":to_float(row.get("high")),"low":to_float(row.get("low")),"currency":row.get("currency") or "","datetime":row.get("datetime") or ""})
    return jsonify(_market_cache_set(key,result))

@app.get("/api/market-data/status")
def market_data_status():
    return jsonify(provider="Online Market Data",configured=bool(TWELVE_DATA_API_KEY),supported_timeframes=["M1","M5","M15","M30","H1","H2","H4","D1"])

@app.post("/api/backtests/online")
def create_online_backtest():
    d=request.get_json(force=True); symbol=clean_symbol(d.get("symbol") or ""); timeframe=str(d.get("timeframe") or "M5").upper()
    if not symbol: return jsonify(error="symbol required"),400
    try: candles,metadata=fetch_online_candles(symbol,timeframe,d.get("start_date",""),d.get("end_date",""),d.get("outputsize",1000))
    except ValueError as exc: return jsonify(error=str(exc)),400
    except RuntimeError as exc: return jsonify(error=str(exc)),503
    if len(candles)<20: return jsonify(error="provider returned fewer than 20 valid candles"),422
    initial=to_float(d.get("initial_balance"),10000); name=(d.get("name") or f"{symbol} {timeframe} online replay").strip()[:120]
    with conn() as c:
        cur=c.execute("""INSERT INTO backtest_runs(name,symbol,timeframe,initial_balance,balance,candles,status,data_source,requested_from,requested_to,created_at,updated_at)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",(name,symbol,timeframe,initial,initial,json.dumps(candles,separators=(',',':')),"active",metadata["provider"],d.get("start_date",""),d.get("end_date",""),now_iso(),now_iso()))
    return jsonify(ok=True,id=cur.lastrowid,candles=len(candles),source=metadata)

@app.route("/api/backtests",methods=["GET","POST"])
def backtests():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); candles=_validate_candles(d.get("candles") or [])
            if len(candles)<20: return jsonify(error="at least 20 valid OHLC candles are required"),400
            name=(d.get("name") or f"{d.get('symbol','Market')} replay").strip(); initial=to_float(d.get("initial_balance"),10000)
            cur=c.execute("INSERT INTO backtest_runs(name,symbol,timeframe,initial_balance,balance,candles,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
              (name,clean_symbol(d.get("symbol") or "MARKET"),d.get("timeframe","M5"),initial,initial,json.dumps(candles,separators=(',',':')),"active",now_iso(),now_iso()))
            return jsonify(ok=True,id=cur.lastrowid,candles=len(candles))
        rows=c.execute("""SELECT r.id,r.name,r.symbol,r.timeframe,r.initial_balance,r.balance,r.status,r.created_at,r.updated_at,
          COUNT(t.id) trade_count,COALESCE(SUM(t.profit),0) pnl FROM backtest_runs r LEFT JOIN backtest_trades t ON t.run_id=r.id GROUP BY r.id ORDER BY r.id DESC""").fetchall()
    return jsonify([rowdict(x) for x in rows])

@app.get("/api/backtests/<int:run_id>")
def get_backtest(run_id):
    with conn() as c:
        run=c.execute("SELECT * FROM backtest_runs WHERE id=?",(run_id,)).fetchone()
        if not run: return jsonify(error="backtest not found"),404
        trades=c.execute("SELECT * FROM backtest_trades WHERE run_id=? ORDER BY id",(run_id,)).fetchall()
    item=rowdict(run); item["candles"]=json.loads(item["candles"] or "[]"); item["trades"]=[rowdict(x) for x in trades]
    return jsonify(item)

@app.post("/api/backtests/<int:run_id>/trades")
def add_backtest_trade(run_id):
    d=request.get_json(force=True); side=str(d.get("side") or "BUY").upper()
    if side not in ("BUY","SELL"): return jsonify(error="invalid side"),400
    with conn() as c:
        run=c.execute("SELECT * FROM backtest_runs WHERE id=?",(run_id,)).fetchone()
        if not run: return jsonify(error="backtest not found"),404
        candles=json.loads(run["candles"] or "[]"); entry_index=int(d.get("entry_index",-1)); exit_index=int(d.get("exit_index",-1))
        if not (0<=entry_index<exit_index<len(candles)): return jsonify(error="invalid replay range"),400
        entry=to_float(d.get("entry"),candles[entry_index]["close"]); exit_price=to_float(d.get("exit"),candles[exit_index]["close"]); volume=max(.01,to_float(d.get("volume"),1))
        multiplier=1 if side=="BUY" else -1; profit=round((exit_price-entry)*volume*multiplier,5)
        cur=c.execute("INSERT INTO backtest_trades(run_id,side,entry_index,exit_index,entry,exit,volume,profit,setup,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
          (run_id,side,entry_index,exit_index,entry,exit_price,volume,profit,d.get("setup","Replay"),now_iso()))
        balance=float(run["balance"] or run["initial_balance"])+profit
        c.execute("UPDATE backtest_runs SET balance=?,updated_at=? WHERE id=?",(balance,now_iso(),run_id))
    return jsonify(ok=True,id=cur.lastrowid,profit=profit,balance=round(balance,2))

@app.post("/api/backtests/<int:run_id>/convert")
def convert_backtest(run_id):
    d=request.get_json(silent=True) or {}; account_id=d.get("account_id")
    with conn() as c:
        run=c.execute("SELECT * FROM backtest_runs WHERE id=?",(run_id,)).fetchone()
        if not run: return jsonify(error="backtest not found"),404
        candles=json.loads(run["candles"] or "[]"); rows=c.execute("SELECT * FROM backtest_trades WHERE run_id=? ORDER BY id",(run_id,)).fetchall(); imported=0
        if not account_id:
            default=c.execute("SELECT id FROM accounts ORDER BY is_default DESC,id LIMIT 1").fetchone(); account_id=default[0] if default else None
        for trade in rows:
            ticket=f"BT-{run_id}-{trade['id']}"
            if c.execute("SELECT id FROM trades WHERE ticket=?",(ticket,)).fetchone(): continue
            entry_candle=candles[trade["entry_index"]]; exit_candle=candles[trade["exit_index"]]
            cur=c.execute("""INSERT INTO trades(ticket,symbol,timeframe,side,volume,open_time,close_time,entry,exit,profit,setup,source,trade_status,account_id,created_at)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(ticket,run["symbol"],run["timeframe"],trade["side"],trade["volume"],entry_candle["time"],exit_candle["time"],trade["entry"],trade["exit"],trade["profit"],trade["setup"],"Backtest","Closed",account_id,now_iso()))
            record_event(c,cur.lastrowid,"backtest","Converted from candle replay",{"run_id":run_id,"backtest_trade_id":trade["id"]}); imported+=1
    return jsonify(ok=True,imported=imported)

@app.delete("/api/backtests/<int:run_id>")
def delete_backtest(run_id):
    with conn() as c: c.execute("DELETE FROM backtest_runs WHERE id=?",(run_id,))
    return jsonify(ok=True)

@app.post("/api/coach-links")
def create_coach_link():
    d=request.get_json(silent=True) or {}; days=max(1,min(30,int(d.get("days",7)))); owner=f"u{g.user['id']}" if MULTIUSER_ENABLED and getattr(g,"user",None) else "legacy"; token=f"{owner}.{secrets.token_urlsafe(24)}"
    expires=(datetime.now()+timedelta(days=days)).isoformat(timespec="seconds")
    with conn() as c: c.execute("INSERT INTO coach_links(token,expires_at,created_at) VALUES(?,?,?)",(token,expires,now_iso()))
    return jsonify(ok=True,url=f"{request.url_root.rstrip('/')}/share/{token}",expires_at=expires)

@app.get("/share/<token>")
def coach_report(token):
    owner=token.split(".",1)[0] if "." in token else "legacy"
    if owner.startswith("u") and owner[1:].isdigit():
        with identity_conn() as identity: user=identity.execute("SELECT * FROM users WHERE id=? AND active=1",(int(owner[1:]),)).fetchone()
        if not user: return Response("Report not found",404)
        set_request_user(user)
    with conn() as c:
        link=c.execute("SELECT * FROM coach_links WHERE token=?",(token,)).fetchone()
        if not link: return Response("Report not found",404)
        try:
            if datetime.fromisoformat(link["expires_at"])<datetime.now(): return Response("Report expired",410)
        except ValueError: return Response("Report expired",410)
        rows=c.execute("SELECT symbol,side,setup,session,close_time,profit+commission+swap net,plan_followed,emotion_before FROM trades WHERE deleted_at IS NULL ORDER BY COALESCE(close_time,open_time,created_at) DESC LIMIT 100").fetchall()
    nets=[float(x["net"] or 0) for x in rows]; wins=[x for x in nets if x>0]
    cards=f"<div class='metrics'><article><small>Net P/L</small><b>{sum(nets):,.2f}</b></article><article><small>Win rate</small><b>{(len(wins)*100/len(nets) if nets else 0):.1f}%</b></article><article><small>Trades</small><b>{len(rows)}</b></article></div>"
    body="".join(f"<tr><td>{str(x['close_time'] or '')[:10]}</td><td>{x['symbol']}</td><td>{x['side']}</td><td>{x['setup'] or '—'}</td><td class='{'pos' if float(x['net'] or 0)>=0 else 'neg'}'>{float(x['net'] or 0):,.2f}</td><td>{x['plan_followed'] or '—'}</td></tr>" for x in rows)
    return Response(f"""<!doctype html><html lang='fa' dir='rtl'><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>TradeDesk Coach Report</title><style>body{{font-family:Tahoma;background:#071018;color:#edf7f5;margin:0;padding:32px}}main{{max-width:980px;margin:auto}}h1{{margin-bottom:6px}}.muted{{color:#8da6a2}}.metrics{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:28px 0}}article,table{{background:#101d27;border:1px solid #223744;border-radius:16px}}article{{padding:20px}}article b{{display:block;font-size:28px;margin-top:8px}}table{{width:100%;border-collapse:collapse;overflow:hidden}}th,td{{padding:12px;border-bottom:1px solid #223744;text-align:right}}.pos{{color:#36dda9}}.neg{{color:#ff6d82}}@media(max-width:650px){{body{{padding:14px}}.metrics{{grid-template-columns:1fr}}table{{font-size:12px}}}}</style><main><h1>گزارش مربی TradeDesk</h1><p class='muted'>گزارش فقط‌خواندنی · اعتبار تا {link['expires_at'][:10]}</p>{cards}<table><thead><tr><th>تاریخ</th><th>نماد</th><th>جهت</th><th>ستاپ</th><th>نتیجه</th><th>پلن</th></tr></thead><tbody>{body}</tbody></table></main></html>""",mimetype="text/html")

@app.route("/api/playbooks",methods=["GET","POST"])
def playbooks():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); name=(d.get("name") or "").strip()
            if not name: return jsonify(error="name required"),400
            c.execute("INSERT INTO playbooks(name,description,rules,created_at) VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET description=excluded.description,rules=excluded.rules",
              (name,d.get("description",""),json.dumps(d.get("rules",[]),ensure_ascii=False),now_iso()))
            return jsonify(ok=True)
        rows=c.execute("SELECT * FROM playbooks WHERE active=1 ORDER BY name").fetchall()
    result=[]
    for row in rows:
        item=rowdict(row)
        try: item["rules"]=json.loads(item["rules"] or "[]")
        except json.JSONDecodeError: item["rules"]=[]
        result.append(item)
    return jsonify(result)
@app.route("/api/checklist",methods=["GET","POST"])
def checklist():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); c.execute("INSERT INTO checklist(title) VALUES(?)",(d.get("title","New rule"),)); return jsonify(ok=True)
        return jsonify([rowdict(x) for x in c.execute("SELECT * FROM checklist WHERE active=1")])
@app.delete("/api/checklist/<int:item_id>")
def delete_checklist_item(item_id):
    with conn() as c: c.execute("UPDATE checklist SET active=0 WHERE id=?",(item_id,))
    return jsonify(ok=True)
@app.route("/api/review",methods=["GET","POST"])
def review():
    if request.method=="POST":
        d=request.get_json(force=True); day=d.get("day") or date.today().isoformat()
        readiness_values=[to_float(d.get(x)) for x in ("focus","discipline","sleep","energy")]
        readiness_values.append(max(1,6-to_float(d.get("stress"))))
        readiness=round(sum(readiness_values)/len(readiness_values)) if readiness_values else 0
        with conn() as c: c.execute("""INSERT INTO daily_reviews(day,mood,focus,discipline,notes,sleep,energy,stress,readiness,lesson) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET mood=excluded.mood,focus=excluded.focus,discipline=excluded.discipline,notes=excluded.notes,sleep=excluded.sleep,energy=excluded.energy,stress=excluded.stress,readiness=excluded.readiness,lesson=excluded.lesson""",(day,d.get("mood"),d.get("focus"),d.get("discipline"),d.get("notes"),d.get("sleep"),d.get("energy"),d.get("stress"),readiness,d.get("lesson")))
        return jsonify(ok=True)
    with conn() as c: return jsonify([rowdict(x) for x in c.execute("SELECT * FROM daily_reviews ORDER BY day DESC")])

@app.get("/api/psychology-analysis")
def psychology_analysis():
    period=max(7,min(365,int(request.args.get("days",30))))
    start=(date.today()-timedelta(days=period-1)).isoformat()
    with conn() as c:
        reviews=c.execute("SELECT * FROM daily_reviews WHERE day>=? ORDER BY day",(start,)).fetchall()
        trades=c.execute("""SELECT substr(COALESCE(close_time,open_time),1,10) day,
          SUM(profit+commission+swap) pnl,COUNT(*) trades,
          SUM(CASE WHEN profit+commission+swap>0 THEN 1 ELSE 0 END) wins
          FROM trades WHERE deleted_at IS NULL AND substr(COALESCE(close_time,open_time),1,10)>=?
          GROUP BY day""",(start,)).fetchall()
    by_day={row["day"]:rowdict(row) for row in trades}; trend=[]; moods={}
    for review_row in reviews:
        item=rowdict(review_row); performance=by_day.get(item["day"],{})
        item.update(pnl=round(float(performance.get("pnl") or 0),2),trades=int(performance.get("trades") or 0),wins=int(performance.get("wins") or 0))
        trend.append(item); mood=item.get("mood") or "Unlogged"
        bucket=moods.setdefault(mood,{"mood":mood,"days":0,"pnl":0.0,"readiness":0.0,"trades":0})
        bucket["days"]+=1; bucket["pnl"]+=item["pnl"]; bucket["readiness"]+=float(item.get("readiness") or 0); bucket["trades"]+=item["trades"]
    mood_rows=[]
    for item in moods.values():
        item["pnl"]=round(item["pnl"],2); item["average_readiness"]=round(item.pop("readiness")/item["days"],1); mood_rows.append(item)
    readiness=[float(x.get("readiness") or 0) for x in trend]; stress=[float(x.get("stress") or 0) for x in trend]
    total_pnl=round(sum(x["pnl"] for x in trend),2); total_trades=sum(x["trades"] for x in trend)
    avg_readiness=round(sum(readiness)/len(readiness),1) if readiness else 0
    avg_stress=round(sum(stress)/len(stress),1) if stress else 0
    low_days=[x for x in trend if float(x.get("readiness") or 0)<3 and x["trades"]]
    low_pnl=round(sum(x["pnl"] for x in low_days),2)
    best=max(mood_rows,key=lambda x:x["pnl"],default=None); worst=min(mood_rows,key=lambda x:x["pnl"],default=None)
    advice=[]
    if avg_stress>=4: advice.append({"level":"high","do":"قبل از بازار ۱۰ دقیقه تنفس و سناریونویسی؛ سقف دو معامله.","avoid":"ورود در ۳۰ دقیقه اول سشن و افزایش حجم پس از زیان."})
    if low_days and low_pnl<0: advice.append({"level":"high","do":"در آمادگی کمتر از ۳ فقط دمو یا نصف ریسک معامله کن.","avoid":"معامله برای جبران حال بد یا خستگی."})
    if worst and worst["days"]>=2 and worst["pnl"]<0: advice.append({"level":"medium","do":f"حالت {worst['mood']} را تریگر توقف در نظر بگیر و قبل از ورود چک‌لیست را کامل کن.","avoid":"نادیده گرفتن الگوی تکرارشونده احساسی."})
    if not advice: advice.append({"level":"good","do":"روتین فعلی را حفظ کن و ارزیابی را قبل از اولین معامله ثبت کن.","avoid":"تغییر هم‌زمان چند قانون بدون نمونه کافی."})
    return jsonify(period=period,summary={"days_logged":len(trend),"trading_days":sum(1 for x in trend if x["trades"]),"average_readiness":avg_readiness,"average_stress":avg_stress,"pnl":total_pnl,"trades":total_trades,"low_readiness_pnl":low_pnl},trend=trend,moods=sorted(mood_rows,key=lambda x:x["pnl"],reverse=True),best_mood=best,worst_mood=worst,advice=advice,sample_reliable=len(trend)>=7)
@app.route("/api/goals",methods=["GET","POST"])
def goals():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); c.execute("INSERT INTO goals(title,target,current,unit,due,created_at) VALUES(?,?,?,?,?,?)",(d.get("title"),d.get("target",0),d.get("current",0),d.get("unit",""),d.get("due",""),datetime.now().isoformat())); return jsonify(ok=True)
        return jsonify([rowdict(x) for x in c.execute("SELECT * FROM goals ORDER BY id DESC")])
@app.get("/api/export.csv")
def export_csv():
    with conn() as c: rows=c.execute("SELECT * FROM trades ORDER BY id").fetchall()
    out=io.StringIO(); w=csv.writer(out)
    if rows:
        w.writerow(rows[0].keys())
        for r in rows: w.writerow(list(r))
    else: w.writerow(["No trades"])
    mem=io.BytesIO(("\ufeff"+out.getvalue()).encode("utf-8")); mem.seek(0)
    return send_file(mem,mimetype="text/csv",as_attachment=True,download_name="tradedesk_trades.csv")

@app.get("/api/review-report")
def review_report():
    period=request.args.get("period","month"); symbol=clean_symbol(request.args.get("symbol","")); include_images=request.args.get("images","1") in ("1","true","yes")
    days={"week":7,"month":30,"quarter":90}.get(period,36500); cutoff=(datetime.now()-timedelta(days=days)).isoformat(timespec="seconds")
    sql="SELECT * FROM trades WHERE deleted_at IS NULL AND COALESCE(close_time,open_time,created_at)>=?"; args=[cutoff]
    if symbol: sql+=" AND symbol=?"; args.append(symbol)
    sql+=" ORDER BY COALESCE(close_time,open_time,created_at) DESC"
    with conn() as c:
        rows=[rowdict(x) for x in c.execute(sql,args).fetchall()]
        for trade in rows:
            trade["notes"]=[rowdict(x) for x in c.execute("SELECT category,body,created_at FROM trade_notes WHERE trade_id=? ORDER BY id",(trade["id"],)).fetchall()]
            trade["shots"]=[rowdict(x) for x in c.execute("SELECT filename,caption FROM trade_screenshots WHERE trade_id=? ORDER BY id",(trade["id"],)).fetchall()] if include_images else []
    net=lambda t: to_float(t.get("profit"))+to_float(t.get("commission"))+to_float(t.get("swap")); total=sum(net(t) for t in rows); wins=sum(net(t)>0 for t in rows); losses=sum(net(t)<0 for t in rows)
    cards=f'<div class="cards"><b>Trades<br>{len(rows)}</b><b>Net P/L<br>{total:.2f}</b><b>Win rate<br>{(wins/len(rows)*100 if rows else 0):.1f}%</b><b>W / L<br>{wins} / {losses}</b></div>'
    blocks=[]
    for trade in rows:
        notes="".join(f'<p><strong>{escape(n.get("category") or "Note")}:</strong> {escape(n.get("body") or "")}</p>' for n in trade["notes"])
        images=[]
        for shot in trade["shots"]:
            path=current_storage("screenshots")/secure_filename(Path(shot["filename"]).name)
            if path.is_file():
                mime=mimetypes.guess_type(path.name)[0] or "image/png"; images.append(f'<img src="data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}" alt="Trade chart">')
        blocks.append(f'''<article><header><h2>{escape(trade.get("symbol") or "—")} · {escape(trade.get("side") or "—")}</h2><strong class="{'pos' if net(trade)>=0 else 'neg'}">{net(trade):.2f}</strong></header><div class="meta">{escape(trade.get("close_time") or trade.get("open_time") or "—")} · {escape(trade.get("timeframe") or "—")} · {escape(trade.get("setup") or "No setup")}</div><p>{escape(trade.get("entry_reason") or trade.get("thesis") or "")}</p><p><b>Review:</b> {escape(trade.get("review") or "—")}</p>{notes}<div class="shots">{''.join(images)}</div></article>''')
    auto_print="<script>addEventListener('load',()=>print())</script>" if request.args.get("print")=="1" else ""
    doc=f'''<!doctype html><html dir="rtl"><head><meta charset="utf-8"><title>TradeDesk Review</title><style>body{{font:14px Arial;background:#f4f1ed;color:#24201d;max-width:1000px;margin:auto;padding:28px}}.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}}.cards b,article{{background:white;border:1px solid #d8cabe;border-radius:12px;padding:14px}}article{{margin-top:12px}}header{{display:flex;justify-content:space-between}}h2{{margin:0}}.meta{{color:#786b61;margin:8px 0}}.pos{{color:#17815a}}.neg{{color:#b43e42}}.shots{{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}}img{{width:100%;border-radius:8px}}@media print{{body{{padding:0;background:white}}article{{break-inside:avoid}}}}</style></head><body><h1>TradeDesk Professional Review</h1><p>{escape(period)} · {escape(symbol or 'All symbols')}</p>{cards}{''.join(blocks)}{auto_print}</body></html>'''
    response=Response(doc,mimetype="text/html");response.headers["Content-Disposition"]="attachment; filename=tradedesk-review.html" if request.args.get("download")=="1" else "inline";return response

from intelligence import register_intelligence
register_intelligence(app,conn,rowdict,now_iso,to_float)

if __name__=="__main__":
    app.run(host=os.environ.get("HOST","0.0.0.0"),port=int(os.environ.get("PORT","5050")),debug=False)
