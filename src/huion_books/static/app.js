const state = {
  view: 'inbox', // 'inbox' | 'book'
  activeBookId: null,
  books: [],
  inbox: [],
  pendingClearIndices: [],
  activePage: null,
  previewFormat: 'svg',
};

const $ = (sel) => document.querySelector(sel);

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $('#toast-area').appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: opts.body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || data.output || `Error HTTP ${res.status}`);
  }
  return data;
}

function openModal(id) { $(`#${id}`).classList.remove('hidden'); }
function closeModal(id) { $(`#${id}`).classList.add('hidden'); }

document.addEventListener('click', (e) => {
  const closeId = e.target.getAttribute?.('data-close');
  if (closeId) closeModal(closeId);
});

async function refreshTabletStatus() {
  const pill = $('#tablet-status-pill');
  const led = $('#tablet-led');
  const text = $('#tablet-status-text');
  if (!pill || !led || !text) return;
  try {
    const st = await api('/api/tablet/status');
    const isOn = Boolean(st.connected);
    led.classList.toggle('led-on', isOn);
    led.classList.toggle('led-off', !isOn);
    if (isOn) {
      const batt = st.battery !== null && st.battery !== undefined ? ` · ${st.battery}%` : '';
      text.textContent = `X10 conectada${batt}`;
    } else {
      text.textContent = 'X10 desconectada';
    }
    pill.title = st.mac ? `${st.name || 'Huion Note-X10'} (${st.mac}) — clic para actualizar` : 'Sin MAC configurada';
  } catch {
    led.classList.remove('led-on');
    led.classList.add('led-off');
    text.textContent = 'X10 sin estado';
  }
}

async function refreshAll() {
  const [booksRes, inboxRes] = await Promise.all([api('/api/books'), api('/api/inbox')]);
  state.books = booksRes.books;
  state.inbox = inboxRes.pages;
  state.pendingClearIndices = inboxRes.pending_clear_indices || [];
  renderSidebar();
  if (state.view === 'inbox') {
    renderInbox();
  } else if (state.activeBookId) {
    const exists = state.books.some((b) => b.id === state.activeBookId);
    if (exists) {
      await renderBook(state.activeBookId);
    } else {
      state.view = 'inbox';
      state.activeBookId = null;
      renderInbox();
    }
  }
}

