/* ============================================================
   games.js —— 各游戏的过程化渲染器（v3：步骤动画版）
   ------------------------------------------------------------
   流程统一为：下注 → 播放后端返回的 steps 动画 → 显示结果。
   - 每个游戏在 gameRenderers 注册 renderer(ctl)，搭建"下注 + 过程 + 结果"三区
   - 每个游戏把 steps 处理器放进 ctl.stepHandlers：{ type: fn(ctl, data, step) }
   - ctl.renderFinal(ctl, box, final) 负责结果区展示
   新增游戏 = 注册 renderer + stepHandlers + renderFinal，即可自动接入。
   ============================================================ */
console.log("[casino] games.js v3 loaded");

// ---------- 各步骤的播放延时（毫秒） ----------
const STEP_DELAYS = {
    shake: 1100,       // 骰盅晃动
    dice: 650,         // 单个骰子
    deal: 850,         // 发一张牌
    reveal: 500,       // 翻开一张暗牌
    spin: 1600,        // 轮盘转一圈
    reel: 700,         // 老虎机一列
    result: 450,
};

function stepDelay(type) {
    return STEP_DELAYS[type] || 700;
}

/* ------------------------------------------------------------------
   通用：结算横幅
------------------------------------------------------------------ */
function resultBanner(data) {
    const net = data.net != null ? data.net : data.amount - data.total_bet;
    const cls = net > 0 ? "win" : net < 0 ? "lose" : "push";
    const sign = net > 0 ? "+" : "";
    return el("div", { class: `result-banner ${cls}` },
        el("span", { class: "msg", text: data.message || tr("完成") }),
        el("span", { text: tr`下注 ${data.total_bet} | 返还 ${data.amount} | 净${sign}${net} 积分` }));
}

/* ------------------------------------------------------------------
   通用：一次性游戏面板基座（下注 + 过程 + 结果 三区）
------------------------------------------------------------------ */
function oneShotPanel(ctl) {
    ctl.bet = el("input", { id: "solo-bet", type: "number", value: "100", min: ctl.game.min_bet, step: "10" });
    ctl.processArea = el("div", { class: "process-area game-stage" });
    ctl.resultArea = el("div", { class: "game-result", role: "status" });
    ctl.betOptions = el("div", { class: "bet-options" });
    ctl.betRow = el("div", { class: "bet-row" }, el("label", { for: "solo-bet", text: tr("下注积分") }), ctl.bet);
    const spin = el("div", { class: "spin-overlay", hidden: "" },
        el("div", { class: "spinner spinner-border", role: "status", "aria-label": tr("加载中……") }));
    ctl.showSpinner = (on) => { spin.hidden = !on; };
    ctl.container.append(el("section", { class: "game-panel one-shot-panel" },
        ctl.processArea, ctl.resultArea, el("div", { class: "game-control-tray" }, ctl.betOptions, ctl.betRow), spin));
}

function setPlayButton(ctl, label, getOptions) {
    ctl.playButton = el("button", { type: "button", class: "btn btn-warning", text: label,
        onClick: () => runGame(ctl, getOptions()) });
    ctl.betRow.append(ctl.playButton);
}

/* ------------------------------------------------------------------
   核心：播放 steps 序列（步骤控制器）
   - 遍历 resp.steps，用 ctl.stepHandlers[type] 渲染动画
   - 每步之间 sleep(stepDelay(type))，形成"逐帧推进"的观感
------------------------------------------------------------------ */
async function playSteps(ctl, steps) {
    const handlers = ctl.stepHandlers || {};
    for (const s of steps || []) {
        if (s.type === "result") continue;           // 结果由统一定制展示
        const handler = handlers[s.type];
        if (handler) await handler(ctl, s.data, s);
        await sleep(ctl.stepDelays?.[s.type] ?? stepDelay(s.type));
    }
}

/* ------------------------------------------------------------------
   核心：面板上"开始"按钮的统一处理 —— 下注 -> 播放 -> 结果
------------------------------------------------------------------ */
async function runGame(ctl, options) {
    if (ctl.playButton.disabled) return;
    const bet = parseInt(ctl.bet.value, 10);
    if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效下注金额"), "error"); return; }

    ctl.playButton.disabled = true;
    ctl.showSpinner(true);
    if (typeof ctl.resetZones === "function") ctl.resetZones();
    else ctl.processArea.replaceChildren();
    ctl.resultArea.replaceChildren();

    try {
        const resp = await ctl.Api.post(`/api/games/${ctl.game.id}/play`, { bet, options });
        ctl.showSpinner(false);
        if (!resp.ok) { ctl.showToast(resp.error || tr("对局失败"), "error"); return; }
        ctl.refreshStats().catch(() => {});
        await playSteps(ctl, resp.steps);

        if (ctl.renderFinal) {
            const box = el("div", { class: "game-result-details" });
            ctl.renderFinal(ctl, box, resp.data);
            if (box.childElementCount) ctl.resultArea.append(box);
        }
        ctl.resultArea.append(resultBanner(resp.data));
    } catch (error) {
        ctl.showToast(error.message || tr("对局失败"), "error");
    } finally {
        ctl.playButton.disabled = false;
        ctl.showSpinner(false);
    }
}

