/* MECH Partner Workshop Portal (workshop.js) */
(function(){"use strict";
const WS_SECTIONS=[
{id:"dashboard",label:"Dashboard",icon:"grid",group:"Live Operations"},
{id:"requests",label:"Booking requests",icon:"bell",group:"Live Operations"},
{id:"active",label:"Active jobs",icon:"wrench",group:"Live Operations"},
{id:"quotations",label:"Quotations",icon:"file-text",group:"Live Operations"},
{id:"profile",label:"Workshop profile",icon:"building",group:"Garage Setup"},
{id:"services",label:"Services & pricing",icon:"sliders",group:"Garage Setup"},
{id:"mechanics",label:"Mechanics",icon:"users",group:"Garage Setup"},
{id:"earnings",label:"Earnings & payouts",icon:"credit-card",group:"Finance & Records"},
{id:"reviews",label:"Reviews",icon:"star",group:"Finance & Records"},
{id:"history",label:"Work history",icon:"clock",group:"Finance & Records"}
];
const ALL_CAPS=["general_repair","battery_electrical","tire_puncture","brake_clutch","ac_cooling","obd_diagnostics","engine_overhaul","towing_recovery"];
const TERMINAL=["COMPLETED","CANCELLED","CLOSED_WITHOUT_REPAIR","REFUNDED"];
const WS_BOOT_CACHE_KEY="mech_ws_boot_v1";

const state={csrfToken:"",shop:null,simpleMode:localStorage.getItem("mech_ws_mode")!=="advanced",counts:{new_requests:0,accepted_jobs:0,active_repairs:0,pending_quotations:0,completed_jobs:0},nearbyRequests:[],allAssignedJobs:[],settlements:[],reviews:[],notifications:[],financialSummary:null,activeTab:"dashboard",selectedJobCode:"",openPanelByJob:{},quoteDrafts:{},lastDigest:"",lastNewReqCount:0,feedEtag:"",catalog:[],isMutating:false};

const $=id=>document.getElementById(id);
const ico=(n,s)=>window.MECH_UI?window.MECH_UI.icon(n,s||16):"";
const bi=(en,bn)=>window.MECH_I18N&&window.MECH_I18N.getLang()==="bn"?bn:en;
const esc=v=>String(v??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const bdt=n=>"৳"+Math.max(0,Math.round(Number(n)||0)).toLocaleString("en-IN");
const head=(t,s,ex="")=>`<div class="portal-page-head"><div><h1 class="portal-page-title">${t}</h1><p class="portal-page-sub">${s}</p></div>${ex}</div>`;
const fld=(l,c,st="")=>`<div class="field"${st?` style="${st}"`:""}>${l?`<label>${l}</label>`:""}${c}</div>`;
const stat=(l,v,m="")=>`<div class="stat-card"><div class="stat-label">${l}</div><div class="stat-value">${v}</div>${m?`<div class="stat-meta">${m}</div>`:""}</div>`;
const chk=(n,on,l)=>`<label><input type="checkbox" name="${n}" ${on?"checked":""}/> ${l}</label>`;
const isChk=(f,n)=>!!f.querySelector(`input[name='${n}']`)?.checked;
const btnH=(c,a,t)=>`<button type="button" class="btn ${c}" ${a}>${t}</button>`;
const subH=(c,t)=>`<button type="submit" class="btn ${c}">${t}</button>`;
const tbl=(cols,body)=>`<div class="table-wrap"><table class="data-table"><thead><tr>${cols.map(c=>typeof c==="string"?`<th>${c}</th>`:`<th class="${c[1]}">${c[0]}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>`;
const qsa=(r,s,fn)=>r.querySelectorAll(s).forEach(fn);
const enc=encodeURIComponent;

function getCsrf(){
if(state.csrfToken)return state.csrfToken;
const m=document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
return m?decodeURIComponent(m[1]):"";
}

async function api(url,opts={}){
const headers=Object.assign({"Content-Type":"application/json"},opts.headers||{});
const csrf=getCsrf();
if(csrf&&opts.method&&opts.method!=="GET")headers["X-CSRF-Token"]=csrf;
const res=await fetch(url,Object.assign({},opts,{headers,credentials:"same-origin"}));
if(res.status===401||res.status===403){
const d=await res.json().catch(()=>({}));
if(res.status===401){try{sessionStorage.removeItem(WS_BOOT_CACHE_KEY);}catch(_){}window.location.href="/login";throw new Error("Please sign in.");}
throw new Error(d.error||"Forbidden");
}
const data=await res.json().catch(()=>({}));
if(!res.ok)throw new Error(data.error||`Error (${res.status})`);
return data;
}

async function fetchWorkshopFeed(useEtag){
const headers={};
if(useEtag&&state.feedEtag)headers["If-None-Match"]=state.feedEtag;
const res=await fetch("/api/workshop/requests",{method:"GET",headers,cache:"no-store",credentials:"same-origin"});
if(res.status===304)return {notModified:true};
if(res.status===401){try{sessionStorage.removeItem(WS_BOOT_CACHE_KEY);}catch(_){}window.location.href="/login";throw new Error("Please sign in.");}
const data=await res.json().catch(()=>({}));
if(!res.ok)throw new Error(data.error||`Error (${res.status})`);
const etag=res.headers.get("ETag");
if(etag)state.feedEtag=etag;
return data;
}

let toastTimer=null;
function showToast(msg){
if(window.MECH_UI?.toast){window.MECH_UI.toast(msg,"toastBox");return;}
const el=$("toastBox");if(!el)return;
el.textContent=msg;el.classList.add("show");
clearTimeout(toastTimer);
toastTimer=setTimeout(()=>el.classList.remove("show"),3600);
}

function closeModal(){const bd=$("wsModalBackdrop");if(!bd)return;bd.style.display="none";bd.innerHTML="";}

function openModal(title,bodyHtml,onSubmit){
let bd=$("wsModalBackdrop");
if(!bd){bd=document.createElement("div");bd.id="wsModalBackdrop";bd.className="v3-modal-backdrop";document.body.appendChild(bd);}
const formHtml=`<form id="wsModalForm">${bodyHtml}</form>`;
bd.innerHTML=window.MECH_UI?.modalShell?window.MECH_UI.modalShell(title,formHtml,"wsModalCloseBtn"):`<div class="v3-modal" role="dialog" aria-modal="true"><div class="v3-modal-head"><h3 style="margin:0;">${esc(title)}</h3><button type="button" class="btn btn-secondary btn-xs" id="wsModalCloseBtn">Close</button></div><div class="v3-modal-body">${formHtml}</div></div>`;
bd.style.display="flex";
bd.onclick=e=>{if(e.target===bd)closeModal();};
$("wsModalCloseBtn")?.addEventListener("click",closeModal);
$("wsModalCancelBtn")?.addEventListener("click",closeModal);
const fi=bd.querySelector("input,select,textarea");if(fi)setTimeout(()=>fi.focus(),20);
const form=$("wsModalForm");
if(form)form.onsubmit=async e=>{
e.preventDefault();const sb=form.querySelector('button[type="submit"]');if(sb)sb.disabled=true;
try{await onSubmit(new FormData(form),form);closeModal();}
catch(err){showToast(err.message);if(sb)sb.disabled=false;}
};
}

async function withMut(btn,busyTxt,fn){
const orig=btn?btn.textContent:"";
if(btn){btn.disabled=true;if(busyTxt)btn.textContent=busyTxt;}
state.isMutating=true;
try{await fn();}
catch(err){showToast(err.message);if(btn){btn.disabled=false;if(busyTxt)btn.textContent=orig;}}
finally{state.isMutating=false;}
}

async function syncAfter(res){
if(res?.booking)applyBookingPatch(res.booking);
else if(res?.shop)applyShopPatch(res.shop);
else{await refreshWorkshopFeed();renderSidebar();renderMain();}
}

function recomputeLocalCounts(){
const aj=state.allAssignedJobs||[];
const ar=aj.filter(j=>!["COMPLETED","CANCELLED","CLOSED_WITHOUT_REPAIR","REFUNDED","REJECTED"].includes(j.status)).length;
const mx=(state.shop&&state.shop.max_active_jobs)||state.counts.max_active_jobs||5;
state.counts=Object.assign({},state.counts,{
new_requests:(state.nearbyRequests||[]).length,
pending_appointments:aj.filter(j=>j.status==="APPOINTMENT_PROPOSED").length,
accepted_jobs:aj.filter(j=>j.status==="ACCEPTED").length,
active_repairs:ar,
pending_quotations:aj.filter(j=>["PENDING_CUSTOMER","CLARIFICATION_REQUESTED"].includes(j.quote_status)).length,
waiting_for_parts:aj.filter(j=>j.repair_status==="WAITING_FOR_PARTS").length,
awaiting_completion:aj.filter(j=>j.repair_status==="REPAIR_IN_PROGRESS").length,
payment_issues:aj.filter(j=>["PAYMENT_VERIFICATION_PENDING","REJECTED"].includes(j.payment_status)).length,
completed_jobs:aj.filter(j=>j.status==="COMPLETED").length,
cancelled_jobs:aj.filter(j=>["CANCELLED","REJECTED"].includes(j.status)).length,
max_active_jobs:mx,at_capacity:ar>=mx
});
state.lastNewReqCount=Number(state.counts.new_requests||0);
}

function applyShopPatch(shopObj){if(!shopObj)return;state.shop=shopObj;state.feedEtag="";recomputeLocalCounts();renderHeader();renderSidebar();renderMain();}

function applyBookingPatch(b){
if(!b)return;state.feedEtag="";
const code=b.booking_code;
state.nearbyRequests=(state.nearbyRequests||[]).filter(x=>x.booking_code!==code);
const idx=(state.allAssignedJobs||[]).findIndex(x=>x.booking_code===code);
if(b.assigned_shop_id&&state.shop&&Number(b.assigned_shop_id)===Number(state.shop.id)){if(idx>=0)state.allAssignedJobs[idx]=b;else state.allAssignedJobs.unshift(b);}
else if(idx>=0)state.allAssignedJobs.splice(idx,1);
recomputeLocalCounts();renderHeader();renderSidebar();renderMain();
}

function playIncomingChime(){
try{
const AC=window.AudioContext||window.webkitAudioContext;if(!AC)return;
const ctx=new AC();
[523.25,659.25].forEach((freq,i)=>{
const o=ctx.createOscillator(),g=ctx.createGain();
o.type="sine";o.frequency.value=freq;
g.gain.setValueAtTime(0.08,ctx.currentTime+i*0.14);
g.gain.exponentialRampToValueAtTime(0.001,ctx.currentTime+i*0.14+0.25);
o.connect(g);g.connect(ctx.destination);o.start(ctx.currentTime+i*0.14);o.stop(ctx.currentTime+i*0.14+0.26);
});
}catch(_){}
}

const normalizeOtpClient=raw=>String(raw||"").trim().replace(/[০-৯]/g,d=>({"০":"0","১":"1","২":"2","৩":"3","৪":"4","৫":"5","৬":"6","৭":"7","৮":"8","৯":"9"}[d])).replace(/\s+/g,"");

function readFileAsDataUrl(file){
return new Promise((resolve,reject)=>{
if(!file)return resolve("");
if(!/^image\/(png|jpeg|jpg|webp)$/i.test(file.type))return reject(new Error("Only PNG, JPG, or WEBP photos are allowed."));
const reader=new FileReader();
reader.onerror=()=>reject(new Error("Failed to read photo."));
reader.onload=()=>{
const rawUrl=String(reader.result||"");
if(file.size<=3.2*1024*1024)return resolve(rawUrl);
const img=new Image();
img.onerror=()=>reject(new Error("Photo exceeds 4 MB and could not be compressed."));
img.onload=()=>{
const maxD=1600;let w=img.width,h=img.height;
if(w>maxD||h>maxD){if(w>=h){h=Math.round((h*maxD)/w);w=maxD;}else{w=Math.round((w*maxD)/h);h=maxD;}}
const c=document.createElement("canvas");c.width=w;c.height=h;c.getContext("2d").drawImage(img,0,0,w,h);
resolve(c.toDataURL("image/jpeg",0.82));
};
img.src=rawUrl;
};
reader.readAsDataURL(file);
});
}

function statusBadge(s){
const k=String(s||""),m={COMPLETED:["badge-green","Completed"],PAID:["badge-green","Paid"],APPROVED:["badge-green","Approved"],QUOTE_APPROVED:["badge-green","Quote Approved"],REPAIR_COMPLETED:["badge-steel","Repair Completed"],AWAITING_CUSTOMER_APPROVAL:["badge-copper","Awaiting Customer Approval"],PENDING_CUSTOMER:["badge-copper","Pending Customer Consent"],CLARIFICATION_REQUESTED:["badge-amber","Clarification Requested"],QUOTE_PENDING:["badge-copper","Quote Pending"],SECOND_VISIT_APPROVAL_PENDING:["badge-copper","2nd Visit Pending Approval"],SECOND_VISIT_SCHEDULED:["badge-steel","2nd Visit Scheduled"],PAYMENT_PENDING:["badge-amber","Payment Pending"],PAYMENT_VERIFICATION_PENDING:["badge-amber","Verifying Payment"],REPAIR_IN_PROGRESS:["badge-steel","Repair In Progress"],INSPECTION_IN_PROGRESS:["badge-steel","Inspection"],WAITING_FOR_PARTS:["badge-amber","Waiting for Parts"],ARRIVED:["badge-steel","Arrived"],ACCEPTED:["badge-steel","Accepted"],CLOSED_WITHOUT_REPAIR:["badge","Closed Without Repair"],REJECTED:["badge-red","Rejected"],CANCELLED:["badge-red","Cancelled"]};
const [cls,lbl]=m[k]||["badge",k.replace(/_/g," ")];
return `<span class="badge ${cls}">${esc(lbl)}</span>`;
}

const getActiveJobs=()=>state.allAssignedJobs.filter(j=>!TERMINAL.includes(j.status)||!["PAID","REFUNDED"].includes(j.payment_status));
const getHistoryJobs=()=>state.allAssignedJobs.filter(j=>TERMINAL.includes(j.status)&&["PAID","REFUNDED","PAYMENT_PENDING"].includes(j.payment_status));

function ensureQuoteDraft(b){
if(!state.quoteDrafts[b.booking_code])state.quoteDrafts[b.booking_code]={parts:[{part_name:"",quantity:1,unit_price:""}],labors:[{description:b.issue_category||"Repair labour",charge:b.labor_cost||""}],transport:b.additional_visit_fee||0,inspection:b.inspection_charge||0,reason:""};
return state.quoteDrafts[b.booking_code];
}

function closeSidebar(){$("wsSidebar")?.classList.remove("open");$("wsBackdrop")?.classList.remove("open");}

function renderHeader(){
if(!state.shop)return;
const el=$("wsHeaderShopName");if(el)el.textContent=`${state.shop.shop_name} (${(state.shop.zone||"").toUpperCase()})`;
const btn=$("wsOnlineToggleBtn"),online=Boolean(state.shop.is_online);
if(btn){btn.className=online?"btn btn-success btn-sm":"btn btn-secondary btn-sm";btn.innerHTML=`<span class="live-dot ${online?"":"offline"}"></span><span>${online?"Shop Open":"Shop Closed"}</span>`;}
const mb=$("wsModeToggleBtn");
if(mb){
mb.textContent=state.simpleMode?"Full Details":"Simple 3-Button Mode";
mb.onclick=()=>{state.simpleMode=!state.simpleMode;localStorage.setItem("mech_ws_mode",state.simpleMode?"simple":"advanced");if(state.simpleMode)state.activeTab="dashboard";renderHeader();renderSidebar();renderMain();};
}
}

function renderSidebar(){
const nav=$("wsSidebarNav");if(!nav)return;
const c=state.counts||{};
const bm={requests:c.new_requests||"",active:getActiveJobs().length||"",quotations:c.pending_quotations||"",reviews:(state.reviews||[]).length||"",history:c.completed_jobs||"",mechanics:(state.shop?.mechanics||[]).length||""};
let lg="";
nav.innerHTML=WS_SECTIONS.map(s=>{
const gh=s.group&&s.group!==lg?`<div class="sidebar-group-label">${esc(s.group)}</div>`:"";
lg=s.group||lg;
return `${gh}<button type="button" class="sidebar-link ${state.activeTab===s.id?"active":""}" data-tab="${s.id}"><span class="sidebar-link-left"><span class="mech-sidebar-icon-box">${ico(s.icon,16)}</span><span>${esc(s.label)}</span></span>${bm[s.id]?`<span class="sidebar-count">${bm[s.id]}</span>`:""}</button>`;
}).join("");
qsa(document,"#wsMobileBottomNav .mbn-item",mb=>{
mb.classList.toggle("active",mb.dataset.wstab===state.activeTab);
mb.onclick=()=>{state.activeTab=mb.dataset.wstab||"dashboard";renderHeader();renderSidebar();renderMain();};
});
qsa(nav,".sidebar-link",b=>{b.onclick=()=>{state.activeTab=b.dataset.tab;closeSidebar();renderSidebar();renderMain();};});
}

function waCustomerHref(b,shopName){
const d=String(b.customer_phone||"").replace(/\D/g,""),w=d.startsWith("01")&&d.length===11?"88"+d:d;
return w?`https://wa.me/${w}?text=${enc(`Assalamu Alaikum ${b.customer_name}. ${shopName} update for booking ${b.booking_code} (${b.vehicle_model||b.vehicle_type}). Status: ${b.repair_status||b.status}. Approved bill: ৳${b.approved_total||0}.`)}`:"";
}

function renderSimpleMode(main){
const sh=state.shop,inc=state.nearbyRequests||[],act=getActiveJobs();
main.innerHTML=
head(`<span class="badge badge-copper" style="margin-bottom:8px;">${esc(bi("Simple 3-button workshop mode","সহজ ৩-বাটন ওয়ার্কশপ মোড"))}</span><br/>${esc(sh.shop_name)}`,esc(bi("Accept jobs, send one final bill amount, and verify 4-digit OTP to finish and confirm paid.","নতুন কাজ গ্রহণ করুন, মোট বিল পাঠান, এবং ওটিপি দিয়ে কাজ শেষ করুন।")))+
(!sh.is_online?`<div class="alert alert-amber">${esc(bi("Your shop is currently Offline. Click Shop Closed at the top to start receiving customer bookings.","আপনার দোকান বর্তমানে বন্ধ আছে। নতুন কাজ পেতে উপরের দোকান বন্ধ বাটনে চাপুন।"))}</div>`:"")+
`<h2 style="font-size:18px;margin:0 0 12px;">${esc(bi(`1. New Incoming Requests (${inc.length})`,`১. নতুন কাজের অনুরোধ (${inc.length})`))}</h2>`+
(inc.length===0?`<div class="card" style="margin-bottom:24px;"><p class="card-sub">${esc(bi("No pending requests right now. New customer requests will appear here automatically.","এই মুহূর্তে কোনো নতুন কাজের অনুরোধ নেই।"))}</p></div>`:inc.map(r=>`<div class="ws-simple-card ${r.direct_request?"direct-req":""}"><div class="card-header" style="margin-bottom:8px;"><div><strong class="mono" style="font-size:18px;">${esc(r.booking_code)}</strong>${r.direct_request?` <span class="badge badge-copper">${esc(bi("Customer chose your workshop","গ্রাহক আপনার ওয়ার্কশপ বেছে নিয়েছেন"))}</span>`:""}</div><span class="mono" style="font-weight:600;color:var(--mech-copper);">${bdt(r.approved_total)}</span></div><div style="font-size:15px;font-weight:600;margin-bottom:4px;">${esc(r.vehicle_type.toUpperCase())} ${esc(r.vehicle_model||"")} — ${esc(r.issue_category)}</div><div style="font-size:13.5px;color:var(--ink-secondary);margin-bottom:16px;">${esc(r.zone_label||r.zone)} · ${esc(r.address_text)}</div><div style="display:grid;grid-template-columns:1fr auto;gap:10px;">${btnH("btn-whatsapp ws-giant-btn ws-simple-accept",`data-code="${esc(r.booking_code)}"`,esc(bi("Accept job","কাজ গ্রহণ করুন")))+btnH("btn-secondary ws-giant-btn ws-simple-decline",`data-code="${esc(r.booking_code)}" style="padding:0 18px;"`,esc(bi("Decline","প্রত্যাখ্যান করুন")))}</div></div>`).join(""))+
`<h2 style="font-size:18px;margin:24px 0 12px;">${esc(bi(`2. Your Active Jobs (${act.length})`,`২. আপনার চলমান কাজ (${act.length})`))}</h2>`+
(act.length===0?`<div class="card"><p class="card-sub">${esc(bi("No active jobs right now.","কোনো চলমান কাজ নেই।"))}</p></div>`:act.map(b=>{
const wa=waCustomerHref(b,sh.shop_name),c=esc(b.booking_code);
return `<div class="ws-simple-card"><div class="card-header" style="margin-bottom:8px;"><div class="v3-chip-grid"><strong class="mono" style="font-size:18px;">${c}</strong> ${statusBadge(b.status)}</div><strong class="mono" style="font-size:18px;color:var(--mech-copper);">${bdt(b.approved_total)}</strong></div><div style="font-size:15px;font-weight:600;">${esc(b.customer_name)} · ${esc(b.vehicle_model||b.vehicle_type.toUpperCase())}</div><div style="font-size:13.5px;color:var(--ink-secondary);margin:4px 0 12px;">${esc(b.issue_category)} · ${esc(b.address_text)}</div><div class="v3-chip-grid" style="margin-bottom:14px;"><a href="tel:${esc(b.customer_phone)}" class="btn btn-charcoal btn-sm">${ico("phone",14)} <span>${esc(bi("Call","কল করুন"))}:</span> <span class="mono" data-i18n-skip="1">${esc(b.customer_phone)}</span></a>${wa?`<a href="${esc(wa)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-sm">${ico("message-square",14)} <span>WhatsApp Customer</span></a>`:""}</div><div class="ws-simple-step-box"><div style="font-weight:600;font-size:14px;margin-bottom:8px;">${esc(bi("Step 2: Send final bill amount","ধাপ ২: কাজের মোট বিল পাঠান"))}</div><div class="ws-simple-row-bill"><input type="number" min="50" class="ws-qbill-amt mono" data-code="${c}" placeholder="৳ Total" value="${b.approved_total||""}"/><input type="text" class="ws-qbill-note" data-code="${c}" placeholder="${esc(bi("Short work note (optional)","সংক্ষিপ্ত বিবরণ (ঐচ্ছিক)"))}"/><button type="button" class="btn btn-primary ws-qbill-btn" data-code="${c}">${esc(bi("Send bill","বিল পাঠান"))}</button></div></div><div class="ws-simple-step-box" style="background:var(--teal-soft);border-color:rgba(22,101,52,0.28);"><div style="font-weight:600;font-size:14px;color:var(--teal);margin-bottom:8px;">${esc(bi("Step 3: Enter customer's 4-digit OTP to finish and confirm paid","ধাপ ৩: গ্রাহকের ৪ সংখ্যার ওটিপি দিয়ে কাজ ও পেমেন্ট সম্পন্ন করুন"))}</div><div class="ws-simple-row-otp"><input type="text" maxlength="4" class="ws-qfin-otp mono" data-code="${c}" placeholder="4-Digit OTP"/><select class="ws-qfin-pm" data-code="${c}"><option value="Cash">Cash</option><option value="bKash_Manual">bKash</option><option value="Nagad_Manual">Nagad</option></select><button type="button" class="btn btn-whatsapp ws-giant-btn ws-qfin-btn" data-code="${c}">${esc(bi("Finish and confirm paid","কাজ শেষ ও পেমেন্ট নিশ্চিত করুন"))}</button></div></div></div>`;
}).join(""));

qsa(main,".ws-simple-accept",btn=>{btn.onclick=()=>withMut(btn,"Accepting...",async()=>{
const res=await api(`/api/workshop/bookings/${enc(btn.dataset.code)}/accept`,{method:"POST",body:"{}"});
showToast(`Accepted ${btn.dataset.code}`);await syncAfter(res);
});});
qsa(main,".ws-simple-decline",btn=>{btn.onclick=()=>withMut(btn,"",async()=>{
await api(`/api/workshop/bookings/${enc(btn.dataset.code)}/decline`,{method:"POST",body:"{}"});
state.nearbyRequests=(state.nearbyRequests||[]).filter(x=>x.booking_code!==btn.dataset.code);state.feedEtag="";
recomputeLocalCounts();showToast(`Declined ${btn.dataset.code}`);renderSidebar();renderMain();
});});
qsa(main,".ws-qbill-btn",btn=>{btn.onclick=()=>{
const code=btn.dataset.code,amt=Number(main.querySelector(`.ws-qbill-amt[data-code="${code}"]`)?.value||0),note=main.querySelector(`.ws-qbill-note[data-code="${code}"]`)?.value.trim()||"";
if(!amt||amt<=0)return showToast("Enter a valid total bill amount in BDT.");
withMut(btn,"Sending...",async()=>{const res=await api(`/api/workshop/bookings/${enc(code)}/quick-bill`,{method:"POST",body:JSON.stringify({total_amount:amt,note})});showToast(`Bill ৳${amt} sent to customer for approval`);await syncAfter(res);});
};});
qsa(main,".ws-qfin-btn",btn=>{btn.onclick=()=>{
const code=btn.dataset.code,otp=normalizeOtpClient(main.querySelector(`.ws-qfin-otp[data-code="${code}"]`)?.value||""),pm=main.querySelector(`.ws-qfin-pm[data-code="${code}"]`)?.value||"Cash";
if(!/^\d{4}$/.test(otp))return showToast("Ask the customer for their 4-digit OTP first.");
withMut(btn,"Completing...",async()=>{const res=await api(`/api/workshop/bookings/${enc(code)}/quick-finish`,{method:"POST",body:JSON.stringify({otp_code:otp,payment_method:pm})});showToast(`Job ${code} completed and marked paid`);if(res.booking)applyBookingPatch(res.booking);refreshWorkshopFeed().then(()=>{renderSidebar();renderMain();}).catch(()=>{});});
};});
}

function renderMain(){
const main=$("wsMain");if(!main||!state.shop)return;
if(state.simpleMode&&state.activeTab==="dashboard")return renderSimpleMode(main);
({dashboard:renderWsDashboard,requests:renderWsRequests,active:renderWsActiveJobs,quotations:renderWsQuotations,history:renderWsHistory,earnings:renderWsEarnings,reviews:renderWsReviews,profile:renderWsProfile,services:renderWsServices,mechanics:renderWsMechanics}[state.activeTab]||renderWsDashboard)(main);
}

function renderWsDashboard(main){
const sh=state.shop,c=state.counts,today=new Date().toISOString().slice(0,10);
const tp=(state.allAssignedJobs||[]).filter(j=>j.payment_status==="PAID"&&String(j.updated_at||"").startsWith(today));
const cashSum=tp.filter(j=>j.payment_method==="Cash").reduce((s,j)=>s+Number(j.approved_total||0),0);
const digSum=tp.filter(j=>j.payment_method!=="Cash").reduce((s,j)=>s+Number(j.approved_total||0),0);
const alerts=[];
if(c.new_requests>0)alerts.push({lbl:`${c.new_requests} new booking request(s) awaiting response`,d:true,tab:"requests"});
if(c.pending_appointments>0)alerts.push({lbl:`${c.pending_appointments} appointment proposal(s) awaiting customer`,d:false,tab:"active"});
if(c.pending_quotations>0)alerts.push({lbl:`${c.pending_quotations} quotation(s) awaiting customer approval`,d:false,tab:"quotations"});
if(c.waiting_for_parts>0)alerts.push({lbl:`${c.waiting_for_parts} job(s) waiting for parts`,d:false,tab:"active"});
if(c.awaiting_completion>0)alerts.push({lbl:`${c.awaiting_completion} active repair(s) awaiting completion`,d:false,tab:"active"});
if(c.payment_issues>0)alerts.push({lbl:`${c.payment_issues} payment(s) pending confirmation`,d:true,tab:"active"});
if(c.open_complaints>0)alerts.push({lbl:`${c.open_complaints} open customer complaint(s)`,d:true,tab:"active"});
if(c.open_warranty>0)alerts.push({lbl:`${c.open_warranty} warranty claim(s)`,d:true,tab:"history"});

main.innerHTML=
head(esc(sh.shop_name),`<span>Owner / manager name</span>: ${esc(sh.owner_name)} · <span>Mobile Number</span>: <span class="mono" data-i18n-skip="1">${esc(sh.phone)}</span> · <span>Status</span>: <span data-i18n-skip="1">${esc(sh.verification_status)}</span>`,`<div class="v3-chip-grid">${btnH("btn-secondary btn-sm ws-snooze-btn",`data-mins="${sh.is_snoozed?0:60}"`,sh.is_snoozed?"Resume Active":esc(bi("Busy 1 Hr (Pause Requests)","১ ঘণ্টা বিরতি")))+btnH("btn-secondary btn-sm ws-snooze-btn",'data-mins="90"',"Jummah / Lunch Break (90m)")+btnH("btn-secondary btn-sm",'id="wsSyncGpsBtn"',`${ico("map-pin",14)} <span>Update Workshop GPS</span>`)+btnH("btn-primary btn-sm",'id="wsGoRequestsBtn"',`<span>Booking requests</span> (<span class="mono">${c.new_requests||0}</span>)`)}</div>`)+
(sh.is_snoozed?`<div class="alert alert-amber"><span>Workshop requests temporarily paused until</span> <strong class="mono">${esc(sh.snooze_until)}</strong>.</div>`:"")+
`<div class="card-muted" style="margin-bottom:16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;"><div><strong>Today's Cash &amp; Digital Collection Box</strong><div class="card-sub">Settled directly by customers today</div></div><div class="mono" style="font-size:14px;font-weight:600;"><span>Cash</span>: ${bdt(cashSum)} · <span>bKash</span> / <span>Nagad</span> / <span>Bank Transfer</span>: ${bdt(digSum)} (${tp.length})</div></div>`+
(!sh.is_online?`<div class="alert alert-amber"><span>Offline</span> — ${esc(bi("Your workshop is currently offline. Click Shop Closed at the top to receive nearby requests within 25 km.","আপনার ওয়ার্কশপ বর্তমানে অফলাইন আছে। ২৫ কি.মি. এর মধ্যে কাজের রিকোয়েস্ট পেতে উপরের দোকান বন্ধ বাটনে চাপুন।"))}</div>`:"")+
(alerts.length?`<div class="attention-banner"><strong style="font-size:14px;color:#9A3412;">${esc(bi("Attention required","জরুরি পদক্ষেপ প্রয়োজন"))}</strong><div class="attention-chips">${alerts.map(a=>`<button type="button" class="attention-chip ${a.d?"danger":""} ws-att-jump" data-tab="${a.tab}">${esc(a.lbl)}</button>`).join("")}</div></div>`:"")+
`<div class="saas-kpi-grid">${stat("New requests",c.new_requests||0,"Awaiting acceptance")+stat("Accepted bookings",c.accepted_jobs||0,"Ready for arrival")+stat("Active jobs",`${c.active_repairs||0} / ${c.max_active_jobs||5}`,"Capacity usage")+stat("Quotations",c.pending_quotations||0,"Awaiting customer consent")+stat("Completed jobs",c.completed_jobs||0,"OTP &amp; payment verified")+stat("Net earnings",bdt((state.financialSummary&&state.financialSummary.workshop_net)||0),"After MECH commission")}</div>`+
`<div class="grid-2"><div class="card"><h3 class="card-title">Declared workshop capabilities</h3><p class="card-sub" style="margin-bottom:12px;">Requests are matched only when your workshop supports the vehicle type and required repair capabilities.</p><div class="v3-chip-grid">${sh.supports_car?`<span class="badge badge-steel">Car Supported</span>`:""}${sh.supports_bike?`<span class="badge badge-copper">Motorcycle Supported</span>`:""}${(sh.capabilities||[]).map(cap=>`<span class="badge">${esc(cap.replace(/_/g," "))}</span>`).join("")}</div></div><div class="card"><h3 class="card-title">Key workshop rules</h3><ul style="padding-left:18px;margin:8px 0 0;font-size:13px;color:var(--ink-secondary);line-height:1.7;"><li>${esc(bi("If additional parts or labour are required after vehicle inspection, send an itemized quotation first and wait for customer approval before starting extra work.","গাড়ি পরীক্ষার পর অতিরিক্ত পার্টস বা মজুরি লাগলে আগে বিস্তারিত কোটেশন পাঠান এবং কাস্টমারের অনুমোদন ছাড়া অতিরিক্ত কাজ শুরু করবেন না।"))}</li><li>${esc(bi("Always upload an after-service photo upon finishing repairs and verify the customer's 4-digit OTP to complete the job.","কাজ শেষে অবশ্যই কাজের পরের ছবি আপলোড করুন এবং কাস্টমারের ৪-সংখ্যার ওটিপি দিয়ে কাজ সম্পন্ন করুন।"))}</li></ul></div></div>`;

$("wsGoRequestsBtn").onclick=()=>{state.activeTab="requests";renderSidebar();renderMain();};
qsa(main,".ws-att-jump",btn=>{btn.onclick=()=>{state.activeTab=btn.dataset.tab||"active";renderSidebar();renderMain();};});
$("wsSyncGpsBtn").onclick=()=>{
if(!navigator.geolocation)return showToast("GPS not available in this browser.");
navigator.geolocation.getCurrentPosition(async pos=>{
try{const res=await api("/api/workshop/status",{method:"PATCH",body:JSON.stringify({is_online:state.shop.is_online,lat:pos.coords.latitude,lng:pos.coords.longitude})});showToast("Workshop GPS coordinates updated.");if(res.shop)applyShopPatch(res.shop);}catch(err){showToast(err.message);}
},()=>showToast("GPS permission declined."));
};
}

function renderWsRequests(main){
const list=state.nearbyRequests||[];
main.innerHTML=
head(`<span>Booking requests</span> (<span class="mono">${list.length}</span>)`,"Open requests within 25 km matching your workshop capabilities.")+
(!state.shop.is_online?`<div class="alert alert-amber">${esc(bi("Your workshop is Offline. Click Shop Closed at the top to view and accept incoming requests.","নতুন রিকোয়েস্ট দেখতে উপরের দোকান বন্ধ বাটন থেকে দোকান চালু করুন।"))}</div>`:"")+
(list.length===0?`<div class="card"><p class="card-sub">${esc(bi("No open requests available right now.","এই মুহূর্তে কোনো নতুন ওপেন রিকোয়েস্ট নেই।"))}</p></div>`:`<div style="display:flex;flex-direction:column;gap:16px;">${list.map(r=>`<div class="card"><div class="card-header"><div><div class="v3-chip-grid"><strong class="mono" style="font-size:17px;">${esc(r.booking_code)}</strong><span class="badge ${r.booking_type==="diagnosis"?"badge-copper":"badge-steel"}">${r.booking_type==="diagnosis"?"Preliminary Diagnosis":"Specific Repair"}</span><span class="badge">${esc(r.service_mode.toUpperCase())}</span>${r.distance_km!=null?`<span class="mono badge">${r.distance_km} km</span>`:""}</div><h3 class="card-title" style="margin-top:8px;">${esc(r.vehicle_type==="car"?"Car":"Motorcycle")} · ${esc(r.vehicle_model||"")} ${r.vehicle_plate?"("+esc(r.vehicle_plate)+")":""}</h3><div style="font-size:13.5px;color:var(--ink-secondary);margin-top:4px;"><span>Customer</span>: <strong>${esc(r.customer_name)}</strong> (<span class="mono">${esc(r.customer_phone)}</span>) · ${esc(r.zone_label||r.zone)} — ${esc(r.address_text)}</div></div><div class="mono" style="font-size:18px;font-weight:600;">${bdt(r.approved_total)}</div></div><div style="margin-bottom:12px;"><div style="font-size:12.5px;font-weight:500;color:var(--muted);margin-bottom:6px;">${(r.issues||[]).length} issue(s) selected</div><div style="display:flex;flex-direction:column;gap:6px;">${(r.issues||[]).map(i=>`<div class="card-muted" style="padding:8px 12px;font-size:13px;"><strong>${esc(i.problem_name_snapshot)}</strong>${i.customer_description?` — ${esc(i.customer_description)}`:""}</div>`).join("")}</div></div><div class="v3-chip-grid"><input type="text" class="accept-mech-input" data-code="${esc(r.booking_code)}" placeholder="Assigned mechanic name (internal note, optional)" style="max-width:260px;"/>${btnH("btn-primary btn-lg ws-accept-btn",`data-code="${esc(r.booking_code)}"`,`${ico("check",16)} <span>Accept</span>`)+(r.service_mode!=="roadside"?btnH("btn-secondary ws-propose-btn",`data-code="${esc(r.booking_code)}"`,`${ico("clock",15)} <span>Propose another time</span>`):"")+btnH("btn-danger ws-decline-btn",`data-code="${esc(r.booking_code)}"`,"Reject with reason")}${r.maps_url?`<a href="${esc(r.maps_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-outline btn-sm">${ico("map-pin",14)} <span>Open Map</span></a>`:""}</div></div>`).join("")}</div>`);

qsa(main,".ws-accept-btn",btn=>{btn.onclick=()=>{
const code=btn.dataset.code,mech=main.querySelector(`.accept-mech-input[data-code="${code}"]`)?.value.trim()||"";
withMut(btn,"Accepting...",async()=>{const res=await api(`/api/workshop/bookings/${code}/accept`,{method:"POST",body:JSON.stringify({assigned_mechanic_name:mech})});state.selectedJobCode=code;state.activeTab="active";showToast(`Accepted ${code}`);await syncAfter(res);});
};});

qsa(main,".ws-propose-btn",btn=>{btn.onclick=()=>{
const code=btn.dataset.code,today=new Date().toISOString().slice(0,10);
openModal("Propose another time",
fld("Preferred Service Date",`<input id="wsPropDate" type="date" name="proposed_date" value="${esc(today)}" required/>`)+
fld("Preferred Time Window (8 AM – 11 PM)",`<input id="wsPropSlot" type="text" name="proposed_slot" value="2:00 PM - 3:30 PM" placeholder="e.g. Today 5:30 PM" required/>`)+
fld("Clear explanation for customer",`<input id="wsPropNote" type="text" name="proposal_note" value="Bay and mechanic available at this slot"/>`)+
`<div style="display:flex;gap:8px;justify-content:flex-end;">${btnH("btn-secondary btn-sm",'id="wsModalCancelBtn"',"Cancel")+subH("btn-primary btn-sm","Send")}</div>`,
async fd=>{state.isMutating=true;try{const res=await api(`/api/workshop/bookings/${code}/propose-time`,{method:"POST",body:JSON.stringify({proposed_date:String(fd.get("proposed_date")||"").trim(),proposed_slot:String(fd.get("proposed_slot")||"").trim(),proposal_note:String(fd.get("proposal_note")||"").trim()})});showToast(`Proposed alternative appointment for ${code}`);await syncAfter(res);}finally{state.isMutating=false;}});
};});

qsa(main,".ws-decline-btn",btn=>{btn.onclick=()=>{
const code=btn.dataset.code;
openModal("Reject with reason",
fld("Workshop Rejection Reason",`<input id="wsRejectReason" type="text" name="reason" value="Workshop bays are currently full" required/>`)+
`<div style="display:flex;gap:8px;justify-content:flex-end;">${btnH("btn-secondary btn-sm",'id="wsModalCancelBtn"',"Cancel")+subH("btn-danger btn-sm","Reject")}</div>`,
async fd=>{state.isMutating=true;try{await api(`/api/workshop/bookings/${code}/reject`,{method:"POST",body:JSON.stringify({reason:String(fd.get("reason")||"").trim()||"Workshop unavailable"})});state.nearbyRequests=state.nearbyRequests.filter(x=>x.booking_code!==code);state.feedEtag="";recomputeLocalCounts();showToast(`Rejected ${code}`);renderSidebar();renderMain();}finally{state.isMutating=false;}});
};});
}

function renderWsActiveJobs(main){
const jobs=getActiveJobs();
if(!jobs.length){main.innerHTML=head(`<span>Active jobs</span> (<span class="mono">0</span>)`,"Accepted jobs in progress or awaiting payment settlement appear here.")+`<div class="card"><p class="card-sub">No active jobs right now. Check New Requests to accept a job.</p></div>`;return;}
main.innerHTML=head(`<span>Active jobs</span> (<span class="mono">${jobs.length}</span>)`,"Follow the step-by-step buttons on each job card.")+`<div style="display:flex;flex-direction:column;gap:20px;">${jobs.map(renderSingleActiveJobCard).join("")}</div>`;
bindActiveJobCardEvents(main);
}

function renderSingleActiveJobCard(b){
const code=b.booking_code,c=esc(code),op=state.openPanelByJob[code]||"",pq=b.pending_quotation,d=ensureQuoteDraft(b);
const locked=["PENDING_CUSTOMER","CLARIFICATION_REQUESTED","REJECTED"].includes(b.quote_status)||b.repair_status==="SECOND_VISIT_APPROVAL_PENDING";
const done=b.repair_status==="REPAIR_COMPLETED"||b.repair_status==="CLOSED_WITHOUT_REPAIR";
const wa=waCustomerHref(b,state.shop?.shop_name||"MECH Workshop"),pendPay=(b.payments||[]).find(p=>p.status==="PAYMENT_VERIFICATION_PENDING");

return `<section class="card" data-job-card="${c}" style="border-width:1.5px;border-color:var(--border-strong);"><div class="card-header"><div><div class="v3-chip-grid"><strong class="mono" style="font-size:18px;">${c}</strong>${statusBadge(b.status)}${statusBadge(b.repair_status)}${statusBadge(b.payment_status)}</div><h3 class="card-title" style="margin-top:8px;">${b.vehicle_type==="car"?"Car":"Motorcycle"} · ${esc(b.vehicle_model||"")} ${b.vehicle_plate?"("+esc(b.vehicle_plate)+")":""}</h3><div style="font-size:13.5px;color:var(--ink-secondary);margin-top:4px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;"><span><span>Customer</span>: <strong>${esc(b.customer_name)}</strong> · <span>Mobile Number</span>: <a href="tel:${esc(b.customer_phone)}" class="mono" style="text-decoration:underline;">${esc(b.customer_phone)}</a> · ${esc(b.zone_label||b.zone)} — ${esc(b.address_text)}</span>${wa?`<a href="${esc(wa)}" target="_blank" rel="noopener noreferrer" class="btn btn-whatsapp btn-xs">${ico("message-square",13)} <span>WhatsApp Customer</span></a>`:""}</div></div><div style="text-align:right;"><div style="font-size:12px;color:var(--muted);">Current Approved Bill</div><div class="mono" style="font-size:20px;font-weight:600;color:var(--ink);">${bdt(b.approved_total)}</div>${pq?`<div class="mono" style="font-size:13px;color:var(--mech-copper);margin-top:2px;">Proposed V${pq.version_num}: ${bdt(pq.new_total)}</div>`:""}</div></div>`+
(pq&&window.MECH_UI?.quoteDiffHtml?window.MECH_UI.quoteDiffHtml(b.approved_total,pq.new_total,pq.version_num,bdt):"")+
`<div class="v3-chip-grid" style="margin-bottom:14px;">${(b.issues||[]).map(i=>`<span class="badge">${esc(i.problem_name_snapshot)}${i.customer_description?": "+esc(i.customer_description):""}</span>`).join("")}${b.parts_supplied_by==="customer"?`<span class="badge badge-amber">Customer Supplied Parts — Labour Only</span>`:""}${b.transferred_to_workshop?`<span class="badge badge-steel">Transferred to Workshop Bay</span>`:""}</div>`+
(b.vehicle_profile_details?`<div class="card-muted" style="margin-bottom:14px;display:flex;gap:12px;align-items:center;flex-wrap:wrap;">${b.vehicle_profile_details.photo_path?`<img src="${esc(b.vehicle_profile_details.photo_path)}" alt="Vehicle" style="width:68px;height:52px;object-fit:cover;border-radius:8px;"/>`:""}<div style="font-size:12.5px;"><strong>${esc(b.vehicle_profile_details.brand_model||b.vehicle_model||"")}</strong><div style="color:var(--muted);">${b.vehicle_profile_details.engine_cc?esc(b.vehicle_profile_details.engine_cc)+" · ":""}${b.vehicle_profile_details.fuel_type?esc(b.vehicle_profile_details.fuel_type)+" · ":""}${esc(b.vehicle_profile_details.transmission||"")}</div></div></div>`:"")+
(pq&&pq.status==="CLARIFICATION_REQUESTED"&&pq.customer_note?`<div class="alert alert-amber"><strong>Customer note</strong> (V${pq.version_num}): "${esc(pq.customer_note)}"</div>`:"")+
(b.repair_status==="SECOND_VISIT_APPROVAL_PENDING"?`<div class="alert alert-copper">${esc(bi("Second visit is awaiting customer approval. Repair cannot resume until the customer approves.","দ্বিতীয় ভিজিট কাস্টমারের অনুমোদনের অপেক্ষায় আছে। কাস্টমার অনুমোদন না দেওয়া পর্যন্ত মেরামত শুরু করা যাবে না।"))}</div>`:"")+
(!done?`<div class="card-muted" style="margin-bottom:14px;"><div style="font-size:12.5px;font-weight:600;color:var(--ink-secondary);margin-bottom:10px;">1. Update repair progress</div><div class="v3-chip-grid">${btnH("btn-secondary btn-sm ws-prog-btn",`data-code="${c}" data-st="ARRIVED"`,esc(bi("Confirm arrival","পৌঁছেছি")))+btnH("btn-secondary btn-sm ws-prog-btn",`data-code="${c}" data-st="INSPECTION_IN_PROGRESS"`,esc(bi("Start inspection","পরীক্ষা শুরু")))+(b.quote_status==="ESTIMATE"&&b.booking_type!=="diagnosis"?btnH("btn-steel btn-sm ws-confirm-est-btn",`data-code="${c}"`,`${esc(bi("Confirm estimate and start","আনুমানিক বিলে কাজ শুরু"))} (${bdt(b.approved_total)})`):"")+btnH("btn-secondary btn-sm ws-prog-btn",`data-code="${c}" data-st="WAITING_FOR_PARTS" ${locked?"disabled":""}`,"Waiting for Parts")+btnH("btn-charcoal btn-sm ws-prog-btn",`data-code="${c}" data-st="REPAIR_IN_PROGRESS" ${locked?"disabled":""}`,esc(bi("Start repair","মেরামত চলছে")))+(b.service_mode!=="in_workshop"&&!b.transferred_to_workshop?btnH("btn-outline btn-sm ws-transfer-bay-btn",`data-code="${c}"`,"Transfer to Workshop Bay"):"")+btnH("btn-danger btn-sm ws-report-cust-btn",`data-code="${c}"`,"Flag No-Show / Issue")}</div></div><div class="card-muted" style="margin-bottom:14px;"><div style="font-size:12.5px;font-weight:600;color:var(--ink-secondary);margin-bottom:10px;">2. Upload before &amp; after photos</div><div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;"><label class="btn btn-secondary btn-sm" style="cursor:pointer;"><span>${b.before_photo_path?`${ico("check",13)} ${esc(bi("Update before photo","আগের ছবি পরিবর্তন"))}`:esc(bi("Before Work Photo","কাজের আগের ছবি"))}</span><input type="file" accept="image/png,image/jpeg,image/webp" class="ws-photo-input" data-code="${c}" data-ptype="BEFORE_SERVICE" style="display:none;"/></label><label class="btn btn-secondary btn-sm" style="cursor:pointer;"><span>${b.after_photo_path?`${ico("check",13)} ${esc(bi("Update after photo","পরের ছবি পরিবর্তন"))}`:esc(bi("After Work Photo","কাজের পরের ছবি"))}</span><input type="file" accept="image/png,image/jpeg,image/webp" class="ws-photo-input" data-code="${c}" data-ptype="AFTER_SERVICE" style="display:none;"/></label><span style="font-size:12px;color:var(--muted);">Uploaded: <span class="mono">${(b.work_photos||[]).length}</span></span></div></div><div class="v3-chip-grid" style="margin-bottom:12px;">${btnH(`btn-sm ${op==="diag"?"btn-charcoal":"btn-outline"} ws-panel-toggle`,`data-code="${c}" data-panel="diag"`,"Save diagnosis report")+btnH(`btn-sm ${op==="quote"?"btn-primary":"btn-outline"} ws-panel-toggle`,`data-code="${c}" data-panel="quote"`,pq?esc(bi("Revise quotation","বিল সংশোধন")):"Itemized Quotation")+btnH(`btn-sm ${op==="second_visit"?"btn-charcoal":"btn-outline"} ws-panel-toggle`,`data-code="${c}" data-panel="second_visit"`,esc(bi("Request second visit","দ্বিতীয় ভিজিট")))+(b.service_mode==="in_workshop"?btnH(`btn-sm ${op==="handover"?"btn-charcoal":"btn-outline"} ws-panel-toggle`,`data-code="${c}" data-panel="handover"`,"In-Workshop Vehicle Handover Record"):"")+btnH(`btn-sm ${op==="complete"?"btn-success":"btn-outline"} ws-panel-toggle`,`data-code="${c}" data-panel="complete" ${locked?"disabled":""}`,"Verify OTP &amp; mark repair completed")}</div>`:`<div class="alert alert-green"><strong>${esc(bi("Repair completed","মেরামত সম্পন্ন হয়েছে"))}</strong> — <span class="mono">${bdt(b.approved_total)}</span> (${esc(b.payment_status)})${pendPay?`<div style="margin-top:6px;"><span>Payment Method</span>: <strong>${esc(pendPay.payment_method)}</strong> · <span class="mono">${esc(pendPay.transaction_ref)}</span></div>`:""}</div>${b.payment_status!=="PAID"?btnH("btn-success btn-lg ws-record-cash-btn",`data-code="${c}"`,`${ico("check",16)} <span>${esc(bi("Confirm payment received","পেমেন্ট বুঝে পেয়েছি"))}</span> (${bdt(b.approved_total)})`):""}`)+
(op==="handover"&&b.service_mode==="in_workshop"?`<form class="card ws-handover-form" data-code="${c}" style="margin-top:12px;background:var(--bg-subtle);"><h4 class="card-title" style="margin-bottom:10px;">In-Workshop Vehicle Handover &amp; Return Condition</h4><div class="form-grid-2">${fld("Odometer (km)",`<input type="number" name="odometer_km" min="0" value="${b.vehicle_handover?.odometer_km??b.odometer_km??""}" placeholder="42500"/>`)+fld("Fuel Level",`<input type="text" name="fuel_level" value="${esc(b.vehicle_handover?.fuel_level||"")}" placeholder="e.g. Half / 50%"/>`)}</div><div class="form-grid-2">${fld("Visible Condition",`<input type="text" name="visible_condition" value="${esc(b.vehicle_handover?.visible_condition||"")}" placeholder="e.g. Clean exterior, dusty bumper"/>`)+fld("Existing Scratches / Damage",`<input type="text" name="existing_damage" value="${esc(b.vehicle_handover?.existing_damage||"")}" placeholder="e.g. Minor scratch on left fender"/>`)}</div><div class="form-grid-2">${fld("Accessories / Keys Received",`<input type="text" name="accessories_keys" value="${esc(b.vehicle_handover?.accessories_keys||"")}" placeholder="e.g. 1 remote key, spare wheel"/>`)+fld("Return Condition (when handing back)",`<input type="text" name="return_condition" value="${esc(b.vehicle_handover?.return_condition||"")}" placeholder="Optional — fill at vehicle return"/>`)}</div><label style="display:flex;align-items:center;gap:8px;font-size:13px;margin-bottom:10px;"><input type="checkbox" name="test_drive_authorized" ${b.vehicle_handover?.test_drive_authorized?"checked":""}/><span>Customer verbally consented to short test-drive (customer can also confirm in portal)</span></label>${subH("btn-primary btn-sm","Save Vehicle Handover Record")}</form>`:"")+
(op==="diag"&&!done?`<form class="card ws-diag-form" data-code="${c}" style="margin-top:12px;background:var(--bg-subtle);"><h4 class="card-title" style="margin-bottom:12px;">Preliminary Diagnosis &amp; Inspection</h4><div class="form-grid-2">${fld("Diagnosis outcome",`<select name="outcome_type" class="diag-outcome-sel" required><option value="IMMEDIATE_REPAIR_POSSIBLE">1. Immediate repair possible on spot</option><option value="PARTS_REQUIRED">2. Spare parts procurement required</option><option value="SPECIALIST_TOOLS_REQUIRED">3. Specialist tools / scanner required</option><option value="WORKSHOP_TRANSFER_REQUIRED">4. Workshop bay transfer / towing required</option><option value="ROOT_CAUSE_NOT_IDENTIFIED">5. Root cause NOT identified yet (further test needed)</option></select>`)+fld("Estimated repair labour/parts cost (BDT)",`<input type="number" name="estimated_repair_cost" min="0" value="0" required/>`)}</div><div class="form-grid-2">${fld("Inspection findings",`<textarea name="findings" placeholder="Document exact mechanical/electrical findings..." required></textarea>`)+fld("Checks performed",`<textarea name="checks_performed" placeholder="e.g. Multimeter voltage check, compression test, OBD scan..." required></textarea>`)}</div><div class="form-grid-2">${fld("Recommended work",`<input type="text" name="recommended_work" placeholder="Recommended repair action" required/>`)+fld("Required parts / specialist equipment (optional)",`<input type="text" name="required_parts" placeholder="e.g. Fuel pump relay, NGK spark plug"/>`)}</div>${fld("Next diagnostic step (Mandatory if root cause NOT identified)",`<input type="text" name="next_diagnostic_step" placeholder="Required if outcome #5 selected"/>`)+subH("btn-primary btn-sm","Save diagnosis report")}</form>`:"")+
(op==="quote"&&!done?`<div class="card ws-quote-builder" data-code="${c}" style="margin-top:12px;background:var(--bg-subtle);"><div class="card-header"><div><h4 class="card-title">Itemized Quotation</h4><p class="card-sub">Visit fee (${bdt(b.visit_fee)}) and Diagnosis fee (${bdt(b.diagnosis_fee)}) are preserved automatically.</p></div><span class="badge badge-steel">${bdt(b.approved_total)}</span></div><div style="font-weight:600;font-size:13px;margin-bottom:8px;">${esc(bi("Spare parts","পার্টসের তালিকা"))}</div><div class="v3-chip-grid" style="margin-bottom:8px;">${btnH("btn-secondary btn-xs ws-quote-preset",`data-code="${c}" data-pname="Engine Oil + Filter Pack (Standard)" data-pprice="1200" data-lprice="300"`,"+ Oil &amp; Filter Preset")+btnH("btn-secondary btn-xs ws-quote-preset",`data-code="${c}" data-pname="Front Brake Pad Set (OEM)" data-pprice="850" data-lprice="250"`,"+ Brake Pad Preset")+btnH("btn-secondary btn-xs ws-quote-preset",`data-code="${c}" data-pname="Spark Plug / Battery Check (Genuine)" data-pprice="400" data-lprice="200"`,"+ Ignition Preset")}</div><div class="quote-parts-rows" data-code="${c}">${d.parts.map((p,i)=>`<div class="ws-quote-part-row"><input type="text" class="qp-name" data-idx="${i}" value="${esc(p.part_name)}" placeholder="Part name (e.g. Brake pad set)"/><input type="number" class="qp-qty" data-idx="${i}" min="1" max="500" value="${esc(p.quantity)}" placeholder="Qty"/><input type="number" class="qp-price" data-idx="${i}" min="0" value="${esc(p.unit_price)}" placeholder="Unit ৳"/>${btnH("btn-danger btn-sm qp-del",`data-idx="${i}" aria-label="Remove"`,ico("x",13))}</div>`).join("")}</div>${btnH("btn-secondary btn-sm ws-add-part-row",`data-code="${c}" style="margin-bottom:16px;"`,"+ Add spare part row")}<div style="font-weight:600;font-size:13px;margin-bottom:8px;">${esc(bi("Repair labour","মজুরির বিবরণ"))}</div><div class="quote-labor-rows" data-code="${c}">${d.labors.map((l,i)=>`<div class="ws-quote-labor-row"><input type="text" class="ql-desc" data-idx="${i}" value="${esc(l.description)}" placeholder="Labour work description"/><input type="number" class="ql-charge" data-idx="${i}" min="0" value="${esc(l.charge)}" placeholder="Charge ৳"/>${btnH("btn-danger btn-sm ql-del",`data-idx="${i}" aria-label="Remove"`,ico("x",13))}</div>`).join("")}</div>${btnH("btn-secondary btn-sm ws-add-labor-row",`data-code="${c}" style="margin-bottom:16px;"`,"+ Add labour row")}<div class="form-grid-2">${fld("Additional visit / transport charge (BDT)",`<input type="number" class="q-transport" min="0" value="${esc(d.transport)}"/>`)+fld("Specialist inspection charge (BDT)",`<input type="number" class="q-inspection" min="0" value="${esc(d.inspection)}"/>`)}</div>${fld("Clear explanation for customer",`<input type="text" class="q-reason" value="${esc(d.reason)}" placeholder="Explain parts brand, warranty, and why this work is needed..."/>`)+btnH("btn-primary btn-sm ws-submit-quote-btn",`data-code="${c}"`,"Send quotation for customer consent")}</div>`:"")+
(op==="second_visit"&&!done?`<form class="card ws-sv-form" data-code="${c}" style="margin-top:12px;background:var(--bg-subtle);"><h4 class="card-title" style="margin-bottom:8px;">${esc(bi("Request second visit","দ্বিতীয় ভিজিট ও যাতায়াত অনুমোদন"))}</h4><p class="card-sub" style="margin-bottom:14px;">Duplicate diagnosis fees are never charged. Workshop oversight forces additional transport to ৳0.</p><div class="form-grid-2">${fld("Reason for second visit",`<select name="reason_category"><option value="UNAVAILABLE_PARTS">Unavailable rare spare parts</option><option value="SPECIALIST_EQUIPMENT_NEEDED">Heavy / specialist equipment required</option><option value="WORKSHOP_BAY_TRANSFER">Transfer to workshop lift / bay</option><option value="CUSTOMER_RESCHEDULED">Customer requested later time</option><option value="WORKSHOP_FORGOT_STANDARD_TOOLS">Workshop forgot standard tools (৳0 transport)</option><option value="OUTSIDE_DECLARED_CAPABILITY">Outside workshop capability (৳0 transport)</option></select>`)+fld("Responsibility classification",`<select name="fault_party"><option value="GENUINE_PARTS_OR_EQUIPMENT">Genuine parts / specialist gear needed</option><option value="CUSTOMER_REQUESTED">Customer requested reschedule</option><option value="WORKSHOP_FORGOT_TOOLS">Workshop oversight / forgot tools (৳0 transport)</option><option value="OUTSIDE_DECLARED_CAPABILITY">Outside declared capability (৳0 transport)</option></select>`)}</div><div class="form-grid-3">${fld("Expected return time / ETA",`<input type="text" name="expected_return_slot" placeholder="e.g. Today 5:30 PM" required/>`)+fld("Additional transport fee (BDT)",`<input type="number" name="additional_transport_fee" min="0" value="200"/>`)+fld("Updated repair labour total (BDT)",`<input type="number" name="additional_labor" min="0" value="${Number(b.labor_cost||0)}"/>`)}</div>${fld("Detailed explanation for customer",`<textarea name="explanation" placeholder="Explain what part/tool is needed and when you will return..." required></textarea>`)+subH("btn-primary btn-sm","Send second-visit request to customer")}</form>`:"")+
(op==="complete"&&!done?`<form class="card ws-complete-form" data-code="${c}" style="margin-top:12px;background:var(--teal-soft);border-color:rgba(22,101,52,0.3);" novalidate><h4 class="card-title" style="margin-bottom:8px;">Verify OTP &amp; mark repair completed</h4><p class="card-sub" style="margin-bottom:14px;">Both an After-Service photo and completion notes are mandatory.</p><div class="alert alert-red ws-complete-err" style="display:none;"></div>${!b.after_photo_path?fld("After-service photo",`<input type="file" name="after_file" accept="image/png,image/jpeg,image/webp" required/>`):`<div class="badge badge-green" style="margin-bottom:12px;">${ico("check",13)} <span>After-service photo</span></div>`}<div class="form-grid-2">${fld("Customer's 4-digit completion OTP",`<input type="text" name="otp" inputmode="numeric" maxlength="4" placeholder="4819" class="mono" style="font-size:18px;letter-spacing:4px;" required/>`)+fld("Repair completion notes",`<input type="text" name="completion_notes" value="${esc(b.completion_notes||"")}" placeholder="Summary of parts installed & tests passed" required/>`)}</div><button type="submit" class="btn btn-success btn-lg ws-complete-submit-btn">Verify OTP &amp; mark repair completed</button></form>`:"")+
`<div class="card-muted" style="margin-top:12px;"><div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">Direct In-Job Chat with Workshop (${(b.messages||[]).length})</div><div style="max-height:130px;overflow-y:auto;display:flex;flex-direction:column;gap:4px;margin-bottom:8px;">${(b.messages||[]).map(m=>`<div style="font-size:12px;"><strong>${esc(m.sender_name)} (${esc(m.sender_role)}):</strong> ${esc(m.message)}</div>`).join("")||`<div style="font-size:12px;color:var(--muted);">No messages yet.</div>`}</div><form class="ws-chat-form" data-code="${c}" style="display:flex;gap:6px;"><input type="text" name="msg" placeholder="Reply to customer (ETA, gate, parts)..." style="flex:1;"/>${subH("btn-secondary btn-sm","Send")}</form></div></section>`;
}

function syncDraftFromDom(cardEl,code){
const d=state.quoteDrafts[code],b=cardEl?.querySelector(".ws-quote-builder");if(!d||!b)return;
d.parts=Array.from(b.querySelectorAll(".qp-name")).map((el,i)=>({part_name:el.value,quantity:b.querySelector(`.qp-qty[data-idx="${i}"]`)?.value||1,unit_price:b.querySelector(`.qp-price[data-idx="${i}"]`)?.value||""}));
d.labors=Array.from(b.querySelectorAll(".ql-desc")).map((el,i)=>({description:el.value,charge:b.querySelector(`.ql-charge[data-idx="${i}"]`)?.value||""}));
d.transport=b.querySelector(".q-transport")?.value||0;d.inspection=b.querySelector(".q-inspection")?.value||0;d.reason=b.querySelector(".q-reason")?.value||"";
}

function bindActiveJobCardEvents(main){
qsa(main,".ws-prog-btn",btn=>{btn.onclick=()=>withMut(btn,"",async()=>{const res=await api(`/api/workshop/bookings/${btn.dataset.code}/status`,{method:"PATCH",body:JSON.stringify({repair_status:btn.dataset.st})});showToast(`Updated ${btn.dataset.code} (${btn.dataset.st.replace(/_/g," ")})`);await syncAfter(res);});});
qsa(main,".ws-confirm-est-btn",btn=>{btn.onclick=()=>withMut(btn,"",async()=>{const res=await api(`/api/workshop/bookings/${btn.dataset.code}/confirm-estimate`,{method:"POST",body:"{}"});showToast("Initial estimate confirmed.");await syncAfter(res);});});
qsa(main,".ws-handover-form",form=>{form.onsubmit=e=>{e.preventDefault();const code=form.dataset.code,fd=new FormData(form);withMut(form.querySelector("button[type='submit']"),"",async()=>{const res=await api(`/api/workshop/bookings/${code}/handover`,{method:"POST",body:JSON.stringify({odometer_km:fd.get("odometer_km")?Number(fd.get("odometer_km")):null,fuel_level:fd.get("fuel_level"),visible_condition:fd.get("visible_condition"),existing_damage:fd.get("existing_damage"),accessories_keys:fd.get("accessories_keys"),return_condition:fd.get("return_condition"),test_drive_authorized:isChk(form,"test_drive_authorized")})});state.openPanelByJob[code]="";showToast(`Vehicle handover saved for ${code}`);await syncAfter(res);});};});
qsa(main,".ws-photo-input",inp=>{inp.onchange=async e=>{const f=e.target.files?.[0];if(!f)return;state.isMutating=true;try{const dataUrl=await readFileAsDataUrl(f),res=await api(`/api/bookings/${inp.dataset.code}/photos`,{method:"POST",body:JSON.stringify({photo_type:inp.dataset.ptype,photo_data:dataUrl,caption:`${inp.dataset.ptype} uploaded by workshop`})});showToast(`${inp.dataset.ptype.replace(/_/g," ")} uploaded.`);await syncAfter(res);}catch(err){showToast(err.message);}finally{state.isMutating=false;}};});
qsa(main,".ws-panel-toggle",btn=>{btn.onclick=()=>{const c=btn.dataset.code;syncDraftFromDom(main.querySelector(`[data-job-card="${c}"]`),c);state.openPanelByJob[c]=state.openPanelByJob[c]===btn.dataset.panel?"":btn.dataset.panel;renderMain();};});
qsa(main,".ws-diag-form",form=>{form.onsubmit=e=>{e.preventDefault();const code=form.dataset.code;withMut(form.querySelector("button[type='submit']"),"",async()=>{const res=await api(`/api/workshop/bookings/${code}/diagnosis`,{method:"POST",body:JSON.stringify({outcome_type:form.elements.outcome_type.value,estimated_repair_cost:Number(form.elements.estimated_repair_cost.value||0),findings:form.elements.findings.value.trim(),checks_performed:form.elements.checks_performed.value.trim(),recommended_work:form.elements.recommended_work.value.trim(),required_parts:form.elements.required_parts.value.trim(),next_diagnostic_step:form.elements.next_diagnostic_step.value.trim()})});state.openPanelByJob[code]="";showToast("Structured diagnosis report saved.");await syncAfter(res);});};});
qsa(main,".ws-add-part-row",btn=>{btn.onclick=()=>{const c=btn.dataset.code;syncDraftFromDom(main.querySelector(`[data-job-card="${c}"]`),c);state.quoteDrafts[c].parts.push({part_name:"",quantity:1,unit_price:""});renderMain();};});
qsa(main,".ws-add-labor-row",btn=>{btn.onclick=()=>{const c=btn.dataset.code;syncDraftFromDom(main.querySelector(`[data-job-card="${c}"]`),c);state.quoteDrafts[c].labors.push({description:"",charge:""});renderMain();};});
qsa(main,".ws-quote-builder",b=>{const c=b.dataset.code,ce=main.querySelector(`[data-job-card="${c}"]`);qsa(b,".qp-del",d=>{d.onclick=()=>{syncDraftFromDom(ce,c);state.quoteDrafts[c].parts.splice(Number(d.dataset.idx),1);renderMain();};});qsa(b,".ql-del",d=>{d.onclick=()=>{syncDraftFromDom(ce,c);state.quoteDrafts[c].labors.splice(Number(d.dataset.idx),1);renderMain();};});});
qsa(main,".ws-submit-quote-btn",btn=>{btn.onclick=()=>{
const code=btn.dataset.code;syncDraftFromDom(main.querySelector(`[data-job-card="${code}"]`),code);const d=state.quoteDrafts[code];
withMut(btn,"Sending quotation...",async()=>{const res=await api(`/api/workshop/bookings/${code}/quotations`,{method:"POST",body:JSON.stringify({part_items:d.parts.filter(p=>String(p.part_name||"").trim()!=="").map(p=>({part_name:String(p.part_name).trim(),quantity:Number(p.quantity||1),unit_price:Number(p.unit_price||0)})),labor_items:d.labors.filter(l=>String(l.description||"").trim()!=="").map(l=>({description:String(l.description).trim(),charge:Number(l.charge||0)})),additional_visit_fee:Number(d.transport||0),inspection_charge:Number(d.inspection||0),reason:String(d.reason||"").trim()})});state.openPanelByJob[code]="";delete state.quoteDrafts[code];showToast("Itemized quotation sent to customer.");await syncAfter(res);});
};});
qsa(main,".ws-sv-form",form=>{form.onsubmit=e=>{e.preventDefault();const code=form.dataset.code;withMut(form.querySelector("button[type='submit']"),"",async()=>{const res=await api(`/api/workshop/bookings/${code}/second-visit`,{method:"POST",body:JSON.stringify({reason_category:form.elements.reason_category.value,fault_party:form.elements.fault_party.value,expected_return_slot:form.elements.expected_return_slot.value.trim(),additional_transport_fee:Number(form.elements.additional_transport_fee.value||0),additional_labor:Number(form.elements.additional_labor.value||0),explanation:form.elements.explanation.value.trim()})});state.openPanelByJob[code]="";showToast("Second-visit request sent for customer approval.");await syncAfter(res);});};});
qsa(main,".ws-complete-form",form=>{form.onsubmit=async e=>{
e.preventDefault();const code=form.dataset.code,eb=form.querySelector(".ws-complete-err"),sb=form.querySelector(".ws-complete-submit-btn");
const showErr=m=>{if(eb){eb.textContent=m;eb.style.display="block";}showToast(m);};if(eb)eb.style.display="none";
const otp=normalizeOtpClient(form.elements.otp.value),notes=form.elements.completion_notes.value.trim();
if(!/^\d{4}$/.test(otp))return showErr("Please enter the customer's exact 4-digit numeric OTP.");
if(!notes)return showErr("Please enter repair completion notes before submitting.");
let afterData="";
if(form.elements.after_file){if(!form.elements.after_file.files?.[0])return showErr("Please attach an After-Service photo before verifying OTP.");try{afterData=await readFileAsDataUrl(form.elements.after_file.files[0]);}catch(err){return showErr(err.message);}}
await withMut(sb,"Verifying OTP...",async()=>{const res=await api(`/api/bookings/${code}/submit-completion`,{method:"POST",body:JSON.stringify({otp,completion_notes:notes,after_photo_data:afterData})});state.openPanelByJob[code]="";showToast(`OTP verified for ${code}.`);await syncAfter(res);});
};});
qsa(main,".ws-record-cash-btn",btn=>{btn.onclick=()=>withMut(btn,"Confirming payment...",async()=>{const res=await api(`/api/workshop/bookings/${btn.dataset.code}/confirm-payment`,{method:"POST",body:JSON.stringify({old_parts_returned:true})});showToast("Payment confirmed and disbursed.");if(res.booking)applyBookingPatch(res.booking);refreshWorkshopFeed().then(()=>{renderSidebar();renderMain();}).catch(()=>{});});});
}

function renderWsQuotations(main){
const allQ=[];state.allAssignedJobs.forEach(b=>{(b.quotation_versions||[]).forEach(qv=>allQ.push({b,qv}));});
allQ.sort((a,b)=>(b.qv.id||0)-(a.qv.id||0));
main.innerHTML=head(`<span>Quotations</span> (<span class="mono">${allQ.length}</span>)`,"Every version (V1, V2, V3...) preserved with customer approval status.")+
tbl(["Booking &amp; Version","Customer &amp; Vehicle","Reason &amp; Customer Note","Status",["Proposed Total","num-col"]],
allQ.length===0?`<tr><td colspan="5">No quotations recorded yet.</td></tr>`:allQ.map(({b,qv})=>`<tr><td class="mono"><strong>${esc(b.booking_code)}</strong> · V${qv.version_num}</td><td>${esc(b.customer_name)}<div style="font-size:12px;color:var(--muted);">${esc(b.vehicle_model||b.vehicle_type)}</div></td><td><div>${esc(qv.reason)}</div>${qv.customer_note?`<div style="font-size:12px;color:var(--mech-copper);margin-top:2px;">Customer note: ${esc(qv.customer_note)}</div>`:""}</td><td>${statusBadge(qv.status)}</td><td class="num-col mono">${bdt(qv.new_total)}</td></tr>`).join(""));
}

function renderWsHistory(main){
const list=getHistoryJobs();
main.innerHTML=head(`<span>Work history</span> (<span class="mono">${list.length}</span>)`,"Completed and closed bookings with approved bill, photos, and customer ratings.")+
(list.length===0?`<div class="card"><p class="card-sub">No completed jobs yet.</p></div>`:`<div style="display:flex;flex-direction:column;gap:14px;">${list.map(b=>`<div class="card"><div class="card-header"><div><strong class="mono">${esc(b.booking_code)}</strong> · ${statusBadge(b.status)} ${statusBadge(b.payment_status)}<div style="font-weight:500;margin-top:4px;">${esc(b.vehicle_model||b.vehicle_type)} — ${esc(b.issue_category)}</div><div style="font-size:12.5px;color:var(--muted);margin-top:2px;">Customer: ${esc(b.customer_name)} · ${esc(b.completion_notes||"N/A")}</div></div><div class="mono" style="font-size:18px;font-weight:600;">${bdt(b.approved_total)}</div></div>${b.rating_score?`<div style="font-size:13px;color:var(--teal);display:flex;align-items:center;gap:6px;">${ico("star",13)} <span>Customer rating:</span> <strong class="mono">${b.rating_score}/5</strong> — "${esc(b.rating_comment||"")}"</div>`:""}</div>`).join("")}</div>`);
}

function renderWsEarnings(main){
const sets=state.settlements||[],fs=state.financialSummary||{};
const tg=fs.gross_completed??sets.reduce((a,s)=>a+Number(s.gross_amount||0),0),tc=fs.commission_owed??sets.reduce((a,s)=>a+Number(s.platform_commission||0),0),tn=fs.workshop_net??sets.reduce((a,s)=>a+Number(s.net_shop_payout||0),0),cp=fs.commission_paid??0,co=fs.commission_outstanding??Math.max(0,tc-cp),cfg=fs.commission_config||{};
main.innerHTML=head("Earnings &amp; payouts",`<span>Payout account:</span> <strong>${esc(state.shop.payout_account||"bKash / Bank")}</strong> · <span>Settlement Cycle</span>: <strong>${esc(cfg.settlement_cycle||"weekly")}</strong>`)+
`<div class="stat-row-5">${stat("Gross completed revenue",bdt(tg))+stat("MECH commission",bdt(tc))+stat("Workshop net amount",bdt(tn))+stat("Commission paid",bdt(cp))+stat("Outstanding commission",bdt(co))}</div>`+
tbl(["Booking",["Gross Bill","num-col"],["Commission","num-col"],["Net Payout","num-col"],"Status"],
sets.length===0?`<tr><td colspan="5">Completed &amp; paid bookings appear here for settlement.</td></tr>`:sets.map(s=>`<tr><td class="mono">${esc(s.booking_code)}</td><td class="num-col mono">${bdt(s.gross_amount)}</td><td class="num-col mono">${bdt(s.platform_commission)}</td><td class="num-col mono"><strong>${bdt(s.net_shop_payout)}</strong></td><td>${statusBadge(s.status)}</td></tr>`).join(""));
}

function renderWsReviews(main){
const revs=state.reviews||[];
main.innerHTML=head(`<span>Reviews</span> (<span class="mono">${revs.length}</span>)`,"Respond professionally to verified customer reviews from completed jobs.")+
(revs.length===0?`<div class="card"><p class="card-sub">No customer reviews yet. Complete jobs to earn verified ratings.</p></div>`:revs.map(rv=>`<div class="card" style="margin-bottom:12px;"><div class="card-header" style="margin-bottom:8px;"><div><strong class="mono">${esc(rv.booking_code)}</strong> · ${esc(rv.customer_name)} <span class="badge">${esc(rv.service_mode)}</span></div><strong class="mono" style="color:var(--mech-copper);display:inline-flex;align-items:center;gap:4px;">${ico("star",12)} ${rv.rating_score}/5</strong></div><p style="margin:8px 0;font-size:13.5px;" data-i18n-skip="1">${esc(rv.rating_comment||"No written comment.")}</p>${rv.workshop_reply?`<div class="alert alert-green" style="font-size:12.5px;margin-bottom:8px;" data-i18n-skip="1"><strong>Your reply:</strong> ${esc(rv.workshop_reply)}</div>`:""}<form class="ws-review-reply-form" data-code="${esc(rv.booking_code)}" style="display:flex;gap:8px;flex-wrap:wrap;"><input type="text" name="reply" value="${esc(rv.workshop_reply||"")}" placeholder="Write a polite response to this review..." style="flex:1;min-width:220px;" required/>${subH("btn-primary btn-sm",rv.workshop_reply?"Update Reply":"Post Reply")}</form></div>`).join(""));
qsa(main,".ws-review-reply-form",form=>{form.onsubmit=async e=>{e.preventDefault();const reply=form.querySelector("input[name='reply']").value.trim(),code=form.dataset.code;try{await api(`/api/workshop/reviews/${code}/reply`,{method:"POST",body:JSON.stringify({reply})});const rv=(state.reviews||[]).find(x=>x.booking_code===code);if(rv)rv.workshop_reply=reply;showToast("Review reply saved.");renderWsReviews(main);}catch(err){showToast(err.message);}};});
}

function renderWsProfile(main){
const sh=state.shop,mechs=sh.mechanics||[],gal=sh.gallery||[];
main.innerHTML=head("Workshop Profile &amp; Operations","Manage your public marketplace storefront, capacity, hours, gallery, and internal mechanics.")+
`<form id="wsProfileForm" class="card" style="margin-bottom:18px;"><h3 class="card-title" style="margin-bottom:12px;">Public Profile &amp; Capacity</h3><div class="form-grid-2">${fld("Workshop Name",`<input type="text" name="shop_name" value="${esc(sh.shop_name)}" required/>`)+fld("Operating Hours",`<input type="text" name="operating_hours" value="${esc(sh.operating_hours||"8:00 AM - 11:00 PM")}"/>`)}</div><div class="form-grid-2">${fld("Workshop Address",`<input type="text" name="address" value="${esc(sh.address)}" required/>`)+fld("Payout Account (Bank / Primary)",`<input type="text" name="payout_account" value="${esc(sh.payout_account||"")}"/>`)}</div><div class="form-grid-2">${fld("Workshop bKash Number (Shown to Customers)",`<input type="tel" name="bkash_number" value="${esc(sh.bkash_number||"")}" placeholder="017XXXXXXXX"/>`)+fld("Workshop Nagad Number (Shown to Customers)",`<input type="tel" name="nagad_number" value="${esc(sh.nagad_number||"")}" placeholder="017XXXXXXXX"/>`)}</div><div class="form-grid-3">${fld("Max Active Jobs (Capacity)",`<input type="number" name="max_active_jobs" min="1" max="50" value="${sh.max_active_jobs||5}"/>`)+fld("SOS Response Window (mins)",`<input type="number" name="response_window_mins" min="3" max="60" value="${sh.response_window_mins||10}"/>`)+fld("Estimated Arrival ETA (mins)",`<input type="number" name="avg_eta_mins" min="10" max="180" value="${sh.avg_eta_mins||35}"/>`)}</div>${fld("Workshop Description / Bio",`<textarea name="bio" rows="3" data-i18n-skip="1">${esc(sh.bio||"")}</textarea>`)}<div style="margin:12px 0;"><div class="field-label">Supported Vehicles &amp; Service Modes</div><div class="v3-chip-grid" style="font-size:13px;">${chk("supports_car",sh.supports_car,"Cars")+chk("supports_bike",sh.supports_bike,"Motorcycles")+chk("supports_sos",sh.supports_sos,"SOS Roadside")+chk("supports_home",sh.supports_home,"In-Home")+chk("supports_in_workshop",sh.supports_in_workshop,"In-Workshop")}</div></div><div style="margin:12px 0;"><div class="field-label">Repair Capabilities</div><div class="v3-chip-grid" style="font-size:12.5px;">${ALL_CAPS.map(cap=>`<label class="badge"><input type="checkbox" name="cap" value="${cap}" ${(sh.capabilities||[]).includes(cap)?"checked":""}/> ${esc(cap.replace(/_/g," "))}</label>`).join("")}</div></div><div class="form-grid-3" style="margin-top:12px;">${fld("Upload Logo (optional)",`<input type="file" id="wsLogoFile" accept="image/png,image/jpeg,image/webp"/>`)+fld("Upload Cover Photo (optional)",`<input type="file" id="wsCoverFile" accept="image/png,image/jpeg,image/webp"/>`)+fld("Trade License / NID Photo",`<input type="file" id="wsLicenseFile" accept="image/png,image/jpeg,image/webp"/>`)}</div>${subH("btn-primary","Save Workshop Profile")}</form>`+
`<form id="wsPasswordForm" class="card" style="margin-bottom:18px;"><h3 class="card-title" style="margin-bottom:10px;">Change Workshop Password</h3><div class="form-grid-3" style="align-items:end;">${fld("Current Password",`<input type="password" name="current_password" required/>`)+fld("New Password (8+ chars)",`<input type="password" name="new_password" minlength="8" required/>`)+fld("",subH("btn-secondary","Update Password"))}</div></form>`+
`<div class="grid-2"><div class="card"><h3 class="card-title" style="margin-bottom:8px;">Workshop gallery (<span class="mono">${gal.length}/8</span>)</h3><div class="ws-gallery-grid" style="margin-bottom:10px;">${gal.map(g=>`<div style="position:relative;"><img src="${esc(g)}" alt="Gallery"/>${btnH("btn-danger btn-xs ws-del-gal-btn",`data-path="${esc(g)}" style="position:absolute;top:4px;right:4px;" aria-label="Remove"`,ico("x",12))}</div>`).join("")||`<p class="card-sub">No gallery photos uploaded yet.</p>`}</div><label class="btn btn-secondary btn-sm" style="cursor:pointer;">+ Add Gallery Photo<input type="file" id="wsGalFile" accept="image/png,image/jpeg,image/webp" style="display:none;"/></label></div><div class="card"><h3 class="card-title" style="margin-bottom:8px;">Internal Mechanics Roster (<span class="mono">${mechs.length}</span>)</h3><p class="card-sub" style="margin-bottom:10px;">Manage your workshop's own mechanics internally (no separate mechanic login needed).</p><div style="display:flex;flex-direction:column;gap:6px;margin-bottom:10px;">${mechs.map((m,i)=>`<div class="card-muted" style="padding:8px 10px;display:flex;justify-content:space-between;align-items:center;"><div><strong>${esc(m.name)}</strong> · ${esc(m.specialty||"General")} ${m.phone?"("+esc(m.phone)+")":""}</div>${btnH("btn-danger btn-sm ws-rem-mech-btn",`data-idx="${i}"`,"Remove")}</div>`).join("")||`<p class="card-sub">No internal mechanics listed yet.</p>`}</div><form id="wsAddMechForm" style="display:flex;gap:6px;flex-wrap:wrap;"><input type="text" name="m_name" placeholder="Mechanic name" required style="flex:1;min-width:120px;"/><input type="text" name="m_spec" placeholder="Specialty (e.g. Electrical)" style="flex:1;min-width:120px;"/>${subH("btn-secondary btn-sm","+ Add")}</form></div></div>`;

$("wsProfileForm").onsubmit=async e=>{
e.preventDefault();const f=e.target,fd=new FormData(f),caps=Array.from(f.querySelectorAll("input[name='cap']:checked")).map(c=>c.value);
const payload={shop_name:fd.get("shop_name"),operating_hours:fd.get("operating_hours"),address:fd.get("address"),payout_account:fd.get("payout_account"),bkash_number:fd.get("bkash_number"),nagad_number:fd.get("nagad_number"),max_active_jobs:Number(fd.get("max_active_jobs")||5),response_window_mins:Number(fd.get("response_window_mins")||10),avg_eta_mins:Number(fd.get("avg_eta_mins")||35),bio:fd.get("bio"),supports_car:isChk(f,"supports_car"),supports_bike:isChk(f,"supports_bike"),supports_sos:isChk(f,"supports_sos"),supports_home:isChk(f,"supports_home"),supports_in_workshop:isChk(f,"supports_in_workshop"),capabilities:caps};
const sb=f.querySelector("button[type='submit']");if(sb)sb.disabled=true;
try{
const lf=$("wsLogoFile")?.files?.[0],cf=$("wsCoverFile")?.files?.[0],tf=$("wsLicenseFile")?.files?.[0];
if(lf)payload.logo_data=await readFileAsDataUrl(lf);if(cf)payload.cover_data=await readFileAsDataUrl(cf);if(tf)payload.license_photo_data=await readFileAsDataUrl(tf);
const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify(payload)});showToast("Workshop profile updated.");await syncAfter(res);
}catch(err){showToast(err.message);if(sb)sb.disabled=false;}
};
$("wsGalFile")?.addEventListener("change",async e=>{const f=e.target.files?.[0];if(!f)return;try{const b64=await readFileAsDataUrl(f),res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({add_gallery_data:b64})});showToast("Gallery photo added.");await syncAfter(res);}catch(err){showToast(err.message);}});
qsa(main,".ws-del-gal-btn",b=>{b.onclick=async()=>{try{const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({remove_gallery_path:b.dataset.path})});await syncAfter(res);}catch(err){showToast(err.message);}};});
$("wsAddMechForm").onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target),updated=[...(state.shop.mechanics||[]),{name:fd.get("m_name").trim(),specialty:fd.get("m_spec").trim()||"General",active:true}];try{const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({mechanics:updated})});showToast("Internal mechanic added.");await syncAfter(res);}catch(err){showToast(err.message);}};
qsa(main,".ws-rem-mech-btn",b=>{b.onclick=async()=>{const updated=(state.shop.mechanics||[]).filter((_,i)=>i!==Number(b.dataset.idx));try{const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({mechanics:updated})});await syncAfter(res);}catch(err){showToast(err.message);}};});
}

