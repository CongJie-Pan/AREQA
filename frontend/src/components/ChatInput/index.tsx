'use client';

/**
 * ChatInput Component
 * Text input for sending messages with validation
 */

import React, { useState, useCallback, useRef, useEffect, useLayoutEffect } from 'react';
import {
  ArrowUp,
  AudioLines,
  BookOpen,
  Check,
  CornerDownRight,
  FileSearch,
  ImagePlus,
  Globe2,
  Mic,
  MicOff,
  Plus,
  Square,
  Upload,
  Video,
  VideoOff,
  X,
} from 'lucide-react';
import { Dropdown, message, Tooltip } from 'antd';
import type { MenuProps } from 'antd';
import { useChatStore } from '@/store/chat';
import { useConversationStore } from '@/store/conversation';
import { logSearchDiagnostic } from '@/services/searchDiagnostics';
import { useStyles } from './styles';
import { useUserPreferences } from '@/contexts/UserPreferencesContext';
import { transcribeSpeech } from '@/services/speech/transcription';
import { prefetchAttachmentPreview } from '@/utils/attachmentPreview';
import { readRequestModesFromClipboard } from '@/utils/requestModeClipboard';
import { ComposerAttachmentTile } from './ComposerAttachmentTile';
import { normalizeVoiceTranscript } from '@/services/realtime/language';

/** Maximum allowed message length */
const MAX_MESSAGE_LENGTH = 4000;
/** Maximum number of files that can be staged in one outgoing message. */
const MAX_ATTACHMENT_COUNT = 10;
const MAX_ATTACHMENT_BYTES = 40 * 1024 * 1024;
const MAX_TOTAL_ATTACHMENT_BYTES = MAX_ATTACHMENT_BYTES;
const DICTATION_WAVE_BAR_COUNT = 34;
const IDLE_DICTATION_WAVE_LEVEL = 0.1;
const EXPANDED_COMPOSER_MIN_SCROLL_HEIGHT = 34;
const EXPANDED_COMPOSER_MIN_CHARS = 96;
// Space between the last mode chip and the first typed character.
const MODE_TOKEN_GAP_PX = 6;
const SUPPORTED_ATTACHMENT_TYPES = new Set([
  'image/png', 'image/jpeg', 'image/webp', 'image/gif',
  'application/pdf', 'text/plain', 'text/markdown',
]);
const GENERIC_TEXT_UPLOAD_TYPES = new Set(['', 'application/octet-stream', 'text/plain', 'text/markdown']);
const PASTED_IMAGE_EXTENSION_BY_TYPE: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
  'image/gif': 'gif',
};

type AttachmentValidationKey =
  | 'maxAttachments'
  | 'unsupportedAttachment'
  | 'emptyAttachment'
  | 'attachmentTooLarge'
  | 'attachmentsTooLarge';

interface AttachmentPreview {
  file: File;
  objectUrl: string | null;
}

/**
 * Validates the complete staged attachment set before state changes.
 *
 * Args:
 *   currentAttachments: Files already staged in the composer.
 *   incomingAttachments: Files from picker, paste, or drag-and-drop.
 *
 * Returns:
 *   A translation key for the first validation failure, or null when accepted.
 *
 * Side effects:
 *   None.
 */
function validateAttachmentCandidates(currentAttachments: File[], incomingAttachments: File[]): AttachmentValidationKey | null {
  const candidates = [...currentAttachments, ...incomingAttachments];
  if (candidates.length > MAX_ATTACHMENT_COUNT) {
    return 'maxAttachments';
  }

  let totalSize = 0;
  for (const attachment of candidates) {
    if (!isSupportedAttachment(attachment)) {
      return 'unsupportedAttachment';
    }
    if (attachment.size === 0) {
      return 'emptyAttachment';
    }
    if (attachment.size > MAX_ATTACHMENT_BYTES) {
      return 'attachmentTooLarge';
    }
    totalSize += attachment.size;
  }

  return totalSize > MAX_TOTAL_ATTACHMENT_BYTES ? 'attachmentsTooLarge' : null;
}

function isSupportedAttachment(attachment: File): boolean {
  if (SUPPORTED_ATTACHMENT_TYPES.has(attachment.type)) return true;
  const extension = attachment.name.split('.').pop()?.toLowerCase() ?? '';
  return ['txt', 'md'].includes(extension) && GENERIC_TEXT_UPLOAD_TYPES.has(attachment.type);
}

/**
 * Checks whether a drag event carries files rather than selected text or links.
 *
 * Args:
 *   event: Native window drag event.
 *
 * Returns:
 *   True when the browser reports a file payload.
 *
 * Side effects:
 *   None.
 */
function isFileDrag(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes('Files');
}

/**
 * Converts browser FileList values into arrays for shared validation.
 *
 * Args:
 *   files: FileList, array, null, or undefined from a browser input source.
 *
 * Returns:
 *   A plain File array.
 *
 * Side effects:
 *   None.
 */
function fileListToArray(files: FileList | File[] | null | undefined): File[] {
  return Array.from(files ?? []);
}

/**
 * Gives clipboard images deterministic File metadata before upload.
 *
 * Args:
 *   file: Browser-provided clipboard image file.
 *
 * Returns:
 *   A new File with a timestamped name and preserved MIME type.
 *
 * Side effects:
 *   Reads the current time for the generated filename.
 */
function createPastedImageFile(file: File): File {
  const extension = PASTED_IMAGE_EXTENSION_BY_TYPE[file.type] ?? 'png';
  return new File(
    [file],
    `pasted-image-${new Date().toISOString().replace(/[:.]/g, '-')}.${extension}`,
    { type: file.type, lastModified: Date.now() },
  );
}

/**
 * Extracts image files from clipboard data while ignoring pasted text.
 *
 * Args:
 *   items: Clipboard items from a paste event.
 *
 * Returns:
 *   Timestamped image files that can enter the regular attachment pipeline.
 *
 * Side effects:
 *   Reads clipboard item file handles supplied by the browser event.
 */
function clipboardImagesToFiles(items: DataTransferItemList | undefined): File[] {
  return Array.from(items ?? [])
    .filter((item) => item.kind === 'file' && item.type.startsWith('image/'))
    .map((item) => item.getAsFile())
    .filter((file): file is File => file !== null)
    .map(createPastedImageFile);
}

