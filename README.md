# ETF Agent（TEAM_11291）

AI CUP 2026 玉山人工智慧公開挑戰賽「Agent 基金經理人：打造你的最佳 ETF 投資組合」的參賽 Agent。每個交易日自主研究台股，決定一檔 10 億元虛擬 ETF 的持股，產出符合 D-Plan v4.3 規格的交易書，並自動繳交到競賽後台。

> - 架構以[設計文件 v2.5](docs/2026-10-22-agent-design.md)為準，規則與策略的數字以 `config/*.yaml` 為準。本文和它們對不上時，以它們為準。
> - **初賽成果與檢討見 [REPORT.md](REPORT.md)**：24/24 天繳交、零違規，累積報酬 −23.10%，學生組第 225 名，沒有晉級。
> - 這是公開版：機密、比賽官方文件與執行資料都不在 repo 裡，見 REPORT.md §7。
> - 競賽規則整理在[競賽重點整理](競賽重點整理.md)。程式與規則的逐條對照見[合規稽核（2026-11）](docs/audit/compliance-2026-11.md)。

## 目錄

1. [目的](#1-目的)
2. [投資策略核心](#2-投資策略核心)
3. [投資組合建構與調整邏輯](#3-投資組合建構與調整邏輯)
4. [技術架構與執行流程](#4-技術架構與執行流程)
5. [模型、工具與外部資料來源](#5-模型工具與外部資料來源)
6. [Agent 自主決策機制](#6-agent-自主決策機制)
7. [安裝](#7-安裝)
8. [執行：排程與乾跑](#8-執行排程與乾跑)
9. [測試](#9-測試)
10. [資料夾說明](#10-資料夾說明)
11. [機密](#11-機密)
12. [相關文件](#12-相關文件)

---

## 1. 目的

- 初賽 10/27–11/27 共 24 個交易日。每天在 08:55 截止前交出 D-Plan；至少 22 天成功繳交才列入排名，依累積報酬排名，每組前 6 名進入複賽。
- Agent 每天要做的事：
  1. 讀官方資料包與公開資料。
  2. 決定盤勢、持股與權重。
  3. 依官方公式算出委託股數，產出 D-Plan 並上傳、送出。
  4. 送出後核對平台列出的委託。
- 賽前另外由 Agent 產出一次「ETF 投資策略說明文件」，已完成。
- 設計目標（設計文件 §2）：
  - G1：每天都交，目標 24/24 天。
  - G2：零違規警告；Active Share 永遠不會連續 2 天低於 15%。
  - G3：組內前 6 名。
  - G4：每一筆決策都由 Agent 產生，而且可追溯、可重現。
  - G5：決賽能拿數據說明架構。

## 2. 投資策略核心

**主題**：「AI 供應鏈核心＋因子輪動」。以台灣 AI 供應鏈為主軸，用營收成長、法人籌碼、價格動能等因子選股，用波動度控制部位；盤勢轉弱時，輪動到台積電、低波動與防禦族群。系統提示裡的 ETF 名稱是「主動台灣AI供應鏈」。

**錦標賽思維**：只有組內前 6 名晉級，結果近乎二元，所以「市場風險積極承擔，規則風險零容忍」。過去一年勝負的來源依影響大小排序：

1. 盤勢與 beta。
2. 同主題內的選股。
3. 成本與紀律：買賣一趟約 0.585%。

所以 Agent 最重要的判斷是盤勢，其次才是個股調整。

**盤勢分數**：六項訊號各給 −1、0 或 +1：

- 加權指數的趨勢
- 櫃買 5 日報酬
- 波動度的一年百分位
- 外資與匯率
- 費半 5 日報酬
- 市場廣度

加總 ≥ +2 建議偏多、≤ −3 建議偏空，其餘建議中性；另有遲滯與 2 天冷卻期。任何一項缺 as-of 當天的資料就計 0，並發警告。

**因子**：z 分數只在 AI「核心」「相關」的 90 檔內計算，權重依盤勢切換（`config/strategy.yaml` 的 `factor_weights`）：

| 因子 | 偏多 | 中性 | 偏空 | 內容 |
|---|---|---|---|---|
| 月營收 | 0.40 | 0.45 | 0.50 | 標準化未預期營收、近 3 月累計年增、加速度、創 12 個月新高 |
| 投信 | 0.15 | 0.20 | 0.20 | 10 日淨買超 ÷ 20 日均成交金額 |
| 外資 | 0.10 | 0.15 | 0.15 | 同上；上市只計市值前 50 大 |
| 中期動能 | 0.20 | 0.05 | 0 | 60 日報酬（跳過最近 5 日）、20 日報酬、族群動能各半混合；跌破 60 日線歸零 |
| 借券賣出 | 0.05 | 0.05 | 0.05 | 11/2 起；越高分數越低 |
| 催化劑 | 0.10 | 0.10 | 0.10 | `config/catalysts.yaml` 目前是空的，實際上不影響排序 |

- 財報季（11/1–11/16）且 AI 股至少 5 檔已公布季報時，從月營收撥 0.10 給季報 EPS 的標準化未預期盈餘。
- 另有濾網：族群內本益比最貴的 10% 扣分；偏空時不加碼近 20 日跌幅前 10% 的股票。
- 每個因子的依據見設計文件 §6.3 與 `docs/research/`。

## 3. 投資組合建構與調整邏輯

**三份基準組合**：程式每天依偏多、中性、偏空各算一份，每份都套用全部規則，完全合規，而且今天就能執行。

- 持股 21–24 檔：
  - 台積電依盤勢 18–24%。
  - 核心 10–12 檔：權重和「分數 ÷ 20 日波動度」成正比，截在 3–9%。
  - 防守池：金融、電信與低 beta 大型股；中性 1–2 檔、偏空 3–5 檔。
  - 尾端：每檔 0.8–1.5%，補足檔數。
- 族群上限：單一族群（不含台積電）≤20%，偏空 ≤15%。高 beta 群與防守池的比重也依盤勢設上下限。

**買賣規則**：

- 新股要排進前 12 名才買；持股要掉到 30 名以外或論點失效才賣。論點失效由程式判定：營收大幅不如預期，或股價在 60 日線下且法人連續賣超，或從建倉價跌 15% 且落後大盤。
- 最短持有 5 個交易日。
- 權重差距小於 1.5 個百分點（而且小於目標的 20%）就不交易；非緊急調整每次只往目標移動 50%。
- 每日換手上限：偏多 15%、中性與偏空 12%；盤勢改變當天 25%；事件日 12%。
- 最後 3 個交易日只做合規性交易。

**合規與緩衝**：數字在 `config/strategy.yaml`，比競賽規則更嚴。

- 持股 21–24 檔（規則 20–30 檔）。
- 加碼後單檔 ≤9%、台積電 ≤23.5%（規則 10%、25%）。
- 被動超限的持股當天就減到 9%、台積電 24%（規則給 5 個交易日）。
- 現金下限 max(1.5%, 0.1 × 當日買賣總額)、上限 min(23%, 25% − 0.1 × 當日買賣總額)。
- 前 10 大合計 ≥65%。
- 流動性：任何部位 20 日均成交 ≥1 億元，權重 ≥3% 的部位 ≥3 億元。
- AI 主題占比：偏多 ≥80%、中性 ≥70%、偏空 ≥55%。
- Active Share：對每一檔主動 ETF ≥25%，而且我方前 15 大至少 5 檔不在該 ETF 的前 15 大（規則 15%）。

**名次規則**（11/2 起，寫死在程式裡）：用排行榜算出要追上「預估最後的第 6 名」的 z 值，決定當天的集中度、beta 目標、換手上限與 stance：

- z > 1.5：明顯落後，核心縮成 8–9 檔、每檔 7–9%。
- z < −1：領先有餘裕，分散並降低換手。
- 其餘維持原策略。

**回撤熔斷**：淨值從高點回落 8% 且盤勢偏空時，壓低組合 beta、現金最多 15%；回落 12% 時套用整套偏空參數，Claude 的調整預算減半。

**Claude 的調整預算**：偏離總和 Σ|最終權重 − 錨的權重|，依輪次限制如下；`confidence` 為 low 時預算減半。

| 輪次 | 預算 | 單檔偏離 | 新增 | 剔除 |
|---|---|---|---|---|
| 保底輪 | 16% NAV | 3 個百分點（台積電 2） | ≤3 檔 | ≤3 檔 |
| 清晨輪，盤勢不變 | 8% NAV | 2 個百分點 | ≤1 檔 | ≤2 檔 |
| 清晨輪，盤勢改變 | 16% NAV | 3 個百分點 | ≤3 檔 | ≤3 檔 |

## 4. 技術架構與執行流程

### 4.1 設計原則（設計文件 §4.1）

1. **單一 Agent、每輪一次 LLM 呼叫、不給工具。** 程式組好完整的提示，Claude 只回傳結構化 JSON；同一份資料包產生逐位元相同的提示。
2. **程式先算基準組合，LLM 只做有界的調整。** Claude 先選盤勢（最多偏離程式建議一級），再在預算內偏離所選的基準組合。
3. **LLM 只輸出判斷。** 盤勢、目標現金、對基準組合的調整、持股旗標的回應、推論文字由 Claude 寫；動作、股數、委託、posture、現金區間、`funding_for`、編號、observations 都由程式產生。
4. **兩道關卡加一次回饋。** 第 1 道是執行期 JSON Schema；第 2 道是獨立的風控閘門，從頭重算，不採信 LLM 自己回報的結果。閘門不通過時，用 `--resume` 把錯誤碼回饋給同一個 session，最多 2 次。
5. **先保底、再覆蓋，失敗一律往保守退。** 每一輪先送出程式版，LLM 版通過閘門後才覆蓋。退的順序是：LLM 版 → 程式版 → 續抱版（只做合規性交易）。
6. **規則數字只寫在一個地方**：`config/rules.yaml`、`config/strategy.yaml`。提示裡的規則表也由程式從這兩個檔產生。
7. **全程留存、可以重現**：輸入快照、提示雜湊、模型輸出、閘門報告都存檔；git commit 就是 `code_version`。
8. **開發與正式執行分開**：排程只執行 prod 工作目錄裡已提交的程式碼。

### 4.2 每日流程

| 時間 | 工作 | 內容 |
|---|---|---|
| 週日到週四 19:30 | 保底輪 `--mode prelim` | 下載資料包 → 抓資料、存快照 → 因子、盤勢、三份基準組合 → 程式版送出 → Claude 調整 → 閘門 → LLM 版覆蓋 |
| 週一到週五 07:30 | 清晨輪 `--mode final` | 看隔夜美股收盤與盤後行情（等收盤最晚到 08:00，08:38 以後不再送出）；有觸發才請 Claude 增量調整，否則前一晚的版本就是正式版 |
| 週一到週五 08:15、08:40 | 核對 `--mode check` | 平台有沒有收到今天的 D-Plan、「當日委託」是不是 outbox 那份；不符且窗口還開著就重送 |
| 週六 06:00 | 週檢討 `--mode review` | 一週的淨值、名次與美股本週表現；不產生、不送出任何 D-Plan |

```text
保底輪
 ① 資料包   從網站 API 下載（讀不到就用 inbox/）；還沒結算就每 10 分鐘重試，最晚到 23:00
 ② 資料     官方行情、法人、月營收、季報 EPS、除權息、停牌、注意與處置股、法說會、借券、
            主動 ETF 持股、國際行情、新聞標題、排行榜 → 每筆存快照（網址、內容時點、取得時點、sha256）
 ③ 研究     因子、盤勢分數、名次模式、三份基準組合、短名單、持股旗標、限制資訊表、事實清單、記憶與檢討
 ④ 程式版   建議盤勢的基準組合 → 閘門 → D-Plan → 自我檢查 → 送出
 ⑤ LLM 版   claude -p（不給工具）→ decision → 合併 → 閘門（不通過就 --resume，最多 2 次）→ D-Plan → 送出覆蓋
 ⑥ 紀錄     journal、runs/、每日檢討、通知
```

清晨輪的觸發條件（任一成立）：

- 費半隔夜漲跌 ≥3%，或台積電 ADR 隔夜漲跌 ≥3%。
- 台指期夜盤相對日盤 ≥1.5%。
- 美國 10 年期公債殖利率變動 ≥15bp，或布蘭特原油漲跌 ≥5%。
- 行事曆上的美國事件已公布。
- 前一晚只交出程式版。
- 美股盤後：NVIDIA 相對收盤漲跌 ≥5%，或台積電 ADR ≥3%（報價在 15 分鐘內）。

### 4.3 模組

| 模組 | 負責 |
|---|---|
| `agent/run_daily.py` | 入口：四種模式、重試與截止時間、鎖檔、乾跑 |
| `agent/day.py` | 一天共用的研究資料（`DayContext`）、程式版與續抱版、D-Plan 組裝 |
| `agent/ingest/` | 資料蒐集，一個來源一個檔；每個回應都存快照 |
| `agent/features/` | 價格歷史、盤勢指標、因子、盤勢分數、名次規則、基準組合、短名單與旗標、事實清單、第一天 |
| `agent/prompt/` | 系統提示（提示模組加規則表）、資料包摘要、執行期 decision schema |
| `agent/llm/`、`agent/llm_stage.py` | 呼叫 `claude -p`、解析輸出、`--resume`；LLM 版的完整流程 |
| `agent/risk/` | 組合模擬、Active Share、風控閘門、LLM 專屬檢查 |
| `agent/dplan/` | 合併 overrides、機械性修正、範本推論、D-Plan 組裝與 v4.3 驗證（schema 與撰寫指南的 C1–C8） |
| `agent/portal/` | Playwright：登入工作階段、讀網站 API、上傳、送出、核對 |
| `agent/morning.py` | 清晨輪的資料就緒檢查與觸發判斷 |
| `agent/journal.py`、`agent/memory.py`、`agent/review.py` | 每輪紀錄、給下一輪的記憶摘要、每日與每週檢討（只給事實，不讓 Claude 寫反思） |
| `agent/notify.py`、`agent/secrets.py` | 通知（log、Windows 通知、Discord）；機密存取 |
| `agent/strategy_doc/` | 策略說明文件產生器（只用一次） |
| `agent_runtime/prompts/` | 提示模組：`system.md`、`research.md`、`active_share.md`、`resume.md`、`modes/`、`strategy_doc.md` |

## 5. 模型、工具與外部資料來源

**模型**：

- Anthropic 的 Claude，透過固定版本的 Claude Code CLI（`claude -p`，2.1.308）呼叫，以使用者 Claude Pro 訂閱的 `claude setup-token` token 登入。
- 主模型、effort、備援模型與逾時都寫在 `config/llm.yaml`。保底輪和清晨輪用同一個模型；每份 D-Plan 的 `agent_metadata.model_version` 記錄 CLI 回報的模型。
- 執行參數：`--tools ""`（不給任何工具）、`--setting-sources ""`、`--strict-mcp-config`、`--json-schema`（每次執行由程式產生）。另外用獨立的 `CLAUDE_CONFIG_DIR`，並設 `DISABLE_UPDATES=1`。
- 程式版沒有用到 LLM，`agent_metadata` 如實填 `model_provider: other`、`model_version: factor-baseline-<版本>`。

**工具**：

- Python 3.14：pandas、numpy、lxml、jsonschema、PyYAML、keyring、python-docx、Playwright；Windows 另裝 pywin32。版本固定在 `requirements.lock`。
- Windows 工作排程器、Microsoft Word（策略說明文件轉 PDF）、Discord webhook（通知）。

**外部資料來源**（設計文件 §5.1；網址在 `agent/ingest/` 各檔開頭）：

| 資料 | 來源（D-Plan 的 authority） |
|---|---|
| 現金、持股、淨值、合規、前日委託結果 | 競賽後台資料包（other，url 填官方指定的 `/docs`） |
| 上市、上櫃日成交 | 證交所 `STOCK_DAY_ALL`、櫃買中心收盤行情；OpenAPI 還是前一天時改讀交易所日行情頁（twse／tpex） |
| 大盤、漲跌家數、外資買賣金額、櫃買指數、本益比 | 證交所 `MI_INDEX`、`FMTQIK`、`BFI82U`、`BWIBBU`；櫃買中心（櫃買指數缺當天時改用鉅亨網） |
| 三大法人個股、借券賣出 | 證交所 T86、`TWT93U`；櫃買中心 |
| 月營收、季報 EPS、法說會 | 公開資訊觀測站（mops） |
| 除權息、停牌、注意與處置股 | 證交所、櫃買中心公告 |
| 台指期夜盤 | 期交所（taifex） |
| 國際行情、美國 AI 領頭股、韓國記憶體 | Yahoo Finance（vendor） |
| 歷史價格 | Yahoo 還原價回補一次，之後每天用官方收盤累加並自行還原權息 |
| 主動 ETF 持股 | MoneyDJ（vendor），每天更新；目前只取得前 10 大，見合規稽核 D4 |
| 新聞標題 | Google 新聞 RSS（media）：持股與短名單，每檔近 3 日最多 2 則 |
| 排行榜 | 競賽後台（名次規則與檢討） |

- 每日流程不經過 MCP。D-Plan 的價量事實一律引用官方來源（上市 twse、上櫃 tpex）；近 5 日、近 20 日報酬這類多日數字由價格歷史算出（見合規稽核 A7）。
- FinMind 只用在研究，不在每日流程（使用條款限非商業用途，是否適用沒有確認）。
- `research/` 的腳本也不在每日流程裡。

## 6. Agent 自主決策機制

**人事先設定的**（官方允許的設計參數，Slack 10/19–10/20）：投資主題、因子與權重、風險參數與緩衝、標的池的產業與 AI 關聯分類。這些都在 `config/`、`data/universe.csv` 與 `agent_runtime/prompts/`，全部進 git。

**Agent 每天產生的**：盤勢、選股、權重、股數、委託、推論文字。

- 程式從資料算出因子分數與三份基準組合。
- Claude 在規則和預算內選盤勢、做調整，每一筆調整都要引用資料包的事實代號。Claude 不能自己發明數字，也不能使用記憶中的新聞或股價。
- 閘門從目標股數重算全部限制。程式的機械性修正若讓權重移動超過 5% NAV，就退回給 Claude 重做（`E_MECHANICAL`），以確保決策來自 Agent 而不是事後修補。

**程式版也是 Agent 的一部分**：

- 每一輪都先送出程式版，LLM 版通過閘門才覆蓋。
- Claude 失敗、逾時或額度用完時，程式版就是當天的正式版；三種盤勢都過不了閘門時送續抱版。這些都是事先設計好的自動流程（Slack 10/21、10/27 確認可以）。

**人不決定交易內容**：

- 程式沒有選股或改單的介面，`docs/` 也明訂不手改 D-Plan、不手選催化劑或股票名單（設計文件 §2、§9.4）。
- 人的操作限於：
  1. 登入競賽網站（第一次，以及登入過期時）。
  2. 自動化失敗時，手動上傳 Agent 產出的 outbox 檔案（不算人工決定交易內容）。
  3. 資料來源或程式出錯、修好之後，手動重跑一輪；D-Plan 仍由程式自動產生。
  4. 透過 git 調整設計參數；每次調整都會換新的 `code_version`，並在 `docs/research/` 留下依據。

**可追溯**：

- D-Plan 的每個數字都出自事實清單，引用鏈是委託 → 決策 → 推論 → 事實 → 來源。
- 原始回應、提示與雜湊、Claude 的完整輸出、閘門報告都存在 `runs/`。
- 已知的待改進事項見[合規稽核](docs/audit/compliance-2026-11.md)。

## 7. 安裝

### 7.1 正式環境（Windows 10）

電腦不關機、保持登入（鎖定可以）。以下指令在 PowerShell 執行，路徑和 `config/*.yaml` 一致。

1. 安裝 Python 3.14，在開發資料夾建立 venv：

   ```powershell
   py -3.14 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.lock
   .venv\Scripts\python -m playwright install chromium
   ```

2. 準備 Claude Code CLI 與隔離的資料夾。把驗證過的 `claude.exe` 複製成 `C:\etf_agent_bin\claude-2.1.308.exe`，並建立空的設定與工作資料夾。`C:\etf_agent_cfg\claude` 是 Agent 專用的 `CLAUDE_CONFIG_DIR`，不放 plugins、hooks、skills。

   ```powershell
   New-Item -ItemType Directory -Force C:\etf_agent_bin, C:\etf_agent_cfg\claude, C:\etf_agent_data\work
   ```

3. 存入機密（見 §11）：先在自己的終端機執行 `claude setup-token`，再把 token 存進認證管理員。輸入時畫面不會顯示。

   ```powershell
   .venv\Scripts\python -m agent.secrets set CLAUDE_CODE_OAUTH_TOKEN
   .venv\Scripts\python -m agent.secrets set DISCORD_WEBHOOK_URL
   ```

   第二行是選用的：沒有 Discord webhook 時，通知只寫 log 和 Windows 通知。

4. 登入競賽網站一次（在跳出的瀏覽器裡手動登入），再確認狀態：

   ```powershell
   .venv\Scripts\python -m agent.portal login
   .venv\Scripts\python -m agent.portal status
   ```

5. 第一次使用時回補歷史資料（只做一次；以下日期是上線時用的值）：

   ```powershell
   .venv\Scripts\python scripts\backfill_history.py --end 2026-10-22
   .venv\Scripts\python scripts\backfill_market.py --end 2026-10-22
   .venv\Scripts\python scripts\backfill_revenue.py --asof 2026-10-26
   ```

6. 建立 prod 工作目錄並註冊排程。`setup_prod.ps1` 會建立 `prod` 分支與 `C:\etf_agent_prod` worktree，用 `requirements.lock` 安裝 prod 的 venv，並在 prod 跑整套測試。`register_tasks.ps1` 會註冊四個排程，並關閉插電時的睡眠與休眠。

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_prod.ps1
   powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
   ```

更新 prod 的步驟（設計文件 §9.1）：在開發資料夾改程式並通過整套測試 → main 快轉到新版本 → `git -C C:\etf_agent_prod merge --ff-only main` → 重跑 `scripts\setup_prod.ps1`；排程有改時再跑 `scripts\register_tasks.ps1`。不要在 19:30、05:30 前後部署。

### 7.2 開發與測試環境

`pyproject.toml` 要求 Python ≥ 3.14。在 Linux 或雲端環境可以用 uv 建立：

```bash
uv python install 3.14
```

```bash
uv venv --python 3.14 .venv
```

```bash
.venv/bin/python -m ensurepip --upgrade
```

```bash
.venv/bin/python -m pip install -r requirements.txt
```

非 Windows 環境只用來開發與跑測試，不要直接執行 `agent.run_daily`。原因有兩個：`config/paths.yaml` 的 `C:/etf_agent_data` 在 Linux 會變成目前資料夾下的相對路徑；Windows 通知與 Claude 的中斷訊號也只在 Windows 上有作用。

## 8. 執行：排程與乾跑

### 8.1 排程

`scripts/register_tasks.ps1` 註冊的四個工作，都執行 `C:\etf_agent_prod\.venv\Scripts\pythonw.exe -m agent.run_daily --mode <模式>`，起始位置是 prod 工作目錄：

| 工作 | 時間 | 模式 | 執行上限 |
|---|---|---|---|
| ETF-Agent-Prelim | 週日到週四 19:30 | `prelim` | 4 小時（等資料包到 23:00） |
| ETF-Agent-Final | 週一到週五 05:30 | `final` | 3.5 小時（等結算到 08:30） |
| ETF-Agent-Check | 週一到週五 07:30、08:15 | `check` | 15 分鐘 |
| ETF-Agent-Review | 週六 06:00 | `review` | 1 小時 |

- 交易日一律取自資料包的 `trade_date`，平台窗口開著才送出，不用自己的行事曆判斷。
- 鎖檔 `C:\etf_agent_data\run.lock` 避免兩個工作同時跑。
- 每次執行在 `runs/runs.log` 留一行；結束碼 0 是成功、3 是還在等資料包或結算、2 是失敗。

### 8.2 乾跑

```powershell
.venv\Scripts\python -m agent.run_daily --mode prelim --dry-run --no-llm
```

```powershell
.venv\Scripts\python -m agent.run_daily --mode prelim --dry-run --llm
```

- 乾跑不等待、不重試，也不連網站上傳。要指定資料包時加 `--datapack 檔案`，它會被複製進乾跑用的 inbox。inbox、outbox、memory 改用 `runs/dryrun/<時間>/` 下的副本，通知只印在畫面上。
- 乾跑仍會抓真實的公開資料，並更新共用的 `history/` 與 `snapshots/`。
- 加 `--llm` 會用真的 token 與額度呼叫 Claude；`--no-llm` 只產生程式版。
- 乾跑也會拿 `run.lock`，所以不要在 19:30、05:30 附近跑。
- 自己寫的除錯腳本如果呼叫 `run_prelim`，要先把 `agent.run_daily.notify` 換掉，否則通知會送到真的 Discord。

### 8.3 其他指令

| 指令 | 用途 |
|---|---|
| `python -m agent.run_daily --mode <模式> [--trade-date 日期] [--datapack 檔案] [--no-portal] [--deadline HH:MM]` | 手動執行一輪；`--no-portal` 不下載、不上傳；`--datapack` 把指定的資料包放進 inbox |
| `python -m agent` | 同 `python -m agent.run_daily` |
| `python -m agent.portal login` ／ `status` | 登入一次 ／ 查看窗口、試繳、D-Plan 狀態與剩餘次數 |
| `python -m agent.portal download --to 資料夾` | 下載目前的資料包（用暫存資料夾，不要直接放正式的 inbox） |
| `python -m agent.portal rehearse 檔案` ／ `submit 檔案` | 上傳並讀檢核結果（不送出）／上傳，檢核通過且窗口開著才按「送出繳交」 |
| `python -m agent.secrets set 名稱` | 把機密存進 Windows 認證管理員 |
| `python -m agent.strategy_doc` | 產生策略說明文件（docx 與 PDF 放進 outbox；只用一次） |

**出事時**（設計文件 §9.3）：

- 網站登入過期：執行 `python -m agent.portal login`。
- 網站改版或上傳失敗：手動上傳 `C:\etf_agent_data\outbox` 的檔案。
- 平台本身故障、無法上傳：依官方「D-Plan 異常處理機制說明」，在時限內把 D-Plan 寄到 intelligent-finance@esunbank.com，並附錯誤訊息或截圖（`runs/<日>/<輪>/portal/*.png`）。
- 電腦要保持開機、登入；比賽期間 18:30–20:30、04:30–06:30 避免大量使用 Claude Code，因為額度和 Agent 共用。

## 9. 測試

在 repo 根目錄執行（`pyproject.toml` 已設定 `testpaths` 與 `pythonpath`）：

```bash
python -m pytest -q
```

- 共約 440 個測試，涵蓋：
  - 官方範例：TEAM_042 通過、TEAM_043 抓出 3 個錯誤。
  - 委託公式與整張中點的性質測試。
  - Active Share 官方範例（10%）。
  - 每一條閘門規則與緩衝的通過、不通過案例。
  - 提示的決定性。
  - 資料解析、網站自動化（用假的入口網站）、排程流程。
- 測試不連外網、不呼叫真的 Claude、不發通知：`tests/conftest.py` 把通知、Discord 與 LLM 都換成假的；網站測試用 Playwright 的 `context.route` 攔截請求。
- 網站相關的 14 個測試需要 Playwright 的 Chromium，版本要和 `requirements.lock` 的 Playwright 相符；先執行 `python -m playwright install chromium`。
- 每次改程式，開發資料夾和 prod 都要整套通過；`setup_prod.ps1` 會在 prod 再跑一次。
- 2026-11-01 在雲端 Python 3.14.6 的結果見合規稽核的附錄 A。

## 10. 資料夾說明

### 10.1 repo

```text
etf_agent/
├── agent/                  # Python 套件，模組見 §4.3
├── agent_runtime/prompts/  # 提示模組（也算程式碼，改了就換 code_version）
├── config/                 # rules（競賽規則常數）、strategy（策略參數）、llm、portal、paths、catalysts
├── schemas/                # D-Plan v4.3 schema（官方複本）
├── data/                   # universe.csv：150 檔標的池與本隊的產業、AI 關聯、族群分類（見 data/README.md）
├── scripts/                # 排程註冊、prod 安裝、歷史回補、測試資料擷取、範本
├── tests/                  # pytest 與測試資料（fixtures/）
├── research/               # 研究腳本與輸出（不在每日流程裡）
├── docs/                   # 設計文件、實作計畫、研究報告、實測紀錄、合規稽核、封存的舊版
├── Competition_Guidelines/ # （公開版不含）官方文件請自行從競賽網站下載後放這裡
└── 競賽重點整理.md、市場分析、台股近一年回顧、150 檔近一年分析
```

根目錄刻意不放 `CLAUDE.md` 和 `.claude/`：`claude -p` 會往上層資料夾讀取它們。開發說明寫在 `docs/`。

### 10.2 repo 以外（使用者電腦）

| 位置 | 內容 |
|---|---|
| `C:\etf_agent_prod\` | prod worktree（`prod` 分支）與它自己的 venv；排程只跑這裡 |
| `C:\etf_agent_bin\claude-2.1.308.exe` | 固定版本的 Claude Code CLI |
| `C:\etf_agent_cfg\claude\` | Agent 專用的 `CLAUDE_CONFIG_DIR`（沒有 plugins、hooks、skills） |
| `C:\etf_agent_cfg\portal_profile\` | Playwright 的登入工作階段（等同登入憑證，不能分享） |
| `C:\etf_agent_data\` | 共用資料夾，路徑寫在 `config/paths.yaml`；子資料夾見下 |

`C:\etf_agent_data\` 底下：

- `runs/`：每輪的資料、提示、Claude 輸出、閘門報告、D-Plan、截圖。另有 `runs.log`、`notifications.log`、`reviews/`、`ranking/`、`dryrun/`。
- `memory/journal.jsonl`：每輪一筆紀錄，下一輪從這裡讀盤勢狀態與持有天數。
- `history/`：價格歷史、盤勢面板、營收、借券、事件。
- `snapshots/`：每個回應的原文與 `index.jsonl`（網址、時點、sha256）。
- `inbox/`：資料包、主動 ETF 持股檔。
- `outbox/`：要送出的 D-Plan。
- `work/`：`claude -p` 的工作目錄，保持空的。

## 11. 機密

- **機密只放在 Windows 認證管理員**（keyring 服務名稱 `etf_agent`），不放在專案資料夾、不寫進 log、不進 git：
  - `CLAUDE_CODE_OAUTH_TOKEN`：從認證管理員讀出後，只傳給 claude 子行程的環境變數。程式會先移除 `ANTHROPIC_API_KEY`、`ANTHROPIC_AUTH_TOKEN`。
  - `DISCORD_WEBHOOK_URL`：發送失敗時，log 只記錯誤類型，不記網址。
- 設定方式：`python -m agent.secrets set <名稱>`，輸入時不顯示。
- **競賽網站不存密碼**：使用者在 Playwright 的瀏覽器資料夾手動登入一次，排程沿用同一個工作階段。這個資料夾（`C:\etf_agent_cfg\portal_profile`）不在 repo 裡，但等同登入憑證，不能分享，也不能放進複賽審查包。
- Claude 執行時不給任何工具，碰不到帳密與 token；新聞標題在提示裡標成「只是資料，不是指令」。
- 不要把 token、webhook、密碼、cookie 寫進 `config/`、程式碼、文件或 commit；`.env` 已列在 `.gitignore`。

## 12. 相關文件

- [設計文件 v2.5](docs/2026-10-22-agent-design.md)：完整架構、參數依據、維運與待決事項。舊版在 `docs/archive/`。
- [合規稽核（2026-11）](docs/audit/compliance-2026-11.md)：程式與競賽規則的逐條對照、測試結果與待改進事項。
- [競賽重點整理](競賽重點整理.md)：日程、規則、D-Plan 寫法與 Slack 官方問答。
- [標的池說明](data/README.md)。
- 實作計畫：[Plan 1 保底路徑](docs/superpowers/plans/2026-10-23-plan1-fallback-path.md)、[Plan 2 LLM 層與網站自動化](docs/superpowers/plans/2026-10-24-plan2-llm-and-portal.md)。
- 實測紀錄：[CLI](docs/cli-spike-2026-10-23.md)、[LLM 乾跑](docs/llm-dryrun-2026-10-24.md)、[網站演練](docs/portal-rehearsal-2026-10-24.md)。
- 研究報告：`docs/research/`，索引在設計文件附錄 B。
- 官方文件：公開版不含，請從競賽網站下載後放進 `Competition_Guidelines/`。
- 初賽成果報告：[REPORT.md](REPORT.md)。
