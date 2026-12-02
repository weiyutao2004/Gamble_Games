/* ============================================================
   table.js —— 多人牌桌（同桌下注）前端 v1
   ------------------------------------------------------------
   与 games.js 的单人面板并列：
   - 菜单里的「多人牌桌」入口 -> switchTable(tid)
   - 进入后每 TABLE_POLL_MS 轮询 GET /api/tables/<tid>：
       阶段（下注中 / 开牌中 / 结算中）+ 倒计时 + 座位表 + 我的注
       + 开牌步骤（steps）+ 各家结算（results）+ 历史轮次
   - 开牌阶段用 games.js 的 playSteps 本地播动画：服务端只发一份 steps，
     各客户端几乎同时开播，因此全桌"看到同一局"。
   - 下注窗口内可下注 / 改注 / 撤注；封盘后按钮自动置灰（服务端也会兜底拒绝）。

   新增一张可同桌游戏 = 后端实现公共局钩子（table_ready=True）
   + 这里补一个 tableRenderers[gid]（init 建牌面区 / paint 静态画牌面 /
     caption 一行文字 / stepHandlers 播放步骤动画）。
   ============================================================ */
console.log("[casino] table.js v1 loaded");

const TABLE_POLL_MS = 800;      // 轮询间隔（局域网足够；不占 waitress 线程池）
const TABLE_TICK_MS = 100;      // 本地倒计时刷新（两次轮询之间平滑走秒）

let tableCtl = null;            // 当前牌桌面板控制器（null = 不在牌桌上）
let tablePollTimer = null;      // 轮询定时器
let tableTickTimer = null;      // 本地倒计时定时器
let tableAnimatedRound = -1;    // 已播过开牌动画的轮次（避免同一局重复播放）

/* ------------------------------------------------------------------
   进入 / 离开牌桌
------------------------------------------------------------------ */
function switchTable(tid) {
    const game = GAMES.find((g) => g.id === tid || g.variants?.some((v) => v.table_id === tid))
        || { id: tid, name: tid, min_bet: 10 };

    tableAnimatedRound = -1;
    tableCtl = buildTablePanel(game, tid);
    const renderer = tableRenderers[game.id];
    if (renderer) renderer.init(tableCtl);
    startTablePolling();
}

function stopTablePolling() {
    if (tablePollTimer) clearInterval(tablePollTimer);
    if (tableTickTimer) clearInterval(tableTickTimer);
    tablePollTimer = null;
    tableTickTimer = null;
    tableCtl = null;
}

async function leaveTable() {
    const ctl = tableCtl;
    if (!ctl) return;
    try {
        await ctl.Api.post(`/api/tables/${ctl.tid}/leave`);
    } catch (e) { /* 离桌请求失败不影响本地返回大厅 */ }
    if (tableCtl !== ctl) return;
    navigateView(null);
    showToast(tr("已离开牌桌（已下的注仍会在开牌时结算）"), "info");
}