/**
 * Formats byte counts for compact attachment preview cards.
 *
 * Args:
 *   bytes: File size in bytes.
 *
 * Returns:
 *   Human-readable B, KB, or MB text.
 *
 * Side effects:
 *   None.
 */
/**
 * Monitors a microphone stream and maps recent audio energy to waveform bars.
 *
 * Args:
 *   stream: Browser microphone stream captured for composer dictation.
 *   onLevels: Receives normalized bar levels in the range [0, 1].
 *
 * Returns:
 *   Cleanup callback that stops animation frames and closes the audio context.
 *
 * Side effects:
 *   Creates a short-lived Web Audio analyser. It does not record, persist, or
 *   log raw audio; the caller owns MediaRecorder capture separately.
 */
function startDictationLevelMonitor(
  stream: MediaStream,
  onLevels: (levels: number[]) => void,
): () => void {
  if (typeof window === 'undefined' || !window.AudioContext) {
    return () => undefined;
  }

  let audioContext: AudioContext;
  let analyser: AnalyserNode;
  let source: MediaStreamAudioSourceNode;
  try {
    audioContext = new window.AudioContext();
    analyser = audioContext.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.82;
    source = audioContext.createMediaStreamSource(stream);
    source.connect(analyser);
    if (audioContext.state === 'suspended') {
      void audioContext.resume().catch(() => undefined);
    }
  } catch {
    return () => undefined;
  }

  const samples = new Uint8Array(analyser.frequencyBinCount);
  let animationFrameId = 0;
  let closed = false;
  let smoothedLevel = IDLE_DICTATION_WAVE_LEVEL;
  let frame = 0;

  const tick = () => {
    if (closed) return;
    analyser.getByteFrequencyData(samples);
    const sum = samples.reduce((total, sample) => total + sample, 0);
    const rawLevel = Math.min(1, Math.max(0, (sum / Math.max(samples.length, 1) - 5) / 92));
    smoothedLevel += (rawLevel - smoothedLevel) * (rawLevel > smoothedLevel ? 0.28 : 0.12);
    frame += 1;
    onLevels(Array.from({ length: DICTATION_WAVE_BAR_COUNT }, (_, index) => {
      const centerDistance = Math.abs(index - (DICTATION_WAVE_BAR_COUNT - 1) / 2) / (DICTATION_WAVE_BAR_COUNT / 2);
      const centerWeight = Math.max(0.16, 1 - centerDistance ** 1.9);
      const breathing = 0.04 * Math.sin(frame * 0.09 + index * 0.72);
      const level = IDLE_DICTATION_WAVE_LEVEL + smoothedLevel * centerWeight + breathing;
      return Math.min(0.84, Math.max(IDLE_DICTATION_WAVE_LEVEL, level));
    }));
    animationFrameId = window.requestAnimationFrame(tick);
  };

  animationFrameId = window.requestAnimationFrame(tick);

  return () => {
    closed = true;
    if (animationFrameId) window.cancelAnimationFrame(animationFrameId);
    source.disconnect();
    analyser.disconnect();
    onLevels(Array.from({ length: DICTATION_WAVE_BAR_COUNT }, () => IDLE_DICTATION_WAVE_LEVEL));
    void audioContext.close().catch(() => undefined);
  };
}

export interface ChatInputProps {
  /** Callback when message is sent */
  onSend: (message: string, attachments?: File[], options?: { createImage?: boolean }) =>
    | void
    | { completed: boolean; cancelled?: boolean }
    | Promise<void | { completed: boolean; cancelled?: boolean }>;
  /** Whether input is disabled */
  disabled?: boolean;
  /** Placeholder text */
  placeholder?: string;
  /** Class name for styling */
  className?: string;
  /** Maximum message length (default: 4000) */
  maxLength?: number;
  /** Whether AI is currently streaming response */
  isStreaming?: boolean;
  /** Whether an image job is preparing or generating independently of streaming. */
  isGeneratingImage?: boolean;
  /** Callback when stop button is clicked */
  onStop?: () => void;
  /** Callback when the live voice tutor button is clicked. */
  onOpenLiveTutor?: () => void;
  /** Whether the composer is controlling an active live voice session. */
  isLiveVoiceActive?: boolean;
  /** Whether the active live voice microphone is muted. */
  isLiveVoiceMuted?: boolean;
  /** Whether avatar video is preferred for the active live voice session. */
  isLiveVoiceAvatarEnabled?: boolean;
  /** Callback that toggles microphone capture for the active voice session. */
  onToggleLiveVoiceMute?: () => void;
  /** Callback that toggles avatar video rendering for the active voice session. */
  onToggleLiveVoiceAvatar?: () => void;
  /** Callback that ends the active live voice session. */
  onCloseLiveVoice?: () => void;
  /** Topic Finder conversation: only file upload stays in the + menu; image and tutor modes are off. */
  topicFinder?: boolean;
}

const LIVE_VOICE_LABELS = {
  'zh-TW': {
    open: '開啟即時語音',
    mute: '靜音',
    unmute: '取消靜音',
    avatarOn: '開啟虛擬角色',
    avatarOff: '關閉虛擬角色',
    close: '結束語音',
  },
  'zh-CN': {
    open: '开启即时语音',
    mute: '静音',
    unmute: '取消静音',
    avatarOn: '开启虚拟角色',
    avatarOff: '关闭虚拟角色',
    close: '结束语音',
  },
  en: {
    open: 'Start live voice',
    mute: 'Mute',
    unmute: 'Unmute',
    avatarOn: 'Show avatar',
    avatarOff: 'Hide avatar',
    close: 'End voice',
  },
} as const;

const DICTATION_LABELS = {
  'zh-TW': {
    start: '語音輸入',
    cancel: '取消語音輸入',
    confirm: '確認語音輸入',
    unavailable: '此瀏覽器不支援語音輸入。',
    failed: '語音轉文字失敗，請稍後再試。',
  },
  'zh-CN': {
    start: '语音输入',
    cancel: '取消语音输入',
    confirm: '确认语音输入',
    unavailable: '此浏览器不支持语音输入。',
    failed: '语音转文字失败，请稍后再试。',
  },
  en: {
    start: 'Voice dictation',
    cancel: 'Cancel dictation',
    confirm: 'Confirm dictation',
    unavailable: 'Voice dictation is not supported in this browser.',
    failed: 'Speech transcription failed. Please try again.',
  },
} as const;

