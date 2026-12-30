"""Deterministic bilingual intent router for OrchLedger orchestration modes."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

ROUTE_TARGETS = (
    "direct",
    "orch-loop",
    "orch-boost",
    "orch-swarm",
    "orch-teamwork",
)

BOOST_TRACKS = (
    "DeepInvestigator",
    "DeepCoder",
)

# (label, weight, compiled_regex)
_SignalRule = Tuple[str, int, Any]


def _compile_rules(specs: List[Tuple[str, int, str]]) -> List[_SignalRule]:
    return [(label, weight, re.compile(pattern, re.IGNORECASE)) for label, weight, pattern in specs]


TEAMWORK_RULES = _compile_rules(
    [
        ("multi-milestone", 5, r"\bmulti[- ]?milestone\b"),
        ("multi-day", 5, r"\bmulti[- ]?day\b"),
        ("long-horizon", 5, r"\blong[- ]?horizon\b"),
        ("milestone-audit", 4, r"\b(milestone|roadmap|sprint)\b.{0,30}\b(audit|gate|handoff|delivery)\b"),
        ("scope-interview", 4, r"\bscope\s+interview\b"),
        ("full-project-delivery", 4, r"\bfull[- ]project\s+delivery\b"),
        ("zh-milestone", 5, r"里程碑|跨天|跨阶段|四道?门禁|范围访谈|长周期|跨周"),
    ]
)

SWARM_RULES = _compile_rules(
    [
        ("worktree", 5, r"\bworktrees?\b"),
        ("shared-board", 5, r"\bshared\s+(message\s+)?board\b"),
        ("multi-worker", 5, r"\b(multi[- ]?worker|parallel\s+(?:agents?|workers?)|swarm)\b"),
        ("parallel-files", 4, r"\bparallel\b.{0,35}\b(files?|modules?|packages?|services?)\b"),
        ("many-files-parallel", 4, r"\b(many|multiple|across\s+\d+)\s+(files?|modules?|services?)\b.{0,25}\b(parallel|concurrent)\b"),
        ("fan-out", 4, r"\bfan[- ]?out\b"),
        ("zh-swarm", 5, r"可以.{0,6}并行|可以一起做|并行开发|批量并行|多文件并行|共享看板|并行派发|多\s*worker|拆分成?多个子任务并行|多模块并行"),
    ]
)

BOOST_INVESTIGATOR_RULES = _compile_rules(
    [
        ("flaky", 5, r"\bflaky\b"),
        ("race-condition", 5, r"\brace\s+condition\b"),
        ("deadlock", 5, r"\bdeadlock\b"),
        ("memory-leak", 5, r"\bmemory\s+leak\b"),
        ("heisenbug", 5, r"\bheisenbug\b"),
        ("intermittent", 4, r"\bintermittent(ly)?\b"),
        ("root-cause", 4, r"\broot\s+cause\b"),
        ("perf-regression", 4, r"\b(performance\s+drop|latency\s+spike|cpu\s+spike)\b"),
        ("zh-investigator", 5, r"竞态|死锁|内存泄漏|偶现|偶发|根因排查|疑难\s*bug|性能骤降|深度排查"),
    ]
)

BOOST_CODER_RULES = _compile_rules(
    [
        ("adversarial", 5, r"\badversarial\b"),
        ("red-team", 5, r"\bred[- ]?team\b"),
        ("high-risk-refactor", 5, r"\bhigh[- ]?risk\s+refactor"),
        ("algorithm-opt", 4, r"\balgorithm\s+optimiz"),
        ("security-audit", 4, r"\bsecurity\s+(audit|hardening)\b"),
        ("formal-invariant", 4, r"\b(formal\s+)?invariants?\b"),
        ("core-rewrite", 4, r"\bcore\s+engine\s+rewrite\b"),
        ("zh-coder", 5, r"对抗|攻坚|高难重构|边界击穿|算法优化|核心引擎重写|安全加固"),
    ]
)

LOOP_RULES = _compile_rules(
    [
        ("plan-and-implement", 4, r"\bplan\s+and\s+implement\b"),
        ("feature-impl", 3, r"\b(implement|build|add)\s+(a\s+)?(feature|endpoint|module|cli|handler)\b"),
        ("scoped-refactor", 4, r"\bscoped\s+refactor\b"),
        ("fix-with-tests", 4, r"\bfix\b.{0,25}\b(tests?|verified|verification)\b"),
        ("unit-tests", 3, r"\b(add|write)\s+unit\s+tests?\b"),
        ("single-session-loop", 4, r"\b(single[- ]session|replan\s+triggers?)\b"),
        ("zh-loop", 4, r"规划并实现|新增功能|单会话闭环|补齐单测|修复.{0,12}并验证|分步实现"),
    ]
)

DIRECT_RULES = _compile_rules(
    [
        ("explain-question", 6, r"^\s*(what\s+is|what\s+does|how\s+does|why\s+does|explain|summarize)\b"),
        ("typo-or-trivial", 5, r"\b(fix\s+(a\s+)?typo|rename\s+(one|a)\s+variable|check\s+status)\b"),
        ("zh-question", 6, r"解释一下|是什么|什么意思|怎么理解|改个拼写|看看状态|总结一下"),
    ]
)

# Handoff and acceptance prompts concern existing work, even if they
# describe a hard bug or a parallel change. Never infer write authorization.
RESUME_RE = re.compile(
    r"\b(resume (the |our |my |this |last |previous )?(task|project|work|run|handoff|implementation|development)"
    r"|take over|pick up where|continue (from|the|this|our|my|working|with)|what('s| is) (left|outstanding)|what remains)\b"
    r"|^(?:please )?(?:resume|continue)[.!?]?$|接手|接着上次|继续上次|还差什么|还有哪些没测|做到哪"
    r"|^(?:请|帮我)?继续(?:$|[，。！]|开发|做|完成|推进|之前|昨天|上回|上个|上一|分析|刚才|这个|任务|排查|调查|修复|实现)", re.I)
ACCEPT_RE = re.compile(
    r"\b(acceptance (review|check)|(?:review|verify|audit|accept|check) (?:the |this |our |last )?"
    r"(milestone|delivery|deliverable|completed work|task|test results)|is (?:this|it) (?:done|complete))\b"
    r"|验收(?!标准|条件|用例|测试|流程|是什么)|核对.{0,10}(交付|测试)|检查.{0,22}(是否完成|是否真的完成|上次测试)", re.I)
IGNORE_INTENT_RE = re.compile(
    r"(?:^|\s)(?:explain|summarize|how does|what does|what is (?!left\b|outstanding\b))\b.*"
    r"|(?:解释(?:一下)?|什么是|总结一下|怎么理解).*"
    r"|(?:接手|验收)(?:是什么|什么意思)", re.I)
NEGATED_ACTION_RE = re.compile(
    r"\b(?:do not|don['’]t|never|avoid)\s+(?:resume|continue|take over|review|verify|accept|check|audit)\b.*"
    r"|(?:不要|不用|无需|不需要|别|不必|暂不|不想)(?:再)?(?:继续|接手|验收).*", re.I)
CLAUSE_RE = re.compile(r"[,，。；;!?！？\n]|\.(?=\s|$)|\bbut\b|但是?", re.I)
MILESTONE_RE = re.compile(r"\b(milestones?|roadmap|sprint)\b|里程碑|跨阶段|多阶段", re.I)


WORKFLOW_ACTION_RE = re.compile(
    r"\b(implement|refactor|migrate|parallel|audit|fix|debug|investigate|rewrite|deliver)\b|实现|重构|迁移|并行|排查|修复|重写|交付",
    re.IGNORECASE,
)


def _score_rules(text: str, rules: List[_SignalRule]) -> Tuple[int, List[str]]:
    score = 0
    matched: List[str] = []
    for label, weight, pattern in rules:
        if pattern.search(text):
            score += weight
            matched.append(label)
    return score, matched


def classify_intent(prompt: str) -> Dict[str, Any]:
    """Classify a user prompt into one of the five OrchLedger routing targets."""
    text = (prompt or "").strip()
    if not text:
        return {
            "target": "direct",
            "boost_track": None,
            "confidence": 0.5,
            "matched_signals": [],
            "rationale": "Empty prompt defaults to direct handling.",
        }

    direct_score, direct_signals = _score_rules(text, DIRECT_RULES)
    # Ignore negated actions and definitions within their own clause. A
    # separate request to see status must not erase an explicit takeover.
    parts = [NEGATED_ACTION_RE.sub("", part).strip() for part in CLAUSE_RE.split(text)]
    # Keep negated objects out of the later workflow scores as well.
    if NEGATED_ACTION_RE.search(text):
        text = " ".join(parts)
    clauses = [IGNORE_INTENT_RE.sub("", part).strip() for part in parts]
    resume = any(RESUME_RE.search(part) for part in clauses)
    acceptance = any(ACCEPT_RE.search(part) for part in clauses)
    if resume or acceptance:
        return {
            "target": "orch-teamwork" if any(MILESTONE_RE.search(c) for c in clauses) else "orch-loop",
            "boost_track": None,
            "confidence": 0.9,
            "matched_signals": (["resume"] if resume else []) + (["acceptance"] if acceptance else []),
            "rationale": "Inspect existing work and evidence read-only. Match the task before continuing.",
        }
    team_score, team_signals = _score_rules(text, TEAMWORK_RULES)
    swarm_score, swarm_signals = _score_rules(text, SWARM_RULES)
    inv_score, inv_signals = _score_rules(text, BOOST_INVESTIGATOR_RULES)
    coder_score, coder_signals = _score_rules(text, BOOST_CODER_RULES)
    boost_score = inv_score + coder_score
    boost_signals = inv_signals + coder_signals
    loop_score, loop_signals = _score_rules(text, LOOP_RULES)

    # Pure informational questions / trivial edits route directly unless heavy orchestration signals dominate.
    if direct_score >= 5 and max(team_score, swarm_score, boost_score, loop_score) < direct_score:
        return {
            "target": "direct",
            "boost_track": None,
            "confidence": 0.9,
            "matched_signals": direct_signals,
            "rationale": "Informational query or trivial single-step edit needs no orchestration overhead.",
        }

    candidates: List[Tuple[str, int, List[str]]] = [
        ("orch-teamwork", team_score, team_signals),
        ("orch-swarm", swarm_score, swarm_signals),
        ("orch-boost", boost_score, boost_signals),
        ("orch-loop", loop_score, loop_signals),
    ]

    # Pick highest score; tie-break favors higher-isolation/rigor workflows in order listed above.
    best_target = "direct"
    best_score = 0
    best_signals: List[str] = []
    for target, score, signals in candidates:
        if score > best_score:
            best_target = target
            best_score = score
            best_signals = signals

    if best_score == 0:
        if WORKFLOW_ACTION_RE.search(text) and (len(text.split()) >= 8 or len(re.findall(r"[\u3400-\u9fff]", text)) >= 12):
            return {
                "target": "orch-loop",
                "boost_track": None,
                "confidence": 0.65,
                "matched_signals": ["multi-step-action-fallback"],
                "rationale": "Multi-word engineering task without parallel/adversarial signals routes to orch-loop.",
            }
        return {
            "target": "direct",
            "boost_track": None,
            "confidence": 0.75,
            "matched_signals": direct_signals,
            "rationale": "No multi-step orchestration signals detected; handle directly.",
        }

    boost_track: Optional[str] = None
    if best_target == "orch-boost":
        boost_track = "DeepInvestigator" if inv_score >= coder_score else "DeepCoder"

    total_orch_score = sum(s for _, s, _ in candidates)
    confidence = round(min(0.99, max(0.6, best_score / float(max(total_orch_score, 1)) * 0.5 + 0.45)), 2)

    rationale_map = {
        "orch-teamwork": "Long-horizon multi-milestone or gated delivery signals matched.",
        "orch-swarm": "Multi-file/module parallel worktree or shared-board signals matched.",
        "orch-boost": "High-difficulty debugging or adversarial engineering signals matched ({0}).".format(
            boost_track
        ),
        "orch-loop": "Scoped plan-execute-verify loop signals matched.",
    }

    return {
        "target": best_target,
        "boost_track": boost_track,
        "confidence": confidence,
        "matched_signals": best_signals,
        "rationale": rationale_map[best_target],
    }
