// Recommendation scoring shared by the analysis card and the watchlist.
// Mirrors score_metrics in main.py. The Python tests load this file in Node
// and check the two sides agree.
//
// The label comes only from the dividend yield and the P/E, each compared
// with this company's own history, plus a pass/fail dividend-cut filter.
// Debt, book value, payout and the cash-flow payout are still scored for
// the details section. They do not change the label.
//
// Compare the figures the page prints: yield to 2 decimals and P/E to 1
// decimal. The band edges are rounded the same way and the boundary counts.

const DEFAULT_YIELD_FLOOR = 4;
const DEFAULT_GROWER_FLOOR = 3;
const DEFAULT_BAND_PERCENT = 10;
const DEFAULT_AVERAGE_YEARS = 10;
const DEFAULT_CUT_LOOKBACK_YEARS = 5;
const MIN_PE_HISTORY_YEARS = 3;
const HISTORY_SAMPLE_DECIMALS = 4;
const YIELD_DISPLAY_DECIMALS = 2;
const PER_DISPLAY_DECIMALS = 1;

const FCF_PAYOUT_WARNING_PERCENT = 100;

function sectorProfile(sector, industry) {
  const sec = String(sector || '').toLowerCase();
  const ind = String(industry || '').toLowerCase();
  if (sec.includes('real estate') || ind.includes('reit')) return 'reit';
  if (['bank', 'savings', 'mortgage', 'credit'].some(k => ind.includes(k))) return 'bank';
  if (sec.includes('utilities')) return 'utility';
  if (sec.includes('energy') || ['oil', 'gas', 'petroleum'].some(k => ind.includes(k))) return 'oil';
  if (sec.includes('technology')) return 'tech';
  if (isHoldingIndustry(ind)) return 'holding';
  return 'default';
}

function isHoldingIndustry(ind) {
  if (ind.includes('conglomerate') || ind.includes('holding')) return true;
  return ['diversified', 'diversified financials', 'diversified financial services'].includes(ind.trim());
}

function finiteNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

function isOperatingInsurer(industry) {
  const ind = String(industry || '').toLowerCase();
  return ind.includes('insurance') && !ind.includes('broker');
}

function ratiosExcludedFromScore(sector, industry) {
  const profile = sectorProfile(sector, industry);
  if (profile === 'bank' || isOperatingInsurer(industry)) {
    return ['debtToEbitda', 'priceToBook'];
  }
  return [];
}

function cashPayoutBasis(sector, industry) {
  const profile = sectorProfile(sector, industry);
  if (profile === 'bank') return 'skipped';
  if (profile === 'reit') return 'ffo';
  if (isOperatingInsurer(industry)) return 'skipped';
  return 'fcf';
}

function sustainabilityFacts(input) {
  const src = input || {};
  const basis = cashPayoutBasis(src.sector, src.industry);
  const payout = finiteNumber(src.fcfPayout);
  const cut = src.dividendCutRecent === true || src.dividendCut === true;
  const fcfApplies = basis !== 'skipped';
  const fcfDeficit = fcfApplies && src.fcfDeficit === true;
  const fcfHigh = fcfApplies && !fcfDeficit && payout != null && payout > FCF_PAYOUT_WARNING_PERCENT;
  return {
    basis,
    warning: cut || fcfDeficit || fcfHigh,
    fcfDeficit,
    fcfHigh,
    dividendCut: cut,
    fcfPayout: payout,
  };
}

// Same rounding as the cards: JavaScript Number.toFixed.
function displayedNumber(value, digits) {
  const n = finiteNumber(value);
  if (n == null) return null;
  const parsed = Number(n.toFixed(digits));
  return Number.isFinite(parsed) ? parsed : null;
}

function clampNumber(value, fallback, low, high) {
  const n = finiteNumber(value);
  if (n == null) return fallback;
  return Math.min(high, Math.max(low, n));
}

function clampInt(value, fallback, low, high) {
  const n = finiteNumber(value);
  if (n == null) return fallback;
  return Math.min(high, Math.max(low, Math.round(n)));
}

