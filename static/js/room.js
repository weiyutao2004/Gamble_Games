/* 德州扑克多人对战与人机练习桌 */
const ROOM_POLL_MS = 800;
const ROOM_TICK_MS = 100;
// Clockwise, starting at the player's position. Each size is balanced left to right.
const ROOM_SEAT_LAYOUTS = [
    ["south"],
    ["south", "north"],
    ["south", "northwest", "northeast"],
    ["south", "west", "north", "east"],
    ["south", "southwest", "northwest", "northeast", "southeast"],
    ["south", "southwest", "northwest", "north", "northeast", "southeast"],
];

let roomCtl = null;
let roomPollTimer = null;
let roomTickTimer = null;

function openPokerRoom(practice = false) {
    roomCtl = buildRoomPanel(practice);
    startRoomPolling();
}

function stopRoomPolling() {
    if (roomPollTimer) clearInterval(roomPollTimer);
    if (roomTickTimer) clearInterval(roomTickTimer);
    roomPollTimer = null;
    roomTickTimer = null;
    if (roomCtl?.replayDialog?.open) roomCtl.replayDialog.close();
    roomCtl = null;
}

async function leavePokerRoom() {
    const ctl = roomCtl;
    if (!ctl?.meta || ctl.busy) return;
    if (ctl.practice) {
        const cash = ctl.meta.mode === "cash";
        const st = await submitRoomRequest(ctl, "close");
        if (cash && st && roomCtl === ctl) {
            ctl.showToast(tr`已兑现 ${formatRoomChips(st.refunded)} 积分`, "info");
        }
        return;
    }
    if (ctl.meta.me.seated) {
        const st = await submitRoomRequest(ctl, "leave");
        if (!st || roomCtl !== ctl) return;
        ctl.showToast(st.room.me.leaving ? tr("已申请离座，本手结束后兑现筹码") : tr("已离座"), "info");
    }
    navigateView(null);
}

function buildRoomFelt() {
    const phaseName = el("div", { class: "poker-stage", text: tr("连接中") });
    const turnLabel = el("div", { class: "poker-turn", role: "status" });
    const callChips = el("strong");
    const callAmount = el("div", { class: "poker-call-amount", hidden: "" },
        el("span", { text: tr("还需跟注") }), callChips);
    const latestMove = el("div", { class: "poker-latest-move", role: "status" });
    const winnerBoard = el("div", { class: "poker-winner-board", role: "status", hidden: "" });
    const phaseCount = el("span", { class: "poker-turn-time", "aria-label": tr("剩余秒数") });
    const phaseFill = el("div", { class: "poker-clock-fill" });
    const clock = el("div", { class: "poker-clock", "aria-hidden": "true" }, phaseFill);
    const seatNodes = ROOM_SEAT_LAYOUTS.at(-1).map(() => el("div", { class: "poker-seat" }));
    const seatAmounts = seatNodes.map(() => el("strong"));
    const seatTotals = seatAmounts.map((amount) => el("div", { class: "poker-seat-total", hidden: "" },
        el("span", { class: "poker-chip-icon", "aria-hidden": "true" }),
        el("span", { class: "poker-total-label", text: tr("本手投入") }), amount));
    const seatSlots = seatNodes.map((node, i) =>
        el("div", { class: "poker-seat-slot", hidden: "" }, node, seatTotals[i]));
    const boardSlots = Array.from({ length: 5 }, () => el("div", { class: "poker-board-slot" }));
    const boardZone = el("div", { class: "poker-community-cards", role: "group", "aria-label": tr("公共牌") }, ...boardSlots);
    const potBox = el("strong", { class: "poker-pot-value", text: "0" });
    const feltCenter = el("div", { class: "poker-center" },
        phaseName, el("div", { class: "poker-turn-row" }, turnLabel, phaseCount), clock,
        el("div", { class: "poker-moves" }, callAmount, latestMove),
        winnerBoard, boardZone, el("div", { class: "poker-pot" }, el("span", { text: tr("底池") }), potBox));
    const payoutLayer = el("div", { class: "poker-payout-layer", "aria-hidden": "true" });
    const seatsArea = el("div", { class: "poker-table", "data-seats": "1", role: "group", "aria-label": tr("牌桌") },
        ...seatSlots, feltCenter, payoutLayer);

    return { seatsArea, seatNodes, seatSlots, seatTotals, seatAmounts, boardSlots, potBox,
        phaseName, turnLabel, latestMove, winnerBoard, phaseCount, phaseFill, clock, callAmount, callChips, payoutLayer };
}

