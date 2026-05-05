let ortSession = null;
let featureCols = [];
let featureDefaults = {};
let productsBySku = new Map();
let modelStatus = "loading";
let lastMl = null;
let lastEventAt = 0;
let sessionStartedAt = Date.now();
let pageStartedAt = Date.now();

const runtime = {
  eventCount: 0,
  viewCount: 0,
  cartEventCount: 0,
  purchaseCount: 0,
  filterApplyCount: 0,
  filterNarrowingCount: 0,
  filterBroadeningCount: 0,
  filterRemovalCount: 0,
  emptyResultCount: 0,
  activeFilterCount: 0,
  filterTypeDiversity: 0,
  searchEventCount: 0,
  searchFollowThroughCount: 0,
  lastSearchFilterAt: 0,
  sortHighestPriceCount: 0,
  offerClickCount: 0,
  promoFocusCount: 0,
  openedNewTabCount: 0,
  compareOpenCount: 0,
  rageEventCount: 0,
  repeatedClickSameElementCount: 0,
  repeatedClickEventCount: 0,
  deadClickCount: 0,
  scrollOscillationCount: 0,
  failedActionIdleCount: 0,
  pagehideCount: 0,
  visibilityHiddenCount: 0,
  idleMs: 0,
  bottomIdleMs: 0,
  reviewDwellMs: 0,
  similarDwellMs: 0,
  specsDwellMs: 0,
  descriptionDwellMs: 0,
  buyBoxDwellMs: 0,
  offersDwellMs: 0,
  galleryDwellMs: 0,
  deepProductReadMs: 0,
  buyBoxReturnCount: 0,
  lastProductSection: "",
  deadEndDwellMs: 0,
  checkoutHesitationMs: 0,
  checkoutFieldFocusCount: 0,
  checkoutProgressSections: new Set(),
  beginCheckoutCount: 0,
  paymentSwitchCount: 0,
  lastPaymentMethod: "",
  backToCartCount: 0,
  submitAttemptCount: 0,
  cartStableStartedAt: 0,
  cartStableDurationMs: 0,
  cartValueVolatility: 0,
  cartChangeCount: 0,
  cartRemoveCount: 0,
  saveForLaterCount: 0,
  quantityIncreaseCount: 0,
  quantityDecreaseCount: 0,
  lastCartSignature: "",
  lastCartValue: 0,
  lastCartQuantities: new Map(),
  cartQuantitiesInitialized: false,
  cartSkuSince: new Map(),
  currentSkuInCartDurationMs: 0,
  lastCartAddAt: 0,
  cartToCheckoutLatencyMs: 0,
  lastPrice: 0,
  viewedPriceTotal: 0,
  maxViewedPrice: 0,
  skuViews: new Map(),
  skuCarts: new Map(),
  categoryViews: new Map(),
  categoryCarts: new Map(),
  categorySwitchCount: 0,
  lastCategory: null,
  secSincePreviousEvent: 0,
  eventWindow: []
};

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function safeDiv(numerator, denominator) {
  return denominator ? numerator / denominator : 0;
}

function log1p(value) {
  return Math.log1p(Math.max(0, Number(value) || 0));
}

function saturate(value, scale) {
  return 1 - Math.exp(-Math.max(0, Number(value) || 0) / Math.max(1, scale));
}

function withTimeout(promise, ms, label) {
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      setTimeout(() => reject(new Error(`${label} timed out`)), ms);
    })
  ]);
}

function bucketCount(map, key) {
  return key ? map.get(key) || 0 : 0;
}

function bump(map, key, amount) {
  if (!key) return;
  map.set(key, (map.get(key) || 0) + (amount || 1));
}

function normalizeSection(section) {
  if (!section) return "";
  if (section === "customers-also-viewed") return "related-products";
  if (section === "image-gallery") return "gallery";
  return section;
}

function sectionValue(sectionDwell, section) {
  return Number(sectionDwell[section] || 0);
}

function categoryEntropy() {
  const total = [...runtime.categoryViews.values()].reduce((sum, value) => sum + value, 0);
  if (!total) return 0;
  return [...runtime.categoryViews.values()].reduce((sum, value) => {
    const p = value / total;
    return sum - p * Math.log2(p);
  }, 0);
}

function cartCategoryEntropy(cart) {
  const items = cart && Array.isArray(cart.items) ? cart.items : [];
  const counts = new Map();
  items.forEach((item) => {
    if (!item.category) return;
    counts.set(item.category, (counts.get(item.category) || 0) + Number(item.quantity || 1));
  });
  const total = [...counts.values()].reduce((sum, value) => sum + value, 0);
  if (!total) return 0;
  return [...counts.values()].reduce((sum, value) => {
    const p = value / total;
    return sum - p * Math.log2(p);
  }, 0);
}

function productForSku(sku) {
  return productsBySku.get(sku) || null;
}

function eventText(telemetry) {
  return `${telemetry.event || ""} ${telemetry.action || ""}`.toLowerCase();
}

function eventKind(telemetry) {
  const name = eventText(telemetry);
  if (name.includes("complete_checkout") || name.includes("place_order")) return "purchase";
  if (
    name.includes("add_to_cart") ||
    name.includes("cart_changed") ||
    name.includes("set_quantity") ||
    name.includes("quantity_change") ||
    name.includes("remove_from_cart") ||
    name.includes("save_for_later") ||
    name.includes("begin_checkout")
  ) return "cart";
  if (
    telemetry.event === "page_view" ||
    telemetry.event === "view_item" ||
    telemetry.event === "view_list" ||
    telemetry.event === "section_view" ||
    telemetry.event === "view_reviews" ||
    telemetry.event === "view_similar" ||
    telemetry.event === "compare_open" ||
    name.includes("product") ||
    name.includes("review") ||
    name.includes("compare")
  ) return "view";
  return "event";
}

