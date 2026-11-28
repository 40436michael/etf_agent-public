# LLM 層與網站自動化實作計畫（Plan 2／2）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 10/27 晚上起，每一輪先送出程式版，再由 `claude -p` 在調整預算內產出 LLM 版，通過閘門後覆蓋；資料包下載、上傳、送出與核對改由 Playwright 自動完成。任何 LLM 或網站自動化的失敗，都不能影響程式版的繳交。

**Architecture:** 沿用 Plan 1 的 `agent/` 套件（已合併到 main，`f067b68`）。`run_daily` 的保底輪改成：自動下載資料包 → 程式版 → 送出 → LLM 版（提示 → claude → 合併 → 閘門，最多 2 次 `--resume`）→ 送出覆蓋 → journal。新增 `agent/portal/`（Playwright）、`agent/day.py`（程式版與 LLM 版共用的每日研究資料）、`agent/features/shortlist.py`、`agent/prompt/`、`agent/llm/decision.py`、`agent/dplan/merge.py`、`agent/risk/llm_checks.py`、`agent/llm_stage.py`、`agent/memory.py`、`agent/morning.py`。

**Tech Stack:** Plan 1 的全部，加上 Playwright for Python（Chromium、持久化使用者資料夾）。Claude Code CLI 仍用固定版本的複本 2.1.308。

**Spec:** [docs/2026-10-22-agent-design.md](../../2026-10-22-agent-design.md)（v2.4）。文中「§」都指這份文件的章節。Plan 1 的介面以 main 上的程式碼為準。

## 範圍

| | 內容 |
|---|---|
| **Plan 2（本文件）** | 網站自動化（§5.6、§5.7 的下載、送出、07:30／08:15 核對）；LLM 層（§5.2 的短名單、持股旗標、限制資訊表；§5.3 的提示模組、資料包摘要、執行期 schema、`--resume`、錯誤分類；§5.4 的調整預算、旗標、數字檢查；§5.5 的 overrides 合併；§6.7 的清晨觸發）；§5.8 的記憶摘要與 LLM 貢獻 |
| **不在 Plan 2，另寫** | Q3 財報因子與「主動 ETF 尚未持有」偏好（§6.3）、主動 ETF 持股自動抓取（§5.1）、名次規則與排行榜（§6.5，第 2 週起）、持股論點的文字紀錄、成交成本與均價落差的紀錄（§5.8）、融資餘額等尚未抓取的市場特徵、每週教訓、Gemini 備援、手機推播、額度重置後補跑、08:00–08:45 開盤前微調、`agent.replay` |

## 時程與關鍵路徑

| 日期 | 任務 | 當天完成標準 |
|---|---|---|
| 10/24（六） | 1–5 | 試繳窗口實測上傳程式版並讀到檢核結果；資料包自動下載；排程能自動送出程式版並在 07:30／08:15 核對 |
| 10/25（日） | 6–11 | 假 runner 下，LLM 版能產生、被閘門退回後用 `--resume` 修正、通過後組成 D-Plan |
| 10/26（一） | 12–15 | 真實 claude 乾跑 3 次並記錄；15:00 依 §9 止損線決定第一天是否開 LLM 版；prod 快轉 |

- **試繳窗口只開到 10/26 00:00**（10/23 實地確認：上傳會跑完整檢核，但不收件、不存檔、不計次數，交易日以 10/27 為準）。Task 3 的試繳步驟必須在 10/25 23:59 前做完。
- LLM 版預設從交易日 10/28（10/27 晚上那一輪）開始（`config/llm.yaml` 的 `enabled_from`）；乾跑穩定的話，10/26 15:00 可以改成 10/27。

**你要做的事**
1. Task 1 完成後執行 `.venv\Scripts\python -m agent.portal login`，在跳出的瀏覽器視窗手動登入一次；之後收到「網站登入已過期」的通知時再做一次。
2. Task 3 的試繳上傳要你同意（試繳不收件、不存檔、不計次數）。
3. 10/27 晚上前填好主動 ETF 持股檔，或讓我抓。
4. 比賽期間 18:30–20:30、04:30–06:30 避免大量使用 Claude Code（§10）。

## Global Constraints

- Plan 1 的 Global Constraints 全部適用（Windows 10、Python 3.14、規則數字只寫在 `config/*.yaml`、台北時間、競賽規則與我們的緩衝、D-Plan 數量上限、機密只放 Windows 認證管理員、commit trailer）。
- 檔案一律 LF 換行；用腳本改檔時 `write_text(..., newline="\n")`；PowerShell 腳本只用 ASCII。
- **程式版一定先產出、先送出**；LLM 版或網站自動化失敗時，程式版照常有效，`outbox/` 裡永遠是「最後一份成功送出或待手動上傳」的 D-Plan。
- LLM 呼叫（§5.3）：`C:/etf_agent_bin/claude-2.1.308.exe -p`、`--tools ""`、只回結構化 JSON、隔離的 `CLAUDE_CONFIG_DIR`、token 從認證管理員讀出只傳給子行程；每輪 1 次呼叫加最多 2 次 `--resume`；逾時保底輪 900 秒、清晨輪 600 秒。
- decision 欄位限制（§5.3）：`market_view.logic` 20–300 字、`counter_evidence` ≤150 字或 null、`basis_facts` 1–10 個市場事實；`inferences[].logic` 20–160 字、`facts` 1–10 個；`overrides[].target_weight_bp` 0–2500、以 50 為單位、`inference_ids` 1–8 個、`sell_motive` 為 `none`／`signal`／`funding`／`both`；`flag_responses[].response` 為 `follow_baseline`／`override`／`keep`；`confidence` 為 `low`／`mid`／`high`。
- stance 由盤勢決定：`risk_on` → `aggressive`、`neutral` → `neutral`、`risk_off` → `defensive`。
- 調整預算與清晨觸發的數字只讀 `strategy.yaml` 的 `tilt_budget`、`morning_triggers`（§6.7）。
- LLM 版的 `agent_metadata`：`model_provider` 填 `anthropic`，`model_version` 填結果裡實際的模型 ID；`input_tokens` 填 input、cache_creation、cache_read 三者合計，`output_tokens` 照填。
- 網站（§5.6）：上傳與送出一律點按鈕；內部 API 只在同一個 Playwright 瀏覽器裡讀資料（資料包、`/api/submissions/today/`）；每輪最多送出 3 次；窗口沒開、或窗口的 `trading_day` 和 D-Plan 的 `trade_date` 不同時，絕不送出；每一步都截圖存到 `runs/`。
- 提示的決定性（§5.2）：同一份資料產生逐位元相同的系統提示和資料包摘要，sha256 存進 `runs/`。

## Review Focus

1. **LLM 失敗**（額度用完、認證失敗、逾時、沒有結構化輸出、2 次 `--resume` 後仍被閘門退回、合併時丟例外）：程式版維持已送出，`outbox/` 仍是程式版；隔天清晨的觸發條件「前一晚只交程式版」成立。→ Task 12、Task 14 的測試。
2. **網站自動化失敗**（登入過期、頁面改版找不到控制項、檢核結果一直沒出現、上傳成功但送出失敗）：`run_daily` 不中斷，發通知請你手動上傳 `outbox/` 的檔案；07:30／08:15 的核對再查一次並補送。→ Task 3、Task 5 的測試。
3. **平台檢核顯示嚴重錯誤或文件未通過**：不按「送出繳交」；LLM 版被擋時，平台上仍是程式版，`outbox/` 也換回程式版。→ Task 3、Task 12 的測試。
4. **窗口與交易日不一致**（資料包過期、窗口已關、像 10/23 颱風那樣窗口開了又改成非交易日）：交易日不同就不送，並通知。→ Task 3 的測試。
5. **清晨資料晚到或美國休市**（06:15 還缺最新美股收盤；11/26 感恩節使 11/27 沒有前一晚資料）：不觸發、維持前一晚的版本；第一天的現金重算照做。→ Task 14 的測試。

## 和設計文件不同、由這份計畫決定的地方

1. **入口網站不存帳密**：改用 Playwright 的持久化使用者資料夾（`C:\etf_agent_cfg\portal_profile`），你手動登入一次後，排程沿用同一個登入工作階段；過期時通知你重新登入。比把密碼交給程式自動登入安全，也避開登入頁的驗證機制。
2. **schema 的股票與事實列舉只放相關的股票**：`overrides[].ticker` 只列持股、錨裡的股票與短名單，事實代號也只列這些股票加市場事實。§5.2 本來就規定新增標的只能從短名單挑；這樣也能讓 schema 留在 Windows 指令列長度內（Task 8 量測）。
3. **機械性修正超過 5% NAV 的錯誤碼叫 `E_MECHANICAL`**（§5.4 的錯誤碼表是舉例）。
4. **「論點失效」的程式判定**（§6.4）：標準化未預期營收 < −1；收盤在 60 日線下且投信加外資連 3 個交易日淨賣超；從建倉價跌 15% 且 20 日報酬落後加權。建倉價取 journal 的 `holdings_since` 當天收盤。
5. **持股檔數的機械修正只做「超過就刪最小的尾端」**；不足 21 檔時退回給 Claude（`E_COUNT`）。
6. `confidence` 寫進 D-Plan 時換成數字：low 0.3、mid 0.6、high 0.85（D-Plan 的 `confidence` 是 0–1 的選填數字）。

## 模組地圖

| 模組 | 負責 | 任務 |
|---|---|---|
| `config/portal.yaml`、`agent/portal/session.py`、`__main__.py` | 持久化登入、頁面內讀 API、登入指令 | 1 |
| `agent/portal/api.py` | 窗口狀態、資料包下載 | 2 |
| `agent/portal/upload.py` | 上傳、讀檢核、送出、核對、試繳 | 3 |
| `agent/day.py` | `DayContext`、程式版與共用的版本組裝 | 4 |
| `agent/portal/flow.py`、`agent/run_daily.py` | 每日流程接上網站 | 5 |
| `agent/features/shortlist.py` | 短名單、持股旗標、限制資訊表 | 6 |
| `agent/prompt/build.py`、`agent_runtime/prompts/` | 提示模組、資料包摘要 | 7 |
| `agent/prompt/schema.py`、`agent/llm/decision.py` | 執行期 schema、decision 解析 | 8 |
| `agent/dplan/merge.py` | overrides 合併、機械性修正 | 9 |
| `agent/risk/llm_checks.py` | 調整預算、旗標、機械修正幅度、數字檢查 | 10 |
| `agent/llm/claude_runner.py` | `--resume`、錯誤分類、transcript | 11 |
| `agent/llm_stage.py` | LLM 版流程 | 12 |
| `agent/memory.py` | 記憶摘要、LLM 貢獻 | 13 |
| `agent/morning.py` | 清晨輪 | 14 |
| `docs/llm-dryrun-2026-10-26.md` | 乾跑紀錄與上線 | 15 |

