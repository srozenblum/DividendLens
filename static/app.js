'use strict';

// ===== Module state =====

let chartInstance        = null;
let portfolioChartInst   = null;
let priceChartHistory    = null;
let currentTicker        = null;
let currentName          = null;
let currentSector        = null;
let currentRec           = null;
let currentIndustry      = null;
let currentDivYield      = null;
let currentTrailingDivYield = null;
let currentYieldComparison = null;
let currentPer           = null;
let currentDividendTrend = null;
let currentAnalysis      = null;
let currentView          = 'analyze';

// ===== Config =====

const METRICS = [
  { key: 'per',           label: 'P/E Ratio',    scoreKey: 'perScore',    fmt: v => v.toFixed(1) + 'x',  tooltip: 'The Price-to-Earnings ratio tells you how many years of current profits you\'re paying for the stock. A PER of 15 or below is generally considered cheap. Above 20 may mean the stock is expensive — unless the company is growing fast.' },
  { key: 'dividendYield', label: 'Div. Yield',    scoreKey: 'yieldScore',  fmt: v => v.toFixed(2) + '%', hasTrend: true, tooltip: 'Dividend yield shows how much the company pays you annually as a percentage of the current price. A yield between 3% and 6% is the sweet spot for dividend investors. Higher isn\'t always better — a very high yield can signal the dividend is at risk. The historical comparison shows whether the current yield is high or low relative to the past 3 years — a yield above its historical average may indicate the stock is cheaper than usual.' },
  { key: 'priceToBook',   label: 'Price / Book',  scoreKey: 'bookScore',   fmt: v => v.toFixed(2) + 'x', tooltip: 'Compares the stock price to the company\'s net asset value. Below 1 means you\'re buying the company for less than its assets are worth — potentially a bargain. Most useful for banks, utilities and companies with lots of physical assets.' },
  { key: 'debtToEbitda',  label: 'Debt / EBITDA', scoreKey: 'debtScore',   fmt: v => v.toFixed(2) + 'x', tooltip: 'Measures how many years of operating profit it would take to pay off all debt. Below 3 is healthy. Above 4 starts to be a concern. Very stable companies like utilities can handle higher levels.' },
  { key: 'payoutRatio',   label: 'Payout Ratio',  scoreKey: 'payoutScore', fmt: v => v.toFixed(1) + '%', tooltip: 'The percentage of earnings paid out as dividends. Between 40–60% is ideal — enough reward for shareholders while keeping money to grow. Above 80% may be unsustainable long-term.' },
];

const YIELD_FORWARD_TOOLTIP = 'The latest dividend, annualised, divided by the current price. The recommendation compares this yield with the company\'s own average.';
const METHOD_TOOLTIP = 'Buy when the yield and the P/E look attractive versus this company\'s own median, and do not sell. The dot is green when the figure is better than that median, grey when it is close, and red when it is worse. A hollow dot means there is not enough history. A dividend cut fails the filter. Other figures are under See details.';
const YIELD_TRAILING_TOOLTIP = 'The sum of dividends paid over the last 12 months, divided by the current price. This is the figure brokers such as Revolut usually show.';
const YIELD_COLUMN_TOOLTIP = YIELD_FORWARD_TOOLTIP + ' The trailing 12-month yield for each row is in the info tip on that cell, and on the analysis page.';
const DEBT_UNUSED_TOOLTIP = 'Debt/EBITDA is not used in the recommendation for banks and insurers. EBITDA is not a meaningful measure of a bank or an insurer, so this ratio does not change the label.';
const BOOK_UNUSED_TOOLTIP = 'Price/Book is not used in the recommendation for banks and insurers. The label uses the forward yield, P/E, and a dividend cut when there is one.';

const SCORE_CFG = {
  perScore: {
    better:         { label: 'Below average', cls: 's-green'  },
    near:           { label: 'Near average',  cls: 's-yellow' },
    worse:          { label: 'Above average', cls: 's-red'    },
    buy:            { label: 'Undervalued',   cls: 's-green'  },
    neutral:        { label: 'Fair Value',    cls: 's-yellow' },
    expensive:      { label: 'Expensive',     cls: 's-red'    },
    unavailable:    { label: 'N/A',           cls: 's-gray'   },
    not_applicable: { label: 'Not Applicable', cls: 's-gray'  },
  },
  yieldScore: {
    better:         { label: 'Above average', cls: 's-green'  },
    near:           { label: 'Near average',  cls: 's-yellow' },
    worse:          { label: 'Below average', cls: 's-red'    },
    buy:            { label: 'High Yield', cls: 's-green'  },
    neutral:        { label: 'Moderate',   cls: 's-yellow' },
    low:            { label: 'Low Yield',  cls: 's-yellow' },
    none:           { label: 'No Divs',    cls: 's-red'    },
    not_applicable: { label: 'Not Applicable', cls: 's-gray' },
  },
  bookScore: {
    buy:            { label: 'Undervalued',   cls: 's-green'  },
    fair:           { label: 'Fair Value',    cls: 's-yellow' },
    expensive:      { label: 'Overvalued',    cls: 's-red'    },
    unavailable:    { label: 'N/A',           cls: 's-gray'   },
    not_applicable: { label: 'Not Applicable', cls: 's-gray'  },
  },
  debtScore: {
    safe:           { label: 'Low Debt',  cls: 's-green'  },
    moderate:       { label: 'Moderate',  cls: 's-yellow' },
    high:           { label: 'High Debt', cls: 's-red'    },
    unavailable:    { label: 'N/A',       cls: 's-gray'   },
    not_applicable: { label: 'Not Applicable', cls: 's-gray' },
  },
  payoutScore: {
    healthy:        { label: 'Healthy',   cls: 's-green'  },
    high:           { label: 'High',      cls: 's-yellow' },
    very_high:      { label: 'Very High', cls: 's-red'    },
    low:            { label: 'Low',       cls: 's-yellow' },
    unavailable:    { label: 'N/A',       cls: 's-gray'   },
    not_applicable: { label: 'Not Applicable', cls: 's-gray' },
  },
};

const RECOMMENDATION_ORDER = {
  strong_buy:         1,
  buy:                2,
  neutral:            3,
  avoid_overvalued:   4,
  fails_filter:       5,
  avoid_no_dividends: 6,
  insufficient_data:  7,
};

const REC_CFG = {
  strong_buy:         { icon: '◉', label: 'Recommendation', text: 'Strong Buy',     cls: 'strong_buy'         },
  buy:                { icon: '◎', label: 'Recommendation', text: 'Buy',            cls: 'buy'                },
  neutral:            { icon: '◌', label: 'Recommendation', text: 'Neutral',        cls: 'neutral'            },
  avoid_overvalued:   { icon: '✕', label: 'Recommendation', text: 'Overvalued',     cls: 'avoid_overvalued'   },
  fails_filter:       { icon: '–', label: 'Recommendation', text: 'Fails filter',   cls: 'fails_filter'       },
  avoid_no_dividends: { icon: '◯', label: 'Recommendation', text: 'No dividends',   cls: 'avoid_no_dividends' },
  insufficient_data:  { icon: '?', label: 'Recommendation', text: 'No data',        cls: 'insufficient_data'  },
};

const TREND_CFG = {
  growing:           { icon: '📈', label: 'Growing dividend',  cls: 's-green'  },
  stable:            { icon: '→',  label: 'Stable dividend',   cls: 's-yellow' },
  declining:         { icon: '📉', label: 'Declining dividend', cls: 's-red'   },
  insufficient_data: { icon: '⚠',  label: 'Limited history',   cls: 's-gray'  },
};

const WL_TREND_CFG = {
  growing:           { icon: '↑', label: 'Growing',  color: 'var(--trend-growing)' },
  stable:            { icon: '→', label: 'Stable',   color: 'var(--trend-stable)' },
  declining:         { icon: '↓', label: 'Declining', color: 'var(--trend-declining)' },
  insufficient_data: { icon: '?', label: 'Limited',  color: 'var(--trend-limited)' },
};

const DIVIDEND_MINI_TREND = {
  growing:           { text: '↑ Growing',        color: 'var(--trend-growing)' },
  stable:            { text: '→ Stable',          color: 'var(--trend-stable)' },
  declining:         { text: '↓ Declining',       color: 'var(--trend-declining)' },
  insufficient_data: { text: '? Limited history', color: 'var(--trend-limited)' },
};

const REC_BADGE_CFG = {
  strong_buy:         { label: 'Strong Buy',    cls: 'rp-strong-buy'         },
  buy:                { label: 'Buy',           cls: 'rp-buy'                },
  neutral:            { label: 'Neutral',       cls: 'rp-neutral'            },
  avoid_overvalued:   { label: 'Overvalued',    cls: 'rp-avoid-overvalued'   },
  fails_filter:       { label: 'Fails filter',  cls: 'rp-fails-filter'       },
  avoid_no_dividends: { label: 'No dividends',  cls: 'rp-avoid-no-dividends' },
  avoid:              { label: 'Avoid',         cls: 'rp-avoid'              },
  insufficient_data:  { label: 'No Data',       cls: 'rp-gray'               },
};

const SECTOR_ORDER = [
  'Water',
  'Food & Beverages',
  'Restaurants',
  'Automobiles & Luxury',
  'Infrastructure & Highways',
  'Banks',
  'Payments',
  'Asset Management',
  'Insurance',
  'Financial Services',
  'Construction',
  'Consumer Staples',
  'Consumer Cyclical',
  'Retail & Distribution',
  'Utilities & Electric',
  'Oil & Gas',
  'Pharmaceuticals',
  'Biotech & Healthtech',
  'Holdings & Conglomerates',
  'Industrials',
  'Real Estate',
  'Basic Materials',
  'Chemicals',
  'Technology',
  'Telecommunications',
  'Media & Entertainment',
  'Other',
];


// ===== Settings =====

function snapSetting(value, min, max, step, fallback) {
  const n = parseFloat(value);
  if (!Number.isFinite(n)) return fallback;
  const clamped = Math.min(max, Math.max(min, n));
  const steps = Math.round((clamped - min) / step);
  return Math.round((min + steps * step) * 1000) / 1000;
}

function readStoredNumber(key, fallback) {
  const raw = localStorage.getItem(key);
  if (raw == null || raw === '') return fallback;
  const n = parseFloat(raw);
  return Number.isFinite(n) ? n : fallback;
}

function getScoreSettings() {
  const storedFloor = localStorage.getItem('dlYieldFloor');
  const legacyFloor = storedFloor == null ? localStorage.getItem('dlMinYield') : storedFloor;
  return normalizeScoreSettings({
    yieldFloor: legacyFloor,
    growerFloor: readStoredNumber('dlGrowerFloor', 3),
    bandPercent: readStoredNumber('dlBandPercent', 10),
    averageYears: readStoredNumber('dlAverageYears', 10),
    cutLookbackYears: readStoredNumber('dlCutLookbackYears', 5),
  });
}

function scoreSettingsPayload() {
  const settings = getScoreSettings();
  return {
    yield_floor: String(settings.yieldFloor),
    grower_floor: String(settings.growerFloor),
    band_percent: String(settings.bandPercent),
    average_years: String(settings.averageYears),
    cut_lookback_years: String(settings.cutLookbackYears),
  };
}

function getMinYield() {
  return getScoreSettings().yieldFloor;
}

function getMaxPer() {
  return 15;
}

const BASE_CURRENCIES = ['EUR', 'AUD', 'USD', 'GBP'];

function getBaseCurrency() {
  const stored = String(localStorage.getItem('dlBaseCurrency') || '').toUpperCase();
  if (BASE_CURRENCIES.includes(stored)) return stored;
  const legacy = localStorage.getItem('dlCurrency');
  if (legacy === '$') return 'USD';
  if (legacy === '£') return 'GBP';
  if (legacy === 'A$' || legacy === 'AUD') return 'AUD';
  return 'EUR';
}

function getWithholdingTax() {
  return readWithholdingTax(localStorage);
}

function refreshWithholdingViews() {
  _renderDividendsFromCache();
  if (currentView === 'dividends') _renderDividendsTabContent();
  if (document.getElementById('portfolio-income-summary')) renderPortfolioIncome();
}

function onWithholdingTaxInput(val) {
  const trimmed = String(val ?? '').trim();
  // Let the user clear the box before typing the next rate. Blur commits it.
  if (trimmed === '') return;
  const v = writeWithholdingTax(trimmed, localStorage);
  const taxInput = document.getElementById('withholding-tax-input');
  if (taxInput && taxInput.value !== String(v)) taxInput.value = String(v);
  refreshWithholdingViews();
}

function commitWithholdingTax() {
  const taxInput = document.getElementById('withholding-tax-input');
  if (!taxInput) return;
  const trimmed = String(taxInput.value ?? '').trim();
  const v = trimmed === '' ? readWithholdingTax(localStorage) : writeWithholdingTax(trimmed, localStorage);
  taxInput.value = String(v);
  refreshWithholdingViews();
}

function initSettings() {
  const theme = localStorage.getItem('dlTheme') || 'dark';
  applyTheme(theme, false);

  updateCurrencyBtns(getBaseCurrency());

  const taxInput = document.getElementById('withholding-tax-input');
  if (taxInput) {
    taxInput.min = String(WITHHOLDING_TAX_MIN);
    taxInput.max = String(WITHHOLDING_TAX_MAX);
    taxInput.value = String(getWithholdingTax());
  }

  writeScoreSettingInputs(getScoreSettings(), false);
}

function writeScoreSettingInputs(settings, save) {
  const fields = [
    ['yield-floor-input', settings.yieldFloor, 'dlYieldFloor'],
    ['grower-floor-input', settings.growerFloor, 'dlGrowerFloor'],
    ['band-input', settings.bandPercent, 'dlBandPercent'],
    ['average-years-input', settings.averageYears, 'dlAverageYears'],
    ['cut-lookback-input', settings.cutLookbackYears, 'dlCutLookbackYears'],
  ];
  for (const [id, value, key] of fields) {
    const input = document.getElementById(id);
    if (input && document.activeElement !== input) input.value = String(value);
    if (save) localStorage.setItem(key, String(value));
  }
  if (save) localStorage.setItem('dlMinYield', String(settings.yieldFloor));
}

function onScoreSettingInput() {
  const settings = normalizeScoreSettings({
    yieldFloor: document.getElementById('yield-floor-input')?.value,
    growerFloor: document.getElementById('grower-floor-input')?.value,
    bandPercent: document.getElementById('band-input')?.value,
    averageYears: document.getElementById('average-years-input')?.value,
    cutLookbackYears: document.getElementById('cut-lookback-input')?.value,
  });
  writeScoreSettingInputs(settings, true);
  onThresholdsChanged();
}

function resetScoreSettings() {
  const settings = normalizeScoreSettings({});
  writeScoreSettingInputs(settings, true);
  onThresholdsChanged();
}

function toggleSettings() {
  const panel = document.getElementById('settings-panel');
  const btn   = document.getElementById('settings-btn');
  if (!panel) return;
  const isNowHidden = panel.classList.toggle('hidden');
  btn?.classList.toggle('active', !isNowHidden);
}

function closeSettings() {
  document.getElementById('settings-panel')?.classList.add('hidden');
  document.getElementById('settings-btn')?.classList.remove('active');
}

function cssColor(name) {
  return getComputedStyle(document.body).getPropertyValue(name).trim();
}

function applyTheme(theme, save = true) {
  document.body.classList.toggle('light-theme', theme === 'light');
  document.getElementById('theme-dark-btn')?.classList.toggle('active', theme === 'dark');
  document.getElementById('theme-light-btn')?.classList.toggle('active', theme === 'light');
  if (save) localStorage.setItem('dlTheme', theme);
  refreshThemedCharts();
}

function refreshThemedCharts() {
  if (chartInstance && priceChartHistory && priceChartHistory.length) {
    renderChart(priceChartHistory);
  }
  if (portfolioChartInst) renderPortfolioSectorChart(getPortfolio());
  if (divTabChartInst && _dividendsTabCache) _renderDividendsTabContent();
}

function setTheme(theme) {
  applyTheme(theme);
}

function updateCurrencyBtns(code) {
  const base = BASE_CURRENCIES.includes(code) ? code : 'EUR';
  for (const item of BASE_CURRENCIES) {
    document.getElementById('currency-' + item.toLowerCase() + '-btn')?.classList.toggle('active', item === base);
  }
}

function setBaseCurrency(code) {
  const next = BASE_CURRENCIES.includes(code) ? code : 'EUR';
  localStorage.setItem('dlBaseCurrency', next);
  updateCurrencyBtns(next);
  fxCache = { quote: '', rates: {}, missing: [] };
  holdingFx = {};
  portfolioIncomeLoaded = false;
  _dividendsCache = null;
  _dividendsTabCache = null;
  if (currentView === 'portfolio') renderPortfolio();
  if (currentView === 'dividends') renderDividendsView();
  if (currentView === 'watchlist') renderWatchlistTable();
  if (currentAnalysis) renderResults(currentAnalysis);
}

function onThresholdsChanged() {
  if (currentAnalysis) {
    const live = liveScores(currentAnalysis);
    currentRec = live.overallRecommendation;
    updateAnalysisScoreDom(live);
  }
  // Re-render the table in place. Skip while a note is being edited so the
  // textarea is not thrown away mid-keystroke.
  if (!document.querySelector('.note-textarea')) renderWatchlistTable();
}


// ===== Navigation =====

function switchView(view) {
  currentView = view;

  document.querySelectorAll('.nav-tab').forEach(tab => {
    tab.classList.toggle('active', tab.dataset.view === view);
  });
  document.querySelectorAll('.mobile-tab').forEach(tab => {
    tab.classList.toggle('active', tab.dataset.view === view);
  });
  document.querySelectorAll('.view').forEach(v => {
    v.classList.toggle('active', v.id === 'view-' + view);
  });

  updateNavSearch();

  if (view === 'watchlist') {
    renderWatchlistTable();
    renderWlTimestamp();
  }
  if (view === 'portfolio') renderPortfolio();
  if (view === 'dividends') renderDividendsView();
}

function updateNavSearch() {
  const area = document.getElementById('nav-search-area');
  if (!area) return;
  const show = currentView === 'analyze' && document.body.classList.contains('has-results');
  area.classList.toggle('visible', show);
}


// ===== App state (Analyze sub-states) =====

function setSearchText(value) {
  const text = value == null ? '' : String(value);
  const homeInput = document.getElementById('search-input');
  const navInput = document.getElementById('nav-search-input');
  if (homeInput) homeInput.value = text;
  if (navInput) navInput.value = text;
}

function enterResultsState() {
  document.body.classList.add('has-results');
  switchView('analyze');
  updateNavSearch();
}

function goHome() {
  document.body.classList.remove('has-results');
  hideSugg();
  hideNavSugg();
  switchView('analyze');
}


// ===== Badge =====

function updateWlBadge() {
  const badge = document.getElementById('wl-badge');
  if (badge) badge.textContent = '';
}

// ===== Sector mapping =====

