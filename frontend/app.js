const API_BASE =
  window.location.protocol === "file:" ? "http://localhost:8000" : "";

const WS_BASE =
  window.location.protocol === "file:"
    ? "ws://localhost:8000"
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}`;

const ORDER_STATUSES = [
  "Pending",
  "Confirmed",
  "Preparing",
  "Out for delivery",
  "Delivered",
  "Cancelled",
];

const appState = {
  currency: "₹",
  activePage: "dashboard",
  testSessionId: null,
  activeAgentId: null,
};

document.addEventListener("DOMContentLoaded", () => {
  bindNavigation();
  bindDashboard();
  bindOrders();
  bindCalls();
  bindAgent();
  bindExotel();
  bindMenu();
  bindBusiness();
  bindModal();

  loadHealth();
  loadDashboard();
  loadBusiness();
  loadAgent();
  connectDashboardWS();
});

function toast(msg) {
  const box = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

function esc(v) {
  return String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function badgeClass(status) {
  return `badge badge-${String(status).replace(/\s+/g, "-")}`;
}

async function api(path, opts = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

// Navigation
function bindNavigation() {
  const sidebar = document.getElementById("sidebar");
  document.getElementById("mobile-menu-btn").addEventListener("click", () => {
    sidebar.classList.toggle("open");
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const page = btn.dataset.page;
      appState.activePage = page;
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`page-${page}`).classList.add("active");
      document.getElementById("page-title").textContent = btn.textContent;
      sidebar.classList.remove("open");

      if (page === "dashboard") loadDashboard();
      if (page === "orders") loadOrders();
      if (page === "calls") loadCalls();
      if (page === "agent") loadAgent();
      if (page === "phone") loadExotel();
      if (page === "menu") loadMenu();
      if (page === "settings") loadBusiness();
    });
  });
}

async function loadHealth() {
  try {
    const h = await api("/api/v1/health");
    appState.currency = h.currency_symbol || "₹";
    const rBadge = document.getElementById("badge-rapidrouter");
    const eBadge = document.getElementById("badge-exotel");
    rBadge.textContent = h.integrations?.rapidrouter ? "RapidRouter: Ready" : "RapidRouter: Key Needed";
    rBadge.className = `integ-badge ${h.integrations?.rapidrouter ? "ok" : ""}`;
    eBadge.textContent = h.integrations?.exotel ? "Exotel: Connected" : "Exotel: Not Set";
    eBadge.className = `integ-badge ${h.integrations?.exotel ? "ok" : ""}`;
  } catch (err) {
    console.error(err);
  }
}

// 1. DASHBOARD
function bindDashboard() {
  document.getElementById("dash-days").addEventListener("change", loadDashboard);
}

async function loadDashboard() {
  const days = document.getElementById("dash-days").value;
  try {
    const [stats, rev, callsSum, recOrders, recCalls] = await Promise.all([
      api(`/api/v1/dashboard/stats?days=${days}`),
      api("/api/v1/dashboard/revenue?days=14"),
      api("/api/v1/dashboard/calls-summary?days=14"),
      api("/api/v1/dashboard/recent-orders?limit=5"),
      api("/api/v1/dashboard/recent-calls?limit=5"),
    ]);

    document.getElementById("kpi-calls").textContent = stats.total_incoming_calls;
    document.getElementById("kpi-answered").textContent = stats.answered_calls;
    document.getElementById("kpi-missed").textContent = stats.missed_calls;
    document.getElementById("kpi-failed").textContent = stats.failed_calls;
    document.getElementById("kpi-orders").textContent = stats.total_orders;
    document.getElementById("kpi-pending").textContent = stats.pending_orders;
    document.getElementById("kpi-confirmed").textContent = stats.confirmed_orders;
    document.getElementById("kpi-revenue").textContent = `${appState.currency}${Number(stats.total_revenue).toFixed(0)}`;
    document.getElementById("kpi-duration").textContent = `${stats.average_call_duration}s`;
    document.getElementById("kpi-conversion").textContent = `${stats.order_conversion_rate}%`;
    document.getElementById("sidebar-agent-status").textContent = `Agent: ${stats.agent_status}`;

    renderBarChart("chart-revenue", rev, "revenue", false);
    renderBarChart("chart-calls", callsSum, "total", true);

    const roBody = document.getElementById("recent-orders-body");
    roBody.innerHTML = recOrders.length
      ? recOrders
          .map(
            (o) => `<tr>
              <td><strong>${esc(o.order_number)}</strong></td>
              <td>${esc(o.customer_name)}</td>
              <td>${appState.currency}${Number(o.total_amount).toFixed(0)}</td>
              <td><span class="${badgeClass(o.order_status)}">${esc(o.order_status)}</span></td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="4" class="empty-cell">No orders yet.</td></tr>`;

    const rcBody = document.getElementById("recent-calls-body");
    rcBody.innerHTML = recCalls.length
      ? recCalls
          .map(
            (c) => `<tr>
              <td>${esc(c.caller_number)}</td>
              <td>${c.duration}s</td>
              <td><span class="${badgeClass(c.call_status)}">${esc(c.call_status)}</span></td>
              <td>${c.order_generated ? "Yes" : "No"}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="4" class="empty-cell">No calls yet.</td></tr>`;
  } catch (err) {
    console.error("Dashboard load error:", err);
  }
}

function renderBarChart(containerId, data, valueKey, secondary) {
  const el = document.getElementById(containerId);
  const maxVal = Math.max(1, ...data.map((d) => Number(d[valueKey] || 0)));
  el.innerHTML = data
    .map((d) => {
      const val = Number(d[valueKey] || 0);
      const pct = Math.max(3, Math.round((val / maxVal) * 100));
      const label = d.date.slice(5);
      return `<div class="chart-bar-wrap" title="${d.date}: ${val}">
        <div class="chart-bar ${secondary ? "secondary" : ""}" style="height:${pct}%"></div>
        <span class="chart-label">${label}</span>
      </div>`;
    })
    .join("");
}

// 2. ORDERS
function bindOrders() {
  let timer;
  document.getElementById("orders-search").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(loadOrders, 250);
  });
  document.getElementById("orders-status-filter").addEventListener("change", loadOrders);
  document.getElementById("orders-date-from").addEventListener("change", loadOrders);
  document.getElementById("orders-sort").addEventListener("change", loadOrders);
}

async function loadOrders() {
  const search = document.getElementById("orders-search").value.trim();
  const status = document.getElementById("orders-status-filter").value;
  const dateFrom = document.getElementById("orders-date-from").value;
  const [sortBy, sortDir] = document.getElementById("orders-sort").value.split(":");

  const params = new URLSearchParams({ sort_by: sortBy, sort_dir: sortDir });
  if (status !== "All") params.set("status", status);
  if (search) params.set("search", search);
  if (dateFrom) params.set("date_from", dateFrom);

  try {
    const data = await api(`/api/v1/orders?${params.toString()}`);
    const body = document.getElementById("orders-table-body");
    if (!data.items.length) {
      body.innerHTML = `<tr><td colspan="9" class="empty-cell">No orders found.</td></tr>`;
      return;
    }
    body.innerHTML = data.items
      .map((o) => {
        const totalQty = (o.items || []).reduce((acc, i) => acc + i.quantity, 0);
        const itemNames = (o.items || []).map((i) => `${i.quantity}x ${i.item_name}`).join(", ");
        const dt = new Date(o.created_at).toLocaleString();
        return `<tr>
          <td><strong>${esc(o.order_number)}</strong></td>
          <td>${esc(o.customer_name)}</td>
          <td>${esc(o.customer_phone)}</td>
          <td>${esc(itemNames)}</td>
          <td>${totalQty}</td>
          <td><strong>${appState.currency}${Number(o.total_amount).toFixed(2)}</strong></td>
          <td>
            <select class="input-sm" onchange="changeOrderStatus(${o.id}, this.value)">
              ${ORDER_STATUSES.map(
                (st) => `<option value="${st}" ${st === o.order_status ? "selected" : ""}>${st}</option>`
              ).join("")}
            </select>
          </td>
          <td>${esc(dt)}</td>
          <td><button class="btn btn-sm btn-secondary" onclick="viewOrderDetail(${o.id})">Details</button></td>
        </tr>`;
      })
      .join("");
  } catch (err) {
    toast(err.message);
  }
}

window.changeOrderStatus = async (orderId, newStatus) => {
  try {
    await api(`/api/v1/orders/${orderId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ order_status: newStatus }),
    });
    toast(`Order status updated to ${newStatus}`);
    loadOrders();
    loadDashboard();
  } catch (err) {
    toast(err.message);
  }
};

