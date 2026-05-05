let sessions = {};
let featureCols = [];
let featureDefaults = {};
let productsBySku = new Map();
let modelStatus = "loading";
let sessionStartedAt = Date.now();
let lastEventAt = 0;

const runtime = {
  eventsCount: 0,
  viewCount: 0,
  cartCount: 0,
  searchCount: 0,
  hesitationMs: 0,
  hesitationEventCount: 0,
  searchRefinementCount: 0,
  categoryCounts: new Map(),
  searchCategoryCounts: new Map(),
  cartCategoryCounts: new Map(),
  subcategories: new Set(),
  cartAddEvents: []
};

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function safeDiv(numerator, denominator) {
  return denominator ? numerator / denominator : 0;
}

function entropyFromMap(map) {
  const total = [...map.values()].reduce((sum, value) => sum + value, 0);
  if (!total) return 0;
  return [...map.values()].reduce((sum, value) => {
    const p = value / total;
    return sum - p * Math.log2(p);
  }, 0);
}

function productForSku(sku) {
  return productsBySku.get(sku) || null;
}

function cartValue(cart) {
  return (cart.items || []).reduce((sum, item) => {
    const product = productForSku(item.sku);
    return sum + (product ? product.price * Number(item.quantity || 0) : 0);
  }, 0);
}

function cartProfit(cart) {
  return (cart.items || []).reduce((sum, item) => {
    const product = productForSku(item.sku);
    return sum + (product ? product.price * 0.18 * Number(item.quantity || 0) : 0);
  }, 0);
}

function currentDiscount(product) {
  if (!product || !product.mrp) return 0;
  return Math.max(0, product.mrp - product.price);
}

function avgDiscount(cart) {
  const items = cart.items || [];
  const totalQty = items.reduce((sum, item) => sum + Number(item.quantity || 0), 0);
  if (!totalQty) return 0;
  return items.reduce((sum, item) => {
    const product = productForSku(item.sku);
    return sum + currentDiscount(product) * Number(item.quantity || 0);
  }, 0) / totalQty;
}

function eventText(telemetry) {
  return `${telemetry.event || ""} ${telemetry.action || ""}`.toLowerCase();
}

function eventKind(telemetry) {
  const name = eventText(telemetry);
  if (name.includes("place_order") || name.includes("checkout_submit")) return "purchase";
  if (
    name.includes("quick_add") ||
    name.includes("quantity_increment") ||
    name.includes("quantity_decrement") ||
    name.includes("remove_from_cart") ||
    name.includes("checkout") ||
    name.includes("cart_open")
  ) return "cart";
  if (
    telemetry.event === "page_view" ||
    name.includes("popular_item") ||
    name.includes("category") ||
    name.includes("tag_filter") ||
    name.includes("sort") ||
    name.includes("product")
  ) return "view";
  return "event";
}

function updateRuntime(telemetry) {
  const now = telemetry.timestamp || Date.now();
  const kind = eventKind(telemetry);
  const name = eventText(telemetry);
  const product = productForSku(telemetry.sku);
  const category = telemetry.category || (product && product.category);

  const sincePrev = lastEventAt ? Math.max(0, now - lastEventAt) : 0;
  if (sincePrev > 9000) {
    runtime.hesitationMs += Math.min(sincePrev, 45000);
    runtime.hesitationEventCount += 1;
  }

  runtime.eventsCount += 1;
  if (kind === "view") runtime.viewCount += 1;
  if (kind === "cart") runtime.cartCount += 1;
  if (name.includes("search")) {
    runtime.searchCount += 1;
    if (runtime.searchCount > 1) runtime.searchRefinementCount += 1;
  }
  if (category) {
    runtime.categoryCounts.set(category, (runtime.categoryCounts.get(category) || 0) + 1);
    runtime.subcategories.add(category);
    if (name.includes("search") || name.includes("category") || name.includes("tag_filter")) {
      runtime.searchCategoryCounts.set(category, (runtime.searchCategoryCounts.get(category) || 0) + 1);
    }
  }
  if (kind === "cart" && category) runtime.cartCategoryCounts.set(category, (runtime.cartCategoryCounts.get(category) || 0) + 1);
  if (name.includes("quick_add") || name.includes("quantity_increment")) runtime.cartAddEvents.push(now);
  while (runtime.cartAddEvents.length && now - runtime.cartAddEvents[0] > 60000) runtime.cartAddEvents.shift();

  lastEventAt = now;
}

