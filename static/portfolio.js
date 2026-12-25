// Portfolio income from the purchase ledger. Shares still held are buys
// minus sells. Income is the forward annual dividend per share times those
// shares, gross and net of the single withholding rate. Totals use the base
// currency from /api/fx. A position with no forward dividend is left out of
// the annual total; its own cells stay n/a. A missing price or rate does not raise.
//
// dlHoldings was a second share list. migrateHoldingsIntoLedger copies it
// into the ledger once, then deletes the key.

const HOLDINGS_STORAGE_KEY = 'dlHoldings';
const LEDGER_STORAGE_KEY = 'portfolio';
const MIGRATION_NOTICE_KEY = 'dlHoldingsNotice';
const SHARES_MAX = 1000000000;
// Positions smaller than this are float dust, not a real holding.
const SHARE_DUST = 0.00005;
const MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const FREQUENCY_LABELS = { 12: 'Monthly', 4: 'Quarterly', 2: 'Semiannual', 1: 'Annual' };

let netOfWithholdingFn = typeof netOfWithholding === 'function' ? netOfWithholding : null;
if (!netOfWithholdingFn && typeof require === 'function') {
  netOfWithholdingFn = require('./withholding.js').netOfWithholding;
}

function normalizeSymbol(value) {
  const text = String(value ?? '').trim().toUpperCase();
  if (!/^[A-Z0-9][A-Z0-9.\-]{0,19}$/.test(text)) return null;
  return text;
}

function parseShares(value) {
  let text;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null;
    text = String(value);
  } else {
    text = String(value ?? '').trim().replace(/,/g, '');
  }
  if (!/^\d+(\.\d+)?$/.test(text)) return null;
  const shares = Number(text);
  if (!Number.isFinite(shares) || shares <= 0 || shares > SHARES_MAX) return null;
  const rounded = Math.round(shares * 1e6) / 1e6;
  return rounded > 0 ? rounded : null;
}

function readHoldings(storage) {
  try {
    const parsed = JSON.parse(storage.getItem(HOLDINGS_STORAGE_KEY) || '[]');
    if (!Array.isArray(parsed)) return [];
    const holdings = [];
    const seen = new Set();
    for (const item of parsed) {
      const symbol = normalizeSymbol(item && item.symbol);
      const shares = parseShares(item && item.shares);
      if (!symbol || shares == null || seen.has(symbol)) continue;
      seen.add(symbol);
      const name = String((item && item.name) || '').trim().slice(0, 120);
      holdings.push({ symbol, shares, name });
    }
    return holdings;
  } catch (err) {
    return [];
  }
}

// Records saved before sales existed have no type — those are buys.
function isSale(t) {
  return !!(t && t.type === 'sell');
}

function ledgerSymbolKey(symbol) {
  const normalized = normalizeSymbol(symbol);
  if (normalized) return normalized;
  const text = String(symbol ?? '').trim();
  return text || null;
}

function netShares(transactions) {
  let n = 0;
  for (const t of transactions || []) {
    const shares = Number(t && t.shares);
    if (!Number.isFinite(shares)) continue;
    n += isSale(t) ? -shares : shares;
  }
  return n;
}

function isOpenShareCount(shares) {
  return Number(shares) > SHARE_DUST;
}

function roundShares(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  return Math.round(n * 1e6) / 1e6;
}

function sharesDiffer(left, right) {
  const a = Number(left);
  const b = Number(right);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return true;
  return Math.abs(a - b) > SHARE_DUST;
}

function groupLedger(ledger) {
  const groups = new Map();
  for (const row of ledger || []) {
    const symbol = ledgerSymbolKey(row && row.symbol);
    if (!symbol) continue;
    if (!groups.has(symbol)) groups.set(symbol, []);
    groups.get(symbol).push(row);
  }
  return groups;
}

