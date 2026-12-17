import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NextStepCard } from '@/components/NextStepCard';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import type { UseNextStepResult } from '@/hooks/useNextStep';
import type { NextStepSuggestion } from '@/services/nextStep';

const panel: NextStepSuggestion = {
  state: 'TINKERING',
  recommended: 'TRY_YOURSELF',
  options: [
    { category: 'TRY_YOURSELF', text: '自己試一題「先驗機率」的練習', prefill: '出一題「先驗機率」的練習題給我，先不要給答案。' },
    { category: 'SWITCH_APPROACH', text: '換個方式，用更基礎的例子重講「先驗機率」', prefill: '可以用更基礎的例子，重新講一次「先驗機率」嗎？' },
    { category: 'MOVE_FORWARD', text: '做一題檢核，確認真的懂了「先驗機率」', prefill: '出一題檢核題，確認我真的懂了「先驗機率」。' },
  ],
};

function renderPanel(suggestion: NextStepSuggestion | null, disabled = false) {
  const nextStep: UseNextStepResult = { suggestion, choose: vi.fn(), dismiss: vi.fn() };
  render(<UserPreferencesProvider><NextStepCard nextStep={nextStep} disabled={disabled} /></UserPreferencesProvider>);
  return nextStep;
}

describe('NextStepCard', () => {
  beforeEach(() => localStorage.setItem('areqa:interface-language', 'zh-TW'));

  it('renders nothing, not even a button, without a suggestion', () => {
    renderPanel(null);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('lists every option and marks only the recommended one', () => {
    renderPanel(panel);
    const options = screen.getAllByTestId('next-step-option');
    expect(options).toHaveLength(3);
    expect(within(options[0]).getByText('推薦')).toBeInTheDocument();
    expect(screen.getAllByText('推薦')).toHaveLength(1);
  });

  it('reports the chosen option and the dismissal', () => {
    const nextStep = renderPanel(panel);
    fireEvent.click(screen.getByText(panel.options[1].text));
    expect(nextStep.choose).toHaveBeenCalledWith(panel.options[1]);
    fireEvent.click(screen.getByLabelText('關閉'));
    expect(nextStep.dismiss).toHaveBeenCalledTimes(1);
  });

  it('blocks choosing while disabled but still allows dismissing', () => {
    renderPanel(panel, true);
    screen.getAllByTestId('next-step-option').forEach((option) => expect(option).toBeDisabled());
    expect(screen.getByLabelText('關閉')).not.toBeDisabled();
  });
});
