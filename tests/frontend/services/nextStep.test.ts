import { beforeEach, describe, expect, it, vi } from 'vitest';
import { authenticatedFetch } from '@/services/authenticatedFetch';
import { clearNextStepState, fetchNextStep, sendNextStepFeedback } from '@/services/nextStep';

vi.mock('@/services/authenticatedFetch', () => ({ authenticatedFetch: vi.fn() }));
vi.mock('@/utils/logger', () => ({ logger: { info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response;

describe('nextStep service', () => {
  beforeEach(() => {
    vi.mocked(authenticatedFetch).mockReset();
  });

  it('reads a valid suggestion with auto/manual query params', async () => {
    const suggestion = { category: 'SWITCH_APPROACH', text: 't', prefill: 'p', state: 'GIVING_UP' };
    vi.mocked(authenticatedFetch).mockResolvedValue(ok({ suggestion }));
    await expect(fetchNextStep('conv-1', true)).resolves.toEqual(suggestion);
    expect(String(vi.mocked(authenticatedFetch).mock.calls[0][0])).toContain('/api/v1/next-step?conversation_id=conv-1&manual=true');
  });

  it.each([
    ['null suggestion', ok({ suggestion: null })],
    ['unknown category', ok({ suggestion: { category: 'X', text: 't', prefill: 'p' } })],
    ['missing prefill', ok({ suggestion: { category: 'TRY_YOURSELF', text: 't' } })],
    ['http error', { ok: false, status: 500, json: async () => ({}) } as Response],
  ])('fails soft on %s', async (_name, response) => {
    vi.mocked(authenticatedFetch).mockResolvedValue(response);
    await expect(fetchNextStep('conv-1')).resolves.toBeNull();
  });

  it('fails soft when the network throws', async () => {
    vi.mocked(authenticatedFetch).mockImplementation(async () => { throw new TypeError('offline'); });
    await expect(fetchNextStep('conv-1')).resolves.toBeNull();
  });

  it('sends feedback with labels only and swallows errors', async () => {
    vi.mocked(authenticatedFetch).mockImplementation(async () => { throw new Error('x'); });
    sendNextStepFeedback('conv-1', { category: 'MOVE_FORWARD', state: 'MASTERY' }, 'dismissed');
    const [, init] = vi.mocked(authenticatedFetch).mock.calls[0];
    expect(JSON.parse(String(init?.body))).toEqual({ conversation_id: 'conv-1', category: 'MOVE_FORWARD', state: 'MASTERY', action: 'dismissed' });
    await Promise.resolve();
  });

  it('clears server state with DELETE', () => {
    vi.mocked(authenticatedFetch).mockResolvedValue(ok({ status: 'ok' }));
    clearNextStepState('conv-1');
    const [url, init] = vi.mocked(authenticatedFetch).mock.calls[0];
    expect(String(url)).toContain('/api/v1/next-step?conversation_id=conv-1');
    expect(init?.method).toBe('DELETE');
  });
});