function holdingsFromLedger(ledger) {
  const holdings = [];
  for (const [symbol, rows] of groupLedger(ledger)) {
    const remaining = netShares(rows);
    if (!isOpenShareCount(remaining)) continue;
    const shares = roundShares(remaining);
    if (!isOpenShareCount(shares)) continue;
    const buys = rows.filter(row => !isSale(row));
    const named = [...buys].reverse().find(row => {
      const name = String((row && row.companyName) || '').trim();
      return name && name !== symbol;
    });
    const fallback = buys[0] || rows[0] || {};
    const name = String((named && named.companyName) || fallback.companyName || '').trim();
    holdings.push({
      symbol,
      shares,
      name: name === symbol ? '' : name.slice(0, 120),
    });
  }
  return holdings;
}

function buyCost(row) {
  if (!row || isSale(row)) return null;
  const shares = Number(row.shares);
  if (!Number.isFinite(shares) || shares <= 0) return null;
  const amount = Number(row.amountEUR);
  if (Number.isFinite(amount) && amount > 0) return amount;
  const price = Number(row.pricePerShare);
  if (Number.isFinite(price) && price > 0) return price * shares;
  return null;
}

function positionCostBasis(transactions) {
  const rows = transactions || [];
  const buys = rows.filter(row => !isSale(row));
  let cost = 0;
  let pricedShares = 0;
  let complete = buys.length > 0;
  for (const buy of buys) {
    const shares = Number(buy.shares);
    const amount = buyCost(buy);
    if (amount == null || !Number.isFinite(shares) || shares <= 0) {
      complete = false;
      continue;
    }
    cost += amount;
    pricedShares += shares;
  }
  const remaining = netShares(rows);
  if (!complete || !(pricedShares > 0)) {
    return {
      costKnown: false,
      totalCost: null,
      avgPrice: null,
      remainingCost: null,
      remainingShares: remaining,
    };
  }
  const avg = cost / pricedShares;
  return {
    costKnown: true,
    totalCost: cost,
    avgPrice: avg,
    remainingCost: isOpenShareCount(remaining) ? avg * remaining : 0,
    remainingShares: remaining,
  };
}

function positionPnl(avgPrice, remainingShares, marketPrice) {
  const avg = Number(avgPrice);
  const shares = Number(remainingShares);
  const price = Number(marketPrice);
  if (!Number.isFinite(avg) || avg <= 0) return null;
  if (!isOpenShareCount(shares)) return null;
  if (!Number.isFinite(price) || price <= 0) return null;
  return (price - avg) * shares;
}

function formatPositionPnl(avgPrice, remainingShares, marketPrice, currency) {
  const pnl = positionPnl(avgPrice, remainingShares, marketPrice);
  if (pnl == null) return 'n/a';
  const body = formatAmount(Math.abs(pnl), currency || null);
  if (pnl < 0) return '−' + body;
  if (pnl > 0) return '+' + body;
  return body;
}

function readLedger(storage) {
  const raw = storage.getItem(LEDGER_STORAGE_KEY);
  if (raw == null || String(raw).trim() === '') return { ok: true, rows: [], raw: raw == null ? null : String(raw) };
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return { ok: false, rows: null, raw: String(raw) };
    return { ok: true, rows: parsed, raw: String(raw) };
  } catch (err) {
    return { ok: false, rows: null, raw: String(raw) };
  }
}

function isoDate(value) {
  const text = String(value || '');
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text;
  try {
    return new Date().toISOString().slice(0, 10);
  } catch (err) {
    return '1970-01-01';
  }
}

function importedPurchase(holding, date, id) {
  const name = String(holding.name || '').trim().slice(0, 120);
  return {
    id: String(id),
    symbol: holding.symbol,
    companyName: name || holding.symbol,
    sector: 'Other',
    industry: '',
    date: date,
    amountEUR: null,
    pricePerShare: null,
    shares: holding.shares,
    exactSharesProvided: true,
    imported: true,
  };
}

// Insert new rows without rewriting the bytes of the existing ledger.
function appendLedgerRows(raw, rows) {
  const addition = rows.map(row => JSON.stringify(row)).join(',');
  if (!addition) return raw == null ? '[]' : String(raw);
  if (raw == null || String(raw).trim() === '' || String(raw).trim() === '[]') {
    return '[' + addition + ']';
  }
  const text = String(raw);
  const end = text.lastIndexOf(']');
  if (end < 0) return null;
  const prefix = text.slice(0, end);
  const sep = prefix.trim().endsWith('[') ? '' : ',';
  const next = prefix + sep + addition + text.slice(end);
  try {
    const parsed = JSON.parse(next);
    if (!Array.isArray(parsed) || parsed.length < rows.length) return null;
    return next;
  } catch (err) {
    return null;
  }
}

