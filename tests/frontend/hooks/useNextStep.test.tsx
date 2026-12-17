import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NEXT_STEP_REFRESH_DELAYS_MS, useNextStep } from '@/hooks/useNextStep';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, sendNextStepAdopted, type NextStepAction } from '@/services/nextStep';

vi.mock('@/services/nextStep', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/services/nextStep')>(),
  fetchNextStep: vi.fn(),
  sendNextStepAdopted: vi.fn(),
}));

const action: NextStepAction = {
  category: 'TRY_YOURSELF',
  text: '自己試一題「先驗機率」的練習',
  message: '出一題「先驗機率」的練習題給我，先不要給答案。',
  state: 'TINKERING',
};

async function finishTurn(waitMs = NEXT_STEP_REFRESH_DELAYS_MS[1], streamMs = 0) {
  act(() => useChatStore.setState({ isStreaming: true }));
  await act(async () => { await vi.advanceTimersByTimeAsync(streamMs); });
  act(() => useChatStore.setState({ isStreaming: false }));
  await act(async () => { await vi.advanceTimersByTimeAsync(waitMs); });
}

describe('useNextStep', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    vi.mocked(fetchNextStep).mockResolvedValue(action);
    useChatStore.setState({ isStreaming: false });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('loads the action as soon as each answer ends, and passes the age of the turn', async () => {
    const { result } = renderHook(() => useNextStep('conv-1', true));
    expect(fetchNextStep).not.toHaveBeenCalled();
    for (let turn = 1; turn <= 2; turn += 1) {
      await finishTurn(0, 20_000);
      expect(result.current.action).toEqual(action);
      expect(fetchNextStep).toHaveBeenCalledTimes(turn);
    }
    expect(fetchNextStep).toHaveBeenLastCalledWith('conv-1', 20);
  });

  it('reads again on the second delay when nothing is staged yet', async () => {
    vi.mocked(fetchNextStep).mockResolvedValueOnce(null);
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await finishTurn();
    expect(fetchNextStep).toHaveBeenCalledTimes(2);
    expect(result.current.action).toEqual(action);
  });

  it('never calls the API when disabled', async () => {
    renderHook(() => useNextStep('conv-1', false));
    await finishTurn();
    expect(fetchNextStep).not.toHaveBeenCalled();
  });

  it('records an adoption only while there is an action', async () => {
    const { result } = renderHook(() => useNextStep('conv-1', true));
    act(() => result.current.recordAdopted());
    expect(sendNextStepAdopted).not.toHaveBeenCalled();
    await finishTurn();
    act(() => result.current.recordAdopted());
    expect(sendNextStepAdopted).toHaveBeenCalledExactlyOnceWith('conv-1', action);
  });

  it('a new turn and a conversation switch remove the action', async () => {
    const { result, rerender } = renderHook(({ id }) => useNextStep(id, true), { initialProps: { id: 'conv-1' } });
    await finishTurn();
    act(() => useChatStore.setState({ isStreaming: true }));
    expect(result.current.action).toBeNull();
    await finishTurn();
    expect(result.current.action).toEqual(action);
    rerender({ id: 'conv-2' });
    expect(result.current.action).toBeNull();
  });

  it('ignores a read that resolves after the learner switched conversation', async () => {
    let resolve: (value: NextStepAction) => void = () => {};
    vi.mocked(fetchNextStep).mockReturnValue(new Promise((done) => { resolve = done; }));
    const { result, rerender } = renderHook(({ id }) => useNextStep(id, true), { initialProps: { id: 'conv-1' } });
    await finishTurn(NEXT_STEP_REFRESH_DELAYS_MS[0]);
    rerender({ id: 'conv-2' });
    await act(async () => { resolve(action); });
    expect(result.current.action).toBeNull();
  });
});
