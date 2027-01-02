#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the real scratch-patching build entry against sacrificial Git state.

This intentionally replaces Ninja with a receipt-only command. It verifies
the Git isolation and patch/application path, not compilation.
"""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


def run(args, **kwargs):
    return subprocess.run(args, check=True, text=True, capture_output=True,
                          **kwargs).stdout.strip()


def isolated_environment():
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    clean.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
    return clean


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(qemu_source, scratch_parent):
    repo = Path(__file__).resolve().parents[2]
    safe = isolated_environment()
    with tempfile.TemporaryDirectory(prefix="wch-git-", dir=scratch_parent) as tmp:
        root = Path(tmp)
        work = root / "work"
        work.mkdir()
        run(["git", "clone", "--shared", str(qemu_source), str(work / "qemu")],
            env=safe)
        run(["git", "-C", str(work / "qemu"), "checkout", "--detach", "v11.1.3"],
            env=safe)
        base = run(["git", "-C", str(work / "qemu"), "rev-parse", "HEAD"],
                   env=safe)
        assert base == "005c61c0ef6f6ae615283440b4bb7be51b2c6ddd"

        victim = root / "victim"
        victim.mkdir()
        run(["git", "-C", str(victim), "init", "--quiet"], env=safe)
        (victim / "sentinel").write_text("do not touch\n")
        run(["git", "-C", str(victim), "add", "sentinel"], env=safe)
        run(["git", "-C", str(victim), "-c", "user.name=Test",
             "-c", "user.email=test@example.invalid", "commit", "-qm", "sentinel"],
            env=safe)
        victim_files = [victim / "sentinel", victim / ".git/index",
                        victim / ".git/HEAD", victim / ".git/config"]
        original = [fingerprint(path) for path in victim_files]

        hostile_config = root / "hostile.gitconfig"
        hostile_config.write_text("[core]\n\tbare = true\n")
        hostile = dict(safe, GIT_DIR=str(victim / ".git"),
                       GIT_WORK_TREE=str(victim),
                       GIT_INDEX_FILE=str(victim / ".git/index"),
                       GIT_OBJECT_DIRECTORY=str(victim / ".git/objects"),
                       GIT_CONFIG_GLOBAL=str(hostile_config),
                       GIT_CONFIG_SYSTEM=str(hostile_config),
                       GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.bare",
                       GIT_CONFIG_VALUE_0="true", GIT_CONFIG_NOSYSTEM="0",
                       GIT_TEMPLATE_DIR=str(victim), GIT_GRAFT_FILE=str(victim),
                       GIT_REPLACE_REF_BASE="refs/hostile/")
        # Existing build marker skips configuration; stub Ninja verifies
        # the actual invocation after the real patch/link workflow.
        build = work / "build-rv32"
        build.mkdir()
        (build / "build.ninja").touch()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        ninja = bin_dir / "ninja"
        ninja.write_text(
            "#!/usr/bin/env bash\nset -eu\n"
            "test \"$GIT_CONFIG_GLOBAL\" = /dev/null\n"
            "test \"$GIT_CONFIG_NOSYSTEM\" = 1\n"
            "test \"$(env | grep '^GIT_' | wc -l)\" = 2\n"
            "test \"$1\" = -j\n"
            "test \"$3\" = qemu-system-riscv32\n"
            "printf '%s\\n' \"$PWD\" > entry-receipt\n")
        ninja.chmod(0o755)
        hostile.update(SCRIBBLER_WORK=str(work), JOBS="1",
                       PATH=str(bin_dir) + os.pathsep + safe["PATH"])
        result = run(["bash", str(repo / "build.sh"), "wch-app"], env=hostile)
        assert "linked" in result
        assert (build / "entry-receipt").read_text().strip() == str(build)
        assert original == [fingerprint(path) for path in victim_files]
        assert (work / "qemu/hw/riscv/wch_qingke_app.c").resolve() == (
            repo / "qemu/hw/riscv/wch_qingke_app.c")
        run(["git", "-C", str(work / "qemu"), "apply", "--reverse", "--check",
             str(repo / "patches/qemu-wch-app.patch")], env=safe)
        print("Actual build.sh patch/link path isolated hostile Git environment; "
              "sacrificial repository hashes unchanged; Ninja receipt verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu-source", type=Path, required=True)
    parser.add_argument("--scratch-parent", type=Path, required=True)
    options = parser.parse_args()
    check(options.qemu_source.resolve(), options.scratch_parent.resolve())
