const state = {
  data: null,
  books: { positions: [], orders: [], trades: [] },
  tab: "positions",
  bookMode: "live",
  bookSearch: "",
  bookSort: null,
  bookDetails: null,
  booksLoaded: false,
  booksError: "",
  brokerId: null,
  consoleKey: "NIFTY50",
  marketKey: "NIFTY50",
  marketFeed: null,
  seenLiveOrderMessages: new Set(),
  liveOrderNotificationsReady: false,
  manualOrder: { row: null, busy: false, intent: null },
  manualOptionChain: null,
  manualOptionSelections: [],
  manualOptionChainMode: false,
  manualOptionUnderlying: "",
  manualInstrument: null,
  manualFutureUnderlying: null,
  manualFuturePending: null,
  manualStoplossRow: null,
  manualStoplossBusy: false,
  cancellingOrders: new Set(),
  exitingPositions: new Set(),
  strikeRequest: 0,
  strategyStrikeData: null,
  soldStrikeDraft: "",
  soldOptionDraft: { optionType: "CE", action: "SELL" },
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const money = value => `₹${Number(value || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const marketNumber = value => value == null || value === "" ? "--" : Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const escapeHtml = value => String(value ?? "").replace(/[&<>\"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const indexes = () => window.INDEXES || state.data?.indexes || {};
const scripts = () => window.SCRIPTS || state.data?.indexes || {};

function tickTime(value) {
  if (!value) return "No ticks yet";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function notice(message, type = "danger") {
  $("#notice").innerHTML = message ? `<div class="alert ${type}">${escapeHtml(message)}</div>` : "";
}

function exchangeDay() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function selectStrategyScript(form, key) {
  const item = scripts()[key];
  if (!item) return notice("Unknown script selected");
  form.selectedScript.value = key;
  $("#strategyTitle").textContent = `Start ${item.label} · ${item.exchange}`;
}

function parseCsvLine(line) {
  const values = [];
  let value = "";
  let quoted = false;
  for (let index = 0; index < line.length; index++) {
    const char = line[index];
    if (char === '"' && quoted && line[index + 1] === '"') {
      value += '"';
      index++;
    } else if (char === '"') quoted = !quoted;
    else if (char === "," && !quoted) {
      values.push(value.trim());
      value = "";
    } else value += char;
  }
  if (quoted) throw new Error("CSV contains an unclosed quote");
  values.push(value.trim());
  return values;
}

function parseInstrumentCsv(text, scope = "FNO", defaultQuantity = 1, defaultProduct = "NRML") {
  const lines = String(text || "").split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (!lines.length) return [];
  const headers = parseCsvLine(lines[0]).map(value => value.replace(/^\uFEFF/, "").trim().toLowerCase());
  if (!headers.includes("symbol")) throw new Error("CSV requires a symbol column");
  const rows = [];
  lines.slice(1).forEach((line, index) => {
    const values = parseCsvLine(line);
    const row = Object.fromEntries(headers.map((header, offset) => [header, values[offset] || ""]));
    if (["false", "no", "0", "off"].includes(String(row.enabled).toLowerCase())) return;
    const symbol = String(row.symbol || "").trim().toUpperCase();
    const lots = Number(row.lots || row.quantity || defaultQuantity);
    const product = String(row.product || defaultProduct).trim().toUpperCase();
    const exchange = String(row.exchange || "NSE").trim().toUpperCase();
    if (!symbol) throw new Error(`CSV row ${index + 2}: symbol is required`);
    if (!Number.isInteger(lots) || lots <= 0) throw new Error(`CSV row ${index + 2}: lots must be a positive whole number`);
    const allowedProducts = scope === "EQUITY" ? ["CNC", "MIS"] : ["NRML", "MIS"];
    if (!allowedProducts.includes(product)) throw new Error(`CSV row ${index + 2}: product must be ${allowedProducts.join(" or ")}`);
    if (scope === "EQUITY" && !["NSE", "BSE"].includes(exchange)) throw new Error(`CSV row ${index + 2}: exchange must be NSE or BSE`);
    rows.push({ symbol, lots, product, exchange, expiry: String(row.expiry || "").trim().toUpperCase() });
  });
  if (!rows.length) throw new Error("CSV has no enabled instruments");
  const limit = scope === "EQUITY" ? Number(window.MAX_EQUITY_INSTRUMENTS || 200) : Object.keys(scripts()).length;
  if (rows.length > limit) throw new Error(`CSV has ${rows.length} instruments; a maximum of ${limit} is supported`);
  return rows;
}

function csvLooksLikeEquityScreener(text) {
  const firstLine = String(text || "").split(/\r?\n/, 1)[0];
  if (!firstLine.trim()) return false;
  const headers = parseCsvLine(firstLine).map(value => value.replace(/^\uFEFF/, "").trim().toLowerCase());
  return headers.includes("symbol") && (
    headers.includes("stock name") ||
    headers.includes("close") ||
    headers.includes("%_change") ||
    headers.includes("volume")
  );
}

function renderInstrumentPreview() {
  const text = $("#instrumentCsv").value;
  const form = $("#strategyForm");
  const scope = form.scope.value;
  const defaultQuantity = Number(form.quantity.value || 1);
  const error = $("#instrumentCsvError");
  const preview = $("#instrumentPreview");
  error.classList.add("hidden");
  error.textContent = "";
  if (!text.trim()) {
    preview.textContent = scope === "EQUITY"
      ? "Upload or paste at least one equity symbol."
      : "Selected index will be traded as one instrument.";
    return [];
  }
  try {
    const rows = parseInstrumentCsv(text, scope, defaultQuantity, form.product.value);
    const segmentHeading = scope === "EQUITY" ? "Exchange" : "Expiry";
    preview.innerHTML = `<table><thead><tr><th>Symbol</th><th>${scope === "EQUITY" ? "Quantity" : "Lots"}</th><th>Product</th><th>${segmentHeading}</th><th>Status</th></tr></thead><tbody>${rows.map(row => `<tr><td>${escapeHtml(row.symbol)}</td><td>${row.lots}</td><td>${escapeHtml(row.product)}</td><td>${escapeHtml(scope === "EQUITY" ? row.exchange : (row.expiry || "Auto"))}</td><td class="valid">Ready</td></tr>`).join("")}</tbody></table>`;
    return rows;
  } catch (parseError) {
    preview.innerHTML = "";
    error.textContent = parseError.message;
    error.classList.remove("hidden");
    return null;
  }
}

function instrumentsToCsv(instruments, scope = "FNO") {
  if (!instruments?.length) return "";
  if (scope === "EQUITY") {
    return ["symbol,exchange,quantity,product", ...instruments.map(item =>
      [item.equitySymbol || item.underlying, item.equityExchange || item.optionExchange || "NSE", item.quantity || 1, item.equityProduct || item.product || "CNC"].join(",")
    )].join("\n");
  }
  return ["symbol,lots,product,expiry", ...instruments.map(item =>
    [item.scriptKey || item.underlying, item.quantity || 1, item.product || "NRML", item.expiry || ""].join(",")
  )].join("\n");
}

function setStrategyScope(scope) {
  const form = $("#strategyForm");
  const selectedScope = scope === "EQUITY" ? "EQUITY" : "FNO";
  form.scope.value = selectedScope;
  if (selectedScope === "EQUITY") {
    $("#strategyTitle").textContent = "Start Equity EMA Strategy";
  } else {
    const item = scripts()[form.selectedScript.value];
    if (item) $("#strategyTitle").textContent = `Start ${item.label} · ${item.exchange}`;
  }
  $$(".segment-tab", form).forEach(tab => tab.classList.toggle("active", tab.dataset.scope === selectedScope));
  $$(".fno-setting", form).forEach(item => {
    item.classList.toggle("hidden", selectedScope === "EQUITY");
    $$("input, select", item).forEach(input => { input.disabled = selectedScope === "EQUITY"; });
  });
  const allowedProducts = selectedScope === "EQUITY" ? ["CNC", "MIS"] : ["NRML", "MIS"];
  [...form.product.options].forEach(option => { option.disabled = !allowedProducts.includes(option.value); });
  if (!allowedProducts.includes(form.product.value)) form.product.value = selectedScope === "EQUITY" ? "CNC" : "NRML";
  configureStrikeSelection();
  $("#equityBehavior").classList.toggle("hidden", selectedScope !== "EQUITY");
  $("#instrumentCsvHelp").textContent = selectedScope === "EQUITY"
    ? "Required — symbol, exchange, quantity and CNC or MIS product."
    : "Optional — leave blank to use the selected index above.";
  $("#quantityLabel").textContent = selectedScope === "EQUITY"
    ? "Default share quantity"
    : "Default lot size";
  $("#instrumentCsv").placeholder = selectedScope === "EQUITY"
    ? "symbol,exchange,quantity,product\nRELIANCE,NSE,10,CNC\nTCS,NSE,5,CNC"
    : "symbol,lots,product,expiry\nNIFTY,1,NRML,\nBANKNIFTY,1,NRML,";
  renderInstrumentPreview();
}

function configureStrikeSelection() {
  const form = $("#strategyForm");
  const isFno = form.scope.value === "FNO";
  form.sellOptionSelection.disabled = !isFno;
  form.hedgePremiumPercent.disabled = !isFno;
  form.stoplossHedgePremiumPercent.disabled = !isFno;
  configureAmountStopLoss();
}

function configureAmountStopLoss() {
  const form = $("#strategyForm");
  const isFno = form.scope.value === "FNO";
  const enabled = isFno && form.stopLossAmountEnabled.value === "true";
  const button = $("#stopLossAmountToggle");
  button.disabled = !isFno;
  button.setAttribute("aria-pressed", String(enabled));
  button.setAttribute("aria-label", "Enable fixed amount stop loss");
  button.title = enabled ? "Amount stop loss enabled" : "Amount stop loss disabled";
  form.stopLossAmount.disabled = !enabled;
  form.stopLossAmount.required = enabled;
  $("#stopLossAmountHelp").textContent = enabled
    ? "Futures stop distance in price points from entry. The existing futures exit and option conversion apply when hit."
    : "Uses the sold option premium as the futures stop distance.";
}

$("#stopLossAmountToggle").addEventListener("click", () => {
  const form = $("#strategyForm");
  form.stopLossAmountEnabled.value = String(form.stopLossAmountEnabled.value !== "true");
  configureAmountStopLoss();
});

function updateHedgePremiumHelp() {
  const percent = $("#strategyForm").hedgePremiumPercent.value;
  $("#hedgePremiumHelp").textContent = `Target premium: ${percent || 10}% of the sold call/put premium.`;
}

$("#strategyForm").hedgePremiumPercent.addEventListener("input", updateHedgePremiumHelp);

function genericStrikeChoices() {
  return [
    ...Array.from({ length: 10 }, (_, index) => `${10 - index}OTM`),
    "ATM",
    ...Array.from({ length: 10 }, (_, index) => `${index + 1}ITM`),
  ].map(value => ({ value, label: value }));
}

function fillStrikeSelect(select, choices, selected) {
  const options = selected === "SPECIFIC"
    ? [{ value: "SPECIFIC", label: "Specific strike" }, ...choices]
    : choices;
  select.innerHTML = options.map(choice =>
    `<option value="${escapeHtml(choice.value)}">${escapeHtml(choice.label)}</option>`
  ).join("");
  select.value = options.some(choice => choice.value === selected) ? selected : "ATM";
}

function strikeLabel(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "--";
}

function updateSoldStrikeTrigger() {
  const form = $("#strategyForm");
  const button = $("#sellOptionPicker");
  if (!form || !button) return;
  const strike = form.strikeSelection.value === "SPECIFIC" ? form.strikePrice.value : "";
  button.textContent = (strike ? `Specific · ${strikeLabel(strike)}` : (form.sellOptionSelection.value || "ATM")) + (form.expiry.value ? ` · ${form.expiry.value}` : "");
}

const strategyExpiryCache = new Map();
let soldStrikeExpiryRequest = 0;

function strategyExpiryCacheKey(symbol, brokerId) {
  return `${brokerId || ""}|${symbol}|${exchangeDay()}`;
}

function getStrategyExpiries(symbol, brokerId) {
  const key = strategyExpiryCacheKey(symbol, brokerId);
  let cached = strategyExpiryCache.get(key);
  if (!cached || Date.now() - cached.loadedAt >= 5 * 60 * 1000) {
    cached = { loadedAt: Date.now(), values: null };
    const query = new URLSearchParams();
    if (brokerId) query.set("brokerId", brokerId);
    cached.promise = api(`/api/strategies/${encodeURIComponent(symbol)}/expiries?${query}`)
      .then(result => {
        if (!result.expiries?.length) throw new Error("No upcoming option expiries available.");
        cached.values = result.expiries;
        cached.loadedAt = Date.now();
        return cached.values;
      }).catch(error => {
        if (strategyExpiryCache.get(key) === cached) strategyExpiryCache.delete(key);
        throw error;
      });
    strategyExpiryCache.set(key, cached);
  }
  return cached.promise;
}

function renderSoldStrikeExpiries(expiries, selected = "") {
  const select = $("#soldStrikeExpiry");
  select.innerHTML = expiries.map(expiry =>
    `<option value="${escapeHtml(expiry)}">${escapeHtml(expiry)}</option>`).join("");
  select.value = expiries.includes(selected) ? selected : (expiries[0] || "");
  select.disabled = !expiries.length;
}

function syncSoldStrikeExpiries(data) {
  const select = $("#soldStrikeExpiry");
  if (data.expiries?.length) {
    renderSoldStrikeExpiries(data.expiries, data.expiry);
  } else if (select.disabled && data.expiry) {
    // Older responses still identify the current expiry; keep a full list if already loaded.
    renderSoldStrikeExpiries([data.expiry], data.expiry);
  }
}

async function loadSoldStrikeExpiries() {
  const requestId = ++soldStrikeExpiryRequest;
  const form = $("#strategyForm");
  const symbol = form.selectedScript.value;
  const brokerId = state.brokerId;
  const cached = strategyExpiryCache.get(strategyExpiryCacheKey(symbol, brokerId));
  const select = $("#soldStrikeExpiry");
  if (cached?.values && Date.now() - cached.loadedAt < 5 * 60 * 1000) {
    renderSoldStrikeExpiries(cached.values, form.expiry.value);
  }
  try {
    const expiries = await getStrategyExpiries(symbol, brokerId);
    if (requestId !== soldStrikeExpiryRequest || symbol !== form.selectedScript.value || brokerId !== state.brokerId) return;
    renderSoldStrikeExpiries(expiries, select.value || form.expiry.value);
  } catch (error) {
    if (requestId !== soldStrikeExpiryRequest || symbol !== form.selectedScript.value || brokerId !== state.brokerId) return;
    if (!select.disabled) return;
    select.innerHTML = '<option value="">Could not load expiries — reopen to retry</option>';
    $("#soldStrikeQuoteStatus").textContent = `Expiry dates unavailable: ${error.message}`;
  }
}

function renderSoldStrikeChain(centerAtm = false) {
  const chain = $("#soldStrikeChain");
  const data = state.strategyStrikeData;
  if (!chain) return;
  if (data) syncSoldStrikeExpiries(data);
  const allRows = data?.rows || [];
  const atmIndex = allRows.findIndex(row => row.atm);
  const centerIndex = atmIndex >= 0 ? atmIndex : Math.floor(allRows.length / 2);
  const rows = allRows.slice(Math.max(0, centerIndex - 10), centerIndex + 11);
  if (!rows.length) {
    $("#soldStrikeApply").disabled = true;
    $("#soldStrikeSelection").textContent = "No strike selected";
    chain.innerHTML = `<p class="subtle" style="padding:18px">Loading live option prices…</p>`;
    return;
  }
  const selected = String(state.soldStrikeDraft || "");
  const optionLtp = (leg, strike, side) => `<div class="sold-option-name"><strong data-sold-ltp="${escapeHtml(`${strike}|${side}`)}">LTP ${escapeHtml(leg?.ltp == null ? "--" : marketNumber(leg.ltp))}</strong></div>`;
  chain.innerHTML = `<div class="sold-strike-chain-head"><span>Calls · LTP</span><span>Strike</span><span>Puts · LTP</span></div>${rows.map(row => {
    const value = String(row.strike);
    const checked = value === selected;
    return `<div class="sold-strike-row${checked ? " selected" : ""}${row.atm ? " atm" : ""}" data-strike-row="${escapeHtml(value)}" role="button" tabindex="0" aria-label="Select strike ${escapeHtml(strikeLabel(row.strike))}">
      <div class="sold-strike-cell call">${optionLtp(row.call, row.strike, "call")}</div>
      <div class="sold-strike-price">${checked ? "<b class=\"selected-badge\">SELECTED</b>" : row.atm ? "<b>ATM</b>" : ""}<strong>${escapeHtml(strikeLabel(row.strike))}</strong></div>
      <div class="sold-strike-cell put">${optionLtp(row.put, row.strike, "put")}</div>
    </div>`;
  }).join("")}`;
  $("#soldStrikeMeta").textContent = `${data.instrument || "Index"} · ${data.expiry || "Current expiry"} · Reference ${marketNumber(data.referencePrice)}. Select one exact strike for the sold CE/PE option.`;
  $("#soldStrikeSelection").textContent = selected ? `Selected strike: ${strikeLabel(selected)}` : "No strike selected";
  $("#soldStrikeApply").disabled = !selected;
  if (centerAtm) requestAnimationFrame(() => chain.querySelector(".sold-strike-row.atm")?.scrollIntoView({ block: "center" }));
}

async function loadStrategyStrikes() {
  const form = $("#strategyForm");
  if (form.scope.value !== "FNO") return;
  void getStrategyExpiries(form.selectedScript.value, state.brokerId).catch(() => {});
  state.strategyStrikeData = null;
  const requestId = ++state.strikeRequest;
  const soldValue = form.sellOptionSelection.value || "ATM";
  const loading = [{ value: "", label: "Loading current strikes…" }];
  fillStrikeSelect(form.sellOptionSelection, loading, "");
  form.sellOptionSelection.disabled = true;
  $("#strikeSelectionHelp").textContent = "Loading strikes for the selected index…";
  try {
    const query = new URLSearchParams({ expiry: form.expiry.value || "" });
    if (state.brokerId) query.set("brokerId", state.brokerId);
    const result = await api(`/api/strategies/${encodeURIComponent(form.selectedScript.value)}/strikes?${query}`);
    if (requestId !== state.strikeRequest) return;
    fillStrikeSelect(form.sellOptionSelection, result.choices, soldValue);
    $("#strikeSelectionHelp").textContent = `${result.instrument} · ${result.expiry} expiry · reference ${marketNumber(result.referencePrice)}. CE and PE strikes are shown because the traded option side follows the signal direction.`;
    state.strategyStrikeData = result;
    updateSoldStrikeTrigger();
  } catch (error) {
    if (requestId !== state.strikeRequest) return;
    const choices = genericStrikeChoices();
    fillStrikeSelect(form.sellOptionSelection, choices, soldValue);
    $("#strikeSelectionHelp").textContent = `Live strike prices unavailable: ${error.message}`;
    state.strategyStrikeData = null;
    updateSoldStrikeTrigger();
  } finally {
    if (requestId === state.strikeRequest) configureStrikeSelection();
  }
}

let soldStrikeQuoteTimer = null;
let soldStrikeQuoteController = null;
let soldStrikeQuoteSession = 0;

function stopSoldStrikeQuotes() {
  ++soldStrikeQuoteSession;
  clearTimeout(soldStrikeQuoteTimer);
  soldStrikeQuoteTimer = null;
  soldStrikeQuoteController?.abort();
  soldStrikeQuoteController = null;
}

function startSoldStrikeQuotes() {
  stopSoldStrikeQuotes();
  const session = soldStrikeQuoteSession;
  const form = $("#strategyForm");
  const symbol = form.selectedScript.value;
  const brokerId = state.brokerId;
  const expiry = $("#soldStrikeExpiry").value || "";
  async function refresh() {
    if (session !== soldStrikeQuoteSession || $("#soldStrikeModal").classList.contains("hidden")) return;
    const controller = new AbortController();
    soldStrikeQuoteController = controller;
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const query = new URLSearchParams({ expiry });
      if (brokerId) query.set("brokerId", brokerId);
      const result = await api(`/api/strategies/${encodeURIComponent(symbol)}/strikes?${query}`, { signal: controller.signal, cache: "no-store" });
      if (session !== soldStrikeQuoteSession || symbol !== form.selectedScript.value) return;
      const previous = state.strategyStrikeData;
      state.strategyStrikeData = result;
      syncSoldStrikeExpiries(result);
      if (state.soldStrikeDraft && !(result.rows || []).some(row => String(row.strike) === String(state.soldStrikeDraft))) {
        state.soldStrikeDraft = "";
      }
      // Keep rows, focus, scroll and the draft selection steady while LTP changes.
      const sameRows = previous?.instrument === result.instrument && previous?.expiry === result.expiry &&
        JSON.stringify((previous.rows || []).map(row => [row.strike, row.atm])) === JSON.stringify((result.rows || []).map(row => [row.strike, row.atm]));
      if (!sameRows || !$("#soldStrikeChain [data-sold-ltp]")) renderSoldStrikeChain(false);
      else {
        const prices = new Map((result.rows || []).flatMap(row => [
          [`${row.strike}|call`, row.call?.ltp], [`${row.strike}|put`, row.put?.ltp],
        ]));
        $$("#soldStrikeChain [data-sold-ltp]").forEach(cell => {
          const price = prices.get(cell.dataset.soldLtp);
          cell.textContent = `LTP ${price == null ? "--" : marketNumber(price)}`;
        });
        $("#soldStrikeMeta").textContent = `${result.instrument} · ${result.expiry} · Reference ${marketNumber(result.referencePrice)}. Select one exact strike for the sold CE/PE option.`;
      }
      $("#soldStrikeQuoteStatus").textContent = `Live LTP · Updated ${tickTime(new Date().toISOString())} · Refreshing every 2 seconds`;
    } catch (error) {
      if (session === soldStrikeQuoteSession) $("#soldStrikeQuoteStatus").textContent = `Prices could not refresh: ${error.name === "AbortError" ? "Request timed out" : error.message}. Retrying…`;
    } finally {
      clearTimeout(timeout);
      if (session === soldStrikeQuoteSession && !$("#soldStrikeModal").classList.contains("hidden")) soldStrikeQuoteTimer = setTimeout(refresh, 2000);
    }
  }
  $("#soldStrikeQuoteStatus").textContent = "Loading live prices…";
  void refresh();
}

function tradeCsvMessage(message = "", type = "danger") {
  const target = $("#tradeCsvMessage");
  target.textContent = message;
  target.className = message ? type : "";
}

function renderTradeCsvControls() {
  const input = $("#tradeCsvDate");
  const retention = state.data?.tradeCsv || {};
  const today = retention.maxDate || exchangeDay();
  input.min = retention.minDate || "";
  input.max = today;
  if (!input.value) input.value = today;
}

function tradeBookCsv(rows, runDay) {
  const columns = [
    ["fill_timestamp", "Date / Time"], ["tradingsymbol", "Symbol"],
    ["transaction_type", "Side"], ["quantity", "Qty"],
    ["average_price", "Price"], ["trade_id", "Trade ID"], ["source", "Source"],
  ];
  const dayRows = (rows || []).filter(row => {
    if (!row.fill_timestamp) return false;
    const date = parseBookTimestamp(row.fill_timestamp);
    return !Number.isNaN(date.getTime()) && new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit",
    }).format(date) === runDay;
  });
  if (!dayRows.length) return "";
  const quote = value => `"${String(value ?? "").replaceAll('"', '""')}"`;
  return [columns.map(([, label]) => quote(label)).join(","), ...dayRows.map(row => columns.map(([key]) => quote(row[key])).join(","))].join("\r\n");
}

