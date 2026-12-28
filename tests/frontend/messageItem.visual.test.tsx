import { App } from 'antd';
import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { TraditionalChinese } from './utils/traditionalChinese';
import { beforeEach, describe, expect, it } from 'vitest';

import { MessageItem } from '@/components/MessageList/MessageItem';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import type { DisplayMessage } from '@/store/chat';

function assistantMessage(answerBlocks: DisplayMessage['answerBlocks']): DisplayMessage {
  return {
    id: 'message-1',
    userId: 'user-1',
    conversationId: 'conversation-1',
    role: 'assistant',
    content: 'Fallback answer',
    answerBlocks,
    createdAt: new Date('2026-08-08T00:00:00.000Z'),
  };
}

function renderMessage(message: DisplayMessage) {
  return render(
    <App>
      <MessageItem message={message} />
    </App>,
    { wrapper: TraditionalChinese },
  );
}

function renderMessageWithLanguage(message: DisplayMessage, language: 'zh-TW' | 'zh-CN' | 'en') {
  window.localStorage.setItem('areqa:interface-language', language);
  return render(
    <UserPreferencesProvider>
      <App>
        <MessageItem message={message} />
      </App>
    </UserPreferencesProvider>,
  );
}

describe('MessageItem visual answer rendering', () => {
  beforeEach(() => window.localStorage.clear());

  it('renders answer blocks in backend-provided order', () => {
    const { container } = renderMessage(
      assistantMessage([
        {
          type: 'paragraph',
          text: '第一段。',
        },
        {
          type: 'paragraph',
          text: '第二段。',
        },
      ]),
    );

    const blocks = Array.from(container.querySelectorAll('[data-answer-block-index]'));

    expect(blocks).toHaveLength(2);
    expect(blocks[0]).toHaveAttribute('data-answer-block-index', '0');
    expect(blocks[1]).toHaveAttribute('data-answer-block-index', '1');
  });

  it('keeps a stable skeleton slot for pending image blocks', () => {
    renderMessage(
      assistantMessage([
        {
          type: 'image_block',
          slotId: 'img-1',
          topic: 'Forest plot',
          purpose: 'chart',
          imageUrl: '',
          sourceUrl: 'https://example.edu/forest-plot',
          sourceDomain: 'example.edu',
          caption: 'Forest plot',
          status: 'pending',
          safetyStatus: 'pass',
          matchConfidence: 0,
        },
      ]),
    );

    expect(screen.getByLabelText('圖片載入中')).toBeInTheDocument();
    expect(screen.getByTestId('answer-image-skeleton')).toBeInTheDocument();
  });

  it('crossfades resolved image blocks after the browser loads the image', () => {
    renderMessage(
      assistantMessage([
        {
          type: 'paragraph',
          text: '森林圖可以呈現單一研究與合併估計。',
        },
        {
          type: 'image_block',
          slotId: 'img-1',
          topic: 'Forest plot',
          purpose: 'chart',
          imageUrl: 'https://example.edu/forest-plot.png',
          thumbnailUrl: 'https://example.edu/forest-plot-thumb.png',
          sourceUrl: 'https://example.edu/forest-plot',
          sourceDomain: 'example.edu',
          caption: 'Forest plot example',
          explanatoryCaption: '這張圖用來說明效果量與信賴區間。',
          status: 'resolved',
          safetyStatus: 'pass',
          matchConfidence: 0.92,
          width: 1200,
          height: 700,
        },
      ]),
    );

    const image = screen.getByAltText('Forest plot example');
    expect(screen.getByText('森林圖可以呈現單一研究與合併估計。')).toBeInTheDocument();
    expect(screen.getByTestId('answer-image-skeleton')).toBeInTheDocument();

    fireEvent.load(image);

    expect(screen.queryByTestId('answer-image-skeleton')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: /來源/i })).toHaveAttribute(
      'href',
      'https://example.edu/forest-plot',
    );
  });

  it('renders PDF attachment image blocks without an external source link', () => {
    renderMessage(
      assistantMessage([
        {
          type: 'image_block',
          slotId: 'pdf-img-1',
          topic: 'paper.pdf 第 3 頁',
          purpose: 'chart',
          imageUrl: 'data:image/png;base64,iVBORw0KGgo=',
          thumbnailUrl: 'data:image/png;base64,iVBORw0KGgo=',
          sourceUrl: '#pdf-attachment-page-3',
          sourceDomain: 'uploaded PDF',
          caption: 'Figure 2. Result chart',
          attributionCaption: 'paper.pdf，第 3 頁',
          explanatoryCaption: '研究方法：The proposed evaluation taxonomy defines eight pedagogical dimensions.',
          provider: 'pdf_attachment',
          transient: true,
          status: 'resolved',
          safetyStatus: 'pass',
          matchConfidence: 0.92,
          width: 640,
          height: 480,
        },
      ]),
    );

    expect(screen.getByAltText('paper.pdf，第 3 頁')).toBeInTheDocument();
    expect(screen.getByText('上傳 PDF')).toBeInTheDocument();
    expect(screen.getByText('上傳附件')).toBeInTheDocument();
    expect(screen.queryByText(/The proposed evaluation taxonomy/)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /來源/i })).not.toBeInTheDocument();
  });

  it('localizes PDF attachment image metadata for the selected interface language', () => {
    renderMessageWithLanguage(
      assistantMessage([
        {
          type: 'image_block',
          slotId: 'pdf-img-en',
          topic: 'Attention Is all you need.pdf 第 4 頁',
          purpose: 'chart',
          imageUrl: 'data:image/png;base64,iVBORw0KGgo=',
          thumbnailUrl: 'data:image/png;base64,iVBORw0KGgo=',
          sourceUrl: '#pdf-attachment-page-4',
          sourceDomain: 'uploaded PDF',
          caption: '上傳 PDF 第 4 頁的圖像內容',
          attributionCaption: 'Attention Is all you need.pdf，第 4 頁',
          provider: 'pdf_attachment',
          transient: true,
          status: 'resolved',
          safetyStatus: 'pass',
          matchConfidence: 0.92,
          width: 640,
          height: 480,
        },
      ]),
      'en',
    );

    expect(screen.getByAltText('Attention Is all you need.pdf, page 4')).toBeInTheDocument();
    expect(screen.getByText('Uploaded PDF')).toBeInTheDocument();
    expect(screen.getByText('Uploaded attachment')).toBeInTheDocument();
    expect(screen.getByLabelText('Open image preview: Attention Is all you need.pdf, page 4')).toBeInTheDocument();
    expect(screen.queryByText('uploaded PDF')).not.toBeInTheDocument();
    expect(screen.queryByText('上傳附件')).not.toBeInTheDocument();
  });

  it('normalizes legacy Supabase Storage signed image URLs for PDF attachment blocks', () => {
    renderMessage(
      assistantMessage([
        {
          type: 'image_block',
          slotId: 'pdf-img-legacy',
          topic: 'paper.pdf 第 4 頁',
          purpose: 'chart',
          imageUrl:
            'https://example.supabase.co/object/sign/areqa-pdf-visuals/conversations/c1/pdf-visuals/pdf.png?token=abc',
          thumbnailUrl:
            'https://example.supabase.co/object/sign/areqa-pdf-visuals/conversations/c1/pdf-visuals/pdf.png?token=abc',
          sourceUrl: '#pdf-attachment-page-4',
          sourceDomain: 'uploaded PDF',
          caption: 'Attention diagram',
          attributionCaption: 'paper.pdf，第 4 頁',
          provider: 'pdf_attachment',
          transient: false,
          status: 'resolved',
          safetyStatus: 'pass',
          matchConfidence: 0.92,
          width: 640,
          height: 480,
        },
      ]),
    );

    expect(screen.getByAltText('paper.pdf，第 4 頁')).toHaveAttribute(
      'src',
      'https://example.supabase.co/storage/v1/object/sign/areqa-pdf-visuals/conversations/c1/pdf-visuals/pdf.png?token=abc',
    );
  });
});
