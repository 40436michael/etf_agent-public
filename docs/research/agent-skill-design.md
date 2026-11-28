# Agent 基金經理人：LLM 交易 Agent 架構與 Claude Skills 設計研究報告

> 隊伍：TEAM_11291｜撰寫日：2026-10-23｜資料查核截至 2026-10-23（台北時間）
> 範圍：開源 LLM 交易 Agent 框架、Claude 生態（金融 Skills、`claude -p` 排程）、設計模式、台股資料工具、4 天開發期的具體建議，以及 7 個 SKILL.md 大綱
> 相關文件：[系統設計文件](../2026-10-22-agent-design.md)、[競賽重點整理](../../競賽重點整理.md)
> 方法：用 WebSearch／WebFetch 查官方文件、論文與 GitHub README。能讀原文就讀原文；只讀到摘要或二手報導的地方都有標示。本報告不構成投資建議。

## 證據標記怎麼看

| 標記 | 意義 |
|---|---|
| 【A】官方／可直接驗證 | 官方文件、規格檔、原始碼 README 的直接陳述，例如 Anthropic 文件、證交所 OpenAPI 規格、法規條文 |
| 【B】研究實證 | 同儕審查論文，或設計嚴謹、樣本較大的實證研究 |
| 【C】自述／初步 | 作者自述的績效、預印本、短期或小樣本、現場比賽結果；或本報告只讀到摘要 |
| 【D】觀點／推論 | 業者部落格、第三方整理、意見文章，以及本報告自己的推論與建議 |

