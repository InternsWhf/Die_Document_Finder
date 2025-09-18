/* DIE DOCUMENT FINDER – App JS (robust to new layout with bottom status/pager) */

const getEl = (a, b) => document.getElementById(a) || (b ? document.getElementById(b) : null);

const API = {
  customers: () => fetch('/api/customers').then(r => r.json()),
  search: (params) => fetch('/api/search?' + new URLSearchParams(params)).then(r => r.json()),
  previewFolder: (path, q) =>
    fetch('/api/preview/folder?' + new URLSearchParams({ path, q })).then(r => r.json()),
  previewFile: (path) =>
    fetch('/api/preview/file?' + new URLSearchParams({ path })).then(r => r.json()),
};

// ---- Elements (support old/new IDs so it works after layout changes) ----
const els = {
  themeToggle: getEl('themeToggle'),
  customerSelect: getEl('customerSelect'),
  dieInput: getEl('dieInput'),
  categorySelect: getEl('categorySelect'),
  searchBtn: getEl('searchBtn'),
  status: getEl('status', 'resultsSummary'),            // top or bottom status
  pageSize: getEl('pageSize'),
  prevPage: getEl('prevPage'),
  nextPage: getEl('nextPage'),
  pageInfo: getEl('pageInfo'),
  parentRows: getEl('parentRows', 'resultsBody'),
  empty: getEl('empty'),
};

let state = { customer: 'All', die: '', category: 'Both', page: 1, page_size: 25, total: 0 };

// ---- Theme ----
(function initTheme() {
  if (!els.themeToggle) return;
  const saved = localStorage.getItem('ddf_theme') || 'dark';
  document.documentElement.setAttribute('data-theme', saved);
  els.themeToggle.checked = saved === 'light';
  els.themeToggle.addEventListener('change', () => {
    const theme = els.themeToggle.checked ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('ddf_theme', theme);
    putStateInUrl();
  });
})();

// ---- URL state ----
function getStateFromUrl() {
  const q = new URLSearchParams(location.search);
  state.customer = q.get('customer') || 'All';
  state.die = q.get('die') || '';
  state.category = q.get('category') || 'Both';
  state.page = parseInt(q.get('page') || '1', 10);
  state.page_size = parseInt(q.get('page_size') || '25', 10);
}
function putStateInUrl() {
  const q = new URLSearchParams({
    customer: state.customer,
    die: state.die,
    category: state.category,
    page: String(state.page),
    page_size: String(state.page_size),
    theme: document.documentElement.getAttribute('data-theme') || 'dark',
  });
  history.replaceState(null, '', `?${q.toString()}`);
}

// ---- Customers (auto refresh 30s) ----
async function loadCustomers() {
  if (!els.customerSelect) return;
  try {
    const list = await API.customers();
    const cur = state.customer;
    els.customerSelect.innerHTML =
      `<option value="All">All Customers</option>` +
      (list || []).map((c) => `<option ${c === cur ? 'selected' : ''}>${c}</option>`).join('');
  } catch (e) {
    // silent fail—keep current options
  }
}
setInterval(loadCustomers, 30_000);

// ---- Search ----
function readFilters() {
  if (els.customerSelect) state.customer = els.customerSelect.value || 'All';
  if (els.dieInput) state.die = els.dieInput.value.trim();
  if (els.categorySelect) state.category = els.categorySelect.value || 'Both';
  if (els.pageSize) state.page_size = parseInt(els.pageSize.value, 10) || 25;
}

async function runSearch() {
  readFilters();
  putStateInUrl();

  try {
    const data = await API.search({
      customer: state.customer,
      die: state.die,
      category: state.category,
      page: state.page,
      page_size: state.page_size,
    });
    state.total = typeof data.total === 'number' ? data.total : (data.items || []).length;
    render(data.items || []);
    renderPager();
  } catch (e) {
    state.total = 0;
    render([]);
    renderPager();
  }
}

// ---- Render ----
const FORGE_ORDER = [
  'CSR',
  'Control Plan',
  'Forgings Method Sheet',
  'PFMEA',
  'Process Flow Chart',
  'Product Log Sheet',
  'Simulation Sheet',
  'TFS',
  'TRS',
];
const DRG_ORDER = [
  'Approved Drg',
  'Blocker Drg',
  'Blocker Layout Drg',
  'Finisher Layout Drg',
  'Finisher Sinking Drg',
  'Forging Drg',
  'Machining Drg',
];

