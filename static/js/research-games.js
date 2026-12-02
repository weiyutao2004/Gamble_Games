function exportResearch(topic, inputs, results) {
    return el("button", { class: "btn btn-outline-secondary btn-sm mt-2", type: "button",
        text: tr("导出结果 JSON"), onClick: () => {
            const url = URL.createObjectURL(new Blob([JSON.stringify({ topic, inputs, results }, null, 2)],
                { type: "application/json" }));
            const link = el("a", { href: url, download: `research-${topic}.json` });
            link.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } });
}

const researchNumber = (min, max, step = 1, required = true) => ({ type: "number", min, max, step, required });
const researchCards = { type: "text", maxlength: "120", autocomplete: "off", spellcheck: "false" };
const researchSeed = () => researchField("随机种子（留空随机）", "seed", "", researchNumber(0, 4294967295, 1, false));
const researchPaths = () => [
    researchField("每条路径的局数", "rounds", "200", researchNumber(1, 500)),
    researchField("模拟路径数", "paths", "200", researchNumber(1, 500)),
];
const methodNote = (output, text) => output.append(el("p", { class: "small text-secondary", text }));

function distributionButton(label, rows, openDistribution, bankroll, fixed) {
    return el("button", { type: "button", class: "btn btn-outline-secondary btn-sm",
        text: tr("带入资金实验"), onClick: () => openDistribution(label, rows, bankroll, fixed),
        "aria-label": tr`把 ${label} 带入资金实验` });
}

function buildBaccaratResearch(pane, openDistribution) {
    const pick = el("label", { class: "col-12 col-sm-6 col-lg-4" },
        el("span", { class: "form-label small mb-1", text: tr("下注项") }),
        el("select", { class: "form-select form-select-sm", name: "pick" },
            ...[["banker", "庄 (Banker)"], ["player", "闲 (Player)"], ["tie", "和 (Tie)"]].map(([value, label]) =>
                el("option", { value, text: tr(label) }))));
    researchExperimentForm(pane, "baccarat_compare",
        "穷举八副牌的点数组合，按游戏实际派彩计算单局期望。三种规则共用每条模拟路径，每局重新洗牌，资金不足一注时停止。",
        [pick, researchField("每局下注额", "bet", "20", researchNumber(10, 1e6)),
            researchField("初始资金", "bankroll", "1000", researchNumber(10, 1e9)),
            ...researchPaths(), researchSeed()], "比较三个版本", (output, data) => {
            output.append(el("h2", { class: "h5 mt-2", text: tr("赔率与波动") }));
            experimentTable(output, ["规则版本", "净回报分布", "单局 EV", "标准差", "庄家优势", "资金与风险"],
                data.variants.map((variant) => [
                    variant.name, variant.distribution.map(({ net, probability }) =>
                        `${net > 0 ? "+" : ""}${net} · ${experimentPercent(probability)}`).join(" / "),
                    experimentAmount(variant.ev), experimentAmount(variant.std), experimentPercent(variant.house_edge),
                    distributionButton(variant.name, variant.distribution.map(({ net, probability }) =>
                        ({ net: net / data.bet, probability })), openDistribution, data.bankroll, data.bet / data.bankroll),
                ]));
            const rules = el("ul", { class: "small text-secondary" },
                ...data.variants.map((variant) => el("li", { text: `${variant.name} · ${variant.note}` })));
            output.append(rules, el("h2", { class: "h5", text: tr("固定注额的资金风险") }));
            experimentTable(output, ["规则版本", "期末盈亏中位数", "期末盈亏 P5", "期末盈亏 P95", "期末亏损概率", "最大回撤 P95", "资金不足一注"],
                data.variants.map((variant) => [
                    variant.name, experimentAmount(variant.terminal_median), experimentAmount(variant.terminal_p05),
                    experimentAmount(variant.terminal_p95), experimentPercent(variant.loss_probability),
                    experimentPercent(variant.drawdown_p95), experimentPercent(variant.out_of_stake),
                ]));
            methodNote(output, tr`每注 ${data.bet}，起始资金 ${data.bankroll}，每条路径最多 ${data.rounds} 局，共 ${data.paths} 条路径。种子 ${data.seed}。`);
        });
}

