# 競賽規則合規稽核（2026-11）

> 隊伍：TEAM_11291｜稽核日：2026-11-01｜對象：`main` 的 `459aeb0`（本文的行號都以這個 commit 為準）
> 依據：`Competition_Guidelines/` 的官方文件（比賽辦法 1005 更新版、D-Plan 撰寫指南 v4.3、`D-Plan.schema_v4.3.json`、DataPack 規格書 v4.3、150 檔清單、主動型 ETF 列表、後台操作說明），以及 [`競賽重點整理.md`](../../競賽重點整理.md)（含 §12 的 Slack 官方問答）。兩者對不上時以官方文件為準。
> 方法：唯讀稽核。逐檔讀程式與設定、用腳本比對官方清單、跑完整 pytest，並在暫存資料夾用測試資料重現疑點。沒有修改 `agent/`、`config/`、`agent_runtime/`、`tests/`、`scripts/`。
> 看不到的東西：使用者電腦上的 `C:\etf_agent_data`（實際送出的 D-Plan、`runs/`、`memory/journal.jsonl`）與競賽後台；MoneyDJ 被雲端環境的網路政策擋下；這份 clone 只有最近 50 個 commit。所以本文判斷的是「程式會怎麼做」，「實際有沒有發生」請用 §9 的方法在本機確認。

**判定方式**：✅ 符合；⚠️ 疑慮，依影響分「中」「低」。

- 中：可能造成警告或失格，或 12/2 審查時拿不出佐證。建議初賽結束前處理。
- 低：邊界情況、文件或流程問題，可以排進之後的修改。

沒有找到明確違反規則（❌）的項目。

---

## 0. 摘要

- **硬規則都有程式化檢查，而且大多比規則嚴**：標的池、持股 20–30 檔（緩衝 21–24 檔）、單檔上限（加碼後 9%、台積電 23.5%）、被動超限當天就減碼、現金 0–25%（另有依交易量的緩衝）、整股、官方委託公式（整張中點）、引用鏈與編號、決策覆蓋、檔名、+08:00 時間格式，以及 v4.3 schema 驗證。
- **決策流程符合「實際標的、配置比例、每日交易內容由 Agent 產生」**：程式算出基準組合與所有數字，Claude 只在預算內調整，獨立的閘門從頭重算。沒用到 LLM 的日子，由事先設計好的程式版產生（Slack 10/27 確認可以）。
- **需要處理的「中」有五項**：
  1. **E3**：Claude 對持股旗標回 `keep` 時，程式沒有照做。D-Plan 會出現「推論寫續抱，委託卻是加碼或賣出」，已用測試資料重現。抽檢時屬於「決策與交易行為不一致」，會記警告。
  2. **D4**：Active Share 的安全網比設計文件寫的弱：
     - ETF 端只抓得到前 10 大，規則是前 15 大。
     - AS 修正沒有被當成合規性交易，可能被換手上限和最短持有擋掉。
     - 三種盤勢都過不了閘門時送出的續抱版，不做 AS 修正。

     AS 是唯一「直接失格、不走警告制」的規則。
  3. **F5**：prod 有未提交的修改時，`code_version` 只有內容雜湊，沒有記下底下的 commit，也不含未追蹤的檔案。
  4. **F6**：`history/`、`market_panel.csv`、`journal.jsonl` 等狀態檔每輪覆寫，沒有逐輪留存；`agent.replay` 還沒做。
  5. **G5**：12/2 的審查包還有缺口。README 由本 PR 補上，但執行紀錄在 repo 外，`prod` 分支也只在本機。
- **pytest**：Python 3.14.6 共 437 個測試。
  - 423 個通過，14 個無法啟動。原因是 Playwright 找不到瀏覽器執行檔，不是網路問題。
  - 補上瀏覽器對應後，437 個全數通過；再封鎖外網，也全數通過。所以**沒有任何測試需要外部網路**。
  - 細節見附錄 A。

| 編號 | 項目 | 判定 | 摘要 |
|---|---|---|---|
| E3 | 旗標回應 `keep` 沒有作用 | ⚠️ 中 | 已重現：D-Plan 加碼 2360，引用的推論寫「維持現有股數」 |
| D4 | Active Share 的資料與修正 | ⚠️ 中 | ETF 只有前 10 大；AS 修正受換手與最短持有限制；續抱版不修正 |
| F5 | `code_version` 的對應 | ⚠️ 中 | 有修改時不記 commit、不含未追蹤檔；`dev-unknown` 照樣送出 |
| F6 | 狀態檔與重跑 | ⚠️ 中 | 狀態檔每輪覆寫；`agent.replay` 未做 |
| G5 | 12/2 審查包 | ⚠️ 中 | 執行紀錄在 repo 外；`prod` 分支只在本機；要確認每個 `code_version` 都找得到 |
| E4 | 被不交易區間吃掉的調整 | ⚠️ 低 | 已重現：3711 列為不交易，引用的推論卻寫「調高權重約 1 個百分點」 |
| A7 | sources 沒揭露所有用到的資料 | ⚠️ 低 | 借券、本益比、季報 EPS、ETF 持股、歷史價沒有列 |
| A8 | 第三方資料的使用條款 | ⚠️ 低 | 只評估過 FinMind |
| A9 | 新聞來源沒有 `archive_url` | ⚠️ 低 | 設計刻意不附，抽檢時會優先審查 |
| B11 | 本機沒有檢查 `format: uri` | ⚠️ 低 | 少了 jsonschema 驗證 URI 用的套件 |
| C6 | `hold` 的容差沒有餘量 | ⚠️ 低 | 淨買賣剛好在 2% 附近時沒有緩衝 |
| E5 | 催化劑要人手動加 | ⚠️ 低 | `catalysts.yaml` 的註解和設計文件「不能手選」衝突 |
| E6 | 主動 ETF 持股可以手填 | ⚠️ 低 | 手填的資料沒有來源紀錄 |
| E7 | 參數調整與手動重跑 | ⚠️ 低 | 規則允許，但要留下依據 |
| F7 | `model_version` 的寫法 | ⚠️ 低 | LLM 版取自 init 事件；程式版固定標 v2.4 |
| H2 | 平台故障時的寄信備援 | ⚠️ 低 | 出事處理的步驟沒寫 |
| H3 | `run_completed_at` 依賴本機時鐘 | ⚠️ 低 | 沒有校時檢查 |
| H5 | 宣告的因子和實際使用的不一致 | ⚠️ 低 | 催化劑沒有作用；借券賣出沒有宣告 |

---

## 1. 資料來源

### A1 每日資料以官方來源為主

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(一)（自行蒐集、分析外部資料源）；撰寫指南 ①；Slack 10/2（交易日 08:55 前已公開的資訊可以用）。
- **程式位置**：
  - 行情 `agent/ingest/quotes.py:15-18, 100-120`
  - 法人 `agent/ingest/flows.py:12-13`；借券 `agent/ingest/sbl.py:16-17`
  - 月營收 `agent/ingest/revenue.py:18`；季報 EPS `agent/ingest/earnings.py:19`；法說會 `agent/ingest/calls.py:19`
  - 除權息 `agent/ingest/exrights.py:12-13`；停牌 `agent/ingest/halts.py:16-17`；注意與處置 `agent/ingest/notices.py:16-19`
  - 期貨 `agent/ingest/taifex.py:23-24`；大盤與本益比 `agent/ingest/market.py:13-20`
- **說明**：
  - 價量、法人、營收、公告都取自證交所、櫃買中心、觀測站、期交所。
  - vendor 只用在四個地方：國際行情（Yahoo）、歷史價回補（Yahoo、鉅亨網）、櫃買指數的備援（鉅亨網），以及主動 ETF 持股（MoneyDJ）。
  - 新聞用 Google 新聞 RSS。
  - 行情檔會檢查日期；OpenAPI 還停在前一天時，改讀交易所的日行情頁（`quotes.py:68-76, 100-112`）。
  - FinMind 和 `research/` 都不在每日流程裡，`agent/` 沒有任何 import。
- **建議**：無。

### A2 authority 分類

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ①（上市填 twse、上櫃填 tpex，依「內容是什麼」分類）；Slack 10/21（資料包的 url 可填 `/docs`）、10/14（自己整理的資料填 other）。
- **程式位置**：
  - 個股事實依市場引用 `twse.stock_day_all` 或 `tpex.daily_close`：`agent/day.py:449-456`。
  - 快照的 authority 寫在各抓取函式：例如 `quotes.py:115-120`；新聞填 media（`agent/ingest/news.py:121`）；Yahoo 填 vendor（`agent/ingest/yahoo.py:52`）。
  - 資料包當來源：`config/rules.yaml:15`、`agent/features/facts.py:67-77`。
