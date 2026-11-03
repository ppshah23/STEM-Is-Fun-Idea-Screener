# Architecture findings

What building the skill layer turned up: contracts that don't fit each other,
prerequisites nothing declares, and decisions that are genuinely open. Each
entry says what was observed, how to reproduce it, and what it blocks.

Status values: **fixed** (changed in this pass), **mitigated** (worked around
on this side; the real fix is elsewhere), **open** (recorded, not changed),
**decision needed** (needs a human call before anything can change), and
**violates ADR-xxx** (an accepted decision the code does not follow).

Scope note: `curriculum_developer_tool_v2` is **read-only** for this work, per
its own `references/LEGACY_REPO.md` convention and by explicit decision. So
every finding that lands in v2 is recorded rather than fixed, even where the
fix is small and known — §1.1 and §2.1 are both of that kind.

Readiness note: **Ready** means contract-complete and executable — a declared
input and output contract, a version identifier, and defined failure
behaviour. It does not mean the skill has been proven against a live model.
§3.10 gives that second axis per skill, and §2.7 is why the distinction
matters for the Architect half.

Companion to [SKILL_INVENTORY.md](SKILL_INVENTORY.md), which marks each skill
Ready / Needs clarification / Future.

Upstream note: §1.9, §1.10, §2.8 and §3.11 come from comparing this
implementation against `CURRICULUM_SKILLS_QUICK_REFERENCE.md` in
`jmwalke1234/curriculum_developer_tool` (dated October 30, 2026), the owner's
current overview of the nine-skill pipeline. That repository is private and
not reachable from here; the comparison is against a copy supplied on
2 November 2026.

---

## 1. Incompatible contracts

### 1.1 The bridge advertised a provider the engine doesn't have — **mitigated here; fix deferred to v2**

`pipeline/orchestrator_v2.py` offered `--provider anthropic`, and both READMEs
documented it as the live path. The v2 engine's factory accepted only `fake`
and `openai`:

```
$ python -c "from curriculum_engine.infrastructure.llm import get_llm_client; get_llm_client('anthropic','p')"
SkillRunError: Unknown LLM provider: anthropic
```

So **every live run through the bridge failed at the factory**, before any
prompt was composed. The two repos had drifted: this project's `pipeline/`
targets Claude (`pipeline/agent.py` pins `claude-opus-5`), while
`curriculum_developer_tool_v2` was built on OpenAI and switched its default to
`gpt-5.6-sol` in commit `85f4eae`. The STEM README also referenced a
`v2.AnthropicMessagesClient` that did not exist, and told you to put
`ANTHROPIC_API_KEY` in v2's `.env`, which v2 never read.

Reinforcing the diagnosis: the shared virtualenv has `anthropic` installed and
**not** `openai`, so v2's only live provider could not have run here anyway.

#### What was done here

`curriculum_developer_tool_v2` is kept untouched by decision, so the real fix
is not applied. What changed is only this repo, and only to stop advertising
something that cannot work:

- `pipeline/orchestrator_v2.py`'s `--provider` choices are now
  `fake | openai` — exactly what v2's `get_llm_client` builds. Asking for
  `anthropic` now fails in argparse with a clear message instead of dying deep
  inside v2.
- `contracts.ARCHITECT_STAGE_INPUT` declares the same two, so a chain wiring
  `provider: "anthropic"` is refused at chain-validation time.
- The usage examples and the `.env` comment in `orchestrator_v2.py`, and the
  bridge section of the README, no longer claim an Anthropic path exists.
- `tests/test_orchestrators.py` asserts both directions: every provider the
  CLI offers can actually be built, and `anthropic` is still rejected by v2 —
  that second assertion fails loudly if someone adds the client later, as a
  reminder to widen the CLI and the contract.

Net effect: crossing into the Architect works on `fake` (fixtures, no key) and
on `openai` (needs `OPENAI_API_KEY` and v2's `openai` extra, which is **not
installed** in the shared virtualenv). There is no live Claude path into the
Architect.

#### The fix, when someone owns v2

Add an `AnthropicMessagesClient` beside `openai_client.py` on the same
`LLMClient` contract, register it in `get_llm_client`, and widen this repo's
two provider lists. It was prototyped and verified working during this pass
before being reverted, so the two non-obvious parts are known:

