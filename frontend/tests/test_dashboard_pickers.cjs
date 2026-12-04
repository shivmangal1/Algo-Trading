const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync(`${__dirname}/../static/dashboard.js`, 'utf8');

test('fixed amount stop toggle enables validation and stays disabled for equity', () => {
  const form = {
    scope: { value: 'FNO' }, stopLossAmountEnabled: { value: 'false' },
    stopLossAmount: {},
  };
  let toggle;
  const button = { setAttribute(key, value) { this[key] = value; }, addEventListener(event, handler) { toggle = handler; } };
  const help = {};
  const context = vm.createContext({ $: selector => ({ '#strategyForm': form, '#stopLossAmountToggle': button, '#stopLossAmountHelp': help })[selector] });
  vm.runInContext(source.slice(source.indexOf('function configureAmountStopLoss()'), source.indexOf('function updateHedgePremiumHelp()')), context);
  vm.runInContext('configureAmountStopLoss()', context);
  assert.equal(form.stopLossAmount.disabled, true);
  assert.equal(form.stopLossAmount.required, false);
  toggle();
  assert.equal(form.stopLossAmountEnabled.value, 'true');
  assert.equal(button['aria-pressed'], 'true');
  assert.equal(form.stopLossAmount.disabled, false);
  assert.equal(form.stopLossAmount.required, true);
  assert.match(help.textContent, /price points/);
  form.scope.value = 'EQUITY';
  vm.runInContext('configureAmountStopLoss()', context);
  assert.equal(button.disabled, true);
  assert.equal(form.stopLossAmount.disabled, true);
  assert.equal(form.stopLossAmount.required, false);
  form.scope.value = 'FNO';
  vm.runInContext('configureAmountStopLoss()', context);
  toggle();
  assert.equal(form.stopLossAmountEnabled.value, 'false');
  assert.equal(form.stopLossAmount.disabled, true);
  assert.equal(button['aria-pressed'], 'false');
});

function element() {
  const classes = new Set();
  return {
    value: '', textContent: '', innerHTML: '', dataset: {}, attrs: {},
    classList: { add: x => classes.add(x), remove: x => classes.delete(x), contains: x => classes.has(x), toggle: (x, on) => on ? classes.add(x) : classes.delete(x) },
    setAttribute(key, value) { this.attrs[key] = value; },
    removeAttribute(key) { delete this.attrs[key]; },
    listeners: {},
    addEventListener(event, handler) { this.listeners[event] = handler; }, dispatchEvent() {}, scrollIntoView() {},
  };
}
function harness() {
  const elements = new Map();
  const $ = key => { if (!elements.has(key)) elements.set(key, element()); return elements.get(key); };
  const form = $('#manualOrderForm');
  form.tradingsymbol = element(); form.exchange = element(); form.brokerId = element(); form.quantity = element();
  form.instrumentCategory = element(); form.instrumentCategory.value = 'EQ';
  form.instrumentExpiry = element();
  form.optionUnderlying = element();
  for (const name of ['mode', 'product', 'transaction_type', 'order_type', 'price']) form[name] = element();
  form.mode.value = 'paper'; form.product.value = 'NRML'; form.transaction_type.value = 'BUY'; form.order_type.value = 'MARKET';
  form.brokerId.selectedOptions = [{ textContent: 'Broker 1' }];
  form.instrumentCategory.options = ['INDEX', 'EQ', 'FUT', 'OPTIONS'].map(value => ({ value }));
  form.exchange.value = 'NSE'; form.brokerId.value = '1';
  $('#strategyForm').selectedScript = { value: 'NIFTY50' };
  const requests = [], timers = new Map(); let timerId = 0;
  const context = vm.createContext({
    $, $$: () => [], document: { activeElement: form.tradingsymbol },
    state: { manualOrder: {}, manualOptionSelections: [], brokerId: '1', soldStrikeDraft: '100' },
    renderManualSelectedOrders() {}, configureStrikeSelection() {},
    escapeHtml: String, marketNumber: String, tickTime: String, AbortController, Event, URLSearchParams,
    setTimeout(fn, delay) { const id = ++timerId; timers.set(id, { fn, delay }); return id; },
    clearTimeout(id) { timers.delete(id); },
    api(url, options) { return new Promise((resolve, reject) => requests.push({ url, options, resolve, reject })); },
    renderSoldStrikeChain() { context.renderCount = (context.renderCount || 0) + 1; },
  });
  vm.runInContext(source.slice(source.indexOf('function renderSoldStrikeExpiries'), source.indexOf('async function loadSoldStrikeExpiries')), context);
  const polling = source.slice(source.indexOf('let soldStrikeQuoteTimer'), source.indexOf('function tradeCsvMessage'));
  const search = source.slice(source.indexOf('let manualSymbolSearchSequence'), source.indexOf('function configureManualOrderType'));
  vm.runInContext(polling + search, context);
  return { context, $, form, requests, timers, run: text => vm.runInContext(text, context) };
}
const flush = async () => { await Promise.resolve(); await Promise.resolve(); };
const catalog = symbols => ({ symbols: symbols.map(symbol => ({ symbol, name: `Company ${symbol}`, type: 'EQ', lotSize: 1 })) });

test('manual search caches the whole exchange and finds symbols beyond the first 80', async () => {
  const h = harness();
  h.run('queueManualSymbolSearch()');
  h.form.tradingsymbol.value = 'SPECIAL'; h.run('queueManualSymbolSearch()');
  assert.equal(h.requests.length, 1);
  h.requests[0].resolve(catalog([...Array.from({ length: 100 }, (_, i) => `AAA${i}`), 'SPECIAL']));
  await flush();
  assert.match(h.$('#manualSymbolOptions').innerHTML, /SPECIAL/);
  assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /AAA/);
  h.form.tradingsymbol.value = 'company aaa99'; h.run('queueManualSymbolSearch()'); await flush();
  assert.match(h.$('#manualSymbolOptions').innerHTML, /AAA99/);
  assert.equal(h.requests.length, 1);
});