function setBacktestScope(scope) {
  const form = $("#backtestForm");
  const selectedScope = scope === "EQUITY" ? "EQUITY" : "FNO";
  form.scope.value = selectedScope;
  $$(".backtest-segment-tab", form).forEach(tab => {
    const active = tab.dataset.scope === selectedScope;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", String(active));
  });
  $$(".backtest-fno", form).forEach(item => item.classList.toggle("hidden", selectedScope !== "FNO"));
  $$(".backtest-equity", form).forEach(item => item.classList.toggle("hidden", selectedScope !== "EQUITY"));
  form.selectedScript.disabled = selectedScope !== "FNO";
  form.exchange.disabled = selectedScope !== "EQUITY";
  form.symbol.disabled = selectedScope !== "EQUITY";
  form.symbol.required = selectedScope === "EQUITY";
  $("#backtestTitle").textContent = `Backtest ${selectedScope === "FNO" ? "F&O" : "Equity"} EMA Strategy`;
  $("#backtestQuantityLabel").textContent = selectedScope === "FNO" ? "Lots (proxy multiplier)" : "Share quantity";
  $("#backtestHelp").textContent = selectedScope === "FNO"
    ? "F&O is simulated as a directional underlying-price proxy. Historical option premium, futures basis, brokerage, taxes, spread and slippage are excluded."
    : "Equity uses the strategy's long-only EMA cross and percentage stop rules. Brokerage, taxes, spread and slippage are excluded.";
  $("#backtestError").classList.add("hidden");
  $("#backtestResults").classList.add("hidden");
}

function openBacktest(card = null) {
  const form = $("#backtestForm");
  const scope = card?.dataset.scope === "EQUITY" ? "EQUITY" : "FNO";
  const strategyKey = card?.dataset.key || (scope === "EQUITY" ? "EQUITY" : "NIFTY50");
  const saved = state.data?.strategies?.[strategyKey]?.config || {};
  const end = exchangeDay();
  const startDate = new Date(`${end}T12:00:00`);
  startDate.setDate(startDate.getDate() - 30);
  form.reset();
  form.startDate.value = startDate.toISOString().slice(0, 10);
  form.endDate.value = end;
  form.timeframe.value = String((saved.timeframes || [5])[0]);
  form.emaLength.value = String(saved.emaLength || 50);
  form.stopLossPercent.value = String(saved.stopLossPercent || 2);
  form.quantity.value = String(saved.quantity || 1);
  form.startTime.value = saved.startTime || "09:15";
  form.entryCutoffTime.value = saved.entryCutoffTime || "15:00";
  if (scope === "FNO") form.selectedScript.value = saved.scriptKey || "NIFTY50";
  const equity = (saved.instruments || [])[0] || {};
  form.exchange.value = equity.equityExchange || equity.optionExchange || "NSE";
  form.symbol.value = equity.equitySymbol || equity.underlying || "";
  setBacktestScope(scope);
  openModal("backtestModal");
}

function renderBacktest(result) {
  const summary = result.summary || {};
  $$('[data-result]', $("#backtestResults")).forEach(item => {
    const key = item.dataset.result;
    if (key === "winRate") item.textContent = `${Number(summary[key] || 0).toFixed(2)}%`;
    else if (["netPnl", "maxDrawdown"].includes(key)) item.textContent = money(summary[key]);
    else item.textContent = marketNumber(summary[key] || 0);
  });
  $("#backtestNote").textContent = `${result.note || ""} ${summary.candles || 0} candles evaluated.`;
  const trades = result.trades || [];
  $("#backtestTrades").innerHTML = trades.length ? trades.map(trade => {
    const pnlClass = Number(trade.pnl) >= 0 ? "positive" : "negative";
    return `<tr><td>${escapeHtml(new Date(trade.entry_time).toLocaleString("en-IN"))}</td><td>${escapeHtml(new Date(trade.exit_time).toLocaleString("en-IN"))}</td><td>${escapeHtml(trade.direction)}</td><td>${marketNumber(trade.entry_price)}</td><td>${marketNumber(trade.exit_price)}</td><td>${escapeHtml(trade.exit_reason)}</td><td class="${pnlClass}">${marketNumber(trade.points)}</td><td class="${pnlClass}">${money(trade.pnl)}</td></tr>`;
  }).join("") : '<tr><td class="empty" colspan="8">No completed EMA crossover trades in this period.</td></tr>';
  $("#backtestResults").classList.remove("hidden");
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", "X-Dashboard-User": window.DASHBOARD_USER || "", ...(options.headers || {}) },
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {}
  if (response.status === 401) {
    location.href = "/login";
    throw new Error("Session expired");
  }
  if (response.status === 409 && payload.error === "Account changed. Reload this dashboard.") {
    location.reload();
    throw new Error(payload.error);
  }
  if (!response.ok) throw new Error(payload.error || "Request failed");
  return payload;
}

function renderBrokers() {
  const brokers = state.data.brokers || [];
  const ready = brokers.filter(item => item.initialized && item.broker === "zerodha");
  if (!state.brokerId && ready.length) state.brokerId = ready[0].id;
  if (state.brokerId && !ready.some(item => item.id === state.brokerId)) state.brokerId = ready[0]?.id || null;
  const selected = brokers.find(item => item.id === state.brokerId) || ready[0];
  $("#brokerMetric").textContent = selected?.initialized ? selected.name : "Not connected";
  $("#brokerDetail").textContent = selected?.initialized ? "Zerodha session verified" : "Initialize broker to continue";
  $("#brokerButtonText").textContent = selected?.name || brokers[0]?.name || "Add Broker";
  $("#brokerMenuButton").classList.toggle("connected", Boolean(selected?.initialized));
  const labels = { zerodha: "Zerodha", kotak: "Kotak Neo" };
  const items = brokers.filter(b => b.broker === "zerodha").map(b => {
    const isDataBroker = b.broker === "zerodha";
    const action = isDataBroker
      ? (b.initialized ? `<button class="menu-action select-broker" data-id="${b.id}">${state.brokerId === b.id ? "Active" : "Use"}</button>` : `<a class="menu-action" href="/brokers/${b.id}/initialize">Initialize</a>`)
      : `<span class="menu-action">Order ready</span>`;
    return `<div class="broker-menu-item"><div class="broker-menu-main"><span class="broker-logo">${escapeHtml((labels[b.broker] || "B")[0])}</span><div><strong>${escapeHtml(b.name)}</strong><small>${escapeHtml(labels[b.broker] || b.broker)} · ${isDataBroker ? (b.initialized ? "Market data connected" : "Initialization required") : "Live orders"}</small></div></div><div class="broker-menu-actions">${action}<button class="menu-action delete delete-broker" data-id="${b.id}" title="Delete">×</button></div></div>`;
  }).join("");
  $("#brokerMenu").innerHTML = items + `<button class="add-broker-menu" data-open="brokerModal" data-broker-type="zerodha">+ Add Zerodha</button>`;
  renderExecutionBrokers();
}

function renderExecutionBrokers() {
  const brokers = (state.data?.brokers || []).filter(item => item.broker === "kotak");
  const labels = { kotak: "Kotak Neo" };
  const target = $("#executionBrokerList");
  const menu = $("#orderBrokerMenu");
  const initialized = brokers.filter(item => item.initialized);
  $("#orderBrokerButton")?.classList.toggle("connected", initialized.length > 0);
  if (menu) {
    const menuItems = brokers.map(item => `
      <div class="broker-menu-item">
        <div class="broker-menu-main">
          <span class="broker-logo">K</span>
          <div><strong>${escapeHtml(item.name)}</strong><small>Kotak Neo · ${item.initialized ? "Initialized" : escapeHtml(item.health?.error || "Initialization required")}</small></div>
        </div>
        <div class="broker-menu-actions">
          ${item.initialized
            ? `<span class="menu-action broker-active">Active</span><button class="menu-action initialize-kotak" data-id="${item.id}">Reinitialize</button>`
            : `<button class="menu-action initialize-kotak" data-id="${item.id}">Initialize</button>`}
          <button class="menu-action delete delete-broker" data-id="${item.id}" title="Delete">×</button>
        </div>
      </div>`).join("");
    menu.innerHTML = menuItems + '<button class="add-broker-menu" type="button" data-open="brokerModal" data-broker-type="kotak">+ Connect Kotak Neo</button>';
  }
  if (!target) return;
  target.innerHTML = brokers.length ? brokers.map(item => `
    <article class="execution-broker-item ${item.initialized ? "" : "not-initialized"}">
      <span class="broker-logo">${escapeHtml(labels[item.broker][0])}</span>
      <div><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(labels[item.broker])} · ${item.initialized ? "Initialized for live orders" : escapeHtml(item.health?.error || "Initialization required")}</small></div>
      ${item.initialized
        ? `<span class="execution-state ready">Active</span><button class="execution-state initialize-broker initialize-kotak" data-id="${item.id}">Reinitialize</button>`
        : `<button class="execution-state initialize-broker initialize-kotak" data-id="${item.id}">Initialize</button>`}
      <button class="icon-button delete-broker" data-id="${item.id}" title="Delete broker">×</button>
    </article>`).join("") : `<div class="execution-empty">No external live-order broker configured.</div>`;
}

