// My Portfolio holdings. Share counts live in localStorage. Market data
// is only a cached copy of the last light-endpoint response. Income and
// the monthly totals use the same withholding rate as the rest of the app.

const HOLDINGS_STORAGE_KEY = 'dlHoldings';
const HOLDINGS_SHARE_MAX = 1000000000;

function portfolioWithholdingRate(value) {
  if (typeof normalizeWithholdingTax === 'function') return normalizeWithholdingTax(value);
  return require('./withholding.js').normalizeWithholdingTax(value);
}

function finiteOrNull(value) {
  if (value == null || value === '') return null;
  const number = typeof value === 'number' ? value : Number(String(value).trim());
  if (!Number.isFinite(number)) return null;
  return number;
}

function parseShareCount(value) {
  let text = String(value ?? '').trim();
  if (!text) return { ok: false, error: 'Enter a number of shares.' };
  if (text.includes(',') && text.includes('.')) {
    if (text.lastIndexOf(',') > text.lastIndexOf('.')) {
      text = text.replace(/\./g, '').replace(',', '.');
    } else {
      text = text.replace(/,/g, '');
    }
  } else if (text.includes(',')) {
    text = text.replace(',', '.');
  }
  if (!/^\d+(\.\d+)?$/.test(text)) {
    return { ok: false, error: 'Shares must be a positive number. Fractions are allowed.' };
  }
  const number = Number(text);
  if (!Number.isFinite(number) || number <= 0) {
    return { ok: false, error: 'Shares must be greater than zero.' };
  }
  if (number > HOLDINGS_SHARE_MAX) {
    return { ok: false, error: 'That share count is too large.' };
  }
  const shares = Math.round(number * 1e6) / 1e6;
  if (!(shares > 0)) return { ok: false, error: 'Shares must be greater than zero.' };
  return { ok: true, shares };
}

function parseHoldingSymbol(value) {
  const symbol = String(value ?? '').trim().toUpperCase();
  if (!symbol) return { ok: false, error: 'Enter a ticker.' };
  if (!/^[A-Z0-9][A-Z0-9.\-]{0,19}$/.test(symbol)) {
    return { ok: false, error: 'Enter a ticker such as AAPL, SAN.PA or BRK-B.' };
  }
  return { ok: true, symbol };
}

function readHoldings(storage) {
  let parsed;
  try {
    parsed = JSON.parse(storage.getItem(HOLDINGS_STORAGE_KEY) || '[]');
  } catch (e) {
    return [];
  }
  if (!Array.isArray(parsed)) return [];
  const out = [];
  const seen = new Set();
  for (const item of parsed) {
    if (!item || typeof item !== 'object') continue;
    const symbol = parseHoldingSymbol(item.symbol);
    const shares = parseShareCount(item.shares);
    if (!symbol.ok || !shares.ok || seen.has(symbol.symbol)) continue;
    seen.add(symbol.symbol);
    const holding = {
      symbol: symbol.symbol,
      shares: shares.shares,
      companyName: item.companyName ? String(item.companyName) : '',
    };
    if (item.plan && typeof item.plan === 'object') holding.plan = item.plan;
    out.push(holding);
  }
  return out;
}

function writeHoldings(storage, holdings) {
  storage.setItem(HOLDINGS_STORAGE_KEY, JSON.stringify(holdings || []));
}

function upsertHolding(holdings, input) {
  const source = Array.isArray(holdings) ? holdings : [];
  const symbol = parseHoldingSymbol(input && input.symbol);
  const shares = parseShareCount(input && input.shares);
  const next = source.map(item => Object.assign({}, item));
  if (!symbol.ok) return { ok: false, error: symbol.error, holdings: next };
  if (!shares.ok) return { ok: false, error: shares.error, holdings: next };
  const companyName = input && input.companyName ? String(input.companyName) : '';
  const index = next.findIndex(item => item.symbol === symbol.symbol);
  if (index === -1) {
    const created = { symbol: symbol.symbol, shares: shares.shares, companyName };
    if (input && input.plan && typeof input.plan === 'object') created.plan = input.plan;
    next.push(created);
  } else {
    next[index].shares = shares.shares;
    if (companyName) next[index].companyName = companyName;
  }
  return { ok: true, holdings: next, symbol: symbol.symbol };
}

function removeHolding(holdings, symbol) {
  const parsed = parseHoldingSymbol(symbol);
  const key = parsed.ok ? parsed.symbol : String(symbol || '').trim().toUpperCase();
  return (Array.isArray(holdings) ? holdings : []).filter(item => item.symbol !== key);
}

