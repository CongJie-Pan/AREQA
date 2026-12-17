import { describe, expect, it } from 'vitest';
import { disabledRuntimeFeatureFlags, normalizeRuntimeFeatureFlags } from '@/config/features';

describe('runtime feature flags: next-step suggestion', () => {
  it('fails closed by default and for anything but literal true', () => {
    expect(disabledRuntimeFeatureFlags.nextStepSuggestion).toBe(false);
    expect(normalizeRuntimeFeatureFlags({}).nextStepSuggestion).toBe(false);
    expect(normalizeRuntimeFeatureFlags({ nextStepSuggestion: 'true' }).nextStepSuggestion).toBe(false);
    expect(normalizeRuntimeFeatureFlags(null).nextStepSuggestion).toBe(false);
  });

  it('enables only on a literal true from the backend', () => {
    expect(normalizeRuntimeFeatureFlags({ nextStepSuggestion: true, conversationHistoryDebugLogs: false })).toEqual({
      conversationHistoryDebugLogs: false,
      nextStepSuggestion: true,
    });
  });
});
