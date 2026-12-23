"""Submit a PDF to an explicitly selected local CUPS queue."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path


def print_pdf(
    path: Path,
    *,
    printer: str,
    copies: int = 1,
    sides: str = "two-sided-long-edge",
) -> str:
    """Submit a PDF once and return the CUPS job ID, without waiting for printing."""
    path = Path(path).resolve()
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ValueError(f"PDF file not found: {path}")
    if not printer or printer.startswith("-"):
        raise ValueError("a CUPS printer queue name is required")
    if copies < 1:
        raise ValueError("copies must be at least 1")
    if sides not in {"one-sided", "two-sided-long-edge", "two-sided-short-edge"}:
        raise ValueError("invalid sides option")

    result = subprocess.run(
        ["lp", "-d", printer, "-n", str(copies), "-o", f"sides={sides}", str(path)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "LC_ALL": "C"},
    )
    match = re.search(r"^request id is (\S+)", result.stdout, re.MULTILINE)
    if not match:
        raise RuntimeError(f"CUPS accepted the job but returned an unexpected response: {result.stdout.strip()}")
    return match.group(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit a PDF to a local CUPS printer queue.")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--printer", required=True, help="CUPS queue name")
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument(
        "--sides",
        choices=("one-sided", "two-sided-long-edge", "two-sided-short-edge"),
        default="two-sided-long-edge",
    )
    args = parser.parse_args()
    try:
        job = print_pdf(args.pdf, printer=args.printer, copies=args.copies, sides=args.sides)
    except (ValueError, OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        parser.exit(1, f"{detail}\n")
    print(job)


if __name__ == "__main__":
    main()
