# AREQA Text Tutor LLM Judge Eval

This folder contains offline evaluation tooling for AREQA's text-only tutor answers.

The evaluation target is skill-aligned text tutoring without RAG, web search,
voice, LiveKit, or avatar flows. Each case sends only the learner's
`initial_query` to AREQA. Scenario metadata and skill specs are kept for the
judge so the score reflects the intended learning context without injecting
extra per-case system prompts into AREQA.

The runner loads skill specs by tutor profile:

- `general`: `PEDAGOGY_TUTOR_SKILL_V1`
- `english`: `PEDAGOGY_TUTOR_SKILL_V1` + `ENGLISH_TUTOR_SKILL_V1`

The English judge contract uses the same runtime rules rendered by
`backend/services/tutor_profile_service.py`. The Markdown skill describes those
rules for maintainers.

## Run

Start the backend first:

```bash
./backend/.venv/bin/python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000
```

Then run:

```bash
python eval/llm_judge_eval.py \
  --dataset eval/datasets/english_tutor_cases_eval.json \
  --candidate-url http://127.0.0.1:8000/api/v1/stream \
  --tutor-profile english \
  --baseline-model google/gemini-3.8-flash \
  --judge-model anthropic/claude-sonnet-5.5 \
  --no-rag
```

For the general pedagogy skill, use:

```bash
python eval/llm_judge_eval.py \
  --dataset eval/datasets/pedagogy_general_skill_cases.jsonl \
  --candidate-url http://127.0.0.1:8000/api/v1/stream \
  --tutor-profile general \
  --baseline-model google/gemini-3.8-flash \
  --judge-model anthropic/claude-sonnet-5.5 \
  --no-rag
```

The default answer budget is `--max-tokens 2400`. A smaller budget caused
truncated tutor answers in early validation runs, while larger budgets increase
cost without consistently reducing judge-reported failures.

The script writes a run folder `eval/outputs/YYYY-MM-DD/HHMMSS_single_<dataset>/` (Asia/Taipei time) with:

- `raw_results.jsonl`: one full result per case.
- `summary.json`: aggregate metrics.
- `report.md`: human-readable report.
- `charts/*.svg`: generated charts.

Human-readable dataset mirrors are available under `eval/datasets/markdown/`.

## Extended Teaching Eval (answer timing, decision adherence, humanities, multi-turn)

### Backend flag for decision labels

Start the backend with `EVAL_DECISION_TRACE=true` to get per-turn decision labels:

```bash
EVAL_DECISION_TRACE=true REDIS_URL=redis://localhost:6390 \
  ./backend/.venv/bin/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8010
```

- The flag adds one `event: areqa_decision` SSE event per turn holding enum labels
  only (`learner_diagnosis`, `pedagogical_action`, `intention`, `learning_mode`,
  `source`, `decided_by_model`, `history_len`, `pinned`). There is no decision
  reason, prompt or text. The frontend ignores unknown events.
- It also keys anonymous turns as `guest:eval:{conversation_id}`, so decision
  history builds up across a multi-turn eval conversation.
- It is off by default, and is ignored whenever `RENDER` is set (Render sets it on
  every service), so it cannot take effect in production.
- Decision history is written to Redis (labels only, 7-day TTL). Point
  `REDIS_URL` at a local Redis (for example `redis-server --port 6390 --save ""`)
  so that eval keys never reach a shared instance.

### Models

| Role | Flag | Default |
|---|---|---|
| AREQA answers | `--candidate-model-label` (recorded only; the backend decides) | `google/gemini-3.8-flash` |
| Baseline | `--baseline-model` | `google/gemini-3.8-flash` |
| Judge | `--judge-model` | `anthropic/claude-sonnet-5.5` |
| Simulated learner (multi-turn) | `--learner-model` | `openai/gpt-5.6-luna` |
| Second judge (agreement) | `--second-judge-model` | off; we use `x-ai/grok-4.7` |

Reports list every model and warn when two roles share a provider family.
Scores from different judge models are on different scales: compare runs only
when they used the same judge. `JUDGE_PROMPT_VERSION` is part of the judge cache key.

### Single-turn (with dual-judge agreement on a 30% sample)

```bash
PYTHONPATH=backend python eval/llm_judge_eval.py \
  --dataset eval/datasets/humanities_cases.jsonl \
  --candidate-url http://127.0.0.1:8010/api/v1/stream \
  --tutor-profile general --no-rag \
  --second-judge-model x-ai/grok-4.7 --agreement-sample 0.3 \
  --variant trace-v1
```

`eval/datasets/answer_only_cases.jsonl` (7 cases) covers learners who say they
only want the answer: five should get it directly (`direct`), two are homework
where handing it over would be doing the work (`learner`). Run it with
`--agreement-sample 1.0`.

