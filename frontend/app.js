const API_BASE =
  window.location.protocol === "file:" ? "http://localhost:8000" : "";

const WS_BASE =
  window.location.protocol === "file:"
    ? "ws://localhost:8000"
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}`;

const STATUS_FLOW = ["Pending", "Preparing", "Ready", "Completed"];

const state = {
  currency: "₹",
  orders: [],
  menu: [],
  activeStatus: "All",
  searchQuery: "",
  simSessionId: null,
};

// DOM Elements
const ordersGrid = document.getElementById("orders-grid");
const menuGrid = document.getElementById("menu-grid");
const wsStatusEl = document.getElementById("ws-status");
const wsStatusText = document.getElementById("ws-status-text");

// Init
document.addEventListener("DOMContentLoaded", () => {
  bindTabs();
  bindFilters();
  bindSimulator();
  loadHealth();
  loadOrders();
  loadStats();
  loadMenu();
  connectWebSocket();
});

function showToast(message) {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 3500);
}

async function loadHealth() {
  try {
    const res = await fetch(`${API_BASE}/api/health`);
    const data = await res.json();
    if (data.hotel_name) {
      document.getElementById("hotel-name").textContent = data.hotel_name;
    }
    if (data.currency_symbol) {
      state.currency = data.currency_symbol;
    }
    const integ = data.integrations || {};
    setPill("pill-gemini", "RapidRouter LLM", integ.rapidrouter);
    setPill("pill-sarvam", "Sarvam STT/TTS", integ.rapidrouter);
    setPill("pill-exotel", "Exotel", integ.exotel);
  } catch (err) {
    console.error("Health check failed:", err);
  }
}

function setPill(id, label, configured) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = configured ? `${label}: Ready` : `${label}: Not Set`;
  el.className = `pill ${configured ? "pill-ok" : "pill-warn"}`;
}

async function loadStats() {
  try {
    const res = await fetch(`${API_BASE}/api/orders/stats`);
    const s = await res.json();
    document.getElementById("stat-total").textContent = s.total ?? 0;
    document.getElementById("stat-pending").textContent = s.Pending ?? 0;
    document.getElementById("stat-kitchen").textContent = s.Preparing ?? 0;
    document.getElementById("stat-ready").textContent = s.Ready ?? 0;
    document.getElementById("stat-completed").textContent = s.Completed ?? 0;
    document.getElementById("stat-revenue").textContent = `${state.currency}${Number(s.revenue ?? 0).toFixed(0)}`;
  } catch (err) {
    console.error("Stats load failed:", err);
  }
}

async function loadOrders() {
  try {
    const params = new URLSearchParams();
    if (state.activeStatus !== "All") params.set("status", state.activeStatus);
    if (state.searchQuery.trim()) params.set("search", state.searchQuery.trim());
    const res = await fetch(`${API_BASE}/api/orders?${params.toString()}`);
    state.orders = await res.json();
    renderOrders();
  } catch (err) {
    ordersGrid.innerHTML = `<div class="empty-state">Unable to connect to backend API.</div>`;
  }
}

async function loadMenu() {
  try {
    const res = await fetch(`${API_BASE}/api/menu`);
    state.menu = await res.json();
    renderMenu();
  } catch (err) {
    menuGrid.innerHTML = `<div class="empty-state">Unable to load menu items.</div>`;
  }
}

function renderOrders() {
  if (!state.orders.length) {
    ordersGrid.innerHTML = `<div class="empty-state">No orders match the current filter.</div>`;
    return;
  }

  ordersGrid.innerHTML = state.orders.map((order) => {
    const timeStr = new Date(order.created_at).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });

    const itemsHtml = (order.items || [])
      .map(
        (item) => `
        <li>
          <span><span class="item-qty">${item.quantity}x</span>${escapeHtml(item.item_name)}</span>
          <span>${state.currency}${Number(item.total_price).toFixed(0)}</span>
        </li>`
      )
      .join("");

    const progressHtml = renderProgressBar(order.status);
    const actionsHtml = renderActionButtons(order);

    return `
      <article class="order-card" data-id="${order.id}">
        <div class="order-header">
          <div>
            <div class="order-number">${escapeHtml(order.order_number)}</div>
            <div class="order-meta">${timeStr} &bull; ${escapeHtml(order.source)}</div>
          </div>
          <span class="status-badge status-${order.status}">${order.status}</span>
        </div>

        ${progressHtml}

        <div class="customer-box">
          <div>
            <span>Customer</span>
            <strong>${escapeHtml(order.customer_name)}</strong>
          </div>
          <div>
            <span>Phone</span>
            <strong>${escapeHtml(order.customer_phone)}</strong>
          </div>
          <div>
            <span>Order Type</span>
            <strong>${escapeHtml(order.order_type)}</strong>
          </div>
          <div>
            <span>Location / Table</span>
            <strong>${escapeHtml(order.delivery_location)}</strong>
          </div>
        </div>

        <ul class="items-list">${itemsHtml}</ul>

        ${
          order.special_instructions
            ? `<div class="special-notes">Note: ${escapeHtml(order.special_instructions)}</div>`
            : ""
        }

        <div class="bill-row">
          <div class="bill-breakdown">
            Subtotal ${state.currency}${Number(order.subtotal).toFixed(0)} + Tax ${state.currency}${Number(order.tax_amount).toFixed(0)}
          </div>
          <div class="bill-total">${state.currency}${Number(order.total_amount).toFixed(2)}</div>
        </div>

        <div class="order-actions">
          ${actionsHtml}
          <select class="status-select" onchange="updateOrderStatus(${order.id}, this.value)">
            ${STATUS_FLOW
              .map(
                (st) =>
                  `<option value="${st}" ${st === order.status ? "selected" : ""}>${st}</option>`
              )
              .join("")}
          </select>
        </div>
      </article>
    `;
  }).join("");
}

function renderProgressBar(status) {
  if (status === "Rejected") {
    return `<div class="progress-track"><div class="progress-step rejected"></div></div>`;
  }
  const idx = STATUS_FLOW.indexOf(status);
  return `<div class="progress-track">${STATUS_FLOW.map((_, i) => {
    let cls = "progress-step";
    if (i < idx) cls += " done";
    else if (i === idx) cls += " active";
    return `<div class="${cls}"></div>`;
  }).join("")}</div>`;
}

function renderActionButtons(order) {
  switch (order.status) {
    case "Pending":
      return `<button class="btn btn-primary btn-sm" onclick="updateOrderStatus(${order.id}, 'Preparing')">Start Preparing</button>`;
    case "Preparing":
      return `<button class="btn btn-primary btn-sm" onclick="updateOrderStatus(${order.id}, 'Ready')">Mark Ready</button>`;
    case "Ready":
      return `<button class="btn btn-success btn-sm" onclick="updateOrderStatus(${order.id}, 'Completed')">Mark Completed</button>`;
    default:
      return "";
  }
}

async function updateOrderStatus(orderId, newStatus) {
  try {
    const res = await fetch(`${API_BASE}/api/orders/${orderId}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: newStatus }),
    });
    if (!res.ok) throw new Error("Failed to update status");
    showToast(`Order updated to ${newStatus}`);
    await Promise.all([loadOrders(), loadStats()]);
  } catch (err) {
    showToast("Error updating order status");
  }
}

