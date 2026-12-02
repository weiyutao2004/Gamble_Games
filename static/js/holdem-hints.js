/* In-hand draw odds based on the visible hand and board. */
function buildHoldemHintPanel(api, equityArea = null, onDenied = null) {
    const draws = el("div", { class: "holdem-draw-odds", "aria-live": "polite" });
    const panel = el("details", { class: "holdem-hint", hidden: "" },
        el("summary", { text: tr("概率研究提示") }), draws, equityArea);
    let snapshot = null;
    let requested = null;
    let generation = 0;

    function resetDraws() {
        generation++;
        requested = null;
        draws.replaceChildren();
    }

    function update(cards, board, allowed) {
        const next = allowed && cards?.length === 2 ? JSON.stringify([cards, board]) : null;
        panel.hidden = !next;
        if (!next) panel.open = false;
        if (snapshot === next) return;
        snapshot = next;
        resetDraws();
        if (panel.open) load();
    }

    function waitForBoard() {
        snapshot = null;
        resetDraws();
        if (panel.open) draws.textContent = tr("牌局更新中…");
    }

    async function load() {
        if (!panel.open || panel.hidden || !snapshot || requested === snapshot) return;
        requested = snapshot;
        const id = ++generation;
        const [cards, board] = JSON.parse(snapshot);
        if (board.length < 3 || board.length > 4) {
            draws.textContent = tr(board.length < 3 ? "翻牌后可查看听牌概率。" : "公共牌已发完。");
            return;
        }
        draws.textContent = tr("加载中……");
        const current = () => id === generation && panel.open && !panel.hidden && panel.isConnected;
        try {
            const query = new URLSearchParams({ hand: cards.join(" "), board: board.join(" ") });
            const response = await api.get("/api/research/holdem_draws?" + query);
            if (!current()) return;
            if (response.code === 403) {
                update([], [], false);
                onDenied?.();
                return;
            }
            if (!response.ok) throw new Error(response.error);
            renderHoldemDrawOdds(draws, response.data);
        } catch (error) {
            if (!current()) return;
            const retry = el("button", { class: "btn btn-sm btn-outline-light", type: "button",
                text: tr("重试概率估算"), onClick: () => { resetDraws(); load(); } });
            draws.replaceChildren(el("p", { class: "small mb-2", text: error.message || tr("加载失败") }), retry);
        }
    }

    panel.addEventListener("toggle", () => {
        if (panel.open) load();
        else resetDraws();
    });
    return { panel, update, waitForBoard };
}

function renderHoldemDrawOdds(container, data) {
    const flop = data.street === "flop";
    const names = { flush: "同花", straight: "顺子" };
    const headers = ["牌型", "补牌数", flop ? "转牌命中" : "河牌命中"];
    if (flop) headers.push("到河牌累计");
    const percent = (value) => `${(value * 100).toFixed(1)}%`;
    const rows = data.rows.map((row) => {
        const name = tr(names[row.kind]);
        const label = !row.made && row.outs === 0 && row.by_river > 0 ? tr`后门${name}` : name;
        const stats = row.made ? ["—", tr("已成牌")] : [String(row.outs), percent(row.next_card)];
        if (flop) stats.push(row.made ? "—" : percent(row.by_river));
        return el("tr", {}, el("th", { scope: "row", text: label }),
            ...stats.map((value) => el("td", { text: value })));
    });
    container.replaceChildren(
        el("h3", { class: "h6 mb-2", text: tr("听牌概率") }),
        el("table", { class: "holdem-draw-table" },
            el("thead", {}, el("tr", {}, ...headers.map((title) => el("th", { scope: "col", text: tr(title) })))),
            el("tbody", {}, ...rows)),
        el("p", { class: "holdem-draw-note",
            text: tr`从 ${data.unseen} 张未知牌中精确枚举。这里显示成牌概率，胜率还取决于对手手牌。` }));
}
