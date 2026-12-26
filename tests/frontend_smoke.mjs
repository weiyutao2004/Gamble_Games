/* ============================================================
   frontend_smoke.mjs —— 零依赖前端冒烟测试（Node 18+，无需浏览器 / npm 包）
   ------------------------------------------------------------
   为什么需要它：`node --check` 只验证语法。函数嵌套/作用域错位（例如
   renderRows 被误嵌进 roleBadge 函数体内）语法上完全合法，但会让页面在
   运行时抛 ReferenceError。本脚本用最小 DOM / 网络桩真实执行 admin.js，
   断言渲染结果与错误分支行为。

   运行：  node tests/frontend_smoke.mjs
   ============================================================ */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const ADMIN_JS = path.join(ROOT, "static", "js", "admin.js");
const MAIN_JS = path.join(ROOT, "static", "js", "main.js");

// ---------------- 静态检查：addEventListener 引用的函数必须在本文件内定义 ----------------
// 回归背景：main.js 曾注册 btn-injection-repay 的监听器却漏写 doInjectionRepay 函数。
// vm 沙盒不触发 DOMContentLoaded（init 不执行），动态执行发现不了；而运行时该
// ReferenceError 恰好发生在"菜单已加载"之后，症状是致命条误报"无法加载游戏菜单"、
// 积分不再刷新、按钮点击无反应——这类"漏定义"只能靠静态扫描拦截。
for (const [label, file] of [
    ["main.js", MAIN_JS],
    ["admin.js", ADMIN_JS],
]) {
    const src = fs.readFileSync(file, "utf8");
    const defined = new Set(
        [...src.matchAll(/(?:async\s+)?function\s+([A-Za-z_$][\w$]*)/g)].map((m) => m[1]));
    for (const m of src.matchAll(/addEventListener\(\s*["'][^"']*["']\s*,\s*([A-Za-z_$][\w$]*)\s*\)/g)) {
        assert.ok(defined.has(m[1]),
            `${label}：addEventListener 引用的 ${m[1]} 未在本文件定义（运行时会 ReferenceError 并中断 init）`);
    }
}

