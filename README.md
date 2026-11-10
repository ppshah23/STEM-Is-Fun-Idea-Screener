# AI Idea Screener — Curriculum Pipeline Scaffold

An AI-assisted curriculum pipeline for STEM is FUN that evaluates raw project
ideas for feasibility, then drafts a classroom-ready lesson plan for those
that qualify, subject to human review before any course is finalized.

Basic framework for the STEM is FUN curriculum tool: deterministic software
owns the pipeline, Claude is called only at the judgment-heavy steps, human
review gates the output before anything renders.

See `AI_Command_Center.pptx` in this folder for the architectural pitch this
scaffold implements.

## Setup

```
pip install -r requirements.txt
```

Requires Claude API credentials — either set `ANTHROPIC_API_KEY`, or run
`ant auth login` if you have the Anthropic CLI.

## Directory structure

```
AI Command Center/
├── app.py                  # Streamlit-style entry point for the idea intake UI
├── requirements.txt
├── AI_Command_Center.pptx  # architectural pitch this scaffold implements
├── data/
│   ├── assets/
│   ├── courses/            # course JSON, authored once an idea clears intake
│   │   └── arduino-digital-io.json
│   └── personas/           # student/instructor persona JSON
│       └── middle-school-beginner.json
├── output/
│   ├── executions/         # execution records from pipeline.executor (generated, gitignored)
│   ├── ideas/              # feasibility verdicts from pipeline.intake (generated, gitignored)
│   ├── levels/             # level classifications from pipeline.level_matrix (generated, gitignored)
│   ├── reviews/            # curriculum reviews (generated, gitignored)
│   ├── roadmaps/           # day-by-day roadmap previews from pipeline.roadmap (generated, gitignored)
│   ├── drafts/             # orchestrator run output, pending review
│   └── approved/           # drafts a human has approved
├── config/
│   └── chains/             # configurable handoffs -- rewire skills without code
├── docs/
│   ├── SKILL_INVENTORY.md  # generated from pipeline/registry.py
│   └── ARCHITECTURE_FINDINGS.md  # incompatible contracts, prereqs, open questions
├── pipeline/
│   ├── agent.py            # the one function that calls Claude (run_skill)
│   ├── contracts.py        # input/output contracts per skill (JSON Schema)
│   ├── errors.py           # failure taxonomy; one stable code per failure
│   ├── executor.py         # run a skill under contract, always log it
│   ├── handlers.py         # uniform handler per registered skill
│   ├── handoff.py          # load, check and run a chain config
│   ├── intake.py           # feasibility gate
│   ├── io.py                # deterministic load/save/export
│   ├── level_matrix.py     # grade/skill level classification
│   ├── orchestrator.py     # the fixed pipeline: analyze -> ... -> save draft
│   ├── redaction.py        # mask secrets/PII before anything is logged
│   ├── registry.py         # the skill inventory, as code
│   ├── roadmap.py          # day-by-day roadmap preview
│   ├── runlog.py           # execution records
│   ├── schemas.py          # Pydantic schemas for pipeline step output
│   ├── scoring.py
│   ├── skillctl.py         # CLI for the registry, executor and chains
│   ├── skills.py
│   └── steps.py            # one function per agentic step
├── skills/                 # expert playbooks (Markdown) loaded as system-prompt context
│   ├── curriculum-analysis.md
│   ├── curriculum-evaluation.md
│   ├── curriculum-interview.md
│   ├── curriculum-review.md
│   ├── curriculum-roadmap.md
│   ├── grade-level-adaptation.md
│   ├── idea-feasibility.md
│   ├── idea-level-classification.md
│   ├── instructor-pedagogy.md
│   ├── lesson-planning.md
│   ├── slide-storytelling.md
│   └── worksheet-generation.md
├── tests/
│   └── test_level_matrix.py
└── web/                    # Next.js frontend for the Idea Screener
    ├── app/
    │   ├── globals.css
    │   ├── layout.tsx
    │   └── page.tsx
    └── public/
```

## Layout

- `skills/` — expert playbooks (Markdown) that get loaded as system-prompt
  context for each agentic step.
- `data/courses/`, `data/personas/` — input JSON files for a course and a
  student/instructor persona, authored once an idea clears the feasibility
  gate below.
- `pipeline/agent.py` — the one function that calls Claude (`run_skill`).
- `pipeline/intake.py` — the feasibility gate: takes a free-form idea from a
  prompter and screens it (grade fit, materials, instructor capability, AI
  assistance value, scope, safety, pedagogy) before anyone authors a course
  JSON. **Stops for human review** — it never proceeds into the main
  pipeline on its own.
