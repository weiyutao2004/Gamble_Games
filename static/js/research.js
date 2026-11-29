/* ============================================================
   research.js —— 概率论与胜率研究面板
   ------------------------------------------------------------
   七个标签页：
   1) 庄家优势表：轮盘/骰宝/百家乐各下注项的解析胜率、期望(EV)、庄家优势
   2) 蒙特卡洛模拟：对某游戏某下注项跑 n 局，展示收敛 + 方差/95%CI/最大回撤
   3) 赌徒破产：给定本金/目标/胜率，计算破产概率与期望对局数
   4) 21点策略对比：四种玩家策略（含完整基本策略+Double）的庄家优势对比
   5) 连败分布：连败长度直方图 + 理论频次与 ≥k 连败概率对照
   6) 凯利公式：正期望下的最优下注比例（full/half Kelly）
   7) 电子梭哈分析：五张牌组合概率表 + 策略蒙特卡洛 RTP 对比
   数据来自 GET /api/research/<topic>；本模块只读不改玩家状态。
   ============================================================ */
console.log("[casino] research.js loaded");

function openResearch() {
    if (typeof stopTablePolling === "function") stopTablePolling();
    if (typeof stopRoomPolling === "function") stopRoomPolling();
    currentGid = "research";
    // 高亮菜单项、隐藏欢迎页、渲染研究面板
    document.querySelectorAll(".menu-item").forEach((n) => {
        n.classList.toggle("active", n.dataset.gid === "research");
    });
    const welcome = document.getElementById("welcome");
    if (welcome) welcome.style.display = "none";
    const container = document.getElementById("game-container");
    container.innerHTML = "";
    container.append(buildResearchPanel());
}

