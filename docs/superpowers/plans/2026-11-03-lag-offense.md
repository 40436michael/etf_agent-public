# 落後模式進攻版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 落後模式改成不受盤勢影響的進攻配置，並允許一次性重建（換手 80%）直接換到位，同時守住所有合規與下單可行性的煞車。

**Architecture:**
- 落後模式的結構全部在 `rank_overlay` 套進策略字典，其餘程式讀到的就是落後結構。
- 重建額度放在新模組 `agent/features/rebuild.py`：從 `memory/lag_rebuild.jsonl` 和資料包推導狀態，不存計數器。
- 換手上限集中到 `turnover_cap()`，基準組合、閘門、LLM 合併三處共用；最後 3 天的例外由 `last_days()` 讀策略字典上的旗標。

**Tech Stack:** Python 3.14、pytest、PyYAML、pandas；既有的 `tests/world_helpers.py` 測試世界。

**Spec:** `docs/superpowers/specs/2026-11-03-lag-offense-design.md`

## Global Constraints

- 分支 `lag-offense`，基於 `d7abf0a`（存成交紀錄 commit）。完成後壓成**一個** commit，和存成交紀錄的 commit 各自獨立。
- 只改落後模式；接近門檻模式、領先模式、第一天的行為一律不變。現有測試除了下面明列要改的，都不能改。
- 落後結構：
  - 台積電 [0.12, 0.14]；核心 [8, 9] 檔、每檔 [0.07, 0.09]；尾端 0.008。
  - 現金 [0.015, 0.03]；defensive_min 0；high_beta_cap 0.45；ai_min 0.80。
  - 平日換手 0.15；stance aggressive；beta 不設（None）。
  - 族群上限偏空也用 0.20；高波動股上限 0.07。
- 重建：換手上限 0.80、partial_move 1.0。**11/3 預演後改**：重建不設固定上限（`rebuild.turnover: null`），重建日不跑 LLM（spec §3.2）。遲滯退出 z < 0.5。大盤 5 日 ≤ −8% 只發警告。
- 換手的定義是買進加賣出金額 ÷ 淨值（現行 `gross`），不改。
- 交割緩衝不放寬：`cash_buffer.floor_trade_mult` 0.10 × 買賣合計。所以重建當天的現金可能到 6–8%，這是預期的。
- 檔案寫 LF；commit 不加 Co-Authored-By；中文訊息用繁體；18:30–20:30 不跑完整測試。
- 測試指令：`.venv/Scripts/python -m pytest -q -p no:cacheprovider`。完整測試輸出存到 scratchpad 再看尾端。

## Review Focus

1. **排行榜讀不到或還停在前一天，但前一輪是落後模式**：應維持落後模式，不掉回接近門檻模式後又反向換股。→ Task 3 `test_an_unreadable_board_keeps_the_lag_mode`
2. **清晨輪沿用前一晚的名次狀態時，最後 3 天的判斷要用落後模式的規則**：11/25、11/26 的清晨輪不能提早結束。→ Task 4 `test_the_morning_of_nov_25_runs_in_the_lag_mode`
3. **重建當天有持股停牌**：停牌股不賣不買，其餘照重建；持股檔數仍要合規。→ Task 6 `test_a_halted_holding_stays_through_the_rebuild`
4. **重建日剛好是盤勢改變日或事件日**：上限取 80%，不被 25% 或 12% 蓋掉；不是重建日的落後盤勢改變日，取 15%，不是 25%。→ Task 4 `test_turnover_cap_order`
5. **同一個交易日跑兩次晚上輪**（例如重試）：不重複保留，也不因為第二次跑而失去額度。→ Task 5 `test_a_second_evening_run_for_the_same_day_still_rebuilds`

---

### Task 1: 落後結構不受盤勢影響

**Files:**
- Modify: `config/strategy.yaml`（`rank_rule.lag`）
- Modify: `agent/features/rank.py`（`rank_overlay`）
- Modify: `agent/features/baselines.py`（`_beta_adjust`）
- Modify: `agent/prompt/build.py:83`（盤勢表的 beta 欄）
- Test: `tests/test_rank.py`、新檔 `tests/test_lag_offense.py`

