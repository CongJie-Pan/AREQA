import { describe, it, expect, vi } from 'vitest';
import { render as renderWithProviders, screen, fireEvent, act } from '@testing-library/react';
import { SuggestedQuestions } from '@/components/SuggestedQuestions';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import React from 'react';

const render = (ui: React.ReactNode) => renderWithProviders(<UserPreferencesProvider>{ui}</UserPreferencesProvider>);

// Mock framer-motion to avoid animation issues in tests
vi.mock('framer-motion', () => ({
  motion: {
    div: ({ children, ...props }: any) => <div {...props}>{children}</div>,
  },
}));

localStorage.setItem('areqa:interface-language', 'zh-TW');

describe('SuggestedQuestions', () => {
  const mockSuggestions = ['問題1', '問題2', '問題3'];
  const mockOnSelect = vi.fn();

  it('renders correctly with suggestions', () => {
    render(
      <SuggestedQuestions 
        suggestions={mockSuggestions} 
        onSelect={mockOnSelect} 
      />
    );

    // No visible heading: the list itself is labelled for assistive technology.
    expect(screen.queryByText('下一步建議')).not.toBeInTheDocument();
    expect(screen.getByRole('group', { name: '下一步建議' })).toBeInTheDocument();
    expect(screen.getByText('問題1')).toBeInTheDocument();
    expect(screen.getByText('問題2')).toBeInTheDocument();
    expect(screen.getByText('問題3')).toBeInTheDocument();
  });

  it('calls onSelect when a button is clicked', () => {
    render(
      <SuggestedQuestions 
        suggestions={mockSuggestions} 
        onSelect={mockOnSelect} 
      />
    );

    fireEvent.click(screen.getByText('問題1'));
    expect(mockOnSelect).toHaveBeenCalledWith('問題1');
  });

  it('does not render when suggestions are empty', () => {
    const { container } = render(
      <SuggestedQuestions 
        suggestions={[]} 
        onSelect={mockOnSelect} 
      />
    );

    expect(container.firstChild).toBeNull();
  });

  it('disables buttons when disabled prop is true', () => {
    render(
      <SuggestedQuestions 
        suggestions={mockSuggestions} 
        onSelect={mockOnSelect}
        disabled={true}
      />
    );

    const button = screen.getByText('問題1').closest('button');
    expect(button).toBeDisabled();
  });

  describe('recommended learning action', () => {
    const action = { category: 'TRY_YOURSELF' as const, text: '自己試一題', message: '出一題練習題給我', state: 'TINKERING' };

    it('is listed before the questions', () => {
      render(<SuggestedQuestions suggestions={mockSuggestions} onSelect={vi.fn()} action={action} />);
      const buttons = Array.from(document.querySelectorAll('button')).map((button) => button.textContent);
      expect(buttons[0]).toContain('自己試一題');
      expect(buttons.slice(1)).toEqual(mockSuggestions);
    });

    it('sends its message, not its label, and reports the adoption once', () => {
      const onSelect = vi.fn();
      const onActionSelect = vi.fn();
      render(<SuggestedQuestions suggestions={mockSuggestions} onSelect={onSelect} action={action} onActionSelect={onActionSelect} />);
      fireEvent.click(screen.getByText('問題1'));
      expect(onActionSelect).not.toHaveBeenCalled();
      fireEvent.click(screen.getByText('自己試一題'));
      expect(onActionSelect).toHaveBeenCalledTimes(1);
      expect(onSelect).toHaveBeenLastCalledWith('出一題練習題給我');
    });

    it('plays the rings once, only after it has stayed in view', () => {
      vi.useFakeTimers();
      let notify: (entries: Array<{ isIntersecting: boolean }>) => void = () => {};
      const disconnect = vi.fn();
      vi.stubGlobal('IntersectionObserver', class {
        constructor(callback: typeof notify) { notify = callback; }
        observe() {}
        disconnect = disconnect;
      });
      render(<SuggestedQuestions suggestions={mockSuggestions} onSelect={vi.fn()} action={action} />);
      const highlight = screen.getByTestId('next-step-highlight');
      const wait = () => act(() => { vi.advanceTimersByTime(2_000); });
      // Passing through the viewport is not enough.
      act(() => notify([{ isIntersecting: true }]));
      act(() => notify([{ isIntersecting: false }]));
      wait();
      expect(highlight).toHaveAttribute('data-seen', 'false');
      act(() => notify([{ isIntersecting: true }]));
      wait();
      expect(highlight).toHaveAttribute('data-seen', 'true');
      expect(disconnect).toHaveBeenCalledTimes(1);
      vi.unstubAllGlobals();
      vi.useRealTimers();
    });

    it('still appears when no questions were generated', () => {
      render(<SuggestedQuestions suggestions={[]} onSelect={vi.fn()} action={action} />);
      expect(screen.getByText('自己試一題')).toBeInTheDocument();
    });

    it('says why it is listed in a small line under its text', () => {
      render(<SuggestedQuestions suggestions={mockSuggestions} onSelect={vi.fn()} action={action} />);
      expect(screen.getByTestId('next-step-action')).toHaveTextContent('自己試一題依你的進度');
    });
  });
});
