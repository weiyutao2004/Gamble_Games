/* 德州扑克多人对战房间 */
const ROOM_POLL_MS = 800;
const ROOM_TICK_MS = 100;
const ROOM_SEAT_POSITIONS = ["south", "southwest", "west", "north", "east", "southeast"];

let roomCtl = null;
let roomPollTimer = null;
let roomTickTimer = null;

function openPokerRoom() {
    stopRoomPolling();
    currentGid = "poker-room";
    document.querySelectorAll(".menu-item").forEach((n) => {
        n.classList.toggle("active", n.dataset.gid === "poker-room");
    });
    document.getElementById("game-container").innerHTML = "";
    document.getElementById("welcome").style.display = "none";
    roomCtl = buildRoomPanel();
    startRoomPolling();
    if (window.matchMedia?.("(max-width: 767px)")?.matches) {
        document.getElementById("game-container").scrollIntoView({ block: "start" });
    }
}

function stopRoomPolling() {
    if (roomPollTimer) clearInterval(roomPollTimer);
    if (roomTickTimer) clearInterval(roomTickTimer);
    roomPollTimer = null;
    roomTickTimer = null;
    roomCtl = null;
}

async function leavePokerRoom() {
    const ctl = roomCtl;
    if (!ctl?.meta || ctl.busy) return;
    if (ctl.meta.me.seated) {
        const st = await submitRoomRequest(ctl, "leave");
        if (!st || roomCtl !== ctl) return;
        ctl.showToast(st.room.me.leaving ? tr("已申请离座，本手结束后兑现筹码") : tr("已离座"), "info");
    }
    stopRoomPolling();
    currentGid = null;
    document.querySelectorAll(".menu-item").forEach((n) => n.classList.remove("active"));
    document.getElementById("game-container").innerHTML = "";
    document.getElementById("welcome").style.display = "";
    if (typeof refreshStats === "function") refreshStats();
}