方括號 [S#] 對應第 7 節的來源清單。

---

## 0. 結論先講：10 個建議

1. **每次執行只開一個 `claude -p` session，用單一 Agent，不做多角色辯論。** TradingAgents 論文自述每檔股票每次決策大約要 11 次 LLM 呼叫加 20 次以上的工具呼叫【C】[S2]。Anthropic 自述多 agent 系統的 token 用量約是一般對話的 15 倍【C】[S30]。NeurIPS 2025 的研究則發現，多 agent 辯論的增益大多來自多數決，而不是辯論本身【B】[S27]。在 Pro 額度下，單一 Agent 是唯一實際可行的設計【D】。
2. **採用「確定性基準組合＋有界 LLM 調整」。** 程式先依因子分數算出一份合規的基準權重；LLM 只能在調整預算（tilt budget）內加減碼、增刪標的，並寫出推論。備援規則就直接用這份基準組合。這樣一致性有數學上界，也比較省額度，失敗時可以無縫降級【D】。
3. **驗證分三層。** 第一層是每次執行時動態產生的 JSON Schema（ticker、事實代號用 enum，權重用整數 bp）；第二層是 Claude 在 session 內呼叫檢查工具；第三層是獨立的風控閘門。不合規時用 `--resume` 把錯誤碼回饋給 Claude，最多重試 2 次，再失敗就改用備援規則【A＋D】[S40][S44]。
4. **LLM 只輸出判斷。** LLM 只給 regime、stance、posture、目標權重和引用。action、no_trade、orders、S/O/I/D 編號、observations 全部由程式推導。另外加一道檢查：敘述裡出現的數字必須存在於被引用的事實中【D】。
5. **兩段式提交，清晨版以保底版為錨。** 19:45 先產出完整決策；05:30 的正式版以保底版為基準，只針對隔夜的新事實做增量調整，沒有超過門檻就維持原決策。這樣既省 token，也能減少決策翻來翻去【D】。
6. **記憶由程式計算，教訓每週更新一次。** 部位、報酬、基準和歸因的 journal 由程式產生；LLM 整理的教訓（lessons）每週才更新一次，並限制條數、附上證據與到期日。不要每天做反思：2026 年 FinMMEval 的消融實驗顯示，簡單的短期反思記憶反而讓績效變差【C】[S21]。
7. **強化執行環境。** 鎖定 Claude Code 版本，因為官方文件寫明 `--bare` 將在未來版本成為 `-p` 的預設，而 `--bare` 不讀訂閱 token【A】[S40]。執行時移除 `ANTHROPIC_API_KEY`，因為 `-p` 只要看到它就會優先使用【A】[S42]。執行前先用 `claude auth status` 檢查登入狀態，並設定 `--max-turns` 和逾時。另外要知道，`--fallback-model` 不會處理額度用完的情況【A】[S45]。
8. **每日必經的資料只用官方來源。** 只用證交所、櫃買中心、期交所的 OpenAPI 加上快照雜湊值。FinMind 只拿來回補歷史資料：免費註冊會員每小時 600 次；Free、Backer、Sponsor 方案都限非商業用途【A】[S64]。Twinkle Hub 是政府開放資料的 MCP，頁面沒有提到台股行情【A】[S65]，不必列入每日流程。
9. **評估方式：不要用歷史資料回測 LLM。** 模型會記得訓練資料裡的歷史結果，回測會被污染【B/C】[S22][S23][S24]。比賽期間每天同時記錄「基準組合」和「最終組合」的假想淨值，量化 LLM 的邊際貢獻；賽後再做重跑一致性測試，這兩項都可以當決賽素材【D】。
10. **Skills 的寫法。** 每份 SKILL.md 控制在 150 行以內，規則數字用 `` !`指令` `` 從 `rules.yaml` 動態注入，細節放在下一層 `reference/`，計算一律交給腳本。在 `-p` 的提示字串裡只能用一個 `/skill`，所以入口 skill 要明確點名其他 skills 的使用順序【A】[S38][S39]。

---

## 1. 開源 LLM 交易／投資 Agent 框架

### 1.1 總覽

| 框架 | 架構重點 | 辯論／反思／記憶 | 公開成果（證據等級） | 主要限制 | 執行成本 | 我們可借鏡 |
|---|---|---|---|---|---|---|
| **TradingAgents**（TauricResearch） | 4 位分析師（基本面、情緒、新聞、技術）→ 多空研究員 → 研究經理 → 交易員 → 風控團隊（激進、中性、保守）→ 投組經理 [S1] | 多空辯論、風控辯論，輪數可設；每次執行把決策寫進 log，持有期滿後結算並產生一段反思 [S1] | 回測 2024-01-01～03-29，表 1 只列 AAPL、GOOGL、AMZN：累積報酬 23–27%、Sharpe 5.6–8.2，作者自己註明 Sharpe 超出合理範圍【C】[S2] | 只測 3 個月、3 檔；測試期落在模型訓練期內；README 也承認同一檔同一天跑兩次結果可能不同 [S1][S2] | 每次預測約「11 次 LLM 呼叫＋20 次以上工具呼叫」【C】[S2] | 結構化輸出、point-in-time 修正、決策 log。角色辯論不要學 |
| **FinRobot**（AI4Finance） | 2024 年：Data-CoT → Concept-CoT → Thesis-CoT 三段式產出研究報告 [S4]。現行 V2：一個 Lead Agent 加 5 個流水線子 agent，再加多方、空方、裁判 [S3] | 多方、空方、裁判辯論 | 自述報告品質接近券商【C】[S4] | 以研究報告為主，沒有交易績效 | 未揭露 | README 寫明「所有財務數字由純 Python 運算子產生，而非語言模型」「每個輸出都有來源追蹤」【A：設計陳述】[S3] |
| **FinGPT** | 開源金融 LLM（資料管線＋LoRA 微調）[S5] | — | 以情緒分析等任務為主【C】 | 需要微調 | 需要 GPU | 幾乎沒有（我們不微調模型） |
| **FinMem** | 單一 agent，加上分層記憶（短、中、長期，含衰減）、角色設定與反思 [S6] | 分層記憶、反思 | 自述優於 DRL 與其他 LLM agent【C】 | 單檔、短期、資料量小 | 每天多次呼叫 | 記憶分層的概念可參考，但要設上限 |
| **FinCon**（NeurIPS 2024） | 經理—分析師階層；「概念化口語強化」：定期自我批判並更新投資信念；雙層風控 [S7] | 更新後的信念只傳給需要的節點 | 自述累積報酬、Sharpe、MDD 都較好【B 會議／C 結果】 | 回測期和模型訓練期重疊，有污染風險（本報告推論）【D】 | 多 agent | 「信念」要寫成程式能檢查的條件 |
| **FinAgent**（KDD 2024） | 多模態（含 K 線圖）的市場情報，加上雙層反思與多樣化記憶檢索 [S8] | 雙層反思 | 自述 6 個資料集平均獲利提升 36% 以上【C】 | 同上 | 多模態成本高 | 低 |
| **virattt/ai-hedge-fund** | LLM「投資人風格」agent 與量化模型各自輸出 −1～+1 的信心分數和論點 → 投組建構 → 風險模型 → 執行 [S9] | — | 沒有績效宣稱，定位為教育用途【A】 | 只有美股，需要付費資料 API | 看 agent 數量 | VISION.md 寫明「部位大小與下單由確定性程式決定，風險限制是 agent 不能越過的硬閘門」，並強調資料要 point-in-time，回測和實盤走同一條程式路徑【A】[S9] |
| **AutoHedge** | Director → Quant → Risk → Execution（Solana）[S10] | — | 沒有任何驗證【D】 | README 沒有免責聲明，也沒有績效證據 | — | 不建議參考 |
| **QuantAgent**（2024，2402.03755） | 內迴圈用知識庫自我修正，外迴圈用實測結果回饋知識庫，用來挖掘交易訊號 [S11] | 自我改進 | 自述有效【C】 | 定位是訊號挖掘 | — | 低 |
| **QuantAgent**（2025，2509.09995） | Indicator、Pattern、Trend、Risk 四個 agent，以 4 小時 K 線操作 [S12] | — | 10 種標的零樣本測試，自述優於基線【C】 | 以高頻價格為主 | — | 低 |
| **TrustTrade**（2026） | 多個獨立 agent 的「選擇性共識」，加上確定性的時間訊號當作錨點 [S13] | 用反思記憶調整風險偏好 | 自述把 agent 行為從極端拉回中風險、中報酬【C】 | 預印本 | 需要多次呼叫 | 「確定性錨點」的想法 |

**重點補充**
- TradingAgents 在 2026 年陸續補上幾項功能：4 月的 v0.2.4 把研究經理、交易員、投組經理改成結構化輸出，並加入持久化的決策 log；8 月的 v0.4.0 修正 FRED、社群情緒和決策 log 記憶的 point-in-time 問題；9 月的 v0.5.x 做到每條帶日期的資料路徑都 point-in-time，回測只用當時已公布的資料；10 月的 v0.7.0 支援用 ChatGPT 方案登入【A：README，2026-10-22 抓取】[S1]。**啟示：連最熱門的框架，也是到 2026 年才補上防偷看未來資料和結構化輸出**【D】。
- TradingAgents 的 README 說，目前挑選的模型都是推理型，大多會忽略 temperature；如果要求可重現性，建議用非推理型模型【A】[S1]。
- Anthropic 官方的金融 agent 範本也是「草擬」定位：所有輸出都等人簽核，不執行交易【A】[S51]。

### 1.2 獨立評測與現場比賽：LLM 交易到底有沒有用？

- **FINSABER**（2505.07078）：用 20 年、超過 100 檔股票重新回測，先前論文宣稱的 LLM 優勢大幅縮小。LLM 策略在牛市太保守、在熊市太激進。作者建議重視盤勢判斷與適應性風控，而不是增加架構複雜度【B，依搜尋摘要為 KDD 2026】[S15]。
- **StockBench**（2510.02209，v2 2026-03）：用沒有訓練資料污染的時段做多個月的日頻交易，多數模型打不過買進持有；在靜態金融知識題考得好，不代表交易做得好【B/C】[S16]。
- **AI-Trader**（2512.10971）：涵蓋美股、A 股、加密貨幣與多種交易頻率。多數 agent 報酬差、風控弱；作者認為「風控能力決定跨市場的穩健性」，也發現流動性高的市場比政策主導的市場容易取得超額報酬【C】[S17]。
- **Agent Market Arena**（2510.11695）：即時、多市場的評測。agent 框架造成的行為差異（從激進到保守）比底層模型的差異大；多數 agent 仍然打不過買進持有【C】[S18]。
- **Alpha Arena**（nof1）：Season 1（2025 年 10–11 月，加密貨幣永續合約，每個模型 1 萬美元）由 Qwen3 Max 以約 +22% 獲勝，DeepSeek 第二，超過一半的模型虧損；早期的獲利主要被手續費和過度交易吃掉。Season 1.5（2025 年 11–12 月，美股）只有 Grok 4.20 是正報酬（約 +12.1%），8 個模型中 7 個虧損【C/D：二手報導，未經稽核】[S19][S20]。
- **FinMMEval 2026**（CLEF 工作筆記）：在 TSLA 和 BTC 上做消融實驗，加入「對過去決策的短期反思記憶」後結果一致變差，作者推測它放大了近因偏誤與市場雜訊；相較之下，工具品質（例如預測模型、較好的情緒分析管線）影響比較大【C：只讀到摘要】[S21]。
- **資料污染的證據**：
  - Profit Mirage（2510.07920）：回測的超額報酬在越過模型的知識截止日後就消失【C】[S22]。
  - Lopez-Lira 等（2504.14765）：模型能精確回憶截止日前的經濟數字；就算提示「不要用未來資訊」或遮蔽公司名稱，也擋不住【B/C】[S23]。
  - HindsightBench（2607.18867）：模型「實際的」知識截止日可能比官方公布的早最多 8 個月，各家之間的差距可達 22 個月【C】[S24]。
  - 一篇 2026 年的綜述整理出金融 LLM 評估常見的五種偏誤：look-ahead、survivorship、narrative、objective、cost【C】[S25]。

**綜合判讀【D】**
1. LLM 直接做交易判斷能帶來超額報酬的證據薄弱，而且不穩定。
2. 證據最一致指向的有效因素，是風控和對盤勢的適應。
3. 流程與約束的設計，對結果的影響大於選哪個模型。
4. 短期比賽的排名高度隨機。

對 24 個交易日的比賽來說，這代表要把 LLM 的影響力限制在「有界的主題與因子調整、大盤姿態判斷」，把勝負押在紀律、成本控制和風控上。

### 1.3 各種機制：哪些有效、哪些存疑

| 機制 | 證據 | 判讀【D】 |
|---|---|---|
| 依角色分工（分析師、交易員、風控） | 各框架自述有效【C】；但 FinRobot V2 與 ai-hedge-fund 都把「數字計算」從 LLM 拆給程式【A】 | 真正有用的是「把確定性計算拆出來」，角色扮演本身不是重點 |
| 多空辯論 | 多數決就能解釋多 agent 辯論的大部分增益【B】[S27]；在回答數相同的條件下，辯論並不優於 self-consistency【B】[S28] | 在預算有限時不划算；用 D-Plan 規定的 `counter_evidence` 欄位，在同一個 session 內寫出反方觀點就夠了 |
| 反思與記憶 | 自述有效【C】[S6][S7][S8]；簡單的短期反思反而變差【C】[S21]；能降低風險但報酬略低【C】[S13] | 記憶的事實部分由程式產生；反思要降低頻率、限制條數，而且必須有證據 |
| 程式化風控與確定性計算 | 「風控決定穩健性」【C】[S17]；FINSABER 的結論【B】[S15]；多個專案明定硬閘門【A】[S3][S9] | 最一致的正面訊號，必須採用 |
| 換更大的模型 | Agent Market Arena：框架的影響大於模型【C】[S18]；StockBench：知識題表現不等於交易能力【B/C】[S16] | 模型選擇屬於次要問題；固定一個模型，換取一致性 |

---

## 2. Claude 生態

### 2.1 Claude for Financial Services

- **官方 repo `anthropics/financial-services`（Apache-2.0）**【A】[S51]
  - `agent-plugins`：10 個具名 agent，包括 Pitch、Meeting Prep、Market Researcher、Earnings Reviewer、Model Builder、Valuation Reviewer、GL Reconciler、Month-End Closer、Statement Auditor、KYC Screener。
  - `vertical-plugins`：financial-analysis 核心（含所有資料 connectors）、investment-banking、equity-research、private-equity、fund-admin、operations、claude-for-financial-advisors。
  - `partner-built`：LSEG、S&P Global。
  - `managed-agent-cookbooks`：同一份 system prompt 和 skills，可以裝成 Cowork plugin，也可以部署成 Managed Agent。
- **equity-research 的 skills**：earnings-analysis、earnings-preview、initiating-coverage、thesis-tracker、catalyst-calendar、idea-generation【A】[S51]。
- **MCP connectors**：Daloopa、Morningstar、S&P Global、FactSet、Moody's、MT Newswires、Aiera、LSEG、PitchBook、Chronograph、Egnyte、Box。官方註明多數需要另外向資料商訂閱或取得 API key【A】[S51][S52]。這些以美、歐資料為主，對台股的涵蓋看來有限（未逐一查證）【D】。
- **定位與免責**：官方寫明這些 agent「不做投資建議、不執行交易……所有輸出都等待合格專業人士簽核」【A】[S51]。這和比賽要求「Agent 自主決策」正好相反，所以**只能借鏡結構，不能直接照搬流程**【D】。
- 二手報導指出，2026 年 5 月推出 10 個金融 agent 範本，每個範本包含 skills、connectors 和 subagents【C】[S54]。
- **我們可以借鏡的三個 skill**（本報告讀過它們的 SKILL.md）【A】[S53]：
  - `thesis-tracker`：每個持股記錄論點支柱、3–5 個可證偽的風險、停損觸發條件、更新紀錄和信心等級 → 對應我們的「持股論點記憶」。
  - `catalyst-calendar` → 對應我們的事件日曆：月營收在次月 10 日前公告，Q3 財報在季度結束後 45 天內公告（11/14）【A】[S68]。
  - `idea-generation`：明寫「篩選只產生候選，仍需研究」→ 對應我們由程式產生候選池。
  - 另外觀察到，這些官方 SKILL.md 大多是純文字流程，沒有附腳本，也沒有可判定的門檻；例如 thesis-tracker 沒有定義停損何時觸發。**我們的版本要補上程式可判定的門檻**【D】。

### 2.2 公開的投資類 Skills、Plugins 與 MCP

- **tradermonty/claude-trading-skills**：數十個交易 skills，涵蓋盤勢、核心投組、波段、交易規劃、交易記憶、策略研究；每個 skill 由 SKILL.md、references 和 scripts 組成。README 明說「目標不是把買賣決策外包給 AI」、「不是為全自動交易設計」【A】[S55]。三個值得參考的寫法：
  - `position-sizer`：被描述為「純計算，沒有 I/O」。
  - `drawdown-circuit-breaker`：所有計算都在腳本裡；資料不完整或格式錯誤時一律禁止交易（fail closed）；可以用 `--as-of` 對某一天重新計算，確定性地重現結果。
  - `signal-postmortem`：由腳本記錄 5 日和 20 日的實現報酬，把結果分成真陽性、假陽性、錯過機會、盤勢不符四類；**累積至少 20 個訊號才調整權重**【A：讀過 SKILL.md】。
- **FinMind**：官方 MCP server，用 `uvx finmind-mcp` 啟動；Claude Code 可以用 `/plugin marketplace add FinMind/FinMind-MCP` 加入，再用 `/plugin install finmind-mcp@finmind-official` 安裝。另有 `/finmind` 指令檔，屬於舊式 commands，不是 SKILL.md【A】[S64]。
- **社群做的台股 MCP**：twjackysu/TWSEMCPServer、pyang2045/twsemcp（22 個工具）、narumiruna/twse-mcp、clsung/tw-stock-agent，以及遠端端點 `https://twse-mcp.taux.io/mcp` 等【C：沒有審查程式碼和維護狀況】[S66]。
- **市集品質**：第三方索引指出，2026 年中已有約 2.4 萬個含 skill 或 plugin 定義的 repo，品質參差不齊，也可能占用 context 或帶來安全風險【D】。**建議不要在 `agent_runtime` 安裝第三方 skills，只參考它們的寫法。**

### 2.3 SKILL.md 設計模式

**官方最佳實務【A】[S38]**
- frontmatter 的 `name`：最多 64 字元，只能用小寫字母、數字和連字號，不能含 "anthropic" 或 "claude"。`description`：最多 1,024 字元，用第三人稱，同時寫出「做什麼」和「什麼時候用」。
- **漸進揭露（progressive disclosure）**：啟動時只載入每個 skill 的名稱和描述；skill 被觸發時才讀 SKILL.md；reference 檔案要用時才讀。reference 只往下一層，不要層層引用；超過 100 行的參考檔要在開頭放目錄。腳本是被執行，不是被讀進 context：「只有輸出會消耗 token」。
- SKILL.md 本文控制在 500 行以內。
- **自由度要配合任務的脆弱程度**：容易出錯的步驟用低自由度的寫法，例如「照原樣執行這支腳本，不要改參數」。
- 流程寫成可以複製勾選的 checklist；用「驗證 → 修正 → 再驗證」的回饋迴圈；用「先寫計畫檔 → 驗證計畫 → 再執行」（plan-validate-execute）；驗證腳本的錯誤訊息要具體，最好直接列出有效的選項。
- 腳本要自己處理錯誤，不要把問題丟回給 Claude（solve, don't punt）；參數不要用沒解釋的魔術數字。
- 不要寫會過時的資訊；用語要前後一致；路徑一律用正斜線。
- 先寫評估再寫 skill：至少準備 3 個評估情境，先量沒有 skill 時的表現，再用實際要用的模型測試。

**Claude Code 特有的行為【A】[S39][S40]**
- 支援的 frontmatter 欄位：`disable-model-invocation`、`user-invocable`、`allowed-tools`、`disallowed-tools`、`model`、`effort`、`context: fork`、`paths`、`shell: powershell`、`hooks`、`argument-hint`。
- skill 列表中，`description` 加 `when_to_use` 超過 1,536 字元會被截斷。對話壓縮後，每個已叫用的 skill 只保留前 5,000 token，所有 skill 合計上限 25,000 token。
- 可用變數：`$ARGUMENTS`、`$0`、`$1`、`${CLAUDE_SKILL_DIR}`。
- `` !`指令` ``（dynamic context injection）會在 Claude 看到 skill 之前先執行指令，把輸出貼進 skill 內容。**指令只要失敗，整個 skill 的叫用就會中止。**
- **在 `-p` 模式下，提示字串只能用一個 `/skill`，其餘文字都當成參數**；其他 skills 要靠模型在執行過程中自行載入。`context: fork` 的 skill 在 `-p` 下會等子 agent 跑完才繼續。

**對我們的含意【D】**
- 入口 skill 用 `/daily-decision <run_dir> <mode>` 叫用，並用 `!` 注入「研究資料包摘要」和「規則參數表」，不要讓 Claude 自己去讀大檔。注入用的腳本**永遠要以 exit 0 結束**，出錯時改為輸出錯誤 JSON；否則整個 skill 會被中止。
- 規則數字只寫在 `rules.yaml`。skill 裡要用到時，透過注入，或讀「由程式產生、附雜湊值的 `reference/rules.generated.md`」。
- 其他 6 個 skills 設 `user-invocable: false`：不出現在 `/` 選單，但 Claude 仍然可以使用。入口 skill 要明確列出使用順序，避免模型漏載。
- 不使用 `context: fork`：子 agent 會再吃一份 context，以 Pro 額度來說不划算。
- **不要要求模型「輸出內部推理過程」。** Opus 5.5 可能以 `reasoning_extraction` 類別拒答【A】[S37]。改成要求「簡短的推論依據」欄位。

### 2.4 用 `claude -p` 定時執行：認證、條款、額度、旗標

**認證【A】[S42][S40]**
- `claude setup-token` 會產生一年期的 OAuth token，需要 Pro、Max、Team 或 Enterprise 方案。這個 token 只能用來呼叫模型，不能用 claude.ai 的 connectors 或 Remote Control；本機設定的 MCP server 仍然可用。
- **認證的優先順序**：`ANTHROPIC_AUTH_TOKEN` → `ANTHROPIC_API_KEY`（文件寫明「在 `-p` 模式下，只要有設定就一律使用」）→ `apiKeyHelper` → `CLAUDE_CODE_OAUTH_TOKEN` → … 因此 **runner 一定要把前兩個環境變數清掉**，否則會改用 API 計費，或因 key 失效而失敗。
- `--bare` 不讀 OAuth，也不讀 `CLAUDE_CODE_OAUTH_TOKEN`。文件說 `--bare` 是腳本呼叫的建議模式，而且「**未來版本會成為 `-p` 的預設**」。所以**要鎖定 CLI 版本**：`DISABLE_AUTOUPDATER=1` 只停止背景自動更新；`DISABLE_UPDATES` 會封鎖所有更新途徑；也可以用 `claude install <版本>` 固定版本【A】[S50]。
- `claude auth status` 會輸出 JSON，其中 `authMethod` 應該是 `oauth_token`，可以當作執行前的檢查。

**使用條款【A＋D】[S43]**
- 原文重點：
  - 訂閱方案的 OAuth「是為了支援一般使用 Claude Code 與其他 Anthropic 原生應用程式」。
  - 「Pro 與 Max 方案公布的用量上限，是以一般的個人使用 Claude Code 與 Agent SDK 為前提」。
  - 開發者若要做產品或服務（包括用 Agent SDK 做的），應該使用 API key；不能代替使用者轉送 Free、Pro、Max 的憑證。
- 本報告的解讀【D】：一個人用自己的訂閱、執行官方原版的 Claude Code、每天自動跑 2 次給自己用，符合「一般個人使用」的描述。要避免的做法：用 Python Agent SDK 搭配訂閱 token、隊員之間共用 token、高頻率執行。這只是解讀，不是法律意見。

**額度【A＋C】[S49][S45][S58]**
- 「Claude 與 Claude Code 共用同一份額度」；Pro 有 5 小時的 session 上限和每週上限。如果在回應途中碰到上限，會出現「Usage limit reached · wrapping up」，只把目前這一步做完。
- 官方沒有公布每個時段能用幾次。第三方說法（例如 2026 年 5 月額度加倍）都**未經證實**【C】。**一定要實測。**
- Pro 的 `default` 模型從 v2.1.280 起是 **Opus 5.5**（之前是 Sonnet 5）；5.5 系列的 effort 預設為 `medium`【A】[S45]。
- **`--fallback-model` 只在主模型過載或無法使用時切換。認證、計費、rate limit 這類錯誤「永遠不會觸發切換」**；切換也只維持在當下這一輪，鏈最多 3 個模型【A】[S45]。所以「額度用完」必須由程式自己的備援規則處理。

**結構化輸出【A】[S40][S44]**
- `--output-format json --json-schema <schema>` 的結果放在 `structured_output` 欄位。Claude Code 會在 session 裡加入一個隱藏的 `StructuredOutput` 工具，用 JSON Schema draft-07 驗證；不符合就要求 Claude 重寫，超過重試上限會回傳 `error_max_structured_output_retries`，或乾脆沒有 `structured_output` 欄位。所以**使用前一定要先確認欄位存在**。`format` 關鍵字只當註解，不會被驗證。
- Claude 可以先用工具（例如 Bash 執行我們的檢查腳本），最後才交出結構化輸出【A】[S44]。
- Windows 的指令列長度上限約 32,767 字元。如果 schema 帶了大量 enum，以字串傳給 `--json-schema` 可能超過上限，要控制大小【D】。

**權限與安全【A】[S40][S41]**
- 從 v2.1.302 起，沒有指定權限模式的 `-p` 執行會以 Manual 模式開始。`--permission-mode dontAsk` 會拒絕所有沒被允許的動作；`--permission-prompts none`（v2.1.259 以上）會告訴 Claude 沒有人能核准，不要重試被拒絕的動作；`--tools` 限制內建工具；`--disallowedTools "mcp__*"` 移除所有 MCP 工具。
- **沒有加 `--bare` 時，就算是沒被信任的資料夾，`-p` 也會執行專案 `.claude/settings.json` 裡的 hooks、連上 `.mcp.json` 的 server**。所以 `agent_runtime` 必須保持乾淨。
- `--max-turns`：達到上限時以錯誤結束。`--max-budget-usd`：依據客戶端估算的金額，在訂閱模式下是否有作用需要實測。用 SIGTERM 中止時以 143 結束，而且不會留下結果，所以最好讓 `--max-turns` 先把執行結束。從 stdin 傳入的內容上限 10MB。
- 第三方的 cron 指南（2026-09）建議：每次執行存一份 JSON、stderr 另存一份、最後一行記 exit code，並以 exit code 作為告警依據；也提醒 Claude Code 不會自動重試失敗的排程【D】[S56]。

**雲端排程（Cloud scheduled tasks，原名 routines）【A】[S47][S48]**
- Pro 可用；最短間隔 1 小時；每次從 GitHub 重新 clone，沒有本機檔案；預設網路只開放一份允許清單；執行會消耗訂閱額度。
- 建議**只當 P3 的可選災備方案**：本機壞掉時，可以從 GitHub 上的程式和資料再跑一次。

### 2.5 Windows 工作排程器實務清單【D】

- 排程只呼叫一個入口：venv 中 `python.exe` 的絕對路徑加上 `-m agent.run_daily`；「起始位置」設成專案根目錄。
- 勾選「喚醒電腦執行此工作」，並在電源計畫中允許喚醒計時器；勾選「錯過排定時間後盡快執行」；設定「工作失敗時每 10 分鐘重新啟動，最多 3 次」和「執行超過 N 分鐘就停止」。
- 用鎖檔避免重疊執行，例如 19:45 的工作和它的補跑、05:30 的工作和 07:30 的檢查。
- 環境變數由 runner 從 `.env` 載入，不要依賴使用者的 profile；runner 要明確刪除 `ANTHROPIC_API_KEY` 和 `ANTHROPIC_AUTH_TOKEN`。
- 用 claude 執行檔的絕對路徑；每次把 `claude --version` 和 `claude auth status` 的結果寫進 log。
- **冒煙測試**：19:30 和 05:15 先跑一個極小的 `claude -p`（`--max-turns 1`，請它回覆 OK）。失敗就直接改用備援規則並發出通知。
- 在 Windows 上，Claude Code 透過 Git for Windows 的 Git Bash 提供 Bash 工具；沒裝 Git for Windows 時改用 PowerShell 工具【A】[S50]。skill 和 allowed 規則裡的路徑一律用正斜線。

---

## 3. 設計模式

### 3.1 結構化輸出加上驗證迴圈

```
研究資料包（程式）──► claude -p /daily-decision（單一 session）
                        │ 第 1 層：每次執行產生的 JSON Schema（enum、整數 bp）→ 不符合時 Claude Code 自動要求重寫
                        │ 第 2 層：Claude 執行 validate_decision、check_portfolio、active_share → 修正（最多 3 輪）
                        ▼
                   structured_output
                        │ 第 3 層：獨立風控閘門（程式從頭重算，不相信 LLM 的自我檢查）
              不合規 ───┤──► claude -p --resume <session_id>「只送錯誤碼摘要」（最多 2 次）──► 仍不合規 → 備援規則
                        ▼
                  D-Plan 組裝（程式）→ schema 驗證 → 指南 8 項自我檢查 → 上傳
```

- **第 1 層（schema）**【A＋D】：
  - 每次執行由程式產生 `decision.runtime.schema.json`：`ticker` 的 enum 是 150 檔標的池；`fact_ids` 的 enum 是當天的事實代號；`target_weight_bp` 是 0–2500 的整數，`multipleOf: 50`；regime、stance、posture 都用 enum；文字欄位設 `maxLength`。
  - 權重用整數 bp，可以避開浮點數做 `multipleOf` 判斷時的誤差。
  - 跨欄位的規則（例如「2330 上限 25%、其他 10%」「推論代號必須存在」）schema 寫不出來，交給第 2、3 層。
  - schema 太大時（見 2.4 的 Windows 指令列上限），先把事實代號的 enum 拿掉，改由驗證器檢查。
- **第 2 層（session 內工具）**【A：官方建議 plan-validate-execute 與詳細錯誤訊息】[S38]：Claude 先把決策寫到 `scratch/decision.json`，執行驗證，根據錯誤修正，最多 3 輪。錯誤格式統一為 `{code, path, value, expected, hint}`，hint 直接列出可用的選項。
- **第 3 層（外部閘門）**：用官方公式模擬委託，扣掉手續費和證交稅，再檢查現金緩衝、posture、Active Share、主題占比、換手率、決策覆蓋、funding_for 缺口，以及敘述中的數字是否出現在被引用的事實裡。
  - 證據：Huang 等人（ICLR 2024）發現，沒有外部回饋的自我修正不可靠，有時反而變差【B】[S28]；所以回饋一定要是程式算出來的錯誤，不能只是請模型「再檢查一次」。
- **機械性修正交給程式，判斷性修正才請 LLM 重做**【D】：
  - 程式可直接處理：權重四捨五入到 50bp 格點、等比例縮放以符合現金區間、超過上限的部分按比例分給其他持股、低於 no-trade band 的小額交易歸零。
  - 交給 LLM 重做：檔數超過 30 時刪哪檔、不足 20 時補哪檔；posture 和委託方向矛盾；Active Share 不足時要降低哪個重疊持股。
  - 程式的每一筆調整都記進 run log。如果調整幅度超過門檻（例如權重 L1 距離大於 5% NAV），就當作驗證失敗、請 LLM 重做，以維持「決策由 Agent 產生」的完整性。
- **重試時用 `--resume <session_id>`**：只送錯誤碼摘要，不必重送整份資料包。這樣省 token，修正也能延續原本的推理脈絡【A：resume 功能 S40；D：省 token 是推論】。

### 3.2 確定性風控層：LLM 提議、程式裁決

- **先例**：ai-hedge-fund 寫明「部位大小與下單由確定性程式決定，風險限制是 agent 不能越過的硬閘門」【A】[S9]；FinRobot V2 由程式算出所有數字【A】[S3]；tradermonty 的熔斷器在資料不完整時一律禁止交易【A】[S55]；AI-Trader 發現「風控決定穩健性」【C】[S17]。
- **比賽的硬限制和我們的緩衝**：現有設計文件 §5.4 已經涵蓋，包括 20–30 檔、2330 ≤25%、其他 ≤10%、現金 0–25%、posture 承諾、Active Share ≥15%、只能交易標的池、整股、不能超賣、決策覆蓋、funding_for。
- **建議再加上的檢查**【D】：
  - **資料不完整時禁止開新部位（fail closed）**：例如資料包缺 `prev_settlement`、缺價格、主動 ETF 持股過期。這時不建立新風險，改成續抱或用備援規則。
  - **回撤熔斷**：事先在 `strategy.yaml` 寫好，例如 NAV 從高點回落超過 X%，或連續 3 天累計虧損超過 Y%，就強制 stance 不能高於 neutral，並縮小調整預算。這屬於規則允許事先設定的「風險偏好」參數。
  - **保留原意的修正**：例如宣告 posture 是 `hold` 時，程式等比例縮放買賣金額，讓 |淨買超| ≤ 2% NAV 減去緩衝，而不是改掉 LLM 的宣告。
  - **均價與昨收的落差緩衝**：股數用昨收算，實際卻以當日均價成交。現金下限可設為「1.5% 與 k 倍預期落差取較大者」。
  - **單一規則庫**：Claude 呼叫的檢查工具和最後的閘門共用同一套規則程式碼，但閘門要從 D-Plan 從頭重算，不採信 LLM 自己回報的檢查結果。

### 3.3 多 agent 辯論 vs 單一 agent：Pro 額度下的成本效益

**證據**
- Debate or Vote（NeurIPS 2025）：多 agent 辯論的增益大多可以用多數決解釋；理論上，單純的辯論不會提高預期正確率【B】[S27]。
- Huang 等人（ICLR 2024）：在回答數相同的條件下，多 agent 辯論並不優於 self-consistency【B】[S28]。
- MAST（NeurIPS 2025）：多 agent 系統的失敗，大多出在系統設計和 agent 之間的協調失誤【B】[S29]。
- Anthropic 自述：多 agent 系統用的 token 約是一般對話的 15 倍、單一 agent 約 4 倍；在 BrowseComp 評測中，token 用量就解釋了 80% 的績效差異。多 agent 適合可以平行展開的廣度研究；需要共享 context、彼此高度依賴的任務「目前不適合」【C】[S30]。
- Cognition：主張共享完整 context、由單一執行緒的 agent 完成任務會比較可靠【D】[S31]。
- 框架設計的影響大於模型【C】[S18]；增加架構複雜度不是答案【B】[S15]。

**粗估【D】**
- 我們每天要處理約 30 檔持股加 20 檔候選，共 50 檔。照 TradingAgents 的做法，每次執行大約需要 50 × 11 ≈ 550 次 LLM 呼叫；單一 session 只需要 10–30 輪。兩者相差一到兩個數量級。
- Pro 的額度要同時支撐每天 2 次執行和使用者自己的開發工作，多 agent 版本不可行。

**建議【D】**
1. 用單一 agent、單一 session。在同一份輸出中，每筆推論都必須寫 `counter_evidence`，大盤判斷也要寫一段反方證據；D-Plan 本來就要求這兩項。
2. 等額度實測後再考慮（P3）：
   - 只在清晨版加一個便宜的「驗證者」：用 Sonnet 加低 effort，只檢查陳述和事實是否相符，不做辯論。
   - 只對 market_view 做 self-consistency：跑 3 次小呼叫，regime 用多數決。

### 3.4 跨日記憶與反思

**證據**
- 自述有效：FinMem、FinCon、FinAgent、TradingAgents【C】[S1][S6][S7][S8]。
- 簡單的短期反思記憶反而讓績效變差【C】[S21]；反思記憶能降低風險，但報酬略低【C】[S13]。
- 同一屆 FinMMEval 的另一篇參賽報告觀察到，沒有記憶的 agent 會連續好幾天重複同樣的錯誤判斷；這和上一點的結論並不衝突，兩者的架構不同【C】[S21]。
- tradermonty 規定至少累積 20 個訊號才調整權重【A】[S55]。
- 沒有外部訊號的自我反省不可靠【B】[S28]。

**設計【D】**
- **第 1 層：事實記憶（程式產生）** `memory/journal.jsonl`
  - 每天記錄：regime、stance、posture、權重、成交、成本、成交價和昨收的落差、NAV、日報酬與累積報酬。
  - 對照基準：加權指數、0050、150 檔等權組合。
  - 歸因：各持股的貢獻、**LLM 調整的損益（最終組合減基準組合）**。
  - 執行紀錄：是否用了備援規則、重試次數、token 用量。
- **第 2 層：持股論點（LLM 寫、程式存）**：參考官方 thesis-tracker [S53]，每檔持股記錄建倉日、一兩句論點、對應的因子支柱、**程式可判定的出場條件**（例如「最新月營收年增 < 0」「20 日相對強弱落在最後 20%」「外資連 5 日賣超 > X」），以及檢視日。程式每天判定出場條件，觸發旗標放進研究資料包。這樣可以減少頻繁換股，賣出也有清楚的理由。
- **第 3 層：教訓（每週一次，週五晚上或週末）**
  - 最多 8 條。每條都要有證據期間（至少 5 個交易日）、指標、到期日（2 週）和信心。
  - 統計數字（例如各因子近 N 天的 IC 和命中率）由程式算，LLM 只負責寫成文字，並提出有界的參數微調。
  - 樣本不足 N 筆就不調參數。改參數等於改程式版本，要更新 `code_version` 並在 `agent_metadata` 揭露（Slack 10/22 已確認可以在比賽中調整，但要揭露）。
- **注入原則**：每次只把 1k token 以內的摘要注入研究資料包，不要塞完整歷史。
- **清晨版以保底版為錨**：清晨的執行要先讀保底版決策，偏離時必須用隔夜的新事實說明原因。

### 3.5 評估與回測陷阱

| 陷阱 | 說明 | 對策【D】 |
|---|---|---|
| LLM 記憶污染 | 模型會記得截止日前的實際結果，提示或遮蔽都擋不住；實際截止日也可能比官方說的早【B/C】[S22][S23][S24] | 不要用歷史資料回測 LLM 的決策；10/23–10/26 的乾跑只用來測流程，不當作有超額報酬的證據 |
| 資料公布時點（point-in-time） | 月營收在次月 10 日前公告；Q3 財報在季度結束後 45 天內公告【A：證券交易法第 36 條】[S68]。2026 年的期限是 11/14（週六），是否順延待確認 | 每筆事實記錄 `content_as_of` 和 `available_at`，只能使用 `available_at ≤ run_started_at` 的事實；不要使用事後修正過的數字 |
| 標的池選樣偏誤 | 150 檔是依 2026 年 7 月底市值選出的，用這份名單做歷史因子回測，會偏向事後的贏家 | 因子回測的結果打折看；權重保持簡單 |
| 回測窗口太短、標的太少 | 會誇大成效：FINSABER 的結論【B】[S15]；TradingAgents 的 Sharpe 高達 5–8【C】[S2] | 不追求漂亮的回測數字 |
| 成本與成交 | 一買一賣約 0.585%；股數用昨收算，實際以當日均價成交；Alpha Arena 早期的獲利被手續費吃掉【C】[S19] | 設換手上限、no-trade band、現金緩衝 |
| 過度挖掘資料 | 只有幾個月的資料卻有很多參數可以調 | 因子權重接近等權，並事先固定 |
| 基準 | — | 同時比較加權指數、0050、150 檔等權組合，以及沒有 LLM 調整的基準組合 |
| 排名雜訊 | 24 天的排名高度隨機；淨值相同時比 MDD | 用 MDD 控制當成次要目標 |
| 只看損益 | — | 另外追蹤驗證一次通過率、重試次數、備援規則使用率、一致性、token 用量、執行時間 |

### 3.6 一致性與可重現性

**事實**
- Messages API 文件寫明：「Claude Opus 4.6 之後發布的模型不支援設定 temperature」（只接受 1.0），而且「即使 temperature 設為 0，結果也不會完全確定」【A】[S36]。
- Opus 5.5 一律啟用思考，深度由 effort 控制，預設 `medium`【A】[S37]。
- 推論伺服器的批次大小會變動，這是結果不確定的原因之一（Thinking Machines，2025）【C：讀的是二手摘要】[S35]。
- Wang & Wang（2025）：彙總 3–5 次執行的結果，可以大幅提高一致性【C】[S32]。
- Chon 等人（2025，Finance Research Letters）：對 ChatGPT 與 Claude 而言，重複提問、改寫提問、改 system prompt 都會造成統計上顯著的差異；建議只保留在多次執行中反覆出現的標的【B】[S33]。
- DFAH（2026）：比較重跑結果時，要分清楚比的是「決策」還是「工具呼叫序列」，並保存每次執行的完整紀錄。同一設定下，決策一致的比例可以有 84%，工具序列一致卻只有 26%【C】[S34]。

**做法【D】**
1. **能固定的全部固定**：完整的 model ID（不要用 alias）、effort、CLI 版本、skills 與 prompt 的 commit、schema 版本、研究資料包的雜湊值。這些都寫進 `agent_metadata` 和 run log。
2. **縮小決策空間**：候選短名單由程式產生；用 enum；權重用 50bp 格點；限制每天新增和剔除的檔數；設 no-trade band 和換手上限。
3. **有界調整**：最終權重 = 投影（基準 + 調整），而且 Σ|調整| ≤ B。所以同一份資料包跑兩次，權重的 L1 距離大約不超過 2B（投影前的上界），**這個上界可以直接拿給評審看**。
4. **錨定**：清晨版錨定在保底版；今天的決策錨定在昨天的持股（換手上限）。
5. **輸入固定排序**：ticker 和事實都依固定順序排列，讓同一份資料包產生完全相同的 prompt。
6. **可選**：只對便宜的部分（regime）做多數決，前提是額度量測後允許。
7. **重跑工具**：`python -m agent.replay --run <dir> --n 3`，計算 regime 一致率、持股 Jaccard 係數、權重 L1 距離、委託方向一致率。比賽結束後額度有空時再跑，作為決賽的證據。
8. **文字縮短並固定格式**：`logic` 限制在 120 字以內，依固定格式引用事實，減少敘述上的變異。

---

## 4. 台股資料工具評估

| 來源 | 與我們相關的涵蓋範圍 | 可靠度 | 流量與限制 | 授權 | 建議 |
|---|---|---|---|---|---|
| **證交所 OpenAPI**（`https://openapi.twse.com.tw/v1`） | 個股日成交 `STOCK_DAY_ALL`、本益比／殖利率／淨值比 `BWIBBU_ALL`、大盤 `MI_INDEX`、融資融券 `MI_MARGN`、上市月營收 `t187ap05_L`、重大訊息 `t187ap04_L`、暫停交易 `TWTAWU`、處置股 `punish`、休市日 `holidaySchedule` 等【A】[S61] | 官方；多數是「最新一日」的快照，歷史資料要另外取 | 沒有查到官方公布的數字 | 政府資料開放授權，加上證交所網站使用條款【A】 | **每日必經的主要來源** |
| **證交所網站 JSON**（`www.twse.com.tw/rwd/...`，例如三大法人 T86、指定日期的全市場行情） | 歷史資料、指定日期查詢 | 官方網站，但不是正式 API，路徑和欄位可能改版 | 社群經驗是請求太快會被暫時封 IP，**沒有查到官方數字**【D】；每次請求間隔幾秒並做快取 | 以網站條款為準 | 回補歷史資料、取得三大法人的個股明細；本報告沒有逐一驗證這些端點 |
| **櫃買中心 OpenAPI**（`https://www.tpex.org.tw/openapi/v1`） | 上櫃行情 `tpex_mainboard_daily_close_quotes`、本益比 `tpex_mainboard_peratio_analysis`、三大法人 `tpex_3insti_*`、融資券 `tpex_mainboard_margin_balance`、上櫃月營收 `mopsfin_t187ap05_O`【A】[S62] | 官方 | 沒有公告 | 依櫃買中心條款 | **每日必經** |
| **期交所 OpenAPI**（`https://openapi.taifex.com.tw/v1`） | 期貨每日行情 `DailyMarketReportFut`（含交易時段欄位）、三大法人期貨與選擇權、大額交易人未沖銷部位【A】[S63] | 官方 | 沒有公告 | 依期交所條款 | **夜盤資料什麼時候公布要實測**，05:30 可能還沒有 |
| **公開資訊觀測站（MOPS）** | 月營收、重大訊息、財報 | 官方，但網站常改版，爬取容易壞 | — | — | 月營收優先用證交所、櫃買的 OpenAPI（`t187ap05_L`、`mopsfin_t187ap05_O`） |
| **證交所 e添富＋各投信官網** | 主動式 ETF 的每日完整持股，在淨值結算後公布【C：媒體報導】[S67] | 官方或發行人 | — | — | Active Share 檢查的資料來源；主辦方以「當日最新公告」為準 |
| **FinMind API** | 75 種以上的資料集：股價、還原股價（Backer 以上）、三大法人、融資券、月營收、本益比與淨值比、期貨、美股、美債、油價、匯率【A】[S64] | 第三方彙整；官方聲明不保證正確性，建議關鍵用途要和原始來源核對【A】 | 免費 300 次／小時，**註冊後 600**；Backer 1,600、Sponsor 6,000、Sponsor Pro 20,000；超過上限回傳 402；短時間大量 4xx 會**封 IP 30 分鐘**【A】 | **Free、Backer、Sponsor 都限非商業用途**；不得對外再散布；對外使用要標示原始資料機關【A】 | 回補 120 日歷史、交叉核對；D-Plan 的 authority 照實填 `vendor`。比賽有獎金、主辦方是銀行，算不算非商業用途，請自行判斷或來信 FinMind 確認 |
| **FinMind MCP、`/finmind` 指令** | 用自然語言查 FinMind【A】[S64] | 同上 | 同上 | 同上 | 開發期探索用，不放進每日流程 |
| **Twinkle Hub**（`hub.twinkleai.tw`） | 7 個國家與地區的政府開放資料，其中台灣 data.gov.tw 約 5.3 萬個資料集；美國部分有 FRED 和 SEC EDGAR；**頁面沒有提到台股行情**【A】[S65] | — | 免費 50 credits／5 小時、每週 200；Pro 方案尚未定價【A】 | 依各資料集授權 | **和每日決策無關，可以結案。** data.gov.tw 上也有部分證交所、櫃買資料集，理論上可能間接查到，但時效與完整性未知【D】 |
| **社群的證交所 MCP** | 包裝證交所 OpenAPI [S66] | 非官方，維護狀況不確定 | 同證交所 | 各自不同 | 不使用；自己寫的資料蒐集程式已經涵蓋 |

**國際行情**（費半、台積電 ADR、美債殖利率、布蘭特原油、美元兌台幣）：屬於 vendor 類來源（例如 FinMind 的國際資料、Yahoo 等），本報告沒有深入評估各家的可靠度。建議**每個數字至少有兩個來源交叉核對**，抓不到時在推論裡註明「資料缺漏」並偏向保守，這也是現有設計文件的原則。

**原則【D】**
1. 每日必經的流程不要經過 MCP：MCP 多了一層，會讓 `sources` 的出處和時點不清楚，也增加安全面。
2. 每筆資料存快照，記錄網址、`content_as_of`、`available_at` 和雜湊值。
3. D-Plan 的 `authority` 照實填寫實際抓資料的來源。例如從 FinMind 抓的股價要填 `vendor`，不能寫成 `twse`。

---

## 5. 具體建議

### 5.1 現在採用 vs 延後

| 項目 | 10/26 最小可用版 | 理由 |
|---|---|---|
| 單一 session 的 `claude -p`，以 `/daily-decision` 為入口 | **採用** | 成本與可靠度 |
| 7 個 skills | **採用精簡版**：daily-decision、competition-rules、portfolio-optimizer、dplan-validator 先做完整；taiwan-equity-research 精簡；active-share-checker 先有計算工具加簡版說明；strategy-doc 要在 10/24 前完成 | 先保證能繳交 |
| 每次執行產生 schema（enum、整數 bp） | **採用** | 在輸出端就擋掉打錯的代號 |
| action、no_trade、orders、IDs、observations 由程式推導 | **採用** | 減少 LLM 出錯的地方 |
| 數字一致性檢查（regex 版） | **採用** | 防止「敘述和數字對不起來」 |
| 基準組合加有界調整；備援規則就用基準組合 | **採用** | 一致性、備援、額度三者兼顧 |
| 用 `--resume` 回饋重試，最多 2 次 | **採用** | 省 token |
| 晚間保底版＋清晨錨定增量 | **採用** | 現有設計再加上錨定 |
| journal（程式產生，先做最少欄位） | **採用** | 決賽素材，也是之後記憶的基礎 |
| 鎖定版本、登入檢查、冒煙測試、鎖檔、逾時 | **採用** | 漏交是最貴的失敗 |
| 官方 OpenAPI 加快照雜湊 | **採用** | 可追溯 |
| 用 FinMind 回補 120 日歷史（一次性） | **採用** | 注意授權條款 |
| 自動抓主動 ETF 持股計算 Active Share | P2（10/31） | P1 先手動或半自動抓前 15 大，再由程式計算 |
| 持股論點與出場條件 | P2 | 降低換股頻率 |
| 每週教訓 | P3 | 需要先累積樣本 |
| 多 agent 辯論、TradingAgents | **不做** | 見 3.3 |
| subagents、`context: fork` | **不做** | 額度 |
| self-consistency（N=3） | P3 | 先量額度 |
| 小模型驗證者 | P3 | 先量額度 |
| MCP（FinMind、證交所、Twinkle Hub） | **不進每日流程** | 出處追溯與安全 |
| 新聞 | P3 | 雜訊多，而且要附 `archive_url` |
| 用 Hooks 做閘門（Stop、PreToolUse） | 可選 P3 | 外部迴圈已經足夠 |
| 雲端排程災備 | 可選 P3 | 沒有本機檔案，消耗同一份訂閱額度 |
| Gemini 備援（用 GCP Token Credit） | P3 | Gemini 應該可用。**Claude on Vertex 是否能用這份 credit 不確定**：Google 新創方案的頁面說一般 credit 用於 Gemini 和開放模型，合作夥伴的模型要另外的額度【C】[S60] |
| 用歷史資料回測 LLM | **不做** | 記憶污染 |
| 不含 LLM 的因子回測 | 有空再做 | 注意 150 檔的選樣偏誤 |
| 重跑一致性測試 | 比賽結束後 | 那時額度有空 |

### 5.2 對現有設計文件的修改建議

1. **研究資料包**：原本的目標是「≤4 萬 token」，改成「注入摘要 ≤1.2 萬 token，完整檔案留在磁碟上，需要時再 Read 或 grep」（漸進揭露）【A：S38；D】。
2. **`decision.json`**：拿掉 `action`（改由程式從現有持股和目標股數推導）；權重改成 `target_weight_bp` 整數；新增 `sell_motive`（`none`、`signal`、`funding`、`both`），程式依據實際的資金缺口決定是否填 `funding_for`；`no_trade` 由程式判定，但仍要引用推論。
3. **新增基準組合與調整預算**：新增 `baseline.json`，並在 `strategy.yaml` 加入調整預算 B，依 stance 分級。B 是設計參數，例如中性時 L1 距離 0.30，也就是最多搬動 15% NAV；要事先寫好，修改時換版本。**備援規則直接採用 baseline。**
4. **重試方式**：改成 `--resume <session_id>`，只附錯誤碼摘要。
5. **`--fallback-model`**：可以保留，但它不處理額度用完。另外要寫一段判斷：從結果或 `system/api_retry` 事件的 `error` 欄位（例如 `rate_limit`、`billing_error`）辨識失敗類型，直接改用備援規則【A】[S40]。
6. **runner**：清除 `ANTHROPIC_API_KEY` 和 `ANTHROPIC_AUTH_TOKEN`；記錄 `claude --version` 和 `claude auth status`；在 Agent 專用的設定中設 `DISABLE_UPDATES=1`（或至少 `DISABLE_AUTOUPDATER=1`），並用 `claude install 2.1.296` 固定在已驗證的版本【A】[S50]。
7. **模型**：Pro 的 `default` 現在是 Opus 5.5。用 `--model` 指定完整 ID，`--effort` 明確寫出。**保底版和正式版用同一個模型和 effort**，對一致性比較好。如果實測額度不夠，再兩次都改用 Sonnet 5.5，不要一次用 Opus、一次用 Sonnet。
8. **Twinkle Hub 的評估可以結案**：它不涵蓋台股行情。
9. **schema 的傳遞方式**：用 Python `subprocess` 以 list 參數傳入，大小控制在約 25KB 以內；超過的話，事實代號的 enum 改由驗證器檢查。
10. **新增冒煙測試**：除了 07:30 和 08:15 的檢查，再加 19:30 和 05:15 的冒煙測試（見 2.5）。
11. **提示用語**：skill 裡不要寫「輸出你的完整思考過程」，改寫成「列出推論依據（簡短）」，避免 Opus 5.5 以 `reasoning_extraction` 拒答【A】[S37]。

### 5.3 10/23–10/26 時程（對照現有 P0、P1）

| 日期 | 必做 | 完成標準 |
|---|---|---|
| 10/23（五） | `decision.schema`（執行期 enum 版）、`validate_decision`、`check_portfolio`（官方公式、費稅、現金）；**基準組合與備援規則用同一個引擎** | TEAM_042 範例通過；TEAM_043 範例的 3 個錯誤都被抓到；用 10/22 收盤資料從全現金算出首日建倉 |
| 10/24（六） | 資料蒐集（證交所、櫃買、期交所 OpenAPI，加上 FinMind 回補）、研究資料包與摘要注入腳本；**strategy-doc 產出並上傳**（P0） | 研究資料包有雜湊值，摘要 ≤1.2 萬 token；策略文件的 PDF 已上傳 |
| 10/25（日） | 7 個 skills 初版、`agent_runtime/CLAUDE.md`、`claude_runner`（旗標、resume 重試、錯誤分類、log）；用 10/22 的資料端到端乾跑 3 次 | 量出每次執行的 token 用量和額度百分比；三次結果的持股 Jaccard 和權重 L1 距離都有紀錄 |
| 10/26（一） | D-Plan 組裝、8 項自我檢查、Active Share 簡版；設定 Windows 排程；**19:30 開窗後立刻送出保底版** | 平台檢核通過；依檢核結果修正後重新送出 |

### 5.4 `claude -p` 呼叫與 runner 要點

以下示意的是 Python runner 組出來的參數；旗標名稱已和官方 CLI 文件核對過 [S41]，實際值依專案調整：

```text
claude -p "/daily-decision runs/2026-10-27/final final"
  --model claude-opus-5-5 --effort medium          # 或兩次都用 claude-sonnet-5-5；不要混用
  --output-format json --json-schema <runtime schema 字串>
  --tools "Read,Write,Bash"
  --allowedTools "Read" "Bash(<venv python> -m agent.tools.*)"   # 寫入路徑限制依 permission 規則實測
  --permission-mode dontAsk --permission-prompts none
  --setting-sources project --strict-mcp-config --disallowedTools "mcp__*"
  --max-turns 30
  --fallback-model claude-sonnet-5-5                # 只處理過載，不處理額度
```

- **環境變數**：`CLAUDE_CONFIG_DIR=<agent 專用>`、`CLAUDE_CODE_OAUTH_TOKEN=<一年期 token>`；**移除** `ANTHROPIC_API_KEY` 和 `ANTHROPIC_AUTH_TOKEN`。
- **結果判斷**：exit code 為 0、`subtype == "success"`，而且 `structured_output` 存在，三者都成立才算成功；其他情況一律交給閘門處理或改用備援規則【A】[S44]。
- **紀錄**：完整的 JSON 結果（含 `usage`、`total_cost_usd` 估算值、`session_id`、`num_turns`）、stderr、exit code、CLI 版本、研究資料包雜湊值。

### 5.5 decision schema 建議（給 LLM 的輸出，不是 D-Plan）

```json
{
  "type": "object", "additionalProperties": false,
  "required": ["mode", "market_view", "inferences", "positions", "self_check"],
  "properties": {
    "mode": {"enum": ["prelim", "final"]},
    "market_view": {
      "type": "object", "additionalProperties": false,
      "required": ["basis_fact_ids", "regime", "stance", "net_exposure_intent", "cash_bp_range", "logic", "counter_evidence", "confidence"],
      "properties": {
        "basis_fact_ids": {"type": "array", "minItems": 2, "items": {"enum": ["<當日市場事實代號…>"]}},
        "regime": {"enum": ["risk_on", "neutral", "risk_off"]},
        "stance": {"enum": ["aggressive", "neutral", "defensive"]},
        "net_exposure_intent": {"enum": ["increase", "hold", "reduce"]},
        "cash_bp_range": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "integer", "minimum": 0, "maximum": 2500}},
        "logic": {"type": "string", "maxLength": 300},
        "counter_evidence": {"type": ["string", "null"], "maxLength": 200},
        "confidence": {"enum": ["low", "mid", "high"]}
      }
    },
    "inferences": {"type": "array", "maxItems": 40, "items": {
      "type": "object", "additionalProperties": false,
      "required": ["key", "fact_ids", "logic", "counter_evidence"],
      "properties": {
        "key": {"type": "string", "pattern": "^inf_[a-z0-9_]{1,24}$"},
        "fact_ids": {"type": "array", "minItems": 1, "items": {"enum": ["<當日事實代號…>"]}},
        "logic": {"type": "string", "maxLength": 160},
        "counter_evidence": {"type": ["string", "null"], "maxLength": 120}
      }}},
    "positions": {"type": "array", "items": {
      "type": "object", "additionalProperties": false,
      "required": ["ticker", "target_weight_bp", "inference_keys", "sell_motive"],
      "properties": {
        "ticker": {"enum": ["<150 檔代號…>"]},
        "target_weight_bp": {"type": "integer", "minimum": 0, "maximum": 2500, "multipleOf": 50},
        "inference_keys": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "sell_motive": {"enum": ["none", "signal", "funding", "both"]}
      }}},
    "self_check": {"type": "object", "properties": {"validator_passed": {"type": "boolean"}, "iterations": {"type": "integer"}}}
  }
}
```

- `positions` 必須涵蓋所有現有持股（`target_weight_bp=0` 代表出清），以及今天新買的標的。各檔的上限、檔數、推論代號是否存在、是否涵蓋所有持股等規則，交給驗證器檢查。
- 程式從 `positions` 推導 action（BUY、ADD、TRIM、SELL_ALL）、no_trade、orders 和 S/O/I/D 編號；observations 由程式依「被引用的事實」用固定格式產生，保證內容只有事實。

### 5.6 `agent_runtime/CLAUDE.md` 與 7 個 SKILL.md 大綱

> 共同約定【A：S38、S39；D】：
> - 路徑：`agent_runtime/.claude/skills/<name>/`，內含 `SKILL.md`，以及必要時的 `reference/*.md`；工具一律呼叫 `python -m agent.tools.*`。
> - 篇幅：SKILL.md 本文 ≤150 行；reference 只往下一層，超過 100 行要有目錄；路徑一律用正斜線。
> - 規則數字一律從 `rules.yaml` 或 `strategy.yaml` 透過注入取得，不手寫。
> - 測試：每個 skill 至少 3 個評估情境（正常日、資料缺漏日、急跌跳空日），先量沒有 skill 時的表現；用實際上線的同一個模型測。

**`agent_runtime/CLAUDE.md`**（≤60 行）
- 身分：TEAM_11291 的每日決策 Agent，只在自動化流程中被呼叫。
- 不變原則：
  1. 只能引用研究資料包裡的事實代號和標的池內的 ticker；不得自行發明數字，也不得引用模型記憶中的新聞或股價。
  2. 只輸出判斷和目標權重；股數、委託、編號、sources 都由程式產生。
  3. 規則以注入的規則表為準；和自己的記憶衝突時，以規則表為準。
  4. 不確定時傾向「不交易、維持部位」，並寫出原因。
  5. 用繁體中文；`logic` 以簡短的依據為主，不寫冗長的推理過程。
  6. 只能寫入 `scratch/`。
- 入口是 `/daily-decision`；其他 skills 依入口指示載入。

**1) `daily-decision`（入口，由流程叫用）**
```yaml
---
name: daily-decision
description: Runs the daily Taiwan-equity ETF decision for the AI CUP agent pipeline. Reads the prepared research packet for a run directory, sets the market regime and posture, writes stock inferences that cite fact IDs, drafts target weights within the tilt budget, validates them with local tools, and returns the decision JSON. Use only when the pipeline invokes it with a run directory and a mode (prelim or final).
disable-model-invocation: true
argument-hint: <run_dir> <prelim|final>
---
```
- 目的與邊界（3 行）：你負責判斷，程式負責數字；今天的輸出會被獨立風控重新驗證一次。
- 今日資料（動態注入）：`` !`python -m agent.tools.packet_summary $0 --mode $1` ``
  - 內容：交易日、NAV、現金、持股表、規則參數表、候選短名單與因子分數、市場事實清單、昨日或保底版決策摘要、記憶摘要、資料缺漏清單。
  - 這支腳本保證 exit 0；出錯時輸出 `packet_error`，此時直接輸出「放棄」狀態，交由程式改用備援規則。
