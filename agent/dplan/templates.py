"""Fixed-format narratives for the program version (design §5.5): every number comes from the facts."""
from agent.dplan.model import InferenceSpec, MarketViewSpec
from agent.features.factors import StockFeatures
from agent.features.regime import RegimeResult
from agent.universe import StockInfo

REGIME_ZH = {"risk_on": "偏多", "neutral": "中性", "risk_off": "偏空"}
SIGNAL_ZH = {"taiex_trend": "加權趨勢", "otc_5d": "櫃買 5 日", "volatility": "波動", "foreign_fx": "外資與匯率",
             "sox_5d": "費半 5 日", "breadth_5d": "市場廣度"}
ROLE_ZH = {"tsmc": "主題錨", "core": "核心", "defensive": "防守池", "tail": "尾端"}
ACTION_ZH = {"BUY": "新建倉", "ADD": "加碼", "TRIM": "減碼", "SELL_ALL": "出清", "HOLD": "續抱"}
STANCE = {"risk_on": "aggressive", "neutral": "neutral", "risk_off": "defensive"}      # §5.3: stance follows the regime
CONFIDENCE = {"low": 0.3, "mid": 0.6, "high": 0.85}          # D-Plan confidence is an optional 0–1 number


def program_market_view(r: RegimeResult, used: str, stance: str, fact_keys: tuple[str, ...]) -> MarketViewSpec:
    detail = "、".join(f"{SIGNAL_ZH[k]} {v:+d}" for k, v in r.signals.items())
    logic = (f"盤勢分數 {r.score:+d}（{detail}），依規則建議{REGIME_ZH[r.suggested]}，"
             f"採用{REGIME_ZH[used]}基準組合，由程式依因子模型與風控規則產生。")
    direction = {"risk_on": 1, "risk_off": -1}.get(used, 0)
    opposite = [SIGNAL_ZH[k] for k, v in r.signals.items() if direction and v == -direction]
    counter = f"與結論方向相反的訊號：{'、'.join(opposite)}" if opposite else None
    return MarketViewSpec(fact_keys, logic, used, stance, counter)


def stock_inference(code: str, info: StockInfo, f: StockFeatures, rank: int | None, role: str,
                    target_weight: float, action: str, fact_key: str,
                    filled_weight: float | None = None) -> InferenceSpec:
    """`target_weight` is the decision's field (the lot midpoint); `filled_weight` what whole lots come to."""
    bits = []
    if f.raw.get("yoy3m") is not None:
        bits.append(f"近 3 月營收年增 {f.raw['yoy3m']:+.1%}")
    if f.raw.get("flow_trust") is not None:
        bits.append(f"投信 10 日買超占成交 {f.raw['flow_trust']:+.1%}")
    rank_text = f"綜合分數第 {rank} 名" if rank else f"依{ROLE_ZH.get(role, role)}的配置規則，不參與 AI 綜合排名"
    weight = f"目標權重 {target_weight:.2%}"
    if filled_weight is not None and abs(filled_weight - target_weight) >= 0.00005:
        weight += f"（取整成整張後約 {filled_weight:.2%}）"
    logic = (f"{code} {info.name}（{ROLE_ZH.get(role, role)}）：{'、'.join(bits) or '因子資料不足'}，{rank_text}，"
             f"依因子模型{ACTION_ZH.get(action, action)}，{weight}。")
    counter = None
    if f.ret20 is not None and f.ret20 < 0:
        counter = f"近 20 日下跌 {abs(f.ret20):.1%}"
    elif f.raw.get("yoy3m") is not None and f.raw["yoy3m"] < 0:
        counter = "近 3 月營收年減"
    return InferenceSpec(f"inf.{code}", (fact_key,), logic, counter)


def receivable_inference(codes: tuple[str, ...]) -> InferenceSpec:
    return InferenceSpec("inf.receivable", ("acct",),
                         f"{'、'.join(codes)} 只有應收配股，賽期內不能賣出，也不計入持股檔數，所以不下單。", None)


def off_list_inference(codes: tuple[str, ...]) -> InferenceSpec:
    return InferenceSpec("inf.off_list", ("acct",),
                         f"{'、'.join(codes)} 不在競賽公告的 150 檔標的池內，依規則以前一日收盤價出清，不再持有。", None)
