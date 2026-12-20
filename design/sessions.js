// The session's native tool, not the model provider. Keep its name in text.
const toolMarks = {
  Pi: '<path fill="var(--pi)" d="M2 2h15v10h5v10h-5V12h-5V7H7v5h5v5H7v5H2z"/>',
  'Claude Code': '<path stroke="var(--claude)" stroke-width="2.25" stroke-linecap="round" d="M2 11.8l10 .2-8.6 5M5 5.7l7 6.3-4.2-10M13.8 2.2 12 12l6-7.9M21.6 9.7 12 12l9.2 1.25M19.2 19.1 12 12l4.1 9.6M11.4 21.5 12 12l-5.1 8.3"/>',
  Codex: '<path fill="url(#codex-blue)" d="M14.4 3a5.6 5.6 0 0 1 6.7 6.7 5.6 5.6 0 0 1-2.5 9.1 5.6 5.6 0 0 1-9 2.3 5.6 5.6 0 0 1-6.7-6.7 5.6 5.6 0 0 1 2.5-9.1A5.6 5.6 0 0 1 14.4 3Z"/><path stroke="white" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" d="m7.4 9 2.1 3-2.1 3m5 0h4.4"/>'
};
const toolIcon = tool => `<svg class="tool-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true">${toolMarks[tool]}</svg>`;

