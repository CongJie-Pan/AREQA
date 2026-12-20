import React from 'react';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { render as renderWithProviders, screen, fireEvent, waitFor, createEvent, act, within } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ChatInput } from '@/components/ChatInput';
import { useChatStore } from '@/store/chat';
import { logSearchDiagnostic } from '@/services/searchDiagnostics';
import { transcribeSpeech } from '@/services/speech/transcription';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';

vi.mock('@/services/searchDiagnostics', () => ({ logSearchDiagnostic: vi.fn() }));
const conversationState = vi.hoisted(() => ({ activeConversationId: 'chat-ui-test' as string | null }));
vi.mock('@/store/conversation', () => ({
  useConversationStore: Object.assign(
    (selector?: (state: typeof conversationState) => unknown) => (selector ? selector(conversationState) : conversationState),
    { getState: () => conversationState },
  ),
}));

function render(ui: React.ReactNode) {
  return renderWithProviders(<UserPreferencesProvider>{ui}</UserPreferencesProvider>);
}

// Mock Zustand store
vi.mock('@/store/chat', () => ({
  useChatStore: vi.fn(),
}));

vi.mock('@/services/speech/transcription', () => ({
  transcribeSpeech: vi.fn(),
}));

class FakeMediaRecorder {
  static isTypeSupported = vi.fn(() => true);
  state: RecordingState = 'inactive';
  mimeType = 'audio/webm;codecs=opus';
  ondataavailable: ((event: BlobEvent) => void) | null = null;
  onstop: (() => void) | null = null;

  constructor(public readonly stream: MediaStream) {}

  start() {
    this.state = 'recording';
  }

  stop() {
    this.state = 'inactive';
    this.ondataavailable?.({ data: new Blob(['audio'], { type: this.mimeType }) } as BlobEvent);
    this.onstop?.();
  }
}

let pdfVisualReadOn = false;
const mockSetPdfVisualRead = vi.fn((enabled: boolean) => { pdfVisualReadOn = enabled; });