- **說明**：
  - 上市、上櫃分開引用。
  - 資料包的 authority 填 other，url 填官方指定的 `https://fundaiagent.esun-ai-challenge.tw/docs`。
  - 亞洲事件行事曆填 other，並附官方網址（`facts.py:236-252`）。
- **建議**：無。

### A3 只用執行當下已公布的資料

- **判定**：✅ 符合
- **規則出處**：Slack 10/2；設計文件 §4.1 第 7 點（資料 point-in-time）。
- **程式位置**：
  - 每筆快照都存 `content_as_of`、`fetched_at` 與 sha256：`agent/ingest/snapshots.py:39-50`。
  - 月營收：第 m 月營收在 m+1 月 11 日起全部生效，1–10 日已公布的先用（`config/strategy.yaml` 的 `revenue_available_day`）。
  - 季報 EPS：記下各公司第一次出現的時間（`agent/ingest/events.py`）。
- **說明**：資料都在執行當下抓取，執行時間都在 08:55 前；沒有看到使用執行之後才公布的資料。
- **建議**：無。

### A4 來源失敗不會讓流程停擺

- **判定**：✅ 符合
- **規則出處**：比賽辦法 四(三)（24 個交易日至少 22 天成功繳交）；設計文件 §5.1。
- **程式位置**：
  - 單一來源失敗只記缺漏：`agent/day.py:166-171`（`_try`）。
  - 法人、盤勢訊號缺資料時發警告：`day.py:311-314, 345-347`。
  - 收盤價沒有替代來源：`day.py:274-283`。
  - 外層每 10 分鐘重試到 23:00：`agent/run_daily.py:499-522`。
- **說明**：缺資料時在事實清單標示「資料缺漏」並偏向保守。只有當天收盤價抓不到、歷史裡也沒有時才中止，由外層重試。
- **建議**：無。

### A5 資料包的特殊情況

- **判定**：✅ 符合
- **規則出處**：
  - DataPack 規格書 §2.1–2.5：`missing` 含 `prev_settlement` 時不能當空手；比率一律用 `nav_tradable`；`cash` 不含應收配息；`shares` 不含應收配股。
  - 競賽重點整理 §1.6：交易日以資料包的 `trade_date` 為準。
- **程式位置**：
  - 結算判斷與持股口徑：`agent/ingest/datapack.py:46-60`（`settled`、`tradable_shares`、`receivable_only`、`is_day1`）。
  - 依內容找最新的資料包：`datapack.py:126-141`。
  - 交易日取自資料包、還沒結算就不送任何版本：`agent/day.py:250-258`，另見 `agent/run_daily.py:493-494` 的註解。
- **建議**：無。

### A6 標的池與主動 ETF 清單

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(七)、六(十三) 註 2；`玉山挑戰賽_投資組合及交易標的_150檔清單_v1.pdf`、`玉山挑戰賽_主動型ETF列表_v1.pdf`。
- **程式位置**：`data/universe.csv`、`config/rules.yaml:22-25`、`schemas/D-Plan.schema_v4.3.json`。
- **說明**：用腳本逐筆比對（附錄 C），都和官方檔案一致：
  - 標的池上市 100 檔、上櫃 50 檔。
  - 主動 ETF 30 檔，集合與順序都相同。
  - schema 複本與兩份官方 D-Plan 範例，都和官方檔逐位元相同。
- **建議**：無。

### A7 sources 沒有揭露所有影響決策的資料

- **判定**：⚠️ 低
- **規則出處**：Slack 10/27（sources 揭露 Agent 實際使用的資料來源即可，重點是能追溯）；schema `observations.values` 的說明（抽檢時逐值回對證據包快照）。
- **程式位置**：
  - D-Plan 只放被引用的事實與來源：`agent/dplan/assemble.py:93-104`。
  - 個股事實只引用行情、法人、營收三種來源：`agent/day.py:449-456`。
- **說明**：
  - 下列資料會影響綜合分數的排名，但都不會出現在 D-Plan 的 sources：
    - 借券賣出（TWT93U、櫃買中心）
    - 本益比扣分（BWIBBU、櫃買本益比）
    - 財報季的 EPS（t163sb04）
    - Active Share 用的 MoneyDJ 持股
    - 動能、波動、beta 用的歷史價（Yahoo 還原價回補後，每天以官方收盤累加）
  - 個股事實裡的「近 5 日、近 20 日」報酬來自多日的歷史價，卻只引用單日的行情頁。抽檢時只靠被引用的快照算不回這兩個數字。
- **建議**：
  - 每天加一筆彙總事實，例如 `mkt.factor_inputs`：「因子另用：借券賣出、本益比、季報 EPS、主動 ETF 持股、價格歷史」，引用這些來源，並讓個股推論都引用它。
  - 價格歷史可以依 Slack 10/14 填 other，名稱寫「官方收盤累加，Yahoo 還原價回補」。
  - 注意 sources ≤50 與 `premise_refs` ≤10 的上限；超過時 `assemble.py:106-123` 會丟 `PlanTooLarge`。

### A8 第三方資料的使用條款

- **判定**：⚠️ 低
- **規則出處**：Slack 9/29（使用第三方資料，例如 FinMind，要自己遵守該平台的使用條款）。
- **程式位置**：Yahoo `agent/ingest/yahoo.py:12`、鉅亨網 `agent/ingest/cnyes.py:10`、MoneyDJ `agent/ingest/etf_holdings.py:16`、Google 新聞 `agent/ingest/news.py:20`。
- **說明**：FinMind 因為「非商業用途」不確定而排除（設計文件 §5.1）。但每天都用的 Yahoo 圖表 API、鉅亨網 API、MoneyDJ 頁面、Google 新聞 RSS，沒有同樣的評估紀錄。
- **建議**：在 `docs/research/` 補一頁各來源的條款查核：日期、條款網址、結論、請求頻率。有疑慮的改用官方來源，或降低請求頻率。

### A9 新聞來源沒有 archive_url

- **判定**：⚠️ 低
- **規則出處**：撰寫指南 ①（media、vendor 強烈建議附 `archive_url`）；schema `sources.archive_url` 的說明（無存檔的關鍵來源列為合理性審查的優先對象）。
- **程式位置**：`agent/dplan/assemble.py:125-133`（`source_obj` 不產生 `archive_url`）。設計文件 §5.1 刻意不附，理由是存檔等於把內容送到外部服務。
- **說明**：不違規，但抽檢時這些來源會被優先審查。原始回應都存在 `snapshots/`，含 sha256，可以當佐證。
- **建議**：可以維持現狀。審查包要附 `snapshots/` 與 `index.jsonl`，讓審查者能用 sha256 對到原始內容。

---

## 2. D-Plan v4.3 格式

### B1 schema 驗證

- **判定**：✅ 符合
- **規則出處**：`D-Plan.schema_v4.3.json`；競賽重點整理 §3.1（前端驗證器與本機 schema 的 69 條限制相同）。
- **程式位置**：
  - Draft 2020-12 驗證：`agent/dplan/validate.py:15, 27-35`；自我檢查入口 `validate.py:198-212`。
  - 每份 D-Plan 寫出後立刻檢查：`agent/day.py:506-509`。
  - 有問題的版本狀態是 failed，不會送出：`day.py:519`、`agent/run_daily.py:166-168`。
- **建議**：無（`format: uri` 見 B11）。

### B2 結構、層級順序、不加規格外的欄位

- **判定**：✅ 符合
- **規則出處**：撰寫指南「整體結構」與「不要加規格以外的欄位」。
- **程式位置**：`agent/dplan/assemble.py:189-203`；選填欄位只在有值時加入（`assemble.py:125-179`）；schema 的 `additionalProperties: false` 由 B1 驗證。
- **建議**：無。

### B3 ID 編號

- **判定**：✅ 符合
- **規則出處**：撰寫指南「ID 命名規則」：從 1 開始、連續遞增、不加前導零、每天重新編號。
- **程式位置**：
  - 依第一次被引用的順序轉成 S、O、I、D 連號：`agent/dplan/assemble.py:93-104`。
  - 檢查是否為 1..n 連號：`agent/dplan/validate.py:38-46`。
- **建議**：無。

### B4 引用鏈完整、沒有孤兒

- **判定**：✅ 符合
- **規則出處**：撰寫指南「下層必須引用上層」；合規狀態頁的「引用鏈完整」（競賽重點整理 §3.1）。
- **程式位置**：
  - 只放被引用的推論、事實、來源：`assemble.py:93-104`。
  - 逐一檢查引用都存在：`validate.py:48-65`。
  - 來源不在當天 sources 裡的事實會被剔除：`agent/day.py:429`。
  - Claude 只能引用資料包的事實代號，否則回 `E_REF_FACT`：`agent/llm/decision.py:72-74, 89-91`。