function mapSector(sector, industry, ticker) {
  const sec = (sector || '').trim().toLowerCase();
  const ind = (industry || '').trim().toLowerCase();

  if ((ticker || '').toUpperCase() === 'RACE') return 'Automobiles & Luxury';

  // Industry first: it separates banks from card networks, and restaurants from staples.
  if (/reit|real estate/.test(ind)) return 'Real Estate';
  if (/credit services/.test(ind)) return 'Payments';
  if (/asset management/.test(ind)) return 'Asset Management';
  if (/banks|savings bank|mortgage finance/.test(ind)) return 'Banks';
  if (/insurance|reinsurance|surety/.test(ind)) return 'Insurance';
  if (/capital markets|financial data|financial conglomerate|shell companies/.test(ind)) return 'Financial Services';
  if (/restaurant/.test(ind)) return 'Restaurants';
  if (/beverage|brewer|winery|distill|confection|packaged food|farm product|food distribution/.test(ind)) return 'Food & Beverages';
  if (/grocery|discount store|department store|apparel retail|internet retail|specialty retail|home improvement|footwear|pharmaceutical retailer/.test(ind)) return 'Retail & Distribution';
  if (/household|personal product|tobacco/.test(ind)) return 'Consumer Staples';
  if (/auto manufacturer|auto part|auto & truck|recreational vehicle|luxury good/.test(ind)) return 'Automobiles & Luxury';
  if (/airport|engineering & construction|infrastructure operation|railroad|marine shipping|integrated freight/.test(ind)) return 'Infrastructure & Highways';
  if (/residential construction|building products|building material/.test(ind)) return 'Construction';
  if (/regulated water|water utilit/.test(ind)) return 'Water';
  if (/drug manufacturer/.test(ind)) return 'Pharmaceuticals';
  if (/biotech|diagnostic|medical device|medical instrument|health information|healthcare plan|medical care|medical distribution/.test(ind)) return 'Biotech & Healthtech';
  if (/telecom/.test(ind)) return 'Telecommunications';
  if (/broadcast|entertainment|publishing|gaming|advertising|internet content/.test(ind)) return 'Media & Entertainment';
  if (/conglomerate/.test(ind)) return 'Holdings & Conglomerates';
  if (/chemical|specialty chemical/.test(ind)) return 'Chemicals';
  if (/gold|silver|copper|steel|aluminum|coking coal|lumber|paper|agricultural input|precious metal|industrial metal/.test(ind)) return 'Basic Materials';
  if (/software|semiconductor|computer hardware|communication equipment|information technology|electronic component|consumer electronic|scientific & technical|solar/.test(ind)) return 'Technology';
  if (/oil & gas|thermal coal|uranium/.test(ind)) return 'Oil & Gas';
  if (/utilit|independent power/.test(ind)) return 'Utilities & Electric';

  if (sec === 'basic materials') return 'Basic Materials';
  if (sec === 'communication services') return 'Media & Entertainment';
  if (sec === 'consumer cyclical') return 'Consumer Cyclical';
  if (sec === 'consumer defensive') return 'Consumer Staples';
  if (sec === 'energy') return 'Oil & Gas';
  if (sec === 'financial services') return 'Financial Services';
  if (sec === 'healthcare') return 'Biotech & Healthtech';
  if (sec === 'industrials') return 'Industrials';
  if (sec === 'real estate') return 'Real Estate';
  if (sec === 'technology') return 'Technology';
  if (sec === 'utilities') return 'Utilities & Electric';
  if (sec) return sector.trim();
  return 'Other';
}

function failsFilterLabel(year) {
  const n = Number(year);
  if (Number.isFinite(n) && n >= 1900) return 'Cut dividend (' + Math.trunc(n) + ')';
  return 'Fails filter';
}


// ===== Watchlist storage =====

function getWatchlist() {
  try {
    const parsed = JSON.parse(localStorage.getItem('wl') || '[]');
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveWatchlist(wl, options) {
  const next = Array.isArray(wl) ? wl : [];
  const raw = localStorage.getItem('wl');
  // A settings change or a failed read must not replace a saved list with nothing.
  if (!next.length) {
    let existing = null;
    try { existing = raw ? JSON.parse(raw) : []; }
    catch { return; }
    if (!Array.isArray(existing)) return;
    if (existing.length && !(options && options.allowEmpty)) return;
  }
  localStorage.setItem('wl', JSON.stringify(next));
}

function isInWatchlist(symbol) {
  return getWatchlist().some(i => i.symbol === symbol);
}

function addToWatchlist(symbol, name, sector, industry, recommendation, divYield, per, dividendTrend, scoreInputs) {
  const wl  = getWatchlist();
  const idx = wl.findIndex(i => i.symbol === symbol);
  const prev = idx === -1 ? {} : wl[idx];
  // Spread the previous row first so notes and any older fields survive.
  // divYield is the forward yield used for the recommendation. The trailing
  // 12-month yield and its comparison are stored beside it and are not scored.
  const entry = {
    ...prev,
    symbol,
    name,
    sector: sector || prev.sector || '',
    industry: industry || prev.industry || '',
    recommendation: recommendation || prev.recommendation || '',
    divYield: divYield ?? prev.divYield ?? null,
    per: per ?? prev.per ?? null,
    dividendTrend: dividendTrend ?? prev.dividendTrend ?? null,
    notes: prev.notes || '',
  };
  if (scoreInputs && scoreInputs.hasScoreInputs) {
    entry.debtToEbitda = scoreInputs.debtToEbitda ?? null;
    entry.priceToBook = scoreInputs.priceToBook ?? null;
    entry.payoutRatio = scoreInputs.payoutRatio ?? null;
    entry.trailingDivYield = scoreInputs.trailingDivYield ?? null;
    entry.yieldComparison = scoreInputs.yieldComparison || null;
    entry.fcfPayout = scoreInputs.fcfPayout ?? null;
    entry.fcfDeficit = scoreInputs.fcfDeficit === true;
    entry.dividendCutRecent = scoreInputs.dividendCutRecent === true;
    entry.dividendCutYear = scoreInputs.dividendCutYear ?? null;
    entry.dividendCutYears = scoreInputs.dividendCutYears || [];
    entry.yearsDividendRaised = scoreInputs.yearsDividendRaised ?? null;
    entry.yearsDividendPaid = scoreInputs.yearsDividendPaid ?? null;
    entry.dividendCagr5y = scoreInputs.dividendCagr5y ?? null;
    entry.fcfPayoutBasis = scoreInputs.fcfPayoutBasis || null;
    entry.epsStatus = scoreInputs.epsStatus || null;
    entry.yieldSamples = Array.isArray(scoreInputs.yieldSamples) ? scoreInputs.yieldSamples : null;
    entry.pePoints = Array.isArray(scoreInputs.pePoints) ? scoreInputs.pePoints : null;
    entry.yieldAverage = scoreInputs.yieldAverage ?? null;
    entry.peAverage = scoreInputs.peAverage ?? null;
    entry.peYearsUsed = scoreInputs.peYearsUsed ?? null;
    entry.asOf = scoreInputs.asOf || null;
    entry.hasScoreInputs = true;
  }
  if (idx === -1) wl.push(entry);
  else wl[idx] = entry;
  saveWatchlist(wl);
  if (currentView === 'watchlist') renderWatchlistTable();
  syncWlBtn();
  updateWlBadge();
}

function removeFromWatchlist(symbol) {
  saveWatchlist(getWatchlist().filter(i => i.symbol !== symbol), { allowEmpty: true });
  saveRecHistory(pruneRecommendationHistory(readRecHistory(), getWatchlist().map(i => i.symbol)));
  if (currentView === 'watchlist') renderWatchlistTable();
  syncWlBtn();
  updateWlBadge();
}

// ===== Recommendation history =====

function readRecHistory() {
  try {
    const parsed = JSON.parse(localStorage.getItem('dlRecHistory') || '{}');
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) return parsed;
  } catch (err) { /* keep the empty store */ }
  return {};
}

function saveRecHistory(history) {
  localStorage.setItem('dlRecHistory', JSON.stringify(history || {}));
}

function getRecHistory() {
  return pruneRecommendationHistory(readRecHistory(), getWatchlist().map(item => item.symbol));
}

function syncRecHistory() {
  saveRecHistory(getRecHistory());
}

function refreshRecHistoryViews() {
  const block = document.getElementById('rec-history-block');
  if (block) {
    const html = recommendationHistorySectionHTML(currentTicker);
    if (html) block.outerHTML = html;
    else block.remove();
  }
  if (!document.querySelector('.note-textarea')) renderWatchlistTable();
}

function clearAllRecHistory() {
  saveRecHistory(clearRecommendationHistory());
  refreshRecHistoryViews();
}

function clearTickerRecHistory(symbol) {
  saveRecHistory(forgetRecommendationHistory(getRecHistory(), symbol));
  refreshRecHistoryViews();
}

function scoreInputsFromAnalysis(data) {
  if (!data || (!data.scoringInputs && !data.metrics)) return null;
  const s = data.scoringInputs || {};
  const m = data.metrics || {};
  const pick = key => (s[key] !== undefined ? s[key] : m[key]);
  return {
    per: pick('per') ?? null,
    divYield: pick('dividendYield') ?? null,
    debtToEbitda: pick('debtToEbitda') ?? null,
    priceToBook: pick('priceToBook') ?? null,
    payoutRatio: pick('payoutRatio') ?? null,
    fcfPayout: pick('fcfPayout') ?? null,
    fcfDeficit: pick('fcfDeficit') === true,
    dividendCutRecent: pick('dividendCutRecent') === true,
    dividendCutYear: pick('dividendCutYear') ?? null,
    dividendCutYears: s.dividendCutYears || [],
    yearsDividendRaised: pick('yearsDividendRaised') ?? null,
    yearsDividendPaid: m.yearsDividendPaid ?? null,
    dividendCagr5y: m.dividendCagr5y ?? null,
    fcfPayoutBasis: m.fcfPayoutBasis || null,
    epsStatus: pick('epsStatus') || null,
    yieldSamples: Array.isArray(s.yieldSamples) ? s.yieldSamples : null,
    pePoints: Array.isArray(s.pePoints) ? s.pePoints : null,
    yieldAverage: pick('yieldAverage') ?? null,
    peAverage: pick('peAverage') ?? null,
    peYearsUsed: pick('peYearsUsed') ?? null,
    asOf: s.asOf || null,
    trailingDivYield: m.trailingDividendYield ?? null,
    yieldComparison: m.yieldComparison || null,
    hasScoreInputs: true,
  };
}

function liveScores(data) {
  const inputs = scoreInputsFromAnalysis(data) || {};
  const settings = getScoreSettings();
  return scoreMetrics(Object.assign({
    sector: (data.scoringInputs && data.scoringInputs.sector !== undefined)
      ? data.scoringInputs.sector
      : (data.sector || ''),
    industry: (data.scoringInputs && data.scoringInputs.industry !== undefined)
      ? data.scoringInputs.industry
      : (data.industry || ''),
    per: inputs.per,
    dividendYield: inputs.divYield,
    debtToEbitda: inputs.debtToEbitda,
    priceToBook: inputs.priceToBook,
    payoutRatio: inputs.payoutRatio,
    fcfPayout: inputs.fcfPayout,
    fcfDeficit: inputs.fcfDeficit,
    dividendCutRecent: inputs.dividendCutRecent,
    dividendCutYear: inputs.dividendCutYear,
    dividendCutYears: inputs.dividendCutYears,
    yearsDividendRaised: inputs.yearsDividendRaised,
    epsStatus: inputs.epsStatus,
    yieldSamples: inputs.yieldSamples,
    pePoints: inputs.pePoints,
    yieldAverage: inputs.yieldAverage,
    peAverage: inputs.peAverage,
    peYearsUsed: inputs.peYearsUsed,
    asOf: inputs.asOf,
  }, settings));
}

function itemRecommendation(item) {
  return recommendationForItem(item, getScoreSettings());
}

function toggleWatchlist() {
  if (!currentTicker) return;
  if (isInWatchlist(currentTicker)) {
    removeFromWatchlist(currentTicker);
    return;
  }
  const inputs = scoreInputsFromAnalysis(currentAnalysis);
  addToWatchlist(
    currentTicker, currentName || currentTicker,
    currentSector, currentIndustry, currentRec,
    inputs ? inputs.divYield : currentDivYield,
    inputs ? inputs.per : currentPer,
    currentDividendTrend,
    inputs,
  );
}

function syncWlBtn() {
  const btn = document.getElementById('wl-btn');
  if (!btn || !currentTicker) return;
  const inList = isInWatchlist(currentTicker);
  btn.className   = 'wl-star-btn' + (inList ? ' in-list' : '');
  btn.textContent = inList ? '★ In Watchlist' : '☆ Watchlist';
  btn.title       = inList ? 'Remove from watchlist' : 'Add to watchlist';
}

// Legacy shim called by refresh flow
function renderWatchlist() {
  if (currentView === 'watchlist') renderWatchlistTable();
  updateWlBadge();
}


// ===== Watchlist Table =====

let wlSort = { col: null, dir: 1 };
let wlRecFilter = '';

function populateWlSectorFilter() {
  const select = document.getElementById('wl-filter-sector');
  if (!select || select.options.length > 1) return;
  for (const s of SECTOR_ORDER) {
    const opt = document.createElement('option');
    opt.value = s;
    opt.textContent = s;
    select.appendChild(opt);
  }
}

function renderWatchlistTable() {
  const container = document.getElementById('watchlist-table-container');
  if (!container) return;

  const wl = getWatchlist();

  if (!wl.length) {
    container.innerHTML = '<p class="empty-state-view">Search for a company and add it to your watchlist to track it here.</p>';
    return;
  }

  const textFilter   = (document.getElementById('wl-filter-text')?.value || '').toLowerCase();
  const sectorFilter = document.getElementById('wl-filter-sector')?.value || '';
  const recFilter    = wlRecFilter;

  const matched = wl.filter(item => {
    if (textFilter && !item.symbol.toLowerCase().includes(textFilter) && !(item.name || '').toLowerCase().includes(textFilter)) return false;
    if (sectorFilter && mapSector(item.sector, item.industry || '', item.symbol) !== sectorFilter) return false;
    return true;
  });

  let filtered = matched.filter(item => {
    if (recFilter && itemRecommendation(item) !== recFilter) return false;
    return true;
  });

  if (wlSort.col) {
    filtered.sort((a, b) => {
      let av, bv;
      if (wlSort.col === 'ticker')  { av = a.symbol;         bv = b.symbol;         }
      if (wlSort.col === 'rec')    { av = RECOMMENDATION_ORDER[itemRecommendation(a)] ?? 99; bv = RECOMMENDATION_ORDER[itemRecommendation(b)] ?? 99; }
      if (wlSort.col === 'sector') { av = mapSector(a.sector, a.industry || '', a.symbol); bv = mapSector(b.sector, b.industry || '', b.symbol); }
      if (wlSort.col === 'yield')  { av = a.divYield ?? -1; bv = b.divYield ?? -1; }
      if (wlSort.col === 'per')    { av = a.per ?? 99999;   bv = b.per ?? 99999;   }
      if (av < bv) return -wlSort.dir;
      if (av > bv) return  wlSort.dir;
      return 0;
    });
  }

  const countsHTML = matched.length ? recommendationCountsHTML(matched) : '';

  if (!filtered.length) {
    container.innerHTML = countsHTML + '<p class="empty-state-view">No results for this filter.</p>';
    return;
  }

  const si = col => {
    if (wlSort.col !== col) return '<span class="sort-indicator">↕</span>';
    return `<span class="sort-indicator active">${wlSort.dir === 1 ? '↑' : '↓'}</span>`;
  };

  const rows = filtered.map(item => {
    try {
    const recKey = itemRecommendation(item);
    const rb     = REC_BADGE_CFG[recKey];
    const sector = mapSector(item.sector, item.industry || '', item.symbol);
    const scored = item.hasScoreInputs === true ? scoreMetrics(Object.assign(inputsFromItem(item), getScoreSettings())) : null;
    const reason = scored && scored.reason ? scored.reason : '';
    const cutYear = (scored && scored.dividendCutYear) || item.dividendCutYear || null;
    const pillLabel = recKey === 'fails_filter' ? failsFilterLabel(cutYear) : (rb ? rb.label : '');
    const failTip = recKey === 'fails_filter' ? (reason || 'Cut its dividend') : '';
    const rowCls = recKey === 'fails_filter' ? ' table-row-clickable row-fails-filter' : ' table-row-clickable';
    return (
      `<tr class="${rowCls.trim()}"${failTip ? ` title="${esc(failTip)}"` : ''} onclick="analyzeStock('${esc(item.symbol)}')">` +
      `<td><span class="wl-ticker">${esc(item.symbol)}</span>${watchlistPriceHTML(item)}</td>` +
      `<td class="rec-cell">${rb ? `<span class="rec-pill ${rb.cls}"${failTip ? ` data-tooltip="${esc(failTip)}" aria-label="${esc(pillLabel + '. ' + failTip)}"` : ''}>${esc(pillLabel)}</span>` : '—'}` +
      `${recommendationChangeHTML(item.symbol)}</td>` +
      `<td class="cmp-cell">${metricWithDotHTML(item.divYield == null ? '—' : formatYieldPct(item.divYield), 'yield', scored)}</td>` +
      `<td class="cmp-cell">${metricWithDotHTML(item.per == null ? '—' : Number(item.per).toFixed(1) + 'x', 'pe', scored)}</td>` +
      `<td class="td-company">${esc(item.name || '')}</td>` +
      `<td class="td-sector">${esc(sector)}</td>` +
      `<td data-note-sym="${esc(item.symbol)}">${notePreviewHTML(item.notes || '', item.symbol)}</td>` +
      `<td class="details-cell"><button type="button" class="wl-detail-toggle" aria-expanded="false" onclick="event.stopPropagation();toggleWatchDetails(this)">See details</button></td>` +
      `<td><div class="table-actions">` +
      `<button class="table-btn-buy" title="Record a purchase in your portfolio" onclick="event.stopPropagation();openPurchaseFromList('${esc(item.symbol)}')">Buy</button>` +
      `<button class="table-btn-remove" title="Remove" onclick="event.stopPropagation();removeFromWatchlist('${esc(item.symbol)}')">×</button>` +
      `</div></td>` +
      `</tr>` +
      `<tr class="wl-detail-row hidden"><td colspan="9">${watchlistDetailsHTML(item, scored)}</td></tr>`
    );
    } catch (err) {
      const symbol = item && item.symbol ? String(item.symbol) : '';
      return `<tr><td>${esc(symbol)}</td><td colspan="8">Could not read this row. The saved entry is unchanged.</td></tr>`;
    }
  }).join('');

  container.innerHTML =
    countsHTML +
    `<div class="table-wrap"><table class="data-table">` +
    `<thead><tr>` +
    `<th class="sortable" onclick="setWlSort('ticker')">Ticker ${si('ticker')}</th>` +
    `<th class="sortable" onclick="setWlSort('rec')" style="min-width:140px">Recommendation ${si('rec')}</th>` +
    `<th class="sortable" onclick="setWlSort('yield')">Yield ${yieldTipIcon(METHOD_TOOLTIP)} ${si('yield')}</th>` +
    `<th class="sortable" onclick="setWlSort('per')">P/E ${si('per')}</th>` +
    `<th>Company</th>` +
    `<th class="sortable" onclick="setWlSort('sector')">Sector ${si('sector')}</th>` +
    `<th style="min-width:140px">Notes</th>` +
    `<th>Details</th>` +
    `<th>Actions</th>` +
    `</tr></thead>` +
    `<tbody>${rows}</tbody>` +
    `</table></div>`;

  container.querySelectorAll('td[data-note-sym]').forEach(td => {
    td.addEventListener('click', e => e.stopPropagation());
  });
  attachTooltipListeners();
  scheduleFx(filtered.map(item => item && item.currency));
}

const SUMMARY_LABELS = {
  strong_buy: 'Strong Buy',
  buy: 'Buy',
  neutral: 'Neutral',
  avoid_overvalued: 'Overvalued',
  fails_filter: 'Fails filter',
  avoid_no_dividends: 'No divs',
  insufficient_data: 'No data',
};

function setWatchlistRecFilter(key) {
  const next = key || '';
  wlRecFilter = wlRecFilter === next ? '' : next;
  renderWatchlistTable();
}

function recommendationCountsHTML(items) {
  const counts = {};
  for (const key of Object.keys(RECOMMENDATION_ORDER)) counts[key] = 0;
  for (const item of items) {
    const rec = itemRecommendation(item);
    if (rec in counts) counts[rec] += 1;
  }
  const active = wlRecFilter;
  const total = items.length;
  const noun = total === 1 ? 'company' : 'companies';
  const parts = [`<button type="button" class="wl-summary-total${active ? '' : ' active'}" onclick="setWatchlistRecFilter('')">${total} ${noun}</button>`];
  for (const key of Object.keys(RECOMMENDATION_ORDER)) {
    if (!counts[key]) continue;
    const label = SUMMARY_LABELS[key] || REC_BADGE_CFG[key]?.label || key;
    parts.push(
      `<button type="button" class="wl-summary-item${active === key ? ' active' : ''}" aria-pressed="${active === key ? 'true' : 'false'}" onclick="setWatchlistRecFilter('${esc(key)}')">${esc(label)} ${counts[key]}</button>`
    );
  }
  return `<div class="wl-summary" aria-label="Recommendation summary">${parts.join('<span class="wl-summary-dot" aria-hidden="true">·</span>')}</div>`;
}

function setWlSort(col) {
  if (wlSort.col === col) wlSort.dir *= -1;
  else { wlSort.col = col; wlSort.dir = 1; }
  renderWatchlistTable();
}

function metricTooltip(key) {
  const metric = METRICS.find(item => item.key === key);
  return metric ? metric.tooltip : '';
}

function forwardYieldTooltip(item) {
  const parts = [
    YIELD_FORWARD_TOOLTIP,
    'Trailing 12-month yield: ' + formatYieldPct(item && item.trailingDivYield) + '. ' + YIELD_TRAILING_TOOLTIP,
  ];
  const gap = yieldGapNote(item && item.yieldComparison);
  if (gap) parts.push(gap.label + '. ' + gap.tooltip);
  return parts.join(' ');
}

function ratioUnusedTooltip(key) {
  return key === 'priceToBook' ? BOOK_UNUSED_TOOLTIP : DEBT_UNUSED_TOOLTIP;
}

function ratioCellHTML(item, key, fmt) {
  const raw = item ? item[key] : null;
  const number = raw == null ? null : Number(raw);
  const text = number != null && Number.isFinite(number) ? fmt(number) : '—';
  const excluded = ratiosExcludedFromScore(item && item.sector, item && item.industry).includes(key);
  if (!excluded) return `<td>${text}</td>`;
  return (
    `<td class="ratio-unused">` +
    `<span class="ratio-unused-value" data-tooltip="${esc(ratioUnusedTooltip(key))}" onclick="event.stopPropagation()">${text}</span>` +
    `</td>`
  );
}

function historyMetricsText(metrics) {
  if (!metrics) return '';
  const parts = [];
  if (metrics.forwardYield != null) parts.push('Yield ' + Number(metrics.forwardYield).toFixed(2) + '%');
  if (metrics.per != null) parts.push('P/E ' + Number(metrics.per).toFixed(1) + 'x');
  if (metrics.minYield != null) {
    const minYield = Number(metrics.minYield);
    parts.push('min yield ' + (Number.isInteger(minYield) ? minYield.toFixed(1) : String(minYield)) + '%');
  }
  if (metrics.maxPer != null) {
    const maxPer = Number(metrics.maxPer);
    parts.push('max P/E ' + (Number.isInteger(maxPer) ? String(maxPer) : String(maxPer)) + 'x');
  }
  if (metrics.dividendCut === true) parts.push('dividend cut');
  return parts.join(' · ');
}

function historyArrow(from, to) {
  const before = RECOMMENDATION_ORDER[from];
  const after = RECOMMENDATION_ORDER[to];
  if (before == null || after == null || before === after) return '→';
  return after < before ? '↗' : '↘';
}

function recommendationChangeHTML(symbol) {
  const latest = latestRecommendationChange(getRecHistory(), symbol);
  if (!latest) return '';
  let line = '';
  try { line = labelChangeLine(latest, localISODate()); }
  catch (err) { line = ''; }
  if (!line) return '';
  return `<p class="rec-change-line">${esc(line)}</p>`;
}

function stampScoreStates(item, settings) {
  if (!item || item.hasScoreInputs !== true || typeof scoreMetrics !== 'function') return;
  try {
    const scored = scoreMetrics(Object.assign(inputsFromItem(item), normalizeScoreSettings(settings || {})));
    item.yieldState = scored.yieldState;
    item.peState = scored.peState;
    item.yieldShort = scored.yieldShort === true;
    item.peShort = scored.peShort === true;
    item.averageYears = scored.averageYears;
  } catch (err) { /* the row still refreshes without a change reason */ }
}

function toggleWatchDetails(button) {
  const row = button && button.closest ? button.closest('tr') : null;
  const detail = row && row.nextElementSibling;
  if (!detail || !detail.classList.contains('wl-detail-row')) return;
  const open = detail.classList.toggle('hidden') === false;
  button.setAttribute('aria-expanded', open ? 'true' : 'false');
  button.textContent = open ? 'Hide details' : 'See details';
}

function toggleRecHistory(button) {
  if (!button) return;
  const pop = button.parentElement && button.parentElement.querySelector('.rec-history-pop');
  if (!pop) return;
  const open = pop.classList.toggle('hidden') === false;
  button.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function recommendationHistorySectionHTML(symbol) {
  const entries = chronologicalRecommendationHistory(getRecHistory(), symbol).slice().reverse();
  if (!entries.length) return '';
  const today = localISODate();
  const rows = entries.map(entry => recommendationHistoryRowHTML(entry, today)).join('');
  return (
    `<section class="rec-history-block" id="rec-history-block" aria-label="Recommendation history">` +
    `<div class="rec-history-head">` +
    `<div class="sustain-heading">Recommendation history</div>` +
    `<button type="button" class="reset-defaults-btn" onclick="clearTickerRecHistory('${esc(symbol)}')">Clear</button>` +
    `</div>` +
    `<ul class="rec-history-list">${rows}</ul>` +
    `</section>`
  );
}


// ===== Watchlist Notes =====

function notePreviewHTML(note, symbol) {
  if (!note) {
    return `<button class="note-btn-add" onclick="event.stopPropagation();openNoteEditor('${esc(symbol)}')">+</button>`;
  }
  const preview = note.length > 40 ? note.slice(0, 40) + '…' : note;
  return `<span class="note-preview" onclick="event.stopPropagation();openNoteEditor('${esc(symbol)}')">${esc(preview)}</span>` +
    `<span class="note-edit-icon" onclick="event.stopPropagation();openNoteEditor('${esc(symbol)}')">&#9999;</span>`;
}

function openNoteEditor(symbol) {
  const td = document.querySelector(`td[data-note-sym="${CSS.escape(symbol)}"]`);
  if (!td) return;
  const wl = getWatchlist();
  const item = wl.find(i => i.symbol === symbol);
  const currentNote = item?.notes || '';
  td.innerHTML =
    `<div class="note-editor-wrap">` +
    `<textarea class="note-textarea" id="note-ta-${esc(symbol)}" ` +
    `onclick="event.stopPropagation()" ` +
    `onkeydown="handleNoteKey(event,'${esc(symbol)}')">${esc(currentNote)}</textarea>` +
    `<div class="note-editor-actions">` +
    `<button class="note-cancel-btn" onclick="event.stopPropagation();cancelNoteEdit('${esc(symbol)}')">Cancel</button>` +
    `<button class="note-save-btn" onclick="event.stopPropagation();saveNote('${esc(symbol)}')">Save</button>` +
    `</div></div>`;
  const ta = document.getElementById(`note-ta-${symbol}`);
  if (ta) ta.focus();
}

function handleNoteKey(e, symbol) {
  if (e.key === 'Escape') { e.preventDefault(); cancelNoteEdit(symbol); }
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); saveNote(symbol); }
}

