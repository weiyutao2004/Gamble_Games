# 🎰 赌场游戏模拟器 — 纯学习与娱乐用途

一个 **Python Flask 后端 + 原生 JavaScript / Bootstrap 5 前端** 的单页应用（SPA），使用**虚拟积分**、不涉及任何真实金钱。
支持 **百家乐、骰宝、二十一点、轮盘、扑克（梭哈）、老虎机** 六款游戏，并内置 **多笔虚拟借贷 + 破产结算** 系统，自带积分统计/胜率报表与逐局过程动画。

> ⚠️ 仅用于 **编程学习与娱乐**，绝无真实博彩内容。所有赔率均为模拟。

---

- 🃏 **扑克逐张亮牌**：玩家与庄家五张牌逐张发出并展示，过程清晰。
- 🏦 **虚拟借贷系统 **：
  - **贷款额度 = 当前总积分的 50%**；
  - 支持 **多笔借款累计**（每笔有独立编号）；
  - 支持 **部分还款 / 全额还款**（优先偿还最早一笔）；
  - **破产判定**：净资产（积分 − 累计欠款）< 0 即破产，破产后禁止下注，需先还款恢复。
- ▶️ **一键启动**：Windows 用户直接运行 `start.ps1` 即可启动并自动打开浏览器。
- 🎬 **分步过程动画**：百家乐/骰宝/轮盘/老虎机/扑克逐张、逐项播放发牌、摇骰、转盘、转轴动画。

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

# 2. 安装运行时依赖
python -m pip install -r requirements.txt

# 3. 启动
python app.py

# 4. 浏览器打开
http://127.0.0.1:5000
```

（可选）运行测试 —— 需额外安装 `pytest`（见 `requirements.txt` 开发依赖段）：

```bash
python -m pip install pytest
python -m pytest tests -v
```

测试覆盖借贷记账（利息累计、还款、重启后欠款保留）、接口参数校验、
游戏结算自洽、存档健壮性与并发安全。测试全程使用临时存档，不会动你的 `data/player_state.json`。

---

## 生产模式 / 让别人也能访问

`python app.py` 跑的是 Flask 自带的**开发服务器**（带 debug 与自动重载），只适合本机开发。
想长时间挂着跑、或让同一局域网里的人也能打开，用 `serve.py`（waitress）：

```powershell
# Windows 一键
.\start-prod.ps1                # 仅本机
.\start-prod.ps1 -Lan           # 局域网内其他设备可访问
.\start-prod.ps1 -Port 8080
```

```bash
# 跨平台
python serve.py                        # 仅本机
python serve.py --host 0.0.0.0         # 局域网可访问
python serve.py --port 8080 --threads 8
```

也支持环境变量（命令行参数优先）：`CASINO_HOST` / `CASINO_PORT` / `CASINO_THREADS` / `CASINO_SECRET_KEY`。

> ### ⚠️ 开放访问前必读
>
> **本项目是单人模拟器。** 积分、统计、借贷、二十一点牌局全都是进程内的
> **一份**全局状态。开到局域网后，所有人共用同一个钱包、同一副牌——
> 甲下注会改变乙看到的余额，不是各玩各的。当联机演示看没问题，别当多人游戏用。
>
> 另外：
> - 仅建议在**可信的局域网**内使用，不要直接暴露到公网（没有任何认证）；
> - 对外提供服务时请用 `CASINO_SECRET_KEY` 覆盖默认密钥；
> - Windows 防火墙可能弹窗询问，需要放行别人才能访问；
> - `serve.py` 强制 `debug=False`——Werkzeug 的调试页面能执行任意代码，
>   绝不能和 `0.0.0.0` 一起出现。

---

## 常见问题（FAQ）

**Q1：启动时提示 `WARNING: This is a development server. Do not use it in a production deployment...`，正常吗？**

正常。这是 Flask 对**开发服务器**的例行提醒，本机开发可忽略。
需要“生产级”方式见上面的 [生产模式](#生产模式--让别人也能访问) 一节：

```bash
python serve.py
```

**Q2：页面能打开但游戏菜单“点不动” / 无菜单项？**

1. **强制刷缓存**：`Ctrl + F5`（macOS：`Cmd + Shift + R`）；
2. 按 `F12` → Console，把红色报错发来；
3. 确认访问的是 `http://127.0.0.1:5000`（由 `python app.py` 或 `start.ps1` 启动），而非直接双击 `index.html`；
4. 页面顶部若出现红色⚠️提示条，其上即写着具体原因，照做即可。

