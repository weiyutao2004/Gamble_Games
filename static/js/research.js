/* ============================================================
   research.js —— 概率论与胜率研究面板
   ------------------------------------------------------------
   三个标签页：
   1) 庄家优势表：轮盘/骰宝/百家乐各下注项的解析胜率、期望(EV)、庄家优势
   2) 蒙特卡洛模拟：对某游戏某下注项跑 n 局，展示收敛到理论值的过程
   3) 赌徒破产：给定本金/目标/胜率，计算破产概率与期望对局数
   数据来自 GET /api/research/<topic>；本模块只读不改玩家状态。
   ============================================================ */
console.log("[casino] research.js loaded");

function openResearch() {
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
        el("h3", { class: "game-title", text: "📊 概率与胜率研究" }),
        el("p", { class: "game-desc text-secondary", text: "期望值(EV)、庄家优势(House Edge)、蒙特卡洛模拟与赌徒破产 —— 纯研究模块，不影响你的积分。" }));

    const tabs = el("ul", { class: "nav nav-tabs mt-3" },
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link active", "data-bs-toggle": "tab", "data-bs-target": "#res-edge", type: "button", text: "① 庄家优势表" })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-mc", type: "button", text: "② 蒙特卡洛模拟" })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-ruin", type: "button", text: "③ 赌徒破产" })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-bj", type: "button", text: "④ 21点策略对比" })),
        el("li", { class: "nav-item" },
            el("button", { class: "nav-link", "data-bs-toggle": "tab", "data-bs-target": "#res-streak", type: "button", text: "⑤ 连败分布" })));

    const edgePane = el("div", { class: "tab-pane fade show active mt-3", id: "res-edge" });
    const mcPane = el("div", { class: "tab-pane fade mt-3", id: "res-mc" });
    const ruinPane = el("div", { class: "tab-pane fade mt-3", id: "res-ruin" });
    const bjPane = el("div", { class: "tab-pane fade mt-3", id: "res-bj" });
    const streakPane = el("div", { class: "tab-pane fade mt-3", id: "res-streak" });

    panel.append(tabs,
        el("div", { class: "tab-content" }, edgePane, mcPane, ruinPane, bjPane, streakPane));

    buildEdgeTable(edgePane);
    buildMcForm(mcPane);
    buildRuinForm(ruinPane);
    buildBjStrategyForm(bjPane);
    buildStreaksForm(streakPane);
    return panel;
}

