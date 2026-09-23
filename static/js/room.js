/* ============================================================
   room.js —— 德州扑克多人对战房间前端 v1
   ------------------------------------------------------------
   与 table.js（同桌对庄）并列的「玩家互相对赌」面板：
   - 菜单「♠ 德州扑克 · 多人对战」入口 -> openPokerRoom()
   - 进入后每 ROOM_POLL_MS 轮询 GET /api/rooms/<rid>：
       阶段（等待/翻牌前/翻牌/转牌/河牌/摊牌）+ 行动倒计时
       + 座位环（筹码/本街注/庄盲标记/状态）+ 公共牌 + 底池
       + 我的手牌（只有自己收得到底牌）+ 行动条（弃/过/跟/加/全下）
       + 行动日志 + 历史手牌 + 上手结算
   - 行动通过 POST /api/rooms/<rid>/act 提交，服务端兜底校验；
     不在自己的行动回合时按钮置灰。
   - 未入座时显示买入表单（min/max/step 来自后端）。
   ============================================================ */
console.log("[casino] room.js v1 loaded");

const ROOM_POLL_MS = 800;       // 轮询间隔（与 table.js 一致）
const ROOM_TICK_MS = 100;       // 本地倒计时刷新

const ROOM_PHASE_BADGE = {
    waiting: "text-bg-secondary",
    preflop: "text-bg-success",
    flop: "text-bg-success",
    turn: "text-bg-success",
    river: "text-bg-success",
    showdown: "text-bg-warning",
};

let roomCtl = null;             // 当前房间面板控制器（null = 不在房间）
let roomPollTimer = null;       // 轮询定时器
let roomTickTimer = null;       // 本地倒计时定时器
let roomLocalLeft = 0;          // 本地估算的剩余秒数

/* ------------------------------------------------------------------
   进入 / 离开房间
------------------------------------------------------------------ */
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
    if (!ctl) return;
    try {
        await ctl.Api.post(`/api/rooms/${ctl.rid}/leave`);
    } catch (e) { /* 离桌请求失败不影响本地返回大厅 */ }
    stopRoomPolling();
    currentGid = null;
    document.querySelectorAll(".menu-item").forEach((n) => n.classList.remove("active"));
    document.getElementById("game-container").innerHTML = "";
    document.getElementById("welcome").style.display = "";
    showToast("已离开房间，筹码已兑现回积分", "info");
    if (typeof refreshStats === "function") refreshStats();
}

