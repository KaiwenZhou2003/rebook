/* 智读伴侣前端：发现好书 / 书架 / 分层阅读 */
const $app = document.getElementById("app");

// ------------------------------------------------------------ 工具
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const init = { ...opts };
  if (opts.json !== undefined) {
    init.method = init.method || "POST";
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(opts.json);
  }
  // 发起了会调用大模型的任务：让顶栏的 token 计数立刻进入实时刷新
  if (init.method === "POST" && /\/(generate|digest)$/.test(path)) kickUsage();
  const r = await fetch(path, init);
  let data = null;
  try { data = await r.json(); } catch { /* 空响应 */ }
  if (!r.ok) throw new Error((data && data.detail) || `请求失败（${r.status}）`);
  return data;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isError ? 6000 : 2600);
}

function hue(str) {
  let h = 0;
  for (const ch of String(str)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

function coverHTML(b) {
  const h = hue(b.title + (b.author || ""));
  const fallback = `<div class="cover-text" style="background:linear-gradient(160deg,hsl(${h} 32% 38%),hsl(${(h + 30) % 360} 36% 24%))">
      <div class="ct-title">${esc(b.title)}</div><div class="ct-author">${esc(b.author || "")}</div></div>`;
  if (b.cover_url) {
    return `<div class="cover"><img src="/api/cover?url=${encodeURIComponent(b.cover_url)}" alt="" loading="lazy"
      onerror="this.parentNode.innerHTML=this.parentNode.dataset.fb" /></div>`.replace(
      'class="cover"', `class="cover" data-fb="${esc(fallback)}"`
    );
  }
  return `<div class="cover">${fallback}</div>`;
}

const wereadURL = (b) => (b.weread && b.weread.reader_link) ||
  `https://weread.qq.com/web/search/books?keyword=${encodeURIComponent(b.title)}`;
const wereadPct = (w) => (w && w.progress != null ? `${w.progress}%` : "");
const doubanURL = (b) =>
  b.douban_url || (b.meta && b.meta.douban_url) ||
  `https://search.douban.com/book/subject_search?search_text=${encodeURIComponent(b.title + " " + (b.author || "").split(/[（(]/)[0])}&cat=1001`;

// 视频讲解：跳到各平台针对这本书的搜索结果（只给能保证打得开的链接，不编具体视频地址）
const VIDEO_SITES = [
  ["B站", (k) => `https://search.bilibili.com/all?keyword=${k}`],
  ["抖音", (k) => `https://www.douyin.com/search/${k}`],
  ["小红书", (k) => `https://www.xiaohongshu.com/search_result?keyword=${k}`],
  ["YouTube", (k) => `https://www.youtube.com/results?search_query=${k}`],
];
function videoMenuHTML(b, small = true) {
  const short = String(b.title).split(/[：:]/)[0].trim() || b.title;
  const k = encodeURIComponent(`${short} 解读`);
  return `<details class="vmenu">
    <summary class="btn small ${small ? "ghost" : ""}">视频讲解 ▾</summary>
    <div class="vmenu-list">${VIDEO_SITES.map(([name, url]) =>
      `<a href="${url(k)}" target="_blank" rel="noopener">${name}</a>`).join("")}</div>
  </details>`;
}
// 同一时间只展开一个菜单，点别处收起
document.addEventListener("click", (e) => {
  document.querySelectorAll("details.vmenu[open]").forEach((d) => {
    if (!d.contains(e.target) || e.target.closest(".vmenu-list a")) d.open = false;
  });
});

function ratingTag(x) {
  if (x.douban_rating) {
    const v = x.douban_votes ? ` · ${x.douban_votes >= 10000 ? (x.douban_votes / 10000).toFixed(1) + "万" : x.douban_votes}人评价` : "";
    return x.douban_url
      ? `<span class="tag rating has-pop" tabindex="0" data-dburl="${esc(x.douban_url)}">豆瓣 ${esc(x.douban_rating)}${v} ›</span>`
      : `<span class="tag rating">豆瓣 ${esc(x.douban_rating)}${v}</span>`;
  }
  if (x.douban_found === false) return `<span class="tag" title="可能是外文书，或者书名有出入">豆瓣未收录</span>`;
  if (x.douban_found) return `<span class="tag">豆瓣评价人数不足</span>`;
  return "";
}

// ------------------------------------------------------------ 豆瓣热评浮层：鼠标停在评分上时显示
const commentCache = new Map(); // url -> Promise
const $pop = document.createElement("div");
$pop.className = "comment-pop";
$pop.hidden = true;
document.body.appendChild($pop);
let popAnchor = null, popShowTimer, popHideTimer;

function starsText(n) { return n ? "★".repeat(n) + "☆".repeat(5 - n) : ""; }

function loadComments(url) {
  if (!commentCache.has(url)) {
    const p = api(`/api/douban/comments?url=${encodeURIComponent(url)}`);
    p.catch(() => commentCache.delete(url)); // 失败了下次再试
    commentCache.set(url, p);
  }
  return commentCache.get(url);
}

function placePop(anchor) {
  const r = anchor.getBoundingClientRect();
  const w = Math.min(380, window.innerWidth - 24);
  $pop.style.width = w + "px";
  const left = Math.max(12, Math.min(r.left, window.innerWidth - w - 12));
  const below = window.innerHeight - r.bottom;
  $pop.style.left = left + "px";
  if (below >= 260 || below >= r.top) {
    $pop.style.top = r.bottom + 6 + "px"; $pop.style.bottom = "auto";
    $pop.style.maxHeight = Math.min(420, below - 18) + "px";
  } else {
    $pop.style.bottom = window.innerHeight - r.top + 6 + "px"; $pop.style.top = "auto";
    $pop.style.maxHeight = Math.min(420, r.top - 18) + "px";
  }
}

async function showPop(anchor) {
  popAnchor = anchor;
  const url = anchor.dataset.dburl;
  $pop.innerHTML = `<div class="cp-head">豆瓣热门短评</div><div class="cp-loading"><div class="spinner small"></div>正在从豆瓣读取…</div>`;
  $pop.hidden = false;
  placePop(anchor);
  try {
    const data = await loadComments(url);
    if (popAnchor !== anchor) return;
    const list = data.comments || [];
    $pop.innerHTML = `<div class="cp-head">豆瓣热门短评<a href="${esc(data.more_url)}" target="_blank" rel="noopener">看全部 →</a></div>
      ${list.length ? list.map((c) => `<div class="cp-item">
          <p>${esc(c.text)}</p>
          <div class="cp-meta">${c.stars ? `<span class="cp-stars">${starsText(c.stars)}</span>` : ""}
            <span>👍 ${c.votes}</span><span>${esc(c.user)}</span><span>${esc(c.date)}</span></div>
        </div>`).join("") : `<div class="cp-loading">这本书还没有短评</div>`}`;
  } catch (e) {
    if (popAnchor !== anchor) return;
    $pop.innerHTML = `<div class="cp-head">豆瓣热门短评</div><div class="cp-loading">${esc(e.message)}</div>`;
  }
  placePop(anchor);
}

function hidePop() { popAnchor = null; $pop.hidden = true; }

document.addEventListener("mouseover", (e) => {
  const a = e.target.closest(".has-pop");
  if (a) {
    clearTimeout(popHideTimer);
    if (a !== popAnchor) { clearTimeout(popShowTimer); popShowTimer = setTimeout(() => showPop(a), 250); }
  } else if (e.target.closest(".comment-pop")) {
    clearTimeout(popHideTimer);
  }
});
document.addEventListener("mouseout", (e) => {
  const from = e.target.closest(".has-pop, .comment-pop");
  if (!from) return;
  const to = e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest(".has-pop, .comment-pop");
  if (to) return;
  clearTimeout(popShowTimer);
  popHideTimer = setTimeout(hidePop, 200); // 留点时间让鼠标移进浮层
});
// 触屏或键盘：点一下评分也能打开 / 关闭
document.addEventListener("click", (e) => {
  const a = e.target.closest(".has-pop");
  if (a) { e.preventDefault(); popAnchor === a ? hidePop() : showPop(a); }
  else if (!e.target.closest(".comment-pop")) hidePop();
});
window.addEventListener("scroll", () => { if (!$pop.hidden && popAnchor) placePop(popAnchor); }, { passive: true });
window.addEventListener("hashchange", hidePop);

const STATUS = { want: "想读", reading: "在读", done: "读完" };

let shelfCache = [];
async function refreshShelf() {
  shelfCache = await api("/api/books");
  document.getElementById("shelf-count").textContent = shelfCache.length || "";
  return shelfCache;
}
const inShelf = (b) => shelfCache.find((x) => x.title === b.title && x.author === b.author);

// ------------------------------------------------------------ 路由
// 书籍页的"返回"回到进来之前的列表页（发现 / 领域 / 书架）
let lastList = { hash: "#/shelf", tab: "shelf", label: "返回书架" };
const LIST_LABEL = { discover: "返回搜索结果", domains: "返回领域书单", shelf: "返回书架" };

function route() {
  const hash = location.hash || "#/discover";
  const [, page, arg] = hash.split("/");
  if (page !== "read") leaveReader();
  if (page !== "book" && page !== "read") {
    const tab = ["discover", "domains", "shelf"].includes(page) ? page : "discover";
    lastList = { hash, tab, label: LIST_LABEL[tab] };
  }
  document.querySelectorAll(".tabs a").forEach((a) =>
    a.classList.toggle("active", a.dataset.tab === (["book", "read"].includes(page) ? lastList.tab : page || "discover"))
  );
  stopPolling();
  window.scrollTo(0, 0);
  if (page === "shelf") return renderShelf();
  if (page === "domains") return arg ? renderDomain(arg) : renderDomains();
  if (page === "book" && arg) return renderBook(Number(arg));
  if (page === "read" && arg) {
    const [, , , ch, b, nb, o, len] = hash.split("/");
    return renderRead(Number(arg), ch != null
      ? { ch: Number(ch), b: Number(b) || 0, nb: nb != null ? Number(nb) : 1, o: o != null ? Number(o) : null, len: Number(len) || 0 } : null);
  }
  return renderDiscover();
}
window.addEventListener("hashchange", route);

// ------------------------------------------------------------ 发现好书
const EXAMPLES = [
  "人为什么会做出非理性的决定",
  "想系统了解中国历史",
  "投资理财入门，不想被割韭菜",
  "怎样把文章写得更好",
  "理解人工智能到底是怎么回事",
  "活得更通透的哲学书",
];
let lastResult = JSON.parse(sessionStorage.getItem("lastResult") || "null");
let search = null; // 进行中的搜索
const PLACEHOLDER = "例如：我总是拖延，想从心理学角度理解自己";

async function renderDiscover() {
  $app.innerHTML = `
    <section class="hero">
      <h1>今天想读点什么？</h1>
      <p>随便说说你的兴趣、困惑或者一个关键词，我帮你找到那个领域里真正的经典。</p>
      <form class="search-box" id="search-form">
        <textarea id="q" rows="1" placeholder="${PLACEHOLDER}"></textarea>
        <button class="btn primary" type="submit" id="search-btn">找书</button>
      </form>
      <div class="chips" id="examples">${EXAMPLES.map((e) => `<button type="button" class="chip" data-q="${esc(e)}">${esc(e)}</button>`).join("")}</div>
    </section>
    <section id="results"></section>`;

  const form = document.getElementById("search-form");
  const q = document.getElementById("q");
  q.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  q.addEventListener("input", () => { q.style.height = "auto"; q.style.height = q.scrollHeight + "px"; });
  form.addEventListener("submit", (e) => { e.preventDefault(); doSearch(q.value); });
  document.querySelectorAll("#examples .chip").forEach((c) => c.addEventListener("click", () => doSearch(c.dataset.q)));

  setSearchBusy(!!search);
  await refreshShelf().catch(() => {});
  if (search) renderProgress();
  else if (lastResult) renderResults(lastResult);
}

function setSearchBusy(busy) {
  const btn = document.getElementById("search-btn");
  if (!btn) return;
  const q = document.getElementById("q");
  btn.disabled = busy;
  btn.classList.toggle("busy", busy);
  btn.innerHTML = busy ? `<span class="btn-spin"></span>找书中` : "找书";
  q.disabled = busy;
  q.placeholder = busy ? "正在为你找书，结果会出现在下面…" : PLACEHOLDER;
  document.getElementById("examples").hidden = busy;
}

// ---- 搜索进度
const SEARCH_STEPS = [
  ["think", "理解你想读什么", "揣摩你的真实意图，决定从哪几个方向找书"],
  ["write", "挑选公认的经典", "按口碑和地位挑书，排出阅读顺序"],
  ["douban", "去豆瓣核对评分和封面", "评分、评价人数都以豆瓣为准"],
  ["done", "整理成书单", ""],
];
const STAGE_ORDER = SEARCH_STEPS.map((s) => s[0]);
const EXPECT_BOOKS = 9;

function avgSearchSecs() {
  const xs = JSON.parse(localStorage.getItem("searchSecs") || "[]");
  return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 80;
}
function recordSearchSecs(sec) {
  const xs = JSON.parse(localStorage.getItem("searchSecs") || "[]");
  xs.push(sec);
  localStorage.setItem("searchSecs", JSON.stringify(xs.slice(-6)));
}

function searchPct(s, elapsed) {
  let p;
  if (s.stage === "think") p = 48 * (1 - Math.exp(-elapsed / Math.max(20, avgSearchSecs() * 0.35)));
  else if (s.stage === "write") p = 50 + 34 * Math.min(1, s.books.length / EXPECT_BOOKS);
  else if (s.stage === "douban") p = 86 + 12 * (s.dTotal ? s.dDone / s.dTotal : 0);
  else p = 100;
  s.pct = Math.max(s.pct || 0, p); // 进度条只进不退
  return s.pct;
}

function searchETA(s, elapsed) {
  let left;
  if (s.stage === "think") left = Math.max(avgSearchSecs() - elapsed, 25);
  else if (s.stage === "write") left = Math.max(EXPECT_BOOKS - s.books.length, 1) * 2.5 + 8;
  else if (s.stage === "douban") left = Math.max(s.dTotal - s.dDone, 0) * 1.2 + 2;
  else left = 0;
  if (s.stage === "think" && elapsed > avgSearchSecs() * 1.3) return "这次想得久一点，再稍等一下…";
  return left > 0 ? `预计还需约 ${left > 20 ? Math.round(left / 5) * 5 : Math.ceil(left)} 秒` : "马上就好";
}

function stepDetailHTML(key, s) {
  if (key === "think") {
    const t = s.thinking.replace(/\s+/g, " ").slice(-180);
    return t ? `<div class="sp-thought">${esc(t)}</div>` : `<div class="sp-sub">模型正在思考…</div>`;
  }
  if (key === "write") {
    return `<div class="sp-sub">${s.books.length ? `已选出 ${s.books.length} 本` : "正在下笔…"}</div>
      <div class="sp-books">${s.books.map((t, i) => `<span class="sp-book${i === s.books.length - 1 ? " new" : ""}">《${esc(t)}》</span>`).join("")}</div>`;
  }
  if (key === "douban") return `<div class="sp-sub">已核对 ${s.dDone} / ${s.dTotal} 本</div>`;
  return "";
}

function renderProgress() {
  const el = document.getElementById("results");
  if (!el || !search) return;
  el.innerHTML = `<div class="search-progress">
      <div class="sp-top">
        <div class="sp-query"><span>你想读</span>${esc(search.query)}</div>
        <button class="btn small ghost" id="sp-cancel">取消</button>
      </div>
      <div class="sp-bar"><div class="sp-fill" id="sp-fill"></div></div>
      <div class="sp-time"><span id="sp-elapsed"></span><span id="sp-eta"></span></div>
      <ol class="sp-steps" id="sp-steps"></ol>
    </div>
    <div class="grid skeleton-grid">${'<div class="sk-card"><div class="sk-cover"></div><div class="sk-lines"><i></i><i></i><i></i><i></i></div></div>'.repeat(4)}</div>`;
  document.getElementById("sp-cancel").addEventListener("click", () => search && search.ctrl.abort());
  updateProgress(true);
}

function updateProgress(stepsToo = true) {
  if (!search || !document.getElementById("sp-fill")) return;
  const s = search;
  const elapsed = (Date.now() - s.started) / 1000;
  document.getElementById("sp-fill").style.width = searchPct(s, elapsed).toFixed(1) + "%";
  const tok = activeTokens("recommend");
  document.getElementById("sp-elapsed").textContent =
    `已用时 ${Math.floor(elapsed)} 秒` + (tok ? ` · 已用约 ${fmtTok(tok)} tokens` : "");
  document.getElementById("sp-eta").textContent = searchETA(s, elapsed);
  if (!stepsToo) return;
  const cur = STAGE_ORDER.indexOf(s.stage);
  document.getElementById("sp-steps").innerHTML = SEARCH_STEPS.map(([key, name, desc], i) => {
    const st = i < cur ? "done" : i === cur ? "active" : "todo";
    return `<li class="${st}"><span class="dot">${st === "done" ? "✓" : ""}</span>
      <div class="sp-body"><div class="sp-name">${name}</div>
        ${st === "active" ? (desc ? `<div class="sp-desc">${desc}</div>` : "") + stepDetailHTML(key, s) : ""}
        ${st === "done" && key === "write" ? `<div class="sp-sub">选出 ${s.books.length} 本</div>` : ""}
      </div></li>`;
  }).join("") + (s.retry ? `<li class="note">连接有点不稳，已自动重试 ${s.retry} 次…</li>` : "");
}

function onSearchEvent(ev) {
  const s = search;
  if (!s) return;
  if (ev.type === "stage") { s.stage = ev.stage; if (ev.total) s.dTotal = ev.total; }
  else if (ev.type === "thinking") s.thinking = (s.thinking + ev.text).slice(-600);
  else if (ev.type === "book") s.books.push(ev.title);
  else if (ev.type === "douban") { s.dDone = ev.done; s.dTotal = ev.total; }
  else if (ev.type === "retry") { s.retry++; s.stage = "think"; s.books = []; }
  updateProgress();
}

async function doSearch(query) {
  query = query.trim();
  if (!query || search) return;
  search = { query, stage: "think", started: Date.now(), thinking: "", books: [], dDone: 0, dTotal: 0, retry: 0, pct: 0, ctrl: new AbortController() };
  const q = document.getElementById("q");
  if (q) { q.value = ""; q.style.height = "auto"; }
  setSearchBusy(true);
  renderProgress();
  kickUsage();
  const ticker = setInterval(() => updateProgress(false), 1000);
  const onPage = () => document.getElementById("search-form");
  try {
    const r = await fetch("/api/recommend/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }), signal: search.ctrl.signal,
    });
    if (!r.ok) {
      let d = null;
      try { d = await r.json(); } catch { /* 空 */ }
      throw new Error((d && d.detail) || `请求失败（${r.status}）`);
    }
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "", result = null;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i);
        buf = buf.slice(i + 2);
        if (!chunk.startsWith("data:")) continue;
        const ev = JSON.parse(chunk.slice(5));
        if (ev.type === "error") throw new Error(ev.message);
        if (ev.type === "done") result = ev.data;
        else onSearchEvent(ev);
      }
    }
    if (!result) throw new Error("连接中断了，请再试一次");
    recordSearchSecs((Date.now() - search.started) / 1000);
    search.stage = "done";
    updateProgress();
    lastResult = result;
    sessionStorage.setItem("lastResult", JSON.stringify(result));
    search = null;
    if (onPage()) {
      setSearchBusy(false);
      renderResults(result);
      document.getElementById("results").scrollIntoView({ behavior: "smooth", block: "start" });
    } else toast(`「${query}」的书单找好了，去「发现好书」看看`);
  } catch (e) {
    const aborted = e.name === "AbortError";
    search = null;
    if (onPage()) {
      setSearchBusy(false);
      const el = document.getElementById("results");
      if (aborted) {
        if (lastResult) renderResults(lastResult); else el.innerHTML = "";
        toast("已取消");
      } else {
        el.innerHTML = `<div class="cta error search-error"><h2>这次没找成</h2><p class="err">${esc(e.message)}</p>
          <button class="btn primary" id="retry-search">再试一次</button></div>`;
        document.getElementById("retry-search").addEventListener("click", () => doSearch(query));
      }
    }
    if (!aborted) toast(e.message, true);
  } finally {
    clearInterval(ticker);
  }
}

