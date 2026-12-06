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
  const out = {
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
    cutLookbackYears: finiteMetric(src.cutLookbackYears),
    dividendCut: src.dividendCut === true,
  };
  const yieldState = historyStateWord(src.yieldState);
  const peState = historyStateWord(src.peState);
  if (yieldState) out.yieldState = yieldState;
  if (peState) out.peState = peState;
  if (src.yieldShort === true) out.yieldShort = true;
  if (src.peShort === true) out.peShort = true;
  const years = finiteMetric(src.averageYears);
  if (years != null) out.averageYears = years;
  return out;
}

function historyStateWord(value) {
  const text = String(value || '');
  if (text === 'better' || text === 'near' || text === 'worse' || text === 'none') return text;
  return '';
}

function metricsFromWatchItem(item, minYield, maxPer) {
  const row = item || {};
  const settings = minYield && typeof minYield === 'object' ? minYield : null;
  const stored = row.scoreSettings && typeof row.scoreSettings === 'object' ? row.scoreSettings : null;
  const pick = (key, fallback) => {
    if (stored && stored[key] != null) return stored[key];
    if (row[key] != null) return row[key];
    return fallback;
  };
  const floor = pick('yieldFloor', settings ? (settings.yieldFloor != null ? settings.yieldFloor : settings.minYield) : minYield);
  return recommendationKeyMetrics({
    forwardYield: row.divYield,
    trailingYield: row.trailingDivYield,
    per: row.per,
    payoutRatio: row.payoutRatio,
    debtToEbitda: row.debtToEbitda,
    priceToBook: row.priceToBook,
    minYield: floor,
    yieldFloor: floor,
    growerFloor: pick('growerFloor', settings ? settings.growerFloor : null),
    bandPercent: pick('bandPercent', settings ? settings.bandPercent : null),
    averageYears: pick('averageYears', settings ? settings.averageYears : null),
    cutLookbackYears: pick('cutLookbackYears', settings ? settings.cutLookbackYears : null),
    dividendCut: row.dividendCutRecent === true || row.dividendCut === true,
    yieldState: row.yieldState,
    peState: row.peState,
    yieldShort: row.yieldShort === true,
    peShort: row.peShort === true,
  });
}

function normalizeHistoryList(list) {
  if (!Array.isArray(list)) return [];
  const clean = [];
  for (const entry of list) {
    if (!entry || typeof entry !== 'object') continue;
    if (!recHistoryDate(entry.date) || !entry.from || !entry.to) continue;
    const row = {
      date: String(entry.date),
      from: String(entry.from),
      to: String(entry.to),
      metrics: recommendationKeyMetrics(entry.metrics),
    };
    if (entry.previousMetrics) row.previousMetrics = recommendationKeyMetrics(entry.previousMetrics);
    clean.push(row);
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

  const storedEntry = {
    date: date,
    from: from,
    to: to,
    metrics: recommendationKeyMetrics(src.metrics),
  };
  if (src.previousMetrics) storedEntry.previousMetrics = recommendationKeyMetrics(src.previousMetrics);
  list.push(storedEntry);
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
  const previousMetrics = src.previousMetrics || (src.previousItem ? metricsFromWatchItem(src.previousItem, passed, src.maxPer) : null);
  const symbol = src.symbol || (src.nextItem && src.nextItem.symbol) || (src.previousItem && src.previousItem.symbol);
  return applyRecommendationHistory(history, {
    symbol: symbol,
    source: src.source,
    previousLabel: previousLabel,
    nextLabel: nextLabel,
    date: src.date,
    metrics: metrics,
    previousMetrics: previousMetrics,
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

function historyFloorText(value) {
  const number = finiteMetric(value);
  if (number == null) return '';
  if (Math.abs(number - Math.round(number)) < 1e-9) return String(Math.round(number));
  return String(Math.round(number * 10) / 10);
}

function changeWhen(date, today) {
  const days = historyAgeDays(date, today);
  if (days == null) return '';
  if (days <= 0) return 'today';
  const parsed = recHistoryDate(date);
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return 'on ' + parsed.getUTCDate() + ' ' + months[parsed.getUTCMonth()];
}

// Why the label moved, from the snapshot stored with the change.
// Missing fields return '' so an old entry still renders a generic line.
function labelChangeReason(entry) {
  const prev = entry && entry.previousMetrics;
  const next = entry && entry.metrics;
  if (!prev || !next) return '';

  const sameNumber = (a, b) => finiteMetric(a) === finiteMetric(b);
  const dataSame = sameNumber(prev.forwardYield, next.forwardYield) && sameNumber(prev.per, next.per) && prev.dividendCut === next.dividendCut;
  const settingMoved = (key) => prev[key] != null && next[key] != null && !sameNumber(prev[key], next[key]);
  const floorChanged = settingMoved('yieldFloor');
  const bandChanged = settingMoved('bandPercent');
  const yearsChanged = settingMoved('averageYears');
  const growerChanged = settingMoved('growerFloor');
  const lookbackChanged = settingMoved('cutLookbackYears');
  const statesChanged = (prev.yieldState && next.yieldState && prev.yieldState !== next.yieldState)
    || (prev.peState && next.peState && prev.peState !== next.peState);
  if (dataSame && (floorChanged || bandChanged || yearsChanged || growerChanged || lookbackChanged || statesChanged)) {
    return 'criteria changed';
  }

  if (next.dividendCut === true && prev.dividendCut !== true) return 'it cut its dividend';
  if (prev.dividendCut === true && next.dividendCut !== true) return 'the dividend cut is no longer in the window';

  const floor = next.yieldFloor != null ? next.yieldFloor : prev.yieldFloor;
  if (floor != null && prev.forwardYield != null && next.forwardYield != null) {
    if (prev.forwardYield >= floor && next.forwardYield < floor) return 'yield fell below ' + historyFloorText(floor) + '%';
    if (prev.forwardYield < floor && next.forwardYield >= floor) return 'yield reached ' + historyFloorText(floor) + '%';
  }

  if (prev.peState && next.peState && prev.peState !== next.peState) {
    if (next.peShort) return 'not enough P/E history';
    if (next.peState === 'better') return 'P/E now below its median';
    if (next.peState === 'worse') return 'P/E now above its median';
    if (next.peState === 'near') return 'P/E now near its median';
  }
  if (prev.yieldState && next.yieldState && prev.yieldState !== next.yieldState) {
    if (next.yieldShort) return 'not enough yield history';
    if (next.yieldState === 'better') return 'yield now above its median';
    if (next.yieldState === 'worse') return 'yield now below its median';
    if (next.yieldState === 'near') return 'yield now near its median';
  }
  return '';
}

function labelChangeLine(entry, today) {
  if (!entry || !entry.from) return '';
  const when = changeWhen(entry.date, today);
  const head = when ? 'From ' + recommendationLabel(entry.from) + ' ' + when : 'From ' + recommendationLabel(entry.from);
  let why = '';
  try { why = labelChangeReason(entry); }
  catch (err) { why = ''; }
  return why ? head + ': ' + why : head;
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
    labelChangeReason,
    labelChangeLine,
  };
}