/* ------------------------------------------------------------------
   面板骨架
------------------------------------------------------------------ */
function buildRoomPanel() {
    const container = document.getElementById("game-container");
    const ctl = { rid: "holdem", Api: Api, container: container, showToast: showToast };

    const badgeHand = el("span", { class: "badge text-bg-secondary", text: "第 0 手" });
    const badgeOnline = el("span", { class: "badge text-bg-info", text: "在线 0" });
    const phaseName = el("span", { class: "badge text-bg-secondary", text: "连接中…" });
    const phaseCount = el("span", { class: "small text-secondary", text: "" });
    const phaseFill = el("div", { class: "phase-fill" });
    const phaseBar = el("div", { class: "table-phase mt-2" },
        el("div", { class: "d-flex align-items-center gap-2" }, phaseName, phaseCount),
        el("div", { class: "progress mt-1", style: "height:4px" }, phaseFill));

    // 座位环（每个座位一张卡片）
    const seatsArea = el("div", { class: "poker-seats mt-2" });

    // 公共牌 + 底池
    const boardZone = el("div", { class: "cards" });
    const potBox = el("div", { class: "poker-pot small text-warning", text: "底池 0" });
    const boardArea = el("div", { class: "poker-board mt-2" },
        el("div", { class: "small text-secondary", text: "公共牌" }),
        boardZone, potBox);

    // 我的手牌
    const mineZone = el("div", { class: "cards" });
    const mineInfo = el("div", { class: "poker-mine small text-secondary", text: "" });
    const mineArea = el("div", { class: "poker-mine-area mt-2" },
        el("div", { class: "small text-secondary", text: "我的手牌" }), mineZone, mineInfo);


    // 行动条
    const amount = el("input", { class: "form-control form-control-sm", type: "number", min: 0, step: 1 });
    const btnFold = el("button", { class: "btn btn-sm btn-outline-danger", text: "弃牌", onClick: () => roomAct("fold") });
    const btnCheck = el("button", { class: "btn btn-sm btn-outline-light", text: "过牌", onClick: () => roomAct("check") });
    const btnCall = el("button", { class: "btn btn-sm btn-outline-info", text: "跟注", onClick: () => roomAct("call") });
    const btnRaise = el("button", { class: "btn btn-sm btn-warning", text: "加注到", onClick: () => roomAct("raise", parseInt(amount.value, 10)) });
    const btnAllin = el("button", { class: "btn btn-sm btn-danger", text: "全下", onClick: () => roomAct("allin") });
    const actionBar = el("div", { class: "poker-actions mt-2 d-flex align-items-center gap-2 flex-wrap" },
        btnFold, btnCheck, btnCall, btnRaise, amount, btnAllin,
        el("span", { class: "small text-secondary", text: "加注到 = 本街总投入" }));

    // 买入表单（未入座时显示）
    const buyinInput = el("input", { class: "form-control form-control-sm", type: "number", min: 0, step: 1 });
    const btnSit = el("button", { class: "btn btn-sm btn-success", text: "买入入座", onClick: () => roomSit(buyinInput.value) });
    const buyinNote = el("span", { class: "small text-secondary", text: "" });
    const buyinBox = el("div", { class: "poker-buyin mt-2 d-flex align-items-center gap-2 flex-wrap" },
        el("span", { class: "small", text: "买入：" }), buyinInput, btnSit, buyinNote);

    // 结算 / 日志 / 历史
    const resultArea = el("div", { class: "poker-result mt-2" });
    const logArea = el("div", { class: "poker-log mt-2 small" });
    const historyArea = el("div", { class: "poker-history mt-3 small text-secondary" });

    const panel = el("div", { class: "game-panel" },
        el("div", { class: "d-flex align-items-center gap-2 flex-wrap" },
            el("h3", { class: "game-title mb-0", text: "♠ 德州扑克 · 多人对战" }),
            badgeHand, badgeOnline, phaseName,
            el("button", { class: "btn btn-sm btn-outline-light", text: "🃏 单人德州（对庄）",
                onClick: () => { stopRoomPolling(); switchGame("holdem"); } }),
            el("button", { class: "btn btn-sm btn-outline-warning", text: "🚪 离开房间",
                onClick: leavePokerRoom })),
        phaseBar, seatsArea, boardArea, mineArea, buyinBox, actionBar, resultArea, logArea, historyArea);
    container.append(panel);

    Object.assign(ctl, {
        badgeHand, badgeOnline, phaseName, phaseCount, phaseFill,
        seatsArea, boardZone, potBox, mineZone, mineInfo,
        buyinBox, buyinInput, buyinNote,
        actionBar, btnFold, btnCheck, btnCall, btnRaise, btnAllin, amount,
        resultArea, logArea, historyArea,
        renderedHand: -1, renderedBoardLen: -1,
    });
    return ctl;
}


function startRoomPolling() {
    pollRoom();
    roomPollTimer = setInterval(pollRoom, ROOM_POLL_MS);
    roomTickTimer = setInterval(tickRoomCountdown, ROOM_TICK_MS);
}

async function pollRoom() {
    const ctl = roomCtl;
    if (!ctl) return;
    try {
        const st = await ctl.Api.get(`/api/rooms/${ctl.rid}`);
        if (!st.ok) {
            ctl.showToast(st.error || "房间不可用", "error");
            stopRoomPolling();
            return;
        }
        if (roomCtl === ctl) applyRoomState(ctl, st);
    } catch (e) {
        // 网络抖动：保持倒计时继续走，下一轮再试
    }
}

function tickRoomCountdown() {
    if (!roomCtl) return;
    roomLocalLeft = Math.max(0, roomLocalLeft - ROOM_TICK_MS / 1000);
    renderRoomPhase(roomCtl);
}

function applyRoomState(ctl, st) {
    const r = st.room;
    ctl.meta = r;
    roomLocalLeft = r.seconds_left;
    ctl.badgeHand.textContent = r.hand_no > 0 ? `第 ${r.hand_no} 手` : "尚未开局";
    ctl.badgeOnline.textContent = `在线 ${r.online}`;
    renderRoomPhase(ctl);
    renderRoomSeats(ctl, r);
    renderBoard(ctl, r);
    renderMine(ctl, r);
    renderActions(ctl, r);
    renderResults(ctl, r);
    renderLog(ctl, r);
    renderHistory(ctl, r);
}