/* ---------------- 面板骨架 ---------------- */
function buildResearchPanel() {
    const panel = el("div", { class: "game-panel" },
        el("h3", { class: "game-title", text: tr("📊 概率与胜率研究") }),
        el("p", { class: "game-desc text-secondary", text: tr("期望值(EV)、庄家优势(House Edge)、蒙特卡洛模拟与赌徒破产 —— 纯研究模块，不影响你的积分。") }));

    const tabs = el("ul", { class: "nav nav-tabs research-tabs mt-3" },
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link active", "data-bs-toggle": "tab", "data-bs-target": "#res-edge", type: "button", text: tr("① 庄家优势表") })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-mc", type: "button", text: tr("② 蒙特卡洛模拟") })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-ruin", type: "button", text: tr("③ 赌徒破产") })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-bj", type: "button", text: tr("④ 21点策略对比") })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-streak", type: "button", text: tr("⑤ 连败分布") })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-kelly", type: "button", text: tr("⑥ 凯利公式") })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-vp", type: "button", text: tr("⑦ 电子梭哈分析") })));

    const edgePane = el("div", { class: "tab-pane fade show active mt-3", id: "res-edge" });
    const mcPane = el("div", { class: "tab-pane fade mt-3", id: "res-mc" });
    const ruinPane = el("div", { class: "tab-pane fade mt-3", id: "res-ruin" });
    const bjPane = el("div", { class: "tab-pane fade mt-3", id: "res-bj" });
    const streakPane = el("div", { class: "tab-pane fade mt-3", id: "res-streak" });
    const kellyPane = el("div", { class: "tab-pane fade mt-3", id: "res-kelly" });
    const vpPane = el("div", { class: "tab-pane fade mt-3", id: "res-vp" });

    panel.append(tabs,
        el("div", { class: "tab-content" }, edgePane, mcPane, ruinPane, bjPane, streakPane, kellyPane, vpPane));

    buildEdgeTable(edgePane);
    buildMcForm(mcPane);
    buildRuinForm(ruinPane);
    buildBjStrategyForm(bjPane);
    buildStreaksForm(streakPane);
    buildKellyForm(kellyPane);
    buildVideopokerForm(vpPane);
    return panel;
}

/* ---------------- Tab1：庄家优势表 ---------------- */
async function buildEdgeTable(pane) {
    pane.innerHTML = "";
    try {
        const r = await Api.get("/api/research/house_edge");
        if (!r.ok) throw new Error(tr("接口异常"));
        const data = r.data;

        const EDGE_NOTES = {
            roulette: tr("欧式单0轮盘：任意下注项的庄家优势恒为 ")
                + ((data.roulette && data.roulette.house_edge && data.roulette.house_edge.house_edge_pct) || "2.70%")
                + tr("（37 格中 0 让庄通吃）"),
            sicbo: tr("穷举 216 种骰面组合；大/小/单/双遇全围判负"),
            baccarat: tr("押庄/闲遇和局退本，EV = P(胜)×赔率 − P(负)"),
        };

        for (const gid of ["roulette", "sicbo", "baccarat"]) {
            const g = data[gid];
            if (!g) continue;
            const pushCol = gid === "baccarat";    // 只有百家乐存在平局（退本）结果

            // 表头
            const headRow = el("tr", {},
                el("th", { scope: "col", text: tr("下注项") }),
                el("th", { scope: "col", class: "text-end", text: tr("胜率 P(win)") }));
            if (pushCol) headRow.append(el("th", { scope: "col", class: "text-end", text: tr("平局率") }));
            headRow.append(
                el("th", { scope: "col", class: "text-end", text: tr("赔率") }),
                el("th", { scope: "col", class: "text-end", text: tr("期望 EV") }),
                el("th", { scope: "col", class: "text-end", text: tr("庄家优势") }));

            // 数据行
            const tb = el("tbody", {});
            for (const it of g.items) {
                let label, p, mult, ev, push = 0;
                if (Array.isArray(it)) { label = it[0]; p = it[1]; mult = it[2]; ev = it[3]; }
                else { label = it.label; p = it.p_win; mult = it.payout; ev = it.ev; if (it.push_rate != null) push = it.push_rate; }
                const row = el("tr", {},
                    el("td", { text: String(label) }),
                    el("td", { class: "text-end", text: (p * 100).toFixed(2) + "%" }));
                if (pushCol) row.append(el("td", { class: "text-end text-secondary", text: (push * 100).toFixed(2) + "%" }));
                row.append(
                    el("td", { class: "text-end", text: mult + ":1" }),
                    el("td", { class: "text-end " + (ev < 0 ? "text-danger" : "text-success"), text: Number(ev).toFixed(4) }),
                    el("td", { class: "text-end text-danger fw-bold", text: (ev * -100).toFixed(2) + "%" }));
                tb.append(row);
            }

            const tbl = el("table", { class: "table table-sm table-striped table-hover align-middle mb-0", style: "white-space:nowrap;" });
            tbl.append(el("thead", {}, headRow), tb);

            // 卡片包裹（骰宝行数多，限高纵向滚动）
            const header = el("div", { class: "card-header d-flex align-items-center justify-content-between gap-2 flex-wrap" },
                el("span", { class: "fw-bold", text: `${emojiof(gid)} ${g.name}` }),
                EDGE_NOTES[gid] ? el("span", { class: "small text-warning", text: EDGE_NOTES[gid] }) : null);
            const bodyWrap = el("div", { class: "card-body py-2" });
            const resp = el("div", { class: "table-responsive" }, tbl);
            if (gid === "sicbo") resp.style.maxHeight = "320px";   // 26 行太长，限高滚动
            bodyWrap.append(resp);
            const card = el("div", { class: "card edge-card mb-3" });
            card.append(header, bodyWrap);
            pane.append(card);
        }
        pane.append(el("div", { class: "small text-secondary mt-1",
            text: tr("口径：EV = Σ P(命中)×赔率 − P(未中)×1（净收益）；庄家优势 = −EV。EV<0 即长期必输，负值越大输得越快。") }));
    } catch (e) {
        pane.innerHTML = "";
        pane.append(el("div", { class: "alert alert-danger small", text: tr("加载失败：") + e.message }));
    }
}
/* ---------------- Tab2：蒙特卡洛模拟 ---------------- */
const MC_GAMES = [
    { id: "roulette", name: tr("轮盘 · 红/黑"), options: { kind: "color", value: "red" }, theory: "2.70%", theoryVal: 2.7 },
    { id: "sicbo", name: tr("骰宝 · 大"), options: { kind: "big" }, theory: "2.78%", theoryVal: 2.78 },
    { id: "poker", name: tr("扑克 · 梭哈"), options: {}, theory: tr("≈0%（公平对赌）"), theoryVal: 0 },
    { id: "slots", name: tr("老虎机 · 全线"), options: {}, theory: tr("由符号权重决定"), theoryVal: null },
];

function buildMcForm(pane) {
    const sel = el("select", { class: "form-select form-select-sm", style: "max-width:240px;display:inline-block;width:auto;" },
        ...MC_GAMES.map((g) => el("option", { value: g.id, text: g.name })));
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "10000", min: "100", step: "100" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const gid = sel.value;
        const cfg = MC_GAMES.find((x) => x.id === gid);
        const n = parseInt(nIn.value, 10);
        if (!n || n < 100) { showToast(tr("局数至少 100"), "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: tr("模拟中……") }));
        // 收敛阶梯：从小到大逐级模拟，观察频率趋近理论值（大数定律）
        const ladder = [100, 1000, 5000].filter((v) => v <= n).concat(n > 5000 ? [n] : []);
        try {
            const rows = [];
            for (const nn of ladder) {
                const q = `/api/research/simulate?game=${gid}&n=${nn}&bet=10`
                    + Object.entries(cfg.options).map(([k, v]) => `&${k}=${encodeURIComponent(v)}`).join("");
                const r = await Api.get(q);
                if (!r.ok) throw new Error(r.error || tr("模拟失败"));
                rows.push({ n: nn, d: r.data });
            }
            out.innerHTML = "";
            const tbl = el("table", { class: "table table-sm table-striped", style: "white-space:nowrap;" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: tr("局数 N") }),
                el("th", { text: tr("胜率") }),
                el("th", { text: tr("平均返还(含本金)") }),
                el("th", { text: tr("平均 EV") }),
                el("th", { text: tr("EV 的 95%CI") }),
                el("th", { text: tr("最大回撤") }),
                el("th", { text: tr("模拟庄家优势") }))));
            const tb = el("tbody", {});
            for (const row of rows) {
                tb.append(el("tr", {},
                    el("td", { text: String(row.n) }),
                    el("td", { text: (row.d.win_rate * 100).toFixed(2) + "%" }),
                    el("td", { text: String(row.d.avg_return) }),
                    el("td", { class: row.d.avg_ev < 0 ? "text-danger" : "text-success", text: String(row.d.avg_ev) }),
                    el("td", { class: "text-secondary", text: `±${row.d.ev_ci95}` }),
                    el("td", { text: String(row.d.max_drawdown ?? "--") }),
                    el("td", { class: "text-danger", text: row.d.sim_house_edge_pct })));
            }
            tbl.append(tb);
            out.append(el("div", { class: "table-responsive" }, tbl));
            // 收敛折线图：模拟庄家优势% 随 N 变化（虚线为理论值）
            const cv = document.createElement("canvas");
            out.append(cv);
            drawLineChart(cv,
                rows.map((x) => String(x.n)),
                [{ name: tr("模拟庄家优势 %"), values: rows.map((x) => parseFloat(x.d.sim_house_edge_pct)) }],
                {
                    yLabel: "%",
                    hline: cfg.theoryVal != null
                        ? { value: cfg.theoryVal, label: `${cfg.theoryVal}%` }
                        : null,
                });
            out.append(el("div", { class: "small text-secondary",
                text: tr`理论参考庄家优势：${cfg.theory}。随着 N 增大，模拟值逐渐逼近理论值——这就是大数定律。` }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("模拟失败：") + e.message }));
        }
    }

    pane.append(
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: tr("选择下注项：") }), sel),
        el("div", { class: "bet-row mt-2 align-items-center" }, el("span", { class: "small me-2", text: tr("模拟局数 N：") }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("▶ 开始模拟"), onClick: run }),
        out);
}

