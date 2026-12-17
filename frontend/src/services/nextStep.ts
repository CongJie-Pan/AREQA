/**
 * Next-step suggestion card client.
 *
 * The card is an optional hint: every failure resolves to `null` (or is
 * ignored) so chat never depends on it. Logs carry only labels, never card text.
 */

import { authenticatedFetch } from '@/services/authenticatedFetch';
import { logger } from '@/utils/logger';

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

export type NextStepCategory = 'SWITCH_APPROACH' | 'TRY_YOURSELF' | 'MOVE_FORWARD';
export type NextStepAction = 'adopted' | 'dismissed';

export interface NextStepSuggestion {
  category: NextStepCategory;
  text: string;
  prefill: string;
  state: string;
}

const CATEGORIES = new Set<NextStepCategory>(['SWITCH_APPROACH', 'TRY_YOURSELF', 'MOVE_FORWARD']);

function normalizeSuggestion(payload: unknown): NextStepSuggestion | null {
  const raw = (payload as { suggestion?: unknown } | null)?.suggestion as Record<string, unknown> | null | undefined;
  if (!raw || typeof raw !== 'object') return null;
  const { category, text, prefill, state } = raw;
  if (typeof category !== 'string' || !CATEGORIES.has(category as NextStepCategory)) return null;
  if (typeof text !== 'string' || !text || typeof prefill !== 'string' || !prefill) return null;
  return { category: category as NextStepCategory, text, prefill, state: typeof state === 'string' ? state : '' };
}

export async function fetchNextStep(conversationId: string, manual = false): Promise<NextStepSuggestion | null> {
  try {
    const params = new URLSearchParams({ conversation_id: conversationId, manual: String(manual) });
    const response = await authenticatedFetch(`${BACKEND_URL}/api/v1/next-step?${params.toString()}`, {
      cache: 'no-store',
    });
    if (!response.ok) {
      logger.warn('next_step.fetch_failed', { status: response.status, manual });
      return null;
    }
    return normalizeSuggestion(await response.json());
  } catch (error) {
    logger.warn('next_step.fetch_failed', { reason: error instanceof Error ? error.name : 'unknown', manual });
    return null;
  }
}

export function sendNextStepFeedback(
  conversationId: string,
  suggestion: Pick<NextStepSuggestion, 'category' | 'state'>,
  action: NextStepAction,
): void {
  void authenticatedFetch(`${BACKEND_URL}/api/v1/next-step/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      conversation_id: conversationId,
      category: suggestion.category,
      state: suggestion.state,
      action,
    }),
  }).catch(() => {
    // Feedback is analytics only; losing it must not surface to the learner.
  });
}

/** Drop the conversation's card state after the conversation itself is deleted. */
export function clearNextStepState(conversationId: string): void {
  void authenticatedFetch(
    `${BACKEND_URL}/api/v1/next-step?${new URLSearchParams({ conversation_id: conversationId }).toString()}`,
    { method: 'DELETE' },
  ).catch(() => {
    // Keys also expire on their own (7-day TTL).
  });
}