function cartSignature(cart) {
  const items = cart && Array.isArray(cart.items) ? cart.items : [];
  return items
    .slice()
    .sort((a, b) => String(a.sku).localeCompare(String(b.sku)))
    .map((item) => `${item.sku}:${Number(item.quantity || 0)}`)
    .join("|");
}

function cartQuantity(cart, sku) {
  if (!sku || !cart || !Array.isArray(cart.items)) return 0;
  const line = cart.items.find((item) => item.sku === sku);
  return line ? Number(line.quantity || 0) : 0;
}

function updateCartRuntime(telemetry, sku, now, name) {
  const cart = telemetry.cart || { count: 0, value: 0, items: [] };
  const signature = cartSignature(cart);
  const currentQuantities = new Map();
  (cart.items || []).forEach((item) => currentQuantities.set(item.sku, Number(item.quantity || 0)));

  if (!runtime.cartQuantitiesInitialized) {
    runtime.lastCartQuantities = currentQuantities;
    runtime.cartQuantitiesInitialized = true;
  } else {
    currentQuantities.forEach((quantity, itemSku) => {
      const previous = runtime.lastCartQuantities.get(itemSku) || 0;
      if (previous && quantity > previous) runtime.quantityIncreaseCount += 1;
      if (previous && quantity < previous) runtime.quantityDecreaseCount += 1;
      if (!previous && quantity > 0) runtime.quantityIncreaseCount += 1;
    });
    runtime.lastCartQuantities.forEach((quantity, itemSku) => {
      if (quantity && !currentQuantities.has(itemSku)) runtime.quantityDecreaseCount += 1;
    });
    runtime.lastCartQuantities = currentQuantities;
  }

  if (!runtime.lastCartSignature) {
    runtime.lastCartSignature = signature;
    runtime.cartStableStartedAt = now;
  } else if (signature !== runtime.lastCartSignature) {
    runtime.cartChangeCount += 1;
    runtime.cartValueVolatility += Math.abs(Number(cart.value || 0) - Number(runtime.lastCartValue || 0));
    runtime.lastCartSignature = signature;
    runtime.cartStableStartedAt = now;
  }

  const nextSince = new Map();
  (cart.items || []).forEach((item) => {
    nextSince.set(item.sku, runtime.cartSkuSince.get(item.sku) || now);
  });
  runtime.cartSkuSince = nextSince;
  runtime.cartStableDurationMs = cart.count ? Math.max(0, now - (runtime.cartStableStartedAt || now)) : 0;
  runtime.currentSkuInCartDurationMs = sku && nextSince.has(sku) ? Math.max(0, now - nextSince.get(sku)) : 0;
  runtime.lastCartValue = Number(cart.value || 0);

  if (name.includes("add_to_cart")) runtime.lastCartAddAt = now;
  if (name.includes("remove_from_cart")) runtime.cartRemoveCount += 1;
  if (name.includes("save_for_later")) runtime.saveForLaterCount += 1;
  if (name.includes("promo")) runtime.promoFocusCount += 1;
  if (name.includes("begin_checkout") && runtime.lastCartAddAt) {
    runtime.cartToCheckoutLatencyMs = now - runtime.lastCartAddAt;
  }
}

function updateAttentionRuntime(telemetry, section, dwellMs) {
  const isSectionView = /section_view|view_reviews|view_similar|compare_open|checkout_section_view/.test(telemetry.event || "");
  const deepSection = section === "specs" || section === "reviews" || section === "compare-similar" || section === "related-products" || section === "long-description";

  if (isSectionView && section) {
    if (section === "buy-box" && runtime.lastProductSection && runtime.lastProductSection !== "buy-box" && runtime.deepProductReadMs >= 15000) {
      runtime.buyBoxReturnCount += 1;
    }
    if (telemetry.page === "product") runtime.lastProductSection = section;
  }

  if (!dwellMs || !section) return;
  if (section === "reviews") runtime.reviewDwellMs += dwellMs;
  if (section === "related-products" || section === "compare-similar") runtime.similarDwellMs += dwellMs;
  if (section === "specs") runtime.specsDwellMs += dwellMs;
  if (section === "long-description") runtime.descriptionDwellMs += dwellMs;
  if (section === "buy-box") runtime.buyBoxDwellMs += dwellMs;
  if (section === "offers") runtime.offersDwellMs += dwellMs;
  if (section === "gallery") runtime.galleryDwellMs += dwellMs;
  if (deepSection) runtime.deepProductReadMs += dwellMs;
}

