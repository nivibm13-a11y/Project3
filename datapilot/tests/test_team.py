"""DataPilot tests. Scripted LLM replies (no API cost) drive the real team, executor and sandbox."""
import asyncio
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as Msg

import pandas as pd
import pytest
from autogen_agentchat.base import TaskResult
from autogen_ext.models.replay import ReplayChatCompletionClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from team import MAX_MESSAGES, build_team, next_speaker

BUGGY = """```python
# filename: analysis.py
import pandas as pd
df = pd.read_csv("data.csv")
print(df.groupby("category")["revenue"].sum())
```"""

FIXED = """Fixed: revenue column is now created before grouping.
```python
# filename: analysis.py
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
df = pd.read_csv("data.csv")
df["revenue"] = df["units"] * df["unit_price"] * (1 - df["discount"])
totals = df.groupby("category")["revenue"].sum()
print("TOTALS", totals.round(2).to_dict())
totals.plot(kind="bar", title="Revenue by category")
plt.xlabel("Category"); plt.ylabel("Revenue (Rs)")
plt.savefig("category_revenue.png", bbox_inches="tight")
```"""

APPROVAL = "ANSWER\nElectronics leads.\n\nFILES\ncategory_revenue.png | analysis.py\n\nAPPROVED"


@pytest.fixture
def work_dir(tmp_path: Path) -> Path:
    pd.DataFrame({"category": ["Electronics", "Grocery", "Electronics"], "units": [2, 10, 1],
                  "unit_price": [1000, 50, 500], "discount": [0.0, 0.1, 0.0]}
                 ).to_csv(tmp_path / "data.csv", index=False)
    return tmp_path


def run(work_dir: Path, replies: list[str], task: str = "Revenue by category?") -> tuple[list, TaskResult]:
    team = build_team(work_dir, ReplayChatCompletionClient(replies), mode="rules")

    async def go() -> tuple[list, TaskResult]:
        msgs, result = [], None
        async for m in team.run_stream(task=task):
            if isinstance(m, TaskResult):
                result = m
            elif isinstance(getattr(m, "content", None), str):
                msgs.append(m)
        return msgs, result

    return asyncio.run(go())


@pytest.mark.parametrize("source,content,expected", [
    ("user", "question", "planner"),
    ("planner", "1. plan", "coder"),
    ("coder", "```python```", "executor"),
    ("executor", "Traceback ...\nKeyError: 'revenue'", "coder"),
    ("executor", "No code blocks found in the thread.", "coder"),
    ("executor", "TOTALS {...}", "reviewer"),
    ("reviewer", "Add axis labels", "coder"),
])
def test_routing(source: str, content: str, expected: str) -> None:
    assert next_speaker([Msg(source=source, content=content)]) == expected


def test_routing_skips_non_text_events() -> None:
    msgs = [Msg(source="coder", content="code"), Msg(source="executor", content=object())]
    assert next_speaker(msgs) == "executor"


def test_self_correction_loop(work_dir: Path) -> None:
    """Buggy code -> executor error -> coder fixes on its own -> reviewer approves."""
    msgs, result = run(work_dir, ["1. compute revenue", BUGGY, FIXED, APPROVAL])
    sources = [m.source for m in msgs]
    assert sources == ["user", "planner", "coder", "executor", "coder", "executor", "reviewer"]
    assert "KeyError" in msgs[3].content           # the error was seen
    assert "TOTALS" in msgs[5].content             # the fix worked
    assert "APPROVED" in result.stop_reason
    assert (work_dir / "category_revenue.png").exists()


def test_analysis_py_is_reproducible(work_dir: Path) -> None:
    msgs, _ = run(work_dir, ["plan", FIXED, APPROVAL])
    script = work_dir / "analysis.py"
    assert script.exists()
    rerun = subprocess.run([sys.executable, "analysis.py"], check=True, cwd=work_dir, capture_output=True, text=True)
    assert rerun.stdout.strip() == next(m.content for m in msgs if m.source == "executor").strip()
    assert "Electronics': 2500.0" in rerun.stdout  # 2*1000 + 1*500