function buildRoomPanel(practice = false) {
    const container = document.getElementById("game-container");
    const ctl = { rid: "holdem", Api, showToast, revision: 0, practice };
    const metaLine = el("p", { class: "poker-room-meta", text: tr("正在连接牌桌…") });
    const btnLeave = el("button", { class: "dropdown-item", type: "button", text: tr("离开牌桌"), onClick: leavePokerRoom });
    btnLeave.disabled = true;

    const felt = buildRoomFelt();
    const { seatsArea } = felt;

    const mineZone = el("div", { class: "cards poker-hole", "aria-label": tr("我的底牌") });
    const mineInfo = el("div", { class: "poker-own-meta" });
    const actionHint = el("div", { class: "poker-action-hint" });
    const btnFold = roomButton(tr("弃牌"), "btn-outline-light", () => roomAct("fold"));
    const btnCheck = roomButton(tr("过牌"), "poker-primary", () => roomAct("check"));
    const btnCall = roomButton(tr("跟注"), "poker-primary", () => roomAct("call"));
    const amount = el("input", { id: "poker-raise-amount", class: "form-control", type: "number", step: 1,
        inputmode: "numeric", "aria-describedby": "poker-raise-hint", onInput: () => renderActions(ctl, ctl.meta) });
    const raiseSlider = el("input", { type: "range", class: "poker-raise-slider", step: 1,
        "aria-label": tr("加注金额滑条"), "aria-describedby": "poker-raise-hint",
        onInput: (event) => {
            amount.value = event.target.value;
            renderActions(ctl, ctl.meta);
        } });
    const btnRaise = roomButton(tr("加注"), "btn-outline-warning", () => roomAct("raise", Number(amount.value)));
    const raiseLabel = el("label", { for: "poker-raise-amount", text: tr("加注到") });
    const btnAllin = roomButton(tr("全下"), "btn-outline-danger", () => roomAct("allin"));
    const raiseHint = el("div", { id: "poker-raise-hint", class: "poker-raise-hint" });
    const raiseControls = el("div", { class: "poker-raise" }, raiseSlider,
        el("div", { class: "poker-raise-fields" }, raiseLabel, amount), raiseHint);
    const actionBar = el("div", { class: "poker-controls" },
        el("div", { class: "poker-hand" },
            el("div", { class: "poker-hand-label", text: tr("我的底牌") }), mineZone, mineInfo),
        el("div", { class: "poker-action-panel" },
            actionHint,
            el("div", { class: "poker-quick-actions" }, btnFold, btnCheck, btnCall, btnRaise, btnAllin),
            raiseControls));

    const buyinInput = el("input", { id: "poker-buyin", class: "form-control", type: "number", step: 1 });
    const btnSit = roomButton(tr("买入入座"), "poker-primary", () => roomSit(buyinInput.value));
    const buyinNote = el("div", { class: "poker-own-meta" });
    const buyinBox = el("div", { class: "poker-buy-in" },
        el("div", {}, el("label", { for: "poker-buyin", text: tr("买入积分") }), buyinNote),
        el("div", { class: "poker-buy-in-fields" }, buyinInput, btnSit));
    actionBar.style.display = "none";
    buyinBox.style.display = "none";

    const resultArea = el("div", { class: "poker-result" });
    const logArea = el("div", { class: "poker-record-lines" });
    const historyArea = el("div", { class: "poker-record-lines" });
    const records = el("div", { class: "poker-records" },
        el("details", {}, el("summary", { text: tr("行动记录") }), logArea),
        el("details", { open: "" }, el("summary", { text: tr("最近手牌") }), historyArea));
    const roomDetails = gameDialog("poker-records-title", tr("牌桌记录"), records, resultArea);
    const recordsButton = roomButton(tr("牌桌记录"), "dropdown-item", () => openGameDialog(roomDetails));
    addGameTool(recordsButton);
    addGameTool(btnLeave);
    const roomHeader = el("header", { class: "poker-room-header" }, metaLine);
    const hintPanel = practice ? el("div", { class: "poker-live-equity", "aria-live": "polite" }) : null;
    const hints = buildHoldemHintPanel(Api, hintPanel, () => {
        ctl.hintAccess = false;
        if (ctl.practice) clearPracticeHint(ctl);
    });
    const tableLayout = el("div", { class: "holdem-table-layout" }, seatsArea, hints.panel);
    const panel = el("section", { class: "game-panel poker-room" },
        roomHeader, tableLayout, buyinBox, actionBar, roomDetails);
    container.append(panel);
    Object.assign(ctl, felt, {
        metaLine, roomHeader, tableLayout, hints, hintPanel, btnLeave, mineZone, mineInfo, actionHint, raiseSlider, raiseControls,
        buyinBox, buyinInput, buyinNote, btnSit, actionBar, btnFold, btnCheck,
        btnCall, btnRaise, btnAllin, amount, raiseLabel, raiseHint, resultArea, logArea, historyArea, seatsArea, roomDetails, recordsButton,
    });
    if (practice) buildPracticeControls(ctl, panel);
    return ctl;
}

function roomButton(text, style, onClick) {
    return el("button", { class: `btn ${style}`, type: "button", text, onClick });
}

function startRoomPolling() {
    pollRoom();
    roomPollTimer = setInterval(pollRoom, ROOM_POLL_MS);
    roomTickTimer = setInterval(tickRoomCountdown, ROOM_TICK_MS);
}

function roomEndpoint(ctl) {
    return ctl.practice ? "/api/practice/holdem" : `/api/rooms/${ctl.rid}`;
}

const PRACTICE_MODES = {
    practice: ["自由练习", "每席 100 个大盲，使用独立练习筹码。"],
    cash: ["积分对局", "买入 100 个大盲。结束时返还未投入和无人跟注的筹码，已结算的盈亏计入积分。"],
    ranked: ["排名赛", "免费参赛，淘汰后无法补筹码，每五手提升盲注。第一名 10,000 积分，第二名 5,000 积分。"],
};

