'use strict';

let vault = null;
const id = () => crypto.randomUUID();

async function vaultRequest(route, options = {}) {
  const token = document.querySelector('meta[name=session]').content;
  const response = await fetch('/api/' + route, {
    ...options,
    cache: 'no-store',
    headers: { 'X-Session-Token': token, ...options.headers },
  });
  if (response.status === 412)
    throw Error('Another tab changed your data. Reload before saving again.');
  if (response.status === 413) throw Error('Vault exceeds the 25 MB limit.');
  if (!response.ok)
    throw Error('Cannot access your vault. Check the server and folder permissions.');
  return response;
}

async function commit(fn) {
  if (!vault) throw Error('Open a vault before editing.');
  const active = vault;
  const next = structuredClone(data);
  fn(next);
  await writeVault(active, next);
  if (vault !== active) throw Error('The vault was locked. Reopen to check your changes.');
  data = next;
  suggestions = detect(data.tx);
}

function parseCSV(text, a) {
  let matrix = [],
    row = [],
    v = '',
    quoted = false;
  for (let i = 0; i <= text.length; i++) {
    let c = text[i] ?? '\n';
    if (c === '"') {
      if (quoted && text[i + 1] === '"') {
        v += '"';
        i++;
      } else quoted = !quoted;
    } else if (!quoted && (c === ',' || c === '\n' || c === '\r')) {
      row.push(v.trim());
      v = '';
      if (c !== ',') {
        if (row.some(Boolean)) matrix.push(row);
        row = [];
      }
    } else v += c;
  }
  if (quoted || matrix.length < 2) throw Error('The CSV is empty or has unmatched quotes.');
  const head = matrix.shift().map((x) => x.trim().toLowerCase());
  const dateHeader = ['posting date', 'posted date', 'date'].find((h) => head.includes(h));
  const cols = [dateHeader, 'description', 'amount'].map((x) => head.indexOf(x));
  if (cols.includes(-1))
    throw Error(
      'Use Date (or Posting Date or Posted Date), Description and Amount. Expenses must be negative.',
    );

  let matches = new Map(),
    existing = new Set(data.tx.map((t) => t.source)),
    duplicates = 0,
    pending = 0,
    out = [];
  for (let [i, row] of matrix.entries()) {
    const status = row[head.indexOf('posting status')];
    if (status && status.toLowerCase() !== 'posted') {
      pending++;
      continue;
    }
    let [s, n, v] = cols.map((j) => row[j]),
      m = s?.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/),
      date = m ? m[3] + '-' + pad(m[1]) + '-' + pad(m[2]) : s;
    if (
      !n ||
      !/^\d{4}-\d\d-\d\d$/.test(date) ||
      iso(day(date)) !== date ||
      date > today ||
      date < '1900-01-01' ||
      !v
    )
      throw Error(
        'Check the date, amount and description on row ' +
          (i + 2) +
          '. Only posted transactions through today are supported.',
      );
    let amount = cents(v.replace(/(\.\d{2})0+$/, '$1'));
    if (!amount) continue;

    let base = JSON.stringify([a, date, n, amount]),
      count = matches.get(base) || 0;
    matches.set(base, count + 1);

    const legacy = base + '#' + count;
    const transactionId = row[head.indexOf('transaction id')];
    const source = transactionId ? JSON.stringify([a, transactionId]) : legacy;
    if (existing.has(source) || existing.has(legacy)) {
      duplicates++;
      continue;
    }
    existing.add(source);
    const bankCategory = row[head.indexOf('transaction category')] || '';
    const transfer =
      /\b(xfer|transfer)\b.*\b(from|to|chk|sav|checking|savings)\b/i.test(n) ||
      /^transfers?$/i.test(bankCategory);
    let cat = transfer
      ? 'Transfer'
      : amount > 0
        ? 'Income'
        : /walmart|smith.s|trader joe|grocery|whole foods/i.test(n)
          ? 'Groceries'
          : /amazon|target/i.test(n)
            ? 'Shopping'
            : /shell|chevron|uber/i.test(n)
              ? 'Transport'
              : /starbucks|restaurant|chipotle/i.test(n)
                ? 'Dining'
                : 'Other';
    out.push({ id: id(), source, date, name: n, amount, cat, a });
  }
  return { out, duplicates, pending };
}

function importVaultCSV() {
  if (!data.accounts.length) return edit('accounts', null, 'csv');
  modal(
    'Import CSV',
    select('Destination account', 'a', accts()) +
      '<label>Bank export<input type="file" name="csv" required accept=".csv,text/csv"></label>' +
      '<p class="muted">Use Date, Description and Amount columns. Posting Date or Posted Date also works. Expenses must be negative. Balance columns are ignored.</p>',

    async (f) => {
      if (f.csv.size > 5000000) throw Error('Choose a file under 5 MB.');
      let { out, duplicates, pending } = parseCSV(await f.csv.text(), f.a);
      if (!out.length)
        throw Error('No new rows. ' + duplicates + ' duplicates, ' + pending + ' unposted.');
      if (out.length > 3000)
        throw Error('Please split this export into batches of up to 3,000 rows.');

      reviewImport(f.a, out, duplicates, pending);
    },
    'Review',
  );
}

function addRows(d, accountId, rows) {
  const account = d.accounts.find((x) => x.id === accountId);
  for (const { included, ...row } of rows) {
    if (included) account.opening -= row.amount;
    if (!account.through || row.date > account.through) account.through = row.date;
    d.tx.push(row);
  }
}

