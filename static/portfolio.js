// My Portfolio. Holdings live in this browser only. Income is the forward
// annual dividend per share times the shares, gross and net of the single
// withholding rate. AUD amounts use the rate from /api/fx. A missing
// figure is null, which the page shows as n/a.

const HOLDINGS_STORAGE_KEY = 'dlHoldings';
const SHARES_MAX = 1000000000;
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

function describeShares(value) {
  const trimmed = String(value ?? '').trim();
  if (!trimmed) return 'Enter the number of shares.';
  const numeric = trimmed.replace(/,/g, '');
  if (!/^\d+(\.\d+)?$/.test(numeric)) {
    return 'Use a number greater than zero. Fractions are allowed, for example 12.5.';
  }
  if (Number(numeric) > SHARES_MAX) return 'That share count is too large.';
  if (parseShares(trimmed) == null) return 'Enter a number of shares greater than zero.';
  return null;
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

function writeHoldings(storage, holdings) {
  storage.setItem(HOLDINGS_STORAGE_KEY, JSON.stringify(holdings));
}

function upsertHolding(storage, input) {
  const symbol = normalizeSymbol(input && input.symbol);
  if (!symbol) return { ok: false, error: 'Enter a ticker, for example KO or SAN.PA.' };
  const message = describeShares(input && input.shares);
  if (message) return { ok: false, error: message };
  const shares = parseShares(input.shares);
  const typedName = String((input && input.name) || '').trim().slice(0, 120);
  const holdings = readHoldings(storage);
  const index = holdings.findIndex(row => row.symbol === symbol);
  const previous = index === -1 ? null : holdings[index];
  const next = { symbol, shares, name: typedName || (previous && previous.name) || '' };
  if (index === -1) holdings.push(next);
  else holdings[index] = next;
  writeHoldings(storage, holdings);
  return { ok: true, holdings };
}

function removeHolding(storage, symbol) {
  const wanted = normalizeSymbol(symbol);
  const holdings = readHoldings(storage).filter(row => row.symbol !== wanted);
  writeHoldings(storage, holdings);
  return holdings;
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

function fxForCurrency(currency, fxRate) {
  if (currency && String(currency).toUpperCase() === 'AUD') {
    const supplied = Number(fxRate);
    if (Number.isFinite(supplied) && supplied > 0) return supplied;
    return 1;
  }
  const rate = Number(fxRate);
  if (!Number.isFinite(rate) || rate <= 0) return null;
  return rate;
}

function holdingIncome(plan, shares, fxRate, taxRate) {
  const currency = plan && plan.currency ? plan.currency : null;
  const gross = scaleByShares(plan && plan.annualDividendPerShare, shares);
  const net = gross == null ? null : netOfWithholdingFn(gross, taxRate);
  const rate = fxForCurrency(currency, fxRate);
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

function portfolioSnapshot(holdings, quotes, fxRates, taxRate) {
  const rates = fxRates || {};
  const rows = (holdings || []).map(holding => {
    const quote = quotes && quotes[holding.symbol] ? quotes[holding.symbol] : null;
    const plan = quote && quote.incomePlan ? quote.incomePlan : null;
    const income = holdingIncome(plan, holding.shares, plan ? rates[plan.currency] : null, taxRate);
    const name = (holding.name || (quote && quote.companyName) || '').trim();
    return {
      symbol: holding.symbol,
      name,
      shares: holding.shares,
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
        const gross = scaleByShares(payment.amountPerShare, row.shares);
        const net = gross == null ? null : netOfWithholdingFn(gross, taxRate);
        const rate = fxForCurrency(row.currency, rates[row.currency]);
        payments.push({
          symbol: row.symbol,
          status: payment.status === 'announced' ? 'announced' : 'projected',
          exDate: payment.exDate || null,
          payDate: payment.payDate || null,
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
      grossAud: payments.length && !incomplete ? sumOrNull(payments.map(payment => payment.grossAud)) : null,
      netAud: payments.length && !incomplete ? sumOrNull(payments.map(payment => payment.netAud)) : null,
    };
  });

  return { rows, totals, calendar, taxRate: netOfWithholdingFn(100, taxRate) == null ? null : taxRate };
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

function moneyLines(native, nativeCurrency, aud) {
  const nativeText = formatAmount(native, nativeCurrency);
  if (nativeCurrency === 'AUD') {
    return `<div class="money-aud">${escapeHtml(nativeText)}</div>`;
  }
  return `<div class="money-native">${escapeHtml(nativeText)}</div>` +
    `<div class="money-aud">${escapeHtml(formatAmount(aud, 'AUD'))}</div>`;
}

function holdingsSummaryHTML(model) {
  const totals = model.totals || {};
  if (!totals.holdingCount) return '';
  const cards = [
    ['Market value', formatAmount(totals.valueAud, 'AUD')],
    ['Gross income / year', formatAmount(totals.grossAud, 'AUD')],
    ['Net income / year', formatAmount(totals.netAud, 'AUD')],
    ['Yield on value', formatYield(totals.yieldPct)],
  ];
  return cards.map(([label, value], index) => (
    `<div class="summary-card${index === 2 ? ' summary-card-accent' : ''}">` +
    `<div class="summary-card-label">${label}</div>` +
    `<div class="summary-card-value">${escapeHtml(value)}</div>` +
    `</div>`
  )).join('');
}

function holdingsTableHTML(model) {
  const rows = model.rows || [];
  if (!rows.length) {
    return '<p class="empty-state-view">Add a holding to see the dividend income it would pay you. You can also add one from the watchlist or from an analysis.</p>';
  }
  const body = rows.map(row => {
    const cadence = frequencyLabel(row.frequency);
    return (
      `<tr>` +
      `<td class="td-ticker-portfolio" onclick="analyzeStock('${escapeHtml(row.symbol)}')">` +
      `<span class="wl-ticker">${escapeHtml(row.symbol)}<span class="ticker-goto-icon">↗</span></span>` +
      `<div class="holding-name">${escapeHtml(row.name || '')}</div>` +
      (cadence ? `<div class="holding-cadence">${escapeHtml(cadence)}</div>` : '') +
      `</td>` +
      `<td class="num">${escapeHtml(formatShares(row.shares))}</td>` +
      `<td class="num">${moneyLines(row.value, row.currency, row.valueAud)}</td>` +
      `<td class="num">${moneyLines(row.gross, row.currency, row.grossAud)}</td>` +
      `<td class="num">${moneyLines(row.net, row.currency, row.netAud)}</td>` +
      `<td class="num">${escapeHtml(formatYield(row.yieldPct))}</td>` +
      `<td><div class="table-actions">` +
      `<button class="table-btn-analyze" onclick="openHoldingModal('${escapeHtml(row.symbol)}')">Edit</button>` +
      `<button class="table-btn-remove" title="Remove" onclick="removeHoldingFromPortfolio('${escapeHtml(row.symbol)}')">×</button>` +
      `</div></td>` +
      `</tr>`
    );
  }).join('');
  return (
    `<div class="table-wrap"><table class="data-table holdings-table">` +
    `<thead><tr>` +
    `<th>Holding</th><th>Shares</th><th>Market value</th>` +
    `<th>Gross / year</th><th>Net / year</th><th>Yield</th><th></th>` +
    `</tr></thead><tbody>${body}</tbody></table></div>`
  );
}

function calendarHTML(model) {
  const calendar = model.calendar || [];
  if (!model.totals || !model.totals.holdingCount) return '';
  const cards = calendar.map(month => {
    let headline = '—';
    if (month.payments.length) {
      headline = month.incomplete
        ? 'n/a'
        : escapeHtml(formatAmount(month.grossAud, 'AUD')) +
          ' <span class="cal-net">net ' + escapeHtml(formatAmount(month.netAud, 'AUD')) + '</span>';
    }
    const lines = month.payments.map(payment => {
      const badge = payment.status === 'announced' ? 'Announced' : 'Projected';
      const when = payment.payDate ? 'Pay ' + payment.payDate : (payment.exDate ? 'Ex ' + payment.exDate : '');
      return (
        `<div class="cal-pay">` +
        `<div class="cal-pay-main">` +
        `<span class="wl-ticker">${escapeHtml(payment.symbol)}</span>` +
        `<span class="cal-badge cal-badge-${payment.status}">${badge}</span>` +
        `</div>` +
        `<div class="cal-pay-money">${moneyLines(payment.gross, payment.currency, payment.grossAud)}</div>` +
        (when ? `<div class="cal-pay-when">${escapeHtml(when)}</div>` : '') +
        `</div>`
      );
    }).join('');
    return (
      `<article class="cal-month">` +
      `<div class="cal-month-head"><span>${escapeHtml(month.label)}</span><span class="cal-month-total">${headline}</span></div>` +
      (lines || '<p class="cal-empty">No payment</p>') +
      `</article>`
    );
  }).join('');
  return `<div class="cal-grid">${cards}</div>`;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    HOLDINGS_STORAGE_KEY,
    SHARES_MAX,
    normalizeSymbol,
    parseShares,
    describeShares,
    readHoldings,
    writeHoldings,
    upsertHolding,
    removeHolding,
    scaleByShares,
    convertMoney,
    yieldOnValue,
    holdingIncome,
    portfolioSnapshot,
    nextMonths,
    monthLabel,
    frequencyLabel,
    formatAmount,
    formatYield,
    holdingsSummaryHTML,
    holdingsTableHTML,
    calendarHTML,
  };
}
