'use strict';

const $ = (s) => document.querySelector(s),
  root = $('#root'),
  dialog = $('#dialog');

const icons = {
  Overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  Accounts: 'M3 9h18L12 3z M5 12v6m5-6v6m4-6v6m5-6v6M2 21h20',
  Transactions: 'M3 7h17l-4-4M21 17H4l4 4',
  Budgets: 'M10 3a9 9 0 1 0 11 11H10zM14 2v8h8a9 9 0 0 0-8-8Z',
  Recurring: 'M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3',
  Goals: 'M21 12a9 9 0 1 1-9-9M17 12a5 5 0 1 1-5-5m0 5 6-6m0 0h3l1-3-3 0V1l-2 2v4',
  Debt: 'M3 5h18v14H3z M3 10h18 M6 15h4',
  Retirement: 'M3 3v18h18 M6 15l5-5 3 3 7-8 M16 5h5v5',
  card: 'M3 5h18v14H3zM3 10h18M6 15h4',
  Settings:
    'M10 2h4l.7 2.6 2 .9 2.6-1 2 3.5-2 2 .1 3.5 2 2.1-2 3.5-2.6-.8-2.1 1-.7 2.7h-4l-.8-2.7-2-1-2.6.8-2-3.5 2-2.1V10l-2-2 2-3.5 2.6 1 2-.9zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
  wallet:
    'M20 8V6H6a2 2 0 0 1 0-4h11v4M4 4v14a2 2 0 0 0 2 2h14v-5M21 10h-5a2.5 2.5 0 0 0 0 5h5z',
  in: 'M5 5v14h14M6 18 19 5',
  out: 'M5 19 19 5M5 5h14v14',
  right: 'm9 6 6 6-6 6',
  left: 'm15 6-6 6 6 6',
  arrow: 'M3 12h17m-6-6 6 6-6 6',
  plus: 'M5 12h14M12 5v14',
  close: 'M5 5l14 14M19 5 5 19',
  menu: 'M3 5h18M3 12h18M3 19h18',
  eye: 'M2 12Q12-5 22 12 12 29 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3',
  calendar: 'M4 5h16v16H4zM4 10h16M8 3v4M16 3v4',
  csv: 'M12 2v13m-5-5 5 5 5-5M4 15v6h16v-6',
  down: 'M5 8l7 7 7-7',
  bank: 'M2 9h20M5 12v5m7-5v5m7-5v5M2 21h20M2 9l10-6 10 6',
};

function ic(n, w = 19) {
  return (
    '<svg aria-hidden="true" width="' +
    w +
    '" height="' +
    w +
    '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    icons[n] +
    '"/></svg>'
  );
}

const esc = (s) =>
  String(s ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );

const pad = (n) => String(n).padStart(2, '0'),
  iso = (d) => [d.getFullYear(), pad(d.getMonth() + 1), pad(d.getDate())].join('-'),
  day = (s) => new Date(s + 'T12:00:00'),
  shift = (s, n) => {
    let d = day(s);
    d.setDate(d.getDate() + n);
    return iso(d);
  },
  month = (s, n = 0) => {
    let d = day(s);
    return iso(new Date(d.getFullYear(), d.getMonth() + n, 1));
  },
  fmt = (s, opts = { month: 'short', day: 'numeric' }) =>
    day(s).toLocaleDateString('en-US', opts);
let today = iso(new Date()),
  current = month(today),
  sum = (a, f = (x) => x) => a.reduce((s, x) => s + f(x), 0);
const usd = (v, k = 2) =>
  (v < 0 ? '−' : '') +
  '$' +
  (Math.abs(v) / 100).toLocaleString('en-US', {
    minimumFractionDigits: k,
    maximumFractionDigits: k,
  });
const money = (v, k = 2) => '<span class="money">' + usd(v, k) + '</span>';

function cents(v) {
  v = String(v)
    .trim()
    .replace(/[$,]/g, '')
    .replace(/^\((.*)\)$/, '-$1');
  if (!/^[+-]?\d{1,10}(\.\d{1,2})?$/.test(v))
    throw Error('Use an amount with up to two decimal places.');
  return Math.round(Number(v) * 100);
}

const categories = [
    'Housing',
    'Groceries',
    'Dining',
    'Transport',
    'Shopping',
    'Utilities',
    'Entertainment',
    'Health',
    'Travel',
    'Other',
    'Uncategorized',
    'Debt Settlement',
  ],
  colors = [
    '#008c7a',
    '#58c9b2',
    '#7285eb',
    '#f6b665',
    '#b296e8',
    '#e98071',
    '#669bc4',
    '#88a45d',
    '#dd91b4',
    '#b6bfce',
    '#8793a8',
    '#d26936',
  ];

const blank = () => ({
  accounts: [],
  tx: [],
  budgets: [],
  bills: [],
  goals: [],
  debts: [],
  retirement: [],
});

try {
  document.body.classList.toggle('dark', localStorage.getItem('darkMode') === 'true');
} catch {}
let data = blank(),
  health = null,
  page = 'Overview',
  period = current,
  range = 6,
  query = '',
  catFilter = '',
  acctFilter = '',
  limit = 60,
  localVault = false,
  unlocked = false,
  polling = false,
  revision = 0,
  busy = false;

const endDate = () => (period === current ? today : shift(month(period, 1), -1)),
  entries = (m = period) => data.tx.filter((t) => t.date >= m && t.date < month(m, 1)),
  isPosted = (t) => t.status !== 'pending' && t.source !== 'gmail_alert',
  isFlow = (t) => isPosted(t) && t.cat !== 'Transfer',
  income = (rows) =>
    sum(
      rows.filter((t) => isFlow(t) && t.amount > 0),
      (t) => t.amount,
    ),
  spent = (rows) =>
    -sum(
      rows.filter((t) => isFlow(t) && t.amount < 0),
      (t) => t.amount,
    ),
  amt = (a, date = today) =>
    a.opening +
    sum(
      data.tx.filter((t) => isPosted(t) && t.date <= date && (t.a === a.id || t.to === a.id)),
      (t) => (t.a === a.id ? t.amount : -t.amount),
    );

function totalBalance(date) {
  return sum(data.accounts, (a) => amt(a, date));
}

function groups(rows) {
  return categories
    .map((name, i) => ({
      name,
      value: spent(rows.filter((t) => t.cat === name)),
      color: colors[i],
    }))
    .filter((x) => x.value)
    .sort((a, b) => b.value - a.value);
}

const btn = (label, act, cls = 'btn', icon = '') =>
    '<button type="button" class="' +
    cls +
    '" data-do="' +
    esc(act) +
    '">' +
    (icon ? ic(icon, 17) : '') +
    label +
    '</button>',
  iconBtn = (n, act, label, cls = 'icon') =>
    '<button title="' +
    label +
    '" aria-label="' +
    label +
    '" class="' +
    cls +
    '" type="button" data-do="' +
    act +
    '">' +
    ic(n) +
    '</button>',
  link = (label, act) => btn(label + ic('arrow', 15), act, 'link'),
  empty = (s, a = '', l = 'Add') =>
    '<div class="empty">' + s + (a ? btn(l, a) : '') + '</div>';