測試指令一律是 `.venv/Scripts/python -m pytest <檔案> -v`；每個任務結束跑全套 `.venv/Scripts/python -m pytest -q`。

---

### Task 1: Playwright 與入口網站的登入工作階段

**Files:**
- Modify: `requirements.txt`（加 `playwright`）、`requirements.lock`、`agent/config.py`
- Create: `config/portal.yaml`、`agent/portal/__init__.py`、`agent/portal/session.py`、`agent/portal/__main__.py`、`tests/portal_fake.py`、`tests/conftest.py`、`tests/test_portal_session.py`

**Interfaces:**
- Produces:
  - `config/portal.yaml`：
    ```yaml
    base_url: https://fundaiagent.esun-ai-challenge.tw
    profile_dir: C:/etf_agent_cfg/portal_profile
    team_internal_id: "210"
    enabled: true            # false：排程退回 Plan 1 的手動下載與上傳
    auto_submit: true        # false：只上傳讀檢核，不按送出
    max_submissions_per_round: 3
    timeouts: {navigation_s: 60, result_s: 90, verify_s: 60}
    ```
  - `agent.config.load_portal(path: Path | None = None) -> dict`
  - `agent.portal.session`：`SessionExpired(RuntimeError)`、`PortalChanged(RuntimeError)`；`open_portal(cfg: dict, headless: bool = True) -> ContextManager[Page]`（`chromium.launch_persistent_context(profile_dir, headless=..., locale="zh-TW", timezone_id="Asia/Taipei")`，離開時關閉）；`api_get(page: Page, path: str) -> dict`；`login_interactive(cfg: dict, wait_s: int = 600) -> bool`
  - `python -m agent.portal login`、`python -m agent.portal status`
  - `tests/portal_fake.py`：`FakePortal`（可改的狀態：`logged_in, window_open, trading_day, rehearsal_open, dplan_status, attempts_used, verdict_text, has_json_input, datapack`；計數：`uploads, received`）與 `install(context)`；`tests/conftest.py` 的 fixture `fake_portal_page` 回傳 `(page, fake)`（瀏覽器整個測試階段共用一個，每個測試一個新 context，回傳前先 `goto(base_url + "/docs")`，讓頁面內的相對路徑 `fetch` 打到入口網站）

`FakePortal.install` 用 `context.route(base_url + "/**", handler)` 回應：
- `/docs`：照 10/23 實地看到的頁面做最小複製。卡片「每日上傳（D-Plan）」裡有 `input[type=file][accept=".json,application/json"]`（`has_json_input` 為 False 時拿掉）與按鈕「上傳試繳檔案」（`rehearsal_open` 且窗口沒開時）或「上傳檔案」；卡片「檢核結果」先顯示「尚未上傳 · 上傳後於此顯示檢核結果」，按上傳後 POST `/api/submissions/dplan/validate/`，把 `verdict_text` 寫進卡片；按鈕「送出繳交」只在 `window_open` 時可按（否則是停用的「試繳期間不收件」），按下後 POST `/api/submissions/dplan/`。另有一個 `input[type=file][accept=".pdf,application/pdf"]`。
- `/api/context/` → `{"team": {"name": "TEAM_11291", "id": 210}}`；`/api/submissions/today/` → 和 `tests/fixtures/portal/today_20261023.json`（Task 2）同一個形狀；`/api/data-pack/` → `datapack`。`logged_in` 為 False 時所有 `/api/` 回 403。

- [ ] **Step 1: 安裝**

```bash
.venv/Scripts/python -m pip install playwright
.venv/Scripts/python -m playwright install chromium
.venv/Scripts/python -m pip freeze > requirements.lock
```
Expected：安裝成功；`requirements.txt` 加一行 `playwright`。

- [ ] **Step 2: 寫失敗的測試** `tests/test_portal_session.py`

```python
from agent.portal.session import SessionExpired, api_get

def test_api_get_returns_json(fake_portal_page):
    page, fake = fake_portal_page
    assert api_get(page, "/api/context/")["team"]["name"] == "TEAM_11291"

def test_api_get_raises_session_expired(fake_portal_page):
    page, fake = fake_portal_page
    fake.logged_in = False
    with pytest.raises(SessionExpired):
        api_get(page, "/api/submissions/today/")
```

- [ ] **Step 3: 跑測試確認失敗**：Expected：`ModuleNotFoundError: agent.portal`

- [ ] **Step 4: 實作** `load_portal`、`session.py`、`__main__.py`。`api_get` 用 `page.evaluate` 在頁面內 `fetch(path, {credentials: "same-origin"})`，回傳 `{status, contentType, text}` 再在 Python 端判斷：401／403、或 `text/html`（被導到登入頁）→ `SessionExpired`；其他非 200 → `RuntimeError`；否則 `json.loads`。`login_interactive` 以 `headless=False` 開首頁，每 5 秒試 `api_get("/api/context/")`，成功就回 True，逾時回 False。`status` 子指令只印窗口狀態、交易日、試繳狀態、D-Plan 狀態與剩餘次數，不印 cookie 或個資。

- [ ] **Step 5: 跑測試確認通過**：Expected 2 passed

- [ ] **Step 6（你）：登入一次**：`.venv\Scripts\python -m agent.portal login`，在跳出的視窗登入。Expected：指令印出「已登入」後關閉視窗。接著 `.venv\Scripts\python -m agent.portal status`，Expected：印出試繳開放中（到 10/26 00:00）、試繳交易日 2026-10-27、D-Plan `missing`、剩餘 25 次。

- [ ] **Step 7: Commit**：`feat: Playwright portal session with a persistent profile`

---

### Task 2: 窗口狀態與資料包下載

**Files:**
- Create: `agent/portal/api.py`、`tests/test_portal_api.py`、`tests/fixtures/portal/today_20261023.json`
- Modify: `agent/portal/__main__.py`（加 `download --to <資料夾>`）

**Interfaces:**
- Consumes: `api_get`、`load_datapack`
- Produces:
  - `SubmissionStatus`（frozen）：`date: date, is_trading_day: bool, window_open: bool, window_state: str, trading_day: date | None, rehearsal_open: bool, rehearsal_day: date | None, dplan_status: str, submitted_at: datetime | None, attempts_used: int, attempts_remaining: int, prospectus_status: str`
  - `parse_status(d: dict) -> SubmissionStatus`、`submission_status(page: Page) -> SubmissionStatus`
  - `download_datapack(page: Page, inbox: Path, team_internal_id: str) -> Path`：GET `/api/data-pack/`，原樣存成 `inbox/DataPack_<id>_<trade_date>.json`（`trade_date` 取自內容）；`load_datapack` 讀不過就丟 `ValueError` 且不留檔；同內容的檔案已存在就不重寫

`today_20261023.json` 存 10/23 20:30 後實際讀到的回應：

```json
{"date": "2026-10-23", "day": null, "is_trading_day": false,
 "window": {"open": "19:30", "close": "08:55", "is_open": false, "state": "non_trading_day", "opens_at": null, "closes_at": null, "trading_day": null},
 "prospectus": {"window": {"opens_at": "2026-10-20T18:00:00+08:00", "closes_at": "2026-10-26T23:59:00+08:00", "is_open": true, "state": "open"},
                "status": "missing", "submitted_at": null, "submission_id": null, "file_name": null, "size_bytes": null, "max_bytes": 5242880},
 "rehearsal": {"state": "open", "opens_at": "2026-10-23T20:30:00+08:00", "closes_at": "2026-10-26T00:00:00+08:00", "trading_day": "2026-10-27"},
 "dplan": {"status": "missing", "submitted_at": null, "submission_id": null, "attempts_used": 0, "attempts_remaining": 25}}
```

- [ ] **Step 1: 寫失敗的測試**

```python
def test_parse_status_during_rehearsal():
    s = parse_status(json.loads((FIX / "today_20261023.json").read_text(encoding="utf-8")))
    assert not s.window_open and s.window_state == "non_trading_day" and s.trading_day is None
    assert s.rehearsal_open and s.rehearsal_day == date(2026, 10, 27)
    assert s.dplan_status == "missing" and s.attempts_remaining == 25 and s.prospectus_status == "missing"

def test_download_datapack(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.datapack = (DATAPACK_FIX / "spec_3_2a.json").read_text(encoding="utf-8")
    p = download_datapack(page, tmp_path, "210")
    assert p.name == "DataPack_210_2026-10-27.json" and load_datapack(p).is_day1

def test_download_rejects_a_maintenance_page(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.datapack = "<html>維護中</html>"
    with pytest.raises(ValueError):
        download_datapack(page, tmp_path, "210")
    assert not list(tmp_path.iterdir())
```

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 3 passed
- [ ] **Step 5: 實測**：`.venv\Scripts\python -m agent.portal download --to <scratchpad 資料夾>`（不要放進正式的 `inbox`，以免 10/25 晚上的排程拿去用）。Expected：存下一份能被 `load_datapack` 讀取的資料包，印出它的 `trade_date` 與 `generated_at`。
- [ ] **Step 6: Commit**：`feat: portal status and DataPack download`

---

### Task 3: 上傳、讀檢核結果、送出與核對

**Files:**
- Create: `agent/portal/upload.py`、`tests/test_portal_upload.py`、`docs/portal-rehearsal-2026-10-24.md`
- Modify: `tests/portal_fake.py`、`agent/portal/__main__.py`（加 `rehearse <D-Plan>`、`submit <D-Plan>`）

**Interfaces:**
- Consumes: `open_portal`、`submission_status`、`PortalChanged`
- Produces:
  - `UploadResult`（frozen）：`verdict: str`（`passed`、`warning`、`severe`、`rejected`、`skipped`、`unknown`）、`messages: tuple[str, ...]`、`submitted: bool`、`status_after: SubmissionStatus | None`、`screenshots: tuple[Path, ...]`
  - `classify_result(text: str) -> str`：含「文件檢查未通過」→ `rejected`；含「嚴重錯誤」→ `severe`；含「通過」也含「警告」→ `warning`；含「通過」→ `passed`；其他 → `unknown`（關鍵字在 Step 6 用試繳結果確認）
  - `upload_dplan(page: Page, path: Path, *, submit: bool, expect_trade_date: date, shots_dir: Path, cfg: dict) -> UploadResult`