function buildPracticeControls(ctl, panel) {
    const modeNote = el("p", { class: "text-secondary mt-2 mb-0" });
    const mode = el("select", { class: "form-select", onChange: () => {
        ctl.practiceSwitchError.textContent = "";
        ctl.syncPracticeOptions();
    } }, ...Object.entries(PRACTICE_MODES).map(([value, [name]]) => el("option", { value, text: tr(name) })));
    const botCount = el("select", { class: "form-select form-select-sm" },
        ...[3, 4, 5].map((count) => el("option", { value: count, text: String(count) })));
    ctl.practiceSwitchError = el("p", { class: "text-danger-emphasis mt-2 mb-0 poker-switch-error", role: "alert" });
    const exitNote = el("p", { class: "small text-warning-emphasis mt-2 mb-0", hidden: "" });
    ctl.practiceStart = roomButton(tr("开练习桌"), "poker-primary", async () => {
        if (ctl.meta && ctl.meta.mode !== "practice") {
            await leavePokerRoom();
            return;
        }
        const st = await submitRoomRequest(ctl, ctl.meta ? "switch" : "start",
            { bots: Number(botCount.value), mode: mode.value });
        if (st && ctl.practiceModeDialog.open) ctl.practiceModeDialog.close();
    });
    ctl.practiceNext = roomButton(tr("开始下一手"), "poker-primary", () => submitRoomRequest(ctl, "next"));
    ctl.practiceNote = el("p", { class: "small text-secondary mb-0" });
    ctl.standingsRows = el("ol", { class: "poker-standings-list" });
    ctl.standings = el("details", { class: "poker-standings" },
        el("summary", { text: tr("排名与筹码") }), ctl.standingsRows);
    ctl.practiceBuyin = el("p", { class: "small mt-2 mb-0", hidden: "" });
    ctl.practiceSetup = el("div", { class: "poker-practice-setup" },
        el("div", { class: "d-flex flex-wrap align-items-end gap-2" },
            el("label", {}, el("span", { text: tr("对局模式") }), mode),
            el("label", { class: "small" }, el("span", { text: tr("电脑玩家数") }), botCount),
            ctl.practiceStart), modeNote, ctl.practiceBuyin, exitNote, ctl.practiceSwitchError);
    ctl.practiceSetupHome = el("div", { class: "poker-practice-home" }, ctl.practiceSetup);
    ctl.practiceModalBody = el("div");
    ctl.practiceModeDialog = gameDialog("poker-practice-modes-title", tr("切换练习模式"), ctl.practiceModalBody);
    ctl.practiceChange = roomButton(tr("切换练习模式"), "btn-sm btn-outline-light", () => {
        mode.value = ctl.meta.mode;
        botCount.value = String(ctl.meta.max_seats - 1);
        ctl.practiceSwitchError.textContent = "";
        ctl.syncPracticeOptions();
        ctl.practiceModeDialog.showModal();
    });

    ctl.syncPracticeOptions = () => {
        const current = ctl.meta?.mode;
        const notes = {
            practice: "切换将结束当前自由练习并开启新的牌桌。",
            cash: "先兑现当前牌桌可退筹码，再开启所选模式。",
            ranked: "退出会结束当前排名赛，随后可开启所选模式。",
        };
        modeNote.textContent = tr(PRACTICE_MODES[mode.value][1]);
        ctl.practiceBuyin.hidden = mode.value !== "cash";
        exitNote.hidden = !current || current === mode.value;
        if (!exitNote.hidden) exitNote.textContent = tr(notes[current]);
        ctl.practiceStart.textContent = tr(
            current === "practice" ? "切换并开桌" : current === "cash" ? "兑现后选择模式" :
            current === "ranked" ? "退出后选择模式" : "开练习桌");
        ctl.practiceStart.disabled = Boolean(ctl.busy || ctl.advancing || current === mode.value);
        ctl.practiceChange.disabled = Boolean(ctl.busy);
        mode.disabled = botCount.disabled = Boolean(ctl.busy);
    };

    ctl.hints.panel.addEventListener("toggle", () => updatePracticeHint(ctl));
    ctl.roomHeader.append(ctl.practiceChange);
    panel.insertBefore(ctl.practiceSetupHome, ctl.tableLayout);
    ctl.practiceNextBar = el("div", { class: "poker-next-bar" }, ctl.practiceNote, ctl.practiceNext);
    panel.insertBefore(ctl.practiceNextBar, ctl.roomDetails);
    ctl.roomDetails.append(ctl.standings);
    panel.append(ctl.practiceModeDialog);
    applyPokerState(ctl, { room: null });
}

function clearPracticeHint(ctl) {
    if (ctl.hintTurn !== null || !ctl.hintPanel.hasChildNodes()) {
        ctl.hintPanel.textContent = tr("轮到你行动时可查看当前胜率。");
    }
    ctl.hintTurn = null;
}

function syncRoomHints(ctl, st) {
    if (typeof st.hint_access === "boolean") ctl.hintAccess = st.hint_access;
    const room = ctl.meta;
    const active = room?.me.in_hand && ["preflop", "flop", "turn", "river"].includes(room.phase);
    ctl.hints.update(room?.me.cards, room?.board, ctl.hintAccess && active);
    if (ctl.practice) updatePracticeHint(ctl);
}

function updatePracticeHint(ctl) {
    const room = ctl.meta;
    if (!room?.me.can_act || !ctl.hintAccess || !ctl.hints.panel.open || ctl.hints.panel.hidden) {
        clearPracticeHint(ctl);
    } else if (ctl.hintTurn !== room.turn && !ctl.busy && !ctl.polling) {
        loadPracticeHint(ctl, room.turn);
    }
}

function applyPokerState(ctl, st) {
    if (!ctl.practice) {
        applyRoomState(ctl, st);
        syncRoomHints(ctl, st);
        return;
    }
    const room = st.room;
    if (Number.isInteger(st.cash_buyin)) {
        ctl.practiceBuyin.textContent = tr`本桌买入 ${formatRoomChips(st.cash_buyin)} 积分`;
    }
    if (typeof refreshStats === "function" && (
        (Number.isInteger(room?.account_credits) && room.account_credits !== ctl.accountCredits)
        || (!ctl.practiceReady && !room && typeof st.hint_access === "boolean")
    )) refreshStats();
    if (typeof st.hint_access === "boolean") ctl.practiceReady = true;
    ctl.accountCredits = room?.account_credits;
    ctl.practiceSetupHome.hidden = Boolean(room);
    ctl.practiceChange.hidden = !room;
    const setupParent = room ? ctl.practiceModalBody : ctl.practiceSetupHome;
    if (ctl.practiceSetup.parentElement !== setupParent) setupParent.append(ctl.practiceSetup);
    if (!room && ctl.practiceModeDialog.open) ctl.practiceModeDialog.close();
    ctl.btnLeave.hidden = !room;
    ctl.btnLeave.textContent = tr(room?.mode === "cash" ? "兑现离桌" :
        room?.mode === "ranked" ? "离开排名赛" : "结束练习");
    ctl.tableLayout.hidden = !room;
    ctl.resultArea.hidden = !room;
    ctl.recordsButton.hidden = !room;
    if (!room && ctl.roomDetails.open) ctl.roomDetails.close();
    ctl.practiceNext.hidden = !room?.can_start_next;
    ctl.practiceNote.hidden = !room?.busted && !room?.ranked?.finished;
    ctl.practiceNextBar.hidden = ctl.practiceNext.hidden && ctl.practiceNote.hidden;
    if (room?.ranked?.finished) {
        ctl.practiceNote.textContent = room.ranked.prize
            ? tr`排名赛结束 · 第 ${room.ranked.rank} 名 · 已到账 ${formatRoomChips(room.ranked.prize)} 积分`
            : tr`排名赛结束 · 第 ${room.ranked.rank} 名`;
    } else if (room?.busted) {
        ctl.practiceNote.textContent = tr("你的筹码已用完。结束练习后可重新开桌。");
    }
    ctl.standings.hidden = !room?.ranked;
    const standingsKey = JSON.stringify(room?.ranked?.standings);
    if (ctl.standingsKey !== standingsKey) {
        ctl.standingsKey = standingsKey;
        ctl.standingsRows.replaceChildren(...(room?.ranked?.standings ?? []).map((row) =>
            el("li", {}, el("strong", { text: row.username }),
                el("span", { text: row.rank ? tr`第 ${row.rank} 名` : tr`${formatRoomChips(row.stack)} 筹码` }))));
    }
    if (room) {
        if (ctl.practiceId !== room.turn.split("-")[0]) {
            ctl.renderedHand = ctl.holeKey = ctl.recordKey = ctl.seatView = null;
            ctl.practiceId = room.turn.split("-")[0];
        }
        applyRoomState(ctl, st);
    } else {
        ctl.meta = null;
        ctl.actionBar.style.display = "none";
        ctl.metaLine.textContent = tr("独立练习筹码");
    }
    ctl.syncPracticeOptions();
    syncRoomHints(ctl, st);
}