const navs = [
  ['', 'Overview', 'Accounts', 'Transactions'],
  ['Planning', 'Budgets', 'Recurring', 'Goals'],
];
const nav = (n) => btn(n, 'nav:' + n, 'nav ' + (page === n ? 'active' : ''), n);

async function api(route, method = 'GET', payload) {
  const headers = { 'X-Session-Token': document.querySelector('meta[name=session]').content };
  if (payload !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/' + route, {
    method,
    cache: 'no-store',
    headers,
    body: JSON.stringify(payload),
  });
  if (response.status === 401 && !route.startsWith('auth')) {
    lockScreen();
    throw new DOMException('Dashboard locked', 'AbortError');
  }
  if (route === 'auth' && response.status === 404) {
    const status = await api('status');
    if (typeof status.exists !== 'boolean') throw Error('Unsupported server.');
    if (!localVault) {
      await new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = '/dist/vault.js';
        script.onload = resolve;
        script.onerror = reject;
        document.head.append(script);
      });
      localVault = true;
    }
    return { configured: status.exists, unlocked: false };
  }
  let result;
  try {
    result = await response.json();
  } catch {
    throw Error(response.ok ? 'Invalid server response.' : 'Request failed (' + response.status + ').');
  }
  if (!result || typeof result !== 'object') throw Error('Invalid server response.');
  if (!response.ok) throw Error(result.error || 'Request failed.');
  return result;
}

function applySnapshot(snapshot) {
  data = { ...blank(), ...snapshot };
  suggestions = detect(data.tx);
  revision++;
}

async function openDashboard() {
  const snapshot = await api('snapshot');
  applySnapshot(snapshot);
  unlocked = true;
  period = current;
  go(data.accounts.length ? 'Overview' : 'Accounts');
  if (!busy && page === 'Overview') poll();
}

async function startScreen() {
  document.title = 'Dashboard login';
  document.body.classList.remove('open');
  root.innerHTML =
    '<section class="start-screen"><div class="card start-card" id="login">Checking login…</div></section>';
  const panel = $('#login');
  if (location.protocol === 'file:') {
    panel.textContent = 'Run Start.cmd on Windows or python3 -I -B localhost.py on Linux, then open the address it prints.';
    return;
  }
  try {
    const auth = await api('auth');
    if (!panel.isConnected) return;
    if (typeof auth.configured !== 'boolean' || typeof auth.unlocked !== 'boolean') throw Error('Unsupported server.');
    if (auth.unlocked) return await openDashboard();
    const exists = auth.configured;
    const setup = localVault
      ? 'Use at least 12 characters. This password encrypts your local vault. There is no password recovery.'
      : 'Use at least 12 characters. This password protects access to the dashboard.';
    panel.innerHTML = `
 <span class="bubble">${ic('lock', 22)}</span>
 <h1>${exists ? 'Welcome back' : 'Create a password'}</h1>
 <p>${exists ? 'Unlock your local dashboard.' : setup}</p>
 <form autocomplete="off">
 <label>Password<input name="pass" required type="password" minlength="12" autocomplete="${exists ? 'current-password' : 'new-password'}"></label>
 ${exists ? '' : '<label>Confirm password<input name="check" required type="password" minlength="12" autocomplete="new-password"></label>'}
 <div id="err" role="alert"></div>
 <button class="btn primary full">${exists ? 'Unlock' : 'Create password'}</button>
 </form>`;
    panel.querySelector('form').onsubmit = async (e) => {
      e.preventDefault();
      if (busy) return;
      busy = true;
      const form = e.target;
      form.querySelector('button').disabled = true;
      try {
        const f = new FormData(form);
        const pass = f.get('pass');
        if (!exists && pass !== f.get('check')) throw Error('Passwords do not match.');
        if (localVault) {
          const result = await accessVault(pass, exists);
          if (!panel.isConnected) return;
          vault = result.v;
          applySnapshot(result.d);
          lastActive = Date.now();
          unlocked = true;
          period = current;
          go(data.accounts.length ? 'Overview' : 'Accounts');
          return;
        }
        await api(exists ? 'auth/unlock' : 'auth/setup', 'POST', { password: pass });
        if (panel.isConnected) await openDashboard();
      } catch (error) {
        if (panel.isConnected) panel.querySelector('#err').textContent = error.message;
      } finally {
        busy = false;
        form.querySelector('button').disabled = false;
        if (unlocked && page === 'Overview') poll();
      }
    };
  } catch {
    if (panel.isConnected) panel.textContent = 'Check that the local dashboard server is running and reload.';
  }
}

function render() {
  if (!unlocked) return startScreen();

  document.title = page;
  let fresh = iso(new Date());
  if (fresh !== today) {
    today = fresh;
    suggestions = detect(data.tx);
    if (period === current) period = month(today);
    current = month(today);
  }
  let dated = ['Overview', 'Transactions', 'Budgets'].includes(page);

  const tracking = Array.isArray(data.settlement_program);
  const readOnly = page === 'Debt' || page === 'Retirement';
  let primary = {
    Accounts: ['Add account', 'accounts'],
    Budgets: ['Set budget', 'budgets'],
    Recurring: ['Add bill', 'bills'],
    Goals: ['Add goal', 'goals'],
  }[page] || ['Add transaction', 'tx'];

  document.body.classList.remove('open');
  root.innerHTML =
    '<div class="shade" data-do="menu"></div><aside>' +
    (tracking ? [...navs, ['Tracking', 'Debt', 'Retirement']] : navs)
      .map(
        ([h, ...list]) =>
          (h ? '<div class="navtitle">' + h + '</div>' : '') + list.map(nav).join(''),
      )
      .join('') +
    '<div class="bottom">' +
    nav('Settings') +
    '<button class="user" data-do="workspace"><span class="bubble">' +
    ic('lock') +
    '</span><div class="grow"><b>' +
    'Dashboard access' +
    '</b><small>' +
    'Saved locally' +
    '</small></div>' +
    ic('right', 15) +
    '</button></div></aside><main><div class="content"><div class="head"><div class="flex">' +
    iconBtn('menu', 'menu', 'Menu', 'icon menu') +
    '<h1>' +
    page +
    '</h1>' +
    btn('Lock', 'workspace', 'link mobile', 'lock') +
    '</div><div class="actions">' +
    (dated
      ? '<div class="btn date">' +
        iconBtn('left', 'prev', 'Previous month', '') +
        btn(fmt(period, { month: 'long', year: 'numeric' }), 'month', 'month') +
        iconBtn('right', 'next', 'Next month', '') +
        '</div>'
      : '') +
    btn(document.body.classList.contains('dark') ? 'Light' : 'Dark', 'theme', 'btn') +
    (readOnly ? '' : '<button class="btn primary" data-do="edit:' +
    primary[1] +
    '" aria-label="' +
    primary[0] +
    '" title="' +
    primary[0] +
    '">' +
    ic('plus', 18) +
    '<span>' +
    primary[0] +
    '</span></button>') + '</div></div><section id="body"></section></div></main>';
  if (dated) {
    $('[data-do=next]').disabled = period === current;
    $('[data-do=prev]').disabled = period <= '1900-01-01';
  }
  $('#body').innerHTML =
    page === 'Debt' ? debtView() :
    page === 'Retirement' ? retirementView() :
    page === 'Overview'
      ? overview()
      : page === 'Transactions'
        ? transactions()
        : page === 'Settings'
          ? settings()
          : collection();
  if ($('#plot')) drawChart();
  if ($('#search')) filterRows();
}

