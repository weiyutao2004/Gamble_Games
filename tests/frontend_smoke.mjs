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
        setAttribute(k, v) { this.attrs[k] = v; },
        getAttribute(k) { return this.attrs[k]; },
        addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
        append(...kids) { for (const k of kids) this.children.push(k); },
        remove() {},
    };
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
    };
}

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
