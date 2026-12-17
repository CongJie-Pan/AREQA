/**
 * Recommended next-step action client.
 *
 * The action is an optional hint: every failure resolves to `null` (or is
 * ignored) so chat never depends on it. Logs carry only labels, never its text.
 */

import { authenticatedFetch } from '@/services/authenticatedFetch';
import { logger } from '@/utils/logger';

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000';

export type NextStepCategory = 'SWITCH_APPROACH' | 'TRY_YOURSELF' | 'MOVE_FORWARD';
/** The learning action recommended for one answer; `message` is what choosing it sends. */
export interface NextStepAction {
  category: NextStepCategory;
  text: string;
  message: string;
  state: string;
}

const CATEGORIES = new Set<unknown>(['SWITCH_APPROACH', 'TRY_YOURSELF', 'MOVE_FORWARD']);
/** Slack for the gap between the stream's last event and the browser noticing it. */
const AGE_SLACK_SECONDS = 1;
const MAX_AGE_SECONDS = 60;

function normalizeAction(payload: unknown): NextStepAction | null {
  const raw = (payload as { suggestion?: Partial<NextStepAction> | null } | null)?.suggestion;
  if (!raw || !CATEGORIES.has(raw.category)) return null;
  const { category, text, message, state } = raw;
  if (typeof text !== 'string' || !text || typeof message !== 'string' || !message) return null;
  return { category: category as NextStepCategory, text, message, state: typeof state === 'string' ? state : '' };
}

/** `secondsSinceAnswer` lets the backend drop an action staged for an earlier answer. */
export async function fetchNextStep(conversationId: string, secondsSinceAnswer: number): Promise<NextStepAction | null> {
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
    return normalizeAction(await response.json());
  } catch (error) {
    logger.warn('next_step.fetch_failed', { reason: error instanceof Error ? error.name : 'unknown' });
    return null;
  }
}

/** Record that the learner chose the action; labels only, never its text. */
export function sendNextStepAdopted(conversationId: string, action: Pick<NextStepAction, 'category' | 'state'>): void {
  void authenticatedFetch(`${BACKEND_URL}/api/v1/next-step/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      conversation_id: conversationId,
      category: action.category,
      state: action.state,
      action: 'adopted',
    }),
  }).catch(() => {
    // Feedback is analytics only; losing it must not surface to the learner.
  });
}

/** Drop the conversation's next-step state after the conversation itself is deleted. */
export function clearNextStepState(conversationId: string): void {
  void authenticatedFetch(
    `${BACKEND_URL}/api/v1/next-step?${new URLSearchParams({ conversation_id: conversationId }).toString()}`,
    { method: 'DELETE' },
  ).catch(() => {
    // Keys also expire on their own (7-day TTL).
  });
}