function go(n) {
  page = n;
  catFilter = acctFilter = query = '';
  limit = 60;
  render();
  window.scrollTo(0, 0);
}

function line(values, w, h, pad = 0, lo = Math.min(...values), hi = Math.max(...values)) {
  let pts = values.map((v, i) => [
    pad + (i * (w - pad * 2)) / Math.max(1, values.length - 1),
    h - pad - ((v - lo) * (h - pad * 2)) / (hi - lo || 1),
  ]);
  let path = 'M' + pts[0];
  pts.slice(1).forEach(([x, y], i) => {
    let [a, b] = pts[i];
    path += ' C' + [a + (x - a) * 0.4, b, x - (x - a) * 0.4, y, x, y];
  });
  return { pts, path };
}

function grad(key, color) {
  return (
    '<defs><linearGradient id="' +
    key +
    '" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' +
    color +
    '" stop-opacity=".24"/><stop offset="100%" stop-color="' +
    color +
    '" stop-opacity="0"/></linearGradient></defs>'
  );
}

function metric(label, icon, value, last, col, idx, act) {
  let pct = last ? (100 * (value - last)) / Math.abs(last) : 0;
  return (
    '<button class="card metric" data-do="' +
    act +
    '"><div class="flex"><span class="tile" style="background:' +
    col +
    '19;color:' +
    col +
    '">' +
    ic(icon, 18) +
    '</span>' +
    label +
    '</div><div class="big ' +
    (Math.abs(value) >= 1e7 ? 'long' : '') +
    '">' +
    money(value) +
    '</div><div class="delta">' +
    (last
      ? '<span class="tag money ' +
        ((idx === 2 ? pct > 0 : pct < 0) ? 'down' : '') +
        '">' +
        ic(pct < 0 ? 'in' : 'out', 12) +
        Math.abs(pct).toFixed(1) +
        '%</span> vs last month'
      : 'No prior comparison') +
    '</div></button>'
  );
}

function overview() {
  let now = entries(),
    past = entries(month(period, -1)),
    end = endDate(),
    prev = shift(period, -1);
  let summary =
    metric(
      'Total balance',
      'wallet',
      totalBalance(end),
      totalBalance(prev),
      '#009982',
      0,
      'net',
    ) +
    metric('Income', 'in', income(now), income(past), '#6577e7', 1, 'filter:Income') +
    metric('Spending', 'out', spent(now), spent(past), '#f38859', 2, 'filter:Spending');
  return (
    '<div class="summary">' +
    summary +
    '</div><div class="grid"><div class="card"><div class="between"><h2>Balance history</h2><div class="switch">' +
    [1, 3, 6, 12]
      .map((n) => btn(n === 12 ? '1Y' : n + 'M', 'range:' + n, range === n ? 'on' : ''))
      .join('') +
    '</div></div><div id="plot" class="plot"></div></div><div class="card column"><div class="between"><h2>Spending by category</h2>' +
    iconBtn('right', 'breakdown', 'View spending breakdown', 'link') +
    '</div>' +
    donut(now) +
    '</div></div><div class="grid"><div class="card"><div class="between"><h2>Recent transactions</h2>' +
    link('View all', 'nav:Transactions') +
    '</div><div class="rows">' +
    (sorted(now).slice(0, 5).map(txRow).join('') ||
      empty('No transactions this month.', 'edit:tx', 'Add transaction')) +
    '</div></div><div class="card"><div class="between"><h2>Upcoming bills</h2>' +
    link('View all', 'nav:Recurring') +
    '</div><div class="rows">' +
    (bills().slice(0, 5).map(billRow).join('') ||
      empty('No bills scheduled.', 'edit:bills', 'Add bill')) +
    '</div></div></div>' + gmailHealth()
  );
}

function donut(rows) {
  let total = spent(rows),
    list = groups(rows);
  if (!total) return empty('No spending this month.', 'edit:tx', 'Add transaction');
  if (list.length > 5) {
    let main = list.filter((x) => x.name !== 'Other').slice(0, 4);
    list = [
      ...main,
      {
        name: 'Other',
        value: total - sum(main, (x) => x.value),
        color: '#b296e8',
        more: true,
      },
    ];
  }
  let offset = 0;
  return (
    '<div class="piebox"><div class="pie"><svg viewBox="0 0 120 120">' +
    list
      .map((x, i) => {
        let len = (100 * x.value) / total,
          gap = list.length === 1 ? 0 : Math.min(0.62, len * 0.12),
          s =
            '<circle cx="60" cy="60" r="51" transform="rotate(-90 60 60)" pathLength="100" fill="none" stroke="' +
            (list.length > 4 ? colors[i] : x.color) +
            '" stroke-width="16" stroke-dasharray="' +
            (len - gap) +
            ' 100" stroke-dashoffset="' +
            -offset +
            '"/>';
        offset += len;
        return s;
      })
      .join('') +
    '</svg><div class="middle"><small>Total spent</small><b>' +
    money(total, 0) +
    '</b></div></div><div class="legend">' +
    list
      .map((x, i) =>
        btn(
          '<i class="dot" style="background:' +
            (list.length > 4 ? colors[i] : x.color) +
            '"></i>' +
            esc(x.name) +
            '<strong>' +
            money(x.value, 0) +
            '</strong>',
          x.more ? 'breakdown' : 'filter:' + x.name,
          '',
        ),
      )
      .join('') +
    '</div></div>'
  );
}