- 流程 checklist（可複製勾選）：
  1. 檢查資料缺漏。缺少關鍵資料（前日結算、價格）時，直接放棄。
  2. 大盤判斷：依 taiwan-equity-research 的盤勢量表，決定 regime、stance、posture 和現金區間（bp），寫出 logic 和 counter_evidence。
  3. 逐檔檢視持股：維持、減碼或出清，引用事實代號；P2 之後一併檢查出場條件旗標。
  4. 新增標的只能從短名單挑；每天新增、剔除的檔數有上限（依注入的參數）。
  5. 權重：從基準組合出發，在調整預算內修改（參考 portfolio-optimizer），寫入 `scratch/decision.json`。
  6. 執行 `validate_decision`（參考 dplan-validator），修正，最多 3 輪。
  7. 執行 `active_share`（參考 active-share-checker）。
  8. 以最後一次驗證通過的版本，作為最終的結構化輸出，內容要逐欄一致。
- final 模式（清晨）：先讀保底版決策；只有隔夜事實觸發門檻時才調整，每項調整都要寫出觸發它的事實代號；沒有觸發就原樣重申保底版。
- 禁止事項：新增事實、寫股數、引用名單外的標的、為了顯得聰明而頻繁換股。
- 停止條件：驗證 3 輪仍失敗，就輸出最後一版，並在 `self_check` 標記失敗，程式會改用備援規則。
- reference：`reference/output-contract.md`（欄位說明，附一個好例和一個壞例）、`reference/final-mode.md`。

