# DataPilot Test Report

Date: 2026-11-29 · Team mode: `roundrobin` (default) · Model: `gpt-4.1` · Sample files: `sample_data/sales_2026.csv` (12,480 rows, 8 columns incl. `unit_cost`), `sample_data/sales_messy.csv` (800 rows)

## 1. Automated tests: 22/22 passed

Command: `docker run --rm --env-file .env -e RUN_LIVE=1 datapilot python -m pytest tests -v`
(Without `RUN_LIVE=1`, the one live UI test is skipped and no API calls are made.)

| # | Test | What it proves | Result |
|---|------|----------------|--------|
| 1-7 | `test_routing[...]` (7 cases) | user→planner, planner→coder, coder→executor, error→coder, no code→coder, success→reviewer, feedback→coder | ✅ |
| 8 | `test_routing_skips_non_text_events` | Internal events don't confuse routing | ✅ |
| 9 | `test_self_correction_loop` | Buggy code → `KeyError: 'revenue'` → Coder fixes it on its own → APPROVED | ✅ |
| 10 | `test_round_robin_mode_self_corrects` | The same fix loop in `RoundRobinGroupChat` (brief core) | ✅ |
| 11 | `test_llm_selector_mode` | `SelectorGroupChat` where the LLM picks the next speaker (brief stretch) | ✅ |
| 12 | `test_analysis_py_is_reproducible` | Re-running the saved `analysis.py` gives exactly the same numbers | ✅ |
| 13 | `test_stops_at_message_limit` | No approval → stops at 12 messages, never loops forever | ✅ |
| 14 | `test_only_reviewer_can_approve` | "APPROVED" from another agent doesn't end the run | ✅ |
| 15 | `test_code_runs_inside_sandbox` | Output files are written only inside the session folder | ✅ |
| 16 | `test_followup_continues_same_session` | A follow-up question continues the same conversation | ✅ |
| 17 | `test_sample_data_has_expected_story` | Sample data: 12,480 rows, Electronics has the biggest Sep drop | ✅ |
| 18 | `test_start_screen_and_sample_load` (UI) | Start screen shows, "Use sample data" loads 12,480 × 7 into the sandbox | ✅ |
| 19 | `test_messy_sample_loads` (UI) | The messy CSV loads in the UI | ✅ |
| 20 | `test_live_question_through_ui` (UI, live LLM) | Question typed in the chat → approved answer naming Electronics and South, charts and analysis.py created, Approve button works | ✅ |

Also: `test_clean_answer_formats_and_strips` (answer formatting) and `test_data_notes_flags_missing_cost`.

## 2. Live questions (real LLM), each checked against an independent pandas calculation

| # | File | Question | Agents' answer | Check | Code runs |
|---|------|----------|----------------|-------|-----------|
| L1 | sales_2026 | Biggest category drop Sep vs Aug, and which region? | Electronics 143.31 L → 125.92 L (−17.39 L); South −26.89 L | ✅ exact | 1 |
| L2 | sales_2026 | Did discounts on Earbuds X2 change? | 7.25% → 6.94% (−0.31 pp) | ✅ exact | 2 (fixed own code) |
| L3 | sales_2026 | Monthly revenue trend by category | Electronics peak 171.76 L (May), low 118.22 L (Feb); Fashion 112.17 L (Apr) to 93.76 L (Sep) … | ✅ exact | 1 |
| L4 | sales_2026 | Which region grew most in Sep? | East 86.40 L → 95.53 L (+10.57%) | ✅ exact | 1 |
| L5 | sales_2026 | Weekly revenue by product (South), which fell most? | Smartwatch Lite 19.00 L → 4.10 L (−14.90 L), 2 of 2 runs | ✅ exact | 1 |
| L6 | sales_messy | Highest-revenue region and its average discount? | North Rs 50.12 L, 7.63% | ✅ exact | 2 (fixed own code) |

All six stopped on `APPROVED` and saved chart PNG(s) and `analysis.py`. L2 and L6 show the
self-correcting loop live: the first script failed, and the Coder fixed it without help.

### Profit questions (after adding `unit_cost`)

| # | File | Question | Agents' answer | Check |
|---|------|----------|----------------|-------|
| P1 | sales_2026 | Highest profit product in September? | Running Shoes Rs 17.25 L | ✅ (Smartwatch Lite 15.39 L second) |
| P2 | sales_2026 | Best profit margin by category, 2026? | Fashion 40.80% | ✅ (Home 36.81%, Electronics 30.28%, Grocery 22.07%) |
| P3 | sales_messy | Which region made the most profit? | East Rs 17.21 L | ✅ (North 16.74 L) |

Profit = units × (unit_price × (1 − discount) − unit_cost).

## 3. Bugs found during testing and fixed

| Bug | Fix |
|-----|-----|
| Reviewer gave the answer without `APPROVED`, so the run went to the 12-message limit | Reviewer prompt: the `APPROVED` line is mandatory |
| `analysis.py` was deleted after it ran | `cleanup_temp_files=False` on the executor |
| L5 compared only the last week of each month | Planner and Reviewer must compare full periods |
| L5 wrote "decrease of Rs -362,355" | Drops are written as positive amounts |
| L5 Reviewer made up Aug/Sep figures that weren't printed | Coder prints before and after values; Reviewer uses only printed numbers |
| L5 month totals built from weekly groups (weeks crossing month boundaries) | Coder and Reviewer rule (month totals from raw rows), and default model changed from gpt-4o to gpt-4.1, which follows it (gpt-4o still broke it 2 of 2 times) |
| Final answer cut off in the UI (code box, no line wrap) | Answer shown as wrapped text with section headings; only the ANSWER part, without reviewer notes |
| "Highest profit" answered with revenue labelled as profit (Running Shoes 5.16 L, wrong product too) | App tells agents when there's no cost column; answer now starts "Note: this data has no cost column, so profit cannot be calculated. Using revenue instead:" and gives Smartwatch Lite Rs 62.98 L (verified), 2 of 2 runs |
| No way to test the UI without a file picker | "Use sample data" button and Streamlit `AppTest` UI tests |

## 4. Notes

- With `TEAM_MODE=roundrobin`, each fix cycle takes 4 messages (Executor, Reviewer, Planner, Coder), so a run allows about 2 fix attempts within the brief's 12-message limit. `TEAM_MODE=rules` allows more attempts within the same limit.
- Results depend on the model. gpt-4.1 passed every live case above; gpt-4o is not recommended.
