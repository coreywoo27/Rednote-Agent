import json

from rednote_agent.cli import main


def test_demo_export_and_dedup(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text("")
    db = tmp_path / "demo.db"
    assert main(["demo", "--config", str(config), "--db", str(db)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["drafts"], result["skipped"], result["published"]) == (2, 1, 0)
    assert main(["demo", "--config", str(config), "--db", str(db)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["visited"] == 0 and result["duplicates"] == 3


def test_publish_requires_explicit_flag_and_bad_override(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text("[session]\ndry_run=false\n")
    assert main(["run", "--config", str(config)]) == 1
    assert "--publish" in capsys.readouterr().err
    assert main(["demo", "--config", str(config), "--max-notes", "-1"]) == 1
