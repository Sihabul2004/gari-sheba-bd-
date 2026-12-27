/* MECH Customer Marketplace Application */
(function(){"use strict";
const ZONES={
  bashundhara:{label:"Bashundhara R/A",lat:23.8191,lng:90.4368},
  mirpur:{label:"Mirpur",lat:23.8069,lng:90.3687},
  uttara:{label:"Uttara",lat:23.8759,lng:90.3795},
  banani:{label:"Banani",lat:23.7937,lng:90.4066},
  gulshan:{label:"Gulshan",lat:23.7925,lng:90.4078},
  mohammadpur:{label:"Mohammadpur",lat:23.7662,lng:90.3589},
  motijheel:{label:"Motijheel",lat:23.733,lng:90.4172},
  dhanmondi:{label:"Dhanmondi",lat:23.7465,lng:90.376}
};
const LOCAL_KEY="mech_active_booking_v3",BOOT_KEY="mech_home_boot_v1",FAV_KEY="mech_saved_workshops";
const $=id=>document.getElementById(id),on=(id,fn)=>{const e=$(id);if(e)e.onclick=fn;},qa=(s,fn)=>document.querySelectorAll(s).forEach(fn);
const bdt=n=>"৳"+Math.max(0,Math.round(Number(n)||0)).toLocaleString("en-IN");
const esc=v=>window.MECH_UI?.escHtml?window.MECH_UI.escHtml(v):String(v??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const icon=(n,s=16,c="")=>window.MECH_UI?.icon?window.MECH_UI.icon(n,s,c):"";
const tLabel=t=>window.MECH_I18N?.t?window.MECH_I18N.t(t):t;
const applyLang=()=>{if(window.MECH_I18N?.applyLanguage)window.MECH_I18N.applyLanguage(window.MECH_I18N.getLang(),false);};
const zLbl=z=>ZONES[String(z||"").toLowerCase()]?.label||z||"";
const mkBtn=(cls,lbl,id="",at="")=>`<button type="button" class="btn ${cls}"${id?` id="${id}"`:""}${at?" "+at:""}>${lbl}</button>`;
const mkFld=(id,lbl,inp,st="")=>`<div class="field"${st?` style="${st}"`:""}>${lbl?`<label for="${id}">${lbl}</label>`:""}${inp}</div>`;
const fxRow=(inner,st="")=>`<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;${st}">${inner}</div>`;
const fxBet=(inner,st="")=>`<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;${st}">${inner}</div>`;

function loadFavs(){
  try{
    const a=window.MECH_UI?.savedWorkshops?.get?.()||[],b=JSON.parse(localStorage.getItem(FAV_KEY)||"[]");
    return[...new Set([...(Array.isArray(a)?a:[]),...(Array.isArray(b)?b:[])].map(Number).filter(x=>x>0))];
  }catch{return[];}
}

const state={
  view:"home",me:null,catalog:null,ads:[],reviewsData:null,authConfig:null,
  notifications:[],unreadCount:0,trackedBooking:null,sharedSummary:null,
  favoriteShopIds:loadFavs(),availableAreas:[],homeWorkshops:[],
  heroSlide:0,heroAutoTimer:null,
  homeGarageFilter:"all",homeStageIdx:0,heroTicketMode:"home",
  heroFinderVehicle:"car",heroFinderZone:"all",heroFinderQuery:"",heroFinderProblemId:"",heroFinderUnknown:false,
  wizard:{
    step:1,service_mode:"home",vehicle_type:"car",vehicle_profile_id:null,using_another_vehicle:false,
    vehicle_model:"",matched_spec:null,selected_issues:[],problem_search:"",unknown_diagnosis:false,
    parts_supplied_by:"workshop",issue_notes:"",zone:"bashundhara",address_text:"",lat:null,lng:null,
    gps_label:"",radius_km:20,shop_query:"",shop_sort:"nearest",favorites_only:false,workshops:[],
    outside_radius_count:0,workshops_loading:false,selected_shop:null,scheduled_date:"",
    scheduled_slot:"Within 45–60 Mins",photo_data:"",customer_name:"",customer_phone:"",
    customer_email:"",disclaimer_accepted:false,submitting:false
  },
  specTimer:null,pollTimer:null,trackSearchInput:""
};

function toggleFavoriteShop(id){
  const n=Number(id);if(!n)return;
  if(window.MECH_UI?.savedWorkshops)window.MECH_UI.savedWorkshops.toggle(n);
  state.favoriteShopIds=state.favoriteShopIds.includes(n)?state.favoriteShopIds.filter(x=>x!==n):[...state.favoriteShopIds,n];
  try{localStorage.setItem(FAV_KEY,JSON.stringify(state.favoriteShopIds));}catch{}
  render();
}

let toastTimer=null;
function showToast(msg,isErr=false){
  const el=$("v3Toast");if(!el)return;
  el.textContent=tLabel(String(msg||""));
  el.style.background=isErr?"#B91C1C":"#181E24";
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>el.classList.remove("show"),4000);
}

function getCsrf(){
  if(state.me?.csrf_token)return state.me.csrf_token;
  const m=document.cookie.match(/(?:^|;\s*)gc_csrf=([^;]+)/);
  return m?decodeURIComponent(m[1]):"";
}

async function api(url,opts={}){
  const h=Object.assign({"Content-Type":"application/json"},opts.headers||{}),c=getCsrf();
  if(c&&opts.method&&opts.method!=="GET")h["X-CSRF-Token"]=c;
  const res=await fetch(url,Object.assign({},opts,{headers:h,credentials:"same-origin"}));
  const data=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(data.error||`Request failed (${res.status})`);
  return data;
}

function saveLocalBookingRef(b){
  if(!b?.booking_code)return;
  try{localStorage.setItem(LOCAL_KEY,JSON.stringify({booking_code:b.booking_code,tracking_secret:b.tracking_secret||"",saved_at:Date.now()}));}catch{}
}
function getLocalBookingRef(){
  try{const r=localStorage.getItem(LOCAL_KEY)||localStorage.getItem("mech_v3_active_booking");return r?JSON.parse(r):null;}catch{return null;}
}
function clearLocalBookingRef(){
  try{localStorage.removeItem(LOCAL_KEY);localStorage.removeItem("mech_v3_active_booking");}catch{}
}

function compressImageToWebpDataUrl(file,maxDim=1024,quality=0.78){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onerror=()=>reject(new Error("Could not read image file."));
    reader.onload=()=>{
      const img=new Image();
      img.onerror=()=>reject(new Error("Invalid image file."));
      img.onload=()=>{
        let w=img.width,h=img.height;
        if(w>maxDim||h>maxDim){if(w>=h){h=Math.round(h*maxDim/w);w=maxDim;}else{w=Math.round(w*maxDim/h);h=maxDim;}}
        const c=document.createElement("canvas");c.width=w;c.height=h;
        c.getContext("2d").drawImage(img,0,0,w,h);
        let out=c.toDataURL("image/webp",quality);
        if(!out.startsWith("data:image/webp"))out=c.toDataURL("image/jpeg",0.8);
        resolve(out);
      };
      img.src=reader.result;
    };
    reader.readAsDataURL(file);
  });
}

function openModal(title,html){
  $("v3ModalTitle").textContent=title;
  $("v3ModalBody").innerHTML=html;
  $("v3ModalBackdrop").style.display="flex";
  applyLang();
}
function closeModal(){$("v3ModalBackdrop").style.display="none";$("v3ModalBody").innerHTML="";}
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("v3ModalBackdrop")?.style.display!=="none")closeModal();});

function scrollTopNow(){
  try{window.scrollTo({top:0,left:0,behavior:"auto"});}catch{window.scrollTo(0,0);}
  if(document.documentElement)document.documentElement.scrollTop=0;
  if(document.body)document.body.scrollTop=0;
}

function setActiveNav(v){
  state.view=v;
  qa("[data-v3-view]",b=>b.classList.toggle("active",b.getAttribute("data-v3-view")===v));
}

function navigateToView(v,opts={}){
  if(v==="wizard"&&opts.resetWizard){state.wizard.step=1;state.wizard.selected_shop=null;}
  setActiveNav(v);render();scrollTopNow();
  if(!state.me?.authenticated&&!opts.silent){
    if(v==="vehicles")showToast("Please sign in first to access My Vehicles.");
    else if(v==="history")showToast("Please sign in first to view your Work History.");
    else if(v==="profile")showToast("Please sign in to access your MECH Account.");
  }
  if(v==="track"&&!state.trackedBooking)try{$("v3TrackCodeInput")?.focus({preventScroll:true});}catch{}
}

function renderHeaderAuth(){
  const btn=$("v3AuthActionBtn"),nb=$("v3NotifBtn"),ni=$("v3NotifIcon");
  if(ni)ni.innerHTML=icon("bell",15);
  if(!btn)return;
  if(state.me?.authenticated){
    const u=state.me.user||{},plan=(state.me.membership_status?.plan_id||u.membership_plan||"free").toUpperCase();
    btn.href="#account";btn.textContent=`${(u.name||state.me.username||"Account").split(" ")[0]} · ${plan}`;
    btn.setAttribute("data-i18n-skip","1");
    btn.onclick=e=>{e.preventDefault();navigateToView("profile",{silent:true});};
    if(nb)nb.style.display="inline-flex";
    const badge=$("v3NotifBadge");
    if(badge){badge.style.display=state.unreadCount>0?"inline-block":"none";badge.textContent=String(state.unreadCount);}
  }else{
    btn.href="/login?next=/";btn.removeAttribute("data-i18n-skip");
    btn.textContent=tLabel("Sign in / Gmail");btn.onclick=null;
    if(nb)nb.style.display="none";
  }
}

function renderRecoveryBanner(){
  const box=$("v3RecoveryBanner");if(!box)return;
  const active=state.me?.active_booking||state.trackedBooking,ref=getLocalBookingRef();
  const settled=active&&(["CANCELLED","CLOSED_WITHOUT_REPAIR","REFUNDED"].includes(active.status)||(active.status==="COMPLETED"&&active.payment_status==="PAID"));
  if(settled&&ref?.booking_code===active.booking_code)try{localStorage.removeItem(LOCAL_KEY);}catch{}
  if(active&&!settled&&state.view!=="track"){
    box.style.display="block";
    box.innerHTML=`<div class="v3-recovery-banner"><div><div style="font-size:14px;"><span>Active Booking:</span> <strong data-i18n-skip="1">${esc(active.booking_code)}</strong> <span data-i18n-skip="1">· ${esc(active.status)}</span></div><div style="font-size:12.5px;color:#CBD5E1;" data-i18n-skip="1">${esc(active.issue_category||"")} · Total ${bdt(active.approved_total)}</div></div>${mkBtn("btn-primary btn-sm","Track &amp; Manage Job","v3ResumeActiveBtn")}</div>`;
    on("v3ResumeActiveBtn",()=>{state.trackedBooking=active;setActiveNav("track");render();});
  }else if(!active&&ref?.booking_code&&state.view!=="track"){
    box.style.display="block";
    box.innerHTML=`<div class="v3-recovery-banner"><div><strong style="font-size:14px;" data-i18n-skip="1">Recent Guest Booking: ${esc(ref.booking_code)}</strong><div style="font-size:12.5px;color:#CBD5E1;">Saved on this browser for quick status check &amp; OTP recovery</div></div>${mkBtn("btn-primary btn-sm","Open Booking","v3ResumeSavedBtn")}</div>`;
    on("v3ResumeSavedBtn",()=>loadTrackBooking(ref.booking_code,ref.tracking_secret,true));
  }else box.style.display="none";
}

function getHeroFinderServices(){
  const q=(state.heroFinderQuery||"").trim().toLowerCase();
  return(state.catalog?.services||[]).filter(s=>s.vehicle===state.heroFinderVehicle&&(!q||String(s.title||"").toLowerCase().includes(q)||String(s.description||"").toLowerCase().includes(q))).slice(0,4);
}

function renderHeroFinderChips(){
  const items=getHeroFinderServices(),isSos=state.heroTicketMode==="roadside",pid=state.heroFinderProblemId,unk=!!state.heroFinderUnknown;
  return items.map(s=>`<button type="button" class="mech-finder-chip ${!unk&&String(pid)===String(s.id)?(isSos?"active-sos":"active"):""}" data-hero-prob="${esc(s.id)}"><span>${esc(s.title)}</span></button>`).join("")
    +`<button type="button" class="mech-finder-chip mech-finder-chip-unk ${unk?(isSos?"active-sos":"active"):""}" id="v3HeroUnknownBtn">${icon("help-circle",13)} <span>Not sure what's wrong</span></button>`
    +(items.length===0&&state.heroFinderQuery.trim()?`<div class="mech-finder-empty">No matching catalog issue — pick inspection or browse all</div>`:"");
}

function renderHeroFinderFooterStatus(){
  const p=(state.catalog?.services||[]).find(s=>String(s.id)===String(state.heroFinderProblemId));
  if(state.heroFinderUnknown)return`<div class="mech-ticket-price-lbl">Selected option</div><div class="mech-finder-summary">Workshop inspection first</div>`;
  if(p)return`<div class="mech-ticket-price-lbl">Selected issue</div><div class="mech-finder-summary">${esc(p.title)}</div>`;
  return`<div class="mech-ticket-price-lbl">Open workshop search</div><div class="mech-finder-summary">Open 8 AM – 11 PM daily</div>`;
}

function renderHeroTicket(mode){
  const meta={roadside:{idx:0,tag:"SOS rescue",cls:"sos",cta:"Find SOS garages",desc:"Instant roadside rescue with live GPS lock and open workshops within 20 km."},home:{idx:1,tag:"In-home visit",cls:"home",cta:"Find workshops",desc:"Verified mechanic visits your home or office parking with written upfront quotes."},in_workshop:{idx:2,tag:"Workshop bay",cls:"",cta:"Browse garages",desc:"Reserve a verified garage bay ahead of time with ৳0 inspection and OTP protection."}}[mode]||{idx:1,tag:"In-home visit",cls:"home",cta:"Find workshops",desc:"Verified mechanic visits your home or office parking with written upfront quotes."};
  const veh=state.heroFinderVehicle||"car",zone=state.heroFinderZone||"all",areas=state.availableAreas||[];
  return`<div class="mech-ticket" id="v3HeroTicket">
    <div class="mech-ticket-head-bar">
      <div class="mech-ticket-tabs has-pill" role="tablist" aria-label="Service category">
        <span class="mech-ticket-pill${mode==="roadside"?" is-sos":""}" style="transform:translateX(${meta.idx*100}%);" aria-hidden="true"></span>
        ${[["roadside","SOS"],["home","In-Home"],["in_workshop","In-Workshop"]].map(([m,l])=>`<button type="button" class="mech-ticket-tab ${mode===m?"active":""}" data-ticket-mode="${m}">${l}</button>`).join("")}
      </div>
      <div class="mech-ticket-head" style="margin:0;"><span class="mech-finder-title">Quick workshop finder</span><span class="mech-ticket-mode-tag ${meta.cls}">${meta.tag}</span></div>
    </div>
    <p class="mech-ticket-micro">${meta.desc}</p>
    <div class="mech-ticket-body">
      <div class="v3-finder-controls">
        <div class="mech-finder-veh" role="group" aria-label="Vehicle type">
          <button type="button" class="mech-veh-btn ${veh==="car"?"active":""}" data-hero-veh="car">${icon("car",14)} <span>Car</span></button>
          <button type="button" class="mech-veh-btn ${veh==="bike"?"active":""}" data-hero-veh="bike">${icon("bike",14)} <span>Motorcycle</span></button>
        </div>
        <select id="v3HeroZoneSel" class="mech-finder-select" aria-label="Service area"><option value="all" ${zone==="all"?"selected":""}>All areas</option>${areas.map(a=>`<option value="${esc(a)}" ${zone===a?"selected":""}>${esc(a)}</option>`).join("")}</select>
        <div class="mech-finder-search">${icon("search",15)}<input id="v3HeroProbSearch" type="search" placeholder="Search issue (brake, wiring, AC)" value="${esc(state.heroFinderQuery||"")}" autocomplete="off" /></div>
      </div>
      <div class="mech-finder-chips" id="v3HeroChipsSlot">${renderHeroFinderChips()}</div>
    </div>
    <div class="mech-ticket-perf"><div id="v3HeroFooterStatus">${renderHeroFinderFooterStatus()}</div>${mkBtn((mode==="roadside"?"btn-sos-solid":"btn-primary")+" btn-sm",meta.cta,"v3HeroFindBtn")}</div>
  </div>`;
}