describe('ChatInput', () => {
  const mockOnSend = vi.fn();
  const mockSetQuotedText = vi.fn();

  it('keeps the input shell layout from animating during startup', () => {
    const globals = readFileSync(
      path.resolve(__dirname, '../../../../frontend/src/app/globals.css'), 'utf8',
    );
    const shell = globals.match(/\.areqa-chat-input-shell\s*{([^}]*)}/)?.[1];
    expect(shell).toContain('transition: none;');
  });

  it('gives the text field its flex width from global CSS so the right-side buttons do not drift before hydration', () => {
    const globals = readFileSync(
      path.resolve(__dirname, '../../../../frontend/src/app/globals.css'), 'utf8',
    );
    // antd-style injects its CSS only after hydration; without this global rule the
    // field collapses to zero width and the mic/voice buttons pack against "+".
    const field = globals.match(/\.areqa-chat-input-field\s*{([^}]*)}/)?.[1] ?? '';
    expect(field).toContain('display: flex;');
    expect(field).toContain('flex: 1 1 auto;');
    expect(field).toContain('min-width: 0;');

    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByLabelText('訊息輸入框');
    expect(input.parentElement).toHaveClass('areqa-chat-input-field');
  });

  it('enables textarea scrolling only beyond the maximum height and remeasures on resize', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByLabelText('訊息輸入框') as HTMLTextAreaElement;
    expect(input.style.overflowY).toBe('hidden');
    let contentHeight = 440;
    Object.defineProperty(input, 'scrollHeight', { configurable: true, get: () => contentHeight });
    fireEvent.change(input, { target: { value: 'Long draft' } });
    expect(input.style.height).toBe('200px');
    expect(input.style.overflowY).toBe('auto');

    contentHeight = 66;
    act(() => window.dispatchEvent(new Event('resize')));
    expect(input.style.height).toBe('66px');
    expect(input.style.overflowY).toBe('hidden');

    contentHeight = 22;
    fireEvent.change(input, { target: { value: '' } });
    expect(input.style.height).toBe('22px');
    expect(input.closest('.areqa-chat-input-shell-expanded')).not.toBeInTheDocument();
  });
  const mockToggleWebSearch = vi.fn();
  const mockSetTutorProfile = vi.fn();
  const createObjectUrlMock = vi.fn((file: File) => `blob:${file.name}`);
  const revokeObjectUrlMock = vi.fn();
  const stopTrackMock = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    pdfVisualReadOn = false;
    conversationState.activeConversationId = 'chat-ui-test';
    window.localStorage.clear();
    window.localStorage.setItem('areqa:interface-language', 'zh-TW');
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: createObjectUrlMock,
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: revokeObjectUrlMock,
    });
    Object.defineProperty(globalThis, 'MediaRecorder', {
      configurable: true,
      value: FakeMediaRecorder,
    });
    Object.defineProperty(globalThis, 'navigator', {
      configurable: true,
      value: {
        mediaDevices: {
          getUserMedia: vi.fn(async () => ({
            getTracks: () => [{ stop: stopTrackMock }],
          })),
        },
      },
    });
    vi.mocked(transcribeSpeech).mockResolvedValue('語音輸入完成');
    
    Object.assign(useChatStore, { getState: vi.fn(() => ({ searchMode: 'never', useWebSearch: false, useRag: false })) });

    // Default store mock
    (useChatStore as any).mockImplementation((selector: any) => {
      const state = {
        useRag: false,
        useWebSearch: false,
        forceThink: false,
        tutorProfile: 'general',
        quotedText: null,
        toggleRag: vi.fn(),
        toggleWebSearch: mockToggleWebSearch,
        toggleThink: vi.fn(),
        setTutorProfile: mockSetTutorProfile,
        setQuotedText: mockSetQuotedText,
        pdfVisualRead: pdfVisualReadOn,
        setPdfVisualRead: mockSetPdfVisualRead,
      };
      return typeof selector === 'function' ? selector(state) : state;
    });
  });

  afterEach(() => {
    window.localStorage.clear();
  });

  it('records the actual toggle and send state without message content', () => {
    mockToggleWebSearch.mockImplementationOnce(() => {
      vi.mocked(useChatStore.getState).mockReturnValue({ searchMode: 'always', useWebSearch: true, useRag: false } as ReturnType<typeof useChatStore.getState>);
    });
    render(<ChatInput onSend={mockOnSend} />);
    fireEvent.click(screen.getByLabelText('開啟網路搜尋'));
    expect(logSearchDiagnostic).toHaveBeenCalledWith('toggle', expect.objectContaining({
      previousSearchMode: 'never', searchMode: 'always', useWebSearch: true,
    }));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: 'PRIVATE QUESTION' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));
    expect(logSearchDiagnostic).toHaveBeenCalledWith('send_clicked', expect.objectContaining({ searchMode: 'always' }));
    expect(JSON.stringify(vi.mocked(logSearchDiagnostic).mock.calls)).not.toContain('PRIVATE QUESTION');
  });

  it('should render correctly', () => {
    render(<ChatInput onSend={mockOnSend} />);
    expect(screen.getByPlaceholderText(/^問問 AREQA$/)).toBeDefined();
    expect(screen.getByLabelText('新增')).toBeInTheDocument();
    expect(screen.queryByText('5.5 Medium')).not.toBeInTheDocument();
    expect(screen.queryByText('0/4000')).not.toBeInTheDocument();
    const input = screen.getByLabelText('訊息輸入框');
    const attachmentButton = screen.getByLabelText('新增');
    const webSearchButton = screen.getByLabelText('開啟網路搜尋');
    const inputRow = screen.getByRole('group', { name: '訊息輸入列' });
    const sendButton = screen.getByLabelText('發送訊息');
    expect(inputRow).toContainElement(attachmentButton);
    expect(inputRow).toContainElement(input);
    expect(inputRow).toContainElement(webSearchButton);
    expect(inputRow).toContainElement(sendButton);
    expect(attachmentButton.compareDocumentPosition(input) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(input.compareDocumentPosition(webSearchButton) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(input.compareDocumentPosition(sendButton) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('should not focus the composer on initial mount', () => {
    render(<ChatInput onSend={mockOnSend} />);

    expect(screen.getByLabelText('訊息輸入框')).not.toHaveFocus();
  });

  it('should toggle explicit web search from the globe button', () => {
    render(<ChatInput onSend={mockOnSend} />);

    const webSearchButton = screen.getByLabelText('開啟網路搜尋');
    expect(webSearchButton).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(webSearchButton);

    expect(mockToggleWebSearch).toHaveBeenCalledOnce();
  });

  it('should select the English Tutor profile from the add menu', async () => {
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('English Tutor'));

    expect(mockSetTutorProfile).toHaveBeenCalledWith('english');
  });

  it('sends the next request as Create Image and then resets the mode', async () => {
    mockOnSend.mockResolvedValue({ completed: true });
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '畫一張細胞圖' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));

    await waitFor(() => expect(mockOnSend).toHaveBeenCalledWith(
      '畫一張細胞圖', [], { createImage: true },
    ));
    await waitFor(() => expect(screen.queryByLabelText('Cancel Create Image')).not.toBeInTheDocument());
  });

  it('keeps the next turn as text while an image request is still pending', async () => {
    let finishImage!: (result: { completed: boolean }) => void;
    mockOnSend.mockImplementationOnce(() => new Promise((resolve) => { finishImage = resolve; }));
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '畫一張細胞圖' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));
    expect(screen.queryByLabelText('Cancel Create Image')).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '請繼續講解' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));
    expect(mockOnSend).toHaveBeenLastCalledWith('請繼續講解');
    finishImage({ completed: true });
  });

  it('restores the image draft when a pending request fails and no new turn was entered', async () => {
    mockOnSend.mockResolvedValueOnce({ completed: false });
    render(<ChatInput onSend={mockOnSend} />);
    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '畫一張細胞圖' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));
    await waitFor(() => expect(screen.getByLabelText('訊息輸入框')).toHaveValue('畫一張細胞圖'));
    expect(screen.getByLabelText('Cancel Create Image')).toBeInTheDocument();
  });

  it('turns PDF圖文精讀 on from the add menu and turns Create Image off', async () => {
    render(<ChatInput onSend={mockOnSend} />);
    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    expect(screen.getByLabelText('Cancel Create Image')).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('PDF圖文精讀'));

    expect(mockSetPdfVisualRead).toHaveBeenLastCalledWith(true);
    await waitFor(() => expect(screen.queryByLabelText('Cancel Create Image')).not.toBeInTheDocument());
  });

  it('shows the PDF圖文精讀 chip, keeps it after sending, and clears it from the chip', async () => {
    pdfVisualReadOn = true;
    mockOnSend.mockResolvedValue({ completed: true });
    render(<ChatInput onSend={mockOnSend} />);
    expect(screen.getByTestId('pdf-visual-read-token')).toHaveTextContent('PDF圖文精讀');
    // No inline wait hint: the chip is just the mode name and the empty input shows nothing after it.
    expect(screen.getByLabelText('訊息輸入框')).toHaveAttribute('placeholder', '');
    expect(screen.getByTestId('pdf-visual-read-token')).not.toHaveTextContent('30–60');

    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '整理重點' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));
    await waitFor(() => expect(mockOnSend).toHaveBeenCalledWith('整理重點'));
    expect(mockSetPdfVisualRead).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText('取消 PDF圖文精讀'));
    expect(mockSetPdfVisualRead).toHaveBeenCalledWith(false);
  });

  // Regression: the chip sat beside the textarea, so long questions wrapped in a
  // narrow column. It now leads the first text line and later lines use the full width.
  it('flows the mode chip inline with the text by indenting only the first line', () => {
    pdfVisualReadOn = true;
    const realRect = Element.prototype.getBoundingClientRect;
    const rectSpy = vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      if ((this as HTMLElement).dataset?.testid === 'chat-input-mode-tokens') {
        return { width: 150.4, height: 22, top: 0, left: 0, right: 150.4, bottom: 22, x: 0, y: 0, toJSON: () => ({}) };
      }
      return realRect.call(this);
    });
    try {
      render(<ChatInput onSend={mockOnSend} />);
      const textarea = screen.getByLabelText('訊息輸入框');
      const tokens = screen.getByTestId('chat-input-mode-tokens');
      // Same field as the text, not a separate flex column beside it.
      expect(tokens.parentElement).toBe(textarea.parentElement);
      expect(tokens).toContainElement(screen.getByTestId('pdf-visual-read-token'));
      expect(textarea.style.textIndent).toBe('157px');
    } finally {
      rectSpy.mockRestore();
    }
  });

  it('does not indent the text when no mode is on', () => {
    render(<ChatInput onSend={mockOnSend} />);
    expect(screen.queryByTestId('chat-input-mode-tokens')).not.toBeInTheDocument();
    expect(screen.getByLabelText('訊息輸入框').style.textIndent).toBe('');
  });

  it('turning Create Image on clears PDF圖文精讀', async () => {
    pdfVisualReadOn = true;
    render(<ChatInput onSend={mockOnSend} />);
    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    expect(mockSetPdfVisualRead).toHaveBeenCalledWith(false);
  });

  it('clears PDF圖文精讀 when the learner switches conversations but not when a draft gets its id', () => {
    conversationState.activeConversationId = null;
    pdfVisualReadOn = true;
    const { rerender } = render(<ChatInput onSend={mockOnSend} />);
    conversationState.activeConversationId = 'new-chat-id';
    rerender(<UserPreferencesProvider><ChatInput onSend={mockOnSend} /></UserPreferencesProvider>);
    expect(mockSetPdfVisualRead).not.toHaveBeenCalled();

    conversationState.activeConversationId = 'other-chat';
    rerender(<UserPreferencesProvider><ChatInput onSend={mockOnSend} /></UserPreferencesProvider>);
    expect(mockSetPdfVisualRead).toHaveBeenCalledWith(false);
  });

  it('hides PDF圖文精讀 in Topic Finder', async () => {
    pdfVisualReadOn = true;
    render(<ChatInput onSend={mockOnSend} topicFinder />);
    expect(screen.queryByTestId('pdf-visual-read-token')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('新增'));
    await screen.findByText('上傳檔案');
    expect(screen.queryByText('PDF圖文精讀')).not.toBeInTheDocument();
  });

  it('should show and clear the active English Tutor profile chip', () => {
    (useChatStore as any).mockImplementation((selector: any) => {
      const state = {
        useRag: false,
        useWebSearch: false,
        forceThink: false,
        tutorProfile: 'english',
        quotedText: null,
        toggleRag: vi.fn(),
        toggleWebSearch: mockToggleWebSearch,
        toggleThink: vi.fn(),
        setTutorProfile: mockSetTutorProfile,
        setQuotedText: mockSetQuotedText,
      };
      return typeof selector === 'function' ? selector(state) : state;
    });

    render(<ChatInput onSend={mockOnSend} />);

    // The active mode sits inline in the input row (icon + name), so the pill shape stays.
    const row = screen.getByRole('group', { name: '訊息輸入列' });
    expect(within(row).getByText('English Tutor')).toBeInTheDocument();
    expect(screen.getByLabelText('訊息輸入框').closest('.areqa-chat-input-shell-expanded')).not.toBeInTheDocument();
    // The token fills the start of the row, so no "ask AREQA" placeholder trails after it.
    expect(screen.getByLabelText('訊息輸入框')).toHaveAttribute('placeholder', '');
    fireEvent.click(screen.getByLabelText('刪除 English Tutor'));

    expect(mockSetTutorProfile).toHaveBeenCalledWith('general');
  });

  it('restores Create Image and the text when a copied AREQA question is pasted', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const textarea = screen.getByLabelText('訊息輸入框') as HTMLTextAreaElement;
    const html = '<span data-areqa-mode="create_image">Create Image</span> <span>請幫我將此畫成圖解釋</span>';

    fireEvent.paste(textarea, {
      clipboardData: { items: [], getData: (type: string) => (type === 'text/html' ? html : type === 'text/plain' ? '請幫我將此畫成圖解釋' : '') },
    });

    expect(textarea.value).toBe('請幫我將此畫成圖解釋');
    expect(screen.getByLabelText('Cancel Create Image')).toBeInTheDocument();
  });

  it('turns English Tutor back on from a pasted question', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const html = '<span data-areqa-mode="english_tutor">English Tutor</span> <span>Check my essay</span>';
    fireEvent.paste(screen.getByLabelText('訊息輸入框'), {
      clipboardData: { items: [], getData: (type: string) => (type === 'text/html' ? html : 'Check my essay') },
    });
    expect(mockSetTutorProfile).toHaveBeenCalledWith('english');
  });

  it('removes the last active mode with Backspace in an empty composer', () => {
    (useChatStore as any).mockImplementation((selector: any) => {
      const state = {
        useRag: false, useWebSearch: false, forceThink: false, tutorProfile: 'english', quotedText: null,
        toggleRag: vi.fn(), toggleWebSearch: mockToggleWebSearch, toggleThink: vi.fn(),
        setTutorProfile: mockSetTutorProfile, setQuotedText: mockSetQuotedText,
      };
      return typeof selector === 'function' ? selector(state) : state;
    });

    render(<ChatInput onSend={mockOnSend} />);
    fireEvent.keyDown(screen.getByLabelText('訊息輸入框'), { key: 'Backspace' });

    expect(mockSetTutorProfile).toHaveBeenCalledWith('general');
  });

  it('should keep the send control visibly disabled until there is content', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const sendButton = screen.getByLabelText('發送訊息');

    expect(sendButton).toBeDisabled();
    expect(sendButton.className).toBeTruthy();
  });

  it('should keep the compact pill shell for short single-line text', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByLabelText('訊息輸入框');

    fireEvent.change(input, { target: { value: 'short question' } });

    expect(input.closest('.areqa-chat-input-shell-expanded')).not.toBeInTheDocument();
  });

  it('should use the attachment-like rounded rectangle shell for long or multiline text', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByLabelText('訊息輸入框');

    fireEvent.change(input, {
      target: {
        value: 'prompt: combine conversational AI avatars with Socratic tutoring and pedagogical instruction following.',
      },
    });

    expect(input.closest('.areqa-chat-input-shell-expanded')).toBeInTheDocument();
  });

  it.each([
    '$$x^2 + y^2 = z^2$$',
    '請幫我根據此產出教學圖\n\n### 統計判讀\n**顯著不等於重要**：$p < .05$\n- 比較效果量 $R^2$\n- 檢查樣本偏誤',
  ])('keeps Markdown and LaTeX as plain draft text and submits the original source (%#)', (draft) => {
    const { container } = render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByPlaceholderText(/^問問 AREQA$/);

    fireEvent.change(input, { target: { value: draft } });

    expect(input).toHaveValue(draft);
    expect(screen.queryByLabelText('LaTeX 預覽')).not.toBeInTheDocument();
    expect(container.querySelector('.areqa-chat-input-math-preview')).not.toBeInTheDocument();
    expect(container.querySelector('.katex')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '統計判讀' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/發送訊息/i));
    expect(mockOnSend).toHaveBeenCalledWith(draft);
  });

  it('submits the original Markdown and math source in Create Image mode without rendering a preview', async () => {
    render(<ChatInput onSend={mockOnSend} />);
    const draft = '### 教學圖\n**統計顯著性**：$p < .05$';
    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: draft } });
    expect(screen.getByLabelText('訊息輸入框')).toHaveValue(draft);
    expect(screen.queryByLabelText('LaTeX 預覽')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('發送訊息'));
    expect(mockOnSend).toHaveBeenCalledWith(draft, [], { createImage: true });
  });

  it('should clear the text input immediately while send is still pending', async () => {
    let resolveSend: (value?: void | { completed: boolean }) => void = () => {};
    const pendingSend = vi.fn(() => new Promise<void | { completed: boolean }>((resolve) => {
      resolveSend = resolve;
    }));
    render(<ChatInput onSend={pendingSend} />);
    const input = screen.getByLabelText('訊息輸入框');

    fireEvent.change(input, { target: { value: 'explain this paper' } });
    fireEvent.click(screen.getByLabelText(/發送訊息/i));

    expect(pendingSend).toHaveBeenCalledWith('explain this paper');
    expect(input).toHaveValue('');

    resolveSend({ completed: true });
    await waitFor(() => expect(input).toHaveValue(''));
  });

  it('should show quote preview when quotedText is provided', () => {
    (useChatStore as any).mockImplementation((selector: any) => {
      const state = {
        quotedText: 'this is a quote',
        setQuotedText: mockSetQuotedText,
      };
      return typeof selector === 'function' ? selector(state) : state;
    });

    render(<ChatInput onSend={mockOnSend} />);
    expect(screen.getByText('this is a quote')).toBeDefined();
    expect(screen.getByLabelText(/取消引用/i)).toBeDefined();
  });

  it('should call setQuotedText(null) when close button is clicked', () => {
    (useChatStore as any).mockImplementation((selector: any) => {
      const state = {
        quotedText: 'this is a quote',
        setQuotedText: mockSetQuotedText,
      };
      return typeof selector === 'function' ? selector(state) : state;
    });

    render(<ChatInput onSend={mockOnSend} />);
    const closeBtn = screen.getByLabelText(/取消引用/i);
    fireEvent.click(closeBtn);
    
    expect(mockSetQuotedText).toHaveBeenCalledWith(null);
  });

  it('should merge quote into message when sending', async () => {
    (useChatStore as any).mockImplementation((selector: any) => {
      const state = {
        quotedText: 'quoted content',
        setQuotedText: mockSetQuotedText,
      };
      return typeof selector === 'function' ? selector(state) : state;
    });

    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByPlaceholderText(/^問問 AREQA$/);
    
    fireEvent.change(input, { target: { value: 'my question' } });
    fireEvent.click(screen.getByLabelText(/發送訊息/i));
    
    expect(mockOnSend).toHaveBeenCalledWith(expect.stringContaining('> quoted content'));
    expect(mockOnSend).toHaveBeenCalledWith(expect.stringContaining('my question'));
    await waitFor(() => expect(mockSetQuotedText).toHaveBeenCalledWith(null));
  });

  it('should send selected attachments with an otherwise empty message', () => {
    const attachment = new File(['notes'], 'notes.md', { type: 'text/markdown' });
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: [attachment] } });
    expect(screen.getByLabelText('待送附件')).toBeInTheDocument();
    expect(screen.getByTitle('notes.md')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/發送訊息/i));

    expect(mockOnSend).toHaveBeenCalledWith('', [attachment]);
  });

  it('accepts up to ten attachments and rejects an eleventh', () => {
    const files = (count: number, prefix: string) => Array.from({ length: count }, (_, index) => (
      new File(['notes'], `${prefix}-${index}.txt`, { type: 'text/plain' })
    ));
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: files(10, 'ok') } });
    expect(screen.getAllByTitle(/^ok-\d\.txt$/)).toHaveLength(10);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: files(1, 'extra') } });
    expect(screen.queryByTitle('extra-0.txt')).not.toBeInTheDocument();
  });

  it('should accept txt attachments with a generic browser MIME type', () => {
    const attachment = new File(['script'], 'script.txt', { type: 'application/octet-stream' });
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: [attachment] } });
    expect(screen.getByTitle('script.txt')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/發送訊息/i));

    expect(mockOnSend).toHaveBeenCalledWith('', [attachment]);
  });

  it('should attach pasted images and send them with preview metadata', async () => {
    const pastedImage = new File(['image-data'], 'clipboard.png', { type: 'image/png' });
    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByLabelText('訊息輸入框');

    const pasteEvent = createEvent.paste(input);
    Object.defineProperty(pasteEvent, 'clipboardData', {
      value: {
        items: [
          {
            kind: 'file',
            type: 'image/png',
            getAsFile: () => pastedImage,
          },
        ],
      },
    });
    fireEvent(input, pasteEvent);

    expect(await screen.findByTitle(/^pasted-image-.*\.png$/)).toBeInTheDocument();
    expect(screen.getByAltText('圖片附件預覽')).toHaveAttribute('src', expect.stringMatching(/^blob:pasted-image-/));
    expect(screen.getByLabelText('待送附件').closest('.areqa-chat-input-shell-has-attachments')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/發送訊息/i));

    await waitFor(() => {
      expect(mockOnSend).toHaveBeenCalledWith(
        '',
        [expect.objectContaining({
          name: expect.stringMatching(/^pasted-image-.*\.png$/),
          type: 'image/png',
        })],
      );
    });
  });

  it('should attach files dropped anywhere in the window', async () => {
    const droppedFile = new File(['notes'], 'dropped-notes.txt', { type: 'text/plain' });
    render(<ChatInput onSend={mockOnSend} />);

    const dragEnterEvent = new Event('dragenter', { bubbles: true, cancelable: true });
    Object.defineProperty(dragEnterEvent, 'dataTransfer', {
      value: { types: ['Files'], files: [droppedFile], dropEffect: 'copy' },
    });
    fireEvent(window, dragEnterEvent);
    expect(screen.getByText('放開即可附加檔案')).toBeInTheDocument();

    const dropEvent = new Event('drop', { bubbles: true, cancelable: true });
    Object.defineProperty(dropEvent, 'dataTransfer', {
      value: { types: ['Files'], files: [droppedFile], dropEffect: 'copy' },
    });
    fireEvent(window, dropEvent);

    await waitFor(() => {
      expect(screen.queryByText('放開即可附加檔案')).not.toBeInTheDocument();
      expect(screen.getByTitle('dropped-notes.txt')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByLabelText(/發送訊息/i));
    expect(mockOnSend).toHaveBeenCalledWith('', [droppedFile]);
  });

  it('should ignore drags that start from components inside the website', () => {
    const draggedFile = new File(['logo'], 'areqa-logo.png', { type: 'image/png' });
    render(
      <>
        <img src="/logo.png" alt="AREQA logo" draggable />
        <ChatInput onSend={mockOnSend} />
      </>,
    );

    fireEvent.dragStart(screen.getByAltText('AREQA logo'));

    const dragEnterEvent = new Event('dragenter', { bubbles: true, cancelable: true });
    Object.defineProperty(dragEnterEvent, 'dataTransfer', {
      value: { types: ['Files'], files: [draggedFile], dropEffect: 'copy' },
    });
    fireEvent(window, dragEnterEvent);

    expect(screen.queryByText('放開即可附加檔案')).not.toBeInTheDocument();

    const dropEvent = new Event('drop', { bubbles: true, cancelable: true });
    Object.defineProperty(dropEvent, 'dataTransfer', {
      value: { types: ['Files'], files: [draggedFile], dropEffect: 'copy' },
    });
    fireEvent(window, dropEvent);

    expect(screen.queryByTitle('areqa-logo.png')).not.toBeInTheDocument();
  });

  it('should remove a pending attachment before sending', () => {
    const attachment = new File(['notes'], 'notes.txt', { type: 'text/plain' });
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: [attachment] } });
    fireEvent.click(screen.getByLabelText('刪除 notes.txt'));

    expect(screen.queryByLabelText('待送附件')).not.toBeInTheDocument();
    expect(screen.getByLabelText(/發送訊息/i)).toBeDisabled();
  });

  it('should revoke image preview URLs when image attachments are removed', async () => {
    const attachment = new File(['image'], 'photo.png', { type: 'image/png' });
    render(<ChatInput onSend={mockOnSend} />);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: [attachment] } });
    expect(await screen.findByTitle('photo.png')).toBeInTheDocument();
    expect(screen.getByAltText('圖片附件預覽')).toHaveAttribute('src', 'blob:photo.png');
    fireEvent.click(screen.getByLabelText('刪除 photo.png'));

    await waitFor(() => {
      expect(revokeObjectUrlMock).toHaveBeenCalledWith('blob:photo.png');
    });
  });

  it('should preserve draft text and attachments when sending fails', async () => {
    const attachment = new File(['notes'], 'notes.txt', { type: 'text/plain' });
    const failedSend = vi.fn().mockRejectedValue(new Error('network failure'));
    render(<ChatInput onSend={failedSend} />);

    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: 'retry this' } });
    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: [attachment] } });
    fireEvent.click(screen.getByLabelText(/發送訊息/i));

    await waitFor(() => expect(failedSend).toHaveBeenCalledWith('retry this', [attachment]));
    await waitFor(() => expect(screen.getByLabelText('訊息輸入框')).toHaveValue('retry this'));
    expect(screen.getByLabelText('待送附件')).toBeInTheDocument();
  });

  it('should send on Enter but not while an IME composition is active', () => {
    render(<ChatInput onSend={mockOnSend} />);
    const input = screen.getByLabelText('訊息輸入框');

    fireEvent.change(input, { target: { value: 'composed text' } });
    const composingEvent = createEvent.keyDown(input, { key: 'Enter' });
    Object.defineProperty(composingEvent, 'isComposing', { value: true });
    fireEvent(input, composingEvent);
    expect(mockOnSend).not.toHaveBeenCalled();

    const completedEvent = createEvent.keyDown(input, { key: 'Enter' });
    Object.defineProperty(completedEvent, 'isComposing', { value: false });
    fireEvent(input, completedEvent);
    expect(mockOnSend).toHaveBeenCalledWith('composed text');
  });

  it('should show the stop control and call onStop while streaming', () => {
    const onStop = vi.fn();
    render(<ChatInput onSend={mockOnSend} isStreaming onStop={onStop} />);

    expect(screen.queryByLabelText('發送訊息')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('停止生成'));
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('shows Stop for image preparation and prevents Enter from sending another turn', () => {
    const onStop = vi.fn();
    render(<ChatInput onSend={mockOnSend} isGeneratingImage onStop={onStop} />);
    expect(screen.queryByLabelText('發送訊息')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '另一個請求' } });
    fireEvent.keyDown(screen.getByLabelText('訊息輸入框'), { key: 'Enter' });
    expect(mockOnSend).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText('停止生成'));
    expect(onStop).toHaveBeenCalledOnce();
  });

  it('stops the image instead of closing live voice when both are active', () => {
    const onStop = vi.fn();
    const onCloseLiveVoice = vi.fn();
    render(<ChatInput onSend={mockOnSend} isGeneratingImage onStop={onStop} isLiveVoiceActive onCloseLiveVoice={onCloseLiveVoice} />);
    fireEvent.click(screen.getByLabelText('停止生成'));
    expect(onStop).toHaveBeenCalledOnce();
    expect(onCloseLiveVoice).not.toHaveBeenCalled();
    expect(screen.queryByLabelText('結束語音')).not.toBeInTheDocument();
  });

  it('does not restore an intentionally cancelled image draft over the next turn', async () => {
    let finish!: (result: { completed: boolean; cancelled: boolean }) => void;
    mockOnSend.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    render(<ChatInput onSend={mockOnSend} />);
    fireEvent.click(screen.getByLabelText('新增'));
    fireEvent.click(await screen.findByText('Create Image'));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '畫一張細胞圖' } });
    fireEvent.click(screen.getByLabelText('發送訊息'));
    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '新的草稿' } });
    finish({ completed: false, cancelled: true });
    await waitFor(() => expect(screen.getByLabelText('訊息輸入框')).toHaveValue('新的草稿'));
    expect(screen.queryByLabelText('Cancel Create Image')).not.toBeInTheDocument();
  });

  it('should replace the voice and send controls while live voice is active', () => {
    const onToggleLiveVoiceMute = vi.fn();
    const onToggleLiveVoiceAvatar = vi.fn();
    const onCloseLiveVoice = vi.fn();
    render(
      <ChatInput
        onSend={mockOnSend}
        onOpenLiveTutor={vi.fn()}
        isLiveVoiceActive
        isLiveVoiceMuted
        isLiveVoiceAvatarEnabled
        onToggleLiveVoiceMute={onToggleLiveVoiceMute}
        onToggleLiveVoiceAvatar={onToggleLiveVoiceAvatar}
        onCloseLiveVoice={onCloseLiveVoice}
      />,
    );

    expect(screen.queryByLabelText('開啟即時語音')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('發送訊息')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('取消靜音'));
    fireEvent.click(screen.getByLabelText('關閉虛擬角色'));
    fireEvent.click(screen.getByLabelText('結束語音'));
    expect(onToggleLiveVoiceMute).toHaveBeenCalledOnce();
    expect(onToggleLiveVoiceAvatar).toHaveBeenCalledOnce();
    expect(onCloseLiveVoice).toHaveBeenCalledOnce();
  });

  it('sends a selected file while voice remains open', async () => {
    const onCloseLiveVoice = vi.fn();
    const file = new File(['The answer is cobalt.'], 'notes.txt', { type: 'text/plain' });
    render(<ChatInput onSend={mockOnSend} isLiveVoiceActive onCloseLiveVoice={onCloseLiveVoice} />);

    fireEvent.change(screen.getByLabelText('選擇附件'), { target: { files: [file] } });
    fireEvent.click(screen.getByLabelText('發送訊息'));

    await waitFor(() => expect(mockOnSend).toHaveBeenCalledWith('', [file]));
    expect(onCloseLiveVoice).not.toHaveBeenCalled();
  });

  it('should show the avatar toggle off state while live voice avatar is disabled', () => {
    const onToggleLiveVoiceAvatar = vi.fn();
    render(
      <ChatInput
        onSend={mockOnSend}
        isLiveVoiceActive
        isLiveVoiceAvatarEnabled={false}
        onToggleLiveVoiceAvatar={onToggleLiveVoiceAvatar}
      />,
    );

    fireEvent.click(screen.getByLabelText('開啟虛擬角色'));

    expect(onToggleLiveVoiceAvatar).toHaveBeenCalledOnce();
  });

  it('should show live voice as the primary action while the composer is empty', () => {
    const onOpenLiveTutor = vi.fn();
    render(<ChatInput onSend={mockOnSend} onOpenLiveTutor={onOpenLiveTutor} />);

    expect(screen.queryByLabelText('發送訊息')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('開啟即時語音'));

    expect(onOpenLiveTutor).toHaveBeenCalledOnce();
  });

  it('should replace live voice with send when the composer has text', () => {
    const onOpenLiveTutor = vi.fn();
    render(<ChatInput onSend={mockOnSend} onOpenLiveTutor={onOpenLiveTutor} />);

    fireEvent.change(screen.getByLabelText('訊息輸入框'), { target: { value: '000' } });

    expect(screen.queryByLabelText('開啟即時語音')).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('發送訊息'));
    expect(mockOnSend).toHaveBeenCalledWith('000');
  });

  it('should record speech to text and insert the transcript into the composer', async () => {
    render(<ChatInput onSend={mockOnSend} onOpenLiveTutor={vi.fn()} />);

    fireEvent.click(screen.getByLabelText('語音輸入'));
    expect(await screen.findByLabelText('確認語音輸入')).toBeInTheDocument();
    const waveformBars = document.querySelectorAll('[style*="--wave-level"]');
    expect(waveformBars).toHaveLength(34);
    expect(waveformBars[0]?.getAttribute('style')).not.toContain('--wave-index');
    fireEvent.click(screen.getByLabelText('確認語音輸入'));

    await waitFor(() => {
      expect(transcribeSpeech).toHaveBeenCalledWith(expect.any(Blob), 'zh-TW');
      expect(screen.getByLabelText('訊息輸入框')).toHaveValue('語音輸入完成');
    });
    expect(stopTrackMock).toHaveBeenCalled();
  });

  it('should normalize Chinese dictation to Traditional Chinese when English UI is selected', async () => {
    window.localStorage.setItem('areqa:interface-language', 'en');
    vi.mocked(transcribeSpeech).mockResolvedValue('请解释这篇论文');
    render(
      <UserPreferencesProvider>
        <ChatInput onSend={mockOnSend} onOpenLiveTutor={vi.fn()} />
      </UserPreferencesProvider>,
    );

    fireEvent.click(screen.getByLabelText('Voice dictation'));
    expect(await screen.findByLabelText('Confirm dictation')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Confirm dictation'));

    await waitFor(() => {
      expect(transcribeSpeech).toHaveBeenCalledWith(expect.any(Blob), 'en');
      expect(screen.getByLabelText('Message input')).toHaveValue('請解釋這篇論文');
    });
  });

  describe('Topic Finder conversation', () => {
    const useEnglishProfile = () => {
      (useChatStore as any).mockImplementation((selector: any) => {
        const state = {
          useRag: false, useWebSearch: false, forceThink: false, tutorProfile: 'english', quotedText: null,
          toggleRag: vi.fn(), toggleWebSearch: mockToggleWebSearch, toggleThink: vi.fn(),
          setTutorProfile: mockSetTutorProfile, setQuotedText: mockSetQuotedText,
        };
        return typeof selector === 'function' ? selector(state) : state;
      });
    };

    it('keeps only file upload in the add menu', async () => {
      render(<ChatInput onSend={mockOnSend} topicFinder />);

      fireEvent.click(screen.getByLabelText('新增'));

      expect(await screen.findByText('上傳檔案')).toBeInTheDocument();
      expect(screen.queryByText('Create Image')).not.toBeInTheDocument();
      expect(screen.queryByText('English Tutor')).not.toBeInTheDocument();
    });

    it('hides a Chat-side English Tutor selection without clearing it', () => {
      useEnglishProfile();
      render(<ChatInput onSend={mockOnSend} topicFinder placeholder="說說你最近卡住的問題……" />);

      expect(screen.queryByText('English Tutor')).not.toBeInTheDocument();
      expect(screen.getByLabelText('新增')).toHaveAttribute('aria-pressed', 'false');
      expect(screen.getByLabelText('訊息輸入框')).toHaveAttribute('placeholder', '說說你最近卡住的問題……');
      fireEvent.keyDown(screen.getByLabelText('訊息輸入框'), { key: 'Backspace' });
      expect(mockSetTutorProfile).not.toHaveBeenCalled();
    });

    it('pastes a copied question as text only, without its modes', () => {
      render(<ChatInput onSend={mockOnSend} topicFinder />);
      const input = screen.getByLabelText('訊息輸入框');
      const html = '<span data-areqa-mode="create_image">Create Image</span> <span data-areqa-mode="english_tutor">English Tutor</span> <span>畫圖</span>';
      fireEvent.paste(input, { clipboardData: {
        items: [], getData: (type: string) => (type === 'text/html' ? html : '畫圖'),
      } });

      expect(input).toHaveValue('畫圖');
      expect(mockSetTutorProfile).not.toHaveBeenCalled();
      expect(screen.queryByLabelText('Cancel Create Image')).not.toBeInTheDocument();
    });
  });
});