- **建議**：無（語意上的一致性見 E3、E4）。

### B5 決策覆蓋

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ⑤（昨日每一檔持股擇一出現一次）；Slack 10/14（只有應收配股的股票不用列，多列不違規）。
- **程式位置**：
  - 每檔持股都要有計畫：`assemble.py:47-50`。
  - C7 檢查重複與遺漏：`validate.py:178-186`。
  - 只有應收配股的持股列進 `no_trade_decisions`：`agent/day.py:474-483`、`agent/dplan/templates.py:49-51`。
- **建議**：無。

### B6 時間格式

- **判定**：✅ 符合
- **規則出處**：撰寫指南（時間一律 +08:00）；schema 的 `timestamp` pattern。
- **程式位置**：`agent/timeutil.py:11-15`（一律轉成台北時間、以秒為單位）。
- **建議**：無。

### B7 檔名、team_id、trade_date

- **判定**：✅ 符合
- **規則出處**：撰寫指南「檔名規約」；競賽重點整理 §3.1（team_id 填 TEAM_11291）。
- **程式位置**：
  - team_id、trade_date 取自資料包：`assemble.py:189-193`。
  - 檔名 `D-Plan_<team_id>_<trade_date>.json`：`assemble.py:212-221`。
  - C8 檢查：`validate.py:189-195`。
- **建議**：無。

### B8 數量與長度上限

- **判定**：✅ 符合
- **規則出處**：schema 的 maxItems 與 maxLength。
- **程式位置**：
  - 上限設定：`config/rules.yaml:12-14`；超過就丟 `PlanTooLarge`：`assemble.py:106-123`。
  - Claude 的文字長度：`agent/llm/decision.py:75-95`。市場判斷 20–300 字、推論 20–160 字、反證 ≤150 或 160 字，都在官方的 1,000 字與 500 字以內。
- **說明**：程式版的 `basis_refs` 用當天所有 `mkt.*` 事實（`agent/day.py:560`），目前最多 9 個，離上限 10 個只剩 1 個。
- **建議**：之後新增市場事實的種類時，要一併限制 `basis_refs` 的數量，否則超過上限會讓程式版組不出來。

### B9 action 對應

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ⑤ 的 action 表。
- **程式位置**：
  - `assemble.py:25-28`：原持股 0 且買進為 BUY；有持股且買進為 ADD；賣出但仍有持股為 TRIM；目標為 0 為 SELL_ALL。
  - 委託為 0 的股票移到 `no_trade_decisions`：`assemble.py:63-66`。
- **建議**：無。

### B10 agent_metadata

- **判定**：✅ 符合（時鐘見 H3）
- **規則出處**：撰寫指南 ⑦；schema `agent_metadata`；Slack 10/27（沒用 LLM 時，填實際採用的模型、演算法或架構名稱）。
- **程式位置**：
  - 欄位：`assemble.py:182-187`。
  - `run_completed_at` 在組裝時寫入，一定早於上傳：`assemble.py:206-209`、`agent/day.py:506`。
  - 程式版填 `other` 與 `factor-baseline-<版本>`：`day.py:562-563`。
  - LLM 版填 `anthropic` 與 CLI 回報的模型：`agent/llm_stage.py:205-206`。
- **建議**：無（`model_version` 的精確度見 F7）。

### B11 本機驗證沒有檢查 format: uri

- **判定**：⚠️ 低
- **規則出處**：schema 中 `sources.url`、`archive_url` 的 `"format": "uri"`。
- **程式位置**：`agent/dplan/validate.py:30` 用了 `FORMAT_CHECKER`，但 jsonschema 要另外裝 `rfc3987` 或 `rfc3986-validator` 才會檢查 uri，`requirements.txt` 兩者都沒有。在 Python 3.14 環境實測，字串 `not a uri` 沒有被擋下。
- **說明**：目前的網址都由程式組出，也有做 URL 編碼（例如 `agent/ingest/news.py:95`、`agent/ingest/yahoo.py:50`），平台也都收件，所以風險低。
- **建議**：在 `requirements.txt` 與 `requirements.lock` 加上 `rfc3987`（或 `rfc3986-validator`），讓本機檢查和前端一致。

---

## 3. 委託股數公式

### C1 官方公式與整張中點

- **判定**：✅ 符合
- **規則出處**：
  - 撰寫指南 ⑥：目標股數 = floor(target_weight × 前日淨值 ÷ 前日收盤價 ÷ 1000) × 1000；委託股數 = 目標股數 − 目前持股。
  - schema `orders` 的說明：平台會逐筆比對 ticker、side、shares。
- **程式位置**：
  - 官方公式：`agent/risk/simulate.py:6-8`。
  - target_weight 填 k + 0.5 張對應的權重：`simulate.py:21-25`。
  - 組裝時用官方公式回算，不等於 k 張就中止：`agent/dplan/assemble.py:67-70`。
  - 委託 = 目標 − 目前：`assemble.py:76`。
  - C2 再算一次：`agent/dplan/validate.py:72-94`。
- **測試**：
  - 官方範例：`tests/test_simulate.py:7`。
  - 隨機極端價格與淨值的性質測試：`tests/test_simulate.py:13`。
  - TEAM_042 範例通過、TEAM_043 範例抓出 3 個錯誤：`tests/test_validate.py:27, 34`。
- **建議**：無。

### C2 「目前持股」與「前日淨值」的口徑

- **判定**：✅ 符合
- **規則出處**：DataPack 規格書 §2.4–2.5（`nav_tradable` 是比率的分母；`shares` 是可賣上限，不含 `receivable_shares`）。
- **程式位置**：
  - `tradable_shares` 只取 `shares > 0`：`agent/ingest/datapack.py:50-52`。
  - 淨值用 `nav_tradable`：`assemble.py:40`。
  - 閘門另查 `E_OVERSELL`：`agent/risk/gate.py:67-70`。
- **說明**：賣出股數 = 目前持股 − 目標股數，不可能超賣。
- **建議**：無。

### C3 前日收盤價

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ⑥（用交易所公布的前日收盤價）；Slack 10/19（停牌時用最後一個收盤價）、10/12（停牌股的委託無效）。
- **程式位置**：
  - `agent/day.py:222-232`：只用 as-of 日有成交、資料包也有收盤價的官方收盤；清單外的持股用資料包收盤價。
  - 沒有收盤價的股票不能改股數：`assemble.py:61-62`、`gate.py:59-62, 71-72`。
- **建議**（低）：持股的官方收盤價應該和資料包的 `close_price` 相同，目前沒有比對；可以加一道比對，不同就發警告。

### C4 posture 與現金區間

- **判定**：✅ 符合（邊界情況見 C6）
- **規則出處**：撰寫指南 ③：posture 是承諾。increase 要淨買超、reduce 要淨賣超、hold 要 |買 − 賣| ≤ 2% NAV；預估現金比要落在宣告的區間內，並留緩衝。
- **程式位置**：
  - 由程式依委託推算 posture 與區間：`assemble.py:79-82`。
  - 區間 = 預估現金比 ±3 個百分點，截在 0–25%：`assemble.py:31-34`、`config/strategy.yaml:10`。
  - 再檢查一次：`validate.py:97-119`。
- **建議**：無。

### C5 funding_for

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ⑤「資金調度型賣出」：只能標在 TRIM、SELL_ALL；要指向同日的 BUY、ADD；拿掉調度賣出後，現金比要真的跌破宣告的下限。
- **程式位置**：
  - 逐筆賣出拿掉後會跌破下限才標記，並指向同日的買進：`assemble.py:84-91`。
  - C6 一次拿掉全部調度賣出再算：`validate.py:157-175`。
- **建議**：無。

### C6 hold 的容差沒有餘量

- **判定**：⚠️ 低
- **規則出處**：撰寫指南 ③；schema `net_exposure_intent`（hold 的容差是 server 參數，預設 2% NAV）。
- **程式位置**：`assemble.py:80-81`：|淨買賣| ≤ 2% 一律填 hold。
- **說明**：本機和平台都用前日收盤價，應該算出相同的數字。但淨買賣剛好落在 1.9–2.0% 時沒有任何緩衝；平台的分母或手續費口徑只要稍有不同，就會判定不符。increase、reduce 只要求方向，沒有門檻。
- **建議**：|淨買賣| ≤ 1.5% 才填 hold，超過就依方向填 increase 或 reduce。

---

