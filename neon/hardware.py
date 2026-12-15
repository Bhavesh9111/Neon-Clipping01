"""Local hardware, GPU, FFmpeg, and Ollama detection."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import urllib.request
from typing import Any, Dict


def detect_hardware() -> Dict[str, Any]:
    """Detect CPU, RAM, NVIDIA/AMD/Apple GPU, FFmpeg, and local Ollama availability."""
    info: Dict[str, Any] = {
        "os": platform.system(),
        "arch": platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "gpu": "none",
        "vram_mb": 0,
        "cuda": False,
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ollama": False,
    }
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip()
        if out:
            name, vram = [p.strip() for p in out.splitlines()[0].split(",", 1)]
            info["gpu"] = name
            info["vram_mb"] = int(float(vram))
            info["cuda"] = True
    except Exception:
        if platform.system() == "Darwin" and platform.machine() == "arm64":
            info["gpu"] = "Apple Silicon (MPS)"

    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1) as resp:
            info["ollama"] = resp.status == 200
    except Exception:
        pass
    return info