function renderStrategies() {
  const runs = state.data?.strategies || {};
  const active = Object.values(runs).filter(run => run?.active).length;
  $$(".strategy-card").forEach(card => {
    const key = card.dataset.key;
    const intendedScope = card.dataset.scope || "FNO";
    const run = runs[key];
    const runScope = run?.config?.scope || "FNO";
    const matchesScope = Boolean(run?.config && runScope === intendedScope);
    const isActive = Boolean(run?.active);
    const isThisCardActive = isActive && matchesScope;
    if (intendedScope === "FNO") {
      let emaMetric = $(".strategy-ema", card);
      if (!emaMetric) {
        emaMetric = document.createElement("div");
        emaMetric.className = "strategy-ema";
        emaMetric.innerHTML = '<span class="strategy-ema-label">EMA 50</span><strong class="strategy-ema-value">--</strong>';
        $(".strategy-info", card).append(emaMetric);
      }
      const savedState = state.data?.levels?.[key];
      const tradingDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
      const savedEma = matchesScope && isThisCardActive
        && savedState?.trade_date === tradingDate
        ? savedState.daily_ema50 : null;
      $(".strategy-ema-label", card).textContent = `EMA ${savedEma?.length || run?.config?.emaLength || 50}${savedEma?.timeframe ? ` · ${savedEma.timeframe}` : ""}`;
      $(".strategy-ema-value", card).textContent = marketNumber(savedEma?.current_ema);
    }
    const status = $(".status", card);
    status.textContent = isThisCardActive
      ? (run?.status || "Running")
      : (isActive ? `${runScope === "EQUITY" ? "Equity" : "F&O"} active` : "Inactive");
    status.className = `status ${isThisCardActive ? "running" : "idle"}`;
    const startButton = $(".start", card);
    const exitButton = $(".exit", card);
    const stopButton = $(".stop", card);
    if (startButton) startButton.disabled = isActive;
    if (exitButton) exitButton.disabled = !(matchesScope && (isActive || run?.recoverableExit));
    if (stopButton) stopButton.disabled = !isThisCardActive;
    if (matchesScope) {
      const selectedScript = scripts()[run.config.scriptKey] || {};
      const scriptLabel = run.config.symbol || selectedScript.label || key;
      const optionExchange = run.config.optionExchange || selectedScript.exchange || "--";
      $(".script-exchange", card).textContent = run.config.scope === "EQUITY"
        ? `${scriptLabel} · Equity`
        : `${scriptLabel} · ${optionExchange} options`;
      const executionBroker = run.config.executionBroker || "zerodha";
      const brokerLabel = { zerodha: "Zerodha", kotak: "Kotak Neo" }[executionBroker] || executionBroker;
      $(".mode", card).textContent = run.config.mode === "live" ? `Live · ${brokerLabel}` : "Paper";
      const timeframeLabel = (run.config.timeframes || []).map(value => Number(value) === 1440 ? "Day" : `${value}m`).join(", ") || "Not set";
      $(".risk", card).textContent = `EMA ${run.config.emaLength || 50} · ${timeframeLabel}`;
      const orderError = String(run.lastOrderError || "").trim();
      const summary = $(".strategy-summary", card);
      const detail = $(".strategy-detail", card);
      const instrumentCount = (run.config.instruments || [run.config]).length;
      summary.textContent = orderError ? "Order rejected" : (isThisCardActive ? `${instrumentCount} instrument${instrumentCount === 1 ? "" : "s"} running` : "Last configuration saved");
      detail.textContent = orderError
        ? `${brokerLabel}: ${orderError}`
        : (isThisCardActive ? `${run.config.scope === "EQUITY" ? "Equity long" : "F&O basket"} · Starts ${run.config.startTime || "09:15"}${Number(run.config.stopLossPercent) > 0 ? ` · SL ${run.config.stopLossPercent}%` : ""}` : "Choose an instrument and timeframe to start again.");
      summary.classList.toggle("order-error", Boolean(orderError));
      detail.classList.toggle("order-error", Boolean(orderError));
    } else {
      $(".script-exchange", card).textContent = intendedScope === "EQUITY"
        ? "NSE / BSE equities"
        : `${indexes()[key]?.exchange || "--"} options`;
      $(".mode", card).textContent = "Paper";
      $(".risk", card).textContent = "Not set";
      $(".strategy-summary", card).textContent = "Ready to configure";
      $(".strategy-detail", card).textContent = intendedScope === "EQUITY"
        ? "Upload a symbol list and choose your execution settings."
        : "Choose an index, strike and timeframe to start.";
      $(".strategy-summary", card).classList.remove("order-error");
      $(".strategy-detail", card).classList.remove("order-error");
    }
  });
  $("#activeMetric").textContent = active;
  renderStopLoss();
  renderConsole();
}

function renderStopLoss() {
  const runs = Object.values(state.data?.strategies || {});
  const stops = runs.flatMap(run => run?.stopLosses || []).filter(item => item?.active);
  const value = $("#stopLossMetric");
  const detail = $("#stopLossDetail");
  value.className = "";
  if (!stops.length) {
    value.textContent = "--";
    detail.textContent = "No open position";
    return;
  }
  const hit = stops.filter(stop => stop.kind === "STOPLOSS_STRADDLE");
  if (hit.length) {
    value.textContent = hit.length === stops.length ? "HIT" : `${hit.length} HIT`;
    value.className = "negative";
    detail.textContent = `${stops.length} open · futures-stop option conversion active`;
    return;
  }
  const stop = stops[0];
  if (stops.length > 1) {
    value.textContent = `${stops.length} Active`;
    detail.textContent = stops.map(item => `${item.symbol}: ${item.value == null ? "--" : marketNumber(item.value)}`).join(" · ");
    return;
  }
  if (stop.value == null) {
    value.textContent = "--";
    detail.textContent = "No stop loss configured";
    return;
  }
  value.textContent = marketNumber(stop.value);
  value.className = "negative";
  detail.textContent = `${stop.direction || "Directional"} futures trigger`;
}

function notifyNewLiveOrders() {
  const messages = Object.values(state.data?.strategies || {})
    .flatMap(run => run?.logs || [])
    .filter(line => String(line).includes("ORDER PLACED mode=LIVE broker=KOTAK"));
  if (!state.liveOrderNotificationsReady) {
    messages.forEach(message => state.seenLiveOrderMessages.add(message));
    state.liveOrderNotificationsReady = true;
    return;
  }
  messages.forEach(message => {
    if (state.seenLiveOrderMessages.has(message)) return;
    state.seenLiveOrderMessages.add(message);
    const detail = String(message).split("broker=KOTAK", 2)[1]?.trim() || "Order accepted";
    notice(`Kotak live order placed: ${detail}`, "success");
  });
}

function renderConsole() {
  const logs = state.data?.strategies?.[state.consoleKey]?.logs || [];
  $("#strategyConsole").textContent = logs.length ? logs.join("\n") : "No strategy activity yet.";
  $$(".console-tab").forEach(tab => tab.classList.toggle("active", tab.dataset.key === state.consoleKey));
}

function renderMarketFeed() {
  const feed = state.marketFeed;
  const config = state.data?.strategies?.[state.marketKey]?.config;
  const selected = config ? { label: config.symbol, token: config.token } : indexes()[state.marketKey];
  const latest = feed?.latestTick || null;
  const ema = feed?.liveEma || null;
  $("#ltpLabel").textContent = selected ? `${selected.label} · Token ${selected.token || "N/A"}` : "Waiting for broker";
  $("#ltpValue").textContent = marketNumber(latest?.last_price);
  $("#ltpStatus").textContent = feed ? (feed.connected ? "Connected" : "Disconnected") : "Disconnected";
  $("#ltpStatus").className = feed?.connected ? "connected" : "disconnected";
  $("#ltpTime").textContent = latest ? `Last tick ${tickTime(latest.received_at || latest.exchange_timestamp)}` : (feed?.lastError || "No ticks yet");
  $("#emaValue").textContent = marketNumber(ema?.currentEma);
  $("#emaLabel").textContent = `Live EMA ${ema?.length || config?.emaLength || 50} · ${ema?.timeframe || "Selected timeframe"}`;
  $("#emaPosition").textContent = ema?.position ? `Price ${ema.position.toLowerCase()} EMA` : "Waiting for EMA baseline";
  $("#emaPosition").className = ema?.position === "ABOVE" ? "connected" : (ema?.position === "BELOW" ? "disconnected" : "");
  $("#emaDistance").textContent = ema?.relation == null ? "Start the strategy to initialize EMA 50" : `Distance ${ema.relation >= 0 ? "+" : ""}${marketNumber(ema.relation)} · Tick ${tickTime(ema.updatedAt)}`;
}

async function loadDashboard() {
  try {
    state.data = await api("/api/dashboard");
    notifyNewLiveOrders();
    renderBrokers();
    renderStrategies();
    renderTradeCsvControls();
    if (state.brokerId) await loadBooks(false);
    await loadMarketFeed(false);
  } catch (error) {
    notice(error.message);
  }
}

async function loadBooks(showError = true) {
  if (!state.brokerId) {
    state.books = { positions: [], orders: [], trades: [] };
    state.booksLoaded = false;
    state.booksError = "";
    return renderBook();
  }
  try {
    const data = await api(`/api/books?brokerId=${state.brokerId}`);
    state.books = stabilizeBooks(data);
    state.booksLoaded = true;
    state.booksError = data.error ? "Some broker data is unavailable. Showing available activity." : "";
    $("#pnlMetric").textContent = money(data.totalPnl);
    $("#pnlMetric").className = Number(data.totalPnl) >= 0 ? "positive" : "negative";
    $("#pnlDetail").textContent = `Live: Closed ${money(data.liveRealizedPnl)} · Open ${money(data.liveUnrealizedPnl)} | Paper: Closed ${money(data.paperRealizedPnl)} · Open ${money(data.paperUnrealizedPnl)}`;
    $("#ordersMetric").textContent = (data.orders || []).length;
    renderBook();
  } catch (error) {
    if (showError) notice(error.message);
    state.books = { positions: [], orders: [], trades: [] };
    state.booksLoaded = false;
    state.booksError = "Books could not be loaded. Use Refresh to try again.";
    renderBook();
  }
}

async function loadPositionLtps() {
  if (!state.brokerId || !state.books?.positions?.length) return;
  try {
    const data = await api(`/api/position-ltps?brokerId=${state.brokerId}`);
    const prices = data.prices || {};
    let totalDelta = 0;
    let liveDelta = 0;
    let paperDelta = 0;
    state.books.positions.forEach(position => {
      const tick = prices[String(position.instrument_token || "")];
      if (!tick || tick.last_price == null) return;
      const oldPnl = Number(position.pnl || 0);
      const realized = Number(position.realised || position.realized || 0);
      const newPnl = realized + (Number(tick.last_price) - Number(position.average_price || 0)) * Number(position.quantity || 0);
      const delta = newPnl - oldPnl;
      position.last_price = Number(tick.last_price);
      position.pnl = newPnl;
      position.ltp_source = "WebSocket";
      totalDelta += delta;
      if (position.source === "Paper") paperDelta += delta;
      else liveDelta += delta;
    });
    state.books.totalPnl = Number(state.books.totalPnl || 0) + totalDelta;
    state.books.liveUnrealizedPnl = Number(state.books.liveUnrealizedPnl || 0) + liveDelta;
    state.books.paperUnrealizedPnl = Number(state.books.paperUnrealizedPnl || 0) + paperDelta;
    $("#pnlMetric").textContent = money(state.books.totalPnl);
    $("#pnlMetric").className = state.books.totalPnl >= 0 ? "positive" : "negative";
    $("#pnlDetail").textContent = `Live: Closed ${money(state.books.liveRealizedPnl)} · Open ${money(state.books.liveUnrealizedPnl)} | Paper: Closed ${money(state.books.paperRealizedPnl)} · Open ${money(state.books.paperUnrealizedPnl)}`;
    if (["positions", "pnl"].includes(state.tab)) renderBook();
  } catch (_) {
    // The regular five-second books refresh remains the fallback.
  }
}

async function loadMarketFeed(showError = false) {
  const config = state.data?.strategies?.[state.marketKey]?.config;
  const selected = config ? {
    token: config.token,
    underlying: config.underlying,
    label: config.symbol,
    exchange: config.optionExchange,
  } : indexes()[state.marketKey];
  if (!state.brokerId || !selected?.token) {
    state.marketFeed = null;
    renderMarketFeed();
    return;
  }
  try {
    state.marketFeed = await api(`/api/market-feed?brokerId=${state.brokerId}&key=${encodeURIComponent(state.marketKey)}&token=${encodeURIComponent(selected.token)}&underlying=${encodeURIComponent(selected.underlying)}&label=${encodeURIComponent(selected.label)}&exchange=${encodeURIComponent(selected.exchange || "")}`);
  } catch (error) {
    state.marketFeed = { connected: false, lastError: error.message, latestTick: null, ticks: [] };
    if (showError) notice(error.message);
  }
  renderMarketFeed();
}

const columns = {
  positions: [["opened_at", "Date / Time"], ["product", "Product"], ["tradingsymbol", "Instrument"], ["quantity", "Qty."], ["average_price", "Avg."], ["last_price", "LTP"], ["stoploss", "SL"], ["pnl", "P&L"], ["position_actions", "Actions"]],
  pnl: [["tradingsymbol", "Instrument"], ["product", "Product"], ["realized", "Realized P&L"], ["unrealized", "Unrealized P&L"], ["total", "Total P&L"]],
  orders: [["order_timestamp", "Date / Time"], ["tradingsymbol", "Symbol"], ["transaction_type", "Side"], ["quantity", "Qty"], ["order_type", "Type"], ["price", "Limit price"], ["average_price", "Avg price"], ["stoploss", "SL"], ["status", "Status"], ["source", "Source"], ["actions", "Actions"]],
  trades: [["fill_timestamp", "Date / Time"], ["tradingsymbol", "Symbol"], ["transaction_type", "Side"], ["quantity", "Qty"], ["average_price", "Price"], ["stoploss", "SL"], ["trade_id", "Trade ID"], ["source", "Source"]],
};

function stabilizeBooks(data) {
  const stableSort = (rows, timeKey, idKey) => [...(rows || [])].sort((left, right) => {
    const leftKey = `${left[timeKey] || ""}|${left.source || ""}|${left[idKey] || ""}|${left.tradingsymbol || ""}`;
    const rightKey = `${right[timeKey] || ""}|${right.source || ""}|${right[idKey] || ""}|${right.tradingsymbol || ""}`;
    return rightKey.localeCompare(leftKey);
  });
  return {
    ...data,
    orders: stableSort(data.orders, "order_timestamp", "order_id"),
    trades: stableSort(data.trades, "fill_timestamp", "trade_id"),
    positions: [...(data.positions || [])].sort((left, right) =>
      `${left.source || ""}|${left.exchange || ""}|${left.tradingsymbol || ""}`.localeCompare(
        `${right.source || ""}|${right.exchange || ""}|${right.tradingsymbol || ""}`
      )
    ),
  };
}

const bookNumericColumns = new Set(["quantity", "average_price", "last_price", "price", "stoploss", "pnl", "realized", "unrealized", "total"]);
const bookModeRows = rows => (rows || []).filter(row => state.bookMode === "paper" ? row.source === "Paper" : row.source !== "Paper");
const pnlRowKey = row => JSON.stringify([row.source || "Zerodha Live", String(row.broker_id || ""), row.exchange || "", row.tradingsymbol || "", row.product || ""]);
const pnlClass = value => Number(value) > 0 ? "positive" : Number(value) < 0 ? "negative" : "muted-cell";

function currentPnlRows() {
  const groups = new Map((state.books.pnlRows || []).map(row => [pnlRowKey(row), { ...row, unrealized: 0 }]));
  (state.books.positions || []).forEach(position => {
    const key = pnlRowKey(position);
    if (!groups.has(key)) groups.set(key, { ...position, realized: Number(position.realised ?? position.realized ?? 0), unrealized: 0 });
    groups.get(key).unrealized += Number(position.pnl || 0) - Number(position.realised ?? position.realized ?? 0);
  });
  return [...groups.values()].map(row => ({ ...row, total: Number(row.realized || 0) + Number(row.unrealized || 0) }));
}

function parseBookTimestamp(value) {
  if (!value) return null;
  let text = String(value).trim();
  const local = text.match(/^(\d{2})[-/ ]([A-Za-z]{3}|\d{2})[-/ ](\d{4})[ T](\d{2}:\d{2}:\d{2})$/);
  if (local) {
    const month = /^\d+$/.test(local[2]) ? local[2] : String(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].indexOf(local[2].toLowerCase()) + 1).padStart(2, "0");
    text = `${local[3]}-${month}-${local[1]}T${local[4]}`;
  }
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$/i);
  if (!match) return null;
  const parts = match.slice(1, 7).map(Number);
  const calendar = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], parts[3], parts[4], parts[5]));
  if ([calendar.getUTCFullYear(), calendar.getUTCMonth() + 1, calendar.getUTCDate(), calendar.getUTCHours(), calendar.getUTCMinutes(), calendar.getUTCSeconds()].some((value, i) => value !== parts[i])) return null;
  const zone = (match[8] || "+05:30").replace(/^([+-]\d{2})(\d{2})$/, "$1:$2");
  const date = new Date(`${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:${match[6]}${match[7] || ""}${zone}`);
  return Number.isNaN(date.getTime()) ? null : date;
}

function bookDateParts(value) {
  const date = parseBookTimestamp(value);
  if (!date) return null;
  return {
    iso: date.toISOString(),
    date: date.toLocaleDateString("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric" }),
    time: `${date.toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })} IST`,
  };
}
const bookDateText = value => { const parts = bookDateParts(value); return parts ? `${parts.date}, ${parts.time}` : "—"; };
const bookDateCell = value => { const parts = bookDateParts(value); return parts ? `<time datetime="${parts.iso}" class="book-timestamp"><span>${parts.date}</span><small>${parts.time}</small></time>` : '<span class="muted-cell">—</span>'; };
const bookDisplay = value => value == null || value === "" ? "—" : String(value);
const bookPrice = value => value == null || value === "" ? "—" : marketNumber(value);
const bookDetailKey = row => state.tab === "positions" ? positionRowKey(row) : orderRowKey(row);

function bookDetailsSection(title, values) {
  return `<section class="book-details-section"><h3>${title}</h3><dl>${values.map(([label, value]) => `<div><dt>${label}</dt><dd>${escapeHtml(bookDisplay(value))}</dd></div>`).join("")}</dl></section>`;
}