function renderHomeLiveGarages(){
  const all=state.homeWorkshops||[],f=state.homeGarageFilter||"all";
  const list=all.filter(sh=>f==="sos"?sh.supports_sos:f==="home"?sh.supports_home:f==="bay"?sh.supports_in_workshop:f==="car"?sh.supports_car:f==="bike"?sh.supports_bike:true).slice(0,6);
  const pills=[{id:"all",l:"All garages"},{id:"sos",l:"SOS rescue",sos:1},{id:"home",l:"In-home visit"},{id:"bay",l:"Workshop bay"},{id:"car",l:"Car"},{id:"bike",l:"Motorcycle"}];
  return`<section class="v3-live-garages" id="v3HomeGaragesSection">
    <div class="v3-section-head"><h3 style="margin:0;font-size:17px;">Verified workshops</h3><span class="v3-tag mono">${all.length} registered</span></div>
    <div class="v3-filter-pills" role="tablist" aria-label="Filter verified workshops">${pills.map(p=>`<button type="button" class="v3-filter-pill ${f===p.id?(p.sos?"active-sos":"active"):""}" data-home-gfilter="${p.id}"><span>${p.l}</span></button>`).join("")}</div>
    ${!list.length?`<div class="v3-track-panel">${fxBet(`<div><strong style="font-size:14px;font-weight:500;">${!all.length?"Partner garages appear here as workshops complete verification":"No verified workshops match this filter"}</strong><p class="card-sub">${!all.length?"Own a car or motorcycle garage? List your workshop at zero cost to receive direct customer bookings.":"Switch filter above or browse all open garages in the booking flow."}</p></div>${!all.length?mkBtn("btn-secondary btn-sm","List your workshop","","data-open-partner-apply=\"1\""):mkBtn("btn-secondary btn-sm","Show all garages","","data-home-gfilter=\"all\"")}`)}</div>`:`
    <div class="v3-garage-grid">${list.map(sh=>{
      const cs=sh.cover_path?`background-image:url('${esc(sh.cover_path)}');`:"",isFav=state.favoriteShopIds.includes(Number(sh.id));
      return`<article class="v3-garage-card"><div><div class="v3-garage-banner" style="${cs}"><img src="${esc(sh.logo_path||"/logo.jpg")}" alt="${esc(sh.shop_name)}" class="v3-garage-avatar" width="44" height="44" loading="lazy" decoding="async" /><div style="display:flex;align-items:center;gap:6px;"><span class="v3-tag ${sh.is_open_now?"v3-tag-green":""}" style="background:#fff;color:#232B32;">${sh.is_open_now?"Open now":"Listed"}</span><button type="button" class="v3-garage-fav-btn ${isFav?"saved":""}" data-fav-shop="${sh.id}" aria-label="Save workshop">${icon("heart",14)}</button></div></div>
      <div class="v3-garage-body">${fxBet(`<h4 style="margin:0;font-size:15.5px;" data-i18n-skip="1">${esc(sh.shop_name)}</h4><span class="v3-tag mono">${sh.review_count>0?`${icon("star",12)} <span data-i18n-skip="1">${sh.avg_rating} (${sh.review_count})</span>`:`<span>New</span>`}</span>`,"align-items:flex-start;")}
      <div style="font-size:12.5px;color:var(--mech-steel);display:flex;align-items:center;gap:5px;">${icon("map-pin",13)} <span>${esc(sh.zone_label||sh.zone)}</span></div>
      <div class="v3-garage-modes">${sh.supports_sos?`<span class="v3-garage-mode-dot sos">SOS</span>`:""}${sh.supports_home?`<span class="v3-garage-mode-dot">In-Home</span>`:""}${sh.supports_in_workshop?`<span class="v3-garage-mode-dot">Bay</span>`:""}${sh.supports_car?`<span class="v3-garage-mode-dot">Car</span>`:""}${sh.supports_bike?`<span class="v3-garage-mode-dot">Motorcycle</span>`:""}</div></div></div>
      <div class="v3-garage-foot"><span class="mono" style="font-size:12.5px;color:var(--ink-secondary);">Bay check ${bdt(sh.est_inspection_price)}</span><div style="display:flex;gap:6px;">${mkBtn("btn-secondary btn-xs","Details","",`data-view-shop="${sh.id}"`)}${mkBtn("btn-primary btn-xs","Book","",`data-home-book-shop="${sh.id}"`)}</div></div></article>`;
    }).join("")}</div>`}
  </section>`;
}

function renderHomeProtectionExplorer(){
  const idx=Number(state.homeStageIdx||0);
  const stages=[
    {num:"01",name:"Pick your workshop",h:"You choose the garage — never a blind mechanic dispatch",d:"Compare verified car and motorcycle workshops by service mode, distance, genuine completed-job ratings, and inspection fees before sending a request.",a:`<div class="v3-spec-card" style="margin:0;"><div style="font-size:12px;color:var(--mech-steel);margin-bottom:4px;">Direct selection</div><div style="font-size:14px;font-weight:500;">SOS · In-Home · Workshop Bay</div><div class="card-sub">Switch to another garage in 1 tap if a shop is busy</div></div>`},
    {num:"02",name:"Inspection & photos",h:"Structured diagnosis & handover evidence before repair",d:"For unknown symptoms or bay drop-offs, the workshop logs odometer, fuel level, before-work photos, and root-cause findings into your booking timeline.",a:`<div class="v3-spec-card" style="margin:0;"><div style="font-size:12px;color:var(--mech-steel);margin-bottom:4px;">Recorded in work history</div><div style="font-size:14px;font-weight:500;">Before &amp; after photo archive</div><div class="card-sub">Protected media visible only to you and your chosen shop</div></div>`},
    {num:"03",name:"Written quote consent",h:"No extra parts or labour start without your approval",d:"Every revised estimate creates an immutable version showing previous vs proposed line items. Approve or decline right from your phone.",a:window.MECH_UI?.quoteDiffHtml?window.MECH_UI.quoteDiffHtml(400,1250,2,bdt):""},
    {num:"04",name:"4-digit OTP closure",h:"The job closes only when you hand over your 4-digit OTP",d:"Your secret completion code stays on your tracking screen. The workshop cannot mark the repair finished until you inspect the vehicle and share the code.",a:window.MECH_UI?.otpKeycapsHtml?window.MECH_UI.otpKeycapsHtml("4829","Sample completion keycaps"):""}
  ];
  const cur=stages[idx]||stages[0];
  return`<section class="v3-stage-explorer" id="v3StageExplorer">
    <div class="v3-section-head" style="margin:0 0 12px;"><h3 style="margin:0;font-size:17px;">How MECH protects every repair</h3><span class="v3-tag v3-tag-green">${icon("shield-check",13)} Approval-first billing</span></div>
    <div class="v3-stage-tabs v3-grid-2" role="tablist" aria-label="Repair protection stages">${stages.map((s,i)=>`<button type="button" class="v3-stage-tab ${i===idx?"active":""}" data-stage-tab="${i}"><span class="v3-stage-num">${s.num}</span><span class="v3-stage-name">${s.name}</span></button>`).join("")}</div>
    <div class="v3-stage-panel"><div><h4 style="margin:0 0 6px;font-size:16px;">${cur.h}</h4><p style="margin:0;font-size:13.5px;color:var(--ink-secondary);">${cur.d}</p></div><div>${cur.a}</div></div>
  </section>`;
}

function renderHome(){
  const u=state.me?.user||{},vc=(state.me?.vehicles||[]).length,ads=state.ads||[],rs=state.reviewsData||{},rl=rs.reviews||[];
  const shopCount=(state.homeWorkshops||[]).length;
  const revCount=Number(rs.total_reviews||rl.length||0);
  const avgR=revCount>0?Number(rs.average_rating||0).toFixed(1):"New";
  const bizPhone=String(state.authConfig?.whatsapp_business_phone||"01700-000000").trim();
  const telHref=`tel:${bizPhone.replace(/\s+/g,"")}`;
  const modes=[
    ["roadside","v3-mode-sos","v3-badge-sos","zap","Instant SOS","SOS Emergency Rescue","Stranded on the road? Share GPS, select an open nearby workshop within 20 km, and request urgent dispatch","Get roadside help","#B91C1C"],
    ["home","v3-mode-home","v3-badge-home","home","Doorstep visit","In-Home / Parking Service","Mechanic visits your home, apartment basement, or office parking at your chosen Dhaka slot","Choose home workshop","#B84218"],
    ["in_workshop","v3-mode-shop","v3-badge-shop","wrench","Free bay visit (৳0)","In-Workshop Bay Booking","Drive straight to your chosen Dhaka workshop bay with an itemized quote and reserved slot","Reserve workshop bay","#536B82"]
  ];
  const whyItems=[
    ["zap","Fast SOS Dispatch","Nearby open workshops respond inside a tracked window"],
    ["file-text","Written Quote Consent","No extra parts or labour start without your approval"],
    ["shield-check","Before & After Evidence","Protected inspection & completion photos in your history"],
    ["lock","4-Digit OTP Closure","Job completes only after you share your secret code"]
  ];
  return`<section class="v3-scene-hero v3-engine-hero">
    <div class="v3-hero-grid">
      <div class="v3-scene-copy">
        <div class="v3-hero-eyebrow"><span class="v3-live-ping" aria-hidden="true"><span class="v3-live-ping-ring"></span><span class="v3-live-ping-dot"></span></span> <span>Verified workshops live · 8 AM – 11 PM</span></div>
        <h1 class="v3-hero-title">Precision care for <span class="v3-hero-accent">your car &amp; bike.</span></h1>
        <p class="v3-hero-sub">${state.me?.authenticated?`<span data-i18n-skip="1">${esc(u.name||state.me.username)}</span> · ${vc} saved vehicle(s) ready for booking.`:`Compare verified garages directly for SOS rescue, doorstep visits, and bay repairs — with written quotes and 4-digit OTP protection. Zero login required to book.`}</p>
        <div class="v3-scene-actions">${mkBtn("btn-primary",`${icon("wrench",16)} Book a Service`,"",`data-start-mode="home"`)}${mkBtn("btn-hero-ghost",`${icon("zap",16)} SOS Help`,"",`data-start-mode="roadside"`)}${mkBtn("btn-hero-ghost",`${icon("message-square",15)} WhatsApp`,"v3HeroWaBtn")}</div>
        <div class="v3-hero-inline-stats">
          <span><strong class="mono">20 km</strong> live radius filter</span>
          <span><strong class="mono">৳0</strong> bay inspection</span>
          <span><strong class="mono">4-Digit</strong> OTP protection</span>
        </div>
      </div>
      <div class="v3-hero-grid-bg" aria-hidden="true"></div>
      <div class="v3-hero-ambient" aria-hidden="true"><span class="v3-orb v3-orb-copper"></span><span class="v3-orb v3-orb-steel"></span></div>
      <div class="v3-hero-stage-carousel" id="v3HeroCarousel" aria-label="Animated dispatch radar, engine and wheel showcase">
        <div class="v3-hero-slides" id="v3HeroSlides">
          <div class="v3-hero-slide${(state.heroSlide||0)===0?" is-active":""}" data-hero-slide="0" aria-hidden="${(state.heroSlide||0)===0?"false":"true"}">
            <div class="v3-radar-stage" role="img" aria-label="Live 20 km workshop dispatch radar">
              <div class="v3-radar-box">
                <div class="v3-radar-ring-outer"></div>
                <div class="v3-radar-ring-mid"></div>
                <div class="v3-radar-ring-inner"></div>
                <div class="v3-radar-sweep"></div>
                <div class="v3-radar-core">
                  <span class="v3-radar-live mono">Live</span>
                  <span class="v3-radar-km mono">20<small>km</small></span>
                </div>
                <span class="v3-radar-pin pin-sos" aria-hidden="true"></span>
                <span class="v3-radar-pin pin-bay" aria-hidden="true"></span>
                <div class="v3-radar-float float-top">
                  <span class="v3-rf-ico is-copper">${icon("zap",14)}</span>
                  <div><strong>SOS Rescue</strong><span class="mono">20 km radius</span></div>
                </div>
                <div class="v3-radar-float float-bot">
                  <span class="v3-rf-ico is-green">${icon("shield-check",14)}</span>
                  <div><strong>Verified Bays</strong><span class="mono">৳0 inspection</span></div>
                </div>
              </div>
              <div class="v3-stage-pill mono"><span>01 / 04</span> · Live 20 km dispatch radar</div>
            </div>
          </div>
          <div class="v3-hero-slide${(state.heroSlide||0)===1?" is-active":""}" data-hero-slide="1" aria-hidden="${(state.heroSlide||0)===1?"false":"true"}">
            <div class="v3-explode-wrap">
              <svg class="v3-explode-svg" viewBox="0 0 520 340" role="img" aria-label="Exploded V-engine diagram with parts separating sequentially">
                <defs>
                  <linearGradient id="mMetal" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#8FA4B8"/><stop offset="45%" stop-color="#4A5D6E"/><stop offset="100%" stop-color="#1E2730"/></linearGradient>
                  <linearGradient id="mDark" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#374756"/><stop offset="100%" stop-color="#161C22"/></linearGradient>
                  <linearGradient id="mCopper" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#F29B74"/><stop offset="50%" stop-color="#B84218"/><stop offset="100%" stop-color="#7A2609"/></linearGradient>
                </defs>
                <!-- Background HUD ring -->
                <circle cx="260" cy="182" r="126" fill="none" stroke="rgba(147,171,191,0.16)" stroke-width="1" stroke-dasharray="6 8"/>
                <circle cx="260" cy="182" r="96" fill="none" stroke="rgba(184,66,24,0.22)" stroke-width="1"/>
                <!-- Core Engine Block (anchor) -->
                <g class="ex-part ex-core">
                  <path d="M198 164 L236 142 L284 142 L322 164 L310 232 L210 232 Z" fill="url(#mDark)" stroke="#6D8498" stroke-width="1.4"/>
                  <rect x="220" y="230" width="80" height="22" rx="5" fill="#1A2229" stroke="#536B82" stroke-width="1.2"/>
                  <path d="M228 240 H292 M228 246 H292" stroke="rgba(232,111,62,0.45)" stroke-width="1.4" stroke-linecap="round"/>
                  <circle cx="260" cy="196" r="24" fill="#12171D" stroke="url(#mMetal)" stroke-width="3"/>
                  <circle cx="260" cy="196" r="9" fill="url(#mCopper)"/>
                </g>
                <!-- Left Cylinder Head / Valve Cover -->
                <g class="ex-part ex-head-l">
                  <path d="M138 118 L188 88 L224 148 L174 178 Z" fill="url(#mMetal)" stroke="#B7C7D6" stroke-width="1.2"/>
                  <path d="M150 118 L184 98 M158 132 L192 112 M166 146 L200 126" stroke="#1C242B" stroke-width="2.5" stroke-linecap="round"/>
                  <rect x="132" y="102" width="44" height="12" rx="4" transform="rotate(-31 154 108)" fill="url(#mCopper)"/>
                </g>
                <!-- Right Cylinder Head / Valve Cover -->
                <g class="ex-part ex-head-r">
                  <path d="M382 118 L332 88 L296 148 L346 178 Z" fill="url(#mMetal)" stroke="#B7C7D6" stroke-width="1.2"/>
                  <path d="M370 118 L336 98 M362 132 L328 112 M354 146 L320 126" stroke="#1C242B" stroke-width="2.5" stroke-linecap="round"/>
                  <rect x="344" y="102" width="44" height="12" rx="4" transform="rotate(31 366 108)" fill="url(#mCopper)"/>
                </g>
                <!-- Left Piston + Rod -->
                <g class="ex-part ex-piston-l">
                  <line x1="226" y1="128" x2="246" y2="178" stroke="#9FB8CE" stroke-width="5" stroke-linecap="round"/>
                  <rect x="200" y="96" width="38" height="28" rx="4" transform="rotate(-24 219 110)" fill="url(#mMetal)" stroke="#DCE6EF" stroke-width="1.1"/>
                  <line x1="205" y1="106" x2="233" y2="94" stroke="#B84218" stroke-width="2"/>
                </g>
                <!-- Right Piston + Rod -->
                <g class="ex-part ex-piston-r">
                  <line x1="294" y1="128" x2="274" y2="178" stroke="#9FB8CE" stroke-width="5" stroke-linecap="round"/>
                  <rect x="282" y="96" width="38" height="28" rx="4" transform="rotate(24 301 110)" fill="url(#mMetal)" stroke="#DCE6EF" stroke-width="1.1"/>
                  <line x1="287" y1="94" x2="315" y2="106" stroke="#B84218" stroke-width="2"/>
                </g>
                <!-- Top Intake Manifold -->
                <g class="ex-part ex-intake">
                  <rect x="218" y="66" width="84" height="24" rx="8" fill="url(#mMetal)" stroke="#D4E0EB" stroke-width="1.2"/>
                  <rect x="230" y="72" width="12" height="12" rx="3" fill="#182028"/>
                  <rect x="254" y="72" width="12" height="12" rx="3" fill="#182028"/>
                  <rect x="278" y="72" width="12" height="12" rx="3" fill="#182028"/>
                  <rect x="242" y="54" width="36" height="10" rx="4" fill="url(#mCopper)"/>
                </g>
                <!-- Front Pulley / Flywheel -->
                <g class="ex-part ex-pulley">
                  <circle cx="152" cy="212" r="28" fill="#1B242D" stroke="url(#mMetal)" stroke-width="5"/>
                  <circle cx="152" cy="212" r="14" fill="none" stroke="url(#mCopper)" stroke-width="2.5" stroke-dasharray="8 6"/>
                  <circle cx="152" cy="212" r="5" fill="#DCE6EF"/>
                </g>
                <!-- Exhaust / Turbo Snail -->
                <g class="ex-part ex-turbo">
                  <circle cx="368" cy="204" r="26" fill="url(#mMetal)" stroke="#C5D4E2" stroke-width="1.4"/>
                  <circle cx="368" cy="204" r="12" fill="#141A20" stroke="url(#mCopper)" stroke-width="2.4"/>
                  <rect x="356" y="168" width="24" height="16" rx="4" fill="url(#mCopper)"/>
                </g>
                <!-- Guide Lines -->
                <g class="ex-guides" stroke="rgba(232,111,62,0.55)" stroke-width="1" stroke-dasharray="3 4">
                  <line x1="260" y1="90" x2="260" y2="142"/>
                  <line x1="176" y1="208" x2="210" y2="202"/>
                  <line x1="342" y1="204" x2="310" y2="204"/>
                </g>
                <!-- Horizontal Laser Scan Line -->
                <line class="ex-scan-line" x1="90" y1="60" x2="430" y2="60" stroke="#F27A52" stroke-width="2" stroke-linecap="round"/>
              </svg>
              <div class="v3-stage-pill mono"><span>02 / 04</span> · Exploded engine diagnostics</div>
            </div>
          </div>
          <div class="v3-hero-slide${(state.heroSlide||0)===2?" is-active":""}" data-hero-slide="2" aria-hidden="${(state.heroSlide||0)===2?"false":"true"}">
            <div class="v3-wheel-wrap">
              <svg class="v3-wheel-svg" viewBox="0 0 420 340" role="img" aria-label="Rotating alloy wheel inside diagnostic HUD rings">
                <defs>
                  <linearGradient id="wTire" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#2D3741"/><stop offset="100%" stop-color="#0F1419"/></linearGradient>
                  <linearGradient id="wRim" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#CFDCE7"/><stop offset="50%" stop-color="#6B7F92"/><stop offset="100%" stop-color="#26323D"/></linearGradient>
                </defs>
                <!-- Outer HUD Rings -->
                <g class="wh-hud-outer">
                  <circle cx="210" cy="170" r="142" fill="none" stroke="rgba(147,171,191,0.28)" stroke-width="1.5" stroke-dasharray="10 10"/>
                  <circle cx="210" cy="170" r="132" fill="none" stroke="rgba(184,66,24,0.55)" stroke-width="2" stroke-dasharray="60 150"/>
                </g>
                <g class="wh-hud-inner">
                  <circle cx="210" cy="170" r="120" fill="none" stroke="rgba(83,107,130,0.45)" stroke-width="3" stroke-dasharray="3 9"/>
                </g>
                <!-- Brake Caliper (stationary) -->
                <path d="M256 120 A74 74 0 0 1 284 166 L264 172 A52 52 0 0 0 244 136 Z" fill="#B84218" stroke="#F29B74" stroke-width="1.2"/>
                <!-- Spinning Wheel Assembly -->
                <g class="wh-spin">
                  <circle cx="210" cy="170" r="102" fill="url(#wTire)" stroke="#3D4B58" stroke-width="3"/>
                  <circle cx="210" cy="170" r="76" fill="#171E25" stroke="url(#wRim)" stroke-width="6"/>
                  <circle cx="210" cy="170" r="56" fill="none" stroke="rgba(207,220,231,0.28)" stroke-width="2" stroke-dasharray="4 6"/>
                  <!-- 10 Alloy Spokes -->
                  <g stroke="url(#wRim)" stroke-width="6.5" stroke-linecap="round">
                    <line x1="210" y1="170" x2="210" y2="98"/><line x1="210" y1="170" x2="252" y2="112"/>
                    <line x1="210" y1="170" x2="278" y2="148"/><line x1="210" y1="170" x2="278" y2="192"/>
                    <line x1="210" y1="170" x2="252" y2="228"/><line x1="210" y1="170" x2="210" y2="242"/>
                    <line x1="210" y1="170" x2="168" y2="228"/><line x1="210" y1="170" x2="142" y2="192"/>
                    <line x1="210" y1="170" x2="142" y2="148"/><line x1="210" y1="170" x2="168" y2="112"/>
                  </g>
                  <circle cx="210" cy="170" r="19" fill="#1E2730" stroke="#B84218" stroke-width="3"/>
                  <circle cx="210" cy="170" r="7" fill="#F29B74"/>
                </g>
                <!-- Horizontal beam -->
                <line class="wh-beam" x1="36" y1="170" x2="384" y2="170" stroke="rgba(242,122,82,0.45)" stroke-width="1.5"/>
              </svg>
              <div class="v3-stage-pill mono"><span>03 / 04</span> · Wheel, brake &amp; suspension HUD</div>
            </div>
          </div>
          <div class="v3-hero-slide${(state.heroSlide||0)===3?" is-active":""}" data-hero-slide="3" aria-hidden="${(state.heroSlide||0)===3?"false":"true"}">
            <div class="v3-hero-engine-wrap" id="v3EngineStage">
              <div class="v3-engine-orbit v3-orbit-outer"></div>
              <div class="v3-engine-orbit v3-orbit-inner"></div>
              <div class="v3-engine-3d" id="v3Engine3D">
                <img src="/hero-engine.webp" alt="Precision automotive engine cutaway rendered in MECH charcoal, steel blue, and burnt copper" class="v3-hero-engine-img" width="1080" height="608" fetchpriority="high" />
                <div class="v3-engine-sheen"></div>
              </div>
              <div class="v3-engine-shadow"></div>
              <div class="v3-stage-pill mono"><span>04 / 04</span> · 3D CNC engine cutaway</div>
            </div>
          </div>
        </div>
        <div class="v3-hero-ctrl-row">
          <button type="button" class="v3-hero-arrow" id="v3HeroPrev" aria-label="Previous showcase slide">${icon("chevron-left",16)}</button>
          <div class="v3-hero-dots" role="tablist" aria-label="Hero showcase slides">
            ${[0,1,2,3].map(i=>`<button type="button" class="v3-hero-dot${(state.heroSlide||0)===i?" is-active":""}" data-hero-dot="${i}" role="tab" aria-selected="${(state.heroSlide||0)===i?"true":"false"}" aria-label="Slide ${i+1}"></button>`).join("")}
          </div>
          <button type="button" class="v3-hero-arrow" id="v3HeroNext" aria-label="Next showcase slide">${icon("chevron-right",16)}</button>
        </div>
      </div>
    </div>
    <div class="v3-hotline-bar">
      <a href="${esc(telHref)}" class="v3-hotline-item" data-i18n-skip="1">${icon("phone",14)} <span>Hotline: ${esc(bizPhone)}</span></a>
      <span class="v3-hotline-sep" aria-hidden="true"></span>
      <span class="v3-hotline-item">${icon("clock",14)} <span>Open Daily: 8:00 AM – 11:00 PM</span></span>
      <span class="v3-hotline-sep" aria-hidden="true"></span>
      <span class="v3-hotline-item">${icon("check",14)} <span>Free Bay Inspection (৳0)</span></span>
    </div>
  </section>
  <div class="v3-finder-dock mech-ticket-wrap is-docked" id="v3HeroTicketSlot" style="margin-bottom:24px;">${renderHeroTicket(state.heroTicketMode||"home")}</div>
  <section class="v3-metrics-strip mech-reveal" aria-label="Platform highlights">
    <div class="v3-metric-cell mech-reveal" style="--rev-d:0ms"><div class="v3-metric-num mono">${shopCount>0?shopCount:"—"}</div><div class="v3-metric-lbl">Verified workshops</div></div>
    <div class="v3-metric-cell mech-reveal" style="--rev-d:80ms"><div class="v3-metric-num mono">3</div><div class="v3-metric-lbl">Service modes</div></div>
    <div class="v3-metric-cell mech-reveal" style="--rev-d:160ms"><div class="v3-metric-num mono">${revCount>0?`${avgR}`:"New"}</div><div class="v3-metric-lbl">${revCount>0?`${window.MECH_UI?.starsHtml?window.MECH_UI.starsHtml(avgR,13):""} <span>${revCount} review(s)</span>`:"Real ratings only"}</div></div>
    <div class="v3-metric-cell mech-reveal" style="--rev-d:240ms"><div class="v3-metric-num mono">8–11 PM</div><div class="v3-metric-lbl">Daily operating hours</div></div>
  </section>
  <section class="v3-mode-grid">${modes.map(([m,mc,bc,ic,bd,ti,de,cta,cl],idx)=>`<button type="button" class="v3-mode-card ${mc} mech-reveal" style="--rev-d:${idx*90}ms" data-start-mode="${m}"><div><span class="v3-mode-badge ${bc}">${icon(ic,14)}<span>${bd}</span></span><h2 class="v3-mode-title">${ti}</h2><p class="v3-mode-desc">${de}</p></div><div class="v3-mode-cta" style="color:${cl};"><span>${cta}</span>${icon("chevron-right",16)}</div></button>`).join("")}</section>
  ${renderHomeLiveGarages()}
  <section class="v3-about-split mech-reveal">
    <div class="v3-about-copy">
      <div class="v3-about-eyebrow">Why MECH</div>
      <h2 class="v3-about-title">Built for transparent car &amp; motorcycle care</h2>
      <p class="v3-about-desc">Unlike blind mechanic dispatch, MECH puts you in control. Pick a verified workshop directly, approve every revised repair cost in writing, and close the job only with your secret 4-digit OTP.</p>
      <div class="v3-about-grid">${whyItems.map(([ic,ti,de],idx)=>`<div class="v3-about-card mech-reveal" style="--rev-d:${idx*80}ms"><span class="v3-about-ico">${icon(ic,16)}</span><div><strong>${ti}</strong><p>${de}</p></div></div>`).join("")}</div>
    </div>
    <div class="v3-about-media mech-reveal" style="--rev-d:120ms">
      <img src="/hero-bay.webp" alt="Modern automotive repair bay with lift and diagnostic station" width="1200" height="675" loading="lazy" decoding="async" />
      <div class="v3-about-badge"><span class="mono" style="font-size:16px;font-weight:600;">৳0</span><span>Bay visit fee at partner workshops</span></div>
    </div>
  </section>
  ${renderHomeProtectionExplorer()}
  <section class="v3-grid-2 mech-reveal">
    <div class="v3-track-panel mech-reveal" style="--rev-d:0ms">
      ${fxBet(`<h3 style="margin:0;font-size:16px;">Track live order</h3><span class="v3-tag">${icon("lock",12)} 4-digit OTP protected</span>`,"margin-bottom:12px;")}
      ${fxRow(`<input id="v3HomeTrackCode" type="text" placeholder="Booking code (e.g. MECH-1001)" value="${esc(state.trackSearchInput)}" style="flex:1;min-width:180px;" />${mkBtn("btn-primary btn-sm","Track","v3HomeTrackBtn")}`)}
      ${fxBet(`<span style="font-size:13px;color:var(--ink-secondary);">Book over WhatsApp with synced history</span>${mkBtn("btn-secondary btn-xs","Book via WhatsApp","v3OpenWaBookBtn")}`,"margin-top:12px;padding-top:12px;border-top:1px solid var(--border);")}
    </div>
    <div class="v3-track-panel mech-reveal" style="--rev-d:90ms">
      ${fxBet(`<h3 style="margin:0;font-size:16px;">Own a Dhaka garage</h3><span class="v3-tag v3-tag-green">Zero listing fee</span>`,"margin-bottom:8px;")}
      <p class="card-sub" style="margin:0 0 12px;">Receive direct car and motorcycle service bookings from verified customers in your area.</p>
      ${mkBtn("btn-secondary btn-sm","Apply as partner workshop","v3HomePartnerBtn")}
    </div>
  </section>
  ${ads.length?`<section class="mech-reveal"><div class="v3-section-head"><h3 style="margin:0;font-size:17px;">Featured offers &amp; partner updates</h3><span class="v3-tag">Verified announcements</span></div><div class="v3-ad-grid">${ads.map((ad,idx)=>{const tx=`${ad.title||""} ${ad.cta_text||""}`.toLowerCase(),vh=/bike|motorcycle/.test(tx)?"bike":tx.includes("car")?"car":"";return`<article class="v3-ad-card mech-reveal" style="--rev-d:${idx*80}ms"><div>${ad.badge||ad.badge_text?`<span class="v3-tag v3-tag-amber" style="margin-bottom:8px;">${esc(ad.badge||ad.badge_text)}</span>`:""}<strong style="display:block;font-size:15px;font-weight:500;margin-bottom:4px;">${esc(ad.title)}</strong><p class="card-sub">${esc(ad.subtitle||ad.description||"")}</p></div>${mkBtn("btn-secondary btn-xs",esc(ad.cta_text||"Book Service"),"",`style="width:fit-content;" data-start-mode="home" data-start-veh="${vh}"`)}</article>`;}).join("")}</div></section>`:""}
  ${rl.length?`<section class="mech-reveal"><div class="v3-section-head"><h3 style="margin:0;font-size:17px;">Verified customer reviews (${rs.total_reviews||rl.length})</h3><span class="v3-tag v3-tag-green mono" style="display:inline-flex;align-items:center;gap:6px;">${window.MECH_UI?.starsHtml?window.MECH_UI.starsHtml(rs.average_rating||0,12):""} ${rs.average_rating||0} avg</span></div><div class="v3-grid-2">${rl.slice(0,4).map((rv,idx)=>`<div class="v3-spec-card v3-review-card mech-reveal" style="margin:0;--rev-d:${idx*80}ms" data-i18n-skip="1">${fxBet(`<strong>${esc(rv.customer_name||"Customer")}</strong><span class="v3-review-stars">${window.MECH_UI?.starsHtml?window.MECH_UI.starsHtml(rv.rating_score,14):`${rv.rating_score} / 5`}</span>`)}<div class="card-sub" style="margin:4px 0 8px;">${esc(rv.shop_name||"Partner Workshop")} · ${esc(rv.issue_category||"")}</div><div style="font-size:13.5px;">${esc(rv.rating_comment||"Verified completed repair")}</div></div>`).join("")}</div></section>`:""}`;
}

