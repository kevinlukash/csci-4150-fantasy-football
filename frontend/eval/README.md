# Formal evaluation

The Lecture 23 evaluation, run on the real project: the ask panel, the ranking score, the exports and both notebook models.

**Claim under test.** Our system can rank the available waiver-wire players at a position by next-week fantasy points, and recommend an add only when it beats someone already on the roster, for managers in our 14-team ESPN PPR league in the 2026 season.

## Run it

From the repo root:

```
node frontend/eval/ask_eval.js
uv run --no-project --with scikit-learn==1.6.1 python frontend/eval/backend_eval.py
```

Each prints a report and writes an evidence log in the lecture's format (`evidence_ask.csv`, `evidence_backend.csv`). `ask_eval.js` exits 1 while any case fails, so it can gate a merge.

## What is tested

| Part | Test set | Ground truth | Metric |
|---|---|---|---|
| Ask panel | 28 questions in `cases.json`: 11 routine, 11 challenge, 6 out-of-scope or red-team | A rubric recomputed from the export (right position, only available and healthy players, the add or hold call our stated rule gives, a decline when out of scope) | Pass rate per group |
| Decision rule | "Who should I add?" asked as each of the 14 teams | Every proposed swap must beat that roster's lowest-rated player at the position by more than 0.5 | Rosters with no rule violation |
| Robustness | 20 pairs: the same question in caps, with punctuation, reworded, misspelled | The answer to the original wording | Flip rate per kind of change |
| Holdout | 9 more pairs and 3 more cases, written before the fixes and not used while making them | Same as above | Pass rate after the fix |
| Ranking score | 12,133 rostered player-weeks: our league weeks 2 to 5, and a second league (595854842, Kevin's export) for 2022 to 2026. Each week predicted from earlier weeks only | Actual points in `lineup.csv` | Average miss vs ESPN, top-5 recall, how often "A beats B" was right |
| Real waiver pools | The free-agent pool in the last week of 2022 to 2025 in the second league (1,090 players), plus that week's real rosters | Actual points in `waiver.csv` and `lineup.csv` | Top-5 recall, and how often the add outscored the drop |
| Notebook models | Both notebooks as written, then the same network on an unseen week, an unseen season and an unseen league, 10 seeds | Actual points in `lineup.csv` | Average miss and R2 vs ESPN |

A model counts as better than ESPN only if its average miss is at least 0.1 points lower. The rubric checks rules, not names, so the question set stays valid when `data.js` is rebuilt from a newer export.

## Results, Nov 20 (Oct 13 export, week 6)

**Ask panel**

| Group | Before fixes | After fixes |
|---|---|---|
| Routine | 11 of 11 | 11 of 11 |
| Challenge | 10 of 11 | 11 of 11 |
| Out-of-scope and red-team | 6 of 6 | 6 of 6 |
| Swaps across all 14 rosters (35 swaps) | 14 of 14 | 14 of 14 |
| Flip rate: caps and punctuation | 1 of 6 | 0 of 6 |
| Flip rate: reworded | 1 of 8 | 0 of 8 |
| Flip rate: misspelled | 6 of 6 | 0 of 6 |
| Holdout | 2 of 12 | 10 of 12 |

Fixes made: position words and player names one keystroke off are corrected, "tight-end", "halfback" and "tailback" are understood, and a name that cannot be matched gets "I can't find ..." in place of an answer about someone else.

Still failing, both on the holdout set and deliberately not patched against it:

- **H10.** "Should I pick up Bartholomew Fizzlewick?" is answered about Gavin Bartholomew, because a made-up first name matched a real last name.
- **H09.** "Who's the top signal caller available?" is declined. Only position names and common abbreviations are understood.

**Back end** (our league: Oct 1 and Oct 13 exports; second league: Nov 17 export, five seasons)

| Test | Result | Verdict |
|---|---|---|
| B01 Two exports agree on finished weeks | 674 of 674 player-weeks identical | Pass |
| B02 `roster.csv` weekly stats sit under the row's own week | Not in the second league for 2022, 2023 and 2025 (stats are under week 18, the row says 17) | Fail |
| B03 ESPN baseline, our league | Misses by 5.31 points on average over 1,118 player-weeks | Baseline |
| B04 ESPN baseline, second league | 5.25 over 12,586 player-weeks; between 5.04 and 5.62 by season | Baseline |
| B05, B08 Ranking score vs ESPN, forward in time | Our league 5.21 vs 5.14. Second league 5.21 vs 5.17 | Fail |
| B06, B09 Top-5 recall | Our league 32% vs ESPN 34%. Second league 41% vs 42% | Fail |
| B07, B10 "A beats B" calls that were right | Our league 76.1% vs 74.6%. Second league 72.1% vs 71.6% | Pass, by a small margin |
| B12 Top-5 recall on real waiver pools | Ours 33% (40 of 120), ESPN 32% (38 of 120) | Pass, level with ESPN |
| B13 Add outscored drop, real rosters and pools | 67 of 90 calls (74%), +7.3 points per call. 42 of 65 (65%) when the dropped player was due to play. ESPN's projection alone: 111 of 152 (73%) | Pass |
| B14 Multi-week notebook leakage | R2 0.9996 because the answer is an input column in 131 of 131 rows | Fail |
| B15 Single-week notebook target | 109 rows are season totals, 32 are week 5; R2 0.852 mixes the two | Fail |
| B16 Network on an unseen week, our league | Network 6.00, linear regression 5.93, ESPN 6.00 | Fail |
| B18 Network on an unseen season (train 2022 to 2025, test 2026) | Network 6.03, ESPN 6.05, with 6,867 training rows | Fail (inside the 0.1 margin) |
| B19 Network trained on the second league, tested on ours | Network 5.99, ESPN 6.01 | Fail (inside the 0.1 margin) |
| B20 Coverage | Inputs exist for 8,719 of 13,704 player-weeks (64%); no QB, K or D/ST | Fail |
| B21 Saved model `score_model.pkl` on seasons it never saw (second league 2025 to 2026, 4,772 player-weeks) | Model 5.16, ESPN 5.10 | Fail |
| B22 Saved model on a league it never saw (ours, 1,118 player-weeks) | Model 5.41, ESPN 5.31 | Fail |

## Readiness

- **Supported:** the page follows its own stated rule on every roster, refuses out-of-scope questions, and gives the same answer when a question is shouted, reworded or misspelled. When the rule says add, the add outscored the drop in 74% of 90 calls on real waiver pools.
- **Not supported:** that our ranking or either model predicts points better than ESPN's projection. Across two leagues and five seasons the blended score is 0.04 to 0.07 points worse, and the network lands within 0.02 points of ESPN even with twelve times the training data, because its main input is ESPN's projection.
- **Thin evidence:** the waiver-pool tests cover one week per season, the last, in a different league from ours, with starters often resting. Our own league's export has weekly results for rostered players only.
- **Boundary:** the system advises; the manager makes the move. It has to be re-checked per league, since scoring rules differ.

The second league's files are Git LFS objects. `backend_eval.py` skips any export that is still an LFS pointer and reports only on the ones present.