**Interfaces:**
- Produces:
  - `strategy.yaml` 的 `rank_rule.lag` 新鍵：
    - `structure: {cash: [0.015, 0.03], defensive_min: 0.0, high_beta_cap: 0.45, ai_min: 0.80, turnover: 0.15}`
    - `high_vol_cap: 0.07`、`exit_z: 0.5`、`rebuild: {turnover: 0.80, rearm: null}`、`crash_review_5d: -0.08`
    - 刪除 `beta_shift`。
  - `rank_overlay(strategy, "lag")` 回傳的字典：
    - 三種盤勢的 `tsmc`、`cash`、`defensive_min`、`high_beta_cap`、`ai_min`、`turnover` 都換成落後值，`stance` = aggressive，`beta` = None。
    - `theme_group_cap["risk_off"]` = `theme_group_cap["default"]`；`high_vol.cap` = 0.07。
    - `drawdown.stage1_dd` = `drawdown.stage2_dd` = 9.99（關閉）。
    - `regime_change_turnover` = min(原值, 0.15)。
    - `structure.fill_leftover` = True；`last_days_open` = True（Task 4 使用）。

- [ ] **Step 1：改寫 `test_lag_overlay` 並新增測試（先失敗）**
  - `test_lag_overlay`：
    - 三種盤勢 `tsmc == [0.12, 0.14]`、`cash == [0.015, 0.03]`、`defensive_min == 0`、`high_beta_cap == 0.45`、`ai_min == 0.8`、`turnover == 0.15`、`stance == "aggressive"`、`beta is None`。
    - `o["theme_group_cap"]["risk_off"] == 0.20`、`o["high_vol"]["cap"] == 0.07`。
    - `o["drawdown"]["stage2_dd"] > 1`、`o["regime_change_turnover"] == 0.15`。
    - `o["structure"]["fill_leftover"] is True`、`o["last_days_open"] is True`。
    - 原策略字典沒被改到。
  - 改 `test_a_lagging_day_builds_concentrated_baselines_that_still_pass_the_gate` 的偏空斷言：`_Builder(day.ctx, "risk_off").ideal()[0]["2330"] == approx(0.13, abs=0.005)`。
  - 新增 `tests/test_lag_offense.py::test_risk_off_lag_ideal_is_offensive`（用 `_lag_world`，可從 `tests/test_rank.py` 匯入）：偏空理想組合
    - 台積電 ≈ 0.13，沒有 role == "defensive"；
    - 至少 8 檔 core 且每檔 ≥ 0.07；
    - notes 沒有 "too small"；
    - `1 - sum(ideal)` 在 [0.015, 0.03]。
  - 新增 `test_three_lag_baselines_share_the_structure`：三種盤勢的理想組合台積電權重相同、都沒有 defensive、現金目標相同。
  - 新增 `test_drawdown_does_not_turn_a_lag_day_defensive`：`replace(day.ctx, drawdown=0.13)` 的中性 `_Builder`，`key == "neutral"`，notes 沒有 "cash raised"。
  - 新增 `test_no_beta_adjustment_in_the_lag_mode`：落後模式的 `_beta_adjust` 原樣回傳權重（`reg["beta"]` 為 None）。
  - 新增 `test_a_lag_core_drifted_over_10_percent_is_trimmed_outside_the_cap`：持股某核心股 w0 = 0.104 → `trade()` 後 ≤ 0.09，且在 `compliance` 集合裡（不佔換手上限）。
- [ ] **Step 2：執行，確認失敗**
  - 指令：`... -m pytest -q -p no:cacheprovider tests/test_rank.py tests/test_lag_offense.py`
  - 預期：上述測試 FAIL（overlay 仍保留偏空台積電 0.23、`beta` 是區間）。
- [ ] **Step 3：實作**
  - 改 `strategy.yaml`。
  - 改 `rank_overlay`：落後分支照 Produces 套用；`active_share.min_diff_names`、`tail_fixed` 照舊。
  - `_beta_adjust` 開頭：`if self.reg["beta"] is None: return weights`。
  - `build.py` 盤勢表：`beta` 為 None 時印「不設」。
