(function () {
  const state = window.CrossCategoryState;
  const data = window.CrossCategoryData || { products: [] };
  if (!state || !window.Worker) return;

  const paths = {
    worker: "src/scoring-worker.js?v=sku-telemetry-3",
    runtimeBaseUrl: "../../vendor/onnxruntime-web/",
    modelBaseUrl: "../assets/models/purchase_propensity/"
  };
  let worker = null;
  let pageStartedAt = Date.now();
  const attentionSections = new Set([
    "image-gallery",
    "buy-box",
    "offers",
    "long-description",
    "specs",
    "related-products",
    "compare-similar",
    "cart-items",
    "cart-summary",
    "cart-recommendations",
    "checkout-form",
    "checkout-summary"
  ]);
  const reviewTrackers = new Map();
  const sectionTrackers = new Map();
  const observedReviews = new WeakSet();
  const observedReviewSections = new WeakSet();
  const observedAttentionSections = new WeakSet();
  const observedCheckoutSections = new WeakSet();
  const analytics = {
    drawerOpen: false,
    lastCategoryResultCount: null,
    lastFilterCount: 0,
    lastDeadClickAt: 0,
    checkoutSectionSeen: {},
    lastPaymentMethod: "",
    lastScrollY: window.scrollY,
    lastScrollDirection: 0,
    scrollTurns: 0,
    lastScrollTurnAt: 0,
    scrollOscillationEmittedAt: 0
  };
  let lastPointerKey = "";
  let repeatedClickCount = 0;
  let lastResult = null;
  let lastInteractionAt = Date.now();
  let lastIdleBucket = 0;
  let activeField = null;
  let reviewObserver = null;
  let reviewSectionObserver = null;
  let attentionObserver = null;
  let checkoutSectionObserver = null;

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function percent(value) {
    return `${Math.round(clamp(value || 0, 0, 1) * 100)}%`;
  }

  function formatDuration(ms) {
    const totalSeconds = Math.max(0, Math.round((ms || 0) / 1000));
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = totalSeconds % 60;
    return minutes ? `${minutes}m ${seconds}s` : `${seconds}s`;
  }

  function formatMoney(value) {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: "INR",
      maximumFractionDigits: 0
    }).format(value || 0);
  }

  function formatAge(timestamp) {
    if (!timestamp) return "-";
    const ageMs = Math.max(0, Date.now() - timestamp);
    const minutes = Math.floor(ageMs / 60000);
    const hours = Math.floor(ageMs / 3600000);
    const days = Math.floor(ageMs / 86400000);
    if (minutes < 1) return "just now";
    if (minutes < 60) return `${minutes}m ago`;
    if (hours < 24) return `${hours}h ago`;
    return `${days}d ago`;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function productForSku(sku) {
    return state.productForSku(sku);
  }

  function categoryLabel(id) {
    const category = (data.categories || []).find((item) => item.id === id);
    return category ? category.label : id || "-";
  }

  function normalizeSection(section) {
    if (!section) return "";
    if (section === "customers-also-viewed") return "related-products";
    if (section === "image-gallery") return "gallery";
    return section;
  }

  function isFormControl(element) {
    return Boolean(element && element.matches && element.matches("input, select, textarea"));
  }

  function lengthBucket(value) {
    const length = String(value || "").trim().length;
    if (!length) return 0;
    if (length <= 3) return 1;
    if (length <= 12) return 2;
    if (length <= 32) return 3;
    return 4;
  }

  function tokenCount(value) {
    const text = String(value || "").trim();
    return text ? Math.min(8, text.split(/\s+/).length) : 0;
  }

  function fieldRole(element) {
    if (!element) return "";
    const explicit = element.dataset.action || element.name || element.id || element.type || element.tagName;
    return String(explicit || "").toLowerCase().replace(/[^a-z0-9_:-]+/g, "_").slice(0, 40);
  }

  function controlPrivacyPayload(element) {
    if (!isFormControl(element)) return {};
    const tag = element.tagName.toLowerCase();
    const inputType = tag === "input" ? (element.type || "text") : tag;
    const payload = {
      controlType: inputType,
      fieldRole: fieldRole(element)
    };

    if (inputType === "checkbox" || inputType === "radio") {
      payload.checked = element.checked ? 1 : 0;
    } else if (tag === "select") {
      payload.selectedIndex = Math.max(0, element.selectedIndex || 0);
      if (element.id === "sort-select") payload.sortType = element.value || "featured";
      if (element.name === "addressType") payload.optionSelected = 1;
    } else if (element.dataset.action === "set_quantity") {
      payload.quantityBucket = clamp(Number(element.value || 0), 0, 10);
    } else {
      payload.hasValue = element.value ? 1 : 0;
      payload.valueLengthBucket = lengthBucket(element.value);
    }

    return payload;
  }

  function searchPrivacyPayload(form) {
    if (!form || form.id !== "site-search") return {};
    const input = form.querySelector("input[name='q']");
    return {
      queryLengthBucket: lengthBucket(input ? input.value : ""),
      queryTokenCount: tokenCount(input ? input.value : "")
    };
  }

  function categoryStatePayload() {
    if (state.pageContext().page !== "category") return {};
    const checked = [...document.querySelectorAll("#filters input:checked")];
    const activeFilters = checked.filter((input) => {
      if (input.name === "price") return input.value !== "all";
      if (input.name === "rating") return Number(input.value || 0) > 0;
      return true;
    });
    const filterTypes = new Set(activeFilters.map((input) => input.name || input.dataset.section || input.type));
    const resultsGrid = document.getElementById("results-grid");
    const resultCount = Number(resultsGrid && resultsGrid.dataset.resultCount || document.querySelectorAll("#results-grid [data-sku]").length);
    const previousResultCount = analytics.lastCategoryResultCount;
    const previousFilterCount = analytics.lastFilterCount;
    const resultDelta = previousResultCount === null ? 0 : resultCount - previousResultCount;
    const filterDelta = activeFilters.length - previousFilterCount;
    analytics.lastCategoryResultCount = resultCount;
    analytics.lastFilterCount = activeFilters.length;

    return {
      activeFilterCount: activeFilters.length,
      filterTypeDiversity: filterTypes.size,
      resultCount,
      previousResultCount: previousResultCount === null ? resultCount : previousResultCount,
      resultDelta,
      resultNarrowing: resultDelta < 0 ? Math.abs(resultDelta) : 0,
      resultBroadening: resultDelta > 0 ? resultDelta : 0,
      filterDirection: filterDelta < 0 || resultDelta > 0 ? "broaden" : filterDelta > 0 || resultDelta < 0 ? "narrow" : "stable",
      emptyResults: resultCount === 0 ? 1 : 0
    };
  }

  function checkoutProgressPayload(section) {
    if (state.pageContext().page !== "checkout") return {};
    const key = normalizeSection(section || "");
    if (key) analytics.checkoutSectionSeen[key] = true;
    return {
      checkoutSection: key,
      checkoutSectionProgressCount: Object.keys(analytics.checkoutSectionSeen).length
    };
  }

  function cartSignature() {
    return state.currentCartSnapshot().items
      .slice()
      .sort((a, b) => a.sku.localeCompare(b.sku))
      .map((item) => `${item.sku}:${item.quantity}`)
      .join("|");
  }

  function interactionSignature() {
    return `${window.location.pathname}${window.location.search}|${cartSignature()}`;
  }

  function renderSkuJourneyTile(item) {
    return `
      <article class="edge-sku-journey-card">
        <div>
          <span>${escapeHtml(categoryLabel(item.category))}</span>
          <strong>${escapeHtml(item.title || item.sku)}</strong>
          <small>${escapeHtml(item.sku)}</small>
        </div>
        <div class="edge-sku-score">${percent(item.score)}</div>
        <dl>
          <div><dt>Views</dt><dd>${item.views}</dd></div>
          <div><dt>Carts</dt><dd>${item.carts}</dd></div>
          <div><dt>Revisits</dt><dd>${item.revisits}</dd></div>
          <div><dt>Returns</dt><dd>${item.convergenceCount || 0}</dd></div>
          <div><dt>Last seen</dt><dd>${escapeHtml(formatAge(item.lastSeenAt))}</dd></div>
          ${item.cartQuantity ? `<div><dt>Cart qty</dt><dd>${item.cartQuantity}</dd></div>` : ""}
        </dl>
      </article>
    `;
  }

  function buildPanel() {
    const panel = document.createElement("aside");
    panel.className = "edge-ai-panel";
    panel.id = "edge-ai-panel";
    panel.setAttribute("aria-live", "polite");
    panel.innerHTML = `
      <div class="edge-ai-header">
        <div>
          <span>Edge AI</span>
          <strong id="edge-model-status">loading</strong>
        </div>
        <small id="edge-latency">-- ms</small>
      </div>
      <div class="edge-score-grid">
        <div><span>Purchase</span><strong id="score-purchase">--</strong></div>
        <div><span>Exit 60s</span><strong id="score-exit">--</strong></div>
        <div><span>Cart risk</span><strong id="score-cart">--</strong></div>
      </div>
      <div class="edge-campaign" id="edge-campaign">Watching session signals</div>
      <ul class="edge-explanations" id="edge-explanations">
        <li>Waiting for telemetry.</li>
      </ul>
      <div class="edge-session-actions">
        <button class="edge-session-button" type="button" id="edge-session-open">Session data</button>
        <button class="edge-session-button edge-session-stop" type="button" id="edge-session-stop">Stop session</button>
      </div>
    `;
    document.body.appendChild(panel);

    const drawer = document.createElement("div");
    drawer.className = "edge-session-drawer";
    drawer.id = "edge-session-drawer";
    drawer.setAttribute("aria-hidden", "true");
    drawer.innerHTML = `
      <div class="edge-session-backdrop" data-edge-session-close></div>
      <aside class="edge-session-sheet" role="dialog" aria-modal="true" aria-labelledby="edge-session-title">
        <header>
          <div>
            <span>Telemetry</span>
            <h2 id="edge-session-title">Session data</h2>
          </div>
          <button type="button" aria-label="Close session data" data-edge-session-close>&times;</button>
        </header>
        <div id="edge-session-content" class="edge-session-content"></div>
      </aside>
    `;
    document.body.appendChild(drawer);

    document.getElementById("edge-session-open").addEventListener("click", () => {
      analytics.drawerOpen = true;
      renderSessionDrawer();
    });
    document.getElementById("edge-session-stop").addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      stopActiveSession();
    });
    drawer.addEventListener("click", (event) => {
      if (!event.target.closest("[data-edge-session-close]")) return;
      analytics.drawerOpen = false;
      renderSessionDrawer();
    });
  }

  function render(result) {
    lastResult = result;
    const status = document.getElementById("edge-model-status");
    const latency = document.getElementById("edge-latency");
    const purchase = document.getElementById("score-purchase");
    const exit = document.getElementById("score-exit");
    const cart = document.getElementById("score-cart");
    const campaign = document.getElementById("edge-campaign");
    const explanations = document.getElementById("edge-explanations");
    if (!status || !result.scores) return;

    status.textContent = result.modelStatus || "rules";
    status.dataset.status = result.modelStatus || "rules";
    latency.textContent = `${Math.round(result.latencyMs || 0)} ms`;
    purchase.textContent = percent(result.scores.purchase_propensity);
    exit.textContent = percent(result.scores.exit_risk_60s);
    cart.textContent = percent(result.scores.cart_abandonment);
    campaign.textContent = result.campaign ? result.campaign.label : "No campaign active";
    explanations.innerHTML = (result.explanations || ["Rules-only fallback is active."])
      .slice(0, 4)
      .map((item) => `<li>${item}</li>`)
      .join("");
    renderSessionDrawer();
  }

  function renderSessionDrawer() {
    const drawer = document.getElementById("edge-session-drawer");
    const content = document.getElementById("edge-session-content");
    if (!drawer || !content) return;
    drawer.classList.toggle("open", analytics.drawerOpen);
    drawer.setAttribute("aria-hidden", analytics.drawerOpen ? "false" : "true");
    if (!analytics.drawerOpen) return;

    const sessionSummary = state.sessionSummary();
    const journey = state.journeySummary();
    const skuJourneys = state.topSkuJourneys(5);
    const cart = state.currentCartSnapshot();
    const scores = (lastResult && lastResult.scores) || {};
    const campaign = lastResult && lastResult.campaign ? lastResult.campaign.label : "No campaign active";
    const raw = {
      session: sessionSummary,
      journey: {
        firstSeenAt: journey.firstSeenAt,
        lastSeenAt: journey.lastSeenAt,
        eventCount: journey.eventCount,
        viewCount: journey.viewCount,
        cartCount: journey.cartCount,
        purchaseCount: journey.purchaseCount,
        sessionCount: journey.sessionCount,
        lastSku: journey.lastSku,
        lastCategory: journey.lastCategory,
        priorCartWithoutPurchase: journey.priorCartWithoutPurchase,
        sku: journey.sku,
        category: journey.category
      },
      topSkuJourneys: skuJourneys,
      cart,
      scores,
      modelStatus: lastResult ? lastResult.modelStatus : "loading",
      campaign
    };

    content.innerHTML = `
      <section class="edge-session-metrics">
        <div><span>Purchase</span><strong>${percent(scores.purchase_propensity)}</strong></div>
        <div><span>Exit 60s</span><strong>${percent(scores.exit_risk_60s)}</strong></div>
        <div><span>Cart risk</span><strong>${percent(scores.cart_abandonment)}</strong></div>
        <div><span>Model</span><strong>${escapeHtml(lastResult ? lastResult.modelStatus : "loading")}</strong></div>
        <div><span>Campaign</span><strong>${escapeHtml(campaign)}</strong></div>
        <div><span>Session</span><strong>${formatDuration(Date.now() - sessionSummary.startedAt)}</strong></div>
        <div><span>Session #</span><strong>${sessionSummary.sessionSequence || 1}</strong></div>
        <div><span>Previous</span><strong>${escapeHtml(sessionSummary.previousSessionId ? sessionSummary.previousSessionId.slice(0, 8) : "-")}</strong></div>
        <div><span>Idle</span><strong>${formatDuration((sessionSummary.idleSeconds || 0) * 1000)}</strong></div>
        <div><span>Review dwell</span><strong>${formatDuration(sessionSummary.reviewDwellMs)}</strong></div>
        <div><span>Cart stable</span><strong>${formatDuration(sessionSummary.cartStableDurationMs)}</strong></div>
        <div><span>Reconverged</span><strong>${sessionSummary.convergenceCount || 0}</strong></div>
        <div><span>Checkout</span><strong>${sessionSummary.checkoutProgressCount || 0}</strong></div>
        <div><span>Friction</span><strong>${(sessionSummary.deadClickCount || 0) + (sessionSummary.scrollOscillationCount || 0) + (sessionSummary.rageClickCount || 0)}</strong></div>
        <div><span>Events</span><strong>${sessionSummary.eventCount}</strong></div>
        <div><span>Cart</span><strong>${cart.count} / ${formatMoney(cart.value)}</strong></div>
        <div><span>Categories</span><strong>${sessionSummary.categoryCount}</strong></div>
        <div><span>Entropy</span><strong>${Number(sessionSummary.categoryEntropy || 0).toFixed(2)}</strong></div>
      </section>
      <section class="edge-session-block">
        <h3>Active SKU journey</h3>
        <div class="edge-sku-journey-list">
          ${skuJourneys.map(renderSkuJourneyTile).join("") || `<p class="edge-session-empty">Browse product pages to build persistent SKU journey signals.</p>`}
        </div>
      </section>
      <details class="edge-session-json">
        <summary>Raw JSON</summary>
        <pre>${escapeHtml(JSON.stringify(raw, null, 2))}</pre>
      </details>
    `;
  }

  function nearestTelemetryTarget(target) {
    return target.closest("[data-event], [data-action], a, button, input, select, textarea, form");
  }

  function targetPayload(target, browserEvent, override) {
    const telemetryTarget = nearestTelemetryTarget(target);
    if (!telemetryTarget) return null;

    const sku = telemetryTarget.dataset.sku || telemetryTarget.closest("[data-sku]")?.dataset.sku || state.pageContext().sku;
    const product = productForSku(sku);
    const pageContext = state.pageContext();
    const category =
      telemetryTarget.dataset.category ||
      telemetryTarget.closest("[data-category]")?.dataset.category ||
      (product && product.category) ||
      pageContext.category;
    const section = normalizeSection(telemetryTarget.dataset.section || telemetryTarget.closest("[data-section]")?.dataset.section || null);
    const action = telemetryTarget.dataset.action || telemetryTarget.name || telemetryTarget.type || browserEvent.type;
    const eventName = telemetryTarget.dataset.event || `${browserEvent.type}_${telemetryTarget.tagName.toLowerCase()}`;
    const pointerKey = `${eventName}:${action}:${sku || category || telemetryTarget.id || telemetryTarget.tagName}`;

    if (browserEvent.type === "click") {
      repeatedClickCount = pointerKey === lastPointerKey ? repeatedClickCount + 1 : 0;
      lastPointerKey = pointerKey;
    }

    const privacyPayload = controlPrivacyPayload(telemetryTarget);
    const categoryPayload = categoryStatePayload();
    const checkoutPayload = checkoutProgressPayload(section);
    const searchPayload = searchPrivacyPayload(telemetryTarget.tagName === "FORM" ? telemetryTarget : telemetryTarget.closest("form"));
    const text = isFormControl(telemetryTarget) ? "" : telemetryTarget.textContent ? telemetryTarget.textContent.trim().slice(0, 80) : "";
    if (eventName === "payment_select" && action !== analytics.lastPaymentMethod) {
      analytics.lastPaymentMethod = action;
    }

    return Object.assign({
      event: eventName,
      action,
      sku,
      category,
      brand: telemetryTarget.dataset.brand || (product && product.brand) || null,
      price: product ? product.price : 0,
      page: pageContext.page,
      section,
      timestamp: Date.now(),
      text,
      cart: state.currentCartSnapshot(),
      pageDwellMs: Date.now() - pageStartedAt,
      scrollDepth: scrollDepth(),
      repeatedClickCount
    }, privacyPayload, searchPayload, categoryPayload, checkoutPayload, override || {});
  }

  function scrollDepth() {
    const scrollable = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    return clamp(window.scrollY / scrollable, 0, 1);
  }

  function sendTelemetry(payload) {
    if (!payload) return;
    payload.cart = state.currentCartSnapshot();
    lastInteractionAt = payload.passive ? lastInteractionAt : Date.now();
    const journey = state.recordTelemetry(payload);
    payload.session = state.sessionSummary();
    if (worker) worker.postMessage({
      type: "telemetry",
      telemetry: payload,
      journey
    });
    renderSessionDrawer();
  }

  function earlySessionResult(message) {
    return {
      modelStatus: "loading",
      latencyMs: 0,
      scores: {
        purchase_propensity: 0.18,
        exit_risk_60s: 0.35,
        cart_abandonment: 0.25
      },
      explanations: [message || "Early-session score uses rules and artifact defaults."],
      campaign: { label: "No campaign active" }
    };
  }

  function workerErrorResult() {
    return {
      modelStatus: "worker_error",
      latencyMs: 0,
      scores: lastResult ? lastResult.scores : earlySessionResult().scores,
      explanations: ["Worker failed; page remains usable with static fallback."],
      campaign: { label: "No campaign active" }
    };
  }

  function initWorker() {
    if (!worker) return;
    worker.postMessage({
      type: "init",
      config: {
        runtimeBaseUrl: paths.runtimeBaseUrl,
        modelBaseUrl: paths.modelBaseUrl,
        products: data.products,
        page: state.pageContext(),
        cart: state.currentCartSnapshot(),
        journey: state.journeySummary()
      }
    });
  }

  function startWorker() {
    worker = new Worker(paths.worker);
    worker.onmessage = (event) => render(event.data);
    worker.onerror = () => render(workerErrorResult());
    initWorker();
  }

  function resetSessionTelemetryState() {
    analytics.lastCategoryResultCount = null;
    analytics.lastFilterCount = 0;
    analytics.lastDeadClickAt = 0;
    analytics.checkoutSectionSeen = {};
    analytics.lastPaymentMethod = "";
    analytics.lastScrollY = window.scrollY;
    analytics.lastScrollDirection = 0;
    analytics.scrollTurns = 0;
    analytics.lastScrollTurnAt = 0;
    analytics.scrollOscillationEmittedAt = 0;
    lastPointerKey = "";
    repeatedClickCount = 0;
    lastInteractionAt = Date.now();
    lastIdleBucket = 0;
    activeField = null;
    reviewTrackers.clear();
    sectionTrackers.clear();
    pageStartedAt = Date.now();
  }

  function stopActiveSession() {
    flushActiveReviewDwell("session_stop");
    flushActiveSectionDwell("session_stop");
    flushActiveField("session_stop");

    const previousSession = state.sessionSummary();
    const context = state.pageContext();
    const stopPayload = passivePayload({
      event: "session_stop",
      action: "stop_session",
      section: normalizeSection(context.page),
      previousSessionId: previousSession.id,
      sessionSequence: previousSession.sessionSequence,
      pageDwellMs: Date.now() - pageStartedAt
    });
    const stopResult = state.stopSession(stopPayload);

    if (worker) {
      worker.postMessage({
        type: "telemetry",
        telemetry: Object.assign({}, stopPayload, { session: previousSession }),
        journey: stopResult.journey
      });
      worker.terminate();
      worker = null;
    }

    resetSessionTelemetryState();
    lastResult = null;
    render(earlySessionResult("New browser session started. Waiting for fresh telemetry."));
    startWorker();
    emitPageView();
    renderSessionDrawer();
  }

  function emitPageView() {
    const context = state.pageContext();
    const product = productForSku(context.sku);
    sendTelemetry(Object.assign({
      event: "page_view",
      action: "view",
      sku: context.sku,
      category: context.category,
      brand: product ? product.brand : null,
      price: product ? product.price : 0,
      page: context.page,
      section: normalizeSection("page"),
      timestamp: Date.now(),
      cart: state.currentCartSnapshot(),
      pageDwellMs: 0,
      scrollDepth: 0,
      repeatedClickCount: 0
    }, categoryStatePayload(), checkoutProgressPayload("page")));
  }

  function passivePayload(override) {
    const context = state.pageContext();
    const targetSku = override && override.sku ? override.sku : context.sku;
    const product = productForSku(targetSku);
    const section = normalizeSection(override && override.section ? override.section : "page");
    return Object.assign({
      action: "passive",
      sku: targetSku || context.sku,
      category: (product && product.category) || context.category,
      brand: product ? product.brand : null,
      price: product ? product.price : 0,
      page: context.page,
      section,
      timestamp: Date.now(),
      cart: state.currentCartSnapshot(),
      pageDwellMs: Date.now() - pageStartedAt,
      scrollDepth: scrollDepth(),
      repeatedClickCount,
      passive: true
    }, checkoutProgressPayload(section), override || {});
  }

  function reviewKey(element) {
    const section = element.closest("[data-section]")?.dataset.section || "reviews";
    const index = element.dataset.reviewIndex || "section";
    return `${section}:${index}`;
  }

  function reviewTracker(element) {
    const key = reviewKey(element);
    if (!reviewTrackers.has(key)) {
      reviewTrackers.set(key, {
        key,
        element,
        visible: false,
        hovered: false,
        activeSince: 0,
        lastTickAt: 0,
        accumulatedMs: 0,
        lastEmittedMs: 0
      });
    }
    return reviewTrackers.get(key);
  }

  function startReviewDwell(tracker) {
    if (tracker.activeSince) return;
    tracker.activeSince = Date.now();
    tracker.lastTickAt = tracker.activeSince;
  }

  function stopReviewDwell(tracker, reason) {
    if (!tracker.activeSince) return 0;
    const now = Date.now();
    const elapsed = now - (tracker.lastTickAt || tracker.activeSince);
    tracker.activeSince = 0;
    tracker.lastTickAt = 0;
    tracker.accumulatedMs += elapsed;
    if (elapsed >= 350) {
      sendTelemetry(passivePayload({
        event: "review_dwell",
        action: reason || "review_dwell",
        section: "reviews",
        dwellMs: elapsed,
        reviewDwellMs: elapsed,
        reviewTotalDwellMs: tracker.accumulatedMs,
        reviewKey: tracker.key
      }));
    }
    return elapsed;
  }

  function flushActiveReviewDwell(reason) {
    reviewTrackers.forEach((tracker) => {
      if (tracker.activeSince) stopReviewDwell(tracker, reason);
    });
  }

  function updateReviewActivity(tracker) {
    if (tracker.visible || tracker.hovered) {
      startReviewDwell(tracker);
    } else {
      stopReviewDwell(tracker, "review_inactive");
    }
  }

  function sectionKey(element) {
    const section = normalizeSection(element.dataset.section || element.closest("[data-section]")?.dataset.section || "section");
    const sku = element.dataset.sku || element.closest("[data-sku]")?.dataset.sku || state.pageContext().sku || "";
    return `${section}:${sku || "none"}`;
  }

  function sectionTracker(element) {
    const key = sectionKey(element);
    if (!sectionTrackers.has(key)) {
      sectionTrackers.set(key, {
        key,
        element,
        section: normalizeSection(element.dataset.section || element.closest("[data-section]")?.dataset.section || "section"),
        visible: false,
        activeSince: 0,
        lastTickAt: 0,
        accumulatedMs: 0,
        lastEmittedMs: 0,
        lastVisibleRatio: 0
      });
    }
    return sectionTrackers.get(key);
  }

  function startSectionDwell(tracker) {
    if (tracker.activeSince) return;
    tracker.activeSince = Date.now();
    tracker.lastTickAt = tracker.activeSince;
    sendTelemetry(passivePayload({
      event: tracker.section === "compare-similar" ? "compare_open" : tracker.section === "related-products" ? "view_similar" : "section_view",
      action: "section_visible",
      section: tracker.section,
      visibleRatio: tracker.lastVisibleRatio
    }));
  }

  function stopSectionDwell(tracker, reason) {
    if (!tracker.activeSince) return 0;
    const now = Date.now();
    const elapsed = now - (tracker.lastTickAt || tracker.activeSince);
    tracker.activeSince = 0;
    tracker.lastTickAt = 0;
    tracker.accumulatedMs += elapsed;
    if (elapsed >= 500) {
      sendTelemetry(passivePayload({
        event: "section_dwell",
        action: reason || "section_inactive",
        section: tracker.section,
        dwellMs: elapsed,
        sectionTotalDwellMs: tracker.accumulatedMs,
        visibleRatio: tracker.lastVisibleRatio
      }));
    }
    return elapsed;
  }

  function flushActiveSectionDwell(reason) {
    sectionTrackers.forEach((tracker) => {
      if (tracker.activeSince) stopSectionDwell(tracker, reason);
    });
  }

  function updateSectionActivity(tracker) {
    if (tracker.visible) {
      startSectionDwell(tracker);
    } else {
      stopSectionDwell(tracker, "section_inactive");
    }
  }

  function flushActiveField(reason) {
    if (!activeField) return;
    const now = Date.now();
    const durationMs = now - activeField.startedAt;
    if (durationMs >= 350) {
      sendTelemetry(passivePayload({
        event: "checkout_hesitation",
        action: reason || "field_blur",
        page: state.pageContext().page,
        section: activeField.section,
        fieldRole: activeField.fieldRole,
        controlType: activeField.controlType,
        fieldFocusMs: durationMs,
        checkoutSection: activeField.section
      }));
    }
    activeField = null;
  }

  function captureDeadClick(target, beforeSignature) {
    if (!target.closest("button, a, [role='button']")) return;
    const eventName = target.closest("[data-event]")?.dataset.event || "";
    if (/add_to_cart|remove_from_cart|save_for_later|begin_checkout|open_new_tab/.test(eventName)) return;
    window.setTimeout(() => {
      if (document.hidden || interactionSignature() !== beforeSignature) return;
      analytics.lastDeadClickAt = Date.now();
      sendTelemetry(passivePayload({
        event: "dead_click",
        action: "no_state_change",
        section: normalizeSection(target.closest("[data-section]")?.dataset.section || state.pageContext().page),
        afterFailedAction: 1
      }));
    }, 275);
  }

  function handleScrollFriction() {
    const now = Date.now();
    const delta = window.scrollY - analytics.lastScrollY;
    if (Math.abs(delta) < 36) return;
    const direction = delta > 0 ? 1 : -1;
    if (analytics.lastScrollDirection && direction !== analytics.lastScrollDirection) {
      if (now - analytics.lastScrollTurnAt <= 4000) analytics.scrollTurns += 1;
      analytics.lastScrollTurnAt = now;
    }
    analytics.lastScrollDirection = direction;
    analytics.lastScrollY = window.scrollY;
    if (analytics.scrollTurns >= 4 && now - analytics.scrollOscillationEmittedAt > 8000) {
      analytics.scrollOscillationEmittedAt = now;
      analytics.scrollTurns = 0;
      sendTelemetry(passivePayload({
        event: "scroll_oscillation",
        action: "rapid_direction_changes",
        section: state.pageContext().page,
        scrollDepth: scrollDepth()
      }));
    }
  }

  function wirePassiveTelemetry() {
    reviewObserver = "IntersectionObserver" in window
      ? new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          const tracker = reviewTracker(entry.target);
          tracker.visible = entry.isIntersecting && entry.intersectionRatio >= 0.35;
          updateReviewActivity(tracker);
        });
      }, { threshold: [0, 0.35, 0.65] })
      : null;

    reviewSectionObserver = "IntersectionObserver" in window
      ? new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          sendTelemetry(passivePayload({
            event: "view_reviews",
            action: "reviews_visible",
            section: "reviews",
            visibleRatio: entry.intersectionRatio
          }));
        });
      }, { threshold: [0.25] })
      : null;

    attentionObserver = "IntersectionObserver" in window
      ? new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          const tracker = sectionTracker(entry.target);
          tracker.visible = entry.isIntersecting && entry.intersectionRatio >= 0.35;
          tracker.lastVisibleRatio = entry.intersectionRatio;
          updateSectionActivity(tracker);
        });
      }, { threshold: [0, 0.35, 0.6] })
      : null;

    checkoutSectionObserver = "IntersectionObserver" in window
      ? new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting || entry.intersectionRatio < 0.25) return;
          const section = normalizeSection(entry.target.dataset.section);
          sendTelemetry(passivePayload(Object.assign({
            event: "checkout_section_view",
            action: "section_progress",
            section,
            visibleRatio: entry.intersectionRatio
          }, checkoutProgressPayload(section))));
        });
      }, { threshold: [0.25, 0.65] })
      : null;

    const bindReviews = () => {
      document.querySelectorAll(".review-card").forEach((card) => {
        if (observedReviews.has(card)) return;
        observedReviews.add(card);
        card.addEventListener("pointerenter", () => {
          const tracker = reviewTracker(card);
          tracker.hovered = true;
          sendTelemetry(passivePayload({
            event: "review_hover",
            action: "pointerenter",
            section: "reviews",
            reviewKey: tracker.key
          }));
          updateReviewActivity(tracker);
        });
        card.addEventListener("pointerleave", () => {
          const tracker = reviewTracker(card);
          tracker.hovered = false;
          updateReviewActivity(tracker);
        });
        if (reviewObserver) reviewObserver.observe(card);
      });

      document.querySelectorAll("[data-section='reviews']").forEach((section) => {
        if (observedReviewSections.has(section)) return;
        observedReviewSections.add(section);
        if (reviewSectionObserver) reviewSectionObserver.observe(section);
      });
    };

    const bindAttentionSections = () => {
      document.querySelectorAll("[data-section]").forEach((section) => {
        const sectionName = normalizeSection(section.dataset.section);
        if (!attentionSections.has(section.dataset.section) && !attentionSections.has(sectionName)) return;
        if (sectionName === "reviews") return;
        if (observedAttentionSections.has(section)) return;
        observedAttentionSections.add(section);
        if (attentionObserver) attentionObserver.observe(section);
      });
    };

    const bindCheckoutSections = () => {
      if (state.pageContext().page !== "checkout") return;
      document.querySelectorAll(".form-section[data-section]").forEach((section) => {
        if (observedCheckoutSections.has(section)) return;
        observedCheckoutSections.add(section);
        if (checkoutSectionObserver) checkoutSectionObserver.observe(section);
      });
    };

    bindReviews();
    bindAttentionSections();
    bindCheckoutSections();
    new MutationObserver(() => {
      bindReviews();
      bindAttentionSections();
      bindCheckoutSections();
    }).observe(document.body, { childList: true, subtree: true });

    window.setInterval(() => {
      reviewTrackers.forEach((tracker) => {
        if (!tracker.activeSince) return;
        const elapsed = Date.now() - tracker.activeSince;
        const total = tracker.accumulatedMs + elapsed;
        if (total - tracker.lastEmittedMs < 5000) return;
        const now = Date.now();
        const delta = now - (tracker.lastTickAt || tracker.activeSince);
        tracker.accumulatedMs += delta;
        tracker.lastTickAt = now;
        tracker.lastEmittedMs = total;
        sendTelemetry(passivePayload({
          event: "review_dwell",
          action: "review_dwell_tick",
          section: "reviews",
          dwellMs: delta,
          reviewDwellMs: delta,
          reviewTotalDwellMs: total,
          reviewKey: tracker.key
        }));
      });
    }, 5000);

    window.setInterval(() => {
      sectionTrackers.forEach((tracker) => {
        if (!tracker.activeSince) return;
        const elapsed = Date.now() - tracker.activeSince;
        const total = tracker.accumulatedMs + elapsed;
        if (total - tracker.lastEmittedMs < 4000) return;
        const now = Date.now();
        const delta = now - (tracker.lastTickAt || tracker.activeSince);
        tracker.accumulatedMs += delta;
        tracker.lastTickAt = now;
        tracker.lastEmittedMs = total;
        sendTelemetry(passivePayload({
          event: "section_dwell",
          action: "section_dwell_tick",
          section: tracker.section,
          dwellMs: delta,
          sectionTotalDwellMs: total,
          visibleRatio: tracker.lastVisibleRatio
        }));
      });
    }, 4000);

    window.setInterval(() => {
      const idleSeconds = Math.floor((Date.now() - lastInteractionAt) / 1000);
      const bucket = Math.floor(idleSeconds / 10);
      if (idleSeconds < 10 || bucket <= lastIdleBucket) return;
      lastIdleBucket = bucket;
      sendTelemetry(passivePayload({
        event: "idle",
        action: "idle_tick",
        section: state.pageContext().page,
        idleSeconds,
        afterFailedAction: analytics.lastDeadClickAt && Date.now() - analytics.lastDeadClickAt < 30000 ? 1 : 0
      }));
    }, 1000);

    document.addEventListener("visibilitychange", () => {
      flushActiveReviewDwell("visibility_change");
      flushActiveSectionDwell("visibility_change");
      flushActiveField("visibility_change");
      sendTelemetry(passivePayload({
        event: "visibility_change",
        action: document.visibilityState,
        section: state.pageContext().page,
        visibilityState: document.visibilityState
      }));
    });

    window.addEventListener("scroll", handleScrollFriction, { passive: true });
  }

  function wireTelemetry() {
    document.addEventListener("click", (event) => {
      lastIdleBucket = 0;
      const beforeSignature = interactionSignature();
      sendTelemetry(targetPayload(event.target, event));
      captureDeadClick(event.target, beforeSignature);
    });
    document.addEventListener("change", (event) => {
      lastIdleBucket = 0;
      sendTelemetry(targetPayload(event.target, event));
    });
    document.addEventListener("input", (event) => {
      if (!event.target.matches("[data-action='set_quantity'], [data-event='promo_focus']")) return;
      lastIdleBucket = 0;
      sendTelemetry(targetPayload(event.target, event, { event: event.target.dataset.event || "field_input" }));
    });
    document.addEventListener("focusin", (event) => {
      lastIdleBucket = 0;
      flushActiveField("field_switch");
      if (state.pageContext().page === "checkout" && isFormControl(event.target)) {
        activeField = {
          startedAt: Date.now(),
          section: normalizeSection(event.target.closest("[data-section]")?.dataset.section || "checkout-form"),
          fieldRole: fieldRole(event.target),
          controlType: event.target.type || event.target.tagName.toLowerCase()
        };
      }
      sendTelemetry(targetPayload(event.target, event, { event: event.target.dataset.event || "field_focus" }));
    });
    document.addEventListener("focusout", (event) => {
      if (state.pageContext().page !== "checkout" || !isFormControl(event.target)) return;
      flushActiveField("field_blur");
    });
    document.addEventListener("submit", (event) => {
      lastIdleBucket = 0;
      sendTelemetry(targetPayload(event.target, event, { event: event.target.dataset.event || "form_submit" }));
    });
    window.addEventListener("cart:changed", () => {
      sendTelemetry({
        event: "cart_changed",
        action: "cart_snapshot",
        page: state.pageContext().page,
        section: normalizeSection(state.pageContext().page),
        timestamp: Date.now(),
        cart: state.currentCartSnapshot(),
        pageDwellMs: Date.now() - pageStartedAt,
        scrollDepth: scrollDepth(),
        repeatedClickCount
      });
    });
    window.addEventListener("pagehide", () => {
      flushActiveReviewDwell("pagehide");
      flushActiveSectionDwell("pagehide");
      flushActiveField("pagehide");
      sendTelemetry({
        event: "pagehide",
        action: "leave_page",
        page: state.pageContext().page,
        section: normalizeSection(state.pageContext().page),
        timestamp: Date.now(),
        cart: state.currentCartSnapshot(),
        pageDwellMs: Date.now() - pageStartedAt,
        scrollDepth: scrollDepth(),
        repeatedClickCount
      });
    });
  }

  buildPanel();
  startWorker();
  wireTelemetry();
  wirePassiveTelemetry();
  emitPageView();
})();