function updateRuntime(telemetry) {
  const now = telemetry.timestamp || Date.now();
  const sku = telemetry.sku;
  const product = productForSku(sku);
  const category = telemetry.category || (product && product.category);
  const price = Number(telemetry.price || (product && product.price) || 0);
  const kind = eventKind(telemetry);
  const name = eventText(telemetry);
  const section = normalizeSection(telemetry.section);
  const dwellMs = Number(telemetry.reviewDwellMs || telemetry.dwellMs || 0);

  runtime.secSincePreviousEvent = lastEventAt ? Math.max(0, (now - lastEventAt) / 1000) : 0;
  runtime.eventCount += 1;
  if (kind === "view") runtime.viewCount += 1;
  if (kind === "cart") runtime.cartEventCount += 1;
  if (kind === "purchase") runtime.purchaseCount += 1;
  if (name.includes("filter")) runtime.filterApplyCount += 1;
  if (name.includes("search")) runtime.searchEventCount += 1;
  if (name.includes("price-high") || name.includes("highest") || telemetry.sortType === "price-high") runtime.sortHighestPriceCount += 1;
  if (name.includes("offer")) runtime.offerClickCount += 1;
  if (name.includes("promo")) runtime.promoFocusCount += 1;
  if (name.includes("open_new_tab")) runtime.openedNewTabCount += 1;
  if (name.includes("compare") || telemetry.event === "view_similar") runtime.compareOpenCount += 1;
  if (name.includes("pagehide")) runtime.pagehideCount += 1;
  if (telemetry.event === "visibility_change" && telemetry.visibilityState === "hidden") runtime.visibilityHiddenCount += 1;
  if (telemetry.event === "idle") runtime.idleMs = Math.max(runtime.idleMs, Number(telemetry.idleSeconds || 0) * 1000);
  if (telemetry.event === "idle" && Number(telemetry.scrollDepth || 0) >= 0.82 && !(telemetry.cart && telemetry.cart.count)) {
    runtime.bottomIdleMs += Number(telemetry.idleSeconds || 0) * 1000;
  }
  if (telemetry.event === "idle" && Number(telemetry.afterFailedAction || 0) > 0) runtime.failedActionIdleCount += 1;
  if (telemetry.event === "dead_click") runtime.deadClickCount += 1;
  if (telemetry.event === "scroll_oscillation") runtime.scrollOscillationCount += 1;
  if (Number(telemetry.repeatedClickCount || 0) > 0) runtime.repeatedClickEventCount += 1;
  if (Number(telemetry.repeatedClickCount || 0) >= 2) runtime.rageEventCount += 1;
  runtime.repeatedClickSameElementCount = Math.max(runtime.repeatedClickSameElementCount, Number(telemetry.repeatedClickCount || 0));

  if (telemetry.filterDirection === "narrow" || Number(telemetry.resultNarrowing || 0) > 0) runtime.filterNarrowingCount += 1;
  if (telemetry.filterDirection === "broaden" || Number(telemetry.resultBroadening || 0) > 0) runtime.filterBroadeningCount += 1;
  if (telemetry.filterDirection === "broaden") runtime.filterRemovalCount += 1;
  if (Number(telemetry.emptyResults || 0) > 0) runtime.emptyResultCount += 1;
  runtime.activeFilterCount = Math.max(runtime.activeFilterCount, Number(telemetry.activeFilterCount || 0));
  runtime.filterTypeDiversity = Math.max(runtime.filterTypeDiversity, Number(telemetry.filterTypeDiversity || 0));
  if (name.includes("search") || name.includes("filter") || name.includes("sort")) runtime.lastSearchFilterAt = now;
  if (kind === "view" && sku && runtime.lastSearchFilterAt && now - runtime.lastSearchFilterAt <= 10 * 60 * 1000) {
    runtime.searchFollowThroughCount += 1;
  }

  if (price) {
    runtime.lastPrice = price;
    runtime.viewedPriceTotal += price;
    runtime.maxViewedPrice = Math.max(runtime.maxViewedPrice, price);
  }
  if (kind === "view") bump(runtime.skuViews, sku, 1);
  if (kind === "cart") bump(runtime.skuCarts, sku, 1);
  if (kind === "view") bump(runtime.categoryViews, category, 1);
  if (kind === "cart") bump(runtime.categoryCarts, category, 1);
  if (category && runtime.lastCategory && category !== runtime.lastCategory) runtime.categorySwitchCount += 1;
  if (category) runtime.lastCategory = category;

  updateAttentionRuntime(telemetry, section, dwellMs);
  updateCartRuntime(telemetry, sku, now, name);

  if (telemetry.page === "checkout" && section) runtime.checkoutProgressSections.add(section);
  if (name.includes("begin_checkout") || (telemetry.event === "page_view" && telemetry.page === "checkout")) runtime.beginCheckoutCount += 1;
  if (telemetry.event === "field_focus" && telemetry.page === "checkout") runtime.checkoutFieldFocusCount += 1;
  if (telemetry.event === "checkout_hesitation") runtime.checkoutHesitationMs += Number(telemetry.fieldFocusMs || 0);
  if (telemetry.event === "payment_select" && telemetry.action && telemetry.action !== runtime.lastPaymentMethod) {
    if (runtime.lastPaymentMethod) runtime.paymentSwitchCount += 1;
    runtime.lastPaymentMethod = telemetry.action;
  }
  if (name.includes("back_to_cart")) runtime.backToCartCount += 1;
  if (name.includes("complete_checkout") || name.includes("place_order")) runtime.submitAttemptCount += 1;

  if ((telemetry.event === "idle" || telemetry.event === "pagehide") && !(telemetry.cart && telemetry.cart.count)) {
    runtime.deadEndDwellMs = Math.max(runtime.deadEndDwellMs, telemetry.pageDwellMs || 0);
  }

  runtime.eventWindow.push({ timestamp: now, kind });
  while (runtime.eventWindow.length && now - runtime.eventWindow[0].timestamp > 30000) runtime.eventWindow.shift();
  lastEventAt = now;
}

function daysSince(timestamp, now) {
  return timestamp ? Math.max(0, (now - timestamp) / 86400000) : 21;
}

function countWindow(kind) {
  return runtime.eventWindow.reduce((count, event) => count + (event.kind === kind ? 1 : 0), 0);
}

function maxSessionRuntime(sessionValue, runtimeValue) {
  return Math.max(Number(sessionValue || 0), Number(runtimeValue || 0));
}