// ---------------- 最小 DOM 桩 ----------------
function makeNode(tag, nodeType = 1) {
    const node = {
        tagName: String(tag).toUpperCase(),
        nodeType,
        children: [],
        attrs: {},
        listeners: {},
        style: {},
        className: "",
        textContent: "",
        value: "",
        disabled: false,
        setAttribute(k, v) { this.attrs[k] = v; },
        getAttribute(k) { return this.attrs[k]; },
        addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
        append(...kids) { for (const k of kids) this.children.push(k); },
        replaceChildren(...kids) { this.children.splice(0, this.children.length, ...kids); },
        appendChild(k) { this.children.push(k); return k; },
        remove() {},
        focus() {},
    };
    // classList（table.js/games.js 用它切换选中态 / 徽章配色）
    node.classList = {
        add(...cs) {
            const set = new Set(node.className.split(/\s+/).filter(Boolean));
            cs.forEach((c) => set.add(c));
            node.className = [...set].join(" ");
        },
        remove(...cs) {
            const set = new Set(node.className.split(/\s+/).filter(Boolean));
            cs.forEach((c) => set.delete(c));
            node.className = [...set].join(" ");
        },
        toggle(c, force) {
            const has = node.className.split(/\s+/).includes(c);
            const want = force === undefined ? !has : Boolean(force);
            if (want) node.classList.add(c); else node.classList.remove(c);
            return want;
        },
        contains(c) { return node.className.split(/\s+/).includes(c); },
    };
    // 简易选择器：只支持 .class（table.js 用它取面板内的牌区/说明行）
    const matchesClass = (n, sel) => sel.startsWith(".") &&
        String(n.className).split(/\s+/).includes(sel.slice(1));
    const collect = (n, sel, out) => {
        if (matchesClass(n, sel)) out.push(n);
        for (const c of n.children || []) collect(c, sel, out);
        return out;
    };
    node.querySelector = (sel) => collect(node, sel, [])[0] || null;
    node.querySelectorAll = (sel) => collect(node, sel, []).slice(1);
    // data-* 属性（main.js 用 dataset.gid 高亮菜单项）
    Object.defineProperty(node, "dataset", {
        get() {
            const d = {};
            for (const [k, v] of Object.entries(this.attrs)) {
                if (k.startsWith("data-")) {
                    d[k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = v;
                }
            }
            return d;
        },
    });
    // innerHTML = "" 需真的清空子节点（admin.js 用它重置容器）
    Object.defineProperty(node, "innerHTML", {
        get() { return this._html || ""; },
        set(v) { this._html = v; if (v === "") this.children.length = 0; },
    });
    Object.defineProperty(node, "text", {
        get() {
            if (this.nodeType === 3) return this.textContent;
            // 元素节点：自身 textContent + 所有子节点文本
            return (this.textContent || "") + this.children.map((c) => c.text).join("");
        },
    });
    return node;
}

function makeDocument() {
    const registry = new Map();
    return {
        registry,
        createElement: (tag) => makeNode(tag),
        createTextNode: (text) => Object.assign(makeNode("#text", 3), { textContent: String(text) }),
        getElementById(id) {
            if (!registry.has(id)) registry.set(id, Object.assign(makeNode("div"), { id }));
            return registry.get(id);
        },
        querySelectorAll(sel) {
            const out = [];
            for (const n of registry.values()) {
                if (matchesClassTop(n, sel)) out.push(n);
                for (const c of n.children || []) collectClass(c, sel, out);
            }
            return out;
        },
    };
}

const matchesClassTop = (n, sel) => sel.startsWith(".") &&
    String(n.className).split(/\s+/).includes(sel.slice(1));
const collectClass = (n, sel, out) => {
    if (matchesClassTop(n, sel)) out.push(n);
    for (const c of n.children || []) collectClass(c, sel, out);
    return out;
};

// ---------------- 执行 admin.js ----------------
const document = makeDocument();
let fetchImpl = async () => ({ status: 200, json: async () => ({ ok: true }) });

const sandbox = {
    document,
    window: { addEventListener: () => {} },
    location: { href: "" },
    confirm: () => true,
    console,
    setTimeout: () => 0,
    clearTimeout: () => {},
    fetch: (...args) => fetchImpl(...args),
    Number, Math, JSON, Promise, Error, Object, String, parseInt,
};
sandbox.globalThis = sandbox;

const LOCALE_JS = fs.readFileSync(path.join(ROOT, "static", "js", "locale.js"), "utf8");
const ctx = vm.createContext(sandbox);
vm.runInContext(LOCALE_JS, ctx, { filename: "static/js/locale.js" });
vm.runInContext(fs.readFileSync(ADMIN_JS, "utf8"), ctx, { filename: ADMIN_JS });

// 顶层声明的函数必须挂在全局作用域（被误嵌套进别的函数就会在这里暴露）
const api = vm.runInContext(
    "({ el, Num, roleBadge, renderRows, loadUsers, loadOverview, showToast, Api, init, loadAll })", ctx);
for (const name of ["el", "Num", "roleBadge", "renderRows", "loadUsers", "loadOverview", "showToast", "init", "loadAll"]) {
    assert.equal(typeof api[name], "function", `admin.js 顶层函数 ${name} 必须可全局访问（检查是否被误嵌套）`);
}
assert.ok(api.Api && typeof api.Api.get === "function", "Api 封装必须存在");

const ok = (label) => console.log(`  ✔ ${label}`);

/* ============================================================
   第二部分：多人牌桌 static/js/table.js
   ------------------------------------------------------------
   table.js 依赖 main.js 的 el/Api/showToast 与 games.js 的
   playSteps/resultBanner/动画工具。admin.js 与 main.js 都定义了 el/Api，
   不能装进同一个上下文，因此这里开一个新沙盒，按 main.js / games.js 的
   加载真实的导航逻辑，并为动画处理器提供同步桩。
   ============================================================ */
const TABLE_STATE = {
    ok: true,
    table: {
        tid: "baccarat", gid: "baccarat", name: "百家乐 · 公共桌", note: "全桌同一牌面",
        min_bet: 10, max_bet: null,
        picks: { player: "闲 1:1", banker: "庄 0.95:1", tie: "和 8:1" },
        phase: "betting", phase_name: "下注中", phase_seconds: 15,
        round_no: 3, seconds_left: 12.5, sealed: false, online: 2, total_bet: 300, me: "alice",
        seats: [
            { username: "alice", online: true, mine: true, bet: 100, pick: "banker", pick_name: "庄 0.95:1" },
            { username: "bob", online: true, mine: false, bet: 200, pick: "player", pick_name: "闲 1:1" },
            { username: "carol", online: false, mine: false, bet: 0, pick: null, pick_name: "" },
        ],
        my_bet: { pick: "banker", bet: 100 },
        history: [{ round_no: 2, summary: "闲胜 · 闲 8 : 庄 7", total_bet: 250, players: 2 }],
        board: {
            winner: "banker", winner_name: "庄",
            player_cards: ["7♥", "6♠"], banker_cards: ["A♠", "8♦"],
            player_total: 3, banker_total: 9, natural: false,
        },
        summary: "庄胜 · 闲 3 : 庄 9",
    },
    results: [
        { username: "alice", pick: "banker", pick_name: "庄 0.95:1", bet: 100, amount: 195, net: 95, won: true,
          message: "庄家 9 点 胜 闲家 3 点，押中 庄，赔 0.95:1（抽水 5%）" },
        { username: "bob", pick: "player", pick_name: "闲 1:1", bet: 200, amount: 0, net: -200, won: false,
          message: "开牌【庄】胜，押注【闲】未中" },
    ],
};
const GAMES_STUB = [
    { id: "holdem", name: "德州扑克", min_bet: 10 },
    { id: "baccarat", name: "百家乐", min_bet: 10, table_ready: true, table_note: "全桌同一牌面" },
    { id: "sicbo", name: "骰宝", min_bet: 10, table_ready: true, table_note: "全桌同一把骰子" },
    { id: "roulette", name: "轮盘", min_bet: 10, table_ready: true, table_note: "全桌同一开奖号码" },
];

const tDoc = makeDocument();
let tFetchImpl = async () => ({ status: 404, json: async () => ({ ok: false, error: "not found" }) });
const tSandbox = {
    document: tDoc,
    window: { addEventListener() {}, scrollTo() {} },
    location: { href: "http://localhost/" },
    history: { pushState(_state, _title, url) { tSandbox.location.href = url.href; } },
    bootstrap: {
        Modal: { getInstance: () => null },
        Toast: class { show() {} },
    },
    URL,
    console: { log: () => {} },
    setTimeout: () => 0,            // sleep/Toast 不真等（动画瞬间播完）
    clearTimeout: () => {},
    setInterval: () => 0,           // 轮询定时器不接真实时钟
    clearInterval: () => {},
    fetch: (...args) => tFetchImpl(...args),
    Number, Math, JSON, Promise, Error, Object, String, parseInt,
};
tSandbox.globalThis = tSandbox;
const tCtx = vm.createContext(tSandbox);
vm.runInContext(LOCALE_JS, tCtx, { filename: "static/js/locale.js" });
vm.runInContext(fs.readFileSync(MAIN_JS, "utf8"), tCtx, { filename: MAIN_JS });
vm.runInContext(`
    function sleep() { return Promise.resolve(); }
    // games.js 的 playSteps（去掉延时）：逐个步骤调用 stepHandler
    async function playSteps(ctl, steps) {
        for (const s of steps || []) {
            if (s.type === "result") continue;
            const handler = (ctl.stepHandlers || {})[s.type];
            if (handler) await handler(ctl, s.data, s);
        }
    }
    function dealCardInto(zoneEl, card) { const p = el("div", { class: "p-card", text: card }); zoneEl.append(p); return p; }
    function shakeCup() { return el("div", { class: "dice-cup shake", text: "🎲" }); }
    function diceInto(slotEl, symbol) { slotEl.textContent = symbol; slotEl.classList.remove("die-placeholder"); return slotEl; }
    function rouletteDisc() { return el("div", { class: "roulette-disc" }); }
    function resultBanner(data) { return el("div", { class: "result-banner " + (data.net > 0 ? "win" : "lose"), text: data.message }); }
    GAMES = ${JSON.stringify(GAMES_STUB)};
    buildLobby();
    refreshStats = async () => { await Api.get("/api/stats"); return {}; };
`, tCtx);

// ---------------- 大厅：分类、收藏、最近游玩与精选入口 ----------------
const library = new Map();
function openLibrary(username) {
    const doc = makeDocument();
    const filters = ["all", "cards", "table", "favorites", "recent"].map(key => {
        const button = makeNode("button");
        button.setAttribute("data-filter", key);
        return button;
    });
    doc.getElementById("favorite-icon").content = { cloneNode: () => makeNode("svg") };
    doc.querySelectorAll = sel => sel === "[data-filter]" ? filters : [];
    doc.querySelector = sel => filters.find(button => sel === `[data-filter="${button.dataset.filter}"]`);
    const ctx = vm.createContext({
        ...tSandbox, document: doc,
        localStorage: { getItem: key => library.get(key), setItem: (key, val) => library.set(key, val) },
    });
    vm.runInContext(LOCALE_JS, ctx);
    vm.runInContext(fs.readFileSync(MAIN_JS, "utf8"), ctx);
    const visit = vm.runInContext(`
        GAMES = ${JSON.stringify(GAMES_STUB)};
        buildLobby();
        setupCollection(${JSON.stringify(username)});
        setupShowcase();
        recordVisit;
    `, ctx);
    const menu = doc.getElementById("game-menu");
    return {
        visit, doc,
        visible: () => menu.children.filter(item => !item.hidden).map(item => item.dataset.game),
        select: key => filters.find(btn => btn.dataset.filter === key).listeners.click[0](),
        star: id => menu.children.find(item => item.dataset.game === id).querySelector(".favorite").listeners.click[0](),
    };
}
const lobby = openLibrary("alice");
lobby.select("cards");
assert.deepEqual(lobby.visible(), ["holdem"]);
lobby.select("table");
assert.deepEqual(lobby.visible(), ["baccarat", "roulette", "sicbo"]);
lobby.star("roulette");
lobby.visit("roulette");
lobby.visit("holdem");
lobby.visit("roulette");
const restored = openLibrary("alice");
restored.select("recent");
assert.deepEqual(restored.visible(), ["roulette", "holdem"]);
restored.select("favorites");
assert.deepEqual(restored.visible(), ["roulette"]);
const otherLibrary = openLibrary("bob");
otherLibrary.select("favorites");
assert.deepEqual(otherLibrary.visible(), []);
otherLibrary.select("recent");
assert.deepEqual(otherLibrary.visible(), []);
restored.star("roulette");
assert.deepEqual(restored.visible(), []);
assert.equal(restored.doc.getElementById("filter-empty").hidden, false);
lobby.doc.getElementById("featured-prev").listeners.click[0]();
assert.equal(lobby.doc.getElementById("featured-title").textContent, "轮盘");
lobby.doc.getElementById("featured-next").listeners.click[0]();
assert.equal(lobby.doc.getElementById("featured-title").textContent, "德州扑克");
ok("大厅分类、收藏、最近游玩按账号隔离，精选游戏切换正确");

// ---------------- 2a) 开牌动画：同一局只播一次 ----------------
const TABLE_JS = fs.readFileSync(path.join(ROOT, "static", "js", "table.js"), "utf8");
vm.runInContext(TABLE_JS, tCtx, { filename: "static/js/table.js" });
const ROOM_JS = fs.readFileSync(path.join(ROOT, "static", "js", "room.js"), "utf8");
const HOLDEM_HINTS_JS = fs.readFileSync(path.join(ROOT, "static", "js", "holdem-hints.js"), "utf8");
vm.runInContext(HOLDEM_HINTS_JS, tCtx, { filename: "static/js/holdem-hints.js" });
vm.runInContext(ROOM_JS, tCtx, { filename: "static/js/room.js" });
const tApi = vm.runInContext(
    "({ el, navigateView, tableRenderers, switchTable, stopTablePolling, leaveTable, buildTablePanel, " +
    "placeTableBet, withdrawTableBet, applyTableState, renderSeats, maybeAnimateRound, " +
    "playRoundSteps, pollTable, setTableCtl: (c) => { tableCtl = c; }, " +
    "getTableCtl: () => tableCtl, getAnimated: () => tableAnimatedRound })", tCtx);
for (const name of ["switchTable", "stopTablePolling", "leaveTable", "buildTablePanel", "placeTableBet",
                    "withdrawTableBet", "applyTableState", "renderSeats", "maybeAnimateRound", "playRoundSteps"]) {
    assert.equal(typeof tApi[name], "function", `table.js 顶层函数 ${name} 必须可全局访问（检查是否被误嵌套）`);
}
for (const gid of ["baccarat", "sicbo", "roulette"]) {
    const r = tApi.tableRenderers[gid];
    assert.ok(r && typeof r.init === "function" && typeof r.paint === "function" && typeof r.caption === "function",
        `tableRenderers.${gid} 必须提供 init/paint/caption 三个钩子`);
}
ok("table.js 顶层函数与 百家乐/骰宝/轮盘 渲染器全部就位");

const tCtl = tApi.buildTablePanel(GAMES_STUB.find((game) => game.id === "baccarat"));
tApi.tableRenderers.baccarat.init(tCtl);
tApi.setTableCtl(tCtl);                     // 模拟"这块面板就是当前牌桌"（下注按钮通过 tableCtl 找面板）
const dealSteps = [
    { index: 0, type: "deal", data: { zone: "player", card: "7♥" } },
    { index: 1, type: "deal", data: { zone: "banker", card: "A♠" } },
    { index: 2, type: "deal", data: { zone: "player", card: "6♠" } },
    { index: 3, type: "deal", data: { zone: "banker", card: "8♦" } },
    { index: 4, type: "result", data: { board: TABLE_STATE.table.board } },
];
const anim = tApi.maybeAnimateRound(tCtl, { round_no: 4, steps: dealSteps });
assert.ok(anim, "新的一局应立即开始播放动画");
await anim;                                   // 沙盒里的 sleep 是同步桩，动画瞬间完成
assert.equal(tApi.getAnimated(), 4, "该局应登记为已播放（防重复）");
assert.equal(tCtl.playerZone.children.length, 2, "闲家区应逐张亮出 2 张牌");
assert.equal(tCtl.bankerZone.children.length, 2, "庄家区应逐张亮出 2 张牌");
assert.match(tCtl.summaryEl.text, /【庄】胜/, "动画播完应显示本局公共说明");
assert.equal(tApi.maybeAnimateRound(tCtl, { round_no: 4, steps: dealSteps }), null,
    "同一局再次轮询不应重播动画");
ok("开牌动画按局去重（轮询重复拿到同一局不会重播）");

// ---------------- 2b) 结算阶段：静态牌面 + 座位表 + 各家输赢 ----------------
const payoutState = JSON.parse(JSON.stringify(TABLE_STATE));
payoutState.table.phase = "payout";
payoutState.table.phase_name = "结算中";
payoutState.table.phase_seconds = 6;
payoutState.table.seconds_left = 4.2;
tApi.applyTableState(tCtl, payoutState);
assert.equal(tCtl.playerZone.children.length, 2, "结算阶段应静态画出公共牌面");
assert.equal(tCtl.bankerZone.children.length, 2, "庄家牌面应完整显示");
assert.match(tCtl.seatsArea.text, /alice（我）/);
assert.match(tCtl.seatsArea.text, /庄 0\.95:1 · 100/);
assert.match(tCtl.seatsArea.text, /观战中/, "没下注的玩家应显示为观战");
assert.match(tCtl.allResultsArea.text, /本局各家输赢/);
assert.match(tCtl.allResultsArea.text, /押 庄 0\.95:1 100 → 返还 195/);
assert.match(tCtl.historyArea.text, /第 2 局：闲胜/, "应显示最近几局历史");
assert.equal(tCtl.btnBet.disabled, true, "结算阶段下注按钮应置灰");
assert.equal(tCtl.badgeRound.textContent, "第 3 局");
assert.match(tCtl.mineBox.text, /我的注：庄 0\.95:1 · 100/);
ok("结算阶段渲染：座位表 / 各家输赢 / 历史 / 静态牌面 / 按钮置灰");

// ---------------- 2c) 下注窗口：按钮可用 + 走 /bet 接口刷新 ----------------
const bettingState = JSON.parse(JSON.stringify(TABLE_STATE));
bettingState.table.phase = "betting";
bettingState.table.phase_name = "下注中";
bettingState.table.phase_seconds = 15;
bettingState.table.seconds_left = 9.5;
bettingState.table.sealed = false;
bettingState.results = null;
tApi.applyTableState(tCtl, bettingState);
assert.equal(tCtl.btnBet.disabled, false, "下注窗口内按钮应可用");
assert.equal(tCtl.btnWithdraw.disabled, false);
assert.match(tCtl.phaseCount.textContent || tCtl.phaseCount.text, /9\.5s/, "应显示下注窗口倒计时");

const tableCalls = [];
tFetchImpl = async (url, opts) => {
    tableCalls.push([url, opts && opts.method]);
    if (url === "/api/tables/baccarat/bet") {
        const body = JSON.parse(opts.body);
        assert.equal(body.pick, "banker");
        assert.equal(body.bet, 200);
        const resp = JSON.parse(JSON.stringify(bettingState));
        resp.table.my_bet = { pick: "banker", bet: 200 };
        resp.table.total_bet = 400;
        resp.player = { credits: 9800 };
        return { status: 200, json: async () => resp };
    }
    if (url === "/api/stats") return { status: 200, json: async () => ({ ok: true, player: { credits: 9800 } }) };
    return { status: 200, json: async () => ({ ok: true }) };
};
tCtl.amount.value = "200";
// 模拟点击「庄」筹码（table.js 通过 addEventListener("click") 绑定选中态）
const bankerChip = tCtl.pickBox.children[1];
assert.match(bankerChip.text, /庄 0\.95:1/);
bankerChip.listeners.click[0]();
assert.ok(bankerChip.classList.contains("selected"), "点击筹码应加选中态");
await tApi.placeTableBet();
assert.match(tCtl.mineBox.text, /200/, "下注成功后应以返回体刷新「我的注」");
assert.deepEqual(tableCalls[0], ["/api/tables/baccarat/bet", "POST"], "下注应 POST /bet");
assert.match(tDoc.getElementById("toast-area").text, /已下注 200 积分/);

// 撤注
tFetchImpl = async (url, opts) => {
    tableCalls.push([url, opts && opts.method]);
    if (url === "/api/tables/baccarat/withdraw") {
        const resp = JSON.parse(JSON.stringify(bettingState));
        resp.table.my_bet = null;
        resp.table.total_bet = 200;
        resp.refund = 200;
        return { status: 200, json: async () => resp };
    }
    if (url === "/api/stats") return { status: 200, json: async () => ({ ok: true, player: { credits: 10000 } }) };
    return { status: 200, json: async () => ({ ok: true }) };
};
await tApi.withdrawTableBet();
assert.match(tCtl.mineBox.text, /本轮未下注/, "撤注后应显示未下注");
ok("placeTableBet / withdrawTableBet 走接口并用返回体刷新面板");

// ---------------- 2d) 进入 / 离开牌桌 ----------------
tFetchImpl = async (url) => {
    if (url === "/api/tables/baccarat") return { status: 200, json: async () => TABLE_STATE };
    return { status: 200, json: async () => ({ ok: true }) };
};
tApi.navigateView("table:baccarat", { updateURL: false, focus: false });
await new Promise((resolve) => setImmediate(resolve));  // 等首次轮询返回
const fresh = tApi.getTableCtl();
assert.ok(fresh && fresh.gid === "baccarat", "switchTable 应建立新的牌桌控制器");
assert.match(fresh.pickBox.text, /和 8:1/, "新面板应渲染后端下发的押注项");
assert.equal(fresh.pickBox.children.length, 3, "押注项应与 table_picks 一一对应");
await tApi.leaveTable();
assert.equal(tApi.getTableCtl(), null, "离开牌桌应停止轮询并清空控制器");
assert.equal(tDoc.getElementById("game-container").children.length, 0, "离开牌桌应清空主内容区");
assert.equal(tDoc.getElementById("lobby").hidden, false, "离开牌桌应恢复大厅");
assert.match(tDoc.getElementById("toast-area").text, /已离开牌桌/);
ok("switchTable / leaveTable 建面板、渲染押注项与离席恢复");

// ============================================================
// 第二部分半：德州扑克房间 static/js/room.js
// ------------------------------------------------------------
// room.js 与 table.js 依赖同一批全局工具（el/Api/showToast/dealCardInto），
// 复用上面的 tCtx 沙盒，用桩数据走一遍「未入座 -> 行动面板 -> 离开」。
// ============================================================
tApi.applyTableState(fresh, bettingState);
assert.match(fresh.mineBox.textContent, /我的注|本轮未下注/, "加载德州扑克房间后公共桌仍可更新自己的押注");
const rApi = vm.runInContext(
    "({ openPokerRoom, stopRoomPolling, leavePokerRoom, buildRoomPanel, startRoomPolling, " +
    "pollRoom, applyRoomState, roomSit, roomAct, setRoomCtl: (c) => { roomCtl = c; }, " +
    "getRoomCtl: () => roomCtl })", tCtx);
for (const name of ["openPokerRoom", "stopRoomPolling", "leavePokerRoom", "buildRoomPanel", "startRoomPolling",
                    "pollRoom", "applyRoomState", "roomSit", "roomAct"]) {
    assert.equal(typeof rApi[name], "function", `room.js 顶层函数 ${name} 必须可全局访问（检查是否被误嵌套）`);
}
ok("room.js 顶层函数全部就位");

const ROOM_STATE_STUB = {
    ok: true,
    room: {
        rid: "holdem", phase: "preflop", phase_name: "翻牌前", hand_no: 3,
        small_blind: 20, big_blind: 40, min_buyin: 500, max_buyin: 5000, buyin_step: 100,
        max_seats: 6, seats_taken: 2, pot: 120, board: ["A♠", "7♦", "K♣"], actor: "bob", actor_seat: 1,
        seconds_left: 18, action_seconds: 25, online: 2,
        seats: [
            { seat: 0, username: "alice", stack: 900, street_bet: 40, invested: 80, folded: false,
              all_in: false, in_hand: true, dealt: true, cards_count: 2, cards: ["A♠", "K♦"],
              revealed: [], last_action: "call", online: true, is_dealer: true, is_sb: false,
              is_bb: false, is_actor: false },
            { seat: 1, username: "bob", stack: 960, street_bet: 40, invested: 40, folded: false,
              all_in: false, in_hand: true, dealt: true, cards_count: 2, cards: [],
              revealed: [], last_action: "", online: true, is_dealer: false, is_sb: false,
              is_bb: true, is_actor: true },
        ],
        me: { seated: true, seat: 0, username: "alice", stack: 900, street_bet: 40, invested: 80,
              cards: ["A♠", "K♦"], folded: false, all_in: false, in_hand: true, leaving: false,
              is_actor: false, can_act: false, to_call: 0, can_check: false, can_call: false,
              can_raise: false, can_all_in: false, min_raise_to: 0, max_raise_to: 900 },
        log: ["第 3 手开始，盲注 20/40"], last_result: null, history: [],
    },
};
let roomFetchImpl = async () => ({ status: 200, json: async () => ROOM_STATE_STUB });
tSandbox.fetch = (...args) => roomFetchImpl(...args);

// 打开房间 -> 轮询落地状态（未入座视角走一遍买入表单渲染）
tApi.navigateView("poker-room", { updateURL: false, focus: false });
await new Promise((resolve) => setImmediate(resolve));
const rCtl = rApi.getRoomCtl();
assert.ok(rCtl, "openPokerRoom 应建立房间控制器");
assert.equal(rCtl.seatNodes.length, 6);
assert.match(rCtl.seatSlots[0].className, /poker-seat-south/);
assert.match(rCtl.seatSlots[1].className, /poker-seat-north/);
assert.ok(rCtl.seatNodes[0].classList.contains("poker-seat-mine"));
assert.ok(rCtl.seatNodes[1].classList.contains("poker-seat-actor"));
assert.deepEqual(rCtl.seatSlots[0].children, [rCtl.seatNodes[0], rCtl.seatTotals[0]], "累计下注在座位框外");
assert.equal(rCtl.seatAmounts[0].textContent, "80");
assert.equal(rCtl.seatAmounts[1].textContent, "40");
assert.equal(rCtl.turnLabel.textContent, "轮到 bob");
assert.equal(rCtl.btnFold.disabled, true, "等待其他玩家时不能操作");
const firstBoardCard = rCtl.boardSlots[0].children[0];
ROOM_STATE_STUB.room.pot = 160;
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.potBox.textContent, "160", "公共牌不变时底池也要更新");
assert.equal(rCtl.boardSlots[0].children[0], firstBoardCard, "轮询不重播发牌");
ROOM_STATE_STUB.room.seats[1].street_bet = 0;
ROOM_STATE_STUB.room.phase = "flop";
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.ok(!rCtl.seatNodes[1].querySelector(".poker-seat-bet"));
assert.equal(rCtl.seatAmounts[1].textContent, "40", "换街清空本街下注但保留累计投入");
ok("openPokerRoom 建面板并轮询到房间状态");

