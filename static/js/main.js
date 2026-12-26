/* ============================================================
   main.js —— 赌场模拟器前端主控（版本 v3 · 多用户版）
   ------------------------------------------------------------
   职责：
   1. HTTP 封装（Api.get / Api.post；401 自动跳登录页）
   2. 登录态探测（/api/auth/me），未登录跳 /login
   3. 从 /api/games 动态生成大厅与游戏模式
   4. 顶栏用户名/积分/总局数/胜率/净收益实时刷新
   5. 排行榜弹窗（/api/leaderboard）
   6. 调用 games.js 中按 game_id 注册的渲染函数搭建面板
   ============================================================ */
console.log("[casino] main.js v3 loaded");

const Api = {
    async get(url) {
        const r = await fetch(url);
        if (r.status === 401) { location.href = "/login"; throw new Error(tr("登录已过期")); }
        const data = await r.json();
        if (r.status === 403 && url.startsWith("/api/research/")) {
            researchAccess = false;
            document.getElementById("btn-research").hidden = true;
            if (currentGid === "research") {
                document.getElementById("game-container").replaceChildren(
                    el("div", { class: "alert alert-warning", role: "alert", text: data.error }));
            }
        }
        return data;
    },
    async post(url, body) {
        const r = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body || {}),
        });
        if (r.status === 401) { location.href = "/login"; throw new Error(tr("登录已过期")); }
        return r.json();
    },
};

// ---------- 全局状态 ----------
let GAMES = [];            // 游戏菜单元信息
let currentGid = null;
let researchAccess = false;
let resumeRequest = 0;
const gameViews = new Map();

// ---------- 工具：轻量 DOM 构建 ----------
function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
        if (k === "class") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k.startsWith("on")) {
            // onClick / onChange 等驼峰键 -> 对应小写事件名 "click"/"change"
            // 注意：addEventListener 的事件类型区分大小写，"Click" 收不到真实点击事件
            node.addEventListener(k.slice(2).toLowerCase(), v);
        } else node.setAttribute(k, v);
    }
    for (const c of children) {
        if (c == null) continue;
        node.append(c.nodeType ? c : document.createTextNode(c));
    }
    return node;
}

// ---------- 页面初始化 ----------
async function init() {
    try {
        // 登录态探测：未登录直接跳登录页（无需加载菜单）
        const me = await Api.get("/api/auth/me");
        if (!me.ok || !me.logged_in) {
            location.href = "/login";
            return;
        }

        // 管理员入口：服务端按 role 实时判定（提权/降级立即生效，无需重新登录）
        if (me.is_admin) {
            const btnAdmin = document.getElementById("btn-admin");
            if (btnAdmin) {
                btnAdmin.hidden = false;
                btnAdmin.addEventListener("click", () => { location.href = "/admin"; });
            }
            // 自助重置仅对管理员及以上开放：普通玩家不能自行重置（重置会凭空补足积分）
            const btnResetTop = document.getElementById("btn-reset");
            if (btnResetTop) btnResetTop.hidden = false;
        }

        // 赌场账户（庄家）提示：后端会拒绝其一切游戏/借贷请求。不提示的话，
        // 症状就是"界面能点、积分永远不动"，会被误以为页面坏了。
        if (me.is_super_admin) {
            showFatal(tr("👑 当前登录的是 <strong>赌场账户（庄家 / 超级管理员）</strong>：不能参与游戏与借贷，") +
                tr("仅用于 <a href='/admin'>管理面板</a> 记录赌场盈亏。想试玩请退出后用普通玩家账号登录。"));
        }

        // 加载游戏菜单
        const gamesData = await Api.get("/api/games");
        if (!gamesData.ok) throw new Error(tr("接口返回异常: /api/games"));
        GAMES = gamesData.games || [];

        researchAccess = me.research_access === true;
        buildLobby();
        setupCollection(me.username);
        setupShowcase();
        document.getElementById("account-name").textContent = me.username;
        setupGameNavigation();
        navigateView(viewFromURL(), { updateURL: false, focus: false });
        await refreshStats();

        document.getElementById("btn-logout").addEventListener("click", async () => {
            if (!confirm(tr("确定退出登录吗？进行中的对局将被放弃。"))) return;
            await Api.post("/api/auth/logout");
            location.href = "/login";
        });
        document.getElementById("btn-reset").addEventListener("click", async () => {
            if (!confirm(tr("确定重置本人积分与所有统计吗？将同时清空借款、注资与进行中的对局（仅影响当前账号）"))) return;
            await Api.post("/api/reset");
            await refreshStats();
            showToast(tr("已重置"), "info");
        });
        // 排行榜
        document.getElementById("btn-leaderboard").addEventListener("click", openLeaderboard);
        document.getElementById("btn-leaderboard-refresh").addEventListener("click", renderLeaderboard);
        // 借贷面板
        document.getElementById("btn-loan").addEventListener("click", openLoanModal);
        document.getElementById("btn-loan-apply").addEventListener("click", doLoanApply);
        document.getElementById("btn-loan-repay").addEventListener("click", doLoanRepay);
        document.getElementById("btn-loan-default").addEventListener("click", doLoanDefault);
        document.getElementById("btn-injection-repay").addEventListener("click", doInjectionRepay);
    } catch (err) {
        // 后端未启动 / 网络异常 / 页面脚本版本不匹配时给出明确提示
        showFatal(tr("无法加载游戏菜单：") + err.message +
            tr("。请确认后端已运行（终端执行 <code>python app.py</code>），并 <strong>Ctrl+F5 强制刷新</strong>"));
    }
}

