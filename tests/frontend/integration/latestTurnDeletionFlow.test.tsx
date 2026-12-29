import React from 'react';
import { App } from 'antd';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatContainer } from '@/components/ChatContainer';
import { useChatStore } from '@/store/chat';
import { useConversationStore } from '@/store/conversation';
import { useLiveTutorStore } from '@/store/liveTutor';
import { databaseService } from '@/services/database';

const {
  TEST_USER_ID,
  TEST_CONVERSATION_ID,
  PREVIOUS_USER_MESSAGE,
  PREVIOUS_ASSISTANT_MESSAGE,
  LATEST_USER_MESSAGE,
  LATEST_ASSISTANT_MESSAGE,
} = vi.hoisted(() => ({
  TEST_USER_ID: 'user-integration',
  TEST_CONVERSATION_ID: 'conversation-integration',
  PREVIOUS_USER_MESSAGE: '上一輪問題',
  PREVIOUS_ASSISTANT_MESSAGE: '上一輪回答',
  LATEST_USER_MESSAGE: '最新問題',
  LATEST_ASSISTANT_MESSAGE: '最新回答',
}));

const authState = {
  user: { id: TEST_USER_ID },
  isInitialized: true,
  validateSession: vi.fn().mockResolvedValue(true),
};

vi.mock('@/store/auth', () => ({
  initializeAuth: vi.fn().mockResolvedValue(undefined),
  useAuthStore: Object.assign(
    (selector: (state: typeof authState) => unknown) => selector(authState),
    { getState: () => authState },
  ),
}));

vi.mock('@/database/db', () => ({
  getCurrentUserId: vi.fn(() => TEST_USER_ID),
}));

vi.mock('@/services/database', () => ({
  databaseService: {
    conversation: {
      clearGuestData: vi.fn().mockResolvedValue(undefined),
      getAll: vi.fn().mockResolvedValue([]),
      branch: vi.fn(),
    },
    note: {
      clearGuestData: vi.fn().mockResolvedValue(undefined),
      getAll: vi.fn().mockResolvedValue([]),
      addFromMessage: vi.fn(),
      delete: vi.fn(),
    },
    message: {
      deleteManyByConversationId: vi.fn().mockResolvedValue(undefined),
      updateFeedback: vi.fn().mockResolvedValue(undefined),
      getByConversationId: vi.fn(),
    },
  },
}));

vi.mock('@/services/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/services/chat')>();
  return {
    ...actual,
    sendMessage: vi.fn().mockResolvedValue({ completed: true }),
    initializeChatService: vi.fn().mockResolvedValue(undefined),
    cancelCurrentStream: vi.fn().mockResolvedValue(undefined),
    regenerateMessage: vi.fn().mockResolvedValue(undefined),
    editUserMessage: vi.fn().mockResolvedValue(undefined),
  };
});

vi.mock('@/services/syncService', () => ({
  syncService: {
    pullFromCloud: vi.fn().mockResolvedValue(undefined),
    pullConversationMessages: vi.fn().mockResolvedValue(undefined),
  },
}));

vi.mock('@/services/authenticatedFetch', () => ({
  authenticatedFetch: vi.fn(),
}));

vi.mock('@/lib/supabase', () => ({
  supabase: {
    auth: {
      getSession: vi.fn().mockResolvedValue({ data: { session: { user: { id: TEST_USER_ID } } } }),
      getUser: vi.fn().mockResolvedValue({ data: { user: { id: TEST_USER_ID } }, error: null }),
      signOut: vi.fn().mockResolvedValue({ error: null }),
      onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: vi.fn() } } })),
    },
  },
}));

vi.mock('@/utils/logger', () => ({
  logger: {
    error: vi.fn(),
    info: vi.fn(),
    warn: vi.fn(),
    debug: vi.fn(),
  },
}));

vi.mock('@/components/ConversationList', () => ({
  ConversationList: () => <div data-testid="conversation-list" />,
}));