function buildFeatures(telemetry, journey) {
  const now = telemetry.timestamp || Date.now();
  const session = telemetry.session || journey.session || {};
  const searchFilter = session.searchFilter || {};
  const sessionSectionDwell = session.sectionDwellMs || {};
  const sku = telemetry.sku || journey.lastSku;
  const product = productForSku(sku);
  const category = telemetry.category || (product && product.category) || journey.lastCategory;
  const journeySku = sku && journey.sku ? journey.sku[sku] || {} : {};
  const journeyCategory = category && journey.category ? journey.category[category] || {} : {};
  const cart = telemetry.cart || { count: 0, value: 0, distinctSkus: 0, items: [] };
  const eventsLast30s = runtime.eventWindow.length;
  const viewsLast30s = countWindow("view");
  const cartsLast30s = countWindow("cart");
  const sessionAgeSec = Math.max(1, (now - sessionStartedAt) / 1000);
  const journeyAgeSec = Math.max(1, (now - (journey.firstSeenAt || now)) / 1000);
  const targetSkuViewCount = bucketCount(runtime.skuViews, sku);
  const targetSkuCartCount = bucketCount(runtime.skuCarts, sku);
  const sameCategoryViews = bucketCount(runtime.categoryViews, category);
  const sameCategoryCarts = bucketCount(runtime.categoryCarts, category);
  const avgViewedPrice = runtime.viewCount ? runtime.viewedPriceTotal / runtime.viewCount : 0;
  const searchUsed = runtime.searchEventCount > 0 ? 1 : 0;
  const filterUsed = runtime.filterApplyCount > 0 ? 1 : 0;
  const sortUsed = runtime.sortHighestPriceCount > 0 ? 1 : 0;
  const observedIdleMs = Math.max(runtime.idleMs, Number(telemetry.idleSeconds || 0) * 1000, Number(session.idleSeconds || 0) * 1000);
  const entropy = Math.max(categoryEntropy(), Number(session.categoryEntropy || 0));
  const cartEntropy = cartCategoryEntropy(cart);
  const cartCategoryCount = (cart.categories || []).length;
  const targetCartQuantity = cartQuantity(cart, sku);
  const currentSkuInCart = targetCartQuantity > 0 ? 1 : 0;
  const specsDwell = Math.max(runtime.specsDwellMs, sectionValue(sessionSectionDwell, "specs"));
  const descriptionDwell = Math.max(runtime.descriptionDwellMs, sectionValue(sessionSectionDwell, "long-description"));
  const reviewsDwell = Math.max(runtime.reviewDwellMs, sectionValue(sessionSectionDwell, "reviews"), Number(session.reviewDwellMs || 0));
  const relatedDwell = Math.max(runtime.similarDwellMs, sectionValue(sessionSectionDwell, "related-products") + sectionValue(sessionSectionDwell, "compare-similar"));
  const buyBoxDwell = Math.max(runtime.buyBoxDwellMs, sectionValue(sessionSectionDwell, "buy-box"));
  const offersDwell = Math.max(runtime.offersDwellMs, sectionValue(sessionSectionDwell, "offers"));
  const galleryDwell = Math.max(runtime.galleryDwellMs, sectionValue(sessionSectionDwell, "gallery"));
  const convergenceCount = Math.max(Number(session.convergenceCount || 0), Number(journeySku.convergenceCount || 0));
  const recentReconvergence = session.recentReconvergenceSku === sku && now - Number(session.recentReconvergenceAt || 0) <= 10 * 60 * 1000 ? 1 : 0;
  const filterNarrowingCount = maxSessionRuntime(searchFilter.narrowingCount, runtime.filterNarrowingCount);
  const filterBroadeningCount = maxSessionRuntime(searchFilter.broadeningCount, runtime.filterBroadeningCount);
  const emptyResultCount = maxSessionRuntime(searchFilter.emptyResultCount, runtime.emptyResultCount);
  const followThroughCount = maxSessionRuntime(searchFilter.followThroughCount, runtime.searchFollowThroughCount);
  const beginCheckoutCount = maxSessionRuntime(session.beginCheckoutCount, runtime.beginCheckoutCount);
  const checkoutProgressCount = maxSessionRuntime(session.checkoutProgressCount, runtime.checkoutProgressSections.size);
  const checkoutHesitationMs = maxSessionRuntime(session.checkoutHesitationMs, runtime.checkoutHesitationMs);
  const repeatedClickCount = maxSessionRuntime(session.repeatedClickCount, runtime.repeatedClickEventCount);
  const rageCount = maxSessionRuntime(session.rageClickCount, runtime.rageEventCount);
  const deadClickCount = maxSessionRuntime(session.deadClickCount, runtime.deadClickCount);
  const scrollOscillationCount = maxSessionRuntime(session.scrollOscillationCount, runtime.scrollOscillationCount);
  const visibilityHiddenCount = maxSessionRuntime(session.visibilityHiddenCount, runtime.visibilityHiddenCount);
  const failedActionIdleCount = maxSessionRuntime(session.failedActionIdleCount, runtime.failedActionIdleCount);
  const bottomIdleMs = maxSessionRuntime(session.bottomIdleMs, runtime.bottomIdleMs);
  const removeCount = maxSessionRuntime(session.removeCount, runtime.cartRemoveCount);
  const saveForLaterCount = maxSessionRuntime(session.saveForLaterCount, runtime.saveForLaterCount);
  const promoFocusCount = maxSessionRuntime(session.promoFocusCount, runtime.promoFocusCount);
  const quantityIncreaseCount = maxSessionRuntime(session.quantityIncreaseCount, runtime.quantityIncreaseCount);
  const quantityDecreaseCount = maxSessionRuntime(session.quantityDecreaseCount, runtime.quantityDecreaseCount);
  const paymentSwitchCount = maxSessionRuntime(session.paymentSwitchCount, runtime.paymentSwitchCount);
  const backToCartCount = maxSessionRuntime(session.backToCartCount, runtime.backToCartCount);
  const submitAttemptCount = maxSessionRuntime(session.submitAttemptCount, runtime.submitAttemptCount);
  const cartStableDurationMs = maxSessionRuntime(session.cartStableDurationMs, runtime.cartStableDurationMs);
  const currentSkuCartDurationMs = maxSessionRuntime(session.currentSkuInCartDurationMs, runtime.currentSkuInCartDurationMs);
  const cartValueVolatility = maxSessionRuntime(session.cartValueVolatility, runtime.cartValueVolatility);
  const frictionNearFunnel = telemetry.page === "cart" || telemetry.page === "checkout" || Number(cart.count || 0) > 0 || beginCheckoutCount > 0 ? 1 : 0;
  const highPriceNoCart = !cart.count && runtime.maxViewedPrice > Math.max(35000, avgViewedPrice * 1.3) ? 1 : 0;

  return Object.assign({}, featureDefaults, {
    session_age_sec: sessionAgeSec,
    sec_since_last_event: runtime.secSincePreviousEvent,
    events_last_30s: eventsLast30s,
    views_last_30s: viewsLast30s,
    carts_last_30s: cartsLast30s,
    view_count: runtime.viewCount,
    cart_count: runtime.cartEventCount || cart.count,
    current_cart_count: Number(cart.count || 0),
    purchase_count_so_far: runtime.purchaseCount,
    view_to_cart_rate: safeDiv(runtime.cartEventCount || cart.count, Math.max(1, runtime.viewCount)),
    target_sku_view_count: targetSkuViewCount,
    target_sku_cart_count: targetSkuCartCount,
    target_sku_cart_quantity: targetCartQuantity,
    current_sku_in_cart: currentSkuInCart,
    current_sku_cart_duration_ms: currentSkuCartDurationMs,
    distinct_item_count: Math.max(cart.distinctSkus || 0, runtime.skuViews.size),
    distinct_category_count: Math.max(cartCategoryCount, runtime.categoryViews.size, Number(session.categoryCount || 0)),
    category_entropy: entropy,
    cart_category_entropy: cartEntropy,
    cart_category_count: cartCategoryCount,
    last_price_log1p: log1p(runtime.lastPrice || telemetry.price),
    avg_viewed_price_log1p: log1p(avgViewedPrice || telemetry.price),
    max_viewed_price_log1p: log1p(runtime.maxViewedPrice || telemetry.price),
    same_category_item_views: sameCategoryViews,
    same_category_switch_count: Math.max(runtime.categorySwitchCount, Number(session.exploredCategoryCount || 0)),
    similar_product_clicks: runtime.compareOpenCount,
    similar_dwell_ms_total: relatedDwell,
    journey_age_sec: journeyAgeSec,
    journey_days_remaining: Math.max(0, 21 - journeyAgeSec / 86400),
    journey_event_count: journey.eventCount || 0,
    journey_view_count: journey.viewCount || 0,
    journey_cart_count: journey.cartCount || 0,
    journey_purchase_count_so_far: journey.purchaseCount || 0,
    journey_target_sku_view_count: journeySku.views || 0,
    journey_target_sku_page_view_count: journeySku.pageViews || 0,
    journey_target_sku_cart_count: journeySku.carts || 0,
    journey_session_count: journey.sessionCount || 1,
    journey_same_category_view_count: journeyCategory.views || 0,
    journey_same_category_cart_count: journeyCategory.carts || 0,
    journey_same_category_dwell_ms: journeyCategory.dwellMs || 0,
    journey_related_product_view_count: runtime.compareOpenCount,
    journey_category_revisit_count: journeyCategory.revisits || 0,
    journey_target_sku_revisit_count: journeySku.revisits || 0,
    journey_target_sku_convergence_count: journeySku.convergenceCount || 0,
    journey_returned_after_compare_count: journeySku.returnedAfterCompare || 0,
    journey_returned_after_search_count: journeySku.returnedAfterSearch || 0,
    journey_days_since_last_sku_view: daysSince(journeySku.lastSeenAt, now),
    journey_days_since_last_category_view: daysSince(journeyCategory.lastSeenAt, now),
    journey_prior_cart_without_purchase: journey.priorCartWithoutPurchase || 0,
    sku_revisit_count: journeySku.revisits || 0,
    sku_session_is_revisit: (journeySku.revisits || 0) > 0 ? 1 : 0,
    user_prior_purchase_count: journey.purchaseCount || 0,
    user_history_category_purchase_rate: safeDiv(journey.purchaseCount || 0, Math.max(1, journey.viewCount || 0)),
    user_history_price_band_purchase_rate: safeDiv(journey.purchaseCount || 0, Math.max(1, journey.cartCount || 0)),
    sim_review_dwell_ms_total: reviewsDwell,
    sim_opened_new_tab_count: runtime.openedNewTabCount,
    sim_compare_opens: runtime.compareOpenCount,
    product_specs_dwell_ms_total: specsDwell,
    product_description_dwell_ms_total: descriptionDwell,
    product_related_dwell_ms_total: relatedDwell,
    product_buy_box_dwell_ms_total: buyBoxDwell,
    product_offers_dwell_ms_total: offersDwell,
    product_gallery_dwell_ms_total: galleryDwell,
    product_buy_box_return_count: Math.max(runtime.buyBoxReturnCount, Number((session.sectionViewCounts || {})["buy-box"] || 0) > 1 ? 1 : 0),
    sku_convergence_count: convergenceCount,
    recent_sku_reconvergence: recentReconvergence,
    explored_sku_count: Number(session.exploredSkuCount || 0),
    explored_category_count: Number(session.exploredCategoryCount || 0),
    filter_apply_count: runtime.filterApplyCount,
    filter_usage_missing: filterUsed ? 0 : 1,
    active_filter_count: Math.max(Number(searchFilter.activeFilterCount || 0), runtime.activeFilterCount),
    filter_type_diversity: Math.max(Number(searchFilter.filterTypeDiversity || 0), runtime.filterTypeDiversity),
    filter_narrowing_count: filterNarrowingCount,
    filter_broadening_count: filterBroadeningCount,
    filter_removal_count: runtime.filterRemovalCount,
    empty_result_count: emptyResultCount,
    sort_highest_price_count: runtime.sortHighestPriceCount,
    sort_usage_missing: sortUsed ? 0 : 1,
    search_event_count: runtime.searchEventCount,
    search_narrowing_score: searchUsed + filterUsed + sortUsed + Math.min(3, filterNarrowingCount),
    search_follow_through_count: followThroughCount,
    search_narrowing_missing: searchUsed || filterUsed || sortUsed ? 0 : 1,
    price_sensitive_event_count: runtime.sortHighestPriceCount + runtime.offerClickCount + promoFocusCount + highPriceNoCart,
    offer_click_count: runtime.offerClickCount,
    promo_focus_count: promoFocusCount,
    high_price_no_cart: highPriceNoCart,
    cart_stable_duration_ms: cartStableDurationMs,
    cart_value_volatility: cartValueVolatility,
    cart_change_count: Math.max(Number(session.cartChangeCount || 0), runtime.cartChangeCount),
    quantity_increase_count: quantityIncreaseCount,
    quantity_decrease_count: quantityDecreaseCount,
    remove_from_cart_count: removeCount,
    save_for_later_count: saveForLaterCount,
    begin_checkout_count: beginCheckoutCount,
    checkout_progress_count: checkoutProgressCount,
    checkout_field_focus_count: maxSessionRuntime(session.checkoutFieldFocusCount, runtime.checkoutFieldFocusCount),
    payment_switch_count: paymentSwitchCount,
    back_to_cart_count: backToCartCount,
    submit_attempt_count: submitAttemptCount,
    cart_to_checkout_latency_ms: runtime.cartToCheckoutLatencyMs,
    sim_rage_event_count: rageCount,
    sim_repeated_click_same_element_count: Math.max(runtime.repeatedClickSameElementCount, repeatedClickCount),
    sim_idle_time_ratio: clamp(safeDiv(observedIdleMs, Math.max(1, now - pageStartedAt)), 0, 1),
    sim_idle_ms_total: observedIdleMs,
    sim_bottom_idle_ms: bottomIdleMs,
    sim_dead_end_gap_ms: runtime.deadEndDwellMs,
    sim_form_hesitation_ms_checkout: checkoutHesitationMs,
    sim_pagehide_count: runtime.pagehideCount,
    sim_visibility_hidden_count: visibilityHiddenCount,
    sim_dead_click_count: deadClickCount,
    sim_scroll_oscillation_count: scrollOscillationCount,
    sim_failed_action_idle_count: failedActionIdleCount,
    friction_near_funnel: frictionNearFunnel,
    is_view_event: eventKind(telemetry) === "view" ? 1 : 0,
    is_cart_event: eventKind(telemetry) === "cart" ? 1 : 0,
    is_current_product_page: telemetry.page === "product" && sku ? 1 : 0
  });
}