- [ ] **Step 4：執行，確認通過**
  - 同一指令全綠，再跑 `tests/test_prompt*.py tests/test_gate*.py`。
- [ ] **Step 5：commit**
  - `git commit -m "wip(lag): the lag structure no longer follows the regime"`

### Task 2: 權重閉合

**Files:**
- Modify: `agent/features/baselines.py`（`_Builder.ideal` 的核心權重之後、Active Share 修正之前）
- Test: `tests/test_lag_offense.py`

**Interfaces:**
- Consumes：Task 1 的 `structure.fill_leftover`。
- Produces：`_Builder._fill_leftover(weights: dict[str, float], roles: dict[str, str], cash: float, eligible: list[str]) -> dict[str, float]`，只在 `fill_leftover` 為真時呼叫。

- [ ] **Step 1：寫測試（先失敗）**
  - `test_lag_weights_close`：三種盤勢，`abs(sum(ideal) + cash_target - 1) <= 0.005`，`cash_target` 取落後現金中點 0.0225。
  - `test_capped_cores_hand_the_rest_to_tsmc_then_the_next_name`：
    - 把前 9 名都設成 vol20 0.8（高波動上限 0.07），讓核心填不滿。
    - 斷言台積電升到 0.14；仍有剩時，排名第 10 的合格股出現在 ideal。
    - 加總閉合；沒有任何股票超過 0.09（台積電除外）；族群用量 ≤ 0.20 − GROUP_MARGIN。
  - `test_leftover_that_no_name_can_take_stays_cash_with_a_reason`：
    - 用 monkeypatch 把合格股限縮到只剩已選的核心。
    - 斷言 `1 - sum(ideal) > 0.03`，notes 有 "left in cash" 和金額。
  - `test_near_mode_ideal_is_unchanged`：接近門檻模式下，ideal 和 Task 2 之前完全相同（用 `fill_leftover` 不存在的策略字典比對）。
- [ ] **Step 2：執行，確認失敗**
  - 預期：閉合、台積電 0.14 這兩項失敗。
- [ ] **Step 3：實作 `_fill_leftover`**
  - 計算 `left = 1 - cash - sum(weights)`，`left <= 0.005` 就直接回傳。
  - 依序分配：
    1. 台積電加到 `min(reg["tsmc"][1], add_cap["2330"])`。
    2. `eligible` 裡依排名、還沒持有、`_buyable`、`adv20 ≥ core_min_ntd` 的下一名，權重取 min(left, 該股 hi, 族群剩餘空間, 高 beta 剩餘空間)；role 在 ≥ core 下限時記 "core"，否則記 "tail"；持股到 24 檔為止。
    3. 剩下的寫 note：`f"{left:.1%} left in cash: no name can take it (caps)"`。
- [ ] **Step 4：執行，確認通過**，並跑 `tests/test_baselines*.py tests/test_rank.py`。
- [ ] **Step 5：commit** `wip(lag): the lag ideal spends its whole budget`

### Task 3: 遲滯

**Files:**
- Modify: `agent/features/rank.py`（`rank_state` 加參數 `prev_mode: str | None = None`；新函式 `previous_rank_mode(journal: list[dict]) -> str | None`）
- Modify: `agent/day.py`（`rank_state(...)` 呼叫傳 `prev_mode=previous_rank_mode(journal)`）
- Test: `tests/test_rank.py`

**Interfaces:**
- Produces：
  - `previous_rank_mode(journal)`：最後一筆有 `rank.mode` 的紀錄的模式（呼叫端傳入已過濾到交易日之前的 journal）。
  - `rank_state` 的規則：
    - `prev_mode == "lag"` 且 z 不為 None 且 z > `cfg["lag"]["exit_z"]` → "lag"。
    - `prev_mode == "lag"` 且 z 為 None（排行榜讀不到或過期）→ "lag"，note 照舊。

