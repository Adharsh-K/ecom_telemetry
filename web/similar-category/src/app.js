(function () {
  const data = window.SimilarCategoryData;
  const cart = window.SimilarCategoryCart;
  const params = new URLSearchParams(window.location.search);
  const page = document.body.dataset.page;

  function money(value) {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(value);
  }

  function escapeText(value) {
    return String(value || "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  }

  function slug(value) {
    return String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
  }

  function productBySku(sku) {
    return data.products.find((product) => product.sku === sku) || data.products[0];
  }

  function categoryById(id) {
    return data.categories.find((category) => category.id === id);
  }

  function discount(product) {
    return Math.round(((product.mrp - product.price) / product.mrp) * 100);
  }

  function stars(rating) {
    return `${"★".repeat(Math.round(rating))}${"☆".repeat(5 - Math.round(rating))}`;
  }

  function imagePanel(product, label, className) {
    return `
      <div class="image-panel ${className || ""}" style="--tone:${product.color}" role="img" aria-label="${escapeText(product.title)}">
        <span>${escapeText(label || product.brand)}</span>
      </div>
    `;
  }

  function setCartCount() {
    const countEl = document.getElementById("cart-count");
    if (countEl) countEl.textContent = String(cart.count());
  }

  function wireSearch() {
    const form = document.getElementById("site-search");
    if (!form) return;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const formData = new FormData(form);
      const query = String(formData.get("q") || "").trim();
      const department = String(formData.get("department") || "all");
      const target = new URL("index.html", window.location.href);
      if (query) target.searchParams.set("q", query);
      if (department !== "all") target.searchParams.set("family", department);
      window.location.href = `${target.pathname.split("/").pop()}${target.search}`;
    });
  }

  function renderCategoryStrip() {
    const strip = document.getElementById("category-strip");
    if (!strip) return;
    strip.innerHTML = data.categories.map((category) => `
      <a href="index.html?category=${category.id}" data-event="category_click" data-category="${category.id}" data-section="category-strip">
        <strong>${category.label}</strong>
        <span>${category.copy}</span>
      </a>
    `).join("");
  }

  function productCard(product, options) {
    const selectedShade = product.shades[0] || "No shade";
    const compact = options && options.compact ? " compact-card" : "";
    return `
      <article class="product-card${compact}" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}">
        <a class="card-image-link" href="product.html?sku=${product.sku}" data-event="product_image_click" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}">
          ${imagePanel(product, product.gallery[0])}
        </a>
        <div class="card-body">
          <div class="card-meta">
            <button class="link-button" type="button" data-event="brand_click" data-action="brand_interest" data-brand="${product.brand}">${product.brand}</button>
            <span>${categoryById(product.category).label}</span>
          </div>
          <a class="product-title" href="product.html?sku=${product.sku}" data-event="product_title_click" data-sku="${product.sku}">${product.title}</a>
          <a class="rating-row" href="product.html?sku=${product.sku}#reviews" data-event="rating_click" data-sku="${product.sku}" data-section="reviews">
            <span>${stars(product.rating)}</span><strong>${product.rating}</strong><em>${product.reviewCount.toLocaleString("en-IN")} reviews</em>
          </a>
          <div class="price-row"><strong>${money(product.price)}</strong><del>${money(product.mrp)}</del><span>${discount(product)}% off</span></div>
          <div class="shade-peek">
            ${product.shadeFamilies.slice(0, 4).map((family) => `<span data-event="shade_family_view" data-shade="${family}">${family}</span>`).join("")}
          </div>
          <p class="mini-copy">${product.finish} · ${product.benefits.slice(0, 2).join(" · ")}</p>
          <div class="card-actions">
            <button type="button" data-action="add_to_cart" data-event="add_to_cart" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}" data-shade="${escapeText(selectedShade)}">Add</button>
            <a href="product.html?sku=${product.sku}" data-event="details_click" data-sku="${product.sku}">Details</a>
          </div>
        </div>
      </article>
    `;
  }

  function attachCartButtons(root) {
    if (!root || root.dataset.cartButtonsBound === "true") return;
    root.dataset.cartButtonsBound = "true";
    root.addEventListener("click", (event) => {
      const button = event.target.closest("[data-action='add_to_cart']");
      if (!button) return;
      cart.add({ sku: button.dataset.sku, shade: button.dataset.shade || "" }, 1);
      button.textContent = "Added";
      button.classList.add("success");
      setTimeout(() => {
        button.textContent = button.dataset.shortLabel || "Add";
        button.classList.remove("success");
      }, 900);
      setCartCount();
    });
  }

  function renderFilters() {
    const filters = document.getElementById("filters");
    if (!filters) return;
    const brands = [...new Set(data.products.map((product) => product.brand))].sort();
    const skinTypes = ["oily", "dry", "combination", "sensitive", "normal"];
    const shadeFamilies = ["nude", "pink", "red", "coral", "brown", "berry", "black", "clear", "neutral"];
    filters.innerHTML = `
      <h2>Refine beauty</h2>
      <fieldset data-section="filter-category">
        <legend>Category</legend>
        ${data.categories.map((category) => `<label><input type="checkbox" name="category" value="${category.id}" data-event="filter_apply" data-category="${category.id}"> ${category.label}</label>`).join("")}
      </fieldset>
      <fieldset data-section="filter-shade">
        <legend>Shade family</legend>
        ${shadeFamilies.map((family) => `<label><input type="checkbox" name="shade" value="${family}" data-event="filter_apply" data-action="shade_family" data-shade="${family}"> ${family}</label>`).join("")}
      </fieldset>
      <fieldset data-section="filter-price">
        <legend>Price</legend>
        <label><input type="radio" name="price" value="all" checked data-event="filter_apply" data-action="price_all"> All prices</label>
        <label><input type="radio" name="price" value="under500" data-event="filter_apply" data-action="price_under_500"> Under ₹500</label>
        <label><input type="radio" name="price" value="500to1000" data-event="filter_apply" data-action="price_500_1000"> ₹500-₹1000</label>
        <label><input type="radio" name="price" value="1000to2000" data-event="filter_apply" data-action="price_1000_2000"> ₹1000-₹2000</label>
        <label><input type="radio" name="price" value="above2000" data-event="filter_apply" data-action="price_above_2000"> Above ₹2000</label>
      </fieldset>
      <fieldset data-section="filter-skin">
        <legend>Skin type</legend>
        ${skinTypes.map((type) => `<label><input type="checkbox" name="skinType" value="${type}" data-event="filter_apply" data-skin-type="${type}"> ${type}</label>`).join("")}
      </fieldset>
      <fieldset data-section="filter-brand">
        <legend>Brand</legend>
        ${brands.map((brand) => `<label><input type="checkbox" name="brand" value="${brand}" data-event="filter_apply" data-brand="${brand}"> ${brand}</label>`).join("")}
      </fieldset>
    `;
  }

  function checked(name) {
    return [...document.querySelectorAll(`input[name="${name}"]:checked`)].map((input) => input.value);
  }

  function priceMatch(product, price) {
    return price === "all" ||
      (price === "under500" && product.price < 500) ||
      (price === "500to1000" && product.price >= 500 && product.price <= 1000) ||
      (price === "1000to2000" && product.price >= 1000 && product.price <= 2000) ||
      (price === "above2000" && product.price > 2000);
  }

  function renderIndex() {
    renderFilters();
    const categoryParam = params.get("category");
    const skinParam = params.get("skinType");
    const familyParam = params.get("family");
    const query = String(params.get("q") || "").trim().toLowerCase();
    const selectedCategory = categoryById(categoryParam);
    if (selectedCategory) document.querySelector(`input[name="category"][value="${selectedCategory.id}"]`).checked = true;
    if (skinParam && document.querySelector(`input[name="skinType"][value="${skinParam}"]`)) {
      document.querySelector(`input[name="skinType"][value="${skinParam}"]`).checked = true;
    }

    const title = document.getElementById("results-title");
    const copy = document.getElementById("results-copy");
    const kicker = document.getElementById("results-kicker");
    if (query) {
      title.textContent = `Search results for "${query}"`;
      copy.textContent = "Search across beauty products, shades, brands, and benefits.";
      kicker.textContent = "Search";
    } else if (selectedCategory) {
      title.textContent = selectedCategory.label;
      copy.textContent = selectedCategory.copy;
      kicker.textContent = "Category";
    } else if (familyParam) {
      title.textContent = `${familyParam.replace("-", " ")} picks`;
      copy.textContent = "Filtered by department family from the header search.";
      kicker.textContent = "Department";
    }

    const update = () => {
      const categories = checked("category");
      const shades = checked("shade");
      const brands = checked("brand");
      const skinTypes = checked("skinType");
      const price = checked("price")[0] || "all";
      const sort = document.getElementById("sort-select").value;

      let results = data.products.filter((product) => {
        const haystack = `${product.title} ${product.brand} ${product.category} ${product.finish} ${product.benefits.join(" ")} ${product.shades.join(" ")}`.toLowerCase();
        const familyMatch = !familyParam || categoryById(product.category).family === familyParam;
        const queryMatch = !query || haystack.includes(query);
        const categoryMatch = !categories.length || categories.includes(product.category);
        const shadeMatch = !shades.length || shades.some((shade) => product.shadeFamilies.includes(shade));
        const brandMatch = !brands.length || brands.includes(product.brand);
        const skinMatch = !skinTypes.length || skinTypes.some((type) => product.skinTypes.includes(type));
        return familyMatch && queryMatch && categoryMatch && shadeMatch && brandMatch && skinMatch && priceMatch(product, price);
      });

      results = results.sort((a, b) => {
        if (sort === "price-low") return a.price - b.price;
        if (sort === "price-high") return b.price - a.price;
        if (sort === "rating") return b.rating - a.rating;
        if (sort === "reviews") return b.reviewCount - a.reviewCount;
        return b.rating * 1000 + b.reviewCount / 100 - (a.rating * 1000 + a.reviewCount / 100);
      });

      const chips = [
        `${results.length} results`,
        ...categories.map((id) => categoryById(id).label),
        ...shades,
        ...brands,
        ...skinTypes.map((type) => `${type} skin`),
        price !== "all" ? price.replace("to", "-") : ""
      ].filter(Boolean);
      document.getElementById("active-chips").innerHTML = chips.map((chip) => `<span>${escapeText(chip)}</span>`).join("");
      document.getElementById("results-grid").innerHTML = results.length
        ? results.map((product) => productCard(product)).join("")
        : `<div class="empty-state">No products match these filters. Try a different shade family or skin type.</div>`;
    };

    document.getElementById("filters").addEventListener("change", update);
    document.getElementById("sort-select").addEventListener("change", update);
    update();
    attachCartButtons(document.getElementById("results-grid"));
  }

  function renderProduct() {
    const product = productBySku(params.get("sku"));
    const root = document.getElementById("product-root");
    const selectedShade = product.shades[0] || "No shade";
    root.innerHTML = `
      <nav class="breadcrumbs" data-section="breadcrumbs">
        <a href="index.html" data-event="breadcrumb_click" data-action="home">Home</a>
        <span>/</span>
        <a href="index.html?category=${product.category}" data-event="breadcrumb_click" data-category="${product.category}">${categoryById(product.category).label}</a>
        <span>/</span>
        <strong>${product.brand}</strong>
      </nav>
      <section class="product-detail" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}">
        <div class="gallery" data-section="image-gallery">
          <div id="main-image">${imagePanel(product, product.gallery[0], "large")}</div>
          <div class="thumb-row">
            ${product.gallery.map((label, index) => `<button type="button" data-event="gallery_thumb_click" data-action="change_image" data-sku="${product.sku}" data-image-index="${index}" data-label="${escapeText(label)}">${escapeText(label)}</button>`).join("")}
          </div>
        </div>
        <div class="pdp-copy">
          <p class="eyebrow">${categoryById(product.category).label}</p>
          <h1>${product.title}</h1>
          <div class="rating-row"><span>${stars(product.rating)}</span><strong>${product.rating}</strong><em>${product.reviewCount.toLocaleString("en-IN")} reviews</em></div>
          <div class="price-row large-price"><strong>${money(product.price)}</strong><del>${money(product.mrp)}</del><span>${discount(product)}% off</span></div>
          <p>${product.description[0]}</p>
          <div class="shade-block" data-section="shade-selector">
            <div class="section-title compact-title"><div><p class="eyebrow">Selected option</p><h2 id="selected-shade">${escapeText(selectedShade)}</h2></div></div>
            <div class="shade-grid">
              ${product.shades.map((shade, index) => `<button class="${index === 0 ? "active" : ""}" type="button" data-event="shade_select" data-action="select_shade" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}" data-shade="${escapeText(shade)}"><span style="--shade:${product.color}"></span>${escapeText(shade)}</button>`).join("")}
            </div>
          </div>
          <div class="benefit-grid">
            ${product.benefits.map((benefit) => `<span data-event="benefit_view" data-action="${slug(benefit)}">${escapeText(benefit)}</span>`).join("")}
          </div>
          <div class="pdp-actions">
            <button class="button primary" type="button" data-short-label="Add to bag" data-action="add_to_cart" data-event="add_to_cart" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}" data-shade="${escapeText(selectedShade)}">Add to bag</button>
            <a class="button" href="cart.html" data-event="cart_open" data-action="buy_now" data-sku="${product.sku}">View bag</a>
          </div>
        </div>
      </section>
      <section class="detail-grid">
        <article class="detail-panel" data-section="description">
          <h2>Why it works</h2>
          ${product.description.map((paragraph) => `<p>${escapeText(paragraph)}</p>`).join("")}
        </article>
        <article class="detail-panel" data-section="specs">
          <h2>Details</h2>
          <dl>${Object.entries(product.specs).map(([key, value]) => `<dt>${escapeText(key)}</dt><dd>${escapeText(value)}</dd>`).join("")}</dl>
          <p><strong>Skin types:</strong> ${product.skinTypes.join(", ")}</p>
          <p><strong>Undertones:</strong> ${product.undertones.join(", ")}</p>
        </article>
      </section>
      <section class="content-band in-main" data-section="frequently-bought">
        <div class="section-title">
          <div><p class="eyebrow">Frequently bought together</p><h2>Complete this routine</h2></div>
          <button type="button" data-event="bundle_add" data-action="add_full_bundle" data-sku="${product.sku}">Add full bundle</button>
        </div>
        <div class="bundle-grid">${product.bundleSkus.map((sku) => productCard(productBySku(sku), { compact: true })).join("")}</div>
      </section>
      <section class="content-band in-main" id="reviews" data-section="reviews">
        <div class="section-title"><div><p class="eyebrow">Reviews</p><h2>Before and after notes</h2></div></div>
        <div class="review-grid">${product.reviews.map((review) => `<article class="review-card" data-event="review_read" data-sku="${product.sku}"><strong>${escapeText(review.name)}</strong><span>${escapeText(review.context)}</span><p>${escapeText(review.text)}</p></article>`).join("")}</div>
      </section>
      <section class="content-band in-main" data-section="related-categories">
        <div class="section-title"><div><p class="eyebrow">Related categories</p><h2>Keep browsing beauty</h2></div></div>
        <div class="related-links">
          ${["eyeliner", "nail-paint", "sunscreen", "brushes-sponges", "makeup-remover"].map((id) => `<a href="index.html?category=${id}" data-event="related_category_click" data-category="${id}">${categoryById(id).label}</a>`).join("")}
        </div>
      </section>
      <section class="content-band in-main" data-section="related-products">
        <div class="section-title"><div><p class="eyebrow">Similar picks</p><h2>Customers also compared</h2></div></div>
        <div class="product-grid compact">${product.related.map((sku) => productCard(productBySku(sku), { compact: true })).join("")}</div>
      </section>
    `;

    const addButton = root.querySelector("[data-action='add_to_cart']");
    root.querySelector(".shade-grid").addEventListener("click", (event) => {
      const button = event.target.closest("[data-action='select_shade']");
      if (!button) return;
      root.querySelectorAll(".shade-grid button").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      document.getElementById("selected-shade").textContent = button.dataset.shade;
      addButton.dataset.shade = button.dataset.shade;
    });
    root.querySelector(".thumb-row").addEventListener("click", (event) => {
      const button = event.target.closest("[data-action='change_image']");
      if (!button) return;
      document.getElementById("main-image").innerHTML = imagePanel(product, button.dataset.label, "large");
    });
    root.querySelector("[data-action='add_full_bundle']").addEventListener("click", (event) => {
      cart.add({ sku: product.sku, shade: addButton.dataset.shade || selectedShade }, 1);
      product.bundleSkus.forEach((sku) => cart.add({ sku, shade: productBySku(sku).shades[0] || "" }, 1));
      event.currentTarget.textContent = "Bundle added";
      setCartCount();
    });
    attachCartButtons(root);
  }

  function cartTotals(items) {
    return items.reduce((totals, item) => {
      const product = productBySku(item.sku);
      totals.subtotal += product.price * item.quantity;
      totals.mrp += product.mrp * item.quantity;
      return totals;
    }, { subtotal: 0, mrp: 0 });
  }

  function renderCartItems(targetId, summaryId) {
    const items = cart.items();
    const root = document.getElementById(targetId);
    const summary = document.getElementById(summaryId);
    if (!root || !summary) return items;
    if (!items.length) {
      root.innerHTML = `<div class="empty-state">Your beauty bag is empty. Add a foundation, lip color, or routine essential.</div>`;
    } else {
      root.innerHTML = items.map((item) => {
        const product = productBySku(item.sku);
        return `
          <article class="cart-item" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}" data-shade="${escapeText(item.shade)}">
            ${imagePanel(product, item.shade || product.gallery[0], "cart-thumb")}
            <div>
              <a href="product.html?sku=${product.sku}" data-event="cart_product_click" data-sku="${product.sku}">${product.title}</a>
              <p>${product.brand} · ${item.shade || "No shade selected"}</p>
              <strong>${money(product.price)}</strong>
              <div class="cart-controls">
                <label>Qty <input type="number" min="1" value="${item.quantity}" data-event="quantity_change" data-action="set_quantity" data-cart-key="${escapeText(item.key)}" data-sku="${product.sku}"></label>
                <button type="button" data-event="remove_cart_item" data-action="remove_item" data-cart-key="${escapeText(item.key)}" data-sku="${product.sku}">Remove</button>
              </div>
            </div>
          </article>
        `;
      }).join("");
    }
    const totals = cartTotals(items);
    const discountValue = totals.mrp - totals.subtotal;
    const shipping = items.length && totals.subtotal < 999 ? 79 : 0;
    summary.innerHTML = `
      <h2>Order review</h2>
      <div class="summary-line"><span>Items</span><strong>${items.length}</strong></div>
      <div class="summary-line"><span>MRP</span><strong>${money(totals.mrp)}</strong></div>
      <div class="summary-line"><span>Discount</span><strong>-${money(discountValue)}</strong></div>
      <div class="summary-line"><span>Delivery</span><strong>${shipping ? money(shipping) : "Free"}</strong></div>
      <div class="summary-line total"><span>Total</span><strong>${money(totals.subtotal + shipping)}</strong></div>
      <a class="button primary wide" href="checkout.html" data-event="checkout_click" data-action="go_checkout">Checkout</a>
      <a class="button wide" href="index.html" data-event="continue_shopping" data-action="continue_shopping">Continue shopping</a>
      <p class="muted">Cart key: ${cart.storageKey}</p>
    `;
    return items;
  }

  function suggestedProducts(items) {
    const cartSkus = new Set(items.map((item) => item.sku));
    const suggestions = new Set();
    items.forEach((item) => productBySku(item.sku).bundleSkus.forEach((sku) => {
      if (!cartSkus.has(sku)) suggestions.add(sku);
    }));
    if (!suggestions.size) ["bc-foundation-001", "bc-sponge-001", "bc-setting-spray-001", "bc-eyeliner-001", "bc-mascara-001", "bc-makeup-remover-001"].forEach((sku) => suggestions.add(sku));
    return [...suggestions].slice(0, 6).map(productBySku);
  }

  function renderCart() {
    const items = renderCartItems("cart-items", "cart-summary");
    const suggestions = document.getElementById("bundle-suggestions");
    suggestions.innerHTML = suggestedProducts(items).map((product) => productCard(product, { compact: true })).join("");
    document.getElementById("cart-items").addEventListener("input", (event) => {
      const input = event.target.closest("[data-action='set_quantity']");
      if (!input) return;
      cart.set(input.dataset.cartKey, input.value);
      renderCart();
      setCartCount();
    });
    document.getElementById("cart-items").addEventListener("click", (event) => {
      const button = event.target.closest("[data-action='remove_item']");
      if (!button) return;
      cart.remove(button.dataset.cartKey);
      renderCart();
      setCartCount();
    });
    attachCartButtons(suggestions);
  }

  function renderCheckout() {
    renderCartItems("checkout-items", "checkout-summary");
    const form = document.getElementById("checkout-form");
    if (!form) return;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      document.getElementById("checkout-status").textContent = "Order simulated. Cart remains available for repeated testing.";
    });
  }

  renderCategoryStrip();
  wireSearch();
  setCartCount();
  window.addEventListener("cart:changed", setCartCount);
  if (page === "home") renderIndex();
  if (page === "product") renderProduct();
  if (page === "cart") renderCart();
  if (page === "checkout") renderCheckout();
})();
