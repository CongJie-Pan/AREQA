'use client';

/**
 * Load the recommended learning action for the latest answer of one conversation.
 *
 * The backend evaluates the learner state while the answer streams, so the
 * action is usually ready when streaming ends. Later reads cover short answers
 * that finish before the evaluation does. Failures show nothing.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, sendNextStepAdopted, type NextStepAction } from '@/services/nextStep';

export const NEXT_STEP_REFRESH_DELAYS_MS = [0, 1_500, 4_000, 9_000];

export interface UseNextStepResult {
  action: NextStepAction | null;
  recordAdopted: () => void;
}

export function useNextStep(conversationId: string | null, enabled: boolean): UseNextStepResult {
  const [action, setAction] = useState<NextStepAction | null>(null);
  const isStreaming = useChatStore((store) => store.isStreaming);
  const wasStreamingRef = useRef(isStreaming);
  const turnStartedAtRef = useRef(0);

  useEffect(() => {
    const finished = wasStreamingRef.current && !isStreaming;
    if (isStreaming && !wasStreamingRef.current) turnStartedAtRef.current = Date.now();
    wasStreamingRef.current = isStreaming;
    if (!finished || !enabled || !conversationId) return;
    let settled = false;
    const load = async () => {
      if (settled) return;
      const next = await fetchNextStep(conversationId, (Date.now() - turnStartedAtRef.current) / 1000);
      if (settled || !next) return;
      settled = true;
      setAction(next);
    };
    const timers = NEXT_STEP_REFRESH_DELAYS_MS.map((delay) => window.setTimeout(() => void load(), delay));
    return () => {
      settled = true;
      timers.forEach((timer) => window.clearTimeout(timer));
      // An action belongs to one answer: the next turn or a conversation switch removes it.
      setAction(null);
    };
  }, [conversationId, enabled, isStreaming]);

  const recordAdopted = useCallback(() => {
    if (action && conversationId) sendNextStepAdopted(conversationId, action);
  }, [action, conversationId]);

  return { action, recordAdopted };
}