- [ ] **Step 1：寫測試**
  - `test_lag_holds_until_z_falls_below_half`：
    - 用 `test_z_and_the_three_modes` 的方法造 z ≈ 1.0 的排行榜。
    - `prev_mode=None` 時 → "near"；`prev_mode="lag"` 時 → "lag"。
    - z ≈ 0.4 加上 `prev_mode="lag"` → "near"。
  - `test_an_unreadable_board_keeps_the_lag_mode`：payload None、`prev_mode="lag"` → mode "lag"、note 非空。
  - `test_previous_rank_mode_reads_the_last_record`：`[{"rank": {"mode": "near"}}, {"status": "ok"}, {"rank": {"mode": "lag"}}]` → "lag"。
- [ ] **Step 2：執行，確認失敗**
- [ ] **Step 3：實作；`day.py` 傳入 `prev_mode`**
- [ ] **Step 4：執行 `tests/test_rank.py`，確認全部通過**
- [ ] **Step 5：commit** `wip(lag): the lag mode holds until z < 0.5`

### Task 4: 共用的換手上限、最後 3 天的落後例外

**Files:**
- Modify: `agent/features/baselines.py`（新函式 `turnover_cap`；改 `last_days`；`_rebalance` 用 `turnover_cap`）
- Modify: `agent/risk/gate.py:166-168`、`agent/llm_stage.py:159-166`（改用 `turnover_cap`）
- Modify: `agent/run_daily.py:306`（`run_final` 的提前結束改用沿用模式套過 overlay 的策略）
- Test: `tests/test_lag_offense.py`

**Interfaces:**
- Produces：
  - `turnover_cap(S: dict, regime: str, trade_date: date, regime_changed: bool, rebuild: bool, frozen: bool) -> float`
    - 判斷順序：`frozen` → 0.0；`rebuild` → `S["rank_rule"]["lag"]["rebuild"]["turnover"]`；`regime_changed` → `S["regime_change_turnover"]`；事件日 → `S["event_day_turnover"]`；其餘 → `S["regimes"][regime]["turnover"]`。
    - `event_days` 一律先轉成 `date` 再比對。
  - `last_days(trade_date, rules, strategy) -> bool`：
    - 原規則為真，且 `strategy.get("last_days_open")` 為真，且 `trade_date` 不是 `rules["trading_days"][-1]` → False。
    - 其餘照舊。

- [ ] **Step 1：寫測試**
  - `test_turnover_cap_order`：
    - rebuild + regime_changed + 事件日 → 0.80。
    - 落後模式 overlay 後 regime_changed → 0.15。
    - frozen → 0.0；一般日 → 該盤勢 turnover。
  - `test_last_days_open_in_the_lag_mode_except_the_final_day`：用規則的 trading_days 後 3 天。
    - 落後 overlay：11/25、11/26 → False；11/27 → True。
    - 原策略：三天都 True。
  - `test_the_morning_of_nov_25_runs_in_the_lag_mode`：
    - monkeypatch `rules["trading_days"]` 讓測試世界的交易日落在倒數第 3 天。
    - journal 最後一筆 `rank.mode == "lag"`。
    - `run_final` 不回傳「最後 N 個交易日只做合規性交易」的 RunOutcome。
  - `test_gate_and_merge_use_the_same_cap`：同一個 ctx，`gate` 錯誤訊息的上限值和 `llm_stage` 傳給 `merge_decision` 的 `turnover_cap` 相同（monkeypatch `merge_decision` 記下參數）。
- [ ] **Step 2：執行，確認失敗**
- [ ] **Step 3：實作**
  - 三處改用 `turnover_cap`；`rebuild` 先傳 `getattr(ctx, "rebuild", False)`，Task 6 補欄位。
  - `run_final` 在提前結束前用 `rank_overlay(S, (last.get("rank") or {}).get("mode") or "off")` 判斷。
- [ ] **Step 4：執行**新測試，以及 `tests/test_gate*.py tests/test_llm_stage*.py tests/test_logic_bugs_2.py tests/test_run_daily*.py`，確認全部通過。
- [ ] **Step 5：commit** `wip(lag): one turnover cap, and the lag mode trades on 11/25–26`