function saveNote(symbol) {
  const ta = document.getElementById(`note-ta-${symbol}`);
  if (!ta) return;
  const note = ta.value.trim();
  const wl = getWatchlist();
  const idx = wl.findIndex(i => i.symbol === symbol);
  if (idx !== -1) { wl[idx].notes = note; saveWatchlist(wl); }
  restoreNoteCell(symbol, note);
}

function cancelNoteEdit(symbol) {
  const wl = getWatchlist();
  const item = wl.find(i => i.symbol === symbol);
  restoreNoteCell(symbol, item?.notes || '');
}

function restoreNoteCell(symbol, note) {
  const td = document.querySelector(`td[data-note-sym="${CSS.escape(symbol)}"]`);
  if (!td) return;
  td.innerHTML = notePreviewHTML(note, symbol);
}

function editNoteFromAnalyze(symbol) {
  switchView('watchlist');
  requestAnimationFrame(() => {
    const td = document.querySelector(`td[data-note-sym="${CSS.escape(symbol)}"]`);
    if (td) td.scrollIntoView({ behavior: 'smooth', block: 'center' });
    openNoteEditor(symbol);
  });
}


// ===== Watchlist Refresh =====

function getWlTimestamp() {
  return localStorage.getItem('wl_updated') || null;
}

function saveWlTimestamp(ts) {
  localStorage.setItem('wl_updated', ts);
}

function renderWlTimestamp() {
  const el = document.getElementById('wl-timestamp-header');
  if (!el) return;
  const ts = getWlTimestamp();
  el.textContent = ts ? 'Last updated: ' + ts : '';
}

async function asyncPool(limit, items, fn) {
  const results  = [];
  const executing = [];
  for (const item of items) {
    const p = Promise.resolve().then(() => fn(item));
    results.push(p);
    if (limit <= items.length) {
      const e = p.then(() => executing.splice(executing.indexOf(e), 1));
      executing.push(e);
      if (executing.length >= limit) await Promise.race(executing);
    }
  }
  return Promise.all(results);
}

function renderRefreshStatus(failed) {
  const el = document.getElementById('wl-refresh-status');
  if (!el) return;
  if (!failed || !failed.length) {
    el.textContent = '';
    return;
  }
  const noun = failed.length === 1 ? 'ticker' : 'tickers';
  el.textContent = `${failed.length} ${noun} failed to refresh (${failed.join(', ')}) — previous data kept.`;
}

function applyWatchlistRefresh(symbol, data) {
  const watchlist = getWatchlist();
  const wanted = String(symbol || '').toUpperCase();
  const index = watchlist.findIndex(w =>
    w.symbol === symbol || String(w.symbol).toUpperCase() === wanted
  );
  if (index === -1) return false;
  const inputs = scoreInputsFromAnalysis(data);
  if (!inputs) return false;
  const live = liveScores(data);
  const item = watchlist[index];
  const previousItem = { ...item };
  Object.assign(item, {
    name: data.companyName || item.name,
    sector: data.sector || item.sector || '',
    industry: data.industry || item.industry || '',
    price: data.currentPrice != null ? data.currentPrice : (item.price ?? null),
    currency: data.currency || item.currency || '',
    recommendation: live.overallRecommendation,
    divYield: inputs.divYield,
    trailingDivYield: inputs.trailingDivYield,
    yieldComparison: inputs.yieldComparison,
    per: inputs.per,
    dividendTrend: data.dividendTrend,
    debtToEbitda: inputs.debtToEbitda,
    priceToBook: inputs.priceToBook,
    payoutRatio: inputs.payoutRatio,
    fcfPayout: inputs.fcfPayout,
    fcfDeficit: inputs.fcfDeficit,
    dividendCutRecent: inputs.dividendCutRecent,
    dividendCutYear: inputs.dividendCutYear,
    dividendCutYears: inputs.dividendCutYears,
    yearsDividendRaised: inputs.yearsDividendRaised,
    yearsDividendPaid: inputs.yearsDividendPaid,
    dividendCagr5y: inputs.dividendCagr5y,
    fcfPayoutBasis: inputs.fcfPayoutBasis,
    epsStatus: inputs.epsStatus,
    yieldSamples: inputs.yieldSamples,
    pePoints: inputs.pePoints,
    yieldAverage: inputs.yieldAverage,
    peAverage: inputs.peAverage,
    peYearsUsed: inputs.peYearsUsed,
    asOf: inputs.asOf,
    hasScoreInputs: true,
  });
  const settings = getScoreSettings();
  item.scoreSettings = {
    yieldFloor: settings.yieldFloor,
    growerFloor: settings.growerFloor,
    bandPercent: settings.bandPercent,
    averageYears: settings.averageYears,
    cutLookbackYears: settings.cutLookbackYears,
  };
  stampScoreStates(item, settings);
  const recorded = recordRefreshedRecommendation(getRecHistory(), {
    source: 'refresh',
    previousItem,
    nextItem: item,
    settings: settings,
    minYield: settings.yieldFloor,
    date: localISODate(),
  });
  if (recorded.recorded) saveRecHistory(recorded.history);
  saveWatchlist(watchlist);
  // One row at a time, on the main thread, so two results cannot overwrite
  // each other. Leave an open note alone.
  if (currentView === 'watchlist' && !document.querySelector('.note-textarea')) {
    renderWatchlistTable();
  }
  return true;
}

async function readNdjson(body, onRow) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split('\n');
    buf = lines.pop();
    for (const line of lines) {
      if (line.trim()) onRow(JSON.parse(line));
    }
  }
  buf += decoder.decode();
  if (buf.trim()) onRow(JSON.parse(buf));
}

async function requestWatchlistRows(symbols, onItem) {
  const res = await fetch('/api/watchlist', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(Object.assign({ symbols: symbols }, scoreSettingsPayload())),
  });
  if (!res.ok || !res.body) throw new Error('bad response');
  await readNdjson(res.body, onItem);
}

async function refreshWatchlistPass(symbols, onProgress) {
  const pending = new Set(symbols);
  const failed = [];
  const finishOne = (symbol, ok) => {
    let key = symbol;
    if (!pending.has(key)) {
      const wanted = String(symbol || '').toUpperCase();
      key = [...pending].find(item => String(item).toUpperCase() === wanted);
    }
    if (!key || !pending.has(key)) return false;
    pending.delete(key);
    if (!ok) failed.push(key);
    if (onProgress) onProgress(symbols.length - pending.size, symbols.length);
    return true;
  };

  try {
    await requestWatchlistRows(symbols, (item) => {
      const symbol = item && item.symbol;
      const applied = !!(item && item.ok && applyWatchlistRefresh(symbol, item.data));
      finishOne(symbol, applied);
    });
  } catch (_) {
    // rows already written stay; the rest keep their previous values
  }

  for (const symbol of [...pending]) finishOne(symbol, false);
  return failed;
}

async function refreshWatchlist() {
  const btn = document.getElementById('wl-refresh-btn');
  if (btn) btn.disabled = true;
  renderRefreshStatus([]);

  const wl = getWatchlist();
  if (!wl.length) {
    if (btn) { btn.disabled = false; btn.textContent = '↻ Refresh'; }
    return;
  }

  const total = wl.length;
  const showProgress = (label, done, count) => {
    if (btn) btn.textContent = `↻ ${label} (${done}/${count})`;
  };
  showProgress('Refreshing...', 0, total);

  let failed = await refreshWatchlistPass(wl.map(item => item.symbol), (done, count) => {
    showProgress('Refreshing...', done, count);
  });
  if (failed.length) {
    showProgress('Retrying...', 0, failed.length);
    await new Promise(resolve => setTimeout(resolve, 2000));
    failed = await refreshWatchlistPass(failed, (done, count) => {
      showProgress('Retrying...', done, count);
    });
  }

  if (failed.length < total) {
    const d = new Date();
    const now = d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
      + ', ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    saveWlTimestamp(now);
    renderWlTimestamp();
  }
  const failedSet = new Set(failed);
  const failedOrdered = wl.filter(item => failedSet.has(item.symbol)).map(item => item.symbol);
  renderRefreshStatus(failedOrdered);
  if (btn) { btn.disabled = false; btn.textContent = '↻ Refresh'; }
}


// ===== Search =====

function debounce(fn, ms) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

let homeSearchToken = 0;
let navSearchToken = 0;

async function searchStocks(q, token) {
  if (token !== homeSearchToken) return;
  const input = document.getElementById('search-input');
  if (!input || input.value.trim() !== String(q).trim()) return;
  if (!q.trim()) { hideSugg(); return; }
  try {
    const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
    renderSugg(await res.json());
  } catch { hideSugg(); }
}

function renderSugg(results) {
  const el = document.getElementById('suggestions');
  if (!results.length) { hideSugg(); return; }
  el.innerHTML = results.map(r =>
    `<div class="suggestion-item" onclick="selectSugg('${esc(r.symbol)}')">` +
    `<span class="sug-ticker">${esc(r.symbol)}</span>` +
    `<span class="sug-name">${esc(r.name || '')}</span>` +
    `<span class="sug-exchange">${esc(r.exchangeLabel || r.exchange || '')}</span>` +
    `</div>`
  ).join('');
  el.classList.remove('hidden');
}

function hideSugg() {
  document.getElementById('suggestions').classList.add('hidden');
}

function selectSugg(symbol) {
  document.getElementById('search-input').value = symbol;
  hideSugg();
  analyzeStock(symbol);
}

// Nav search
async function searchNavStocks(q, token) {
  if (token !== navSearchToken) return;
  const input = document.getElementById('nav-search-input');
  if (!input || input.value.trim() !== String(q).trim()) return;
  if (!q.trim()) { hideNavSugg(); return; }
  try {
    const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
    renderNavSugg(await res.json());
  } catch { hideNavSugg(); }
}

function renderNavSugg(results) {
  const el = document.getElementById('nav-suggestions');
  if (!results.length) { hideNavSugg(); return; }
  el.innerHTML = results.map(r =>
    `<div class="suggestion-item" onclick="selectNavSugg('${esc(r.symbol)}')">` +
    `<span class="sug-ticker">${esc(r.symbol)}</span>` +
    `<span class="sug-name">${esc(r.name || '')}</span>` +
    `<span class="sug-exchange">${esc(r.exchangeLabel || r.exchange || '')}</span>` +
    `</div>`
  ).join('');
  el.classList.remove('hidden');
}

function hideNavSugg() {
  document.getElementById('nav-suggestions').classList.add('hidden');
}

function selectNavSugg(symbol) {
  document.getElementById('nav-search-input').value = symbol;
  hideNavSugg();
  analyzeStock(symbol);
}

// Modal search
let modalSelectedStock = null;

async function searchModalStocks(q) {
  if (!q.trim()) { hideModalSugg(); return; }
  try {
    const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
    renderModalSugg(await res.json());
  } catch { hideModalSugg(); }
}

function renderModalSugg(results) {
  const el = document.getElementById('modal-suggestions');
  if (!results.length) { hideModalSugg(); return; }
  el.innerHTML = results.map(r =>
    `<div class="suggestion-item" onclick="selectModalSugg('${esc(r.symbol)}','${esc(r.name || '')}','${esc(r.sector || '')}','${esc(r.industry || '')}')">` +
    `<span class="sug-ticker">${esc(r.symbol)}</span>` +
    `<span class="sug-name">${esc(r.name || '')}</span>` +
    `<span class="sug-exchange">${esc(r.exchangeLabel || r.exchange || '')}</span>` +
    `</div>`
  ).join('');
  el.classList.remove('hidden');
}

function hideModalSugg() {
  const el = document.getElementById('modal-suggestions');
  if (el) el.classList.add('hidden');
}

function selectModalSugg(symbol, name, sector, industry) {
  modalSelectedStock = { symbol, companyName: name, sector, industry };
  document.getElementById('modal-search-input').value = `${symbol} — ${name}`;
  hideModalSugg();
}


// ===== Analysis =====

