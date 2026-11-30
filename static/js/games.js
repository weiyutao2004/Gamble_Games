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
    spin: 1600,        // 轮盘转一圈
    reel: 700,         // 老虎机一列
    result: 450,
};

function stepDelay(type) {
    return STEP_DELAYS[type] || 700;
}

// 通用“游戏规则”按钮：点击打开 main.js 的 openRules 弹窗
function ruleButton(game) {
    return el("button", { class: "btn btn-outline-warning btn-sm", text: tr("📖 游戏规则"),
        onClick: () => openRules(game) });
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
    const bet = el("input", { type: "number", value: "100", min: ctl.game.min_bet, step: "10" });
    const processArea = el("div", { class: "process-area mt-3" });
    const resultArea = el("div", { class: "mt-3" });
    const spin = el("div", { class: "spin-overlay", style: "display:none" },
        el("div", { class: "spinner spinner-border" }));

    const panel = el("div", { class: "game-panel" },
        el("h3", { class: "game-title", text: `${emojiof(ctl.game.id)} ${ctl.game.name}` }),
        el("div", { class: "d-flex align-items-center justify-content-between gap-2 flex-wrap" },
            el("p", { class: "game-desc text-secondary mb-0", text: ctl.game.description }),
            ruleButton(ctl.game)),
        el("p", { class: "payout-list mb-0", text: tr("赔率：") + (ctl.game.payouts || []).map(([n, o]) => `${n} ${o}`).join(" · ") }),
        el("div", { class: "bet-row mt-2" },
            el("label", { class: "mb-0 me-2", text: tr("下注积分") }), bet),
    );
    panel.appendChild(processArea);
    panel.appendChild(resultArea);
    panel.appendChild(spin);

    ctl.resultArea = resultArea;
    ctl.processArea = processArea;
    ctl.bet = bet;
    ctl.showSpinner = (on) => { spin.style.display = on ? "block" : "none"; };
    ctl.container.append(panel);
    return panel;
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
        await sleep(stepDelay(s.type));
    }
}

/* ------------------------------------------------------------------
   核心：面板上"开始"按钮的统一处理 —— 下注 -> 播放 -> 结果
------------------------------------------------------------------ */
async function runGame(ctl, options, renderFinalOverride) {
    const bet = parseInt(ctl.bet.value, 10);
    if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效下注金额"), "error"); return; }

    ctl.showSpinner(true);
    // 清空过程区但保留渲染器预建的牌区/骰区/转盘等元素（避免脱离 DOM 导致动画不显示）
    if (typeof ctl.resetZones === "function") ctl.resetZones();
    else ctl.processArea.innerHTML = "";
    ctl.resultArea.innerHTML = "";

    const resp = await ctl.Api.post(`/api/games/${ctl.game.id}/play`, { bet, options });
    ctl.showSpinner(false);
    await ctl.refreshStats();
    if (!resp.ok) { ctl.showToast(resp.error || tr("对局失败"), "error"); return; }

    await playSteps(ctl, resp.steps);                 // 播放分步动画

    const final = resp.data;                          // 最终结算
    const renderFinal = renderFinalOverride || ctl.renderFinal;
    if (renderFinal) {
        const box = el("div", { class: "mt-2" });
        renderFinal(ctl, box, final);
        ctl.resultArea.append(box);
    }
    ctl.resultArea.append(resultBanner(final));
    return resp;
}

// 筹码选择组（复用）
function chipGroup(items, onPick, selectedVal) {
    const box = el("div", { class: "chip-grid" });
    for (const it of items) {
        const chip = el("div", {
            class: "chip" + (it.cls ? ` ${it.cls}` : "") + (selectedVal === it.val ? " selected" : ""),
            text: it.label,
            onClick: () => {
                box.querySelectorAll(".chip").forEach((c) => c.classList.remove("selected"));
                chip.classList.add("selected");
                onPick(it.val, it);
            },
        });
        box.append(chip);
    }
    return box;
}

const gameRenderers = {};