### Task 5: 重建額度模組

**Files:**
- Create: `agent/features/rebuild.py`
- Test: 新檔 `tests/test_rebuild.py`

**Interfaces:**
- Produces（全部純函式，只有 `reserve`、`note_release` 寫檔）：
  - `REBUILD_FILE = "lag_rebuild.jsonl"`
  - `load_rebuild_log(memory_dir: Path) -> list[dict]`：一行一筆，壞行略過。
  - `reserve(memory_dir: Path, trade_date: date, now: datetime, detail: dict) -> None`：追加 `{"trade_date": "YYYY-MM-DD", "kind": "reserve", "time": iso, **detail}`，flush 加 `os.fsync`。
  - `note_release(memory_dir: Path, log: list[dict], as_of: date | None, outcome: str, now: datetime) -> list[dict]`：
    - 條件：as_of 是某個保留日 T、`outcome.strip().lower()` 是 "voided" 或 "none"、還沒有 T 的 release。
    - 符合就追加 `{"trade_date": T, "kind": "release", "outcome": ..., "time": ...}`，回傳新的 log。
  - `rebuild_state(log: list[dict], trade_date: date, as_of: date | None, outcome: str, rearm: date | None) -> str`：
    - 回傳 "available"、"reserved"、"used"、"released" 之一，依 spec 3.2 的表。
    - rearm 之前的保留不算。
    - 多個保留日時：任何一個（不是當天、也沒歸還）的 T 都讓結果變 "used"。
  - `rebuild_allowed(state: str) -> bool`：只有 "available"、"released"、"reserved" 為真；"reserved" 由 `rebuild_state` 只在 T == trade_date 時回傳。

- [ ] **Step 1：寫測試（`tests/test_rebuild.py`）**
  - `test_no_reservation_is_available`
  - `test_the_reserved_day_itself_may_rebuild_again`：保留 11/5，trade_date 11/5 → "reserved"，allowed。
  - `test_another_day_while_reserved_is_used`：保留 11/5，trade_date 11/6、as_of 11/4（11/5 還沒結算）→ "used"。
  - `test_executed_with_excluded_codes_is_used`：保留 11/5，trade_date 11/6、as_of 11/5、outcome "executed" → "used"。
  - `test_voided_or_none_is_released_and_stays_released`：
    - outcome " Voided " 或 "NONE" → `note_release` 寫入 release，`rebuild_state` 回 "released"。
    - 再隔一天（as_of 11/6、outcome "executed"）仍是 "released"。
  - `test_unknown_missing_or_odd_outcomes_are_used`：outcome "unknown"、""、"partial" 都是 "used"。
  - `test_rerun_is_idempotent`：同一天 `reserve` 兩次、`note_release` 兩次，狀態相同，release 只寫一行。
  - `test_crash_after_submit_counts_as_used`：
    - 只有保留紀錄、沒有任何 journal。
    - 隔天 as_of = T、outcome "unknown" → "used"；outcome "executed" → "used"。
  - `test_rearm_allows_one_more`：保留 11/5 且已用；rearm 11/10、trade_date 11/11 → "available"。
  - `test_a_broken_line_is_skipped`：檔案裡有一行不是 JSON → 其他行照讀。
  - `test_a_second_evening_run_for_the_same_day_still_rebuilds`：保留 11/5 後，同一天再算一次 → "reserved"，allowed。
- [ ] **Step 2：執行，確認失敗**（模組不存在）
- [ ] **Step 3：實作 `agent/features/rebuild.py`**（模組 docstring 寫明 spec 3.2 的狀態表）
- [ ] **Step 4：執行 `tests/test_rebuild.py`，確認全部通過**
- [ ] **Step 5：commit** `wip(lag): the one-time rebuild allowance, derived from a reservation log`

### Task 6: 重建當天的基準組合與閘門

