# 保底路徑實作計畫（Plan 1／2）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 10/26 19:30 前，不靠 LLM 也能用真實資料算出、驗證並產出合規的 D-Plan（程式版）；10/24 產出策略說明文件 PDF。

**Architecture:** Python 套件 `agent/`，每天由 `python -m agent.run_daily --mode prelim` 執行：讀資料包 → 抓官方與國際資料並存快照 → 因子與盤勢分數 → 三份基準組合 → 風控閘門 → 組裝 D-Plan → schema 與 8 項自我檢查 → 存進 `runs/` 與 `outbox/`。規則數字只寫在 `config/*.yaml`。Plan 1 只有策略說明文件會呼叫 `claude -p`。

**Tech Stack:** Python 3.14（`.venv`）、pandas、numpy、lxml、jsonschema、PyYAML、pytest、keyring、python-docx、pywin32；HTTP 用標準庫 `urllib`；Claude Code CLI 2.1.308（固定版本的複本）；Windows 工作排程器。

**Spec:** [docs/2026-10-22-agent-design.md](../../2026-10-22-agent-design.md)（v2.4，10/23 確認）。文中「§」都指這份文件的章節。

## 計畫怎麼分

| | 內容 | 何時寫、何時做 |
|---|---|---|
| **Plan 1（本文件）** | 保底路徑：資料、因子、盤勢、基準組合、Active Share、閘門、第一天現金、D-Plan 組裝與驗證、排程；外加策略說明文件 | 10/23–10/26 |
| **Plan 2** | LLM 層（提示模組、資料包摘要、執行期 schema、完整 runner、overrides 合併、`--resume` 回饋、清晨觸發、數字一致性檢查）與網站自動化（Playwright 下載、上傳、送出、07:30／08:15 檢查） | 10/24 晚上寫，等 Plan 1 的介面定下來；10/25 起做 |
| 第 2 週以後 | 名次規則（§6.5）、排行榜抓取、持股論點、每週教訓、Gemini 備援 | 另寫 |

照這個順序，**第一天（10/27）很可能交程式版**，符合 §9 的止損線；LLM 版預計 10/27 晚上上線。Plan 1 期間資料包下載和 D-Plan 上傳都由你手動做（§5.1、§5.6 的 P1 做法）：程式產出檔案後會發通知。

## 時程與關鍵路徑

| 日期 | 任務 | 當天完成標準 |
|---|---|---|
| 10/23（五） | 1–7 | 用 10/22 的真實收盤價、從全現金產出一份通過全部檢查的 D-Plan（Task 6）；CLI 實測結果寫進 `docs/cli-spike-2026-10-23.md`（Task 7） |
| 10/24（六） | 8–12 | 策略說明文件 PDF 交給你上傳；歷史價格、月營收、法人、盤勢指標都抓得到並存成快照 |
| 10/25（日） | 13–17 | 三份基準組合在 10/22 的資料上都能產出，並通過結構檢查 |
| 10/26（一） | 18–21 | 15:00 前從 prod 目錄完整跑一次；19:30 排程產出第一份 D-Plan，你手動上傳 |

**你要做的事**：10/23 執行 `claude setup-token`，再用 Task 7 的指令存進認證管理員；10/24 上傳策略說明文件 PDF；10/26 前把 30 檔主動 ETF 的前 15 大填進範本（Task 16），或讓我用瀏覽器抓；10/26 19:30 後下載資料包放進 `inbox`、上傳第一份 D-Plan。

## Global Constraints

- 執行環境：Windows 10、Python 3.14、git。repo 根目錄與所有上層都不放 `CLAUDE.md` 或 `.claude/`（§7）。
- 規則數字只寫在 `config/rules.yaml`、`config/strategy.yaml`、`config/llm.yaml`；程式不寫死（§4.1 第 6 條）。
- 時間一律台北時間，格式 `YYYY-MM-DDTHH:MM:SS+08:00`（schema 的 `timestamp`）。
- 競賽規則：持股 20–30 檔；台積電 ≤25%、其他 ≤10%，分母是 `nav_tradable`；現金 0–25%；整股 1,000 股；手續費 0.1425%（買賣都收）、證交稅 0.3%（賣出）；`hold` 的容差是 2% NAV。
- 我們的緩衝（§5.4）：持股 21–24 檔；加碼時其他單檔 ≤9%、台積電 ≤23.5%；20 日波動 >60% 的個股 ≤4%；現金下限 max(1.5%, 0.1 × 當日買賣總額)，上限 min(23%, 25% − 0.1 × 當日買賣總額)；Active Share 對每一檔主動 ETF ≥25%，且我方前 15 大至少 5 檔不在該 ETF 的前 15 大。
- D-Plan 數量上限：sources ≤50（目標 ≤30）、observations ≤100（目標 ≤60）、inferences ≤60、decisions ≤60、no_trade_decisions ≤30、orders ≤60；`basis_refs`、`premise_refs`、`source_ref` ≤10；`inference_refs` ≤8；`reason_refs` ≤5；`funding_for` ≤5；`logic` 20–1,000 字；`counter_evidence` ≤500 字或 null；`statement` 5–500 字；observation 的 `values` 只能是數字；編號從 1 連號、不跳號、不補零。
- 價量事實的來源：上市填 `twse`、上櫃填 `tpex`。資料包當來源時，`url` 填 `https://fundaiagent.esun-ai-challenge.tw/docs`、`authority` 填 `other`。
- 程式版的 `agent_metadata`：`model_provider` 填 `other`，`model_version` 填 `factor-baseline-<strategy.yaml 的 version>`；`code_version` 填 `git:<7 碼>`，有未提交的修改時改用內容雜湊（Task 21）。
- 可用資金用資料包的 `cash`，可賣股數用 `shares`；權重與現金比的分母用 `nav_tradable`，絕不用 `aum`；持股檔數只算 `shares > 0`。
- 機密（入口網站帳密、`CLAUDE_CODE_OAUTH_TOKEN`）只存在 Windows 認證管理員（keyring 服務名 `etf_agent`），不進 repo、不寫進 log。
- 證交所網站：Python 3.13 起要關掉 `ssl.VERIFY_X509_STRICT`（`research/stock150/fetch_flows.py` 的做法）；同一主機的請求至少間隔 3 秒；原始回應一律存快照。
- 每個 commit 訊息最後一行加 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`。

## Review Focus

1. **資料包 `missing` 含 `prev_settlement`**（`account`、`holdings` 是 null）：不能當成空手，任何版本都不送，回報「等待結算」並通知。→ Task 2、Task 20 的測試。
2. **只有應收配股（`shares` 0、`receivable_shares` > 0）或 `close_price` 為 null 的持股**：不下單、不計檔數，但要列進 `no_trade_decisions`。→ Task 4 的測試。
3. **浮點誤差讓官方公式少算一張**：整張中點的性質測試。→ Task 3 的測試。
4. **單一資料來源失敗或過期**（月營收當月還沒公布、Yahoo 缺最新一天、國際行情抓不到）：該因子當缺值（z = 0）、該盤勢訊號當 0，流程照跑並在事實清單標註；主動 ETF 持股過期時不開新部位（第一天例外，改成通知你）。→ Task 13、Task 20 的測試。
5. **被動超限**（資料包權重 >10%，台積電 >25%）：當天的程式版就減到 9%／24% 以下；加碼後超限會讓當天整批作廢。→ Task 17、Task 18 的測試。

## 模組地圖

| 模組 | 負責 | 任務 |
|---|---|---|
| `agent/timeutil.py`、`config.py`、`universe.py` | 時間格式、設定檔、標的池 | 1 |
| `agent/ingest/datapack.py` | 資料包 | 2 |
| `agent/risk/simulate.py` | 官方公式、整張中點、組合模擬 | 3 |
| `agent/dplan/model.py`、`assemble.py` | D-Plan 型別與組裝 | 4 |
| `agent/dplan/validate.py` | schema 與 8 項自我檢查 | 5 |
| `agent/ingest/http.py`、`snapshots.py`、`quotes.py` | 抓取、快照、日行情 | 6 |
| `agent/secrets.py`、`agent/llm/claude_runner.py` | 機密、`claude -p` | 7 |
| `agent/strategy_doc/` | 策略說明文件 | 8 |
| `agent/ingest/flows.py`、`market.py`、`exrights.py` | 法人、大盤、估值、除權息 | 9 |
| `agent/features/history.py` | 還原價歷史 | 10 |
| `agent/ingest/revenue.py` | 月營收 | 11 |
| `agent/ingest/intl.py`、`taifex.py`、`agent/features/market_panel.py` | 國際行情、夜盤、盤勢指標歷史 | 12 |
| `agent/features/risk_stats.py`、`factors.py` | beta、波動、成交金額、因子 | 13 |
| `agent/features/regime.py` | 盤勢分數 | 14 |
| `agent/features/facts.py`、`agent/dplan/templates.py` | 事實、來源、程式版敘述 | 15 |
| `agent/risk/active_share.py` | Active Share | 16 |
| `agent/features/baselines.py` | 三份基準組合 | 17 |
| `agent/risk/gate.py` | 風控閘門 | 18 |
| `agent/features/day1.py` | 第一天現金與結構覆蓋 | 19 |
| `agent/run_daily.py`、`journal.py`、`notify.py` | 每日串接、紀錄、通知 | 20 |
| `agent/version.py`、`scripts/*.ps1` | 版本識別、prod 目錄、排程 | 21 |

測試指令一律是 `.venv/Scripts/python -m pytest <檔案> -v`（Git Bash 與 PowerShell 都能用）。

---

### Task 1: 專案骨架、設定檔與標的池分組

**Files:**
- Create: `.gitignore`、`requirements.txt`、`pyproject.toml`、`agent/__init__.py`、`agent/timeutil.py`、`agent/config.py`、`agent/universe.py`、`config/rules.yaml`、`config/strategy.yaml`、`config/paths.yaml`、`config/catalysts.yaml`、`schemas/D-Plan.schema_v4.3.json`（複製根目錄官方檔）、`scripts/add_theme_group.py`、`tests/test_config.py`
- Modify: `data/universe.csv`（加 `theme_group` 欄）、`data/README.md`（說明新欄位）

**Interfaces:**
- Produces:
  - `agent.timeutil`：`TPE`（`timezone(timedelta(hours=8))`）、`now_tpe() -> datetime`、`iso(ts: datetime) -> str`（秒精度、`+08:00`）、`parse_iso(s: str) -> datetime`（接受微秒）
  - `agent.config`：`REPO_ROOT: Path`、`load_rules(path: Path | None = None) -> dict`、`load_strategy(path: Path | None = None) -> dict`、`load_llm(path: Path | None = None) -> dict`（Task 7 才建檔）、`load_paths(path: Path | None = None) -> Paths`
  - `Paths`（frozen dataclass）：`data_dir, runs_dir, inbox_dir, outbox_dir, history_dir, snapshots_dir, memory_dir, work_dir: Path`；全部在 `data_dir` 底下，`load_paths` 會建立資料夾
  - `agent.universe`：`StockInfo`（frozen：`code, name, market, list_rank: int, sector, sub_industry, ai_exposure, theme_group: str`；property `is_ai` 為 `ai_exposure in ("核心", "相關")`）、`load_universe(path: Path | None = None) -> dict[str, StockInfo]`

- [ ] **Step 1: 建 repo 與 venv**

```bash
git init -b main
py -3.14 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m pip freeze > requirements.lock
```
`requirements.txt`：`pandas`、`numpy`、`lxml`、`jsonschema`、`pyyaml`、`pytest`、`keyring`、`python-docx`、`pywin32`。`.gitignore`：`.venv/`、`__pycache__/`、`.pytest_cache/`、`DataPack/`、`research/**/raw/`、`.env`。Expected：安裝成功。

- [ ] **Step 2: 寫失敗的測試** `tests/test_config.py`

```python
from datetime import datetime, timedelta
from agent.config import load_rules, load_strategy, load_paths
from agent.timeutil import TPE, iso, parse_iso
from agent.universe import load_universe

def test_rules_values():
    r = load_rules()
    assert r["weight_cap"] == {"default": 0.10, "2330": 0.25}
    assert (r["fee_rate"], r["sell_tax_rate"], r["lot_size"]) == (0.001425, 0.003, 1000)
    assert r["schema_caps"]["observations"] == 100 and r["schema_caps"]["reason_refs"] == 5
    assert len(r["trading_days"]) == 24 and str(r["trading_days"][-1]) == "2026-11-27"
    assert len(r["active_etfs"]) == 30 and "00981A" in r["active_etfs"]

def test_strategy_values():
    s = load_strategy()
    assert s["regimes"]["risk_on"]["beta"] == [1.15, 1.25]
    assert s["regimes"]["risk_off"]["cash"] == [0.08, 0.15]
    assert s["add_cap"]["2330"] == 0.235
    for reg in ("risk_on", "neutral", "risk_off"):
        assert abs(sum(w[reg] for w in s["factor_weights"].values()) - 1) < 1e-9
    assert abs(sum(s["revenue_subweights"].values()) - 1) < 1e-9