/* ---------------- Tab3：赌徒破产 ---------------- */
function buildRuinForm(pane) {
    const wIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "100", min: "1" });
    const gIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "200", min: "2" });
    const pIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "0.5", min: "0.01", max: "0.99", step: "0.01" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const w = parseInt(wIn.value, 10), goal = parseInt(gIn.value, 10), p = parseFloat(pIn.value);
        if (!(w > 0) || !(goal > w)) { showToast(tr("需满足 0 < 本金 < 目标"), "error"); return; }
        if (!(p > 0 && p < 1)) { showToast(tr("胜率需在 0~1 之间"), "error"); return; }
        const r = await Api.get(`/api/research/gamblers_ruin?wealth=${w}&goal=${goal}&p=${p}`);
        out.innerHTML = "";
        const d = (r && r.data) || {};
        if (!r.ok || d.error) { out.append(el("div", { class: "alert alert-danger small", text: d.error || tr("计算失败") })); return; }
        const card = (label, val, cls) => el("div", { class: "col-md-4" },
            el("div", { class: `card text-center border-${cls}` },
                el("div", { class: "card-body py-2" },
                    el("div", { class: "small text-secondary", text: label }),
                    el("div", { class: `fs-4 fw-bold text-${cls}`, text: val }))));
        out.append(el("div", { class: "row g-2" },
            card(tr("最终破产概率"), (d.p_ruin * 100).toFixed(2) + "%", d.p_ruin > 0.5 ? "danger" : "warning"),
            card(tr("达成目标概率"), (d.p_reach * 100).toFixed(2) + "%", d.p_reach >= 0.5 ? "success" : "secondary"),
            card(tr("期望对局数 E[T]"), String(d.exp_rounds ?? "--"), "primary")));
        // 破产概率随胜率 p 变化的扫描曲线（0.40 ~ 0.60）
        try {
            const scan = [];
            for (let pp = 0.40; pp <= 0.6001; pp += 0.02) {
                const rr = await Api.get(`/api/research/gamblers_ruin?wealth=${w}&goal=${goal}&p=${pp.toFixed(2)}`);
                if (rr.ok && rr.data && !rr.data.error) {
                    scan.push({ p: pp, v: rr.data.p_ruin * 100 });
                }
            }
            if (scan.length >= 3) {
                const cv = document.createElement("canvas");
                out.append(cv);
                drawLineChart(cv,
                    scan.map((s) => s.p.toFixed(2)),
                    [{ name: tr("破产概率 %"), values: scan.map((s) => s.v) }],
                    { yLabel: "%", xLabel: tr("每局胜率 p") });
            }
        } catch (e) { /* 曲线失败不影响主结果 */ }

        out.append(el("div", { class: "small text-secondary mt-2",
            text: tr`模型：本金 ${d.wealth} 单位，每局以 p=${d.p} 概率 +1、否则 −1；到 0 破产 / 到 ${d.goal} 停止。闭式解 P_ruin=(r^i−r^N)/(1−r^N)，r=q/p。` }));
        out.append(el("div", { class: "small mt-1",
            text: d.p_ruin > 0.9
                ? tr("💡 即使胜率接近一半，长期玩下去几乎必然破产——这就是为什么赌场永远赢。")
                : tr("💡 试试把胜率降到 0.48（真实赌局的劣势方），看破产概率如何飙升！") }));
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: tr("赌徒破产问题(Gambler's Ruin)：本金有限的玩家不断下注，最终破产的概率有多大？") }),
        el("div", { class: "bet-row align-items-center" },
            el("span", { class: "small me-1", text: tr("本金") }), wIn,
            el("span", { class: "small mx-1", text: tr("目标") }), gIn,
            el("span", { class: "small mx-1", text: tr("每局胜率 p") }), pIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("🧮 计算"), onClick: run }),
        out);
}