const CLUB_GAMES = {
    holdem: ["Texas Hold’em", "cards"], baccarat: ["Baccarat", "table"],
    roulette: ["Roulette", "table"], sicbo: ["Sic Bo", "table"],
    blackjack: ["Blackjack", "cards"], poker: ["Stud Poker", "cards"],
    videopoker: ["Video Poker", "arcade"], slots: ["Slots", "arcade"],
};
let recordVisit;

function selectGame(game) {
    const modes = getGameModes(game);
    if (modes.length > 1) openModes(game);
    else navigateView(modes[0].id);
}

function buildLobby() {
    const cards = document.getElementById("game-menu");
    const order = Object.keys(CLUB_GAMES);
    const orderedGames = [...GAMES].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
    for (const game of orderedGames) {
        const modes = getGameModes(game);
        for (const mode of modes) gameViews.set(mode.id, { ...mode, game });
        if (game.variants?.length) gameViews.set(game.id, gameViews.get(modes[0].id));

        const action = modes.length > 1 ? tr("选择模式") : tr("开始游戏");
        const subtitle = globalThis.englishMessages ? action : CLUB_GAMES[game.id]?.[0] || action;
        cards.append(el("article", { class: "lobby-card", "data-game": game.id },
            el("button", { type: "button", class: "card-launch", "aria-label": game.name + " · " + action,
                onClick: () => selectGame(game) },
                el("span", { class: "lobby-card-art", "aria-hidden": "true" }),
                el("span", { class: "lobby-card-info" },
                    el("strong", { text: game.name }),
                    el("small", { text: subtitle }),
                    el("span", { class: "lobby-card-arrow", "aria-hidden": "true", text: "→" }))),
            el("button", { class: "favorite", type: "button", "aria-label": tr`收藏 ${game.name}` })));
    }
    gameViews.set("research", { id: "research", title: tr("概率研究"), kind: "research" });
    document.getElementById("btn-research").hidden = !researchAccess;
}

// Keep each player's shortcuts on this device. Storage may be unavailable in private mode.
function setupCollection(username) {
    const storageKey = "aurum.library." + username;
    const menu = document.getElementById("game-menu");
    const items = Array.from(menu.children);
    const filters = document.querySelectorAll("[data-filter]");
    const empty = document.getElementById("filter-empty");
    let active = "all";
    let saved;
    try { saved = JSON.parse(localStorage.getItem(storageKey)); } catch { /* memory only */ }
    const validIds = (ids) => Array.isArray(ids) ? ids.filter(id => Object.hasOwn(CLUB_GAMES, id)) : [];
    const favorites = new Set(validIds(saved?.favorites));
    let recent = validIds(saved?.recent);
    let warned = false;

    function save() {
        try {
            localStorage.setItem(storageKey, JSON.stringify({ favorites: [...favorites], recent }));
        } catch {
            if (!warned) showToast(tr("收藏和最近游玩仅在本次打开期间可用。"), "info");
            warned = true;
        }
    }

    function filterBy(key) {
        active = key;
        for (const btn of filters) btn.setAttribute("aria-pressed", String(btn.dataset.filter === key));
        const sorted = key === "recent" ? [...items].sort((a, b) =>
            recent.indexOf(a.dataset.game) - recent.indexOf(b.dataset.game)) : items;
        menu.replaceChildren(...sorted);
        for (const item of items) {
            const id = item.dataset.game;
            item.hidden = !(key === "all" || key === CLUB_GAMES[id]?.[1] ||
                (key === "favorites" && favorites.has(id)) || (key === "recent" && recent.includes(id)));
        }
        empty.hidden = items.some(item => !item.hidden);
        empty.textContent = key === "favorites" ? tr("点击游戏封面上的星标即可收藏。") : tr("最近游玩的游戏将显示在这里。");
    }
    for (const btn of filters) btn.addEventListener("click", () => {
        const key = btn.dataset.filter;
        filterBy(active === key ? "all" : key);
    });
    for (const item of items) {
        const id = item.dataset.game;
        const button = item.querySelector(".favorite");
        button.append(document.getElementById("favorite-icon").content.cloneNode(true));
        button.setAttribute("aria-pressed", String(favorites.has(id)));
        button.addEventListener("click", () => {
            if (favorites.has(id)) favorites.delete(id);
            else favorites.add(id);
            button.setAttribute("aria-pressed", String(favorites.has(id)));
            save();
            if (active === "favorites") {
                filterBy(active);
                document.querySelector('[data-filter="favorites"]').focus({ preventScroll: true });
            }
        });
    }
    document.getElementById("nav-lobby").addEventListener("click", () => {
        filterBy("all");
        window.scrollTo(0, 0);
    });
    recordVisit = id => {
        recent = [id, ...recent.filter(other => other !== id)];
        save();
        if (active === "recent") filterBy(active);
    };
}