async function loadPracticeHint(ctl, turn) {
    if (ctl.hintLoading) return;
    ctl.hintLoading = true;
    ctl.hintTurn = turn;
    ctl.hintPanel.textContent = tr("正在估算摊牌权益…");
    const stillCurrent = () => roomCtl === ctl && ctl.hintAccess && !ctl.busy && ctl.hints.panel.open &&
        ctl.hintTurn === turn && ctl.meta?.turn === turn;
    try {
        const result = await ctl.Api.get(roomEndpoint(ctl) + "/hint?" + new URLSearchParams({ turn }));
        if (!stillCurrent()) return;
        if (result.ok && result.turn === turn) {
            renderPracticeHint(ctl.hintPanel, result.hint);
            return;
        }
        if (result.code === 403) {
            syncRoomHints(ctl, { hint_access: false });
            return;
        }
    } catch (error) {
        if (!stillCurrent()) return;
    } finally {
        ctl.hintLoading = false;
    }
    ctl.hintPanel.replaceChildren(roomButton(tr("重试概率估算"), "btn-sm btn-outline-light",
        () => {
            ctl.hintTurn = null;
            updatePracticeHint(ctl);
        }));
}

function renderPracticeHint(panel, hint, title = tr("当前回合 · 概率提示")) {
    const percent = (value) => value == null ? "—" : `${(value * 100).toFixed(1)}%`;
    const stats = [
        ["独赢概率", percent(hint.win)], ["平分概率", percent(hint.tie)],
        ["摊牌权益", percent(hint.showdown_equity)], ["预计可争底池份额", percent(hint.pot_equity)],
        ["可争底池", formatRoomChips(hint.contestable_pot)],
    ];
    if (hint.call_cost > 0) {
        stats.push(["有效跟注额", formatRoomChips(hint.call_cost)], ["盈亏平衡所需权益", percent(hint.break_even)],
            ["跟注 EV", hint.call_ev.toLocaleString(undefined, { maximumFractionDigits: 1 })]);
    }
    panel.replaceChildren(
        el("h4", { class: "h6 mb-2", text: title }),
        el("dl", { class: "poker-hint-grid" }, ...stats.map(([label, value]) =>
            el("div", {}, el("dt", { text: tr(label) }), el("dd", { text: value })))),
        el("p", { class: "small text-secondary mb-0",
            text: tr`模拟 ${hint.samples} 次。根据公开加注估计对手范围，并按当前投入计算可参与的主池和边池。` }));
}

async function pollRoom() {
    const ctl = roomCtl;
    if (!ctl || ctl.busy || ctl.polling) return;
    ctl.polling = true;
    const revision = ctl.revision;
    try {
        const st = await ctl.Api.get(roomEndpoint(ctl));
        if (roomCtl !== ctl || revision !== ctl.revision) return;
        if (!st.ok) {
            if (!ctl.practice || !ctl.meta) ctl.turnLabel.textContent = st.error || tr("房间暂不可用");
            return;
        }
        applyPokerState(ctl, st);
        if (ctl.practice && !ctl.practiceModeDialog.open && st.room?.needs_advance &&
            (!st.room.runout || st.room.seconds_left === 0)) {
            ctl.advancing = true;
            const progress = await ctl.Api.post(roomEndpoint(ctl) + "/advance", { turn: st.room.turn });
            if (progress.ok && roomCtl === ctl && revision === ctl.revision) applyPokerState(ctl, progress);
        }
    } catch (e) {
        // 网络抖动时保留牌面，下一次轮询重试。
    } finally {
        ctl.polling = false;
        if (roomCtl === ctl && ctl.practice) {
            if (ctl.advancing) {
                ctl.advancing = false;
                ctl.syncPracticeOptions();
            }
            if (ctl.hints.panel.open) updatePracticeHint(ctl);
        }
    }
}

function tickRoomCountdown(ctl = roomCtl) {
    if (!ctl?.meta?.actor || ctl.practice) return;
    const seconds = Math.max(0, (ctl.deadline - Date.now()) / 1000);
    ctl.phaseCount.textContent = tr`${Math.ceil(seconds)} 秒`;
    ctl.phaseFill.style.width = `${100 * Math.min(1, seconds / ctl.meta.action_seconds)}%`;
    if (seconds === 0 && !ctl.expired) {
        ctl.expired = true;
        renderActions(ctl, ctl.meta);
    }
}

