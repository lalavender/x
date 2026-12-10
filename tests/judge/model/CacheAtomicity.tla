---------------- MODULE CacheAtomicity ----------------
\* 缓存提交/发布的抽象状态机（与 cache_atomicity.py 的 Z3 模型同构）。
\*
\* 这不是编译器整体模型，只覆盖一个 key、两个内容版本、一次构建、崩溃、
\* 外部损坏与格式号漂移。TLC 未随仓库分发；当前可执行判据是
\* `python3 tests/judge/model/cache_atomicity.py`（Z3 有界展开 + 归纳步）。
\*
\* 模型边界：
\*   - 只有一个缓存记录；多 key 只是同一状态机的笛卡尔积。
\*   - 写入是不可分割的；真实实现用临时文件 + rename 达到这一点。
\*   - 不建模磁盘 I/O 的部分写；部分写由“临时文件尚未 rename”覆盖。
\*   - 时间/进程调度不建模，只建模崩溃点。

EXTENDS Naturals, TLC

CONSTANTS Versions, Formats

VARIABLES pubVer, pubPayload, pubDigest, pubOk, pubFormat,
          tmpExists, tmpVer, tmpPayload, tmpDigest,
          buildOk, crashed, corrupt, curFormat, observed

vars == <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
          tmpExists, tmpVer, tmpPayload, tmpDigest,
          buildOk, crashed, corrupt, curFormat, observed>>

Init ==
    /\ pubVer = 0 /\ pubPayload = 0 /\ pubDigest = FALSE
    /\ pubOk = FALSE /\ pubFormat = 0
    /\ tmpExists = FALSE /\ tmpVer = 0 /\ tmpPayload = 0
    /\ tmpDigest = FALSE /\ buildOk = FALSE
    /\ crashed = FALSE /\ corrupt = FALSE
    /\ curFormat = 1 /\ observed = 0

WellFormed ==
    /\ pubVer \in 0..2 /\ pubPayload \in 0..2 /\ pubFormat \in 0..2
    /\ tmpVer \in 0..2 /\ tmpPayload \in 0..2
    /\ curFormat \in 1..2 /\ observed \in 0..2
    /\ tmpPayload = tmpVer
    /\ (pubVer = 0) => (pubPayload = 0)
    /\ pubFormat <= curFormat

Begin ==
    /\ ~crashed /\ tmpExists = FALSE
    /\ tmpExists' = TRUE /\ tmpVer' = 0 /\ tmpPayload' = 0
    /\ tmpDigest' = FALSE /\ buildOk' = FALSE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   crashed, corrupt, curFormat, observed>>

WriteGood ==
    /\ ~crashed /\ tmpExists = TRUE
    /\ tmpVer' \in 1..2 /\ tmpPayload' = tmpVer'
    /\ tmpDigest' = TRUE /\ buildOk' = TRUE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, crashed, corrupt, curFormat, observed>>

WriteBad ==
    /\ ~crashed /\ tmpExists = TRUE
    /\ tmpVer' \in 1..2 /\ tmpPayload' = tmpVer'
    /\ tmpDigest' = FALSE /\ buildOk' = TRUE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, crashed, corrupt, curFormat, observed>>

Fail ==
    /\ ~crashed /\ tmpExists = TRUE
    /\ buildOk' = FALSE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, tmpVer, tmpPayload, tmpDigest,
                   crashed, corrupt, curFormat, observed>>

\* 安全提交：成功构建 + 摘要正确；失败构建与坏摘要都不能发布。
Commit ==
    /\ ~crashed /\ tmpExists = TRUE /\ buildOk = TRUE /\ tmpDigest = TRUE
    /\ pubVer' = tmpVer /\ pubPayload' = tmpPayload
    /\ pubDigest' = TRUE /\ pubOk' = TRUE /\ pubFormat' = curFormat
    /\ tmpExists' = FALSE
    /\ UNCHANGED <<tmpVer, tmpPayload, tmpDigest, buildOk,
                   crashed, corrupt, curFormat, observed>>

Crash ==
    /\ ~crashed
    /\ crashed' = TRUE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, tmpVer, tmpPayload, tmpDigest,
                   buildOk, corrupt, curFormat, observed>>

Recover ==
    /\ crashed
    /\ crashed' = FALSE /\ tmpExists' = FALSE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpVer, tmpPayload, tmpDigest, buildOk,
                   corrupt, curFormat, observed>>

Corrupt ==
    /\ ~crashed /\ pubVer > 0
    /\ corrupt' = TRUE
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, tmpVer, tmpPayload, tmpDigest,
                   buildOk, crashed, curFormat, observed>>

BumpFormat ==
    /\ ~crashed /\ curFormat' = curFormat + 1 /\ curFormat' <= 2
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, tmpVer, tmpPayload, tmpDigest,
                   buildOk, crashed, corrupt, observed>>

Read ==
    /\ ~crashed
    /\ observed' = IF (pubVer > 0 /\ pubFormat = curFormat
                       /\ ~corrupt /\ pubDigest
                       /\ pubPayload = pubVer)
                    THEN pubVer ELSE 0
    /\ UNCHANGED <<pubVer, pubPayload, pubDigest, pubOk, pubFormat,
                   tmpExists, tmpVer, tmpPayload, tmpDigest,
                   buildOk, crashed, corrupt, curFormat>>

Next ==
    \/ Begin \/ WriteGood \/ WriteBad \/ Fail \/ Commit
    \/ Crash \/ Recover \/ Corrupt \/ BumpFormat \/ Read
    \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars

ReadSafety ==
    (observed > 0) =>
        /\ pubVer = observed
        /\ pubPayload = observed
        /\ pubDigest
        /\ ~corrupt
        /\ pubFormat = curFormat

PublishSafety ==
    (pubVer > 0) =>
        /\ pubPayload = pubVer
        /\ pubDigest
        /\ pubOk
        /\ pubFormat > 0

Inv == WellFormed /\ ReadSafety /\ PublishSafety

\* TLC 目标（有 TLC 时）：
\*   INIT Init / NEXT Next / INVARIANT Inv
\* 当前仓库用 Z3 检查 ReadSafety/PublishSafety 的有界展开与归纳步。
=============================================================================
