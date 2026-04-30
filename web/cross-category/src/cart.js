(function () {
  const key = "crossCategoryCart";

  function read() {
    try {
      return JSON.parse(localStorage.getItem(key)) || {};
    } catch (error) {
      return {};
    }
  }

  function write(cart) {
    localStorage.setItem(key, JSON.stringify(cart));
    window.dispatchEvent(new CustomEvent("cart:changed"));
  }

  function add(sku, quantity) {
    const cart = read();
    cart[sku] = (cart[sku] || 0) + (quantity || 1);
    write(cart);
  }

  function set(sku, quantity) {
    const cart = read();
    const nextQuantity = Number(quantity);
    if (nextQuantity > 0) {
      cart[sku] = nextQuantity;
    } else {
      delete cart[sku];
    }
    write(cart);
  }

  function remove(sku) {
    const cart = read();
    delete cart[sku];
    write(cart);
  }

  function count() {
    return Object.values(read()).reduce((total, quantity) => total + quantity, 0);
  }

  window.CrossCategoryCart = { read, write, add, set, remove, count };
})();