- `pipeline/roadmap.py` — a rough day-by-day curriculum preview drafted
  straight from a prompter's idea (optionally informed by intake's
  feasibility notes), so the prompter can see roughly how long it'd run and
  how each session would unfold *before* anyone authors a full course JSON.
  Saved as both structured JSON and a rendered, human-readable `.md` file.
  **Stops for human review**, same as intake.
- `pipeline/steps.py` — one function per agentic step, each wired to its skill.
- `pipeline/io.py` — deterministic load/save/export functions. `export_pptx`
  and `export_worksheet` are stubs — wire up `python-pptx` / `python-docx`
  rendering there.
- `pipeline/orchestrator.py` — the fixed pipeline: analyze -> adapt -> plan ->
  outline -> evaluate -> save draft -> **stop for human review**.
- `output/ideas/` — feasibility verdicts from `pipeline.intake`, pending review.
- `output/roadmaps/` — day-by-day roadmaps (JSON + rendered `.md`) from
  `pipeline.roadmap`, pending review.
- `output/drafts/` — where an orchestrator run's output lands, pending review.
- `output/approved/` — where a draft moves once a human approves it
  (`pipeline.io.approve_draft`); a separate render step should pick up from
  here.

## Running

Screen a raw idea before authoring a course:

```
python -m pipeline.intake "<idea text>"
```

Draft a rough day-by-day roadmap preview for a raw idea (before authoring a
full course):

```
python -m pipeline.roadmap "<idea text>"
```

Run the main pipeline once a course/persona JSON exists:

```
python -m pipeline.orchestrator <course_id> <persona_id>
```

`orchestrator` will fail until you've added a course JSON and a persona JSON
for it to load.

## Skill layer: registry, contracts, run log, handoffs

The skills above are registered, contract-checked, versioned and logged, and
can be wired into each other by configuration. Everything here works offline —
set `MOCK_MODE=1` and no API key is needed.

```bash
# What exists, and whether it can be relied on
python -m pipeline.skillctl inventory
python -m pipeline.skillctl show idea.feasibility --contracts

# Run one skill on its own
python -m pipeline.skillctl run idea.feasibility --set idea_text="a self-watering planter"

# Configured handoffs
python -m pipeline.skillctl chains
python -m pipeline.skillctl validate-chain screen-then-roadmap
python -m pipeline.skillctl run-chain screen-then-roadmap --set idea_text="a self-watering planter"

# What ran, how long it took, what broke
python -m pipeline.skillctl executions --limit 10 --verbose

# Each step's output for the most recent chain run (--refs for paths only)
python -m pipeline.skillctl outputs
```

One command that does all of the above and prints every output:

```bash
python -m pipeline.demo                 # Idea Screener, offline, no API key
python -m pipeline.demo --refs          # output paths instead of payloads
python -m pipeline.demo --architect     # also walk S1 -> S2 -> S3, pausing at each gate
```

`--architect` writes project and run state into the `curriculum_developer_tool_v2`
checkout (both `content/projects/` and `runs/` are gitignored there) and never
approves a stage for you: it prints the stage output and waits. With a
non-interactive stdin it stops at the gate rather than advancing.

**Inventory.** Every Idea Screener and Curriculum Architect skill is registered
in `pipeline/registry.py` and marked **Ready**, **Needs clarification**, or
**Future** — 9 / 9 / 11 at the time of writing. The Future column includes the
seven deferred stages from v2's own
`docs/architecture/SKILL_REGISTRY_V0.md` (T-BOM, T-INV, T-CODE, T-SCH, T-CAD,
S-EVAL, S-REV), which no code in either repo discovers. The inventory is code, not a
document, so it cannot drift from what runs;
[docs/SKILL_INVENTORY.md](docs/SKILL_INVENTORY.md) is generated from it with
`skillctl inventory --markdown --out docs/SKILL_INVENTORY.md`.

Only Ready skills execute. A skill marked Needs clarification has no
enforceable output contract — almost always because its step calls
`run_skill` without an `output_schema` — so the executor refuses it rather
than running it unvalidated.

**Contracts.** `pipeline/contracts.py` declares an input *and* output contract
per ready skill, as JSON Schema. These are the *skill* boundary, not the model
boundary: `schemas.py` describes what Claude is constrained to return, while a
skill's output is that plus whatever `scoring.py` / `level_matrix.py` add.
Inputs are validated before the model call, output after.