/* ---------------- Tab4：21点策略对比 ---------------- */
function buildBjStrategyForm(pane) {
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "20000", min: "1000", step: "1000" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const n = parseInt(nIn.value, 10);
        if (!n || n < 1000) { showToast(tr("局数至少 1000（样本太小无意义）"), "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: tr("模拟中（每策略各跑 ") + n + tr(" 局，同一随机流公平对比）……") }));
        try {
            const r = await Api.get(`/api/research/bj_strategy?n=${n}`);
            if (!r.ok) throw new Error(r.error || tr("模拟失败"));
            const d = r.data;
            out.innerHTML = "";

            const tbl = el("table", { class: "table table-sm table-striped", style: "white-space:nowrap;" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: tr("策略") }),
                el("th", { text: tr("胜率") }),
                el("th", { text: tr("平局率") }),
                el("th", { text: tr("爆牌率") }),
                el("th", { text: tr("平均下注") }),
                el("th", { text: tr("平均 EV(每10注)") }),
                el("th", { text: "EV±95%CI" }),
                el("th", { text: tr("EV 标准差") }),
                el("th", { text: tr("庄家优势") }))));
            const tb = el("tbody", {});
            for (const row of d.results) {
                tb.append(el("tr", {},
                    el("td", { text: row.name }),
                    el("td", { text: (row.win_rate * 100).toFixed(2) + "%" }),
                    el("td", { text: (row.push_rate * 100).toFixed(2) + "%" }),
                    el("td", { class: "text-warning", text: (row.bust_rate * 100).toFixed(2) + "%" }),
                    el("td", { text: String(row.avg_wagered ?? "--") }),
                    el("td", { class: "text-danger", text: row.avg_ev.toFixed(2) }),
                    el("td", { class: "text-secondary", text: `±${row.ev_ci95 ?? "--"}` }),
                    el("td", { text: String(row.ev_std ?? "--") }),
                    el("td", { class: "text-danger fw-bold", text: row.house_edge_pct })));
            }
            tbl.append(tb);
            out.append(el("div", { class: "table-responsive" }, tbl));

            // 庄家优势对比柱状图（越高对玩家越不利）
            const cv = document.createElement("canvas");
            out.append(cv);
            drawBarChart(cv,
                d.results.map((x) => x.name),
                d.results.map((x) => Math.abs(parseFloat(x.house_edge_pct))),
                { color: "#ff8787", yLabel: tr("庄家优势 %") });

            out.append(el("div", { class: "small text-secondary mt-2",
                text: "📌 " + d.note + tr(" 柱高=庄家优势，越矮对玩家越有利。基本策略能把劣势压到最低——会玩和瞎玩差距巨大。") }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("模拟失败：") + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: tr("同一副牌随机流下对比四种玩家策略（每策略各 n 局），看“怎么打”对胜率的影响。") }),
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: tr("每策略局数 N：") }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("▶ 开始对比"), onClick: run }),
        out);
}

