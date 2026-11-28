/* TradeDesk Pro v3 — product layer. Keeps the stable v2 journal/import code and
   adds customizable dashboards, analysis workspaces, accounts, replay and tools. */
Object.assign(state,{
  accounts:[],advanced:null,reviews:[],noTradeDays:[],challenges:[],journalRows:[],
  activeAccount:localStorage.getItem("td-account")||"",journalView:"all",notes:[],activeNote:null
});

const scoped=url=>{
  if(!state.activeAccount)return url;
  const join=url.includes("?")?"&":"?";
  return `${url}${join}account_id=${encodeURIComponent(state.activeAccount)}`;
};
const pct=value=>`${number(value)}%`;
const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
const formatDate=value=>value?String(value).replace("T"," ").slice(0,16):"—";
const empty=message=>`<div class="empty-state">${message}</div>`;
const scoreCard=(label,value,hint,cls="")=>`<article class="score-card"><span>${label}</span><b class="${cls}">${value}</b><small>${hint}</small></article>`;
const progress=(value,max=100)=>`<div class="progress-track"><i style="width:${clamp(Math.abs(nval(value))*100/(max||100),0,100)}%"></i></div>`;

function accountOptions(selected=""){
  return state.accounts.map(a=>`<option value="${a.id}" ${String(a.id)===String(selected)?"selected":""}>${esc(a.name)} · ${esc(a.currency)}</option>`).join("");
}

/* ---------- Modern navigation and modal helpers ---------- */
const baseShowPage=window.showPage;
window.showPage=id=>{
  baseShowPage(id);
  history.replaceState(null,"",`#${id}`);
  $("#sidebar")?.classList.remove("mobile-open");
  if(id==="backtest")loadBacktestRuns();
  if(id==="notes")loadNotes();
  if(id==="tools")loadTools();
  if(id==="accounts")loadAccountWorkspace();
};
$("#menuToggle").onclick=()=>$("#sidebar").classList.toggle("mobile-open");
$("#sidebarCollapse").onclick=()=>{document.body.classList.toggle("sidebar-mini");localStorage.setItem("td-sidebar-mini",document.body.classList.contains("sidebar-mini")?"1":"0")};
if(localStorage.getItem("td-sidebar-mini")==="1")document.body.classList.add("sidebar-mini");

window.closeFormDialog=()=>$("#formDialog").classList.remove("open");
function formDialog(title,markup,onSubmit){
  $("#formDialogTitle").textContent=title;$("#formDialogBody").innerHTML=markup;$("#formDialog").classList.add("open");
  const form=$("#formDialogBody form");if(form)form.onsubmit=async event=>{event.preventDefault();const button=form.querySelector("button[type=submit],button:not([type])");if(button)button.disabled=true;try{await onSubmit(Object.fromEntries(new FormData(form)));closeFormDialog()}catch(error){toast(error.message)}finally{if(button)button.disabled=false}};
}
$("#formDialog").onclick=event=>{if(event.target.id==="formDialog")closeFormDialog()};
window.closeImageViewer=()=>$("#imageViewer").classList.remove("open");
$("#imageSizeToggle").onclick=()=>$("#imageViewerImg").classList.toggle("actual-size");
const originalZoom=window.zoomShot;
window.zoomShot=src=>{const viewer=$("#imageViewer"),image=$("#imageViewerImg");if(viewer&&image){image.src=src;image.classList.remove("actual-size");viewer.classList.add("open")}else originalZoom(src)};