window.viewOrderDetail = async (orderId) => {
  try {
    const o = await api(`/api/v1/orders/${orderId}`);
    const itemsHtml = (o.items || [])
      .map((i) => `<li>${i.quantity}x ${esc(i.item_name)} — ${appState.currency}${i.subtotal}</li>`)
      .join("");
    openModal(
      `Booking ${o.order_number}`,
      `
      <div class="form-stack">
        <div><strong>Guest:</strong> ${esc(o.customer_name)} (${esc(o.customer_phone)})</div>
        <div><strong>Check-in / Details:</strong> ${esc(o.delivery_address)}</div>
        <div><strong>Status:</strong> <span class="${badgeClass(o.order_status)}">${esc(o.order_status)}</span></div>
        <div><strong>Rooms / Nights:</strong><ul>${itemsHtml}</ul></div>
        <div><strong>Subtotal:</strong> ${appState.currency}${o.subtotal} | <strong>Tax:</strong> ${appState.currency}${o.tax_amount} | <strong>Total:</strong> ${appState.currency}${o.total_amount}</div>
        ${o.notes ? `<div><strong>Notes:</strong> ${esc(o.notes)}</div>` : ""}
        ${o.conversation_summary ? `<div><strong>AI Summary:</strong> ${esc(o.conversation_summary)}</div>` : ""}
        ${o.call_id ? `<div><button class="btn btn-sm btn-primary" onclick="viewCallDetail(${o.call_id})">View Associated Call</button></div>` : ""}
      </div>
    `
    );
  } catch (err) {
    toast(err.message);
  }
};