test('changing exchange rejects old search responses and failures can be retried', async () => {
  const h = harness();
  h.run('queueManualSymbolSearch()');
  h.form.exchange.value = 'NFO'; h.run('queueManualSymbolSearch()');
  h.requests[1].resolve(catalog(['NIFTYFUT'])); await flush();
  h.requests[0].resolve(catalog(['OLD_EQUITY'])); await flush();
  assert.match(h.$('#manualSymbolOptions').innerHTML, /NIFTYFUT/);
  assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /OLD_EQUITY/);
  h.form.exchange.value = 'BFO'; h.run('queueManualSymbolSearch()');
  h.requests[2].reject(new Error('Disconnected')); await flush();
  assert.match(h.$('#manualSymbolHelp').textContent, /Disconnected/);
  h.run('queueManualSymbolSearch()'); assert.equal(h.requests.length, 4);
});

test('NFO and BFO show options by default, support categories, and reuse cache across brokers', async () => {
  const h = harness();
  for (const exchange of ['NFO', 'BFO']) {
    h.form.exchange.value = exchange;
    h.run('configureManualInstrumentCategory(); queueManualSymbolSearch()');
    assert.equal(h.form.instrumentCategory.value, 'OPTIONS');
    h.requests.at(-1).resolve({ exchange, symbols: [
      { symbol: `${exchange}_CALL`, exchange, type: 'CE', category: 'CE', lotSize: 25, strike: 25000 },
      { symbol: `${exchange}_PUT`, exchange, type: 'PE', category: 'PE', lotSize: 25 },
      { symbol: `${exchange}_FUT`, exchange, type: 'FUT', category: 'FUT', lotSize: 25 },
    ] });
    await flush();
    assert.match(h.$('#manualSymbolOptions').innerHTML, /_CALL/);
    assert.match(h.$('#manualSymbolOptions').innerHTML, /_PUT/);
    assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /_FUT/);
    for (const category of ['OPTIONS', 'FUT']) {
      h.form.instrumentCategory.value = category; h.run('queueManualSymbolSearch()'); await flush();
      assert.equal(h.run('manualSymbolMatches.length'), category === 'OPTIONS' ? 2 : 1);
    }
    h.form.instrumentCategory.value = 'OPTIONS'; h.run('queueManualSymbolSearch()'); await flush();
    h.run('selectManualSymbol(0)');
    assert.equal(h.form.quantity.value, '25');
    h.form.tradingsymbol.value = '';
  }
  h.form.brokerId.value = '2'; h.run('queueManualSymbolSearch()'); await flush();
  assert.equal(h.requests.length, 2);
});

test('empty catalogs are not retained and can be retried', async () => {
  const h = harness();
  h.run('queueManualSymbolSearch()');
  h.requests[0].resolve({ exchange: 'NSE', symbols: [] }); await flush(); await flush();
  assert.match(h.$('#manualSymbolHelp').textContent, /Retry/);
  h.run('queueManualSymbolSearch()');
  assert.equal(h.requests.length, 2);
});

test('expiry filters cached options and futures and resets when the exchange changes', async () => {
  const h = harness();
  h.form.exchange.value = 'NFO';
  h.run('configureManualInstrumentCategory(); queueManualSymbolSearch()');
  assert.equal(h.form.instrumentExpiry.disabled, true);
  h.requests[0].resolve({ exchange: 'NFO', symbols: [
    { symbol: 'LATECALL', type: 'CE', expiry: '2026-11-26' },
    { symbol: 'EARLYCALL', type: 'CE', expiry: '2026-10-29' },
    { symbol: 'EARLYPUT', type: 'PE', expiry: '2026-10-29' },
    { symbol: 'EARLYFUT', type: 'FUT', expiry: '2026-10-29' },
  ] });
  await flush();
  assert.equal(h.form.instrumentExpiry.disabled, false);
  assert.ok(h.form.instrumentExpiry.innerHTML.indexOf('2026-10-29') < h.form.instrumentExpiry.innerHTML.indexOf('2026-11-26'));
  h.form.instrumentExpiry.value = '2026-10-29';
  h.run('queueManualSymbolSearch()'); await flush();
  assert.equal(h.run('manualSymbolMatches.length'), 2);
  assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /LATECALL|EARLYFUT/);
  h.form.instrumentCategory.value = 'FUT';
  h.run('queueManualSymbolSearch()'); await flush();
  assert.equal(h.form.instrumentExpiry.value, '2026-10-29');
  assert.match(h.$('#manualSymbolOptions').innerHTML, /EARLYFUT/);
  h.form.instrumentCategory.value = 'OPTIONS'; h.form.instrumentExpiry.value = '2026-11-26';
  h.run('queueManualSymbolSearch()'); await flush();
  assert.match(h.$('#manualSymbolOptions').innerHTML, /LATECALL/);
  assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /EARLYCALL/);
  h.form.instrumentExpiry.value = '';
  h.run('queueManualSymbolSearch()'); await flush();
  assert.equal(h.run('manualSymbolMatches.length'), 3);
  assert.equal(h.requests.length, 1);
  h.form.instrumentExpiry.value = '2026-11-26';
  h.form.exchange.value = 'BFO'; h.run('configureManualInstrumentCategory()');
  assert.equal(h.form.instrumentExpiry.value, '');
  assert.equal(h.form.instrumentExpiry.disabled, true);
  assert.doesNotMatch(h.form.instrumentExpiry.innerHTML, /2026/);
  h.form.exchange.value = 'NSE'; h.run('configureManualInstrumentCategory()');
  assert.equal(h.$('#manualInstrumentExpiryField').classList.contains('hidden'), true);
});