function showBookDetails(kind, key) {
  const row = (state.books[kind] || []).find(item => (kind === "positions" ? positionRowKey(item) : orderRowKey(item)) === key);
  if (!row) return notice("This entry is no longer available. Refresh the books.");
  state.bookDetails = { kind, key };
  renderBookDetails();
  openModal("positionInfoModal");
  $("[data-close]", $("#positionInfoModal")).focus();
}

function renderBookDetails() {
  if (!state.bookDetails) return;
  const { kind, key } = state.bookDetails;
  const isPosition = kind === "positions";
  const row = (state.books[kind] || []).find(item => (isPosition ? positionRowKey(item) : orderRowKey(item)) === key);
  if (!row) {
    $("#positionInfoContent").innerHTML = '<p class="book-details-unavailable">This entry is no longer in the latest books. Close this view and refresh.</p>';
    return;
  }
  $("#positionInfoTitle").textContent = row.tradingsymbol || "Instrument details";
  $("#bookDetailsType").textContent = isPosition ? "Position details" : "Order details";
  const status = isPosition ? (Number(row.quantity) === 0 ? "Closed" : Number(row.quantity) > 0 ? "Long · Open" : "Short · Open") : row.status || "Unknown";
  $("#bookDetailsBadges").innerHTML = [row.exchange, row.product, row.source || "Zerodha Live", status].filter(Boolean).map(value => `<span>${escapeHtml(value)}</span>`).join("");
  const broker = state.data?.brokers?.find(item => String(item.id) === String(row.broker_id));
  const account = broker?.name || (row.broker_id ? `Account #${row.broker_id}` : "—");
  let content;
  if (isPosition) {
    const realized = Number(row.realised ?? row.realized ?? 0);
    const stop = row.stoploss || row.trigger_price;
    content = `<div class="book-detail-metrics"><article><span>Position P&amp;L</span><strong class="${pnlClass(row.pnl)}">${money(row.pnl)}</strong></article><article><span>Net quantity</span><strong>${Number(row.quantity || 0).toLocaleString("en-IN")}</strong></article><article><span>Last traded price</span><strong>${bookPrice(row.last_price)}</strong></article></div>`;
    content += bookDetailsSection("Position", [["Average entry price", bookPrice(row.average_price)], ["Realized P&L", money(realized)], ["Unrealized P&L", money(Number(row.pnl || 0) - realized)], ["Stop loss", Number(stop) > 0 ? bookPrice(stop) : "—"], ["Stop loss basis", row.stoploss_basis], ["Product", row.product]]);
    content += bookDetailsSection("Timing & account", [["Opened", bookDateText(row.opened_at)], ["Closed", bookDateText(row.closed_at)], ["Broker account", account], ["Source", row.source || "Zerodha Live"], ["Position origin", row.position_origin], ["Trade ID", row.trade_id]]);
    const fills = row.fills || [];
    content += `<section class="book-details-section"><h3>Recorded fills <span>${fills.length}</span></h3>${fills.length ? `<div class="book-fills-wrap"><table class="book-fills"><thead><tr><th>Date / Time</th><th>Side</th><th class="numeric">Qty.</th><th class="numeric">Price</th></tr></thead><tbody>${fills.map(fill => `<tr><td>${bookDateCell(fill.fill_timestamp)}</td><td><span class="side-badge ${fill.transaction_type === "BUY" ? "buy" : "sell"}">${escapeHtml(fill.transaction_type || "—")}</span></td><td class="numeric">${escapeHtml(fill.quantity ?? "—")}</td><td class="numeric">${bookPrice(fill.average_price)}</td></tr>`).join("")}</tbody></table></div>` : '<p class="book-detail-note">No fill records are available for this position.</p>'}<p class="book-detail-note">Opening time comes from recorded fills. Earlier fills may be unavailable for carried positions. P&amp;L is before charges.</p></section>`;
  } else {
    content = `<div class="book-detail-metrics"><article><span>Transaction</span><strong class="${row.transaction_type === "BUY" ? "buy-text" : "sell-text"}">${escapeHtml(row.transaction_type || "—")}</strong></article><article><span>Order quantity</span><strong>${escapeHtml(row.quantity ?? "—")}</strong></article><article><span>Average fill price</span><strong>${bookPrice(row.average_price)}</strong></article></div>`;
    content += bookDetailsSection("Order", [["Order ID", row.order_id], ["Order type", row.order_type], ["Product", row.product], ["Validity", row.validity], ["Variety", row.variety], ["Status", row.status]]);
    content += bookDetailsSection("Quantity & prices", [["Filled quantity", row.filled_quantity], ["Pending quantity", row.pending_quantity], ["Cancelled quantity", row.cancelled_quantity], ["Limit price", Number(row.price) > 0 ? bookPrice(row.price) : "—"], ["Trigger price", Number(row.trigger_price) > 0 ? bookPrice(row.trigger_price) : "—"], ["Stop loss", Number(row.stoploss) > 0 ? bookPrice(row.stoploss) : "—"]]);
    content += bookDetailsSection("Timing & account", [["Placed", bookDateText(row.order_timestamp)], ["Exchange time", bookDateText(row.exchange_timestamp)], ["Last updated", bookDateText(row.exchange_update_timestamp || row.updated_at)], ["Filled", bookDateText(row.fill_timestamp)], ["Broker account", account], ["Source", row.source || "Zerodha Live"]]);
    if (row.manual_entry) {
      content += bookDetailsSection("Stop-loss protection", [["Status", row.protection?.status || "Not set"], ["Protected quantity", row.protection?.quantity ?? 0], ["Trigger", row.stoploss_config?.trigger ? bookPrice(row.stoploss_config.trigger) : "—"], ["Exit limit", row.stoploss_config?.limit ? bookPrice(row.stoploss_config.limit) : "—"]]);
      if (row.protection?.error) content += `<p class="form-error" role="alert">${escapeHtml(row.protection.error)}</p>`;
      content += '<button type="button" class="button secondary" data-edit-manual-stoploss>Set / edit stop-loss</button>';
    }
    const message = row.status_message || row.status_message_raw || row.rejection_reason || row.reject_reason;
    if (message) content += `<section class="book-order-message"><h3>${String(row.status || "").includes("REJECT") ? "Rejection reason" : "Broker message"}</h3><p>${escapeHtml(message)}</p></section>`;
    content += '<p class="book-detail-note">All timestamps are shown in India Standard Time (IST).</p>';
  }
  const body = $("#positionInfoContent");
  const scrollTop = body.scrollTop;
  body.innerHTML = content;
  body.scrollTop = scrollTop;
}

function restoreBookDetailsFocus() {
  const details = state.bookDetails;
  state.bookDetails = null;
  if (details) $$(".book-details-trigger").find(button => button.dataset.bookKind === details.kind && button.dataset.bookKey === details.key)?.focus({ preventScroll: true });
}

function renderBook() {
  const isPnl = state.tab === "pnl";
  const isPositions = state.tab === "positions";
  const allRows = bookModeRows(isPnl ? currentPnlRows() : state.books[state.tab]);
  const query = state.bookSearch.trim().toLowerCase();
  const rows = allRows.filter(row => {
    if (query && !`${row.tradingsymbol || ""} ${row.exchange || ""}`.toLowerCase().includes(query)) return false;
    return true;
  });
  const cols = columns[state.tab];
  const sort = state.bookSort;
  if (sort && cols.some(([key]) => key === sort.key)) rows.sort((a, b) => {
    const value = row => sort.key === "stoploss" ? row.stoploss || row.trigger_price : row[sort.key];
    const result = ["opened_at", "order_timestamp", "fill_timestamp"].includes(sort.key)
      ? (parseBookTimestamp(value(a))?.getTime() || 0) - (parseBookTimestamp(value(b))?.getTime() || 0)
      : bookNumericColumns.has(sort.key) ? Number(value(a) || 0) - Number(value(b) || 0)
      : String(value(a) || "").localeCompare(String(value(b) || ""));
    return result * (sort.direction === "asc" ? 1 : -1);
  });
  $("#positionCount").textContent = bookModeRows(state.books.positions).length;
  const mode = state.bookMode === "paper" ? "Paper" : "Live";
  $("#bookContext").textContent = state.booksError || (state.booksLoaded ? `${mode} account · ${isPnl ? "Today's P&L" : "Account activity"}` : "Connect a broker to load account activity");
  $("#bookPnlSummary").classList.toggle("hidden", !isPnl);
  $("#bookPnlNote").classList.toggle("hidden", !isPnl);
  $("#bookView").setAttribute("aria-labelledby", `${state.tab}Tab`);
  $(".book-table").setAttribute("aria-label", { positions: "Net positions", orders: "Order book", trades: "Trade book", pnl: "P&L by instrument" }[state.tab]);
  const focused = document.activeElement;
  const focusData = focused?.closest("#bookBody") && focused.dataset.bookFocus ? focused.dataset.bookFocus : null;
  $("#bookHead").innerHTML = `<tr>${cols.map(([key, label]) => {
    if (key === "actions" || key === "position_actions") return '<th><span class="sr-only">Actions</span></th>';
    const active = sort?.key === key;
    return `<th class="${bookNumericColumns.has(key) ? "numeric" : ""}" aria-sort="${active ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}"><button type="button" class="book-sort" data-sort="${key}">${label}<span aria-hidden="true">${active ? (sort.direction === "asc" ? "↑" : "↓") : "↕"}</span></button></th>`;
  }).join("")}</tr>`;
  $("#bookBody").innerHTML = rows.length ? rows.map(row => `<tr class="${isPositions || state.tab === "orders" ? "book-detail-row " : ""}${isPositions && Number(row.quantity) === 0 ? "closed-position" : ""}"${isPositions || state.tab === "orders" ? ` data-book-kind="${state.tab}" data-book-key="${escapeHtml(bookDetailKey(row))}"` : ""}>${cols.map(([key]) => {
    if (["opened_at", "order_timestamp", "fill_timestamp"].includes(key)) return `<td class="book-time-cell">${bookDateCell(row[key])}</td>`;
    if (key === "tradingsymbol") return `<td class="book-instrument">${isPositions || state.tab === "orders" ? `<button type="button" class="book-details-trigger" data-book-kind="${state.tab}" data-book-key="${escapeHtml(bookDetailKey(row))}" data-book-focus="details:${escapeHtml(bookDetailKey(row))}" aria-label="View ${isPositions ? "position" : "order"} details for ${escapeHtml(row.tradingsymbol)}" aria-haspopup="dialog">${escapeHtml(row.tradingsymbol || "—")}</button>` : `<span>${escapeHtml(row.tradingsymbol || "—")}</span>`}<small>${escapeHtml(row.exchange || "")}${isPnl ? ` · ${escapeHtml(row.source || "Zerodha Live")}${row.broker_id ? ` #${escapeHtml(row.broker_id)}` : ""}` : ""}</small></td>`;
    if (key === "product") return `<td><span class="product-badge">${escapeHtml(row.product || "—")}</span></td>`;
    if (key === "stoploss") {
      const stop = row.stoploss || row.trigger_price;
      const basis = row.stoploss_basis || (Number(row.trigger_price) > 0 ? "Order trigger" : "");
      return Number(stop) > 0 ? `<td class="numeric book-stoploss" title="${escapeHtml(basis)}">${marketNumber(stop)}${row.protection ? `<small class="${row.protection.status === "Failed" ? "negative" : ""}">${escapeHtml(row.protection.status)} · ${escapeHtml(row.protection.quantity || 0)} units</small>` : ""}</td>` : '<td class="numeric muted-cell">—</td>';
    }
    if (key === "actions") {
      const disabled = state.cancellingOrders.has(orderRowKey(row)) ? " disabled" : "";
      const attrs = `data-order-id="${escapeHtml(row.order_id)}" data-broker-id="${escapeHtml(row.broker_id)}" data-mode="${row.source === "Paper" ? "paper" : "live"}"`;
      return `<td><div class="book-order-actions">${row.modifiable ? `<button type="button" class="button secondary modify-order" data-book-focus="modify:${escapeHtml(orderRowKey(row))}" ${attrs}${disabled}>Modify</button>` : ""}${row.cancellable ? `<button type="button" class="button danger cancel-order" data-book-focus="cancel:${escapeHtml(orderRowKey(row))}" ${attrs}${disabled}>Cancel</button>` : ""}${!row.modifiable && !row.cancellable ? "—" : ""}</div></td>`;
    }
    if (key === "position_actions") {
      const rowKey = positionRowKey(row);
      const busy = state.exitingPositions.has(rowKey);
      return `<td class="book-row-action">${row.exitable ? `<button type="button" class="button exit exit-position" data-position-key="${escapeHtml(rowKey)}" data-book-focus="exit:${escapeHtml(rowKey)}"${busy ? " disabled" : ""}>${busy ? "Exiting…" : "Exit"}</button>` : '<span class="muted-cell">—</span>'}</td>`;
    }
    if (["pnl", "realized", "unrealized", "total"].includes(key)) return `<td class="numeric ${pnlClass(row[key])}">${money(row[key])}</td>`;
    if (["average_price", "last_price", "price"].includes(key)) return `<td class="numeric">${row[key] == null || (key === "price" && Number(row[key]) <= 0) ? "—" : marketNumber(row[key])}</td>`;
    if (key === "quantity") return `<td class="numeric ${Number(row.quantity) < 0 ? "negative" : ""}">${Number(row.quantity || 0).toLocaleString("en-IN")}</td>`;
    return `<td>${escapeHtml(row[key] ?? "—")}</td>`;
  }).join("")}</tr>`).join("") : `<tr><td class="empty" colspan="${cols.length}">${!state.booksLoaded ? escapeHtml(state.booksError || "Connect a broker to view your books.") : query ? "No instruments match your filters." : `No ${mode.toLowerCase()} ${isPnl ? "P&L activity today" : state.tab} available.`}</td></tr>`;
  const filtered = Boolean(query);
  if (isPositions) {
    const total = rows.reduce((sum, row) => sum + Number(row.pnl || 0), 0);
    $("#bookFoot").innerHTML = state.booksLoaded ? `<tr><td colspan="7">${filtered ? "Filtered positions" : "Positions"} P&amp;L</td><td class="numeric ${pnlClass(total)}">${money(total)}</td><td></td></tr>` : "";
  } else if (isPnl) {
    const totals = rows.reduce((sum, row) => ({ realized: sum.realized + Number(row.realized || 0), unrealized: sum.unrealized + Number(row.unrealized || 0) }), { realized: 0, unrealized: 0 });
    // The account totals remain authoritative when no search filter is active.
    if (!query) {
      const prefix = state.bookMode === "paper" ? "paper" : "live";
      totals.realized = Number(state.books[`${prefix}RealizedPnl`] || 0);
      totals.unrealized = Number(state.books[`${prefix}UnrealizedPnl`] || 0);
    }
    totals.total = totals.realized + totals.unrealized;
    for (const [key, id] of [["realized", "bookRealized"], ["unrealized", "bookUnrealized"], ["total", "bookTotal"]]) {
      const target = $(`#${id}`);
      target.textContent = state.booksLoaded ? money(totals[key]) : "—";
      target.className = state.booksLoaded ? pnlClass(totals[key]) : "muted-cell";
    }
    $("#bookFoot").innerHTML = state.booksLoaded ? `<tr><td colspan="2">${query ? "Filtered" : mode} P&amp;L</td>${["realized", "unrealized", "total"].map(key => `<td class="numeric ${pnlClass(totals[key])}">${money(totals[key])}</td>`).join("")}</tr>` : "";
    $("#bookPnlNote").textContent = `${query ? "Showing totals for matching instruments. " : ""}Today's realized P&L plus open-position P&L against entry cost. Before brokerage, taxes and other charges.`;
  } else $("#bookFoot").innerHTML = "";
  if (focusData) $$("#bookBody [data-book-focus]").find(button => button.dataset.bookFocus === focusData)?.focus({ preventScroll: true });
  if (state.bookDetails) renderBookDetails();
}

function openModal(id) {
  $(`#${id}`).classList.remove("hidden");
  if (id === "backtestModal") {
    $("#sidebarBacktest").classList.add("active");
    $("#sidebarBacktest").setAttribute("aria-expanded", "true");
  }
}

function closeModals() {
  if (state.manualOrder.busy || state.manualStoplossBusy) return;
  stopSoldStrikeQuotes();
  hideManualSymbolOptions();
  ++manualSymbolSearchSequence;
  $$(".modal-backdrop").forEach(item => item.classList.add("hidden"));
  $("#sidebarBacktest").classList.remove("active");
  $("#sidebarBacktest").setAttribute("aria-expanded", "false");
  restoreBookDetailsFocus();
}

function orderRowKey(row) {
  return `${row.source === "Paper" ? "paper" : "live"}|${row.broker_id}|${row.order_id}`;
}

function positionRowKey(row) {
  return `${row.source || ""}|${row.broker_id || ""}|${row.exchange || ""}|${row.tradingsymbol || ""}|${row.product || ""}|${row.trade_id || ""}`;
}

function manualOrderError(message = "") {
  const target = $("#manualOrderError");
  target.textContent = message;
  target.classList.toggle("hidden", !message);
}

