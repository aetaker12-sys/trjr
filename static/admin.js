(()=>{
  "use strict";
  const $=selector=>document.querySelector(selector);
  const esc=value=>String(value??"").replace(/[&<>'"]/g,char=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[char]));
  const number=value=>new Intl.NumberFormat("fa-IR").format(Number(value||0));
  const date=value=>{
    if(!value)return "—";
    const parsed=new Date(String(value).replace(" ","T"));
    return Number.isNaN(parsed.getTime())?esc(value):new Intl.DateTimeFormat("fa-IR",{year:"numeric",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}).format(parsed);
  };
  let users=[];
  const stateLabel=user=>user.is_admin?'<span class="admin-badge admin-badge-gold">ادمین</span>':user.active?'<span class="admin-badge admin-badge-green">فعال</span>':'<span class="admin-badge admin-badge-red">غیرفعال</span>';
  const activity=user=>`<div class="admin-activity"><span title="معاملات"><b>${number(user.trades)}</b> معامله</span><span title="حساب‌های متا"><b>${number(user.accounts)}</b> حساب</span><span title="تصاویر"><b>${number(user.screenshots)}</b> عکس</span></div>`;
  function render(){
    const query=$("#adminSearch").value.trim().toLowerCase();
    const status=$("#adminStatus").value;
    const filtered=users.filter(user=>{
      const haystack=[user.username,user.display_name,user.email,user.registration_ip,user.last_login_ip].join(" ").toLowerCase();
      const matchesQuery=!query||haystack.includes(query);
      const matchesStatus=status==="all"||(status==="active"&&user.active)||(status==="inactive"&&!user.active)||(status==="connected"&&Number(user.accounts)>0);
      return matchesQuery&&matchesStatus;
    });
    $("#adminUsers").innerHTML=filtered.map(user=>`<tr>
      <td><div class="admin-user"><span>${esc((user.display_name||user.username||"U").slice(0,1).toUpperCase())}</span><div><b>${esc(user.display_name||user.username)}</b><small>@${esc(user.username)} ${user.is_admin?'· مدیر':''}</small></div></div></td>
      <td>${user.email?`<a href="mailto:${esc(user.email)}">${esc(user.email)}</a>`:'<span class="admin-missing">ثبت نشده</span>'}</td>
      <td><time>${date(user.created_at)}</time><small class="admin-subline">${esc(user.registration_ip||"IP ثبت نشده")}</small></td>
      <td><time>${date(user.last_login_at)}</time><small class="admin-subline">${esc(user.last_login_ip||"—")}</small></td>
      <td>${activity(user)}</td><td>${stateLabel(user)}</td>
      <td><button class="admin-detail" type="button" data-user-id="${user.id}">جزئیات</button></td>
    </tr>`).join("");
    $("#adminTableWrap").hidden=!filtered.length;
    $("#adminEmpty").hidden=Boolean(filtered.length);
    document.querySelectorAll("[data-user-id]").forEach(button=>button.addEventListener("click",()=>openDetails(Number(button.dataset.userId))));
  }
  function openDetails(id){
    const user=users.find(item=>item.id===id);if(!user)return;
    $("#adminUserDetails").innerHTML=`
      <div class="admin-detail-head"><div class="admin-detail-avatar">${esc((user.display_name||user.username||"U").slice(0,1).toUpperCase())}</div><div><span class="section-kicker">USER #${user.id}</span><h2 id="adminModalTitle">${esc(user.display_name||user.username)}</h2><p>@${esc(user.username)} · ${stateLabel(user)}</p></div></div>
      <div class="admin-detail-grid">
        <article><span>ایمیل</span><b>${esc(user.email||"ثبت نشده")}</b></article><article><span>زمان ثبت‌نام</span><b>${date(user.created_at)}</b></article>
        <article><span>IP ثبت‌نام</span><b dir="ltr">${esc(user.registration_ip||"—")}</b></article><article><span>آخرین ورود</span><b>${date(user.last_login_at)}</b></article>
        <article><span>IP آخرین ورود</span><b dir="ltr">${esc(user.last_login_ip||"—")}</b></article><article><span>آخرین اتصال MT5</span><b>${date(user.last_mt5_sync)}</b></article>
      </div>
      <div class="admin-detail-metrics"><span><b>${number(user.trades)}</b>معامله</span><span><b>${number(user.accounts)}</b>حساب متا</span><span><b>${number(user.screenshots)}</b>تصویر</span></div>
      <div class="admin-user-agent"><span>مرورگر زمان ثبت‌نام</span><code dir="ltr">${esc(user.registration_user_agent||"ثبت نشده")}</code></div>`;
    $("#adminUserModal").hidden=false;document.body.classList.add("admin-modal-open");
  }
  function closeDetails(){$("#adminUserModal").hidden=true;document.body.classList.remove("admin-modal-open")}
  async function load(){
    $("#adminLoading").hidden=false;$("#adminTableWrap").hidden=true;$("#adminEmpty").hidden=true;
    try{
      const response=await fetch("/api/admin/users",{headers:{Accept:"application/json"}});
      if(response.status===401){location.href="/login?next=/admin";return}
      if(!response.ok)throw new Error(response.status===403?"دسترسی ادمین برای این حساب فعال نیست.":"دریافت اطلاعات کاربران ناموفق بود.");
      const data=await response.json();users=data.users||[];
      $("#adminTotal").textContent=number(data.summary?.total);$("#adminActive").textContent=number(data.summary?.active);$("#adminRecent").textContent=number(data.summary?.recent);$("#adminConnected").textContent=number(data.summary?.connected);$("#adminTrades").textContent=number(data.summary?.trades);
      $("#adminUpdatedAt").textContent=`بروزرسانی ${date(data.generated_at)}`;render();
    }catch(error){$("#adminEmpty").hidden=false;$("#adminEmpty").innerHTML=`<span>!</span><b>${esc(error.message)}</b><small>صفحه را دوباره بارگذاری کن.</small>`}
    finally{$("#adminLoading").hidden=true}
  }
  $("#adminSearch").addEventListener("input",render);$("#adminStatus").addEventListener("change",render);$("#adminRefresh").addEventListener("click",load);
  $(".admin-modal-close").addEventListener("click",closeDetails);$("#adminUserModal").addEventListener("click",event=>{if(event.target===event.currentTarget)closeDetails()});document.addEventListener("keydown",event=>{if(event.key==="Escape")closeDetails()});
  load();
})();