**Versions.** Each ready skill carries a semver; the Architect stages read
theirs live from the v2 checkout's `skill.yaml`. Because a skill's behaviour is
its playbook *plus* its contracts, each also computes a **fingerprint** over
the playbook text and both schemas — so editing `skills/idea-feasibility.md`
without bumping a version is still visible in the log.

**Failure behaviour.** `pipeline/errors.py` gives every failure one class and
one stable `code`: `input_contract_violation`, `output_contract_violation`,
`skill_not_ready`, `skill_unavailable`, `prerequisite_missing`,
`skill_execution_error`. Codes are a contract; messages are for humans.

**Run log.** Every attempt — success, failure, or skip — writes a record to
`output/executions/<execution_id>.json` and appends to `index.jsonl`, carrying
the execution id, skill id/version/fingerprint, status, start/end/duration,
the error code and detail, and *references* to the input, the output, and any
deliverable the run produced. Payloads are not inlined; the saved debugging
copies are redacted (`pipeline/redaction.py` masks API keys, emails and phone
numbers), while the deliverables under `output/ideas/`, `output/roadmaps/` and
friends are written exactly as before.

The existing entry points (`pipeline.intake`, `pipeline.roadmap`, `app.py`)
now run through the executor, so real use is logged. Their signatures and
their output files are unchanged.

**Handoffs.** `config/chains/*.json` wire skills together without fixing an
order in code. A step says where each input comes from — `$chain.<key>`,
`$steps.<id>.output`, `$steps.<id>.output.a.b`, or a literal:

```json
{ "id": "roadmap", "skill": "curriculum.roadmap",
  "inputs": { "idea_text": "$chain.idea_text",
              "feasibility_notes": "$steps.screen.output" },
  "when": [{ "ref": "$steps.screen.output.verdict", "not_in": ["not_feasible"] }] }
```

Two chains ship, both Idea Screener only, so they run offline and need no
v2 checkout:

| Chain | Steps | Shows |
|---|---|---|
| `screen-then-roadmap` | `idea.feasibility` → `curriculum.roadmap` | the two-skill handoff |
| `classify-screen-roadmap` | `idea.level_classification` → `idea.feasibility` → `curriculum.roadmap` | the same skills rewired, no code change |

`validate-chain` resolves every reference against both skills' contracts
*before* anything runs and reports all problems at once — an input the consumer
doesn't accept, a field the producer doesn't promise, a reference to a later
step, a required input nobody wires, a version mismatch, or a skill that isn't
Ready. That is what "rewireable where contracts permit" means in practice: a
permitted rewire loads, an impermissible one fails for free.

Human approval gates are never automated — there is no approval skill and no
`approve` verb in the handoff vocabulary. No shipped chain wires a hard-gated
skill either, and a test fails if one ever does, so driving the Architect's
gated stages stays a deliberate decision (findings §3.3). The `architect.*`
skills remain registered and runnable on their own; they are just not chained.

**Known gaps.** Incompatible contracts, missing prerequisites and open
architecture questions are recorded in
[docs/ARCHITECTURE_FINDINGS.md](docs/ARCHITECTURE_FINDINGS.md) — including the
six Idea Screener skills still blocked on an output schema, the two places
instructor pedagogy is modelled twice, and which toolchain should own lesson
sequencing.

## Next steps

1. Write real content into each file under `skills/`.
2. Add a first course + persona under `data/`.
3. Decide on and add Pydantic schemas for `run_skill`'s output per step, so
   each step's JSON is validated instead of loosely parsed.
4. Wire up `export_pptx` / `export_worksheet` in `pipeline/io.py`.

## Evaluation: rubrics, a runner, and results a Reviewer Agent can read

Contracts say an output is *shaped* right. They cannot say it is any good.
`pipeline/rubrics.py` and `pipeline/evaluation.py` are the layer that can.

```
python -m pipeline.rubrics --list                        # the rubrics and what they judge
python -m pipeline.rubrics --show curriculum.roadmap     # one rubric's criteria
python -m pipeline.evaluation --list                     # the suites
python -m pipeline.evaluation --suite idea-screener-core # free: deterministic checks only
python -m pipeline.evaluation --suite idea-screener-core --live   # adds the LLM judge

# does each case satisfy the contract its skill promises? (all of them do,
# including the ones that are wrong -- which is why the rubrics exist)
python -m pipeline.evaluation --suite idea-screener-core --contract-check
```

`docs/WEEK3_DEMO.md` walks these commands in the order that makes the argument,
for showing the framework to someone else.