function setupShowcase() {
    const featured = ["holdem", "roulette", "blackjack"].map(id => GAMES.find(g => g.id === id)).filter(Boolean);
    if (!featured.length) return;
    const hero = document.getElementById("showcase");
    let index = 0;
    function show(offset) {
        index = (index + offset + featured.length) % featured.length;
        const game = featured[index];
        hero.dataset.game = game.id;
        document.getElementById("featured-title").textContent = game.name;
        document.getElementById("featured-modes").textContent = getGameModes(game).map(m => m.name).join("   ·   ");
        document.getElementById("featured-dots").replaceChildren(...featured.map((_, i) =>
            el("span", { class: i === index ? "current" : "" })));
    }
    document.getElementById("featured-prev").addEventListener("click", () => show(-1));
    document.getElementById("featured-next").addEventListener("click", () => show(1));
    document.getElementById("featured-play").addEventListener("click", () => selectGame(featured[index]));
    document.getElementById("featured-rules").addEventListener("click", () => openRules(featured[index]));
    show(0);
    hero.hidden = false;
}

function getGameModes(game) {
    const solo = tr("单人游玩");
    const publicTable = tr("公共牌桌");
    if (game.id === "holdem") {
        return [
            { id: game.id, name: tr("单人对庄"), title: tr("德州扑克 · 单人对庄"), kind: "solo" },
            { id: "poker-room", name: tr("多人对战"), title: tr("德州扑克 · 多人对战"), kind: "room" },
            { id: "poker-practice", name: tr("人机练习桌"), title: tr("德州扑克 · 人机练习桌"), kind: "room" },
        ];
    }
    if (game.variants?.length) {
        return game.variants.flatMap((variant) => [
            { id: `${game.id}:${variant.id}`, name: solo, title: `${game.name} · ${variant.name}`, kind: "solo", variant },
            { id: `table:${variant.table_id}`, name: publicTable, title: `${game.name} · ${variant.name} · ${publicTable}`, kind: "table", variant },
        ]);
    }
    const modes = [{ id: game.id, name: solo, title: game.table_ready ? `${game.name} · ${solo}` : game.name, kind: "solo" }];
    if (game.table_ready) modes.push({ id: `table:${game.id}`, name: publicTable, title: `${game.name} · ${publicTable}`, kind: "table" });
    return modes;
}

function openModes(game) {
    const dialog = document.getElementById("mode-dialog");
    dialog.dataset.game = game.id;
    document.getElementById("mode-title").textContent = game.name;
    const list = document.getElementById("mode-list");
    list.replaceChildren();
    const modes = getGameModes(game);
    const groups = game.variants?.length ? game.variants : [null];
    for (const variant of groups) {
        const group = el("div", { class: "mode-group" });
        if (variant) group.append(el("h3", { text: variant.name }));
        for (const mode of modes.filter((item) => (item.variant ?? null) === variant)) {
            const isCurrent = currentGid === mode.id;
            group.append(el("button", { type: "button", class: "mode-option", "data-gid": mode.id,
                "aria-current": isCurrent ? "page" : "false", onClick: () => {
                    dialog.close();
                    navigateView(mode.id);
                } },
                el("span", { text: mode.name }),
                el("span", { "aria-hidden": "true", text: isCurrent ? "✓" : "→" })));
        }
        list.append(group);
    }
    if (!dialog.open) {
        if (currentGid) openGameDialog(dialog);
        else dialog.showModal();
    }
}

function viewFromURL() {
    return new URLSearchParams(location.search).get("view");
}

