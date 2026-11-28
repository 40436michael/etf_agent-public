# 類似的投資比賽與策略（2026-10-31）

- 問題：有沒有類似的投資比賽？它們用什麼策略，結果如何？對我們剩下 4 週的初賽有什麼啟示？
- 範圍：
  - 同場對手公開的做法；
  - AI／LLM 實盤交易賽與評測；
  - Kaggle 股票排序賽；
  - 台灣模擬交易賽；
  - 美國真錢冠軍賽。
- 錦標賽理論（Gaba et al.、Hunter et al.、LLM 抱團）已寫在 `investment-strategies.md` §4，這裡不重複。
- 來源可信度：大多是媒體、部落格、作者自述或二手整理，數字沒有獨立核對。

## 結論

1. **同場公開的 3 隊都偏重權值股。**
   - 台積電放到 23–25%（接近上限），其餘是鴻海、聯發科、台達電、日月光這類大型股。
   - 選股多半是「品質＋動能」或技術面＋新聞情緒，持股比率約 85–97%。
   - 這和 `investment-strategies.md` 說的「LLM 會抱團」一致：很多隊伍的組合會長得很像。
   - 我們台積電 20–22%（中性），中小型 AI 股（PCB、ASIC、測試介面）比較多。和多數隊伍不同，在只取前 6 名的比賽裡是必要的。
   - 代價是：大型權值股領漲的日子，我們會落後這群隊伍。
2. **AI 實盤賽的共同教訓是「交易太多會輸」。**
   - Alpha Arena 第一季（加密貨幣）只有兩個模型賺錢，GPT-5 虧約 63%。
   - 第 1.5 季（美股）只有 Grok 4.20 賺錢，它的交易次數也是最少的（158 筆）。整體的通病是過度交易。
   - 我們有每日換手上限和最短持有期，方向正確，不需要改。
3. **LLM 代理很少穩定打敗買進持有。**
   - AI-Trader：美股 6 個模型有 3 個贏 QQQ，A 股 6 個都輸給上證 50。
   - StockBench：最好的模型 82 天 +2.5%，買進持有 +0.4%。
   - TradeRank 加密貨幣賽：只有 46% 的「模型 × 賽季」賺錢。
   - 這支持我們的設計：程式化因子主導，LLM 只在預算內調整。
4. **台灣模擬交易賽的冠軍靠高風險短線，多數人賠錢。**
   - 永豐金程式交易賽冠軍 +90.9%，但期中有 77% 的實際參賽者是負報酬。
   - 凱基校園賽冠軍 +51.5%，靠現股當沖、賠錢就砍、賺錢加碼。
   - 我們的賽制是每天一份交易書、以均價成交、20–30 檔、單檔 10% 上限，不能當沖，也不能極度集中，所以這些做法用不上。共通點只有一個：贏家都是高變異的那一端。
5. **美國真錢冠軍賽（US Investing Championship）的贏家都做動能。**
   - 買市場領導股，賠錢快砍、賺錢加碼（Minervini、David Ryan 等）。
   - 和我們的動能、族群動能方向一致。但我們不能做到他們那種集中度和交易頻率。
6. **Kaggle JPX（東證每天排序 2,000 檔）**：
   - 評分是前 200 檔減後 200 檔的報酬差的 Sharpe，第 1 名 0.381、第 10 名 0.280。
   - 這次沒查到冠軍的具體方法，前 10 名的程式公開在 J-Quants 的 GitHub。
   - 這類比賽的私榜名次本來就很受運氣影響，和我們 4 週的初賽一樣。
- **對我們的啟示：維持現行策略，不需要大改。**
  - 差異化（台積電不放滿、中小型 AI 股多）是晉級需要的。
  - 低換手的方向和 AI 實盤賽的教訓一致。
  - 11/5 檢討名次規則時，可以把「大型權值股領漲時我們會落後同場多數隊伍」當成已知風險：落後時先看是不是這個原因，不要急著追權值股。

## 同場對手（AI CUP 2026 玉山「Agent 基金經理人」）

