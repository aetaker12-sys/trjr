/* TradeDesk Pro v3 — product layer. Keeps the stable v2 journal/import code and
   adds customizable dashboards, analysis workspaces, accounts, replay and tools. */

window.confirmDialog=message=>new Promise(resolve=>{let host=$("#confirmDialog");if(!host){host=document.createElement("div");host.id="confirmDialog";host.className="modal themed-confirm";host.innerHTML='<div class="modalbox small-dialog"><span class="confirm-mark">◇</span><h2></h2><p></p><div class="confirm-actions"><button class="outline" data-no></button><button class="primary" data-yes></button></div></div>';document.body.appendChild(host)}host.querySelector("h2").textContent=tr("تأیید عملیات","Confirm action");host.querySelector("p").textContent=message;host.querySelector("[data-no]").textContent=tr("انصراف","Cancel");host.querySelector("[data-yes]").textContent=tr("تأیید","Confirm");host.classList.add("open");const done=value=>{host.classList.remove("open");resolve(value)};host.querySelector("[data-no]").onclick=()=>done(false);host.querySelector("[data-yes]").onclick=()=>done(true);host.onclick=event=>{if(event.target===host)done(false)}});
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
  if(history.state?.page!==id)history.pushState({page:id},"",`#${id}`);
  $("#sidebar")?.classList.remove("mobile-open");
  $$("[data-mobile-page]").forEach(button=>button.classList.toggle("active",button.dataset.mobilePage===id));
  const secondaryPages=["tools","analytics","calendar","accounts","imports","notes","backtest","plans"];
  $("#mobileToolsTrigger")?.classList.toggle("active",secondaryPages.includes(id));
  $("#mobileToolsDrawer")?.classList.remove("open");
  if(id==="backtest")loadBacktestRuns();
  if(id==="notes")loadNotes();
  if(id==="tools"||id==="calendar")loadTools();
  if(id==="accounts")loadAccountWorkspace();
};
const initialMobilePage=location.hash.slice(1)||"overview";history.replaceState({page:"overview",root:true},"","#overview");history.pushState({page:initialMobilePage},"",`#${initialMobilePage}`);
window.addEventListener("popstate",event=>{const id=event.state?.page||"overview";baseShowPage(id);$("#sidebar")?.classList.remove("mobile-open");$("#mobileToolsDrawer")?.classList.remove("open");$$('[data-mobile-page]').forEach(button=>button.classList.toggle("active",button.dataset.mobilePage===id));if(event.state?.root)history.pushState({page:"overview"},"","#overview")});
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
  actions.innerHTML=`<button class="outline" onclick="toggleBookmark(${id},${trade.bookmarked?0:1})">${trade.bookmarked?tr("★ حذف نشان","★ Remove bookmark"):tr("☆ نشان‌کردن","☆ Bookmark")}</button><button class="dangerbtn" onclick="trashTrade(${id})">${tr("انتقال به سطل","Move to trash")}</button><button class="iconbtn" onclick="closeModal()">×</button>`;
  head.querySelector("button[onclick='closeModal()']")?.remove();head.appendChild(actions);
};