function renderSidebar() {
  $('#badge-inbox').textContent = String(state.inbox.length);
  $('#nav-inbox').classList.toggle('active', state.view === 'inbox');

  const list = $('#books-list');
  list.innerHTML = '';
  for (const b of state.books) {
    const btn = document.createElement('button');
    btn.className = `nav-item ${state.view === 'book' && state.activeBookId === b.id ? 'active' : ''}`;
    btn.innerHTML = `
      <span class="book-nav-label">
        <span class="book-dot" style="background:${b.color}"></span>
        <span>${escapeHtml(b.name)}</span>
      </span>
      <span class="badge">${b.page_count}</span>
    `;
    btn.onclick = () => {
      state.view = 'book';
      state.activeBookId = b.id;
      renderSidebar();
      renderBook(b.id);
    };
    list.appendChild(btn);
  }
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function renderClearBanner() {
  const area = $('#banner-area');
  if (!state.pendingClearIndices.length) {
    area.innerHTML = '';
    return;
  }
  const n = state.pendingClearIndices.length;
  area.innerHTML = `
    <div class="banner">
      <div>
        <strong>${n} página(s) archivada(s) y verificada(s) en Obsidian</strong> siguen en la memoria de la X10.
      </div>
      <button id="btn-open-clear" class="btn btn-primary btn-sm">Limpiar de la X10</button>
    </div>
  `;
  $('#btn-open-clear').onclick = () => {
    $('#clear-summary').textContent = `Se eliminarán ${n} página(s) de la X10 (índices: ${state.pendingClearIndices.join(', ')}).`;
    openModal('modal-clear');
  };
}

function renderInbox() {
  $('#view-title').textContent = 'Bandeja de entrada';
  $('#view-subtitle').textContent = 'Páginas nuevas de tu HUION Note X10 listas para asignar a un cuaderno de Obsidian.';
  $('#topbar-actions').innerHTML = '';
  renderClearBanner();

  const area = $('#content-area');
  if (!state.inbox.length) {
    area.innerHTML = `
      <div class="empty-state">
        <h3>Bandeja vacía</h3>
        <p>Pulsa <strong>Sincronizar X10</strong> para traer las páginas nuevas por Bluetooth o <strong>Importar JSON</strong>.</p>
      </div>`;
    return;
  }

  const grid = document.createElement('div');
  grid.className = 'cards-grid';
  for (const p of state.inbox) {
    const card = document.createElement('div');
    card.className = 'page-card';
    const bookOpts = state.books.length
      ? state.books.map((b) => `<option value="${b.id}">${escapeHtml(b.name)}</option>`).join('')
      : '<option value="">(Crea un cuaderno primero)</option>';
    card.innerHTML = `
      <div class="page-thumb" data-open="${p.id}">
        <img src="${p.svg_url}?t=${encodeURIComponent(p.updated_at)}" alt="${escapeHtml(p.title)}">
      </div>
      <div class="page-body">
        <div class="page-title">${escapeHtml(p.title)}</div>
        <div class="page-meta">${p.captured_at.slice(0, 10)} · ${p.strokes_count} trazos · ${p.points_count} pts${p.device_page_index !== null ? ` · X10 #${p.device_page_index + 1}` : ''}</div>
        <div class="page-controls">
          <input type="text" class="quick-title" value="${escapeHtml(p.title)}" placeholder="Título">
          <select class="quick-book">${bookOpts}</select>
          <div class="action-row">
            <button class="btn btn-primary btn-sm quick-file" ${state.books.length ? '' : 'disabled'}>Archivar</button>
            <button class="btn btn-ghost btn-sm" data-open="${p.id}">Abrir</button>
            <button class="btn btn-danger-ghost btn-sm quick-delete" title="Borrar página">Borrar</button>
          </div>
        </div>
      </div>
    `;
    card.querySelectorAll('[data-open]').forEach((el) => {
      el.onclick = () => openPageInspector(p.id);
    });
    card.querySelector('.quick-delete').onclick = async () => {
      if (!confirm(`¿Borrar "${p.title}" de la Bandeja de entrada?`)) return;
      try {
        await api(`/api/pages/${p.id}`, { method: 'DELETE' });
        toast('Página eliminada', 'ok');
        await refreshAll();
      } catch (err) {
        toast(err.message, 'error');
      }
    };
    card.querySelector('.quick-file').onclick = async () => {
      const bookId = Number(card.querySelector('.quick-book').value);
      const title = card.querySelector('.quick-title').value.trim();
      if (!bookId) return toast('Crea primero un cuaderno.', 'error');
      try {
        await api(`/api/pages/${p.id}/file`, {
          method: 'POST',
          body: JSON.stringify({ book_id: bookId, title }),
        });
        toast('Página archivada en Obsidian', 'ok');
        await refreshAll();
      } catch (err) {
        toast(err.message, 'error');
      }
    };
    grid.appendChild(card);
  }
  area.innerHTML = '';
  area.appendChild(grid);
}

async function renderBook(bookId) {
  const data = await api(`/api/books/${bookId}`);
  const { book, pages } = data;
  $('#view-title').textContent = book.name;
  $('#view-subtitle').textContent = `${book.description ? book.description + ' · ' : ''}${book.obsidian_dir}`;
  renderClearBanner();

  $('#topbar-actions').innerHTML = `
    ${book.has_pdf ? `<a class="btn btn-secondary btn-sm" href="/api/books/${book.id}/pdf" target="_blank">Descargar PDF</a>` : ''}
    <button id="btn-edit-book" class="btn btn-ghost btn-sm">Editar</button>
    <button id="btn-delete-book" class="btn btn-danger-ghost btn-sm">Borrar book</button>
  `;
  $('#btn-edit-book').onclick = () => openBookModal(book);
  $('#btn-delete-book').onclick = async () => {
    if (!confirm(`¿Borrar el cuaderno "${book.name}"? Sus páginas volverán a la Bandeja de entrada.`)) return;
    await api(`/api/books/${book.id}`, { method: 'DELETE' });
    toast('Cuaderno eliminado (páginas devueltas a Bandeja)', 'ok');
    state.view = 'inbox';
    state.activeBookId = null;
    await refreshAll();
  };

  const area = $('#content-area');
  if (!pages.length) {
    area.innerHTML = `<div class="empty-state"><h3>Cuaderno vacío</h3><p>Archiva páginas desde la Bandeja de entrada para que aparezcan aquí y en Obsidian.</p></div>`;
    return;
  }

  const grid = document.createElement('div');
  grid.className = 'cards-grid';
  pages.forEach((p, idx) => {
    const card = document.createElement('div');
    card.className = 'page-card';
    card.innerHTML = `
      <div class="page-thumb" data-open="${p.id}">
        <img src="${p.svg_url}?t=${encodeURIComponent(p.updated_at)}" alt="${escapeHtml(p.title)}">
      </div>
      <div class="page-body">
        <div class="page-title">${p.position}. ${escapeHtml(p.title)}</div>
        <div class="page-meta">${p.captured_at.slice(0, 10)} · ${p.strokes_count} trazos${p.ocr_text.trim() ? ' · OCR ✓' : ''}</div>
        <div class="action-row">
          <button class="btn btn-ghost btn-sm" data-move="up" title="Subir" ${idx === 0 ? 'disabled' : ''}>↑</button>
          <button class="btn btn-ghost btn-sm" data-move="down" title="Bajar" ${idx === pages.length - 1 ? 'disabled' : ''}>↓</button>
          <button class="btn btn-ghost btn-sm" data-unfile="${p.id}" title="Devolver a Bandeja">↩</button>
          <button class="btn btn-primary btn-sm" data-open="${p.id}" style="flex:1">Abrir</button>
          <button class="btn btn-danger-ghost btn-sm" data-delete="${p.id}" title="Borrar página del cuaderno">Borrar</button>
        </div>
      </div>
    `;
    card.querySelectorAll('[data-open]').forEach((el) => {
      el.onclick = () => openPageInspector(p.id);
    });
    card.querySelector('[data-move="up"]')?.addEventListener('click', () => movePage(book.id, pages, idx, idx - 1));
    card.querySelector('[data-move="down"]')?.addEventListener('click', () => movePage(book.id, pages, idx, idx + 1));
    card.querySelector('[data-unfile]')?.addEventListener('click', async () => {
      try {
        await api(`/api/pages/${p.id}/unfile`, { method: 'POST' });
        toast('Página devuelta a la Bandeja de entrada', 'ok');
        await refreshAll();
      } catch (err) {
        toast(err.message, 'error');
      }
    });
    card.querySelector('[data-delete]')?.addEventListener('click', async () => {
      if (!confirm(`¿Borrar "${p.title}" del cuaderno "${book.name}" y de Obsidian?`)) return;
      try {
        await api(`/api/pages/${p.id}`, { method: 'DELETE' });
        toast('Página eliminada del cuaderno y de Obsidian', 'ok');
        await refreshAll();
      } catch (err) {
        toast(err.message, 'error');
      }
    });
    grid.appendChild(card);
  });
  area.innerHTML = '';
  area.appendChild(grid);
}

async function movePage(bookId, pages, fromIdx, toIdx) {
  const ids = pages.map((p) => p.id);
  const [moved] = ids.splice(fromIdx, 1);
  ids.splice(toIdx, 0, moved);
  try {
    await api(`/api/books/${bookId}/reorder`, { method: 'POST', body: JSON.stringify({ page_ids: ids }) });
    toast('Orden actualizado y PDF regenerado', 'ok');
    await renderBook(bookId);
  } catch (err) {
    toast(err.message, 'error');
  }
}

function openBookModal(book = null) {
  $('#modal-book-title').textContent = book ? 'Editar cuaderno' : 'Nuevo cuaderno';
  $('#book-id').value = book ? String(book.id) : '';
  $('#book-name').value = book ? book.name : '';
  $('#book-desc').value = book ? book.description : '';
  $('#book-paper').value = book ? book.paper_style : 'dotted';
  $('#book-color').value = book ? book.color : '#3f51b5';
  openModal('modal-book');
}

async function openPageInspector(pageId) {
  const p = await api(`/api/pages/${pageId}`);
  state.activePage = p;
  state.previewFormat = 'svg';
  $('#modal-page-heading').textContent = p.title;
  $('#page-id').value = String(p.id);
  $('#page-title').value = p.title;
  $('#page-tags').value = (p.tags || []).join(', ');
  $('#page-ocr').value = p.ocr_text || '';
  $('#page-notes').value = p.notes || '';
  $('#page-meta').textContent = `${p.strokes_count} trazos · ${p.points_count} puntos · SHA ${p.content_sha256.slice(0, 8)}${p.md_path ? ' · ' + p.md_path : ''}`;

  const sel = $('#page-book');
  sel.innerHTML = '<option value="">(En bandeja)</option>' +
    state.books.map((b) => `<option value="${b.id}" ${p.book_id === b.id ? 'selected' : ''}>${escapeHtml(b.name)}</option>`).join('');
  updateInspectorImg();
  openModal('modal-page');
}

function updateInspectorImg() {
  if (!state.activePage) return;
  const p = state.activePage;
  const url = state.previewFormat === 'svg' ? p.svg_url : p.png_url;
  $('#inspector-img').src = `${url}?t=${Date.now()}`;
  $('#btn-toggle-format').textContent = state.previewFormat === 'svg' ? 'Ver PNG' : 'Ver SVG';
}

function toggleOcrFields(provider) {
  $('#ocr-gemini-fields').classList.toggle('hidden', provider !== 'gemini');
  $('#ocr-ollama-fields').classList.toggle('hidden', provider !== 'ollama');
}

async function loadGeminiModels(selectedModel = null) {
  const select = $('#set-gemini-model');
  const hint = $('#gemini-models-hint');
  if (!select || !hint) return;
  const current = selectedModel !== null ? selectedModel : select.value;
  const typedKey = ($('#set-gemini-key').value || '').trim();
  hint.textContent = 'Consultando modelos en Gemini API...';
  try {
    const data = await api('/api/ocr/gemini-models', {
      method: 'POST',
      body: JSON.stringify({ api_key: typedKey || null }),
    });
    if (!data.ok) {
      hint.textContent = data.error || 'No se pudieron consultar los modelos.';
      return;
    }
    const names = data.models.map((m) => m.name);
    select.innerHTML = '';
    for (const m of data.models) {
      const opt = document.createElement('option');
      opt.value = m.name;
      opt.textContent = m.display_name && m.display_name !== m.name ? `${m.name} — ${m.display_name}` : m.name;
      select.appendChild(opt);
    }
    if (current && !names.includes(current)) {
      const missing = document.createElement('option');
      missing.value = current;
      missing.textContent = `${current} (guardado)`;
      select.prepend(missing);
    }
    if (current) select.value = current;
    else if (names.length) select.value = names[0];
    hint.textContent = `${names.length} modelo(s) disponible(s) en tu clave de Gemini API.`;
  } catch (err) {
    hint.textContent = `Error al consultar Gemini: ${err.message}`;
  }
}

async function loadOllamaModels(selectedModel = null) {
  const select = $('#set-ollama-model');
  const hint = $('#ollama-models-hint');
  if (!select || !hint) return;
  const current = selectedModel !== null ? selectedModel : select.value;
  const url = ($('#set-ollama-url').value || '').trim();
  hint.textContent = 'Consultando modelos en Ollama...';
  try {
    const qs = url ? `?url=${encodeURIComponent(url)}` : '';
    const data = await api(`/api/ocr/ollama-models${qs}`);
    select.innerHTML = '';
    if (!data.ok) {
      if (current) {
        select.innerHTML = `<option value="${escapeHtml(current)}">${escapeHtml(current)} (sin verificar)</option>`;
      }
      hint.textContent = `No se pudo consultar Ollama: ${data.error || 'error'}`;
      return;
    }
    const names = data.models.map((m) => m.name);
    for (const m of data.models) {
      const opt = document.createElement('option');
      opt.value = m.name;
      opt.textContent = m.size_gb ? `${m.name} (${m.size_gb} GB)` : m.name;
      select.appendChild(opt);
    }
    if (current && !names.includes(current)) {
      const missing = document.createElement('option');
      missing.value = current;
      missing.textContent = `${current} (no instalado)`;
      select.prepend(missing);
    }
    if (current) {
      select.value = current;
    } else if (names.length) {
      select.value = names[0];
    }
    hint.textContent = names.length
      ? `${names.length} modelo(s) detectado(s) en ${data.url}`
      : `Ollama responde en ${data.url}, pero no hay modelos instalados.`;
  } catch (err) {
    hint.textContent = `Error al consultar Ollama: ${err.message}`;
  }
}

async function loadDoctor() {
  const data = await api('/api/doctor');
  $('#doctor-list').innerHTML = data.checks.map((c) => `
    <div class="doctor-item">
      <div class="label"><span class="${c.ok ? 'dot-ok' : 'dot-warn'}">${c.ok ? '●' : '▲'}</span> ${escapeHtml(c.label)}</div>
      <div>${escapeHtml(c.detail)}</div>
    </div>
  `).join('');
}

async function openSettingsModal() {
  const s = await api('/api/settings');
  $('#set-obsidian').value = s.obsidian_root;
  $('#set-mac').value = s.tablet_mac;
  $('#set-paper').value = s.default_paper;
  $('#set-ink-thickness').value = s.ink_thickness || 'fine';
  $('#set-pin').value = '';
  $('#set-pin').placeholder = s.has_tablet_pin ? 'Configurado (dejar vacío para conservar)' : 'Opcional, 6 dígitos';
  $('#set-ocr-provider').value = s.ocr_provider;
  $('#set-gemini-key').value = '';
  $('#set-gemini-key').placeholder = s.has_gemini_key ? 'Guardada (dejar vacío para conservar)' : 'Pega tu GEMINI_API_KEY';
  const gSel = $('#set-gemini-model');
  if (s.gemini_model && ![...gSel.options].some((o) => o.value === s.gemini_model)) {
    const opt = document.createElement('option');
    opt.value = s.gemini_model;
    opt.textContent = s.gemini_model;
    gSel.prepend(opt);
  }
  gSel.value = s.gemini_model;
  $('#gemini-models-hint').textContent = s.has_gemini_key ? '' : 'Guarda o pega tu clave y pulsa Detectar modelos.';
  $('#set-ollama-url').value = s.ollama_url;
  $('#set-rclone-remote').value = s.rclone_remote;
  $('#set-rclone-auto').checked = Boolean(s.rclone_auto_sync);
  toggleOcrFields(s.ocr_provider);
  openModal('modal-settings');
  if (s.has_gemini_key && s.ocr_provider === 'gemini') loadGeminiModels(s.gemini_model);
  loadOllamaModels(s.ollama_model);
  loadDoctor();
}

// Event bindings
$('#nav-inbox').onclick = () => {
  state.view = 'inbox';
  state.activeBookId = null;
  renderSidebar();
  renderInbox();
};
$('#btn-new-book').onclick = () => openBookModal();
$('#btn-settings').onclick = () => openSettingsModal();
$('#btn-refresh-doctor').onclick = () => loadDoctor();
$('#set-ocr-provider').onchange = (e) => {
  toggleOcrFields(e.target.value);
  if (e.target.value === 'ollama') loadOllamaModels();
  if (e.target.value === 'gemini') loadGeminiModels();
};
$('#btn-refresh-ollama').onclick = () => loadOllamaModels();
$('#btn-refresh-gemini').onclick = () => loadGeminiModels();

$('#btn-toggle-format').onclick = () => {
  state.previewFormat = state.previewFormat === 'svg' ? 'png' : 'svg';
  updateInspectorImg();
};

$('#btn-sync-ble').onclick = async () => {
  const btn = $('#btn-sync-ble');
  btn.disabled = true;
  btn.textContent = 'Sincronizando...';
  try {
    const res = await api('/api/sync/ble', { method: 'POST' });
    const upd = res.updated_count || 0;
    toast(`BLE OK: ${res.imported_count} nueva(s), ${upd} actualizada(s), ${res.skipped_duplicates} sin cambios`, 'ok');
    await refreshAll();
    refreshTabletStatus();
  } catch (err) {
    toast(err.message, 'error');
    refreshTabletStatus();
  } finally {
    btn.disabled = false;
    btn.textContent = 'Sincronizar X10';
  }
};

$('#file-import').onchange = async (e) => {
  if (!e.target.files.length) return;
  const fd = new FormData();
  for (const f of e.target.files) fd.append('files', f);
  try {
    const res = await api('/api/sync/import', { method: 'POST', body: fd });
    const upd = res.updated_count || 0;
    toast(`Importadas: ${res.imported_count} nueva(s), ${upd} actualizada(s), ${res.skipped_duplicates} sin cambios`, 'ok');
    await refreshAll();
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    e.target.value = '';
  }
};

$('#btn-drive-sync').onclick = async () => {
  try {
    const res = await api('/api/drive/sync', { method: 'POST' });
    toast(res.output || 'Sincronizado con Drive', 'ok');
  } catch (err) {
    toast(err.message, 'error');
  }
};

$('#btn-confirm-clear').onclick = async () => {
  const btn = $('#btn-confirm-clear');
  btn.disabled = true;
  try {
    const res = await api('/api/sync/clear-device', {
      method: 'POST',
      body: JSON.stringify({ page_indices: state.pendingClearIndices, confirm: true }),
    });
    closeModal('modal-clear');
    toast(`Borradas ${res.deleted.length} página(s) de la X10`, 'ok');
    await refreshAll();
    refreshTabletStatus();
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    btn.disabled = false;
  }
};

$('#form-book').onsubmit = async (e) => {
  e.preventDefault();
  const id = $('#book-id').value;
  const body = {
    name: $('#book-name').value.trim(),
    description: $('#book-desc').value.trim(),
    paper_style: $('#book-paper').value,
    color: $('#book-color').value,
  };
  try {
    const book = id
      ? await api(`/api/books/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
      : await api('/api/books', { method: 'POST', body: JSON.stringify(body) });
    closeModal('modal-book');
    state.view = 'book';
    state.activeBookId = book.id;
    toast(id ? 'Cuaderno actualizado' : 'Cuaderno creado', 'ok');
    await refreshAll();
  } catch (err) {
    toast(err.message, 'error');
  }
};

$('#form-page').onsubmit = async (e) => {
  e.preventDefault();
  const id = Number($('#page-id').value);
  const bookVal = $('#page-book').value;
  const tags = $('#page-tags').value.split(',').map((s) => s.trim()).filter(Boolean);
  const unfile = Boolean(state.activePage && state.activePage.book_id !== null && !bookVal);
  try {
    const res = await api(`/api/pages/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        title: $('#page-title').value.trim(),
        tags,
        ocr_text: $('#page-ocr').value,
        notes: $('#page-notes').value,
        book_id: bookVal ? Number(bookVal) : null,
        unfile,
      }),
    });
    state.activePage = res.page;
    toast('Página guardada', 'ok');
    await refreshAll();
    closeModal('modal-page');
  } catch (err) {
    toast(err.message, 'error');
  }
};

$('#btn-page-ocr').onclick = async () => {
  const id = Number($('#page-id').value);
  const btn = $('#btn-page-ocr');
  btn.disabled = true;
  btn.textContent = 'Transcribiendo...';
  try {
    const res = await api(`/api/pages/${id}/ocr`, { method: 'POST' });
    $('#page-ocr').value = res.ocr_text;
    toast(`Transcripción lista (${res.ocr_provider})`, 'ok');
    await refreshAll();
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Transcribir (OCR)';
  }
};

$('#btn-page-delete').onclick = async () => {
  const id = Number($('#page-id').value);
  if (!confirm('¿Eliminar esta página de Huion Books y de Obsidian?')) return;
  try {
    await api(`/api/pages/${id}`, { method: 'DELETE' });
    closeModal('modal-page');
    toast('Página eliminada', 'ok');
    await refreshAll();
  } catch (err) {
    toast(err.message, 'error');
  }
};

$('#form-settings').onsubmit = async (e) => {
  e.preventDefault();
  const body = {
    obsidian_root: $('#set-obsidian').value.trim(),
    tablet_mac: $('#set-mac').value.trim(),
    default_paper: $('#set-paper').value,
    ink_thickness: $('#set-ink-thickness').value,
    tablet_pin: $('#set-pin').value.trim() || null,
    ocr_provider: $('#set-ocr-provider').value,
    gemini_api_key: $('#set-gemini-key').value.trim() || null,
    gemini_model: $('#set-gemini-model').value.trim(),
    ollama_url: $('#set-ollama-url').value.trim(),
    ollama_model: $('#set-ollama-model').value.trim(),
    rclone_remote: $('#set-rclone-remote').value.trim(),
    rclone_auto_sync: $('#set-rclone-auto').checked,
  };
  try {
    await api('/api/settings', { method: 'PUT', body: JSON.stringify(body) });
    toast('Ajustes guardados', 'ok');
    await refreshAll();
    loadDoctor();
    refreshTabletStatus();
  } catch (err) {
    toast(err.message, 'error');
  }
};

$('#tablet-status-pill').onclick = () => refreshTabletStatus();
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refreshTabletStatus();
});
setInterval(() => {
  if (!document.hidden) refreshTabletStatus();
}, 4000);

refreshTabletStatus();
refreshAll().catch((err) => toast(err.message, 'error'));