def test_universe_theme_groups():
    u = load_universe()
    assert len(u) == 150 and sum(x.is_ai for x in u.values()) == 90
    assert len({x.theme_group for x in u.values()}) == 12
    assert u["2330"].theme_group == "晶圓與封測" and u["2412"].theme_group == "電信與公用"

def test_time_format():
    assert iso(datetime(2026, 10, 26, 19, 30, 5, 123456, tzinfo=TPE)) == "2026-10-26T19:30:05+08:00"
    assert parse_iso("2026-10-22T16:12:09.472317+08:00").utcoffset() == timedelta(hours=8)

def test_paths_created(tmp_path):
    cfg = tmp_path / "paths.yaml"
    cfg.write_text(f"data_dir: {tmp_path.as_posix()}/d\n", encoding="utf-8")
    p = load_paths(cfg)
    assert p.inbox_dir.is_dir() and p.work_dir.is_dir() and p.work_dir.parent == p.data_dir
```

- [ ] **Step 3: 跑測試確認失敗**：Expected FAIL（`ModuleNotFoundError: agent`）

- [ ] **Step 4: 寫設定檔**

`config/rules.yaml`（競賽常數，來源：競賽重點整理 §3–4、撰寫指南、schema v4.3）：
```yaml
holdings: {min: 20, max: 30}
weight_cap: {default: 0.10, "2330": 0.25}
cash_ratio: {min: 0.0, max: 0.25}
lot_size: 1000
fee_rate: 0.001425
sell_tax_rate: 0.003
posture_hold_tolerance: 0.02
passive_overweight_grace_days: 5
active_share: {min: 0.15, consecutive_days: 2, top_n: 15}
submission: {window_open: "19:30", deadline: "08:55", max_per_day: 25}
schema_caps: {sources: 50, observations: 100, inferences: 60, decisions: 60, no_trade_decisions: 30,
              orders: 60, basis_refs: 10, premise_refs: 10, source_ref: 10, inference_refs: 8,
              reason_refs: 5, funding_for: 5, logic: [20, 1000], counter_evidence_max: 500, statement: [5, 500]}
datapack_source: {url: "https://fundaiagent.esun-ai-challenge.tw/docs", authority: other, name: "競賽後台資料包"}
# 只做參考；交易日一律以資料包 trade_date 與平台窗口為準
trading_days: [2026-10-27, 2026-10-28, 2026-10-29, 2026-10-30, 2026-11-02, 2026-11-03, 2026-11-04, 2026-11-05,
               2026-11-06, 2026-11-09, 2026-11-10, 2026-11-11, 2026-11-12, 2026-11-13, 2026-11-16, 2026-11-17,
               2026-11-18, 2026-11-19, 2026-11-20, 2026-11-23, 2026-11-24, 2026-11-25, 2026-11-26, 2026-11-27]
us_close_tpe: [{from: 2026-10-27, to: 2026-11-02, time: "04:00"}, {from: 2026-11-03, to: 2026-11-30, time: "05:00"}]
us_holidays: [2026-11-26]
# 2026/9/11 證交所揭露（玉山挑戰賽_主動型ETF列表_v1.pdf），共 30 檔
active_etfs: ["00980A", "00982A", "00981A", "00983A", "00984A", "00985A", "00986A", "00989A", "00988A", "00991A",
              "00990A", "00987A", "00992A", "00994A", "00995A", "00993A", "00996A", "00400A", "00401A", "00997A",
              "00999A", "00403A", "00402A", "00404A", "00405A", "00406A", "00407A", "00408A", "00410A", "00409A"]
```

`config/strategy.yaml`（§5.4、§6.2–6.7 的數字；Plan 2 用到的預算與觸發也先放這裡）：
```yaml
version: "v2.4"
tsmc_code: "2330"
holdings_target: {min: 21, max: 24}
add_cap: {default: 0.09, "2330": 0.235}
passive_trim_to: {default: 0.09, "2330": 0.24}
near_cap_flag: {default: 0.095, "2330": 0.245}
high_vol: {vol20: 0.60, cap: 0.04}
cash_buffer: {floor_min: 0.015, floor_trade_mult: 0.10, ceil_max: 0.23, ceil_trade_mult: 0.10}
cash_band_halfwidth: 0.03
top10_min: 0.65
theme_group_cap: {default: 0.20, risk_off: 0.15}
liquidity: {any_min_ntd: 1.0e8, core_min_ntd: 3.0e8, core_weight: 0.03}
min_hold_days: 5
no_trade_band: {abs: 0.015, rel: 0.20}      # §6.4 的「1.5–2 個百分點」取 1.5
partial_move: 0.5
last_days_no_rebalance: 3
regime_change_turnover: 0.25
event_day_turnover: 0.12
event_days: [2026-11-10, 2026-11-13, 2026-11-20]   # 營收公布截止、MSCI 公布後、NVIDIA 財報後的交易日
regimes:
  risk_on:  {tsmc: [0.18, 0.20], cash: [0.015, 0.03], beta: [1.15, 1.25], ai_min: 0.80, high_beta_cap: 0.45, defensive_min: 0.00, turnover: 0.15, stance: aggressive}
  neutral:  {tsmc: [0.20, 0.22], cash: [0.02, 0.05],  beta: [1.00, 1.20], ai_min: 0.70, high_beta_cap: 0.35, defensive_min: 0.05, turnover: 0.12, stance: neutral}
  risk_off: {tsmc: [0.22, 0.24], cash: [0.08, 0.15],  beta: [0.80, 1.00], ai_min: 0.55, high_beta_cap: 0.20, defensive_min: 0.15, turnover: 0.12, stance: defensive}
high_beta_threshold: 1.5        # 一年 beta 原值
defensive_beta_max: 0.5
beta_shrink: 0.67               # 收縮後 = 0.67 × 原值 + 0.33
regime_score:
  thresholds: {risk_on: 2, risk_off: -3}
  exit_at: {risk_off: 0, risk_on: 0}
  cooldown_days: 2
  cooldown_override: {taiex_abs: 0.03, sox_abs: 0.05}
  taiex_trend: {ma: 20, slope_days: 5}
  otc_5d: {up: 0.02, down: -0.05}
  volatility: {low_pct: 0.50, high_pct: 0.80, rising_days: 5}
  foreign_fx: {sell_pct: 0.20, twd_weak: 0.01}
  sox_5d: {up: 0.03, down: -0.05}
  breadth_5d: {up: 0.60, down: 0.40}
factor_weights:
  revenue:      {risk_on: 0.40, neutral: 0.45, risk_off: 0.50}
  flow_trust:   {risk_on: 0.15, neutral: 0.20, risk_off: 0.20}
  flow_foreign: {risk_on: 0.10, neutral: 0.15, risk_off: 0.20}
  momentum_mid: {risk_on: 0.25, neutral: 0.10, risk_off: 0.00}
  catalyst:     {risk_on: 0.10, neutral: 0.10, risk_off: 0.10}
revenue_subweights: {sue: 0.35, yoy3m: 0.15, accel: 0.35, high12: 0.15}
revenue_months: 25
revenue_available_day: 11       # 第 m 月營收從 m+1 月 11 日起才用（法定 10 日前公布）
earnings_season: {from: 2026-11-01, to: 2026-11-16, weight_from_revenue: 0.10}   # Plan 2
flow: {window: 10, adv_window: 20, foreign_top_n_listed: 50}
momentum: {skip: 5, lookback: 60, ma: 60}
filters: {new_buy_penalty_5d_top_pct: 0.10, new_buy_penalty_sd: 0.5, no_new_buy_limit_up_days_5d: 2,
          risk_off_no_add_20d_bottom_pct: 0.10, valuation_penalty_top_pct: 0.10, valuation_penalty_sd: 0.5}
winsorize_z: 3.0
structure: {core_count: [10, 12], core_weight: [0.03, 0.09], defensive_count: {neutral: [1, 2], risk_off: [3, 5]},
            tail_weight: [0.008, 0.015], tail_max_lot_pct: 0.01, buy_rank_max: 12, sell_rank_min: 30,
            shortlist_ai: 30, shortlist_defensive: 10}
day1: {overlay_high_beta_cap: 0.20, gap_band_with_estimate: 0.05, gap_band_without_estimate: 0.10,
       f_margin_below_upper: 0.03, exclude_5d_top_pct: 0.10, rescale_threshold: 0.01}
drawdown: {stage1_dd: 0.08, stage1_cash_max: 0.15, stage2_dd: 0.12, stage2_budget_mult: 0.5}
active_share: {min: 0.25, min_diff_names: 5, max_age_days: 3, max_swaps: 8}
tilt_budget:                    # Plan 2
  prelim: {budget: 0.16, per_name: 0.03, tsmc_per_name: 0.02, max_new: 3, max_new_day1: 4, max_drop: 3}
  morning_same: {budget: 0.08, per_name: 0.02, max_new: 1, max_drop: 2}
  morning_change: {budget: 0.16, per_name: 0.03, max_new: 3, max_drop: 3}
  low_confidence_mult: 0.5
morning_triggers: {sox_abs: 0.03, tsm_adr_abs: 0.03, txf_night_abs: 0.015, us10y_bp: 15, brent_abs: 0.05}   # Plan 2
```
`day1.f_margin_below_upper: 0.03` 是從 §6.6 的兩個例子反推的：ĝ = 0、±5% 時取約 92%，±10% 時取約 88%，兩者都等於「上限減 3 個百分點」。

`config/paths.yaml`：`data_dir: C:/etf_agent_data`。`config/catalysts.yaml`：`catalysts: []`（格式：`{code, from, to, value, note, url}`；11/12 MSCI 公布後手動加，新增 +1、刪除 −1）。

- [ ] **Step 5: 實作三個模組，跑 `scripts/add_theme_group.py`**

`add_theme_group.py` 讀 `research/stock150/perf_150.csv` 的 `theme`，依下表寫入 `data/universe.csv` 的 `theme_group`（欄位接在 `ai_exposure` 後面）：

| perf_150 的 theme | theme_group |
|---|---|
| 晶圓代工/封測、矽晶圓/半導體材料 | 晶圓與封測 |
| IC設計/ASIC/IP | IC 設計 |
| PCB/CCL/載板/材料 | PCB/CCL/載板 |
| 散熱、電源/重電/電池 | 散熱與電源 |
| AI伺服器/ODM/PC/機構 | 伺服器 ODM |
| 網通/光通訊/連接 | 網通與光通訊 |
| 記憶體/儲存 | 記憶體 |
| 被動元件 | 被動元件 |
| 半導體設備/測試介面/廠務 | 測試介面與設備 |
| 金融 | 金融 |
| 電信 | 電信與公用 |
| 光學/面板/光電、電子通路、航運、傳產/內需、生技/遊戲 | 其他 |

- [ ] **Step 6: 跑測試確認通過**：Expected 5 passed
- [ ] **Step 7: Commit**

```bash
git add .
git commit -m "chore: project skeleton, contest rules and strategy config, theme groups" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
（之後每個任務的 commit 都同樣加上這一行。）

---

### Task 2: 資料包解析

**Files:**
- Create: `agent/ingest/__init__.py`、`agent/ingest/datapack.py`、`tests/test_datapack.py`、`tests/fixtures/datapack/`（規格書 §3.1、§3.2(a)、§3.2(b) 三個範例存成 `spec_3_1.json`、`spec_3_2a.json`、`spec_3_2b.json`；複製 `DataPack/DataPack_210_2026-10-23.json`；把 §3.1 的 6669 改成 `shares: 0, receivable_shares: 9913, tradable_weight: null` 存成 `spec_3_1_receivable.json`）

**Interfaces:**
- Consumes: `agent.timeutil.parse_iso`
- Produces:
  - `Holding`（frozen：`code: str, shares: int, receivable_shares: int, close_price: float | None, tradable_weight: float | None`）
  - `Account`（frozen：`cash, nav_tradable, aum, receivable_cash: float, cash_ratio_tradable: float | None, holdings_count: int`）
  - `DataPack`（frozen）：`team_id: str, trade_date: date, as_of_date: date | None, generated_at: datetime, missing: tuple[str, ...], prev_outcome: str, void_reasons: tuple[str, ...], excluded_codes: tuple[str, ...], account: Account | None, holdings: tuple[Holding, ...] | None, violations: int, notices: int, incidents: tuple[dict, ...], path: Path`
    - properties：`settled`（`"prev_settlement" not in missing and account is not None`）、`tradable_shares -> dict[str, int]`（只含 `shares > 0`）、`receivable_only -> tuple[str, ...]`、`is_day1`（已結算、`as_of_date` 為 None、`holdings == ()`）、`prices_from_pack -> dict[str, float]`（非 null 的 `close_price`）
  - `class SettlementMissing(RuntimeError)`
  - `load_datapack(path: Path) -> DataPack`、`require_settled(dp: DataPack) -> None`、`find_latest_datapack(inbox: Path, trade_date: date | None = None) -> Path | None`（同一交易日有多個檔案時取 `generated_at` 最新的；檔名可能帶「 (1)」）