/* ------------------------------------------------------------------
   面板骨架
------------------------------------------------------------------ */
function buildTablePanel(game, tid = game.id) {
    const container = document.getElementById("game-container");
    const ctl = { tid, gid: game.id, Api, showToast, revision: 0 };
    const badgeRound = el("span", { class: "badge text-bg-secondary", text: tr("第 0 局") });
    const badgeOnline = el("span", { class: "badge text-bg-info", text: tr("在线 0") });
    const phaseName = el("span", { class: "badge text-bg-warning", text: tr("连接中…") });
    const phaseCount = el("span", { class: "small text-secondary", text: "" });
    const phaseFill = el("div", { class: "phase-fill" });
    const phaseBar = el("div", { class: "table-phase" },
        el("div", { class: "table-phase-line" }, phaseName, phaseCount,
            el("div", { class: "table-phase-counts" }, badgeRound, badgeOnline)),
        el("div", { class: "phase-progress" }, phaseFill));

    // 下注区：押注项（后端 table_picks 下发，含赔率）+ 金额 + 操作按钮
    const pickLayout = game.id === "baccarat" ? " baccarat-picks" : game.id === "roulette" ? " roulette-public-picks" : "";
    const pickBox = el("div", { class: "chip-grid" + pickLayout, role: "group", "aria-label": tr("押注项") });
    const amount = el("input", {
        id: "table-bet-amount", type: "number", class: "form-control", value: "100",
        min: String(game.min_bet || 10), step: "10", style: "max-width:140px",
    });
    const btnBet = el("button", { class: "btn btn-warning btn-sm", text: tr("下注 / 改注"),
        onClick: () => placeTableBet() });
    const btnWithdraw = el("button", { class: "btn btn-outline-danger btn-sm", text: tr("撤回押注"),
        onClick: () => withdrawTableBet() });
    const mineBox = el("span", { class: "table-mine small text-secondary", text: tr("本轮未下注") });
    const betArea = el("div", { class: "game-control-tray table-bet" }, pickBox,
        el("div", { class: "bet-row" },
            el("label", { for: "table-bet-amount", text: tr("下注积分") }), amount, btnBet, btnWithdraw), mineBox);

    ctl.boardArea = el("div", { class: "game-stage table-board" });
    ctl.seatsArea = el("div", { class: "table-seats" });
    ctl.resultArea = el("div", { class: "game-result table-result", role: "status" });
    ctl.allResultsArea = el("div", { class: "table-all-results" });
    ctl.historyArea = el("div", { class: "table-history small text-secondary" });
    const tableDetails = gameDialog("table-records-title", tr("牌桌记录"), ctl.seatsArea, ctl.allResultsArea, ctl.historyArea);
    addGameTool(el("button", { type: "button", class: "dropdown-item", text: tr("牌桌记录"),
        onClick: () => openGameDialog(tableDetails) }));
    addGameTool(el("button", { type: "button", class: "dropdown-item", text: tr("离开牌桌"),
        onClick: leaveTable }));
    container.append(el("section", { class: "game-panel table-panel" },
        phaseBar, ctl.boardArea, ctl.resultArea, betArea, tableDetails));
    ctl.pickBox = pickBox;
    ctl.amount = amount;
    ctl.btnBet = btnBet;
    ctl.btnWithdraw = btnWithdraw;
    ctl.mineBox = mineBox;
    ctl.badgeRound = badgeRound;
    ctl.badgeOnline = badgeOnline;
    ctl.phaseName = phaseName;
    ctl.phaseCount = phaseCount;
    ctl.phaseFill = phaseFill;
    ctl.selected = null;              // 当前选中的押注项
    ctl.boardRound = -1;              // 牌面区当前画的是第几局
    return ctl;
}

/* ------------------------------------------------------------------
   轮询
------------------------------------------------------------------ */
function startTablePolling() {
    stopTablePollingKeepCtl();
    tablePollTimer = setInterval(pollTable, TABLE_POLL_MS);
    tableTickTimer = setInterval(tickCountdown, TABLE_TICK_MS);
    pollTable();
}

function stopTablePollingKeepCtl() {
    if (tablePollTimer) clearInterval(tablePollTimer);
    if (tableTickTimer) clearInterval(tableTickTimer);
    tablePollTimer = null;
    tableTickTimer = null;
}

async function pollTable() {
    const ctl = tableCtl;
    if (!ctl || ctl.busy || ctl.polling) return;
    ctl.polling = true;
    const revision = ctl.revision;
    try {
        const st = await ctl.Api.get(`/api/tables/${ctl.tid}`);
        if (tableCtl !== ctl || revision !== ctl.revision) return;
        if (!st.ok) {
            ctl.showToast(st.error || tr("牌桌不可用"), "error");
            stopTablePolling();
            return;
        }
        applyTableState(ctl, st);
    } catch (e) {
        // 网络抖动：保持倒计时继续走，下一轮再试（不打断观感）
    } finally {
        ctl.polling = false;
    }
}

