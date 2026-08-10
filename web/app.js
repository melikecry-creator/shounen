/* ════════════════════════════════════════════════════════════════════
   USDKAMU.MY.ID — frontend SPA ringan (tanpa framework)
   Mengonsumsi REST API FastAPI (app.main) pada origin yang sama.
   ════════════════════════════════════════════════════════════════════ */

"use strict";

const API_BASE = window.API_BASE || "";          // "" = same origin
const REQ_TIMEOUT = 300000;                      // 5 menit (request pertama lambat)

const appEl = document.getElementById("app");
const toastEl = document.getElementById("toast");

/* ── Util ────────────────────────────────────────────────────────── */

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const fmtDate = (d) => (d ? esc(d) : "");

const chapterLabel = (title) => {
  if (!title) return "Chapter";
  const m = String(title).match(/(\d+(?:\.\d+)?)/);
  return m ? `Ch. ${m[1]}` : esc(title);
};

function toast(msg, isError = false, title = "") {
  toastEl.innerHTML =
    (title ? `<div class="toast-title">${esc(title)}</div>` : "") +
    `<div>${esc(msg)}</div>`;
  toastEl.className = "toast show" + (isError ? " is-error" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (toastEl.className = "toast"), 4200);
}

/* ── API client ──────────────────────────────────────────────────── */

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function api(path, { timeout = REQ_TIMEOUT } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  let res;
  try {
    res = await fetch(API_BASE + path, { signal: ctrl.signal });
  } catch (err) {
    if (err.name === "AbortError") throw new ApiError(0, "Waktu tunggu habis. Server target sedang sibuk, coba lagi.");
    throw new ApiError(0, "Tidak bisa terhubung ke server API.");
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const j = await res.json();
      if (j && j.message) msg = j.message;
      else if (j && j.detail) msg = typeof j.detail === "string" ? j.detail : "Request tidak valid.";
    } catch (_) { /* body bukan JSON */ }
    throw new ApiError(res.status, msg);
  }
  return res.json();
}

/* Proxy gambar: gambar chapter butuh header Referer situs sumber,
   sehingga dilewatkan lewat endpoint /api/proxy-img di server. */
const imgProxy = (url) => API_BASE + "/api/proxy-img?url=" + encodeURIComponent(url);

/* Thumbnail KOMIKU (thumbnail.komiku.org) bisa dimuat langsung oleh browser
   tanpa referer & tanpa proteksi hotlink/CORP — jangan lewat proxy agar
   cover tampil instan. Hanya gambar halaman chapter yang perlu proxy. */
const imgThumb = (url) => url;

/* ── Router ──────────────────────────────────────────────────────── */

