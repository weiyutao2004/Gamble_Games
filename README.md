# 🎰 赌场游戏模拟器 — 纯学习与娱乐用途

一个 **Python Flask 后端 + 原生 JavaScript / Bootstrap 5 前端** 的**多用户**网页应用，使用**虚拟积分**、不涉及任何真实金钱。
支持 **百家乐、骰宝、二十一点、轮盘、扑克（梭哈）、老虎机、电子梭哈、德州扑克** 八款游戏，并内置 **多笔虚拟借贷 + 破产结算** 系统，自带积分统计/胜率报表与逐局过程动画；另有一张 **🃏 德州扑克多人对战桌**（玩家互相对赌）。
每位玩家**注册/登录自己的账号**，积分、借贷与进行中的牌局互相隔离；管理员另有 **`/admin` 管理面板**（账号列表、提权/降级、重置、删存档/删账号），超级管理员（赌场开设者）可对玩家**注资**（须归还）。

> ⚠️ 仅用于 **编程学习与娱乐**，绝无真实博彩内容。所有赔率均为模拟。

---

- 🃏 **扑克逐张亮牌**：玩家与庄家五张牌逐张发出并展示，过程清晰。
- 🏦 **虚拟借贷系统 **：
  - **贷款额度 = 当前总积分的 50%**；
  - 支持 **多笔借款累计**（每笔有独立编号）；
  - 支持 **部分还款 / 全额还款**（优先偿还最早一笔）；
  - **破产判定**：净资产（积分 − 累计欠款）< 0 即破产，破产后禁止下注，需先还款恢复（赌场账户负余额不算破产）。
- ▶️ **一键启动**：Windows 用户直接运行 `start.ps1` 即可启动并自动打开浏览器。
- 🎬 **分步过程动画**：百家乐/骰宝/轮盘/老虎机/扑克逐张、逐项播放发牌、摇骰、转盘、转轴动画。
- 👥 **多人牌桌（同桌下注）**：百家乐 / 骰宝 / 轮盘可开"公共桌"——一局只发一次牌，多名在线玩家**共享同一牌面**各自下注；下注窗口内可下注/改注/撤注，倒计时结束统一开牌并各自结算，座位表/在线状态/历史轮次实时可见（也可选单人模式，两者互不影响）。
- 🔐 **多用户账号**：注册/登录后各自拥有独立积分、借贷与牌局存档（`data/players/<用户名>.json`），多人同时游戏也不会串局。
- 🏦 **赌场账户（超级管理员）**：启动自动引导 `boss` 账号（角色 `superadmin`），初始 **0 积分**、余额**可正可负**，实时镜像每局盈亏（玩家赢 = 赌场输）；庄家不参与游戏与排行榜。
- 💸 **注资（须归还）**：超级管理员可向玩家注资（取代旧的「凭空调分」），赌场账户等额减少；玩家在借贷弹窗归还后恢复正常排名，未归还期间排行榜整体后置。
- 🛠️ **管理面板 `/admin`**：汇总卡片 + 账号表，支持提权/降级、注资（仅超管）、重置、删存档/删账号；判权实时查库，改动立即生效。

---

## 快速开始

### Windows 一键启动（推荐）

```powershell
# 在项目根目录打开 PowerShell
.\start.ps1
```

脚本会自动：选择 `.venv`（若存在）→ 检查/安装依赖 → 启动服务器 → 打开浏览器 `http://127.0.0.1:5000`。

### 手动启动（跨平台）

```bash
# 1. 创建并激活虚拟环境（可选但推荐）
python -m venv .venv
# Windows:
 .venv\Scripts\activate
# Linux / macOS:
 source .venv/bin/activate

# 2. 安装开发与测试依赖
python -m pip install -r requirements.txt

# 3. 启动
python app.py

# 4. 浏览器打开
http://127.0.0.1:5000
```

### 小型服务器部署（Waitress + HTTPS）

在服务器的项目目录创建虚拟环境，只安装运行时依赖：

```bash
python -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -r requirements-prod.txt
```

在服务管理器或权限受限的环境文件里设置以下变量。用 `openssl rand -hex 32` 生成会话密钥，重启时沿用同一密钥。管理员密码可以用密码管理器生成和保存。

| 环境变量 | 用途 |
| --- | --- |
| `CASINO_SECRET_KEY` | 会话签名密钥，至少 32 个字符 |
| `CASINO_ADMIN_PASSWORD` | `admin` 的密码，16–64 个字符 |
| `CASINO_SUPER_ADMIN_PASSWORD` | `boss` 的密码，16–64 个字符，与普通管理员密码独立 |
| `CASINO_TRUSTED_PROXY` | 同机 HTTPS 反代使用 `127.0.0.1`，用于识别客户端 IP、公开域名和 HTTPS 协议 |