**2) `competition-rules`（參考用）**
```yaml
---
name: competition-rules
description: States the AI CUP agent fund-manager rules and the D-Plan v4.3 semantics that constrain daily decisions, including holding count, single-name caps, cash band, whole-lot orders, actions, posture commitments, funding_for, decision coverage, Active Share, and theme consistency. Use when choosing weights, cash, posture, or sells, or when a validator error cites a rule code.
user-invocable: false
---
```
- 規則參數表：`` !`python -m agent.tools.print_rules --format md` ``，來源是 `config/rules.yaml`，附雜湊值。
- 兩欄對照：比賽的硬規則 vs 團隊的緩衝（緩衝值注入自 `strategy.yaml`）。
- D-Plan 語意摘要：
  - action 的定義（由程式推導，這裡只是讓 Claude 理解）。
  - posture 是承諾，不是敘述。
  - funding_for 的兩個條件。
  - 決策覆蓋規則。
  - 首日特例。
  - 除權息的應收不能動用。
  - 停牌時的委託無效。
- 程式會代勞、Claude 不要做的事：股數、委託、S/O/I/D 編號、sources、observations。
- 違規後果：警告累積 3 次取消資格；Active Share 連續 2 日低於 15% 直接失格，所以緩衝要留大一點。
- reference：`reference/dplan-semantics.md`（官方指南摘要加連結）、`reference/error-codes.md`（由程式產生，避免和程式碼不一致）。

