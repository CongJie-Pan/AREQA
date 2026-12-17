'use client';

/**
 * Load the recommended learning action for the latest answer of one conversation.
 *
 * The backend stages an action after the EDF evaluation that follows each
 * answer, so it is read a few seconds after streaming ends (same pattern as
 * useTopicCard). Failures show nothing.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, sendNextStepAdopted, type NextStepAction } from '@/services/nextStep';

/** EDF runs in the job worker after the answer; it usually lands within a few seconds. */
export const NEXT_STEP_REFRESH_DELAYS_MS = [4_000, 10_000];

export interface UseNextStepResult {
  action: NextStepAction | null;
  recordAdopted: () => void;
}

export function useNextStep(conversationId: string | null, enabled: boolean): UseNextStepResult {
  const [action, setAction] = useState<NextStepAction | null>(null);
  const isStreaming = useChatStore((store) => store.isStreaming);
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
