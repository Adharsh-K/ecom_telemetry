(function () {
  const storageKey = "quickCommerceCart";

  function read() {
    try {
      return JSON.parse(localStorage.getItem(storageKey)) || {};
    } catch (error) {
      return {};
    }
  }

  function write(nextCart) {
    localStorage.setItem(storageKey, JSON.stringify(nextCart));
    window.dispatchEvent(new CustomEvent("cart:changed"));
  }

  function quantity(sku) {
    return read()[sku] || 0;
  }

  function set(sku, amount) {
    const nextQuantity = Number(amount);
    const nextCart = read();
    if (nextQuantity > 0) {
      nextCart[sku] = nextQuantity;
    } else {
      delete nextCart[sku];
    }
    write(nextCart);
  }

  function add(sku, amount) {
    set(sku, quantity(sku) + (amount || 1));
  }

  function decrement(sku) {
    set(sku, quantity(sku) - 1);
  }

  function remove(sku) {
    const nextCart = read();
    delete nextCart[sku];
    write(nextCart);
  }

  function items() {
    return Object.entries(read()).map(([sku, itemQuantity]) => ({ sku, quantity: itemQuantity }));
  }

  function count() {
    return Object.values(read()).reduce((total, itemQuantity) => total + itemQuantity, 0);
  }

  window.QuickCommerceCart = { storageKey, read, write, quantity, set, add, decrement, remove, items, count };
})();