// 3. CALL HISTORY
function bindCalls() {
  let timer;
  document.getElementById("calls-search").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(loadCalls, 250);
  });
  document.getElementById("calls-status-filter").addEventListener("change", loadCalls);
}

async function loadCalls() {
  const search = document.getElementById("calls-search").value.trim();
  const status = document.getElementById("calls-status-filter").value;
  const params = new URLSearchParams();
  if (status !== "All") params.set("status", status);
  if (search) params.set("search", search);

  try {
    const data = await api(`/api/v1/calls?${params.toString()}`);
    const body = document.getElementById("calls-table-body");
    if (!data.items.length) {
      body.innerHTML = `<tr><td colspan="8" class="empty-cell">No calls recorded yet.</td></tr>`;
      return;
    }
    body.innerHTML = data.items
      .map(
        (c) => `<tr>
        <td><strong>${esc(c.call_sid)}</strong></td>
        <td>${esc(c.caller_number)}</td>
        <td>${esc(c.call_direction)}</td>
        <td>${new Date(c.started_at).toLocaleString()}</td>
        <td>${c.duration}s</td>
        <td><span class="${badgeClass(c.call_status)}">${esc(c.call_status)}</span></td>
        <td>${c.order_generated ? "Yes" : "No"}</td>
        <td><button class="btn btn-sm btn-secondary" onclick="viewCallDetail(${c.id})">View</button></td>
      </tr>`
      )
      .join("");
  } catch (err) {
    toast(err.message);
  }
}

window.viewCallDetail = async (callId) => {
  try {
    const c = await api(`/api/v1/calls/${callId}`);
    const transcriptHtml = (c.parsed_transcript || []).length
      ? c.parsed_transcript
          .map((t) => `<div><strong>${esc(t.role)}:</strong> ${esc(t.text)}</div>`)
          .join("")
      : "<div class='muted-text'>No transcript recorded.</div>";

    openModal(
      `Call ${c.call_sid}`,
      `
      <div class="form-stack">
        <div><strong>Caller:</strong> ${esc(c.caller_number)} | <strong>Duration:</strong> ${c.duration}s | <strong>Status:</strong> ${esc(c.call_status)}</div>
        ${c.recording_url ? `<div><strong>Recording:</strong><br/><audio controls src="${esc(c.recording_url)}"></audio></div>` : ""}
        ${c.associated_order_id ? `<div><strong>Associated Order:</strong> <button class="btn btn-sm btn-accent" onclick="viewOrderDetail(${c.associated_order_id})">${esc(c.associated_order_number)}</button></div>` : ""}
        <div><strong>Extracted Customer Info:</strong><pre style="background:#F8FAFC;padding:8px;border-radius:6px;overflow:auto;">${esc(JSON.stringify(c.parsed_extracted_info, null, 2))}</pre></div>
        <div><strong>Conversation Transcript:</strong><div style="background:#F8FAFC;padding:10px;border-radius:6px;display:flex;flex-direction:column;gap:6px;">${transcriptHtml}</div></div>
      </div>
    `
    );
  } catch (err) {
    toast(err.message);
  }
};