function reviewImport(accountId, out, duplicates, pending) {
  const account = data.accounts.find((x) => x.id === accountId);
  const history = data.tx.filter((t) => t.a === accountId && t.source && t.source !== 'manual');
  const cutoff = account.through || sorted(history)[0]?.date;
  const first = !cutoff;
  const known = new Set(
    data.tx
      .filter((t) => isPosted(t) && t.a !== accountId && t.cat === 'Transfer')
      .map((t) => t.date + '|' + t.amount),
  );
  const items = out
    .map((t, i) => {
      const paired = known.has(t.date + '|' + -t.amount);
      const included = first || t.date < cutoff;
      return `<div class="import-row">
 <div class="between"><b>${esc(t.name)}</b>${money(t.amount)}</div>
 <small>${t.date}${paired ? ' · Possible transfer match' : ''}</small>
 <select aria-label="Category" name="r${i}">${options([...(t.amount > 0 ? ['Income'] : categories), 'Transfer', 'Skip'], t.cat)}</select>
 <label><input name="h${i}" type="checkbox" ${included ? 'checked' : ''}> Already in balance</label></div>`;
    })
    .join('');
  modal(
    'Review import',
    `
 <p>${esc(account.name)} · ${out.length} new · ${duplicates} duplicates · ${pending} unposted</p>
 <p class="muted">${first ? 'First import keeps your entered balance. Uncheck purchases or deposits made since that balance.' : 'Older than ' + cutoff + ' defaults to history. Check any same-day entries already counted.'} Review transfer suggestions. Import each side in its own account.</p>
 <div class="notice" id="projection"></div>
 <div class="scroll">${items}</div>`,
    async () => {
      const selected = selection();
      if (!selected.length) throw Error('Select at least one row.');
      await commit((d) => addRows(d, accountId, selected));
      period = month(sorted(selected)[0].date);
      dialog.close();
      go('Transactions');
      toast(selected.length + ' rows imported');
    },
    'Import',
  );
  const controls = dialog.querySelector('form').elements;
  function selection() {
    return out
      .map((row, i) => ({
        ...row,
        cat: controls['r' + i].value,
        included: controls['h' + i].checked,
      }))
      .filter((t) => t.cat !== 'Skip');
  }
  const before = amt(account);
  function preview() {
    const change = sum(selection(), (t) => (t.included ? 0 : t.amount));
    $('#projection').textContent = 'Balance: ' + usd(before) + ' → ' + usd(before + change);
  }
  dialog.querySelector('form').onchange = preview;
  preview();
}

const enc = new TextEncoder(),
  dec = new TextDecoder(),
  random = (n) => crypto.getRandomValues(new Uint8Array(n));

async function derive(pass, salt) {
  let base = await crypto.subtle.importKey('raw', enc.encode(pass), 'PBKDF2', false, [
    'deriveKey',
  ]);
  return crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt, iterations: 600000, hash: 'SHA-256' },
    base,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  );
}

async function seal(v, d) {
  let iv = random(12),
    cipher = await crypto.subtle.encrypt(
      { name: 'AES-GCM', iv },
      v.key,
      enc.encode(JSON.stringify(d)),
    );
  return new Blob([new Uint8Array([67, 79, 86, 69, 48, 49]), v.salt, iv, cipher]);
}

async function unseal(buffer, pass) {
  let bytes = new Uint8Array(buffer);
  if (![67, 79, 86, 69, 48, 49].every((b, i) => bytes[i] === b))
    throw Error('Choose a valid encrypted vault file.');
  let salt = bytes.slice(6, 22),
    iv = bytes.slice(22, 34),
    key = await derive(pass, salt);
  try {
    let d = JSON.parse(
      dec.decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv }, key, bytes.slice(34))),
    );
    if (!Object.keys(blank()).every((k) => Array.isArray(d[k]))) throw Error();
    return { d, key, salt };
  } catch {
    throw Error('The passphrase is incorrect or the file is damaged.');
  }
}

async function writeVault(v, d) {
  const headers = { 'Content-Type': 'application/octet-stream' };
  if (v.tag) headers['If-Match'] = v.tag;
  else headers['If-None-Match'] = '*';
  const response = await vaultRequest('vault', { method: 'POST', headers, body: await seal(v, d) });
  v.tag = response.headers.get('ETag');
}

async function accessVault(pass, exists) {
  if (exists) {
    const response = await vaultRequest('vault');
    const { d, key, salt } = await unseal(await response.arrayBuffer(), pass);
    return { d, v: { salt, key, tag: response.headers.get('ETag') } };
  }
  const salt = random(16);
  const v = { salt, key: await derive(pass, salt) };
  const d = blank();
  await writeVault(v, d);
  return { v, d };
}

let lastActive = Date.now();
for (let event of ['pointerdown', 'keydown', 'wheel'])
  document.addEventListener(event, () => (lastActive = Date.now()), { passive: true });
setInterval(() => {
  if (!busy && vault && Date.now() - lastActive > 900000) lock();
}, 10000);
window.addEventListener('pagehide', () => {
  if (vault) lock();
});

function lock() {
  vault = null;
  lockScreen();
}

async function writeLocal(resource, key, payload) {
  await commit(next => {
    if (resource === 'dismissed') {
      (next.dismissed ??= []).push(payload.detected);
      return;
    }
    const rows = next[resource];
    const index = rows.findIndex(row => row.id === key);
    if (!key) {
      rows.push({ ...payload, id: id() });
      return;
    }
    if (index < 0) throw Error('Record not found.');
    if (!payload) rows.splice(index, 1);
    else rows[index] = { ...rows[index], ...payload };
  });
  revision++;
  return {};
}

async function backupVault() {
  const url = URL.createObjectURL(await seal(vault, data));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'Backup-' + today + '.vault';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
