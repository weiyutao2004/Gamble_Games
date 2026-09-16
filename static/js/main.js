/* ============================================================
   main.js —— 赌场模拟器前端主控（版本 v2）
   ------------------------------------------------------------
   职责：
   1. HTTP 封装（Api.get / Api.post）
   2. 从 /api/games 动态生成侧边菜单（新增游戏自动出现）
   3. 顶栏积分/总局数/胜率/净收益实时刷新
   4. 调用 games.js 中按 game_id 注册的渲染函数搭建面板
   ============================================================ */
console.log("[casino] main.js v2 loaded");

const Api = {
    async get(url) {
        const r = await fetch(url);
        return r.json();
    },
    async post(url, body) {
        const r = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body || {}),
        });
        return r.json();
    },
};

// ---------- 全局状态 ----------
let GAMES = [];            // 游戏菜单元信息
let currentGid = null;     // 当前选中的游戏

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
        // 加载游戏菜单
        const gamesData = await Api.get("/api/games");
        if (!gamesData.ok) throw new Error("接口返回异常: /api/games");
        GAMES = gamesData.games || [];

        buildMenu();
        await refreshStats();

        document.getElementById("btn-reset").addEventListener("click", async () => {
            if (!confirm("确定重置玩家积分与所有统计吗？")) return;
            await Api.post("/api/reset");
            await refreshStats();
            showToast("已重置", "info");
            if (currentGid) switchGame(currentGid);   // 重建面板（含黑杰克待结算态）
        });
        // 借贷面板
        document.getElementById("btn-loan").addEventListener("click", openLoanModal);
        document.getElementById("btn-loan-apply").addEventListener("click", doLoanApply);
        document.getElementById("btn-loan-repay").addEventListener("click", doLoanRepay);
        document.getElementById("btn-loan-default").addEventListener("click", doLoanDefault);
    } catch (err) {
        // 后端未启动 / 网络异常 / 页面脚本版本不匹配时给出明确提示
        showFatal("无法加载游戏菜单：" + err.message +
            "。请确认后端已运行（终端执行 <code>python app.py</code>），并 <strong>Ctrl+F5 强制刷新</strong>");
    }
}

function buildMenu() {
    const menu = document.getElementById("game-menu");
    for (const g of GAMES) {
        menu.append(
            el("div", { class: "menu-item", "data-gid": g.id, text: `${emojiof(g.id)} ${g.name}`, onClick: () => switchGame(g.id) })
        );
    }
    // 研究入口（非游戏，独立面板）
    menu.append(
        el("div", { class: "menu-item", "data-gid": "research", text: "📊 概率研究", onClick: () => openResearch() })
    );
}

function emojiof(gid) {
    return { baccarat: "🂡", sicbo: "🎲", blackjack: "🂠", roulette: "🎡", poker: "🃏", slots: "🎰", videopoker: "🎴" }[gid] || "🎮";
}

// ---------- 游戏切换 ----------
function switchGame(gid) {
    currentGid = gid;
    // 高亮菜单
    document.querySelectorAll(".menu-item").forEach((n) => {
        n.classList.toggle("active", n.dataset.gid === gid);
    });
    const game = GAMES.find((g) => g.id === gid);
    document.getElementById("welcome").style.display = "none";
    const container = document.getElementById("game-container");
    container.innerHTML = "";

    if (!game) return;
    const renderer = gameRenderers[gid];
    if (!renderer) {
        container.append(el("div", { class: "game-panel text-danger", text: `缺少前端渲染器：${gid}（请在 static/js/games.js 注册）` }));
        return;
    }

    const ctl = {
        game,
        container,
        Api,
        refreshStats,
        showToast,
        el,
    };
    renderer(ctl);   // 每个游戏的面板构建函数
}

// ---------- 游戏规则弹窗 ----------
function openRules(game) {
    const title = document.getElementById("rules-modal-title");
    const body = document.getElementById("rules-modal-body");
    if (!title || !body) return;
    title.textContent = `📖 ${emojiof(game.id)} ${game.name} · 规则`;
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
        body.append(el("p", { class: "text-secondary small", text: "该游戏暂无详细规则说明。" }));
    }

    // 赔率一览
    const payouts = game.payouts || [];
    if (payouts.length) {
        body.append(el("h6", { class: "fw-bold text-warning mt-2 mb-1", text: "赔率一览" }));
        const tbl = el("table", { class: "table table-sm", style: "max-width:420px;white-space:nowrap;" });
        tbl.append(el("thead", {}, el("tr", {},
            el("th", { text: "下注项" }), el("th", { text: "赔率" }))));
        const tb = el("tbody", {});
        for (const [n, o] of payouts) tb.append(el("tr", {}, el("td", { text: n }), el("td", { text: o })));
        tbl.append(tb);
        body.append(tbl);
    }

    body.append(el("div", { class: "small text-secondary mt-2",
        text: `下注限额：最低 ${game.min_bet ?? "--"} 积分${game.max_bet != null ? "，最高 " + game.max_bet + " 积分" : ""}。虚拟积分，仅学习娱乐。` }));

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
    const p = data.player || {};
    document.getElementById("stat-credits").textContent = Num(p.credits);
    document.getElementById("stat-played").textContent = p.games_played ?? 0;
    document.getElementById("stat-winrate").textContent = p.win_rate != null ? (p.win_rate * 100).toFixed(1) + "%" : "--";
    const net = p.net ?? 0;
    const netNode = document.getElementById("stat-net");
    netNode.textContent = Num(net);
    netNode.className = "stat-value " + (net > 0 ? "text-success" : net < 0 ? "text-danger" : "");
    const badge = document.getElementById("bankrupt-badge");
    if (badge) badge.style.display = p.bankrupt ? "inline-block" : "none";
    return p;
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
    if (!elModal) { showFatal("缺少借贷面板 #loan-modal"); return; }
    refreshLoanStatus();
    if (typeof bootstrap !== "undefined") bootstrap.Modal.getOrCreateInstance(elModal).show();
}