/* ---------------- Tab1：庄家优势表 ---------------- */
async function buildEdgeTable(pane) {
    pane.innerHTML = "";
    try {
        const r = await Api.get("/api/research/house_edge");
        if (!r.ok) throw new Error("接口异常");
        const data = r.data;

        for (const gid of ["roulette", "sicbo", "baccarat"]) {
            const g = data[gid];
            if (!g) continue;
            pane.append(el("h5", { class: "game-title mt-3 mb-2", text: g.name }));
            const tbl = el("table", { class: "table table-sm table-striped" });
            tbl.append(el("thead", {},
                el("tr", {},
                    el("th", { text: "下注项" }),
                    el("th", { text: "胜率 P(win)" }),
                    el("th", { text: "赔率(不含本金)" }),
                    el("th", { text: "期望 EV" }),
                    el("th", { text: "庄家优势" }))));
            const tb = el("tbody", {});
            for (const it of g.items) {
                let label, p, mult, ev;
                if (Array.isArray(it)) { label = it[0]; p = it[1]; mult = it[2]; ev = it[3]; }
                else { label = it.label; p = it.p_win; mult = it.payout; ev = it.ev; }
                tb.append(el("tr", {},
                    el("td", { text: String(label) }),
                    el("td", { text: (p * 100).toFixed(2) + "%" }),
                    el("td", { text: mult + ":1" }),
                    el("td", { text: Number(ev).toFixed(4), class: ev < 0 ? "text-danger" : "text-success" }),
                    el("td", { class: "text-danger", text: (ev * -100).toFixed(2) + "%" })));
            }
            tbl.append(tb);
            pane.append(tbl);

            if (gid === "roulette" && g.house_edge && g.house_edge.house_edge_pct) {
                pane.append(el("div", { class: "small text-secondary",
                    text: `→ 欧式单0轮盘：任意下注项目的庄家优势恒为 ${g.house_edge.house_edge_pct}（37 格中 0 让庄通吃）。` }));
            }
        }
        pane.append(el("div", { class: "small text-secondary mt-3",
            text: "EV = Σ P(命中)×赔率 − P(未中)×1（净收益口径）。EV<0 即长期必输，负值越大输得越快——这就是“庄家优势”。" }));
    } catch (e) {
        pane.innerHTML = "";
        pane.append(el("div", { class: "alert alert-danger small", text: "加载失败：" + e.message }));
    }
}
/* ---------------- Tab2：蒙特卡洛模拟 ---------------- */
const MC_GAMES = [
    { id: "roulette", name: "轮盘 · 红/黑", options: { kind: "color", value: "red" }, theory: "2.70%", theoryVal: 2.7 },
    { id: "sicbo", name: "骰宝 · 大", options: { kind: "big" }, theory: "2.78%", theoryVal: 2.78 },
    { id: "poker", name: "扑克 · 梭哈", options: {}, theory: "≈0%（公平对赌）", theoryVal: 0 },
    { id: "slots", name: "老虎机 · 全线", options: {}, theory: "由符号权重决定", theoryVal: null },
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
        if (!n || n < 100) { showToast("局数至少 100", "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: "模拟中……" }));
        // 收敛阶梯：从小到大逐级模拟，观察频率趋近理论值（大数定律）
        const ladder = [100, 1000, 5000].filter((v) => v <= n).concat(n > 5000 ? [n] : []);
        try {
            const rows = [];
            for (const nn of ladder) {
                const q = `/api/research/simulate?game=${gid}&n=${nn}&bet=10`
                    + Object.entries(cfg.options).map(([k, v]) => `&${k}=${encodeURIComponent(v)}`).join("");
                const r = await Api.get(q);
                if (!r.ok) throw new Error(r.error || "模拟失败");
                rows.push({ n: nn, d: r.data });
            }
            out.innerHTML = "";
            const tbl = el("table", { class: "table table-sm table-striped" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: "局数 N" }),
                el("th", { text: "胜率" }),
                el("th", { text: "平均返还(含本金)" }),
                el("th", { text: "平均 EV" }),
                el("th", { text: "模拟庄家优势" }))));
            const tb = el("tbody", {});
            for (const row of rows) {
                tb.append(el("tr", {},
                    el("td", { text: String(row.n) }),
                    el("td", { text: (row.d.win_rate * 100).toFixed(2) + "%" }),
                    el("td", { text: String(row.d.avg_return) }),
                    el("td", { class: row.d.avg_ev < 0 ? "text-danger" : "text-success", text: String(row.d.avg_ev) }),
                    el("td", { class: "text-danger", text: row.d.sim_house_edge_pct })));
            }
            tbl.append(tb);
            out.append(tbl);
            // 收敛折线图：模拟庄家优势% 随 N 变化（虚线为理论值）
            const cv = document.createElement("canvas");
            out.append(cv);
            drawLineChart(cv,
                rows.map((x) => String(x.n)),
                [{ name: "模拟庄家优势 %", values: rows.map((x) => parseFloat(x.d.sim_house_edge_pct)) }],
                {
                    yLabel: "%",
                    hline: cfg.theoryVal != null
                        ? { value: cfg.theoryVal, label: `${cfg.theoryVal}%` }
                        : null,
                });
            out.append(el("div", { class: "small text-secondary",
                text: `理论参考庄家优势：${cfg.theory}。随着 N 增大，模拟值逐渐逼近理论值——这就是大数定律。` }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: "模拟失败：" + e.message }));
        }
    }

    pane.append(
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: "选择下注项：" }), sel),
        el("div", { class: "bet-row mt-2 align-items-center" }, el("span", { class: "small me-2", text: "模拟局数 N：" }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: "▶ 开始模拟", onClick: run }),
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
        if (!(w > 0) || !(goal > w)) { showToast("需满足 0 < 本金 < 目标", "error"); return; }
        if (!(p > 0 && p < 1)) { showToast("胜率需在 0~1 之间", "error"); return; }
        const r = await Api.get(`/api/research/gamblers_ruin?wealth=${w}&goal=${goal}&p=${p}`);
        out.innerHTML = "";
        const d = (r && r.data) || {};
        if (!r.ok || d.error) { out.append(el("div", { class: "alert alert-danger small", text: d.error || "计算失败" })); return; }
        const card = (label, val, cls) => el("div", { class: "col-md-4" },
            el("div", { class: `card text-center border-${cls}` },
                el("div", { class: "card-body py-2" },
                    el("div", { class: "small text-secondary", text: label }),
                    el("div", { class: `fs-4 fw-bold text-${cls}`, text: val }))));
        out.append(el("div", { class: "row g-2" },
            card("最终破产概率", (d.p_ruin * 100).toFixed(2) + "%", d.p_ruin > 0.5 ? "danger" : "warning"),
            card("达成目标概率", (d.p_reach * 100).toFixed(2) + "%", d.p_reach >= 0.5 ? "success" : "secondary"),
            card("期望对局数 E[T]", String(d.exp_rounds ?? "--"), "primary")));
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
                    [{ name: "破产概率 %", values: scan.map((s) => s.v) }],
                    { yLabel: "%", xLabel: "每局胜率 p" });
            }
        } catch (e) { /* 曲线失败不影响主结果 */ }

        out.append(el("div", { class: "small text-secondary mt-2",
            text: `模型：本金 ${d.wealth} 单位，每局以 p=${d.p} 概率 +1、否则 −1；到 0 破产 / 到 ${d.goal} 停止。闭式解 P_ruin=(r^i−r^N)/(1−r^N)，r=q/p。` }));
        out.append(el("div", { class: "small mt-1",
            text: d.p_ruin > 0.9
                ? "💡 即使胜率接近一半，长期玩下去几乎必然破产——这就是为什么赌场永远赢。"
                : "💡 试试把胜率降到 0.48（真实赌局的劣势方），看破产概率如何飙升！" }));
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: "赌徒破产问题(Gambler's Ruin)：本金有限的玩家不断下注，最终破产的概率有多大？" }),
        el("div", { class: "bet-row align-items-center" },
            el("span", { class: "small me-1", text: "本金" }), wIn,
            el("span", { class: "small mx-1", text: "目标" }), gIn,
            el("span", { class: "small mx-1", text: "每局胜率 p" }), pIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: "🧮 计算", onClick: run }),
        out);
}