function getWizardServices(){
  const w=state.wizard,q=(w.problem_search||"").trim().toLowerCase();
  return(state.catalog?.services||[]).filter(s=>s.vehicle===w.vehicle_type&&(!q||String(s.title||"").toLowerCase().includes(q)||String(s.description||"").toLowerCase().includes(q)));
}
function renderWizardStep1Chips(){
  const w=state.wizard,svcs=getWizardServices();
  if(!svcs.length)return`<div style="font-size:13px;color:var(--mech-steel);">No catalog issues match that filter — clear search or select unknown diagnosis above.</div>`;
  return svcs.map(s=>`<button type="button" class="v3-chip ${w.selected_issues.includes(s.id)?"selected":""}" data-toggle-issue="${esc(s.id)}"><span>${esc(s.title)}</span><span class="v3-chip-price" data-i18n-skip="1">${bdt(s.price)}</span></button>`).join("");
}
function getWizardFilteredShops(){
  const w=state.wizard,sq=(w.shop_query||"").trim().toLowerCase();
  let list=[...w.workshops];
  if(sq)list=list.filter(sh=>String(sh.shop_name||"").toLowerCase().includes(sq)||String(sh.address||"").toLowerCase().includes(sq)||String(sh.zone_label||"").toLowerCase().includes(sq));
  if(w.favorites_only)list=list.filter(sh=>state.favoriteShopIds.includes(Number(sh.id)));
  return list;
}

function renderWizardStep3ShopList(){
  const w=state.wizard,shops=getWizardFilteredShops();
  if(w.workshops_loading)return`<div class="v3-skel-grid"><div class="v3-skel v3-skel-card"></div><div class="v3-skel v3-skel-card"></div></div>`;
  if(!shops.length)return`<div class="v3-track-panel" style="text-align:center;padding:28px 18px;"><h3 style="margin:0 0 6px;">No open workshops found matching your filters</h3><p class="card-sub" style="margin:0 0 14px;">${w.outside_radius_count>0?`${w.outside_radius_count} matching workshop(s) exist outside your ${w.radius_km} km radius in other Dhaka corridors.`:`Workshops matching this exact filter may currently be busy or offline.`}</p>${fxRow((w.favorites_only?mkBtn("btn-secondary btn-sm","Show All Workshops","v3ClearFavFilterBtn"):"")+(w.radius_km>0?mkBtn("btn-primary btn-sm","Expand to All Dhaka Workshops","v3ExpandEmptyBtn"):""),"justify-content:center;")}</div>`;
  return`<div class="v3-shop-grid">${shops.map(sh=>{
    const cs=sh.cover_path?`background-image:url('${esc(sh.cover_path)}');`:"",dl=sh.approx_distance_km!=null?`${sh.approx_distance_km} km away`:esc(sh.zone_label);
    const pl=sh.matched_problem_price!=null?`Custom issue price: ${bdt(sh.matched_problem_price)}`:(w.service_mode==="in_workshop"?`Inspection from ${bdt(sh.est_inspection_price)}`:`Visit fee est. ${bdt(sh.est_mode_price)}`);
    const isFav=state.favoriteShopIds.includes(Number(sh.id));
    return`<article class="v3-shop-card"><div class="v3-shop-cover" style="${cs}"><img src="${esc(sh.logo_path||"/logo.jpg")}" alt="${esc(sh.shop_name)}" class="v3-shop-logo" width="44" height="44" loading="lazy" decoding="async" />${mkBtn("btn-xs btn-secondary",`${icon("heart",13)} <span>${isFav?"Saved":"Save"}</span>`,"",`data-fav-shop="${sh.id}" style="position:absolute;top:10px;left:10px;" aria-label="Save workshop"`)}<span class="v3-tag v3-tag-green" style="position:absolute;top:10px;right:10px;">${sh.verification_status==="VERIFIED"?"Verified Partner":"Listed Garage"}</span></div>
    <div class="v3-shop-body">${fxBet(`<h3 style="margin:0;font-size:16px;" data-i18n-skip="1">${esc(sh.shop_name)}</h3><span class="v3-tag mono" data-i18n-skip="1">${sh.review_count>0?`${icon("star",12)} ${sh.avg_rating} (${sh.review_count})`:"New workshop"}</span>`,"align-items:flex-start;")}
    <div style="font-size:12.5px;color:var(--mech-steel);" data-i18n-skip="1">${icon("map-pin",13)} ${dl} · ${esc(sh.zone_label)} · ETA ~${sh.avg_eta_mins} mins</div>
    <div class="mono" style="font-size:13px;font-weight:600;color:var(--mech-copper);">${pl}</div>
    <div class="v3-spec-badges" data-i18n-skip="1">${(sh.capabilities||[]).slice(0,4).map(c=>`<span class="v3-tag">${esc(c.replace(/_/g," "))}</span>`).join("")}</div></div>
    <div class="v3-shop-foot">${mkBtn("btn-secondary btn-sm","Details &amp; Reviews","",`style="flex:1;" data-view-shop="${sh.id}"`)}${mkBtn("btn-primary btn-sm","Choose Workshop","",`style="flex:1;" data-choose-shop="${sh.id}"`)}</div></article>`;
  }).join("")}</div>`;
}