**Two kinds of criterion.** *Deterministic* ones are named checks over the
output -- required fields, enums, counts, cross-field agreement, duplicate
detection, placeholder text. They are local, free, exact and repeatable.
*Judged* ones are questions put to a model, for everything a checker cannot
reach: whether a justification is specific to this idea, whether a day's
activities fit the minutes claimed, whether the materials used are the
materials bought.

**Without `--live`, judged criteria are recorded as *not evaluated*, not
scored zero.** A skipped judgement and a failed one are different findings,
and MOCK_MODE would invent plausible numbers for both. `rubrics.score()`
leaves unevaluated criteria out of the weighted mean and reports how much of
the rubric's weight actually ran.

**Rubrics are config, versioned, and the version travels with every score.**
They live in `config/rubrics/` for the same reason `config/chains/` does:
what counts as a good roadmap belongs to whoever owns the curriculum, and
they must be able to change it, and see that they changed it, without a
release. A score without its ruler cannot be compared to anything.

**A rubric declares its own scale.** By default a criterion scores 0..1,
which suits criteria that mostly pass or fail. A rubric that wants graded
judgement declares anchors instead, and everything else -- the threshold, a
criterion's floor -- is then expressed on that scale:

```json
"scale": {"max": 4, "anchors": {
  "0": "missing or wrong",   "1": "major deficiencies",
  "2": "partially meets",    "3": "meets with minor issues",
  "4": "strong"}}
```

The anchors are not decoration: they are handed to the judge in place of
"score this out of four", because the difference between a 2 and a 3 is only
reproducible if someone wrote down what each one means.
`config/rubrics/grade_level.adaptation.json` is the worked example from the
Architecture Decision Board, implemented.

**Three ways a criterion can sink a case**, in rising severity. `minimum: 3`
-- this criterion must clear 3 whatever the mean says. `blocking: true` --
shorthand for full marks, for the things no amount of good prose redeems: an
output that violates its own contract, or one still carrying `[MOCK_MODE]`
text, is not a good output with one flaw. `threshold.critical_below: 1` --
rubric-wide, so a zero anywhere fails the case however it was weighted.
Together they express a rule like the worked example's *weighted >= 3.0/4
AND objective preservation >= 3 AND no critical failure.*

**A check that cannot run fails the suite at load.** A criterion whose `args`
name the wrong key does not crash -- the check reads nothing, finds nothing
wrong, and reports full marks, which is the worst bug this framework can
have. `evaluation.check_errors()` validates every deterministic criterion's
args against what its check needs before any case is scored.

**Cases are real saved runs by default.** `config/eval_suites/` points at
files in `output/ideas/` and `output/roadmaps/`, so the suite evaluates
artifacts that actually happened rather than ones written to pass. A case can
also carry `"expect": "fail"` -- a deliberately flawed output where the
failure *is* the assertion. If the rubric passes it, the rubric is what is
broken, and the run says so. `config/eval_cases/` holds the hand-authored
ones, each listing its planted defects and which criterion should catch each.

**Results** go to `output/evaluations/<id>/` (gitignored): `result.json` for
machines, `report.md` for people, a redacted copy of every input and output,
and one line appended to `index.jsonl`. Each case records the skill version,
the skill fingerprint, the rubric stamp, every criterion's score and
evidence, and a `findings` list of what to fix. That JSON is the interface a
Reviewer Agent reads later.

## Alternate pipeline: curriculum_developer_tool_v2 bridge

`pipeline/orchestrator_v2.py` and `pipeline/v2_bridge.py` are a **second,
parallel path** into `curriculum_developer_tool_v2`'s engine (its Sp/S0-S3
pipeline: domain/progression plan -> lesson architecture -> lesson content,
each with schema-validated output and its own human-approval gate). They are
additive: `pipeline/orchestrator.py`, `steps.py`, and the original
analyze/adapt/plan/outline/evaluate chain are unchanged and still work as
before. Use whichever pipeline fits a given course.

**Setup** (one-time): requires `curriculum_developer_tool_v2` checked out as
a sibling of `STEM-Is-Fun-V2/` (i.e. both under the same parent folder), then:

```
pip install -r requirements.txt   # includes an editable install of v2's engine
```

If the two repos aren't siblings, point at v2 explicitly instead:
`CURRICULUM_V2_ROOT=/path/to/curriculum_developer_tool_v2`.

