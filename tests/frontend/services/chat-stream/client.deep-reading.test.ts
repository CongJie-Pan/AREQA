import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createChatStream } from '@/services/chat-stream/client';
import { useChatStore } from '@/store/chat';

vi.mock('@/services/searchDiagnostics', () => ({ logSearchDiagnostic: vi.fn() }));
vi.mock('@/database/db', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/database/db')>()),
  getAuthToken: vi.fn(() => 'token'),
}));

function streamResponse(blocks: string[]): Response {
  const encoder = new TextEncoder();
  return new Response(new ReadableStream<Uint8Array>({
    start(controller) {
      for (const block of blocks) controller.enqueue(encoder.encode(block));
      controller.close();
    },
  }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
}

const frame = (payload: object) => `event: progress\ndata: ${JSON.stringify(payload)}\n\n`;

describe('PDF圖文精讀 progress through the stream client', () => {
  beforeEach(() => {
    useChatStore.getState().clearMessages();
    useChatStore.getState().resetStreamingState();
  });

  it('turns outline, view batches, zoom and notes frames into four activity entries on the answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      frame({ step: 'deep_reading', current: 0, total: 18, action: 'outline' }),
      frame({ step: 'deep_reading', current: 6, total: 18, action: 'view', pages: [1, 6] }),
      frame({ step: 'deep_reading', current: 12, total: 18, action: 'view', pages: [7, 12] }),
      frame({ step: 'deep_reading', current: 18, total: 18, action: 'view', pages: [13, 18] }),
      frame({ step: 'deep_reading', current: 18, total: 18, action: 'zoom', pages: [9], text: 'leak' }),
      frame({ step: 'deep_reading', current: 18, total: 18, action: 'notes' }),
      frame({ step: 'deep_reading', current: 18, total: 18, action: 'format_disk' }),
      'data: {"content": "第 9 頁的數值是 6.2"}\n\n',
      'data: [DONE]\n\n',
    ])));
    const store = useChatStore.getState();
    const id = store.addAssistantMessage('conv-deep-read');
    store.startStreaming(id);

    await createChatStream([{ role: 'user', content: '用圖片讀' }], {
      onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
      onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      onProgress: (update) => useChatStore.getState().pushTurnProgress(update),
    }, undefined, false, false, 'never', 'conv-deep-read', [], { deepRead: true });
    useChatStore.getState().endStreaming();

    const activity = useChatStore.getState().messages.find((msg) => msg.id === id)?.activity;
    expect(activity?.map((entry) => entry.action)).toEqual(['outline', 'view', 'zoom', 'notes']);
    expect(activity?.[1]).toMatchObject({ pages: [13, 18], current: 18 });
    expect(JSON.stringify(activity)).not.toContain('leak');
  });
});