- [ ] **Step 1: 寫失敗的測試**

```python
FIX = Path(__file__).parent / "fixtures" / "datapack"

def test_regular_pack():
    dp = load_datapack(FIX / "spec_3_1.json")
    assert dp.settled and dp.account.nav_tradable == 999795141.0
    assert len(dp.tradable_shares) == 22 and dp.tradable_shares["2330"] == 73000

def test_day1_pack():
    dp = load_datapack(FIX / "spec_3_2a.json")
    assert dp.settled and dp.is_day1 and dp.account.cash == 1_000_000_000.0 and dp.holdings == ()

def test_settlement_missing():
    dp = load_datapack(FIX / "spec_3_2b.json")
    assert not dp.settled and dp.holdings is None
    with pytest.raises(SettlementMissing):
        require_settled(dp)

def test_real_beta_pack():
    dp = load_datapack(FIX / "DataPack_210_2026-10-23.json")
    assert dp.team_id == "TEAM_11291" and not dp.settled and dp.violations == 1
    assert dp.generated_at.microsecond == 472317

def test_receivable_only_row():
    dp = load_datapack(FIX / "spec_3_1_receivable.json")
    assert "6669" not in dp.tradable_shares and dp.receivable_only == ("6669",)
    assert len(dp.tradable_shares) == 21

def test_find_latest(tmp_path):
    a = json.loads((FIX / "spec_3_2a.json").read_text(encoding="utf-8"))
    (tmp_path / "DataPack_210_2026-10-27.json").write_text(json.dumps(a), encoding="utf-8")
    a["generated_at"] = "2026-10-27T05:30:00+08:00"
    (tmp_path / "DataPack_210_2026-10-27 (1).json").write_text(json.dumps(a), encoding="utf-8")
    assert find_latest_datapack(tmp_path, date(2026, 10, 27)).name == "DataPack_210_2026-10-27 (1).json"
```
- [ ] **Step 2: 跑測試確認失敗**（ImportError）
- [ ] **Step 3: 實作 `agent/ingest/datapack.py`**：純解析，不做網路；`find_latest_datapack` 比對內容裡的 `trade_date`，不靠檔名。
- [ ] **Step 4: 跑測試確認通過**：Expected 6 passed
- [ ] **Step 5: Commit**：`feat: parse DataPack with settlement and receivable handling`

---

### Task 3: 官方股數公式、整張中點與組合模擬

**Files:**
- Create: `agent/risk/__init__.py`、`agent/risk/simulate.py`、`tests/test_simulate.py`

**Interfaces:**
- Produces:
  - `official_target_shares(target_weight: float, nav_tradable: float, prev_close: float, lot: int = 1000) -> int`：`floor(target_weight × nav ÷ price ÷ lot) × lot`（撰寫指南 §⑥）
  - `lots_for_weight(weight: float, prev_close: float, nav_tradable: float, cap: float | None = None, lot: int = 1000) -> int`：`floor(weight × nav ÷ (price × lot) + 0.5)`；有 `cap` 時遞減到 `k × lot × price ÷ nav ≤ cap`
  - `lot_midpoint_weight(lots: int, prev_close: float, nav_tradable: float, lot: int = 1000) -> float`：`lots == 0` 回 0.0，否則 `(lots + 0.5) × lot × price ÷ nav`（§5.5）
  - `Order`（frozen：`ticker: str, side: str, shares: int`；side 是 `"BUY"` 或 `"SELL"`）
  - `derive_orders(target_shares: dict[str, int], current_shares: dict[str, int]) -> list[Order]`：差額非 0 的都出單；先賣後買，同方向依代號排序
  - `SimResult`（frozen：`cash_after, nav_after, buy_value, sell_value, fees, taxes, cash_ratio_after, gross_trade_ratio, net_buy_ratio: float; shares_after: dict[str, int]; weights_after: dict[str, float]; holdings_count_after: int`）；`gross_trade_ratio`、`net_buy_ratio` 的分母是交易前的 NAV
  - `simulate(cash: float, current_shares: dict[str, int], prev_close: dict[str, float], orders: list[Order], fee_rate: float, sell_tax_rate: float) -> SimResult`

- [ ] **Step 1: 寫失敗的測試**

```python
def test_official_formula_matches_examples():          # TEAM_042／043 範例的推導
    assert official_target_shares(0.23, 102_000_000, 1480) == 15_000
    assert official_target_shares(0.045, 102_000_000, 42.5) == 108_000
    assert official_target_shares(0.03, 102_000_000, 1250) == 2_000

def test_lot_midpoint_property():                      # Review Focus 3
    rng = random.Random(42)
    for _ in range(5000):
        p = round(rng.uniform(10, 20000), 2); nav = rng.uniform(5e8, 1.5e9); k = rng.randint(0, 2000)
        assert official_target_shares(lot_midpoint_weight(k, p, nav), nav, p) == k * 1000

def test_lots_for_weight_respects_cap():
    assert lots_for_weight(0.0905, 1000.0, 1e9) == 91
    assert lots_for_weight(0.0905, 1000.0, 1e9, cap=0.09) == 90

def test_derive_orders():
    assert derive_orders({"2330": 15000, "2891": 108000}, {"2330": 17000}) == [
        Order("2330", "SELL", 2000), Order("2891", "BUY", 108000)]

def test_simulate_costs():
    r = simulate(7_000_000, {"2330": 17000}, {"2330": 1480.0, "2891": 42.5},
                 [Order("2330", "SELL", 2000), Order("2891", "BUY", 108000)], 0.001425, 0.003)
    assert (r.buy_value, r.sell_value) == (4_590_000, 2_960_000)
    assert round(r.fees, 2) == 10758.75 and round(r.taxes, 2) == 8880.0
    assert round(r.cash_after, 2) == 5_350_361.25
    assert r.shares_after == {"2330": 15000, "2891": 108000} and r.holdings_count_after == 2
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作 `agent/risk/simulate.py`**（手續費、稅都用浮點、不取整；`shares_after` 去掉 0 股）
- [ ] **Step 4: 跑測試確認通過**：Expected 5 passed
- [ ] **Step 5: Commit**：`feat: official share formula, lot midpoint, portfolio simulation`

---

### Task 4: D-Plan 組裝

**Files:**
- Create: `agent/dplan/__init__.py`、`agent/dplan/model.py`、`agent/dplan/assemble.py`、`tests/test_assemble.py`

**Interfaces:**
- Consumes: `DataPack`、`simulate`、`lot_midpoint_weight`、`official_target_shares`、`iso`
- Produces（`agent/dplan/model.py`，全部 frozen dataclass；`key` 是臨時代號，最後才轉成 S/O/I/D）：
  - `SourceRef(key, authority, url, content_as_of: datetime, name: str | None = None, fetched_at: datetime | None = None)`
  - `Fact(key, source_keys: tuple[str, ...], statement: str, values: dict[str, float], topic: str | None = None)`
  - `InferenceSpec(key, fact_keys: tuple[str, ...], logic: str, counter_evidence: str | None, conclusion: str | None = None, confidence: float | None = None)`
  - `MarketViewSpec(fact_keys: tuple[str, ...], logic: str, regime: str, stance: str, counter_evidence: str | None, confidence: float | None = None)`
  - `TickerPlan(ticker, target_shares: int, inference_keys: tuple[str, ...], risk_check: str | None = None)`
  - `RunMeta(model_provider, model_version, run_started_at: datetime, code_version, input_tokens: int | None = None, output_tokens: int | None = None, tool_use_count: int | None = None)`
  - `PlanInputs(dp: DataPack, prev_close: dict[str, float], plans: dict[str, TickerPlan], facts: dict[str, Fact], sources: dict[str, SourceRef], inferences: dict[str, InferenceSpec], market_view: MarketViewSpec, meta: RunMeta, cash_band_halfwidth: float = 0.03)`
  - `class PlanTooLarge(ValueError)`
- Produces（`agent/dplan/assemble.py`）：
  - `build_dplan(inp: PlanInputs, rules: dict) -> dict`
  - `finalize_metadata(doc: dict, completed_at: datetime) -> dict`（上傳前才寫 `run_completed_at`）
  - `dplan_filename(doc: dict) -> str`（`D-Plan_<team_id>_<trade_date>.json`）、`write_dplan(doc: dict, out_dir: Path) -> Path`（UTF-8、`ensure_ascii=False`、縮排 2）

`build_dplan` 的規則：
1. 資料包每一檔持股（含只有應收配股的）都要有 `TickerPlan`，否則 `ValueError("coverage: <code>")`。`close_price` 為 null、或交易所沒有前日收盤價的股票，`target_shares` 必須等於現有股數，否則 `ValueError`。
2. 每檔以 `target_shares − tradable shares` 推出委託；委託為 0 的放進 `no_trade_decisions`（`reason_refs` = 推論代號，最多 5 個）。動作：原股數 0 且買進 → BUY；有股數且買進 → ADD；目標 0 → SELL_ALL；其餘賣出 → TRIM。
3. 決策的 `target_weight` = `lot_midpoint_weight(target_shares ÷ 1000, ...)`（SELL_ALL 填 0）；再用 `official_target_shares` 驗算，不等於 `target_shares` 就丟 `AssertionError`。
4. `derivation_detail` 格式：`target_shares = floor({tw:.6f}×{nav:,.0f} / {price:g} / 1000)×1000 = {target:,}；現持 {cur:,} → {side} {qty:,}`。
5. posture：用 `simulate` 算淨買超（分母是交易前 NAV）；>2% 為 increase，<−2% 為 reduce，其餘 hold。`target_cash_pct_range` = 預估現金比 ± `cash_band_halfwidth`，截在 0–0.25。
6. `funding_for`：逐筆賣出檢查「拿掉這一筆後現金比 < 宣告下限」，成立才標記；指向金額最大的最多 5 筆 BUY／ADD。
7. 編號：只保留真的被引用的推論、事實、來源。決策依 SELL_ALL、TRIM、ADD、BUY 再依代號排序編 D1…；推論依第一次被決策或 no-trade 引用的順序編 I1…；事實依市場判斷、再依推論的引用順序編 O1…；來源依事實的引用順序編 S1…；委託順序和決策相同。
8. 任何數量超過 `rules["schema_caps"]` 就丟 `PlanTooLarge`。程式版不填 `confidence`。

- [ ] **Step 1: 寫失敗的測試**（輔助函式 `make_inputs(dp, targets, prev_close)` 為每檔產生一筆收盤價事實、一筆推論，加上兩筆市場事實，其中一筆不被引用）

```python
def test_buy_actions_ids_and_formula():
    doc = build_dplan(make_inputs(day1_pack(), {"2330": 80_000, "2317": 300_000},
                                  {"2330": 1480.0, "2317": 256.0}), RULES)
    assert [d["action"] for d in doc["decisions"]] == ["BUY", "BUY"]
    for d, o in zip(doc["decisions"], doc["orders"]):
        assert o["side"] == "BUY" and o["decision_ref"] == d["decision_id"]
        assert official_target_shares(d["target_weight"], 1e9, PRICES[d["ticker"]]) == o["shares"]
    for layer, key, p in (("sources", "source_id", "S"), ("observations", "obs_id", "O"),
                          ("inferences", "inf_id", "I"), ("decisions", "decision_id", "D")):
        assert [x[key] for x in doc[layer]] == [f"{p}{i}" for i in range(1, len(doc[layer]) + 1)]
    assert doc["market_view"]["posture"]["net_exposure_intent"] == "increase"

def test_unreferenced_fact_pruned(): ...   # 沒被引用的市場事實不在 observations

def test_receivable_only_goes_to_no_trade():    # Review Focus 2
    dp = load_datapack(FIX / "spec_3_1_receivable.json")
    doc = build_dplan(make_inputs(dp, dict(dp.tradable_shares) | {"6669": 0}, PACK_PRICES), RULES)
    assert "6669" in [n["ticker"] for n in doc["no_trade_decisions"]]
    assert all(o["ticker"] != "6669" for o in doc["orders"])

def test_null_price_must_hold():                # Review Focus 2：改動沒有價格的持股要丟 ValueError
def test_missing_plan_for_holding_raises():     # 少一檔持股的計畫 → ValueError("coverage: ...")

def test_funding_for_marks_only_needed_sells():
    # 現金 2%；賣 A 5%、賣 C 1%、買 B 5% → 只有 A 被標記，且拿掉 A 後現金比 < 宣告下限
    doc = build_dplan(rotation_inputs(), RULES)
    marked = {d["ticker"] for d in doc["decisions"] if "funding_for" in d}
    assert marked == {"A_CODE"}

def test_caps_enforced():                       # 61 筆 BUY → PlanTooLarge
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作 `model.py`、`assemble.py`**
- [ ] **Step 4: 跑測試確認通過**：Expected 7 passed
- [ ] **Step 5: Commit**：`feat: assemble D-Plan with derived actions, posture, funding and renumbering`

---