const expectedSeatPositions = {
    4: ["south", "west", "north", "east"],
    5: ["south", "southwest", "northwest", "northeast", "southeast"],
    6: ["south", "southwest", "northwest", "north", "northeast", "southeast"],
};
for (const [size, positions] of Object.entries(expectedSeatPositions)) {
    const state = structuredClone(ROOM_STATE_STUB);
    state.room.me.seat = 4;
    state.room.seats = Array.from({ length: Number(size) }, (_, index) => ({
        ...state.room.seats[0], seat: index, username: `player${index}`,
    }));
    if (size === "4") state.room.seats[3].seat = 4; // 空号不会留在圆桌中
    rApi.applyRoomState(rCtl, state);
    assert.equal(rCtl.seatsArea.getAttribute("data-seats"), size);
    assert.deepEqual(Array.from(rCtl.seatSlots).filter((slot) => !slot.hidden)
        .map((slot) => slot.className.replace("poker-seat-slot poker-seat-", "")), positions);
    assert.equal(rCtl.seatNodes[0].querySelector(".poker-seat-name").textContent,
        size === "4" ? "player3" : "player4");
    assert.equal(rCtl.seatNodes[1].querySelector(".poker-seat-name").textContent, size === "6" ? "player5" : "player0");
}
ok("按人数对称排座，自己的座位固定在下方并保留轮转顺序");


