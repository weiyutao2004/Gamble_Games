/* ============================================================
   admin.js —— 管理员面板（独立页面，不加载 main.js）
   ------------------------------------------------------------
   职责：
   1. HTTP 封装（401 -> 跳登录页；403 -> 提示权限不足）
   2. 拉取 /api/admin/overview + /api/admin/users 并渲染
   3. 行内操作：提权/降级、重置、删存档、删账号
   4. 超级管理员（赌场开设者）额外拥有「注资」：从赌场账户支出积分给玩家，
      注资必须归还（玩家在借贷弹窗归还）；普通管理员没有该权限。
   ============================================================ */
console.log("[casino] admin.js loaded");

const Api = {
    async request(url, method, body) {
        const opts = { method };
        if (body !== undefined) {
            opts.headers = { "Content-Type": "application/json" };
            opts.body = JSON.stringify(body || {});
        }
        const r = await fetch(url, opts);
        if (r.status === 401) { location.href = "/login"; throw new Error(tr("登录已过期")); }
        const data = await r.json().catch(() => ({ ok: false, error: tr("响应不是合法 JSON") }));
        if (r.status === 403) {
            showToast(tr("需要管理员权限：") + (data.error || ""), "error");
            throw new Error(tr("需要管理员权限"));
        }
        return { status: r.status, data };
    },
    get(url) { return this.request(url, "GET"); },
    post(url, body) { return this.request(url, "POST", body === undefined ? {} : body); },
    del(url) { return this.request(url, "DELETE", undefined); },
};

// 当前登录者是否超级管理员（赌场开设者）：由 /api/admin/overview 决定，
// 决定「注资」列是否可操作（普通管理员只读）。
let IS_SUPER = false;

// 供测试 / 控制台调试：强制切换超级管理员视图
function setSuperMode(on) { IS_SUPER = !!on; }

// ---------- 轻量 DOM 构建（与 main.js 相同风格） ----------
function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
        if (k === "class") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k.startsWith("on")) node.addEventListener(k.slice(2).toLowerCase(), v);
        else node.setAttribute(k, v);
    }
    for (const c of children) {
        if (c == null) continue;
        node.append(c.nodeType ? c : document.createTextNode(c));
    }
    return node;
}

function Num(n) { return n == null ? "--" : Number(n).toLocaleString(); }

// ---------- 汇总卡片 ----------
async function loadOverview() {
    const { data } = await Api.get("/api/admin/overview");
    if (!data.ok) return showToast(data.error || tr("加载汇总失败"), "error");
    const o = data.overview;
    IS_SUPER = !!data.is_super_admin;         // 赌场开设者才显示可用的「注资」列
    const nameBox = document.getElementById("admin-name");
    nameBox.textContent = data.admin;
    if (IS_SUPER) nameBox.append(el("span", { class: "badge text-bg-warning ms-1", text: tr("赌场开设者") }));

    const box = document.getElementById("overview-cards");
    box.innerHTML = "";
    const casino = o.casino_credits;
    const cards = [
        [tr("账号总数"), o.accounts, ""],
        [tr("管理员"), o.admins, "text-info"],
        [tr("超级管理员"), o.super_admins, "text-info"],
        [tr("有存档玩家"), o.players_with_save, ""],
        // 负数 = 赌场对玩家总体亏损（正常记账），不是「破产」；赌场账户不参与破产判定
        [tr("赌场账户余额"), casino == null ? tr("未引导") : Num(casino),
         casino < 0 ? "text-danger" : "text-success",
         tr("负数表示赌场对玩家总体亏损（正常记账）。赌场账户是庄家，不参与破产判定，也不参与排行榜。")],
        [tr("未归还注资"), Num(Math.round(o.injection_outstanding || 0)), o.injection_outstanding ? "text-warning" : ""],
        [tr("全服积分合计"), Num(o.total_credits), "text-warning"],
        [tr("全服欠款合计"), Num(Math.round(o.total_outstanding)), "text-danger"],
        [tr("全服总局数"), Num(o.total_games), ""],
        [tr("破产人数"), o.bankrupt, o.bankrupt ? "text-danger" : "",
         tr("仅统计普通玩家/管理员的资不抵债；赌场账户（庄家）负余额不算破产。")],
        [tr("进行中对局"), o.in_progress, o.in_progress ? "text-info" : ""],
    ];
    for (const [label, value, cls, title] of cards) {
        box.append(el("div", { class: "col-6 col-md-3 col-xl-2" },
            el("div", { class: "card edge-card h-100" },
                el("div", { class: "card-body py-2" },
                    el("div", { class: "small text-secondary", title: title || "", text: label }),
                    el("div", { class: `fw-bold fs-5 ${cls}`, text: value })))));
    }
}

