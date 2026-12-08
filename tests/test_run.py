"""run.py：幂等标记、退出码、状态文件与 Webhook 元数据。"""
import json

import pandas as pd

from scripts import run


class _Proc:
    def __init__(self, code=0, stdout="", stderr=""):
        self.returncode = code
        self.stdout = stdout
        self.stderr = stderr


def _patch(monkeypatch, tmp_path, proc):
    monkeypatch.setattr(run, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(run, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(run, "_latest_share_date", lambda: pd.Timestamp("2026-12-07"))
    monkeypatch.setattr(run, "_ledger_dates",
                        lambda: (pd.Timestamp("2026-12-07"), pd.Timestamp("2026-12-07")))
    monkeypatch.setattr(run.freshness, "readiness", lambda *a: (True, 1, "T+1"))
    monkeypatch.setattr(run.freshness, "index_trade_dates", lambda: [])
    monkeypatch.setattr(run.subprocess, "run", lambda *a, **k: proc)


def test_daily_success_writes_marker_status_and_webhook(monkeypatch, tmp_path):
    proc = _Proc(0, "页面：/tmp/page.html\n大资金承接观察 2026-12-07（T-1）\n最新单日 +76.3\n")
    _patch(monkeypatch, tmp_path, proc)
    sent = {}
    monkeypatch.setattr(run, "_post_webhook", lambda text, meta: sent.update(text=text, meta=meta))

    assert run.main(["--mode", "daily"]) == 0
    status = json.loads((tmp_path / "state" / "daily_last_run.json").read_text(encoding="utf-8"))
    assert status["exit"] == 0
    assert status["page"] == "/tmp/page.html"
    assert status["lag"] == 1
    assert (tmp_path / "state" / "daily_2026-12-07.done").exists()
    assert "大资金承接观察" in sent["text"]


def test_daily_second_run_skips_without_subprocess(monkeypatch, tmp_path):
    proc = _Proc(0, "大资金承接观察 2026-12-07\n")
    _patch(monkeypatch, tmp_path, proc)
    assert run.main(["--mode", "daily"]) == 0

    monkeypatch.setattr(run.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应再跑")))
    assert run.main(["--mode", "daily"]) == 0
    status = json.loads((tmp_path / "state" / "daily_last_run.json").read_text(encoding="utf-8"))
    assert status["skipped"] == "done"


def test_daily_exit_2_is_propagated_and_not_marked(monkeypatch, tmp_path):
    proc = _Proc(2, "", "ERROR：没有任何一天通过门禁")
    _patch(monkeypatch, tmp_path, proc)

    assert run.main(["--mode", "daily"]) == 2
    status = json.loads((tmp_path / "state" / "daily_last_run.json").read_text(encoding="utf-8"))
    assert status["exit"] == 2
    assert not (tmp_path / "state" / "daily_2026-12-07.done").exists()


def test_daily_old_share_is_exit_1_even_if_old_marker_exists(monkeypatch, tmp_path):
    today = pd.Timestamp.today().normalize()
    expected = today - pd.Timedelta(days=1)
    older = expected - pd.Timedelta(days=1)
    _patch(monkeypatch, tmp_path, _Proc(0, ""))
    monkeypatch.setattr(run, "_latest_share_date", lambda: older)
    monkeypatch.setattr(run.freshness, "index_trade_dates", lambda: [older, expected, today])
    monkeypatch.setattr(run, "_post_webhook", lambda *a: None)
    monkeypatch.setattr(run.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应跑")))

    assert run.main(["--mode", "daily"]) == 1
    status = json.loads((tmp_path / "state" / "daily_last_run.json").read_text(encoding="utf-8"))
    assert status["exit"] == 1
    assert "数据未就绪" in status["message"]


def test_weekly_uses_week_end_marker(monkeypatch, tmp_path):
    proc = _Proc(0, "页面：/tmp/week.html\n周报已生成\n")
    _patch(monkeypatch, tmp_path, proc)
    monkeypatch.setattr(run.weeks, "previous_week",
                        lambda *a: (pd.Timestamp("2026-12-04"), 5, pd.Timestamp("2026-11-30")))
    monkeypatch.setattr(run, "_post_webhook", lambda text, meta: None)

    assert run.main(["--mode", "weekly"]) == 0
    status = json.loads((tmp_path / "state" / "weekly_last_run.json").read_text(encoding="utf-8"))
    assert status["week_end"] == "2026-12-04"
    assert status["as_of"] == "2026-12-04"
    assert (tmp_path / "state" / "weekly_2026-12-04.done").exists()


def test_webhook_payload_is_text_and_not_stored(monkeypatch, tmp_path):
    sent = {}

    class _Resp:
        def read(self):
            return b"{}"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        sent["url"] = req.full_url
        sent["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp()

    monkeypatch.setattr(run, "LOG_DIR", tmp_path)
    monkeypatch.setenv("MONEY_LENS_WEBHOOK", "http://hook.invalid/secret")
    monkeypatch.setattr(run.urllib.request, "urlopen", fake_urlopen)

    run._post_webhook("hello", {"mode": "daily", "exit": 0})
    assert sent["body"]["msg_type"] == "text"
    assert sent["body"]["content"]["text"] == "hello"
    assert sent["body"]["meta"]["mode"] == "daily"
    # 只把 token 放在 URL 里发送，不写进日志/状态
    log = next(tmp_path.glob("*.log")).read_text(encoding="utf-8")
    assert "secret" not in log