const WEB_SEARCH_LABELS = {
  'zh-TW': {
    enable: '開啟網路搜尋',
    disable: '關閉網路搜尋',
  },
  'zh-CN': {
    enable: '开启网络搜索',
    disable: '关闭网络搜索',
  },
  en: {
    enable: 'Enable web search',
    disable: 'Disable web search',
  },
} as const;

const ADD_MENU_LABELS = {
  'zh-TW': {
    open: '新增',
    upload: '上傳檔案',
    uploadDescription: '從電腦上傳 PDF、圖片或文字檔',
    createImage: 'Create Image',
    createImageDescription: '把想法畫成圖',
    englishTutor: 'English Tutor',
    englishTutorDescription: '英文口說、閱讀、寫作與文學分析',
    pdfVisualRead: 'PDF圖文精讀',
    pdfVisualReadDescription: '把 PDF 每頁當圖片讀，圖表數值也看得到',
    pdfVisualReadHint: 'PDF圖文精讀：附上 PDF 後，會先逐頁看圖再回答（約需 30–60 秒）',
    cancelPdfVisualRead: '取消 PDF圖文精讀',
  },
  'zh-CN': {
    open: '新增',
    upload: '上传文件',
    uploadDescription: '从电脑上传 PDF、图片或文本文件',
    createImage: 'Create Image',
    createImageDescription: '把想法画成图',
    englishTutor: 'English Tutor',
    englishTutorDescription: '英文口语、阅读、写作与文学分析',
    pdfVisualRead: 'PDF图文精读',
    pdfVisualReadDescription: '把 PDF 每页当图片读，图表数值也看得到',
    pdfVisualReadHint: 'PDF图文精读：附上 PDF 后，会先逐页看图再回答（约需 30–60 秒）',
    cancelPdfVisualRead: '取消 PDF图文精读',
  },
  en: {
    open: 'Add',
    upload: 'Upload file',
    uploadDescription: 'PDFs, images or text from your computer',
    createImage: 'Create Image',
    createImageDescription: 'Visualize anything',
    englishTutor: 'English Tutor',
    englishTutorDescription: 'Speaking, reading, writing, and literary analysis',
    pdfVisualRead: 'PDF visual read',
    pdfVisualReadDescription: 'Read each PDF page as an image, figures included',
    pdfVisualReadHint: 'PDF visual read: with a PDF attached, every page is read as an image before the answer (about 30–60 s)',
    cancelPdfVisualRead: 'Cancel PDF visual read',
  },
} as const;

/**
 * ChatInput provides text input for sending messages
 * Supports Enter to send, Shift+Enter for new line
 */