/* ---------------- Tab5：连败分布 ---------------- */
const STREAK_GAMES = [
    { id: "roulette", name: tr("轮盘 · 红/黑"), options: { kind: "color", value: "red" } },
    { id: "sicbo", name: tr("骰宝 · 大"), options: { kind: "big" } },
    { id: "slots", name: tr("老虎机 · 全线"), options: {} },
];

function buildStreaksForm(pane) {
    const sel = el("select", { class: "form-select form-select-sm", style: "max-width:240px;display:inline-block;width:auto;" },
        ...STREAK_GAMES.map((g) => el("option", { value: g.id, text: g.name })));
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "20000", min: "100", step: "1000" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const gid = sel.value;
        const cfg = STREAK_GAMES.find((x) => x.id === gid);
        const n = parseInt(nIn.value, 10);
        if (!n || n < 100) { showToast(tr("局数至少 100"), "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: tr("模拟中……") }));
        try {
            const q = `/api/research/streaks?game=${gid}&n=${n}&bet=10`
                + Object.entries(cfg.options).map(([k, v]) => `&${k}=${encodeURIComponent(v)}`).join("");
            const r = await Api.get(q);
            if (!r.ok || r.data.error) throw new Error(r.data?.error || r.error || tr("失败"));
            const d = r.data;
            out.innerHTML = "";

            // 统计卡片
            out.append(el("div", { class: "row g-2 mb-2" },
                el("div", { class: "col-md-4" },
                    el("div", { class: "card text-center border-danger" },
                        el("div", { class: "card-body py-2" },
                            el("div", { class: "small text-secondary", text: tr`${d.n} 局中最长连败` }),
                            el("div", { class: "fs-3 fw-bold text-danger", text: String(d.max_streak) })))),
                el("div", { class: "col-md-4" },
                    el("div", { class: "card text-center border-secondary" },
                        el("div", { class: "card-body py-2" },
                            el("div", { class: "small text-secondary", text: tr("连败段平均长度") }),
                            el("div", { class: "fs-4 fw-bold", text: String(d.avg_streak) })))),
                el("div", { class: "col-md-4" },
                    el("div", { class: "card text-center border-secondary" },
                        el("div", { class: "card-body py-2" },
                            el("div", { class: "small text-secondary", text: tr("单局失败率 q") }),
                            el("div", { class: "fs-4 fw-bold", text: (d.q * 100).toFixed(2) + "%" }))))));

            // 连败长度直方图
            const keys = Object.keys(d.histogram).map(Number).sort((a, b) => a - b);
            const cv = document.createElement("canvas");
            out.append(cv);
            drawBarChart(cv,
                keys.map(String),
                keys.map((k) => d.histogram[String(k)]),
                { color: "#ff8787", yLabel: tr("出现次数") });

            // 理论对照表
            const tbl = el("table", { class: "table table-sm table-striped mt-2", style: "white-space:nowrap;" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: tr("连败长度 k") }),
                el("th", { text: tr("实测次数") }),
                el("th", { text: tr("理论期望 ≈ N·qᵏ·(1−q)") }),
                el("th", { text: tr("≥k 连败概率 ≈ qᵏ") }))));
            const tb = el("tbody", {});
            for (const k of keys.slice(0, 12)) {
                const actual = d.histogram[String(k)];
                const theory = d.n * Math.pow(d.q, k) * (1 - d.q);
                tb.append(el("tr", {},
                    el("td", { text: String(k) }),
                    el("td", { text: String(actual) }),
                    el("td", { class: "text-secondary", text: theory.toFixed(1) }),
                    el("td", { class: "text-secondary", text: (Math.pow(d.q, k) * 100).toFixed(3) + "%" })));
            }
            tbl.append(tb);
            out.append(el("div", { class: "table-responsive" }, tbl));

            out.append(el("div", { class: "small text-secondary mt-2",
                text: tr`💡 即使单局失败率只有 ${(d.q * 100).toFixed(1)}%，${d.n} 局里也出现了 ${d.max_streak} 连败——连输十几把不是“手气差”，是数学必然。` }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("模拟失败：") + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: tr("连续多少把不中是常态？直方图展示连败长度的分布，并与理论频次对照。") }),
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: tr("选择游戏：") }), sel),
        el("div", { class: "bet-row mt-2 align-items-center" }, el("span", { class: "small me-2", text: tr("模拟局数 N：") }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("▶ 开始统计"), onClick: run }),
        out);
}

