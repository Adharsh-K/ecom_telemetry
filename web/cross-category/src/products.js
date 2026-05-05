(function () {
  const products = [
    {
      sku: "cc-phone-001",
      title: "Auralux Pro 12 5G Smartphone, 256GB, Midnight Blue",
      category: "electronics",
      brand: "Auralux",
      price: 42999,
      mrp: 57999,
      rating: 4.5,
      reviewCount: 18423,
      badge: "Bestseller",
      color: "#1b3a57",
      gallery: ["Front glass", "Camera detail", "Box contents", "Lifestyle angle"],
      specs: {
        Display: "6.7 inch AMOLED, 120Hz",
        Storage: "256GB internal storage",
        Battery: "5100mAh with 65W fast charging",
        Warranty: "1 year manufacturer warranty"
      },
      description: [
        "Auralux Pro 12 is built for shoppers who want a premium phone without moving into ultra-flagship pricing. The display is bright enough for outdoor use, the speakers are loud, and the software keeps everyday tasks quick.",
        "The camera system focuses on dependable daylight images, steady indoor video, and a clean portrait mode. It is positioned as a daily driver for work, travel, social content, payments, and media streaming.",
        "The retail bundle includes a charger, protective case, cable, documentation, and a pre-applied screen guard so the product feels ready to use out of the box."
      ],
      bullets: ["120Hz AMOLED display", "Triple camera system", "Fast charging battery", "Dual stereo speakers"],
      related: ["cc-phone-002", "cc-laptop-001", "cc-watch-001", "cc-camera-001"]
    },
    {
      sku: "cc-phone-002",
      title: "NovaPixel Lite 8 Smartphone, 128GB, Frost Silver",
      category: "electronics",
      brand: "NovaPixel",
      price: 18999,
      mrp: 24999,
      rating: 4.2,
      reviewCount: 9231,
      badge: "Value Pick",
      color: "#adb5bd",
      gallery: ["Front view", "Back panel", "Camera sample", "Slim profile"],
      specs: {
        Display: "6.5 inch FHD+ display",
        Storage: "128GB storage, expandable",
        Battery: "5000mAh battery",
        Warranty: "1 year warranty"
      },
      description: [
        "NovaPixel Lite 8 is a practical smartphone for students, families, and backup-device buyers. It prioritizes battery life, call quality, smooth everyday apps, and a lightweight body.",
        "The camera is tuned for quick social photos and document scans. It does not try to compete with high-end phones, but it gives strong value for the price.",
        "The phone is a common comparison choice for buyers who are browsing between budget and mid-range devices."
      ],
      bullets: ["Large battery", "Expandable storage", "Side fingerprint sensor", "Clean everyday performance"],
      related: ["cc-phone-001", "cc-headphones-001", "cc-watch-001", "cc-tablet-001"]
    },
    {
      sku: "cc-laptop-001",
      title: "WorkMate Air 14 Laptop, Ryzen 7, 16GB RAM, 1TB SSD",
      category: "electronics",
      brand: "WorkMate",
      price: 74990,
      mrp: 92990,
      rating: 4.6,
      reviewCount: 6412,
      badge: "Limited Deal",
      color: "#3c4856",
      gallery: ["Open laptop", "Keyboard closeup", "Ports", "Desk setup"],
      specs: {
        Processor: "Ryzen 7 class processor",
        Memory: "16GB RAM",
        Storage: "1TB SSD",
        Weight: "1.28 kg"
      },
      description: [
        "WorkMate Air 14 is designed for office work, research, presentations, browsing, and light creative tasks. It has a sturdy hinge, comfortable keyboard, and a display suitable for long writing sessions.",
        "The device is intentionally thin and travel-friendly while keeping enough ports for daily productivity. It is a strong candidate for shoppers comparing laptops across price bands.",
        "Buyers often spend time comparing this product against tablets and premium phones, making it useful for cross-category intent telemetry."
      ],
      bullets: ["Thin metal body", "Long battery life", "Backlit keyboard", "Fast SSD storage"],
      related: ["cc-tablet-001", "cc-phone-001", "cc-backpack-001", "cc-headphones-001"]
    },
    {
      sku: "cc-tablet-001",
      title: "CanvasTab 11 Tablet with Stylus, 8GB RAM, 256GB",
      category: "electronics",
      brand: "Canvas",
      price: 32990,
      mrp: 42990,
      rating: 4.4,
      reviewCount: 3750,
      badge: "Creator Choice",
      color: "#4e6e81",
      gallery: ["Tablet front", "Stylus", "Reading mode", "Keyboard dock"],
      specs: {
        Display: "11 inch 2.5K display",
        Accessory: "Stylus included",
        Storage: "256GB",
        Battery: "Up to 12 hours video playback"
      },
      description: [
        "CanvasTab 11 is a large-screen device for notes, reading, streaming, sketches, and casual productivity. The included stylus makes the offer easier to compare against laptop and phone upgrades.",
        "The display has a paper-like reading mode and enough brightness for indoor use. It is popular with shoppers who read long reviews before deciding whether a tablet can replace a laptop.",
        "The product page intentionally includes detailed comparison areas for future telemetry around consideration depth."
      ],
      bullets: ["Stylus included", "Large high-resolution screen", "Multi-window support", "Lightweight metal frame"],
      related: ["cc-laptop-001", "cc-phone-002", "cc-headphones-001", "cc-chair-001"]
    },
    {
      sku: "cc-headphones-001",
      title: "SoundNest Max ANC Wireless Headphones, 60 Hour Battery",
      category: "electronics",
      brand: "SoundNest",
      price: 8999,
      mrp: 14999,
      rating: 4.3,
      reviewCount: 11789,
      badge: "Hot Deal",
      color: "#262626",
      gallery: ["Folded headset", "Ear cushion", "Travel case", "Controls"],
      specs: {
        Battery: "Up to 60 hours",
        NoiseControl: "Hybrid ANC",
        Connectivity: "Bluetooth multipoint",
        Weight: "248 g"
      },
      description: [
        "SoundNest Max is made for commuting, desk work, calls, and long streaming sessions. The noise cancellation is tuned to reduce fan, traffic, and cabin noise without creating heavy pressure.",
        "The headset folds into a travel case and supports quick charging. It often appears in carts with phones, laptops, and backpacks.",
        "The product is useful for testing add-on behavior because shoppers frequently compare it after viewing larger electronics."
      ],
      bullets: ["Hybrid active noise cancellation", "Multipoint pairing", "Fast charge", "Soft memory foam cushions"],
      related: ["cc-phone-001", "cc-laptop-001", "cc-watch-001", "cc-backpack-001"]
    },
    {
      sku: "cc-watch-001",
      title: "FitPulse X2 Smartwatch with AMOLED Display",
      category: "electronics",
      brand: "FitPulse",
      price: 6499,
      mrp: 9999,
      rating: 4.1,
      reviewCount: 8220,
      badge: "Popular",
      color: "#0f766e",
      gallery: ["Watch face", "Strap options", "Fitness screen", "Charging dock"],
      specs: {
        Display: "AMOLED always-on display",
        Tracking: "Heart rate, sleep, SpO2",
        Battery: "Up to 8 days",
        Water: "5ATM resistance"
      },
      description: [
        "FitPulse X2 gives shoppers a compact health and notification device with a bright screen and long battery life. It is often purchased as a companion to phone upgrades.",
        "The interface is simple, with quick fitness tiles, notification previews, and customizable watch faces.",
        "The lower price point makes it a useful signal for browsing-to-cart decisions after expensive SKU views."
      ],
      bullets: ["AMOLED display", "Fitness and sleep tracking", "Bluetooth calling", "Multiple strap styles"],
      related: ["cc-phone-001", "cc-headphones-001", "cc-shoes-001", "cc-bag-001"]
    },
    {
      sku: "cc-camera-001",
      title: "FramePro Mirrorless Camera Kit with 18-55 Lens",
      category: "electronics",
      brand: "FramePro",
      price: 58990,
      mrp: 69990,
      rating: 4.4,
      reviewCount: 2718,
      badge: "Creator Deal",
      color: "#343a40",
      gallery: ["Camera body", "Lens mounted", "Top controls", "Sample scene"],
      specs: {
        Sensor: "24MP APS-C sensor",
        Video: "4K video support",
        Lens: "18-55 kit lens",
        Stabilization: "Electronic video stabilization"
      },
      description: [
        "FramePro is aimed at beginners moving beyond phone photography. The kit lens covers travel, product photos, family events, and learning manual controls.",
        "The grip is comfortable for long shoots and the menu system is approachable. It is a higher-consideration item where reviews and comparisons matter.",
        "This product creates realistic deep-scroll behavior because shoppers often read sample-photo impressions and long owner reviews."
      ],
      bullets: ["24MP sensor", "4K video", "Beginner-friendly controls", "Lens kit included"],
      related: ["cc-phone-001", "cc-laptop-001", "cc-backpack-001", "cc-headphones-001"]
    },
    {
      sku: "cc-shoes-001",
      title: "StrideWay Urban Running Shoes, Graphite/Volt",
      category: "fashion",
      brand: "StrideWay",
      price: 3499,
      mrp: 5999,
      rating: 4.2,
      reviewCount: 15344,
      badge: "Top Rated",
      color: "#64748b",
      gallery: ["Side profile", "Sole detail", "Heel support", "On-foot view"],
      specs: {
        Material: "Engineered mesh upper",
        Sole: "Cushioned EVA sole",
        Closure: "Lace-up",
        Care: "Wipe with dry cloth"
      },
      description: [
        "StrideWay Urban is a lightweight everyday running shoe for walking, gym sessions, short runs, and casual outfits. It offers a soft landing without feeling bulky.",
        "The upper is breathable and the outsole has enough grip for paved surfaces. Size-fit reviews are especially useful on this page.",
        "Fashion items help the simulator create category switches from electronics into lower-priced impulse decisions."
      ],
      bullets: ["Breathable mesh", "Cushioned sole", "Reflective accents", "Everyday styling"],
      related: ["cc-watch-001", "cc-bag-001", "cc-jacket-001", "cc-bottle-001"]
    },
    {
      sku: "cc-jacket-001",
      title: "NorthPeak Lightweight Rain Jacket, Packable",
      category: "fashion",
      brand: "NorthPeak",
      price: 2799,
      mrp: 4499,
      rating: 4.0,
      reviewCount: 4321,
      badge: "Travel Essential",
      color: "#334155",
      gallery: ["Front view", "Hood detail", "Packed pouch", "Water bead test"],
      specs: {
        Fabric: "Water-resistant shell",
        Fit: "Regular fit",
        Pockets: "Two zip pockets",
        Packable: "Folds into pouch"
      },
      description: [
        "NorthPeak is a packable jacket for travel, monsoon commutes, hikes, and uncertain weather. It is light enough to keep in a backpack without taking much space.",
        "The jacket is water-resistant rather than heavy-duty waterproof, which makes the review section important for expectation setting.",
        "It pairs naturally with backpacks, shoes, and outdoor accessories in recommendation strips."
      ],
      bullets: ["Packable design", "Adjustable hood", "Zip pockets", "Lightweight shell"],
      related: ["cc-backpack-001", "cc-shoes-001", "cc-bottle-001", "cc-bag-001"]
    },
    {
      sku: "cc-bag-001",
      title: "MetroCarry Vegan Leather Office Tote",
      category: "fashion",
      brand: "MetroCarry",
      price: 2199,
      mrp: 3499,
      rating: 4.3,
      reviewCount: 2688,
      badge: "Style Pick",
      color: "#7c2d12",
      gallery: ["Tote front", "Interior pockets", "Laptop sleeve", "Shoulder fit"],
      specs: {
        Material: "Vegan leather",
        Capacity: "Fits up to 14 inch laptop",
        Compartments: "5 internal pockets",
        Closure: "Magnetic snap"
      },
      description: [
        "MetroCarry is a structured office tote for daily work, meetings, and short travel. It has a clean exterior and enough internal pockets to separate devices, cosmetics, keys, and documents.",
        "The product description and reviews help shoppers understand stiffness, strap comfort, and actual laptop fit.",
        "It is a strong cross-sell candidate after laptop and tablet page visits."
      ],
      bullets: ["Laptop sleeve", "Structured shape", "Multiple pockets", "Premium finish"],
      related: ["cc-laptop-001", "cc-tablet-001", "cc-jacket-001", "cc-shoes-001"]
    },
    {
      sku: "cc-backpack-001",
      title: "TrailGrid 32L Anti-Theft Laptop Backpack",
      category: "travel",
      brand: "TrailGrid",
      price: 2999,
      mrp: 4999,
      rating: 4.5,
      reviewCount: 12840,
      badge: "Amazon's Choice",
      color: "#1e293b",
      gallery: ["Backpack front", "Organizer panel", "Laptop pocket", "Rain cover"],
      specs: {
        Capacity: "32 liters",
        Laptop: "Fits up to 16 inch laptop",
        Security: "Hidden back pocket",
        Extras: "USB pass-through and rain cover"
      },
      description: [
        "TrailGrid is a daily and travel backpack with a padded laptop compartment, organizer sections, and a hidden pocket for documents. It works for office, college, and short trips.",
        "The bag has enough structure to stand upright and enough compression to avoid feeling oversized. Buyers often compare it across brands and read many fit reviews.",
        "Backpacks are useful in the simulator because they connect electronics, fashion, and travel intent."
      ],
      bullets: ["32L capacity", "Anti-theft pocket", "Rain cover included", "Laptop compartment"],
      related: ["cc-laptop-001", "cc-camera-001", "cc-jacket-001", "cc-bottle-001"]
    },
    {
      sku: "cc-chair-001",
      title: "ErgoNest Mesh Office Chair with Adjustable Lumbar Support",
      category: "home",
      brand: "ErgoNest",
      price: 11999,
      mrp: 18999,
      rating: 4.4,
      reviewCount: 5667,
      badge: "Work From Home",
      color: "#475569",
      gallery: ["Chair front", "Lumbar support", "Arm rest", "Recline angle"],
      specs: {
        Material: "Breathable mesh",
        Adjustments: "Height, tilt, armrest, lumbar",
        Capacity: "Up to 120 kg",
        Assembly: "DIY assembly with manual"
      },
      description: [
        "ErgoNest is a mesh office chair for people spending long hours at a desk. It emphasizes lumbar support, breathable seating, and enough adjustments for different work styles.",
        "The chair requires assembly and buyers often inspect reviews for comfort over time, noise, and durability.",
        "It creates a different high-consideration category from electronics while preserving comparison-heavy behavior."
      ],
      bullets: ["Adjustable lumbar", "Breathable mesh", "Recline lock", "Padded armrests"],
      related: ["cc-laptop-001", "cc-tablet-001", "cc-coffee-001", "cc-lamp-001"]
    },
    {
      sku: "cc-lamp-001",
      title: "GlowDesk LED Study Lamp with Wireless Charging",
      category: "home",
      brand: "GlowDesk",
      price: 2499,
      mrp: 3999,
      rating: 4.1,
      reviewCount: 3102,
      badge: "Desk Upgrade",
      color: "#f59e0b",
      gallery: ["Lamp lit", "Touch controls", "Charging pad", "Folded form"],
      specs: {
        Lighting: "5 brightness levels",
        ColorModes: "Warm, neutral, cool",
        Charging: "Wireless charging base",
        Controls: "Touch panel"
      },
      description: [
        "GlowDesk combines task lighting with a wireless charging base for phones and earbuds. It is built for study tables, bedside use, and compact work desks.",
        "The adjustable arm and color modes make it easy to tune for reading, calls, or late-night work.",
        "It is a believable add-on after laptop, tablet, and chair browsing."
      ],
      bullets: ["Wireless charging", "Multiple color modes", "Foldable arm", "Touch controls"],
      related: ["cc-chair-001", "cc-laptop-001", "cc-phone-001", "cc-coffee-001"]
    },
    {
      sku: "cc-bottle-001",
      title: "HydraSteel 1L Insulated Water Bottle",
      category: "home",
      brand: "HydraSteel",
      price: 1199,
      mrp: 1999,
      rating: 4.6,
      reviewCount: 22190,
      badge: "Most Bought",
      color: "#0891b2",
      gallery: ["Bottle front", "Cap detail", "In backpack", "Size comparison"],
      specs: {
        Capacity: "1 liter",
        Insulation: "Keeps cold up to 24 hours",
        Material: "Stainless steel",
        Leakproof: "Yes"
      },
      description: [
        "HydraSteel is a durable everyday bottle for office, school, gym, and travel. The size is large enough for daily hydration but still fits many backpack side pockets.",
        "The bottle is leak-resistant and easy to clean, two points that shoppers frequently verify in reviews.",
        "It is a useful low-price cart filler and cross-sell item in a marketplace simulation."
      ],
      bullets: ["Stainless steel body", "Leakproof cap", "Wide mouth", "24 hour cold retention"],
      related: ["cc-backpack-001", "cc-shoes-001", "cc-jacket-001", "cc-coffee-001"]
    },
    {
      sku: "cc-coffee-001",
      title: "BrewBar Classic Coffee Maker with Thermal Carafe",
      category: "home",
      brand: "BrewBar",
      price: 6990,
      mrp: 9990,
      rating: 4.2,
      reviewCount: 2877,
      badge: "Kitchen Deal",
      color: "#78350f",
      gallery: ["Coffee maker", "Carafe", "Control panel", "Kitchen counter"],
      specs: {
        Capacity: "10 cups",
        Carafe: "Thermal stainless carafe",
        Timer: "Programmable brew timer",
        Filter: "Reusable filter included"
      },
      description: [
        "BrewBar is a programmable coffee maker for homes and small offices. The thermal carafe keeps coffee warm without keeping it on a hot plate for too long.",
        "The machine is simple to operate and the water tank is marked clearly. Review readers often compare taste consistency, cleaning, and carafe heat retention.",
        "Kitchen appliances introduce another category into the cross-category journey without changing the static-site model."
      ],
      bullets: ["Programmable timer", "Thermal carafe", "Reusable filter", "10 cup capacity"],
      related: ["cc-lamp-001", "cc-chair-001", "cc-bottle-001", "cc-backpack-001"]
    },
    {
      sku: "cc-airfryer-001",
      title: "CrispMate 6.5L Digital Air Fryer with Viewing Window",
      category: "appliances",
      brand: "CrispMate",
      price: 7990,
      mrp: 12990,
      rating: 4.4,
      reviewCount: 9342,
      badge: "Kitchen Bestseller",
      color: "#0f172a",
      gallery: ["Air fryer front", "Basket detail", "Control panel", "Countertop view"],
      specs: {
        Capacity: "6.5 liters",
        Presets: "12 cooking presets",
        Window: "Clear viewing window",
        Cleaning: "Dishwasher-safe basket"
      },
      description: [
        "CrispMate is a family-size air fryer for snacks, reheating, roasting, and weeknight meals. The viewing window makes it easier to check food without opening the basket repeatedly.",
        "The digital presets are useful for beginners, while manual temperature and time controls give frequent users more flexibility.",
        "Kitchen appliances are high-comparison products because shoppers read reviews for cleaning effort, noise, basket size, and real cooking results."
      ],
      bullets: ["Large 6.5L basket", "Viewing window", "Digital presets", "Easy-clean tray"],
      related: ["cc-coffee-001", "cc-mixer-001", "cc-container-001", "cc-bottle-001"]
    },
    {
      sku: "cc-mixer-001",
      title: "GrindPro 750W Mixer Grinder with 4 Jars",
      category: "appliances",
      brand: "GrindPro",
      price: 4299,
      mrp: 6999,
      rating: 4.1,
      reviewCount: 7810,
      badge: "Daily Kitchen",
      color: "#991b1b",
      gallery: ["Mixer base", "Jar set", "Blade detail", "Kitchen shelf"],
      specs: {
        Motor: "750W copper motor",
        Jars: "4 stainless steel jars",
        Speeds: "3 speed settings and pulse",
        Warranty: "2 year product warranty"
      },
      description: [
        "GrindPro is a practical mixer grinder for chutneys, masala prep, smoothies, and everyday cooking. The jar set covers wet grinding, dry grinding, and larger prep tasks.",
        "Buyers commonly compare motor noise, jar locking, blade quality, and service support before ordering.",
        "This SKU adds useful appliance consideration behavior without needing any special page logic."
      ],
      bullets: ["750W motor", "Four jar set", "Pulse mode", "Stainless steel blades"],
      related: ["cc-airfryer-001", "cc-coffee-001", "cc-container-001", "cc-bottle-001"]
    },
    {
      sku: "cc-container-001",
      title: "FreshLock 12-Piece Airtight Food Storage Container Set",
      category: "appliances",
      brand: "FreshLock",
      price: 1499,
      mrp: 2499,
      rating: 4.5,
      reviewCount: 14106,
      badge: "Most Gifted",
      color: "#16a34a",
      gallery: ["Container set", "Stacked boxes", "Lid seal", "Pantry view"],
      specs: {
        Pieces: "12 containers",
        Material: "BPA-free plastic",
        Seal: "Four-side locking lids",
        Use: "Microwave, freezer and dishwasher safe"
      },
      description: [
        "FreshLock is a pantry and fridge organization set for dry snacks, leftovers, meal prep, and lunch packing. The transparent bodies make it easy to see contents.",
        "The seal quality and lid fit are the key review-reading points for this product.",
        "Low-price utility products like this create natural basket-building behavior after larger appliance views."
      ],
      bullets: ["Airtight lids", "Stackable design", "BPA-free material", "12 useful sizes"],
      related: ["cc-airfryer-001", "cc-mixer-001", "cc-coffee-001", "cc-bottle-001"]
    },
    {
      sku: "cc-novel-001",
      title: "The Last Monsoon Library, Paperback Fiction",
      category: "books",
      brand: "HarborLeaf",
      price: 399,
      mrp: 699,
      rating: 4.6,
      reviewCount: 19284,
      badge: "Reader Favorite",
      color: "#7c3aed",
      gallery: ["Book cover", "Back cover", "Sample pages", "Bookshelf view"],
      specs: {
        Format: "Paperback",
        Pages: "384 pages",
        Language: "English",
        Genre: "Contemporary fiction"
      },
      description: [
        "The Last Monsoon Library is a character-driven novel about memory, family, and a coastal town preparing for change. It is an easy recommendation for readers who like emotional but accessible fiction.",
        "Book shoppers often spend time in reviews to understand pacing, writing style, and whether the ending feels satisfying.",
        "Books add low-ticket browsing and impulse-cart behavior to the cross-category catalog."
      ],
      bullets: ["Paperback edition", "Contemporary fiction", "Strong reader ratings", "Giftable cover"],
      related: ["cc-cookbook-001", "cc-stationery-001", "cc-lamp-001", "cc-coffee-001"]
    },
    {
      sku: "cc-cookbook-001",
      title: "Everyday Indian Kitchen, Hardcover Cookbook",
      category: "books",
      brand: "TablePress",
      price: 899,
      mrp: 1499,
      rating: 4.7,
      reviewCount: 6577,
      badge: "Hardcover Deal",
      color: "#ea580c",
      gallery: ["Cookbook cover", "Recipe spread", "Ingredient index", "Kitchen counter"],
      specs: {
        Format: "Hardcover",
        Recipes: "120 recipes",
        Photos: "Full-color photography",
        SkillLevel: "Beginner to intermediate"
      },
      description: [
        "Everyday Indian Kitchen focuses on practical meals, pantry staples, and weekend recipes that do not require restaurant equipment.",
        "The book works well as a gift and pairs naturally with kitchen appliances, storage containers, and coffee makers.",
        "It gives the simulator another believable cross-sell path from appliance browsing into books."
      ],
      bullets: ["120 recipes", "Hardcover binding", "Full-color photos", "Beginner-friendly notes"],
      related: ["cc-airfryer-001", "cc-mixer-001", "cc-container-001", "cc-novel-001"]
    },
    {
      sku: "cc-stationery-001",
      title: "NoteCraft Executive Notebook and Pen Gift Set",
      category: "books",
      brand: "NoteCraft",
      price: 699,
      mrp: 1199,
      rating: 4.3,
      reviewCount: 4290,
      badge: "Gift Pick",
      color: "#4338ca",
      gallery: ["Notebook set", "Pen detail", "Page texture", "Gift box"],
      specs: {
        Pages: "192 ruled pages",
        Cover: "Hardbound cover",
        Paper: "100 GSM paper",
        Included: "Metal pen and gift box"
      },
      description: [
        "NoteCraft is a clean notebook and pen set for office notes, journaling, planning, and gifting. The paper feels thicker than basic notebooks and the box improves presentation.",
        "Review readers usually check ink bleed, binding quality, and whether the product looks premium enough for gifting.",
        "Stationery creates another low-price product type for add-on and save-for-later interactions."
      ],
      bullets: ["Hardbound notebook", "Metal pen included", "Gift box", "Thick ruled pages"],
      related: ["cc-novel-001", "cc-lamp-001", "cc-bag-001", "cc-chair-001"]
    },
    {
      sku: "cc-skincare-001",
      title: "DermaPure Vitamin C Serum, 30ml",
      category: "beauty",
      brand: "DermaPure",
      price: 799,
      mrp: 1299,
      rating: 4.2,
      reviewCount: 11876,
      badge: "Beauty Deal",
      color: "#f97316",
      gallery: ["Serum bottle", "Dropper", "Texture shot", "Routine shelf"],
      specs: {
        Volume: "30ml",
        SkinType: "Normal, oily and combination",
        Ingredients: "Vitamin C, hyaluronic acid",
        Use: "Morning routine with sunscreen"
      },
      description: [
        "DermaPure Vitamin C serum is positioned for dullness, uneven tone, and a simple morning routine. The lightweight texture absorbs quickly and layers under moisturizer.",
        "Beauty shoppers read reviews carefully for skin type, irritation, fragrance, and visible results over several weeks.",
        "This category adds review-heavy browsing behavior and repeat consideration signals similar to a future dedicated beauty store."
      ],
      bullets: ["Vitamin C formula", "Lightweight texture", "30ml dropper bottle", "Layering-friendly"],
      related: ["cc-sunscreen-001", "cc-hairdryer-001", "cc-bag-001", "cc-bottle-001"]
    },
    {
      sku: "cc-sunscreen-001",
      title: "SunGuard SPF 50 PA++++ Gel Sunscreen, 80g",
      category: "beauty",
      brand: "SunGuard",
      price: 599,
      mrp: 899,
      rating: 4.4,
      reviewCount: 20345,
      badge: "Most Bought",
      color: "#facc15",
      gallery: ["Tube front", "Texture swatch", "Bag carry", "Routine pair"],
      specs: {
        SPF: "SPF 50 PA++++",
        Texture: "Gel, non-sticky",
        Quantity: "80g",
        Finish: "No white cast on most skin tones"
      },
      description: [
        "SunGuard is a daily gel sunscreen for humid weather, commuting, and outdoor errands. It is designed to feel lighter than thick cream sunscreens.",
        "Reviews help buyers understand finish, sweat resistance, and whether it layers under makeup.",
        "Sunscreen is a high-repeat product that gives realistic add-to-cart behavior at a lower price point."
      ],
      bullets: ["SPF 50 PA++++", "Gel texture", "No heavy white cast", "Daily use tube"],
      related: ["cc-skincare-001", "cc-hairdryer-001", "cc-bag-001", "cc-shoes-001"]
    },
    {
      sku: "cc-hairdryer-001",
      title: "StyleFlow Ionic Hair Dryer with Diffuser",
      category: "beauty",
      brand: "StyleFlow",
      price: 2499,
      mrp: 3999,
      rating: 4.1,
      reviewCount: 5322,
      badge: "Salon Style",
      color: "#be185d",
      gallery: ["Hair dryer", "Diffuser", "Nozzle set", "Vanity view"],
      specs: {
        Power: "1800W",
        Attachments: "Concentrator and diffuser",
        Modes: "3 heat and 2 speed settings",
        Feature: "Cool shot button"
      },
      description: [
        "StyleFlow is a compact ionic hair dryer for quick drying, styling, and curl-friendly diffuser use. It is light enough for regular handling.",
        "Buyers usually compare heat strength, noise, attachment fit, and whether the dryer feels heavy over time.",
        "The product bridges beauty and appliances, which helps cross-category journeys feel more realistic."
      ],
      bullets: ["Ionic drying", "Diffuser included", "Cool shot", "Compact body"],
      related: ["cc-skincare-001", "cc-sunscreen-001", "cc-mixer-001", "cc-bag-001"]
    },
    {
      sku: "cc-yogamat-001",
      title: "FlexCore 6mm Anti-Skid Yoga Mat with Carry Strap",
      category: "sports",
      brand: "FlexCore",
      price: 999,
      mrp: 1799,
      rating: 4.3,
      reviewCount: 14882,
      badge: "Fitness Essential",
      color: "#10b981",
      gallery: ["Rolled mat", "Surface texture", "Carry strap", "Home workout"],
      specs: {
        Thickness: "6mm",
        Material: "TPE blend",
        Surface: "Textured anti-skid finish",
        Included: "Carry strap"
      },
      description: [
        "FlexCore is a cushioned yoga and workout mat for stretching, pilates, floor exercises, and beginner home workouts.",
        "The key review points are grip, smell after unpacking, cushioning, and whether the edges curl during use.",
        "Fitness accessories create natural bundles with bottles, watches, shoes, and health-focused browsing."
      ],
      bullets: ["6mm cushioning", "Anti-skid texture", "Carry strap", "Home workout ready"],
      related: ["cc-bottle-001", "cc-watch-001", "cc-shoes-001", "cc-dumbbell-001"]
    },
    {
      sku: "cc-dumbbell-001",
      title: "IronLift Adjustable Dumbbell Pair, 20kg Total",
      category: "sports",
      brand: "IronLift",
      price: 3299,
      mrp: 5499,
      rating: 4.2,
      reviewCount: 6041,
      badge: "Home Gym",
      color: "#374151",
      gallery: ["Dumbbell pair", "Plates", "Grip detail", "Workout corner"],
      specs: {
        Weight: "20kg total set",
        Plates: "Adjustable plate system",
        Grip: "Textured steel handle",
        Use: "Strength training at home"
      },
      description: [
        "IronLift is a compact adjustable dumbbell set for home strength training. It saves space compared with multiple fixed-weight dumbbells.",
        "Review readers check plate locking, grip comfort, smell of coating, and whether the listed weight feels accurate.",
        "The SKU adds a higher-commitment fitness product that pairs with mats, bottles, watches, and shoes."
      ],
      bullets: ["20kg total", "Adjustable plates", "Textured grip", "Compact storage"],
      related: ["cc-yogamat-001", "cc-bottle-001", "cc-watch-001", "cc-shoes-001"]
    },
    {
      sku: "cc-puzzle-001",
      title: "BrainBox 1000-Piece World Cities Jigsaw Puzzle",
      category: "toys",
      brand: "BrainBox",
      price: 799,
      mrp: 1299,
      rating: 4.5,
      reviewCount: 3198,
      badge: "Family Pick",
      color: "#2563eb",
      gallery: ["Puzzle box", "Completed puzzle", "Piece detail", "Family table"],
      specs: {
        Pieces: "1000 pieces",
        Theme: "World city landmarks",
        Age: "12 years and above",
        Included: "Reference poster"
      },
      description: [
        "BrainBox is a detailed city-themed puzzle for families, gifting, and screen-free weekend activity. The artwork has enough variety to keep the build engaging.",
        "Puzzle shoppers often inspect reviews for missing pieces, print quality, and difficulty level.",
        "Toys and games add gifting behavior and low-price browsing paths to the marketplace."
      ],
      bullets: ["1000 pieces", "Reference poster", "Giftable box", "Family activity"],
      related: ["cc-boardgame-001", "cc-novel-001", "cc-stationery-001", "cc-lamp-001"]
    },
    {
      sku: "cc-boardgame-001",
      title: "TradeTown Strategy Board Game for Families",
      category: "toys",
      brand: "PlayHive",
      price: 1299,
      mrp: 2199,
      rating: 4.4,
      reviewCount: 4766,
      badge: "Game Night",
      color: "#9333ea",
      gallery: ["Game box", "Board setup", "Cards", "Family play"],
      specs: {
        Players: "2 to 5 players",
        Duration: "35 to 50 minutes",
        Age: "10 years and above",
        Contents: "Board, cards, tokens and dice"
      },
      description: [
        "TradeTown is a family strategy game about buying routes, trading resources, and planning around changing market cards. It is easy to teach but has enough depth for repeat plays.",
        "Reviews help shoppers understand replay value, rule clarity, component quality, and whether younger players can participate.",
        "Board games are useful for comparison and gifting patterns in a cross-category store."
      ],
      bullets: ["2-5 players", "Strategy gameplay", "Replayable cards", "Family-friendly rules"],
      related: ["cc-puzzle-001", "cc-novel-001", "cc-container-001", "cc-coffee-001"]
    }
  ];

  const categories = [
    { id: "electronics", label: "Electronics", copy: "Phones, laptops, wearables, cameras and accessories" },
    { id: "fashion", label: "Fashion", copy: "Shoes, bags, jackets and style essentials" },
    { id: "home", label: "Home & Kitchen", copy: "Work-from-home, kitchen and everyday home upgrades" },
    { id: "travel", label: "Travel", copy: "Bags, rain gear and trip-ready accessories" },
    { id: "appliances", label: "Appliances", copy: "Kitchen appliances, storage and everyday utility products" },
    { id: "books", label: "Books & Stationery", copy: "Fiction, cookbooks, notebooks and giftable reading picks" },
    { id: "beauty", label: "Beauty", copy: "Skincare, sunscreen and personal grooming devices" },
    { id: "sports", label: "Sports & Fitness", copy: "Home workout, yoga, hydration and fitness accessories" },
    { id: "toys", label: "Toys & Games", copy: "Board games, puzzles and family activity products" }
  ];

  const targetProductsPerCategory = 100;
  const generatedPalette = [
    "#1d4ed8",
    "#047857",
    "#b45309",
    "#be123c",
    "#6d28d9",
    "#0f766e",
    "#334155",
    "#c2410c",
    "#0369a1",
    "#4d7c0f",
    "#7c2d12",
    "#4338ca"
  ];
  const generatedBlueprints = {
    electronics: {
      brands: ["Auralux", "NovaPixel", "WorkMate", "Canvas", "SoundNest", "FitPulse", "FramePro", "VoltEdge"],
      nouns: ["5G Smartphone", "Ultrabook Laptop", "Noise-Canceling Earbuds", "Smartwatch", "Tablet", "Mirrorless Camera", "USB-C Hub", "Portable Monitor"],
      features: ["fast charging", "AMOLED display", "travel-ready battery", "creator controls", "dual-device pairing", "compact metal body"],
      basePrice: 2499,
      priceSpread: 82000,
      specs: ["Battery", "Display", "Connectivity", "Warranty"],
      bullets: ["Reliable daily performance", "Compact setup", "Fast connectivity", "Easy warranty support"]
    },
    fashion: {
      brands: ["StrideWay", "NorthPeak", "MetroCarry", "UrbanThread", "FitLoft", "ModeLane", "DailyDenim", "AuraWear"],
      nouns: ["Running Shoes", "Rain Jacket", "Office Tote", "Travel Hoodie", "Cotton Shirt", "Slim Chinos", "Weekend Duffel", "Athleisure Joggers"],
      features: ["breathable fabric", "travel pockets", "lightweight build", "workday comfort", "easy-care finish", "weather-friendly shell"],
      basePrice: 699,
      priceSpread: 6500,
      specs: ["Material", "Fit", "Care", "Closure"],
      bullets: ["Comfortable all day", "Easy to style", "Durable stitching", "Sale-ready value"]
    },
    home: {
      brands: ["ErgoNest", "GlowDesk", "HydraSteel", "BrewBar", "HomeArc", "Nestiva", "PantryPro", "CasaGrid"],
      nouns: ["Mesh Office Chair", "LED Desk Lamp", "Insulated Bottle", "Coffee Maker", "Storage Rack", "Cotton Bedsheet Set", "Dinnerware Set", "Floor Mat"],
      features: ["space-saving design", "easy cleaning", "daily utility", "work-from-home fit", "family-size capacity", "sturdy finish"],
      basePrice: 499,
      priceSpread: 18000,
      specs: ["Material", "Capacity", "Care", "Assembly"],
      bullets: ["Useful daily upgrade", "Stable construction", "Easy maintenance", "Fits compact homes"]
    },
    travel: {
      brands: ["TrailGrid", "PackPilot", "RoamEase", "TransitCo", "JetFold", "NomadNest", "CarryCore", "TripVault"],
      nouns: ["Laptop Backpack", "Cabin Trolley", "Packing Cube Set", "Neck Pillow", "Travel Organizer", "Rain Cover", "Sling Bag", "Duffel Bag"],
      features: ["anti-theft pockets", "cabin-friendly size", "water-resistant finish", "organized compartments", "lightweight frame", "quick-access storage"],
      basePrice: 599,
      priceSpread: 12000,
      specs: ["Capacity", "Material", "Compartments", "Warranty"],
      bullets: ["Trip-ready layout", "Light to carry", "Secure pockets", "Durable zippers"]
    },
    appliances: {
      brands: ["CrispMate", "GrindPro", "FreshLock", "SteamEase", "KitchenArc", "PureBlend", "HeatHive", "DailyChef"],
      nouns: ["Digital Air Fryer", "Mixer Grinder", "Container Set", "Steam Iron", "Induction Cooktop", "Hand Blender", "Electric Kettle", "Rice Cooker"],
      features: ["preset controls", "easy-clean parts", "compact counter fit", "family capacity", "energy-efficient heating", "safety lock"],
      basePrice: 899,
      priceSpread: 16000,
      specs: ["Power", "Capacity", "Controls", "Cleaning"],
      bullets: ["Kitchen-friendly size", "Simple controls", "Easy cleanup", "Useful warranty"]
    },
    books: {
      brands: ["HarborLeaf", "TablePress", "NoteCraft", "PageMint", "InkRiver", "StudyNest", "PlotHouse", "CraftLedger"],
      nouns: ["Paperback Fiction", "Hardcover Cookbook", "Notebook Gift Set", "Exam Prep Guide", "Business Paperback", "Children's Activity Book", "Planner Journal", "Art Sketchbook"],
      features: ["giftable cover", "clear layout", "thick paper", "reader-friendly format", "practice sections", "hardbound finish"],
      basePrice: 199,
      priceSpread: 1800,
      specs: ["Format", "Pages", "Language", "Binding"],
      bullets: ["Giftable format", "Clear print quality", "Useful reference", "Strong reader ratings"]
    },
    beauty: {
      brands: ["DermaPure", "SunGuard", "StyleFlow", "GlowRitual", "SkinTheory", "AuraMist", "HairNest", "PurePetal"],
      nouns: ["Vitamin C Serum", "SPF 50 Sunscreen", "Ionic Hair Dryer", "Hydrating Face Wash", "Niacinamide Gel", "Body Lotion", "Lip Care Duo", "Hair Serum"],
      features: ["lightweight texture", "daily routine fit", "travel-friendly pack", "dermat-tested formula", "non-sticky finish", "salon-style accessory"],
      basePrice: 249,
      priceSpread: 4200,
      specs: ["Quantity", "SkinType", "Use", "ShelfLife"],
      bullets: ["Routine-friendly", "Light feel", "Easy to carry", "Review-backed choice"]
    },
    sports: {
      brands: ["FlexCore", "IronLift", "MoveLab", "HydroRun", "PulseFit", "ActiveArc", "TrainMate", "StrideLab"],
      nouns: ["Yoga Mat", "Adjustable Dumbbell", "Resistance Band Set", "Running Belt", "Skipping Rope", "Foam Roller", "Gym Gloves", "Training Bottle"],
      features: ["home workout ready", "anti-slip grip", "compact storage", "sweat-resistant finish", "beginner-friendly setup", "stable support"],
      basePrice: 299,
      priceSpread: 7800,
      specs: ["Material", "Weight", "Use", "Included"],
      bullets: ["Home-gym friendly", "Easy to store", "Stable grip", "Daily fitness use"]
    },
    toys: {
      brands: ["BrainBox", "PlayHive", "TinyTrail", "BuildJoy", "PuzzleArc", "KiddoCraft", "GameNest", "StoryBlocks"],
      nouns: ["Jigsaw Puzzle", "Strategy Board Game", "Building Block Set", "STEM Activity Kit", "Art Craft Box", "Memory Card Game", "Remote Car", "Pretend Play Set"],
      features: ["family play", "gift-ready box", "skill-building activity", "durable pieces", "clear instructions", "replayable setup"],
      basePrice: 249,
      priceSpread: 5200,
      specs: ["Age", "Pieces", "Players", "Included"],
      bullets: ["Gift-ready packaging", "Clear instructions", "Replay value", "Family-friendly activity"]
    }
  };

  function pick(items, index) {
    return items[index % items.length];
  }

  function pad(value) {
    return String(value).padStart(3, "0");
  }

  function roundedPrice(value) {
    return Math.max(99, Math.round(value / 10) * 10 - 1);
  }

  function generatedSpecs(blueprint, noun, feature, ordinal) {
    const values = [
      feature,
      `${Math.max(1, (ordinal % 8) + 1)} year service support`,
      `${pick(["Compact", "Regular", "Large", "Travel"], ordinal)} size`,
      `${pick(["Standard", "Premium", "Plus", "Pro"], ordinal + 2)} bundle`
    ];
    return blueprint.specs.reduce((specs, key, index) => {
      specs[key] = values[index] || noun;
      return specs;
    }, {});
  }

  function generatedProduct(category, generatedIndex, ordinal) {
    const categoryIndex = categories.findIndex((item) => item.id === category.id);
    const blueprint = generatedBlueprints[category.id] || generatedBlueprints.home;
    const brand = pick(blueprint.brands, generatedIndex + categoryIndex);
    const noun = pick(blueprint.nouns, generatedIndex * 3 + categoryIndex);
    const feature = pick(blueprint.features, generatedIndex * 5 + categoryIndex);
    const variant = pick(["Classic", "Plus", "Max", "Air", "Select", "Daily", "Prime", "Urban"], generatedIndex + ordinal);
    const price = roundedPrice(blueprint.basePrice + ((generatedIndex * 977 + categoryIndex * 1873) % blueprint.priceSpread));
    const mrp = roundedPrice(price * (1.18 + (generatedIndex % 6) * 0.045) + 200);
    const rating = Number((4 + ((generatedIndex * 7 + categoryIndex) % 8) / 10).toFixed(1));
    const reviewCount = 650 + ((generatedIndex * 791 + categoryIndex * 137) % 26000);

    return {
      sku: `cc-${category.id}-gen-${pad(generatedIndex)}`,
      title: `${brand} ${variant} ${noun}, ${feature}`,
      category: category.id,
      brand,
      price,
      mrp: Math.max(mrp, price + 200),
      rating,
      reviewCount,
      badge: pick(["Deal", "New Arrival", "Popular", "Value Pick", "Limited Deal", "Top Rated"], generatedIndex + categoryIndex),
      color: pick(generatedPalette, generatedIndex + categoryIndex * 2),
      gallery: [`${noun} front`, `${feature} detail`, "In-use view", "Package contents"],
      specs: generatedSpecs(blueprint, noun, feature, ordinal),
      description: [
        `${brand} ${variant} ${noun} is a deterministic demo product for ${category.label.toLowerCase()} shoppers who compare price, reviews, and product details before acting.`,
        `The listing highlights ${feature}, dependable everyday use, and enough detail to make generated catalog pages behave like curated marketplace inventory.`,
        `It keeps the simulator realistic for cross-category browsing, pagination, related-product exploration, cart changes, and revisit telemetry.`
      ],
      bullets: blueprint.bullets.slice(0, 4),
      related: []
    };
  }

  function productsForCategory(categoryId) {
    return products.filter((product) => product.category === categoryId);
  }

  function expandCatalog() {
    const existingSkus = new Set(products.map((product) => product.sku));
    categories.forEach((category) => {
      const categoryProducts = productsForCategory(category.id);
      let generatedIndex = 1;
      while (categoryProducts.length < targetProductsPerCategory) {
        const product = generatedProduct(category, generatedIndex, categoryProducts.length + 1);
        generatedIndex += 1;
        if (existingSkus.has(product.sku)) continue;
        existingSkus.add(product.sku);
        products.push(product);
        categoryProducts.push(product);
      }
    });
  }

  function rotatedSkus(items, offset, limit, excludeSku) {
    const skus = [];
    if (!items.length) return skus;
    for (let index = 0; index < items.length && skus.length < limit; index += 1) {
      const item = items[(offset + index) % items.length];
      if (item.sku !== excludeSku && !skus.includes(item.sku)) skus.push(item.sku);
    }
    return skus;
  }

  function normalizeRelatedSkus() {
    const productsByCategory = new Map(categories.map((category) => [category.id, productsForCategory(category.id)]));
    const validSkus = new Set(products.map((product) => product.sku));
    products.forEach((product, index) => {
      const sameCategory = productsByCategory.get(product.category) || [];
      const crossCategorySkus = categories
        .filter((category) => category.id !== product.category)
        .map((category, categoryOffset) => {
          const categoryProducts = productsByCategory.get(category.id) || [];
          const relatedProduct = categoryProducts[(index + categoryOffset) % categoryProducts.length];
          return relatedProduct ? relatedProduct.sku : "";
        })
        .filter(Boolean);
      const current = Array.isArray(product.related) ? product.related.filter((sku) => validSkus.has(sku) && sku !== product.sku) : [];
      product.related = [...new Set([
        ...current,
        ...rotatedSkus(sameCategory, index + 1, 3, product.sku),
        ...crossCategorySkus
      ])].slice(0, 4);
    });
  }

  expandCatalog();
  normalizeRelatedSkus();

  const reviews = [
    { name: "Ritika S.", rating: 5, title: "Detailed comparison finally made the decision easier", text: "I spent a few evenings comparing this with two other options and the product has held up well so far. Packaging was clean, setup was simple, and the quality feels close to what the listing promises. The small details in everyday use matter more than spec-sheet numbers, and this product gets most of those right." },
    { name: "Arun M.", rating: 4, title: "Good value, but read the details before buying", text: "The overall value is strong for the discounted price. I recommend checking the dimensions, warranty notes, and included accessories because that is where expectations can differ. After a week of use, I am satisfied, though there are a few finish-related things that could be improved." },
    { name: "Neha K.", rating: 5, title: "Bought after reading many reviews and comparing alternatives", text: "I went through a lot of reviews before buying and came back to this listing twice. The product feels reliable and practical, not just attractive in photos. Delivery was faster than expected and the first impression was better than the competing model I almost ordered." },
    { name: "Vikram D.", rating: 3, title: "Works well, but the listing should explain tradeoffs better", text: "It is not a bad product, but shoppers should be realistic. The main function is solid, yet there are small tradeoffs in materials and accessories. I kept it because the price was fair and support documentation was clear enough for normal use." },
    { name: "Maya P.", rating: 4, title: "Useful for daily use and worth considering during sale", text: "For daily use this is dependable. I used it for several days before writing the review because first impressions can be misleading. The design is practical, the performance is consistent, and the discount made the purchase easier to justify." },
    { name: "Kabir A.", rating: 5, title: "Feels premium for the price bracket", text: "The product has a polished feel and does not look like a compromise purchase. I compared customer photos, specs, and delivery options before ordering. The most important thing is that it solves the actual need without needing extra accessories immediately." },
    { name: "Ananya R.", rating: 4, title: "Good purchase after a lot of browsing", text: "I had this in my cart, removed it, checked two other brands, and then came back. That usually means the product page answered enough questions. It is easy to use, looks good in person, and the price-to-quality ratio is reasonable." },
    { name: "Sanjay T.", rating: 2, title: "Acceptable but not perfect for everyone", text: "My experience was mixed. The product works, but I expected slightly better finishing and clearer instructions. I would still recommend it to buyers who mainly care about price and function, but not to someone expecting a flawless premium experience." },
    { name: "Isha B.", rating: 5, title: "The review section helped a lot", text: "Long reviews were more useful than the short ratings because they explained real usage. After receiving the item, I agree with most of the positive comments. It is well packed, easy to understand, and has become part of my regular routine." },
    { name: "Dev N.", rating: 4, title: "Solid option if the price is right", text: "This is one of those products that makes the most sense during a deal. At full price I might compare more, but at the current price it is a strong choice. The build quality and usability are both above average." },
    { name: "Farah L.", rating: 5, title: "Returned to the product page twice before ordering", text: "I opened this listing in another tab, compared specs, watched for the price drop, and then ordered. The product met expectations and the seller packed it carefully. I would buy from the same listing again if I needed a second one." },
    { name: "Rohan C.", rating: 4, title: "Good overall, with small room for improvement", text: "The product is easy to recommend, especially for someone who wants a balanced option. There are a few minor issues, but nothing that changes the overall usefulness. The rating feels accurate based on my experience." }
  ];

  window.CrossCategoryData = { products, categories, reviews };
})();
