from flask import Flask, render_template, request, jsonify, send_file, send_from_directory
from werkzeug.utils import secure_filename
from datetime import datetime, date
from pathlib import Path
import sqlite3, os, csv, io, json, shutil
ROOT=Path(__file__).resolve().parent
DB=ROOT/"data"/"tradedesk_pro.db"
SHOTS=ROOT/"data"/"screenshots"; SHOTS.mkdir(parents=True,exist_ok=True)
MT5_DROP=Path(os.environ.get("TRADEDESK_MT5_DROP", str(Path(os.environ.get("APPDATA", str(Path.home())))/"MetaQuotes"/"Terminal"/"Common"/"Files"/"TradeDeskPro")))
app=Flask(__name__); app.config["MAX_CONTENT_LENGTH"]=30*1024*1024
def conn():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def init():
    with conn() as c:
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
        }.items():
          if name not in existing: c.execute(f"ALTER TABLE trades ADD COLUMN {name} {decl}")
        # Bring forward screenshots saved by earlier versions into the gallery.
        c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) SELECT id,screenshot,'Imported legacy screenshot',COALESCE(created_at,?) FROM trades WHERE COALESCE(screenshot,'')<>'' AND NOT EXISTS (SELECT 1 FROM trade_screenshots s WHERE s.trade_id=trades.id AND s.filename=trades.screenshot)",(datetime.now().isoformat(timespec="seconds"),))
        if not c.execute("SELECT COUNT(*) FROM checklist").fetchone()[0]:
            c.executemany("INSERT INTO checklist(title) VALUES(?)",[
             ("Higher-timeframe bias confirmed",),("Setup matches the trading plan",),
             ("Risk is within predefined limit",),("Entry, invalidation and target are clear",),
             ("No conflicting high-impact news",)])
init()
def rowdict(r): return dict(r)
@app.get("/")
def home(): return render_template("index.html")
@app.get("/api/health")
def health():
    with conn() as c:
        return jsonify(ok=True,trades=c.execute("SELECT COUNT(*) FROM trades").fetchone()[0],
          mt5_trades=c.execute("SELECT COUNT(*) FROM trades WHERE source='MT5'").fetchone()[0], mt5_export_ready=(MT5_DROP/"history.csv").exists())
@app.get("/api/trades")
def get_trades():
    q=request.args.get("q","").strip(); setup=request.args.get("setup",""); symbol=request.args.get("symbol","")
    sql="SELECT * FROM trades WHERE 1=1"; args=[]
    if q: sql+=" AND (symbol LIKE ? OR thesis LIKE ? OR review LIKE ? OR ticket LIKE ? OR tags LIKE ? OR emotion_before LIKE ? OR emotion_after LIKE ?)"; args += [f"%{q}%"]*7
    if setup: sql+=" AND setup=?"; args.append(setup)
    if symbol: sql+=" AND symbol=?"; args.append(symbol)
    sql+=" ORDER BY COALESCE(close_time,open_time,created_at) DESC"
    with conn() as c: return jsonify([rowdict(x) for x in c.execute(sql,args).fetchall()])
@app.post("/api/trades")
def save_trade():
    d=request.get_json(force=True)
    fields=["ticket","position_id","symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","setup","session","tags","thesis","review","emotion_before","emotion_after","mistake","rating","source","market_condition","confidence","plan_followed","risk_percent","rr_planned","duration_minutes","news_context","entry_reason","exit_reason","trade_status","balance_before","balance_after","risk_amount","margin_used","emotion_during","entry_trigger","exit_type","mistake_category","execution_grade","confluence_score","mfe","mae"]
    vals=[]
    for f in fields:
        v=d.get(f)
        if f in ("volume","entry","exit","sl","tp","profit","commission","swap","rating","balance_before","balance_after","risk_amount","margin_used","confluence_score","mfe","mae"):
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
    return jsonify(ok=True,id=trade_id)
