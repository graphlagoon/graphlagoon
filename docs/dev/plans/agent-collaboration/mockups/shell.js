/* Shared chrome of the mockups: icons, nav, case header, material, canvas art, strip tabs. */
const I={bot:'<rect x="4" y="8" width="16" height="12" rx="2"/><path d="M12 8V4M9 13v2M15 13v2"/>',no:'<path d="M6 6l12 12M18 6L6 18"/>',yes:'<path d="M5 13l4 4L19 7"/>',ask:'<path d="M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2M12 18h.01"/>',old:'<path d="M12 8v4l3 2"/><circle cx="12" cy="12" r="9"/>',work:'<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/>',msg:'<path d="M4 5h16v11H9l-5 4z"/>',doc:'<path d="M6 3h8l4 4v14H6z"/>',graph:'<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="9" r="2.5"/><circle cx="9" cy="18" r="2.5"/><path d="M8 7l8 1M7 8l1 8"/>',table:'<path d="M4 5h16v14H4zM4 10h16M10 5v14"/>',pin:'<path d="M9 4h6l-1 6 3 3H7l3-3zM12 13v7"/>',person:'<circle cx="12" cy="8" r="4"/><path d="M5 20c1-5 13-5 14 0"/>',flow:'<path d="M4 12h15M14 7l5 5-5 5"/>'};
const ic=n=>`<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`;
const OWNER={extractor:'you',reviewer:'you',tracer:'Bruno'};
const agent=(n,w=true)=>`<span class="agent">${ic('bot')}${n}${w?` <small>for ${OWNER[n]}</small>`:''}</span>`;
const TAG={dis:'no',ok:'yes',ask:'ask',old:'old',work:'work'};
const O=document.body.dataset;
const top_=`<nav class="top"><b style="color:var(--accent)">~</b><span>Contexts</span><span>Explorations</span><span>Investigations</span><span class="cur">Pass-through account 4471-0</span></nav>
<header class="case"><div class="row"><span class="muted">← Queue</span><span class="mono muted">#4f21ac</span><h1 class="nowrap">Pass-through account 4471-0</h1>
${O.closed!==undefined?'<span class="badge closed">Closed</span>':'<span class="badge">In analysis ▾</span><span class="badge due">analysis · 4 d</span>'}
<span class="right row">${O.modes||'<span class="btn">Dossier</span>'}${O.closed===undefined?'<span class="btn primary">Decide</span>':''}<span class="btn opt">Share · 1</span><span class="btn">…</span></span></div>
<div class="row muted opt"><span>Type</span><span class="pill">Mule account ▾</span><span>Assignee</span><span class="pill">ana.costa@example.com</span><span>Money enters and leaves within minutes; find where it goes.</span></div></header>`;
const it=(i,t,c,extra='',sel='')=>`<div class="it ${sel===c?'sel':''}">${ic(i)}<span class="t">${t}</span>${extra}<span class="code">${c}</span></div>`;
const old=`<span class="tag old" title="Based on an older version">${ic('old')}outdated</span>`;
const dis=`<span class="tag dis">${ic('no')}1</span>`;
const mat=sel=>`<aside class="mat"><div class="row"><span class="cap">Material</span><span class="right btn primary sm">+ Add</span></div>
<div class="box"><b>★ Brief</b><p class="muted">4471-0 receives 48,000.00 and forwards most of it within minutes…</p></div>
<div><b>Graphs</b> <span class="muted">2</span>${it('graph','Accounts','G1','',sel)}${it('graph','Money trace','G2','<span class="code">v2</span>',sel)}</div>
<div><b>Tables</b> <span class="muted">1</span>${it('table','Statement 4471-0','T1','<span class="code">v3</span>',sel)}</div>
<div><b>Documents</b> <span class="muted">1</span>${it('doc','Suspicion report','D1',O.closed===undefined&&O.plain===undefined?old:'',sel)}</div></aside>`;
const N=[[360,150,20,'4471-0','#0f766e'],[170,80,13,'Salary Ltd','#334155'],[150,230,13,'Pix in ×14','#334155'],[560,80,15,'88-1','#b45309'],[590,220,14,'Exchange K','#334155'],[420,300,11,'Refund 12 Mar','#64748b'],[730,140,11,'Card 5520','#64748b']];
const E=[[1,0],[2,0],[0,3],[0,4],[5,0],[3,6],[4,6]];
const canvas=`<div class="canvas"><svg class="g" viewBox="0 0 860 380" preserveAspectRatio="xMidYMid meet">${E.map(([a,b])=>`<line x1="${N[a][0]}" y1="${N[a][1]}" x2="${N[b][0]}" y2="${N[b][1]}" stroke="#94a3b8" stroke-width="2"/>`).join('')}<line x1="360" y1="150" x2="560" y2="80" stroke="#b45309" stroke-width="2" stroke-dasharray="6 5"/>${N.map(n=>`<circle cx="${n[0]}" cy="${n[1]}" r="${n[2]}" fill="${n[4]}"/><text x="${n[0]+n[2]+6}" y="${n[1]+5}" font-size="14" fill="#2c3e50">${n[3]}</text>`).join('')}</svg></div>`;
const cbar=`<div class="bar"><span class="pill on">Accounts</span><span class="pill">Money trace</span><span class="right row"><span class="btn sm">Filters</span><span class="btn sm">Layout</span><span class="btn sm">Look</span><span class="btn sm">Fit</span></span></div>`;
const tabs=on=>`<div class="tabs">${[['edges','Dated edges · 41'],['journal','Journal · 19'],['messages','Messages · 2 open'],['tasks','Tasks · 1'],['sugg','Suggestions · 1']].map(([k,l])=>`<span class="${k===on?'on':''}">${l}</span>`).join('')}<span class="right">${on?'▾':'▴'}</span></div>`;
const foot=`<footer><span>38 nodes</span><span>41 edges</span><span>2 sources</span><span class="right">${ic('bot')} 3 agents on this case</span></footer>`;
/* the summary: the same content in the three directions */
const needs=[
`<li class="need"><div class="row"><span class="tag dis">${ic('no')}Agents disagree</span></div><b>Are 88-1 and 4471-0 the same owner?</b><p>${agent('tracer')} says yes: same phone.<br>${agent('reviewer')} says no: different tax id.</p><div class="row"><span class="btn sm">Compare the two</span></div></li>`,
`<li class="need"><div class="row"><span class="tag ask">${ic('ask')}Question for you</span><span class="muted">12:41</span></div><p>${agent('extractor')} “Can the bank confirm the refund of 12 Mar?”</p><div class="row"><span class="btn sm">Reply</span></div></li>`,
`<li class="need"><div class="row"><span class="tag old">${ic('old')}Out of date</span></div><p><b>Suspicion report v1</b> still uses Money trace v1. The trace is now v2.</p><div class="row wrap"><span class="btn sm">See what changed</span><span class="btn sm">Ask an agent to redo</span></div></li>`];
const agents=`<li class="row" style="padding:4px 0">${agent('extractor')}<span class="right tag work">${ic('work')}working until 14:40</span></li><li class="muted" style="padding-left:18px">Get the owner file of 88-1</li><li class="row" style="padding:4px 0">${agent('tracer')}<span class="right muted">quiet since 12:20</span></li><li class="row" style="padding:4px 0">${agent('reviewer')}<span class="right muted">quiet since 12:34</span></li>`;
const since=[`<b>Statement 4471-0</b> v2 → v3 · adds the refund of 12 Mar<br><span class="muted">extractor, for you</span>`,`<b>Money trace</b> new, now v2 · 84% of the money reaches an exit<br><span class="muted">tracer, for Bruno</span>`,`<b>Suspicion report</b> new · v1<br><span class="muted">extractor, for you</span>`];
const back=`<span class="link">← Needs you · 3</span>`,openq=`<span class="tag ask">${ic('ask')}1 open question</span>`;
