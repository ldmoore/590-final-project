"""Check the study agents are exposed through the shared CLI."""

import pytest

from agents590 import cli


def test_list_study_agents(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--list"]) == 0
    assert set(capsys.readouterr().out.splitlines()) == {
        "lucasdmo_baseline",
        "lucasdmo_combined",
        "lucasdmo_makenomistakes",
        "lucasdmo_no_prompt",
        "lucasdmo_reviewer",
    }


def test_instruction_is_required() -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(["lucasdmo_combined"])
    assert error.value.code == 2