// ---------- 用户表 ----------
function roleBadge(role) {
    if (role === "superadmin") {
        return el("span", { class: "badge text-bg-warning", text: tr("庄家") });
    }
    return role === "admin"
        ? el("span", { class: "badge text-bg-info", text: tr("管理员") })
        : el("span", { class: "badge text-bg-secondary", text: tr("玩家") });
}

function renderRows(users, adminName) {
    const body = document.getElementById("users-body");
    body.innerHTML = "";
    if (!users.length) {
        body.append(el("tr", {}, el("td", { colspan: 14, class: "text-secondary small", text: tr("暂无账号。") })));
        return;
    }
    users.forEach((u, i) => {
        const isSelf = u.username === adminName;
        const isAdmin = u.role === "admin";
        const isSuper = u.role === "superadmin";     // 赌场账户：不可降级 / 重置 / 删档 / 删号
        const canInject = IS_SUPER && !isSuper;      // 只有超级管理员能注资（且不能给自己注资）

        const amountInput = el("input", {
            type: "number", class: "form-control form-control-sm", style: "width:110px",
            value: "1000", min: "1", max: "100000000",
        });

        const statusBits = [];
        if (!u.has_save) statusBits.push(el("span", { class: "badge text-bg-dark", text: tr("无存档") }));
        if (u.in_progress) statusBits.push(el("span", { class: "badge text-bg-info", text: tr("对局中") }));
        if (u.bankrupt) statusBits.push(el("span", { class: "badge text-bg-danger", text: tr("破产") }));
        if (isSuper) statusBits.push(el("span", { class: "badge text-bg-warning", text: tr("赌场账户") }));
        if (isSelf) statusBits.push(el("span", { class: "badge text-bg-warning", text: tr("本账号") }));

        const actions = [];
        if (isSuper) {
            actions.push(el("span", { class: "small text-secondary", text: tr("庄家账号：不可降级 / 重置 / 删除") }));
        } else {
            actions.push(el("button", {
                class: "btn btn-sm " + (isAdmin ? "btn-outline-secondary" : "btn-outline-info"),
                text: isAdmin ? tr("降级") : tr("提权"),
                onClick: () => setRole(u.username, isAdmin ? "player" : "admin"),
            }));
            actions.push(el("button", {
                class: "btn btn-sm btn-outline-warning", text: tr("重置"),
                onClick: () => resetUser(u.username),
            }));
            actions.push(el("button", {
                class: "btn btn-sm btn-outline-danger", text: tr("删存档"),
                onClick: () => deleteSave(u.username),
            }));
            if (!isSelf) {
                actions.push(el("button", {
                    class: "btn btn-sm btn-danger", text: tr("删账号"),
                    onClick: () => deleteUser(u.username),
                }));
            }
        }

        // 注资列：超级管理员可对玩家注资；普通管理员只读；庄家账号无意义
        let injectCell;
        if (canInject) {
            injectCell = el("div", { class: "d-inline-flex align-items-center gap-1" },
                amountInput,
                el("button", {
                    class: "btn btn-sm btn-outline-warning", text: tr("注资"),
                    onClick: () => injectCredits(u.username, amountInput.value),
                }));
        } else {
            injectCell = el("span", { class: "small text-secondary", text: isSuper ? "—" : tr("无权限") });
        }

        const injection = u.injection_outstanding || 0;
        body.append(el("tr", {},
            el("td", { class: "text-secondary small", text: i + 1 }),
            el("td", { class: "fw-semibold" }, u.username,
                u.created_at ? el("div", { class: "small text-secondary", text: u.created_at }) : null),
            el("td", {}, roleBadge(u.role)),
            el("td", { class: "text-end text-warning", text: Num(u.credits) }),
            el("td", { class: "text-end " + (u.outstanding > 0 ? "text-danger" : "text-secondary"), text: Num(Math.round(u.outstanding)) }),
            el("td", { class: "text-end " + (injection > 0 ? "text-warning fw-bold" : "text-secondary"), text: injection > 0 ? Num(Math.round(injection)) : "—" }),
            el("td", { class: "text-end " + (u.equity < 0 ? "text-danger fw-bold" : ""), text: Num(Math.round(u.equity)) }),
            el("td", { class: "text-end", text: u.games_played }),
            el("td", { class: "text-end", text: (u.win_rate * 100).toFixed(1) + "%" }),
            el("td", { class: "text-end " + (u.net > 0 ? "text-success" : u.net < 0 ? "text-danger" : ""), text: Num(u.net) }),
            el("td", { class: "text-center" }, ...statusBits),
            el("td", { class: "text-center" }, researchAccessControl(u)),
            el("td", { class: "text-center" }, injectCell),
            el("td", { class: "text-center" },
                el("div", { class: "d-inline-flex gap-1 flex-wrap justify-content-center" }, ...actions))));
    });
}