启动一个 Waitress 进程：

```bash
CASINO_TRUSTED_PROXY=127.0.0.1 .venv/bin/python serve.py --host 127.0.0.1 --port 5000 --threads 4
```

把真实域名指向服务器。在 Caddy 中用该域名替换下面的示例域名，由 Caddy 接收公网请求和处理 HTTPS：

```caddyfile
casino.example.com {
    reverse_proxy 127.0.0.1:5000
}
```

保持应用端口仅监听回环地址。反代应以它观察到的客户端 IP、域名和协议设置转发头。生产会话 Cookie 只通过 HTTPS 发送，进入旧部署的用户需要重新登录。设置完成后，用域名打开登录页验证注册和登录。Windows 同样可在设置环境变量和 HTTPS 反代后用 `start-prod.ps1` 启动。

默认上限为 4 个工作线程、32 条连接、16 KiB 请求体，每次模拟最多 50,000 局。同一时刻允许进行一个模拟和一个登录或注册操作。登录与注册合计每来源 IP 每分钟最多 12 次。账号存档和进行中的牌桌依赖进程内状态与本地 JSON，请保持单进程运行，并备份 `data/`。启用临时开发服务器前请使用独立的开发副本。

（可选）运行测试 —— 后端用 `pytest`（见 `requirements.txt` 开发依赖段），前端用 Node 跑零依赖冒烟脚本：

```bash
python -m pip install pytest
python -m pytest tests -v          # 用例覆盖：游戏逻辑 / API 资金流 / 账号 / 多玩家隔离 / 管理员 / 注资与赌场账本 / 多人牌桌 / 德州扑克（对庄 + 多人对战）
node tests/frontend_smoke.mjs      # 前端冒烟（需 Node.js 18+，无需 npm 安装任何包）
python tests/http_smoke_tables.py  # 多人牌桌真 HTTP 冒烟（waitress + 真实时钟，约 25s）
```

前端冒烟脚本用最小 DOM/网络桩真实执行 `static/js/admin.js`、`static/js/table.js` 与 `static/js/room.js`，
可以捕获 `node --check` 抓不到的**作用域/嵌套错位**类问题（例如函数被误嵌进另一个函数后不再全局可见）。
`http_smoke_tables.py` 则在真实多线程 HTTP 环境里完整走一轮牌局：两个账号同桌下注 → 自动开牌 → 各自结算 → 下一轮改注/撤注/离桌，结束后自动删除冒烟账号保持 `data/` 干净。

---

## 多用户与管理员

### 账号与隔离

- 打开页面即进入 `/login`；注册后自动登录，之后所有游戏 / 借贷 / 统计接口都以**当前会话**为准（不再传 `player_name`）；
- 每位玩家拥有独立存档 `data/players/<用户名>.json` 与**独立的多步对局实例**：两人同时玩 21 点也不会互相串局（旧版共用实例的 bug 已由 `tests/test_isolation.py` 锁定）；
- 用户名 2~16 字符（中文 / 字母 / 数字 / `_` / `-`），大小写不敏感查重，并排除 Windows 保留名（`CON`、`NUL` 等）；
- 密码使用 werkzeug `pbkdf2` 哈希存储，**不保存明文**。

### 管理员账号（启动自动引导，无需手动跑脚本）

生产启动时按环境变量为 `admin` 和 `boss` 创建账号或更新密码。现有账号和存档保留，密码改变后旧会话会失效。开发启动默认使用 `casino/config.py` 中的本地演示账号和密码。

### 超级管理员 = 赌场开设者（角色 `superadmin`）

角色分三级：`player` < `admin` < `superadmin`，其中超管就是**赌场本身**：

- 初始 **0 积分**，游戏过程中余额**可正可负**：玩家赢钱 → 赌场账户减少（可为负），玩家输钱 → 赌场账户增加；
- 记账只覆盖「赌博 + 注资」的真实资金流：注册发放的初始积分、管理员重置补足、虚拟借贷的放款/还款都**不计入**（视为系统赠币与独立的虚拟银行，见 `casino/house.py`）。因此「重置」之后赌场余额与「Σ玩家净收益」不再严格相等——这是既定口径；
- **庄闲分离**：赌场账户不能玩游戏、不能借贷、不能被注资，也不参与排行榜；管理面板仍可见并带「庄家」徽标；
- 不可被降级 / 重置 / 删存档 / 删账号（防止赌场账本被抹）；余额为负**不算破产**。

### `/admin` 管理面板

管理员（及超级管理员）登录后大厅顶栏会出现「🛠️ 管理」按钮，也可直接访问 `/admin`：