**Q3：积分/借款存哪里？怎么重置？**

- 每局/每笔借贷后自动保存到 `data/player_state.json`；
- 页面右上角「重置」可清空积分与统计；
- 手动删除 `data/player_state.json` 后刷新即“重开”。


---

## 项目结构

```
Gamble/
├── app.py                     # Flask 入口：create_app() / 根路由
├── serve.py                   # ★ 生产模式入口（waitress，可开放到局域网）
├── start.ps1                  # ★ Windows 一键启动脚本（开发模式）
├── start-prod.ps1             # ★ Windows 生产模式启动脚本
├── requirements.txt           # 运行时依赖(+)开发可选依赖
├── README.md
├── casino/                    # 后端核心包
│   ├── __init__.py
│   ├── config.py              # 初始积分、数据文件路径等常量
│   ├── rng.py                 # RNG 包装（可注入种子，便于测试复现）
│   ├── cards.py               # Card/Deck + 百家乐/21点/梭哈牌型工具
│   ├── store.py               # Player 单例：积分与统计（JSON 持久化）
│   ├── concurrency.py         # 全局状态锁（多线程下保护共享状态）
│   ├── lending.py             # ★ 借贷模拟器 v2：多笔借贷/50%额度/部分还款/破产
│   ├── research/              # ★ 概率研究模块（解析期望/赌徒破产/蒙特卡洛）
│   │   ├── __init__.py
│   │   ├── analytic.py        # 解析计算：穷举胜率/EV/庄家优势 + 赌徒破产闭式解
│   │   ├── blackjack_sim.py   # 21点策略对比模拟器（4种策略同随机流）
│   │   └── core.py            # house_table / gamblers_ruin / simulate / streaks 入口
│   ├── games/                 # ★ 游戏逻辑层
│   │   ├── __init__.py        # 游戏注册表
│   │   ├── base.py            # BaseGame 基类 + GameResult + GameStep
│   │   ├── baccarat.py        # 百家乐（含第三者补牌规则）
│   │   ├── sicbo.py           # 骰宝（大/小/单/双/全围/点数）
│   │   ├── blackjack.py       # 二十一点（要牌/停牌/双倍，多步对局）
│   │   ├── roulette.py        # 欧式轮盘（单 0，红黑/单双/区域/列）
│   │   ├── poker.py           # ★ 梭哈比大小（逐张发牌演示）
│   │   └── slots.py           # 老虎机（3×3，五条赔付线）
│   └── routes/
│       ├── __init__.py
│       └── api.py             # REST API 蓝图（游戏/统计/借贷/破产保护）
├── templates/
│   └── index.html             # 单页前端（Bootstrap 5，深色主题，含借贷弹窗）
├── static/
│   ├── css/style.css          # 主题与过程动画样式
│   ├── js/
│   │   ├── animation.js       # 动画工具（发牌/摇骰/转盘/转轴）
│   │   ├── main.js            # 菜单/状态栏/API 封装/借贷与破产 UI
│   │   ├── games.js           # ★ 各游戏的页面渲染（按 game_id 注册）
│   │   ├── charts.js          # 零依赖 Canvas 图表（折线/柱状，高清适配）
│   │   └── research.js        # ★ 概率研究面板（优势表/蒙特卡洛/赌徒破产等5个标签页）
│   └── vendor/                # 本地 Bootstrap（离线可用）
├── data/                      # 运行时数据（player_state.json，自动生成）
└── tests/                     # pytest 单元测试（借贷记账 / 接口校验 / 游戏结算 / 存档 / 并发）
```
---

## REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 前端页面 |
| GET | `/api/games` | 游戏菜单（含赔率） |
| POST | `/api/games/<gid>/play` | 下注并结算（多步游戏=发牌） |
| POST | `/api/games/<gid>/action` | 多步游戏动作（blackjack 的 `hit`/`stand`/`double`） |
| POST | `/api/games/<gid>/reset` | 放弃多步对局，退还押注 |
| GET | `/api/stats` | 玩家积分与统计（含 `bankrupt` 破产标记） |
| POST | `/api/reset` | 重置玩家与所有对局 |
| POST | `/api/loan/apply` | 申请借贷（JSON: `player_name`, `amount`, `days`, `annual_rate`）|
| POST | `/api/loan/repay` | 偿还借款，支持部分还款（JSON: `player_name`, 可选 `amount`） |
| GET | `/api/loan/status` | 借贷状态：借款列表/额度/欠款/净资产/破产（query: `player_name`） |
| POST | `/api/loan/default` | 对最早一笔未结清借款触发违约（JSON: `player_name`） |
| GET | `/api/research/house_edge` | 各游戏下注项的解析胜率/EV/庄家优势 |
| GET | `/api/research/gamblers_ruin` | 赌徒破产（query: `wealth`, `goal`, `p`） |
| GET | `/api/research/simulate` | 蒙特卡洛模拟（query: `game`, `n`, `bet`, 可选 `kind`/`value`/`seed`） |
| GET | `/api/research/bj_strategy` | 21点四种策略对比模拟（query: `n`, 可选 `seed`） |
| GET | `/api/research/streaks` | 连败长度分布统计（query: `game`, `n`, 可选 `kind`/`value`） |

> **破产保护**：破产状态下调用任意 `/api/games/<gid>/play` 会返回 400「请先偿还部分欠款」。

---

## 虚拟借贷与破产

**贷款额度**：可借总额 = 当前总积分的 **50%**（多笔借款累计计入）。

**多笔借款**：每笔借款有独立编号与期限（默认年化 18%），累计欠款 = 所有未结清借款的本金 + 利息 + 违约罚息之和。

**还款**：支持 **全额** 或 **部分** 偿还。留空 `amount` 为全额；指定金额则**优先偿还最早一笔**，内部顺序为 罚息 → 利息 → 本金。

**破产结算**：
- `净资产 = 当前积分 − 累计欠款`；
- `净资产 < 0` 判定为**破产**；
- 破产后**无法下注**（`/api/games/<gid>/play` 返回 400），需先偿还部分欠款使净资产 ≥ 0 才能恢复；
- 顶栏会显示红色「⚠️ 已破产」徽标，借贷弹窗展示赤字与还款指引。

**接口一览**：`/api/loan/apply`、`/api/loan/repay`（可加 `amount`）、`/api/loan/status`、`/api/loan/default`。

---

## 📊 概率研究模块（学习向）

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
    const panel = oneShotPanel(ctl);   // 标题/赔率/下注输入自动生成
    ctl.stepHandlers = { /* 你的过程步骤 */ };
    ctl.renderFinal = (c, box, final) => { /* 结算展示 */ };
    panel.append(el("button", { class: "btn btn-warning mt-2", text: "开玩！", onClick: () => runGame(ctl, { choice: "A" }) }));
};
```

完成！运行后新游戏**自动出现在左侧菜单**。

---

## 关键设计说明

- **游戏注册表**（`casino/games/__init__.py`）：`id → 游戏实例` 单例，后端接口/前端菜单全部由它驱动。
- **统一结果结构**（`GameResult`）：所有游戏返回同一份 `{won, amount, total_bet, message, details, settled}`。
- **过程动画步骤**（`GameStep`）：一次性游戏通过 `build_steps()` 产出 `deal/dice/shake/spin/reel` 等步骤，前端逐步播放。
- **可测试性**：`RNG(seed)` 支持固定种子；骰宝/老虎机把结算判定抽成纯函数，单元测试可直接验证赔率。
- **持久化**：积分与统计存 `data/player_state.json`（每次对局/借贷后自动保存）；删除即“重开”。

## 免责声明

本项目仅为学习 Python（Flask / REST API / 前端交互）而作，全部使用虚拟积分；
请勿将相关代码、赔率表用于任何真实博彩用途，并自行承担由此产生的全部责任。