vi.mock('@/components/ChatInput', () => ({
  ChatInput: () => <div data-testid="chat-input" />,
}));

vi.mock('@/components/TextSelectionToolbar', () => ({ TextSelectionToolbar: () => null }));
vi.mock('@/components/GumPanel', () => ({ GumPanel: () => null }));
vi.mock('@/components/LiveTutor', () => ({ LiveTutorPanel: () => null }));
vi.mock('@/utils/exportChat', () => ({
  exportToMarkdown: vi.fn(),
  exportToDocx: vi.fn(),
  exportToPdf: vi.fn(),
}));

describe('Latest turn deletion integration flow', () => {
  const mockScrollTo = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollTo = mockScrollTo;
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      callback(0);
      return 0;
    });
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    authState.user = { id: TEST_USER_ID };
    authState.isInitialized = true;
    useLiveTutorStore.setState({
      isOpen: false,
      status: 'idle',
      isMuted: false,
      avatarEnabled: false,
      closeRequestId: 0,
      userTranscript: '',
      assistantTranscript: '',
      error: null,
    });
    useConversationStore.setState({
      conversations: [{
        id: TEST_CONVERSATION_ID,
        userId: TEST_USER_ID,
        title: 'Integration conversation',
        createdAt: new Date('2026-09-09T00:00:00.000Z'),
        updatedAt: new Date('2026-09-09T00:00:03.000Z'),
        messageCount: 4,
        lastMessagePreview: LATEST_ASSISTANT_MESSAGE,
      }],
      activeConversationId: TEST_CONVERSATION_ID,
      isLoading: false,
      isMessageHandoffLoading: false,
      error: null,
      streamingTitles: {},
    });
    useChatStore.getState().resetStreamingState();
    useChatStore.setState({
      messages: [
        {
          id: 'user-previous',
          userId: TEST_USER_ID,
          conversationId: TEST_CONVERSATION_ID,
          role: 'user',
          content: PREVIOUS_USER_MESSAGE,
          createdAt: new Date('2026-09-09T00:00:00.000Z'),
        },
        {
          id: 'assistant-previous',
          userId: TEST_USER_ID,
          conversationId: TEST_CONVERSATION_ID,
          role: 'assistant',
          content: PREVIOUS_ASSISTANT_MESSAGE,
          createdAt: new Date('2026-09-09T00:00:01.000Z'),
        },
        {
          id: 'user-latest',
          userId: TEST_USER_ID,
          conversationId: TEST_CONVERSATION_ID,
          role: 'user',
          content: LATEST_USER_MESSAGE,
          createdAt: new Date('2026-09-09T00:00:02.000Z'),
        },
        {
          id: 'assistant-latest',
          userId: TEST_USER_ID,
          conversationId: TEST_CONVERSATION_ID,
          role: 'assistant',
          content: LATEST_ASSISTANT_MESSAGE,
          createdAt: new Date('2026-09-09T00:00:03.000Z'),
        },
      ],
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  async function renderChatContainer() {
    let result: ReturnType<typeof render> | undefined;
    await act(async () => {
      result = render(
        <App>
          <UserPreferencesProvider initialPreferences={{ theme: 'system', language: 'zh-TW' }}>
            <ChatContainer />
          </UserPreferencesProvider>
        </App>,
      );
    });
    return result;
  }

  it('deletes the bottom user query and assistant reply from the rendered chat and persistence', async () => {
    await renderChatContainer();

    await act(async () => {
      const menus = screen.getAllByRole('button', { name: '更多回覆操作' });
      fireEvent.click(menus[menus.length - 1]);
      fireEvent.click(await screen.findByRole('menuitem', { name: '刪除對話' }));
    });
    const dialog = await screen.findByRole('dialog', { name: /刪除這輪對話/ });
    expect(databaseService.message.deleteManyByConversationId).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: /^刪\s*除$/ }));

    await waitFor(() => {
      expect(screen.queryByText(LATEST_USER_MESSAGE)).not.toBeInTheDocument();
      expect(screen.queryByText(LATEST_ASSISTANT_MESSAGE)).not.toBeInTheDocument();
    });
    expect(screen.getByText(PREVIOUS_USER_MESSAGE)).toBeInTheDocument();
    expect(screen.getByText(PREVIOUS_ASSISTANT_MESSAGE)).toBeInTheDocument();
    expect(databaseService.message.deleteManyByConversationId).toHaveBeenCalledWith(
      TEST_CONVERSATION_ID,
      ['user-latest', 'assistant-latest'],
    );
  }, 15000);

  it('keeps the latest turn when the confirmation is cancelled', async () => {
    await renderChatContainer();
    const menus = screen.getAllByRole('button', { name: '更多回覆操作' });
    fireEvent.click(menus[menus.length - 1]);
    fireEvent.click(await screen.findByRole('menuitem', { name: '刪除對話' }));
    const dialog = await screen.findByRole('dialog', { name: /刪除這輪對話/ });
    fireEvent.click(within(dialog).getByRole('button', { name: /^取\s*消$/ }));

    await waitFor(() => expect(screen.queryByRole('dialog', { name: /刪除這輪對話/ })).not.toBeInTheDocument());
    expect(screen.getByText(LATEST_USER_MESSAGE)).toBeInTheDocument();
    expect(screen.getByText(LATEST_ASSISTANT_MESSAGE)).toBeInTheDocument();
    expect(databaseService.message.deleteManyByConversationId).not.toHaveBeenCalled();
  }, 15000);

  it('shows the delete action only on the bottom assistant reply', async () => {
    await renderChatContainer();

    const menus = screen.getAllByRole('button', { name: '更多回覆操作' });
    expect(menus).toHaveLength(2);
    fireEvent.click(menus[0]);
    expect(within(await screen.findByRole('menu')).queryByRole('menuitem', { name: '刪除對話' })).not.toBeInTheDocument();
    fireEvent.click(menus[0]);
    fireEvent.click(menus[1]);
    expect(await screen.findByRole('menuitem', { name: '刪除對話' })).toBeInTheDocument();
  }, 15000);

  it('shows the scroll-to-bottom button after scrolling up in normal chat mode', async () => {
    const view = await renderChatContainer();
    const messageArea = view?.container.querySelector('.areqa-chat-message-area') as HTMLDivElement;
    const scrollContainer = view?.container.querySelector('.areqa-message-list') as HTMLDivElement;

    expect(messageArea).not.toHaveClass('areqa-chat-message-area-live-tutor');
    expect(useLiveTutorStore.getState().isOpen).toBe(false);

    Object.defineProperty(scrollContainer, 'scrollHeight', { value: 1600, configurable: true });
    Object.defineProperty(scrollContainer, 'scrollTop', { value: 420, configurable: true });
    Object.defineProperty(scrollContainer, 'clientHeight', { value: 600, configurable: true });

    fireEvent.scroll(scrollContainer);

    const scrollButton = screen.getByRole('button', { name: '滑動到底部' });
    expect(scrollButton).toHaveClass('areqa-message-scroll-button');

    mockScrollTo.mockClear();
    fireEvent.click(scrollButton);

    expect(mockScrollTo).toHaveBeenCalledWith(expect.objectContaining({
      top: 1600,
      behavior: 'smooth',
    }));
  }, 15000);

  it('removes the latest turn from the UI even when persistence deletion fails', async () => {
    vi.mocked(databaseService.message.deleteManyByConversationId).mockRejectedValueOnce(
      new Error('IndexedDB unavailable'),
    );

    await renderChatContainer();

    await act(async () => {
      const menus = screen.getAllByRole('button', { name: '更多回覆操作' });
      fireEvent.click(menus[menus.length - 1]);
      fireEvent.click(await screen.findByRole('menuitem', { name: '刪除對話' }));
    });
    const dialog = await screen.findByRole('dialog', { name: /刪除這輪對話/ });
    expect(databaseService.message.deleteManyByConversationId).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: /^刪\s*除$/ }));

    await waitFor(() => {
      expect(screen.queryByText(LATEST_USER_MESSAGE)).not.toBeInTheDocument();
      expect(screen.queryByText(LATEST_ASSISTANT_MESSAGE)).not.toBeInTheDocument();
    });
    expect(screen.getByText('已刪除這輪對話')).toBeInTheDocument();
  }, 15000);

  it('creates an independent branch without leaving the source and returns to the original reply', async () => {
    const source = useConversationStore.getState().conversations[0];
    const sourceMessages = useChatStore.getState().messages;
    const branchId = 'created-branch';
    const branchMessages = sourceMessages.slice(0, 2).map(message => ({
      ...message, id: `branch-${message.id}`, conversationId: branchId,
    }));
    vi.mocked(databaseService.conversation.branch).mockResolvedValue({
      ...source,
      id: branchId,
      title: 'Branch title',
      messageCount: branchMessages.length,
      lastMessagePreview: PREVIOUS_ASSISTANT_MESSAGE,
      branchOrigin: {
        conversationId: source.id,
        messageId: 'assistant-previous',
        title: source.title,
        copiedMessageId: 'branch-assistant-previous',
      },
    });
    const branchLocalMessage = {
      ...sourceMessages[2], id: 'branch-local', conversationId: branchId, content: '分支的新問題',
    };
    vi.mocked(databaseService.message.getByConversationId)
      .mockImplementation(async id => id === branchId ? [...branchMessages, branchLocalMessage] : sourceMessages);

    const view = await renderChatContainer();
    const sourceReply = view!.container.querySelector('[data-message-id="assistant-previous"]') as HTMLElement;
    const scrollIntoView = vi.spyOn(HTMLElement.prototype, 'scrollIntoView');
    scrollIntoView.mockClear();
    fireEvent.click(screen.getAllByRole('button', { name: '更多回覆操作' })[0]);
    fireEvent.click(await screen.findByRole('menuitem', { name: '建立新對話分支' }));

    const toBranch = await screen.findByRole('button', { name: '到分支 · Branch title' });
    expect(useConversationStore.getState().activeConversationId).toBe(source.id);
    const laterReply = screen.getByText(LATEST_ASSISTANT_MESSAGE);
    expect(laterReply).toBeVisible();
    expect(laterReply.compareDocumentPosition(toBranch) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(databaseService.conversation.branch).toHaveBeenCalledExactlyOnceWith(
      source.id,
      'assistant-previous',
      expect.any(String),
      `分支 · ${source.title}`,
    );
    fireEvent.click(toBranch);

    const fromSource = await screen.findByRole('button', { name: `從 · ${source.title}` });
    expect(useConversationStore.getState().activeConversationId).toBe(branchId);
    const inheritedReply = screen.getByText(PREVIOUS_ASSISTANT_MESSAGE);
    const localQuestion = screen.getByText('分支的新問題');
    expect(inheritedReply.compareDocumentPosition(fromSource) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(fromSource.compareDocumentPosition(localQuestion) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText(LATEST_ASSISTANT_MESSAGE)).not.toBeInTheDocument();

    fireEvent.click(fromSource);
    await waitFor(() => expect(useConversationStore.getState().activeConversationId).toBe(source.id));
    expect(screen.getByText(LATEST_ASSISTANT_MESSAGE)).toBeVisible();
    expect(screen.queryByRole('button', { name: `從 · ${source.title}` })).not.toBeInTheDocument();
    const returnedReply = view!.container.querySelector('[data-message-id="assistant-previous"]');
    expect(sourceReply).not.toBeNull();
    expect(returnedReply).not.toBeNull();
    expect(scrollIntoView.mock.contexts).toContain(returnedReply);
    scrollIntoView.mockRestore();
  }, 15000);
});