const initialTradeMarkup=$("#modal .modalbox").innerHTML;
window.openAdd=()=>{
  $("#modal .modalbox").innerHTML=initialTradeMarkup;
  const select=$("#tradeAccount");if(select)select.innerHTML=accountOptions(state.activeAccount||state.accounts.find(a=>a.is_default)?.id);
  const form=$("#tradeForm");form.onsubmit=async event=>{
    event.preventDefault();const data=Object.fromEntries(new FormData(form));
    for(const field of ["open_time","close_time"])if(data[field])data[field]=new Date(data[field]).toISOString();
    data.source="manual";await api("/api/trades",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    closeModal();toast("معامله با موفقیت ثبت شد");await refresh();
  };
  $("#modal").classList.add("open");
};

const originalDetail=window.detail;
window.detail=async id=>{
  await originalDetail(id);
  const trade=state.trades.find(x=>x.id===id)||state.journalRows.find(x=>x.id===id);
  const head=$("#modal .modalhead");if(!head||!trade)return;
  const actions=document.createElement("div");actions.className="trade-actions detail-actions";
  actions.innerHTML=`<button class="outline" onclick="toggleBookmark(${id},${trade.bookmarked?0:1})">${trade.bookmarked?"★ حذف نشان":"☆ نشان‌کردن"}</button><button class="dangerbtn" onclick="trashTrade(${id})">انتقال به سطل</button><button class="iconbtn" onclick="closeModal()">×</button>`;
  head.querySelector("button[onclick='closeModal()']")?.remove();head.appendChild(actions);
};

/* ---------- Journal rows, bookmarks and trash ---------- */
window.tradeRows=rows=>{
  if(!rows.length)return empty(state.journalView==="trash"?"سطل زباله خالی است.":"هنوز معامله‌ای ثبت نشده است.");
  return rows.map(t=>{
    const net=nval(t.profit)+nval(t.commission)+nval(t.swap),[icon,type]=symbolMeta(t.symbol);
    const context=[t.setup,t.session,t.emotion_before,t.execution_grade].filter(Boolean);
    const trashActions=t.deleted_at?`<button class="outline" onclick="event.stopPropagation();restoreTrade(${t.id})">بازیابی</button><button class="dangerbtn" onclick="event.stopPropagation();deleteTradeForever(${t.id})">حذف قطعی</button>`:`<button class="textbtn bookmark ${t.bookmarked?"active":""}" onclick="event.stopPropagation();toggleBookmark(${t.id},${t.bookmarked?0:1})">${t.bookmarked?"★":"☆"}</button><button class="outline" onclick="event.stopPropagation();detail(${t.id})">جزئیات</button>`;
    return `<article class="trade-row" onclick="${t.deleted_at?"":"detail("+t.id+")"}"><span class="symbol-icon ${type}">${icon}</span><div class="trade-symbol"><b>${esc(t.symbol)}</b><small class="${String(t.side).includes("BUY")?"pos":"neg"}">${esc(t.side||"—")} · ${esc(t.timeframe||"—")}</small></div><div class="trade-meta"><b>${formatDate(t.close_time||t.open_time)}</b><small>${esc(t.setup||"بدون ستاپ")} · ${esc(t.session||"بدون سشن")}</small></div><div class="trade-context">${context.map(x=>`<span class="chip">${esc(x)}</span>`).join("")||`<span class="chip">نیازمند بازبینی</span>`}</div><div class="trade-pnl ${net>=0?"pos":"neg"}">${money(net)}<small>${t.risk_amount?number(net/nval(t.risk_amount))+"R":"—"}</small></div><div class="trade-actions">${trashActions}</div></article>`;
  }).join("");
};

async function loadJournalView(){
  const query=encodeURIComponent($("#search").value),setup=encodeURIComponent($("#setupFilter").value);
  let url=`/api/trades?q=${query}&setup=${setup}`;
  if(state.activeAccount)url+=`&account_id=${encodeURIComponent(state.activeAccount)}`;
  if(state.journalView==="bookmarked")url+="&bookmarked=1";
  if(state.journalView==="trash")url+="&trash=1";
  state.journalRows=await api(url);$("#allTrades").innerHTML=tradeRows(state.journalRows);
  const pnl=state.journalRows.reduce((sum,t)=>sum+nval(t.profit)+nval(t.commission)+nval(t.swap),0);
  $("#journalSummary").innerHTML=`<span>${number(state.journalRows.length)} رکورد</span><span class="${pnl>=0?"pos":"neg"}">${money(pnl)} نتیجه خالص</span><span>${number(new Set(state.journalRows.map(t=>t.symbol)).size)} نماد</span>`;
}
$("#search").oninput=loadJournalView;$("#setupFilter").onchange=loadJournalView;
$$('[data-journal-view]').forEach(button=>button.onclick=()=>{state.journalView=button.dataset.journalView;$$('[data-journal-view]').forEach(x=>x.classList.toggle("active",x===button));loadJournalView()});
window.toggleBookmark=async(id,value)=>{await api(`/api/trades/${id}`,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({bookmarked:value})});toast(value?"معامله نشان شد":"نشان معامله حذف شد");await refresh();await loadJournalView()};
window.trashTrade=async id=>{if(!confirm("معامله به سطل زباله منتقل شود؟"))return;await api(`/api/trades/${id}/trash`,{method:"POST"});closeModal();toast("به سطل زباله منتقل شد");await refresh();await loadJournalView()};
window.restoreTrade=async id=>{await api(`/api/trades/${id}/restore`,{method:"POST"});toast("معامله بازیابی شد");await refresh();state.journalView="trash";await loadJournalView()};
window.deleteTradeForever=async id=>{if(!confirm("حذف قطعی است و تصاویر مرتبط نیز پاک می‌شوند. ادامه می‌دهی؟"))return;await api(`/api/trades/${id}`,{method:"DELETE"});toast("معامله برای همیشه حذف شد");await loadJournalView()};

