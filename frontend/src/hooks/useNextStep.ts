'use client';

/**
 * Read the next-step suggestion card for one conversation.
 *
 * The backend stages a card after the EDF evaluation that follows each answer,
 * so the card is read a few seconds after streaming ends (same pattern as
 * useTopicCard). The learner can also ask on demand. Failures show nothing.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useChatStore } from '@/store/chat';
import {
  fetchNextStep,
  sendNextStepFeedback,
  type NextStepSuggestion,
} from '@/services/nextStep';

/** EDF runs in the job worker after the answer; it usually lands within a few seconds. */
export const NEXT_STEP_REFRESH_DELAYS_MS = [4_000, 10_000];

export interface UseNextStepResult {
  suggestion: NextStepSuggestion | null;
  /** True after a manual request that found nothing to suggest. */
  showNoSuggestion: boolean;
  isRequesting: boolean;
  requestManual: () => Promise<void>;
  adopt: () => void;
  dismiss: () => void;
}

export function useNextStep(conversationId: string | null, enabled: boolean): UseNextStepResult {
  const [suggestion, setSuggestion] = useState<NextStepSuggestion | null>(null);
  const [showNoSuggestion, setShowNoSuggestion] = useState(false);
  const [isRequesting, setIsRequesting] = useState(false);
  const requestRef = useRef(0);
  const isStreaming = useChatStore((store) => store.isStreaming);
  const setComposerDraft = useChatStore((store) => store.setComposerDraft);
  const wasStreamingRef = useRef(isStreaming);
  const suggestionRef = useRef<NextStepSuggestion | null>(null);
  useEffect(() => {
    suggestionRef.current = suggestion;
  }, [suggestion]);

  // Reset whenever the conversation changes or the feature turns off.
  useEffect(() => {
    requestRef.current += 1;
    setSuggestion(null);
    setShowNoSuggestion(false);
  }, [conversationId, enabled]);

  // A new turn replaces any card left from the previous one.
  useEffect(() => {
    if (isStreaming) {
      requestRef.current += 1;
      setSuggestion(null);
      setShowNoSuggestion(false);
    }
  }, [isStreaming]);

  const loadAuto = useCallback(() => {
    if (!enabled || !conversationId || suggestionRef.current) return;
    const request = ++requestRef.current;
    void fetchNextStep(conversationId, false).then((next) => {
      if (request !== requestRef.current || !next) return;
      // Update the ref now so a later timer in the same turn does not read again.
      suggestionRef.current = next;
      setSuggestion(next);
      setShowNoSuggestion(false);
    });
  }, [conversationId, enabled]);

  useEffect(() => {
    const finished = wasStreamingRef.current && !isStreaming;
    wasStreamingRef.current = isStreaming;
    if (!finished || !enabled || !conversationId) return;
    const timers = NEXT_STEP_REFRESH_DELAYS_MS.map((delay) => window.setTimeout(loadAuto, delay));
    return () => timers.forEach((timer) => window.clearTimeout(timer));
  }, [conversationId, enabled, isStreaming, loadAuto]);

  const requestManual = useCallback(async () => {
    if (!enabled || !conversationId) return;
    const request = ++requestRef.current;
    setIsRequesting(true);
    try {
      const next = await fetchNextStep(conversationId, true);
      if (request !== requestRef.current) return;
      setSuggestion(next);
      setShowNoSuggestion(!next);
    } finally {
      setIsRequesting(false);
    }
  }, [conversationId, enabled]);

  const adopt = useCallback(() => {
    const current = suggestionRef.current;
    if (!current || !conversationId) return;
    // Prefill only; sending stays the learner's decision.
    setComposerDraft(current.prefill);
    sendNextStepFeedback(conversationId, current, 'adopted');
    setSuggestion(null);
  }, [conversationId, setComposerDraft]);

  const dismiss = useCallback(() => {
    const current = suggestionRef.current;
    if (current && conversationId) sendNextStepFeedback(conversationId, current, 'dismissed');
    setSuggestion(null);
    setShowNoSuggestion(false);
  }, [conversationId]);

  return { suggestion, showNoSuggestion, isRequesting, requestManual, adopt, dismiss };
}