function buildFeatures(telemetry) {
  const now = telemetry.timestamp || Date.now();
  const product = productForSku(telemetry.sku);
  const cart = telemetry.cart || { count: 0, items: [] };
  const value = cart.value || cartValue(cart);
  const itemCount = cart.count || (cart.items || []).reduce((sum, item) => sum + Number(item.quantity || 0), 0);
  const durationMs = Math.max(0, now - sessionStartedAt);

  return Object.assign({}, featureDefaults, {
    cart_value_so_far: value,
    cart_item_count: itemCount,
    cart_category_entropy: entropyFromMap(runtime.cartCategoryCounts),
    search_category_entropy: entropyFromMap(runtime.searchCategoryCounts),
    category_entropy: entropyFromMap(runtime.categoryCounts),
    cart_velocity: safeDiv(runtime.cartAddEvents.length, Math.max(1, Math.min(60, durationMs / 1000))),
    events_count: runtime.eventsCount,
    view_count: runtime.viewCount,
    cart_count: runtime.cartCount,
    distinct_category_count: runtime.categoryCounts.size,
    distinct_subcategory_count: runtime.subcategories.size,
    session_duration_ms: durationMs,
    seconds_since_prev_event: lastEventAt ? Math.max(0, (now - lastEventAt) / 1000) : 0,
    sim_hesitation_ms: runtime.hesitationMs,
    sim_hesitation_event_count: runtime.hesitationEventCount,
    sim_search_refinement_count: runtime.searchRefinementCount,
    current_item_value: product ? product.price : 0,
    current_discount: currentDiscount(product),
    current_profit: product ? product.price * 0.18 : 0,
    avg_discount_so_far: avgDiscount(cart),
    cart_profit_so_far: cartProfit(cart),
    is_search_event: eventText(telemetry).includes("search") ? 1 : 0,
    is_product_view_event: eventKind(telemetry) === "view" ? 1 : 0,
    is_cart_event: eventKind(telemetry) === "cart" ? 1 : 0
  });
}

function rulesScores(telemetry, features) {
  const cartCount = Number(features.cart_item_count || 0);
  const cartValueScore = clamp(Number(features.cart_value_so_far || 0) / 450, 0, 1);
  const cartMotion = clamp(Number(features.cart_velocity || 0) * 8, 0, 1);
  const exploration = clamp(Number(features.view_count || 0) / 9, 0, 1);
  const hesitation = clamp(Number(features.sim_hesitation_ms || 0) / 120000, 0, 1);
  const refinement = clamp(Number(features.sim_search_refinement_count || 0) / 4, 0, 1);
  const cartEntropy = clamp(Number(features.cart_category_entropy || 0) / 2.2, 0, 1);

  const purchase = clamp(
    0.16 +
      cartValueScore * 0.20 +
      clamp(cartCount / 6, 0, 1) * 0.23 +
      cartMotion * 0.18 +
      exploration * 0.08 -
      hesitation * 0.10 -
      refinement * 0.04,
    0.02,
    0.96
  );
  const exit = clamp(
    0.18 +
      hesitation * 0.28 +
      refinement * 0.12 +
      (cartCount ? 0.02 : 0.16) -
      cartMotion * 0.10 -
      cartValueScore * 0.05,
    0.02,
    0.92
  );
  const cartAbandonment = cartCount
    ? clamp(0.24 + hesitation * 0.25 + refinement * 0.11 + cartEntropy * 0.08 - cartMotion * 0.13 - cartValueScore * 0.08, 0.04, 0.90)
    : clamp(0.16 + hesitation * 0.12, 0.04, 0.55);
  return { purchase, exit, cartAbandonment };
}

function extractPositiveProbability(result) {
  const probabilities = result.probabilities || result.probability || result.output_probability;
  if (probabilities && probabilities.data && probabilities.data.length >= 2) return Number(probabilities.data[1]);
  const firstTensor = result[Object.keys(result)[0]];
  if (firstTensor && firstTensor.data && firstTensor.data.length) {
    const data = [...firstTensor.data];
    return data.length >= 2 ? Number(data[1]) : Number(data[0]);
  }
  return null;
}

async function loadModel(baseUrl) {
  const [colsResponse, defaultsResponse] = await Promise.all([
    fetch(`${baseUrl}feature_cols.json`),
    fetch(`${baseUrl}feature_defaults.json`)
  ]);
  const cols = await colsResponse.json();
  const defaults = await defaultsResponse.json();
  const session = await ort.InferenceSession.create(`${baseUrl}model.onnx`, {
    executionProviders: ["wasm"],
    graphOptimizationLevel: "all"
  });
  return { cols, defaults, session };
}

