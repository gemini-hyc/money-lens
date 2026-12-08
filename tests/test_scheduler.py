"""launchd 模板：时间、解释器优先级、不落 Webhook。"""
from pathlib import Path

from scheduler import register


def test_daily_plist_has_weekdays_2230_and_no_webhook():
    text = register.build_plist("daily", root=Path("/repo"), python="/py")
    assert "com.moneylens.daily" in text
    assert text.count("<key>Weekday</key>") == 5
    assert "<key>Hour</key><integer>22</integer><key>Minute</key><integer>30</integer>" in text
    assert "MONEY_LENS_WEBHOOK" not in text
    assert "/repo/scripts/run.py" in text


def test_weekly_plist_has_monday_2245_and_tuesday_2230():
    text = register.build_plist("weekly", root=Path("/repo"), python="/py")
    assert "<key>Weekday</key><integer>1</integer>" in text
    assert "<key>Hour</key><integer>22</integer><key>Minute</key><integer>45</integer>" in text
    assert "<key>Weekday</key><integer>2</integer>" in text
    assert "<key>Hour</key><integer>22</integer><key>Minute</key><integer>30</integer>" in text


def test_install_writes_two_plists(tmp_path):
    files = register.install(out_dir=tmp_path, apply=False, root=Path("/repo"))
    assert {f.name for f in files} == {"com.moneylens.daily.plist", "com.moneylens.weekly.plist"}
    assert all(f.exists() for f in files)


def test_python_priority_env_then_venv(monkeypatch, tmp_path):
    monkeypatch.setenv("MONEY_LENS_PYTHON", "/custom/python")
    assert register.resolve_python(tmp_path) == "/custom/python"

    monkeypatch.delenv("MONEY_LENS_PYTHON")
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python3").touch()
    assert register.resolve_python(tmp_path) == str(venv_bin / "python3")