function tickCountdown() {
    if (!tableCtl?.meta) return;
    tableCtl.localLeft = Math.max(0, tableCtl.localLeft - TABLE_TICK_MS / 1000);
    renderPhase(tableCtl);
}

/* ------------------------------------------------------------------
   状态落地
------------------------------------------------------------------ */
function applyTableState(ctl, st) {
    const t = st.table;
    ctl.meta = t;
    ctl.me = t.me;
    ctl.localLeft = t.seconds_left;
    ctl.localTotal = t.phase_seconds || 1;

    renderPhase(ctl);
    renderPicks(ctl, t);
    renderSeats(ctl, t);
    renderTableMine(ctl, t);
    renderHistory(ctl, t);

    ctl.badgeRound.textContent = tr`第 ${t.round_no} 局`;
    ctl.badgeOnline.textContent = tr`在线 ${t.online}`;

    // 开牌中：下发的 steps 全桌一致 —— 只在本端"第一次看到这一局"时播放动画
    if (t.phase === "dealing" && st.steps && st.steps.length) {
        maybeAnimateRound(ctl, st);
    } else if (t.board) {
        paintBoard(ctl, t.board);
    }

    if (t.phase === "payout") renderResults(ctl, st.results);
    else if (t.phase === "betting") {
        ctl.resultKey = null;
        ctl.resultArea.replaceChildren();
        ctl.allResultsArea.replaceChildren();
    }

    // 封盘 / 开牌 / 结算期间禁止操作（服务端同样会兜底拒绝）
    const open = t.phase === "betting" && !t.sealed;
    ctl.btnBet.disabled = !open;
    ctl.btnWithdraw.disabled = !open;
    ctl.amount.disabled = !open;
}

function renderPhase(ctl) {
    const t = ctl.meta;
    if (!t) return;
    const names = { betting: tr("下注中"), dealing: tr("开牌中"), payout: tr("结算中") };
    ctl.phaseName.textContent = names[t.phase] || t.phase;
    ctl.phaseName.className = "badge " + (t.phase === "betting" ? "text-bg-success"
        : t.phase === "dealing" ? "text-bg-warning" : "text-bg-info");
    ctl.phaseCount.textContent = t.phase === "betting"
        ? tr`剩余 ${ctl.localLeft.toFixed(1)}s（下注窗口）`
        : tr`${ctl.localLeft.toFixed(1)}s 后进入下一阶段`;
    const ratio = Math.max(0, Math.min(1, ctl.localLeft / (ctl.localTotal || 1)));
    ctl.phaseFill.style.width = (ratio * 100).toFixed(1) + "%";
}

function renderPicks(ctl, t) {
    const picks = t.picks || {};
    const keys = Object.keys(picks);
    // 选项集合变化时才重建（每 0.8s 重建会打断点击 / 丢失选中态）
    if (ctl.pickKeys === keys.join("|")) return;
    ctl.pickKeys = keys.join("|");
    ctl.pickBox.innerHTML = "";
    if (!keys.includes(ctl.selected)) ctl.selected = keys[0] || null;
    for (const key of keys) {
        const selected = ctl.selected === key;
        const chip = el("button", { type: "button",
            class: "chip" + (ctl.gid === "baccarat" ? ` baccarat-pick-${key}` : "") + (selected ? " selected" : ""),
            "aria-pressed": String(selected),
            text: picks[key],
            onClick: () => {
                ctl.selected = key;
                for (const candidate of ctl.pickBox.children) {
                    candidate.classList.toggle("selected", candidate === chip);
                    candidate.setAttribute("aria-pressed", String(candidate === chip));
                }
            },
        });
        ctl.pickBox.append(chip);
    }
}