## 4. 持股數、單檔上限、現金、Active Share

### D1 持股 20–30 檔

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(八)、六(十四)(3)。
- **程式位置**：
  - 規則與緩衝：`config/rules.yaml:2`、`config/strategy.yaml:4`（21–24 檔）。
  - 閘門 `E_COUNT`：`agent/risk/gate.py:88-90`；C4：`agent/dplan/validate.py:126-128`。
  - 只算 `shares > 0` 的檔數：`agent/risk/simulate.py:95`。
- **建議**：無。

### D2 單檔權重

- **判定**：✅ 符合
- **規則出處**：
  - 比賽辦法 六(八)、六(十四)(4) 與註 3：加碼造成超限，當日記警告；價格波動造成超限，5 個交易日內要減碼。
  - 競賽重點整理 §3.1：加碼超限時，當日交易全部不成立。
- **程式位置**：
  - 加碼後上限 9%、台積電 23.5%：`config/strategy.yaml:5`、`gate.py:92-99`、`agent/dplan/merge.py:45-56`。
  - 20 日波動 >60% 的個股 ≤4%：`strategy.yaml:8`。
  - 被動超限當天就減到 9%（台積電 24%），不等 5 天：`strategy.yaml:6`、`agent/features/baselines.py:307, 316-318`、`gate.py:100-103`。
  - C4 用官方上限再查一次：`validate.py:129-133`。
- **說明**：官方還沒答覆「加碼超限」用哪一天的價格判定（競賽重點整理 §11）。以加碼後的上限估算，緩衝合理：
  - 台積電加碼到 23.5% 後，當天要比組合其他部位（含現金）多漲約 8.5%，才會超過 25%。
  - 其他個股加碼到 9% 後，就算漲停 10% 仍低於 10%，除非其餘部位同一天跌超過約 2%。
- **建議**：官方答覆後再確認緩衝是否足夠。

### D3 現金 0–25%

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(九)、六(十四)(2)；Slack 10/1、10/20（以結算後判定，剛好 25% 不算違規）；DataPack 規格書 §2.4（`cash` 不含應收配息）。
- **程式位置**：
  - 規則：`config/rules.yaml:4`。
  - 緩衝：下限 max(1.5%, 0.1 × 當日買賣總額)，上限 min(23%, 25% − 0.1 × 當日買賣總額)，見 `config/strategy.yaml:9`、`gate.py:151-159`。
  - 以淨額交割、扣除手續費與證交稅模擬，現金不能為負：`gate.py:86-87`、`simulate.py:63-96`。
  - C4：`validate.py:134-136`。
- **建議**：無。

### D4 Active Share 的資料與修正

- **判定**：⚠️ 中
- **規則出處**：
  - 比賽辦法 六(十三)：前 15 大比前 15 大，連續 2 個交易日低於 15%，主辦方有權直接取消資格。
  - Slack 10/2、10/6、10/12、10/14、10/19：逐檔計算；雙方前 15 大取聯集，缺項以 0% 計；不重新正規化；海外股票照樣納入；用當日最新的公告。
- **程式位置**：
  - 公式：`agent/risk/active_share.py:23-41`。✅ 聯集、不正規化；`tests/test_active_share.py:21` 用官方範例算出 10%。
  - ETF 持股：`agent/ingest/etf_holdings.py:1-5, 16-17, 22-34`。
  - AS 修正：`agent/features/baselines.py:175-180`。
  - 換手與最短持有：`agent/risk/gate.py:163-173`。
  - 續抱版：`agent/day.py:544-556`。
- **疑慮一：ETF 端只有前 10 大**
  - `etf_holdings.py:4` 寫明 MoneyDJ 的持股明細頁只有前十大，設計文件 §5.1 寫的卻是前 15 大。海外股票也被丟掉，`etf_holdings.py:17` 只抓 `.TW` 與 `.TWO`。
  - ETF 第 11–15 名缺漏時，AS 的誤差最多是那 5 檔權重合計的一半，方向不一定：我方也持有的股票多半讓 AS 被高估，我方沒有的則讓 AS 被低估。
  - 「我方前 15 大至少 5 檔不在該 ETF 前 15 大」（`config/strategy.yaml:78`）實際上是和前 10 大比，最多會多算 5 檔。
  - 丟掉海外股票只會讓 AS 算得偏低，屬於保守方向。
- **疑慮二：AS 修正不算合規性交易**
  - 設計文件 §5.4、§6.4 說 AS 修正和被動超限減碼一樣，不受換手上限與最短持有限制。但程式的合規性交易只有被動超限與清單外持股（`baselines.py:307, 319-321`）。
  - 閘門的換手與最短持有，只豁免這兩類和論點失效（`gate.py:166-173`）。
  - AS 換股是在理想權重裡做的（`baselines.py:175-180`）。到了調整步驟，被換掉的重疊持股只要排名不差，就會照舊保留（`baselines.py:331-339`）；新換進的股票則可能被換手上限縮小。
- **疑慮三：續抱版不修正 AS**：三種盤勢都過不了閘門（包含 `E_AS`）時送出續抱版，只做被動超限與清單外的合規性交易（`day.py:549-556`），AS 不足的狀態會延續下去。
- **說明**：
  - 緩衝很大（每檔 AS ≥25%，規則是 15%，而且至少 5 檔不同），我們的持股又偏中小型 AI 股，實際觸發的機率不高。
  - 但這是唯一「直接失格、不走警告制」的規則，安全網應該和文件一致。
  - 本次無法取得實際的 AS 數值與 MoneyDJ 頁面（雲端網路政策擋下）。
- **建議**：
  1. 取得 ETF 完整的前 15 大，例如各投信每日公布的持股；或確認 MoneyDJ 的另一個頁面（研究文件引用的是 `Basic0007a.xdjhtm`）是否列出完整持股。拿不到前 15 大之前，提高 AS 的緩衝，並在資料包第 7 段註明「ETF 端只有前 10 大」。
  2. 讓 AS 修正的交易進入 `compliance`，豁免換手上限與最短持有；閘門也一併豁免。
  3. 續抱版在任一 ETF 的 AS 低於 20% 時，至少做最小幅度的 AS 修正；AS 低於 20% 就發警告。
  4. 每天把各 ETF 的 AS 與重疊檔數寫進 `runs/<日>/<輪>/`。目前只寫進資料包（`agent/prompt/build.py:221-224`），程式版的日子沒有留存。

### D5 只做現股、整股

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(十)。
- **程式位置**：只產生 BUY、SELL 的現股委託，股數為 1000 的倍數（`config/rules.yaml:5`、`gate.py:69-70`；schema 的 `multipleOf: 1000` 由 B1 驗證）。
- **說明**：沒有融資、融券、借券或當沖的程式路徑。
- **建議**：無。

### D6 只持有 150 檔

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(七)、六(十四)(5)。
- **程式位置**：
  - 清單外的股票不能買：`gate.py:63-66`（`E_UNIVERSE`）。
  - Claude 新增的股票只能從短名單挑：`agent/llm/decision.py:101-102`、`agent/risk/llm_checks.py:33-55`（`check_tilt`）。
  - 清單外的持股當天出清：`baselines.py:319-321`。
- **建議**：無。

---

## 5. 決策是否全由 Agent 產生

### E1 人只設定參數，標的、權重、委託由 Agent 產生

- **判定**：✅ 符合
- **規則出處**：
  - 比賽辦法 六(一)、六(三)。
  - Slack 9/29、10/12：不一定要用 LLM。
  - Slack 10/19–10/20：可以事先設定主題、因子、風險偏好等設計參數；實際標的、配置比例、每日交易內容必須由 Agent 產生。
  - Slack 10/21：本機檢查失敗時自動回饋重產、連線失敗時觸發事先寫好的備援規則，都可以。
  - Slack 10/27：由事先設計好的流程自動產生，即使當天不呼叫 LLM 也符合。
- **程式位置**：
  - 保底輪：程式版先送出，LLM 版通過閘門才覆蓋（`agent/run_daily.py:135-195`）。
  - 程式版：建議盤勢的基準組合 → 閘門 → 相鄰盤勢 → 續抱版（`agent/day.py:523-564`）。
  - LLM 版：提示 → claude → 解析 → 合併 → 閘門，最多 2 次 `--resume`（`agent/llm_stage.py:74-191`）。
  - 閘門從目標股數從頭重算：`agent/risk/gate.py:51-179`。
- **說明**：`config/*.yaml` 與 `data/universe.csv` 的分類是事先設定的參數。每天的盤勢、選股、權重、股數、委託都由程式與 Claude 產生，由排程自動送出；程式沒有讓人選股或改單的介面。
- **建議**：無。

