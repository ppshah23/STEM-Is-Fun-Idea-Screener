"""Run every test file in tests/ and report one summary.

The suites are framework-free on purpose (see test_level_matrix.py): each file
is a plain script of asserts that runs under a bare `python`, with no pytest
and no API key. This runner just executes each of them in a subprocess so one
file crashing on import can't take the rest down, and exits non-zero if
anything failed -- which is what makes it usable as a pre-commit or CI step.

Run with: python tests/run_all.py
"""
import subprocess
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).parent


def main() -> int:
    files = sorted(p for p in TESTS_DIR.glob("test_*.py"))
    if not files:
        print("No test files found.")
        return 1

    results = []
    for path in files:
        completed = subprocess.run(
            [sys.executable, str(path)],
            capture_output=True,
            text=True,
            cwd=TESTS_DIR.parent,
        )
        # Each suite prints its own "N/M tests passed." as its last useful line.
        tail = [line for line in completed.stdout.splitlines() if line.strip()]
        summary = tail[-1] if tail else "(no output)"
        if completed.returncode != 0 and "failed" not in summary:
            # Crashed rather than failed an assert -- surface the traceback.
            summary = (completed.stderr.strip().splitlines() or ["(crashed)"])[-1]
        results.append((path.name, completed.returncode, summary, completed))

        status = "ok" if completed.returncode == 0 else "FAIL"
        print(f"[{status:4}] {path.name:34} {summary}")

    failed = [r for r in results if r[1] != 0]
    print()
    if not failed:
        print(f"All {len(results)} test files passed.")
        return 0

    for name, _, _, completed in failed:
        print(f"--- {name} ---")
        for line in completed.stdout.splitlines():
            if line.startswith("FAIL"):
                print(f"  {line}")
        if completed.stderr.strip():
            print("  " + completed.stderr.strip().replace("\n", "\n  "))

    print(f"\n{len(failed)} of {len(results)} test files failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
