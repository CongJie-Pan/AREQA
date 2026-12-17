import { describe, it, expect, vi } from 'vitest';
import { render as renderWithProviders, screen, fireEvent } from '@testing-library/react';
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

    expect(screen.getByText('下一步建議')).toBeInTheDocument();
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

    it('is listed after the questions, so its late arrival does not move them', () => {
      render(<SuggestedQuestions suggestions={mockSuggestions} onSelect={vi.fn()} action={action} />);
      const buttons = Array.from(document.querySelectorAll('button')).map((button) => button.textContent);
      expect(buttons.slice(0, 3)).toEqual(mockSuggestions);
      expect(buttons[3]).toContain('自己試一題');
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

    it('still appears when no questions were generated', () => {
      render(<SuggestedQuestions suggestions={[]} onSelect={vi.fn()} action={action} />);
      expect(screen.getByText('自己試一題')).toBeInTheDocument();
    });
  });
});