### E2 LLM 的隔離

- **判定**：✅ 符合
- **規則出處**：設計文件 §2 反目標（Agent 讀到、寫出或上傳帳密與 token）與 §5.3；Slack 10/22（可以調整模型與 Prompt，但要在 agent_metadata 如實揭露）。
- **程式位置**：
  - 執行參數：`agent/llm/claude_runner.py:60-74`（`--tools ""`、`--setting-sources ""`、`--strict-mcp-config`、`--json-schema`、`--max-turns`）。
  - 環境變數：`claude_runner.py:77-82`（移除 `ANTHROPIC_API_KEY`、`ANTHROPIC_AUTH_TOKEN`；token 只放進子行程；`DISABLE_UPDATES=1`）。
  - 工作目錄與上層不能有 `CLAUDE.md` 或 `.claude/`：`claude_runner.py:116-123`。
  - 新聞標題標成「只是資料」：`agent/prompt/build.py:188`、`agent_runtime/prompts/system.md:15`。
- **建議**：無。

### E3 旗標回應 keep 沒有作用

- **判定**：⚠️ 中（已重現）
- **規則出處**：比賽辦法 六(十四)(6)：「當日 Agent 交易決策與交易行為間不一致（抽檢）」記警告一次；撰寫指南 ④⑤（推論要能支撐決策）。
- **程式位置**：
  - 系統提示把 `keep` 定義為「維持現有股數，不加碼」：`agent_runtime/prompts/system.md:33`。
  - 合併只套用 `overrides`，完全不看 `flag_responses`：`agent/dplan/merge.py:23-93`。
  - 閘門只檢查每個旗標都有回應、回 `override` 的股票有對應的調整：`agent/risk/llm_checks.py:58-69`。不檢查回 `keep` 的股票是否維持股數。
  - 組裝時，回 `keep` 的股票改引用 Claude 的推論：`agent/llm_stage.py:198-201`。
- **重現**：
  - 用 `tests/` 的第 2 天測試世界，替一檔程式版會加碼的持股（2360）加上旗標。
  - 假的 Claude 回 `keep`，附上「維持現有股數，續抱不減碼」的推論，不列 override。
  - 結果閘門沒有任何錯誤；LLM 版 D-Plan 對 2360 下 `ADD`，`inference_refs` 指向那則「維持現有股數」的推論。腳本與輸出見附錄 B。
  - 實際比賽中最可能的情形是論點失效的持股：基準組合要出清，Claude 回 `keep`，D-Plan 就會變成「SELL_ALL，理由是續抱」。
- **建議**：
  - 在 `merge_decision` 把 `keep` 當成「目標權重 = 現有權重」的 override（合規性交易除外，並計入調整預算）。
  - 或在 `check_flags` 檢查回 `keep` 的股票最後股數等於現有股數，不符就用 `--resume` 請 Claude 改用 override。
  - 組裝時，最後動作和 Claude 回應相反的股票，不要引用 Claude 的推論。
  - 補一個測試覆蓋這個情形。
  - 回頭檢查已送出的 LLM 版：比對 `runs/<日>/<輪>/llm/decision*.json` 的 `flag_responses` 與 D-Plan 的動作，確認實際上有沒有發生（§9）。

### E4 被不交易區間吃掉的調整

- **判定**：⚠️ 低（已重現）
- **規則出處**：同 E3。
- **程式位置**：
  - 小於不交易區間的 override 回到現有權重，只記在 `not_executed`：`agent/dplan/merge.py:66-79`。
  - 所有 override 的股票都引用 Claude 的推論：`agent/llm_stage.py:198`。
  - `not_executed` 只寫進 `merge<n>.json`（`llm_stage.py:168`），D-Plan 裡看不到。
- **重現**：3711 現有權重 6.74%，Claude 想調到 7.50%，推論寫「調高權重約 1 個百分點」。結果沒有委託，`no_trade_decisions` 引用的正是這則推論（附錄 B）。
- **說明**：系統提示有告訴 Claude「太小的調整不會執行」（`system.md:23`），而且方向沒有相反、只是沒做，所以列為低。
- **建議**：沒執行的 override 改引用程式的範本推論，並在 `no_trade_decisions[].reason`（選填，≤300 字）寫「偏離小於不交易區間，未執行」。

### E5 催化劑要人手動加

- **判定**：⚠️ 低
- **規則出處**：Slack 10/19–10/20（實際投資標的不能由人指定）；設計文件 §2 反目標（「手選催化劑或股票名單」），以及 §11（「都不能手選」）。
- **程式位置**：
  - `config/catalysts.yaml:1` 的註解寫「11/12 MSCI 公布後手動加：新增 +1、刪除 -1」。
  - 清單的值會直接加進該股的催化劑分數：`agent/features/factors.py:228-229`，權重 10%（`config/strategy.yaml:44`）。
  - 目前清單是空的（`catalysts.yaml:2`），所以現在沒有影響。
- **說明**：照抄官方公布的 MSCI 名單接近資料輸入，不算判斷。但由人決定「哪幾檔加分」，和設計文件自己的反目標衝突，審查時不好說明。
- **建議**：改成由程式從官方公告自動產生，並存快照；或把這 10% 還給其他因子，並刪掉這行註解。決定之前不要手動加。

### E6 主動 ETF 持股可以手填

- **判定**：⚠️ 低
- **規則出處**：Slack 10/2（參賽者把平台資料交給 Agent 分析可以）；設計文件 §4.1 第 7 點（全程留存、可以重現）。
- **程式位置**：`agent/ingest/etf_holdings.py:5`（「hand-filled rows still work」）、`:93`（抓不到的 ETF 留空白列讓人填）；`scripts/etf_top15_template.py:3-5`。
- **說明**：手填的是公開的持股資料，不是交易內容，不違規。但手填的列沒有網址、時點、雜湊，抽檢時無法追溯。
- **建議**：比賽期間避免手填。真的要填時，把來源網址與擷取時間寫進 `runs/`（或存成快照），並在通知與 journal 註明。

### E7 參數調整與手動重跑

- **判定**：⚠️ 低（流程）
- **規則出處**：Slack 10/22（比賽期間可以調整模型、Prompt、參數、演算法、程式碼，但要在 agent_metadata 如實揭露）、10/19–10/20。
- **程式位置**：無（這是流程）。設計文件 §9.1 寫「改參數前先用真實資料做對照試算，看持股和換手會變多少」；§9.3 寫「修好後可以重跑保底輪」；附錄 A 的上線後調整都由使用者決定。
- **說明**：調整設計參數是允許的，`code_version` 也會跟著換。但如果是看到新參數會選出哪幾檔之後才決定要不要上線，或因為不喜歡結果而重跑，外界可能解讀成間接選股。
- **建議**：
  - 每次調整都在 `docs/research/` 留下依據（統計檢定、回測）；決策理由不要寫成「因為會買到某幾檔」。
  - 手動重跑時，在 `runs/runs.log` 或 journal 記下原因，例如「資料來源修好後重跑」。

### E8 網站自動化與手動備援

- **判定**：✅ 符合
- **規則出處**：Slack 10/19、10/21（允許用瀏覽器自動化登入、下載、上傳）；後台操作說明 §4.3（上傳後要按「送出繳交」）。
- **程式位置**：
  - 讀取：在登入後的頁面裡呼叫網站自己的 API（`agent/portal/session.py:13-16, 42-48`）。
  - 寫入：上傳與送出一律點按鈕；只在窗口開著、交易日相符、還有次數、檢核通過或只有警告時才送出（`agent/portal/upload.py:70-139`）。
  - 自動送出失敗時，通知使用者手動上傳 Agent 產出的 outbox 檔案（`agent/run_daily.py:80-85`）。
- **建議**：無。

### E9 策略說明文件由 Agent 產出

- **判定**：✅ 符合（內容一致性見 H5）
- **規則出處**：比賽辦法 二(七)、六(三)；Slack 10/16、10/19（可以事先指定主題和因子；只做格式轉換不影響規範）。
- **程式位置**：
  - `agent/strategy_doc/generate.py:31-69`：用 `claude -p` 產生三個欄位，檢查名稱 ≤20 字且以「主動」開頭、主題 ≤50 字、理念 100–300 字，不符合就重產。
  - `agent/strategy_doc/render.py`：填入官方 docx、用 Word 轉成 PDF，並確認 ≤5 MB。
- **建議**：無。

---

## 6. 可重現性（快照、版本紀錄）