function parseHash() {
  const h = location.hash.replace(/^#/, "") || "/";
  const [path, qs] = h.split("?");
  return { path, segs: path.split("/").filter(Boolean), params: new URLSearchParams(qs || "") };
}

function navigate(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}

/* ── Komponen render ─────────────────────────────────────────────── */

function cardHTML(item) {
  const thumb = item.thumbnail ? imgThumb(item.thumbnail) : "";
  const href = "#/komik/" + encodeURIComponent(item.slug);
  const ch = item.latest_chapter ? chapterLabel(item.latest_chapter.title) : "";
  const type = item.type || "";
  return `
  <a class="manga-card" href="${href}">
    <div class="card-figure">
      ${thumb ? `<img src="${thumb}" alt="${esc(item.title)}" loading="lazy" onerror="this.style.display='none'">` : ""}
      ${type ? `<span class="card-type">${esc(type)}</span>` : ""}
      ${ch ? `<span class="card-chapter"><span class="dot"></span>${esc(ch)}</span>` : ""}
    </div>
    <h3 class="card-title">${esc(item.title)}</h3>
  </a>`;
}

function gridHTML(items) {
  if (!items || !items.length) return "";
  return `<div class="cover-grid">${items.map(cardHTML).join("")}</div>`;
}

function skeletonGrid(n = 18) {
  let cards = "";
  for (let i = 0; i < n; i++) {
    cards += `<div class="sk-card"><div class="sk-figure"></div><div class="sk-line"></div><div class="sk-line sk-line--short"></div></div>`;
  }
  return `<div class="sk-grid">${cards}</div>`;
}

function loadingNote(msg = "Sedang mengambil data…") {
  return `<div class="loading-note"><span class="spinner"></span><span>${esc(msg)}</span></div>`;
}

function emptyState(icon, title, desc, actionHTML = "") {
  return `
  <div class="empty-state">
    <div class="es-icon">${icon}</div>
    <h2>${esc(title)}</h2>
    <p>${esc(desc)}</p>
    ${actionHTML}
  </div>`;
}

function errorState(err, retryFn) {
  return emptyState(
    "⚠️",
    err && err.status === 502 ? "Sumber data sedang bermasalah" : "Terjadi kesalahan",
    (err && err.message) || "Terjadi kesalahan tak terduga.",
    `<button class="btn btn-primary" onclick="retryAction()">Coba Lagi</button>`
  );
}

/* onerror global helper untuk tombol coba lagi */
window.retryAction = () => render();

/* ── State & view helpers ────────────────────────────────────────── */

const TYPES = ["all", "manhwa", "manhua", "manga", "novel"];
const TYPE_LABEL = { all: "Semua", manhwa: "Manhwa", manhua: "Manhua", manga: "Manga", novel: "Novel" };

const homeState = { type: "all", page: 1 };

function setNavActive(type) {
  $$("#mainNav a").forEach((a) => {
    const t = a.dataset.typeLink || "all";
    a.classList.toggle("is-active", t === type);
  });
}

function slugFromUrl(url) {
  if (!url) return "";
  try {
    return new URL(url).pathname.split("/").filter(Boolean).pop() || "";
  } catch {
    return String(url).split("/").filter(Boolean).pop() || "";
  }
}

function sectionHead(title, tabsHTML = "") {
  return `<div class="section-head"><h2 class="section-title">${esc(title)}</h2>${tabsHTML}</div>`;
}

function typeTabs(active) {
  const tabs = TYPES.map(
    (t) => `<button class="tab ${t === active ? "is-active" : ""}" data-tab="${t}">${TYPE_LABEL[t]}</button>`
  ).join("");
  return `<div class="tabs">${tabs}</div>`;
}

/* ── Home ────────────────────────────────────────────────────────── */

async function renderHome() {
  const { params } = parseHash();
  const type = params.get("type") && TYPES.includes(params.get("type")) ? params.get("type") : "all";
  homeState.type = type;
  homeState.page = 1;
  setNavActive(type);

  const path = type === "all"
    ? `/api/latest?page=1`
    : `/api/latest?type=${encodeURIComponent(type)}&page=1`;

  appEl.innerHTML =
    sectionHead("Update Terbaru", typeTabs(type)) +
    loadingNote("Mengambil update terbaru… request pertama bisa memakan 1–2 menit.") +
    skeletonGrid();

  try {
    const data = await api(path);
    renderHomeGrid(data.results, data.count, type);
  } catch (err) {
    toast(err.message, true, "Gagal memuat");
    appEl.innerHTML = sectionHead("Update Terbaru", typeTabs(type)) + errorState(err);
  }
}

function renderHomeGrid(items, count, type) {
  const moreBtn =
    items.length >= 20
      ? `<div class="load-more-wrap"><button class="btn btn-ghost" id="loadMore">Muat Lebih Banyak</button></div>`
      : "";
  appEl.innerHTML =
    sectionHead(`Update Terbaru · ${TYPE_LABEL[type]}`, typeTabs(type)) +
    gridHTML(items) + moreBtn;

  const more = $("#loadMore");
  if (more) {
    more.addEventListener("click", async () => {
      more.disabled = true;
      more.textContent = "Memuat…";
      homeState.page += 1;
      const p = homeState.type === "all"
        ? `/api/latest?page=${homeState.page}`
        : `/api/latest?type=${encodeURIComponent(homeState.type)}&page=${homeState.page}`;
      try {
        const data = await api(p);
        const wrap = document.createElement("div");
        wrap.innerHTML = gridHTML(data.results);
        wrap.firstElementChild?.classList.add("cover-grid");
        more.closest(".load-more-wrap")?.before(wrap.firstElementChild || wrap.firstChild || "");
        if (!data.results || data.results.length < 20) more.closest(".load-more-wrap")?.remove();
        else { more.disabled = false; more.textContent = "Muat Lebih Banyak"; }
      } catch (err) {
        more.disabled = false;
        more.textContent = "Muat Lebih Banyak";
        toast(err.message, true, "Gagal memuat halaman berikutnya");
      }
    });
  }
}

/* ── Search ──────────────────────────────────────────────────────── */

async function renderSearch() {
  const { params } = parseHash();
  const q = (params.get("q") || "").trim();
  if (!q) {
    appEl.innerHTML = emptyState("🔍", "Ketik kata kunci", "Cari judul manga, manhwa, atau manhua.");
    return;
  }
  setNavActive("all");
  $("#searchInput").value = q;

  appEl.innerHTML = sectionHead(`Pencarian: "${esc(q)}"`) +
    loadingNote("Mencari… request pertama bisa memakan 1–2 menit.") + skeletonGrid();

  try {
    const data = await api(`/api/search?query=${encodeURIComponent(q)}`);
    const body = data.results && data.results.length
      ? gridHTML(data.results)
      : emptyState("😕", "Tidak ditemukan", `Tidak ada hasil untuk "${q}". Coba kata kunci lain.`);
    appEl.innerHTML = sectionHead(`Pencarian: "${esc(q)}" · ${data.count} hasil`) + body;
  } catch (err) {
    toast(err.message, true, "Gagal mencari");
    appEl.innerHTML = sectionHead(`Pencarian: "${esc(q)}"`) + errorState(err);
  }
}

/* ── Detail komik ────────────────────────────────────────────────── */

let chapterAsc = false;

function chaptersHTML(chapters) {
  if (!chapters || !chapters.length) return `<div class="empty-chapters">Belum ada chapter.</div>`;
  const list = chapterAsc ? [...chapters].reverse() : chapters;
  return `
  <div class="chapters-list">
    ${list.map((c) => `
      <a class="chapter-row" href="#/baca/${encodeURIComponent(c.slug)}">
        <span class="ch-num">${esc(c.title)}</span>
        <span class="ch-date">${fmtDate(c.date)}</span>
      </a>`).join("")}
  </div>`;
}

async function renderDetail(slug) {
  setNavActive("all");
  appEl.innerHTML =
    `<div class="crumbs"><a href="#/">Beranda</a><span class="sep">/</span><span class="cur">…</span></div>` +
    loadingNote("Mengambil detail komik… request pertama bisa memakan 1–2 menit.") +
    `<div class="detail-hero sk-figure" style="aspect-ratio:auto;height:320px"></div>`;

  try {
    const c = await api(`/api/comic/${encodeURIComponent(slug)}`);
    const thumb = c.thumbnail ? imgThumb(c.thumbnail) : "";
    const statusChip = c.status
      ? `<span class="chip ${/completed/i.test(c.status) ? "" : "chip--green"}">${esc(c.status)}</span>`
      : "";
    const latest = c.chapters && c.chapters.length ? c.chapters[0] : null;
    const first = c.chapters && c.chapters.length ? c.chapters[c.chapters.length - 1] : null;
    const genres = (c.genres || [])
      .map((g) => `<a class="chip chip--genre" href="#/search?q=${encodeURIComponent(g)}">${esc(g)}</a>`)
      .join("");

    appEl.innerHTML = `
    <div class="crumbs"><a href="#/">Beranda</a><span class="sep">/</span><span class="cur">${esc(c.title)}</span></div>
    <div class="detail-hero">
      ${thumb ? `<div class="hero-bg" style="background-image:url('${thumb}')"></div>` : ""}
      <div class="detail-grid">
        <div class="detail-cover">${thumb ? `<img src="${thumb}" alt="${esc(c.title)}">` : ""}</div>
        <div class="detail-body">
          <h1 class="detail-title">${esc(c.title)}</h1>
          ${c.alternative_titles && c.alternative_titles.length ? `<p class="detail-alt">${esc(c.alternative_titles.join(" · "))}</p>` : ""}
          <div class="detail-meta">
            ${c.rating ? `<span class="rating-num"><svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>${esc(c.rating)}</span>` : ""}
            ${c.type ? `<span class="chip chip--accent">${esc(c.type)}</span>` : ""}
            ${statusChip}
            ${c.released ? `<span class="chip chip--muted">${esc(c.released)}</span>` : ""}
          </div>
          <div class="detail-actions">
            ${latest ? `<a class="btn btn-primary" href="#/baca/${encodeURIComponent(latest.slug)}">▶ Baca Chapter Terbaru</a>` : ""}
            ${first ? `<a class="btn btn-ghost" href="#/baca/${encodeURIComponent(first.slug)}">Baca dari Awal</a>` : ""}
          </div>
          ${c.synopsis ? `
          <div class="synopsis-box" id="synBox">
            <h3>Sinopsis</h3>
            <p class="synopsis-text">${esc(c.synopsis)}</p>
            <button class="synopsis-toggle" id="synToggle">Baca Selengkapnya ▾</button>
          </div>` : ""}
          ${genres ? `<div class="genre-chips">${genres}</div>` : ""}
        </div>
      </div>
    </div>
    <div class="chapters-panel">
      <div class="chapters-head">
        <h2>Daftar Chapter</h2>
        <span class="chapters-count">${(c.chapters || []).length} chapter</span>
        <button class="btn btn-ghost btn-sm" id="sortBtn">Urut: ${chapterAsc ? "Terlama" : "Terbaru"}</button>
      </div>
      <div id="chaptersBox">${chaptersHTML(c.chapters)}</div>
    </div>`;

    const syn = $("#synBox");
    if (syn) {
      $("#synToggle").addEventListener("click", () => {
        const open = syn.classList.toggle("is-open");
        $("#synToggle").textContent = open ? "Tutup ▴" : "Baca Selengkapnya ▾";
      });
    }
    $("#sortBtn").addEventListener("click", () => {
      chapterAsc = !chapterAsc;
      $("#sortBtn").textContent = `Urut: ${chapterAsc ? "Terlama" : "Terbaru"}`;
      $("#chaptersBox").innerHTML = chaptersHTML(c.chapters);
    });
  } catch (err) {
    toast(err.message, true, "Gagal memuat detail");
    appEl.innerHTML = `<div class="crumbs"><a href="#/">Beranda</a></div>` + errorState(err);
  }
}

/* ── Reader ──────────────────────────────────────────────────────── */

async function renderReader(slug) {
  setNavActive("all");
  const comicSlug = slug.split("-chapter-")[0] || slug;
  appEl.innerHTML = `
  <div class="reader-bar">
    <a class="btn btn-ghost btn-sm rb-back" href="#/komik/${encodeURIComponent(comicSlug)}">← Detail</a>
    <span class="rb-title">Memuat chapter…</span>
    <div class="rb-nav">
      <button class="btn btn-ghost btn-sm" id="chapterListBtn" title="Daftar chapter">☰ Daftar Chapter</button>
      <a class="btn btn-ghost btn-sm" id="prevBtn">← Sebelum</a>
      <a class="btn btn-ghost btn-sm" id="nextBtn">Berikut →</a>
    </div>
  </div>
  <div class="reader-backdrop" id="readerBackdrop"></div>
  <aside class="reader-sidebar" id="readerSidebar" aria-label="Daftar chapter">
    <div class="rs-head">
      <h3>Daftar Chapter</h3>
      <button class="rs-close" id="rsClose" aria-label="Tutup">×</button>
    </div>
    <div class="rs-body" id="rsBody"></div>
  </aside>
  ${loadingNote("Mengambil halaman chapter… request pertama bisa memakan 1–2 menit.")}
  <div class="reader-body"></div>`;

  /* Sidebar daftar chapter — jalan mandiri, tidak menunggu gambar */
  const rs = $("#readerSidebar");
  const rsBody = $("#rsBody");
  const bd = $("#readerBackdrop");
  const closeSidebar = () => {
    rs.classList.remove("open");
    bd.classList.remove("open");
  };
  $("#chapterListBtn").addEventListener("click", () => {
    const open = rs.classList.toggle("open");
    bd.classList.toggle("open", open);
  });
  $("#rsClose").addEventListener("click", closeSidebar);
  bd.addEventListener("click", closeSidebar);

  rsBody.innerHTML = `<div class="rs-empty">Memuat daftar chapter…</div>`;
  api(`/api/comic/${encodeURIComponent(comicSlug)}`)
    .then((c) => {
      const chapters = c.chapters || [];
      if (!chapters.length) {
        rsBody.innerHTML = `<div class="rs-empty">Belum ada chapter.</div>`;
        return;
      }
      rsBody.innerHTML = chapters.map((ch) => `
        <a class="rs-item ${ch.slug === slug ? "is-current" : ""}" href="#/baca/${encodeURIComponent(ch.slug)}">
          <span>${esc(ch.title)}</span>
          <span class="rs-date">${fmtDate(ch.date)}</span>
        </a>`).join("");
    })
    .catch((err) => {
      rsBody.innerHTML = `<div class="rs-empty">Gagal memuat daftar chapter.<br>${esc(err.message)}</div>`;
    });

  try {
    const ch = await api(`/api/chapter/${encodeURIComponent(slug)}`);
    if (!ch.images || !ch.images.length) {
      appEl.innerHTML = `
      <div class="reader-bar">
        <a class="btn btn-ghost btn-sm rb-back" href="#/komik/${encodeURIComponent(comicSlug)}">← Detail</a>
        <span class="rb-title">${esc(ch.title || slug)}</span>
      </div>` +
      emptyState("🖼️", "Gambar tidak ditemukan",
        "Halaman chapter tidak memiliki gambar. Kemungkinan struktur situs berubah — sesuaikan app/selectors.py.");
      return;
    }

    $(".reader-bar .rb-title").textContent = ch.title || slug;

    const prevSlug = ch.prev_chapter_url ? slugFromUrl(ch.prev_chapter_url) : "";
    const nextSlug = ch.next_chapter_url ? slugFromUrl(ch.next_chapter_url) : "";
    const prevHref = prevSlug ? `#/baca/${encodeURIComponent(prevSlug)}` : null;
    const nextHref = nextSlug ? `#/baca/${encodeURIComponent(nextSlug)}` : null;

    const prevBtn = $("#prevBtn");
    const nextBtn = $("#nextBtn");
    if (prevHref) prevBtn.setAttribute("href", prevHref); else prevBtn.removeAttribute("href");
    if (nextHref) nextBtn.setAttribute("href", nextHref); else nextBtn.removeAttribute("href");

    const pages = ch.images.map((u, i) => `
      <figure class="reader-page">
        <img src="${imgProxy(u)}" alt="Halaman ${i + 1}" loading="lazy"
             onerror="this.classList.add('img-broken'); this.src=''">
      </figure>`).join("");

    $(".reader-body").innerHTML =
      pages +
      `<p class="reader-page-num">1 / ${ch.images.length} · gunakan ← → untuk pindah chapter</p>`;

    const imgs = $$(".reader-page img");
    const counter = $(".reader-page-num");
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (e.isIntersecting) {
          const idx = imgs.indexOf(e.target);
          if (idx >= 0) counter.textContent =
            `${idx + 1} / ${ch.images.length} · gunakan ← → untuk pindah chapter`;
        }
      });
    }, { rootMargin: "-40% 0px -55% 0px" });
    imgs.forEach((img) => io.observe(img));

    window._readerNav = { prevHref, nextHref };
  } catch (err) {
    toast(err.message, true, "Gagal memuat chapter");
    $(".reader-body").innerHTML = errorState(err);
  }
}