function renderRoomPhase(ctl) {
    const r = ctl.meta;
    if (!r) return;
    ctl.phaseName.textContent = r.phase_name || r.phase;
    ctl.phaseName.className = "badge " + (ROOM_PHASE_BADGE[r.phase] || "text-bg-secondary");
    const who = r.actor ? `轮到 ${r.actor}` : "等待玩家";
    ctl.phaseCount.textContent = r.phase === "waiting"
        ? `满 2 人自动开局（当前 ${r.seats_taken} 人）`
        : `${who} · ${roomLocalLeft.toFixed(1)}s`;
    const total = r.action_seconds || 25;
    const ratio = Math.max(0, Math.min(1, roomLocalLeft / total));
    ctl.phaseFill.style.width = (ratio * 100).toFixed(1) + "%";
}


function renderRoomSeats(ctl, r) {
    ctl.seatsArea.innerHTML = "";
    const grid = el("div", { class: "poker-seat-grid" });
    for (const s of r.seats) {
        const tags = [];
        if (s.is_dealer) tags.push("庄");
        if (s.is_sb) tags.push("小盲");
        if (s.is_bb) tags.push("大盲");
        const status = s.folded ? "已弃牌" : s.all_in ? "全下" : s.in_hand ? "进行中" : "等待中";
        const cards = (s.cards && s.cards.length) ? s.cards.join(" ")
            : (s.revealed && s.revealed.length) ? `亮牌 ${s.revealed.join(" ")}`
            : s.dealt ? "🂠 × " + s.cards_count : "";
        const actorCls = s.is_actor ? " poker-seat-actor" : "";
        const mineCls = (s.cards && s.cards.length) ? " poker-seat-mine" : "";
        grid.append(el("div", { class: `poker-seat${actorCls}${mineCls}` },
            el("div", { class: "d-flex align-items-center gap-1 flex-wrap" },
                el("span", { class: "fw-semibold", text: s.username }),
                tags.length ? el("span", { class: "badge text-bg-dark", text: tags.join(" ") }) : null,
                s.online ? null : el("span", { class: "badge text-bg-secondary", text: "离线" }),
                s.leaving ? el("span", { class: "badge text-bg-warning", text: "离桌中" }) : null),
            el("div", { class: "small", text: `筹码 ${s.stack}` }),
            el("div", { class: "small text-warning", text: s.street_bet ? `本街 ${s.street_bet} · 累计 ${s.invested}` : `累计 ${s.invested}` }),
            el("div", { class: "small text-secondary", text: `${status}${cards ? " · " + cards : ""}${s.last_action ? " · " + s.last_action : ""}` })));
    }
    ctl.seatsArea.append(grid);
}

function renderBoard(ctl, r) {
    // 只在换手 / 公共牌变化时重画，避免每 0.8s 重播发牌动画
    if (ctl.renderedHand === r.hand_no && ctl.renderedBoardLen === r.board.length) return;
    const isNewHand = ctl.renderedHand !== r.hand_no;
    ctl.renderedHand = r.hand_no;
    ctl.renderedBoardLen = r.board.length;
    if (isNewHand) ctl.boardZone.innerHTML = "";
    while (ctl.boardZone.children.length > r.board.length) {
        ctl.boardZone.removeChild(ctl.boardZone.lastChild);
    }
    while (ctl.boardZone.children.length < r.board.length) {
        dealCardInto(ctl.boardZone, r.board[ctl.boardZone.children.length]);
    }
    ctl.potBox.textContent = `底池 ${r.pot}`;
}

function renderMine(ctl, r) {
    const m = r.me || {};
    if (!m.seated) {
        ctl.mineZone.innerHTML = "";
        ctl.mineInfo.textContent = "未入座：先买入即可参与下一手。";
        return;
    }
    ctl.mineZone.innerHTML = "";
    for (const c of m.cards || []) dealCardInto(ctl.mineZone, c);
    const parts = [`筹码 ${m.stack}`];
    if (m.in_hand) parts.push(`本街 ${m.street_bet}`, `累计 ${m.invested}`);
    if (m.folded) parts.push("已弃牌");
    if (m.all_in) parts.push("全下");
    if (m.leaving) parts.push("离桌中（本手结束兑现）");
    ctl.mineInfo.textContent = parts.join(" · ");
}