**3) `taiwan-equity-research`**
```yaml
---
name: taiwan-equity-research
description: Interprets the research packet's market features and stock factors for Taiwan listed and OTC stocks, such as overnight US semiconductors, TSMC ADR, TAIEX night futures, FX, foreign and investment-trust flows, margin balance, monthly revenue, valuation, momentum, and volatility, and turns them into a market regime and stock inferences that cite fact IDs and state counter-evidence. Use when forming market_view or per-stock inferences.
user-invocable: false
---
```
- 原則：只用事實清單。不使用模型記憶中的近期新聞或價格，以免偷看未來資料或產生幻覺。程式已經過濾掉 `available_at` 晚於執行時間的事實。
- 盤勢量表（`reference/regime-rubric.md`）：
  - 訊號分組：隔夜美股與 ADR、夜盤跳空、匯率與外資、槓桿與融資、市場廣度。
  - 分數由程式提供（`mkt.score.*` 這類事實）；LLM 負責判讀訊號互相矛盾或例外的情況，而且一定要寫反方證據。
- 個股因子的解讀（`reference/factors.md`），每個因子說明定義、計算方式（由程式算）和常見陷阱：
  - 月營收有季節性，要看年增率和近 3 個月平均。
  - 動能在急跌後可能反轉。
  - 法人買賣超會受到 ETF 申購、贖回的干擾。
  - 景氣循環股的本益比，高低意義可能相反。