function readMigrationNotice(storage) {
  try {
    const parsed = JSON.parse(storage.getItem(MIGRATION_NOTICE_KEY) || 'null');
    if (!Array.isArray(parsed)) return [];
    const notice = [];
    for (const row of parsed) {
      const symbol = normalizeSymbol(row && row.symbol);
      const ledgerShares = roundShares(row && row.ledgerShares);
      const holdingShares = roundShares(row && row.holdingShares);
      if (!symbol || ledgerShares == null || holdingShares == null) continue;
      notice.push({ symbol, ledgerShares, holdingShares });
    }
    return notice;
  } catch (err) {
    return [];
  }
}

function dismissMigrationNotice(storage) {
  storage.removeItem(MIGRATION_NOTICE_KEY);
}

function migrateHoldingsIntoLedger(storage, options) {
  const opts = options || {};
  if (storage.getItem(HOLDINGS_STORAGE_KEY) == null) {
    return { ok: true, imported: [], conflicts: [], skipped: true };
  }
  const ledger = readLedger(storage);
  if (!ledger.ok) {
    return { ok: false, imported: [], conflicts: [], skipped: true };
  }
  const today = isoDate(opts.today);
  const groups = groupLedger(ledger.rows);
  const imported = [];
  const conflicts = [];
  const purchases = [];
  let seq = 0;
  for (const holding of readHoldings(storage)) {
    const rows = groups.get(holding.symbol) || [];
    const net = netShares(rows);
    if (!isOpenShareCount(net)) {
      const id = typeof opts.idFor === 'function'
        ? opts.idFor(holding, seq)
        : 'import-' + holding.symbol + '-' + today.replace(/-/g, '') + '-' + seq;
      const purchase = importedPurchase(holding, today, id);
      purchases.push(purchase);
      if (!groups.has(holding.symbol)) groups.set(holding.symbol, []);
      groups.get(holding.symbol).push(purchase);
      imported.push({ symbol: holding.symbol, shares: holding.shares });
      seq += 1;
    } else if (sharesDiffer(net, holding.shares)) {
      conflicts.push({
        symbol: holding.symbol,
        ledgerShares: roundShares(net),
        holdingShares: holding.shares,
      });
    }
  }
  if (purchases.length) {
    const spliced = appendLedgerRows(ledger.raw, purchases);
    if (spliced == null) {
      storage.setItem(LEDGER_STORAGE_KEY, JSON.stringify(ledger.rows.concat(purchases)));
    } else {
      storage.setItem(LEDGER_STORAGE_KEY, spliced);
    }
  }
  storage.removeItem(HOLDINGS_STORAGE_KEY);
  if (conflicts.length) storage.setItem(MIGRATION_NOTICE_KEY, JSON.stringify(conflicts));
  else storage.removeItem(MIGRATION_NOTICE_KEY);
  return { ok: true, imported, conflicts, skipped: false };
}

function scaleByShares(amountPerShare, shares) {
  if (amountPerShare == null || amountPerShare === '') return null;
  const amount = Number(amountPerShare);
  const qty = typeof shares === 'number' && Number.isFinite(shares) ? shares : parseShares(shares);
  if (!Number.isFinite(amount) || amount < 0 || qty == null || qty <= 0) return null;
  return amount * qty;
}

function convertMoney(amount, rate) {
  if (amount == null || amount === '' || rate == null || rate === '') return null;
  const value = Number(amount);
  const fx = Number(rate);
  if (!Number.isFinite(value) || !Number.isFinite(fx) || fx <= 0) return null;
  return value * fx;
}

function yieldOnValue(income, marketValue) {
  if (income == null || marketValue == null || income === '' || marketValue === '') return null;
  const earned = Number(income);
  const value = Number(marketValue);
  if (!Number.isFinite(earned) || !Number.isFinite(value) || value <= 0) return null;
  return (earned / value) * 100;
}