`upload_dplan` 的順序：
1. 進 `/docs`，`status = submission_status(page)`。要送出時，必須窗口開著、`status.trading_day == expect_trade_date`、`attempts_remaining > 0`，否則直接回 `verdict="skipped"`，不上傳；只讀檢核時（試繳），要求 `rehearsal_open` 且 `rehearsal_day == expect_trade_date`。
2. 對 `input[type=file][accept*="json"]` 呼叫 `set_input_files(path)`；找不到 → `PortalChanged`。
3. 3 秒後「檢核結果」卡片若仍顯示「尚未上傳」，就點 D-Plan 卡片裡名稱符合 `^上傳(試繳)?檔案$` 的按鈕（不會碰到「上傳說明文件」）。
4. 等卡片文字離開「尚未上傳」，最多 `result_s` 秒；逾時 → `PortalChanged`。讀卡片全文，`verdict = classify_result(text)`，`messages` 取卡片內每一行。
5. 截整頁圖到 `shots_dir`。
6. 只有 `submit` 為真且 `verdict` 為 `passed` 或 `warning` 時，才點「送出繳交」；若跳出確認對話框（`role=dialog`），點它名稱含「確認」或「送出」的按鈕。之後每 3 秒查 `submission_status`，直到 `attempts_used` 比送出前多 1 且 `submitted_at` 有值，最多 `verify_s` 秒；成功才算 `submitted=True`。再截一張圖。

- [ ] **Step 1: 寫失敗的測試**

```python
def upload(page, fake, tmp_path, *, submit=True, day=date(2026, 10, 28)):
    return upload_dplan(page, DPLAN, submit=submit, expect_trade_date=day, shots_dir=tmp_path, cfg=CFG)

def test_passed_is_submitted_and_verified(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day, fake.verdict_text = True, "2026-10-28", "檢核通過，待送出"
    r = upload(page, fake, tmp_path)
    assert r.verdict == "passed" and r.submitted and r.status_after.attempts_used == 1 and fake.received == 1

def test_rejected_or_severe_is_never_submitted(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day = True, "2026-10-28"
    for text, verdict in (("文件檢查未通過：缺少 orders", "rejected"), ("發現嚴重錯誤警告：當日加碼個股權重", "severe")):
        fake.verdict_text = text
        r = upload(page, fake, tmp_path)
        assert r.verdict == verdict and not r.submitted
    assert fake.received == 0

def test_other_trading_day_uploads_nothing(fake_portal_page, tmp_path):    # Review Focus 4
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day = True, "2026-10-29"
    r = upload(page, fake, tmp_path)
    assert r.verdict == "skipped" and not r.submitted and fake.uploads == 0

def test_rehearsal_reads_the_verdict_without_submitting(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.rehearsal_open, fake.verdict_text = True, "檢核通過（試繳不收件）"
    r = upload(page, fake, tmp_path, submit=False, day=date(2026, 10, 27))
    assert r.verdict == "passed" and not r.submitted and fake.uploads == 1 and fake.received == 0

def test_missing_controls_raise_portal_changed(fake_portal_page, tmp_path):    # Review Focus 2
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day, fake.has_json_input = True, "2026-10-28", False
    with pytest.raises(PortalChanged):
        upload(page, fake, tmp_path)
```
`DPLAN` 用 `tests/fixtures/dplan/D-Plan_TEAM_042_2026-10-28.json`；`CFG = load_portal() | {"timeouts": {"navigation_s": 10, "result_s": 10, "verify_s": 10}}`。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作** `upload.py` 與 `rehearse`、`submit` 子指令（`rehearse` 固定 `submit=False`）
- [ ] **Step 4: 跑測試確認通過**：Expected 5 passed
- [ ] **Step 5: 產出要試繳的檔案**：`.venv/Scripts/python -m agent.run_daily --mode prelim --trade-date 2026-10-27 --datapack tests/fixtures/run/day1_TEAM_11291.json --dry-run`，記下印出的 D-Plan 路徑。
- [ ] **Step 6（要你同意，10/25 23:59 前）：試繳**：`.venv\Scripts\python -m agent.portal rehearse <Step 5 的路徑>`。Expected：印出 verdict 與檢核訊息、截圖路徑。把卡片原文、截圖路徑和實際按鈕文字寫進 `docs/portal-rehearsal-2026-10-24.md`；文字和假頁面或 `classify_result` 的關鍵字不同時，兩邊一起改並重跑 Step 4。平台若回報錯誤，先修程式版再試繳。
- [ ] **Step 7: Commit**：`feat: upload, verdict, submit and verify on the portal; rehearsal results`

---

### Task 4: 拆出每日共用的研究資料（`DayContext`，不改行為）

**Files:**
- Create: `agent/day.py`、`tests/world_helpers.py`、`tests/test_day.py`
- Modify: `agent/run_daily.py`、`tests/test_run_daily.py`（改從 `world_helpers` 匯入）

**Interfaces:**
- Consumes: Plan 1 的 `run_prelim` 內部流程（`tradable_prices`、`build_baselines`、`run_gate`、`build_dplan`、`self_check` 等）
- Produces:
  - `DayContext`（dataclass）：`dp, trade_date, asof, mode, strategy, rules, universe, history, panel, feats, prev_close, regime, changed, tops, etf_notes, fail_closed, hdays, ctx (BaselineContext), baselines: dict[str, Baseline], day1: tuple[float, float, float]（f, f_lo, f_hi）, facts: dict[str, Fact], sources: dict[str, SourceRef], snaps, notes: list[str], journal: list[dict], intl, txf, market_day, flows: list[dict], run_dir: Path, now: datetime`
  - `prepare_day(trade_date: date | None, paths: Paths, fetchers: Fetchers, now: datetime, mode: str = "prelim", gap_override: float | None = None) -> DayContext | RunOutcome`（等資料包、等結算時回 `RunOutcome`）
  - `VersionResult`（frozen）：`status: str`（`ok`、`failed`）、`path: Path | None`、`doc: dict | None`、`issues: list[str]`、`regime_used: str`、`target_shares: dict[str, int]`、`target_weights: dict[str, float]`、`version: str`（`program`、`hold`、`llm`）
  - `assemble_version(day: DayContext, used: str, baseline: Baseline, target: dict[str, int], market_view: MarketViewSpec, meta: RunMeta, out_dir: Path, *, version: str, extra_inferences: dict[str, InferenceSpec] | None = None, ticker_inferences: dict[str, tuple[str, ...]] | None = None) -> VersionResult`：沒在 `ticker_inferences` 裡的股票照 Plan 1 用範本推論
  - `program_version(day: DayContext) -> VersionResult`：Plan 1 的鄰近盤勢迴圈與續抱版退路
  - `save_state(day: DayContext, paths: Paths) -> None`
  - journal 每筆紀錄多三個欄位：`version`、`baseline_weights`（建議盤勢基準組合的權重）、`final_weights`（這個版本的目標權重 = 股數 × 價格 ÷ `nav_tradable`）
  - `tests/world_helpers.py`：從 `test_run_daily.py` 搬出 `NOW, FIX, business_days, write_pack, make_world, fixture_fetchers, run_day1, write_day2_pack`

- [ ] **Step 1: 寫失敗的測試** `tests/test_day.py`

```python
def test_prepare_day_then_program_version_matches_run_prelim(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    day = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)
    v = program_version(day)
    assert v.status == "ok" and v.version == "program" and 21 <= len(v.target_shares) <= 24
    assert abs(sum(v.target_weights.values()) - 0.88) < 0.03            # 第一天投入約 88%

def test_journal_keeps_baseline_and_final_weights(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    rec = load_journal(paths.memory_dir)[-1]
    assert rec["version"] == "program" and rec["baseline_weights"] and rec["final_weights"]
    assert set(rec["final_weights"]) == set(rec["holdings"])
```

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**：把 `run_prelim` 拆成 `prepare_day` → `program_version` → 複製到 `outbox` → journal → 通知，行為不變；`run_daily` 保留 `run_prelim` 的簽名與 `RunOutcome`。
- [ ] **Step 4: 跑測試確認通過**：新測試 2 passed；`tests/test_run_daily.py` 全部照舊通過（一個字都不用改，只改匯入）。
- [ ] **Step 5: 實資料乾跑**：同 Task 3 Step 5。Expected：status ok、issues 0、22 筆決策，現金區間和 Plan 1 乾跑相同（`[0.0889, 0.149]`）。
- [ ] **Step 6: Commit**：`refactor: DayContext shared by the program and LLM versions`

---

### Task 5: 每日流程接上網站（下載、送出、07:30／08:15 核對）

**Files:**
- Create: `agent/portal/flow.py`、`tests/test_run_daily_portal.py`
- Modify: `agent/run_daily.py`

**Interfaces:**
- Consumes: `open_portal`、`download_datapack`、`submission_status`、`upload_dplan`、`SessionExpired`、`PortalChanged`、`prepare_day`、`program_version`
- Produces:
  - `agent.portal.flow.Portal`（Protocol）：`download(inbox: Path) -> Path`、`status() -> SubmissionStatus`、`submit(path: Path, trade_date: date, shots_dir: Path) -> UploadResult`
  - `RealPortal(cfg: dict)`：每個方法各自開一次無頭的持久化瀏覽器，先進 `/docs` 再做事，做完就關
  - `run_prelim(..., portal: Portal | None = None)`、`run_final(..., portal: Portal | None = None)`、`run_check(paths, trade_date, portal: Portal | None = None)`
  - `submit_version(portal, path, trade_date, run_dir, journal_rec: dict) -> UploadResult | None`：計數（每輪 ≤ `max_submissions_per_round`）、例外轉成通知、結果寫進 `journal_rec["submissions"]`（`version, verdict, submitted, attempts_used, time`）
  - `main` 加 `--no-portal`；`--dry-run` 一律不碰網站；`portal.yaml` 的 `enabled` 為 false 或沒有登入資料夾時，退回 Plan 1 的手動流程

行為：
- 保底輪開頭：有 `portal` 就先 `download`；失敗只記 note，並用 `_announce_once` 通知一次，接著照舊看 `inbox`。
- 程式版通過自我檢查並複製到 `outbox` 後：`auto_submit` 為真就 `submit`。`submitted` 才通知「已自動送出程式版」；`verdict` 為 `severe`／`rejected` 時通知平台訊息；`SessionExpired` 通知「網站登入已過期，請執行 `python -m agent.portal login`，並手動上傳 `<路徑>`」；其他例外通知「自動送出失敗，請手動上傳 `<路徑>`」。
- 核對輪：`status()` 顯示今天已送出 → 安靜結束（記 runs.log）；沒送出且窗口開著 → 補送 `outbox` 裡今天的 D-Plan 並通知；網站讀不到 → 退回 Plan 1 的提醒。

- [ ] **Step 1: 寫失敗的測試**