function renderWizard(){
  const w=state.wizard,mt={roadside:"SOS Emergency Rescue",home:"In-Home Parking Service",in_workshop:"In-Workshop Bay Service"};
  const steps=[[1,"1. Vehicle & Issue"],[2,"2. GPS Location"],[3,"3. Open Workshops"],[4,"4. Confirm Order"]],vehs=state.me?.vehicles||[];
  let body="";
  if(w.step===1){
    const vf=Number(((state.catalog?.visit_fees||{})[w.service_mode]||{})[w.vehicle_type]||0);
    const diag=w.unknown_diagnosis?Number(state.catalog?.diagnosis_config?.[w.vehicle_type]?.[w.service_mode]?.diagnosis_fee||0):0;
    const lab=(state.catalog?.services||[]).filter(s=>w.selected_issues.includes(s.id)).reduce((a,s)=>a+Number(s.price||0),0);
    body=`${!state.me?.authenticated?`<div class="v3-spec-card" style="margin-bottom:16px;background:#FDF3EE;border-color:#B8421842;">${fxBet(`<div style="min-width:220px;flex:1;"><strong style="font-size:14px;">Have an account? Sign in to use saved vehicles &amp; save history</strong><div class="card-sub">Or continue booking directly below — no account needed for SOS rescue or quick guest booking.</div></div><a href="/login?next=%2F%3Fview%3Dwizard" class="btn btn-primary btn-xs">Sign in / Gmail</a>`)}</div>`:""}
    ${vehs.length?`<div style="margin-bottom:16px;">${fxBet(`<strong>Select from My Vehicles</strong>${mkBtn(`btn-secondary btn-xs ${w.using_another_vehicle?"active":""}`,w.using_another_vehicle?"Using Other Vehicle (Active)":"+ Book for Another Vehicle","v3UseAnotherVehBtn")}`,"margin-bottom:8px;")}<div class="v3-grid-2">${vehs.map(v=>{const sel=!w.using_another_vehicle&&Number(w.vehicle_profile_id)===Number(v.id);return`<button type="button" class="v3-veh-card ${sel?"selected":""}" data-pick-veh="${v.id}">${v.photo_path?`<img src="${esc(v.photo_path)}" alt="${esc(v.brand_model)}" class="v3-veh-thumb" width="64" height="52" loading="lazy" decoding="async" />`:`<div class="v3-veh-thumb">${icon(v.vehicle_type==="car"?"car":"bike",24)}</div>`}<div style="min-width:0;flex:1;"><div style="font-weight:600;font-size:14px;" data-i18n-skip="1">${esc(v.brand_model)}</div><div style="font-size:12px;color:var(--mech-steel);" data-i18n-skip="1">${v.vehicle_type.toUpperCase()} ${v.plate_number?"· "+esc(v.plate_number):""} ${v.year?"· "+esc(v.year):""}</div>${v.engine_cc||v.fuel_type?`<div style="font-size:11.5px;color:var(--mech-copper);" data-i18n-skip="1">${esc(v.engine_cc||"")} ${esc(v.fuel_type||"")} ${esc(v.transmission||"")}</div>`:""}</div></button>`;}).join("")}</div></div>`:""}
    <div class="form-grid-2" style="margin-bottom:14px;">
      <div class="field"><label>Vehicle Type (Filters Matching Workshops)</label><div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">${mkBtn((w.vehicle_type==="car"?"btn-primary":"btn-secondary")+" btn-sm",`${icon("car",15)} Car / SUV`,"",`data-set-vtype="car"`)}${mkBtn((w.vehicle_type==="bike"?"btn-primary":"btn-secondary")+" btn-sm",`${icon("bike",15)} Motorcycle`,"",`data-set-vtype="bike"`)}</div></div>
      ${mkFld("v3WizModel","Vehicle Model (e.g. Tata Nexon XZ, Toyota Premio, FZ-S)",`<input id="v3WizModel" type="text" placeholder="Type brand/model to auto-load specs..." value="${esc(w.vehicle_model)}" autocomplete="off" /><div id="v3WizSpecDropdown" class="v3-spec-dropdown" style="display:none;"></div>`,"position:relative;")}
    </div>
    ${w.matched_spec?`<div class="v3-spec-card" style="margin-bottom:14px;"><strong style="font-size:13px;" data-i18n-skip="1">Auto-Loaded Specs: ${esc(w.matched_spec.display_name||w.matched_spec.model)}</strong><div class="v3-spec-badges" data-i18n-skip="1"><span class="v3-tag">${esc(w.matched_spec.engine_cc)}</span><span class="v3-tag">${esc(w.matched_spec.fuel_type)}</span><span class="v3-tag">${esc(w.matched_spec.transmission)}</span>${(w.matched_spec.features||[]).slice(0,4).map(f=>`<span class="v3-tag v3-tag-green">${esc(f)}</span>`).join("")}</div></div>`:""}
    <div style="margin-bottom:14px;">${fxBet(`<label style="font-weight:600;font-size:13.5px;">Select Problem(s) — Optional &amp; Multi-Select (Zero Preselected)</label>${mkBtn(`btn-xs ${w.unknown_diagnosis?"btn-primary":"btn-secondary"}`,w.unknown_diagnosis?"Selected: I don't know what's wrong":"I don't know what's wrong","v3ToggleUnknownBtn")}`,"margin-bottom:8px;")}
    ${w.unknown_diagnosis?`<div class="v3-spec-card"><strong>Preliminary Diagnosis &amp; Inspection</strong><p class="card-sub">Mechanic will inspect your vehicle, report root cause &amp; photos, and get your approval before repair billing starts.</p></div>`:`<div style="margin-bottom:10px;"><input id="v3ProblemSearch" type="search" placeholder="Search problems (e.g. wiring, brake, battery, AC, flat tyre)..." value="${esc(w.problem_search)}" /></div><div class="v3-chip-grid" id="v3WizChipsWrap">${renderWizardStep1Chips()}</div>`}</div>
    <div class="form-grid-2" style="margin-bottom:16px;"><label style="display:flex;align-items:center;gap:8px;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:10px;cursor:pointer;"><input type="checkbox" id="v3PartsSuppliedChk" ${w.parts_supplied_by==="customer"?"checked":""} /><span style="font-size:13px;font-weight:500;">I already have my own spare parts (Labour-only work)</span></label><div class="field" style="margin:0;"><input id="v3WizNotes" type="text" placeholder="Describe sound, leak, or symptom (optional)..." value="${esc(w.issue_notes)}" /></div></div>
    <div class="v3-wiz-summary-bar"><div><div style="font-size:11.5px;color:#9CA3AF;">${w.unknown_diagnosis?"Preliminary inspection selected":`${w.selected_issues.length} issue(s) selected`}</div><div class="mono" style="font-size:14px;font-weight:500;">Approx. estimate: ${bdt(vf+diag+lab)}</div></div>${fxRow(mkBtn("btn-secondary btn-sm","Cancel","v3WizCancelBtn")+mkBtn("btn-primary btn-sm",`Next: Location ${icon("chevron-right",15)}`,"v3Step1NextBtn"))}</div>`;
  }else if(w.step===2){
    const sa=state.me?.user?.saved_addresses||[];
    body=`<div class="v3-track-panel" style="background:var(--bg);">${fxBet(`<div><strong>Share Live GPS for Accurate 20 km Workshop Radius</strong><div class="card-sub">Works via browser GPS — zero paid Google Maps key needed.</div></div>${mkBtn("btn-primary btn-sm",`${icon("compass",15)} Turn On GPS / Detect Location`,"v3DetectGpsBtn")}`,"margin-bottom:12px;")}${w.gps_label?`<div class="v3-tag v3-tag-green" data-i18n-skip="1">${esc(w.gps_label)}</div>`:""}${sa.length?fxRow(`<span style="font-size:12px;color:var(--mech-steel);">Saved Addresses:</span>`+sa.map((a,i)=>mkBtn("btn-secondary btn-xs",`${esc(a.label||"Saved")}: ${esc(zLbl(a.zone))}`,"",`data-use-saved-addr="${i}" data-i18n-skip="1"`)),"margin-top:10px;"):""}</div>
    <div class="form-grid-2" style="margin-bottom:16px;">${mkFld("v3WizZone","Service Area / City",`<input id="v3WizZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara (or leave blank for All)" value="${esc(w.zone&&w.zone!=="all"?zLbl(w.zone):"")}" />`)}${mkFld("v3WizAddr","Exact Road / House / Pinpoint Landmark",`<input id="v3WizAddr" type="text" placeholder="e.g. House 14, Road 6, Mirpur 10" value="${esc(w.address_text)}" required />`)}</div>
    ${fxBet(mkBtn("btn-secondary","Back","v3Step2BackBtn")+mkBtn("btn-primary",`Find Open Workshops (${w.radius_km||"All"} km) ${icon("chevron-right",15)}`,"v3Step2NextBtn"))}`;
  }else if(w.step===3){
    body=`${fxBet(`<div><strong>${w.radius_km>0?`Open Workshops Within ${w.radius_km} km`:"All Open Dhaka Workshops"}</strong><div class="card-sub">Filtered strictly for: <strong>${w.vehicle_type.toUpperCase()}</strong> · <strong>${esc(mt[w.service_mode])}</strong></div></div>${w.radius_km>0?mkBtn("btn-secondary btn-xs","Expand to All Dhaka","v3ExpandDhakaBtn"):mkBtn("btn-secondary btn-xs","Strict 20 km Only","v3Limit20KmBtn")}`,"margin-bottom:10px;")}
    <div class="v3-filter-bar"><input id="v3ShopQueryInput" type="search" placeholder="Search workshop name or street..." value="${esc(w.shop_query)}" style="flex:1;min-width:170px;" /><select id="v3ShopSortSelect" style="min-width:155px;"><option value="nearest" ${w.shop_sort==="nearest"?"selected":""}>Sort: Nearest</option><option value="recommended" ${w.shop_sort==="recommended"?"selected":""}>Sort: Recommended</option><option value="highest_rated" ${w.shop_sort==="highest_rated"?"selected":""}>Sort: Highest Rated</option><option value="most_reviewed" ${w.shop_sort==="most_reviewed"?"selected":""}>Sort: Most Reviewed</option><option value="lowest_price" ${w.shop_sort==="lowest_price"?"selected":""}>Sort: Lowest Est. Price</option></select>${mkBtn(`btn-xs ${w.favorites_only?"btn-primary":"btn-secondary"}`,`${icon("heart",13)} Saved (${state.favoriteShopIds.length})`,"v3FavOnlyBtn")}</div>
    <div id="v3WizShopsWrap">${renderWizardStep3ShopList()}</div>
    <div style="margin-top:16px;">${mkBtn("btn-secondary","Back to Location","v3Step3BackBtn")}</div>`;
  }else{
    const sh=w.selected_shop||{},bv=Number(((state.catalog?.visit_fees||{})[w.service_mode]||{})[w.vehicle_type]||0);
    const lab=(state.catalog?.services||[]).filter(s=>w.selected_issues.includes(s.id)).reduce((a,s)=>a+Number(sh.allow_custom_pricing&&sh.problem_prices?.[s.id]!=null?sh.problem_prices[s.id]:s.price||0),0);
    const diag=w.unknown_diagnosis?Number(state.catalog?.diagnosis_config?.[w.vehicle_type]?.[w.service_mode]?.diagnosis_fee||0):0;
    const fl=Number(state.me?.membership_status?.free_visits_remaining||0),ev=fl>0?0:bv;
    body=`<div class="v3-spec-card" style="margin-bottom:14px;">${fxBet(`<div><strong style="font-size:15px;" data-i18n-skip="1">Selected Workshop: ${esc(sh.shop_name||"Open Marketplace")}</strong><div class="card-sub" data-i18n-skip="1">${esc(sh.zone_label||zLbl(w.zone))} · ${esc(mt[w.service_mode])} · ${w.vehicle_type.toUpperCase()}</div></div>${mkBtn("btn-secondary btn-xs","Change Workshop","v3ChangeShopBtn")}`)}
    <div style="margin-top:8px;font-size:13px;">Est. Visit: <strong class="mono">${bdt(ev)}</strong> ${fl>0?"<span class='v3-tag v3-tag-green'>Membership Free Visit</span>":""}${diag>0?` · Inspection: <strong class="mono">${bdt(diag)}</strong>`:""}${lab>0?` · Selected Problems: <strong class="mono">${bdt(lab)}</strong>`:""} · Approximate Total: <strong class="mono" style="color:var(--mech-copper);">${bdt(ev+diag+lab)}</strong></div>
    <div style="font-size:11.5px;color:var(--mech-steel);margin-top:4px;">Final parts/additional labour require your written confirmation after workshop inspection.</div></div>
    <div class="form-grid-2">
      ${mkFld("v3CustName","Your Full Name *",`<input id="v3CustName" type="text" placeholder="Full Name" value="${esc(w.customer_name)}" required />`)}
      ${mkFld("v3CustPhone","Bangladesh Mobile (013–019) *",`<input id="v3CustPhone" type="tel" placeholder="017XXXXXXXX" value="${esc(w.customer_phone)}" required />`)}
      ${mkFld("v3CustEmail","Email (optional — for PDF/email receipt)",`<input id="v3CustEmail" type="email" placeholder="you@gmail.com" value="${esc(w.customer_email)}" />`)}
      ${mkFld("v3CustAddr","Service Street / House Address *",`<input id="v3CustAddr" type="text" placeholder="House, Road, Block (Dhaka)" value="${esc(w.address_text)}" required />`)}
      ${mkFld("v3PhotoUpload","Optional Photo (Dashboard warning / leak)",`<input id="v3PhotoUpload" type="file" accept="image/*" />${w.photo_data?`<span style="font-size:11.5px;color:var(--teal);">Compressed WebP photo attached</span>`:""}`,"grid-column:1/-1;")}
    </div>
    ${w.service_mode!=="roadside"?`<div class="form-grid-2" style="margin-top:6px;">${mkFld("v3SchedDate","Preferred Service Date",`<input id="v3SchedDate" type="date" value="${esc(w.scheduled_date||new Date().toISOString().slice(0,10))}" />`)}${mkFld("v3SchedSlot","Preferred Time Window (8 AM – 11 PM)",`<select id="v3SchedSlot">${["Within 45–60 Mins","Morning (8 AM – 12 PM)","Afternoon (12 PM – 5 PM)","Evening (5 PM – 10 PM)"].map(sl=>`<option value="${sl}" ${w.scheduled_slot===sl?"selected":""}>${sl}</option>`).join("")}</select>`)}</div>`:`<div class="v3-tag v3-tag-red" style="margin:6px 0 10px;">SOS Priority Dispatch — Immediate Response Window Active</div>`}
    <label style="display:flex;align-items:flex-start;gap:10px;margin:12px 0 16px;padding:12px;background:#FDF3EE;border:1px solid #B8421842;border-radius:12px;cursor:pointer;"><input type="checkbox" id="v3DisclaimerChk" ${w.disclaimer_accepted?"checked":""} style="margin-top:2px;" /><span style="font-size:12.5px;line-height:1.45;">I chose this independent workshop myself and agree to MECH transparent inspection terms (additional costs require my approval before repair).</span></label>
    ${fxBet(mkBtn("btn-secondary","Back to Workshops","v3Step4BackBtn")+mkBtn("btn-primary",w.submitting?"Sending Request...":"Book Mechanic Now","v3SubmitBookBtn",w.submitting?"disabled":""))}`;
  }
  return`<div class="v3-wizard-box">${fxBet(`<h2 style="margin:0;font-size:19px;">${esc(mt[w.service_mode])}</h2>${mkBtn("btn-secondary btn-xs","Change Service Type","v3SwitchModeHomeBtn")}`,"margin-bottom:14px;")}<div class="v3-stepper" style="display:grid;">${steps.map(([n,t])=>`<button type="button" class="v3-step-pill ${w.step===n?"active":(w.step>n?"done":"")}" data-wiz-jump="${n}" ${n>w.step?"disabled":""}>${t}</button>`).join("")}</div>${body}</div>`;
}