### Task 5: D-Plan 驗證（schema 與撰寫指南 8 項自我檢查）

**Files:**
- Create: `agent/dplan/validate.py`、`tests/test_validate.py`、`tests/fixtures/dplan/`（複製 `D-Plan_TEAM_042_2026-10-28.json`、`D-Plan_TEAM_043_2026-10-28.json`）

**Interfaces:**
- Consumes: `simulate`、`official_target_shares`、`DataPack`、`StockInfo`
- Produces：`Issue`（frozen：`code: str, message: str`），以及：
  - `check_schema(doc) -> list[Issue]`：`jsonschema.Draft202012Validator`，schema 讀 `schemas/D-Plan.schema_v4.3.json`，code `SCHEMA`
  - `check_reference_chain(doc) -> list[Issue]`：C1；codes `REF_MISSING`、`ID_FORMAT`（補零、跳號、重複）
  - `check_orders(doc, nav_tradable, prev_close, current_shares) -> list[Issue]`：C2；code `ORDER_MISMATCH`
  - `check_posture_direction(doc, nav_tradable, prev_close, current_shares) -> list[Issue]`：C3 方向；code `POSTURE_DIRECTION`
  - `check_cash_range(doc, cash, prev_close, current_shares, rules) -> list[Issue]`：C3 現金區間；code `CASH_RANGE`
  - `check_post_trade(doc, dp, prev_close, rules) -> list[Issue]`：C4；codes `HOLDINGS_COUNT`、`WEIGHT_CAP`、`CASH_BOUNDS`
  - `check_theme_share(doc, dp, prev_close, universe, min_ai_share) -> list[Issue]`：C5；code `THEME_SHARE`
  - `check_funding(doc, dp, prev_close, rules) -> list[Issue]`：C6；codes `FUNDING_TARGET`、`FUNDING_NO_GAP`
  - `check_coverage(doc, dp) -> list[Issue]`：C7；codes `COVERAGE_MISSING`、`COVERAGE_DUPLICATE`（資料包每一列持股都要出現，含只有應收配股的）
  - `check_filename(path: Path, doc) -> list[Issue]`：C8；code `FILENAME`
  - `self_check(doc, dp, prev_close, universe, rules, min_ai_share, path: Path | None = None) -> list[Issue]`：跑全部

- [ ] **Step 1: 寫失敗的測試**

TEAM_042 範例無法和任何一致的資料包同時通過 C4、C7（它宣稱 25 檔，卻只列 2 檔續抱），所以官方範例只驗不依賴完整持股的檢查：

```python
NAV, PRICES = 102_000_000, {"2330": 1480.0, "2891": 42.5, "2454": 1250.0}
CUR = {"2330": 17000}

def test_team042_passes():
    doc = load("D-Plan_TEAM_042_2026-10-28.json")
    assert check_schema(doc) == [] and check_reference_chain(doc) == []
    assert check_orders(doc, NAV, PRICES, CUR) == []
    assert check_posture_direction(doc, NAV, PRICES, CUR) == []      # 淨買 163 萬 ≤ 2% NAV → hold

def test_team043_three_errors():
    doc = load("D-Plan_TEAM_043_2026-10-28.json")
    assert [i.code for i in check_reference_chain(doc)] == ["REF_MISSING"]          # D3 → I9
    assert [i.code for i in check_orders(doc, NAV, PRICES, CUR)] == ["ORDER_MISMATCH"]   # 2330 應賣 2000
    assert [i.code for i in check_posture_direction(doc, NAV, PRICES, CUR)] == ["POSTURE_DIRECTION"]  # reduce 卻淨買 413 萬

def test_assembled_doc_passes_all(tmp_path):      # 用 Task 4 的 22 檔建倉輸入，經 write_dplan 寫檔後跑 self_check
    assert self_check(doc, dp, prices, UNIVERSE, RULES, 0.70, path) == []

def test_id_format(): ...        # "S01" 或 S1、S3 → ID_FORMAT
def test_post_trade(): ...       # 19 檔 → HOLDINGS_COUNT；單檔 10.5% → WEIGHT_CAP；現金 −1% → CASH_BOUNDS
def test_coverage(): ...         # 漏列持股 → COVERAGE_MISSING；同檔兩邊都寫 → COVERAGE_DUPLICATE
def test_filename(): ...         # 檔名日期和 trade_date 不同 → FILENAME
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作 `agent/dplan/validate.py`**
- [ ] **Step 4: 跑測試確認通過**：Expected 7 passed
- [ ] **Step 5: Commit**：`feat: D-Plan schema validation and the guide's eight self-checks`

---

### Task 6: 官方日行情與第一份程式版 D-Plan（10/23 里程碑）

**Files:**
- Create: `agent/ingest/http.py`、`agent/ingest/snapshots.py`、`agent/ingest/quotes.py`、`scripts/capture_fixture.py`、`scripts/smoke_day1.py`、`tests/test_quotes.py`、`tests/fixtures/quotes/`

**Interfaces:**
- Produces:
  - `http_get(url: str, *, params: dict | None = None, timeout: int = 40, tries: int = 4, min_interval: float = 0.0, relaxed_tls: bool = False) -> bytes`：瀏覽器 User-Agent；429／5xx 退避重試；`min_interval` 是同一主機的最短間隔；`relaxed_tls` 關掉 `VERIFY_X509_STRICT`（`twse.com.tw` 一律開）
  - `Snapshot`（frozen：`key, url, authority: str, content_as_of: datetime, fetched_at: datetime, sha256: str, path: Path`）；`key` 格式是 `<authority>.<endpoint>[.<參數>]`，例如 `twse.stock_day_all`、`twse.t86.20261022`
  - `save_snapshot(store: Path, key, url, authority, content_as_of: datetime, body: bytes) -> Snapshot`：存成 `store/<YYYYMMDD>/<key>__<sha8>.bin`，並在 `store/index.jsonl` 追加一行
  - `DailyQuote`（frozen：`code: str, day: date, close: float | None, volume: int, value: float, change: float | None`；`value` 單位是元）
  - `parse_twse_stock_day_all(body: bytes, day: date) -> dict[str, DailyQuote]`、`parse_tpex_daily_close(body: bytes, day: date) -> dict[str, DailyQuote]`：收盤價為「--」或空白時填 None；payload 有日期欄而且不等於 `day` 時丟 `StaleData`
  - `fetch_daily_quotes(day: date, store: Path) -> tuple[dict[str, DailyQuote], list[Snapshot]]`：證交所 OpenAPI `https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL` 與櫃買 OpenAPI `https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes`（兩者都只給最新一天）；`content_as_of` = `day` 的 18:30

- [ ] **Step 1: 擷取 fixture**：`.venv/Scripts/python scripts/capture_fixture.py quotes`，把兩個回應各留 2330、2317、3711（上市）與 5274、3529（上櫃）存進 `tests/fixtures/quotes/`。人工核對一筆收盤價和證交所網站一致，並確認欄位名稱與單位。
- [ ] **Step 2: 寫失敗的測試**（斷言值取自 fixture，例如 `q["2330"].close == <fixture 裡的值>`、`q["2330"].value > 0`、收盤價「--」的列 `close is None`、日期不符丟 `StaleData`）
- [ ] **Step 3: 跑測試確認失敗**
- [ ] **Step 4: 實作 `http.py`、`snapshots.py`、`quotes.py`**
- [ ] **Step 5: 跑測試確認通過**
- [ ] **Step 6: 寫 `scripts/smoke_day1.py` 並執行**：抓 10/22 的行情（10/23–10/26 休市，最新一天就是 10/22）→ 以 §3.2(a) 範例為底，`team_id` 改 `TEAM_11291`、`trade_date` 改 `2026-10-27`，做成全現金資料包 → 測試用權重：台積電 20%，加上 `ai_exposure` 為核心、上市優先、依 `list_rank` 取的 21 檔，每檔 3.24%（合計 88.04%）→ `lots_for_weight` → 每檔一筆收盤價事實、一筆推論，加上帳戶事實與市場判斷文字 → `build_dplan` → `write_dplan` 到 `<runs_dir>/smoke/` → `self_check(min_ai_share=0.70)`。`model_version` 填 `factor-baseline-smoke`。

Run: `.venv/Scripts/python scripts/smoke_day1.py`
Expected：印出 `issues: 0`、22 檔、預估現金比約 12%，以及 D-Plan 檔案路徑。

- [ ] **Step 7: Commit**：`feat: official daily quotes with snapshots; day-1 smoke D-Plan`

---

### Task 7: CLI 實測、固定版本執行檔、token 與最小 claude runner

**Files:**
- Create: `config/llm.yaml`、`agent/secrets.py`、`agent/llm/__init__.py`、`agent/llm/claude_runner.py`、`scripts/cli_spike.py`、`docs/cli-spike-2026-10-23.md`、`tests/test_claude_runner.py`、`tests/fixtures/claude/success.jsonl`

**Interfaces:**
- Produces:
  - `agent.secrets`：`SERVICE = "etf_agent"`、`get_secret(name: str) -> str`（沒有就丟 `KeyError`）、`set_secret(name: str, value: str) -> None`；命令列 `python -m agent.secrets set <NAME>` 用 `getpass` 讀入
  - `ClaudeResult`（frozen：`ok: bool, structured: dict | None, model: str | None, session_id: str | None, input_tokens: int | None, output_tokens: int | None, error_kind: str | None, exit_code: int | None, stderr: str`）
  - `build_claude_args(cfg: dict, system_prompt_file: Path, schema: dict) -> list[str]`：§5.3 的參數清單，`system_prompt_flag`、`tools_value` 取自 `cfg`
  - `build_claude_env(base: Mapping[str, str], token: str, cfg: dict) -> dict[str, str]`：移除 `ANTHROPIC_API_KEY`、`ANTHROPIC_AUTH_TOKEN`；設定 `CLAUDE_CODE_OAUTH_TOKEN`、`CLAUDE_CONFIG_DIR`、`DISABLE_UPDATES=1`
  - `parse_stream_json(lines: Iterable[str]) -> ClaudeResult`：exit code 0、結果 `subtype == "success"`、有 `structured_output`，三者都成立才算成功（§5.3）；`system/api_retry` 事件的錯誤類別依序找 `error`、`error_type`、`category` 欄位
  - `preflight(work_dir: Path) -> list[str]`：工作目錄與每一層上層有 `CLAUDE.md` 或 `.claude/` 就列為問題
  - `run_structured(user_input: str, system_prompt: str, schema: dict, *, run_dir: Path, cfg: dict | None = None, timeout_s: int | None = None) -> ClaudeResult`：系統提示寫進 `run_dir/system.md`，`user_input` 從 stdin 傳入，stream-json 存成 `run_dir/stream.jsonl`；以 `CREATE_NEW_PROCESS_GROUP` 啟動，逾時先送 `CTRL_BREAK_EVENT`，30 秒後再強制結束

`config/llm.yaml`：
```yaml
exe: C:/etf_agent_bin/claude-2.1.308.exe
config_dir: C:/etf_agent_cfg/claude
work_dir: C:/etf_agent_data/work          # 不能在使用者家目錄下：C:\Users\<user> 有 .claude\
model: claude-opus-5-5
effort: medium
fallback_model: claude-sonnet-5-5
max_turns: 6
system_prompt_flag: --system-prompt-file  # 實測不行就改 --append-system-prompt-file
tools_value: ""                           # 實測不行就改 Read，並加 blockReadsOutsideWorkingDirectories
timeouts: {prelim: 900, final: 600, strategy_doc: 600}
token_secret: CLAUDE_CODE_OAUTH_TOKEN
```

- [ ] **Step 1（你）：產生並存 token**：在你自己的終端機執行 `claude setup-token`，再執行 `.venv\Scripts\python -m agent.secrets set CLAUDE_CODE_OAUTH_TOKEN`，貼上 token（畫面不會顯示）。
- [ ] **Step 2: 固定版本的執行檔**（PowerShell）

```powershell
New-Item -ItemType Directory -Force C:\etf_agent_bin, C:\etf_agent_cfg\claude, C:\etf_agent_data\work
Copy-Item "$env:USERPROFILE\.local\share\claude\versions\2.1.308" C:\etf_agent_bin\claude-2.1.308.exe
C:\etf_agent_bin\claude-2.1.308.exe --version
```
Expected：`2.1.308`。本機 10/23 06:18 又自動更新到 2.1.309，所以一定要用複本。

- [ ] **Step 3: 寫失敗的單元測試**（不呼叫真的 CLI）