@app.patch("/api/trades/<int:tid>")
def update_trade(tid):
    d=request.get_json(force=True); allowed=["setup","session","timeframe","tags","thesis","review","emotion_before","emotion_after","mistake","rating","screenshot","market_condition","confidence","plan_followed","risk_percent","rr_planned","duration_minutes","news_context","entry_reason","exit_reason","trade_status","balance_before","balance_after","risk_amount","margin_used","emotion_during","entry_trigger","exit_type","mistake_category","execution_grade","confluence_score","mfe","mae"]
    sets=[]; vals=[]
    for k in allowed:
        if k in d: sets.append(k+"=?"); vals.append(d[k])
    if not sets: return jsonify(ok=False),400
    vals.append(tid)
    with conn() as c: c.execute(f"UPDATE trades SET {','.join(sets)} WHERE id=?",vals)
    return jsonify(ok=True)
@app.post("/api/mt5/deal")
def mt5_deal():
    d=request.get_json(force=True); d["source"]="MT5"
    if not d.get("ticket"): return jsonify(error="ticket required"),400
    # MT5 deal ticket is unique. Import closed deal data; enrich entry details later via position aggregation.
    return save_trade()

@app.post("/api/mt5/sync")
def mt5_sync():
    """Import the MT5 EA's history.csv and match automatically generated chart shots."""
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
                    exists=c.execute("SELECT id FROM trades WHERE ticket=?",(ticket,)).fetchone()
                    if not exists:
                        fields=["ticket","position_id","symbol","timeframe","side","volume","open_time","close_time","entry","exit","sl","tp","profit","commission","swap","setup","session","source","trade_status"]
                        vals=[ticket,d.get("position_id"),symbol,d.get("timeframe") or "",d.get("side"),d.get("volume") or 0,d.get("open_time"),d.get("close_time"),d.get("entry") or 0,d.get("exit") or 0,d.get("sl") or 0,d.get("tp") or 0,d.get("profit") or 0,d.get("commission") or 0,d.get("swap") or 0,"","", "MT5", "Closed"]
                        c.execute(f"INSERT INTO trades({','.join(fields)},created_at) VALUES({','.join(['?']*len(fields))},?)",vals+[datetime.now().isoformat(timespec="seconds")])
                        trade_id=c.execute("SELECT last_insert_rowid()").fetchone()[0]; imported+=1
                    else:
                        trade_id=exists[0]
                        if (d.get("timeframe") or "").strip(): c.execute("UPDATE trades SET timeframe=? WHERE id=? AND COALESCE(timeframe, '')=''",(d.get("timeframe"),trade_id))
                    shot=(d.get("screenshot") or "").strip()
                    if shot:
                        for shot_name in [x.strip() for x in shot.split(";") if x.strip()]:
                            src=folder/shot_name
                            if src.exists() and src.suffix.lower() in (".png",".jpg",".jpeg",".webp"):
                                target=f"mt5_{trade_id}_{src.name}"
                                dest=SHOTS/target
                                if not dest.exists(): shutil.copy2(src,dest)
                                if not c.execute("SELECT 1 FROM trade_screenshots WHERE trade_id=? AND filename=?",(trade_id,target)).fetchone():
                                    caption="Automatically captured from MT5 historical chart"
                                    if shot_name.endswith("_entry.png"): caption += " · Entry context"
                                    elif shot_name.endswith("_exit.png"): caption += " · Exit context"
                                    c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) VALUES(?,?,?,?)",(trade_id,target,caption,datetime.now().isoformat(timespec="seconds"))); attached+=1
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
        return jsonify(ok=True,id=cur.lastrowid)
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
            f.save(SHOTS/name)
            c.execute("INSERT INTO trade_screenshots(trade_id,filename,caption,created_at) VALUES(?,?,?,?)",
              (tid,name,"",datetime.now().isoformat(timespec="seconds")))
            saved.append(name)
        if saved:
            c.execute("UPDATE trades SET screenshot=? WHERE id=?",(saved[0],tid))
    return jsonify(ok=bool(saved),files=saved)
