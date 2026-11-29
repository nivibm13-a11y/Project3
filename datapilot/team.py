"""DataPilot agent team: Planner -> Coder -> Executor -> Reviewer, with a self-correcting loop."""
import logging
import os
import re
from collections.abc import Sequence
from pathlib import Path

from autogen_agentchat.agents import AssistantAgent, CodeExecutorAgent
from autogen_agentchat.conditions import MaxMessageTermination, TextMentionTermination
from autogen_agentchat.teams import (
    BaseGroupChat,
    RoundRobinGroupChat,
    SelectorGroupChat,
)
from autogen_core.models import ChatCompletionClient, ModelInfo
from autogen_ext.code_executors.local import LocalCommandLineCodeExecutor

logger = logging.getLogger(__name__)

MAX_MESSAGES = 12
ERROR_MARKERS = ("Traceback", "Error:", "exited with code", "No code blocks found")
HEADINGS = r"^[ \t]*\**(ANSWER|WHERE IT CAME FROM|FILES|SUGGESTED NEXT QUESTION|NOTE)\**:?[ \t]*$"


def data_notes(columns: Sequence[str]) -> str:
    """Facts the agents must respect, e.g. that profit cannot be computed without a cost column."""
    cols = " ".join(columns).lower()
    if not any(k in cols for k in ("cost", "profit", "margin")):
        return ("DATA NOTE: this file has NO cost, profit or margin column. If the question asks for "
                "profit or margin, the ANSWER must begin with: \"Note: this data has no cost column, so "
                "profit cannot be calculated. Using revenue instead:\"")
    return ""


def clean_answer(text: str) -> str:
    """Keep only the final answer part, drop APPROVED, turn section names into markdown headings."""
    start = text.find("ANSWER")
    text = text[start:] if start >= 0 else text
    text = text.replace("APPROVED", "").strip().replace("$", r"\$")
    return re.sub(HEADINGS, r"##### \1", text, flags=re.MULTILINE)

PLANNER_MSG = """You are the Planner. Read the user's question and the dataset description.
If a plan already exists and there is an error or feedback, reply only with one line telling the
Coder what to fix.
If the question needs data the file does not have (e.g. profit or margin needs a cost column),
plan with the closest available metric (e.g. revenue) and say clearly that it is a substitute.
Write a short numbered analysis plan (max 6 steps): which columns to use, how to compute
metrics (e.g. revenue = units * unit_price * (1 - discount); if there is a unit_cost column,
profit = units * (unit_price * (1 - discount) - unit_cost)), grouping, comparisons and
which 1-2 charts to draw. Compare FULL periods (whole months) unless the question explicitly
asks for something narrower; never decide "which fell most" from a single week. Weekly data is
for charts only. Do NOT write code."""

CODER_MSG = """You are the Coder. Write ONE complete Python script for the plan in a single
```python block. The FIRST line of the block must be exactly: # filename: analysis.py
Rules:
- Load data with pandas from 'data.csv' (current folder). Parse date columns explicitly.
- import matplotlib; matplotlib.use("Agg") before pyplot. Save charts as PNG with
  plt.savefig("<name>.png", bbox_inches="tight"); never call plt.show().
- Every chart needs a title, x and y axis labels, and units (e.g. "Revenue (Rs lakh)").
- Show ratios as percentages with 2 decimals (0.408 -> 40.80%).
- print() every number needed for the answer, clearly labelled, including the before AND after
  values behind every change (e.g. August total, September total, change). 1 lakh = 100,000.
- Month comparisons: compute month totals by grouping on each row's own month
  (df["order_date"].dt.to_period("M")), never by summing weekly groups (weeks cross month
  boundaries). Weekly grouping is only for charts. NEVER derive month totals from a weekly
  table (e.g. weekly_df[weekly_df["week"].dt.month == 8] is WRONG). Compute monthly totals
  directly from the raw rows in a separate groupby.
- Clean messy values before maths (e.g. "Rs 1,999" -> 1999, "10%" -> 0.10, blanks).
- The script must be deterministic (no randomness).
When you receive an error or reviewer feedback, rewrite the FULL script fixing it, and start
your reply with one line saying what you fixed."""