function makeEntry(label, meta) {
  if (!meta || !meta.found || !meta.count) return null; // only show with count>0
  return { label, path: meta.path, count: meta.count };
}
function flattenEntries(item) {
  const out = [];
  if (state.category !== 'Machining' && item.subfolders) {
    for (const name of FORGE_ORDER) {
      const e = makeEntry(name, item.subfolders[name]);
      if (e) out.push(e);
    }
    const drg = item.subfolders['Drawings'];
    if (drg && drg.children) {
      for (const dn of DRG_ORDER) {
        const e = makeEntry(`Drawings – ${dn}`, drg.children[dn]);
        if (e) out.push(e);
      }
    }
  }
  if (state.category !== 'Forging') {
    const m = item.status?.machining;
    if (m && m.found && (m.matches || 0) > 0) {
      out.push({ label: 'Machining', path: item.machining_path, count: m.matches });
    }
  }
  return out;
}

function chipFound() {
  return `<span class="badge green">Found</span>`;
}

function render(items) {
  if (!els.parentRows) return;

  const rows = [];
  let visibleRows = 0;

  for (const it of items) {
    const entries = flattenEntries(it);
    if (entries.length === 0) continue;

    rows.push(
      `<tr><td colspan="4" class="small" style="padding:8px 14px;color:var(--muted)">
        Customer: <strong>${esc(it.customer)}</strong> • Die: <strong>${esc(it.die)}</strong></td></tr>`
    );

    for (const e of entries) {
      const rid = `x_${Math.random().toString(36).slice(2)}`;
      rows.push(`
        <tr class="row-green" data-expander="${rid}">
          <td>${esc(e.label)}</td>
          <td>${chipFound()}</td>
          <td><span class="count">${e.count}</span></td>
          <td class="actions">
            <button class="btn" data-action="view" data-path="${escAttr(e.path)}" data-target="${rid}">View files</button>
          </td>
        </tr>
        <tr id="${rid}" class="hidden expand-row"><td colspan="4">
          <div class="expand-wrap"><div class="small">Loading…</div></div>
        </td></tr>
      `);
      visibleRows++;
    }
  }

  els.parentRows.innerHTML = rows.join('');

  if (els.status) {
    els.status.textContent = `Showing ${visibleRows} folder${visibleRows === 1 ? '' : 's'}${
      state.die ? ` containing “${state.die}”` : ''
    }`;
  }
  if (els.empty) {
    els.empty.classList.toggle('hidden', visibleRows > 0);
  }

  // wire toggles
  els.parentRows.querySelectorAll('button[data-action="view"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const targetId = btn.getAttribute('data-target');
      const exp = document.getElementById(targetId);
      if (!exp) return;

      const expanded = !exp.classList.contains('hidden');
      if (expanded) {
        exp.classList.add('hidden');
        btn.textContent = 'View files';
        return;
      }

      exp.classList.remove('hidden');
      btn.textContent = 'Hide files';

      const path = btn.getAttribute('data-path');
      const list = await API.previewFolder(path, state.die);
      exp.querySelector('.expand-wrap').innerHTML = renderInlineFileTable(list);
      bindInlineActions(exp.querySelector('.expand-wrap'));
    });
  });
}

function fileIcon(name, type) {
  if ((type || '').toLowerCase() === 'folder') return '📁';
  const n = (name || '').toLowerCase();
  if (/\.(pdf)$/.test(n)) return '📄';
  if (/\.(xlsx|xlsm|xltx|xltm)$/.test(n)) return '📊';
  if (/\.(png|jpe?g|gif|bmp|tif|tiff|webp)$/.test(n)) return '🖼️';
  if (/\.(txt|csv|md|json|xml|yml|yaml)$/.test(n)) return '📜';
  return '📦';
}

