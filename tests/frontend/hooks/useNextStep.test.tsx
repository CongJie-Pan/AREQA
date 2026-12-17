import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NEXT_STEP_REFRESH_DELAYS_MS, useNextStep } from '@/hooks/useNextStep';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, sendNextStepFeedback, type NextStepSuggestion } from '@/services/nextStep';

vi.mock('@/services/nextStep', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/services/nextStep')>(),
  fetchNextStep: vi.fn(),
  sendNextStepFeedback: vi.fn(),
}));

const card: NextStepSuggestion = { category: 'MOVE_FORWARD', text: '檢核一下？', prefill: '出一題檢核題，確認我真的懂了這部分。', state: 'MASTERY' };

async function finishTurn() {
  act(() => useChatStore.setState({ isStreaming: true }));
  act(() => useChatStore.setState({ isStreaming: false }));
  await act(async () => { await vi.advanceTimersByTimeAsync(NEXT_STEP_REFRESH_DELAYS_MS[1]); });
}

describe('useNextStep', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    useChatStore.setState({ isStreaming: false, composerDraft: null });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('does not read anything until an answer finishes streaming', () => {
    renderHook(() => useNextStep('conv-1', true));
    expect(fetchNextStep).not.toHaveBeenCalled();
  });

  it('reads the staged card after the answer and stops once it has one', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(card);
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await finishTurn();
    await waitFor(() => expect(result.current.suggestion).toEqual(card));
    expect(fetchNextStep).toHaveBeenCalledTimes(1);
    expect(fetchNextStep).toHaveBeenCalledWith('conv-1', false);
  });

  it('polls on every delay while nothing is staged', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(null);
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await finishTurn();
    expect(fetchNextStep).toHaveBeenCalledTimes(NEXT_STEP_REFRESH_DELAYS_MS.length);
    expect(result.current.suggestion).toBeNull();
  });

  it('never calls the API when disabled', async () => {
    const { result } = renderHook(() => useNextStep('conv-1', false));
    await finishTurn();
    await act(async () => { await result.current.requestManual(); });
    expect(fetchNextStep).not.toHaveBeenCalled();
  });

  it('adopting prefills the composer, logs feedback and closes the card', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(card);
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await act(async () => { await result.current.requestManual(); });
    expect(fetchNextStep).toHaveBeenCalledWith('conv-1', true);
    act(() => result.current.adopt());
    expect(useChatStore.getState().composerDraft).toBe(card.prefill);
    expect(sendNextStepFeedback).toHaveBeenCalledWith('conv-1', card, 'adopted');
    expect(result.current.suggestion).toBeNull();
  });

  it('a manual request with nothing to suggest shows the notice; dismiss clears it', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(null);
    const { result } = renderHook(() => useNextStep('conv-1', true));
    await act(async () => { await result.current.requestManual(); });
    expect(result.current.showNoSuggestion).toBe(true);
    act(() => result.current.dismiss());
    expect(result.current.showNoSuggestion).toBe(false);
    expect(sendNextStepFeedback).not.toHaveBeenCalled();
  });

  it('a new turn and a conversation switch clear the card', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(card);
    const { result, rerender } = renderHook(({ id }) => useNextStep(id, true), { initialProps: { id: 'conv-1' } });
    await act(async () => { await result.current.requestManual(); });
    act(() => useChatStore.setState({ isStreaming: true }));
    expect(result.current.suggestion).toBeNull();
    act(() => useChatStore.setState({ isStreaming: false }));
    await act(async () => { await result.current.requestManual(); });
    rerender({ id: 'conv-2' });
    expect(result.current.suggestion).toBeNull();
  });
});