`FakeFlowPortal` 放在 `tests/world_helpers.py`，不開瀏覽器。建構參數：`pack: Path | None`（`download` 時把它加上 `team_id`、`trade_date` 的覆寫寫進 inbox）、`team_id`、`trade_date`、`fail: Exception | None`（`submit` 時丟出）、`window_open`、`trading_day`、`dplan_status`、`verdicts: list[str]`（依序回給每次 `submit`，預設全部 `passed`）。屬性 `submitted: list[tuple[Path, date]]` 記下每次 `submit` 收到的檔案；`passed`／`warning` 時把 `dplan_status` 改成 `submitted`。

```python
def test_prelim_downloads_the_pack_and_submits_the_program_version(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    portal = FakeFlowPortal(pack=FIX / "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    out = rd.run_prelim(None, paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    assert out.status == "ok" and [p.name for p, _ in portal.submitted] == [out.dplan_path.name]
    assert load_journal(paths.memory_dir)[-1]["submissions"][0]["submitted"] is True

def test_submit_failure_keeps_the_file_and_asks_for_manual_upload(tmp_path, quiet):    # Review Focus 2
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    portal = FakeFlowPortal(fail=PortalChanged("button not found"))
    out = rd.run_prelim(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    assert out.status == "ok" and (paths.outbox_dir / out.dplan_path.name).exists()
    assert any(level == "error" and "手動上傳" in msg for level, _, msg in quiet)

def test_check_resubmits_when_the_platform_has_nothing(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    (paths.outbox_dir / "D-Plan_TEAM_11291_2026-10-27.json").write_text("{}", encoding="utf-8")
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="missing")
    assert rd.run_check(paths, date(2026, 10, 27), portal=portal).status == "ok" and len(portal.submitted) == 1

def test_check_is_quiet_when_already_submitted(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted")
    assert rd.run_check(paths, date(2026, 10, 27), portal=portal).status == "ok" and not portal.submitted and not quiet

def test_dry_run_never_opens_the_portal(tmp_path, monkeypatch):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd, "default_fetchers", lambda p: fixture_fetchers(frame, taiex))
    def no_portal(*args, **kwargs):
        raise AssertionError("dry run opened the portal")
    monkeypatch.setattr(rd, "RealPortal", no_portal)
    pack = FIX.parent / "run" / "day1_TEAM_11291.json"
    assert rd.main(["--mode", "prelim", "--trade-date", "2026-10-27", "--datapack", str(pack), "--dry-run"]) == 0
```

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 5 passed；全套測試通過。
- [ ] **Step 5: 實測**：`python -m agent.run_daily --mode check --trade-date 2026-10-27`（真網站、只讀；試繳期間窗口沒開，Expected：不補送，回 0 並寫一行 runs.log）。
- [ ] **Step 6: Commit**：`feat: daily run downloads, submits and verifies through the portal`

---

### Task 6: 短名單、持股旗標與限制資訊表（§5.2）

**Files:**
- Create: `agent/features/shortlist.py`、`tests/test_shortlist.py`

**Interfaces:**
- Consumes: `StockFeatures`、`StockInfo`、`InstFlow`、`EtfTop`、`check_active_share`、`our_top15`、`active_share`、`DEFENSIVE_GROUPS`
- Produces:
  - `Shortlist`（frozen）：`ai: tuple[str, ...]`（建議盤勢排名前 30、沒被排除、20 日均成交 ≥1 億、非持股時 5 日漲停天數 < 2）、`defensive: tuple[str, ...]`（和基準組合同一個防守池定義，取一年 beta 最低的 10 檔）、`held: tuple[str, ...]`；property `all`（三者聯集、排序）
  - `build_shortlist(feats, universe, ranked: list[str], held: set[str], exclude: frozenset[str], strategy: dict) -> Shortlist`
  - `HoldingFlag`（frozen）：`ticker: str, kind: str, detail: str`；`kind` 為 `thesis_broken`、`near_cap`、`min_hold_sell_signal`、`active_share_driver`、`no_price`
  - `entry_prices(journal: list[dict], history: History, held: set[str]) -> dict[str, float]`：`holdings_since` 當天（或之後第一個有收盤的日子）的收盤價
  - `holding_flags(held_w: dict[str, float], feats, ranks: dict[str, int], hdays: dict[str, int], tradable: set[str], flows: list[dict], entry: dict[str, float], taiex_ret20: float | None, tops: list[EtfTop], strategy: dict) -> list[HoldingFlag]`
  - `ConstraintRow`（frozen）：`ticker, hard_cap, add_cap: float, vol_cap: float | None, weight_now, room, lot_pct_nav, adv20_100m: float | None, theme_group: str, high_beta: bool`
  - `constraint_rows(tickers, weights_now, feats, universe, strategy, rules) -> list[ConstraintRow]`
  - `bucket_usage(weights, feats, universe, strategy, regime: str) -> dict[str, tuple[float, float]]`：各 `theme_group`（不含台積電）與 `"high_beta"` 的（已用、上限）
  - `active_share_rows(weights, tops, strategy) -> list[tuple[str, int, float]]`：每檔 ETF 的（代號、我方前 15 大有幾檔在它的前 15 大、AS）

旗標規則（§5.2、§6.4；計畫第 4 條判斷）：
- `thesis_broken`：`raw["sue"] < -1`；或 `above_ma60 is False` 且最後 3 個法人日的投信加外資淨買超都 < 0；或（目前價 ÷ 建倉價 − 1 ≤ −15% 且 `ret20` < `taiex_ret20`）。
- `near_cap`：權重 > `near_cap_flag`（0.095／2330 0.245）且 ≤ 硬上限（已超限的由程式強制減碼，不列旗標）。
- `min_hold_sell_signal`：持有天數 < `min_hold_days`，且排名 > `sell_rank_min`、沒有排名或論點失效。
- `active_share_driver`：以目前權重計算 AS 不足的每檔 ETF，取「我方權重與該 ETF 權重較小者」最大的那檔持股（不含台積電）。
- `no_price`：持股但不在 `tradable`。

- [ ] **Step 1: 寫失敗的測試**（用 `tests/baseline_helpers.py` 的合成標的池）

```python
def test_shortlist_sizes_and_filters():
    uni, feats, _ = make_env()
    ranked = sorted((c for c in uni if uni[c].is_ai and c != "2330"), key=lambda c: -feats[c].scores["neutral"])
    s = build_shortlist(feats, uni, ranked, {"3001"}, frozenset({"3003"}), STRATEGY)
    assert len(s.ai) <= 30 and "3003" not in s.ai and "3002" in s.ai     # 3002 均成交 2 億，夠當尾端
    assert len(s.defensive) <= 10 and "2901" not in s.defensive          # 2901 均成交 500 萬
    assert s.held == ("3001",) and set(s.all) >= set(s.ai) | set(s.defensive)

def test_near_cap_flag_but_not_over_cap():
    flags = holding_flags({"3001": 0.096, "3004": 0.106}, FEATS, RANKS, LONG, TRADABLE, [], {}, None, [], STRATEGY)
    assert ("3001", "near_cap") in {(f.ticker, f.kind) for f in flags}
    assert ("3004", "near_cap") not in {(f.ticker, f.kind) for f in flags}

def kinds(flags, ticker):
    return {f.kind for f in flags if f.ticker == ticker}

def test_thesis_broken_rules():
    feats = dict(FEATS)
    feats["3001"] = replace(FEATS["3001"], raw=dict(FEATS["3001"].raw, sue=-1.2))
    feats["3002"] = replace(FEATS["3002"], above_ma60=False)
    feats["3003"] = replace(FEATS["3003"], prev_close=84.0, ret20=-0.08)           # 建倉 100 → 跌 16%
    selling = [{"3002": InstFlow("3002", d, -1000, -2000)} for d in DAYS3]
    held = {"3001": 0.05, "3002": 0.05, "3003": 0.03, "3004": 0.05}
    flags = holding_flags(held, feats, RANKS, LONG, TRADABLE, selling, {"3003": 100.0}, -0.02, [], STRATEGY)
    assert all("thesis_broken" in kinds(flags, c) for c in ("3001", "3002", "3003"))
    assert "thesis_broken" not in kinds(flags, "3004")
    calm = holding_flags(held, FEATS, RANKS, LONG, TRADABLE, selling[:2], {"3003": 100.0}, -0.10, [], STRATEGY)
    assert not any("thesis_broken" in kinds(calm, c) for c in held)           # 只 2 天淨賣超、跌幅不到 15%

def test_min_hold_sell_signal_and_no_price():
    flags = holding_flags({"3031": 0.01, "3005": 0.03}, FEATS, RANKS, {"3031": 2, "3005": 10},
                          TRADABLE - {"3005"}, [], {}, None, [], STRATEGY)
    assert "min_hold_sell_signal" in kinds(flags, "3031") and "no_price" in kinds(flags, "3005")

def test_active_share_driver_picks_the_biggest_overlap():
    held = {"2330": 0.21, "3001": 0.08, "3002": 0.04} | {f"{3010 + i}": 0.03 for i in range(12)}
    clone = EtfTop("00981A", date(2026, 10, 27), dict(held))
    flags = holding_flags(held, FEATS, RANKS, LONG, TRADABLE, [], {}, None, [clone], STRATEGY)
    assert {f.ticker for f in flags if f.kind == "active_share_driver"} == {"3001"}

def test_constraint_rows_and_buckets():
    rows = {r.ticker: r for r in constraint_rows(["2330", "3005"], {"2330": 0.20, "3005": 0.03}, FEATS, UNI, STRATEGY, RULES)}
    assert rows["2330"].add_cap == 0.235 and abs(rows["2330"].room - 0.035) < 1e-9
    assert rows["3005"].vol_cap == 0.04 and abs(rows["3005"].room - 0.01) < 1e-9     # 20 日波動 65%
    usage = bucket_usage({"3001": 0.05, "3010": 0.05}, FEATS, UNI, STRATEGY, "neutral")
    assert usage["high_beta"][1] == 0.35
```
共用常數：`UNI, FEATS, _ = make_env()`；`RANKS` 是 AI 股依 `scores["neutral"]` 的名次；`LONG` 是每檔持有 10 天；`TRADABLE = set(UNI)`；`DAYS3` 是最近 3 個交易日；`InstFlow(code, day, foreign_net_shares, trust_net_shares)`。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 6 passed
- [ ] **Step 5: Commit**：`feat: shortlist, holding flags and constraint tables for the prompt`

---

### Task 7: 提示模組與資料包摘要（§5.2、§5.3）

**Files:**
- Create: `agent/prompt/__init__.py`、`agent/prompt/build.py`、`agent_runtime/prompts/system.md`、`research.md`、`active_share.md`、`resume.md`、`modes/prelim.md`、`modes/final.md`、`modes/day1.md`、`tests/test_prompt.py`