test('exchange browsing works before a broker is initialized', async () => {
  const h = harness();
  h.form.brokerId.value = '';
  h.form.exchange.value = 'BFO';
  h.run('configureManualInstrumentCategory(); queueManualSymbolSearch()');
  assert.equal(h.requests.length, 1);
  h.requests[0].resolve({ exchange: 'BFO', symbols: [
    { symbol: 'SENSEXCALL', exchange: 'BFO', type: 'CE', category: 'CE', lotSize: 20 },
  ] });
  await flush();
  assert.match(h.$('#manualSymbolOptions').innerHTML, /SENSEXCALL/);
});

function expiryHarness() {
  const h = harness();
  h.$('#strategyForm').expiry = element();
  h.context.exchangeDay = () => '2026-10-13';
  vm.runInContext(source.slice(source.indexOf('const strategyExpiryCache'), source.indexOf('function renderSoldStrikeChain')), h.context);
  return h;
}

test('sold-strike expiry dates become selectable while live prices are still loading', async () => {
  const h = expiryHarness();
  h.$('#soldStrikeExpiry').disabled = true;
  h.run('loadSoldStrikeExpiries(); startSoldStrikeQuotes()');
  assert.equal(h.requests.length, 2);
  assert.match(h.requests[0].url, /\/expiries/);
  assert.match(h.requests[1].url, /\/strikes/);
  h.requests[0].resolve({ expiries: ['20OCT2026', '27OCT2026'] });
  await flush(); await flush();
  assert.equal(h.$('#soldStrikeExpiry').disabled, false);
  assert.match(h.$('#soldStrikeExpiry').innerHTML, /27OCT2026/);
  assert.equal(h.context.state.strategyStrikeData, undefined);
  h.run('stopSoldStrikeQuotes()');
});

test('expiry prefetch shares in-flight requests and reopening uses the cached list immediately', async () => {
  const h = expiryHarness();
  h.run("getStrategyExpiries('NIFTY50', '1'); loadSoldStrikeExpiries()");
  assert.equal(h.requests.length, 1);
  h.requests[0].resolve({ expiries: ['20OCT2026', '27OCT2026'] });
  await flush(); await flush();
  h.$('#strategyForm').expiry.value = '27OCT2026';
  h.$('#soldStrikeExpiry').innerHTML = '';
  h.$('#soldStrikeExpiry').disabled = true;
  h.run('loadSoldStrikeExpiries()');
  assert.equal(h.requests.length, 1);
  assert.equal(h.$('#soldStrikeExpiry').disabled, false);
  assert.equal(h.$('#soldStrikeExpiry').value, '27OCT2026');
});

test('expiry responses cannot replace the list for a different index and failures can retry', async () => {
  const h = expiryHarness();
  h.run('loadSoldStrikeExpiries()');
  h.$('#strategyForm').selectedScript.value = 'BANKNIFTY';
  h.$('#soldStrikeExpiry').disabled = true;
  h.run('loadSoldStrikeExpiries()');
  h.requests[0].resolve({ expiries: ['20OCT2026'] });
  await flush(); await flush();
  assert.equal(h.$('#soldStrikeExpiry').innerHTML, '');
  h.requests[1].reject(new Error('Unavailable'));
  await flush(); await flush();
  assert.match(h.$('#soldStrikeExpiry').innerHTML, /Could not load expiries/);
  h.run('loadSoldStrikeExpiries()');
  assert.equal(h.requests.length, 3);
  h.requests[2].resolve({ expiries: ['27OCT2026'] });
  await flush(); await flush();
  assert.equal(h.$('#soldStrikeExpiry').value, '27OCT2026');
});

test('unchanged live strike rows still replace the loading expiry dropdown', async () => {
  const h = expiryHarness();
  const result = { instrument: 'Nifty', expiry: '20OCT2026', expiries: ['20OCT2026', '27OCT2026'], rows: [{ strike: 100, atm: true }] };
  h.context.state.strategyStrikeData = result;
  h.$('#soldStrikeExpiry').innerHTML = '<option>Loading expiries…</option>';
  h.$('#soldStrikeExpiry').disabled = true;
  h.run('startSoldStrikeQuotes()');
  h.requests[0].resolve(result); await flush();
  assert.equal(h.context.renderCount, undefined);
  assert.equal(h.$('#soldStrikeExpiry').disabled, false);
  assert.equal(h.$('#soldStrikeExpiry').value, '20OCT2026');
  assert.match(h.$('#soldStrikeExpiry').innerHTML, /27OCT2026/);
  assert.doesNotMatch(h.$('#soldStrikeExpiry').innerHTML, /Loading/);
  h.run('stopSoldStrikeQuotes()');
});

test('quote responses without an expiry list show the current expiry and preserve a loaded full list', () => {
  const h = expiryHarness();
  h.$('#soldStrikeExpiry').disabled = true;
  h.run("syncSoldStrikeExpiries({ expiry: '20OCT2026' })");
  assert.equal(h.$('#soldStrikeExpiry').disabled, false);
  assert.equal(h.$('#soldStrikeExpiry').value, '20OCT2026');
  h.run("renderSoldStrikeExpiries(['20OCT2026', '27OCT2026'], '20OCT2026'); syncSoldStrikeExpiries({ expiry: '20OCT2026' })");
  assert.match(h.$('#soldStrikeExpiry').innerHTML, /27OCT2026/);
});

test('sold-strike polling refreshes without resetting selection, and stops on close', async () => {
  const h = harness();
  const result = { instrument: 'Nifty', expiry: 'TEST', rows: [{ strike: 100, atm: true, call: { ltp: 10 }, put: { ltp: 11 } }] };
  h.context.state.strategyStrikeData = result;
  h.run('startSoldStrikeQuotes()'); assert.equal(h.requests.length, 1);
  h.requests[0].resolve(result); await flush();
  assert.equal(h.context.state.soldStrikeDraft, '100');
  assert.equal(h.context.renderCount, undefined);
  assert.match(h.$('#soldStrikeQuoteStatus').textContent, /Live LTP/);
  const timer = [...h.timers.values()].find(t => t.delay === 2000);
  assert.ok(timer); timer.fn(); assert.equal(h.requests.length, 2);
  h.run('stopSoldStrikeQuotes()'); h.$('#soldStrikeModal').classList.add('hidden');
  assert.equal(h.requests[1].options.signal.aborted, true);
  h.requests[1].resolve({ ...result, referencePrice: 999 }); await flush();
  assert.equal(h.context.state.strategyStrikeData.referencePrice, undefined);
  assert.equal([...h.timers.values()].filter(t => t.delay === 2000).length, 0);
});

