import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NEXT_STEP_REFRESH_DELAYS_MS, useNextStep } from '@/hooks/useNextStep';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, sendNextStepFeedback, type NextStepSuggestion } from '@/services/nextStep';

vi.mock('@/services/nextStep', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/services/nextStep')>(),
  fetchNextStep: vi.fn(),
  sendNextStepFeedback: vi.fn(),
}));

const panel: NextStepSuggestion = {
  state: 'TINKERING',
  recommended: 'TRY_YOURSELF',
  options: [
    { category: 'TRY_YOURSELF', text: '自己試一題「先驗機率」的練習', prefill: '出一題「先驗機率」的練習題給我，先不要給答案。' },
    { category: 'SWITCH_APPROACH', text: '換個方式，用更基礎的例子重講「先驗機率」', prefill: '可以用更基礎的例子，重新講一次「先驗機率」嗎？' },
    { category: 'MOVE_FORWARD', text: '做一題檢核，確認真的懂了「先驗機率」', prefill: '出一題檢核題，確認我真的懂了「先驗機率」。' },
  ],
};

async function finishTurn(waitMs = NEXT_STEP_REFRESH_DELAYS_MS[1]) {
  act(() => useChatStore.setState({ isStreaming: true }));
  act(() => useChatStore.setState({ isStreaming: false }));
  await act(async () => { await vi.advanceTimersByTimeAsync(waitMs); });
}

describe('useNextStep', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    vi.mocked(fetchNextStep).mockResolvedValue(panel);
    useChatStore.setState({ isStreaming: false, composerDraft: null });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows the panel after every answer, reading once per answer when it is ready', async () => {
    const { result } = renderHook(() => useNextStep('conv-1', true));
    expect(fetchNextStep).not.toHaveBeenCalled();
    for (let turn = 1; turn <= 2; turn += 1) {
      await finishTurn();
      expect(result.current.suggestion).toEqual(panel);
      expect(fetchNextStep).toHaveBeenCalledTimes(turn);
    }
    expect(fetchNextStep).toHaveBeenLastCalledWith('conv-1', NEXT_STEP_REFRESH_DELAYS_MS[0] / 1000);
  });

  it('reads again on the second delay when nothing is staged yet', async () => {
    vi.mocked(fetchNextStep).mockResolvedValueOnce(null);
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await finishTurn();
    expect(fetchNextStep).toHaveBeenCalledTimes(2);
    expect(result.current.suggestion).toEqual(panel);
  });

  it('never calls the API when disabled', async () => {
    renderHook(() => useNextStep('conv-1', false));
    await finishTurn();
    expect(fetchNextStep).not.toHaveBeenCalled();
  });

  it('choosing any option prefills the composer, logs that option and closes the panel', async () => {
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await finishTurn();
    act(() => result.current.choose(panel.options[2]));
    expect(useChatStore.getState().composerDraft).toBe(panel.options[2].prefill);
    expect(sendNextStepFeedback).toHaveBeenCalledWith('conv-1', { category: 'MOVE_FORWARD', state: 'TINKERING' }, 'adopted');
    expect(result.current.suggestion).toBeNull();
  });

  it('dismissing logs the recommended option, closes the panel and does not read again', async () => {
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await finishTurn(NEXT_STEP_REFRESH_DELAYS_MS[0]);
    act(() => result.current.dismiss());
    await act(async () => { await vi.advanceTimersByTimeAsync(NEXT_STEP_REFRESH_DELAYS_MS[1]); });
    expect(sendNextStepFeedback).toHaveBeenCalledWith('conv-1', { category: 'TRY_YOURSELF', state: 'TINKERING' }, 'dismissed');
    expect(result.current.suggestion).toBeNull();
    expect(fetchNextStep).toHaveBeenCalledTimes(1);
  });

  it('a new turn and a conversation switch remove the panel', async () => {
    const { result, rerender } = renderHook(({ id }) => useNextStep(id, true), { initialProps: { id: 'conv-1' } });
    await finishTurn();
    act(() => useChatStore.setState({ isStreaming: true }));
    expect(result.current.suggestion).toBeNull();
    await finishTurn();
    expect(result.current.suggestion).toEqual(panel);
    rerender({ id: 'conv-2' });
    expect(result.current.suggestion).toBeNull();
  });

  it('ignores a read that resolves after the learner switched conversation', async () => {
    let resolve: (value: NextStepSuggestion) => void = () => {};
    vi.mocked(fetchNextStep).mockReturnValue(new Promise((done) => { resolve = done; }));
    const { result, rerender } = renderHook(({ id }) => useNextStep(id, true), { initialProps: { id: 'conv-1' } });
    await finishTurn(NEXT_STEP_REFRESH_DELAYS_MS[0]);
    rerender({ id: 'conv-2' });
    await act(async () => { resolve(panel); });
    expect(result.current.suggestion).toBeNull();
  });
});