| 隊伍 | 來源 | 做法 |
|---|---|---|
| TEAM_11770 | GitHub `Chris-Chen-rin/Fintech`（10/25 建立） | 5 個 Agent 分工：情報、市場策略、研究、反方審查、組合經理。選股池是近四季有獲利、市值前 100 大（約 98 檔），至少占淨值 60%。分數 = 品質 50%（ROE、EPS 年增、累計營收年增、現金流）＋ 動能 50%（60 日與 5 日報酬各半）。市值前 3 大依市值比例配置（錨定）。22–28 檔，台積電上限 23%，其他 9%，現金 3–15%。權重偏離 <1.5% 不調整，每天最多出清 3 檔。參數用 2026/4/1–10/22 回測網格（27＋27 組）挑選，初賽期間不改。主模型 Gemini，失敗時改用規則版 |
| 隊伍代號未公開 | GitHub `itgnap/ESUN-AI-CUP`（10/17 建立） | LangGraph 7 個節點：抓資料（三大法人、夜盤、SOX、ADR、VIX、融資融券、月營收、新聞全文情緒）→ 技術指標（RSI、MACD、EMA、ATR）→ PyPortfolioOpt 最大 Sharpe ＋ Black-Litterman → Gemini 2.0 Flash 寫 D-Plan。說明寫著策略端「每天更新」個股主觀觀點（bl_views），也就是有人工輸入；無交易帶 1.5% |
| vocus「講一個日常沙龍」系列 | 作者自述，兩篇 Day 1 | Python ＋ LLM「宏觀風控與選股引擎」，用隔夜美股、美債、SOX、台指夜盤判斷 Risk-On／中性。10/27 建倉 20 檔，曝險約 90%，台積電 24.6%、鴻海 9.5%、聯發科 9.5%、台達電 8.0%、日月光 6.0%，另有奇鋐、欣興、世芯、創意；避開塑化、鋼鐵。另一篇（10/22）是 25 檔、曝險 88%、台積電 24.4%。作者提到大會要求和 0050 的差異（Active Share）至少 15%，自稱超過 25%。遇到的問題：LLM 在建倉日寫出賣出、列訂單時中途省略，股數算錯，後來改由程式算股數 |

## AI／LLM 交易賽與評測

| 比賽或評測 | 形式 | 結果 | 教訓 |
|---|---|---|---|
| Nof1 Alpha Arena 第一季（2025/10–11） | 6 個模型各拿 1 萬美元真錢，交易加密貨幣永續合約 | Qwen3 Max 約 +22% 第一，DeepSeek 第二，只有這兩個賺錢；GPT-5 約 −63% | 槓桿與過度交易拖垮多數模型 |
| Alpha Arena 第 1.5 季（2025/11–12） | 美股（NVDA、TSLA、MSFT 等） | 只有 Grok 4.20 賺錢，交易次數最少（158 筆）；觀察到 Claude 偏多、Gemini 不排斥放空、Qwen 愛用高槓桿 | 克制交易次數比判斷力更重要 |
| AI-Trader（港大，2025/12，二手整理） | 美股、A 股、加密貨幣即時模擬 | 美股 6 個模型 3 個贏 QQQ（最好 +9.6%）；A 股 0/6 贏上證 50；加密貨幣只有 1 個贏指數，而且還是虧錢 | 不同市場結果差很多 |
| StockBench（二手整理） | 道瓊成分股，82 天 | 最好 +2.5%，買進持有 +0.4% | 差距小，期間短，證據弱 |
| TradeRank Arena（2026） | 加密貨幣，9 季、56 個模型 | 46.2% 的「模型 × 賽季」賺錢；9/24 時 18 個模型沒有一個贏比特幣 | 多數 LLM 交易沒有超額報酬 |
| FinMMEval 2026 Task 3（CLEF） | 即時交易 TSLA 等 | 第一名用「LLM 專家＋規則訊號」混合架構，TSLA +13.5% | 作者自己也說短窗口的排名很受波動影響 |
| FinRL／FinAI Contest（2023–2025） | 強化學習與 LLM 訊號交易，每年 21–85 隊 | 2024 有「LLM 產生訊號」賽道；這次沒查到得獎隊伍的方法 | — |

