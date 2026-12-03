import 'fake-indexeddb/auto';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { syncService } from '@/services/syncService';
import { db } from '@/database/db';
import { supabase } from '@/lib/supabase';
import type { Conversation, ImageBlock, Message } from '@/database/schema';

// Mock dependencies
const mockReload = vi.fn();
Object.defineProperty(window, 'location', {
  value: { reload: mockReload },
  writable: true
});

// Mock logger to avoid cluttering test output
vi.mock('@/utils/logger', () => ({
  logger: {
    error: vi.fn(),
    info: vi.fn(),
    warn: vi.fn(),
    debug: vi.fn()
  }
}));

// Mock getCurrentUserId
vi.mock('@/database/db', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/database/db')>();
  return {
    ...actual,
    getCurrentUserId: vi.fn(() => 'user_123'),
  };
});

// Create a variable to control what supabase returns
let mockSupabaseResponse: any = { data: [], error: null };
let mockSupabaseMsgResponse: any = { data: [], error: null };
let mockSupabaseNoteResponse: any = { data: [], error: null };
const createSelectQuery = (responseProvider: () => any) => {
  const filters: Array<{ column: string; value: unknown }> = [];
  const query = {
    select: vi.fn(() => query),
    eq: vi.fn((column: string, value: unknown) => {
      filters.push({ column, value });
      return query;
    }),
    order: vi.fn(() => query),
    range: vi.fn((from: number, to: number) => {
      const response = responseProvider();
      if (response.error) return Promise.resolve(response);
      const data = Array.isArray(response.data) ? response.data : [];
      const filtered = filters.reduce((rows, filter) => {
        if (filter.column === 'conversation_id') {
          return rows.filter((row: any) => row.conversation_id === filter.value);
        }
        return rows;
      }, data);
      return Promise.resolve({ data: filtered.slice(from, to + 1), error: null });
    }),
  };
  return query;
};
const { mockConversationUpsert, mockMessageUpsert, mockNoteUpsert } = vi.hoisted(() => ({
  mockConversationUpsert: vi.fn(),
  mockMessageUpsert: vi.fn(),
  mockNoteUpsert: vi.fn(),
}));
const { mockMessageDelete, mockMessageDeleteEq, mockNoteDelete, mockNoteDeleteEq } = vi.hoisted(() => ({
  mockMessageDelete: vi.fn(),
  mockMessageDeleteEq: vi.fn(),
  mockNoteDelete: vi.fn(),
  mockNoteDeleteEq: vi.fn(),
}));

vi.mock('@/lib/supabase', () => ({
  supabase: {
    from: vi.fn().mockImplementation((table) => {
      if (table === 'conversations') {
        const selectQuery = createSelectQuery(() => mockSupabaseResponse);
        return {
          select: selectQuery.select,
          eq: selectQuery.eq,
          order: selectQuery.order,
          range: selectQuery.range,
          upsert: mockConversationUpsert.mockResolvedValue({ error: null }),
          delete: vi.fn().mockReturnThis()
        };
      }
      if (table === 'messages') {
        const selectQuery = createSelectQuery(() => mockSupabaseMsgResponse);
        return {
          select: selectQuery.select,
          eq: selectQuery.eq,
          order: selectQuery.order,
          range: selectQuery.range,
          upsert: mockMessageUpsert.mockResolvedValue({ error: null }),
          delete: mockMessageDelete
        };
      }
      if (table === 'notes') {
        const selectQuery = createSelectQuery(() => mockSupabaseNoteResponse);
        return {
          select: selectQuery.select,
          eq: selectQuery.eq,
          order: selectQuery.order,
          range: selectQuery.range,
          upsert: mockNoteUpsert.mockResolvedValue({ error: null }),
          delete: mockNoteDelete
        };
      }
      const selectQuery = createSelectQuery(() => ({ data: [], error: null }));
      return {
        select: selectQuery.select,
        eq: selectQuery.eq,
        order: selectQuery.order,
        range: selectQuery.range,
      };
    })
  }
}));

