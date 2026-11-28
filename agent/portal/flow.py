"""The portal as the daily run uses it: one small interface, so the run can be tested without a browser."""
from datetime import date
from pathlib import Path
from typing import Protocol

from agent.portal.api import (PortalOrders, SubmissionStatus, download_datapack, portal_trades, submission_status,
                              submitted_orders)
from agent.portal.session import api_get, open_docs, open_portal
from agent.portal.upload import UploadResult, upload_dplan


class Portal(Protocol):
    def download(self, inbox: Path) -> Path: ...

    def status(self) -> SubmissionStatus: ...

    def orders(self) -> PortalOrders: ...

    def submit(self, path: Path, trade_date: date, shots_dir: Path) -> UploadResult: ...

    def ranking(self) -> dict | None: ...

    def trades(self) -> dict: ...


class RealPortal:
    """Each call opens the persistent headless browser, goes to /docs, does one thing and closes."""

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def download(self, inbox: Path) -> Path:
        with open_portal(self.cfg) as page:
            open_docs(page, self.cfg)
            return download_datapack(page, inbox, self.cfg["team_internal_id"])

    def status(self) -> SubmissionStatus:
        with open_portal(self.cfg) as page:
            open_docs(page, self.cfg)
            return submission_status(page)

    def orders(self) -> PortalOrders:
        with open_portal(self.cfg) as page:
            open_docs(page, self.cfg)
            return submitted_orders(page)

    def trades(self) -> dict:
        with open_portal(self.cfg) as page:
            open_docs(page, self.cfg)
            return portal_trades(page)

    def submit(self, path: Path, trade_date: date, shots_dir: Path) -> UploadResult:
        with open_portal(self.cfg) as page:
            return upload_dplan(page, path, submit=bool(self.cfg["auto_submit"]), expect_trade_date=trade_date,
                                shots_dir=shots_dir, cfg=self.cfg)

    def ranking(self) -> dict:
        """/api/context/ (who and which group we are) and every page of /api/ranking/."""
        with open_portal(self.cfg) as page:
            open_docs(page, self.cfg)
            context = api_get(page, "/api/context/")
            first = api_get(page, "/api/ranking/")
            results, nxt = list(first.get("results") or []), first.get("next")
            for _ in range(50):
                if not nxt:
                    break
                more = api_get(page, "/api/ranking/" + nxt.split("/api/ranking/", 1)[-1])
                results += more.get("results") or []
                nxt = more.get("next")
            return {"context": context, "meta": first.get("meta"), "results": results}
