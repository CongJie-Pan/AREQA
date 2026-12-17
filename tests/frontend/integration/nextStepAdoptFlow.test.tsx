/**
 * Integration: the next-step panel, its hook, the chat store and the real composer.
 * Choosing an option must only fill the composer; sending stays the learner's choice.
 */
import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatInput } from '@/components/ChatInput';
import { NextStepCard } from '@/components/NextStepCard';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import { NEXT_STEP_REFRESH_DELAYS_MS, useNextStep } from '@/hooks/useNextStep';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, type NextStepSuggestion } from '@/services/nextStep';

vi.mock('@/services/nextStep', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/services/nextStep')>(),
  fetchNextStep: vi.fn(),
  sendNextStepFeedback: vi.fn(),
}));
vi.mock('@/services/searchDiagnostics', () => ({ logSearchDiagnostic: vi.fn() }));

const panel: NextStepSuggestion = {
  state: 'TINKERING',
  recommended: 'TRY_YOURSELF',
  options: [
    { category: 'TRY_YOURSELF', text: '自己試一題「先驗機率」的練習', prefill: '出一題「先驗機率」的練習題給我，先不要給答案。' },
    { category: 'SWITCH_APPROACH', text: '換個方式，用更基礎的例子重講「先驗機率」', prefill: '可以用更基礎的例子，重新講一次「先驗機率」嗎？' },
    { category: 'MOVE_FORWARD', text: '做一題檢核，確認真的懂了「先驗機率」', prefill: '出一題檢核題，確認我真的懂了「先驗機率」。' },
  ],
};

function Harness({ onSend }: { onSend: () => void }) {
  const nextStep = useNextStep('conv-1', true);
  return (
    <UserPreferencesProvider>
      <NextStepCard nextStep={nextStep} />
      <ChatInput onSend={onSend} />
    </UserPreferencesProvider>
  );
}

/** Run one answer and wait for its panel. */
async function showPanel() {
  // Animation frames stay real so framer-motion can finish the exit animation.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] });
  act(() => useChatStore.setState({ isStreaming: true }));
  act(() => useChatStore.setState({ isStreaming: false }));
  await act(async () => { await vi.advanceTimersByTimeAsync(NEXT_STEP_REFRESH_DELAYS_MS[0]); });
  vi.useRealTimers();
  await screen.findByTestId('next-step-card');
}

const composer = () => screen.getByLabelText('訊息輸入框');
const pick = async (index: number) => act(async () => { fireEvent.click(screen.getByText(panel.options[index].text)); });

describe('next-step choose flow', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('areqa:interface-language', 'zh-TW');
    vi.mocked(fetchNextStep).mockResolvedValue(panel);
    useChatStore.setState({ isStreaming: false, composerDraft: null, quotedText: null });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('choosing fills an empty composer without sending', async () => {
    const onSend = vi.fn();
    render(<Harness onSend={onSend} />);
    await showPanel();
    await pick(1);

    expect(composer()).toHaveValue(panel.options[1].prefill);
    expect(onSend).not.toHaveBeenCalled();
    expect(useChatStore.getState().composerDraft).toBeNull();
    // The panel leaves through its exit animation.
    await waitFor(() => expect(screen.queryByTestId('next-step-card')).toBeNull());
  });

  it('keeps text the learner already typed and appends the prefill on a new line', async () => {
    render(<Harness onSend={vi.fn()} />);
    fireEvent.change(composer(), { target: { value: '我的想法是' } });
    await showPanel();
    await pick(0);
    expect(composer()).toHaveValue(`我的想法是\n${panel.options[0].prefill}`);
  });

  it('the same option can be chosen again on a later turn', async () => {
    render(<Harness onSend={vi.fn()} />);
    for (let turn = 0; turn < 2; turn += 1) {
      fireEvent.change(composer(), { target: { value: '' } });
      await showPanel();
      await pick(0);
      expect(composer()).toHaveValue(panel.options[0].prefill);
      await waitFor(() => expect(screen.queryByTestId('next-step-card')).toBeNull());
    }
  });
});