/* ---------------- Tab4：21点策略对比 ---------------- */
function buildBjStrategyForm(pane) {
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "20000", min: "1000", step: "1000" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const n = parseInt(nIn.value, 10);
        if (!n || n < 1000) { showToast("局数至少 1000（样本太小无意义）", "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: "模拟中（每策略各跑 " + n + " 局，同一随机流公平对比）……" }));
        try {
            const r = await Api.get(`/api/research/bj_strategy?n=${n}`);
            if (!r.ok) throw new Error(r.error || "模拟失败");
            const d = r.data;
            out.innerHTML = "";

            const tbl = el("table", { class: "table table-sm table-striped" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: "策略" }),
                el("th", { text: "胜率" }),
                el("th", { text: "平局率" }),
                el("th", { text: "爆牌率" }),
                el("th", { text: "平均 EV(每10注)" }),
                el("th", { text: "庄家优势" }))));
            const tb = el("tbody", {});
            for (const row of d.results) {
                tb.append(el("tr", {},
                    el("td", { text: row.name }),
                    el("td", { text: (row.win_rate * 100).toFixed(2) + "%" }),
                    el("td", { text: (row.push_rate * 100).toFixed(2) + "%" }),
                    el("td", { class: "text-warning", text: (row.bust_rate * 100).toFixed(2) + "%" }),
                    el("td", { class: "text-danger", text: row.avg_ev.toFixed(2) }),
                    el("td", { class: "text-danger fw-bold", text: row.house_edge_pct })));
            }
            tbl.append(tb);
            out.append(tbl);

            // 庄家优势对比柱状图（越高对玩家越不利）
            const cv = document.createElement("canvas");
            out.append(cv);
            drawBarChart(cv,
                d.results.map((x) => x.name),
                d.results.map((x) => Math.abs(parseFloat(x.house_edge_pct))),
                { color: "#ff8787", yLabel: "庄家优势 %" });

            out.append(el("div", { class: "small text-secondary mt-2",
                text: "📌 " + d.note + " 柱高=庄家优势，越矮对玩家越有利。基本策略能把劣势压到最低——会玩和瞎玩差距巨大。" }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: "模拟失败：" + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: "同一副牌随机流下对比四种玩家策略（每策略各 n 局），看“怎么打”对胜率的影响。" }),
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: "每策略局数 N：" }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: "▶ 开始对比", onClick: run }),
        out);
}

