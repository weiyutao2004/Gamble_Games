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
        appendChild(k) { this.children.push(k); return k; },
        remove() {},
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

const ctx = vm.createContext(sandbox);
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
   原行为补齐这些依赖（playSteps 去掉真实延时，让动画瞬间播完）。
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
    { id: "baccarat", name: "百家乐", min_bet: 10, table_ready: true, table_note: "全桌同一牌面" },
    { id: "sicbo", name: "骰宝", min_bet: 10, table_ready: true, table_note: "全桌同一把骰子" },
    { id: "roulette", name: "轮盘", min_bet: 10, table_ready: true, table_note: "全桌同一开奖号码" },
];

const tDoc = makeDocument();
let tFetchImpl = async () => ({ status: 404, json: async () => ({ ok: false, error: "not found" }) });
const tSandbox = {
    document: tDoc,
    window: { addEventListener: () => {} },
    location: { href: "" },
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
vm.runInContext(`
    function el(tag, attrs = {}, ...children) {
        const node = document.createElement(tag);
        for (const [k, v] of Object.entries(attrs)) {
            if (k === "class") node.className = v;
            else if (k === "text") node.textContent = v;
            else if (k.startsWith("on")) node.addEventListener(k.slice(2).toLowerCase(), v);
            else node.setAttribute(k, v);
        }
        for (const c of children) {
            if (c == null) continue;
            node.append(c.nodeType ? c : document.createTextNode(c));
        }
        return node;
    }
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
    function showToast(text, type = "success") { document.getElementById("toast-area").append(el("div", { class: "toast " + type, text })); }
    async function refreshStats() { await Api.get("/api/stats"); return {}; }
    const Api = {
        async get(url) { const r = await fetch(url); return r.json(); },
        async post(url, body) {
            const r = await fetch(url, { method: "POST",
                headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
            return r.json();
        },
    };
    let currentGid = null;
    let GAMES = ${JSON.stringify(GAMES_STUB)};
`, tCtx);

// ---------------- 2a) 开牌动画：同一局只播一次 ----------------
const TABLE_JS = fs.readFileSync(path.join(ROOT, "static", "js", "table.js"), "utf8");
vm.runInContext(TABLE_JS, tCtx, { filename: "static/js/table.js" });
const tApi = vm.runInContext(
    "({ el, tableRenderers, switchTable, stopTablePolling, leaveTable, buildTablePanel, " +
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

const tCtl = tApi.buildTablePanel(GAMES_STUB[0]);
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
assert.match(tCtl.resultArea.text, /本局各家输赢/);
assert.match(tCtl.resultArea.text, /押 庄 0\.95:1 100 → 返还 195/);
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
await tApi.switchTable("baccarat");
await tApi.pollTable();                       // 等首次轮询返回（switchTable 里的定时器是桩）
const fresh = tApi.getTableCtl();
assert.ok(fresh && fresh.gid === "baccarat", "switchTable 应建立新的牌桌控制器");
assert.match(fresh.pickBox.text, /和 8:1/, "新面板应渲染后端下发的押注项");
assert.equal(fresh.pickBox.children.length, 3, "押注项应与 table_picks 一一对应");
await tApi.leaveTable();
assert.equal(tApi.getTableCtl(), null, "离开牌桌应停止轮询并清空控制器");
assert.equal(tDoc.getElementById("game-container").children.length, 0, "离开牌桌应清空主内容区");
assert.equal(tDoc.getElementById("welcome").style.display, "", "离开牌桌应恢复欢迎页");
assert.match(tDoc.getElementById("toast-area").text, /已离开牌桌/);
ok("switchTable / leaveTable 建面板、渲染押注项与离席恢复");

console.log("\n✅ 前端冒烟测试通过：static/js/admin.js + static/js/table.js");

// ---------------- 1) roleBadge ----------------
assert.match(api.roleBadge("admin").text, /管理员/);
assert.match(api.roleBadge("player").text, /玩家/);
ok("roleBadge 按角色返回徽章");

// ---------------- 2) renderRows：行 / 单元格 / 按钮 ----------------
const rows = [
    {
        username: "admin", role: "admin", created_at: "2026-01-01T00:00:00",
        has_save: false, credits: 10000, net: 0, games_played: 0, games_won: 0,
        games_pushed: 0, win_rate: 0, outstanding: 0, equity: 10000,
        bankrupt: false, in_progress: false,
    },
    {
        username: "alice", role: "player", created_at: "2026-01-02T00:00:00",
        has_save: true, credits: 1234, net: 100, games_played: 3, games_won: 1,
        games_pushed: 1, win_rate: 0.3333, outstanding: 500, equity: 734,
        bankrupt: false, in_progress: true,
    },
];
api.renderRows(rows, "admin");
const tbody = document.getElementById("users-body");
assert.equal(tbody.children.length, 2, "两行账号应生成两行表格");

const [rowSelf, rowOther] = tbody.children;
assert.equal(rowSelf.children.length, 12, "每行应有 12 个单元格（与表头一致）");
assert.equal(rowOther.children.length, 12, "每行应有 12 个单元格（与表头一致）");

const buttonsOf = (row) => {
    const found = [];
    const walk = (n) => { if (n.tagName === "BUTTON") found.push(n); (n.children || []).forEach(walk); };
    walk(row);
    return found;
};
// 行内按钮 = 调分（设为 / ± 加减）+ 操作；「删账号」只应出现在他人行
const CREDIT_BUTTONS = ["设为", "± 加减"];
assert.deepEqual(buttonsOf(rowSelf).map((b) => b.textContent),
    [...CREDIT_BUTTONS, "降级", "重置", "删存档"], "自己的行不应出现「删账号」");
assert.deepEqual(buttonsOf(rowOther).map((b) => b.textContent),
    [...CREDIT_BUTTONS, "提权", "重置", "删存档", "删账号"], "他人行应有全部操作");
assert.match(rowOther.text, /对局中/, "进行中的对局应有状态徽章");
assert.match(rowOther.text, /1,234/, "积分应千分位格式化");
assert.match(rowSelf.text, /无存档/, "未玩过的账号应标注「无存档」");
ok("renderRows 渲染 12 列 / 状态徽章 / 按身份区分操作按钮");

// ---------------- 3) 空列表占位 ----------------
api.renderRows([], "admin");
assert.equal(tbody.children.length, 1, "空列表应只渲染一行占位");
assert.equal(tbody.children[0].children[0].attrs.colspan, 12, "占位行应跨 12 列");
ok("空列表渲染占位行");

// ---------------- 4) init()：汇总 + 账号表全流程 ----------------
const calls = [];
const overview = {
    accounts: 2, admins: 1, players_with_save: 1, total_credits: 11234,
    total_outstanding: 500, total_games: 3, bankrupt: 0, in_progress: 1,
};
fetchImpl = async (url) => {
    calls.push(url);
    if (url === "/api/admin/overview") {
        return { status: 200, json: async () => ({ ok: true, admin: "admin", overview }) };
    }
    if (url === "/api/admin/users") {
        return { status: 200, json: async () => ({ ok: true, admin: "admin", users: rows }) };
    }
    return { status: 404, json: async () => ({ ok: false, error: "not found" }) };
};

await api.init();
assert.deepEqual(calls, ["/api/admin/overview", "/api/admin/users"], "init 应依次拉取汇总与账号表");
assert.equal(document.getElementById("admin-name").textContent, "admin", "顶栏应显示当前管理员");
assert.equal(document.getElementById("overview-cards").children.length, 8, "应渲染 8 张汇总卡片");
assert.match(document.getElementById("overview-cards").text, /11,234/, "汇总卡片应格式化金额");
assert.equal(document.getElementById("users-body").children.length, 2, "init 后应渲染账号表");
ok("init() 拉取并渲染汇总卡片 + 账号表");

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