function renderSeats(ctl, t) {
    ctl.seatsArea.innerHTML = "";
    const seats = t.seats || [];
    ctl.seatsArea.append(el("div", { class: "d-flex align-items-center gap-2 flex-wrap" },
        el("span", { class: "fw-semibold small", text: tr("座位表") }),
        el("span", { class: "small text-secondary",
            text: tr`${seats.filter((s) => s.online).length} 人在线 / 本轮共下注 ${t.total_bet} 积分` })));
    if (!seats.length) {
        ctl.seatsArea.append(el("div", { class: "small text-secondary mt-1",
            text: tr("牌桌暂无玩家：下注后就会出现在座位上（也可以先观战）。") }));
        return;
    }
    const grid = el("div", { class: "seat-grid mt-1" });
    for (const s of seats) {
        grid.append(el("div", { class: "seat" + (s.mine ? " seat-mine" : "") },
            el("span", { class: "seat-dot" + (s.online ? " online" : "") }),
            el("span", { class: "seat-name", text: s.username + (s.mine ? tr("（我）") : "") }),
            el("span", { class: "seat-bet", text: s.bet ? `${s.pick_name} · ${s.bet}` : tr("观战中") })));
    }
    ctl.seatsArea.append(grid);
}

function renderTableMine(ctl, t) {
    const mine = t.my_bet;
    if (mine) {
        ctl.mineBox.className = "table-mine small text-warning";
        ctl.mineBox.textContent = tr`我的注：${t.picks[mine.pick] || mine.pick} · ${mine.bet} 积分`;
    } else {
        ctl.mineBox.className = "table-mine small text-secondary";
        ctl.mineBox.textContent = t.phase === "betting" && !t.sealed ? tr("本轮未下注") : tr("本轮未下注（已封盘）");
    }
}

function renderHistory(ctl, t) {
    const rows = t.history || [];
    ctl.historyArea.innerHTML = "";
    if (!rows.length) return;
    ctl.historyArea.append(el("div", { class: "fw-semibold", text: tr("最近几局") }));
    for (const h of rows.slice(0, 6)) {
        ctl.historyArea.append(el("div", { class: "history-row",
            text: tr`第 ${h.round_no} 局：${h.summary}（${h.players} 人共 ${h.total_bet} 积分）` }));
    }
}

function renderResults(ctl, results) {
    const key = JSON.stringify(results);
    if (ctl.resultKey === key) return;
    ctl.resultKey = key;
    ctl.resultArea.replaceChildren();
    ctl.allResultsArea.replaceChildren();
    if (!results || !results.length) return;
    const mine = results.find((r) => r.username === ctl.me);
    if (mine) ctl.resultArea.append(resultBanner({ ...mine, net: mine.net, total_bet: mine.bet }));
    const box = el("div", { class: "mt-2" }, el("div", { class: "small fw-semibold", text: tr("本局各家输赢") }));
    for (const r of results) {
        const cls = r.net > 0 ? "text-success" : r.net < 0 ? "text-danger" : "text-secondary";
        box.append(el("div", { class: `small ${cls}`,
            text: tr`${r.username}：押 ${r.pick_name} ${r.bet} → 返还 ${r.amount}（净 ${r.net > 0 ? "+" : ""}${r.net}）` }));
    }
    ctl.allResultsArea.append(box);
}

/* ------------------------------------------------------------------
   公共牌面：动画版（开牌中）与静态版（进入牌桌时已结算）
------------------------------------------------------------------ */
function maybeAnimateRound(ctl, st) {
    // 同一局只播一次：轮询可能连续多次拿到同一局的开牌步骤
    // 返回值：动画 Promise（测试可 await）；同一局已播过则返回 null
    if (tableAnimatedRound === st.round_no) return null;
    tableAnimatedRound = st.round_no;
    return playRoundSteps(ctl, st.steps);
}

async function playRoundSteps(ctl, steps) {
    const renderer = tableRenderers[ctl.gid] || {};
    if (typeof ctl.resetZones === "function") ctl.resetZones();
    if (ctl.meta) ctl.boardRound = ctl.meta.round_no;
    await playSteps(ctl, steps);
    // steps 的最后一步带着本局公共结果（board）：播完动画立刻补上说明文字
    const last = [...steps].reverse().find((s) => s.type === "result");
    const board = last && last.data ? last.data.board : null;
    if (board && renderer.caption) renderer.caption(ctl, board);
}