function chipGroup(items, onPick, selectedVal, className = "") {
    const box = el("div", { class: `chip-grid ${className}` });
    for (const it of items) {
        const selected = selectedVal === it.val;
        const chip = el("button", { type: "button",
            class: "chip" + (it.cls ? ` ${it.cls}` : "") + (selected ? " selected" : ""),
            "aria-pressed": String(selected), text: it.label,
            ...(it.style ? { style: it.style } : {}),
            onClick: () => {
                for (const candidate of box.children) {
                    candidate.classList.toggle("selected", candidate === chip);
                    candidate.setAttribute("aria-pressed", String(candidate === chip));
                }
                onPick(it.val);
            },
        });
        box.append(chip);
    }
    return box;
}

const gameRenderers = {};

/* ============ 百家乐：闲1->庄1->闲2->庄2 ->(补牌)-> 结果 ============ */
gameRenderers.baccarat = (ctl) => {
    oneShotPanel(ctl);
    const variant = ctl.game.variants.find((item) => item.id === ctl.variantId) || ctl.game.variants[0];
    let pick = "player";
    ctl.bankerZone = el("div", { class: "cards min-height" });
    ctl.playerZone = el("div", { class: "cards min-height" });
    const playerPoints = el("strong");
    const bankerPoints = el("strong");
    const playerHand = el("div", { class: "baccarat-hand baccarat-hand-player" },
        el("div", { class: "baccarat-hand-label" }, tr("闲家"), playerPoints), ctl.playerZone);
    const bankerHand = el("div", { class: "baccarat-hand baccarat-hand-banker" },
        el("div", { class: "baccarat-hand-label" }, tr("庄家"), bankerPoints), ctl.bankerZone);
    ctl.processArea.append(el("div", { class: "baccarat-hands" }, playerHand, bankerHand));

    ctl.stepHandlers = {
        deal: (c, d) => dealCardInto(d.zone === "player" ? c.playerZone : c.bankerZone, d.card, d.hidden),
    };
    ctl.resetZones = () => {
        ctl.bankerZone.replaceChildren();
        ctl.playerZone.replaceChildren();
        bankerPoints.textContent = playerPoints.textContent = "";
        delete ctl.processArea.dataset.winner;
    };
    ctl.renderFinal = (_ctl, _box, final) => {
        const result = final.details;
        playerPoints.textContent = tr`${result.player_total} 点`;
        bankerPoints.textContent = tr`${result.banker_total} 点`;
        ctl.processArea.dataset.winner = result.winner;
    };
    const picks = Object.entries(variant.picks).map(([val, label]) => ({ val, label, cls: `baccarat-pick-${val}` }));
    ctl.betOptions.append(chipGroup(picks, (value) => { pick = value; }, pick, "baccarat-picks"));
    setPlayButton(ctl, tr("开牌"), () => ({ pick, variant: variant.id }));
};

/* ============ 骰宝：摇盅 -> 三颗骰子逐个 -> 结果 ============ */
gameRenderers.sicbo = (ctl) => {
    oneShotPanel(ctl);
    let sel = { kind: "big", value: null };

    // 过程区：骰盅 + 3 个骰子槽
    ctl.diceCupEl = el("div", { class: "dice-cup-zone" });
    ctl.diceSlots = [0, 1, 2].map(() => el("div", { class: "die die-placeholder", text: "?" }));
    const diceRow = el("div", { class: "dice-row" }, ...ctl.diceSlots);
    ctl.processArea.innerHTML = "";
    ctl.processArea.append(ctl.diceCupEl, diceRow);

    let slotIdx = 0;
    ctl.stepHandlers = {
        shake: async (c) => {
            c.diceCupEl.innerHTML = "";
            c.diceCupEl.append(shakeCup());
        },
        dice: (c, d) => { diceInto(c.diceSlots[slotIdx++ % 3], d.symbol); },
    };
    ctl.resetZones = () => {
        ctl.diceCupEl.innerHTML = "";
        ctl.diceSlots.forEach((s) => { s.textContent = "?"; s.className = "die die-placeholder"; });
        slotIdx = 0;
    };
    ctl.renderFinal = (c, box, final) => {
        const d = final.details;
        const line = d.is_triple ? tr("三颗同点 —— 全围！") : tr`三骰合计 ${d.total} 点`;
        box.append(el("div", { class: "mini-row", text: line }));
    };

    ctl.betOptions.append(chipGroup([
        { val: "big", label: tr("大 1:1") },
        { val: "small", label: tr("小 1:1") },
        { val: "odd", label: tr("单 1:1") },
        { val: "even", label: tr("双 1:1") },
        { val: "triple_any", label: tr("任一全围 24:1") },
    ], (v) => { sel = { kind: v, value: null }; }, "big"));
    setPlayButton(ctl, tr("摇骰子"), () => sel);
};


