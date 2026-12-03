import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createChatStream } from '@/services/chat-stream/client';
import { logSearchDiagnostic } from '@/services/searchDiagnostics';
import { useChatStore } from '@/store/chat/store';

vi.mock('@/services/searchDiagnostics', () => ({ logSearchDiagnostic: vi.fn() }));


const setTokenUsage = vi.fn();

vi.mock('@/database/db', () => ({
  getAuthToken: vi.fn(() => 'benchmark-token'),
}));

vi.mock('@/store/chat/store', () => ({
  useChatStore: {
    getState: vi.fn(() => ({ setTokenUsage })),
  },
}));

vi.mock('@/config/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config/api')>();
  return {
    ...actual,
    API_CONFIG: {
      ...actual.API_CONFIG,
      chatEndpoint: 'http://benchmark.test/api/v1/stream',
    },
  };
});

function streamResponse(blocks: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const block of blocks) controller.enqueue(encoder.encode(block));
      controller.close();
    },
  });
  return new Response(stream, { status: 200 });
}

describe('chat stream visible latency events', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it('correlates UI/payload differences and received-source counts without source text', async () => {
    vi.mocked(useChatStore.getState).mockReturnValueOnce({ setTokenUsage, searchMode: 'always', useWebSearch: true } as ReturnType<typeof useChatStore.getState>);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      'event: sources\ndata: [{"title":"PRIVATE SOURCE","url":"https://private.example"}]\n\n',
      'data: [DONE]\n\n',
    ])));
    await createChatStream([{ role: 'user', content: 'PRIVATE QUESTION' }], {
      onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
      onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(), onSources: vi.fn(),
    }, undefined, false, false, 'never', 'search-diagnostic-test');
    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const requestId = new Headers(request.headers).get('x-request-id');
    expect(logSearchDiagnostic).toHaveBeenCalledWith('stream_request', expect.objectContaining({
      requestId, searchMode: 'never', useWebSearch: false, uiSearchMode: 'always', uiUseWebSearch: true,
    }));
    expect(logSearchDiagnostic).toHaveBeenCalledWith('sources_received', expect.objectContaining({ requestId, sourceCount: 1 }));
    expect(JSON.stringify(vi.mocked(logSearchDiagnostic).mock.calls)).not.toContain('PRIVATE');
  });

  it('forwards progress frames before answer content without leaking them into the text', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      'event: progress\ndata: {"step":"visual_understanding","current":1,"total":4}\n\n',
      'event: progress\ndata: {"step":"reading_documents","current":0,"total":3}\n\n',
      'data: {"choices":[{"delta":{"content":"回答"}}]}\n\n',
      'data: [DONE]\n\n',
    ])));
    const order: string[] = [];
    const onProgress = vi.fn(() => order.push('progress'));
    const onContent = vi.fn(() => order.push('content'));

    await createChatStream([{ role: 'user', content: '問題' }], {
      onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
      onContent, onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(), onProgress,
    });

    expect(order).toEqual(['progress', 'progress', 'content']);
    expect(onProgress).toHaveBeenNthCalledWith(1, { step: 'visual_understanding', current: 1, total: 4 });
    expect(onContent).toHaveBeenCalledWith('回答');
  });

  it('opts multipart uploads into in-stream parsing only when progress is consumed', async () => {
    const send = async (withProgress: boolean) => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));
      await createChatStream([{ role: 'user', content: 'Read this' }], {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
        ...(withProgress ? { onProgress: vi.fn() } : {}),
      }, undefined, false, false, 'never', 'attachment-progress', [new File(['content'], 'notes.txt')]);
      const body = (vi.mocked(fetch).mock.calls[0][1] as RequestInit).body as FormData;
      return JSON.parse(String(body.get('messages')));
    };

    expect((await send(true)).attachment_progress).toBe(true);
    expect((await send(false)).attachment_progress).toBeUndefined();
  });

  it('reports an in-stream attachment error without completing an empty answer', async () => {
    const onError = vi.fn();
    const onDone = vi.fn();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      'event: progress\ndata: {"step":"reading_attachments","current":0,"total":1}\n\n',
      'event: attachment_error\ndata: {"detail":{"message":"Invalid file","code":"ATTACHMENT_INVALID_CONTENT"},"status":422}\n\n',
      'data: [DONE]\n\n',
    ])));
    await createChatStream([{ role: 'user', content: 'Read this' }], {
      onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
      onContent: vi.fn(), onCitations: vi.fn(), onDone, onError, onProgress: vi.fn(),
    });

    expect(onError).toHaveBeenCalledWith(expect.objectContaining({
      message: 'Invalid file',
      statusCode: 422,
      responseBody: { detail: { message: 'Invalid file', code: 'ATTACHMENT_INVALID_CONTENT' } },
    }));
    expect(onDone).not.toHaveBeenCalled();
  });

  it('keeps metadata invisible and exposes status before answer content', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        streamResponse([
          'event: metadata\ndata: {"promptTokens":10,"completionTokens":0,"totalTokens":10}\n\n',
          'event: status\ndata: {"status":"retrieving","message":"正在整理相關脈絡"}\n\n',
          'event: action\ndata: {"action":"answer_directly","display_message":"正在整理回答脈絡"}\n\n',
          'event: future_event\ndata: {"schema_version":99,"unknown":true}\n\n',
          'data: {"choices":[{"delta":{"content":"回答內容"}}]}\n\n',
          'data: [DONE]\n\n',
        ])
      )
    );
    const order: string[] = [];
    const onStatus = vi.fn(() => order.push('status'));
    const onContent = vi.fn(() => order.push('content'));
    const onDone = vi.fn(() => order.push('done'));

    await createChatStream(
      [{ role: 'user', content: '測試問題' }],
      {
        onThinkingStart: vi.fn(),
        onThinkingContent: vi.fn(),
        onThinkingEnd: vi.fn(),
        onContent,
        onCitations: vi.fn(),
        onDone,
        onError: vi.fn(),
        onStatus,
      }
    );

    expect(setTokenUsage).toHaveBeenCalledOnce();
    expect(order).toEqual(['status', 'status', 'content', 'done']);
    expect(onStatus).toHaveBeenLastCalledWith('routing', '正在整理回答脈絡');
    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const payload = JSON.parse(String(request.body));
    expect(payload.search_mode).toBe('never');
    expect(payload.use_web_search).toBe(false);
    expect(payload.interface_language).toBe('en');
    expect(payload.tutor_profile).toBe('general');
    expect(payload.response_mode).toBe('text');
    expect(onStatus).toHaveBeenCalledWith('retrieving', '正在整理相關脈絡');
    expect(onContent).toHaveBeenCalledWith('回答內容');
  });

  it('sends voice response mode when requested by live voice', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));

    await createChatStream(
      [{ role: 'user', content: '請用語音說明' }],
      {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      },
      undefined,
      false,
      false,
      'never',
      'conversation-voice',
      [],
      { responseMode: 'voice' },
    );

    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const payload = JSON.parse(String(request.body));
    expect(payload.response_mode).toBe('voice');
  });

  it('sends the selected tutor profile with stream requests', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));

    await createChatStream(
      [{ role: 'user', content: 'Help me analyze Macbeth' }],
      {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      },
      undefined,
      false,
      false,
      'never',
      'conversation-english-tutor',
      [],
      { tutorProfile: 'english' },
    );

    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const payload = JSON.parse(String(request.body));
    expect(payload.tutor_profile).toBe('english');
  });

  it('sends web-search routing flags for OpenRouter-backed search', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));

    await createChatStream(
      [{ role: 'user', content: '請搜尋最新資料' }],
      {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      },
      undefined,
      false,
      false,
      'always',
      'conversation-web-search',
    );

    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const payload = JSON.parse(String(request.body));
    expect(payload.conversation_id).toBe('conversation-web-search');
    expect(new Headers(request.headers).get('x-request-id')).toMatch(/^[A-Za-z0-9_-]+$/);
    expect(payload.search_mode).toBe('always');
    expect(payload.use_web_search).toBe(true);
    expect(payload.use_rag).toBe(false);
  });

  it('sends the selected interface language with stream requests', async () => {
    window.localStorage.setItem('areqa:interface-language', 'zh-TW');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));

    await createChatStream(
      [{ role: 'user', content: 'Explain this' }],
      {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      }
    );

    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const payload = JSON.parse(String(request.body));
    expect(payload.interface_language).toBe('zh-TW');
  });

  it('uses FormData when the request includes attachments', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));
    const attachment = new File(['attachment'], 'notes.txt', { type: 'text/plain' });

    await createChatStream(
      [{ role: 'user', content: '請摘要附件' }],
      {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      },
      undefined,
      false,
      false,
      'never',
      'conversation-1',
      [attachment],
    );

    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    expect(request.body).toBeInstanceOf(FormData);
    expect((request.body as FormData).getAll('attachments')).toEqual([attachment]);
    expect((request.body as FormData).get('messages')).toContain('請摘要附件');
    expect((request.body as FormData).get('messages')).toContain('"interface_language":"en"');
    expect((request.body as FormData).get('messages')).toContain('"tutor_profile":"general"');
  });

  it('preserves web-search routing flags in multipart attachment requests', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));
    const attachment = new File(['attachment'], 'notes.txt', { type: 'text/plain' });

    await createChatStream(
      [{ role: 'user', content: '請搜尋並分析附件' }],
      {
        onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
        onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
      },
      undefined,
      false,
      false,
      'always',
      'conversation-web-search-file',
      [attachment],
      { tutorProfile: 'english' },
    );

    const request = vi.mocked(fetch).mock.calls[0][1] as RequestInit;
    const formData = request.body as FormData;
    const payload = JSON.parse(String(formData.get('messages')));
    expect(formData.getAll('attachments')).toEqual([attachment]);
    expect(new Headers(request.headers).get('x-request-id')).toMatch(/^[A-Za-z0-9_-]+$/);
    expect(payload.search_mode).toBe('always');
    expect(payload.tutor_profile).toBe('english');
    expect(payload.use_web_search).toBe(true);
    expect(payload.use_rag).toBe(false);
  });

  it('sends the PDF圖文精讀 flag with attachments only when it is on', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(['data: [DONE]\n\n'])));
    const attachment = new File(['%PDF-1.4'], 'deck.pdf', { type: 'application/pdf' });
    const callbacks = {
      onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
      onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
    };

    await createChatStream([{ role: 'user', content: '用圖片讀' }], callbacks, undefined, false, false, 'never',
      'conversation-deep-read', [attachment], { deepRead: true });
    await createChatStream([{ role: 'user', content: '一般讀' }], callbacks, undefined, false, false, 'never',
      'conversation-deep-read', [attachment], {});

    const payloadOf = (call: number) => JSON.parse(String(
      ((vi.mocked(fetch).mock.calls[call][1] as RequestInit).body as FormData).get('messages')));
    expect(payloadOf(0).deep_read).toBe(true);
    expect(payloadOf(1)).not.toHaveProperty('deep_read');
  });

  it('dispatches structured answer blocks from SSE', async () => {
    const blocks = [{ type: 'paragraph', text: '第一段' }];
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        streamResponse([
          `event: answer_blocks\ndata: ${JSON.stringify(blocks)}\n\n`,
          'data: [DONE]\n\n',
        ])
      )
    );
    const onAnswerBlocks = vi.fn();

    await createChatStream(
      [{ role: 'user', content: '請圖解' }],
      {
        onThinkingStart: vi.fn(),
        onThinkingContent: vi.fn(),
        onThinkingEnd: vi.fn(),
        onContent: vi.fn(),
        onCitations: vi.fn(),
        onDone: vi.fn(),
        onError: vi.fn(),
        onAnswerBlocks,
      }
    );

    expect(onAnswerBlocks).toHaveBeenCalledWith(blocks);
  });

  it('dispatches only validated privacy-safe image slot metadata', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        streamResponse([
          'event: image_slot\ndata: {"slotId":"img_1","anchorAfterParagraph":1,"contentOffset":12}\n\n',
          'event: image_slot\ndata: {"slotId":"","anchorAfterParagraph":-1,"contentOffset":"bad"}\n\n',
          'data: [DONE]\n\n',
        ])
      )
    );
    const onImageSlot = vi.fn();

    await createChatStream(
      [{ role: 'user', content: '請圖解' }],
      {
        onThinkingStart: vi.fn(),
        onThinkingContent: vi.fn(),
        onThinkingEnd: vi.fn(),
        onContent: vi.fn(),
        onCitations: vi.fn(),
        onDone: vi.fn(),
        onError: vi.fn(),
        onImageSlot,
      }
    );

    expect(onImageSlot).toHaveBeenCalledOnce();
    expect(onImageSlot).toHaveBeenCalledWith({
      slotId: 'img_1',
      anchorAfterParagraph: 1,
      contentOffset: 12,
    });
  });
});