async function analyzeStock(ticker) {
  const symbol = String(ticker || '').trim();
  if (!symbol) return;
  const requested = symbol.toUpperCase();
  currentTicker = requested;
  currentAnalysis = null;
  // Both boxes show the ticker being opened. Copying the home field here
  // used to put the previous search back into the top box.
  setSearchText(requested);
  homeSearchToken++;
  navSearchToken++;
  hideSugg();
  hideNavSugg();
  enterResultsState();
  showLoading();
  try {
    const params = new URLSearchParams(scoreSettingsPayload());
    const res = await fetch(`/api/analyze/${encodeURIComponent(symbol)}?${params}`);
    if (currentTicker !== requested) return;
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showError(err.detail || `Could not load data for "${symbol}".`);
      return;
    }
    const data = await res.json();
    if (currentTicker !== requested) return;
    if (data.ticker) setSearchText(data.ticker);
    currentAnalysis      = data;
    currentName          = data.companyName;
    currentSector        = data.sector;
    currentIndustry      = data.industry;
    currentDivYield      = data.metrics.dividendYield;
    currentTrailingDivYield = data.metrics.trailingDividendYield ?? null;
    currentYieldComparison = data.metrics.yieldComparison || null;
    currentPer           = data.metrics.per;
    currentDividendTrend = data.dividendTrend;
    renderResults(data);
  } catch {
    if (currentTicker !== requested) return;
    showError('Network error — please check your connection and try again.');
  }
}

function showLoading() {
  document.getElementById('results-content').innerHTML =
    `<div class="loading"><div class="spinner"></div><div>Fetching data…</div></div>`;
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function showError(msg) {
  document.getElementById('results-content').innerHTML =
    `<div class="error-box">⚠ ${esc(msg)}</div>`;
}


// ===== Render Results =====

function buildRecSummary(scores) {
  return (scores && scores.reason) || '';
}

function historyDotLabel(kind, scored) {
  if (!scored) return '';
  const short = kind === 'pe' ? scored.peShort === true : scored.yieldShort === true;
  const state = kind === 'pe' ? scored.peState : scored.yieldState;
  const years = scored.averageYears || 10;
  const median = kind === 'pe' ? scored.peAverage : scored.yieldAverage;
  const name = kind === 'pe' ? 'P/E' : 'Yield';
  if (kind === 'pe' && scored.epsStatus === 'negative') return name + ', worse. Earnings are negative';
  if (kind === 'pe' && scored.epsStatus === 'missing') return name + ', worse. P/E is unavailable';
  if (short || median == null) return name + ', not enough history';
  const shown = kind === 'pe'
    ? Number(median).toFixed(1)
    : Number(median).toFixed(2) + '%';
  const word = state === 'better' || state === 'worse' ? state : 'near';
  return name + ', ' + word + '. ' + years + 'y median ' + shown;
}

function metricWithDotHTML(valueText, kind, scored) {
  const adjusted = kind === 'pe' && scored && scored.epsStatus === 'adjusted';
  const note = 'P/E ajustado: dato de Yahoo inconsistente';
  const text = adjusted
    ? `<span class="pe-adjusted" data-tooltip="${esc(note)}" aria-label="${esc(note)}">${esc(valueText)}</span>`
    : esc(valueText);
  if (!scored) return text;
  const short = kind === 'pe' ? scored.peShort === true : scored.yieldShort === true;
  const state = kind === 'pe' ? scored.peState : scored.yieldState;
  const cls = short ? 'short' : (state === 'better' || state === 'worse' ? state : 'near');
  const label = historyDotLabel(kind, scored);
  return text + `<span class="hist-dot hist-dot-${cls}" role="img" aria-label="${esc(label)}" data-tooltip="${esc(label)}"></span>`;
}

function comparisonCellHTML(scored, which) {
  if (!scored) return '—';
  const line = which === 'pe' ? scored.peLine : scored.yieldLine;
  if (!line) return '—';
  return esc(line);
}

function detailValue(value) {
  return value == null || value === '' ? '—' : String(value);
}

function medianCompareText(current, median, kind) {
  if (kind === 'pe') {
    const now = current == null || !Number.isFinite(Number(current)) ? '—' : Number(current).toFixed(1) + 'x';
    if (median == null) return now + ' · not enough history';
    return now + ' · ' + Number(median).toFixed(1);
  }
  const now = current == null || !Number.isFinite(Number(current)) ? '—' : formatYieldPct(current);
  if (median == null) return now + ' · not enough history';
  return now + ' · ' + Number(median).toFixed(2) + '%';
}

function watchlistDetailsHTML(item, scored) {
  const row = item || {};
  const live = scored || null;
  const years = live && live.averageYears ? live.averageYears : 10;
  const pairs = [
    ['P/E vs ' + years + 'y median', medianCompareText(row.per, live && live.peAverage, 'pe')],
    ['Yield vs ' + years + 'y median', medianCompareText(row.divYield, live && live.yieldAverage, 'yield')],
    ['Reason', live && live.reason ? live.reason : '—'],
    ['Payout', row.payoutRatio != null ? Number(row.payoutRatio).toFixed(1) + '%' : '—'],
    ['Cash payout', row.fcfDeficit ? 'negative' : (row.fcfPayout != null ? Number(row.fcfPayout).toFixed(1) + '%' : '—')],
    ['Debt/EBITDA', row.debtToEbitda != null ? Number(row.debtToEbitda).toFixed(2) + 'x' : '—'],
    ['P/B', row.priceToBook != null ? Number(row.priceToBook).toFixed(2) + 'x' : '—'],
    ['Years raised', row.yearsDividendRaised != null ? String(row.yearsDividendRaised) : '—'],
    ['5y CAGR', row.dividendCagr5y != null ? Number(row.dividendCagr5y).toFixed(2) + '%' : '—'],
    ['Trailing 12M yield', row.trailingDivYield != null ? formatYieldPct(row.trailingDivYield) : '—'],
  ];
  return (
    `<div class="wl-detail-panel"><dl class="wl-detail-grid">` +
    pairs.map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(detailValue(value))}</dd></div>`).join('') +
    `</dl></div>`
  );
}

function analysisSectorIndustry(data) {
  const src = data || currentAnalysis || {};
  const stored = src.scoringInputs || {};
  return {
    sector: stored.sector !== undefined ? stored.sector : (src.sector || ''),
    industry: stored.industry !== undefined ? stored.industry : (src.industry || ''),
  };
}

function formatYieldPct(value) {
  if (value == null || Number.isNaN(Number(value))) return '—';
  return Number(value).toFixed(2) + '%';
}

const FCF_PAYOUT_TOOLTIP = 'Free-cash-flow payout is the dividends paid divided by free cash flow, from the latest annual cash-flow statement. Above 100% means the dividend is larger than the cash the business generated. Exactly 100% is still covered. This figure is context only and does not change the recommendation.';
const FFO_PAYOUT_TOOLTIP = 'REITs are shown with funds from operations, estimated as net income plus depreciation and amortization, instead of free cash flow. This figure is context only and does not change the recommendation.';
const FCF_SKIPPED_TOOLTIP = 'Free-cash-flow payout is not a meaningful dividend check for banks and insurers, so it is not calculated. It does not change the recommendation. A dividend cut still fails the filter.';
const YEARS_PAID_TOOLTIP = 'Consecutive years the company paid a dividend, counting back from the last complete year. The current year is left out because it is not finished. A year with no payment breaks the streak, unless the ex-date only slipped across New Year and the gap is still one normal interval. A special dividend still counts as paid.';
const YEARS_RAISED_TOOLTIP = 'Consecutive years the regular dividend increased, ending with the last complete year. Each year is one full cycle of regular payments as of 31 December (the last 12 for a monthly payer, the last 4 for a quarterly payer), not the raw sum of that calendar year. A payment that slips from December into January does not look like a cut. A one-off or supplemental dividend is left out. A change of 1% or less counts as flat. Amounts are split-adjusted. The current year is left out.';
const CAGR_TOOLTIP = 'Compound annual growth of the regular dividend from five years ago to the last complete year. Each year is one full cycle of regular payments, so a change in how many ex-dates fell in the calendar year does not move the figure. Special dividends are left out, and the current year is left out. n/a when either year is missing or the starting dividend is zero. This figure does not by itself change the recommendation.';

function formatSustainYears(value) {
  if (value == null || value === '') return 'n/a';
  const n = Number(value);
  if (!Number.isFinite(n)) return 'n/a';
  return String(Math.trunc(n));
}

function formatSustainPercent(value, digits) {
  if (value == null || value === '') return 'n/a';
  const n = Number(value);
  if (!Number.isFinite(n)) return 'n/a';
  return n.toFixed(digits) + '%';
}

function formatCagr(value) {
  if (value == null || value === '') return 'n/a';
  const n = Number(value);
  if (!Number.isFinite(n)) return 'n/a';
  const sign = n > 0 ? '+' : '';
  return sign + n.toFixed(2) + '%';
}

function sustainabilityInput(data) {
  const s = (data && data.scoringInputs) || {};
  const m = (data && data.metrics) || {};
  const pick = key => (s[key] !== undefined ? s[key] : m[key]);
  return {
    sector: s.sector !== undefined ? s.sector : ((data && data.sector) || ''),
    industry: s.industry !== undefined ? s.industry : ((data && data.industry) || ''),
    fcfPayout: pick('fcfPayout'),
    fcfDeficit: pick('fcfDeficit') === true,
    dividendCutRecent: pick('dividendCutRecent') === true,
  };
}

function sustainabilityWarningText(facts) {
  const parts = [];
  if (facts.fcfDeficit) {
    parts.push(facts.basis === 'ffo'
      ? 'Dividends were paid while funds from operations were negative.'
      : 'Dividends were paid while free cash flow was negative.');
  } else if (facts.fcfHigh) {
    const name = facts.basis === 'ffo' ? 'FFO payout' : 'FCF payout';
    const shown = facts.fcfPayout == null ? '' : ' (' + Number(facts.fcfPayout).toFixed(0) + '%)';
    parts.push(name + shown + ' is above 100%, so the dividend is not covered by cash.');
  }
  if (facts.dividendCut) {
    parts.push('The regular dividend was cut in the last 5 complete years.');
  }
  return parts.join(' ');
}

function watchlistWarningHTML(item) {
  if (!item || item.hasScoreInputs !== true) return '';
  const facts = sustainabilityFacts({
    sector: item.sector,
    industry: item.industry,
    fcfPayout: item.fcfPayout,
    fcfDeficit: item.fcfDeficit,
    dividendCutRecent: item.dividendCutRecent,
  });
  if (!facts.warning) return '';
  const text = sustainabilityWarningText(facts) || 'Dividend sustainability warning.';
  return `<span class="wl-warn-badge" data-tooltip="${esc(text)}" onclick="event.stopPropagation()" aria-label="Dividend sustainability warning">⚠</span>`;
}

function fcfPayoutCard(metrics) {
  const basis = metrics && metrics.fcfPayoutBasis;
  const label = basis === 'ffo' ? 'FFO Payout' : 'FCF Payout';
  let tooltip = FCF_PAYOUT_TOOLTIP;
  if (basis === 'ffo') tooltip = FFO_PAYOUT_TOOLTIP;
  if (basis === 'skipped') tooltip = FCF_SKIPPED_TOOLTIP;
  let value = 'n/a';
  let badge = { label: 'n/a', cls: 's-gray' };
  if (basis !== 'skipped' && metrics && metrics.fcfDeficit) {
    value = 'Neg.';
    badge = { label: 'Warning', cls: 's-red' };
  } else if (basis !== 'skipped' && metrics && metrics.fcfPayout != null) {
    value = formatSustainPercent(metrics.fcfPayout, 1);
    if (metrics.fcfPayout > 100) badge = { label: 'Warning', cls: 's-red' };
    else if (metrics.fcfPayout > 80) badge = { label: 'High', cls: 's-yellow' };
    else badge = { label: 'Covered', cls: 's-green' };
  }
  return { label, value, tooltip, badge };
}

function yearsBadge(value, emptyLabel, filledLabel) {
  if (value == null) return { label: 'n/a', cls: 's-gray' };
  if (Number(value) > 0) return { label: filledLabel, cls: 's-green' };
  return { label: emptyLabel, cls: 's-yellow' };
}

function cagrBadge(value) {
  if (value == null || !Number.isFinite(Number(value))) return { label: 'n/a', cls: 's-gray' };
  const n = Number(value);
  if (n > 0) return { label: 'Growing', cls: 's-green' };
  if (n < 0) return { label: 'Shrinking', cls: 's-red' };
  return { label: 'Flat', cls: 's-yellow' };
}

function sustainabilityCardHTML(label, value, tooltip, badge) {
  const na = value === 'n/a';
  return (
    `<div class="metric-card">` +
    `<span class="info-icon" data-tooltip="${esc(tooltip)}">ⓘ</span>` +
    `<div class="m-label">${esc(label)}</div>` +
    `<div class="m-value${na ? ' na' : ''}">${esc(value)}</div>` +
    `<span class="score-badge ${badge.cls}">${esc(badge.label)}</span>` +
    `</div>`
  );
}

function sustainabilitySectionHTML(metrics) {
  const source = metrics || {};
  const payout = fcfPayoutCard(source);
  const paid = yearsBadge(source.yearsDividendPaid, 'None', 'Paid');
  const raised = yearsBadge(source.yearsDividendRaised, 'Flat', 'Raised');
  const cagr = cagrBadge(source.dividendCagr5y);
  return (
    `<div class="sustain-block">` +
    `<div class="sustain-heading">Dividend sustainability</div>` +
    `<div class="metrics-grid sustainability-grid">` +
    sustainabilityCardHTML(payout.label, payout.value, payout.tooltip, payout.badge) +
    sustainabilityCardHTML('Years Paid', formatSustainYears(source.yearsDividendPaid), YEARS_PAID_TOOLTIP, paid) +
    sustainabilityCardHTML('Years Raised', formatSustainYears(source.yearsDividendRaised), YEARS_RAISED_TOOLTIP, raised) +
    sustainabilityCardHTML('5Y Div. CAGR', formatCagr(source.dividendCagr5y), CAGR_TOOLTIP, cagr) +
    `</div></div>`
  );
}

function yieldTipIcon(text) {
  return `<span class="info-icon info-icon-inline" data-tooltip="${esc(text)}" onclick="event.stopPropagation()">ⓘ</span>`;
}

function yieldGapNote(comparison) {
  if (!comparison || !comparison.material) return null;
  const special = !!comparison.possibleSpecialDividend;
  if (comparison.direction === 'forward_higher') {
    return {
      label: 'Possible raise',
      tooltip: special
        ? 'The forward yield is higher, so the dividend has likely been raised. There is also one payment much larger than the others, which could be a special dividend.'
        : 'The forward yield is higher than the trailing 12-month yield. The company has likely raised the dividend, and that increase is not yet in the full year of payments.',
    };
  }
  if (comparison.direction === 'trailing_higher') {
    if (special) {
      return {
        label: 'Possible cut or special',
        tooltip: 'The trailing 12-month yield is higher. One payment is unusually large and could be a special dividend, or the company has cut the dividend.',
      };
    }
    return {
      label: 'Possible cut',
      tooltip: 'The trailing 12-month yield is higher than the forward yield. The company has likely cut the dividend.',
    };
  }
  return null;
}

function yieldGapHTML(comparison) {
  const note = yieldGapNote(comparison);
  if (!note) return '';
  return `<div class="yield-gap-note">${esc(note.label)} <span class="info-icon info-icon-inline" data-tooltip="${esc(note.tooltip)}" onclick="event.stopPropagation()">ⓘ</span></div>`;
}

function renderTrendBadge(trend) {
  const cfg = TREND_CFG[trend] || TREND_CFG.insufficient_data;
  return `<span class="score-badge trend-badge ${cfg.cls}">${cfg.icon} ${cfg.label}</span>`;
}

function updateAnalysisScoreDom(scores) {
  const recEl = document.getElementById('analysis-rec');
  if (!recEl || !scores) return;
  const rec = REC_CFG[scores.overallRecommendation] || REC_CFG.insufficient_data;
  recEl.className = 'rec-block ' + rec.cls;
  const icon = recEl.querySelector('.rec-icon');
  if (icon) icon.textContent = rec.icon;
  const text = recEl.querySelector('.rec-text');
  if (text) text.textContent = scores.overallRecommendation === 'fails_filter'
    ? failsFilterLabel(scores.dividendCutYear)
    : rec.text;
  if (scores.overallRecommendation === 'fails_filter') recEl.title = scores.reason || 'Cut its dividend';
  else recEl.removeAttribute('title');
  const summary = document.getElementById('analysis-reason');
  if (summary) summary.textContent = buildRecSummary(scores);
  const yieldFigure = document.getElementById('analysis-yield-figure');
  const peFigure = document.getElementById('analysis-pe-figure');
  const yieldValue = currentAnalysis && currentAnalysis.metrics ? currentAnalysis.metrics.dividendYield : null;
  const peValue = currentAnalysis && currentAnalysis.metrics ? currentAnalysis.metrics.per : null;
  if (yieldFigure) {
    yieldFigure.innerHTML = metricWithDotHTML(yieldValue == null ? '—' : formatYieldPct(yieldValue), 'yield', scores);
  }
  if (peFigure) {
    peFigure.innerHTML = metricWithDotHTML(peValue == null ? '—' : Number(peValue).toFixed(1) + 'x', 'pe', scores);
  }
  const yieldLine = document.getElementById('analysis-yield-line');
  const peLine = document.getElementById('analysis-pe-line');
  if (yieldLine) yieldLine.innerHTML = comparisonLineHTML(scores.yieldLine, 'yield', scores);
  if (peLine) peLine.innerHTML = comparisonLineHTML(scores.peLine, 'pe', scores);
  attachTooltipListeners();
  const root = document.getElementById('results-content');
  if (!root) return;
  for (const key of ['perScore', 'yieldScore', 'debtScore', 'bookScore', 'payoutScore']) {
    const badge = root.querySelector(`[data-score-key="${key}"]`);
    if (!badge) continue;
    const cfg = (SCORE_CFG[key] || {})[scores[key]] || { label: scores[key] || 'N/A', cls: 's-gray' };
    badge.className = 'score-badge ' + cfg.cls;
    badge.textContent = cfg.label;
  }
}

function comparisonDisplayLine(line) {
  return String(line || '').replace(/\s+\((better|near|worse|none)\)\s*$/, '');
}

function comparisonBarHTML(kind, scores) {
  if (!scores) return '';
  const short = kind === 'pe' ? scores.peShort === true : scores.yieldShort === true;
  const median = Number(kind === 'pe' ? scores.peAverage : scores.yieldAverage);
  const state = kind === 'pe' ? scores.peState : scores.yieldState;
  const metrics = currentAnalysis && currentAnalysis.metrics;
  const current = Number(kind === 'pe' ? metrics && metrics.per : metrics && metrics.dividendYield);
  if (short || !(median > 0) || !Number.isFinite(current)) return '';
  const span = Math.min(1, Math.max(0, (current / median - 0.5)));
  const dot = span * 100;
  const tone = state === 'better' ? 'better' : (state === 'worse' ? 'worse' : 'near');
  const left = Math.min(50, dot);
  const width = Math.abs(dot - 50);
  return (
    `<span class="cmp-bar" aria-hidden="true">` +
    `<span class="cmp-bar-track">` +
    `<span class="cmp-bar-fill cmp-bar-${tone}" style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></span>` +
    `<span class="cmp-bar-tick"></span>` +
    `<span class="cmp-bar-dot cmp-bar-${tone}" style="left:${dot.toFixed(1)}%"></span>` +
    `</span></span>`
  );
}

function comparisonLineHTML(line, kind, scores) {
  const text = comparisonDisplayLine(line);
  if (!text) return '';
  return `<span class="cmp-line-text">${esc(text)}</span>` + comparisonBarHTML(kind, scores);
}

function scoreStatus(scoreKey, value) {
  if (value == null || value === 'unavailable') return null;
  if (value === 'not_applicable') return { label: 'Not used', cls: 's-gray' };
  const cfg = (SCORE_CFG[scoreKey] || {})[value];
  return cfg || null;
}

function statusTone(status) {
  if (!status) return '';
  const label = status.label || status;
  if (label === 'Fair Value' || label === 'Not used' || label === 'N/A' || label === 'Not Applicable') return 'neutral';
  const cls = status.cls || '';
  if (cls === 's-green') return 'good';
  if (cls === 's-red') return 'bad';
  if (cls === 's-yellow') return 'caution';
  return 'neutral';
}

function analysisKvRow(label, value, tooltip, status, unused) {
  const tip = tooltip
    ? `<span class="info-icon info-icon-inline" data-tooltip="${esc(tooltip)}" onclick="event.stopPropagation()">ⓘ</span>`
    : '';
  const text = status && status.label ? status.label : status;
  const show = text && text !== 'n/a' && text !== 'N/A';
  const tone = !unused && show ? statusTone(status) : '';
  const word = show ? `<span class="kv-status tone-${tone || 'neutral'}">${esc(text)}</span>` : '';
  return (
    `<div class="kv-row${unused ? ' kv-unused' : ''}${tone ? ' tone-' + tone : ''}">` +
    `<dt>${esc(label)}${tip}</dt>` +
    `<dd><span class="kv-value">${esc(detailValue(value))}</span>${word}</dd>` +
    `</div>`
  );
}

function recommendationHistoryRowHTML(entry, today) {
  const whenRaw = typeof changeWhen === 'function' ? changeWhen(entry && entry.date, today) : '';
  const when = whenRaw === 'today' ? 'today' : String(whenRaw || '').replace(/^on /, '');
  let why = '';
  try { why = labelChangeReason(entry); }
  catch (err) { why = ''; }
  return (
    `<li class="rec-history-row">` +
    `<span class="rec-history-move">` +
    recPillHTML(entry && entry.from) +
    `<span class="rec-history-arrow" aria-hidden="true">→</span>` +
    recPillHTML(entry && entry.to) +
    (when ? `<span class="rec-history-when">· ${esc(when)}</span>` : '') +
    `</span>` +
    (why ? `<span class="rec-history-why">${esc(why)}</span>` : '') +
    `</li>`
  );
}

function recPillHTML(code) {
  const cfg = REC_BADGE_CFG[code] || { label: typeof recommendationLabel === 'function' ? recommendationLabel(code) : String(code || ''), cls: 'rp-gray' };
  return `<span class="rec-pill ${cfg.cls}">${esc(cfg.label)}</span>`;
}

function analysisDetailsHTML(data, scores) {
  const src = data || {};
  const metrics = src.metrics || {};
  const live = scores || {};
  const where = analysisSectorIndustry(src);
  const excluded = ratiosExcludedFromScore(where.sector, where.industry);
  const bookUnused = excluded.includes('priceToBook');
  const debtUnused = excluded.includes('debtToEbitda');
  const bookMetric = METRICS.find(item => item.key === 'priceToBook') || {};
  const debtMetric = METRICS.find(item => item.key === 'debtToEbitda') || {};
  const payoutMetric = METRICS.find(item => item.key === 'payoutRatio') || {};
  const cash = fcfPayoutCard(metrics);
  const paid = yearsBadge(metrics.yearsDividendPaid, 'None', 'Paid');
  const raised = yearsBadge(metrics.yearsDividendRaised, 'Flat', 'Raised');
  const cagr = cagrBadge(metrics.dividendCagr5y);
  const cut = live.dividendCutYear != null
    || metrics.dividendCutRecent === true
    || (src.scoringInputs && src.scoringInputs.dividendCutRecent === true);
  const cagrStatus = cut && cagr.label === 'Growing' ? '' : (cagr.label === 'n/a' ? '' : cagr.label);
  const cashUnused = metrics.fcfPayoutBasis === 'skipped';
  const sectorNote = live.sectorNote || (src.scores && src.scores.sectorNote) || '';
  const valuation = [
    analysisKvRow(
      'P/B',
      metrics.priceToBook != null ? Number(metrics.priceToBook).toFixed(2) + 'x' : '—',
      bookUnused ? ratioUnusedTooltip('priceToBook') : bookMetric.tooltip,
      bookUnused ? { label: 'Not used', cls: 's-gray' } : scoreStatus('bookScore', live.bookScore),
      bookUnused
    ),
    analysisKvRow(
      'Debt/EBITDA',
      metrics.debtToEbitda != null ? Number(metrics.debtToEbitda).toFixed(2) + 'x' : '—',
      debtUnused ? ratioUnusedTooltip('debtToEbitda') : debtMetric.tooltip,
      debtUnused ? { label: 'Not used', cls: 's-gray' } : scoreStatus('debtScore', live.debtScore),
      debtUnused
    ),
  ].join('');
  const dividend = [
    analysisKvRow('Trailing 12M yield', metrics.trailingDividendYield == null ? '—' : formatYieldPct(metrics.trailingDividendYield), YIELD_TRAILING_TOOLTIP, ''),
    analysisKvRow(
      'Payout',
      metrics.payoutRatio != null ? Number(metrics.payoutRatio).toFixed(1) + '%' : '—',
      payoutMetric.tooltip,
      scoreStatus('payoutScore', live.payoutScore)
    ),
    analysisKvRow(cash.label === 'FFO Payout' ? 'FFO payout' : 'FCF payout', cash.value, cash.tooltip, cash.badge.label === 'n/a' ? null : cash.badge, cashUnused),
    analysisKvRow('Years paid', formatSustainYears(metrics.yearsDividendPaid), YEARS_PAID_TOOLTIP, paid.label === 'Paid' ? null : paid),
    analysisKvRow('Years raised', formatSustainYears(metrics.yearsDividendRaised), YEARS_RAISED_TOOLTIP, raised.label === 'Raised' ? null : raised),
    analysisKvRow('5y CAGR', formatCagr(metrics.dividendCagr5y), CAGR_TOOLTIP, cagrStatus ? cagr : null),
  ].join('');
  return (
    `<div class="detail-summary">` +
    `<p class="detail-reason${live.dividendCutYear ? ' detail-reason-bad' : ''}" id="analysis-reason">${esc(live.reason || '')}</p>` +
    `<p class="detail-line" id="analysis-yield-line">${comparisonLineHTML(live.yieldLine, 'yield', live)}</p>` +
    `<p class="detail-line" id="analysis-pe-line">${comparisonLineHTML(live.peLine, 'pe', live)}</p>` +
    `</div>` +
    `<div class="detail-sections">` +
    `<section class="detail-section"><h3>Valuation</h3><dl class="kv-list">${valuation}</dl></section>` +
    `<section class="detail-section"><h3>Dividend</h3><dl class="kv-list">${dividend}</dl></section>` +
    `</div>` +
    (sectorNote ? `<p class="sector-note-line">${esc(sectorNote)}</p>` : '')
  );
}

function renderResults(data) {
  const live = liveScores(data);
  const scores = { ...(data.scores || {}), ...live, sectorNote: data.scores?.sectorNote };
  currentRec = scores.overallRecommendation;
  const {
    companyName, ticker, currentPrice, currency, sector,
    metrics, dividendInfo, priceHistory,
  } = data;

  const rec          = REC_CFG[scores.overallRecommendation] || REC_CFG.insufficient_data;
  const inList       = isInWatchlist(ticker);
  const wlItem   = getWatchlist().find(i => i.symbol === ticker);
  const noteHTML = (inList && wlItem?.notes)
    ? `<div class="analyze-note-block">` +
      `<span class="analyze-note-label">Your note:</span>` +
      `<span class="analyze-note-text">${esc(wlItem.notes)}</span>` +
      `<button class="analyze-note-edit" onclick="editNoteFromAnalyze('${esc(ticker)}')" title="Edit note">&#9999;</button>` +
      `</div>`
    : '';

  document.getElementById('results-content').innerHTML =
    `<div class="results-fade">` +

    `<div class="co-header">` +
    `<div>` +
    `<div class="co-name-row">` +
    `<h2 class="co-name">${esc(companyName)}</h2>` +
    `<button id="wl-btn" class="wl-star-btn ${inList ? 'in-list' : ''}" onclick="toggleWatchlist()" title="${inList ? 'Remove from watchlist' : 'Add to watchlist'}">` +
    (inList ? '★ In Watchlist' : '☆ Watchlist') +
    `</button>` +
    `<button class="wl-star-btn holding-add-btn" onclick="openPurchaseFromAnalysis()" title="Record a purchase in your portfolio">` +
    `+ Portfolio` +
    `</button>` +
    `</div>` +
    `<div class="co-meta">` +
    `<span class="ticker-badge">${esc(ticker)}</span>` +
    (sector ? `<span class="sector-tag">${esc(sector)}</span>` : '') +
    `</div></div>` +
    `<div class="price-block">` +
    `<div class="co-price">${priceBlockHTML(currentPrice, currency)}</div>` +
    `<div class="div-badge ${dividendInfo.paysDividends ? 'pays' : 'no-div'}">` +
    (dividendInfo.paysDividends ? '✓ Pays dividends' : '✗ No dividends') +
    `</div></div></div>` +

    `<div class="cmp-figures" aria-label="Yield and P/E">` +
    `<div class="cmp-figure"><span class="cmp-caption">Yield ${yieldTipIcon(METHOD_TOOLTIP)}</span><span class="cmp-num" id="analysis-yield-figure">${metricWithDotHTML(metrics.dividendYield == null ? '—' : formatYieldPct(metrics.dividendYield), 'yield', scores)}</span></div>` +
    `<div class="cmp-figure"><span class="cmp-caption">P/E</span><span class="cmp-num" id="analysis-pe-figure">${metricWithDotHTML(metrics.per == null ? '—' : Number(metrics.per).toFixed(1) + 'x', 'pe', scores)}</span></div>` +
    `</div>` +

    `<div class="rec-block ${rec.cls}" id="analysis-rec"${scores.overallRecommendation === 'fails_filter' ? ` title="${esc(scores.reason || 'Cut its dividend')}"` : ''}>` +
    `<span class="rec-icon">${rec.icon}</span>` +
    `<div class="rec-main">` +
    `<div class="rec-text">${esc(scores.overallRecommendation === 'fails_filter' ? failsFilterLabel(scores.dividendCutYear) : rec.text)}</div>` +
    `</div>` +
    `</div>` +

    noteHTML +
    recommendationHistorySectionHTML(ticker) +

    `<details class="see-details">` +
    `<summary>See details</summary>` +
    `<div class="see-details-body">` +
    analysisDetailsHTML(data, scores) +
    `</div></details>` +

    `<div class="chart-card">` +
    `<div class="chart-title">12-Month Price History</div>` +
    `<canvas id="price-chart"></canvas>` +
    `<p class="chart-note">Price chart does not reflect dividends received. Total real return is significantly higher for dividend-paying companies.</p>` +
    `</div>` +

    `</div>`;

  renderChart(priceHistory);
  attachTooltipListeners();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}


// ===== Chart =====

function renderChart(history) {
  priceChartHistory = history;
  if (chartInstance) { chartInstance.destroy(); chartInstance = null; }
  const canvas = document.getElementById('price-chart');
  if (!canvas || !history.length) return;

  const ctx  = canvas.getContext('2d');
  const grad = ctx.createLinearGradient(0, 0, 0, 210);
  grad.addColorStop(0, cssColor('--chart-fill-top'));
  grad.addColorStop(1, cssColor('--chart-fill-bottom'));

  const labelColor = cssColor('--chart-price-label');
  const gridColor  = cssColor('--chart-price-grid');
  const borderColor = cssColor('--chart-price-axis');
  const series = cssColor('--chart-series');

  chartInstance = new Chart(ctx, {
    type: 'line',
    data: {
      labels: history.map(p => p.date),
      datasets: [{
        data: history.map(p => p.close),
        borderColor: series,
        borderWidth: 1.8,
        backgroundColor: grad,
        fill: true,
        tension: 0.3,
        pointRadius: 0,
        pointHoverRadius: 4,
        pointHoverBackgroundColor: series,
        pointHoverBorderColor: cssColor('--chart-point-border'),
        pointHoverBorderWidth: 2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: true,
      interaction: { intersect: false, mode: 'index' },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: cssColor('--chart-tooltip-bg'),
          borderColor: cssColor('--chart-tooltip-border'),
          borderWidth: 1,
          titleColor: cssColor('--chart-tooltip-title'),
          bodyColor: cssColor('--chart-tooltip-body'),
          titleFont: { size: 11 },
          bodyFont: { size: 13, weight: '600' },
          padding: 10,
          callbacks: { label: ctx => ' ' + ctx.parsed.y.toFixed(2) },
        },
      },
      scales: {
        x: {
          grid:   { color: gridColor },
          border: { color: borderColor },
          ticks:  { color: labelColor, font: { size: 11 }, maxTicksLimit: 7 },
        },
        y: {
          grid:   { color: gridColor },
          border: { color: borderColor },
          ticks:  { color: labelColor, font: { size: 11 }, callback: v => v.toFixed(0) },
          position: 'right',
        },
      },
    },
  });
}


// ===== Portfolio Storage =====

function getPortfolio() {
  try { return JSON.parse(localStorage.getItem('portfolio') || '[]'); }
  catch { return []; }
}

function savePortfolio(portfolio) {
  localStorage.setItem('portfolio', JSON.stringify(portfolio));
}

// Buys settle before sells on the same day, so a same-day round trip is valid.
function holdingsStayNonNegative(transactions) {
  const events = transactions.map(t => ({
    date: t.date,
    delta: isSale(t) ? -Number(t.shares) : Number(t.shares),
    sell: isSale(t) ? 1 : 0,
  }));
  events.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.sell - b.sell));
  let balance = 0;
  for (const e of events) {
    balance += e.delta;
    if (balance < -1e-6) return false;
  }
  return true;
}