function researchAccessControl(user) {
    if (user.role === "admin" || user.role === "superadmin") {
        return el("span", { class: "badge text-bg-secondary", text: tr("管理员默认允许") });
    }
    let enabled = user.research_access === true;
    const button = el("button", {
        type: "button",
        role: "switch",
        "aria-label": tr`概率研究权限：${user.username}`,
        onClick: async () => {
            button.disabled = true;
            try {
                const url = `/api/admin/users/${encodeURIComponent(user.username)}/research-access`;
                const { data } = await Api.post(url, { enabled: !enabled });
                if (!data.ok) {
                    showToast(data.error || tr("无法保存概率研究权限"), "error");
                    return;
                }
                enabled = data.research_access;
                updateControl();
                showToast(tr("概率研究权限已更新"), "success");
            } catch (error) {
                if (error.message !== tr("登录已过期") && error.message !== tr("需要管理员权限")) {
                    showToast(tr("无法保存概率研究权限"), "error");
                }
            } finally {
                button.disabled = false;
            }
        },
    });
    function updateControl() {
        button.className = `btn btn-sm ${enabled ? "btn-outline-success" : "btn-outline-secondary"}`;
        button.textContent = enabled ? tr("已允许") : tr("未允许");
        button.setAttribute("aria-checked", String(enabled));
    }
    updateControl();
    return button;
}

async function loadUsers(usersFromResponse) {
    if (usersFromResponse) {
        const adminName = document.getElementById("admin-name").textContent;
        renderRows(usersFromResponse, adminName);
        return;
    }
    const { data } = await Api.get("/api/admin/users");
    if (!data.ok) return showToast(data.error || tr("加载账号失败"), "error");
    document.getElementById("admin-name").textContent = data.admin;
    renderRows(data.users || [], data.admin);
}

// ---------- 具体操作 ----------
async function afterMutation(resp, okText) {
    if (!resp.data.ok) return showToast(resp.data.error || tr("操作失败"), "error");
    showToast(okText || tr("操作成功"), "success");
    await loadUsers(resp.data.users);
    await loadOverview();
}

