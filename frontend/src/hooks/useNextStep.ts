'use client';

/**
 * Show the next-step panel for one conversation after each answer.
 *
 * The backend stages a panel after the EDF evaluation that follows each answer,
 * so it is read a few seconds after streaming ends (same pattern as
 * useTopicCard). Failures show nothing.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useChatStore } from '@/store/chat';
import {
  fetchNextStep,
  sendNextStepFeedback,
  type NextStepOption,
  type NextStepSuggestion,
} from '@/services/nextStep';

/** EDF runs in the job worker after the answer; it usually lands within a few seconds. */
export const NEXT_STEP_REFRESH_DELAYS_MS = [4_000, 10_000];

export interface UseNextStepResult {
  suggestion: NextStepSuggestion | null;
  choose: (option: NextStepOption) => void;
  dismiss: () => void;
}

export function useNextStep(conversationId: string | null, enabled: boolean): UseNextStepResult {
  const [suggestion, setSuggestion] = useState<NextStepSuggestion | null>(null);
  const isStreaming = useChatStore((store) => store.isStreaming);
  const setComposerDraft = useChatStore((store) => store.setComposerDraft);
  const wasStreamingRef = useRef(isStreaming);

  useEffect(() => {
    const finished = wasStreamingRef.current && !isStreaming;
    wasStreamingRef.current = isStreaming;
    if (!finished || !enabled || !conversationId) return;
    const finishedAt = Date.now();
    let settled = false;
    const load = async () => {
      if (settled) return;
      const next = await fetchNextStep(conversationId, (Date.now() - finishedAt) / 1000);
      if (settled || !next) return;
      settled = true;
      setSuggestion(next);
    };
    const timers = NEXT_STEP_REFRESH_DELAYS_MS.map((delay) => window.setTimeout(() => void load(), delay));
    return () => {
      settled = true;
      timers.forEach((timer) => window.clearTimeout(timer));
      // A panel belongs to one answer: the next turn or a conversation switch removes it.
      setSuggestion(null);
    };
  }, [conversationId, enabled, isStreaming]);

  const choose = useCallback((option: NextStepOption) => {
    if (!suggestion || !conversationId) return;
    // Prefill only; sending stays the learner's decision.
    setComposerDraft(option.prefill);
    sendNextStepFeedback(conversationId, { category: option.category, state: suggestion.state }, 'adopted');
    setSuggestion(null);
  }, [conversationId, setComposerDraft, suggestion]);

  const dismiss = useCallback(() => {
    if (!suggestion || !conversationId) return;
    sendNextStepFeedback(conversationId, { category: suggestion.recommended, state: suggestion.state }, 'dismissed');
    setSuggestion(null);
  }, [conversationId, suggestion]);

  return { suggestion, choose, dismiss };
}