function positionSummaries(portfolio) {
  const bySymbol = {};
  for (const t of portfolio) {
    const key = ledgerSymbolKey(t.symbol);
    if (!key) continue;
    if (!bySymbol[key]) bySymbol[key] = [];
    bySymbol[key].push(t);
  }
  return Object.keys(bySymbol).map(symbol => {
    const txns = bySymbol[symbol];
    const buys = txns.filter(t => !isSale(t));
    const meta = buys[0] || txns[0];
    const remaining = netShares(txns);
    const open = isOpenShareCount(remaining);
    const basis = positionCostBasis(txns);
    return {
      symbol,
      companyName: meta.companyName,
      sector: meta.sector,
      industry: meta.industry || '',
      totalCost: basis.totalCost,
      remainingShares: remaining,
      remainingCost: basis.remainingCost,
      avgPrice: basis.avgPrice,
      costKnown: basis.costKnown && open,
      purchases: buys.length,
      closed: !open,
      transactions: txns,
    };
  });
}

// One entry per symbol, including positions that have been fully sold.
// Dividend dates are matched against these buy and sell dates.
function dividendCompanies(portfolio) {
  const map = {};
  for (const p of portfolio) {
    const symbol = ledgerSymbolKey(p.symbol);
    if (!symbol) continue;
    if (!map[symbol]) {
      map[symbol] = {
        symbol,
        companyName: p.companyName,
        sector: p.sector || '',
        transactions: [],
      };
    }
    const co = map[symbol];
    if (!isSale(p)) {
      if (p.companyName) co.companyName = p.companyName;
      if (p.sector) co.sector = p.sector;
    }
    co.transactions.push({
      date: p.date,
      shares: Number(p.shares),
      side: isSale(p) ? 'sell' : 'buy',
    });
  }
  return Object.values(map).filter(co => co.transactions.some(t => t.side === 'buy'));
}


// ===== Portfolio Sector Migration =====

const _RAW_YF_SECTORS = new Set([
  'Technology', 'Financial Services', 'Consumer Cyclical', 'Consumer Defensive',
  'Healthcare', 'Industrials', 'Basic Materials', 'Communication Services',
  'Energy', 'Real Estate', 'Utilities', 'Other',
]);

function migratePortfolioSectors() {
  const portfolio = getPortfolio();
  if (!portfolio.length) return;
  let changed = false;
  for (const p of portfolio) {
    if (!p.sector || _RAW_YF_SECTORS.has(p.sector)) {
      const corrected = mapSector(p.sector || '', p.industry || '', p.symbol);
      if (corrected !== p.sector) {
        p.sector = corrected;
        changed = true;
      }
    }
  }
  if (changed) savePortfolio(portfolio);
}


const formatDate = (dateStr) => {
  const date = new Date(dateStr + 'T12:00:00');
  return date.toLocaleDateString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric'
  });
};

// ===== Portfolio Render =====

function formatLedgerMoney(value, fmt) {
  if (value == null || value === '') return 'n/a';
  const n = Number(value);
  if (!Number.isFinite(n)) return 'n/a';
  return fmt(n);
}

function marketPriceFor(symbol) {
  const quote = holdingQuotes[ledgerSymbolKey(symbol)];
  const price = quote && quote.incomePlan ? Number(quote.incomePlan.price) : NaN;
  return Number.isFinite(price) && price > 0 ? price : null;
}

function quoteCurrencyFor(symbol, transactions) {
  const quote = holdingQuotes[ledgerSymbolKey(symbol)];
  const fromQuote = quote && quote.incomePlan && quote.incomePlan.currency;
  if (fromQuote) return fromQuote;
  const buy = (transactions || []).find(row => row && row.currency && !isSale(row));
  return buy ? buy.currency : '';
}

function positionBaseCost(summary) {
  const currency = quoteCurrencyFor(summary.symbol, summary.transactions);
  return positionCostInBase(summary.transactions, holdingFx, getBaseCurrency(), currency);
}

function signedBaseText(amount, currency) {
  if (amount == null || !Number.isFinite(Number(amount))) return 'n/a';
  const body = formatAmount(Math.abs(amount), currency || null);
  if (amount < 0) return '−' + body;
  if (amount > 0) return '+' + body;
  return body;
}

let purchaseDateSortDir = -1; // -1 desc, 1 asc
let portfolioSearchQuery = '';
let portfolioSectorFilter = '';
let _dividendsCache    = null;
let _dividendsTabCache = null;
let divTabYearFilter   = 'all';
let divTabDateSortDir  = -1;
let divTabChartInst    = null;

function populatePfSectorFilter() {
  const select = document.getElementById('pf-filter-sector');
  if (!select) return;
  const portfolio = getPortfolio();
  const sectors = [...new Set(portfolio.map(p => p.sector).filter(Boolean))].sort();
  const current = select.value;
  select.innerHTML = '<option value="">All Sectors</option>' +
    sectors.map(s => `<option value="${esc(s)}"${s === current ? ' selected' : ''}>${esc(s)}</option>`).join('');
}

function onPortfolioSearch() {
  portfolioSearchQuery  = (document.getElementById('pf-filter-text')?.value || '').toLowerCase().trim();
  portfolioSectorFilter = document.getElementById('pf-filter-sector')?.value || '';
  const portfolio = getPortfolio();
  renderPortfolioCompanySummary(portfolio);
  renderPortfolioPurchasesTable(portfolio);
  _renderDividendsFromCache();
}

function _renderDividendsFromCache() {
  if (!_dividendsCache) return;
  const today = localISODate();
  const payments = flattenDividendPayments(
    _dividendsCache.companyList,
    _dividendsCache.results,
    today,
  );
  const totals = dividendMoneyTotals(payments, _dividendsCache.fxRates || {});
  const cardEl = document.getElementById('dividend-total-card');
  if (cardEl) cardEl.textContent = totals.received.text;
}

function renderPortfolio() {
  paintPortfolio();
  if (portfolioIncomeNeedsFetch()) refreshPortfolioIncome(false);
}

function paintPortfolioPositions() {
  const portfolio = getPortfolio();
  renderPortfolioSummaryCards(portfolio);
  renderPortfolioSectorChart(portfolio);
  renderPortfolioPurchasesTable(portfolio);
  renderPortfolioCompanySummary(portfolio);
  renderPortfolioIncome();
  renderMigrationNotice();
  // Summary cards are rebuilt above, which resets the dividend total.
  // Put the received figure back when the dividend cache is already warm.
  _renderDividendsFromCache();
}