/* ============ 轮盘：转动(减速) -> 停在号码 -> 结果 ============ */
const CASINO_RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);

const ROULETTE_TYPES = [
    ["straight", "单号 35:1", null],
    ["color", "红/黑 1:1", [["red", "🔴 红"], ["black", "⚫ 黑"]]],
    ["odd_even", "单/双 1:1", [["odd", "奇数"], ["even", "偶数"]]],
    ["low_high", "低/高 1:1", [["low", "低 1-18"], ["high", "高 19-36"]]],
    ["dozen", "区域 2:1", [["1", "1-12"], ["2", "13-24"], ["3", "25-36"]]],
    ["column", "列 2:1", [["1", "第 1 列"], ["2", "第 2 列"], ["3", "第 3 列"]]],
];

gameRenderers.roulette = (ctl) => {
    oneShotPanel(ctl);
    let kind = "straight";
    let value = "17";

    ctl.rouletteBox = el("div", { class: "roulette-arena" }, rouletteDisc([...CASINO_RED], false));
    ctl.processArea.append(ctl.rouletteBox);
    ctl.stepHandlers = {
        spin: (c, step) => {
            c.rouletteBox.replaceChildren(rouletteDisc([...CASINO_RED], true, step.target),
                el("div", { class: "roulette-arrow", text: "▼" }));
        },
    };
    ctl.resetZones = () => ctl.rouletteBox.replaceChildren(rouletteDisc([...CASINO_RED], false));
    ctl.renderFinal = (c, box, final) => {
        const { color, number } = final.details;
        box.append(el("div", { class: "roulette-ball-final" },
            el("span", { class: `roulette-ball ${color}`, text: String(number) })));
    };

    const choices = el("div", { class: "roulette-values" });
    const typeButtons = chipGroup(ROULETTE_TYPES.map(([val, label]) => ({ val, label: tr(label) })),
        (selected) => {
            if (kind === selected) return;
            kind = selected;
            const values = ROULETTE_TYPES.find(([type]) => type === kind)[2];
            value = values?.[0][0] ?? "17";
            renderValues(values);
        }, kind, "roulette-types");
    ctl.betOptions.append(typeButtons, choices);
    renderValues(null);
    setPlayButton(ctl, tr("转轮"), () => ({ kind, value }));

    function renderValues(values) {
        const options = values ? values.map(([val, label]) => ({ val, label: tr(label) })) :
            Array.from({ length: 37 }, (_, index) => ({
                val: String(index), label: String(index),
                cls: index === 0 ? "chip-green" : CASINO_RED.has(index) ? "chip-red" : "chip-black",
                style: `--number-column: ${index === 0 ? 1 : Math.floor((index - 1) / 3) + 2}; --number-row: ${index === 0 ? 1 : 3 - (index - 1) % 3}`,
            }));
        choices.replaceChildren(chipGroup(options, (selected) => { value = selected; }, value,
            values ? "roulette-outside" : "roulette-number-grid"));
    }
};

/* ============ 老虎机：三列滚动 -> 逐个停 -> 结果 ============ */
gameRenderers.slots = (ctl) => {
    oneShotPanel(ctl);

    // 过程区：3 列转轴
    ctl.reelCols = [0, 1, 2].map(() => el("div", { class: "slot-col" }));
    const frame = el("div", { class: "slot-frame" }, ...ctl.reelCols);
    ctl.processArea.innerHTML = "";
    ctl.processArea.append(frame);
    const idle = [["🍒", "🔔", "🍋"], ["🍀", "7", "💎"], ["🍉", "🍒", "BAR"]];
    const resetReels = () => ctl.reelCols.forEach((col, index) => slotReel(col, idle[index]));
    resetReels();

    ctl.stepHandlers = {
        reel: (c, d) => slotReel(c.reelCols[d.reel], d.symbols, true),
    };
    ctl.resetZones = resetReels;
    ctl.renderFinal = (c, box, final) => {
        const d = final.details;
        if (d.wins && d.wins.length) {
            // Lines 0–2 are rows, 3 and 4 are the two diagonals.
            for (const win of d.wins) {
                ctl.reelCols.forEach((col, i) => {
                    const row = win.line === 3 ? i : win.line === 4 ? 2 - i : win.line;
                    col.children[row].classList.add("winning-symbol");
                });
            }
            box.append(el("div", { class: "slot-wins", text: d.wins.map((w) => tr`${w.name} ${w.symbol}×3（+${w.multiplier}倍）`).join("，") }));
        }
    };

    setPlayButton(ctl, tr("转动"), () => ({}));
};