function setupGameNavigation() {
    const fullscreenButton = document.getElementById("btn-fullscreen");
    fullscreenButton.hidden = !document.fullscreenEnabled || !document.documentElement.requestFullscreen;
    syncFullscreen();
    document.addEventListener("fullscreenchange", syncFullscreen);
    fullscreenButton.addEventListener("click", toggleFullscreen);
    window.addEventListener("popstate", () => navigateView(viewFromURL(), { updateURL: false }));

    document.getElementById("btn-back-lobby").addEventListener("click", () => navigateView(null));
    document.getElementById("btn-research").addEventListener("click", () => navigateView("research"));
    document.getElementById("btn-close-modes").addEventListener("click", () => document.getElementById("mode-dialog").close());
    document.getElementById("btn-game-modes").addEventListener("click", () => openModes(gameViews.get(currentGid).game));
    document.getElementById("quick-rules").addEventListener("click", () => openViewRules(gameViews.get(currentGid)));
    document.getElementById("btn-game-rules").addEventListener("click", () => openViewRules(gameViews.get(currentGid)));
}

function navigateView(id, { updateURL = true, focus = true } = {}) {
    const view = gameViews.get(id);
    if (id === "research" && !researchAccess) {
        showToast(tr("没有概率研究访问权限"), "error");
        id = null;
    }
    const next = id && view ? view.id : null;
    const lobby = document.getElementById("lobby");
    const shell = document.getElementById("game-shell");
    const container = document.getElementById("game-container");
    if (next === currentGid && lobby.hidden === Boolean(next)) return;

    stopTablePolling();
    stopRoomPolling();
    const modes = document.getElementById("mode-dialog");
    if (modes.open) modes.close();
    for (const dialog of container.querySelectorAll("dialog[open]")) dialog.close();
    closeGameMenus();
    container.replaceChildren();
    document.getElementById("game-tools").replaceChildren();
    currentGid = next;
    lobby.hidden = Boolean(next);
    shell.hidden = !next;

    const url = new URL(location.href);
    if (next) url.searchParams.set("view", next);
    else url.searchParams.delete("view");
    if (updateURL && url.href !== location.href) history.pushState(null, "", url);
    for (const link of document.querySelectorAll(".language-switch")) {
        const languageURL = new URL(url);
        languageURL.searchParams.set("lang", link.lang);
        link.href = languageURL;
    }

    if (!next) {
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        if (focus) {
            document.getElementById("lobby-title").focus({ preventScroll: true });
            window.scrollTo(0, 0);
            refreshStats().catch(() => {});
        }
        return;
    }

    const title = document.getElementById("game-view-title");
    const [name, ...modeNames] = view.title.split(" · ");
    title.replaceChildren(name);
    if (modeNames.length) title.append(el("span", { class: "game-view-mode", text: modeNames.join(" · ") }));
    if (view.game) recordVisit?.(view.game.id);
    shell.dataset.kind = view.kind;
    shell.dataset.game = view.game?.id || "research";
    document.getElementById("quick-rules").hidden = view.kind === "research";
    document.getElementById("game-wallet").hidden = view.kind === "research";
    document.getElementById("btn-game-rules").hidden = view.kind === "research";
    document.getElementById("btn-game-modes").hidden = !view.game || getGameModes(view.game).length < 2;
    container.scrollTop = 0;
    window.scrollTo(0, 0);
    if (focus) title.focus({ preventScroll: true });

    if (view.kind === "room") openPokerRoom(next === "poker-practice");
    else if (view.kind === "table") switchTable(next.slice(6));
    else if (view.kind === "research") openResearch();
    else renderSolo(view, container);
}

function closeGameMenus() {
    for (const button of document.querySelectorAll("[data-bs-toggle='dropdown'].show")) {
        bootstrap.Dropdown.getInstance(button)?.hide();
    }
    bootstrap.Modal.getInstance(document.getElementById("rules-modal"))?.hide();
}

function syncFullscreen() {
    const button = document.getElementById("btn-fullscreen");
    const active = Boolean(document.fullscreenElement);
    const label = tr(active ? "退出全屏" : "全屏");
    button.querySelector("span").textContent = label;
    button.setAttribute("aria-label", label);
    button.setAttribute("title", label);
    button.setAttribute("aria-pressed", String(active));
}

async function toggleFullscreen() {
    try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
    } catch {
        showToast(tr("浏览器无法开启全屏"), "info");
    }
}

