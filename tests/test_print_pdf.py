import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from study_kit.print_pdf import print_pdf


def test_submit_pdf_and_report_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "a document.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    lp = tmp_path / "lp"
    lp.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "open(os.environ['LP_LOG'], 'w').write(json.dumps(sys.argv[1:]))\n"
        "print('request id is office-42 (1 file(s))')\n"
    )
    lp.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    log = tmp_path / "args.json"
    monkeypatch.setenv("LP_LOG", str(log))
    result = subprocess.run(
        [sys.executable, "-m", "study_kit.print_pdf", str(pdf), "--printer", "office",
         "--copies", "2", "--sides", "two-sided-long-edge"],
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == "office-42"
    assert json.loads(log.read_text()) == [
        "-d", "office", "-n", "2", "-o", "sides=two-sided-long-edge", str(pdf),
    ]


def test_invalid_input_and_cups_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "document.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ValueError):
        print_pdf(tmp_path / "missing.pdf", printer="office")
    with pytest.raises(ValueError):
        print_pdf(pdf, printer="office", copies=0)
    lp = tmp_path / "lp"
    lp.write_text("#!/bin/sh\necho 'printer unavailable' >&2\nexit 1\n")
    lp.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(subprocess.CalledProcessError, match="returned non-zero") as exc:
        print_pdf(pdf, printer="office")
    assert "printer unavailable" in exc.value.stderr