function normalizeScoreSettings(input) {
  const src = input && typeof input === 'object' ? input : { yieldFloor: input };
  const floor = src.yieldFloor != null ? src.yieldFloor : src.minYield;
  return {
    yieldFloor: clampNumber(floor, DEFAULT_YIELD_FLOOR, 0, 20),
    growerFloor: clampNumber(src.growerFloor, DEFAULT_GROWER_FLOOR, 0, 20),
    bandPercent: clampNumber(src.bandPercent, DEFAULT_BAND_PERCENT, 1, 50),
    averageYears: clampInt(src.averageYears, DEFAULT_AVERAGE_YEARS, 3, 10),
    cutLookbackYears: clampInt(src.cutLookbackYears, DEFAULT_CUT_LOOKBACK_YEARS, 1, 15),
  };
}

function parseDay(value) {
  if (value == null || value === '') return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value).slice(0, 10));
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const ms = Date.UTC(year, month - 1, day);
  const date = new Date(ms);
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    return null;
  }
  return ms;
}

function formatDay(ms) {
  const date = new Date(ms);
  const month = String(date.getUTCMonth() + 1).padStart(2, '0');
  const day = String(date.getUTCDate()).padStart(2, '0');
  return date.getUTCFullYear() + '-' + month + '-' + day;
}

function addYears(ms, years) {
  const date = new Date(ms);
  const month = date.getUTCMonth();
  const day = date.getUTCDate();
  const year = date.getUTCFullYear() + years;
  const trial = new Date(Date.UTC(year, month, day));
  if (trial.getUTCMonth() !== month) return Date.UTC(year, 1, 28);
  return trial.getTime();
}

function addDays(ms, days) {
  return ms + days * 86400000;
}

function nextMonth(ms) {
  const date = new Date(ms);
  return Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 1);
}

function rowDayAndNumber(row, numberKey) {
  if (!row) return [null, null];
  if (typeof row === 'object' && !Array.isArray(row)) {
    let number = row[numberKey];
    if (number == null && numberKey === 'close') number = row.price;
    if (number == null && numberKey === 'yield') number = row.value;
    return [parseDay(row.date), finiteNumber(number)];
  }
  return [parseDay(row[0]), finiteNumber(row[1])];
}

function historicalYieldSamples(priceRows, dividendRows, asOf, years) {
  const end = parseDay(asOf);
  if (end == null) return [];
  const span = years == null ? 10 : years;
  const start = addYears(end, -span);
  const byMonth = {};
  for (const row of priceRows || []) {
    const [day, price] = rowDayAndNumber(row, 'close');
    if (day == null || price == null || price <= 0 || day > end) continue;
    const date = new Date(day);
    const key = date.getUTCFullYear() + '-' + date.getUTCMonth();
    const previous = byMonth[key];
    if (!previous || day >= previous[0]) byMonth[key] = [day, price];
  }
  const payments = [];
  for (const row of dividendRows || []) {
    const [day, amount] = rowDayAndNumber(row, 'amount');
    if (day == null || amount == null || amount <= 0 || day > end) continue;
    payments.push([day, amount]);
  }
  payments.sort((a, b) => a[0] - b[0]);

  const samples = [];
  const startDate = new Date(start);
  let cursor = Date.UTC(startDate.getUTCFullYear(), startDate.getUTCMonth(), 1);
  const endDate = new Date(end);
  const endMonth = Date.UTC(endDate.getUTCFullYear(), endDate.getUTCMonth(), 1);
  while (cursor <= endMonth) {
    const date = new Date(cursor);
    const point = byMonth[date.getUTCFullYear() + '-' + date.getUTCMonth()];
    if (point && point[0] >= start && point[0] <= end) {
      const day = point[0];
      const price = point[1];
      const windowStart = addDays(day, -365);
      let total = 0;
      for (const payment of payments) {
        if (payment[0] > windowStart && payment[0] <= day) total += payment[1];
      }
      const yld = displayedNumber((total / price) * 100, HISTORY_SAMPLE_DECIMALS);
      if (yld != null) samples.push({ date: formatDay(day), yield: yld });
    }
    cursor = nextMonth(cursor);
  }
  return samples;
}

function historicalPePoints(priceRows, epsRows, asOf, years) {
  const end = parseDay(asOf);
  if (end == null) return [];
  const span = years == null ? 10 : years;
  const start = addYears(end, -span);
  const prices = [];
  for (const row of priceRows || []) {
    const [day, price] = rowDayAndNumber(row, 'close');
    if (day == null || price == null || price <= 0 || day > end) continue;
    prices.push([day, price]);
  }
  prices.sort((a, b) => a[0] - b[0]);
  const points = [];
  for (const row of epsRows || []) {
    const [day, eps] = rowDayAndNumber(row, 'eps');
    if (day == null || eps == null || eps <= 0 || day < start || day > end) continue;
    let price = null;
    for (const point of prices) {
      if (point[0] <= day) price = point[1];
      else break;
    }
    if (price == null) continue;
    const pe = displayedNumber(price / eps, HISTORY_SAMPLE_DECIMALS);
    if (pe == null || pe <= 0) continue;
    points.push({ date: formatDay(day), pe: pe });
  }
  return points;
}

