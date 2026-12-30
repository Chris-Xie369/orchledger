# `orch-route` Bilingual Signal Matrix & Tie-Breaking Rules

`core/router.py` evaluates English and Chinese task signals deterministically
before falling back to direct execution or `orch-loop`.

Inspect existing work first for resume or acceptance requests. Check `matched_signals` for `resume` and `acceptance`. Use `orch-loop` for one task or `orch-teamwork` for a milestone. This is a read-only check, never permission to start another run.

## Route Signals

| Target | Track | Representative EN Signals | Representative ZH Signals |
| :--- | :--- | :--- | :--- |
| `direct` | `null` | `what is`, `explain`, `summarize`, `fix typo`, `rename one variable` | `解释一下`, `是什么`, `什么意思`, `改个拼写`, `看看状态` |
| `orch-loop` | `null` | `plan and implement`, `scoped refactor`, `add unit tests`, `fix ... verified` | `规划并实现`, `新增功能`, `单会话闭环`, `补齐单测`, `分步实现` |
| `orch-boost` | `DeepInvestigator` | `flaky`, `race condition`, `deadlock`, `memory leak`, `intermittent`, `heisenbug`, `root cause` | `竞态`, `死锁`, `内存泄漏`, `偶现`, `根因排查`, `疑难 Bug`, `性能骤降` |
| `orch-boost` | `DeepCoder` | `adversarial`, `red-team`, `high-risk refactor`, `algorithm optimization`, `security audit`, `formal invariant` | `对抗`, `攻坚`, `高难重构`, `边界击穿`, `算法优化`, `核心引擎重写` |
| `orch-swarm` | `null` | `worktree`, `shared board`, `multi-worker`, `parallel across modules`, `fan-out` | `批量并行`, `多文件并行`, `共享看板`, `并行派发`, `多模块并行` |
| `orch-teamwork` | `null` | `multi-milestone`, `multi-day`, `long-horizon`, `scope interview`, `full-project delivery` | `里程碑`, `跨天`, `跨阶段`, `四门禁`, `范围访谈`, `长周期` |

## Tie-Breaking & Guardrails

1. Informational questions (`direct_score >= 5`) win unless strong workflow
   action signals outscore them.
2. When multiple orchestration modes score equally, `core/router.py` breaks ties
   toward stronger isolation and verification rigor:
   `orch-teamwork` > `orch-swarm` > `orch-boost` > `orch-loop`.
3. Never start a second mode while `.orch/active_run.json` is held by an
   active run; `core/ledger.py` enforces `ModeConflictError`.
