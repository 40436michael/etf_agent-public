"""python -m agent.portal login | status | download --to DIR | rehearse D-PLAN | submit D-PLAN

login     open a visible browser on the portal; log in by hand once (again whenever a run says the login expired)
status    print the submission window, rehearsal and D-Plan state (no cookies, no personal data)
download  save the current DataPack into DIR (use a scratch folder, not the production inbox)
rehearse  upload during the pre-contest rehearsal and print the check result (never submits)
submit    upload, and press 送出繳交 if the check passes and the window is open for the file's trade date
"""
import json
import sys
from datetime import date
from pathlib import Path

from agent.config import load_paths, load_portal
from agent.ingest.datapack import load_datapack
from agent.portal.api import download_datapack
from agent.portal.session import SessionExpired, api_get, login_interactive, open_docs, open_portal
from agent.portal.upload import upload_dplan
from agent.timeutil import now_tpe


def _status(cfg: dict) -> int:
    with open_portal(cfg) as page:
        open_docs(page, cfg)
        try:
            t = api_get(page, "/api/submissions/today/")
        except SessionExpired:
            print("網站登入已過期，請執行 python -m agent.portal login")
            return 2
    w, r, d = t["window"], t["rehearsal"], t["dplan"]
    print(f"日期 {t['date']}｜繳交窗口 {w['state']}（交易日 {w['trading_day']}）")
    print(f"開賽前試繳 {r['state']}（交易日 {r['trading_day']}，到 {r['closes_at']}）")
    print(f"D-Plan {d['status']}｜已送出 {d['attempts_used']} 次、剩 {d['attempts_remaining']} 次")
    print(f"策略說明文件 {t['prospectus']['status']}")
    return 0


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cfg = load_portal()
    if argv[:1] == ["login"]:
        ok = login_interactive(cfg)
        print("已登入" if ok else "等了 10 分鐘仍未登入，請再執行一次")
        return 0 if ok else 2
    if argv[:1] == ["status"]:
        return _status(cfg)
    if argv[:1] == ["download"] and len(argv) == 3 and argv[1] == "--to":
        with open_portal(cfg) as page:
            open_docs(page, cfg)
            path = download_datapack(page, Path(argv[2]), cfg["team_internal_id"])
        dp = load_datapack(path)
        print(f"{path}｜trade_date {dp.trade_date}｜generated_at {dp.generated_at.isoformat()}｜missing {list(dp.missing)}")
        return 0
    if argv[:1] in (["rehearse"], ["submit"]) and len(argv) == 2:
        path = Path(argv[1])
        trade_date = date.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["trade_date"])
        shots = load_paths().runs_dir / "portal" / f"{now_tpe():%Y%m%d-%H%M%S}"
        with open_portal(cfg) as page:
            r = upload_dplan(page, path, submit=argv[0] == "submit", expect_trade_date=trade_date, shots_dir=shots,
                             cfg=cfg)
        print(f"verdict {r.verdict}｜submitted {r.submitted}")
        for m in r.messages:
            print(f"  {m}")
        for s in r.screenshots:
            print(f"screenshot {s}")
        return 0 if r.verdict in ("passed", "warning") else 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