/* ============ 扑克·梭哈（默认单步结果，仍统一走 steps 流程） ============ */
gameRenderers.poker = (ctl) => {
    oneShotPanel(ctl);

    // 过程区：玩家 5 张 + 庄家 5 张，逐张亮出
    ctl.pokerPlayerZone = el("div", { class: "cards min-height" });
    ctl.pokerDealerZone = el("div", { class: "cards min-height" });
    ctl.processArea.innerHTML = "";
    ctl.processArea.append(
        el("div", { class: "hand-label", text: tr("玩家") }), ctl.pokerPlayerZone,
        el("div", { class: "hand-label", text: tr("庄家") }), ctl.pokerDealerZone);

    ctl.stepHandlers = {
        deal: (c, d) => dealCardInto(d.zone === "dealer" ? c.pokerDealerZone : c.pokerPlayerZone, d.card, d.hidden),
    };
    ctl.resetZones = () => { ctl.pokerPlayerZone.innerHTML = ""; ctl.pokerDealerZone.innerHTML = ""; };
    ctl.renderFinal = (c, box, final) => {
        const d = final.details;
        box.append(el("div", { class: "mini-row", text: tr("玩家：") + d.player_cards.join(" ") + `  ->  【${d.player_hand_name}】` }));
        box.append(el("div", { class: "mini-row", text: tr("庄家：") + d.dealer_cards.join(" ") + `  ->  【${d.dealer_hand_name}】` }));
    };

    setPlayButton(ctl, tr("发牌比大小"), () => ({}));
};


function mountSoloCardTable(ctl, panel, hands, renderState, sidePanel = null) {
    const labels = hands.map(([label]) => el("div", { class: "hand-label", text: label }));
    const table = el("div", { class: "game-stage multi-step-stage" }, ...hands.map(([, zone], index) =>
        el("div", { class: "solo-card-hand" }, labels[index], zone)));
    ctl.roundActions = el("fieldset", { class: "solo-round-actions" });
    const layout = sidePanel ? el("div", { class: "solo-card-layout" }, table, sidePanel) : table;
    panel.append(layout, ctl.roundActions, ctl.betArea);
    ctl.container.append(panel);
    restoreSoloGame(ctl, renderState);
    return labels;
}

async function restoreSoloGame(ctl, renderState) {
    ctl.dealBtn.disabled = true;
    try {
        const result = await ctl.Api.get(`/api/games/${ctl.game.id}/state`);
        if (result.active && result.data) renderState(result.data);
    } catch (error) {
        ctl.showToast(error.message || tr("操作失败"), "error");
    } finally {
        ctl.dealBtn.disabled = false;
    }
}

async function playSoloStep(ctl, operation, payload, renderState, prepare = null) {
    if (ctl.dealBtn.disabled) return;
    ctl.dealBtn.disabled = ctl.roundActions.disabled = true;
    try {
        const resp = await ctl.Api.post(`/api/games/${ctl.game.id}/${operation}`, payload);
        if (!resp.ok) { ctl.showToast(resp.error || tr("操作失败"), "error"); return; }
        ctl.refreshStats().catch(() => {});
        if (operation === "play") ctl.roundActions.replaceChildren();
        prepare?.();
        await playSteps(ctl, resp.steps);
        renderState(resp.data);
    } catch (error) {
        ctl.showToast(error.message || tr("操作失败"), "error");
    } finally {
        ctl.dealBtn.disabled = ctl.roundActions.disabled = false;
    }
}

