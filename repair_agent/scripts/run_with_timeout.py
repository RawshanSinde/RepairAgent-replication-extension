#!/usr/bin/env python3

"""Run a command with a hard timeout and kill its whole process group on expiry."""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import time


def main() -> int:
    if len(sys.argv) < 3:
        print(
            "Usage: run_with_timeout.py <timeout_seconds> <command> [args...]",
            file=sys.stderr,
        )
        return 2

    try:
        timeout_seconds = float(sys.argv[1])
    except ValueError:
        print(f"Invalid timeout: {sys.argv[1]}", file=sys.stderr)
        return 2

    if timeout_seconds <= 0:
        print("Timeout must be greater than zero", file=sys.stderr)
        return 2

    command = sys.argv[2:]
    quoted_command = " ".join(shlex.quote(part) for part in command)

    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        print(f"Failed to start command '{quoted_command}': {exc}", file=sys.stderr)
        return 127

    try:
        return process.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        print(
            f"Timed out after {timeout_seconds:.0f} seconds: {quoted_command}",
            file=sys.stderr,
            flush=True,
        )

        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

        deadline = time.time() + 10
        while time.time() < deadline:
            if process.poll() is not None:
                return 124
            time.sleep(0.2)

        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

        process.wait()
        return 124


if __name__ == "__main__":
    raise SystemExit(main())
