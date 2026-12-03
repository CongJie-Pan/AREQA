import { describe, expect, it } from 'vitest';
import {
  MAX_ACTIVITY_ENTRIES, activityFromProgress, normalizeActivity, summarizeActivity,
} from '@/utils/messageActivity';
import type { TurnProgressEntry } from '@/store/chat/types';

describe('messageActivity', () => {
  it('snapshots only deep-read steps with their durations', () => {
    const steps: TurnProgressEntry[] = [
      { step: 'analyzing', startedAt: 0 },
      { step: 'deep_reading', action: 'outline', current: 0, total: 41, startedAt: 1000 },
      { step: 'deep_reading', action: 'view', current: 41, total: 41, pages: [37, 41], startedAt: 1500 },
      { step: 'deep_reading', action: 'zoom', current: 41, total: 41, pages: [29], startedAt: 25000 },
      { step: 'composing', startedAt: 29000 },
    ];
    expect(activityFromProgress(steps, 40000)).toEqual([
      { action: 'outline', current: 0, total: 41, durationMs: 500 },
      { action: 'view', pages: [37, 41], current: 41, total: 41, durationMs: 23500 },
      { action: 'zoom', pages: [29], current: 41, total: 41, durationMs: 4000 },
    ]);
    expect(activityFromProgress([{ step: 'composing', startedAt: 0 }], 10)).toBeUndefined();
  });

  it('drops unknown actions and text fields, bounds pages, and caps the list', () => {
    const many = Array.from({ length: 30 }, () => ({ action: 'zoom', pages: [3, 4, 5, -1], text: 'secret' }));
    const normalized = normalizeActivity([{ action: 'rm -rf' }, 'x', null, ...many]);
    expect(normalized).toHaveLength(MAX_ACTIVITY_ENTRIES);
    expect(normalized?.[0]).toEqual({ action: 'zoom', pages: [3, 4] });
    expect(normalizeActivity('not an array')).toBeUndefined();
    expect(normalizeActivity([{ action: 'bogus' }])).toBeUndefined();
  });

  it('counts pages carried over on a cached follow-up that has no view step', () => {
    expect(summarizeActivity([
      { action: 'outline', current: 41, total: 41, durationMs: 300 },
      { action: 'notes', current: 41, total: 41, durationMs: 19000 },
    ])).toEqual({ pages: 41, zooms: 0, seconds: 19 });
  });

  it('summarizes pages seen, zoom count and seconds', () => {
    expect(summarizeActivity([
      { action: 'view', current: 12, total: 41, durationMs: 9000 },
      { action: 'view', current: 41, total: 41, durationMs: 14000 },
      { action: 'zoom', pages: [29], durationMs: 4000 },
      { action: 'zoom', pages: [14], durationMs: 3600 },
    ])).toEqual({ pages: 41, zooms: 2, seconds: 31 });
  });
});
