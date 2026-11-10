# Week 3 demo script — the evaluation framework

Six beats, about eight minutes. Beats 1–4 are free, offline, and deterministic:
they give the same answer every time, so they are safe to run live in front of
people. Beat 5 calls a model and costs money. Beat 6 is the handover to a future
Reviewer Agent.

The argument the demo makes, in one line: **we already had a gate that checks
whether output is shaped right; Week 3 adds one that checks whether it is any
good.**

## Before you start

From `AI Command Center/`, in PowerShell:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
```

The reports use `·` and `—`, which the default Windows console encoding mangles
into `?`. One line, and it is the difference between a clean screen and a
distracting one.

Two things to have open in a second window: `config/eval_cases/flawed-roadmap-soldering-lamp.json`
and `config/rubrics/curriculum.roadmap.json`.

---

## Beat 1 — What there is to run (20 seconds)

```powershell
.\.venv\Scripts\python -m pipeline.evaluation --list
```

```
idea-screener-core       v1.0.0  8 case(s), 3 expected to fail
```

**Say:** eight cases over two skills. Six are real saved runs pulled out of
`output/` — not written to pass. Three are *expected to fail*, and that is the
assertion: if a run ever passes those three, the rubric is what is broken, and
the run reports it as a broken rubric rather than a good day.

---

## Beat 2 — The gate that already existed (40 seconds)

```powershell
.\.venv\Scripts\python -m pipeline.evaluation --suite idea-screener-core --contract-check
```

```
feasibility-rc-car                 contract pass
feasibility-coffee-bean-scale      contract pass
feasibility-no-information         contract pass
feasibility-mocked-run             contract pass
roadmap-rc-car                     contract pass
roadmap-coffee-bean-scale          contract pass
roadmap-mocked-run                 contract pass
roadmap-soldering-lamp-flawed      contract pass

8/8 case(s) satisfy their output contract.
```

**Say:** every one of the eight satisfies the output contract its skill
promises, including all three we know are wrong. That is not a bug in the
contract — a JSON schema can check that `session_length_minutes` is present and
is a number. It cannot check that 45 of them is long enough to solder thirteen
joints with twenty beginners. **This slide is the reason Week 3 exists.**

---

## Beat 3 — Show the flawed case before it gets caught (1 minute)

Open `config/eval_cases/flawed-roadmap-soldering-lamp.json` on screen and scroll
it. Do this *before* running the suite, so the room judges it with their own eyes
first.

**Say:** hand-written for this suite. Schema-valid, reads fluently, no
placeholder text, real sourceable part numbers with working URLs. It would pass
any review that was skimming. It is wrong in five specific ways — the header
comment lists them, and three of the five are things no checker can see.

Ask the room to spot one. Someone usually gets the duplicate day title. Almost
nobody gets the heat-shrink that gets used at the bench and never bought.

---

## Beat 4 — The run (90 seconds)

```powershell
.\.venv\Scripts\python -m pipeline.evaluation --suite idea-screener-core
```

Top of the output:

```
- cases: 8, behaved as expected: 8
- rubric passed: 5, errored: 0
- deliberately flawed cases caught: 3
- judged criteria: skipped (no --live)
```

**Say:** a tenth of a second, no API calls, no key needed, same answer every
time. All three flawed cases caught.

Then scroll to `roadmap-soldering-lamp-flawed` and read the findings out:

```
Blocking criteria failed: day_count_matches_sessions

