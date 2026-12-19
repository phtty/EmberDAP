# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Run all offline GUI test scripts with a consistent environment.

Usage:
    .venv/bin/python tests/gui/run_all.py
    .venv/bin/python tests/gui/run_all.py --platform offscreen
    xvfb-run -a .venv/bin/python tests/gui/run_all.py --platform xcb
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

GUI_DIR = Path(__file__).resolve().parent
ROOT = GUI_DIR.parents[1]


class GuiTestRunner:
    """Discovers and executes every ``tests/gui`` regression script."""

    def __init__(self, *, platform: str | None = None, timeout: int = 120) -> None:
        self.platform = platform
        self.timeout = timeout

    def scripts(self) -> list[Path]:
        tests = sorted(GUI_DIR.glob("test_*.py"))
        smoke = GUI_DIR / "gui_smoke.py"
        return [*tests, smoke] if smoke.is_file() else tests

    def environment(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = ""
        platform = self.platform
        if platform is None and sys.platform.startswith("linux"):
            if not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
                platform = "offscreen"
        if platform:
            env["QT_QPA_PLATFORM"] = platform
        return env

    def run_script(self, script: Path, env: dict[str, str]) -> tuple[bool, float, str]:
        start = time.monotonic()
        try:
            result = subprocess.run(
                [sys.executable, str(script)],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            return False, time.monotonic() - start, f"timeout after {exc.timeout}s"
        elapsed = time.monotonic() - start
        output = (result.stdout or "") + (result.stderr or "")
        return result.returncode == 0, elapsed, output

    def run(self) -> int:
        env = self.environment()
        failures: list[str] = []
        scripts = self.scripts()
        for script in scripts:
            ok, elapsed, output = self.run_script(script, env)
            status = "PASS" if ok else "FAIL"
            print(f"{status} {script.name} ({elapsed:.1f}s)")
            if not ok:
                failures.append(script.name)
                tail = "\n".join(output.splitlines()[-20:])
                print(f"--- {script.name} output ---\n{tail}\n---")
        print(f"GUI tests: {len(scripts) - len(failures)}/{len(scripts)} passed")
        if failures:
            print("failed: " + ", ".join(failures))
            return 1
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--platform",
        choices=("offscreen", "xcb", "wayland", "windows", "minimal"),
        help="value for QT_QPA_PLATFORM (default: inherit/auto)",
    )
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args(argv)
    return GuiTestRunner(platform=args.platform, timeout=args.timeout).run()


if __name__ == "__main__":
    raise SystemExit(main())