- **System-turn hoisting.** `compose_stage_prompt` emits a `system` role
  *inside* `messages[]`, which the OpenAI Responses API accepts. The Messages
  API takes `system` as a top-level parameter and requires `messages[0]` to be
  `user`, so it has to be split out. That hoisted turn also carries every
  guidance pack for the stage and is identical across runs of it, so it wants
  a `cache_control` breakpoint, with the volatile per-run instruction left in
  the user turn.
- **Model-variable collision.** A checkout configured for OpenAI has
  `CE_MODEL_DEFAULT=gpt-5.6-sol` in `.env`. Read naively, an Anthropic client
  would post that to the Messages API and fail with a confusing 404, so it
  needs `CE_ANTHROPIC_MODEL_*` to win and the shared `CE_MODEL_*` vars to be
  honored only when they name a `claude-*` model.

Also worth doing at the same time: `LIVE_OPENAI_STAGES` and
`normalize_schema_for_openai` are both misnamed once a second provider exists
— the runnable-stage set is a property of the stage, not the vendor, and both
providers want the same strict-schema normalization.

### 1.2 Six Idea Screener skills have no output contract — **violates ADR-005**

`curriculum.analysis`, `grade_level.adaptation`, `lesson.planning`,
`slide.storytelling`, `worksheet.generation`, and `curriculum.evaluation` all
call `agent.run_skill` without an `output_schema`, so the response is
best-effort JSON-parsed and there is nothing to validate against. They are the
whole `orchestrator.py` chain (analyze → adapt → plan → outline → evaluate).

This is why they are marked **Needs clarification** rather than Ready: with no
declared output, the executor cannot validate a run and no downstream step can
safely consume one. The chain currently works by each step trusting the shape
of the last.

This is not an undecided question. `curriculum_developer_tool_v2`'s
**ADR-005 — Structured handoffs required** is *Accepted*:

> Stage outputs are structured (JSON or equivalent) plus rendered Markdown.
> Do not rely on prompt→template-only chains between stages.