function averageYieldSamples(samples, asOf, years) {
  const end = parseDay(asOf);
  if (end == null) return { average: null, monthsUsed: 0 };
  const span = years == null ? DEFAULT_AVERAGE_YEARS : years;
  const start = addYears(end, -span);
  const kept = [];
  for (const sample of samples || []) {
    const [day, value] = rowDayAndNumber(sample, 'yield');
    if (day == null || value == null || day < start || day > end) continue;
    kept.push(value);
  }
  if (!kept.length) return { average: null, monthsUsed: 0 };
  return {
    average: displayedNumber(medianOf(kept), HISTORY_SAMPLE_DECIMALS),
    monthsUsed: kept.length,
  };
}

function medianOf(values) {
  const ordered = values.slice().sort((a, b) => a - b);
  const mid = Math.floor(ordered.length / 2);
  if (ordered.length % 2 === 1) return ordered[mid];
  return (ordered[mid - 1] + ordered[mid]) / 2;
}

function averagePePoints(points, asOf, years) {
  const end = parseDay(asOf);
  if (end == null) return { average: null, yearsUsed: 0 };
  const span = years == null ? DEFAULT_AVERAGE_YEARS : years;
  const start = addYears(end, -span);
  const byYear = {};
  for (const point of points || []) {
    const [day, value] = rowDayAndNumber(point, 'pe');
    if (day == null || value == null || value <= 0 || day < start || day > end) continue;
    const year = new Date(day).getUTCFullYear();
    const previous = byYear[year];
    if (!previous || day >= previous[0]) byYear[year] = [day, value];
  }
  const values = Object.keys(byYear).map(year => byYear[year][1]);
  if (!values.length) return { average: null, yearsUsed: 0 };
  return {
    average: displayedNumber(medianOf(values), HISTORY_SAMPLE_DECIMALS),
    yearsUsed: values.length,
  };
}

function bandState(current, average, higherIsBetter, digits, bandPercent) {
  const shown = displayedNumber(current, digits);
  const base = displayedNumber(average, digits);
  if (shown == null || base == null || base <= 0) return null;
  const band = Math.abs(Number(bandPercent)) / 100;
  const high = displayedNumber(base * (1 + band), digits);
  const low = displayedNumber(base * (1 - band), digits);
  if (high == null || low == null) return null;
  if (higherIsBetter) {
    if (shown >= high) return 'better';
    if (shown <= low) return 'worse';
    return 'near';
  }
  if (shown <= low) return 'better';
  if (shown >= high) return 'worse';
  return 'near';
}

function formatFloorPercent(value) {
  const shown = displayedNumber(value, YIELD_DISPLAY_DECIMALS);
  if (shown == null) return '4';
  if (shown === Math.trunc(shown)) return String(Math.trunc(shown));
  return shown.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
}

function newestCutYear(cutYears, lookback, asOf) {
  const end = parseDay(asOf);
  if (end == null) return null;
  const latest = new Date(end).getUTCFullYear() - 1;
  const oldest = latest - Number(lookback) + 1;
  const hits = [];
  for (const year of cutYears || []) {
    const value = finiteNumber(year);
    if (value == null) continue;
    const whole = Math.trunc(value);
    if (whole >= oldest && whole <= latest) hits.push(whole);
  }
  if (!hits.length) return null;
  return Math.max.apply(null, hits);
}

function yieldComparisonLine(current, average, state, years, short, pays) {
  if (!pays) return 'Yield — · no dividend';
  const shown = displayedNumber(current, YIELD_DISPLAY_DECIMALS);
  const text = shown == null ? '—' : shown.toFixed(2) + '%';
  if (short || average == null) return 'Yield ' + text + ' · not enough history (' + state + ')';
  const avg = displayedNumber(average, YIELD_DISPLAY_DECIMALS);
  const avgText = avg == null ? '—' : avg.toFixed(2) + '%';
  return 'Yield ' + text + ' · ' + years + 'y median ' + avgText + ' (' + state + ')';
}

