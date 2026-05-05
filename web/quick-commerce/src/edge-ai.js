(function () {
  const data = window.QuickCommerceData;
  const cart = window.QuickCommerceCart;
  if (!data || !cart || !window.Worker) return;

  const paths = {
    worker: "src/scoring-worker.js?v=quick-best-2",
    runtimeBaseUrl: "../../vendor/onnxruntime-web/",
    modelBaseUrl: "../assets/models/"
  };
  let worker = null;
  let lastResult = null;
  let receivedWorkerResult = false;

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function percent(value) {
    return `${Math.round(clamp(Number(value) || 0, 0, 1) * 100)}%`;
  }

  function escapeText(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      "\"": "&quot;",
      "'": "&#039;"
    }[char]));
  }

  function productBySku(sku) {
    return data.products.find((product) => product.sku === sku) || null;
  }

  function cartSnapshot() {
    const items = cart.items().map((item) => {
      const product = productBySku(item.sku);
      return {
        sku: item.sku,
        quantity: Number(item.quantity || 0),
        category: product ? product.category : "",
        price: product ? product.price : 0
      };
    });
    return {
      count: items.reduce((sum, item) => sum + item.quantity, 0),
      value: items.reduce((sum, item) => sum + item.price * item.quantity, 0),
      items
    };
  }

  function pageName() {
    return document.body.dataset.page || "home";
  }

  function telemetryFromElement(element, browserEvent, override) {
    const target = element.closest("[data-event], [data-action], a, button, input, textarea, form");
    const sku = target?.dataset.sku || target?.closest("[data-sku]")?.dataset.sku || "";
    const product = productBySku(sku);
    const category = target?.dataset.category || target?.closest("[data-category]")?.dataset.category || (product && product.category) || "";
    return Object.assign({
      event: target?.dataset.event || `${browserEvent.type}_${(target?.tagName || "page").toLowerCase()}`,
      action: target?.dataset.action || target?.name || browserEvent.type,
      sku,
      category,
      page: pageName(),
      section: target?.dataset.section || target?.closest("[data-section]")?.dataset.section || "",
      price: product ? product.price : 0,
      timestamp: Date.now(),
      cart: cartSnapshot()
    }, override || {});
  }

  function sendTelemetry(payload) {
    if (!worker || !payload) return;
    payload.cart = cartSnapshot();
    worker.postMessage({ type: "telemetry", telemetry: payload });
  }

  function buildPanel() {
    const panel = document.createElement("aside");
    panel.className = "edge-ai-panel";
    panel.innerHTML = `
      <div class="edge-ai-header">
        <div>
          <span>Edge AI</span>
          <strong id="edge-model-status">loading</strong>
        </div>
        <small id="edge-latency">-- ms</small>
      </div>
      <div class="edge-score-grid">
        <div><span>Purchase</span><strong id="edge-purchase">--</strong></div>
        <div><span>Basket +25%</span><strong id="edge-growth">--</strong></div>
        <div><span>Exit 60s</span><strong id="edge-exit">--</strong></div>
        <div><span>Cart risk</span><strong id="edge-cart">--</strong></div>
      </div>
      <div class="edge-campaign" id="edge-campaign">Watching quick-commerce session</div>
      <ul class="edge-explanations" id="edge-explanations">
        <li>Loading best autoresearch bundle.</li>
      </ul>
    `;
    document.body.appendChild(panel);
  }

  function render(result) {
    receivedWorkerResult = true;
    lastResult = result;
    const status = document.getElementById("edge-model-status");
    if (!status || !result.scores) return;
    status.textContent = result.modelStatus || "rules";
    status.dataset.status = result.modelStatus || "rules";
    document.getElementById("edge-latency").textContent = `${Math.round(result.latencyMs || 0)} ms`;
    document.getElementById("edge-purchase").textContent = percent(result.scores.purchase_propensity);
    document.getElementById("edge-growth").textContent = percent(result.scores.purchase_25pct_more);
    document.getElementById("edge-exit").textContent = percent(result.scores.exit_risk_60s);
    document.getElementById("edge-cart").textContent = percent(result.scores.cart_abandonment);
    document.getElementById("edge-campaign").textContent = result.campaign || "Observe";
    document.getElementById("edge-explanations").innerHTML = (result.explanations || [])
      .slice(0, 4)
      .map((item) => `<li>${escapeText(item)}</li>`)
      .join("");
  }

  function startWorker() {
    worker = new Worker(paths.worker);
    worker.onmessage = (event) => render(event.data);
    worker.onerror = () => {
      render({
        modelStatus: "worker_error",
        latencyMs: 0,
        scores: lastResult?.scores || {
          purchase_propensity: 0.18,
          purchase_25pct_more: 0.16,
          exit_risk_60s: 0.30,
          cart_abandonment: 0.20
        },
        campaign: "Observe",
        explanations: ["Worker error; storefront remains usable."]
      });
    };
    worker.postMessage({
      type: "init",
      config: {
        runtimeBaseUrl: paths.runtimeBaseUrl,
        modelBaseUrl: paths.modelBaseUrl,
        products: data.products,
        cart: cartSnapshot(),
        telemetry: {
          event: "page_view",
          action: "view",
          page: pageName(),
          timestamp: Date.now(),
          cart: cartSnapshot()
        }
      }
    });
    window.setTimeout(() => {
      if (receivedWorkerResult) return;
      render({
        modelStatus: "rules_only",
        latencyMs: 0,
        scores: {
          purchase_propensity: 0.18,
          purchase_25pct_more: 0.16,
          exit_risk_60s: 0.30,
          cart_abandonment: 0.20
        },
        campaign: "Observe",
        explanations: ["Worker is still loading the best autoresearch ONNX bundle."]
      });
    }, 2500);
  }

  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-event], [data-action], a, button");
    if (target) sendTelemetry(telemetryFromElement(target, event));
  }, true);

  document.addEventListener("submit", (event) => {
    sendTelemetry(telemetryFromElement(event.target, event, { event: event.target.dataset.event || "form_submit" }));
  }, true);

  document.addEventListener("focusin", (event) => {
    if (event.target.matches("input, textarea")) sendTelemetry(telemetryFromElement(event.target, event));
  });

  window.addEventListener("cart:changed", () => {
    sendTelemetry({
      event: "cart_changed",
      action: "cart_changed",
      page: pageName(),
      timestamp: Date.now(),
      cart: cartSnapshot()
    });
  });

  buildPanel();
  startWorker();
})();
