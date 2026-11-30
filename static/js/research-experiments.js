/* Research forms share the query and result handling used by both experiments. */
function researchField(label, name, value, { required = true, ...limits }, wide = false) {
    const attrs = { name, value, class: "form-control form-control-sm", ...limits };
    if (required) attrs.required = "";
    return el("label", { class: wide ? "col-12" : "col-12 col-sm-6 col-lg-4" },
        el("span", { class: "form-label small mb-1", text: tr(label) }),
        el("input", attrs));
}

function researchExperimentForm(pane, topic, description, fields, action, render) {
    const output = el("div", { class: "mt-3", "aria-live": "polite" });
    const submit = el("button", { type: "submit", class: "btn btn-warning btn-sm mt-3", text: tr(action) });
    const form = el("form", { onSubmit: async (event) => {
        event.preventDefault();
        submit.disabled = true;
        output.textContent = tr("计算中……");
        try {
            const query = new URLSearchParams(new FormData(event.currentTarget));
            const response = await Api.get(`/api/research/${topic}?${query}`);
            if (!response.ok) throw new Error(response.error || tr("计算失败"));
            output.replaceChildren();
            render(output, response.data);
            if (response.data.seed != null) {
                const seed = String(response.data.seed);
                query.set("seed", seed);
                if (form.elements.seed) form.elements.seed.value = seed;
            }
            output.append(exportResearch(topic, Object.fromEntries(query), response.data));
        } catch (error) {
            output.replaceChildren(el("div", { class: "alert alert-danger", text: error.message }));
        } finally {
            submit.disabled = false;
        }
    } }, el("div", { class: "row g-2" }, ...fields), submit);

    pane.append(el("p", { class: "small text-secondary", text: tr(description) }), form, output);
}

function experimentTable(output, headers, rows) {
    output.append(el("div", { class: "table-responsive" },
        el("table", { class: "table table-sm table-striped text-nowrap" },
            el("thead", {}, el("tr", {}, ...headers.map((label) => el("th", { scope: "col", text: tr(label) })))),
            el("tbody", {}, ...rows.map((row) => el("tr", {},
                el("th", { scope: "row", text: row[0] }),
                ...row.slice(1).map((value) => value?.nodeType ? el("td", {}, value) : el("td", { text: value }))))))));
}

function experimentPercent(value) {
    return (value * 100).toFixed(2) + "%";
}

function experimentAmount(value) {
    const magnitude = Math.abs(value);
    if (magnitude >= 1e6 || (magnitude > 0 && magnitude < .01)) return value.toExponential(2);
    return value.toLocaleString(document.documentElement.lang, { maximumFractionDigits: 2 });
}

function buildHoldemEquityForm(pane, openDistribution) {
    const cards = { type: "text", maxlength: "360", autocomplete: "off", spellcheck: "false" };
    const amount = { type: "number", min: "0", max: "1000000000", step: "any" };
    researchExperimentForm(pane, "holdem_equity",
        "单挑翻牌后跟注并直接摊牌。用分号分隔对手组合，@ 后可填相对权重。示例 Qc Qh @ 2; Js Jh @ 1。后续下注及抽水按零计算。",
        [
            researchField("自己的底牌", "hero", "As Kd", cards),
            researchField("公共牌（3、4 或 5 张）", "board", "2c 7d 9h", cards),
            researchField("对手底牌（最多 12 组）", "opponent", "Qc Qh; Js Jh", cards, true),
            researchField("跟注前底池（含对方本次下注）", "pot", "150", amount),
            researchField("还需跟注的金额", "call", "50", amount),
        ],
        "计算跟注 EV",
        (output, data) => {
            const stats = [
                ["跟注 EV", experimentAmount(data.call_ev)],
                ["摊牌权益", experimentPercent(data.equity)],
                ["盈亏平衡所需权益", experimentPercent(data.break_even)],
            ];
            output.append(el("dl", { class: "row g-2 mb-2" }, ...stats.map(([label, value]) =>
                el("div", { class: "col-12 col-sm-4" },
                    el("dt", { class: "small text-secondary", text: tr(label) }),
                    el("dd", { class: "fs-4 mb-0", text: value })))));
            output.append(el("p", { class: "small text-secondary",
                text: tr`共枚举 ${data.total} 种组合。胜 ${experimentPercent(data.win_rate)}，平 ${experimentPercent(data.tie_rate)}，负 ${experimentPercent(data.loss_rate)}。平局计半份底池。` }));
            output.append(el("p", { class: "small text-secondary",
                text: tr`改用等权范围时，跟注 EV 为 ${experimentAmount(data.equal_ev)}。` }));
            experimentTable(output, ["对手底牌", "范围权重", "摊牌权益", "跟注 EV"], data.by_hand.map((hand) =>
                [hand.cards.join(" "), experimentPercent(hand.weight), experimentPercent(hand.equity), experimentAmount(hand.ev)]));
            if (data.distribution.length) {
                output.append(distributionButton(tr("多人桌 · 跟注 EV"), data.distribution, openDistribution));
            }
        });
}

