import { beforeEach, describe, expect, it, vi } from 'vitest';
import { authenticatedFetch } from '@/services/authenticatedFetch';
import { clearNextStepState, fetchNextStep, sendNextStepAdopted } from '@/services/nextStep';

vi.mock('@/services/authenticatedFetch', () => ({ authenticatedFetch: vi.fn() }));
vi.mock('@/utils/logger', () => ({ logger: { info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response;

const action = { category: 'SWITCH_APPROACH', text: 't', message: 'm', state: 'GIVING_UP' };

describe('nextStep service', () => {
  beforeEach(() => {
    vi.mocked(authenticatedFetch).mockReset();
  });

  it('reads a valid action and sends the answer age with slack', async () => {
    vi.mocked(authenticatedFetch).mockResolvedValue(ok({ suggestion: action }));
    await expect(fetchNextStep('conv-1', 4)).resolves.toEqual(action);
    expect(String(vi.mocked(authenticatedFetch).mock.calls[0][0])).toContain('/api/v1/next-step?conversation_id=conv-1&max_age=5.0');
  });

  it('never asks for more than the backend allows (a throttled background tab)', async () => {
    vi.mocked(authenticatedFetch).mockResolvedValue(ok({ suggestion: null }));
    await fetchNextStep('conv-1', 900);
    expect(String(vi.mocked(authenticatedFetch).mock.calls[0][0])).toContain('max_age=300.0');
  });

  it.each([
    ['null suggestion', ok({ suggestion: null })],
    ['unknown category', ok({ suggestion: { ...action, category: 'X' } })],
    ['missing message', ok({ suggestion: { ...action, message: undefined } })],
    ['the previous panel shape', ok({ suggestion: { state: '', recommended: 'TRY_YOURSELF', options: [action] } })],
    ['http error', { ok: false, status: 500, json: async () => ({}) } as Response],
  ])('fails soft on %s', async (_name, response) => {
    vi.mocked(authenticatedFetch).mockResolvedValue(response);
    await expect(fetchNextStep('conv-1', 4)).resolves.toBeNull();
  });

  it('fails soft when the network throws', async () => {
    vi.mocked(authenticatedFetch).mockImplementation(async () => { throw new TypeError('offline'); });
    await expect(fetchNextStep('conv-1', 4)).resolves.toBeNull();
  });

  it('sends feedback with labels only and swallows errors', async () => {
    vi.mocked(authenticatedFetch).mockImplementation(async () => { throw new Error('x'); });
    sendNextStepAdopted('conv-1', { category: 'MOVE_FORWARD', state: 'MASTERY' });
    const [, init] = vi.mocked(authenticatedFetch).mock.calls[0];
    expect(JSON.parse(String(init?.body))).toEqual({ conversation_id: 'conv-1', category: 'MOVE_FORWARD', state: 'MASTERY', action: 'adopted' });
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