function drawChart() {
  let el = $('#plot');
  if (!el) return;
  let finish = endDate(),
    start = range === 1 ? shift(finish, -29) : month(finish, 1 - range),
    days = Math.round((day(finish) - day(start)) / 86400000),
    N = Math.min(days, range === 12 ? 90 : range === 6 ? 62 : 44);
  let dates = Array.from({ length: N + 1 }, (_, i) =>
      shift(start, Math.round((i * days) / N)),
    ),
    values = dates.map(totalBalance);
  let w = el.clientWidth,
    h = el.clientHeight,
    l = w < 400 ? 46 : 54,
    r = 10,
    ht = h - 33,
    top = 8,
    W = w - l - r,
    H = ht - top;
  let min = Math.min(...values),
    max = Math.max(...values),
    step = Math.max(100, Math.ceil((max - min) / 4)),
    order = 10 ** Math.floor(Math.log10(step));
  step = (Math.ceil((step / order) * 2) / 2) * order;
  let lo = Math.floor(min / step) * step,
    hi = lo + step * 4;
  if (hi < max) {
    hi += step;
  }
  if (min === max) {
    lo = min - 20000;
    hi = max + 20000;
  }
  let { path, pts } = line(values, W, H, 0, lo, hi),
    labels = '',
    count = w < 430 ? 4 : 6;
  for (let i = 0; i <= 4; i++) {
    let y = (H * i) / 4,
      v = (hi - ((hi - lo) * i) / 4) / 100;
    labels +=
      '<path d="M0 ' +
      y +
      'h' +
      W +
      '" stroke="#e3e8ec" stroke-dasharray="4 4"/><text class="money" x="-12" y="' +
      (y + 4) +
      '" text-anchor="end">' +
      (v < 0 ? '−' : '') +
      '$' +
      (Math.abs(v) >= 1000
        ? +(Math.abs(v) / 1000).toFixed(2) + 'k'
        : +Math.abs(v).toFixed(1)) +
      '</text>';
  }
  for (let i = 0; i < count; i++) {
    let j = Math.round((i * N) / (count - 1));
    let tick =
      range > 3 ? month(start, Math.round((i * (range - 1)) / (count - 1))) : dates[j];
    labels +=
      '<text text-anchor="' +
      (!i ? 'start' : i === count - 1 ? 'end' : 'middle') +
      '" x="' +
      pts[j][0] +
      '" y="' +
      (H + 26) +
      '">' +
      fmt(tick, range > 3 ? { month: 'short' } : { month: 'short', day: 'numeric' }) +
      '</text>';
  }
  el.innerHTML =
    '<svg viewBox="0 0 ' +
    w +
    ' ' +
    h +
    '">' +
    grad('trend', '#00ac8f') +
    '<g transform="translate(' +
    l +
    ' ' +
    top +
    ')" fill="#7c8998" font-size="11.5">' +
    labels +
    '<path fill="url(#trend)" d="' +
    path +
    ' V' +
    H +
    'H0Z"/><path fill="none" stroke="#009982" stroke-width="2.8" stroke-linecap="round" d="' +
    path +
    '"/><path id="cursor" stroke="#6ecbbb" stroke-dasharray="4 4"/><circle id="point" cx="' +
    W +
    '" cy="' +
    pts[N][1] +
    '" r="5.5" fill="#009982" stroke="white" stroke-width="2.5"/></g></svg><div class="tip" hidden></div>';
  let tip = el.querySelector('.tip'),
    pt = $('#point');
  el.onpointermove = (e) => {
    let j = Math.max(
        0,
        Math.min(N, Math.round(((e.clientX - el.getBoundingClientRect().left - l) / W) * N)),
      ),
      [x, y] = pts[j];
    pt.setAttribute('cx', x);
    pt.setAttribute('cy', y);
    $('#cursor').setAttribute('d', 'M' + x + ' 0V' + H);
    tip.hidden = false;
    tip.innerHTML =
      '<small>' +
      fmt(dates[j], { month: 'short', year: 'numeric', day: 'numeric' }) +
      '</small><b>' +
      usd(values[j]) +
      '</b>';
    tip.style.left =
      Math.min(w - tip.offsetWidth, Math.max(0, l + x - tip.offsetWidth / 2)) + 'px';
    tip.style.top = (y < 60 ? y + 20 : y - 55) + 'px';
  };
  el.onpointerleave = () => {
    pt.setAttribute('cx', W);
    pt.setAttribute('cy', pts[N][1]);
    $('#cursor').removeAttribute('d');
    tip.hidden = true;
  };
}
window.addEventListener('resize', drawChart);

const sorted = (a) =>
  a
    .slice()
    .reverse()
    .sort((a, b) => b.date.localeCompare(a.date));

function logo(n) {
  let k = n.toLowerCase(),
    a = [
      [
        'amazon',
        '#172638',
        'white',
        '<span style="font:700 25px Georgia;line-height:20px;border-bottom:3px solid orange;border-radius:40%;padding:0 3px 2px">a</span>',
      ],
      ['starbucks', '#00764a', 'white', '✦'],
      ['whole foods', '#e4f1de', '#317141', 'WF'],
      ['shell', '#ffdc3c', '#c5442d', 'S'],
      ['target', '#fbe9e9', '#d12e38', '◉'],
      ['netflix', '#141414', '#fa1827', 'N'],
      [
        'spotify',
        '#1ed760',
        '#111',
        '<svg width="25" height="25" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2.1"><path d="M3 8Q13 5 21 10M4 12Q12 9 20 14M5 16Q11 14 18 18"/></svg>',
      ],
      ['auto insurance', '#e9edff', '#6476d7', ic('card')],
      ['internet', '#fff0df', '#e48036', ic('Recurring')],
      ['payroll', '#d9f5e8', '#06805c', ic('Accounts')],
    ].find((x) => k.includes(x[0]));
  return a
    ? '<span class="logo" style="background:' +
        a[1] +
        ';color:' +
        a[2] +
        '">' +
        a[3] +
        '</span>'
    : '<span class="logo">' + esc(n[0]?.toUpperCase()) + '</span>';
}

function txRow(t) {
  const badge = t.source === 'gmail_alert' ? 'Unmatched Gmail alert' :
    t.status === 'pending' ? 'Pending' : '';
  let a = data.accounts.find((x) => x.id === t.a),
    dest = data.accounts.find((x) => x.id === t.to);
  return btn(
    logo(t.name) +
      '<div class="grow ellipsis"><b>' +
      esc(t.name) +
      '</b><small class="ellipsis">' +
      fmt(t.date) +
      ' · ' +
      esc(a?.name) +
      (dest ? ' → ' + esc(dest.name) : '') +
      '</small>' +
      (badge ? '<span class="pill">' + badge + '</span>' : '') +
      '</div><div class="cat"><span class="pill">' +
      esc(t.cat) +
      '</span></div><b class="right num ' +
      (t.amount > 0 ? 'up' : '') +
      '">' +
      (t.amount > 0 ? '+' : '') +
      money(t.amount) +
      '</b>',
    'edit:tx:' + t.id,
    'row',
  );
}

const frequencies = { Weekly: 52, Biweekly: 26, Monthly: 12, Quarterly: 4, Yearly: 1 };
const merchant = (name) => name.toLowerCase()
  .replace(/\b(?:pos|debit|purchase|recurring|payment|autopay|card)\b/g, '')
  .replace(/\d{4,}/g, '')
  .replace(/[^\p{L}\p{N}]/gu, '');

function detect(rows) {
  const groups = new Map();
  for (const t of rows) {
    if (!isPosted(t) || t.amount >= 0 || t.date > today || t.cat === 'Transfer' ||
        /\b(?:transfer|xfer|internal transfer|credit card payment|card payoff)\b/i.test(t.name)) continue;
    const key = merchant(t.name);
    if (!key) continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(t);
  }
  const results = new Map();
  for (const [key, payments] of groups) {
    payments.sort((a, b) => b.date.localeCompare(a.date));
    for (const cycle of Object.keys(frequencies)) {
      const interval = 365.25 / frequencies[cycle];
      const tolerance = interval < 20 ? 2 : interval < 40 ? 4 : 7;
      for (let i = 0; i < payments.length; i++) {
        const latest = payments[i];
        if (day(today) - day(latest.date) > interval * 1.6 * 86400000) break;
        let previous = latest;
        let count = 1;
        let increase = 0;
        for (let j = i + 1; j < payments.length; j++) {
          const older = payments[j];
          const gap = Math.round((day(previous.date) - day(older.date)) / 86400000);
          if (gap > interval + tolerance) break;
          if (Math.abs(gap - interval) > tolerance ||
              Math.abs(older.amount - previous.amount) > Math.max(50, -older.amount * 0.2)) continue;
          if (count === 1) increase = older.amount - latest.amount;
          previous = older;
          count++;
        }
        if (count < (cycle === 'Yearly' || cycle === 'Quarterly' ? 2 : 3)) continue;
        const existing = results.get(key);
        if (!existing || count > existing.count) {
          results.set(key, { name: latest.name, amount: -latest.amount, cycle,
            due: nextBill({ cycle, due: latest.date }, shift(today, 1)), detected: key, count, increase });
        }
        break;
      }
    }
  }
  return [...results.values()];
}