function peComparisonLine(current, average, state, years, yearsUsed, epsStatus) {
  if (epsStatus === 'negative') return 'P/E n/a · earnings are negative (worse)';
  if ((epsStatus !== 'ok' && epsStatus !== 'adjusted') || current == null) return 'P/E n/a · not available (worse)';
  const shown = displayedNumber(current, PER_DISPLAY_DECIMALS);
  if (yearsUsed == null || Number(yearsUsed) < MIN_PE_HISTORY_YEARS || average == null) {
    return 'P/E ' + shown.toFixed(1) + ' · not enough history (near)';
  }
  const avg = displayedNumber(average, PER_DISPLAY_DECIMALS);
  return 'P/E ' + shown.toFixed(1) + ' · ' + years + 'y median ' + avg.toFixed(1) + ' (' + state + ')';
}

function valuationReason(yieldState, peState, epsStatus, peShort) {
  if (yieldState === 'better' && peState === 'better') return 'Yield above its median and P/E below it';
  if (yieldState === 'better' && peState === 'near' && !peShort) return 'Yield above its median';
  if (yieldState === 'near' && peState === 'better') return 'P/E below its median';
  if (yieldState === 'better' && peState === 'worse' && epsStatus === 'negative') {
    return 'Yield above its median but earnings are negative';
  }
  if (yieldState === 'better' && peState === 'worse' && epsStatus === 'missing') {
    return 'Yield above its median but P/E is unavailable';
  }
  if (yieldState === 'better' && peState === 'worse') return 'Yield above its median but P/E above it';
  if (yieldState === 'worse' && peState === 'better') return 'P/E below its median but yield below it';
  if (yieldState === 'near' && peState === 'near' && peShort) return 'Yield near its median and P/E not enough history';
  if (yieldState === 'near' && peState === 'near') return 'Yield and P/E are near their medians';
  if (yieldState === 'better' && peShort) return 'Yield above its median';
  if (yieldState === 'worse' && peShort) return 'Yield below its median';
  if (yieldState === 'worse' && peState === 'near' && !peShort && epsStatus === 'ok') return 'Yield below its median';
  if (yieldState === 'near' && peState === 'worse' && epsStatus === 'negative') return 'Earnings are negative';
  if (yieldState === 'near' && peState === 'worse' && epsStatus === 'missing') return 'P/E is unavailable';
  if (yieldState === 'near' && peState === 'worse') return 'P/E above its median';
  if (yieldState === 'worse' && peState === 'worse' && epsStatus === 'negative') {
    return 'Yield below its median and earnings are negative';
  }
  if (yieldState === 'worse' && peState === 'worse' && epsStatus === 'missing') {
    return 'Yield below its median and P/E is unavailable';
  }
  if (yieldState === 'worse' && peState === 'worse') return 'Yield below its median and P/E above it';
  if (yieldState === 'worse' && epsStatus === 'negative') return 'Yield below its median and earnings are negative';
  if (yieldState === 'worse' && epsStatus === 'missing') return 'Yield below its median and P/E is unavailable';
  return 'Yield and P/E are mixed versus their medians';
}

