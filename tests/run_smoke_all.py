#!/usr/bin/env python3
"""Run every offline smoke test in one command (pure standard library).

Usage:
    python tests/run_smoke_all.py
    python tests/run_smoke_all.py --only smoke_v3*.py
    python tests/run_smoke_all.py --list
    python tests/run_smoke_all.py --fail-fast --timeout 120

The runner sets PYTHONPATH to the repository root so older smoke scripts
(which do not bootstrap sys.path themselves) behave the same as newer ones.
It never touches the network or real API keys; tests that need live keys
belong in acceptance_*.py and are intentionally not discovered here.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"


def discover(patterns: list[str] | None) -> list[Path]:
    files: list[Path] = []
    for pat in patterns or ["smoke*.py"]:
        files.extend(TESTS.glob(pat))
    # De-duplicate and keep stable order: smoke.py first, then versioned scripts.
    unique = {p.resolve(): p for p in files if p.is_file()}
    return sorted(unique.values(), key=lambda p: (p.name != "smoke.py", p.name))


def _tail(text: str, limit: int = 2000) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…\n" + text[-limit:]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", action="append", metavar="GLOB",
                    help="only run matching file names under tests/ (repeatable)")
    ap.add_argument("--timeout", type=int, default=120,
                    help="per-script timeout in seconds (default: 120)")
    ap.add_argument("--fail-fast", action="store_true")
    ap.add_argument("--list", action="store_true", help="list discovered scripts")
    args = ap.parse_args(argv)

    scripts = discover(args.only)
    if not scripts:
        print("No smoke scripts found under %s" % TESTS, file=sys.stderr)
        return 2
    if args.list:
        for p in scripts:
            print(p.relative_to(ROOT).as_posix())
        return 0

    env = dict(os.environ)
    old_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + old_pp if old_pp else "")

    failures: list[tuple[str, str]] = []
    passed = 0
    t0 = time.time()
    for p in scripts:
        rel = p.relative_to(ROOT).as_posix()
        started = time.time()
        try:
            proc = subprocess.run(
                [sys.executable, str(p)], cwd=str(ROOT), env=env,
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=args.timeout,
            )
            elapsed = time.time() - started
            if proc.returncode == 0:
                passed += 1
                print("[PASS] %-28s %6.1fs" % (rel, elapsed), flush=True)
            else:
                detail = _tail((proc.stderr or "") + "\n" + (proc.stdout or ""))
                failures.append((rel, detail))
                print("[FAIL] %-28s %6.1fs (exit %s)" % (
                    rel, elapsed, proc.returncode), flush=True)
                if args.fail_fast:
                    print(detail, file=sys.stderr)
                    break
        except subprocess.TimeoutExpired:
            elapsed = time.time() - started
            failures.append((rel, "TIMEOUT after %ss" % args.timeout))
            print("[FAIL] %-28s %6.1fs (timeout)" % (rel, elapsed), flush=True)
            if args.fail_fast:
                break

    total = len(scripts)
    print("\nSmoke summary: %d/%d passed, %d failed, %.1fs" % (
        passed, total, len(failures), time.time() - t0))
    if failures:
        print("\nFailure details:")
        for rel, detail in failures:
            print("\n### %s\n%s" % (rel, detail))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())