describe('syncService - pullFromCloud', () => {
  beforeEach(async () => {
    mockSupabaseResponse = { data: [], error: null };
    mockSupabaseMsgResponse = { data: [], error: null };
    mockSupabaseNoteResponse = { data: [], error: null };
    mockReload.mockClear();
    mockConversationUpsert.mockClear();
    mockMessageUpsert.mockClear();
    mockNoteUpsert.mockClear();
    mockMessageDelete.mockClear();
    mockMessageDeleteEq.mockClear();
    mockNoteDelete.mockClear();
    mockNoteDeleteEq.mockClear();
    mockMessageDelete.mockReturnValue({ eq: mockMessageDeleteEq });
    mockMessageDeleteEq.mockReturnValue({ eq: mockMessageDeleteEq });
    mockNoteDelete.mockReturnValue({ eq: mockNoteDeleteEq });
    mockNoteDeleteEq.mockReturnValue({ eq: mockNoteDeleteEq });
    await db.open();
    await db.conversations.clear();
    await db.messages.clear();
    await db.messageDeletions.clear();
    await db.messageSyncQueue.clear();
    await db.conversationSyncQueue.clear();
    await db.notes.clear();
  });

  afterEach(async () => {
    vi.clearAllMocks();
    await db.conversations.clear();
    await db.messages.clear();
    await db.messageDeletions.clear();
    await db.messageSyncQueue.clear();
    await db.conversationSyncQueue.clear();
    await db.notes.clear();
  });

  it('takes back rows another account in this browser holds under the same id', async () => {
    // e.g. the owner opens their chat after testing a participant copy in the same browser.
    const later = new Date('2030-01-01T00:00:00Z');
    await db.conversations.put({
      id: 'conv_shared', userId: 'member-1', title: 'Copy', createdAt: later, updatedAt: later,
      messageCount: 1, lastMessagePreview: '', collaboration: { role: 'editor', ownerUserId: 'user_123' },
    });
    await db.messages.put({
      id: 'msg_shared', userId: 'member-1', conversationId: 'conv_shared', role: 'user', content: 'q',
      createdAt: later, updatedAt: later,
    } as Message);
    mockSupabaseResponse = { data: [{
      id: 'conv_shared', user_id: 'user_123', title: 'Original',
      created_at: '2026-11-19T00:00:00Z', updated_at: '2026-11-19T00:00:00Z',
    }], error: null };
    mockSupabaseMsgResponse = { data: [{
      id: 'msg_shared', user_id: 'user_123', conversation_id: 'conv_shared', role: 'user', content: 'q',
      created_at: '2026-11-19T00:00:00Z', updated_at: '2026-11-19T00:00:00Z',
    }], error: null };

    await syncService.pullFromCloud();

    expect(await db.conversations.get('conv_shared')).toEqual(expect.objectContaining({ userId: 'user_123', title: 'Original' }));
    expect((await db.messages.get('msg_shared'))?.userId).toBe('user_123');
  });

  it('should not reload if cloud returns empty array', async () => {
    mockSupabaseResponse = { data: [], error: null };
    mockSupabaseMsgResponse = { data: [], error: null };
    mockSupabaseNoteResponse = { data: [], error: null };

    await syncService.pullFromCloud();

    expect(mockReload).not.toHaveBeenCalled();
    const convs = await db.conversations.toArray();
    expect(convs).toHaveLength(0);
  });

  it('keeps the image retry brief when sending to and restoring from cloud history', async () => {
    const block: ImageBlock = {
      type: 'image_block', slotId: 'image-a', topic: 'Light', purpose: 'diagram',
      imageUrl: 'https://example.test/image.png', sourceUrl: '', sourceDomain: '', caption: 'Light',
      provider: 'generated_image', safetyStatus: 'pass', matchConfidence: 1,
      generationRequest: { prompt: 'Explain this source', language: 'en', referenceBrief: 'Light becomes sugar.' },
    };
    await syncService.pushMessage({ id: 'image-message', userId: 'user_123', conversationId: 'conv_1',
      role: 'assistant', content: 'Image ready', answerBlocks: [block], createdAt: new Date() });
    expect(mockMessageUpsert).toHaveBeenCalledWith(expect.objectContaining({ answer_blocks: [block] }));
    mockSupabaseMsgResponse = { data: [{ id: 'image-message', user_id: 'user_123', conversation_id: 'conv_1',
      role: 'assistant', content: 'Image ready', answer_blocks: [block], created_at: new Date().toISOString() }], error: null };
    await syncService.pullConversationMessages('conv_1', 'user_123');
    expect((await db.messages.get('image-message'))?.answerBlocks?.[0]).toMatchObject({ generationRequest: block.generationRequest });
  });

  it('sends PDF圖文精讀 activity to the cloud and restores it on pull', async () => {
    const activity = [
      { action: 'outline' as const, current: 0, total: 41, durationMs: 400 },
      { action: 'view' as const, pages: [37, 41], current: 41, total: 41, durationMs: 23000 },
      { action: 'zoom' as const, pages: [29], current: 41, total: 41, durationMs: 4000 },
    ];
    await syncService.pushMessage({ id: 'deep-read-answer', userId: 'user_123', conversationId: 'conv_1',
      role: 'assistant', content: '6.2', activity, createdAt: new Date() });
    expect(mockMessageUpsert).toHaveBeenCalledWith(expect.objectContaining({ activity }));

    mockSupabaseMsgResponse = { data: [{ id: 'deep-read-answer', user_id: 'user_123', conversation_id: 'conv_1',
      role: 'assistant', content: '6.2', created_at: new Date().toISOString(),
      activity: [...activity, { action: 'shell', text: 'leak' }, { action: 'notes', text: 'page text', durationMs: 900 }] }],
    error: null };
    await syncService.pullConversationMessages('conv_1', 'user_123');

    const restored = (await db.messages.get('deep-read-answer'))?.activity;
    expect(restored).toEqual([...activity, { action: 'notes', durationMs: 900 }]);
  });

  it('keeps syncing a deep-read answer when the activity column is not migrated yet', async () => {
    mockMessageUpsert
      .mockResolvedValueOnce({ error: { code: 'PGRST204', message: "Could not find the 'activity' column of 'messages'" } })
      .mockResolvedValueOnce({ error: null });

    await syncService.pushMessage({
      id: 'msg_activity', userId: 'user_123', conversationId: 'conv_1', role: 'assistant', content: 'answer',
      activity: [{ action: 'view', current: 6, total: 6 }], createdAt: new Date('2026-12-03T00:00:00.000Z'),
    });

    expect(mockMessageUpsert).toHaveBeenNthCalledWith(1, expect.objectContaining({ activity: [{ action: 'view', current: 6, total: 6 }] }));
    const retried = mockMessageUpsert.mock.calls[1][0];
    expect(retried).not.toHaveProperty('activity');
    expect(retried).toHaveProperty('content', 'answer');
  });

  it('preserves branch provenance and upload references across cloud round-trips', async () => {
    const now = new Date('2026-11-14T06:00:00.000Z');
    const conversation: Conversation = {
      id: 'conv_branch', userId: 'user_123', title: 'Draft branch',
      createdAt: now, updatedAt: now, messageCount: 1, lastMessagePreview: 'Attachment question',
      branchOrigin: {
        conversationId: 'conv_source', messageId: 'reply_source',
        title: 'Source conversation', copiedMessageId: 'reply_branch',
      },
    };
    const attachmentSourceId = 'da84e26d-ee44-4f6e-bc16-947822388e1e';
    const message: Message = {
      id: 'upload_branch', userId: conversation.userId, conversationId: conversation.id,
      role: 'user', content: 'Attachment question', createdAt: now, updatedAt: now,
      attachments: [{ name: 'test.pdf', mediaType: 'application/pdf', sizeBytes: 1000 }],
      attachmentSourceId,
    };

    await expect(syncService.pushConversation(conversation)).resolves.toBe(true);
    await syncService.pushMessage(message);
    expect(mockConversationUpsert).toHaveBeenCalledWith(expect.objectContaining({
      branch_origin: conversation.branchOrigin,
    }));
    expect(mockMessageUpsert).toHaveBeenCalledWith(expect.objectContaining({
      attachment_source_id: attachmentSourceId,
    }));

    mockSupabaseResponse = { data: [mockConversationUpsert.mock.calls[0][0]], error: null };
    mockSupabaseMsgResponse = { data: [mockMessageUpsert.mock.calls[0][0]], error: null };
    await syncService.pullFromCloud();
    expect((await db.conversations.get(conversation.id))?.branchOrigin).toEqual(conversation.branchOrigin);
    expect((await db.messages.get(message.id))?.attachmentSourceId).toBe(attachmentSourceId);

    await db.messages.clear();
    await syncService.pullConversationMessages(conversation.id, conversation.userId);
    expect((await db.messages.get(message.id))?.attachmentSourceId).toBe(attachmentSourceId);
  });

  it('keeps pending local edits and deletion markers while reconciling a cloud snapshot', async () => {
    const createdAt = new Date('2026-08-08T00:00:00.000Z');
    const editedAt = new Date('2026-08-08T00:00:01.000Z');
    await db.conversations.add({
      id: 'conv_1',
      userId: 'user_123',
      title: 'Edited branch',
      createdAt,
      updatedAt: editedAt,
      messageCount: 3,
      lastMessagePreview: 'Local replacement',
    });
    await db.messages.bulkAdd([
      {
        id: 'user_local_edit',
        userId: 'user_123',
        conversationId: 'conv_1',
        role: 'user',
        content: 'Local edited question',
        createdAt,
        updatedAt: editedAt,
      },
      {
        id: 'assistant_local_replacement',
        userId: 'user_123',
        conversationId: 'conv_1',
        role: 'assistant',
        content: 'Local replacement',
        createdAt: editedAt,
        updatedAt: editedAt,
      },
    ]);
    await db.messageSyncQueue.add({
      id: 'assistant_local_replacement',
      userId: 'user_123',
      conversationId: 'conv_1',
      queuedAt: editedAt,
      updatedAt: editedAt,
      retryCount: 1,
      lastError: 'cloud failed',
    });
    await db.messageDeletions.add({
      id: 'assistant_cloud_kept',
      userId: 'user_123',
      conversationId: 'conv_1',
      deletedAt: editedAt,
      retryCount: 0,
      lastError: null,
    });
    mockSupabaseMsgResponse = {
      data: [
        {
          id: 'user_cloud',
          user_id: 'user_123',
          conversation_id: 'conv_1',
          role: 'user',
          content: 'Cloud question',
          created_at: createdAt.toISOString(),
          updated_at: createdAt.toISOString(),
        },
        {
          id: 'assistant_cloud_kept',
          user_id: 'user_123',
          conversation_id: 'conv_1',
          role: 'assistant',
          content: 'Cloud answer',
          created_at: editedAt.toISOString(),
          updated_at: editedAt.toISOString(),
        },
      ],
      error: null,
    };

    const changed = await syncService.pullConversationMessages('conv_1', 'user_123');

    const messages = await db.messages.where('conversationId').equals('conv_1').sortBy('createdAt');
    expect(changed).toBe(true);
    expect(Object.fromEntries(messages.map((message) => [message.id, message.content]))).toEqual({
      user_cloud: 'Cloud question',
      assistant_local_replacement: 'Local replacement',
    });
    expect((await db.messageSyncQueue.toArray()).map((row) => row.id)).toEqual(['assistant_local_replacement']);
    expect((await db.messageDeletions.toArray()).map((row) => row.id)).toEqual(['assistant_cloud_kept']);
    expect(await db.conversations.get('conv_1')).toEqual(expect.objectContaining({
      messageCount: 2,
      lastMessagePreview: 'Local replacement',
    }));
  });

  it('preserves local messages and pending writes when the cloud conversation is empty', async () => {
    const createdAt = new Date('2026-09-22T08:38:37.000Z');
    await db.conversations.add({
      id: 'conv_1', userId: 'user_123', title: 'Local conversation',
      createdAt, updatedAt: createdAt, messageCount: 1,
      lastMessagePreview: 'Local question',
    });
    await db.messages.add({
      id: 'local_message', userId: 'user_123', conversationId: 'conv_1',
      role: 'user', content: 'Local question', createdAt, updatedAt: createdAt,
    });
    await db.messageSyncQueue.add({
      id: 'local_message', userId: 'user_123', conversationId: 'conv_1',
      queuedAt: createdAt, updatedAt: createdAt, retryCount: 1,
      lastError: 'cloud failed',
    });
    mockSupabaseMsgResponse = { data: [], error: null };

    const changed = await syncService.pullConversationMessages('conv_1', 'user_123');

    expect(changed).toBe(false);
    expect((await db.messages.get('local_message'))?.content).toBe('Local question');
    expect(await db.messageSyncQueue.get('local_message')).toEqual(expect.objectContaining({
      retryCount: 1, lastError: 'cloud failed',
    }));
    expect(await db.conversations.get('conv_1')).toEqual(expect.objectContaining({
      messageCount: 1, lastMessagePreview: 'Local question',
    }));
  });

  it('does not overwrite a pending local edit during background cloud sync', async () => {
    const createdAt = new Date('2026-09-18T10:00:00.000Z');
    const editedAt = new Date('2026-09-22T10:00:00.000Z');
    await db.messages.add({
      id: 'message_1', userId: 'user_123', conversationId: 'conv_1',
      role: 'assistant', content: 'Pending local edit',
      createdAt, updatedAt: editedAt,
    });
    await db.messageSyncQueue.add({
      id: 'message_1', userId: 'user_123', conversationId: 'conv_1',
      queuedAt: editedAt, updatedAt: editedAt, retryCount: 1,
      lastError: 'cloud failed',
    });
    mockSupabaseMsgResponse = { data: [{
      id: 'message_1', user_id: 'user_123', conversation_id: 'conv_1',
      role: 'assistant', content: 'Stale cloud answer',
      created_at: createdAt.toISOString(),
      updated_at: new Date('2026-09-23T00:00:00.000Z').toISOString(),
    }], error: null };

    await syncService.pullFromCloud('user_123');

    expect((await db.messages.get('message_1'))?.content).toBe('Pending local edit');
    expect(await db.messageSyncQueue.get('message_1')).toBeDefined();
  });

  it('does not overwrite a pending local conversation update during background cloud sync', async () => {
    const createdAt = new Date('2026-09-18T10:00:00.000Z');
    const editedAt = new Date('2026-09-22T10:00:00.000Z');
    await db.conversations.add({
      id: 'conv_1',
      userId: 'user_123',
      title: 'Pending local title',
      createdAt,
      updatedAt: editedAt,
      messageCount: 0,
      lastMessagePreview: '',
    });
    await db.conversationSyncQueue.add({
      id: 'conv_1',
      userId: 'user_123',
      queuedAt: editedAt,
      updatedAt: editedAt,
      retryCount: 1,
      lastError: 'cloud failed',
    });
    mockSupabaseResponse = {
      data: [{
        id: 'conv_1',
        user_id: 'user_123',
        title: 'Stale cloud title',
        created_at: createdAt.toISOString(),
        updated_at: new Date('2026-09-23T00:00:00.000Z').toISOString(),
      }],
      error: null,
    };

    await syncService.pullFromCloud('user_123');

    expect((await db.conversations.get('conv_1'))?.title).toBe('Pending local title');
    expect(await db.conversationSyncQueue.get('conv_1')).toBeDefined();
  });

  it('should save cloud data to Dexie without forcing a page reload', async () => {
    const setTimeoutSpy = vi.spyOn(globalThis, 'setTimeout').mockImplementation(((callback: TimerHandler, _delay?: number, ...args: unknown[]) => {
      if (typeof callback === 'function') {
        callback(...args);
      }
      return 0 as unknown as ReturnType<typeof setTimeout>;
    }) as typeof setTimeout);

    try {
      mockSupabaseResponse = {
        data: [{
          id: 'conv_1',
          user_id: 'user_123',
          title: 'Test',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString()
        }],
        error: null
      };

      mockSupabaseMsgResponse = {
        data: [{
          id: 'msg_1',
          user_id: 'user_123',
          conversation_id: 'conv_1',
          role: 'user',
          content: 'Hi',
          attachments: [{ name: 'lesson.pdf', mediaType: 'application/pdf', sizeBytes: 2048 }],
          created_at: new Date().toISOString()
        },
        {
          id: 'msg_2',
          user_id: 'user_123',
          conversation_id: 'conv_1',
          role: 'assistant',
          content: 'Hello',
          citations: ['https://example.com/source'],
          search_results: [{ title: 'Source', url: 'https://example.com/source', snippet: 'Search snippet' }],
          sources: [{
            title: 'Structured Source',
            snippet: 'Structured source snippet.',
            score: 0.97,
            chunk_id: 'https://example.com/source',
            url: 'https://example.com/source',
          }],
          answer_blocks: [
            { type: 'paragraph', text: 'Hello' },
            {
              type: 'image_block',
              slotId: 'visual-1',
              topic: 'Forest plot',
              purpose: 'diagram',
              imageUrl: 'https://example.com/forest.png',
              sourceUrl: 'https://example.com/source',
              sourceDomain: 'example.com',
              caption: 'Forest plot example',
              safetyStatus: 'pass',
              matchConfidence: 0.6,
            },
          ],
          suggestions: ['請再解釋一次'],
          reasoning: { content: 'Reasoning trace', duration: 120 },
          created_at: new Date().toISOString()
        }],
        error: null
      };
      mockSupabaseNoteResponse = {
        data: [{
          id: 'note_1',
          user_id: 'user_123',
          conversation_id: 'conv_1',
          message_id: 'msg_2',
          conversation_title: 'Test',
          content_snapshot: 'Hello',
          citations_snapshot: ['https://example.com/source'],
          sources_snapshot: [{
            title: 'Structured Source',
            snippet: 'Structured source snippet.',
            score: 0.97,
            chunk_id: 'https://example.com/source',
            url: 'https://example.com/source',
          }],
          answer_blocks_snapshot: [{ type: 'paragraph', text: 'Hello' }],
          tags: ['biology', 'exam'],
          is_pinned: true,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }],
        error: null,
      };

      await syncService.pullFromCloud();

      expect(mockReload).not.toHaveBeenCalled();

      const convs = await db.conversations.toArray();
      expect(convs).toHaveLength(1);
      expect(convs[0].id).toBe('conv_1');
      // Ensure messageCount is correctly computed
      expect(convs[0].messageCount).toBe(2);

      const msgs = await db.messages.toArray();
      expect(msgs).toHaveLength(2);
      expect(msgs.find((message) => message.id === 'msg_1')?.attachments).toEqual([
        { name: 'lesson.pdf', mediaType: 'application/pdf', sizeBytes: 2048 },
      ]);
      const assistantMessage = msgs.find((message) => message.id === 'msg_2');
      expect(assistantMessage?.citations).toEqual(['https://example.com/source']);
      expect(assistantMessage?.searchResults).toEqual([
        { title: 'Source', url: 'https://example.com/source', snippet: 'Search snippet' },
      ]);
      expect(assistantMessage?.sources).toEqual([{
        title: 'Structured Source',
        snippet: 'Structured source snippet.',
        score: 0.97,
        chunk_id: 'https://example.com/source',
        url: 'https://example.com/source',
      }]);
      expect(assistantMessage?.answerBlocks).toEqual([
        { type: 'paragraph', text: 'Hello' },
        {
          type: 'image_block',
          slotId: 'visual-1',
          topic: 'Forest plot',
          purpose: 'diagram',
          imageUrl: 'https://example.com/forest.png',
          sourceUrl: 'https://example.com/source',
          sourceDomain: 'example.com',
          caption: 'Forest plot example',
          safetyStatus: 'pass',
          matchConfidence: 0.6,
        },
      ]);
      expect(assistantMessage?.suggestions).toEqual(['請再解釋一次']);
      expect(assistantMessage?.reasoning).toEqual({ content: 'Reasoning trace', duration: 120 });

      const notes = await db.notes.toArray();
      expect(notes).toHaveLength(1);
      expect(notes[0]).toEqual(expect.objectContaining({
        id: 'note_1',
        conversationId: 'conv_1',
        messageId: 'msg_2',
        contentSnapshot: 'Hello',
        tags: ['biology', 'exam'],
        isPinned: true,
      }));
    } finally {
      setTimeoutSpy.mockRestore();
    }
  });

  it('paginates cloud pulls so conversations beyond the first Supabase page get messages', async () => {
    const createdAt = new Date('2026-09-21T00:00:00.000Z');
    const olderMessages = Array.from({ length: 1000 }, (_, index) => ({
      id: `older_msg_${index}`,
      user_id: 'user_123',
      conversation_id: 'older_conv',
      role: index % 2 === 0 ? 'user' : 'assistant',
      content: `older ${index}`,
      created_at: new Date(createdAt.getTime() + index).toISOString(),
      updated_at: new Date(createdAt.getTime() + index).toISOString(),
    }));
    mockSupabaseResponse = {
      data: [
        {
          id: 'older_conv',
          user_id: 'user_123',
          title: 'Older chat',
          created_at: createdAt.toISOString(),
          updated_at: createdAt.toISOString(),
        },
        {
          id: 'phone_conv',
          user_id: 'user_123',
          title: 'Phone chat',
          created_at: new Date(createdAt.getTime() + 1001).toISOString(),
          updated_at: new Date(createdAt.getTime() + 1001).toISOString(),
        },
      ],
      error: null,
    };
    mockSupabaseMsgResponse = {
      data: [
        ...olderMessages,
        {
          id: 'phone_msg_1',
          user_id: 'user_123',
          conversation_id: 'phone_conv',
          role: 'user',
          content: 'Created from phone',
          created_at: new Date(createdAt.getTime() + 1001).toISOString(),
          updated_at: new Date(createdAt.getTime() + 1001).toISOString(),
        },
      ],
      error: null,
    };

    await syncService.pullFromCloud();

    expect(await db.messages.get('phone_msg_1')).toEqual(expect.objectContaining({
      conversationId: 'phone_conv',
      content: 'Created from phone',
    }));
    expect(await db.conversations.get('phone_conv')).toEqual(expect.objectContaining({
      messageCount: 1,
    }));
  });

  it('keeps conversations and messages when notes pull fails', async () => {
    const createdAt = new Date('2026-09-21T00:00:00.000Z');
    mockSupabaseResponse = {
      data: [{
        id: 'conv_notes_error',
        user_id: 'user_123',
        title: 'Notes failure should not block chat',
        created_at: createdAt.toISOString(),
        updated_at: createdAt.toISOString(),
      }],
      error: null,
    };
    mockSupabaseMsgResponse = {
      data: [{
        id: 'msg_notes_error',
        user_id: 'user_123',
        conversation_id: 'conv_notes_error',
        role: 'user',
        content: 'Still sync me',
        created_at: createdAt.toISOString(),
        updated_at: createdAt.toISOString(),
      }],
      error: null,
    };
    mockSupabaseNoteResponse = { data: null, error: new Error('notes unavailable') };

    await syncService.pullFromCloud();

    expect(await db.conversations.get('conv_notes_error')).toBeDefined();
    expect(await db.messages.get('msg_notes_error')).toBeDefined();
  });

  it('clears local answer blocks when the cloud row explicitly stores null', async () => {
    const createdAt = new Date('2026-08-03T00:00:00.000Z');
    await db.conversations.add({
      id: 'conv_clear_blocks',
      userId: 'user_123',
      title: 'Editable answer',
      createdAt,
      updatedAt: createdAt,
      messageCount: 1,
      lastMessagePreview: 'Edited answer',
    });
    await db.messages.add({
      id: 'msg_clear_blocks',
      userId: 'user_123',
      conversationId: 'conv_clear_blocks',
      role: 'assistant',
      content: 'Edited answer',
      answerBlocks: [{ type: 'paragraph', text: 'Old structured answer' }],
      createdAt,
    });

    mockSupabaseResponse = {
      data: [{
        id: 'conv_clear_blocks',
        user_id: 'user_123',
        title: 'Editable answer',
        created_at: createdAt.toISOString(),
        updated_at: createdAt.toISOString(),
      }],
      error: null,
    };
    mockSupabaseMsgResponse = {
      data: [{
        id: 'msg_clear_blocks',
        user_id: 'user_123',
        conversation_id: 'conv_clear_blocks',
        role: 'assistant',
        content: 'Edited answer',
        answer_blocks: null,
        created_at: createdAt.toISOString(),
        updated_at: new Date('2026-08-03T00:01:00.000Z').toISOString(),
      }],
      error: null,
    };

    await syncService.pullFromCloud();

    expect((await db.messages.get('msg_clear_blocks'))?.answerBlocks).toBeUndefined();
  });

  it('does not overwrite a newer local message with stale cloud content', async () => {
    const createdAt = new Date('2026-08-03T00:00:00.000Z');
    const localUpdatedAt = new Date('2026-08-03T00:10:00.000Z');
    await db.conversations.add({
      id: 'conv_stale_cloud',
      userId: 'user_123',
      title: 'Edited locally',
      createdAt,
      updatedAt: localUpdatedAt,
      messageCount: 1,
      lastMessagePreview: 'Local edited answer',
    });
    await db.messages.add({
      id: 'msg_stale_cloud',
      userId: 'user_123',
      conversationId: 'conv_stale_cloud',
      role: 'assistant',
      content: 'Local edited answer',
      answerBlocks: [{ type: 'paragraph', text: 'Local edited answer' }],
      createdAt,
      updatedAt: localUpdatedAt,
    });

    mockSupabaseResponse = {
      data: [{
        id: 'conv_stale_cloud',
        user_id: 'user_123',
        title: 'Edited locally',
        created_at: createdAt.toISOString(),
        updated_at: createdAt.toISOString(),
      }],
      error: null,
    };
    mockSupabaseMsgResponse = {
      data: [{
        id: 'msg_stale_cloud',
        user_id: 'user_123',
        conversation_id: 'conv_stale_cloud',
        role: 'assistant',
        content: 'Old cloud answer',
        answer_blocks: [{ type: 'paragraph', text: 'Old cloud answer' }],
        created_at: createdAt.toISOString(),
        updated_at: new Date('2026-08-03T00:01:00.000Z').toISOString(),
      }],
      error: null,
    };

    await syncService.pullFromCloud();

    const message = await db.messages.get('msg_stale_cloud');
    expect(message?.content).toBe('Local edited answer');
    expect(message?.answerBlocks).toEqual([{ type: 'paragraph', text: 'Local edited answer' }]);
  });

  it('should push reference metadata to cloud messages', async () => {
    const message: Message = {
      id: 'msg_reference',
      userId: 'user_123',
      conversationId: 'conv_1',
      role: 'assistant',
      content: 'Answer with sources',
      citations: ['https://example.com/source'],
      searchResults: [{ title: 'Source', url: 'https://example.com/source', snippet: 'Search snippet' }],
      sources: [{
        title: 'Structured Source',
        snippet: 'Structured source snippet.',
        score: 0.97,
        chunk_id: 'https://example.com/source',
        url: 'https://example.com/source',
      }],
      answerBlocks: [
        { type: 'paragraph', text: 'Answer with sources' },
      ],
      suggestions: ['請再解釋一次'],
      reasoning: { content: 'Reasoning trace', duration: 120 },
      createdAt: new Date('2026-08-03T00:00:00.000Z'),
    };

    await syncService.pushMessage(message);

    expect(supabase.from).toHaveBeenCalledWith('messages');
    expect(mockMessageUpsert).toHaveBeenCalledWith(expect.objectContaining({
      id: 'msg_reference',
      citations: ['https://example.com/source'],
      search_results: [{ title: 'Source', url: 'https://example.com/source', snippet: 'Search snippet' }],
      sources: [{
        title: 'Structured Source',
        snippet: 'Structured source snippet.',
        score: 0.97,
        chunk_id: 'https://example.com/source',
        url: 'https://example.com/source',
      }],
      answer_blocks: [
        { type: 'paragraph', text: 'Answer with sources' },
      ],
      suggestions: ['請再解釋一次'],
      reasoning: { content: 'Reasoning trace', duration: 120 },
    }));
  });

  it('logs and rejects message upsert errors returned by Supabase', async () => {
    const { logger } = await import('@/utils/logger');
    mockMessageUpsert.mockResolvedValueOnce({ error: new Error('upsert failed') });

    await expect(syncService.pushMessage({
      id: 'msg_upsert_error',
      userId: 'user_123',
      conversationId: 'conv_1',
      role: 'assistant',
      content: 'Answer',
      createdAt: new Date('2026-08-03T00:00:00.000Z'),
    })).rejects.toThrow('upsert failed');

    expect(logger.error).toHaveBeenCalledWith(
      'Push message error',
      expect.any(Error),
      expect.objectContaining({
        component: 'syncService',
        messageId: 'msg_upsert_error',
      }),
    );
  });

  it('syncs the stopped flag and keeps syncing when the column is not migrated yet', async () => {
    mockMessageUpsert
      .mockResolvedValueOnce({ error: { code: 'PGRST204', message: "Could not find the 'stopped_by_user' column of 'messages'" } })
      .mockResolvedValueOnce({ error: null });

    await syncService.pushMessage({
      id: 'msg_stopped', userId: 'user_123', conversationId: 'conv_1', role: 'assistant',
      content: '', stoppedByUser: true, createdAt: new Date('2026-11-15T00:00:00.000Z'),
    });

    expect(mockMessageUpsert).toHaveBeenNthCalledWith(1, expect.objectContaining({ stopped_by_user: true }));
    expect(mockMessageUpsert).toHaveBeenNthCalledWith(2, expect.not.objectContaining({ stopped_by_user: expect.anything() }));
  });

  it('syncs request modes and only drops the column the database is missing', async () => {
    mockMessageUpsert
      .mockResolvedValueOnce({ error: { code: 'PGRST204', message: "Could not find the 'request_modes' column of 'messages'" } })
      .mockResolvedValueOnce({ error: null });

    await syncService.pushMessage({
      id: 'msg_modes', userId: 'user_123', conversationId: 'conv_1', role: 'user', content: 'draw',
      requestModes: ['create_image'], stoppedByUser: false, createdAt: new Date('2026-11-15T00:00:00.000Z'),
    });

    expect(mockMessageUpsert).toHaveBeenNthCalledWith(1, expect.objectContaining({ request_modes: ['create_image'] }));
    const retried = mockMessageUpsert.mock.calls[1][0];
    expect(retried).not.toHaveProperty('request_modes');
    expect(retried).toHaveProperty('stopped_by_user', false);
  });

  it('omits the stopped flag for ordinary messages', async () => {
    await syncService.pushMessage({
      id: 'msg_plain', userId: 'user_123', conversationId: 'conv_1', role: 'assistant',
      content: 'Answer', createdAt: new Date('2026-11-15T00:00:00.000Z'),
    });

    expect(mockMessageUpsert).toHaveBeenCalledTimes(1);
    expect(mockMessageUpsert.mock.calls[0][0]).not.toHaveProperty('stopped_by_user');
  });

  it('creates a missing cloud conversation before retrying its queued message', async () => {
    const createdAt = new Date('2026-09-22T08:38:37.000Z');
    await db.conversations.add({
      id: 'conv_1', userId: 'user_123', title: 'New conversation',
      createdAt, updatedAt: createdAt, messageCount: 1,
      lastMessagePreview: '',
    });
    mockMessageUpsert
      .mockResolvedValueOnce({ error: { code: '23503', message: 'foreign key violation' } })
      .mockResolvedValueOnce({ error: null });

    await syncService.pushMessage({
      id: 'msg_1', userId: 'user_123', conversationId: 'conv_1',
      role: 'user', content: 'Question', createdAt,
    });

    expect(mockConversationUpsert).toHaveBeenCalledWith(expect.objectContaining({
      id: 'conv_1', user_id: 'user_123',
    }));
    expect(mockMessageUpsert).toHaveBeenCalledTimes(2);
  });

  it('reports conversation upsert errors instead of treating them as saved', async () => {
    mockConversationUpsert.mockResolvedValueOnce({ error: { code: '42501', message: 'permission denied' } });

    const result = await syncService.pushConversation({
      id: 'conv_1', userId: 'user_123', title: 'New conversation',
      createdAt: new Date('2026-09-22T08:38:37.000Z'),
      updatedAt: new Date('2026-09-22T08:38:37.000Z'),
      messageCount: 0, lastMessagePreview: '',
    });

    expect(result).toBe(false);
  });

  it('should delete one cloud message scoped to the current user', async () => {
    await db.messageDeletions.add({
      id: 'assistant_old',
      userId: 'user_123',
      conversationId: 'conv_1',
      deletedAt: new Date('2026-09-18T00:00:00.000Z'),
      retryCount: 0,
      lastError: 'previous failure',
    });

    await syncService.deleteMessage('assistant_old');

    expect(supabase.from).toHaveBeenCalledWith('messages');
    expect(mockMessageDelete).toHaveBeenCalledOnce();
    expect(mockMessageDeleteEq).toHaveBeenNthCalledWith(1, 'id', 'assistant_old');
    expect(mockMessageDeleteEq).toHaveBeenNthCalledWith(2, 'user_id', 'user_123');
    expect(await db.messageDeletions.get('assistant_old')).toEqual(expect.objectContaining({
      id: 'assistant_old',
      retryCount: 1,
      lastError: null,
    }));
  });

  it('records returned Supabase delete errors without clearing the tombstone', async () => {
    const { logger } = await import('@/utils/logger');
    const deleteError = { message: 'delete failed', status: 503 };
    mockMessageDeleteEq.mockImplementation((column: string) => {
      if (column === 'id') return { eq: mockMessageDeleteEq };
      return Promise.resolve({ error: deleteError });
    });
    await db.messageDeletions.add({
      id: 'assistant_error',
      userId: 'user_123',
      conversationId: 'conv_1',
      deletedAt: new Date('2026-09-18T00:00:00.000Z'),
      retryCount: 0,
      lastError: null,
    });

    await expect(syncService.deleteMessage('assistant_error')).resolves.toBe(false);

    expect(await db.messageDeletions.get('assistant_error')).toEqual(expect.objectContaining({
      id: 'assistant_error',
      retryCount: 1,
      lastError: 'delete failed',
    }));
    expect(logger.error).toHaveBeenCalledWith(
      'Delete message error',
      expect.any(Error),
      expect.objectContaining({
        component: 'syncService',
        messageId: 'assistant_error',
      }),
    );
  });

  it('should push and delete notes scoped to the current user', async () => {
    await syncService.pushNote({
      id: 'note_cloud',
      userId: 'user_123',
      conversationId: 'conv_1',
      messageId: 'assistant_1',
      conversationTitle: 'Notes chat',
      contentSnapshot: 'Saved assistant response',
      citationsSnapshot: ['https://example.com/source'],
      answerBlocksSnapshot: [{ type: 'paragraph', text: 'Saved assistant response' }],
      tags: ['biology', 'exam'],
      isPinned: true,
      createdAt: new Date('2026-09-09T00:00:00.000Z'),
      updatedAt: new Date('2026-09-09T00:00:01.000Z'),
    });

    expect(supabase.from).toHaveBeenCalledWith('notes');
    expect(mockNoteUpsert).toHaveBeenCalledWith(expect.objectContaining({
      id: 'note_cloud',
      user_id: 'user_123',
      conversation_id: 'conv_1',
      message_id: 'assistant_1',
      content_snapshot: 'Saved assistant response',
      tags: ['biology', 'exam'],
      is_pinned: true,
    }));

    await syncService.deleteNote('note_cloud');

    expect(mockNoteDelete).toHaveBeenCalledOnce();
    expect(mockNoteDeleteEq).toHaveBeenNthCalledWith(1, 'id', 'note_cloud');
    expect(mockNoteDeleteEq).toHaveBeenNthCalledWith(2, 'user_id', 'user_123');
  });

  it('should preserve local reference metadata when legacy cloud rows omit it', async () => {
    const setTimeoutSpy = vi.spyOn(globalThis, 'setTimeout').mockImplementation(((callback: TimerHandler, _delay?: number, ...args: unknown[]) => {
      if (typeof callback === 'function') {
        callback(...args);
      }
      return 0 as unknown as ReturnType<typeof setTimeout>;
    }) as typeof setTimeout);

    try {
      const createdAt = new Date('2026-08-03T00:00:00.000Z');
      await db.conversations.add({
        id: 'conv_legacy',
        userId: 'user_123',
        title: 'Legacy cloud row',
        createdAt,
        updatedAt: createdAt,
        messageCount: 1,
        lastMessagePreview: 'Answer with local sources',
      });
      await db.messages.add({
        id: 'msg_legacy',
        userId: 'user_123',
        conversationId: 'conv_legacy',
        role: 'assistant',
        content: 'Answer with local sources',
        citations: ['https://example.com/local'],
        sources: [{
          title: 'Local Source',
          snippet: 'Local source snippet.',
          chunk_id: 'https://example.com/local',
          url: 'https://example.com/local',
        }],
        createdAt,
      });

      mockSupabaseResponse = {
        data: [{
          id: 'conv_legacy',
          user_id: 'user_123',
          title: 'Legacy cloud row',
          created_at: createdAt.toISOString(),
          updated_at: new Date('2026-08-03T00:01:00.000Z').toISOString(),
        }],
        error: null,
      };
      mockSupabaseMsgResponse = {
        data: [{
          id: 'msg_legacy',
          user_id: 'user_123',
          conversation_id: 'conv_legacy',
          role: 'assistant',
          content: 'Answer with local sources',
          feedback: 'liked',
          created_at: createdAt.toISOString(),
        }],
        error: null,
      };

      await syncService.pullFromCloud();

      const message = await db.messages.get('msg_legacy');
      expect(message?.feedback).toBe('liked');
      expect(message?.citations).toEqual(['https://example.com/local']);
      expect(message?.sources).toEqual([{
        title: 'Local Source',
        snippet: 'Local source snippet.',
        chunk_id: 'https://example.com/local',
        url: 'https://example.com/local',
      }]);
    } finally {
      setTimeoutSpy.mockRestore();
    }
  });

  it('should log error and not reload on network failure', async () => {
    mockSupabaseResponse = { data: null, error: new Error('Network error') };
    
    const { logger } = await import('@/utils/logger');

    await syncService.pullFromCloud();

    expect(mockReload).not.toHaveBeenCalled();
    expect(logger.error).toHaveBeenCalled();
  });
});