/* ============ 百家乐：闲1->庄1->闲2->庄2 ->(补牌)-> 结果 ============ */
gameRenderers.baccarat = (ctl) => {
    ctl.game = { ...ctl.game };
    const panel = oneShotPanel(ctl);
    const variants = ctl.game.variants;
    const commonRules = ctl.game.rules.slice(0, -1);
    const [payoutTitle, [, tieRule]] = ctl.game.rules.at(-1);
    let variant = variants.find((item) => item.id === ctl.variantId) || variants[0];
    let pick = "player";

    // 过程区：建立 庄/闲 两个牌区
    ctl.bankerZone = el("div", { class: "cards min-height" });
    ctl.playerZone = el("div", { class: "cards min-height" });
    ctl.processArea.innerHTML = "";
    ctl.processArea.append(
        el("div", { class: "hand-label", text: tr("庄家") }), ctl.bankerZone,
        el("div", { class: "hand-label", text: tr("闲家") }), ctl.playerZone);

    ctl.stepHandlers = {
        deal: (c, d) => dealCardInto(d.zone === "player" ? c.playerZone : c.bankerZone, d.card, d.hidden),
    };
    ctl.resetZones = () => { ctl.bankerZone.innerHTML = ""; ctl.playerZone.innerHTML = ""; };
    ctl.renderFinal = (c, box, final) => {
        const d = final.details;
        box.append(el("div", { class: "mini-row", text: tr`闲家 ${d.player_cards.join(" ")}  →  ${d.player_total} 点` }));
        box.append(el("div", { class: "mini-row", text: tr`庄家 ${d.banker_cards.join(" ")}  →  ${d.banker_total} 点` }));
    };

    const chips = el("div");
    const note = el("p", { class: "small text-secondary mb-2" });
    const select = el("select", { id: "baccarat-variant", class: "form-select form-select-sm w-auto", onChange: () => {
        variant = variants.find((item) => item.id === select.value);
        ctl.resetZones();
        ctl.resultArea.innerHTML = "";
        updateVariant();
    } }, ...variants.map((item) => el("option", { value: item.id, text: item.name })));
    select.value = variant.id;

    const deal = el("button", { class: "btn btn-warning", text: tr("🚀 开牌"), onClick: async () => {
        deal.disabled = select.disabled = true;
        try {
            await runGame(ctl, { pick, variant: variant.id });
        } finally {
            deal.disabled = select.disabled = false;
            ctl.showSpinner(false);
        }
    } });
    panel.insertBefore(el("div", { class: "mt-3" },
        el("div", { class: "d-flex align-items-center gap-2 flex-wrap mb-2" },
            el("label", { for: "baccarat-variant", text: tr("百家乐规则") }), select),
        note, chips,
        el("div", { class: "d-flex align-items-center gap-2 flex-wrap mt-2" }, deal,
            el("button", { class: "btn btn-sm btn-outline-info", text: tr("前往同规则的多人桌"),
                onClick: () => switchTable(variant.table_id) }))),
    ctl.processArea);
    updateVariant();

    function updateVariant() {
        ctl.game.payouts = variant.payouts;
        ctl.game.rules = [...commonRules, [payoutTitle, [variant.note, tieRule]]];
        panel.querySelector(".payout-list").textContent =
            tr("赔率：") + variant.payouts.map(([name, odds]) => `${name} ${odds}`).join(" · ");
        note.textContent = variant.note;
        const items = Object.entries(variant.picks).map(([val, label]) => ({ val, label }));
        chips.replaceChildren(chipGroup(items, (value) => { pick = value; }, pick));
    }
};

/* ============ 骰宝：摇盅 -> 三颗骰子逐个 -> 结果 ============ */
gameRenderers.sicbo = (ctl) => {
    const panel = oneShotPanel(ctl);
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

    panel.append(el("p", { class: "mb-1 small text-secondary", text: tr("押大/小/单/双，或任一全围") }));
    panel.append(chipGroup([
        { val: "big", label: tr("大 1:1") },
        { val: "small", label: tr("小 1:1") },
        { val: "odd", label: tr("单 1:1") },
        { val: "even", label: tr("双 1:1") },
        { val: "triple_any", label: tr("任一全围 24:1") },
    ], (v) => { sel = { kind: v, value: null }; }, "big"));
    panel.append(el("button", { class: "btn btn-warning mt-2", text: tr("🎲 摇骰子"), onClick: () => runGame(ctl, sel) }));
};


/* ============ 轮盘：转动(减速) -> 停在号码 -> 结果 ============ */
const CASINO_RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);

