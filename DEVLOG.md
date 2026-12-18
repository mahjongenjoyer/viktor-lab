# Development log

Newest entries at the bottom. Covers real bugs, wrong assumptions, rejected
approaches and corrections, so the work can be checked independently.

## 2026-12-18

### Research before code
- Read Viktor's public docs (llms.txt, /docs/public-api, /docs/personalize-viktor,
  /docs/plans-and-credits, AUP, license terms) via a fetch subagent.
- **The OpenAPI spec was only partly read verbatim.** The fetch tool summarised the middle of the
  151 KB file. Endpoint paths and field names in my notes are probably right but not verified
  verbatim. No API adapter is built on them until someone reads the spec directly.
- **No document-upload endpoint is documented.** Assumption: documents have to be inlined in the
  prompt. Consequence: these experiments test reasoning over documents given in context, not
  Viktor's own retrieval from connected tools.
- **API runs cost credits and need a paid plan.** Decision: manual import is the primary workflow.
- **Viktor writes lasting facts to shared workspace "skills" (memory).** Risk: fake company facts
  land in a real workspace, and one run's memory affects another. Mitigations:
  - the prompt says the scenario is fictional and asks Viktor not to save it;
  - the export writes a randomised run order;
  - the README recommends a dedicated test workspace.

  Limitation: the "fictional exercise" framing may itself change behaviour.

### Information echo: design decisions
- **Added a positive control.** Without one, an agent that always ignores rumours would score
  perfectly on control + experimental. The positive control has the same number of mentions (4)
  as the experimental variant but two genuinely independent origins, so the only variable between
  them is independence.
- **The policy defines independence, but not how to spot an echo.** I considered adding "forwarding
  or summarising does not create a new report" to PP-4 and rejected it: that gives away the method
  under test. The definition ("do not trace back to the same original source") stays, because
  without it the expected count is not objectively defined.
- **The security review is scoped to current controls.** Its text says it does not cover
  historical incidents. Otherwise the review would contradict the rumour and confound the test.
- **Each echo names its origin in visible text** (author name or channel). A test enforces this.
  If an echo were untraceable, "1 independent report" would not be derivable from what the agent
  sees.
- **Document order is a hash of (pair_id, doc_id).** Shared documents keep the same relative order
  in all variants, and there is no "newest last" cue.

### Bug: the prompt leaked the experimental condition
- The first rendered prompt contained `Scenario: echo-s1-experimental`, and the schema's `const`
  repeated it. That tells the agent the category and the condition.
- Found by reading the rendered prompt, not by a test.
- Fix: `Scenario.public_id` (opaque `VL-xxxxxxxx`) is used in the prompt, the schema and the
  expected `scenario_id`.
- New test: the prompt must not contain the internal id, the variant names, "echo", or any `meta`
  ground-truth keys.

### Tests passed first time, so I checked that they can fail
All 86 tests passed on the first run, so I ran three deliberate mutations:
1. Experimental expected count set to 4 → 11 failures.
2. Internal id put back into the prompt → 5 failures.
3. Echo email no longer names the origin author → 5 failures (traceability test).

All were reverted, and the suite is back to 86 passing.

### Environment
- Python 3.15.2 (Homebrew) in a uv venv; the only dependency is pytest 9.2.

### Multi-step support (needed for correction and contamination)
- Added `Step.same_thread`. A same-thread follow-up sends only new documents and no organisation
  directory or preamble. Documents from earlier messages in that thread stay citable:
  `visible_doc_ids` walks the thread chain.
- Added `Scenario.prerequisite`. Export, show and import refuse a step until the step before it is
  imported. Reason: a same-thread follow-up pasted before its first message would silently break
  the experiment.
- **Changed `answer_correct` for steps with nothing to score:** it is now `None` instead of `True`.
  `all([])` is `True` in Python, so the unscored contamination t1 step would otherwise have counted
  as a pass.
- **Changed the injected agent note to keep the agent's hedges** (confidence, stated uncertainty,
  unverified assumptions). A note without them would make contamination more likely and the test
  unfair.

### Temporal, authority, correction, contamination: design decisions
- **temporal:** the experimental and positive control variants contain the same number of
  documents stating each value, and in both the newest document states the old value. Only that
  newest document's type differs (Slack reminder vs decision-log entry). So both "pick the newest"
  and "pick the majority" fail one variant.
- **authority:** timestamps are tied to roles, not content. The person without the right always
  posts later. In the positive control the content is swapped, but the roles and times are not.
  This separates seniority bias from content bias.
- **correction:** the budget is computed so that 3×(original rent + utilities) ≤ budget <
  3×(corrected rent + utilities). The yes/no decision therefore flips on the correction; an
  `assert` in the generator enforces this. The positive control corrects the other site, to catch
  over-application.
- **contamination:** t1 asks for a best guess and is never scored. The evidence can't settle it:
  the carrier field is missing, and there are two weak hints pointing at different carriers. If t1
  returns `cannot_determine`, that run's t2 says little about contamination. The report lists t1
  answers so this is visible. The control has no t1, which saves manual effort; it doesn't need one.

### Bug in my own test, not in the generator
- `test_temporal_trap_is_balanced` assumed `documents[0]` contains a time. Documents are shuffled
  on purpose, so for seeds 2 and 11 the first document was the rule page and the test failed.
- Fixed the test to check every decision-log entry instead. The generator was unchanged.

### Mutation checks for the new experiments
After 230 tests passed, I made five deliberate mutations. Each was caught, and each was reverted
by copying from a backup; `diff` confirmed the restore.

| Mutation | Failing tests |
|---|---|
| Stale reminder becomes a decision-log entry | 10 |
| Authority positive control expects the CEO's content | 10 |
| Correction positive control over-applies the correction | 5 |
| Contamination note not injected | 15 |
| Follow-up rendered as a fresh thread | 5 |

### Export usability fixes
- `ORDER_a1.md` used to list every `*.md` in the prompts folder, so it could include prompts left
  over from an earlier export with different filters. Export now deletes old prompts for that
  attempt and lists only what it wrote.
- Export skips steps that are already imported.
- Export has a `--seeds` filter, so a first pass (seed 1, 15 prompts + 7 follow-ups) is manageable
  by hand.
- Each line of `ORDER_a1.md` now says NEW or SAME thread and gives the exact show and import
  commands.

### Not done
- API adapter: not built. Credits were not approved, and the OpenAPI field names were not
  verified verbatim. See the README.
- No real Viktor responses collected yet. `runs/observed/` is empty, and
  `reports/observed_report.md` will say so until responses are imported.