const TIERS = [
  ["入门经典", "从这里开始，门槛低、收获大"],
  ["核心经典", "这个领域绕不开的书"],
  ["进阶深读", "想再往深处走"],
  ["跨界视角", "换个学科看同一个问题，帮你破圈"],
];

function renderResults(data) {
  const el = document.getElementById("results");
  const { intent, books } = data.result;
  let html = `<div class="intent">
      <div class="q">你说：「${esc(data.query)}」</div>
      <div class="u">${esc(intent.understanding)}</div>
      <div class="angles">${(intent.angles || []).map((a) => `<span>${esc(a)}</span>`).join("")}</div>
    </div>`;
  for (const [tier, desc] of TIERS) {
    const group = books.filter((b) => b.tier === tier);
    if (!group.length) continue;
    html += `<div class="tier-title"><h3>${tier}</h3><span>${desc}</span></div>
      <div class="grid">${group.map((b) => bookCardHTML(b, books.indexOf(b))).join("")}</div>`;
  }
  el.innerHTML = html;
  bindCards(el, books);
}

// 发现页和领域书单共用的书卡片
function bookCardHTML(b, idx) {
  const owned = inShelf(b);
  const summary = b.summary || b.one_line;
  return `<article class="book-card">
    <a class="cover-link" href="javascript:void 0" data-view="${idx}" title="看这本书的概览">${coverHTML(b)}</a>
    <div class="body">
      <h4><a href="javascript:void 0" data-view="${idx}">${esc(b.title)}</a></h4>
      ${b.original_title ? `<div class="orig">${esc(b.original_title)}</div>` : ""}
      <div class="by">${esc(b.author)}${b.year ? " · " + esc(b.year) : ""}</div>
      <div class="tags">
        ${ratingTag(b)}
        ${b.category || b.subfield ? `<span class="tag">${esc(b.category || b.subfield)}</span>` : ""}
        ${b.difficulty ? `<span class="tag">${esc(b.difficulty)}</span>` : ""}
        ${b.has_chinese_edition === false ? `<span class="tag warm">暂无中文版</span>` : ""}
      </div>
      <p class="one-line">${esc(summary)}</p>
      <div class="reason"><b>推荐理由</b>${esc(b.reason)}</div>
      ${b.acclaim ? `<div class="acclaim">👍 ${esc(b.acclaim)}</div>` : ""}
      <div class="card-actions">
        <button class="btn small primary" data-view="${idx}">看概览</button>
        ${owned
          ? `<a class="btn small" href="#/book/${owned.id}">✓ 已在书架</a>`
          : `<button class="btn small" data-add="${idx}">＋ 书架</button>`}
        <a class="btn small ghost" href="${wereadURL(b)}" target="_blank" rel="noopener">微信读书</a>
        <a class="btn small ghost" href="${doubanURL(b)}" target="_blank" rel="noopener">豆瓣</a>
        ${videoMenuHTML(b)}
      </div>
    </div>
  </article>`;
}

function bindCards(el, books) {
  el.querySelectorAll("[data-add]").forEach((btn) =>
    btn.addEventListener("click", () => addFromCard(books[Number(btn.dataset.add)], btn))
  );
  el.querySelectorAll("[data-view]").forEach((btn) =>
    btn.addEventListener("click", (e) => { e.preventDefault(); openOverview(books[Number(btn.dataset.view)]); })
  );
}

function bookPayload(b, onShelf) {
  return {
    title: b.title, author: b.author, original_title: b.original_title || "", year: b.year || "",
    cover_url: b.cover_url || "", on_shelf: onShelf,
    meta: {
      category: b.category || b.subfield || "", difficulty: b.difficulty, douban_rating: b.douban_rating,
      one_line: b.one_line || "", summary: b.summary || "", reason: b.reason, acclaim: b.acclaim, tier: b.tier,
      douban_votes: b.douban_votes, douban_url: b.douban_url, douban_found: b.douban_found,
    },
  };
}

async function addFromCard(b, btn) {
  btn.disabled = true;
  try {
    const book = await api("/api/books", { json: bookPayload(b, true) });
    await refreshShelf();
    btn.outerHTML = `<a class="btn small" href="#/book/${book.id}">✓ 已在书架</a>`;
    toast(`《${b.title}》已加入书架`);
  } catch (e) {
    btn.disabled = false;
    toast(e.message, true);
  }
}

