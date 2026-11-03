<!-- Exported from the shared status page on 2026-10-29 (rev 15).
     The page is the version partners see; this copy keeps the content,
     and the diagrams beside it, inside the repo. -->

# Skill Layer Status Update

Oct 28, 2026 · @Prachi

All five goal bullets are met. Nine of 29 inventoried skills are contract-ready and execute independently, and a two-skill handoff runs and can be rewired by editing one JSON file. On 2 November both chains ran end to end against a live model, so the handoff claim is now demonstrated rather than asserted. One caveat still worth leading with: no Curriculum Architect stage has produced live output — all 18 of its runs replay a stored fixture.

## What was built, per goal bullet

All five bullets are met, and the Definition of Done holds: ready skills execute independently, and the two-skill handoff can be rewired by configuration. The work is 5,267 new lines plus 555 modified, all inside the STEM-Is-Fun-V2 `AI Command Center` repo. The curriculum\_developer\_tool\_v2 checkout is untouched and still clean.

| Goal bullet | What shipped | Status |
| --- | --- | --- |
| Inventory skills and mark Ready / Needs clarification / Future | `pipeline/registry.py` declares all 29 skills with readiness, scope, approval gate and per-skill blockers; `docs/SKILL_INVENTORY.md` is generated from it rather than hand-written | Met |
| Implement ready skills with input/output contracts, version identifiers, clear failure behavior | `contracts.py` (input and output JSON Schema per skill), `errors.py` (typed failures), `executor.py` (validate in, run, validate out, log), `handlers.py` (adapters over existing step functions) | Met |
| Configurable handoff mechanism; two comparable skills executing together | `handoff.py` plus two chain configs in `config/chains/`. Both chains run; the second is the same skills reordered with one step added | Met |
| Capture execution ID, skill/version, status, timing, error, references to inputs/outputs, redacted | `runlog.py` writes one record per execution plus an append-only index; `redaction.py` redacts before anything reaches disk | Met |
| Record incompatible contracts, missing prerequisites, open architecture questions | `docs/ARCHITECTURE_FINDINGS.md`, 568 lines across 24 entries | Met |

Input contracts did not exist before this work. Every step function took positional arguments and trusted them, which is why a chain could not be checked before it ran. Test coverage added alongside: 1,678 lines across five new test files, 359 tests across 15 files all passing.

## How a skill handoff works

A handoff is one line of configuration. In `config/chains/screen-then-roadmap.json`, the second step declares `"feasibility_notes": "$steps.screen.output"` — the whole result of the first skill arrives as a named input to the second. Order and wiring live in that file; no Python changes to reorder them.

![A handoff is fully checked before any skill runs](diagrams/handoff-flow.svg)

The left column is the part worth knowing: a chain is validated completely before any skill is called. A deliberately broken chain reported three distinct problems — a version that would not match, an input the receiving skill does not accept, and a reference to a step that had not run yet — with nothing executed and no model calls spent.

One rule to be aware of: each step may carry a `when` guard, and a guard that fails skips its step and halts the whole chain rather than continuing past a gap. In the first chain, the guard stops the roadmap draft when the screen returns `not_feasible`.

### Both chains, run live on 2 November

Both chains ran end to end against a live model on the same idea — a self-watering planter that texts when it's thirsty. Same two skills, same versions. The only difference in what reached `curriculum.roadmap` was a single field.

| Chain | What reached `curriculum.roadmap` | The plan it produced |
| --- | --- | --- |
| `screen-then-roadmap` | `idea_text`, `feasibility_notes` | 6 days, 75-minute sessions, 10-item shopping list |
| `classify-screen-roadmap` | `idea_text`, `feasibility_notes`, `level` | 5 days, 90-minute sessions, 19-item shopping list |

Adding `level` to the wiring changed the shape of the plan, and nothing in `pipeline/` differs between the two runs. That is the rewiring claim demonstrated on real output.