**Files:**
- Modify: `agent/features/baselines.py`（`BaselineContext` 加 `rebuild: bool = False`；`_rebalance`）
- Modify: `agent/risk/gate.py`（`GateContext` 加 `rebuild: bool = False`；E_MIN_HOLD 在 rebuild 時不檢查；換手上限用 `turnover_cap(..., rebuild=ctx.rebuild, ...)`）
- Modify: `agent/day.py`：
  - `prepare_day`：`note_release`、`rebuild_state`；`ctx` 加 `rebuild`。
  - `gate_context` 傳 `day.ctx.rebuild`。
  - 新函式 `without_rebuild(day: DayContext) -> DayContext`。
- Modify: `agent/run_daily.py`（`journal_record` 加 `"lag_rebuild": day.ctx.rebuild`）
- Test: `tests/test_lag_offense.py`

**Interfaces:**
- Consumes：Task 4 的 `turnover_cap`；Task 5 的 `load_rebuild_log`、`note_release`、`rebuild_state`、`rebuild_allowed`。
- Produces：
  - `day.ctx.rebuild: bool`，只有 `rank.mode == "lag"`、非第一天、`rebuild_allowed(...)` 時為真。
  - `without_rebuild(day)`：用 `dataclasses.replace` 換掉 `ctx`（rebuild=False）和 `baselines`（重算 `build_baselines`），其餘不變。
  - baseline notes 的格式：
    - 重建時：`f"rebuild: turnover {total:.1%} needed"`；
    - 超過上限時多一行：`f"rebuild scaled to {cap:.0%}: {total - cap:.1%} left for later days"`。

- [ ] **Step 1：寫測試**
  - `test_the_rebuild_day_moves_all_the_way`（`_lag_world`，ctx `rebuild=True`）：
    - 核心股的最後權重 = 理想權重 ±0.003（`partial_move` 1.0）。
    - 不在理想組合、排名 ≤ 30 的舊持股權重是 0。
    - 持有未滿 5 天的持股可以減碼。
    - notes 有 "rebuild: turnover"。
  - `test_the_day_after_the_rebuild_is_ordinary`：同一個世界 `rebuild=False` → 換手 ≤ 0.15 + 容差，未滿 5 天的持股沒有減碼。
  - `test_a_rebuild_over_80_percent_is_scaled_and_says_so`：monkeypatch `rebuild.turnover` 為 0.30 → notes 有 "rebuild scaled to 30%"，總換手 ≤ 0.30。
  - `test_gate_accepts_the_rebuild_only_on_the_rebuild_day`：同一個 target，GateContext `rebuild=True` 沒有 E_TURNOVER、E_MIN_HOLD；`rebuild=False` 有 E_TURNOVER。
  - `test_a_halted_holding_stays_through_the_rebuild`：ctx `halted={某持股}` → 該股權重 = w0，閘門通過，檔數 20–30。
  - `test_prepare_day_turns_the_rebuild_on_once`：
    - 落後世界、空的保留紀錄 → `day.ctx.rebuild` 為真。
    - 寫入一筆前一個交易日的保留，資料包 as_of 等於該日、outcome "executed" → 為假。
  - `test_journal_records_the_rebuild_flag`：`journal_record(day, v)["lag_rebuild"]` 等於 `day.ctx.rebuild`。
- [ ] **Step 2：執行，確認失敗**
- [ ] **Step 3：實作**
  - `_rebalance` 在 `ctx.rebuild` 時：partial_move 1.0；`tgt is None` 的非凍結持股 → 0.0；跳過 young 保護；cap 用 `turnover_cap`；超過時照現行等比例縮小並加 note。
  - `trade()` 的其他部分（被動超限、清單外出清、`_respect_buckets`、`_cash_floor`）不動。
- [ ] **Step 4：執行**新測試和 `tests/test_baselines*.py tests/test_gate*.py tests/test_rank.py`，確認通過。
- [ ] **Step 5：commit** `wip(lag): the rebuild day moves all the way, within 80%`

### Task 7: 先保留再送出、重建失敗的退路、重建通知

**Files:**
- Modify: `agent/run_daily.py`（`run_prelim`、`run_final` 的送出路徑；新函式 `_reserve_if_rebuild(day, paths)`、`_rebuild_notice(day, v) -> str`）
- Test: `tests/test_lag_offense.py`