function renderInlineFileTable(list) {
  if (!list || !list.length) return `<div class="small">No matching items found in this folder.</div>`;
  const rows = list
    .map((x) => {
      const isFolder = (x.type || '').toLowerCase() === 'folder';
      const isExcel = !isFolder && /\.(xlsx|xlsm|xltx|xltm)$/i.test(x.name || '');
      const openHtml = isFolder
        ? `<button class="btn" data-action="open-folder" data-path="${escAttr(x.path)}">Open</button>`
        : isExcel
          ? `<a class="btn" href="/api/download?path=${encodeURIComponent(
              x.path
            )}&attachment=1" target="_blank" rel="noopener">Open</a>`
          : `<a class="btn" href="/api/download?path=${encodeURIComponent(x.path)}" target="_blank" rel="noopener">Open</a>`;

      const m = x.modified ? new Date(x.modified * 1000) : null;
      const modText = m ? m.toLocaleString() : '';

      return `
      <tr>
        <td>${fileIcon(x.name, x.type)} ${esc(x.name)}</td>
        <td>${esc(x.parent || '')}</td>
        <td>${(x.type || '').toUpperCase()}</td>
        <td>${modText}</td>
        <td style="white-space:nowrap; display:flex; gap:8px">
          ${openHtml}
          <button class="btn" data-action="preview-file" data-path="${escAttr(x.path)}">Preview</button>
          <button class="btn" data-action="copy-path" data-path="${escAttr(x.path)}">Copy</button>
        </td>
      </tr>`;
    })
    .join('');
  return `
    <table class="child-table">
      <thead><tr>
        <th>File/Folder</th><th>Parent folder</th><th>Type</th><th>Modified</th><th>Actions</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function bindInlineActions(container) {
  if (!container) return;

  container.querySelectorAll('button[data-action="preview-file"]').forEach((pbtn) => {
    pbtn.addEventListener('click', async () => {
      const f = pbtn.getAttribute('data-path');
      const info = await API.previewFile(f);
      if (info.previewable) {
        window.open(info.url, '_blank', 'noopener');
      } else {
        alert('Preview not available for this file type. Opening instead.');
        window.open('/api/download?path=' + encodeURIComponent(f), '_blank', 'noopener');
      }
    });
  });

  container.querySelectorAll('button[data-action="copy-path"]').forEach((cbtn) => {
    cbtn.addEventListener('click', async () => {
      const p = cbtn.getAttribute('data-path');
      try {
        await navigator.clipboard.writeText(p);
        cbtn.textContent = 'Copied';
        setTimeout(() => (cbtn.textContent = 'Copy'), 900);
      } catch {}
    });
  });

  container.querySelectorAll('button[data-action="open-folder"]').forEach((fbtn) => {
    fbtn.addEventListener('click', async () => {
      const folderPath = fbtn.getAttribute('data-path');
      const subList = await API.previewFolder(folderPath, state.die);
      container.innerHTML = renderInlineFileTable(subList);
      bindInlineActions(container);
    });
  });
}

// ---- Pager ----
function renderPager() {
  if (!els.pageInfo || !els.prevPage || !els.nextPage || !els.pageSize) return;
  const totalPages = Math.max(1, Math.ceil(state.total / state.page_size));
  els.pageInfo.textContent = `${state.page} / ${totalPages}`;
  els.prevPage.disabled = state.page <= 1;
  els.nextPage.disabled = state.page >= totalPages;
}
els.prevPage &&
  els.prevPage.addEventListener('click', () => {
    if (state.page > 1) {
      state.page--;
      runSearch();
    }
  });
els.nextPage &&
  els.nextPage.addEventListener('click', () => {
    const totalPages = Math.max(1, Math.ceil(state.total / state.page_size));
    if (state.page < totalPages) {
      state.page++;
      runSearch();
    }
  });
els.pageSize &&
  els.pageSize.addEventListener('change', () => {
    state.page_size = parseInt(els.pageSize.value, 10) || 25;
    state.page = 1;
    runSearch();
  });

// ---- Boot ----
function esc(s) {
  return String(s || '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function escAttr(s) {
  return esc(s);
}

async function boot() {
  getStateFromUrl();
  await loadCustomers();
  if (els.customerSelect) els.customerSelect.value = state.customer;
  if (els.dieInput) els.dieInput.value = state.die;
  if (els.categorySelect) els.categorySelect.value = state.category;
  if (els.pageSize) els.pageSize.value = String(state.page_size);
  if (els.searchBtn) els.searchBtn.addEventListener('click', () => { state.page = 1; runSearch(); });
  if (els.dieInput) els.dieInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') { state.page = 1; runSearch(); } });
  runSearch();
}
boot();