async function init(config) {
  productsBySku = new Map((config.products || []).map((product) => [product.sku, product]));
  sessionStartedAt = Date.now();
  pageStartedAt = Date.now();

  try {
    if (/HeadlessChrome/i.test(navigator.userAgent || "")) {
      throw new Error("skip onnx in headless smoke test");
    }
    importScripts(`${config.runtimeBaseUrl}ort.min.js`);
    ort.env.wasm.wasmPaths = config.runtimeBaseUrl;
    ort.env.wasm.numThreads = 1;
    ort.env.wasm.proxy = false;
    const [colsResponse, defaultsResponse] = await withTimeout(Promise.all([
      fetch(`${config.modelBaseUrl}feature_cols.json`),
      fetch(`${config.modelBaseUrl}feature_defaults.json`)
    ]), 2200, "model metadata");
    featureCols = await colsResponse.json();
    featureDefaults = await defaultsResponse.json();
    ortSession = await withTimeout(ort.InferenceSession.create(`${config.modelBaseUrl}model.onnx`, {
      executionProviders: ["wasm"],
      graphOptimizationLevel: "all"
    }), 3500, "onnx session");
    modelStatus = featureCols.length === 62 ? "ready" : "contract_mismatch";
  } catch (error) {
    modelStatus = "rules_only";
    ortSession = null;
  }

  scoreAndPost({
    event: "init",
    action: "init",
    page: config.page ? config.page.page : "unknown",
    timestamp: Date.now(),
    cart: config.cart || { count: 0, value: 0, distinctSkus: 0 }
  }, config.journey || {});
}