$("#noTradeButton").onclick=()=>formDialog("ثبت روز بدون معامله",`<form class="form"><label>تاریخ<input type="date" name="day" value="${new Date().toISOString().slice(0,10)}" required></label><label>دلیل<select name="reason"><option>طبق برنامه استراحت</option><option>ستاپ معتبر نبود</option><option>خبر پرریسک</option><option>آمادگی ذهنی پایین</option><option>شرایط بازار نامناسب</option><option>تعهد شخصی</option></select></label><label>درس یا مشاهده<textarea name="lesson" rows="4"></textarea></label><button class="primary" type="submit">ثبت روز</button></form>`,async data=>{await api("/api/no-trade-days",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("روز بدون معامله ثبت شد");await refresh()});
window.deleteNoTradeDay=async day=>{await api(`/api/no-trade-days/${encodeURIComponent(day)}`,{method:"DELETE"});await refresh()};

/* ---------- Dashboard personalization ---------- */
const widgetLabels={net:"سود خالص",winrate:"نرخ برد",profitFactor:"ضریب سود",expectancy:"امید ریاضی",averageR:"Average R",drawdown:"افت سرمایه",equity:"منحنی سرمایه",process:"کیفیت فرآیند",recent:"معاملات اخیر",challenge:"Prop Challenge"};
function applyWidgetPreferences(){
  const hidden=new Set(JSON.parse(localStorage.getItem("td-hidden-widgets")||"[]"));
  $$("[data-widget]").forEach(node=>node.hidden=hidden.has(node.dataset.widget));
  for(const container of $$(".dashboard-sortable")){
    const order=JSON.parse(localStorage.getItem(`td-order-${container.id}`)||"[]");
    order.forEach(name=>{const node=container.querySelector(`[data-widget="${name}"]`);if(node)container.appendChild(node)});
  }
}
function renderWidgetToggles(){const hidden=new Set(JSON.parse(localStorage.getItem("td-hidden-widgets")||"[]"));$("#widgetToggles").innerHTML=Object.entries(widgetLabels).map(([key,label])=>`<label><input type="checkbox" data-widget-toggle="${key}" ${hidden.has(key)?"":"checked"}>${label}</label>`).join("");$$('[data-widget-toggle]').forEach(input=>input.onchange=()=>{const next=new Set(JSON.parse(localStorage.getItem("td-hidden-widgets")||"[]"));input.checked?next.delete(input.dataset.widgetToggle):next.add(input.dataset.widgetToggle);localStorage.setItem("td-hidden-widgets",JSON.stringify([...next]));applyWidgetPreferences()})}
$("#customizeDashboard").onclick=()=>{$("#dashboardCustomizer").hidden=!$("#dashboardCustomizer").hidden;renderWidgetToggles()};
$("#resetDashboard").onclick=()=>{["td-hidden-widgets","td-order-kpiGrid","td-order-dashboardGrid","td-order-secondaryGrid"].forEach(x=>localStorage.removeItem(x));location.reload()};
for(const container of $$(".dashboard-sortable")){
  let dragged=null;
  container.addEventListener("dragstart",event=>{dragged=event.target.closest("[data-widget]");dragged?.classList.add("dragging")});
  container.addEventListener("dragover",event=>{event.preventDefault();const target=event.target.closest("[data-widget]");if(target&&target!==dragged)target.classList.add("drop-target")});
  container.addEventListener("dragleave",event=>event.target.closest("[data-widget]")?.classList.remove("drop-target"));
  container.addEventListener("drop",event=>{event.preventDefault();const target=event.target.closest("[data-widget]");if(dragged&&target&&target!==dragged){const rect=target.getBoundingClientRect();const after=event.clientX<rect.left+rect.width/2;container.insertBefore(dragged,after?target.nextSibling:target);localStorage.setItem(`td-order-${container.id}`,JSON.stringify([...container.querySelectorAll("[data-widget]")].map(x=>x.dataset.widget)))}$$('.drop-target').forEach(x=>x.classList.remove('drop-target'))});
  container.addEventListener("dragend",()=>{dragged?.classList.remove("dragging");dragged=null});
}

/* ---------- Advanced analytics ---------- */
function richStats(rows){
  if(!rows?.length)return empty("برای این تحلیل داده کافی نیست.");
  const max=Math.max(1,...rows.map(x=>Math.abs(nval(x.pnl))));
  return `<div class="stat-table">${rows.slice(0,12).map((x,index)=>`<div class="metricline"><span><b>${index+1}. ${esc(x.name)}</b><small>${number(x.n)} معامله · WR ${number(x.wr)}%</small></span><span><b class="${nval(x.pnl)>=0?"pos":"neg"}">${money(x.pnl)}</b>${progress(x.pnl,max)}</span></div>`).join("")}</div>`;
}
function renderAdvanced(data){
  state.advanced=data;$("#recoveryFactor").textContent=number(data.equity.recovery_factor);
  $("#sampleConfidence").textContent=data.insights.sample_reliable?"نمونه آماری قابل اتکا":"نمونه اولیه؛ کمتر از ۳۰ معامله";
  $("#setupStats").innerHTML=richStats(data.rankings.setups);$("#symbolStats").innerHTML=richStats(data.rankings.symbols);
  $("#sessionStats").innerHTML=richStats(data.rankings.sessions);$("#timeframeStats").innerHTML=richStats(data.rankings.timeframes);
  $("#emotionStats").innerHTML=richStats(data.psychology.emotions);$("#mistakeStats").innerHTML=richStats(data.psychology.mistakes);
  $("#executionCards").innerHTML=scoreCard("امتیاز اجرا",pct(data.execution.score),"بر اساس Gradeهای ثبت‌شده")+scoreCard("پایبندی پلن",pct(data.execution.plan_adherence),"معاملات منطبق با پلن")+scoreCard("بهره‌وری R:R",pct(data.execution.rr_efficiency),"R واقعی نسبت به برنامه")+scoreCard("Capture Ratio",pct(data.execution.mfe_capture),"سهم برداشت‌شده از MFE");
  $("#excursionAnalysis").innerHTML=metric("میانگین MFE",money(data.execution.avg_mfe))+metric("میانگین MAE",money(data.execution.avg_mae))+metric("خروج‌های دستی/زودهنگام",number(data.execution.premature_exits))+metric("MFE Capture",pct(data.execution.mfe_capture));
  const executionWarnings=[];if(data.execution.plan_adherence<80)executionWarnings.push({severity:"high",title:"پایبندی به پلن زیر ۸۰٪ است."});if(data.execution.mfe_capture<45)executionWarnings.push({severity:"medium",title:"بخش بزرگی از حرکت مطلوب بازار برداشت نمی‌شود."});if(!executionWarnings.length)executionWarnings.push({severity:"info",title:"کیفیت اجرای ثبت‌شده در محدوده سالم است."});$("#executionGuide").innerHTML=renderInsights(executionWarnings);
  $("#psychologyCards").innerHTML=scoreCard("خطاهای ثبت‌شده",number(data.psychology.mistake_count),"برای اصلاح فرآیند")+scoreCard("نتیجه معاملات خطادار",money(data.psychology.mistake_cost),"هزینه/سود همراه خطا",data.psychology.mistake_cost<0?"neg":"pos")+scoreCard("Shaky Hands",pct(data.psychology.shaky_hands_index),"نسبت خروج‌های دستی")+scoreCard("بدون خطاها",money(data.insights.without_mistakes),"سناریوی فرضی","pos");
  $("#riskCards").innerHTML=scoreCard("ریسک متوسط",pct(data.risk.average_risk_percent),"درصد بالانس در هر معامله")+scoreCard("Survival Score",pct(data.risk.survival_score),"شاخص تصمیم‌یار، نه تضمین")+scoreCard("بیشترین باخت پیاپی",number(data.risk.max_loss_streak),"معامله")+scoreCard("هزینه‌ها",money(data.risk.costs),"کمیسیون و سواپ");
  $("#survivalPanel").innerHTML=metric("امتیاز بقا",pct(data.risk.survival_score))+progress(data.risk.survival_score)+metric("معامله تا افت نظری ۲۰٪",data.risk.trades_to_20pct_drawdown||"—")+metric("بیشترین افت",money(data.equity.max_drawdown))+metric("Recovery Factor",number(data.equity.recovery_factor));
  $("#trueCostPanel").innerHTML=metric("کل کمیسیون و سواپ",money(data.risk.costs))+metric("اثر هزینه بر سود ناخالص",pct(data.risk.cost_impact))+`<div class="callout">اگر اثر هزینه بالاست، تعداد معاملات، اسپرد و نگهداری شبانه را جداگانه بازبینی کن.</div>`;
  $("#whatIfCards").innerHTML=scoreCard("نتیجه واقعی",money(data.overview.net),"خط مبنا",data.overview.net>=0?"pos":"neg")+scoreCard("بدون ۱۰٪ بدترین‌ها",money(data.insights.without_worst_10_percent),"سناریوی کنترل Tail Risk","pos")+scoreCard("بدون خطاهای ثبت‌شده",money(data.insights.without_mistakes),"سناریوی انضباط کامل","pos")+scoreCard("Pareto سود",pct(data.insights.pareto_profit_share),"سهم ۲۰٪ منابع برتر");
  $("#paretoPanel").innerHTML=metric("سهم منابع برتر",pct(data.insights.pareto_profit_share))+progress(data.insights.pareto_profit_share)+`<div class="callout">این عدد تمرکز سود روی چند نماد یا ستاپ برتر را نشان می‌دهد.</div>`;
  $("#comboPanel").innerHTML=metric("بهترین ستاپ فعلی",esc(data.insights.best_combo))+metric("بهترین نماد",esc(data.rankings.symbols[0]?.name||"—"))+metric("بهترین سشن",esc(data.rankings.sessions[0]?.name||"—"));
  const heat=[...(data.rankings.weekdays||[]),...(data.rankings.hours||[])].slice(0,24);const heatMax=Math.max(1,...heat.map(x=>Math.abs(x.pnl)));$("#timeHeatmap").innerHTML=heat.map(x=>`<div class="heat-cell" style="--heat:${Math.round(Math.abs(x.pnl)/heatMax*22)}%"><b>${esc(x.name)}</b><small class="${x.pnl>=0?"pos":"neg"}">${money(x.pnl)} · ${number(x.n)}</small></div>`).join("")||empty("داده زمانی کافی نیست.");
}
$$('[data-analysis-tab]').forEach(button=>button.onclick=()=>{$$('[data-analysis-tab]').forEach(x=>x.classList.toggle("active",x===button));$$('[data-analysis-panel]').forEach(x=>x.classList.toggle("show",x.dataset.analysisPanel===button.dataset.analysisTab))});

/* ---------- Accounts and prop challenges ---------- */
function renderAccounts(){
  $("#accountSelector").innerHTML=`<option value="">همه حساب‌ها</option>`+accountOptions(state.activeAccount);$("#tradeAccount").innerHTML=accountOptions(state.activeAccount);
  const active=state.accounts.find(x=>String(x.id)===String(state.activeAccount))||state.accounts[0];if(active){$("#accountCompactName").textContent=active.name;$("#accountCompactMeta").textContent=`${number(active.trade_count)} معامله · ${money(active.pnl)}`;$("#accountAvatar").textContent=active.name.slice(0,1).toUpperCase()}
  $("#accountCards").innerHTML=state.accounts.map(a=>`<article class="account-card" style="--account-color:${esc(a.color)}"><div class="account-card-head"><div><h3>${esc(a.name)}</h3><small>${esc(a.broker||"بدون بروکر")} · ${esc(a.currency)}</small></div>${a.is_default?'<span class="tag">پیش‌فرض</span>':""}</div><div class="account-metrics"><div><small>نتیجه خالص</small><b class="${a.pnl>=0?"pos":"neg"}">${money(a.pnl)}</b></div><div><small>معاملات</small><b>${number(a.trade_count)}</b></div></div></article>`).join("")||empty("حسابی تعریف نشده است.");
}
async function loadAccountWorkspace(){
  const [comparison,challenges]=await Promise.all([api("/api/account-comparison"),api("/api/prop-challenges")]);state.challenges=challenges;
  $("#accountComparison").innerHTML=richStats(comparison.map(x=>({name:x.name,n:x.trades,pnl:x.net,wr:x.win_rate,pf:0})));
  renderChallenges(challenges);
}
function renderChallenges(rows){
  const markup=rows.length?rows.map(x=>`<div class="challenge-card"><span class="status ${x.status}">${x.status}</span><b>${esc(x.name)}</b><small>${number(x.trade_count)} معامله · ${money(x.net)}</small>${metric("پیشرفت هدف",pct(x.profit_progress))}${progress(x.profit_progress)}${metric("بدترین روز",money(x.worst_day))}${metric("افت فعلی",money(x.max_drawdown))}</div>`).join(""):empty("هنوز چالش پراپی ثبت نشده است.");
  $("#challengeList").innerHTML=markup;$("#challengeWidget").innerHTML=rows[0]?`<div class="challenge-card"><span class="status ${rows[0].status}">${rows[0].status}</span><b>${esc(rows[0].name)}</b>${metric("نتیجه",money(rows[0].net),rows[0].net>=0?"pos":"neg")}${metric("پیشرفت",pct(rows[0].profit_progress))}${progress(rows[0].profit_progress)}</div>`:"هنوز چالشی تعریف نشده است.";
}
$("#accountSelector").onchange=async event=>{state.activeAccount=event.target.value;localStorage.setItem("td-account",state.activeAccount);await refresh()};
$("#addAccountButton").onclick=()=>formDialog("حساب جدید",`<form class="form two"><label class="full">نام حساب<input name="name" required></label><label>بروکر<input name="broker"></label><label>ارز<select name="currency"><option>USD</option><option>EUR</option><option>GBP</option><option>USC</option></select></label><label>بالانس اولیه<input name="initial_balance" type="number" step="any"></label><label>رنگ<input name="color" type="color" value="#35d6a3"></label><label class="full"><span><input name="is_default" type="checkbox" value="1" style="width:auto"> حساب پیش‌فرض</span></label><button class="primary full" type="submit">ساخت حساب</button></form>`,async data=>{data.is_default=Boolean(data.is_default);await api("/api/accounts",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("حساب ساخته شد");await refresh()});
$("#addChallengeButton").onclick=()=>formDialog("چالش پراپ جدید",`<form class="form two"><label class="full">نام چالش<input name="name" required></label><label class="full">حساب<select name="account_id">${accountOptions(state.activeAccount)}</select></label><label>بالانس اولیه<input name="initial_balance" type="number" required></label><label>هدف سود<input name="profit_target" type="number" required></label><label>حد ضرر روزانه<input name="max_daily_loss" type="number"></label><label>حداکثر افت کل<input name="max_total_drawdown" type="number"></label><label>شروع<input name="start_date" type="date"></label><label>پایان<input name="end_date" type="date"></label><button class="primary full" type="submit">ساخت چالش</button></form>`,async data=>{await api("/api/prop-challenges",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("چالش ساخته شد");await refresh();await loadAccountWorkspace()});

/* ---------- Reviews, notes and voice ---------- */
function renderReviews(){
  const latest=state.reviews[0];$("#latestReadiness").textContent=`آمادگی امروز: ${latest?number(latest.readiness)+"/5":"—"}`;
  $("#reviewHistory").innerHTML=state.reviews.length?state.reviews.slice(0,14).map(x=>`<div class="metricline"><span><b>${esc(x.day)}</b><small>${esc(x.mood||"—")} · ${esc(x.lesson||"")}</small></span><b>${number(x.readiness)}/5</b></div>`).join(""):empty("هنوز ارزیابی روزانه‌ای ثبت نشده است.");
  $("#noTradeList").innerHTML=state.noTradeDays.length?state.noTradeDays.map(x=>`<div class="metricline"><span><b>${esc(x.day)}</b><small>${esc(x.reason)} · ${esc(x.lesson||"")}</small></span><button class="dangerbtn" onclick="deleteNoTradeDay('${esc(x.day)}')">حذف</button></div>`).join(""):empty("روز بدون معامله‌ای ثبت نشده است.");
}
$("#reviewForm").onsubmit=async event=>{event.preventDefault();await api("/api/review",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(Object.fromEntries(new FormData(event.target)))});toast("ارزیابی روزانه ذخیره شد");await refresh()};
$("#addChecklist").onclick=()=>formDialog("قانون جدید چک‌لیست",`<form class="form"><label>قانون<input name="title" required placeholder="مثلاً خبر پرریسک در ۳۰ دقیقه آینده نیست"></label><button class="primary" type="submit">افزودن</button></form>`,async data=>{await api("/api/checklist",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});await refresh()});

async function loadNotes(){state.notes=await api("/api/notes");renderNotesList();await loadVoiceNotes()}
function renderNotesList(filter=""){
  const rows=state.notes.filter(x=>(x.title+" "+x.body+" "+x.category).toLowerCase().includes(filter.toLowerCase()));
  $("#notesList").innerHTML=rows.length?rows.map(x=>`<div class="note-item ${state.activeNote?.id===x.id?"active":""}" data-note-id="${x.id}"><b>${x.pinned?"★ ":""}${esc(x.title)}</b><small>${esc(x.category)} · ${formatDate(x.updated_at||x.created_at)}</small></div>`).join(""):empty("یادداشتی پیدا نشد.");
  $$('[data-note-id]').forEach(node=>node.onclick=()=>selectNote(Number(node.dataset.noteId)));
}
function selectNote(id){state.activeNote=state.notes.find(x=>x.id===id)||null;const form=$("#noteEditorForm");if(!state.activeNote)return;form.elements.id.value=state.activeNote.id;form.elements.title.value=state.activeNote.title;form.elements.category.value=state.activeNote.category||"General";form.elements.pinned.checked=Boolean(state.activeNote.pinned);form.elements.body.value=state.activeNote.body||"";renderNotesList($("#noteSearch").value)}
$("#newNoteButton").onclick=()=>{state.activeNote=null;$("#noteEditorForm").reset();$("#noteEditorForm").elements.id.value="";renderNotesList()};
$("#noteSearch").oninput=event=>renderNotesList(event.target.value);
$("#noteEditorForm").onsubmit=async event=>{event.preventDefault();const data=Object.fromEntries(new FormData(event.target));data.pinned=event.target.elements.pinned.checked;const id=data.id;delete data.id;await api(id?`/api/notes/${id}`:"/api/notes",{method:id?"PATCH":"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("یادداشت ذخیره شد");await loadNotes()};
$("#deleteNote").onclick=async()=>{const id=$("#noteEditorForm").elements.id.value;if(!id||!confirm("یادداشت حذف شود؟"))return;await api(`/api/notes/${id}`,{method:"DELETE"});state.activeNote=null;$("#noteEditorForm").reset();await loadNotes()};

let recorder=null,recordedChunks=[],recordStarted=0,recordTimer=null;
$("#recordVoice").onclick=async()=>{
  if(recorder?.state==="recording"){recorder.stop();return}
  try{
    const stream=await navigator.mediaDevices.getUserMedia({audio:true});recordedChunks=[];recorder=new MediaRecorder(stream);recordStarted=Date.now();
    recorder.ondataavailable=event=>{if(event.data.size)recordedChunks.push(event.data)};
    recorder.onstop=async()=>{clearInterval(recordTimer);stream.getTracks().forEach(track=>track.stop());$("#recordVoice").classList.remove("recording");$("#recordVoice").textContent="● شروع ضبط";const blob=new Blob(recordedChunks,{type:recorder.mimeType||"audio/webm"}),form=new FormData();form.append("file",blob,"voice.webm");form.append("title",state.activeNote?.title||"Voice note");form.append("duration",String((Date.now()-recordStarted)/1000));await api("/api/voice",{method:"POST",body:form});toast("ویس ذخیره شد");await loadVoiceNotes()};
    recorder.start();$("#recordVoice").classList.add("recording");$("#recordVoice").textContent="■ پایان ضبط";recordTimer=setInterval(()=>{$("#recordingTime").textContent=new Date(Date.now()-recordStarted).toISOString().slice(14,19)},500);
  }catch(error){toast("دسترسی میکروفن ممکن نیست؛ روی HTTPS یا localhost اجرا کن.")}
};
async function loadVoiceNotes(){const rows=await api("/api/voice");$("#voiceList").innerHTML=rows.length?rows.map(x=>`<div class="voice-item"><audio controls preload="none" src="/voice/${encodeURIComponent(x.filename)}"></audio><small>${esc(x.title)} · ${formatDate(x.created_at)}</small><button class="dangerbtn" onclick="deleteVoice(${x.id})">×</button></div>`).join(""):""}
window.deleteVoice=async id=>{await api(`/api/voice/${id}`,{method:"DELETE"});await loadVoiceNotes()};

/* ---------- Trader tools ---------- */
const sessions=[{name:"Sydney",start:21,end:6},{name:"Tokyo",start:0,end:9},{name:"London",start:8,end:17},{name:"New York",start:13,end:22}];
function sessionOpen(hour,start,end){return start<end?hour>=start&&hour<end:hour>=start||hour<end}
function renderSessionClock(){const now=new Date(),hour=now.getUTCHours()+now.getUTCMinutes()/60;$("#sessionClock").innerHTML=sessions.map(s=>{const open=sessionOpen(hour,s.start,s.end);return `<div class="session-item ${open?"open":""}"><b>${s.name}</b><small>${open?"● باز":"○ بسته"} · ${String(s.start).padStart(2,"0")}:00–${String(s.end).padStart(2,"0")}:00 UTC</small></div>`}).join("");const open=sessions.filter(s=>sessionOpen(hour,s.start,s.end)).map(s=>s.name);$("#marketStatus").textContent=open.length?open.join(" + "):"بازارها بسته"}
async function loadTools(){renderSessionClock();const rows=await api("/api/economic-events");$("#economicEvents").innerHTML=rows.length?rows.map(x=>`<div class="metricline"><span><b>${esc(x.currency)} · ${esc(x.title)}</b><small>${formatDate(x.event_time)} · ${esc(x.impact)}</small></span><button class="dangerbtn" onclick="deleteEconomicEvent(${x.id})">×</button></div>`).join(""):empty("رویدادی ثبت نشده است.");const latest=new Map();state.trades.forEach(t=>{if(!latest.has(t.symbol))latest.set(t.symbol,t)});$("#marketWatch").innerHTML=[...latest.values()].slice(0,10).map(t=>`<div class="metricline"><span>${symbolMeta(t.symbol)[0]} <b>${esc(t.symbol)}</b><small>${formatDate(t.close_time||t.open_time)}</small></span><b>${number(t.exit||t.entry)}</b></div>`).join("")||empty("با ثبت معامله، آخرین قیمت‌های ژورنال اینجا دیده می‌شوند.")}
$("#addEventButton").onclick=()=>formDialog("رویداد اقتصادی",`<form class="form two"><label class="full">عنوان<input name="title" required></label><label>زمان<input name="event_time" type="datetime-local" required></label><label>ارز<input name="currency" placeholder="USD"></label><label>اهمیت<select name="impact"><option>low</option><option selected>medium</option><option>high</option></select></label><label class="full">یادداشت<textarea name="note"></textarea></label><button class="primary full" type="submit">ثبت رویداد</button></form>`,async data=>{await api("/api/economic-events",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("رویداد ثبت شد");await loadTools()});
window.deleteEconomicEvent=async id=>{await api(`/api/economic-events/${id}`,{method:"DELETE"});await loadTools()};
$("#createCoachLink").onclick=async()=>{const result=await api("/api/coach-links",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({days:7})});$("#coachLinkResult").innerHTML=`<div class="coach-link">${esc(result.url)}</div><button class="outline" id="copyCoachLink">کپی لینک</button>`;$("#copyCoachLink").onclick=async()=>{await navigator.clipboard.writeText(result.url);toast("لینک کپی شد")}};

/* ---------- Candle replay ---------- */
const replay={run:null,index:0,position:null,timer:null};
function parseCsvCandles(text){
  const lines=text.replace(/^\uFEFF/,"").trim().split(/\r?\n/).filter(Boolean);if(lines.length<2)return[];const delimiter=lines[0].includes("\t")?"\t":lines[0].includes(";")?";":",";const headers=lines[0].split(delimiter).map(x=>x.trim().toLowerCase().replace(/[<> _-]/g,""));
  const pick=(row,names)=>{const index=headers.findIndex(h=>names.includes(h));return index>=0?row[index]:""};
  return lines.slice(1).map((line,index)=>{const row=line.split(delimiter).map(x=>x.trim().replace(/^"|"$/g,"")),date=pick(row,["date"]),clock=pick(row,["time"]),timestamp=pick(row,["datetime","timestamp"])||(date&&clock?`${date.replace(/\./g,"-")} ${clock}`:clock||date||String(index));return{time:timestamp,open:Number(pick(row,["open","o"])),high:Number(pick(row,["high","h"])),low:Number(pick(row,["low","l"])),close:Number(pick(row,["close","c"])),volume:Number(pick(row,["tickvol","tickvolume","volume","vol"])||0)}}).filter(x=>[x.open,x.high,x.low,x.close].every(Number.isFinite));
}
$("#backtestFile").onchange=async event=>{
  const file=event.target.files[0];if(!file)return;
  const candles=parseCsvCandles(await file.text()),form=$("#backtestForm"),match=file.name.match(/^(.+?)_(M1|M2|M3|M4|M5|M6|M10|M12|M15|M20|M30|H1|H2|H3|H4|H6|H8|H12|D1|W1|MN1)_/i);
  if(match){form.elements.symbol.value=match[1];const timeframe=[...form.elements.timeframe.options].find(option=>option.value.toUpperCase()===match[2].toUpperCase());if(timeframe)form.elements.timeframe.value=timeframe.value;if(!form.elements.name.value)form.elements.name.value=`${match[1]} ${match[2].toUpperCase()} Replay`}
  const hint=$("#backtestFile").parentElement.querySelector("small");
  if(candles.length){hint.textContent=`${number(candles.length)} کندل شناسایی شد · ${candles[0].time} تا ${candles.at(-1).time}`;hint.className="pos"}else{hint.textContent="ستون‌های معتبر کندل در فایل شناسایی نشد.";hint.className="neg"}
};
$("#backtestForm").onsubmit=async event=>{event.preventDefault();const formData=Object.fromEntries(new FormData(event.target)),file=$("#backtestFile").files[0];if(!file)return;const candles=parseCsvCandles(await file.text());if(candles.length<20){toast("فایل باید حداقل ۲۰ کندل معتبر داشته باشد.");return}formData.candles=candles;const result=await api("/api/backtests",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(formData)});toast(`${number(result.candles)} کندل آماده شد`);await openBacktest(result.id);await loadBacktestRuns()};
$("#newBacktest").onclick=()=>{$("#backtestSetup").hidden=false;$("#backtestSetup").scrollIntoView({behavior:"smooth"})};
async function loadBacktestRuns(){const rows=await api("/api/backtests");$("#backtestRuns").innerHTML=rows.length?rows.map(x=>`<div class="metricline"><span><b>${esc(x.name)}</b><small>${esc(x.symbol)} · ${esc(x.timeframe)} · ${number(x.trade_count)} معامله</small></span><span><b class="${x.pnl>=0?"pos":"neg"}">${money(x.pnl)}</b><button class="outline" onclick="openBacktest(${x.id})">بازکردن</button><button class="dangerbtn" onclick="deleteBacktest(${x.id})">حذف</button></span></div>`).join(""):empty("هنوز اجرای بک‌تستی ساخته نشده است.")}
window.openBacktest=async id=>{clearInterval(replay.timer);replay.run=await api(`/api/backtests/${id}`);replay.index=Math.min(50,replay.run.candles.length-1);replay.position=null;$("#backtestSetup").hidden=true;$("#replayWorkspace").hidden=false;$("#replayTitle").textContent=replay.run.name;$("#replayMeta").textContent=`${replay.run.symbol} · ${replay.run.timeframe} · ${number(replay.run.candles.length)} candles`;renderReplay();$("#replayWorkspace").scrollIntoView({behavior:"smooth"})};
window.deleteBacktest=async id=>{if(!confirm("اجرای بک‌تست و معاملات شبیه‌سازی‌شده حذف شوند؟"))return;await api(`/api/backtests/${id}`,{method:"DELETE"});if(replay.run?.id===id){replay.run=null;$("#replayWorkspace").hidden=true}await loadBacktestRuns()};
function drawReplay(){const canvas=$("#replayChart");if(!canvas||!replay.run)return;const rect=canvas.getBoundingClientRect(),dpr=Math.min(devicePixelRatio||1,2),width=Math.max(320,Math.floor(rect.width)),height=Math.max(260,Math.floor(rect.height));canvas.width=width*dpr;canvas.height=height*dpr;const ctx=canvas.getContext("2d");ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,width,height);const start=Math.max(0,replay.index-79),items=replay.run.candles.slice(start,replay.index+1);if(!items.length)return;const min=Math.min(...items.map(x=>x.low)),max=Math.max(...items.map(x=>x.high)),range=max-min||1,pad=24,xStep=(width-pad*2)/Math.max(1,items.length),body=Math.max(2,xStep*.58),y=value=>pad+(max-value)/range*(height-pad*2);ctx.strokeStyle=getComputedStyle(document.documentElement).getPropertyValue("--line");ctx.lineWidth=1;for(let i=0;i<5;i++){const yy=pad+i*(height-pad*2)/4;ctx.beginPath();ctx.moveTo(0,yy);ctx.lineTo(width,yy);ctx.stroke()}items.forEach((c,i)=>{const x=pad+i*xStep+xStep/2,up=c.close>=c.open,color=up?"#36dda9":"#ff6d82";ctx.strokeStyle=color;ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(x,y(c.high));ctx.lineTo(x,y(c.low));ctx.stroke();ctx.fillRect(x-body/2,Math.min(y(c.open),y(c.close)),body,Math.max(1,Math.abs(y(c.close)-y(c.open))))});if(replay.position&&replay.position.entry_index>=start){const x=pad+(replay.position.entry_index-start)*xStep+xStep/2;ctx.strokeStyle="#f7b955";ctx.setLineDash([5,4]);ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,height);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle="#f7b955";ctx.fillText(replay.position.side,x+5,18)}}
function renderReplay(){if(!replay.run)return;const candle=replay.run.candles[replay.index];$("#replayIndex").textContent=`${number(replay.index+1)} / ${number(replay.run.candles.length)}`;$("#replayBalance").textContent=money(replay.run.balance);const openPnl=replay.position?(candle.close-replay.position.entry)*(replay.position.side==="BUY"?1:-1)*replay.position.volume:0;$("#replayPnl").textContent=money(openPnl);$("#replayPnl").className=openPnl>=0?"pos":"neg";$("#replayPositionState").textContent=replay.position?`${replay.position.side} @ ${number(replay.position.entry)}`:"بدون پوزیشن";$("#replayClose").disabled=!replay.position;$("#replayBuy").disabled=Boolean(replay.position);$("#replaySell").disabled=Boolean(replay.position);$("#replayTrades").innerHTML=replay.run.trades.length?replay.run.trades.map(x=>`<div class="metricline"><span>${x.side} · ${number(x.entry)} → ${number(x.exit)}</span><b class="${x.profit>=0?"pos":"neg"}">${money(x.profit)}</b></div>`).join(""):empty("هنوز معامله‌ای در این اجرا بسته نشده است.");requestAnimationFrame(drawReplay)}
function replayStep(direction=1){if(!replay.run)return;replay.index=clamp(replay.index+direction,0,replay.run.candles.length-1);renderReplay();if(replay.index===replay.run.candles.length-1&&replay.timer){clearInterval(replay.timer);replay.timer=null;$("#replayPlay").textContent="▶ پخش"}}
$("#replayStep").onclick=()=>replayStep(1);$("#replayStepBack").onclick=()=>replayStep(-1);$("#replayReset").onclick=()=>{clearInterval(replay.timer);replay.timer=null;replay.index=Math.min(50,replay.run.candles.length-1);replay.position=null;renderReplay()};
$("#replayPlay").onclick=()=>{if(replay.timer){clearInterval(replay.timer);replay.timer=null;$("#replayPlay").textContent="▶ پخش"}else{replay.timer=setInterval(()=>replayStep(1),Number($("#replaySpeed").value));$("#replayPlay").textContent="Ⅱ مکث"}};
function openReplayPosition(side){if(!replay.run||replay.position)return;const candle=replay.run.candles[replay.index];replay.position={side,entry_index:replay.index,entry:candle.close,volume:Math.max(.01,nval($("#replayVolume").value)||1),setup:$("#replaySetupName").value||"Replay"};renderReplay()}
$("#replayBuy").onclick=()=>openReplayPosition("BUY");$("#replaySell").onclick=()=>openReplayPosition("SELL");
$("#replayClose").onclick=async()=>{if(!replay.position||replay.index<=replay.position.entry_index){toast("حداقل یک کندل جلو برو.");return}const candle=replay.run.candles[replay.index],payload={...replay.position,exit_index:replay.index,exit:candle.close};await api(`/api/backtests/${replay.run.id}/trades`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});replay.position=null;await openBacktest(replay.run.id)};
$("#convertBacktest").onclick=async()=>{if(!replay.run)return;const result=await api(`/api/backtests/${replay.run.id}/convert`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({account_id:state.activeAccount||null})});toast(`${number(result.imported)} معامله به ژورنال اضافه شد`);await refresh()};
if("ResizeObserver" in window)new ResizeObserver(()=>{if(replay.run&&!$("#replayWorkspace").hidden)drawReplay()}).observe($("#replayChart"));