function paintPortfolio() {
  const portfolio = getPortfolio();
  const searchWrap = document.getElementById('portfolio-filter-bar');
  if (searchWrap) searchWrap.classList.toggle('hidden', !portfolio.length);
  populatePfSectorFilter();
  paintPortfolioPositions();
  renderPortfolioDividendsReceived(portfolio);
}

function renderPortfolioSummaryCards(portfolio) {
  const container = document.getElementById('portfolio-summary-cards');
  if (!container) return;

  if (!portfolio.length) { container.innerHTML = ''; return; }

  const open = positionSummaries(portfolio).filter(c => !c.closed);
  const base = getBaseCurrency();
  let invested = 0;
  let investedKnown = false;
  let investedComplete = true;
  for (const row of open) {
    if (!row.costKnown) continue;
    const converted = positionBaseCost(row);
    if (!converted.costKnown) { investedComplete = false; continue; }
    invested += converted.remainingCost;
    investedKnown = true;
  }
  const companies     = open.length;
  const numPurchases  = portfolio.filter(p => !isSale(p)).length;
  const largest       = [...open].sort((a, b) => {
    const ar = a.costKnown ? a.remainingCost : -1;
    const br = b.costKnown ? b.remainingCost : -1;
    if (br !== ar) return br - ar;
    return b.remainingShares - a.remainingShares;
  })[0];

  const investedText = investedKnown && investedComplete ? formatAmount(invested, base) : 'n/a';

  const cards = [
    { label: 'Total Invested',              value: investedText,                         id: null,                  accent: false },
    { label: 'Number of Companies',         value: String(companies),                 id: null,                  accent: false },
    { label: 'Number of Purchases',         value: String(numPurchases),              id: null,                  accent: false },
    { label: 'Largest Position',            value: largest ? largest.companyName : '—', id: null,               accent: false },
    { label: '💰 Total Dividends Received', value: '—',                              id: 'dividend-total-card', accent: true  },
  ];

  container.innerHTML = cards.map(c =>
    `<div class="summary-card${c.accent ? ' summary-card-accent' : ''}">` +
    `<div class="summary-card-label">${esc(c.label)}</div>` +
    `<div class="summary-card-value"${c.id ? ` id="${c.id}"` : ''}>${esc(c.value)}</div>` +
    `</div>`
  ).join('');
}

function renderPortfolioSectorChart(portfolio) {
  const card = document.getElementById('portfolio-sector-chart');
  if (!card) return;

  const open = positionSummaries(portfolio).filter(c => !c.closed && c.costKnown && c.remainingCost > 0);
  if (!open.length) { card.style.display = 'none'; return; }

  const sectorTotals = {};
  for (const c of open) {
    const sec = c.sector || 'Other';
    sectorTotals[sec] = (sectorTotals[sec] || 0) + c.remainingCost;
  }
  const total = Object.values(sectorTotals).reduce((a, b) => a + b, 0);
  if (total <= 0) { card.style.display = 'none'; return; }
  card.style.display = 'block';
  const sectors = Object.entries(sectorTotals).sort((a, b) => b[1] - a[1]);
  const labels  = sectors.map(([s]) => s);
  const values  = sectors.map(([, v]) => Math.round((v / total) * 1000) / 10);

  const canvas = document.getElementById('sector-chart');
  const chartHeight = Math.min(Math.max(sectors.length * 40, 80), 300);
  canvas.parentElement.style.height = chartHeight + 'px';

  if (portfolioChartInst) { portfolioChartInst.destroy(); portfolioChartInst = null; }

  const labelColor = cssColor('--chart-sector-label');
  const gridColor  = cssColor('--chart-sector-grid');

  portfolioChartInst = new Chart(canvas, {
    type: 'bar',
    data: {
      labels,
      datasets: [{ data: values, backgroundColor: cssColor('--chart-series'), borderRadius: 4 }],
    },
    options: {
      indexAxis: 'y',
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: ctx => ' ' + ctx.parsed.x.toFixed(1) + '%' } },
      },
      scales: {
        x: {
          max: 100,
          grid:  { color: gridColor },
          ticks: { color: labelColor, callback: v => v + '%' },
        },
        y: {
          grid:  { display: false },
          ticks: { color: labelColor, font: { size: 12 } },
        },
      },
    },
  });
}

function renderPortfolioPurchasesTable(portfolio) {
  const container = document.getElementById('portfolio-purchases-container');
  if (!container) return;

  if (!portfolio.length) {
    container.innerHTML = `<div class="empty-state-view">No purchases recorded yet. Click '＋ Add Purchase' to get started.</div>`;
    return;
  }

  let sorted = [...portfolio].sort((a, b) =>
    purchaseDateSortDir * (a.date < b.date ? 1 : a.date > b.date ? -1 : 0)
  );

  if (portfolioSearchQuery) {
    sorted = sorted.filter(p =>
      p.symbol.toLowerCase().includes(portfolioSearchQuery) ||
      (p.companyName || '').toLowerCase().includes(portfolioSearchQuery)
    );
  }
  if (portfolioSectorFilter) {
    sorted = sorted.filter(p => p.sector === portfolioSectorFilter);
  }

  const sortIcon = purchaseDateSortDir === -1 ? '↓' : '↑';

  const headerHTML =
    `<div class="section-title-row">` +
    `<h3 class="section-title">Purchases</h3>` +
    `<button class="wl-refresh-btn" onclick="exportPurchasesCSV()">↓ Export Purchases</button>` +
    `</div>`;

  let bodyHTML;
  if (!sorted.length && (portfolioSearchQuery || portfolioSectorFilter)) {
    bodyHTML = `<p class="empty-state-view">No results for this filter.</p>`;
  } else {
    const rows = sorted.map(p => {
      const sale = isSale(p);
      const amount = sale ? '—' : formatLedgerMoney(p.amountEUR, v => formatAmount(v, p.currency || null));
      const price  = sale ? '—' : formatLedgerMoney(p.pricePerShare, v => formatAmount(v, p.currency || null));
      const shares = sale
        ? `<span class="tx-sell">Sell</span>−${Number(p.shares).toFixed(4)}`
        : (p.exactSharesProvided
          ? Number(p.shares).toFixed(4)
          : `<span style="color:var(--text-muted)">~</span>${Number(p.shares).toFixed(4)}`);
      return (
        `<tr>` +
        `<td>${esc(formatDate(p.date))}</td>` +
        `<td class="td-ticker-portfolio" onclick="analyzeStock('${esc(p.symbol)}')"><span class="wl-ticker">${esc(p.symbol)}<span class="ticker-goto-icon">↗</span></span></td>` +
        `<td class="td-company">${esc(p.companyName)}</td>` +
        `<td>${esc(p.sector)}</td>` +
        `<td>${amount}</td>` +
        `<td>${price}</td>` +
        `<td>${shares}</td>` +
        `<td><button class="table-btn-remove" title="Delete" onclick="event.stopPropagation();deletePurchase('${esc(p.id)}')">×</button></td>` +
        `</tr>`
      );
    }).join('');

    bodyHTML =
      `<div class="table-wrap"><table class="data-table">` +
      `<thead><tr>` +
      `<th class="sortable" onclick="togglePurchaseDateSort()">Date <span class="sort-indicator active">${sortIcon}</span></th>` +
      `<th>Ticker</th><th>Company</th><th>Sector</th>` +
      `<th>Amount</th><th>Price/Share</th><th>Shares</th><th>Actions</th>` +
      `</tr></thead>` +
      `<tbody>${rows}</tbody>` +
      `</table></div>`;
  }

  container.innerHTML = headerHTML + bodyHTML;
}

function togglePurchaseDateSort() {
  purchaseDateSortDir *= -1;
  renderPortfolioPurchasesTable(getPortfolio());
}

function deletePurchase(id) {
  const portfolio = getPortfolio();
  const target = portfolio.find(p => p.id === id);
  if (!target) return;
  if (!confirm(isSale(target) ? 'Delete this sale?' : 'Delete this purchase?')) return;
  const next = portfolio.filter(p => p.id !== id);
  const symbolTx = next.filter(p => ledgerSymbolKey(p.symbol) === ledgerSymbolKey(target.symbol));
  if (!holdingsStayNonNegative(symbolTx)) {
    alert('This purchase can’t be deleted because shares from it were already sold. Delete the sale first.');
    return;
  }
  savePortfolio(next);
  _dividendsTabCache = null;
  _dividendsCache = null;
  renderPortfolio();
}

function renderPortfolioCompanySummary(portfolio) {
  const container = document.getElementById('portfolio-company-container');
  if (!container) return;
  if (!portfolio.length) { container.innerHTML = ''; return; }

  let sorted = positionSummaries(portfolio)
    .filter(c => !c.closed)
    .sort((a, b) => {
      const ar = a.costKnown ? a.remainingCost : -1;
      const br = b.costKnown ? b.remainingCost : -1;
      if (br !== ar) return br - ar;
      return b.remainingShares - a.remainingShares;
    });

  if (portfolioSearchQuery) {
    sorted = sorted.filter(c =>
      c.symbol.toLowerCase().includes(portfolioSearchQuery) ||
      (c.companyName || '').toLowerCase().includes(portfolioSearchQuery)
    );
  }
  if (portfolioSectorFilter) {
    sorted = sorted.filter(c => c.sector === portfolioSectorFilter);
  }

  const base = getBaseCurrency();

  const headerHTML =
    `<div class="section-title-row">` +
    `<h3 class="section-title">Summary by Company</h3>` +
    `<button class="wl-refresh-btn" onclick="exportSummaryCSV()">↓ Export Summary</button>` +
    `</div>`;

  if (!sorted.length) {
    const filtered = portfolioSearchQuery || portfolioSectorFilter;
    const msg = filtered
      ? `No results for '${esc(portfolioSearchQuery || portfolioSectorFilter)}'`
      : 'No open positions. Dividends already received stay in the Dividends tab.';
    container.innerHTML = headerHTML + `<p class="empty-state-view">${msg}</p>`;
    return;
  }

  const rows = sorted.map(c => {
    const price = marketPriceFor(c.symbol);
    const currency = quoteCurrencyFor(c.symbol, c.transactions);
    const converted = positionBaseCost(c);
    const rate = fxForCurrency(currency, holdingFx[currency], base);
    let pnl = 'n/a';
    if (converted.costKnown && price != null && rate != null) {
      pnl = signedBaseText(price * c.remainingShares * rate - converted.remainingCost, base);
    } else {
      pnl = formatPositionPnl(c.avgPrice, c.remainingShares, price, currency || null);
    }
    const pnlClass = pnl.startsWith('+') ? 'pnl-pos' : (pnl.startsWith('−') || pnl.startsWith('-') ? 'pnl-neg' : '');
    const invested = converted.costKnown
      ? formatAmount(converted.remainingCost, base)
      : (c.costKnown ? formatAmount(c.remainingCost, currency || null) : 'n/a');
    const avg = c.costKnown ? formatAmount(c.avgPrice, currency || null) : 'n/a';
    return (
      `<tr class="table-row-clickable" onclick="analyzeStock('${esc(c.symbol)}')">` +
      `<td class="td-ticker-portfolio"><span class="wl-ticker">${esc(c.symbol)}<span class="ticker-goto-icon">↗</span></span></td>` +
      `<td class="td-company">${esc(c.companyName)}</td>` +
      `<td>${esc(c.sector)}</td>` +
      `<td>${invested}</td>` +
      `<td>${c.purchases}</td>` +
      `<td>${avg}</td>` +
      `<td class="${pnlClass}">${esc(pnl)}</td>` +
      `<td>${c.remainingShares.toFixed(2)}</td>` +
      `<td><button class="table-btn-sell" onclick="event.stopPropagation();openSellModal('${esc(c.symbol)}')">Sell</button></td>` +
      `</tr>`
    );
  }).join('');

  container.innerHTML =
    headerHTML +
    `<div class="table-wrap"><table class="data-table">` +
    `<thead><tr>` +
    `<th>Ticker</th><th>Company</th><th>Sector</th>` +
    `<th>Total Invested (${esc(base)})</th><th>Purchases</th><th>Avg. Price/Share</th><th>P&amp;L</th><th>Total Shares</th><th></th>` +
    `</tr></thead>` +
    `<tbody>${rows}</tbody>` +
    `</table></div>`;
}


// ===== Portfolio Dividends Received =====

function _dividendsSectionShell() {
  return (
    `<div class="section-title-row">` +
    `<h3 class="section-title">Dividends Received</h3>` +
    `</div>` +
    `<p class="dividends-section-note">Each payment uses the shares held before that ex-dividend date. Later purchases and sales do not change payments already received.</p>`
  );
}

function _dividendsSkeleton(count) {
  const rows = Array(Math.min(count, 6)).fill(0).map(() =>
    `<tr>` + Array(6).fill(`<td><div class="skeleton-cell"></div></td>`).join('') + `</tr>`
  ).join('');
  return (
    `<div class="table-wrap"><table class="data-table">` +
    `<thead><tr>` +
    `<th>Ticker</th><th>Company</th><th>Shares</th>` +
    `<th>Total Received</th><th>Last Payment</th><th>Payments Count</th>` +
    `</tr></thead>` +
    `<tbody>${rows}</tbody>` +
    `</table></div>`
  );
}

function classifyDividend(pmt, today) {
  const pay = pmt && pmt.payDate ? String(pmt.payDate).slice(0, 10) : '';
  if (/^\d{4}-\d{2}-\d{2}$/.test(pay)) return pay <= today ? 'received' : 'pending';
  if (pmt && (pmt.status === 'received' || pmt.status === 'pending')) return pmt.status;
  const ex = pmt && pmt.date ? String(pmt.date).slice(0, 10) : '';
  return ex && ex <= today ? 'received' : 'pending';
}

function flattenDividendPayments(companyList, results, today) {
  const payments = [];
  const list = companyList && companyList.length
    ? companyList
    : Object.keys(results || {}).map(symbol => ({ symbol, companyName: symbol }));
  for (const co of list) {
    const data = (results && results[co.symbol]) || { dividends: [], currency: 'USD' };
    const currency = data.currency || 'USD';
    for (const pmt of (data.dividends || [])) {
      const gross = Number(pmt.totalAmount);
      if (!Number.isFinite(gross)) continue;
      payments.push({
        date: pmt.date,
        payDate: pmt.payDate || null,
        payDateEstimated: !!pmt.payDateEstimated && !!pmt.payDate,
        status: classifyDividend(pmt, today),
        symbol: co.symbol,
        companyName: co.companyName || co.symbol,
        shares: pmt.shares,
        gross,
        currency: pmt.currency || currency,
      });
    }
  }
  return payments;
}

function dividendCashDate(pmt) {
  return pmt.payDate || pmt.date || '';
}

function rollupDividendMoney(rows, fxRates, zeroCurrency) {
  const base = getBaseCurrency();
  const byCurrency = {};
  for (const row of rows) {
    const code = row.currency || 'USD';
    if (!byCurrency[code]) byCurrency[code] = { gross: 0, net: 0 };
    byCurrency[code].gross += row.gross;
    byCurrency[code].net += row.net;
  }
  const codes = Object.keys(byCurrency);
  const emptyCode = zeroCurrency || base;
  if (!codes.length) {
    return {
      text: formatAmount(0, emptyCode),
      grossText: formatAmount(0, emptyCode),
      taxText: formatAmount(0, emptyCode),
      mode: 'native',
      currency: emptyCode,
    };
  }
  const nativeOnly = (code) => {
    const gross = byCurrency[code].gross;
    const net = byCurrency[code].net;
    return {
      text: formatAmount(net, code),
      grossText: formatAmount(gross, code),
      taxText: formatAmount(gross - net, code),
      mode: 'native',
      currency: code,
    };
  };
  if (codes.length === 1 && !needsFx(codes[0], base)) return nativeOnly(codes[0]);
  let netBase = 0;
  let grossBase = 0;
  for (const code of codes) {
    const rate = fxForCurrency(code, fxRates && fxRates[code], base);
    const net = convertMoney(byCurrency[code].net, rate);
    const gross = convertMoney(byCurrency[code].gross, rate);
    if (net == null || gross == null) {
      if (codes.length === 1) return nativeOnly(codes[0]);
      return {
        text: codes.map(item => formatAmount(byCurrency[item].net, item)).join(' · '),
        grossText: codes.map(item => formatAmount(byCurrency[item].gross, item)).join(' · '),
        taxText: '—',
        mode: 'split',
      };
    }
    netBase += net;
    grossBase += gross;
  }
  return {
    text: formatAmount(netBase, base),
    grossText: formatAmount(grossBase, base),
    taxText: formatAmount(grossBase - netBase, base),
    mode: 'base',
    currency: base,
  };
}

function dividendMoneyTotals(payments, fxRates) {
  const tax = getWithholdingTax();
  const withNet = payments.map(pmt => ({
    ...pmt,
    net: pmt.gross * (1 - tax / 100),
  }));
  const received = withNet.filter(pmt => pmt.status !== 'pending');
  const pending = withNet.filter(pmt => pmt.status === 'pending');
  const currencies = [...new Set(withNet.map(pmt => pmt.currency).filter(Boolean))];
  const zeroCurrency = currencies.length === 1 ? currencies[0] : getBaseCurrency();
  return {
    received: rollupDividendMoney(received, fxRates, zeroCurrency),
    pending: rollupDividendMoney(pending, fxRates, zeroCurrency),
    receivedCount: received.length,
    pendingCount: pending.length,
    currencies,
    rows: withNet,
  };
}

async function fetchFxRates(currencies) {
  const codes = [...new Set((currencies || []).map(code => String(code || '').trim()).filter(Boolean))];
  if (!codes.length) return {};
  try {
    const base = getBaseCurrency();
    const res = await fetch('/api/fx?currencies=' + encodeURIComponent(codes.join(',')) + '&quote=' + encodeURIComponent(base));
    if (!res.ok) throw new Error('fx');
    const payload = await res.json();
    return payload && payload.rates ? payload.rates : {};
  } catch (_) {
    return {};
  }
}

function needsFx(currency, base) {
  const src = majorCurrency(currency || '');
  const dst = majorCurrency(base || getBaseCurrency());
  if (!src.major) return false;
  return src.major !== dst.major;
}

function scheduleFx(currencies) {
  const base = getBaseCurrency();
  if (fxCache.quote !== base) fxCache = { quote: base, rates: {}, missing: [] };
  const needed = [];
  for (const raw of currencies || []) {
    const code = String(raw || '').trim();
    if (!code || !needsFx(code, base)) continue;
    if (code in fxCache.rates || fxCache.missing.includes(code) || needed.includes(code)) continue;
    needed.push(code);
  }
  if (!needed.length || fxInflight) return;
  const requested = base;
  fxInflight = fetchFxRates(needed).then(rates => {
    fxInflight = null;
    if (getBaseCurrency() !== requested) return;
    if (fxCache.quote !== requested) fxCache = { quote: requested, rates: {}, missing: [] };
    for (const code of needed) {
      const rate = Number(rates && rates[code]);
      if (Number.isFinite(rate) && rate > 0) fxCache.rates[code] = rate;
      else if (!fxCache.missing.includes(code)) fxCache.missing.push(code);
    }
    if (currentView === 'watchlist' && !document.querySelector('.note-textarea')) renderWatchlistTable();
    if (currentAnalysis) {
      const slot = document.getElementById('analysis-price-base');
      if (slot) slot.innerHTML = priceApproxHTML(currentAnalysis.currentPrice, currentAnalysis.currency);
    }
  }).catch(() => { fxInflight = null; });
}