// 看概览：进入书籍页，但不放上书架（已在书架的直接打开）
async function openOverview(b) {
  try {
    const book = await api("/api/books", { json: bookPayload(b, false) });
    location.hash = `#/book/${book.id}`;
  } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------ 领域书单
async function renderDomains() {
  $app.innerHTML = `<div class="loading"><div class="spinner"></div></div>`;
  let list;
  try { list = await api("/api/domains"); }
  catch (e) { $app.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const pending = list.filter((d) => d.status === "none" || (d.status === "error" && !d.count));
  const busy = list.some((d) => d.status === "generating");

  $app.innerHTML = `
    <section class="domains-hero">
      <h1>领域书单</h1>
      <p>经济、金融、哲学、科学、计算机、AI……每个领域挑出公认最经典、被推荐最多的书。<br>不用知道从哪开始，按领域逛，把自己的知识地图一块块补全。</p>
      ${pending.length ? `<button class="btn primary" id="gen-all">生成全部 ${pending.length} 个领域的书单</button>
        <div class="sub">每个领域约 1~2 分钟，后台同时生成，可以先逛别的</div>` : ""}
    </section>
    <div class="domain-grid">${list.map(domainTileHTML).join("")}</div>`;

  const ga = document.getElementById("gen-all");
  if (ga) ga.addEventListener("click", async () => {
    ga.disabled = true;
    try {
      for (const d of pending) await api(`/api/domains/${d.id}/generate`, { json: {} });
      toast("已开始生成，好了会自动显示");
      renderDomains();
    } catch (e) { ga.disabled = false; toast(e.message, true); }
  });
  if (busy) {
    pollTimer = setInterval(async () => {
      try {
        const now = await api("/api/domains");
        const changed = now.some((d, i) => d.status !== list[i].status || d.count !== list[i].count);
        if (changed && location.hash === "#/domains") { stopPolling(); renderDomains(); }
      } catch { /* 下次再试 */ }
    }, 5000);
  }
}

function domainTileHTML(d) {
  const h = hue(d.name);
  const state = d.status === "generating"
    ? `<span class="tag warm">${d.count ? "正在补充…" : "正在挑书…"}</span>`
    : d.count ? `<span class="tag accent">${d.count} 本经典</span>`
    : d.status === "error" ? `<span class="tag warm">生成失败，点开重试</span>`
    : `<span class="tag">点开生成书单</span>`;
  return `<a class="domain-tile" href="#/domains/${d.id}">
    <div class="dt-head">
      <span class="dt-mark" style="background:hsl(${h} 30% 36%)">${esc(d.mark)}</span>
      <div><div class="dt-name">${esc(d.name)}</div><div class="dt-tag">${esc(d.tagline)}</div></div>
    </div>
    <div class="dt-covers">${d.covers.length
      ? d.covers.map((c) => coverHTML(c)).join("")
      : `<div class="dt-placeholder">${d.status === "generating" ? `<div class="spinner small"></div>` : "还没有书单"}</div>`}</div>
    <div class="dt-foot">${state}</div>
  </a>`;
}

let domainFilter = { id: "", sub: "" };

async function renderDomain(id) {
  let d;
  try { d = await api(`/api/domains/${id}`); }
  catch (e) { $app.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (domainFilter.id !== id) domainFilter = { id, sub: "" };
  // 第一次点开还没有书单：自动开始生成
  if (d.status === "none") {
    try { d = await api(`/api/domains/${id}/generate`, { json: {} }); }
    catch (e) { toast(e.message, true); }
  }
  await refreshShelf().catch(() => {});
  const res = d.result;
  const books = res ? res.books : [];
  const h = hue(d.name);

  let body = "";
  if (!res && d.status === "generating") {
    body = `<div class="loading"><div class="spinner"></div>
      <div>正在为「${esc(d.name)}」挑选这个领域公认的经典…</div>
      <div class="sub">挑书 + 去豆瓣核对评分，通常需要 3~5 分钟 · <span id="sec">0</span>s<span id="dom-tok"></span></div></div>`;
  } else if (!res) {
    body = `<div class="cta error"><h2>书单没有生成成功</h2><p class="err">${esc(d.error)}</p>
      <button class="btn primary" id="retry">重试</button></div>`;
  } else {
    const shown = domainFilter.sub ? books.filter((b) => b.subfield === domainFilter.sub) : books;
    const unrated = books.filter((b) => b.douban_found == null).length;
    body = `${unrated ? `<div class="soft-note">有 ${unrated} 本书的豆瓣评分暂时没查到（豆瓣限制了访问频率），过一阵再打开这个页面会自动补上。</div>` : ""}
      <div class="subfields">
        <button class="chip ${domainFilter.sub ? "" : "on"}" data-sub="">全部 ${books.length}</button>
        ${(res.subfields || []).map((s) => {
          const n = books.filter((b) => b.subfield === s).length;
          return n ? `<button class="chip ${domainFilter.sub === s ? "on" : ""}" data-sub="${esc(s)}">${esc(s)} ${n}</button>` : "";
        }).join("")}
      </div>`;
    for (const [tier, desc] of TIERS.slice(0, 3)) {
      const group = shown.filter((b) => b.tier === tier);
      if (!group.length) continue;
      body += `<div class="tier-title"><h3>${tier}</h3><span>${desc}</span></div>
        <div class="grid">${group.map((b) => bookCardHTML(b, books.indexOf(b))).join("")}</div>`;
    }
    const others = shown.filter((b) => !TIERS.slice(0, 3).some(([t]) => t === b.tier));
    if (others.length) body += `<div class="grid" style="margin-top:18px">${others.map((b) => bookCardHTML(b, books.indexOf(b))).join("")}</div>`;
    body += `<div class="more-box">${d.status === "generating"
      ? `<div class="spinner small"></div><span>正在补充更多经典… <span id="sec">0</span>s</span>`
      : `<button class="btn" id="more">再推荐 6 本</button><span class="muted">补充其他方向的经典，不会重复</span>`}
      ${d.error ? `<div class="err">${esc(d.error)}</div>` : ""}</div>`;
  }

  $app.innerHTML = `
    <a class="back" href="#/domains">← 全部领域</a>
    <div class="domain-head">
      <span class="dt-mark big" style="background:hsl(${h} 30% 36%)">${esc(d.mark)}</span>
      <div>
        <h1>${esc(d.name)}</h1>
        <div class="dh-tag">${esc(d.tagline)}</div>
        ${res && res.intro ? `<p class="dh-intro">${esc(res.intro)}</p>` : ""}
      </div>
    </div>
    ${body}`;

  bindCards($app, books);
  $app.querySelectorAll("[data-sub]").forEach((c) =>
    c.addEventListener("click", () => { domainFilter.sub = c.dataset.sub; renderDomain(id); })
  );
  const regen = async (more) => {
    try { await api(`/api/domains/${id}/generate`, { json: { more } }); renderDomain(id); }
    catch (e) { toast(e.message, true); }
  };
  const retry = document.getElementById("retry");
  if (retry) retry.addEventListener("click", () => regen(false));
  const more = document.getElementById("more");
  if (more) more.addEventListener("click", () => regen(true));

  if (d.status === "generating") {
    const started = d.updated_at ? d.updated_at * 1000 : Date.now();
    let n = 0;
    stopPolling();
    pollTimer = setInterval(async () => {
      const s = document.getElementById("sec");
      const dt = document.getElementById("dom-tok");
      if (dt) { const tok = activeTokens("domain", id); dt.textContent = tok ? ` · 已用约 ${fmtTok(tok)} tokens` : ""; }
      if (s) s.textContent = Math.max(0, Math.round((Date.now() - started) / 1000));
      if (++n % 4) return;
      try {
        const nd = await api(`/api/domains/${id}`);
        if (nd.status !== "generating") { stopPolling(); renderDomain(id); }
      } catch { /* 下次再试 */ }
    }, 1000);
  }
}

// ------------------------------------------------------------ 书架
let shelfFilter = "all";

async function renderShelf() {
  $app.innerHTML = `<div class="loading"><div class="spinner"></div></div>`;
  const [books, rev] = await Promise.all([refreshShelf(), api("/api/review").catch(() => null)]);

  const counts = { all: books.length, want: 0, reading: 0, done: 0 };
  books.forEach((b) => counts[b.status]++);
  const shown = shelfFilter === "all" ? books : books.filter((b) => b.status === shelfFilter);

  $app.innerHTML = `
    ${rev ? `<div class="review-card">
        <div class="lbl">${rev.kind === "weread" ? "今日回顾 · 你在微信读书划过的一句" : "今日回顾"} · 来自《${esc(rev.book_title)}》</div>
        <h3>${esc(rev.idea.title)}</h3>
        <p>${esc(rev.idea.idea)}</p>
        ${rev.idea.hook ? `<div class="hook">💡 ${esc(rev.idea.hook)}</div>` : ""}
        <p style="margin-top:10px"><a href="#/book/${rev.book_id}">回到这本书 →</a></p>
      </div>` : ""}
    <div class="shelf-head">
      <div class="filters">
        ${[["all", "全部"], ["reading", "在读"], ["want", "想读"], ["done", "读完"]].map(([k, v]) =>
          `<button data-f="${k}" class="${shelfFilter === k ? "active" : ""}">${v} ${counts[k] || ""}</button>`).join("")}
      </div>
      <div style="display:flex;gap:8px">
        <button class="btn" id="btn-weread" title="导入微信读书的书架、阅读进度和划线">📗 微信读书</button>
        <button class="btn" id="btn-add">＋ 手动添加</button>
        <label class="btn">导入 EPUB<input type="file" accept=".epub" id="epub-import" hidden /></label>
      </div>
    </div>
    <div id="wr-shelf-bar"></div>
    <form class="add-form" id="add-form" hidden>
      <input name="title" placeholder="书名（必填）" required />
      <input name="author" placeholder="作者" />
      <button class="btn primary" type="submit">添加</button>
    </form>
    ${shown.length
      ? `<div class="shelf-grid">${shown.map(shelfItemHTML).join("")}</div>`
      : `<div class="empty">${books.length ? "这个分类下还没有书" : "书架还是空的。去「发现好书」找几本，或者直接导入你手上的 EPUB。"}</div>`}`;

  document.querySelectorAll("[data-f]").forEach((b) =>
    b.addEventListener("click", () => { shelfFilter = b.dataset.f; renderShelf(); })
  );
  document.getElementById("btn-weread").addEventListener("click", openWeread);
  wereadBar();
  const form = document.getElementById("add-form");
  document.getElementById("btn-add").addEventListener("click", () => { form.hidden = !form.hidden; form.title.focus(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const b = await api("/api/books", { json: { title: form.title.value, author: form.author.value } });
      location.hash = `#/book/${b.id}`;
    } catch (err) { toast(err.message, true); }
  });
  document.getElementById("epub-import").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    toast("正在解析 EPUB…");
    try {
      const fd = new FormData();
      fd.append("file", f);
      const b = await api("/api/books/import-epub", { method: "POST", body: fd });
      location.hash = `#/book/${b.id}`;
    } catch (err) { toast(err.message, true); }
  });
}

function shelfItemHTML(b) {
  const d = { ready: ["已解读", "accent"], generating: ["解读中…", "warm"], error: ["解读失败", "warm"] }[b.digest_status];
  return `<a class="shelf-item" href="#/book/${b.id}">
    ${coverHTML(b)}
    <div class="t">${esc(b.title)}</div>
    <div class="a">${esc(b.author)}</div>
    <div class="s"><span class="tag">${STATUS[b.status]}</span>${d ? `<span class="tag ${d[1]}">${d[0]}</span>` : ""}${b.read_pct != null ? `<span class="tag" title="原文阅读进度">原文 ${pctText(b.read_pct)}</span>` : ""}${wereadPct(b.weread) ? `<span class="tag wr" title="微信读书阅读进度">微信读书 ${wereadPct(b.weread)}</span>` : ""}</div>
  </a>`;
}

// ------------------------------------------------------------ 书籍页
let pollTimer;
function stopPolling() { clearInterval(pollTimer); pollTimer = null; }

async function renderBook(id) {
  let b;
  try { b = await api(`/api/books/${id}`); }
  catch (e) { $app.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const m = b.meta || {};

  $app.innerHTML = `
    <a class="back" href="${lastList.hash}">← ${lastList.label}</a>
    <div class="book-head">
      ${coverHTML(b)}
      <div style="flex:1;min-width:0">
        <h1>${esc(b.title)}</h1>
        ${b.original_title ? `<div class="orig">${esc(b.original_title)}</div>` : ""}
        <div class="by">${esc(b.author)}${b.year ? " · " + esc(b.year) : ""}</div>
        <div class="meta-line">
          ${ratingTag(m)}
          ${m.category ? `<span class="tag">${esc(m.category)}</span>` : ""}
          ${m.difficulty ? `<span class="tag">${esc(m.difficulty)}</span>` : ""}
        </div>
        ${m.summary || m.one_line ? `<p class="book-summary">${esc(m.summary || m.one_line)}</p>` : ""}
        ${m.reason ? `<div class="reason" style="max-width:640px"><b>推荐理由</b>${esc(m.reason)}</div>` : ""}
        <div class="actions">
          ${b.has_epub ? `<a class="btn small primary" href="#/read/${b.id}">📖 ${b.reading ? "继续读原文" : "读原文"}</a>` : ""}
          ${b.on_shelf
            ? `<select id="status">${Object.entries(STATUS).map(([k, v]) =>
                `<option value="${k}" ${b.status === k ? "selected" : ""}>${v}</option>`).join("")}</select>`
            : `<button class="btn small primary" id="to-shelf">＋ 加入书架</button>`}
          <a class="btn small" href="${wereadURL(b)}" target="_blank" rel="noopener">${b.weread && b.weread.reader_link ? "在微信读书打开" : "在微信读书读原文"}</a>
          <a class="btn small" href="${doubanURL(b)}" target="_blank" rel="noopener">豆瓣</a>
          ${videoMenuHTML(b, false)}
          ${b.digest_status === "ready" ? `<button class="btn small ghost" id="regen">重新生成解读</button>` : ""}
          ${b.on_shelf ? `<button class="btn small ghost danger" id="del">移出书架</button>` : ""}
        </div>
        <label class="epub-drop ${b.has_epub ? "has" : ""}" id="epub-drop">
          <input type="file" accept=".epub" id="epub-up" hidden />
          <span class="ed-icon">${b.has_epub ? "✓" : "⇣"}</span>
          <span class="ed-text">${b.has_epub
            ? `已导入原文 · ${fmtChars(b.epub_chars)}<span class="muted">　拖入新的 EPUB 可以替换</span>`
            : `把 EPUB 文件拖到这里，导入原文<span class="muted">　或点击选择文件</span>`}</span>
          <button type="button" class="btn small ghost" id="copy-title" title="方便你去别处搜索这本书">复制书名</button>
        </label>
        ${b.reading ? `<div class="read-info">
          <div class="ri-bar"><i style="width:${(b.reading.pct * 100).toFixed(1)}%"></i></div>
          <span>读到 <b>${esc(b.reading.ch_title || "")}</b> · ${pctText(b.reading.pct)}</span>
          <span>累计读了 ${fmtDur(b.reading.seconds)}${b.reading.days > 1 ? `，${b.reading.days} 天` : ""}</span>
          <span>上次 ${fmtAgo(b.reading.updated_at)}</span>
        </div>` : ""}
        ${b.weread ? `<div class="read-info wr-info">
          ${b.weread.progress != null ? `<div class="ri-bar"><i style="width:${Math.min(100, b.weread.progress)}%"></i></div>` : ""}
          <span>微信读书${b.weread.finished ? " <b>已读完</b>" : b.weread.progress != null ? ` 读到 <b>${b.weread.progress}%</b>` : ""}</span>
          ${b.weread.reading_seconds ? `<span>累计读了 ${fmtDur(b.weread.reading_seconds)}</span>` : ""}
          ${b.weread.last_read ? `<span>上次 ${fmtAgo(b.weread.last_read)}</span>` : ""}
        </div>` : ""}
      </div>
    </div>
    ${b.has_epub && b.digest_status === "ready" && b.digest_source !== "epub"
      ? `<div class="epub-hint">原文已导入。现在这份解读是根据 AI 的记忆生成的，基于原文重新生成会更准确（书越厚越久，约 5~10 分钟）。
          <button class="btn small primary" id="regen-epub">基于原文重新生成</button></div>` : ""}
    <div id="wr-notes"></div>
    <div id="digest-area"></div>`;

  if (b.weread) renderWereadNotes(b);
  const statusSel = document.getElementById("status");
  if (statusSel) statusSel.addEventListener("change", async (e) => {
    await api(`/api/books/${id}`, { method: "PATCH", json: { status: e.target.value } });
    toast(`已标记为「${STATUS[e.target.value]}」`);
  });
  const toShelf = document.getElementById("to-shelf");
  if (toShelf) toShelf.addEventListener("click", async () => {
    await api(`/api/books/${id}`, {
      method: "PATCH", json: { on_shelf: true, status: b.digest_status === "none" ? "want" : "reading" },
    });
    await refreshShelf();
    toast(`《${b.title}》已加入书架`);
    renderBook(id);
  });
  currentBook = b;
  if (chat.bookId === b.id) { chat.book = b; if (chat.open) renderChat(); }
  syncChatFab();
  document.getElementById("epub-up").addEventListener("change", (e) => {
    if (e.target.files[0]) uploadEpubTo(b, e.target.files[0]);
  });
  document.getElementById("copy-title").addEventListener("click", async (e) => {
    e.preventDefault();
    try { await navigator.clipboard.writeText(b.title); toast(`已复制「${b.title}」`); }
    catch { toast("复制失败，请手动选中书名复制", true); }
  });
  const regenEpub = document.getElementById("regen-epub");
  if (regenEpub) regenEpub.addEventListener("click", () => startDigest(id));
  const del = document.getElementById("del");
  if (del) del.addEventListener("click", async () => {
    if (!confirm(`确定把《${b.title}》移出书架吗？解读和笔记也会一起删除。`)) return;
    await api(`/api/books/${id}`, { method: "DELETE" });
    location.hash = "#/shelf";
  });
  const regen = document.getElementById("regen");
  if (regen) regen.addEventListener("click", () => {
    if (confirm("重新生成会覆盖当前解读（笔记保留），确定吗？")) startDigest(id);
  });

  renderDigestArea(b);
}

// ------------------------------------------------------------ EPUB 拖入导入
let currentBook = null; // 当前打开的书籍页
let importing = false;

async function uploadEpubTo(b, file) {
  if (importing) return;
  importing = true;
  const zone = document.getElementById("epub-drop");
  if (zone) { zone.classList.add("busy"); zone.querySelector(".ed-text").textContent = `正在解析《${b.title}》的原文…`; }
  try {
    const fd = new FormData();
    fd.append("file", file);
    const nb = await api(`/api/books/${b.id}/epub`, { method: "POST", body: fd });
    // 还没有解读的话，直接基于原文开始生成
    if (["none", "error"].includes(nb.digest_status) && (await statusOK())) {
      await api(`/api/books/${b.id}/digest`, { method: "POST" });
      toast(`原文已导入（约 ${fmtChars(nb.epub_chars)}），开始基于原文生成解读`);
    } else toast(`原文已导入（约 ${fmtChars(nb.epub_chars)}）`);
  } catch (err) { toast(err.message, true); }
  importing = false;
  if (location.hash === `#/book/${b.id}`) renderBook(b.id);
}

const fmtChars = (n) => (n >= 10000 ? `${Math.round(n / 10000)} 万字` : `${n} 字`);

async function statusOK() {
  try { return (await api("/api/status")).configured; } catch { return false; }
}

async function importNewEpub(file) {
  if (importing) return;
  importing = true;
  toast("正在解析 EPUB…");
  try {
    const fd = new FormData();
    fd.append("file", file);
    const b = await api("/api/books/import-epub", { method: "POST", body: fd });
    await refreshShelf().catch(() => {});
    toast(`已导入《${b.title}》`);
    location.hash = `#/book/${b.id}`;
  } catch (err) { toast(err.message, true); }
  importing = false;
}

// 整个页面都能拖入：在书籍页就导入到这本书，在其他页面就按文件里的书名建一本（或对上已有的书）
const $drop = document.createElement("div");
$drop.className = "drop-overlay";
$drop.hidden = true;
document.body.appendChild($drop);
let dragDepth = 0;
const hasFiles = (e) => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes("Files");
const onBookPage = () => currentBook && location.hash === `#/book/${currentBook.id}`;

window.addEventListener("dragenter", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  if (dragDepth++ === 0) {
    $drop.innerHTML = `<div class="do-box"><div class="do-icon">⇣</div>
      <div>${onBookPage() ? `松开即可导入《${esc(currentBook.title)}》的原文` : "松开即可导入这本书（自动识别书名）"}</div>
      <div class="do-sub">只支持 .epub 文件</div></div>`;
    $drop.hidden = false;
  }
});
window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("dragleave", (e) => {
  if (!hasFiles(e)) return;
  if (--dragDepth <= 0) { dragDepth = 0; $drop.hidden = true; }
});
window.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault(); // 不让浏览器直接打开文件
  dragDepth = 0;
  $drop.hidden = true;
  const f = [...e.dataTransfer.files].find((x) => /\.epub$/i.test(x.name));
  if (!f) return toast("只支持 .epub 文件", true);
  if (onBookPage()) uploadEpubTo(currentBook, f);
  else importNewEpub(f);
});

function renderDigestArea(b) {
  const area = document.getElementById("digest-area");
  if (!area) return;
  if (b.digest_status === "ready" && b.digest) return renderReader(area, b);
  if (b.digest_status === "generating") return renderGenerating(area, b);

  const src = b.has_epub
    ? "将基于你导入的原文生成（更准确，书越厚耗时越长）"
    : "将基于 AI 对这本书的了解生成，经典书效果很好；冷门书建议先导入 EPUB 原文";
  area.innerHTML = `<div class="cta ${b.digest_status === "error" ? "error" : ""}">
    ${b.digest_status === "error"
      ? `<h2>解读没有生成成功</h2><p class="err">${esc(b.digest_error)}</p>`
      : `<h2>开始读这本书</h2><p>我会把这本书拆成几层：一分钟抓核心 → 作者的逻辑主线 → 核心观点（配故事和记忆钩子）→ 结构脉络 → 思想地图。你可以在任何一层停下。</p>`}
    <button class="btn primary" id="gen">${b.digest_status === "error" ? "重试" : "生成分层解读"}</button>
    <div class="src">${src}</div>
  </div>`;
  document.getElementById("gen").addEventListener("click", () => startDigest(b.id));
}

async function startDigest(id) {
  kickUsage();
  try {
    const b = await api(`/api/books/${id}/digest`, { method: "POST" });
    renderBook(b.id);
  } catch (e) { toast(e.message, true); }
}

