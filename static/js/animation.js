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
    return new Promise((res) => setTimeout(res, ms));
}

// 发牌：向 zoneEl（.cards 容器）追加一张牌，带 "deal-in" 进场动画
function dealCardInto(zoneEl, card, hidden = false) {
    const red = card !== "?" && /[♥♦]/.test(card);
    const p = el("div", {
        class: "p-card deal-in" + (red ? " red" : "") + (hidden ? " hidden" : ""),
        text: card,
    });
    zoneEl.appendChild(p);
    return p;
}

// 翻牌：把代表暗牌的占位元素替换为真实牌面元素
function revealFromBack(zoneEl, card) {
    const hiddenCards = [...zoneEl.querySelectorAll(".p-card.hidden")];
    if (hiddenCards.length) {
        const target = hiddenCards[0];
        target.className = "p-card flip-in" + (/[♥♦]/.test(card) ? " red" : "");
        target.textContent = card;
        return target;
    }
    return dealCardInto(zoneEl, card);
}

// 骰盅：返回一个不断晃动的骰盅元素（用于 shake 步骤）
function shakeCup() {
    return el("div", { class: "dice-cup shake", text: "🎲" });
}

// 骰子槽：把 symbol（⚀..⚅）放进指定槽位
function diceInto(slotEl, symbol) {
    slotEl.textContent = symbol;
    slotEl.classList.remove("die-placeholder", "rolling");
    slotEl.classList.add("roll-in");
    return slotEl;
}

// 老虎机列：把一列（3 个符号）填进某一列容器
function slotReel(colEl, symbols, spinning = false) {
    colEl.innerHTML = "";
    for (const s of symbols) {
        const cell = el("div", { class: "slot-cell" + (spinning ? " reeling" : " reel-stop"), text: s });
        colEl.appendChild(cell);
    }
    return colEl;
}

// 轮盘圆盘：生成一个带数字的旋转圆盘（CSS .roulette-disc 负责转圈动画）
function rouletteDisc(redNumbers) {
    const disc = el("div", { class: "roulette-disc spinning" });
    for (let n = 0; n <= 36; n++) {
        const col = n === 0 ? "green" : redNumbers.includes(n) ? "red" : "dark";
        disc.appendChild(el("span", { class: `rp-${col}`, text: n }));
        disc.appendChild(el("span", { class: `rp-${col}`, text: n }));
    }
    return disc;
}