- **汇总卡片**：账号总数 / 管理员数 / 超级管理员数 / 有存档玩家 / **赌场账户余额（可负）** / **未归还注资合计** / 全服积分与欠款 / 总局数 / 破产人数 / 进行中对局；
- **账号表**：角色、积分、欠款、**未归还注资**、净资产、总局数、胜率、净收益、状态徽章（无存档 / 对局中 / 破产 / 赌场账户 / 本账号）、注资操作列；
- **行内操作**：提权 ↔ 降级、重置、删存档（保留账号）、删账号（连带存档与借款）；**注资**（输入金额 + 按钮）仅超级管理员可见。

安全约束（均有测试覆盖）：

- 判权**实时查库**（`users.is_admin` / `is_admin_or_above`）而非使用 `session["role"]`，提权 / 降级**立即生效、无需重新登录**；
- 普通玩家访问 `/admin` 或管理接口得到 **403**，未登录得到 **401**（前端自动跳登录页）；
- 不能给自己降级、不能删除当前登录账号，系统始终**至少保留一名管理员**；
- **积分调整已废除**：取而代之的是超级管理员的「注资」——真实资金转移（赌场账户等额减少）且**必须归还**，单次上限 `ADMIN_MAX_CREDITS = 1e8`；
- **重置收归管理员专属**：`POST /api/reset` 对普通玩家返回 403（防止“洗白搬分”），只能由管理员在面板里对指定账号执行；重置会同时清空借款/注资、丢弃进行中对局并放弃牌桌未结算的注；
- 超级管理员行：不可降级 / 重置 / 删档 / 删号，也没有注资按钮（不能给自己注资）。

---

## 多人牌桌（同桌下注）

### 百家乐规则选择

单人百家乐可在发牌前选择规则。多人大厅为每种规则提供一张固定公共桌，三张桌分别发牌、结算并记录历史。

| 规则 | 庄注获胜时 |
| --- | --- |
| 标准版 | 赔 0.95:1，收取 5% 佣金 |
| EZ Baccarat | 通常赔 1:1。庄家以三张牌拿 7 点获胜时，庄注退本 |
| 免佣版 | 通常赔 1:1。庄家以 6 点获胜时赔 0.5:1，奖励按整数积分向下取整 |

三种规则都保留庄、闲、和三个押注项。闲胜赔 1:1，和注赔 8:1，遇和局时庄、闲注退本。概率研究的百家乐表使用标准规则。单人 API 可通过 `options.variant` 传入 `standard`、`ez` 或 `no_commission`，省略时使用标准版。

左侧菜单的「👥 多人牌桌」分组列出可同桌的游戏（百家乐 / 骰宝 / 轮盘）。同一游戏也保留单人模式，两边互不影响、可同时使用。

### 玩法与资金流

- 一张公共桌按固定节奏循环：**下注中（默认 15s）→ 开牌中（4s，播发牌动画）→ 结算中（6s）→ 下一轮**；
- **一局只发一次牌**：服务端只跑一次随机源，全桌共享同一牌面/骰子/开奖号码；
- 下注即扣款、撤注即退款；下注窗口内可反复**改注**（先退旧注再扣新注，只需补差额）；封盘后拒绝下注；
- 结算按各人最终注额独立派彩并入统计（与单人模式口径一致：`games_played/total_wagered/...`）；
- 离席 / 登出 / 长时间不轮询只影响"在线"标记，**已下的注仍然有效**，开牌时照常结算（与真实赌场一致）；
- 「重置」会同时放弃牌桌上未结算的注，避免"重置后开牌再派彩"的套现；
- 无人下注的窗口直接跳过（不发牌、不消耗随机数、不进历史）。

### 实现要点

- 服务端状态机在 `casino/tables.py`：`Table`（一张桌）+ `TableManager`（建桌/下注/轮询状态/推进）。`tick()` 只依赖可注入的 `now()`，测试可冻结时间确定性推进；生产由后台守护线程每 0.25s 调用一次；
- 前端用**轮询**（约 0.8s 一次 `GET /api/tables/<tid>`）同步，无需 WebSocket/SSE，也不占 waitress 线程池；开牌阶段服务端下发一份 `steps`，各客户端本地同步播放动画；
- 所有积分操作都在 `concurrency.state_lock` 内完成，与单人路由共用同一把锁；
- 节奏参数在 `casino/config.py`（`TABLE_BETTING_SECONDS` / `TABLE_DEALING_SECONDS` / `TABLE_PAYOUT_SECONDS` / `TABLE_IDLE_SECONDS` 等）。

### 给新游戏开牌桌

在游戏类上实现 5 个"公共局"钩子并置 `table_ready = True` 即可，单人模式代码零改动：

| 钩子 | 作用 |
| --- | --- |
| `table_picks()` | 可下注项 `{押注键: 展示名(含赔率)}`，前端据此渲染筹码 |
| `run_round()` | 跑一局公共牌局（唯一随机数消费点） |
| `round_board(data)` | 整理公共牌面（结算阶段静态渲染用） |
| `round_steps(data)` | 公共动画步骤（发牌/摇骰/转轮，不含个人输赢） |
| `round_summary(data)` / `settle_on(data, pick, bet)` | 历史摘要一句话 / 按公共结果给单个玩家结算 |

