"""Storage separation (observed vs mock), report banner and an end-to-end CLI run in a temp dir."""

import json

import pytest

from viktor_lab import cli, store


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("VIKTOR_LAB_ROOT", str(tmp_path))
    cli.main(["generate", "--seeds", "1"])
    return tmp_path


def test_mock_records_never_land_in_observed(lab):
    cli.main(["mock"])
    assert store.load_records("observed") == []
    assert all(r["source"] == "mock" for r in store.load_records("mock"))


def test_misfiled_record_is_rejected(lab):
    cli.main(["mock"])
    src = next((lab / "runs" / "mock").glob("*.json"))
    (lab / "runs" / "observed").mkdir(parents=True, exist_ok=True)
    (lab / "runs" / "observed" / src.name).write_text(src.read_text())
    with pytest.raises(ValueError, match="source='mock'"):
        store.load_records("observed")


def test_mock_report_has_banner_and_observed_does_not(lab):
    cli.main(["mock"])
    cli.main(["report", "--source", "mock"])
    cli.main(["report", "--source", "observed"])
    assert "MOCK DATA - NOT OBSERVATIONS" in (lab / "reports" / "mock_report.md").read_text()
    obs = (lab / "reports" / "observed_report.md").read_text()
    assert "MOCK DATA" not in obs and "No responses imported yet" in obs


def test_import_evaluate_roundtrip(lab, tmp_path, capsys):
    resp = tmp_path / "r.txt"
    resp.write_text("not json at all")
    cli.main(["import", "echo-s1-control", "decide", str(resp), "--channel", "viktor-web"])
    with pytest.raises(FileExistsError):
        cli.main(["import", "echo-s1-control", "decide", str(resp)])
    cli.main(["evaluate"])
    results = json.loads((lab / "runs" / "observed" / "results.json").read_text())
    assert len(results) == 1
    assert results[0]["failure_patterns"] == ["invalid_json"]
    assert results[0]["prompt_hash_ok"] is True


def test_prompt_hash_detects_changed_scenario(lab, tmp_path):
    resp = tmp_path / "r.txt"
    resp.write_text("{}")
    cli.main(["import", "echo-s1-control", "decide", str(resp)])
    p = lab / "scenarios" / "echo-s1-control.json"
    d = json.loads(p.read_text())
    d["steps"][0]["task"] += " (edited)"
    p.write_text(json.dumps(d))
    results = store.load_records("observed")
    from viktor_lab.evaluate import evaluate_records
    res = evaluate_records(store.load_scenarios(), results, lambda s, n: {})
    assert res[0]["prompt_hash_ok"] is False


def test_empty_import_refused(lab, tmp_path):
    resp = tmp_path / "r.txt"
    resp.write_text("   \n")
    with pytest.raises(SystemExit):
        cli.main(["import", "echo-s1-control", "decide", str(resp)])