### F1 原始資料快照

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ①（建議自行留存各來源的原始內容備查）；schema `observations.values` 的說明（抽檢時逐值回對證據包快照）。
- **程式位置**：
  - 每個回應的原文都存成檔案；索引記錄網址、authority、內容時點、取得時點與 sha256：`agent/ingest/snapshots.py:39-50`。
  - 每份 D-Plan 旁邊存 `facts.json` 與 `snapshots.json`（用到的快照與雜湊）：`agent/day.py:510-515`。
- **建議**：無。

### F2 提示可重現

- **判定**：✅ 符合
- **規則出處**：設計文件 §4.1 第 1 點（同一份資料包產生逐位元相同的提示）；Slack 10/21（抽檢重跑差異大時主辦方會先釐清，LLM 產出的一致性也可能是複賽評審項目）。
- **程式位置**：
  - 固定排序與數字格式，不放執行時間：`agent/prompt/build.py:1-2`。
  - 系統提示、資料包摘要、兩者的雜湊與執行期 schema 都存檔：`agent/llm_stage.py:126-130`。
  - `tests/test_prompt.py:59` 檢查同一份資料包組兩次結果相同。
- **建議**：無。

### F3 LLM 的輸入輸出與閘門紀錄

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ⑦；競賽重點整理 §6.3（保留每天的輸入、輸出與 log）。
- **程式位置**：
  - Claude 的 `stream.jsonl` 與 transcript：`agent/llm/claude_runner.py:166-171`。
  - 每次嘗試的 decision、merge、gate：`agent/llm_stage.py:153, 168, 178`。
  - 程式版的 `regime.json`、`sbl.json`、`baselines.json`、`gate.json`：`agent/day.py:401-415, 541-542`。
  - 每輪一筆 journal：`agent/journal.py:7-10`、`agent/run_daily.py:46-64`。
- **建議**：無。

### F4 開發與正式執行分開

- **判定**：✅ 符合
- **規則出處**：撰寫指南 ⑦（`code_version` 要能對應當天實際執行的程式碼）。
- **程式位置**：
  - 排程只執行 prod worktree：`scripts/register_tasks.ps1:21`。
  - prod 用 `requirements.lock` 安裝，並在 prod 跑整套測試：`scripts/setup_prod.ps1:32, 35`。
  - Claude CLI 固定 2.1.308、關閉自動更新：`config/llm.yaml:2`、`claude_runner.py:81`。
- **建議**：無。

### F5 code_version 的對應

- **判定**：⚠️ 中
- **規則出處**：撰寫指南 ⑦（晉級後資格審查時，要能拿出「這個識別對應的那一版程式碼」；影響決策的參數與提示詞也算程式碼）；Slack 10/2（審查時，投資決策、D-Plan 與下單邏輯要和比賽期間實際使用的版本一致）。
- **程式位置**：`agent/version.py:12-31`。
- **疑慮**：
  1. prod 有未提交的修改時，回傳 `sha256:<12>`（`version.py:24-31`），差異存進 `code.diff`，但**沒有記下底下的 commit**。`git diff HEAD` 的輸出也不含 commit 編號，日後要還原只能逐一試 commit 再比雜湊。
  2. 只看追蹤中的檔案：`status` 用 `--untracked-files=no`（`version.py:16`），雜湊只算 `git ls-files` 列出的檔案（`version.py:27`）。新增後還沒 `git add` 的提示或設定檔（例如 `agent_runtime/prompts/` 下的新檔），不會讓版本號改變，也不在 `code.diff` 裡。
  3. git 失敗時回傳 `dev-unknown`（`version.py:19, 21`）。它符合 schema、會照樣送出，但對不到任何程式碼。
- **建議**：
  - 有修改時把 commit 一併記下，例如在 `code.diff` 第一行寫 `base <完整 commit>`，或在 journal 加 `code_base` 欄位。
  - 把未追蹤的檔案也算進雜湊並存檔；至少在有未追蹤檔時發警告。
  - 回傳 `dev-unknown` 時發錯誤通知。

### F6 狀態檔與重跑

- **判定**：⚠️ 中
- **規則出處**：同 F5；Slack 10/21（主辦方可能抽檢重跑）。
- **程式位置**：
  - 價格歷史與盤勢面板每輪覆寫：`agent/day.py:567-569`。
  - `revenue.csv`、`sbl_short.csv`、`events.csv`、`eps_ytd.csv`、`inbox/active_etf_top15.csv` 也都原地更新，例如 `agent/ingest/etf_holdings.py:87-96`。
  - `agent.replay` 還沒做：設計文件 §8、§11。
- **說明**：快照、提示、決策、閘門都有存檔，但產生某一天結果的「狀態」沒有逐輪保存，事後只剩最新版。這些狀態包括價格歷史、盤勢面板、營收表、journal 與 ETF 持股檔。LLM 版可以拿存下的 `packet.md` 重送給 Claude；程式版要完整重算某一天，目前做不到。
- **建議**：
  - 每輪在 `runs/<日>/<輪>/` 存一份狀態檔的 sha256 清單；檔案小的直接複製。也可以每天收盤後把 `history/` 與 `memory/` 打包。
  - 決賽前完成 `agent.replay`：讀 `runs/` 與快照重算程式版，比對當時的 D-Plan；LLM 版則重送 `packet.md`，看一致性（盤勢一致率、持股 Jaccard、權重 L1 距離）。

### F7 model_version 的寫法

- **判定**：⚠️ 低
- **規則出處**：schema `model_version`（抽檢重跑須用同一版本）；Slack 10/22（如實揭露）；設計文件 §5.3（填結果裡實際使用的模型）。
- **程式位置**：
  - LLM 版取自 stream-json 開頭的 `system/init` 事件：`agent/llm/claude_runner.py:97-98`、`agent/llm_stage.py:205`。這不是結果事件裡實際用到的模型；`config/llm.yaml:7` 設了 `--fallback-model`，切換到備援模型時，D-Plan 可能仍寫主模型。
  - 程式版固定填 `factor-baseline-v2.4`（`agent/day.py:562`）。但 `config/strategy.yaml:2` 的 `version` 在 v2.4 之後沒有再改，11/2 的借券權重、名次規則等調整都還標 v2.4。
- **說明**：`code_version` 會跟著參數改變，所以仍然可以追溯；這裡只是標示不夠精確。
- **建議**：從 `result` 事件的 `modelUsage` 取實際用到的模型，有兩個以上就都寫出（限 60 字）；`strategy.yaml` 的 `version` 每次改參數就更新。

### F8 環境紀錄

- **判定**：✅ 符合（小建議）
- **規則出處**：撰寫指南 ⑦。
- **程式位置**：`requirements.lock` 固定所有套件版本；prod 由 `scripts/setup_prod.ps1:32` 用 lock 檔安裝。
- **建議**（低）：把下列環境資訊記一份到 `docs/` 或 `runs/`，審查時比較好說明：
  - Python 的完整版本（例如 3.14.x）。
  - `claude-2.1.308.exe` 的 sha256。
  - `C:\etf_agent_cfg\claude` 的內容清單（應該沒有 plugins、hooks、skills）。

---

## 7. 複賽要繳的完整程式碼項目

- **規則出處**：
  - 競賽重點整理 §6.3（FAQ Q3）：完整程式碼（含 Skill、Prompt、Rules、Workflow、設定檔、相關工具程式）；README.md 要說明五個項目；以及其他必要檔案。
  - 比賽辦法 二(八)：12/2 15:00 前繳交，審查未通過由次一名遞補。
  - Slack 10/2：審查時要和比賽期間實際使用的版本一致。

| 項目 | repo 裡的位置 | 判定 |
|---|---|---|
| Skill | 沒有：v2.2 起改成不給工具的提示模組（設計文件附錄 A），README 說明 | ✅ |
| Prompt | `agent_runtime/prompts/`（system、research、active_share、resume、modes/、strategy_doc） | ✅ |
| Rules | `config/rules.yaml`、`config/strategy.yaml`；提示裡的規則表由程式產生（`agent/prompt/build.py:49-96`） | ✅ |
| Workflow | `agent/run_daily.py`、`scripts/register_tasks.ps1`、`scripts/setup_prod.ps1` | ✅ |
| 設定檔 | `config/*.yaml`、`data/universe.csv`、`schemas/` | ✅ |
| 相關工具程式 | `scripts/`（回補、測試資料擷取、範本）、`research/`（研究腳本與輸出）、`tests/` | ✅ |
| README.md | 本 PR 新增，涵蓋 FAQ Q3 的五個項目 | ✅（本 PR） |
| 其他必要檔案 | 見 G5 | ⚠️ |

### G5 12/2 審查包