describe('syncService - Topic Finder conversation kind', () => {
  const at = new Date('2026-11-18T00:00:00.000Z');
  const base: Conversation = {
    id: 'conv_kind', userId: 'user_123', title: 'Topic', createdAt: at, updatedAt: at,
    messageCount: 0, lastMessagePreview: '',
  };

  beforeEach(async () => {
    mockSupabaseResponse = { data: [], error: null };
    mockSupabaseMsgResponse = { data: [], error: null };
    mockSupabaseNoteResponse = { data: [], error: null };
    mockConversationUpsert.mockReset();
    mockConversationUpsert.mockResolvedValue({ error: null });
    await db.open();
    await db.conversations.clear();
    await db.messages.clear();
    await db.conversationSyncQueue.clear();
  });

  afterEach(async () => {
    vi.clearAllMocks();
    await db.conversations.clear();
    await db.conversationSyncQueue.clear();
  });

  it('pushes the kind for Topic Finder conversations and omits it for chat', async () => {
    await syncService.pushConversation({ ...base, kind: 'research_coach' });
    await syncService.pushConversation({ ...base, id: 'conv_chat' });

    expect(mockConversationUpsert).toHaveBeenNthCalledWith(1, expect.objectContaining({ kind: 'research_coach' }));
    expect(mockConversationUpsert.mock.calls[1][0]).not.toHaveProperty('kind');
  });

  it('keeps syncing the conversation when the kind column is not migrated yet', async () => {
    mockConversationUpsert
      .mockResolvedValueOnce({ error: { code: 'PGRST204', message: "Could not find the 'kind' column of 'conversations'" } })
      .mockResolvedValueOnce({ error: null });

    await expect(syncService.pushConversation({ ...base, kind: 'research_coach' })).resolves.toBe(true);
    const retried = mockConversationUpsert.mock.calls[1][0];
    expect(retried).not.toHaveProperty('kind');
    expect(retried).toHaveProperty('title', 'Topic');
  });

  it('does not strip the kind for an unrelated upsert error', async () => {
    mockConversationUpsert.mockResolvedValueOnce({ error: { code: 'PGRST204', message: "Could not find the 'branch_origin' column" } });

    await expect(syncService.pushConversation({ ...base, kind: 'research_coach' })).resolves.toBe(false);
    expect(mockConversationUpsert).toHaveBeenCalledTimes(1);
  });

  it('restores the kind from cloud rows and treats unknown kinds as chat', async () => {
    mockSupabaseResponse = { data: [
      { id: 'conv_coach', user_id: 'user_123', title: 'Coach', kind: 'research_coach', created_at: at.toISOString(), updated_at: at.toISOString() },
      { id: 'conv_odd', user_id: 'user_123', title: 'Odd', kind: 'mystery', created_at: at.toISOString(), updated_at: at.toISOString() },
      { id: 'conv_plain', user_id: 'user_123', title: 'Plain', kind: 'chat', created_at: at.toISOString(), updated_at: at.toISOString() },
    ], error: null };

    await syncService.pullFromCloud();

    expect((await db.conversations.get('conv_coach'))?.kind).toBe('research_coach');
    expect((await db.conversations.get('conv_odd'))?.kind).toBeUndefined();
    expect((await db.conversations.get('conv_plain'))?.kind).toBeUndefined();
  });

  it('keeps a local-only kind when the cloud row has no kind column', async () => {
    await db.conversations.add({ ...base, kind: 'research_coach' });
    const newer = new Date('2026-11-18T01:00:00.000Z').toISOString();
    mockSupabaseResponse = { data: [
      { id: base.id, user_id: 'user_123', title: 'Renamed elsewhere', created_at: at.toISOString(), updated_at: newer },
    ], error: null };

    await syncService.pullFromCloud();

    const merged = await db.conversations.get(base.id);
    expect(merged?.title).toBe('Renamed elsewhere');
    expect(merged?.kind).toBe('research_coach');
  });
});