async function setRole(username, role) {
    const msg = role === "admin" ? tr`确定把 ${username} 提升为管理员？` : tr`确定把 ${username} 降级为普通玩家？`;
    if (!confirm(msg)) return;
    await afterMutation(await Api.post(`/api/admin/users/${encodeURIComponent(username)}/role`, { role }),
        tr`已${role === "admin" ? tr("提升") : tr("降级")}：${username}`);
}

async function injectCredits(username, rawAmount) {
    const amount = parseInt(rawAmount, 10);
    if (!Number.isFinite(amount) || amount <= 0) return showToast(tr("注资金额必须是正整数"), "error");
    if (!confirm(tr`从赌场账户注资 ${amount} 积分给 ${username}？\n\n注资必须归还：该玩家需在「借贷」弹窗里归还，否则会被排到排行榜末尾。`)) return;
    const resp = await Api.post(`/api/admin/users/${encodeURIComponent(username)}/inject`, { amount });
    if (!resp.data.ok) return showToast(resp.data.error || tr("注资失败"), "error");
    showToast(resp.data.message || tr`已注资 ${amount} 积分`, "success");
    await loadUsers(resp.data.users);
    await loadOverview();
}

async function resetUser(username) {
    if (!confirm(tr`重置 ${username} 的积分与统计？将同时清空其借款和进行中的对局。`)) return;
    await afterMutation(await Api.post(`/api/admin/users/${encodeURIComponent(username)}/reset`), tr`已重置：${username}`);
}

async function deleteSave(username) {
    if (!confirm(tr`删除 ${username} 的存档？账号保留，下次登录重新发放初始积分。`)) return;
    await afterMutation(await Api.del(`/api/admin/users/${encodeURIComponent(username)}/save`), tr`已删除存档：${username}`);
}

async function deleteUser(username) {
    if (!confirm(tr`删除账号 ${username}？将同时删除其存档与借款记录，且不可恢复！`)) return;
    await afterMutation(await Api.del(`/api/admin/users/${encodeURIComponent(username)}`), tr`已删除账号：${username}`);
}

// ---------- Toast / 错误提示 ----------
function showToast(text, type = "success") {
    const area = document.getElementById("toast-area");
    const t = el("div", {
        class: `toast align-items-center border-0 ${type === "error" ? "text-bg-danger" : type === "info" ? "text-bg-secondary" : "text-bg-success"}`,
        role: "alert",
    }, el("div", { class: "d-flex" },
        el("div", { class: "toast-body", text }),
        el("button", { type: "button", class: "btn-close btn-close-white me-2 m-auto", onClick: () => t.remove() })));
    area.append(t);
    if (typeof bootstrap !== "undefined") {
        bootstrap.Toast.getOrCreateInstance(t, { delay: 4000 }).show();
        t.addEventListener("hidden.bs.toast", () => t.remove());
    } else {
        setTimeout(() => t.remove(), 4000);
    }
}

function showFatal(msg) {
    const bar = document.getElementById("fatal-bar");
    bar.textContent = "⚠️ " + msg;
    bar.style.display = "block";
}

// ---------- 初始化 ----------
async function loadAll() {
    try {
        await loadOverview();
        await loadUsers();
    } catch (err) {
        showFatal(tr("加载管理数据失败：") + err.message);
    }
}

async function init() {
    document.getElementById("btn-refresh").addEventListener("click", loadAll);
    document.getElementById("btn-logout").addEventListener("click", async () => {
        if (!confirm(tr("确定退出登录吗？进行中的对局将被放弃。"))) return;
        await Api.post("/api/auth/logout");
        location.href = "/login";
    });
    await loadAll();
}

window.addEventListener("unhandledrejection", (e) => showFatal(tr("请求失败：") + String(e.reason)));
window.addEventListener("DOMContentLoaded", init);
