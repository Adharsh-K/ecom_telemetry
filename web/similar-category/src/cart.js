(function () {
  const key = "similarCategoryCosmeticsCart";

  function normalizeItem(item) {
    if (typeof item === "string") return { sku: item, shade: "", quantity: 1 };
    return {
      sku: item.sku,
      shade: item.shade || "",
      quantity: Number(item.quantity) || 1
    };
  }

  function itemKey(item) {
    const normalized = normalizeItem(item);
    return `${normalized.sku}::${normalized.shade}`;
  }

  function read() {
    try {
      const parsed = JSON.parse(localStorage.getItem(key)) || {};
      if (Array.isArray(parsed)) {
        return parsed.reduce((cart, item) => {
          const normalized = normalizeItem(item);
          cart[itemKey(normalized)] = normalized;
          return cart;
        }, {});
      }
      return parsed;
    } catch (error) {
      return {};
    }
  }

  function write(cart) {
    localStorage.setItem(key, JSON.stringify(cart));
    window.dispatchEvent(new CustomEvent("cart:changed"));
  }

  function add(item, quantity) {
    const normalized = normalizeItem(item);
    const cart = read();
    const keyForItem = itemKey(normalized);
    const existing = cart[keyForItem] || { sku: normalized.sku, shade: normalized.shade, quantity: 0 };
    existing.quantity += Number(quantity || normalized.quantity || 1);
    cart[keyForItem] = existing;
    write(cart);
  }

  function set(keyForItem, quantity) {
    const cart = read();
    const nextQuantity = Number(quantity);
    if (nextQuantity > 0 && cart[keyForItem]) {
      cart[keyForItem].quantity = nextQuantity;
    } else {
      delete cart[keyForItem];
    }
    write(cart);
  }

  function remove(keyForItem) {
    const cart = read();
    delete cart[keyForItem];
    write(cart);
  }

  function items() {
    return Object.entries(read()).map(([keyForItem, item]) => ({ key: keyForItem, ...item }));
  }

  function count() {
    return items().reduce((total, item) => total + Number(item.quantity || 0), 0);
  }

  window.SimilarCategoryCart = { read, write, add, set, remove, items, count, itemKey, storageKey: key };
})();