function renderMenu() {
  if (!state.menu.length) {
    menuGrid.innerHTML = `<div class="empty-state">No menu items found.</div>`;
    return;
  }

  menuGrid.innerHTML = state.menu
    .map(
      (item) => `
    <div class="menu-card ${item.is_available ? "" : "unavailable"}">
      <div class="menu-card-top">
        <div>
          <strong>${escapeHtml(item.name)}</strong>
          <div><span class="menu-tag">${escapeHtml(item.category)} &bull; ${escapeHtml(item.dietary_tag)}</span></div>
        </div>
        <div class="menu-price">${state.currency}${Number(item.price).toFixed(0)}</div>
      </div>
      <p class="menu-desc">${escapeHtml(item.description)}</p>
      ${
        item.alternatives
          ? `<div class="menu-alt">Alternatives: ${escapeHtml(item.alternatives)}</div>`
          : ""
      }
      <div class="menu-footer">
        <span>${item.is_available ? "Available" : "Out of Stock"}</span>
        <button
          class="btn btn-sm ${item.is_available ? "btn-secondary" : "btn-success"}"
          onclick="toggleMenuAvailability(${item.id}, ${!item.is_available})"
        >
          ${item.is_available ? "Mark Unavailable" : "Mark Available"}
        </button>
      </div>
    </div>
  `
    )
    .join("");
}

