# DataPilot: Self-Correcting Data Analyst (Track 3, AutoGen)

Ask a business question about a sales CSV in plain English. A team of AutoGen agents plans the
analysis, writes Python, runs it in a sandbox folder, fixes its own errors, and has its work
reviewed. You get a plain-English answer, PNG charts and the working `analysis.py`.

## Agents and flow

| Agent | Job |
|-------|-----|
| Planner | Writes a numbered analysis plan from the question and the columns |
| Coder | Writes `analysis.py` (pandas + matplotlib) and rewrites it after an error or feedback |
| Executor | `CodeExecutorAgent` + `LocalCommandLineCodeExecutor`, runs only inside `workspace/<session>/` |
| Reviewer | Checks the answer, the numbers and the chart labels, then replies with feedback or `APPROVED` |
| You (human) | Approve the answer in the UI or ask a follow-up; the same session continues |

```
question -> Planner -> Coder -> Executor --error--> Coder (loop)
                                   |ok
                                Reviewer --feedback--> Coder (loop)
                                   |APPROVED -> answer + charts + analysis.py
```

* Team, chosen with `TEAM_MODE` in `.env`:
  * `rules`: `SelectorGroupChat` with `selector_func=next_speaker`. The path is decided
    at run time from the last message: errors and rejected reviews go straight back to the Coder.
  * `roundrobin` (default): `RoundRobinGroupChat`, the brief's core setup (Planner, Coder, Executor,
    Reviewer, repeating). After an error the Reviewer and Planner just pass it back to the Coder.
  * `llm`: `SelectorGroupChat` where the LLM picks the next speaker (the brief's stretch goal).
* Stopping: `TextMentionTermination("APPROVED", sources=["reviewer"]) | MaxMessageTermination(12)`.
* Human in the loop: the Streamlit UI acts as the user proxy. It shows the approve button and
  takes follow-up questions, which continue the same team conversation.

## Setup (about 5 minutes)

```bash
cd datapilot
python -m venv .venv && .venv\Scripts\activate      # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                               # then add your API key
python make_sample_data.py                           # creates sample_data/sales_2026.csv
streamlit run app.py
```

`.env` settings: `LLM_PROVIDER` is `anthropic` (default) or `openai`, plus `LLM_MODEL` and the
matching API key.

## Sample

Input: `sample_data/sales_2026.csv` (12,480 rows: order_date, region, category, product, units,
unit_price, unit_cost, discount, profit; profit = units × (unit_price × (1 − discount) − unit_cost)). Question:

> Which category had the biggest revenue drop in September vs August, and which region caused most of it?

Expected output: the agent conversation (plan, code, any `ERROR` followed by `Fixed`, reviewer
feedback, then `APPROVED`), then:

```
ANSWER
Electronics had the biggest drop ...
WHERE IT CAME FROM
South region caused most of it ... Earbuds X2 and Smartwatch Lite ...
FILES
category_trend.png | region_breakdown.png | analysis.py
SUGGESTED NEXT QUESTION
...
```

The sample data has a deliberate South/Electronics drop in September, so you can check the answer.
Re-running `python analysis.py` inside the session folder gives the same numbers.

## Tests

```bash
docker build -t datapilot . && docker run --rm datapilot python -m pytest tests -q
```
17 tests run with scripted model replies (`ReplayChatCompletionClient`), so they make no API calls.
They cover routing, the self-correction loop (a forced `KeyError` that the Coder then fixes), the
12-message limit, that only the Reviewer can approve, that code runs inside the sandbox folder,
that `analysis.py` gives the same numbers when re-run, follow-up questions, all three team modes,
and the sample data.

## Files
`app.py` Streamlit UI · `team.py` agents, routing and termination · `make_sample_data.py` data generator · `run_cli.py` headless run · `tests/`