const GEN_STEPS = ["梳理全书结构", "提炼论证主线", "挑出核心观点和故事", "设计记忆钩子", "画思想地图"];
function renderGenerating(area, b) {
  const started = Date.now();
  area.innerHTML = `<div class="cta gen-panel"><div class="spinner"></div>
    <h2>正在为你拆解这本书</h2>
    <p>${b.has_epub ? "正在通读原文" : "正在回忆这本书的内容"}，通常需要 3~6 分钟。可以先去做别的，回来再看。</p>
    <div class="steps">${GEN_STEPS.map((s, i) => `<div data-i="${i}">○ ${s}</div>`).join("")}</div>
    <div class="src" id="elapsed"></div></div>`;
  const tick = () => {
    const sec = Math.round((Date.now() - started) / 1000);
    const el = document.getElementById("elapsed");
    if (!el) return;
    const tok = activeTokens("digest", b.id);
    el.textContent = `已用时 ${sec}s` + (tok ? ` · 已用约 ${fmtTok(tok)} tokens` : "");
    const k = Math.min(Math.floor(sec / 60), GEN_STEPS.length - 1);
    area.querySelectorAll(".steps div").forEach((d, i) => {
      d.className = i <= k ? "on" : "";
      d.textContent = (i < k ? "✓ " : i === k ? "◉ " : "○ ") + GEN_STEPS[i];
    });
  };
  tick();
  stopPolling();
  let n = 0;
  pollTimer = setInterval(async () => {
    tick();
    if (++n % 4) return;
    try {
      const nb = await api(`/api/books/${b.id}`);
      if (nb.digest_status !== "generating") { stopPolling(); renderBook(b.id); }
    } catch { /* 下次再试 */ }
  }, 1000);
}

// ------------------------------------------------------------ 分层阅读
const LAYERS = [
  ["l1", "一分钟", "1 分钟"],
  ["l2", "逻辑主线", "3 分钟"],
  ["l3", "核心观点", "10 分钟"],
  ["l4", "结构脉络", "3 分钟"],
  ["l5", "思想地图", "总览"],
  ["l6", "延伸", "按需"],
  ["l7", "我的笔记", ""],
];

function renderReader(area, b) {
  const d = b.digest;
  const om = d.one_minute || {};
  const flow = d.logic_flow || [];
  const ideas = d.key_ideas || [];
  const colors = ["#2f5d50", "#b4572f", "#a07a2c", "#4a6a8f", "#7a5a8c", "#5d7a3a"];

  area.innerHTML = `<div class="reader">
    <nav class="layer-nav">
      ${LAYERS.map(([id, name, tm], i) => `<a href="#${id}" data-l="${id}"><span>${i + 1}. ${name}</span><span class="tm">${tm}</span></a>`).join("")}
      <div class="src-note">${b.digest_source === "epub" ? "📖 基于你导入的原文生成" : "🧠 基于 AI 对这本书的了解生成"}</div>
    </nav>
    <div>
      ${d.confidence_note ? `<div class="confidence">⚠️ ${esc(d.confidence_note)}</div>` : ""}

      <section class="layer" id="l1">
        <div class="layer-head"><span class="no">第 1 层</span><h2>一分钟抓住核心</h2></div>
        <div class="core">
          <p class="sentence">${esc(om.core_sentence)}</p>
          <div class="qa">
            <div class="k">核心问题</div><p class="v">${esc(om.question)}</p>
            <div class="k">作者的答案</div><p class="v">${esc(om.answer)}</p>
            ${om.who_should_read ? `<div class="k">适合谁读</div><p class="v">${esc(om.who_should_read)}</p>` : ""}
          </div>
          ${om.hook ? `<div class="hook-box"><span class="ic">💡</span><span>${esc(om.hook)}</span></div>` : ""}
        </div>
      </section>

      <section class="layer" id="l2">
        <div class="layer-head"><span class="no">第 2 层</span><h2>作者的逻辑主线</h2><span class="desc">跟着作者的思路走一遍</span></div>
        <div class="flow">${flow.map((s, i) => `
          <div class="flow-step">
            <div class="dot-col"><div class="dot">${i + 1}</div>${i < flow.length - 1 ? `<div class="rail"></div>` : ""}</div>
            <div>
              <div class="flow-card">
                <div class="lbl">${esc(s.label)}</div>
                <div class="pt">${esc(s.point)}</div>
                <p class="why">${esc(s.reasoning)}</p>
              </div>
              ${i < flow.length - 1 && s.connector ? `<span class="connector">↓ ${esc(s.connector)}</span>` : `<div style="height:14px"></div>`}
            </div>
          </div>`).join("")}
        </div>
      </section>

      <section class="layer" id="l3">
        <div class="layer-head"><span class="no">第 3 层</span><h2>核心观点</h2><span class="desc">每个观点都配了故事和记忆钩子</span></div>
        <div class="ideas">${ideas.map((it, i) => `
          <article class="idea">
            <div class="idea-top">
              <div class="n">观点 ${i + 1} / ${ideas.length}</div>
              <h3>${esc(it.title)}</h3>
              <p>${esc(it.idea)}</p>
            </div>
            ${it.hook ? `<div class="hook-box"><span class="ic">💡</span><span>${esc(it.hook)}</span></div>` : ""}
            <div class="idea-rows">
              <div class="idea-row"><div class="k">作者怎么想到的</div><p class="v">${esc(it.how_derived)}</p></div>
              <div class="idea-row story"><div class="k">书中的故事</div><p class="v">${esc(it.story)}</p></div>
              ${it.counterintuitive ? `<div class="idea-row"><div class="k">反直觉之处</div><p class="v">${esc(it.counterintuitive)}</p></div>` : ""}
              ${it.apply ? `<div class="idea-row"><div class="k">怎么用</div><p class="v">${esc(it.apply)}</p></div>` : ""}
            </div>
          </article>`).join("")}
        </div>
      </section>

      <section class="layer" id="l4">
        <div class="layer-head"><span class="no">第 4 层</span><h2>结构脉络</h2><span class="desc">每一部分在全书里起什么作用</span></div>
        <div class="chapters">${(d.chapters || []).map((c) => `
          <div class="chapter"><h4>${esc(c.title)}</h4><p>${esc(c.gist)}</p><div class="role">→ ${esc(c.role)}</div></div>`).join("")}
        </div>
      </section>

      <section class="layer" id="l5">
        <div class="layer-head"><span class="no">第 5 层</span><h2>思想地图</h2><span class="desc">一张图装下整本书</span></div>
        <div class="mindmap">
          <div class="mm-root">${esc(d.mind_map?.root || b.title)}</div>
          <div class="mm-stem"></div>
          <div class="mm-branches">${(d.mind_map?.branches || []).map((br, i) => `
            <div class="mm-branch" style="--c:${colors[i % colors.length]}">
              <h4>${esc(br.name)}</h4>
              ${(br.children || []).map((c) => `<div class="mm-child"><div class="cn">${esc(c.name)}</div>
                <div class="lv">${(c.leaves || []).map((l) => `<span>${esc(l)}</span>`).join("")}</div></div>`).join("")}
            </div>`).join("")}
          </div>
        </div>
      </section>

      <section class="layer" id="l6">
        <div class="layer-head"><span class="no">第 6 层</span><h2>延伸</h2></div>
        <div class="extra-grid">
          ${(d.quotes || []).length ? `<div class="panel full"><h4>金句</h4>${d.quotes.map((q) =>
            `<p class="quote">${esc(q.text)}</p><p class="quote-note">${esc(q.note)}</p>`).join("")}</div>` : ""}
          ${d.author_context ? `<div class="panel"><h4>作者与时代</h4><p style="margin:0;font-size:14.5px">${esc(d.author_context)}</p></div>` : ""}
          ${(d.critiques || []).length ? `<div class="panel"><h4>局限与争议</h4><ul>${d.critiques.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>` : ""}
          ${(d.connections || []).length ? `<div class="panel full"><h4>接着读什么</h4><ul>${d.connections.map((c) =>
            `<li><b>${esc(c.book)}</b>：${esc(c.relation)}</li>`).join("")}</ul></div>` : ""}
          ${d.takeaway ? `<div class="takeaway panel full"><span class="lbl">如果只带走一件事</span>${esc(d.takeaway)}</div>` : ""}
        </div>
      </section>

      <section class="layer note-box" id="l7">
        <div class="layer-head"><span class="no">第 7 层</span><h2>我的笔记</h2><span class="desc">用自己的话写下来，最能帮你记住</span></div>
        <textarea id="note" placeholder="这本书让我想到了……  我最认同 / 最不认同的是……  我打算这样用……">${esc(b.note)}</textarea>
        <div class="hint" id="note-hint">自动保存</div>
        <div style="margin-top:18px">${b.status !== "done" ? `<button class="btn primary" id="mark-done">✓ 我读完了</button>` : `<span class="tag accent">已读完</span>`}</div>
      </section>
    </div>
  </div>`;

  // 笔记自动保存
  const note = document.getElementById("note"), hint = document.getElementById("note-hint");
  let saveTimer;
  note.addEventListener("input", () => {
    hint.textContent = "正在输入…";
    clearTimeout(saveTimer);
    saveTimer = setTimeout(async () => {
      await api(`/api/books/${b.id}`, { method: "PATCH", json: { note: note.value } });
      hint.textContent = "已保存";
    }, 800);
  });
  const done = document.getElementById("mark-done");
  if (done) done.addEventListener("click", async () => {
    await api(`/api/books/${b.id}`, { method: "PATCH", json: { status: "done" } });
    toast("读完一本 🎉");
    renderBook(b.id);
  });

  // 左侧导航：点击平滑滚动 + 当前层高亮
  const links = area.querySelectorAll(".layer-nav a");
  links.forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    document.getElementById(a.dataset.l).scrollIntoView({ behavior: "smooth" });
  }));
  const obs = new IntersectionObserver((entries) => {
    entries.forEach((en) => {
      if (en.isIntersecting) links.forEach((a) => a.classList.toggle("active", a.dataset.l === en.target.id));
    });
  }, { rootMargin: "-30% 0px -60% 0px" });
  area.querySelectorAll(".layer").forEach((s) => obs.observe(s));
  if (b.has_epub) injectDigestLinks(area, b);
}

// ------------------------------------------------------------ Token 用量
const TASK_NAME = { recommend: "找书", domain: "领域书单", digest: "解读", chat: "问答", other: "其他" };
let usageState = { active: [], today: { total: 0, calls: 0 }, all: { total: 0, calls: 0 }, recent: [] };
let usageTimer = null;
const fmtTok = (n) => {
  n = Number(n || 0);
  return n >= 10000 ? `${(n / 10000).toFixed(n >= 1e6 ? 0 : 1)} 万` : n.toLocaleString();
};
const activeFor = (task, ref) => usageState.active.filter((a) => a.task === task && (ref == null || a.ref === String(ref)));
const activeTokens = (task, ref) => activeFor(task, ref).reduce((t, a) => t + a.total_tokens, 0);

const $usage = document.getElementById("usage");
const $usagePanel = document.getElementById("usage-panel");

async function refreshUsage() {
  try { usageState = await api("/api/usage"); } catch { /* 下次再试 */ }
  renderUsageChip();
  if (!$usagePanel.hidden) renderUsagePanel();
  if (typeof updateProgress === "function") updateProgress(false);
  clearTimeout(usageTimer);
  usageTimer = setTimeout(refreshUsage, usageState.active.length ? 2000 : 20000);
}
// 刚发起任务时立刻切到快速刷新
function kickUsage() { clearTimeout(usageTimer); usageTimer = setTimeout(refreshUsage, 1200); }

function renderUsageChip() {
  const act = usageState.active;
  $usage.classList.toggle("live", act.length > 0);
  $usage.innerHTML = act.length
    ? `<span class="u-dot"></span>生成中 · 约 ${fmtTok(act.reduce((t, a) => t + a.total_tokens, 0))} tokens`
    : `今日 ${fmtTok(usageState.today.total)} tokens`;
}

function renderUsagePanel() {
  const u = usageState;
  const t = (ts) => new Date(ts * 1000).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  $usagePanel.innerHTML = `
    ${u.active.length ? `<div class="up-sec"><div class="up-h">正在进行 <span class="muted">实时估算，完成后以平台返回的为准</span></div>
      ${u.active.map((a) => `<div class="up-live">
        <div><b>${TASK_NAME[a.task] || a.task}</b> · ${esc(a.label)}</div>
        <div class="muted">模型：${esc(a.provider_name)} · ${esc(a.model)}</div>
        <div class="muted">已用时 ${a.elapsed}s · ${a.phase === "writing" ? "正在输出" : "正在思考"} ·
          约 <b class="tok">${fmtTok(a.total_tokens)}</b> tokens（输入 ${fmtTok(a.prompt_tokens)} · 输出 ${fmtTok(a.completion_tokens)}）</div>
      </div>`).join("")}</div>` : ""}
    <div class="up-sec up-stats">
      <div><span class="muted">今日</span><b>${fmtTok(u.today.total)}</b><span class="muted">${u.today.calls} 次调用</span></div>
      <div><span class="muted">累计</span><b>${fmtTok(u.all.total)}</b><span class="muted">${u.all.calls} 次调用</span></div>
      <div><span class="muted">累计思考</span><b>${fmtTok(u.all.reasoning)}</b><span class="muted">占输出 ${u.all.completion ? Math.round(u.all.reasoning / u.all.completion * 100) : 0}%</span></div>
    </div>
    <div class="up-sec"><div class="up-h">最近调用</div>
      ${u.recent.length ? `<table class="up-table"><thead><tr><th>时间</th><th>任务</th><th>模型</th><th>输入</th><th>输出<span class="muted">(含思考)</span></th><th>合计</th></tr></thead><tbody>
        ${u.recent.map((r) => `<tr class="${r.ok ? "" : "fail"}">
          <td>${t(r.ts)}</td>
          <td><div>${TASK_NAME[r.task] || r.task}${r.ok ? "" : ` <span class="flag warm">失败</span>`}${r.estimated ? ` <span class="flag">估算</span>` : ""}</div><div class="muted lbl">${esc(r.label)}</div></td>
          <td><div>${esc(providerName(r.provider))}</div><div class="muted lbl">${esc(r.model)}</div></td>
          <td>${fmtTok(r.prompt_tokens)}</td>
          <td>${fmtTok(r.completion_tokens)}${r.reasoning_tokens ? `<div class="muted">思考 ${fmtTok(r.reasoning_tokens)}</div>` : ""}</td>
          <td><b>${fmtTok(r.total_tokens)}</b></td></tr>`).join("")}
      </tbody></table>` : `<div class="muted">还没有调用记录</div>`}
    </div>`;
}

$usage.addEventListener("click", (e) => {
  e.stopPropagation();
  $usagePanel.hidden = !$usagePanel.hidden;
  if (!$usagePanel.hidden) { renderUsagePanel(); refreshUsage(); }
});
document.addEventListener("click", (e) => {
  if (!$usagePanel.hidden && !e.target.closest("#usage-panel")) $usagePanel.hidden = true;
});

// ------------------------------------------------------------ 模型设置
let providerList = [];
let currentModel = null;
const providerName = (id) => (providerList.find((p) => p.id === id) || {}).name || id || "";

function renderModelBtn(c) {
  currentModel = c;
  const btn = document.getElementById("model-btn");
  btn.classList.toggle("warn", !c.configured);
  btn.innerHTML = c.configured ? `<span class="mb-dot"></span>${esc(c.provider_name)} · ${esc(c.model)}` : "⚙ 配置模型";
  document.getElementById("config-banner").hidden = c.configured;
}

