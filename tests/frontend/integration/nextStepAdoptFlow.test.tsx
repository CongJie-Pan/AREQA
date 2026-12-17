/**
 * Integration: the next-step card, its hook, the chat store and the real composer.
 * Adopting a suggestion must only fill the composer; sending stays the learner's choice.
 */
import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatInput } from '@/components/ChatInput';
import { NextStepCard } from '@/components/NextStepCard';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import { useNextStep } from '@/hooks/useNextStep';
import { useChatStore } from '@/store/chat';
import { fetchNextStep, sendNextStepFeedback } from '@/services/nextStep';

vi.mock('@/services/nextStep', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/services/nextStep')>(),
  fetchNextStep: vi.fn(),
  sendNextStepFeedback: vi.fn(),
}));
vi.mock('@/services/searchDiagnostics', () => ({ logSearchDiagnostic: vi.fn() }));

const card = { category: 'TRY_YOURSELF' as const, text: '要不要自己試一題？', prefill: '出一題剛剛這個概念的練習題給我，先不要給答案。', state: 'TINKERING' };

function Harness({ onSend }: { onSend: () => void }) {
  const nextStep = useNextStep('conv-1', true);
  return (
    <UserPreferencesProvider>
      <NextStepCard nextStep={nextStep} />
      <ChatInput onSend={onSend} />
    </UserPreferencesProvider>
  );
}

localStorage.setItem('areqa:interface-language', 'zh-TW');

describe('next-step adopt flow', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useChatStore.setState({ isStreaming: false, composerDraft: null, quotedText: null });
  });

  it('adopting fills an empty composer without sending', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(card);
    const onSend = vi.fn();
    render(<Harness onSend={onSend} />);

    fireEvent.click(screen.getByTestId('next-step-trigger'));
    await screen.findByText(card.text);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: '採用' })); });

    await waitFor(() => expect(screen.getByLabelText('訊息輸入框')).toHaveValue(card.prefill));
    expect(onSend).not.toHaveBeenCalled();
    expect(useChatStore.getState().composerDraft).toBeNull();
    expect(sendNextStepFeedback).toHaveBeenCalledWith('conv-1', card, 'adopted');
    // The card leaves through its exit animation.
    await waitFor(() => expect(screen.queryByTestId('next-step-card')).toBeNull());
  });

  it('keeps text the learner already typed and appends the prefill on a new line', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(card);
    render(<Harness onSend={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '我的想法是' } });

    fireEvent.click(screen.getByTestId('next-step-trigger'));
    await screen.findByText(card.text);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: '採用' })); });

    expect(screen.getByLabelText('訊息輸入框')).toHaveValue(`我的想法是\n${card.prefill}`);
  });

  it('the same suggestion can be adopted again after the composer was cleared', async () => {
    vi.mocked(fetchNextStep).mockResolvedValue(card);
    render(<Harness onSend={vi.fn()} />);
    for (let round = 0; round < 2; round += 1) {
      fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '' } });
      fireEvent.click(await screen.findByTestId('next-step-trigger'));
      await screen.findByText(card.text);
      await act(async () => { fireEvent.click(screen.getByRole('button', { name: '採用' })); });
      expect(screen.getByLabelText('訊息輸入框')).toHaveValue(card.prefill);
    }
  });
});