test('sold-strike expiry changes clear selection and ignore the previous quote response', async () => {
  const h = harness();
  const expiry = h.$('#soldStrikeExpiry');
  expiry.value = '20OCT2026';
  h.run('startSoldStrikeQuotes()');
  assert.match(h.requests[0].url, /expiry=20OCT2026/);
  const handlers = source.slice(source.indexOf('$("#soldStrikeExpiry").addEventListener'), source.indexOf('$("#instrumentCsv").addEventListener'));
  vm.runInContext(handlers, h.context);
  expiry.value = '27OCT2026';
  expiry.listeners.change();
  assert.equal(h.context.state.soldStrikeDraft, '');
  assert.equal(h.context.state.strategyStrikeData, null);
  assert.equal(h.requests[0].options.signal.aborted, true);
  assert.match(h.requests[1].url, /expiry=27OCT2026/);
  h.requests[0].resolve({ expiry: '20OCT2026', rows: [{ strike: 100 }] });
  await flush();
  assert.equal(h.context.state.strategyStrikeData, null);
  h.requests[1].resolve({ instrument: 'Nifty', expiry: '27OCT2026', rows: [{ strike: 200 }] });
  await flush();
  assert.equal(h.context.state.strategyStrikeData.expiry, '27OCT2026');
  assert.equal(h.context.state.soldStrikeDraft, '');
  h.run('stopSoldStrikeQuotes()');
});

test('sold strike application commits the chosen expiry only with a valid selected strike', () => {
  const h = harness();
  const form = h.$('#strategyForm');
  for (const name of ['sellOptionSelection', 'strikeSelection', 'strikePrice', 'expiry', 'soldOptionType', 'soldOptionAction', 'strategyType']) form[name] = element();
  form.expiry.value = '20OCT2026';
  h.context.fillStrikeSelect = (select, choices, value) => { select.value = value; };
  h.context.updateSoldStrikeTrigger = () => {};
  h.context.state.strategyStrikeData = { expiry: '27OCT2026', instrument: 'Nifty', rows: [{ strike: 200 }], choices: [] };
  h.context.state.soldOptionDraft = { optionType: 'CE', action: 'SELL' };
  const handlers = source.slice(source.indexOf('$("#soldStrikeApply").addEventListener'), source.indexOf('$("#instrumentCsv").addEventListener'));
  vm.runInContext(handlers, h.context);
  h.$('#soldStrikeApply').listeners.click();
  assert.equal(form.expiry.value, '20OCT2026');
  h.context.state.soldStrikeDraft = '200';
  h.$('#soldStrikeApply').listeners.click();
  assert.equal(form.expiry.value, '27OCT2026');
  assert.equal(form.strikePrice.value, '200');
  assert.equal(form.strikeSelection.value, 'SPECIFIC');
  assert.equal(form.sellOptionSelection.value, 'SPECIFIC');
  assert.equal(h.$('#soldStrikeModal').classList.contains('hidden'), true);
});

test('manual instruments are isolated by exchange, including cached lists', async () => {
  const h = harness();
  for (const exchange of ['NSE', 'BSE', 'NFO', 'BFO']) {
    h.form.exchange.value = exchange;
    h.run('queueManualSymbolSearch()');
    assert.equal(h.$('#manualSymbolOptions').innerHTML, '');
    const request = h.requests.at(-1);
    assert.match(request.url, new RegExp(`exchange=${exchange}`));
    request.resolve({ exchange, symbols: [
      { symbol: `${exchange}_ONLY`, exchange, name: 'Selected exchange', type: 'EQ', lotSize: 1 },
      { symbol: 'WRONG_EXCHANGE', exchange: 'OTHER', name: 'Other exchange', type: 'EQ' },
    ] });
    await flush();
    assert.match(h.$('#manualSymbolOptions').innerHTML, new RegExp(`${exchange}_ONLY`));
    assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /WRONG_EXCHANGE/);
    assert.equal(h.form.tradingsymbol.attrs['aria-expanded'], 'true');
  }
  h.form.exchange.value = 'NSE';
  h.run('queueManualSymbolSearch()'); await flush();
  assert.equal(h.requests.length, 4);
  assert.match(h.$('#manualSymbolOptions').innerHTML, /NSE_ONLY/);
  assert.doesNotMatch(h.$('#manualSymbolOptions').innerHTML, /BFO_ONLY/);
});