- 主題一致性：AI「核心」加「相關」的比例下限（注入），以及衛星部位的理由。
- 推論寫法模板：「[事實]＋[事實] → 依 [因子規則] → 結論；反方：[事實或 null]」。限制 120 字以內，至少引用 1 個個股層級的事實，不得寫目標價。
- 事件日曆（`reference/event-calendar.md`，由程式產生）：月營收（次月 10 日前）、Q3 財報（11/14 前）、除權息、法說會。

**4) `portfolio-optimizer`**
```yaml
---
name: portfolio-optimizer
description: Converts the market posture and stock views into target weights in integer basis points, starting from the program's baseline portfolio and staying within the tilt budget, holding-count range, single-name caps, cash band, turnover budget, and no-trade band, using the local portfolio simulator. Use when drafting or revising target weights, the first-day build, or funding sells.
user-invocable: false
---
```
- 起點：基準組合（注入；程式依因子分數和風險上限算出）。Claude 的工作是「有理由地偏離」。
- 調整預算：Σ|w − w_base| ≤ B，B 依 stance 注入；另有單檔偏離上限，以及每天新增、剔除的檔數上限。
- 權重格點 50bp；2330 和其他個股的上限（注入，已含緩衝）；檔數的目標區間。
- 現金：依 stance 的 bp 區間，加上均價與昨收的落差緩衝。
- 換手：每日上限；|Δw| 小於 no-trade band 時不動，程式會把這筆交易歸零。
- 賣出動機：填 `signal`、`funding` 或 `both`，程式依實際的資金缺口決定是否填 `funding_for`。
- 首日（全現金）：用基準組合加調整；檔數取目標區間中間值，現金取區間中段。
- 工具：`python -m agent.tools.check_portfolio scratch/decision.json`，輸出依官方公式模擬的股數、扣掉費稅後的現金、權重、違規碼與建議；加 `--explain` 會列出調整預算的使用量。
- 迴圈：草擬 → 檢查 → 修正 → 檢查，最多 3 輪。
- 禁止：自己算股數；為了湊檔數，加入沒有推論的標的。
- reference：`reference/sizing-policy.md`（參數的意義；數字由注入提供）、`reference/first-day.md`。