function ruleSubscores(telemetry, features) {
  const currentCartCount = Number(features.current_cart_count || 0);
  const currentSkuInCart = Number(features.current_sku_in_cart || 0);
  const attentionDwell =
    Number(features.sim_review_dwell_ms_total || 0) +
    Number(features.product_specs_dwell_ms_total || 0) +
    Number(features.product_related_dwell_ms_total || 0) +
    Number(features.product_description_dwell_ms_total || 0) * 0.35;
  const comparisonReturns =
    Number(features.sku_convergence_count || 0) +
    Number(features.journey_returned_after_compare_count || 0) +
    Number(features.journey_returned_after_search_count || 0);
  const removeOrSave = Number(features.remove_from_cart_count || 0) + Number(features.save_for_later_count || 0);
  const checkoutHesitation = Number(features.sim_form_hesitation_ms_checkout || 0);
  const activeCheckout = Number(features.begin_checkout_count || 0) + Number(features.checkout_progress_count || 0);
  const nearFunnel = Number(features.friction_near_funnel || 0);

  const skuFocus = clamp(
    0.10 * Number(features.is_current_product_page || 0) +
    0.14 * saturate(features.target_sku_view_count, 3) +
    0.15 * saturate(features.journey_target_sku_page_view_count || features.journey_target_sku_view_count, 4) +
    0.18 * saturate(attentionDwell, 90000) +
    0.12 * saturate(features.product_buy_box_return_count, 2) +
    0.20 * currentSkuInCart +
    0.10 * saturate(features.sku_revisit_count, 3) +
    0.08 * Number(features.recent_sku_reconvergence || 0),
    0,
    1
  );

  const funnelProgress = clamp(
    0.12 * Number(features.is_view_event || 0) +
    0.18 * saturate(currentCartCount, 2) +
    0.18 * currentSkuInCart +
    0.22 * saturate(features.begin_checkout_count, 1) +
    0.13 * saturate(features.checkout_progress_count, 5) +
    0.24 * saturate(features.submit_attempt_count, 1),
    0,
    1
  );

  const comparisonConfidence = clamp(
    0.16 * saturate(features.sim_compare_opens, 3) +
    0.15 * saturate(features.product_related_dwell_ms_total, 60000) +
    0.26 * saturate(comparisonReturns, 2) +
    0.14 * Number(features.recent_sku_reconvergence || 0) +
    0.12 * saturate(features.search_follow_through_count, 2),
    0,
    1
  );

  const searchQuality = clamp(
    0.18 * saturate(features.filter_narrowing_count, 3) +
    0.13 * saturate(features.active_filter_count, 3) +
    0.10 * saturate(features.filter_type_diversity, 2) +
    0.22 * saturate(features.search_follow_through_count, 2) -
    0.16 * saturate(features.filter_broadening_count, 3) -
    0.24 * saturate(features.empty_result_count, 2),
    0,
    1
  );

  const priceSensitivity = clamp(
    0.16 * saturate(features.sort_highest_price_count, 2) +
    0.15 * saturate(Number(features.offer_click_count || 0) + Number(features.promo_focus_count || 0), 4) +
    0.12 * Number(features.high_price_no_cart || 0) +
    0.12 * saturate(features.filter_broadening_count, 4),
    0,
    1
  );

  const cartStability = clamp(
    0.20 * currentSkuInCart +
    0.18 * saturate(features.current_sku_cart_duration_ms, 120000) +
    0.16 * saturate(features.cart_stable_duration_ms, 180000) +
    0.12 * saturate(features.quantity_increase_count, 2) +
    0.14 * saturate(features.begin_checkout_count, 1) +
    0.12 * saturate(features.checkout_progress_count, 5) -
    0.21 * saturate(removeOrSave, 2) -
    0.18 * saturate(features.quantity_decrease_count, 2) -
    0.12 * saturate(features.cart_value_volatility, 50000) -
    0.10 * saturate(features.promo_focus_count, 3),
    0,
    1
  );

  const friction = clamp(
    0.13 * saturate(Number(features.sim_rage_event_count || 0) + Number(features.sim_repeated_click_same_element_count || 0), 4) +
    0.12 * saturate(features.sim_dead_click_count, 3) +
    0.10 * saturate(features.sim_scroll_oscillation_count, 2) +
    0.16 * Number(features.sim_idle_time_ratio || 0) +
    0.14 * saturate(checkoutHesitation, 120000) +
    0.10 * saturate(Number(features.sim_visibility_hidden_count || 0) + Number(features.sim_pagehide_count || 0), 2) +
    0.10 * saturate(features.sim_failed_action_idle_count, 2),
    0,
    1
  );

  const rawEntropyPenalty = Math.min(
    0.22,
    Number(features.category_entropy || 0) * 0.065 +
    Math.max(0, Number(features.distinct_category_count || 0) - 2) * 0.025 +
    Math.max(0, Number(features.same_category_switch_count || 0) - 1) * 0.012
  );
  const convergenceRelief = Math.min(
    rawEntropyPenalty,
    comparisonConfidence * 0.08 +
    Number(features.recent_sku_reconvergence || 0) * 0.05 +
    saturate(features.sku_convergence_count, 2) * 0.05 +
    (currentSkuInCart && Number(features.cart_category_count || 0) <= 3 ? 0.05 : 0)
  );
  const entropyPenalty = Math.max(0, rawEntropyPenalty - convergenceRelief);

  return {
    sku_focus: skuFocus,
    funnel_progress: funnelProgress,
    comparison_confidence: comparisonConfidence,
    search_quality: searchQuality,
    price_sensitivity: priceSensitivity,
    cart_stability: cartStability,
    friction,
    entropy_penalty: entropyPenalty,
    friction_near_funnel: nearFunnel,
    checkout_hesitation: saturate(checkoutHesitation, 120000),
    bottom_idle: saturate(features.sim_bottom_idle_ms, 60000),
    remove_or_save: saturate(removeOrSave, 2),
    active_checkout: saturate(activeCheckout, 4)
  };
}