function renderSolo(view, container) {
    const game = view.game;
    const renderer = gameRenderers[game.id];
    if (!renderer) {
        container.append(el("div", { class: "game-panel text-danger",
            text: tr`缺少前端渲染器：${game.id}（请在 static/js/games.js 注册）` }));
        return;
    }
    renderer({ game, variantId: view.variant?.id, container, Api, refreshStats, showToast, el });
    const stage = container.querySelector(".game-stage");
    if (stage) stage.dataset.title = CLUB_GAMES[game.id]?.[0] || game.name;
    const amount = container.querySelector("#solo-bet");
    if (amount) addWagerChips(amount, game);
}

// Presets only update the visible field. Submitting a bet is always a separate action.
function addWagerChips(input, game) {
    const values = [10, 50, 100, 500, 1000].filter(n => n >= game.min_bet && (!game.max_bet || n <= game.max_bet));
    if (!values.length) return;
    const chips = values.map(value => el("button", {
        class: "wager-chip", type: "button", text: value, "data-value": value,
        onClick: () => {
            if (input.disabled) return;
            input.value = value;
            input.dispatchEvent(new Event("input", { bubbles: true }));
        },
    }));
    function sync() {
        for (const chip of chips) {
            chip.setAttribute("aria-pressed", String(Number(input.value) === Number(chip.dataset.value)));
        }
    }
    input.addEventListener("input", sync);
    sync();
    input.closest(".bet-row").prepend(el("div", { class: "wager-chips" }, ...chips));
}

function gameDialog(id, title, ...content) {
    const label = el("h2", { id, text: title });
    const dialog = el("dialog", { class: "game-dialog", "aria-labelledby": id },
        el("header", { class: "game-dialog-header" }, label,
            el("button", { type: "button", class: "btn-close", "aria-label": tr("关闭"), onClick: () => dialog.close() })),
        ...content);
    return dialog;
}

function addGameTool(button) {
    document.getElementById("game-tools").append(button);
}

function openGameDialog(dialog) {
    const options = document.querySelector("#game-shell [data-bs-toggle='dropdown']");
    if (options) {
        bootstrap.Dropdown.getInstance(options)?.hide();
        options.focus();
    }
    dialog.showModal();
}

async function refreshResumableGames() {
    const request = ++resumeRequest;
    try {
        const result = await Api.get("/api/active-games");
        if (request !== resumeRequest || currentGid || !result.ok) return;
        const list = document.getElementById("resume-list");
        const views = result.views.map((id) => gameViews.get(id)).filter(Boolean);
        list.replaceChildren(...views.map((view) => el("button", {
            type: "button", class: "mode-option", "data-gid": view.id, onClick: () => navigateView(view.id),
        }, el("span", { text: view.title }), el("span", { "aria-hidden": "true", text: "→" }))));
        document.getElementById("resume-area").hidden = views.length === 0;
    } catch {
        // The game cards remain available if the active-game summary cannot be loaded.
    }
}

function openViewRules(view) {
    if (view.kind === "room") {
        openRules({ name: view.title, rules: [[tr("玩牌流程"), [
            tr("每人两张底牌，最多发五张公共牌。翻牌前、翻牌、转牌、河牌各有一轮行动。"),
            tr("有下注时可跟注、加注或弃牌。无人下注时也可过牌。"),
            tr("摊牌以最强五张牌比较，平手均分可争底池。全下时可能形成边池。"),
        ]]] });
        return;
    }
    const { game, variant } = view;
    if (!variant) return openRules(game, view.title);
    const [payoutTitle, [, tieRule]] = game.rules.at(-1);
    openRules({ ...game, payouts: variant.payouts, rules: [...game.rules.slice(0, -1), [payoutTitle, [variant.note, tieRule]]] }, view.title);
}

// ---------- 游戏规则弹窗 ----------
function openRules(game, heading = game.name) {
    const title = document.getElementById("rules-modal-title");
    const body = document.getElementById("rules-modal-body");
    if (!title || !body) return;
    title.textContent = tr`${heading} · 游戏规则`;
    body.innerHTML = "";

    if (game.description) {
        body.append(el("p", { class: "small text-secondary mb-2", text: game.description }));
    }

    // 详细规则章节（后端 game.rules：[(章节, [要点...]), ...]）
    const sections = game.rules || [];
    if (sections.length) {
        for (const [sec, points] of sections) {
            const box = el("div", { class: "mb-3" });
            box.append(el("h6", { class: "fw-bold text-warning mb-1", text: sec }));
            const ul = el("ul", { class: "mb-0 ps-3" });
            for (const pt of points) ul.append(el("li", { class: "small mb-1", text: pt }));
            box.append(ul);
            body.append(box);
        }
    } else {
        body.append(el("p", { class: "text-secondary small", text: tr("该游戏暂无详细规则说明。") }));
    }

    // 赔率一览
    const payouts = game.payouts || [];
    if (payouts.length) {
        body.append(el("h6", { class: "fw-bold text-warning mt-2 mb-1", text: tr("赔率一览") }));
        const tbl = el("table", { class: "table table-sm", style: "max-width:420px;white-space:nowrap;" });
        tbl.append(el("thead", {}, el("tr", {},
            el("th", { text: tr("下注项") }), el("th", { text: tr("赔率") }))));
        const tb = el("tbody", {});
        for (const [n, o] of payouts) tb.append(el("tr", {}, el("td", { text: n }), el("td", { text: o })));
        tbl.append(tb);
        body.append(tbl);
    }

    if (game.min_bet != null) body.append(el("div", { class: "small text-secondary mt-2",
        text: tr`下注限额：最低 ${game.min_bet ?? "--"} 积分${game.max_bet != null ? tr("，最高 ") + game.max_bet + tr(" 积分") : ""}。虚拟积分，仅学习娱乐。` }));

    const modalEl = document.getElementById("rules-modal");
    if (typeof bootstrap !== "undefined" && bootstrap.Modal) {
        bootstrap.Modal.getOrCreateInstance(modalEl).show();
    } else {
        modalEl.classList.add("show");
        modalEl.style.display = "block";
    }
}

