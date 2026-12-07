"""Install an hourly, per-user cleanup job on Windows, macOS, or Linux."""

import hashlib
import os
import platform
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from src.config import ROOT


def install_scheduler() -> None:
    """Install or update this checkout's cleanup job; fail if it cannot be set up."""
    script = str(ROOT / "cleanup.py")
    identity = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    system = platform.system()
    if system == "Windows":
        executable = shutil.which("schtasks")
        if not executable:
            raise RuntimeError("Windows Task Scheduler command schtasks was not found")
        command = subprocess.list2cmdline([sys.executable, script])
        subprocess.run(
            [
                executable,
                "/Create",
                "/F",
                "/SC",
                "HOURLY",
                "/TN",
                f"PhotoShareCleanup-{identity}",
                "/TR",
                command,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    elif system == "Darwin":
        executable = shutil.which("launchctl")
        if not executable:
            raise RuntimeError("macOS launchctl was not found")
        label = f"com.photo-share.cleanup.{identity}"
        domain = f"gui/{os.getuid()}"
        agent = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
        agent.parent.mkdir(parents=True, exist_ok=True)
        current = subprocess.run(
            [executable, "print", f"{domain}/{label}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if current.returncode == 0:
            subprocess.run(
                [executable, "bootout", f"{domain}/{label}"],
                check=True,
                capture_output=True,
                text=True,
            )
        with agent.open("wb") as agent_file:
            plistlib.dump(
                {
                    "Label": label,
                    "ProgramArguments": [sys.executable, script],
                    "RunAtLoad": True,
                    "StartInterval": 3600,
                },
                agent_file,
            )
        subprocess.run(
            [executable, "bootstrap", domain, str(agent)],
            check=True,
            capture_output=True,
            text=True,
        )
    elif system == "Linux":
        executable = shutil.which("crontab")
        if not executable:
            raise RuntimeError("crontab is required for automatic cleanup")
        current = subprocess.run(
            [executable, "-l"], capture_output=True, text=True, check=False
        )
        if current.returncode and "no crontab for" not in current.stderr.lower():
            raise RuntimeError(f"Cannot read crontab: {current.stderr.strip()}")
        marker = f"# photo-share-{identity}"
        lines = [
            line for line in current.stdout.splitlines() if not line.endswith(marker)
        ]
        command = " ".join(shlex.quote(x) for x in (sys.executable, script))
        command = command.replace("%", r"\%")
        lines.append(f"0 * * * * {command} {marker}")
        subprocess.run(
            [executable, "-"],
            input="\n".join(lines) + "\n",
            text=True,
            capture_output=True,
            check=True,
        )
    else:
        raise RuntimeError(
            "Automatic scheduling is supported on Windows, macOS, and Linux only"
        )
