#!/usr/bin/env python3
"""tests/modules 的 yh test（YT1）项目验收。

覆盖测试发现、doctest 目标绑定、模块/文件选择、--list/--no-run、
测试专用导入不进入生产构建，以及测试体错误只在测试模式报错。

用例按互不共享工作目录的组并行执行；断言结果按固定顺序统一打印，
输出与串行运行时逐行一致（便于比对回归）。默认 fail-fast：首个组失败后
不再启动新组；--keep-going 可跑完全部组。

用法：
    python3 tests/modules/test-check.py [--compiler-path ./yh]
                                        [--workdir ../tmp/test-check]
                                        [--jobs N]

退出码：全部通过 0；有失败 1。
"""

import argparse
import concurrent.futures
import os
import platform
import shutil
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PROJ = HERE / "projects"
DEFAULT_WORK = ROOT / "tmp" / "test-check"
DEFAULT_JOBS = max(1, min(8, os.cpu_count() or 1))


def remove_tree(path: Path) -> None:
    """删除工作目录；失败不阻断验收（沙箱可能拦截大批量删除）。"""
    try:
        shutil.rmtree(path, ignore_errors=True)
    except BaseException:
        pass


class _GroupCancelled(Exception):
    """fail-fast 已触发，当前并行组放弃剩余检查。"""