const MINOR_QUOTE_UNITS = {
  GBp: ['GBP', 100],
  GBX: ['GBP', 100],
  ZAc: ['ZAR', 100],
  ZAC: ['ZAR', 100],
};

function majorCurrency(currency) {
  const code = String(currency || '').trim();
  if (!code) return { major: '', scale: 1 };
  const minor = MINOR_QUOTE_UNITS[code];
  if (minor) return { major: minor[0], scale: minor[1] };
  return { major: code.toUpperCase(), scale: 1 };
}

// `base` defaults to AUD so existing portfolio totals stay on the AUD pairs.
// The same major unit needs no pair: GBP to GBP is 1, and GBp to GBP is 0.01.
function fxForCurrency(currency, fxRate, base) {
  const quote = majorCurrency(base || 'AUD');
  const src = majorCurrency(currency);
  if (src.major && quote.major && src.major === quote.major && src.scale > 0 && quote.scale > 0) {
    return quote.scale / src.scale;
  }
  const rate = Number(fxRate);
  if (!Number.isFinite(rate) || rate <= 0) return null;
  return rate;
}

function rateForCost(row, currentRate, base, fallbackCurrency) {
  const quote = String(base || 'EUR').toUpperCase();
  const storedBase = row && row.fxBase ? String(row.fxBase).toUpperCase() : '';
  const stored = Number(row && row.fxRate);
  if (storedBase === quote && Number.isFinite(stored) && stored > 0) return stored;
  const code = (row && row.currency) || fallbackCurrency || '';
  const same = fxForCurrency(code, null, quote);
  if (same != null && majorCurrency(code).major === majorCurrency(quote).major) return same;
  const current = Number(currentRate);
  if (Number.isFinite(current) && current > 0) return current;
  return null;
}

function costInBase(row, currentRate, base, fallbackCurrency) {
  const amount = buyCost(row);
  const rate = rateForCost(row, currentRate, base, fallbackCurrency);
  if (amount == null || rate == null) return null;
  return amount * rate;
}

function positionCostInBase(transactions, rates, base, fallbackCurrency) {
  const rows = transactions || [];
  const buys = rows.filter(row => !isSale(row));
  const table = rates || {};
  let cost = 0;
  let pricedShares = 0;
  let complete = buys.length > 0;
  for (const buy of buys) {
    const shares = Number(buy.shares);
    const code = (buy && buy.currency) || fallbackCurrency || '';
    const current = code && table[code] != null ? table[code] : table._default;
    const amount = costInBase(buy, current, base, fallbackCurrency);
    if (amount == null || !Number.isFinite(shares) || shares <= 0) {
      complete = false;
      continue;
    }
    cost += amount;
    pricedShares += shares;
  }
  const remaining = netShares(rows);
  if (!complete || !(pricedShares > 0)) {
    return { costKnown: false, remainingCost: null, avgPrice: null, remainingShares: remaining };
  }
  const avg = cost / pricedShares;
  return {
    costKnown: true,
    remainingCost: isOpenShareCount(remaining) ? avg * remaining : 0,
    avgPrice: avg,
    remainingShares: remaining,
  };
}

function holdingIncome(plan, shares, fxRate, taxRate, base) {
  const currency = plan && plan.currency ? plan.currency : null;
  const gross = scaleByShares(plan && plan.annualDividendPerShare, shares);
  const net = gross == null ? null : netOfWithholdingFn(gross, taxRate);
  const rate = fxForCurrency(currency, fxRate, base);
  const price = plan ? Number(plan.price) : NaN;
  const qty = typeof shares === 'number' && Number.isFinite(shares) ? shares : parseShares(shares);
  const value = Number.isFinite(price) && price > 0 && qty != null ? price * qty : null;
  return {
    currency,
    gross,
    net,
    grossAud: convertMoney(gross, rate),
    netAud: convertMoney(net, rate),
    value,
    valueAud: convertMoney(value, rate),
    yieldPct: yieldOnValue(gross, value),
  };
}

function sumOrNull(values) {
  if (!values.length || values.some(value => value == null || !Number.isFinite(value))) return null;
  return values.reduce((total, value) => total + value, 0);
}

function sumKnown(values) {
  let total = 0;
  let any = false;
  for (const value of values) {
    if (value == null || !Number.isFinite(value)) continue;
    total += value;
    any = true;
  }
  return any ? total : null;
}