// 模拟「未入座」与「轮到我行动」两种视角的按钮置灰逻辑
ROOM_STATE_STUB.room.me.seated = false;
ROOM_STATE_STUB.room.me.seat = null;
ROOM_STATE_STUB.room.seats = ROOM_STATE_STUB.room.seats.filter((s) => s.username !== "alice");
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.actionBar.style.display, "none", "未入座时应隐藏行动条");
assert.equal(rCtl.buyinBox.style.display, "", "未入座时应显示买入表单");
ok("未入座视角：买入表单显示 / 行动条隐藏");

ROOM_STATE_STUB.room.me = {
    seated: true, seat: 0, username: "alice", stack: 900, street_bet: 40, invested: 80,
    cards: ["A♠", "K♦"], folded: false, all_in: false, in_hand: true, leaving: false,
    is_actor: true, can_act: true, to_call: 0, can_check: true, can_call: false,
    can_raise: true, can_all_in: true, min_raise_to: 80, max_raise_to: 900,
};
ROOM_STATE_STUB.room.actor = "alice";
ROOM_STATE_STUB.room.actor_seat = 0;
ROOM_STATE_STUB.room.seats[0].is_actor = false;
ROOM_STATE_STUB.room.seats.unshift({
    seat: 0, username: "alice", stack: 900, is_actor: true, online: true, in_hand: true,
});
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.actionBar.style.display, "", "轮到行动时行动条显示");
assert.equal(rCtl.turnLabel.textContent, "轮到你");
assert.equal(rCtl.btnCheck.disabled, false, "可过牌时过牌按钮可用");
assert.equal(rCtl.btnCall.disabled, true, "无需跟注时跟注按钮置灰");
assert.equal(rCtl.btnRaise.disabled, false, "可加注时加注按钮可用");
assert.equal(rCtl.amount.min, 80, "加注输入框最小值 = 最小加注到");
assert.equal(rCtl.raiseSlider.min, 80);
assert.equal(rCtl.raiseSlider.max, 900);
assert.equal(rCtl.raiseSlider.value, "80");
rCtl.amount.value = "";
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.amount.value, "", "轮询保留正在编辑的加注金额");
assert.equal(rCtl.btnRaise.disabled, true, "空金额不能提交");
ROOM_STATE_STUB.room.me.to_call = 40;
ROOM_STATE_STUB.room.me.can_call = true;
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.callChips.textContent, "40");
assert.equal(rCtl.raiseControls.hidden, false);
rCtl.raiseSlider.value = "180";
rCtl.raiseSlider.listeners.input[0]({ target: rCtl.raiseSlider });
assert.equal(rCtl.amount.value, "180", "拖动滑条同步金额");
rCtl.amount.value = "275";
rCtl.amount.listeners.input[0]();
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.raiseSlider.value, "275", "输入合法金额同步滑条，轮询后仍保留");
assert.equal(rCtl.btnRaise.disabled, false);
rCtl.amount.value = "901";
rCtl.amount.listeners.input[0]();
assert.equal(rCtl.btnRaise.disabled, true, "超出筹码上限不可加注");
assert.equal(rCtl.amount.getAttribute("aria-invalid"), "true");
assert.equal(rCtl.raiseSlider.value, "275");
ROOM_STATE_STUB.room.me.max_raise_to = 80;
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.equal(rCtl.raiseSlider.disabled, true, "只剩一个合法金额时无需拖动");
assert.equal(rCtl.btnRaise.disabled, false, "短码仍可提交唯一合法金额");
ok("行动视角：加注滑条与输入框双向同步，校验牌桌限额");

