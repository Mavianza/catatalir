'use strict';

const byId = id => document.getElementById(id);
const recordForm = byId('record-form');
const filterForm = byId('filter');
const formStatus = byId('form-status');
const reportStatus = byId('report-status');
const inputNames = ['location', 'start', 'end', 'note'];
const state = { report: null, actual: null, editing: null, busy: false, changedFilter: false };
const shortDate = new Intl.DateTimeFormat('id-ID', { day: '2-digit', month: 'short', timeZone: 'UTC' });
const longDate = new Intl.DateTimeFormat('id-ID', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' });

function element(tag, text = '', className = '') {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function message(region, text = '', type = 'neutral') {
  region.textContent = text;
  region.dataset.kind = type;
  region.hidden = !text;
}

function minutes(value) {
  const hours = Math.floor(value / 60);
  const remainder = value % 60;
  return hours ? hours + ' j' + (remainder ? ' ' + remainder + ' m' : '') : remainder + ' m';
}

function calendar(day, format = shortDate) {
  return format.format(new Date(day + 'T00:00:00Z'));
}

function display(stamp) {
  return calendar(stamp.slice(0, 10)) + ' ' + stamp.slice(11).replace(':', '.');
}

function clock(minute) {
  return String(Math.floor(minute / 60)).padStart(2, '0') + '.' + String(minute % 60).padStart(2, '0');
}

class ApiError extends Error {
  constructor(status, text, field) {
    super(text);
    this.status = status;
    this.field = field;
  }
}

async function api(path, method = 'GET', payload) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 11000);
  try {
    const options = { method, signal: controller.signal };
    if (payload !== undefined) {
      options.headers = { 'Content-Type': 'application/json' };
      options.body = JSON.stringify(payload);
    }
    const response = await fetch(path, options);
    if (!response.ok) {
      const out = await response.json();
      throw new ApiError(response.status, out.error, out.field);
    }
    return path.startsWith('/api/export?') ? await response.blob() : await response.json();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(0, 'Aplikasi lokal tidak merespons. Periksa jendela CatatAlir, lalu coba lagi.');
  } finally {
    clearTimeout(timeout);
  }
}

function controlState() {
  byId('record-fields').disabled = state.busy || !state.report || state.report.demo;
  byId('filter-fields').disabled = state.busy || !state.report;
  byId('demo').disabled = state.busy;
  byId('export').disabled = state.busy || state.changedFilter || !state.report?.location;
  byId('records').querySelectorAll('button').forEach(button => { button.disabled = state.busy; });
}

async function busy(work, status, initial = '') {
  if (state.busy) return;
  state.busy = true;
  controlState();
  if (initial) message(status, initial);
  let invalid;
  try {
    await work();
  } catch (error) {
    message(status, error.message, 'error');
    if (status === formStatus && inputNames.includes(error.field)) invalid = byId(error.field);
  } finally {
    state.busy = false;
    controlState();
    if (invalid) {
      invalid.setAttribute('aria-invalid', 'true');
      invalid.focus();
    }
  }
}

function queryOf(report) {
  return { location: report.location, from: report.from, to: report.to };
}

function url(path, query, demo) {
  const params = new URLSearchParams(query);
  if (demo) params.set('demo', '1');
  return path + '?' + params.toString();
}

function resetEditor() {
  state.editing = null;
  for (const key of inputNames) {
    byId(key).value = '';
    byId(key).removeAttribute('aria-invalid');
  }
  byId('editor-title').textContent = 'Tambah catatan';
  byId('save').textContent = 'Simpan catatan';
  byId('cancel').hidden = true;
}

function edit(record) {
  state.editing = record;
  for (const key of inputNames) {
    byId(key).value = record[key];
    byId(key).removeAttribute('aria-invalid');
  }
  byId('editor-title').textContent = 'Ubah catatan';
  byId('save').textContent = 'Simpan perubahan';
  byId('cancel').hidden = false;
  message(formStatus, 'Mengubah catatan ' + display(record.start) + '.');
  byId('location').focus();
}

function remove(record) {
  if (!window.confirm('Hapus catatan mulai ' + display(record.start) + '?')) return;
  busy(async () => {
    await api('/api/records/' + record.id, 'DELETE', { version: record.version });
    if (state.editing?.id === record.id) resetEditor();
    message(formStatus, 'Catatan dihapus.');
    await refreshAfterWrite(queryOf(state.report));
  }, formStatus, 'Menghapus catatan…');
}

function renderDays(report) {
  const rows = report.days.map(day => {
    const row = element('div', '', 'day');
    const label = element('time', calendar(day.date));
    label.dateTime = day.date;
    const track = element('div', '', 'track');
    track.setAttribute('aria-hidden', 'true');
    for (const slice of day.slices) {
      const stripe = element('span', '', 'bar');
      stripe.style.left = 100 * slice.offset / 1440 + '%';
      stripe.style.width = 100 * slice.minutes / 1440 + '%';
      stripe.title = clock(slice.offset) + '–' + clock(slice.offset + slice.minutes) + ' WITA';
      track.append(stripe);
    }
    const duration = element('span', day.minutes ? minutes(day.minutes) : '—', 'day-value');
    if (!day.minutes) duration.setAttribute('aria-label', 'Tidak ada catatan');
    row.append(label, track, duration);
    return row;
  });
  byId('timeline').replaceChildren(...rows);
}

