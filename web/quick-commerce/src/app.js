(function () {
  const data = window.QuickCommerceData;
  const cart = window.QuickCommerceCart;
  const params = new URLSearchParams(window.location.search);
  const page = document.body.dataset.page;
  const state = {
    category: params.get("category") || "all",
    query: (params.get("q") || "").trim(),
    tag: params.get("tag") || "",
    sort: "featured"
  };

  function money(value) {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: "INR",
      maximumFractionDigits: 0
    }).format(value);
  }

  function escapeText(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      "\"": "&quot;",
      "'": "&#039;"
    }[char]));
  }

  function etaMinutes(product) {
    return Number.parseInt(product.deliveryEta, 10) || 99;
  }

  function productBySku(sku) {
    return data.products.find((product) => product.sku === sku) || data.products[0];
  }

  function categoryById(id) {
    return data.categories.find((category) => category.id === id);
  }

  function discount(product) {
    if (product.mrp <= product.price) return 0;
    return Math.round(((product.mrp - product.price) / product.mrp) * 100);
  }

  function currentItems() {
    return cart.items()
      .map((item) => ({ ...item, product: productBySku(item.sku) }))
      .filter((item) => item.product);
  }

  function totals(items) {
    return items.reduce((nextTotals, item) => {
      nextTotals.subtotal += item.product.price * item.quantity;
      nextTotals.mrp += item.product.mrp * item.quantity;
      nextTotals.count += item.quantity;
      return nextTotals;
    }, { subtotal: 0, mrp: 0, count: 0 });
  }

  function fees(subtotal) {
    return {
      delivery: subtotal >= 199 || subtotal === 0 ? 0 : 25,
      handling: subtotal > 0 ? 6 : 0
    };
  }

  function imagePanel(product) {
    return `
      <div class="product-image" style="--tone:${product.color}" role="img" aria-label="${escapeText(product.title)}">
        <span>${escapeText(product.imageLabel)}</span>
      </div>
    `;
  }

  function qtyControl(product) {
    const quantity = cart.quantity(product.sku);
    if (!quantity) {
      return `<button class="add-button" type="button" data-event="quick_add" data-action="quick_add" data-sku="${product.sku}" data-category="${product.category}">Add +</button>`;
    }
    return `
      <div class="qty-stepper" data-sku="${product.sku}">
        <button type="button" aria-label="Decrease ${escapeText(product.title)}" data-event="quantity_decrement" data-action="quantity_decrement" data-sku="${product.sku}" data-category="${product.category}">-</button>
        <strong>${quantity}</strong>
        <button type="button" aria-label="Increase ${escapeText(product.title)}" data-event="quantity_increment" data-action="quantity_increment" data-sku="${product.sku}" data-category="${product.category}">+</button>
      </div>
    `;
  }

  function productCard(product, compact) {
    const saving = product.mrp - product.price;
    return `
      <article class="product-card ${compact ? "compact-card" : ""}" data-sku="${product.sku}" data-category="${product.category}" data-brand="${escapeText(product.brand)}">
        ${imagePanel(product)}
        <div class="card-body">
          <div class="card-topline">
            <span>${escapeText(product.deliveryEta)}</span>
            <em>${escapeText(product.badge)}</em>
          </div>
          <h3>${escapeText(product.title)}</h3>
          <p>${escapeText(product.brand)} · ${escapeText(product.unit)}</p>
          <div class="price-row">
            <strong>${money(product.price)}</strong>
            ${saving > 0 ? `<del>${money(product.mrp)}</del><span>${discount(product)}% off</span>` : `<span>No markup</span>`}
          </div>
          <div class="card-footer">
            <small>${escapeText(product.packSize)} · ${product.rating.toFixed(1)}★</small>
            ${qtyControl(product)}
          </div>
        </div>
      </article>
    `;
  }

  function cartLine(item, options) {
    const product = item.product || productBySku(item.sku);
    return `
      <article class="cart-item" data-sku="${product.sku}" data-category="${product.category}" data-brand="${escapeText(product.brand)}">
        ${imagePanel(product)}
        <div class="cart-item-copy">
          <h3>${escapeText(product.title)}</h3>
          <p>${escapeText(product.brand)} · ${escapeText(product.unit)} · ${escapeText(product.deliveryEta)}</p>
          <strong>${money(product.price * item.quantity)}</strong>
        </div>
        ${options && options.readonly ? `<span class="qty-pill">x${item.quantity}</span>` : qtyControl(product)}
        ${options && options.removable ? `<button class="remove-link" type="button" data-event="remove_from_cart" data-action="remove_from_cart" data-sku="${product.sku}">Remove</button>` : ""}
      </article>
    `;
  }

  function renderCategoryStrip() {
    const strip = document.getElementById("category-strip");
    if (!strip) return;
    strip.innerHTML = [
      `<a href="index.html" data-event="category_click" data-action="all_categories" data-category="all"><strong>All</strong><span>Everything fast</span></a>`,
      ...data.categories.map((category) => `
        <a href="index.html?category=${category.id}" data-event="category_click" data-action="category_click" data-category="${category.id}">
          <strong>${escapeText(category.label)}</strong>
          <span>${escapeText(category.copy)}</span>
        </a>
      `)
    ].join("");
  }

  function renderCategoryTiles() {
    const root = document.getElementById("category-tiles");
    if (!root) return;
    root.innerHTML = data.categories.map((category) => `
      <button type="button" data-event="category_click" data-action="category_click" data-category="${category.id}">
        <strong>${escapeText(category.label)}</strong>
        <span>${escapeText(category.copy)}</span>
      </button>
    `).join("");
  }

  function renderPopularRail() {
    const root = document.getElementById("popular-rail");
    if (!root) return;
    const picks = data.products
      .filter((product) => product.tags.includes("popular") || product.tags.includes("essentials"))
      .slice(0, 8);
    root.innerHTML = picks.map((product) => `
      <button type="button" data-event="popular_item_click" data-action="quick_add" data-sku="${product.sku}" data-category="${product.category}">
        <span style="--tone:${product.color}">${escapeText(product.imageLabel)}</span>
        <strong>${escapeText(product.title)}</strong>
        <em>${money(product.price)}</em>
      </button>
    `).join("");
  }

  function filteredProducts() {
    const query = state.query.toLowerCase();
    let results = data.products.filter((product) => {
      const haystack = `${product.title} ${product.category} ${product.brand} ${product.tags.join(" ")}`.toLowerCase();
      const categoryMatch = state.category === "all" || product.category === state.category;
      const queryMatch = !query || haystack.includes(query);
      const tagMatch = !state.tag || product.tags.includes(state.tag);
      return categoryMatch && queryMatch && tagMatch;
    });

    results = results.sort((a, b) => {
      if (state.sort === "eta") return etaMinutes(a) - etaMinutes(b);
      if (state.sort === "price-low") return a.price - b.price;
      if (state.sort === "savings") return (b.mrp - b.price) - (a.mrp - a.price);
      return b.rating * 100 + (b.mrp - b.price) - (a.rating * 100 + (a.mrp - a.price));
    });
    return results;
  }

  function renderActiveChips(results) {
    const root = document.getElementById("active-chips");
    if (!root) return;
    const category = categoryById(state.category);
    root.innerHTML = `
      <span>${results.length} items</span>
      ${category ? `<button type="button" data-event="filter_clear" data-action="clear_category">${escapeText(category.label)} ×</button>` : ""}
      ${state.query ? `<button type="button" data-event="filter_clear" data-action="clear_search">Search: ${escapeText(state.query)} ×</button>` : ""}
      ${state.tag ? `<button type="button" data-event="filter_clear" data-action="clear_tag">${escapeText(state.tag)} ×</button>` : ""}
    `;
  }

  function renderProducts() {
    const grid = document.getElementById("product-grid");
    if (!grid) return;
    const results = filteredProducts();
    const category = categoryById(state.category);
    const title = document.getElementById("results-title");
    const kicker = document.getElementById("results-kicker");
    if (title) title.textContent = state.query ? `Results for "${state.query}"` : category ? category.label : "Fast grocery picks";
    if (kicker) kicker.textContent = state.tag ? `${state.tag} picks` : "Popular now";
    renderActiveChips(results);
    grid.innerHTML = results.length
      ? results.map((product) => productCard(product)).join("")
      : `<div class="empty-state">No grocery items match this view. Clear a chip or try milk, chips, fruit, or cola.</div>`;
  }

  function renderSummary(targetId, options) {
    const root = document.getElementById(targetId);
    if (!root) return;
    const items = currentItems();
    const total = totals(items);
    const saving = total.mrp - total.subtotal;
    const extra = fees(total.subtotal);
    const grandTotal = total.subtotal + extra.delivery + extra.handling;
    const showCheckout = !(options && options.hideCheckout);

    root.innerHTML = `
      <h2>${options && options.title ? options.title : "Live cart"}</h2>
      ${items.length ? `
        <div class="mini-cart-list">${items.slice(0, options && options.limit ? options.limit : 4).map((item) => cartLine(item)).join("")}</div>
      ` : `<div class="empty-state compact-empty">Your cart is empty. Add groceries from the grid.</div>`}
      <div class="summary-line"><span>Subtotal</span><strong>${money(total.subtotal)}</strong></div>
      <div class="summary-line"><span>Savings</span><strong>${saving ? `-${money(saving)}` : money(0)}</strong></div>
      <div class="summary-line"><span>Delivery fee</span><strong>${extra.delivery ? money(extra.delivery) : "Free"}</strong></div>
      <div class="summary-line"><span>Handling fee</span><strong>${extra.handling ? money(extra.handling) : money(0)}</strong></div>
      <div class="summary-line total"><span>Total</span><strong>${money(grandTotal)}</strong></div>
      ${showCheckout ? `<a class="button primary wide ${items.length ? "" : "disabled"}" href="checkout.html" data-event="checkout_click" data-action="checkout_click">Checkout</a>` : ""}
      <p class="muted">Cart persists with localStorage key: ${cart.storageKey}</p>
    `;
  }

  function renderMobileCartBar() {
    const root = document.getElementById("mobile-cart-bar");
    if (!root) return;
    const items = currentItems();
    const total = totals(items);
    const extra = fees(total.subtotal);
    root.innerHTML = `
      <span><strong>${total.count}</strong> items · ${money(total.subtotal + extra.delivery + extra.handling)}</span>
      <a href="cart.html" data-event="cart_open" data-action="mobile_cart_open">View cart</a>
    `;
    root.hidden = total.count === 0;
  }

  function renderCartCount() {
    const count = document.getElementById("cart-count");
    if (count) count.textContent = String(cart.count());
  }

  function renderAllCartSurfaces() {
    renderCartCount();
    renderProducts();
    renderSummary("cart-sidebar", { title: "Live cart", limit: 3 });
    renderMobileCartBar();
    renderCartPage();
    renderCheckoutReview();
  }

  function suggestionsFromCart(fallbackSkus) {
    const inCart = new Set(cart.items().map((item) => item.sku));
    const suggestions = new Set();
    cart.items().forEach((item) => {
      productBySku(item.sku).bundleSkus.forEach((sku) => {
        if (!inCart.has(sku)) suggestions.add(sku);
      });
    });
    fallbackSkus.forEach((sku) => {
      if (!inCart.has(sku)) suggestions.add(sku);
    });
    return [...suggestions].slice(0, 8).map(productBySku);
  }

  function renderCartPage() {
    const root = document.getElementById("cart-items");
    if (!root) return;
    const items = currentItems();
    root.innerHTML = items.length
      ? items.map((item) => cartLine(item, { removable: true })).join("")
      : `<div class="empty-state">Your cart is empty. Add milk, fruit, snacks, or drinks from the store.</div>`;
    renderSummary("cart-summary", { title: "Bill summary", limit: 5 });

    const forgot = document.getElementById("forgot-rail");
    if (forgot) {
      forgot.innerHTML = suggestionsFromCart(["qc-milk-001", "qc-bread-001", "qc-banana-001", "qc-water-001", "qc-sugar-001", "qc-curd-001"])
        .map((product) => productCard(product, true))
        .join("");
    }

    const snack = document.getElementById("snack-rail");
    if (snack) {
      snack.innerHTML = data.products
        .filter((product) => ["snacks", "drinks"].includes(product.category))
        .slice(0, 8)
        .map((product) => productCard(product, true))
        .join("");
    }
  }

  function renderCheckoutReview() {
    const root = document.getElementById("checkout-items");
    if (!root) return;
    const items = currentItems();
    root.innerHTML = `
      <h2>Order review</h2>
      ${items.length ? items.map((item) => cartLine(item, { removable: true })).join("") : `<div class="empty-state">Your cart is empty.</div>`}
    `;
    renderSummary("checkout-summary", { title: "Payable now", hideCheckout: true, limit: 4 });
  }

  function handleSearch() {
    const form = document.getElementById("site-search");
    if (!form) return;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const query = (new FormData(form).get("q") || "").trim();
      if (page === "home") {
        state.query = query;
        state.category = "all";
        state.tag = "";
        renderProducts();
      } else {
        window.location.href = query ? `index.html?q=${encodeURIComponent(query)}` : "index.html";
      }
    });
  }

  function handleDelegatedClicks() {
    document.addEventListener("click", (event) => {
      const action = event.target.closest("[data-action]");
      if (!action) return;

      if (action.dataset.action === "quick_add") {
        event.preventDefault();
        cart.add(action.dataset.sku, 1);
        renderAllCartSurfaces();
      }

      if (action.dataset.action === "quantity_increment") {
        cart.add(action.dataset.sku, 1);
        renderAllCartSurfaces();
      }

      if (action.dataset.action === "quantity_decrement") {
        cart.decrement(action.dataset.sku);
        renderAllCartSurfaces();
      }

      if (action.dataset.action === "remove_from_cart") {
        cart.remove(action.dataset.sku);
        renderAllCartSurfaces();
      }

      if ((action.dataset.action === "category_click" || action.dataset.action === "all_categories") && page === "home") {
        event.preventDefault();
        state.category = action.dataset.category || "all";
        state.tag = "";
        renderProducts();
      }

      if (action.dataset.action === "tag_filter" && page === "home") {
        state.tag = action.dataset.tag || "";
        renderProducts();
      }

      if (action.dataset.action && action.dataset.action.startsWith("sort_")) {
        state.sort = action.dataset.sort || "featured";
        document.querySelectorAll("#sort-chips button").forEach((button) => button.classList.toggle("active", button === action));
        renderProducts();
      }

      if (action.dataset.action === "clear_category") {
        state.category = "all";
        renderProducts();
      }

      if (action.dataset.action === "clear_search") {
        state.query = "";
        const input = document.getElementById("search-input");
        if (input) input.value = "";
        renderProducts();
      }

      if (action.dataset.action === "clear_tag") {
        state.tag = "";
        renderProducts();
      }
    });
  }

  function handleCheckout() {
    const form = document.getElementById("checkout-form");
    if (!form) return;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      document.getElementById("checkout-status").textContent = "Order simulated. Cart remains available for repeated quick-commerce testing.";
    });
  }

  renderCategoryStrip();
  renderCategoryTiles();
  renderPopularRail();
  handleSearch();
  handleDelegatedClicks();
  handleCheckout();
  renderAllCartSurfaces();
  window.addEventListener("cart:changed", renderAllCartSurfaces);
})();