ROOM_STATE_STUB.room.phase = "showdown";
ROOM_STATE_STUB.room.actor = null;
ROOM_STATE_STUB.room.me.can_act = false;
ROOM_STATE_STUB.room.last_result = {
    hand_no: 3,
    showdown: true,
    summary: "第 3 手 · 底池 160",
    pots: [{ amount: 120, winners: ["alice", "bob"] }, { amount: 40, winners: ["bob"] }],
    players: [
        { seat: 0, username: "alice", invested: 60, returned: 60, net: 0, cards: ["A♠", "K♦"], hand: "同花顺", best_cards: ["A♠", "7♦", "K♣", "K♦", "3♦"] },
        { seat: 1, username: "bob", invested: 100, returned: 100, net: 0, cards: ["2♣", "3♦"], hand: "同花顺" },
    ],
};
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.match(rCtl.resultArea.children[1].textContent, /alice.*投入 60.*收回 60/);
assert.ok(rCtl.seatNodes[0].classList.contains("poker-seat-winner"), "零净收益的主池平分者也应高亮");
assert.ok(rCtl.seatNodes[1].classList.contains("poker-seat-winner"));
assert.ok(rCtl.boardSlots[0].classList.contains("poker-winning-card"));
assert.match(rCtl.winnerBoard.children[0].text, /主池平分.*alice.*bob/);
assert.match(rCtl.winnerBoard.children[1].text, /边池赢家.*bob/);
const exposed = rCtl.seatNodes[1].querySelector(".poker-seat-reveal");
assert.deepEqual([...exposed.children].map((card) => card.textContent), ["2♣", "3♦"]);
ROOM_STATE_STUB.room.last_result.showdown = false;
ROOM_STATE_STUB.room.last_result.pots = [{ amount: 160, winners: ["bob"] }];
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.ok(rCtl.seatNodes[1].classList.contains("poker-seat-winner"), "弃牌直接收池也应高亮");
assert.ok(!rCtl.seatNodes[0].classList.contains("poker-seat-winner"));
assert.ok(!rCtl.seatNodes[1].querySelector(".poker-seat-reveal"), "弃牌收池不亮底牌");
ROOM_STATE_STUB.room.hand_no = 4;
ROOM_STATE_STUB.room.phase = "preflop";
rApi.applyRoomState(rCtl, ROOM_STATE_STUB);
assert.ok(!rCtl.seatNodes[1].querySelector(".poker-seat-reveal"), "下一手不显示上一手亮出的底牌");
assert.ok(!rCtl.seatNodes[1].classList.contains("poker-seat-winner"), "下一手清掉上一手赢家高亮");
assert.ok(rCtl.winnerBoard.hidden);
assert.ok(!rCtl.boardSlots[0].classList.contains("poker-winning-card"));
ok("座位外显示累计投入，结算区高亮主池平分与边池赢家，并在下一手清除");