---

## 常见问题（FAQ）

**Q1：启动时提示 `WARNING: This is a development server. Do not use it in a production deployment...`，正常吗？**

这是 Flask 开发服务器的提示。本地调试请用 `python app.py`。对外服务请参考上文的 Waitress 和 HTTPS 部署方式。

**Q2：页面能打开但游戏菜单“点不动” / 无菜单项？**

1. **强制刷缓存**：`Ctrl + F5`（macOS：`Cmd + Shift + R`）；
2. 按 `F12` → Console，把红色报错发来；
3. 确认访问的是 `http://127.0.0.1:5000`（由 `python app.py` 或 `start.ps1` 启动），而非直接双击 `index.html`；
4. 页面顶部若出现红色⚠️提示条，其上即写着具体原因，照做即可。

**Q3：积分/借款存哪里？怎么重置？**

- 账号表：`data/users.json`（用户名 → 密码哈希 + 角色）；
- 各玩家存档：`data/players/<用户名>.json`（积分与统计，每人一份，互不影响）；
- 借款与**赌场注资**记录：`data/loans.json`（`loans` + `injections` 两个键）；旧版单人存档 `data/player_state.json` 会在首次访问时自动迁移为 `data/players/player.json`；
- 「重置」已收归管理员专属：在 `/admin` 对指定账号执行（清空积分统计 + 借款/注资 + 进行中对局 + 牌桌未结算注）；普通玩家不能自助重置；
- 管理员在 `/admin` 可对任意账号「重置 / 删存档 / 删账号」（超级管理员/赌场账户除外）；
- 删除整个 `data/` 目录后重启即“全新开服”（管理员与超管账号会在启动时自动重建）。


---

## 项目结构

