"""Statistical intelligence, risk simulation and read-only coaching for TradeDesk."""
from flask import request, jsonify
from datetime import datetime
import json, math, random, re


def register_intelligence(app, conn, rowdict, now_iso, to_float):
    def quantile(values, q):
        if not values: return 0.0
        data=sorted(values); pos=(len(data)-1)*q; low=int(pos); high=min(low+1,len(data)-1); part=pos-low
        return data[low]*(1-part)+data[high]*part

    def wilson(wins, total):
        if not total: return [0,0]
        z=1.96; p=wins/total; den=1+z*z/total
        center=(p+z*z/(2*total))/den; margin=z*math.sqrt((p*(1-p)+z*z/(4*total))/total)/den
        return [round(max(0,center-margin)*100,1),round(min(1,center+margin)*100,1)]

    def mean_ci(values):
        if not values: return [0,0]
        mean=sum(values)/len(values)
        if len(values)<2: return [round(mean,2),round(mean,2)]
        sd=math.sqrt(sum((x-mean)**2 for x in values)/(len(values)-1)); margin=1.96*sd/math.sqrt(len(values))
        return [round(mean-margin,2),round(mean+margin,2)]

    def reliability(total, ci):
        width=abs(ci[1]-ci[0])
        if total>=100 and width<=20: return "strong"
        if total>=30 and width<=35: return "developing"
        return "preliminary"

    def trade_time(row):
        raw=row.get("close_time") or row.get("open_time") or row.get("created_at")
        try: return datetime.fromisoformat(str(raw).replace("Z","+00:00")).replace(tzinfo=None)
        except (ValueError,TypeError): return None

    def load_rows(account_id=""):
        sql="SELECT *,(profit+commission+swap) net FROM trades WHERE deleted_at IS NULL"; args=[]
        if account_id: sql+=" AND account_id=?"; args.append(account_id)
        sql+=" ORDER BY COALESCE(close_time,open_time,created_at),id"
        with conn() as c: return [rowdict(x) for x in c.execute(sql,args).fetchall()]

    def edge_stats(rows, field="all"):
        groups={"All trades":rows} if field=="all" else {}
        if field!="all":
            for row in rows: groups.setdefault(str(row.get(field) or "Unclassified"),[]).append(row)
        result=[]
        for name,items in groups.items():
            nets=[to_float(x.get("net")) for x in items]; wins=sum(x>0 for x in nets); ci=wilson(wins,len(nets)); avg=sum(nets)/len(nets) if nets else 0
            result.append({"name":name,"trades":len(nets),"win_rate":round(wins*100/len(nets),1) if nets else 0,
              "win_rate_ci":ci,"expectancy":round(avg,2),"expectancy_ci":mean_ci(nets),"net":round(sum(nets),2),
              "reliability":reliability(len(nets),ci),"positive_edge":bool(nets and mean_ci(nets)[0]>0)})
        return sorted(result,key=lambda x:(x["reliability"]=="strong",x["net"]),reverse=True)

    def revenge_episodes(rows):
        episodes=[]
        for index,row in enumerate(rows[:-1]):
            if to_float(row.get("net"))>=0: continue
            base_time=trade_time(row); followers=[]; signals=set(); base_volume=to_float(row.get("volume")); base_risk=to_float(row.get("risk_percent"))
            if not base_time: continue
            for nxt in rows[index+1:]:
                started=trade_time(nxt)
                if not started: continue
                gap=(started-base_time).total_seconds()/60
                if gap<0: continue
                if gap>60: break
                if gap<=15: signals.add("rapid_reentry")
                if base_volume and to_float(nxt.get("volume"))>base_volume*1.25: signals.add("size_escalation")
                if base_risk and to_float(nxt.get("risk_percent"))>base_risk*1.25: signals.add("risk_escalation")
                if not str(nxt.get("setup") or "").strip(): signals.add("missing_setup")
                if str(nxt.get("mistake_category") or "").lower() in ("revenge trade","overtrading","fomo entry"): signals.add("declared_behavior")
                followers.append(nxt)
            if len(followers)>=3: signals.add("trade_burst")
            if len(signals)>=2:
                episodes.append({"trigger_trade_id":row["id"],"time":str(row.get("close_time") or row.get("open_time") or ""),
                  "signals":sorted(signals),"follow_up_trades":len(followers),"cost":round(sum(to_float(x.get("net")) for x in followers),2),
                  "symbols":sorted(set(str(x.get("symbol") or "") for x in followers))})
        return episodes

    def monte_carlo(rows, starting_balance):
        nets=[to_float(x.get("net")) for x in rows]
        if not nets: return {"runs":0,"starting_balance":starting_balance,"bands":[],"drawdown":{},"risk_scenarios":[]}
        rng=random.Random(24601+len(nets)); endings=[]; dds=[]; paths=[]
        for run in range(500):
            sample=[rng.choice(nets) for _ in nets]; equity=peak=0; max_dd=0; points=[]
            for value in sample:
                equity+=value; peak=max(peak,equity); max_dd=max(max_dd,peak-equity); points.append(equity)
            endings.append(equity); dds.append(max_dd); paths.append(points)
        bands=[]
        for idx in sorted(set([0,max(0,len(nets)//4),max(0,len(nets)//2),max(0,len(nets)*3//4),len(nets)-1])):
            vals=[path[idx] for path in paths]; bands.append({"trade":idx+1,"p10":round(quantile(vals,.1),2),"p50":round(quantile(vals,.5),2),"p90":round(quantile(vals,.9),2)})
        scenarios=[]
        avg_risk=sum(to_float(x.get("risk_percent")) for x in rows if to_float(x.get("risk_percent"))>0)/max(1,sum(to_float(x.get("risk_percent"))>0 for x in rows))
        for risk in (.5,1,2):
            factor=risk/(avg_risk or 1); scenario_dd=[x*factor for x in dds]
            scenarios.append({"risk_percent":risk,"median_drawdown":round(quantile(scenario_dd,.5),2),"p95_drawdown":round(quantile(scenario_dd,.95),2),
              "ruin_probability":round(sum(x>=starting_balance*.5 for x in scenario_dd)*100/len(scenario_dd),1)})
        return {"runs":500,"starting_balance":starting_balance,"ending_p10":round(quantile(endings,.1),2),"ending_p50":round(quantile(endings,.5),2),"ending_p90":round(quantile(endings,.9),2),
          "bands":bands,"drawdown":{"median":round(quantile(dds,.5),2),"p95":round(quantile(dds,.95),2),
          "probability_5pct":round(sum(x>=starting_balance*.05 for x in dds)*100/len(dds),1),"probability_10pct":round(sum(x>=starting_balance*.10 for x in dds)*100/len(dds),1),"probability_20pct":round(sum(x>=starting_balance*.20 for x in dds)*100/len(dds),1)},"risk_scenarios":scenarios}

    def quality(rows, c):
        total=len(rows)
        if not total: return {"score":0,"grade":"No data","trades":0,"checks":[]}
        checks=[]
        def check(name,present,weight):
            pct=present*100/total; checks.append({"name":name,"coverage":round(pct,1),"weight":weight}); return pct*weight
        points=check("Commission and swap",sum(x.get("commission") is not None and x.get("swap") is not None for x in rows),.16)
        points+=check("Account balance",sum(to_float(x.get("balance_before"))>0 or to_float(x.get("balance_after"))>0 for x in rows),.18)
        points+=check("Stable ticket",sum(bool(x.get("ticket") or x.get("position_id")) for x in rows),.14)
        points+=check("Trade timestamps",sum(bool(x.get("open_time") and x.get("close_time")) for x in rows),.15)
        points+=check("Setup classification",sum(bool(str(x.get("setup") or "").strip()) for x in rows),.13)
        points+=check("Risk data",sum(to_float(x.get("risk_amount"))>0 or to_float(x.get("risk_percent"))>0 for x in rows),.12)
        shot_ids={x[0] for x in c.execute("SELECT DISTINCT trade_id FROM trade_screenshots").fetchall()}; points+=check("Screenshots",sum(x["id"] in shot_ids for x in rows),.12)
        score=round(points,1); grade="Excellent" if score>=85 else "Good" if score>=70 else "Needs attention" if score>=50 else "Weak"
        return {"score":score,"grade":grade,"trades":total,"checks":checks}

    def true_pnl(rows, c, account_id=""):
        account_ids=sorted(set(int(x["account_id"]) for x in rows if x.get("account_id")))
        if account_id and int(account_id) not in account_ids: account_ids.append(int(account_id))
        result=[]
        for aid in account_ids:
            trades=[x for x in rows if int(x.get("account_id") or 0)==aid]; trade_net=sum(to_float(x.get("net")) for x in trades)
            snaps=c.execute("SELECT * FROM account_snapshots WHERE account_id=? ORDER BY snapshot_time,id",(aid,)).fetchall()
            account=c.execute("SELECT * FROM accounts WHERE id=?",(aid,)).fetchone(); start=end=0; deposits=withdrawals=0
            if len(snaps)>=2:
                start=to_float(snaps[0]["balance"]); end=to_float(snaps[-1]["balance"]); deposits=sum(to_float(x["deposits"]) for x in snaps); withdrawals=sum(to_float(x["withdrawals"]) for x in snaps)
            elif trades:
                start=next((to_float(x.get("balance_before")) for x in trades if to_float(x.get("balance_before"))>0),to_float(account["initial_balance"]) if account else 0)
                end=next((to_float(x.get("balance_after")) for x in reversed(trades) if to_float(x.get("balance_after"))>0),start+trade_net)
            true_value=end-start-deposits+withdrawals if start or end else trade_net; variance=true_value-trade_net
            result.append({"account_id":aid,"account":account["name"] if account else str(aid),"currency":account["currency"] if account else "USD",
              "starting_value":round(start,2),"ending_value":round(end,2),"deposits":round(deposits,2),"withdrawals":round(withdrawals,2),
              "trade_net":round(trade_net,2),"true_pnl":round(true_value,2),"unexplained_variance":round(variance,2),"snapshot_count":len(snaps)})
        return result

    def build(account_id=""):
        rows=load_rows(account_id)
        with conn() as c:
            accounts=c.execute("SELECT * FROM accounts"+(" WHERE id=?" if account_id else ""),([account_id] if account_id else [])).fetchall()
            starting=next((to_float(x["initial_balance"]) for x in accounts if to_float(x["initial_balance"])>0),0) or next((to_float(x.get("balance_before")) for x in rows if to_float(x.get("balance_before"))>0),10000)
            episodes=revenge_episodes(rows); true_values=true_pnl(rows,c,account_id); data_quality=quality(rows,c)
            challenges=[rowdict(x) for x in c.execute("SELECT * FROM prop_challenges WHERE active=1").fetchall()]
            instrument_rows=[rowdict(x) for x in c.execute("SELECT * FROM instrument_specs ORDER BY symbol").fetchall()]
        challenge_guards=[]
        for challenge in challenges:
            relevant=[x for x in rows if int(x.get("account_id") or 0)==int(challenge.get("account_id") or 0)]; net=sum(to_float(x.get("net")) for x in relevant); daily={}; running=peak=max_dd=0
            for row in relevant:
                day=str(row.get("close_time") or row.get("open_time") or "")[:10]; daily[day]=daily.get(day,0)+to_float(row.get("net")); running+=to_float(row.get("net")); peak=max(peak,running); max_dd=max(max_dd,peak-running)
            worst=abs(min(daily.values())) if daily and min(daily.values())<0 else 0
            challenge_guards.append({"id":challenge["id"],"name":challenge["name"],"net":round(net,2),"remaining_target":round(max(0,to_float(challenge.get("profit_target"))-net),2),
              "daily_loss_used":round(worst,2),"daily_loss_remaining":round(max(0,to_float(challenge.get("max_daily_loss"))-worst),2),
              "drawdown_used":round(max_dd,2),"drawdown_remaining":round(max(0,to_float(challenge.get("max_total_drawdown"))-max_dd),2)})
        overall=edge_stats(rows)[0]
        return {"generated_at":now_iso(),"confidence":{"overall":overall,"setups":edge_stats(rows,"setup")[:12],"symbols":edge_stats(rows,"symbol")[:12],"sessions":edge_stats(rows,"session")[:12]},
          "true_pnl":true_values,"revenge":{"episodes":episodes,"count":len(episodes),"cost":round(sum(x["cost"] for x in episodes),2)},
          "monte_carlo":monte_carlo(rows,starting),"data_quality":data_quality,"strategies":edge_stats(rows,"setup")[:20],"prop_guardrails":challenge_guards,
          "instrument_specs":instrument_rows}

    metric_guides={
      "win_rate":{"fa":"درصد معاملات سودده؛ بدون اندازه برد و باخت به‌تنهایی کافی نیست.","en":"Winning-trade percentage; meaningless alone without payoff size."},
      "expectancy":{"fa":"میانگین نتیجه مورد انتظار هر معامله؛ بازه اطمینان باید بالای صفر بماند.","en":"Average expected result per trade; its confidence interval should stay above zero."},
      "profit_factor":{"fa":"سود ناخالص تقسیم بر زیان ناخالص؛ نمونه کوچک می‌تواند آن را اغراق‌آمیز کند.","en":"Gross profit divided by gross loss; small samples can inflate it."},
      "drawdown":{"fa":"افت از قله سرمایه؛ برای تعیین ریسک و بقای حساب استفاده شود.","en":"Decline from an equity peak; use it to calibrate risk and survival."},
      "sqn":{"fa":"کیفیت سیستم نسبت به پراکندگی نتایج؛ به تعداد معامله حساس است.","en":"System quality relative to return dispersion; sensitive to sample size."},
      "mfe":{"fa":"بیشترین سود شناور؛ اختلاف آن با خروج، کیفیت برداشت سود را نشان می‌دهد.","en":"Maximum favorable excursion; the exit gap measures profit capture."},
      "mae":{"fa":"بیشترین زیان شناور؛ برای بررسی جای حد ضرر و کیفیت ورود مفید است.","en":"Maximum adverse excursion; useful for stop placement and entry quality."},
      "true_pnl":{"fa":"تغییر واقعی حساب پس از حذف واریز و برداشت؛ اختلاف آن با معاملات باید توضیح‌پذیر باشد.","en":"Actual account change excluding cash flows; variance versus trade P/L needs explanation."}}

    @app.get("/api/intelligence")
    def intelligence_api(): return jsonify(build(request.args.get("account_id","").strip()))

    @app.get("/api/metric-guides")
    def metric_guides_api(): return jsonify(metric_guides)

    @app.get("/api/assistant/context")
    def assistant_context():
        data=build(request.args.get("account_id","").strip())
        return jsonify({"scope":"read-only historical journal analysis","generated_at":data["generated_at"],"confidence":data["confidence"],
          "true_pnl":data["true_pnl"],"revenge":data["revenge"],"data_quality":data["data_quality"],"strategies":data["strategies"],
          "prop_guardrails":data["prop_guardrails"],"instrument_specs":data["instrument_specs"]})

    @app.post("/api/ai-coach")
    def ai_coach():
        payload=request.get_json(silent=True) or {}; question=str(payload.get("question") or "").strip()[:500]
        if not question: return jsonify(error="question required"),400
        data=build(str(payload.get("account_id") or "")); fa=bool(re.search(r"[\u0600-\u06ff]",question)); q=question.lower(); lines=[]
        if any(x in q for x in ("revenge","انتقام","ضرر")):
            r=data["revenge"]; lines.append((f"{r['count']} اپیزود احتمالی رفتار انتقامی با نتیجه مجموع {r['cost']:.2f} شناسایی شد." if fa else f"Detected {r['count']} likely revenge episodes with a combined {r['cost']:.2f} result."))
        elif any(x in q for x in ("strategy","setup","استراتژی","ستاپ")):
            best=next((x for x in data["strategies"] if x["trades"]>=5),data["strategies"][0] if data["strategies"] else None)
            lines.append((f"فعلاً {best['name']} با {best['trades']} معامله و امید ریاضی {best['expectancy']:.2f} بهترین نمونه ثبت‌شده است؛ سطح اعتبار {best['reliability']} است." if fa and best else f"{best['name']} currently leads with {best['trades']} trades and {best['expectancy']:.2f} expectancy; reliability is {best['reliability']}." if best else ("داده کافی نیست." if fa else "Not enough data.")))
        elif any(x in q for x in ("risk","drawdown","ریسک","افت")):
            mc=data["monte_carlo"]; lines.append((f"در ۵۰۰ شبیه‌سازی، افت میانه {mc.get('drawdown',{}).get('median',0):.2f} و افت صدک ۹۵ برابر {mc.get('drawdown',{}).get('p95',0):.2f} بود." if fa else f"Across 500 simulations, median drawdown was {mc.get('drawdown',{}).get('median',0):.2f} and the 95th percentile was {mc.get('drawdown',{}).get('p95',0):.2f}."))
        else:
            o=data["confidence"]["overall"]; dq=data["data_quality"]; lines.append((f"بررسی {o['trades']} معامله: امید ریاضی {o['expectancy']:.2f} با بازه {o['expectancy_ci'][0]:.2f} تا {o['expectancy_ci'][1]:.2f}. کیفیت داده {dq['score']:.0f} از ۱۰۰ است." if fa else f"Reviewed {o['trades']} trades: expectancy {o['expectancy']:.2f}, interval {o['expectancy_ci'][0]:.2f} to {o['expectancy_ci'][1]:.2f}. Data quality is {dq['score']:.0f}/100."))
        disclaimer="این تحلیل فقط گذشته ژورنال را توضیح می‌دهد و سیگنال یا توصیه سرمایه‌گذاری نیست." if fa else "This explains historical journal data only; it is not a signal or investment advice."
        return jsonify(answer="\n".join(lines+[disclaimer]),evidence={"trades":data["confidence"]["overall"]["trades"],"generated_at":data["generated_at"]})

    @app.route("/api/instrument-specs",methods=["GET","POST"])
    def instrument_specs():
        with conn() as c:
            if request.method=="POST":
                d=request.get_json(force=True); symbol=re.sub(r"[^A-Z0-9._-]","",str(d.get("symbol") or "").upper())[:32]
                if not symbol: return jsonify(error="symbol required"),400
                c.execute("""INSERT INTO instrument_specs(symbol,asset_class,contract_size,tick_size,tick_value,base_currency,quote_currency,updated_at)
                  VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET asset_class=excluded.asset_class,contract_size=excluded.contract_size,
                  tick_size=excluded.tick_size,tick_value=excluded.tick_value,base_currency=excluded.base_currency,quote_currency=excluded.quote_currency,updated_at=excluded.updated_at""",
                  (symbol,d.get("asset_class",""),to_float(d.get("contract_size")) or 1,to_float(d.get("tick_size")),to_float(d.get("tick_value")),d.get("base_currency",""),d.get("quote_currency","USD"),now_iso()))
                return jsonify(ok=True)
            return jsonify([rowdict(x) for x in c.execute("SELECT * FROM instrument_specs ORDER BY symbol").fetchall()])

    @app.route("/api/strategy-versions",methods=["GET","POST"])
    def strategy_versions():
        with conn() as c:
            if request.method=="POST":
                d=request.get_json(force=True); pid=int(d.get("playbook_id") or 0)
                playbook=c.execute("SELECT * FROM playbooks WHERE id=?",(pid,)).fetchone()
                if not playbook: return jsonify(error="playbook not found"),404
                version=(c.execute("SELECT COALESCE(MAX(version),0)+1 FROM strategy_versions WHERE playbook_id=?",(pid,)).fetchone()[0])
                c.execute("INSERT INTO strategy_versions(playbook_id,version,description,rules,valid_from,valid_to,created_at) VALUES(?,?,?,?,?,?,?)",
                  (pid,version,d.get("description",playbook["description"]),json.dumps(d.get("rules",json.loads(playbook["rules"] or "[]")),ensure_ascii=False),d.get("valid_from",""),d.get("valid_to",""),now_iso()))
                return jsonify(ok=True,version=version)
            rows=c.execute("""SELECT v.*,p.name playbook_name FROM strategy_versions v JOIN playbooks p ON p.id=v.playbook_id
              ORDER BY p.name,v.version DESC""").fetchall(); result=[]
            for row in rows:
                item=rowdict(row)
                try: item["rules"]=json.loads(item["rules"] or "[]")
                except json.JSONDecodeError: item["rules"]=[]
                result.append(item)
            return jsonify(result)