**Interfaces:**
- Consumes: `DayContext`、`Shortlist`、`HoldingFlag`、`ConstraintRow`、`bucket_usage`、`active_share_rows`、`Fact`
- Produces:
  - `PacketExtras`（frozen）：`mode: str, anchor_label: str, allowed_regimes: tuple[str, ...], cash_range: tuple[float, float], budget: dict, shortlist: Shortlist, flags: tuple[HoldingFlag, ...], constraints: tuple[ConstraintRow, ...], buckets: dict, as_rows: tuple, previous: str | None, memory: str, gaps: tuple[str, ...]`
  - `rules_table(rules: dict, strategy: dict) -> str`（即 `rules.generated.md`，每次由 yaml 產生、不進 git）
  - `build_system_prompt(rules: dict, strategy: dict) -> str`：依序接 `system.md`、`rules_table`、`research.md`、`active_share.md`
  - `build_packet(day: DayContext, extras: PacketExtras) -> str`
  - `resume_message(errors: list[GateError]) -> str`：錯誤逐行（`code`、`path`、`value`、`expected`、`hint`）加上 `resume.md`
  - `prompt_hashes(system: str, packet: str) -> dict[str, str]`（sha256 十六進位）

資料包摘要的段落固定是（§5.2）：開頭先放 `modes/<mode>.md`（第一天用 `day1.md`），接著 `## 1. 交易日與模式`、`## 2. 帳戶與持股`（含前一日的 `void_reasons`、`excluded_codes` 與最近的 `incidents`，§5.1）、`## 3. 盤勢分數`、`## 4. 市場事實`、`## 5. 三份基準組合`、`## 6. 短名單與因子`、`## 7. 持股旗標與限制資訊`、`## 8. 前一晚的決策`（只有清晨輪，其他寫「無」）、`## 9. 記憶摘要與資料缺漏`。股票依代號、事實依代號排序；權重 `0.00%`、z 分數 `+0.00`、價格 `:g`；不放任何執行時間。第 6 段每檔一行，含 `stk.<代號>` 事實的敘述，Claude 引用個股理由時用這個代號。

提示模組要寫進的內容（措辭留給實作者，§12）：
- `system.md`：角色；只能引用資料包裡的事實代號與 schema 列出的股票；不得使用模型記憶中的新聞或股價；先選盤勢（只能程式建議或相鄰一級），再在預算內只列要偏離錨的股票；每個持股旗標都要回應；推論寫成簡短的依據，不要輸出完整思考過程；不確定就不調整並寫出原因；太小的調整（不交易區間）不會執行；敘述裡帶單位的數字必須出自被引用的事實；繁體中文。
- `research.md`：§6.2 的盤勢量表與遲滯、冷卻期；§6.3 各因子的解讀與陷阱（短期反轉只在上市大型股明顯、原始報酬動能今年幾乎等於 beta、低波動是盤勢押注）；事件日曆（`strategy.yaml` 的 `event_days`）；隔夜訊號暗示大幅開高時延後非必要的買進、大幅開低時延後非必要的賣出（§6.4）；推論的寫法範本。
- `active_share.md`：規則（≥15% 硬限制、我們 ≥25% 且至少 5 檔不同）、官方 10% 範例、怎麼讀重疊表、修正方向（降低重疊最大的非台積電持股，換成短名單裡不在任何 ETF 前 15 大的股票）。
- `resume.md`：每個閘門錯誤碼的意思與修正方向（`E_TILT`、`E_FLAG_UNANSWERED`、`E_MECHANICAL`、`E_REGIME_JUMP`、`E_CASH_BAND`、`E_CAP`、`E_COUNT`、`E_THEME_GROUP`、`E_HIGH_BETA`、`E_LIQUIDITY`、`E_DEFENSIVE`、`E_THEME`、`E_AS`、`E_TURNOVER`、`E_MIN_HOLD`、`E_SCHEMA`、`E_REF_FACT`）。
- `modes/prelim.md`：錨是所選盤勢的基準組合，預算見規則表。`modes/final.md`：清晨增量調整，錨是前一晚的最終組合（盤勢改變時是新盤勢的基準組合），列出這次的觸發原因。`modes/day1.md`：全現金建倉、第一天的結構覆蓋（§6.6）、現金必須落在跳空公式的區間、最多新增 4 檔。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_packet_is_deterministic(day1_world):
    day, extras = day1_world
    a, b = build_packet(day, extras), build_packet(day, extras)
    assert a == b and prompt_hashes("s", a) == prompt_hashes("s", b)

def test_packet_sections_in_order(day1_world):
    text = build_packet(*day1_world)
    heads = [f"## {i}." for i in range(1, 10)]
    assert [text.index(h) for h in heads] == sorted(text.index(h) for h in heads)

def test_packet_size_budget(day1_world):        # §5.2：≤1.2 萬 token；字元數當上限
    assert len(build_packet(*day1_world)) <= 20_000

def test_system_prompt_comes_from_the_yaml():
    s = build_system_prompt(load_rules(), load_strategy())
    assert "9%" in s and "23.5%" in s and "16%" in s and len(s) <= 9_000

def test_no_run_time_in_the_prompt(day1_world):
    day, extras = day1_world
    text = build_packet(day, extras)
    assert iso(day.now)[:16] not in text and not re.search(r"T\d\d:\d\d", text)
```
fixture `day1_world`：用 `world_helpers` 建第一天的假世界，`prepare_day` 後組出 `PacketExtras`（短名單、旗標、限制表都用 Task 6 的函式算）。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 寫提示模組與 `build.py`**
- [ ] **Step 4: 跑測試確認通過**：Expected 5 passed
- [ ] **Step 5: 實資料量測**：用 10/22 的實資料組一次，印出系統提示與摘要的字元數和雜湊。Expected：都在上限內；同一份資料連組兩次雜湊相同。
- [ ] **Step 6: Commit**：`feat: prompt modules and the deterministic research packet`

---

### Task 8: 執行期 decision schema 與解析（§5.3）

**Files:**
- Create: `agent/prompt/schema.py`、`agent/llm/decision.py`、`tests/test_decision.py`

**Interfaces:**
- Consumes: `GateError`、`build_claude_args`
- Produces:
  - `decision_schema(mode: str, allowed_regimes: list[str], cash_range: tuple[float, float], market_fact_keys: list[str], fact_keys: list[str], tickers: list[str], flag_tickers: list[str]) -> dict`
  - `LlmInference`（frozen）：`id, fact_keys: tuple[str, ...], logic: str, counter_evidence: str | None`
  - `Override`（frozen）：`ticker, target_weight: float, inference_ids: tuple[str, ...], sell_motive: str`
  - `FlagResponse`（frozen）：`ticker, response: str, inference_ids: tuple[str, ...]`
  - `Decision`（frozen）：`mode, regime, target_cash: float, basis_facts: tuple[str, ...], logic: str, counter_evidence: str | None, confidence: str, inferences: tuple[LlmInference, ...], overrides: tuple[Override, ...], flag_responses: tuple[FlagResponse, ...]`
  - `parse_decision(raw: dict, *, fact_keys: set[str], tickers: set[str], flag_tickers: set[str], allowed_regimes: tuple[str, ...], cash_range: tuple[float, float]) -> tuple[Decision | None, list[GateError]]`

schema 的寫法：
- 頂層 `mode`（`const`）、`market_view`、`inferences`、`overrides`、`flag_responses`，全部必填、`additionalProperties: false`。
- 列舉一律用 `enum`，不用 `multipleOf` 或 `$ref`：`regime` 列允許的盤勢；`target_cash_bp` 列出 `cash_range` 內所有 50 的倍數；`target_weight_bp` 列 0、50、…、2500；推論代號 `i1`–`i12`（`inferences` 最多 12 筆）；`overrides` 最多 12 筆；`ticker` 列 `tickers`；`facts`、`basis_facts` 分別列 `fact_keys`、`market_fact_keys`。
- 字數上下限照 Global Constraints 寫進 schema；`parse_decision` 不依賴模型是否遵守，自己再檢查一次：長度、代號不重複、引用的推論代號存在、`overrides` 股票不重複、盤勢與現金在範圍內 → 不符就回 `E_SCHEMA`；引用不存在的事實 → `E_REF_FACT`。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_schema_fits_the_command_line():       # §11：150 檔加約 350 個事實代號
    s = decision_schema("prelim", ["neutral", "risk_off", "risk_on"], (0.015, 0.15),
                        [f"mkt.k{i}" for i in range(12)], [f"stk.{1000 + i}" for i in range(350)],
                        [str(1000 + i) for i in range(150)], [str(1000 + i) for i in range(10)])
    text = json.dumps(s, ensure_ascii=False)
    args = build_claude_args(load_llm(), Path("C:/x/system.md"), s)
    assert len(text) <= 24_000 and sum(len(a) + 3 for a in args) <= 30_000

def test_schema_enums():
    s = decision_schema("prelim", ["neutral", "risk_on"], (0.02, 0.05), ["mkt.tw"], ["mkt.tw", "stk.2330"], ["2330"], [])
    mv = s["properties"]["market_view"]["properties"]
    assert mv["regime"]["enum"] == ["neutral", "risk_on"] and mv["target_cash_bp"]["enum"] == [200, 250, 300, 350, 400, 450, 500]
    bp = s["properties"]["overrides"]["items"]["properties"]["target_weight_bp"]["enum"]
    assert bp[0] == 0 and bp[-1] == 2500 and len(bp) == 51

def test_parse_valid_decision():
    d, errs = parse_decision(VALID, **LIMITS)
    assert errs == [] and d.overrides[0].target_weight == 0.045 and d.confidence == "mid"

def test_parse_rejects_bad_references_and_lengths():
    _, errs = parse_decision(VALID | {"overrides": [dict(VALID["overrides"][0], inference_ids=["i9"])]}, **LIMITS)
    assert "E_REF_FACT" in {e.code for e in errs}
    mv = dict(VALID["market_view"], logic="太短")
    _, errs = parse_decision(VALID | {"market_view": mv}, **LIMITS)
    assert "E_SCHEMA" in {e.code for e in errs}
```
`VALID`：一份合法的 decision（中性、目標現金 350bp、一筆推論 `i1` 引用 `mkt.tw` 與 `stk.3044`、一筆 override `3044` → 450bp），`LIMITS` 是對應的參數。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 4 passed
- [ ] **Step 5: Commit**：`feat: runtime decision schema and strict decision parsing`

---

### Task 9: 合併 overrides 與機械性修正（§5.5）

**Files:**
- Create: `agent/dplan/merge.py`、`tests/test_merge.py`