// ---------- 顶栏统计刷新 ----------
async function refreshStats() {
    const data = await Api.get("/api/stats");
    if (data && data.auth === false) { location.href = "/login"; return {}; }   // 会话过期
    const p = data.player || {};
    document.getElementById("stat-username").textContent = p.username ?? "--";
    document.getElementById("stat-credits").textContent = Num(p.credits);
    document.getElementById("game-credits").textContent = Num(p.credits);
    document.getElementById("stat-played").textContent = p.games_played ?? 0;
    document.getElementById("stat-winrate").textContent = p.win_rate != null ? (p.win_rate * 100).toFixed(1) + "%" : "--";
    const net = p.net ?? 0;
    const netNode = document.getElementById("stat-net");
    netNode.textContent = Num(net);
    netNode.className = (net > 0 ? "text-success" : net < 0 ? "text-danger" : "");
    const badge = document.getElementById("bankrupt-badge");
    if (badge) badge.hidden = !p.bankrupt;
    if (!currentGid) refreshResumableGames();
    return p;
}

// ---------- 排行榜 ----------
async function openLeaderboard() {
    const modalEl = document.getElementById("leaderboard-modal");
    renderLeaderboard();
    if (typeof bootstrap !== "undefined") bootstrap.Modal.getOrCreateInstance(modalEl).show();
}

async function renderLeaderboard() {
    const box = document.getElementById("leaderboard-body");
    box.innerHTML = "";
    try {
        const r = await Api.get("/api/leaderboard");
        const rows = r.leaderboard || [];
        if (!rows.length) {
            box.append(el("div", { class: "text-secondary small", text: tr("还没有任何玩家战绩。") }));
            return;
        }
        const tbl = el("table", { class: "table table-sm table-striped mb-0", style: "white-space:nowrap;" });
        tbl.append(el("thead", {}, el("tr", {},
            el("th", { text: "#" }),
            el("th", { text: tr("玩家") }),
            el("th", { class: "text-end", text: tr("净收益") }),
            el("th", { class: "text-end", text: tr("积分") }),
            el("th", { class: "text-end", text: tr("欠款") }),
            el("th", { class: "text-end", title: tr("赌场注资（未归还）"), text: tr("注资") }),
            el("th", { class: "text-end", text: tr("总局数") }),
            el("th", { class: "text-end", text: tr("胜率") }),
            el("th", { class: "text-end", text: tr("净资产") }))));
        const tb = el("tbody", {});
        const leaders = rows.slice(0, 3);
        box.append(el("div", { class: "podium" }, ...leaders.map(row =>
            el("div", {}, el("small", { text: "#" + row.rank }),
                el("strong", { text: row.username }), el("span", { text: Num(row.net) + " " + tr("积分") })))));
        for (const row of rows) {
            const injection = row.injection_outstanding || 0;
            tb.append(el("tr", { class: row.username === document.getElementById("stat-username").textContent ? "my-rank" : "" },
                el("td", { text: row.rank }),
                el("td", {}, row.username,
                    injection > 0 ? el("span", { class: "badge text-bg-warning ms-1", text: tr("注资中") }) : null),
                el("td", { class: "text-end fw-bold " + (row.net > 0 ? "text-success" : row.net < 0 ? "text-danger" : ""), text: Num(row.net) }),
                el("td", { class: "text-end", text: Num(row.credits) }),
                el("td", { class: "text-end " + (row.outstanding > 0 ? "text-danger" : "text-secondary"), text: Num(Math.round(row.outstanding || 0)) }),
                el("td", { class: "text-end " + (injection > 0 ? "text-warning fw-bold" : "text-secondary"), text: injection > 0 ? Num(Math.round(injection)) : "—" }),
                el("td", { class: "text-end", text: row.games_played }),
                el("td", { class: "text-end", text: (row.win_rate * 100).toFixed(1) + "%" }),
                el("td", { class: "text-end" + (row.bankrupt ? " text-danger fw-bold" : ""), text: row.bankrupt ? tr("⚠️ 破产") : Num(Math.round(row.equity)) })));
        }
        tbl.append(tb);
        box.append(el("div", { class: "table-responsive" }, tbl));
        box.append(el("div", { class: "text-secondary small mt-2",
            text: tr("排序规则：有未归还赌场注资的玩家一律排在没有注资的玩家之后，组内按净收益降序；净资产 = 积分 − 欠款 − 未归还注资。") }));
    } catch (e) {
        box.append(el("div", { class: "text-danger small", text: tr("加载排行榜失败：") + e.message }));
    }
}

