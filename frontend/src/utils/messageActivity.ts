/**
 * PDF圖文精讀 activity: the steps a deep read took, kept with the answer.
 *
 * Entries hold action codes, page numbers, counts and durations only, never
 * page text, notes or images, so they are safe to sync and small (about 70
 * bytes each, at most 24 per answer; the database enforces the same cap).
 */
import type { MessageActivityEntry } from '@/database/schema';
import type { TurnProgressEntry } from '@/store/chat/types';

export const MAX_ACTIVITY_ENTRIES = 24;

const ACTIONS: ReadonlySet<MessageActivityEntry['action']> = new Set(['outline', 'view', 'zoom', 'text', 'notes']);

function positiveInt(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : undefined;
}

/**
 * Keep only well-formed activity entries from synced or streamed data.
 *
 * Unknown actions and any extra fields (for example text) are dropped, pages
 * keep at most two positive integers, and the list is capped at 24 entries.
 */
export function normalizeActivity(value: unknown): MessageActivityEntry[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const entries: MessageActivityEntry[] = [];
  for (const raw of value) {
    if (entries.length >= MAX_ACTIVITY_ENTRIES) break;
    if (!raw || typeof raw !== 'object') continue;
    const item = raw as Record<string, unknown>;
    if (!ACTIONS.has(item.action as MessageActivityEntry['action'])) continue;
    const entry: MessageActivityEntry = { action: item.action as MessageActivityEntry['action'] };
    if (Array.isArray(item.pages)) {
      const pages = item.pages.filter((page): page is number => Number.isInteger(page) && page > 0).slice(0, 2);
      if (pages.length) entry.pages = pages;
    }
    const current = positiveInt(item.current);
    const total = positiveInt(item.total);
    const durationMs = positiveInt(item.durationMs);
    if (current !== undefined) entry.current = current;
    if (total !== undefined) entry.total = total;
    if (durationMs !== undefined) entry.durationMs = durationMs;
    entries.push(entry);
  }
  return entries.length ? entries : undefined;
}

/**
 * Snapshot the deep-read steps of a finished turn.
 *
 * Args:
 *   steps: The live progress steps, oldest first.
 *   endedAt: Client time (ms) when the answer finished.
 *
 * Returns:
 *   Activity entries with each step's duration, or undefined for turns that
 *   did not run PDF圖文精讀.
 */
export function activityFromProgress(steps: TurnProgressEntry[], endedAt: number): MessageActivityEntry[] | undefined {
  const entries: MessageActivityEntry[] = [];
  steps.forEach((step, index) => {
    if (step.step !== 'deep_reading' || !step.action) return;
    const nextStart = steps[index + 1]?.startedAt ?? endedAt;
    entries.push({
      action: step.action,
      ...(step.pages?.length ? { pages: step.pages } : {}),
      ...(step.current !== undefined ? { current: step.current } : {}),
      ...(step.total !== undefined ? { total: step.total } : {}),
      durationMs: Math.max(0, nextStart - step.startedAt),
    });
  });
  return normalizeActivity(entries);
}

/** Totals for the summary line: pages seen as images, zoom count and seconds spent. */
export function summarizeActivity(activity: MessageActivityEntry[]): { pages: number; zooms: number; seconds: number } {
  // Every frame reports pages seen so far; a cached follow-up has no "view"
  // frame but still reports the coverage carried over from earlier turns.
  const pages = Math.max(0, ...activity.map((entry) => entry.current ?? 0));
  const zooms = activity.filter((entry) => entry.action === 'zoom').length;
  const seconds = Math.round(activity.reduce((sum, entry) => sum + (entry.durationMs ?? 0), 0) / 1000);
  return { pages, zooms, seconds };
}

/** Rebuild progress entries from saved activity for the summary view. */
export function activityToProgress(activity: MessageActivityEntry[]): TurnProgressEntry[] {
  return activity.map((entry) => ({ step: 'deep_reading', ...entry, startedAt: 0 }));
}
