r"""Build the standalone Windows application with PyInstaller.

    python build_exe.py             folder build  -> dist\CompilerVisualizer\CompilerVisualizer.exe
    python build_exe.py --onefile   single file   -> dist\CompilerVisualizer.exe
    python build_exe.py --dry-run   only print the PyInstaller command

Use the folder build when you want to wrap it in a Windows installer
(installer.iss, compiled with Inno Setup). The single-file build is the
easiest to hand to someone, but it starts a little slower.

PyInstaller builds for the system it runs on: run this on Windows to get an .exe.
The icon assets\logo.ico is used automatically when it exists.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "CompilerVisualizer"


def app_version() -> str:
    """The version written in gui/app.py (APP_VERSION = "0.8.0"), so the installer and the app agree."""
    text = (ROOT / "gui" / "app.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else "0.0.0"


def build_command(onefile: bool) -> list[str]:
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--name", APP_NAME,
        "--paths", str(ROOT),
        "--collect-all", "customtkinter",      # themes / fonts / images bundled with the library
        "--collect-submodules", "compiler",    # make sure every phase module is included
        "--collect-submodules", "gui",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--onefile" if onefile else "--onedir",
    ]
    assets = ROOT / "assets"
    if assets.is_dir():
        cmd += ["--add-data", f"{assets}{os.pathsep}assets"]   # the logo files travel with the app
    icon = assets / "logo.ico"
    if icon.exists():
        cmd += ["--icon", str(icon)]
    cmd.append(str(ROOT / "main.py"))
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--onefile", action="store_true", help="build a single executable file")
    parser.add_argument("--dry-run", action="store_true", help="print the command and stop")
    args = parser.parse_args()

    cmd = build_command(args.onefile)
    if args.dry_run:
        print(" ".join(cmd))
        return 0

    try:
        import PyInstaller  # noqa: F401
        import customtkinter  # noqa: F401
    except ModuleNotFoundError as exc:
        print(f"Missing dependency: {exc.name}. Run:  pip install -r requirements-dev.txt")
        return 1

    print(f"Compiler Visualizer {app_version()}\nRunning:", " ".join(cmd), "\n")
    code = subprocess.call(cmd, cwd=ROOT)
    if code == 0:
        exe = f"{APP_NAME}.exe" if sys.platform.startswith("win") else APP_NAME
        target = ROOT / "dist" / exe if args.onefile else ROOT / "dist" / APP_NAME / exe
        print(f"\nDone. Output: {target}")
        if not args.onefile:
            print("Next (optional): open installer.iss in Inno Setup and press Compile to get a Setup.exe.")
    return code


if __name__ == "__main__":
    sys.exit(main())