function Num(n) { return n == null ? "--" : n.toLocaleString(); }

// ---------- Toast ----------
function showToast(text, type = "success") {
    const area = document.getElementById("toast-area");
    const t = el("div", { class: `toast align-items-center border-0 ${type === "error" ? "text-bg-danger" : type === "info" ? "text-bg-secondary" : "text-bg-success"}`, role: "alert" },
        el("div", { class: "d-flex" },
            el("div", { class: "toast-body", text }),
            el("button", { type: "button", class: "btn-close btn-close-white me-2 m-auto", onClick: () => t.remove() })
        ));
    area.append(t);
    t._bootstrap?.dispose?.();
    if (typeof bootstrap !== "undefined") {
        t._bootstrap = new bootstrap.Toast(t, { delay: 2200 });
        t._bootstrap.show();
    }
    setTimeout(() => t.remove(), 2600);
}

// ---------- 虚拟借贷系统 ----------
function openLoanModal() {
    const elModal = document.getElementById("loan-modal");
    if (!elModal) { showFatal(tr("缺少借贷面板 #loan-modal")); return; }
    refreshLoanStatus();
    if (typeof bootstrap !== "undefined") bootstrap.Modal.getOrCreateInstance(elModal).show();
}

async function refreshLoanStatus() {
    const box = document.getElementById("loan-status");
    if (!box) return;
    box.innerHTML = "";
    try {
        const r = await Api.get("/api/loan/status");
        const loans = r.loans || [];
        const outstanding = Math.round(r.total_outstanding || 0);
        const equity = Math.round(r.equity ?? 0);
        const quota = Math.round(r.quota || 0);
        const avail = Math.max(0, Math.round(r.available_quota || 0));
        // 概要行
        const head = el("div", { class: "d-flex justify-content-between flex-wrap gap-2 mb-2 small" });
        head.append(
            el("div", { text: tr("积分 ") + Num(r.credits ?? 0) }),
            el("div", { text: tr("欠款 ") + outstanding }),
            el("div", { text: tr("额度50% ") + quota }),
            el("div", { text: tr("可借 ") + avail }));
        box.append(head);
        // 破产/净资产提示
        if (r.bankrupt) {
            box.append(el("div", { class: "alert alert-danger py-2 mb-2 small", text: tr("⚠️ 已破产（资不抵债）：净资产 ") + equity + tr("。请尽快偿还欠款，破产状态下无法下注。") }));
        } else {
            box.append(el("div", { class: "small text-secondary mb-2", text: tr("净资产（积分−欠款）：") + equity + tr(" 积分") }));
        }
        // 赌场注资（须归还）：未归还期间排行榜后置
        const injSummary = document.getElementById("injection-summary");
        if (injSummary) {
            const injOutstanding = Math.round(r.injection_outstanding || 0);
            injSummary.innerHTML = "";
            if (injOutstanding > 0) {
                injSummary.className = "small text-warning mb-1";
                injSummary.append(el("div", { text: tr("未归还注资：") + Num(injOutstanding) + tr(" 积分（归还后才会恢复正常排名）") }));
                for (const x of (r.injections || []).filter((it) => it.status !== "paid")) {
                    injSummary.append(el("div", { class: "text-secondary",
                        text: "#" + x.injection_id + "  " + Math.round(x.amount) + tr(" 积分 · ") + x.start_date + tr(" · 未归还") }));
                }
            } else {
                injSummary.className = "small text-secondary mb-1";
                injSummary.textContent = tr("当前没有未归还的赌场注资。");
            }
        }
        // 借款列表
        if (loans.length) {
            box.append(el("div", { class: "small fw-semibold mb-1", text: tr("借款记录（共 ") + loans.length + tr(" 笔）：") }));
            for (const l of loans) {
                const st = l.status === "pending" ? tr("未结清") : l.status === "default" ? tr("已违约") : tr("已结清");
                box.append(el("div", { class: "small text-secondary", text: "#" + l.loan_id + "  " + l.amount + tr(" 积分 · ") + l.days + tr(" 天 · ") + st + tr(" · 应还 ") + Math.round(l.owed || 0) }));
            }
        } else {
            box.append(el("div", { class: "text-secondary small", text: tr("当前无借款记录。") }));
        }
    } catch (e) {
        box.append(el("div", { class: "text-danger small", text: tr("获取借款状态失败：") + e.message }));
    }
}