function renderTrackView(){
  const b=state.trackedBooking,share=state.sharedSummary;
  if(state.view==="share"&&share){
    return`<div class="v3-track-panel"><span class="v3-tag v3-tag-green">Live Family Share View (Read-Only)</span><h2 style="margin:10px 0 6px;" data-i18n-skip="1">${esc(share.booking_code)} · ${esc(share.status)}</h2><p class="card-sub" style="margin:0 0 12px;" data-i18n-skip="1">Service: ${esc(share.service_mode)} · Vehicle: ${esc(share.vehicle_model||share.vehicle_type)} · Area: ${esc(share.zone_label)}</p><div class="v3-spec-card" data-i18n-skip="1"><div>Assigned Workshop: <strong>${esc(share.assigned_shop_name||"Awaiting Workshop Acceptance")}</strong> ${share.assigned_mechanic_name?`(Lead: ${esc(share.assigned_mechanic_name)})`:""}</div><div>Repair Stage: <strong>${esc(share.repair_status)}</strong> · Approved Bill: <strong class="mono">${bdt(share.approved_total)}</strong> · Payment: <strong>${esc(share.payment_status)}</strong></div></div><div style="margin-top:14px;"><a href="/" class="btn btn-primary btn-sm">Open Full MECH Marketplace</a></div></div>`;
  }
  const searchBox=`<div class="v3-track-panel v3-no-print">${fxBet(`<strong style="font-size:16px;">Find &amp; Track Live Job</strong>${!state.me?.authenticated?`<a href="/login?next=%2F%3Fview%3Dtrack" class="btn btn-secondary btn-xs">Sign in to load my bookings</a>`:""}`,"margin-bottom:10px;")}${fxRow(`<input id="v3TrackCodeInput" type="text" placeholder="Enter Booking Code (e.g. MECH-1001)" value="${esc(state.trackSearchInput||b?.booking_code||"")}" style="flex:1;min-width:190px;" />${mkBtn("btn-primary btn-sm","Refresh / Track","v3TrackSearchBtn")}`)}</div>`;
  if(!b)return`${searchBox}<div class="v3-track-panel" style="text-align:center;padding:30px;"><h3>No active booking loaded</h3><p style="color:var(--mech-steel);">Enter your booking code above${!state.me?.authenticated?", sign in to view your account bookings,":""} or book a mechanic now.</p>${fxRow(`${!state.me?.authenticated?`<a href="/login?next=%2F%3Fview%3Dtrack" class="btn btn-primary btn-sm">Sign in / Gmail</a>`:""}${mkBtn((!state.me?.authenticated?"btn-secondary":"btn-primary")+" btn-sm","Book a Service","",`data-start-mode="home"`)}${mkBtn("btn-secondary btn-sm","Go to Home","v3EmptyGoHomeBtn")}`,"justify-content:center;margin-top:12px;")}</div>`;

  const sh=b.assigned_shop||{},pq=b.pending_quotation,psv=(b.additional_visit_requests||[]).find(sv=>sv.status==="PENDING_CUSTOMER");
  const ho=b.vehicle_handover,diags=b.diagnosis_reports||[],hist=b.status_history||[],isDone=b.status==="COMPLETED"&&b.payment_status==="PAID";
  const isClosed=["COMPLETED","CANCELLED","CLOSED_WITHOUT_REPAIR","REFUNDED"].includes(b.status);
  const canSwitch=b.status==="REJECTED"||(b.status==="SEARCHING_WORKSHOP"&&!b.assigned_shop_id)||b.status==="APPOINTMENT_PROPOSED";
  const canCancel=!isClosed&&!["REPAIR_IN_PROGRESS","REPAIR_COMPLETED"].includes(b.repair_status||"");
  const isAppt=b.status==="APPOINTMENT_PROPOSED"||b.appointment_status==="PROPOSED";
  const shareUrl=`${window.location.origin}/?share=${encodeURIComponent(b.booking_code)}&secret=${encodeURIComponent(b.tracking_secret||"")}`;
  const qv=b.quotation_versions||[],msgs=b.messages||[];
  return`${searchBox}<div class="v3-track-panel">
    ${fxBet(`<div><span class="v3-tag ${isDone?"v3-tag-green":"v3-tag-amber"}" data-i18n-skip="1">${esc(b.status)} · ${esc(b.repair_status)}</span><h2 style="margin:6px 0 4px;" data-i18n-skip="1">${esc(b.booking_code)} — ${esc(b.issue_category)}</h2><div class="card-sub" data-i18n-skip="1">${esc(b.vehicle_model||b.vehicle_type.toUpperCase())} · ${esc(b.zone_label)} · ${sh.shop_name?`Workshop: ${esc(sh.shop_name)}`:"Waiting for chosen workshop acceptance"}</div></div><div class="v3-no-print" style="display:flex;gap:8px;flex-wrap:wrap;">${mkBtn("btn-secondary btn-xs","Copy Family Share Link","v3CopyShareBtn")}${mkBtn("btn-secondary btn-xs","Print Invoice","v3PrintInvBtn")}${canSwitch?mkBtn("btn-primary btn-xs","Switch Workshop","v3SwitchShopBtn"):""}${canCancel?mkBtn("btn-danger btn-xs","Cancel Booking","v3CancelBookBtn"):""}</div>`,"align-items:flex-start;margin-bottom:12px;")}
    ${b.rejection_reason?`<div class="v3-spec-card" style="border-color:#DC26263D;background:#FEF2F2;margin-bottom:14px;"><strong style="color:#B91C1C;">Workshop Rejected Request</strong><div style="font-size:13px;margin-top:4px;" data-i18n-skip="1">${esc(b.rejection_reason)}</div><div style="margin-top:8px;">${mkBtn("btn-primary btn-xs","Select Another Workshop","v3SwitchShopBannerBtn")}</div></div>`:""}
    ${isAppt?`<div class="v3-spec-card" style="border-color:#9A5B0842;background:#FEF9EC;margin-bottom:14px;"><strong style="color:#9A5B08;">Workshop Proposed Alternative Appointment Time</strong><div style="font-size:13px;margin:6px 0;" data-i18n-skip="1">Proposed Date: <strong>${esc(b.proposed_date||b.scheduled_date||"Flexible")}</strong> · Slot: <strong>${esc(b.proposed_slot||b.scheduled_slot||"")}</strong></div>${fxRow(mkBtn("btn-primary btn-xs","Accept Proposed Time","v3AcceptApptBtn")+mkBtn("btn-secondary btn-xs","Decline &amp; Choose Another Workshop","v3DeclineApptBtn"))}</div>`:""}
    ${b.completion_code&&!isDone&&b.status!=="CANCELLED"?`<div class="v3-otp-box" style="margin-bottom:14px;"><div><strong style="font-size:13.5px;font-weight:500;">Customer 4-digit completion OTP</strong><div style="font-size:12px;color:#CBD5E1;">Share this code with the workshop only after inspecting your completed vehicle</div></div>${window.MECH_UI?.otpKeycapsHtml?window.MECH_UI.otpKeycapsHtml(b.completion_code,"Handover code"):`<div class="v3-otp-code" data-i18n-skip="1">${esc(b.completion_code)}</div>`}</div>`:""}
    ${psv?`<div class="v3-spec-card" style="border-color:#DC26263D;background:#FEF2F2;margin-bottom:14px;"><strong style="color:#B91C1C;">Second Visit &amp; Additional Parts Approval Needed</strong><div style="font-size:13px;margin:6px 0;" data-i18n-skip="1">Reason: <strong>${esc(psv.reason_category)}</strong> — ${esc(psv.explanation||"")}${psv.additional_visit_fee?` · Extra Visit Fee: <strong>${bdt(psv.additional_visit_fee)}</strong>`:""}${psv.estimated_parts_cost?` · Est. Parts: <strong>${bdt(psv.estimated_parts_cost)}</strong>`:""}</div><label style="display:flex;gap:8px;align-items:center;font-size:12.5px;margin-bottom:10px;"><input type="checkbox" id="v3SvConsentChk" checked /><span>I understand and consent to the second-visit schedule and revised billing.</span></label>${fxRow(mkBtn("btn-primary btn-xs","Approve Second Visit","v3SvApproveBtn")+mkBtn("btn-secondary btn-xs","Request Towing / Workshop Transfer Quote","v3SvTowBtn")+mkBtn("btn-secondary btn-xs","Decline Repair (Close Job)","v3SvDeclineBtn"))}</div>`:""}
    ${pq?`<div class="v3-spec-card" style="border-color:#B8421842;background:#FDF3EE;margin-bottom:14px;"><strong style="color:var(--mech-copper);display:block;margin-bottom:8px;" data-i18n-skip="1">Revised Quotation V${pq.version_num} Awaiting Your Approval: ${bdt(pq.new_total)} (Previous: ${bdt(pq.previous_total)})</strong>${window.MECH_UI?.quoteDiffHtml?window.MECH_UI.quoteDiffHtml(pq.previous_total,pq.new_total,pq.version_num,bdt):""}<p style="margin:6px 0;font-size:13px;" data-i18n-skip="1">Reason: ${esc(pq.reason)}</p><ul style="margin:6px 0 10px 18px;font-size:12.5px;" data-i18n-skip="1">${(pq.items||[]).map(it=>`<li>${esc(it.description)} (${it.quantity} × ${bdt(it.unit_price)}) = <strong>${bdt(it.amount)}</strong></li>`).join("")}</ul><label style="display:flex;gap:8px;align-items:center;font-size:12.5px;margin-bottom:10px;"><input type="checkbox" id="v3QuoteConsentChk" checked /><span>I review and approve this itemized quotation amount (${bdt(pq.new_total)}).</span></label>${fxRow(mkBtn("btn-primary btn-sm","Approve Revised Bill","v3ApproveQuoteBtn")+mkBtn("btn-secondary btn-sm","Reject Extra Charges","v3RejectQuoteBtn"))}</div>`:""}
    ${ho?`<div class="v3-spec-card" style="margin-bottom:14px;">${fxBet(`<strong>In-Workshop Vehicle Handover Record</strong><span class="v3-tag ${ho.customer_acknowledged?"v3-tag-green":"v3-tag-amber"}">${ho.customer_acknowledged?"Acknowledged by Customer":"Pending Your Acknowledgement"}</span>`)}<div style="font-size:12.5px;margin-top:6px;" data-i18n-skip="1">Odometer: <strong>${esc(ho.odometer_km||"N/A")} km</strong> · Fuel: <strong>${esc(ho.fuel_level||"N/A")}</strong> · Condition: ${esc(ho.existing_condition_notes||"Recorded at bay")}</div>${!ho.customer_acknowledged?fxRow(`<label style="font-size:12.5px;display:flex;align-items:center;gap:6px;"><input type="checkbox" id="v3TestDriveChk" ${ho.test_drive_authorized?"checked":""} /><span>Authorise test drive if needed</span></label>${mkBtn("btn-primary btn-xs","Acknowledge Vehicle Condition","v3AckHandoverBtn")}`,"margin-top:8px;"):""}</div>`:""}
    ${diags.length?`<div class="v3-spec-card" style="margin-bottom:14px;"><strong>Workshop Inspection &amp; Diagnosis Report (${diags.length})</strong>${diags.map(d=>`<div style="margin-top:6px;padding-top:6px;border-top:1px solid var(--border);font-size:12.5px;" data-i18n-skip="1"><div><strong>Finding:</strong> ${esc(d.root_cause||d.findings||"Inspected")}</div>${d.recommendation?`<div><strong>Recommended Action:</strong> ${esc(d.recommendation)}</div>`:""}</div>`).join("")}</div>`:""}
    <div class="v3-grid-2" style="margin-bottom:14px;">
      <div class="v3-spec-card"><strong style="font-size:13.5px;">Approved Billing Breakdown</strong><div style="margin-top:6px;font-size:13px;line-height:1.6;"><div>Visit Fee: <strong class="mono">${bdt(b.visit_fee)}</strong></div>${b.diagnosis_fee?`<div>Diagnosis Fee: <strong class="mono">${bdt(b.diagnosis_fee)}</strong></div>`:""}${b.additional_visit_fee?`<div>Second-Visit Fee: <strong class="mono">${bdt(b.additional_visit_fee)}</strong></div>`:""}<div>Parts: <strong class="mono">${bdt(b.parts_cost)}</strong> · Labour: <strong class="mono">${bdt(b.labor_cost)}</strong></div>${b.membership_discount?`<div style="color:var(--teal);">Membership Discount: -${bdt(b.membership_discount)}</div>`:""}${b.voucher_discount?`<div style="color:var(--teal);">Voucher (${esc(b.voucher_code)}): -${bdt(b.voucher_discount)}</div>`:""}<div>Total Payable: <strong class="mono" style="color:var(--mech-copper);font-size:16px;">${bdt(b.approved_total)}</strong> (${esc(b.payment_status)})</div></div>${!isDone&&b.payment_status==="PAYMENT_PENDING"?`<div class="v3-no-print" style="display:flex;gap:6px;margin-top:8px;"><input id="v3VoucherInput" type="text" placeholder="Promo voucher code" style="flex:1;" />${mkBtn("btn-secondary btn-xs","Apply","v3ApplyVoucherBtn")}</div>`:""}${qv.length?`<div style="font-size:11.5px;color:var(--mech-steel);margin-top:6px;">Quotation History: ${qv.map(q=>`V${q.version_num} (${bdt(q.new_total)})`).join(" → ")}</div>`:""}</div>
      <div class="v3-spec-card"><strong style="font-size:13.5px;">Payment &amp; Digital Wallets</strong>${isDone?`<div class="v3-tag v3-tag-green" style="margin-top:8px;">Paid &amp; Disbursed (${esc(b.payment_method)})</div><div style="font-size:12px;color:var(--mech-steel);margin-top:6px;">Warranty valid until: ${esc(b.warranty_expires_at||`${b.warranty_days} days`)}</div>`:`<div class="card-sub" data-i18n-skip="1">${sh.bkash_number?`Workshop bKash: <strong>${esc(sh.bkash_number)}</strong>`:""}${sh.nagad_number?` · Nagad: <strong>${esc(sh.nagad_number)}</strong>`:""}${!sh.bkash_number&&!sh.nagad_number?"Pay via Cash on completion, bKash, Nagad, or Bank Transfer after OTP verification.":""}</div>${b.repair_status==="REPAIR_COMPLETED"||b.status==="CLOSED_WITHOUT_REPAIR"?fxRow(`<select id="v3PayMethod" style="flex:1;min-width:120px;"><option value="Cash">Cash</option><option value="bKash_Manual">bKash</option><option value="Nagad_Manual">Nagad</option><option value="Bank_Transfer">Bank Transfer</option></select><input id="v3PayTxRef" type="text" placeholder="TxID (if digital)" style="flex:1;min-width:120px;" />${mkBtn("btn-primary btn-xs","Submit Payment","v3SubmitPayBtn")}`,"margin-top:8px;"):`<div style="font-size:12px;color:var(--mech-steel);margin-top:8px;">Payment unlocks once repair OTP is verified.</div>`}`}</div>
    </div>
    ${b.before_photo_path||b.after_photo_path?`<div class="v3-grid-2" style="margin-bottom:14px;">${b.before_photo_path?`<div><strong style="font-size:12.5px;">Before Work Photo</strong><img src="${esc(b.before_photo_path)}?secret=${encodeURIComponent(b.tracking_secret||"")}" alt="Before photo" loading="lazy" decoding="async" style="width:100%;max-height:180px;object-fit:cover;border-radius:10px;margin-top:6px;" /></div>`:""}${b.after_photo_path?`<div><strong style="font-size:12.5px;">After Work Photo</strong><img src="${esc(b.after_photo_path)}?secret=${encodeURIComponent(b.tracking_secret||"")}" alt="After photo" loading="lazy" decoding="async" style="width:100%;max-height:180px;object-fit:cover;border-radius:10px;margin-top:6px;" /></div>`:""}</div>`:""}
    ${hist.length?`<div style="margin-bottom:14px;"><strong style="font-size:13px;">Status Timeline</strong><div class="v3-timeline-list" data-i18n-skip="1">${hist.map(st=>`<span class="v3-tag">${esc(st.to_status)} (${esc((st.created_at||"").slice(11,16)||st.created_at)})</span>`).join("")}</div></div>`:""}
    <div class="v3-no-print" style="margin-top:12px;"><strong style="font-size:14px;">Direct In-Job Chat with Workshop</strong><div class="v3-chat-log" id="v3ChatLog" style="margin-top:6px;">${!msgs.length?`<div style="font-size:12.5px;color:var(--muted);">No messages yet. Ask ETA, parts, or gate instructions here.</div>`:msgs.map(m=>`<div class="v3-chat-msg ${m.sender_role==="customer"?"me":"other"}" data-i18n-skip="1"><div style="font-size:11px;opacity:.75;">${esc(m.sender_name)} (${esc(m.sender_role)})</div><div>${esc(m.message)}</div></div>`).join("")}</div><div style="display:flex;gap:8px;"><input id="v3ChatInput" type="text" placeholder="Message workshop..." style="flex:1;" />${mkBtn("btn-primary btn-sm","Send","v3SendChatBtn")}</div></div>
    ${isDone&&!b.rating_score?`<div class="v3-spec-card v3-no-print" style="margin-top:14px;"><strong>Rate This Workshop</strong><div class="mech-star-picker-row"><div class="mech-star-picker" id="v3StarPicker" role="radiogroup" aria-label="Star rating">${[1,2,3,4,5].map(n=>`<button type="button" class="mech-star-btn is-active" data-star-val="${n}" role="radio" aria-checked="${n===5?"true":"false"}" aria-label="${n} star${n>1?"s":""}"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg></button>`).join("")}</div><span class="mech-star-label" id="v3StarLabel">5 Stars — Excellent</span><input type="hidden" id="v3RateScore" value="5" /></div>${fxRow(`<input id="v3RateComment" type="text" placeholder="Share honest feedback..." style="flex:1;min-width:180px;" />${mkBtn("btn-primary btn-sm","Post Review","v3SubmitRateBtn")}`,"margin-top:10px;")}</div>`:""}
    <div class="v3-no-print" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;padding-top:12px;border-top:1px solid var(--border);">${mkBtn("btn-secondary btn-xs","Report Issue / Billing Dispute","v3OpenComplaintBtn")}${b.status==="COMPLETED"?mkBtn("btn-secondary btn-xs","Submit Warranty Claim","v3OpenWarrantyBtn"):""}</div>
  </div><div style="font-size:11.5px;color:var(--mech-steel);" data-i18n-skip="1">Share link: ${esc(shareUrl)}</div>`;
}

function renderSignInCard(title,desc,slug){
  const n=encodeURIComponent("/?view="+slug);
  return`<div class="v3-track-panel" style="max-width:640px;margin:8px auto 24px;text-align:center;padding:34px 24px;"><span class="v3-tag v3-tag-amber" style="margin-bottom:10px;">${icon("lock",13)} Sign in required</span><h2 style="margin:0 0 8px;font-size:21px;">${title}</h2><p style="margin:0 auto 18px;max-width:480px;font-size:14px;color:var(--mech-steel);">${desc}</p>${fxRow(`<a href="/login?next=${n}" class="btn btn-primary">Sign in / Continue with Google</a><a href="/login?mode=register&next=${n}" class="btn btn-secondary">Create free account</a>`,"justify-content:center;")}<div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border);font-size:13px;color:var(--mech-steel);">Need urgent roadside or guest help right now? ${mkBtn("btn-secondary btn-xs","Book SOS without login","",`style="margin-left:6px;" data-start-mode="roadside"`)}</div></div>`;
}

function renderVehiclesView(){
  if(!state.me?.authenticated)return renderSignInCard("Sign in first to access My Vehicles","Please sign in or create your MECH account to save multiple cars and motorcycles with photos, auto-loaded specs, oil change alerts, and 1-tap booking.","vehicles");
  const vs=state.me.vehicles||[];
  return`<div class="v3-track-panel"><div style="margin-bottom:14px;"><h2 style="margin:0;font-size:19px;">My Vehicles (Digital Garage)</h2><div class="card-sub">Add vehicle photo, model specs, oil change km, and Tax Token / Fitness expiry dates.</div></div>
    <div class="v3-grid-2" style="margin-bottom:20px;">${!vs.length?`<div style="color:var(--ink-secondary);">No saved vehicles yet. Add your car or motorcycle below</div>`:vs.map(v=>`<div class="v3-spec-card"><div style="display:flex;gap:12px;align-items:flex-start;">${v.photo_path?`<img src="${esc(v.photo_path)}" alt="${esc(v.brand_model)}" class="v3-veh-thumb" width="64" height="52" loading="lazy" decoding="async" />`:`<div class="v3-veh-thumb">${icon(v.vehicle_type==="car"?"car":"bike",24)}</div>`}<div style="flex:1;min-width:0;" data-i18n-skip="1"><strong style="font-size:15px;">${esc(v.brand_model)}</strong><div style="font-size:12px;color:var(--mech-steel);">${v.vehicle_type.toUpperCase()} · ${esc(v.plate_number||"No plate")} · ${esc(v.year||"")} · ${v.odometer_km||0} km</div><div class="v3-spec-badges">${v.engine_cc?`<span class="v3-tag">${esc(v.engine_cc)}</span>`:""}${v.fuel_type?`<span class="v3-tag">${esc(v.fuel_type)}</span>`:""}${v.transmission?`<span class="v3-tag">${esc(v.transmission)}</span>`:""}${v.next_oil_km?`<span class="v3-tag v3-tag-amber">Next Oil: ${v.next_oil_km} km</span>`:""}${v.tax_token_expiry?`<span class="v3-tag">Tax Token: ${esc(v.tax_token_expiry)}</span>`:""}${v.fitness_expiry?`<span class="v3-tag">Fitness: ${esc(v.fitness_expiry)}</span>`:""}</div>${(v.specs?.features||[]).length?`<div style="font-size:11.5px;color:var(--mech-steel);margin-top:6px;">Features: ${esc(v.specs.features.join(", "))}</div>`:""}</div></div>${fxRow(mkBtn("btn-primary btn-xs","Book Service","",`data-book-this-veh="${v.id}"`)+mkBtn("btn-secondary btn-xs","Remove","",`data-del-veh="${v.id}"`),"margin-top:10px;")}</div>`).join("")}</div>
    <h3 style="margin:0 0 10px;font-size:16px;">Add New Vehicle</h3>
    <div class="form-grid-2">
      ${mkFld("v3NewVehType","Vehicle Type",`<select id="v3NewVehType"><option value="car">Car / SUV</option><option value="bike">Motorcycle</option></select>`)}
      ${mkFld("v3NewVehModel","Brand &amp; Model (e.g. Tata Nexon XZ)",`<input id="v3NewVehModel" type="text" placeholder="Tata Nexon XZ / Toyota Premio / FZ-S" />`)}
      ${mkFld("v3NewVehPlate","Plate Number",`<input id="v3NewVehPlate" type="text" placeholder="DM-GA-23-4512" />`)}
      ${mkFld("v3NewVehYear","Year &amp; Odometer (km)",`<div style="display:flex;gap:8px;"><input id="v3NewVehYear" type="text" placeholder="2020" style="width:90px;" /><input id="v3NewVehOdo" type="number" placeholder="Odometer km" style="flex:1;" /></div>`)}
      ${mkFld("v3NewVehOil","Next Oil Change Due (km) &amp; Tax Token Expiry",`<div style="display:flex;gap:8px;"><input id="v3NewVehOil" type="number" placeholder="Next oil km" style="flex:1;" /><input id="v3NewVehTax" type="date" style="flex:1;" /></div>`)}
      ${mkFld("v3NewVehPhoto","Vehicle Photo (Compressed to WebP)",`<input id="v3NewVehPhoto" type="file" accept="image/*" />`)}
    </div>${mkBtn("btn-primary btn-sm","Save Vehicle &amp; Auto-Load Specs","v3AddVehSubmitBtn","style=\"margin-top:8px;\"")}</div>`;
}