function scoreMetrics(input) {
  const src = input || {};
  const settings = normalizeScoreSettings(src);
  const asOf = src.asOf || src.as_of || todayISO();
  let per = finiteNumber(src.per);
  let epsStatus = src.epsStatus || src.eps_status || null;
  if (per != null && per <= 0) {
    if (!epsStatus) epsStatus = 'negative';
    per = null;
  }
  if (epsStatus !== 'ok' && epsStatus !== 'adjusted' && epsStatus !== 'negative' && epsStatus !== 'missing') {
    epsStatus = per == null ? 'missing' : 'ok';
  }
  if ((epsStatus === 'ok' || epsStatus === 'adjusted') && per == null) epsStatus = 'missing';

  let yieldAverage = finiteNumber(src.yieldAverage != null ? src.yieldAverage : src.yield_average);
  let peAverage = finiteNumber(src.peAverage != null ? src.peAverage : src.pe_average);
  let peYearsUsed = src.peYearsUsed != null ? src.peYearsUsed : src.pe_years_used;
  const yieldSamples = src.yieldSamples != null ? src.yieldSamples : src.yield_samples;
  const pePoints = src.pePoints != null ? src.pePoints : src.pe_points;
  if (Array.isArray(yieldSamples)) {
    const averaged = averageYieldSamples(yieldSamples, asOf, settings.averageYears);
    yieldAverage = averaged.average;
  }
  if (Array.isArray(pePoints)) {
    const averaged = averagePePoints(pePoints, asOf, settings.averageYears);
    peAverage = averaged.average;
    peYearsUsed = averaged.yearsUsed;
  }

  const dividendYield = finiteNumber(src.dividendYield);
  const shownYield = displayedNumber(dividendYield, YIELD_DISPLAY_DECIMALS);
  const pays = shownYield != null && shownYield > 0;

  let cutYears = src.dividendCutYears != null ? src.dividendCutYears : src.dividend_cut_years;
  if (cutYears != null && !Array.isArray(cutYears)) cutYears = [cutYears];
  let dividendCut = src.dividendCutRecent === true || src.dividendCut === true || src.dividend_cut === true;
  let dividendCutYear = src.dividendCutYear != null ? src.dividendCutYear : src.dividend_cut_year;
  if (cutYears != null) {
    dividendCutYear = newestCutYear(cutYears, settings.cutLookbackYears, asOf);
    dividendCut = dividendCutYear != null;
  }

  let yieldShort = false;
  let yieldState;
  if (!pays) yieldState = 'none';
  else if (yieldAverage == null || (displayedNumber(yieldAverage, YIELD_DISPLAY_DECIMALS) || 0) <= 0) {
    yieldState = 'near';
    yieldShort = true;
  } else {
    yieldState = bandState(dividendYield, yieldAverage, true, YIELD_DISPLAY_DECIMALS, settings.bandPercent) || 'near';
  }

  let peShort = false;
  let peState;
  if (epsStatus === 'negative' || epsStatus === 'missing') peState = 'worse';
  else if (peYearsUsed == null || Number(peYearsUsed) < MIN_PE_HISTORY_YEARS || peAverage == null) {
    peState = 'near';
    peShort = true;
  } else {
    peState = bandState(per, peAverage, false, PER_DISPLAY_DECIMALS, settings.bandPercent) || 'near';
  }

  let raised = finiteNumber(src.yearsDividendRaised != null ? src.yearsDividendRaised : src.years_raised);
  raised = raised == null ? 0 : Math.max(0, Math.trunc(raised));

  let overall;
  let reason;
  if (!pays) {
    overall = 'avoid_no_dividends';
    reason = 'Does not pay a dividend';
  } else if (dividendCut) {
    overall = 'fails_filter';
    reason = dividendCutYear ? 'Cut its dividend in ' + Math.trunc(Number(dividendCutYear)) : 'Cut its dividend';
  } else {
    const bothBetter = yieldState === 'better' && peState === 'better';
    const anyBetter = yieldState === 'better' || peState === 'better';
    const anyWorse = yieldState === 'worse' || peState === 'worse';
    const shownFloor = displayedNumber(settings.yieldFloor, YIELD_DISPLAY_DECIMALS);
    const shownGrower = displayedNumber(settings.growerFloor, YIELD_DISPLAY_DECIMALS);
    const meetsFloor = shownYield != null && shownFloor != null && shownYield >= shownFloor;
    const meetsGrower = shownYield != null && shownGrower != null && shownYield >= shownGrower && raised >= settings.averageYears;
    const wouldBuy = anyBetter && !anyWorse;
    if (bothBetter && meetsFloor) overall = 'strong_buy';
    else if (wouldBuy && (meetsFloor || meetsGrower)) overall = 'buy';
    else if (anyWorse && !anyBetter) overall = 'avoid_overvalued';
    else overall = 'neutral';
    if (overall === 'neutral' && wouldBuy && !(meetsFloor || meetsGrower)) {
      reason = 'Yield below ' + formatFloorPercent(settings.yieldFloor) + '%';
    } else {
      reason = valuationReason(yieldState, peState, epsStatus, peShort);
    }
  }

  const profile = sectorProfile(src.sector, src.industry);
  const debtToEbitda = finiteNumber(src.debtToEbitda);
  const priceToBook = finiteNumber(src.priceToBook);
  const payoutPercent = finiteNumber(src.payoutRatio);

  let debtScore;
  if (debtToEbitda == null) debtScore = 'unavailable';
  else if (profile === 'utility') debtScore = debtToEbitda < 4 ? 'safe' : (debtToEbitda <= 5 ? 'moderate' : 'high');
  else debtScore = debtToEbitda < 3 ? 'safe' : (debtToEbitda <= 4 ? 'moderate' : 'high');

  let bookScore;
  if (profile === 'holding') bookScore = 'not_applicable';
  else if (priceToBook == null) bookScore = 'unavailable';
  else if (profile === 'bank') bookScore = priceToBook < 1 ? 'buy' : (priceToBook <= 1.5 ? 'fair' : 'expensive');
  else if (profile === 'reit') bookScore = priceToBook < 1.2 ? 'buy' : (priceToBook <= 2 ? 'fair' : 'expensive');
  else bookScore = priceToBook < 1 ? 'buy' : (priceToBook <= 2 ? 'fair' : 'expensive');

  let payoutScore;
  if (profile === 'holding') payoutScore = 'not_applicable';
  else if (payoutPercent == null) payoutScore = 'unavailable';
  else if (payoutPercent < 40) payoutScore = 'low';
  else if (payoutPercent <= 60) payoutScore = 'healthy';
  else if (payoutPercent <= 80) payoutScore = 'high';
  else payoutScore = 'very_high';

  const facts = sustainabilityFacts({
    sector: src.sector,
    industry: src.industry,
    fcfPayout: src.fcfPayout,
    fcfDeficit: src.fcfDeficit,
    dividendCutRecent: dividendCut,
  });
  const yearsUsed = peYearsUsed == null ? 0 : Number(peYearsUsed);

  return {
    perScore: peState,
    yieldScore: yieldState,
    debtScore,
    bookScore,
    payoutScore,
    overallRecommendation: overall,
    reason,
    yieldLine: yieldComparisonLine(dividendYield, yieldAverage, yieldState, settings.averageYears, yieldShort, pays),
    peLine: peComparisonLine(per, peAverage, peState, settings.averageYears, yearsUsed, epsStatus),
    yieldState,
    peState,
    yieldShort,
    peShort,
    averageYears: settings.averageYears,
    yieldAverage: yieldAverage == null ? null : displayedNumber(yieldAverage, HISTORY_SAMPLE_DECIMALS),
    peAverage: peAverage == null ? null : displayedNumber(peAverage, HISTORY_SAMPLE_DECIMALS),
    peYearsUsed: yearsUsed,
    epsStatus,
    dividendCutYear: dividendCut && dividendCutYear ? Math.trunc(Number(dividendCutYear)) : null,
    sustainabilityWarning: facts.warning,
    sectorProfile: profile,
  };
}