let suggestions = [];

function nextBill(b, start = today) {
  let date = b.due;
  if (date >= start) return date;
  if (b.cycle === 'Weekly' || b.cycle === 'Biweekly') {
    const days = b.cycle === 'Weekly' ? 7 : 14;
    return shift(date, days * Math.ceil(Math.round((day(start) - day(date)) / 86400000) / days));
  }
  let times =
      (day(start).getFullYear() - day(date).getFullYear()) * 12 +
      day(start).getMonth() -
      day(date).getMonth(),
    n = b.cycle === 'Yearly' ? 12 : b.cycle === 'Quarterly' ? 3 : 1;
  for (let i = Math.floor(times / n) * n; ; i += n) {
    let m = month(date, i),
      s = shift(m, Math.min(day(date).getDate(), day(shift(month(m, 1), -1)).getDate()) - 1);
    if (s >= start) return s;
  }
}

function bills() {
  return data.bills
    .map((b) => {
      const match = suggestions.find(t => t.detected === (b.detected || merchant(b.name)));
      return { ...b, next: nextBill(b), increase: match ? match.amount - b.amount : 0 };
    })
    .sort((a, b) => a.next.localeCompare(b.next));
}

function costs(annual) {
  return money(Math.round(annual / 12)) + ' / month · ' + money(annual) + ' / year';
}

function recurring() {
  const scheduled = bills();
  const known = new Set(data.dismissed || []);
  for (const bill of scheduled) {
    known.add(merchant(bill.name));
    known.add(bill.detected);
  }
  const review = suggestions.map((b, index) => {
    if (known.has(b.detected)) return '';
    return billRow({ ...b, next: b.due, index }) +
      '<div class="tools">' + btn('Confirm', 'confirm:' + index, 'btn primary') +
      btn('Edit', 'suggest:' + index, 'btn') + btn('Dismiss', 'dismiss:' + index, 'btn') + '</div>';
  }).join('');
  return '<div class="card single"><h2>Likely subscriptions and recurring payments</h2>' +
    (review || '<p class="muted">No payments to review.</p>') +
    '<h2>Upcoming bills</h2><p class="muted">Estimated total · ' +
    costs(sum(scheduled, b => b.amount * frequencies[b.cycle])) + '</p>' +
    (scheduled.map(billRow).join('') || empty('Track a subscription or regular payment.', 'edit:bills', 'Add bill')) +
    '</div>';
}

function billRow(b) {
  return btn(
    '<div class="day"><small>' +
      fmt(b.next, { month: 'short' }) +
      '</small>' +
      day(b.next).getDate() +
      '</div>' +
      logo(b.name) +
      '<div class="grow ellipsis"><b>' +
      esc(b.name) +
      '</b><small>' +
      esc(b.cycle) + ' · ' + b.next +
      (page === 'Recurring' ? '<br>' + costs(b.amount * frequencies[b.cycle]) : '') +
      (b.count ? '<br>' + b.count + ' payments' : '') +
      (b.increase > 0 ? ' · Up ' + money(b.increase) : '') +
      '</small></div><b class="num">' +
      money(b.amount) +
      '</b>',
    b.count ? 'suggest:' + b.index : 'edit:bills:' + b.id,
    'row',
  );
}

function options(a, v = '') {
  return a
    .map((x) => {
      let [key, label] = Array.isArray(x) ? x : [x, x];
      return (
        '<option value="' +
        esc(key) +
        '" ' +
        (key === v ? 'selected' : '') +
        '>' +
        esc(label) +
        '</option>'
      );
    })
    .join('');
}
const accts = () => data.accounts.map((a) => [a.id, a.name]);

function transactions() {
  return (
    '<div class="card"><div class="tools"><input placeholder="Search transactions" id="search" autocomplete="off" spellcheck="false" aria-label="Search transactions" value="' +
    esc(query) +
    '"><select id="category" aria-label="Category">' +
    options(
      [['', 'All categories'], 'Spending', 'Income', 'Transfer', ...categories],
      catFilter,
    ) +
    '</select><select id="account" aria-label="Account">' +
    options([['', 'All accounts'], ...accts()], acctFilter) +
    '</select>' +
    btn('Import CSV', 'import', 'btn', 'csv') +
    '</div><div id="results"></div></div>'
  );
}

function filterRows() {
  let a = sorted(entries()).filter(
    (t) =>
      (!catFilter ||
        (catFilter === 'Spending' ? isFlow(t) && t.amount < 0 : t.cat === catFilter)) &&
      (!acctFilter || acctFilter === t.a || acctFilter === t.to) &&
      t.name.toLowerCase().includes(query.toLowerCase()),
  );
  $('#results').innerHTML =
    '<div class="between muted"><span>' +
    a.length +
    ' transactions</span><span>Net flow ' +
    money(income(a) - spent(a)) +
    '</span></div><div class="rows">' +
    (a.slice(0, limit).map(txRow).join('') || empty('No matching transactions.')) +
    '</div>' +
    (a.length > limit ? btn('Show more', 'more', 'btn full') : '');
}
root.oninput = (e) => {
  if (e.target.id === 'search') {
    query = e.target.value;
    limit = 60;
    filterRows();
  }
};
root.onchange = (e) => {
  if (!['account', 'category'].includes(e.target.id)) return;
  if (e.target.id === 'account') acctFilter = e.target.value;
  if (e.target.id === 'category') catFilter = e.target.value;
  limit = 60;
  filterRows();
};

const collections = {
  Accounts: 'accounts',
  Budgets: 'budgets',
  Recurring: 'bills',
  Goals: 'goals',
};
const singular = {
  accounts: 'account',
  tx: 'transaction',
  budgets: 'budget',
  goals: 'goal',
  bills: 'bill',
};

function progress(val, total, c = '#009982') {
  return (
    '<div class="bar"><i style="width:' +
    Math.max(0, Math.min(100, (val / total) * 100)) +
    '%;background:' +
    c +
    '"></i></div>'
  );
}

function detailRow(label, value) {
  return '<div class="row"><span class="grow">' + esc(label) + '</span><b>' + value + '</b></div>';
}