function renderHistoryView(){
  if(!state.me?.authenticated)return renderSignInCard("Sign in first to view Work History & Invoices","Sign in to access your completed repair records, approved quotation versions, before/after photos, and workmanship warranty certificates.","history");
  const hist=state.me.history||[];
  return`<div class="v3-track-panel"><h2 style="margin:0 0 12px;font-size:19px;">Previous History &amp; Completed Repairs (${hist.length})</h2>${!hist.length?`<p class="card-sub">No service bookings yet.</p>`:hist.map(b=>`<div class="v3-spec-card" style="margin-bottom:10px;">${fxBet(`<div data-i18n-skip="1"><strong>${esc(b.booking_code)}</strong> · ${esc(b.issue_category)} (${esc(b.vehicle_model||b.vehicle_type)})<div class="card-sub">${esc(b.created_at?.slice(0,10))} · ${esc(b.assigned_shop?.shop_name||"Marketplace")} · <strong class="mono">${bdt(b.approved_total)}</strong></div></div><div style="display:flex;gap:8px;align-items:center;"><span class="v3-tag ${b.status==="COMPLETED"?"v3-tag-green":"v3-tag-amber"}">${esc(b.status)}</span>${mkBtn("btn-secondary btn-xs","Open Details","",`data-open-hist="${esc(b.booking_code)}"`)}</div>`)}</div>`).join("")}</div>`;
}

function renderMembershipView(){
  const plans=Object.values(state.me?.membership_plans||state.catalog?.membership_plans||{}),curId=state.me?.membership_status?.plan_id||"free";
  return`<div class="v3-track-panel"><h2 style="margin:0 0 6px;font-size:19px;">MECH Care Memberships (Silver / Gold / Platinum)</h2><p class="card-sub" style="margin:0 0 16px;">Stay protected year-round with free visit calls, labour discounts, and extended workmanship warranty.</p><div class="v3-grid-2">${plans.map(p=>{const cur=p.id===curId;return`<div class="v3-spec-card" style="${cur?"border:2px solid var(--mech-copper);background:#FDF3EE;":""}">${fxBet(`<strong style="font-size:16px;">${esc(p.name)}</strong><strong class="mono" style="color:var(--mech-copper);">${p.price>0?`${bdt(p.price)} / mo`:"Free"}</strong>`)}<ul style="margin:8px 0 12px 18px;font-size:13px;">${(p.perks||[]).map(pk=>`<li>${esc(pk)}</li>`).join("")}</ul>${cur?`<span class="v3-tag v3-tag-green">Current Active Plan</span>`:mkBtn("btn-primary btn-xs",p.price>0?`Upgrade to ${esc(p.name)}`:"Switch to Free","",`data-sub-plan="${esc(p.id)}" data-plan-price="${p.price}"`)}</div>`;}).join("")}</div></div>`;
}

function renderProfileView(){
  if(!state.me?.authenticated)return renderSignInCard("Sign in to your MECH Account","Sign in with Google (1-tap) or mobile/email credentials to manage saved vehicles, default addresses, memberships, and repair history.","profile");
  const u=state.me.user||{},addrs=u.saved_addresses||[];
  return`<div class="v3-track-panel">${fxBet(`<h2 style="margin:0;font-size:19px;">My Profile &amp; Saved Addresses</h2>${mkBtn("btn-secondary btn-xs","Sign Out","v3LogoutBtn")}`,"margin-bottom:14px;")}<div class="form-grid-2">${mkFld("v3ProfName","Full Name",`<input id="v3ProfName" type="text" value="${esc(u.name||"")}" />`)}${mkFld("v3ProfPhone","Mobile Number",`<input id="v3ProfPhone" type="tel" value="${esc(u.phone||"")}" />`)}${mkFld("v3ProfEmail","Email",`<input id="v3ProfEmail" type="email" value="${esc(u.email||"")}" />`)}${mkFld("v3ProfZone","Default Service Area",`<input id="v3ProfZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara" value="${esc(zLbl(u.default_zone))}" />`)}${mkFld("v3ProfAddr","Default Address",`<input id="v3ProfAddr" type="text" value="${esc(u.default_address||"")}" />`)}${mkFld("v3ProfHomeLabel","Quick Saved Tag (e.g. Home, Office)",`<input id="v3ProfHomeLabel" type="text" value="${esc(addrs[0]?.label||"Home")}" />`)}</div>${mkBtn("btn-primary btn-sm","Save Profile","v3SaveProfBtn","style=\"margin-top:8px;\"")}</div>`;
}

function render(){
  renderHeaderAuth();renderRecoveryBanner();
  const root=$("v3MainRoot");if(!root)return;
  const views={wizard:renderWizard,track:renderTrackView,share:renderTrackView,vehicles:renderVehiclesView,history:renderHistoryView,membership:renderMembershipView,profile:renderProfileView};
  root.innerHTML=(views[state.view]||renderHome)();
  qa(".v3-bnav-icon[data-icon]",el=>{el.innerHTML=icon(el.getAttribute("data-icon"),18);});
  bindDynamicEvents();applyLang();
}

async function discoverWorkshops(){
  const w=state.wizard;w.workshops_loading=true;render();
  try{
    const zk=String(w.zone||"").trim(),zc=ZONES[zk.toLowerCase()]||null,lat=w.lat!=null?w.lat:zc?.lat??null,lng=w.lng!=null?w.lng:zc?.lng??null;
    const p=new URLSearchParams({service_mode:w.service_mode,vehicle:w.vehicle_type,open_only:"1",radius_km:lat!=null&&lng!=null?String(w.radius_km||0):"0",sort:w.shop_sort||"nearest"});
    if(zk&&zk!=="all")p.set("zone",zk);
    if(lat!=null&&lng!=null){p.set("lat",String(lat));p.set("lng",String(lng));}
    if(w.selected_issues.length===1)p.set("problem_id",w.selected_issues[0]);
    const data=await api(`/api/workshops/discover?${p}`);
    w.workshops=data.workshops||[];w.outside_radius_count=Number(data.outside_radius_count||0);
  }catch(e){showToast(e.message,true);w.workshops=[];}
  finally{w.workshops_loading=false;render();}
}

async function loadTrackBooking(code,secret="",sw=false){
  try{
    const p=new URLSearchParams({code:code.trim().toUpperCase()});if(secret)p.set("secret",secret);
    const data=await api(`/api/bookings/track?${p}`);
    state.trackedBooking=data.booking;saveLocalBookingRef(data.booking);
    if(sw)setActiveNav("track");
    render();
  }catch(e){showToast(e.message,true);}
}

async function openShopModal(id){
  try{
    const sh=(await api(`/api/workshops/${id}`)).workshop||{},revs=sh.reviews||[];
    const osm=sh.lat&&sh.lng?`https://www.openstreetmap.org/?mlat=${sh.lat}&mlon=${sh.lng}#map=15/${sh.lat}/${sh.lng}`:"";
    openModal(sh.shop_name||"Workshop Profile",`<div data-i18n-skip="1"><div class="card-sub" style="margin-bottom:8px;">${esc(sh.address||"")} · Hours: ${esc(sh.operating_hours||"8 AM–11 PM")}${osm?` · <a href="${esc(osm)}" target="_blank" rel="noopener noreferrer" style="color:var(--mech-copper);font-weight:600;">View Map</a>`:""}</div><p style="margin:0 0 10px;font-size:13.5px;">${esc(sh.bio||"")}</p><div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;"><span class="v3-tag v3-tag-green mono" style="display:inline-flex;align-items:center;gap:5px;">${sh.review_count>0?`${window.MECH_UI?.starsHtml?window.MECH_UI.starsHtml(sh.avg_rating,12):icon("star",12)} ${sh.avg_rating} (${sh.review_count} reviews)`:"New workshop"}</span>${sh.bkash_number?`<span class="v3-tag">bKash: ${esc(sh.bkash_number)}</span>`:""}${sh.nagad_number?`<span class="v3-tag">Nagad: ${esc(sh.nagad_number)}</span>`:""}</div><strong style="font-size:14px;">Customer Reviews (${revs.length})</strong><div style="margin-top:8px;display:flex;flex-direction:column;gap:8px;">${!revs.length?`<div class="card-sub">No reviews yet — verified reviews appear once completed bookings are rated.</div>`:revs.map(rv=>`<div class="v3-spec-card" style="margin:0;">${fxBet(`<strong>${esc(rv.customer_name)}</strong><span class="v3-review-stars">${window.MECH_UI?.starsHtml?window.MECH_UI.starsHtml(rv.rating_score,14):rv.rating_score}</span>`)}<div style="font-size:13px;margin-top:4px;">${esc(rv.rating_comment)}</div>${rv.workshop_reply?`<div style="font-size:12px;color:var(--mech-copper);margin-top:4px;">Reply: ${esc(rv.workshop_reply)}</div>`:""}</div>`).join("")}</div></div>`);
  }catch(e){showToast(e.message,true);}
}

function openSwitchWorkshopModal(b){
  openModal(`Select Replacement Workshop (${b.booking_code})`,`<div id="v3SwitchList">Loading open workshops...</div>`);
  const zc=ZONES[b.zone]||ZONES.bashundhara,p=new URLSearchParams({service_mode:b.service_mode||"home",vehicle:b.vehicle_type||"car",open_only:"1",radius_km:"0",lat:String(b.lat||zc.lat),lng:String(b.lng||zc.lng),sort:"nearest"});
  api(`/api/workshops/discover?${p}`).then(res=>{
    const list=res.workshops||[],box=$("v3SwitchList");if(!box)return;
    if(!list.length){box.innerHTML=`<div class="card-sub">No open replacement workshops available right now. Please try again shortly.</div>`;return;}
    box.innerHTML=list.map(sh=>`<div class="v3-spec-card" style="margin-bottom:8px;" data-i18n-skip="1">${fxBet(`<div><strong>${esc(sh.shop_name)}</strong><div class="card-sub">${esc(sh.zone_label)} · ETA ~${sh.avg_eta_mins} mins · ${sh.review_count>0?`${sh.avg_rating}/5`:"New workshop"}</div></div>${mkBtn("btn-primary btn-xs","Assign Here","",`data-confirm-switch="${sh.id}"`)}`)}</div>`).join("");
    box.querySelectorAll("[data-confirm-switch]").forEach(btn=>{
      btn.onclick=async()=>{
        try{const r=await api(`/api/bookings/${encodeURIComponent(b.booking_code)}/switch-workshop`,{method:"POST",body:JSON.stringify({shop_id:Number(btn.getAttribute("data-confirm-switch")),tracking_secret:b.tracking_secret||""})});state.trackedBooking=r.booking;closeModal();showToast("Workshop switched. Request sent.");render();}
        catch(e){showToast(e.message,true);}
      };
    });
  }).catch(e=>{if($("v3SwitchList"))$("v3SwitchList").textContent=e.message;});
}

function openWhatsAppBookingModal(){
  const u=state.me?.user||{};
  openModal("Book via WhatsApp (Synced to MECH Database)",`<p class="card-sub" style="margin:0 0 12px;">Your booking is saved directly in MECH database for live OTP tracking, history, and transparent billing before opening WhatsApp.</p><div class="form-grid-2">${mkFld("v3WaName","Full Name *",`<input id="v3WaName" type="text" value="${esc(u.name||"")}" placeholder="Your Name" />`)}${mkFld("v3WaPhone","Mobile (01XXXXXXXXX) *",`<input id="v3WaPhone" type="tel" value="${esc(u.phone||"")}" placeholder="017XXXXXXXX" />`)}${mkFld("v3WaMode","Service Mode",`<select id="v3WaMode"><option value="roadside">SOS Emergency</option><option value="home" selected>In-Home Visit</option><option value="in_workshop">In-Workshop Bay</option></select>`)}${mkFld("v3WaVehicle","Vehicle Type",`<select id="v3WaVehicle"><option value="car">Car / SUV</option><option value="bike">Motorcycle</option></select>`)}${mkFld("v3WaZone","Service Area",`<input id="v3WaZone" type="text" placeholder="e.g. Mirpur, Uttara, Bashundhara" value="${esc(zLbl(u.default_zone))}" />`)}${mkFld("v3WaModel","Vehicle Model",`<input id="v3WaModel" type="text" placeholder="e.g. Toyota Axio / R15" />`)}</div>${mkFld("v3WaAddr","Location / Street Address *",`<input id="v3WaAddr" type="text" value="${esc(u.default_address||"")}" placeholder="House, Road, Block, Dhaka" />`)}${mkFld("v3WaNotes","Problem Summary",`<input id="v3WaNotes" type="text" placeholder="e.g. Won't start, battery flat" />`)}${mkBtn("btn-primary btn-block","Save to Database &amp; Open WhatsApp","v3WaSubmitBtn")}`);
  on("v3WaSubmitBtn",async()=>{
    const btn=$("v3WaSubmitBtn");btn.disabled=true;
    try{
      const res=await api("/api/bookings/whatsapp",{method:"POST",body:JSON.stringify({customer_name:$("v3WaName").value.trim(),customer_phone:$("v3WaPhone").value.trim(),service_mode:$("v3WaMode").value,vehicle_type:$("v3WaVehicle").value,zone:$("v3WaZone").value,vehicle_model:$("v3WaModel").value.trim(),address_text:$("v3WaAddr").value.trim(),issue_category:$("v3WaNotes").value.trim()||"WhatsApp Mechanic Request",issue_notes:$("v3WaNotes").value.trim()})});
      state.trackedBooking=res.booking;saveLocalBookingRef(res.booking);closeModal();setActiveNav("track");render();
      showToast(`Saved ${res.booking_code}. Opening WhatsApp.`);
      if(res.whatsapp_url)window.open(res.whatsapp_url,"_blank","noopener,noreferrer");
    }catch(e){showToast(e.message,true);}finally{btn.disabled=false;}
  });
}

function openPartnerApplyModal(){
  openModal("Apply as a Partner Workshop (Free Listing)",`<div class="form-grid-2">${mkFld("v3ApplyShopName","Workshop Name *",`<input id="v3ApplyShopName" type="text" placeholder="e.g. Dhaka Pro Motors" />`)}${mkFld("v3ApplyOwner","Owner Name *",`<input id="v3ApplyOwner" type="text" placeholder="Owner Full Name" />`)}${mkFld("v3ApplyPhone","Mobile Number (01XXXXXXXXX) *",`<input id="v3ApplyPhone" type="tel" placeholder="017XXXXXXXX" />`)}${mkFld("v3ApplyZone","Service Area *",`<input id="v3ApplyZone" type="text" placeholder="e.g. Mirpur 10, Uttara, Bashundhara" />`)}${mkFld("v3ApplyAddr","Garage Address *",`<input id="v3ApplyAddr" type="text" placeholder="Road, Block, Area" />`)}${mkFld("v3ApplyBkash","bKash Number (optional)",`<input id="v3ApplyBkash" type="tel" placeholder="017XXXXXXXX" />`)}${mkFld("v3ApplyPass","Workshop Portal Password (8+ chars) *",`<input id="v3ApplyPass" type="password" placeholder="Minimum 8 characters" />`)}${mkFld("v3ApplyLicense","Trade License / NID Photo (optional)",`<input id="v3ApplyLicense" type="file" accept="image/*" />`)}</div><div style="display:flex;gap:12px;flex-wrap:wrap;margin:10px 0 14px;font-size:13px;"><label><input type="checkbox" id="v3ApplyCar" checked /> Cars</label><label><input type="checkbox" id="v3ApplyBike" checked /> Bikes</label><label><input type="checkbox" id="v3ApplySos" checked /> SOS</label><label><input type="checkbox" id="v3ApplyHome" checked /> In-Home</label><label><input type="checkbox" id="v3ApplyBay" checked /> In-Workshop</label></div>${mkBtn("btn-primary btn-block","Submit Workshop Application","v3SubmitPartnerApplyBtn")}`);
  on("v3SubmitPartnerApplyBtn",async()=>{
    const btn=$("v3SubmitPartnerApplyBtn");btn.disabled=true;
    try{
      const lf=$("v3ApplyLicense")?.files?.[0],ld=lf?await compressImageToWebpDataUrl(lf,1024,0.78):"";
      const res=await api("/api/partners/apply",{method:"POST",body:JSON.stringify({shop_name:$("v3ApplyShopName").value.trim(),owner_name:$("v3ApplyOwner").value.trim(),phone:$("v3ApplyPhone").value.trim(),zone:$("v3ApplyZone").value,address:$("v3ApplyAddr").value.trim(),bkash_number:$("v3ApplyBkash").value.trim(),password:$("v3ApplyPass").value,license_photo_data:ld,supports_car:$("v3ApplyCar").checked,supports_bike:$("v3ApplyBike").checked,supports_sos:$("v3ApplySos").checked,supports_home:$("v3ApplyHome").checked,supports_in_workshop:$("v3ApplyBay").checked})});
      closeModal();showToast(`Application received. Login username: ${res.username} (Pending Admin verification).`);
    }catch(e){showToast(e.message,true);}finally{btn.disabled=false;}
  });
}

function refreshHeroSlots(){
  if($("v3HeroChipsSlot"))$("v3HeroChipsSlot").innerHTML=renderHeroFinderChips();
  if($("v3HeroFooterStatus"))$("v3HeroFooterStatus").innerHTML=renderHeroFinderFooterStatus();
  bindHeroChips();applyLang();
}
function bindHeroChips(){
  qa("[data-hero-prob]",b=>{b.onclick=()=>{const id=b.getAttribute("data-hero-prob")||"";state.heroFinderUnknown=false;state.heroFinderProblemId=String(state.heroFinderProblemId)===String(id)?"":id;refreshHeroSlots();};});
  on("v3HeroUnknownBtn",()=>{state.heroFinderUnknown=!state.heroFinderUnknown;if(state.heroFinderUnknown)state.heroFinderProblemId="";refreshHeroSlots();});
}
function bindWizChips(){
  qa("[data-toggle-issue]",b=>{b.onclick=()=>{const id=b.getAttribute("data-toggle-issue"),a=state.wizard.selected_issues;state.wizard.unknown_diagnosis=false;state.wizard.selected_issues=a.includes(id)?a.filter(x=>x!==id):[...a,id];render();};});
}
function bindShopCards(){
  on("v3ClearFavFilterBtn",()=>{state.wizard.favorites_only=false;state.wizard.shop_query="";render();});
  on("v3ExpandEmptyBtn",()=>{state.wizard.radius_km=0;discoverWorkshops();});
  qa("[data-fav-shop]",b=>{b.onclick=e=>{e.stopPropagation();toggleFavoriteShop(b.getAttribute("data-fav-shop"));};});
  qa("[data-view-shop]",b=>{b.onclick=()=>openShopModal(b.getAttribute("data-view-shop"));});
  qa("[data-choose-shop]",b=>{b.onclick=()=>{const sh=state.wizard.workshops.find(x=>Number(x.id)===Number(b.getAttribute("data-choose-shop")));if(sh){state.wizard.selected_shop=sh;state.wizard.step=4;render();scrollTopNow();}};});
}