REVIEWER_MSG = """You are the Reviewer. Check the latest executed script and its output:
1. Does the printed output actually answer the user's question?
2. Are the numbers sensible (no NaN, no negative revenue, totals consistent)?
3. Breakdowns must be inside the subset the question is about. Example: "which region caused
   the category's drop" means the region split OF THAT CATEGORY only, so the region parts must
   add up to the category total and no part may be larger than the total.
4. Does every chart have a title, axis labels and units (check the code)?
5. Is the comparison over full periods (whole months), not a single week or partial period?
   Read the code: month totals must come from the raw rows grouped by month. If month totals
   are summed from a weekly table (weeks assigned to a month), reject it and tell the Coder.
6. Every number you will write must appear in the executor output. If a number you need was
   not printed, do not estimate it: ask the Coder to print it.
7. If the question asks for something the data cannot give (e.g. profit without a cost
   column), the ANSWER must begin with exactly: "Note: this data has no cost column, so
   profit cannot be calculated. Using revenue instead:" and then give the revenue result.
   Never call revenue "profit", not even in quotes.
8. Write drops as positive amounts with words, e.g. "fell by Rs 14.90 lakh", never "decrease of Rs -X".
If the last execution failed, say "Coder: fix the error above." and stop.
If anything is wrong, give short, specific feedback for the Coder. Do NOT say the approval word.
If everything is good, reply in exactly this format, using ONLY numbers from the output:

ANSWER
<1-2 sentences with exact numbers>

WHERE IT CAME FROM
<1-3 sentences explaining the cause with numbers>

FILES
<chart file names> | analysis.py

SUGGESTED NEXT QUESTION
<one useful follow-up question>

APPROVED

The word APPROVED on its own last line is mandatory when you approve; without it the
analysis never finishes."""


def make_model_client() -> ChatCompletionClient:
    """Build the LLM client from env vars (LLM_PROVIDER = anthropic | openai)."""
    provider = os.getenv("LLM_PROVIDER", "anthropic").lower()
    info = ModelInfo(vision=False, function_calling=True, json_output=False,
                     family="unknown", structured_output=False)
    if provider == "openai":
        from autogen_ext.models.openai import OpenAIChatCompletionClient
        return OpenAIChatCompletionClient(model=os.getenv("LLM_MODEL", "gpt-4.1"), model_info=info)
    from autogen_ext.models.anthropic import AnthropicChatCompletionClient
    return AnthropicChatCompletionClient(model=os.getenv("LLM_MODEL", "claude-sonnet-5-5"),
                                         model_info=info, max_tokens=4096)


def _last_text(messages: Sequence[object]) -> tuple[str, str]:
    """Return (source, content) of the most recent text chat message."""
    for msg in reversed(messages):
        content = getattr(msg, "content", None)
        if isinstance(content, str):
            return getattr(msg, "source", ""), content
    return "", ""


def next_speaker(messages: Sequence[object]) -> str:
    """Decide who talks next at run time. Errors and rejected reviews loop back to the Coder."""
    source, content = _last_text(messages)
    if source == "planner":
        return "coder"
    if source == "coder":
        return "executor"
    if source == "executor":
        return "coder" if any(m in content for m in ERROR_MARKERS) else "reviewer"
    if source == "reviewer":
        return "coder"
    return "planner"  # the user's question or a follow-up


SELECTOR_PROMPT = """Pick the next speaker from {participants}.
{roles}
Rules: after the user -> planner; after planner -> coder; after coder -> executor;
after executor with an error -> coder, otherwise -> reviewer; after reviewer feedback -> coder.
Conversation:
{history}
Reply with only the agent name."""


def build_team(work_dir: Path, model_client: ChatCompletionClient, mode: str | None = None) -> BaseGroupChat:
    """Create the 4-agent team that runs code only inside work_dir.

    mode (env TEAM_MODE): "roundrobin" = fixed turn order (default, brief core),
    "llm" = SelectorGroupChat where the LLM picks the next speaker (brief stretch),
    "rules" = SelectorGroupChat with next_speaker() routing.
    """
    mode = (mode or os.getenv("TEAM_MODE", "roundrobin")).lower()
    executor = LocalCommandLineCodeExecutor(work_dir=work_dir, timeout=120, cleanup_temp_files=False)
    agents = [
        AssistantAgent("planner", model_client=model_client, system_message=PLANNER_MSG,
                       description="Writes the analysis plan."),
        AssistantAgent("coder", model_client=model_client, system_message=CODER_MSG,
                       description="Writes and fixes the Python code."),
        CodeExecutorAgent("executor", code_executor=executor, description="Runs the latest code."),
        AssistantAgent("reviewer", model_client=model_client, system_message=REVIEWER_MSG,
                       description="Checks results, gives feedback or approves."),
    ]
    stop = TextMentionTermination("APPROVED", sources=["reviewer"]) | MaxMessageTermination(MAX_MESSAGES)
    logger.info("Team built, mode=%s, sandbox=%s", mode, work_dir)
    if mode == "roundrobin":
        return RoundRobinGroupChat(agents, termination_condition=stop)
    return SelectorGroupChat(agents, model_client=model_client, termination_condition=stop,
                             selector_func=next_speaker if mode == "rules" else None,
                             selector_prompt=SELECTOR_PROMPT, allow_repeated_speaker=True)
