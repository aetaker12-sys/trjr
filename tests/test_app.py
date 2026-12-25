import base64
import csv
import importlib
import os
import tempfile
import unittest
import io
import json
import uuid
from unittest import mock
from pypdf import PdfWriter


_temp_data = tempfile.TemporaryDirectory()
_temp_mt5 = tempfile.TemporaryDirectory()
os.environ.update({
    "TRADEDESK_ENV": "production",
    "TRADEDESK_AUTH_ENABLED": "true",
    "TRADEDESK_MULTIUSER_ENABLED": "false",
    "TRADEDESK_ALLOW_REGISTRATION": "false",
    "TRADEDESK_DATA_DIR": _temp_data.name,
    "TRADEDESK_MT5_DROP": _temp_mt5.name,
    "TRADEDESK_USERNAME": "test-user",
    "TRADEDESK_PASSWORD": "test-password",
    "TRADEDESK_API_TOKEN": "test-api-token",
})
application = importlib.import_module("app")


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.client = application.app.test_client()

    @staticmethod
    def basic_header(username="test-user", password="test-password"):
        value = base64.b64encode(f"{username}:{password}".encode()).decode()
        return {"Authorization": f"Basic {value}"}

    def test_healthcheck_is_public(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"status": "ok"})

    def test_private_routes_require_authentication(self):
        landing = self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        response = self.client.get("/app")
        self.assertEqual(response.status_code, 401)
        self.assertIn("Basic", response.headers["WWW-Authenticate"])

    def test_basic_auth_opens_application(self):
        response = self.client.get("/app", headers=self.basic_header())
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"TradeDesk Pro", response.data)
        self.assertIn(b'data-design-system="field-ledger"', response.data)
        self.assertIn(b'/static/field-ledger.css?v=325', response.data)

    def test_authentication_can_be_disabled(self):
        original = application.AUTH_ENABLED
        application.AUTH_ENABLED = False
        try:
            response = self.client.get("/")
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"TradeDesk Pro", response.data)
        finally:
            application.AUTH_ENABLED = original

    def test_api_token_is_supported(self):
        response = self.client.get("/api/summary", headers={"X-API-Key": "test-api-token"})
        self.assertEqual(response.status_code, 200)

    def test_same_host_https_origin_is_accepted_behind_proxy(self):
        headers={**self.basic_header(),"Origin":"https://localhost"}
        response=self.client.post("/api/checklist",headers=headers,json={"title":"Proxy origin test"})
        self.assertEqual(response.status_code,200)

    def test_foreign_origin_is_rejected(self):
        headers={**self.basic_header(),"Origin":"https://attacker.example","Sec-Fetch-Site":"cross-site"}
        response=self.client.post("/api/checklist",headers=headers,json={"title":"Blocked"})
        self.assertEqual(response.status_code,403)
        self.assertEqual(response.json["error"],"cross-origin request rejected")

    def test_browser_same_origin_metadata_is_accepted(self):
        headers={**self.basic_header(),"Origin":"https://proxy-rewritten.invalid","Sec-Fetch-Site":"same-origin"}
        response=self.client.post("/api/checklist",headers=headers,json={"title":"Browser metadata test"})
        self.assertEqual(response.status_code,200)

    def test_combined_login_and_registration_screen(self):
        original=(application.MULTIUSER_ENABLED,application.ALLOW_REGISTRATION)
        application.MULTIUSER_ENABLED=True; application.ALLOW_REGISTRATION=True
        try:
            response=self.client.get("/login")
            self.assertEqual(response.status_code,200)
            self.assertIn(b'action="/login"',response.data)
            self.assertIn(b'action="/register"',response.data)
            self.assertIn(b"auth-forest",response.data)
        finally:
            application.MULTIUSER_ENABLED,application.ALLOW_REGISTRATION=original

    def test_admin_panel_lists_users_without_exposing_secrets(self):
        original=(application.MULTIUSER_ENABLED,application.ALLOW_REGISTRATION,application.REGISTRATION_CODE,application.app.secret_key)
        application.MULTIUSER_ENABLED=True; application.ALLOW_REGISTRATION=True; application.REGISTRATION_CODE=""; application.app.secret_key="test-admin-session-secret"
        try:
            suffix=uuid.uuid4().hex[:8]
            member=application.app.test_client()
            registered=member.post("/register",data={
              "username":"member"+suffix,"display_name":"Test Member","email":f"member-{suffix}@example.com",
              "password":"strong-password-123","confirmation":"strong-password-123"
            })
            self.assertEqual(registered.status_code,302)
            self.assertEqual(member.get("/admin").status_code,403)
            self.assertEqual(member.get("/api/admin/users").status_code,403)

            admin=application.app.test_client()
            logged_in=admin.post("/login",data={"username":"test-user","password":"test-password"})
            self.assertEqual(logged_in.status_code,302)
            self.assertEqual(admin.get("/admin").status_code,200)
            response=admin.get("/api/admin/users")
            self.assertEqual(response.status_code,200)
            users=response.json["users"]
            created=next(user for user in users if user["username"]=="member"+suffix)
            self.assertEqual(created["email"],f"member-{suffix}@example.com")
            self.assertEqual(created["display_name"],"Test Member")
            self.assertTrue(created["registration_ip"])
            serialized=json.dumps(response.json)
            self.assertNotIn("password_hash",serialized)
            self.assertNotIn("api_key",serialized)
            self.assertNotIn("data_key",serialized)
        finally:
            application.MULTIUSER_ENABLED,application.ALLOW_REGISTRATION,application.REGISTRATION_CODE,application.app.secret_key=original

    def test_multiuser_registration_isolates_data_and_websync_keys(self):
        original=(application.MULTIUSER_ENABLED,application.ALLOW_REGISTRATION,application.REGISTRATION_CODE,application.app.secret_key)
        application.MULTIUSER_ENABLED=True; application.ALLOW_REGISTRATION=True; application.REGISTRATION_CODE=""; application.app.secret_key="test-session-secret"
        try:
            suffix=uuid.uuid4().hex[:8]
            first=application.app.test_client(); second=application.app.test_client()
            for client,name in ((first,"alice"+suffix),(second,"bob"+suffix)):
                response=client.post("/register",data={"username":name,"password":"strong-password-123","confirmation":"strong-password-123"})
                self.assertEqual(response.status_code,302)
            first_key=first.get("/api/profile").json["api_key"]
            second_key=second.get("/api/profile").json["api_key"]
            self.assertNotEqual(first_key,second_key)
            mt_identity={"account_login":"8100"+suffix,"account_server":"Broker-Demo","account_company":"Example Broker","account_name":"Demo Hunter","account_currency":"USD","account_balance":10250,"account_equity":10270,"account_leverage":100}
            payload={"ticket":"web-"+suffix,"position_id":"pos-"+suffix,"symbol":"XAUUSD","side":"BUY","profit":25,"commission":-1,"swap":0,"trade_status":"Closed",**mt_identity}
            self.assertEqual(first.post("/api/mt5/deal",json=payload).status_code,200)
            self.assertEqual(first.post("/api/mt5/deal",json=payload).status_code,200)
            self.assertEqual(len(first.get("/api/trades").json),1)
            self.assertEqual(second.get("/api/trades").json,[])
            detected=[row for row in first.get("/api/accounts").json if row["mt_login"]==mt_identity["account_login"]]
            self.assertEqual(len(detected),1)
            self.assertEqual(first.get("/api/trades").json[0]["account_id"],detected[0]["id"])
            api_client=application.app.test_client()
            self.assertEqual(api_client.get("/api/trades",headers={"X-API-Key":first_key}).status_code,200)
            self.assertEqual(api_client.post("/api/mt5/auth-check",headers={"X-API-Key":first_key}).status_code,200)
            self.assertEqual(api_client.post("/api/mt5/auth-check",headers={"X-API-Key":"wrong-key"}).status_code,401)
            screenshot=base64.b64encode(b"\x89PNG\r\n\x1a\nwebsync-test").decode()
            uploaded=api_client.post("/api/mt5/screenshot",headers={"X-API-Key":first_key},json={"position_id":"pos-"+suffix,"timeframe":"M5","image_base64":screenshot,**mt_identity})
            self.assertEqual(uploaded.status_code,200)
            self.assertEqual(len(first.get(f"/api/trades/{first.get('/api/trades').json[0]['id']}/screenshots").json),1)
            expert_download=first.get("/downloads/TradeDeskPro_WebSync.ex5")
            self.assertEqual(expert_download.status_code,200)
            self.assertIn("attachment",expert_download.headers.get("Content-Disposition",""))
            expert_download.close()
        finally:
            application.MULTIUSER_ENABLED,application.ALLOW_REGISTRATION,application.REGISTRATION_CODE,application.app.secret_key=original

    def test_online_replay_fetches_provider_candles(self):
        original=application.TWELVE_DATA_API_KEY; application.TWELVE_DATA_API_KEY="test-key"
        values=[]
        for index in range(40):
            price=2000+index
            values.append({"datetime":f"2026-10-01 00:{index:02d}:00","open":str(price),"high":str(price+2),"low":str(price-1),"close":str(price+1),"volume":"100"})
        response=mock.MagicMock(); response.__enter__.return_value.read.return_value=json.dumps({"status":"ok","values":values}).encode()
        try:
            with mock.patch.object(application.urllib.request,"urlopen",return_value=response):
                created=self.client.post("/api/backtests/online",headers=self.basic_header(),json={"name":"Online gold","symbol":"XAUUSD","timeframe":"M5","outputsize":500})
            self.assertEqual(created.status_code,200)
            self.assertEqual(created.json["candles"],40)
            run=self.client.get(f"/api/backtests/{created.json['id']}",headers=self.basic_header()).json
            self.assertEqual(run["data_source"],"Online Market Data")
        finally:
            application.TWELVE_DATA_API_KEY=original

    def test_mt5_sync_imports_automatic_performance_metrics(self):
        manifest = os.path.join(_temp_mt5.name, "history.csv")
        row = {
            "ticket": "auto-metrics-1", "position_id": "991", "symbol": "XAUUSD",
            "timeframe": "M5", "side": "BUY", "volume": "0.10",
            "open_time": "2026-11-27 10:00:00", "close_time": "2026-11-27 10:45:00",
            "entry": "3500", "exit": "3510", "sl": "3495", "tp": "3515",
            "profit": "100", "commission": "-2", "swap": "0",
            "balance_before": "10000", "balance_after": "10098",
            "risk_amount": "50", "risk_percent": "0.5", "margin_used": "875",
            "rr_planned": "3", "duration_minutes": "45", "mfe": "130", "mae": "25",
            "setup": "", "session": "", "source": "MT5", "trade_status": "Closed",
            "screenshot": "position_991_M5_v210_context.png",
        }
        with open(os.path.join(_temp_mt5.name, row["screenshot"]), "wb") as image:
            image.write(b"\x89PNG\r\n\x1a\n")
        with open(manifest, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=row.keys())
            writer.writeheader()
            writer.writerow(row)
        response = self.client.post("/api/mt5/sync", headers=self.basic_header())
        self.assertEqual(response.status_code, 200)
        trades = self.client.get("/api/trades", headers=self.basic_header()).json
        trade = next(item for item in trades if item["ticket"] == "auto-metrics-1")
        self.assertEqual(trade["balance_before"], 10000)
        self.assertEqual(trade["balance_after"], 10098)
        self.assertEqual(trade["risk_amount"], 50)
        self.assertEqual(trade["margin_used"], 875)
        self.assertEqual(trade["mfe"], 130)
        self.assertEqual(trade["mae"], 25)
        screenshots = self.client.get(
            f"/api/trades/{trade['id']}/screenshots", headers=self.basic_header()).json
        self.assertEqual(len(screenshots), 1)
        deleted = self.client.delete(
            f"/api/screenshots/{screenshots[0]['id']}", headers=self.basic_header())
        self.assertEqual(deleted.status_code, 200)
        self.client.post("/api/mt5/sync", headers=self.basic_header())
        screenshots = self.client.get(
            f"/api/trades/{trade['id']}/screenshots", headers=self.basic_header()).json
        self.assertEqual(screenshots, [])

    def test_cross_origin_write_is_rejected(self):
        headers = self.basic_header() | {"Origin": "https://attacker.example"}
        response = self.client.post("/api/checklist", json={"title": "bad"}, headers=headers)
        self.assertEqual(response.status_code, 403)

    def test_security_headers_are_present(self):
        response = self.client.get("/api/summary", headers=self.basic_header())
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_statement_import_preview_commit_audit_and_undo(self):
        payload=("Ticket,Symbol,Side,Volume,Open Time,Close Time,Open Price,Close Price,Profit,Commission\n"
                 "file-import-1001,EURUSD,BUY,0.20,2026-11-20 10:00:00,2026-11-20 11:00:00,1.10,1.11,200,-4\n").encode()
        preview=self.client.post("/api/imports/preview",data={"file":(io.BytesIO(payload),"statement.csv")},
          content_type="multipart/form-data",headers=self.basic_header())
        self.assertEqual(preview.status_code,200)
        self.assertEqual(preview.json["detected"],1)
        committed=self.client.post("/api/imports",data={"file":(io.BytesIO(payload),"statement.csv")},
          content_type="multipart/form-data",headers=self.basic_header())
        self.assertEqual(committed.status_code,200)
        self.assertEqual(committed.json["imported"],1)
        self.assertEqual(len(committed.json["trade_ids"]),1)
        batch_id=committed.json["batch_id"]
        trades=self.client.get("/api/trades",headers=self.basic_header()).json
        trade=next(item for item in trades if item["ticket"]=="file-import-1001")
        self.assertEqual(committed.json["trade_ids"],[trade["id"]])
        events=self.client.get(f"/api/trades/{trade['id']}/events",headers=self.basic_header()).json
        self.assertEqual(events[0]["event_type"],"import")
        duplicate=self.client.post("/api/imports",data={"file":(io.BytesIO(payload),"statement.csv")},
          content_type="multipart/form-data",headers=self.basic_header())
        self.assertEqual(duplicate.status_code,409)
        undone=self.client.delete(f"/api/imports/{batch_id}",headers=self.basic_header())
        self.assertEqual(undone.status_code,200)
        self.assertEqual(undone.json["removed"],1)

    def test_manual_updates_create_activity_history(self):
        created=self.client.post("/api/trades",json={"ticket":"manual-audit-1","symbol":"XAUUSD","side":"BUY","source":"manual"},headers=self.basic_header())
        self.assertEqual(created.status_code,200)
        tid=created.json["id"]
        updated=self.client.patch(f"/api/trades/{tid}",json={"setup":"Breakout","emotion_before":"Focused"},headers=self.basic_header())
        self.assertEqual(updated.status_code,200)
        events=self.client.get(f"/api/trades/{tid}/events",headers=self.basic_header()).json
        self.assertEqual(len(events),2)
        self.assertEqual(events[0]["event_type"],"review")

    def test_summary_only_pdf_does_not_fabricate_trades(self):
        stream=io.BytesIO()
        writer=PdfWriter()
        writer.add_blank_page(width=300,height=300)
        writer.write(stream)
        stream.seek(0)
        preview=self.client.post("/api/imports/preview",data={"file":(stream,"mobile-report.pdf")},
          content_type="multipart/form-data",headers=self.basic_header())
        self.assertEqual(preview.status_code,200)
        self.assertEqual(preview.json["detected"],0)
        self.assertTrue(preview.json["warnings"])

    def test_mt5_utf16_positions_report_preserves_commission_and_net(self):
        html = """<html><body><table>
        <tr><td>Name:</td><td>Trader</td></tr><tr><td>Company:</td><td>Broker</td></tr>
        <tr><td>Positions</td></tr>
        <tr><th>Time</th><th>Position</th><th>Symbol</th><th>Type</th><th>Volume</th><th>Price</th><th>S/L</th><th>T/P</th><th>Time</th><th>Price</th><th>Commission</th><th>Swap</th><th>Profit</th></tr>
        <tr><td>2026.11.27 10:00:00</td><td>9001</td><td>XAUUSD</td><td>buy</td><td>0.10</td><td>3500</td><td>3490</td><td>3520</td><td>2026.11.27 11:00:00</td><td>3510</td><td>-2.00</td><td>0.00</td><td>100.00</td></tr>
        <tr><td>Deals</td></tr><tr><td>Total Net Profit:</td><td>98.00</td></tr>
        </table></body></html>""".encode("utf-16")
        rows, warnings, metadata = application.parse_import_file("report.html", html)
        self.assertEqual(warnings, [])
        self.assertEqual(metadata["detected_as"], "mt5_report")
        self.assertEqual(len(rows), 1)
        trade, error = application.normalized_import_trade(rows[0], 0, "a" * 64)
        self.assertIsNone(error)
        self.assertEqual(trade["commission"], -2)
        self.assertEqual(trade["profit"] + trade["commission"] + trade["swap"], 98)

    def test_commission_is_deducted_in_summary(self):
        headers = self.basic_header()
        account = self.client.post("/api/accounts", json={"name": "Commission test"}, headers=headers).json
        self.client.post("/api/trades", json={
            "ticket": "commission-net-1", "symbol": "XAUUSD", "side": "BUY",
            "profit": 100, "commission": -2.5, "swap": -0.5,
            "account_id": account["id"], "source": "manual"
        }, headers=headers)
        summary = self.client.get(f"/api/summary?account_id={account['id']}", headers=headers).json
        self.assertEqual(summary["net"], 97)

    def test_new_manual_trade_can_upload_screenshot_immediately(self):
        headers = self.basic_header()
        created = self.client.post("/api/trades", json={
            "ticket": "manual-with-shot-1", "symbol": "XAUUSD", "side": "BUY",
            "profit": 10, "source": "manual"
        }, headers=headers)
        self.assertEqual(created.status_code, 200)
        trade_id = created.json["id"]
        uploaded = self.client.post(f"/api/upload/{trade_id}", data={
            "files": (io.BytesIO(b"\x89PNG\r\n\x1a\ntrade-chart"), "entry-chart.png")
        }, content_type="multipart/form-data", headers=headers)
        self.assertEqual(uploaded.status_code, 200)
        self.assertEqual(len(uploaded.json["files"]), 1)
        shots = self.client.get(f"/api/trades/{trade_id}/screenshots", headers=headers).json
        self.assertEqual(len(shots), 1)

    def test_checklist_delete_and_psychology_analysis(self):
        headers = self.basic_header()
        self.client.post("/api/checklist", json={"title": "Temporary rule"}, headers=headers)
        items = self.client.get("/api/checklist", headers=headers).json
        item = next(row for row in items if row["title"] == "Temporary rule")
        self.assertEqual(self.client.delete(f"/api/checklist/{item['id']}", headers=headers).status_code, 200)
        self.assertNotIn(item["id"], [row["id"] for row in self.client.get("/api/checklist", headers=headers).json])
        self.client.post("/api/review", json={
            "day": "2026-11-29", "mood": "Focused", "focus": 4,
            "discipline": 5, "sleep": 4, "energy": 4, "stress": 2
        }, headers=headers)
        analysis = self.client.get("/api/psychology-analysis?days=30", headers=headers)
        self.assertEqual(analysis.status_code, 200)
        self.assertTrue({"summary", "trend", "moods", "advice"}.issubset(analysis.json))

    def test_accounts_scoping_bookmarks_and_soft_trash(self):
        headers = self.basic_header()
        account = self.client.post("/api/accounts", json={
            "name": "Scoped Test Account", "broker": "Demo", "initial_balance": 25000
        }, headers=headers)
        self.assertEqual(account.status_code, 200)
        account_id = account.json["id"]
        trade = self.client.post("/api/trades", json={
            "ticket": "scoped-trade-1", "symbol": "EURUSD", "side": "BUY",
            "profit": 75, "account_id": account_id, "source": "manual"
        }, headers=headers)
        trade_id = trade.json["id"]
        self.client.patch(f"/api/trades/{trade_id}", json={"bookmarked": 1}, headers=headers)
        bookmarked = self.client.get("/api/trades?bookmarked=1", headers=headers).json
        self.assertIn(trade_id, [row["id"] for row in bookmarked])
        scoped = self.client.get(f"/api/summary?account_id={account_id}", headers=headers).json
        self.assertEqual(scoped["net"], 75)
        removed = self.client.post(f"/api/trades/{trade_id}/trash", headers=headers)
        self.assertEqual(removed.status_code, 200)
        self.assertNotIn(trade_id, [row["id"] for row in self.client.get("/api/trades", headers=headers).json])
        self.assertIn(trade_id, [row["id"] for row in self.client.get("/api/trades?trash=1", headers=headers).json])
        self.client.post(f"/api/trades/{trade_id}/restore", headers=headers)

    def test_advanced_analytics_and_no_trade_day(self):
        headers = self.basic_header()
        response = self.client.get("/api/analytics/advanced", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue({"overview", "equity", "execution", "risk", "psychology", "rankings", "insights"}.issubset(response.json))
        saved = self.client.post("/api/no-trade-days", json={
            "day": "2026-11-28", "reason": "High-impact news", "lesson": "Protected capital"
        }, headers=headers)
        self.assertEqual(saved.status_code, 200)
        days = self.client.get("/api/no-trade-days", headers=headers).json
        self.assertTrue(any(row["day"] == "2026-11-28" for row in days))

    def test_professional_notes_and_voice_note(self):
        headers = self.basic_header()
        note = self.client.post("/api/notes", json={
            "title": "Weekly hypothesis", "body": "Wait for confirmation", "category": "Review", "pinned": True
        }, headers=headers)
        self.assertEqual(note.status_code, 200)
        note_id = note.json["id"]
        updated = self.client.patch(f"/api/notes/{note_id}", json={"body": "Updated lesson"}, headers=headers)
        self.assertEqual(updated.status_code, 200)
        notes = self.client.get("/api/notes", headers=headers).json
        self.assertEqual(next(row for row in notes if row["id"] == note_id)["body"], "Updated lesson")
        voice = self.client.post("/api/voice", data={
            "title": "Post trade thought", "file": (io.BytesIO(b"RIFFtest-audio"), "note.wav")
        }, content_type="multipart/form-data", headers=headers)
        self.assertEqual(voice.status_code, 200)
        self.assertIn(voice.json["id"], [row["id"] for row in self.client.get("/api/voice", headers=headers).json])

    def test_candle_replay_can_convert_to_journal(self):
        headers = self.basic_header()
        candles = [{
            "time": f"2026-11-28 10:{index:02d}", "open": 100 + index,
            "high": 101.5 + index, "low": 99.5 + index, "close": 101 + index, "volume": 10
        } for index in range(20)]
        run = self.client.post("/api/backtests", json={
            "name": "Replay API test", "symbol": "XAUUSD", "timeframe": "M5", "candles": candles
        }, headers=headers)
        self.assertEqual(run.status_code, 200)
        run_id = run.json["id"]
        simulated = self.client.post(f"/api/backtests/{run_id}/trades", json={
            "side": "BUY", "entry_index": 2, "exit_index": 6, "volume": 1
        }, headers=headers)
        self.assertEqual(simulated.status_code, 200)
        converted = self.client.post(f"/api/backtests/{run_id}/convert", json={}, headers=headers)
        self.assertEqual(converted.json["imported"], 1)
        trades = self.client.get("/api/trades", headers=headers).json
        self.assertTrue(any(row["source"] == "Backtest" and row["ticket"].startswith(f"BT-{run_id}-") for row in trades))

    def test_prop_challenge_and_public_coach_report(self):
        headers = self.basic_header()
        accounts = self.client.get("/api/accounts", headers=headers).json
        challenge = self.client.post("/api/prop-challenges", json={
            "name": "Evaluation Test", "account_id": accounts[0]["id"], "initial_balance": 10000,
            "profit_target": 1000, "max_daily_loss": 500, "max_total_drawdown": 1000
        }, headers=headers)
        self.assertEqual(challenge.status_code, 200)
        self.assertIn(challenge.json["id"], [row["id"] for row in self.client.get("/api/prop-challenges", headers=headers).json])
        link = self.client.post("/api/coach-links", json={"days": 3}, headers=headers)
        self.assertEqual(link.status_code, 200)
        path = "/share/" + link.json["url"].rsplit("/", 1)[-1]
        public = self.client.get(path)
        self.assertEqual(public.status_code, 200)
        self.assertIn(b"TradeDesk", public.data)

    def test_remember_me_creates_a_persistent_session_cookie(self):
        original=(application.MULTIUSER_ENABLED,application.app.secret_key)
        application.MULTIUSER_ENABLED=True; application.app.secret_key="remember-me-test-secret"
        try:
            remembered=application.app.test_client().post("/login",data={
              "username":"test-user","password":"test-password","remember":"1"
            })
            session_cookie=remembered.headers.getlist("Set-Cookie")[0]
            self.assertEqual(remembered.status_code,302)
            self.assertIn("Expires=",session_cookie)
            self.assertIn("HttpOnly",session_cookie)
            self.assertIn("SameSite=Lax",session_cookie)
            temporary=application.app.test_client().post("/login",data={
              "username":"test-user","password":"test-password"
            })
            self.assertNotIn("Expires=",temporary.headers.getlist("Set-Cookie")[0])
        finally:
            application.MULTIUSER_ENABLED,application.app.secret_key=original

    def test_trader_intelligence_coach_specs_and_strategy_versions(self):
        headers=self.basic_header(); suffix=uuid.uuid4().hex[:8]
        for index,profit in enumerate((-25,-12,-8,18,24,31,17,22)):
            saved=self.client.post("/api/trades",headers=headers,json={
              "ticket":f"intel-{suffix}-{index}","symbol":"XAUUSD","side":"BUY",
              "setup":"London Pullback","session":"London","profit":profit,
              "commission":-1,"swap":0,"risk_percent":1,"open_time":f"2026-12-01 10:{index:02d}:00",
              "close_time":f"2026-12-01 10:{index+1:02d}:00","source":"manual"
            })
            self.assertEqual(saved.status_code,200)
        intelligence=self.client.get("/api/intelligence",headers=headers)
        self.assertEqual(intelligence.status_code,200)
        self.assertEqual(intelligence.json["monte_carlo"]["runs"],500)
        self.assertIn("win_rate_ci",intelligence.json["confidence"]["overall"])
        self.assertIn("checks",intelligence.json["data_quality"])
        context=self.client.get("/api/assistant/context",headers=headers)
        self.assertEqual(context.json["scope"],"read-only historical journal analysis")
        coach=self.client.post("/api/ai-coach",headers=headers,json={"question":"ریسک و افت حسابم چطور است؟"})
        self.assertEqual(coach.status_code,200)
        self.assertIn("answer",coach.json)

        spec=self.client.post("/api/instrument-specs",headers=headers,json={
          "symbol":"XAUUSD","asset_class":"Metal","contract_size":100,"tick_size":.01,"tick_value":1
        })
        self.assertEqual(spec.status_code,200)
        self.assertTrue(any(row["symbol"]=="XAUUSD" for row in self.client.get("/api/instrument-specs",headers=headers).json))
        self.assertTrue(any(row["symbol"]=="XAUUSD" for row in self.client.get("/api/assistant/context",headers=headers).json["instrument_specs"]))
        playbook=self.client.post("/api/playbooks",headers=headers,json={
          "name":"Versioned "+suffix,"description":"Initial","rules":["Wait for confirmation"]
        })
        self.assertEqual(playbook.status_code,200)
        playbook_id=next(row["id"] for row in self.client.get("/api/playbooks",headers=headers).json if row["name"]=="Versioned "+suffix)
        version=self.client.post("/api/strategy-versions",headers=headers,json={"playbook_id":playbook_id,"description":"Refined rules"})
        self.assertEqual(version.json["version"],1)
        version_id=next(row["id"] for row in self.client.get("/api/strategy-versions",headers=headers).json if row["playbook_id"]==playbook_id)
        linked=self.client.post("/api/trades",headers=headers,json={
          "ticket":"version-linked-"+suffix,"symbol":"EURUSD","profit":5,"strategy_version_id":version_id
        })
        linked_row=next(row for row in self.client.get("/api/trades",headers=headers).json if row["id"]==linked.json["id"])
        self.assertEqual(linked_row["strategy_version_id"],version_id)


if __name__ == "__main__":
    unittest.main()