/* ---------------- Tab5：连败分布 ---------------- */
const STREAK_GAMES = [
    { id: "roulette", name: "轮盘 · 红/黑", options: { kind: "color", value: "red" } },
    { id: "sicbo", name: "骰宝 · 大", options: { kind: "big" } },
    { id: "slots", name: "老虎机 · 全线", options: {} },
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
        if (!n || n < 100) { showToast("局数至少 100", "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: "模拟中……" }));
        try {
            const q = `/api/research/streaks?game=${gid}&n=${n}&bet=10`
                + Object.entries(cfg.options).map(([k, v]) => `&${k}=${encodeURIComponent(v)}`).join("");
            const r = await Api.get(q);
            if (!r.ok || r.data.error) throw new Error(r.data?.error || r.error || "失败");
            const d = r.data;
            out.innerHTML = "";

            // 统计卡片
            out.append(el("div", { class: "row g-2 mb-2" },
                el("div", { class: "col-md-4" },
                    el("div", { class: "card text-center border-danger" },
                        el("div", { class: "card-body py-2" },
                            el("div", { class: "small text-secondary", text: `${d.n} 局中最长连败` }),
                            el("div", { class: "fs-3 fw-bold text-danger", text: String(d.max_streak) })))),
                el("div", { class: "col-md-4" },
                    el("div", { class: "card text-center border-secondary" },
                        el("div", { class: "card-body py-2" },
                            el("div", { class: "small text-secondary", text: "连败段平均长度" }),
                            el("div", { class: "fs-4 fw-bold", text: String(d.avg_streak) })))),
                el("div", { class: "col-md-4" },
                    el("div", { class: "card text-center border-secondary" },
                        el("div", { class: "card-body py-2" },
                            el("div", { class: "small text-secondary", text: "单局失败率 q" }),
                            el("div", { class: "fs-4 fw-bold", text: (d.q * 100).toFixed(2) + "%" }))))));

            // 连败长度直方图
            const keys = Object.keys(d.histogram).map(Number).sort((a, b) => a - b);
            const cv = document.createElement("canvas");
            out.append(cv);
            drawBarChart(cv,
                keys.map(String),
                keys.map((k) => d.histogram[String(k)]),
                { color: "#ff8787", yLabel: "出现次数" });

            // 理论对照表
            const tbl = el("table", { class: "table table-sm table-striped mt-2" });
            tbl.append(el("thead", {}, el("tr", {},
                el("th", { text: "连败长度 k" }),
                el("th", { text: "实测次数" }),
                el("th", { text: "理论期望 ≈ N·qᵏ·(1−q)" }))));
            const tb = el("tbody", {});
            for (const k of keys.slice(0, 12)) {
                const actual = d.histogram[String(k)];
                const theory = d.n * Math.pow(d.q, k) * (1 - d.q);
                tb.append(el("tr", {},
                    el("td", { text: String(k) }),
                    el("td", { text: String(actual) }),
                    el("td", { class: "text-secondary", text: theory.toFixed(1) })));
            }
            tbl.append(tb);
            out.append(tbl);

            out.append(el("div", { class: "small text-secondary mt-2",
                text: `💡 即使单局失败率只有 ${(d.q * 100).toFixed(1)}%，${d.n} 局里也出现了 ${d.max_streak} 连败——连输十几把不是“手气差”，是数学必然。` }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: "模拟失败：" + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: "连续多少把不中是常态？直方图展示连败长度的分布，并与理论频次对照。" }),
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: "选择游戏：" }), sel),
        el("div", { class: "bet-row mt-2 align-items-center" }, el("span", { class: "small me-2", text: "模拟局数 N：" }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: "▶ 开始统计", onClick: run }),
        out);
}