/* ============ 二十一点：发牌动画 -> 要牌/停牌/双倍 -> 庄家翻牌 -> 结果 ============ */
gameRenderers.blackjack = (ctl) => {
    const panel = el("section", { class: "game-panel multi-step-panel" });
    const hint = buildBlackjackHint(ctl);
    ctl.betArea = el("div", { class: "game-control-tray" },
        el("div", { class: "bet-row" },
            el("label", { for: "solo-bet", text: tr("下注积分") }),
            ctl.bet = el("input", { id: "solo-bet", type: "number", value: "100", min: ctl.game.min_bet, step: "10" }),
            ctl.dealBtn = el("button", { class: "btn btn-warning", text: tr("发牌"), onClick: doDeal })));

    // 过程区：庄/闲两个牌区（元素只建一次，内容和暗牌由 renderState 维护）
    ctl.dealerZone = el("div", { class: "cards min-height" });
    ctl.playerZone = el("div", { class: "cards min-height" });
    const [dealerLabel, playerLabel] = mountSoloCardTable(ctl, panel,
        [[tr("庄家"), ctl.dealerZone], [tr("玩家"), ctl.playerZone]], renderState, hint.panel);

    // steps 处理器：发牌/要牌/翻庄家，逐个把牌亮出
    ctl.stepHandlers = {
        deal: (c, d) => dealCardInto(d.zone === "player" ? c.playerZone : c.dealerZone, d.card, d.hidden),
        reveal: (c, d) => revealFromBack(c.dealerZone, d.card),
    };

    async function doDeal() {
        const bet = parseInt(ctl.bet.value, 10);
        if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效下注金额"), "error"); return; }
        await playSoloStep(ctl, "play", { bet, options: {} }, renderState, () => {
            ctl.dealerZone.replaceChildren();
            ctl.playerZone.replaceChildren();
            dealerLabel.textContent = tr("庄家");
            playerLabel.textContent = tr("玩家");
        });
    }

    async function doAct(action) {
        await playSoloStep(ctl, "action", { action }, renderState, hint.clear);
    }

    function syncHand(zone, cards) {
        if (Array.from(zone.children).some((node, index) => node.textContent !== cards[index])) {
            zone.replaceChildren();
        }
        for (const card of cards.slice(zone.childElementCount)) {
            dealCardInto(zone, card, card === "?");
        }
    }

    function renderState(state) {
        ctl.betArea.hidden = !state.settled;
        syncHand(ctl.playerZone, state.player.cards);
        syncHand(ctl.dealerZone, state.settled ? state.dealer.cards : [state.dealer.cards[0], "?"]);
        const box = el("div", { class: "mt-2" });
        if (state.settled) {
            box.append(resultBanner(state));
        } else {
            const row = el("div", { class: "bj-controls" },
                el("button", { class: "btn btn-outline-light", text: tr("要牌 Hit"), onClick: () => doAct("hit") }),
                el("button", { class: "btn btn-outline-success", text: tr("停牌 Stand"), onClick: () => doAct("stand") }));
            if (state.can_double) {
                row.append(el("button", { class: "btn btn-outline-warning", text: tr`+${state.total_bet} 双倍 Double`, onClick: () => doAct("double") }));
            }
            box.append(row);
            if (state.events && state.events.length) box.append(el("div", { class: "bj-events", text: state.events.join(" · ") }));
        }
        dealerLabel.textContent = tr("庄家") + (state.settled ? tr`（${state.dealer.total} 点）` : tr("（第1张明牌）"));
        playerLabel.textContent = tr`玩家（${state.player.total} 点）`;
        ctl.roundActions.replaceChildren(box);
        hint.update(state);
    }
};

function buildBlackjackHint(ctl) {
    const output = el("div", { class: "blackjack-hint-output", "aria-live": "polite" });
    const panel = el("details", { class: "blackjack-hint", hidden: "" },
        el("summary", { text: tr("概率研究提示") }), output);
    const locale = document.documentElement.lang;
    const percent = new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1 });
    const points = new Intl.NumberFormat(locale, { maximumFractionDigits: 2, signDisplay: "exceptZero" });
    const actions = { hit: "要牌", stand: "停牌", double: "加倍" };
    let hand = null;
    let request = 0;

    function clear() {
        request++;
        hand = null;
        output.textContent = panel.open ? tr("牌局更新中…") : "";
    }

    function update(state) {
        clear();
        panel.hidden = state.settled || state.hint_access !== true;
        if (panel.hidden) {
            panel.open = false;
            output.replaceChildren();
            return;
        }
        hand = JSON.stringify([state.player.cards, state.dealer.cards[0], state.total_bet]);
        refresh();
    }

    async function refresh() {
        const id = ++request;
        output.replaceChildren();
        if (!panel.open || panel.hidden || !hand) return;
        output.textContent = tr("加载中……");
        const stillVisible = () => id === request && panel.open && !panel.hidden && panel.isConnected;
        try {
            const result = await ctl.Api.get("/api/games/blackjack/hint");
            if (!stillVisible()) return;
            if (result.code === 403) {
                clear();
                panel.open = false;
                panel.hidden = true;
                output.replaceChildren();
                return;
            }
            if (!result.ok) throw new Error(result.error);
            if (hand !== JSON.stringify([result.hand, result.dealer, result.bet])) {
                output.textContent = tr("牌局已更新，请查看最新回合。");
                return;
            }
            const columns = ["行动", "胜率", "平局率", "期望净收益（积分）"];
            output.replaceChildren(
                el("table", { class: "blackjack-hint-table" },
                    el("thead", {}, el("tr", {}, ...columns.map((name) => el("th", { scope: "col", text: tr(name) })))),
                    el("tbody", {}, ...result.rows.map((row) => el("tr", {},
                        el("th", { scope: "row", text: tr(actions[row.action]) }),
                        el("td", { text: percent.format(row.win_rate) }),
                        el("td", { text: percent.format(row.tie_rate) }),
                        el("td", { text: points.format(row.ev),
                            class: row.ev > 0 ? "text-success-emphasis" : row.ev < 0 ? "text-danger-emphasis" : "" }))))),
                el("p", { class: "blackjack-hint-note",
                    text: tr("仅用玩家手牌和庄家明牌估算。六副牌按有放回近似，要牌后按期望净收益最高的策略继续。") }));
        } catch (error) {
            if (!stillVisible()) return;
            output.replaceChildren(el("p", { class: "blackjack-hint-note", text: error.message || tr("操作失败") }),
                el("button", { type: "button", class: "btn btn-sm btn-outline-light", text: tr("重试概率估算"),
                    onClick: refresh }));
        }
    }

    panel.addEventListener("toggle", refresh);
    return { panel, clear, update };
}