// 4. VOICE AGENT
function bindAgent() {
  document.getElementById("agent-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("agent-id").value;
    try {
      await api(`/api/v1/agents/${id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: document.getElementById("agent-name").value,
          language: document.getElementById("agent-language").value,
          voice: document.getElementById("agent-voice").value,
          model: document.getElementById("agent-model").value,
          greeting_message: document.getElementById("agent-greeting").value,
          system_prompt: document.getElementById("agent-prompt").value,
          conversation_instructions: document.getElementById("agent-instructions").value,
          business_info: document.getElementById("agent-biz-info").value,
        }),
      });
      toast("Voice Agent configuration saved");
      loadAgent();
    } catch (err) {
      toast(err.message);
    }
  });

  document.getElementById("toggle-agent-btn").addEventListener("click", async () => {
    const id = document.getElementById("agent-id").value;
    const isCurrentlyActive = document.getElementById("agent-status-badge").textContent === "active";
    const action = isCurrentlyActive ? "deactivate" : "activate";
    try {
      await api(`/api/v1/agents/${id}/${action}`, { method: "POST" });
      toast(`Agent ${action}d`);
      loadAgent();
    } catch (err) {
      toast(err.message);
    }
  });

  const resetChat = () => {
    appState.testSessionId = null;
    document.getElementById("agent-test-chat").innerHTML = `<div class="chat-msg chat-ai">${esc(
      document.getElementById("agent-greeting").value || "Hello! How may I take your order?"
    )}</div>`;
  };
  document.getElementById("reset-test-chat").addEventListener("click", resetChat);

  document.getElementById("agent-test-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("agent-test-input");
    const msg = input.value.trim();
    if (!msg || !appState.activeAgentId) return;
    input.value = "";

    const chat = document.getElementById("agent-test-chat");
    chat.innerHTML += `<div class="chat-msg chat-user">${esc(msg)}</div>`;
    chat.scrollTop = chat.scrollHeight;

    try {
      const res = await api(`/api/v1/agents/${appState.activeAgentId}/test`, {
        method: "POST",
        body: JSON.stringify({
          message: msg,
          session_id: appState.testSessionId,
          caller_phone: "+919876543210",
        }),
      });
      appState.testSessionId = res.session_id;
      chat.innerHTML += `<div class="chat-msg chat-ai">${esc(res.reply_text)}</div>`;
      chat.scrollTop = chat.scrollHeight;

      if (res.audio_url) {
        const audio = document.getElementById("agent-test-audio");
        audio.src = `${API_BASE}${res.audio_url}`;
        audio.play().catch(() => {});
      }
      if (res.order_number) {
        toast(`Order ${res.order_number} created by AI Agent!`);
      }
    } catch (err) {
      toast(err.message);
    }
  });
}

async function loadAgent() {
  try {
    const agents = await api("/api/v1/agents");
    if (!agents.length) return;
    const a = agents[0];
    appState.activeAgentId = a.id;
    document.getElementById("agent-id").value = a.id;
    document.getElementById("agent-name").value = a.name;
    document.getElementById("agent-language").value = a.language;
    document.getElementById("agent-voice").value = a.voice;
    document.getElementById("agent-model").value = a.model;
    document.getElementById("agent-greeting").value = a.greeting_message;
    document.getElementById("agent-prompt").value = a.system_prompt;
    document.getElementById("agent-instructions").value = a.conversation_instructions;
    document.getElementById("agent-biz-info").value = a.business_info;
    document.getElementById("agent-last-active").textContent = `Last active: ${
      a.last_active_at ? new Date(a.last_active_at).toLocaleString() : "Never"
    }`;

    const badge = document.getElementById("agent-status-badge");
    badge.textContent = a.status;
    badge.className = badgeClass(a.status);
    document.getElementById("toggle-agent-btn").textContent =
      a.status === "active" ? "Deactivate" : "Activate";
    document.getElementById("sidebar-agent-status").textContent = `Agent: ${a.status}`;

    const chat = document.getElementById("agent-test-chat");
    if (!chat.children.length) {
      chat.innerHTML = `<div class="chat-msg chat-ai">${esc(a.greeting_message)}</div>`;
    }
  } catch (err) {
    console.error(err);
  }
}

// 5. EXOTEL PHONE INTEGRATION
function bindExotel() {
  document.getElementById("exotel-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/v1/integrations/exotel/configure", {
        method: "POST",
        body: JSON.stringify({
          exotel_account_sid: document.getElementById("exo-sid").value,
          exotel_api_key: document.getElementById("exo-key").value || null,
          exotel_api_token: document.getElementById("exo-token").value || null,
          exotel_number: document.getElementById("exo-number").value,
          exotel_app_id: document.getElementById("exo-app-id").value,
          landing_flow: document.getElementById("exo-flow").value,
        }),
      });
      document.getElementById("exo-key").value = "";
      document.getElementById("exo-token").value = "";
      toast("Exotel credentials saved securely");
      loadExotel();
      loadHealth();
    } catch (err) {
      toast(err.message);
    }
  });

  document.getElementById("test-exotel-btn").addEventListener("click", async () => {
    try {
      const res = await api("/api/v1/integrations/exotel/test", { method: "POST" });
      toast(res.message);
      loadExotel();
      loadHealth();
    } catch (err) {
      toast(err.message);
    }
  });
}

async function loadExotel() {
  try {
    const c = await api("/api/v1/integrations/exotel/config");
    document.getElementById("exo-sid").value = c.exotel_account_sid;
    document.getElementById("exo-number").value = c.exotel_number;
    document.getElementById("exo-app-id").value = c.exotel_app_id;
    document.getElementById("exo-flow").value = c.landing_flow;
    document.getElementById("exo-ws-url").value = c.websocket_endpoint;
    document.getElementById("exo-ws-copy").textContent = c.websocket_endpoint;
    document.getElementById("exo-webhook-copy").textContent =
      `${window.location.origin}/api/v1/integrations/exotel/webhook`;

    const badge = document.getElementById("exo-status-badge");
    badge.textContent = c.integration_status;
    badge.className = badgeClass(c.integration_status);

    document.getElementById("exo-meta").textContent = `Connected Agent: ${
      c.connected_agent_name || "None"
    } | Last Connection: ${c.last_connected_at ? new Date(c.last_connected_at).toLocaleString() : "Never"}`;
  } catch (err) {
    console.error(err);
  }
}

// 6. MENU MANAGEMENT
function bindMenu() {
  let timer;
  document.getElementById("menu-search").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(loadMenu, 250);
  });
  document.getElementById("menu-category-filter").addEventListener("change", loadMenu);
  document.getElementById("open-add-menu-btn").addEventListener("click", () => openMenuForm());
}

async function loadMenu() {
  const search = document.getElementById("menu-search").value.trim();
  const category = document.getElementById("menu-category-filter").value;
  const params = new URLSearchParams();
  if (category !== "All") params.set("category", category);
  if (search) params.set("search", search);

  try {
    const [items, cats] = await Promise.all([
      api(`/api/v1/menu?${params.toString()}`),
      api("/api/v1/menu/categories"),
    ]);

    const catSel = document.getElementById("menu-category-filter");
    const currCat = catSel.value;
    catSel.innerHTML = `<option value="All">All Categories</option>` + cats.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
    catSel.value = currCat;

    const body = document.getElementById("menu-table-body");
    if (!items.length) {
      body.innerHTML = `<tr><td colspan="6" class="empty-cell">No menu items found.</td></tr>`;
      return;
    }
    body.innerHTML = items
      .map(
        (m) => `<tr>
        <td><strong>${esc(m.name)}</strong><div class="muted-text">${esc(m.description)}</div></td>
        <td>${esc(m.category)}</td>
        <td>${appState.currency}${Number(m.price).toFixed(0)}</td>
        <td>${esc(m.alternatives || "—")}</td>
        <td>
          <span class="muted-text" style="margin-right:6px;">${m.available_rooms ?? 0}/${m.total_rooms ?? 5} left</span>
          <button class="btn btn-sm ${m.is_available ? "btn-accent" : "btn-secondary"}" onclick="toggleMenuItem(${m.id}, ${!m.is_available})">
            ${m.is_available ? "Available" : "Sold Out"}
          </button>
        </td>
        <td>
          <button class="btn btn-sm btn-danger" onclick="deleteMenuItem(${m.id})">Delete</button>
        </td>
      </tr>`
      )
      .join("");
  } catch (err) {
    toast(err.message);
  }
}

window.toggleMenuItem = async (id, isAvailable) => {
  try {
    await api(`/api/v1/menu/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_available: isAvailable }),
    });
    toast("Menu item updated");
    loadMenu();
  } catch (err) {
    toast(err.message);
  }
};