```python
def test_args_have_no_tools_and_schema(tmp_path):
    a = build_claude_args(CFG, tmp_path / "system.md", {"type": "object"})
    assert a[0].endswith("claude-2.1.308.exe") and a[1] == "-p"
    assert a[a.index("--tools") + 1] == "" and a[a.index("--output-format") + 1] == "stream-json"
    assert json.loads(a[a.index("--json-schema") + 1]) == {"type": "object"}
    assert a[a.index("--setting-sources") + 1] == "" and "--strict-mcp-config" in a

def test_env_strips_api_keys():
    env = build_claude_env({"ANTHROPIC_API_KEY": "x", "ANTHROPIC_AUTH_TOKEN": "y", "PATH": "p"}, "tok", CFG)
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok" and env["DISABLE_UPDATES"] == "1"

def test_parse_success_fixture():
    r = parse_stream_json(open(FIX / "success.jsonl", encoding="utf-8"))
    assert r.ok and isinstance(r.structured, dict) and r.model

def test_parse_rate_limit():
    lines = [json.dumps({"type": "system", "subtype": "api_retry", "error": "rate_limit"}),
             json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True})]
    r = parse_stream_json(lines)
    assert not r.ok and r.error_kind == "rate_limit"

def test_preflight_finds_parent_claude_md(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("x"); w = tmp_path / "a" / "work"; w.mkdir(parents=True)
    assert any("CLAUDE.md" in p for p in preflight(w))
```
- [ ] **Step 4: 實作 `secrets.py`、`claude_runner.py`**
- [ ] **Step 5: 跑 CLI 實測**：`.venv/Scripts/python scripts/cli_spike.py`，用極小的提示和 schema（`{"answer": string}`）依序驗證 §11 標示 10/23 的 5 項：`--tools ""` 搭配 `--json-schema` 有沒有 `structured_output`；`--system-prompt-file` 在 setup-token 登入下可不可用；`system/init` 的 plugins、MCP、hooks 是否都是空的；複本與 `DISABLE_UPDATES`；`authMethod`。結果寫進 `docs/cli-spike-2026-10-23.md`。哪一項不行就改 `config/llm.yaml` 的對應退路再試。成功那次的 stream-json 只留 parser 需要的欄位，存成 `tests/fixtures/claude/success.jsonl`。
- [ ] **Step 6: 跑測試確認通過**：Expected 5 passed
- [ ] **Step 7: Commit**：`feat: pinned claude CLI, keyring secrets, minimal structured runner; CLI spike results`

---

### Task 8: 策略說明文件（P0，10/24 上傳）

**Files:**
- Create: `agent/strategy_doc/__init__.py`、`__main__.py`、`generate.py`、`render.py`、`agent_runtime/prompts/strategy_doc.md`、`tests/test_strategy_doc.py`

**Interfaces:**
- Consumes: `run_structured`、`load_strategy`
- Produces:
  - `StrategyDoc`（frozen：`name, theme, philosophy: str`）
  - `check_strategy_doc(d: StrategyDoc) -> list[str]`：名稱 ≤20 字、以「主動」開頭、只含中文或英文字母（範本寫「限使用中文或英文」）；主題 ≤50 字；理念 100–300 字；字數用 `len()`
  - `generate_strategy_doc(strategy: dict, runner: Callable = run_structured, tries: int = 3) -> StrategyDoc`：輸出 schema 是 `{name ≤20, theme ≤50, philosophy 100–300}`；沒通過檢查就把原因附在下一次的提示裡重產
  - `render_docx(d: StrategyDoc, template: Path, out_docx: Path) -> Path`：範本只有一個 3×2 表格，第 1 欄是標題，內容填進同列第 2 欄
  - `docx_to_pdf(docx: Path, pdf: Path) -> Path`：Word COM（`win32com.client.DispatchEx("Word.Application")`，`SaveAs2(FileFormat=17)`）；失敗就丟 `RuntimeError` 並提示手動另存 PDF；檔案 >5 MB 丟錯

`strategy_doc.md` 要寫進的內容（§5.9）：營收成長與加速、法人籌碼是主要選股因子，中期價格動能依盤勢啟用；用波動度控制部位；盤勢轉弱時輪動到台積電、低波動與防禦族群。不承諾報酬，不寫具體個股、權重，或會被策略調整推翻的數字。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_check_rules():
    ok = StrategyDoc("主動AI供應鏈輪動", "以台灣 AI 供應鏈為核心", "理" * 150)
    assert check_strategy_doc(ok) == []
    assert check_strategy_doc(StrategyDoc("AI供應鏈主動", ok.theme, ok.philosophy))       # 不以主動開頭
    assert check_strategy_doc(StrategyDoc("主動AI50", ok.theme, ok.philosophy))           # 有數字
    assert check_strategy_doc(StrategyDoc(ok.name, ok.theme, "短" * 99))                  # 理念不到 100 字

def test_generate_retries_with_reasons():
    calls = []
    def fake(user_input, system_prompt, schema, **kw):
        calls.append(user_input)
        good = {"name": "主動AI供應鏈輪動", "theme": "AI 供應鏈", "philosophy": "理" * 150}
        bad = dict(good, name="AI 輪動")
        return ClaudeResult(True, bad if len(calls) == 1 else good, "m", "s", 1, 1, None, 0, "")
    d = generate_strategy_doc(load_strategy(), runner=fake)
    assert d.name == "主動AI供應鏈輪動" and len(calls) == 2 and "主動" in calls[1]

def test_render_docx_roundtrip(tmp_path):
    out = render_docx(StrategyDoc("主動AI供應鏈輪動", "主題", "理" * 150), TEMPLATE, tmp_path / "a.docx")
    t = docx.Document(out).tables[0]
    assert t.cell(0, 1).text == "主動AI供應鏈輪動" and t.cell(2, 1).text == "理" * 150
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 3 passed
- [ ] **Step 5: 產出 PDF**：`.venv/Scripts/python -m agent.strategy_doc`，印出三個欄位，並寫出 `<outbox>/策略說明文件_TEAM_11291.docx` 與 `.pdf`。內容完全由 Agent 產出；你只負責上傳 PDF（期限 10/26 23:59，建議 10/24 前）。
- [ ] **Step 6: Commit**：`feat: strategy document generator (claude -p, docx template, PDF)`

---

### Task 9: 法人、大盤、估值、除權息（官方資料）

**Files:**
- Create: `agent/ingest/flows.py`、`agent/ingest/market.py`、`agent/ingest/exrights.py`、`tests/test_official_ingest.py`、`tests/fixtures/official/`

**Interfaces:**
- Consumes: `http_get`、`save_snapshot`
- Produces:
  - `InstFlow`（frozen：`code: str, day: date, foreign_net_shares: int, trust_net_shares: int`）；`fetch_inst_flows(day, store) -> tuple[dict[str, InstFlow], list[Snapshot]]`：證交所 `https://www.twse.com.tw/rwd/zh/fund/T86?date={YYYYMMDD}&selectType=ALLBUT0999&response=json`，櫃買 `https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={YYYY/MM/DD}&response=json`
  - `MarketDay`（frozen：`day: date, taiex_close: float, taiex_chg_pct: float, up_count: int, down_count: int, foreign_net_value: float, otc_close: float | None`）；`fetch_market_day(day, store) -> tuple[MarketDay, list[Snapshot]]`：`https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={YYYYMMDD}&type=MS&response=json`（加權收盤與上市漲跌家數）、`https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={YYYYMMDD}&response=json`（外資買賣超金額）；櫃買指數先找櫃買官方端點，找不到就用鉅亨網 `TWS:OTC01:INDEX`（`research/stock150/fetch_prices.py` 的 `cnyes()`，authority 填 `vendor`）
  - `fetch_pe(day, store) -> tuple[dict[str, float | None], list[Snapshot]]`：`.../afterTrading/BWIBBU_d?date={YYYYMMDD}&selectType=ALL&response=json`、`https://www.tpex.org.tw/www/zh-tw/afterTrading/peQryDate?date={YYYY/MM/DD}&response=json`
  - `ExRight`（frozen：`code: str, ex_date: date, cash_dividend: float, stock_ratio: float`；`stock_ratio` 是每股配發的股數，緯穎 1:2.98 就是 1.98）；`fetch_ex_rights(start: date, end: date, store) -> tuple[list[ExRight], list[Snapshot]]`：證交所 `TWT49U`（計算結果）與 `TWT48U`（預告），櫃買的對應端點實作時確認

- [ ] **Step 1: 擷取 fixture**：`scripts/capture_fixture.py official --day 2026-10-22`，每個端點留 3 列（2330、2317、一檔上櫃），人工核對一筆。
- [ ] **Step 2: 寫失敗的測試**：各 parser 對 fixture 的值（斷言值取自 fixture）；`MarketDay.up_count + down_count > 0`；T86 張數換算成股數；空資料（假日）丟 `NoData`。
- [ ] **Step 3: 跑測試確認失敗**
- [ ] **Step 4: 實作**（parse 與 fetch 分開，parse 不碰網路；證交所請求間隔 3.2 秒）
- [ ] **Step 5: 跑測試確認通過**
- [ ] **Step 6: Commit**：`feat: institutional flows, market summary, valuation, ex-rights ingest`

---

### Task 10: 歷史回補與還原價

**Files:**
- Create: `agent/features/__init__.py`、`agent/features/history.py`、`scripts/backfill_history.py`、`tests/test_history.py`

**Interfaces:**
- Consumes: `http_get`、`save_snapshot`、`DailyQuote`、`ExRight`、`StockInfo`
- Produces:
  - `History`（dataclass）：`adj_close`、`close`、`value` 三個 `pd.DataFrame`（index 是日期、columns 是代號；`value` 單位是元）；`save(d: Path)`、`History.load(d: Path) -> History`（parquet 以外的格式：用 CSV，免裝 pyarrow）
  - `backfill_yahoo(universe: dict[str, StockInfo], start: date, end: date, store: Path) -> History`：Yahoo 圖表 API（`research/stock150/fetch_prices.py` 的 URL 與 User-Agent），代號 `.TW`／`.TWO`；`value` = 收盤 × 成交股數
  - `adjust_factor(prev_close: float, cash_dividend: float, stock_ratio: float) -> float`：`(prev_close − cash_dividend) ÷ (1 + stock_ratio) ÷ prev_close`
  - `append_official_day(h: History, day: date, quotes: dict[str, DailyQuote], ex_rights: list[ExRight]) -> list[str]`：`adj_t = adj_{t−1} × close_t ÷ (close_{t−1} × f_t)`；除權息日以外 `f_t` = 1；回傳異常說明
  - `splice_predecessor(h: History, new_code: str, old_code: str, swap_date: date) -> None`：3718 在 2026-09-03 前接上 5371
  - `flag_anomalies(h: History, day: date, limit: float = 0.105) -> list[str]`：單日還原漲跌超過 ±10.5% 就列出（§5.1）

- [ ] **Step 1: 寫失敗的測試**

```python
def test_adjust_factor():
    assert adjust_factor(100, 5, 0) == pytest.approx(0.95)
    assert adjust_factor(100, 0, 0.1) == pytest.approx(1 / 1.1)
    assert adjust_factor(100, 2, 0.05) == pytest.approx(98 / 1.05 / 100)

def test_append_on_ex_dividend_day():
    h = tiny_history(adj=[50.0], close=[100.0])            # 前一天：還原價 50、收盤 100
    append_official_day(h, D2, {"2330": quote(close=96.0)}, [ExRight("2330", D2, 5.0, 0.0)])
    assert h.adj_close.loc[D2, "2330"] == pytest.approx(50 * 96 / 95)

def test_anomaly_flagged():          # 沒有除權息卻單日 +15% → 被列出
def test_splice_predecessor():       # 3718 在 9/3 以前的值等於 5371
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 4 passed
- [ ] **Step 5: 回補**：`.venv/Scripts/python scripts/backfill_history.py --end 2026-10-22`（150 檔加 5371，約 400 個日曆日）→ `<history_dir>/prices/`。抽查 3 檔的最後收盤和 Task 6 的官方收盤相同。
- [ ] **Step 6: Commit**：`feat: adjusted price history (Yahoo backfill, official append, ex-rights)`

---

### Task 11: 月營收 25 個月

**Files:**
- Create: `agent/ingest/revenue.py`、`scripts/backfill_revenue.py`、`tests/test_revenue.py`、`tests/fixtures/revenue/`

**Interfaces:**
- Produces:
  - `MonthRevenue`（frozen：`code: str, year: int, month: int, revenue: float`；單位千元）
  - `latest_available_month(asof: date, available_day: int = 11) -> tuple[int, int]`
  - `parse_mops_revenue_html(html: bytes, year: int, month: int) -> dict[str, MonthRevenue]`
  - `fetch_month_revenue(year: int, month: int, store: Path) -> tuple[dict[str, MonthRevenue], list[Snapshot]]`：公開資訊觀測站每月營收彙總表，上市 `https://mopsov.twse.com.tw/nas/t21/sii/t21sc03_{民國年}_{月}_0.html`、上櫃 `.../nas/t21/otc/t21sc03_{民國年}_{月}_0.html`；網址失效就改用新版觀測站的對應下載。最新一個月另用 OpenAPI `t187ap05_L`、`mopsfin_t187ap05_O` 交叉核對。`content_as_of` = 該月最後一天 23:59
  - `update_revenue_panel(path: Path, asof: date, months: int, store: Path) -> pd.DataFrame`：index 是 `(year, month)`、columns 是代號；只抓缺的月份

