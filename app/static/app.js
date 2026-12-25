const ACTIVE = new Set(["queued", "downloading", "transcribing", "analyzing"]);
const STATUS_LABEL = {
  queued: "Queued",
  downloading: "Fetching media",
  transcribing: "Transcribing",
  analyzing: "Reading frames",
  done: "Saved",
  error: "Failed",
};
const STATUS_HINT = {
  queued: "Waiting in line for the worker.",
  downloading: "Downloading the reel or post with yt-dlp.",
  transcribing: "Extracting audio and running local speech recognition.",
  analyzing: "Sampling frames and asking the local vision model for notes.",
  done: "Notes are ready.",
  error: "Something went wrong while processing this link.",
};
const PLACEHOLDER_LABEL = {
  queued: "Queued",
  downloading: "Media",
  transcribing: "Audio",
  analyzing: "Notes",
  error: "Failed",
  done: "Note",
};

const ICONS = {
  inbox: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 13h4l2 3h4l2-3h4"/><path d="M5 5h14l2 8v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5z"/></svg>`,
  search: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>`,
  external: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 5h5v5"/><path d="M10 14 19 5"/><path d="M19 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4"/></svg>`,
};

const state = {
  category: "",
  subcategory: "",
  q: "",
  reels: [],
  categories: [],
  total: 0,
  selectedId: null,
  selected: null,
  loading: false,
  requestId: 0,
  pollTimer: null,
  toastTimer: null,
  searchTimer: null,
  lastFocus: null,
};

const els = {
  form: document.getElementById("save-form"),
  input: document.getElementById("url-input"),
  toast: document.getElementById("toast"),
  categories: document.getElementById("categories"),
  search: document.getElementById("search"),
  count: document.getElementById("count"),
  filterBar: document.getElementById("filter-bar"),
  grid: document.getElementById("grid"),
  empty: document.getElementById("empty"),
  modal: document.getElementById("modal"),
  drawerKicker: document.getElementById("drawer-kicker"),
  modalBody: document.getElementById("modal-body"),
};

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function safeUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : "";
  } catch {
    return "";
  }
}

function mediaUrl(reel, relPath) {
  const base = reel.media_url || `/media/${encodeURIComponent(reel.id)}`;
  return `${base}/${String(relPath).split("/").map(encodeURIComponent).join("/")}`;
}