A prompt→template-only chain is exactly what `orchestrator.py` is, so these
six are non-compliant with an accepted decision rather than waiting on one —
a fix to schedule, not a call to make. ADR-009 ("Skill contracts may be
YAML/JSON-first") removes the usual objection that schemas are too technical
for the authors.

`slide.storytelling` is the cheapest to fix — `schemas.RESTRUCTURED_SLIDE`
already models a slide for `curriculum.review` and could be reused directly.

### 1.3 `curriculum.roadmap` output doesn't carry the idea it came from — **fixed**

`CURRICULUM_ROADMAP` is a closed schema with no field for the originating idea
text, but `io.render_roadmap_markdown(idea_text, roadmap)` needs it to render
the "Source idea" line — which is what becomes v2's `intake.md`. Handing a
roadmap across the boundary therefore needs the idea text alongside it, not
inside it.

Fixed by declaring `idea_text` as a separate input on
`architect.create_project` and wiring both from the chain config, rather than
smuggling a private key into a closed payload.

### 1.4 The documented envelope and the implemented one disagree — **open**

`curriculum_developer_tool_v2/docs/architecture/HAND_OFFS.md` specifies the
common envelope with flat keys:

```json
{ "skill_id": "S1", "skill_version": "0.1.0", ... }
```

`platform/schemas/skill_result_envelope.schema.json` and
`infrastructure/llm/envelope.py` both implement it nested instead:

```json
{ "skill": { "id": "S1", "version": "0.1.0" }, ... }
```

The implementation is the one that runs and validates, so this is stale
documentation rather than a bug — but HAND_OFFS is the document the stage
`guidance.md` files point at ("per HAND_OFFS S1 payload"), so anyone writing a
new stage from the docs will produce the wrong shape.

More substantively: the schema declares `warnings` and `decisions_proposed`
as optional envelope arrays, and HAND_OFFS treats them as part of the
contract, but `wrap_payload_as_envelope` never populates either. So every
stage emits an envelope with no warnings and no proposed decisions.
`decisions_proposed` is the conceptually load-bearing one — it is how a stage
would surface a choice for a human to approve, which is exactly what the
approval gates are for. The field exists and nothing writes it.

### 1.5 Two skills claim instructor pedagogy — **decided by ADR-010, unimplemented**

`instructor.pedagogy` (this repo, `skills/instructor-pedagogy.md`) and
`architect.sp_pedagogy_profile` (v2 stage `Sp`) model the same thing. Neither
runs: the former has no step function and no profile store, the latter has no
payload schema and is excluded from v2's `LIVE_STAGES`. Meanwhile v2 reads
profiles from `content/instructor_pedagogy/` as static packs, and
`Direction/STEMisFUN Instructor Pedagogy Survey.docx` plus
`Direction/pedagogy_calculator/` suggest a third intended source.

Ownership *is* decided. **ADR-010 — Instructor pedagogy profile before
curriculum** is *Accepted*:

> Capture a reusable **instructor pedagogy profile** (Sp) before or beside
> course intake. Downstream stages load the approved profile **alongside** the
> course idea, product-line guidance, and domain packs.

So Sp owns instructor pedagogy, and `instructor.pedagogy` duplicates
something an accepted ADR placed in v2. Two consequences:

- `instructor.pedagogy` should be retired or explicitly re-scoped, not given a
  contract. It is a playbook nothing loads.
- Sp is what needs finishing, and the gap is narrow: a payload schema.
  HAND_OFFS.md already specifies its full field list (`profile_id`,
  `teaching_stance`, `classroom_rhythm`, `slide_preference`, `must_respect[]`,
  `must_avoid_inventing[]`, and a dozen more). The decision is made and the
  fields are written down; only the schema file and the `LIVE_STAGES` entry
  are missing.

What remains genuinely open is v2's own narrower question — whether Sp must
run before a first project or a default stub suffices
(`content/instructor_pedagogy/stem_is_fun_default/profile.yaml` is that stub
today).

### 1.6 Lesson sequencing is modelled twice — **decision needed**

`lesson.planning` (no output schema) and `architect.s2_lesson_architecture`
(schema, validation, hard approval gate, lesson-count preservation against S1)
both turn a course into ordered lessons. S2 is the stronger implementation by
a distance. If `lesson.planning` is meant to survive, it needs a reason to
exist that S2 doesn't cover; if not, `orchestrator.py`'s chain should route to
S2 and `lesson.planning` should be retired.

### 1.7 `S4` and `Sp` are approved without their payload ever being validated — **open**

`validators.STAGE_PAYLOAD_SCHEMAS` registers `S0`–`S3`. `validate_stage_output`
checks the envelope, then:

```python
payload_schema = STAGE_PAYLOAD_SCHEMAS.get(stage_id)
if not payload_schema:
    return envelope_result
```

For `S4` and `Sp` that early return is the whole payload check. Not
theoretical: `my_fan` holds six approved `S4` runs, one per lesson, and every
one has `validation_report` null.

```
S4-361220f0 lesson1 approved valid=None    S4-a7f56bbd lesson4 approved valid=None
S4-f567724b lesson2 approved valid=None    S4-eb042cba lesson5 approved valid=None
S4-583a210f lesson3 approved valid=None    S4-a1774db6 lesson6 approved valid=None
```

A stage can therefore run, report success, and be approved by a human with a
payload nothing constrained. That is why `architect.s4_artifact_outline` is
**Future** despite having six approved runs: a stage with no output schema has
no output contract, so nothing downstream can depend on it.

§3.9 records v2's own "JSON Schema files per stage (after registry freeze)" as
still open. This entry is what leaving it open costs in practice.

### 1.8 `prohibited_outputs` is declared on every stage and enforced nowhere — **open**

Each `content/skills/*/skill.yaml` declares what its stage must not produce
(`S3`: `slide_text`, `decks`, `code`, `assessments`). Nothing reads the key:

```
$ grep -rn "prohibited" platform/src/ --include=*.py
(no matches)
```

`load_stage_definition` returns the whole YAML, but `prompt_composer` reads
only `loads` from it. So the prohibition reaches neither validation nor the
prompt: the model is never told, and the output is never checked against it.

What actually stops `S1` emitting slides is the closed output schema —
`S1_domain_plan.schema.json` has no `slides` property and
`additionalProperties: false`. Enforcement exists exactly where a schema
exists, which means `S4`, with three declared prohibitions and no schema
(§1.7), has none at all.

Worth fixing or deleting rather than leaving: a rule that looks enforced but
is not is worse than no rule, because a reader of `skill.yaml` will reasonably
assume `S3` cannot emit slide text.


### 1.9 "Curriculum Architect" names two different things — **decision needed**

Upstream, **Curriculum Architect** is Skill 1 of nine: audit concepts,
coverage and gaps against authorized references, producing master,
prior-coverage and gap matrices, with an explicit boundary of "no project
choice or course plan."

This repo uses the same name for the entire `S1`–`S4` stage engine — domain
plan through slide outline. It is the `toolchain` value on every Architect
skill in `pipeline/registry.py`, and the grouping heading in
`SKILL_INVENTORY.md`.

The name is doing opposite work in the two documents: upstream it is the
narrowest step in the pipeline, here it is the broadest grouping. The nearest
counterpart to upstream Skill 1 is `architect.coverage_review`, which is
Future and deliberately deferred — so the thing upstream calls Curriculum
Architect is the one Architect skill this repo has not built.

Nothing breaks at runtime; what breaks is a conversation. Anyone reading both
documents will believe the two names describe the same component. Either
rename the toolchain here, or state the mapping where a reader meets the
label.

### 1.10 "Feasibility" names two different gates at two different points — **open**

`idea.feasibility` screens a raw idea before anything exists. It takes
`idea_text` plus optional questionnaire answers and scores time, materials,
safety and instructor capability. It is the front door, and it is the first
model call in both chains.

Upstream **Skill 4.1 Feasibility Review** runs after Skill 4, against "the
exact Skill 4 review/audit revision," reconciling time, preparation,
resources and instructor attention for a lesson architecture that already
exists. It separates permission to plan a bench POC from classroom readiness,
and the instructor records a teaching-approach decision against it.

Both gates are legitimate and neither replaces the other, but they share a
word and sit at opposite ends of the pipeline. The live run on 2 November
scored a one-sentence idea; a reader who knows the upstream model would
reasonably expect that output to be reviewing a built architecture.

The upstream gate has no implementation here, so the second name is still
free. If both are meant to exist, they need distinguishing before the
post-architecture one is built — not after.

---

## 2. Missing prerequisites

### 2.1 v2's test suite cannot run on Windows — **open (in v2)**

`platform/tests/conftest.py` built its isolated content root with
`Path.symlink_to`, which Windows refuses without Developer Mode or an elevated
shell. Ten of v2's tests errored at setup:

```
OSError: [WinError 1314] A required privilege is not held by the client
```

So on Windows, **10 of v2's 44 tests cannot run**: 21 pass, 10 error, and the
rest are skipped collateral. This is environmental, not a code defect, but it
means a Windows contributor cannot verify v2 before pushing.

One-line fix, in v2: wrap the `symlink_to` call in `try/except OSError` and
fall back to `shutil.copytree`. The guidance packs are read-only for the
duration of a test, so a copy is an equivalent fixture. Verified during this
pass (it took v2 to 44 passing) and then reverted with the rest of the v2
changes. The alternative, if you would rather not touch v2, is to enable
Windows Developer Mode or run its suite in an elevated shell.

### 2.2 The Architect skills need a sibling checkout that nothing declares — **open**

`v2_bridge.V2_ROOT` resolves to `Path(__file__).resolve().parents[3] /
"curriculum_developer_tool_v2"` — i.e. the two repos must be siblings — and
`requirements.txt` pins `-e ../../curriculum_developer_tool_v2`. Nothing fails
early or clearly if that isn't true; you get an `ImportError` from deep in a
run.

Partly mitigated: `handlers._bridge()` now raises `SkillUnavailable` naming
the expected path and the `CURRICULUM_V2_ROOT` override, and the registry
falls back to a pinned stage version so `skillctl inventory` works without the
checkout. The structural coupling itself is unchanged — a relative editable
install is still a fragile way to depend on another repo.

### 2.3 `provider=fake` needs a fixture nothing seeds for S2/S3 — **open**

On `provider=fake`, `create-project` seeds S1's fixture but not S2's or S3's;
those must be derived from the approved upstream run first via v2's
`fixture_builder`. A `fake` S2 run without that step fails with a missing
fixture.

Exposed rather than hidden: `architect.*` takes a `seed_fixture` flag, and
`handlers._architect_stage` only honors it for `fake` on S2/S3, where it
means anything. The underlying asymmetry — S1's fixture is seeded, S2's and
S3's are not — is v2's and unchanged.

### 2.4 `v2_bridge.seed_next_fixture` has to chdir into the other repo — **open**

```python
# v2's fixture_builder calls workspace_root() with no args internally
# (it only threads `root` through to the write path, not the schema
# lookup), so it falls back to Path.cwd()-based discovery.
```

The bridge works around a v2 bug by `os.chdir`-ing into the v2 checkout for
the call. That is not thread-safe and would break under a concurrent request —
relevant because `app.py` is a FastAPI app. The real fix is in v2:
`fixture_builder` should thread `root` through to its schema lookup. Not
touched here because it is outside what this pass was asked to change.

### 2.5 `orchestrator.run` passes empty `pedagogy` and `rubric_context` — **open**

```python
run(course_id=sys.argv[1], persona_id=sys.argv[2], pedagogy={}, rubric_context={})
```

Both reach `analyze_course` and `evaluate_curriculum` as `{}`. The CLI has no
way to supply either, and no loader exists for a pedagogy profile (see 1.5) or
an evaluation rubric. Contributes to both skills being Needs clarification.

### 2.6 Export paths raise `NotImplementedError` — **open**

`io.export_pptx` and `io.export_worksheet` are stubs, so nothing downstream of
an approved draft renders. `export.pptx` and `export.worksheet` are marked
**Future** for that reason. `python-pptx` and `python-docx` are already in
`requirements.txt`, and `Framework/Template.pptx` plus
`Framework/CURRICULUM_STYLE_GUIDE.md` §2 hold the house layout taxonomy that
`schemas.RESTRUCTURED_SLIDE_LAYOUTS` already mirrors — so this is wiring, not
design.

### 2.7 No Architect stage has ever run against a live model — **open**

Every run record in the v2 checkout — 18 of them across `my_fan`,
`night_light` and `claude_smoke_test`, stages `S1` through `S4` — is
byte-for-byte identical to the project fixture it replays:

```
$ python -c "<compare each runs/*/*.json against its content/projects/*/fixtures/ source>"
all 18 runs -> fixture_replay=True
```

`my_fan` reads as a finished six-lesson course approved through `S4`. It is a
hand-authored specimen the pipeline echoed back. That makes it a good
golden-path fixture and a worked example of intended output; it is not
evidence the pipeline generates that output.

§3.11 identifies that specimen: `my_fan`'s six lessons map one-to-one onto
the upstream `EXP2_personal_fan` course, down to the order of capabilities.

So the Architect's live path is unexercised end to end. Nobody knows whether
model output passes `S1_domain_plan.schema.json`, or how far real output sits
from the fixture — and every estimate past `S3` rests on that unknown.
`LIVE_OPENAI_STAGES` admits `S1`/`S2`/`S3` only, so `S4` cannot be exercised
live at all without a change in v2.

This also reverses the obvious fix for §1.7. Writing `S4`'s schema from the
hand-authored fixtures would encode someone's intent as a contract and then
discover, on the first live run, that the model does not match it. The order
should be: run it live once, then write the schema against what comes back
plus what the fixture intended.

Cheapest resolution: one `run-skill S1 --provider openai` on a throwaway
project. It needs `OPENAI_API_KEY`, v2's `openai` extra, and a write into the
v2 checkout — which this work has kept read-only, so it is a decision rather
than a step.


### 2.8 The engine cannot represent an INTRO course — **open (in v2)**

Upstream guidance is headed "shared across INTRO / EXP / MAK / INN" and gives
INTRO its own integrated guidance across Skills 1–4.1 and 5–9, with a stated
normalization to `mode=Introductory`. v2 knows three of those four:

```
platform/schemas/stages/S0_intake.schema.json:13
  "product_line": {"enum": ["explorer", "maker", "innovator"]}

$ ls content/product_lines/
explorer.md  innovator.md  maker.md

$ grep -rni "introductory|intro" content/ platform/src/
(no matches)
```

`product_line` is a closed enum and the intake schema sets
`additionalProperties: false`, so an INTRO project is **rejected at creation**
rather than degraded: `create_project` validates the seeded S0 envelope and
raises `SkillRunError` before the project directory is usable.

The gap is wider than one enum value. Upstream INTRO rules are behavioural —
recognition and curiosity depth, protected domain exploration, no quizzes, no
mastery gate, no automatic EXP prerequisite credit, three versions connected
to a bounded student choice — and `S1` and `S2` load
`product_lines/{product_line}` to pick up exactly that kind of guidance. With
no `introductory.md` there is nowhere for those rules to live even if the
enum accepted the value.

Smallest honest fix, entirely in v2: add `introductory` to the enum and write
`content/product_lines/introductory.md`. The first half is a one-line change;
the second is a curriculum decision, not an engineering one.

---

## 3. Open architecture questions

### 3.1 Which toolchain owns the middle of the pipeline?

Both halves now model course → lessons → lesson content:

| Concern | Idea Screener | Curriculum Architect |
|---|---|---|
| Lesson sequence | `lesson.planning` (no schema) | `architect.s2_lesson_architecture` (schema + gate) |
| Lesson content | — | `architect.s3_lesson_content` (schema + gate) |
| Slides | `slide.storytelling` (no schema) | `architect.s4_artifact_outline` (Future) |
| Pedagogy | `instructor.pedagogy` (unloaded) | `architect.sp_pedagogy_profile` (no schema) |

The task said to build reusable connections **without fixing the final
order**, and that is what the chain configs do — but the overlap is a design
question the config layer cannot answer. The defensible reading of the current
code is that the Idea Screener owns everything up to a reviewed roadmap and
the Architect owns everything after, with `orchestrator.py`'s original chain
as the legacy path. That is an inference, not a decision anyone has made.

### 3.2 Should the Idea Screener's own skills have approval gates?

v2 gates every stage on a human and enforces it: `run_skill` returns
`status="pending"` and a downstream stage refuses to run without an approved
upstream. The Idea Screener's skills stop for review by *convention* — a
comment in `intake.py`, a print statement — with nothing enforcing it. The
registry records `approval_gate` for both, but it is only informational on the
Idea Screener side. If a screened idea should not reach the Architect without
a human saying so, that gate needs teeth.

### 3.3 Is a chain allowed to drive a gated stage at all?

Unresolved, and now avoided rather than answered: **no shipped chain wires a
hard-gated skill**. The chains are Idea Screener only, which keeps them
offline and free of any dependency on the v2 checkout.

A cross-toolchain chain was built and verified during this pass
(`curriculum.roadmap` → `architect.create_project` → S1, stopping at S1's
gate) and then withdrawn when the demo scope narrowed. It worked, so the
mechanism is proven; what was never settled is the policy. Running S1 and
stopping is the conservative reading, but it means such a chain can never
advance more than one stage without a human, which may be exactly right for
curriculum and may be too strict for a `fake`-provider dry run. There is no
notion of "gates are advisory in this environment."

`tests/test_handoff.py` encodes the current stance as a tripwire: a test fails
if any shipped chain wires a hard-gated skill, so re-introducing one is a
deliberate act that forces this question rather than sliding past it.

### 3.4 Where does the execution log live long term?

Records go to `output/executions/` as files, per this repo's existing
convention that `output/` is the source of truth and `db/` is a read-side
mirror. The mirror is not yet extended to executions, so there is no
`executions` table and no way to answer "what is the p95 duration of
`idea.feasibility`" in SQL. Also unresolved: nothing prunes
`output/executions/`, which grows one directory per run forever.

### 3.5 Interview turns can't be chained

`curriculum.interview_turn` is Ready and runs standalone, but it is one turn
per call and stateless by design — the caller owns the transcript and resends
it. A chain step cannot drive it to `status: "ready"` on its own. Either the
chain config needs a loop construct, or the interview stays a web-app concern
and never appears in a chain. It is currently registered but wired into no
chain.

### 3.6 Fingerprints detect playbook drift but nothing acts on it

Each ready skill fingerprints its playbook text plus both contracts, and every
execution record carries it — so editing `skills/idea-feasibility.md` without
bumping the version is *visible* after the fact. Nothing warns at run time,
and no policy says whether a playbook edit requires a version bump. The
mechanism is there; the convention isn't.

### 3.7 Two parallel orchestrators, indefinitely

`orchestrator.py` (course/persona JSON → analyze/adapt/plan/outline/evaluate)
and `orchestrator_v2.py` (the v2 bridge) are both live, and the README says
"use whichever pipeline fits a given course". Every skill in the first chain
is Needs clarification; every stage in the second is Ready or gated. Keeping
both means maintaining two sets of contracts for overlapping work. Nobody has
said the original chain is deprecated, so it isn't.

### 3.8 Seven deferred stages are planned but uninventoried until now

`curriculum_developer_tool_v2/docs/architecture/SKILL_REGISTRY_V0.md` lists a
"Deferred stages (post-prototype slice)" table that none of v2's code
discovers — no `skill.yaml`, no payload schema, no folder under
`content/skills/`. They are now registered as **Future** so the inventory
reflects the plan rather than only the stubs:

| Stage | State | Blocked on |
|---|---|---|
| `T-CODE` | **Guidance content complete** | the stage: no schema, nothing runs it |
| `T-SCH` | stub content | schema + stage |
| `T-CAD` | stub content | schema + stage; both parent domains are Phase-4 stubs |
| `T-BOM` | not started | overlaps parts-finding the Idea Screener already does |
| `T-INV` | not started | T-BOM, plus an inventory source of truth |
| `S-EVAL` | not started | overlaps `curriculum.evaluation` |
| `S-REV` | not started | S-EVAL, and a story for revising approved artifacts |

`T-CODE` is the notable one: `LEGACY_SKILL_DECOMPOSITION.md` marks legacy
CodeA/B/C as **done**, landed as `architect.md`, `author.md` and
`teaching.md` under
`content/domains/arduino/technical_branches/T-CODE/`. The expertise is
written; only the stage wrapper is missing. It is the closest Future item to
Ready in either toolchain.

ADR-011 also pins when these would load: "After S3 approval: activated T-*
branches from approved S1" — so the T-* branches are gated behind three
approvals, which is worth knowing before anyone tries to chain them.

Two of these create *new* overlaps rather than filling gaps. `T-BOM` would
propose parts under ADR-007 ("BOM proposes; human decides"), but
`idea.feasibility.suggested_parts` and `curriculum.roadmap.shopping_list`
already return real purchasable parts found by web search. ADR-007 predates
those, so it settles *that a human decides* without settling *which skill
proposes* — parts ownership is contested, not absent. `S-EVAL` would
score quality, which `curriculum.evaluation` also claims (and which is itself
Needs clarification). Both belong with the ownership question in §3.1.

### 3.9 v2's own open questions, still open

`SKILL_REGISTRY_V0.md` and `HAND_OFFS.md` end with their own unresolved
lists, and nothing since has closed them. They overlap this document's
findings, which is corroboration rather than coincidence:

| v2's question | Here |
|---|---|
| "Whether Sp is required before first project run or a default stub profile is enough" | §1.5 — pedagogy is modelled twice and runs nowhere |
| "JSON Schema files per stage (after registry freeze)" | why `Sp` and `S4` can't be Ready; S0–S3 got theirs, those two didn't |
| "Validation rules that are deterministic vs LLM-judged" | unresolved on both sides; the Idea Screener answered it per-skill (`scoring.py` and `level_matrix.py` are deterministic by design) without writing the rule down |
| "Whether S1 splits into Domain Plan + Progression Plan later" | would change `architect.s1_domain_plan`'s contract and any chain wiring it |
| "Domain extension object shape (`domain_payload`)" | no stage payload declares it; domain packs reach the model as prompt text only |
| "Naming: keep S0–S4 / Sp vs friendlier names in UI later" | registry ids (`architect.s1_domain_plan`) already carry both, so a rename is a registry change, not a protocol change |
| ADR **O-1** "Final Skill Registry stage list" | §3.8 — the seven deferred stages are explicitly not final |
| ADR **O-3** "Skill 1 coverage required for EXP2?" | why `architect.coverage_review` is Future rather than dropped |
| ADR **O-5** "Lead domain always required?" | `architect.s1_domain_plan`'s contract treats `lead_domain` as present; if the answer changes, so does the contract |

The first four are decisions someone has to make. They are recorded here
because a contract cannot be written for `Sp` or `S4`, and `S1`'s contract
cannot be considered stable, until they are.

### 3.10 Readiness measures contracts, not proven behaviour

**Ready** in [SKILL_INVENTORY.md](SKILL_INVENTORY.md) answers one question:
does this skill have a declared input and output contract, a version
identifier, defined failure behaviour, and can it be invoked? It does not
answer a second one: has it ever produced real output? Those are independent,
and nothing a reader currently lands on says so.

Measured across the nine Ready skills:

| Skill | Produced live model output |
|---|---|
| `idea.feasibility` | yes — 9 saved outputs flagged non-mock |
| `idea.level_classification` | yes — 9 saved outputs flagged non-mock |
| `curriculum.roadmap` | unrecorded — 12 saved, no provenance flag |
| `curriculum.review` | unrecorded — 2 saved |
| `curriculum.interview_turn` | no saved output |
| `architect.create_project` | n/a — makes no model call |
| `architect.s1_domain_plan` | no — fixture replay only (§2.7) |
| `architect.s2_lesson_architecture` | no — fixture replay only (§2.7) |
| `architect.s3_lesson_content` | no — fixture replay only (§2.7) |

So of 29 skills, 9 are contract-ready and **2 are demonstrably proven against
a live model**. Both are Idea Screener skills.

Neither number is wrong, and "9 of 29 are ready" is accurate about contracts.
The risk is only that a reader hears "9 skills are producing curriculum,"
which has not been shown.

Two things would close this, and both are someone's call rather than an
obvious fix:

1. State the definition of **Ready** in the inventory output and in
   `SKILL_INVENTORY.md`, where a reader meets the label.
2. Decide whether the inventory should carry a second axis — contracted
   versus proven — or whether provenance belongs only here. A second axis
   needs a durable source: `mock` is recorded per payload for the Idea
   Screener but `curriculum.roadmap`'s closed output contract has no such
   field, which is why two of the five read "unrecorded" above.

### 3.11 Five upstream stages have no counterpart, and the pre-POC milestone is unmodelled

Mapping this repo's Architect stages onto the upstream nine-skill pipeline,
the spine matches and the hardware-reality half is absent:

| Upstream | Here | |
|---|---|---|
| 1 Curriculum Architect (audit) | `architect.coverage_review` (Future) | partial, see §1.9 |
| 2 Curriculum Planner | `S1` domain plan | partial |
| 3 System Concept Generator | — | absent |
| 4 Lesson Builder | `S2` lesson architecture | matches |
| 4.1 Feasibility Review | — | absent, see §1.10 |
| 4.2 A/B BOM Review | `architect.t_bom` (Future, blocked) | absent |
| 4.3 Prototype Planner | — | absent |
| 5 Lesson Content Architect | `S3` lesson content | matches |
| 6 Slide Architect | `S4` slide outline | matches |
| 7 Slide Author | — | absent |
| 8 Slide Builder | — | absent |
| 9 PowerPoint Builder | `export.pptx` | stub, see §2.6 |
| CodeA / CodeB / CodeC | `architect.t_code` (Future) | stub |

Two things follow, and both are decisions rather than defects.

**The deck path is four upstream stages, not one.** `S4` produces a slide
outline and the next thing this repo offers is `export.pptx`, which raises
`NotImplementedError`. Upstream puts three reviewed stages between those two:
Slide Author writes the text and media specification, Slide Builder specifies
how the deck is assembled, and only then does PowerPoint Builder render it —
with the explicit caveat that "generation alone is not classroom acceptance."
Whether this repo collapses those three or implements them changes what
`export.pptx` is supposed to be, so §2.6 cannot be closed before this is
answered.

**The pre-POC milestone has no representation in the gate model.** Upstream
is emphatic that planning, purchasing, physical assembly and classroom
release are four separate things, and 4.2 B issues a versioned pre-POC BOM
*only after explicit instructor acceptance*, carrying approver, date and open
technical gates. This repo models approval as one uniform per-stage
`approved` / `pending` flag with an `approved_by` string. That is enough to
record who cleared a stage; it cannot express "the parts list was accepted
but nothing has been bought," which is the distinction the upstream workflow
is built around.

This also bears on §3.3. The question there was whether a chain may drive a
gated stage at all. The upstream model answers it for its own pipeline —
some gates are acceptance of a purchasing decision by a named human, which
no chain should ever satisfy on someone's behalf.

Worth saying plainly: none of this invalidates what was built. `S1`/`S2`/
`S3`/`S4` line up with upstream 2/4/5/6 well enough to be recognisable. The
finding is that this repo implemented the middle of the pipeline, named it
after the front (§1.9), and has no stages at all for the half that touches
real hardware and real money.