function buildRoomPanel() {
    const container = document.getElementById("game-container");
    const ctl = { rid: "holdem", Api, showToast, revision: 0 };
    const metaLine = el("p", { class: "poker-room-meta", text: tr("正在连接牌桌…") });
    const btnLeave = el("button", { class: "btn btn-sm btn-outline-light", text: tr("离开房间"), onClick: leavePokerRoom });
    btnLeave.disabled = true;

    const phaseName = el("div", { class: "poker-stage", text: tr("连接中") });
    const turnLabel = el("div", { class: "poker-turn", role: "status" });
    const phaseCount = el("span", { class: "poker-turn-time", "aria-label": tr("剩余秒数") });
    const phaseFill = el("div", { class: "poker-clock-fill" });
    const clock = el("div", { class: "poker-clock", "aria-hidden": "true" }, phaseFill);
    const seatNodes = ROOM_SEAT_POSITIONS.map((position) =>
        el("div", { class: `poker-seat poker-seat-${position} poker-seat-empty`, text: tr("空位") }));
    const boardSlots = Array.from({ length: 5 }, () => el("div", { class: "poker-board-slot" }));
    const boardZone = el("div", { class: "poker-community-cards", role: "group", "aria-label": tr("公共牌") }, ...boardSlots);
    const potBox = el("strong", { class: "poker-pot-value", text: "0" });
    const feltCenter = el("div", { class: "poker-center" },
        phaseName, el("div", { class: "poker-turn-row" }, turnLabel, phaseCount), clock,
        boardZone, el("div", { class: "poker-pot" }, el("span", { text: tr("底池") }), potBox));
    const seatsArea = el("div", { class: "poker-table", role: "group", "aria-label": tr("牌桌") }, ...seatNodes, feltCenter);

    const mineZone = el("div", { class: "cards poker-hole", "aria-label": tr("我的底牌") });
    const mineInfo = el("div", { class: "poker-own-meta" });
    const actionHint = el("div", { class: "poker-action-hint" });
    const btnFold = roomButton(tr("弃牌"), "btn-outline-light", () => roomAct("fold"));
    const btnCheck = roomButton(tr("过牌"), "poker-primary", () => roomAct("check"));
    const btnCall = roomButton(tr("跟注"), "poker-primary", () => roomAct("call"));
    const amount = el("input", { id: "poker-raise-amount", class: "form-control", type: "number", step: 1,
        "aria-describedby": "poker-raise-hint", onInput: () => renderActions(ctl, ctl.meta) });
    const btnRaise = roomButton(tr("加注"), "btn-outline-warning", () => roomAct("raise", Number(amount.value)));
    const raiseLabel = el("label", { for: "poker-raise-amount", text: tr("加注到") });
    const btnAllin = roomButton(tr("全下"), "btn-outline-danger", () => roomAct("allin"));
    const raiseHint = el("div", { id: "poker-raise-hint", class: "poker-raise-hint" });
    const actionBar = el("div", { class: "poker-controls" },
        el("div", { class: "poker-hand" },
            el("div", { class: "poker-hand-label", text: tr("我的底牌") }), mineZone, mineInfo),
        el("div", { class: "poker-action-panel" },
            actionHint,
            el("div", { class: "poker-quick-actions" }, btnFold, btnCheck, btnCall, btnAllin),
            el("div", { class: "poker-raise" },
                raiseLabel,
                el("div", { class: "poker-raise-fields" }, amount, btnRaise), raiseHint)));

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
    const panel = el("section", { class: "game-panel poker-room" },
        el("header", { class: "poker-room-header" },
            el("div", {}, el("h3", { class: "game-title", text: tr("德州扑克 · 多人对战") }), metaLine),
            el("div", { class: "poker-room-nav" },
                el("button", { class: "btn btn-sm btn-outline-light", text: tr("单人对庄"),
                    onClick: () => switchGame("holdem") }), btnLeave)),
        seatsArea, buyinBox, actionBar, resultArea,
        el("div", { class: "poker-records" },
            el("details", {}, el("summary", { text: tr("行动记录") }), logArea),
            el("details", {}, el("summary", { text: tr("最近手牌") }), historyArea)));

    container.append(panel);
    Object.assign(ctl, {
        metaLine, btnLeave, phaseName, turnLabel, phaseCount, phaseFill, clock,
        seatNodes, boardSlots, potBox, mineZone, mineInfo, actionHint,
        buyinBox, buyinInput, buyinNote, btnSit, actionBar, btnFold, btnCheck,
        btnCall, btnRaise, btnAllin, amount, raiseLabel, raiseHint, resultArea, logArea, historyArea,
    });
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

async function pollRoom() {
    const ctl = roomCtl;
    if (!ctl || ctl.busy || ctl.polling) return;
    ctl.polling = true;
    const revision = ctl.revision;
    try {
        const st = await ctl.Api.get(`/api/rooms/${ctl.rid}`);
        if (roomCtl !== ctl || revision !== ctl.revision) return;
        if (!st.ok) {
            ctl.turnLabel.textContent = st.error || tr("房间暂不可用");
            return;
        }
        applyRoomState(ctl, st);
    } catch (e) {
        // 网络抖动时保留牌面，下一次轮询重试。
    } finally {
        ctl.polling = false;
    }
}

function tickRoomCountdown(ctl = roomCtl) {
    if (!ctl?.meta?.actor) return;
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
    const turn = `${r.hand_no}|${r.phase}|${r.actor_seat ?? r.actor}|${m.min_raise_to}|${m.max_raise_to}`;
    if (ctl.turn !== turn) ctl.amount.value = m.is_actor && m.can_raise ? m.min_raise_to : "";
    ctl.turn = turn;
    ctl.meta = r;
    ctl.deadline = Date.now() + r.seconds_left * 1000;
    ctl.expired = Boolean(r.actor && r.seconds_left <= 0);
    ctl.metaLine.textContent = [
        r.hand_no > 0 ? tr`第 ${r.hand_no} 手` : null,
        tr`盲注 ${r.small_blind} / ${r.big_blind}`,
        tr`${r.seats_taken} / ${r.max_seats || 6} 入座`,
        tr`在线 ${r.online}`,
    ].filter(Boolean).join(" · ");
    ctl.phaseName.textContent = r.phase_name || r.phase;
    const label = r.actor ? (r.me.is_actor ? tr("轮到你") : tr`轮到 ${r.actor}`)
        : r.runout && r.phase !== "showdown" ? tr("全下发牌中")
        : r.phase === "showdown" ? tr("本手结算")
        : r.seats_taken < 2 ? tr("至少 2 人入座后开局") : tr("即将开局");
    if (ctl.turnLabel.textContent !== label) ctl.turnLabel.textContent = label;
    ctl.clock.hidden = !r.actor;
    ctl.phaseCount.hidden = !r.actor;
    ctl.potBox.textContent = formatRoomChips(r.pot);
    tickRoomCountdown(ctl);
    renderRoomSeats(ctl, r);
    renderBoard(ctl, r);
    renderRoomMine(ctl, r);
    renderActions(ctl, r);
    renderRoomRecords(ctl, r);
}

function formatRoomChips(value) {
    return Number(value || 0).toLocaleString("zh-CN");
}

function renderRoomSeats(ctl, r) {
    const result = r.last_result;
    const revealed = r.phase === "showdown" && result?.showdown && result.hand_no === r.hand_no
        ? (result.players || []) : [];
    const view = JSON.stringify([r.me.seat, r.me.seated, r.max_seats, r.seats, revealed]);
    if (ctl.seatView === view) return;
    ctl.seatView = view;
    const count = r.max_seats || 6;
    const size = ctl.seatNodes.length;
    const start = r.me.seat ?? r.seats[0]?.seat ?? 0;
    const offset = r.me.seated ? 0 : 3;
    // 按座号保留顺时针次序，人数少时均匀分布，入座后固定自己的位置。
    const positionAt = (i) => (offset + Math.round(i * size / count)) % size;
    const positions = Array.from({ length: count }, (_, i) => positionAt(i));
    const players = r.seats.filter((seat) => !seat.empty).sort((a, b) =>
        (a.seat - start + count) % count - (b.seat - start + count) % count);
    const byPosition = new Map(players.map((seat, i) =>
        [positions[Math.round(i * count / players.length)], seat]));
    const revealedBySeat = new Map(revealed.filter((player) => player.cards?.length)
        .map((player) => [player.seat, player]));
    for (let i = 0; i < ctl.seatNodes.length; i++) {
        const position = ROOM_SEAT_POSITIONS[i];
        const node = ctl.seatNodes[i];
        const player = byPosition.get(i);
        node.hidden = !positions.includes(i);
        node.className = `poker-seat poker-seat-${position}`;
        if (!player) {
            node.className += " poker-seat-empty";
            node.textContent = tr("空位");
            continue;
        }
        node.innerHTML = "";
        const mine = r.me.seated && player.seat === r.me.seat;
        if (mine) node.className += " poker-seat-mine";
        if (player.is_actor) node.className += " poker-seat-actor";
        if (player.folded) node.className += " poker-seat-folded";
        const markers = [player.is_dealer && tr("按钮位"), player.is_sb && tr("小盲"), player.is_bb && tr("大盲")].filter(Boolean);
        const status = player.is_actor ? tr("当前行动") : player.leaving ? tr("离桌中") :
            player.folded ? tr("已弃牌") : player.all_in ? tr("全下") : !player.online ? tr("离线") :
            player.last_action || (player.in_hand ? tr("在局中") : tr("等待中"));
        const tags = [mine && tr("你"), ...markers].filter(Boolean);
        const showdown = revealedBySeat.get(player.seat);
        const holeCards = showdown?.username === player.username && !player.folded
            ? renderShowdownCards(showdown) : null;
        node.append(...[
            el("div", { class: "poker-seat-name", title: player.username, text: player.username }),
            el("div", { class: "poker-seat-chips", text: tr`筹码 ${formatRoomChips(player.stack)}` }),
            tags.length ? el("div", { class: "poker-seat-tags", text: tags.join(" · ") }) : null,
            player.street_bet ? el("div", { class: "poker-seat-bet", text: tr`本街 ${formatRoomChips(player.street_bet)}` }) : null,
            status ? el("div", { class: "poker-seat-status", text: status }) : null,
            holeCards
        ].filter(Boolean));
    }
}

function renderShowdownCards(player) {
    const cards = el("div", { class: "poker-seat-reveal", role: "group", "aria-label": tr("亮出的底牌") });
    for (const card of player.cards) dealCardInto(cards, card);
    return el("div", {}, cards,
        player.hand ? el("div", { class: "poker-showdown-rank", text: player.hand }) : null);
}

function renderBoard(ctl, r) {
    if (ctl.renderedHand !== r.hand_no) {
        ctl.renderedHand = r.hand_no;
        ctl.boardCards = [];
    }
    ctl.boardSlots.forEach((slot, i) => {
        const card = r.board[i] || "";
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
    const openingBet = can && !m.to_call && !m.street_bet;
    ctl.actionHint.textContent = ctl.busy ? tr("正在提交…") : ctl.expired ? tr("等待牌桌更新…") :
        can ? tr("请选择操作") : m.leaving ? tr("本手结束后离座") : m.folded ? tr("你已弃牌") :
        m.all_in ? tr("你已全下") : !m.in_hand ? tr("等待下一手") : tr("等待其他玩家行动");
    ctl.btnFold.disabled = !can;
    ctl.btnCheck.hidden = Boolean(m.can_call);
    ctl.btnCheck.disabled = !(can && m.can_check);
    ctl.btnCall.hidden = !m.can_call;
    ctl.btnCall.disabled = !(can && m.can_call);
    ctl.btnCall.textContent = m.can_call ? tr`跟注 ${formatRoomChips(Math.min(m.stack, m.to_call))}` : tr("跟注");
    ctl.btnAllin.disabled = !(can && m.can_all_in);
    ctl.amount.disabled = !canRaise;
    ctl.raiseLabel.textContent = openingBet ? tr("下注额") : tr("加注到");
    ctl.btnRaise.textContent = openingBet ? tr("下注") : tr("加注");
    if (canRaise) {
        ctl.amount.min = m.min_raise_to;
        ctl.amount.max = m.max_raise_to;
    }
    ctl.btnRaise.disabled = !(canRaise && validRoomRaise(m, Number(ctl.amount.value)));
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
    roomRecordLines(ctl.historyArea, (r.history || []).slice(0, 6).map((h) => h.summary || h));
}

function roomRecordLines(area, lines) {
    area.innerHTML = "";
    for (const line of lines.length ? lines : [tr("暂无记录")]) {
        area.append(el("div", { text: line }));
    }
}

async function submitRoomRequest(ctl, endpoint, body) {
    ctl.busy = true;
    ctl.revision++;
    renderActions(ctl, ctl.meta);
    let st;
    try {
        const response = await ctl.Api.post(`/api/rooms/${ctl.rid}/${endpoint}`, body);
        if (!response.ok) throw new Error(response.error || tr("操作失败"));
        st = response;
    } catch (e) {
        if (roomCtl === ctl) ctl.showToast(e.message || tr("操作失败"), "error");
    } finally {
        ctl.busy = false;
    }
    if (roomCtl === ctl) {
        if (st) applyRoomState(ctl, st);
        else renderActions(ctl, ctl.meta);
    }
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
    if (st && typeof refreshStats === "function") refreshStats();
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
    if (st && typeof refreshStats === "function") refreshStats();
}