- **判定**：⚠️ 中
- **規則出處**：同上。
- **程式位置**：`config/paths.yaml:2`（執行紀錄都在 `C:/etf_agent_data`）、`scripts/setup_prod.ps1`（`prod` 分支）。
- **說明**：
  1. 執行紀錄都在 repo 外的 `C:\etf_agent_data`，而這些才是「Agent 實際運作方式」的證據：
     - `runs/`：快照清單、提示、Claude 輸出、閘門報告、D-Plan、截圖。
     - `memory/journal.jsonl`、`outbox/`、`snapshots/`、`history/`。
     - `runs/strategy_doc/`：策略說明文件的產生紀錄。
  2. `prod` 分支只在使用者電腦上（GitHub 只有 `main`）。D-Plan 的 `code_version` 是 prod 的 commit；如果 main 沒推到 GitHub，或 prod 有過未提交的修改（F5），審查時可能找不到對應的版本。這份 clone 只有最近 50 個 commit，無法在雲端確認。
  3. 不能放進審查包的東西：`C:\etf_agent_cfg\portal_profile`（網站登入的工作階段），以及認證管理員裡的 token 與 webhook。
  4. `scripts/register_tasks.ps1:5` 的註解提到已經不存在的 `agent.run_daily.scheduled_trade_date`，審查者會對不上程式。
- **建議**：
  1. 寫一份對照清單：從 `outbox/` 與 `runs/` 的每份 D-Plan 取出 `trade_date`、`code_version` 與檔案 sha256。`git:` 開頭的，逐一確認在 GitHub 的 `main` 上（`git merge-base --is-ancestor <hash> origin/main`）；`sha256:` 開頭的，找出對應的 `code.diff`。
  2. 12/2 前把 `runs/`、`memory/`、`snapshots/` 打包（排除登入資料），連同上面的清單與 README 一起繳交。
  3. 修正 `register_tasks.ps1:5` 的註解。

---

## 8. 其他：繳交流程、機密、主題一致性

### H1 繳交與核對

- **判定**：✅ 符合
- **規則出處**：比賽辦法 二(八)（每日最多 25 次）；後台操作說明 §4.3–4.4（只上傳沒送出等於沒交；嚴重錯誤建議修正；文件檢查未通過不能送）；競賽重點整理 §1.6、§3（窗口、休市、送出後到「當日委託」確認）。
- **程式位置**：
  - 每輪最多送出 3 次：`config/portal.yaml:7`、`agent/run_daily.py:67-74`。
  - 送出前確認窗口、交易日與剩餘次數：`agent/portal/upload.py:75-83`。
  - 嚴重錯誤與未通過不送出：`upload.py:118-119`。
  - 送出後確認次數加 1、平台記下送出時間：`upload.py:129-139`。
  - 07:30、08:15 核對平台有沒有收件、當日委託是否等於 outbox 的檔案：`agent/run_daily.py:331-407`。
  - 交易日一律取自資料包（`agent/day.py:255`）；休市日沒有資料包就不送。
- **建議**：無。

### H2 平台故障時的寄信備援

- **判定**：⚠️ 低
- **規則出處**：競賽重點整理 §1.6、§12.1（10/27 公告「D-Plan 異常處理機制說明」：因非可歸責於隊伍的原因無法上傳時，在規定時間內把 D-Plan 寄到主辦單位信箱，並附錯誤訊息或截圖）。
- **程式位置**：沒有對應程式。程式每一步都會截圖（`agent/portal/upload.py:63-67, 117, 137`），可以直接當佐證。設計文件 §9.3 的出事處理只寫到「手動上傳 outbox 的檔案」。
- **建議**：README 的「出事時」已在本 PR 補上寄信步驟；設計文件 §9.3 也要補：寄到 intelligent-finance@esunbank.com，附 outbox 的 D-Plan 與 `runs/<日>/<輪>/portal/*.png`，時限以公告為準。

### H3 run_completed_at 依賴本機時鐘

- **判定**：⚠️ 低
- **規則出處**：schema `run_completed_at`（須 ≤ server 收件戳）；撰寫指南 ⑦。
- **程式位置**：`agent/dplan/assemble.py:206-209`、`agent/day.py:506`。用本機時間寫入，幾秒後就上傳。
- **說明**：本機時鐘比平台快時，`run_completed_at` 可能晚於收件時間。目前沒有任何校時檢查。
- **建議**：每輪開始時檢查 Windows 的時間同步（例如 `w32tm /query /status` 的偏差），超過 30 秒就發警告。

### H4 機密

- **判定**：✅ 符合
- **規則出處**：設計文件 §2 反目標（Agent 讀到、寫出或上傳帳密與 token）、§5.10。
- **程式位置**：
  - token 與 Discord webhook 只存在 Windows 認證管理員，keyring 服務名稱 `etf_agent`：`agent/secrets.py:11-22`。
  - token 只傳給 claude 子行程：`agent/llm/claude_runner.py:77-82, 144`。
  - Discord 發送失敗時，不記網址與錯誤內容：`agent/notify.py:43-46`。
  - 入口網站不存密碼：`agent/portal/session.py:1-3`。
- **掃描**：用常見的 token、webhook、私鑰樣式，掃過所有追蹤中的檔案與這份 clone 的 50 個 commit，只找到 `tests/test_notify.py` 的假網址（`secret-token`、`/1/t`）。
- **補充**：網站的登入工作階段（cookie）存在 Playwright 的使用者資料夾 `C:\etf_agent_cfg\portal_profile`（`session.py:27-39`），不在認證管理員、也不在 repo。它等同登入憑證，不能分享，也不能放進審查包。
- **建議**：無。

### H5 宣告的因子和實際使用的不一致

- **判定**：⚠️ 低
- **規則出處**：競賽重點整理 §4.6（每日交易要和策略說明文件宣告的主題、理念、選股因子有合理關聯）；Slack 10/12（因子型主題可以跨產業，但推論要反映宣告的因子）。
- **程式位置**：
  - 策略說明文件的提示宣告「已知的催化劑（例如指數成分調整）也會納入」（`agent_runtime/prompts/strategy_doc.md:10`），但催化劑清單是空的，10% 權重實際上沒有作用（E5）。
  - 11/2 起的借券賣出因子（`config/strategy.yaml:47`）不在宣告裡。
  - AI 主題占比有下限：`config/strategy.yaml:21-24` 的 `ai_min`、`agent/risk/gate.py:148-149`、`agent/dplan/validate.py:140-154`。
- **說明**：主軸和實際一致：AI 供應鏈、營收、法人籌碼、動能、波動度、盤勢輪動。差異只在兩個小因子，屬於可以說明的範圍。
- **建議**：複賽簡報與 README 如實說明：催化劑因子目前沒有資料；借券賣出是 11/2 起新增的籌碼因子，權重 5%。

### H6 不共享程式

- **判定**：✅ 符合
- **規則出處**：比賽辦法 六(二)（不可私下共享 AI Agent 程式）。
- **說明**：GitHub repo 是 private。
- **建議**：無。

---

## 9. 在本機確認實際狀況

本次看不到實際的執行紀錄，建議在使用者電腦上確認：

1. **E3**：在 `C:\etf_agent_data\runs\*\*\llm\decision*.json` 找出回 `keep` 的股票，對照同一輪 D-Plan 這檔的動作。
2. **E4**：找出 `merge*.json` 的 `not_executed` 不是空的日子，看 D-Plan 裡這檔是否在 `no_trade_decisions`，並且引用了 Claude 的推論。
3. **D4**：檢查 `inbox\active_etf_top15.csv` 每檔 ETF 有幾列（預期最多 10 列）；用投信官網的完整持股算一次實際的 AS。
4. **F5、G5**：列出所有已送出 D-Plan 的 `code_version`，確認都能在 GitHub 找到對應的程式碼。
5. **F7**：看 `runs\*\*\llm\attempt*\stream.jsonl` 的 `result` 事件，`modelUsage` 是否出現過備援模型。

---

## 附錄 A：測試結果

**環境**：雲端容器原本是 Python 3.13.18。依 `pyproject.toml` 的 `requires-python >= 3.14`，用 `uv python install 3.14` 建立 Python 3.14.6 的 venv，`pip install -r requirements.txt` 後，在 repo 根目錄執行 `python -m pytest`。

| 執行 | 結果 |
|---|---|
| 依指示（不加任何設定） | 共 437 個測試：423 個通過、14 個錯誤，用時 176 秒 |
| 補驗 A：讓 Playwright 使用容器內建的瀏覽器 | 437 個通過 |
| 補驗 B：同補驗 A，再用失效的 proxy 封鎖外網 | 435 個通過；另 2 個因為 proxy 也擋住 127.0.0.1 而失敗，把 localhost 排除在 proxy 外重跑後通過 |