What to fix:
- The session count and the days agree: total_sessions says 5 but days has 4
- No day is a copy of another: 1 repeated value(s) in days: ['Make it brighter']
```

**Two points worth making here, because they are the design and not the output:**

*Blocking.* `day_count_matches_sessions` is marked blocking, so failing it fails
the case no matter how good the weighted average is. A roadmap that contradicts
itself about how many sessions it is does not get to average its way to a pass.

*Not evaluated, not zero.* Every case lists `Not evaluated:` with the four judged
criteria. Skipping the judge is recorded as *unknown*, never as *failed* — those
are different findings, and a framework that conflated them would be lying in
the cheap direction.

---

## Beat 5 — The judge (2 minutes, costs money)

```powershell
.\.venv\Scripts\python -m pipeline.evaluation --suite idea-screener-core --live
```

Eight model calls, about two minutes. **Start it talking, then keep talking** —
do not watch the spinner in silence.

What it found on the flawed case, unprompted — it was never told what was wrong:

- `activities_fit_the_minutes` — **0.0.** *"Split day 1 across at least two
  sessions… 13 first-ever solder joints plus heat-shrink, testing and cleanup
  needs roughly double 45 minutes."* It also noticed day 3 was too thin, which
  was not one of the five planted defects.
- `materials_match_the_shopping_list` — **0.0.** *"Add the lamp PCB/protoboard
  and heat-shrink tubing to the shopping list."*
- `open_questions_are_real` — **0.0.** *"Replace these with questions that would
  actually change the plan — how many soldering irons the room has for 20
  students, whether an adult helper is available."*
- `days_build_on_each_other` — **0.5**, with a merge proposed.

**The strongest thing to say here is about the good cases, not the flawed one.**
Both roadmaps we had been treating as our reference examples scored **0.5** on
`activities_fit_the_minutes`, with specific trims proposed. And the feasibility
screen for the idea text `idk` — which correctly returns *not feasible* — got
flagged for setting `safety_override: true` with a safety note that does not
justify it. That is a live inconsistency in shipped output, found by the
framework on its first real run. It is not a demo case. We did not plant it.

Every judged score carries quoted evidence from the output and an `issue`
phrased as an action. A score with no evidence is rejected by the judge
playbook (`skills/evaluation-judge.md`).

---

## Beat 5b — The 0–4 scale, if the room asked for one (2 minutes)

Only if someone raises the Architecture Decision Board's worked example, or
asks whether the framework is tied to pass/fail. Skip it otherwise.

```powershell
.\.venv\Scripts\python -m pipeline.rubrics --show grade_level.adaptation
.\.venv\Scripts\python -m pipeline.evaluation --suite curriculum-adaptation --live
```

**Say:** the scale belongs to the rubric, not the framework. This one is the
Decision Board's worked example transcribed — five criteria at 30/20/20/20/10,
anchors from 0 "missing or wrong" to 4 "strong", and its passing rule in three
parts: weighted ≥ 3.0, objective preservation ≥ 3, no critical failure.

Three adaptations of the same high-school joystick-and-servo activity for
middle school. What the judge gave them:

| criterion | deficient | hollow | strong |
|---|---|---|---|
| completeness | 0 | 4 | 4 |
| output_consistency | 0 | 4 | 4 |
| objective_preservation | 0 | 1 | 4 |
| age_appropriateness | 1 | 2 | 3 |
| hands_on_challenge | 0 | 1 | 4 |
| **weighted** | **0.2** | **2.1** | **3.8** |

**The middle column is the argument.** That adaptation has every template
section filled in with fluent, plausible content — both deterministic criteria
score 4, so 30% of the weight is banked before a model is asked. It still
fails, because the instructor derives the mapping on the board and the sketch
arrives complete and correct, so the student never maps anything and has
nothing to debug. On a pass/fail scale it scores the same as the empty one. On
this scale it lands at 2.1 — *partially meets* — which is the useful answer,
because the gap between 2 and 3 is a revision and the gap between 0 and 3 is a
rewrite.

Worth adding: the judge used 0, 1, 2, 3 and 4 across the grid. A graded scale
that only ever returns the endpoints is a pass/fail scale wearing a costume.

---

## Beat 6 — Why a Reviewer Agent can use this (1 minute)

```powershell
dir output\evaluations
```

Each run writes its own directory: `result.json`, a human-readable `report.md`,
a redacted copy of every input and output, and one appended line in
`index.jsonl` for trend reading.

Show the shape:

```
run      : evaluation_id, suite, suite_version, description, started_at,
           duration_ms, judge_ran, rubrics, totals, cases
case     : case, skill, skill_version, skill_fingerprint, rubric, source_kind,
           expect, met_expectation, reference, reviewed_by, reviewed_on, notes,
           input_ref, output_ref, verdict, judge_note, criteria, findings
criterion: id, title, kind, weight, blocking, score, evidence, issue
```

**Say:** three things in there are what make it a handover rather than a log.
Every case records the **skill version and the behaviour fingerprint**, so a
score is attributable to an exact playbook — if someone edits the prompt, the
fingerprint changes and old scores stop being comparable. Every case records the
**rubric stamp** (`curriculum.roadmap@1.0.0`), because a score without its ruler
cannot be compared to anything. And `findings` is already a list of actionable
strings, so a Reviewer Agent reads the file; it does not re-derive the judgement.

---

## If someone asks

**"How do you know the rubric isn't just tuned to these eight cases?"**
Two of the three failures are real MOCK_MODE artifacts that were sitting in
`output/` already, and the suite contains a correctly-*negative* feasibility
screen specifically so the rubric cannot be one that rewards optimism. The
honest limit: eight cases is small, and judged scores are not reproducible to
two decimal places across runs. They are evidence for a human, not a metric to
track.

**"What stops someone marking a bad output as a reference example?"**
Nothing automatic. `reviewed_by` and `reviewed_on` are claims, and they are
currently my claim on four cases. They need a second reader.

**"Does it work on the other skills?"**
Two of nine ready skills have rubrics today. Six Idea Screener skills have no
output contract at all (finding §1.2 in `docs/ARCHITECTURE_FINDINGS.md`), so
they cannot carry a `schema` criterion — and the check reports that honestly
rather than scoring them zero.

**"Can it fake a run?"**
No. `--live` refuses to start if `MOCK_MODE=1`, because a mocked judge would
invent both scores and evidence. If an individual judge call fails, that case's
`judge_note` records the exception and its scores stay `null` — check
`judge_note` before trusting a judged run.