async function openSettings() {
  const $s = document.getElementById("settings");
  let data;
  try { data = await api("/api/settings"); } catch (e) { toast(e.message, true); return; }
  providerList = data.providers;
  const cur = data.current;
  $s.innerHTML = `<div class="modal" role="dialog" aria-label="模型设置">
    <div class="m-head"><h2>模型设置</h2><button class="btn small ghost" id="set-close">✕</button></div>
    ${cur.configured ? `<div class="m-cur">正在使用：<b>${esc(cur.provider_name)} · ${esc(cur.model)}</b><span class="muted">（${esc(cur.vendor)} · Key ${esc(cur.key_masked)}）</span></div>` : ""}
    <label class="m-label">API Key</label>
    <input id="set-key" type="password" autocomplete="off" spellcheck="false"
      placeholder="${cur.configured ? "留空就继续用现在的 Key；粘贴新 Key 会自动识别厂商" : "粘贴你的 API Key，会自动识别是哪家的"}" />
    <div class="m-line" id="detect-line"></div>
    <div class="m-row">
      <div><label class="m-label">厂商</label>
        <select id="set-provider">${providerList.map((p) => `<option value="${p.id}" ${p.id === cur.provider ? "selected" : ""}>${esc(p.name)}（${esc(p.vendor)}）</option>`).join("")}</select></div>
      <div><label class="m-label">模型</label>
        <select id="set-model"><option value="">先验证 Key…</option></select>
        <input id="set-model-text" placeholder="输入模型名称，如 deepseek-chat" hidden /></div>
    </div>
    <div class="m-line" id="verify-line"></div>
    <div class="m-foot">
      <span class="muted m-note">Key 只保存在你电脑上的 .env 文件里。识别只看 Key 的格式，不联网；验证时只发给你选的那一家。</span>
      <button class="btn primary" id="set-save">保存</button>
    </div>
  </div>`;
  $s.hidden = false;

  const $key = document.getElementById("set-key"), $prov = document.getElementById("set-provider");
  const $model = document.getElementById("set-model"), $modelText = document.getElementById("set-model-text");
  const $det = document.getElementById("detect-line"), $ver = document.getElementById("verify-line");
  const consoleLink = (pid) => { const p = providerList.find((x) => x.id === pid); return p ? ` <a href="${p.console}" target="_blank" rel="noopener">去${esc(p.name)}控制台拿 Key →</a>` : ""; };
  let verifySeq = 0;

  async function verify() {
    const seq = ++verifySeq, pid = $prov.value, key = $key.value.trim();
    if (!key && pid !== cur.provider) {
      $ver.innerHTML = `<span class="muted">粘贴这家的 API Key 后会自动验证。</span>${consoleLink(pid)}`;
      $model.innerHTML = `<option value="">先粘贴 Key…</option>`;
      return;
    }
    $ver.innerHTML = `<span class="spinner small"></span>正在向${esc(providerName(pid))}验证 Key、获取模型列表…`;
    try {
      const r = await api("/api/settings/verify", { json: { provider: pid, key } });
      if (seq !== verifySeq) return;
      if (r.models.length) {
        $model.hidden = false; $modelText.hidden = true;
        $model.innerHTML = r.models.map((m) => `<option ${m === r.default ? "selected" : ""}>${esc(m)}</option>`).join("") +
          `<option value="__custom">手动输入…</option>`;
        $ver.innerHTML = `<span class="ok">✓ Key 有效</span>，这个账号可以用 ${r.models.length} 个模型，已帮你选好推荐的一个。`;
      } else {
        $model.hidden = true; $modelText.hidden = false;
        $modelText.value = pid === cur.provider ? cur.model : "";
        $ver.innerHTML = `<span class="muted">这家不提供模型列表，请手动填写模型名称（保存后第一次调用时会验证 Key）。</span>`;
      }
    } catch (e) {
      if (seq !== verifySeq) return;
      $model.innerHTML = `<option value="">验证没通过</option>`;
      $ver.innerHTML = `<span class="bad">✗ ${esc(e.message)}</span>${consoleLink(pid)}`;
    }
  }

  let detTimer;
  $key.addEventListener("input", () => {
    clearTimeout(detTimer);
    detTimer = setTimeout(async () => {
      const key = $key.value.trim();
      if (!key) { $det.innerHTML = ""; return verify(); }
      const d = await api("/api/settings/detect", { json: { key } });
      if (d.unsupported) { $det.innerHTML = `<span class="bad">识别为 ${esc(d.unsupported)}</span>`; return; }
      if (!d.candidates.length) {
        $det.innerHTML = `<span class="muted">认不出这个 Key 的格式，请在下面手动选择厂商。</span>`;
        return verify();
      }
      $prov.value = d.candidates[0];
      if (d.certain) $det.innerHTML = `<span class="ok">✓ 识别为 ${esc(providerName(d.candidates[0]))}</span>`;
      else {
        $det.innerHTML = `这种格式的 Key 有几家在用，最像 <b>${esc(providerName(d.candidates[0]))}</b>，不对的话点一下换：
          ${d.candidates.map((c) => `<button type="button" class="chip ${c === d.candidates[0] ? "on" : ""}" data-pid="${c}">${esc(providerName(c))}</button>`).join("")}`;
        $det.querySelectorAll("[data-pid]").forEach((b) => b.addEventListener("click", () => {
          $prov.value = b.dataset.pid;
          $det.querySelectorAll("[data-pid]").forEach((x) => x.classList.toggle("on", x === b));
          verify();
        }));
      }
      verify();
    }, 350);
  });
  $prov.addEventListener("change", () => { $det.querySelectorAll("[data-pid]").forEach((x) => x.classList.toggle("on", x.dataset.pid === $prov.value)); verify(); });
  $model.addEventListener("change", () => {
    if ($model.value === "__custom") { $model.hidden = true; $modelText.hidden = false; $modelText.focus(); }
  });
  const close = () => { $s.hidden = true; $s.innerHTML = ""; };
  document.getElementById("set-close").addEventListener("click", close);
  $s.addEventListener("click", (e) => { if (e.target === $s) close(); });
  document.getElementById("set-save").addEventListener("click", async (e) => {
    const model = $modelText.hidden ? $model.value : $modelText.value.trim();
    if (!model || model === "__custom") return toast("请先选择或填写模型", true);
    e.target.disabled = true;
    try {
      const c = await api("/api/settings", { json: { provider: $prov.value, model, key: $key.value.trim() } });
      renderModelBtn(c);
      close();
      toast(`已切换到 ${c.provider_name} · ${c.model}`);
    } catch (err) { e.target.disabled = false; toast(err.message, true); }
  });
  verify();
  $key.focus();
}

document.getElementById("model-btn").addEventListener("click", openSettings);
document.getElementById("banner-setup").addEventListener("click", openSettings);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !document.getElementById("settings").hidden) document.getElementById("set-close").click();
});

// ------------------------------------------------------------ 微信读书
let wrTimer = null;

function wereadResultText(r) {
  if (!r) return "";
  const parts = [`新增 ${r.added} 本`, `更新 ${r.updated} 本`, `共 ${r.notes} 条划线和想法`];
  if (r.ignored) parts.push(`${r.ignored} 本你移出过书架，已跳过`);
  return parts.join("，") + (r.error_count ? `；${r.error_count} 本没取全` : "");
}

// 书架顶部的同步进度条；同步结束后刷新书架
async function wereadBar() {
  const bar = document.getElementById("wr-shelf-bar");
  if (!bar) return;
  let st;
  try { st = await api("/api/weread"); } catch { return; }
  const s = st.sync || {};
  if (s.running) {
    const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
    bar.innerHTML = `<div class="wr-bar"><span class="spinner small"></span>
      <span>同步微信读书：${esc(s.stage || "")}${s.total ? `（${s.done}/${s.total}）` : ""}</span>
      <div class="ri-bar"><i style="width:${pct}%"></i></div></div>`;
    clearTimeout(wrTimer);
    wrTimer = setTimeout(wereadBar, 1000);
  } else if (bar.dataset.wasRunning) {
    delete bar.dataset.wasRunning;
    bar.innerHTML = "";
    if (s.error) toast(s.error, true);
    else { toast(`微信读书同步完成：${wereadResultText(s.result)}`); renderShelf(); }
    return;
  } else bar.innerHTML = "";
  if (s.running) bar.dataset.wasRunning = "1";
}

async function startWereadSync() {
  await api("/api/weread/sync", { method: "POST" });
  if (!location.hash.startsWith("#/shelf")) location.hash = "#/shelf";
  else wereadBar();
}

async function openWeread() {
  const $s = document.getElementById("settings");
  let st;
  try { st = await api("/api/weread"); } catch (e) { toast(e.message, true); return; }
  const last = st.last && st.last.last_sync
    ? `上次同步：${fmtAgo(st.last.last_sync)}。${esc(wereadResultText(st.last.result))}` : "还没有同步过。";
  $s.innerHTML = `<div class="modal" role="dialog" aria-label="微信读书">
    <div class="m-head"><h2>微信读书</h2><button class="btn small ghost" id="set-close">✕</button></div>
    ${st.connected ? `
      <div class="m-cur">已连接<span class="muted">（API Key ${esc(st.key_masked)}）</span></div>
      <p class="m-line">${last}</p>
      <div class="m-foot">
        <button class="btn ghost danger" id="wr-off">断开连接</button>
        <button class="btn primary" id="wr-sync" ${st.sync && st.sync.running ? "disabled" : ""}>${st.sync && st.sync.running ? "正在同步…" : "立即同步"}</button>
      </div>` : `
      <ol class="wr-steps">
        <li>打开 <a href="${esc(st.key_page)}" target="_blank" rel="noopener">微信读书官方的 API Key 页面</a>，用微信扫码登录。</li>
        <li>复制页面上 <code>wrk-</code> 开头的 API Key，粘贴到下面。</li>
      </ol>
      <input id="wr-key" type="password" autocomplete="off" spellcheck="false" placeholder="wrk-…" />
      <div class="m-line" id="wr-line"></div>
      <div class="m-foot"><span></span><button class="btn primary" id="wr-connect">连接并同步</button></div>`}
    <p class="muted m-note">会导入书架上的书、阅读进度和时长、你的划线和想法；拿不到书的正文（想读原文请导入 EPUB）。
      Key 只保存在你电脑上，只发给微信读书。从书架移除的书，下次同步不会再导回来。</p>
  </div>`;
  $s.hidden = false;
  const close = () => { $s.hidden = true; $s.innerHTML = ""; };
  document.getElementById("set-close").addEventListener("click", close);
  $s.addEventListener("click", (e) => { if (e.target === $s) close(); }, { once: true });

  const $connect = document.getElementById("wr-connect");
  if ($connect) {
    const $key = document.getElementById("wr-key"), $line = document.getElementById("wr-line");
    $key.focus();
    $connect.addEventListener("click", async () => {
      $connect.disabled = true;
      $line.innerHTML = `<span class="spinner small"></span>正在向微信读书验证 Key…`;
      try {
        const r = await api("/api/weread/key", { json: { key: $key.value.trim() } });
        const v = r.verify || {};
        $line.innerHTML = `<span class="ok">✓ 连接成功</span>${v.notes != null ? `，你有 ${v.note_books} 本书共 ${v.notes} 条笔记` : ""}，开始同步…`;
        await startWereadSync();
        setTimeout(close, 900);
      } catch (e) { $connect.disabled = false; $line.innerHTML = `<span class="bad">✗ ${esc(e.message)}</span>`; }
    });
  }
  const $sync = document.getElementById("wr-sync");
  if ($sync) $sync.addEventListener("click", async () => {
    try { await startWereadSync(); close(); } catch (e) { toast(e.message, true); }
  });
  const $off = document.getElementById("wr-off");
  if ($off) $off.addEventListener("click", async () => {
    if (!confirm("断开后不再同步，已经导入的书和划线会保留。确定断开吗？")) return;
    await api("/api/weread/key", { method: "DELETE" });
    close();
    toast("已断开微信读书");
  });
}

async function renderWereadNotes(b) {
  const box = document.getElementById("wr-notes");
  let notes;
  try { notes = await api(`/api/books/${b.id}/weread-notes`); } catch { return; }
  if (!box || !notes.length) return;
  const groups = [];
  for (const n of notes) {
    const key = n.chapter_title || "其他";
    if (!groups.length || groups[groups.length - 1].title !== key) groups.push({ title: key, items: [] });
    groups[groups.length - 1].items.push(n);
  }
  const marks = notes.filter((n) => n.kind === "mark").length, thoughts = notes.length - marks;
  box.innerHTML = `<details class="wr-notes" ${b.digest_status === "ready" ? "" : "open"}>
    <summary><b>我在微信读书的划线</b><span class="muted">　${marks ? `${marks} 条划线` : ""}${marks && thoughts ? " · " : ""}${thoughts ? `${thoughts} 条想法` : ""}</span></summary>
    ${groups.map((g) => `<div class="wr-ch"><h4>${esc(g.title)}</h4>
      ${g.items.map((n) => `<div class="wr-item">
        ${n.mark_text ? `<blockquote>${esc(n.mark_text)}</blockquote>` : ""}
        ${n.content ? `<div class="wr-thought">💭 ${esc(n.content)}</div>` : ""}
      </div>`).join("")}</div>`).join("")}
  </details>`;
}

// ------------------------------------------------------------ 读原文：分页阅读器
const RD_THEMES = [["paper", "纸张"], ["white", "白色"], ["green", "护眼"], ["dark", "夜间"]];
const rdPrefs = Object.assign({ fs: 19, lh: 1.9, theme: "paper", spread: "auto" }, JSON.parse(localStorage.getItem("rdPrefs") || "{}"));
const saveRdPrefs = () => localStorage.setItem("rdPrefs", JSON.stringify(rdPrefs));
let rd = null; // 打开着的阅读器

const onReader = () => !!(rd && currentBook && new RegExp(`^#/read/${rd.id}(/|$)`).test(location.hash));