async function postBookingAction(url,payload,msg,cb){
  try{const res=await api(url,{method:"POST",body:JSON.stringify(payload)});state.trackedBooking=res.booking;if(cb)cb();showToast(msg);render();}
  catch(e){showToast(e.message,true);}
}

function bindDynamicEvents(){
  qa("[data-ticket-mode]",b=>{b.onclick=()=>{state.heroTicketMode=b.getAttribute("data-ticket-mode")||"home";const s=$("v3HeroTicketSlot");if(s){s.innerHTML=renderHeroTicket(state.heroTicketMode);bindDynamicEvents();applyLang();}else render();};});
  qa("[data-hero-veh]",b=>{b.onclick=()=>{const nv=b.getAttribute("data-hero-veh")||"car";if(state.heroFinderVehicle!==nv){state.heroFinderVehicle=nv;state.heroFinderProblemId="";}const s=$("v3HeroTicketSlot");if(s){s.innerHTML=renderHeroTicket(state.heroTicketMode);bindDynamicEvents();applyLang();}};});
  if($("v3HeroZoneSel"))$("v3HeroZoneSel").onchange=e=>{state.heroFinderZone=e.target.value||"all";};
  if($("v3HeroProbSearch"))$("v3HeroProbSearch").oninput=e=>{state.heroFinderQuery=e.target.value;refreshHeroSlots();};
  bindHeroChips();

  on("v3HeroFindBtn",()=>{
    const w=state.wizard,zk=$("v3HeroZoneSel")?.value||state.heroFinderZone||"all",zc=ZONES[zk.toLowerCase()]||null;
    w.service_mode=state.heroTicketMode||"home";w.vehicle_type=state.heroFinderVehicle||"car";w.zone=zk;w.lat=zc?.lat??null;w.lng=zc?.lng??null;
    w.selected_shop=null;w.problem_search=state.heroFinderQuery||"";
    if(state.heroFinderUnknown){w.unknown_diagnosis=true;w.selected_issues=[];}
    else if(state.heroFinderProblemId){w.unknown_diagnosis=false;w.selected_issues=[state.heroFinderProblemId];}
    else{w.unknown_diagnosis=false;w.selected_issues=[];}
    if(state.me?.authenticated){
      const u=state.me.user||{};w.customer_name=w.customer_name||u.name||"";w.customer_phone=w.customer_phone||u.phone||"";w.customer_email=w.customer_email||u.email||"";
      if(!w.address_text&&u.default_address&&(!u.default_zone||u.default_zone===zk))w.address_text=u.default_address;
      const mv=(state.me.vehicles||[]).find(v=>v.vehicle_type===w.vehicle_type);
      if(mv){w.using_another_vehicle=false;w.vehicle_profile_id=mv.id;w.vehicle_model=mv.brand_model;w.matched_spec=mv.specs?.model?mv.specs:null;}
      else{w.vehicle_profile_id=null;w.matched_spec=null;}
    }
    w.radius_km=20;w.step=3;setActiveNav("wizard");scrollTopNow();discoverWorkshops();
  });

  qa("[data-home-gfilter]",b=>{b.onclick=()=>{state.homeGarageFilter=b.getAttribute("data-home-gfilter")||"all";render();};});
  qa("[data-open-partner-apply]",b=>{b.onclick=openPartnerApplyModal;});
  qa("[data-home-book-shop]",b=>{b.onclick=()=>{
    const sh=(state.homeWorkshops||[]).find(x=>Number(x.id)===Number(b.getAttribute("data-home-book-shop")));if(!sh)return;
    const w=state.wizard;w.selected_shop=sh;w.service_mode=sh.supports_home?"home":(sh.supports_in_workshop?"in_workshop":"roadside");
    w.vehicle_type=sh.supports_car?"car":"bike";w.zone=sh.zone||"all";w.step=4;navigateToView("wizard",{silent:true});
  };});
  qa("[data-stage-tab]",b=>{b.onclick=()=>{state.homeStageIdx=Number(b.getAttribute("data-stage-tab")||0);const box=$("v3StageExplorer");if(box){box.outerHTML=renderHomeProtectionExplorer();bindDynamicEvents();applyLang();}else render();};});
  qa("[data-wiz-jump]",b=>{b.onclick=()=>{const t=Number(b.getAttribute("data-wiz-jump"));if(t>=1&&t<state.wizard.step){state.wizard.step=t;render();scrollTopNow();}};});
  qa("[data-start-mode]",b=>{b.onclick=()=>{
    const w=state.wizard,fv=b.getAttribute("data-start-veh")||"";w.service_mode=b.getAttribute("data-start-mode");w.step=1;w.selected_shop=null;w.shop_query="";w.problem_search="";
    if(fv==="car"||fv==="bike"){w.vehicle_type=fv;w.selected_issues=[];w.vehicle_profile_id=null;w.matched_spec=null;}
    if(state.me?.authenticated){
      const u=state.me.user||{};w.customer_name=w.customer_name||u.name||"";w.customer_phone=w.customer_phone||u.phone||"";w.customer_email=w.customer_email||u.email||"";
      w.zone=u.default_zone||w.zone;w.address_text=w.address_text||u.default_address||"";
      const vs=state.me.vehicles||[];
      if(vs.length&&!w.vehicle_profile_id&&!w.using_another_vehicle){w.vehicle_profile_id=vs[0].id;w.vehicle_type=vs[0].vehicle_type;w.vehicle_model=vs[0].brand_model;w.matched_spec=vs[0].specs?.model?vs[0].specs:null;}
    }
    navigateToView("wizard",{silent:true});
  };});

  on("v3HomeTrackBtn",()=>{const c=$("v3HomeTrackCode").value.trim();state.trackSearchInput=c;if(!c)return showToast("Enter your Booking Code first.",true);loadTrackBooking(c,"",true);});
  on("v3HomePartnerBtn",openPartnerApplyModal);
  on("v3OpenWaBookBtn",openWhatsAppBookingModal);
  on("v3HeroWaBtn",openWhatsAppBookingModal);
  (()=>{
    const hero=document.querySelector(".v3-engine-hero"),rig=$("v3Engine3D"),wrap=$("v3HeroCarousel");
    const reduced=window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if(wrap){
      const goSlide=idx=>{
        const n=((idx%4)+4)%4;state.heroSlide=n;
        wrap.querySelectorAll("[data-hero-slide]").forEach(el=>{const on=Number(el.getAttribute("data-hero-slide"))===n;el.classList.toggle("is-active",on);el.setAttribute("aria-hidden",on?"false":"true");});
        wrap.querySelectorAll("[data-hero-dot]").forEach(d=>{const on=Number(d.getAttribute("data-hero-dot"))===n;d.classList.toggle("is-active",on);d.setAttribute("aria-selected",on?"true":"false");});
      };
      on("v3HeroPrev",()=>goSlide((state.heroSlide||0)-1));
      on("v3HeroNext",()=>goSlide((state.heroSlide||0)+1));
      wrap.querySelectorAll("[data-hero-dot]").forEach(d=>{d.onclick=()=>goSlide(Number(d.getAttribute("data-hero-dot")));});
      if(state.heroAutoTimer){clearInterval(state.heroAutoTimer);state.heroAutoTimer=null;}
      if(!reduced){
        let paused=false;
        wrap.onmouseenter=()=>{paused=true;};
        wrap.onmouseleave=()=>{paused=false;};
        state.heroAutoTimer=setInterval(()=>{if(!paused&&state.view==="home"&&document.visibilityState!=="hidden")goSlide((state.heroSlide||0)+1);},6500);
      }
    }
    if(hero&&rig&&!reduced){
      hero.onpointermove=e=>{const r=hero.getBoundingClientRect(),px=(e.clientX-r.left)/r.width-0.5,py=(e.clientY-r.top)/r.height-0.5;rig.style.setProperty("--mx",`${(px*11).toFixed(2)}deg`);rig.style.setProperty("--my",`${(-py*7).toFixed(2)}deg`);rig.classList.add("is-tilting");};
      hero.onpointerleave=()=>{rig.style.setProperty("--mx","0deg");rig.style.setProperty("--my","0deg");rig.classList.remove("is-tilting");};
    }
    // Native IntersectionObserver scroll reveal (HidayaSoft-inspired calm ease-out)
    const revEls=document.querySelectorAll(".mech-reveal:not(.is-visible)");
    if(revEls.length){
      if(reduced||!("IntersectionObserver"in window)){revEls.forEach(el=>el.classList.add("is-visible"));}
      else{
        const io=new IntersectionObserver(entries=>{entries.forEach(en=>{if(en.isIntersecting){en.target.classList.add("is-visible");io.unobserve(en.target);}});},{threshold:0.08,rootMargin:"0px 0px -32px 0px"});
        const vh=window.innerHeight||900;
        revEls.forEach(el=>{const r=el.getBoundingClientRect();if(r.top<vh+40){el.classList.add("is-visible");}else{io.observe(el);}});
      }
    }
  })();
  on("v3SwitchModeHomeBtn",()=>navigateToView("home",{silent:true}));
  on("v3WizCancelBtn",()=>navigateToView("home",{silent:true}));
  on("v3UseAnotherVehBtn",()=>{state.wizard.using_another_vehicle=!state.wizard.using_another_vehicle;if(state.wizard.using_another_vehicle){state.wizard.vehicle_profile_id=null;state.wizard.vehicle_model="";state.wizard.matched_spec=null;}render();});
  qa("[data-pick-veh]",b=>{b.onclick=()=>{const v=(state.me?.vehicles||[]).find(x=>Number(x.id)===Number(b.getAttribute("data-pick-veh")));if(v){state.wizard.using_another_vehicle=false;state.wizard.vehicle_profile_id=v.id;state.wizard.vehicle_type=v.vehicle_type;state.wizard.vehicle_model=v.brand_model;state.wizard.matched_spec=v.specs?.model?v.specs:null;state.wizard.selected_issues=[];render();}};});
  qa("[data-set-vtype]",b=>{b.onclick=()=>{state.wizard.vehicle_type=b.getAttribute("data-set-vtype");state.wizard.selected_issues=[];state.wizard.vehicle_profile_id=null;state.wizard.matched_spec=null;render();};});
  if($("v3ProblemSearch"))$("v3ProblemSearch").oninput=e=>{state.wizard.problem_search=e.target.value;const w=$("v3WizChipsWrap");if(w){w.innerHTML=renderWizardStep1Chips();bindWizChips();applyLang();}else render();};
  if($("v3WizModel"))$("v3WizModel").oninput=e=>{
    const val=e.target.value;state.wizard.vehicle_model=val;clearTimeout(state.specTimer);
    if(val.trim().length<2){$("v3WizSpecDropdown").style.display="none";return;}
    state.specTimer=setTimeout(async()=>{
      try{
        const specs=(await api(`/api/vehicles/specs?q=${encodeURIComponent(val)}&vehicle_type=${encodeURIComponent(state.wizard.vehicle_type)}`)).specs||[];
        const dd=$("v3WizSpecDropdown");if(!dd)return;
        if(!specs.length){dd.style.display="none";return;}
        dd.style.display="block";
        dd.innerHTML=specs.map((sp,i)=>`<button type="button" class="v3-spec-opt" data-spec-idx="${i}" data-i18n-skip="1"><strong>${esc(sp.display_name||sp.model)}</strong> <span style="font-size:12px;color:var(--mech-steel);">(${esc(sp.engine_cc)} · ${esc(sp.fuel_type)})</span></button>`).join("");
        dd.querySelectorAll("[data-spec-idx]").forEach(o=>{o.onclick=()=>{const sp=specs[Number(o.getAttribute("data-spec-idx"))];state.wizard.vehicle_model=sp.display_name||sp.model;state.wizard.matched_spec=sp;dd.style.display="none";render();};});
      }catch{}
    },250);
  };
  on("v3ToggleUnknownBtn",()=>{state.wizard.unknown_diagnosis=!state.wizard.unknown_diagnosis;if(state.wizard.unknown_diagnosis)state.wizard.selected_issues=[];render();});
  bindWizChips();
  if($("v3PartsSuppliedChk"))$("v3PartsSuppliedChk").onchange=e=>{state.wizard.parts_supplied_by=e.target.checked?"customer":"workshop";};
  on("v3Step1NextBtn",()=>{if($("v3WizModel"))state.wizard.vehicle_model=$("v3WizModel").value.trim();if($("v3WizNotes"))state.wizard.issue_notes=$("v3WizNotes").value.trim();state.wizard.step=2;render();scrollTopNow();});

  on("v3DetectGpsBtn",()=>{
    if(!navigator.geolocation)return showToast("Browser GPS not supported — select Dhaka area below.",true);
    $("v3DetectGpsBtn").textContent="Locating GPS...";
    navigator.geolocation.getCurrentPosition(pos=>{
      state.wizard.lat=Number(pos.coords.latitude.toFixed(5));state.wizard.lng=Number(pos.coords.longitude.toFixed(5));
      state.wizard.gps_label=`GPS Locked (${state.wizard.lat}, ${state.wizard.lng})`;
      let bz="bashundhara",bd=9999;
      Object.entries(ZONES).forEach(([zk,zc])=>{const d=Math.hypot(state.wizard.lat-zc.lat,state.wizard.lng-zc.lng);if(d<bd){bd=d;bz=zk;}});
      state.wizard.zone=bz;if(!state.wizard.address_text)state.wizard.address_text=`${ZONES[bz].label} (GPS ${state.wizard.lat}, ${state.wizard.lng})`;
      showToast("Live GPS detected.");render();
    },()=>showToast("GPS permission denied or unavailable. Please choose your Dhaka area below.",true),{timeout:7000});
  });
  qa("[data-use-saved-addr]",b=>{b.onclick=()=>{const a=(state.me?.user?.saved_addresses||[])[Number(b.getAttribute("data-use-saved-addr"))];if(a){state.wizard.zone=a.zone||"bashundhara";state.wizard.address_text=a.address||"";render();}};});
  on("v3Step2BackBtn",()=>{state.wizard.step=1;render();scrollTopNow();});
  on("v3Step2NextBtn",()=>{
    if($("v3WizZone"))state.wizard.zone=$("v3WizZone").value;
    if($("v3WizAddr"))state.wizard.address_text=$("v3WizAddr").value.trim();
    if(state.wizard.address_text.length<4)return showToast("Please enter your street/road/house address (at least 4 characters).",true);
    state.wizard.radius_km=20;state.wizard.step=3;scrollTopNow();discoverWorkshops();
  });

  if($("v3ShopQueryInput"))$("v3ShopQueryInput").oninput=e=>{state.wizard.shop_query=e.target.value;const w=$("v3WizShopsWrap");if(w){w.innerHTML=renderWizardStep3ShopList();bindShopCards();applyLang();}else render();};
  if($("v3ShopSortSelect"))$("v3ShopSortSelect").onchange=e=>{state.wizard.shop_sort=e.target.value;discoverWorkshops();};
  on("v3FavOnlyBtn",()=>{state.wizard.favorites_only=!state.wizard.favorites_only;render();});
  on("v3ExpandDhakaBtn",()=>{state.wizard.radius_km=0;discoverWorkshops();});
  on("v3Limit20KmBtn",()=>{state.wizard.radius_km=20;discoverWorkshops();});
  on("v3Step3BackBtn",()=>{state.wizard.step=2;render();scrollTopNow();});
  bindShopCards();

  on("v3ChangeShopBtn",()=>{state.wizard.step=3;render();scrollTopNow();});
  on("v3Step4BackBtn",()=>{state.wizard.step=3;render();scrollTopNow();});
  if($("v3PhotoUpload"))$("v3PhotoUpload").onchange=async e=>{const f=e.target.files?.[0];if(!f)return;try{state.wizard.photo_data=await compressImageToWebpDataUrl(f,1024,0.78);showToast("Photo compressed and attached.");render();}catch(err){showToast(err.message,true);}};
  if($("v3DisclaimerChk"))$("v3DisclaimerChk").onchange=e=>{state.wizard.disclaimer_accepted=e.target.checked;};
  on("v3SubmitBookBtn",async()=>{
    const w=state.wizard;
    w.customer_name=$("v3CustName")?.value.trim()||"";w.customer_phone=$("v3CustPhone")?.value.trim()||"";w.customer_email=$("v3CustEmail")?.value.trim()||"";
    if($("v3CustAddr"))w.address_text=$("v3CustAddr").value.trim();if($("v3SchedDate"))w.scheduled_date=$("v3SchedDate").value;if($("v3SchedSlot"))w.scheduled_slot=$("v3SchedSlot").value;
    if(!w.customer_name||!w.customer_phone)return showToast("Name and valid Bangladesh phone are required.",true);
    if((w.address_text||"").trim().length<4)return showToast("Please enter your street/road/house address (at least 4 characters).",true);
    if(!$("v3DisclaimerChk")?.checked)return showToast("Please accept the marketplace inspection & workshop terms.",true);
    w.submitting=true;render();
    try{
      const res=await api("/api/bookings/quick",{method:"POST",body:JSON.stringify({customer_name:w.customer_name,customer_phone:w.customer_phone,customer_email:w.customer_email,zone:w.zone,service_mode:w.service_mode,vehicle_type:w.vehicle_type,vehicle_profile_id:w.vehicle_profile_id,vehicle_model:w.vehicle_model,address_text:w.address_text,lat:w.lat,lng:w.lng,selected_issues:w.unknown_diagnosis?["unknown"]:w.selected_issues,booking_type:w.unknown_diagnosis?"diagnosis":"specific_issues",parts_supplied_by:w.parts_supplied_by,issue_notes:w.issue_notes,scheduled_date:w.scheduled_date,scheduled_slot:w.scheduled_slot,photo_data:w.photo_data,preferred_shop_id:w.selected_shop?.id,marketplace_disclaimer_accepted:true})});
      state.trackedBooking=res.booking;saveLocalBookingRef(res.booking);
      showToast(`Booking ${res.booking_code} sent. Save your 4-digit OTP: ${res.completion_code}`);
      setActiveNav("track");await bootstrapData(true);
    }catch(e){showToast(e.message,true);}finally{w.submitting=false;render();}
  });

  on("v3TrackSearchBtn",()=>{const c=$("v3TrackCodeInput").value.trim();state.trackSearchInput=c;if(c)loadTrackBooking(c,state.trackedBooking?.tracking_secret||"",true);});
  on("v3EmptyGoHomeBtn",()=>navigateToView("home",{silent:true}));
  on("v3PrintInvBtn",()=>window.print());
  const b=state.trackedBooking;
  if(b){
    const sec=b.tracking_secret||"",code=encodeURIComponent(b.booking_code);
    on("v3CopyShareBtn",()=>{const u=`${window.location.origin}/?share=${code}&secret=${encodeURIComponent(sec)}`;navigator.clipboard?.writeText(u).catch(()=>{});showToast("Read-only Family Share link copied.");});
    on("v3SwitchShopBtn",()=>openSwitchWorkshopModal(b));
    on("v3SwitchShopBannerBtn",()=>openSwitchWorkshopModal(b));
    on("v3CancelBookBtn",()=>{
      openModal(`Cancel Booking ${b.booking_code}`,`${mkFld("v3CancelReason","Reason for cancellation",`<input id="v3CancelReason" type="text" placeholder="e.g. Found solution / Rescheduling" />`)}${mkBtn("btn-sos-solid btn-block","Confirm Cancel Booking","v3ConfirmCancelBtn")}`);
      on("v3ConfirmCancelBtn",()=>postBookingAction(`/api/bookings/${code}/cancel`,{reason:$("v3CancelReason").value.trim()||"Cancelled by customer",tracking_secret:sec},"Booking cancelled.",closeModal));
    });
    on("v3AcceptApptBtn",()=>postBookingAction(`/api/bookings/${code}/respond-appointment`,{decision:"accept",tracking_secret:sec},"Proposed appointment accepted."));
    on("v3DeclineApptBtn",()=>postBookingAction(`/api/bookings/${code}/respond-appointment`,{decision:"decline",tracking_secret:sec},"Appointment declined — you can now choose another workshop."));
    const sv=c=>{if(c==="APPROVE_SECOND_VISIT"&&!$("v3SvConsentChk")?.checked)return showToast("Please accept the second-visit consent checkbox.",true);postBookingAction(`/api/bookings/${code}/second-visit-response`,{choice:c,updated_consent_accepted:true,tracking_secret:sec},"Second-visit decision saved.");};
    on("v3SvApproveBtn",()=>sv("APPROVE_SECOND_VISIT"));on("v3SvTowBtn",()=>sv("REQUEST_TOWING_QUOTE"));on("v3SvDeclineBtn",()=>sv("DECLINE_REPAIR"));
    on("v3AckHandoverBtn",()=>postBookingAction(`/api/bookings/${code}/ack-handover`,{test_drive_authorized:Boolean($("v3TestDriveChk")?.checked),tracking_secret:sec},"Vehicle handover condition acknowledged."));
    on("v3ApplyVoucherBtn",()=>{const vc=$("v3VoucherInput").value.trim();if(!vc)return showToast("Enter a voucher code.",true);postBookingAction(`/api/bookings/${code}/apply-voucher`,{voucher_code:vc,tracking_secret:sec},"Voucher discount applied.");});
    on("v3ApproveQuoteBtn",()=>{if(!$("v3QuoteConsentChk")?.checked)return showToast("Please check consent first.",true);postBookingAction(`/api/bookings/${code}/quote-response`,{action:"approve",updated_consent_accepted:true,tracking_secret:sec},"Quotation approved. Workshop can proceed with work.");});
    on("v3RejectQuoteBtn",()=>postBookingAction(`/api/bookings/${code}/quote-response`,{action:"reject",note:"Customer declined additional charges",tracking_secret:sec},"Additional charges declined."));
    on("v3SubmitPayBtn",()=>postBookingAction(`/api/bookings/${code}/submit-payment`,{payment_method:$("v3PayMethod").value,transaction_ref:$("v3PayTxRef").value.trim(),tracking_secret:sec},"Payment submitted."));
    on("v3SendChatBtn",async()=>{const msg=$("v3ChatInput").value.trim();if(!msg)return;try{await api(`/api/bookings/${code}/messages`,{method:"POST",body:JSON.stringify({message:msg,tracking_secret:sec})});await loadTrackBooking(b.booking_code,sec);}catch(e){showToast(e.message,true);}});
    (()=>{const pk=$("v3StarPicker"),inp=$("v3RateScore"),lbl=$("v3StarLabel");if(!pk||!inp)return;const L={1:"1 Star — Issue",2:"2 Stars — Poor",3:"3 Stars — Average",4:"4 Stars — Good",5:"5 Stars — Excellent"};const paint=v=>{pk.querySelectorAll(".mech-star-btn").forEach(btn=>{const n=Number(btn.dataset.starVal||0);btn.classList.toggle("is-active",n<=v);btn.setAttribute("aria-checked",n===Number(inp.value)?"true":"false");});if(lbl)lbl.textContent=L[v]||"";};pk.querySelectorAll(".mech-star-btn").forEach(btn=>{const n=Number(btn.dataset.starVal||5);btn.onmouseenter=()=>paint(n);btn.onclick=()=>{inp.value=String(n);paint(n);};});pk.onmouseleave=()=>paint(Number(inp.value||5));})();
    on("v3SubmitRateBtn",()=>postBookingAction(`/api/bookings/${code}/rate`,{rating:Number($("v3RateScore").value),comment:$("v3RateComment").value.trim(),tracking_secret:sec},"Thank you for reviewing this workshop."));
    on("v3OpenComplaintBtn",()=>{
      openModal(`Report Issue / Dispute (${b.booking_code})`,`${mkFld("v3CompCat","Issue Category",`<select id="v3CompCat"><option value="BILLING_DISPUTE">Billing / Overcharge Dispute</option><option value="WORK_QUALITY">Work Quality Issue</option><option value="DELAY">Severe Delay / No Show</option><option value="BEHAVIOR">Misconduct / Safety Concern</option></select>`)}${mkFld("v3CompDesc","Description *",`<textarea id="v3CompDesc" rows="3" placeholder="Explain clearly what happened..."></textarea>`)}${mkBtn("btn-primary btn-block","Submit Report to MECH Admin","v3SubmitCompBtn")}`);
      on("v3SubmitCompBtn",()=>postBookingAction(`/api/bookings/${code}/complaints`,{category:$("v3CompCat").value,description:$("v3CompDesc").value.trim(),tracking_secret:sec},"Report submitted to MECH Admin.",closeModal));
    });
    on("v3OpenWarrantyBtn",()=>{
      openModal(`Submit Warranty Claim (${b.booking_code})`,`${mkFld("v3WarDesc","Describe recurring problem *",`<textarea id="v3WarDesc" rows="3" placeholder="Describe the recurring issue covered under service warranty..."></textarea>`)}${mkBtn("btn-primary btn-block","Submit Warranty Claim","v3SubmitWarBtn")}`);
      on("v3SubmitWarBtn",()=>postBookingAction(`/api/bookings/${code}/warranty-claim`,{issue_description:$("v3WarDesc").value.trim(),tracking_secret:sec},"Warranty claim logged.",closeModal));
    });
  }

  on("v3AddVehSubmitBtn",async()=>{
    try{
      const f=$("v3NewVehPhoto")?.files?.[0],pd=f?await compressImageToWebpDataUrl(f,960,0.78):"";
      await api("/api/customer/vehicles",{method:"POST",body:JSON.stringify({vehicle_type:$("v3NewVehType").value,brand_model:$("v3NewVehModel").value.trim(),plate_number:$("v3NewVehPlate").value.trim(),year:$("v3NewVehYear").value.trim(),odometer_km:$("v3NewVehOdo").value,next_oil_km:$("v3NewVehOil").value,tax_token_expiry:$("v3NewVehTax").value,photo_data:pd})});
      showToast("Vehicle saved with auto-loaded specs.");await bootstrapData(true);render();
    }catch(e){showToast(e.message,true);}
  });
  qa("[data-del-veh]",b=>{b.onclick=async()=>{try{await api(`/api/customer/vehicles/${b.getAttribute("data-del-veh")}`,{method:"DELETE"});showToast("Vehicle removed.");await bootstrapData(true);render();}catch(e){showToast(e.message,true);}};});
  qa("[data-book-this-veh]",b=>{b.onclick=()=>{const v=(state.me?.vehicles||[]).find(x=>Number(x.id)===Number(b.getAttribute("data-book-this-veh")));if(v){state.wizard.vehicle_profile_id=v.id;state.wizard.vehicle_type=v.vehicle_type;state.wizard.vehicle_model=v.brand_model;state.wizard.using_another_vehicle=false;state.wizard.step=1;navigateToView("wizard",{silent:true});}};});
  qa("[data-open-hist]",b=>{b.onclick=()=>{const f=(state.me?.history||[]).find(x=>x.booking_code===b.getAttribute("data-open-hist"));if(f){state.trackedBooking=f;navigateToView("track",{silent:true});}};});
  qa("[data-sub-plan]",b=>{b.onclick=async()=>{
    const plan=b.getAttribute("data-sub-plan"),price=Number(b.getAttribute("data-plan-price")||0);
    if(!state.me?.authenticated){showToast("Please sign in first to subscribe.",true);window.location.href="/login?next="+encodeURIComponent("/?view=membership");return;}
    if(price<=0){try{await api("/api/customer/membership",{method:"POST",body:JSON.stringify({plan})});showToast("Switched to Free plan.");await bootstrapData(true);render();}catch(e){showToast(e.message,true);}return;}
    openModal(`Subscribe to ${plan.toUpperCase()} Plan (${bdt(price)}/mo)`,`${mkFld("v3MemPayMethod","Payment Method",`<select id="v3MemPayMethod"><option value="bKash_Manual">bKash</option><option value="Nagad_Manual">Nagad</option><option value="Cash_Next_Visit">Pay Cash on Next Visit</option></select>`)}${mkFld("v3MemTxRef","Transaction ID (if bKash/Nagad)",`<input id="v3MemTxRef" type="text" placeholder="e.g. BK991122" />`)}${mkBtn("btn-primary btn-block","Submit Upgrade Request","v3ConfirmMemBtn")}`);
    on("v3ConfirmMemBtn",async()=>{try{await api("/api/customer/membership",{method:"POST",body:JSON.stringify({plan,payment_method:$("v3MemPayMethod").value,transaction_ref:$("v3MemTxRef").value.trim()})});closeModal();showToast("Membership upgrade submitted for Admin verification.");await bootstrapData(true);render();}catch(e){showToast(e.message,true);}});
  };});
  on("v3SaveProfBtn",async()=>{
    try{
      const z=$("v3ProfZone").value,a=$("v3ProfAddr").value.trim(),l=$("v3ProfHomeLabel").value.trim()||"Home";
      await api("/api/customer/profile",{method:"PATCH",body:JSON.stringify({name:$("v3ProfName").value.trim(),phone:$("v3ProfPhone").value.trim(),email:$("v3ProfEmail").value.trim(),default_zone:z,default_address:a,saved_addresses:a?[{label:l,zone:z,address:a}]:[]})});
      showToast("Profile updated.");await bootstrapData(true);render();
    }catch(e){showToast(e.message,true);}
  });
  on("v3LogoutBtn",async()=>{try{sessionStorage.removeItem(BOOT_KEY);}catch{}await api("/api/logout",{method:"POST",body:JSON.stringify({})}).catch(()=>{});window.location.reload();});
}