function cachedFxRate(currency) {
  const base = getBaseCurrency();
  if (fxCache.quote !== base) return fxForCurrency(currency, null, base);
  return fxForCurrency(currency, fxCache.rates[currency], base);
}

function showPriceApprox(currency, base) {
  const src = majorCurrency(currency || '');
  const dst = majorCurrency(base || getBaseCurrency());
  if (!src.major) return false;
  if (src.major !== dst.major) return true;
  return src.scale !== 1 || dst.scale !== 1;
}

function priceApproxHTML(amount, currency) {
  const value = Number(amount);
  if (!Number.isFinite(value)) return '';
  if (!showPriceApprox(currency, getBaseCurrency())) return '';
  const rate = cachedFxRate(currency);
  const converted = convertMoney(value, rate);
  if (converted == null) return '';
  return `<span class="price-base">≈ ${esc(formatAmount(converted, getBaseCurrency()))}</span>`;
}

function priceBlockHTML(amount, currency) {
  const value = Number(amount);
  const native = Number.isFinite(value) ? formatAmount(value, currency || null) : '—';
  scheduleFx(currency ? [currency] : []);
  return `<span class="native-price">${esc(native)}</span><span id="analysis-price-base">${priceApproxHTML(amount, currency)}</span>`;
}

function watchlistPriceHTML(item) {
  if (!item || item.price == null || !Number.isFinite(Number(item.price))) return '';
  const approx = priceApproxHTML(item.price, item.currency);
  return `<div class="wl-price"><span class="native-price">${esc(formatAmount(Number(item.price), item.currency || null))}</span>${approx}</div>`;
}

async function fetchDividendsReceived(portfolio) {
  const companyList = dividendCompanies(portfolio);
  const results = {};
  const today = localISODate();
  await asyncPool(5, companyList, async (co) => {
    try {
      const params = new URLSearchParams({
        symbol: co.symbol,
        transactions: JSON.stringify(co.transactions),
        today,
      });
      const res = await fetch(`/api/dividends-received?${params}`);
      if (!res.ok) throw new Error();
      results[co.symbol] = await res.json();
    } catch (_) {
      results[co.symbol] = { dividends: [], totalReceived: 0, totalPending: 0, currency: 'USD' };
    }
  });
  const currencies = Object.values(results).map(data => data && data.currency).filter(Boolean);
  const fxRates = await fetchFxRates(currencies);
  return { companyList, results, fxRates };
}

async function renderPortfolioDividendsReceived(portfolio) {
  _dividendsCache = null;

  if (!portfolio.length) return;

  // Reuse Dividends-tab cache if already populated (same data)
  if (_dividendsTabCache) {
    _dividendsCache = _dividendsTabCache;
    _renderDividendsFromCache();
    return;
  }

  // Show loading indicator while data is being fetched
  const cardEl = document.getElementById('dividend-total-card');
  if (cardEl) cardEl.textContent = '...';

  const data = await fetchDividendsReceived(portfolio);
  _dividendsCache = data;
  _dividendsTabCache = data;
  _renderDividendsFromCache();
}


// ===== Dividends Tab =====

async function renderDividendsView() {
  const portfolio = getPortfolio();

  if (!portfolio.length) {
    document.getElementById('div-summary-cards').innerHTML = '';
    const chartEl = document.getElementById('div-annual-chart');
    if (chartEl) chartEl.style.display = 'none';
    document.getElementById('div-payments-container').innerHTML =
      '<p class="empty-state-view">No dividend payments recorded yet. Add purchases to your portfolio to start tracking dividends.</p>';
    return;
  }

  if (_dividendsTabCache) {
    _renderDividendsTabContent();
    return;
  }

  const container = document.getElementById('div-payments-container');
  if (container) {
    container.innerHTML = '<div class="loading"><div class="spinner"></div><div>Loading dividend data…</div></div>';
  }

  const data = await fetchDividendsReceived(portfolio);
  _dividendsTabCache = data;
  _dividendsCache = data;
  _renderDividendsTabContent();
}

function onDivYearFilter(val) {
  divTabYearFilter = val;
  _renderDividendsTabContent();
}

function toggleDivTabDateSort() {
  divTabDateSortDir *= -1;
  _renderDividendsTabContent();
}

function _renderDividendsTabContent() {
  if (!_dividendsTabCache) return;
  const { companyList, results, fxRates } = _dividendsTabCache;
  const today = localISODate();
  const allPayments = flattenDividendPayments(companyList, results, today).map(pmt => ({
    ...pmt,
    net: pmt.gross * (1 - getWithholdingTax() / 100),
  }));

  const years = [...new Set(allPayments.map(p => dividendCashDate(p).slice(0, 4)).filter(Boolean))].sort((a, b) => b - a);

  const select = document.getElementById('div-year-filter');
  if (select) {
    const current = divTabYearFilter;
    select.innerHTML = '<option value="all">All Time</option>' +
      years.map(y => `<option value="${y}"${y === current ? ' selected' : ''}>${y}</option>`).join('');
    if (current !== 'all' && !years.includes(current)) {
      divTabYearFilter = 'all';
      select.value = divTabYearFilter;
    }
  }

  const filtered = divTabYearFilter === 'all'
    ? allPayments
    : allPayments.filter(p => dividendCashDate(p).startsWith(divTabYearFilter));

  _renderDivSummaryCards(filtered, fxRates || {});
  _renderDivAnnualChart(allPayments, fxRates || {});
  _renderDivPaymentsTable(filtered, allPayments);
}

function _renderDivSummaryCards(filtered, fxRates) {
  const container = document.getElementById('div-summary-cards');
  if (!container) return;

  const totals = dividendMoneyTotals(filtered, fxRates);
  const pendingNote = totals.pendingCount === 1
    ? '1 pending'
    : totals.pendingCount + ' pending';
  const cards = [
    { label: 'Total Received (net)', value: totals.received.text, sub: 'Gross ' + totals.received.grossText, accent: true },
    { label: 'Upcoming (net)', value: totals.pending.text, sub: pendingNote, accent: false },
    { label: 'Tax withheld', value: totals.received.taxText, sub: 'On received dividends', accent: false },
    { label: 'Payments', value: String(totals.receivedCount), sub: 'Received', accent: false },
  ];

  container.innerHTML = cards.map(c =>
    `<div class="summary-card${c.accent ? ' summary-card-accent' : ''}">` +
    `<div class="summary-card-label">${esc(c.label)}</div>` +
    `<div class="summary-card-value">${esc(c.value)}</div>` +
    (c.sub ? `<div class="summary-card-gross">${esc(c.sub)}</div>` : '') +
    `</div>`
  ).join('');
}

function _chartAmount(pmt, fxRates, singleCurrency) {
  const base = getBaseCurrency();
  if (singleCurrency && !needsFx(singleCurrency, base)) return pmt.net;
  const rate = fxForCurrency(pmt.currency, fxRates && fxRates[pmt.currency], base);
  return convertMoney(pmt.net, rate);
}

function _renderDivAnnualChart(allPayments, fxRates) {
  const chartCard = document.getElementById('div-annual-chart');
  if (!chartCard) return;

  const received = allPayments.filter(pmt => pmt.status !== 'pending');
  if (!received.length) { chartCard.style.display = 'none'; return; }

  const currencies = [...new Set(received.map(pmt => pmt.currency).filter(Boolean))];
  const singleCurrency = currencies.length === 1 ? currencies[0] : null;
  const base = getBaseCurrency();
  const yearTotals = {};
  let missingFx = false;
  for (const pmt of received) {
    const amount = _chartAmount(pmt, fxRates, singleCurrency);
    if (amount == null) { missingFx = true; break; }
    const year = dividendCashDate(pmt).slice(0, 4);
    if (!year) continue;
    yearTotals[year] = (yearTotals[year] || 0) + amount;
  }
  if (missingFx) { chartCard.style.display = 'none'; return; }
  chartCard.style.display = 'block';
  const chartCurrency = singleCurrency && !needsFx(singleCurrency, base) ? singleCurrency : base;
  const title = chartCard.querySelector('.chart-title');
  if (title) {
    title.textContent = chartCurrency === (singleCurrency || '')
      ? 'Net Dividends Received per Year'
      : 'Net Dividends Received per Year (' + chartCurrency + ')';
  }

  const years  = Object.keys(yearTotals).sort();
  const values = years.map(y => yearTotals[y]);

  const canvas = document.getElementById('div-annual-canvas');
  if (!canvas) return;

  if (divTabChartInst) { divTabChartInst.destroy(); divTabChartInst = null; }

  const labelColor = cssColor('--chart-div-label');
  const gridColor  = cssColor('--chart-div-grid');

  const barLabelPlugin = {
    id: 'divBarLabels',
    afterDatasetsDraw(chart) {
      const { ctx } = chart;
      const meta = chart.getDatasetMeta(0);
      ctx.save();
      ctx.font = '600 11px Inter, system-ui, sans-serif';
      ctx.fillStyle = labelColor;
      ctx.textAlign = 'center';
      meta.data.forEach((bar, i) => {
        const val = chart.data.datasets[0].data[i];
        ctx.fillText(formatAmount(val, chartCurrency), bar.x, bar.y - 6);
      });
      ctx.restore();
    },
  };

  divTabChartInst = new Chart(canvas, {
    type: 'bar',
    data: {
      labels:   years,
      datasets: [{ data: values, backgroundColor: cssColor('--chart-series'), borderRadius: 4 }],
    },
    options: {
      responsive:          true,
      maintainAspectRatio: false,
      layout: { padding: { top: 28 } },
      plugins: {
        legend:  { display: false },
        tooltip: { callbacks: { label: ctx => ' ' + formatAmount(ctx.parsed.y, chartCurrency) } },
      },
      scales: {
        x: { grid: { display: false }, ticks: { color: labelColor, font: { size: 12 } } },
        y: { grid: { color: gridColor }, ticks: { color: labelColor, callback: v => formatAmount(v, chartCurrency) } },
      },
    },
    plugins: [barLabelPlugin],
  });
}

function _renderDivPaymentsTable(filtered, allPayments) {
  const container = document.getElementById('div-payments-container');
  if (!container) return;

  if (!allPayments.length) {
    container.innerHTML =
      '<p class="empty-state-view">No dividend payments recorded yet. Add purchases to your portfolio to start tracking dividends.</p>';
    return;
  }

  const sorted = [...filtered].sort((a, b) => {
    const left = dividendCashDate(a);
    const right = dividendCashDate(b);
    return divTabDateSortDir * (left < right ? 1 : left > right ? -1 : 0);
  });

  const sortIcon = divTabDateSortDir === -1 ? '↓' : '↑';
  const tax = getWithholdingTax();

  const headerHTML =
    `<div class="section-title-row"><h3 class="section-title">Payments</h3></div>`;

  if (!sorted.length) {
    container.innerHTML = headerHTML +
      '<p class="empty-state-view">No payments in the selected period.</p>';
    return;
  }

  let rowsHTML = '';
  if (divTabYearFilter === 'all') {
    let currentYear = null;
    for (const pmt of sorted) {
      const year = dividendCashDate(pmt).slice(0, 4);
      if (year !== currentYear) {
        currentYear = year;
        rowsHTML += `<tr class="div-year-separator-row"><td colspan="7">${esc(year)}</td></tr>`;
      }
      rowsHTML += _divPaymentRowHTML(pmt, tax);
    }
  } else {
    rowsHTML = sorted.map(pmt => _divPaymentRowHTML(pmt, tax)).join('');
  }

  container.innerHTML =
    headerHTML +
    `<div class="table-wrap"><table class="data-table dividends-table">` +
    `<thead><tr>` +
    `<th class="sortable" onclick="toggleDivTabDateSort()">Pay date <span class="sort-indicator active">${sortIcon}</span></th>` +
    `<th>Ticker</th><th>Company</th><th>Shares</th>` +
    `<th>Amount (gross)</th><th>Tax</th><th>Amount (net)</th>` +
    `</tr></thead>` +
    `<tbody>${rowsHTML}</tbody>` +
    `</table></div>`;
  attachTooltipListeners();
}

function _divPaymentRowHTML(pmt, tax) {
  const pay = dividendCashDate(pmt);
  const pending = pmt.status === 'pending';
  const estimated = !!pmt.payDateEstimated;
  const exLabel = pmt.date ? 'Ex-dividend ' + formatDate(pmt.date) : '';
  const tip = estimated
    ? 'Estimated pay date, from the usual gap between the ex-date and the pay date. ' + exLabel
    : exLabel;
  const dateLabel = (estimated ? '~ ' : '') + (pay ? formatDate(pay) : '—');
  const badge = pending ? '<span class="div-badge-pending">Pending</span>' : '';
  return (
    `<tr class="${pending ? 'div-row-pending' : ''}">` +
    `<td class="div-pay-date"${tip ? ` data-tooltip="${esc(tip)}"` : ''}>` +
    `<span class="div-pay-main${estimated ? ' div-pay-estimated' : ''}">${esc(dateLabel)}${badge}</span>` +
    (pmt.date ? `<span class="div-ex-date">Ex ${esc(formatDate(pmt.date))}</span>` : '') +
    `</td>` +
    `<td class="td-ticker-portfolio" onclick="analyzeStock('${esc(pmt.symbol)}')">` +
    `<span class="wl-ticker">${esc(pmt.symbol)}<span class="ticker-goto-icon">↗</span></span></td>` +
    `<td class="td-company">${esc(pmt.companyName)}</td>` +
    `<td>${pmt.shares != null ? Number(pmt.shares).toFixed(4) : '—'}</td>` +
    `<td class="div-money">${formatAmount(pmt.gross, pmt.currency)}</td>` +
    `<td>${tax}%</td>` +
    `<td class="div-money">${formatAmount(pmt.net, pmt.currency)}</td>` +
    `</tr>`
  );
}


// ===== Portfolio Modal =====

function openAddPurchaseModal(prefill) {
  modalSelectedStock = null;
  const search = document.getElementById('modal-search-input');
  search.value = '';
  hideModalSugg();
  document.getElementById('modal-date').value          = new Date().toISOString().split('T')[0];
  document.getElementById('modal-amount').value        = '';
  document.getElementById('modal-exact-shares').value  = '';
  document.getElementById('modal-error').classList.add('hidden');
  document.getElementById('modal-submit-btn').disabled    = false;
  document.getElementById('modal-submit-btn').textContent = 'Add Purchase';
  const symbol = prefill && ledgerSymbolKey(prefill.symbol);
  if (symbol) {
    const companyName = String((prefill && prefill.companyName) || '').trim() || symbol;
    modalSelectedStock = {
      symbol,
      companyName,
      sector: (prefill && prefill.sector) || '',
      industry: (prefill && prefill.industry) || '',
    };
    search.value = companyName && companyName !== symbol ? `${symbol} — ${companyName}` : symbol;
  }
  document.getElementById('modal-overlay').classList.remove('hidden');
  document.getElementById('purchase-modal').classList.remove('hidden');
  if (symbol) document.getElementById('modal-amount').focus();
  else search.focus();
}

function openPurchaseForSymbol(symbol, name) {
  const wanted = ledgerSymbolKey(symbol);
  if (!wanted) return;
  openAddPurchaseModal({ symbol: wanted, companyName: name || wanted });
}

function openPurchaseFromList(symbol) {
  const wanted = ledgerSymbolKey(symbol);
  const item = getWatchlist().find(row => ledgerSymbolKey(row.symbol) === wanted);
  openPurchaseForSymbol(wanted, item && item.name);
}

function openPurchaseFromAnalysis() {
  if (!currentTicker) return;
  openPurchaseForSymbol(currentTicker, currentName || '');
}

function closeAddPurchaseModal() {
  document.getElementById('modal-overlay').classList.add('hidden');
  document.getElementById('purchase-modal').classList.add('hidden');
}

async function submitAddPurchase() {
  const submitBtn = document.getElementById('modal-submit-btn');
  const errorEl   = document.getElementById('modal-error');
  errorEl.classList.add('hidden');

  if (!modalSelectedStock) {
    showModalError('Please search and select a company.');
    return;
  }
  const dateVal        = document.getElementById('modal-date').value;
  const amountVal      = parseFloat(document.getElementById('modal-amount').value);
  const exactSharesRaw = document.getElementById('modal-exact-shares').value.trim();
  const exactShares    = exactSharesRaw !== '' ? parseFloat(exactSharesRaw) : null;

  if (!dateVal) {
    showModalError('Please select a purchase date.');
    return;
  }
  if (!amountVal || amountVal <= 0) {
    showModalError('Please enter a valid amount greater than 0.');
    return;
  }
  if (exactShares !== null && (!exactShares || exactShares <= 0)) {
    showModalError('Exact shares must be greater than 0.');
    return;
  }

  submitBtn.disabled    = true;
  submitBtn.textContent = 'Adding…';

  try {
    const sym = modalSelectedStock.symbol;

    let rawSector   = modalSelectedStock.sector   || '';
    let rawIndustry = modalSelectedStock.industry || '';
    let companyName = modalSelectedStock.companyName || sym;
    let quoteCurrency = '';
    let purchaseDate = dateVal;
    let pricePerShare;
    let shares;
    let exactSharesProvided;

    const takeQuote = (payload) => {
      if (!payload) return;
      rawSector = payload.sector || rawSector;
      rawIndustry = payload.industry || rawIndustry;
      if (payload.companyName && (!companyName || companyName === sym)) companyName = payload.companyName;
      if (payload.currency) quoteCurrency = payload.currency;
    };

    if (exactShares !== null) {
      // User provided exact shares — back-calculate price, skip historical price fetch
      const analyzeRes = await fetch(`/api/analyze/${encodeURIComponent(sym)}`);
      if (analyzeRes.ok) takeQuote(await analyzeRes.json());
      shares             = exactShares;
      pricePerShare      = amountVal / exactShares;
      exactSharesProvided = true;
    } else {
      const [priceRes, analyzeRes] = await Promise.all([
        fetch(`/api/historical-price?symbol=${encodeURIComponent(sym)}&date=${encodeURIComponent(dateVal)}`),
        fetch(`/api/analyze/${encodeURIComponent(sym)}`),
      ]);
      if (!priceRes.ok) throw new Error('Could not fetch price data for that date.');
      const priceData = await priceRes.json();
      if (!priceData.price || priceData.price <= 0) throw new Error('Invalid price received.');
      if (analyzeRes.ok) takeQuote(await analyzeRes.json());
      purchaseDate        = priceData.date || dateVal;
      pricePerShare       = priceData.price;
      shares              = amountVal / priceData.price;
      exactSharesProvided = false;
    }

    const fxBase = getBaseCurrency();
    let fxRate = null;
    if (quoteCurrency) {
      try {
        const rates = await fetchFxRates([quoteCurrency]);
        const rate = Number(rates && rates[quoteCurrency]);
        if (Number.isFinite(rate) && rate > 0) fxRate = rate;
        else {
          const implied = fxForCurrency(quoteCurrency, null, fxBase);
          if (implied != null) fxRate = implied;
        }
      } catch (_) { /* the purchase is kept; cost uses the current rate later */ }
    }

    const purchase = {
      id:                  String(Date.now()),
      symbol:              sym,
      companyName:         companyName,
      sector:              mapSector(rawSector, rawIndustry, sym),
      industry:            rawIndustry,
      date:                purchaseDate,
      amountEUR:           amountVal,
      pricePerShare,
      shares,
      exactSharesProvided,
    };
    if (quoteCurrency) purchase.currency = quoteCurrency;
    if (fxRate != null) {
      purchase.fxRate = fxRate;
      purchase.fxBase = fxBase;
    }

    const portfolio = getPortfolio();
    portfolio.push(purchase);
    savePortfolio(portfolio);

    _dividendsTabCache = null;
    closeAddPurchaseModal();
    if (currentView === 'portfolio') renderPortfolio();
  } catch (e) {
    showModalError(e.message || 'Failed to add purchase. Please try again.');
  } finally {
    submitBtn.disabled    = false;
    submitBtn.textContent = 'Add Purchase';
  }
}

