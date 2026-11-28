# data/

## universe.csv：競賽標的池（150 檔）

來源：主辦方公告的 [`玉山挑戰賽_投資組合及交易標的_150檔清單_v1.pdf`](../Competition_Guidelines/玉山挑戰賽_投資組合及交易標的_150檔清單_v1.pdf)。代號、名稱、市場別、清單順序已用程式逐筆和 PDF 比對過。

| 欄位 | 說明 |
|---|---|
| `code` | 證券代號（4 碼） |
| `name` | 證券名稱，與官方清單相同 |
| `market` | `twse` = 上市（100 檔），`tpex` = 上櫃（50 檔）；和 D-Plan `sources.authority` 的寫法一致 |
| `list_rank` | 在官方清單中的順序（上市 1–100、上櫃 1–50），看起來依 2026 年 7 月底市值排序 |
| `sector` | 產業大類，**本隊自行分類**，不是證交所官方產業別 |
| `sub_industry` | 細分產業或在 AI 供應鏈中的角色，**本隊自行分類** |
| `ai_exposure` | 與 AI 的關聯程度，**本隊自行判斷的初版**：<br>`核心`（35 檔）＝產品直接用於 AI 資料中心，或需求主要由 AI 帶動<br>`相關`（55 檔）＝部分營收受惠 AI，或間接受惠<br>`無`（60 檔）＝與 AI 無明顯關聯 |
| `theme_group` | 族群上限用的分組（設計文件 §6，共 12 組），**本隊自行分類**：由 150 檔分析（`research/stock150/perf_150.csv`）的 `theme` 對應而來，見 `scripts/add_theme_group.py`。台積電在「晶圓與封測」，但不計入族群上限 |
| `note` | 補充說明 |

`sector`、`sub_industry`、`ai_exposure` 是 Agent 的設計參數，用來界定投資主題的候選範圍。實際投資標的與權重仍由 Agent 依資料自主決定。