async function toggleMenuAvailability(itemId, isAvailable) {
  try {
    const res = await fetch(`${API_BASE}/api/menu/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_available: isAvailable }),
    });
    if (!res.ok) throw new Error("Failed");
    showToast(`Menu item marked ${isAvailable ? "Available" : "Unavailable"}`);
    loadMenu();
  } catch (err) {
    showToast("Failed to update menu item");
  }
}

function bindTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.tab).classList.add("active");
    });
  });
}

function bindFilters() {
  document.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.activeStatus = btn.dataset.status;
      loadOrders();
    });
  });

  const searchInput = document.getElementById("order-search");
  let timer;
  searchInput.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      state.searchQuery = searchInput.value;
      loadOrders();
    }, 250);
  });
}

function connectWebSocket() {
  const dot = wsStatusEl.querySelector(".dot");
  let ws;
  try {
    ws = new WebSocket(`${WS_BASE}/ws/orders`);
  } catch {
    return;
  }

  ws.onopen = () => {
    dot.className = "dot dot-connected";
    wsStatusText.textContent = "Live Sync";
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      if (msg.event === "order_created") {
        showToast(`New AI Order: ${msg.data.order_number} (${msg.data.customer_name})`);
        loadOrders();
        loadStats();
      } else if (msg.event === "order_updated") {
        loadOrders();
        loadStats();
      } else if (msg.event === "menu_updated") {
        loadMenu();
      }
    } catch (err) {
      console.error("WS parse error:", err);
    }
  };

  ws.onclose = () => {
    dot.className = "dot dot-disconnected";
    wsStatusText.textContent = "Reconnecting...";
    setTimeout(connectWebSocket, 3000);
  };
}

// Simulator Modal
function bindSimulator() {
  const modal = document.getElementById("simulator-modal");
  const openBtn = document.getElementById("open-simulator-btn");
  const closeBtn = document.getElementById("close-simulator-btn");
  const backdrop = document.getElementById("simulator-backdrop");
  const resetBtn = document.getElementById("sim-reset-btn");
  const form = document.getElementById("sim-form");

  const resetCall = () => {
    state.simSessionId = null;
    document.getElementById("sim-chat").innerHTML = `
      <div class="chat-msg chat-ai">
        Thank you for calling! I am your AI dining assistant. Would you like to hear today's menu or place a food order?
      </div>
    `;
    document.getElementById("sim-state-text").textContent = "Waiting for customer...";
  };

  openBtn.addEventListener("click", () => {
    if (!document.getElementById("sim-chat").children.length) {
      resetCall();
    }
    modal.classList.remove("hidden");
  });

  closeBtn.addEventListener("click", () => modal.classList.add("hidden"));
  backdrop.addEventListener("click", () => modal.classList.add("hidden"));
  resetBtn.addEventListener("click", resetCall);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("sim-input");
    const msg = input.value.trim();
    if (!msg) return;

    appendSimMsg("user", msg);
    input.value = "";

    const phone = document.getElementById("sim-phone").value.trim() || "+919876543210";
    try {
      const res = await fetch(`${API_BASE}/api/voice/simulate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: state.simSessionId,
          caller_phone: phone,
          message: msg,
        }),
      });
      const data = await res.json();
      state.simSessionId = data.session_id;
      appendSimMsg("ai", data.reply_text);

      if (data.extracted_state) {
        const st = data.extracted_state;
        const itemsTxt = (st.items || []).map((i) => `${i.quantity}x ${i.item_name}`).join(", ");
        document.getElementById("sim-state-text").textContent =
          `Name: ${st.customer_name || "?"} | Location: ${st.delivery_location || "?"} | Items: ${itemsTxt || "None"}`;
      }

      if (data.audio_url) {
        const audio = document.getElementById("sim-audio");
        audio.src = `${API_BASE}${data.audio_url}`;
        audio.play().catch(() => {});
      }

      if (data.order_created) {
        showToast(`Order ${data.order_created.order_number} created from AI Call!`);
      }
    } catch (err) {
      appendSimMsg("ai", "Error communicating with backend simulator.");
    }
  });
}

function appendSimMsg(role, text) {
  const chat = document.getElementById("sim-chat");
  const div = document.createElement("div");
  div.className = `chat-msg ${role === "user" ? "chat-user" : "chat-ai"}`;
  div.textContent = text;
  chat.appendChild(div);
  chat.scrollTop = chat.scrollHeight;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

// Expose handlers for inline onclick
window.updateOrderStatus = updateOrderStatus;
window.toggleMenuAvailability = toggleMenuAvailability;