window.deleteMenuItem = async (id) => {
  try {
    await api(`/api/v1/menu/${id}`, { method: "DELETE" });
    toast("Menu item deleted");
    loadMenu();
  } catch (err) {
    toast(err.message);
  }
};

function openMenuForm() {
  openModal(
    "Add Room Type",
    `
    <form id="add-menu-form" class="form-stack">
      <label>Room Type Name<input type="text" id="new-item-name" class="input" required /></label>
      <div class="form-row">
        <label>Category<input type="text" id="new-item-cat" class="input" value="Deluxe" required /></label>
        <label>Rate / Night (${appState.currency})<input type="number" step="0.01" id="new-item-price" class="input" required /></label>
      </div>
      <label>Description<textarea id="new-item-desc" class="input" rows="2"></textarea></label>
      <label>Alternative Rooms (if sold out)<input type="text" id="new-item-alt" class="input" /></label>
      <button type="submit" class="btn btn-primary">Create Room Type</button>
    </form>
  `
  );
  document.getElementById("add-menu-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/v1/menu", {
        method: "POST",
        body: JSON.stringify({
          name: document.getElementById("new-item-name").value,
          category: document.getElementById("new-item-cat").value,
          price: parseFloat(document.getElementById("new-item-price").value),
          description: document.getElementById("new-item-desc").value,
          alternatives: document.getElementById("new-item-alt").value,
          is_available: true,
        }),
      });
      closeModal();
      toast("Menu item added");
      loadMenu();
    } catch (err) {
      toast(err.message);
    }
  });
}