test('manual chain switches expiry and applies the derivative exchange and lot size', async () => {
  const h = harness();
  h.form.optionUnderlying = element(); h.form.optionUnderlying.value = 'NIFTY 50';
  h.form.product = element(); h.form.transaction_type = element();
  h.form.order_type = element(); h.form.order_type.value = 'MARKET'; h.form.price = element();
  h.context.state.manualOptionSelections = [];
  Object.assign(h.context, {
    configureManualOrderType() {}, openModal() {}, manualOrderError() {},
    strikeLabel: String, requestAnimationFrame() {},
  });
  h.run(source.slice(source.indexOf('function renderManualSelectedOrders'), source.indexOf('function openManualOrder')));
  const chainEvents = source.slice(source.indexOf('$("#manualOptionChainButton").addEventListener'), source.indexOf('$("#manualOrderForm").addEventListener("submit"'));
  h.run(chainEvents);
  h.run('openManualOptionChain()');
  assert.match(h.requests[0].url, /symbol=NIFTY%2050&exchange=NSE/);
  const result = { instrument: 'NIFTY 50', exchange: 'NFO', expiry: '13OCT2026',
    expiries: ['13OCT2026', '20OCT2026'], rows: [{ strike: 25000, atm: true,
      call: { symbol: 'FIRSTCE', lotSize: 65 }, put: { symbol: 'FIRSTPE', lotSize: 65 } }] };
  h.requests[0].resolve(result); await flush();
  assert.equal(h.$('#manualOptionChainExpiry').value, '13OCT2026');
  assert.match(h.$('#manualOptionChainExpiry').innerHTML, /20OCT2026/);
  h.context.state.manualOptionSelections = [{ symbol: 'FIRSTCE', action: 'BUY' }];
  h.$('#manualOptionChainExpiry').listeners.change({ target: { value: '20OCT2026' } });
  assert.equal(h.context.state.manualOptionSelections.length, 1);
  assert.equal(h.$('#manualOptionApply').disabled, true);
  assert.match(h.requests[1].url, /exchange=NSE.*expiry=20OCT2026/);
  h.requests[1].resolve({ ...result, expiry: '20OCT2026' }); await flush();
  h.context.state.manualOptionSelections = [{ symbol: 'SECONDCE', action: 'BUY', optionType: 'CE', exchange: 'NFO', lotSize: 65 }];
  h.$('#manualOptionApply').listeners.click();
  assert.equal(h.form.exchange.value, 'NFO');
  assert.equal(h.form.product.value, 'NRML');
  assert.equal(h.form.quantity.value, '65');
  assert.equal(h.form.tradingsymbol.value, 'SECONDCE');
  h.run('openManualOptionChain()');
  assert.match(h.requests[2].url, /exchange=NSE/);
  h.requests[2].resolve(result); await flush();
});

test('saved orders preserve details when the draft changes and remove exactly the chosen order', () => {
  const h = futureHarness();
  h.form.quantity.value = '65'; h.form.product.value = 'NRML';
  h.run(`saveManualSelection({ symbol: 'NIFTY25000CE', action: 'BUY', optionType: 'CE', strike: '25,000', exchange: 'NFO' });
    saveManualSelection({ symbol: 'NIFTY25000CE', action: 'SELL', optionType: 'CE', strike: '25,000', exchange: 'NFO' });`);
  h.run(source.slice(source.indexOf('for (const eventName of ["input", "change"])'), source.indexOf('$("#manualOrderForm").exchange.addEventListener')));
  h.run('renderManualSelectedOrders()');
  const ticket = h.$('#manualSelectedOrders');
  assert.match(ticket.innerHTML, /BUY/); assert.match(ticket.innerHTML, /SELL/);
  assert.match(ticket.innerHTML, /value="65"/);
  assert.equal(h.$('#manualOrderSubmit').textContent, 'Place 2 Orders');
  const before = ticket.innerHTML;
  h.form.quantity.value = '130'; h.form.product.value = 'MIS';
  h.form.order_type.value = 'LIMIT'; h.form.price.value = '42.5';
  h.form.listeners.input();
  assert.equal(ticket.innerHTML, before);
  const remove = index => ({ target: { closest: selector => selector === '[data-remove-manual-selection]' ? { dataset: { removeManualSelection: String(index) } } : null } });
  ticket.listeners.click(remove(0));
  assert.equal(h.context.state.manualOptionSelections.length, 1);
  assert.equal(h.context.state.manualOptionSelections[0].action, 'SELL');
  assert.equal(h.$('#manualOrderSubmit').textContent, 'Place Order');
  h.context.state.manualOrder.busy = true;
  ticket.listeners.click(remove(0));
  assert.equal(h.context.state.manualOptionSelections.length, 1);
  h.context.state.manualOrder.busy = false;
  ticket.listeners.click(remove(0));
  assert.equal(h.context.state.manualOptionSelections.length, 0);
  assert.equal(ticket.classList.contains('hidden'), false);
  assert.match(ticket.innerHTML, /No orders selected/);
  assert.equal(h.$('#manualOrderSubmit').disabled, true);
});

test('Futures is visible on cash exchanges and selects the matching derivative exchange', () => {
  const h = harness();
  h.form.tradingsymbol.focus = () => {};
  h.context.queueManualSymbolSearch = () => {};
  let exchangeChanges = 0;
  h.form.exchange.dispatchEvent = event => {
    assert.equal(event.type, 'change');
    exchangeChanges++;
    h.run('configureManualInstrumentCategory()');
  };
  h.run(source.slice(source.indexOf('$("#manualOrderForm").instrumentCategory.addEventListener'), source.indexOf('$("#manualOrderForm").instrumentExpiry.addEventListener')));
  for (const [cash, derivatives] of [['NSE', 'NFO'], ['BSE', 'BFO']]) {
    h.form.exchange.value = cash;
    h.run('configureManualInstrumentCategory()');
    assert.equal(h.form.instrumentCategory.options.find(option => option.value === 'FUT').hidden, false);
    h.form.instrumentCategory.value = 'FUT';
    h.form.instrumentCategory.listeners.change();
    assert.equal(h.form.exchange.value, derivatives);
    assert.equal(h.form.instrumentCategory.value, 'FUT');
    assert.equal(h.$('#manualInstrumentExpiryField').classList.contains('hidden'), false);
  }
  assert.equal(exchangeChanges, 2);
  h.form.instrumentCategory.listeners.change();
  assert.equal(exchangeChanges, 2);
});