gameRenderers.roulette = (ctl) => {
    const panel = oneShotPanel(ctl);
    let kind = "straight", value = "17";

    // 过程区：转盘 + 球
    ctl.rouletteBox = el("div", { class: "roulette-arena" });
    ctl.processArea.innerHTML = "";
    ctl.processArea.append(ctl.rouletteBox);

    ctl.stepHandlers = {
        spin: (c, d) => {
            // 生成旋转圆盘，停摆在目标号位置
            c.rouletteBox.innerHTML = "";
            c.rouletteBox.append(rouletteDisc([...CASINO_RED]));
            c.rouletteBox.append(el("div", { class: "roulette-arrow", text: "▼" }));
        },
    };
    ctl.resetZones = () => { ctl.rouletteBox.innerHTML = ""; };
    ctl.renderFinal = (c, box, final) => {
        const d = final.details;
        box.append(el("div", { class: "roulette-ball-final" },
            el("div", { class: `roulette-ball ${d.color === "red" ? "red" : d.color === "green" ? "green" : "black"}`, text: String(d.number) }),
            el("span", { class: "ms-2", text: d.color === "red" ? tr("红色") : d.color === "green" ? tr("绿色") : tr("黑色") + " " + d.number })));
    };

    panel.append(el("p", { class: "mb-1 small text-secondary", text: tr("选择投注类型与目标") }));
    panel.append(chipGroup([
        { val: "straight", label: tr("单号 35:1") },
        { val: "color", label: tr("红/黑 1:1") },
        { val: "odd_even", label: tr("单/双 1:1") },
        { val: "low_high", label: tr("低/高 1:1") },
        { val: "dozen", label: tr("区域 2:1") },
        { val: "column", label: tr("列 2:1") },
    ], (v) => { kind = v; renderValue(); }, "straight"));

    const valueBox = el("div", { class: "mt-2" });
    panel.append(valueBox);

    function renderValue() {
        valueBox.innerHTML = "";
        if (kind === "straight") {
            const row = el("div", { class: "chip-grid" });
            for (let n = 0; n <= 36; n++) {
                row.append(el("span", {
                    class: "chip chip-" + (n === 0 ? "green" : CASINO_RED.has(n) ? "red" : "black")
                        + (String(value) === String(n) ? " selected" : ""),
                    text: n,
                    onClick: () => { value = String(n); renderValue(); },
                }));
            }
            valueBox.append(row);
        } else if (kind === "color") {
            valueBox.append(chipGroup([{ val: "red", label: tr("🔴 红"), cls: "chip-red" }, { val: "black", label: tr("⚫ 黑"), cls: "chip-black" }], (v) => { value = v; renderValue(); }, value));
        } else if (kind === "odd_even") {
            valueBox.append(chipGroup([{ val: "odd", label: tr("奇数") }, { val: "even", label: tr("偶数") }], (v) => { value = v; renderValue(); }, value));
        } else if (kind === "low_high") {
            valueBox.append(chipGroup([{ val: "low", label: tr("低 1-18") }, { val: "high", label: tr("高 19-36") }], (v) => { value = v; renderValue(); }, value));
        } else if (kind === "dozen") {
            valueBox.append(chipGroup([{ val: "1", label: "1-12" }, { val: "2", label: "13-24" }, { val: "3", label: "25-36" }], (v) => { value = v; renderValue(); }, value));
        } else if (kind === "column") {
            valueBox.append(chipGroup([{ val: "1", label: tr("第 1 列") }, { val: "2", label: tr("第 2 列") }, { val: "3", label: tr("第 3 列") }], (v) => { value = v; renderValue(); }, value));
        }
    }
    renderValue();

    panel.append(el("button", { class: "btn btn-warning mt-2", text: tr("🎡 转轮"), onClick: () => runGame(ctl, { kind, value }) }));
};

/* ============ 老虎机：三列滚动 -> 逐个停 -> 结果 ============ */
gameRenderers.slots = (ctl) => {
    const panel = oneShotPanel(ctl);

    // 过程区：3 列转轴
    ctl.reelCols = [0, 1, 2].map(() => el("div", { class: "slot-col" }));
    const frame = el("div", { class: "slot-frame" }, ...ctl.reelCols);
    ctl.processArea.innerHTML = "";
    ctl.processArea.append(frame);

    ctl.stepHandlers = {
        reel: (c, d) => slotReel(c.reelCols[d.reel], d.symbols, true),
    };
    ctl.resetZones = () => { ctl.reelCols.forEach((col) => (col.innerHTML = "")); };
    ctl.renderFinal = (c, box, final) => {
        const d = final.details;
        if (d.wins && d.wins.length) {
            box.append(el("div", { class: "slot-wins", text: d.wins.map((w) => tr`${w.name} ${w.symbol}×3（+${w.multiplier}倍）`).join("，") }));
        }
    };

    panel.append(el("button", { class: "btn btn-warning mt-2", text: tr("🎰 转动！"), onClick: () => runGame(ctl, {}) }));
};

