# 檢查沒有通過時怎麼改

上一版沒有通過程式的檢查。只修正有問題的部分，其他維持不變，再依同一個 schema 回覆。上下限的數字見規則表。

- E_TILT：偏離錨太多（總和、單檔、新增或剔除檔數），或新增的股票不在短名單。縮小 overrides 的幅度或檔數。
- E_FLAG_UNANSWERED：有持股旗標沒有回應，或回應 override 卻沒有對應的 override。
- E_MECHANICAL：程式為了上限、現金或換手修正的幅度太大，代表調整不可行。改成可執行的權重。
- E_REGIME_JUMP：盤勢只能是程式建議或相鄰一級。
- E_CASH_BAND：目標現金不在所選盤勢的範圍內，或推算的現金超出上下限。
- E_CAP：加碼後超過單檔上限（包括 20 日波動過高個股的較低上限）。
- E_COUNT：持股檔數超出範圍。
- E_THEME_GROUP、E_HIGH_BETA：加碼的族群或高 beta 群超過上限。
- E_LIQUIDITY：加碼的股票成交金額不足。
- E_DEFENSIVE：防守池低於所選盤勢的下限。
- E_THEME：AI 主題占比低於所選盤勢的下限。
- E_AS：對某檔主動 ETF 的 Active Share 不足。
- E_TURNOVER：非合規性交易的換手超過上限。
- E_MIN_HOLD：持有未滿最短持有期的股票不能減碼（論點失效例外）。
- E_SCHEMA、E_REF_FACT：格式或引用錯誤，例如字數不符、引用不存在的推論或事實代號。