async function refreshLoanStatus() {
    const box = document.getElementById("loan-status");
    if (!box) return;
    box.innerHTML = "";
    try {
        const r = await Api.get("/api/loan/status?player_name=player");
        const loans = r.loans || [];
        const outstanding = Math.round(r.total_outstanding || 0);
        const equity = Math.round(r.equity ?? 0);
        const quota = Math.round(r.quota || 0);
        const avail = Math.max(0, Math.round(r.available_quota || 0));
        // 概要行
        const head = el("div", { class: "d-flex justify-content-between flex-wrap gap-2 mb-2 small" });
        head.append(
            el("div", { text: "积分 " + Num(r.credits ?? 0) }),
            el("div", { text: "欠款 " + outstanding }),
            el("div", { text: "额度50% " + quota }),
            el("div", { text: "可借 " + avail }));
        box.append(head);
        // 破产/净资产提示
        if (r.bankrupt) {
            box.append(el("div", { class: "alert alert-danger py-2 mb-2 small", text: "⚠️ 已破产（资不抵债）：净资产 " + equity + "。请尽快偿还欠款，破产状态下无法下注。" }));
        } else {
            box.append(el("div", { class: "small text-secondary mb-2", text: "净资产（积分−欠款）：" + equity + " 积分" }));
        }
        // 借款列表
        if (loans.length) {
            box.append(el("div", { class: "small fw-semibold mb-1", text: "借款记录（共 " + loans.length + " 笔）：" }));
            for (const l of loans) {
                const st = l.status === "pending" ? "未结清" : l.status === "default" ? "已违约" : "已结清";
                box.append(el("div", { class: "small text-secondary", text: "#" + l.loan_id + "  " + l.amount + " 积分 · " + l.days + " 天 · " + st + " · 应还 " + Math.round(l.owed || 0) }));
            }
        } else {
            box.append(el("div", { class: "text-secondary small", text: "当前无借款记录。" }));
        }
    } catch (e) {
        box.append(el("div", { class: "text-danger small", text: "获取借款状态失败：" + e.message }));
    }
}

async function doLoanApply() {
    const amount = parseInt(document.getElementById("loan-amount").value, 10);
    const days = parseInt(document.getElementById("loan-days").value, 10);
    if (!amount || amount <= 0) return showToast("请输入有效借款金额", "error");
    if (!days || days <= 0) return showToast("请输入有效期限", "error");
    const r = await Api.post("/api/loan/apply", { player_name: "player", amount: amount, days: days });
    if (r.status !== "success") return showToast(r.message || "申请失败", "error");
    showToast(r.message || "借款成功", "success");
    await refreshLoanStatus();
    await refreshStats();
}

async function doLoanRepay() {
    const repayInput = document.getElementById("loan-repay-amount");
    const repayVal = repayInput ? parseInt(repayInput.value, 10) : NaN;
    const body = { player_name: "player" };
    if (Number.isFinite(repayVal) && repayVal > 0) body.amount = repayVal;   // 部分还款
    const r = await Api.post("/api/loan/repay", body);
    if (r.status !== "success") return showToast(r.message || "还款失败", "error");
    showToast(r.message || "还款成功", "success");
    if (repayInput) repayInput.value = "";
    await refreshLoanStatus();
    await refreshStats();
}

async function doLoanDefault() {
    if (!confirm("确定触发违约吗？将计收罚息并影响积分。")) return;
    const r = await Api.post("/api/loan/default", { player_name: "player" });
    if (r.status !== "default") return showToast(r.message || "操作失败", "error");
    showToast(r.message || "已触发违约", "error");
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
    const msg = e.message || "未知错误";
    const file = e.filename ? e.filename.split("/").pop() : "";
    if (msg.includes("404") || msg.includes("Failed to fetch")) {
        showFatal(`⚠️ 资源或接口加载失败（${file || ""}）。后端没启动？检查终端 <code>python app.py</code> 是否在运行。`);
    } else if (globalThis.__doNotShowFatal !== true) {
        showFatal(`⚠️ 页面脚本出错：<code>${encodeHtml(msg)}</code>${file ? ` @ ${file}` : ""}。请 <strong>Ctrl+F5 强制刷新</strong>；若仍有问题请把本提示截图发给开发者。`);
    }
});

function encodeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// 未处理的 Promise 拒绝一并提示（fetch/JSON 异常最常见于此）
window.addEventListener("unhandledrejection", (e) => {
    showFatal(`⚠️ 异步请求失败：${encodeHtml(String(e.reason))}。请确认后端已启动并 F5 刷新。`);
});

window.addEventListener("DOMContentLoaded", init);