console.log("\n✅ 前端冒烟测试通过：static/js/admin.js + static/js/table.js + static/js/room.js");

console.log("\n✅ 前端冒烟测试通过：static/js/admin.js + static/js/table.js");

// ---------------- 1) roleBadge ----------------
assert.match(api.roleBadge("admin").text, /管理员/);
assert.match(api.roleBadge("player").text, /玩家/);
assert.match(api.roleBadge("superadmin").text, /庄家/);
ok("roleBadge 按角色返回徽章");

// ---------------- 2) renderRows：行 / 单元格 / 按钮（普通管理员视角） ----------------
const rows = [
    {
        username: "admin", role: "admin", created_at: "2026-01-01T00:00:00",
        has_save: false, credits: 10000, net: 0, games_played: 0, games_won: 0,
        games_pushed: 0, win_rate: 0, outstanding: 0, injection_outstanding: 0,
        equity: 10000, bankrupt: false, in_progress: false,
    },
    {
        username: "alice", role: "player", created_at: "2026-01-02T00:00:00",
        has_save: true, credits: 1234, net: 100, games_played: 3, games_won: 1,
        games_pushed: 1, win_rate: 0.3333, outstanding: 500, injection_outstanding: 1200,
        equity: 734, bankrupt: false, in_progress: true,
    },
    {
        username: "boss", role: "superadmin", created_at: "2026-01-03T00:00:00",
        has_save: true, credits: -500, net: 0, games_played: 0, games_won: 0,
        games_pushed: 0, win_rate: 0, outstanding: 0, injection_outstanding: 0,
        equity: -500, bankrupt: false, in_progress: false,
    },
];
api.renderRows(rows, "admin");
const tbody = document.getElementById("users-body");
assert.equal(tbody.children.length, 3, "三行账号应生成三行表格");

