"""Zero-shot Kronos forecasts on the nn_ic.py data and test period (research only, never prod).
For every sampled test day t and stock: the last CONTEXT daily bars (dividend-adjusted OHLC, volume) up to t go in,
Kronos samples PRED future bars; the samples are split in two halves (A, B) so the noise of the average can be measured.
usage: python -I kronos_forecast.py DATA_DIR UNIVERSE_CSV SRC_DIR HF_DIR OUT_CSV [--every 5] [--samples 8] [--context 400]
       [--pred 21] [--threads 8] [--days 0] [--batch 600] [--seed 0] [--model Kronos-small] [--device cpu]"""
import argparse
import csv
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
for a in ("data", "universe", "src", "hf", "out"):
    ap.add_argument(a)
ap.add_argument("--every", type=int, default=5)
ap.add_argument("--samples", type=int, default=8)
ap.add_argument("--context", type=int, default=400)
ap.add_argument("--pred", type=int, default=21)
ap.add_argument("--threads", type=int, default=8)
ap.add_argument("--days", type=int, default=0, help="only the first N sampled days (benchmark)")
ap.add_argument("--batch", type=int, default=600, help="sequences x samples per forward pass")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--model", default="Kronos-small", help="model folder under HF_DIR")
ap.add_argument("--device", default="cpu", help="cpu or cuda:0")
args = ap.parse_args()

import torch  # noqa: E402

sys.path.insert(0, args.src)
from model import Kronos, KronosPredictor, KronosTokenizer  # noqa: E402

torch.set_num_threads(args.threads)
torch.manual_seed(args.seed)
TPE = timezone(timedelta(hours=8))
data = Path(args.data)
uni = {r["code"]: r for r in csv.DictReader(open(args.universe, encoding="utf-8-sig"))}


def bars(name: str) -> pd.DataFrame:            # nn_ic.py's loader, plus the open
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.v > 0]


B, TPs = {}, {}
for code, info in uni.items():
    df = bars(f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json")
    f = df.a / df.c
    B[code] = pd.DataFrame({"open": df.o * f, "high": df.h * f, "low": df.l * f, "close": df.a, "volume": df.v.astype(float)})
    TPs[code] = (df.h + df.l + df.c) / 3 * f
TP = pd.DataFrame(TPs).sort_index().iloc[:-1]                  # same calendar as nn_ic.py
dates = TP.index
Y = TP.shift(-21) / TP.shift(-1) - 1
test = [d for d in dates if d >= pd.Timestamp("2025-11-07") and Y.loc[d].notna().sum() >= 80]
days = test[::args.every][: args.days or None]
print(f"test days {len(test)} ({test[0].date()}..{test[-1].date()}), sampled every {args.every}: {len(days)}; "
      f"context {args.context}, pred {args.pred}, samples {args.samples} (2 halves), threads {args.threads}, "
      f"{args.model} on {args.device}", flush=True)

hf = Path(args.hf)
tokenizer = KronosTokenizer.from_pretrained(str(hf / "Kronos-Tokenizer-base"))
model = Kronos.from_pretrained(str(hf / args.model))
print(f"loaded; training flags before eval(): model {model.training}, tokenizer {tokenizer.training}", flush=True)
model.eval(), tokenizer.eval()
pred = KronosPredictor(model, tokenizer, device=args.device, max_context=512)
gpu = args.device.startswith("cuda")

out = Path(args.out)
done = set()
if out.exists():
    done = {r["date"] for r in csv.DictReader(open(out, encoding="utf-8"))}
fields = ["date", "code", "last_close"] + [f"{h}_{k}" for h in "AB" for k in ("tp1", "tpN", "c20", "cmean")]
new = not out.exists()
fh = open(out, "a", newline="", encoding="utf-8")
w = csv.DictWriter(fh, fieldnames=fields)
if new:
    w.writeheader()
half = args.samples // 2
per = max(1, args.batch // half)
pos = {d: i for i, d in enumerate(dates)}
for d in days:
    if str(d.date()) in done:
        continue
    t0 = time.time()
    future = pd.Series(dates[pos[d] + 1: pos[d] + 1 + args.pred])
    items = []
    for code, df in B.items():
        hist = df.loc[:d]
        if len(hist) >= args.context and hist.index[-1] == d:
            hist = hist.iloc[-args.context:]
            items.append((code, hist, pd.Series(hist.index)))
    res = {code: {"date": str(d.date()), "code": code, "last_close": float(h.close.iloc[-1])} for code, h, _ in items}
    for tag in "AB":
        for s in range(0, len(items), per):
            chunk = items[s:s + per]
            outs = pred.predict_batch([h for _, h, _ in chunk], [x for _, _, x in chunk], [future] * len(chunk),
                                      pred_len=args.pred, T=1.0, top_p=0.9, sample_count=half, verbose=False)
            for (code, _, _), p in zip(chunk, outs):
                tp = (p.high + p.low + p.close) / 3
                r = res[code]
                r[f"{tag}_tp1"], r[f"{tag}_tpN"] = float(tp.iloc[0]), float(tp.iloc[-1])
                r[f"{tag}_c20"], r[f"{tag}_cmean"] = float(p.close.iloc[min(19, args.pred - 1)]), float(p.close.mean())
    for r in res.values():
        w.writerow(r)
    fh.flush()
    peak = f", GPU peak {torch.cuda.max_memory_allocated() / 1e9:.1f} GB" if gpu else ""
    print(f"{d.date()}: {len(items)} stocks, {time.time() - t0:.0f}s{peak}", flush=True)
fh.close()