/* ---------------- Tab6：凯利公式 ---------------- */
function buildKellyForm(pane) {
    const pIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:120px;display:inline-block;width:auto;", value: "0.52", min: "0.01", max: "0.99", step: "0.01" });
    const bIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:120px;display:inline-block;width:auto;", value: "1", min: "0.1", step: "0.1" });
    const bankIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "1000", min: "1" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const p = parseFloat(pIn.value), b = parseFloat(bIn.value), bank = parseFloat(bankIn.value) || 0;
        if (!(p > 0 && p < 1)) { showToast(tr("胜率需在 0~1 之间"), "error"); return; }
        if (!(b > 0)) { showToast(tr("净赔率需大于 0"), "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: tr("计算中……") }));
        try {
            const r = await Api.get(`/api/research/kelly?p=${p}&payout=${b}`);
            if (!r.ok) throw new Error(r.error || tr("计算失败"));
            const d = r.data;
            out.innerHTML = "";
            const card = (label, val, cls) => el("div", { class: "col-md-4" },
                el("div", { class: `card text-center border-${cls}` },
                    el("div", { class: "card-body py-2" },
                        el("div", { class: "small text-secondary", text: label }),
                        el("div", { class: "fs-4 fw-bold text-" + cls, text: val }))));
            const fullPct = (d.kelly_full * 100).toFixed(2) + "%";
            const halfPct = (d.kelly_half * 100).toFixed(2) + "%";
            out.append(el("div", { class: "row g-2" },
                card(tr("满凯利下注比例 f*（占资金）"), fullPct, d.has_edge ? "success" : "secondary"),
                card(tr("半凯利（波动更稳）"), halfPct, d.has_edge ? "warning" : "secondary"),
                card(tr("建议单笔下注额"), bank > 0 && d.has_edge ? "≈ " + (bank * d.kelly_half).toFixed(0) + tr(" 单位") : "--", bank > 0 && d.has_edge ? "primary" : "secondary")));
            out.append(el("div", { class: "small mt-2 alert " + (d.has_edge ? "alert-success" : "alert-warning") + " py-2", text: d.note }));
            out.append(el("div", { class: "small text-secondary mt-1",
                text: tr("公式 f* = p − q/b（b=净赔率）。注意：凯利建立在“单轮独立、赔率恒定”的理想模型上，")
                    + (d.has_edge
                        ? tr("这里用半凯利作为更稳健的注码参考；超过满凯利下注，长期资金增长率转负、必然趋于破产。")
                        : tr("本例 f*≤0 说明该下注项根本没有优势——正确做法就是不下注。")) }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("计算失败：") + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: tr("凯利公式(Kelly Criterion)：在你有正期望优势时，算出最优下注金额占资金的比例，让长期资金增长最快。无优势时答案是 0——别下注。") }),
        el("div", { class: "bet-row align-items-center" },
            el("span", { class: "small me-1", text: tr("每局胜率 p") }), pIn,
            el("span", { class: "small mx-1", text: tr("净赔率 b") }), bIn,
            el("span", { class: "small mx-1", text: tr("可用资金") }), bankIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("🧮 计算凯利"), onClick: run }),
        out);
}

/* ---------------- Tab7：电子梭哈分析 ---------------- */
function buildVideopokerForm(pane) {
    pane.innerHTML = "";

    // Section A：解析概率表（自动加载）
    const probSection = el("div", { class: "edge-card mb-3" });
    probSection.append(el("div", { class: "card-header fw-bold", text: tr("📐 初始发牌概率与解析 EV") }));
    const probBody = el("div", { class: "card-body py-2" });
    probBody.append(el("div", { class: "small text-secondary", text: tr("加载中……") }));
    probSection.append(probBody);
    pane.append(probSection);

    Api.get("/api/research/videopoker_prob").then((r) => {
        if (!r.ok) { probBody.innerHTML = ""; probBody.append(el("div", { class: "text-danger small", text: tr("加载失败") })); return; }
        const d = r.data;
        probBody.innerHTML = "";
        const tbl = el("table", { class: "table table-sm table-striped mb-2", style: "white-space:nowrap;" });
        tbl.append(el("thead", {}, el("tr", {},
            el("th", { scope: "col", text: tr("牌型") }),
            el("th", { scope: "col", class: "text-end", text: tr("组合数") }),
            el("th", { scope: "col", class: "text-end", text: tr("概率") }),
            el("th", { scope: "col", class: "text-end", text: tr("赔率") }),
            el("th", { scope: "col", class: "text-end", text: tr("EV 贡献") }))));
        const tb = el("tbody", {});
        for (const h of d.hands) {
            tb.append(el("tr", {},
                el("td", { text: h.name }),
                el("td", { class: "text-end", text: h.count.toLocaleString() }),
                el("td", { class: "text-end", text: h.probability_pct }),
                el("td", { class: "text-end", text: h.payout ? `×${h.payout}` : "--" }),
                el("td", { class: "text-end " + (h.ev_contribution > 0 ? "text-success" : "text-secondary"), text: h.ev_contribution > 0 ? `${(h.ev_contribution * 100).toFixed(2)}%` : "--" })));
        }
        tbl.append(tb);
        probBody.append(el("div", { class: "table-responsive" }, tbl));
        probBody.append(el("div", { class: "small mt-2" },
            el("span", { class: "fw-bold", text: tr`全换策略理论 RTP：${d.all_discard_rtp_pct}` }),
            el("span", { class: "text-secondary ms-2", text: tr`庄家优势 ${d.all_discard_house_edge_pct}（不用策略的基线）` })));
    }).catch(() => { probBody.innerHTML = ""; probBody.append(el("div", { class: "text-danger small", text: tr("网络错误") })); });

    // Section B 占位（下半部分在 buildVideopokerSim 中）
    const simSection = el("div", { class: "edge-card mb-3" });
    simSection.append(el("div", { class: "card-header fw-bold", text: tr("🎲 策略蒙特卡洛对比") }));
    const simBody = el("div", { class: "card-body py-2" });
    const stratSel = el("select", { class: "form-select form-select-sm", style: "max-width:200px;display:inline-block;width:auto;" },
        el("option", { value: "all_discard", text: tr("全部重发（不用策略）") }),
        el("option", { value: "basic", text: tr("基础持牌（保留对子）") }));
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:120px;display:inline-block;width:auto;", value: "50000", min: "100", step: "1000" });
    const simOut = el("div", { class: "mt-2" });

    function runSim() {
        const n = parseInt(nIn.value, 10);
        if (!n || n < 100) { showToast(tr("局数至少 100"), "error"); return; }
        simOut.innerHTML = "";
        simOut.append(el("div", { class: "text-secondary small", text: tr("模拟中……") }));
        Api.get(`/api/research/videopoker_sim?strategy=${stratSel.value}&n=${n}`).then((r) => {
            if (!r.ok) { simOut.innerHTML = ""; simOut.append(el("div", { class: "alert alert-danger small", text: r.error || tr("失败") })); return; }
            const d = r.data;
            simOut.innerHTML = "";
            const card = (label, val, cls) => el("div", { class: "col-md-4" },
                el("div", { class: `card text-center border-${cls}` },
                    el("div", { class: "card-body py-2" },
                        el("div", { class: "small text-secondary", text: label }),
                        el("div", { class: "fs-4 fw-bold text-" + cls, text: val }))));
            simOut.append(el("div", { class: "row g-2 mb-2" },
                card(tr("模拟 RTP"), d.rtp_pct, parseFloat(d.rtp_pct) >= 100 ? "success" : "danger"),
                card(tr("庄家优势"), d.house_edge_pct, parseFloat(d.house_edge_pct) <= 0 ? "warning" : "danger"),
                card(tr("命中率"), d.hit_rate_pct, "primary")));
            const tbl = el("table", { class: "table table-sm table-striped", style: "white-space:nowrap;" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: tr("牌型") }),
                el("th", { class: "text-end", text: tr("出现次数") }),
                el("th", { class: "text-end", text: tr("频率") }))));
            const tb = el("tbody", {});
            for (const f of d.hand_freq) {
                tb.append(el("tr", {}, el("td", { text: f.name }),
                    el("td", { class: "text-end", text: f.count.toLocaleString() }),
                    el("td", { class: "text-end", text: f.freq_pct })));
            }
            tbl.append(tb);
            simOut.append(el("div", { class: "table-responsive" }, tbl));
            simOut.append(el("div", { class: "small text-secondary mt-2",
                text: tr`策略「${d.strategy_name}」模拟 ${d.n.toLocaleString()} 局：RTP ${d.rtp_pct}。策略越好，RTP 越高。` }));
        }).catch(() => { simOut.innerHTML = ""; simOut.append(el("div", { class: "alert alert-danger small", text: tr("网络错误") })); });
    }

    simBody.append(
        el("div", { class: "bet-row" },
            el("span", { class: "small me-1", text: tr("策略：") }), stratSel,
            el("span", { class: "small mx-2", text: tr("模拟局数：") }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("▶ 开始模拟"), onClick: runSim }),
        simOut);
    simSection.append(simBody);
    pane.append(simSection);
    pane.append(el("div", { class: "small text-secondary mt-2",
        text: tr("💡 电子梭哈的庄家优势完全取决于策略。全换策略 RTP 仅 ~54%，用好持牌策略可大幅提升。") }));
}
