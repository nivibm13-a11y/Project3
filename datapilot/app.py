"""DataPilot Streamlit chat UI: upload a CSV, ask a question, watch agents plan/code/fix/review."""
import asyncio
import logging
import shutil
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st
from autogen_agentchat.base import TaskResult
from dotenv import load_dotenv

from team import MAX_MESSAGES, build_team, clean_answer, data_notes, make_model_client

load_dotenv()
logging.basicConfig(level=logging.INFO)
ROLE_ICON = {"user": "🧑", "planner": "🗺️", "coder": "💻", "executor": "⚙️", "reviewer": "✅"}

st.set_page_config(page_title="DataPilot", page_icon="📊", layout="wide")
st.title("📊 DataPilot: Self-Correcting Data Analyst")
ss = st.session_state


def describe(df: pd.DataFrame) -> str:
    """Short dataset description the Planner can use."""
    return (f"Dataset file: data.csv ({len(df):,} rows)\nColumns and types:\n{df.dtypes.to_string()}\n"
            f"First rows:\n{df.head(3).to_csv(index=False)}{data_notes(list(df.columns))}\n")


def show(source: str, content: str) -> None:
    with st.chat_message(source, avatar=ROLE_ICON.get(source, "🤖")):
        st.markdown(f"**{source.title()}**")
        st.markdown(content if source not in ("executor",) else f"```\n{content[:3000]}\n```")


SAMPLES = sorted((Path(__file__).parent / "sample_data").glob("*.csv"))


def reset_session(upload, file_id: str) -> None:
    """New data -> fresh sandbox folder, team and event loop."""
    work_dir = Path("workspace") / uuid.uuid4().hex[:8]
    work_dir.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(upload)
    df.to_csv(work_dir / "data.csv", index=False)
    if "loop" in ss:
        ss.loop.close()
    ss.loop = asyncio.new_event_loop()
    ss.update(file_id=file_id, work_dir=work_dir, df=df, log=[], approved=False,
              answer=None, first=True, team=build_team(work_dir, make_model_client()))


async def run_team(task: str) -> TaskResult | None:
    """Stream agent messages into the chat; return the final result."""
    result = None
    async for msg in ss.team.run_stream(task=task):
        if isinstance(msg, TaskResult):
            result = msg
            continue
        content = getattr(msg, "content", None)
        if isinstance(content, str) and content.strip():
            ss.log.append((msg.source, content))
            show(msg.source, content)
    return result


with st.sidebar:
    upload = st.file_uploader("Upload a sales CSV", type="csv")
    st.caption(f"Stops when the Reviewer says APPROVED or after {MAX_MESSAGES} messages.")
    if upload and ss.get("file_id") != upload.file_id:
        reset_session(upload, upload.file_id)
    if SAMPLES:
        sample = st.selectbox("...or use a sample file", [p.name for p in SAMPLES])
        if st.button("Use sample data"):
            reset_session(Path(__file__).parent / "sample_data" / sample, f"sample:{sample}")
    if "df" in ss:
        st.dataframe(ss.df.head(20), height=250)

if "df" not in ss:
    st.info("Upload a CSV in the sidebar, or pick a sample file and click 'Use sample data'.")
    st.stop()

for source, content in ss.log:
    show(source, content)

question = st.chat_input("Ask a question, or a follow-up after an answer")
if question:
    task = f"{describe(ss.df)}\nQuestion: {question}" if ss.first else f"Follow-up question: {question}"
    ss.first, ss.approved = False, False
    ss.log.append(("user", question))
    show("user", question)
    with st.spinner("Agents are working..."):
        result = ss.loop.run_until_complete(run_team(task))
    reviewer_msgs = [c for s, c in ss.log if s == "reviewer" and "APPROVED" in c]
    ss.answer = clean_answer(reviewer_msgs[-1]) if reviewer_msgs else None
    if result:
        st.caption(f"Stop reason: {result.stop_reason}")

if ss.get("answer"):
    st.divider()
    st.subheader("Final answer (Reviewer approved)")
    with st.container(border=True):
        st.markdown(ss.answer)
    if not ss.approved:
        col1, col2 = st.columns(2)
        if col1.button("👍 Approve answer", type="primary"):
            ss.approved = True
            st.rerun()
        col2.caption("Not happy? Type a follow-up question below; the same session continues.")
    else:
        st.success("Answer approved by you.")
    for png in sorted(ss.work_dir.glob("*.png")):
        st.image(str(png), caption=png.name)
        st.download_button(f"Download {png.name}", png.read_bytes(), png.name, key=f"dl-{png.name}")
    script = ss.work_dir / "analysis.py"
    if script.exists():
        st.download_button("Download analysis.py", script.read_bytes(), "analysis.py")
elif ss.log and question:
    st.warning("No approved answer within the message limit. Ask again or refine the question.")

if st.sidebar.button("Clear workspace folders"):
    shutil.rmtree("workspace", ignore_errors=True)
    ss.clear()
    st.rerun()