function buildDistributionForm(pane, preset) {
    const input = preset?.rows.map(({ net, probability }) => `${net}:${probability}`).join("; ") ??
        "-1:0.45; 0:0.10; 0.5:0.05; 1:0.40";
    if (preset) {
        methodNote(pane, tr`收益分布来源：${preset.label}`);
        methodNote(pane, tr("资金路径独立重复当前分布。带入手牌结果时，所有回合都按该手牌的条件概率模拟。"));
    }
    researchExperimentForm(pane, "distribution_risk",
        "输入单局的完整净回报分布，每组用净回报:概率表示，以分号分隔。净回报按每押 1 单位计算，概率合计为 1。固定注额取初始资金乘所填比例，余额不足时停止。",
        [researchField("净回报分布", "distribution", input, { maxlength: "4800" }, true),
            researchField("初始资金", "bankroll", String(preset?.bankroll ?? 1000), researchNumber(.01, 1e9, "any")),
            researchField("固定下注比例", "fixed", String(preset?.fixed ?? .02), researchNumber(0, 1, "any")),
            ...researchPaths(), researchSeed()], "比较资金路径", renderKellyResults);
}

function buildBlackjackActionsForm(pane, openDistribution) {
    const actions = { stand: "停牌", hit: "要牌", double: "加倍", natural: "天然黑杰克结算" };
    researchExperimentForm(pane, "blackjack_actions",
        "使用有放回的牌值概率近似六副牌。庄家软 17 停牌，玩家要牌后可继续选择要牌或停牌。期望收益按输入的起始下注额计算。",
        [researchField("玩家手牌", "hand", "5s 6d", researchCards), researchField("庄家明牌", "dealer", "Ks", researchCards),
            researchField("初始下注额", "bet", "10", researchNumber(10, 1e6))],
        "比较行动", (output, data) => experimentTable(output, ["行动", "实际押注额", "期望净收益", "资金与风险"],
            data.rows.map((row) => [tr(actions[row.action]), experimentAmount(row.stake), experimentAmount(row.ev),
                distributionButton(tr("21 点") + " · " + tr(actions[row.action]), row.distribution, openDistribution)])));
}

function buildVideoHoldForm(pane, openDistribution) {
    researchExperimentForm(pane, "videopoker_holds",
        "精确比较 32 种留牌方式。换牌从未发出的 47 张抽取。调整葫芦或同花的净赔率，可以观察策略排名怎样变化。",
        [researchField("当前五张牌", "hand", "As Ks Qs Js 2d", researchCards),
            researchField("葫芦净赔率", "full_house", "9", researchNumber(0, 100)),
            researchField("同花净赔率", "flush", "6", researchNumber(0, 100))],
        "比较留牌方式", (output, data) => experimentTable(output, ["保留的牌", "换牌组合数", "派彩概率", "期望 EV", "资金与风险"],
            data.rows.map((row) => [row.cards.join(" ") || tr("全换"), row.outcomes.toLocaleString(),
                experimentPercent(row.hit_rate), experimentAmount(row.ev),
                distributionButton(tr("电子梭哈") + " · " + (row.cards.join(" ") || tr("全换")), row.distribution, openDistribution)])));
}

function buildHoldemDrawsForm(pane) {
    researchExperimentForm(pane, "holdem_draws",
        "输入两张底牌和翻牌或转牌的公共牌，比较同花和顺子的完成概率。",
        [researchField("自己的底牌", "hand", "As Ks", researchCards),
            researchField("公共牌", "board", "7s 2s Qd", researchCards)],
        "计算听牌概率", renderHoldemDrawOdds);
}