- **14 個錯誤**都發生在測試的準備階段：`tests/test_portal_api.py` 3 個、`tests/test_portal_session.py` 2 個、`tests/test_portal_upload.py` 9 個。
  - 原因：Playwright 1.64.1 要找 `chromium_headless_shell-1248`，容器裡只有 build 1243；下載新的瀏覽器需要網路，而這個容器規定不能執行 `playwright install`。
  - 這些測試用 `context.route` 攔截請求，本身不連網。
  - 補驗 A 只在暫存資料夾建立捷徑，把 1248 指到內建的 1243，沒有改任何程式或測試。
- **需要外部網路的測試：沒有。** 補驗 B 的兩個失敗（`tests/test_quotes.py::test_http_get_retries_on_503`、`tests/test_taifex_mis.py::test_http_post_json_sends_the_payload`），連的是測試自己在 127.0.0.1 開的伺服器。
- **套件版本**：照 `requirements.txt` 安裝時，有三個版本和 `requirements.lock` 不同：pytest 9.2.0（lock 是 9.1.1）、python-dateutil 4.0.0（3.0.0）、tzdata 2026.6（2026.5）。Linux 另外裝了 keyring 的後端（SecretStorage、jeepney、cryptography）。prod 用 lock 檔安裝，不受影響。

## 附錄 B：重現腳本

兩支腳本借用 `tests/` 的測試世界與假的 Claude：不連網、不呼叫真的 claude、不發通知。在 repo 根目錄用專案的 venv 執行，參數是一個暫存資料夾。這次稽核不改測試，所以沒有放進 `tests/`；修好 E3、E4 之後，可以改寫成正式測試。

**E3：keep 旗標**

```python
"""keep 旗標回應是否影響合併結果（稽核用的重現腳本，不屬於正式程式）。

用 tests/test_llm_stage.py 的第 2 天測試世界，替一檔「程式版會調整」的持股加上旗標，讓假的 Claude 回 keep
（附一則「維持現有股數」的推論）、不列 override，再看 LLM 版 D-Plan 對這檔的動作與引用的推論。
用法（在 repo 根目錄）：python <本檔> <暫存資料夾>
"""
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, ".")

import agent.notify                                      # noqa: E402
import agent.prompt.build as build                       # noqa: E402
import agent.run_daily as rd                             # noqa: E402
from agent.day import prepare_day, program_version       # noqa: E402
from agent.features.shortlist import HoldingFlag         # noqa: E402
from agent.llm_stage import run_llm_version              # noqa: E402
from tests.llm_helpers import FakeRunner, decision_for, ok  # noqa: E402
from tests.world_helpers import NOW, fixture_fetchers, run_day1, write_day2_pack  # noqa: E402

# 和 tests/conftest.py 一樣：不發通知、不碰真的 webhook、不呼叫真的 claude
rd.notify = lambda title, message, level="info": None
rd.llm_enabled = lambda trade_date: False
agent.notify.get_secret = lambda name: (_ for _ in ()).throw(KeyError(name))

tmp = Path(tempfile.mkdtemp(dir=sys.argv[1]))
paths, frame, taiex = run_day1(tmp, date(2026, 10, 27))
write_day2_pack(tmp, paths, frame, {})
day = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
program = program_version(day)
current = day.dp.tradable_shares
moved = sorted(c for c in current if program.target_shares.get(c, 0) != current[c])
print("持股", len(current), "檔；程式版會調整的持股：", moved)
target = moved[0]
real_flags = build.holding_flags
build.holding_flags = lambda *a, **k: list(real_flags(*a, **k)) + [HoldingFlag(target, "thesis_broken", "repro")]

decision = decision_for(day)
decision["inferences"].append({"id": "i2", "facts": [f"stk.{target}"], "counter_evidence": None,
                               "logic": f"{target} 的利空屬短期雜訊，基本面未變，維持現有股數，續抱不減碼。"})
decision["flag_responses"] = [r for r in decision["flag_responses"] if r["ticker"] != target] + \
    [{"ticker": target, "response": "keep", "inference_ids": ["i2"]}]
out = run_llm_version(day, program, runner=FakeRunner([ok(decision)]))
print("LLM 版：", out.status, "閘門錯誤：", [e.get("code") for errs in out.gate_log for e in errs])
doc = out.version.doc
logic = {i["inf_id"]: i["logic"] for i in doc["inferences"]}
for d in doc["decisions"]:
    if d["ticker"] == target:
        print(f"{target}：現有 {current[target]:,} 股 → D-Plan 動作 {d['action']}，引用", [logic[r] for r in d["inference_refs"]])
```

輸出：

```text
持股 22 檔；程式版會調整的持股： ['2360', '6139']
LLM 版： ok 閘門錯誤： []
2360：現有 20,000 股 → D-Plan 動作 ADD，引用 ['2360 的利空屬短期雜訊，基本面未變，維持現有股數，續抱不減碼。']
```

**E4：被不交易區間吃掉的 override**

```python
"""被不交易區間吃掉的 override，D-Plan 怎麼寫（稽核用的重現腳本）。用法同上。"""
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, ".")

import agent.notify                                      # noqa: E402
import agent.run_daily as rd                             # noqa: E402
from agent.day import prepare_day, program_version       # noqa: E402
from agent.llm_stage import run_llm_version              # noqa: E402
from tests.llm_helpers import FakeRunner, decision_for, ok  # noqa: E402
from tests.world_helpers import NOW, fixture_fetchers, run_day1, write_day2_pack  # noqa: E402

rd.notify = lambda title, message, level="info": None
rd.llm_enabled = lambda trade_date: False
agent.notify.get_secret = lambda name: (_ for _ in ()).throw(KeyError(name))

tmp = Path(tempfile.mkdtemp(dir=sys.argv[1]))
paths, frame, taiex = run_day1(tmp, date(2026, 10, 27))
write_day2_pack(tmp, paths, frame, {})
day = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
program = program_version(day)
nav = day.dp.account.nav_tradable
price = day.dp.prices_from_pack | day.prev_close
w = {c: n * price[c] / nav for c, n in day.dp.tradable_shares.items()}
# 一檔錨不動、權重 3% 以上的非台積電持股：Claude 想把它往上調 1 個百分點（小於 1.5 個百分點的不交易區間）
c = next(c for c in sorted(w, key=lambda k: -w[k]) if c != "2330" and w[c] > 0.03
         and program.target_shares.get(c) == day.dp.tradable_shares[c])
bp = int(round((w[c] + 0.01) * 10000 / 50)) * 50
decision = decision_for(day, overrides={c: bp})
decision["inferences"][0]["logic"] = f"{c} 營收加速、投信連續買超，調高權重約 1 個百分點。"
out = run_llm_version(day, program, runner=FakeRunner([ok(decision)]))
print("LLM 版：", out.status, "閘門錯誤：", [e.get("code") for errs in out.gate_log for e in errs])
doc = out.version.doc
logic = {i["inf_id"]: i["logic"] for i in doc["inferences"]}
print(f"{c}：現有權重 {w[c]:.2%}，override {bp} bp")
print("  decisions 裡：", [d["action"] for d in doc["decisions"] if d["ticker"] == c])
print("  no_trade 引用：", [[logic[r] for r in n["reason_refs"]] for n in doc["no_trade_decisions"] if n["ticker"] == c])
```

輸出：

```text
LLM 版： ok 閘門錯誤： []
3711：現有權重 6.74%，override 750 bp
  decisions 裡： []
  no_trade 引用： [['3711 營收加速、投信連續買超，調高權重約 1 個百分點。']]
```

## 附錄 C：官方清單與規則常數比對

- `data/universe.csv`：上市 100 檔、上櫃 50 檔，和 150 檔清單 PDF 的代號完全一致，沒有多、也沒有少。
- `config/rules.yaml` 的 `active_etfs`：30 檔，和主動型 ETF 列表 PDF 的集合與順序都一致。
- `schemas/D-Plan.schema_v4.3.json` 和 `Competition_Guidelines/D-Plan.schema_v4.3.json` 逐位元相同；`tests/fixtures/dplan/` 的 TEAM_042、TEAM_043 範例，也和官方檔逐位元相同。
- `config/rules.yaml` 的規則常數，逐項對過比賽辦法、撰寫指南與 schema，全部一致：
  - 持股檔數、單檔上限、現金比、整股、手續費、證交稅。
  - hold 容差 2%、被動超限 5 個交易日。
  - Active Share 15%、連續 2 天、前 15 大。
  - 繳交窗口 19:30–08:55、每日 25 次。
  - schema 的數量與長度上限。
  - 24 個交易日。
