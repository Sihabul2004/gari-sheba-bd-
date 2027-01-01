/* MECH UI Components & Lucide-Style Line Icons (CSP-safe, Zero Emojis) */
(function(){
  "use strict";
  function f(){for(var l=document.querySelectorAll("link[data-async-font]"),i=0;i<l.length;i++)if(l[i].media!=="all")l[i].media="all";}
  f();if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",f);
  var I={
    home:'<path d="M3 10.5L12 3l9 7.5M5 9.5V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5M9 21v-6a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v6"/>',
    "help-circle":'<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/>',
    compass:'<circle cx="12" cy="12" r="9"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>',
    wrench:'<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    zap:'<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    shield:'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "shield-check":'<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    "map-pin":'<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
    search:'<circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/>',
    sliders:'<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
    star:'<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    heart:'<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
    clock:'<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    car:'<path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2M9 17h6"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/>',
    bike:'<circle cx="5.5" cy="17.5" r="3.5"/><circle cx="18.5" cy="17.5" r="3.5"/><path d="M15 6a1 1 0 1 0 0-2 1 1 0 0 0 0 2zm-3 11.5V14l-3-3 4-3 2 3h2"/>',
    bell:'<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9M13.73 21a2 2 0 0 1-3.46 0"/>',
    "file-text":'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M16 13H8M16 17H8"/>',
    "credit-card":'<rect x="1" y="4" width="22" height="16" rx="2"/><line x1="1" y1="10" x2="23" y2="10"/>',
    users:'<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/><circle cx="9" cy="7" r="4"/>',
    user:'<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    building:'<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4M8 6h.01M16 6h.01M12 6h.01M12 10h.01M12 14h.01M16 10h.01M16 14h.01M8 10h.01M8 14h.01"/>',
    settings:'<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M4.9 4.9l2.1 2.1m10 10 2.1 2.1M2 12h3m14 0h3M4.9 19.1l2.1-2.1m10-10 2.1-2.1"/>',
    "bar-chart":'<path d="M18 20V10M12 20V4M6 20v-6"/>',
    clipboard:'<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/>',
    "message-square":'<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    phone:'<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/>',
    "arrow-right":'<path d="M5 12h14M12 5l7 7-7 7"/>',
    "chevron-left":'<polyline points="15 18 9 12 15 6"/>',
    "chevron-right":'<polyline points="9 18 15 12 9 6"/>',
    lock:'<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    award:'<circle cx="12" cy="8" r="7"/><polyline points="8.21 13.89 7 23 12 20 17 23 15.79 13.88"/>',
    tag:'<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82zM7 7h.01"/>',
    grid:'<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/>',
    layers:'<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    dollar:'<path d="M12 1v22M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
    menu:'<path d="M3 6h18M3 12h18M3 18h18"/>',
    refresh:'<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    check:'<polyline points="20 6 9 17 4 12"/>',
    x:'<path d="M18 6L6 18M6 6l12 12"/>'
  };
  function ic(n,s,x){s=s||16;return'<svg class="'+(x?"mech-ico "+x:"mech-ico")+'" width="'+s+'" height="'+s+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(I[n]||I.wrench)+"</svg>";}
  function e(v){return String(v==null?"":v).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");}
  function brandLockup(o){o=o||{};var id=o.subId?' id="'+e(o.subId)+'"':"";return'<a href="'+e(o.href||"/")+'" class="brand"><img src="/logo.jpg" alt="MECH" class="brand-logo" width="40" height="40" /><div><span>'+e(o.title||"MECH")+'</span><span class="brand-sub"'+id+">"+e(o.sub||"Workshop Marketplace BD")+"</span></div></a>";}
  function modalShell(t,b,c){return'<div class="v3-modal" role="dialog" aria-modal="true"><div class="v3-modal-head"><h3 style="margin:0;">'+e(t)+'</h3><button type="button" class="btn btn-secondary btn-xs" id="'+e(c||"v3ModalCloseBtn")+'">Close</button></div><div class="v3-modal-body">'+(b||"")+"</div></div>";}
  var tt=null;
  function toast(m,id){var el=document.getElementById(id||"toastBox")||document.getElementById("v3Toast");if(!el)return;el.textContent=String(m||"");el.classList.add("show");if(tt)clearTimeout(tt);tt=setTimeout(function(){el.classList.remove("show");},3200);}
  function quoteDiffHtml(p0,n0,v,fn){var p=Math.max(0,Math.round(Number(p0)||0)),n=Math.max(0,Math.round(Number(n0)||0)),d=n-p,fmt=fn||function(x){return"৳"+Math.max(0,Math.round(Number(x)||0)).toLocaleString("en-IN");},lbl=d>0?"+"+fmt(d)+" change":d<0?"-"+fmt(Math.abs(d))+" reduction":"Same total",cls=d>0?"diff-up":d<0?"diff-down":"diff-flat";return'<div class="quote-diff-strip"><div class="quote-diff-col"><span class="quote-diff-lbl">Previously approved</span><span class="quote-diff-val mono">'+fmt(p)+'</span></div><div class="quote-diff-arrow">'+ic("arrow-right",16)+'</div><div class="quote-diff-col"><span class="quote-diff-lbl">Proposed V'+v+'</span><span class="quote-diff-val mono strong">'+fmt(n)+'</span></div><span class="quote-diff-pill '+cls+' mono">'+lbl+"</span></div>";}
  function realDataBarChart(t,sub,rows){var v=(rows||[]).filter(function(r){return Number(r.value)>=0;}),tot=v.reduce(function(a,r){return a+Number(r.value||0);},0);if(!v.length||tot===0)return'<div class="card"><h3 class="card-title">'+e(t)+'</h3><p class="card-sub" style="margin-top:4px;">No real transactions recorded yet. Distribution bars appear automatically as live bookings come in.</p></div>';var mx=Math.max.apply(null,[1].concat(v.map(function(r){return Number(r.value||0);})));return'<div class="card"><div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:14px;"><div><h3 class="card-title" style="margin:0;">'+e(t)+"</h3>"+(sub?'<p class="card-sub" style="margin:2px 0 0;">'+e(sub)+"</p>":"")+'</div><span class="mono" style="font-size:12px;color:var(--muted);">Total: '+tot+'</span></div><div class="mech-bar-list">'+v.map(function(r){var pct=Math.round((Number(r.value||0)/mx)*100),sh=Math.round((Number(r.value||0)/tot)*100);return'<div class="mech-bar-row"><div class="mech-bar-head"><span>'+e(r.label)+'</span><span class="mono"><strong>'+r.value+'</strong> <span style="color:var(--muted);">('+sh+'%)</span></span></div><div class="mech-bar-track"><div class="mech-bar-fill" style="width:'+Math.max(r.value>0?4:0,pct)+"%;background:"+(r.color||"var(--mech-copper)")+';"></div></div></div>';}).join("")+"</div></div>";}
  var SK="mech_saved_workshops_v1",savedWorkshops={get:function(){try{var a=JSON.parse(localStorage.getItem(SK)||"[]");return Array.isArray(a)?a.map(Number).filter(Boolean):[];}catch(_){return[];}},has:function(id){return this.get().indexOf(Number(id))!==-1;},toggle:function(id){var n=Number(id),c=this.get(),ex=c.indexOf(n)!==-1;localStorage.setItem(SK,JSON.stringify(ex?c.filter(function(x){return x!==n;}):c.concat([n])));return!ex;}};
  var TK="mech_theme_v1",SUN='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',MOON='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
  function getTheme(){try{return localStorage.getItem(TK)==="dark"?"dark":"light";}catch(_){return"light";}}
  function applyTheme(t,save){var v=t==="dark"?"dark":"light";document.documentElement.setAttribute("data-theme",v);if(save!==false)try{localStorage.setItem(TK,v);}catch(_){}var btns=document.querySelectorAll("[data-theme-toggle]");for(var i=0;i<btns.length;i++){btns[i].innerHTML=(v==="dark"?SUN+'<span class="theme-lbl">Default</span>':MOON+'<span class="theme-lbl">Dark</span>');btns[i].setAttribute("aria-label",v==="dark"?"Switch to default light view":"Switch to dark view");btns[i].setAttribute("title",v==="dark"?"Default view":"Dark view");}}
  function toggleTheme(){applyTheme(getTheme()==="dark"?"light":"dark",true);}
  function injectThemeToggle(){var slot=document.getElementById("themeToggleSlot");if(!slot||slot.querySelector("[data-theme-toggle]"))return;var b=document.createElement("button");b.type="button";b.className="theme-switch-btn";b.dataset.themeToggle="1";b.setAttribute("data-i18n-skip","1");b.addEventListener("click",toggleTheme);slot.appendChild(b);applyTheme(getTheme(),false);}
  applyTheme(getTheme(),false);
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",injectThemeToggle);else injectThemeToggle();
  function otpKeycapsHtml(code,cap){var r=String(code||"").trim();if(!r)return"";var lbl=cap||"4-digit completion OTP";if(window.MECH_I18N&&window.MECH_I18N.t)lbl=window.MECH_I18N.t(lbl);return'<div class="mech-otp-block"><div class="mech-otp-caption">'+ic("lock",13)+" <span>"+e(lbl)+'</span></div><div class="mech-otp-rack" data-i18n-skip="1" aria-label="Completion code '+e(r)+'">'+r.split("").map(function(c){return'<kbd class="mech-otp-key">'+e(c)+"</kbd>";}).join("")+"</div></div>";}
  function starsHtml(score,size){var s=Math.max(0,Math.min(5,Number(score)||0)),full=Math.round(s),sz=size||13,out='<span class="mech-stars" role="img" aria-label="'+s.toFixed(1)+' out of 5 stars">';for(var i=1;i<=5;i++){var on=i<=full;out+='<svg class="mech-star'+(on?' is-filled':'')+'" width="'+sz+'" height="'+sz+'" viewBox="0 0 24 24" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';}return out+'</span>';}
  function loaderHtml(label){var txt=label||"Loading...";if(window.MECH_I18N&&window.MECH_I18N.t)txt=window.MECH_I18N.t(txt);return'<div class="mech-logo-loader" role="status" aria-live="polite"><div class="mech-loader-orbit"><span class="mech-loader-ring is-outer"></span><span class="mech-loader-ring is-inner"></span><img src="/logo.jpg" alt="MECH" class="mech-loader-img" width="44" height="44" /></div><span class="mech-loader-text">'+e(txt)+"</span></div>";}
  function showLoader(label){var el=document.getElementById("mechGlobalLoader");if(!el){el=document.createElement("div");el.id="mechGlobalLoader";el.className="mech-loader-overlay";document.body.appendChild(el);}el.innerHTML=loaderHtml(label);el.style.display="flex";}
  function hideLoader(){var el=document.getElementById("mechGlobalLoader");if(el)el.style.display="none";}
  window.MECH_UI={icon:ic,escHtml:e,brandLockup:brandLockup,modalShell:modalShell,toast:toast,quoteDiffHtml:quoteDiffHtml,realDataBarChart:realDataBarChart,otpKeycapsHtml:otpKeycapsHtml,starsHtml:starsHtml,loaderHtml:loaderHtml,showLoader:showLoader,hideLoader:hideLoader,savedWorkshops:savedWorkshops,getTheme:getTheme,setTheme:function(t){applyTheme(t,true);},toggleTheme:toggleTheme};
})();