function debtView() {
  const programs = (data.settlement_program || []).map(program =>
    '<div class="card"><h2>' + esc(program.provider_name) + '</h2>' +
    detailRow('Escrow balance', money(program.escrow_balance_cents)) +
    detailRow('Monthly draft', money(program.monthly_draft_cents)) +
    detailRow('Draft day', esc(program.draft_day ?? 'Not set')) +
    detailRow('Settlement fee', program.settlement_fee_bps == null ? 'Not set' : esc(program.settlement_fee_bps / 100) + '%') + '</div>'
  );
  const debts = data.debts.map(debt =>
    '<div class="card"><div class="between"><h2>' + esc(debt.creditor_name) +
    '</h2><span class="pill">' + esc(debt.status.replaceAll('_', ' ')) + '</span></div>' +
    detailRow('Original debt', money(debt.original_enrolled_cents)) +
    detailRow('Reported balance', debt.current_reported_cents == null ? 'Not reported' : money(debt.current_reported_cents)) +
    (debt.negotiated_settlement_cents == null ? '' :
      detailRow('Negotiated settlement', money(debt.negotiated_settlement_cents))) + '</div>'
  );
  return '<div class="cards">' + (programs.join('') || '<div class="card">No settlement program.</div>') +
    '</div><h2 style="margin:24px 0 12px">Enrolled debts</h2><div class="cards">' +
    (debts.join('') || '<div class="card">No enrolled debts.</div>') + '</div>';
}

function retirementView() {
  const accounts = new Map();
  for (const snapshot of data.retirement) {
    const name = snapshot.account_name;
    if (!accounts.has(name)) accounts.set(name, []);
    accounts.get(name).push(snapshot);
  }
  if (!accounts.size) return '<div class="card">' + empty('No retirement snapshots yet.') + '</div>';
  const cards = [];
  for (const [name, snapshots] of accounts) {
    snapshots.sort((a, b) => b.as_of_date.localeCompare(a.as_of_date));
    const latest = snapshots[0];
    const values = snapshots.map(s => s.balance_cents).reverse();
    const chart = values.length > 1
      ? '<svg viewBox="0 0 320 90" role="img" aria-label="Balance history"><path fill="none" stroke="#009982" stroke-width="3" d="' +
        line(values, 320, 90, 5).path + '"/></svg>'
      : '';
    cards.push('<div class="card"><h2>' + esc(name) + '</h2>' +
      detailRow('Latest balance', money(latest.balance_cents)) + chart +
      (latest.contribution_bps == null ? '' : detailRow('Contribution', esc(latest.contribution_bps / 100) + '%')) +
      (latest.employer_match_cap_bps == null ? '' : detailRow('Employer match cap', esc(latest.employer_match_cap_bps / 100) + '%')) +
      '<h3>Snapshots</h3>' + snapshots.map(s => detailRow(s.as_of_date, money(s.balance_cents))).join('') +
      '</div>');
  }
  return '<div class="cards">' + cards.join('') + '</div>';
}

function gmailHealth() {
  if (!health?.gmail) return '';
  const gmail = health.gmail;
  const latest = gmail.latest_received_at ? new Date(gmail.latest_received_at).toLocaleString() : 'No emails yet';
  return '<div class="card"><h2>Gmail activity</h2>' +
    detailRow('Emails processed', esc(gmail.total_processed)) +
    detailRow('Awaiting CSV match', esc(gmail.awaiting_csv_link)) +
    detailRow('Aged unmatched alerts', esc(health.pending?.aged_placeholders?.length ?? 'Unavailable')) +
    detailRow('Latest email', esc(latest)) + '</div>';
}

function collection() {
  let k = collections[page],
    list = data[k],
    s = '',
    todayRows = entries();
  if (k === 'bills') return recurring();
  let intro = {
    accounts:
      'Balances include the opening amount and all recorded transactions through today.',
    goals:
      'Track money already set aside. These amounts do not increase your account balances.',
    budgets: 'Monthly limits repeat across months. Select a category to see its transactions.',
  }[k];
  if (k === 'accounts' && !list.length)
    return (
      '<div class="card single"><h2>Add your first account</h2>' +
      '<p>Use a nickname like Checking. No bank login or account number is needed.</p>' +
      '<div class="tools">' +
      btn('Import CSV', 'import', 'btn primary', 'csv') +
      btn('Add account manually', 'edit:accounts', 'btn', 'plus') +
      '</div></div>'
    );
  if (k === 'accounts') s = btn('Import CSV', 'import', 'btn', 'csv');
  return (
    '<div class="between wrap" style="margin-bottom:20px"><div class="muted">' +
    intro +
    '</div>' +
    s +
    '</div><div class="cards">' +
    (list
      .map((x) => {
        let v =
            k === 'budgets'
              ? spent(todayRows.filter((t) => t.cat === x.name))
              : k === 'accounts'
                ? amt(x)
                : x.amount,
          t = x.target;
        let bottom =
          k === 'accounts'
            ? link('Transactions', 'acct:' + x.id)
            : progress(v, t, k === 'budgets' && v > t ? '#e5754e' : '#009982') +
              '<div class="between muted"><span>' +
              Math.round((v / t) * 100) +
              '% ' +
              (k === 'goals' ? 'saved' : 'used') +
              '</span><span>' +
              money(Math.abs(t - v)) +
              (v > t ? ' over' : ' left') +
              '</span></div>' +
              (k === 'budgets'
                ? '<div class="spacer">' + link('View spending', 'filter:' + x.name) + '</div>'
                : '');
        return (
          '<div class="card"><div class="between"><h2>' +
          esc(x.name) +
          '</h2>' +
          btn('Edit', 'edit:' + k + ':' + x.id, 'link') +
          '</div><div class="big">' +
          money(v) +
          (x.target ? '<span class="muted"> / ' + money(t) + '</span>' : '') +
          '</div>' +
          bottom +
          '</div>'
        );
      })
      .join('') ||
      '<div class="card">' +
        empty('No records yet.', 'edit:' + k, 'Add ' + singular[k]) +
        '</div>') +
    '</div>'
  );
}

function settings() {
  if (localVault) return '<div class="card single"><h2>Personal vault</h2>' +
    '<p>Your encrypted records are saved in data/finance.vault.</p>' +
    btn('Lock dashboard', 'lock', 'btn primary', 'lock') +
    btn('Save backup', 'backup', 'btn', 'csv') + '</div>';
  return '<div class="card single"><h2>Dashboard access</h2>' +
    '<p>The server locks the dashboard after inactivity. Your password controls access to the web interface.</p>' +
    btn('Lock dashboard', 'lock', 'btn primary', 'lock') +
    '<h2>Local storage</h2><p>Financial records are stored in finance.db. Use a VeraCrypt container for the data folder to encrypt files on disk.</p></div>';
}

function modal(title, body, onSave, label = 'Save', extra = '') {
  dialog.innerHTML =
    '<div class="between"><h2>' +
    esc(title) +
    '</h2>' +
    iconBtn('close', 'close', 'Close') +
    '</div><form autocomplete="off" spellcheck="false">' +
    body +
    '<div id="err" role="alert"></div>' +
    (onSave
      ? '<div class="footer">' +
        extra +
        btn('Cancel', 'close') +
        '<button class="btn primary">' +
        label +
        '</button></div>'
      : '') +
    '</form>';
  if (!dialog.open) dialog.showModal();
  dialog.querySelector('form').onsubmit = async (e) => {
    e.preventDefault();
    if (busy || !onSave) return;
    busy = true;
    let submit = e.submitter;
    if (submit) submit.disabled = true;
    try {
      await onSave(Object.fromEntries(new FormData(e.target)));
    } catch (err) {
      if (err.name !== 'AbortError' && $('#err')) $('#err').textContent = err.message;
    } finally {
      busy = false;
      if (submit) submit.disabled = false;
    }
  };
}
dialog.addEventListener('cancel', (e) => {
  if (busy) e.preventDefault();
});
dialog.onclose = () => {
  if (!dialog.open) dialog.innerHTML = '';
};