/* ============ 电子梭哈：发牌 -> 点牌持牌 -> 换牌 -> 按牌型派彩 ============ */
gameRenderers.videopoker = (ctl) => {
    const panel = el("section", { class: "game-panel vp-panel" });
    const holds = new Set();
    const handLabel = el("h2", { id: "vp-hand-label", class: "vp-hand-label", text: tr("手牌"), "aria-live": "polite" });
    const wager = el("span", { class: "vp-wager", hidden: "" });
    const result = el("div", { class: "vp-result", role: "status" });
    const slots = Array.from({ length: 5 }, (_, index) => {
        const suit = el("span", { class: "vp-suit" });
        const face = el("span", { class: "vp-card-face", "aria-hidden": "true", hidden: "" }, suit);
        const badge = el("span", { class: "vp-hold-badge", "aria-hidden": "true", hidden: "", text: tr("已保留") });
        const button = el("button", { type: "button", class: "vp-card", disabled: "",
            "aria-label": tr`第 ${index + 1} 张牌`, "aria-pressed": "false", onClick: () => toggleHold(index) }, face, badge);
        return { button, face, suit, badge };
    });
    const rack = el("div", { class: "vp-cards", role: "group", "aria-labelledby": "vp-hand-label" },
        ...slots.map((slot) => slot.button));

    const holdCount = el("span", { class: "vp-hold-count", "aria-live": "polite" });
    const drawButton = el("button", { type: "button", class: "btn vp-primary", onClick: doDraw });
    ctl.roundActions = el("fieldset", { class: "vp-tray", hidden: "" }, holdCount, drawButton);
    ctl.bet = el("input", { id: "solo-bet", type: "number", value: "100", min: ctl.game.min_bet, step: "10" });
    ctl.dealBtn = el("button", { type: "button", class: "btn vp-primary", text: tr("发牌"), onClick: doDeal });
    ctl.betArea = el("div", { class: "vp-tray" },
        el("div", { class: "bet-row" }, el("label", { for: "solo-bet", text: tr("下注积分") }), ctl.bet), ctl.dealBtn);

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    ctl.stepDelays = { deal: reduceMotion ? 0 : 215, reveal: reduceMotion ? 0 : 340 };
    ctl.stepHandlers = {
        deal: (_ctl, data, step) => showCard(step.index, data.card, "vp-deal"),
        reveal: (_ctl, data) => showCard(data.index_in_hand, data.card, "vp-flip"),
    };

    panel.append(el("div", { class: "vp-screen" },
        el("header", { class: "vp-screen-header" }, handLabel, wager), rack),
        ctl.roundActions, ctl.betArea, result);
    ctl.container.append(panel);
    restoreSoloGame(ctl, renderState);

    async function doDeal() {
        const bet = parseInt(ctl.bet.value, 10);
        if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效下注金额"), "error"); return; }
        await playSoloStep(ctl, "play", { bet, options: {} }, renderState, () => {
            holds.clear();
            for (const [index, slot] of slots.entries()) {
                showCard(index, "");
                slot.button.disabled = true;
                paintHold(index);
            }
            wager.textContent = tr`下注 ${Num(bet)} 积分`;
            wager.hidden = false;
            handLabel.textContent = tr("正在发牌…");
            result.replaceChildren();
        });
    }

    async function doDraw() {
        const orderedHolds = [...holds].sort((a, b) => a - b);
        await playSoloStep(ctl, "action", { action: "draw", options: { holds: orderedHolds } }, renderState, () => {
            for (const slot of slots) slot.button.disabled = true;
            if (orderedHolds.length < slots.length) handLabel.textContent = tr("正在换牌…");
        });
    }

    function showCard(index, card, animation) {
        const slot = slots[index];
        if (slot.button.dataset.card === card) return;
        slot.button.dataset.card = card;
        slot.face.hidden = !card;
        slot.face.className = animation ? `vp-card-face ${animation}` : "vp-card-face";
        slot.face.dataset.rank = card.slice(0, -1);
        slot.face.dataset.suit = card.slice(-1);
        slot.suit.textContent = slot.face.dataset.suit;
        slot.button.classList.toggle("vp-card-red", /[♥♦]/.test(card));
        slot.button.setAttribute("aria-label", card || tr`第 ${index + 1} 张牌`);
    }

    function paintHold(index) {
        const { button, badge } = slots[index];
        const held = holds.has(index);
        button.setAttribute("aria-pressed", String(held));
        badge.hidden = !held;
    }

    function toggleHold(index) {
        if (ctl.dealBtn.disabled || slots[index].button.disabled) return;
        if (holds.has(index)) holds.delete(index);
        else holds.add(index);
        paintHold(index);
        updateDrawControls();
    }

    function updateDrawControls() {
        holdCount.textContent = tr`已保留 ${holds.size} / ${slots.length} 张`;
        const remaining = slots.length - holds.size;
        drawButton.textContent = remaining ? tr`换 ${remaining} 张牌` : tr("完成本局");
    }

    function renderState(state) {
        state.hand.cards.forEach((card, index) => showCard(index, card));
        for (const slot of slots) slot.button.disabled = !state.can_draw;
        ctl.betArea.hidden = !state.settled;
        ctl.roundActions.hidden = !state.can_draw;
        if (state.can_draw) {
            updateDrawControls();
            ctl.roundActions.replaceChildren(holdCount, drawButton);
        }
        handLabel.textContent = tr(state.can_draw ? "选择要保留的牌" : "最终手牌");
        wager.textContent = tr`下注 ${Num(state.total_bet)} 积分`;
        wager.hidden = false;
        result.replaceChildren(...(state.settled ? [resultBanner(state)] : []));
    }
};

