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

const id = () => crypto.randomUUID(),
  pad = (n) => String(n).padStart(2, '0'),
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
  page = 'Overview',
  period = current,
  range = 6,
  query = '',
  catFilter = '',
  acctFilter = '',
  limit = 60,
  vault = null,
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

async function api(route, options = {}) {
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

async function startScreen() {
  document.title = 'Personal vault';
  document.body.classList.remove('open');
  root.innerHTML =
    '<section class="start-screen"><div class="card start-card" id="login">Checking local storage…</div></section>';
  const panel = $('#login');
  if (location.protocol === 'file:') {
    panel.textContent = 'Run Start.cmd to open the dashboard with local storage.';
    return;
  }
  try {
    const { exists } = await (await api('status')).json();
    panel.innerHTML = `
 <span class="bubble">${ic('lock', 22)}</span>
 <h1>${exists ? 'Welcome back' : 'Create a password'}</h1>
 <p>${exists ? 'Unlock your local dashboard.' : 'Your encrypted data stays in this folder. Use at least 12 characters. There is no password recovery.'}</p>
 <form autocomplete="off">
 <label>Password<input name="pass" required type="password" minlength="12" autocomplete="${exists ? 'current-password' : 'new-password'}"></label>
 ${exists ? '' : '<label>Confirm password<input name="check" required type="password" minlength="12" autocomplete="new-password"></label>'}
 <div id="err" role="alert"></div>
 <button class="btn primary full">${exists ? 'Unlock' : 'Create password'}</button>
 </form>
 ${exists ? '' : '<small>Already have a vault? Before setup, copy it to data/finance.vault and refresh.</small>'}`;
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
        const result = await accessVault(pass, exists);
        if (!panel.isConnected) return;
        vault = result.v;
        data = result.d;
        suggestions = detect(data.tx);
        lastActive = Date.now();
        period = current;
        go(data.accounts.length ? 'Overview' : 'Accounts');
      } catch (error) {
        panel.querySelector('#err').textContent = error.message;
      } finally {
        busy = false;
        form.querySelector('button').disabled = false;
      }
    };
  } catch {
    panel.textContent =
      'Start the dashboard with Start.cmd and reopen the address printed there.';
  }
}