function done(msg) {
  dialog.close();
  render();
  if (msg) toast(msg);
}
let toastTimer;

function toast(s) {
  clearTimeout(toastTimer);
  $('#toast').textContent = s;
  toastTimer = setTimeout(() => ($('#toast').textContent = ''), 3200);
}

function field(label, name, v = '', type = 'text', attrs = '') {
  return (
    '<label>' +
    label +
    '<input name="' +
    name +
    '" type="' +
    type +
    '" value="' +
    esc(v) +
    '" required maxlength="100" ' +
    attrs +
    '></label>'
  );
}
const amount = (label, n, v, zero = false) =>
  field(
    label + ' ($)',
    n,
    v == null ? '' : (v / 100).toFixed(2),
    'number',
    'max="9999999999.99" min="' + (zero ? '0' : '0.01') + '" step=".01"',
  );
const select = (label, name, arr, v) =>
  '<label>' +
  label +
  '<select required name="' +
  name +
  '">' +
  options(arr, v) +
  '</select></label>';
const pair = (a, b) => '<div class="pair">' + a + b + '</div>';

async function write(resource, key, payload) {
  if (localVault) return writeLocal(resource, key, payload);
  const route = key ? resource + '/' + encodeURIComponent(key) : resource;
  const method = payload === undefined ? 'DELETE' : key ? 'PATCH' : 'POST';
  const result = await api(route, method, payload);
  if (resource === 'dismissed') {
    (data.dismissed ??= []).push(result.detected);
  } else if (method === 'DELETE') {
    data[resource] = data[resource].filter(row => row.id !== key);
  } else if (resource !== 'import-csv') {
    const { data_version, ...row } = result;
    const index = data[resource].findIndex(item => item.id === row.id);
    if (index < 0) data[resource].push(row);
    else data[resource][index] = row;
  }
  revision++;
  suggestions = detect(data.tx);
  try {
    applySnapshot(await api('snapshot'));
  } catch (error) {
    if (!unlocked) throw error;
    data.data_version = null;
    return { ...result, refreshFailed: true };
  }
  return result;
}

function edit(k, key, after) {
  let x = (k === 'bills' && after) || data[k].find((t) => t.id === key) || {},
    imported = x.source && x.source !== 'manual',
    s = '',
    title = (key ? 'Edit ' : 'Add ') + singular[k],
    name = field(k === 'tx' ? 'Merchant or description' : 'Name', 'name', x.name);
  if (k === 'tx') {
    if (!data.accounts.length) return edit('accounts', null, 'tx');
    let kind = x.cat === 'Transfer' ? 'Transfer' : x.amount > 0 ? 'Income' : 'Expense';
    s =
      select('Type', 'kind', ['Expense', 'Income', 'Transfer'], kind) +
      name +
      pair(
        amount('Amount', 'amount', x.amount == null ? null : Math.abs(x.amount)),
        field(
          'Date',
          'date',
          x.date || endDate(),
          'date',
          'min="1900-01-01" max="' + (x.date > today ? x.date : today) + '"',
        ),
      ) +
      select('Account', 'a', accts(), x.a) +
      '<div id="conditional"></div>';
  } else if (k === 'accounts')
    s =
      name +
      field(
        'Current posted balance ($)',
        'opening',
        ((key ? amt(x) : 0) / 100).toFixed(2),
        'number',
        'step=".01"',
      ) +
      '<p class="muted">Use the current posted balance, excluding pending purchases. Imported bank balances can update this amount.</p>';
  else if (k === 'budgets')
    s =
      select('Category', 'name', categories, x.name) +
      amount('Monthly limit', 'target', x.target);
  else if (k === 'bills')
    s =
      name +
      amount('Bill amount', 'amount', x.amount) +
      field(
        'First due date',
        'due',
        x.due || today,
        'date',
        'min="1900-01-01" max="2199-12-31"',
      ) +
      select('Repeats', 'cycle', Object.keys(frequencies), x.cycle);
  else if (k === 'goals')
    s =
      name +
      amount('Target', 'target', x.target) +
      amount('Saved so far', 'amount', x.amount || 0, true);
  modal(
    title,
    s,
    async (f) => {
      let item = { ...f, name: f.name.trim() };
      if (!item.name) throw Error('Please enter a name.');
      for (let n of ['amount', 'opening', 'target']) if (n in item) item[n] = cents(item[n]);
      if (k === 'bills') {
        if (x.detected) item.detected = x.detected;
        if (data.bills.some(b => b.id !== key && merchant(b.name) === merchant(item.name)))
          throw Error('A bill already exists for this merchant.');
      }
      if (k === 'accounts' && key) {
        if (localVault) item.opening += x.opening - amt(x);
        else if (item.opening === amt(x)) delete item.opening;
      }
      if (k === 'tx') {
        if (f.kind === 'Expense' || (f.kind === 'Transfer' && (!imported || x.amount < 0)))
          item.amount *= -1;
        if (f.kind !== 'Expense') item.cat = f.kind;
        if (f.kind === 'Transfer' && !imported && (!f.to || f.to === f.a))
          throw Error('Choose a different destination account.');
        delete item.kind;
      }
      if (
        ['accounts', 'budgets'].includes(k) &&
        data[k].some((o) => o.id !== key && o.name.toLowerCase() === item.name.toLowerCase())
      )
        throw Error('An entry already exists for this name or category.');

      if (k === 'tx' && imported) {
        if (x.a !== item.a)
          throw Error(
            'To change accounts, delete this imported entry and reimport it in the correct account.',
          );
        if (!localVault) delete item.a;
      }
      if (k === 'tx' && key && x.to && f.kind !== 'Transfer') item.to = null;
      const result = await write(k, key, item);
      if (after && k === 'accounts') {
        render();
        return after === 'tx' ? edit('tx') : importCSV();
      }
      if (k === 'tx') {
        period = month(item.date);
        catFilter = query = acctFilter = '';
      }
      done(result.refreshFailed ? 'Saved. Refresh pending.' : 'Saved');
    },
    'Save',
    key ? btn('Delete', 'delete:' + k + ':' + key, 'btn danger') : '',
  );
  if (k === 'tx') {
    let kind = $('[name=kind]'),
      a = $('[name=a]');
    function cond() {
      $('#conditional').innerHTML =
        kind.value === 'Transfer' && imported
          ? '<p>This imported row records only the ' +
            (x.amount > 0 ? 'incoming' : 'outgoing') +
            ' side. The other account is tracked separately.</p>'
          : kind.value === 'Transfer'
            ? data.accounts.length > 1
              ? select(
                  'To account',
                  'to',
                  accts().filter((b) => b[0] !== a.value),
                  x.to,
                )
              : '<p>Add a second account to transfer between accounts.</p>'
            : kind.value === 'Income'
              ? ''
              : select('Category', 'cat', categories, x.cat || 'Other');
    }
    kind.onchange = cond;
    a.onchange = () => {
      if (kind.value === 'Transfer') cond();
    };
    cond();
  }
}