Both screens returned `needs_more_info` — 60 and 62 out of 100 — with the same three blocking issues, the sharpest being that an ESP32 generally cannot join the WPA2-Enterprise wifi most schools run. The verdict is stable even though the score is not, which is worth saying plainly: these are model calls, not deterministic functions.

## Contracted versus proven

The readiness labels answer one question — does this skill have a contract, a version and defined failure behavior? — and not a second one: has it ever produced real output? Those are independent, and the difference matters when quoting the numbers to anyone.

Of 29 inventoried skills: **9 Ready, 9 Needs clarification, 11 Future.** Of those 9 Ready, **3 have demonstrably produced output from a live model.** All three are Idea Screener skills, and all three ran on 2 November.

| Skill | Contract | Produced live model output |
| --- | --- | --- |
| `idea.feasibility` | Ready | Yes — 9 saved outputs flagged as non-mock |
| `idea.level_classification` | Ready | Yes — 9 saved outputs flagged as non-mock |
| `curriculum.roadmap` | Ready | Yes — 2 live chain runs, 2 Nov |
| `curriculum.review` | Ready | Unrecorded — 2 saved |
| `curriculum.interview_turn` | Ready | No saved output |
| `architect.create_project` | Ready | Not applicable — makes no model call |
| `architect.s1_domain_plan` | Ready | No — fixture replay only |
| `architect.s2_lesson_architecture` | Ready | No — fixture replay only |
| `architect.s3_lesson_content` | Ready | No — fixture replay only |

All 18 Curriculum Architect runs in the repo — across `my_fan`, `night_light` and `claude_smoke_test`, stages S1 through S4 — are byte-for-byte identical to a stored fixture. The `my_fan` project reads as a finished six-lesson course approved through S4; it is a hand-authored specimen the pipeline echoed back. That makes it a good golden-path test fixture and a worked example of intended output, but it is not evidence the pipeline generates that quality.

The practical consequence: "9 of 29 skills are ready" is accurate about contracts. If a reader hears "9 skills are producing curriculum," that has not been shown, so it is worth saying both numbers together.

## Unblocking the other 20

The nine Ready skills are covered above. The other twenty each carry a recorded blocker in `pipeline/registry.py`, and read together they collapse into a handful of decisions rather than twenty separate problems.

**Needs clarification** means the intent is real but what the skill takes in or hands back is undecided. Seven of the nine have no agreed output contract — a curriculum decision, not an engineering one, which is why they have sat. **Future** means a reserved name. Most are stubs, but two need no decision at all.

| Decision | Clears | Whose call |
| --- | --- | --- |
| Who owns lesson sequencing — `lesson.planning` and `architect.s2_lesson_architecture` do the same job, but only S2 has a defined output | 1 | Curriculum |
| Who owns instructor profiles — `instructor.pedagogy` and `architect.sp_pedagogy_profile` duplicate each other, and nothing loads either | 2 | Curriculum |
| Whether S0 is ever a model call, given `architect.create_project` already covers that path | 1 | Engineering |
| Where the pedagogy profile and the grading rubric come from — both are passed empty today | 2 | Curriculum |
| What good output looks like for analysis, evaluation, grade-level adaptation and worksheets | 4 | Curriculum |
| Reuse the slide definition that already exists for `curriculum.review` | 1 | Nobody — just do it |

One conversation covering the first five rows resolves six of the nine Needs clarification skills.

### Two Future items are buildable now

`architect.t_code` is the closest thing to free progress. The Arduino teaching content is complete — three finished guidance documents, all marked done in the legacy decomposition. What is missing is only the stage plumbing that would let it run.

`export.pptx` needs no model call at all. It is deterministic rendering: `Framework/Template.pptx` wired through `python-pptx` using the layout taxonomy already written in the style guide. It currently raises `NotImplementedError`.

### The rest are chained or contested

