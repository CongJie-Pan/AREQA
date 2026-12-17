import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { NextStepCard } from '@/components/NextStepCard';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import type { UseNextStepResult } from '@/hooks/useNextStep';

vi.mock('framer-motion', () => ({
  AnimatePresence: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  motion: { div: ({ children, initial: _i, animate: _a, exit: _e, transition: _t, ...props }: any) => <div {...props}>{children}</div> },
}));

function state(overrides: Partial<UseNextStepResult> = {}): UseNextStepResult {
  return {
    suggestion: null, showNoSuggestion: false, isRequesting: false,
    requestManual: vi.fn(async () => {}), adopt: vi.fn(), dismiss: vi.fn(), ...overrides,
  };
}

function renderCard(nextStep: UseNextStepResult, disabled = false) {
  return render(<UserPreferencesProvider><NextStepCard nextStep={nextStep} disabled={disabled} /></UserPreferencesProvider>);
}

const card = { category: 'TRY_YOURSELF' as const, text: '要不要自己試一題？', prefill: 'p', state: 'TINKERING' };

localStorage.setItem('areqa:interface-language', 'zh-TW');

describe('NextStepCard', () => {
  it('shows only the manual button when there is no card', () => {
    const nextStep = state();
    renderCard(nextStep);
    expect(screen.queryByTestId('next-step-card')).toBeNull();
    fireEvent.click(screen.getByTestId('next-step-trigger'));
    expect(nextStep.requestManual).toHaveBeenCalled();
  });

  it('shows the suggestion with adopt and dismiss and hides the manual button', () => {
    const nextStep = state({ suggestion: card });
    renderCard(nextStep);
    expect(screen.getByText('要不要自己試一題？')).toBeInTheDocument();
    expect(screen.queryByTestId('next-step-trigger')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '採用' }));
    fireEvent.click(screen.getByRole('button', { name: '關閉' }));
    expect(nextStep.adopt).toHaveBeenCalledTimes(1);
    expect(nextStep.dismiss).toHaveBeenCalledTimes(1);
  });

  it('shows the calm notice when a manual request found nothing', () => {
    const nextStep = state({ showNoSuggestion: true });
    renderCard(nextStep);
    expect(screen.getByText('目前步調不錯，繼續就好。')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '關閉' }));
    expect(nextStep.dismiss).toHaveBeenCalled();
  });

  it('disables adopting while an answer is streaming but still allows dismissing', () => {
    renderCard(state({ suggestion: card }), true);
    expect(screen.getByRole('button', { name: '採用' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '關閉' })).not.toBeDisabled();
  });
});