```
Gamblev4/
├── app.py                     # Flask 入口：首页 / 登录页 / 管理页 + 启动引导管理员与超管（赌场账户）
├── serve.py                   # 生产入口（waitress 多线程）
├── start.ps1 / start-prod.ps1 # ★ Windows 一键启动（开发 / 生产）
├── requirements.txt           # 开发依赖，包含 requirements-prod.txt
├── README.md
├── scripts/
│   └── create_admin.py        # （可选）手动创建/校正管理员账号
├── casino/                    # 后端核心包
│   ├── __init__.py
│   ├── config.py              # 初始积分、数据文件路径等常量
│   ├── rng.py                 # RNG 包装（可注入种子，便于测试复现）
│   ├── cards.py               # Card/Deck + 百家乐/21点/梭哈牌型工具
│   ├── store.py               # PlayerStore：多用户积分与统计（每人一份 JSON 存档）
│   ├── users.py               # ★ 账号注册表：pbkdf2 密码哈希 + 三级角色 + 管理员/超管引导
│   ├── concurrency.py         # 全局状态锁（多线程下保护资金与对局写入）
│   ├── lending.py             # ★ 借贷模拟器 v2：多笔借贷/50%额度/部分还款/破产 + 赌场注资
│   ├── house.py               # ★ 赌场账户账本：镜像玩家盈亏 + 注资/归还出入账
│   ├── tables.py              # ★ 多人牌桌：公共牌局状态机 + 下注/结算 + 后台推进线程
│   ├── rooms.py               # ★ 德州扑克房间：玩家对赌状态机（盲注/行动顺序/边池/摊牌 + 后台推进线程）
│   ├── research/              # ★ 概率研究模块（解析期望/赌徒破产/蒙特卡洛）
│   │   ├── __init__.py
│   │   ├── analytic.py        # 解析计算：穷举胜率/EV/庄家优势 + 赌徒破产闭式解 + 凯利公式
│   │   ├── blackjack_sim.py   # 21点策略对比模拟器（4策略，含完整基本策略+Double/方差/95%CI）
│   │   └── core.py            # house_table / gamblers_ruin / simulate / streaks 入口
│   ├── games/                 # ★ 游戏逻辑层
│   │   ├── __init__.py        # 游戏注册表
│   │   ├── base.py            # BaseGame 基类 + GameResult + GameStep
│   │   ├── baccarat.py        # 百家乐（含第三者补牌规则）
│   │   ├── sicbo.py           # 骰宝（大/小/单/双/全围/点数）
│   │   ├── blackjack.py       # 二十一点（要牌/停牌/双倍，多步对局）
│   │   ├── roulette.py        # 欧式轮盘（单 0，红黑/单双/区域/列）
│   │   ├── poker.py           # ★ 梭哈比大小（逐张发牌演示）
│   │   ├── slots.py           # 老虎机（3×3，五条赔付线）
│   │   ├── videopoker.py      # ★ 电子梭哈（持牌换牌，按牌型赔率派彩）
│   │   └── holdem.py          # ★ 德州扑克（对庄版：底注+盲注+三条边注，三条街择机下注）
│   └── routes/
│       ├── __init__.py
│       └── api.py             # REST API 蓝图（账号/游戏/统计/借贷/研究/管理员）
├── templates/
│   ├── index.html             # 大厅单页前端（Bootstrap 5，深色主题，含借贷弹窗）
│   ├── login.html             # 登录 / 注册页
│   └── admin.html             # ★ 管理面板页（仅管理员可访问）
├── static/
│   ├── css/style.css          # 主题与过程动画样式
│   ├── js/
│   │   ├── animation.js       # 动画工具（发牌/摇骰/转盘/转轴）
│   │   ├── main.js            # 菜单/状态栏/API 封装/借贷与破产 UI
│   │   ├── games.js           # ★ 各游戏的页面渲染（按 game_id 注册）
│   │   ├── table.js           # ★ 多人牌桌前端（轮询同步/座位表/开牌动画/下注撤注）
│   │   ├── room.js            # ★ 德州扑克房间前端（轮询同步/座位环/公共牌/行动条/倒计时）
│   │   ├── charts.js          # 零依赖 Canvas 图表（折线/柱状，高清适配）
│   │   ├── research.js        # ★ 概率研究面板（优势表/蒙特卡洛/赌徒破产/21点策略/连败/凯利等6个标签页）
│   │   └── admin.js           # ★ 管理面板脚本（汇总卡片/账号表/提权/调分/重置/删除）
│   └── vendor/                # 本地 Bootstrap（离线可用）
├── data/                      # 运行时数据（自动生成）：users.json / players/*.json / loans.json
└── tests/                     # pytest 单元测试 + Node 前端冒烟
    ├── conftest.py            # 临时数据目录隔离 + 登录辅助 fixture
    ├── test_game_logic.py     # 各游戏赔率与牌型纯函数
    ├── test_steps.py          # 分步动画 steps 结构与结果一致性
    ├── test_api_flow.py       # 接口资金流（含固定 seed 的确定性用例）
    ├── test_auth.py           # 注册 / 登录 / 登出 / 未登录保护
    ├── test_isolation.py      # 多玩家隔离（串局回归）
    ├── test_admin.py          # ★ 管理员/超管引导、权限、提权降级、注资权限、账户保护、重置/删除
    ├── test_injection.py      # ★ 赌场账本镜像 / 注资与归还资金流 / 排行榜后置
    ├── test_tables.py         # ★ 多人牌桌（冻结时间：下注/改注/撤注/开牌/结算/隔离）
    ├── test_rooms.py          # ★ 德州扑克房间（冻结时间：盲注/行动/街推进/边池/摊牌/超时/资金流/隐私）
    ├── http_smoke_tables.py   # ★ 牌桌真 HTTP 冒烟（waitress + 真实时钟，手动运行）
    └── frontend_smoke.mjs     # ★ 前端冒烟（Node，零依赖：admin.js + table.js + room.js）
```
---

## REST API

