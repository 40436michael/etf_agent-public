# 入口網站實測與開賽前試繳（2026-10-24）

Plan 2 Task 1、2、3、5 需要登入後才能做的驗證。登入用 `python -m agent.portal login`，在 Playwright 自己的瀏覽器資料夾（`C:\etf_agent_cfg\portal_profile`）手動登入一次。

## 登入：網頁要先「換到」工作階段

- 登入走 esun-ai-challenge.tw 的 SSO。重新開瀏覽器後，網站的 Vue 前端要花一兩秒，用存下來的登入換一個新的 Django 工作階段；這之前讀 `/api/*` 一律回 401「Authentication credentials were not provided.」。
- 04:18、04:24 的 `status` 和 04:28 的第一次試繳都是頁面一載入就讀 API，所以失敗；04:27 的診斷等 4 秒再讀，可見瀏覽器、背景（headless）瀏覽器、背景加一般 User-Agent 三種都回 200。網站沒有綁 User-Agent，背景模式可以用。
- 修正：`agent.portal.session.open_docs()` 開 `/docs` 後輪詢 `/api/context/`，等到 200 才繼續（`timeouts.login_s`，預設 20 秒；逾時才算登入過期）。下載、狀態、上傳、送出全部改用它。登入指令成功後也多等 3 秒再關瀏覽器，讓新的登入確實寫進硬碟。
- 工作階段的 `sessionid` cookie 每次存取都延長 14 天；SSO 登入本身能維持多久還要觀察。

## 結果

| 項目 | 指令 | 結果 |
|---|---|---|
| Task 1 Step 6 狀態 | `python -m agent.portal status` | 繳交窗口 non_trading_day；開賽前試繳 open（交易日 2026-10-27，到 10/26 00:00）；D-Plan missing，已送出 0、剩 25；策略說明文件 missing |
| Task 2 Step 5 下載 | `python -m agent.portal download --to <暫存資料夾>` | `DataPack_210_2026-10-27.json`：trade_date 2026-10-27、`as_of_date` null、missing []、現金 10 億、持股 0 |
| Task 3 Step 6 試繳（程式版） | `python -m agent.portal rehearse runs\dryrun\20261023-231935\…\D-Plan_TEAM_11291_2026-10-27.json` | verdict passed、沒有送出；「試繳檢核通過（未收件）」「收件層檢核全數通過」；截圖 `runs\portal\20261024-043016\043021_checked.png` |
| 試繳（LLM 版） | `python -m agent.portal rehearse runs\dryrun\20261024-033321\…\llm\D-Plan_TEAM_11291_2026-10-27.json` | 同上，`model_provider: anthropic` 的版本也全數通過；截圖 `runs\portal\20261024-043051\043056_checked.png` |
| Task 5 Step 5 核對 | `python -m agent.run_daily --mode check --trade-date 2026-10-24` | exit 0、沒有通知：「2026-10-24 沒有資料包，也不在交易日曆上」（透過網站讀狀態） |

試繳期間「送出繳交」按鈕停用（「試繳期間不收件」），所以送出那一步、以及送出前可能跳出的確認框，要到 10/26 19:30 的正式窗口才能第一次實測；程式已經會自動按瀏覽器原生的 `confirm()` 和網頁裡寫「確認／確定／送出」的確認鈕。

第一天的資料包沒有 `as_of_date`，程式用市場資料最後一天 10/22 當前一交易日（10/23 颱風休市、10/26 補假），所以 10/22 之後那盤夜盤不會被當成第一天的跳空估計。