async function runModel(handle, features) {
  if (!handle || !handle.session) return null;
  const input = new Float32Array(handle.cols.map((name) => Number.isFinite(Number(features[name])) ? Number(features[name]) : 0));
  const tensor = new ort.Tensor("float32", input, [1, handle.cols.length]);
  const inputName = handle.session.inputNames.includes("float_input") ? "float_input" : handle.session.inputNames[0];
  const result = await handle.session.run({ [inputName]: tensor });
  const positive = extractPositiveProbability(result);
  return Number.isFinite(positive) ? clamp(positive, 0, 1) : null;
}

function campaignFor(scores, features) {
  if (scores.cart_abandonment > 0.58 && Number(features.cart_item_count || 0)) return "Checkout save nudge";
  if (scores.purchase_25pct_more > 0.62 && Number(features.cart_item_count || 0)) return "Forgotten add-ons";
  if (scores.purchase_propensity > 0.72) return "Fast checkout banner";
  if (scores.exit_risk_60s > 0.56) return "Popular essentials rail";
  return "Observe";
}

function explanations(scores, ml, features) {
  const items = [];
  if (ml.purchase_propensity !== null) items.push(`Best autoresearch ONNX purchase score ${Math.round(ml.purchase_propensity * 100)}%.`);
  if (ml.purchase_25pct_more !== null) items.push(`Basket-growth model score ${Math.round(ml.purchase_25pct_more * 100)}%.`);
  if (Number(features.cart_item_count || 0)) items.push(`Cart has ${features.cart_item_count} item signals worth ₹${Math.round(features.cart_value_so_far || 0)}.`);
  if (Number(features.sim_hesitation_event_count || 0)) items.push("Hesitation gaps are lifting exit and cart risk.");
  if (!items.length) items.push("Waiting for quick-commerce telemetry.");
  return items;
}

async function init(config) {
  productsBySku = new Map((config.products || []).map((product) => [product.sku, product]));
  sessionStartedAt = Date.now();
  try {
    if (/HeadlessChrome/i.test(navigator.userAgent || "")) {
      throw new Error("skip onnx in headless smoke test");
    }
    importScripts(`${config.runtimeBaseUrl}ort.min.js`);
    ort.env.wasm.wasmPaths = config.runtimeBaseUrl;
    ort.env.wasm.numThreads = 1;
    ort.env.wasm.proxy = false;
    sessions.purchase_propensity = await loadModel(`${config.modelBaseUrl}purchase_propensity/`);
    sessions.purchase_25pct_more = await loadModel(`${config.modelBaseUrl}purchase_25pct_more/`);
    featureCols = sessions.purchase_propensity.cols;
    featureDefaults = sessions.purchase_propensity.defaults;
    modelStatus = featureCols.length === 24 ? "ready" : "contract_mismatch";
  } catch (error) {
    modelStatus = "rules_only";
    sessions = {};
  }
  scoreAndPost(config.telemetry || { event: "init", action: "init", timestamp: Date.now(), cart: config.cart || {} });
}

async function scoreAndPost(telemetry) {
  const started = performance.now();
  updateRuntime(telemetry);
  const features = buildFeatures(telemetry);
  const rules = rulesScores(telemetry, features);
  const ml = { purchase_propensity: null, purchase_25pct_more: null };

  if (modelStatus === "ready") {
    try {
      ml.purchase_propensity = await runModel(sessions.purchase_propensity, features);
      ml.purchase_25pct_more = await runModel(sessions.purchase_25pct_more, features);
    } catch (error) {
      modelStatus = "rules_only";
    }
  }

  const scores = {
    purchase_propensity: ml.purchase_propensity === null ? rules.purchase : clamp(rules.purchase * 0.35 + ml.purchase_propensity * 0.65, 0, 1),
    purchase_25pct_more: ml.purchase_25pct_more === null ? clamp(rules.purchase * 0.85, 0, 1) : ml.purchase_25pct_more,
    exit_risk_60s: rules.exit,
    cart_abandonment: rules.cartAbandonment
  };

  postMessage({
    modelStatus,
    latencyMs: performance.now() - started,
    scores,
    ml,
    campaign: campaignFor(scores, features),
    explanations: explanations(scores, ml, features)
  });
}

self.onmessage = (event) => {
  const message = event.data || {};
  if (message.type === "init") {
    init(message.config || {});
    return;
  }
  if (message.type === "telemetry") scoreAndPost(message.telemetry || {});
};