function paintBoard(ctl, board) {
    const t = ctl.meta;
    if (!board || !t) return;
    const renderer = tableRenderers[ctl.gid] || {};
    if (ctl.boardRound === t.round_no) {                 // 同一局动画已画过：只补文字
        if (renderer.caption) renderer.caption(ctl, board);
        return;
    }
    ctl.boardRound = t.round_no;
    if (renderer.paint) renderer.paint(ctl, board);
}

/* ------------------------------------------------------------------
   下注 / 撤注
------------------------------------------------------------------ */
async function placeTableBet() {
    const ctl = tableCtl;
    if (!ctl) return;
    if (!ctl.selected) return showToast(tr("请先选择押注项"), "error");
    const bet = parseInt(ctl.amount.value, 10);
    if (!bet || bet <= 0) return showToast(tr("请输入有效的下注金额"), "error");
    await submitTableBet(ctl, "bet", { pick: ctl.selected, bet }, tr("下注失败"),
        () => showToast(tr`已下注 ${bet} 积分`, "success"));
}

async function withdrawTableBet() {
    const ctl = tableCtl;
    if (!ctl) return;
    await submitTableBet(ctl, "withdraw", {}, tr("撤注失败"),
        (resp) => showToast(tr`已撤回，退回 ${resp.refund} 积分`, "info"));
}

async function submitTableBet(ctl, command, payload, errorMessage, onSuccess) {
    if (ctl.busy) return;
    ctl.busy = true;
    ctl.revision++;
    ctl.btnBet.disabled = ctl.btnWithdraw.disabled = true;
    try {
        const resp = await ctl.Api.post(`/api/tables/${ctl.tid}/${command}`, payload);
        if (!resp.ok) throw new Error(resp.error || errorMessage);
        if (tableCtl === ctl) {
            applyTableState(ctl, resp);
            onSuccess(resp);
        }
        await refreshStats();
    } catch (error) {
        if (tableCtl === ctl) showToast(error.message || errorMessage, "error");
    } finally {
        ctl.busy = false;
        if (tableCtl === ctl) pollTable();
    }
}

/* ------------------------------------------------------------------
   各游戏的公共牌面渲染器（与后端 table_ready 的游戏一一对应）
   - init(ctl)      建牌面区 + stepHandlers（播放开牌动画）
   - paint(ctl, b)  静态画出牌面（进入牌桌时本局已经结算，不播动画）
   - caption(ctl,b) 一行结果说明
------------------------------------------------------------------ */
const tableRenderers = {};

/* ===== 百家乐：庄 / 闲 两个牌区 ===== */
tableRenderers.baccarat = {
    init(ctl) {
        ctl.bankerZone = el("div", { class: "cards min-height" });
        ctl.playerZone = el("div", { class: "cards min-height" });
        ctl.playerPoints = el("strong");
        ctl.bankerPoints = el("strong");
        ctl.summaryEl = el("div", { class: "table-summary small" });
        ctl.boardArea.append(el("div", { class: "baccarat-hands" },
            el("div", { class: "baccarat-hand baccarat-hand-player" },
                el("div", { class: "baccarat-hand-label" }, tr("闲家"), ctl.playerPoints), ctl.playerZone),
            el("div", { class: "baccarat-hand baccarat-hand-banker" },
                el("div", { class: "baccarat-hand-label" }, tr("庄家"), ctl.bankerPoints), ctl.bankerZone)),
            ctl.summaryEl);
        ctl.stepHandlers = {
            deal: (c, d) => dealCardInto(d.zone === "player" ? c.playerZone : c.bankerZone, d.card),
        };
        ctl.resetZones = () => {
            ctl.bankerZone.replaceChildren();
            ctl.playerZone.replaceChildren();
            ctl.bankerPoints.textContent = ctl.playerPoints.textContent = "";
            ctl.summaryEl.textContent = "";
            delete ctl.boardArea.dataset.winner;
        };
    },
    paint(ctl, b) {
        ctl.resetZones();
        for (const card of b.banker_cards) dealCardInto(ctl.bankerZone, card);
        for (const card of b.player_cards) dealCardInto(ctl.playerZone, card);
        this.caption(ctl, b);
    },
    caption(ctl, b) {
        ctl.playerPoints.textContent = tr`${b.player_total} 点`;
        ctl.bankerPoints.textContent = tr`${b.banker_total} 点`;
        ctl.boardArea.dataset.winner = b.winner;
        ctl.summaryEl.textContent = tr`【${b.winner_name}】胜`;
    },
};