function dividendGapNote(symbols) {
  const list = Array.isArray(symbols) ? symbols.map(symbol => String(symbol || '').trim()).filter(Boolean) : [];
  if (!list.length) return '';
  const noun = list.length === 1 ? 'holding' : 'holdings';
  const named = list.length <= 4 ? ' (' + list.join(', ') + ')' : '';
  return list.length + ' non-dividend ' + noun + ' excluded' + named;
}

function withholdingLabel(rate) {
  const value = Number(rate);
  if (!Number.isFinite(value)) return 'After withholding';
  const rounded = Math.round(value * 10) / 10;
  const text = Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  return 'After ' + text + '% withholding';
}

function localISODate(date) {
  if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) return date;
  const value = date instanceof Date ? date : new Date();
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, '0');
  const day = String(value.getDate()).padStart(2, '0');
  return year + '-' + month + '-' + day;
}

function signedShareCount(row) {
  const shares = Number(row && row.shares);
  if (!Number.isFinite(shares) || shares <= 0) return 0;
  const side = String((row && (row.side || row.type)) || 'buy').toLowerCase();
  if (side === 'sell' || side === 'sale') return -shares;
  return shares;
}

function sharesHeldBeforeExDate(transactions, exDate) {
  const ex = String(exDate || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(ex)) return 0;
  let total = 0;
  for (const row of transactions || []) {
    const date = String((row && row.date) || '').slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date >= ex) continue;
    total += signedShareCount(row);
  }
  return total > SHARE_DUST ? total : 0;
}

function sharesForCalendarPayment(row, payment, today) {
  const ex = payment && payment.exDate ? String(payment.exDate).slice(0, 10) : '';
  const alreadyEx = /^\d{4}-\d{2}-\d{2}$/.test(ex) && ex < today;
  if (!alreadyEx || !Array.isArray(row.transactions)) return row.shares;
  return sharesHeldBeforeExDate(row.transactions, ex);
}

function portfolioSnapshot(holdings, quotes, fxRates, taxRate, today, base) {
  const baseCurrency = base || 'AUD';
  const rates = fxRates || {};
  const asOf = localISODate(today);
  const rows = (holdings || []).map(holding => {
    const stock = quotes && quotes[holding.symbol] ? quotes[holding.symbol] : null;
    const plan = stock && stock.incomePlan ? stock.incomePlan : null;
    const income = holdingIncome(plan, holding.shares, plan ? rates[plan.currency] : null, taxRate, baseCurrency);
    const name = (holding.name || (stock && stock.companyName) || '').trim();
    return {
      symbol: holding.symbol,
      name,
      shares: holding.shares,
      transactions: Array.isArray(holding.transactions) ? holding.transactions : null,
      frequency: plan && plan.frequency || null,
      price: plan ? plan.price : null,
      payments: plan && Array.isArray(plan.payments) ? plan.payments : [],
      months: plan && Array.isArray(plan.months) ? plan.months : [],
      ...income,
    };
  });

  const totals = {
    holdingCount: rows.length,
    valueAud: sumOrNull(rows.map(row => row.valueAud)),
    grossAud: sumOrNull(rows.map(row => row.grossAud)),
    netAud: sumOrNull(rows.map(row => row.netAud)),
    yieldPct: null,
  };
  totals.yieldPct = yieldOnValue(totals.grossAud, totals.valueAud);

  let months = [];
  for (const row of rows) {
    if (row.months && row.months.length) {
      months = row.months.slice();
      break;
    }
  }
  if (!months.length) months = nextMonths(new Date(), 12);

  const calendar = months.map(month => {
    const payments = [];
    for (const row of rows) {
      for (const payment of row.payments) {
        if (!payment || payment.month !== month) continue;
        const qty = sharesForCalendarPayment(row, payment, asOf);
        if (!(Number(qty) > SHARE_DUST)) continue;
        const gross = scaleByShares(payment.amountPerShare, qty);
        const net = gross == null ? null : netOfWithholdingFn(gross, taxRate);
        const rate = fxForCurrency(row.currency, rates[row.currency], baseCurrency);
        const payDate = payment.payDate || null;
        let status = payment.status === 'announced' ? 'announced' : 'projected';
        if (status === 'announced' && payDate && String(payDate).slice(0, 10) <= asOf) status = 'received';
        payments.push({
          symbol: row.symbol,
          status,
          exDate: payment.exDate || null,
          payDate,
          currency: row.currency,
          gross,
          net,
          grossAud: convertMoney(gross, rate),
          netAud: convertMoney(net, rate),
        });
      }
    }
    payments.sort((a, b) => String(a.exDate).localeCompare(String(b.exDate)) || a.symbol.localeCompare(b.symbol));
    const incomplete = payments.some(payment => payment.grossAud == null || payment.netAud == null);
    return {
      month,
      label: monthLabel(month),
      payments,
      incomplete,
      grossAud: sumKnown(payments.map(payment => payment.grossAud)),
      netAud: sumKnown(payments.map(payment => payment.netAud)),
    };
  });

  const missingDividend = rows.filter(row => row.gross == null);
  const incomeRows = rows.filter(row => row.gross != null && row.value != null && row.grossAud != null && row.valueAud != null);
  totals.missingDividendCount = missingDividend.length;
  totals.missingDividendSymbols = missingDividend.map(row => row.symbol);
  totals.grossAud = sumKnown(rows.map(row => row.grossAud));
  totals.netAud = sumKnown(rows.map(row => row.netAud));
  totals.grossMonthAud = totals.grossAud == null ? null : totals.grossAud / 12;
  totals.netMonthAud = totals.netAud == null ? null : totals.netAud / 12;
  totals.yieldPct = yieldOnValue(
    sumKnown(incomeRows.map(row => row.grossAud)),
    sumKnown(incomeRows.map(row => row.valueAud)),
  );

  return { rows, totals, calendar, base: baseCurrency, taxRate: netOfWithholdingFn(100, taxRate) == null ? null : taxRate };
}

