# PDF圖文精讀 — Tool-Result Image Probe Results

Companion to `agentic_readPDF_planning.md`. This document records Phase 1 evidence (and, later, Phase 6 evaluation results).

## Phase 1: Can models read page images returned during a tool loop?

- **Script:** `backend/scripts/probe_tool_image_results.py`. Run it from `backend/` with `python -m scripts.probe_tool_image_results --pdf ../temp/test_pdf.pdf --models ...`.
- **Question (figure-only):** the transition value on the IB → ER arrow in the slide-29 Control network. The expected answer is `6.2`.
  - The page text layer contains the numbers 14.0, 5.2, and 2.4, but not 6.2. It also does not say which number belongs to which edge.
  - A correct `6.2` therefore proves the model read the image.
- **Loop:** at most 3 steps, with only a `view_page(page)` tool. Pages are rendered at 110 dpi.
- **Run date:** 2026-12-03.

| Model | Pattern | Pass | Pages viewed | Latency | Prompt tokens | Completion tokens |
|---|---|---|---|---|---|---|
| google/gemini-3.8-flash | tool_image | ✅ | 29 | 9.0 s | 1,338 | 523 |
| google/gemini-3.8-flash | user_followup_image | ✅ | 29 | 11.3 s | 1,353 | 510 |
| anthropic/claude-haiku-5.5 | tool_image | ✅ | 29 | 3.3 s | 4,611 | 231 |
| anthropic/claude-haiku-5.5 | user_followup_image | ✅ | 29 | 2.9 s | 4,613 | 278 |
| openai/gpt-6.2-astra | tool_image | ✅ | 29 | 5.2 s | 3,522 | 25 |
| openai/gpt-6.2-astra | user_followup_image | ✅ | 29 | 4.8 s | 3,539 | 25 |

## Decision

- **Both patterns work** for all three models. The harness uses `tool_image` by default (fewer messages) and keeps `user_followup_image` as a configurable fallback.
- **Default model: `google/gemini-3.8-flash`.** It is already the main model (`model_main_instruct`) and uses the fewest image prompt tokens (about 1.3k per page vs. 3.5–4.6k).
  - Its latency is the highest, because its completion tokens include reasoning. The harness should cap reasoning per step.
  - `anthropic/claude-haiku-5.5` is the fastest alternative, if latency matters more than token cost.
- **The Phase 1 gate passes**, so the design proceeds unchanged.

## Phase 3: Full-deck reading (live, 2026-12-03, gemini-3.8-flash, reasoning cap 512)

| Design | Pages seen as images | Time | Prompt / completion tokens | Result |
|---|---|---|---|---|
| Pure tool loop (`view_pages` batches) | 30 / 41 | 78 s | 111k / 0.2k | Empty notes; stopped early |
| Survey + loop with all tools | 41 / 41 | 60 s | 79k / 7k | Loop re-viewed pages 1–16 and hit the image cap |
| Survey + zoom/read_text-only loop (adopted) | 41 / 41 | 32–54 s | 61–67k / 3.6–5.5k | Figure-only IB → ER = 6.2 found via zoom |

The survey stage takes about 22–25 s, 7 batches of 6 pages with concurrency 4. The chip's wait hint should read "約需 30–60 秒".

## Phase 6: Current path vs PDF圖文精讀 (live, 2026-12-03, gemini-3.8-flash)

- **Runner:** `eval/visual_pdf_read_eval.py`, with dataset `eval/datasets/visual_pdf_read_cases.jsonl`.
  - 5 figure-only cases: slide-29 edge values and code names that exist only inside the figure image.
  - 5 text-only controls.
- **Scoring:** exact match.
- **Baseline variant:** the original PDF is sent as an OpenRouter `file` part. Production does the same for a normal-size first upload, and for follow-ups up to 10 MB.
- **Output:** answers are cached per variant in the git-ignored `eval/outputs/`.

| Variant | Figure-only accuracy | Text-only accuracy | p50 / p90 latency | Mean prompt / completion tokens | Pages seen as images |
|---|---|---|---|---|---|
| baseline (native PDF) | 5/5 | 5/5 | 5.8 s / 15.7 s | 21.7k / 41 | n/a (provider-side) |
| deep_read | 5/5 | 5/5 | 37.5 s / 53.6 s | 63.6k / 4.1k | 41/41 (100%) |

### Decision: keep `enable_document_deep_read` off

On this deck, PDF圖文精讀 does not beat the current path. Gemini already reads natively attached PDFs as page images, so even the figure-only values (IB → ER = 6.2, LA.AI → RA = 7.5, and the code names in the figure tables) are answered correctly at about 1/6 of the latency and 1/3 of the tokens.

The harness still adds value only where the current path does not send page images:

- **Large PDFs that become text** (`PdfTextPart`, the large-PDF path) and follow-ups over `chat_upload_native_followup_bytes`. Those turns lose every figure.
- **Main models without native PDF vision.**
- **Learner-visible guarantees:** step activity, coverage disclosure, and zoom crops embedded in the answer.

### Next step

Before turning the flag on, add eval cases that go through the large-PDF text path, where the baseline should fail on figure-only questions, and rerun. Alternatively, limit the route to turns whose PDF did not go native. Until then, the toggle remains off server-side; the backend ignores `deep_read`.
