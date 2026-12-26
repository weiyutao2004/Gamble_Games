/* ============================================================
   animation.js —— 前端动画工具库（无外部依赖）
   ------------------------------------------------------------
   提供：
   - sleep()               延时（Promise）
   - dealCardInto()        往某个牌区添加一张牌（带发牌动画 class）
   - revealFromBack()      牌面翻牌效果（将隐藏牌变成明牌）
   - shakeCup()            骰盅晃动动画
   - diceInto()            把骰子放进指定槽位
   - rouletteDisc()        生成一个旋转的轮盘圆盘
   - slotReel()            老虎机某一列的滚动填充
   ============================================================ */

function sleep(ms) {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return Promise.resolve();
    return new Promise((res) => setTimeout(res, ms));
}

// 发牌：向 zoneEl（.cards 容器）追加一张牌，带 "deal-in" 进场动画
function dealCardInto(zoneEl, card, hidden = false) {
    const red = card !== "?" && /[♥♦]/.test(card);
    const p = el("div", {
        class: "p-card deal-in" + (red ? " red" : "") + (hidden ? " hidden" : ""),
        text: card,
    });
    if (!hidden) paintCard(p, card);
    zoneEl.appendChild(p);
    return p;
}

function paintCard(node, card) {
    // Keep the complete value in the DOM for screen readers and hand comparisons.
    node.textContent = card;
    node.dataset.rank = card.slice(0, -1);
}

// 翻牌：把代表暗牌的占位元素替换为真实牌面元素
function revealFromBack(zoneEl, card) {
    const hiddenCards = [...zoneEl.querySelectorAll(".p-card.hidden")];
    if (hiddenCards.length) {
        const target = hiddenCards[0];
        target.className = "p-card flip-in" + (/[♥♦]/.test(card) ? " red" : "");
        paintCard(target, card);
        return target;
    }
    return dealCardInto(zoneEl, card);
}

// 骰盅：返回一个不断晃动的骰盅元素（用于 shake 步骤）
function shakeCup() {
    return el("div", { class: "dice-cup shake", "aria-hidden": "true" });
}

// 骰子槽：把 symbol（⚀..⚅）放进指定槽位
function diceInto(slotEl, symbol) {
    slotEl.textContent = symbol;
    if (slotEl.parentElement?.firstElementChild === slotEl) {
        slotEl.closest(".game-stage")?.querySelector(".dice-cup")?.classList.remove("shake");
    }
    slotEl.classList.remove("die-placeholder", "rolling");
    slotEl.classList.add("roll-in");
    return slotEl;
}

// 老虎机列：把一列（3 个符号）填进某一列容器
function slotReel(colEl, symbols, spinning = false) {
    colEl.innerHTML = "";
    for (const s of symbols) {
        const cell = el("div", { class: "slot-cell" + (spinning ? " reeling" : ""), "data-symbol": s, text: s });
        colEl.appendChild(cell);
    }
    return colEl;
}

const EUROPEAN_WHEEL = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23,
    10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26];

function rouletteDisc(redNumbers, spinning = true, target = 0) {
    const slice = 360 / EUROPEAN_WHEEL.length;
    const colors = EUROPEAN_WHEEL.map((number, index) => {
        const color = number === 0 ? "#27604b" : redNumbers.includes(number) ? "#8e3640" : "#1d2427";
        return `${color} ${index * slice}deg ${(index + 1) * slice}deg`;
    });
    const rotation = 1440 - Math.max(0, EUROPEAN_WHEEL.indexOf(target)) * slice;
    return el("div", { class: spinning ? "roulette-disc spinning" : "roulette-disc", "aria-hidden": "true",
        style: `--wheel-colors: ${colors.join(",")}; --wheel-rotation: ${rotation}deg; --wheel-start: ${-slice / 2}deg` },
        ...EUROPEAN_WHEEL.map((number, index) => el("span", {
            text: number, style: `--wheel-angle: ${index * slice}deg`,
        })));
}