/* ====== 德州扑克（对庄版）：底注+盲注开局 -> 三条街择机下注（4x/3x -> 2x -> 1x）-> 摊牌 ====== */
gameRenderers.holdem = (ctl) => {
    const panel = el("section", { class: "game-panel multi-step-panel" });
    const hints = buildHoldemHintPanel(ctl.Api);
    ctl.betArea = el("div", { class: "game-control-tray" },
        el("div", { class: "bet-row" },
            el("label", { for: "solo-bet", text: tr("底注") }),
            ctl.bet = el("input", { id: "solo-bet", type: "number", value: "100", min: ctl.game.min_bet, step: "10" }),
            el("label", { for: "solo-trips", text: tr("三条边注") }),
            ctl.trips = el("input", { id: "solo-trips", type: "number", value: "0", min: "0", step: "10", style: "max-width:110px" }),
            ctl.dealBtn = el("button", { class: "btn btn-warning ms-2", text: tr("发牌"), onClick: doDeal })),
        ctl.betHint = el("div", { class: "small text-secondary mt-1" }));

    updateHint();
    ctl.bet.addEventListener("input", updateHint);
    ctl.trips.addEventListener("input", updateHint);

    ctl.dealerZone = el("div", { class: "cards min-height holdem-dealer-cards" });
    ctl.boardZone = el("div", { class: "cards min-height holdem-board-cards" });
    ctl.playerZone = el("div", { class: "cards min-height holdem-player-cards" });
    const [dealerHeading, boardHeading, playerHeading] = mountSoloCardTable(ctl, panel,
        [[tr("庄家"), ctl.dealerZone], [tr("公共牌"), ctl.boardZone], [tr("你的底牌"), ctl.playerZone]], renderState, hints.panel);

    // Keep the five empty positions outside the zone that the deal animation updates.
    ctl.boardZone.after(el("div", { class: "empty-board cards", "aria-hidden": "true" },
        ...Array.from({ length: 5 }, () => el("span", { class: "poker-board-slot" }))));

    ctl.stepHandlers = {
        deal: (c, d) => {
            const zone = d.zone === "player" ? c.playerZone
                : d.zone === "board" ? c.boardZone : c.dealerZone;
            return dealCardInto(zone, d.card, d.hidden);
        },
    };

    // 开局就要扣 底注+盲注(+三条)，翻牌前下 4 倍的话总投入是 6 倍底注，先说清楚
    function updateHint() {
        const a = parseInt(ctl.bet.value, 10) || 0;
        const t = parseInt(ctl.trips.value, 10) || 0;
        ctl.betHint.textContent =
            tr`开局扣 ${a * 2 + t}（底注 ${a} + 盲注 ${a}${t ? tr` + 三条 ${t}` : ""}）` +
            tr` · 翻牌前下 4 倍则本局最多投入 ${a * 6 + t}`;
    }

    async function doDeal() {
        const bet = parseInt(ctl.bet.value, 10);
        const trips = parseInt(ctl.trips.value, 10) || 0;
        if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效底注金额"), "error"); return; }
        await playSoloStep(ctl, "play", { bet, options: { trips } }, renderState, () => {
            ctl.dealerZone.replaceChildren();
            ctl.boardZone.replaceChildren();
            ctl.playerZone.replaceChildren();
            dealerHeading.textContent = tr("庄家");
            boardHeading.textContent = tr("公共牌");
            playerHeading.textContent = tr("你的底牌");
        });
    }

    async function doAct(action, mult) {
        const options = action === "play" ? { mult } : {};
        await playSoloStep(ctl, "action", { action, options }, renderState, hints.waitForBoard);
    }

    const STAGE_TEXT = {
        preflop: tr("第 1 条街 · 翻牌前（还没有公共牌）"),
        flop: tr("第 2 条街 · 翻牌后（3 张公共牌）"),
        river: tr("第 3 条街 · 河牌后（5 张公共牌，最后机会）"),
    };

    function betAreas(state) {
        const bits = [tr`底注 ${state.ante}`, tr`盲注 ${state.blind}`];
        if (state.trips) bits.push(tr`三条 ${state.trips}`);
        if (state.play_bet) bits.push(tr`下注 ${state.play_bet}（${state.play_mult}×）`);
        return bits.join(" · ") + tr` ｜ 已投入 ${state.total_bet}`;
    }

    function renderState(state) {
        ctl.betArea.hidden = !state.settled;

        const bestSet = new Set(state.player.best || []);
        ctl.playerZone.innerHTML = "";
        state.player.cards.forEach((c) => {
            const elm = dealCardInto(ctl.playerZone, c, false);
            if (state.settled && bestSet.has(c)) elm.classList.add("in-best-hand");
        });
        ctl.boardZone.innerHTML = "";
        state.board.cards.forEach((c) => {
            const elm = dealCardInto(ctl.boardZone, c, false);
            if (state.settled && bestSet.has(c)) elm.classList.add("in-best-hand");
        });
        ctl.dealerZone.innerHTML = "";
        state.dealer.cards.forEach((c) => dealCardInto(ctl.dealerZone, c, !state.settled));

        const box = el("div", { class: "mt-2" });
        box.append(el("div", { class: "small text-secondary", text: betAreas(state) }));

        if (state.settled) {
            box.append(resultBanner(state));
            const bits = [];
            if (state.player.name) bits.push(tr`你：${state.player.name}`);
            if (state.dealer.name) bits.push(tr`庄家：${state.dealer.name}`);
            if (state.qualified === false) bits.push(tr("庄家不合格（底注退还）"));
            if (state.blind_label) bits.push(tr`盲注：${state.blind_label}`);
            if (state.trips_label) bits.push(tr`三条：${state.trips_label}`);
            if (bits.length) box.append(el("div", { class: "small text-secondary mt-1", text: bits.join(" · ") }));
        } else {
            box.append(el("div", { class: "hand-label mt-2", text: STAGE_TEXT[state.stage] || "" }));
            const row = el("div", { class: "bj-controls" });
            (state.bet_options || []).forEach((opt, i) => {
                row.append(el("button", {
                    class: i === 0 ? "btn btn-warning" : "btn btn-outline-warning",
                    text: tr`${opt.mult}× 下注（+${opt.amount}）`,
                    onClick: () => doAct("play", opt.mult),
                }));
            });
            if (state.can_check) {
                row.append(el("button", { class: "btn btn-outline-light", text: tr("过牌 Check"), onClick: () => doAct("check") }));
            }
            if (state.can_fold) {
                row.append(el("button", { class: "btn btn-outline-danger", text: tr("弃牌 Fold"), onClick: () => doAct("fold") }));
            }
            box.append(row);
            if (state.events && state.events.length) {
                box.append(el("div", { class: "bj-events", text: state.events.join(" · ") }));
            }
        }

        const dealerLabel = state.dealer.name
            ? tr`庄家（${state.dealer.name}）`
            : (state.settled ? tr("庄家（未摊牌）") : tr("庄家（暗牌）"));
        const n = state.board.cards.length;
        const boardLabel = n === 0 ? tr("公共牌（翻牌前还没发）")
            : n === 3 ? tr("公共牌 · 翻牌（3 张）") : tr("公共牌（5 张）");

        dealerHeading.textContent = dealerLabel;
        boardHeading.textContent = boardLabel;
        playerHeading.textContent = tr("你的底牌") + (state.player.name ? `（${state.player.name}）` : "");
        ctl.roundActions.replaceChildren(box);
        hints.update(state.player.cards, state.board.cards, state.hint_access === true && !state.settled);
    }

};