function configureManualBrokers() {
  const form = $("#manualOrderForm");
  const row = state.manualOrder.row;
  const selectedId = String(row?.broker_id || form.brokerId.value || state.brokerId || "");
  const brokers = (state.data?.brokers || []).filter(item => item.initialized &&
    (form.mode.value === "live" ? ["zerodha", "kotak"].includes(item.broker) : item.broker === "zerodha"));
  const labels = { zerodha: "Zerodha", kotak: "Kotak Neo" };
  form.brokerId.innerHTML = brokers.length
    ? brokers.map(item => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.name)} · ${escapeHtml(labels[item.broker])}</option>`).join("")
    : '<option value="">Initialize a broker account first</option>';
  if (brokers.some(item => String(item.id) === selectedId)) form.brokerId.value = selectedId;
  if (row && !brokers.some(item => String(item.id) === selectedId)) {
    form.brokerId.innerHTML = `<option value="${escapeHtml(selectedId)}">Original broker · Initialization required</option>`;
  }
  $("#manualOrderSubmit").disabled = !brokers.some(item => String(item.id) === form.brokerId.value);
  $("#manualOrderHelp").textContent = form.mode.value === "paper"
    ? "Paper orders are simulated from available quotes while the dashboard refreshes. Quantity is in units; use the contract lot multiple for options."
    : "Live orders are sent to the selected broker account. Quantity is in units; use the contract lot multiple for options.";
}

let manualSymbolSearchSequence = 0;
const manualSymbolCatalogs = new Map();
let manualSymbolMatches = [];
let manualSymbolActiveIndex = -1;

function hideManualSymbolOptions() {
  $("#manualSymbolOptions").classList.add("hidden");
  const input = $("#manualOrderForm").tradingsymbol;
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
  manualSymbolActiveIndex = -1;
}

function filterManualSymbols(catalog, query) {
  const tokens = query.trim().toUpperCase().split(/\s+/).filter(Boolean);
  return catalog.filter(item => tokens.every(token => item.searchText.includes(token)))
    .sort((a, b) => Number(!a.symbol.startsWith(query)) - Number(!b.symbol.startsWith(query)) || a.symbol.localeCompare(b.symbol));
}

function saveManualSelection(selection) {
  const form = $("#manualOrderForm");
  const orders = state.manualOptionSelections;
  const existing = orders.find(item => item.symbol === selection.symbol && item.action === selection.action
    && item.exchange === selection.exchange && item.mode === form.mode.value && item.brokerId === Number(form.brokerId.value));
  if (existing) return existing;
  const type = ["CE", "PE"].includes(selection.optionType) ? "OPTIONS" : selection.optionType || form.instrumentCategory.value;
  const stoplossEnabled = selection.stoploss_enabled ?? (type === "FUT");
  const order = { ...selection, quantity: selection.quantity ?? Number(form.quantity.value), product: selection.product ?? form.product.value,
    order_type: form.order_type.value, price: form.order_type.value === "LIMIT" ? Number(form.price.value) : 0,
    mode: form.mode.value, brokerId: Number(form.brokerId.value),
    stoploss_enabled: stoplossEnabled,
    stoploss_price: selection.stoploss_price ?? 0, stoploss_limit_price: selection.stoploss_limit_price ?? 0,
    brokerName: form.brokerId.selectedOptions[0]?.textContent || form.brokerId.value };
  orders.push(order);
  return order;
}

function manualSelectionPayload(selection) {
  return { tradingsymbol: selection.symbol, exchange: selection.exchange, transaction_type: selection.action,
    quantity: selection.quantity, product: selection.product, order_type: selection.order_type,
    price: selection.order_type === "LIMIT" ? selection.price : 0, mode: selection.mode, brokerId: selection.brokerId,
    stoploss_enabled: selection.stoploss_enabled ?? Boolean(selection.stoploss_price),
    stoploss_price: selection.stoploss_enabled === false ? 0 : selection.stoploss_price ?? 0,
    stoploss_limit_price: selection.stoploss_enabled === false ? 0 : selection.stoploss_limit_price ?? 0 };
}

function manualUnderlyingKey(value) {
  const key = String(value || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  return ({ NIFTY50: "NIFTY", NIFTYBANK: "BANKNIFTY", NIFTYFINANCIALSERVICES: "FINNIFTY",
    NIFTYMIDCAPSELECT: "MIDCPNIFTY", BSESENSEX: "SENSEX", BSEBANKEX: "BANKEX" })[key] || key;
}

function currentManualUnderlying() {
  const form = $("#manualOrderForm");
  const symbol = (form.optionUnderlying.value || form.tradingsymbol.value).trim().toUpperCase();
  const item = state.manualInstrument?.symbol === symbol ? state.manualInstrument
    : manualSymbolCatalogs.get(form.exchange.value)?.symbols?.find(item => item.symbol === symbol);
  return { symbol: item && ["CE", "PE", "FUT"].includes(item.category) ? item.name : symbol,
    name: item?.name || "" };
}

function selectPendingManualFuture(catalog) {
  const form = $("#manualOrderForm");
  const target = state.manualFuturePending;
  if (!target || form.instrumentCategory.value !== "FUT") return;
  state.manualFuturePending = null;
  const keys = [target.symbol, target.name].map(manualUnderlyingKey).filter(Boolean);
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  const futures = catalog.filter(item => item.exchange === form.exchange.value && item.category === "FUT"
    && item.expiry && item.expiry >= today && (!form.instrumentExpiry.value || item.expiry === form.instrumentExpiry.value)
    && keys.some(key => manualUnderlyingKey(item.name) === key ||
      (item.symbol.startsWith(key) && /^\d/.test(item.symbol.slice(key.length)))));
  futures.sort((a, b) => a.expiry.localeCompare(b.expiry) || a.symbol.localeCompare(b.symbol));
  const contract = futures[0];
  if (!contract) {
    $("#manualSymbolHelp").textContent = `No matching future for ${target.symbol || target.name}. Search manually.`;
    renderManualSelectedOrders();
    return;
  }
  state.manualFutureUnderlying = { symbol: contract.name || target.symbol, name: contract.name || target.name };
  form.instrumentExpiry.value = contract.expiry;
  manualSymbolMatches = [contract];
  selectManualSymbol(0);
}

function configureManualInstrumentCategory() {
  const form = $("#manualOrderForm");
  const derivatives = ["NFO", "BFO"].includes(form.exchange.value);
  form.instrumentCategory.value = derivatives ? "OPTIONS" : "INDEX";
  form.instrumentCategory.disabled = Boolean(state.manualOrder.row);
  form.instrumentExpiry.innerHTML = '<option value="">All expiries</option>';
  form.instrumentExpiry.value = "";
  form.instrumentExpiry.disabled = true;
  $("#manualInstrumentExpiryField").classList.toggle("hidden", !derivatives);
  Array.from(form.instrumentCategory.options).forEach(option => {
    option.hidden = false;
  });
}

function renderManualSymbolOptions(catalog) {
  const form = $("#manualOrderForm");
  const query = form.tradingsymbol.value.trim().toUpperCase();
  const category = form.instrumentCategory.value;
  const categorySymbols = catalog.filter(item => item.exchange === form.exchange.value &&
    (item.category === category || category === "OPTIONS" && ["CE", "PE"].includes(item.category)));
  const expiries = [...new Set(categorySymbols.map(item => item.expiry).filter(Boolean))].sort().slice(0, 10);
  const selectedExpiry = expiries.includes(form.instrumentExpiry.value) ? form.instrumentExpiry.value : "";
  const expiryOptions = '<option value="">All expiries</option>' + expiries.map(expiry =>
    `<option value="${escapeHtml(expiry)}">${escapeHtml(expiry)}</option>`).join("");
  if (form.instrumentExpiry.innerHTML !== expiryOptions) form.instrumentExpiry.innerHTML = expiryOptions;
  form.instrumentExpiry.value = selectedExpiry;
  form.instrumentExpiry.disabled = Boolean(state.manualOrder.row) || !expiries.length;
  const matches = filterManualSymbols(categorySymbols.filter(item => !selectedExpiry || item.expiry === selectedExpiry), query);
  manualSymbolMatches = matches.slice(0, 80);
  manualSymbolActiveIndex = -1;
  form.tradingsymbol.removeAttribute("aria-activedescendant");
  $("#manualSymbolOptions").innerHTML = manualSymbolMatches.map((item, index) => {
    const details = [item.exchange, item.name, item.type, item.expiry, item.strike ? `Strike ${item.strike}` : "", item.lotSize > 1 ? `Lot ${item.lotSize}` : ""].filter(Boolean).join(" · ");
    return `<button id="manual-symbol-${index}" type="button" class="manual-symbol-option" role="option" aria-selected="false" tabindex="-1" data-manual-symbol-index="${index}"><strong>${escapeHtml(item.symbol)}</strong><small>${escapeHtml(details)}</small></button>`;
  }).join("");
  const visible = matches.length > 0 && document.activeElement === form.tradingsymbol;
  $("#manualSymbolOptions").classList.toggle("hidden", !visible);
  form.tradingsymbol.setAttribute("aria-expanded", String(visible));
  $("#manualSymbolHelp").textContent = matches.length
    ? `${matches.length} ${form.exchange.value} matches${matches.length > 80 ? " · Showing first 80; keep typing to narrow the list" : " · Click a symbol or use ↑ / ↓ and Enter"}.`
    : `No ${form.exchange.value} symbols match “${query}”.`;
}

async function loadManualSymbols() {
  const form = $("#manualOrderForm");
  if (state.manualOrder.row || form.tradingsymbol.disabled) return;
  const sequence = ++manualSymbolSearchSequence;
  const exchange = form.exchange.value;
  const brokerId = form.brokerId.value;
  const key = exchange;
  let cached = manualSymbolCatalogs.get(key);
  if (!cached || Date.now() - cached.loadedAt >= 6 * 60 * 60 * 1000) {
    cached = { loadedAt: Date.now(), promise: api(`/api/instruments/search?catalog=1&exchange=${encodeURIComponent(exchange)}`)
      .then(result => {
        if (result.exchange && result.exchange !== exchange) throw new Error("Instrument list belongs to a different exchange. Please retry.");
        const symbols = (result.symbols || []).filter(item => !item.exchange || item.exchange === exchange)
          .map(item => ({ ...item, exchange, category: item.category || item.type || "OTHER", searchText: `${item.symbol} ${item.name} ${item.type} ${item.expiry} ${item.strike}`.toUpperCase() }));
        if (!symbols.length) throw new Error(`No ${exchange} instruments returned. Retry loading the list.`);
        cached.loadedAt = Date.now();
        return symbols;
      }) };
    manualSymbolCatalogs.set(key, cached);
  }
  if (cached.symbols) renderManualSymbolOptions(cached.symbols);
  else {
    hideManualSymbolOptions();
    manualSymbolMatches = [];
    $("#manualSymbolOptions").innerHTML = "";
    $("#manualSymbolHelp").textContent = `Loading ${exchange} symbols…`;
  }
  try {
    cached.symbols = await cached.promise;
    if (sequence !== manualSymbolSearchSequence || exchange !== form.exchange.value || brokerId !== form.brokerId.value) return;
    renderManualSymbolOptions(cached.symbols);
    selectPendingManualFuture(cached.symbols);
  } catch (error) {
    if (manualSymbolCatalogs.get(key) === cached) manualSymbolCatalogs.delete(key);
    if (sequence !== manualSymbolSearchSequence) return;
    hideManualSymbolOptions();
    $("#manualSymbolHelp").textContent = error.message;
  }
}

function queueManualSymbolSearch() {
  // Invalidate an older response as soon as the user changes broker or exchange.
  ++manualSymbolSearchSequence;
  void loadManualSymbols();
}

function selectManualSymbol(index) {
  const item = manualSymbolMatches[index];
  if (!item) return;
  const form = $("#manualOrderForm");
  form.tradingsymbol.value = item.symbol;
  form.tradingsymbol.dispatchEvent(new Event("input", { bubbles: true }));
  form.quantity.value = String(["NFO", "BFO"].includes(form.exchange.value) ? item.lotSize || 1 : 1);
  ++manualSymbolSearchSequence;
  $("#manualSymbolHelp").textContent = `${item.symbol} · ${item.name || item.type}${item.lotSize > 1 ? ` · Lot ${item.lotSize}` : ""}`;
  hideManualSymbolOptions();
  state.manualInstrument = item;
  if (item.category === "FUT") state.manualFutureUnderlying = { symbol: item.name, name: item.name };
  if (item.category !== "INDEX") saveManualSelection({ symbol: item.symbol, exchange: item.exchange, action: form.transaction_type.value,
    optionType: item.category, strike: item.strike || "", expiry: item.expiry, lotSize: item.lotSize });
  renderManualSelectedOrders();
}

$("#manualSymbolOptions").addEventListener("pointerdown", event => event.preventDefault());
$("#manualSymbolOptions").addEventListener("click", event => {
  const option = event.target.closest("[data-manual-symbol-index]");
  if (option) selectManualSymbol(Number(option.dataset.manualSymbolIndex));
});
$("#manualOrderForm").tradingsymbol.addEventListener("blur", hideManualSymbolOptions);
$("#manualOrderForm").tradingsymbol.addEventListener("keydown", event => {
  const list = $("#manualSymbolOptions");
  if (list.classList.contains("hidden")) return;
  if (["ArrowDown", "ArrowUp"].includes(event.key)) {
    event.preventDefault();
    const count = manualSymbolMatches.length;
    manualSymbolActiveIndex = event.key === "ArrowDown" ? (manualSymbolActiveIndex + 1) % count : (manualSymbolActiveIndex <= 0 ? count - 1 : manualSymbolActiveIndex - 1);
    $$("[data-manual-symbol-index]", list).forEach((option, index) => option.setAttribute("aria-selected", String(index === manualSymbolActiveIndex)));
    formActiveOption();
  } else if (event.key === "Enter") {
    event.preventDefault();
    selectManualSymbol(manualSymbolActiveIndex < 0 ? 0 : manualSymbolActiveIndex);
  } else if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    hideManualSymbolOptions();
  }
});

function formActiveOption() {
  const option = $(`#manual-symbol-${manualSymbolActiveIndex}`);
  if (!option) return;
  $("#manualOrderForm").tradingsymbol.setAttribute("aria-activedescendant", option.id);
  option.scrollIntoView({ block: "nearest" });
}

function configureManualOrderType() {
  const form = $("#manualOrderForm");
  const type = form.order_type.value;
  const needsLimit = type === "LIMIT";
  form.order_type.disabled = Boolean(state.manualOrder.row);
  $("#manualLimitField").classList.toggle("hidden", !needsLimit);
  form.price.disabled = !needsLimit;
  form.price.required = needsLimit;
  $("#manualOrderTypeHelp").textContent = type === "LIMIT"
      ? "A buy limit fills at your limit price or lower; a sell limit fills at your limit price or higher."
      : "A market order executes at the available market price. Paper market orders use a current quote.";
  const optionsEnabled = !state.manualOrder.row && ["NSE", "BSE", "NFO", "BFO"].includes(form.exchange.value);
  $("#manualOptionChainField").classList.toggle("hidden", !optionsEnabled);
  $("#manualTransactionField").classList.toggle("hidden", optionsEnabled && state.manualOptionChainMode);
  renderManualSelectedOrders();
}

