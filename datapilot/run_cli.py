"""Headless test run: python run_cli.py <csv> "<question>"."""
import asyncio
import logging
import shutil
import sys
import uuid
from pathlib import Path

import pandas as pd
from autogen_agentchat.base import TaskResult
from dotenv import load_dotenv

from team import build_team, data_notes, make_model_client

logging.basicConfig(level=logging.WARNING, format="%(message)s")
logger = logging.getLogger("datapilot")
logger.setLevel(logging.INFO)


async def main(csv: str, question: str) -> None:
    load_dotenv()
    work_dir = Path("workspace") / uuid.uuid4().hex[:8]
    work_dir.mkdir(parents=True)
    shutil.copy(csv, work_dir / "data.csv")
    df = pd.read_csv(csv)
    task = (f"Dataset file: data.csv ({len(df):,} rows)\nColumns and types:\n{df.dtypes.to_string()}\n"
            f"First rows:\n{df.head(3).to_csv(index=False)}{data_notes(list(df.columns))}\n"
            f"Question: {question}")
    async for msg in build_team(work_dir, make_model_client()).run_stream(task=task):
        if isinstance(msg, TaskResult):
            logger.info("\n== STOP: %s | files: %s", msg.stop_reason, sorted(p.name for p in work_dir.iterdir()))
        elif isinstance(getattr(msg, "content", None), str):
            logger.info("\n--- %s ---\n%s", msg.source.upper(), msg.content[:1500])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