/* ============ 扑克·梭哈（默认单步结果，仍统一走 steps 流程） ============ */
gameRenderers.poker = (ctl) => {
    const panel = oneShotPanel(ctl);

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

    panel.append(el("button", { class: "btn btn-warning mt-2", text: tr("🃏 发牌比大小"), onClick: () => runGame(ctl, {}) }));
};


/* ============ 二十一点：发牌动画 -> 要牌/停牌/双倍 -> 庄家翻牌 -> 结果 ============ */
gameRenderers.blackjack = (ctl) => {
    const panel = el("div", { class: "game-panel" },
        el("h3", { class: "game-title", text: `🂠 ${ctl.game.name}` }),
        el("div", { class: "d-flex align-items-center justify-content-between gap-2 flex-wrap" },
            el("p", { class: "game-desc text-secondary mb-0", text: ctl.game.description }),
            ruleButton(ctl.game)),
        el("p", { class: "payout-list mb-0", text: tr("赔率：") + (ctl.game.payouts || []).map(([n, o]) => `${n} ${o}`).join(" · ") }),
        el("div", { class: "bet-row mt-2" },
            el("label", { class: "mb-0 me-2", text: tr("下注积分") }),
            ctl.bet = el("input", { type: "number", value: "100", min: ctl.game.min_bet, step: "10" }),
            ctl.dealBtn = el("button", { class: "btn btn-warning", text: tr("🃏 发牌"), onClick: doDeal })));

    // 过程区：庄/闲两个牌区（元素只建一次，内容和暗牌由 renderState 维护）
    ctl.dealerZone = el("div", { class: "cards min-height" });
    ctl.playerZone = el("div", { class: "cards min-height" });
    ctl.tableBox = el("div", { class: "mt-2" });
    panel.append(ctl.tableBox);
    ctl.resultArea = ctl.tableBox;      // 复用框架的"结果区"语义
    ctl.container.append(panel);

    // steps 处理器：发牌/要牌/翻庄家，逐个把牌亮出
    ctl.stepHandlers = {
        deal: (c, d) => dealCardInto(d.zone === "player" ? c.playerZone : c.dealerZone, d.card, d.hidden),
    };

    async function request(url, body) {
        const resp = await ctl.Api.post(url, body);
        await ctl.refreshStats();
        if (!resp.ok) { ctl.showToast(resp.error || tr("操作失败"), "error"); return null; }
        return resp;
    }

    // 发牌（开始一局）
    async function doDeal() {
        const bet = parseInt(ctl.bet.value, 10);
        if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效下注金额"), "error"); return; }
        ctl.dealerZone.innerHTML = "";
        ctl.playerZone.innerHTML = "";
        ctl.tableBox.innerHTML = "";

        const resp = await request("/api/games/blackjack/play", { bet, options: {} });
        if (!resp) return;
        await playSteps(ctl, resp.steps);          // 播放"发两张玩家牌 + 庄家明牌"动画
        renderState(resp.data);
    }

    // 动作（hit / stand / double / 放弃）
    async function doAct(action, extraUrl, extraBody) {
        const resp = await request(extraUrl || "/api/games/blackjack/action", extraBody || { action });
        if (!resp) return;
        await playSteps(ctl, resp.steps);
        renderState(resp.data);
    }

    function renderState(state) {
        if (ctl.dealBtn) ctl.dealBtn.style.display = state.settled ? "inline-block" : "none";
        ctl.playerZone.innerHTML = "";
        state.player.cards.forEach((c) => dealCardInto(ctl.playerZone, c, false));
        ctl.dealerZone.innerHTML = "";
        if (state.settled) {
            state.dealer.cards.forEach((c) => dealCardInto(ctl.dealerZone, c, false));
        } else {
            state.dealer.cards.forEach((c, i) => dealCardInto(ctl.dealerZone, c, i > 0));
        }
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
        ctl.tableBox.innerHTML = "";
        ctl.tableBox.append(
            el("div", { class: "hand-label", text: tr("庄家") + (state.settled ? tr`（${state.dealer.total} 点）` : tr("（第1张明牌）")) }), ctl.dealerZone,
            el("div", { class: "hand-label", text: tr`玩家（${state.player.total} 点）` }), ctl.playerZone,
            box);
    }

    async function restoreActiveGame() {
        try {
            const r = await ctl.Api.get("/api/games/blackjack/state");
            if (r && r.active && r.data) {
                ctl.tableBox.innerHTML = "";
                renderState(r.data);
            }
        } catch (e) { }
    }
    restoreActiveGame();
};
/* ============ 电子梭哈：发牌 -> 点牌持牌 -> 换牌 -> 按牌型派彩 ============ */
gameRenderers.videopoker = (ctl) => {
    const panel = el("div", { class: "game-panel" },
        el("h3", { class: "game-title", text: `🎴 ${ctl.game.name}` }),
        el("div", { class: "d-flex align-items-center justify-content-between gap-2 flex-wrap" },
            el("p", { class: "game-desc text-secondary mb-0", text: ctl.game.description }),
            ruleButton(ctl.game)),
        el("p", { class: "payout-list mb-0", text: tr("赔率：") + (ctl.game.payouts || []).map(([n, o]) => `${n} ${o}`).join(" · ") }),
        el("div", { class: "bet-row mt-2" },
            el("label", { class: "mb-0 me-2", text: tr("下注积分") }),
            ctl.bet = el("input", { type: "number", value: "100", min: ctl.game.min_bet, step: "10" }),
            ctl.dealBtn = el("button", { class: "btn btn-warning", text: tr("🃏 发牌"), onClick: doDeal })));

    // 过程区：玩家 5 张牌（可点击持牌）
    ctl.playerZone = el("div", { class: "cards min-height" });
    ctl.tableBox = el("div", { class: "mt-2" });
    panel.append(ctl.tableBox);
    ctl.resultArea = ctl.tableBox;
    ctl.container.append(panel);

    let holds = new Set();

    ctl.stepHandlers = {
        deal: (c, d) => dealCardInto(c.playerZone, d.card, d.hidden),
    };

    async function request(url, body) {
        const resp = await ctl.Api.post(url, body);
        await ctl.refreshStats();
        if (!resp.ok) { ctl.showToast(resp.error || tr("操作失败"), "error"); return null; }
        return resp;
    }

    async function doDeal() {
        const bet = parseInt(ctl.bet.value, 10);
        if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效下注金额"), "error"); return; }
        holds = new Set();
        ctl.playerZone.innerHTML = "";
        ctl.tableBox.innerHTML = "";
        const resp = await request("/api/games/videopoker/play", { bet, options: {} });
        if (!resp) return;
        await playSteps(ctl, resp.steps);
        renderState(resp.data);
    }

    async function doDraw() {
        const resp = await request("/api/games/videopoker/action",
            { action: "draw", options: { holds: [...holds].sort() } });
        if (!resp) return;
        await playSteps(ctl, resp.steps);
        renderState(resp.data);
    }

    function toggleHold(i, cardEl) {
        if (holds.has(i)) {
            holds.delete(i);
            cardEl.classList.remove("held");
            const badge = cardEl.querySelector(".vp-hold-badge");
            if (badge) badge.remove();
        } else {
            holds.add(i);
            cardEl.classList.add("held");
            cardEl.appendChild(el("span", { class: "vp-hold-badge", text: tr("持") }));
        }
    }

    function renderState(state) {
        if (ctl.dealBtn) ctl.dealBtn.style.display = state.settled ? "inline-block" : "none";
        ctl.playerZone.innerHTML = "";
        state.hand.cards.forEach((c, i) => {
            const elm = dealCardInto(ctl.playerZone, c, false);
            if (state.can_draw) {
                elm.classList.add("holdable");
                elm.addEventListener("click", () => toggleHold(i, elm));
                if (holds.has(i)) {
                    elm.classList.add("held");
                    elm.appendChild(el("span", { class: "vp-hold-badge", text: tr("持") }));
                }
            }
        });
        const box = el("div", { class: "mt-2" });
        if (state.settled) {
            box.append(resultBanner(state));
            box.append(el("div", { class: "small text-secondary mt-1",
                text: tr`最终牌型：${state.hand?.name || "--"}${state.multiplier ? `（+${state.multiplier}:1）` : ""}` }));
        } else {
            const row = el("div", { class: "bj-controls" },
                el("button", { class: "btn btn-outline-light", text: tr("🔄 换牌（重发未保留的牌）"), onClick: doDraw }));
            box.append(row);
            if (state.events && state.events.length) box.append(el("div", { class: "bj-events", text: state.events.join(" · ") }));
        }
        ctl.tableBox.innerHTML = "";
        ctl.tableBox.append(
            el("div", { class: "hand-label", text: state.can_draw ? tr("点击要保留的牌（金色高亮），然后换牌") : (state.settled ? tr("最终手牌") : tr("手牌")) }),
            ctl.playerZone,
            box);
    }

    async function restoreActiveGame() {
        try {
            const r = await ctl.Api.get("/api/games/videopoker/state");
            if (r && r.active && r.data) {
                ctl.tableBox.innerHTML = "";
                renderState(r.data);
            }
        } catch (e) { }
    }
    restoreActiveGame();
};