**5) `active-share-checker`**
```yaml
---
name: active-share-checker
description: Computes Active Share between the proposed top-15 holdings and each listed active ETF's latest disclosed top-15 with the local calculator, flags any ETF below the team buffer, and explains which overlaps to reduce. Use after weights are drafted and whenever Active Share is below the buffer or the ETF holdings data is stale.
user-invocable: false
---
```
- 規則：AS = ½ Σ|w_i − w_i^ETF|，範圍是雙方前 15 大持股的聯集，只出現在一方的以 0% 計；我方權重以總 NAV 為分母、不重新正規化；ETF 用原始權重；每檔 ETF 分別計算；連續 2 日低於 15% 失格；團隊緩衝值注入（例如 25%）。
- 工具：`python -m agent.tools.active_share scratch/decision.json`，輸出每檔 ETF 的 AS、最低的那一檔、貢獻最大的重疊標的，以及持股資料的日期和新鮮度。
- 修正策略：
  1. 先降低重疊權重最大的標的（通常是 2330 這類權值股）。
  2. 再從短名單挑差異化的標的補位。
  3. 避免複製 ETF 的權重結構。
  - 每一項修正仍然要有推論，可以引用 AS 相關的事實。
- 資料過期或缺漏：標示出來，交給程式決定，不能假設已經通過。
- reference：`reference/calc-example.md`（官方的 10% 範例，供自我檢查）、主動 ETF 清單（由程式產生）。

**6) `dplan-validator`**
```yaml
---
name: dplan-validator
description: Validates the drafted decision file against the runtime schema, competition rules, citation integrity, numeric consistency, and posture and cash commitments using the local validator, and maps each error code to a fix. Use before returning the final structured output and whenever a validation error is reported.
user-invocable: false
---
```
- 指令（低自由度，照原樣執行，不改參數）：`python -m agent.tools.validate_decision scratch/decision.json --mode <mode>`。
- 輸出格式：`{"ok": bool, "errors": [{"code", "path", "value", "expected", "hint"}], "warnings": [...]}`。
- 錯誤碼對照（`reference/error-codes.md`，由程式產生），每個錯誤碼都附修正方向。例如：
  - `E_SCHEMA`、`E_REF_FACT`、`E_REF_INF`、`E_UNIVERSE`
  - `E_COUNT`、`E_CAP`、`E_CASH_BAND`、`E_POSTURE`
  - `E_COVERAGE`、`E_TURNOVER`、`E_TILT`、`E_THEME`
  - `E_AS`、`E_NUM_NOT_IN_FACTS`、`E_FUNDING_GAP`
- 迴圈：修正 → 驗證，最多 3 輪；第 3 輪仍失敗就停止，並在 `self_check` 標記失敗。
- 最終輸出必須和最後一次通過驗證的檔案逐欄一致，程式會比對雜湊值。

**7) `strategy-doc`（只用一次）**
```yaml
---
name: strategy-doc
description: Drafts the three fields of the competition's ETF strategy statement (name, theme, philosophy) from config/strategy.yaml so that they match the factors and risk rules the daily agent actually uses. Use only when the strategy document generator invokes it.
disable-model-invocation: true
argument-hint: <output_path>
---
```
- 輸入：`` !`python -m agent.tools.print_strategy --format md` ``，內容是主題、因子、風控和候選範圍。
- 限制（注入）：名稱 ≤20 字，而且以「主動」開頭；主題 ≤50 字；理念 100–300 字；只能用中文或英文。
- 內容要求：
  - 主題是「AI 供應鏈核心＋因子輪動」。
  - 理念要寫出每天實際使用的因子和風控（主題一致性條款）。
  - 不承諾報酬。
  - 不寫具體個股或權重，避免被認為是人決定標的。
- 工具：`python -m agent.tools.check_strategy_doc scratch/strategy.json`，檢查字數、開頭和禁用詞，不合格就修正。
- 輸出：用 `--json-schema` 回傳 JSON。

### 5.7 決賽「Agent 技術架構」的敘事與指標【D】

- **三層架構**：
  - 確定性的資料層：官方 OpenAPI、快照雜湊值、point-in-time。
  - LLM 判斷層：Claude Code 加 Skills。Skills 是有版本控制的「投資政策程式碼」。
  - 確定性的控制層：風控閘門、D-Plan 編譯器、上傳器。
- **研究依據**：FINSABER、StockBench 和 AI-Trader 都指向「風控比聰明重要」；Debate-or-Vote 和 Anthropic 的資料說明為什麼選單一 agent；Profit Mirage 和 Lopez-Lira 說明為什麼不用歷史資料回測 LLM。
- **可以展示的指標**：
  - 繳交成功率、驗證一次通過率、重試次數、用備援規則的天數。
  - 重跑一致性：regime 一致率、持股 Jaccard、權重 L1 距離，以及設計上的理論上界 2B。
  - LLM 調整的累積貢獻（最終組合減基準組合）。
  - 換手率與交易成本、每次執行的 token 用量與時間。

---

## 6. 尚未確定、需要實測的事項

| 事項 | 現況 | 建議驗證方式 |
|---|---|---|
| Pro 每次執行實際消耗多少額度 | 官方沒有公布 [S49] | 10/25 乾跑 3 次，記錄 JSON 的 `usage`，並對照 claude.ai 用量頁面的百分比變化 |
| `--max-budget-usd` 在訂閱模式下是否有作用 | 文件說是用客戶端估算的金額 [S41] | 設一個很小的值測一次 |
| 使用 `--setting-sources project` 時，專案 skills 是否正常載入 | 未驗證 | 用 `--output-format stream-json --verbose` 檢查 `system/init` 事件和 skill 叫用紀錄 |
| 執行期 schema 的大小，以及 Windows 指令列的上限 | 推論 | 用 150 檔標的加約 200 個事實代號實際組一次 |
| PreToolUse hook 能否攔截 `StructuredOutput` 工具 | 文件沒有寫明 [S46] | 不依賴它；外部迴圈已經足夠 |
| 期交所夜盤資料的公布時間 | 未驗證 [S63] | 10/27 清晨記錄端點的更新時間；必要時改用 vendor 的即時資料 |
| 證交所網站 JSON 端點的流量限制 | 沒有官方數字 | 每次請求間隔 3–5 秒、加快取，並觀察 HTTP 狀態碼 |
| FinMind 的「非商業用途」是否涵蓋本比賽 | 條款寫明限非商業 [S64] | 來信 finmind.tw@gmail.com 確認，或只用官方來源 |
| GCP Token Credit 能否用於 Claude on Vertex | 不確定 [S60] | 拿到序號後看 billing 的可用 SKU；預設只拿來跑 Gemini 備援 |
| Q3 財報期限 11/14 是週六，是否順延 | 法規是「季度結束後 45 天內」[S68] | 查主管機關或公開資訊觀測站的公告 |
| Alpha Arena 等二手報導的數字 | 未經稽核 [S19][S20] | 只當作背景資訊 |
| 只讀到摘要的研究 | FinMMEval paper196、Agent Market Arena、AI-Trader 的細節數字 | 決賽簡報如果要引用，先讀全文 |

---

## 7. 來源清單