/* ---------- Journal rows, bookmarks and trash ---------- */
window.tradeRows=rows=>{
  if(!rows.length)return empty(state.journalView==="trash"?"سطل زباله خالی است.":"هنوز معامله‌ای ثبت نشده است.");
  return rows.map(t=>{
    const net=nval(t.profit)+nval(t.commission)+nval(t.swap),[icon,type]=symbolMeta(t.symbol);
    const context=[t.setup,t.session,t.emotion_before,t.execution_grade].filter(Boolean).map(tradeTerm);
    const trashActions=t.deleted_at?`<button class="outline" onclick="event.stopPropagation();restoreTrade(${t.id})">${tr("بازیابی","Restore")}</button><button class="dangerbtn" onclick="event.stopPropagation();deleteTradeForever(${t.id})">${tr("حذف قطعی","Delete permanently")}</button>`:`<button class="textbtn bookmark ${t.bookmarked?"active":""}" onclick="event.stopPropagation();toggleBookmark(${t.id},${t.bookmarked?0:1})">${t.bookmarked?"★":"☆"}</button><button class="outline" onclick="event.stopPropagation();detail(${t.id})">${tr("جزئیات","Details")}</button>`;
    return `<article class="trade-row" onclick="${t.deleted_at?"":"detail("+t.id+")"}"><span class="symbol-icon ${type}">${icon}</span><div class="trade-symbol"><b>${esc(t.symbol)}</b><small class="${String(t.side).includes("BUY")?"pos":"neg"}">${esc(tradeTerm(t.side||"—"))} · ${esc(t.timeframe||"—")}</small></div><div class="trade-meta"><b>${formatDate(t.close_time||t.open_time)}</b><small>${esc(t.setup?tradeTerm(t.setup):tr("بدون ستاپ","No setup"))} · ${esc(t.session?tradeTerm(t.session):tr("بدون سشن","No session"))}</small></div><div class="trade-context">${context.map(x=>`<span class="chip">${esc(x)}</span>`).join("")||`<span class="chip">${tr("نیازمند بازبینی","Needs review")}</span>`}</div><div class="trade-pnl ${net>=0?"pos":"neg"}">${money(net)}<small>${t.risk_amount?number(net/nval(t.risk_amount))+"R":"—"}</small></div><div class="trade-actions">${trashActions}</div></article>`;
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
window.trashTrade=async id=>{if(!await confirmDialog(tr("معامله به سطل زباله منتقل شود؟","Move this trade to trash?")))return;await api(`/api/trades/${id}/trash`,{method:"POST"});closeModal();toast("به سطل زباله منتقل شد");await refresh();await loadJournalView()};
window.restoreTrade=async id=>{await api(`/api/trades/${id}/restore`,{method:"POST"});toast("معامله بازیابی شد");await refresh();state.journalView="trash";await loadJournalView()};
window.deleteTradeForever=async id=>{if(!await confirmDialog(tr("حذف قطعی است و تصاویر مرتبط نیز پاک می‌شوند. ادامه می‌دهی؟","Permanently delete the trade and its screenshots?")))return;await api(`/api/trades/${id}`,{method:"DELETE"});toast("معامله برای همیشه حذف شد");await loadJournalView()};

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
const dashboardCustomizerButton=$("#customizeDashboard"),dashboardResetButton=$("#resetDashboard");
if(dashboardCustomizerButton)dashboardCustomizerButton.onclick=()=>{$("#dashboardCustomizer").hidden=!$("#dashboardCustomizer").hidden;renderWidgetToggles()};
if(dashboardResetButton)dashboardResetButton.onclick=()=>{["td-hidden-widgets","td-order-kpiGrid","td-order-dashboardGrid","td-order-secondaryGrid"].forEach(x=>localStorage.removeItem(x));location.reload()};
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
const renderBasicAccounts=renderAccounts;
renderAccounts=function(){
  renderBasicAccounts();
  [...$("#accountCards").children].forEach((card,index)=>{
    const account=state.accounts[index];if(!account?.mt_login)return;
    card.querySelector(".account-card-head>div")?.insertAdjacentHTML("beforeend",`<span class="mt-account-badge">● MT5 متصل</span>`);
    card.insertAdjacentHTML("beforeend",`<div class="account-connection"><span><small>Login</small><b>${esc(account.mt_login)}</b></span><span><small>Server</small><b>${esc(account.mt_server||"—")}</b></span><span><small>Balance / Equity</small><b>${money(account.last_balance)} / ${money(account.last_equity)}</b></span><span><small>آخرین همگام‌سازی</small><b>${formatDate(account.last_sync_at)}</b></span></div>`);
  });
};

async function setupUserProfilePage(){
  const anchor=$("#accountCards");if(!anchor||$("#userProfileOverview"))return;
  anchor.insertAdjacentHTML("beforebegin",`<div class="profile-overview" id="userProfileOverview"><article class="panel"><div class="profile-identity"><span class="profile-avatar" id="profileAvatar">T</span><span><small>حساب کاربری</small><b id="profileDisplayName">—</b><small id="profileUsername">—</small></span></div><button class="outline" id="editProfileButton" type="button" style="margin-top:14px">ویرایش پروفایل</button></article><article class="panel"><div class="panelhead"><div><h3>فضای خصوصی من</h3><p>همه اطلاعات فقط در دیتابیس همین کاربر نگهداری می‌شود.</p></div></div><div class="profile-stats"><div class="profile-stat"><small>معاملات</small><b id="profileTrades">0</b></div><div class="profile-stat"><small>حساب‌ها</small><b id="profileAccounts">0</b></div><div class="profile-stat"><small>تصاویر</small><b id="profileScreenshots">0</b></div></div></article></div><div class="panel slim"><span class="mt-account-badge">● AUTO DISCOVERY</span> <small>اکسپرت Login و Server متاتریدر را تشخیص می‌دهد و معاملات و تصاویر را زیر همان حساب سازمان‌دهی می‌کند.</small></div>`);
  const loadProfile=async()=>{const profile=await api("/api/profile");$("#profileDisplayName").textContent=profile.display_name||profile.username;$("#profileUsername").textContent=profile.email||profile.username;$("#profileAvatar").textContent=(profile.display_name||profile.username||"T").slice(0,1).toUpperCase();$("#profileTrades").textContent=number(profile.stats?.trades||0);$("#profileAccounts").textContent=number(profile.stats?.accounts||state.accounts.length);$("#profileScreenshots").textContent=number(profile.stats?.screenshots||0);return profile};
  let profile=await loadProfile();
  $("#editProfileButton").onclick=()=>formDialog("ویرایش حساب کاربری",`<form class="form"><label>نام نمایشی<input name="display_name" value="${esc(profile.display_name||profile.username||"")}" maxlength="80"></label><label>ایمیل<input name="email" type="email" value="${esc(profile.email||"")}" maxlength="160"></label><button class="primary" type="submit">ذخیره تغییرات</button></form>`,async data=>{await api("/api/profile",{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("پروفایل ذخیره شد");profile=await loadProfile()});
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
$("#deleteNote").onclick=async()=>{const id=$("#noteEditorForm").elements.id.value;if(!id||!await confirmDialog(tr("یادداشت حذف شود؟","Delete this note?")))return;await api(`/api/notes/${id}`,{method:"DELETE"});state.activeNote=null;$("#noteEditorForm").reset();await loadNotes()};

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
const clockDigits=value=>state.lang==="fa"?String(value).replace(/\d/g,d=>"۰۱۲۳۴۵۶۷۸۹"[d]):String(value);
function countdownTo(hour,target){let minutes=Math.ceil((((target-hour)+24)%24)*60);if(minutes>=1440)minutes=0;return clockDigits(`${String(Math.floor(minutes/60)).padStart(2,"0")}:${String(minutes%60).padStart(2,"0")}`)}
function renderTehranClock(){const host=$("#tehranClock");if(!host)return;const zone=localStorage.getItem("td-timezone")||"Asia/Tehran",options={hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false};if(zone!=="local")options.timeZone=zone;host.textContent=new Intl.DateTimeFormat(state.lang==="fa"?"fa-IR":"en-GB",options).format(new Date());const label=host.closest(".tehran-clock")?.querySelector("small");if(label)label.textContent=zone==="local"?tr("وقت محلی","Local time"):zone.split("/").pop().replace("_"," ")}
function renderSessionClock(){const now=new Date(),hour=now.getUTCHours()+now.getUTCMinutes()/60;$("#sessionClock").innerHTML=sessions.map(s=>{const open=sessionOpen(hour,s.start,s.end),remaining=countdownTo(hour,open?s.end:s.start),name=tradeTerm(s.name);return `<div class="session-item ${open?"open":""}"><b>${name}</b><small>${open?tr("● باز","● Open"):tr("○ بسته","○ Closed")} · <span dir="ltr">${String(s.start).padStart(2,"0")}:00–${String(s.end).padStart(2,"0")}:00 UTC</span></small><span class="session-countdown">${open?tr("تا پایان","Until close"):tr("تا آغاز","Until open")} <strong dir="ltr">${remaining}</strong></span></div>`}).join("");const open=sessions.filter(s=>sessionOpen(hour,s.start,s.end)).map(s=>tradeTerm(s.name));$("#marketStatus").textContent=open.length?open.join(" + "):tr("بازارها بسته","Markets closed")}
async function loadTools(){renderSessionClock();const rows=await api("/api/economic-events");$("#economicEvents").innerHTML=rows.length?rows.map(x=>`<div class="metricline"><span><b>${esc(x.currency)} · ${esc(x.title)}</b><small>${formatDate(x.event_time)} · ${esc(x.impact)}</small></span><button class="dangerbtn" onclick="deleteEconomicEvent(${x.id})">×</button></div>`).join(""):empty("رویدادی ثبت نشده است.");await renderTradingViewWatch()}
$("#addEventButton").onclick=()=>formDialog("رویداد اقتصادی",`<form class="form two"><label class="full">عنوان<input name="title" required></label><label>زمان<input name="event_time" type="datetime-local" required></label><label>ارز<input name="currency" placeholder="USD"></label><label>اهمیت<select name="impact"><option>low</option><option selected>medium</option><option>high</option></select></label><label class="full">یادداشت<textarea name="note"></textarea></label><button class="primary full" type="submit">ثبت رویداد</button></form>`,async data=>{await api("/api/economic-events",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast("رویداد ثبت شد");await loadTools()});
window.deleteEconomicEvent=async id=>{await api(`/api/economic-events/${id}`,{method:"DELETE"});await loadTools()};
$("#createCoachLink").onclick=async()=>{const result=await api("/api/coach-links",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({days:7})});$("#coachLinkResult").innerHTML=`<div class="coach-link">${esc(result.url)}</div><button class="outline" id="copyCoachLink">کپی لینک</button>`;$("#copyCoachLink").onclick=async()=>{await navigator.clipboard.writeText(result.url);toast("لینک کپی شد")}};

/* ---------- Candle replay ---------- */
const replay={run:null,index:0,position:null,timer:null,viewBars:80,panBars:0,priceOffset:0,verticalZoom:1,tool:"pan",drawings:[],draft:null,hover:null,drag:null,layout:null};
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
function setupOnlineReplayForm(){
  const form=$("#backtestForm"),file=$("#backtestFile");if(!form||!file)return;
  file.closest("label")?.remove();
  const submit=form.querySelector('button[type="submit"],button:not([type])');
  if(!submit)return;
  submit.insertAdjacentHTML("beforebegin",`<label>از تاریخ<input name="start_date" type="date"></label><label>تا تاریخ<input name="end_date" type="date"></label><label>تعداد کندل<select name="outputsize"><option value="500">۵۰۰</option><option value="1000" selected>۱۰۰۰</option><option value="3000">۳۰۰۰</option><option value="5000">۵۰۰۰</option></select></label><div class="replay-online-note full" id="marketDataStatus">در حال بررسی سرویس دیتای آنلاین…</div>`);
  submit.textContent="دریافت دیتا و ساخت Replay";
  const end=new Date(),start=new Date(Date.now()-30*86400000);form.elements.end_date.value=end.toISOString().slice(0,10);form.elements.start_date.value=start.toISOString().slice(0,10);
  api("/api/market-data/status").then(status=>{$("#marketDataStatus").innerHTML=status.configured?`<b class="replay-source">● ${esc(status.provider)}</b> آماده است · تایم‌فریم‌ها: ${status.supported_timeframes.join(" · ")}`:`<b class="neg">سرویس دیتای آنلاین تنظیم نشده</b> · کلید دیتای بازار را روی سرور قرار بده.`}).catch(()=>{});
  form.onsubmit=async event=>{event.preventDefault();const data=Object.fromEntries(new FormData(form));submit.disabled=true;submit.textContent="در حال دریافت کندل‌ها…";try{const result=await api("/api/backtests/online",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast(`${number(result.candles)} کندل از ${result.source.provider} آماده شد`);await openBacktest(result.id);await loadBacktestRuns()}finally{submit.disabled=false;submit.textContent="دریافت دیتا و ساخت Replay"}};
}
setupOnlineReplayForm();
$("#newBacktest").onclick=()=>{$("#backtestSetup").hidden=false;$("#backtestSetup").scrollIntoView({behavior:"smooth"})};
async function loadBacktestRuns(){const rows=await api("/api/backtests");$("#backtestRuns").innerHTML=rows.length?rows.map(x=>`<div class="metricline"><span><b>${esc(x.name)}</b><small>${esc(x.symbol)} · ${esc(x.timeframe)} · ${number(x.trade_count)} معامله</small></span><span><b class="${x.pnl>=0?"pos":"neg"}">${money(x.pnl)}</b><button class="outline" onclick="openBacktest(${x.id})">بازکردن</button><button class="dangerbtn" onclick="deleteBacktest(${x.id})">حذف</button></span></div>`).join(""):empty("هنوز اجرای بک‌تستی ساخته نشده است.")}
window.openBacktest=async id=>{clearInterval(replay.timer);replay.run=await api(`/api/backtests/${id}`);replay.index=Math.min(50,replay.run.candles.length-1);replay.position=null;replay.viewBars=80;replay.panBars=0;replay.priceOffset=0;replay.verticalZoom=1;replay.drawings=[];replay.draft=null;$("#backtestSetup").hidden=true;$("#replayWorkspace").hidden=false;$("#replayTitle").textContent=replay.run.name;$("#replayMeta").textContent=`${replay.run.symbol} · ${replay.run.timeframe} · ${number(replay.run.candles.length)} candles`;renderReplay();$("#replayWorkspace").scrollIntoView({behavior:"smooth"})};
window.deleteBacktest=async id=>{if(!await confirmDialog(tr("اجرای بک‌تست و معاملات شبیه‌سازی‌شده حذف شوند؟","Delete this replay and its simulated trades?")))return;await api(`/api/backtests/${id}`,{method:"DELETE"});if(replay.run?.id===id){replay.run=null;$("#replayWorkspace").hidden=true}await loadBacktestRuns()};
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

/* Online replay extensions: indicators, random start, fast navigation and SL/TP. */
function setupReplayExtensions(){
  const controls=$(".replay-controls"),position=$(".position-console");if(!controls||$("#replaySkip5"))return;
  $("#replayStepBack").insertAdjacentHTML("beforebegin",`<button id="replayRandom" class="iconbtn" title="شروع تصادفی">⌘</button><button id="replayBack5" class="iconbtn" title="پنج کندل عقب">−5</button>`);
  $("#replayStep").insertAdjacentHTML("afterend",`<button id="replaySkip5" class="iconbtn" title="پنج کندل جلو">+5</button>`);
  position.insertAdjacentHTML("beforeend",`<label>Stop Loss<input id="replayStopLoss" type="number" step="any" placeholder="اختیاری"></label><label>Take Profit<input id="replayTakeProfit" type="number" step="any" placeholder="اختیاری"></label>`);
  $("#replayRandom").onclick=()=>{if(!replay.run||replay.position)return toast("ابتدا پوزیشن باز را ببند.");replay.index=Math.max(50,Math.floor(Math.random()*Math.max(1,replay.run.candles.length-80)));renderReplay()};
  $("#replayBack5").onclick=()=>replay.position?toast("در پوزیشن باز، کندل‌به‌کندل حرکت کن."):replayStep(-5);
  $("#replaySkip5").onclick=()=>replay.position?toast("در پوزیشن باز، کندل‌به‌کندل حرکت کن."):replayStep(5);
}
setupReplayExtensions();

drawReplay=function(){
  const canvas=$("#replayChart");if(!canvas||!replay.run)return;const rect=canvas.getBoundingClientRect(),dpr=Math.min(devicePixelRatio||1,2),width=Math.max(320,Math.floor(rect.width)),height=Math.max(300,Math.floor(rect.height)),pad={l:12,r:68,t:18,b:28};canvas.width=width*dpr;canvas.height=height*dpr;const ctx=canvas.getContext("2d");ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,width,height);
  const end=Math.max(1,Math.min(replay.index+1,replay.index+1-Math.round(replay.panBars))),start=Math.max(0,end-replay.viewBars),items=replay.run.candles.slice(start,end);if(!items.length)return;
  const rawMin=Math.min(...items.map(x=>x.low)),rawMax=Math.max(...items.map(x=>x.high)),rawRange=rawMax-rawMin||1,mid=(rawMax+rawMin)/2+replay.priceOffset,range=rawRange/Math.max(.35,replay.verticalZoom),min=mid-range*.58,max=mid+range*.58,plotW=width-pad.l-pad.r,plotH=height-pad.t-pad.b,xStep=plotW/Math.max(1,items.length),body=Math.max(2,Math.min(15,xStep*.64)),x=index=>pad.l+(index-start+.5)*xStep,y=value=>pad.t+(max-value)/(max-min)*plotH,priceAt=py=>max-(py-pad.t)/plotH*(max-min),indexAt=px=>clamp(Math.floor(start+(px-pad.l)/xStep),start,end-1);
  replay.layout={start,end,min,max,xStep,x,y,priceAt,indexAt,width,height,pad};
  const line=getComputedStyle(document.documentElement).getPropertyValue("--line").trim()||"#3b3027";ctx.font="10px Shabnam, sans-serif";ctx.lineWidth=1;for(let i=0;i<=5;i++){const yy=pad.t+i*plotH/5,value=max-i*(max-min)/5;ctx.strokeStyle=line;ctx.globalAlpha=.7;ctx.beginPath();ctx.moveTo(pad.l,yy);ctx.lineTo(width-pad.r,yy);ctx.stroke();ctx.globalAlpha=1;ctx.fillStyle="#a79e91";ctx.fillText(Number(value).toFixed(value>100?2:4),width-pad.r+6,yy+3)}
  items.forEach((c,local)=>{const xx=pad.l+local*xStep+xStep/2,up=c.close>=c.open,color=up?"#4eae7a":"#cf6257";ctx.strokeStyle=color;ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(xx,y(c.high));ctx.lineTo(xx,y(c.low));ctx.stroke();ctx.fillRect(xx-body/2,Math.min(y(c.open),y(c.close)),body,Math.max(1.5,Math.abs(y(c.close)-y(c.open))))});
  const drawMA=(period,color)=>{ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1.4;let begun=false;items.forEach((_,local)=>{const global=start+local;if(global<period-1)return;const slice=replay.run.candles.slice(global-period+1,global+1),average=slice.reduce((sum,c)=>sum+c.close,0)/period;begun?ctx.lineTo(x(global),y(average)):(ctx.moveTo(x(global),y(average)),begun=true)});if(begun)ctx.stroke()};drawMA(20,"#c79a3b");drawMA(50,"#779089");
  const drawings=replay.draft?[...replay.drawings,replay.draft]:replay.drawings;drawings.forEach(item=>{ctx.strokeStyle="#e1aa45";ctx.lineWidth=1.5;ctx.setLineDash(item.draft?[4,4]:[]);ctx.beginPath();if(item.type==="horizontal"){ctx.moveTo(pad.l,y(item.price));ctx.lineTo(width-pad.r,y(item.price))}else{ctx.moveTo(x(item.a.index),y(item.a.price));ctx.lineTo(x(item.b.index),y(item.b.price))}ctx.stroke();ctx.setLineDash([])});
  if(replay.position&&replay.position.entry_index>=start&&replay.position.entry_index<end){ctx.strokeStyle="#f7b955";ctx.setLineDash([5,4]);ctx.beginPath();ctx.moveTo(x(replay.position.entry_index),pad.t);ctx.lineTo(x(replay.position.entry_index),height-pad.b);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle="#f7b955";ctx.fillText(replay.position.side,x(replay.position.entry_index)+5,pad.t+11)}
  if(replay.hover&&replay.hover.x>=pad.l&&replay.hover.x<=width-pad.r&&replay.hover.y>=pad.t&&replay.hover.y<=height-pad.b){ctx.strokeStyle="#b9ad9a88";ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(replay.hover.x,pad.t);ctx.lineTo(replay.hover.x,height-pad.b);ctx.moveTo(pad.l,replay.hover.y);ctx.lineTo(width-pad.r,replay.hover.y);ctx.stroke();ctx.setLineDash([]);const idx=indexAt(replay.hover.x),c=replay.run.candles[idx];ctx.fillStyle="#171d19ee";ctx.fillRect(Math.min(replay.hover.x+8,width-188),replay.hover.y>70?replay.hover.y-48:replay.hover.y+8,178,38);ctx.fillStyle="#efe7da";ctx.fillText(`${c.time}  O ${c.open} H ${c.high}`,Math.min(replay.hover.x+14,width-182),replay.hover.y>70?replay.hover.y-31:replay.hover.y+23);ctx.fillText(`L ${c.low}  C ${c.close}`,Math.min(replay.hover.x+14,width-182),replay.hover.y>70?replay.hover.y-17:replay.hover.y+37)}
};

function setupReplayWorkspaceTools(){
  const panel=$(".replay-chart-panel"),canvas=$("#replayChart");if(!panel||!canvas||$("#replayToolbox"))return;const tools=document.createElement("div");tools.id="replayToolbox";tools.className="replay-toolbox";tools.innerHTML=`<button data-tool="pan" class="active" title="${tr("جابه‌جایی","Pan")}">✥</button><button data-tool="crosshair" title="Crosshair">⌖</button><button data-tool="horizontal" title="${tr("خط افقی","Horizontal line")}">―</button><button data-tool="trend" title="Trendline">╱</button><span></span><button id="replayZoomIn" title="Zoom in">＋</button><button id="replayZoomOut" title="Zoom out">−</button><button id="replayFit" title="${tr("بازنشانی نما","Reset view")}">Fit</button><button id="replayClearDrawings" title="${tr("پاک‌کردن ترسیم‌ها","Clear drawings")}">⌫</button>`;panel.insertBefore(tools,canvas);tools.querySelectorAll("[data-tool]").forEach(button=>button.onclick=()=>{replay.tool=button.dataset.tool;tools.querySelectorAll("[data-tool]").forEach(x=>x.classList.toggle("active",x===button));canvas.style.cursor=replay.tool==="pan"?"grab":"crosshair"});
  $("#replayZoomIn").onclick=()=>{replay.viewBars=Math.max(18,replay.viewBars-12);drawReplay()};$("#replayZoomOut").onclick=()=>{replay.viewBars=Math.min(220,replay.viewBars+12);drawReplay()};$("#replayFit").onclick=()=>{replay.panBars=0;replay.priceOffset=0;replay.verticalZoom=1;replay.viewBars=80;drawReplay()};$("#replayClearDrawings").onclick=()=>{replay.drawings=[];replay.draft=null;drawReplay()};
  const point=event=>{const box=canvas.getBoundingClientRect(),touch=event.touches?.[0]||event.changedTouches?.[0]||event;return{x:touch.clientX-box.left,y:touch.clientY-box.top}};
  canvas.addEventListener("wheel",event=>{event.preventDefault();if(event.shiftKey){replay.verticalZoom=clamp(replay.verticalZoom*(event.deltaY<0?1.12:.89),.35,4)}else replay.viewBars=clamp(replay.viewBars+(event.deltaY>0?10:-10),18,220);drawReplay()},{passive:false});
  canvas.addEventListener("pointerdown",event=>{if(!replay.layout)return;const p=point(event);canvas.setPointerCapture(event.pointerId);if(replay.tool==="pan"){replay.drag={...p,pan:replay.panBars,offset:replay.priceOffset};canvas.style.cursor="grabbing";return}const index=replay.layout.indexAt(p.x),price=replay.layout.priceAt(p.y);if(replay.tool==="horizontal")replay.drawings.push({type:"horizontal",price});if(replay.tool==="trend"){if(!replay.draft)replay.draft={type:"trend",a:{index,price},b:{index,price},draft:true};else{replay.draft.b={index,price};delete replay.draft.draft;replay.drawings.push(replay.draft);replay.draft=null}}drawReplay()});
  canvas.addEventListener("pointermove",event=>{const p=point(event);replay.hover=p;if(replay.drag&&replay.layout){replay.panBars=clamp(replay.drag.pan+(p.x-replay.drag.x)/replay.layout.xStep,0,Math.max(0,replay.index-replay.viewBars+1));replay.priceOffset=replay.drag.offset+(p.y-replay.drag.y)/Math.max(1,replay.layout.height)*-(replay.layout.max-replay.layout.min)}else if(replay.draft&&replay.layout)replay.draft.b={index:replay.layout.indexAt(p.x),price:replay.layout.priceAt(p.y)};drawReplay()});
  const endDrag=()=>{replay.drag=null;canvas.style.cursor=replay.tool==="pan"?"grab":"crosshair"};canvas.addEventListener("pointerup",endDrag);canvas.addEventListener("pointercancel",endDrag);canvas.addEventListener("pointerleave",()=>{if(!replay.drag){replay.hover=null;drawReplay()}});
}
setupReplayWorkspaceTools();

const baseOpenReplayPosition=openReplayPosition;
openReplayPosition=function(side){baseOpenReplayPosition(side);if(replay.position){replay.position.sl=nval($("#replayStopLoss").value)||0;replay.position.tp=nval($("#replayTakeProfit").value)||0;renderReplay()}};

async function closeReplayPosition(exitPrice,reason="Manual"){
  if(!replay.position||replay.closing||replay.index<=replay.position.entry_index)return;replay.closing=true;
  const runId=replay.run.id,index=replay.index,payload={...replay.position,exit_index:index,exit:exitPrice,exit_reason:reason};
  try{await api(`/api/backtests/${runId}/trades`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});replay.run=await api(`/api/backtests/${runId}`);replay.index=index;replay.position=null;renderReplay();toast(reason==="Manual"?"پوزیشن بسته شد":`خروج خودکار: ${reason}`)}finally{replay.closing=false}
}
$("#replayClose").onclick=()=>{if(!replay.position||replay.index<=replay.position.entry_index)return toast("حداقل یک کندل جلو برو.");closeReplayPosition(replay.run.candles[replay.index].close,"Manual")};
const baseReplayStep=replayStep;
replayStep=function(direction=1){baseReplayStep(direction);if(!replay.position||replay.closing)return;const candle=replay.run.candles[replay.index],p=replay.position;let exit=0,reason="";if(p.side==="BUY"){if(p.sl&&candle.low<=p.sl){exit=p.sl;reason="Stop Loss"}else if(p.tp&&candle.high>=p.tp){exit=p.tp;reason="Take Profit"}}else{if(p.sl&&candle.high>=p.sl){exit=p.sl;reason="Stop Loss"}else if(p.tp&&candle.low<=p.tp){exit=p.tp;reason="Take Profit"}}if(reason)void closeReplayPosition(exit,reason)};
const baseOpenBacktest=window.openBacktest;
window.openBacktest=async id=>{await baseOpenBacktest(id);if(replay.run?.data_source)$("#replayMeta").textContent+=` · ${replay.run.data_source}`};
document.addEventListener("keydown",event=>{if(!replay.run||$("#replayWorkspace").hidden||/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName))return;if(event.key==="ArrowRight")replayStep(1);if(event.key==="ArrowLeft")replayStep(-1);if(event.key.toLowerCase()==="b")openReplayPosition("BUY");if(event.key.toLowerCase()==="s")openReplayPosition("SELL");if(event.code==="Space"){event.preventDefault();$("#replayPlay").click()}});

/* ---------- Enhanced refresh ---------- */
window.refresh=async function(){
  try{
    const [summary,trades,analytics,advanced,goals,checklist,playbooks,accounts,reviews,noTradeDays,challenges]=await Promise.all([
      api(scoped("/api/summary")),api(scoped("/api/trades")),api(scoped("/api/analytics")),api(scoped("/api/analytics/advanced")),api("/api/goals"),api("/api/checklist"),api("/api/playbooks"),api("/api/accounts"),api("/api/review"),api("/api/no-trade-days"),api("/api/prop-challenges")
    ]);
    Object.assign(state,{trades,analytics,advanced,accounts,reviews,noTradeDays,challenges,journalRows:trades});
    $("#net").textContent=money(summary.net);$("#net").className=summary.net>=0?"pos":"neg";$("#wr").textContent=pct(summary.winrate);$("#pf").textContent=number(summary.pf);$("#exp").textContent=money(summary.expectancy);$("#wins").textContent=`${number(summary.wins)} ${tr("معامله سودده","winning trades")}`;$("#avgR").textContent=number(summary.average_r)+"R";$("#drawdown").textContent=money(summary.max_drawdown);$("#planScore").textContent=pct(summary.plan_adherence);$("#processRing").style.setProperty("--score",summary.plan_adherence);
    $("#recent").innerHTML=tradeRows(trades.slice(0,6));$("#allTrades").innerHTML=tradeRows(trades);$("#journalCountBadge").textContent=number(trades.length);drawEquity(trades);
    $("#sqn").textContent=number(analytics.ratios.sqn);$("#sharpe").textContent=number(analytics.ratios.sharpe);$("#sortino").textContent=number(analytics.ratios.sortino);$("#calendarGrid").innerHTML=renderCalendar(analytics.days);$("#insights").innerHTML=renderInsights(analytics.insights);$("#behaviorBrief").innerHTML=renderInsights(analytics.insights.slice(0,2));renderAdvanced(advanced);
    $("#checklist").innerHTML=checklist.map(x=>`<label class="metricline checklist-item"><span>□ ${esc(x.title)}</span><input type="checkbox"></label>`).join("");$("#goalsList").innerHTML=goals.map(x=>`<div class="goalitem"><b>${esc(x.title)}</b><small>${number(x.current)} / ${number(x.target)} ${esc(x.unit||"")} · ${esc(x.due||"—")}</small>${progress(x.current,x.target)}</div>`).join("");$("#playbookList").innerHTML=playbooks.map(x=>`<div class="playbook"><div class="playbook-head"><b>${esc(x.name)}</b><button class="textbtn" type="button" onclick="createStrategyVersion(${x.id})">${tr("＋ نسخه جدید","＋ New version")}</button></div><p>${esc(x.description)}</p><ul>${x.rules.map(rule=>`<li>${esc(rule)}</li>`).join("")}</ul></div>`).join("");
    renderAccounts();renderReviews();renderChallenges(challenges);await loadJournalView();const health=await api("/api/health"),status=`${tr("متصل","Connected")} · ${number(health.trades)} ${tr("معامله","trades")}`;$("#health").textContent=status;$("#sideHealth").textContent=status;applyPreferences();applyWidgetPreferences();renderSessionClock();
  }catch(error){console.error(error);toast(tr("خطا در دریافت اطلاعات","Failed to load data"))}
};

/* ---------- PWA and startup ---------- */
let installPrompt=null;window.addEventListener("beforeinstallprompt",event=>{event.preventDefault();installPrompt=event;$("#installApp").hidden=false});$("#installApp").onclick=async()=>{if(!installPrompt)return;installPrompt.prompt();await installPrompt.userChoice;installPrompt=null;$("#installApp").hidden=true};
if("serviceWorker" in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("/static/sw.js").catch(()=>{}));
setInterval(()=>renderSessionClock(),30000);setInterval(renderTehranClock,1000);renderTehranClock();
const route=location.hash.slice(1);if(route&&document.getElementById(route))showPage(route);
applyWidgetPreferences();refresh().then(setupUserProfilePage);

/* ---------- v4 compact workspace ---------- */
function setupProductNavigation(){
  const labels={discipline:["روانشناسی","Psychology"],imports:["پایگاه داده‌ها","Data hub"],tools:["ابزارها","Tools"]};
  Object.entries(labels).forEach(([id,value])=>{const span=$(`.sidebar [data-page="${id}"] span`);if(span){span.dataset.fa=value[0];span.dataset.en=value[1];span.textContent=state.lang==="fa"?value[0]:value[1]}});
  const original=$('.sidebar [data-page="tools"]');if(!original||$("#toolsSubmenu"))return;
  const trigger=original.cloneNode(true);trigger.removeAttribute("data-page");trigger.id="toolsMenuTrigger";original.replaceWith(trigger);
  const group=document.createElement("div");group.id="toolsSubmenu";group.className="tools-submenu";
  for(const id of ["accounts","imports","notes","discipline","backtest"]){const button=$(`.sidebar [data-page="${id}"]`);if(button)group.appendChild(button)}
  trigger.after(group);trigger.onclick=()=>{group.classList.toggle("open");trigger.classList.toggle("active",group.classList.contains("open"))};
  const importTitle=$("#imports h2");if(importTitle){importTitle.dataset.fa="پایگاه داده‌ها";importTitle.dataset.en="Data hub";importTitle.textContent=tr("پایگاه داده‌ها","Data hub")}
  const importsPage=$("#imports"),csvLink=$("#journal a[href='/api/export.csv']"),coach=$("#tools .coach-panel");
  if(importsPage&&(csvLink||coach)&&!$("#reportingHub")){const hub=document.createElement("article");hub.id="reportingHub";hub.className="panel reporting-hub";hub.innerHTML=`<div class="panelhead"><div><h3>${tr("گزارش‌گیری و خروجی","Reports & export")}</h3><p>${tr("خروجی کامل داده و گزارش امن برای مربی","Complete data export and a secure coach report")}</p></div><div class="report-actions"></div></div>`;const actions=hub.querySelector(".report-actions");if(csvLink){csvLink.textContent="CSV ↓";actions.appendChild(csvLink)}if(coach)hub.appendChild(coach);importsPage.querySelector(".import-layout")?.after(hub)}
}

function setupMobileNavigation(){
  const sidebar=$("#sidebar");if(!sidebar||$("#mobilePrimaryNav"))return;
  const bar=document.createElement("div");bar.id="mobilePrimaryNav";bar.className="mobile-primary-nav";
  const item=(id,icon,fa,en,extra="")=>`<button type="button" ${id?`data-mobile-page="${id}"`:extra}><i>${icon}</i><span data-fa="${fa}" data-en="${en}">${fa}</span></button>`;
  bar.innerHTML=item("journal","↗","ژورنال","Journal")+item("discipline","◎","روانشناسی","Psychology")+item("overview","⌂","میزکار","Dashboard")+item("settings","⚙","تنظیمات","Settings")+item("","⌘","ابزارها","Tools",'id="mobileToolsTrigger"');
  const drawer=document.createElement("div");drawer.id="mobileToolsDrawer";drawer.className="mobile-tools-drawer";
  const secondary=[["tools","◷","ابزارهای روزانه","Daily tools"],["analytics","⌁","مرکز تحلیل","Analytics"],["calendar","□","تقویم معاملاتی","Calendar"],["accounts","◫","حساب‌ها و چالش‌ها","Accounts"],["imports","⇩","پایگاه داده‌ها","Data hub"],["notes","✎","یادداشت حرفه‌ای","Notes"],["backtest","▶","بک‌تست و ری‌پلی","Backtest"],["plans","⚑","پلن و اهداف","Plans"]];
  drawer.innerHTML=`<div class="mobile-tools-head"><b data-fa="همه ابزارها" data-en="All tools">همه ابزارها</b><button type="button" aria-label="Close">×</button></div><div class="mobile-tools-grid">${secondary.map(([id,icon,fa,en])=>item(id,icon,fa,en)).join("")}</div>`;
  sidebar.append(drawer,bar);
  const current=$(".page.show")?.id;bar.querySelector(`[data-mobile-page="${current}"]`)?.classList.add("active");
  bar.querySelectorAll("[data-mobile-page]").forEach(button=>button.onclick=()=>showPage(button.dataset.mobilePage));
  drawer.querySelectorAll("[data-mobile-page]").forEach(button=>button.onclick=()=>showPage(button.dataset.mobilePage));
  $("#mobileToolsTrigger").onclick=()=>drawer.classList.toggle("open");
  drawer.querySelector(".mobile-tools-head button").onclick=()=>drawer.classList.remove("open");
}

function setupWorkspaceLevels(){
  const levels={backtest:"advanced",calendar:"advanced",accounts:"advanced",notes:"advanced",tools:"advanced",imports:"advanced",plans:"advanced",analytics:"professional"};
  Object.entries(levels).forEach(([id,level])=>{
    const page=document.getElementById(id);if(page)page.dataset.minLevel=level;
    $$(`[data-page="${id}"],[data-mobile-page="${id}"]`).forEach(node=>node.dataset.minLevel=level);
  });
  $('#overview [data-widget="equity"]')?.setAttribute("data-min-level","advanced");
  $('#overview [data-widget="process"]')?.setAttribute("data-min-level","advanced");
  $('#overview [data-widget="challenge"]')?.setAttribute("data-min-level","advanced");
}

function setupBrand(){
  const mark=$(".brand-mark");if(mark)mark.innerHTML='<img src="/static/deer.png" alt="TradeDesk deer logo">';
}

const defaultTvSymbols=[{name:"XAU/USD",displayName:"Gold"},{name:"EUR/USD",displayName:"EUR/USD"},{name:"BTC/USD",displayName:"Bitcoin"},{name:"AAPL",displayName:"Apple"}];
function tvSymbols(){try{const rows=JSON.parse(localStorage.getItem("td-tv-symbols"));return Array.isArray(rows)&&rows.length?rows:defaultTvSymbols}catch{return defaultTvSymbols}}
function storeWatchlist(items){localStorage.setItem("td-tv-symbols",JSON.stringify(items.slice(0,10)))}
function quoteRow(item){const up=nval(item.change)>=0;return `<div class="watch-row"><span class="watch-symbol">${symbolMeta(item.symbol)[0]}<span><b>${esc(item.symbol)}</b><small>${esc(item.name||item.exchange||"")}</small></span></span><span class="watch-range"><small>${tr("کمینه","Low")} ${number(item.low)}</small><small>${tr("بیشینه","High")} ${number(item.high)}</small></span><span class="watch-price"><b>${number(item.price)}</b><small class="${up?'pos':'neg'}">${up?'+':''}${number(item.change)} · ${up?'+':''}${number(item.percent_change)}%</small></span></div>`}
async function renderTradingViewWatch(){
  const items=tvSymbols(),chips=items.map((item,index)=>`<span class="chip">${esc(item.displayName||item.name)} <button onclick="removeTvSymbol(${index})" aria-label="Remove">×</button></span>`).join("");
  if($("#tvSymbolList"))$("#tvSymbolList").innerHTML=chips;
  for(const host of [$ ("#tradingViewWatch"),$("#marketWatch")].filter(Boolean))host.innerHTML=`<div class="watch-loading">${tr("در حال دریافت قیمت‌های زنده…","Loading live quotes…")}</div>`;
  try{const rows=await api(`/api/market-watch/quotes?symbols=${encodeURIComponent(items.map(x=>x.name).join(','))}`),html=rows.length?rows.map(quoteRow).join(""):empty(tr("داده‌ای برای این نمادها برنگشت.","No quote data returned."));for(const host of [$("#tradingViewWatch"),$("#marketWatch")].filter(Boolean))host.innerHTML=html}catch(error){for(const host of [$("#tradingViewWatch"),$("#marketWatch")].filter(Boolean))host.innerHTML=`<div class="watch-error">${esc(error.message)}</div>`}
}
window.removeTvSymbol=index=>{const items=tvSymbols();items.splice(index,1);storeWatchlist(items.length?items:defaultTvSymbols.slice(0,1));renderTradingViewWatch()};
window.addTvSymbol=value=>{const input=$("#tvSymbolInput"),symbol=String(value||input?.value||"").trim().toUpperCase();if(!symbol)return;const items=tvSymbols();if(!items.some(x=>x.name===symbol))items.push({name:symbol,displayName:symbol});storeWatchlist(items);if(input)input.value="";$("#tvSearchResults")?.replaceChildren();renderTradingViewWatch()};
let watchSearchTimer;
window.searchWatchSymbols=()=>{clearTimeout(watchSearchTimer);const input=$("#tvSymbolInput"),host=$("#tvSearchResults"),query=input?.value.trim();if(!host||!query){host?.replaceChildren();return}watchSearchTimer=setTimeout(async()=>{try{const rows=await api(`/api/market-watch/search?q=${encodeURIComponent(query)}`);host.innerHTML=rows.map(row=>`<button type="button" onclick="addTvSymbol('${esc(row.symbol)}')"><b>${esc(row.symbol)}</b><span>${esc(row.name)}<small>${esc(row.exchange)}</small></span><i>＋</i></button>`).join("")||empty(tr("نمادی پیدا نشد","No symbol found"))}catch(error){host.innerHTML=`<small>${esc(error.message)}</small>`}},280)};

function setupDashboard(){
  // The workspace is intentionally a distraction-free quick-start surface.
  // Performance lives in Journal; sessions and Market Watch live in Calendar.
}

function setupHeaderProfile(){const actions=$(".topbar .actions"),trade=$(".new-trade");if(!actions||$("#headerProfile"))return;const button=document.createElement("button");button.id="headerProfile";button.className="outline header-profile";button.innerHTML='<span>♙</span><b data-fa="پروفایل" data-en="Profile">پروفایل</b>';button.onclick=()=>showPage("accounts");actions.insertBefore(button,trade)}
function calendarIso(date){return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,"0")}-${String(date.getDate()).padStart(2,"0")}`}
function persianDateParts(date){const values={};new Intl.DateTimeFormat("en-US-u-ca-persian",{year:"numeric",month:"numeric",day:"numeric"}).formatToParts(date).forEach(part=>{if(part.type!=="literal")values[part.type]=Number(part.value)});return values}
const gregorianCalendarRenderer=renderCalendar;
renderCalendar=days=>{if(localStorage.getItem("td-calendar")!=="persian")return gregorianCalendarRenderer(days);const anchor=state.calendarDate?new Date(state.calendarDate+"T12:00:00"):new Date(),parts=persianDateParts(anchor),first=new Date(anchor);first.setDate(first.getDate()-parts.day+1);const map=new Map(days.map(item=>[item.day,item]));let count=0,cursor=new Date(first);while(count<32){const value=persianDateParts(cursor);if(value.month!==parts.month||value.year!==parts.year)break;count++;cursor.setDate(cursor.getDate()+1)}let html=`<div class="calendar">${["ش","ی","د","س","چ","پ","ج"].map(x=>`<div class="muted">${x}</div>`).join("")}`;const offset=(first.getDay()+1)%7;for(let i=0;i<offset;i++)html+="<div></div>";for(let i=0;i<count;i++){const date=new Date(first);date.setDate(first.getDate()+i);const key=calendarIso(date),value=map.get(key);html+=`<button class="calday ${value?(nval(value.pnl)>=0?"pos":"neg"):""}" data-calendar-day="${key}"><b>${number(i+1)}</b>${value?`${money(value.pnl)}<small>${number(value.n)} ${tr("معامله","trades")}</small>`:""}</button>`}return html+"</div>"};
function syncCalendarControls(){const input=$("#calendarMonth"),label=$("#calendarPeriodLabel");if(!input||!label)return;const anchor=state.calendarDate?new Date(state.calendarDate+"T12:00:00"):new Date(),persian=localStorage.getItem("td-calendar")==="persian";input.hidden=persian;label.hidden=!persian;if(persian)label.textContent=new Intl.DateTimeFormat(state.lang==="fa"?"fa-IR-u-ca-persian":"en-US-u-ca-persian",{year:"numeric",month:"long"}).format(anchor);else input.value=`${anchor.getFullYear()}-${String(anchor.getMonth()+1).padStart(2,"0")}`}
function setupCalendarControls(){const hero=$("#calendar .page-hero");if(!hero||$("#calendarMonth"))return;const controls=document.createElement("div");controls.className="calendar-controls";controls.innerHTML=`<button class="outline" data-prev>‹</button><input id="calendarMonth" type="month"><strong id="calendarPeriodLabel" hidden></strong><button class="outline" data-next>›</button>`;hero.appendChild(controls);const input=$("#calendarMonth"),refresh=date=>{state.calendarDate=calendarIso(date);syncCalendarControls();if(state.analytics)$("#calendarGrid").innerHTML=renderCalendar(state.analytics.days)};input.onchange=()=>refresh(new Date(input.value+"-01T12:00:00"));const move=direction=>{const current=state.calendarDate?new Date(state.calendarDate+"T12:00:00"):new Date();if(localStorage.getItem("td-calendar")==="persian"){const parts=persianDateParts(current);current.setDate(current.getDate()-parts.day+1+(direction<0?-1:32))}else current.setMonth(current.getMonth()+direction,1);refresh(current)};controls.querySelector("[data-prev]").onclick=()=>move(-1);controls.querySelector("[data-next]").onclick=()=>move(1);syncCalendarControls()}
function setupUserPreferences(){const grid=$("#settings .settings-grid");if(!grid||$("#preferencePanel"))return;if(grid.firstElementChild)grid.firstElementChild.hidden=true;const panel=document.createElement("article");panel.id="preferencePanel";panel.className="panel";panel.innerHTML=`<h3>${tr("زمان و نمایش","Time & display")}</h3><div class="form"><label>${tr("منطقه زمانی ساعت سایت","Site clock timezone")}<select id="siteTimezone"><option value="Asia/Tehran">Tehran</option><option value="local">${tr("وقت دستگاه","Device time")}</option><option value="UTC">UTC</option><option value="Europe/London">London</option><option value="America/New_York">New York</option></select></label><label>${tr("نوع تقویم","Calendar type")}<select id="calendarType"><option value="gregory">${tr("میلادی","Gregorian")}</option><option value="persian">${tr("هجری شمسی","Persian (Solar Hijri)")}</option></select></label><label>${tr("پالت رنگ","Color palette")}<select id="colorPalette"><option value="hunter">${tr("شکارچی؛ قهوه‌ای و طلایی","Hunter · brown & gold")}</option><option value="tech">${tr("تکنولوژی؛ سرمه‌ای و آبی","Technology · navy & blue")}</option></select></label></div>`;grid.appendChild(panel);const timezone=$("#siteTimezone"),calendar=$("#calendarType"),palette=$("#colorPalette");timezone.value=localStorage.getItem("td-timezone")||"Asia/Tehran";calendar.value=localStorage.getItem("td-calendar")||"gregory";palette.value=localStorage.getItem("td-palette")||"hunter";document.documentElement.dataset.palette=palette.value;timezone.onchange=()=>{localStorage.setItem("td-timezone",timezone.value);renderTehranClock()};calendar.onchange=()=>{localStorage.setItem("td-calendar",calendar.value);syncCalendarControls();if(state.analytics)$("#calendarGrid").innerHTML=renderCalendar(state.analytics.days);applyFullLanguage()};palette.onchange=()=>{localStorage.setItem("td-palette",palette.value);document.documentElement.dataset.palette=palette.value}}
function setupBacktestSymbolSearch(){const input=$("#backtestForm [name=symbol]");if(!input||$("#backtestSymbolResults"))return;const label=input.closest("label");label.classList.add("symbol-search-field");const host=document.createElement("div");host.id="backtestSymbolResults";host.className="watch-search-results";label.appendChild(host);let timer;input.addEventListener("input",()=>{clearTimeout(timer);const q=input.value.trim();if(!q){host.replaceChildren();return}timer=setTimeout(async()=>{try{const rows=await api(`/api/market-watch/search?q=${encodeURIComponent(q)}`);host.innerHTML=rows.map(row=>`<button type="button" data-symbol="${esc(row.symbol)}"><b>${esc(row.symbol)}</b><span>${esc(row.name)}<small>${esc(row.exchange)}</small></span><i>＋</i></button>`).join("");host.querySelectorAll("button").forEach(button=>button.onclick=()=>{input.value=button.dataset.symbol;host.replaceChildren()})}catch(error){host.innerHTML=`<small>${esc(error.message)}</small>`}},280)})}

window.openDailyPsychology=()=>formDialog(tr("ثبت روانشناسی روزانه","Daily psychology"),`<form class="form two"><label>${tr("تاریخ","Date")}<input type="date" name="day" value="${new Date().toISOString().slice(0,10)}"></label><label>${tr("حالت ذهنی","Mood")}<select name="mood"><option>Calm</option><option>Focused</option><option>Anxious</option><option>Fear</option><option>FOMO</option><option>Frustrated</option><option>Revenge</option><option>Greed</option><option>Fatigued</option></select></label><label>${tr("تمرکز","Focus")} ۱–۵<input type="range" name="focus" min="1" max="5" value="3"></label><label>${tr("انضباط","Discipline")} ۱–۵<input type="range" name="discipline" min="1" max="5" value="3"></label><label>${tr("خواب","Sleep")} ۱–۵<input type="range" name="sleep" min="1" max="5" value="3"></label><label>${tr("انرژی","Energy")} ۱–۵<input type="range" name="energy" min="1" max="5" value="3"></label><label>${tr("استرس","Stress")} ۱–۵<input type="range" name="stress" min="1" max="5" value="3"></label><label class="full">${tr("یادداشت امروز","Today note")}<textarea name="notes"></textarea></label><button class="primary full">${tr("ثبت و تحلیل","Save and analyze")}</button></form>`,async data=>{await api("/api/review",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast(tr("ارزیابی روزانه ذخیره شد","Daily review saved"));await refresh();showPage("discipline")});

const openDailyPsychologyBase=window.openDailyPsychology;
window.openDailyPsychology=()=>{openDailyPsychologyBase();const select=$("#formDialogBody [name=mood]");if(select)select.innerHTML=groupedOptions(emotionGroups,"")};

window.openPsychAnalysis=async(days=7)=>{
  const result=await api(`/api/psychology-analysis?days=${days}`),s=result.summary;
  $("#formDialogTitle").textContent=tr("تحلیل رفتاری هوشمند","Smart behavior analysis");
  $("#formDialogBody").innerHTML=`<div class="analysis-period"><button onclick="openPsychAnalysis(7)" class="${days===7?'active':''}">${tr("هفتگی","Weekly")}</button><button onclick="openPsychAnalysis(30)" class="${days===30?'active':''}">${tr("ماهانه","Monthly")}</button><button onclick="openPsychAnalysis(90)" class="${days===90?'active':''}">90 ${tr("روز","days")}</button></div><div class="analysis-score-grid">${scoreCard(tr("آمادگی میانگین","Avg readiness"),number(s.average_readiness)+"/5",tr("قبل از معامله","Before trading"))}${scoreCard(tr("استرس میانگین","Avg stress"),number(s.average_stress)+"/5",tr("فشار ذهنی","Mental load"))}${scoreCard(tr("نتیجه دوره","Period P/L"),money(s.pnl),number(s.trades)+" "+tr("معامله","trades"),s.pnl>=0?"pos":"neg")}${scoreCard(tr("نتیجه آمادگی پایین","Low-readiness P/L"),money(s.low_readiness_pnl),tr("ریسک قابل پیشگیری","Avoidable risk"),s.low_readiness_pnl>=0?"pos":"neg")}</div><div class="psych-trend">${result.trend.length?result.trend.map(x=>`<div class="psych-day"><span>${esc(x.day)}</span><i style="height:${Math.max(8,nval(x.readiness)*16)}px"></i><b class="${x.pnl>=0?'pos':'neg'}">${money(x.pnl)}</b><small>${esc(x.mood||'—')}</small></div>`).join(''):empty(tr("هنوز ارزیابی کافی ثبت نشده است.","Not enough reviews yet."))}</div><h3>${tr("پیشنهادهای عملی","Action plan")}</h3><div class="insight-list">${result.advice.map(x=>`<div class="behavior-advice ${x.level}"><div><b>✓ ${tr("انجام بده","Do")}</b><p>${esc(x.do)}</p></div><div><b>× ${tr("انجام نده","Avoid")}</b><p>${esc(x.avoid)}</p></div></div>`).join('')}</div><div class="callout">${result.sample_reliable?tr("نمونه برای تحلیل روند قابل اتکاست.","The sample is sufficient for trend analysis."):tr("برای نتیجه معتبرتر حداقل ۷ روز ارزیابی ثبت کن.","Log at least 7 days for a stronger analysis.")}</div>`;
  $("#formDialog").classList.add("open");
};

function compactNewTradeForm(){
  const form=$("#tradeForm");if(!form)return;
  for(const name of ["trade_status","emotion_during","emotion_after"]){form.querySelector(`[name="${name}"]`)?.closest("label")?.remove()}
  const first=form.firstElementChild;if(!form.elements.account_id&&state.accounts?.length){const label=document.createElement("label");label.innerHTML=`${tr("حساب","Account")}<select name="account_id">${state.accounts.map(item=>`<option value="${item.id}" ${item.id===state.activeAccount?'selected':''}>${esc(item.name)}</option>`).join("")}</select>`;form.insertBefore(label,first)}
  if(!form.elements.open_time){const label=document.createElement("label");label.innerHTML=`${tr("زمان بازشدن","Open time")}<input name="open_time" type="datetime-local">`;form.querySelector('[name="close_time"]')?.closest("label")?.before(label)}
  if(!form.elements.emotion_before){const label=document.createElement("label");label.innerHTML=`${tr("احساسات","Emotion")}<select name="emotion_before">${groupedOptions(emotionGroups,"")}</select>`;form.querySelector('[name="close_time"]')?.closest("label")?.after(label)}
  if(!form.elements.execution_grade){const label=document.createElement("label");label.innerHTML=`${tr("کیفیت اجرا","Execution grade")}<select name="execution_grade">${options(["A+","A","B","C","D"],"")}</select>`;form.querySelector('[name="emotion_before"]')?.closest("label")?.after(label)}
  if(!form.elements.risk_percent){const label=document.createElement("label");label.innerHTML=`${tr("درصد بالانس درگیر","Balance at risk %")}<input name="risk_percent" type="number" step=".01">`;form.querySelector('input[name="entry"]')?.closest("label")?.after(label)}
  const detail=document.createElement("details");detail.className="more-fields full";detail.innerHTML=`<summary>${tr("اطلاعات بیشتر","More information")} <span>＋</span></summary><div class="form two"></div>`;const bucket=detail.querySelector("div");
  for(const name of ["entry","exit","risk_percent","emotion_before","open_time","close_time","execution_grade"]){const label=form.querySelector(`[name="${name}"]`)?.closest("label");if(label)bucket.appendChild(label)}
  const image=document.createElement("label");image.className="full file-field trade-image-picker";image.innerHTML=`<span class="image-picker-icon">＋</span><b>${tr("افزودن عکس‌های معامله","Add trade screenshots")}</b><small>${tr("یک یا چند تصویر PNG، JPG یا WebP","One or more PNG, JPG or WebP images")}</small><input name="screenshots" type="file" accept="image/png,image/jpeg,image/webp" multiple>`;
  const submit=form.querySelector('button[type="submit"],button.primary.full');form.insertBefore(detail,submit);
  form.insertBefore(image,submit);image.querySelector("input").addEventListener("change",event=>{const count=event.target.files.length;image.classList.toggle("has-files",count>0);image.querySelector("small").textContent=count?`${number(count)} ${tr("تصویر آمادهٔ آپلود","images ready to upload")}`:tr("یک یا چند تصویر PNG، JPG یا WebP","One or more PNG, JPG or WebP images")});
  form.onsubmit=async event=>{event.preventDefault();const button=form.querySelector("button.primary.full"),files=[...(form.elements.screenshots?.files||[])],data=Object.fromEntries(new FormData(form));delete data.screenshots;if(button)button.disabled=true;try{for(const field of ["open_time","close_time"])if(data[field])data[field]=new Date(data[field]).toISOString();data.source="manual";data.trade_status="Closed";const saved=await api("/api/trades",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});if(!saved.id)throw new Error(tr("شناسه معامله ساخته نشد","Trade ID was not created"));if(files.length){const upload=new FormData();files.forEach(file=>upload.append("files",file,file.name));const response=await fetch(`/api/upload/${saved.id}`,{method:"POST",body:upload});const result=await response.json();if(!response.ok||!result.files?.length)throw new Error(result.error||tr("آپلود تصویر ناموفق بود","Screenshot upload failed"))}closeModal();toast(files.length?tr("معامله و تصاویر ثبت شدند","Trade and screenshots saved"):tr("معامله ثبت شد","Trade saved"));await refresh()}catch(error){toast(error.message)}finally{if(button)button.disabled=false}};
}
const productOpenAdd=window.openAdd;window.openAdd=async()=>{productOpenAdd();compactNewTradeForm();try{const versions=await api("/api/strategy-versions"),form=$("#tradeForm"),setup=form?.elements.setup?.closest("label");if(form&&setup&&!form.elements.strategy_version_id){const label=document.createElement("label");label.innerHTML=`${tr("نسخه استراتژی","Strategy version")}<select name="strategy_version_id"><option value="">${tr("بدون نسخه","No version")}</option>${versions.map(x=>`<option value="${x.id}">${esc(x.playbook_name)} · v${number(x.version)}</option>`).join("")}</select>`;setup.after(label)}}catch(error){console.warn("Strategy versions unavailable",error)}};
const productDetail=window.detail;window.detail=async id=>{await productDetail(id);const box=$("#modal .modalbox");if(!box||box.querySelector(".compact-trade-details"))return;
  for(const name of ["emotion_during","emotion_after"]){box.querySelector(`[name="${name}"]`)?.closest("label")?.remove()}
  const trade=state.trades.find(item=>item.id===id);if(trade){const net=nval(trade.profit)+nval(trade.commission)+nval(trade.swap),costs=document.createElement("div");costs.className="trade-cost-strip";costs.innerHTML=`<span>${tr("سود ناخالص","Gross P/L")}<b class="${nval(trade.profit)>=0?'pos':'neg'}">${money(trade.profit)}</b></span><span>${tr("کمیسیون","Commission")}<b class="${nval(trade.commission)>=0?'pos':'neg'}">${money(trade.commission)}</b></span><span>${tr("سواپ","Swap")}<b class="${nval(trade.swap)>=0?'pos':'neg'}">${money(trade.swap)}</b></span><span>${tr("سود خالص","Net P/L")}<b class="${net>=0?'pos':'neg'}">${money(net)}</b></span>`;box.querySelector(".detail-metrics")?.before(costs)}
  const metricGrid=box.querySelector(".detail-metrics");if(metricGrid&&metricGrid.children.length>4){const extra=document.createElement("details");extra.className="more-fields compact-trade-details";extra.innerHTML=`<summary>${tr("اطلاعات بیشتر معامله","More trade information")} <span>＋</span></summary><div class="detail-metrics"></div>`;const target=extra.querySelector("div");[...metricGrid.children].slice(4).forEach(node=>target.appendChild(node));metricGrid.parentElement.appendChild(extra)}const columns=box.querySelector(":scope > .columns"),review=box.querySelector(":scope > section.panel:last-child");if(columns||review){const extra=document.createElement("details");extra.className="more-fields full-review";extra.innerHTML=`<summary>${tr("جزئیات، تاریخچه و بازبینی","Details, history and review")} <span>＋</span></summary><div></div>`;if(columns)extra.lastElementChild.appendChild(columns);if(review&&review!==metricGrid?.closest("section"))extra.lastElementChild.appendChild(review);box.appendChild(extra)}};

window.deleteChecklist=async id=>{await api(`/api/checklist/${id}`,{method:"DELETE"});toast(tr("قانون حذف شد","Rule removed"));await refresh()};
async function renderChecklistManagement(){const items=await api("/api/checklist");const host=$("#checklist");if(host)host.innerHTML=items.map(x=>`<label class="metricline checklist-item"><span>□ ${esc(x.title)}</span><span class="checklist-controls"><input type="checkbox"><button class="textbtn danger-text" type="button" onclick="deleteChecklist(${x.id})">×</button></span></label>`).join("")||empty(tr("قانونی ثبت نشده است.","No rules yet."))}
const productRefresh=window.refresh;window.refresh=async()=>{await productRefresh();await renderChecklistManagement();renderSessionClock()};

const productSessionClock=renderSessionClock;renderSessionClock=()=>{productSessionClock();const source=$("#sessionClock"),target=$("#dashboardSessions");if(source&&target)target.innerHTML=source.innerHTML};

function setupCalendarDayDetails(){const host=$("#calendarGrid");if(!host||host.dataset.interactive)return;host.dataset.interactive="1";host.addEventListener("click",event=>{const cell=event.target.closest("[data-calendar-day]");if(!cell)return;const day=cell.dataset.calendarDay,rows=(state.trades||[]).filter(item=>String(item.close_time||item.open_time||item.created_at||"").slice(0,10)===day),net=rows.reduce((sum,item)=>sum+nval(item.profit)+nval(item.commission)+nval(item.swap),0);const list=rows.map(item=>`<div class="metricline"><span><b>${esc(item.symbol)}</b> · ${esc(item.side||"")}</span><b class="${nval(item.profit)+nval(item.commission)+nval(item.swap)>=0?'pos':'neg'}">${money(nval(item.profit)+nval(item.commission)+nval(item.swap))}</b></div>`).join("")||empty(tr("در این روز معامله‌ای ثبت نشده است.","No trades were recorded on this day."));$("#formDialogTitle").textContent=tr("جزئیات روز","Day details")+` · ${day}`;$("#formDialogBody").innerHTML=`<div class="day-review-summary"><b>${number(rows.length)} ${tr("معامله","trades")}</b><strong class="${net>=0?'pos':'neg'}">${money(net)}</strong></div>${list}`;$("#formDialog").classList.add("open")})}

function setupAnalysisExport(){const hero=$("#analytics .page-hero");if(!hero||$("#analysisExport"))return;const button=document.createElement("button");button.id="analysisExport";button.className="outline";button.textContent=tr("خروجی مرور حرفه‌ای","Export review");button.onclick=()=>{const symbols=[...new Set((state.trades||[]).map(item=>item.symbol).filter(Boolean))].sort();formDialog(tr("ساخت گزارش مرور معاملات","Build trade review report"),`<form class="form"><label>${tr("بازه گزارش","Report period")}<select name="period"><option value="week">${tr("هفتگی","Weekly")}</option><option value="month" selected>${tr("ماهانه","Monthly")}</option><option value="quarter">${tr("سه‌ماهه","Quarterly")}</option><option value="all">${tr("همه معاملات","All trades")}</option></select></label><label>${tr("نماد","Symbol")}<select name="symbol"><option value="">${tr("همه نمادها","All symbols")}</option>${symbols.map(symbol=>`<option value="${esc(symbol)}">${esc(symbol)}</option>`).join("")}</select></label><label class="metricline"><span>${tr("تصاویر معاملات در گزارش باشد","Include trade screenshots")}</span><input type="checkbox" name="images" checked></label><div class="report-actions"><button class="outline" type="button" data-html>HTML</button><button class="primary" type="submit">${tr("PDF / چاپ","PDF / Print")}</button></div></form>`,async data=>{const query=new URLSearchParams({period:data.period,symbol:data.symbol||"",images:data.images?"1":"0",print:"1"});window.open(`/api/review-report?${query}`,"_blank","noopener");closeFormDialog()});const form=$("#formDialogBody form");form.querySelector("[data-html]").onclick=()=>{const data=Object.fromEntries(new FormData(form)),query=new URLSearchParams({period:data.period,symbol:data.symbol||"",images:data.images?"1":"0",download:"1"});window.location.assign(`/api/review-report?${query}`);closeFormDialog()}};hero.appendChild(button)}

function vectorIcon(path){return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`}
function setupVectorIcons(){const icons={overview:"M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z",journal:"M5 4h14v16H5z M8 8h8 M8 12h8 M8 16h5",analytics:"M4 19V9 M10 19V5 M16 19v-7 M22 19H2",calendar:"M4 5h16v16H4z M8 3v4 M16 3v4 M4 10h16",discipline:"M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z",settings:"M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M19 12l2-1-2-4-2 1-2-2-1 2h-4l-1-2-4 2 1 2-2 2 2 4 2-1 2 2-1 2h4l1 2 4-2-1-2z",tools:"M14 6l4-4 4 4-4 4z M4 14h10v6H4z"};$$('[data-page] i,[data-mobile-page] i').forEach(node=>{const button=node.closest('[data-page],[data-mobile-page]'),name=button?.dataset.page||button?.dataset.mobilePage,path=icons[name]||icons.tools;node.innerHTML=vectorIcon(path);node.classList.add("vector-icon")})}

setupProductNavigation();setupMobileNavigation();setupWorkspaceLevels();setupBrand();setupDashboard();setupHeaderProfile();setupCalendarControls();setupCalendarDayDetails();setupAnalysisExport();setupVectorIcons();setupUserPreferences();const websyncHelp=$(".websync-settings>p");if(websyncHelp)websyncHelp.innerHTML=tr("فقط کلید شخصی همین بخش را در ورودی <b>ApiKey</b> اکسپرت قرار بده.","Paste only this personal key into the Expert's <b>ApiKey</b> input.");setupBacktestSymbolSearch();const dailyMood=$("#reviewForm [name=mood]");if(dailyMood)dailyMood.innerHTML=groupedOptions(emotionGroups,dailyMood.value);applyPreferences();renderSessionClock();setTimeout(renderChecklistManagement,800);

/* Intelligent screenshot import (client-side OCR keeps images local). */
function loadTesseract(){return new Promise((resolve,reject)=>{if(window.Tesseract)return resolve(window.Tesseract);const script=document.createElement("script");script.src="https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";script.onload=()=>resolve(window.Tesseract);script.onerror=()=>reject(new Error(tr("بارگذاری موتور OCR ناموفق بود","Could not load OCR engine")));document.head.appendChild(script)})}
function normalizeOcrNumber(value){
  let cleaned=String(value||"").replace(/[\s\u00a0]/g,"").replace(/[−–—]/g,"-");
  if(cleaned.includes(",")&&!cleaned.includes("."))cleaned=cleaned.replace(",",".");
  else cleaned=cleaned.replace(/,/g,"");
  const number=Number(cleaned);return Number.isFinite(number)?number:null
}
function normalizeOcrText(text){return String(text||"").replace(/\r/g,"").replace(/[−–—]\s*>/g,"->").replace(/[→⇒]/g,"->").replace(/US3[O0](?:\s*)CASH/gi,"US30CASH").replace(/\bXA[UO]USD\b/gi,"XAUUSD").replace(/\bse[l1][l1]\b/gi,"sell").replace(/\bbu[yv]\b/gi,"buy")}
function ocrTextToTrades(text){
  const source=normalizeOcrText(text),rows=[],seen=new Set();
  // A real MetaTrader position row always starts with symbol + side + volume.
  // Splitting on those anchors prevents dates, prices and account totals from
  // being interpreted as additional trades.
  const header=/\b([A-Z][A-Z0-9._-]{2,15})\s*[,;:]?\s*(buy|sell)\s+([0-9]+(?:[.,][0-9]+)?)/gi,matches=[...source.matchAll(header)];
  const ignored=new Set(["POSITIONS","ORDERS","DEALS","PROFIT","DEPOSIT","SWAP","COMMISSION","BALANCE","HISTORY"]);
  for(let index=0;index<matches.length;index++){
    const match=matches[index],symbol=match[1].toUpperCase().replace(/[^A-Z0-9._-]/g,""),side=match[2].toUpperCase(),volume=normalizeOcrNumber(match[3]);
    if(ignored.has(symbol)||volume===null||volume<=0||volume>1000)continue;
    const block=source.slice(match.index,index+1<matches.length?matches[index+1].index:source.length),timeMatch=block.match(/20\d{2}[./-]\d{2}[./-]\d{2}\s+\d{2}:\d{2}(?::\d{2})?/),time=timeMatch?timeMatch[0].replace(/\//g,"."):"";
    const pricePattern=/([0-9]{1,3}(?:[ \u00a0]\d{3})*(?:[.,]\d+)|[0-9]+(?:[.,]\d+))\s*->\s*([0-9]{1,3}(?:[ \u00a0]\d{3})*(?:[.,]\d+)|[0-9]+(?:[.,]\d+))/i,prices=block.match(pricePattern),entry=prices?normalizeOcrNumber(prices[1]):null,exit=prices?normalizeOcrNumber(prices[2]):null;
    const tail=prices?block.slice((prices.index||0)+prices[0].length):block.slice(match[0].length),profitCandidates=(tail.match(/[+-]?\s*\d+(?:[.,]\d+)?/g)||[]).map(normalizeOcrNumber).filter(value=>value!==null),profit=profitCandidates.length?profitCandidates.at(-1):0;
    if(!time&&!prices)continue;
    const key=[symbol,side,volume,time,entry??"",exit??""].join("|");if(seen.has(key))continue;seen.add(key);
    const ticket=`OCR-${(time||"unknown").replace(/\D/g,"")}-${symbol}-${rows.length+1}`;rows.push({ticket,symbol,side,volume,time,entry:entry??"",exit:exit??"",profit})
  }
  return rows
}
function ocrTextToCsv(text){const rows=ocrTextToTrades(text);return ["Ticket,Symbol,Side,Volume,Close Time,Open Price,Close Price,Profit"].concat(rows.map(row=>[row.ticket,row.symbol,row.side,row.volume,row.time,row.entry,row.exit,row.profit].map(value=>String(value).replace(/,/g," ")).join(","))).join("\n")}
function ocrBreakdown(rows){const counts={};for(const row of rows)counts[row.symbol]=(counts[row.symbol]||0)+1;return Object.entries(counts).map(([symbol,count])=>`${symbol} ×${number(count)}`).join(" · ")}
async function prepareMobileOcrImage(file){
  const bitmap=await createImageBitmap(file),scale=Math.max(1.5,Math.min(2.4,2200/bitmap.width)),canvas=document.createElement("canvas");canvas.width=Math.round(bitmap.width*scale);canvas.height=Math.round(bitmap.height*scale);
  const context=canvas.getContext("2d",{willReadFrequently:true});context.imageSmoothingEnabled=true;context.imageSmoothingQuality="high";context.drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close?.();
  const image=context.getImageData(0,0,canvas.width,canvas.height),pixels=image.data;
  // MetaTrader mobile history uses a dark background and white/red/blue text.
  // Invert and strengthen luminance so all three text colors become readable
  // black glyphs without relying on their hue.
  for(let index=0;index<pixels.length;index+=4){const luminance=.2126*pixels[index]+.7152*pixels[index+1]+.0722*pixels[index+2],value=255-Math.max(0,Math.min(255,(luminance-18)*2.15));pixels[index]=pixels[index+1]=pixels[index+2]=value}
  context.putImageData(image,0,0);return canvas
}
function setupSmartImport(){
  const input=$("#importFile"),form=$("#importForm");if(!input||!form)return;input.accept=".csv,.txt,.xlsx,.html,.htm,.pdf,image/png,image/jpeg,image/webp";const hint=$("#dropzone small");if(hint)hint.textContent="CSV · XLSX · HTML · TXT · PDF · PNG/JPG (OCR)";const original=form.onsubmit;if(!$("#importEvidence")){const evidence=document.createElement("label");evidence.className="import-evidence";evidence.innerHTML=`<span>${tr("تصاویر چارت برای معاملات دستی (اختیاری)","Chart screenshots for manual imports (optional)")}</span><small>${tr("این تصاویر به معاملات جدید همین فایل پیوست می‌شوند.","These images will be attached to newly imported trades.")}</small><input id="importEvidence" type="file" accept="image/png,image/jpeg,image/webp" multiple>`;form.querySelector("button")?.before(evidence);evidence.querySelector("input").onchange=event=>{state.importEvidence=[...event.target.files];evidence.classList.toggle("has-files",state.importEvidence.length>0)}}
  form.onsubmit=async event=>{const file=input.files[0];if(!file||!file.type.startsWith("image/"))return original.call(form,event);event.preventDefault();const preview=$("#importPreview");preview.innerHTML='<div class="insight">'+tr("در حال خواندن تصویر و تشخیص ردیف‌های واقعی معامله…","Reading screenshot and detecting real position rows…")+"</div>";try{const engine=await loadTesseract(),ocrImage=await prepareMobileOcrImage(file),result=await engine.recognize(ocrImage,"eng",{logger:status=>{if(status.status==="recognizing text")preview.textContent="OCR "+Math.round(status.progress*100)+"%"}}),trades=ocrTextToTrades(result.data.text),csvText=ocrTextToCsv(result.data.text),detected=trades.length;if(!detected)throw new Error(tr("معامله قابل‌اعتمادی در تصویر پیدا نشد؛ تصویر واضح‌تر یا گزارش HTML/XLSX استفاده کن.","No reliable trade was detected; use a clearer image or HTML/XLSX report."));state.importFile=new File([csvText],file.name.replace(/\.[^.]+$/,"")+"_ocr.csv",{type:"text/csv"});state.importScreenshot=file;const data=new FormData();data.append("file",state.importFile);const response=await api("/api/imports/preview",{method:"POST",body:data});preview.innerHTML=previewMarkup(response)+`<div class="callout"><b>${number(detected)} ${tr("معامله واقعی","real trades")}</b><br>${esc(ocrBreakdown(trades))}<br>${tr("خلاصه حساب و ردیف‌های تکراری وارد نمی‌شوند. تصویر اصلی نیز به معاملات واردشده پیوست می‌شود.","Account totals and duplicate rows are ignored. The original screenshot will also be attached to imported trades.")}</div>`;$("#commitImport")?.addEventListener("click",commitImport)}catch(error){state.importScreenshot=null;preview.innerHTML='<div class="insight high">'+esc(error.message)+"</div>"}};
}
setupSmartImport();

/* 100 bilingual trading reminders, shuffled without immediate repetition. */
const tradingQuotes=[
["سرمایه را حفظ کن؛ فرصت بعدی همیشه می‌رسد.","Protect capital; another opportunity always arrives."],
["یک معامله خوب، معامله‌ای است که طبق پلن اجرا شده باشد.","A good trade is one executed according to plan."],
["بازار به تو بدهکار نیست.","The market owes you nothing."],
["قبل از ورود، محل خروج را مشخص کن.","Define the exit before entering."],
["ریسک کوچک، عمر معاملاتی بلند می‌سازد.","Small risk builds a long trading career."],
["صبر هم یک پوزیشن است.","Patience is also a position."],
["نداشتن معامله بهتر از معامله بی‌کیفیت است.","No trade is better than a poor trade."],
["فرآیند را کنترل کن؛ نتیجه را بازار تعیین می‌کند.","Control the process; the market decides the outcome."],
["بعد از زیان، حجم را افزایش نده.","Never increase size after a loss."],
["سود خوب از تصمیم خوب می‌آید، نه هیجان زیاد.","Good profits come from good decisions, not high emotion."],
["یک ستاپ واضح به توضیح پیچیده نیاز ندارد.","A clear setup does not need a complicated explanation."],
["حد ضرر هزینه کسب‌وکار توست.","A stop loss is a cost of doing business."],
["به جای پیش‌بینی، به قیمت واکنش نشان بده.","React to price instead of predicting it."],
["ثبات از هیجان ارزشمندتر است.","Consistency is more valuable than excitement."],
["کیفیت اجرا مهم‌تر از تعداد معاملات است.","Execution quality matters more than trade count."],
["اگر ریسک را نمی‌فهمی، وارد نشو.","If you do not understand the risk, do not enter."],
["بازار همیشه هست؛ سرمایه شاید نباشد.","The market will remain; your capital might not."],
["زیان کوچک را به زیان بزرگ تبدیل نکن.","Do not turn a small loss into a large one."],
["سود را مجبور نکن؛ اجازه بده شکل بگیرد.","Do not force profit; let it develop."],
["قانونی که ثبت نشده، به‌راحتی شکسته می‌شود.","A rule not written down is easily broken."],
["هر ورود باید یک دلیل قابل‌اندازه‌گیری داشته باشد.","Every entry needs a measurable reason."],
["خستگی یک سیگنال توقف است.","Fatigue is a stop signal."],
["فومو دلیل ورود نیست.","FOMO is not an entry signal."],
["انتقام از بازار فقط به حساب تو آسیب می‌زند.","Revenge trading only damages your account."],
["بهترین معامله ممکن است معامله‌ای باشد که نگرفتی.","Your best trade may be the one you skipped."],
["اول بقا، بعد رشد.","Survival first, growth second."],
["حجم باید از ریسک بیاید، نه از اعتمادبه‌نفس.","Position size should come from risk, not confidence."],
["یک روز بد، مجوز شکستن پلن نیست.","A bad day is not permission to break the plan."],
["بردهای متوالی تضمین معامله بعدی نیستند.","A winning streak does not guarantee the next trade."],
["بازبینی صادقانه، مزیت معاملاتی می‌سازد.","Honest review creates trading edge."],
["قبل از بازار، سناریو بنویس.","Write scenarios before the market opens."],
["در زمان خبر، اسپرد و رفتار قیمت تغییر می‌کند.","Spreads and price behavior change around news."],
["به یک کندل اجازه نده پلنت را عوض کند.","Do not let one candle rewrite your plan."],
["ورود دیرهنگام معمولاً ریسک بدتری دارد.","Late entries usually carry worse risk."],
["برای جبران، معامله نکن.","Do not trade to make money back."],
["اگر شک داری، حجم را کم کن یا کنار بایست.","When uncertain, reduce size or stand aside."],
["سود تحقق‌نیافته هنوز سود قطعی نیست.","Unrealized profit is not secured profit."],
["به حد ضرری که تعیین کردی احترام بگذار.","Respect the stop you defined."],
["پلن ساده‌ای که اجرا شود از پلن پیچیده بهتر است.","A simple executed plan beats a complex ignored one."],
["بازارهای خنثی به صبر بیشتری نیاز دارند.","Range-bound markets demand more patience."],
["روند دوست توست تا زمانی که ساختار تغییر کند.","The trend is your friend until structure changes."],
["هر شکست، شکست معتبر نیست.","Not every breakout is valid."],
["تأیید قیمت از حدس تو مهم‌تر است.","Price confirmation matters more than your guess."],
["معامله را با امید مدیریت نکن.","Do not manage a trade with hope."],
["ضرر بخشی از بازی احتمالات است.","Losses are part of the probability game."],
["یک معامله هویت تو را تعریف نمی‌کند.","One trade does not define you."],
["آرامش قبل از ورود یک مزیت است.","Calm before entry is an edge."],
["بعد از سه تصمیم ضعیف، توقف کن.","Pause after three poor decisions."],
["ژورنال، حافظه دقیق معامله‌گر است.","A journal is a trader's accurate memory."],
["چیزی را که اندازه نمی‌گیری، نمی‌توانی بهتر کنی.","You cannot improve what you do not measure."],
["ریسک ثابت، مقایسه عملکرد را واقعی می‌کند.","Consistent risk makes performance comparable."],
["سود بزرگ نباید یک خطای بد را توجیه کند.","A large win must not justify a bad mistake."],
["زیان طبق پلن می‌تواند معامله خوبی باشد.","A planned loss can still be a good trade."],
["سود خارج از پلن می‌تواند تصمیم بدی باشد.","An unplanned win can still be a bad decision."],
["اول ساختار، بعد نقطه ورود.","Structure first, entry second."],
["حد سود را بر اساس منطق بازار تعیین کن.","Set targets using market logic."],
["در بازار کم‌حجم، انتظار حرکت تمیز نداشته باش.","Do not expect clean moves in thin markets."],
["هم‌زمان چند فرضیه متناقض را معامله نکن.","Do not trade multiple conflicting hypotheses."],
["به داده بیشتر از احساس اعتماد کن.","Trust data more than emotion."],
["اگر پلن تغییر کرد، دلیلش را ثبت کن.","If the plan changes, document why."],
["معامله‌گری مسابقه سرعت نیست.","Trading is not a speed contest."],
["فرصت از دست‌رفته زیان نیست.","A missed opportunity is not a loss."],
["در اوج هیجان تصمیم تازه نگیر.","Do not make new decisions at peak emotion."],
["پس از سود بزرگ، همان ریسک قبلی را حفظ کن.","Keep the same risk after a large win."],
["پس از ضرر بزرگ، اول ذهن را بازتنظیم کن.","Reset your mind after a large loss."],
["ورود خوب بدون مدیریت خوب کافی نیست.","A good entry is not enough without good management."],
["نقدشوندگی را قبل از حجم بررسی کن.","Check liquidity before choosing size."],
["به همبستگی پوزیشن‌ها توجه کن.","Account for correlation between positions."],
["ریسک پنهان چند معامله مشابه را جمع بزن.","Add up the hidden risk of similar trades."],
["نتیجه کوتاه‌مدت، کیفیت سیستم را ثابت نمی‌کند.","Short-term results do not prove system quality."],
["برای ارزیابی، نمونه کافی جمع کن.","Collect a sufficient sample before judging."],
["ستاپ ضعیف با حجم بیشتر بهتر نمی‌شود.","More size cannot improve a weak setup."],
["بهترین ساعت خودت را با داده پیدا کن.","Use data to find your best trading hours."],
["شرایط بازار را با استراتژی هماهنگ کن.","Match the strategy to market conditions."],
["وقتی شرایط عوض شد، تعصب را رها کن.","Drop your bias when conditions change."],
["نقطه سربه‌سر همیشه تصمیم بدون ریسک نیست.","Moving to breakeven is not always risk-free."],
["خروج زودهنگام را مثل ورود بد بررسی کن.","Review premature exits like poor entries."],
["به معامله برنده فضای تنفس بده.","Give a winning trade room to breathe."],
["معامله باز را لحظه‌به‌لحظه قضاوت نکن.","Do not judge an open trade tick by tick."],
["هزینه کمیسیون را در مزیت سیستم حساب کن.","Include commission in your system edge."],
["اسلیپیج بخشی از اجرای واقعی است.","Slippage is part of real execution."],
["بازده خالص مهم‌تر از سود ناخالص است.","Net return matters more than gross profit."],
["درصد برد بدون نسبت سود به زیان کامل نیست.","Win rate is incomplete without payoff ratio."],
["افت سرمایه را قبل از وقوع بپذیر.","Accept drawdown before it occurs."],
["سقف زیان روزانه از تصمیم‌های احساسی جلوگیری می‌کند.","A daily loss limit prevents emotional decisions."],
["پس از رسیدن به سقف زیان، پلتفرم را ببند.","Close the platform after hitting the loss limit."],
["برای هر سشن هدف فرایندی داشته باش.","Set a process goal for every session."],
["مقایسه خودت با دیگران نویز ایجاد می‌کند.","Comparing yourself with others creates noise."],
["سرمایه ذهنی را مثل سرمایه مالی حفظ کن.","Protect mental capital like financial capital."],
["خواب ضعیف، کیفیت تصمیم را پایین می‌آورد.","Poor sleep lowers decision quality."],
["تمرکز محدود است؛ آن را خرج ستاپ‌های برتر کن.","Focus is limited; spend it on your best setups."],
["قبل از کلیک، یک بار دیگر ریسک را بخوان.","Read the risk once more before clicking."],
["چک‌لیست برای روزهای سخت ساخته شده است.","Checklists are built for difficult days."],
["قانون توقف، بخشی از استراتژی است.","A stop rule is part of the strategy."],
["حرکت سریع الزاماً فرصت خوب نیست.","A fast move is not automatically a good opportunity."],
["دنبال قیمت ندو؛ منتظر ناحیه خودت بمان.","Do not chase price; wait for your area."],
["ورود مجدد باید دلیل تازه داشته باشد.","A re-entry needs a fresh reason."],
["هر روز برای معامله مناسب نیست.","Not every day is suitable for trading."],
["حفظ انضباط، سود مرکب واقعی می‌سازد.","Maintaining discipline creates true compounding."],
["مزیت کوچک با اجرای مداوم قدرتمند می‌شود.","A small edge becomes powerful through consistency."]
];
let quoteDeck=[],quoteTimer;
function renderHeroQuote(reset=false){const host=$("#heroQuote");if(!host)return;if(reset||!quoteDeck.length){quoteDeck=[...Array(tradingQuotes.length).keys()];for(let i=quoteDeck.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[quoteDeck[i],quoteDeck[j]]=[quoteDeck[j],quoteDeck[i]]}}const quote=tradingQuotes[quoteDeck.pop()];host.classList.remove("quote-in");requestAnimationFrame(()=>{host.textContent=state.lang==="fa"?quote[0]:quote[1];host.classList.add("quote-in")})}
function setupTradingQuotes(){const hero=$("#overview .hero-card>div");if(!hero||$("#heroQuote"))return;const date=$("#welcomeDate");date?.classList.add("hero-date");const quote=document.createElement("p");quote.id="heroQuote";quote.className="hero-quote";hero.insertBefore(quote,date);renderHeroQuote(true);clearInterval(quoteTimer);quoteTimer=setInterval(renderHeroQuote,9000)}
setupTradingQuotes();

/* Complete language pass for legacy static labels and dynamically inserted UI. */
const fullTranslations=new Map(Object.entries({
  "میزکار":"Workspace","ژورنال معاملات":"Trade journal","مرکز تحلیل":"Analytics","تقویم معاملاتی":"Trading calendar","رفتار و روان‌شناسی":"Psychology","روانشناسی":"Psychology","حساب‌ها و چالش‌ها":"Accounts & challenges","یادداشت حرفه‌ای":"Professional notes","ابزارهای روزانه":"Daily tools","مرکز ورود اطلاعات":"Data hub","پایگاه داده‌ها":"Data hub","برنامه و هدف":"Plans & goals","تنظیمات":"Settings","بک‌تست و ری‌پلی":"Backtest & Replay","ابزارها":"Tools","معامله جدید":"New trade","خلاصه عملکرد":"Performance summary","آخرین معاملات":"Recent trades","همه معاملات":"All trades","فیلترها":"Filters","جستجو":"Search","نماد":"Symbol","همه":"All","خرید":"Buy","فروش":"Sell","از تاریخ":"From","تا تاریخ":"To","اعمال فیلتر":"Apply filters","پاک کردن":"Clear","خروجی گزارش":"Export report","ورود اطلاعات":"Import data","افزودن":"Add","ذخیره":"Save","حذف":"Delete","بستن":"Close","اطلاعات بیشتر":"More information","ثبت روانشناسی روزانه":"Daily psychology","تحلیل رفتاری":"Behavior analysis","جلسه‌های بازار":"Market sessions","سشن‌های بازار":"Market sessions","چک‌لیست قبل از معامله":"Pre-trade checklist","سود خالص":"Net P/L","نرخ برد":"Win rate","ضریب سود":"Profit factor","امید ریاضی":"Expectancy","افت سرمایه":"Drawdown","پایبندی به پلن":"Plan adherence","تنظیمات ظاهری":"Appearance","زبان":"Language","تم":"Theme","روشن":"Light","تاریک":"Dark","تاریخ":"Date","توضیحات":"Notes","ثبت":"Save","نام حساب":"Account name","بروکر":"Broker","بالانس":"Balance","کمیسیون":"Commission","سواپ":"Swap","سود":"Profit","زیان":"Loss","وضعیت":"Status","فعال":"Active","آرشیو":"Archive","گزارش‌ها":"Reports","فایل را انتخاب کنید":"Choose a file","پیش‌نمایش":"Preview","تأیید ورود":"Confirm import"
}));
Object.entries({
  "فضای کاری":"WORKSPACE","بینش":"INSIGHTS","مدیریت":"MANAGEMENT","حساب اصلی":"Main account","همه حساب‌ها":"All accounts","بازارها":"Markets","ساده":"Simple","پیشرفته":"Advanced","حرفه‌ای":"Professional","شخصی‌سازی داشبورد":"Customize dashboard","مرور معاملات ←":"Review trades →","کنترل روزانه":"Daily control","آمادگی قبل از بازار":"Pre-market readiness","هفتگی و ماهانه":"Weekly and monthly","بازکردن ژورنال":"Open journal","معاملات و تصاویر":"Trades and screenshots","ورود و گزارش‌گیری":"Import and reporting","بر اساس ساعت UTC":"Based on UTC","نمادهای انتخابی و داده بازار":"Selected symbols and market data","منحنی سرمایه":"Equity curve","روند سود و زیان تحقق‌یافته":"Realized performance over time","کیفیت فرآیند":"Process quality","مستقل از نتیجه مالی":"Independent of P/L","معاملات اخیر":"Recent trades","مرور سریع موقعیت و نتیجه":"Quick review of position and result","مشاهده همه ←":"View all →","هدف، افت و محدودیت روزانه":"Target, drawdown and daily limits","مدیریت ←":"Manage →","هر معامله یک پرونده کامل و قابل جست‌وجو":"A complete, searchable record for every trade","ثبت روز بدون معامله":"Log a no-trade day","همه ستاپ‌ها":"All setups","نشان‌شده":"Bookmarked","سطل زباله":"Trash","مرکز تحلیل حرفه‌ای":"Professional analytics","عملکرد، اجرا، زمان، روان‌شناسی و ریسک را جدا از هم بررسی کن.":"Analyze performance, execution, timing, psychology and risk separately.","عملکرد":"Performance","کیفیت اجرا":"Execution quality","زمان و سشن":"Timing & sessions","ریسک و بقا":"Risk & survival","سناریو و Edge":"Scenarios & edge","رتبه‌بندی ستاپ‌ها":"Setup ranking","عملکرد نمادها":"Symbol performance","عملکرد سشن‌ها":"Session performance","عملکرد تایم‌فریم‌ها":"Timeframe performance","روان‌شناسی":"Psychology","احساس و نتیجه":"Emotion & outcome","هزینه اشتباهات":"Cost of mistakes","نشانه‌های رفتاری":"Behavioral signals","تقویم معاملاتی":"Trading calendar","نتیجه، تراکم و روزهای استراحت را کنار هم ببین.":"See results, activity and rest days together.","روزهای بدون معامله":"No-trade days","ارزیابی روزانه":"Daily review","حالت ذهنی":"Mood","تمرکز ۱–۵":"Focus 1–5","انضباط ۱–۵":"Discipline 1–5","خواب ۱–۵":"Sleep 1–5","انرژی ۱–۵":"Energy 1–5","استرس ۱–۵":"Stress 1–5","بازنگری":"Review","درس امروز":"Today's lesson","ذخیره ارزیابی":"Save review","قوانینی که باید قبل از ورود تیک بخورند":"Rules to confirm before entry","روند آمادگی":"Readiness trend","حساب‌ها و چالش‌ها":"Accounts & challenges","حساب جدید":"New account","مقایسه حساب‌ها":"Account comparison","بازده، نرخ برد و ریسک":"Return, win rate and risk","ایده، قانون، Lesson و بررسی هفتگی را در یک دفتر مستقل نگه دار.":"Keep ideas, rules, lessons and weekly reviews in one notebook.","یادداشت":"Note","جست‌وجوی یادداشت…":"Search notes…","عنوان یادداشت":"Note title","سنجاق":"Pin","ذخیره یادداشت":"Save note","شروع ضبط":"Start recording","گزارش‌گیری و خروجی":"Reports & export","خروجی کامل داده و گزارش امن برای مربی":"Complete data export and a secure coach report","آپلود گزارش":"Upload report","فایل گزارش را انتخاب یا اینجا رها کن":"Choose a report or drop it here","بررسی هوشمند فایل":"Analyze file","پیش‌نمایش امن":"Safe preview","هیچ معامله‌ای بدون تأیید ثبت نمی‌شود.":"No trade is saved without confirmation.","تاریخچه Import":"Import history","قابل بازگشت و دارای گزارش خطا":"Reversible with error reporting","پلن و اهداف":"Plans & goals","قوانین را قبل از نتیجه تعریف کن.":"Define rules before outcomes.","اهداف قابل‌اندازه‌گیری":"Measurable goals","افزودن هدف":"Add goal","اتصال MT5":"MT5 connection","همگام‌سازی MT5":"Sync MT5","سطح فضای کاری":"Workspace level","ظاهر":"Appearance","تغییر پوسته":"Change theme","نصب اپ روی دستگاه":"Install app","اطلاعات بیشتر معامله":"More trade information","جزئیات، تاریخچه و بازبینی":"Details, history and review","خلاصه خودکار عملکرد":"Automatic performance summary","تصاویر M5 و H1":"M5 & H1 screenshots","اجرای دقیق و ساختار بازار":"Execution and market structure","افزودن تصویر":"Add image","جزئیات معامله":"Trade details","تاریخچه فعالیت":"Activity history","یادداشت جدید":"New note","ثبت در تاریخچه":"Add to history","بازبینی حرفه‌ای":"Professional review","دلیل ورود":"Entry rationale","دلیل خروج":"Exit rationale","درس معامله":"Trade lesson","ذخیره بازبینی":"Save review","درصد بالانس درگیر":"Balance at risk %","زمان بازشدن":"Open time","زمان بسته‌شدن":"Close time","احساسات":"Emotion","جهت":"Side","حجم":"Volume","حساب":"Account","حد ضرر":"Stop loss","حد سود":"Take profit","ذخیره معامله":"Save trade","اضافه‌کردن عکس":"Add screenshots","عکس‌های معامله":"Trade screenshots"
}).forEach(([fa,en])=>fullTranslations.set(fa,en));
[
  ["زمان بازار، نمادهای منتخب و ریتم معاملات را یک‌جا ببین.","See market hours, selected symbols and your trading rhythm together."],
  ["رویدادهای اقتصادی، گزارش مربی و ابزارهای حرفه‌ای.","Economic events, coach reports and professional tools."],
  ["عملکرد، ریسک و پرونده کامل معاملات در یک‌جا","Performance, risk and complete trade records in one place"],
  ["خلاصه عملکرد ژورنال","Journal performance summary"],
  ["سشن‌های معاملاتی","Trading sessions"],
  ["دیده‌بان بازار","Market Watch"]
].forEach(([fa,en])=>fullTranslations.set(fa,en));
const placeholderTranslations=new Map(Object.entries({"نماد، ستاپ، توضیح یا تیکت…":"Symbol, setup, notes or ticket…","جست‌وجوی یادداشت…":"Search notes…","عنوان یادداشت":"Note title","مشاهده، فرضیه، شواهد و اقدام بعدی…":"Observation, hypothesis, evidence and next action…","مثلاً خبر پرریسک در ۳۰ دقیقه آینده نیست":"e.g. No high-impact news in the next 30 minutes"}));
const reverseTranslations=new Map([...fullTranslations].map(([fa,en])=>[en,fa]));
function applyFullLanguage(){
  document.documentElement.lang=state.lang;document.documentElement.dir=state.lang==="fa"?"rtl":"ltr";
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,{acceptNode:node=>/^(SCRIPT|STYLE|TEXTAREA)$/.test(node.parentElement?.tagName||"")?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT});
  while(walker.nextNode()){const node=walker.currentNode,raw=node.nodeValue,trimmed=raw.trim();if(!trimmed)continue;if(node._faOriginal===undefined)node._faOriginal=state.lang==="en"?(reverseTranslations.get(trimmed)||trimmed):trimmed;const fa=node._faOriginal,en=fullTranslations.get(fa);if(state.lang==="en"&&en)node.nodeValue=raw.replace(trimmed,en);else if(state.lang==="fa"&&trimmed!==fa)node.nodeValue=raw.replace(trimmed,fa)}
  document.querySelectorAll("[data-fa][data-en]").forEach(node=>{node.textContent=state.lang==="fa"?node.dataset.fa:node.dataset.en});
  document.querySelectorAll("[placeholder]").forEach(node=>{if(node._faPlaceholder===undefined)node._faPlaceholder=node.placeholder;const translated=placeholderTranslations.get(node._faPlaceholder);node.placeholder=state.lang==="en"&&translated?translated:node._faPlaceholder});
  const dateNode=$("#welcomeDate");if(dateNode){const calendar=localStorage.getItem("td-calendar")==="persian"?"persian":"gregory",locale=state.lang==="fa"?`fa-IR-u-ca-${calendar}`:`en-US-u-ca-${calendar}`;dateNode.textContent=new Date().toLocaleDateString(locale,{weekday:"long",year:"numeric",month:"long",day:"numeric"})}
  renderHeroQuote(true);
}
const languagePreferences=applyPreferences;applyPreferences=()=>{languagePreferences();applyFullLanguage()};
const languageRefresh=window.refresh;window.refresh=async()=>{await languageRefresh();applyFullLanguage()};
$("#theme")?.addEventListener("click",()=>setTimeout(renderTradingViewWatch,20));
applyFullLanguage();

async function setupWebSyncProfile(){
  const key=$("#expertApiKey");if(!key)return;
  const expertActions=$("#copyExpertConfig").parentElement;
  if(!$("#downloadWebSync")){
    const download=document.createElement("a");download.id="downloadWebSync";download.className="outline button-link";
    download.href="/downloads/TradeDeskPro_WebSync.ex5";download.download="TradeDeskPro_WebSync.ex5";
    download.textContent=tr("دانلود اکسپرت","Download Expert");expertActions.insertBefore(download,$("#rotateApiKey"));
  }
  const status=$("#expertKeyStatus");
  try{
    const profile=await api("/api/profile");key.value=profile.api_key||"";$("#profileName").textContent=profile.username?`${tr("حساب","Account")}: ${profile.username}`:"";
    $("#logoutButton").hidden=!profile.multiuser;
    status.textContent=key.value?tr("کلید شخصی حساب بارگذاری شد.","Personal account key loaded."):tr("کلید حساب در دسترس نیست.","Account key is unavailable.");
  }catch(error){key.value="";status.textContent=tr("دریافت کلید ناموفق بود؛ صفحه را تازه‌سازی کن.","Could not load the key; refresh the page.")}
  $("#toggleApiKey").onclick=()=>{key.type=key.type==="password"?"text":"password";$("#toggleApiKey").textContent=key.type==="password"?tr("نمایش","Show"):tr("پنهان","Hide")};
  $("#copyExpertUrl").onclick=async()=>{await navigator.clipboard.writeText($("#expertServerUrl").value);toast(tr("آدرس سرور کپی شد","Server URL copied"))};
  $("#copyExpertConfig").onclick=async()=>{await navigator.clipboard.writeText(key.value);toast(tr("فقط API Key کپی شد؛ آن را در ورودی ApiKey بگذار","API Key copied; paste it into the ApiKey input"))};
  $("#testExpertKey").onclick=async()=>{const button=$("#testExpertKey");button.disabled=true;status.textContent=tr("در حال تست کلید…","Testing key…");try{const response=await fetch("/api/mt5/auth-check",{method:"POST",headers:{"X-API-Key":key.value,"Accept":"application/json"}});const result=await response.json();if(!response.ok)throw new Error(result.error||"Invalid API key");status.innerHTML=`<b class="pos">${tr("✓ کلید معتبر است و API اکسپرت آماده است.","✓ Key is valid and the Expert API is ready.")}</b>`}catch(error){status.innerHTML=`<b class="neg">${tr("کلید رد شد؛ یک کلید جدید بساز و دوباره داخل اکسپرت قرار بده.","Key rejected; rotate it and paste the new key into the Expert.")}</b>`}finally{button.disabled=false}};
  $("#rotateApiKey").onclick=async()=>{if(!await confirmDialog(tr("کلید قبلی از کار می‌افتد. کلید جدید ساخته شود؟","The previous key will stop working. Create a new key?")))return;const result=await api("/api/profile/api-key",{method:"POST"});key.value=result.api_key;key.type="text";toast(tr("کلید جدید ساخته شد","New key created"))};
  $("#logoutButton").onclick=async()=>{await fetch("/logout",{method:"POST"});location.href="/login"};
}
setupWebSyncProfile();

/* ---------- v3.24 Trader Intelligence Lab ---------- */
let intelligenceData=null,metricGuides=null;
function reliabilityLabel(value){return value==="strong"?tr("قابل‌اعتماد","Strong"):value==="developing"?tr("در حال شکل‌گیری","Developing"):tr("نمونه اولیه","Preliminary")}
function intelligenceRows(rows){return rows?.length?`<div class="intelligence-rows">${rows.slice(0,8).map(x=>`<div><span><b>${esc(x.name)}</b><small>${number(x.trades)} ${tr("معامله","trades")} · ${reliabilityLabel(x.reliability)}</small></span><span><b class="${x.expectancy>=0?'pos':'neg'}">${money(x.expectancy)}</b><small>CI ${money(x.expectancy_ci[0])} … ${money(x.expectancy_ci[1])}</small></span></div>`).join("")}</div>`:empty(tr("داده کافی نیست.","Not enough data."))}
function renderIntelligence(data){
  intelligenceData=data;const o=data.confidence.overall,mc=data.monte_carlo,q=data.data_quality;
  $("#confidenceCards").innerHTML=scoreCard(tr("اعتبار Edge","Edge confidence"),reliabilityLabel(o.reliability),`${number(o.trades)} ${tr("معامله","trades")}`)+scoreCard("Expectancy",money(o.expectancy),`95% CI ${money(o.expectancy_ci[0])} … ${money(o.expectancy_ci[1])}`,o.expectancy_ci[0]>0?"pos":"")+scoreCard("Win Rate",pct(o.win_rate),`95% CI ${number(o.win_rate_ci[0])}% … ${number(o.win_rate_ci[1])}%`)+scoreCard(tr("کیفیت داده","Data quality"),number(q.score)+"/100",q.grade,q.score>=70?"pos":"neg");
  $("#truePnlPanel").innerHTML=data.true_pnl.length?data.true_pnl.map(x=>metric(esc(x.account),money(x.true_pnl),x.true_pnl>=0?"pos":"neg")+metric(tr("نتیجه معاملات","Trade net"),money(x.trade_net))+metric(tr("اختلاف توضیح‌نداده","Unexplained variance"),money(x.unexplained_variance),Math.abs(x.unexplained_variance)<1?"pos":"neg")+`<small>${number(x.snapshot_count)} ${tr("نمونه ارزش حساب","account snapshots")}</small>`).join('<hr>'):empty(tr("برای True P&L حداقل یک حساب متصل لازم است.","A connected account is required for True P&L."));
  $("#revengePanel").innerHTML=metric(tr("اپیزودهای احتمالی","Likely episodes"),number(data.revenge.count))+metric(tr("اثر مالی","Financial impact"),money(data.revenge.cost),data.revenge.cost>=0?"pos":"neg")+(data.revenge.episodes.slice(0,4).map(x=>`<button class="revenge-event" onclick="detail(${x.trigger_trade_id})"><b>${esc(x.signals.join(" · "))}</b><small>${number(x.follow_up_trades)} ${tr("معامله بعدی","follow-up trades")} · ${money(x.cost)}</small></button>`).join("")||`<div class="callout">${tr("الگوی انتقامی معناداری پیدا نشد.","No meaningful revenge pattern detected.")}</div>`);
  $("#monteCarloPanel").innerHTML=mc.runs?metric(tr("تعداد شبیه‌سازی","Simulations"),number(mc.runs))+metric(tr("افت میانه","Median drawdown"),money(mc.drawdown.median))+metric(tr("افت صدک ۹۵","95th percentile drawdown"),money(mc.drawdown.p95))+metric(tr("احتمال افت ۱۰٪","10% drawdown probability"),pct(mc.drawdown.probability_10pct))+`<div class="mc-scenarios">${mc.risk_scenarios.map(x=>`<span><b>${number(x.risk_percent)}%</b><small>${tr("ریسک نابودی","Ruin risk")} ${number(x.ruin_probability)}%</small></span>`).join("")}</div>`:empty(tr("برای شبیه‌سازی معامله کافی نیست.","Not enough trades to simulate."));
  $("#dataQualityPanel").innerHTML=`<div class="quality-ring" style="--quality:${q.score}%"><b>${number(q.score)}</b><small>/ 100</small></div>`+q.checks.map(x=>`<div class="quality-check"><span>${esc(x.name)}</span><b>${number(x.coverage)}%</b>${progress(x.coverage)}</div>`).join("");
  $("#strategyConfidencePanel").innerHTML=intelligenceRows(data.strategies);
  $("#propGuardrailPanel").innerHTML=data.prop_guardrails.length?data.prop_guardrails.map(x=>`<div class="guardrail"><b>${esc(x.name)}</b>${metric(tr("تا هدف","To target"),money(x.remaining_target))}${metric(tr("ظرفیت ضرر روزانه","Daily-loss room"),money(x.daily_loss_remaining),x.daily_loss_remaining>0?"pos":"neg")}${metric(tr("ظرفیت Drawdown","Drawdown room"),money(x.drawdown_remaining),x.drawdown_remaining>0?"pos":"neg")}</div>`).join(""):empty(tr("چالش پراپ فعالی تعریف نشده است.","No active prop challenge."));
}
async function loadIntelligence(){const button=$("#refreshIntelligence");if(button)button.disabled=true;try{const data=await api(scoped("/api/intelligence"));renderIntelligence(data);metricGuides=metricGuides||await api("/api/metric-guides");renderMetricGuide()}catch(error){toast(error.message)}finally{if(button)button.disabled=false}}
function renderMetricGuide(){const select=$("#metricGuideSelect"),host=$("#metricGuideText"),guide=metricGuides?.[select?.value];if(host)host.textContent=guide?.[state.lang]||guide?.en||tr("راهنما آماده نیست.","Guide unavailable.")}
window.createStrategyVersion=async playbookId=>{const versions=await api("/api/strategy-versions"),latest=versions.find(x=>x.playbook_id===playbookId);formDialog(tr("نسخه جدید استراتژی","New strategy version"),`<form class="form"><label>${tr("توضیح تغییر","Change note")}<textarea name="description" rows="3" required>${esc(latest?.description||"")}</textarea></label><label>${tr("شروع اعتبار","Valid from")}<input name="valid_from" type="date" value="${new Date().toISOString().slice(0,10)}"></label><button class="primary" type="submit">${tr("ثبت نسخه","Create version")}</button></form>`,async data=>{const result=await api("/api/strategy-versions",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...data,playbook_id:playbookId})});toast(`${tr("نسخه ساخته شد","Version created")} · v${number(result.version)}`)})};
window.openInstrumentSpecs=async()=>{const specs=await api("/api/instrument-specs");formDialog(tr("مشخصات محاسباتی نماد","Instrument calculation specs"),`<form class="form two"><label>${tr("نماد","Symbol")}<input name="symbol" list="knownInstrumentSpecs" required placeholder="XAUUSD"><datalist id="knownInstrumentSpecs">${specs.map(x=>`<option value="${esc(x.symbol)}">`).join("")}</datalist></label><label>${tr("کلاس دارایی","Asset class")}<select name="asset_class"><option>Forex</option><option>Metal</option><option>Index</option><option>Crypto</option><option>Stock</option><option>CFD</option></select></label><label>${tr("اندازه قرارداد","Contract size")}<input name="contract_size" type="number" step="any" value="1" required></label><label>${tr("اندازه تیک","Tick size")}<input name="tick_size" type="number" step="any"></label><label>${tr("ارزش تیک","Tick value")}<input name="tick_value" type="number" step="any"></label><label>${tr("ارز مظنه","Quote currency")}<input name="quote_currency" value="USD"></label><button class="primary full" type="submit">${tr("ذخیره مشخصات","Save specifications")}</button></form>`,async data=>{await api("/api/instrument-specs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});toast(tr("مشخصات نماد ذخیره شد","Instrument specs saved"))})};
function setupIntelligenceLab(){
  const tabs=$("#analytics .analysis-tabs"),panel=$('[data-analysis-panel="intelligence"]');if(!tabs||!panel)return;
  let tab=tabs.querySelector('[data-analysis-tab="intelligence"]');if(!tab){tab=document.createElement("button");tab.dataset.analysisTab="intelligence";tab.dataset.fa="هوشمندی";tab.dataset.en="Intelligence";tab.textContent=tr("هوشمندی","Intelligence");tabs.appendChild(tab)}
  tab.onclick=()=>{$$('[data-analysis-tab]').forEach(x=>x.classList.toggle("active",x===tab));$$('[data-analysis-panel]').forEach(x=>x.classList.toggle("show",x===panel));loadIntelligence()};
  $("#refreshIntelligence").onclick=loadIntelligence;$("#metricGuideSelect").onchange=renderMetricGuide;
  const truePnl=$("#truePnlPanel")?.closest(".panel");if(truePnl&&!truePnl.querySelector(".instrument-spec-button")){const button=document.createElement("button");button.type="button";button.className="textbtn instrument-spec-button";button.dataset.fa="＋ مشخصات نماد";button.dataset.en="＋ Instrument specs";button.textContent=tr("＋ مشخصات نماد","＋ Instrument specs");button.onclick=openInstrumentSpecs;truePnl.querySelector("h3")?.after(button)}
  $("#coachForm").onsubmit=async event=>{event.preventDefault();const form=event.currentTarget,button=form.querySelector("button"),host=$("#coachAnswer");button.disabled=true;host.innerHTML=`<div class="coach-thinking">${tr("در حال تحلیل ژورنال…","Analyzing your journal…")}</div>`;try{const result=await api("/api/ai-coach",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({question:form.question.value,account_id:state.activeAccount})});host.innerHTML=`<p>${esc(result.answer).replace(/\n/g,"<br>")}</p><small>${number(result.evidence.trades)} ${tr("معامله بررسی شد","trades reviewed")}</small>`}catch(error){host.textContent=error.message}finally{button.disabled=false}};
}
setupIntelligenceLab();
