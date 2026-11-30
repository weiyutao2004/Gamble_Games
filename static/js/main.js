/* ============================================================
   main.js —— 赌场模拟器前端主控（版本 v3 · 多用户版）
   ------------------------------------------------------------
   职责：
   1. HTTP 封装（Api.get / Api.post；401 自动跳登录页）
   2. 登录态探测（/api/auth/me），未登录跳 /login
   3. 从 /api/games 动态生成侧边菜单（新增游戏自动出现）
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
            document.querySelector('#game-menu [data-gid="research"]')?.remove();
            if (currentGid === "research") {
                currentGid = null;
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
                btnAdmin.style.display = "inline-block";
                btnAdmin.addEventListener("click", () => { location.href = "/admin"; });
            }
            // 自助重置仅对管理员及以上开放：普通玩家不能自行重置（重置会凭空补足积分）
            const btnResetTop = document.getElementById("btn-reset");
            if (btnResetTop) btnResetTop.style.display = "inline-block";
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

        buildMenu(me.research_access);
        const selectedView = new URLSearchParams(location.search).get("view");
        if (selectedView === "research" && !me.research_access) {
            showToast(tr("没有概率研究访问权限"), "error");
        } else if (selectedView) {
            [...document.querySelectorAll("#game-menu [data-gid]")]
                .find((item) => item.dataset.gid === selectedView)?.click();
        }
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
            if (currentGid) switchGame(currentGid);   // 重建面板（含黑杰克待结算态）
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

function buildMenu(researchAccess) {
    const menu = document.getElementById("game-menu");
    const sidebar = document.getElementById("game-sidebar");
    menu.addEventListener("click", (event) => {
        if (event.target.closest("[data-gid]") && sidebar.classList.contains("show")) {
            bootstrap.Collapse.getOrCreateInstance(sidebar, { toggle: false }).hide();
        }
    });
    document.getElementById("language-switch").addEventListener("click", (event) => {
        const active = menu.querySelector(".menu-item.active");
        if (active) {
            const link = new URL(event.currentTarget.href);
            link.searchParams.set("view", active.dataset.gid);
            event.currentTarget.href = link.href;
        }
    });
    for (const g of GAMES) {
        menu.append(
            el("button", { class: "menu-item", type: "button", "data-gid": g.id, text: `${emojiof(g.id)} ${g.name}`, onClick: () => switchGame(g.id) })
        );
    }
    // 多人牌桌入口（只列出后端标记为可同桌的游戏：一局多人共享同一牌面）
    const tableGames = GAMES.filter((g) => g.table_ready);
    if (tableGames.length && typeof switchTable === "function") {
        menu.append(el("p", { class: "text-secondary small mb-1 mt-2 px-2", text: tr("👥 多人牌桌（同桌下注）") }));
        for (const g of tableGames) {
            for (const table of g.variants || [{ table_id: g.id }]) {
                const label = table.name ? `👥 ${g.name} · ${table.name}` : tr`👥 ${g.name} · 公共桌`;
                menu.append(el("button", { class: "menu-item", type: "button",
                    "data-gid": "table:" + table.table_id, text: label,
                    onClick: () => switchTable(table.table_id) }));
            }
        }
    }
    // 德州扑克多人对战房间入口（玩家互相对赌：底池 / 行动顺序 / 边池 / 摊牌）
    if (typeof openPokerRoom === "function") {
        menu.append(el("p", { class: "text-secondary small mb-1 mt-2 px-2", text: tr("♠ 德州扑克牌桌") }));
        menu.append(
            el("button", { class: "menu-item", type: "button", "data-gid": "poker-room", text: tr("♠ 德州扑克 · 多人对战"), onClick: () => openPokerRoom() }),
            el("button", { class: "menu-item", type: "button", "data-gid": "poker-practice",
                text: tr("♠ 德州扑克 · 人机练习桌"), onClick: () => openPokerRoom(true) })
        );
    }
    // 研究入口（非游戏，独立面板）
    if (researchAccess) {
        menu.append(el("button", { class: "menu-item", type: "button", "data-gid": "research",
            text: tr("📊 概率研究"), onClick: () => openResearch() }));
    }
}

function emojiof(gid) {
    return { baccarat: "🂡", sicbo: "🎲", blackjack: "🂠", roulette: "🎡", poker: "🃏", slots: "🎰", videopoker: "🎴", holdem: "♠" }[gid] || "🎮";
}

// ---------- 游戏切换 ----------
function switchGame(gid, variantId) {
    if (typeof stopTablePolling === "function") stopTablePolling();   // 离开牌桌时停止轮询
    if (typeof stopRoomPolling === "function") stopRoomPolling();     // 离开德州房间时停止轮询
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
        container.append(el("div", { class: "game-panel text-danger", text: tr`缺少前端渲染器：${gid}（请在 static/js/games.js 注册）` }));
        return;
    }

    const ctl = {
        game,
        variantId,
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
    title.textContent = tr`📖 ${emojiof(game.id)} ${game.name} · 规则`;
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

    body.append(el("div", { class: "small text-secondary mt-2",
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
        const medal = { 1: "🥇", 2: "🥈", 3: "🥉" };
        for (const row of rows) {
            const injection = row.injection_outstanding || 0;
            tb.append(el("tr", {},
                el("td", { text: medal[row.rank] || row.rank }),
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