- [ ] **Step 1: 擷取一個月的 fixture**（上市、上櫃各一份，留 5 列）
- [ ] **Step 2: 寫失敗的測試**

```python
def test_latest_available_month():
    assert latest_available_month(date(2026, 10, 26)) == (2026, 9)
    assert latest_available_month(date(2026, 11, 10)) == (2026, 9)
    assert latest_available_month(date(2026, 11, 11)) == (2026, 10)

def test_parse_fixture():            # 2330 該月營收等於 fixture 的值；千元；金融股照樣解析
```
- [ ] **Step 3: 跑測試確認失敗**
- [ ] **Step 4: 實作**
- [ ] **Step 5: 跑測試確認通過**
- [ ] **Step 6: 回補**：`.venv/Scripts/python scripts/backfill_revenue.py --asof 2026-10-26`（2024-09 到 2026-09，共 25 個月 × 2 份）。抽查 2330 的 9 月營收和觀測站一致。
- [ ] **Step 7: Commit**：`feat: monthly revenue panel from MOPS summary tables`

---

### Task 12: 國際行情、期貨夜盤與盤勢指標歷史

**Files:**
- Create: `agent/ingest/intl.py`、`agent/ingest/taifex.py`、`agent/features/market_panel.py`、`scripts/backfill_market.py`、`tests/test_intl_panel.py`、`tests/fixtures/intl/`

**Interfaces:**
- Produces:
  - `IntlQuote`（frozen：`symbol: str, day: date, close: float, prev_close: float, chg_pct: float`）
  - `expected_us_session(trade_date: date, us_holidays: list[date]) -> date`：交易日前一個美股交易日
  - `fetch_intl(symbols: list[str], store) -> tuple[dict[str, IntlQuote], list[Snapshot]]`：Yahoo，`^SOX`、`TSM`、`^IXIC`、`^TNX`、`BZ=F`、`TWD=X`（`^TNX` 的單位實測確認），authority `vendor`
  - `us_data_ready(quotes: dict[str, IntlQuote], expected: date) -> bool`
  - `fetch_ftse_tw_futures(store) -> tuple[IntlQuote | None, list[Snapshot]]`：探查鉅亨網 charting API 與 Yahoo，找不到可靠來源就回 None（第一天公式自動改用 ±10%）
  - `FuturesNight`（frozen：`day: date, day_close: float, night_close: float | None, gap_pct: float | None`）；`fetch_txf(day, store) -> tuple[FuturesNight, list[Snapshot]]`：期交所 OpenAPI `DailyMarketReportFut`，取台指期近月的一般與盤後時段
  - `build_market_panel(start: date, end: date, store) -> pd.DataFrame`：欄位 `TAIEX`、`OTC`、`FOREIGN_NET`、`UP_RATIO`、`SOX`、`TWD`；`TAIEX`、`UP_RATIO` 來自每日 `MI_INDEX`，`FOREIGN_NET` 來自每日 `BFI82U`（一次約 500 個請求、約 27 分鐘，都存快照），`OTC` 同 Task 9，`SOX`、`TWD` 來自 Yahoo
  - `append_market_day(panel: pd.DataFrame, m: MarketDay, sox: IntlQuote | None, twd: IntlQuote | None) -> pd.DataFrame`

波動訊號用加權 20 日實現波動（§6.2 允許代替台指VIX），所以 Plan 1 不抓 VIX。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_expected_us_session():
    h = [date(2026, 11, 26)]
    assert expected_us_session(date(2026, 10, 27), h) == date(2026, 10, 26)
    assert expected_us_session(date(2026, 11, 2), h) == date(2026, 10, 30)
    assert expected_us_session(date(2026, 11, 27), h) == date(2026, 11, 25)   # 感恩節

def test_us_data_ready():            # 最新 SOX 日期等於 expected 才是 True
def test_parse_txf_fixture():        # 夜盤收盤與相對日盤的跳空
def test_append_market_day():        # 新增一列、UP_RATIO = up ÷ (up + down)
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: 回補**：`.venv/Scripts/python scripts/backfill_market.py --end 2026-10-22`；確認 `TAIEX` 在 10/22 的值等於 `MI_INDEX` 當天的收盤。
- [ ] **Step 6: Commit**：`feat: international quotes, TAIFEX night session, regime indicator history`

---

### Task 13: 因子與風險統計

**Files:**
- Create: `agent/features/risk_stats.py`、`agent/features/factors.py`、`tests/test_factors.py`

**Interfaces:**
- Consumes: `History`、營收 panel、`InstFlow`、`fetch_pe` 的結果、`ExRight`、`StockInfo`、`load_strategy`
- Produces（`risk_stats.py`）：`daily_returns(s: pd.Series) -> pd.Series`、`beta(stock_ret, mkt_ret, window: int, min_obs: int) -> float | None`（一年用 250、最少 120；120 日用 120、最少 80）、`blended_beta(b1y: float | None, b120: float | None, shrink: float = 0.67) -> float | None`（可用值取平均後 `shrink × b + (1 − shrink)`）、`vol20(ret) -> float | None`（樣本標準差 × √252）、`adv20(value) -> float | None`
- Produces（`factors.py`）：
  - `StockFeatures`（frozen）：`code, prev_close: float | None, beta_1y_raw: float | None, beta: float | None, vol20, adv20, lot_pct_nav, ret5, ret20: float | None, limit_up_days_5: int, above_ma60: bool | None, pe_adj: float | None, raw: dict[str, float | None], z: dict[str, float], scores: dict[str, float], missing: tuple[str, ...]`；`raw`、`z` 的鍵是 `sue, yoy3m, accel, high12, flow_trust, flow_foreign, momentum_mid, catalyst`；`scores` 的鍵是三個盤勢
  - `revenue_factors(panel: pd.DataFrame, code: str, asof: date, available_day: int) -> dict[str, float | None]`：m = 最新可用月份。`yoy(m) = rev(m) ÷ rev(m−12) − 1`；`yoy3m = Σrev(m−2..m) ÷ Σrev(m−14..m−12) − 1`；`accel = yoy3m(m) − yoy3m(m−3)`；`high12 = 1.0 if rev(m) ≥ max(rev(m−12..m−1)) else 0.0`；`sue = (yoy(m) − mean(yoy(m−12..m−1))) ÷ stdev(yoy(m−12..m−1))`（樣本標準差，需要 25 個月）；金融股全部 None
  - `momentum_mid(adj: pd.Series) -> float | None`：`(P[t−5] ÷ P[t−65] − 1) ÷ stdev(t−64 到 t−5 的 60 個日報酬)`；資料不足 66 天回 None
  - `flow_factors(flows: list[dict[str, InstFlow]], close: pd.DataFrame, value: pd.DataFrame, listed_top50: set[str]) -> dict[str, dict[str, float | None]]`：投信、外資 10 日淨買超金額（逐日股數 × 當日收盤）÷ 20 日均成交金額；外資只算上市 `list_rank` ≤ 50 的股票，其餘 None（「市值前 50 大」的近似，由我判斷）
  - `zscores(raw: dict[str, float | None], codes: list[str], winsor: float = 3.0) -> dict[str, float]`：母體標準差；截在 ±3；缺值給 0
  - `build_features(universe, history, revenue_panel, flows, pe, ex_rights, catalysts, nav, asof, strategy, new_buy_candidates: set[str]) -> dict[str, StockFeatures]`：z 分數只在 AI 90 檔內計算（§6.3）；`momentum_mid` 在 60 日線以下時 z 設成 0；營收分數 = 子項 z 的加權和；`scores[regime]` = 各因子 z × 該盤勢權重；新建倉的扣分（近 5 日漲幅 AI 內前 10% 扣 0.5、同 `theme_group` 本益比前 10% 扣 0.5）只套在 `new_buy_candidates`；本益比依過去一年的股票股利調整（`pe × (1 + stock_ratio)`）

「偏好還沒進入主動 ETF 前 15 大的股票」和財報期的 `earnings_surprise` 放到 Plan 2。

- [ ] **Step 1: 寫失敗的測試**（數字都已用 Python 驗算）

```python
def test_beta_and_shrink():
    m = pd.Series(np.random.default_rng(1).normal(0, 0.01, 250))
    assert beta(2 * m, m, 250, 120) == pytest.approx(2.0)
    assert blended_beta(1.5, 1.3) == pytest.approx(1.268)
    assert blended_beta(None, 1.3) == pytest.approx(1.201) and blended_beta(None, None) is None

def test_vol20():
    r = pd.Series([0.01, -0.01] * 10)
    assert vol20(r) == pytest.approx(0.16287, rel=1e-4)

def test_revenue_factors_synthetic():
    rev = [100] * 12 + [110] * 9 + [130] * 4          # 25 個月，最後一個月是 2026-09
    f = revenue_factors(panel_from(rev, end=(2026, 9)), "9999", date(2026, 10, 26), 11)
    assert f["yoy3m"] == pytest.approx(0.258065, rel=1e-5)
    assert f["accel"] == pytest.approx(0.091398, rel=1e-5)
    assert f["high12"] == 1.0
    assert f["sue"] == pytest.approx(0.351763, rel=1e-5)

def test_momentum_mid():
    p = [100.0]
    for k in range(1, 71):
        p.append(p[-1] * (1.02 if k % 2 else 1.0))
    assert momentum_mid(pd.Series(p)) == pytest.approx(80.4572, rel=1e-5)

def test_zscores_missing_is_zero():
    z = zscores({"A": 1.0, "B": 2.0, "C": 3.0, "D": None}, ["A", "B", "C", "D"])
    assert z["A"] == pytest.approx(-1.224745) and z["B"] == 0 and z["D"] == 0

def test_missing_revenue_source_gives_zero_z():     # Review Focus 4：整個營收 panel 是空的
    feats = build_features(..., revenue_panel=EMPTY, ...)
    assert all(f.z["accel"] == 0 for f in feats.values()) and "revenue" in feats["2330"].missing
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 6 passed
- [ ] **Step 5: 實資料檢查**：用 10/22 的資料跑 `build_features`，印出中性盤勢分數前 15 名與缺值清單（應含 7828、7769 的營收），確認沒有例外。
- [ ] **Step 6: Commit**：`feat: risk stats and factor scores with regime weights`

---

### Task 14: 盤勢分數

**Files:**
- Create: `agent/features/regime.py`、`tests/test_regime.py`

**Interfaces:**
- Consumes: 市場 panel（Task 12）、`strategy["regime_score"]`
- Produces:
  - `score_signals(panel: pd.DataFrame, asof: date, cfg: dict) -> tuple[dict[str, int], dict[str, float | None]]`：六項訊號，鍵是 `taiex_trend, otc_5d, volatility, foreign_fx, sox_5d, breadth_5d`；資料缺就給 0 並在 raw 填 None。定義：加權收盤在 20 日線上且 20 日線比 5 天前高 → +1，反之 → −1；櫃買 5 日報酬 > +2% → +1、< −5% → −1；加權 20 日實現波動低於一年第 50 百分位 → +1，高於第 80 百分位且比 5 天前高 → −1；外資 5 日淨買超 > 0 且新台幣 5 日升值 → +1，外資 5 日合計落在一年的最低 20% 且新台幣 5 日貶值 ≥1% → −1；費半 5 日 > +3% → +1、< −5% → −1；上漲家數占比 5 日平均 > 60% → +1、< 40% → −1
  - `suggest_regime(score: int, prev: str | None, days_since_change: int | None, last_change_dir: int | None, taiex_1d: float | None, sox_1d: float | None, cfg: dict) -> str`
  - `RegimeResult`（frozen：`suggested: str, score: int, signals: dict[str, int], raw: dict[str, float | None]`）；`compute_regime(panel, asof, prev, days_since_change, last_change_dir, cfg) -> RegimeResult`

`suggest_regime` 的規則：先依門檻（S ≥ 2 偏多、S ≤ −3 偏空，其餘中性）；遲滯：前一天偏空而 S < 0 就維持偏空，前一天偏多而 S > 0 就維持偏多；冷卻：改變後 2 個交易日內，往上一次改變的反方向改回要擋下，除非加權單日漲跌 ≥3% 或費半 ≥5%；同方向繼續走可以。盤勢順序是偏空 < 中性 < 偏多。

- [ ] **Step 1: 寫失敗的測試**

```python
@pytest.mark.parametrize("s,prev,days,dir_,tx,sx,exp", [
    (2, None, None, None, None, None, "risk_on"),
    (-3, None, None, None, None, None, "risk_off"),
    (-1, "risk_off", 9, -1, None, None, "risk_off"),     # 遲滯
    (0, "risk_off", 9, -1, None, None, "neutral"),
    (1, "risk_off", 1, -1, None, None, "risk_off"),      # 冷卻期內不往回
    (1, "risk_off", 1, -1, 0.032, None, "neutral"),      # 加權單日 +3.2% 解除冷卻
    (-4, "neutral", 1, -1, None, None, "risk_off"),      # 同方向可以
])
def test_suggest_regime(s, prev, days, dir_, tx, sx, exp):
    assert suggest_regime(s, prev, days, dir_, tx, sx, CFG) == exp