function applyRoomState(ctl, st) {
    const r = st.room;
    const m = r.me;
    const turn = r.turn || `${r.hand_no}|${r.phase}|${r.actor_seat ?? r.actor}|${m.min_raise_to}|${m.max_raise_to}`;
    if (ctl.turn !== turn) ctl.amount.value = m.is_actor && m.can_raise ? m.min_raise_to : "";
    ctl.turn = turn;
    ctl.meta = r;
    ctl.deadline = Date.now() + r.seconds_left * 1000;
    ctl.expired = !ctl.practice && Boolean(r.actor && r.seconds_left <= 0);
    ctl.metaLine.textContent = [
        r.hand_no > 0 ? tr`第 ${r.hand_no} 手` : null,
        tr`盲注 ${r.small_blind} / ${r.big_blind}`,
        tr`${r.seats_taken} / ${r.max_seats || 6} 入座`,
        ctl.practice ? tr(PRACTICE_MODES[r.mode ?? "practice"][0]) : tr`在线 ${r.online}`,
        r.mode === "cash" ? tr`当前可兑现 ${formatRoomChips(r.cashout)} 积分` : null,
        r.ranked ? tr`剩余 ${r.ranked.remaining} 人` : null,
    ].filter(Boolean).join(" · ");
    const result = paintRoomFelt(ctl, r);
    animateRoomPayout(ctl, r, result);
    tickRoomCountdown(ctl);
    renderRoomMine(ctl, r);
    renderActions(ctl, r);
    renderRoomRecords(ctl, r);
}

function paintRoomFelt(ctl, r) {
    ctl.phaseName.textContent = r.phase_name || r.phase;
    const settled = r.phase === "showdown";
    const result = settled && r.last_result?.hand_no === r.hand_no ? r.last_result : null;
    const pots = result?.pots ?? [];
    const mainWinners = new Set(pots[0]?.winners ?? []);
    const sideWinners = new Set(pots.slice(1).flatMap((pot) => pot.winners));
    const label = settled ? tr("本手结算")
        : r.actor ? (r.me.is_actor ? tr("轮到你") : tr`轮到 ${r.actor}`)
        : r.runout ? tr("全下发牌中")
        : ctl.replaying ? tr("本街行动结束")
        : r.seats_taken < 2 ? tr("至少 2 人入座后开局") : tr("即将开局");
    if (ctl.turnLabel.textContent !== label) ctl.turnLabel.textContent = label;
    ctl.callAmount.hidden = settled || !r.me.can_call;
    if (!ctl.callAmount.hidden) {
        ctl.callChips.textContent = formatRoomChips(Math.min(r.me.to_call, r.me.stack));
    }
    if (ctl.latestMove) {
        const move = settled ? null : r.last_move;
        ctl.latestMove.hidden = !move;
        const line = move ? `${move.username} · ${move.last_action}` : "";
        if (ctl.latestMove.textContent !== line) ctl.latestMove.textContent = line;
        ctl.latestMove.dataset.action = move?.action ?? "";
    }
    ctl.clock.hidden = settled || !r.actor || ctl.practice;
    ctl.phaseCount.hidden = settled || !r.actor || ctl.practice;
    ctl.potBox.textContent = formatRoomChips(r.pot);
    renderRoomWinners(ctl, mainWinners, sideWinners);
    renderRoomSeats(ctl, r, result, mainWinners, sideWinners);
    const winningCards = new Set((result?.players ?? [])
        .filter((player) => mainWinners.has(player.username) || sideWinners.has(player.username))
        .flatMap((player) => player.best_cards ?? []));
    renderBoard(ctl, r, winningCards);
    return result;
}

function animateRoomPayout(ctl, r, result) {
    const key = `${r.turn?.split("-")[0] ?? r.rid}:${r.hand_no}`;
    if (key !== ctl.payoutHand) {
        ctl.payoutHand = key;
        ctl.payoutPlayed = false;
        ctl.payoutLayer.replaceChildren();
    }
    if (!result || ctl.payoutPlayed) return;
    ctl.payoutPlayed = true;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches || typeof ctl.payoutLayer.animate !== "function") return;

    const table = ctl.seatsArea.getBoundingClientRect();
    const pot = ctl.potBox.getBoundingClientRect();
    const startX = (pot.left + pot.right) / 2 - table.left;
    const startY = (pot.top + pot.bottom) / 2 - table.top;
    (result.pots ?? []).forEach((group, index) => {
        (group.awards ?? []).forEach(({ username, amount }) => {
            if (amount <= 0) return;
            const seat = ctl.seatSlots.find((slot) => !slot.hidden && slot.getAttribute("data-player") === username);
            if (!seat) return;
            const target = seat.getBoundingClientRect();
            const dx = (target.left + target.right) / 2 - table.left - startX;
            const dy = (target.top + target.bottom) / 2 - table.top - startY;
            const chip = el("span", { class: "poker-payout-chip", text: "+" + formatRoomChips(amount) });
            chip.style.left = `${startX}px`;
            chip.style.top = `${startY}px`;
            ctl.payoutLayer.append(chip);
            chip.animate([
                { transform: "translate(-50%, -50%) scale(.65)", opacity: 0 },
                { transform: "translate(-50%, -50%)", opacity: 1, offset: .2 },
                { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px))`, opacity: 1, offset: .85 },
                { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(.85)`, opacity: 0 },
            ], { duration: 630, delay: index * 260, easing: "ease-out", fill: "both" })
                .finished.then(() => chip.remove(), () => chip.remove());
        });
    });
}

function formatRoomChips(value) {
    return Number(value || 0).toLocaleString("zh-CN");
}

function renderRoomWinners(ctl, mainWinners, sideWinners) {
    const rows = [
        [mainWinners.size > 1 ? "主池平分" : "主池赢家", [...mainWinners]],
        ["边池赢家", [...sideWinners]],
    ].filter(([, names]) => names.length > 0);
    const key = JSON.stringify(rows);
    if (ctl.winnerView === key) return;
    ctl.winnerView = key;
    ctl.winnerBoard.hidden = !rows.length;
    ctl.winnerBoard.replaceChildren(...rows.map(([label, names]) => el("div", { class: "poker-winner-row" },
        el("span", { class: "poker-winner-label", text: tr(label) }),
        el("strong", { text: names.join(" · ") }))));
}