function renderRecords(report) {
  const records = report.records.map(record => {
    const row = element('li');
    const info = element('div', '', 'record-info');
    const time = element('span', display(record.start) + ' – ' + display(record.end), 'record-time');
    info.append(time);
    if (record.note) info.append(element('span', record.note, 'record-note'));
    row.append(info);
    if (!report.demo) {
      const actions = element('div', '', 'record-actions');
      const change = element('button', 'Ubah');
      const trash = element('button', 'Hapus', 'delete');
      change.type = trash.type = 'button';
      change.setAttribute('aria-label', 'Ubah catatan ' + display(record.start));
      trash.setAttribute('aria-label', 'Hapus catatan ' + display(record.start));
      change.addEventListener('click', () => edit(record));
      trash.addEventListener('click', () => remove(record));
      actions.append(change, trash);
      row.append(actions);
    }
    return row;
  });
  byId('records').replaceChildren(...records);
  byId('records-note').hidden = Boolean(records.length);
}

function render(report) {
  state.report = report;
  if (!report.demo) state.actual = queryOf(report);
  state.changedFilter = false;
  byId('demo').textContent = report.demo ? 'Kembali ke jurnal' : 'Lihat contoh';
  byId('demo-notice').hidden = !report.demo;
  byId('report-for').textContent = report.location
    ? report.location + ' · ' + calendar(report.from, longDate) + ' – ' + calendar(report.to, longDate)
    : 'Semua waktu ditampilkan dalam WITA.';
  byId('from').value = report.from;
  byId('to').value = report.to;
  const options = report.locations.length ? report.locations : [''];
  byId('area').replaceChildren(...options.map(name => {
    const option = element('option', name || 'Belum ada titik');
    option.value = name;
    return option;
  }));
  byId('area').value = report.location;
  byId('locations').replaceChildren(...report.locations.map(name => {
    const option = element('option');
    option.value = name;
    return option;
  }));
  byId('empty').hidden = Boolean(report.location);
  byId('report').hidden = !report.location;
  message(reportStatus);
  if (!report.location) return;
  byId('total').textContent = minutes(report.total);
  byId('record-count').textContent = report.records.length;
  byId('repeated').textContent = minutes(report.repeated);
  renderDays(report);
  byId('merged-label').textContent = 'Rentang hasil penggabungan (' + report.intervals.length + ')';
  byId('merged-list').replaceChildren(...report.intervals.map(range => element(
    'li', display(range.start) + ' – ' + display(range.end) + ' · ' + range.records + ' catatan',
  )));
  renderRecords(report);
}

async function load(query = {}, demo = false) {
  render(await api(url('/api/dashboard', query, demo)));
}

async function refreshAfterWrite(query) {
  try {
    await load(query);
  } catch (error) {
    state.changedFilter = true;
    message(reportStatus, 'Perubahan tersimpan. Rekap belum dapat diperbarui. ' + error.message, 'error');
  }
}

recordForm.addEventListener('submit', event => {
  event.preventDefault();
  if (!state.report || state.report.demo || state.busy) return;
  const draft = Object.fromEntries(inputNames.map(key => [key, byId(key).value]));
  const current = state.editing;
  const target = current ? '/api/records/' + current.id : '/api/records';
  if (current) draft.version = current.version;
  busy(async () => {
    await api(target, current ? 'PUT' : 'POST', draft);
    resetEditor();
    message(formStatus, current ? 'Perubahan disimpan.' : 'Catatan disimpan.');
    const query = { ...queryOf(state.report), location: draft.location };
    if (draft.start.slice(0, 10) > query.to || draft.end <= query.from + 'T00:00') {
      query.from = query.to = draft.start.slice(0, 10);
    }
    await refreshAfterWrite(query);
    byId('location').value = state.report.location || draft.location.trim();
  }, formStatus, 'Menyimpan catatan…');
});

recordForm.addEventListener('input', event => event.target.removeAttribute('aria-invalid'));
byId('cancel').addEventListener('click', () => { resetEditor(); message(formStatus); byId('location').focus(); });
filterForm.addEventListener('input', () => {
  state.changedFilter = true;
  controlState();
  message(reportStatus, 'Klik Tampilkan untuk menerapkan pilihan ini.');
});
filterForm.addEventListener('submit', event => {
  event.preventDefault();
  const query = { location: byId('area').value, from: byId('from').value, to: byId('to').value };
  busy(() => load(query, state.report?.demo), reportStatus, 'Memuat rekap…');
});
byId('demo').addEventListener('click', () => {
  const leaving = state.report?.demo;
  busy(() => load(leaving ? state.actual ?? {} : {}, !leaving), reportStatus, 'Memuat rekap…');
});
byId('export').addEventListener('click', () => busy(async () => {
  const report = state.report;
  const blob = await api(url('/api/export', queryOf(report), report.demo));
  const source = URL.createObjectURL(blob);
  const link = element('a');
  link.href = source;
  link.download = report.demo ? 'catatalir-contoh.csv' : 'catatalir-rekap.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(source), 2000);
}, reportStatus));
controlState();
busy(() => load(), reportStatus, 'Memuat rekap…');