/* ===== 骰宝：骰盅 + 三颗骰子 ===== */
tableRenderers.sicbo = {
    init(ctl) {
        ctl.diceCupEl = el("div", { class: "dice-cup-zone" });
        ctl.diceSlots = [0, 1, 2].map(() => el("div", { class: "die die-placeholder", text: "?" }));
        ctl.boardArea.innerHTML = "";
        ctl.boardArea.append(ctl.diceCupEl,
            el("div", { class: "dice-row" }, ...ctl.diceSlots),
            el("div", { class: "table-summary small text-warning mt-1" }));
        ctl.summaryEl = ctl.boardArea.querySelector(".table-summary");
        ctl.slotIdx = 0;
        ctl.stepHandlers = {
            shake: (c) => { c.diceCupEl.innerHTML = ""; c.diceCupEl.append(shakeCup()); },
            dice: (c, d) => { diceInto(c.diceSlots[c.slotIdx++ % 3], d.symbol); },
        };
        ctl.resetZones = () => {
            ctl.diceCupEl.innerHTML = "";
            ctl.slotIdx = 0;
            ctl.diceSlots.forEach((s) => { s.textContent = "?"; s.className = "die die-placeholder"; });
        };
    },
    paint(ctl, b) {
        ctl.resetZones();
        ctl.diceSlots.forEach((slot, i) => diceInto(slot, b.dice_symbols[i]));
        this.caption(ctl, b);
    },
    caption(ctl, b) {
        const tag = b.is_triple ? tr("三颗同点 · 全围！") : (b.total >= 11 ? tr("大") : tr("小"));
        ctl.summaryEl.textContent = tr`本局：${b.dice.join("-")} 合计 ${b.total} 点 · ${tag}`;
    },
};

/* ===== 轮盘：转盘 + 开奖球 ===== */
tableRenderers.roulette = {
    init(ctl) {
        ctl.rouletteBox = el("div", { class: "roulette-arena" }, rouletteDisc([...CASINO_RED], false));
        ctl.boardArea.innerHTML = "";
        ctl.boardArea.append(ctl.rouletteBox, el("div", { class: "table-summary small text-warning mt-1" }));
        ctl.summaryEl = ctl.boardArea.querySelector(".table-summary");
        ctl.stepHandlers = {
            spin: (c, step) => {
                c.rouletteBox.innerHTML = "";
                c.rouletteBox.append(rouletteDisc([...CASINO_RED], true, step.target));
                c.rouletteBox.append(el("div", { class: "roulette-arrow", text: "▼" }));
            },
        };
        ctl.resetZones = () => ctl.rouletteBox.replaceChildren(rouletteDisc([...CASINO_RED], false));
    },
    paint(ctl, b) {
        ctl.rouletteBox.replaceChildren(rouletteDisc([...CASINO_RED], false, b.number));
        this.caption(ctl, b);
    },
    caption(ctl, b) {
        ctl.rouletteBox.querySelectorAll(".roulette-ball-final").forEach((n) => n.remove());
        const colorName = b.color === "red" ? tr("红色") : b.color === "green" ? tr("绿色") : tr("黑色");
        ctl.rouletteBox.append(el("div", { class: "roulette-ball-final" },
            el("div", { class: `roulette-ball ${b.color}`, text: String(b.number) }),
            el("span", { class: "ms-2", text: `${colorName} ${b.number}` })));
        ctl.summaryEl.textContent = tr`本局开出：${colorName} ${b.number}`;
    },
};