function futureHarness() {
  const h = harness();
  for (const name of ['product', 'transaction_type', 'order_type', 'price']) h.form[name] = element();
  h.form.transaction_type.value = 'SELL'; h.form.order_type.value = 'MARKET';
  h.form.tradingsymbol.focus = () => {};
  h.context.configureManualOrderType = () => {};
  h.run(source.slice(source.indexOf('$("#manualOrderForm").instrumentCategory.addEventListener'), source.indexOf('$("#manualOrderForm").order_type.addEventListener')));
  h.form.exchange.dispatchEvent = () => {
    h.form.tradingsymbol.value = ''; h.form.optionUnderlying.value = '';
    h.run('configureManualInstrumentCategory()');
    h.form.product.value = 'NRML';
  };
  h.run(source.slice(source.indexOf('function renderManualSelectedOrders'), source.indexOf('function syncManualOptionSelection')));
  return h;
}
const futureDate = days => new Date(Date.now() + days * 86400000).toISOString().slice(0, 10);
const future = (symbol, name, days, exchange = 'NFO') => ({ symbol, name, expiry: futureDate(days), exchange, type: 'FUT', category: 'FUT', lotSize: 65 });

test('Futures selects nearest unexpired contract for an index, renders the order, and changes expiry', async () => {
  const h = futureHarness();
  h.form.tradingsymbol.value = 'NIFTY 50'; h.form.instrumentCategory.value = 'FUT';
  h.form.instrumentCategory.listeners.change();
  assert.equal(h.form.exchange.value, 'NFO');
  assert.equal(h.form.tradingsymbol.value, '');
  const symbols = [future('NIFTY26NOVFUT', 'NIFTY', 40), future('NIFTY26SEPFUT', 'NIFTY', -10),
    future('NIFTY26OCTFUT', 'NIFTY', 10), future('BANKNIFTY26OCTFUT', 'BANKNIFTY', 5)];
  h.requests[0].resolve({ exchange: 'NFO', symbols }); await flush();
  assert.equal(h.form.tradingsymbol.value, 'NIFTY26OCTFUT');
  assert.equal(h.form.quantity.value, '65');
  assert.equal(h.form.instrumentExpiry.value, futureDate(10));
  assert.match(h.$('#manualSelectedOrders').innerHTML, /SELL/);
  assert.match(h.$('#manualSelectedOrders').innerHTML, /NIFTY26OCTFUT/);
  assert.match(h.$('#manualSelectedOrders').innerHTML, /value="65"/);
  assert.equal(h.$('#manualOptionApply').disabled, true);
  h.form.instrumentExpiry.value = futureDate(40);
  h.form.instrumentExpiry.listeners.change(); await flush();
  assert.equal(h.form.tradingsymbol.value, 'NIFTY26NOVFUT');
  assert.equal(h.requests.length, 1);
});

test('Futures resolves option and equity underlyings and handles missing contracts', async () => {
  for (const [exchange, symbol, name, derivatives] of [
    ['NFO', 'RELIANCE26OCT2500CE', 'RELIANCE', 'NFO'],
    ['NSE', 'RELIANCE', 'RELIANCE INDUSTRIES LTD', 'NFO'],
    ['BSE', 'SENSEX', 'SENSEX', 'BFO'],
  ]) {
    const h = futureHarness();
    h.form.exchange.value = exchange; h.form.tradingsymbol.value = symbol;
    h.context.state.manualInstrument = { symbol, name, category: exchange === 'NFO' ? 'CE' : 'EQ' };
    h.form.instrumentExpiry.value = futureDate(40);
    h.form.instrumentCategory.value = 'FUT'; h.form.instrumentCategory.listeners.change();
    const root = name === 'SENSEX' ? 'SENSEX' : 'RELIANCE';
    h.requests[0].resolve({ exchange: derivatives, symbols: [future(`${root}26OCTFUT`, root, 10, derivatives)] });
    await flush();
    assert.equal(h.form.tradingsymbol.value, `${root}26OCTFUT`);
    assert.equal(h.form.exchange.value, derivatives);
  }
  const h = futureHarness();
  h.form.tradingsymbol.value = 'NOFUTURE'; h.form.instrumentCategory.value = 'FUT';
  h.form.instrumentCategory.listeners.change();
  h.requests[0].resolve({ symbols: [future('NIFTY26OCTFUT', 'NIFTY', 10)] }); await flush();
  assert.equal(h.form.tradingsymbol.value, '');
  assert.match(h.$('#manualSymbolHelp').textContent, /No matching future for NOFUTURE/);
  assert.match(h.$('#manualSelectedOrders').innerHTML, /No orders selected/);
});

test('stale futures response cannot replace a newer symbol or category', async () => {
  const h = futureHarness();
  h.form.tradingsymbol.value = 'NIFTY 50'; h.form.instrumentCategory.value = 'FUT';
  h.form.instrumentCategory.listeners.change();
  h.form.instrumentCategory.value = 'OPTIONS'; h.form.tradingsymbol.value = 'BANKNIFTY';
  h.form.instrumentCategory.listeners.change();
  h.requests[0].resolve({ symbols: [future('NIFTY26OCTFUT', 'NIFTY', 10)] }); await flush();
  assert.equal(h.form.tradingsymbol.value, 'BANKNIFTY');
  assert.equal(h.context.state.manualFuturePending, null);
});

test('category choices stay visible and switch between cash and derivative exchanges', () => {
  const h = futureHarness();
  h.context.queueManualSymbolSearch = () => {};
  const categories = h.form.instrumentCategory.options.map(option => option.value);
  for (const [cash, derivatives] of [['NSE', 'NFO'], ['BSE', 'BFO']]) {
    h.form.exchange.value = cash;
    h.run('configureManualInstrumentCategory()');
    for (const category of ['FUT', 'INDEX', 'OPTIONS', 'EQ']) {
      h.form.instrumentCategory.value = category;
      h.form.instrumentCategory.listeners.change();
      assert.equal(h.form.exchange.value, ['INDEX', 'EQ'].includes(category) ? cash : derivatives);
      assert.equal(h.form.instrumentCategory.value, category);
      assert.deepEqual(h.form.instrumentCategory.options.filter(option => !option.hidden).map(option => option.value), categories);
    }
  }
});