**Interfaces:**
- Consumes：Task 5 的 `reserve`；Task 6 的 `without_rebuild`、`day.ctx.rebuild`。
- Produces：
  - `run_prelim` 和 `run_final` 在 `v = program_version(day)` 之後：`if day.ctx.rebuild and v.version != "program": day = without_rebuild(day); v = program_version(day)`，並加 note「重建版本沒通過閘門，改用一般的落後版本」。
  - 任何版本複製到 outbox 之前：`if day.ctx.rebuild: reserve(paths.memory_dir, day.trade_date, now_tpe(), {"mode": day.mode, "version": v.version})`。
  - 重建版本送出後：`notify("落後模式重建", _rebuild_notice(day, v))`。內容包含換手、預估成本（手續費 × 買賣合計 + 證交稅 × 賣出）、元與 % 淨值；有縮小時再加「還差 x%」。

- [ ] **Step 1：寫測試**
  - `test_the_reservation_is_written_before_the_submit`：
    - 自訂 FakeFlowPortal 子類，`submit()` 時讀 `memory/lag_rebuild.jsonl`，記下是否已有當天的保留。
    - 落後世界跑 `run_prelim` → submit 當下保留已存在。
  - `test_a_crash_after_the_submit_still_counts_the_rebuild`：
    - monkeypatch `rd.append_journal` 讓它丟例外，跑 `run_prelim`（`pytest.raises`）。
    - 保留紀錄有當天；journal 沒有這一筆。
    - 用 `rebuild_state(log, 下一個交易日, as_of=當天, outcome="unknown")` → "used"。
  - `test_a_rebuild_that_fails_the_gate_falls_back_to_an_ordinary_lag_version`：
    - monkeypatch `run_gate`：`ctx.rebuild` 時回一個錯誤，否則照常。
    - 結果 `out.status == "ok"`；journal `lag_rebuild` 為 False；保留紀錄沒有當天；notes 有退路說明。
  - `test_an_ordinary_fallback_that_also_fails_ends_in_the_hold_version`：monkeypatch `run_gate` 一律回錯 → version "hold"，沒有保留。
  - `test_the_rebuild_notice_reports_turnover_and_cost`：通知訊息含「換手」「成本」和「%」。
  - `test_a_non_lag_day_never_reserves`：接近門檻模式跑 `run_prelim` → 沒有保留檔。
- [ ] **Step 2：執行，確認失敗**
- [ ] **Step 3：實作**
- [ ] **Step 4：執行**新測試和 `tests/test_run_daily*.py tests/test_rank.py`，確認通過。
- [ ] **Step 5：commit** `wip(lag): reserve before sending, fall back without the rebuild, notify`

### Task 8: 給 Claude 的資料包、大盤 5 日跌 8% 的警告

**Files:**
- Modify: `agent/day.py`（`DayContext` 加 `crash_5d: float | None = None`；`prepare_day` 計算並加 alert）
- Modify: `agent/prompt/build.py`（名次規則那一行、重建那一行、大盤警告那一行）
- Test: `tests/test_lag_offense.py`、`tests/test_rank.py::test_the_packet_tells_claude_the_rank_mode`

**Interfaces:**
- Produces：
  - `crash_5d`：as-of 日的加權指數相對 5 列前的報酬。≤ `rank_rule.lag.crash_review_5d` 時才填，否則 None；缺資料時 None。
  - alert：`("大盤一週跌 {x:.1%}", "落後模式維持進攻結構、不拉高現金；請看 Claude 對核心股的逐檔檢查", "warning")`，不論模式都發。
  - 資料包文字，只在落後模式出現：
    - 名次規則（落後）：`明顯落後（進攻模式）：目標是最後進組內前 6 的機率，第 7 名以後沒有差別；核心 8–9 檔（每檔 7%–9%）、台積電 12%–14%、不設 beta 目標；盤勢只影響排名，不改結構。請集中在最有把握的股票，不要為了安心分散，也不要因為大盤恐慌整體降曝險；論點失效的個股照常換掉`（數字從策略字典取）
    - 重建日：`- 今天是落後模式的一次性重建：換手上限 80%，基準組合已直接移到目標`
    - 大盤警告：`- 大盤 5 日 {x:+.1%}：請逐一檢查核心股的論點是否失效，失效的換掉；不要因為大盤下跌就整體降低持股`