const [rowSelf, rowOther, rowHouse] = tbody.children;
assert.equal(rowSelf.children.length, 14);
assert.equal(rowOther.children.length, 14);
assert.equal(rowHouse.children.length, 14);

const buttonsOf = (row) => {
    const found = [];
    const walk = (n) => { if (n.tagName === "BUTTON") found.push(n); (n.children || []).forEach(walk); };
    walk(row);
    return found;
};
// 普通管理员视角：没有「注资」按钮（注资列显示「无权限」），其余操作齐全
assert.deepEqual(buttonsOf(rowSelf).map((b) => b.textContent),
    ["降级", "重置", "删存档"], "自己的行不应出现「删账号」");
assert.deepEqual(buttonsOf(rowOther).map((b) => b.textContent),
    ["未允许", "提权", "重置", "删存档", "删账号"], "他人行应有全部操作");
assert.deepEqual(buttonsOf(rowHouse).map((b) => b.textContent),
    [], "庄家行没有任何操作按钮");
assert.match(rowHouse.text, /庄家账号：不可降级 \/ 重置 \/ 删除/);
assert.match(rowOther.text, /无权限/, "普通管理员看不到注资按钮");
assert.match(rowOther.text, /1,200/, "未归还注资应千分位格式化");
assert.match(rowOther.text, /对局中/, "进行中的对局应有状态徽章");
assert.match(rowOther.text, /1,234/, "积分应千分位格式化");
assert.match(rowSelf.text, /无存档/, "未玩过的账号应标注「无存档」");
assert.match(rowHouse.text, /-500/, "赌场账户负余额应显示为负数");
ok("renderRows 渲染 14 列 / 状态徽章 / 按身份区分操作按钮");

