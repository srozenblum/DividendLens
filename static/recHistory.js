// Recommendation history for the watchlist.
//
// A refresh compares the label the row already showed with the label from
// the new data, both scored at the thresholds in effect. Moving the yield
// or P/E slider relabels the row on screen and must not add an entry.
// The same from/to pair is stored once per day. Each ticker keeps the
// newest entries only, and tickers that leave the watchlist are dropped.

const REC_HISTORY_LIMIT = 20;

const REC_HISTORY_LABELS = {
  strong_buy: 'Strong Buy',
  buy: 'Buy',
  neutral: 'Neutral',
  avoid_overvalued: 'Overvalued',
  fails_filter: 'Fails filter',
  avoid_no_dividends: 'No dividends',
  avoid: 'Avoid',
  insufficient_data: 'No Data',
};

function recHistorySymbol(symbol) {
  return String(symbol == null ? '' : symbol).trim().toUpperCase();
}

function recHistoryDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || ''));
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    return null;
  }
  return date;
}

function localISODate(now) {
  const date = now instanceof Date ? now : new Date();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return date.getFullYear() + '-' + month + '-' + day;
}

function finiteMetric(value) {
  if (value == null || value === '') return null;
  const number = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(number) ? number : null;
}

function recommendationKeyMetrics(metrics) {
  const src = metrics || {};
  return {
    forwardYield: finiteMetric(src.forwardYield),
    trailingYield: finiteMetric(src.trailingYield),
    per: finiteMetric(src.per),
    payoutRatio: finiteMetric(src.payoutRatio),
    debtToEbitda: finiteMetric(src.debtToEbitda),
    priceToBook: finiteMetric(src.priceToBook),
    minYield: finiteMetric(src.minYield != null ? src.minYield : src.yieldFloor),
    yieldFloor: finiteMetric(src.yieldFloor != null ? src.yieldFloor : src.minYield),
    growerFloor: finiteMetric(src.growerFloor),
    bandPercent: finiteMetric(src.bandPercent),
    dividendCut: src.dividendCut === true,
  };
}

function metricsFromWatchItem(item, minYield, maxPer) {
  const row = item || {};
  const settings = minYield && typeof minYield === 'object' ? minYield : null;
  const floor = settings ? (settings.yieldFloor != null ? settings.yieldFloor : settings.minYield) : minYield;
  return recommendationKeyMetrics({
    forwardYield: row.divYield,
    trailingYield: row.trailingDivYield,
    per: row.per,
    payoutRatio: row.payoutRatio,
    debtToEbitda: row.debtToEbitda,
    priceToBook: row.priceToBook,
    minYield: floor,
    yieldFloor: floor,
    growerFloor: settings ? settings.growerFloor : null,
    bandPercent: settings ? settings.bandPercent : null,
    dividendCut: row.dividendCutRecent === true,
  });
}

function normalizeHistoryList(list) {
  if (!Array.isArray(list)) return [];
  const clean = [];
  for (const entry of list) {
    if (!entry || typeof entry !== 'object') continue;
    if (!recHistoryDate(entry.date) || !entry.from || !entry.to) continue;
    clean.push({
      date: String(entry.date),
      from: String(entry.from),
      to: String(entry.to),
      metrics: recommendationKeyMetrics(entry.metrics),
    });
  }
  return clean;
}

function cloneRecommendationHistory(history) {
  const src = history && typeof history === 'object' && !Array.isArray(history) ? history : {};
  const out = {};
  for (const key of Object.keys(src)) {
    const symbol = recHistorySymbol(key);
    const list = normalizeHistoryList(src[key]);
    if (symbol && list.length) out[symbol] = list;
  }
  return out;
}

function historyLimit(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number < 1) return REC_HISTORY_LIMIT;
  return Math.floor(number);
}

// `source` must be "refresh". "slider" leaves the store unchanged even when
// the two labels differ. Labels are compared as already scored at the
// thresholds in effect; this function does not rescore them.
function applyRecommendationHistory(history, input) {
  const src = input || {};
  const stored = cloneRecommendationHistory(history);
  if (src.source !== 'refresh') {
    return { history: stored, recorded: false, reason: 'not_refresh' };
  }
  const symbol = recHistorySymbol(src.symbol);
  if (!symbol) return { history: stored, recorded: false, reason: 'no_symbol' };
  if (!recHistoryDate(src.date)) return { history: stored, recorded: false, reason: 'bad_date' };
  const from = String(src.previousLabel || '');
  const to = String(src.nextLabel || '');
  if (!from || !to) return { history: stored, recorded: false, reason: 'no_label' };
  if (from === to) return { history: stored, recorded: false, reason: 'unchanged' };

  const list = stored[symbol] ? stored[symbol].slice() : [];
  const date = String(src.date);
  const duplicate = list.some(entry => entry.date === date && entry.from === from && entry.to === to);
  if (duplicate) return { history: stored, recorded: false, reason: 'duplicate' };

  list.push({
    date: date,
    from: from,
    to: to,
    metrics: recommendationKeyMetrics(src.metrics),
  });
  stored[symbol] = list.slice(-historyLimit(src.limit));
  return { history: stored, recorded: true, reason: 'recorded' };
}