async function doLoanApply() {
    const amount = parseInt(document.getElementById("loan-amount").value, 10);
    const days = parseInt(document.getElementById("loan-days").value, 10);
    if (!amount || amount <= 0) return showToast(tr("请输入有效借款金额"), "error");
    if (!days || days <= 0) return showToast(tr("请输入有效期限"), "error");
    const r = await Api.post("/api/loan/apply", { amount: amount, days: days });
    if (r.status !== "success") return showToast(r.message || tr("申请失败"), "error");
    showToast(r.message || tr("借款成功"), "success");
    await refreshLoanStatus();
    await refreshStats();
}

async function doLoanRepay() {
    const repayInput = document.getElementById("loan-repay-amount");
    const repayVal = repayInput ? parseInt(repayInput.value, 10) : NaN;
    const body = {};
    if (Number.isFinite(repayVal) && repayVal > 0) body.amount = repayVal;   // 部分还款
    const r = await Api.post("/api/loan/repay", body);
    if (r.status !== "success") return showToast(r.message || tr("还款失败"), "error");
    showToast(r.message || tr("还款成功"), "success");
    if (repayInput) repayInput.value = "";
    await refreshLoanStatus();
    await refreshStats();
}

async function doLoanDefault() {
    if (!confirm(tr("确定触发违约吗？将计收罚息并影响积分。"))) return;
    const r = await Api.post("/api/loan/default", {});
    if (r.status !== "default") return showToast(r.message || tr("操作失败"), "error");
    showToast(r.message || tr("已触发违约"), "error");
    await refreshLoanStatus();
    await refreshStats();
}

async function doInjectionRepay() {
    // 归还赌场注资（全额或部分）。注意：init() 在注册 btn-injection-repay 监听器时
    // 按名引用本函数——它必须保持在 main.js 顶层（函数声明会被提升），一旦漏写，
    // 运行时 ReferenceError 会中断 init，导致积分不刷新、按钮全部失灵。
    const repayInput = document.getElementById("injection-repay-amount");
    const repayVal = repayInput ? parseInt(repayInput.value, 10) : NaN;
    const body = {};
    if (Number.isFinite(repayVal) && repayVal > 0) body.amount = repayVal;   // 部分归还
    const r = await Api.post("/api/loan/repay-injection", body);
    if (r.status !== "success") return showToast(r.message || tr("归还失败"), "error");
    showToast(r.message || tr("归还注资成功"), "success");
    if (repayInput) repayInput.value = "";
    await refreshLoanStatus();
    await refreshStats();
}

// ---------- 全局 JS 错误提示条 ----------
function showFatal(html) {
    const bar = document.getElementById("fatal-bar");
    if (!bar) return;
    bar.innerHTML = html;
    bar.style.display = "block";
}

// 捕获未处理的 JS 错误与资源加载错误，直接显示在页面顶部
window.addEventListener("error", (e) => {
    const msg = e.message || tr("未知错误");
    const file = e.filename ? encodeHtml(e.filename.split("/").pop()) : "";
    if (msg.includes("404") || msg.includes("Failed to fetch")) {
        showFatal(tr`⚠️ 资源或接口加载失败（${file || ""}）。后端没启动？检查终端 <code>python app.py</code> 是否在运行。`);
    } else if (globalThis.__doNotShowFatal !== true) {
        showFatal(tr`⚠️ 页面脚本出错：<code>${encodeHtml(msg)}</code>${file ? ` @ ${file}` : ""}。请 <strong>Ctrl+F5 强制刷新</strong>；若仍有问题请把本提示截图发给开发者。`);
    }
});

function encodeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// 未处理的 Promise 拒绝一并提示（fetch/JSON 异常最常见于此）
window.addEventListener("unhandledrejection", (e) => {
    showFatal(tr`⚠️ 异步请求失败：${encodeHtml(String(e.reason))}。请确认后端已启动并 F5 刷新。`);
});

window.addEventListener("DOMContentLoaded", init);
