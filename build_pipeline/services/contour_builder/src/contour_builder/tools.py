from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

from contour_builder.errors import PipelineError

LOGGER = logging.getLogger(__name__)


def require_tools(names: list[str]) -> None:
    missing = [name for name in names if shutil.which(name) is None]
    if missing:
        raise PipelineError(f"Missing required runtime tools: {', '.join(missing)}")


def run_command(command: list[str], stage: str) -> None:
    LOGGER.info("[%s] %s", stage, " ".join(command))
    process = subprocess.Popen(
        command,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=1,
    )
    output = _stream_process_output(process, stage)
    if process.returncode != 0:
        raise PipelineError(
            f"{stage} failed with exit code {process.returncode}: {output.strip()}"
        )


def _stream_process_output(process: subprocess.Popen[str], stage: str) -> str:
    if process.stdout is None:
        process.wait()
        return ""

    chunks: list[str] = []
    pending = ""
    last_flush = time.monotonic()

    while True:
        char = process.stdout.read(1)
        if char == "" and process.poll() is not None:
            break
        if char == "":
            continue

        chunks.append(char)
        if char in {"\n", "\r"}:
            _log_pending(stage, pending)
            pending = ""
            last_flush = time.monotonic()
            continue

        pending += char
        now = time.monotonic()
        if len(pending) >= 120 or now - last_flush >= 5:
            _log_pending(stage, pending)
            pending = ""
            last_flush = now

    if pending:
        _log_pending(stage, pending)

    process.wait()
    return "".join(chunks)


def _log_pending(stage: str, text: str) -> None:
    message = text.strip()
    if message:
        LOGGER.info("[%s] %s", stage, message)


def atomic_replace(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_destination = destination.with_name(f".{destination.name}.tmp")
    shutil.copyfile(source, temp_destination)
    os.replace(temp_destination, destination)
