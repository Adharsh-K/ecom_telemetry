(function () {
  const journeyKey = "crossCategoryJourney";
  const sessionKey = "crossCategorySession";
  const cart = window.CrossCategoryCart;
  const data = window.CrossCategoryData || { products: [], categories: [] };
  const productsBySku = new Map(data.products.map((product) => [product.sku, product]));

  function safeJson(value, fallback) {
    try {
      return JSON.parse(value) || fallback;
    } catch (error) {
      return fallback;
    }
  }

  function newSessionId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return `cc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  }

  function objectValue(value) {
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  }

  function normalizeSection(section) {
    if (!section) return "";
    if (section === "customers-also-viewed") return "related-products";
    if (section === "image-gallery") return "gallery";
    return section;
  }

  function defaultSearchFilter() {
    return {
      lastAt: 0,
      narrowingCount: 0,
      broadeningCount: 0,
      emptyResultCount: 0,
      followThroughCount: 0,
      activeFilterCount: 0,
      filterTypeDiversity: 0,
      lastResultCount: 0
    };
  }

  function defaultSession() {
    return {
      id: newSessionId(),
      sessionSequence: 1,
      previousSessionId: "",
      startedAt: Date.now(),
      lastEventAt: 0,
      eventCount: 0,
      viewCount: 0,
      cartEventCount: 0,
      purchaseCount: 0,
      reviewDwellMs: 0,
      idleSeconds: 0,
      cartValue: 0,
      lastSku: null,
      lastCategory: null,
      lastPageViewSku: null,
      categoryCounts: {},
      sectionDwellMs: {},
      sectionViewCounts: {},
      recentEvents: [],
      focusSku: null,
      focusCategory: null,
      divergedFromFocus: false,
      exploredSkuSet: {},
      exploredCategorySet: {},
      convergenceCount: 0,
      recentReconvergenceSku: null,
      recentReconvergenceAt: 0,
      lastComparisonAt: 0,
      searchFilter: defaultSearchFilter(),
      cartSkuSince: {},
      lastCartSignature: "",
      lastCartQuantities: {},
      cartQuantitiesInitialized: false,
      cartStableStartedAt: 0,
      cartStableDurationMs: 0,
      lastCartCount: 0,
      lastCartValue: 0,
      cartValueVolatility: 0,
      cartChangeCount: 0,
      currentSkuInCartDurationMs: 0,
      quantityIncreaseCount: 0,
      quantityDecreaseCount: 0,
      removeCount: 0,
      saveForLaterCount: 0,
      promoFocusCount: 0,
      beginCheckoutCount: 0,
      checkoutProgressSections: {},
      checkoutFieldFocusCount: 0,
      checkoutHesitationMs: 0,
      paymentSwitchCount: 0,
      lastPaymentMethod: "",
      backToCartCount: 0,
      submitAttemptCount: 0,
      deadClickCount: 0,
      scrollOscillationCount: 0,
      visibilityHiddenCount: 0,
      repeatedClickCount: 0,
      rageClickCount: 0,
      bottomIdleMs: 0,
      failedActionIdleCount: 0
    };
  }

  function normalizeSession(existing) {
    const base = defaultSession();
    const source = existing || {};
    const session = Object.assign(base, source);
    if (!session.id) session.id = newSessionId();
    session.sessionSequence = Math.max(1, Number(source.sessionSequence || session.sessionSequence || 1));
    session.previousSessionId = source.previousSessionId || "";
    if (!session.startedAt) session.startedAt = Date.now();
    session.categoryCounts = Object.assign({}, objectValue(source.categoryCounts));
    session.sectionDwellMs = Object.assign({}, objectValue(source.sectionDwellMs));
    session.sectionViewCounts = Object.assign({}, objectValue(source.sectionViewCounts));
    session.recentEvents = Array.isArray(source.recentEvents) ? source.recentEvents.slice(-30) : [];
    session.exploredSkuSet = Object.assign({}, objectValue(source.exploredSkuSet));
    session.exploredCategorySet = Object.assign({}, objectValue(source.exploredCategorySet));
    session.searchFilter = Object.assign(defaultSearchFilter(), objectValue(source.searchFilter));
    session.cartSkuSince = Object.assign({}, objectValue(source.cartSkuSince));
    session.lastCartQuantities = Object.assign({}, objectValue(source.lastCartQuantities));
    session.checkoutProgressSections = Object.assign({}, objectValue(source.checkoutProgressSections));
    return session;
  }

  function readSession() {
    const existing = safeJson(sessionStorage.getItem(sessionKey), null);
    if (existing && existing.id && existing.startedAt) return normalizeSession(existing);
    const created = normalizeSession({ id: newSessionId(), startedAt: Date.now() });
    sessionStorage.setItem(sessionKey, JSON.stringify(created));
    return created;
  }

  function writeSession(nextSession) {
    sessionStorage.setItem(sessionKey, JSON.stringify(nextSession));
    if (window.CrossCategoryState) window.CrossCategoryState.session = nextSession;
  }

  function emptyJourney() {
    return {
      version: 2,
      firstSeenAt: Date.now(),
      lastSeenAt: Date.now(),
      sessionIds: [],
      eventCount: 0,
      viewCount: 0,
      cartCount: 0,
      purchaseCount: 0,
      attentionEventCount: 0,
      sku: {},
      category: {},
      lastSku: null,
      lastCategory: null,
      priorCartWithoutPurchase: 0
    };
  }

  function normalizeBucket(bucket) {
    const source = objectValue(bucket);
    const next = Object.assign({
      events: 0,
      views: 0,
      pageViews: 0,
      carts: 0,
      purchases: 0,
      dwellMs: 0,
      revisits: 0,
      eventRevisits: 0,
      lastSeenAt: 0,
      lastPageViewAt: 0,
      lastViewSessionId: "",
      sectionDwellMs: {},
      convergenceCount: 0,
      returnedAfterCompare: 0,
      returnedAfterSearch: 0,
      cartStableMs: 0,
      removeCount: 0,
      saveForLaterCount: 0,
      revisitVersion: 2
    }, source);

    if (source.revisitVersion !== 2) {
      next.eventRevisits = Number(source.revisits || 0);
      next.revisits = 0;
      next.revisitVersion = 2;
    }
    next.sectionDwellMs = Object.assign({}, objectValue(source.sectionDwellMs));
    return next;
  }

  function readJourney() {
    const existing = safeJson(localStorage.getItem(journeyKey), emptyJourney());
    const journey = Object.assign(emptyJourney(), existing || {});
    journey.sessionIds = Array.isArray(journey.sessionIds) ? journey.sessionIds : [];
    journey.sku = objectValue(journey.sku);
    journey.category = objectValue(journey.category);
    return journey;
  }

  function writeJourney(journey) {
    journey.version = 2;
    journey.lastSeenAt = Date.now();
    localStorage.setItem(journeyKey, JSON.stringify(journey));
  }

  let session = readSession();

  function productForSku(sku) {
    return productsBySku.get(sku) || null;
  }

  function currentCartSnapshot() {
    const raw = cart ? cart.read() : {};
    const items = Object.entries(raw).map(([sku, quantity]) => {
      const product = productForSku(sku);
      return {
        sku,
        quantity: Number(quantity || 0),
        category: product ? product.category : null,
        price: product ? product.price : 0
      };
    }).filter((item) => item.quantity > 0);
    return {
      count: items.reduce((total, item) => total + item.quantity, 0),
      value: items.reduce((total, item) => total + item.price * item.quantity, 0),
      distinctSkus: items.length,
      categories: [...new Set(items.map((item) => item.category).filter(Boolean))],
      items
    };
  }

  function categoryEntropy(categoryCounts) {
    const counts = Object.values(categoryCounts || {});
    const total = counts.reduce((sum, value) => sum + value, 0);
    if (!total) return 0;
    return counts.reduce((sum, value) => {
      const p = value / total;
      return sum - p * Math.log2(p);
    }, 0);
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function pageContext() {
    const params = new URLSearchParams(window.location.search);
    const sku = params.get("sku");
    const product = productForSku(sku);
    return {
      page: document.body.dataset.page || "unknown",
      sku,
      category: product ? product.category : params.get("category"),
      query: params.get("q") || "",
      path: window.location.pathname
    };
  }

  function bumpBucket(root, key) {
    if (!key) return null;
    root[key] = normalizeBucket(root[key]);
    return root[key];
  }

  function eventName(event) {
    return `${event.event || ""} ${event.action || ""}`.toLowerCase();
  }

  function eventKind(event) {
    const name = eventName(event);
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
      event.event === "page_view" ||
      event.event === "view_item" ||
      event.event === "view_list" ||
      event.event === "section_view" ||
      event.event === "view_reviews" ||
      event.event === "view_similar" ||
      event.event === "compare_open" ||
      name.includes("product") ||
      name.includes("review") ||
      name.includes("compare")
    ) return "view";
    return "event";
  }

  function isSkuPageView(event, kind) {
    return Boolean(event.sku && (
      (event.event === "page_view" && event.page === "product") ||
      event.event === "view_item" ||
      (kind === "view" && event.page === "product" && normalizeSection(event.section) === "page")
    ));
  }

  function isAttentionEvent(event) {
    return Number(event.dwellMs || event.reviewDwellMs || 0) > 0 || /section_|review_dwell|view_reviews|view_similar|compare_open/.test(event.event || "");
  }

  function cartSignature(cartSnapshot) {
    return cartSnapshot.items
      .slice()
      .sort((a, b) => a.sku.localeCompare(b.sku))
      .map((item) => `${item.sku}:${item.quantity}`)
      .join("|");
  }

  function updateCartStability(cartSnapshot, sku, timestamp) {
    const signature = cartSignature(cartSnapshot);
    const currentQuantities = {};
    cartSnapshot.items.forEach((item) => {
      currentQuantities[item.sku] = item.quantity;
    });

    if (!session.cartQuantitiesInitialized) {
      session.lastCartQuantities = currentQuantities;
      session.cartQuantitiesInitialized = true;
    } else {
      Object.entries(currentQuantities).forEach(([itemSku, quantity]) => {
        const previous = Number(session.lastCartQuantities[itemSku] || 0);
        if (previous && quantity > previous) session.quantityIncreaseCount += 1;
        if (previous && quantity < previous) session.quantityDecreaseCount += 1;
        if (!previous && quantity > 0) session.quantityIncreaseCount += 1;
      });
      Object.keys(session.lastCartQuantities).forEach((itemSku) => {
        if (!currentQuantities[itemSku]) session.quantityDecreaseCount += 1;
      });
      session.lastCartQuantities = currentQuantities;
    }

    if (!session.lastCartSignature) {
      session.lastCartSignature = signature;
      session.cartStableStartedAt = timestamp;
    } else if (signature !== session.lastCartSignature) {
      session.cartChangeCount += 1;
      session.cartValueVolatility += Math.abs(Number(cartSnapshot.value || 0) - Number(session.lastCartValue || 0));
      session.cartStableStartedAt = timestamp;
      session.lastCartSignature = signature;
    }

    const nextSince = {};
    cartSnapshot.items.forEach((item) => {
      nextSince[item.sku] = session.cartSkuSince[item.sku] || timestamp;
    });
    session.cartSkuSince = nextSince;
    session.cartStableDurationMs = cartSnapshot.count > 0 ? Math.max(0, timestamp - (session.cartStableStartedAt || timestamp)) : 0;
    session.currentSkuInCartDurationMs = sku && nextSince[sku] ? Math.max(0, timestamp - nextSince[sku]) : 0;
    session.lastCartCount = cartSnapshot.count;
    session.lastCartValue = cartSnapshot.value;
  }

  function updateSearchAndFilter(event, timestamp, kind) {
    const name = eventName(event);
    const isSearchOrFilter = name.includes("search") || name.includes("filter") || name.includes("sort");
    if (isSearchOrFilter) {
      session.searchFilter.lastAt = timestamp;
      session.searchFilter.activeFilterCount = Number(event.activeFilterCount || session.searchFilter.activeFilterCount || 0);
      session.searchFilter.filterTypeDiversity = Number(event.filterTypeDiversity || session.searchFilter.filterTypeDiversity || 0);
      session.searchFilter.lastResultCount = Number(event.resultCount || session.searchFilter.lastResultCount || 0);
      if (event.filterDirection === "narrow" || Number(event.resultNarrowing || 0) > 0) session.searchFilter.narrowingCount += 1;
      if (event.filterDirection === "broaden" || Number(event.resultBroadening || 0) > 0) session.searchFilter.broadeningCount += 1;
      if (Number(event.emptyResults || 0) > 0) session.searchFilter.emptyResultCount += 1;
    }
    if (isSkuPageView(event, kind) && session.searchFilter.lastAt && timestamp - session.searchFilter.lastAt <= 10 * 60 * 1000) {
      session.searchFilter.followThroughCount += 1;
    }
  }

  function updateFocusJourney(event, skuBucket, sku, category, timestamp, kind) {
    const name = eventName(event);
    if (name.includes("compare") || name.includes("related") || event.event === "view_similar") {
      session.lastComparisonAt = timestamp;
    }

    if (isSkuPageView(event, kind)) {
      if (!session.focusSku) {
        session.focusSku = sku;
        session.focusCategory = category || null;
      } else if (sku === session.focusSku) {
        const exploredSkuCount = Object.keys(session.exploredSkuSet || {}).length;
        if (session.divergedFromFocus && exploredSkuCount > 0 && skuBucket) {
          session.convergenceCount += 1;
          session.recentReconvergenceSku = sku;
          session.recentReconvergenceAt = timestamp;
          skuBucket.convergenceCount += 1;
          if (session.lastComparisonAt && timestamp - session.lastComparisonAt <= 10 * 60 * 1000) {
            skuBucket.returnedAfterCompare += 1;
          }
          if (session.searchFilter.lastAt && timestamp - session.searchFilter.lastAt <= 10 * 60 * 1000) {
            skuBucket.returnedAfterSearch += 1;
          }
        }
        session.divergedFromFocus = false;
        session.exploredSkuSet = {};
        session.exploredCategorySet = {};
      } else {
        session.divergedFromFocus = true;
        session.exploredSkuSet[sku] = 1;
        if (category) session.exploredCategorySet[category] = 1;
      }
    }

    if (name.includes("add_to_cart") && sku) {
      session.focusSku = sku;
      session.focusCategory = category || session.focusCategory;
      session.divergedFromFocus = false;
      session.exploredSkuSet = {};
      session.exploredCategorySet = {};
    }
  }

  function updateCheckoutAndFriction(event, timestamp) {
    const name = eventName(event);
    const section = normalizeSection(event.section);
    if (name.includes("begin_checkout") || (event.event === "page_view" && event.page === "checkout")) session.beginCheckoutCount += 1;
    if (event.page === "checkout" && section) session.checkoutProgressSections[section] = 1;
    if (event.event === "field_focus" && event.page === "checkout") session.checkoutFieldFocusCount += 1;
    if (event.event === "checkout_hesitation") session.checkoutHesitationMs += Number(event.fieldFocusMs || 0);
    if (event.event === "payment_select" && event.action && event.action !== session.lastPaymentMethod) {
      if (session.lastPaymentMethod) session.paymentSwitchCount += 1;
      session.lastPaymentMethod = event.action;
    }
    if (name.includes("back_to_cart")) session.backToCartCount += 1;
    if (name.includes("complete_checkout") || name.includes("place_order")) session.submitAttemptCount += 1;
    if (event.event === "dead_click") session.deadClickCount += 1;
    if (event.event === "scroll_oscillation") session.scrollOscillationCount += 1;
    if (event.event === "visibility_change" && event.visibilityState === "hidden") session.visibilityHiddenCount += 1;
    if (Number(event.repeatedClickCount || 0) > 0) session.repeatedClickCount += 1;
    if (Number(event.repeatedClickCount || 0) >= 2) session.rageClickCount += 1;
    if (event.event === "idle" && Number(event.afterFailedAction || 0) > 0) session.failedActionIdleCount += 1;
    if (event.event === "idle" && Number(event.scrollDepth || 0) >= 0.82 && !(event.cart && event.cart.count)) {
      session.bottomIdleMs += Math.max(0, Number(event.idleSeconds || 0) * 1000);
    }
    if (name.includes("remove_from_cart")) session.removeCount += 1;
    if (name.includes("save_for_later")) session.saveForLaterCount += 1;
    if (name.includes("promo")) session.promoFocusCount += 1;
    session.lastEventAt = timestamp;
  }

  function recordTelemetry(event) {
    const journey = readJourney();
    const timestamp = event.timestamp || Date.now();
    const kind = eventKind(event);
    const sku = event.sku || null;
    const product = productForSku(sku);
    const category = event.category || (product && product.category) || null;
    const cartSnapshot = currentCartSnapshot();
    const section = normalizeSection(event.section);
    const dwellMs = Number(event.reviewDwellMs || event.dwellMs || 0);

    session = normalizeSession(session);
    session.eventCount += 1;
    if (kind === "view") session.viewCount += 1;
    if (kind === "cart") session.cartEventCount += 1;
    if (kind === "purchase") session.purchaseCount += 1;
    session.cartValue = cartSnapshot.value;
    if (event.event === "idle") session.idleSeconds = Math.max(session.idleSeconds || 0, Number(event.idleSeconds || 0));
    if (dwellMs && section) session.sectionDwellMs[section] = (session.sectionDwellMs[section] || 0) + dwellMs;
    if (section && /section_view|view_reviews|view_similar|compare_open|checkout_section_view/.test(event.event || "")) {
      session.sectionViewCounts[section] = (session.sectionViewCounts[section] || 0) + 1;
    }
    if (section === "reviews" && dwellMs) session.reviewDwellMs += dwellMs;
    if (sku) session.lastSku = sku;
    if (category) {
      session.lastCategory = category;
      session.categoryCounts[category] = (session.categoryCounts[category] || 0) + 1;
    }

    updateCartStability(cartSnapshot, sku, timestamp);
    updateSearchAndFilter(event, timestamp, kind);
    updateCheckoutAndFriction(event, timestamp);

    session.recentEvents.push({
      timestamp,
      event: event.event || "unknown",
      action: event.action || "",
      page: event.page || "",
      sku,
      category,
      section,
      dwellMs,
      idleSeconds: Number(event.idleSeconds || 0),
      cartCount: cartSnapshot.count,
      repeatedClickCount: Number(event.repeatedClickCount || 0)
    });
    session.recentEvents = session.recentEvents.slice(-30);

    if (!journey.sessionIds.includes(session.id)) journey.sessionIds.push(session.id);
    journey.eventCount += 1;
    journey.lastSeenAt = timestamp;
    if (kind === "view") journey.viewCount += 1;
    if (kind === "cart") journey.cartCount += 1;
    if (kind === "purchase") journey.purchaseCount += 1;
    if (isAttentionEvent(event)) journey.attentionEventCount += 1;

    const skuBucket = bumpBucket(journey.sku, sku);
    if (skuBucket) {
      skuBucket.events += 1;
      if (kind === "view") skuBucket.views += 1;
      if (kind === "cart") skuBucket.carts += 1;
      if (kind === "purchase") skuBucket.purchases += 1;
      if (dwellMs) {
        skuBucket.dwellMs += dwellMs;
        if (section) skuBucket.sectionDwellMs[section] = (skuBucket.sectionDwellMs[section] || 0) + dwellMs;
      }
      if (isSkuPageView(event, kind)) {
        if (skuBucket.lastPageViewAt && (skuBucket.lastViewSessionId !== session.id || session.lastPageViewSku !== sku)) {
          skuBucket.revisits += 1;
        }
        skuBucket.pageViews += 1;
        skuBucket.lastPageViewAt = timestamp;
        skuBucket.lastViewSessionId = session.id;
        session.lastPageViewSku = sku;
      }
      skuBucket.lastSeenAt = timestamp;
      skuBucket.cartStableMs = Math.max(Number(skuBucket.cartStableMs || 0), session.currentSkuInCartDurationMs || 0);
      if (eventName(event).includes("remove_from_cart")) skuBucket.removeCount += 1;
      if (eventName(event).includes("save_for_later")) skuBucket.saveForLaterCount += 1;
      journey.lastSku = sku;
    }

    const categoryBucket = bumpBucket(journey.category, category);
    if (categoryBucket) {
      categoryBucket.events += 1;
      if (kind === "view") categoryBucket.views += 1;
      if (kind === "cart") categoryBucket.carts += 1;
      if (kind === "purchase") categoryBucket.purchases += 1;
      if (dwellMs) {
        categoryBucket.dwellMs += dwellMs;
        if (section) categoryBucket.sectionDwellMs[section] = (categoryBucket.sectionDwellMs[section] || 0) + dwellMs;
      }
      if (isSkuPageView(event, kind)) {
        if (categoryBucket.lastPageViewAt && categoryBucket.lastViewSessionId !== session.id) categoryBucket.revisits += 1;
        categoryBucket.pageViews += 1;
        categoryBucket.lastPageViewAt = timestamp;
        categoryBucket.lastViewSessionId = session.id;
      }
      categoryBucket.lastSeenAt = timestamp;
      journey.lastCategory = category;
    }

    updateFocusJourney(event, skuBucket, sku, category, timestamp, kind);

    journey.priorCartWithoutPurchase = cartSnapshot.count > 0 && journey.purchaseCount === 0 ? 1 : 0;
    writeSession(session);
    writeJourney(journey);
    return journeySummary();
  }

  function sessionSummary() {
    session = normalizeSession(readSession());
    const cartSnapshot = currentCartSnapshot();
    const context = pageContext();
    const currentSku = context.sku || session.lastSku;
    return {
      id: session.id,
      sessionSequence: session.sessionSequence,
      previousSessionId: session.previousSessionId,
      startedAt: session.startedAt,
      lastEventAt: session.lastEventAt,
      eventCount: session.eventCount,
      viewCount: session.viewCount,
      cartEventCount: session.cartEventCount,
      purchaseCount: session.purchaseCount,
      reviewDwellMs: session.reviewDwellMs,
      sectionDwellMs: session.sectionDwellMs,
      sectionViewCounts: session.sectionViewCounts,
      idleSeconds: session.idleSeconds,
      categoryCount: Object.keys(session.categoryCounts || {}).length,
      categoryEntropy: categoryEntropy(session.categoryCounts),
      cartValue: cartSnapshot.value,
      cartCount: cartSnapshot.count,
      cartDistinctSkus: cartSnapshot.distinctSkus,
      cartCategories: cartSnapshot.categories,
      cartStableDurationMs: session.cartStableDurationMs,
      cartValueVolatility: session.cartValueVolatility,
      cartChangeCount: session.cartChangeCount,
      currentSkuInCartDurationMs: currentSku && session.cartSkuSince[currentSku] ? Math.max(0, Date.now() - session.cartSkuSince[currentSku]) : 0,
      quantityIncreaseCount: session.quantityIncreaseCount,
      quantityDecreaseCount: session.quantityDecreaseCount,
      removeCount: session.removeCount,
      saveForLaterCount: session.saveForLaterCount,
      promoFocusCount: session.promoFocusCount,
      focusSku: session.focusSku,
      focusCategory: session.focusCategory,
      divergedFromFocus: session.divergedFromFocus,
      exploredSkuCount: Object.keys(session.exploredSkuSet || {}).length,
      exploredCategoryCount: Object.keys(session.exploredCategorySet || {}).length,
      convergenceCount: session.convergenceCount,
      recentReconvergenceSku: session.recentReconvergenceSku,
      recentReconvergenceAt: session.recentReconvergenceAt,
      searchFilter: session.searchFilter,
      beginCheckoutCount: session.beginCheckoutCount,
      checkoutProgressCount: Object.keys(session.checkoutProgressSections || {}).length,
      checkoutFieldFocusCount: session.checkoutFieldFocusCount,
      checkoutHesitationMs: session.checkoutHesitationMs,
      paymentSwitchCount: session.paymentSwitchCount,
      backToCartCount: session.backToCartCount,
      submitAttemptCount: session.submitAttemptCount,
      deadClickCount: session.deadClickCount,
      scrollOscillationCount: session.scrollOscillationCount,
      visibilityHiddenCount: session.visibilityHiddenCount,
      repeatedClickCount: session.repeatedClickCount,
      rageClickCount: session.rageClickCount,
      bottomIdleMs: session.bottomIdleMs,
      failedActionIdleCount: session.failedActionIdleCount,
      lastSku: session.lastSku,
      lastCategory: session.lastCategory,
      recentEvents: session.recentEvents || []
    };
  }

  function stopSession(stopEvent) {
    const previousSession = normalizeSession(readSession());
    const previousSessionId = previousSession.id;
    const previousSequence = Number(previousSession.sessionSequence || 1);
    session = previousSession;

    const context = pageContext();
    const timestamp = Date.now();
    const stopPayload = Object.assign({
      event: "session_stop",
      action: "stop_session",
      page: context.page,
      sku: context.sku,
      category: context.category,
      section: normalizeSection(context.page),
      timestamp,
      cart: currentCartSnapshot(),
      previousSessionId,
      sessionSequence: previousSequence
    }, objectValue(stopEvent));

    stopPayload.event = "session_stop";
    stopPayload.action = stopPayload.action || "stop_session";
    stopPayload.previousSessionId = previousSessionId;
    stopPayload.sessionSequence = previousSequence;
    stopPayload.timestamp = stopPayload.timestamp || timestamp;

    recordTelemetry(stopPayload);
    const previousSessionSummary = sessionSummary();
    const nextSession = normalizeSession({
      id: newSessionId(),
      sessionSequence: previousSequence + 1,
      previousSessionId,
      startedAt: Date.now()
    });

    sessionStorage.removeItem(sessionKey);
    writeSession(nextSession);
    session = nextSession;

    const journey = readJourney();
    if (!journey.sessionIds.includes(nextSession.id)) {
      journey.sessionIds.push(nextSession.id);
      writeJourney(journey);
    }

    return {
      session: sessionSummary(),
      journey: journeySummary(),
      previousSessionId,
      previousSessionSummary
    };
  }

  function journeySummary() {
    const journey = readJourney();
    return {
      firstSeenAt: journey.firstSeenAt,
      lastSeenAt: journey.lastSeenAt,
      sessionCount: journey.sessionIds.length || 1,
      eventCount: journey.eventCount,
      viewCount: journey.viewCount,
      cartCount: journey.cartCount,
      purchaseCount: journey.purchaseCount,
      attentionEventCount: journey.attentionEventCount || 0,
      lastSku: journey.lastSku,
      lastCategory: journey.lastCategory,
      priorCartWithoutPurchase: journey.priorCartWithoutPurchase,
      sku: journey.sku,
      category: journey.category,
      session: sessionSummary()
    };
  }

  function recencyBoost(lastSeenAt, timestamp) {
    const ageMs = Math.max(0, timestamp - Number(lastSeenAt || 0));
    if (!lastSeenAt || !ageMs) return lastSeenAt ? 0.10 : 0;
    if (ageMs <= 60 * 60 * 1000) return 0.10;
    if (ageMs <= 24 * 60 * 60 * 1000) return 0.06;
    if (ageMs <= 7 * 24 * 60 * 60 * 1000) return 0.03;
    return 0;
  }

  function skuJourneyPropensity(bucket, options) {
    const skuBucket = normalizeBucket(bucket);
    const views = Number(skuBucket.pageViews || skuBucket.views || 0);
    const carts = Number(skuBucket.carts || 0);
    const revisits = Number(skuBucket.revisits || 0);
    const dwell = Number(skuBucket.dwellMs || 0);
    const convergence = Number(skuBucket.convergenceCount || 0);
    const score =
      0.10 +
      Math.min(0.22, views * 0.035) +
      Math.min(0.28, carts * 0.14) +
      Math.min(0.10, revisits * 0.04) +
      Math.min(0.10, dwell / 240000) +
      Math.min(0.10, convergence * 0.05) +
      (options.cartQuantity > 0 ? 0.12 : 0) +
      (options.isCurrentSku ? 0.08 : 0) +
      recencyBoost(skuBucket.lastSeenAt, options.timestamp);
    return clamp(score, 0, 0.95);
  }

  function topSkuJourneys(limit) {
    const journey = readJourney();
    const cartSnapshot = currentCartSnapshot();
    const cartBySku = new Map(cartSnapshot.items.map((item) => [item.sku, item.quantity]));
    const context = pageContext();
    const timestamp = Date.now();

    return Object.entries(journey.sku || {})
      .map(([sku, bucket]) => {
        const skuBucket = normalizeBucket(bucket);
        const product = productForSku(sku);
        const cartQuantity = Number(cartBySku.get(sku) || 0);
        const score = skuJourneyPropensity(skuBucket, {
          cartQuantity,
          isCurrentSku: sku === context.sku,
          timestamp
        });
        return {
          sku,
          title: product ? product.title : sku,
          category: product ? product.category : null,
          score,
          views: Number(skuBucket.pageViews || skuBucket.views || 0),
          carts: Number(skuBucket.carts || 0),
          revisits: Number(skuBucket.revisits || 0),
          convergenceCount: Number(skuBucket.convergenceCount || 0),
          lastSeenAt: Number(skuBucket.lastSeenAt || 0),
          cartQuantity
        };
      })
      .sort((a, b) => b.score - a.score || b.lastSeenAt - a.lastSeenAt || a.sku.localeCompare(b.sku))
      .slice(0, limit || 5);
  }

  window.CrossCategoryState = {
    session,
    productForSku,
    currentCartSnapshot,
    pageContext,
    recordTelemetry,
    stopSession,
    sessionSummary,
    journeySummary,
    topSkuJourneys
  };
})();