def test_each_signal(): ...          # 每項訊號各用一段人造序列做出 +1、0、−1
def test_missing_data_scores_zero(): # SOX 欄位全 NaN → sox_5d = 0、raw 為 None
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: 實資料檢查**：印出 10/22 的六項訊號與建議盤勢（§6.6 預期偏中性到偏空）。
- [ ] **Step 6: Commit**：`feat: regime score with hysteresis and cooldown`

---

### Task 15: 事實清單、來源合併與程式版敘述

**Files:**
- Create: `agent/features/facts.py`、`agent/dplan/templates.py`、`tests/test_facts_templates.py`

**Interfaces:**
- Consumes: `Snapshot`、`DataPack`、`MarketDay`、`IntlQuote`、`FuturesNight`、`StockFeatures`、`StockInfo`、`RegimeResult`、`Fact`、`SourceRef`、`InferenceSpec`、`MarketViewSpec`
- Produces（`facts.py`）：
  - `build_sources(snaps: list[Snapshot], dp: DataPack, rules: dict) -> dict[str, SourceRef]`：同一個 `<authority>.<endpoint>` 合成一個來源，`content_as_of` 取最晚的；資料包是 `datapack` 來源（`rules["datapack_source"]`）
  - `account_fact(dp: DataPack) -> Fact`：key `acct`，values `nav_tradable`、`cash_ratio`、`holdings_count`
  - `market_facts(m: MarketDay, intl: dict[str, IntlQuote], txf: FuturesNight | None, src: dict[str, str]) -> dict[str, Fact]`：keys `mkt.tw`、`mkt.flows`、`mkt.us`、`mkt.rates_fx`、`mkt.futures`；拿不到的那一筆不產生
  - `stock_fact(f: StockFeatures, info: StockInfo, src_keys: tuple[str, ...]) -> Fact`：key `stk.<code>`；values 只放可核對的數字（`close`、`ret5_pct`、`ret20_pct`、`rev_yoy3m_pct`、`rev_accel_pp`、`trust10_ratio`、`foreign10_ratio`、`adv20_100m`），None 不放；有缺值時 statement 寫「營收缺值」之類的字樣
- Produces（`templates.py`）：
  - `program_market_view(r: RegimeResult, used: str, stance: str, fact_keys: tuple[str, ...]) -> MarketViewSpec`：logic 列出六項訊號、總分、建議盤勢與採用的基準組合；`counter_evidence` 列出和結論方向相反的訊號，沒有就 None
  - `stock_inference(code, info: StockInfo, f: StockFeatures, rank: int | None, role: str, target_weight: float, action: str, fact_key: str) -> InferenceSpec`：格式照 §5.5，例如「2330 台積電：近 3 月營收年增 x%、投信 10 日買超占成交 y%，綜合分數第 z 名，依因子模型維持 w%」；數字全部取自 `f`
  - `receivable_inference(codes: tuple[str, ...]) -> InferenceSpec`：key `inf.receivable`，引用 `acct`

- [ ] **Step 1: 寫失敗的測試**：`stock_fact` 的 values 全是有限的 float，statement 5–500 字；營收缺值時沒有 `rev_*` 鍵、statement 含「缺值」；`build_sources` 把三個同端點的快照合成一個；`stock_inference` 的 logic 在 20–1,000 字之間；沒有反向訊號時 `counter_evidence is None`；24 檔持股加 3 檔賣出，經 `build_dplan` 後 observations ≤ 60、sources ≤ 30。
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: Commit**：`feat: fact list, source grouping, program-version narratives`

---

### Task 16: Active Share

**Files:**
- Create: `agent/risk/active_share.py`、`scripts/etf_top15_template.py`、`tests/test_active_share.py`

**Interfaces:**
- Produces:
  - `EtfTop`（frozen：`etf: str, as_of: date, weights: dict[str, float]`；前 15 大，比率）
  - `our_top15(weights_nav: dict[str, float], n: int = 15) -> dict[str, float]`：權重的分母是整體 NAV，不重新正規化
  - `active_share(ours: dict[str, float], etf: dict[str, float]) -> float`：`½ × Σ|w − v|`，範圍是兩邊前 15 大的聯集，缺的當 0
  - `check_active_share(weights_nav: dict[str, float], etfs: list[EtfTop], min_as: float, min_diff: int) -> list[tuple[str, float, int]]`：回傳不合格的 `(etf, AS, 我方前 15 大不在它前 15 大的檔數)`
  - `load_etf_tops(path: Path, today: date, etf_codes: list[str], max_age_days: int) -> tuple[list[EtfTop], list[str]]`：CSV 欄位 `etf,as_of,ticker,weight`；回傳過期或缺漏的說明
  - `fix_active_share(weights_nav: dict[str, float], ranked_candidates: list[str], etfs: list[EtfTop], cfg: dict) -> tuple[dict[str, float], list[str]]`：每次把「和不合格 ETF 重疊、分數最低」的非台積電持股換成下一個不重疊的候選，權重不變，最多 `max_swaps` 次；做不到就丟 `ValueError`

清單是 30 檔（§1 的 PDF），不是 §9 寫的 12 檔。以海外股票為主的 6 檔（00983A、00988A、00989A、00997A、00402A、00409A）重疊很少，但一樣要算。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_official_example():          # 競賽重點整理 §12.3：答案 10%
    a = {"2330": 0.20, "2454": 0.10, "2383": 0.08}
    b = {"2330": 0.18, "2454": 0.09, "3037": 0.09}
    assert active_share(a, b) == pytest.approx(0.10)

def test_our_top15_not_renormalized():
    w = {f"{1000 + i}": 0.04 for i in range(20)} | {"2330": 0.20}
    top = our_top15(w)
    assert len(top) == 15 and top["2330"] == 0.20 and sum(top.values()) == pytest.approx(0.76)

def test_check_flags_clone_and_diff_rule(): ...  # 和我方前 15 大一樣的 ETF 被標出；AS 0.30 但只有 4 檔不同也被標出
def test_stale_etf_data(): ...                   # as_of 早於 3 天前 → 說明裡列出該 ETF
def test_fix_active_share(): ...                 # 不合格的組合經 fix 後全部合格，換股次數 ≤ 8
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: 範本**：`.venv/Scripts/python scripts/etf_top15_template.py` 在 `inbox/` 產生 `active_etf_top15.csv`，含 30 檔代號。各投信官網每日公布持股；10/26 前由你填，或讓我用瀏覽器抓。
- [ ] **Step 6: Commit**：`feat: Active Share check, data loader and automatic swap fix`

---

### Task 17: 三份基準組合

**Files:**
- Create: `agent/features/baselines.py`、`tests/test_baselines.py`、`tests/fixtures/baselines/`（約 40 檔的人造特徵）

**Interfaces:**
- Consumes: `StockFeatures`、`StockInfo`、`DataPack`、`lots_for_weight`、`simulate`、`fix_active_share`、`load_strategy`、`load_rules`
- Produces:
  - `BaselineContext`（frozen：`dp: DataPack, prev_close: dict[str, float], features: dict[str, StockFeatures], universe: dict[str, StockInfo], strategy: dict, rules: dict, holding_days: dict[str, int], thesis_broken: set[str], etfs: list[EtfTop], trade_date: date, is_day1: bool, regime_changed: bool, fail_closed: bool, drawdown: float`）
  - `Baseline`（frozen：`regime: str, target_shares: dict[str, int], weights: dict[str, float], roles: dict[str, str], ranks: dict[str, int], est_cash_ratio: float, beta: float, high_beta_weight: float, defensive_weight: float, ai_weight: float, compliance: frozenset[str], notes: tuple[str, ...]`）；`roles` 的值是 `tsmc`、`core`、`defensive`、`tail`
  - `build_baseline(ctx: BaselineContext, regime: str) -> Baseline`、`build_baselines(ctx: BaselineContext) -> dict[str, Baseline]`

演算法（§6.4；排序與比例都由程式決定，不給 LLM）：
1. 依該盤勢的 `scores` 排出 AI 候選；套用硬性濾網（5 日內漲停 ≥2 天不新買；偏空時不加碼近 20 日跌幅最大的 10%）。
2. 台積電取該盤勢範圍的中點：19%、21%、23%。
3. 防守池：中性 2 檔、偏空 4 檔，從一年原始 beta ≤0.5、20 日均成交金額 ≥1 億元的股票中挑 beta 最低的，等權補足 `defensive_min`；偏多不放。
4. 核心：分數 > 0 的前 10–12 名，20 日均成交金額 ≥3 億元；權重與 `max(分數, 0) ÷ vol20` 成正比，反覆截在 3–9% 後重新分配；`vol20` > 60% 的上限 4%；單一 `theme_group`（不含台積電）≤20%，偏空 ≤15%；高 beta 群（原始一年 beta ≥1.5）合計超過上限時，等比例縮小並把差額分給非高 beta 的核心。
5. 尾端：依排名補到 22 檔（不超過 24），每檔 0.8–1.5%，20 日均成交金額 ≥1 億元，一張不超過 NAV 1%。
6. 現金目標取該盤勢範圍中點，而且不低於 `max(1.5%, 0.1 × 當日買賣總額)`；股票部位依比例縮放。
7. beta：只用防守池（下限以上、檔數上限內）與現金（該盤勢範圍內）往目標區間調整，不換股（§6.2）。
8. 呼叫 `fix_active_share`。
9. 不是第一天時，套用交易規則：新股票排進前 12 名才買；持股掉到 30 名外或論點失效才賣；持有未滿 5 天不賣（論點失效、合規、Active Share 觸發除外）；權重差距 <1.5 個百分點而且 <目標的 20% 就不動；非緊急調整只移動 50%；換手上限依盤勢，盤勢改變當天 25%、事件日 12%，合規性交易不佔額度，其餘等比例縮小；最後 3 個交易日只做合規性交易。
10. 被動超限：資料包權重 >10%（台積電 >25%）的持股減到 9%（24%），列入 `compliance`。
11. 回撤熔斷：回落 ≥8% 且盤勢偏空時，beta 取偏空可達範圍的下緣、現金可加到 15%；≥12% 時用偏空參數。
12. `fail_closed` 時不加入任何新股票（只續抱或減碼）。
13. 用 `lots_for_weight` 轉成張數；加碼的股票套用 `add_cap`。同樣的輸入一定產生同樣的結果。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_day1_neutral_structure():
    b = build_baseline(ctx(day1=True), "neutral")
    n = len(b.target_shares)
    assert 21 <= n <= 24 and 0.20 <= b.weights["2330"] <= 0.22
    assert all(0.03 - 1e-9 <= b.weights[c] <= 0.09 + 1e-9 for c, r in b.roles.items() if r == "core")
    assert b.high_beta_weight <= 0.35 + 1e-9 and b.defensive_weight >= 0.05 - 1e-9 and b.ai_weight >= 0.70
    assert max(group_sums(b).values()) <= 0.20 + 1e-9
    assert all(FEATS[c].adv20 >= 1e8 for c in b.target_shares)

def test_risk_off_structure():        # 防守池 ≥15%、台積電 22–24%、高 beta ≤20%、族群 ≤15%
def test_trading_rules():             # 排名 25 的持股留著；排名 35 但只持有 2 天也留著；排名 13 的新股不買；非合規換手 ≤12%
def test_passive_overweight_trimmed():    # Review Focus 5：持股 10.6% → ≤9%，即使換手額度已用完
def test_fail_closed_no_new_names():
def test_last_three_days_only_compliance():
def test_deterministic():
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 7 passed
- [ ] **Step 5: 實資料檢查**：用 10/22 的資料、全現金資料包產出三份基準組合，印出各自的檔數、台積電、現金、beta、高 beta 群、防守池與 AI 占比。
- [ ] **Step 6: Commit**：`feat: three compliant baselines with structure, trading rules and safeguards`

---

### Task 18: 風控閘門

**Files:**
- Create: `agent/risk/gate.py`、`tests/test_gate.py`

**Interfaces:**
- Consumes: `simulate`、`check_active_share`、`StockFeatures`、`StockInfo`、`DataPack`、`EtfTop`
- Produces:
  - `GateError`（frozen：`code: str, path: str, value: object, expected: str, hint: str`）
  - `GateContext`（frozen：`dp, prev_close, features, universe, strategy, rules, regime: str, suggested_regime: str, holding_days: dict[str, int], thesis_broken: set[str], etfs: list[EtfTop], trade_date: date, is_day1: bool, regime_changed: bool, day1_cash_band: tuple[float, float] | None, compliance: frozenset[str]`）
  - `run_gate(ctx: GateContext, target_shares: dict[str, int]) -> list[GateError]`