def test_stops_at_message_limit(work_dir: Path) -> None:
    """Reviewer never approves -> run must stop at MAX_MESSAGES, never loop forever."""
    msgs, result = run(work_dir, ["plan"] + [FIXED, "Needs more detail."] * 10)
    assert len(msgs) == MAX_MESSAGES
    assert "Maximum number of messages" in result.stop_reason


def test_only_reviewer_can_approve(work_dir: Path) -> None:
    """The word APPROVED from another agent must not end the run."""
    msgs, result = run(work_dir, ["Plan: wait until APPROVED", FIXED, APPROVAL])
    assert msgs[-1].source == "reviewer" and "APPROVED" in result.stop_reason


def test_code_runs_inside_sandbox(work_dir: Path) -> None:
    run(work_dir, ["plan", FIXED, APPROVAL])
    assert sorted(p.name for p in work_dir.glob("*.png")) == ["category_revenue.png"]
    assert not list(Path.cwd().glob("category_revenue.png"))


def test_followup_continues_same_session(work_dir: Path) -> None:
    team = build_team(work_dir, ReplayChatCompletionClient(
        ["plan", FIXED, APPROVAL, "plan 2", FIXED, APPROVAL]), mode="rules")

    async def go() -> list:
        first = await team.run(task="Revenue by category?")
        second = await team.run(task="Follow-up question: and by units?")
        return [first, second]

    first, second = asyncio.run(go())
    assert "APPROVED" in second.stop_reason
    assert second.messages[0].content.startswith("Follow-up") and second.messages[1].source == "planner"
    assert first.messages[0].content == "Revenue by category?"


def test_sample_data_has_expected_story() -> None:
    csv = Path(__file__).resolve().parents[1] / "sample_data" / "sales_2026.csv"
    if not csv.exists():
        pytest.skip("run make_sample_data.py first")
    d = pd.read_csv(csv, parse_dates=["order_date"])
    assert len(d) == 12480
    d["rev"] = d.units * d.unit_price * (1 - d.discount)
    d = d[d.order_date.dt.month.isin([8, 9])]
    change = d.pivot_table(index="category", columns=d.order_date.dt.month, values="rev", aggfunc="sum")
    assert (change[9] - change[8]).idxmin() == "Electronics"
    assert (d.unit_cost < d.unit_price).all()
    expected = d.units * (d.unit_price * (1 - d.discount) - d.unit_cost)
    assert (d.profit - expected).abs().max() < 0.01


def test_round_robin_mode_self_corrects(work_dir: Path) -> None:
    """Brief core setup: fixed order planner -> coder -> executor -> reviewer, repeating."""
    team = build_team(work_dir, ReplayChatCompletionClient(
        ["plan", BUGGY, "Coder: fix the error above.", "Coder: fix the KeyError.", FIXED, APPROVAL]),
        mode="roundrobin")
    result = asyncio.run(team.run(task="Revenue by category?"))
    sources = [m.source for m in result.messages if isinstance(m.content, str)]
    assert sources == ["user", "planner", "coder", "executor", "reviewer",
                       "planner", "coder", "executor", "reviewer"]
    assert "APPROVED" in result.stop_reason
    assert (work_dir / "category_revenue.png").exists()


def test_llm_selector_mode(work_dir: Path) -> None:
    """Brief stretch: the LLM picks each speaker (replayed selector answers are interleaved)."""
    team = build_team(work_dir, ReplayChatCompletionClient(
        ["planner", "plan", "coder", FIXED, "executor", "reviewer", APPROVAL]), mode="llm")
    result = asyncio.run(team.run(task="Revenue by category?"))
    sources = [m.source for m in result.messages if isinstance(m.content, str)]
    assert sources == ["user", "planner", "coder", "executor", "reviewer"]
    assert "APPROVED" in result.stop_reason


def test_data_notes_flags_missing_cost() -> None:
    from team import data_notes
    assert "no cost column" in data_notes(["product", "units", "unit_price"])
    assert data_notes(["product", "unit_cost"]) == ""