/* ---------- Enhanced refresh ---------- */
window.refresh=async function(){
  try{
    const [summary,trades,analytics,advanced,goals,checklist,playbooks,accounts,reviews,noTradeDays,challenges]=await Promise.all([
      api(scoped("/api/summary")),api(scoped("/api/trades")),api(scoped("/api/analytics")),api(scoped("/api/analytics/advanced")),api("/api/goals"),api("/api/checklist"),api("/api/playbooks"),api("/api/accounts"),api("/api/review"),api("/api/no-trade-days"),api("/api/prop-challenges")
    ]);
    Object.assign(state,{trades,analytics,advanced,accounts,reviews,noTradeDays,challenges,journalRows:trades});
    $("#net").textContent=money(summary.net);$("#net").className=summary.net>=0?"pos":"neg";$("#wr").textContent=pct(summary.winrate);$("#pf").textContent=number(summary.pf);$("#exp").textContent=money(summary.expectancy);$("#wins").textContent=`${number(summary.wins)} معامله سودده`;$("#avgR").textContent=number(summary.average_r)+"R";$("#drawdown").textContent=money(summary.max_drawdown);$("#planScore").textContent=pct(summary.plan_adherence);$("#processRing").style.setProperty("--score",summary.plan_adherence);
    $("#recent").innerHTML=tradeRows(trades.slice(0,6));$("#allTrades").innerHTML=tradeRows(trades);$("#journalCountBadge").textContent=number(trades.length);drawEquity(trades);
    $("#sqn").textContent=number(analytics.ratios.sqn);$("#sharpe").textContent=number(analytics.ratios.sharpe);$("#sortino").textContent=number(analytics.ratios.sortino);$("#calendarGrid").innerHTML=renderCalendar(analytics.days);$("#insights").innerHTML=renderInsights(analytics.insights);$("#behaviorBrief").innerHTML=renderInsights(analytics.insights.slice(0,2));renderAdvanced(advanced);
    $("#checklist").innerHTML=checklist.map(x=>`<label class="metricline checklist-item"><span>□ ${esc(x.title)}</span><input type="checkbox"></label>`).join("");$("#goalsList").innerHTML=goals.map(x=>`<div class="goalitem"><b>${esc(x.title)}</b><small>${number(x.current)} / ${number(x.target)} ${esc(x.unit||"")} · ${esc(x.due||"—")}</small>${progress(x.current,x.target)}</div>`).join("");$("#playbookList").innerHTML=playbooks.map(x=>`<div class="playbook"><b>${esc(x.name)}</b><p>${esc(x.description)}</p><ul>${x.rules.map(rule=>`<li>${esc(rule)}</li>`).join("")}</ul></div>`).join("");
    renderAccounts();renderReviews();renderChallenges(challenges);await loadJournalView();const health=await api("/api/health"),status=`متصل · ${number(health.trades)} معامله`;$("#health").textContent=status;$("#sideHealth").textContent=status;applyPreferences();applyWidgetPreferences();renderSessionClock();
  }catch(error){console.error(error);toast("خطا در دریافت اطلاعات")}
};

/* ---------- PWA and startup ---------- */
let installPrompt=null;window.addEventListener("beforeinstallprompt",event=>{event.preventDefault();installPrompt=event;$("#installApp").hidden=false});$("#installApp").onclick=async()=>{if(!installPrompt)return;installPrompt.prompt();await installPrompt.userChoice;installPrompt=null;$("#installApp").hidden=true};
if("serviceWorker" in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("/static/sw.js").catch(()=>{}));
setInterval(renderSessionClock,60000);
const route=location.hash.slice(1);if(route&&document.getElementById(route))showPage(route);
applyWidgetPreferences();refresh();
