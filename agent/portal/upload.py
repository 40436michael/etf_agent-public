"""Upload a D-Plan on the portal's 文件繳交 page, read the check result, press 送出繳交 and verify (design §5.6).

Writes are button clicks only. The D-Plan is never submitted unless the window is open for its own trade date and
the platform's check passed (with or without warnings).
"""
import re
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from agent.portal.api import SubmissionStatus, submission_status
from agent.portal.session import PortalChanged, open_docs
from agent.timeutil import now_tpe

PENDING = "尚未上傳"
RESULT_TITLE, NEXT_TITLE = "檢核結果", "歷史繳交紀錄"
UPLOAD_BUTTON = re.compile(r"^上傳(試繳)?(檔案|D-Plan)$")
VERDICT_WORDS = ("通過", "錯誤", "警告")


@dataclass(frozen=True)
class UploadResult:
    verdict: str                 # passed, warning, severe, rejected, skipped, unknown
    messages: tuple[str, ...]
    submitted: bool
    status_after: SubmissionStatus | None
    screenshots: tuple[Path, ...]


def classify_result(text: str) -> str:
    if "文件檢查未通過" in text:
        return "rejected"
    if "嚴重錯誤" in text:
        return "severe"
    if "通過" in text and "警告" in text:
        return "warning"
    if "通過" in text:
        return "passed"
    return "unknown"


def _result_text(page: Page) -> str:
    """The 檢核結果 card's lines: after its title line, up to the next card's title (robust to the page's markup).
    The title is matched as a short line of its own: the card's placeholder text also contains the word."""
    lines = [line.strip() for line in page.inner_text("body").splitlines()]
    start = next((i for i, line in enumerate(lines)
                  if line.startswith(RESULT_TITLE) and len(line) <= len(RESULT_TITLE) + 8), None)
    if start is None:
        raise PortalChanged("the 檢核結果 card is missing")
    out = []
    for line in lines[start + 1:]:
        if line.startswith(NEXT_TITLE):
            break
        if line:
            out.append(line)
    return "\n".join(out)


def _shot(page: Page, shots_dir: Path, name: str) -> Path:
    shots_dir.mkdir(parents=True, exist_ok=True)
    path = shots_dir / f"{now_tpe():%H%M%S}_{name}.png"
    page.screenshot(path=str(path), full_page=True)
    return path


def upload_dplan(page: Page, path: Path, *, submit: bool, expect_trade_date: date, shots_dir: Path,
                 cfg: dict) -> UploadResult:
    t = cfg["timeouts"]
    open_docs(page, cfg)
    before = submission_status(page)
    if submit:
        allowed = (before.window_open and before.trading_day == expect_trade_date and before.attempts_remaining > 0)
    else:
        allowed = ((before.rehearsal_open and before.rehearsal_day == expect_trade_date)
                   or (before.window_open and before.trading_day == expect_trade_date))
    if not allowed:
        why = (f"窗口 {before.window_state}（交易日 {before.trading_day}）、試繳 "
               f"{'開放' if before.rehearsal_open else '關閉'}（{before.rehearsal_day}）、D-Plan 交易日 {expect_trade_date}")
        return UploadResult("skipped", (why,), False, before, ())
    page.on("dialog", _accept_dialog)
    try:
        return _upload(page, path, submit, before, shots_dir, t)
    finally:
        page.remove_listener("dialog", _accept_dialog)


def _accept_dialog(dialog) -> None:
    """A native confirm() on 上傳 or 送出繳交: Playwright dismisses dialogs by default, which cancels the click."""
    dialog.accept()


def _upload(page: Page, path: Path, submit: bool, before: SubmissionStatus, shots_dir: Path, t: dict) -> UploadResult:
    inputs = page.locator('input[type=file][accept*="json"]')
    if inputs.count() == 0:
        raise PortalChanged("no JSON file input on /docs")
    inputs.first.set_input_files(str(path))
    page.wait_for_timeout(t["autoupload_s"] * 1000)
    if PENDING in _result_text(page):
        button = page.get_by_role("button", name=UPLOAD_BUTTON)
        if button.count() == 0:
            raise PortalChanged("no D-Plan upload button on /docs")
        button.first.click()

    deadline = time.monotonic() + t["result_s"]
    text = _result_text(page)
    while (PENDING in text or not any(w in text for w in VERDICT_WORDS)) and time.monotonic() < deadline:
        page.wait_for_timeout(500)
        text = _result_text(page)
    if PENDING in text:
        raise PortalChanged(f"no check result after {t['result_s']} s")
    verdict = classify_result(text)
    messages = tuple(line.strip() for line in text.splitlines() if line.strip())
    shots = [_shot(page, shots_dir, "checked")]
    if not submit or verdict not in ("passed", "warning"):
        return UploadResult(verdict, messages, False, submission_status(page), tuple(shots))

    send = page.get_by_role("button", name="送出繳交")
    if send.count() == 0 or not send.first.is_enabled():
        raise PortalChanged("the 送出繳交 button is missing or disabled")
    send.first.click()
    page.wait_for_timeout(1000)
    dialog = page.get_by_role("dialog")
    if dialog.count() and dialog.first.is_visible():
        dialog.first.get_by_role("button", name=re.compile("確認|確定|送出")).first.click()
    deadline = time.monotonic() + t["verify_s"]
    after = submission_status(page)
    while not (after.attempts_used == before.attempts_used + 1 and after.submitted_at) and time.monotonic() < deadline:
        page.wait_for_timeout(3000)
        try:
            after = submission_status(page)
        except PlaywrightError:         # the page may still be re-rendering after the click
            continue
    shots.append(_shot(page, shots_dir, "submitted"))
    ok = after.attempts_used == before.attempts_used + 1 and after.submitted_at is not None
    return UploadResult(verdict, messages, ok, after, tuple(shots))