class Checker:
    def __init__(self, compiler: Path, work: Path, jobs: int = 1,
                 keep_going: bool = False):
        self.compiler = compiler
        self.work = work
        self.jobs = max(1, jobs)
        self.keep_going = keep_going
        self._stop = threading.Event()
        self.darwin_arm64 = (
            sys.platform == "darwin" and platform.machine() in ("arm64", "aarch64"))
        self.expected_tests = 8 if self.darwin_arm64 else 7
        # 每个并行组独占一个 thread-local 结果列表；check 不直接打印，
        # 由 run_all 按组顺序统一输出，避免并发时 PASS/FAIL 行交错。
        self._local = threading.local()

    def prepare(self, fixture: str, case: str) -> Path:
        """复制 fixture 到独立工作目录，返回项目根。"""
        dst = self.work / case
        remove_tree(dst)
        shutil.copytree(PROJ / fixture, dst,
                        ignore=shutil.ignore_patterns(".build", "tmp"),
                        dirs_exist_ok=True)
        return dst

    def run(self, project: Path, *args: str, env_extra=None):
        if self._stop.is_set():
            raise _GroupCancelled()
        # 编译器可能被暂存到临时目录（just test 的 FAST_STAGE），
        # 显式给出仓库标准库根，保证 import testing 等模块可解析。
        env = dict(os.environ)
        env.setdefault("YH_STDLIB", str(ROOT / "libs"))
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            [str(self.compiler), "test", *args],
            cwd=project, capture_output=True, text=True, timeout=300, env=env)
        return proc

    def check(self, case: str, ok: bool, detail: str = ""):
        results = getattr(self._local, "results", None)
        if results is None:
            results = []
            self._local.results = results
        results.append((case, ok, detail))
        if not ok and not self.keep_going:
            self._stop.set()

    def expect_ok(self, case: str, proc, *needles: str):
        ok = proc.returncode == 0
        missing = [n for n in needles if n not in proc.stdout + proc.stderr]
        self.check(case, ok and not missing,
                   f"退出码 {proc.returncode}，缺少 {missing}" if not ok or missing else "")

    def expect_fail(self, case: str, proc, needle: str):
        text = proc.stdout + proc.stderr
        self.check(case, proc.returncode != 0 and needle in text,
                   f"退出码 {proc.returncode}，诊断缺少 {needle!r}")

    # —— 并行组：每组使用独立 workdir，组内保持原有顺序 ——

    def group_discover(self):
        """发现/选择/过滤：同一项目的只读 --list 序列。"""
        p = self.prepare("ytest", "discover")

        # 1. 全项目发现：跨文件私有目标、文档目标种类、平台文件筛选。
        proc = self.run(p, "--list")
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        text = "\n".join(lines)
        ok = (proc.returncode == 0
              and "app::src/app/lib.yh::decltest::secret" in text
              and "-> fn secret" in text
              and "app::src/app/more.yh::test::跨文件私有声明" in text
              and "app::src/app/more.yh::decltest::value" in text
              and "app::src/app/lib.yh::decltest::LIMIT" in text
              and "app::src/app/lib.yh::decltest::counter" in text
              and "app::src/app/lib.yh::decltest::Thing" in text
              and len(lines) == self.expected_tests)
        platform_line = "checks.darwin.arm64.yh" in text
        self.check("discover-project", ok and platform_line == self.darwin_arm64,
                   f"退出码 {proc.returncode}，行数 {len(lines)}，平台行 {platform_line}")

        # 2. 模块选择只列出该模块的测试。
        proc = self.run(p, "app", "--list")
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        self.check("select-module",
                   proc.returncode == 0 and len(lines) == self.expected_tests
                   and all(line.startswith("app::") for line in lines),
                   f"退出码 {proc.returncode}，行数 {len(lines)}")

        # 3. 文件选择仍用完整模块上下文绑定跨文件目标，但只列所选文件。
        proc = self.run(p, "src/app/more.yh", "--list")
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        self.check("select-file-cross-target",
                   proc.returncode == 0 and len(lines) == 2
                   and all("more.yh" in line for line in lines)
                   and any("-> fn value" in line for line in lines),
                   f"退出码 {proc.returncode}，输出 {lines}")

        # 4. --filter 只过滤列表。
        proc = self.run(p, "--list", "--filter", "跨文件")
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        self.check("list-filter", proc.returncode == 0 and len(lines) == 1,
                   f"退出码 {proc.returncode}，输出 {lines}")

    def group_basic(self):
        """检查/执行/无 main 模块：同一项目的顺序多次运行（复用测试构建缓存）。"""
        p = self.prepare("ytest", "basic")

        # 5. --no-run 检查全部测试体；默认无 --no-run 也走检查。
        proc = self.run(p, "--no-run")
        self.expect_ok("no-run", proc, "测试构建通过:",
                       f"{self.expected_tests} 个用例")
        proc = self.run(p)
        self.expect_ok("default-check", proc, "PASS ",
                       f"结果: {self.expected_tests} passed; 0 skipped; 0 failed")

        # 5b. 只选 app 模块时不要求入口 main；无 main 模块也能检查测试。
        proc = self.run(p, "app", "--no-run")
        self.expect_ok("module-without-main", proc, "测试构建通过:",
                       f"{self.expected_tests} 个用例")

    def group_lowered(self):
        """测试体降低为模块内函数。"""
        lowered = self.prepare("ytest", "lowered")
        proc = self.run(lowered, "--no-run", "--emit-llvm")
        self.expect_ok("emit-llvm", proc, "测试构建通过:")
        test_dir = lowered / "tmp" / "yh-test" / "check"
        llvm_text = "".join(
            path.read_text(errors="replace")
            for path in sorted((test_dir / "llvm").glob("*.ll")))
        objects = sorted((test_dir / "obj").glob("*.o"))
        nm = subprocess.run(["nm", *map(str, objects)],
                            capture_output=True, text=True)
        self.check("test-bodies-lowered",
                   "__yh_test_" in nm.stdout
                   and "__yh_test_assert" in llvm_text
                   and "call void @\"__yh_test_assert\"" in llvm_text,
                   f"llvm 断言调用 {('__yh_test_assert' in llvm_text)}，"
                   f"nm 输出缺少测试符号")

    def group_execute(self):
        """逐例执行、PASS 记录与汇总。"""
        run = self.prepare("ytest", "execute")
        proc = self.run(run)
        pass_lines = [line for line in proc.stdout.splitlines()
                      if line.startswith("PASS ")]
        self.check("execute-pass",
                   proc.returncode == 0
                   and len(pass_lines) == self.expected_tests
                   and f"结果: {self.expected_tests} passed; 0 skipped; 0 failed"
                   in proc.stdout,
                   f"退出码 {proc.returncode}，输出 {proc.stdout[-400:]!r}")

    def group_fail(self):
        """失败路径：断言位置、提前退出、崩溃都算失败，后续用例继续。"""
        bad = self.prepare("ytestfail", "execute-fail")
        proc = self.run(bad)
        out = proc.stdout
        self.check("execute-fail",
                   proc.returncode == 1
                   and "断言位置: 12:5" in out
                   and "结果: 2 passed; 0 skipped; 3 failed" in out
                   and "PASS app::src/app/lib.yh::test::失败后继续执行" in out,
                   f"退出码 {proc.returncode}，输出 {out[-500:]!r}，"
                   f"stderr {proc.stderr[-300:]!r}")
        self.check("execute-fail-early-exit-and-crash",
                   "FAIL app::src/app/lib.yh::test::提前退出不算通过" in out
                   and "FAIL app::src/app/lib.yh::test::崩溃不算通过" in out,
                   "提前退出或崩溃被误判为通过")

    def group_filter(self):
        """--filter 作用于执行；无匹配时报错。"""
        p = self.prepare("ytest", "execute-filter")
        proc = self.run(p, "--filter", "跨文件")
        pass_lines = [line for line in proc.stdout.splitlines()
                      if line.startswith("PASS ")]
        self.check("execute-filter",
                   proc.returncode == 0 and len(pass_lines) == 1
                   and "结果: 1 passed; 0 skipped; 0 failed" in proc.stdout,
                   f"退出码 {proc.returncode}，输出 {proc.stdout[-300:]!r}")
        proc = self.run(p, "--filter", "不存在的测试名")
        self.expect_fail("execute-filter-no-match", proc, "没有匹配的测试用例")

    def group_skip_timeout(self):
        """testing.fail / testing.skip、逐例日志与超时。"""
        skip = self.prepare("ytestskip", "execute-skip")
        proc = self.run(skip)
        out = proc.stdout
        self.check("execute-skip-and-fail",
                   proc.returncode == 1
                   and "SKIP app::src/app/lib.yh::test::显式跳过" in out
                   and "断言消息: helper 拒绝继续" in out
                   and "断言消息: bump 结果不对" in out
                   and "结果: 2 passed; 1 skipped; 3 failed" in out,
                   f"退出码 {proc.returncode}，输出 {out[-500:]!r}，"
                   f"stderr {proc.stderr[-300:]!r}")

        # 5k. 逐例日志与超长断言消息截断提示。
        self.check("per-case-log-and-truncation",
                   "用例日志: " in out
                   and "case-stdout-marker" in out
                   and "…（消息已截断）" in out,
                   f"输出 {out[-600:]!r}")
        log_dir = skip / "tmp" / "yh-test" / "log"
        self.check("per-case-log-files",
                   log_dir.is_dir() and len(list(log_dir.glob("*.log"))) >= 5,
                   f"日志目录 {log_dir} 内容 {list(log_dir.glob('*.log'))}")

        # 5i. --timeout 终止死循环用例，后续用例继续。
        slow = self.prepare("ytesttimeout", "execute-timeout")
        proc = self.run(slow, "--timeout", "1")
        out = proc.stdout
        self.check("execute-timeout",
                   proc.returncode == 1
                   and "FAIL app::src/app/lib.yh::test::死循环用例" in out
                   and "用例超时" in out
                   and "PASS app::src/app/lib.yh::test::超时之后继续" in out
                   and "结果: 1 passed; 0 skipped; 1 failed" in out,
                   f"退出码 {proc.returncode}，输出 {out[-500:]!r}，"
                   f"stderr {proc.stderr[-300:]!r}")

    def group_prod_then_test(self):
        """先生产构建再跑测试：测试构建不得复用生产模块缓存。"""
        both = self.prepare("ytest", "prod-then-test")
        prod = subprocess.run([str(self.compiler), "build"], cwd=both,
                              capture_output=True, text=True, timeout=300)
        proc = self.run(both)
        self.check("test-after-production-build",
                   prod.returncode == 0 and proc.returncode == 0
                   and f"结果: {self.expected_tests} passed; 0 skipped; 0 failed"
                   in proc.stdout,
                   f"生产 {prod.returncode}，测试 {proc.returncode}，"
                   f"输出 {proc.stdout[-300:]!r}")

    def group_cross_target(self):
        """跨目标测试构建：运行时声明必须由测试构建自己补。"""
        cross = self.prepare("ytestskip", "cross-target")
        proc = self.run(cross, "--no-run", "--target", "aarch64-unknown-linux-gnu")
        self.check("cross-target-test-build", proc.returncode == 0,
                   f"退出码 {proc.returncode}，stderr {proc.stderr[-400:]!r}")

    def group_parallel(self):
        """并行执行：默认并行度与串行结果一致，顺序与 --list 相同。"""
        par = self.prepare("ytestparallel", "parallel")
        listed = [line.split("  ")[0] for line in
                  self.run(par, "--list").stdout.splitlines() if line.strip()]
        para = self.run(par, env_extra={"YH_TEST_JOBS": "4"})
        seri = self.prepare("ytestparallel", "serial")
        seri_proc = self.run(seri, env_extra={"YH_TEST_JOBS": "1"})
        pass_order = [line[len("PASS "):].split("  ")[0]
                      for line in para.stdout.splitlines()
                      if line.startswith("PASS ")]
        self.check("parallel-matches-serial",
                   para.returncode == 0 and seri_proc.returncode == 0
                   and pass_order == listed
                   and "结果: 5 passed; 0 skipped; 0 failed" in para.stdout
                   and "结果: 5 passed; 0 skipped; 0 failed" in seri_proc.stdout,
                   f"并行 {para.returncode} 串行 {seri_proc.returncode}，"
                   f"顺序 {pass_order} vs {listed}")

    def group_cache(self):
        """测试构建缓存：同选择命中，选择变化必须重编译。"""
        cachep = self.prepare("ytest", "test-cache")
        self.run(cachep)
        warm = self.run(cachep)
        module_run = self.run(cachep, "app")
        narrow = self.run(cachep, "src/app/more.yh")
        self.check("test-build-cache-hit",
                   warm.returncode == 0 and "[缓存]" in warm.stdout
                   and f"结果: {self.expected_tests} passed; 0 skipped; 0 failed"
                   in warm.stdout,
                   f"退出码 {warm.returncode}，输出 {warm.stdout[:400]!r}")
        self.check("test-cache-selection-isolated",
                   narrow.returncode == 0 and "[编译] app" in narrow.stdout
                   and "结果: 2 passed; 0 skipped; 0 failed" in narrow.stdout,
                   f"退出码 {narrow.returncode}，输出 {narrow.stdout[:400]!r}")
        self.check("test-cache-dependency-reused",
                   module_run.returncode == 0 and narrow.returncode == 0
                   and "[编译] helper" not in narrow.stdout,
                   f"module {module_run.returncode}，narrow {narrow.returncode}，"
                   f"输出 {narrow.stdout[:500]!r}")

    def group_multi_link(self):
        """多模块测试：独立 link manifest，且无 backend 时走最小链接。"""
        multi = self.prepare("ytestmulti", "multi-link")
        first = self.run(multi)
        bins = sorted(p for p in (multi / "tmp/yh-test/bin").glob("ytestmulti-*")
                      if ".rec." not in p.name)
        manifests = sorted((multi / "tmp/yh-test/check/manifest").glob(
            "link.*.manifest"))
        self.check("multi-link-test-binaries",
                   first.returncode == 0
                   and len(bins) == 2
                   and "结果: 2 passed; 0 skipped; 0 failed" in first.stdout,
                   f"退出码 {first.returncode}，可执行文件 {bins}，"
                   f"输出 {first.stdout[-400:]!r}，stderr {first.stderr[-300:]!r}")
        self.check("multi-link-manifests",
                   len(manifests) == 2,
                   f"独立 link manifest 数量 {len(manifests)}：{manifests}")
        before = {p.name: p.stat().st_mtime_ns for p in bins}
        second = self.run(multi)
        after = {p.name: p.stat().st_mtime_ns for p in bins}
        self.check("multi-link-warm-no-recompile",
                   second.returncode == 0 and before == after
                   and "[编译]" not in second.stdout,
                   f"退出码 {second.returncode}，mtime {before} -> {after}，"
                   f"输出 {second.stdout[:500]!r}")

    def group_single_file(self):
        """项目外单文件：临时单模块、不装入相邻文件、可导入标准库。"""
        single = self.work / "single-file"
        remove_tree(single)
        shutil.copytree(HERE / "single", single,
                        ignore=shutil.ignore_patterns("tmp"),
                        dirs_exist_ok=True)
        proc = self.run(single, "standalone.yh")
        self.check("single-file-test",
                   proc.returncode == 0
                   and "结果: 2 passed; 0 skipped; 0 failed" in proc.stdout
                   and "standalone::standalone.yh::test::加法" in proc.stdout,
                   f"退出码 {proc.returncode}，输出 {proc.stdout[-400:]!r}，"
                   f"stderr {proc.stderr[-300:]!r}")
        listed = self.run(single, "standalone.yh", "--list")
        no_run = self.run(single, "standalone.yh", "--no-run")
        self.check("single-file-options",
                   listed.returncode == 0 and no_run.returncode == 0
                   and len(listed.stdout.splitlines()) == 2
                   and "PASS " not in no_run.stdout,
                   f"list {listed.returncode}，no-run {no_run.returncode}")
        imported = self.run(single, "with_import.yh")
        self.check("single-file-stdlib-import",
                   imported.returncode == 0
                   and "imported_demo::with_import.yh::test::标准库可用" in imported.stdout,
                   f"退出码 {imported.returncode}，输出 {imported.stdout[-400:]!r}")
        # 相邻的 neighbour.yh 有意写坏：若被装入单文件模式，本用例必然编译失败。
        self.check("single-file-skips-neighbours",
                   (single / "neighbour.yh").is_file()
                   and proc.returncode == 0,
                   "相邻文件被错误装入")

    def group_no_exec(self):
        """--no-run 只构建，不执行。"""
        noexec = self.prepare("ytest", "no-exec")
        proc = self.run(noexec, "--no-run")
        self.check("no-run-does-not-execute",
                   proc.returncode == 0 and "PASS " not in proc.stdout
                   and "未执行" in proc.stdout,
                   f"退出码 {proc.returncode}，输出 {proc.stdout[-300:]!r}")

    def group_production(self):
        """测试专用导入不进入生产构建；生产 build 跳过 helper。"""
        p = self.prepare("ytest", "production")
        proc = subprocess.run([str(self.compiler), "build"], cwd=p,
                              capture_output=True, text=True, timeout=300)
        self.check("test-only-import-production",
                   proc.returncode == 0 and "[编译] helper" not in proc.stdout,
                   f"退出码 {proc.returncode}，stdout={proc.stdout!r}")
        prod_objects = sorted((p / ".build").rglob("obj/*.o"))
        prod_nm = subprocess.run(["nm", *map(str, prod_objects)],
                                 capture_output=True, text=True)
        self.check("production-has-no-test-symbols",
                   prod_objects and "__yh_test_" not in prod_nm.stdout,
                   f"对象数 {len(prod_objects)}")

    def group_empty(self):
        """空模块/空项目：--list 成功且为空；--no-run 对零用例报错。"""
        empty = self.prepare("ytestempty", "empty")
        proc = self.run(empty, "--list")
        self.check("zero-list", proc.returncode == 0 and not proc.stdout.strip(),
                   f"退出码 {proc.returncode}，stdout={proc.stdout!r}")
        proc = self.run(empty, "--no-run")
        self.expect_fail("zero-no-run", proc, "没有找到测试用例")

    def group_module_zero(self):
        """模块 selector 下零用例。"""
        p = self.prepare("ytest", "module-zero")
        proc = self.run(p, "helper", "--list")
        self.check("module-zero-list", proc.returncode == 0 and not proc.stdout.strip(),
                   f"退出码 {proc.returncode}，stdout={proc.stdout!r}")

    def group_bad_targets(self):
        """无效文档目标、重复名称、导入别名目标。"""
        bad = self.prepare("ytestbad", "bad-target")
        self.expect_fail("bad-target", self.run(bad, "--list"), "文档测试目标")
        dup = self.prepare("ytestdup", "duplicate")
        self.expect_fail("duplicate", self.run(dup, "--list"), "重复")

        alias = self.prepare("ytest", "alias-target")
        with (alias / "src/app/lib.yh").open("a") as f:
            f.write("\ntest helper {\n}\n")
        self.expect_fail("import-alias-target", self.run(alias, "--list"),
                         "导入模块名")

    def group_body_error(self):
        """测试体语义错误只进入 yh test；生产 build 仍然成功。"""
        sem = self.prepare("ytestsem", "body-error")
        build = subprocess.run([str(self.compiler), "build"], cwd=sem,
                               capture_output=True, text=True, timeout=300)
        self.check("body-error-production", build.returncode == 0,
                   f"退出码 {build.returncode}，stderr={build.stderr!r}")
        self.expect_fail("body-error-test", self.run(sem, "--no-run"),
                         "引用了未声明的名字")

    def _run_group(self, group):
        """执行一个并行组，返回该组的 (case, ok, detail) 列表。"""
        if self._stop.is_set():
            return None
        self._local.results = []
        try:
            group()
        except _GroupCancelled:
            return None
        return self._local.results

    def run_all(self) -> int:
        self.work.mkdir(parents=True, exist_ok=True)
        groups = [
            self.group_discover,
            self.group_basic,
            self.group_lowered,
            self.group_execute,
            self.group_fail,
            self.group_filter,
            self.group_skip_timeout,
            self.group_prod_then_test,
            self.group_cross_target,
            self.group_parallel,
            self.group_cache,
            self.group_multi_link,
            self.group_single_file,
            self.group_no_exec,
            self.group_production,
            self.group_empty,
            self.group_module_zero,
            self.group_bad_targets,
            self.group_body_error,
        ]
        grouped = [None] * len(groups)
        if self.jobs == 1:
            for index, group in enumerate(groups):
                if self._stop.is_set():
                    break
                result = self._run_group(group)
                grouped[index] = result
                if result is not None and any(not ok for _, ok, _ in result):
                    self._stop.set()
        else:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=self.jobs) as pool:
                futures = {
                    pool.submit(self._run_group, group): index
                    for index, group in enumerate(groups)
                }
                for future in concurrent.futures.as_completed(futures):
                    index = futures[future]
                    result = future.result()
                    grouped[index] = result
                    if result is not None and any(not ok for _, ok, _ in result):
                        self._stop.set()

        failed = 0
        cancelled = 0
        for results in grouped:
            if results is None:
                cancelled += 1
                continue
            for case, ok, detail in results:
                if ok:
                    print(f"PASS {case}")
                else:
                    failed += 1
                    print(f"FAIL {case}" + (f": {detail}" if detail else ""))
        if cancelled:
            print(f"（fail-fast 取消 {cancelled} 组；--keep-going 可跑完）")
        return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="yh test（YT1）项目验收")
    ap.add_argument("--compiler-path", default=str(ROOT / "yh"))
    ap.add_argument("--workdir", default=str(DEFAULT_WORK))
    ap.add_argument("--jobs", type=int, default=DEFAULT_JOBS,
                    help=f"并行组数（缺省 {DEFAULT_JOBS}；1 为串行）")
    ap.add_argument("--keep-going", action="store_true",
                    help="某个组失败后继续跑其余组（默认 fail-fast）")
    args = ap.parse_args()
    compiler = Path(args.compiler_path).resolve()
    if not compiler.exists():
        print(f"编译器不存在: {compiler}")
        return 1
    return Checker(compiler, Path(args.workdir).resolve(),
                   max(1, args.jobs), keep_going=args.keep_going).run_all()


if __name__ == "__main__":
    sys.exit(main())
