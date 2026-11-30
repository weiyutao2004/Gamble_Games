/* ============================================================
   research.js —— 概率论与胜率研究面板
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

function buildResearchPanel() {
    const panel = el("div", { class: "game-panel research-lab" });
    const pages = [
        ["baccarat", "百家乐", "三版本派彩、庄家优势和资金回撤", [
            ["版本与风险对比", (pane) => buildBaccaratResearch(pane, openDistribution)],
        ]],
        ["holdem", "德州扑克", "多人跟注权益与单人各街决策", [
            ["多人桌 · 跟注 EV", (pane) => buildHoldemEquityForm(pane, openDistribution)],
            ["单人对庄 · 行动 EV", (pane) => buildDealerHoldemForm(pane, openDistribution)],
        ]],
        ["blackjack", "21 点", "要牌、停牌和加倍的期望收益", [
            ["行动 EV", (pane) => buildBlackjackActionsForm(pane, openDistribution)], ["整套策略模拟", buildBjStrategyForm],
        ]],
        ["roulette", "轮盘", "37 格赔率、收益波动和连败", betResearchPages("roulette", openDistribution)],
        ["sicbo", "骰宝", "216 种组合下的赔率和风险", betResearchPages("sicbo", openDistribution)],
        ["videopoker", "电子梭哈", "32 种留牌方案的收益排名", [
            ["留牌 EV", (pane) => buildVideoHoldForm(pane, openDistribution)], ["牌型概率与策略模拟", buildVideopokerForm],
        ]],
        ["poker", "五张梭哈", "固定手牌对随机对手的胜率", [
            ["手牌胜率", (pane) => buildFiveCardForm(pane, openDistribution)], ["蒙特卡洛模拟", (pane) => buildMcForm(pane, "poker")],
        ]],
        ["slots", "老虎机", "符号命中率、多线中奖与返还率", [
            ["符号与赔付线", (pane) => buildSlotResearchForm(pane, openDistribution)], ...betResearchPages("slots", openDistribution).slice(1),
        ]],
        ["capital", "资金与风险", "固定注额、凯利仓位与资金触底", [
            ["完整收益分布", (pane) => buildDistributionForm(pane, distribution)],
            ["凯利仓位实验", buildKellyExperimentForm],
            ["凯利公式", buildKellyForm], ["赌徒破产", buildRuinForm],
        ]],
    ];
    let distribution;

    function showHome() {
        panel.replaceChildren(
            el("h1", { class: "game-title", text: tr("📊 概率与胜率研究") }),
            el("p", { class: "game-desc text-secondary", text: tr("选择一个玩法，查看赔率、比较决策或模拟资金风险。") }),
            el("div", { class: "research-grid" }, ...pages.map(([id, title, summary]) =>
                el("button", { class: "research-card", type: "button", "data-research-game": id,
                    onClick: () => showGame(id) },
                    el("span", { class: "research-card-title", text: tr(title) }),
                    el("span", { class: "small text-secondary", text: tr(summary) })))));
    }

    function showGame(id) {
        const [, title, , sections] = pages.find(([key]) => key === id);
        const heading = el("h1", { class: "game-title", tabindex: "-1", text: tr(title) });
        const navigation = el("nav", { class: "research-section-nav mb-3", "aria-label": tr("研究工具") });
        const content = el("div");
        const built = new Map();
        const buttons = sections.map(([label], index) => el("button", {
            type: "button", class: "btn btn-sm btn-outline-secondary",
            onClick: () => selectSection(index), text: tr(label),
        }));
        navigation.append(...buttons);
        panel.replaceChildren(
            el("button", { type: "button", class: "btn btn-link research-back px-0 mb-2",
                onClick: () => { showHome(); panel.querySelector(`[data-research-game="${id}"]`).focus(); },
                text: tr("← 全部玩法") }),
            heading, sections.length > 1 ? navigation : "", content);

        function selectSection(index) {
            buttons.forEach((button, i) => {
                button.classList.toggle("active", i === index);
                button.setAttribute("aria-pressed", String(i === index));
            });
            if (!built.has(index)) {
                const pane = el("section", { "aria-label": tr(sections[index][0]) });
                built.set(index, pane);
                content.append(pane);
                sections[index][1](pane);
            }
            for (const [key, pane] of built) pane.hidden = key !== index;
        }

        selectSection(0);
        heading.focus();
    }

    function openDistribution(label, rows, bankroll, fixed) {
        distribution = { label, rows, bankroll, fixed };
        showGame("capital");
    }

    showHome();
    return panel;
}

function betResearchPages(gid, openDistribution) {
    return [
        ["赔率与波动", (pane) => buildEdgeTable(pane, gid, openDistribution)],
        ["蒙特卡洛模拟", (pane) => buildMcForm(pane, gid)],
        ["连败分布", (pane) => buildStreaksForm(pane, gid)],
    ];
}

async function buildEdgeTable(pane, gid, openDistribution) {
    pane.textContent = tr("加载中……");
    try {
        const r = await Api.get("/api/research/house_edge");
        if (!r.ok) throw new Error(r.error || tr("接口异常"));
        const game = r.data[gid];
        pane.replaceChildren(el("p", { class: "small text-secondary", text: gid === "roulette"
            ? game.house_edge.note : tr("穷举 216 种骰面组合；大/小/单/双遇全围判负") }));
        experimentTable(pane, ["下注项", "胜率", "净赔率", "期望 EV", "标准差", "庄家优势", "资金与风险"],
            game.items.map(([label, p, payout, ev]) => {
                const total = gid === "roulette" ? 37 : 216;
                const probability = Math.round(p * total) / total;
                const std = (1 + payout) * Math.sqrt(probability * (1 - probability));
                return [label, experimentPercent(probability), `${payout}:1`, experimentAmount(ev),
                    experimentAmount(std), experimentPercent(-ev), distributionButton(label,
                        [{ net: -1, probability: 1 - probability }, { net: payout, probability }], openDistribution)];
            }));
    } catch (error) {
        pane.replaceChildren(el("div", { class: "alert alert-danger", text: error.message }));
    }
}

const MC_GAMES = [
    { id: "roulette", name: tr("轮盘 · 红/黑"), options: { kind: "color", value: "red" }, theory: "2.70%", theoryVal: 2.7 },
    { id: "roulette", name: tr("轮盘 · 单押 0"), options: { kind: "straight", value: 0 }, theory: "2.70%", theoryVal: 2.7 },
    { id: "sicbo", name: tr("骰宝 · 大"), options: { kind: "big" }, theory: "2.78%", theoryVal: 2.78 },
    { id: "sicbo", name: tr("任一全围"), options: { kind: "triple_any" }, theory: "30.56%", theoryVal: 30.56 },
    { id: "sicbo", name: tr("点数和 4（50:1）"), options: { kind: "sum", value: 4 }, theory: "29.17%", theoryVal: 29.17 },
    { id: "poker", name: tr("扑克 · 梭哈"), options: {}, theory: tr("≈0%（公平对赌）"), theoryVal: 0 },
    { id: "slots", name: tr("老虎机 · 全线"), options: {}, theory: tr("由符号权重决定"), theoryVal: null },
];

function buildMcForm(pane, gameId) {
    const choices = MC_GAMES.filter((game) => game.id === gameId);
    const sel = el("select", { class: "form-select form-select-sm", style: "max-width:240px;display:inline-block;width:auto;" },
        ...choices.map((g, index) => el("option", { value: index, text: g.name })));
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "10000", min: "100", step: "100" });
    const seedIn = el("input", { class: "form-control form-control-sm", type: "number", min: "0", max: "4294967295" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const cfg = choices[Number(sel.value)];
        const gid = cfg.id;
        const n = parseInt(nIn.value, 10);
        if (!n || n < 100) { showToast(tr("局数至少 100"), "error"); return; }
        out.innerHTML = "";
        out.append(el("div", { class: "text-secondary small", text: tr("模拟中……") }));
        // 收敛阶梯：从小到大逐级模拟，观察频率趋近理论值（大数定律）
        const ladder = [100, 1000, 5000].filter((v) => v < n).concat(n);
        const seed = Number(seedIn.value || crypto.getRandomValues(new Uint32Array(1))[0]);
        try {
            if (!seedIn.checkValidity()) throw new Error(tr("随机种子须为 0 至 4294967295 的整数。"));
            seedIn.value = seed;
            const rows = [];
            for (const nn of ladder) {
                const q = `/api/research/simulate?game=${gid}&n=${nn}&bet=10&seed=${seed}`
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
            out.append(el("div", { class: "table-responsive" }, tbl),
                exportResearch("simulate", { game: gid, seed, ...cfg.options }, rows));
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
                text: tr`理论参考庄家优势：${cfg.theory}。各样本量共用同一条模拟序列。` }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("模拟失败：") + e.message }));
        }
    }

    pane.append(
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: tr("选择下注项：") }), sel),
        el("div", { class: "bet-row mt-2 align-items-center" }, el("span", { class: "small me-2", text: tr("模拟局数 N：") }), nIn),
        el("label", { class: "d-block mt-2", style: "max-width:240px" },
            el("span", { class: "small", text: tr("随机种子（留空随机）") }), seedIn),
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
        if (!(p >= 0.01 && p <= 0.99)) { showToast(tr("胜率需在 0.01 至 0.99 之间"), "error"); return; }
        const r = await Api.get(`/api/research/gamblers_ruin?wealth=${w}&goal=${goal}&p=${p}`);
        out.innerHTML = "";
        const d = (r && r.data) || {};
        if (!r.ok || d.error) { out.append(el("div", { class: "alert alert-danger small", text: r.error || d.error || tr("计算失败") })); return; }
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
            text: tr`模型：本金 ${d.wealth} 单位，每局以 p=${d.p} 概率 +1、否则 −1；到 0 破产 / 到 ${d.goal} 停止。` }));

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
        out.append(el("div", { class: "text-secondary small", text: tr("模拟中（每策略各跑 ") + n + tr(" 局）……") }));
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
                    el("td", { class: row.avg_ev < 0 ? "text-danger" : "text-success", text: row.avg_ev.toFixed(2) }),
                    el("td", { class: "text-secondary", text: `±${row.ev_ci95 ?? "--"}` }),
                    el("td", { text: String(row.ev_std ?? "--") }),
                    el("td", { class: parseFloat(row.house_edge_pct) > 0 ? "text-danger fw-bold" : "text-success fw-bold", text: row.house_edge_pct })));
            }
            tbl.append(tb);
            out.append(el("div", { class: "table-responsive" }, tbl));

            // 庄家优势对比柱状图（越高对玩家越不利）
            const cv = document.createElement("canvas");
            out.append(cv);
            drawBarChart(cv,
                d.results.map((x) => x.name),
                d.results.map((x) => parseFloat(x.house_edge_pct)),
                { color: "#ff8787", yLabel: tr("庄家优势 %") });

            out.append(el("div", { class: "small text-secondary mt-2",
                text: d.note + " " + tr("庄家优势按每局初始下注额计算。") }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("模拟失败：") + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: tr("比较四种策略的净收益、胜率和爆牌率。") }),
        el("div", { class: "bet-row align-items-center" }, el("span", { class: "small me-2", text: tr("每策略局数 N：") }), nIn),
        el("button", { class: "btn btn-warning btn-sm mt-2", text: tr("▶ 开始对比"), onClick: run }),
        out);
}

/* ---------------- Tab5：连败分布 ---------------- */
function buildStreaksForm(pane, gameId) {
    const choices = MC_GAMES.filter((game) => game.id === gameId);
    const sel = el("select", { class: "form-select form-select-sm", style: "max-width:240px;display:inline-block;width:auto;" },
        ...choices.map((g, index) => el("option", { value: index, text: g.name })));
    const nIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "20000", min: "100", step: "1000" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const cfg = choices[Number(sel.value)];
        const gid = cfg.id;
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
                el("th", { text: tr("独立模型下的期望次数") }),
                el("th", { text: tr("指定 k 局全输概率 qᵏ") }))));
            const tb = el("tbody", {});
            for (const k of keys.slice(0, 12)) {
                const actual = d.histogram[String(k)];
                const theory = d.expected_counts[String(k)];
                tb.append(el("tr", {},
                    el("td", { text: String(k) }),
                    el("td", { text: String(actual) }),
                    el("td", { class: "text-secondary", text: theory.toFixed(1) }),
                    el("td", { class: "text-secondary", text: (Math.pow(d.losses / d.n, k) * 100).toFixed(3) + "%" })));
            }
            tbl.append(tb);
            out.append(el("div", { class: "table-responsive" }, tbl));

            out.append(el("div", { class: "small text-secondary mt-2",
                text: tr("退本会中断连败。理论期望使用模拟中的单局亏损率，并计入样本两端。") }));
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
    const pIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:120px;display:inline-block;width:auto;", value: "0.52", min: "0", max: "1", step: "0.01" });
    const bIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:120px;display:inline-block;width:auto;", value: "1", min: "0.1", step: "0.1" });
    const bankIn = el("input", { type: "number", class: "form-control form-control-sm", style: "max-width:140px;display:inline-block;width:auto;", value: "1000", min: "1" });
    const out = el("div", { class: "mt-3" });

    async function run() {
        const p = parseFloat(pIn.value), b = parseFloat(bIn.value), bank = parseFloat(bankIn.value) || 0;
        if (!(p >= 0 && p <= 1)) { showToast(tr("胜率需在 0~1 之间"), "error"); return; }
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
                card(tr("半凯利对应金额"), bank > 0 ? "≈ " + (bank * d.kelly_half).toFixed(2) + tr(" 单位") : "--", bank > 0 && d.has_edge ? "primary" : "secondary")));
            out.append(el("div", { class: "small mt-2 alert " + (d.has_edge ? "alert-success" : "alert-warning") + " py-2", text: d.note }));
            out.append(el("div", { class: "small text-secondary mt-1",
                text: tr("公式 f* = max(0, p − (1 − p)/b)。模型假设各局独立、净赔率恒定，且只有输赢两种结果。") }));
        } catch (e) {
            out.innerHTML = "";
            out.append(el("div", { class: "alert alert-danger small", text: tr("计算失败：") + e.message }));
        }
    }

    pane.append(
        el("p", { class: "small text-secondary mb-2", text: tr("输入胜率和净赔率，计算使期望对数资金增长率最大的下注比例。") }),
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
    probSection.append(el("div", { class: "card-header fw-bold", text: tr("五张牌的组合概率与理论返还") }));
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
            el("th", { scope: "col", class: "text-end", text: tr("RTP 贡献") }))));
        const tb = el("tbody", {});
        for (const h of d.hands) {
            tb.append(el("tr", {},
                el("td", { text: h.name }),
                el("td", { class: "text-end", text: h.count.toLocaleString() }),
                el("td", { class: "text-end", text: h.probability_pct }),
                el("td", { class: "text-end", text: h.payout ? `×${h.payout}` : "--" }),
                el("td", { class: "text-end " + (h.rtp_contribution > 0 ? "text-success" : "text-secondary"), text: h.rtp_contribution > 0 ? `${(h.rtp_contribution * 100).toFixed(2)}%` : "--" })));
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
        text: tr("两种持牌策略使用相同的赔付表。模拟 RTP 会随样本变化。") }));
}