export function ChatInput({
  onSend,
  disabled = false,
  placeholder,
  className,
  maxLength = MAX_MESSAGE_LENGTH,
  isStreaming = false,
  isGeneratingImage = false,
  onStop,
  onOpenLiveTutor,
  isLiveVoiceActive = false,
  isLiveVoiceMuted = false,
  isLiveVoiceAvatarEnabled = false,
  onToggleLiveVoiceMute,
  onToggleLiveVoiceAvatar,
  onCloseLiveVoice,
  topicFinder = false,
}: ChatInputProps) {
  const { styles, cx } = useStyles();
  const { t, language } = useUserPreferences();
  const liveVoiceLabels = LIVE_VOICE_LABELS[language];
  const dictationLabels = DICTATION_LABELS[language];
  const webSearchLabels = WEB_SEARCH_LABELS[language];
  const addMenuLabels = ADD_MENU_LABELS[language];
  const [value, setValue] = useState('');
  const [createImage, setCreateImage] = useState(false);
  const [isAddMenuOpen, setIsAddMenuOpen] = useState(false);
  const composerVersionRef = useRef(0);
  const [attachmentPreviews, setAttachmentPreviews] = useState<AttachmentPreview[]>([]);
  const [isDraggingFiles, setIsDraggingFiles] = useState(false);
  const [isTextareaMultiline, setIsTextareaMultiline] = useState(false);
  const [dictationState, setDictationState] = useState<'idle' | 'recording' | 'transcribing'>('idle');
  const [dictationLevels, setDictationLevels] = useState<number[]>(
    () => Array.from({ length: DICTATION_WAVE_BAR_COUNT }, () => IDLE_DICTATION_WAVE_LEVEL),
  );
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dragDepthRef = useRef(0);
  const internalDragRef = useRef(false);
  const attachmentPreviewsRef = useRef<AttachmentPreview[]>([]);
  const dictationChunksRef = useRef<Blob[]>([]);
  const dictationStreamRef = useRef<MediaStream | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const shouldTranscribeDictationRef = useRef(false);
  const stopDictationLevelMonitorRef = useRef<(() => void) | null>(null);
  
  // Connect to global state for mode togglers
  const quotedText = useChatStore((state) => state.quotedText);
  const setQuotedText = useChatStore((state) => state.setQuotedText);
  const composerDraft = useChatStore((state) => state.composerDraft);
  const setComposerDraft = useChatStore((state) => state.setComposerDraft);
  const useWebSearch = useChatStore((state) => state.useWebSearch);
  const toggleWebSearch = useChatStore((state) => state.toggleWebSearch);
  const tutorProfile = useChatStore((state) => state.tutorProfile);
  const setTutorProfile = useChatStore((state) => state.setTutorProfile);
  const pdfVisualRead = useChatStore((state) => state.pdfVisualRead);
  const setPdfVisualRead = useChatStore((state) => state.setPdfVisualRead);
  const activeConversationId = useConversationStore((state) => state.activeConversationId);
  // Topic Finder ignores these modes without clearing the learner's Chat-side choices.
  const createImageActive = createImage && !topicFinder;
  const englishActive = tutorProfile === 'english' && !topicFinder;
  const pdfVisualReadActive = pdfVisualRead && !topicFinder && !createImageActive;

  // PDF圖文精讀 belongs to one conversation. A draft getting its first id keeps the
  // toggle; switching to another conversation or starting a new chat clears it.
  const previousConversationIdRef = useRef(activeConversationId);
  useEffect(() => {
    const previous = previousConversationIdRef.current;
    previousConversationIdRef.current = activeConversationId;
    if (previous && previous !== activeConversationId) setPdfVisualRead(false);
  }, [activeConversationId, setPdfVisualRead]);

  const isOverLimit = value.length > maxLength;
  const shouldUseExpandedShape = attachmentPreviews.length > 0
    || Boolean(quotedText)
    || isTextareaMultiline
    || value.includes('\n')
    || value.length > EXPANDED_COMPOSER_MIN_CHARS;

  // Mode chips sit on the first text line like a leading word: the textarea's
  // first line is indented by their width, so wrapped lines start at the left
  // edge under the chips instead of in a narrow column beside them.
  const modeTokensRef = useRef<HTMLDivElement>(null);
  const [modeIndent, setModeIndent] = useState(0);
  const hasModeToken = createImageActive || englishActive || pdfVisualReadActive;
  useLayoutEffect(() => {
    const tokens = modeTokensRef.current;
    if (!hasModeToken || !tokens) return;
    const measure = () => setModeIndent(Math.ceil(tokens.getBoundingClientRect().width) + MODE_TOKEN_GAP_PX);
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(tokens);
    return () => observer?.disconnect();
  }, [hasModeToken, createImageActive, englishActive, pdfVisualReadActive, language]);
  // Without a chip there is nothing to indent past, whatever was measured last.
  const textIndent = hasModeToken ? modeIndent : 0;

  // Measure before paint; width/font changes can wrap text without changing value.
  useLayoutEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    let disposed = false;
    let lastWidth = textarea.clientWidth;
    const resize = () => {
      if (disposed) return;
      textarea.style.overflowY = 'hidden';
      textarea.style.height = 'auto';
      const contentHeight = Math.max(22, textarea.scrollHeight);
      textarea.style.height = `${Math.min(contentHeight, 200)}px`;
      textarea.style.overflowY = contentHeight > 200 ? 'auto' : 'hidden';
      setIsTextareaMultiline(contentHeight > EXPANDED_COMPOSER_MIN_SCROLL_HEIGHT);
    };
    resize();
    const frame = requestAnimationFrame(resize);
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
      const width = textarea.clientWidth;
      if (width === lastWidth) return;
      lastWidth = width;
      resize();
    });
    observer?.observe(textarea);
    window.addEventListener('resize', resize);
    document.fonts?.addEventListener('loadingdone', resize);
    void document.fonts?.ready.then(resize);
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer?.disconnect();
      window.removeEventListener('resize', resize);
      document.fonts?.removeEventListener('loadingdone', resize);
    };
  }, [value, dictationState, language, textIndent]);

  // An accepted suggestion only fills the composer; the learner still decides to send.
  // The text is applied during render (React's "adjust state on change" pattern);
  // `appliedDraft` resets once the store clears, so the same text can be adopted again.
  const [appliedDraft, setAppliedDraft] = useState<string | null>(null);
  if (composerDraft && composerDraft !== appliedDraft) {
    setAppliedDraft(composerDraft);
    setValue((current) => (current.trim() ? `${current}\n${composerDraft}` : composerDraft));
  } else if (!composerDraft && appliedDraft !== null) {
    setAppliedDraft(null);
  }
  useEffect(() => {
    if (!composerDraft) return;
    setComposerDraft(null);
    textareaRef.current?.focus();
  }, [composerDraft, setComposerDraft]);

  // Focus textarea when quotedText changes
  useEffect(() => {
    if (quotedText && textareaRef.current) {
      textareaRef.current.focus();
    }
  }, [quotedText]);

  useEffect(() => {
    attachmentPreviewsRef.current = attachmentPreviews;
  }, [attachmentPreviews]);

  useEffect(() => () => {
    for (const preview of attachmentPreviewsRef.current) {
      if (preview.objectUrl) URL.revokeObjectURL(preview.objectUrl);
    }
    mediaRecorderRef.current = null;
    stopDictationLevelMonitorRef.current?.();
    stopDictationLevelMonitorRef.current = null;
    dictationStreamRef.current?.getTracks().forEach((track) => track.stop());
    dictationStreamRef.current = null;
  }, []);

  const reportAttachmentError = useCallback((errorKey: AttachmentValidationKey) => {
    if (errorKey === 'maxAttachments') {
      message.error(t(errorKey, { count: MAX_ATTACHMENT_COUNT }));
      return;
    }
    message.error(t(errorKey));
  }, [t]);

  const addAttachments = useCallback((incomingAttachments: File[]) => {
    if (incomingAttachments.length === 0 || disabled) return;

    const currentFiles = attachmentPreviews.map((preview) => preview.file);
    const validationError = validateAttachmentCandidates(currentFiles, incomingAttachments);
    if (validationError) {
      reportAttachmentError(validationError);
      return;
    }

    // Overlap thumbnail rendering with typing so sending rarely waits on it.
    incomingAttachments.forEach((file) => { void prefetchAttachmentPreview(file); });
    setAttachmentPreviews((current) => [
      ...current,
      ...incomingAttachments.map((file) => ({
        file,
        objectUrl: file.type.startsWith('image/') ? URL.createObjectURL(file) : null,
      })),
    ]);
  }, [attachmentPreviews, disabled, reportAttachmentError]);

  useEffect(() => {
    const resetDragState = () => {
      internalDragRef.current = false;
      dragDepthRef.current = 0;
      setIsDraggingFiles(false);
    };

    const handleDocumentDragStart = () => {
      internalDragRef.current = true;
      dragDepthRef.current = 0;
      setIsDraggingFiles(false);
    };

    const handleWindowDragEnter = (event: DragEvent) => {
      if (internalDragRef.current) return;
      if (!isFileDrag(event)) return;
      event.preventDefault();
      dragDepthRef.current += 1;
      if (!disabled) setIsDraggingFiles(true);
    };

    const handleWindowDragOver = (event: DragEvent) => {
      if (internalDragRef.current) return;
      if (!isFileDrag(event)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = disabled ? 'none' : 'copy';
    };

    const handleWindowDragLeave = (event: DragEvent) => {
      if (internalDragRef.current) return;
      if (!isFileDrag(event)) return;
      event.preventDefault();
      dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
      if (dragDepthRef.current === 0) setIsDraggingFiles(false);
    };

    const handleWindowDrop = (event: DragEvent) => {
      if (internalDragRef.current) {
        resetDragState();
        return;
      }
      if (!isFileDrag(event)) return;
      event.preventDefault();
      dragDepthRef.current = 0;
      setIsDraggingFiles(false);
      addAttachments(fileListToArray(event.dataTransfer?.files));
    };

    document.addEventListener('dragstart', handleDocumentDragStart, true);
    document.addEventListener('dragend', resetDragState, true);
    window.addEventListener('dragenter', handleWindowDragEnter);
    window.addEventListener('dragover', handleWindowDragOver);
    window.addEventListener('dragleave', handleWindowDragLeave);
    window.addEventListener('drop', handleWindowDrop);

    return () => {
      document.removeEventListener('dragstart', handleDocumentDragStart, true);
      document.removeEventListener('dragend', resetDragState, true);
      window.removeEventListener('dragenter', handleWindowDragEnter);
      window.removeEventListener('dragover', handleWindowDragOver);
      window.removeEventListener('dragleave', handleWindowDragLeave);
      window.removeEventListener('drop', handleWindowDrop);
    };
  }, [addAttachments, disabled]);

  const handleSend = useCallback(async () => {
    const trimmedValue = value.trim();
    const composerVersionAtSend = composerVersionRef.current;
    const sendingAsImage = createImageActive;
    const previewsToSend = attachmentPreviews;
    const quotedTextToSend = quotedText;

    // Validation checks
    if (!trimmedValue && !quotedTextToSend && previewsToSend.length === 0) {
      return;
    }

    if (disabled || isGeneratingImage) return;

    // Check message length
    if (trimmedValue.length > maxLength) {
      message.error(t('messageTooLong', { maxLength }));
      return;
    }

    // Construct final message with quote if exists
    let finalMessage = trimmedValue;
    if (quotedTextToSend) {
      const formattedQuote = quotedTextToSend
        .split('\n')
        .map(line => (line.startsWith('>') ? line : `> ${line}`))
        .join('\n');
      const quotePrompt = trimmedValue || t('quotedTextDefaultPrompt');
      finalMessage = `${formattedQuote}\n\n${quotePrompt}`;
    }

    setValue('');
    if (sendingAsImage) setCreateImage(false);
    setIsTextareaMultiline(false);
    setAttachmentPreviews([]);
    setQuotedText(null);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }

    const restoreDraft = () => {
      setValue((currentValue) => (currentValue === '' ? value : currentValue));
      setAttachmentPreviews((currentPreviews) => (
        currentPreviews.length === 0 ? previewsToSend : currentPreviews
      ));
      if (quotedTextToSend) {
        setQuotedText(quotedTextToSend);
      }
    };

    try {
      const filesToSend = previewsToSend.map((preview) => preview.file);
      const searchState = useChatStore.getState();
      logSearchDiagnostic('send_clicked', {
        component: 'ChatInput',
        conversationId: useConversationStore.getState().activeConversationId ?? '',
        searchMode: searchState.searchMode, useWebSearch: searchState.useWebSearch,
        useRag: searchState.useRag, attachmentCount: filesToSend.length,
      });
      const result = createImageActive
        ? await onSend(finalMessage, filesToSend, { createImage: true })
        : filesToSend.length > 0
          ? await onSend(finalMessage, filesToSend)
          : await onSend(finalMessage);

      if (result && 'completed' in result && !result.completed && !result.cancelled) {
        restoreDraft();
        if (sendingAsImage && composerVersionRef.current === composerVersionAtSend) setCreateImage(true);
        return;
      }

      for (const preview of previewsToSend) {
        if (preview.objectUrl) URL.revokeObjectURL(preview.objectUrl);
      }
    } catch {
      // Preserve text and attachments so the user can retry the request.
      restoreDraft();
      if (sendingAsImage && composerVersionRef.current === composerVersionAtSend) setCreateImage(true);
      return;
    }
  }, [value, attachmentPreviews, createImageActive, disabled, isGeneratingImage, onSend, maxLength, quotedText, setQuotedText, t]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
      // Ignore if user is composing text (e.g. using IME for Chinese)
      if (e.nativeEvent.isComposing) return;

      // Enter to send, Shift+Enter for new line
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        handleSend();
        return;
      }
      // Like slash commands: Backspace in an empty composer removes the last mode.
      if (e.key === 'Backspace' && e.currentTarget.value === '' && e.currentTarget.selectionStart === 0) {
        if (pdfVisualReadActive) setPdfVisualRead(false);
        else if (englishActive) setTutorProfile('general');
        else if (createImageActive) setCreateImage(false);
      }
    },
    [createImageActive, englishActive, handleSend, pdfVisualReadActive, setPdfVisualRead, setTutorProfile]
  );

  const handleChange = useCallback(
    (e: React.ChangeEvent<HTMLTextAreaElement>) => {
      composerVersionRef.current += 1;
      setValue(e.target.value);
    },
    []
  );

  const handleAttachmentChange = useCallback((event: React.ChangeEvent<HTMLInputElement>) => {
    const selected = fileListToArray(event.target.files);
    event.target.value = '';
    addAttachments(selected);
  }, [addAttachments]);

  const handlePaste = useCallback((event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const imageFiles = clipboardImagesToFiles(event.clipboardData?.items);
    if (imageFiles.length > 0) {
      event.preventDefault();
      addAttachments(imageFiles);
      return;
    }
    // A copied AREQA question brings its modes along (e.g. Create Image).
    const copied = readRequestModesFromClipboard(event.clipboardData);
    if (!copied) return;
    event.preventDefault();
    // In Topic Finder only the text is pasted; image and tutor modes do not apply there.
    if (!topicFinder && copied.modes.includes('create_image')) setCreateImage(true);
    if (!topicFinder && copied.modes.includes('english_tutor')) setTutorProfile('english');
    if (!topicFinder && copied.modes.includes('pdf_visual_read') && !copied.modes.includes('create_image')) {
      setPdfVisualRead(true);
    }
    const textarea = event.currentTarget;
    const start = textarea.selectionStart ?? textarea.value.length;
    const end = textarea.selectionEnd ?? start;
    composerVersionRef.current += 1;
    setValue((current) => current.slice(0, start) + copied.text + current.slice(end));
    const caret = start + copied.text.length;
    window.requestAnimationFrame(() => textarea.setSelectionRange(caret, caret));
  }, [addAttachments, setPdfVisualRead, setTutorProfile, topicFinder]);

  const removeAttachment = useCallback((target: AttachmentPreview) => {
    if (target.objectUrl) URL.revokeObjectURL(target.objectUrl);
    setAttachmentPreviews((current) => current.filter((preview) => preview !== target));
  }, []);

  const canSend = (value.trim().length > 0 || attachmentPreviews.length > 0) && !disabled && !isGeneratingImage && !isOverLimit;
  const showStop = onStop && (isGeneratingImage || (isStreaming && !(isLiveVoiceActive && onCloseLiveVoice)));
  const hasComposerContent = value.trim().length > 0 || attachmentPreviews.length > 0 || Boolean(quotedText);
  // One function per row: icon, name, then a short muted description.
  const addMenuRow = (title: string, description: string) => (
    <span className={styles.addMenuItem}>
      <span className={styles.addMenuItemTitle}>{title}</span>
      <span className={styles.addMenuItemDescription}>{description}</span>
    </span>
  );
  const addMenuItems: MenuProps['items'] = [
    { key: 'upload', icon: <Upload size={16} />, label: addMenuRow(addMenuLabels.upload, addMenuLabels.uploadDescription) },
    ...(topicFinder ? [] : [
      { key: 'create-image', icon: <ImagePlus size={16} />, label: addMenuRow(addMenuLabels.createImage, addMenuLabels.createImageDescription) },
      { key: 'english', icon: <BookOpen size={16} />, label: addMenuRow(addMenuLabels.englishTutor, addMenuLabels.englishTutorDescription) },
      { key: 'pdf-visual-read', icon: <FileSearch size={16} />, label: addMenuRow(addMenuLabels.pdfVisualRead, addMenuLabels.pdfVisualReadDescription) },
    ]),
  ];

  const handleAddMenuClick: MenuProps['onClick'] = ({ key }) => {
    if (disabled || dictationState !== 'idle') return;
    if (topicFinder && key !== 'upload') return;
    if (key === 'create-image') {
      // Create Image and PDF圖文精讀 are exclusive: one turn either draws or reads.
      if (!createImage) setPdfVisualRead(false);
      setCreateImage((current) => !current);
      textareaRef.current?.focus();
      return;
    }
    if (key === 'pdf-visual-read') {
      if (!pdfVisualReadActive) setCreateImage(false);
      setPdfVisualRead(!pdfVisualReadActive);
      textareaRef.current?.focus();
      return;
    }
    if (key === 'upload') {
      fileInputRef.current?.click();
      return;
    }
    if (key === 'english') {
      setTutorProfile(tutorProfile === 'english' ? 'general' : 'english');
    }
  };

  const stopDictationTracks = useCallback(() => {
    stopDictationLevelMonitorRef.current?.();
    stopDictationLevelMonitorRef.current = null;
    setDictationLevels(Array.from({ length: DICTATION_WAVE_BAR_COUNT }, () => IDLE_DICTATION_WAVE_LEVEL));
    dictationStreamRef.current?.getTracks().forEach((track) => track.stop());
    dictationStreamRef.current = null;
  }, []);

  const startDictation = useCallback(async () => {
    if (disabled || dictationState !== 'idle') return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      message.error(dictationLabels.unavailable);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const options = MediaRecorder.isTypeSupported?.('audio/webm;codecs=opus')
        ? { mimeType: 'audio/webm;codecs=opus' }
        : undefined;
      const recorder = new MediaRecorder(stream, options);
      dictationChunksRef.current = [];
      dictationStreamRef.current = stream;
      stopDictationLevelMonitorRef.current = startDictationLevelMonitor(stream, setDictationLevels);
      mediaRecorderRef.current = recorder;
      shouldTranscribeDictationRef.current = false;
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) dictationChunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        const shouldTranscribe = shouldTranscribeDictationRef.current;
        const chunks = dictationChunksRef.current;
        const mimeType = recorder.mimeType || 'audio/webm';
        mediaRecorderRef.current = null;
        shouldTranscribeDictationRef.current = false;
        stopDictationTracks();
        if (!shouldTranscribe) {
          setDictationState('idle');
          return;
        }
        setDictationState('transcribing');
        void transcribeSpeech(new Blob(chunks, { type: mimeType }), language)
          .then((transcript) => {
            const normalizedTranscript = normalizeVoiceTranscript(transcript, language).trim();
            if (!normalizedTranscript) return;
            setValue((current) => (current.trim()
              ? `${current.trimEnd()} ${normalizedTranscript}`
              : normalizedTranscript));
            requestAnimationFrame(() => textareaRef.current?.focus());
          })
          .catch(() => {
            message.error(dictationLabels.failed);
          })
          .finally(() => {
            setDictationState('idle');
          });
      };
      recorder.start();
      setDictationState('recording');
    } catch {
      stopDictationTracks();
      mediaRecorderRef.current = null;
      setDictationState('idle');
      message.error(dictationLabels.failed);
    }
  }, [dictationLabels.failed, dictationLabels.unavailable, dictationState, disabled, language, stopDictationTracks]);

  const stopDictation = useCallback((shouldTranscribe: boolean) => {
    const recorder = mediaRecorderRef.current;
    shouldTranscribeDictationRef.current = shouldTranscribe;
    if (recorder && recorder.state !== 'inactive') {
      recorder.stop();
      return;
    }
    shouldTranscribeDictationRef.current = false;
    stopDictationTracks();
    setDictationState('idle');
  }, [stopDictationTracks]);

  return (
    <>
    {isDraggingFiles && (
      <div className={styles.dropOverlay} role="status" aria-live="polite">
        <div className={styles.dropOverlayPanel}>
          <div className={styles.dropOverlayTitle}>{t('dropFilesTitle')}</div>
          <div className={styles.dropOverlaySubtitle}>{t('dropFilesSubtitle')}</div>
        </div>
      </div>
    )}
    <div
      data-tour="composer"
      className={cx(
        'areqa-chat-input-shell',
        attachmentPreviews.length > 0 && 'areqa-chat-input-shell-has-attachments',
        shouldUseExpandedShape && 'areqa-chat-input-shell-expanded',
        className,
      )}
    >
      {/* Quote Preview */}
      {quotedText && (
        <div className={cx('areqa-chat-input-quote-preview', styles.quotePreview)}>
          <CornerDownRight size={14} className={cx('areqa-chat-input-quote-arrow', styles.quoteArrow)} />
          <div className={cx('areqa-chat-input-quote-content', styles.quoteContent)}>{quotedText}</div>
          <button
            className={cx('areqa-chat-input-quote-close', styles.quoteClose)}
            onClick={() => setQuotedText(null)}
            aria-label={t('cancelQuote')}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {attachmentPreviews.length > 0 && (
        <div className={cx('areqa-chat-input-attachment-list', styles.attachmentList)} aria-label={t('pendingAttachments')}>
          {attachmentPreviews.map((preview) => (
            <ComposerAttachmentTile
              key={`${preview.file.name}-${preview.file.lastModified}`}
              file={preview.file}
              objectUrl={preview.objectUrl}
              imageAlt={t('attachmentImagePreview')}
              removeLabel={`${t('delete')} ${preview.file.name}`}
              lineCountLabel={(count) => t('composerLineCount', { count })}
              lowResLabel={t('composerLowRes')}
              onRemove={() => removeAttachment(preview)}
            />
          ))}
        </div>
      )}

      <div
        className={cx(
          'areqa-chat-input-row',
          dictationState !== 'idle' && styles.inputRowRecording,
        )}
        role="group"
        aria-label={t('messageInputRow')}
      >
        <Dropdown
          menu={{
            items: addMenuItems,
            onClick: handleAddMenuClick,
            selectable: true,
            selectedKeys: [
              ...(englishActive ? ['english'] : []),
              ...(createImageActive ? ['create-image'] : []),
              ...(pdfVisualReadActive ? ['pdf-visual-read'] : []),
            ],
          }}
          trigger={['click']}
          disabled={disabled || dictationState !== 'idle'}
          placement="bottomLeft"
          classNames={{ root: styles.addMenu }}
          onOpenChange={setIsAddMenuOpen}
        >
          {/* Hidden while the menu is open so it never covers the first row. */}
          <Tooltip title={addMenuLabels.open} open={isAddMenuOpen ? false : undefined} color="#262626" styles={{ container: { color: '#ffffff' } }}>
            <button
              type="button"
              className={cx(
                'areqa-chat-input-attachment-button',
                styles.attachmentButton,
                englishActive && styles.attachmentButtonActive,
                dictationState !== 'idle' && styles.recordingInactiveControl,
              )}
              disabled={disabled || dictationState !== 'idle'}
              aria-label={addMenuLabels.open}
              data-tour="composer-plus"
              aria-haspopup="menu"
              aria-pressed={englishActive}
            >
              <Plus size={18} />
            </button>
          </Tooltip>
        </Dropdown>
        {dictationState !== 'idle' ? (
          <>
            <div className={styles.dictationWave} aria-hidden>
              {dictationLevels.map((level, index) => (
                <span key={index} style={{ '--wave-level': level.toFixed(3) } as React.CSSProperties} />
              ))}
            </div>
            <button
              type="button"
              className={cx(styles.iconButton, styles.cancelDictationButton)}
              onClick={() => stopDictation(false)}
              aria-label={dictationLabels.cancel}
              disabled={dictationState === 'transcribing'}
            >
              <X size={21} />
            </button>
            <button
              type="button"
              className={cx(styles.iconButton, styles.confirmDictationButton)}
              onClick={() => stopDictation(true)}
              aria-label={dictationLabels.confirm}
              disabled={dictationState === 'transcribing'}
            >
              <Check size={22} />
            </button>
          </>
        ) : (
          <>
            {/* Active modes sit inline after "+", as icon + name (icon only on narrow screens). */}
            <div className={styles.composerField}>
            {hasModeToken && (
            <div ref={modeTokensRef} className={styles.modeTokens} data-testid="chat-input-mode-tokens">
            {createImageActive && (
              <Tooltip title={addMenuLabels.createImage}>
                <span className={cx('areqa-chat-input-mode-token', styles.modeToken)}>
                  <ImagePlus size={16} aria-hidden="true" />
                  <span className={styles.modeTokenLabel}>{addMenuLabels.createImage}</span>
                  <button type="button" onClick={() => setCreateImage(false)} aria-label="Cancel Create Image"><X size={12} /></button>
                </span>
              </Tooltip>
            )}
            {pdfVisualReadActive && (
              <Tooltip title={addMenuLabels.pdfVisualReadHint}>
                <span className={cx('areqa-chat-input-mode-token', styles.modeToken)} data-testid="pdf-visual-read-token">
                  <FileSearch size={16} aria-hidden="true" />
                  <span className={styles.modeTokenLabel}>{addMenuLabels.pdfVisualRead}</span>
                  <button type="button" onClick={() => setPdfVisualRead(false)} aria-label={addMenuLabels.cancelPdfVisualRead}>
                    <X size={12} />
                  </button>
                </span>
              </Tooltip>
            )}
            {englishActive && (
              <Tooltip title={addMenuLabels.englishTutor}>
                <span className={cx('areqa-chat-input-mode-token', styles.modeToken)}>
                  <BookOpen size={16} aria-hidden="true" />
                  <span className={styles.modeTokenLabel}>{addMenuLabels.englishTutor}</span>
                  <button
                    type="button"
                    onClick={() => setTutorProfile('general')}
                    aria-label={`${t('delete')} ${addMenuLabels.englishTutor}`}
                  >
                    <X size={12} />
                  </button>
                </span>
              </Tooltip>
            )}
            </div>
            )}
            <textarea
              ref={textareaRef}
              className="areqa-chat-input-textarea"
              style={textIndent ? { textIndent } : undefined}
              value={value}
              onChange={handleChange}
              onKeyDown={handleKeyDown}
              onPaste={handlePaste}
              // A mode token already fills the start of the row; a placeholder after it reads as clutter.
              placeholder={createImageActive || englishActive || pdfVisualReadActive ? '' : placeholder ?? t('askPlaceholder')}
              disabled={disabled}
              rows={1}
              maxLength={maxLength + 100}
              aria-label={t('messageTextarea')}
            />
            </div>
            <Tooltip title={useWebSearch ? webSearchLabels.disable : webSearchLabels.enable} color="#262626" styles={{ container: { color: '#ffffff' } }}>
              <button
                type="button"
                className={cx(
                  'areqa-chat-input-web-search-button',
                  styles.iconButton,
                  styles.webSearchButton,
                  useWebSearch && styles.webSearchButtonActive,
                )}
                onClick={() => {
                  const previousSearchMode = useChatStore.getState().searchMode;
                  toggleWebSearch();
                  const state = useChatStore.getState();
                  logSearchDiagnostic('toggle', {
                    component: 'ChatInput',
                    conversationId: useConversationStore.getState().activeConversationId ?? '',
                    previousSearchMode, searchMode: state.searchMode,
                    useWebSearch: state.useWebSearch, useRag: state.useRag,
                  });
                }}
                disabled={disabled}
                aria-label={useWebSearch ? webSearchLabels.disable : webSearchLabels.enable}
                aria-pressed={useWebSearch}
              >
                <Globe2 size={19} />
              </button>
            </Tooltip>
            <Tooltip title={dictationLabels.start} color="#262626" styles={{ container: { color: '#ffffff' } }}>
              <button
                type="button"
                className={cx('areqa-chat-input-dictation-button', styles.iconButton, styles.dictationButton)}
                onClick={startDictation}
                disabled={disabled || isLiveVoiceActive}
                aria-label={dictationLabels.start}
              >
                <Mic size={20} />
              </button>
            </Tooltip>
          </>
        )}
        {dictationState !== 'idle' ? null : isLiveVoiceActive && onToggleLiveVoiceMute ? (
          <Tooltip title={isLiveVoiceMuted ? liveVoiceLabels.unmute : liveVoiceLabels.mute} color="#262626" styles={{ container: { color: '#ffffff' } }}>
            <button
              type="button"
              className={cx('areqa-chat-input-voice-button', styles.iconButton, styles.voiceButton)}
              onClick={onToggleLiveVoiceMute}
              aria-label={isLiveVoiceMuted ? liveVoiceLabels.unmute : liveVoiceLabels.mute}
            >
              {isLiveVoiceMuted ? <MicOff size={18} /> : <Mic size={18} />}
            </button>
          </Tooltip>
        ) : onOpenLiveTutor && !hasComposerContent ? (
          <Tooltip title={liveVoiceLabels.open} color="#262626" styles={{ container: { color: '#ffffff' } }}>
            <button
              type="button"
              className={cx('areqa-chat-input-voice-button', styles.iconButton, styles.voiceButton)}
              onClick={onOpenLiveTutor}
              disabled={disabled || hasComposerContent}
              aria-label={liveVoiceLabels.open}
            >
              <AudioLines size={20} />
            </button>
          </Tooltip>
        ) : null}
        {dictationState !== 'idle' ? null : isLiveVoiceActive && onToggleLiveVoiceAvatar ? (
          <Tooltip
            title={isLiveVoiceAvatarEnabled ? liveVoiceLabels.avatarOff : liveVoiceLabels.avatarOn}
            color="#262626"
            styles={{ container: { color: '#ffffff' } }}
          >
            <button
              type="button"
              className={cx(
                'areqa-chat-input-avatar-button',
                styles.iconButton,
                styles.avatarButton,
                !isLiveVoiceAvatarEnabled && styles.avatarButtonInactive,
              )}
              onClick={onToggleLiveVoiceAvatar}
              aria-label={isLiveVoiceAvatarEnabled ? liveVoiceLabels.avatarOff : liveVoiceLabels.avatarOn}
            >
              {isLiveVoiceAvatarEnabled ? <Video size={18} /> : <VideoOff size={18} />}
            </button>
          </Tooltip>
        ) : null}
        {dictationState !== 'idle' ? null : showStop ? (
          <button
            type="button"
            className={cx('areqa-chat-input-send-button', styles.iconButton, styles.sendButton, styles.stopButton)}
            onClick={onStop}
            aria-label={t('stopGenerating')}
          >
            <Square size={16} fill="currentColor" />
          </button>
        ) : isLiveVoiceActive && onCloseLiveVoice ? (
          <Tooltip title={liveVoiceLabels.close} color="#262626" styles={{ container: { color: '#ffffff' } }}>
            <button
              type="button"
              className={cx('areqa-chat-input-send-button', styles.iconButton, styles.sendButton, styles.liveVoiceCloseButton)}
              onClick={onCloseLiveVoice}
              aria-label={liveVoiceLabels.close}
            >
              <X size={20} />
            </button>
          </Tooltip>
        ) : canSend || !onOpenLiveTutor ? (
          <button
            type="button"
            className={cx('areqa-chat-input-send-button', styles.iconButton, styles.sendButton)}
            onClick={handleSend}
            disabled={!canSend}
            aria-label={t('sendMessage')}
          >
            <ArrowUp size={20} />
          </button>
        ) : null}
        {dictationState === 'idle' && isLiveVoiceActive && canSend && (
          <button
            type="button"
            className={cx('areqa-chat-input-send-button', styles.iconButton, styles.sendButton)}
            onClick={handleSend}
            aria-label={t('sendMessage')}
          >
            <ArrowUp size={20} />
          </button>
        )}
      </div>

      <input
        ref={fileInputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif,application/pdf,text/plain,text/markdown,.txt,.md"
        multiple
        hidden
        onChange={handleAttachmentChange}
        aria-label={t('chooseAttachment')}
      />


    </div>
    </>
  );
}

export default ChatInput;