**Running without an API key** (default `fake` provider): S1 has a
seeded fixture from `create-project`, but S2/S3 need one derived first via
`seed-fixture` (no LLM call -- uses v2's own fixture-derivation logic):

```
python -m pipeline.orchestrator_v2 create-project my_fan --title "Smart Personal Fan" \
  --product-line explorer --domains arduino,electronics

python -m pipeline.orchestrator_v2 run-skill S1 --project my_fan
python -m pipeline.orchestrator_v2 approve-run --project my_fan <S1_run_id>

python -m pipeline.orchestrator_v2 seed-fixture S2 --project my_fan
python -m pipeline.orchestrator_v2 run-skill S2 --project my_fan
python -m pipeline.orchestrator_v2 approve-run --project my_fan <S2_run_id>

python -m pipeline.orchestrator_v2 seed-fixture S3 --project my_fan --lesson lesson1
python -m pipeline.orchestrator_v2 run-skill S3 --project my_fan --lesson lesson1
python -m pipeline.orchestrator_v2 approve-run --project my_fan <S3_run_id>

python -m pipeline.orchestrator_v2 list-runs --project my_fan
```

(Lesson ids come from `content/projects/<project>/lessons_index.md`, written
once S2 is approved -- `lesson1`, `lesson2`, etc.)

**Running live**, once an idea has cleared `pipeline.intake` and/or
`pipeline.roadmap`: swap `--provider openai` onto each `run-skill` call (no
`seed-fixture` step needed), and optionally seed the project straight from a
saved roadmap instead of `--title`:

```
python -m pipeline.orchestrator_v2 create-project my_fan   --from-roadmap 20260101T000000Z_smart-fan   --product-line explorer --domains arduino,electronics

python -m pipeline.orchestrator_v2 run-skill S1 --project my_fan --provider openai
python -m pipeline.orchestrator_v2 approve-run --project my_fan <S1_run_id>
python -m pipeline.orchestrator_v2 run-skill S2 --project my_fan --provider openai
python -m pipeline.orchestrator_v2 approve-run --project my_fan <S2_run_id>
python -m pipeline.orchestrator_v2 run-skill S3 --project my_fan --lesson <lesson_id> --provider openai
python -m pipeline.orchestrator_v2 approve-run --project my_fan <S3_run_id>
```

> **There is no live Claude path into the Architect.** v2's `get_llm_client`
> builds `fake` and `openai` only — it has no Anthropic client — so
> `--provider openai` needs `OPENAI_API_KEY` and v2's `openai` extra, which is
> **not** installed in this project's virtualenv. This CLI used to offer
> `--provider anthropic`; it no longer does, because every such run failed
> inside v2 with `Unknown LLM provider: anthropic`. The fix belongs in v2 and
> is specified in
> [docs/ARCHITECTURE_FINDINGS.md](docs/ARCHITECTURE_FINDINGS.md) §1.1.
>
> Until then, cross into the Architect with `--provider fake`, which replays
> fixtures and needs no key at all. Note the asymmetry: this project's own
> skills run on Claude (`pipeline/agent.py`), the Architect's do not.

Projects and runs created this way live inside the v2 checkout's own
`content/projects/` and `runs/` folders (both gitignored there), so running
this never touches this repo's `data/` or `output/`, and never touches v2's
tracked files either.

### Advancing a project without writing into v2

The paragraph above is about v2's *tracked* files. The decision on this
project is stronger than that -- the v2 checkout is read-only, tracked or not
-- which left no way to advance a stage, because the engine writes project
packs and run records under whatever root it reads its guidance from.

`pipeline/workspace.py` builds a second root here instead. v2's `content/`
and `platform/schemas/` are inputs and get copied in; `content/projects/` and
`runs/` are outputs and stay here. The copy is one-directional.

```
python -m pipeline.workspace init --project night_light   # bring a project over with its runs
python -m pipeline.workspace status                       # both roots, and what each holds

python -m pipeline.orchestrator_v2 --workspace seed-fixture S3 --project night_light --lesson lesson2
python -m pipeline.orchestrator_v2 --workspace run-skill    S3 --project night_light --lesson lesson2
python -m pipeline.orchestrator_v2 --workspace approve-run  --project night_light <run_id>
```

`--workspace` has to be given before the subcommand: it rebinds
`v2_bridge.V2_ROOT`, which otherwise freezes at import time. `--workspace-path`
points at a workspace somewhere other than `./workspace`.

A rebuild refreshes the copied guidance and leaves project packs alone, so
work done here survives it; `init --refresh` is what discards a pack and takes
the source checkout's copy again. The tree is gitignored -- it is derived from
a checkout we do not own, so it is rebuilt rather than committed.

Everything else still reads the v2 checkout by default, including the
`/api/projects` endpoint behind the web UI. Export `CURRICULUM_V2_ROOT` to
point those at the workspace too.
