import json
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "weekly.json"


def run_weekly(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "platform_core.cli", "weekly", "--input", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def test_weekly_cli_reports_verified_profit() -> None:
    result = run_weekly(EXAMPLE)
    assert result.returncode == 0 and not result.stderr
    data = json.loads(result.stdout)
    assert data["state"] == "succeeded"
    assert data["sources"] == ["example-weekly"]
    assert data["report"]["profit_halalas"] == 430_000


@pytest.mark.parametrize(
    "payload",
    [
        None,
        b"not-json: internal-payload-marker",
        b'{"source_id": "internal-payload-marker"}',
        b" " * (64 * 1024 + 1),
    ],
)
def test_weekly_cli_rejects_invalid_input_without_echo(
    tmp_path: Path, payload: bytes | None
) -> None:
    path = tmp_path / "weekly.json"
    if payload is not None:
        path.write_bytes(payload)
    result = run_weekly(path)
    assert result.returncode == 2 and not result.stdout
    assert "Cannot read the weekly JSON" in result.stderr
    assert "internal-payload-marker" not in result.stderr