- [ ] **Step 1：寫測試**
  - 改 `test_the_packet_tells_claude_the_rank_mode`：落後模式的資料包含「進攻模式」「前 6 的機率」「不設 beta 目標」，不含「偏空時不降」「偏空除外」。
  - `test_the_rebuild_line_appears_only_on_the_rebuild_day`
  - `test_a_crash_week_raises_one_alert_and_a_packet_line_but_keeps_the_structure`：
    - 面板最後 6 列讓加權 5 日跌 9%。
    - alerts 有一則「大盤一週跌」；落後模式的資料包有「大盤 5 日 -9.0%」。
    - 偏空、中性理想組合的現金目標仍是 0.0225。
  - `test_no_crash_line_above_minus_8_percent`：跌 7% → `crash_5d` 為 None。
- [ ] **Step 2：執行，確認失敗**
- [ ] **Step 3：實作**
- [ ] **Step 4：執行**新測試和 `tests/test_prompt*.py tests/test_rank.py`，確認通過。
- [ ] **Step 5：commit** `wip(lag): the packet states the lag goal; a crash week only raises a review`

### Task 9: 文件、完整測試、壓成一個 commit

**Files:**
- Modify: `docs/2026-10-22-agent-design.md`：
  - §6.4 最後 3 天：落後模式 11/25–26 例外。
  - §6.5 名次規則：落後結構表、遲滯、重建。
  - §11：刪除「最後 3 個交易日是否在落後模式開放換股」，改寫已決定。
  - 附錄 A：新增「11/3 晚上」一列。
- Modify: `config/strategy.yaml` 的 `rank_rule.lag` 註解（指向 spec）。
- Add: `docs/superpowers/specs/2026-11-03-lag-offense-design.md`、本計畫檔。

- [ ] **Step 1：更新文件**
- [ ] **Step 2：完整測試**（避開 18:30–20:30）
  - 指令：`... -m pytest -q -p no:cacheprovider > <scratchpad>/suite_lag.txt 2>&1; tail -3`
  - 預期：全部通過，並維持原本的 2 個 xfailed。
- [ ] **Step 3：自我審查**（使用者規定不開子代理）：照 executing-plans 的審查清單，從頭讀一次 `git diff d7abf0a`，發現問題就補測試並修正。
- [ ] **Step 4：壓成一個 commit**
  - `git reset --soft d7abf0a && git commit -m "feat: the lag mode becomes an offensive book independent of the regime — TSMC 12–14%, cores 7–9%, cash 1.5–3%, no defensive budget or beta target, drawdown cuts off — with a one-time 80% rebuild reserved before sending, a z < 0.5 exit, trading on 11/25–26, and a crash-week review alert"`
  - `git log --oneline -3` 應為：新 commit → `d7abf0a` → `8fe9440`。

### Task 10（11/4 下午）：真實資料驗收，部署門檻

不寫進 repo。scratchpad 寫 `lag_accept.py`（參考 `real_cmp.py`）：
- 用 11/4 的資料包，加上 11/3 晚上存的排行榜。
- 以交易日 11/4 呼叫 `prepare_day`：`runs_dir`、`outbox_dir`、`memory_dir` 都指到 scratchpad；`memory_dir` 先複製真的 `journal.jsonl`。
- 跑 `program_version`；LLM 用 `tests.llm_helpers.FakeRunner` 給一個不偏離的決策，跑 `run_llm_version`。
- 不送出、不呼叫 notify。

報告逐項列出 spec §5 的驗收數值，並和現行版本（`d7abf0a` 的 worktree 跑同一份資料）並排。任何一項不符合就延後部署。通過後由使用者確認，再合併到 main、push，並給部署的 `!` 指令。
