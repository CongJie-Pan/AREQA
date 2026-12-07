"""Answer preparation stage for a single conversation turn."""

from __future__ import annotations

import logging
import time

from config import settings
from services.conversation.projects import apply_project_prompt
from services.teaching.profiles import capabilities_for
from services.memory_diagnostics import log_memory_snapshot
from services.query_policy.models import (
    AttachmentTask,
)

logger = logging.getLogger("backend.services.orchestration_service")

async def prepare_answer(service, *, user_id, conversation_id, messages, use_rag, use_web_search,
                         force_think, context_results_obj, last_user_msg, run_state, trace,
                         turn_plan, turn_plan_enabled, response_policy, interface_language,
                         tutor_profile, response_mode, has_attachments, attachments,
                         attachment_visual_sources, pdf_attachment_count, max_tokens, isolated_context=False,
                         project_prompt="", progress=None, deep_read=False):
    """Assemble grounded prompts, verified visual inventory and generation limits.

    Args:
        progress: Optional ``(step, current, total)`` callback for learner-facing
            progress; it receives stable step codes and counts only.
        deep_read: The turn plan chose PDF圖文精讀; the PDF is read as page
            images first and the notes join the prompt as reference data.

    Returns:
        Prepared messages, token budget, slot limit and verified image inventory.
        All mutable data belongs to the current run.
    """
    policy = response_policy.legacy_policy
    trace.mark("prompt_assembly_started")
    final_messages = await service._node_prompt_assembly(
        user_id,
        conversation_id,
        messages,
        use_rag,
        use_web_search,
        force_think,
        context_results_obj,
        last_user_msg,
        context_prompt=run_state.context_prompt,
        trace=trace,
        turn_plan=turn_plan if turn_plan_enabled else None,
        response_policy=response_policy,
        interface_language=interface_language,
        tutor_profile=tutor_profile,
        response_mode=response_mode,
        has_attachments=has_attachments,
        parts_rewrite_prefetch=getattr(run_state, "parts_rewrite_prefetch", None),
        **({"isolated_context": True} if isolated_context else {}),
    )
    trace.mark("prompt_assembly_finished")
    # Project instructions and memory follow the assembled AREQA prompt so system rules keep priority.
    final_messages = apply_project_prompt(final_messages, project_prompt)
    final_messages = service._attach_to_latest_user_message(final_messages, attachments or [])
    deep_read_blocks: dict = {}
    if has_attachments:
        final_messages = service._add_attachment_grounding_instruction(final_messages)
        if deep_read:
            final_messages, deep_read_blocks = await _apply_deep_read(
                service, final_messages, conversation_id=conversation_id, last_user_msg=last_user_msg,
                attachment_visual_sources=attachment_visual_sources, attachments=attachments,
                progress=progress, trace=trace,
            )
    else:
        final_messages, missing_visual_guard_applied = service._add_missing_visual_attachment_instruction(
            final_messages,
            last_user_msg,
        )
        if missing_visual_guard_applied:
            logger.info(
                "orchestration.missing_visual_attachment_guard_applied conversation_id=%s",
                conversation_id,
            )
    capabilities = capabilities_for(tutor_profile)
    # Topic Finder relates uploaded papers to the learner's candidate topic, so the
    # generic paper walkthrough is not forced there.
    should_auto_explain_paper = (
        capabilities.paper_auto_explain
        and settings.enable_pdf_paper_auto_explain
        and getattr(response_policy.attachment_task, "value", response_policy.attachment_task)
        == AttachmentTask.PAPER_AUTO_EXPLAIN.value
    )
    logger.info(
        "paper.auto_explain_policy_selected conversation_id=%s enabled=%s applied=%s task=%s reason=%s pdf_count=%s",
        conversation_id,
        settings.enable_pdf_paper_auto_explain,
        should_auto_explain_paper,
        response_policy.attachment_task.value,
        response_policy.attachment_reason.value,
        pdf_attachment_count,
    )
    if should_auto_explain_paper:
        final_messages = service._add_paper_auto_explain_instruction(final_messages)
    # Zero slots also removes the image tool (Topic Finder does not generate images).
    max_image_slots = 0 if not capabilities.image_slots else 4 if should_auto_explain_paper else 2

    preverified_image_blocks = None
    if settings.enable_visual_preflight:
        trace.mark("visual_preflight_started")
        visual_preflight_decision = service.visual_answer_service.preflight_decision(
            response_policy,
            last_user_msg,
            turn_plan if turn_plan_enabled else None,
        )
        logger.info(
            "visual.preflight_policy_gate conversation_id=%s allowed=%s blocking_allowed=%s trigger=%s visual_support=%s visual_reason=%s explicit_visual=%s known_affordance=%s max_images=%s has_attachment_visual_sources=%s",
            conversation_id,
            visual_preflight_decision.allowed,
            visual_preflight_decision.blocking_allowed,
            visual_preflight_decision.trigger,
            visual_preflight_decision.visual_support,
            visual_preflight_decision.visual_reason,
            visual_preflight_decision.explicit_visual_request,
            visual_preflight_decision.known_visual_affordance,
            visual_preflight_decision.max_images,
            bool(attachment_visual_sources),
        )
        # PDF rendering blocks the first token (~10 s for three decks in production). Render
        # attachment pages only when the policy may use visuals or a paper walkthrough needs them.
        visual_preflight_allowed = bool(
            visual_preflight_decision.blocking_allowed
            or (attachment_visual_sources and (
                visual_preflight_decision.allowed or should_auto_explain_paper))
        )
        # PDF圖文精讀 already handed over the crops its reader inspected. The page
        # thumbnails below went unused on every production deep-read turn yet cost
        # ~7 s, four image-understanding calls and the turn's memory peak, so they
        # run only when deep read produced no image (or for the paper walkthrough,
        # whose figure planner needs its own picks).
        deep_read_covers_visuals = bool(deep_read_blocks) and not should_auto_explain_paper
        if attachment_visual_sources and visual_preflight_allowed and deep_read_covers_visuals:
            logger.info(
                "visual.attachment_preflight_skipped conversation_id=%s reason=deep_read_images "
                "source_count=%s deep_read_image_count=%s",
                conversation_id,
                len(attachment_visual_sources),
                len(deep_read_blocks),
            )
            preverified_image_blocks = {}
        elif attachment_visual_sources and visual_preflight_allowed:
            log_memory_snapshot("pdf_visual_preflight_started", conversation_id=conversation_id)
            preflight_deadline = time.monotonic() + max(
                0.5, float(settings.pdf_attachment_visual_preflight_budget_seconds))
            if progress:
                progress("visual_planning", 0, min(len(attachment_visual_sources), 3))
            attachment_visual_candidates = await service._extract_attachment_visual_candidates(
                attachment_visual_sources,
                conversation_id,
                model_client=service.client,
                use_paper_visual_planner=should_auto_explain_paper,
                on_progress=progress,
            )
            if progress and attachment_visual_candidates:
                progress("visual_understanding", 0, min(len(attachment_visual_candidates), 4))
            preverified_image_blocks = await service.output_image_service.prepare_attachment_image_blocks(
                candidates=attachment_visual_candidates,
                user_msg=last_user_msg,
                conversation_id=conversation_id,
                model_client=service.client,
                deadline=preflight_deadline,
                on_progress=progress,
            )
            log_memory_snapshot("pdf_visual_preflight_completed", conversation_id=conversation_id)
        elif attachment_visual_sources:
            logger.info(
                "visual.attachment_preflight_skipped conversation_id=%s reason=policy_gate source_count=%s",
                conversation_id,
                len(attachment_visual_sources),
            )
            preverified_image_blocks = {}
        if preverified_image_blocks is None:
            if visual_preflight_allowed:
                preverified_image_blocks = await service.output_image_service.prepare_preflight_image_blocks(
                    visual_answer_service=service.visual_answer_service,
                    user_msg=last_user_msg,
                    response_policy=response_policy,
                    existing_web_results=run_state.web_search_results,
                    tool_registry=service.tool_registry,
                    tool_budget=run_state.tool_budget,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    model_client=service.client,
                    turn_plan=turn_plan if turn_plan_enabled else None,
                )
            else:
                logger.info(
                    "visual.preflight_blocking_skipped conversation_id=%s trigger=%s visual_support=%s explicit_visual=%s known_affordance=%s",
                    conversation_id,
                    visual_preflight_decision.trigger,
                    visual_preflight_decision.visual_support,
                    visual_preflight_decision.explicit_visual_request,
                    visual_preflight_decision.known_visual_affordance,
                )
                preverified_image_blocks = {}
        if deep_read_blocks:
            # Zoom crops the reader inspected come first; the regular PDF visuals follow.
            preverified_image_blocks = {**deep_read_blocks, **(preverified_image_blocks or {})}
        logger.info(
            "visual.preverified_inventory_ready conversation_id=%s available_image_count=%s has_attachment_visual_sources=%s",
            conversation_id,
            len(preverified_image_blocks),
            bool(attachment_visual_sources),
        )
        trace.mark("visual_preflight_finished")
        final_messages = service._add_verified_visual_instruction(
            final_messages,
            preverified_image_blocks,
            response_policy=response_policy,
        )

    effective_max_tokens = max_tokens
    if policy in ["PROBE_UNDERSTANDING", "SUGGEST_ACTION"]:
        effective_max_tokens = 1500
    elif (use_rag or use_web_search) and max_tokens == 2048:
        effective_max_tokens = 2500

    if force_think:
        effective_max_tokens = 3200
    elif capabilities.max_answer_tokens is not None:
        # Coach turns are a few sentences; the cap stops report-length answers
        # while leaving room for a direct answer to an information request.
        effective_max_tokens = min(effective_max_tokens, capabilities.max_answer_tokens)
    if response_mode == "voice":
        effective_max_tokens = min(effective_max_tokens, 420)
        logger.info(
            "orchestration.voice_token_budget_applied conversation_id=%s max_tokens=%s",
            conversation_id,
            effective_max_tokens,
        )


    return final_messages, effective_max_tokens, max_image_slots, preverified_image_blocks