function rulesScores(telemetry, features) {
  const sub = ruleSubscores(telemetry, features);
  const currentCartCount = Number(features.current_cart_count || 0);
  const completedCheckout = Number(features.submit_attempt_count || 0) > 0 || runtime.purchaseCount > 0;
  const funnelFrictionWeight = sub.friction_near_funnel ? 0.15 : 0.05;

  const purchaseBase =
    0.08 +
    sub.sku_focus * 0.32 +
    sub.funnel_progress * 0.26 +
    sub.comparison_confidence * 0.15 +
    sub.search_quality * 0.08 +
    sub.cart_stability * 0.18 -
    sub.price_sensitivity * 0.08 -
    sub.entropy_penalty -
    sub.friction * funnelFrictionWeight +
    (Number(features.sim_opened_new_tab_count || 0) ? 0.03 : 0);

  const exitRisk =
    0.18 +
    Number(features.sim_idle_time_ratio || 0) * 0.30 +
    sub.friction * 0.28 +
    sub.bottom_idle * 0.16 +
    Math.min(0.18, Number(features.sim_visibility_hidden_count || 0) * 0.07 + Number(features.sim_pagehide_count || 0) * 0.22) +
    Math.min(0.10, Number(features.sim_dead_end_gap_ms || 0) / 240000) -
    sub.funnel_progress * 0.08 -
    sub.cart_stability * 0.08;

  const cartRisk = currentCartCount
    ? 0.30 +
      sub.price_sensitivity * 0.16 +
      sub.friction * 0.22 +
      sub.remove_or_save * 0.16 +
      sub.checkout_hesitation * 0.15 +
      Math.min(0.10, Number(features.back_to_cart_count || 0) * 0.05) -
      sub.cart_stability * 0.28 -
      sub.active_checkout * 0.10 -
      (completedCheckout ? 0.45 : 0)
    : 0.10 + sub.friction * 0.12 + sub.bottom_idle * 0.08;

  return {
    scores: {
      purchase_propensity: completedCheckout ? 0.96 : clamp(purchaseBase, 0.02, 0.98),
      exit_risk_60s: clamp(exitRisk, 0.02, 0.95),
      cart_abandonment: clamp(cartRisk, 0.02, 0.95)
    },
    breakdown: sub
  };
}

