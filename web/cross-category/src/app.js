(function () {
  const data = window.CrossCategoryData;
  const cart = window.CrossCategoryCart;
  const params = new URLSearchParams(window.location.search);
  const page = document.body.dataset.page;
  const categoryPageSize = 24;

  function formatMoney(value) {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: "INR",
      maximumFractionDigits: 0
    }).format(value);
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
      <div class="image-panel ${className || ""}" style="--tone:${product.color}" role="img" aria-label="${product.title}">
        <span>${label || product.brand}</span>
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
      const query = new FormData(form).get("q");
      const target = query ? `category.html?q=${encodeURIComponent(query)}` : "category.html";
      window.location.href = target;
    });
  }

  function renderCategoryStrip() {
    const strip = document.getElementById("category-strip");
    if (!strip) return;
    strip.innerHTML = data.categories
      .map((category) => `
        <a href="category.html?category=${category.id}" data-event="category_click" data-category="${category.id}" data-section="category-strip">
          <strong>${category.label}</strong>
          <span>${category.copy}</span>
        </a>
      `)
      .join("");
  }

  function productCard(product, options) {
    const compact = options && options.compact ? " compact-card" : "";
    return `
      <article class="product-card${compact}" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}">
        <a class="card-image-link" href="product.html?sku=${product.sku}" data-event="product_image_click" data-sku="${product.sku}" data-category="${product.category}">
          ${imagePanel(product, product.gallery[0])}
        </a>
        <div class="card-body">
          <a class="product-title" href="product.html?sku=${product.sku}" data-event="product_title_click" data-sku="${product.sku}">${product.title}</a>
          <button class="link-button brand-chip" type="button" data-event="brand_click" data-brand="${product.brand}" data-action="brand_interest">${product.brand}</button>
          <a class="rating-row" href="product.html?sku=${product.sku}#reviews" data-event="rating_click" data-sku="${product.sku}" data-section="reviews">
            <span>${stars(product.rating)}</span>
            <strong>${product.rating}</strong>
            <em>${product.reviewCount.toLocaleString("en-IN")} reviews</em>
          </a>
          <div class="price-row">
            <strong>${formatMoney(product.price)}</strong>
            <del>${formatMoney(product.mrp)}</del>
            <span>${discount(product)}% off</span>
          </div>
          <p class="mini-copy">${product.bullets.slice(0, 2).join(" • ")}</p>
          <div class="card-actions">
            <button type="button" data-action="add_to_cart" data-event="add_to_cart" data-sku="${product.sku}">Add to cart</button>
            <a href="product.html?sku=${product.sku}" target="_blank" rel="noopener" data-event="open_new_tab" data-sku="${product.sku}">Open tab</a>
            <button type="button" data-event="compare_click" data-action="compare" data-sku="${product.sku}">Compare</button>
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
      cart.add(button.dataset.sku, 1);
      button.textContent = "Added";
      button.classList.add("success");
      setTimeout(() => {
        button.textContent = "Add to cart";
        button.classList.remove("success");
      }, 900);
      setCartCount();
    });
  }

  function renderHome() {
    const grid = document.getElementById("featured-grid");
    if (!grid) return;
    const featured = [
      "cc-phone-001",
      "cc-laptop-001",
      "cc-headphones-001",
      "cc-shoes-001",
      "cc-backpack-001",
      "cc-chair-001",
      "cc-bottle-001",
      "cc-coffee-001"
    ].map(productBySku);
    grid.innerHTML = featured.map((product) => productCard(product)).join("");
    attachCartButtons(grid);
  }

  function renderFilters() {
    const filters = document.getElementById("filters");
    if (!filters) return;
    const brands = [...new Set(data.products.map((product) => product.brand))].sort();
    filters.innerHTML = `
      <h2>Refine results</h2>
      <fieldset data-section="filter-category">
        <legend>Department</legend>
        ${data.categories.map((category) => `
          <label><input type="checkbox" name="category" value="${category.id}" data-event="filter_apply" data-category="${category.id}"> ${category.label}</label>
        `).join("")}
      </fieldset>
      <fieldset data-section="filter-price">
        <legend>Price</legend>
        <label><input type="radio" name="price" value="all" checked data-event="filter_apply" data-action="price_all"> All prices</label>
        <label><input type="radio" name="price" value="under3000" data-event="filter_apply" data-action="price_under_3000"> Under ₹3,000</label>
        <label><input type="radio" name="price" value="3000to10000" data-event="filter_apply" data-action="price_3000_10000"> ₹3,000 to ₹10,000</label>
        <label><input type="radio" name="price" value="above10000" data-event="filter_apply" data-action="price_above_10000"> Above ₹10,000</label>
      </fieldset>
      <fieldset data-section="filter-rating">
        <legend>Customer rating</legend>
        <label><input type="radio" name="rating" value="0" checked data-event="filter_apply" data-action="rating_all"> All ratings</label>
        <label><input type="radio" name="rating" value="4" data-event="filter_apply" data-action="rating_4_plus"> 4★ and above</label>
        <label><input type="radio" name="rating" value="4.3" data-event="filter_apply" data-action="rating_43_plus"> 4.3★ and above</label>
        <label><input type="radio" name="rating" value="4.5" data-event="filter_apply" data-action="rating_45_plus"> 4.5★ and above</label>
      </fieldset>
      <fieldset data-section="filter-brand">
        <legend>Brand</legend>
        ${brands.map((brand) => `
          <label><input type="checkbox" name="brand" value="${brand}" data-event="filter_apply" data-brand="${brand}"> ${brand}</label>
        `).join("")}
      </fieldset>
    `;
  }

  function readChecked(name) {
    return [...document.querySelectorAll(`input[name="${name}"]:checked`)].map((input) => input.value);
  }

  function renderCategoryPage() {
    renderFilters();
    const categoryParam = params.get("category");
    const query = (params.get("q") || "").trim().toLowerCase();
    const selectedCategory = categoryById(categoryParam);
    const grid = document.getElementById("results-grid");
    const pagination = document.createElement("div");
    let currentPage = 1;

    pagination.id = "results-pagination";
    pagination.className = "pagination-controls";
    pagination.dataset.section = "results-pagination";
    if (grid && !document.getElementById("results-pagination")) {
      grid.insertAdjacentElement("afterend", pagination);
    }

    if (selectedCategory) {
      const checkbox = document.querySelector(`input[name="category"][value="${selectedCategory.id}"]`);
      if (checkbox) checkbox.checked = true;
    }

    const title = document.getElementById("results-title");
    const copy = document.getElementById("results-copy");
    const kicker = document.getElementById("results-kicker");
    if (query) {
      title.textContent = `Search results for "${query}"`;
      copy.textContent = "Search across every category, then filter and compare.";
      kicker.textContent = "Search results";
    } else if (selectedCategory) {
      title.textContent = selectedCategory.label;
      copy.textContent = selectedCategory.copy;
      kicker.textContent = "Department";
    }

    const update = (options) => {
      if (options && options.resetPage) currentPage = 1;
      const categories = readChecked("category");
      const brands = readChecked("brand");
      const price = readChecked("price")[0] || "all";
      const minRating = Number(readChecked("rating")[0] || 0);
      const sort = document.getElementById("sort-select").value;

      let results = data.products.filter((product) => {
        const queryMatch = !query || `${product.title} ${product.brand} ${product.category}`.toLowerCase().includes(query);
        const categoryMatch = !categories.length || categories.includes(product.category);
        const brandMatch = !brands.length || brands.includes(product.brand);
        const ratingMatch = product.rating >= minRating;
        const priceMatch =
          price === "all" ||
          (price === "under3000" && product.price < 3000) ||
          (price === "3000to10000" && product.price >= 3000 && product.price <= 10000) ||
          (price === "above10000" && product.price > 10000);
        return queryMatch && categoryMatch && brandMatch && ratingMatch && priceMatch;
      });

      results = results.sort((a, b) => {
        if (sort === "price-low") return a.price - b.price;
        if (sort === "price-high") return b.price - a.price;
        if (sort === "rating") return b.rating - a.rating;
        if (sort === "reviews") return b.reviewCount - a.reviewCount;
        return b.reviewCount + b.rating * 1000 - (a.reviewCount + a.rating * 1000);
      });

      const totalResults = results.length;
      const totalPages = Math.max(1, Math.ceil(totalResults / categoryPageSize));
      currentPage = Math.min(Math.max(1, currentPage), totalPages);
      const startIndex = totalResults ? (currentPage - 1) * categoryPageSize : 0;
      const endIndex = Math.min(startIndex + categoryPageSize, totalResults);
      const visibleResults = results.slice(startIndex, endIndex);

      document.getElementById("active-chips").innerHTML = `
        <span>${totalResults} results</span>
        ${categories.map((id) => `<span>${categoryById(id).label}</span>`).join("")}
        ${brands.map((brand) => `<span>${brand}</span>`).join("")}
      `;
      grid.dataset.resultCount = String(totalResults);
      grid.dataset.visibleCount = String(visibleResults.length);
      grid.dataset.currentPage = String(currentPage);
      grid.innerHTML = totalResults
        ? visibleResults.map((product) => productCard(product)).join("")
        : `<div class="empty-state">No products match these filters. Clear a filter or try another category.</div>`;
      pagination.innerHTML = `
        <div class="pagination-range">${totalResults ? `Showing ${startIndex + 1}-${endIndex} of ${totalResults}` : "Showing 0 of 0"}</div>
        <div class="pagination-buttons">
          <button type="button" data-event="pagination_click" data-action="previous_page" ${currentPage <= 1 ? "disabled" : ""}>Previous</button>
          <span>Page ${currentPage} of ${totalPages}</span>
          <button type="button" data-event="pagination_click" data-action="next_page" ${currentPage >= totalPages ? "disabled" : ""}>Next</button>
        </div>
      `;
    };

    pagination.addEventListener("click", (event) => {
      const button = event.target.closest("[data-action]");
      if (!button || button.disabled) return;
      if (button.dataset.action === "previous_page") currentPage -= 1;
      if (button.dataset.action === "next_page") currentPage += 1;
      update();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    document.getElementById("filters").addEventListener("change", () => update({ resetPage: true }));
    document.getElementById("sort-select").addEventListener("change", () => update({ resetPage: true }));
    update();
    attachCartButtons(grid);
  }

  function renderProductPage() {
    const product = productBySku(params.get("sku"));
    const root = document.getElementById("product-root");
    const related = product.related.map(productBySku);
    root.innerHTML = `
      <nav class="breadcrumbs" data-section="breadcrumbs">
        <a href="index.html" data-event="breadcrumb_click" data-action="home">Home</a>
        <span>/</span>
        <a href="category.html?category=${product.category}" data-event="breadcrumb_click" data-category="${product.category}">${categoryById(product.category).label}</a>
        <span>/</span>
        <strong>${product.brand}</strong>
      </nav>

      <section class="product-detail" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}">
        <div class="gallery" data-section="image-gallery">
          <div id="main-image">${imagePanel(product, product.gallery[0], "large")}</div>
          <div class="thumb-row">
            ${product.gallery.map((label, index) => `
              <button type="button" data-event="gallery_thumb_click" data-action="change_image" data-image-index="${index}" data-label="${label}" data-sku="${product.sku}">
                ${label}
              </button>
            `).join("")}
          </div>
        </div>

        <article class="buy-box" data-section="buy-box">
          <p class="badge">${product.badge}</p>
          <h1>${product.title}</h1>
          <a class="rating-row" href="#reviews" data-event="reviews_jump" data-sku="${product.sku}">
            <span>${stars(product.rating)}</span>
            <strong>${product.rating}</strong>
            <em>${product.reviewCount.toLocaleString("en-IN")} ratings</em>
          </a>
          <div class="price-row big">
            <strong>${formatMoney(product.price)}</strong>
            <del>${formatMoney(product.mrp)}</del>
            <span>${discount(product)}% off</span>
          </div>
          <p class="muted">Inclusive of all taxes. Free delivery on eligible addresses. Easy returns vary by category.</p>
          <div class="offer-grid" data-section="offers">
            <button type="button" data-event="offer_click" data-action="bank_offer">Bank offer</button>
            <button type="button" data-event="offer_click" data-action="exchange_offer">Exchange option</button>
            <button type="button" data-event="offer_click" data-action="emi_offer">No-cost EMI</button>
          </div>
          <div class="pdp-actions">
            <button class="button primary" type="button" data-action="add_to_cart" data-event="add_to_cart" data-sku="${product.sku}">Add to cart</button>
            <a class="button" href="product.html?sku=${product.sku}" target="_blank" rel="noopener" data-event="open_new_tab" data-sku="${product.sku}">Open in new tab</a>
            <a class="button muted-button" href="cart.html" data-event="cart_open" data-action="go_to_cart">Go to cart</a>
          </div>
        </article>
      </section>

      <section class="content-band detail-copy" data-section="long-description">
        <h2>Product description</h2>
        ${product.description.map((paragraph) => `<p>${paragraph}</p>`).join("")}
        <div class="spec-grid" data-section="specs">
          ${Object.entries(product.specs).map(([key, value]) => `
            <div data-event="spec_read" data-section="specs"><strong>${key}</strong><span>${value}</span></div>
          `).join("")}
        </div>
      </section>

      <section class="content-band" data-section="related-products">
        <div class="section-title">
          <div>
            <p class="eyebrow">Exploration path</p>
            <h2>Customers also viewed</h2>
          </div>
        </div>
        <div class="product-grid compact">${related.map((item) => productCard(item, { compact: true })).join("")}</div>
      </section>

      <section class="content-band" data-section="compare-similar">
        <div class="section-title">
          <div>
            <p class="eyebrow">Comparison</p>
            <h2>Compare similar products</h2>
          </div>
        </div>
        <div class="compare-table">
          ${[product, ...related.slice(0, 3)].map((item) => `
            <article data-event="compare_card_view" data-sku="${item.sku}">
              ${imagePanel(item, item.brand)}
              <h3>${item.title}</h3>
              <p>${stars(item.rating)} ${item.rating}</p>
              <strong>${formatMoney(item.price)}</strong>
              <a href="product.html?sku=${item.sku}" data-event="compare_product_click" data-sku="${item.sku}">View details</a>
            </article>
          `).join("")}
        </div>
      </section>

      <section class="content-band reviews" id="reviews" data-section="reviews">
        <div class="section-title">
          <div>
            <p class="eyebrow">Long review section</p>
            <h2>Customer reviews</h2>
          </div>
          <button type="button" data-event="review_sort_click" data-action="sort_reviews">Sort reviews</button>
        </div>
        ${data.reviews.map((review, index) => `
          <article class="review-card" data-event="review_card_view" data-review-index="${index}" data-rating="${review.rating}">
            <div>
              <strong>${review.name}</strong>
              <span>${stars(review.rating)} ${review.rating}.0</span>
            </div>
            <h3>${review.title}</h3>
            <p>${review.text}</p>
            <div class="review-actions">
              <button type="button" data-event="review_helpful" data-action="helpful" data-review-index="${index}">Helpful</button>
              <button type="button" data-event="review_expand" data-action="read_more" data-review-index="${index}">Read more</button>
              <button type="button" data-event="review_report" data-action="report" data-review-index="${index}">Report</button>
            </div>
          </article>
        `).join("")}
      </section>
    `;

    root.querySelectorAll("[data-action='change_image']").forEach((button) => {
      button.addEventListener("click", () => {
        document.getElementById("main-image").innerHTML = imagePanel(product, button.dataset.label, "large");
      });
    });
    attachCartButtons(root);
  }

  function cartLines() {
    const current = cart.read();
    return Object.entries(current)
      .map(([sku, quantity]) => ({ product: productBySku(sku), quantity }))
      .filter((line) => line.product);
  }

  function totals(lines) {
    const subtotal = lines.reduce((sum, line) => sum + line.product.price * line.quantity, 0);
    const mrp = lines.reduce((sum, line) => sum + line.product.mrp * line.quantity, 0);
    const delivery = subtotal > 0 && subtotal < 999 ? 89 : 0;
    return { subtotal, mrp, savings: mrp - subtotal, delivery, total: subtotal + delivery };
  }

  function summaryHtml(lines, checkout) {
    const total = totals(lines);
    return `
      <h2>${checkout ? "Order summary" : "Price details"}</h2>
      <div class="summary-line"><span>Items</span><strong>${cart.count()}</strong></div>
      <div class="summary-line"><span>MRP</span><strong>${formatMoney(total.mrp)}</strong></div>
      <div class="summary-line"><span>Discount</span><strong class="green">-${formatMoney(total.savings)}</strong></div>
      <div class="summary-line"><span>Delivery</span><strong>${total.delivery ? formatMoney(total.delivery) : "Free"}</strong></div>
      <div class="summary-line total"><span>Total</span><strong>${formatMoney(total.total)}</strong></div>
      ${checkout ? "" : `
        <label class="promo-box">Promo code
          <input placeholder="TRY MARKET10" data-event="promo_focus" data-action="promo_input">
        </label>
        <a class="button primary wide" href="checkout.html" data-event="begin_checkout" data-action="checkout">Proceed to checkout</a>
      `}
    `;
  }

  function renderCartPage() {
    const lines = cartLines();
    const items = document.getElementById("cart-items");
    if (!lines.length) {
      items.innerHTML = `
        <div class="empty-state">
          <h2>Your cart is empty</h2>
          <p>Browse products, compare a few SKUs, and add items before checkout.</p>
          <a class="button primary" href="category.html" data-event="continue_shopping" data-action="empty_cart_shop">Start shopping</a>
        </div>
      `;
    } else {
      items.innerHTML = lines.map(({ product, quantity }) => `
        <article class="cart-item" data-sku="${product.sku}" data-category="${product.category}" data-brand="${product.brand}">
          <a href="product.html?sku=${product.sku}" data-event="cart_product_click" data-sku="${product.sku}">
            ${imagePanel(product, product.brand)}
          </a>
          <div>
            <h2>${product.title}</h2>
            <p class="muted">${product.brand} • ${categoryById(product.category).label}</p>
            <p class="rating-row"><span>${stars(product.rating)}</span> <strong>${product.rating}</strong></p>
            <div class="cart-controls">
              <label>Qty
                <input type="number" min="1" max="9" value="${quantity}" data-event="quantity_change" data-action="set_quantity" data-sku="${product.sku}">
              </label>
              <button type="button" data-event="remove_from_cart" data-action="remove" data-sku="${product.sku}">Remove</button>
              <button type="button" data-event="save_for_later" data-action="save_later" data-sku="${product.sku}">Save for later</button>
              <a href="product.html?sku=${product.sku}" target="_blank" rel="noopener" data-event="open_new_tab" data-sku="${product.sku}">Open product tab</a>
            </div>
          </div>
          <strong>${formatMoney(product.price * quantity)}</strong>
        </article>
      `).join("");
    }
    document.getElementById("cart-summary").innerHTML = summaryHtml(lines, false);
    document.getElementById("cart-recommendations").innerHTML = data.products.slice(0, 4).map((product) => productCard(product, { compact: true })).join("");

    items.oninput = (event) => {
      const input = event.target.closest("[data-action='set_quantity']");
      if (!input) return;
      cart.set(input.dataset.sku, input.value);
      renderCartPage();
      setCartCount();
    };
    items.onclick = (event) => {
      const remove = event.target.closest("[data-action='remove']");
      const saveLater = event.target.closest("[data-action='save_later']");
      const control = remove || saveLater;
      if (!control) return;
      cart.remove(control.dataset.sku);
      renderCartPage();
      setCartCount();
    };
    attachCartButtons(document.getElementById("cart-recommendations"));
  }

  function renderCheckoutPage() {
    const lines = cartLines();
    document.getElementById("checkout-summary").innerHTML = summaryHtml(lines, true);
    document.getElementById("checkout-form").addEventListener("submit", (event) => {
      event.preventDefault();
      alert("Simulated order placed. Edge telemetry captured checkout completion.");
    });
  }

  renderCategoryStrip();
  wireSearch();
  setCartCount();
  window.addEventListener("cart:changed", setCartCount);

  if (page === "home") renderHome();
  if (page === "category") renderCategoryPage();
  if (page === "product") renderProductPage();
  if (page === "cart") renderCartPage();
  if (page === "checkout") renderCheckoutPage();
})();
