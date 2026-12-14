#!/usr/bin/env python3
"""Install the SLYCE skill (Slyce: PSD exporting assets and UI skill by Ali) for Claude Code on this machine (Windows / macOS).

  python install_skill.py          # copy this folder to ~/.claude/skills/slyce
  python install_skill.py --link   # link instead of copy (edits in this folder are picked up live)
  python install_skill.py --no-numpy   # skip installing numpy and Pillow (requirements.txt)

Also copies SLYCE's two agents (agents/slyce-planner.md, slyce-reviewer.md) into
~/.claude/agents, so Claude Code can start them by name. Agent files are always copied (re-run after edits).

Also installs numpy and Pillow (requirements.txt, pip, for this Python) when missing: SLYCE's pixel work runs much faster with them.
SLYCE still works without it (pure Python, same sprites), so a failed install only prints a note.
"""
import glob
import os
import platform
import shutil
import subprocess
import sys

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DST = os.path.join(os.path.expanduser("~"), ".claude", "skills", "slyce")
AGENTS = os.path.join(os.path.expanduser("~"), ".claude", "agents")


def install_skill(link):
    os.makedirs(os.path.dirname(DST), exist_ok=True)
    if os.path.lexists(DST):
        if os.path.realpath(DST) == os.path.realpath(SRC):
            print("Skill already installed (points to this folder):", DST)
            return
        is_junction = getattr(os.path, "isjunction", lambda p: False)(DST)
        if os.path.islink(DST):
            os.unlink(DST)
        elif is_junction:
            os.rmdir(DST)  # removes the junction only, never the target
        else:
            shutil.rmtree(DST)  # an older copied install
    if link:
        if platform.system() == "Windows":
            subprocess.run(["cmd", "/c", "mklink", "/J", DST, SRC], check=True)  # junction: no admin rights needed
        else:
            os.symlink(SRC, DST)
    else:
        shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
    print(("Linked " if link else "Copied ") + SRC + " -> " + DST)


def install_agents():
    os.makedirs(AGENTS, exist_ok=True)
    for f in sorted(glob.glob(os.path.join(SRC, "agents", "slyce-*.md"))):
        shutil.copy2(f, os.path.join(AGENTS, os.path.basename(f)))
        print("Agent " + os.path.basename(f) + " -> " + AGENTS)


def ensure_numpy():
    missing = []
    for mod, pkg in (("numpy", "numpy"), ("PIL", "Pillow")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if not missing:
        print("numpy and Pillow found: fast pixel work on")
        return
    print("Installing %s for %s (fast pixel work) ..." % (", ".join(missing), sys.executable))
    cmd = [sys.executable, "-m", "pip", "install", "--user", "-r", os.path.join(SRC, "requirements.txt")]
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        cmd.remove("--user")   # inside a virtual environment
    r = subprocess.run(cmd)
    if r.returncode != 0:
        print("numpy/Pillow could not be installed (SLYCE still works, only slower). Try: " + " ".join(cmd))


def main():
    install_skill("--link" in sys.argv)
    install_agents()
    if "--no-numpy" not in sys.argv:
        ensure_numpy()
    print("Restart Claude Code (or open a new session) to load the skill and its agents.")


if __name__ == "__main__":
    main()