(() => {
  const host = document.querySelector('#sessions');
  const sheet = document.querySelector('#sheet');
  const notice = document.querySelector('#notice');
  const snapshot = {};
  let focus = 1, timer;
  const rows = [];
  const moment=(end,bin)=>new Date((end+(bin-96)*900)*1000);
  const clock=(end,bin)=>moment(end,bin).toTimeString().slice(0,5);
  const day=(end,bin)=>{
    const at=moment(end,bin);
    return at.toLocaleDateString('en-US',{month:'short',day:'numeric',year:at.getFullYear()===new Date().getFullYear()?undefined:'numeric'});
  };
  const get = n => rows[n-1];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  function* fields(r) {
    yield ['Session', r.title];
    yield ['Tool', r.tool];
    yield ['Directory', r.cwd];
    yield ['Session ID', r.id];
    yield ['Saved summary', r.savedSummary];
    yield ['Last event', r.event];
    yield ['Command', r.command];
    yield ['Presence', r.open?'Detected open':r.roster?'Not detected':'Presence unavailable'];
    yield ['Last activity', r.activityAt];
    yield ['Started', r.started];
    yield ['Last user', r.user];
    yield ['Last agent', r.agent];
    if(r.brief) {
      const b=r.brief;
      yield ['Model summary', [b.title,b.summary,b.detail,b.next,b.reference].join(' ')];
    }
    for(const [role,text] of r.excerpts) yield [role==='U'?'User excerpt':'Agent excerpt',text];
  }
  const index = r=>Array.from(fields(r),([,value])=>value).join('\n').toLowerCase();
  const search = new Map();
  const trashed = new Set();
  const matches = (r,terms)=>!trashed.has(r.n)&&terms.every(term=>search.get(r).includes(term));
  const words = value=>value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  function highlight(text,terms) {
    if(!terms.length)return esc(text);
    const lower=text.toLowerCase(), hits=[];
    for(const term of terms) {
      for(let i=lower.indexOf(term);i>=0;i=lower.indexOf(term,i+term.length))hits.push([i,i+term.length]);
    }
    hits.sort((a,b)=>a[0]-b[0]);
    let html='',from=0;
    for(const [start,end] of hits) {
      if(end<=from)continue;
      const at=Math.max(from,start);
      html+=esc(text.slice(from,at))+'<mark>'+esc(text.slice(at,end))+'</mark>';
      from=end;
    }
    return html+esc(text.slice(from));
  }
  function hit(r,terms) {
    for(const [label,text] of fields(r)) {
      const lower=text.toLowerCase();
      for(const term of terms) {
        const at=lower.indexOf(term);
        if(at<0)continue;
        const start=Math.max(0,at-48), end=at+term.length+112;
        return [label,(start?'…':'')+text.slice(start,end)+(end<text.length?'…':'')];
      }
    }
    return [r.source,r.preview];
  }
  function plain(html) {
    if(!html)return '';
    const doc=document.createElement('template');
    doc.innerHTML=html;
    for(const h of doc.content.querySelectorAll('h1,h2,h3,h4,h5,h6'))h.append(' · ');
    return doc.content.textContent.trim().replace(/\s+/g,' ');
  }
  async function more() {
    const page=await window.webkit.messageHandlers.recent.postMessage('next');
    snapshot.captured=page.captured;
    snapshot.model=page.model;
    snapshot.more=page.more;
    for(const r of page.rows) {
      r.savedSummary=plain(r.savedHtml);
      r.source=r.savedSummary ? 'Saved summary' :
        r.first ? 'First user excerpt' : r.latest.length ? 'Agent excerpt' : 'Last activity';
      r.preview=plain(r.openingHtml)||r.first||r.latest[0]?.text||r.event;
      r.following=r.savedSummary ? r.latest : r.latest.filter(m=>m.role==='User' ? r.users>1 : r.first);
      rows.push(r);
      search.set(r,index(r));
    }
  }
  const human = n => n.toLocaleString('en-US');
  const presence = r => `<span class="presence ${r.open?'detected':''}">${r.open?'Detected open':r.roster?'Not detected':'Presence unavailable'}</span>`;
  function modelSummary(r, expanded=false) {
    const b=r.brief;
    if(!b)return '';
    const more=!expanded && (b.detail || b.reference);
    return `<section class="model-summary">
      <div>Model summary · ${esc(b.model)} · ${esc(b.generated)}${b.cached?' · cached':''}
        ${more?`<button data-brief="${r.n}">Read more</button>`:''}</div>
      <strong>${esc(b.title)}</strong><p>${esc(b.summary)}</p>
      ${expanded && b.detail?`<p>${esc(b.detail)}</p>`:''}
      ${b.next?`<p><b>Next</b> &nbsp;${esc(b.next)}</p>`:''}
      ${expanded && b.reference?`<p><b>Reference</b> &nbsp;<code>${esc(b.reference)}</code></p>`:''}
    </section>`;
  }
  async function generate(r) {
    if(r.pending || r.brief || !snapshot.model)return;
    const update=()=>host.dispatchEvent(new CustomEvent('summary',{detail:r}));
    r.pending=true;
    r.failure='';
    update();
    try {
      const result=await window.webkit.messageHandlers.summary.postMessage(r.n);
      if(result.error)throw new Error(result.error);
      r.brief=result;
      search.set(r,index(r));
    } catch(e) {
      r.failure=e.message || String(e);
    } finally {
      r.pending=false;
      update();
    }
  }
  function flash(message) {
    clearTimeout(timer);
    notice.textContent = message;
    notice.classList.add('show');
    timer = setTimeout(() => notice.classList.remove('show'), 1650);
  }
  async function copyCommand(n) {
    try {
      if(await window.webkit.messageHandlers.copy.postMessage(n)) {
        flash('Command copied');
        return;
      }
    } catch {}
    flash('Couldn’t copy. Select the command and press ⌘C.');
  }
  function show(title, body, footer='', controls='') {
    sheet.innerHTML = `<header><h2 id="sheet-title">${esc(title)}</h2><button class="dismiss" aria-label="Close" data-close autofocus>×</button></header>
      ${controls}<div class="paper">${body}</div>${footer ? `<footer>${footer}</footer>`:''}`;
    if (!sheet.open) sheet.showModal();
    sheet.querySelector('.paper').scrollTop=0;
    sheet.append(notice);
  }
  const command = r => `<div class="cmd"><code>${esc(r.command)}</code><button data-copy="${r.n}" aria-label="Copy command for ${esc(r.title)}">Copy command</button></div>`;
  const record = r => `<dl class="record">${[
    ['Working directory',r.cwd],['Session ID',r.id],['Started',r.started],['Last activity',r.activityAt],['Last user message',r.user],['Last agent activity',r.agent],
    ['Last event',r.event],['Messages',`${human(r.users)} user · ${human(r.agents)} agent · ${human(r.count)} total`]
  ].map(([key,val],i)=>`<dt>${key}</dt><dd>${i<2?`<code>${esc(val)}</code>`:esc(val)}</dd>`).join('')}</dl>`;
  function excerpts(r, includeFirst=true) {
    const first=includeFirst && r.users>1 ? `<h3>First user excerpt</h3><p>${esc(r.first)}</p>` : '';
    return first + r.latest.map(m=>`<h3>Last ${m.role.toLowerCase()} excerpt · ${esc(m.at)}</h3><p>${esc(m.text)}</p>`).join('') ||
      `<p>No message text recorded. Last activity: ${esc(r.event)}</p>`;
  }
  function saved(r) {
    return `<h3>${esc(r.tool)} · saved ${esc(r.savedAt)}</h3>
      <p class="dim">This summary was saved during the conversation. It may be AI-written and out of date.</p>
      <article class="saved-text">${r.savedHtml}</article>`;
  }
  function story(r) {
    if(!r.savedSummary) return excerpts(r);
    return `<div class="saved-preview"><h3>${esc(r.source)} · ${esc(r.savedAt)}</h3><div class="saved-opening">${r.openingHtml}</div>
      <button data-summary>Read full saved summary</button></div>${excerpts(r,false)}`;
  }
  function inspect(n, tab='read') {
    const r = get(n);
    if(!r)return;
    const tabs = [['read','Read']];
    if(r.savedSummary) tabs.push(['summary','Saved summary']);
    if(r.brief) tabs.push(['model','Model summary']);
    tabs.push(['messages','Messages'],['info','Session info']);
    const earlier = r.prompts.slice(1,-1);
    let body;
    if(tab==='summary') body=saved(r);
    else if(tab==='model') body=modelSummary(r,true);
    else if(tab==='info') body=record(r);
    else if(tab==='messages') {
      body=excerpts(r);
      if(earlier.length) body+='<h3>Earlier user excerpts · sampled</h3>'+earlier.map(([stamp,text])=>
        `<p><time class="dim">${esc(stamp)}</time><br>${esc(text)}</p>`).join('');
    } else body=story(r);
    sheet.dataset.row=n;
    show(r.title, `<div class="text">${body}</div>`, command(r), `<div class="sheet-meta"><span>${toolIcon(r.tool)}${esc(r.tool)} · ${esc(r.day)} ${esc(r.last)}</span> ${presence(r)}</div>
      <div class="segments">${tabs.map(([key,label])=>`<button data-tab="${key}" aria-pressed="${tab===key}">${label}</button>`).join('')}</div>`);
  }
  window.pickupHelp=executable=>{
    if(document.querySelector('dialog[open]'))return;
    show('Pickup Help',`<p>Click a row or press Return to expand its excerpts. Details opens the reader. Search with ⌘F or /, or jump with ⌘K. Recent loads 10 sessions first, then up to 100 automatically. Both search fields can continue beyond 100. Clear the query to stop that search. Search covers names, paths, IDs, saved summaries and message excerpts.</p>
      <h3>History and presence</h3>
      <p>Times are local. Activity bars count messages in 15-minute intervals. Click an interval to see which sessions overlapped. Click the time again to clear it.</p>
      <p>Detected open means the session ID was present when Pickup checked. A missing match does not mean the session is closed. Refresh with ⌘R.</p>
      <h3>Delete a session</h3>
      <p>Close the conversation in its original app, refresh, then expand the row and choose Delete session. Confirm to move only its local transcript to Trash. Undo in the footer restores it before the next refresh or window close. Pickup won’t overwrite a replacement file.</p>
      <h3>Saved and generated summaries</h3>
      <p>Browsing is local. Saved summaries come from Pi, Codex or Claude Code compactions. They may be AI-written and out of date. User and agent identify transcript roles.</p>
      <p>Pickup caches parsed metadata, activity, masked excerpts and saved summaries on this Mac. They can still contain sensitive text. Refresh checks for changed files and live sessions again.</p>
      <p>Only Add model summary sends that session’s sampled text and saved opening to ${esc(snapshot.model || 'the model configured in Pi')}. Pickup uses Pi’s credentials and caches the result locally.</p>
      <h3>Local agents (MCP)</h3>
      <p>To let an agent list, search and read sessions, add this stdio server to its MCP settings. Only connect trusted clients. They can read private text and paths across projects and may send them to a model. Pickup doesn’t run commands or generate summaries through MCP.</p>
      <pre class="mcp-config">${esc(JSON.stringify({mcpServers:{pickup:{command:executable,args:['--mcp']}}},null,2))}</pre>`);
  };
  sheet.onclose=()=>{document.body.append(notice); delete sheet.dataset.row;};
  sheet.onclick=e=>{
    if(e.target===sheet) {
      const rect=sheet.getBoundingClientRect();
      if(e.clientX<rect.left || e.clientX>rect.right || e.clientY<rect.top || e.clientY>rect.bottom)sheet.close();
    }
    const button=e.target.closest('button');
    if(!button)return;
    const d=button.dataset;
    if('close' in d)sheet.close();
    else if(d.copy)copyCommand(+d.copy);
    else if(d.tab || 'summary' in d) {
      const tab=d.tab||'summary';
      inspect(+sheet.dataset.row,tab);
      sheet.querySelector(`[data-tab="${tab}"]`).focus({preventScroll:true});
    }
  };

  const icon = path => `<svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
  const copyIcon=icon('M7 7h10v11H7ZM3 13V2h10');
  const searchIcon=icon('M14 8.5a5.5 5.5 0 1 1-11 0 5.5 5.5 0 1 1 11 0Zm-1.5 4 5 5');
  const state={presence:'all',bin:null,end:null};
  const opened=new Set();
  function sessions() {
    const q=s=>host.querySelector(s);
    const bins=96;
    const stamp=i=>clock(state.end||rows[0].end,i);
    const date=i=>day(state.end||rows[0].end,i);
    let shown=[], cursor=null, terms=[], browseSize=rows.length, peak=1;
    let loading=false, failed=false, scanTimer, switchQuery=false;
    q('header').insertAdjacentHTML('beforeend',`
        <div class="ov-search">${searchIcon}<input type="text" autocomplete="off" autocorrect="off" spellcheck="false" aria-label="Search sessions" placeholder="Search sessions, paths, IDs and excerpts">
          <kbd>/</kbd><button data-clear-search aria-label="Clear search" hidden>×</button></div>
        <nav aria-label="Presence at capture">${[['all','All'],['open','Open'],['missing','Not detected']].map(([key,label])=>`<button data-filter="${key}">${label} <span></span></button>`).join('')}</nav>
        <button class="ov-switch" title="Switch session (⌘K)"><kbd>⌘ K</kbd> Switch session</button>
        <button class="ov-refresh" aria-label="Refresh sessions" title="Refresh sessions (⌘R) · As of ${esc(snapshot.captured)}">${icon('M16.5 8a7 7 0 1 0 .1 4M17 3v5h-5')}</button>
    `);
    q('.finding').outerHTML=`
      <div class="ov-head ov-grid">
        <div class="ov-heading">Recent <span></span></div>
        <span>Presence</span><span>Last active ↓</span><span class="ov-number">Messages</span>
        <div class="ov-scale"><div class="ov-ruler" tabindex="0" role="slider" aria-label="Activity, in 15-minute intervals, local time" aria-valuemin="0" aria-valuemax="${bins-1}"><span>Activity</span><span>24 h</span></div><button class="ov-pinned" hidden></button></div>
        <button class="ov-fold"></button>
      </div>
      <div class="ov-query" role="status" hidden></div>
      <div class="ov-scroll"><div class="ov-table"></div></div>
      <footer><b class="ov-count"></b><div class="ov-undo" role="status" hidden><span></span><button data-undo>Undo</button></div><div class="ov-keys"><span><kbd>↑</kbd> <kbd>↓</kbd> Browse</span><span><kbd>↵</kbd> Expand / collapse</span><span><kbd>⇧ ↵</kbd> Details</span><span><kbd>/</kbd> Search</span></div>
        <span class="ov-captured">As of ${esc(snapshot.captured)}</span><button class="ov-more">Show 10 older ↓</button></footer>`;
    const input=q('.ov-search input'), table=q('.ov-table'), fold=q('.ov-fold');
    const ruler=q('.ov-ruler'), timeButton=q('.ov-pinned'), query=q('.ov-query');
    const olderButton=q('.ov-more'), scroll=q('.ov-scroll'), undo=q('.ov-undo');
    let changingFile=false;
    const accepts=(r,group)=>group==='all'||(group==='open'?r.open:r.roster&&!r.open);
    const mark=text=>highlight(text,terms);
    function messages(r) {
      if(!r.following.length) return '';
      return `<div class="ov-latest">${r.following.map(m=>`
        <div class="ov-message"><b>${m.role}</b><time>${esc(m.at)}</time><span>${mark(m.text)}</span></div>`).join('')}</div>`;
    }
    function actions(r) {
      const reason=r.open?'Close this session and refresh to delete it.':
        !r.canTrash?'Linked or changed transcript. Refresh to check again.':r.pending?'Wait for the summary to finish.':'';
      return `<div class="ov-actions">
        ${r.brief?'':`<button class="ov-model${r.pending?' pending':''}" data-generate="${r.n}" ${r.pending||!snapshot.model?'disabled':''}
          aria-label="${r.pending?'Generating model summary':'Add model summary'} for ${esc(r.title)}"
          title="Send this session’s excerpts and saved opening to ${esc(snapshot.model || 'the model configured in Pi')}">${r.pending?'Generating…':r.failure?'Retry summary':'Add model summary'}</button>`}
        <button class="ov-details" data-details="${r.n}" aria-label="Details for ${esc(r.title)}">Details</button>
      </div>
      ${r.failure?`<p class="ov-error" role="alert">${esc(r.failure)}</p>`:''}
      ${r.brief?'':`<span class="ov-provider">${snapshot.model?'Via '+esc(snapshot.model):'No default model set in Pi'}</span>`}
      <div class="ov-removal"><button data-trash="${r.n}" ${reason?'disabled':''} aria-label="Delete session: ${esc(r.title)}">
        ${icon('M3 5h14M8 5V2h4v3M5 5l1 12h8l1-12M8.5 8v6M11.5 8v6')}Delete session…</button>
        ${reason?`<span>${reason}</span>`:''}</div>`;
    }
    function copy(r) {
      return `<button class="ov-copy" data-copy="${r.n}" title="${esc(r.command)}" aria-label="Copy command for ${esc(r.title)}">${copyIcon}Copy command</button>`;
    }
    function expanded(r) {
      const facts=[['Started',r.started],['Last activity',r.activityAt],['Last user',r.user],['Last agent',r.agent],
        ['Messages',human(r.count)],['User',human(r.users)],['Agent',human(r.agents)]];
      const source=r.savedSummary
        ? `<div class="ov-source">Saved summary · ${esc(r.savedAt)}</div><div class="ov-story saved-opening">${r.openingHtml}</div>`
        : `<div class="ov-source">${r.source}</div><div class="ov-story">${mark(r.preview)}</div>`;
      return `<div class="ov-sheet">
        <div class="ov-content">
          <dl class="ov-ident"><dt>Directory</dt><dd><code>${mark(r.cwd)}</code></dd>
            <dt>Session ID</dt><dd><code>${mark(r.id)}</code></dd></dl>
          ${source}${modelSummary(r)}${messages(r)}
        </div>
        <aside class="ov-aside">
          <dl>${facts.map(([label,value])=>`<dt>${label}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
          ${r.event==='reply'||r.event==='request'?'':`<div class="ov-event">Last event · ${esc(r.event)}</div>`}
          ${actions(r)}
        </aside>
        <div class="ov-launch"><span aria-hidden="true">&gt;_</span>
          ${r.exists?'':'<strong>Directory missing</strong>'}<code>${mark(r.command)}</code>
        </div></div>`;
    }
    function preview(r) {
      const [label,text]=terms.length?hit(r,terms):r.brief?['Model summary',r.brief.summary]:[r.source,r.preview];
      return `<div class="ov-peek"><b>${esc(label)}</b><span>${mark(text)}</span></div>`;
    }
    function line(r) {
      const open=opened.has(r.n);
      const bars=r.activity.map((v,i)=>{
        if(!v)return '';
        const h=Math.min(25,Math.round(4+21*Math.log1p(v)/Math.log1p(peak)));
        return `M${i*4} 25v-${h}h3v${h}z`;
      }).join('');
      return `<article class="ov-line${open?' expanded':''}${cursor===r.n?' ov-cursor':''}" data-id="${r.n}" style="--thread:var(--lane-${(r.n-1)%10})">
        <div class="ov-row ov-grid">
          <button class="ov-name" data-expand="${r.n}" aria-expanded="${open}" title="${esc(r.cwd)}"
            aria-controls="inline-${r.n}">
            ${icon('m7 4 6 6-6 6')}<span class="ov-title">${toolIcon(r.tool)}
              <b>${mark(r.title)}</b><small>${mark(r.tool)} · ${mark(r.id.slice(0,8))}</small>
            </span>
          </button>
          ${presence(r)}<time title="${esc(r.activityAt)}">${esc(r.activityAt.slice(-8))}</time>
          <div class="ov-number" title="${human(r.users)} user · ${human(r.agents)} agent">${human(r.count)}</div>
          <div class="ov-lane" data-end="${r.end}" aria-hidden="true"><svg viewBox="0 0 384 25" preserveAspectRatio="none"><path d="${bars}"/></svg></div>
          ${copy(r)}${preview(r)}
        </div>
        <div class="ov-reveal" id="inline-${r.n}" ${open?'':'inert'}><div>${open?expanded(r):''}</div></div>
      </article>`;
    }
    function dated(r,i) {
      const heading=!i||shown[i-1].day!==r.day?`<div class="ov-day">${esc(r.day)}</div>`:'';
      return heading+line(r);
    }
    function updateFold() {
      fold.hidden=!shown.length;
      const any=shown.some(r=>opened.has(r.n));
      fold.innerHTML=any?icon('M5 8l5-5 5 5M5 17l5-5 5 5')+'Collapse all':icon('M5 3l5 5 5-5M5 12l5 5 5-5')+'Expand all';
    }
    function updateLine(n) {
      const el=q(`[data-id="${n}"]`);
      if(!el)return;
      const active=el.contains(document.activeElement);
      el.outerHTML=line(get(n));
      if(active)q(`[data-expand="${n}"]`).focus({preventScroll:true});
    }
    function disclose(el,open,animate) {
      const n=+el.dataset.id;
      if(open===opened.has(n))return;
      const panel=el.querySelector('.ov-reveal'), button=el.querySelector('.ov-name');
      if(open) {
        opened.add(n);
        if(!panel.firstElementChild.childElementCount)panel.firstElementChild.innerHTML=expanded(get(n));
      } else {
        opened.delete(n);
        if(panel.contains(document.activeElement))button.focus({preventScroll:true});
      }
      panel.inert=!open;
      button.setAttribute('aria-expanded',String(open));
      el.classList.toggle('ov-animate',animate);
      el.classList.toggle('expanded',open);
    }
    function toggle(n,animate=false) {
      focus=n;
      disclose(q(`[data-id="${n}"]`),!opened.has(n),animate);
      updateFold();
    }
    async function changeFile(n,restore=false) {
      if(changingFile)return;
      const r=get(n);
      if(!r?.canTrash||r.pending||trashed.has(n)!==restore)return;
      changingFile=true;
      try {
        const handler=window.webkit.messageHandlers[restore?'restore':'trash'];
        if(!await handler.postMessage(n))return;
        const pos=shown.indexOf(r);
        if(restore)trashed.delete(n);else trashed.add(n);
        const last=get(Array.from(trashed).at(-1));
        undo.hidden=!last;
        q('.ov-keys').hidden=!!last;
        undo.querySelector('span').textContent=last?`${last.title} · ${last.id.slice(0,8)} moved to Trash`:'';
        cursor=null;
        draw();
        const next=restore?r:shown[Math.min(pos,shown.length-1)];
        if(next&&shown.includes(next)) {
          move(next.n);
          q(`[data-expand="${next.n}"]`).focus({preventScroll:true});
        } else input.focus();
        if(restore)flash('Session restored');
      } catch(error) {
        show(restore?'Couldn’t restore session':'Couldn’t delete session',`<p>${esc(error.message||String(error))}</p>`);
      } finally {
        changingFile=false;
      }
    }

    // Browsing and both search fields share one fixed-cutoff iterator. Only
    // manual paging or a switcher jump extends the browse list past 100.
    const autoLimit=100;
    const warming=()=>!failed&&snapshot.more&&rows.length<autoLimit;
    let examined=0, found=[], stopped=false;
    window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(scanTimer);});
    function draw(append=false) {
      const limit=terms.length?rows.length:browseSize;
      if(!append){found=[];examined=0;}
      for(;examined<limit;examined++){
        const r=rows[examined];
        if((state.bin===null||(r.end===state.end&&r.activity[state.bin]))&&matches(r,terms))found.push(r);
      }
      const before=append?shown.length:0;
      shown=found.filter(r=>accepts(r,state.presence));
      for(const b of host.querySelectorAll('[data-filter]')) {
        b.setAttribute('aria-pressed',b.dataset.filter===state.presence);
        b.querySelector('span').textContent=found.filter(r=>accepts(r,b.dataset.filter)).length;
      }
      const total=limit-Array.from(trashed).filter(n=>n<=limit).length;
      const pending=terms.length&&snapshot.more&&!failed;
      query.hidden=!terms.length;
      query.textContent=`${shown.length} ${shown.length===1?'match':'matches'} · ${total} sessions searched${pending?' · Searching older sessions…':failed?' · Search interrupted. Refresh with ⌘R.':''}`;
      q('.ov-heading span').textContent='· '+shown.length;
      q('.ov-count').textContent=`${shown.length} of ${total} sessions`;
      olderButton.hidden=!!terms.length||(!snapshot.more&&browseSize===rows.length);
      olderButton.disabled=loading||warming();
      olderButton.textContent=olderButton.disabled?'Loading older sessions…':failed?'Retry loading older sessions':'Show 10 older ↓';
      if(!shown.length) {
        table.innerHTML=!total&&!terms.length?'<div class="ov-empty">No sessions left in this view.</div>':
          pending?'<div class="ov-empty">Searching local history…</div>':
          `<div class="ov-empty">${failed?'Couldn’t finish reading history.':'No conversations match.'} <button data-clear>Clear filters</button></div>`;
      } else if(!before) {
        peak=shown.reduce((v,r)=>Math.max(v,...r.activity),1);
        table.innerHTML=shown.map(dated).join('');
      } else if(before<shown.length) {
        table.insertAdjacentHTML('beforeend',shown.slice(before).map((r,i)=>dated(r,before+i)).join(''));
      }
      if(shown.length&&!shown.includes(get(focus)))focus=shown[0].n;
      updateFold();
      if(state.bin!==null||timeButton.classList.contains('is-pinned'))probe(state.bin);
    }
    function schedule(delay=250) {
      clearTimeout(scanTimer);
      if(stopped||loading||failed||!snapshot.more)return;
      if(warming()||switchQuery||terms.length)scanTimer=setTimeout(()=>load(false),warming()?30:delay);
    }
    async function load(manual) {
      if(stopped||loading)return;
      loading=true;
      failed=false;
      const before=browseSize;
      olderButton.disabled=true;
      if(manual)olderButton.textContent='Reading history…';
      try {
        if(!manual||browseSize===rows.length)await more();
        if(manual)browseSize=Math.min(rows.length,browseSize+10);
        else browseSize=Math.max(browseSize,Math.min(rows.length,autoLimit));
      } catch(error) {
        failed=true;
        flash('Couldn’t read older sessions. Refresh with ⌘R.');
      } finally {
        loading=false;
      }
      if(stopped)return;
      draw(true);
      const jump=document.querySelector('#jump');
      if(jump.open)jump.dispatchEvent(new Event('historypage'));
      if(manual&&!terms.length) {
        const first=shown.find(r=>r.n>before);
        if(first)move(first.n,'start');
      }
      schedule(30);
    }
    function windowAt(lane) {
      if(lane.dataset.end)return +lane.dataset.end;
      const {top,bottom}=scroll.getBoundingClientRect();
      const visible=Array.from(table.querySelectorAll('.ov-line')).find(row=>{
        const box=row.getBoundingClientRect();
        return box.bottom>top+ruler.offsetHeight+30 && box.top<bottom;
      });
      return Number(visible?.querySelector('.ov-lane').dataset.end)||shown[0]?.end||rows[0].end;
    }
    function probe(i,end=state.end||rows[0].end) {
      if(state.bin!==null && (state.bin!==i || state.end!==end))return;
      state.end=end;
      const value=i??0;
      ruler.setAttribute('aria-valuenow',value);
      ruler.setAttribute('aria-valuetext',`${date(value)} ${stamp(value)}`);
      host.classList.toggle('ov-probe',i!==null);
      for(const lane of table.querySelectorAll('.ov-lane'))lane.classList.toggle('ov-aligned',Number(lane.dataset.end)===end);
      timeButton.hidden=i===null;
      timeButton.classList.toggle('is-pinned',i!==null && state.bin===i);
      if(i===null)return;
      host.style.setProperty('--head',`${(i+.5)*100/bins}%`);
      const count=shown.filter(r=>r.end===end&&r.activity[i]).length;
      timeButton.textContent=`${date(i)} · ${stamp(i)}–${stamp(i+1)} · ${count} active${state.bin===i?'  ×':''}`;
      timeButton.title=state.bin===i?'Clear time filter':'Filter to this time';
    }
    function pin(bin,end=state.end||rows[0].end) {
      state.bin=bin===state.bin&&end===state.end?null:bin;
      state.end=end;
      draw();
    }
    function move(n,block='nearest') {
      table.querySelector('.ov-cursor')?.classList.remove('ov-cursor');
      const el=q(`[data-id="${n}"]`);
      if(!el) return;
      cursor=focus=n;
      el.classList.add('ov-cursor');
      el.querySelector('.ov-row').scrollIntoView({block});
    }
    window.findSessions=()=>{
      if(document.querySelector('dialog[open]'))return;
      input.focus();
      input.select();
    };
    window.switchSession=()=>{
      if(changingFile||document.querySelector('dialog[open]'))return;
      window.openSwitcher(rows, {esc,words,matches,highlight,hit,
        pending:()=>snapshot.more&&!failed, failed:()=>failed,
        query:active=>{switchQuery=active;schedule();}
      },focus,n=>{
        if(!shown.includes(get(n))) {
          browseSize=Math.max(browseSize,Math.min(rows.length,Math.ceil(n/10)*10));
          reset();
        }
        move(n,'start');
        q(`[data-expand="${n}"]`).focus({preventScroll:true});
      });
    };
    function reset() {
      state.bin=null;state.presence='all';
      input.value='';input.oninput();input.focus();
    }
    function binAt(e) {
      const rect=e.target.closest('.ov-lane,.ov-ruler').getBoundingClientRect();
      return Math.min(bins-1,Math.max(0,Math.floor((e.clientX-rect.left)*bins/rect.width)));
    }
    input.oninput=()=>{
      terms=words(input.value);
      q('[data-clear-search]').hidden=!input.value;
      q('.ov-search kbd').hidden=!!input.value;
      cursor=null;
      draw();
      scroll.scrollTop=0;
      focus=shown[0]?.n??1;
      schedule();
    };
    table.onfocusin=e=>{
      const row=e.target.closest('.ov-line');
      if(row)focus=+row.dataset.id;
    };
    let hovering=false;
    host.onpointermove=e=>{
      const lane=e.target.closest('.ov-lane,.ov-ruler');
      if(lane) {hovering=true;probe(binAt(e),windowAt(lane));}
      else if(hovering&&!e.target.closest('.ov-pinned')) {hovering=false;probe(state.bin);}
    };
    host.onpointerleave=()=>{hovering=false;probe(state.bin);};
    ruler.onkeydown=e=>{
      if(!['ArrowRight','ArrowLeft','Enter',' '].includes(e.key))return;
      e.preventDefault();e.stopPropagation();
      const i=+ruler.getAttribute('aria-valuenow');
      if(e.key==='Enter'||e.key===' ') pin(i,windowAt(ruler));
      else probe(Math.max(0,Math.min(bins-1,i+(e.key==='ArrowRight'?1:-1))),windowAt(ruler));
    };
    ruler.onblur=()=>probe(state.bin);
    host.onclick=e=>{
      if(changingFile)return;
      const lane=e.target.closest('.ov-lane,.ov-ruler');
      if(lane) {pin(binAt(e),windowAt(lane));return;}
      const row=e.target.closest('.ov-row');
      const b=e.target.closest('button');
      if(row&&!b){toggle(+row.parentElement.dataset.id,true);return;}
      if(!b)return;
      const d=b.dataset;
      if(d.expand)toggle(+d.expand,e.detail>0);
      else if(d.trash)changeFile(+d.trash);
      else if('undo' in d)changeFile(Array.from(trashed).at(-1),true);
      else if(b===fold) {
        const close=shown.some(r=>opened.has(r.n));
        for(const el of table.querySelectorAll('.ov-line'))disclose(el,!close,e.detail>0);
        updateFold();
      }
      else if('clearSearch' in d){input.value='';input.oninput();input.focus();}
      else if(d.brief)inspect(+d.brief,'model');
      else if(d.details)inspect(+d.details,'info');
      else if(b.classList.contains('ov-refresh'))window.webkit.messageHandlers.refresh.postMessage(null);
      else if(b.classList.contains('ov-switch'))window.switchSession();
      else if(d.generate)generate(get(+d.generate));
      else if(d.copy)copyCommand(+d.copy);
      else if(d.filter){state.presence=d.filter;cursor=null;draw();scroll.scrollTop=0;focus=shown[0]?.n??1;}
      else if(b===olderButton)load(true);
      else if(b===timeButton)pin(+ruler.getAttribute('aria-valuenow'));
      else if('clear' in d)reset();
    };
    function keyboard(e) {
      if(changingFile||e.isComposing||e.defaultPrevented||document.querySelector('dialog[open]'))return;
      if(e.key==='Escape') {
        if(e.target!==input&&opened.has(focus)&&shown.includes(get(focus)))toggle(focus);
        else reset();
        return;
      }
      if(e.key==='/'&&e.target!==input){e.preventDefault();input.focus();input.select();return;}
      if(e.metaKey&&e.key==='k'){e.preventDefault();window.switchSession();return;}
      if(!shown.length)return;
      const i=shown.findIndex(r=>r.n===focus);
      if(e.key==='ArrowUp'||e.key==='ArrowDown') {
        e.preventDefault();
        const j=cursor===null&&e.key==='ArrowDown'?0:i+(e.key==='ArrowDown'?1:-1);
        move(shown[Math.max(0,Math.min(shown.length-1,j))].n);
        if(e.target!==input)q('.ov-cursor .ov-name').focus({preventScroll:true});
      } else if(e.key==='Enter'&&e.shiftKey) {
        e.preventDefault();if(!e.repeat)inspect(focus,'info');
      } else if(e.key==='Enter'&&(e.target===input||e.target===document.body)) {e.preventDefault();if(!e.repeat)toggle(focus);}
    }
    window.addEventListener('keydown',keyboard);
    host.addEventListener('summary',({detail:r})=>{
      if(sheet.open && +sheet.dataset.row===r.n && r.brief) {
        const active=sheet.querySelector('[data-tab][aria-pressed=true]')?.dataset.tab;
        const top=sheet.querySelector('.paper').scrollTop;
        inspect(r.n,active);
        sheet.querySelector('.paper').scrollTop=top;
      }
      updateLine(r.n);
    });
    draw();
    schedule();
  }
  function status(message) {
    const header=host.querySelector('header');
    header.replaceChildren(header.querySelector('h1'));
    host.replaceChildren(header);
    host.insertAdjacentHTML('beforeend',`<div class="finding" role="status">${esc(message)}<button>Refresh sessions</button></div>`);
    host.querySelector('.finding button').onclick=()=>window.webkit.messageHandlers.refresh.postMessage(null);
  }
  async function start() {
    try {
      await more();
      if(!rows.length) {status('No local Pi, Codex or Claude Code sessions found.');return;}
      sessions();
    } catch(e) {
      status('Couldn’t read local history. '+e.message);
    }
  }
  start();
})();