| 方法 | 路径 | 说明 |
| ---  | --- | --- |
| GET  | `/` | 大厅页面（未登录时前端跳 `/login`） |
| GET  | `/login` | 登录 / 注册页 |
| GET  | `/admin` | ★ 管理面板页（仅管理员；非管理员 403，未登录 302 → `/login`） |
| POST | `/api/auth/register` | 注册并自动登录（JSON: `username`, `password`） |
| POST | `/api/auth/login` | 登录（JSON: `username`, `password`） |
| POST | `/api/auth/logout` | 登出（丢弃进行中的对局实例） |
| GET  | `/api/auth/me` | 当前登录态（`logged_in` / `role` / `is_admin` / `is_super_admin`） |
| GET  | `/api/games` | 游戏菜单（含赔率） |
| POST | `/api/games/<gid>/play` | 下注并结算（多步游戏=发牌） |
| POST | `/api/games/<gid>/action` | 多步游戏动作（blackjack 的 `hit`/`stand`/`double`） |
| POST | `/api/games/<gid>/reset` | 放弃多步对局，退还押注 |
| GET  | `/api/stats` | 玩家积分与统计（含 `bankrupt` 破产标记） |
| POST | `/api/reset` | 重置当前账号（**仅管理员及以上**；普通玩家 403，防止“洗白搬分”） |
| POST | `/api/loan/apply` | 申请借贷（JSON: `amount`, `days`, 可选 `annual_rate`）|
| POST | `/api/loan/repay` | 偿还借款，支持部分还款（可选 `amount`；留空=全额） |
| GET  | `/api/loan/status` | 借贷状态：借款列表/额度/欠款/净资产/破产 + 未归还注资与赌场余额 |
| POST | `/api/loan/repay-injection` | 归还赌场注资（可选 `amount`；留空=全额；优先还最早一笔） |
| POST | `/api/loan/default` | 对最早一笔未结清借款触发违约 |
| GET  | `/api/admin/overview` | ★ 管理面板汇总卡片 |
| GET  | `/api/admin/users` | ★ 全部账号 + 存档明细 |
| POST | `/api/admin/users/<u>/research-access` | ★ 开放或撤销普通玩家的概率研究权限（JSON 的 `enabled` 为布尔值） |
| POST | `/api/admin/users/<u>/role` | ★ 提权 / 降级（JSON: `role` = `admin` \| `player`） |
| POST | `/api/admin/users/<u>/inject` | ★★ 注资（**仅超级管理员**；JSON: `amount` 正整数；赌场账户等额减少，须归还） |
| POST | `/api/admin/users/<u>/reset` | ★ 重置积分统计 + 清空借款/注资 + 丢弃进行中对局与牌桌未结算注（超管行 400） |
| DELETE | `/api/admin/users/<u>/save` | ★ 删除存档（保留账号，下次登录重新发放初始积分） |
| DELETE | `/api/admin/users/<u>` | ★ 删除账号（连带存档与借款） |
| GET  | `/api/leaderboard` | 全服排行榜（按净收益排序；有未归还注资者**整体后置**；庄家不参与） |
| GET  | `/api/tables` | 👥 牌桌大厅（阶段/倒计时/在线数），百家乐含三个规则固定的子桌 |
| GET  | `/api/tables/<tid>` | 👥 牌桌状态（前端 ~0.8s 轮询：阶段/座位表/我的注/开牌 steps/各家结算/历史） |
| POST | `/api/tables/<tid>/bet` | 👥 牌桌下注 / 改注（仅下注窗口内；改注先退旧注再扣新注） |
| POST | `/api/tables/<tid>/withdraw` | 👥 撤回本轮下注（押金原额退回） |
| POST | `/api/tables/<tid>/leave` | 👥 离桌（已下的注仍然有效，开牌时照常结算） |
| GET  | `/api/rooms` | ♠ 德州扑克房间大厅（盲注/买入上下限/座位数/阶段） |
| GET  | `/api/rooms/<rid>` | ♠ 房间状态（前端约每 0.8 秒轮询）。摊牌前只显示自己的底牌，摊牌时亮出未弃牌玩家的两张底牌。 |
| POST | `/api/rooms/<rid>/sit` | ♠ 买入入座（JSON: `buyin`；积分 → 筹码，手牌进行中也可入座下一手） |
| POST | `/api/rooms/<rid>/leave` | ♠ 离桌（正参与一手时先弃牌，筹码在本手结束后兑现回积分） |
| POST | `/api/rooms/<rid>/act` | ♠ 行动（JSON: `action` = `fold\|check\|call\|bet\|raise\|allin`，`amount` = 本街要加到的总投入） |
| GET  | `/api/research/house_edge` | 各游戏下注项的解析胜率/EV/庄家优势 |
| GET  | `/api/research/gamblers_ruin` | 赌徒破产（query: `wealth`, `goal`, `p`） |
| GET  | `/api/research/simulate` | 蒙特卡洛模拟（query: `game`, `n`, `bet`, 可选 `kind`/`value`/`seed`） |
| GET  | `/api/research/bj_strategy` | 21点四种策略对比模拟（query: `n`, 可选 `seed`；含完整基本策略+Double、方差、95%CI） |
| GET  | `/api/research/streaks` | 连败长度分布统计（query: `game`, `n`, 可选 `kind`/`value`） |
| GET  | `/api/research/kelly` | 凯利公式下注比例（query: `p`, `payout`：满/半凯利、是否有优势） |

> **登录与权限**：`/api/games` 和 `/api/leaderboard` 为公开接口。账号验证以外的受保护接口在未登录时返回 **401**。管理接口、超级管理员注资接口及概率研究接口会检查相应权限，权限不足返回 **403**。
>
> **破产保护**：破产状态下调用任意 `/api/games/<gid>/play` 会返回 400「请先偿还部分欠款」。

---

## 虚拟借贷与破产

**贷款额度**：可借总额 = 当前总积分的 **50%**（多笔借款累计计入）。

**多笔借款**：每笔借款有独立编号与期限（默认年化 18%），累计欠款 = 所有未结清借款的本金 + 利息 + 违约罚息之和。

**还款**：支持 **全额** 或 **部分** 偿还。部分还款以整数积分为单位，全额还款时不足 1 分的尾数向上取整。留空 `amount` 为全额；指定金额则**优先偿还最早一笔**，内部顺序为 罚息 → 利息 → 本金。

