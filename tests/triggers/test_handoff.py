"""Route a review before scoring the task described in the handoff."""
import pytest

from core.router import classify_intent


@pytest.mark.parametrize("prompt, target, signals", [
    ("接着上次登录功能继续，之前有个偶发错误", "orch-loop", ["resume"]),
    ("继续上个任务", "orch-loop", ["resume"]),
    ("继续分析上次的死锁", "orch-loop", ["resume"]),
    ("不要验收里程碑，只接手这个任务", "orch-loop", ["resume"]),
    ("先不要验收里程碑，只验收这个任务", "orch-loop", ["acceptance"]),
    ("Do not review the milestone, resume the task", "orch-loop", ["resume"]),
    ("Do not review the milestone. Resume the task.", "orch-loop", ["resume"]),
    ("请接手这个里程碑，暂不验收", "orch-teamwork", ["resume"]),
    ("请继续昨天的开发", "orch-loop", ["resume"]),
    ("接手这个项目，先看看状态", "orch-loop", ["resume"]),
    ("验收这个里程碑，先看看状态", "orch-teamwork", ["acceptance"]),
    ("What is left to do?", "orch-loop", ["resume"]),
    ("继续排查那个偶发错误", "orch-loop", ["resume"]),
    ("先不要接手，验收这个改动", "orch-loop", ["acceptance"]),
    ("请继续", "orch-loop", ["resume"]),
    ("接手并行开发的任务，还差什么？", "orch-loop", ["resume"]),
    ("Resume the task about a deadlock", "orch-loop", ["resume"]),
    ("What remains for this milestone?", "orch-teamwork", ["resume"]),
    ("验收这个里程碑", "orch-teamwork", ["acceptance"]),
    ("Review this milestone with flaky tests", "orch-teamwork", ["acceptance"]),
    ("验收这个改动", "orch-loop", ["acceptance"]),
    ("Take over and verify the delivery", "orch-loop", ["resume", "acceptance"]),
])
def test_read_only_first(prompt, target, signals):
    result = classify_intent(prompt)
    assert result["target"] == target and result["matched_signals"] == signals
    assert "read-only" in result["rationale"] and result["boost_track"] is None


@pytest.mark.parametrize("prompt", [
    "不要接手", "暂不验收", "请不要继续排查", "Don’t resume the project", "Do not verify the delivery",
    "How does resume work?", "Help format a resume", "Explain acceptance checks",
    "解释一下验收是什么", "给新功能制定验收标准", "继续教育是什么", "实现一个继续按钮",
])
def test_incidental_language(prompt):
    assert not {"resume", "acceptance"}.intersection(classify_intent(prompt)["matched_signals"])


@pytest.mark.parametrize("prompt, target", [
    ("不需要验收这个任务", "direct"), ("先不要验收里程碑", "direct"),
    ("Do not resume the task about a deadlock", "direct"),
    ("不要继续排查偶发错误", "direct"), ("暂不接手，先解释一下接口", "direct"),
    ("这个改动需要做计划吗", "direct"), ("Which workflow should I choose?", "direct"),
    ("找出偶发失败原因", "orch-boost"), ("Investigate a flaky test", "orch-boost"),
    ("前后端可以一起做吗", "orch-swarm"), ("Split across parallel workers", "orch-swarm"),
    ("规划并实现登录功能", "orch-loop"), ("Plan and implement login", "orch-loop"),
    ("跨阶段交付", "orch-teamwork"), ("Multi-milestone delivery", "orch-teamwork"),
])
def test_workflow_examples(prompt, target):
    assert classify_intent(prompt)["target"] == target