**Interfaces:**
- Consumes: `Decision`、`BaselineContext`、`lots_for_weights`、`FEE_MARGIN`
- Produces:
  - `MergeResult`（frozen）：`intended: dict[str, float]`（錨套上 overrides、再依目標現金等比例縮放）、`final_weights: dict[str, float]`、`target_shares: dict[str, int]`、`fixes: tuple[str, ...]`、`mechanical_l1: float`（`intended` 與 `final_weights` 的 L1 距離）、`not_executed: tuple[str, ...]`（落在不交易區間、沒有執行的 overrides）
  - `merge_decision(ctx: BaselineContext, anchor: dict[str, float], compliance: frozenset[str], decision: Decision, current_w: dict[str, float], turnover_cap: float | None) -> MergeResult`（`turnover_cap` 為 None 代表第一天：不套不交易區間與換手上限）

順序（§5.5）：
1. `intended = anchor` 套上每筆 override 的權重（0 代表出清）；無法交易的持股（`ctx.prev_close` 沒有價格）維持原權重。
2. 目標現金：把非凍結、非合規性交易的股票等比例縮放，使總權重 = 1 − `target_cash`。
3. 加碼上限：增加的部位截在加碼上限 ×（1 − `FEE_MARGIN`）與 20 日波動 >60% 的 4%；每次截斷都記進 `fixes`。
4. 持股檔數超過上限：刪掉權重最小的非 override、非合規性交易的部位，記進 `fixes`。
5. 不是第一天時：|w − w0| 落在不交易區間（< 1.5 個百分點，且 < 目標的 20%）的就維持 w0；override 這樣被吃掉時列進 `not_executed`。
6. 不是第一天時：非合規性交易的換手合計超過 `turnover_cap`，就把這些交易等比例縮小；合規性交易照做。
7. `target_shares = lots_for_weights(ctx, final_weights)`；`mechanical_l1` 量的是步驟 3–6 造成的總變動。

- [ ] **Step 1: 寫失敗的測試**（用 `baseline_helpers` 的合成環境與一般日持股）

```python
def test_override_replaces_the_anchor_weight():
    m = merge(overrides={"3002": 0.03})
    assert abs(m.intended["3002"] - 0.03 * SCALE) < 1e-9 and m.target_shares["3002"] > 0

def test_zero_override_sells_everything():
    assert merge(overrides={"3011": 0.0}).target_shares.get("3011", 0) == 0

def test_cap_is_clipped_and_recorded():
    m = merge(overrides={"3001": 0.12})
    assert m.final_weights["3001"] <= 0.09 * (1 - 0.003) + 1e-9 and any("3001" in f for f in m.fixes)

def test_tiny_override_is_not_executed():
    m = merge(overrides={"3001": W0["3001"] + 0.004})
    assert m.final_weights["3001"] == W0["3001"] and "3001" in m.not_executed

def test_turnover_scaled_but_compliance_kept():
    anchor = ANCHOR | {"3004": 0.09}                                           # 3004 由 10.6% 被動超限減到 9%
    m = merge(anchor=anchor, overrides={c: 0.0 for c in ("3009", "3010", "3011")} | {"3012": 0.05, "3013": 0.05},
              compliance={"3004"}, current=W0 | {"3004": 0.106})
    moved = sum(abs(m.final_weights.get(c, 0) - (W0 | {"3004": 0.106}).get(c, 0))
                for c in set(m.final_weights) | set(W0) if c != "3004")
    assert moved <= 0.12 + 0.002 and abs(m.final_weights["3004"] - 0.09) < 0.001 and any("turnover" in f for f in m.fixes)

def test_target_cash_scales_the_book():
    m = merge(target_cash=0.05)
    assert abs(sum(m.intended.values()) - 0.95) < 1e-6
```
`merge(anchor=ANCHOR, overrides={}, compliance=set(), current=W0, target_cash=None)` 是測試裡的小工具：`W0` 是 `tests/test_baselines.py` 的 `holding_weights()`，`ANCHOR = build_baseline(ctx, "neutral").weights`（一般日、持有 10 天），`SCALE` 是目標現金縮放的倍數；`target_cash` 為 None 時用錨本身的現金；換手上限 12%。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 6 passed
- [ ] **Step 5: Commit**：`feat: merge Claude's overrides into the anchor with mechanical fixes`

---

### Task 10: 閘門的 LLM 專屬檢查（§5.4、§6.7）

**Files:**
- Create: `agent/risk/llm_checks.py`、`tests/test_llm_checks.py`

**Interfaces:**
- Consumes: `GateError`、`Decision`、`HoldingFlag`、`MergeResult`、`Fact`
- Produces:
  - `TiltBudget`（frozen）：`budget, per_name, tsmc_per_name: float, max_new, max_drop: int`
  - `budget_for(strategy: dict, key: str, is_day1: bool, confidence: str) -> TiltBudget`：`key` 為 `prelim`、`morning_same`、`morning_change`；第一天用 `max_new_day1`；`confidence == "low"` 時預算乘 `low_confidence_mult`；`morning_*` 沒有 `tsmc_per_name` 時沿用 `per_name`
  - `check_tilt(anchor: dict[str, float], intended: dict[str, float], b: TiltBudget, shortlist: set[str], tsmc: str) -> list[GateError]`：Σ|intended − anchor| > 預算、單檔偏離超過上限、新增（錨裡沒有）超過檔數或不在短名單、剔除（錨裡有、變成 0）超過檔數 → `E_TILT`
  - `check_flags(flags: list[HoldingFlag], d: Decision) -> list[GateError]`：有旗標的股票沒有回應，或回應 `override` 卻沒有對應的 override → `E_FLAG_UNANSWERED`
  - `check_cash_target(d: Decision, regime_cash: tuple[float, float]) -> list[GateError]`：目標現金不在所選盤勢的範圍 → `E_CASH_BAND`（第一天傳入跳空公式的區間）
  - `check_mechanical(m: MergeResult, limit: float = 0.05) -> list[GateError]` → `E_MECHANICAL`
  - `number_warnings(texts: list[tuple[str, tuple[str, ...]]], facts: dict[str, Fact], rule_numbers: set[float]) -> list[str]`：敘述中帶單位（%、億、張、元、倍）的數字，若不在被引用事實的敘述或數值裡（容許四捨五入：小數一位 ±0.05，或相對 0.5%），就回一條警告；日期、「N 日」、規則表裡的數字略過。**只記錄、不擋**（§5.4 P1）。

- [ ] **Step 1: 寫失敗的測試**

```python
B = budget_for(load_strategy(), "prelim", False, "mid")

def test_budget_values_and_low_confidence():
    assert (B.budget, B.per_name, B.tsmc_per_name, B.max_new, B.max_drop) == (0.16, 0.03, 0.02, 3, 3)
    assert budget_for(load_strategy(), "prelim", False, "low").budget == 0.08
    assert budget_for(load_strategy(), "prelim", True, "mid").max_new == 4
    assert budget_for(load_strategy(), "morning_same", False, "mid").budget == 0.08

def test_tilt_limits():
    anchor = {"2330": 0.21, "3001": 0.06, "3002": 0.05}
    assert check_tilt(anchor, anchor | {"3001": 0.08}, B, SHORT, "2330") == []
    assert {e.code for e in check_tilt(anchor, anchor | {"3001": 0.10}, B, SHORT, "2330")} == {"E_TILT"}    # 單檔 4 個百分點
    assert check_tilt(anchor, anchor | {"2330": 0.235}, B, SHORT, "2330")                                  # 台積電 2.5 個百分點
    assert check_tilt(anchor, anchor | {"9999": 0.01}, B, SHORT, "2330")                                   # 不在短名單

def test_flags_must_be_answered():
    flags = [HoldingFlag("3001", "near_cap", "9.6%")]
    assert {e.code for e in check_flags(flags, decision(flag_responses=()))} == {"E_FLAG_UNANSWERED"}
    assert check_flags(flags, decision(flag_responses=(FlagResponse("3001", "keep", ("i1",)),))) == []
    assert check_flags(flags, decision(flag_responses=(FlagResponse("3001", "override", ("i1",)),)))      # 沒有 override

def test_number_warnings():
    facts = {"stk.3044": Fact("stk.3044", ("s",), "3044 健鼎：近 3 月營收年增 +58.3%", {"rev_yoy3m_pct": 58.3035})}
    assert number_warnings([("健鼎近 3 月營收年增 58.3%，20 日線之上", ("stk.3044",))], facts, set()) == []
    assert len(number_warnings([("健鼎營收年增 60%", ("stk.3044",))], facts, set())) == 1
```
`SHORT = {"2330", "3001", "3002"}`；`decision(**fields)` 是組一份最小 `Decision` 的小工具（其餘欄位用合法的預設值）。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 4 passed
- [ ] **Step 5: Commit**：`feat: LLM-only gate checks (tilt budget, flags, mechanical fixes, numbers)`

---

### Task 11: runner 的 `--resume`、錯誤分類與 transcript（§5.3）

**Files:**
- Modify: `agent/llm/claude_runner.py`、`config/llm.yaml`、`scripts/cli_spike.py`、`tests/test_claude_runner.py`

**Interfaces:**
- Produces:
  - `build_claude_args(cfg, system_prompt_file, schema, resume_session: str | None = None) -> list[str]`：有 `resume_session` 時加 `--resume <id>`，其他參數不變
  - `run_structured(..., resume_session: str | None = None) -> ClaudeResult`
  - `ClaudeResult` 在最後加一個有預設值的欄位 `cache_tokens: int | None = None`（cache_creation 加 cache_read），既有的 9 個位置參數不受影響
  - `classify_error(res: ClaudeResult) -> str`：`quota`（`rate_limit` 或額度用完的訊息）、`billing`、`auth`（`authentication_failed`、`no_token`）、`timeout`、`no_output`（成功結束但沒有結構化輸出）、`other`
  - `retryable(kind: str) -> bool`：`quota`、`billing`、`auth` 為 False
  - 每次呼叫後，把 `CLAUDE_CONFIG_DIR/projects/**/<session_id>.jsonl` 複製到 `run_dir/transcript.jsonl`
  - `config/llm.yaml` 加 `enabled: true`、`enabled_from: 2026-10-28`、`max_resumes: 2`

- [ ] **Step 1: 寫失敗的測試**

```python
def test_resume_adds_the_flag():
    args = build_claude_args(load_llm(), Path("s.md"), {"type": "object"}, resume_session="abc")
    assert args[args.index("--resume") + 1] == "abc" and "--json-schema" in args

def test_quota_errors_are_not_retried():
    res = parse_stream_json([json.dumps({"type": "system", "subtype": "api_retry", "error": "rate_limit"}),
                             json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True})])
    assert classify_error(res) == "quota" and not retryable("quota") and retryable("no_output")

def test_cache_tokens_are_counted():
    res = parse_stream_json((FIX / "success.jsonl").read_text(encoding="utf-8").splitlines())
    assert res.cache_tokens == 932 and res.input_tokens == 2
```

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 3 passed（加上 Plan 1 的 6 個）
- [ ] **Step 5: CLI 實測 `--resume`**：`cli_spike.py` 加 `resume` 模式：第一次用極小 schema 取得 `session_id`，第二次用同一個 schema、同樣的 `--system-prompt-file` 加 `--resume` 送「請把 answer 改成 ok2」。Expected：第二次 exit 0、`structured_output` 是 `{"answer": "ok2"}`、session 相同；結果補進 `docs/cli-spike-2026-10-23.md`。不行的話，退路是 resume 時不帶 `--system-prompt-file`，再試一次並記錄。
- [ ] **Step 6: Commit**：`feat: claude runner resume, error classes and transcripts`

