# Quick Commerce Store

Standalone static grocery storefront for quick-commerce telemetry simulation with an in-browser Edge AI scoring panel.

Serve the repo's `web/` directory and open `/quick-commerce/index.html` so the Worker can fetch the ONNX model bundle:

```bash
cd web
python3 -m http.server 4177
```

Then open `http://127.0.0.1:4177/quick-commerce/index.html`.

The cart uses `localStorage` under the `quickCommerceCart` key and persists across `index.html`, `cart.html`, and `checkout.html`.