function renderRoomSeats(ctl, r, result, mainWinners, sideWinners) {
    const revealed = result?.showdown ? result.players : [];
    const view = JSON.stringify([r.me.seat, r.me.seated, r.max_seats, r.seats, result]);
    if (ctl.seatView === view) return;
    ctl.seatView = view;
    const count = r.max_seats || 6;
    const start = r.me.seat ?? r.seats[0]?.seat ?? 0;
    const players = r.seats.filter((seat) => !seat.empty).sort((a, b) =>
        (a.seat - start + count) % count - (b.seat - start + count) % count);
    const positions = ROOM_SEAT_LAYOUTS[Math.max(0, players.length - 1)];
    ctl.seatsArea.setAttribute("data-seats", String(positions.length));
    const revealedBySeat = new Map((revealed ?? []).filter((player) => player.cards?.length)
        .map((player) => [player.seat, player]));
    for (let i = 0; i < ctl.seatNodes.length; i++) {
        const node = ctl.seatNodes[i];
        const player = players[i];
        const slot = ctl.seatSlots[i];
        slot.hidden = !player;
        ctl.seatTotals[i].hidden = !player;
        if (!player) continue;
        slot.className = `poker-seat-slot poker-seat-${positions[i]}`;
        slot.setAttribute("data-player", player.username);
        node.className = "poker-seat";
        node.innerHTML = "";
        ctl.seatAmounts[i].textContent = formatRoomChips(player.invested);
        const mine = r.me.seated && player.seat === r.me.seat;
        const winner = mainWinners.has(player.username) ? "主池赢家" :
            sideWinners.has(player.username) ? "边池赢家" : null;
        if (mine) node.className += " poker-seat-mine";
        if (player.is_actor && r.phase !== "showdown") node.className += " poker-seat-actor";
        if (winner) node.className += " poker-seat-winner";
        if (player.folded || (r.mode === "ranked" && !player.stack && !player.in_hand)) node.className += " poker-seat-folded";
        const markers = [player.is_dealer && tr("按钮位"), player.is_sb && tr("小盲"), player.is_bb && tr("大盲")].filter(Boolean);
        const status = r.mode === "ranked" && !player.stack && !player.in_hand ? tr("已淘汰") :
            player.is_actor && r.phase !== "showdown" ? tr("当前行动") : player.leaving ? tr("离桌中") :
            player.folded ? tr("已弃牌") : player.all_in ? tr("全下") : !player.online ? tr("离线") :
            player.last_action || (player.in_hand ? tr("在局中") : tr("等待中"));
        const tags = [mine && tr("你"), ...markers].filter(Boolean);
        const showdown = revealedBySeat.get(player.seat);
        const holeCards = showdown?.username === player.username && !player.folded
            ? renderShowdownCards(showdown, winner) : null;
        node.append(...[
            winner ? el("div", { class: "poker-seat-win-label", text: tr(winner) }) : null,
            el("div", { class: "poker-seat-name", title: player.username, text: player.username,
                "data-initial": Array.from(player.username)[0].toUpperCase() }),
            el("div", { class: "poker-seat-chips", text: tr`筹码 ${formatRoomChips(player.stack)}` }),
            tags.length ? el("div", { class: "poker-seat-tags", text: tags.join(" · ") }) : null,
            player.street_bet ? el("div", { class: "poker-seat-bet", text: tr`本街 ${formatRoomChips(player.street_bet)}` }) : null,
            status ? el("div", { class: "poker-seat-status", text: status }) : null,
            holeCards
        ].filter(Boolean));
    }
}

function renderShowdownCards(player, winner) {
    const cards = el("div", { class: "poker-seat-reveal", role: "group", "aria-label": tr("亮出的底牌") });
    for (const card of player.cards) {
        const node = dealCardInto(cards, card);
        if (winner && player.best_cards?.includes(card)) node?.classList.add("poker-winning-card");
    }
    return el("div", {}, cards,
        player.hand ? el("div", { class: "poker-showdown-rank", text: player.hand }) : null);
}

function renderBoard(ctl, r, winningCards) {
    if (ctl.renderedHand !== r.hand_no) {
        ctl.renderedHand = r.hand_no;
        ctl.boardCards = [];
    }
    ctl.boardSlots.forEach((slot, i) => {
        const card = r.board[i] || "";
        slot.classList.toggle("poker-winning-card", winningCards.has(card));
        if (ctl.boardCards[i] === card) return;
        ctl.boardCards[i] = card;
        slot.innerHTML = "";
        if (card) dealCardInto(slot, card);
    });
}

function renderRoomMine(ctl, r) {
    const m = r.me;
    const cardKey = `${r.hand_no}|${m.cards?.join("|") || ""}`;
    if (ctl.holeKey !== cardKey) {
        ctl.holeKey = cardKey;
        ctl.mineZone.innerHTML = "";
        for (const card of m.cards || []) dealCardInto(ctl.mineZone, card);
    }
    ctl.mineInfo.textContent = !m.seated ? "" : [
        tr`筹码 ${formatRoomChips(m.stack)}`,
        m.in_hand && m.invested ? tr`已投入 ${formatRoomChips(m.invested)}` : null,
    ].filter(Boolean).join(" · ");
}