const accessSwitch = buttonsOf(rowOther).find((b) => b.attrs.role === "switch");
assert.equal(accessSwitch.attrs["aria-checked"], "false");
fetchImpl = async (url, opts) => {
    assert.equal(url, "/api/admin/users/alice/research-access");
    const { enabled } = JSON.parse(opts.body);
    return { status: 200, json: async () => ({ ok: true, research_access: enabled }) };
};
await accessSwitch.listeners.click[0]();
assert.equal(accessSwitch.attrs["aria-checked"], "true");
assert.equal(accessSwitch.textContent, "已允许");
await accessSwitch.listeners.click[0]();
assert.equal(accessSwitch.attrs["aria-checked"], "false");
ok("管理开关可更新普通玩家的概率研究权限");

// ---------------- 3) 空列表占位 ----------------
api.renderRows([], "admin");
assert.equal(tbody.children.length, 1, "空列表应只渲染一行占位");
assert.equal(tbody.children[0].children[0].attrs.colspan, 14, "占位行应跨 14 列");
ok("空列表渲染占位行");

// ---------------- 4) init()：汇总 + 账号表全流程 ----------------
const calls = [];
const overview = {
    accounts: 3, admins: 1, super_admins: 1, players_with_save: 1,
    casino_credits: -500, injection_outstanding: 1200, total_credits: 10734,
    total_outstanding: 500, total_games: 3, bankrupt: 0, in_progress: 1,
};
fetchImpl = async (url) => {
    calls.push(url);
    if (url === "/api/admin/overview") {
        return { status: 200, json: async () => ({ ok: true, admin: "admin", is_super_admin: true, overview }) };
    }
    if (url === "/api/admin/users") {
        return { status: 200, json: async () => ({ ok: true, admin: "admin", users: rows }) };
    }
    return { status: 404, json: async () => ({ ok: false, error: "not found" }) };
};

await api.init();
assert.deepEqual(calls, ["/api/admin/overview", "/api/admin/users"], "init 应依次拉取汇总与账号表");
assert.equal(document.getElementById("admin-name").textContent, "admin", "顶栏应显示当前管理员");
assert.equal(document.getElementById("overview-cards").children.length, 11, "应渲染 11 张汇总卡片");
assert.match(document.getElementById("overview-cards").text, /10,734/, "汇总卡片应格式化金额");
assert.match(document.getElementById("overview-cards").text, /-500/, "赌场账户负余额应原样展示");
assert.equal(document.getElementById("users-body").children.length, 3, "init 后应渲染账号表");

// 超管视角（is_super_admin: true）：玩家/管理员行出现「注资」按钮，庄家行仍是「—」
const [sRowSelf, sRowAlice, sRowHouse] = document.getElementById("users-body").children;
assert.match(buttonsOf(sRowAlice).map((b) => b.textContent).join(","), /注资/, "超管可对玩家注资");
assert.match(buttonsOf(sRowSelf).map((b) => b.textContent).join(","), /注资/, "超管可对管理员注资");
assert.equal(buttonsOf(sRowHouse).length, 0, "庄家行仍无任何按钮");
assert.match(sRowHouse.text, /—/, "庄家行注资列显示占位符");
ok("init() 拉取并渲染汇总卡片 + 账号表（超管视角含注资列）");

// ---------------- 5) 403 -> toast ｜ 401 -> 跳登录 ----------------
const toastArea = document.getElementById("toast-area");
toastArea.children.length = 0;
fetchImpl = async () => ({ status: 403, json: async () => ({ ok: false, error: "需要管理员权限" }) });
await assert.rejects(() => api.Api.get("/api/admin/users"));
assert.equal(toastArea.children.length, 1, "403 应弹出提示");
assert.match(toastArea.text, /需要管理员权限/);
ok("403 弹出「需要管理员权限」提示");

sandbox.location.href = "";
fetchImpl = async () => ({ status: 401, json: async () => ({ ok: false, error: "请先登录" }) });
await assert.rejects(() => api.Api.get("/api/admin/users"));
assert.equal(sandbox.location.href, "/login", "401 应跳转登录页");
ok("401 跳转 /login");

// ---------------- 6) 后端报错：ok=false -> toast；网络异常 -> 告警条 ----------------
toastArea.children.length = 0;
fetchImpl = async () => ({ status: 500, json: async () => ({ ok: false, error: "boom" }) });
await api.loadAll();
assert.equal(toastArea.children.length, 2, "汇总与账号表两次失败各弹一次提示");
assert.match(toastArea.text, /boom/);
ok("后端返回 ok:false 时弹出错误提示");

fetchImpl = async () => { throw new Error("network down"); };
await api.loadAll();
const fatalBar = document.getElementById("fatal-bar");
assert.equal(fatalBar.style.display, "block", "请求异常应显示告警条");
assert.match(fatalBar.textContent, /network down/);
ok("请求异常显示告警条");

console.log("\n✅ 前端冒烟测试通过：static/js/admin.js");