## Kaggle 與台灣、美國的比賽

| 比賽 | 形式 | 結果與策略 |
|---|---|---|
| Kaggle JPX Tokyo Stock Exchange Prediction（2022） | 每天把約 2,000 檔東證股票排序，前 200 檔減後 200 檔的報酬差，算 Sharpe | 第 1 名 0.381（Shoki Sakai），第 10 名 0.280；前 10 名的模型公開在 J-Quants GitHub |
| 永豐金程式實盤模擬交易競賽（第三屆，2025） | 程式自動交易，當沖或波段 | 冠軍 +90.9%、亞軍 +59.4%；期中有 77% 的實際參賽者是負報酬 |
| 凱基證券模擬交易校園爭霸賽 | 模擬帳戶 | 冠軍 +51.5%：用現股當沖累積報酬，賠錢就賣，賺錢加碼 |
| 期交所「縱橫期海」大專模擬交易（2025） | 期貨，48 校 286 隊 | 台科大奪冠：波段為主，盤中有賺或有賠都先平倉，搭配避險 |
| 未來股神：2026 世新盃 AI 投資爭霸戰 | 高中職 AI 投資賽（3–5 月） | 已結束，沒查到策略 |
| US Investing Championship（1983 年起，真錢） | 依報酬率排名 | Minervini（SEPA）、David Ryan（CAN SLIM）、J Law 等：買領導股，賠錢快砍，賺錢加碼，風險控制優先；空頭時也放空或當沖 |
| 對照 | 2025 年台股 | 加權報酬指數 +29.5%，0050 含息 +35.7% |

## 來源

- 同場對手：https://github.com/Chris-Chen-rin/Fintech 、https://github.com/itgnap/ESUN-AI-CUP 、https://vocus.cc/article/6ad954fffd89780001fa82c3 、https://vocus.cc/article/6ae06572fd897800019351ae
- 比賽規則（報導）：https://udn.com/news/story/7240/9768263 、https://bhuntr.com/tw/competitions/9b0oggevs5h2awv2y3
- Alpha Arena：https://www.qbitai.com/2025/11/348802.html 、https://forklog.com/en/ai-model-grok-4-2-triumphs-in-trading-tournament/ 、https://finance.biggo.com/news/5BSX_Z0BaoGGrU-ID27J 、https://www.onedayadvisor.com/2025/12/nof1ai-alpha-arena-review-season-15.html
- LLM 交易評測：https://quantex.com.sg/research/2026-10-17-llm-agents-vs-buy-and-hold/ 、https://www.traderank.ai/llm-trading-benchmark 、https://arxiv.org/pdf/2607.12233 、https://www.alphaxiv.org/abs/2510.11695v1
- FinRL／FinAI Contest：https://finrl-contest.readthedocs.io/ 、https://arxiv.org/html/2504.02281v4
- Kaggle JPX：https://github.com/J-Quants/JPXTokyoStockExchangePrediction 、https://www.inf.shizuoka.ac.jp/english/news/detail.html?CN=154751
- 台灣模擬交易賽：https://news.cnyes.com/news/id/5936327 、https://www.pinview.com.tw/News/41712.html 、https://tw.stock.yahoo.com/news/%E5%87%B1%E5%9F%BA%E8%AD%89%E6%A8%A1%E6%93%AC%E4%BA%A4%E6%98%93%E8%B3%BD-%E5%A4%A7%E5%AD%B8%E7%94%9F%E7%8D%B2%E5%88%A951-%E5%A5%AA%E5%86%A0%E5%BF%83%E6%B3%95%E5%A4%A7%E5%85%AC%E9%96%8B-041117068.html 、https://money.udn.com/money/story/11112/9202792 、https://www.pocket.tw/school/report/SCHOOL/6911/
- US Investing Championship：https://www.businesswire.com/news/home/20220124005241/en/2021-United-States-Investing-Championship-Winners-%E2%80%94-Minervini-Smashes-Record 、https://www.turtletrader.com/trader-ryan/ 、https://tools.prnewswire.com/en-us/live/20813/release/20260226EN96390