function renderActions(ctl, r) {
    const m = r.me;
    ctl.btnLeave.disabled = Boolean(ctl.busy);
    ctl.buyinBox.style.display = m.seated ? "none" : "";
    ctl.actionBar.style.display = m.seated ? "" : "none";
    if (!m.seated) {
        ctl.buyinInput.min = r.min_buyin;
        ctl.buyinInput.max = r.max_buyin;
        ctl.buyinInput.step = r.buyin_step || 1;
        if (!ctl.buyinInput.value) ctl.buyinInput.value = r.min_buyin;
        ctl.buyinNote.textContent = tr`${formatRoomChips(r.min_buyin)}–${formatRoomChips(r.max_buyin)} 积分`;
        ctl.btnSit.disabled = Boolean(ctl.busy || r.seats_taken >= (r.max_seats || 6));
        ctl.btnSit.textContent = r.seats_taken >= (r.max_seats || 6) ? tr("座位已满") : tr("买入入座");
        ctl.buyinInput.disabled = ctl.btnSit.disabled;
        return;
    }

    const can = Boolean(m.is_actor && m.can_act && !ctl.busy && !ctl.expired);
    const canRaise = can && m.can_raise;
    ctl.raiseControls.hidden = !canRaise;
    const openingBet = can && !m.to_call && !m.street_bet;
    ctl.actionHint.hidden = can;
    ctl.actionHint.textContent = ctl.busy ? tr("正在提交…") : ctl.expired ? tr("等待牌桌更新…") :
        m.leaving ? tr("本手结束后离座") : m.folded ? tr("你已弃牌") :
        m.all_in ? tr("你已全下") : !m.in_hand ? tr("等待下一手") : tr("等待其他玩家行动");
    ctl.btnFold.disabled = !can;
    ctl.btnCheck.hidden = Boolean(m.can_call);
    ctl.btnCheck.disabled = !(can && m.can_check);
    ctl.btnCall.hidden = !m.can_call;
    ctl.btnCall.disabled = !(can && m.can_call);
    ctl.btnCall.textContent = m.can_call ? tr`跟注 ${formatRoomChips(Math.min(m.stack, m.to_call))}` : tr("跟注");
    ctl.btnAllin.disabled = !(can && m.can_all_in);
    ctl.amount.disabled = !canRaise;
    ctl.raiseSlider.disabled = !canRaise || m.min_raise_to === m.max_raise_to;
    ctl.raiseLabel.textContent = openingBet ? tr("下注额") : tr("加注到");
    ctl.btnRaise.textContent = openingBet ? tr("下注") : tr("加注");
    const amount = Number(ctl.amount.value);
    const validAmount = canRaise && validRoomRaise(m, amount);
    if (canRaise) {
        ctl.raiseSlider.min = ctl.amount.min = m.min_raise_to;
        ctl.raiseSlider.max = ctl.amount.max = m.max_raise_to;
        if (validAmount && Number(ctl.raiseSlider.value) !== amount) {
            ctl.raiseSlider.value = String(amount);
        }
        ctl.amount.setAttribute("aria-invalid", String(ctl.amount.value !== "" && !validAmount));
    }
    ctl.btnRaise.disabled = !validAmount;
    ctl.raiseHint.textContent = canRaise
        ? tr`本街总投入 ${formatRoomChips(m.min_raise_to)}–${formatRoomChips(m.max_raise_to)}` : tr("本街总投入");
}

function validRoomRaise(m, amount) {
    return Number.isSafeInteger(amount) && amount >= m.min_raise_to && amount <= m.max_raise_to;
}

function renderRoomRecords(ctl, r) {
    const res = ["showdown", "waiting"].includes(r.phase) ? r.last_result : null;
    const recordKey = JSON.stringify([res, r.log, r.history]);
    if (ctl.recordKey === recordKey) return;
    ctl.recordKey = recordKey;
    ctl.resultArea.innerHTML = "";
    if (res) {
        ctl.resultArea.append(el("strong", { text: res.summary || tr`第 ${res.hand_no} 手 · ${tr("结算")}` }));
        for (const p of res.players || []) {
            const cls = p.net > 0 ? "text-success" : p.net < 0 ? "text-danger" : "";
            ctl.resultArea.append(el("div", { class: cls,
                text: tr`${p.username} · 投入 ${p.invested} · 收回 ${p.returned} · 净收益 ${p.net > 0 ? "+" : ""}${p.net}` }));
        }
    }
    roomRecordLines(ctl.logArea, (r.log || []).slice(-12).reverse());
    const hands = (r.history || []).filter((hand) => Number.isInteger(hand.hand_no));
    if (hands.length) {
        ctl.historyArea.replaceChildren(...hands.map((hand) =>
            el("div", { class: "poker-history-hand" }, el("span", { text: hand.summary }),
                roomButton(tr("回放"), "btn-sm btn-outline-light", () => openRoomReplay(ctl, hand.hand_no)))));
    } else {
        roomRecordLines(ctl.historyArea, []);
    }
}

function roomRecordLines(area, lines) {
    area.innerHTML = "";
    for (const line of lines.length ? lines : [tr("暂无记录")]) {
        area.append(el("div", { text: line }));
    }
}

async function submitRoomRequest(ctl, endpoint, body) {
    if (ctl.busy) return;
    const mode = ctl.meta?.mode ?? body?.mode ?? "practice";
    ctl.busy = true;
    ctl.revision++;
    if (ctl.meta) renderActions(ctl, ctl.meta);
    if (ctl.practice) {
        if (ctl.meta) body = { ...body, turn: ctl.meta.turn };
        clearPracticeHint(ctl);
        ctl.practiceSwitchError.textContent = "";
        ctl.syncPracticeOptions();
        ctl.practiceNext.disabled = true;
    }
    let st;
    try {
        const response = await ctl.Api.post(`${roomEndpoint(ctl)}/${endpoint}`, body);
        if (!response.ok) throw new Error(response.error || tr("操作失败"));
        st = response;
    } catch (e) {
        if (roomCtl === ctl) {
            const message = e.message || tr("操作失败");
            if (ctl.practiceModeDialog?.open) ctl.practiceSwitchError.textContent = message;
            else ctl.showToast(message, "error");
        }
    } finally {
        ctl.busy = false;
    }
    if (roomCtl === ctl) {
        if (st) applyPokerState(ctl, st);
        else if (ctl.meta) renderActions(ctl, ctl.meta);
        if (ctl.practice) {
            ctl.syncPracticeOptions();
            ctl.practiceNext.disabled = false;
        }
    }
    if (st && ctl.practice && (mode !== "practice" || (st.room && st.room.mode !== "practice"))) refreshStats();
    return st;
}

async function roomSit(buyin) {
    const ctl = roomCtl;
    if (!ctl?.meta || ctl.btnSit.disabled) return;
    const r = ctl.meta;
    const value = Number(buyin);
    if (!Number.isSafeInteger(value) || value < r.min_buyin || value > r.max_buyin) {
        ctl.showToast(tr("请输入买入范围内的整数金额"), "error");
        return;
    }
    const st = await submitRoomRequest(ctl, "sit", { buyin: value });
    if (st && !ctl.practice && typeof refreshStats === "function") refreshStats();
}

