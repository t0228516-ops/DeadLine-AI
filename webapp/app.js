/* SnackHub Aktau Telegram Mini App — Фреймворксіз таза JavaScript */

(function () {
  "use strict";

  const STORAGE_CART_KEY = "snackhub_aktau_cart_v1";
  const STORAGE_PROFILE_KEY = "snackhub_aktau_profile_v1";
  const VALID_SECTIONS = new Set(["menu", "prices", "cart", "orders", "address", "contact", "admin"]);

  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;

  const state = {
    cafe: {},
    categories: [],
    items: [],
    itemsById: {},
    activeSection: "menu",
    activeCategory: "all",
    searchQuery: "",
    cart: {},
    orders: [],
    ordersLoaded: false,
    submitting: false,
    toastTimer: null,
    isAdmin: false,
    adminFilter: "active",
    adminOrders: [],
    adminCounts: { new: 0, accepted: 0, preparing: 0, delivering: 0, completed: 0, cancelled: 0, active: 0, all: 0 },
    adminToday: { date: "", total_orders: 0, completed_orders: 0, revenue: 0 },
    adminLastNewCount: null,
    adminRefreshTimer: null,
    adminUpdatingId: null,
  };

  /* -------------------- Көмекші функциялар -------------------- */

  function formatTenge(amount) {
    const num = Number(amount) || 0;
    return num.toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " ₸";
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function haptic(style) {
    try {
      if (tg && tg.HapticFeedback) {
        if (style === "success" || style === "error" || style === "warning") {
          tg.HapticFeedback.notificationOccurred(style);
        } else {
          tg.HapticFeedback.impactOccurred(style || "light");
        }
      }
    } catch (_) {
      /* Telegram нұсқасы қолдамаса өткіземіз */
    }
  }

  function showToast(message) {
    const toast = document.getElementById("toast");
    toast.textContent = message;
    toast.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      toast.classList.add("hidden");
    }, 2600);
  }

  function getInitData() {
    return tg && typeof tg.initData === "string" ? tg.initData : "";
  }

  function saveCart() {
    try {
      localStorage.setItem(STORAGE_CART_KEY, JSON.stringify(state.cart));
    } catch (_) {}
  }

  function loadCart() {
    try {
      const raw = localStorage.getItem(STORAGE_CART_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        const clean = {};
        Object.keys(parsed).forEach((key) => {
          const qty = parseInt(parsed[key], 10);
          if (qty > 0 && qty <= 30) {
            clean[key] = qty;
          }
        });
        state.cart = clean;
      }
    } catch (_) {
      state.cart = {};
    }
  }

  function saveProfile(profile) {
    try {
      localStorage.setItem(STORAGE_PROFILE_KEY, JSON.stringify(profile));
    } catch (_) {}
  }

  function loadProfile() {
    try {
      const raw = localStorage.getItem(STORAGE_PROFILE_KEY);
      return raw ? JSON.parse(raw) : {};
    } catch (_) {
      return {};
    }
  }

  function getCartStats() {
    let count = 0;
    let subtotal = 0;
    const list = [];

    Object.keys(state.cart).forEach((itemId) => {
      const qty = state.cart[itemId];
      const item = state.itemsById[itemId];
      if (!item || qty <= 0) return;
      const lineTotal = item.price * qty;
      count += qty;
      subtotal += lineTotal;
      list.push({ item, qty, lineTotal });
    });

    const baseFee = Number(state.cafe.delivery_fee || 0);
    const freeFrom = Number(state.cafe.free_delivery_from || 0);
    const minOrder = Number(state.cafe.min_order_amount || 0);
    const deliveryFee =
      count === 0 ? 0 : freeFrom > 0 && subtotal >= freeFrom ? 0 : baseFee;

    return {
      list,
      count,
      subtotal,
      deliveryFee,
      total: subtotal + deliveryFee,
      freeFrom,
      minOrder,
    };
  }

  /* -------------------- Навигация -------------------- */

  function getInitialSection() {
    const params = new URLSearchParams(window.location.search);
    const querySection = (params.get("section") || "").toLowerCase();
    if (VALID_SECTIONS.has(querySection)) return querySection;

    const hashSection = window.location.hash.replace("#", "").toLowerCase();
    if (VALID_SECTIONS.has(hashSection)) return hashSection;

    return "menu";
  }

  function navigateTo(sectionName, options) {
    let target = VALID_SECTIONS.has(sectionName) ? sectionName : "menu";
    if (target === "admin" && !state.isAdmin) {
      target = "menu";
    }
    state.activeSection = target;

    document.querySelectorAll(".page-section").forEach((el) => {
      el.classList.toggle("active", el.id === `section-${target}`);
    });

    document.querySelectorAll(".nav-item").forEach((btn) => {
      const navTarget = btn.getAttribute("data-nav");
      const isMatch =
        navTarget === target ||
        (navTarget === "address" && target === "contact");
      btn.classList.toggle("active", isMatch);
    });

    if (target === "admin") {
      loadAdminOrders(false);
      startAdminAutoRefresh();
    } else {
      stopAdminAutoRefresh();
    }

    if (target === "cart") {
      document.getElementById("order-success").classList.add("hidden");
      renderCart();
    } else if (target === "orders") {
      loadMyOrders();
    } else if (target === "prices") {
      renderPrices();
    }

    updateFloatingCartBar();

    if (!options || options.scrollTop !== false) {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  /* -------------------- Себет басқару -------------------- */

  function changeItemQty(itemId, delta) {
    if (!state.itemsById[itemId]) return;
    const current = state.cart[itemId] || 0;
    const next = current + delta;

    if (next <= 0) {
      delete state.cart[itemId];
    } else if (next > 30) {
      showToast("Бір тағамнан ең көбі 30 дана қосуға болады");
      return;
    } else {
      state.cart[itemId] = next;
    }

    saveCart();
    haptic("light");
    renderMenu();
    renderPrices();
    if (state.activeSection === "cart") {
      renderCart();
    }
    updateCartIndicators();
  }

  function clearCart() {
    state.cart = {};
    saveCart();
    haptic("medium");
    renderMenu();
    renderPrices();
    renderCart();
    updateCartIndicators();
    showToast("Себет тазартылды");
  }

  function updateCartIndicators() {
    const stats = getCartStats();
    const badge = document.getElementById("nav-cart-badge");
    if (stats.count > 0) {
      badge.textContent = String(stats.count);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
    updateFloatingCartBar();
  }

  function updateFloatingCartBar() {
    const stats = getCartStats();
    const bar = document.getElementById("floating-cart-bar");
    const showBar =
      stats.count > 0 &&
      (state.activeSection === "menu" || state.activeSection === "prices");

    if (showBar) {
      document.getElementById("floating-cart-count").textContent = String(stats.count);
      document.getElementById("floating-cart-total").textContent = formatTenge(stats.subtotal);
      bar.classList.remove("hidden");
    } else {
      bar.classList.add("hidden");
    }
  }

  function renderStepperHtml(itemId) {
    const qty = state.cart[itemId] || 0;
    if (qty <= 0) {
      return `<button type="button" class="btn-add" data-add-id="${escapeHtml(itemId)}">+ Қосу</button>`;
    }
    return `
      <div class="qty-stepper">
        <button type="button" class="qty-btn minus" data-dec-id="${escapeHtml(itemId)}" aria-label="Азайту">−</button>
        <span class="qty-value">${qty}</span>
        <button type="button" class="qty-btn plus" data-inc-id="${escapeHtml(itemId)}" aria-label="Көбейту">+</button>
      </div>
    `;
  }

  /* -------------------- Рендер: Мәзір -------------------- */

  function renderCategories() {
    const wrap = document.getElementById("category-tabs");
    const allPill = `
      <button type="button" class="category-pill ${state.activeCategory === "all" ? "active" : ""}" data-category="all">
        <span>🍽️</span><span>Барлығы</span>
      </button>
    `;
    const rest = state.categories
      .map(
        (cat) => `
        <button type="button" class="category-pill ${state.activeCategory === cat.id ? "active" : ""}" data-category="${escapeHtml(cat.id)}">
          <span>${escapeHtml(cat.icon || "🥪")}</span>
          <span>${escapeHtml(cat.name)}</span>
        </button>
      `
      )
      .join("");
    wrap.innerHTML = allPill + rest;
  }

  function renderMenu() {
    const grid = document.getElementById("menu-grid");
    const q = state.searchQuery.trim().toLowerCase();

    const filtered = state.items.filter((item) => {
      const catMatch = state.activeCategory === "all" || item.category === state.activeCategory;
      if (!catMatch) return false;
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        (item.ingredients || "").toLowerCase().includes(q)
      );
    });

    if (filtered.length === 0) {
      grid.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">🔍</div>
          <h3>Тағам табылмады</h3>
          <p>Іздеу сөзін өзгертіп көріңіз немесе «Барлығы» санатын таңдаңыз.</p>
        </div>
      `;
      return;
    }

    grid.innerHTML = filtered
      .map((item) => {
        const badgeHtml = item.badge
          ? `<span class="item-badge">${escapeHtml(item.badge)}</span>`
          : "";
        const weightHtml = item.weight
          ? `<span class="item-weight">${escapeHtml(item.weight)}</span>`
          : "";

        return `
          <article class="menu-card">
            <div class="menu-card-media">
              <img src="${escapeHtml(item.image)}" alt="${escapeHtml(item.name)}" loading="lazy" />
              ${badgeHtml}
              ${weightHtml}
            </div>
            <div class="menu-card-body">
              <h3 class="menu-card-title">${escapeHtml(item.name)}</h3>
              <p class="menu-card-ingredients">${escapeHtml(item.ingredients)}</p>
              <div class="menu-card-footer">
                <span class="menu-card-price">${formatTenge(item.price)}</span>
                ${renderStepperHtml(item.id)}
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  /* -------------------- Рендер: Бағалар -------------------- */

  function renderPrices() {
    const rulesCard = document.getElementById("delivery-rules-card");
    const deliveryFee = Number(state.cafe.delivery_fee || 0);
    const freeFrom = Number(state.cafe.free_delivery_from || 0);
    const minOrder = Number(state.cafe.min_order_amount || 0);

    rulesCard.innerHTML = `
      <div><strong>🛵 Жеткізу бағасы:</strong> ${formatTenge(deliveryFee)}</div>
      <div><strong>🎁 Тегін жеткізу:</strong> ${formatTenge(freeFrom)} бастап</div>
      <div><strong>🧾 Ең төменгі тапсырыс:</strong> ${formatTenge(minOrder)}</div>
    `;

    const container = document.getElementById("prices-list");
    const blocks = state.categories
      .map((cat) => {
        const catItems = state.items.filter((it) => it.category === cat.id);
        if (!catItems.length) return "";
        const rows = catItems
          .map(
            (item) => `
            <div class="price-row">
              <div class="price-row-info">
                <div class="price-row-name">${escapeHtml(item.name)}</div>
                <div class="price-row-meta">${escapeHtml(item.weight || "")}</div>
              </div>
              <div class="price-row-right">
                <span class="price-row-amount">${formatTenge(item.price)}</span>
                ${renderStepperHtml(item.id)}
              </div>
            </div>
          `
          )
          .join("");

        return `
          <div class="price-category-card">
            <div class="price-category-head">${escapeHtml(cat.icon || "")} ${escapeHtml(cat.name)}</div>
            ${rows}
          </div>
        `;
      })
      .join("");

    container.innerHTML = blocks;
  }

  /* -------------------- Рендер: Себет -------------------- */

  function renderCart() {
    const stats = getCartStats();
    const emptyEl = document.getElementById("cart-empty");
    const filledEl = document.getElementById("cart-filled");
    const clearBtn = document.getElementById("btn-clear-cart");
    const successEl = document.getElementById("order-success");

    if (!successEl.classList.contains("hidden")) {
      emptyEl.classList.add("hidden");
      filledEl.classList.add("hidden");
      clearBtn.classList.add("hidden");
      return;
    }

    if (stats.count === 0) {
      emptyEl.classList.remove("hidden");
      filledEl.classList.add("hidden");
      clearBtn.classList.add("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    filledEl.classList.remove("hidden");
    clearBtn.classList.remove("hidden");

    const progressEl = document.getElementById("free-delivery-progress");
    if (stats.freeFrom > 0) {
      const remaining = Math.max(0, stats.freeFrom - stats.subtotal);
      const pct = Math.min(100, Math.round((stats.subtotal / stats.freeFrom) * 100));
      progressEl.innerHTML =
        remaining === 0
          ? `<div class="progress-text">🎉 Құттықтаймыз! Сізге тегін жеткізу қосылды!</div>
             <div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>`
          : `<div class="progress-text">🛵 Тегін жеткізуге тағы <strong>${formatTenge(remaining)}</strong> қалды</div>
             <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>`;
      progressEl.classList.remove("hidden");
    } else {
      progressEl.classList.add("hidden");
    }

    document.getElementById("cart-items").innerHTML = stats.list
      .map(
        ({ item, qty, lineTotal }) => `
        <div class="cart-item">
          <img class="cart-item-img" src="${escapeHtml(item.image)}" alt="${escapeHtml(item.name)}" />
          <div class="cart-item-body">
            <div class="cart-item-title">${escapeHtml(item.name)}</div>
            <div class="cart-item-unit">${formatTenge(item.price)} × ${qty}</div>
            <div class="cart-item-bottom">
              <strong class="cart-item-total">${formatTenge(lineTotal)}</strong>
              ${renderStepperHtml(item.id)}
            </div>
          </div>
        </div>
      `
      )
      .join("");

    document.getElementById("summary-subtotal").textContent = formatTenge(stats.subtotal);
    document.getElementById("summary-delivery").textContent =
      stats.deliveryFee === 0 ? "Тегін 🎉" : formatTenge(stats.deliveryFee);
    document.getElementById("summary-total").textContent = formatTenge(stats.total);
    document.getElementById("btn-submit-total").textContent = formatTenge(stats.total);

    const minWarn = document.getElementById("min-order-warning");
    const submitBtn = document.getElementById("btn-submit-order");
    if (stats.minOrder > 0 && stats.subtotal < stats.minOrder) {
      minWarn.textContent = `Ең төменгі тапсырыс сомасы — ${formatTenge(stats.minOrder)}. Тағы ${formatTenge(stats.minOrder - stats.subtotal)} қосыңыз.`;
      minWarn.classList.remove("hidden");
      submitBtn.disabled = true;
    } else {
      minWarn.classList.add("hidden");
      submitBtn.disabled = state.submitting;
    }
  }

  /* -------------------- Рендер: Мекенжай мен Байланыс -------------------- */

  function renderCafeInfo() {
    const c = state.cafe;
    document.getElementById("cafe-name").textContent = c.name || "SnackHub Aktau";
    document.getElementById("cafe-subtitle").textContent = `${c.city || "Ақтау"} • ${c.work_hours || ""}`;

    const freeText = c.free_delivery_from
      ? `${formatTenge(c.free_delivery_from)} бастап тегін жеткізу`
      : "Жылдам жеткізу";
    document.getElementById("hero-delivery-text").textContent = `${freeText} • ${c.delivery_time || "25–40 минут"}`;

    const mapActions = [];
    if (c.map_2gis_url) {
      mapActions.push(`
        <a class="contact-btn primary" href="${escapeHtml(c.map_2gis_url)}" target="_blank" rel="noopener">
          <span>🗺️ 2GIS картасынан ашу</span><span>↗</span>
        </a>
      `);
    }
    if (c.map_google_url) {
      mapActions.push(`
        <a class="contact-btn yellow" href="${escapeHtml(c.map_google_url)}" target="_blank" rel="noopener">
          <span>🌍 Google Maps арқылы ашу</span><span>↗</span>
        </a>
      `);
    }

    document.getElementById("address-card").innerHTML = `
      <div class="info-hero">
        <div class="info-hero-icon">📍</div>
        <div>
          <h2>Біздің мекенжай</h2>
          <p>${escapeHtml(c.slogan || "")}</p>
        </div>
      </div>
      <div class="detail-list">
        <div class="detail-item">
          <div class="detail-label">Мекенжай</div>
          <div class="detail-value">${escapeHtml(c.address || "")}</div>
        </div>
        ${
          c.landmark
            ? `<div class="detail-item">
                 <div class="detail-label">Бағдар</div>
                 <div class="detail-value">${escapeHtml(c.landmark)}</div>
               </div>`
            : ""
        }
        <div class="detail-item">
          <div class="detail-label">Жұмыс уақыты</div>
          <div class="detail-value">${escapeHtml(c.work_hours || "")}</div>
        </div>
        <div class="detail-item">
          <div class="detail-label">Жеткізу аймағы мен уақыты</div>
          <div class="detail-value">${escapeHtml(c.delivery_zone || "")} (${escapeHtml(c.delivery_time || "")})</div>
        </div>
      </div>
      ${mapActions.length ? `<div class="contact-actions">${mapActions.join("")}</div>` : ""}
    `;

    const contactActions = [];
    if (c.phone_raw || c.phone) {
      contactActions.push(`
        <a class="contact-btn primary" href="tel:${escapeHtml(c.phone_raw || c.phone)}">
          <span>📞 Қоңырау шалу (${escapeHtml(c.phone || c.phone_raw)})</span><span>→</span>
        </a>
      `);
    }
    if (c.whatsapp) {
      contactActions.push(`
        <a class="contact-btn yellow" href="${escapeHtml(c.whatsapp)}" target="_blank" rel="noopener">
          <span>💬 WhatsApp-қа жазу</span><span>↗</span>
        </a>
      `);
    }
    if (c.instagram) {
      contactActions.push(`
        <a class="contact-btn" href="${escapeHtml(c.instagram)}" target="_blank" rel="noopener">
          <span>📸 Instagram парақшамыз</span><span>↗</span>
        </a>
      `);
    }
    if (c.telegram_support) {
      contactActions.push(`
        <a class="contact-btn" href="${escapeHtml(c.telegram_support)}" target="_blank" rel="noopener">
          <span>✈️ Telegram қолдау (${escapeHtml(c.telegram_handle || "")})</span><span>↗</span>
        </a>
      `);
    }

    document.getElementById("contact-card").innerHTML = `
      <div class="info-hero">
        <div class="info-hero-icon">📞</div>
        <div>
          <h2>Бізбен байланысу</h2>
          <p>Сұрақтарыңыз немесе ұсыныстарыңыз болса хабарласыңыз</p>
        </div>
      </div>
      <div class="detail-list">
        <div class="detail-item">
          <div class="detail-label">Телефон нөмірі</div>
          <div class="detail-value">${escapeHtml(c.phone || "")}</div>
        </div>
        <div class="detail-item">
          <div class="detail-label">Жұмыс кестесі</div>
          <div class="detail-value">${escapeHtml(c.work_hours || "")}</div>
        </div>
        ${
          c.instagram_handle
            ? `<div class="detail-item">
                 <div class="detail-label">Instagram</div>
                 <div class="detail-value">${escapeHtml(c.instagram_handle)}</div>
               </div>`
            : ""
        }
      </div>
      ${contactActions.length ? `<div class="contact-actions">${contactActions.join("")}</div>` : ""}
    `;
  }

  /* -------------------- Рендер: Менің тапсырыстарым -------------------- */

  function renderOrderTimeline(status) {
    if (status === "cancelled") return "";
    const steps = [
      { key: "accepted", label: "Қабылданды" },
      { key: "preparing", label: "Дайындалу" },
      { key: "delivering", label: "Жеткізілу" },
      { key: "completed", label: "Аяқталды" },
    ];
    const rankMap = { new: 0, accepted: 1, preparing: 2, delivering: 3, completed: 4 };
    const rank = rankMap[status] || 0;

    return `
      <div class="order-timeline">
        ${steps
          .map(
            (s, idx) => `
          <div class="timeline-step ${rank >= idx + 1 ? "done" : ""}">
            <div class="timeline-bar"></div>
            <span>${s.label}</span>
          </div>
        `
          )
          .join("")}
      </div>
    `;
  }

  function renderMyOrders() {
    const container = document.getElementById("orders-container");

    if (!getInitData()) {
      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">🔒</div>
          <h3>Telegram арқылы ашыңыз</h3>
          <p>Жеке тапсырыстарыңызды көру үшін Mini App-ты Telegram ботының ішінен ашу қажет.</p>
        </div>
      `;
      return;
    }

    if (!state.orders.length) {
      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📦</div>
          <h3>Тапсырыстар әлі жоқ</h3>
          <p>Алғашқы сэндвичіңізге тапсырыс беріп көріңіз!</p>
          <button type="button" class="btn btn-primary" data-goto="menu">Мәзірге өту</button>
        </div>
      `;
      return;
    }

    container.innerHTML = state.orders
      .map((order) => {
        const itemsHtml = order.items
          .map(
            (it) => `
            <li>
              <span>${escapeHtml(it.name)} × ${it.quantity}</span>
              <strong>${formatTenge(it.line_total)}</strong>
            </li>
          `
          )
          .join("");

        return `
          <article class="order-card">
            <div class="order-head">
              <div>
                <div class="order-num">#${escapeHtml(order.order_number)}</div>
                <div class="order-date">${escapeHtml(order.created_at)}</div>
              </div>
              <span class="status-badge status-${escapeHtml(order.status)}">
                ${escapeHtml(order.status_emoji)} ${escapeHtml(order.status_label)}
              </span>
            </div>
            ${renderOrderTimeline(order.status)}
            <ul class="order-items-list">${itemsHtml}</ul>
            <div class="order-address-line">📍 ${escapeHtml(order.address)}</div>
            <div class="order-foot">
              <span class="order-total-val">${formatTenge(order.total_amount)}</span>
              <button type="button" class="btn-outline-sm" data-reorder-id="${order.id}">
                🔁 Қайта тапсырыс беру
              </button>
            </div>
          </article>
        `;
      })
      .join("");
  }

  async function loadMyOrders() {
    const container = document.getElementById("orders-container");
    const initData = getInitData();
    if (!initData) {
      renderMyOrders();
      return;
    }

    container.innerHTML = `<div class="loading-box">Тапсырыстар жүктелуде...</div>`;
    try {
      const resp = await fetch("/api/orders/my", {
        headers: { "X-Telegram-Init-Data": initData },
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || "Тапсырыстарды жүктеу мүмкін болмады.");
      }
      state.orders = data.orders || [];
      state.ordersLoaded = true;
      renderMyOrders();
    } catch (err) {
      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">⚠️</div>
          <h3>Қате орын алды</h3>
          <p>${escapeHtml(err.message || "Сервермен байланыс үзілді.")}</p>
          <button type="button" class="btn btn-primary" id="btn-retry-orders">Қайта көру</button>
        </div>
      `;
    }
  }

  /* -------------------- Форма валидациясы және жіберу -------------------- */

  function formatPhoneInput(raw) {
    let digits = (raw || "").replace(/\D/g, "");
    if (!digits) return "";
    if (digits.startsWith("8")) {
      digits = "7" + digits.slice(1);
    } else if (!digits.startsWith("7")) {
      digits = "7" + digits;
    }
    digits = digits.slice(0, 11);

    let out = "+7";
    if (digits.length > 1) out += " (" + digits.slice(1, 4);
    if (digits.length >= 4) out += ")";
    if (digits.length > 4) out += " " + digits.slice(4, 7);
    if (digits.length > 7) out += "-" + digits.slice(7, 9);
    if (digits.length > 9) out += "-" + digits.slice(9, 11);
    return out;
  }

  function setFieldError(inputId, errorId, message) {
    const input = document.getElementById(inputId);
    const err = document.getElementById(errorId);
    err.textContent = message || "";
    input.classList.toggle("invalid", Boolean(message));
  }

  function validateCheckoutForm() {
    const nameVal = document.getElementById("input-name").value.trim();
    const phoneVal = document.getElementById("input-phone").value.trim();
    const addressVal = document.getElementById("input-address").value.trim();
    const commentVal = document.getElementById("input-comment").value.trim();

    let valid = true;

    const letterMatches = nameVal.match(/[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]/g) || [];
    if (nameVal.length < 2 || letterMatches.length < 2) {
      setFieldError("input-name", "error-name", "Аты-жөніңізді дұрыс енгізіңіз (кемінде 2 әріп).");
      valid = false;
    } else {
      setFieldError("input-name", "error-name", "");
    }

    const phoneDigits = phoneVal.replace(/\D/g, "");
    const normalizedDigits =
      phoneDigits.length === 11 && phoneDigits.startsWith("8")
        ? "7" + phoneDigits.slice(1)
        : phoneDigits;
    if (normalizedDigits.length !== 11 || !normalizedDigits.startsWith("77")) {
      setFieldError("input-phone", "error-phone", "Қазақстан нөмірін толық енгізіңіз (+7 7XX XXX-XX-XX).");
      valid = false;
    } else {
      setFieldError("input-phone", "error-phone", "");
    }

    if (addressVal.length < 5) {
      setFieldError("input-address", "error-address", "Жеткізу мекенжайын толық жазыңыз (шағынаудан, үй, пәтер).");
      valid = false;
    } else {
      setFieldError("input-address", "error-address", "");
    }

    if (commentVal.length > 300) {
      setFieldError("input-comment", "error-comment", "Түсініктеме 300 таңбадан аспауы керек.");
      valid = false;
    } else {
      setFieldError("input-comment", "error-comment", "");
    }

    return {
      valid,
      payload: {
        customer_name: nameVal,
        phone: phoneVal,
        address: addressVal,
        comment: commentVal,
      },
    };
  }

  async function handleCheckoutSubmit(event) {
    event.preventDefault();
    if (state.submitting) return;

    const globalErr = document.getElementById("checkout-global-error");
    globalErr.classList.add("hidden");

    const initData = getInitData();
    if (!initData) {
      globalErr.textContent =
        "Тапсырыс беру үшін Mini App-ты Telegram боты арқылы ашыңыз.";
      globalErr.classList.remove("hidden");
      haptic("error");
      return;
    }

    const stats = getCartStats();
    if (stats.count === 0) {
      showToast("Себет бос!");
      return;
    }

    const check = validateCheckoutForm();
    if (!check.valid) {
      haptic("error");
      return;
    }

    saveProfile({
      customer_name: check.payload.customer_name,
      phone: check.payload.phone,
      address: check.payload.address,
    });

    const itemsPayload = stats.list.map(({ item, qty }) => ({
      id: item.id,
      qty,
    }));

    state.submitting = true;
    const submitBtn = document.getElementById("btn-submit-order");
    const prevHtml = submitBtn.innerHTML;
    submitBtn.disabled = true;
    submitBtn.textContent = "Тапсырыс жіберілуде...";

    try {
      const resp = await fetch("/api/orders", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Telegram-Init-Data": initData,
        },
        body: JSON.stringify({
          ...check.payload,
          items: itemsPayload,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || "Тапсырысты рәсімдеу кезінде қате шықты.");
      }

      const order = data.order;
      state.cart = {};
      saveCart();
      renderMenu();
      renderPrices();
      updateCartIndicators();
      haptic("success");

      document.getElementById("cart-filled").classList.add("hidden");
      document.getElementById("btn-clear-cart").classList.add("hidden");
      document.getElementById("success-number").textContent = `#${order.order_number}`;
      document.getElementById("success-summary").innerHTML = `
        <div><strong>Құрамы:</strong> ${order.items.map((i) => `${escapeHtml(i.name)} × ${i.quantity}`).join(", ")}</div>
        <div style="margin-top:6px"><strong>Жалпы сома:</strong> ${formatTenge(order.total_amount)}</div>
        <div style="margin-top:4px"><strong>Мекенжай:</strong> ${escapeHtml(order.address)}</div>
      `;
      document.getElementById("order-success").classList.remove("hidden");
      document.getElementById("input-comment").value = "";
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      haptic("error");
      globalErr.textContent = err.message || "Сервермен байланыс орнату мүмкін болмады.";
      globalErr.classList.remove("hidden");
    } finally {
      state.submitting = false;
      submitBtn.innerHTML = prevHtml;
      renderCart();
    }
  }

  function prefillCustomerForm() {
    const saved = loadProfile();
    const tgUser = tg && tg.initDataUnsafe ? tg.initDataUnsafe.user : null;

    const nameInput = document.getElementById("input-name");
    const phoneInput = document.getElementById("input-phone");
    const addressInput = document.getElementById("input-address");

    if (saved.customer_name) {
      nameInput.value = saved.customer_name;
    } else if (tgUser) {
      nameInput.value = [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ").trim();
    }

    if (saved.phone) phoneInput.value = saved.phone;
    if (saved.address) addressInput.value = saved.address;
  }

  /* -------------------- Диспетчер панелі (Әкімші) -------------------- */

  const ADMIN_FILTERS = [
    { key: "active", label: "🔥 Белсенді" },
    { key: "new", label: "🆕 Жаңа" },
    { key: "accepted", label: "✅ Қабылданды" },
    { key: "preparing", label: "👨‍🍳 Дайындалуда" },
    { key: "delivering", label: "🛵 Жеткізілуде" },
    { key: "completed", label: "🎉 Аяқталды" },
    { key: "cancelled", label: "❌ Бас тартылды" },
    { key: "all", label: "📋 Барлығы" },
  ];

  const NEXT_STAGE_MAP = {
    new: { status: "accepted", label: "✅ Тапсырысты қабылдау", cls: "step-accepted" },
    accepted: { status: "preparing", label: "👨‍🍳 Дайындауға жіберу", cls: "step-preparing" },
    preparing: { status: "delivering", label: "🛵 Жеткізуге (доставкаға) жіберу", cls: "step-delivering" },
    delivering: { status: "completed", label: "🎉 Аяқталды (Жеткізілді)", cls: "step-completed" },
  };

  const ADMIN_STATUS_BUTTONS = [
    { code: "accepted", label: "✅ Қабылдау" },
    { code: "preparing", label: "👨‍🍳 Дайындау" },
    { code: "delivering", label: "🛵 Жеткізу" },
    { code: "completed", label: "🎉 Аяқталды" },
    { code: "cancelled", label: "❌ Бас тарту", danger: true },
  ];

  function updateAdminTopBadge() {
    const badge = document.getElementById("top-admin-badge");
    const newCount = Number(state.adminCounts.new || 0);
    if (newCount > 0) {
      badge.textContent = String(newCount);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  function startAdminAutoRefresh() {
    stopAdminAutoRefresh();
    state.adminRefreshTimer = setInterval(() => {
      if (state.activeSection !== "admin" || !state.isAdmin) return;
      const activeEl = document.activeElement;
      if (activeEl && activeEl.classList && activeEl.classList.contains("dispatch-note-input")) {
        return;
      }
      loadAdminOrders(true);
    }, 10000);
  }

  function stopAdminAutoRefresh() {
    if (state.adminRefreshTimer) {
      clearInterval(state.adminRefreshTimer);
      state.adminRefreshTimer = null;
    }
  }

  function renderAdminDashboard() {
    const c = state.adminCounts || {};
    const t = state.adminToday || {};

    document.getElementById("admin-kpi-grid").innerHTML = `
      <div class="kpi-card ${c.new > 0 ? "kpi-alert" : ""}">
        <div class="kpi-label">🆕 Жаңа тапсырыс</div>
        <div class="kpi-value">${c.new || 0}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">🔥 Белсенді кезек</div>
        <div class="kpi-value">${c.active || 0}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">🎉 Бүгін аяқталды</div>
        <div class="kpi-value">${t.completed_orders || 0}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">💰 Бүгінгі түсім</div>
        <div class="kpi-value">${formatTenge(t.revenue || 0)}</div>
      </div>
    `;

    document.getElementById("admin-filter-tabs").innerHTML = ADMIN_FILTERS.map(
      (f) => `
      <button type="button" class="category-pill ${state.adminFilter === f.key ? "active" : ""}" data-admin-filter="${f.key}">
        <span>${f.label}</span>
        <span>(${c[f.key] || 0})</span>
      </button>
    `
    ).join("");

    const listEl = document.getElementById("admin-orders-list");
    if (!state.adminOrders.length) {
      listEl.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📭</div>
          <h3>Бұл бөлімде тапсырыс жоқ</h3>
          <p>Жаңа тапсырыстар түскенде осында автоматты түрде шығады.</p>
        </div>
      `;
      return;
    }

    listEl.innerHTML = state.adminOrders
      .map((order) => {
        const phoneDigits = (order.phone || "").replace(/\D/g, "");
        const waDigits =
          phoneDigits.length === 11 && phoneDigits.startsWith("8")
            ? "7" + phoneDigits.slice(1)
            : phoneDigits;
        const busy = state.adminUpdatingId === order.id;

        const itemsHtml = order.items
          .map(
            (it) => `
            <li>
              <span>${escapeHtml(it.name)} × ${it.quantity}</span>
              <strong>${formatTenge(it.line_total)}</strong>
            </li>
          `
          )
          .join("");

        const nextStage = NEXT_STAGE_MAP[order.status];
        const nextBtnHtml = nextStage
          ? `<button type="button" class="dispatch-next-btn ${nextStage.cls}" data-dispatch-id="${order.id}" data-dispatch-status="${nextStage.status}" ${busy ? "disabled" : ""}>
               ${busy ? "Жаңартылуда..." : nextStage.label}
             </button>`
          : "";

        const statusBtnsHtml = ADMIN_STATUS_BUTTONS.map((btn) => {
          const isCur = order.status === btn.code;
          const cls = `dispatch-st-btn ${isCur ? "current" : ""} ${btn.danger ? "danger" : ""}`;
          return `
            <button type="button" class="${cls}" data-dispatch-id="${order.id}" data-dispatch-status="${btn.code}" ${busy ? "disabled" : ""}>
              ${btn.label}
            </button>
          `;
        }).join("");

        const tgHandle = order.username ? ` (@${escapeHtml(order.username)})` : "";

        return `
          <article class="dispatch-card st-${escapeHtml(order.status)}">
            <div class="dispatch-top">
              <div>
                <div class="dispatch-order-id">#${escapeHtml(order.order_number)}</div>
                <div class="dispatch-time">🕒 ${escapeHtml(order.created_at)}</div>
              </div>
              <span class="status-badge status-${escapeHtml(order.status)}">
                ${escapeHtml(order.status_emoji)} ${escapeHtml(order.status_label)}
              </span>
            </div>

            <div class="dispatch-customer-box">
              <div><strong>👤 ${escapeHtml(order.customer_name)}</strong>${tgHandle}</div>
              <div>📍 ${escapeHtml(order.address)}</div>
              <div class="dispatch-contact-row">
                <a class="dispatch-call-chip" href="tel:+${escapeHtml(waDigits)}">📞 ${escapeHtml(order.phone)}</a>
                ${waDigits ? `<a class="dispatch-call-chip wa" href="https://wa.me/${escapeHtml(waDigits)}" target="_blank" rel="noopener">💬 WhatsApp</a>` : ""}
              </div>
              ${order.comment ? `<div class="dispatch-comment">💬 Клиент: ${escapeHtml(order.comment)}</div>` : ""}
            </div>

            <ul class="order-items-list">
              ${itemsHtml}
              <li>
                <span>🛵 Жеткізу</span>
                <strong>${order.delivery_fee === 0 ? "Тегін" : formatTenge(order.delivery_fee)}</strong>
              </li>
              <li>
                <strong>💰 Жалпы сома</strong>
                <strong style="color:var(--red)">${formatTenge(order.total_amount)}</strong>
              </li>
            </ul>

            <div class="dispatch-note-row">
              <input
                type="text"
                class="dispatch-note-input"
                id="note-input-${order.id}"
                maxlength="200"
                value="${escapeHtml(order.dispatcher_note || "")}"
                placeholder="Диспетчер/курьер ескертпесі (мыс: 20 мин ішінде жетеді)..."
              />
            </div>

            ${nextBtnHtml}

            <div class="dispatch-status-grid">
              ${statusBtnsHtml}
            </div>
          </article>
        `;
      })
      .join("");
  }

  async function loadAdminOrders(silent) {
    const initData = getInitData();
    if (!initData || !state.isAdmin) return;

    const listEl = document.getElementById("admin-orders-list");
    if (!silent) {
      listEl.innerHTML = `<div class="loading-box">Тапсырыстар жүктелуде...</div>`;
    }

    try {
      const resp = await fetch(
        `/api/admin/orders?status=${encodeURIComponent(state.adminFilter)}&limit=50`,
        { headers: { "X-Telegram-Init-Data": initData } }
      );
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || "Диспетчер деректерін жүктеу сәтсіз аяқталды.");
      }

      const prevNew = state.adminLastNewCount;
      const currNew = Number((data.counts && data.counts.new) || 0);
      if (silent && prevNew !== null && currNew > prevNew) {
        haptic("warning");
        showToast(`🆕 Жаңа тапсырыс түсті! (${currNew})`);
      }
      state.adminLastNewCount = currNew;

      state.adminOrders = data.orders || [];
      state.adminCounts = data.counts || state.adminCounts;
      state.adminToday = data.today || state.adminToday;
      updateAdminTopBadge();
      if (state.activeSection === "admin") {
        renderAdminDashboard();
      }
    } catch (err) {
      if (!silent && state.activeSection === "admin") {
        listEl.innerHTML = `
          <div class="empty-state">
            <div class="empty-icon">⚠️</div>
            <h3>Қате орын алды</h3>
            <p>${escapeHtml(err.message || "Сервермен байланыс үзілді.")}</p>
          </div>
        `;
      }
    }
  }

  async function updateAdminOrderStatus(orderId, newStatus) {
    const initData = getInitData();
    if (!initData || !state.isAdmin || state.adminUpdatingId) return;

    if (newStatus === "cancelled") {
      const ok = window.confirm("Бұл тапсырыстан бас тартуды растайсыз ба? Клиентке хабарлама жіберіледі.");
      if (!ok) return;
    }

    const noteInput = document.getElementById(`note-input-${orderId}`);
    const dispatcherNote = noteInput ? noteInput.value.trim() : "";

    state.adminUpdatingId = orderId;
    renderAdminDashboard();

    try {
      const resp = await fetch(`/api/admin/orders/${orderId}/status`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Telegram-Init-Data": initData,
        },
        body: JSON.stringify({
          status: newStatus,
          dispatcher_note: dispatcherNote,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || "Статусты өзгерту сәтсіз аяқталды.");
      }

      state.adminCounts = data.counts || state.adminCounts;
      state.adminToday = data.today || state.adminToday;
      updateAdminTopBadge();
      haptic("success");
      showToast(
        `#${data.order.order_number} → ${data.order.status_emoji} ${data.order.status_label}${data.notified ? " • Клиентке хабарланды" : ""}`
      );
      await loadAdminOrders(true);
    } catch (err) {
      haptic("error");
      showToast(err.message || "Қате орын алды");
    } finally {
      state.adminUpdatingId = null;
      if (state.activeSection === "admin") {
        renderAdminDashboard();
      }
    }
  }

  async function checkMeAndRole() {
    const initData = getInitData();
    if (!initData) return;
    try {
      const resp = await fetch("/api/me", {
        headers: { "X-Telegram-Init-Data": initData },
      });
      const data = await resp.json();
      if (resp.ok && data.ok && data.is_admin) {
        state.isAdmin = true;
        document.getElementById("btn-top-admin").classList.remove("hidden");
        document.getElementById("btn-top-orders").classList.add("hidden");
        loadAdminOrders(true);
      }
    } catch (_) {}
  }

  /* -------------------- Оқиғаларды байлау -------------------- */

  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("light");
        navigateTo(btn.getAttribute("data-nav"));
      });
    });

    document.getElementById("btn-top-admin").addEventListener("click", () => {
      haptic("light");
      navigateTo("admin");
    });

    document.getElementById("btn-top-orders").addEventListener("click", () => {
      haptic("light");
      navigateTo("orders");
    });

    document.getElementById("btn-refresh-admin").addEventListener("click", () => {
      haptic("light");
      loadAdminOrders(false);
    });

    document.getElementById("btn-floating-cart").addEventListener("click", () => {
      haptic("light");
      navigateTo("cart");
    });

    document.getElementById("btn-clear-cart").addEventListener("click", clearCart);
    document.getElementById("btn-refresh-orders").addEventListener("click", () => {
      haptic("light");
      loadMyOrders();
    });

    const searchInput = document.getElementById("menu-search");
    const searchClear = document.getElementById("search-clear");
    searchInput.addEventListener("input", () => {
      state.searchQuery = searchInput.value;
      searchClear.classList.toggle("hidden", !searchInput.value);
      renderMenu();
    });
    searchClear.addEventListener("click", () => {
      searchInput.value = "";
      state.searchQuery = "";
      searchClear.classList.add("hidden");
      renderMenu();
    });

    document.getElementById("input-phone").addEventListener("input", (e) => {
      e.target.value = formatPhoneInput(e.target.value);
      setFieldError("input-phone", "error-phone", "");
    });

    document.getElementById("input-name").addEventListener("input", () => {
      setFieldError("input-name", "error-name", "");
    });

    document.getElementById("input-address").addEventListener("input", () => {
      setFieldError("input-address", "error-address", "");
    });

    document.getElementById("checkout-form").addEventListener("submit", handleCheckoutSubmit);

    /* Делегация: санаттар, себет +/-, бөлімге өту, қайта тапсырыс беру */
    document.addEventListener("click", (event) => {
      const catBtn = event.target.closest("[data-category]");
      if (catBtn) {
        state.activeCategory = catBtn.getAttribute("data-category");
        haptic("light");
        renderCategories();
        renderMenu();
        return;
      }

      const addBtn = event.target.closest("[data-add-id]");
      if (addBtn) {
        changeItemQty(addBtn.getAttribute("data-add-id"), 1);
        showToast("Себетке қосылды 🥪");
        return;
      }

      const incBtn = event.target.closest("[data-inc-id]");
      if (incBtn) {
        changeItemQty(incBtn.getAttribute("data-inc-id"), 1);
        return;
      }

      const decBtn = event.target.closest("[data-dec-id]");
      if (decBtn) {
        changeItemQty(decBtn.getAttribute("data-dec-id"), -1);
        return;
      }

      const gotoBtn = event.target.closest("[data-goto]");
      if (gotoBtn) {
        haptic("light");
        navigateTo(gotoBtn.getAttribute("data-goto"));
        return;
      }

      const reorderBtn = event.target.closest("[data-reorder-id]");
      if (reorderBtn) {
        const orderId = Number(reorderBtn.getAttribute("data-reorder-id"));
        const order = state.orders.find((o) => o.id === orderId);
        if (order) {
          let added = 0;
          order.items.forEach((it) => {
            if (state.itemsById[it.item_id]) {
              state.cart[it.item_id] = Math.min(30, (state.cart[it.item_id] || 0) + it.quantity);
              added += it.quantity;
            }
          });
          if (added > 0) {
            saveCart();
            renderMenu();
            renderPrices();
            updateCartIndicators();
            haptic("success");
            showToast("Тағамдар себетке қосылды!");
            navigateTo("cart");
          } else {
            showToast("Бұл тағамдар қазір мәзірде жоқ.");
          }
        }
        return;
      }

      const adminFilterBtn = event.target.closest("[data-admin-filter]");
      if (adminFilterBtn) {
        state.adminFilter = adminFilterBtn.getAttribute("data-admin-filter");
        haptic("light");
        loadAdminOrders(false);
        return;
      }

      const dispatchBtn = event.target.closest("[data-dispatch-id]");
      if (dispatchBtn) {
        const oid = Number(dispatchBtn.getAttribute("data-dispatch-id"));
        const st = dispatchBtn.getAttribute("data-dispatch-status");
        if (oid && st) {
          updateAdminOrderStatus(oid, st);
        }
        return;
      }

      if (event.target.id === "btn-retry-orders") {
        loadMyOrders();
      }
    });
  }

  /* -------------------- Іске қосу -------------------- */

  async function init() {
    if (tg) {
      tg.ready();
      tg.expand();
      try {
        tg.setHeaderColor("#D61F26");
        tg.setBackgroundColor("#FFF9F3");
      } catch (_) {}
    }

    if (!getInitData()) {
      document.getElementById("tg-warning").classList.remove("hidden");
    }

    loadCart();
    prefillCustomerForm();
    bindEvents();

    const initialSection = getInitialSection();

    try {
      const resp = await fetch("/api/menu");
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || "Мәзірді жүктеу сәтсіз аяқталды.");
      }

      state.cafe = data.cafe || {};
      state.categories = data.categories || [];
      state.items = data.items || [];
      state.itemsById = {};
      state.items.forEach((item) => {
        state.itemsById[item.id] = item;
      });

      /* Мәзірден өшірілген тауарларды себеттен тазарту */
      let cartChanged = false;
      Object.keys(state.cart).forEach((id) => {
        if (!state.itemsById[id]) {
          delete state.cart[id];
          cartChanged = true;
        }
      });
      if (cartChanged) saveCart();

      renderCafeInfo();
      renderCategories();
      renderMenu();
      renderPrices();
      updateCartIndicators();
      await checkMeAndRole();
      navigateTo(initialSection, { scrollTop: false });
    } catch (err) {
      document.getElementById("menu-grid").innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">⚠️</div>
          <h3>Мәзір жүктелмеді</h3>
          <p>${escapeHtml(err.message || "Сервермен байланыс орнату мүмкін болмады.")}</p>
        </div>
      `;
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