function buildDealerHoldemForm(pane, openDistribution) {
    const actions = { "4x": "现在下 4 倍", "3x": "现在下 3 倍", "2x": "现在下 2 倍", "1x": "现在下 1 倍",
        wait_2x: "过牌，翻牌固定下 2 倍", wait_1x: "过牌，河牌固定下 1 倍", fold: "弃牌" };
    researchExperimentForm(pane, "holdem_dealer",
        "按单人对庄的游戏规则列出各注的净 EV。公共牌填 0、3 或 5 张。翻牌前和翻牌后模拟固定行动，河牌穷举庄家底牌。等待策略按所选倍数下注。",
        [researchField("自己的底牌", "hand", "As Kd", researchCards),
            researchField("公共牌（0、3 或 5 张）", "board", "2c 7d 9h", { ...researchCards, required: false }, true),
            researchField("底注", "bet", "10", researchNumber(10, 1e6)),
            researchField("三条边注", "trips", "0", researchNumber(0, 1e6)),
            researchField("模拟样本数", "samples", "2000", researchNumber(1, 5000)), researchSeed()],
        "比较行动", (output, data) => {
            methodNote(output, data.exact ? tr`精确枚举 ${data.samples} 种牌面。` : tr`模拟 ${data.samples} 个样本，种子 ${data.seed}。`);
            experimentTable(output, ["行动", "底注", "盲注", "加注", "三条边注", "总 EV", "资金与风险"],
                data.rows.map((row) => [tr(actions[row.action]), ...[row.ante, row.blind, row.play, row.trips, row.ev].map(experimentAmount),
                    distributionButton(tr("单人对庄 · 行动 EV") + " · " + tr(actions[row.action]), row.distribution, openDistribution)]));
        });
}

function buildFiveCardForm(pane, openDistribution) {
    researchExperimentForm(pane, "five_card_odds", "固定自己的五张牌，从剩余 47 张中随机抽取对手手牌。",
        [researchField("当前五张牌", "hand", "As Ad 8h 5c 2s", researchCards),
            researchField("模拟样本数", "samples", "10000", researchNumber(1, 25000)), researchSeed()],
        "估算胜率", (output, data) => {
            methodNote(output, tr`模拟 ${data.samples} 个样本，种子 ${data.seed}。`);
            experimentTable(output, ["胜率", "平局率", "亏损概率"],
                [[data.win_rate, data.tie_rate, data.loss_rate].map(experimentPercent)]);
            output.append(distributionButton(tr("五张梭哈"), [
                { net: -1, probability: data.loss_rate }, { net: 0, probability: data.tie_rate },
                { net: 1, probability: data.win_rate },
            ].filter((row) => row.probability > 0), openDistribution));
        });
}

function buildSlotResearchForm(pane, openDistribution) {
    researchExperimentForm(pane, "slot_probabilities",
        "按符号权重计算单线命中和总返还率。任一线中奖时退回一份本金，各线的净赔付相加。整盘模拟展示多线同时中奖的频率。",
        [researchField("模拟样本数", "samples", "5000", researchNumber(1, 10000)), researchSeed()],
        "分析赔付线", (output, data) => {
            methodNote(output, tr`理论 RTP ${experimentPercent(data.rtp)}，至少一线中奖概率 ${experimentPercent(data.hit)}。`);
            experimentTable(output, ["符号", "单线命中率", "五线净赔付贡献"],
                data.symbols.map((row) => [row.symbol, experimentPercent(row.line_hit), experimentPercent(row.payout_contribution)]));
            methodNote(output, tr`模拟 ${data.samples} 个样本，种子 ${data.seed}。`);
            experimentTable(output, ["命中线数", "出现次数", "频率"],
                Object.entries(data.counts).map(([key, count]) => [key, count, experimentPercent(count / data.samples)]));
            if (data.distribution.length <= 100) {
                output.append(distributionButton(tr("老虎机 · 模拟分布"), data.distribution, openDistribution));
            }
        });
}