function render() {
  if (!vault) return startScreen();

  document.title = page;
  let fresh = iso(new Date());
  if (fresh !== today) {
    today = fresh;
    suggestions = detect(data.tx);
    if (period === current) period = month(today);
    current = month(today);
  }
  let dated = ['Overview', 'Transactions', 'Budgets'].includes(page);

  let primary = {
    Accounts: ['Add account', 'accounts'],
    Budgets: ['Set budget', 'budgets'],
    Recurring: ['Add bill', 'bills'],
    Goals: ['Add goal', 'goals'],
  }[page] || ['Add transaction', 'tx'];

  document.body.classList.remove('open');
  root.innerHTML =
    '<div class="shade" data-do="menu"></div><aside>' +
    navs
      .map(
        ([h, ...list]) =>
          (h ? '<div class="navtitle">' + h + '</div>' : '') + list.map(nav).join(''),
      )
      .join('') +
    '<div class="bottom">' +
    nav('Settings') +
    '<button class="user" data-do="vault"><span class="bubble">' +
    ic('lock') +
    '</span><div class="grow"><b>' +
    'Personal vault' +
    '</b><small>' +
    'Saved locally' +
    '</small></div>' +
    ic('right', 15) +
    '</button></div></aside><main><div class="content"><div class="head"><div class="flex">' +
    iconBtn('menu', 'menu', 'Menu', 'icon menu') +
    '<h1>' +
    page +
    '</h1>' +
    btn('Vault', 'vault', 'link mobile', 'lock') +
    '</div><div class="actions">' +
    (dated
      ? '<div class="btn date">' +
        iconBtn('left', 'prev', 'Previous month', '') +
        btn(fmt(period, { month: 'long', year: 'numeric' }), 'month', 'month') +
        iconBtn('right', 'next', 'Next month', '') +
        '</div>'
      : '') +
    btn(document.body.classList.contains('dark') ? 'Light' : 'Dark', 'theme', 'btn') +
    '<button class="btn primary" data-do="edit:' +
    primary[1] +
    '" aria-label="' +
    primary[0] +
    '" title="' +
    primary[0] +
    '">' +
    ic('plus', 18) +
    '<span>' +
    primary[0] +
    '</span></button></div></div><section id="body"></section></div></main>';
  if (dated) {
    $('[data-do=next]').disabled = period === current;
    $('[data-do=prev]').disabled = period <= '1900-01-01';
  }
  $('#body').innerHTML =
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
    '</div></div></div>'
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
  return (
    '<div class="card single"><h2>' +
    'Personal vault</h2><p>Changes save to data/finance.vault. Lock your vault before moving the file.</p><div class="tools">' +
    btn('Lock vault', 'lock', 'btn primary', 'lock') +
    btn('Save backup', 'backup', 'btn', 'csv') +
    '</div><h2>Moving to another PC</h2><p>Stop the server. Copy the folder including data to the other PC, run Start.cmd and unlock with your password. Keep the file on a local drive outside cloud sync and source control.</p><h2>Privacy</h2><p>Data stays in this tab and your selected encrypted file. Lock before stepping away. An idle check locks the vault after about 15 minutes, discarding unfinished forms.</p>' +
    '</div>'
  );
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
      if (err.name !== 'AbortError') $('#err').textContent = err.message;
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
          'min="1900-01-01" max="' + today + '"',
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
      '<p class="muted">Use the current posted balance, excluding pending purchases. Your first CSV adds history without changing this balance by default.</p>';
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
      let item = { ...f, id: key || id(), name: f.name.trim() };
      if (!item.name) throw Error('Please enter a name.');
      for (let n of ['amount', 'opening', 'target']) if (n in item) item[n] = cents(item[n]);
      if (k === 'bills') {
        if (x.detected) item.detected = x.detected;
        if (data.bills.some(b => b.id !== key && merchant(b.name) === merchant(item.name)))
          throw Error('A bill already exists for this merchant.');
      }
      if (k === 'accounts') {
        if (key) {
          item.opening += x.opening - amt(x);
          item.through = x.through;
        } else item.through = null;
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
      if (k === 'tx' && x.status) item.status = x.status;
      if (k === 'tx' && x.source) {
        if (imported && x.a !== item.a)
          throw Error(
            'To change accounts, delete this imported entry and reimport it in the correct account.',
          );
        item.source = x.source;
      }
      await commit((d) => {
        if (key) d[k][d[k].findIndex((o) => o.id === key)] = item;
        else d[k].push(item);
      });
      if (after && k === 'accounts') {
        render();
        return after === 'tx' ? edit('tx') : importCSV();
      }
      if (k === 'tx') {
        period = month(item.date);
        catFilter = query = acctFilter = '';
      }
      done('Saved to your vault');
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
          ? '<p>This CSV row records only the ' +
            (x.amount > 0 ? 'incoming' : 'outgoing') +
            ' side. Import the other account separately.</p>'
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
      await commit((d) => (d[k] = d[k].filter((t) => t.id !== key)));
      done('Deleted');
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

function importCSV() {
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
  const response = await api('vault', { method: 'POST', headers, body: await seal(v, d) });
  v.tag = response.headers.get('ETag');
}

async function accessVault(pass, exists) {
  if (exists) {
    const response = await api('vault');
    const { d, key, salt } = await unseal(await response.arrayBuffer(), pass);
    return { d, v: { salt, key, tag: response.headers.get('ETag') } };
  }
  const salt = random(16);
  const v = { salt, key: await derive(pass, salt) };
  const d = blank();
  await writeVault(v, d);
  return { v, d };
}

function lock() {
  dialog.innerHTML = '';
  vault = null;
  data = blank();
  suggestions = [];
  period = current;

  dialog.close();
  go('Overview');
  toast('Vault locked');
}

function workspace() {
  modal(
    'Personal vault',
    '<p>Your changes are saved to data/finance.vault.</p><div class="tools">' +
      btn('Lock vault', 'lock', 'btn primary', 'lock') +
      btn('Save backup', 'backup', 'btn', 'csv') +
      '</div>',
  );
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

document.addEventListener('click', async (e) => {
  let b = e.target.closest('[data-do]');
  if (!b || busy) return;
  let [a, k, key] = b.dataset.do.split(':');
  if (['nav', 'filter', 'acct', 'open', 'create', 'lock', 'backup'].includes(a))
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
      await commit(d => {
        if (a === 'dismiss') (d.dismissed ??= []).push(detected);
        else d.bills.push({ id: id(), name, amount, cycle, due, detected });
      });
      done(a === 'dismiss' ? 'Dismissed' : 'Bill added');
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
    case 'vault':
      workspace();
      break;

    case 'lock':
      lock();
      break;
    case 'backup':
      busy = true;
      try {
        const file = URL.createObjectURL(await seal(vault, data));
        const link = document.createElement('a');
        link.href = file;
        link.download = 'Backup-' + today + '.vault';
        link.click();
        setTimeout(() => URL.revokeObjectURL(file), 30000);
        toast('Encrypted backup download requested');
      } catch (err) {
        if (err.name !== 'AbortError') toast(err.message);
      } finally {
        busy = false;
      }
      break;
  }
});

render();