---

### Task 12: LLM 版流程（保底輪）

**Files:**
- Create: `agent/llm_stage.py`、`tests/test_llm_stage.py`
- Modify: `agent/run_daily.py`、`agent/dplan/templates.py`（加 `STANCE`、`CONFIDENCE`）

**Interfaces:**
- Consumes: Task 4–11 的全部；`run_structured`、`run_gate`、`GateContext`、`rescale_to_invest`
- Produces:
  - `LlmOutcome`（frozen）：`status: str`（`ok`、`failed`、`skipped`）、`version: VersionResult | None`、`calls: int`、`tokens_in: int`、`tokens_out: int`、`model: str | None`、`error_kind: str | None`、`gate_log: list[list[dict]]`、`warnings: list[str]`、`decision: Decision | None`
  - `run_llm_version(day: DayContext, program: VersionResult, *, budget_key: str = "prelim", anchor_weights: dict[str, float] | None = None, allowed_extra: tuple[str, ...] = (), previous: str | None = None, memory: str = "", runner: Callable = run_structured) -> LlmOutcome`（`allowed_extra`：清晨輪可以多選前一晚的盤勢，§6.7）
  - `templates.STANCE = {"risk_on": "aggressive", "neutral": "neutral", "risk_off": "defensive"}`、`templates.CONFIDENCE = {"low": 0.3, "mid": 0.6, "high": 0.85}`
  - `run_prelim(..., runner: Callable | None = None, llm: bool | None = None)`：`llm` 為 None 時照設定（`llm.yaml` 開啟且 `trade_date >= enabled_from`），True／False 強制開關（測試與 `--no-llm` 用）；`runner` 為 None 時用 `run_structured`

`run_llm_version` 的流程（所有產物寫在 `<run_dir>/llm/`）：
1. 允許的盤勢：建議盤勢與相鄰一級，加上 `allowed_extra`。現金範圍取這些盤勢現金範圍的聯集；第一天改用跳空公式的區間。逾時用 `llm.yaml` 的 `timeouts[day.mode]`（保底輪 900 秒、清晨輪 600 秒）。股票列舉 = 持股 ∪ 錨裡的股票 ∪ 短名單；事實列舉 = 市場事實 ∪ 這些股票的 `stk.<代號>`，而且只放有來源的事實。
2. 組系統提示、資料包摘要、schema，寫 `prompt/system.md`、`prompt/packet.md`、`prompt/hashes.json`、`schema.json`。
3. 第 1 次呼叫送資料包摘要；之後每次 `--resume` 送 `resume_message(錯誤)`，最多 `max_resumes` 次。呼叫失敗時：`retryable` 為 False 就停（額度、認證、帳單）；沒有輸出就用 resume 要求「依 schema 回覆」（算一次）。
4. `parse_decision` 有錯就 resume。錨：保底輪用 `day.baselines[decision.regime].weights`（第一天先 `rescale_to_invest` 成 f）；清晨輪由呼叫端給 `anchor_weights`。
5. `merge_decision` → `GateContext(regime=decision.regime, ...)` → `run_gate` 加 `check_tilt`、`check_flags`、`check_cash_target`、`check_mechanical`；有錯就 resume。每次嘗試的 decision、合併結果（`fixes`、`not_executed`、`mechanical_l1`）與閘門錯誤，分別寫成 `decision<N>.json`、`merge<N>.json`、`gate<N>.json`。
6. 通過後組 D-Plan：`market_view` 用 Claude 的 `basis_facts`、`logic`、`counter_evidence`、`STANCE[regime]`、`CONFIDENCE[confidence]`；Claude 的推論以 `llm.<id>` 加入；有 override 或旗標回應的股票用它們的推論代號，其他股票用範本推論；`RunMeta("anthropic", 實際模型, 開始時間, code_version, input+cache, output)`；`assemble_version(..., version="llm")`。自我檢查有問題就算失敗（不 resume）。
7. `number_warnings` 記進 `warnings` 與 `llm/warnings.json`。
8. 任何例外都被接住，回 `status="failed"`，不影響程式版。

`run_prelim` 的接法：程式版送出之後才跑 LLM 版；成功就複製到 `outbox`（覆蓋同名檔）並送出；平台判定 `severe`／`rejected` 時，把程式版的檔案放回 `outbox` 並通知。LLM 版失敗時通知「LLM 版沒有產生（<error_kind>），維持程式版」（warning）。`RunOutcome.dplan_path` 指向目前在 `outbox` 的那個版本（程式版在 `runs/<日期>/<模式>/`，LLM 版在其下的 `llm/`）。journal 記 `version`（最後送出的版本；沒有網站時是放進 `outbox` 待上傳的版本）、`llm`（`status, calls, tokens_in, tokens_out, model, error_kind, overrides, regime, warnings`）。

- [ ] **Step 1: 寫失敗的測試**

測試工具放在 `tests/llm_helpers.py`：`FakeRunner(results)` 依序回傳 `ClaudeResult`，`calls` 記下每次的 `user_input` 與 `resume_session`；`ok(decision)` 產生成功的結果（session 依序為 `s1`、`s2`…）；`err(kind)` 產生失敗的結果；`decision_for(day, overrides=None)` 用 Task 6 的函式算出旗標並全部回應 `follow_baseline`，選建議盤勢、目標現金取該盤勢現金範圍的中點，產出合法的 decision；`TOO_BIG` 是讓單檔偏離 5 個百分點的 overrides；fixture `day2` 用 `run_day1` 加 `write_day2_pack` 建好第二天，回傳 `(prepare_day(...), program_version(...))`；`DECISION_DAY2` 是 `decision_for` 對同一個第二天的結果。

```python
def test_no_override_gives_an_anthropic_dplan(day2):
    day, program = day2
    runner = FakeRunner([ok(decision_for(day))])
    out = run_llm_version(day, program, runner=runner)
    doc = out.version.doc
    assert out.status == "ok" and doc["agent_metadata"]["model_provider"] == "anthropic"
    assert doc["market_view"]["logic"] == decision_for(day)["market_view"]["logic"]

def test_over_budget_is_resumed_then_passes(day2):
    day, program = day2
    runner = FakeRunner([ok(decision_for(day, overrides=TOO_BIG)), ok(decision_for(day))])
    out = run_llm_version(day, program, runner=runner)
    assert out.status == "ok" and out.calls == 2 and runner.calls[1]["resume_session"] == "s1"
    assert "E_TILT" in runner.calls[1]["user_input"]

def test_two_failed_resumes_give_up(day2):                     # Review Focus 1
    day, program = day2
    runner = FakeRunner([ok(decision_for(day, overrides=TOO_BIG))] * 3)
    out = run_llm_version(day, program, runner=runner)
    assert out.status == "failed" and out.calls == 3 and out.version is None

def test_quota_stops_without_resume(day2):
    day, program = day2
    out = run_llm_version(day, program, runner=FakeRunner([err("rate_limit")]))
    assert out.status == "failed" and out.calls == 1 and out.error_kind == "quota"

def test_an_exception_never_reaches_the_program_version(day2, monkeypatch):
    day, program = day2
    monkeypatch.setattr("agent.llm_stage.merge_decision", lambda *a, **k: 1 / 0)
    assert run_llm_version(day, program, runner=FakeRunner([ok(decision_for(day))])).status == "failed"

def test_prelim_submits_llm_after_program_and_restores_on_severe(tmp_path):    # Review Focus 1、3
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28", verdicts=["passed", "severe"])
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, portal=portal,
                        runner=FakeRunner([ok(DECISION_DAY2)]), llm=True)
    program_file = paths.runs_dir / "2026-10-28" / "prelim" / out.dplan_path.name
    assert len(portal.submitted) == 2
    assert (paths.outbox_dir / out.dplan_path.name).read_bytes() == program_file.read_bytes()
    assert load_journal(paths.memory_dir)[-1]["version"] == "program"

def test_prelim_keeps_program_when_llm_fails(tmp_path, quiet):            # Review Focus 1
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW,
                        runner=FakeRunner([err("rate_limit")]), llm=True)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.status == "ok" and rec["version"] == "program" and rec["llm"]["error_kind"] == "quota"
    assert any(level == "warning" and "維持程式版" in msg for level, _, msg in quiet)
```

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 7 passed；全套測試通過。
- [ ] **Step 5: Commit**：`feat: LLM version with gate feedback, overriding the program version`

---

### Task 13: 記憶摘要與 LLM 貢獻（§5.8）

**Files:**
- Create: `agent/memory.py`、`tests/test_memory.py`
- Modify: `agent/llm_stage.py`、`agent/run_daily.py`（摘要放進資料包第 9 段）

**Interfaces:**
- Consumes: journal 的 `baseline_weights`、`final_weights`、`version`、`llm`、`regime_used`、`est_cash`；`History`
- Produces:
  - `contribution(journal: list[dict], history: History) -> dict[str, float]`：`{"baseline": 累積報酬, "final": 累積報酬, "days": n}`；每一對相鄰的成功紀錄，用前一筆的權重乘上兩個 `asof` 之間的收盤報酬
  - `memory_summary(journal: list[dict], history: History, panel: pd.DataFrame, max_chars: int = 1500) -> str`：最近 5 筆成功紀錄各一行（交易日、盤勢、送出的版本、override 檔數、預估現金）；一行 LLM 貢獻；一行「資料包 NAV 的累積報酬對加權指數」（journal 的 `aum` 對 panel 的 `TAIEX`）；一行「只交程式版的晚數」；最近出現過的閘門錯誤碼。內容固定排序、不放執行時間；超過 `max_chars` 就從最舊的一行刪起。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_contribution_over_two_days():
    j = [rec("2026-10-27", base={"A": 0.5}, final={"A": 0.4, "B": 0.4}), rec("2026-10-28", base={"A": 0.5}, final={"A": 0.5})]
    h = history({"A": [100, 110], "B": [100, 90]}, ["2026-10-27", "2026-10-28"])
    c = contribution(j, h)
    assert abs(c["baseline"] - 0.05) < 1e-9 and abs(c["final"] - 0.0) < 1e-9 and c["days"] == 1