describe('answer completion before suggestions', () => {
  const base = () => ({
    onThinkingStart: vi.fn(), onThinkingContent: vi.fn(), onThinkingEnd: vi.fn(),
    onContent: vi.fn(), onCitations: vi.fn(), onDone: vi.fn(), onError: vi.fn(), onSuggestions: vi.fn(),
  });

  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it('finishes the turn on answer_complete and delivers suggestions afterwards (2026-11-15: +1.0-1.2 s wait)', async () => {
    const order: string[] = [];
    const callbacks = base();
    callbacks.onDone.mockImplementation(() => order.push('done'));
    callbacks.onSuggestions.mockImplementation(() => order.push('suggestions'));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      'data: {"choices":[{"delta":{"content":"答案"}}]}\n\n',
      'event: answer_complete\ndata: {}\n\n',
      'event: suggestions\ndata: ["下一題？"]\n\n',
      'event: done\ndata: {"suggestions":["下一題？"]}\n\n',
      'data: [DONE]\n\n',
    ])));

    await createChatStream([{ role: 'user', content: 'q' }], callbacks, undefined, false, false, 'never', 'c1');

    expect(order).toEqual(['done', 'suggestions']);
    expect(callbacks.onDone).toHaveBeenCalledTimes(1);
    expect(callbacks.onDone).toHaveBeenCalledWith([]);
    expect(callbacks.onSuggestions).toHaveBeenCalledTimes(1);
  });

  it('delivers late suggestions from the done event when no suggestions event was sent', async () => {
    const callbacks = base();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      'event: answer_complete\ndata: {}\n\n',
      'event: done\ndata: {"suggestions":["A？"]}\n\n',
      'data: [DONE]\n\n',
    ])));

    await createChatStream([{ role: 'user', content: 'q' }], callbacks, undefined, false, false, 'never', 'c2');

    expect(callbacks.onDone).toHaveBeenCalledTimes(1);
    expect(callbacks.onSuggestions).toHaveBeenCalledWith(['A？']);
  });

  it('keeps the legacy order when the backend sends no answer_complete', async () => {
    const callbacks = base();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      'event: done\ndata: {"suggestions":["A？"]}\n\n',
      'data: [DONE]\n\n',
    ])));

    await createChatStream([{ role: 'user', content: 'q' }], callbacks, undefined, false, false, 'never', 'c3');

    expect(callbacks.onDone).toHaveBeenCalledWith(['A？']);
    expect(callbacks.onSuggestions).not.toHaveBeenCalled();
  });
});