function renderManualSelectedOrders() {
  const form = $("#manualOrderForm");
  const optionSelections = state.manualOptionSelections;
  const symbol = form.tradingsymbol.value.trim().toUpperCase();
  const selections = state.manualOrder.row && symbol ? [{ symbol,
    action: form.transaction_type.value, optionType: state.manualInstrument?.symbol === symbol ? state.manualInstrument.category : form.instrumentCategory.value === "FUT" ? "FUT" : "",
    strike: "", quantity: Number(form.quantity.value), product: form.product.value, order_type: form.order_type.value,
    price: Number(form.price.value), exchange: form.exchange.value, mode: form.mode.value }] : optionSelections;
  const count = selections.length;
  const html = count ? `<div class="manual-selection-heading"><h3>Selected Orders <span>${count}</span></h3>${state.manualOrder.row ? "" : '<button type="button" class="button secondary" data-clear-manual-selections>Clear all</button>'}</div>
    <ol>${selections.map((selection, index) => `<li>
      <div><span class="side-badge ${selection.action === "BUY" ? "buy" : "sell"}">${escapeHtml(selection.action)}</span>
        <strong>${escapeHtml([selection.optionType, selection.strike].filter(Boolean).join(" · "))}</strong>
        <span class="manual-selection-quantity">${state.manualOrder.row ? escapeHtml(selection.quantity) : `<input type="number" min="1" step="1" value="${escapeHtml(selection.quantity)}" data-manual-order-quantity="${index}" aria-label="Quantity for ${escapeHtml(selection.symbol)}"${state.manualOrder.busy ? " disabled" : ""}>`} units</span>
        <span class="manual-selection-symbol">${escapeHtml(selection.symbol)}</span>
        <small>${escapeHtml([selection.exchange, selection.product, selection.order_type,
          selection.order_type === "LIMIT" ? money(selection.price) : "", selection.mode === "live" ? "Live" : "Paper", selection.brokerName].filter(Boolean).join(" · "))}</small>
        ${state.manualOrder.row ? "" : `<div class="manual-selection-stoploss"><label class="manual-stoploss-toggle"><input type="checkbox" data-manual-stoploss-toggle="${index}" aria-label="Enable stop-loss for ${escapeHtml(selection.symbol)}"${selection.stoploss_enabled ? " checked" : ""}${state.manualOrder.busy ? " disabled" : ""}>Stop-loss</label>${selection.stoploss_enabled ? `<label>SL trigger<input type="number" min="0.01" step="0.01" value="${escapeHtml(selection.stoploss_price || "")}" data-manual-stoploss-field="stoploss_price" data-manual-selection-index="${index}" aria-label="Stop-loss trigger for ${escapeHtml(selection.symbol)}" placeholder="Enter price"></label><label>SL limit<input type="number" min="0.01" step="0.01" value="${escapeHtml(selection.stoploss_limit_price || "")}" data-manual-stoploss-field="stoploss_limit_price" data-manual-selection-index="${index}" aria-label="Stop-loss exit limit for ${escapeHtml(selection.symbol)}" placeholder="Same as trigger"></label>` : ""}</div>`}</div>
      ${state.manualOrder.row ? "" : `<button type="button" class="button secondary" data-remove-manual-selection="${index}" aria-label="Remove ${escapeHtml(selection.action)} ${escapeHtml(selection.symbol)}"${state.manualOrder.busy ? " disabled" : ""}>Remove</button>`}
    </li>`).join("")}</ol>${selections.some(item => item.stoploss_enabled) ? '<p class="manual-selection-empty">DAY stop-limit exits; fills only at the limit or better.</p>' : ""}` : '<h3>Selected Orders <span>0</span></h3><p class="manual-selection-empty">No orders selected</p>';
  const container = $("#manualSelectedOrders");
  container.classList.remove("hidden");
  container.innerHTML = html;
  form.noValidate = !state.manualOrder.row && count > 0;
  $("#manualOrderTypeHelp").classList.toggle("hidden", count > 0);
  $("#manualOrderAdd").classList.toggle("hidden", Boolean(state.manualOrder.row));
  const optionCount = optionSelections.filter(item => ["CE", "PE"].includes(item.optionType)).length;
  $("#manualOptionSelection").textContent = optionCount ? `${optionCount} contract${optionCount === 1 ? "" : "s"} selected` : "No contracts selected";
  $("#manualOptionApply").disabled = !optionCount;
  $("#manualOptionApply").textContent = optionCount > 1 ? "Use contracts" : "Use contract";
  if (!state.manualOrder.busy && !state.manualOrder.row) {
    $("#manualOrderSubmit").textContent = count > 1 ? `Place ${count} Orders` : "Place Order";
    $("#manualOrderSubmit").disabled = !count;
  }
}

function syncManualOptionSelection(current = state.manualOptionSelections.filter(item => ["CE", "PE"].includes(item.optionType)).slice(-1)[0]) {
  const form = $("#manualOrderForm");
  if (current) form.tradingsymbol.value = current.symbol;
  if (current) form.transaction_type.value = current.action;
  else if ($("#manualOptionChainModal").classList.contains("hidden")) state.manualOptionChainMode = false;
  $("#manualSymbolHelp").textContent = current
    ? `${state.manualOptionSelections.length} option contract(s) selected. Review Selected Orders below.`
    : "No option contracts selected. Choose a contract from the option chain.";
  configureManualOrderType();
}

let manualOptionChainSequence = 0;

function renderManualOptionChain() {
  const chain = $("#manualOptionChain");
  const data = state.manualOptionChain;
  if (!chain) return;
  renderManualSelectedOrders();
  const rows = data?.rows || [];
  const expirySelect = $("#manualOptionChainExpiry");
  expirySelect.innerHTML = (data?.expiries || []).map(expiry =>
    `<option value="${escapeHtml(expiry)}">${escapeHtml(expiry)}</option>`).join("");
  expirySelect.value = data?.expiry || "";
  expirySelect.disabled = !(data?.expiries || []).length;
  if (!rows.length) {
    chain.innerHTML = `<p class="subtle" style="padding:18px">Live option chain is unavailable. Check the broker connection and selected underlying.</p>`;
    return;
  }
  const selected = state.manualOptionSelections.filter(item => ["CE", "PE"].includes(item.optionType));
  const optionCell = (optionType, row, leg) => {
    const active = selected.some(item => item.symbol === leg?.symbol && item.action === "SELL");
    const activeBuy = selected.some(item => item.symbol === leg?.symbol && item.action === "BUY");
    return `<div class="manual-option-cell">
      <div class="sold-option-name"><strong>LTP ${escapeHtml(leg?.ltp == null ? "--" : marketNumber(leg.ltp))}</strong></div>
      <div class="sold-option-actions">
        <button type="button" class="option-action buy${activeBuy ? " active" : ""}" data-manual-option="${escapeHtml(leg.symbol)}" data-manual-action="BUY" data-option-type="${optionType}" data-lot-size="${leg.lotSize || 1}">Buy</button>
        <button type="button" class="option-action sell${active ? " active" : ""}" data-manual-option="${escapeHtml(leg.symbol)}" data-manual-action="SELL" data-option-type="${optionType}" data-lot-size="${leg.lotSize || 1}">Sell</button>
      </div>
    </div>`;
  };
  chain.innerHTML = `<div class="sold-strike-chain-head"><span>Calls · LTP</span><span>Strike</span><span>Puts · LTP</span></div>${rows.map(row => {
    const selectedRow = selected.some(item => item.strike === String(row.strike));
    return `<div class="sold-strike-row${selectedRow ? " selected" : ""}${row.atm ? " atm" : ""}">
      <div class="sold-strike-cell call">${optionCell("CE", row, row.call)}</div>
      <div class="sold-strike-price">${row.atm ? "<b>ATM</b>" : ""}<strong>${escapeHtml(strikeLabel(row.strike))}</strong></div>
      <div class="sold-strike-cell put">${optionCell("PE", row, row.put)}</div>
    </div>`;
  }).join("")}`;
  $("#manualOptionChainMeta").textContent = `${data.instrument || "Index"} · ${data.expiry || "Current expiry"} · Reference ${marketNumber(data.referencePrice)}`;
  $("#manualOptionSelection").textContent = selected.length
    ? `${selected.length} contract${selected.length === 1 ? "" : "s"} selected`
    : "No contracts selected";
  $("#manualOptionApply").disabled = !selected.length;
  $("#manualOptionApply").textContent = selected.length > 1 ? "Use contracts" : "Use contract";
  requestAnimationFrame(() => chain.querySelector(".sold-strike-row.atm")?.scrollIntoView({ block: "center" }));
}

async function openManualOptionChain(expiry = "") {
  const form = $("#manualOrderForm");
  const brokerId = form.brokerId.value;
  if (!brokerId) return manualOrderError("Select an initialized broker account first.");
  const symbol = (form.optionUnderlying.value || form.tradingsymbol.value).trim().toUpperCase();
  if (!symbol) return manualOrderError("Search and select a trading symbol before opening the option chain.");
  state.manualOptionUnderlying = symbol;
  const sourceExchange = state.manualOptionChain?.instrument === symbol
    ? state.manualOptionSourceExchange : form.exchange.value;
  state.manualOptionSourceExchange = sourceExchange;
  state.manualOptionChainMode = true;
  configureManualOrderType();
  const sequence = ++manualOptionChainSequence;
  $("#manualOptionApply").disabled = true;
  $("#manualOptionChainExpiry").disabled = true;
  $("#manualOptionChain").innerHTML = '<p class="subtle" style="padding:18px">Loading live option chain…</p>';
  openModal("manualOptionChainModal");
  try {
    form.optionUnderlying.value = symbol;
    const result = await api(`/api/manual-option-chain?symbol=${encodeURIComponent(symbol)}&exchange=${encodeURIComponent(sourceExchange)}&brokerId=${encodeURIComponent(brokerId)}&expiry=${encodeURIComponent(expiry)}`);
    if (sequence !== manualOptionChainSequence) return;
    state.manualOptionChain = result;
    renderManualOptionChain();
  } catch (error) {
    if (sequence !== manualOptionChainSequence) return;
    state.manualOptionChain = null;
    state.manualOptionChainMode = false;
    configureManualOrderType();
    $("#manualOptionChain").innerHTML = `<p class="form-error" style="display:block;margin:18px">${escapeHtml(error.message)}</p>`;
    $("#manualOptionChainExpiry").disabled = !$("#manualOptionChainExpiry").options.length;
  }
}

function openManualOrder(row = null) {
  if (state.manualOrder.busy) return;
  const form = $("#manualOrderForm");
  form.reset();
  ++manualOptionChainSequence;
  $("#manualOptionChainExpiry").innerHTML = '<option value="">Loading expiries…</option>';
  state.manualOrder.row = row;
  state.manualOptionChain = null;
  state.manualOptionSelections = [];
  state.manualOptionChainMode = false;
  state.manualOptionUnderlying = "";
  state.manualInstrument = null;
  state.manualFutureUnderlying = null;
  state.manualFuturePending = null;
  form.mode.value = row ? (row.source === "Paper" ? "paper" : "live") : state.bookMode;
  for (const name of ["tradingsymbol", "exchange", "transaction_type", "quantity", "product", "price"]) {
    if (row?.[name] != null) form.elements.namedItem(name).value = row[name];
  }
  form.order_type.value = row?.order_type || "MARKET";
  for (const name of ["mode", "brokerId", "tradingsymbol", "exchange", "transaction_type", "product"]) {
    form.elements.namedItem(name).disabled = Boolean(row);
  }
  $("#manualOrderTitle").textContent = row ? `Modify ${row.transaction_type} Order` : "Manual Order";
  $("#manualOrderSubmit").textContent = row ? "Save Changes" : "Place Order";
  configureManualBrokers();
  configureManualInstrumentCategory();
  configureManualOrderType();
  manualOrderError();
  openModal("manualOrderModal");
  hideManualSymbolOptions();
  (row ? form.quantity : form.tradingsymbol).focus();
  if (!row) void loadManualSymbols();
}

function orderConfirmation(payload, action) {
  const form = $("#manualOrderForm");
  const broker = form.brokerId.selectedOptions[0]?.textContent || payload.brokerId;
  const parts = [
    `${action} LIVE order on ${broker}?`,
    `${form.transaction_type.value} ${payload.quantity} units of ${form.tradingsymbol.value.trim().toUpperCase()}`,
    `${form.exchange.value} · ${form.product.value} · ${payload.order_type}`,
  ];
  if (payload.price) parts.push(`Limit: ${money(payload.price)}`);
  return parts.join("\n");
}