/* ── Event wiring & init ─────────────────────────────────────────── */

function initEvents() {
  $("#searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("#searchInput").value.trim();
    if (q) navigate("#/search?q=" + encodeURIComponent(q));
  });

  document.addEventListener("click", (e) => {
    const tab = e.target.closest(".tab");
    if (tab) {
      const type = tab.dataset.tab;
      navigate(type === "all" ? "#/" : `#/?type=${type}`);
    }
  });

  document.addEventListener("keydown", (e) => {
    if (!window._readerNav || !/^#\/baca\//.test(location.hash)) return;
    if (e.target.matches("input, textarea")) return;
    if (e.key === "ArrowLeft" && window._readerNav.prevHref) location.hash = window._readerNav.prevHref;
    else if (e.key === "ArrowRight" && window._readerNav.nextHref) location.hash = window._readerNav.nextHref;
  });
}

function render() {
  const { segs } = parseHash();
  if (segs[0] === "komik" && segs[1]) { renderDetail(decodeURIComponent(segs[1])); return; }
  if (segs[0] === "baca" && segs[1]) { renderReader(decodeURIComponent(segs[1])); return; }
  if (segs[0] === "search") { renderSearch(); return; }
  renderHome();
}

function init() {
  initEvents();
  window.addEventListener("hashchange", render);
  render();
}

document.addEventListener("DOMContentLoaded", init);