檢查與錯誤碼（§5.4；調整預算、持股旗標、數字一致性在 Plan 2）：`E_UNIVERSE`（不在 150 檔、沒有前日收盤價卻要交易）、`E_OVERSELL`、`E_FUNDS`（含費用後現金 < 0）、`E_COUNT`（21–24）、`E_CAP`（加碼的股票超過 `add_cap`；`vol20` > 60% 的超過 4%）、`E_PASSIVE_CAP`（資料包超過 10%／25% 的持股沒有減到 9%／24%）、`E_TOP10`（<65%）、`E_THEME_GROUP`、`E_HIGH_BETA`、`E_DEFENSIVE`、`E_LIQUIDITY`（新建或加碼的股票 20 日均成交金額 <1 億元；權重 ≥3% 的 <3 億元）、`E_CASH_BAND`（下限 max(1.5%, 0.1 × 買賣總額)、上限 min(23%, 25% − 0.1 × 買賣總額)；第一天改用 `day1_cash_band`）、`E_THEME`（AI 占比低於該盤勢下限）、`E_REGIME_JUMP`（盤勢和建議差超過一級）、`E_TURNOVER`、`E_MIN_HOLD`、`E_AS`。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_baseline_passes():
    assert run_gate(gctx(), BASELINE.target_shares) == []

@pytest.mark.parametrize("mutate,code", [
    (add_name_outside_universe, "E_UNIVERSE"), (sell_more_than_held, "E_OVERSELL"),
    (drop_to_19_names, "E_COUNT"), (raise_one_add_to_9_5pct, "E_CAP"), (tsmc_add_to_23_8pct, "E_CAP"),
    (keep_passive_overweight, "E_PASSIVE_CAP"), (illiquid_new_name, "E_LIQUIDITY"),
    (cash_above_ceiling, "E_CASH_BAND"), (ai_share_below_min, "E_THEME"), (clone_an_etf, "E_AS"),
])
def test_each_check(mutate, code):
    errs = run_gate(gctx(), mutate(BASELINE.target_shares))
    assert code in {e.code for e in errs}
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**（從 `target_shares` 從頭算，不採信呼叫端的權重；錯誤的 `hint` 直接寫出可用的修正方向）
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: Commit**：`feat: independent risk gate with structured error codes`

---

### Task 19: 第一天現金與結構覆蓋

**Files:**
- Create: `agent/features/day1.py`、`tests/test_day1.py`

**Interfaces:**
- Produces:
  - `day1_invest_bounds(g_hat: float, band: float, fee_rate: float = 0.001425) -> tuple[float, float]`：`(0.75 ÷ (1 + ĝ − band), 1 ÷ ((1 + ĝ + band) × (1 + fee_rate)))`（§6.6）
  - `day1_invest_fraction(g_hat: float | None, cfg: dict) -> tuple[float, float, float]`：回傳 `(f, f_min, f_max)`；ĝ 為 None 時用 ĝ = 0、`band = 0.10`，否則 `band = 0.05`；`f = max(f_min, f_max − f_margin_below_upper)`
  - `estimate_gap(ftse_tw: IntlQuote | None, ref_day: date) -> float | None`：境外富時台灣期貨相對 `ref_day`（10/22）收盤的漲跌；沒有就 None
  - `apply_day1_overlay(weights: dict[str, float], features: dict[str, StockFeatures], strategy: dict) -> dict[str, float]`：高 beta 群 ≤20%（超過的部分移到非高 beta 的核心）；剔除 10/22 前 5 日漲幅在 AI 內前 10% 的股票，空出的名額由下一名遞補
  - `rescale_to_invest(weights: dict[str, float], f: float) -> dict[str, float]`：股票權重等比例縮放成總和 f

- [ ] **Step 1: 寫失敗的測試**（數字已用 Python 驗算）

```python
def test_bounds_and_fraction():
    lo, hi = day1_invest_bounds(0.0, 0.05)
    assert (round(lo, 4), round(hi, 4)) == (0.7895, 0.9510)
    f, _, _ = day1_invest_fraction(0.0, CFG)
    assert round(f, 3) == 0.921                       # 現金約 8%
    f, lo, hi = day1_invest_fraction(None, CFG)
    assert (round(lo, 4), round(hi, 4), round(f, 4)) == (0.8333, 0.9078, 0.8778)   # 現金約 12%

def test_overlay_caps_high_beta(): ...      # 高 beta 合計 30% → ≤20%，總權重不變
def test_overlay_excludes_hot_names(): ...  # 5 日漲幅前 10% 的股票被剔除並遞補
def test_rescale(): ...
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: Commit**：`feat: day-1 gap-based cash and structural overlay`

---

### Task 20: 每日串接（程式版）、紀錄與通知

**Files:**
- Create: `agent/run_daily.py`、`agent/__main__.py`、`agent/journal.py`、`agent/notify.py`、`tests/test_run_daily.py`、`tests/fixtures/run/`

**Interfaces:**
- Consumes: 前面所有任務
- Produces:
  - `Fetchers`（dataclass，每個欄位是一個可替換的函式：`quotes, flows, market, pe, ex_rights, revenue, intl, txf, ftse`）；`default_fetchers(paths: Paths) -> Fetchers`
  - `RunOutcome`（frozen：`status: str, dplan_path: Path | None, issues: list[str], notes: list[str]`；status 是 `ok`、`waiting_settlement`、`waiting_datapack`、`failed`）
  - `run_prelim(trade_date: date | None, paths: Paths, fetchers: Fetchers, now: datetime) -> RunOutcome`
  - `run_final(trade_date: date | None, paths: Paths, fetchers: Fetchers, now: datetime) -> RunOutcome`：Plan 1 只處理第一天：重算 ĝ，現金要調整超過 1 個百分點時等比例縮放、重新產出 D-Plan；其他日子直接結束
  - `main(argv: list[str] | None = None) -> int`：`--mode prelim|final|check`、`--datapack PATH`、`--trade-date YYYY-MM-DD`、`--dry-run`；exit code：0 成功、3 等資料包或結算、2 失敗；用 `<data_dir>/run.lock` 避免同時執行
  - `append_journal(memory_dir: Path, record: dict) -> None`（`journal.jsonl`）、`notify(title: str, message: str, level: str = "info") -> None`（Windows 系統通知，失敗就只寫 `runs/notifications.log`）

`run_prelim` 的流程：找資料包（`inbox`，沒有就每 10 分鐘重試到 23:00，回 `waiting_datapack` 並通知你下載）→ `require_settled`（不成立就回 `waiting_settlement`，不產生任何檔案）→ 抓資料、存快照、更新歷史與 panel → 特徵 → 盤勢 → 三份基準組合（第一天再套 Task 19）→ 閘門；建議盤勢的組合不過就依序試中性、偏空，全不過就回 `failed` 並通知 → 事實與敘述 → 組裝 → `self_check` → 寫入 `runs/<trade_date>/prelim/`（D-Plan、`baselines.json`、閘門報告、事實清單、使用的快照清單）並把 D-Plan 複製到 `outbox/` → journal → 通知「D-Plan 已產生，請上傳」。主動 ETF 持股過期時：不是第一天就設 `fail_closed`；是第一天就照樣產出並發警告通知（Review Focus 4）。資料包的前一日 `void_reasons` 非空、或 `incidents` 出現新的 `fail` 時，也要通知你（§5.1）。

- [ ] **Step 1: 寫失敗的測試**（全部離線：fetchers 換成讀 fixture 的函式）

```python
def test_day1_offline_produces_valid_dplan(tmp_path):
    out = run_prelim(date(2026, 10, 27), paths(tmp_path, pack="day1"), FIXTURE_FETCHERS, NOW)
    assert out.status == "ok" and out.issues == []
    doc = json.loads(out.dplan_path.read_text(encoding="utf-8"))
    assert 21 <= len(doc["decisions"]) <= 24 and doc["agent_metadata"]["model_provider"] == "other"

def test_regular_day_offline(tmp_path):            # spec_3_1 資料包 → ok，覆蓋完整
def test_waiting_settlement_writes_nothing(tmp_path):   # Review Focus 1
    out = run_prelim(date(2026, 10, 29), paths(tmp_path, pack="spec_3_2b"), FIXTURE_FETCHERS, NOW)
    assert out.status == "waiting_settlement" and not any((tmp_path / "outbox").iterdir())
def test_revenue_source_down_still_ok(tmp_path):   # Review Focus 4：營收 fetcher 丟例外 → ok，notes 有「營收缺值」
def test_stale_etf_data_no_new_names(tmp_path):    # Review Focus 4：一般日 → 沒有新股票
```
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 5 passed
- [ ] **Step 5: 實資料乾跑**：`.venv/Scripts/python -m agent.run_daily --mode prelim --trade-date 2026-10-27 --datapack tests/fixtures/run/day1_TEAM_11291.json --dry-run`；Expected：`status ok`、`issues 0`，並印出 D-Plan 路徑。
- [ ] **Step 6: Commit**：`feat: daily program-version run with journal and notifications`

---

### Task 21: 版本識別、prod 工作目錄與排程

**Files:**
- Create: `agent/version.py`、`scripts/setup_prod.ps1`、`scripts/register_tasks.ps1`、`tests/test_version.py`
- Modify: `agent/run_daily.py`（`code_version` 改用 `agent.version.code_version`）

**Interfaces:**
- Produces: `code_version(repo: Path, diff_out: Path | None = None) -> str`：工作目錄乾淨時回 `git:<7 碼>`；有修改時把 `git diff` 存到 `diff_out`，回 `sha256:<12 碼>`（全部追蹤檔案內容的雜湊）；兩種格式都符合 schema 的 `^[A-Za-z0-9_.:/\-]{1,64}$`

- [ ] **Step 1: 寫失敗的測試**（在 `tmp_path` 建臨時 git repo）：乾淨 → 以 `git:` 開頭、長度 11；改一個檔案 → 以 `sha256:` 開頭，且 `diff_out` 有內容。
- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作 `version.py`**
- [ ] **Step 4: 跑測試確認通過**
- [ ] **Step 5: 建 prod**：`powershell -ExecutionPolicy Bypass -File scripts/setup_prod.ps1`：建立 `prod` 分支 → `git worktree add C:\etf_agent_prod prod` → 在 prod 建 venv 並安裝 `requirements.lock`。之後要更新 prod 時，用 `git -C C:\etf_agent_prod merge --ff-only main`。
- [ ] **Step 6: 排程**：`powershell -ExecutionPolicy Bypass -File scripts/register_tasks.ps1` 註冊三個工作，動作都是 `C:\etf_agent_prod\.venv\Scripts\python.exe -m agent.run_daily --mode <模式>`、起始位置 `C:\etf_agent_prod`：
  - `ETF-Agent-Prelim`：週日到週四 19:30
  - `ETF-Agent-Final`：週一到週五 05:30
  - `ETF-Agent-Check`：週一到週五 07:30 與 08:15（Plan 1 只檢查 `outbox` 有沒有當天的檔案並提醒你上傳；Plan 2 改成到平台核對）

  設定：喚醒電腦執行、錯過排定時間後盡快執行、失敗每 10 分鐘重試最多 3 次、執行逾時 1 小時、只在使用者登入時執行（才能跳出通知）。另外執行 `powercfg /change standby-timeout-ac 0` 關閉睡眠。
- [ ] **Step 7: 上線前檢查**：`Get-ScheduledTask -TaskName "ETF-Agent-*"` 三個都在；在 prod 手動跑一次 `--dry-run`（同 Task 20 Step 5），結果相同。
- [ ] **Step 8: Commit**：`feat: code version identity, prod worktree and scheduled tasks`

---

## Self-Review 紀錄

- **涵蓋度**：§5.1 → Task 6、9–12；§5.2 → Task 13、15、17（短名單與限制資訊表是給 LLM 的，放 Plan 2）；§5.3 → Task 7（其餘 Plan 2）；§5.4 → Task 18（調整預算、旗標、數字檢查在 Plan 2）；§5.5 → Task 4、5、15；§5.6 → Plan 2；§5.7 → Task 21；§5.8 → Task 20、21（記憶摘要在 Plan 2）；§5.9 → Task 8；§6.2 → Task 14；§6.3 → Task 13（財報期因子、主動 ETF 偏好在 Plan 2）；§6.4 → Task 17；§6.5 → 第 2 週；§6.6 → Task 19；§6.7 → Plan 2；§8 → 各任務測試；§11 的 10/23 項目 → Task 7。
- **和設計文件不同、由這份計畫決定的地方**：
  1. 主動 ETF 是 30 檔，不是 §9 寫的 12 檔（Task 16）。
  2. 標準化未預期營收需要 25 個月營收，不是 v2.4 寫的 24 個月（Task 11、13）。
  3. Claude 的工作目錄改到 `C:\etf_agent_data\work`：開發目錄在使用者家目錄下，上層有 `.claude\`，過不了 §5.3 的啟動前檢查（Task 7）。
  4. 第一天投入比例取「上限減 3 個百分點」，這是唯一能同時符合 §6.6 兩個例子的規則（Task 1、19）。
  5. 波動訊號用加權 20 日實現波動，不抓台指VIX（Task 12、14）。
  6. 「市值前 50 大」用上市 `list_rank` ≤ 50 近似（Task 13）。
  7. 價格歷史存 CSV，不另裝 pyarrow（Task 10）。