/* ====== 德州扑克（对庄版）：底注+盲注开局 -> 三条街择机下注（4x/3x -> 2x -> 1x）-> 摊牌 ====== */
gameRenderers.holdem = (ctl) => {
    const panel = el("div", { class: "game-panel" },
        el("h3", { class: "game-title", text: `♠ ${ctl.game.name}` }),
        el("div", { class: "d-flex align-items-center justify-content-between gap-2 flex-wrap" },
            el("p", { class: "game-desc text-secondary mb-0", text: ctl.game.description }),
            ruleButton(ctl.game)),
        el("p", { class: "payout-list mb-0", text: tr("赔率：") + (ctl.game.payouts || []).map(([n, o]) => `${n} ${o}`).join(" · ") }),
        el("div", { class: "bet-row mt-2" },
            el("label", { class: "mb-0 me-2", text: tr("底注") }),
            ctl.bet = el("input", { type: "number", value: "100", min: ctl.game.min_bet, step: "10" }),
            el("label", { class: "mb-0 ms-3 me-2", text: tr("三条边注") }),
            ctl.trips = el("input", { type: "number", value: "0", min: "0", step: "10", style: "max-width:110px" }),
            ctl.dealBtn = el("button", { class: "btn btn-warning ms-2", text: tr("🃏 发牌"), onClick: doDeal })),
        ctl.betHint = el("div", { class: "small text-secondary mt-1" }));

    updateHint();
    ctl.bet.addEventListener("input", updateHint);
    ctl.trips.addEventListener("input", updateHint);

    ctl.dealerZone = el("div", { class: "cards min-height" });
    ctl.boardZone = el("div", { class: "cards min-height" });
    ctl.playerZone = el("div", { class: "cards min-height" });
    ctl.tableBox = el("div", { class: "mt-2" });
    panel.append(ctl.tableBox);
    ctl.resultArea = ctl.tableBox;
    ctl.container.append(panel);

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

    async function request(url, body) {
        const resp = await ctl.Api.post(url, body);
        await ctl.refreshStats();
        if (!resp.ok) { ctl.showToast(resp.error || tr("操作失败"), "error"); return null; }
        return resp;
    }

    async function doDeal() {
        const bet = parseInt(ctl.bet.value, 10);
        const trips = parseInt(ctl.trips.value, 10) || 0;
        if (!bet || bet <= 0) { ctl.showToast(tr("请输入有效底注金额"), "error"); return; }
        ctl.dealerZone.innerHTML = "";
        ctl.boardZone.innerHTML = "";
        ctl.playerZone.innerHTML = "";
        ctl.tableBox.innerHTML = "";
        const resp = await request("/api/games/holdem/play", { bet, options: { trips } });
        if (!resp) return;
        await playSteps(ctl, resp.steps);
        renderState(resp.data);
    }

    async function doAct(action, mult) {
        const options = action === "play" ? { mult } : {};
        const resp = await request("/api/games/holdem/action", { action, options });
        if (!resp) return;
        await playSteps(ctl, resp.steps);
        renderState(resp.data);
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
        if (ctl.dealBtn) ctl.dealBtn.style.display = state.settled ? "inline-block" : "none";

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
            if (state.can_check) {
                box.append(el("div", { class: "small text-secondary mt-1",
                    text: tr("过牌不花钱，但下一条街的下注倍数会变小——手牌够强就该早下重注。") }));
            }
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

        ctl.tableBox.innerHTML = "";
        ctl.tableBox.append(
            el("div", { class: "hand-label", text: dealerLabel }), ctl.dealerZone,
            el("div", { class: "hand-label", text: boardLabel }), ctl.boardZone,
            el("div", { class: "hand-label", text: tr("你的底牌") + (state.player.name ? `（${state.player.name}）` : "") }), ctl.playerZone,
            box);
    }

    async function restoreActiveGame() {
        try {
            const r = await ctl.Api.get("/api/games/holdem/state");
            if (r && r.active && r.data) {
                ctl.tableBox.innerHTML = "";
                renderState(r.data);
            }
        } catch (e) { }
    }
    restoreActiveGame();
};
