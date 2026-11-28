from datetime import date
from pathlib import Path

import pytest

from agent.config import load_portal
from agent.portal.session import PortalChanged, SessionExpired
from agent.portal.upload import classify_result, upload_dplan

DPLAN = Path(__file__).parent / "fixtures" / "dplan" / "D-Plan_TEAM_042_2026-10-28.json"
CFG = load_portal() | {"timeouts": {"navigation_s": 10, "autoupload_s": 0.5, "result_s": 10, "verify_s": 10,
                                     "login_s": 3}}


def upload(page, fake, tmp_path, *, submit=True, day=date(2026, 10, 28)):
    return upload_dplan(page, DPLAN, submit=submit, expect_trade_date=day, shots_dir=tmp_path, cfg=CFG)


def test_classify_result():
    assert classify_result("檢核通過，待送出") == "passed"
    assert classify_result("檢核通過，有 1 項警告") == "warning"
    assert classify_result("發現嚴重錯誤警告") == "severe"
    assert classify_result("文件檢查未通過") == "rejected"
    assert classify_result("處理中") == "unknown"


def test_passed_is_submitted_and_verified(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day, fake.verdict_text = True, "2026-10-28", "檢核通過，待送出"
    r = upload(page, fake, tmp_path)
    assert r.verdict == "passed" and r.submitted and r.status_after.attempts_used == 1 and fake.received == 1
    assert r.screenshots and all(p.exists() for p in r.screenshots)


def test_native_confirm_dialogs_are_accepted(fake_portal_page, tmp_path):     # Review Focus 2
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day, fake.native_confirm = True, "2026-10-28", True
    r = upload(page, fake, tmp_path)
    assert r.verdict == "passed" and r.submitted and fake.received == 1


def test_an_in_page_dialog_is_confirmed(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day, fake.dom_confirm = True, "2026-10-28", "確定"
    r = upload(page, fake, tmp_path)
    assert r.submitted and fake.received == 1


def test_waits_for_the_page_to_sign_in_before_reading_the_api(fake_portal_page, tmp_path):     # seen 10/24
    page, fake = fake_portal_page
    fake.rehearsal_open, fake.signin_delay_s = True, 1.5
    r = upload(page, fake, tmp_path, submit=False, day=date(2026, 10, 27))
    assert r.verdict == "passed" and not r.submitted


def test_a_login_that_never_signs_in_is_reported_as_expired(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.rehearsal_open, fake.logged_in = True, False
    with pytest.raises(SessionExpired):
        upload(page, fake, tmp_path, submit=False, day=date(2026, 10, 27))


def test_rejected_or_severe_is_never_submitted(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day = True, "2026-10-28"
    for text, verdict in (("文件檢查未通過：缺少 orders", "rejected"), ("發現嚴重錯誤警告：當日加碼個股權重", "severe")):
        fake.verdict_text = text
        r = upload(page, fake, tmp_path)
        assert r.verdict == verdict and not r.submitted
    assert fake.received == 0


def test_other_trading_day_uploads_nothing(fake_portal_page, tmp_path):    # Review Focus 4
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day = True, "2026-10-29"
    r = upload(page, fake, tmp_path)
    assert r.verdict == "skipped" and not r.submitted and fake.uploads == 0


def test_rehearsal_reads_the_verdict_without_submitting(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.rehearsal_open, fake.verdict_text = True, "檢核通過（試繳不收件）"
    r = upload(page, fake, tmp_path, submit=False, day=date(2026, 10, 27))
    assert r.verdict == "passed" and not r.submitted and fake.uploads == 1 and fake.received == 0


def test_missing_controls_raise_portal_changed(fake_portal_page, tmp_path):    # Review Focus 2
    page, fake = fake_portal_page
    fake.window_open, fake.trading_day, fake.has_json_input = True, "2026-10-28", False
    with pytest.raises(PortalChanged):
        upload(page, fake, tmp_path)