function recommendationScorer(explicit) {
  if (typeof explicit === 'function') return explicit;
  if (typeof recommendationForItem === 'function') return recommendationForItem;
  return null;
}

// Score the row as it looked before the refresh and the row after it,
// at the same thresholds. A slider move that is merely saved by the next
// refresh does not record, because both sides use the thresholds in effect.
function recordRefreshedRecommendation(history, input) {
  const src = input || {};
  const scorer = recommendationScorer(src.scorer);
  let previousLabel = src.previousLabel;
  let nextLabel = src.nextLabel;
  const passed = src.settings || {
    yieldFloor: src.yieldFloor != null ? src.yieldFloor : src.minYield,
    growerFloor: src.growerFloor,
    bandPercent: src.bandPercent,
    averageYears: src.averageYears,
    cutLookbackYears: src.cutLookbackYears,
  };
  if (scorer && src.previousItem && src.nextItem) {
    previousLabel = scorer(src.previousItem, passed, src.maxPer);
    nextLabel = scorer(src.nextItem, passed, src.maxPer);
  }
  const metrics = src.metrics || metricsFromWatchItem(src.nextItem, passed, src.maxPer);
  const symbol = src.symbol || (src.nextItem && src.nextItem.symbol) || (src.previousItem && src.previousItem.symbol);
  return applyRecommendationHistory(history, {
    symbol: symbol,
    source: src.source,
    previousLabel: previousLabel,
    nextLabel: nextLabel,
    date: src.date,
    metrics: metrics,
    limit: src.limit,
  });
}

function recommendationHistoryFor(history, symbol) {
  const stored = cloneRecommendationHistory(history);
  return stored[recHistorySymbol(symbol)] || [];
}

// Oldest first. Same-day entries keep the order they were recorded, so the
// last one is the newest change even if a caller stored them out of order.
function chronologicalRecommendationHistory(history, symbol) {
  return recommendationHistoryFor(history, symbol)
    .map((entry, index) => ({ entry, index }))
    .sort((a, b) => {
      if (a.entry.date < b.entry.date) return -1;
      if (a.entry.date > b.entry.date) return 1;
      return a.index - b.index;
    })
    .map(item => item.entry);
}

function latestRecommendationChange(history, symbol) {
  const list = chronologicalRecommendationHistory(history, symbol);
  return list.length ? list[list.length - 1] : null;
}

function pruneRecommendationHistory(history, symbols) {
  const keep = new Set((symbols || []).map(recHistorySymbol).filter(Boolean));
  const stored = cloneRecommendationHistory(history);
  const out = {};
  for (const symbol of Object.keys(stored)) {
    if (keep.has(symbol)) out[symbol] = stored[symbol];
  }
  return out;
}

function forgetRecommendationHistory(history, symbol) {
  const stored = cloneRecommendationHistory(history);
  delete stored[recHistorySymbol(symbol)];
  return stored;
}

function clearRecommendationHistory() {
  return {};
}

function historyAgeDays(date, today) {
  const from = recHistoryDate(date);
  const to = recHistoryDate(today);
  if (!from || !to) return null;
  return Math.round((to.getTime() - from.getTime()) / 86400000);
}

function historyAgeText(date, today) {
  const days = historyAgeDays(date, today);
  if (days == null) return '';
  if (days <= 0) return 'today';
  if (days === 1) return '1 day ago';
  return days + ' days ago';
}

function recommendationLabel(code) {
  return REC_HISTORY_LABELS[code] || String(code || '');
}

function formatRecommendationChange(entry, today) {
  if (!entry) return '';
  const age = historyAgeText(entry.date, today);
  const move = recommendationLabel(entry.from) + ' -> ' + recommendationLabel(entry.to);
  return age ? move + ', ' + age : move;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    REC_HISTORY_LIMIT,
    REC_HISTORY_LABELS,
    recHistorySymbol,
    localISODate,
    recommendationKeyMetrics,
    cloneRecommendationHistory,
    applyRecommendationHistory,
    recordRefreshedRecommendation,
    recommendationHistoryFor,
    chronologicalRecommendationHistory,
    latestRecommendationChange,
    pruneRecommendationHistory,
    forgetRecommendationHistory,
    clearRecommendationHistory,
    historyAgeText,
    formatRecommendationChange,
    recommendationLabel,
  };
}