function renderActions(ctl, r) {
    const m = r.me || {};
    const seated = !!m.seated;
    ctl.buyinBox.style.display = seated ? "none" : "";
    ctl.actionBar.style.display = seated ? "" : "none";
    if (!seated) {
        if (r.min_buyin != null) {
            ctl.buyinInput.min = r.min_buyin;
            ctl.buyinInput.max = r.max_buyin;
            ctl.buyinInput.step = r.buyin_step || 100;
            if (!ctl.buyinInput.value) ctl.buyinInput.value = r.min_buyin;
            ctl.buyinNote.textContent =
                `${r.min_buyin} ~ ${r.max_buyin}（步长 ${r.buyin_step}）· 盲注 ${r.small_blind}/${r.big_blind}`;
        }
        return;
    }
    const can = !!m.can_act;
    ctl.btnFold.disabled = !can;
    ctl.btnCheck.disabled = !(can && m.can_check);
    ctl.btnCall.disabled = !(can && m.can_call);
    ctl.btnCall.textContent = m.can_call ? `跟注 ${m.to_call}` : "跟注";
    ctl.btnRaise.disabled = !(can && m.can_raise);
    ctl.btnAllin.disabled = !(can && m.can_all_in);
    ctl.amount.disabled = !can;
    if (can && m.can_raise) {
        ctl.amount.min = m.min_raise_to;
        ctl.amount.max = m.max_raise_to;
        ctl.amount.step = r.big_blind;
        if (parseInt(ctl.amount.value, 10) < m.min_raise_to || parseInt(ctl.amount.value, 10) > m.max_raise_to) {
            ctl.amount.value = m.min_raise_to;
        }
    }
}

function renderResults(ctl, r) {
    ctl.resultArea.innerHTML = "";
    const res = r.last_result;
    if (!res) return;
    ctl.resultArea.append(el("div", { class: "small text-warning", text: `第 ${res.hand_no} 手：${res.summary || ""}` }));
    for (const p of res.pots || []) {
        const cls = p.net > 0 ? "text-success" : p.net < 0 ? "text-danger" : "text-secondary";
        ctl.resultArea.append(el("div", { class: `small ${cls}`,
            text: `${p.username}：投入 ${p.invested} → 收回 ${p.returned}（净 ${p.net > 0 ? "+" : ""}${p.net}）` }));
    }
}

function renderLog(ctl, r) {
    ctl.logArea.innerHTML = "";
    for (const line of (r.log || []).slice(-12).reverse()) {
        ctl.logArea.append(el("div", { class: "history-row", text: line }));
    }
}

function renderHistory(ctl, r) {
    ctl.historyArea.innerHTML = "";
    const rows = r.history || [];
    if (!rows.length) return;
    ctl.historyArea.append(el("div", { class: "fw-semibold", text: "最近手牌" }));
    for (const h of rows.slice(0, 6)) {
        ctl.historyArea.append(el("div", { class: "history-row", text: h.summary || h }));
    }
}

/* ------------------------------------------------------------------
   玩家操作
------------------------------------------------------------------ */
async function roomSit(buyin) {
    const ctl = roomCtl;
    if (!ctl) return;
    const value = parseInt(buyin, 10);
    if (!Number.isFinite(value) || value <= 0) {
        ctl.showToast("请输入有效的买入金额", "error");
        return;
    }
    try {
        const st = await ctl.Api.post(`/api/rooms/${ctl.rid}/sit`, { buyin: value });
        if (!st.ok) {
            ctl.showToast(st.error || "入座失败", "error");
            return;
        }
        ctl.showToast(`已入座，买入 ${value} 积分`, "success");
        if (typeof refreshStats === "function") refreshStats();
        if (roomCtl === ctl) applyRoomState(ctl, st);
    } catch (e) {
        ctl.showToast(e.message || "入座失败", "error");
    }
}

async function roomAct(action, amount) {
    const ctl = roomCtl;
    if (!ctl) return;
    const body = { action };
    if (action === "raise" || action === "bet") body.amount = Number(amount) || 0;
    try {
        const st = await ctl.Api.post(`/api/rooms/${ctl.rid}/act`, body);
        if (!st.ok) {
            ctl.showToast(st.error || "行动被拒绝", "error");
            return;
        }
        if (typeof refreshStats === "function") refreshStats();
        if (roomCtl === ctl) applyRoomState(ctl, st);
    } catch (e) {
        ctl.showToast(e.message || "行动失败", "error");
    }
}

