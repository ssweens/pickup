(() => {
  const paths = {
    search: '<circle cx="7" cy="7" r="4.75"/><path d="m10.5 10.5 3.3 3.3"/>',
    close: '<path d="m5 5 6 6m0-6-6 6"/>',
    detail: '<rect x="2.5" y="3.5" width="11" height="9" rx="1.5"/><path d="M9.75 3.5v9"/>'
  };
  const icon = name => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name]}</svg>`;
  window.openSwitcher = (rows, {esc,words,matches,highlight:mark,hit,pending,failed,query}, focus, jump) => {
    const host = document.querySelector('#jump');
    if(host.open) return;
    let results = rows.filter(row=>matches(row,[])), examined = rows.length;
    let terms = [];
    let recentFocus = focus;
    let active = null;
    const options = new Map();

    host.innerHTML = `
      <section class="sw-window" aria-label="Pickup session switcher">
        <div class="sw-search">
          ${icon('search')}
          <input type="text" role="combobox" aria-label="Search sessions" aria-autocomplete="list"
            aria-expanded="true" aria-controls="sw-results" autocomplete="off" spellcheck="false"
            placeholder="Find a session…">
          <button class="sw-clear" type="button" data-action="clear" aria-label="Clear search" hidden>${icon('close')}</button>
          <kbd class="sw-search-key" aria-hidden="true">Esc</kbd><button class="sw-close" data-action="close" aria-label="Close switcher">${icon('close')}</button>
        </div>
        <div class="sw-body">
          <section class="sw-matches" aria-label="Session matches">
            <div class="sw-section-label"><span class="sw-result-label">Recent sessions</span><span class="sw-result-count" role="status"></span></div>
            <div class="sw-results" id="sw-results" role="listbox" aria-label="Sessions"></div>
            <div class="sw-empty" hidden><strong>No matching sessions</strong><span>Try a title, project, or tool name.</span></div>
          </section>
          <section class="sw-preview" aria-label="Active session">
            <div class="sw-peek" id="sw-peek"></div>
            <div class="sw-preview-actions">
              <button class="sw-inspect" type="button" data-action="inspect" aria-label="Jump to session" title="Jump to session (Return)">${icon('detail')}<span>Jump</span></button>
            </div>
          </section>
        </div>
        <footer class="sw-keys" aria-label="Keyboard shortcuts">
          <span><kbd>↑</kbd> <kbd>↓</kbd> Navigate</span>
          <span><kbd>↩</kbd> Jump</span>
        </footer>
      </section>`;

    const find = selector => host.querySelector(selector);
    const palette = find('.sw-window');
    const input = find('.sw-search input');
    const clear = find('.sw-clear');
    const list = find('.sw-results');
    const empty = find('.sw-empty');
    const peek = find('.sw-peek');
    const inspect = find('.sw-inspect');

    const highlight=value=>mark(value,terms);

    function setOptionState(n) {
      const option = options.get(n);
      if (!option) return;
      option.setAttribute('aria-selected', String(n === active));
    }

    function renderResults(append=false) {
      if(!append) {
        list.replaceChildren();
        options.clear();
        list.scrollTop = 0;
      }
      const offset=options.size;
      list.insertAdjacentHTML('beforeend',results.slice(offset).map(row => `<div class="sw-option" id="sw-option-${esc(row.n)}"
        role="option" aria-selected="false" data-row="${esc(row.n)}">
        ${toolIcon(row.tool)}
        <span class="sw-option-text"><strong data-subject="${row.n}">${highlight(row.title)}</strong><span>${highlight(row.tool)}<span class="sw-dot">·</span>${highlight(row.id.slice(0,8))}<span class="sw-dot">·</span>${highlight(row.project)}</span></span>
        <span class="sw-option-time">${esc(row.day)}<span>${esc(row.last)}</span></span>
      </div>`).join(''));
      for(let i=offset;i<results.length;i++)options.set(results[i].n,list.children[i]);
      setOptionState(active);
      const searching=terms.length && pending();
      const interrupted=terms.length && failed();
      find('.sw-result-label').textContent = interrupted ? 'Search interrupted · ⌘R to refresh' :
        searching ? 'Searching older sessions…' : terms.length ? 'Matches' : 'Recent sessions';
      find('.sw-result-count').textContent = `${results.length} ${results.length === 1 ? 'session' : 'sessions'}`;
      empty.hidden = !!(results.length || searching || interrupted);
    }

    function renderPeek() {
      const row = rows[active-1];
      inspect.disabled = !row;
      peek.scrollTop = 0;
      if (!row) {
        peek.innerHTML = '<div class="sw-peek-label">Session preview</div>';
        return;
      }
      const [source,summary]=terms.length?hit(row,terms):[row.source,row.preview];
      const max = Math.max(1, ...row.activity);
      const bars = row.activity.map((value, i) => {
        const h = value ? Math.max(2, 20 * Math.sqrt(value / max)) : 1;
        return `<rect x="${i * 3}" y="${22 - h}" width="1.7" height="${h}" opacity="${value ? .88 : .23}"/>`;
      }).join('');
      peek.innerHTML = `<div class="sw-peek-label">Session preview</div>
        <h2 data-subject="${row.n}">${esc(row.title)}</h2>
        <div class="sw-peek-meta" title="${esc(row.cwd)}">${esc(row.cwd)}</div>
        <div class="sw-id">${highlight(row.id)}</div>
        <div class="sw-capture ${row.open ? 'sw-detected' : ''}"><i aria-hidden="true"></i>${row.open ? 'Detected open at capture' : row.roster ? 'Not detected at capture' : 'Presence unavailable'}</div>
        <div class="sw-activity-label">24-hour activity</div>
        <svg class="sw-activity" viewBox="0 0 288 22" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>
        <div class="sw-summary-label" data-source="${row.n}">${esc(source)}</div><p class="sw-summary" data-recap="${row.n}">${highlight(summary)}</p>`;
    }

    function activate(n, reveal = true) {
      const previous = active;
      active = n;
      setOptionState(previous);
      if (n !== previous) setOptionState(n);
      const option = options.get(n);
      if (option) {
        input.setAttribute('aria-activedescendant', option.id);
        if (reveal) {
          const top = option.offsetTop;
          const bottom = top + option.offsetHeight;
          if (top < list.scrollTop) list.scrollTop = top;
          else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
        }
      } else {
        input.removeAttribute('aria-activedescendant');
      }
      if (n !== previous || !peek.childElementCount) renderPeek();
    }

    function updateQuery() {
      const nextTerms = words(input.value);
      clear.hidden = !input.value;
      if (nextTerms.length === terms.length && nextTerms.every((term, i) => term === terms[i])) return;
      if (!terms.length && nextTerms.length) recentFocus = active;
      terms = nextTerms;
      query(!!terms.length);
      examined=rows.length;
      results=rows.filter(row=>matches(row,terms));
      renderResults();
      peek.replaceChildren();
      activate(!terms.length && options.has(recentFocus) ? recentFocus : results[0]?.n ?? null);
    }

    function select() {
      host.close();
      jump(active);
    }
    const listeners = new AbortController();
    const on = (node, type, handler) => node.addEventListener(type, handler, { signal: listeners.signal });
    on(input, 'input', updateQuery);
    on(host, 'historypage', () => {
      const extra=rows.slice(examined).filter(row=>matches(row,terms));
      examined=rows.length;
      if(!extra.length&&pending())return;
      results.push(...extra);
      renderResults(true);
      activate(active??results[0]?.n??null,false);
    });
    on(palette, 'keydown', event => {
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
      if (event.metaKey && !event.ctrlKey && !event.altKey && !event.shiftKey) {
        if (event.key.toLowerCase() === 'k') {
          event.preventDefault();
          input.focus({ preventScroll: true });
          input.select();
        }
        return;
      }
      if (event.target !== input || event.metaKey || event.ctrlKey || event.altKey) return;
      if (!event.shiftKey && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
        event.preventDefault();
        const i = results.findIndex(row => row.n === active);
        const next = Math.max(0, Math.min(results.length - 1, i + (event.key === 'ArrowDown' ? 1 : -1)));
        if (results[next]) activate(results[next].n);
      } else if (event.key === 'Enter') {
        event.preventDefault();
        if (active === null || event.repeat) return;
        select();
      }
    });
    on(palette, 'click', event => {
      const button = event.target.closest('button[data-action]');
      if (button) {
        switch (button.dataset.action) {
          case 'close': host.close(); break;
          case 'clear':
            input.value = '';
            updateQuery();
            input.focus({ preventScroll: true });
            break;
          case 'inspect': if (active !== null) select(); break;
        }
        return;
      }
      const option = event.target.closest('.sw-option');
      if (option && list.contains(option)) {
        activate(Number(option.dataset.row));
        input.focus({ preventScroll: true });
      }
    });

    host.showModal();
    renderResults();
    activate(options.has(focus) ? focus : results[0]?.n ?? null);
    input.focus({ preventScroll: true });
    host.onclose = () => { query(false); listeners.abort(); host.replaceChildren(); };
    host.onclick = e => { if (e.target === host) host.close(); };
  };
})();