function savedOrdersHarness() {
  const h = futureHarness();
  Object.assign(h.context, {
    configureManualBrokers() {}, queueManualSymbolSearch() {},
    configureManualOrderType() { h.run('renderManualSelectedOrders()'); },
    manualOrderError(message) { h.error = message; },
    money: value => `₹${value}`, manualRequestId: (() => { let id = 0; return () => `request-${++id}`; })(),
    notice() {}, loadBooks: async () => {}, confirm(message) { h.confirmation = message; return true; },
  });
  h.form.exchange.dispatchEvent = () => h.form.exchange.listeners.change({ target: h.form.exchange });
  h.form.reportValidity = () => { throw new Error('draft validation should not block saved orders'); };
  h.run(source.slice(source.indexOf('$("#manualOrderForm").instrumentCategory.addEventListener'), source.indexOf('$("#manualOptionChainButton").addEventListener')));
  h.run(source.slice(source.indexOf('$("#manualOrderForm").addEventListener("submit"'), source.indexOf("$$('#strategyForm .segment-tab')")));
  return h;
}

test('category, exchange, symbol, expiry, mode and broker changes preserve saved orders', () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'NIFTY26OCTFUT', exchange: 'NFO', action: 'BUY', optionType: 'FUT' })");
  const before = JSON.stringify(h.context.state.manualOptionSelections);
  for (const category of ['OPTIONS', 'INDEX', 'FUT', 'EQ']) {
    h.form.instrumentCategory.value = category;
    h.form.instrumentCategory.listeners.change();
    assert.equal(JSON.stringify(h.context.state.manualOptionSelections), before);
  }
  h.form.exchange.value = 'BFO'; h.form.exchange.dispatchEvent();
  h.form.tradingsymbol.value = 'SENSEX';
  h.form.tradingsymbol.listeners.input({ target: h.form.tradingsymbol });
  h.form.instrumentExpiry.value = futureDate(30); h.form.instrumentExpiry.listeners.change();
  h.form.mode.value = 'live'; h.form.brokerId.value = '2'; h.form.quantity.value = '200';
  h.form.product.value = 'MIS'; h.form.order_type.value = 'LIMIT'; h.form.price.value = '42';
  h.form.listeners.change();
  assert.equal(JSON.stringify(h.context.state.manualOptionSelections), before);
  assert.match(h.$('#manualSelectedOrders').innerHTML, /NIFTY26OCTFUT/);
  assert.equal(h.$('#manualOrderSubmit').disabled, false);
});

test('submission uses saved details across exchanges and brokers even when draft is empty', async () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'NIFTY26OCTFUT', exchange: 'NFO', action: 'BUY', optionType: 'FUT', stoploss_enabled: false })");
  h.form.mode.value = 'live'; h.form.brokerId.value = '2'; h.form.quantity.value = '20';
  h.form.product.value = 'MIS'; h.form.order_type.value = 'LIMIT'; h.form.price.value = '42';
  h.run("saveManualSelection({ symbol: 'SENSEX26OCTCE', exchange: 'BFO', action: 'SELL', optionType: 'CE' })");
  const expected = JSON.parse(h.run('JSON.stringify(state.manualOptionSelections.map(manualSelectionPayload))'));
  h.form.tradingsymbol.value = ''; h.form.quantity.value = ''; h.form.brokerId.value = '';
  const sent = [];
  h.context.api = async (url, options) => { sent.push(JSON.parse(options.body)); return { ok: true }; };
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.deepEqual(sent.map(({ requestId, ...payload }) => payload), expected);
  assert.match(h.confirmation, /PAPER · Broker 1/); assert.match(h.confirmation, /LIVE · Broker 2/);
  assert.equal(h.context.state.manualOptionSelections.length, 0);
  assert.equal(h.error, undefined);
});

test('partial failure keeps remaining orders and reuses the failed order request ID', async () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'FIRST', exchange: 'NFO', action: 'BUY' }); saveManualSelection({ symbol: 'SECOND', exchange: 'BFO', action: 'SELL' });");
  const sent = [];
  h.context.api = async (url, options) => {
    const payload = JSON.parse(options.body); sent.push(payload);
    if (sent.length === 2) throw new Error('temporary failure');
    return { ok: true };
  };
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(h.context.state.manualOptionSelections.length, 1);
  assert.equal(h.context.state.manualOptionSelections[0].symbol, 'SECOND');
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(sent.length, 3);
  assert.equal(sent[1].requestId, sent[2].requestId);
  assert.equal(h.context.state.manualOptionSelections.length, 0);
});

test('editing one saved quantity and clearing all leaves the draft independent', () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'FIRST', exchange: 'NFO', action: 'BUY' }); saveManualSelection({ symbol: 'SECOND', exchange: 'BFO', action: 'SELL' });");
  h.run(source.slice(source.indexOf('$("#manualSelectedOrders").addEventListener("input"'), source.indexOf('for (const eventName of ["input", "change"])')));
  h.$('#manualSelectedOrders').listeners.input({ target: { closest: () => ({ value: '130', dataset: { manualOrderQuantity: '0' } }) } });
  assert.equal(h.context.state.manualOptionSelections[0].quantity, 130);
  assert.equal(h.context.state.manualOptionSelections[1].quantity, 65);
  h.form.tradingsymbol.value = 'DRAFT';
  h.$('#manualSelectedOrders').listeners.click({ target: { closest: selector => selector === '[data-clear-manual-selections]' ? {} : null } });
  assert.equal(h.context.state.manualOptionSelections.length, 0);
  assert.equal(h.form.tradingsymbol.value, 'DRAFT');
  assert.match(h.$('#manualSelectedOrders').innerHTML, /No orders selected/);
});