// 7. BUSINESS SETTINGS
function bindBusiness() {
  document.getElementById("business-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/v1/business", {
        method: "PATCH",
        body: JSON.stringify({
          name: document.getElementById("biz-name").value,
          email: document.getElementById("biz-email").value,
          phone: document.getElementById("biz-phone").value,
          address: document.getElementById("biz-address").value,
          timezone: document.getElementById("biz-timezone").value,
          delivery_available: document.getElementById("biz-delivery-avail").value === "true",
          delivery_charges: parseFloat(document.getElementById("biz-delivery-fee").value || "0"),
          minimum_order_amount: parseFloat(document.getElementById("biz-min-order").value || "0"),
        }),
      });
      toast("Business settings saved");
      loadBusiness();
    } catch (err) {
      toast(err.message);
    }
  });
}

async function loadBusiness() {
  try {
    const b = await api("/api/v1/business");
    document.getElementById("sidebar-business-name").textContent = b.name;
    document.getElementById("biz-name").value = b.name;
    document.getElementById("biz-email").value = b.email;
    document.getElementById("biz-phone").value = b.phone;
    document.getElementById("biz-address").value = b.address;
    document.getElementById("biz-timezone").value = b.timezone;
    document.getElementById("biz-delivery-avail").value = String(b.delivery_available);
    document.getElementById("biz-delivery-fee").value = b.delivery_charges;
    document.getElementById("biz-min-order").value = b.minimum_order_amount;
  } catch (err) {
    console.error(err);
  }
}

// Modal helpers
function bindModal() {
  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", closeModal);
}
function openModal(title, html) {
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = html;
  document.getElementById("modal").classList.remove("hidden");
}
function closeModal() {
  document.getElementById("modal").classList.add("hidden");
}

// Real-time Dashboard WebSocket (/ws/dashboard)
function connectDashboardWS() {
  const dot = document.getElementById("ws-dot");
  const txt = document.getElementById("ws-text");
  let ws;
  try {
    ws = new WebSocket(`${WS_BASE}/ws/dashboard?business_id=1`);
  } catch {
    return;
  }
  ws.onopen = () => {
    dot.className = "ws-dot ok";
    txt.textContent = "Live Sync Connected";
  };
  ws.onmessage = (evt) => {
    try {
      const msg = JSON.parse(evt.data);
      if (msg.event === "new_order") {
        toast(`New AI Order: ${msg.data.order_number} (${msg.data.customer_name})`);
        loadDashboard();
        if (appState.activePage === "orders") loadOrders();
      } else if (msg.event === "order_updated") {
        loadDashboard();
        if (appState.activePage === "orders") loadOrders();
      } else if (msg.event === "call_started" || msg.event === "call_ended") {
        loadDashboard();
        if (appState.activePage === "calls") loadCalls();
      } else if (msg.event === "agent_status_changed") {
        loadAgent();
      }
    } catch (e) {
      console.error(e);
    }
  };
  ws.onclose = () => {
    dot.className = "ws-dot err";
    txt.textContent = "Reconnecting...";
    setTimeout(connectDashboardWS, 3000);
  };
}