Three wait on something else: `t_inv` on `t_bom`, `s_rev` on `s_eval`, and `export.worksheet` on `worksheet.generation` having an output schema to render from.

Two are ownership questions rather than gaps. `t_bom` would propose parts, but `idea.feasibility` and `curriculum.roadmap` already find real purchasable parts by web search. And `s_eval` overlaps `curriculum.evaluation`, which is itself Needs clarification — so **quality evaluation is currently modelled twice and implemented nowhere.**

`t_cad` and `t_sch` hold only intent notes, and both of `t_cad`'s parent domains are themselves stubs. `architect.coverage_review` was deliberately deferred rather than forgotten; it is for messy inherited curricula, off the main path.

One design question is worth settling before anything is built: `s_rev` would be the only stage that rewrites an already-approved artifact, and the approval-gate model has no answer for that yet.

## Where each project stands

![Architect stage board](diagrams/architect-stage-board.svg)

S1 and S2 are course-wide; S3 and S4 run once per lesson, which is why only those two columns carry a count.

| Project | S1 | S2 | S3 | S4 | Content |
| --- | --- | --- | --- | --- | --- |
| `my_fan` — Smart Personal AC | approved | approved | 6 of 6 | 6 of 6 | Hand-written prose |
| `night_light` | approved | approved | 1 of 6 | — | Placeholder text |
| `claude_smoke_test` | approved | — | — | — | Real prose, no lessons declared |
| `demo_walkthrough` | — | — | — | — | Empty folder, no runs |

Every run listed is approved — all fourteen `my_fan` runs cleared a human gate.

`my_fan` is the complete worked example: a full six-lesson course taken through slide outlines. It is also the one to describe carefully. The stages, the ordering and the approvals are real; the prose inside was written by a person and replayed through the pipeline, which is section 2.7 in concrete form.

`night_light` shows the shape of a project without usable content — its title in `project.yaml` is literally `[MOCK_MODE] placeholder text`. And `claude_smoke_test` is what it sounds like: S1 only, no lessons, created to prove the connection worked.

## Open items

Four findings surfaced on 28 October and are now recorded in `docs/ARCHITECTURE_FINDINGS.md` at sections 1.7, 1.8, 2.7 and 3.10. All four are open questions rather than closed ones:

- **1.7** — `S4` has no output schema, so its payload is never validated, and six approved `S4` runs carry a null validation report. `Sp` has the same gap
- **1.8** — `prohibited_outputs` in each stage's `skill.yaml` is dead config: it reaches neither validation nor the prompt, so what actually stops S1 emitting slides is the closed output schema, not the stated rule
- **2.7** — every Architect run to date is a fixture replay; no stage has run against a live model
- **3.10** — readiness means contract-complete, not proven, and the labels need that definition stated where readers meet them

Section 1.8 is worth a partner's attention: a rule that looks enforced but is not is worse than no rule, because anyone reading `skill.yaml` will reasonably assume S3 cannot emit slide text.

### Recommended next step

Run `S1` once against the live provider on a throwaway project. Right now nobody knows whether the Architect's live path works at all, whether model output passes the existing `S1_domain_plan.schema.json`, or how far real output sits from the fixture — and every estimate past S3 rests on that unknown. It costs one API call.

Two caveats: it needs an OpenAI key and that package extra, and it writes into the `curriculum_developer_tool_v2` checkout, which has been kept untouched so far.

After that, in order: write the `S4` output schema against what a live run actually returns; then build the deck exporter, which is the first thing a teacher would actually receive and is currently a stub that raises `NotImplementedError`.

### Not in scope of what was built

The Architect's `S1 → S2 → S3` sequence is **not** the configurable chain mechanism. Those arrows are the engine's own prerequisite lookups and cannot be reordered by configuration. Each stage carries a hard human approval gate, and whether gated stages may be auto-chained at all is recorded as an open architecture question rather than decided unilaterally.