function remove(k, key) {
  if (k === 'accounts' && data.tx.some((t) => t.a === key || t.to === key))
    return modal(
      'Account in use',
      '<p>Move or remove its transactions before deleting this account.</p>',
    );
  modal(
    'Delete ' + singular[k] + '?',
    '<p>This removes the record and updates your totals. This cannot be undone.</p>',
    async () => {
      const result = await write(k, key);
      done(result.refreshFailed ? 'Deleted. Refresh pending.' : 'Deleted');
    },
    'Delete',
  );
}

function breakdown() {
  let g = groups(entries());
  modal(
    'Spending by category',
    '<p class="muted">' +
      fmt(period, { year: 'numeric', month: 'long' }) +
      '</p>' +
      (g
        .map((x) =>
          btn(
            '<span class="dot" style="background:' +
              x.color +
              '"></span><span class="grow">' +
              x.name +
              '</span><b>' +
              money(x.value) +
              '</b>' +
              ic('right', 14),
            'filter:' + x.name,
            'row',
          ),
        )
        .join('') || empty('No spending recorded.')),
  );
}

function details() {
  const d = endDate();
  const rows = data.accounts
    .map((a) =>
      btn(
        '<span class="grow">' + esc(a.name) + '</span>' + money(amt(a, d)) + ic('right', 14),
        'acct:' + a.id,
        'row',
      ),
    )
    .join('');
  modal(
    'Account balances',
    '<p class="muted">' +
      fmt(d, { dateStyle: 'long' }) +
      '</p>' +
      rows +
      '<h3 class="between">Total ' +
      money(totalBalance(d)) +
      '</h3><p class="muted">Includes opening balances and transactions through this date. Goals are tracked separately.</p>',
  );
}

function importCSV() {
  if (localVault) return importVaultCSV();
  if (!data.accounts.length) return edit('accounts', null, 'csv');
  modal(
    'Import CSV',
    select('Destination account', 'a', accts()) +
      '<label>Bank export<input type="file" name="csv" required accept=".csv,text/csv"></label>' +
      '<p class="muted">Choose a bank export up to 5 MB.</p>',
    async ({ a, csv }) => {
      if (csv.size > 5000000) throw Error('Choose a file no larger than 5 MB.');
      const result = await write('import-csv', null, {
        account_id: a,
        csv_text: await csv.text(),
        filename: csv.name,
      });
      done(result.inserted + ' added · ' + result.skipped + ' skipped · ' +
        result.stale_pending_cleared + ' pending cleared · ' + result.snapshots_recorded + ' balances saved' +
        (result.refreshFailed ? ' · Refresh pending' : ''));
    },
    'Import',
  );
}

function lockScreen() {
  unlocked = false;
  revision++;
  dialog.close();
  dialog.innerHTML = '';
  data = blank();
  health = null;
  suggestions = [];
  query = acctFilter = catFilter = '';
  page = 'Overview';
  clearTimeout(toastTimer);
  $('#toast').textContent = '';
  startScreen();
}

function workspace() {
  modal('Dashboard access',
    '<p>Lock the dashboard to require your password again.</p>' +
    (localVault ? btn('Save backup', 'backup', 'btn', 'csv') : '') +
    btn('Lock dashboard', 'lock', 'btn primary', 'lock'));
}

function canPoll() {
  return !localVault && location.protocol !== 'file:' && unlocked && !document.hidden && !busy && !dialog.open;
}

async function poll() {
  if (!canPoll() || polling) return;
  polling = true;
  const before = revision;
  try {
    const status = await api('status');
    if (!canPoll() || revision !== before) return;
    const changed = status.data_version !== data.data_version;
    const snapshot = changed ? await api('snapshot?reason=poll') : null;
    if (!canPoll() || revision !== before) return;
    const showHealth = page === 'Overview' && status.gmail && health?.data_version !== status.data_version;
    health = status;
    if (changed) applySnapshot(snapshot);
    if (!changed && !showHealth) return;
    const search = $('#search');
    const focused = search && document.activeElement === search;
    const selection = focused && [search.selectionStart, search.selectionEnd, search.selectionDirection];
    render();
    if (focused) {
      $('#search').focus({ preventScroll: true });
      $('#search').setSelectionRange(...selection);
    }
  } catch (error) {
    if (error.name !== 'AbortError' && canPoll()) toast('Refresh failed. Retrying in 30 seconds.');
  } finally {
    polling = false;
  }
}

setInterval(poll, 30000);

document.addEventListener('click', async (e) => {
  let b = e.target.closest('[data-do]');
  if (!b || busy) return;
  let [a, k, key] = b.dataset.do.split(':');
  if (['nav', 'filter', 'acct'].includes(a))
    dialog.close();
  switch (a) {
    case 'close':
      dialog.close();
      break;
    case 'menu':
      document.body.classList.toggle('open');
      break;
    case 'nav':
      go(k);
      break;
    case 'prev':
    case 'next':
      period = month(period, a === 'prev' ? -1 : 1);
      render();
      break;
    case 'month':
      modal(
        'Choose month',
        field(
          'Month',
          'period',
          period.slice(0, 7),
          'month',
          'min="1900-01" max="' + current.slice(0, 7) + '"',
        ),
        (f) => {
          period = f.period + '-01';
          done();
        },
        'Show month',
        btn('This month', 'today'),
      );
      break;
    case 'today':
      period = current;
      done();
      break;
    case 'theme':
      document.body.classList.toggle('dark');
      try {
        localStorage.setItem('darkMode', document.body.classList.contains('dark'));
      } catch {}
      render();
      break;
    case 'range':
      range = Number(k);
      render();
      break;
    case 'filter':
    case 'acct':
      go('Transactions');
      if (a === 'filter') catFilter = k;
      else acctFilter = k;
      render();
      break;
    case 'more':
      limit += 60;
      filterRows();
      break;
    case 'suggest':
      edit('bills', null, suggestions[k]);
      break;
    case 'confirm':
    case 'dismiss': {
      const { name, amount, cycle, due, detected } = suggestions[k];
      busy = true;
      let result;
      try {
        result = a === 'dismiss'
          ? await write('dismissed', null, { detected })
          : await write('bills', null, { name, amount, cycle, due, detected });
      } catch (error) {
        if (unlocked) toast(error.message);
        return;
      } finally {
        busy = false;
      }
      done(result.refreshFailed ? 'Saved. Refresh pending.' : a === 'dismiss' ? 'Dismissed' : 'Bill added');
      break;
    }
    case 'edit':
      edit(k, key);
      break;
    case 'delete':
      remove(k, key);
      break;
    case 'import':
      importCSV();
      break;
    case 'breakdown':
      breakdown();
      break;
    case 'net':
      details();
      break;
    case 'workspace':
      workspace();
      break;

    case 'backup':
      try {
        if (localVault) await backupVault();
      } catch (error) {
        toast(error.message);
      }
      break;
    case 'lock':
      busy = true;
      try {
        if (localVault) lock();
        else {
          await api('auth/lock', 'POST');
          lockScreen();
        }
      } catch (error) {
        toast(error.message);
      } finally {
        busy = false;
      }
      break;
  }
});

render();