function showModalError(msg) {
  const el = document.getElementById('modal-error');
  el.textContent = msg;
  el.classList.remove('hidden');
}


// ===== Sell Modal =====

let sellTarget = null;

function openSellModal(symbol) {
  const summary = positionSummaries(getPortfolio()).find(c => c.symbol === symbol && !c.closed);
  if (!summary) return;
  sellTarget = summary;
  document.getElementById('sell-company-label').textContent = `${summary.symbol} — ${summary.companyName}`;
  document.getElementById('sell-date').value = new Date().toISOString().split('T')[0];
  document.getElementById('sell-shares').value = String(Math.round(summary.remainingShares * 1e6) / 1e6);
  document.getElementById('sell-hint').textContent =
    `You currently hold ${summary.remainingShares.toFixed(4)} shares. Dividends already received stay in your history; this sale only reduces shares for later payments.`;
  document.getElementById('sell-error').classList.add('hidden');
  document.getElementById('sell-overlay').classList.remove('hidden');
  document.getElementById('sell-modal').classList.remove('hidden');
  document.getElementById('sell-shares').focus();
}

function closeSellModal() {
  sellTarget = null;
  document.getElementById('sell-overlay').classList.add('hidden');
  document.getElementById('sell-modal').classList.add('hidden');
}

function showSellError(msg) {
  const el = document.getElementById('sell-error');
  el.textContent = msg;
  el.classList.remove('hidden');
}

function submitSell() {
  if (!sellTarget) return;
  const errorEl = document.getElementById('sell-error');
  errorEl.classList.add('hidden');

  const dateVal = document.getElementById('sell-date').value;
  const shares = parseFloat(document.getElementById('sell-shares').value);
  if (!dateVal) {
    showSellError('Please select a sale date.');
    return;
  }
  if (!shares || shares <= 0) {
    showSellError('Please enter a number of shares greater than 0.');
    return;
  }

  const existing = getPortfolio().filter(p => ledgerSymbolKey(p.symbol) === ledgerSymbolKey(sellTarget.symbol));
  const candidate = existing.concat([{ type: 'sell', date: dateVal, shares }]);
  if (!holdingsStayNonNegative(candidate)) {
    showSellError('That sale exceeds the shares you held on that date.');
    return;
  }

  const sale = {
    id:          String(Date.now()),
    type:        'sell',
    symbol:      sellTarget.symbol,
    companyName: sellTarget.companyName,
    sector:      sellTarget.sector,
    industry:    sellTarget.industry || '',
    date:        dateVal,
    shares,
  };

  const portfolio = getPortfolio();
  portfolio.push(sale);
  savePortfolio(portfolio);

  _dividendsTabCache = null;
  _dividendsCache = null;
  closeSellModal();
  if (currentView === 'portfolio') renderPortfolio();
  if (currentView === 'dividends') renderDividendsView();
}


// ===== CSV Export =====

function exportCSV(filename, headers, rows) {
  const escape = v => {
    const s = String(v ?? '');
    return (s.includes(',') || s.includes('"') || s.includes('\n'))
      ? `"${s.replace(/"/g, '""')}"`
      : s;
  };
  const lines = [headers, ...rows].map(row => row.map(escape).join(','));
  const blob  = new Blob([lines.join('\n')], { type: 'text/csv' });
  const url   = URL.createObjectURL(blob);
  const a     = document.createElement('a');
  a.href      = url;
  a.download  = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function exportWatchlistCSV() {
  const wl = getWatchlist();
  if (!wl.length) return;
  const today   = new Date().toISOString().split('T')[0];
  const headers = ['Ticker', 'Company', 'Sector', 'Recommendation', 'Reason', 'Yield (%)', 'Yield average (%)', 'P/E', 'P/E average', 'Payout (%)', 'Debt/EBITDA', 'Price/Book', 'Dividend trend', 'Notes'];
  const rows    = wl.map(item => {
    const sector = mapSector(item.sector, item.industry || '', item.symbol);
    const recKey = itemRecommendation(item);
    const rec    = REC_BADGE_CFG[recKey]?.label || recKey || '';
    const scored = item.hasScoreInputs === true ? scoreMetrics(Object.assign(inputsFromItem(item), getScoreSettings())) : null;
    const trend  = item.dividendTrend ? (TREND_CFG[item.dividendTrend]?.label || item.dividendTrend) : '';
    return [
      item.symbol,
      item.name || '',
      sector,
      rec,
      scored ? scored.reason : '',
      item.divYield != null ? Number(item.divYield).toFixed(2) : '',
      scored && scored.yieldAverage != null ? Number(scored.yieldAverage).toFixed(2) : '',
      item.per != null ? Number(item.per).toFixed(1) : '',
      scored && scored.peAverage != null ? Number(scored.peAverage).toFixed(1) : '',
      item.payoutRatio != null ? Number(item.payoutRatio).toFixed(1) : '',
      item.debtToEbitda != null ? Number(item.debtToEbitda).toFixed(2) : '',
      item.priceToBook != null ? Number(item.priceToBook).toFixed(2) : '',
      trend,
      item.notes || '',
    ];
  });
  exportCSV(`dividend_lens_watchlist_${today}.csv`, headers, rows);
}

function exportPurchasesCSV() {
  const portfolio = getPortfolio();
  if (!portfolio.length) return;
  const today   = new Date().toISOString().split('T')[0];
  const headers = ['Date', 'Ticker', 'Company', 'Sector', 'Amount', 'Price/Share', 'Shares'];
  const sorted  = [...portfolio].sort((a, b) =>
    purchaseDateSortDir * (a.date < b.date ? 1 : a.date > b.date ? -1 : 0)
  );
  const rows = sorted.map(p => [
    p.date,
    p.symbol,
    p.companyName,
    p.sector,
    isSale(p) || p.amountEUR == null ? '' : Number(p.amountEUR).toFixed(2),
    isSale(p) || p.pricePerShare == null ? '' : Number(p.pricePerShare).toFixed(4),
    (isSale(p) ? -Number(p.shares) : Number(p.shares)).toFixed(2),
  ]);
  exportCSV(`dividend_lens_purchases_${today}.csv`, headers, rows);
}

function exportSummaryCSV() {
  const open = positionSummaries(getPortfolio()).filter(c => !c.closed);
  if (!open.length) return;
  const today   = new Date().toISOString().split('T')[0];
  const headers = ['Ticker', 'Company', 'Sector', 'Total Invested', 'Purchases', 'Avg Price/Share', 'Total Shares'];
  const sorted  = [...open].sort((a, b) => b.remainingCost - a.remainingCost);
  const rows    = sorted.map(c => [
    c.symbol,
    c.companyName,
    c.sector,
    c.costKnown ? c.remainingCost.toFixed(2) : '',
    String(c.purchases),
    c.costKnown ? c.avgPrice.toFixed(4) : '',
    c.remainingShares.toFixed(2),
  ]);
  exportCSV(`dividend_lens_summary_${today}.csv`, headers, rows);
}


// ===== Portfolio income =====

let holdingQuotes = {};
let holdingFx = {};
let fxCache = { quote: '', rates: {}, missing: [] };
let fxInflight = null;
let portfolioIncomeLoaded = false;
let portfolioIncomeLoading = false;
let portfolioIncomeToken = 0;
let portfolioIncomeFailed = [];
let portfolioIncomeFxMissing = [];
let portfolioIncomeNetworkError = false;

function openLedgerHoldings() {
  return holdingsFromLedger(getPortfolio());
}

function portfolioIncomeNeedsFetch() {
  if (portfolioIncomeLoading) return false;
  const symbols = openLedgerHoldings().map(row => row.symbol);
  if (!symbols.length) return false;
  if (!portfolioIncomeLoaded) return true;
  const known = new Set(Object.keys(holdingQuotes).concat(portfolioIncomeFailed));
  return symbols.some(symbol => !known.has(symbol));
}

function setPortfolioIncomeStatus(text) {
  const el = document.getElementById('portfolio-income-status');
  if (el) el.textContent = text || '';
}

function renderPortfolioIncomeStatus(holdings) {
  if (portfolioIncomeNetworkError) {
    setPortfolioIncomeStatus('Could not refresh prices. Saved purchases are unchanged, and missing figures show as n/a.');
    return;
  }
  const held = new Set(holdings.map(row => row.symbol));
  const failed = portfolioIncomeFailed.filter(symbol => held.has(symbol));
  const notes = [];
  if (failed.length) {
    const noun = failed.length === 1 ? 'ticker' : 'tickers';
    notes.push(failed.length + ' ' + noun + ' could not be refreshed (' + failed.join(', ') + ').');
  }
  if (portfolioIncomeFxMissing.length && held.size) {
    notes.push('No AUD rate for ' + portfolioIncomeFxMissing.join(', ') + '.');
  }
  if (notes.length) notes.push('Missing figures show as n/a.');
  setPortfolioIncomeStatus(notes.join(' '));
}

function renderPortfolioIncome() {
  const summary = document.getElementById('portfolio-income-summary');
  const table = document.getElementById('portfolio-income-table');
  const calendar = document.getElementById('portfolio-calendar');
  if (!summary || !table || !calendar) return;
  const portfolio = getPortfolio();
  const holdings = holdingsFromLedger(portfolio);
  const show = holdings.length > 0;
  const title = document.getElementById('portfolio-income-title');
  const intro = document.getElementById('portfolio-income-note');
  const calendarTitle = document.getElementById('portfolio-calendar-title');
  const calendarNote = document.getElementById('portfolio-calendar-note');
  if (title) title.style.display = show ? '' : 'none';
  if (intro) intro.style.display = show ? '' : 'none';
  if (calendarTitle) calendarTitle.style.display = show ? '' : 'none';
  if (calendarNote) calendarNote.style.display = show ? '' : 'none';
  if (!show) {
    summary.innerHTML = '';
    table.innerHTML = portfolio.length ? holdingsTableHTML({ rows: [], totals: { holdingCount: 0 } }) : '';
    calendar.innerHTML = '';
    setPortfolioIncomeStatus('');
    return;
  }
  const transactions = {};
  for (const row of portfolio) {
    const symbol = ledgerSymbolKey(row && row.symbol);
    if (!symbol) continue;
    if (!transactions[symbol]) transactions[symbol] = [];
    transactions[symbol].push(row);
  }
  const held = holdings.map(row => Object.assign({}, row, {
    transactions: transactions[row.symbol] || [],
  }));
  const model = portfolioSnapshot(held, holdingQuotes, holdingFx, getWithholdingTax(), undefined, getBaseCurrency());
  summary.innerHTML = holdingsSummaryHTML(model);
  table.innerHTML = holdingsTableHTML(model);
  calendar.innerHTML = calendarHTML(model);
  renderPortfolioIncomeStatus(holdings);
}

function renderMigrationNotice() {
  const el = document.getElementById('portfolio-migration-notice');
  if (!el) return;
  const conflicts = readMigrationNotice(localStorage);
  if (!conflicts.length) {
    el.classList.add('hidden');
    el.innerHTML = '';
    return;
  }
  const lines = conflicts.map(row =>
    row.symbol + ': ledger ' + formatShares(row.ledgerShares) + ' shares, My Portfolio had ' + formatShares(row.holdingShares)
  );
  el.classList.remove('hidden');
  el.innerHTML =
    '<p>Some holdings from My Portfolio were not imported because the ledger already has a different number of shares. The ledger was kept. ' +
    esc(lines.join('. ')) + '.</p>' +
    '<button type="button" class="wl-refresh-btn" onclick="dismissPortfolioMigrationNotice()">Dismiss</button>';
}

function dismissPortfolioMigrationNotice() {
  dismissMigrationNotice(localStorage);
  renderMigrationNotice();
}

function rememberQuotedNames(quotes) {
  const portfolio = getPortfolio();
  let changed = false;
  for (const row of portfolio) {
    if (isSale(row) || !row.imported) continue;
    const quote = quotes[ledgerSymbolKey(row.symbol)];
    if (!quote) continue;
    const name = quote.companyName && String(quote.companyName).trim();
    if (name && (!row.companyName || row.companyName === row.symbol)) {
      row.companyName = name.slice(0, 120);
      changed = true;
    }
    if ((!row.sector || row.sector === 'Other') && quote.sector) {
      const mapped = mapSector(quote.sector, quote.industry || '', row.symbol);
      if (mapped && mapped !== row.sector) {
        row.sector = mapped;
        row.industry = quote.industry || row.industry || '';
        changed = true;
      }
    }
  }
  if (changed) savePortfolio(portfolio);
  return changed;
}

async function refreshPortfolioIncome(force) {
  const holdings = openLedgerHoldings();
  if (!holdings.length) {
    portfolioIncomeToken += 1;
    holdingQuotes = {};
    holdingFx = {};
    portfolioIncomeFailed = [];
    portfolioIncomeFxMissing = [];
    portfolioIncomeNetworkError = false;
    portfolioIncomeLoaded = true;
    portfolioIncomeLoading = false;
    const updated = document.getElementById('portfolio-updated');
    if (updated) updated.textContent = '';
    setPortfolioIncomeStatus('');
    renderPortfolioIncome();
    return;
  }
  if (!force && portfolioIncomeLoaded) {
    const known = new Set(Object.keys(holdingQuotes).concat(portfolioIncomeFailed));
    if (holdings.every(row => known.has(row.symbol))) return;
  }
  const token = ++portfolioIncomeToken;
  portfolioIncomeLoading = true;
  const btn = document.getElementById('portfolio-refresh-btn');
  if (btn) {
    btn.disabled = true;
    btn.textContent = '↻ Refreshing…';
  }
  setPortfolioIncomeStatus('');
  const started = performance.now();
  const failed = [];
  const quotes = {};
  let fxMissing = [];
  try {
    const res = await fetch('/api/watchlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({
        symbols: holdings.map(row => row.symbol),
      }, scoreSettingsPayload())),
    });
    if (!res.ok || !res.body) throw new Error('bad response');
    await readNdjson(res.body, item => {
      const symbol = ledgerSymbolKey((item && item.data && item.data.ticker) || (item && item.symbol) || '');
      if (item && item.ok && item.data && symbol) quotes[symbol] = item.data;
      else if (symbol) failed.push(symbol);
    });
    const currencies = [];
    const seen = new Set();
    for (const quote of Object.values(quotes)) {
      const currency = quote.incomePlan && quote.incomePlan.currency;
      if (currency && !seen.has(currency)) {
        seen.add(currency);
        currencies.push(currency);
      }
    }
    let rates = {};
    if (currencies.length) {
      const fxRes = await fetch('/api/fx?currencies=' + encodeURIComponent(currencies.join(',')) + '&quote=' + encodeURIComponent(getBaseCurrency()));
      if (!fxRes.ok) throw new Error('fx');
      const payload = await fxRes.json();
      rates = payload && payload.rates ? payload.rates : {};
      fxMissing = payload && Array.isArray(payload.missing) ? payload.missing : [];
    }
    if (token !== portfolioIncomeToken) return;
    holdingQuotes = quotes;
    holdingFx = rates;
    portfolioIncomeFailed = failed;
    portfolioIncomeFxMissing = fxMissing;
    portfolioIncomeNetworkError = false;
    portfolioIncomeLoaded = true;
    rememberQuotedNames(quotes);
    const seconds = ((performance.now() - started) / 1000).toFixed(1);
    const updated = document.getElementById('portfolio-updated');
    if (updated) updated.textContent = 'Updated in ' + seconds + 's';
  } catch (err) {
    if (token !== portfolioIncomeToken) return;
    portfolioIncomeNetworkError = true;
  }
  if (token !== portfolioIncomeToken) return;
  portfolioIncomeLoading = false;
  if (btn) {
    btn.disabled = false;
    btn.textContent = '↻ Refresh';
  }
  paintPortfolioPositions();
}


// ===== Tooltip =====

const globalTooltip = document.createElement('div');
globalTooltip.id = 'global-tooltip';
document.body.appendChild(globalTooltip);

function positionTooltip(icon) {
  globalTooltip.textContent = icon.dataset.tooltip || '';
  globalTooltip.style.opacity = '1';
  const ir  = icon.getBoundingClientRect();
  const tw  = globalTooltip.offsetWidth;
  const th  = globalTooltip.offsetHeight;
  const pad = 8;
  let top  = ir.top - th - pad;
  let left = ir.left - tw + ir.width;
  if (top < pad) top = ir.bottom + pad;
  if (left < pad) left = pad;
  if (left + tw > window.innerWidth - pad) left = window.innerWidth - tw - pad;
  globalTooltip.style.top  = top  + 'px';
  globalTooltip.style.left = left + 'px';
}

function hideGlobalTooltip() {
  globalTooltip.style.opacity = '0';
  document.querySelectorAll('[data-tip-open="1"]').forEach(el => { delete el.dataset.tipOpen; });
}

function attachTooltipListeners() {
  document.querySelectorAll('[data-tooltip]').forEach(icon => {
    if (icon.dataset.tipBound === '1') return;
    icon.dataset.tipBound = '1';
    icon.addEventListener('mouseenter', () => positionTooltip(icon));
    icon.addEventListener('mouseleave', () => hideGlobalTooltip());
    // Hover is unavailable on a phone. A tap opens the same tip, which is
    // how the trailing yield stays readable in the watchlist.
    if (icon.classList.contains('rec-change')) return;
    icon.addEventListener('click', (event) => {
      event.stopPropagation();
      if (icon.dataset.tipOpen === '1') {
        hideGlobalTooltip();
        return;
      }
      hideGlobalTooltip();
      icon.dataset.tipOpen = '1';
      positionTooltip(icon);
    });
  });
}


// ===== Utility =====

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}


// ===== Init =====

const debouncedSearch      = debounce(searchStocks,      400);
const debouncedNavSearch   = debounce(searchNavStocks,   400);
const debouncedModalSearch = debounce(searchModalStocks, 400);

document.getElementById('search-input').addEventListener('input', e => {
  const token = ++homeSearchToken;
  debouncedSearch(e.target.value, token);
});
document.getElementById('search-input').addEventListener('keydown', e => {
  if (e.key === 'Enter') { const v = e.target.value.trim(); if (v) { hideSugg(); analyzeStock(v); } }
});

document.getElementById('nav-search-input').addEventListener('input', e => {
  const token = ++navSearchToken;
  debouncedNavSearch(e.target.value, token);
});
document.getElementById('nav-search-input').addEventListener('keydown', e => {
  if (e.key === 'Enter') { const v = e.target.value.trim(); if (v) { hideNavSugg(); analyzeStock(v); } }
});

document.getElementById('modal-search-input').addEventListener('input', e => {
  modalSelectedStock = null;
  debouncedModalSearch(e.target.value);
});
document.getElementById('modal-search-input').addEventListener('keydown', e => {
  if (e.key === 'Escape') closeAddPurchaseModal();
});

document.addEventListener('click', e => {
  if (!e.target.closest('.home-pill')         && !e.target.closest('#suggestions'))       hideSugg();
  if (!e.target.closest('.nav-pill-wrap')     && !e.target.closest('#nav-suggestions'))   hideNavSugg();
  if (!e.target.closest('.modal-search-wrap') && !e.target.closest('#modal-suggestions')) hideModalSugg();
  if (!e.target.closest('#settings-btn')      && !e.target.closest('#settings-panel'))    closeSettings();
  if (!e.target.closest('[data-tooltip]')) hideGlobalTooltip();
});

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    closeAddPurchaseModal();
    closeSellModal();
  }
});

initSettings();
attachTooltipListeners();
populateWlSectorFilter();
syncRecHistory();
updateWlBadge();
migrateHoldingsIntoLedger(localStorage, { today: new Date().toISOString().slice(0, 10) });
migratePortfolioSectors();