async function roomAct(action, amount) {
    const ctl = roomCtl;
    const m = ctl?.meta?.me;
    if (!m?.is_actor || !m.can_act || ctl.busy || ctl.expired) return;
    if (action === "raise" && (!m.can_raise || !validRoomRaise(m, amount))) return;
    if (action === "check" && !m.can_check || action === "call" && !m.can_call ||
        action === "allin" && !m.can_all_in) return;
    const body = { action };
    if (action === "raise") body.amount = amount;
    const st = await submitRoomRequest(ctl, "act", body);
    if (st && !ctl.practice && typeof refreshStats === "function") refreshStats();
}

async function openRoomReplay(ctl, handNo) {
    if (ctl.replayDialog?.open) return;
    const endpoint = `${roomEndpoint(ctl)}/replay/${handNo}`;
    const title = el("h3", { class: "h5 mb-0", id: "poker-replay-title", text: tr`第 ${handNo} 手回放` });
    const content = el("div", { text: tr("正在加载回放…") });
    const dialog = el("dialog", { class: "poker-replay", "aria-labelledby": "poker-replay-title",
        onClose: () => { dialog.remove(); ctl.replayDialog = null; } },
        el("header", { class: "poker-replay-header" }, title,
            roomButton(tr("关闭"), "btn-sm btn-outline-light", () => dialog.close())), content);
    ctl.replayDialog = dialog;
    ctl.seatsArea.closest(".poker-room").append(dialog);
    dialog.showModal();

    try {
        const response = await ctl.Api.get(endpoint);
        if (!dialog.open) return;
        if (!response.ok) throw new Error(response.error || tr("加载失败"));
        buildReplayNavigation(content, dialog, ctl.Api, endpoint, response);
    } catch (error) {
        if (dialog.open) content.textContent = error.message || tr("加载失败");
    }
}

function buildReplayNavigation(content, dialog, api, endpoint, response) {
    const replay = response.replay;
    const frames = replay.frames;
    const felt = { ...buildRoomFelt(), practice: true, replaying: true };
    const progress = el("span", { class: "small", "aria-live": "polite" });
    const hintArea = el("div", { class: "poker-practice-hint", "aria-live": "polite", hidden: "" });
    let step = 0;
    let requestId = 0;
    let hintAccess = response.hint_access;
    const prev = roomButton(tr("上一步"), "btn-sm btn-outline-light", () => show(step - 1));
    const next = roomButton(tr("下一步"), "btn-sm btn-outline-light", () => show(step + 1));
    const firstByStreet = new Map();
    frames.forEach((frame, i) => {
        if (!firstByStreet.has(frame.phase)) firstByStreet.set(frame.phase, i);
    });
    const streetButtons = [...firstByStreet.values()].map((i) => ({
        phase: frames[i].phase,
        button: roomButton(frames[i].phase_name, "btn-sm btn-outline-light", () => show(i)),
    }));
    const hint = roomButton(tr("估算这一步的跟注 EV"), "btn-sm btn-outline-light", async () => {
        const id = ++requestId;
        hint.disabled = true;
        hintArea.hidden = false;
        hintArea.textContent = tr("正在估算摊牌权益…");
        try {
            const result = await api.get(`${endpoint}/hint/${step}?` + new URLSearchParams({ key: replay.key }));
            if (!dialog.open || id !== requestId) return;
            if (result.code === 403) {
                hintAccess = false;
                hint.hidden = true;
            }
            if (result.ok) renderPracticeHint(hintArea, result.hint, tr("历史跟注估算"));
            else hintArea.textContent = result.error || tr("加载失败");
        } catch (error) {
            if (dialog.open && id === requestId) hintArea.textContent = error.message || tr("加载失败");
        } finally {
            if (dialog.open && id === requestId) hint.disabled = false;
        }
    });
    const pocket = el("div", { class: "cards poker-hole" });
    for (const card of replay.me.cards) dealCardInto(pocket, card);
    const own = replay.me.cards.length ? el("div", { class: "poker-replay-pocket" },
        el("span", { text: tr("我的底牌") }), pocket) : null;
    content.replaceChildren(...[
        el("div", { class: "poker-replay-streets", role: "group", "aria-label": tr("跳到指定街") },
            ...streetButtons.map(({ button }) => button)),
        felt.seatsArea,
        el("div", { class: "poker-replay-controls" }, prev, progress, next, own),
        hint, hintArea,
        replay.truncated ? el("p", { class: "small text-secondary mt-2",
            text: tr("这手行动较多，回放保留了每街首尾和较近的行动。") }) : null].filter(Boolean));
    show(0);

    function show(index) {
        if (index < 0 || index >= frames.length) return;
        step = index;
        requestId += 1;
        const frame = frames[step];
        const ownTurn = replay.me.seat != null && replay.me.seat === frame.actor;
        const ownSeat = frame.seats.find((seat) => seat.seat === replay.me.seat);
        paintRoomFelt(felt, {
            ...frame, hand_no: replay.hand_no, max_seats: replay.max_seats, seats_taken: frame.seats.length,
            actor: frame.seats.find((seat) => seat.seat === frame.actor)?.username,
            me: { ...replay.me, is_actor: ownTurn, can_call: ownTurn && frame.to_call > 0,
                to_call: frame.to_call, stack: ownSeat?.stack ?? 0 },
            last_result: frame.phase === "showdown" ? replay.result : null,
        });
        prev.disabled = step === 0;
        next.disabled = step === frames.length - 1;
        progress.textContent = tr`步骤 ${step + 1} / ${frames.length}`;
        for (const { phase, button } of streetButtons) {
            button.setAttribute("aria-pressed", String(frame.phase === phase));
        }
        hint.hidden = !hintAccess || !frame.can_estimate;
        hint.disabled = false;
        hintArea.hidden = true;
        hintArea.replaceChildren();
    }
}