function manualRequestId() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  if (window.crypto?.getRandomValues) return Array.from(window.crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8, "0")).join("");
  return `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
}

function configureBrokerForm() {
  const form = $("#brokerForm");
  const broker = form.broker.value;
  $("#brokerFormError").classList.add("hidden");
  $("#brokerFormError").textContent = "";
  const labels = { zerodha: "Zerodha", kotak: "Kotak Neo" };
  $("#brokerModalTitle").textContent = `Add ${labels[broker]} Broker`;
  $("#brokerFormHelp").textContent = broker === "zerodha"
    ? `Credentials are encrypted. Redirect URL: ${location.origin}/broker/callback`
    : "Credentials are encrypted before being stored.";
  $$(".broker-field", form).forEach(field => field.classList.toggle("hidden", !field.classList.contains(`${broker}-field`)));
  $$('[name]', form).forEach(input => {
    if (input.name === "name" || input.name === "broker") return;
    const optional = input.name === "baseUrl";
    input.required = Boolean(input.closest(`.${broker}-field`)) && !optional;
  });
  form.baseUrl.value = broker === "kotak" ? "https://mis.kotaksecurities.com" : "";
}

document.addEventListener("click", async event => {
  if (event.target.closest("#sidebarBacktest")) {
    openBacktest();
    return;
  }
  const positionAction = event.target.closest(".exit-position");
  if (positionAction) {
    const row = (state.books.positions || []).find(item => positionRowKey(item) === positionAction.dataset.positionKey);
    if (!row) return notice("Position is no longer available. Refresh Net Positions.");
    const key = positionRowKey(row);
    if (!row.exitable || state.exitingPositions.has(key)) return;
    const side = Number(row.quantity) > 0 ? "SELL" : "BUY";
    if (!confirm(`Exit ${Math.abs(Number(row.quantity))} units of ${row.tradingsymbol}?\nA ${side} MARKET order will be submitted.`)) return;
    state.exitingPositions.add(key);
    renderBook();
    try {
      const result = await api("/api/net-positions/exit", {
        method: "POST",
        body: JSON.stringify({
          mode: row.source === "Paper" ? "paper" : "live",
          brokerId: row.broker_id,
          tradingsymbol: row.tradingsymbol,
          exchange: row.exchange,
          product: row.product,
          tradeId: row.trade_id || "",
          positionOrigin: row.position_origin || "broker",
        }),
      });
      notice(result.message || `Exit submitted for ${row.tradingsymbol}.`, "success");
      await loadBooks();
    } catch (error) {
      notice(error.message);
    } finally {
      state.exitingPositions.delete(key);
      renderBook();
    }
    return;
  }
  const orderAction = event.target.closest(".modify-order, .cancel-order");
  if (orderAction) {
    if (state.manualOrder.busy) return;
    const row = (state.books.orders || []).find(item =>
      String(item.order_id) === orderAction.dataset.orderId &&
      String(item.broker_id) === orderAction.dataset.brokerId &&
      (item.source === "Paper" ? "paper" : "live") === orderAction.dataset.mode);
    if (!row) return notice("Order is no longer available. Refresh the order book.");
    if (orderAction.classList.contains("modify-order")) {
      if (row.modifiable) openManualOrder(row);
      return;
    }
    const key = orderRowKey(row);
    if (!row.cancellable || state.cancellingOrders.has(key)) return;
    const mode = row.source === "Paper" ? "paper" : "live";
    if (!confirm(`Cancel ${mode.toUpperCase()} ${row.transaction_type} order for ${row.quantity} units of ${row.tradingsymbol}?\nOrder ${row.order_id}`)) return;
    state.cancellingOrders.add(key);
    renderBook();
    try {
      const result = await api(`/api/manual-orders/${encodeURIComponent(row.order_id)}`, {
        method: "DELETE", body: JSON.stringify({ mode, brokerId: row.broker_id }),
      });
      if (result.ok === false) throw new Error(result.error || result.message || "Cancellation rejected");
      notice(result.message || `Order ${row.order_id} cancellation submitted.`, "success");
      await loadBooks();
    } catch (error) {
      notice(error.message);
    } finally {
      state.cancellingOrders.delete(key);
      renderBook();
    }
    return;
  }
  const bookRow = event.target.closest(".book-detail-row");
  if (bookRow && (!event.target.closest("button, a, input, select, label") || event.target.closest(".book-details-trigger"))) {
    showBookDetails(bookRow.dataset.bookKind, bookRow.dataset.bookKey);
    return;
  }
  const initializeKotak = event.target.closest(".initialize-kotak");
  if (initializeKotak) {
    initializeKotak.disabled = true;
    try {
      const result = await api(`/api/brokers/${initializeKotak.dataset.id}/initialize`, { method: "POST" });
      notice(result.message || "Kotak initialized successfully.", "success");
      await loadDashboard();
    } catch (error) {
      notice(error.message || "Kotak initialization failed.");
      initializeKotak.disabled = false;
    }
    return;
  }
  if (event.target.closest("#brokerMenuButton")) {
    $("#brokerMenu").classList.toggle("hidden");
    $("#orderBrokerMenu").classList.add("hidden");
    return;
  }
  if (event.target.closest("#orderBrokerButton")) {
    $("#orderBrokerMenu").classList.toggle("hidden");
    $("#brokerMenu").classList.add("hidden");
    return;
  }
  if (!event.target.closest(".broker-switcher")) {
    $("#brokerMenu").classList.add("hidden");
    $("#orderBrokerMenu").classList.add("hidden");
  }
  const open = event.target.closest("[data-open]");
  if (open) {
    if (open.dataset.brokerType) $("#brokerForm").broker.value = open.dataset.brokerType;
    openModal(open.dataset.open);
    if (open.dataset.open === "brokerModal") configureBrokerForm();
    $("#brokerMenu").classList.add("hidden");
    $("#orderBrokerMenu").classList.add("hidden");
  }
  const isManualOptionChainEvent = event.target.closest("#manualOptionChainModal");
  if (!isManualOptionChainEvent && (event.target.closest("[data-close]") || event.target.classList.contains("modal-backdrop"))) closeModals();
  const select = event.target.closest(".select-broker");
  if (select) {
    state.brokerId = Number(select.dataset.id);
    $("#brokerMenu").classList.add("hidden");
    renderBrokers();
    await loadBooks();
    await loadMarketFeed();
  }
  const del = event.target.closest(".delete-broker");
  if (del && confirm("Delete this broker profile?")) {
    try {
      await api(`/api/brokers/${del.dataset.id}`, { method: "DELETE" });
      await loadDashboard();
    } catch (error) {
      notice(error.message);
    }
  }
  const start = event.target.closest(".strategy-card .start");
  if (start) {
    const card = start.closest(".strategy-card");
    const key = card.dataset.key;
    const requestedScope = start.dataset.scope || card.dataset.scope || "FNO";
    const form = $("#strategyForm");
    form.reset();
    form.dataset.lockedScope = requestedScope;
    $$(".segment-tab", form).forEach(tab => { tab.disabled = tab.dataset.scope !== requestedScope; });
    form.strategyKey.value = key;
    const saved = state.data?.strategies?.[key]?.config || {};
    const previous = (saved.scope || "FNO") === requestedScope ? saved : {};
    form.timeframe.value = String((previous.timeframes || [5])[0]);
    form.emaLength.value = String(previous.emaLength || 50);
    form.quantity.value = String(previous.quantity || 1);
    form.startTime.value = previous.startTime || "09:15";
    form.entryCutoffTime.value = previous.entryCutoffTime || "15:00";
    form.mode.value = previous.mode || "paper";
    form.strategyType.value = previous.strategyType || "sell";
    form.product.value = previous.equityProduct || previous.product || (requestedScope === "EQUITY" ? "CNC" : "NRML");
    const previousSoldSelection = previous.sellOptionSelection || (
      ["ITM", "OTM"].includes(previous.strikeSelection)
        ? `${previous.strikeSteps || 1}${previous.strikeSelection}`
        : "ATM"
    );
    form.strikeSelection.value = previous.strikeSelection || "ATM";
    form.strikePrice.value = previous.strikePrice || "";
    form.expiry.value = previous.expiry || "";
    form.soldOptionType.value = previous.soldOptionType || "CE";
    form.soldOptionAction.value = previous.soldOptionAction || "SELL";
    state.soldStrikeDraft = form.strikeSelection.value === "SPECIFIC" ? form.strikePrice.value : "";
    state.soldOptionDraft = { optionType: form.soldOptionType.value, action: form.soldOptionAction.value, strike: form.strikePrice.value || "" };
    fillStrikeSelect(form.sellOptionSelection, genericStrikeChoices(), previousSoldSelection);
    form.hedgePremiumPercent.value = String(previous.hedgePremiumPercent ?? 10);
    form.stoplossHedgePremiumPercent.value = String(previous.stoplossHedgePremiumPercent ?? 40);
    form.stopLossAmountEnabled.value = String(previous.stopLossAmountEnabled ?? false);
    form.stopLossAmount.value = previous.stopLossAmount > 0 ? String(previous.stopLossAmount) : "";
    updateHedgePremiumHelp();
    const scope = requestedScope;
    if (scope === "FNO") selectStrategyScript(form, previous.scriptKey || key);
    form.instrumentCsv.value = ((previous.instruments || []).length > 1 || scope === "EQUITY")
      ? instrumentsToCsv(previous.instruments, scope) : "";
    setStrategyScope(scope);
    renderBrokers();
    openModal("strategyModal");
    loadStrategyStrikes();
  }
  const backtest = event.target.closest(".strategy-card .backtest");
  if (backtest) {
    openBacktest(backtest.closest(".strategy-card"));
    return;
  }
  const stop = event.target.closest(".strategy-card .stop");
  if (stop && confirm("Stop this strategy?")) {
    try {
      await api(`/api/strategies/${stop.closest(".strategy-card").dataset.key}/stop`, { method: "POST", body: "{}" });
      await loadDashboard();
    } catch (error) {
      notice(error.message);
    }
  }
  const exit = event.target.closest(".strategy-card .exit");
  if (exit && confirm("Square off this strategy's open positions? The strategy will keep running.")) {
    const key = exit.closest(".strategy-card").dataset.key;
    try {
      const result = await api(`/api/strategies/${key}/exit`, { method: "POST", body: "{}" });
      if (!result.ok) {
        const failures = result.results.filter(item => !item.ok).map(item => `${item.symbol || "Position"}: ${item.error || "exit rejected"}`);
        throw new Error(failures.join("; ") || "One or more exit orders failed");
      }
      notice(result.results.length ? `Exit orders sent for ${result.results.length} position(s); strategy is still running.` : "No open positions found; strategy is still running.", "success");
      await loadDashboard();
    } catch (error) {
      notice(error.message);
    }
  }
});

$$('.manual-order-trigger').forEach(button => button.addEventListener("click", () => openManualOrder()));
$("#positionInfoContent").addEventListener("click", event => {
  if (!event.target.closest("[data-edit-manual-stoploss]")) return;
  const details = state.bookDetails;
  const row = details?.kind === "orders" ? state.books.orders.find(item => orderRowKey(item) === details.key) : null;
  if (!row?.manual_entry || state.manualStoplossBusy) return;
  state.manualStoplossRow = row;
  const form = $("#manualStoplossForm");
  form.stoploss_price.value = row.stoploss_config?.trigger || "";
  form.stoploss_limit_price.value = row.stoploss_config?.limit || "";
  $("#manualStoplossSymbol").textContent = `${row.transaction_type} ${row.tradingsymbol} · ${row.source}`;
  $("#manualStoplossError").classList.add("hidden");
  $("#manualStoplossCancel").disabled = !row.stoploss_config?.enabled;
  openModal("manualStoplossModal");
});

async function changeManualStoploss(cancel = false) {
  const row = state.manualStoplossRow;
  if (!row || state.manualStoplossBusy) return;
  const form = $("#manualStoplossForm");
  if (!cancel && !form.reportValidity()) return;
  const mode = row.source === "Paper" ? "paper" : "live";
  if (mode === "live" && !confirm(`${cancel ? "Cancel" : "Update"} LIVE stop-loss for ${row.tradingsymbol}?`)) return;
  const controls = $$("input, button", form).map(input => ({ input, disabled: input.disabled }));
  controls.forEach(({ input }) => { input.disabled = true; });
  state.manualStoplossBusy = true;
  $("#manualStoplossError").classList.add("hidden");
  try {
    const result = await api(`/api/manual-orders/${encodeURIComponent(row.order_id)}/stoploss`, {
      method: cancel ? "DELETE" : "PUT", body: JSON.stringify({ mode, brokerId: row.broker_id,
        stoploss_price: Number(form.stoploss_price.value), stoploss_limit_price: Number(form.stoploss_limit_price.value || 0) }),
    });
    if (result.ok === false) throw new Error(result.error || "Stop-loss update failed");
    $("#manualStoplossModal").classList.add("hidden");
    notice(cancel ? "Stop-loss cancellation submitted." : `Stop-loss: ${result.protection?.status || "update submitted"}.`, "success");
    await loadBooks();
  } catch (error) {
    $("#manualStoplossError").textContent = error.message;
    $("#manualStoplossError").classList.remove("hidden");
  } finally {
    state.manualStoplossBusy = false;
    controls.forEach(({ input, disabled }) => { input.disabled = disabled; });
  }
}

$("#manualStoplossForm").addEventListener("submit", event => { event.preventDefault(); void changeManualStoploss(); });
$("#manualStoplossCancel").addEventListener("click", () => { void changeManualStoploss(true); });
$("#manualOrderForm").mode.addEventListener("change", () => {
  configureManualBrokers();
  queueManualSymbolSearch();
});
$("#manualOrderForm").brokerId.addEventListener("change", queueManualSymbolSearch);
$("#manualOrderForm").instrumentCategory.addEventListener("change", () => {
  const form = $("#manualOrderForm");
  const category = form.instrumentCategory.value;
  const target = category === "FUT" ? currentManualUnderlying() : null;
  const derivatives = ["FUT", "OPTIONS"].includes(category);
  const cash = ["EQ", "INDEX"].includes(category);
  if (derivatives && ["NSE", "BSE"].includes(form.exchange.value)) {
    form.exchange.value = form.exchange.value === "NSE" ? "NFO" : "BFO";
    form.exchange.dispatchEvent(new Event("change", { bubbles: true }));
    form.instrumentCategory.value = category;
  } else if (cash && ["NFO", "BFO"].includes(form.exchange.value)) {
    form.exchange.value = form.exchange.value === "NFO" ? "NSE" : "BSE";
    form.exchange.dispatchEvent(new Event("change", { bubbles: true }));
    form.instrumentCategory.value = category;
  }
  state.manualFuturePending = target?.symbol ? target : null;
  if (state.manualFuturePending) {
    form.tradingsymbol.value = "";
    form.optionUnderlying.value = "";
    form.instrumentExpiry.value = "";
    state.manualOptionChain = null;
    state.manualOptionChainMode = false;
    state.manualInstrument = null;
    state.manualFutureUnderlying = target;
    configureManualOrderType();
  }
  form.tradingsymbol.focus();
  queueManualSymbolSearch();
});
$("#manualOrderForm").instrumentExpiry.addEventListener("change", () => {
  const form = $("#manualOrderForm");
  if (form.instrumentCategory.value === "FUT" && state.manualFutureUnderlying) {
    state.manualFuturePending = state.manualFutureUnderlying;
    form.tradingsymbol.value = "";
    state.manualInstrument = null;
    renderManualSelectedOrders();
  }
  form.tradingsymbol.focus();
  queueManualSymbolSearch();
});
$("#manualOrderForm").order_type.addEventListener("change", configureManualOrderType);
$("#manualOrderAdd").addEventListener("click", () => {
  if (state.manualOrder.busy || state.manualOrder.row) return;
  const form = $("#manualOrderForm");
  if (!form.reportValidity()) return;
  const symbol = form.tradingsymbol.value.trim().toUpperCase();
  const item = state.manualInstrument;
  if (item?.symbol === symbol && item.category === "INDEX") return manualOrderError("Select a futures or options contract for this index.");
  saveManualSelection({ symbol, action: form.transaction_type.value, exchange: form.exchange.value,
    optionType: item?.symbol === symbol ? item.category : "", strike: item?.strike || "", expiry: item?.expiry });
  renderManualSelectedOrders();
});
$("#manualSelectedOrders").addEventListener("input", event => {
  const input = event.target.closest("[data-manual-order-quantity], [data-manual-stoploss-field]");
  if (!input || state.manualOrder.busy || state.manualOrder.row) return;
  const selection = state.manualOptionSelections[Number(input.dataset.manualOrderQuantity ?? input.dataset.manualSelectionIndex)];
  if (!selection) return;
  selection[input.dataset.manualStoplossField || "quantity"] = input.validity?.badInput ? NaN : input.value === "" ? 0 : Number(input.value);
  delete selection.requestId;
});
$("#manualSelectedOrders").addEventListener("change", event => {
  const toggle = event.target.closest("[data-manual-stoploss-toggle]");
  if (!toggle || state.manualOrder.busy || state.manualOrder.row) return;
  const selection = state.manualOptionSelections[Number(toggle.dataset.manualStoplossToggle)];
  if (!selection) return;
  selection.stoploss_enabled = toggle.checked;
  delete selection.requestId;
  renderManualSelectedOrders();
});
for (const eventName of ["input", "change"]) {
  $("#manualOrderForm").addEventListener(eventName, event => {
    if (event?.target?.closest("[data-manual-order-quantity], [data-manual-stoploss-field], [data-manual-stoploss-toggle]")) return;
    renderManualSelectedOrders();
  });
}
$("#manualSelectedOrders").addEventListener("click", event => {
    if (state.manualOrder.busy || state.manualOrder.row) return;
    if (event.target.closest("[data-clear-manual-selections]")) {
      state.manualOptionSelections = [];
      state.manualFuturePending = null;
      ++manualSymbolSearchSequence;
      renderManualSelectedOrders();
      if (state.manualOptionChain) renderManualOptionChain();
      return;
    }
    const button = event.target.closest("[data-remove-manual-selection]");
    if (!button || state.manualOrder.busy) return;
    state.manualOptionSelections.splice(Number(button.dataset.removeManualSelection), 1);
    renderManualSelectedOrders();
    if (state.manualOptionChain) renderManualOptionChain();
});
$("#manualOrderForm").exchange.addEventListener("change", event => {
  const form = $("#manualOrderForm");
  form.product.value = ["NFO", "BFO"].includes(event.target.value) ? "NRML" : "CNC";
  if (!state.manualOrder.row) {
    form.tradingsymbol.value = "";
    form.optionUnderlying.value = "";
    state.manualOptionChain = null;
    state.manualOptionChainMode = false;
    state.manualInstrument = null;
    state.manualFuturePending = null;
    state.manualFutureUnderlying = null;
  }
  configureManualInstrumentCategory();
  configureManualOrderType();
  if (!state.manualOrder.row) form.tradingsymbol.focus();
  queueManualSymbolSearch();
});
$("#manualOrderForm").tradingsymbol.addEventListener("input", queueManualSymbolSearch);
$("#manualOrderForm").tradingsymbol.addEventListener("input", event => {
  const form = $("#manualOrderForm");
  form.optionUnderlying.value = event.target.value.trim().toUpperCase();
  state.manualInstrument = null;
  state.manualFuturePending = null;
  state.manualFutureUnderlying = null;
  if (state.manualOptionSelections.length) {
    state.manualOptionChain = null;
    state.manualOptionChainMode = false;
    configureManualOrderType();
  }
});
$("#manualOrderForm").tradingsymbol.addEventListener("focus", queueManualSymbolSearch);
$("#manualOptionChainButton").addEventListener("click", () => { void openManualOptionChain(); });
$("#manualOptionChainExpiry").addEventListener("change", event => {
  void openManualOptionChain(event.target.value);
});
$("#manualOptionChainModal").addEventListener("click", event => {
  if (!event.target.closest("[data-close]") && event.target !== event.currentTarget) return;
  event.stopPropagation();
  $("#manualOptionChainModal").classList.add("hidden");
  if (!state.manualOptionSelections.length) {
    state.manualOptionChainMode = false;
    configureManualOrderType();
  }
});
$("#manualOptionChain").addEventListener("click", event => {
  const button = event.target.closest("[data-manual-option]");
  if (!button) return;
  const selection = {
    symbol: button.dataset.manualOption,
    action: button.dataset.manualAction,
    optionType: button.dataset.optionType,
    exchange: state.manualOptionChain.exchange,
    lotSize: Number(button.dataset.lotSize || 1),
    expiry: state.manualOptionChain.expiry,
    strike: button.closest(".sold-strike-row")?.querySelector(".sold-strike-price strong")?.textContent || "",
  };
  const order = saveManualSelection({ ...selection, quantity: selection.lotSize,
    product: $("#manualOrderForm").product.value === "CNC" ? "NRML" : $("#manualOrderForm").product.value });
  syncManualOptionSelection(order);
  renderManualOptionChain();
});
$("#manualOptionApply").addEventListener("click", () => {
  const selections = state.manualOptionSelections.filter(item => ["CE", "PE"].includes(item.optionType));
  if (!selections.length) return;
  const selection = selections[selections.length - 1];
  const form = $("#manualOrderForm");
  form.tradingsymbol.value = selection.symbol;
  form.transaction_type.value = selection.action;
  form.exchange.value = selection.exchange;
  form.product.value = "NRML";
  form.quantity.value = String(selection.lotSize);
  configureManualInstrumentCategory();
  configureManualOrderType();
  $("#manualOptionChainModal").classList.add("hidden");
  $("#manualSymbolHelp").textContent = `${selections.length} option contract${selections.length === 1 ? "" : "s"} selected from the live option chain.`;
  renderManualSelectedOrders();
});
$("#manualOrderForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (state.manualOrder.busy) return;
  const form = event.currentTarget;
  const row = state.manualOrder.row;
  if (row && !form.reportValidity()) return;
  const payload = {
    mode: form.mode.value,
    brokerId: Number(form.brokerId.value),
    quantity: Number(form.quantity.value),
    order_type: form.order_type.value,
    price: form.price.disabled ? 0 : Number(form.price.value),
  };
  if (!row) Object.assign(payload, {
    tradingsymbol: form.tradingsymbol.value.trim().toUpperCase(),
    exchange: form.exchange.value,
    transaction_type: form.transaction_type.value,
    product: form.product.value,
  });
  const selections = !row ? state.manualOptionSelections : [];
  if (!row && !selections.length) return manualOrderError("Select an instrument or add an order first.");
  const orderPayloads = selections.length
    ? selections.map(manualSelectionPayload)
    : [payload];
  for (const item of orderPayloads) {
    if (!Number.isInteger(item.quantity) || item.quantity < 1) return manualOrderError("Each order needs a positive whole number of units.");
    if (!item.brokerId) return manualOrderError("Each order needs an initialized broker account. Remove and re-add orders missing an account.");
    if (item.order_type === "LIMIT" && !(Number.isFinite(item.price) && item.price > 0)) return manualOrderError("Each limit order needs a positive price. Remove and re-add orders missing a price.");
    if (item.stoploss_enabled && !(Number.isFinite(item.stoploss_price) && item.stoploss_price > 0)) return manualOrderError("Enter a stop-loss trigger for each enabled order, or turn its stop-loss off.");
    if (![item.stoploss_price ?? 0, item.stoploss_limit_price ?? 0].every(value => Number.isFinite(value) && value >= 0)) return manualOrderError("Stop-loss prices must be finite positive numbers, or left empty.");
    if (item.stoploss_limit_price && !item.stoploss_price) return manualOrderError("Set a stop-loss trigger before its limit price.");
    if (item.stoploss_price && item.stoploss_limit_price && (item.transaction_type === "BUY" ? item.stoploss_limit_price > item.stoploss_price : item.stoploss_limit_price < item.stoploss_price)) return manualOrderError("A BUY entry needs an exit limit at or below its trigger; a SELL entry needs it at or above.");
  }
  if (orderPayloads.some(item => item.mode === "live")) {
    const confirmation = row ? orderConfirmation(payload, "Modify")
      : `Place ${orderPayloads.length} orders?\n${orderPayloads.map(item => `${item.mode.toUpperCase()} · Broker ${item.brokerId} · ${item.transaction_type} ${item.tradingsymbol} · ${item.exchange} · ${item.quantity} units · ${item.product} · ${item.order_type}${item.order_type === "LIMIT" ? ` ${money(item.price)}` : ""}${item.stoploss_price ? ` · SL trigger ${money(item.stoploss_price)} / limit ${money(item.stoploss_limit_price || item.stoploss_price)}` : ""}`).join("\n")}`;
    if (!confirm(confirmation)) return;
  }
  if (!row) {
    const fingerprint = JSON.stringify(orderPayloads);
    if (state.manualOrder.intent?.fingerprint !== fingerprint) {
      state.manualOrder.intent = { fingerprint, requestId: manualRequestId() };
    }
    payload.requestId = state.manualOrder.intent.requestId;
  }
  state.manualOrder.busy = true;
  manualOrderError();
  const controls = $$("input, select, button", form).map(input => ({ input, disabled: input.disabled }));
  controls.forEach(({ input }) => { input.disabled = true; });
  const submit = $("#manualOrderSubmit");
  submit.textContent = row ? "Saving…" : "Submitting…";
  try {
    const results = [];
    for (const [index, orderPayload] of orderPayloads.entries()) {
      if (!row) orderPayload.requestId = selections[index].requestId ||= manualRequestId();
      const result = await api(row ? `/api/manual-orders/${encodeURIComponent(row.order_id)}` : "/api/manual-orders", {
        method: row ? "PUT" : "POST", body: JSON.stringify(orderPayload),
      });
      if (result.ok === false) throw new Error(result.error || result.message || "Order rejected");
      results.push(result);
      if (!row) state.manualOptionSelections = state.manualOptionSelections.filter(item => item !== selections[index]);
    }
    const result = results[results.length - 1] || {};
    if (!row) state.manualOrder.intent = null;
    $("#manualOrderModal").classList.add("hidden");
    state.bookMode = orderPayloads[orderPayloads.length - 1].mode;
    $$(".book-mode").forEach(button => {
      const active = button.dataset.mode === state.bookMode;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    state.tab = "orders";
    $$(".tab").forEach(button => button.classList.toggle("active", button.dataset.tab === "orders"));
    const failedProtection = results.some(item => item.protection?.status === "Failed");
    notice(failedProtection ? "Entry submitted, but stop-loss protection failed. Check the order book."
      : selections.length > 1
      ? `${selections.length} manual orders submitted.`
      : result.message || `Order ${result.orderId || row?.order_id || ""} ${row ? "modification submitted" : "submitted"}.`, failedProtection ? "error" : "success");
    await loadBooks();
  } catch (error) {
    manualOrderError(error.message);
  } finally {
    state.manualOrder.busy = false;
    controls.forEach(({ input, disabled }) => { input.disabled = disabled; });
    submit.textContent = row ? "Save Changes" : "Place Order";
    renderManualSelectedOrders();
  }
});

$$('#strategyForm .segment-tab').forEach(tab => tab.addEventListener("click", () => {
  const form = $("#strategyForm");
  if (form.dataset.lockedScope && tab.dataset.scope !== form.dataset.lockedScope) return;
  const previousScope = form.scope.value;
  if (previousScope !== tab.dataset.scope) form.instrumentCsv.value = "";
  setStrategyScope(tab.dataset.scope);
}));

$$('#backtestForm .backtest-segment-tab').forEach(tab => tab.addEventListener("click", () => {
  setBacktestScope(tab.dataset.scope);
}));

$("#strategyForm").selectedScript.addEventListener("change", event => {
  const form = $("#strategyForm");
  form.expiry.value = "";
  form.strikePrice.value = "";
  form.strikeSelection.value = "ATM";
  form.sellOptionSelection.value = "ATM";
  selectStrategyScript(form, event.target.value);
  loadStrategyStrikes();
});

$("#sellOptionPicker").addEventListener("click", () => {
  state.soldStrikeDraft = $("#strategyForm").strikeSelection.value === "SPECIFIC"
    ? $("#strategyForm").strikePrice.value
    : "";
  state.soldOptionDraft = {
    optionType: $("#strategyForm").soldOptionType.value || "CE",
    action: $("#strategyForm").soldOptionAction.value || "SELL",
    strike: $("#strategyForm").strikePrice.value || "",
  };
  const expiry = $("#strategyForm").expiry.value;
  if (state.strategyStrikeData && state.strategyStrikeData.expiry !== (expiry || state.strategyStrikeData.expiries?.[0])) state.strategyStrikeData = null;
  if (!state.strategyStrikeData) {
    $("#soldStrikeExpiry").innerHTML = `<option value="${escapeHtml(expiry)}">${escapeHtml(expiry || "Loading expiries…")}</option>`;
    $("#soldStrikeExpiry").value = expiry;
    $("#soldStrikeExpiry").disabled = true;
  }
  renderSoldStrikeChain(true);
  openModal("soldStrikeModal");
  void loadSoldStrikeExpiries();
  startSoldStrikeQuotes();
});

$("#soldStrikeExpiry").addEventListener("change", () => {
  ++state.strikeRequest;
  configureStrikeSelection();
  state.soldStrikeDraft = "";
  state.soldOptionDraft = null;
  state.strategyStrikeData = null;
  renderSoldStrikeChain(false);
  $("#soldStrikeMeta").textContent = "Select a strike from the chosen expiry.";
  startSoldStrikeQuotes();
});

$("#soldStrikeChain").addEventListener("click", event => {
  const row = event.target.closest("[data-strike-row]");
  if (!row) return;
  state.soldStrikeDraft = row.dataset.strikeRow;
  state.soldOptionDraft = { strike: row.dataset.strikeRow, optionType: "CE", action: "SELL" };
  renderSoldStrikeChain(false);
});

$("#soldStrikeChain").addEventListener("keydown", event => {
  if (!['Enter', ' '].includes(event.key)) return;
  const row = event.target.closest("[data-strike-row]");
  if (!row) return;
  event.preventDefault();
  state.soldStrikeDraft = row.dataset.strikeRow;
  state.soldOptionDraft = { strike: row.dataset.strikeRow, optionType: "CE", action: "SELL" };
  renderSoldStrikeChain(false);
});

$("#soldStrikeApply").addEventListener("click", () => {
  const form = $("#strategyForm");
  if (!state.soldStrikeDraft || !state.strategyStrikeData?.rows.some(row => String(row.strike) === String(state.soldStrikeDraft))) return;
  form.sellOptionSelection.value = "SPECIFIC";
  form.strikeSelection.value = "SPECIFIC";
  form.strikePrice.value = state.soldStrikeDraft;
  form.expiry.value = state.strategyStrikeData.expiry;
  configureStrikeSelection();
  fillStrikeSelect(form.sellOptionSelection, state.strategyStrikeData.choices, "SPECIFIC");
  $("#strikeSelectionHelp").textContent = `${state.strategyStrikeData.instrument} · ${form.expiry.value} expiry · reference ${marketNumber(state.strategyStrikeData.referencePrice)}.`;
  form.soldOptionType.value = state.soldOptionDraft.optionType;
  form.soldOptionAction.value = state.soldOptionDraft.action;
  form.strategyType.value = state.soldOptionDraft.action.toLowerCase();
  updateSoldStrikeTrigger();
  stopSoldStrikeQuotes();
  $("#soldStrikeModal").classList.add("hidden");
});

$("#instrumentCsv").addEventListener("input", renderInstrumentPreview);
$("#strategyForm").quantity.addEventListener("input", renderInstrumentPreview);
$("#strategyForm").product.addEventListener("change", renderInstrumentPreview);
$("#instrumentCsvFile").addEventListener("change", async event => {
  const file = event.target.files?.[0];
  if (!file) return;
  const text = await file.text();
  $("#instrumentCsv").value = text;
  if (csvLooksLikeEquityScreener(text)) setStrategyScope("EQUITY");
  renderInstrumentPreview();
});

$("#brokerForm").addEventListener("submit", async event => {
  event.preventDefault();
  const formElement = event.currentTarget;
  const submitButton = formElement.querySelector('[type="submit"]');
  const form = new FormData(formElement);
  submitButton.disabled = true;
  submitButton.textContent = "Saving…";
  try {
    const result = await api("/api/brokers", { method: "POST", body: JSON.stringify(Object.fromEntries(form)) });
    closeModals();
    if (result.requiresInitialization) location.href = `/brokers/${result.broker.id}/initialize`;
    else {
      formElement.reset();
      configureBrokerForm();
      await loadDashboard();
      notice(`${result.broker.name} is initialized and active for live orders.`, "success");
    }
  } catch (error) {
    const errorBox = $("#brokerFormError");
    const prefix = formElement.broker.value === "kotak" ? "Kotak initialization failed" : "Broker save failed";
    errorBox.textContent = `${prefix}: ${error.message}`;
    errorBox.classList.remove("hidden");
    notice(error.message);
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Save Broker";
  }
});

$("#brokerForm").broker.addEventListener("change", configureBrokerForm);
configureBrokerForm();

$("#strategyForm").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form));
  const instruments = renderInstrumentPreview();
  if (instruments === null) return;
  if (form.scope.value === "EQUITY" && !instruments.length) {
    notice("Upload or paste at least one equity symbol in the CSV list.");
    return;
  }
  delete data.instrumentCsv;
  if (instruments.length) data.instruments = instruments;
  data.activeBrokerId = state.brokerId;
  data.timeframes = [Number(form.timeframe.value)];
  data.emaLength = Number(form.emaLength.value);
  data.stopLossPercent = 0;
  data.stopLossAmountEnabled = form.scope.value === "FNO" && form.stopLossAmountEnabled.value === "true";
  data.stopLossAmount = Number(form.stopLossAmount.value || 0);
  if (form.scope.value === "FNO") {
    data.sellOptionSelection = form.sellOptionSelection.value;
    data.hedgePremiumPercent = Number(form.hedgePremiumPercent.value);
    data.stoplossHedgePremiumPercent = Number(form.stoplossHedgePremiumPercent.value);
  }
  data.placeOrder = true;
  data.forceRefresh = false;
  data.trailingEnabled = false;
  try {
    const result = await api(`/api/strategies/${data.strategyKey}/start`, { method: "POST", body: JSON.stringify(data) });
    closeModals();
    state.consoleKey = data.strategyKey;
    state.marketKey = data.strategyKey;
    const skipped = result.skippedInstruments || [];
    const skippedMessage = skipped.length
      ? ` ${skipped.length} unavailable symbol(s) skipped: ${skipped.map(item => item.symbol).join(", ")}.`
      : "";
    notice(`${indexes()[data.strategyKey]?.label || data.strategyKey} strategy started.${skippedMessage}`, "success");
    await loadDashboard();
  } catch (error) {
    notice(error.message);
  }
});

$("#backtestForm").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("#runBacktest");
  const errorBox = $("#backtestError");
  const data = Object.fromEntries(new FormData(form));
  data.activeBrokerId = state.brokerId;
  data.timeframe = Number(data.timeframe);
  data.emaLength = Number(data.emaLength);
  data.stopLossPercent = Number(data.stopLossPercent);
  data.quantity = Number(data.quantity);
  errorBox.classList.add("hidden");
  $("#backtestResults").classList.add("hidden");
  button.disabled = true;
  button.textContent = "Running…";
  try {
    renderBacktest(await api("/api/backtest", { method: "POST", body: JSON.stringify(data) }));
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.classList.remove("hidden");
  } finally {
    button.disabled = false;
    button.textContent = "Run Backtest";
  }
});

$("#emergencyButton").addEventListener("click", async () => {
  if (!confirm("This will exit every open live strategy trade. Strategies will remain running. Continue?")) return;
  try {
    const result = await api("/api/emergency-exit", { method: "POST", body: "{}" });
    notice(result.results.length ? `Emergency exit sent for ${result.results.length} position(s); strategies remain running.` : "No open positions found; strategies remain running.", "success");
    await loadDashboard();
  } catch (error) {
    notice(error.message);
  }
});

$("#refreshBooks").addEventListener("click", async () => {
  const button = $("#refreshBooks");
  button.disabled = true;
  button.classList.add("is-refreshing");
  try {
    await loadBooks();
  } finally {
    button.disabled = false;
    button.classList.remove("is-refreshing");
  }
});
$("#downloadTrades").addEventListener("click", async event => {
  event.preventDefault();
  const input = $("#tradeCsvDate");
  const runDay = input.value || exchangeDay();
  if (input.min && runDay < input.min) return tradeCsvMessage("It stores only one month of data.");
  if (input.max && runDay > input.max) return tradeCsvMessage("Future trade CSV is not available.");
  tradeCsvMessage("");
  try {
    const response = await fetch(`/api/trades/download?kind=${state.bookMode}&runDay=${encodeURIComponent(runDay)}`, {
      credentials: "same-origin",
      headers: { "X-Dashboard-User": window.DASHBOARD_USER || "" },
    });
    if (response.status === 401 || response.redirected && new URL(response.url).pathname === "/login") {
      location.href = "/login";
      return;
    }
    if (!response.ok) {
      if (response.status === 404) {
        const csv = tradeBookCsv(bookModeRows(state.books.trades), runDay);
        if (csv) {
          const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
          const link = document.createElement("a");
          link.href = URL.createObjectURL(blob);
          link.download = `shiv_${state.bookMode}_trades_${runDay}.csv`;
          document.body.appendChild(link);
          link.click();
          link.remove();
          setTimeout(() => URL.revokeObjectURL(link.href), 0);
          return tradeCsvMessage(`Downloaded ${link.download}`, "success");
        }
      }
      let payload = {};
      try {
        payload = await response.json();
      } catch {}
      throw new Error(payload.error || "CSV download failed");
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    const filename = match?.[1] || `shiv_${state.bookMode}_${runDay}.csv`;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    URL.revokeObjectURL(link.href);
    link.remove();
    tradeCsvMessage(`Downloaded ${filename}`, "success");
  } catch (error) {
    tradeCsvMessage(error.message);
  }
});
function selectBookTab(tab) {
  state.tab = tab.dataset.tab;
  state.bookSort = null;
  $$("#books .tab").forEach(item => {
    const active = item === tab;
    item.classList.toggle("active", active);
    item.setAttribute("aria-selected", String(active));
    item.tabIndex = active ? 0 : -1;
  });
  renderBook();
}
$$("#books .tab").forEach(tab => {
  tab.addEventListener("click", () => selectBookTab(tab));
  tab.addEventListener("keydown", event => {
    const tabs = $$("#books .tab");
    const index = tabs.indexOf(tab);
    let next;
    if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
    if (event.key === "ArrowLeft") next = tabs[(index + tabs.length - 1) % tabs.length];
    if (event.key === "Home") next = tabs[0];
    if (event.key === "End") next = tabs.at(-1);
    if (next) { event.preventDefault(); selectBookTab(next); next.focus(); }
  });
});
$("#bookSearch").addEventListener("input", event => {
  state.bookSearch = event.target.value;
  renderBook();
});
$("#bookHead").addEventListener("click", event => {
  const button = event.target.closest(".book-sort");
  if (!button) return;
  const key = button.dataset.sort;
  state.bookSort = { key, direction: state.bookSort?.key === key && state.bookSort.direction === "asc" ? "desc" : "asc" };
  renderBook();
  $$(".book-sort").find(item => item.dataset.sort === key)?.focus({ preventScroll: true });
});
document.addEventListener("keydown", event => {
  const modal = $("#positionInfoModal");
  if (modal.classList.contains("hidden")) return;
  if (event.key === "Escape") { event.preventDefault(); closeModals(); }
  if (event.key === "Tab") {
    const buttons = $$("button:not([disabled]), [href], [tabindex='0']", modal);
    const first = buttons[0], last = buttons.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }
});
$$('.book-mode').forEach(button => button.addEventListener("click", () => {
  state.bookMode = button.dataset.mode;
  $$('.book-mode').forEach(item => {
    const active = item === button;
    item.classList.toggle("active", active);
    item.setAttribute("aria-pressed", String(active));
  });
  tradeCsvMessage("");
  renderBook();
}));
$$(".console-tab").forEach(tab => tab.addEventListener("click", () => {
  state.consoleKey = tab.dataset.key;
  renderConsole();
}));

setInterval(() => {
  $("#marketClock").textContent = new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}, 1000);

const params = new URLSearchParams(location.search);
if (params.get("broker_ready")) notice("Zerodha account initialized successfully.", "success");
if (params.get("broker_error")) notice(params.get("broker_error"));

renderMarketFeed();
loadDashboard();
setInterval(loadDashboard, 5000);
setInterval(() => { void loadMarketFeed(false); }, 1000);
setInterval(() => { void loadPositionLtps(); }, 1000);