function renderWsServices(main){
const sh=state.shop,cp=sh.custom_pricing||{};
main.innerHTML=head("Services, Modes &amp; Approximate Pricing","Configure which vehicles, service modes, and repair specialties customers see on your marketplace storefront.")+
`<form id="wsServicesForm" class="card"><h3 class="card-title" style="margin-bottom:12px;">Supported Vehicles &amp; Service Modes</h3><div class="v3-chip-grid" style="font-size:13.5px;margin-bottom:16px;">${chk("supports_car",sh.supports_car,"Cars")+chk("supports_bike",sh.supports_bike,"Motorcycles")+chk("supports_sos",sh.supports_sos,"SOS Emergency Roadside")+chk("supports_home",sh.supports_home,"In-Home Service")+chk("supports_in_workshop",sh.supports_in_workshop,"In-Workshop Bay")}</div><h3 class="card-title" style="margin-bottom:10px;">Repair Capabilities</h3><div class="v3-chip-grid" style="font-size:13px;margin-bottom:16px;">${ALL_CAPS.map(cap=>`<label class="badge" style="background:#fff;"><input type="checkbox" name="cap" value="${cap}" ${(sh.capabilities||[]).includes(cap)?"checked":""}/> ${esc(cap.replace(/_/g," "))}</label>`).join("")}</div><div class="form-grid-2">${fld("Approximate Inspection Fee (BDT)",`<input type="number" min="0" name="inspection_fee" value="${cp.inspection_fee??""}" placeholder="200"/>`)+fld("Max Active Jobs Capacity",`<input type="number" min="1" max="50" name="max_active_jobs" value="${sh.max_active_jobs||5}"/>`)}</div>${subH("btn-primary","Save Service Capabilities")}</form>`+
`<div class="card" style="margin-top:18px;"><div class="card-header"><div><h3 class="card-title">Custom Per-Problem Pricing</h3><p class="card-sub">${sh.allow_custom_pricing?"Set custom BDT rates per vehicle issue below.":"Managed by MECH Admin standard rates."}</p></div><span class="badge ${sh.allow_custom_pricing?"badge-green":""}">${sh.allow_custom_pricing?"VERIFIED":"Default"}</span></div>${sh.allow_custom_pricing?`<form id="wsCustomProblemPriceForm"><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px;margin-bottom:14px;">${(state.catalog||[]).map(svc=>`<div class="card-muted" style="padding:10px;"><div style="font-size:12.5px;font-weight:600;">${esc(svc.title)} (${esc(svc.vehicle.toUpperCase())})</div><div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;">Default: ${bdt(svc.price)}</div><input type="number" min="0" class="ws-pp-input" data-pid="${esc(svc.id)}" value="${sh.problem_prices&&sh.problem_prices[svc.id]!=null?sh.problem_prices[svc.id]:""}" placeholder="Custom ৳ (blank = default)"/></div>`).join("")}</div>${subH("btn-primary btn-sm","Save Custom Problem Prices")}</form>`:""}</div>`;

$("wsCustomProblemPriceForm")?.addEventListener("submit",async e=>{e.preventDefault();const pp={};qsa(e.target,".ws-pp-input",inp=>{if(inp.value!=="")pp[inp.dataset.pid]=Number(inp.value);});try{const res=await api("/api/workshop/problem-prices",{method:"POST",body:JSON.stringify({problem_prices:pp})});showToast("Custom per-problem pricing saved.");await syncAfter(res);}catch(err){showToast(err.message);}});
$("wsServicesForm").onsubmit=async e=>{e.preventDefault();const f=e.target,fd=new FormData(f),caps=Array.from(f.querySelectorAll("input[name='cap']:checked")).map(c=>c.value),insp=fd.get("inspection_fee"),cp2=Object.assign({},sh.custom_pricing||{});if(insp!==""&&insp!==null)cp2.inspection_fee=Number(insp);try{const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({supports_car:isChk(f,"supports_car"),supports_bike:isChk(f,"supports_bike"),supports_sos:isChk(f,"supports_sos"),supports_home:isChk(f,"supports_home"),supports_in_workshop:isChk(f,"supports_in_workshop"),capabilities:caps,max_active_jobs:Number(fd.get("max_active_jobs")||5),custom_pricing:cp2})});showToast("Workshop services and pricing updated.");await syncAfter(res);}catch(err){showToast(err.message);}};
}

function renderWsMechanics(main){
const mechs=state.shop.mechanics||[];
main.innerHTML=head(`<span>Mechanics</span> (<span class="mono">${mechs.length}</span>)`,"Manage your workshop's own technicians internally for job assignment notes. There is no separate mechanic login.")+
`<div class="card" style="margin-bottom:16px;"><h3 class="card-title" style="margin-bottom:10px;">Add Mechanic to Roster</h3><form id="wsDedicatedAddMechForm" class="form-grid-3" style="align-items:end;">${fld("Mechanic Name",`<input type="text" name="m_name" placeholder="Full name" required/>`,"margin:0;")}${fld("Specialty",`<input type="text" name="m_spec" placeholder="e.g. Car AC & Electrical"/>`,"margin:0;")}${fld("Internal Phone (optional)",`<input type="text" name="m_phone" placeholder="01XXXXXXXXX"/>`,"margin:0;")}<div style="grid-column:1/-1;">${subH("btn-primary btn-sm","Add Internal Mechanic")}</div></form></div>`+
`<div class="grid-2">${mechs.length===0?`<div class="card"><p class="card-sub">No internal mechanics added yet.</p></div>`:mechs.map((m,i)=>`<div class="card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;"><div><strong>${esc(m.name)}</strong><div style="font-size:13px;color:var(--mech-steel);margin-top:2px;">${esc(m.specialty||"General")} ${m.phone?"· "+esc(m.phone):""}</div></div>${btnH("btn-danger btn-sm ws-ded-rem-mech",`data-idx="${i}"`,"Remove")}</div>`).join("")}</div>`;

$("wsDedicatedAddMechForm").onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target),updated=[...mechs,{name:fd.get("m_name").trim(),specialty:fd.get("m_spec").trim()||"General",phone:fd.get("m_phone").trim(),active:true}];try{const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({mechanics:updated})});showToast("Mechanic added to workshop roster.");await syncAfter(res);}catch(err){showToast(err.message);}};
qsa(main,".ws-ded-rem-mech",b=>{b.onclick=async()=>{const updated=mechs.filter((_,i)=>i!==Number(b.dataset.idx));try{const res=await api("/api/workshop/profile",{method:"PATCH",body:JSON.stringify({mechanics:updated})});showToast("Mechanic removed.");await syncAfter(res);}catch(err){showToast(err.message);}};});
}

function applyFeedPayload(wsRes){
if(wsRes.csrf_token)state.csrfToken=wsRes.csrf_token;
state.shop=wsRes.shop;state.counts=wsRes.counts||state.counts;state.nearbyRequests=wsRes.nearby_requests||[];state.allAssignedJobs=wsRes.active_jobs||[];state.settlements=wsRes.settlements||[];state.reviews=wsRes.reviews||[];state.notifications=wsRes.notifications||[];state.financialSummary=wsRes.financial_summary||null;state.lastNewReqCount=Number(state.counts.new_requests||0);
state.lastDigest=JSON.stringify({online:state.shop?.is_online,snooze:state.shop?.snooze_until,counts:state.counts,nearby:state.nearbyRequests.map(r=>r.booking_code),jobs:state.allAssignedJobs.map(j=>[j.booking_code,j.status,j.repair_status,j.quote_status,j.payment_status,j.current_quote_version,j.approved_total])});
}

function saveWsBootCache(wsRes){try{sessionStorage.setItem(WS_BOOT_CACHE_KEY,JSON.stringify({ts:Date.now(),wsRes,catalog:state.catalog}));}catch(_){}}

function hydrateWsBootCache(){
try{const raw=sessionStorage.getItem(WS_BOOT_CACHE_KEY);if(!raw)return false;const p=JSON.parse(raw);if(!p||!p.ts||Date.now()-p.ts>300000||!p.wsRes?.shop)return false;if(Array.isArray(p.catalog)&&p.catalog.length)state.catalog=p.catalog;applyFeedPayload(p.wsRes);return true;}catch(_){return false;}
}

async function refreshWorkshopFeed(){state.feedEtag="";const r=await fetchWorkshopFeed(false);if(!r.notModified){applyFeedPayload(r);saveWsBootCache(r);renderHeader();}}

async function loadWorkshopData(){
const reqs=[fetchWorkshopFeed(false)];if(!state.catalog.length)reqs.push(api("/api/catalog").catch(()=>({services:[]})));
const [wsRes,catRes]=await Promise.all(reqs);if(catRes?.services)state.catalog=catRes.services;
if(!wsRes.notModified){applyFeedPayload(wsRes);saveWsBootCache(wsRes);renderHeader();}
}

async function pollWorkshop(){
if(document.hidden||state.isMutating)return;
const f=document.activeElement;if(f&&["INPUT","TEXTAREA","SELECT"].includes(f.tagName))return;
if(state.activeTab==="active"&&Object.values(state.openPanelByJob).some(Boolean))return;
try{
const wsRes=await fetchWorkshopFeed(true);if(wsRes.notModified)return;
const nextCount=Number((wsRes.counts&&wsRes.counts.new_requests)||0);
if(nextCount>state.lastNewReqCount){playIncomingChime();showToast(`New incoming request (${nextCount} waiting)`);}
const nd=JSON.stringify({online:wsRes.shop?.is_online,snooze:wsRes.shop?.snooze_until,counts:wsRes.counts,nearby:(wsRes.nearby_requests||[]).map(r=>r.booking_code),jobs:(wsRes.active_jobs||[]).map(j=>[j.booking_code,j.status,j.repair_status,j.quote_status,j.payment_status,j.current_quote_version,j.approved_total])});
if(nd!==state.lastDigest){applyFeedPayload(wsRes);saveWsBootCache(wsRes);renderHeader();renderSidebar();renderMain();}
else state.lastNewReqCount=nextCount;
}catch(_){}
}

document.addEventListener("click",async e=>{
const sb=e.target.closest(".ws-snooze-btn");
if(sb){try{const res=await api("/api/workshop/snooze",{method:"POST",body:JSON.stringify({minutes:Number(sb.dataset.mins||0)})});await syncAfter(res);}catch(err){showToast(err.message);}}
const pb=e.target.closest(".ws-quote-preset");
if(pb){const b=state.allAssignedJobs.find(x=>x.booking_code===pb.dataset.code);if(b){const d=ensureQuoteDraft(b);d.parts.push({part_name:pb.dataset.pname,quantity:1,unit_price:Number(pb.dataset.pprice)});d.labors.push({description:pb.dataset.pname+" installation",charge:Number(pb.dataset.lprice)});renderMain();}}
const bb=e.target.closest(".ws-transfer-bay-btn");
if(bb){try{const res=await api(`/api/workshop/bookings/${bb.dataset.code}/transfer-to-bay`,{method:"POST",body:JSON.stringify({reason:"Heavy garage bay / hydraulic lift required"})});showToast("Transferred to Workshop Bay.");await syncAfter(res);}catch(err){showToast(err.message);}}
const rb=e.target.closest(".ws-report-cust-btn");
if(rb){
const code=rb.dataset.code;
openModal("Flag No-Show / Issue",
fld("Issue Category",`<select id="wsFlagType" name="issue_type"><option value="NO_SHOW">Severe Delay / No Show</option><option value="REFUSED_PAYMENT">Billing / Overcharge Dispute</option><option value="MISCONDUCT">Misconduct / Safety Concern</option></select>`)+
fld("Explain clearly what happened...",`<textarea id="wsFlagNote" name="note" required>Customer unreachable on arrival</textarea>`)+
`<div style="display:flex;gap:8px;justify-content:flex-end;">${btnH("btn-secondary btn-sm",'id="wsModalCancelBtn"',"Cancel")+subH("btn-danger btn-sm","Submit")}</div>`,
async fd=>{const note=String(fd.get("note")||"").trim();if(!note)throw new Error("Note is required.");await api(`/api/workshop/bookings/${code}/report-customer`,{method:"POST",body:JSON.stringify({issue_type:fd.get("issue_type")||"NO_SHOW",note})});showToast("Customer flagged for MECH Admin review.");});
}
});

document.addEventListener("submit",async e=>{
if(e.target?.classList?.contains("ws-chat-form")){
e.preventDefault();const code=e.target.dataset.code,msg=e.target.elements.msg.value.trim();if(!msg)return;
try{const res=await api(`/api/bookings/${code}/messages`,{method:"POST",body:JSON.stringify({message:msg})});const j=(state.allAssignedJobs||[]).find(x=>x.booking_code===code);if(j&&res.message){j.messages=[...(j.messages||[]),res.message];renderMain();}else{await refreshWorkshopFeed();renderMain();}}catch(err){showToast(err.message);}
}
if(e.target?.id==="wsPasswordForm"){
e.preventDefault();const fd=new FormData(e.target);
try{await api("/api/workshop/password",{method:"POST",body:JSON.stringify({current_password:fd.get("current_password"),new_password:fd.get("new_password")})});e.target.reset();showToast("Workshop password updated.");}catch(err){showToast(err.message);}
}
});

async function init(){
$("wsMenuBtn")?.addEventListener("click",()=>{$("wsSidebar")?.classList.toggle("open");$("wsBackdrop")?.classList.toggle("open");});
$("wsBackdrop")?.addEventListener("click",closeSidebar);
document.addEventListener("keydown",e=>{if(e.key==="Escape"){closeModal();closeSidebar();}});
window.addEventListener("mech:langchange",()=>{renderHeader();renderSidebar();renderMain();});
$("wsOnlineToggleBtn")?.addEventListener("click",async()=>{
if(!state.shop)return;
try{const next=!state.shop.is_online,res=await api("/api/workshop/status",{method:"PATCH",body:JSON.stringify({is_online:next,is_available:next})});showToast(next?"Workshop set to Online.":"Workshop set to Offline.");if(res.shop){applyShopPatch(res.shop);if(next)refreshWorkshopFeed().then(()=>{renderSidebar();renderMain();}).catch(()=>{});}else{await refreshWorkshopFeed();renderSidebar();renderMain();}}catch(err){showToast(err.message);}
});
$("wsRefreshBtn")?.addEventListener("click",async()=>{await refreshWorkshopFeed();renderSidebar();renderMain();showToast("Refreshed.");});
$("wsLogoutBtn")?.addEventListener("click",async()=>{try{sessionStorage.removeItem(WS_BOOT_CACHE_KEY);}catch(_){}try{await api("/api/logout",{method:"POST",body:"{}"});}catch(_){}window.location.href="/login";});
try{
if(hydrateWsBootCache()){renderHeader();renderSidebar();renderMain();loadWorkshopData().then(()=>{renderSidebar();renderMain();}).catch(()=>{});}
else{await loadWorkshopData();renderSidebar();renderMain();}
setInterval(pollWorkshop,8000);
}catch(err){const m=$("wsMain");if(m)m.innerHTML=`<div class="alert alert-red">${esc(err.message)}</div>`;}
}

if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init);
else init();
})();