function fmtDur(sec) {
  const m = Math.round((sec || 0) / 60);
  if (m < 1) return "不到 1 分钟";
  if (m < 60) return `${m} 分钟`;
  const h = Math.floor(m / 60);
  return `${h} 小时${m % 60 ? ` ${m % 60} 分` : ""}`;
}
function fmtAgo(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)} 天前`;
  return new Date(ts * 1000).toLocaleDateString();
}
const pctText = (p) => `${(p * 100).toFixed(p > 0 && p < 0.1 ? 1 : 0)}%`;

function rdChapterHTML(ci) {
  const c = rd.data.chapters[ci];
  return c.blocks.map(([t, s], bi) => {
    if (t === "h") return bi === 0 ? `<h2 class="rd-ch-title" data-b="${bi}">${esc(s)}</h2>` : `<h3 data-b="${bi}">${esc(s)}</h3>`;
    return `<p data-b="${bi}">${esc(s)}</p>`;
  }).join("") + `<div class="rd-end">${ci < rd.data.chapters.length - 1 ? "" : "— 全书完 —"}</div>`;
}

function rdCols(el) {
  return Math.max(1, Math.round((el.scrollWidth + rd.G) / (rd.colW + rd.G)));
}

async function renderRead(id, jump) {
  $app.innerHTML = `<div class="rd-loading">正在打开原文…</div>`;
  let data;
  try { data = await api(`/api/books/${id}/text`); }
  catch (e) {
    $app.innerHTML = `<a class="back" href="#/book/${id}">← 返回</a><div class="empty">${esc(e.message)}</div>`;
    return;
  }
  data.chapters.forEach((c) => { let o = 0; c.offs = c.blocks.map(([, s]) => { const x = o; o += s.length; return x; }); });
  currentBook = { id, title: data.title, author: data.author, has_epub: 1, epub_chars: data.chars };
  if (chat.bookId === id) chat.book = currentBook;
  rd = {
    id, data, ch: 0, spread: 0, spreads: 1, blockCol: [], pageCounts: null, measureTok: 0,
    secs: 0, lastTick: Date.now(), active: Date.now(), dirty: false, saveTimer: null, ro: null,
    moved: !jump, // 从链接跳进来时，翻页之前不改「上次读到的地方」
  };
  document.body.classList.add("reading");
  syncChatFab();

  const last = data.reading;
  $app.innerHTML = `
  <div class="rd theme-${rdPrefs.theme}" id="rd">
    <header class="rd-top">
      <a class="rd-back" href="#/book/${id}" title="回到这本书的解读">← 解读</a>
      <div class="rd-title"><b>${esc(data.title)}</b><span id="rd-chname"></span></div>
      <div class="rd-tools">
        <span class="rd-back-chip" id="rd-return" hidden></span>
        <button class="rd-btn" id="rd-toc-btn" title="目录（T）">☰ 目录</button>
        <button class="rd-btn" id="rd-aa-btn" title="字号、行距、背景">Aa</button>
        <button class="rd-btn" id="rd-ask" title="和 AI 讨论这本书；选中原文再问，会针对那段">💬 问 AI</button>
      </div>
    </header>
    <div class="rd-stage" id="rd-stage">
      <button class="rd-nav prev" id="rd-prev" title="上一页（←）">‹</button>
      <div class="rd-book" id="rd-book">
        <div class="rd-edge l"></div><div class="rd-edge r"></div>
        <div class="rd-spine"></div>
        <div class="rd-chrome" id="rd-chrome"></div>
        <div class="rd-viewport" id="rd-vp"><div class="rd-flow" id="rd-flow"></div></div>
      </div>
      <button class="rd-nav next" id="rd-next" title="下一页（→ 或空格）">›</button>
    </div>
    <footer class="rd-foot">
      <span id="rd-chpage"></span>
      <input type="range" id="rd-range" min="0" max="1000" step="1" title="拖动跳到全书任意位置" />
      <span id="rd-pos"></span>
    </footer>
    <aside class="rd-panel rd-toc" id="rd-toc" hidden>
      <div class="rd-panel-h">目录 <span class="muted">${data.chapters.length} 章 · ${fmtChars(data.chars)}</span></div>
      ${data.chapters.map((c, i) => `<a href="javascript:void 0" data-ch="${i}"><span>${esc(c.title)}</span><em>${pctText(c.start / data.chars)}</em></a>`).join("")}
    </aside>
    <div class="rd-panel rd-aa" id="rd-aa" hidden>
      <div class="rd-aa-row"><span>字号</span><div><button class="rd-btn" data-fs="-1">A−</button><b id="rd-fs">${rdPrefs.fs}</b><button class="rd-btn" data-fs="1">A＋</button></div></div>
      <div class="rd-aa-row"><span>行距</span><div>${[[1.7, "紧凑"], [1.9, "标准"], [2.2, "宽松"]].map(([v, n]) =>
        `<button class="rd-btn ${rdPrefs.lh === v ? "on" : ""}" data-lh="${v}">${n}</button>`).join("")}</div></div>
      <div class="rd-aa-row"><span>页面</span><div>${[["auto", "自动"], ["one", "单页"], ["two", "双页"]].map(([v, n]) =>
        `<button class="rd-btn ${rdPrefs.spread === v ? "on" : ""}" data-spread="${v}">${n}</button>`).join("")}</div></div>
      <div class="rd-aa-row"><span>背景</span><div>${RD_THEMES.map(([v, n]) =>
        `<button class="rd-swatch sw-${v} ${rdPrefs.theme === v ? "on" : ""}" data-theme="${v}" title="${n}"></button>`).join("")}</div></div>
    </div>
  </div>`;

  rd.el = {
    root: document.getElementById("rd"), stage: document.getElementById("rd-stage"),
    vp: document.getElementById("rd-vp"), flow: document.getElementById("rd-flow"),
    book: document.getElementById("rd-book"), chrome: document.getElementById("rd-chrome"),
  };
  rdApplyPrefs();

  // 起点：从解读/对话里的链接跳进来 > 上次读到的地方 > 开头
  let start = { ch: 0, block: 0 };
  if (jump && data.chapters[jump.ch]) start = { ch: jump.ch, block: jump.b || 0, hl: jump.nb, o: jump.o, len: jump.len };
  else if (last && data.chapters[last.ch]) start = { ch: last.ch, block: last.b };
  rdShow(start.ch, { block: start.block, hl: start.hl, o: start.o, len: start.len });
  if (jump) {
    history.replaceState(null, "", `#/read/${id}`);
    if (last && (last.ch !== jump.ch || Math.abs(last.b - (jump.b || 0)) > 3)) {
      const chip = document.getElementById("rd-return");
      const t = data.chapters[last.ch];
      chip.innerHTML = `↩ 回到上次读到的地方<span class="muted"> · ${esc(t.title.slice(0, 12))} · ${pctText(last.pct)}</span>`;
      chip.hidden = false;
      chip.onclick = () => { chip.hidden = true; rdShow(last.ch, { block: last.b }); rdDirty(); };
    }
  }

  rdBind();
  document.fonts && document.fonts.ready.then(() => rd && rd.id === id && rdRelayout());
}

function rdApplyPrefs() {
  const r = rd.el.root;
  r.style.setProperty("--fs", `${rdPrefs.fs}px`);
  r.style.setProperty("--lh", rdPrefs.lh);
  r.className = `rd theme-${rdPrefs.theme}`;
}

function rdGeometry() {
  const { stage, book, vp, flow } = rd.el;
  const sw = stage.clientWidth, sh = stage.clientHeight;
  const two = rdPrefs.spread === "two" ? sw >= 760 : rdPrefs.spread === "auto" && sw >= 1060;
  const N = two ? 2 : 1;
  const padX = sw < 760 ? 32 : 60, padT = 50, padB = 50; // 页边距：上面放书眉，下面放页码
  const G = two ? padX * 2 : 40; // 双页时两栏之间的空白＝左右两页靠书脊一侧的页边距
  const W = Math.max(240, Math.min(two ? 1160 : 640, sw - 2 * 72 - 2 * padX));
  const line = rdPrefs.fs * rdPrefs.lh;
  const H = Math.max(line * 6, Math.floor((sh - 36 - padT - padB) / line) * line); // 整行数，最后一行不被切
  const colW = (W - (N - 1) * G) / N;
  Object.assign(rd, { N, G, W, H, colW, padX, padT, padB, Bw: W + 2 * padX, Bh: H + padT + padB });
  book.classList.toggle("two", two);
  book.style.width = `${rd.Bw}px`;
  book.style.height = `${rd.Bh}px`;
  vp.style.cssText = `left:${padX}px;top:${padT}px;width:${W}px;height:${H}px`;
  flow.style.width = `${W}px`;
  flow.style.height = `${H}px`;
  flow.style.columnWidth = `${colW}px`;
  flow.style.columnGap = `${G}px`;
}

// 一页在书里的位置（相对书本左上角）：side = left | right | single
function rdPageBox(side) {
  const { padX, padT, W, colW, G, Bw } = rd;
  if (side === "right") return { faceLeft: Bw / 2, textLeft: G / 2, width: colW, col: 1 };
  return { faceLeft: 0, textLeft: padX, width: side === "single" ? W : colW, col: 0 };
}

// 某一跨页上每一页的书眉和页码
function rdPageInfo(spread = rd.spread) {
  const out = [];
  const before = rd.pageCounts ? rd.pageCounts.slice(0, rd.ch).reduce((a, b) => a + b, 0) : null;
  const opener = rd.data.chapters[rd.ch].blocks[0]?.[0] === "h";
  for (let k = 0; k < rd.N; k++) {
    const col = spread * rd.N + k;
    const blank = col >= rd.cols;
    let run = rd.N === 2 && k === 0 ? rd.data.title : rd.data.chapters[rd.ch].title;
    if (blank || (col === 0 && opener)) run = ""; // 章首页、空白页不印书眉
    out.push({ run, num: blank ? "" : String(before != null ? before + col + 1 : col + 1) });
  }
  return out;
}

function rdChromeHTML(info) {
  const sides = rd.N === 2 ? ["left", "right"] : ["single"];
  return sides.map((side, k) => {
    const b = rdPageBox(side), x = b.faceLeft + b.textLeft;
    return `<div class="rd-run ${side}" style="left:${x}px;width:${b.width}px">${esc(info[k].run)}</div>
      <div class="rd-pnum" style="left:${x}px;width:${b.width}px">${esc(info[k].num)}</div>`;
  }).join("");
}

function rdMeasureBlocks() {
  const stride = rd.colW + rd.G;
  rd.blockCol = [...rd.el.flow.querySelectorAll("[data-b]")].map((el) => Math.floor((el.offsetLeft + 2) / stride));
  rd.cols = rdCols(rd.el.flow);
  rd.spreads = Math.max(1, Math.ceil(rd.cols / rd.N));
}

function rdCurBlock() {
  const first = rd.spread * rd.N;
  let cur = 0;
  for (let i = 0; i < rd.blockCol.length; i++) {
    if (rd.blockCol[i] <= first) cur = i; else break;
  }
  return cur;
}

function rdPct() {
  const d = rd.data, c = d.chapters[rd.ch];
  if (rd.ch === d.chapters.length - 1 && rd.spread === rd.spreads - 1) return 1;
  return Math.min(1, (c.start + (c.offs[rdCurBlock()] || 0)) / d.chars);
}

function rdGo(spread) {
  rd.spread = Math.max(0, Math.min(rd.spreads - 1, spread));
  rd.el.flow.style.transform = `translateX(${-rd.spread * (rd.W + rd.G)}px)`;
  rdUpdateUI();
}

// ---- 翻页动画：双页时右页（或左页）绕书脊翻过去，单页时旧页滑走
function rdSnap() {
  const f = rd.el.flow.cloneNode(true);
  f.removeAttribute("id");
  f.querySelectorAll(".rd-measure").forEach((m) => m.remove());
  return { flow: f, spread: rd.spread, info: rdPageInfo() };
}

function rdFace(side, snap) {
  const b = rdPageBox(side);
  const face = document.createElement("div");
  face.className = `rd-face ${side}`;
  face.style.cssText = `width:${side === "single" ? rd.Bw : rd.Bw / 2}px;height:${rd.Bh}px`;
  const clip = document.createElement("div");
  clip.className = "rd-clip";
  clip.style.cssText = `left:${b.textLeft}px;top:${rd.padT}px;width:${b.width}px;height:${rd.H}px`;
  const f = snap.flow.cloneNode(true);
  f.style.transform = `translateX(${-snap.spread * (rd.W + rd.G) - b.col * (rd.colW + rd.G)}px)`;
  clip.appendChild(f);
  const info = snap.info[side === "right" ? 1 : 0] || { run: "", num: "" };
  face.innerHTML = `<div class="rd-run ${side}" style="left:${b.textLeft}px;width:${b.width}px">${esc(info.run)}</div>
    <div class="rd-pnum" style="left:${b.textLeft}px;width:${b.width}px">${esc(info.num)}</div><div class="rd-shade"></div>`;
  face.prepend(clip);
  return face;
}

function rdFlip(dir, change) {
  if (rd.flip) rd.flip.finish();
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { change(); return; }
  const before = rdSnap(), ch0 = rd.ch;
  change();
  if (rd.ch === ch0 && rd.spread === before.spread) return;
  const after = rdSnap();
  const layer = document.createElement("div");
  layer.className = "rd-fliplayer";
  rd.el.book.appendChild(layer);
  const ease = "cubic-bezier(.4, .05, .22, 1)";
  let anim;
  if (rd.N === 2) {
    const half = rd.Bw / 2, fwd = dir > 0;
    const still = rdFace(fwd ? "left" : "right", before); // 不动的那一页先盖住，等翻过来的纸落下
    still.style.left = `${fwd ? 0 : half}px`;
    const leaf = document.createElement("div");
    leaf.className = "rd-leaf";
    leaf.style.cssText = `left:${fwd ? half : 0}px;width:${half}px;height:${rd.Bh}px;transform-origin:${fwd ? "left" : "right"} center`;
    const front = rdFace(fwd ? "right" : "left", before);
    const back = rdFace(fwd ? "left" : "right", after);
    front.classList.add("front");
    back.classList.add("back");
    leaf.append(front, back);
    layer.append(still, leaf);
    const dur = 620;
    anim = leaf.animate([
      { transform: "rotateY(0deg)" },
      { transform: `rotateY(${fwd ? -90 : 90}deg) translateZ(0)`, offset: 0.5 },
      { transform: `rotateY(${fwd ? -180 : 180}deg)` },
    ], { duration: dur, easing: ease });
    front.querySelector(".rd-shade").animate([{ opacity: 0 }, { opacity: 0.45 }], { duration: dur / 2, easing: "ease-in", fill: "forwards" });
    back.querySelector(".rd-shade").animate([{ opacity: 0.45 }, { opacity: 0.45, offset: 0.5 }, { opacity: 0 }], { duration: dur, easing: "ease-out" });
    // 下面露出来的新页面，开始时被翻起的纸遮着，有一点阴影
    layer.insertAdjacentHTML("afterbegin", `<div class="rd-undershade ${fwd ? "right" : "left"}" style="left:${fwd ? half : 0}px;width:${half}px"></div>`);
    layer.firstChild.animate([{ opacity: 0.35 }, { opacity: 0 }], { duration: dur, easing: "ease-out", fill: "forwards" });
  } else {
    const old = rdFace("single", before);
    layer.appendChild(old);
    anim = old.animate(dir > 0
      ? [{ transform: "translateX(0)", opacity: 1 }, { transform: "translateX(-6%)", opacity: 0 }]
      : [{ transform: "translateX(0)", opacity: 1 }, { transform: "translateX(6%)", opacity: 0 }],
    { duration: 260, easing: "ease-out" });
  }
  rd.flip = anim;
  const done = () => { layer.remove(); if (rd && rd.flip === anim) rd.flip = null; };
  anim.onfinish = done;
  anim.oncancel = done;
}

// 打开第 ci 章：where = {spread: "first"|"last"} 或 {block, hl}
function rdShow(ci, where = {}) {
  rd.ch = ci;
  rdGeometry();
  rd.el.flow.innerHTML = rdChapterHTML(ci);
  rdMeasureBlocks();
  let sp = 0;
  if (where.spread === "last") sp = rd.spreads - 1;
  else if (where.block != null) sp = Math.floor((rd.blockCol[where.block] || 0) / rd.N);
  // 精确引语：只标出那句话，并翻到它所在的那一页
  const el = where.o != null && where.len ? rd.el.flow.querySelector(`[data-b="${where.block}"]`) : null;
  if (el) {
    const s = rd.data.chapters[ci].blocks[where.block][1];
    el.innerHTML = `${esc(s.slice(0, where.o))}<mark class="rd-mark">${esc(s.slice(where.o, where.o + where.len))}</mark>${esc(s.slice(where.o + where.len))}`;
    const mk = el.querySelector("mark");
    const rects = mk.getClientRects();
    const fr = rd.el.flow.getBoundingClientRect();
    const x = rects.length ? rects[0].left - fr.left : mk.offsetLeft;
    sp = Math.floor((x + 2) / (rd.colW + rd.G) / rd.N);
    setTimeout(() => mk.classList.add("rd-mark-out"), 4000);
  } else if (where.hl) {
    const els = [...rd.el.flow.querySelectorAll("[data-b]")].slice(where.block, where.block + where.hl);
    els.forEach((el) => el.classList.add("rd-hl"));
    setTimeout(() => els.forEach((el) => el.classList.add("rd-hl-out")), 2500);
  }
  rdGo(sp);
  rdMeasurePages();
}

function rdRelayout() {
  if (!rd || !rd.el.flow.isConnected) return;
  const b = rdCurBlock();
  rdGeometry();
  rdMeasureBlocks();
  rdGo(Math.floor((rd.blockCol[b] || 0) / rd.N));
  rdMeasurePages();
}