describe('syncService - conversation project link', () => {
  const at = new Date('2026-11-25T00:00:00.000Z');
  const base: Conversation = {
    id: 'conv_project', userId: 'user_123', title: 'Diary entry', createdAt: at, updatedAt: at,
    messageCount: 0, lastMessagePreview: '',
  };
  const PROJECT = '7a1c2b6e-1d2a-4c3b-9a8e-123456789abc';

  beforeEach(async () => {
    mockSupabaseResponse = { data: [], error: null };
    mockSupabaseMsgResponse = { data: [], error: null };
    mockSupabaseNoteResponse = { data: [], error: null };
    mockConversationUpsert.mockReset();
    mockConversationUpsert.mockResolvedValue({ error: null });
    await db.open();
    await db.conversations.clear();
    await db.conversationSyncQueue.clear();
  });

  afterEach(async () => {
    vi.clearAllMocks();
    await db.conversations.clear();
  });

  it('sends project_id only for conversations that were ever in a project', async () => {
    await syncService.pushConversation({ ...base, projectId: PROJECT });
    await syncService.pushConversation({ ...base, id: 'conv_removed', projectId: null });
    await syncService.pushConversation({ ...base, id: 'conv_plain' });

    expect(mockConversationUpsert.mock.calls[0][0]).toHaveProperty('project_id', PROJECT);
    expect(mockConversationUpsert.mock.calls[1][0]).toHaveProperty('project_id', null);
    expect(mockConversationUpsert.mock.calls[2][0]).not.toHaveProperty('project_id');
  });

  it('defers the link when the column is missing or the project row has not synced yet', async () => {
    for (const error of [
      { code: 'PGRST204', message: "Could not find the 'project_id' column of 'conversations'" },
      { code: '23503', message: 'violates foreign key constraint' },
    ]) {
      mockConversationUpsert.mockReset();
      mockConversationUpsert.mockResolvedValueOnce({ error }).mockResolvedValueOnce({ error: null });

      await expect(syncService.pushConversation({ ...base, projectId: PROJECT })).resolves.toBe(true);
      expect(mockConversationUpsert.mock.calls[0][0]).toHaveProperty('project_id', PROJECT);
      expect(mockConversationUpsert.mock.calls[1][0]).not.toHaveProperty('project_id');
    }
  });

  it('restores the project from cloud rows and keeps a local-only link without the column', async () => {
    await db.conversations.add({ ...base, id: 'conv_local_link', projectId: PROJECT });
    const newer = new Date('2026-11-25T01:00:00.000Z').toISOString();
    mockSupabaseResponse = { data: [
      { id: 'conv_cloud', user_id: 'user_123', title: 'Cloud', project_id: PROJECT, created_at: at.toISOString(), updated_at: newer },
      { id: 'conv_local_link', user_id: 'user_123', title: 'Renamed', created_at: at.toISOString(), updated_at: newer },
    ], error: null };

    await syncService.pullFromCloud();

    expect((await db.conversations.get('conv_cloud'))?.projectId).toBe(PROJECT);
    expect((await db.conversations.get('conv_local_link'))?.projectId).toBe(PROJECT);
  });
});