function buildKellyExperimentForm(pane) {
    const probability = { type: "number", min: "0", max: "1", step: "any" };
    const number = (min, max, step) => ({ type: "number", min, max, step });
    researchExperimentForm(pane, "kelly_experiment",
        "用估计概率算凯利仓位，用设定的实际概率生成输赢与退本。四种策略共用每条随机结果序列，每局按当时资金的比例下注。概率及比例填 0 至 1，例如 0.52 表示 52%。",
        [
            researchField("估计胜率", "estimated_win", "0.52", probability),
            researchField("实际胜率", "actual_win", "0.50", probability),
            researchField("净赔率", "payout", "1", number(.000001, 100, "any")),
            researchField("估计退本率", "estimated_push", "0", probability),
            researchField("实际退本率", "actual_push", "0", probability),
            researchField("初始资金", "bankroll", "1000", number(.01, 1e9, "any")),
            researchField("固定下注比例", "fixed", "0.02", probability),
            researchField("每条路径的局数", "rounds", "200", number(1, 500, 1)),
            researchField("模拟路径数", "paths", "200", number(1, 500, 1)),
            researchField("随机种子（留空随机）", "seed", "", { ...number(0, 4294967295, 1), required: false }),
        ],
        "运行仓位实验",
        renderKellyResults);
}

function renderKellyResults(output, data) {
    const names = { flat: "固定注额", fixed: "固定比例", full: "满凯利", half: "半凯利", quarter: "四分之一凯利" };
    output.append(el("p", { class: "small text-secondary",
        text: tr`每押 1 单位的实际 EV ${experimentAmount(data.actual_ev)}。随机种子 ${data.seed}。` }));
    const headers = ["策略", "下注比例", "每局期望对数增长", "期末资金中位数", "期末资金 P5",
        "最大回撤中位数", "最大回撤 P95", "曾低于初始资金一半"];
    experimentTable(output, headers, data.strategies.map((row) => [
        tr(names[row.id]), experimentPercent(row.fraction),
        row.actual_log_growth === null ? (row.id === "flat" ? "—" : "−∞") : experimentAmount(row.actual_log_growth * 100) + "%",
        experimentAmount(row.terminal_median), experimentAmount(row.terminal_p05),
        experimentPercent(row.drawdown_median), experimentPercent(row.drawdown_p95),
        experimentPercent(row.below_half_probability),
    ]));
    const canvas = el("canvas", { role: "img", "aria-label": tr("各局资金中位数曲线") });
    output.append(el("p", { class: "small mb-1", text: tr("各局资金中位数曲线") }),
        el("div", { class: "d-flex flex-wrap gap-3 small mb-2" }, ...data.strategies.map((row, i) =>
            el("span", { style: `color:${CHART_COLORS[i]}`, text: tr(names[row.id]) }))),
        canvas);
    drawLineChart(canvas, data.checkpoints.map(String), data.strategies.map((row) => ({
        name: tr(names[row.id]), values: row.median_path,
    })), { yLabel: tr("资金"), legend: false, formatY: experimentAmount });
    output.append(el("p", { class: "small text-secondary mt-1",
        text: tr("横轴为局数。曲线逐时点取路径中位数。P5 和 P95 分别是第 5 和第 95 百分位。") }));
}