// 后台把每章排一遍，算出全书页码（换字号、窗口大小后重算）
function rdMeasurePages() {
  const tok = ++rd.measureTok;
  const key = `${rd.W}x${rd.H}/${rd.N}/${rdPrefs.fs}/${rdPrefs.lh}`;
  if (rd.pageKey === key && rd.pageCounts) { rd.pageCounts[rd.ch] = rd.cols; rdUpdateUI(); return; }
  rd.pageCounts = null;
  rd.pageKey = key;
  const m = document.createElement("div");
  m.className = "rd-flow rd-measure";
  m.style.cssText = rd.el.flow.style.cssText;
  m.style.transform = "none";
  rd.el.vp.appendChild(m);
  const counts = [];
  let i = 0;
  const step = () => {
    if (!rd || rd.measureTok !== tok || !m.isConnected) { m.remove(); return; }
    const t0 = performance.now();
    while (i < rd.data.chapters.length && performance.now() - t0 < 30) {
      m.innerHTML = rdChapterHTML(i);
      counts[i] = rdCols(m);
      i++;
    }
    if (i < rd.data.chapters.length) { setTimeout(step, 16); return; }
    m.remove();
    rd.pageCounts = counts;
    rdUpdateUI();
  };
  setTimeout(step, 50);
}

function rdUpdateUI() {
  const d = rd.data, c = d.chapters[rd.ch];
  document.getElementById("rd-chname").textContent = c.title;
  const p0 = rd.spread * rd.N + 1, p1 = Math.min(rd.cols, p0 + rd.N - 1);
  document.getElementById("rd-chpage").textContent = `本章 ${p0 === p1 ? p0 : `${p0}–${p1}`} / ${rd.cols} 页`;
  const pct = rdPct();
  let pos = pctText(pct);
  if (rd.pageCounts) {
    rd.pageCounts[rd.ch] = rd.cols;
    const before = rd.pageCounts.slice(0, rd.ch).reduce((a, b) => a + b, 0);
    const total = rd.pageCounts.reduce((a, b) => a + b, 0);
    pos = `第 ${before + p0}${p1 !== p0 ? `–${before + p1}` : ""} / ${total} 页 · ${pos}`;
  }
  document.getElementById("rd-pos").textContent = pos;
  const range = document.getElementById("rd-range");
  if (document.activeElement !== range) range.value = Math.round(pct * 1000);
  document.getElementById("rd-prev").disabled = rd.ch === 0 && rd.spread === 0;
  document.getElementById("rd-next").disabled = rd.ch === d.chapters.length - 1 && rd.spread === rd.spreads - 1;
  document.querySelectorAll("#rd-toc a").forEach((a) => a.classList.toggle("on", Number(a.dataset.ch) === rd.ch));
  rd.el.chrome.innerHTML = rdChromeHTML(rdPageInfo());
  // 书的两侧露出的纸边：读过的越多，左边越厚
  rd.el.book.style.setProperty("--edge-l", `${(1 + pct * 7).toFixed(1)}px`);
  rd.el.book.style.setProperty("--edge-r", `${(1 + (1 - pct) * 7).toFixed(1)}px`);
}

function rdNext() {
  if (rd.spread < rd.spreads - 1) rdFlip(1, () => rdGo(rd.spread + 1));
  else if (rd.ch < rd.data.chapters.length - 1) rdFlip(1, () => rdShow(rd.ch + 1, { spread: "first" }));
  else return;
  rdDirty();
}
function rdPrev() {
  if (rd.spread > 0) rdFlip(-1, () => rdGo(rd.spread - 1));
  else if (rd.ch > 0) rdFlip(-1, () => rdShow(rd.ch - 1, { spread: "last" }));
  else return;
  rdDirty();
}

function rdJumpPct(p) {
  const d = rd.data, target = p * d.chars;
  let ci = d.chapters.findIndex((c) => target < c.start + c.chars);
  if (ci < 0) ci = d.chapters.length - 1;
  const c = d.chapters[ci], within = target - c.start;
  let bi = 0;
  while (bi + 1 < c.offs.length && c.offs[bi + 1] <= within) bi++;
  rdShow(ci, { block: bi });
  rdDirty();
}

// ---- 进度与阅读时长
function rdTick() {
  if (!rd) return;
  const now = Date.now();
  if (!document.hidden && now - rd.active < 3 * 60 * 1000) rd.secs += (now - rd.lastTick) / 1000;
  rd.lastTick = now;
}
function rdDirty() {
  rd.moved = true;
  rd.active = Date.now();
  rd.dirty = true;
  clearTimeout(rd.saveTimer);
  rd.saveTimer = setTimeout(() => rdSave(), 1500);
}
function rdSave(keepalive = false) {
  if (!rd) return;
  rdTick();
  const secs = Math.floor(rd.secs);
  if (!rd.dirty && secs < 1) return;
  rd.secs -= secs;
  rd.dirty = false;
  const body = JSON.stringify(rd.moved ? { ch: rd.ch, b: rdCurBlock(), pct: rdPct(), seconds: secs } : { seconds: secs });
  fetch(`/api/books/${rd.id}/progress`, { method: "PUT", headers: { "Content-Type": "application/json" }, body, keepalive })
    .catch(() => {});
}

function leaveReader() {
  if (!rd) return;
  rdSave(true);
  clearInterval(rd.timer);
  if (rd.ro) rd.ro.disconnect();
  rd.measureTok++;
  rd = null;
  document.body.classList.remove("reading");
}
window.addEventListener("pagehide", () => rd && rdSave(true));
document.addEventListener("visibilitychange", () => { if (rd) { rdTick(); if (document.hidden) rdSave(true); } });

function rdBind() {
  const $ = (id) => document.getElementById(id);
  $("rd-next").addEventListener("click", rdNext);
  $("rd-prev").addEventListener("click", rdPrev);
  $("rd-ask").addEventListener("click", () => openChat(""));

  // 点阅读区左半边 / 右半边任意位置翻页（拖选文字、双击选词、点按钮链接时不翻）
  let downX = 0, downY = 0;
  rd.el.stage.addEventListener("mousedown", (e) => { downX = e.clientX; downY = e.clientY; });
  rd.el.stage.addEventListener("click", (e) => {
    if (e.button !== 0 || e.detail > 1 || e.target.closest("a,button,input,.rd-panel")) return;
    if (!document.getElementById("rd-toc").hidden || !document.getElementById("rd-aa").hidden) return; // 先关面板
    if (Math.hypot(e.clientX - downX, e.clientY - downY) > 5 || !window.getSelection().isCollapsed) return;
    const r = rd.el.stage.getBoundingClientRect();
    (e.clientX < r.left + r.width / 2 ? rdPrev : rdNext)();
  });
  rd.el.stage.addEventListener("mousemove", (e) => {
    const r = rd.el.stage.getBoundingClientRect();
    const left = e.clientX < r.left + r.width / 2;
    rd.el.stage.classList.toggle("hv-prev", left);
    rd.el.stage.classList.toggle("hv-next", !left);
  });
  rd.el.stage.addEventListener("mouseleave", () => rd.el.stage.classList.remove("hv-prev", "hv-next"));
  // 滚轮 / 触控板翻页
  let wheelAcc = 0, wheelLock = 0;
  rd.el.stage.addEventListener("wheel", (e) => {
    e.preventDefault();
    const now = Date.now();
    if (now < wheelLock) return;
    wheelAcc += Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
    if (Math.abs(wheelAcc) > 60) {
      wheelAcc > 0 ? rdNext() : rdPrev();
      wheelAcc = 0;
      wheelLock = now + 450;
    }
  }, { passive: false });
  // 触屏左右滑
  let tx = null;
  rd.el.stage.addEventListener("touchstart", (e) => { tx = e.touches[0].clientX; }, { passive: true });
  rd.el.stage.addEventListener("touchend", (e) => {
    if (tx == null) return;
    const dx = e.changedTouches[0].clientX - tx;
    if (Math.abs(dx) > 50) (dx < 0 ? rdNext : rdPrev)();
    tx = null;
  });

  const range = $("rd-range");
  range.addEventListener("input", () => {
    const p = range.value / 1000, d = rd.data;
    const c = d.chapters.find((x) => p * d.chars < x.start + x.chars) || d.chapters[d.chapters.length - 1];
    $("rd-pos").textContent = `跳到 ${pctText(p)} · ${c.title}`;
  });
  range.addEventListener("change", () => rdJumpPct(range.value / 1000));

  const toc = $("rd-toc"), aa = $("rd-aa");
  $("rd-toc-btn").addEventListener("click", (e) => { e.stopPropagation(); aa.hidden = true; toc.hidden = !toc.hidden; if (!toc.hidden) toc.querySelector("a.on")?.scrollIntoView({ block: "center" }); });
  $("rd-aa-btn").addEventListener("click", (e) => { e.stopPropagation(); toc.hidden = true; aa.hidden = !aa.hidden; });
  toc.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-ch]");
    if (!a) return;
    toc.hidden = true;
    rdShow(Number(a.dataset.ch), { spread: "first" });
    rdDirty();
  });
  rd.el.root.addEventListener("click", (e) => {
    if (!e.target.closest(".rd-panel,#rd-toc-btn,#rd-aa-btn")) { toc.hidden = true; aa.hidden = true; }
  });
  aa.addEventListener("click", (e) => {
    const t = e.target.closest("button");
    if (!t) return;
    if (t.dataset.fs) rdPrefs.fs = Math.max(14, Math.min(28, rdPrefs.fs + Number(t.dataset.fs)));
    if (t.dataset.lh) rdPrefs.lh = Number(t.dataset.lh);
    if (t.dataset.spread) rdPrefs.spread = t.dataset.spread;
    if (t.dataset.theme) rdPrefs.theme = t.dataset.theme;
    saveRdPrefs();
    $("rd-fs").textContent = rdPrefs.fs;
    aa.querySelectorAll("[data-lh]").forEach((b) => b.classList.toggle("on", Number(b.dataset.lh) === rdPrefs.lh));
    aa.querySelectorAll("[data-spread]").forEach((b) => b.classList.toggle("on", b.dataset.spread === rdPrefs.spread));
    aa.querySelectorAll("[data-theme]").forEach((b) => b.classList.toggle("on", b.dataset.theme === rdPrefs.theme));
    rdApplyPrefs();
    rdRelayout();
  });

  let roTimer;
  rd.ro = new ResizeObserver(() => { clearTimeout(roTimer); roTimer = setTimeout(rdRelayout, 120); });
  rd.ro.observe(rd.el.stage);
  rd.timer = setInterval(() => { rdTick(); if (rd && rd.secs >= 60) rdSave(); }, 15000);
  ["mousemove", "keydown", "selectionchange"].forEach((ev) => document.addEventListener(ev, () => { if (rd) rd.active = Date.now(); }, { passive: true }));
}