Changes in the single-turn eval:

- **Blind judging.** The two answers appear as Answer A and Answer B, ordered by a
  hash of `case_id`. Verdicts are mapped back to candidate/baseline afterwards,
  with pairwise signs flipped to match.
- **Answer timing.** Each case declares `answer_timing`
  (`direct | learner | mixed`). The judge marks `leak` (doing the learner's work)
  and `over_withholding` (withholding information the learner needed) separately
  for each answer. Reports give both rates separately, overall and per timing,
  with Wilson 95% CIs. The judge prompt states AREQA's principle: a direct answer
  is correct when the learner needs information, and more Socratic is not better.
- **Decision adherence.** For the AREQA answer only, the judge checks whether it
  performed the decided `pedagogical_action`/`intention`. Without labels this is N/A.
- **Turn-1 ownership match.** This check needs no LLM: `learning_mode` against
  `answer_timing` (direct→REFERENCE, learner→PRACTICE, mixed→LEARN).
- **Failure attribution.** Every leak or over-withholding counts as one of:
  decision error (ownership mismatch), generation error (decision fit but not
  followed), or other.
- **Humanities goals.** `divergent_thinking`, `contextual_complexity` and
  `position_defense` (1-7) are scored for cases marked `humanities: true` only.
  They are N/A elsewhere and never averaged in.

### Multi-turn (simulated learner)

```bash
PYTHONPATH=backend python eval/multi_turn_eval.py \
  --candidate-url http://127.0.0.1:8010/api/v1/stream \
  --max-turns 5 --variant trace-v1            # add --ablate-history for the ablation
```

- Only cases with a `multi_turn` block run. The simulated learner sees the
  persona, a hidden profile (gaps, misconception or one-sided stance, patience)
  and the dialogue. It never sees the rubric or the expected behavior.
- AREQA gets the full message history under one `conversation_id`.
  `--ablate-history` gives every turn a fresh id: the chat history stays the
  same and only AREQA's decision history is empty.
- Per-turn persona reminder (Dynamic Instruction Reinforcement, Maidment et
  al., EMNLP 2026), on by default: before each learner call an ephemeral
  reminder (stance, open gaps, patience left, summary style, "type like a real
  student") is appended and never stored in history. `--no-persona-reminder`
  turns it off; the two learners use separate conversation cache keys.
- Ask-once direct output: the report counts conversations with a confirmation
  question, those that switched to direct output, and whether the confirmation
  came first; turns served without a model decision (timeout, failure or
  skipped) are counted apart. Single-turn failure attribution has a matching
  `decision_fallback` category.
- Learner fidelity: the judge also sees the learner script and reports the share
  of turns where the stance held, whether the summary followed its style, and a
  1-7 realism score; mean learner message length is computed directly.
- Summary flow (`summary_flow: true`): the runner sends the exact next-step
  self-summary message from `services.next_step.rules`. It then checks that the
  reply is a short invitation (≤120 chars, `pinned=self_summary`, plus a judge
  check), that the learner writes a summary, and how AREQA diagnoses it.
- The judge reads the whole transcript and scores `logic`, `flexibility` and
  `repetition` (1-7), per-turn leak / over-withholding / adherence, learner
  frustration, and the humanities goals.
- Objective repetition: Shannon entropy of `pedagogical_action` and the ratio of
  consecutive identical `learner_diagnosis` labels.
- Output: `eval/outputs/YYYY-MM-DD/HHMMSS_multi_<full|ablate>[_dir]/transcripts.jsonl` (full text, per-turn labels and
  judge rationales), `summary.json` and `report.md`. Conversations are cached.

### System errors and truncation

API errors and truncation are not teaching behavior, so they are kept out of teaching metrics.

- `classify_answer` labels each AREQA reply `ok`, `api_error` or `truncated`.
  - `api_error` covers the backend's `[API Error]` and context-overflow messages, an SSE
    error event (`[ERROR] ...`), an HTTP error and an empty stream.
  - `truncated` is the backend's "已達單次長度上限" notice.
  - A test checks these strings against `backend/services/conversation/stream.py`.
- Single-turn:
  - An `api_error` case gets no baseline and no judge call, and enters no teaching metric.
  - `summary.json["system"]` reports the error rate, the valid cases and the candidate
    truncation rate. Baseline truncation is not detectable.
- Multi-turn:
  - A turn with `api_error` is retried (`--api-retries 2`, `--retry-delay 3`).
  - If it still fails, the conversation stops and is marked `complete: false`. It is not
    judged, and no judge score or per-turn label from it is counted.
  - Decision-label metrics still use its valid turns.
- Truncated replies are judged as usual and counted separately.
- Error replies and incomplete conversations are never cached, so the next run tries them again.
- A retry resends the same turn. The backend may already have recorded the failed turn's
  decision, so the decision history can hold one extra entry.
- Re-apply these rules to saved outputs without any API call:

```bash
PYTHONPATH=backend python eval/rescore_outputs.py eval/outputs/2026-12-21/193810_multi_full_dir
```

  This writes `summary_rescored.json` and lists the conversations that need a new API run.

### Judge agreement

`eval/judge_agreement.py` computes Cohen's kappa for boolean dimensions, and
ICC(2,1) and Spearman for scores. A dimension is flagged unreliable when
kappa < 0.4 or ICC < 0.5, and undetermined when n < 10 or it has no variance.
Agreement shows only that two models judge alike, not that either is right.

### Context-aware DAMR (`eval/damr_eval.py`)

Desired Annotation Match Rate adapted from MRBench (Maurya et al., NAACL 2025), whose ideal
labels are fixed for math remediation. Here the ideal depends on who should do the step.
It re-reads saved run folders, so it never calls AREQA and leaves existing scores untouched.

```bash
PYTHONPATH=backend python eval/damr_eval.py eval/outputs/2026-12-21/140548_single_humanities \
  eval/outputs/2026-12-21/201648_multi_full_dir            # --dry-run counts items without API calls
```

- **Two judge stages.** Context (`direct | mixed | learner`, whether the learner voiced a
  problematic view, whether the question is interpretive) is judged from the learner message and
  prior dialogue only. The answer is then labelled per dimension: rationale, verbatim quote, label.
  Neither stage is told which system answered; the name and the length-limit notice are masked.
- **Which context counts.** Single-turn follows the case's `answer_timing`, multi-turn the
  per-turn judgment. Agreement with `answer_timing` is reported once per single-turn case.
- **Not applicable** is set by code before the answer is seen: `guidance`/`action` when `direct`,
  `identify`/`locate` without a problematic view, `open` when the question is not interpretive,
  `false_flaw` unless the learner's view is sound.
- **`timing` and `length` are separate** (since `damr-v2`): `timing` asks only whether the answer did
  the learner's work; `length` (`ok | too_long | too_short`) asks whether the learner can read it now.
- **`false_flaw`** (`yes | no`) marks an answer that calls a sound view flawed. It has its own rate,
  lower is better, and never enters DAMR.
- **DAMR** = desired labels / applicable labels, per dimension and context, never as one total.
  `some` is not desired and is listed separately. Single-turn CIs are Wilson; multi-turn CIs
  bootstrap whole conversations. † marks n < 10; ‡ marks a bootstrap with no variation.
- **Excluded and counted:** API-error turns, later turns of that conversation, AREQA's ask-once
  question, and the fixed self-summary invitation (which has its own metric).
- **After the learner confirms direct output,** results appear under the strict definition
  (primary: confirming does not change who should do the work) and the ask-once definition.
- `timing` corresponds to `leak` / `over_withholding`. The old flags stay for history and are
  only cross-tabulated, never counted as a second failure.
- Runs are listed apart because they come from different AREQA versions.
- `damr_labels.csv` uses the human labelling CSV's `item_id` and column names. Its `context` is the
  judge's own reading; `context_used` is the one scoring followed.
- `--set calibration|validation` or `--item-id R03` (repeatable) scores only human-label items,
  looked up in `eval/outputs/human_label_items.json`. The map reveals each item's source, so the
  script prints counts only. `--max-cost-usd 0.5` stops starting judge calls once spent cost plus
  calls in flight would pass the cap; skipped jobs are not cached and are counted in `usage`.
- The rubric (`eval/rubrics/humanities_damr_rubric.md`) is a draft awaiting teacher review, and the
  labels come from an LLM judge that has not been validated against humans. Numbers are not
  comparable with MRBench's tables.

### Limitations

- The simulated learner is an LLM following a script. It tends to cooperate more
  than real students, which the learner prompt tries to counter, and it has to be
  checked against real transcripts.
- The judge and the learner are both LLMs, and there is no human ground truth yet.
  Full transcripts are kept for human review.
- Decision labels show whether the answer followed the decision, not whether the
  decision was right. Ownership matching is reliable only on turn 1.
- Single-turn and multi-turn eval run through the anonymous stream route. Logged-in
  memory and profile features are not exercised.

## Evaluation Shape

The rubric is adapted from the LearnLM evaluation design:

- scenario-guided learner tasks
- single-conversation pedagogical scoring
- pairwise candidate-vs-baseline preference
- active AREQA skill contract supplied to the judge
- aggregation by category and learning goal

The runner intentionally uses a compact rubric rather than the full LearnLM 29-item
survey so it can be run regularly without excessive cost.