function formatClock(seconds) {
  if (!Number.isFinite(Number(seconds)) || Number(seconds) <= 0) return "";
  const total = Math.round(Number(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function formatWhen(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const diff = (date.getTime() - Date.now()) / 1000;
  const abs = Math.abs(diff);
  const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  if (abs < 60) return "just now";
  if (abs < 3600) return relative.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return relative.format(Math.round(diff / 3600), "hour");
  if (abs < 86400 * 30) return relative.format(Math.round(diff / 86400), "day");
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function formatFull(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString();
}

function showToast(message, isError = false) {
  els.toast.textContent = message;
  els.toast.classList.toggle("error", isError);
  els.toast.classList.add("show");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => els.toast.classList.remove("show"), 4200);
}

async function api(path, options = {}) {
  const request = { ...options };
  if (request.body) request.headers = { "Content-Type": "application/json", ...(request.headers || {}) };
  const response = await fetch(path, request);
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new Error((data && data.detail) || `Request failed (${response.status})`);
  }
  return data;
}

function statusText(reel) {
  return STATUS_LABEL[reel.status] || reel.status;
}

function reelTitle(reel) {
  return reel.title || reel.source_title || "Untitled link";
}

function reelDescription(reel) {
  if (reel.status === "error") return reel.error || "Processing failed. Open to see details.";
  if (ACTIVE.has(reel.status)) return STATUS_HINT[reel.status] || "";
  return reel.summary || reel.source_description || "No notes were generated for this link.";
}

function categoryLabel(reel) {
  return [reel.category, reel.subcategory].filter(Boolean).join(" · ");
}

function hasActive() {
  return state.reels.some((reel) => ACTIVE.has(reel.status)) ||
    (!!state.selected && ACTIVE.has(state.selected.status));
}

function ensurePolling() {
  if (hasActive() && !state.pollTimer) {
    state.pollTimer = setInterval(poll, 3000);
  } else if (!hasActive() && state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

async function poll() {
  try {
    await Promise.all([loadReels(true), loadCategories()]);
    if (state.selectedId && state.selected && ACTIVE.has(state.selected.status)) {
      const data = await api(`/api/reels/${state.selectedId}`);
      if (state.selectedId === data.reel.id) {
        state.selected = data.reel;
        if (!ACTIVE.has(data.reel.status)) renderModal();
      }
    }
  } catch {
    // Keep polling; the server may be restarting.
  }
  ensurePolling();
}

function renderCategories() {
  const groups = new Map();
  for (const row of state.categories) {
    if (!groups.has(row.category)) groups.set(row.category, { total: 0, subs: [] });
    const group = groups.get(row.category);
    group.total += row.count;
    if (row.subcategory) group.subs.push(row);
  }

  let html = `
    <button type="button" class="cat-row all ${state.category ? "" : "active"}" data-category="" data-subcategory="">
      <span>All saved</span><span class="cat-count">${state.total}</span>
    </button>`;

  if (!groups.size) {
    html += `<p class="side-empty">Categories will appear once your first reel is saved.</p>`;
  }

  for (const [category, group] of groups) {
    const isCurrent = state.category === category;
    const subs = group.subs.length
      ? `<div class="sub-list">${group.subs.map((sub) => {
          const active = isCurrent && state.subcategory === sub.subcategory;
          return `
            <button type="button" class="cat-row sub ${active ? "active" : ""}" data-category="${esc(category)}" data-subcategory="${esc(sub.subcategory)}">
              <span>${esc(sub.subcategory)}</span><span class="cat-count">${sub.count}</span>
            </button>`;
        }).join("")}</div>`
      : "";
    html += `
      <div class="cat-group ${isCurrent ? "open" : ""}">
        <button type="button" class="cat-row ${isCurrent && !state.subcategory ? "active" : ""}" data-category="${esc(category)}" data-subcategory="">
          <span>${esc(category)}</span><span class="cat-count">${group.total}</span>
        </button>${subs}
      </div>`;
  }
  els.categories.innerHTML = html;
}

async function loadCategories() {
  try {
    const data = await api("/api/categories");
    state.categories = data.categories || [];
    state.total = data.total || 0;
    renderCategories();
  } catch {
    els.categories.innerHTML = `<p class="side-error">Could not load categories.</p>`;
  }
}

function renderFilterBar() {
  const chips = [];
  if (state.category) chips.push(`<span class="filter-chip">${esc(state.category)}${state.subcategory ? ` · ${esc(state.subcategory)}` : ""}</span>`);
  if (state.q.trim()) chips.push(`<span class="filter-chip">Search: <strong>${esc(state.q.trim())}</strong></span>`);
  if (!chips.length) {
    els.filterBar.hidden = true;
    els.filterBar.innerHTML = "";
    return;
  }
  els.filterBar.hidden = false;
  els.filterBar.innerHTML = `${chips.join("")}<button type="button" class="clear-btn" id="clear-filters">Clear filters</button>`;
}

function attachThumbHandlers() {
  for (const img of els.grid.querySelectorAll("img[data-thumb]")) {
    img.addEventListener("error", () => { img.hidden = true; });
  }
}

function renderGrid() {
  renderFilterBar();
  if (state.loading) {
    els.count.textContent = "Loading...";
    els.empty.hidden = true;
    els.grid.innerHTML = Array.from({ length: 6 }, () => `
      <div class="card skeleton-card" aria-hidden="true">
        <div class="card-media"><div class="card-placeholder skeleton"></div></div>
        <div class="card-body">
          <div class="skeleton line short"></div>
          <div class="skeleton line"></div>
          <div class="skeleton line"></div>
        </div>
      </div>`).join("");
    return;
  }

  const count = state.reels.length;
  els.count.textContent = state.q.trim() || state.category
    ? `${count} ${count === 1 ? "reel" : "reels"} shown`
    : `${count} ${count === 1 ? "reel" : "reels"} saved`;

  if (!count) {
    els.grid.innerHTML = "";
    els.empty.hidden = false;
    if (state.q.trim() || state.category) {
      els.empty.innerHTML = `
        <div class="empty-mark">${ICONS.search}</div>
        <h3>Nothing matches that yet</h3>
        <p>Try a different search term or category.</p>
        <button type="button" class="ghost-btn" id="clear-filters">Clear filters</button>`;
    } else {
      els.empty.innerHTML = `
        <div class="empty-mark">${ICONS.inbox}</div>
        <h3>Your library is empty</h3>
        <p>Paste an Instagram reel or post link above. ReelBrainSave downloads it, reads the audio and frames locally, and writes a note you can search later.</p>`;
    }
    return;
  }

  els.empty.hidden = true;
  els.grid.innerHTML = state.reels.map((reel) => {
    const active = ACTIVE.has(reel.status);
    const cat = categoryLabel(reel);
    const dur = formatClock(reel.duration);
    const title = reelTitle(reel);
    const tags = (reel.tags || []).slice(0, 4).map((tag) => `<span class="tag">#${esc(tag)}</span>`).join("");
    const thumb = reel.status === "done"
      ? `<img class="thumb" data-thumb loading="lazy" alt="" src="${esc(mediaUrl(reel, "thumb.jpg"))}">`
      : "";
    return `
      <button type="button" class="card" data-id="${reel.id}" data-status="${esc(reel.status)}" aria-label="Open ${esc(title)}">
        <div class="card-media">
          <div class="card-placeholder">${esc(PLACEHOLDER_LABEL[reel.status] || "Note")}</div>
          ${thumb}
          <span class="status-pill">${active ? `<i class="pulse"></i>` : ""}${esc(statusText(reel))}</span>
          ${dur ? `<span class="duration">${esc(dur)}</span>` : ""}
        </div>
        <div class="card-body">
          <div class="card-kicker">
            <span class="cat-label">${esc(cat || "Unsorted")}</span>
            <time datetime="${esc(reel.created_at)}" title="${esc(formatFull(reel.created_at))}">${esc(formatWhen(reel.created_at))}</time>
          </div>
          <h3 class="card-title">${esc(title)}</h3>
          <p class="card-summary">${esc(reelDescription(reel))}</p>
          <div class="card-foot">
            <div class="tags">${tags}</div>
            ${reel.creator ? `<span class="creator">${esc(reel.creator)}</span>` : ""}
          </div>
        </div>
      </button>`;
  }).join("");
  attachThumbHandlers();
}

async function loadReels(silent = false) {
  const requestId = ++state.requestId;
  if (!silent) {
    state.loading = true;
    renderGrid();
  }
  const params = new URLSearchParams();
  if (state.category) params.set("category", state.category);
  if (state.subcategory) params.set("subcategory", state.subcategory);
  if (state.q.trim()) params.set("q", state.q.trim());
  try {
    const data = await api(`/api/reels?${params.toString()}`);
    if (requestId !== state.requestId) return;
    state.reels = data.reels || [];
  } catch (err) {
    if (requestId !== state.requestId) return;
    state.reels = [];
    if (!silent) showToast(err.message || "Could not load reels", true);
  } finally {
    if (requestId === state.requestId) {
      state.loading = false;
      renderGrid();
      ensurePolling();
    }
  }
}

function framesHtml(reel) {
  const frames = reel.frames || [];
  if (!frames.length) return "";
  return `
    <section class="note-section">
      <h3 class="section-label">Sampled frames</h3>
      <div class="frames">
        ${frames.map((frame, index) => `
          <a href="${mediaUrl(reel, frame)}" target="_blank" rel="noopener" class="frame">
            <img loading="lazy" src="${mediaUrl(reel, frame)}" alt="Frame ${index + 1} of ${esc(reelTitle(reel))}">
          </a>`).join("")}
      </div>
    </section>`;
}

function renderModal() {
  const reel = state.selected;
  if (!reel) return;
  const active = ACTIVE.has(reel.status);
  const source = safeUrl(reel.url);
  const title = reelTitle(reel);
  const keyPoints = reel.key_points || [];
  const actions = reel.action_items || [];
  const tags = reel.tags || [];
  const transcript = (reel.transcript || "").trim();
  const cat = categoryLabel(reel);

  els.drawerKicker.innerHTML = `
    <span class="status-pill" data-status="${esc(reel.status)}">${active ? `<i class="pulse"></i>` : ""}${esc(statusText(reel))}</span>
    ${cat ? `<span class="dot">·</span><span>${esc(cat)}</span>` : ""}`;

  let body = `
    <header class="sheet-head">
      <h2 id="modal-title">${esc(title)}</h2>
      <p class="sheet-meta">
        ${reel.creator ? `<span>${esc(reel.creator)}</span>` : ""}
        ${reel.duration ? `<span>${esc(formatClock(reel.duration))}</span>` : ""}
        <span title="${esc(formatFull(reel.created_at))}">Saved ${esc(formatWhen(reel.created_at))}</span>
        ${reel.processed_at ? `<span>Notes written ${esc(formatWhen(reel.processed_at))}</span>` : ""}
      </p>
    </header>`;

  if (active) {
    body += `
      <div class="notice active-notice" data-status="${esc(reel.status)}">
        <i class="pulse"></i>
        <div><strong>${esc(statusText(reel))}</strong><p>${esc(STATUS_HINT[reel.status] || "")} This panel updates by itself.</p></div>
      </div>`;
  } else if (reel.status === "error") {
    body += `
      <div class="notice error-notice">
        <strong>Could not finish this link</strong>
        <p>${esc(reel.error || "Unknown error.")}</p>
      </div>`;
  }

  if (reel.source_title || reel.source_description) {
    const srcTitle = reel.source_title && reel.source_title !== title ? reel.source_title : "";
    const srcDesc = reel.source_description && reel.source_description !== reel.summary ? reel.source_description : "";
    body += `
      <section class="note-section source-box">
        <h3 class="section-label">Original post</h3>
        ${srcTitle ? `<p class="source-title">${esc(srcTitle)}</p>` : ""}
        ${srcDesc ? `<p class="source-desc">${esc(srcDesc)}</p>` : ""}
      </section>`;
  }

  if (reel.summary) {
    body += `<section class="note-section"><h3 class="section-label">Summary</h3><p class="lead">${esc(reel.summary)}</p></section>`;
  }
  if (keyPoints.length) {
    body += `<section class="note-section"><h3 class="section-label">Key points</h3><ul class="points">${keyPoints.map((point) => `<li>${esc(point)}</li>`).join("")}</ul></section>`;
  }
  if (actions.length) {
    body += `<section class="note-section"><h3 class="section-label">Try this</h3><ul class="points actions">${actions.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></section>`;
  }
  if (tags.length) {
    body += `<section class="note-section"><h3 class="section-label">Tags</h3><div class="tags big">${tags.map((tag) => `<span class="tag">#${esc(tag)}</span>`).join("")}</div></section>`;
  }

  body += framesHtml(reel);

  if (transcript) {
    body += `
      <section class="note-section">
        <details class="transcript">
          <summary>Transcript <span>${esc(transcript.split(/\s+/).length)} words</span></summary>
          <p>${esc(transcript)}</p>
        </details>
      </section>`;
  } else if (reel.status === "done" && reel.source_type !== "image") {
    body += `<section class="note-section"><p class="muted">No speech was detected in this reel.</p></section>`;
  }

  body += `
    <footer class="drawer-foot">
      ${source ? `<a class="primary-link" href="${esc(source)}" target="_blank" rel="noopener">Open original ${ICONS.external}</a>` : ""}
      ${!active ? `<button type="button" class="ghost-btn" data-action="retry" data-id="${reel.id}">${reel.status === "error" ? "Retry" : "Re-analyze"}</button>` : ""}
    </footer>`;

  els.modalBody.innerHTML = body;
  els.modalBody.scrollTop = 0;
}

async function openReel(id) {
  state.selectedId = id;
  state.selected = state.reels.find((reel) => reel.id === id) || null;
  state.lastFocus = document.activeElement;
  els.modal.hidden = false;
  document.body.classList.add("drawer-open");
  els.drawerKicker.innerHTML = "";
  els.modalBody.innerHTML = `<div class="modal-loading"><div class="spinner"></div><p>Opening note...</p></div>`;
  els.modal.querySelector(".icon-btn").focus();
  try {
    const data = await api(`/api/reels/${id}`);
    if (state.selectedId !== id) return;
    state.selected = data.reel;
    renderModal();
    ensurePolling();
  } catch (err) {
    if (state.selectedId !== id) return;
    els.drawerKicker.innerHTML = "";
    els.modalBody.innerHTML = `<div class="notice error-notice"><strong>Could not open this reel</strong><p>${esc(err.message)}</p></div>`;
  }
}

function closeModal() {
  state.selectedId = null;
  state.selected = null;
  els.modal.hidden = true;
  document.body.classList.remove("drawer-open");
  ensurePolling();
  if (state.lastFocus && document.contains(state.lastFocus)) state.lastFocus.focus();
}

function trapFocus(event) {
  const focusables = els.modal.querySelectorAll("a[href], button:not(:disabled), summary, input");
  if (!focusables.length) return;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

async function retryReel(id, button) {
  const originalLabel = button.textContent;
  button.disabled = true;
  button.textContent = "Re-queueing...";
  try {
    const data = await api(`/api/reels/${id}/retry`, { method: "POST" });
    state.selected = data.reel;
    renderModal();
    showToast(ACTIVE.has(data.reel.status) ? "This reel is still processing." : "Re-queued for processing.");
    await Promise.all([loadReels(true), loadCategories()]);
    ensurePolling();
  } catch (err) {
    button.disabled = false;
    button.textContent = originalLabel;
    showToast(err.message || "Could not retry", true);
  }
}

function clearFilters() {
  state.category = "";
  state.subcategory = "";
  state.q = "";
  els.search.value = "";
  renderCategories();
  loadReels();
}

els.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = els.input.value.trim();
  if (!url) return;
  const button = els.form.querySelector("button[type=submit]");
  button.disabled = true;
  button.textContent = "Saving...";
  try {
    const data = await api("/api/reels", { method: "POST", body: JSON.stringify({ url }) });
    const reel = data.reel;
    if (data.created) {
      showToast("Added to the library. Processing starts in the background.");
      els.input.value = "";
    } else if (data.requeued) {
      showToast("Already saved and failed before. Re-queued it now.");
    } else if (ACTIVE.has(reel.status)) {
      showToast("Already in the library and still processing.");
    } else {
      showToast("Already saved. Opening its note.");
    }
    await Promise.all([loadReels(true), loadCategories()]);
    ensurePolling();
    if (!data.created) openReel(reel.id);
  } catch (err) {
    showToast(err.message || "Could not save that link", true);
  } finally {
    button.disabled = false;
    button.textContent = "Save link";
  }
});

els.search.addEventListener("input", () => {
  state.q = els.search.value;
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => loadReels(), 250);
});

els.categories.addEventListener("click", (event) => {
  const button = event.target.closest("[data-category]");
  if (!button) return;
  const category = button.dataset.category || "";
  const subcategory = button.dataset.subcategory || "";
  if (state.category === category && state.subcategory === subcategory && category) {
    state.category = "";
    state.subcategory = "";
  } else {
    state.category = category;
    state.subcategory = subcategory;
  }
  renderCategories();
  if (!els.modal.hidden) closeModal();
  loadReels();
});

els.filterBar.addEventListener("click", (event) => {
  if (event.target.closest("#clear-filters")) clearFilters();
});

els.grid.addEventListener("click", (event) => {
  const card = event.target.closest(".card[data-id]");
  if (card) openReel(Number(card.dataset.id));
});

els.empty.addEventListener("click", (event) => {
  if (event.target.closest("#clear-filters")) clearFilters();
});

els.modal.addEventListener("click", (event) => {
  if (event.target.closest("[data-close]")) {
    closeModal();
    return;
  }
  const retry = event.target.closest("[data-action=retry]");
  if (retry) retryReel(Number(retry.dataset.id), retry);
});

// Mobile navigation
const navBtns = document.querySelectorAll(".nav-btn");
navBtns.forEach((btn) => {
  btn.addEventListener("click", () => {
    const nav = btn.dataset.nav;
    navBtns.forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");

    if (nav === "add") {
      window.scrollTo({ top: 0, behavior: "smooth" });
      els.input.focus();
    } else {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  });
});

document.addEventListener("keydown", (event) => {
  if (!els.modal.hidden) {
    if (event.key === "Escape") closeModal();
    if (event.key === "Tab") trapFocus(event);
    return;
  }
  if (event.key === "/" && !event.target.closest("input, textarea, [contenteditable]")) {
    event.preventDefault();
    els.search.focus();
  }
});

loadCategories();
loadReels();
