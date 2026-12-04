import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ActivitySummary, TurnProgress } from '../../../../frontend/src/components/MessageList/TurnProgress';
import { UserPreferencesProvider } from '../../../../frontend/src/contexts/UserPreferencesContext';
import type { TurnProgressEntry } from '../../../../frontend/src/store/chat/types';

const renderProgress = (steps: TurnProgressEntry[], hasAttachments = false) => render(
  <UserPreferencesProvider>
    <TurnProgress steps={steps} hasAttachments={hasAttachments} />
  </UserPreferencesProvider>,
);

describe('TurnProgress', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem('areqa:interface-language', 'zh-TW');
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows a local first step before the backend reports anything', () => {
    renderProgress([], true);
    expect(screen.getByTestId('turn-progress-label')).toHaveTextContent('正在上傳並讀取附件');
    expect(screen.getByRole('status')).toBeInTheDocument();
  });

  it('shows PDF圖文精讀 activity like an agent: page batches with counts, zooms with pages', () => {
    const now = Date.now();
    renderProgress([
      { step: 'deep_reading', action: 'outline', current: 0, total: 41, startedAt: now },
      { step: 'deep_reading', action: 'view', current: 41, total: 41, pages: [37, 41], startedAt: now },
      { step: 'deep_reading', action: 'text', current: 41, total: 41, pages: [39, 41], startedAt: now },
      { step: 'deep_reading', action: 'zoom', current: 41, total: 41, pages: [29], startedAt: now },
    ], true);

    expect(screen.getByTestId('turn-progress-label')).toHaveTextContent('放大查看第 29 頁');
    fireEvent.click(screen.getByRole('button'));
    const steps = screen.getByTestId('turn-progress-steps');
    expect(steps).toHaveTextContent('正在檢視 PDF 結構');
    expect(steps).toHaveTextContent('逐頁看圖閱讀 PDF 41/41');
    expect(steps).toHaveTextContent('讀取第 39–41 頁文字');
  });

  it('summarizes a finished deep read and expands to the same steps', () => {
    render(
      <UserPreferencesProvider>
        <ActivitySummary activity={[
          { action: 'outline', durationMs: 400 },
          { action: 'view', current: 41, total: 41, pages: [37, 41], durationMs: 23000 },
          { action: 'zoom', pages: [29], durationMs: 4000 },
          { action: 'zoom', pages: [14], durationMs: 4100 },
          { action: 'notes', durationMs: 6000 },
        ]} />
      </UserPreferencesProvider>,
    );
    expect(screen.getByTestId('activity-summary-label')).toHaveTextContent('已逐頁看過 41 頁、放大 2 處 · 38 秒');
    expect(screen.queryByTestId('activity-summary-steps')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button'));
    const steps = screen.getByTestId('activity-summary-steps');
    expect(steps).toHaveTextContent('放大查看第 29 頁');
    expect(steps).toHaveTextContent('整理圖文閱讀筆記');
  });

  // Regression: regenerating a deep-read answer hit the notes cache, ran no
  // "view" step, and the summary read "Read 0 pages as images".
  it('counts pages carried over from an earlier turn when a regenerate reuses cached notes', () => {
    render(
      <UserPreferencesProvider>
        <ActivitySummary activity={[
          { action: 'outline', current: 41, total: 41, durationMs: 300 },
          { action: 'notes', current: 41, total: 41, durationMs: 18700 },
        ]} />
      </UserPreferencesProvider>,
    );
    expect(screen.getByTestId('activity-summary-label')).toHaveTextContent('已逐頁看過 41 頁 · 19 秒');
  });

  it('describes planning as a response approach, not a teaching one', () => {
    renderProgress([{ step: 'planning', startedAt: Date.now() }]);
    const label = screen.getByTestId('turn-progress-label');
    expect(label).toHaveTextContent('正在規劃回應方式');
    expect(label).not.toHaveTextContent('教學');
  });

  it('names the backend parsing step with the attachment count', () => {
    renderProgress([{ step: 'reading_attachments', current: 0, total: 3, startedAt: Date.now() }], true);
    expect(screen.getByTestId('turn-progress-label')).toHaveTextContent('正在讀取 3 份附件');
  });

  it('names the current step with counts and only shows elapsed time once the wait is long', () => {
    const now = Date.now();
    renderProgress([
      { step: 'analyzing', startedAt: now },
      { step: 'visual_understanding', current: 2, total: 4, startedAt: now },
    ]);

    expect(screen.getByTestId('turn-progress-label')).toHaveTextContent('正在分析圖表內容');
    expect(screen.getByTestId('turn-progress-meta')).toHaveTextContent('2/4');
    expect(screen.getByTestId('turn-progress-meta')).not.toHaveTextContent('秒');

    act(() => { vi.advanceTimersByTime(5000); });
    expect(screen.getByTestId('turn-progress-meta')).toHaveTextContent('2/4 · 5 秒');
  });

  it('expands into completed steps with the active step last', () => {
    const now = Date.now();
    renderProgress([
      { step: 'analyzing', startedAt: now },
      { step: 'visual_planning', current: 3, total: 3, startedAt: now },
      { step: 'reading_documents', current: 0, total: 3, startedAt: now },
    ]);

    expect(screen.getByTestId('turn-progress-label')).toHaveTextContent('正在閱讀 3 份附件並撰寫回答');
    expect(screen.queryByTestId('turn-progress-steps')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '顯示處理步驟' }));
    const items = screen.getByTestId('turn-progress-steps').querySelectorAll('li');
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent('正在分析問題');
    expect(items[1]).toHaveTextContent('正在挑選附件中的關鍵圖表 3/3');
    expect(items[2]).toHaveAttribute('aria-current', 'step');
    expect(screen.getByRole('button', { name: '隱藏處理步驟' })).toHaveAttribute('aria-expanded', 'true');
  });
});
