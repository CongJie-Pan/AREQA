import { describe, it, expect, beforeEach } from 'vitest';
import { useChatStore } from '@/store/chat';

describe('Chat Store', () => {
  beforeEach(() => {
    useChatStore.getState().clearMessages();
    useChatStore.getState().resetStreamingState();
    useChatStore.getState().setQuotedText(null);
  });

  it('records progress steps, updating counts of a repeated step in place', () => {
    const state = useChatStore.getState();
    state.startStreaming('assistant-progress');
    state.pushTurnProgress({ step: 'analyzing' });
    state.pushTurnProgress({ step: 'visual_understanding', current: 1, total: 4 });
    state.pushTurnProgress({ step: 'visual_understanding', current: 3, total: 4 });

    const steps = useChatStore.getState().turnProgress;
    expect(steps.map((entry) => entry.step)).toEqual(['analyzing', 'visual_understanding']);
    expect(steps[1]).toMatchObject({ current: 3, total: 4 });
  });

  it('shows PDF圖文精讀 page batches as one row and each zoom as its own row', () => {
    const state = useChatStore.getState();
    state.startStreaming('assistant-deep-read');
    state.pushTurnProgress({ step: 'deep_reading', current: 0, total: 41, action: 'outline' });
    state.pushTurnProgress({ step: 'deep_reading', current: 6, total: 41, action: 'view', pages: [7, 12] });
    state.pushTurnProgress({ step: 'deep_reading', current: 41, total: 41, action: 'view', pages: [25, 30] });
    state.pushTurnProgress({ step: 'deep_reading', current: 41, total: 41, action: 'zoom', pages: [29] });
    state.pushTurnProgress({ step: 'deep_reading', current: 41, total: 41, action: 'zoom', pages: [29] });
    state.pushTurnProgress({ step: 'deep_reading', current: 41, total: 41, action: 'zoom', pages: [14] });
    state.pushTurnProgress({ step: 'deep_reading', current: 41, total: 41, action: 'notes' });
    state.pushTurnProgress({ step: 'composing' });

    const steps = useChatStore.getState().turnProgress;
    expect(steps.map((entry) => entry.action ?? entry.step)).toEqual(
      ['outline', 'view', 'zoom', 'zoom', 'notes', 'composing']);
    expect(steps[1]).toMatchObject({ current: 41, pages: [25, 30] });
    expect(steps.map((entry) => entry.pages)).toContainEqual([14]);
  });

  it('keeps the PDF圖文精讀 steps on the answer after the live progress resets', () => {
    const state = useChatStore.getState();
    const id = state.addAssistantMessage('conv-activity');
    state.startStreaming(id);
    state.pushTurnProgress({ step: 'deep_reading', current: 0, total: 6, action: 'outline' });
    state.pushTurnProgress({ step: 'deep_reading', current: 6, total: 6, action: 'view', pages: [1, 6] });
    state.pushTurnProgress({ step: 'composing' });
    state.endStreaming();

    const after = useChatStore.getState();
    expect(after.turnProgress).toEqual([]);
    const message = after.messages.find((msg) => msg.id === id);
    expect(message?.activity?.map((entry) => entry.action)).toEqual(['outline', 'view']);
    expect(message?.activity?.[1]).toMatchObject({ pages: [1, 6], current: 6, total: 6 });
  });

  it('adds no activity to ordinary answers', () => {
    const state = useChatStore.getState();
    const id = state.addAssistantMessage('conv-plain');
    state.startStreaming(id);
    state.pushTurnProgress({ step: 'analyzing' });
    state.endStreaming();
    const message = useChatStore.getState().messages.find((msg) => msg.id === id);
    expect(message).not.toHaveProperty('activity');
  });

  it('adds a web search step from the legacy status stream and resets on the next turn', () => {
    const state = useChatStore.getState();
    state.startStreaming('assistant-progress');
    state.setRagStatus('searching_dense', '');
    state.setRagStatus('searching_dense', '');
    expect(useChatStore.getState().turnProgress.map((entry) => entry.step)).toEqual(['web_search']);

    state.startStreaming('assistant-next');
    expect(useChatStore.getState().turnProgress).toEqual([]);
  });

  it('should initialize with quotedText as null', () => {
    const state = useChatStore.getState();
    expect(state.quotedText).toBeNull();
  });

  it('should update quotedText via setQuotedText', () => {
    const testText = 'test selection';
    useChatStore.getState().setQuotedText(testText);
    
    expect(useChatStore.getState().quotedText).toBe(testText);
    
    useChatStore.getState().setQuotedText(null);
    expect(useChatStore.getState().quotedText).toBeNull();
  });

  it('should insert an assistant placeholder at the requested index', () => {
    const state = useChatStore.getState();
    state.setMessages([
      {
        id: 'user-1',
        userId: 'test-user',
        conversationId: 'conversation-1',
        role: 'user',
        content: 'question',
        createdAt: new Date(),
      },
      {
        id: 'assistant-1',
        userId: 'test-user',
        conversationId: 'conversation-1',
        role: 'assistant',
        content: 'old answer',
        createdAt: new Date(),
      },
      {
        id: 'user-2',
        userId: 'test-user',
        conversationId: 'conversation-1',
        role: 'user',
        content: 'later question',
        createdAt: new Date(),
      },
    ]);

    const placeholderId = state.addAssistantMessageAt('conversation-1', 1);
    const messages = useChatStore.getState().messages;

    expect(messages).toHaveLength(4);
    expect(messages.map((message) => message.id)).toEqual([
      'user-1',
      placeholderId,
      'assistant-1',
      'user-2',
    ]);
    expect(messages[1]).toMatchObject({
      conversationId: 'conversation-1',
      role: 'assistant',
      content: '',
      isStreaming: true,
    });
  });

  it('persists answer blocks when streaming ends', () => {
    const state = useChatStore.getState();
    const messageId = state.addAssistantMessage('conversation-1');
    const blocks = [
      { type: 'paragraph' as const, text: '第一段' },
      {
        type: 'image_block' as const,
        slotId: 'visual-1',
        topic: 'Forest plot',
        purpose: 'diagram' as const,
        imageUrl: 'https://example.com/forest.png',
        sourceUrl: 'https://example.com/article',
        sourceDomain: 'example.com',
        caption: 'Forest plot example',
        safetyStatus: 'pass' as const,
        matchConfidence: 0.6,
      },
    ];

    state.startStreaming(messageId);
    state.appendContent('第一段');
    state.setAnswerBlocks(blocks);
    state.endStreaming(undefined, blocks);

    const message = useChatStore.getState().messages.find((item) => item.id === messageId);
    expect(message?.answerBlocks).toEqual(blocks);
    expect(useChatStore.getState().currentAnswerBlocks).toEqual([]);
  });

  it('records validated image slots once and keeps them on the live message', () => {
    const state = useChatStore.getState();
    const messageId = state.addAssistantMessage('conversation-1');
    state.startStreaming(messageId);

    state.addImageSlot({ slotId: 'img_1', anchorAfterParagraph: 0, contentOffset: 5 });
    state.addImageSlot({ slotId: 'img_1', anchorAfterParagraph: 0, contentOffset: 5 });
    state.addImageSlot({ slotId: 'invalid', anchorAfterParagraph: -1, contentOffset: -1 });
    state.addImageSlot({ slotId: 'img_2', anchorAfterParagraph: 1, contentOffset: 10 });
    state.addImageSlot({ slotId: 'img_3', anchorAfterParagraph: 2, contentOffset: 15 });
    state.addImageSlot({ slotId: 'img_4', anchorAfterParagraph: 3, contentOffset: 20 });
    state.addImageSlot({ slotId: 'img_5', anchorAfterParagraph: 4, contentOffset: 25 });
    state.endStreaming();

    const message = useChatStore.getState().messages.find((item) => item.id === messageId);
    expect(message?.streamImageSlots).toEqual([
      { slotId: 'img_1', anchorAfterParagraph: 0, contentOffset: 5 },
      { slotId: 'img_2', anchorAfterParagraph: 1, contentOffset: 10 },
      { slotId: 'img_3', anchorAfterParagraph: 2, contentOffset: 15 },
      { slotId: 'img_4', anchorAfterParagraph: 3, contentOffset: 20 },
    ]);
  });

  it('hides the visible RAG panel state when answer content starts streaming', () => {
    const state = useChatStore.getState();
    const messageId = state.addAssistantMessage('conversation-1');

    state.startStreaming(messageId);
    state.setRagStatus('routing', 'Backend routing text');
    expect(useChatStore.getState().ragStatus).toBe('routing');

    state.appendContent('answer starts');
    expect(useChatStore.getState().ragStatus).toBe('generating');
  });

  it('does not resurrect visible RAG panel states after generation has started', () => {
    const state = useChatStore.getState();
    const messageId = state.addAssistantMessage('conversation-1');

    state.startStreaming(messageId);
    state.appendThinkingContent('thinking starts');
    expect(useChatStore.getState().ragStatus).toBe('generating');

    state.setRagStatus('routing', 'Late backend routing text');
    expect(useChatStore.getState().ragStatus).toBe('generating');

    state.setRagStatus('searching_dense', 'Late backend search text');
    expect(useChatStore.getState().ragStatus).toBe('generating');
  });
});
