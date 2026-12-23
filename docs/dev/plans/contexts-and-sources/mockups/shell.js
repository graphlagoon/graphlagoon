/* Shared chrome of the mockups. */
const I={api:'<path d="M4 12h16M14 6l6 6-6 6"/><circle cx="4" cy="12" r="1.5"/>',topic:'<path d="M4 7h10M4 12h16M4 17h7"/><circle cx="18" cy="7" r="1.5"/><circle cx="15" cy="17" r="1.5"/>',db:'<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 4 14 4 14 0V6M5 12c0 4 14 4 14 0"/>',code:'<path d="M8 7l-5 5 5 5M16 7l5 5-5 5"/>',table:'<path d="M4 5h16v14H4zM4 10h16M10 5v14"/>',ok:'<path d="M5 13l4 4L19 7"/>',no:'<path d="M6 6l12 12M18 6L6 18"/>',old:'<path d="M12 8v4l3 2"/><circle cx="12" cy="12" r="9"/>',bot:'<rect x="4" y="8" width="16" height="12" rx="2"/><path d="M12 8V4M9 13v2M15 13v2"/>',find:'<circle cx="11" cy="11" r="6"/><path d="M16 16l5 5"/>',play:'<path d="M7 5l12 7-12 7z"/>'};
const ic=n=>`<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`;
const nav=`<nav class="top"><b style="color:var(--accent)">~</b><b style="color:var(--accent)">Contexts</b><span>Explorations</span><span>Investigations</span><span class="cur">No current case</span></nav>`;
const tag=(k,i,t)=>`<span class="tag ${k}">${ic(i)}${t}</span>`;
const head=(on)=>`<div class="row"><span class="muted">← Contexts</span><h1 class="nowrap">Payments 2026</h1><span class="pill">Shared with 2 groups</span><span class="right row"><span class="btn">Share</span><span class="btn primary">Open graph</span></span></div>
<div class="pt">${['Overview','Graph','Sources · 4','Case settings','Look','What agents see'].map(t=>`<span class="${t.startsWith(on)?'on':''}">${t}</span>`).join('')}</div>`;
const show=h=>document.body.innerHTML=nav+`<main>${h}</main>`;
const f=(l,v,h='')=>`<label class="f"><span>${l}</span><span class="v">${v}</span>${h?`<span class="muted" style="font-weight:400">${h}</span>`:''}</label>`;