document.addEventListener("keydown", (e) => {
  if (!rd || !onReader()) return;
  const t = e.target;
  if (t && (t.tagName === "INPUT" && t.type !== "range" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
  if (!document.getElementById("settings").hidden) return;
  if (["ArrowRight", "PageDown"].includes(e.key) || (e.key === " " && !e.shiftKey)) { e.preventDefault(); rdNext(); }
  else if (["ArrowLeft", "PageUp"].includes(e.key) || (e.key === " " && e.shiftKey)) { e.preventDefault(); rdPrev(); }
  else if (e.key === "t" || e.key === "T") document.getElementById("rd-toc-btn").click();
});

// 解读里每一块内容后面加「原文 ›」链接，点了跳到阅读器里对应的位置
async function injectDigestLinks(area, b) {
  let L;
  try { L = await api(`/api/books/${b.id}/digest-links`); } catch { return; }
  if (!L || !area.isConnected) return;
  const link = (loc, label = "原文") => loc
    ? ` <a class="src-link" href="#/read/${b.id}/${loc.ch}/${loc.b}/${loc.nb || 1}${loc.o != null ? `/${loc.o}/${loc.len}` : ""}" title="${loc.exact ? "跳到原文中的这一处" : "跳到原文里最相关的段落"}">${loc.exact ? label : `相关${label}`} ›</a>`
    : "";
  area.querySelectorAll(".flow-card").forEach((el, i) => el.querySelector(".why")?.insertAdjacentHTML("beforeend", link(L.logic_flow?.[i])));
  area.querySelectorAll(".idea").forEach((el, i) => {
    const x = (L.key_ideas || [])[i] || {};
    el.querySelector(".idea-top p")?.insertAdjacentHTML("beforeend", link(x.idea));
    el.querySelector(".idea-row.story .v")?.insertAdjacentHTML("beforeend", link(x.story, "原文"));
  });
  // 跳到一章的开头：不用高亮
  area.querySelectorAll(".chapter h4").forEach((el, i) => {
    const loc = (L.chapters || [])[i];
    el.insertAdjacentHTML("beforeend", link(loc && loc.exact ? { ...loc, nb: 0 } : loc, "读这一章"));
  });
  area.querySelectorAll(".quote").forEach((el, i) => el.insertAdjacentHTML("beforeend", link((L.quotes || [])[i])));
}

// ------------------------------------------------------------ 和书对话：选中文字 → 问 AI
function mdLite(src) {
  // 极简 Markdown：标题、引用块、列表、加粗、行内代码；先转义再加标签，安全
  const inline = (s) => esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/〔片段(\d+)〕/g, '<button type="button" class="cite" data-n="$1">片段$1</button>');
  const out = [];
  let list = null, quote = [], para = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; } };
  const flushList = () => { if (list) { out.push(`<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`); list = null; } };
  const flushQuote = () => { if (quote.length) { out.push(`<blockquote>${quote.map(inline).join("<br>")}</blockquote>`); quote = []; } };
  const flushAll = () => { flushPara(); flushList(); flushQuote(); };
  for (const raw of String(src || "").split("\n")) {
    const line = raw.trimEnd();
    let m;
    if (!line.trim()) { flushAll(); continue; }
    if ((m = line.match(/^\s*>\s?(.*)$/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
    flushQuote();
    if ((m = line.match(/^(#{1,4})\s+(.*)$/))) { flushAll(); out.push(`<h4>${inline(m[2])}</h4>`); continue; }
    if ((m = line.match(/^\s*[-*•]\s+(.*)$/)) || (m = line.match(/^\s*\d+[.、)]\s+(.*)$/))) {
      flushPara();
      const tag = /^\s*\d/.test(line) ? "ol" : "ul";
      if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
      list.items.push(m[1]);
      continue;
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { flushAll(); out.push("<hr>"); continue; }
    flushList();
    para.push(line);
  }
  flushAll();
  return out.join("");
}

const chat = { bookId: null, book: null, messages: [], loaded: false, open: false, quote: "", busy: false, ctrl: null, pending: null };

const $askBtn = document.createElement("button");
$askBtn.className = "ask-btn";
$askBtn.type = "button";
$askBtn.innerHTML = "💬 问 AI";
$askBtn.hidden = true;
document.body.appendChild($askBtn);

const $chatFab = document.createElement("button");
$chatFab.className = "chat-fab";
$chatFab.type = "button";
$chatFab.innerHTML = "💬 问这本书";
$chatFab.title = "和 AI 讨论这本书：会去原文里找相关段落再回答";
$chatFab.hidden = true;
document.body.appendChild($chatFab);

const $chat = document.createElement("aside");
$chat.className = "chat-drawer";
$chat.hidden = true;
document.body.appendChild($chat);

// 对话框左边缘可以拖动调宽度（双击恢复默认），宽度记在本地
const CHAT_W_DEFAULT = 440;
let chatW = Number(localStorage.getItem("chatW")) || CHAT_W_DEFAULT;
const $chatGrip = document.createElement("div");
$chatGrip.className = "chat-grip";
$chatGrip.hidden = true;
$chatGrip.tabIndex = 0;
$chatGrip.setAttribute("role", "separator");
$chatGrip.setAttribute("aria-orientation", "vertical");
$chatGrip.title = "拖动调整宽度，双击恢复默认";
document.body.appendChild($chatGrip);

function clampChatW(w) {
  const vw = window.innerWidth;
  const min = Math.min(320, vw);
  const max = Math.max(min, vw - 280); // 至少给正文留一条看得见的边
  return Math.round(Math.min(max, Math.max(min, w)));
}
function applyChatW(w = chatW) {
  const cw = clampChatW(w);
  document.body.style.setProperty("--chat-w", `${cw}px`);
  // 剩下的宽度还够读正文，就把正文往左推；否则对话框盖在正文上
  document.body.classList.toggle("chat-push", window.innerWidth - cw >= 640);
  $chatGrip.setAttribute("aria-valuenow", String(cw));
  return cw;
}
function saveChatW(w) {
  chatW = clampChatW(w);
  localStorage.setItem("chatW", String(chatW));
  applyChatW();
}
$chatGrip.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  e.preventDefault();
  $chatGrip.setPointerCapture(e.pointerId);
  document.body.classList.add("chat-resizing");
  let w = chatW;
  const move = (ev) => { w = applyChatW(window.innerWidth - ev.clientX); };
  const up = () => {
    $chatGrip.removeEventListener("pointermove", move);
    $chatGrip.removeEventListener("pointerup", up);
    $chatGrip.removeEventListener("pointercancel", up);
    document.body.classList.remove("chat-resizing");
    saveChatW(w);
  };
  $chatGrip.addEventListener("pointermove", move);
  $chatGrip.addEventListener("pointerup", up);
  $chatGrip.addEventListener("pointercancel", up);
});
$chatGrip.addEventListener("dblclick", () => saveChatW(CHAT_W_DEFAULT));
$chatGrip.addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft") { e.preventDefault(); saveChatW(applyChatW() + 40); }
  if (e.key === "ArrowRight") { e.preventDefault(); saveChatW(applyChatW() - 40); }
});
window.addEventListener("resize", () => applyChatW());
applyChatW();

function selectionQuote() {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
  const text = sel.toString().replace(/\s+/g, " ").trim();
  if (text.length < 2) return null;
  const node = sel.getRangeAt(0).commonAncestorContainer;
  const el = node.nodeType === 1 ? node : node.parentElement;
  if (!el || !$app.contains(el)) return null; // 只响应正文里的选择，不含对话框自己
  return { text, rect: sel.getRangeAt(0).getBoundingClientRect() };
}

function placeAskBtn() {
  const q = onBookPage() || onReader() ? selectionQuote() : null;
  if (!q) { $askBtn.hidden = true; return; }
  $askBtn.hidden = false;
  const w = $askBtn.offsetWidth, h = $askBtn.offsetHeight;
  let top = q.rect.top - h - 8;
  if (top < 64) top = q.rect.bottom + 8;
  const left = Math.min(window.innerWidth - w - 12, Math.max(12, q.rect.left + q.rect.width / 2 - w / 2));
  $askBtn.style.top = `${top}px`;
  $askBtn.style.left = `${left}px`;
}
document.addEventListener("mouseup", () => setTimeout(placeAskBtn, 0));
document.addEventListener("keyup", (e) => { if (e.shiftKey || e.key === "Shift") placeAskBtn(); });
document.addEventListener("selectionchange", () => { if (!$askBtn.hidden && !selectionQuote()) $askBtn.hidden = true; });
window.addEventListener("scroll", () => { if (!$askBtn.hidden) placeAskBtn(); }, { passive: true });
$askBtn.addEventListener("mousedown", (e) => e.preventDefault()); // 点按钮时别把选区清掉
$askBtn.addEventListener("click", () => {
  const q = selectionQuote();
  const sel = window.getSelection();
  const fromBook = !!(sel.rangeCount && sel.anchorNode && (sel.anchorNode.parentElement || sel.anchorNode).closest(".rd-flow"));
  $askBtn.hidden = true;
  openChat(q ? q.text : "", fromBook ? "book" : "digest");
  window.getSelection().removeAllRanges();
});
$chatFab.addEventListener("click", () => openChat(""));

function syncChatFab() {
  $chatFab.hidden = !onBookPage() || chat.open; // 阅读器顶栏有自己的「问 AI」
}

window.addEventListener("hashchange", () => {
  $askBtn.hidden = true;
  const m = location.hash.match(/^#\/(?:book|read)\/(\d+)/);
  if (!m || Number(m[1]) !== chat.bookId) closeChat(); // 换了书或离开书籍页
  setTimeout(syncChatFab, 300);
});

async function openChat(quote, src = "digest") {
  const b = currentBook;
  if (!b) return;
  if (chat.bookId !== b.id) {
    if (chat.ctrl) chat.ctrl.abort();
    Object.assign(chat, { bookId: b.id, messages: [], loaded: false, busy: false, ctrl: null, pending: null, quote: "" });
  }
  chat.book = b;
  if (quote) { chat.quote = quote.slice(0, 1500); chat.quoteSrc = src; }
  chat.open = true;
  document.body.classList.add("chat-open");
  applyChatW();
  $chat.hidden = false;
  $chatGrip.hidden = false;
  syncChatFab();
  renderChat();
  if (!chat.loaded) {
    try { chat.messages = await api(`/api/books/${b.id}/chat`); chat.loaded = true; }
    catch (e) { toast(e.message, true); }
    renderChat();
  }
  $chat.querySelector("#chat-input")?.focus();
}

function closeChat() {
  chat.open = false;
  $chat.hidden = true;
  $chatGrip.hidden = true;
  document.body.classList.remove("chat-open");
  syncChatFab();
}

function sourcesHTML(passages, mid) {
  if (!passages || !passages.length) return "";
  return `<details class="chat-src" id="src-${mid}">
    <summary>参考了 ${passages.length} 段原文</summary>
    ${passages.map((p) => `<div class="src-item" data-n="${p.n}">
      <div class="src-h">片段${p.n} · ${esc(p.label)}${p.ch != null ? `<a class="src-open" href="#/read/${chat.bookId}/${p.ch}/${p.b}/${p.nb || 1}">在原文中打开 ›</a>` : ""}</div>
      <div class="src-t">${esc(p.text)}</div></div>`).join("")}
  </details>`;
}

function msgHTML(m, i) {
  if (m.role === "user") {
    return `<div class="cm user">
      ${m.quote ? `<div class="cm-quote">${m.quote.startsWith("【原文】") ? `原文：「${esc(m.quote.slice(4))}」` : `「${esc(m.quote)}」`}</div>` : ""}
      <div class="cm-bubble">${esc(m.content)}</div></div>`;
  }
  return `<div class="cm ai" data-i="${i}">
    <div class="cm-md">${mdLite(m.content)}</div>
    ${sourcesHTML(m.sources, i)}</div>`;
}

function pendingHTML() {
  const p = chat.pending;
  if (!p) return "";
  if (p.error) {
    return `<div class="cm ai"><div class="cm-err">${esc(p.error)}
      <button class="btn small" id="chat-retry">重试</button></div></div>`;
  }
  const secs = Math.round((Date.now() - p.started) / 1000);
  let status;
  if (!p.gotSources) status = p.hasEpub === false ? "准备回答…" : "在原文里找相关段落…";
  else if (!p.text) status = (p.hasEpub ? (p.passages.length ? `找到 ${p.passages.length} 段相关原文，` : "原文里没找到直接相关的段落，") : "")
    + `正在思考${p.thought ? `（${p.thought} 字）` : ""} · ${secs}s`;
  return `<div class="cm ai pending">
    ${status ? `<div class="cm-status"><span class="dot-pulse"></span>${esc(status)}</div>` : ""}
    ${p.text ? `<div class="cm-md">${mdLite(p.text)}<span class="caret"></span></div>` : ""}
    ${p.text ? sourcesHTML(p.passages, "p") : ""}</div>`;
}

function emptyHTML(b) {
  const tips = chat.quote
    ? ["原书里是怎么写这段的？", "作者用了哪些例子来说明？", "这个说法和原文有出入吗？"]
    : ["这本书最核心的论证是怎么展开的？", "书里最有说服力的一个例子是什么？", "作者对反对意见是怎么回应的？"];
  return `<div class="chat-empty">
    <p>${b.has_epub
      ? "问任何关于这本书的问题，我会先在原文里找到相关段落，再结合原文详细解释，并标出处。"
      : "这本书还没导入原文，我只能凭对这本书的了解回答。把 EPUB 拖到页面上导入后，回答会直接引用原文。"}</p>
    <p class="muted">小技巧：在解读里选中一段文字，点浮出来的「💬 问 AI」，可以针对那段追问。</p>
    <div class="chat-tips">${tips.map((t) => `<button type="button" class="chip" data-tip="${esc(t)}">${esc(t)}</button>`).join("")}</div>
  </div>`;
}

function renderChat() {
  const b = chat.book;
  if (!b || !chat.open) return;
  const model = currentModel && currentModel.configured ? `${currentModel.provider_name} · ${currentModel.model}` : "未配置模型";
  const keepInput = $chat.querySelector("#chat-input")?.value || "";
  $chat.innerHTML = `
    <div class="chat-head">
      <div style="min-width:0">
        <div class="chat-title">问《${esc(b.title)}》</div>
        <div class="chat-sub">${b.has_epub ? `📖 基于原文 ${fmtChars(b.epub_chars)}检索` : "🧠 未导入原文"} · ${esc(model)}</div>
      </div>
      <div class="chat-tools">
        ${chat.messages.length ? `<button class="btn small ghost" id="chat-clear" title="清空这本书的对话记录">清空</button>` : ""}
        <button class="btn small ghost" id="chat-close" title="关闭（Esc）">✕</button>
      </div>
    </div>
    <div class="chat-body" id="chat-body">
      ${!chat.messages.length && !chat.pending ? (chat.loaded ? emptyHTML(b) : `<div class="muted" style="padding:20px">加载中…</div>`) : ""}
      ${chat.messages.map(msgHTML).join("")}
      <div id="chat-pending">${pendingHTML()}</div>
    </div>
    <div class="chat-foot">
      ${chat.quote ? `<div class="chat-quote"><span>${chat.quoteSrc === "book" ? "针对原文" : "针对"}：「${esc(chat.quote.length > 120 ? chat.quote.slice(0, 120) + "…" : chat.quote)}」</span>
        <button type="button" id="chat-unquote" title="不针对这段了">✕</button></div>` : ""}
      <div class="chat-input-row">
        <textarea id="chat-input" rows="2" placeholder="${chat.quote ? "想问这段什么？直接发送＝问原书里是怎么写的" : "问点什么… Enter 发送，Shift+Enter 换行"}">${esc(keepInput)}</textarea>
        <button class="btn primary" id="chat-send" ${chat.busy ? "disabled" : ""}>${chat.busy ? "回答中" : "发送"}</button>
      </div>
    </div>`;
  bindChat();
  scrollChat(true);
}

function scrollChat(force) {
  const body = $chat.querySelector("#chat-body");
  if (!body) return;
  const nearBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 120;
  if (force || nearBottom) body.scrollTop = body.scrollHeight;
}

let pendingRaf = 0;
function updatePending() {
  if (pendingRaf) return;
  pendingRaf = requestAnimationFrame(() => {
    pendingRaf = 0;
    const el = $chat.querySelector("#chat-pending");
    if (!el) return;
    el.innerHTML = pendingHTML();
    const retry = el.querySelector("#chat-retry");
    if (retry) retry.addEventListener("click", () => sendChat(chat.pending.question, chat.pending.quote, chat.pending.quoteSrc));
    scrollChat(false);
  });
}

function bindChat() {
  $chat.querySelector("#chat-close").addEventListener("click", closeChat);
  const clear = $chat.querySelector("#chat-clear");
  if (clear) clear.addEventListener("click", async () => {
    if (chat.busy || !confirm("清空这本书的所有对话记录？")) return;
    await api(`/api/books/${chat.bookId}/chat`, { method: "DELETE" });
    chat.messages = [];
    chat.pending = null;
    renderChat();
  });
  const unq = $chat.querySelector("#chat-unquote");
  if (unq) unq.addEventListener("click", () => { chat.quote = ""; renderChat(); });
  const input = $chat.querySelector("#chat-input");
  const send = () => {
    if (chat.busy) return;
    const q = input.value.trim() || (chat.quote ? "原书里是怎么写这段的？请给出原文，并详细解释作者的意思。" : "");
    if (!q) return;
    input.value = "";
    sendChat(q, chat.quote);
  };
  $chat.querySelector("#chat-send").addEventListener("click", send);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  $chat.querySelectorAll("[data-tip]").forEach((c) => c.addEventListener("click", () => {
    input.value = c.dataset.tip;
    send();
  }));
  const retry = $chat.querySelector("#chat-retry");
  if (retry) retry.addEventListener("click", () => sendChat(chat.pending.question, chat.pending.quote, chat.pending.quoteSrc));
}

// 点回答里的〔片段N〕：展开出处并高亮那一段
$chat.addEventListener("click", (e) => {
  const c = e.target.closest(".cite");
  if (!c) return;
  const box = c.closest(".cm");
  const det = box && box.querySelector(".chat-src");
  if (!det) return;
  det.open = true;
  const item = det.querySelector(`.src-item[data-n="${c.dataset.n}"]`);
  if (!item) return;
  item.scrollIntoView({ behavior: "smooth", block: "nearest" });
  item.classList.remove("flash");
  void item.offsetWidth;
  item.classList.add("flash");
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && chat.open && document.getElementById("settings").hidden) closeChat();
});

async function sendChat(question, quote, quoteSrc = chat.quoteSrc || "digest") {
  const bid = chat.bookId;
  chat.busy = true;
  chat.messages = chat.messages.filter(Boolean);
  chat.pending = { question, quote, quoteSrc, text: "", thought: 0, passages: [], gotSources: false, hasEpub: !!chat.book.has_epub, started: Date.now() };
  chat.quote = "";
  // 先把提问显示出来
  chat.messages.push({ role: "user", content: question, quote: (quoteSrc === "book" && quote ? "【原文】" : "") + quote, _local: true });
  renderChat();
  kickUsage();
  const tick = setInterval(updatePending, 1000);
  const ctrl = new AbortController();
  chat.ctrl = ctrl;
  try {
    const r = await fetch(`/api/books/${bid}/chat/stream`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, quote, quote_src: quoteSrc }), signal: ctrl.signal,
    });
    if (!r.ok) {
      let msg = `请求失败（${r.status}）`;
      try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
      throw new Error(msg);
    }
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "", done = false;
    while (!done) {
      const { value, done: end } = await reader.read();
      if (end) break;
      buf += dec.decode(value, { stream: true });
      let k;
      while ((k = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, k).trim();
        buf = buf.slice(k + 2);
        if (!line.startsWith("data:")) continue;
        const ev = JSON.parse(line.slice(5));
        if (chat.bookId !== bid) return; // 已经换书了
        const p = chat.pending;
        if (ev.type === "sources") Object.assign(p, { passages: ev.passages, hasEpub: ev.has_epub, gotSources: true });
        else if (ev.type === "thinking") p.thought = ev.chars;
        else if (ev.type === "delta") p.text += ev.text;
        else if (ev.type === "retry") { p.text = ""; p.thought = 0; }
        else if (ev.type === "error") throw new Error(ev.message);
        else if (ev.type === "done") {
          chat.messages = chat.messages.map((m) => (m._local ? { ...m, _local: false } : m));
          chat.messages.push({ role: "assistant", content: ev.text, sources: p.passages, id: ev.id });
          chat.pending = null;
          done = true;
        }
        updatePending();
      }
    }
    if (chat.pending && !done) throw new Error("连接中途断开了");
    renderChat();
  } catch (e) {
    if (e.name === "AbortError" || chat.bookId !== bid) return;
    // 失败的提问没存到后台：从列表里拿掉，放回输入框方便重试
    chat.messages = chat.messages.filter((m) => !m._local);
    chat.pending = { ...(chat.pending || {}), question, quote, error: e.message };
    renderChat();
  } finally {
    clearInterval(tick);
    if (chat.bookId === bid) { chat.busy = false; chat.ctrl = null; }
    const btn = $chat.querySelector("#chat-send");
    if (btn && chat.bookId === bid) { btn.disabled = false; btn.textContent = "发送"; }
    refreshUsage();
  }
}

// ------------------------------------------------------------ 启动
(async function init() {
  try {
    renderModelBtn(await api("/api/status"));
    providerList = (await api("/api/settings")).providers;
  } catch { /* 忽略 */ }
  refreshShelf().catch(() => {});
  refreshUsage();
  route();
})();
