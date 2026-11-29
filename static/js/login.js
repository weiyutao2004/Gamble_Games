async function post(url, body) {
    const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
    });
    return r.json();
}

function showError(msg) {
    const box = document.getElementById("login-error");
    box.textContent = "⚠️ " + msg;
    box.style.display = "block";
}

function enter() { location.href = "/"; }

document.getElementById("form-login").addEventListener("submit", async (e) => {
    e.preventDefault();
    document.getElementById("login-error").style.display = "none";
    const r = await post("/api/auth/login", {
        username: document.getElementById("login-username").value,
        password: document.getElementById("login-password").value,
    });
    if (r.ok) enter(); else showError(r.error || "登录失败");
});

document.getElementById("form-register").addEventListener("submit", async (e) => {
    e.preventDefault();
    document.getElementById("login-error").style.display = "none";
    const pw = document.getElementById("reg-password").value;
    const pw2 = document.getElementById("reg-password2").value;
    if (pw !== pw2) return showError("两次输入的密码不一致");
    const r = await post("/api/auth/register", {
        username: document.getElementById("reg-username").value,
        password: pw,
    });
    if (r.ok) enter(); else showError(r.error || "注册失败");
});
