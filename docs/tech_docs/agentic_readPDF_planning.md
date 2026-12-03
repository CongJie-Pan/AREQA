想要的是一個彈性的agentic harness 系統 但平衡當前的工程實作 至少 我給系統pdf 並且要求用圖片讀 這部分系統能做得到

---

我同意這個方向。關鍵是兩件事分開來看：架構做成通用的，第一版只開一種能力。

- 架構照通用 agent 的方式設計，以後要加能力，就是加一個工具、寫一份說明，不用再拉一條新流程。
- 第一版只做一件事，而且要做紮實：給它 PDF、要求用圖片讀，系統就真的把每一頁當圖片看，看不清的地方會自己放大。

這樣你拿到了彈性，又不用一次做出一個 Claude Code。

一、通用架構：五個部件，每個都很小

┌───────────────────┬────────────────────────────────────────────────────────────────────────────────────┬──────────────────────────┐
│       部件        │                                        責任                                        │      對應 opencode       │
├───────────────────┼────────────────────────────────────────────────────────────────────────────────────┼──────────────────────────┤
│ 循環執行器        │ 模型 → 工具 → 模型，直到完成或預算用完                                             │ runner/step.ts           │
├───────────────────┼────────────────────────────────────────────────────────────────────────────────────┼──────────────────────────┤
│ 工具登記表        │ 每個工具 = schema + 後端執行函式 + 權限標籤（例如 document、compute、web）         │ tool/plugin/*            │
├───────────────────┼────────────────────────────────────────────────────────────────────────────────────┼──────────────────────────┤
│ 預算與政策        │ 步數、圖片數、時間、費用上限，以及這一輪准許哪些工具                               │ max-steps.ts、permission │
├───────────────────┼────────────────────────────────────────────────────────────────────────────────────┼──────────────────────────┤
│ 任務說明（skill） │ 某類任務的做法，例如「用圖片讀 PDF：分批看頁、參考文獻頁只讀文字、圖表太密就放大」 │ skill.ts                 │
├───────────────────┼────────────────────────────────────────────────────────────────────────────────────┼──────────────────────────┤
│ 產物暫存          │ 同一份檔案的頁面圖、裁圖、閱讀筆記，追問時可以重用                                 │ container / blob-store   │
└───────────────────┴────────────────────────────────────────────────────────────────────────────────────┴──────────────────────────┘

彈性的來源是後兩個部件。 以後要支援「讀 Excel」、「驗算統計」、「讀學習者貼的網址」，各加一個工具、一份 skill 就好，循環本身不用改。

權限分兩層：
- AREQA 的 turn_plan 決定這一輪走哪條路線、准許哪些工具。
- harness 只在准許的範圍內自己決定下一步做什麼。

這樣「搜尋由學習者決定」的原則不會被破壞：學習者沒選搜尋，web 類工具根本不會出現在模型面前。

二、第一版的能力：用圖片讀 PDF

觸發： 學習者的文字明確提到要用圖片讀（例如「用圖片讀」、「看圖」），或按下「圖文精讀」選項。

工具（全部在 AREQA 後端執行，走現有的 OpenRouter Chat Completions）：
- doc_outline()：頁數、每頁前幾行文字、哪些頁有圖（規則判斷）
- view_pages([n...])：一次看多頁，例如 4–6 頁一批，降低呼叫次數
- zoom(n, bbox)：高解析度局部裁圖
- read_text(start, end)：純文字頁（參考文獻、附錄）用這個就好

skill 指示的大致流程： 先看大綱 → 有內容的頁面分批全部看過 → 圖表太密的地方放大 → 寫出附頁碼的閱讀筆記 → 交給 AREQA 的教學回答流程。

「做得到」的驗收標準（建議寫成 eval）：
1. 拿那份 41 頁的簡報("(../../temp/test_pdf.pdf)")要求用圖片讀，日誌顯示所有內容頁都以圖片看過，頁面覆蓋率 100%。
2. 只看文字答不出來、必須看圖才答得對的題目（例如第 29 頁網路圖上的數值），正確率明顯高於現有路徑。
3. 延遲和費用有上限，而且會顯示進度。超過預算時給出部分結果並說明，不會卡住。
4. 任何一步失敗，都退回現有的 file-parser native 路徑。

三、刻意先不做的事

- 不讓它變成主對話引擎。 一般問答繼續走現有的確定性流程。harness 只在特定路線上啟動。
- 不開放任意 shell。 需要計算時，第二階段再加一個 compute 工具，先用固定的統計函式，有明確需求再考慮 OpenRouter shell。
- 不讓模型自己決定「要不要用圖片讀」。 第一版由學習者明確選擇。等 eval 證明值得，再討論要不要讓系統主動建議。

四、我認為最大的風險

1. 成本和延遲。 41 頁全部轉圖，token 量大約是只讀文字的 5–10 倍，可能要幾十秒。對策是分批看、文字頁不轉圖、顯示進度，並快取讓追問重用。
2. 模型差異。 不同模型在 OpenRouter 上處理「工具結果裡的圖片」的方式不一樣。第一個實驗就要先驗證你主要使用的模型。

下一步建議： 先在 scratchpad 做一個不動專案程式碼的實驗腳本，用上面 4 個工具跑一個有上限的循環，拿那份 41 頁的 PDF 量三件事：頁面覆蓋率、第 29 頁的題目答不答得對、延遲和費用。結果成立，再照 AGENTS.md 的流程，把這五個部件正式放進 services/agent_harness/，接上 turn_plan。

---

## Implementation Plan: Bounded Agent Harness for Visual PDF Reading

When a learner turns on **PDF圖文精讀** (PDF Visual Read) in the composer `+` menu, or explicitly writes "用圖片讀這份 PDF", every content page should actually be seen as an image, and the model should be able to zoom into dense figures. Today, `services/orchestration/answer_preparation.py` pre-selects at most 8 pages (20 in paper mode) through `pdf_visual`, so the model cannot ask for a page it was not given. The target is a small, reusable harness. It has five parts: a loop runner, a tool registry, a budget/policy, skills, and an artifact store. It runs only on an explicit learner-chosen route and produces page-cited reading notes, which the existing teaching answer pipeline consumes. The phase order is set by risk. First, prove the chosen OpenRouter models can consume images returned during a tool loop (Phase 1). Then build the model-agnostic harness core (Phase 2), add the document tools and the skill (Phase 3), wire the PDF圖文精讀 toggle and route with a fallback (Phase 4), make the learner experience match Claude's (Phase 5), and measure the result against the current path (Phase 6).

Phase 5 makes the wait and the answer feel like Claude's. Each action (outline, page batches, zooms, notes) appears live in the existing progress line, and a summary stays above the answer. Zoomed figures appear in the answer. Follow-ups reuse a per-conversation cache. The chip warns that the mode is slower. The answer states which pages were seen as images and which were not.

**Test strategy.** Every phase defines four test layers. Each layer has a different job, so none of them can stand in for another.

| Layer | What it proves | Network | Where it runs |
|---|---|---|---|
| Unit | One module's logic, using fakes and fixture PDFs | None | Default `pytest` / Vitest suites |
| Integration | Real modules wired together. Offline tests use a scripted fake model; live tests call OpenRouter | Offline: none. Live: opt-in | Offline: default suite. Live: skipped unless `RUN_AGENT_HARNESS_INTEGRATION=1`, following the `test_visual_pipeline_integration.py` convention |
| Regression | Existing behavior did not change | None | Named existing suites plus the full `npm run test:backend` |
| Smoke | One short realistic run of the phase's deliverable | Live | Manual or scripted, run once before the phase commit |

Live tests and smoke runs must not print prompts, page text, or model output, and they read keys through `python-dotenv`.

### Phase 1: Tool-Result Image Probe

#### Problem

The design assumes that a model called through OpenRouter Chat Completions can request a page, receive it as an image, and reason over it in the next step. If this fails for the main models, the loop design must change before any production code exists.

#### Assumptions

- Main models are reached through OpenRouter Chat Completions, as in `services/conversation/stream_request.py`.
- Tool messages may accept only text. The fallback pattern is: a text tool result ("page 29 attached"), followed by a `user` message containing an `image_url` part.
- If neither pattern works for a model, that model is excluded from the deep-read route. The design is not changed for it.

#### Solution

A standalone probe script runs a 3-step loop with one `view_page` tool on `temp/test_pdf.pdf`. It records, per model and per pattern, whether the model correctly answers a figure-only question about page 29. The question asks for IB → ER = 6.2: that value is absent from the page's text layer, so a correct answer proves the model read the image.

#### Implementation

> Context: The script needs a Google-style module docstring that explains the two image-return patterns and why they exist. Inline comments are needed only where provider quirks force a branch. Output is a safe summary (model, pattern, pass/fail, latency, tokens). Never print prompts, page text, or model output to shared logs. Read API keys through `python-dotenv`, never by sourcing `.env`.

- Add `backend/scripts/probe_tool_image_results.py` [new], next to the existing OpenRouter benchmark scripts. It renders pages with PyMuPDF and calls OpenRouter through the OpenAI-compatible client.
- Write the findings to `docs/tech_docs/agentic_readPDF_probe_results.md` [new].

#### Expected File Tree After Phase 1

```text
backend/scripts/
└── probe_tool_image_results.py                     [new]
docs/tech_docs/
└── agentic_readPDF_probe_results.md                [new]
tests/backend/
└── test_probe_tool_image_results.py                [new]
```

#### Work List

1. [ ] Create `backend/scripts/probe_tool_image_results.py`.
   - [ ] Add proposed `render_page_png(pdf_path, page, dpi)` and `run_probe(model, pattern)`.
   - [ ] Support both patterns: `tool_image` (image inside the tool message) and `user_followup_image`.
2. [ ] Create `docs/tech_docs/agentic_readPDF_probe_results.md` with a model × pattern result table and the selected default model.
3. [ ] Add `tests/backend/test_probe_tool_image_results.py`. Its offline unit tests cover:
   - [ ] `render_page_png()` returns a valid PNG;
   - [ ] each pattern builds the expected message shape (tool message vs. a follow-up `user` `image_url` part).

#### Test Plan

- **Unit:** `tests/backend/test_probe_tool_image_results.py` builds a 2-page PDF fixture with PyMuPDF. It asserts the PNG signature and size bounds, and the exact message layout for both patterns. It makes no network calls.
- **Integration (live, opt-in):** run the probe against each candidate model from `backend/`: `python -m scripts.probe_tool_image_results --pdf ../temp/test_pdf.pdf --models <list>`. Each model × pattern cell records pass/fail, latency, and tokens.
- **Regression:** no production code changes. Run `npm run test:backend` once to confirm the new test file does not disturb collection or imports.
- **Smoke:** one model, one pattern, one question (Act 01). It should finish in under a minute and print only the safe summary line.

#### Expected Output / Result

A results table shows at least one main model that passes the page-29 question with one of the patterns. That model becomes the default for the deep-read route.

#### Testing Script

##### Act 01: Figure-Only Question

Ask "On slide 29, what is the transition value from IB to ER?" with only `view_page` available.

Pass condition: the model calls `view_page(29)` and answers 6.2.

##### Act 02: Pattern Fallback

Run the same question with `tool_image` disabled.

Pass condition: the `user_followup_image` pattern still produces 6.2.

#### Gate to Enter the Next Phase

All of the following must hold:

- The unit tests pass: `./backend/.venv/bin/python -m pytest tests/backend/test_probe_tool_image_results.py`.
- `npm run test:backend` stays green.
- In the live integration run, at least one main model passes both Acts.

If no model passes, stop and revisit the design (for example, direct Anthropic code execution). Keep the results doc as evidence.

#### Phase Commit

`chore(agent-harness): probe tool-result image support across OpenRouter models`. Stage only the three new files. Run `git diff --cached --check` and `git diff --cached --stat`, commit, then verify with `git show --stat --oneline --summary HEAD`.

### Phase 2: Harness Core

#### Problem

There is no reusable loop in the backend. Building a one-off PDF loop would repeat the problem this plan is meant to solve: every new capability would need its own pipeline.

#### Assumptions

- The core is model-agnostic and is unit-tested with a fake chat client. It makes no network calls in tests.
- Tool permissions come from the caller (the route). The model never widens them. This preserves the "search is the learner's choice" rule: `web` tools are simply not registered for this route.

#### Solution

Add a `services/agent_harness/` package with four parts:

- **`ToolSpec`**: name, JSON schema, async executor, and a permission tag (`document`, `compute`, `web`).
- **`ToolRegistry`**: filters tools by the allowed tags.
- **`HarnessBudget`**: caps on steps, images, wall-clock deadline, and tokens.
- **`run_harness()`**: the loop. When any budget is exhausted, it makes one final call with `tool_choice="none"`, which forces a text answer from the evidence gathered so far.

The loop returns a `HarnessResult` with the final text, a step trace (tool name, args summary, duration), and a stop reason.

#### Implementation

> Context: Every public class and function needs a Google-style docstring. Document these invariants:
>
> - the loop never runs a tool outside the allowed tags;
> - budget exhaustion always ends with a text-only call;
> - tool exceptions become tool-result errors and never crash the loop.
>
> Use inline comments only for budget accounting and the forced final call. Emit structured logs through the module logger. Event names are `agent_harness.step_completed`, `agent_harness.budget_exhausted`, `agent_harness.tool_failed`, and `agent_harness.completed`. Allowed fields are `conversation_id`, step, tool name, duration_ms, and token counts. Never log content.

- `services/agent_harness/types.py` [new]: `ToolSpec`, `HarnessBudget`, `HarnessStep`, `HarnessResult`.
- `services/agent_harness/registry.py` [new]: `ToolRegistry.for_tags()` and `ToolRegistry.schemas()`.
- `services/agent_harness/loop.py` [new]: `run_harness(client, model, messages, registry, budget, conversation_id, on_progress)`.

#### Expected File Tree After Phase 2

```text
backend/services/agent_harness/
├── __init__.py                                     [new]
├── types.py                                        [new]
├── registry.py                                     [new]
└── loop.py                                         [new]
tests/backend/
├── test_agent_harness_loop.py                      [new]
├── test_agent_harness_registry.py                  [new]
├── test_agent_harness_integration.py               [new]
└── test_agent_harness_live_integration.py          [new]
```

#### Work List

1. [ ] Create `backend/services/agent_harness/types.py` with the proposed `ToolSpec`, `HarnessBudget`, `HarnessStep`, and `HarnessResult` dataclasses.
2. [ ] Create `backend/services/agent_harness/registry.py` with the proposed `ToolRegistry.register()`, `for_tags()`, and `schemas()`.
3. [ ] Create `backend/services/agent_harness/loop.py` with the proposed `run_harness()`.
   - [ ] Add the image-return pattern selected in Phase 1 as the proposed `append_tool_result()`.
   - [ ] Add the forced final call when the budget runs out, and tool-error capture.
4. [ ] Add `tests/backend/test_agent_harness_loop.py` with tests for:
   - [ ] normal completion;
   - [ ] the step-budget stop;
   - [ ] the deadline stop;
   - [ ] a disallowed tool being rejected;
   - [ ] a tool exception being surfaced to the model;
   - [ ] the log events and fields, with no content in the logs.
5. [ ] Add `tests/backend/test_agent_harness_registry.py`. It covers:
   - [ ] tag filtering;
   - [ ] duplicate tool names being rejected;
   - [ ] schema export order being stable.
6. [ ] Add `tests/backend/test_agent_harness_integration.py`, an offline integration test. It runs `run_harness()` with the real `ToolRegistry` and two async stub tools (one returns text, one returns a PNG). It asserts the full message transcript for the Phase 1 image pattern.
7. [ ] Add `tests/backend/test_agent_harness_live_integration.py`, a live test skipped unless `RUN_AGENT_HARNESS_INTEGRATION=1`. It runs one real OpenRouter loop with a deterministic `echo_number` tool and asserts the tool was called and the stop reason is `completed`.

#### Test Plan

- **Unit:**
  - `test_agent_harness_loop.py` uses a scripted fake client. It asserts the step trace, the stop reason, the messages sent on the forced final call, and the captured log events with their safe fields.
  - `test_agent_harness_registry.py` covers the registry invariants.
- **Integration:**
  - **Offline:** `test_agent_harness_integration.py` wires the real loop, the real registry, and real async executors together, including the image-return message layout.
  - **Live (opt-in):** `test_agent_harness_live_integration.py` confirms the default model completes a real tool round-trip within the budget.
- **Regression:** `npm run test:backend` and `tests/backend/test_service_import_compatibility.py`. The new package must not change any existing import surface.
- **Smoke:** with the live flag set, run the live integration test once and check that only the safe `agent_harness.*` events appear in its log output.

Commands:

```bash
./backend/.venv/bin/python -m pytest tests/backend/test_agent_harness_loop.py tests/backend/test_agent_harness_registry.py tests/backend/test_agent_harness_integration.py
RUN_AGENT_HARNESS_INTEGRATION=1 ./backend/.venv/bin/python -m pytest tests/backend/test_agent_harness_live_integration.py
npm run test:backend
```

#### Expected Output / Result

`run_harness()` completes, or stops cleanly at any budget limit, with a text result and a safe trace. No production route uses it yet.

#### Testing Script

##### Act 01: Budget Stop

The fake client requests a tool on every step, and `max_steps=2`.

Pass condition: the result has `stop_reason="max_steps"` and the final call carries `tool_choice="none"`.

##### Act 02: Permission Boundary

The fake client calls a `web`-tagged tool while only `document` is allowed.

Pass condition: the tool executor is never invoked, and the model receives an error tool result.

#### Gate to Enter the Next Phase

All of the following must pass:

- the unit and offline integration tests;
- the live integration test, once, with its result noted in the commit body;
- `npm run test:backend`, including the import-compatibility test.

Fix failures. Do not skip tests or mark them flaky.

#### Phase Commit

`feat(agent-harness): add bounded tool loop, registry and budget`. Stage only `backend/services/agent_harness/` and the four new test files. Run the standard `--check` and `--stat` review, commit, then `git show --stat --oneline --summary HEAD`.

### Phase 3: Document Tools and Visual-Read Skill

#### Problem

The harness has no tools for PDFs, and no instructions for reading a deck visually and efficiently.

#### Assumptions

- PDF bytes are already available per request in `attachment_visual_sources` (sanitized filename plus bytes).
- Page rendering reuses PyMuPDF and the PNG helpers in `PdfVisualRenderingMixin` (`_downscale_png`, `_is_valid_png`).
- Rendered pages are request-scoped in this phase. The per-conversation cache is added in Phase 5.

#### Solution

Add four `document`-tagged tools:

| Tool | Returns | Notes |
|---|---|---|
| `doc_outline()` | Page count, first lines of each page, a has-figure flag | Uses the existing `_score_pages` heuristic |
| `view_pages(pages)` | Page images | Batch of 1 to 6 pages, normal DPI |
| `zoom(page, bbox)` | Crop of one page region | Normalized 0–1 bbox, high DPI |
| `read_text(start, end)` | Plain text | For text-only pages |

A `DocumentSession` holds the open document and an image counter, so image budgets can be enforced.

The skill is a prompt module, `visual_pdf_read`. It tells the model to:

1. call the outline first;
2. view all content pages in batches;
3. use `read_text` for references and appendices;
4. zoom into dense figures;
5. finish with reading notes that cite page numbers.

> **Implementation note (2026-12-03): survey then zoom.** A first live run let the loop view the 41-page deck batch by batch. Every round re-sent all earlier images, so each step was slower than the last (3.6 s → 22 s). After 30 pages and 111k prompt tokens, the model returned empty notes.
>
> The skill now runs in two stages:
>
> 1. **Survey** (`survey_document`, a fixed workflow): every page is rendered and read in parallel batches of 6, with concurrency 4, and each call sees only its own batch.
> 2. **Agent loop:** it starts from the survey notes and is granted only `zoom` and `read_text`. Follow-ups that have cached notes skip the survey and may use `view_pages`, `zoom`, and `read_text`.
>
> `run_visual_pdf_read()` wraps both stages. Live result on the deck: 41/41 pages seen as images, IB → ER = 6.2 found after two zooms, 31.6 s, about 63k prompt tokens. The loop also gained an `empty_answer` recovery (one forced text call) and a `before_final` hook for the "writing notes" progress step.

#### Implementation

> Context: Every tool function needs a Google-style docstring that states its input bounds and failure semantics. Out-of-range pages and invalid bboxes return a tool error; they never raise. The skill module documents why reference pages are read as text: cost. Log `agent_harness.document_tool_completed` with the tool name, the page count, and image bytes as a size bucket. Never log page text.

- `services/agent_harness/tools/document.py` [new]: `DocumentSession` and `build_document_tools(session)`.
- `services/agent_harness/skills/visual_pdf_read.py` [new]: `VISUAL_PDF_READ_INSTRUCTIONS` and `build_reading_notes_request()`.

#### Expected File Tree After Phase 3

```text
backend/services/agent_harness/
├── tools/
│   ├── __init__.py                                 [new]
│   └── document.py                                 [new]
└── skills/
    ├── __init__.py                                 [new]
    └── visual_pdf_read.py                          [new]
tests/backend/
├── test_agent_harness_document_tools.py            [new]
├── test_agent_harness_visual_pdf_skill.py          [new]
├── test_agent_harness_document_integration.py      [new]
└── test_agent_harness_live_integration.py          [modified]
```

#### Work List

1. [ ] Create `backend/services/agent_harness/tools/document.py`.
   - [ ] Add the proposed `DocumentSession` (opens the bytes, tracks the images used).
   - [ ] Add the proposed `doc_outline`, `view_pages`, `zoom`, and `read_text` executors and register them via `build_document_tools()`.
2. [ ] Create `backend/services/agent_harness/skills/visual_pdf_read.py` with the instructions and the reading-notes output contract (page, observation, figure values).
3. [ ] Add `tests/backend/test_agent_harness_document_tools.py`, built on a small generated fixture PDF. Cover:
   - [ ] page bounds;
   - [ ] the batch-size limit;
   - [ ] bbox validation;
   - [ ] the image budget;
   - [ ] valid PNG output.
4. [ ] Add `tests/backend/test_agent_harness_visual_pdf_skill.py`. It covers:
   - [ ] `build_reading_notes_request()` includes the outline-first and zoom instructions;
   - [ ] the notes contract requires page citations.
5. [ ] Add `tests/backend/test_agent_harness_document_integration.py`, an offline integration test. A scripted fake client calls `doc_outline` → `view_pages([1,2])` → `zoom(2, ...)` → final notes over the fixture PDF. Assert:
   - [ ] every content page was viewed as an image;
   - [ ] the image budget is respected;
   - [ ] the notes cite pages.
6. [ ] Extend `tests/backend/test_agent_harness_live_integration.py` with an opt-in case on `temp/test_pdf.pdf`. Skip it when the file is absent. Assert:
   - [ ] page 29 is viewed or zoomed;
   - [ ] the notes contain the value 14.0.

#### Test Plan

- **Unit:**
  - `test_agent_harness_document_tools.py` generates a 3-page fixture PDF with PyMuPDF and asserts tool outputs, error results, image counts, and safe log fields.
  - `test_agent_harness_visual_pdf_skill.py` checks the skill text and the notes contract.
- **Integration:**
  - **Offline:** `test_agent_harness_document_integration.py` runs the real loop and the real document tools end to end with a scripted model.
  - **Live (opt-in):** the extended live test runs the real model on the 41-page deck.
- **Regression:** the existing PDF suites must stay green, because the tools reuse their rendering helpers:
  - `test_pdf_visual_extraction_service.py`
  - `test_paper_visual_planner_service.py`
  - `test_attachment_visual_latency.py`
  - `test_output_image_service_pdf_attachment.py`

  Then run `npm run test:backend`.
- **Smoke:** run the live deck case once and check three numbers in the `agent_harness.*` events: steps ≤ budget, images ≤ budget, and elapsed time.

Commands:

```bash
./backend/.venv/bin/python -m pytest tests/backend/test_agent_harness_document_tools.py tests/backend/test_agent_harness_visual_pdf_skill.py tests/backend/test_agent_harness_document_integration.py
./backend/.venv/bin/python -m pytest tests/backend/test_pdf_visual_extraction_service.py tests/backend/test_paper_visual_planner_service.py tests/backend/test_attachment_visual_latency.py tests/backend/test_output_image_service_pdf_attachment.py
RUN_AGENT_HARNESS_INTEGRATION=1 ./backend/.venv/bin/python -m pytest tests/backend/test_agent_harness_live_integration.py
npm run test:backend
```

#### Expected Output / Result

With the Phase 2 fake client, the harness can drive the real document tools over a fixture PDF and return page-cited notes.

#### Testing Script

##### Act 01: Zoom Crop

Call `zoom(2, [0.5, 0.2, 0.8, 0.6])` on the fixture.

Pass condition: a valid PNG comes back whose aspect ratio matches the bbox.

##### Act 02: Out-of-Range Page

Call `view_pages([99])`.

Pass condition: a tool error result comes back and no exception escapes.

#### Gate to Enter the Next Phase

All of the following must hold:

- The unit and offline integration tests pass.
- The four PDF regression suites and `npm run test:backend` pass.
- The live deck case passes once and stays within budget.

If the live case misses 14.0, tune the skill or the zoom DPI before moving on. Do not loosen the assertion.

#### Phase Commit

`feat(agent-harness): add PDF document tools and visual-read skill`. Stage only the `tools/` and `skills/` packages, the three new test files, and the Phase 3 hunk of `test_agent_harness_live_integration.py` (the deck case). Run the standard review and verification commands.

### Phase 4: PDF圖文精讀 Toggle, Route Wiring, Progress and Fallback

> **Implementation note (2026-12-03).**
>
> - **Where the stage runs.** It runs in `services/orchestration/deep_read.py` and is called from `prepare_answer()`. The notes join the system prompt as reference data, and the normal answer engine still writes the reply.
> - **Follow-up turns.** The stage reads the re-sent original PDF (the `file` part). If only text was stored, there are no PDF bytes, so it logs `deep_read.fallback reason=no_pdf_bytes` and the turn continues normally.
> - **Progress frames.** `deep_reading` frames already carry `action` and `pages` (planned for Phase 5), because the survey emits one `view` frame per batch. The frontend merges page batches into one row and shows each zoom or text read as its own row.
> - **Request flag.** `deepRead` is sent only when the toggle is on. Voice turns and Topic Finder never send it.
> - **Text trigger.** It uses explicit modality phrases (用圖片 / 以圖片 / 看圖 / 圖文精讀 / as images / visually …) plus a read verb. A negation within 12 characters before the modality cancels it.
> - **Live smoke (`test_live_deep_read_stage_builds_cited_instruction`):**
>   - Frames: outline → 7 page batches → 2 zooms.
>   - Result: 41/41 pages seen as images, and 6.2 is cited.
>   - Time: 36 s.

#### Problem

The harness exists, but no learner request reaches it, and the learner has no clear control to choose visual reading.

#### Assumptions

- **Primary trigger: a `+` menu toggle.** The learner turns on **PDF圖文精讀** in the composer `+` menu, and each request then carries `deep_read: true`. It sits next to Create Image and English Tutor, which are already mode toggles handled in `handleAddMenuClick()`.
- **Secondary trigger: a narrow text rule.** A message counts only when it contains both a reading verb (讀/看/閱讀/解讀/read) and an image modality (圖片/圖像/影像/截圖/as images/visually), and it is not negated (for example, 不用看圖).
  - The existing `_VISUAL_KEYWORDS` in `services/visual_answer/constants.py` must not be reused. It detects "put images in the answer", and a bare 圖 also matches 畫圖 or 圖書館.
- **No model decides activation.** Neither Jev nor any other classifier is used to start or suggest this mode in this plan. A Jev-based "suggest PDF圖文精讀" chip is a separate, deferred decision.
- **The toggle state is defined as follows:**
  - It is scoped to the current conversation. It stays on for follow-up questions until the learner turns it off, and it resets to off when the learner opens or switches to another conversation. This keeps a slow, costly mode from leaking into unrelated chats.
  - It is mutually exclusive with Create Image.
  - It is hidden in Topic Finder conversations, matching the existing `+` menu rule.
  - It is not wired into Live Voice in this plan.
- **The backend enforces PDF presence.** When `deep_read` is true but the turn has no PDF in `attachment_visual_sources`, the backend ignores the flag, uses the normal route, and logs `turn_plan.deep_read_ignored reason=no_pdf`. The active chip shows the hint "需搭配 PDF".
- The route is off by default behind `enable_document_deep_read`. When it is off, the backend ignores `deep_read` and the menu item is hidden. The frontend learns the server state through the existing settings/feature path; confirm which one during implementation.
- Any harness failure falls back to the current `file-parser native` plus `pdf_visual` path.

#### Solution

- **Frontend:**
  - `ChatInput` adds a `pdf-visual-read` menu item with the label "PDF圖文精讀" and the description "逐頁以圖片閱讀 PDF，可放大圖表", plus an active-mode chip with a close button.
  - The toggle lives in the chat store next to `tutorProfile`.
  - The stream client sends `deep_read`, and the Next.js `/api/chat` proxy forwards it to FastAPI.
- **Request model:** `ChatRequest` in `backend/app/routes/stream.py` accepts `deep_read: bool = False`, and `routing.py` passes it to `TurnPlanService.plan()`.
- **Routing:** `TurnPlanService.plan()` returns a new `TurnRoute.ATTACHMENT_DEEP_READ` when all of the following hold:
  - the feature flag is on;
  - the turn has a PDF;
  - either `deep_read` is true or the text rule matches.

  The reason codes are `DEEP_READ_TOGGLE` and `DEEP_READ_TEXT`.
- **Answer preparation:** for that route, `prepare_answer()` runs `run_harness()` with the document tools, the skill, and a budget from settings, instead of the `pdf_visual` preflight. The reading notes are injected as grounded context into the normal teaching answer.
- **Progress:** a new `deep_reading` progress step reports pages viewed against total pages.

#### Implementation

> Context: Update docstrings on `TurnPlanService.plan()` and `prepare_answer()` to describe the new route, the two triggers, and the fallback semantics.
>
> Document `_matches_visual_read_phrase()` with:
>
> - why it requires a verb plus a modality;
> - why `_VISUAL_KEYWORDS` is not reused.
>
> The new `ChatInput` and store code needs TSDoc that states the toggle invariants: persistent until turned off, mutually exclusive with Create Image, hidden in Topic Finder.
>
> Add an inline comment where the fallback happens that explains why: voice and chat must never stall on the harness.
>
> Log these events:
>
> - `turn_plan.deep_read_selected` (reason code `DEEP_READ_TOGGLE` or `DEEP_READ_TEXT`);
> - `turn_plan.deep_read_ignored` (reason code `no_pdf` or `flag_off`);
> - `agent_harness.deep_read_fallback` (safe reason code: `timeout`, `tool_error`, `provider_error`);
> - `agent_harness.deep_read_completed` (pages viewed, pages total, steps, elapsed_ms).

- `backend/config.py` [modified]: add `enable_document_deep_read`, `document_deep_read_model`, `document_deep_read_max_steps`, `document_deep_read_max_images`, and `document_deep_read_budget_seconds`.
- `backend/app/routes/stream.py` [modified]: add `deep_read: bool = False` to `ChatRequest`, parsed from both the JSON and form payloads.
- `backend/services/orchestration/routing.py` [modified]: pass `deep_read` into `turn_plan_service.plan()`.
- `backend/services/orchestration/turn_plan.py` [modified]: add `TurnRoute.ATTACHMENT_DEEP_READ`, a `deep_read` parameter on `plan()`, the proposed `_is_deep_read_request()`, and the proposed `_matches_visual_read_phrase()` (verb + modality, with negation).
- `frontend/src/components/ChatInput/index.tsx` [modified]:
  - add the `pdf-visual-read` item to `addMenuItems` and to `ADD_MENU_LABELS` for zh-TW, zh-CN, and en;
  - add the toggle branch in `handleAddMenuClick()`, which also turns off Create Image;
  - add the active-mode chip.
- `frontend/src/store/chat/store.ts` and `frontend/src/store/chat/types.ts` [modified]: add the proposed `pdfVisualRead` state and `setPdfVisualRead()`.
- `frontend/src/services/chat-stream/client.ts` [modified]: send `deep_read` in the request payload.
- `frontend/src/app/api/chat/route.ts` [modified]: accept `deep_read` and forward it to FastAPI.
- `backend/services/orchestration/answer_preparation.py` [modified]: add a branch in `prepare_answer()` and the proposed helper `_run_deep_read()`.
- `backend/services/orchestration/progress.py` [modified]: add `deep_reading` to `PROGRESS_STEPS`.
- `frontend/src/services/chat-stream/types.ts` and `frontend/src/components/MessageList/TurnProgress.tsx` [modified]: add the step, its label key, and counted display.

#### Expected File Tree After Phase 4

```text
backend/
├── config.py                                       [modified]
├── app/routes/stream.py                            [modified]
└── services/orchestration/
    ├── routing.py                                  [modified]
    ├── turn_plan.py                                [modified]
    ├── answer_preparation.py                       [modified]
    └── progress.py                                 [modified]
frontend/src/
├── components/ChatInput/index.tsx                  [modified]
├── store/chat/store.ts                             [modified]
├── store/chat/types.ts                             [modified]
├── services/chat-stream/client.ts                  [modified]
├── services/chat-stream/types.ts                   [modified]
├── app/api/chat/route.ts                           [modified]
└── components/MessageList/TurnProgress.tsx         [modified]
tests/backend/
├── test_turn_plan_service.py                       [modified]
├── test_stream_endpoint.py                         [modified]
├── test_turn_progress.py                           [modified]
├── test_config.py                                  [modified]
├── test_agent_harness_deep_read_route.py           [new]
└── test_agent_harness_live_integration.py          [modified]
tests/frontend/
├── components/ChatInput/index.test.tsx             [modified]
├── components/MessageList/TurnProgress.test.tsx    [modified]
├── api/chat/route.deepRead.test.ts                 [new]
└── services/chat-stream/client.deep-reading.test.ts [new]
```

The locale file holding the `progress.*` strings is also modified; confirm its path during implementation.

#### Work List

1. [ ] Modify `backend/config.py` `Settings`: add the five deep-read settings, with the flag defaulting to `False`.
2. [ ] Modify `backend/app/routes/stream.py` `ChatRequest`: add `deep_read: bool = False` and parse it from the JSON and form payloads with `_parse_bool()`.
3. [ ] Modify `backend/services/orchestration/routing.py`: pass `deep_read` into `service.turn_plan_service.plan()`.
4. [ ] Modify `backend/services/orchestration/turn_plan.py`.
   - [ ] Add `TurnRoute.ATTACHMENT_DEEP_READ` and a `deep_read: bool = False` parameter on `plan()`.
   - [ ] Add the proposed `_matches_visual_read_phrase()`: verb + modality, rejecting negated phrases. Do not import `_VISUAL_KEYWORDS`.
   - [ ] Add the proposed `_is_deep_read_request()`, which requires the flag, a PDF, and either the toggle or a text match. Check it before `ATTACHMENT_GROUNDED` in `plan()`, and log `deep_read_ignored` when the toggle is on but no PDF is present.
5. [ ] Modify `backend/services/orchestration/answer_preparation.py` `prepare_answer()`.
   - [ ] Add the proposed `_run_deep_read()`, which builds the registry for the `document` tag, runs the harness, and returns notes or `None`.
   - [ ] Skip the `pdf_visual` preflight on success. Fall back to the existing path on `None`.
6. [ ] Modify `backend/services/orchestration/progress.py`: add `deep_reading` to `PROGRESS_STEPS`.
7. [ ] Modify `frontend/src/services/chat-stream/types.ts` and `TurnProgress.tsx`, plus the locale strings: add `deep_reading` to the counted steps.
8. [ ] Modify `frontend/src/store/chat/types.ts` and `store.ts`: add the proposed `pdfVisualRead: boolean` (default `false`) and `setPdfVisualRead()`. Reset it to `false` wherever the store switches or creates a conversation.
9. [ ] Modify `frontend/src/components/ChatInput/index.tsx`.
   - [ ] Add the `pdf-visual-read` entry to `ADD_MENU_LABELS`:

     | Locale | Label | Description |
     |---|---|---|
     | zh-TW | PDF圖文精讀 | 逐頁以圖片閱讀 PDF，可放大圖表 |
     | zh-CN | PDF图文精读 | 逐页以图片阅读 PDF，可放大图表 |
     | en | PDF Visual Read | Read every PDF page as an image, with zoom |

   - [ ] Add it to `addMenuItems`, excluded when `topicFinder` is set or the server flag is off.
   - [ ] Toggle it in `handleAddMenuClick()`; turning it on clears `createImage`, and turning on Create Image clears it.
   - [ ] Render the active-mode chip with a close button and the "需搭配 PDF" hint.
10. [ ] Modify `frontend/src/services/chat-stream/client.ts`: add `deep_read` to the request payload from the store state.
11. [ ] Modify `frontend/src/app/api/chat/route.ts`: accept `deep_read?: boolean` and forward it as a strict boolean.
12. [ ] Extend `tests/backend/test_turn_plan_service.py` with a phrase table:
    - [ ] hits: "請用圖片的方式讀這份 PDF", "文字和圖片都要讀", "read this deck visually";
    - [ ] misses: "幫我摘要這份 PDF", "幫我畫一張圖解釋第 3 頁", "不用看圖，讀文字就好", "第 29 頁的圖在講什麼？";
    - [ ] the toggle with a PDF selects `DEEP_READ_TOGGLE`;
    - [ ] the toggle without a PDF yields `ATTACHMENT_GROUNDED` or the normal route, with `deep_read_ignored`;
    - [ ] the flag being off ignores both triggers;
    - [ ] an attachment that is not a PDF.
13. [ ] Extend `tests/backend/test_stream_endpoint.py`: `deep_read` parses from JSON and form, and defaults to `False`.
14. [ ] Extend `tests/frontend/components/ChatInput/index.test.tsx`. It covers:
    - [ ] the menu item renders with the PDF圖文精讀 label;
    - [ ] toggling on and off;
    - [ ] mutual exclusion with Create Image;
    - [ ] the item is hidden in Topic Finder and when the server flag is off;
    - [ ] the chip and its close button;
    - [ ] the toggle resets to off after switching to or creating another conversation.
15. [ ] Add `tests/frontend/api/chat/route.deepRead.test.ts`: the proxy forwards `deep_read: true` and coerces missing or invalid values to `false`.
16. [ ] Add `tests/backend/test_agent_harness_deep_read_route.py`, with a fake client, to cover:
   - [ ] notes being injected;
   - [ ] fallback on timeout and on provider error;
   - [ ] progress events;
   - [ ] safe log fields.
17. [ ] Extend `tests/backend/test_turn_progress.py`: `progress_event("deep_reading", 3, 36)` encodes counts, and unknown steps still raise.
18. [ ] Extend `tests/backend/test_config.py`: the five deep-read settings exist and `enable_document_deep_read` defaults to `False`.
19. [ ] Extend `tests/frontend/components/MessageList/TurnProgress.test.tsx`: `deep_reading` renders its label with the `current/total` count.
20. [ ] Add `tests/frontend/services/chat-stream/client.deep-reading.test.ts`, a frontend integration test. It covers:
    - [ ] with the store toggle on, the outgoing payload carries `deep_read: true`;
    - [ ] a recorded SSE stream with `deep_reading` progress frames, followed by answer tokens, flows through the client and the store, and the progress clears when the answer starts.
21. [ ] Extend `tests/backend/test_agent_harness_live_integration.py` with an opt-in route case. It sends the deck through the orchestration service with the flag on and asserts the following events: `turn_plan.deep_read_selected`, at least one `deep_reading` progress frame, and `agent_harness.deep_read_completed`.

#### Test Plan

- **Unit:**
  - **Backend:**
    - `test_turn_plan_service.py`: the phrase table, toggle with and without a PDF, flag off, non-PDF;
    - `test_stream_endpoint.py`: `deep_read` parsing;
    - `test_turn_progress.py` and `test_config.py`.
  - **Frontend:**
    - `ChatInput/index.test.tsx`: the PDF圖文精讀 menu item, the toggle, mutual exclusion, hiding rules, and the chip;
    - `TurnProgress.test.tsx`.
- **Integration:**
  - **Offline backend:** `test_agent_harness_deep_read_route.py` drives `prepare_answer()` with a fake model client. It covers notes injection, the timeout and provider-error fallbacks, progress emission, and log safety.
  - **Offline frontend:**
    - `route.deepRead.test.ts` covers the proxy forwarding the flag;
    - `client.deep-reading.test.ts` covers toggle → payload, and SSE → store → UI.
  - **Live (opt-in):** the route case in `test_agent_harness_live_integration.py`.
- **Regression:**
  - **Backend:** `test_orchestration_service.py`, `test_attachment_service.py`, `test_retrieval_budget.py`, and `test_search_diagnostics.py`. They prove the `ATTACHMENT_GROUNDED` and search routes are unchanged, and that the flag-off path is byte-for-byte the old behavior. Then run the full `npm run test:backend`.
  - **Frontend:** the existing `ChatInput` tests for Create Image and English Tutor must stay green, along with the existing `/api/chat` route tests (`route.attachments`, `route.conversationKind`, `route.projectId`). Then run the full Vitest suite and the existing Playwright smoke suite `npm run test:smoke --prefix frontend`.
- **Smoke:** start the app locally with `enable_document_deep_read=true`, then run Testing Script Acts 01–05 in the browser.

Commands:

```bash
./backend/.venv/bin/python -m pytest tests/backend/test_turn_plan_service.py tests/backend/test_stream_endpoint.py tests/backend/test_turn_progress.py tests/backend/test_config.py tests/backend/test_agent_harness_deep_read_route.py
./backend/.venv/bin/python -m pytest tests/backend/test_orchestration_service.py tests/backend/test_attachment_service.py tests/backend/test_retrieval_budget.py tests/backend/test_search_diagnostics.py
npm run test --prefix frontend -- ChatInput TurnProgress route.deepRead client.deep-reading
npm run test:backend
npm run test --prefix frontend
npm run test:smoke --prefix frontend
npm run check:report:strict
```

#### Expected Output / Result

With the flag on, the `+` menu shows **PDF圖文精讀**. Turning it on and sending a PDF with any question, or sending "請用圖片讀這份 PDF" with a PDF, streams `deep_reading` progress events, followed by a normal teaching answer grounded in page-cited notes. The toggle persists across follow-up turns until it is turned off. With the flag off, or on any failure, behavior matches the current path.

#### Testing Script

##### Act 01: Toggle Trigger

With the flag on, open `+`, turn on **PDF圖文精讀**, attach `temp/test_pdf.pdf`, and send "幫我整理重點".

Pass condition: the logs show `turn_plan.deep_read_selected reason=DEEP_READ_TOGGLE` and `agent_harness.deep_read_completed`.

##### Act 02: Toggle Persists

With the toggle still on, send "第 29 頁 IB 到 SA 的數值是多少？".

Pass condition: the deep-read route is selected again, and the answer is 14.0. After opening a new conversation, the toggle shows off.

##### Act 03: Text Trigger

With the toggle off, send the same PDF with "請用圖片讀這份簡報".

Pass condition: `turn_plan.deep_read_selected reason=DEEP_READ_TEXT` is logged.

##### Act 04: No Trigger

With the toggle off, send the same PDF with "幫我摘要".

Pass condition: the route is `ATTACHMENT_GROUNDED` and no harness events appear.

##### Act 05: Forced Failure

Set `document_deep_read_budget_seconds=0.1`.

Pass condition: `agent_harness.deep_read_fallback reason=timeout` is logged, and an answer still streams.

#### Gate to Enter the Next Phase

All of the following must pass:

- the backend and frontend unit tests;
- the offline backend and frontend integration tests;
- the live route case, once;
- every regression command listed above, including `npm run test:smoke --prefix frontend` and `npm run check:report:strict`;
- the browser smoke run, Acts 01–05.

If a flag-off regression fails, fix it before anything else: it means existing learners are affected.

#### Phase Commit

`feat(agent-harness): add PDF圖文精讀 toggle and route visual PDF reads through the bounded harness`. Stage only the files listed in the tree, plus the locale file. From `test_agent_harness_live_integration.py`, stage only the Phase 4 hunk (the route case). Run the standard review and verification commands.

### Phase 5: Learner Experience — Step Activity, Answer Images, Follow-Up Cache and Coverage

> **Implementation note (2026-12-03).**
>
> - **Migration:** `supabase/migrations/20261203000000_message_activity.sql`. The static test checks ordering only against the previous newest migration, so later migrations don't break it.
> - **Cache:** entries hold page renders plus a JSON value with `notes` and coverage (`as_image`, `text_only`). This lets a follow-up keep the earlier coverage, so it doesn't wrongly say "unread pages".
> - **Answer images:** they come from the regions the model zoomed into (at most 2, newest first, slot ids `pdf_deep_N`). They pass through `prepare_attachment_image_blocks()` and are merged ahead of the regular PDF visuals.
> - **Activity scope:** it is synced on the owner `messages` table only. Collaborative history (`collaborationSync`) does not carry it yet.
> - **Live result** (`test_live_deep_read_stage_builds_cited_instruction`):
>   - First read: 49.8 s.
>   - Cached follow-up: 6.7 s, with frames `outline → zoom` and 14.0 found.
>   - Answer crops: 2.
> - **Not yet done:** the migration is not applied to staging or production, and browser Acts 01–05 have not been run.

> ⚠️ **Database migration required.** This phase adds the column `public.messages.activity`. The developer must do all of the following:
>
> 1. **Create** `supabase/migrations/<YYYYMMDDHHMMSS>_message_activity.sql`. Use the implementation date as the timestamp, and make sure it sorts after the newest file in `supabase/migrations/`.
> 2. **Apply** it to local or staging Supabase before running this phase's database integration check.
> 3. **Apply** it to production Supabase (SQL editor or `supabase db push`) before or together with the frontend deploy.
> 4. **Verify** it with the query in the Implementation section.
>
> Until the migration is applied, `syncService` drops `activity` and everything else keeps working. But the step summary will not survive a reload, so a skipped migration is easy to miss. Record where it was applied in the commit body.

#### Problem

Phase 4 makes PDF圖文精讀 work, but the wait and the answer still feel worse than they should. Five problems remain:

- **The wait is opaque.** A 30–60 second wait shows only one coarse `deep_reading` counter. The learner cannot see what the system is doing, the way Claude shows "讀取了 2 個檔案、執行了一個指令" with each action listed.
- **Answers can lose images.** The deep-read route skips the `pdf_visual` preflight, which is what produces `preverified_image_blocks`. A deep-read answer can therefore show fewer images than a normal answer.
- **Follow-ups are slow.** Every follow-up turn re-renders pages and re-reads the deck from scratch.
- **The learner is not warned.** Nothing says the mode is slow before they send.
- **Partial coverage is hidden.** When the budget stops before every page is seen, the answer does not say which pages were read only as text or not read.

#### Assumptions

- **Progress events stay privacy-safe.** The existing `progress` SSE event and `TurnProgress` component already render "one quiet line, expandable into completed steps". This phase extends them instead of adding a parallel UI. The payload may add only stable codes and numbers (an action code and page numbers); never page text, filenames, or model output.
- **Answer images reuse the existing path.** Rendered pages and zoom crops can be adapted into `PdfVisualCandidate` objects and passed through the existing `OutputImageService.prepare_attachment_image_blocks()` in `backend/services/visual/output.py`, so answer images keep their current verification rules.
- **The cache is in-process and best-effort.** It is an LRU keyed by `conversation_id` + file SHA-256, with a TTL and a byte cap. With several backend workers, a follow-up may miss the cache; it then re-renders, which is slower but still correct. Cross-worker caching is out of scope.
- **The activity summary is persisted with the message.** It follows the `answer_blocks` and `request_modes` precedent: a nullable `jsonb` column on `public.messages`, written by the existing `syncService` upsert, so it survives reloads and other devices.
  - **Size:** about 70 bytes per entry. Merging consecutive `view` frames keeps a typical turn at 5–10 entries (about 0.4–0.8 KB). A hard cap of 24 entries keeps the worst case under about 2 KB. For comparison, a typical Chinese answer is about 3–6 KB, and only PDF圖文精讀 turns carry `activity`.
  - **What it holds:** action codes, page numbers, counts, and durations only. Page text, notes, and images are never stored in it.
  - **Rollout safety:** the column is added to `OPTIONAL_MESSAGE_COLUMNS`, so a client deployed before the migration still syncs, minus `activity`.
- **Answer images are stored the existing way.** Images embedded in the answer by item 2 below use the existing `AttachmentImageStorageService` path to private Supabase Storage. Each PNG is capped at 2 MiB, and the count is bounded by the existing answer image-slot limit. Storage per answer is therefore the same as today's PDF answers that already include figures; this phase adds no new kind of storage.
- **The sent bubble shows the mode.** The sent message records `pdf_visual_read` in the existing `request_modes`, so the bubble shows a PDF圖文精讀 token, as it already does for Create Image and English Tutor.
- **The wait estimate comes from measurements.** The wait hint shown on the chip uses the p50–p90 range measured in Phase 1 and Phase 3. "約需 30–60 秒" is a placeholder until those numbers exist.

#### Solution

The learner-facing experience follows Claude's pattern: show each action while it runs, keep a compact record after the answer, and be honest about coverage.

**1. Step-by-step activity (like Claude).**

- **Payload:** `progress_event()` gains two optional fields:
  - `action`: one of `outline`, `view`, `zoom`, `text`, `notes`;
  - `pages`: `[start, end]`, or `[page]` for a single page.
- **Emission:** the harness loop emits one frame per tool call through `on_progress`.
- **Merging:** `pushTurnProgress()` merges consecutive `view` frames into one counted line. Every `zoom` frame becomes its own line, so each zoom stays visible as a separate action.
- **Wording:** the frontend owns all wording in three locales. Examples (zh-TW):

  | Action | Label |
  |---|---|
  | `outline` | 看整份大綱 |
  | `view` | 逐頁看圖 第 7–12 頁 · 12/36 |
  | `zoom` | 放大第 29 頁圖表 |
  | `text` | 只讀文字 第 37–41 頁 |
  | `notes` | 整理閱讀筆記 |

- **Live view:** while the turn runs, the collapsed line shows the current action plus the elapsed time. Expanding it lists the completed actions with check marks. This is the existing `TurnProgress` behavior, with richer steps.
- **After the answer:** when the stream finalizes, the store snapshots the deep-read steps onto the assistant message as `activity`, and the existing sync persists them to `messages.activity`. A compact summary line stays above the answer, for example "已逐頁看過 36 頁、放大 2 處 · 38 秒 ›". Clicking it expands the same step list, on any device and after any reload.

**2. Images in the answer.** `_run_deep_read()` collects the pages and crops the model actually inspected, preferring zoom crops. It adapts them into `PdfVisualCandidate` objects and calls `prepare_attachment_image_blocks()` within the remaining deadline, so the answer can embed, for example, the zoomed slide-29 figure.

**3. Follow-up cache.** A new `DeepReadCache` stores three things per conversation and file: the rendered page PNGs, the outline, and the last reading notes.

- **On a follow-up:** the harness starts from the cached notes and outline, and the skill tells the model to inspect only the pages the question needs. `view` and `zoom` read rendered images from the cache first.
- **Logging:** each cache lookup logs `agent_harness.cache_hit` or `agent_harness.cache_miss`.

**4. Wait hint.** The PDF圖文精讀 chip shows "較慢，約需 X–Y 秒" next to its label, using the measured range.

**5. Coverage disclosure.**

- **Notes:** the reading notes carry `pages_as_image`, `pages_text_only`, and `pages_unread`.
- **Prompt rule:** `_run_deep_read()` adds an instruction to the answer prompt. The answer must open with one coverage sentence whenever `pages_text_only` or `pages_unread` is non-empty, for example "已逐頁看過第 1–60 頁，第 61–150 頁只讀文字". Reference pages read as text are mentioned briefly.

#### Implementation

> Context: Document the following with Google-style docstrings (backend) and TSDoc (frontend):
>
> - **The progress payload contract:** which fields are allowed, and why page numbers are safe but text is not.
> - **The `view` merge rule and the separate-line `zoom` rule** in `pushTurnProgress()`.
> - **The cache semantics:** the key, TTL, byte cap, best-effort multi-worker behavior, and that a miss is never an error.
> - **The coverage rule:** when the disclosure sentence is required.
>
> Use inline comments only at the merge rule and at the cache eviction.
>
> Log these events:
>
> - `agent_harness.cache_hit` and `agent_harness.cache_miss` (conversation_id, page count);
> - `agent_harness.answer_images_prepared` (image count, elapsed_ms);
> - `agent_harness.coverage` (counts of image, text-only, and unread pages).
>
> Never log page text or notes.

- `backend/services/orchestration/progress.py` [modified]: `progress_event()` accepts the optional `action` (validated against a proposed `DEEP_READ_ACTIONS` set) and `pages` (one or two positive ints).
- `backend/services/agent_harness/loop.py` [modified]: `run_harness()` emits one progress frame per tool call through `on_progress`. The `ToolSpec` gains a proposed `progress_action` field so the loop knows each tool's action code.
- `backend/services/agent_harness/tools/document.py` [modified]: set each tool's `progress_action`; read and write renders through the cache; track `pages_as_image`, `pages_text_only`, and `pages_unread` on `DocumentSession`.
- `backend/services/agent_harness/cache.py` [new]: the proposed `DeepReadCache` (LRU + TTL + byte cap), with settings `document_deep_read_cache_ttl_seconds` and `document_deep_read_cache_max_mb`.
- `backend/services/agent_harness/skills/visual_pdf_read.py` [modified]: add the follow-up instruction (start from cached notes, inspect only the needed pages) and the coverage fields in the notes contract.
- `backend/services/orchestration/answer_preparation.py` [modified]: in `_run_deep_read()`, use the cache, build candidates from the inspected pages and crops, call `prepare_attachment_image_blocks()`, and add the coverage instruction.
- `backend/config.py` [modified]: add the two cache settings.
- `frontend/src/services/chat-stream/types.ts` [modified]: add optional `action` and `pages` to the progress payload type.
- `frontend/src/store/chat/store.ts` and `frontend/src/store/chat/types.ts` [modified]:
  - `pushTurnProgress()` applies the `view` merge rule and keeps every `zoom` as a new entry;
  - stream finalization copies the deep-read steps onto the assistant message as `activity` before `turnProgress` resets.
- `frontend/src/database/schema.ts` [modified]: add the optional `activity` field to `Message`.
- `supabase/migrations/<YYYYMMDDHHMMSS>_message_activity.sql` [new]. It follows the idempotent style of `20260805000000_message_answer_blocks.sql`:

  ```sql
  -- Persist PDF圖文精讀 step summaries (codes, pages, counts, durations only).
  alter table public.messages
    add column if not exists activity jsonb;

  alter table public.messages
    drop constraint if exists messages_activity_is_bounded_array;

  alter table public.messages
    add constraint messages_activity_is_bounded_array
    check (activity is null
           or (jsonb_typeof(activity) = 'array' and jsonb_array_length(activity) <= 24));
  ```

  Verify it after applying (expected: one row with `data_type = jsonb`, plus the constraint):

  ```sql
  select column_name, data_type from information_schema.columns
   where table_schema = 'public' and table_name = 'messages' and column_name = 'activity';
  select conname from pg_constraint where conname = 'messages_activity_is_bounded_array';
  ```

  Rollback, if needed (data in the column is lost; `syncService` falls back automatically):

  ```sql
  alter table public.messages drop constraint if exists messages_activity_is_bounded_array;
  alter table public.messages drop column if exists activity;
  ```
- `frontend/src/services/syncService.ts` [modified]:
  - add `activity` to the cloud row type and to `OPTIONAL_MESSAGE_COLUMNS`;
  - write it in the message upsert;
  - read it back with a proposed `normalizeActivity()`, which keeps only known action codes and numeric fields and caps the list at 24 entries.
- `frontend/src/components/ChatInput/index.tsx` [modified]: add `pdf_visual_read` to the sent message's `requestModes` when the toggle is on.
- `frontend/src/components/MessageList/TurnProgress.tsx` [modified]:
  - `describeStep()` renders action- and page-aware labels;
  - add a proposed `variant: 'live' | 'summary'` prop, where `summary` shows the totals line and elapsed time without animation.
- `frontend/src/components/MessageList/MessageItem.tsx` [modified]: render `TurnProgress` in `summary` variant above an assistant answer that has `activity`.
- `frontend/src/components/ChatInput/index.tsx` [modified]: show the wait hint in the PDF圖文精讀 chip.
- The locale file holding the `progress.*` and add-menu strings [modified]: add the new action labels, the summary line, and the wait hint in zh-TW, zh-CN, and en.

#### Expected File Tree After Phase 5

```text
backend/
├── config.py                                       [modified]
└── services/
    ├── orchestration/
    │   ├── progress.py                             [modified]
    │   └── answer_preparation.py                   [modified]
    └── agent_harness/
        ├── cache.py                                [new]
        ├── loop.py                                 [modified]
        ├── tools/document.py                       [modified]
        └── skills/visual_pdf_read.py               [modified]
frontend/src/
├── services/chat-stream/types.ts                   [modified]
├── store/chat/store.ts                             [modified]
├── store/chat/types.ts                             [modified]
├── database/schema.ts                              [modified]
├── services/syncService.ts                         [modified]
└── components/
    ├── ChatInput/index.tsx                         [modified]
    └── MessageList/
        ├── TurnProgress.tsx                        [modified]
        └── MessageItem.tsx                         [modified]
tests/backend/
├── test_turn_progress.py                           [modified]
├── test_agent_harness_cache.py                     [new]
├── test_message_activity_migration.py              [new]
├── test_agent_harness_loop.py                      [modified]
├── test_agent_harness_document_tools.py            [modified]
├── test_agent_harness_deep_read_route.py           [modified]
└── test_agent_harness_live_integration.py          [modified]
tests/frontend/
├── components/MessageList/TurnProgress.test.tsx    [modified]
├── components/ChatInput/index.test.tsx             [modified]
├── store/chat/store.test.ts                        [modified]
├── services/syncService.test.ts                    [modified]
└── services/chat-stream/client.deep-reading.test.ts [modified]
supabase/migrations/
└── <YYYYMMDDHHMMSS>_message_activity.sql           [new]
```

The locale file is also modified; its path is confirmed in Phase 4. Adjust the migration timestamp to the actual date at implementation time, keeping it after the latest existing migration.

#### Work List

1. [ ] Modify `backend/services/orchestration/progress.py` `progress_event()`: add the optional `action` and `pages`, the proposed `DEEP_READ_ACTIONS` set, and validation (reject unknown actions and non-positive or out-of-order pages).
2. [ ] Modify `backend/services/agent_harness/types.py` `ToolSpec`: add the proposed `progress_action: str | None`.
3. [ ] Modify `backend/services/agent_harness/loop.py` `run_harness()`: after each tool call, emit `on_progress("deep_reading", current, total, action=..., pages=...)`.
4. [ ] Create `backend/services/agent_harness/cache.py`: add the proposed `DeepReadCache.get_page()`, `put_page()`, `get_notes()`, `put_notes()`, plus LRU eviction by bytes and TTL expiry.
5. [ ] Modify `backend/services/agent_harness/tools/document.py`.
   - [ ] Read renders through `DeepReadCache` in `view_pages` and `zoom`.
   - [ ] Track the coverage sets on `DocumentSession`.
   - [ ] Set `progress_action` on each tool.
6. [ ] Modify `backend/services/agent_harness/skills/visual_pdf_read.py`: add the follow-up instruction and the coverage fields in the notes contract.
7. [ ] Modify `backend/services/orchestration/answer_preparation.py` `_run_deep_read()`.
   - [ ] Look up cached notes; store the notes after a successful run.
   - [ ] Add the proposed `_deep_read_candidates()`, which adapts inspected pages and crops into `PdfVisualCandidate`; call `prepare_attachment_image_blocks()` within the deadline.
   - [ ] Add the coverage instruction when `pages_text_only` or `pages_unread` is non-empty.
8. [ ] Modify `backend/config.py` `Settings`: add `document_deep_read_cache_ttl_seconds` and `document_deep_read_cache_max_mb`.
9. [ ] Modify `frontend/src/services/chat-stream/types.ts`: add optional `action` and `pages` to the progress payload.
10. [ ] Modify `frontend/src/store/chat/store.ts` and `types.ts`.
    - [ ] `pushTurnProgress()`: merge consecutive `view` frames; never merge `zoom`.
    - [ ] On stream finalization, copy the deep-read steps onto the assistant message `activity` before resetting `turnProgress`.
11. [ ] Modify `frontend/src/database/schema.ts` `Message`: add the optional `activity`.
    - [ ] Create `supabase/migrations/<YYYYMMDDHHMMSS>_message_activity.sql` with the column and both check constraints.
    - [ ] Modify `frontend/src/services/syncService.ts`: add the `activity` cloud column, add it to `OPTIONAL_MESSAGE_COLUMNS`, write it in the upsert, and read it through the proposed `normalizeActivity()`.
    - [ ] Modify `frontend/src/components/ChatInput/index.tsx`: add `pdf_visual_read` to `requestModes`.
12. [ ] Modify `frontend/src/components/MessageList/TurnProgress.tsx`: action- and page-aware `describeStep()`, and the proposed `variant` prop.
13. [ ] Modify `frontend/src/components/MessageList/MessageItem.tsx`: render the summary above answers that have `activity`.
14. [ ] Modify `frontend/src/components/ChatInput/index.tsx`: add the wait hint to the PDF圖文精讀 chip.
15. [ ] Update the locale strings: the action labels, the summary line, and the wait hint in zh-TW, zh-CN, and en.
16. [ ] Extend `tests/backend/test_turn_progress.py` to cover:
    - [ ] the `action` and `pages` encoding;
    - [ ] invalid actions and pages being rejected;
    - [ ] the payload never containing text fields.
17. [ ] Add `tests/backend/test_agent_harness_cache.py` to cover:
    - [ ] a hit and a miss;
    - [ ] TTL expiry;
    - [ ] byte-cap eviction;
    - [ ] key isolation across conversations and files.
18. [ ] Extend `tests/backend/test_agent_harness_loop.py`: one progress frame per tool call, with the expected action codes.
19. [ ] Extend `tests/backend/test_agent_harness_document_tools.py`: the coverage sets, and a cache hit skipping re-rendering.
20. [ ] Extend `tests/backend/test_agent_harness_deep_read_route.py` to cover:
    - [ ] answer image blocks are produced from crops;
    - [ ] a follow-up uses the cached notes and calls fewer tools;
    - [ ] the coverage instruction appears exactly when coverage is partial;
    - [ ] the cache, image, and coverage log events carry safe fields.
21. [ ] Extend `tests/frontend/components/MessageList/TurnProgress.test.tsx` to cover:
    - [ ] the labels for each action, including page ranges;
    - [ ] the `summary` variant's totals line.
22. [ ] Extend `tests/frontend/store/chat/store.test.ts` to cover:
    - [ ] the `view` merge;
    - [ ] `zoom` creating separate entries;
    - [ ] the `activity` snapshot surviving the `turnProgress` reset.
23. [ ] Extend `tests/frontend/components/ChatInput/index.test.tsx`: the wait hint renders in the chip, and a sent message carries the `pdf_visual_read` request mode.
    - [ ] Extend `tests/frontend/services/syncService.test.ts`. It covers:
      - [ ] the push includes `activity`;
      - [ ] a pull restores it;
      - [ ] `normalizeActivity()` drops unknown actions and text fields and caps the list at 24;
      - [ ] a missing-column error (`PGRST204`) retries without `activity`, and the rest of the message still syncs.
24. [ ] Extend `tests/frontend/services/chat-stream/client.deep-reading.test.ts`: a recorded stream with `outline → view×3 → zoom → notes` frames, followed by answer tokens, ends with a message whose `activity` holds 4 entries.
25. [ ] Extend `tests/backend/test_agent_harness_live_integration.py`: a live follow-up on the deck reports `cache_hit`, and its elapsed time is lower than the first turn's.
26. [ ] Add `tests/backend/test_message_activity_migration.py`, a static SQL test following `test_notes_supabase_migration.py`. It covers:
    - [ ] the migration file exists, and its timestamp sorts after every other file in `supabase/migrations/`;
    - [ ] it uses `add column if not exists activity jsonb`;
    - [ ] it drops and re-adds `messages_activity_is_bounded_array`, with both the array type check and the `<= 24` length check;
    - [ ] it never sets a `not null` constraint or default on `activity`, so existing rows stay valid.

#### Test Plan

- **Unit:**
  - **Backend:**
    - `test_turn_progress.py`: the payload contract;
    - `test_agent_harness_cache.py`: the cache invariants;
    - `test_agent_harness_loop.py`: frame emission;
    - `test_agent_harness_document_tools.py`: coverage and cache use;
    - `test_message_activity_migration.py`: the migration SQL is idempotent, bounded, and ordered last.
  - **Frontend:**
    - `TurnProgress.test.tsx`: labels and the summary variant;
    - `store.test.ts`: merge rules and the snapshot;
    - `ChatInput/index.test.tsx`: the wait hint and the request mode;
    - `syncService.test.ts`: the `activity` round-trip, normalization, and the missing-column fallback.
- **Integration:**
  - **Offline backend:** `test_agent_harness_deep_read_route.py` drives `prepare_answer()` with a fake model. It covers answer images, the cached follow-up, and coverage disclosure.
  - **Offline frontend:** `client.deep-reading.test.ts` covers SSE frames → store → the message's `activity`.
  - **Database (manual, required):** apply the migration to a local or staging Supabase and run the verification query.
    - Run the migration a second time; it must succeed (idempotency).
    - An upsert with 25 entries is rejected by `messages_activity_is_bounded_array`.
    - An upsert with 8 entries round-trips through `syncService`.
    - Existing messages with `activity = null` still load.
  - **Live (opt-in):** the cached follow-up case in `test_agent_harness_live_integration.py`.
- **Regression:**
  - **Backend:**
    - `test_output_image_service.py` and `test_output_image_service_pdf_attachment.py`: the image-block path is shared;
    - `test_visual_answer_service.py`;
    - `test_attachment_visual_latency.py`;
    - `test_notes_supabase_migration.py` and the other migration tests, unchanged;
    - existing `progress` frames without `action` must encode byte-for-byte as before;
    - then the full `npm run test:backend`.
  - **Frontend:**
    - the existing `TurnProgress` and `store` tests for non-deep-read steps (`visual_planning`, `web_search`) stay green;
    - the existing `syncService` tests for `answer_blocks`, `request_modes`, and `stopped_by_user` stay green;
    - the full Vitest suite;
    - `npm run test:smoke --prefix frontend`;
    - `npm run check:report:strict`.
- **Smoke:** start the app locally with the flag on, then run Acts 01–05 below in the browser.

Commands:

```bash
./backend/.venv/bin/python -m pytest tests/backend/test_turn_progress.py tests/backend/test_agent_harness_cache.py tests/backend/test_agent_harness_loop.py tests/backend/test_agent_harness_document_tools.py tests/backend/test_agent_harness_deep_read_route.py tests/backend/test_message_activity_migration.py
./backend/.venv/bin/python -m pytest tests/backend/test_output_image_service.py tests/backend/test_output_image_service_pdf_attachment.py tests/backend/test_visual_answer_service.py tests/backend/test_attachment_visual_latency.py
RUN_AGENT_HARNESS_INTEGRATION=1 ./backend/.venv/bin/python -m pytest tests/backend/test_agent_harness_live_integration.py
npm run test --prefix frontend -- TurnProgress store ChatInput syncService client.deep-reading
npm run test:backend
npm run test --prefix frontend
npm run test:smoke --prefix frontend
npm run check:report:strict
```

#### Expected Output / Result

With PDF圖文精讀 on:

1. **Before sending,** the chip shows the wait hint.
2. **While waiting,** the progress line names each action as it happens (看整份大綱 → 逐頁看圖 第 1–6 頁 · 6/36 → … → 放大第 29 頁圖表 → 整理閱讀筆記), and expanding it lists the completed actions.
3. **After the answer,** a summary line ("已逐頁看過 36 頁、放大 2 處 · 38 秒 ›") stays above it and expands to the same list.
4. **In the answer,** the zoomed figure appears as an image.
5. **On a follow-up about one page,** the answer comes back noticeably faster, with only one or two actions listed.
6. **On a deck larger than the budget,** the answer opens with a coverage sentence.

#### Testing Script

##### Act 01: Visible Steps

Turn on PDF圖文精讀, attach `temp/test_pdf.pdf`, and send "幫我整理重點". Expand the progress line while it runs.

Pass condition: the expanded list shows the outline, the view batches with page ranges, at least one zoom line, and the notes step, in that order.

##### Act 02: Summary After Answer

Wait for the answer to finish.

Pass condition: a summary line with page and zoom counts stays above the answer and expands to the same step list. It is still there after a full page reload, and the sent bubble shows the PDF圖文精讀 token.

##### Act 03: Image In Answer

Ask "第 29 頁的網路圖在說什麼？".

Pass condition: the answer embeds the slide-29 figure image and states 14.0 for IB → SA.

##### Act 04: Cached Follow-Up

Immediately ask "那 IB 到 ER 呢？".

Pass condition: `agent_harness.cache_hit` is logged, at most two actions appear, and the answer (6.2) arrives faster than in Act 01.

##### Act 05: Coverage Disclosure

Set `document_deep_read_max_images` low enough that the deck cannot be fully viewed, and send "幫我整理重點".

Pass condition: the answer's first sentence states which pages were seen as images and which were read as text or not read.

#### Gate to Enter the Next Phase

All of the following must pass:

- the unit and offline integration tests above;
- the live cached-follow-up case, once;
- the backend and frontend regression commands, including `npm run test:smoke --prefix frontend` and `npm run check:report:strict`;
- the browser smoke run, Acts 01–05;
- **the migration is applied to staging, and the verification query output is recorded.**

If plain `progress` frames change shape, or the normal-route image tests regress, fix that first. Do not enter Phase 6 with the migration unapplied in staging. A summary that disappears on reload during evaluation would hide the problem.

#### Phase Commit

`feat(agent-harness): show and persist deep-read steps, keep answer images, cache follow-ups and disclose coverage`. Stage only the files in the tree above (including the migration and its test) and the locale file. In the commit body, add a line such as `Migration: <file> applied to staging <date>; production pending`. Production must still be applied before or together with the frontend deploy. Then run `git diff --cached --check`, review `git diff --cached --stat`, commit, and verify with `git show --stat --oneline --summary HEAD`.

### Phase 6: Evaluation Against the Current Path

> **Result (2026-12-03):** both variants score 10/10 on the deck. The current native-PDF path is about 6× faster.
>
> Per this phase's gate, `enable_document_deep_read` stays off. Its value is limited to PDFs that reach the model as text: the large-PDF path and over-budget follow-ups.
>
> See `agentic_readPDF_probe_results.md` § Phase 6. The `llm_judge_eval.py` baseline-regression rerun needs a running AREQA server and was not run; untagged cache keys are unchanged by construction and by unit test.

#### Problem

Without measurement, there is no evidence that the harness beats the existing pre-selection path enough to justify its cost and latency.

#### Assumptions

- `temp/test_pdf.pdf` is used locally only. Do not commit it if it contains course material that should not be in the repo; reference it by path instead.
- `eval/llm_judge_eval.py` can score answers, or can be extended with an exact-match mode for figure values.

#### Solution

Add a small dataset of figure-only and text-only questions. Run both paths and compare:

- exact-match accuracy;
- page coverage (deep read only);
- p50/p90 latency;
- tokens and cost.

#### Implementation

> Context: The dataset README explains what makes a question "figure-only" and why exact match is used for numeric figure values. Eval outputs must not be committed if they contain model output that includes course material.

- `eval/datasets/visual_pdf_read_cases.jsonl` [new]: about 10 cases with page, question, expected value, and type.
- `eval/llm_judge_eval.py` [modified]: add a deep-read variant flag. Use the `?variant=` tag so cached results are not mixed across paths.

#### Expected File Tree After Phase 6

```text
eval/
├── datasets/visual_pdf_read_cases.jsonl            [new]
└── llm_judge_eval.py                               [modified]
docs/tech_docs/
└── agentic_readPDF_probe_results.md                [modified]
tests/backend/
└── test_eval_visual_pdf_read.py                    [new]
```

#### Work List

1. [ ] Create `eval/datasets/visual_pdf_read_cases.jsonl` with figure-only cases (for example, slide 29 edge weights) and text-only control cases.
2. [ ] Modify `eval/llm_judge_eval.py`: add the proposed `--variant deep_read` option and an exact-match scorer for numeric answers.
3. [ ] Append a results section to `docs/tech_docs/agentic_readPDF_probe_results.md` with a decision: keep, tune, or drop.
4. [ ] Add `tests/backend/test_eval_visual_pdf_read.py`. Unit tests cover:
   - [ ] the exact-match scorer: numeric tolerance, unit stripping, and wrong-page answers;
   - [ ] the `?variant=deep_read` tag, which is applied to cache keys so results are never mixed with the baseline;
   - [ ] every dataset row parses and has the required fields.

#### Test Plan

- **Unit:** `test_eval_visual_pdf_read.py` covers the scorer, the variant cache tag, and the dataset schema. It needs no network.
- **Integration (live):** run the full dataset for both variants with `PYTHONPATH=backend`, then run once more to confirm the cache is separated per variant (the second run reports cache hits only for its own variant).
- **Regression:** existing eval behavior is unchanged. Run `eval/llm_judge_eval.py` on `eval/datasets/pedagogy_general_skill_cases.jsonl` with no variant flag and confirm the scores match the recorded baseline. Then run `npm run test:backend`.
- **Smoke:** run 2 cases (1 figure-only, 1 text-only) with `--variant deep_read` and confirm that a score, page coverage, latency, and tokens are written.

#### Expected Output / Result

A comparison table exists. The deep-read path should clearly win on figure-only accuracy, reach 100% coverage of content pages, and have documented latency and cost.

#### Testing Script

##### Act 01: Baseline

Run the dataset with the current path.

Pass condition: scores are recorded under the baseline variant.

##### Act 02: Deep Read

Run the dataset with `--variant deep_read`.

Pass condition: scores are recorded separately, with page coverage reported.

#### Gate to Enter the Next Phase

All of the following must hold:

- The unit tests and `npm run test:backend` pass.
- The baseline-regression scores are unchanged.
- Both live variant runs complete, and the decision is written down.

If deep read does not win on figure-only accuracy, keep the flag off and record why.

#### Phase Commit

`test(agent-harness): add visual PDF read eval and record results`. Stage only the dataset, the eval change, the new test file, and the results doc.

### Cross-Phase Regression and Final Acceptance

**1. Unit and offline integration.** All new harness tests run together and pass:

```bash
./backend/.venv/bin/python -m pytest tests/backend/test_probe_tool_image_results.py tests/backend/test_agent_harness_*.py tests/backend/test_eval_visual_pdf_read.py tests/backend/test_turn_plan_service.py tests/backend/test_turn_progress.py tests/backend/test_config.py tests/backend/test_message_activity_migration.py
npm run test --prefix frontend -- ChatInput TurnProgress store syncService route.deepRead client.deep-reading
```

**2. Live integration (opt-in, run once).** The live tests make paid model calls. They are excluded from the default suite and must pass once on the final commit:

```bash
RUN_AGENT_HARNESS_INTEGRATION=1 ./backend/.venv/bin/python -m pytest tests/backend/test_agent_harness_live_integration.py
```

**3. Full regression.** The whole backend and frontend suites, the existing Playwright smoke suite, and the strict report:

```bash
npm run test:backend
npm run test --prefix frontend
npm run test:smoke --prefix frontend
npm run check:report:strict
```

Run this regression twice: once with `enable_document_deep_read=false` (the default) and once with it `true`. The flag-off run proves existing learners see no change.

**4. Final smoke test (manual, local app, flag on).** First confirm the `activity` migration is applied to the database the local app uses, by running the verification query from Phase 5. Without it, the reload checks below fail for the wrong reason. Then each step must pass in order:

1. Open `+` and check the menu.
   - **PDF圖文精讀** appears with its description, between 上傳檔案 and Create Image.
   - In a Topic Finder conversation it is absent.
2. Turn on **PDF圖文精讀**, upload `temp/test_pdf.pdf`, and send "幫我整理重點".
   - The active chip is visible and shows the wait hint.
   - While waiting, the progress line names each action (看整份大綱 → 逐頁看圖 第 x–y 頁 · n/36 → 放大第 N 頁圖表 → 整理閱讀筆記). Expanding it lists the completed actions.
   - A teaching answer streams. Afterwards, a summary line ("已逐頁看過 36 頁、放大 N 處 · T 秒 ›") stays above the answer and expands to the same list.
   - After a full reload, the summary line and the PDF圖文精讀 token on the sent bubble are still shown.
   - The logs show `turn_plan.deep_read_selected reason=DEEP_READ_TOGGLE` and then `agent_harness.deep_read_completed`, with page coverage equal to the content-page count.
3. With the toggle still on, follow up with "第 29 頁 IB 到 SA 的數值是多少？".
   - The answer is 14.0, cites page 29, and embeds the slide-29 figure.
   - `agent_harness.cache_hit` is logged, at most two actions are listed, and the answer arrives faster than in step 2.
   - Open a new conversation: the PDF圖文精讀 toggle shows off.
4. Turn on Create Image.
   - PDF圖文精讀 turns off.
   - Turn PDF圖文精讀 back on, then close it with the chip's ✕.
5. With the toggle off, send the PDF with "請用圖片讀這份簡報".
   - `turn_plan.deep_read_selected reason=DEEP_READ_TEXT` is logged.
6. With the toggle off, send the PDF with "幫我摘要".
   - The route is `ATTACHMENT_GROUNDED`.
   - No `agent_harness.*` events are logged.
7. Turn the toggle on and send a message without any PDF.
   - `turn_plan.deep_read_ignored reason=no_pdf` is logged.
   - A normal answer streams.
8. Set `document_deep_read_budget_seconds=0.1` and repeat step 2.
   - `agent_harness.deep_read_fallback reason=timeout` is logged.
   - An answer still streams.
9. Set `document_deep_read_max_images` too low to view the whole deck, then repeat step 2.
   - The answer opens with a coverage sentence naming the pages seen as images and the pages read as text or not read.
10. Turn the server flag off and reload.
   - The menu item is gone.
   - Repeating step 5 behaves like the pre-plan path.
11. Search the backend log for snippets of the deck text and the answer.
    - None appear.

Acceptance requires all of the following:

- PDF圖文精讀 turns, from the toggle or the text rule, view 100% of the content pages as images, or else disclose the coverage gap in the answer.
- The learner sees each action live, and a step summary stays above the answer.
- Figures the model zoomed into appear in the answer.
- Cached follow-ups are measurably faster than the first deep-read turn.
- Figure-only accuracy beats the baseline.
- Every budget stop and failure falls back with a streamed answer.
- Logs contain no content.
- Behavior is unchanged with the flag off.

Remaining risks and their mitigations:

| Risk | Mitigation |
|---|---|
| Latency and token cost for long decks | Batch views, read references as text only, show progress |
| Model differences in handling images inside tool results | Covered by Phase 1; model is pinned via `document_deep_read_model` |
| The `activity` migration is forgotten in an environment | The missing-column fallback keeps sync working, but summaries vanish on reload. Mitigations: the Phase 5 warning, the migration test, the Phase 5 gate (staging), and the production deployment checklist |
| Cache misses with several backend workers | The Phase 5 cache is in-process and best-effort. A miss re-renders, which is slower but correct. A shared cache is a later plan if metrics show frequent misses |

Open decisions:

- **A Jev-based suggestion is out of scope.** A `figure_dependent` label on the existing Jev PDF-intent call, used to *suggest* PDF圖文精讀 (never to start it), is not part of this plan. Revisit it only after the Jev vs Gemini shadow experiment ends on 2026-12-12, and as its own plan.
- whether a second-phase `compute` tool (fixed statistics functions) is wanted;
- whether PDF圖文精讀 should later be offered in Live Voice;
- **Retention of `activity`:** it lives and is deleted with its message. No separate retention policy is planned.

**5. Deployment checklist (production).** Complete these in order. Do not turn on `enable_document_deep_read` in production until every box is checked.

1. [ ] Apply `supabase/migrations/<YYYYMMDDHHMMSS>_message_activity.sql` to production Supabase.
2. [ ] Run the Phase 5 verification query against production. Record the output in the release note or PR.
3. [ ] Deploy the backend and frontend together. Before the migration, `syncService` drops `activity` and nothing else breaks; after it, summaries persist.
4. [ ] Turn on `enable_document_deep_read` for an internal account first, and run smoke steps 2–3 against production.
5. [ ] Only then enable it for learners.

Finish with `git status --short` and `git log --oneline`, and confirm all six phase commits exist.