async def _apply_deep_read(service, final_messages, *, conversation_id, last_user_msg,
                           attachment_visual_sources, attachments, progress, trace):
    """Run PDF圖文精讀, append its notes and prepare zoom crops as answer images.

    Returns:
        ``(messages, image_blocks)``. On any failure the messages are unchanged
        and no blocks are returned, so the turn continues on the normal path.
    """
    from services.agent_harness.cache import shared_deep_read_cache
    from services.orchestration.deep_read import build_deep_read_instruction, run_deep_read, select_deep_read_source

    source, pdf_count = select_deep_read_source(attachment_visual_sources, attachments)
    if source is None:
        logger.info("deep_read.fallback conversation_id=%s reason=no_pdf_bytes", conversation_id)
        return final_messages, {}
    trace.mark("deep_read_started")
    run = await run_deep_read(
        service.client, conversation_id=conversation_id, last_user_msg=last_user_msg,
        source=source, settings=settings, progress=progress, cache=shared_deep_read_cache(settings),
    )
    trace.mark("deep_read_finished")
    if run is None:
        return final_messages, {}
    instruction = build_deep_read_instruction(run.outcome, pdf_count=pdf_count)
    for message in final_messages:
        if message.get("role") == "system" and isinstance(message.get("content"), str):
            message["content"] = f'{message["content"]}\n\n{instruction}'
            break
    else:
        final_messages.insert(0, {"role": "system", "content": instruction})
    blocks = await _deep_read_image_blocks(service, run.candidates, conversation_id=conversation_id,
                                           last_user_msg=last_user_msg)
    return final_messages, blocks


async def _deep_read_image_blocks(service, candidates, *, conversation_id, last_user_msg):
    """Turn zoom crops into verified answer image blocks; never fails the turn."""
    if not candidates or not settings.enable_visual_preflight:
        return {}
    started = time.monotonic()
    try:
        blocks = await service.output_image_service.prepare_attachment_image_blocks(
            candidates=candidates, user_msg=last_user_msg, conversation_id=conversation_id,
            model_client=service.client,
            deadline=started + max(0.5, float(settings.pdf_attachment_visual_preflight_budget_seconds)),
        )
    except Exception as exc:
        logger.warning("agent_harness.answer_images_failed conversation_id=%s reason=%s",
                       conversation_id, type(exc).__name__)
        return {}
    logger.info("agent_harness.answer_images_prepared conversation_id=%s image_count=%s elapsed_ms=%s",
                conversation_id, len(blocks), int((time.monotonic() - started) * 1000))
    return blocks
