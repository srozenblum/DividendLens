// Backup of the keys DividendLens keeps in localStorage.
// Values are stored as the same strings the app already writes, so an
// import puts the browser back exactly where the export left it.

const BACKUP_APP = 'DividendLens';
const BACKUP_VERSION = 1;
const BACKUP_KEYS = [
  'wl',
  'wl_updated',
  'portfolio',
  'dlHoldings',
  'dlHoldingsNotice',
  'dlBaseCurrency',
  'dlCurrency',
  'dlTheme',
  'dlWithholdingTax',
  'dlYieldFloor',
  'dlMinYield',
  'dlGrowerFloor',
  'dlBandPercent',
  'dlAverageYears',
  'dlCutLookbackYears',
  'dlRecHistory',
];

function buildBackup(storage, exportedAt) {
  const data = {};
  for (const key of BACKUP_KEYS) {
    const value = storage.getItem(key);
    if (value != null) data[key] = String(value);
  }
  return {
    app: BACKUP_APP,
    version: BACKUP_VERSION,
    exportedAt: String(exportedAt || ''),
    data,
  };
}

function parseBackup(text) {
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch (_) {
    return { ok: false, error: 'This file is not valid JSON.' };
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, error: 'This file is not a DividendLens backup.' };
  }
  if (parsed.app !== BACKUP_APP || parsed.version !== BACKUP_VERSION) {
    return { ok: false, error: 'This file is not a DividendLens backup.' };
  }
  if (!parsed.data || typeof parsed.data !== 'object' || Array.isArray(parsed.data)) {
    return { ok: false, error: 'This backup has no saved data.' };
  }
  const data = {};
  for (const key of Object.keys(parsed.data)) {
    if (!BACKUP_KEYS.includes(key)) {
      return { ok: false, error: 'This backup has an unknown key.' };
    }
    if (typeof parsed.data[key] !== 'string') {
      return { ok: false, error: 'This backup has a value that is not text.' };
    }
    data[key] = parsed.data[key];
  }
  return { ok: true, data };
}

function applyBackup(storage, data) {
  for (const key of BACKUP_KEYS) {
    if (Object.prototype.hasOwnProperty.call(data, key)) storage.setItem(key, data[key]);
    else storage.removeItem(key);
  }
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    BACKUP_APP,
    BACKUP_VERSION,
    BACKUP_KEYS,
    buildBackup,
    parseBackup,
    applyBackup,
  };
}