test('stop-loss prices persist per order and submit with the saved contract', async () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'PROTECTED', exchange: 'NFO', action: 'BUY', optionType: 'FUT', stoploss_price: 90, stoploss_limit_price: 89 });");
  h.form.quantity.value = '130'; h.form.tradingsymbol.value = 'SEARCH';
  h.run('renderManualSelectedOrders()');
  assert.match(h.$('#manualSelectedOrders').innerHTML, /value="90"/);
  assert.match(h.$('#manualSelectedOrders').innerHTML, /value="89"/);
  assert.equal(h.context.state.manualOptionSelections[0].quantity, 65);
  const sent = [];
  h.context.api = async (url, options) => { sent.push(JSON.parse(options.body)); return { ok: true, protection: { status: 'Active' } }; };
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(sent[0].stoploss_price, 90); assert.equal(sent[0].stoploss_limit_price, 89);
  assert.equal(sent[0].tradingsymbol, 'PROTECTED');
});

test('saved stop-loss editing changes only that row and validates its exit direction', async () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'FIRST', exchange: 'NFO', action: 'BUY' }); saveManualSelection({ symbol: 'SECOND', exchange: 'BFO', action: 'SELL' });");
  h.$('#manualSelectedOrders').listeners.change({ target: { closest: () => ({ checked: true, dataset: { manualStoplossToggle: '0' } }) } });
  h.run(source.slice(source.indexOf('$("#manualSelectedOrders").addEventListener("input"'), source.indexOf('for (const eventName of ["input", "change"])')));
  const edit = (field, value) => h.$('#manualSelectedOrders').listeners.input({ target: { closest: () => ({ value, dataset: { manualStoplossField: field, manualSelectionIndex: '0' } }) } });
  edit('stoploss_price', '90'); edit('stoploss_limit_price', '91');
  assert.equal(h.context.state.manualOptionSelections[0].stoploss_price, 90);
  assert.equal(h.context.state.manualOptionSelections[1].stoploss_price, 0);
  let calls = 0; h.context.api = async () => { calls++; return { ok: true }; };
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(calls, 0);
  assert.match(h.error, /exit limit at or below/);
  edit('stoploss_price', 'NaN');
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(calls, 0);
  assert.match(h.error, /Enter a stop-loss trigger/);
  edit('stoploss_price', '90');
  edit('stoploss_limit_price', '89');
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(calls, 2);
});

test('stop-loss defaults on for futures and off for other saved instruments', () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  for (const type of ['FUT', 'CE', 'PE', 'EQ']) {
    h.context.selectionType = type;
    h.run("saveManualSelection({ symbol: selectionType, exchange: 'NFO', action: 'BUY', optionType: selectionType })");
  }
  assert.deepEqual(Array.from(h.context.state.manualOptionSelections, order => order.stoploss_enabled), [true, false, false, false]);
  h.run('renderManualSelectedOrders()');
  assert.match(h.$('#manualSelectedOrders').innerHTML, /data-manual-stoploss-toggle="0"[^>]* checked/);
  assert.doesNotMatch(h.$('#manualSelectedOrders').innerHTML, /data-manual-stoploss-toggle="1"[^>]* checked/);
});

test('turning a saved stop-loss off omits prices and back on restores them without affecting others', async () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'FUTURE', exchange: 'NFO', action: 'BUY', optionType: 'FUT', stoploss_price: 90, stoploss_limit_price: 89 }); saveManualSelection({ symbol: 'OPTION', exchange: 'NFO', action: 'BUY', optionType: 'CE' });");
  const toggle = checked => h.$('#manualSelectedOrders').listeners.change({ target: { closest: () => ({ checked, dataset: { manualStoplossToggle: '0' } }) } });
  toggle(false);
  const disabled = h.run('manualSelectionPayload(state.manualOptionSelections[0])');
  assert.equal(disabled.stoploss_enabled, false); assert.equal(disabled.stoploss_price, 0); assert.equal(disabled.stoploss_limit_price, 0);
  assert.doesNotMatch(h.$('#manualSelectedOrders').innerHTML, /data-manual-stoploss-field/);
  assert.equal(h.context.state.manualOptionSelections[0].stoploss_price, 90);
  toggle(true);
  assert.equal(h.run('manualSelectionPayload(state.manualOptionSelections[0]).stoploss_price'), 90);
  assert.equal(h.context.state.manualOptionSelections[1].stoploss_enabled, false);
  toggle(false);
  const sent = [];
  h.context.api = async (url, options) => { sent.push(JSON.parse(options.body)); return { ok: true }; };
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(sent[0].stoploss_enabled, false); assert.equal(sent[0].stoploss_price, 0);
});

test('enabled futures stop-loss requires a trigger and can be disabled per order', async () => {
  const h = savedOrdersHarness();
  h.form.quantity.value = '65';
  h.run("saveManualSelection({ symbol: 'FUTURE', exchange: 'NFO', action: 'BUY', optionType: 'FUT' })");
  let calls = 0; h.context.api = async () => { calls++; return { ok: true }; };
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(calls, 0); assert.match(h.error, /Enter a stop-loss trigger/);
  h.$('#manualSelectedOrders').listeners.change({ target: { closest: () => ({ checked: false, dataset: { manualStoplossToggle: '0' } }) } });
  await h.form.listeners.submit({ preventDefault() {}, currentTarget: h.form });
  assert.equal(calls, 1);
});

test('manual order form only offers stop-loss controls on selected orders', () => {
  const template = fs.readFileSync(`${__dirname}/../templates/dashboard.html`, 'utf8');
  const orderForm = template.split('<form id="manualOrderForm"')[1].split('</form>')[0];
  assert.doesNotMatch(orderForm, /name="stoploss_(enabled|price|limit_price)"/);
  assert.match(template, /id="manualStoplossForm"/);
  const h = savedOrdersHarness();
  h.run("saveManualSelection({ symbol: 'FUTURE', exchange: 'NFO', action: 'BUY', optionType: 'FUT' }); renderManualSelectedOrders()");
  assert.match(h.$('#manualSelectedOrders').innerHTML, /data-manual-stoploss-toggle="0"/);
  assert.match(h.$('#manualSelectedOrders').innerHTML, /data-manual-stoploss-field="stoploss_price"/);
});