function todayISO() {
  const date = new Date();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return date.getFullYear() + '-' + month + '-' + day;
}

function inputsFromItem(item) {
  const row = item || {};
  return {
    sector: row.sector,
    industry: row.industry,
    per: row.per,
    dividendYield: row.divYield != null ? row.divYield : row.dividendYield,
    debtToEbitda: row.debtToEbitda,
    priceToBook: row.priceToBook,
    payoutRatio: row.payoutRatio,
    fcfPayout: row.fcfPayout,
    fcfDeficit: row.fcfDeficit === true,
    dividendCutRecent: row.dividendCutRecent === true,
    dividendCutYear: row.dividendCutYear,
    dividendCutYears: row.dividendCutYears,
    yearsDividendRaised: row.yearsDividendRaised,
    epsStatus: row.epsStatus,
    yieldSamples: row.yieldSamples,
    pePoints: row.pePoints,
    yieldAverage: row.yieldAverage,
    peAverage: row.peAverage,
    peYearsUsed: row.peYearsUsed,
    asOf: row.asOf,
  };
}

function recommendationForItem(item, settingsOrFloor) {
  if (!item || item.hasScoreInputs !== true) return (item && item.recommendation) || '';
  const settings = normalizeScoreSettings(settingsOrFloor);
  return scoreMetrics(Object.assign(inputsFromItem(item), settings)).overallRecommendation;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    sectorProfile,
    isOperatingInsurer,
    ratiosExcludedFromScore,
    cashPayoutBasis,
    sustainabilityFacts,
    displayedNumber,
    normalizeScoreSettings,
    historicalYieldSamples,
    historicalPePoints,
    averageYieldSamples,
    averagePePoints,
    bandState,
    scoreMetrics,
    recommendationForItem,
  };
}