function holdingIncome(forwardPerShare, shares, withholdingRate, fxToAud, price) {
  const out = {
    gross: null,
    net: null,
    grossAud: null,
    netAud: null,
    marketValue: null,
    marketValueAud: null,
    yieldPercent: null,
  };
  const shareCount = finiteOrNull(shares);
  if (shareCount == null || shareCount <= 0) return out;
  const priceN = finiteOrNull(price);
  if (priceN != null && priceN > 0) out.marketValue = priceN * shareCount;
  const forward = finiteOrNull(forwardPerShare);
  if (forward != null && forward >= 0) {
    const rate = portfolioWithholdingRate(withholdingRate);
    out.gross = forward * shareCount;
    out.net = out.gross * (1 - rate / 100);
    if (priceN != null && priceN > 0) out.yieldPercent = (forward / priceN) * 100;
  }
  const fx = finiteOrNull(fxToAud);
  if (fx != null && fx > 0) {
    if (out.gross != null) {
      out.grossAud = out.gross * fx;
      out.netAud = out.net * fx;
    }
    if (out.marketValue != null) out.marketValueAud = out.marketValue * fx;
  }
  return out;
}

function portfolioSummary(rows) {
  let gross = 0;
  let net = 0;
  let value = 0;
  let grossN = 0;
  let netN = 0;
  let valueN = 0;
  let complete = true;
  let anyRow = false;
  for (const row of rows || []) {
    anyRow = true;
    if (!row || typeof row !== 'object') {
      complete = false;
      continue;
    }
    const g = finiteOrNull(row.grossAud);
    const n = finiteOrNull(row.netAud);
    const v = finiteOrNull(row.marketValueAud);
    if (g == null || v == null) complete = false;
    if (g != null) { gross += g; grossN += 1; }
    if (n != null) { net += n; netN += 1; }
    if (v != null) { value += v; valueN += 1; }
  }
  if (!anyRow) complete = false;
  let yieldPercent = null;
  if (complete && anyRow && value > 0 && gross >= 0) yieldPercent = (gross / value) * 100;
  return {
    grossAud: grossN ? gross : null,
    netAud: netN ? net : null,
    marketValueAud: valueN ? value : null,
    yieldPercent,
    complete: complete && anyRow,
  };
}

function calendarMonths(payments, shares, withholdingRate, fxToAud) {
  const shareCount = finiteOrNull(shares);
  if (shareCount == null || shareCount <= 0 || !Array.isArray(payments) || !payments.length) return [];
  const rate = portfolioWithholdingRate(withholdingRate);
  const fx = finiteOrNull(fxToAud);
  const fxOk = fx != null && fx > 0;
  const buckets = new Map();
  for (const payment of payments) {
    if (!payment || !payment.month) continue;
    const amount = finiteOrNull(payment.amountPerShare);
    if (amount == null) continue;
    const gross = amount * shareCount;
    const net = gross * (1 - rate / 100);
    let bucket = buckets.get(payment.month);
    if (!bucket) {
      bucket = {
        month: String(payment.month),
        gross: 0,
        net: 0,
        grossAud: fxOk ? 0 : null,
        netAud: fxOk ? 0 : null,
        announced: false,
        projected: false,
      };
      buckets.set(payment.month, bucket);
    }
    bucket.gross += gross;
    bucket.net += net;
    if (fxOk) {
      bucket.grossAud += gross * fx;
      bucket.netAud += net * fx;
    }
    if (payment.status === 'announced') bucket.announced = true;
    else bucket.projected = true;
  }
  return [...buckets.values()].sort((a, b) => (a.month < b.month ? -1 : a.month > b.month ? 1 : 0));
}

function combineCalendarAud(entries, withholdingRate) {
  const months = new Map();
  let incomplete = false;
  for (const entry of entries || []) {
    const rows = calendarMonths(entry && entry.payments, entry && entry.shares, withholdingRate, entry && entry.fx);
    const fx = finiteOrNull(entry && entry.fx);
    if (rows.length && !(fx > 0)) incomplete = true;
    for (const row of rows) {
      let bucket = months.get(row.month);
      if (!bucket) {
        bucket = {
          month: row.month,
          grossAud: 0,
          netAud: 0,
          announced: false,
          projected: false,
          incomplete: false,
        };
        months.set(row.month, bucket);
      }
      if (row.grossAud == null || row.netAud == null) {
        bucket.incomplete = true;
        incomplete = true;
      } else {
        bucket.grossAud += row.grossAud;
        bucket.netAud += row.netAud;
      }
      bucket.announced = bucket.announced || row.announced;
      bucket.projected = bucket.projected || row.projected;
    }
  }
  return {
    months: [...months.values()].sort((a, b) => (a.month < b.month ? -1 : a.month > b.month ? 1 : 0)),
    incomplete,
  };
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    HOLDINGS_STORAGE_KEY,
    HOLDINGS_SHARE_MAX,
    parseShareCount,
    parseHoldingSymbol,
    readHoldings,
    writeHoldings,
    upsertHolding,
    removeHolding,
    holdingIncome,
    portfolioSummary,
    calendarMonths,
    combineCalendarAud,
  };
}