**破产结算**：
- `净资产 = 当前积分 − 累计欠款`；
- `净资产 < 0` 判定为**破产**；
- 破产后**无法下注**（`/api/games/<gid>/play` 返回 400），需先偿还部分欠款使净资产 ≥ 0 才能恢复；
- 顶栏会显示红色「⚠️ 已破产」徽标，借贷弹窗展示赤字与还款指引。

**接口一览**：`/api/loan/apply`、`/api/loan/repay`（可加 `amount`）、`/api/loan/status`、`/api/loan/default`、`/api/loan/repay-injection`。

## 🏦 赌场注资（超级管理员 → 玩家，须归还）

旧版「管理员凭空调分」已废除。现在的加钱方式只有**注资**：赌场账户真实出资（等额减少，可为负），玩家收到积分并获得一笔**须归还**的注资记录（不计息、不占 50% 借款额度）：

- **入口**：超级管理员在 `/admin` 账号表「注资」列输入金额并确认（`POST /api/admin/users/<u>/inject`）；
- **归还**：玩家在大厅「借贷」弹窗里全额或部分归还（`POST /api/loan/repay-injection`，积分不足会拒绝），优先偿还最早一笔；
- **排名**：未归还注资 > 0 的玩家在排行榜**一律排在无注资玩家之后**（组内仍按净收益降序），净资产展示为 `积分 − 欠款 − 未归还注资`；
- **与借款相互独立**：注资不触发破产禁注（破产判定仍只看借款欠款），重置账号会同时清空两类记录。

---

## 📊 概率研究模块（学习向）

普通玩家默认无法访问。管理员和超级管理员可在管理面板的「概率研究权限」列为每个玩家授权或撤销。管理员角色自带访问权限。玩家刷新页面后可看到更新后的菜单，接口权限即时生效。

侧栏「📊 概率研究」入口，三个标签页，纯研究、不影响积分：

### ① 庄家优势表
对轮盘 / 骰宝 / 百家乐的每个下注项给出**精确解析值**：
- 胜率 `P(win)`（骰宝穷举 216 种组合；轮盘按 37 格计算）
- 期望 `EV = Σ P×赔率 − P(未中)×1`
- **庄家优势 = −EV**：轮盘恒 2.70%、骰宝大/小 2.78%、百家乐庄 ~10.6%（近似）等。

### ② 蒙特卡洛模拟
选择下注项与局数 N，后端用固定 seed 的真实游戏逻辑跑模拟，展示 **100 → 1000 → 10000 局的收敛阶梯**：
- 胜率、平均返还、平均 EV 逐渐逼近理论值——直观演示**大数定律**。

### ③ 赌徒破产（Gambler's Ruin）
输入本金 / 目标 / 每局胜率 p，输出：
- **最终破产概率** 与 **达成目标概率**（闭式解 `P_ruin=(r^i−r^N)/(1−r^N)`，r=q/p）
- **期望对局数 E[T]**
- 附「破产概率随胜率 p（0.40→0.60）」扫描曲线图
- 试一试：胜率 0.48 时破产概率 >99.9%——即使只差 2%，长期也几乎必输。

### ④ 21点策略对比
同一副牌随机流下，四种玩家策略各跑 n 局公平对比：
- **基本策略**（按庄家明牌分档要/停）、**≥17停**、**≥16停**、**绝不爆牌**
- 输出胜率 / 平局率 / 爆牌率 / 平均EV / 庄家优势，并附柱状图
- 结论直观：基本策略庄家优势最低（~1~2%），瞎玩可达 7%+——会玩和瞎玩差距巨大。
- 模型：6 副牌、庄 <17 补牌（软 17 停）、天然 BJ 3:2；不含 double/split。

### ⑤ 连败分布
对轮盘红黑 / 骰宝大 / 老虎机模拟 n 局，统计**连败长度直方图**：
- 最长连败、连败段平均长度、单局失败率 q；
- 与理论频次 `N·qᵏ·(1−q)` 逐项对照；
- 直观结论：失败率仅 ~52% 时，3 万局也会出现 15+ 连败——连输十几把是数学必然，不是"手气差"。

> 图表使用零依赖的 Canvas 自绘工具（`static/js/charts.js`），离线可用。

---

## 游戏规则与赔率