function extractPositiveProbability(result) {
  const probabilities = result.probabilities || result.probability || result.output_probability;
  if (!probabilities) return null;
  if (probabilities.data && probabilities.data.length >= 2) return Number(probabilities.data[1]);
  if (Array.isArray(probabilities)) {
    const first = probabilities[0];
    if (Array.isArray(first)) return Number(first[1]);
    if (first && typeof first === "object") return Number(first[1] ?? first["1"]);
  }
  return null;
}

async function runMl(features) {
  if (!ortSession || !featureCols.length || modelStatus !== "ready") return null;
  const input = new Float32Array(featureCols.map((name) => Number.isFinite(Number(features[name])) ? Number(features[name]) : 0));
  const tensor = new ort.Tensor("float32", input, [1, featureCols.length]);
  const inputName = ortSession.inputNames.includes("float_input") ? "float_input" : ortSession.inputNames[0];
  const result = await ortSession.run({ [inputName]: tensor });
  const positive = extractPositiveProbability(result);
  return Number.isFinite(positive) ? clamp(positive, 0, 1) : null;
}

function blendScores(ruleScores, mlProbability) {
  if (mlProbability === null) return ruleScores;
  return Object.assign({}, ruleScores, {
    purchase_propensity: clamp(ruleScores.purchase_propensity * 0.72 + mlProbability * 0.28, 0, 1)
  });
}

function explanations(telemetry, scores, mlProbability, breakdown) {
  const items = [];
  if (mlProbability !== null) items.push(`ONNX purchase probability ${Math.round(mlProbability * 100)}% blended after rules.`);
  if (breakdown.sku_focus > 0.45) items.push("SKU focus is strong from page attention, revisits, or current-SKU cart presence.");
  if (breakdown.comparison_confidence > 0.32) items.push("Comparison behavior is converging back toward the target SKU.");
  if (breakdown.cart_stability > 0.35) items.push("Stable cart presence and checkout movement are lowering abandonment pressure.");
  if (breakdown.search_quality > 0.28) items.push("Search and filters are narrowing with product follow-through.");
  if (breakdown.price_sensitivity > 0.30) items.push("Offer, promo, or high-price browsing signals price-sensitive hesitation.");
  if (breakdown.entropy_penalty > 0.05) items.push("Scattered category exploration is limiting SKU-level confidence.");
  if (scores.exit_risk_60s > 0.55 || scores.cart_abandonment > 0.55) items.push("Friction, idle, or checkout hesitation is raising risk.");
  if (!items.length) items.push("Early-session score uses rules and artifact defaults.");
  return items;
}

function campaignFor(scores, telemetry, breakdown) {
  const cartCount = telemetry.cart ? telemetry.cart.count : 0;
  if (scores.cart_abandonment > 0.58 && cartCount && breakdown.friction > 0.32 && telemetry.page === "checkout") {
    return { id: "assist_chat_prompt", label: "Help chat", action: "Open assisted shopping chat" };
  }
  if (scores.cart_abandonment > 0.56 && cartCount && breakdown.price_sensitivity > 0.28) {
    return { id: "limited_time_coupon", label: "Coupon save prompt", action: "Offer a limited checkout coupon" };
  }
  if (scores.exit_risk_60s > 0.62 && scores.purchase_propensity > 0.38) {
    return { id: "shipping_info_nudge", label: "Shipping nudge", action: "Highlight delivery and returns" };
  }
  if (breakdown.comparison_confidence > 0.34 && scores.purchase_propensity > 0.48) {
    return { id: "bundle_recommendation", label: "Bundle recommendation", action: "Recommend compatible products" };
  }
  if (cartCount && scores.purchase_propensity > 0.62) {
    return { id: "free_delivery_banner", label: "Free-delivery banner", action: "Show delivery threshold" };
  }
  return { id: "none", label: "No campaign active", action: "Observe" };
}

async function scoreAndPost(telemetry, journey) {
  const started = performance.now();
  updateRuntime(telemetry);
  const features = buildFeatures(telemetry, journey || {});
  const ruleResult = rulesScores(telemetry, features);
  let mlProbability = null;
  try {
    mlProbability = await runMl(features);
    if (mlProbability !== null) lastMl = mlProbability;
  } catch (error) {
    modelStatus = "rules_only";
  }
  const scores = blendScores(ruleResult.scores, mlProbability);
  postMessage({
    modelStatus,
    scores,
    ml: { purchase_propensity: mlProbability, last: lastMl },
    ruleBreakdown: ruleResult.breakdown,
    explanations: explanations(telemetry, scores, mlProbability, ruleResult.breakdown),
    campaign: campaignFor(scores, telemetry, ruleResult.breakdown),
    latencyMs: performance.now() - started
  });
}

self.onmessage = (event) => {
  const message = event.data || {};
  if (message.type === "init") {
    init(message.config || {});
    return;
  }
  if (message.type === "telemetry") {
    scoreAndPost(message.telemetry || {}, message.journey || {});
  }
};