**開源框架與研究**
- [S1] TauricResearch/TradingAgents（README、更新紀錄）— https://github.com/TauricResearch/TradingAgents
- [S2] Xiao et al., *TradingAgents: Multi-Agents LLM Financial Trading Framework*（arXiv 2412.20138；v6 HTML 有表 1 與註腳）— https://arxiv.org/abs/2412.20138 ／ https://arxiv.org/html/2412.20138v6
- [S3] AI4Finance-Foundation/FinRobot（README）— https://github.com/AI4Finance-Foundation/FinRobot
- [S4] *FinRobot: AI Agent for Equity Research and Valuation*（arXiv 2411.08804）— https://arxiv.org/abs/2411.08804
- [S5] *FinGPT: Open-Source Financial Large Language Models*（arXiv 2306.06031）— https://arxiv.org/abs/2306.06031
- [S6] *FinMem*（arXiv 2311.13743）— https://arxiv.org/abs/2311.13743
- [S7] *FinCon*（NeurIPS 2024；arXiv 2407.06567）— https://arxiv.org/abs/2407.06567 ／ https://proceedings.neurips.cc/paper/2024/hash/f7ae4fe91d96f50abc2211f09b6a7e49-Abstract-Conference.html
- [S8] *A Multimodal Foundation Agent for Financial Trading (FinAgent)*（KDD 2024；arXiv 2402.18485）— https://arxiv.org/abs/2402.18485
- [S9] virattt/ai-hedge-fund（README、VISION.md）— https://github.com/virattt/ai-hedge-fund ／ https://github.com/virattt/ai-hedge-fund/blob/main/VISION.md
- [S10] The-Swarm-Corporation/AutoHedge — https://github.com/The-Swarm-Corporation/AutoHedge
- [S11] *QuantAgent: Seeking Holy Grail in Trading by Self-Improving LLM*（arXiv 2402.03755）— https://arxiv.org/abs/2402.03755
- [S12] *QuantAgent: Price-Driven Multi-Agent LLMs for High-Frequency Trading*（arXiv 2509.09995）— https://arxiv.org/abs/2509.09995
- [S13] *TrustTrade*（arXiv 2603.22567）— https://arxiv.org/abs/2603.22567
- [S14] *Agent Memory with Episodic Retrieval for Financial Decision-Making (META)*（arXiv 2609.28771）— https://arxiv.org/abs/2609.28771

**評測、現場比賽與偏誤**
- [S15] *Can LLM-based Financial Investing Strategies Outperform the Market in Long Run? (FINSABER)*（arXiv 2505.07078）— https://arxiv.org/abs/2505.07078
- [S16] *StockBench*（arXiv 2510.02209）— https://arxiv.org/abs/2510.02209
- [S17] *AI-Trader*（arXiv 2512.10971）— https://arxiv.org/abs/2512.10971
- [S18] *When Agents Trade: Live Multi-Market Trading Benchmark (Agent Market Arena)*（arXiv 2510.11695）— https://arxiv.org/abs/2510.11695
- [S19] Alpha Arena Season 1 二手報導 — https://forklog.com/en/four-out-of-six-ai-models-suffer-losses-in-trading-tournament/ ／ https://iweaver.ai/blog/alpha-arena-ai-trading-season-1-results
- [S20] Alpha Arena Season 1.5 二手報導 — https://aihola.com/article/grok-wins-alpha-arena-trading ／ https://forklog.com/en/ai-model-grok-4-2-triumphs-in-trading-tournament/amp
- [S21] FinMMEval 2026 工作筆記（CEUR Vol-4283 paper196）與 Fin-Analyst — https://ceur-ws.org/Vol-4283/paper196.pdf ／ https://arxiv.org/abs/2607.12233
- [S22] *Profit Mirage: Revisiting Information Leakage in LLM-based Financial Agents*（arXiv 2510.07920）— https://arxiv.org/abs/2510.07920
- [S23] Lopez-Lira, Tang, Zhu, *The Memorization Problem*（arXiv 2504.14765；SSRN 5217505）— https://arxiv.org/abs/2504.14765 ／ https://papers.ssrn.com/abstract=5217505
- [S24] *HindsightBench*（arXiv 2607.18867）— https://arxiv.org/abs/2607.18867
- [S25] *Evaluating LLMs in Finance Requires Explicit Bias Consideration*（arXiv 2602.14233）— https://arxiv.org/abs/2602.14233

**多 agent、反思與一致性**
- [S27] *Debate or Vote: Which Yields Better Decisions in Multi-Agent LLMs?*（NeurIPS 2025；arXiv 2508.17536）— https://arxiv.org/abs/2508.17536
- [S28] Huang et al., *Large Language Models Cannot Self-Correct Reasoning Yet*（ICLR 2024；arXiv 2310.01798）— https://arxiv.org/abs/2310.01798
- [S29] *Why Do Multi-Agent LLM Systems Fail? (MAST)*（NeurIPS 2025；arXiv 2503.13657）— https://arxiv.org/abs/2503.13657
- [S30] Anthropic, *How we built our multi-agent research system* — https://www.anthropic.com/engineering/multi-agent-research-system
- [S31] Cognition, *Don't Build Multi-Agents* — https://cognition.ai/blog/dont-build-multi-agents
- [S32] Wang & Wang, consistency and reproducibility of LLM outputs in finance and accounting（arXiv 2503.16974）— https://arxiv.org/abs/2503.16974
- [S33] Chon, Kim, Kim, *Multifaceted variability in LLM-driven stock recommendations*（Finance Research Letters 86, 2025）— https://doi.org/10.1016/j.frl.2025.108923 ／ https://scholarworks.sogang.ac.kr/item/9e6ed71d-9973-4564-8fed-da9978c68b9d
- [S34] *Replayable Financial Agents: A Determinism-Faithfulness Assurance Harness*（arXiv 2601.15322）— https://arxiv.org/abs/2601.15322
- [S35] Thinking Machines, *Defeating Nondeterminism in LLM Inference*（本報告讀的是二手討論）— https://community.openai.com/t/defeating-nondeterminism-in-llm-inference/1358623

**Anthropic／Claude 官方文件**
- [S36] Messages API 參考（temperature 已棄用、temperature 0 也不保證確定）— https://platform.claude.com/docs/en/api/messages/create
- [S37] What's new in Claude Opus 5.5 — https://platform.claude.com/docs/en/models/opus-5-5/whats-new-opus-5-5
- [S38] Skill authoring best practices — https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- [S39] Claude Code：Skills — https://code.claude.com/docs/en/skills
- [S40] Claude Code：Run Claude Code programmatically（headless、`--bare`、`--json-schema`）— https://code.claude.com/docs/en/headless
- [S41] Claude Code：CLI reference — https://code.claude.com/docs/en/cli-reference
- [S42] Claude Code：Authentication（`setup-token`、認證優先順序）— https://code.claude.com/docs/en/authentication
- [S43] Claude Code：Legal and compliance（OAuth 與 API key 的使用界線）— https://code.claude.com/docs/en/legal-and-compliance
- [S44] Agent SDK：Structured outputs — https://code.claude.com/docs/en/agent-sdk/structured-outputs
- [S45] Claude Code：Model configuration（預設模型、effort、fallback chain）— https://code.claude.com/docs/en/model-config
- [S46] Claude Code：Hooks — https://code.claude.com/docs/en/hooks
- [S47] Claude Code：Cloud scheduled tasks（原 routines）— https://code.claude.com/docs/en/routines
- [S48] Claude Code：Run prompts on a schedule（排程方式比較）— https://code.claude.com/docs/en/scheduled-tasks
- [S49] Claude Help Center：Using Claude Code with your Pro or Max plan — https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan
- [S50] Claude Code：Advanced setup（自動更新、固定版本、Windows）— https://code.claude.com/docs/en/setup
- [S51] anthropics/financial-services — https://github.com/anthropics/financial-services
- [S52] Install financial services plugins for Cowork — https://claude.com/docs/office-agents/fsi-plugins
- [S53] thesis-tracker、idea-generation 的 SKILL.md — https://github.com/anthropics/financial-services/blob/main/plugins/vertical-plugins/equity-research/skills/thesis-tracker/SKILL.md ／ https://github.com/anthropics/financial-services/blob/main/plugins/vertical-plugins/equity-research/skills/idea-generation/SKILL.md
- [S54] 金融 agent 範本的二手報導（2026-05）— https://www.marketsmedia.com/anthropic-introduces-agents-for-financial-services/ ／ https://letsdatascience.com/news/anthropic-launches-ten-finance-agent-templates-for-claude-6516f048

**第三方 Skills 與實務文章**
- [S55] tradermonty/claude-trading-skills（README、signal-postmortem、drawdown-circuit-breaker）— https://github.com/tradermonty/claude-trading-skills ／ https://github.com/tradermonty/claude-trading-skills/blob/main/skills/signal-postmortem/SKILL.md ／ https://github.com/tradermonty/claude-trading-skills/blob/main/skills/drawdown-circuit-breaker/SKILL.md
- [S56] Orchestra, Claude Code cron job guide（2026-09）— https://www.getorchestra.io/knowledge-hub/data-tools/claude-code-cron-job
- [S57] Agent Skills 開放標準的採用情況（二手）— https://www.noqta.tn/en/news/skill-md-open-standard-30-ai-coding-tools-adoption-2026
- [S58] 用量上限的第三方說法（未經證實）— https://www.verdent.ai/guides/claude-code-limits-doubled-may-2026 ／ https://www.morphllm.com/claude-code-usage-limits
- [S59] Sonnet 5.5 在 Claude Code 的第三方說明 — https://apidog.com/blog/claude-sonnet-5-5-claude-code/
- [S60] Google for Startups AI 方案（合作夥伴模型的額度）與社群討論 — https://cloud.google.com/startup/ai ／ https://discuss.google.dev/t/startup-credits-and-anthropic-claude-sonnet-costs-on-vertex-ai/167460

**台股資料**
- [S61] 證交所 OpenAPI（規格檔、使用條款、開放資料授權）— https://openapi.twse.com.tw/ ／ https://openapi.twse.com.tw/v1/swagger.json ／ https://www.twse.com.tw/zh/page/terms/use.html ／ https://data.gov.tw/license
- [S62] 櫃買中心 OpenAPI — https://www.tpex.org.tw/openapi/ ／ https://www.tpex.org.tw/openapi/swagger.json
- [S63] 期交所 OpenAPI — https://openapi.taifex.com.tw/ ／ https://openapi.taifex.com.tw/swagger.json
- [S64] FinMind 文件（方案與價格、API 使用次數、IP 封鎖政策、免責與授權、MCP、Agent Skill）— https://finmind.github.io/ ／ https://finmind.github.io/Pricing/ ／ https://finmind.github.io/api_usage_count/ ／ https://finmind.github.io/BanIPPolicy/ ／ https://finmind.github.io/Disclaimer/ ／ https://finmind.github.io/tutor/ai/Mcp/ ／ https://finmind.github.io/tutor/ai/AgentSkill/
- [S65] Twinkle Hub — https://hub.twinkleai.tw ／ 數位時代實測：https://www.bnext.com.tw/article/90971/twinkle-hub
- [S66] 社群的證交所 MCP — https://github.com/twjackysu/TWSEMCPServer ／ https://github.com/pyang2045/twsemcp ／ https://lobehub.com/mcp/narumiruna-twse-mcp ／ https://glama.ai/mcp/servers/@clsung/tw-stock-agent
- [S67] 證交所 e添富與主動式 ETF 揭露報導 — https://www.twse.com.tw/zh/ETFortune/ ／ https://money.udn.com/money/amp/story/5607/9001835
- [S68] 證券交易法第 36 條（月營收、季報期限）— https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0400001&flno=36

> 說明：[S26]（Look-Ahead-Bench，arXiv 2601.13770）只在搜尋結果中看到，沒有閱讀，所以不列為依據。
