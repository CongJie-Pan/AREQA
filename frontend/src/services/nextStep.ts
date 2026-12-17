/**
 * Next-step suggestion panel client.
 *
 * The panel is an optional hint: every failure resolves to `null` (or is
 * ignored) so chat never depends on it. Logs carry only labels, never panel text.
 */

import { authenticatedFetch } from '@/services/authenticatedFetch';
import { logger } from '@/utils/logger';

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

export type NextStepCategory = 'SWITCH_APPROACH' | 'TRY_YOURSELF' | 'MOVE_FORWARD';
export type NextStepAction = 'adopted' | 'dismissed';

/** One choice in the panel; `prefill` goes to the composer and is never sent automatically. */
export interface NextStepOption {
  category: NextStepCategory;
  text: string;
  prefill: string;
}

export interface NextStepSuggestion {
  state: string;
  recommended: NextStepCategory;
  options: NextStepOption[];
}

const CATEGORIES = new Set<unknown>(['SWITCH_APPROACH', 'TRY_YOURSELF', 'MOVE_FORWARD']);
/** Slack for the gap between the stream's last event and the browser noticing it. */
const AGE_SLACK_SECONDS = 1;
const MAX_AGE_SECONDS = 60;

function isOption(value: unknown): value is NextStepOption {
  const option = value as Partial<NextStepOption> | null;
  return Boolean(option && CATEGORIES.has(option.category)
    && typeof option.text === 'string' && option.text
    && typeof option.prefill === 'string' && option.prefill);
}

function normalizeSuggestion(payload: unknown): NextStepSuggestion | null {
  const raw = (payload as { suggestion?: Partial<NextStepSuggestion> | null } | null)?.suggestion;
  if (!raw || !CATEGORIES.has(raw.recommended) || !Array.isArray(raw.options)) return null;
  const options = raw.options.filter(isOption);
  if (options.length === 0) return null;
  return {
    state: typeof raw.state === 'string' ? raw.state : '',
    recommended: raw.recommended as NextStepCategory,
    options,
  };
}

/** `secondsSinceAnswer` lets the backend drop a panel staged for an earlier answer. */
export async function fetchNextStep(conversationId: string, secondsSinceAnswer: number): Promise<NextStepSuggestion | null> {
  try {
    const maxAge = Math.min(MAX_AGE_SECONDS, secondsSinceAnswer + AGE_SLACK_SECONDS);
    const params = new URLSearchParams({ conversation_id: conversationId, max_age: maxAge.toFixed(1) });
    const response = await authenticatedFetch(`${BACKEND_URL}/api/v1/next-step?${params.toString()}`, {
      cache: 'no-store',
    });
    if (!response.ok) {
      logger.warn('next_step.fetch_failed', { status: response.status });
      return null;
    }
    return normalizeSuggestion(await response.json());
  } catch (error) {
    logger.warn('next_step.fetch_failed', { reason: error instanceof Error ? error.name : 'unknown' });
    return null;
  }
}

export function sendNextStepFeedback(
  conversationId: string,
  choice: { category: NextStepCategory; state: string },
  action: NextStepAction,
): void {
  void authenticatedFetch(`${BACKEND_URL}/api/v1/next-step/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      conversation_id: conversationId,
      category: choice.category,
      state: choice.state,
      action,
    }),
  }).catch(() => {
    // Losing feedback only skips a log line or a cooldown; it must not surface to the learner.
  });
}

/** Drop the conversation's panel state after the conversation itself is deleted. */
export function clearNextStepState(conversationId: string): void {
  void authenticatedFetch(
    `${BACKEND_URL}/api/v1/next-step?${new URLSearchParams({ conversation_id: conversationId }).toString()}`,
    { method: 'DELETE' },
  ).catch(() => {
    // Keys also expire on their own (7-day TTL).
  });
}
