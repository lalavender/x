#!/usr/bin/env python3
"""Build-stamp fast path gate: hit on no change, miss on every input change."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(compiler, project, env, trace=False):
    """Run one build and return (stdout+stderr, output mtime)."""
    full_env = {**os.environ, "YH_BUILD_STAMP_TRACE": "1" if trace else "0"}
    full_env.update(env)
    result = subprocess.run(
        [compiler, "build"], cwd=project, env=full_env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(result.stdout)
    output = project / ".build" / "stamp_demo"
    if not output.is_file():
        raise RuntimeError(f"missing output: {output}")
    return result.stdout, output.stat().st_mtime_ns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=str(ROOT / "yh"))
    args = parser.parse_args()
    compiler = str(Path(args.compiler).resolve())
    with tempfile.TemporaryDirectory(prefix="yh-build-stamp-") as work:
        work = Path(work)
        cache = work / "cache"
        project = work / "project"
        (project / "main").mkdir(parents=True)
        (project / "project.toml").write_text(
            "[project]\nos = \"host\"\narch = \"host\"\n"
            "name = \"stamp_demo\"\nsource = \".\"\n", encoding="utf-8")
        source = project / "main" / "main.yh"
        source.write_text(
            "module main;\n\npub fn main() int {\n"
            "    printf(\"v1\\n\");\n    return 0;\n}\n", encoding="utf-8")
        env = {"YH_CACHE": str(cache)}
        first, _ = run(compiler, project, env, trace=True)
        assert "stamp 命中" not in first, "first build must not hit"
        stamp = list(project.rglob("build.stamp"))
        assert stamp, "stamp was not written"
        second, mtime_second = run(compiler, project, env, trace=True)
        assert "stamp 命中" in second, "unchanged build must hit stamp"
        time.sleep(0.01)
        source.write_text(
            "module main;\n\npub fn main() int {\n"
            "    printf(\"v2\\n\");\n    return 0;\n}\n", encoding="utf-8")
        changed, mtime_changed = run(compiler, project, env, trace=True)
        assert "stamp 命中" not in changed, "content change must rebuild"
        assert mtime_changed > mtime_second, "rebuilt output must be newer"
        before = source.stat()
        time.sleep(0.01)
        source.write_text(
            "module main;\n\npub fn main() int {\n"
            "    printf(\"v3\\n\");\n    return 0;\n}\n", encoding="utf-8")
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        restored, _ = run(compiler, project, env, trace=True)
        assert "stamp 命中" not in restored, "ctime change must rebuild"
        time.sleep(0.01)
        os.utime(source, None)
        touched, _ = run(compiler, project, env, trace=True)
        assert "stamp 命中" not in touched, "touch must rebuild"
        (project / ".build" / "stamp_demo").unlink()
        removed, _ = run(compiler, project, env, trace=True)
        assert "stamp 命中" not in removed, "missing output must rebuild"
        disabled, _ = run(compiler, project, {"YH_CACHE": "off"}, trace=True)
        assert "stamp 命中" not in disabled, "YH_CACHE=off must rebuild"
        optout, _ = run(compiler, project, {"YH_BUILD_STAMP": "0"}, trace=True)
        assert "stamp 命中" not in optout, "YH_BUILD_STAMP=0 must rebuild"
        print("PASS build-stamp: hit, content, touch, output, cache-off, opt-out")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"FAIL build-stamp: {error}", file=sys.stderr)
        raise SystemExit(1)