function nextMonths(fromDate, count) {
  const start = fromDate instanceof Date ? fromDate : new Date();
  const total = count || 12;
  const months = [];
  for (let offset = 0; offset < total; offset++) {
    const date = new Date(start.getFullYear(), start.getMonth() + offset, 1);
    months.push(date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0'));
  }
  return months;
}

function monthLabel(key) {
  const parts = String(key || '').split('-');
  const month = MONTH_NAMES[Number(parts[1]) - 1];
  if (!month || !parts[0]) return String(key || '');
  return month + ' ' + parts[0];
}

function frequencyLabel(frequency) {
  return FREQUENCY_LABELS[frequency] || '';
}

function formatShares(shares) {
  if (!Number.isFinite(Number(shares))) return 'n/a';
  return Number(shares).toFixed(6).replace(/\.?0+$/, '');
}

function formatAmount(amount, currency) {
  if (amount == null || !Number.isFinite(Number(amount))) return 'n/a';
  const formatted = new Intl.NumberFormat('en-AU', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(amount));
  if (currency === 'AUD') return 'A$' + formatted;
  if (currency === 'USD') return 'US$' + formatted;
  if (currency === 'EUR') return '€' + formatted;
  if (currency === 'GBP') return '£' + formatted;
  if (!currency) return formatted;
  return formatted + ' ' + currency;
}

function formatYield(value) {
  if (value == null || !Number.isFinite(Number(value))) return 'n/a';
  return Number(value).toFixed(2) + '%';
}

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function moneyLines(native, nativeCurrency, converted, base) {
  const quote = base || 'AUD';
  const nativeText = formatAmount(native, nativeCurrency);
  const src = majorCurrency(nativeCurrency);
  const dst = majorCurrency(quote);
  const sameUnit = src.major && src.major === dst.major && src.scale === 1 && dst.scale === 1;
  if (sameUnit || native == null || converted == null) {
    return `<div class="money-aud">${escapeHtml(nativeText)}</div>`;
  }
  return `<div class="money-native">${escapeHtml(nativeText)}</div>` +
    `<div class="money-aud">${escapeHtml(formatAmount(converted, quote))}</div>`;
}

function holdingsSummaryHTML(model) {
  const totals = model.totals || {};
  if (!totals.holdingCount) return '';
  const base = model.base || 'AUD';
  const cards = [
    ['Gross / year', formatAmount(totals.grossAud, base), 'Before withholding', false],
    ['Net / year', formatAmount(totals.netAud, base), withholdingLabel(model.taxRate), true],
    ['Gross / month', formatAmount(totals.grossMonthAud, base), 'One twelfth of the annual gross', false],
    ['Net / month', formatAmount(totals.netMonthAud, base), 'One twelfth of the annual net', false],
  ];
  return cards.map(([label, value, sub, accent]) => (
    `<div class="summary-card${accent ? ' summary-card-accent' : ''}">` +
    `<div class="summary-card-label">${label}</div>` +
    `<div class="summary-card-value">${escapeHtml(value)}</div>` +
    `<div class="summary-card-gross">${escapeHtml(sub)}</div>` +
    `</div>`
  )).join('');
}

function baseMoneyHTML(native, nativeCurrency, converted, base, emphasize) {
  const text = formatAmount(converted, base || 'AUD');
  const nativeText = formatAmount(native, nativeCurrency);
  const title = native != null && converted != null && nativeText !== text
    ? ` title="${escapeHtml(nativeText)}"`
    : '';
  const cls = emphasize ? 'money-aud money-net' : 'money-aud';
  return `<div class="${cls}"${title}>${escapeHtml(text)}</div>`;
}

function holdingsTableHTML(model) {
  const rows = (model.rows || []).filter(row => row && row.gross != null);
  if (!(model.rows || []).length) {
    return '<p class="empty-state-view">No open positions. Estimated income uses the shares still held after buys and sells. Add a purchase to include a company.</p>';
  }
  if (!rows.length) {
    return '<p class="empty-state-view">No dividend-paying holdings.</p>';
  }
  const sorted = rows.slice().sort((a, b) => {
    const left = a.netAud == null ? -Infinity : Number(a.netAud);
    const right = b.netAud == null ? -Infinity : Number(b.netAud);
    if (right !== left) return right - left;
    return String(a.symbol || '').localeCompare(String(b.symbol || ''));
  });
  const body = sorted.map(row => {
    const cadence = frequencyLabel(row.frequency);
    return (
      `<tr>` +
      `<td class="td-ticker-portfolio" onclick="analyzeStock('${escapeHtml(row.symbol)}')">` +
      `<span class="wl-ticker">${escapeHtml(row.symbol)}<span class="ticker-goto-icon">↗</span></span>` +
      `<div class="holding-name">${escapeHtml(row.name || '')}</div>` +
      (cadence ? `<div class="holding-cadence">${escapeHtml(cadence)}</div>` : '') +
      `</td>` +
      `<td class="num">${baseMoneyHTML(row.value, row.currency, row.valueAud, model.base)}</td>` +
      `<td class="num">${baseMoneyHTML(row.gross, row.currency, row.grossAud, model.base)}</td>` +
      `<td class="num">${baseMoneyHTML(row.net, row.currency, row.netAud, model.base, true)}</td>` +
      `<td class="num">${escapeHtml(formatYield(row.yieldPct))}</td>` +
      `</tr>`
    );
  }).join('');
  return (
    `<div class="table-wrap"><table class="data-table holdings-table">` +
    `<thead><tr>` +
    `<th>Holding</th><th>Market value</th>` +
    `<th>Gross / year</th><th>Net / year</th><th>Yield</th>` +
    `</tr></thead><tbody>${body}</tbody></table></div>`
  );
}

function shortCashDate(iso) {
  const parts = String(iso || '').slice(0, 10).split('-');
  const month = MONTH_NAMES[Number(parts[1]) - 1];
  const day = Number(parts[2]);
  if (!month || !day) return '';
  return day + ' ' + month;
}

function calendarHTML(model) {
  const calendar = model.calendar || [];
  if (!model.totals || !model.totals.holdingCount) return '';
  const base = model.base || 'AUD';
  const peak = Math.max(0, ...calendar.map(month => Number(month.netAud) || 0));
  const bars = calendar.map(month => {
    const short = MONTH_NAMES[Number(String(month.month || '').split('-')[1]) - 1] || '';
    const net = month.payments.length ? month.netAud : 0;
    const amount = month.payments.length ? formatAmount(net, base) : '';
    const height = peak > 0 && net > 0 ? Math.max(8, Math.round((net / peak) * 100)) : 0;
    const tip = month.label + (month.payments.length ? ' · ' + formatAmount(net, base) + ' net' : ' · no payment');
    return (
      `<div class="cal-bar" title="${escapeHtml(tip)}">` +
      `<span class="cal-bar-amount">${escapeHtml(amount)}</span>` +
      `<span class="cal-bar-track"><span class="cal-bar-fill" style="height:${height}%"></span></span>` +
      `<span class="cal-bar-month">${escapeHtml(short)}</span>` +
      `</div>`
    );
  }).join('');
  const active = calendar.filter(month => month.payments.length);
  if (!active.length) {
    return `<div class="cal-bars">${bars}</div><p class="cal-empty">No payments in the next 12 months.</p>`;
  }
  const cards = active.map(month => {
    const netText = month.netAud == null ? 'n/a' : formatAmount(month.netAud, base) + ' net';
    const grossTip = month.grossAud == null ? '' : ` title="${escapeHtml(formatAmount(month.grossAud, base) + ' gross')}"`;
    const lines = month.payments.map(payment => {
      const badge = payment.status === 'received' ? 'Paid' : (payment.status === 'announced' ? 'Announced' : 'Est.');
      const when = payment.payDate
        ? 'Pay ' + shortCashDate(payment.payDate)
        : (payment.exDate ? 'Ex ' + shortCashDate(payment.exDate) : '');
      const net = formatAmount(payment.netAud, base);
      const grossTipPay = payment.grossAud == null ? '' : ` title="${escapeHtml(formatAmount(payment.grossAud, base) + ' gross')}"`;
      return (
        `<div class="cal-pay">` +
        `<span class="wl-ticker">${escapeHtml(payment.symbol)}</span>` +
        `<span class="cal-badge cal-badge-${payment.status}">${badge}</span>` +
        (when ? `<span class="cal-pay-when">${escapeHtml(when)}</span>` : '') +
        `<span class="cal-pay-money"${grossTipPay}>${escapeHtml(net)}</span>` +
        `</div>`
      );
    }).join('');
    return (
      `<article class="cal-month">` +
      `<div class="cal-month-head"><span>${escapeHtml(month.label)}</span><span class="cal-month-total"${grossTip}>${escapeHtml(netText)}</span></div>` +
      lines +
      `</article>`
    );
  }).join('');
  const nets = active.map(month => month.netAud).filter(value => value != null && Number.isFinite(Number(value)));
  const totalNet = nets.length ? nets.reduce((sum, value) => sum + Number(value), 0) : null;
  const totalText = totalNet == null ? 'n/a' : formatAmount(totalNet, base) + ' net';
  const total = (
    `<div class="cal-year-total">` +
    `<span>12-month total</span>` +
    `<span class="cal-month-total">${escapeHtml(totalText)}</span>` +
    `</div>`
  );
  return `<div class="cal-bars">${bars}</div><div class="cal-list">${cards}</div>` + total;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    HOLDINGS_STORAGE_KEY,
    LEDGER_STORAGE_KEY,
    MIGRATION_NOTICE_KEY,
    SHARES_MAX,
    SHARE_DUST,
    normalizeSymbol,
    parseShares,
    readHoldings,
    isSale,
    ledgerSymbolKey,
    netShares,
    isOpenShareCount,
    holdingsFromLedger,
    positionCostBasis,
    positionPnl,
    formatPositionPnl,
    readMigrationNotice,
    dismissMigrationNotice,
    migrateHoldingsIntoLedger,
    scaleByShares,
    convertMoney,
    yieldOnValue,
    holdingIncome,
    portfolioSnapshot,
    localISODate,
    sharesHeldBeforeExDate,
    nextMonths,
    monthLabel,
    frequencyLabel,
    formatAmount,
    formatYield,
    majorCurrency,
    fxForCurrency,
    costInBase,
    positionCostInBase,
    holdingsSummaryHTML,
    holdingsTableHTML,
    calendarHTML,
    dividendGapNote,
    withholdingLabel,
  };
}