def test_summary_is_short_ordered_and_stable():
    s = memory_summary(SEVEN_DAYS, HIST, PANEL)
    assert len(s) <= 1500 and s.index("10-30") < s.index("11-02") and "10-27" not in s     # 只留最近 5 筆
    assert not re.search(r"T\d\d:\d\d", s) and s == memory_summary(SEVEN_DAYS, HIST, PANEL)
```
`rec(...)`、`history(...)` 是測試裡組 journal 紀錄與 `History` 的小工具；`SEVEN_DAYS` 是 10/27–11/04 七個交易日的成功紀錄，`HIST`、`PANEL` 是對應的價格與加權指數。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作並接進 `run_llm_version` 的 `memory` 參數**
- [ ] **Step 4: 跑測試確認通過**：Expected 2 passed
- [ ] **Step 5: Commit**：`feat: memory summary and LLM contribution tracking`

---

### Task 14: 清晨輪：資料就緒、觸發條件與增量調整（§5.1、§6.7）

**Files:**
- Create: `agent/morning.py`、`tests/test_morning.py`
- Modify: `agent/run_daily.py`（`run_final`）、`config/strategy.yaml`（`morning`、`morning_events`）

**Interfaces:**
- Consumes: `fetch_intl`、`us_data_ready`、`expected_us_session`、`FuturesNight`、`run_llm_version`、`prepare_day`、journal
- Produces:
  - `strategy.yaml`：`morning: {ready_until: "06:15", poll_s: 300}`；`morning_events: [{date: <美國日期>, label: <事件>}...]`
  - `wait_us_data(fetch: Callable[[], dict], expected: date, now_fn: Callable[[], datetime], sleep_fn: Callable[[float], None], until: time, poll_s: int) -> tuple[dict, bool]`
  - `Trigger`（frozen）：`kind: str, detail: str`
  - `morning_triggers(intl: dict[str, IntlQuote], txf: FuturesNight | None, expected_us: date, events: list[dict], last_record: dict | None, is_day1: bool, cfg: dict) -> list[Trigger]`
  - `run_final(trade_date, paths, fetchers, now, portal=None, runner=None, sleep_fn=time.sleep) -> RunOutcome`

觸發條件（任一成立，§6.7；回傳順序固定為 `sox`、`tsm`、`txf`、`us10y`、`brent`、`event`、`program_only`、`day1`）：費半 |漲跌| ≥ 3%；台積電 ADR ≥ 3%；台指期夜盤相對日盤 ≥ 1.5%；美國 10 年期公債殖利率變動 ≥ 15bp（`^TNX` 報價單位是百分比，變動 bp =（收盤 − 前收）× 100）；布蘭特原油 ≥ 5%；`morning_events` 有日期等於 `expected_us` 的事件；前一晚最後送出的不是 LLM 版；第一天。

`run_final` 的順序：
1. 找今天的資料包；沒有就安靜結束。
2. 第一天：先照 Plan 1 重算跳空與現金，必要時重送程式版。
3. `wait_us_data` 到 06:15；沒就緒 → note「隔夜資料未就緒，不觸發」並結束（Review Focus 5）。
4. 沒有觸發 → 結束，前一晚的版本就是正式版。
5. `prepare_day(mode="final")`。盤勢和前一晚的 `regime_used` 相同：錨 = 前一晚的 `final_weights`，預算 `morning_same`；盤勢改變：錨 = 新盤勢的基準組合，預算 `morning_change`；前一晚只交程式版：錨 = 建議盤勢的基準組合，預算 `prelim`（完整決策）。`allowed_extra` 傳前一晚的盤勢。資料包摘要第 8 段寫前一晚的決策，`modes/final.md` 後面列出這次的觸發原因。
6. `run_llm_version` 成功就送出；失敗就維持前一晚的版本，**不另外送程式版**。
7. journal 記一筆 `mode: "final"`，含 `triggers`（種類與說明）、`ready`、`llm` 與送出結果；沒觸發時也記，供 §8 的清晨觸發率統計。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_each_trigger():
    q = {"^SOX": iq("^SOX", -0.031), "TSM": iq("TSM", 0.0), "^TNX": iq("^TNX", 0.0, close=4.40, prev=4.24), "BZ=F": iq("BZ=F", 0.01)}
    kinds = {t.kind for t in morning_triggers(q, None, US_DAY, [], {"version": "llm"}, False, CFG)}
    assert kinds == {"sox", "us10y"}

def test_quiet_night_triggers_nothing():
    assert morning_triggers(QUIET, None, US_DAY, [], {"version": "llm"}, False, CFG) == []

def test_program_only_night_and_day1_trigger():
    assert {t.kind for t in morning_triggers(QUIET, None, US_DAY, [], {"version": "program"}, True, CFG)} == {"program_only", "day1"}

def test_event_day_triggers():
    assert morning_triggers(QUIET, None, date(2026, 10, 28), [{"date": date(2026, 10, 28), "label": "FOMC"}], {"version": "llm"}, False, CFG)

def test_late_us_data_means_no_trigger():          # Review Focus 5
    clock = FakeClock(datetime(2026, 10, 28, 5, 30, tzinfo=TPE))
    quotes, ready = wait_us_data(lambda: {}, US_DAY, clock.now, clock.sleep, time(6, 15), 300)
    assert not ready and clock.now() >= datetime(2026, 10, 28, 6, 15, tzinfo=TPE)

def test_thanksgiving_morning_expects_the_day_before():           # Review Focus 5
    expected = expected_us_session(date(2026, 11, 27), [date(2026, 11, 26)])
    assert expected == date(2026, 11, 25)
    clock = FakeClock(datetime(2026, 11, 27, 5, 30, tzinfo=TPE))
    _, ready = wait_us_data(lambda: {"^SOX": iq("^SOX", 0.0, day=date(2026, 11, 25))}, expected, clock.now, clock.sleep,
                            time(6, 15), 300)
    assert ready

def test_run_final_keeps_last_night_when_llm_fails(tmp_path):     # Review Focus 1
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, runner=FakeRunner([ok(DECISION_DAY2)]), llm=True)
    before = {p.name: p.read_bytes() for p in paths.outbox_dir.iterdir()}
    fetchers = fixture_fetchers(frame, taiex, intl={"^SOX": iq("^SOX", -0.04, day=date(2026, 10, 27))})
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, MORNING, portal=portal,
                       runner=FakeRunner([err("rate_limit")]), sleep_fn=lambda s: None)
    assert out.status == "ok" and portal.submitted == []
    assert {p.name: p.read_bytes() for p in paths.outbox_dir.iterdir()} == before
    assert load_journal(paths.memory_dir)[-1]["triggers"][0]["kind"] == "sox"
```
共用工具：`iq(symbol, chg, close=100.0, prev=None, day=US_DAY)` 組 `IntlQuote`；`QUIET` 是所有漲跌都 0 的報價；`US_DAY = date(2026, 10, 27)`；`MORNING = datetime(2026, 10, 28, 5, 40, tzinfo=TPE)`；`FakeClock` 的 `sleep` 只把時間往前推；`fixture_fetchers` 在 Task 14 加 `intl` 參數（預設空）。

- [ ] **Step 2: 跑測試確認失敗**
- [ ] **Step 3: 實作**
- [ ] **Step 4: 跑測試確認通過**：Expected 7 passed
- [ ] **Step 5: 填事件日曆**：`morning_events` 逐筆到官方來源確認日期，每筆後面用註解寫來源網址：FOMC（10/27–28 會議）、微軟、Alphabet、Meta、Amazon、Apple、NVIDIA 的財報日、MSCI 11 月季度調整的公布日。日期一律寫美國當地日期（清晨輪的 `expected_us`）。
- [ ] **Step 6: Commit**：`feat: morning round with readiness wait, triggers and incremental LLM tilt`

---

### Task 15: 真實乾跑、上線與止損決定

**Files:**
- Create: `docs/llm-dryrun-2026-10-26.md`
- Modify: `config/llm.yaml`（依結果決定 `enabled_from`）

- [ ] **Step 1: 乾跑 3 次**：`.venv/Scripts/python -m agent.run_daily --mode prelim --trade-date 2026-10-27 --datapack tests/fixtures/run/day1_TEAM_11291.json --dry-run` 連跑 3 次（避開 18:30–20:30）。每次記錄：input／cache／output token、耗時、閘門第一次通過與否、resume 次數、數字檢查警告數、和程式版的持股 Jaccard 與權重 L1、claude.ai 用量頁的百分比變化（§8）。寫進 `docs/llm-dryrun-2026-10-26.md`。
- [ ] **Step 2: 審查 LLM 版**：讀 3 份 LLM 版 D-Plan 的 `market_view` 與 Claude 的推論，確認數字都出自引用的事實、沒有用到資料包以外的資訊、overrides 都在預算內。
- [ ] **Step 3: 止損決定（10/26 15:00 前，§9）**：3 次都成功、平均 resume ≤1 → `enabled_from: 2026-10-27`（第一天就開 LLM 版）；否則維持 `2026-10-28`。決定與理由寫進乾跑紀錄。
- [ ] **Step 4: 上線**：全套測試通過後，`git -C C:\etf_agent_prod merge --ff-only main`；在 prod 跑一次 Step 1 的乾跑與 `python -m agent.portal status`；`Get-ScheduledTask -TaskName "ETF-Agent-*"` 三個都在。
- [ ] **Step 5: Commit**：`docs: LLM dry runs and go-live decision`

---

## Self-Review 紀錄

- **涵蓋度**：§4.1 第 2–5 條 → Task 9、10、12；§5.1 資料包自動下載與清晨就緒檢查 → Task 2、14；§5.2 短名單、旗標、限制資訊表、資料包摘要 → Task 6、7；§5.3 提示模組、呼叫方式、resume、錯誤分類、schema → Task 7、8、11；§5.4 `E_TILT`、`E_FLAG_UNANSWERED`、`E_NUM_NOT_IN_FACTS`（只警告）、機械修正 5% → Task 10；§5.5 合併與 LLM 版的推論、`agent_metadata` → Task 9、12；§5.6 → Task 1–3、5；§5.7 核對輪補送 → Task 5；§5.8 記憶摘要、LLM 貢獻、運作紀錄 → Task 4、12、13；§6.7 → Task 10、14；§8 提示決定性、schema 大小、端到端乾跑 → Task 7、8、15；§9 止損線 → Task 15。
- **刻意不做**：見文首「範圍」表。
- **型別一致**：`VersionResult`、`DayContext`（Task 4）在 Task 5、12、14 使用；`Shortlist`、`HoldingFlag`（Task 6）在 Task 7、10、12；`Decision`（Task 8）在 Task 9、10、12；`MergeResult`（Task 9）在 Task 10、12；`TiltBudget`（Task 10）在 Task 12；Task 7 的 `PacketExtras.budget` 用 dict，避免依賴後面的 Task 10。