async function refreshNotifications(){
  if(!state.me?.authenticated)return;
  try{const d=await api("/api/notifications");state.notifications=d.notifications||[];state.unreadCount=Number(d.unread_count||0);renderHeaderAuth();}catch{}
}

function applyBootstrapBundle(bundle){
  if(!bundle)return;
  state.me=bundle.me||null;state.catalog=bundle.catalog||null;
  state.ads=Array.isArray(bundle.ads)?bundle.ads:(bundle.ads?.ads||[]);
  state.reviewsData=bundle.reviews||null;state.authConfig=bundle.auth_config||null;
  state.availableAreas=bundle.discover?.available_areas||[];state.homeWorkshops=bundle.discover?.workshops||[];
  const bp=String(state.authConfig?.whatsapp_business_phone||"01700000000").trim();
  if($("v3FooterPhoneText"))$("v3FooterPhoneText").textContent=bp;
  if($("v3FooterPhoneLink"))$("v3FooterPhoneLink").href=`tel:${bp.replace(/\s+/g,"")}`;
  if(state.me?.authenticated&&state.me.active_booking)state.trackedBooking=state.me.active_booking;
}

function hydrateInlineMeta(){
  try{
    const raw=document.querySelector('meta[name="mech-boot"]')?.getAttribute("content");if(!raw)return false;
    const b=JSON.parse(raw);if(!b||(!b.catalog&&!b.discover))return false;
    applyBootstrapBundle(b);try{sessionStorage.setItem(BOOT_KEY,JSON.stringify({ts:Date.now(),bundle:b}));}catch{}
    return true;
  }catch{return false;}
}

function hydrateCache(){
  try{const p=JSON.parse(sessionStorage.getItem(BOOT_KEY)||"null");if(!p?.ts||Date.now()-p.ts>300000||!p.bundle)return false;applyBootstrapBundle(p.bundle);return true;}catch{return false;}
}

async function bootstrapData(skipNav=false){
  let b=await api("/api/bootstrap").catch(()=>null);
  if(!b||(!b.catalog&&!b.discover)){
    const[me,catalog,ads,reviews,auth_config,discover]=await Promise.all([api("/api/me").catch(()=>null),api("/api/catalog").catch(()=>null),api("/api/ads").catch(()=>null),api("/api/reviews").catch(()=>null),api("/api/auth/config").catch(()=>null),api("/api/workshops/discover?radius_km=0").catch(()=>null)]);
    b={me,catalog,ads,reviews,auth_config,discover};
  }
  applyBootstrapBundle(b);try{sessionStorage.setItem(BOOT_KEY,JSON.stringify({ts:Date.now(),bundle:b}));}catch{}
  if(state.me?.authenticated)refreshNotifications();
  else if(!skipNav){
    const ref=getLocalBookingRef();
    if(ref?.booking_code)api(`/api/bookings/track?code=${encodeURIComponent(ref.booking_code)}&secret=${encodeURIComponent(ref.tracking_secret||"")}`).then(d=>{state.trackedBooking=d.booking;renderRecoveryBanner();}).catch(()=>clearLocalBookingRef());
  }
}

async function init(){
  if("serviceWorker"in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
  const qs=new URLSearchParams(window.location.search),iv=qs.get("view")||"";
  if(["wizard","vehicles","track","history","membership","profile"].includes(iv))setActiveNav(iv);
  if(qs.get("share")&&qs.get("secret")){
    setActiveNav("share");
    try{state.sharedSummary=(await api(`/api/bookings/share?code=${encodeURIComponent(qs.get("share"))}&secret=${encodeURIComponent(qs.get("secret"))}`)).share;}
    catch(e){showToast(e.message,true);setActiveNav("home");}
  }
  if(!qs.get("share")&&hydrateInlineMeta()){
    render();if(iv)scrollTopNow();
    if(state.me?.authenticated)refreshNotifications();
    else{const ref=getLocalBookingRef();if(ref?.booking_code)api(`/api/bookings/track?code=${encodeURIComponent(ref.booking_code)}&secret=${encodeURIComponent(ref.tracking_secret||"")}`).then(d=>{state.trackedBooking=d.booking;renderRecoveryBanner();}).catch(()=>clearLocalBookingRef());}
  }else if(!qs.get("share")&&hydrateCache()){
    render();if(iv)scrollTopNow();bootstrapData().then(()=>render()).catch(()=>{});
  }else{await bootstrapData();render();if(iv)scrollTopNow();}

  qa("[data-v3-view]",b=>{b.onclick=()=>{const v=b.getAttribute("data-v3-view");navigateToView(v,{resetWizard:v==="wizard"});};});
  (()=>{const nav=document.querySelector(".v3-navbar");if(!nav)return;const sync=()=>nav.classList.toggle("is-scrolled",window.scrollY>12);sync();window.addEventListener("scroll",sync,{passive:true});})();
  window.addEventListener("mech:langchange",()=>render());
  on("openPartnerApplyBtn",openPartnerApplyModal);
  on("v3FooterPartnerBtn",openPartnerApplyModal);
  on("v3FooterWaBtn",openWhatsAppBookingModal);
  qa("[data-footer-view]",b=>{b.onclick=()=>{const v=b.getAttribute("data-footer-view");navigateToView(v,{resetWizard:v==="wizard"});};});
  on("v3FooterTermsBtn",()=>openModal("Inspection & Transparent Billing Terms",`<p style="margin:0 0 8px;font-size:13.5px;">Customers choose their preferred independent workshop directly on MECH. Initial estimates cover disclosed visit fees and selected repair issues.</p><p style="margin:0;font-size:13.5px;">Any revised spare parts, additional labour, or second-visit transportation must be itemized by the workshop and explicitly approved by you before work begins.</p>`));
  on("v3FooterWarrantyBtn",()=>openModal("MECH Service Warranty Policy",`<p style="margin:0 0 8px;font-size:13.5px;">Completed repairs carry workmanship warranty based on your membership plan (Basic: 3 days, Silver/Gold/Platinum: extended protection).</p><p style="margin:0;font-size:13.5px;">Submit warranty claims directly from Track Job / Work History inside your warranty window for Admin &amp; Workshop review.</p>`));
  on("v3ModalCloseBtn",closeModal);
  on("v3NotifBtn",()=>{
    const dr=$("v3NotifDrawer");
    $("v3NotifList").innerHTML=!state.notifications.length?`<div class="card-sub">No notifications yet.</div>`:state.notifications.map(n=>`<div class="v3-spec-card" style="margin:0;${n.is_read?"":"border-color:var(--mech-copper);"}" data-i18n-skip="1"><strong style="font-size:13px;">${esc(n.title)}</strong><div class="card-sub" style="margin-top:2px;">${esc(n.message)}</div></div>`).join("");
    dr.style.display=dr.style.display==="flex"?"none":"flex";
  });
  on("v3CloseNotifBtn",()=>{$("v3NotifDrawer").style.display="none";});
  on("v3MarkReadBtn",async()=>{await api("/api/notifications/read",{method:"POST",body:JSON.stringify({})}).catch(()=>{});state.unreadCount=0;renderHeaderAuth();});
  state.pollTimer=setInterval(()=>{
    if(state.view==="track"&&state.trackedBooking?.booking_code)loadTrackBooking(state.trackedBooking.booking_code,state.trackedBooking.tracking_secret||"");
    else if(state.me?.authenticated)refreshNotifications();
  },12000);
}

if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init);
else init();
})();