@app.get("/screenshots/<path:name>")
def screenshot(name):
    safe=secure_filename(Path(name).name)
    target=SHOTS/safe
    if not target.is_file(): return jsonify(error="screenshot not found"),404
    return send_from_directory(SHOTS,safe)
@app.delete("/api/screenshots/<int:sid>")
def delete_screenshot(sid):
    with conn() as c:
        row=c.execute("SELECT id,trade_id,filename FROM trade_screenshots WHERE id=?",(sid,)).fetchone()
        if not row: return jsonify(ok=False,error="screenshot not found"),404
        c.execute("DELETE FROM trade_screenshots WHERE id=?",(sid,))
        c.execute("UPDATE trades SET screenshot=CASE WHEN screenshot=? THEN '' ELSE screenshot END WHERE id=?",(row["filename"],row["trade_id"]))
    target=SHOTS/secure_filename(Path(row["filename"]).name)
    try:
        if target.is_file(): target.unlink()
    except OSError:
        return jsonify(ok=False,error="database entry deleted but file could not be removed"),500
    return jsonify(ok=True)
@app.get("/api/summary")
def summary():
    with conn() as c: rows=c.execute("SELECT profit+commission+swap net FROM trades").fetchall()
    vals=[float(r["net"] or 0) for r in rows]; wins=[x for x in vals if x>0]; losses=[x for x in vals if x<0]
    gp=sum(wins); gl=abs(sum(losses)); net=sum(vals)
    return jsonify(count=len(vals),net=round(net,2),winrate=round(100*len(wins)/len(vals),1) if vals else 0,
      pf=round(gp/gl,2) if gl else (round(gp,2) if gp else 0),expectancy=round(net/len(vals),2) if vals else 0,
      avg_win=round(gp/len(wins),2) if wins else 0,avg_loss=round(gl/len(losses),2) if losses else 0,
      wins=len(wins),losses=len(losses))
@app.get("/api/analytics")
def analytics():
    with conn() as c:
        setups=c.execute("SELECT COALESCE(NULLIF(setup,''),'Unclassified') name,COUNT(*) n,SUM(profit+commission+swap) pnl,AVG(CASE WHEN profit+commission+swap>0 THEN 1.0 ELSE 0.0 END)*100 wr FROM trades GROUP BY name ORDER BY pnl DESC").fetchall()
        symbols=c.execute("SELECT symbol name,COUNT(*) n,SUM(profit+commission+swap) pnl FROM trades GROUP BY symbol ORDER BY pnl DESC").fetchall()
        days=c.execute("SELECT substr(close_time,1,10) day,COUNT(*) n,SUM(profit+commission+swap) pnl FROM trades WHERE close_time IS NOT NULL GROUP BY day ORDER BY day").fetchall()
    return jsonify(setups=[rowdict(x) for x in setups],symbols=[rowdict(x) for x in symbols],days=[rowdict(x) for x in days])
@app.route("/api/checklist",methods=["GET","POST"])
def checklist():
    with conn() as c:
        if request.method=="POST":
            d=request.get_json(force=True); c.execute("INSERT INTO checklist(title) VALUES(?)",(d.get("title","New rule"),)); return jsonify(ok=True)
        return jsonify([rowdict(x) for x in c.execute("SELECT * FROM checklist WHERE active=1")])
@app.route("/api/review",methods=["GET","POST"])
def review():
    if request.method=="POST":
        d=request.get_json(force=True); day=d.get("day") or date.today().isoformat()
        with conn() as c: c.execute("""INSERT INTO daily_reviews VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET mood=excluded.mood,focus=excluded.focus,discipline=excluded.discipline,notes=excluded.notes""",(day,d.get("mood"),d.get("focus"),d.get("discipline"),d.get("notes")))
        return jsonify(ok=True)
    with conn() as c: return jsonify([rowdict(x) for x in c.execute("SELECT * FROM daily_reviews ORDER BY day DESC")])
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
if __name__=="__main__": app.run(host="0.0.0.0",port=5050,debug=False)