| 游戏 | 下注方式 | 派彩 |
| --- | --- | --- |
| 🂡 百家乐 | 庄 / 闲 / 和 | 闲 1:1、庄 0.95:1（抽水5%）、和 8:1；平局退本 |
| 🎲 骰宝 | 大/小、单/双、任一全围、指定全围、点数 4~17 | 大/小/单/双 1:1、全围 24:1、指定 180:1、点数 6~50:1 |
| 🂠 二十一点 | 要牌/停牌/双倍（多步） | 黑杰克 3:2、普通 1:1、双倍 2:1、平局退本 |
| 🎡 轮盘 | 单号/红黑/单双/低高/区域/列 | 单号 35:1、红/黑/单/双/低/高 1:1、区/列 2:1 |
| 🃏 扑克（梭哈） | 每次庄闲各 5 张比牌型 | 胜 1:1、平局退本 |
| 🎰 老虎机 | 单次旋转（5 条赔付线） | 符号 3 连 ×2~×50 不等 |
| 🎴 电子梭哈 | 发 5 张→持牌换牌→按牌型派彩 | 皇家同花顺 800:1、同花顺 50:1、一对 J+ 1:1 |
| ♠ 德州扑克 | 底注+盲注(+可选三条边注)开局，三条街择机下注（4x/3x→2x→1x），与庄家比最强五张 | 盲注：同花顺 500:1、四条 10:1、葫芦 3:1、同花 3:2；三条边注：同花顺 50:1、四条 30:1、葫芦 8:1（庄家须一对以上才合格） |
| 🃏 德州扑克 · 多人对战 | 多人同桌互赌：小盲/大盲、轮流行动（弃牌/过牌/跟注/加注/全下）、边池、摊牌比牌 | 无赔率：玩家之间零和（赢家按边池分配拿回本金与对手投入） |

---

## 如何新增一个游戏？—— 3 步扩展指南

### 第 1 步：写游戏类（后端）

在 `casino/games/` 下新建 `mygame.py`，继承 `BaseGame` 并实现 `play()`（需要过程动画时再实现 `build_steps()`）：

```python
from .base import BaseGame, GameResult, GameError, GameStep

class MyGame(BaseGame):
    id = "mygame"                  # 唯一标识：前端菜单、API URL 都用它
    name = "我的新游戏"
    description = "一句话玩法说明"
    min_bet = 10
    max_bet = 1000

    def rules(self):               # 可选：详细规则，面板右上角「📖 游戏规则」弹窗自动展示
        return [
            ("目标", ["本游戏的胜负目标。"]),
            ("要点", ["开局与结算方式。"]),
        ]

    def play(self, bet: int, options: dict) -> GameResult:
        self._check_bet(bet)
        choice = options.get("choice", "A")
        if choice not in ("A", "B"):
            raise GameError("请选择 A 或 B")
        won = ...
        amount = ...
        return GameResult(won, amount, bet, "...", {"choice": choice})
```

### 第 2 步：注册进注册表

编辑 `casino/games/__init__.py`：

```python
from .mygame import MyGame
GAME_CLASSES = [ ..., MyGame ]      # 只需加这行
```

### 第 3 步：写前端渲染器

编辑 `static/js/games.js`，在 `gameRenderers` 追加同名函数（`runGame` 会自动请求、播放步骤动画、渲染结果）：

```javascript
gameRenderers.mygame = (ctl) => {
    const panel = oneShotPanel(ctl);   // 标题/描述/赔率/下注输入自动生成（含「📖 游戏规则」按钮 + 规则弹窗）
    ctl.stepHandlers = { /* 你的过程步骤 */ };
    ctl.renderFinal = (c, box, final) => { /* 结算展示 */ };
    panel.append(el("button", { class: "btn btn-warning mt-2", text: "开玩！", onClick: () => runGame(ctl, { choice: "A" }) }));
};
```

完成！运行后新游戏**自动出现在左侧菜单**。

---

## 关键设计说明

- **游戏注册表**（`casino/games/__init__.py`）：`id → 游戏原型实例` 提供元信息；真正参与对局的是**按 (玩家, 游戏) 隔离的实例**（`get_game(username, gid)`），多步对局状态因此不会串局。
- **统一结果结构**（`GameResult`）：所有游戏返回同一份 `{won, amount, total_bet, message, details, settled}`。
- **过程动画步骤**（`GameStep`）：一次性游戏通过 `build_steps()` 产出 `deal/dice/shake/spin/reel` 等步骤，前端逐步播放。
- **可测试性**：`RNG(seed)` 支持固定种子；骰宝/老虎机把结算判定抽成纯函数，单元测试可直接验证赔率。
- **账号与权限**（`casino/users.py` + `routes/api.py` 的 `require_login` / `require_admin`）：登录态放 Flask session，密码 pbkdf2 哈希；**管理员身份实时查库**，因此提权/降级立即生效。
- **持久化**：账号 `data/users.json`、各玩家积分统计 `data/players/<用户名>.json`、借款 `data/loans.json`（每次对局/借贷/管理操作后自动原子写盘）；删除 `data/` 即“全新开服”。

## 免责声明

本项目仅为学习 Python（Flask / REST API / 前端交互）而作，全部使用虚拟积分；
请勿将相关代码、赔率表用于任何真实博彩用途，并自行承担由此产生的全部责任。
