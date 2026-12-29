'use client';

/**
 * ChatContainer Component
 * Main container that assembles the complete chat interface
 */

import React, { useState, useCallback, useEffect, useMemo, useRef } from 'react';
import { useLiveQuery } from 'dexie-react-hooks';
import { PanelLeftOpen, PanelLeftClose, X, AlertCircle, Download, FileText, FileType, FileCode, Share2, Telescope } from 'lucide-react';
import { App, Button, Drawer, Dropdown, Popover, Space, Tooltip } from 'antd';
import { exportToMarkdown, exportToDocx, exportToPdf } from '@/utils/exportChat';
import { useChatStore, chatSelectors } from '@/store/chat';
import { useConversationStore, conversationSelectors } from '@/store/conversation';
import { resolveConversationKind } from '@/utils/conversationKind';
import { conversationBranchesEnabled } from '@/components/ConversationBranch/BranchIcon';
import { requestSourceMessageFocus } from '@/utils/messageFocus';
import { generateUUID } from '@/utils/id';
import { switchConversation, sendMessage, initializeChatService, cancelCurrentStream, regenerateMessage, editUserMessage, editAssistantMessage, deleteLatestConversationTurn } from '@/services/chat';
import { ConversationList } from '@/components/ConversationList';
import { MessageList, collaborativeAuthor } from '@/components/MessageList';
import type { DisplayMessage } from '@/store/chat/types';
import { ImageGenerationLoading } from '@/components/MessageList/ImageGenerationLoading';
import { ChatInput } from '@/components/ChatInput';
import { useNextStep } from '@/hooks/useNextStep';
import { HomeWorkspaceSwitch } from '@/components/WorkspaceSwitch';
import { TopicCardPanel, topicCardStageLabel } from '@/components/TopicCard';
import { useTopicCard } from '@/hooks/useTopicCard';
import { TopicBranchUnavailableError, exploreCandidateInBranch } from '@/services/topicFinderBranch';
import { TextSelectionToolbar } from '@/components/TextSelectionToolbar';
import { GumPanel } from '@/components/GumPanel';
import { NotesPanel } from '@/components/NotesPanel';
import { ProjectsPanel } from '@/components/Projects';
import { useProjectStore } from '@/store/projects';
import { AuthPrompt } from '@/components/Auth';
import { LiveTutorPanel } from '@/components/LiveTutor';
import { supabase } from '@/lib/supabase';
import { initializeAuth, useAuthStore } from '@/store/auth';
import { useFeatureStore } from '@/store/features';
import { useLiveTutorStore } from '@/store/liveTutor';
import { useNotesStore } from '@/store/notes';
import { syncService } from '@/services/syncService';
import { databaseService } from '@/services/database';
import { db } from '@/database/db';
import { authenticatedFetch } from '@/services/authenticatedFetch';
import { cancelConversationImage, generateConversationImage } from '@/services/generatedImages';
import { useStyles } from './styles';
import { useSidebarResize } from './useSidebarResize';
import { useSidebarState } from './useSidebarState';
import { LongConversationReminder } from './LongConversationReminder';
import { SharePanel, type ShareAccessLevel } from './SharePanel';
import { useShareAccess } from './useShareAccess';
import { useCollaborativeRefresh } from './useCollaborativeRefresh';
import { isMemberConversation, markOwnerCollaboration } from '@/services/collaborationSync';
import { useSharedConversationView } from './useSharedConversationView';
import { SharedMessages, SharedOwnerBar } from '@/components/SharedConversation';
import { OnboardingTour } from '@/components/Onboarding/OnboardingTour';
import { hasSeenFeatureTour, hasSeenOnboarding, hasSeenTopicFinderTour, recordOnboardingOutcome, useOnboardingStore } from '@/store/onboarding';
import { detectUnusedFeatureSteps } from '@/services/onboardingFeatures';
import { useUserPreferences } from '@/contexts/UserPreferencesContext';
import { logger } from '@/utils/logger';

/**
 * Error type classification for user-friendly messages
 */
function getErrorMessage(error: unknown): { message: string; isRetryable: boolean } {
  const errorMessage = error instanceof Error ? error.message : String(error);
  const lowerMessage = errorMessage.toLowerCase();

  if (lowerMessage.includes('network') || lowerMessage.includes('fetch') || lowerMessage.includes('connection')) {
    return {
      message: '網路連線錯誤。請確認你的網路狀況後再試一次。',
      isRetryable: true,
    };
  }

  if (lowerMessage.includes('rate limit') || lowerMessage.includes('429')) {
    return {
      message: '請求太頻繁。請稍候再試。',
      isRetryable: true,
    };
  }

  if (lowerMessage.includes('unauthorized') || lowerMessage.includes('401') || lowerMessage.includes('api key')) {
    return {
      message: '驗證失敗。請檢查你的 API 密鑰設定。',
      isRetryable: false,
    };
  }

  if (lowerMessage.includes('timeout')) {
    return {
      message: '請求超時。請再試一次。',
      isRetryable: true,
    };
  }

  return {
    message: `發送訊息失敗：${errorMessage}`,
    isRetryable: true,
  };
}

export interface ChatContainerProps {
  /** Class name for styling */
  className?: string;
  /** The page was opened with a valid `?share=` token (known on the server). */
  openingShare?: boolean;
}
import { SidePanelType } from '@/types/panel';

const AVATAR_PANE_DEFAULT_WIDTH = 320;
const AVATAR_PANE_MIN_WIDTH = 260;
const AVATAR_PANE_MAX_WIDTH = 420;
const RESPONSE_PANE_MIN_WIDTH = 420;


/**
 * ChatContainer is the main component that assembles the chat interface
 */
export function ChatContainer({ className, openingShare = false }: ChatContainerProps) {
  const { styles, cx } = useStyles();
  const { message: antMessageApi, modal, notification } = App.useApp();
  const { t, language } = useUserPreferences();
  const {
    isOpen: sidebarOpen, isMobile, desktopCollapsed, mobileOpen,
    toggle: toggleSidebar, open: openSidebar, collapseDesktop, closeMobile: closeSidebar,
  } = useSidebarState();
  const sidebarId = React.useId();
  const sidebarResize = useSidebarResize(collapseDesktop);
  const sidebarWidth = sidebarResize.width;
  const stopSidebarResize = sidebarResize.stopResize;
  useEffect(() => { stopSidebarResize(); }, [sidebarOpen, stopSidebarResize]);
  const [gumPanelType, setGumPanelType] = useState<SidePanelType>(null);
  const [showAuthPrompt, setShowAuthPrompt] = useState(false);
  const [isSharing, setIsSharing] = useState(false);
  const [isSharePanelOpen, setIsSharePanelOpen] = useState(false);
  const [isChatReady, setIsChatReady] = useState(false);
  const [avatarPaneWidth, setAvatarPaneWidth] = useState(AVATAR_PANE_DEFAULT_WIDTH);
  const avatarResizeStateRef = useRef<{
    startX: number;
    startWidth: number;
  } | null>(null);
  const fetchFeatures = useFeatureStore((state) => state.fetchFeatures);
  const user = useAuthStore((state) => state.user);
  const isAuthReady = useAuthStore((state) => state.isInitialized);
  const historyUserId = user?.id ?? null;
  const handleShareUnavailable = useCallback(() => {
    antMessageApi.warning(t('shareUnavailable'));
  }, [antMessageApi, t]);
  // Joining a participate link opens the conversation like one of the user's own.
  const handleJoinedCollaboration = useCallback(async (conversationId: string) => {
    if (!historyUserId) return;
    try {
      await useConversationStore.getState().loadConversations(historyUserId);
      await switchConversation(conversationId);
    } catch (error) {
      logger.warn('collab_open_after_join_failed', {
        component: 'ChatContainer',
        reason: error instanceof Error ? error.name : 'unknown',
      });
    }
  }, [historyUserId]);
  const handleCollaborationAccessEnded = useCallback(() => {
    antMessageApi.warning(t('collabNoAccess'));
  }, [antMessageApi, t]);
  // `/?share=<token>` shows a view-only share read-only inside this workspace.
  const { sharedView, exitSharedView, isOpeningShare } = useSharedConversationView(
    user, isAuthReady, handleShareUnavailable, handleJoinedCollaboration, openingShare,
  );
  const previousHistoryUserIdRef = useRef(historyUserId);
  const failedMessageSyncCount = useLiveQuery(
    () => user
      ? db.messageSyncQueue.where('userId').equals(user.id)
          .filter((row) => Boolean(row.lastError)).count()
      : Promise.resolve(0),
    [user?.id],
    0,
  );
  const isAuthInitialized = useAuthStore((state) => state.isInitialized);
  const validateSession = useAuthStore((state) => state.validateSession);
  const addNoteFromMessage = useNotesStore((state) => state.addNoteFromMessage);
  const loadNotes = useNotesStore((state) => state.loadNotes);

  useEffect(() => {
    if (failedMessageSyncCount > 0) {
      antMessageApi.open({
        type: 'warning',
        key: 'history-sync-pending',
        content: t('historySyncPending'),
        duration: 0,
      });
    } else {
      antMessageApi.destroy('history-sync-pending');
    }
    return () => antMessageApi.destroy('history-sync-pending');
  }, [antMessageApi, failedMessageSyncCount, t]);

  // Get state from stores
  const isStreaming = useChatStore((state) => state.isStreaming);
  const imageGenerationRequests = useChatStore((state) => state.imageGenerationRequests);
  const error = useChatStore((state) => state.error);
  const setError = useChatStore((state) => state.setError);
  const messages = useChatStore(chatSelectors.displayMessages);
  const openLiveTutor = useLiveTutorStore((state) => state.open);
  const isLiveTutorOpen = useLiveTutorStore((state) => state.isOpen);
  const isLiveTutorMuted = useLiveTutorStore((state) => state.isMuted);
  const isLiveTutorAvatarEnabled = useLiveTutorStore((state) => state.avatarEnabled);
  const setLiveTutorMuted = useLiveTutorStore((state) => state.setMuted);
  const setLiveTutorAvatarEnabled = useLiveTutorStore((state) => state.setAvatarEnabled);
  const requestCloseLiveTutor = useLiveTutorStore((state) => state.requestClose);
  const isEmpty = messages.length === 0;
  const isEmptyLiveTutor = isLiveTutorOpen && isEmpty;
  const useAvatarSplitLayout = isLiveTutorOpen && isLiveTutorAvatarEnabled && !gumPanelType;
  const hideLiveTutorMessages = isEmptyLiveTutor && !useAvatarSplitLayout;

  const activeConversation = useConversationStore((state) =>
    conversationSelectors.activeConversation(state)
  );
  const activeConversationId = useConversationStore(
    (state) => state.activeConversationId
  );
  // Topic Finder (選題): the open conversation's kind, or the visible workspace on the empty home.
  const isTopicFinder = useConversationStore(
    (state) => resolveConversationKind(state, state.activeConversationId) === 'research_coach'
  );
  // Topic card: server-side per signed-in conversation; a side pane on desktop, a drawer on mobile.
  const [isTopicCardPaneOpen, setIsTopicCardPaneOpen] = useState(true);
  const [isTopicCardDrawerOpen, setIsTopicCardDrawerOpen] = useState(false);
  const activeImageRequest = Object.values(imageGenerationRequests ?? {}).find((request) => (
    request.userId === user?.id && request.conversationId === activeConversationId
  ));
  const isGeneratingImage = Boolean(activeImageRequest);
  const isMessageHandoffLoading = useConversationStore((state) => state.isMessageHandoffLoading);
  // While a share link resolves the screen stays quiet instead of showing a new chat.
  // (A store flag is not enough: account initialization resets conversation state.)
  const shouldShowEmptyChat = isEmpty && !isMessageHandoffLoading && !isGeneratingImage && !isOpeningShare;
  const landingPromptSent = useRef(false);
  const branchPending = useRef(false);
  const branchOrigin = activeConversation?.branchOrigin;
  const conversations = useConversationStore((state) => state.conversations);
  const branchSource = conversations.find((conversation) =>
    conversation.id === branchOrigin?.conversationId && conversation.userId === user?.id);
  const childBranches = conversationBranchesEnabled && activeConversationId
    ? conversations.filter((conversation) =>
      conversation.userId === user?.id && conversation.branchOrigin?.conversationId === activeConversationId)
    : [];

  const topicCard = useTopicCard(activeConversationId, isTopicFinder && Boolean(user) && !isEmpty);
  const showTopicCard = isTopicFinder && Boolean(user) && !isEmpty && !gumPanelType && !useAvatarSplitLayout;
  const showTopicCardPane = showTopicCard && !isMobile && isTopicCardPaneOpen;

  // Recommended learning action: Chat conversations only, never Topic Finder or a shared copy.
  const nextStepFlag = useFeatureStore((state) => state.nextStepSuggestion);
  const nextStepEnabled = nextStepFlag && Boolean(user) && !isTopicFinder && !isEmpty
    && Boolean(activeConversationId) && !sharedView && !isOpeningShare;
  const { action: nextStepAction, recordAdopted: recordNextStepAdopted } = useNextStep(activeConversationId, nextStepEnabled);

  const toggleLiveTutorMute = useCallback(() => {
    setLiveTutorMuted(!useLiveTutorStore.getState().isMuted);
  }, [setLiveTutorMuted]);

  const toggleLiveTutorAvatar = useCallback(() => {
    setLiveTutorAvatarEnabled(!useLiveTutorStore.getState().avatarEnabled);
  }, [setLiveTutorAvatarEnabled]);

  useEffect(() => {
    void fetchFeatures();
  }, [fetchFeatures]);

  useEffect(() => {
    const viewport = window.visualViewport;
    const root = document.documentElement;
    let animationFrameId: number | null = null;

    const updateViewportHeight = () => {
      if (animationFrameId !== null) {
        window.cancelAnimationFrame(animationFrameId);
      }

      animationFrameId = window.requestAnimationFrame(() => {
        const viewportHeight = viewport?.height ?? window.innerHeight;
        const viewportTop = viewport?.offsetTop ?? 0;
        root.style.setProperty(
          '--areqa-visual-viewport-height',
          `${Math.round(viewportHeight)}px`,
        );
        root.style.setProperty(
          '--areqa-visual-viewport-top',
          `${Math.round(viewportTop)}px`,
        );
        animationFrameId = null;
      });
    };

    updateViewportHeight();
    viewport?.addEventListener('resize', updateViewportHeight);
    viewport?.addEventListener('scroll', updateViewportHeight);
    window.addEventListener('resize', updateViewportHeight);
    window.addEventListener('orientationchange', updateViewportHeight);
    window.addEventListener('focus', updateViewportHeight);
    window.addEventListener('pageshow', updateViewportHeight);
    document.addEventListener('visibilitychange', updateViewportHeight);

    return () => {
      if (animationFrameId !== null) {
        window.cancelAnimationFrame(animationFrameId);
      }
      viewport?.removeEventListener('resize', updateViewportHeight);
      viewport?.removeEventListener('scroll', updateViewportHeight);
      window.removeEventListener('resize', updateViewportHeight);
      window.removeEventListener('orientationchange', updateViewportHeight);
      window.removeEventListener('focus', updateViewportHeight);
      window.removeEventListener('pageshow', updateViewportHeight);
      document.removeEventListener('visibilitychange', updateViewportHeight);
      root.style.removeProperty('--areqa-visual-viewport-height');
      root.style.removeProperty('--areqa-visual-viewport-top');
    };
  }, []);

  // Resolve authentication before loading any user-owned history.
  useEffect(() => {
    void initializeAuth();
  }, []);

  useEffect(() => {
    const validateWhenVisible = () => {
      if (document.visibilityState === 'visible') void validateSession();
    };

    document.addEventListener('visibilitychange', validateWhenVisible);
    window.addEventListener('focus', validateWhenVisible);

    return () => {
      document.removeEventListener('visibilitychange', validateWhenVisible);
      window.removeEventListener('focus', validateWhenVisible);
    };
  }, [validateSession]);

  useEffect(() => {
    if (!isAuthInitialized) return;

    let cancelled = false;
    setIsChatReady(false);

    const accountChanged = previousHistoryUserIdRef.current !== historyUserId;
    previousHistoryUserIdRef.current = historyUserId;
    if (accountChanged && historyUserId) {
      // Never retain the previous account's visible history during a refresh.
      useConversationStore.getState().clearState();
      useChatStore.getState().clearMessages();
      useChatStore.getState().resetStreamingState();
      useNotesStore.setState({ notes: [], loading: false, error: null });
    }
    logger.info('chat_history_initialization_started', {
      component: 'ChatContainer',
      reason: accountChanged ? 'account_changed' : 'auth_ready',
      authenticated: Boolean(historyUserId),
    });

    const loadAuthenticatedHistory = async () => {
      if (!historyUserId) {
        useConversationStore.getState().clearState();
        useChatStore.getState().clearMessages();
        useChatStore.getState().resetStreamingState();
        useNotesStore.setState({ notes: [], loading: false, error: null });
        if (typeof indexedDB !== 'undefined') {
          try {
            await databaseService.conversation.clearGuestData();
            await databaseService.note.clearGuestData();
          } catch (error) {
            console.error('Failed to clear legacy guest history:', error);
          }
        }
        if (!cancelled) setIsChatReady(true);
        return;
      }

      try {
        setShowAuthPrompt(false);
        if (useProjectStore.getState().loadedUserId !== historyUserId) useProjectStore.getState().reset();
        const localLoadStartedAt = performance.now();
        await initializeChatService(historyUserId);
        if (cancelled) return;
        await loadNotes(historyUserId);
        if (cancelled) return;
        // Projects paint from the local cache and merge the cloud in the background.
        void useProjectStore.getState().load(historyUserId);
        logger.info('chat_history_local_cache_loaded', {
          component: 'ChatContainer',
          durationMs: Math.round(performance.now() - localLoadStartedAt),
          source: 'dexie',
        });
        if (!cancelled) setIsChatReady(true);

        const cloudSyncStartedAt = performance.now();
        void syncService.pullFromCloud(historyUserId)
          .then(async () => {
            if (cancelled) return;
            await initializeChatService(historyUserId);
            if (cancelled) return;
            await loadNotes(historyUserId);
            if (cancelled) return;
            logger.info('chat_history_cloud_sync_finished', {
              component: 'ChatContainer',
              durationMs: Math.round(performance.now() - cloudSyncStartedAt),
              refreshedConversationStore: true,
              refreshedNotesStore: true,
            });
          })
          .catch((syncError) => {
            logger.error(
              'chat_history_cloud_sync_unhandled_error',
              syncError instanceof Error ? syncError : new Error(String(syncError)),
              { component: 'ChatContainer' },
            );
          });
      } catch (error) {
        console.error('Failed to initialize authenticated history:', error);
      } finally {
        if (!cancelled) setIsChatReady(true);
      }
    };

    void loadAuthenticatedHistory();

    return () => {
      cancelled = true;
    };
  }, [isAuthInitialized, loadNotes, historyUserId]);

  // Load messages when conversation changes
  useEffect(() => {
    if (!activeConversationId) {
      // Clear messages when no conversation is active
      useChatStore.getState().clearMessages();
      useChatStore.getState().resetStreamingState();
    }
    useChatStore.getState().setQuotedText(null);
    // Note: We don't call loadMessages(activeConversationId) here because
    // it's already handled by switchConversation() and sendMessage()
    // calls. Calling it here causes a race condition that clears
    // the streaming state for new conversations.
  }, [activeConversationId]);

  // Handle sending message with improved error handling
  const handleSend = useCallback(
    async function retryableSend(content: string, attachments: File[] = [], options: { createImage?: boolean } = {}) {
      try {
        if (options.createImage) {
          if (!user) {
            setShowAuthPrompt(true);
            return { completed: false };
          }
          return await generateConversationImage(content, activeConversationId || undefined, language, true, { attachments });
        }
        const voiceMessage = useLiveTutorStore.getState().isOpen;
        const result = voiceMessage
          ? await (useLiveTutorStore.getState().sendVoiceMessage?.(content, attachments)
            ?? Promise.reject(new Error('Voice message is not ready')))
          : await sendMessage(content, activeConversationId || undefined, attachments);
        if (voiceMessage && attachments.length > 0 && result.completed) antMessageApi.success('附件已可供語音使用');
        if (result?.completed) {
          const { data: { session } } = await supabase.auth.getSession();
          if (!session) setShowAuthPrompt(true);
        }
        return result;
      } catch (err) {
        logger.warn('message_send_failed', { reason: err instanceof Error ? err.name : 'UnknownError' });

        // Get user-friendly error message
        const { message: errorMsg, isRetryable } = getErrorMessage(err);

        // Show appropriate notification
        if (isRetryable) {
          antMessageApi.error({
            content: (
              <span>
                {errorMsg}
                <button
                  onClick={() => {
                    antMessageApi.destroy('send-error');
                    void retryableSend(content, attachments, options).catch(() => undefined); // Retry with the same request
                  }}
                  style={{
                    marginLeft: '12px',
                    padding: '2px 8px',
                    background: 'transparent',
                    border: '1px solid currentColor',
                    borderRadius: '4px',
                    cursor: 'pointer',
                    fontSize: '12px',
                  }}
                >
                  {t('retry')}
                </button>
              </span>
            ),
            duration: 8,
            key: 'send-error',
          });
        } else {
          antMessageApi.error({
            content: errorMsg,
            duration: 5,
            key: 'send-error',
          });
        }

        throw err;
      }
    },
    [activeConversationId, antMessageApi, language, t, user]
  );

  // A prompt supplied by the landing page starts a new chat automatically.
  // Remove it from the address bar first so refreshing the page never resends it.
  useEffect(() => {
    if (!isChatReady || landingPromptSent.current) return;

    const url = new URL(window.location.href);
    const prompt = url.searchParams.get('prompt')?.trim();
    if (!prompt) return;

    landingPromptSent.current = true;
    url.searchParams.delete('prompt');
    window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);

    void handleSend(prompt).catch(() => undefined);
  }, [handleSend, isChatReady]);

  // New accounts (no conversations yet) get the guided tour once. Existing
  // learners who never took it are offered a short tour of only the features
  // they have not used. Outcomes live on the account, so nothing repeats.
  const onboardingCheckedFor = useRef<string | null>(null);
  // First visit to Topic Finder: a short tour of how to use it (once per account).
  const workspace = useConversationStore((state) => state.workspace);
  const topicTourCheckedFor = useRef<string | null>(null);
  // Re-check when another tour ends: it may have been open when the learner entered Topic Finder.
  const isAnyTourActive = useOnboardingStore((state) => state.active);
  useEffect(() => {
    if (workspace !== 'research_coach' || !isChatReady || !user || sharedView || isLiveTutorOpen) return;
    if (topicTourCheckedFor.current === user.id || isAnyTourActive) return;
    // The app's first-run tour (accounts with no conversations yet) goes first; starting
    // both would let it replace this one. This effect re-runs when that tour ends.
    if (conversations.length === 0 && !hasSeenOnboarding(user)) return;
    topicTourCheckedFor.current = user.id;
    if (!hasSeenTopicFinderTour(user)) useOnboardingStore.getState().start('topicFinder');
  }, [conversations.length, isAnyTourActive, isChatReady, isLiveTutorOpen, sharedView, user, workspace]);

  const featureOfferTimer = useRef<number | null>(null);
  // Cancel a pending offer only on unmount: re-runs caused by a growing
  // conversation list must not drop an offer that was already scheduled.
  useEffect(() => () => {
    if (featureOfferTimer.current !== null) window.clearTimeout(featureOfferTimer.current);
  }, []);
  useEffect(() => {
    if (!isChatReady || !user || sharedView || isLiveTutorOpen) return undefined;
    if (onboardingCheckedFor.current === user.id) return undefined;
    onboardingCheckedFor.current = user.id;
    if (conversations.length === 0) {
      if (!hasSeenOnboarding(user)) useOnboardingStore.getState().start();
      return undefined;
    }
    if (hasSeenOnboarding(user) || hasSeenFeatureTour(user)) return undefined;

    // Wait until the workspace settles so the offer does not compete with loading.
    featureOfferTimer.current = window.setTimeout(() => {
      featureOfferTimer.current = null;
      void detectUnusedFeatureSteps(user.id).then((unused) => {
        if (unused.length === 0 || useOnboardingStore.getState().active) return;
        const key = 'areqa-feature-tour-offer';
        let answered = false;
        const answer = (accept: boolean) => {
          answered = true;
          notification.destroy(key);
          if (accept) useOnboardingStore.getState().start('features', unused);
          else recordOnboardingOutcome('features', 'skipped', user);
        };
        notification.open({
          key,
          title: t('onboardingFeaturesOfferTitle'),
          description: t('onboardingFeaturesOfferBody'),
          placement: 'bottomRight',
          duration: false,
          actions: (
            <Space>
              <Button size="small" onClick={() => answer(false)}>{t('onboardingFeaturesOfferDismiss')}</Button>
              <Button type="primary" size="small" onClick={() => answer(true)}>{t('onboardingFeaturesOfferAccept')}</Button>
            </Space>
          ),
          onClose: () => {
            if (!answered) recordOnboardingOutcome('features', 'skipped', user);
          },
        });
      }).catch(() => undefined);
    }, 4000);
    return undefined;
  }, [conversations.length, isChatReady, isLiveTutorOpen, notification, sharedView, t, user]);

  // Handle conversation selection
  const handleConversationSelect = useCallback(() => {
    useProjectStore.getState().setDraftProjectId(null);
    exitSharedView();
    closeSidebar();
    setGumPanelType(null); // Return to chat view
  }, [closeSidebar, exitSharedView]);

  // Handle new conversation
  const handleNewConversation = useCallback(() => {
    useProjectStore.getState().setDraftProjectId(null);
    exitSharedView();
    // Just clear UI state and deselect active conversation
    useConversationStore.getState().clearActiveConversation();
    useChatStore.getState().clearMessages();
    useChatStore.getState().resetStreamingState();
    closeSidebar();
    setGumPanelType(null); // Return to chat view
  }, [closeSidebar, exitSharedView]);

  const projectView = useProjectStore((state) => state.view);

  // Projects are a signed-in feature; signing out drops the cached list.
  useEffect(() => {
    if (!historyUserId) useProjectStore.getState().reset();
  }, [historyUserId]);

  // The Projects page replaces the conversation view, so leave the active
  // conversation first: a send from a project page must start a new chat.
  const openSidePanel = useCallback((type: Exclude<SidePanelType, null>) => {
    const currentView = useProjectStore.getState().view;
    // Only an open project page may hand its project to the next new chat.
    useProjectStore.getState().setDraftProjectId(
      type === 'projects' && currentView.kind === 'project' ? currentView.projectId : null,
    );
    if (type === 'projects') {
      exitSharedView();
      useConversationStore.getState().clearActiveConversation();
      useChatStore.getState().clearMessages();
      useChatStore.getState().resetStreamingState();
    }
    setGumPanelType(type);
    closeSidebar(); // Close sidebar on mobile when opening panel
  }, [closeSidebar, exitSharedView]);

  const handleStartProjectChat = useCallback<React.ComponentProps<typeof ProjectsPanel>['onStartChat']>(
    (content, attachments = [], options = {}) => {
      // The draft project set by the project page is consumed when the conversation is created.
      logger.info('project_chat_started', {
        component: 'ChatContainer', projectId: useProjectStore.getState().draftProjectId,
      });
      setGumPanelType(null);
      return handleSend(content, attachments, options);
    },
    [handleSend],
  );

  const resizeAvatarPane = useCallback((event: PointerEvent) => {
    const resizeState = avatarResizeStateRef.current;
    if (!resizeState) return;

    const availableWidth = Math.max(window.innerWidth - (!isMobile && sidebarOpen ? sidebarWidth : 0), 0);
    const minAvatarWidth = AVATAR_PANE_MIN_WIDTH;
    const maxAvatarWidth = Math.max(
      minAvatarWidth,
      Math.min(AVATAR_PANE_MAX_WIDTH, availableWidth - RESPONSE_PANE_MIN_WIDTH),
    );
    const nextWidth = resizeState.startWidth + resizeState.startX - event.clientX;
    setAvatarPaneWidth(Math.min(Math.max(nextWidth, minAvatarWidth), maxAvatarWidth));
  }, [isMobile, sidebarOpen, sidebarWidth]);

  const stopAvatarPaneResize = useCallback(() => {
    avatarResizeStateRef.current = null;
    document.body.style.removeProperty('cursor');
    document.body.style.removeProperty('user-select');
    window.removeEventListener('pointermove', resizeAvatarPane);
    window.removeEventListener('pointerup', stopAvatarPaneResize);
    window.removeEventListener('pointercancel', stopAvatarPaneResize);
  }, [resizeAvatarPane]);

  const startAvatarPaneResize = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    avatarResizeStateRef.current = {
      startX: event.clientX,
      startWidth: avatarPaneWidth,
    };
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    window.addEventListener('pointermove', resizeAvatarPane);
    window.addEventListener('pointerup', stopAvatarPaneResize);
    window.addEventListener('pointercancel', stopAvatarPaneResize);
  }, [avatarPaneWidth, resizeAvatarPane, stopAvatarPaneResize]);

  const handleAvatarResizeKeyDown = useCallback((event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    setAvatarPaneWidth((currentWidth) => {
      const delta = event.key === 'ArrowLeft' ? 24 : -24;
      return Math.min(Math.max(currentWidth + delta, AVATAR_PANE_MIN_WIDTH), AVATAR_PANE_MAX_WIDTH);
    });
  }, []);

  useEffect(() => stopAvatarPaneResize, [stopAvatarPaneResize]);

  // Dismiss error
  const dismissError = useCallback(() => {
    setError(null);
  }, [setError]);

  const dismissAuthPrompt = useCallback(() => {
    setShowAuthPrompt(false);
  }, []);

  // Image cancellation must not interrupt the independently owned voice/text stream.
  const handleStop = useCallback(async () => {
    if (cancelConversationImage(activeConversationId) || isGeneratingImage) return;
    await cancelCurrentStream({ stoppedByUser: true });
  }, [activeConversationId, isGeneratingImage]);

  const handleBranch = useCallback(async (messageId: string) => {
    if (!activeConversationId || !activeConversation || !user || branchPending.current) return;
    const anchor = useChatStore.getState().messages.find((entry) =>
      entry.id === messageId && entry.conversationId === activeConversationId);
    if (!anchor || anchor.isStreaming) return;
    branchPending.current = true;
    try {
      const branch = await databaseService.conversation.branch(activeConversationId, messageId,
        generateUUID(), `${t('conversationBranchTitle')} · ${activeConversation.title}`);
      if (useAuthStore.getState().user?.id !== user.id) return;
      useConversationStore.setState((state) => ({
        conversations: [branch, ...state.conversations.filter((entry) => entry.id !== branch.id)],
      }));
      useOnboardingStore.getState().notify('branch_created', { conversationId: branch.id });
    } catch {
      antMessageApi.error(t('conversationBranchFailed'));
    } finally {
      branchPending.current = false;
    }
  }, [activeConversation, activeConversationId, antMessageApi, t, user]);

  // Topic Finder divergence: explore one candidate in its own branch; the main card stays as it is.
  const handleExploreCandidate = useCallback(async (candidate: string) => {
    if (!activeConversationId || !user || branchPending.current) return;
    branchPending.current = true;
    try {
      await exploreCandidateInBranch({
        sourceConversationId: activeConversationId,
        title: `${t('topicCardBranchTitle')} · ${candidate}`,
        firstMessage: t('topicCardExploreMessage', { topic: candidate }),
      });
    } catch (error) {
      if (error instanceof TopicBranchUnavailableError) antMessageApi.info(t('topicCardBranchFailed'));
      else antMessageApi.error(t('topicCardBranchFailed'));
    } finally {
      branchPending.current = false;
    }
  }, [activeConversationId, antMessageApi, t, user]);

  // Handle regenerate message
  const handleRegenerate = useCallback(async (messageId: string) => {
    try {
      await regenerateMessage(messageId);
    } catch (err) {
      console.error('Failed to regenerate message:', err);
      antMessageApi.error('重新生成失敗，請稍後再試');
    }
  }, [antMessageApi]);

  // Handle edit message
  const handleEdit = useCallback(async (messageId: string, newContent: string) => {
    const targetMessage = useChatStore.getState().messages.find((message) => message.id === messageId);
    try {
      if (targetMessage?.role === 'assistant') {
        await editAssistantMessage(messageId, newContent);
      } else {
        await editUserMessage(messageId, newContent);
      }
    } catch (err) {
      console.error('Failed to edit message:', err);
      const imageCode = err instanceof Error ? err.message.match(/IMAGE_[A-Z0-9_]+/)?.[0] : undefined;
      antMessageApi.error(imageCode ? `產圖失敗（${imageCode}）` : '編輯訊息失敗，請稍後再試');
      throw err;
    }
  }, [antMessageApi]);

  const handleDeleteLatestTurn = useCallback((assistantMessageId: string) => {
    modal.confirm({
      title: t('deleteLatestConversationTurnConfirm'),
      content: t('deleteLatestConversationTurnConfirmDetail'),
      okText: t('delete'),
      cancelText: t('cancel'),
      okButtonProps: { danger: true },
      // Enter must not delete by accident.
      autoFocusButton: 'cancel',
      onOk: async () => {
        try {
          await deleteLatestConversationTurn(assistantMessageId);
          antMessageApi.success(t('deleteLatestConversationTurnSuccess'));
        } catch (err) {
          console.error('Failed to delete latest conversation turn:', err);
          antMessageApi.error(t('deleteLatestConversationTurnFailed'));
        }
      },
    });
  }, [antMessageApi, modal, t]);

  const handleAddNote = useCallback(async (messageId: string) => {
    const sourceMessage = useChatStore.getState().messages.find((message) => message.id === messageId);
    if (!sourceMessage || sourceMessage.role !== 'assistant') {
      antMessageApi.error(t('addNoteFailed'));
      return;
    }

    try {
      await addNoteFromMessage(sourceMessage, activeConversation?.title ?? null);
      antMessageApi.success(t('addedToNotes'));
      useOnboardingStore.getState().notify('note_added');
    } catch (err) {
      console.error('Failed to add note:', err);
      antMessageApi.error(t('addNoteFailed'));
    }
  }, [activeConversation?.title, addNoteFromMessage, antMessageApi, t]);

  const handleSharePanelOpenChange = useCallback((open: boolean) => {
    if (!open) {
      setIsSharePanelOpen(false);
      return;
    }
    if (!user) {
      antMessageApi.warning(t('shareLoginRequired'));
      setShowAuthPrompt(true);
      return;
    }
    if (!activeConversation || messages.length === 0) {
      antMessageApi.warning(t('shareNoConversation'));
      return;
    }
    setIsSharePanelOpen(true);
  }, [activeConversation, antMessageApi, messages.length, t, user]);

  const shareAccess = useShareAccess(activeConversation?.id ?? null, isSharePanelOpen);
  const { markApplied: markShareAccessApplied } = shareAccess;
  useCollaborativeRefresh(activeConversation, historyUserId, handleCollaborationAccessEnded);

  // Copying creates or refreshes the link and moves its snapshot to "now".
  // `copy: false` only applies a new access level to an existing link.
  const handleShareConversation = useCallback(async (
    accessLevel: ShareAccessLevel = 'view',
    copy = true,
  ): Promise<boolean> => {
    if (!user || !activeConversation || messages.length === 0) return false;

    setIsSharing(true);
    try {
      const response = await authenticatedFetch(`/api/share/conversations/${activeConversation.id}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          accessLevel,
          conversation: activeConversation,
          messages,
        }),
      });

      const payload = await response.json().catch(() => null) as { token?: string; error?: string } | null;
      if (!response.ok || !payload?.token) {
        throw new Error(payload?.error || `Share API did not return a token (${response.status})`);
      }
      markShareAccessApplied(accessLevel);
      // The owner's open chat refreshes itself while participants can write.
      const collaboration = await markOwnerCollaboration(activeConversation.id, user.id, accessLevel === 'edit');
      useConversationStore.getState().updateConversation(activeConversation.id, { collaboration });
      if (!copy) {
        antMessageApi.success(t('shareAccessUpdated'));
        return true;
      }

      const shareUrl = `${window.location.origin}/share/${payload.token}`;
      try {
        await navigator.clipboard.writeText(shareUrl);
        antMessageApi.success(t('shareLinkCopied'));
      } catch (clipboardError) {
        console.warn('Created share link but could not copy it to clipboard:', clipboardError);
        antMessageApi.info({
          content: (
            <span>
              {t('shareLinkCreated')}
              <a href={shareUrl} target="_blank" rel="noopener noreferrer">
                {shareUrl}
              </a>
            </span>
          ),
          duration: 12,
        });
      }
      return true;
    } catch (error) {
      console.error('Failed to share conversation:', error);
      const reason = error instanceof Error ? error.message : '';
      antMessageApi.error(reason ? `${t('shareLinkFailed')} ${reason}` : t('shareLinkFailed'));
      return false;
    } finally {
      setIsSharing(false);
    }
  }, [activeConversation, antMessageApi, markShareAccessApplied, messages, t, user]);

  const handleShareAccessChange = useCallback((level: ShareAccessLevel) => {
    const previous = shareAccess.accessLevel;
    if (level === previous) return;
    shareAccess.setAccessLevel(level);
    // An existing link changes right away; a new one takes the choice on Copy link.
    if (!shareAccess.hasLink) return;
    void handleShareConversation(level, false).then((applied) => {
      if (!applied) shareAccess.setAccessLevel(previous);
    });
  }, [handleShareConversation, shareAccess]);

  // Shared chats name each asker in downloads instead of calling everyone "你".
  const exportOptions = useMemo(() => (activeConversation?.collaboration ? {
    userLabel: (message: DisplayMessage) => collaborativeAuthor(message, user, t('shareMemberUnnamed'), t('shareYou')).label,
  } : {}), [activeConversation?.collaboration, t, user]);

  const handleRemoveShareMember = useCallback((memberId: string) => {
    void shareAccess.removeMember(memberId).then((removed) => {
      if (!removed) antMessageApi.error(t('shareMemberRemoveFailed'));
    });
  }, [antMessageApi, shareAccess, t]);

  return (
    <div className={cx('areqa-chat-shell', styles.container, className)}>
      <OnboardingTour
        onAskExample={(question) => { void handleSend(question); }}
        notesOpen={gumPanelType === 'notes'}
        onOpenNotes={() => {
          setGumPanelType('notes');
          closeSidebar();
        }}
        onCloseNotes={() => setGumPanelType(null)}
        onOpenSidebar={openSidebar}
        onOpenConversation={(conversationId) => {
          void switchConversation(conversationId).then(handleConversationSelect);
        }}
      />
      {/* Sidebar Overlay (mobile) */}
      {mobileOpen && (
        <div className="areqa-chat-sidebar-overlay" onClick={closeSidebar} />
      )}

      {/* Sidebar */}
      <div
        id={sidebarId}
        aria-hidden={!sidebarOpen}
        inert={!sidebarOpen}
        className="areqa-chat-sidebar"
        data-mobile-open={mobileOpen}
        data-desktop-collapsed={desktopCollapsed}
        style={{ '--areqa-sidebar-width': `${sidebarWidth}px` } as React.CSSProperties}
      >
        <ConversationList
          onSelect={handleConversationSelect}
          onNew={handleNewConversation}
          externalSidebarToggle
          onSelectGumPanel={openSidePanel}
          projectsActive={gumPanelType === 'projects' && projectView.kind === 'list'}
          activeProjectId={gumPanelType === 'projects' && projectView.kind === 'project' ? projectView.projectId : null}
        />
        {sidebarOpen && (
          <div
            className="areqa-chat-sidebar-resize"
            role="separator"
            aria-label={t('resizeSidebar')}
            aria-orientation="vertical"
            aria-valuemin={sidebarResize.minWidth}
            aria-valuemax={sidebarResize.maxWidth}
            aria-valuenow={sidebarWidth}
            tabIndex={0}
            onPointerDown={sidebarResize.startResize}
            onKeyDown={sidebarResize.onKeyDown}
          />
        )}
      </div>

      {/* Keep navigation outside the clipped/composited chat content. */}
      <div
        className={cx('areqa-chat-sidebar-floating-action', styles.sidebarFloatingAction)}
      >
        <Tooltip
          title={t(sidebarOpen ? 'closeSidebar' : 'openSidebar')}
          placement="right"
          mouseEnterDelay={0.35}
        >
          <button
            className="areqa-chat-sidebar-toggle"
            onClick={toggleSidebar}
            aria-label={t(sidebarOpen ? 'closeSidebar' : 'openSidebar')}
            aria-expanded={sidebarOpen}
            aria-controls={sidebarId}
            data-desktop-collapsed={desktopCollapsed}
            data-mobile-open={mobileOpen}
            type="button"
          >
            <PanelLeftOpen size={17} data-sidebar-icon="open" aria-hidden="true" />
            <PanelLeftClose size={17} data-sidebar-icon="close" aria-hidden="true" />
          </button>
        </Tooltip>
      </div>

      {/* Main Content */}
      <div className={cx('areqa-chat-main', styles.main)}>
        {/* Workspace choice sits at the top of the empty home only; the main column (not the
            vertically centred content) anchors it so it stays near the top edge. */}
        {shouldShowEmptyChat && !gumPanelType && !sharedView && !isLiveTutorOpen && <HomeWorkspaceSwitch />}
        <LongConversationReminder
          userId={historyUserId}
          conversationId={activeConversationId}
          replyCount={messages.filter((message) => message.role === 'assistant' && !message.isStreaming).length}
          blocked={!isChatReady || isStreaming || isGeneratingImage || isMessageHandoffLoading || isLiveTutorOpen}
          canCreateBranch={conversationBranchesEnabled && Boolean(user)}
          onNewConversation={handleNewConversation}
        />

        {/* Error Banner */}
        {error && (
          <div className={styles.errorBanner}>
            <AlertCircle size={16} />
            <span>{error.message}</span>
            <X
              size={16}
              className={styles.errorDismiss}
              onClick={dismissError}
            />
          </div>
        )}

        {/* Content Area */}
        <div
          className={cx(
            'areqa-chat-content',
            shouldShowEmptyChat && !isLiveTutorOpen && !gumPanelType && !sharedView && 'areqa-chat-content-empty',
            isLiveTutorOpen && !gumPanelType && 'areqa-chat-content-live-tutor',
            useAvatarSplitLayout && 'areqa-chat-content-avatar-split',
            styles.content,
            shouldShowEmptyChat && !isLiveTutorOpen && !gumPanelType && !sharedView && styles.contentEmpty,
            isLiveTutorOpen && !gumPanelType && styles.contentLiveTutor,
            useAvatarSplitLayout && styles.contentAvatarSplit,
          )}
          style={useAvatarSplitLayout
            ? ({ '--areqa-avatar-pane-width': `${avatarPaneWidth}px` } as React.CSSProperties)
            : undefined}
        >
          {gumPanelType === 'notes' ? (
            <NotesPanel onClose={() => setGumPanelType(null)} />
          ) : gumPanelType === 'projects' ? (
            <ProjectsPanel
              onStartChat={handleStartProjectChat}
              composerDisabled={isStreaming || isGeneratingImage}
              onOpenConversation={(conversationId) => {
                void switchConversation(conversationId).then(handleConversationSelect);
              }}
              onOpenAccountMemory={() => setGumPanelType('memory')}
            />
          ) : gumPanelType === 'memory' ? (
            <GumPanel
              open={true}
              type={gumPanelType}
              onClose={() => setGumPanelType(null)}
            />
          ) : (
            <div className={cx(
              styles.liveTutorWorkspace,
              useAvatarSplitLayout && styles.liveTutorWorkspaceSplit,
              showTopicCardPane && !sharedView && styles.topicCardWorkspace,
            )}>
              <div className={cx('areqa-chat-response-pane', styles.responsePane, useAvatarSplitLayout && styles.responsePaneSplit)}>
                <div className={cx('areqa-chat-floating-actions', styles.floatingActions)}>
                  {!gumPanelType && !isEmpty && !sharedView && (
                    <>
                      {isTopicFinder && (user ? (
                        <button
                          type="button"
                          data-tour="topic-card"
                          className="areqa-topic-finder-badge"
                          title={t(isMobile || !isTopicCardPaneOpen ? 'topicCardOpen' : 'topicCardClose')}
                          aria-expanded={isMobile ? isTopicCardDrawerOpen : isTopicCardPaneOpen}
                          onClick={() => (isMobile
                            ? setIsTopicCardDrawerOpen((open) => !open)
                            : setIsTopicCardPaneOpen((open) => !open))}
                        >
                          <Telescope size={15} aria-hidden="true" />
                          <span>{t('workspaceTopicFinder')}</span>
                          {topicCard.state && <span className="areqa-topic-finder-badge-stage">· {topicCardStageLabel(t, topicCard.state.stage)}</span>}
                        </button>
                      ) : (
                        <span className="areqa-topic-finder-badge" title={t('workspaceTopicFinderTooltip')}>
                          <Telescope size={15} aria-hidden="true" />
                          <span>{t('workspaceTopicFinder')}</span>
                        </span>
                      ))}
                      {/* Participants cannot re-share someone else's conversation. */}
                      {!isMemberConversation(activeConversation) && (
                      <Popover
                        open={isSharePanelOpen}
                        onOpenChange={handleSharePanelOpenChange}
                        trigger="click"
                        placement="bottomRight"
                        // Line up with the right edge of the download button (36px + 8px gap); aligned
                        // to the share button, the panel runs off the left edge on phones.
                        align={{ offset: [44, 4] }}
                        arrow={false}
                        destroyOnHidden
                        content={user ? (
                          <SharePanel
                            user={user}
                            isCopying={isSharing}
                            onCopyLink={() => { void handleShareConversation(shareAccess.accessLevel); }}
                            onClose={() => setIsSharePanelOpen(false)}
                            accessLevel={shareAccess.accessLevel}
                            onAccessLevelChange={handleShareAccessChange}
                            members={shareAccess.members}
                            onRemoveMember={handleRemoveShareMember}
                          />
                        ) : null}
                      >
                        <button
                          className={cx(styles.shareButton)}
                          aria-haspopup="dialog"
                          aria-expanded={isSharePanelOpen}
                          type="button"
                        >
                          <Share2 size={17} aria-hidden="true" />
                          <span>{t('shareConversation')}</span>
                        </button>
                      </Popover>
                      )}
                      <Dropdown
                        menu={{
                          className: styles.exportMenu,
                          items: [{
                            type: 'group',
                            label: t('downloadConversation'),
                            children: [
                              { key: 'md', name: 'Markdown', Icon: FileCode },
                              { key: 'pdf', name: 'PDF', Icon: FileType },
                              { key: 'docx', name: 'Word', Icon: FileText },
                            ].map(({ key, name, Icon }) => ({
                              key,
                              label: (
                                <span className={styles.exportFormat}>
                                  <span className={styles.exportFormatIcon}>
                                    <Icon size={16} aria-hidden="true" />
                                  </span>
                                  <span>{name}</span>
                                  <span className={styles.exportExtension}>.{key}</span>
                                </span>
                              ),
                            })),
                          }],
                          onClick: async (info) => {
                            try {
                              if (info.key === 'md') {
                                exportToMarkdown(messages, exportOptions);
                              } else if (info.key === 'pdf') {
                                const hide = antMessageApi.loading(t('exportPdfLoading'), 0);
                                await exportToPdf();
                                hide();
                              } else if (info.key === 'docx') {
                                const hide = antMessageApi.loading(t('exportDocxLoading'), 0);
                                await exportToDocx(messages, exportOptions);
                                hide();
                              }
                              antMessageApi.success(t('exportSuccess'));
                            } catch (err) {
                              antMessageApi.error(t('exportFailed'));
                              console.error('Export failed:', err);
                            }
                          }
                        }}
                        trigger={['click']}
                        placement="bottomRight"
                      >
                        <button
                          className={cx(styles.iconActionButton, styles.exportButton)}
                          aria-label={t('downloadConversation')}
                          aria-haspopup="menu"
                          title={t('downloadConversation')}
                          type="button"
                        >
                          <Download size={17} aria-hidden="true" />
                        </button>
                      </Dropdown>
                    </>
                  )}
                </div>

                {/* Message List */}
                <div
                  id="export-chat-container"
                  className={cx(
                    'areqa-chat-message-area',
                    isLiveTutorOpen && 'areqa-chat-message-area-live-tutor',
                    styles.messageArea,
                    isLiveTutorOpen && styles.messageAreaLiveTutor,
                    hideLiveTutorMessages && !isGeneratingImage && styles.messageAreaLiveTutorEmpty,
                    isTopicFinder && !isEmpty && !sharedView && styles.messageAreaTopicFinder,
                  )}
                >
                  {isOpeningShare ? (
                    <div aria-busy="true" className="areqa-message-list" data-testid="share-opening" />
                  ) : sharedView ? (
                    <SharedMessages conversation={sharedView.conversation} />
                  ) : activeImageRequest && !activeImageRequest.assistantMessageId ? (
                    <ImageGenerationLoading caption={language === 'en' ? 'Preparing image…' : language === 'zh-CN' ? '正在准备图片…' : '正在準備圖片…'} />
                  ) : !isEmptyLiveTutor && (
                    <MessageList
                      liveVoice={isLiveTutorOpen}
                      onRegenerate={handleRegenerate}
                      onBranch={conversationBranchesEnabled && user && !isMessageHandoffLoading ? handleBranch : undefined}
                      branchBoundary={conversationBranchesEnabled && branchOrigin?.copiedMessageId ? {
                        messageId: branchOrigin.copiedMessageId,
                        label: t('conversationBranchFrom'),
                        title: branchSource?.title ?? branchOrigin.title,
                        onOpen: branchSource ? () => {
                          requestSourceMessageFocus(branchSource.id, branchOrigin.messageId);
                          void switchConversation(branchSource.id);
                        } : undefined,
                      } : undefined}
                      childBranches={childBranches.map((branch) => ({
                        id: branch.id,
                        label: t('conversationBranchTo'),
                        title: branch.title,
                        onOpen: () => { void switchConversation(branch.id); },
                      }))}
                      onEdit={handleEdit}
                      onDeleteLatestTurn={handleDeleteLatestTurn}
                      onAddNote={handleAddNote}
                      onSelectSuggestion={handleSend}
                      nextStepAction={nextStepAction}
                      onNextStepAdopted={recordNextStepAdopted}
                    />
                  )}
                </div>

                {!useAvatarSplitLayout && !sharedView && (
                  <LiveTutorPanel activeConversationId={activeConversationId} hasMessages={!isEmpty} />
                )}

                {/* A shared copy is read-only: no composer, and a notice says so. The
                    owner gets a way back; a participate link only lands here when
                    joining failed, which the notice explains. */}
                {isOpeningShare ? null : sharedView ? (sharedView.isOwner ? (
                  <SharedOwnerBar
                    onOpenOriginal={sharedView.conversationId ? () => {
                      const originalId = sharedView.conversationId!;
                      exitSharedView();
                      void switchConversation(originalId);
                    } : undefined}
                  />
                ) : (
                  <SharedOwnerBar
                    notice={t(sharedView.conversation.accessLevel === 'edit' ? 'collabJoinFailed' : 'shareReadOnlyViewerNotice')}
                  />
                )) : (
                <div className={cx('areqa-chat-input-area', styles.inputArea)}>
                  <ChatInput
                    key={activeConversationId ?? 'new'}
                    onSend={handleSend}
                    disabled={(isStreaming && !isLiveTutorOpen) || isGeneratingImage}
                    placeholder={
                      isStreaming
                        ? t('thinkingPlaceholder')
                        : t(isEmpty ? (isTopicFinder ? 'topicFinderPlaceholder' : 'askPlaceholder') : 'replyPlaceholder')
                    }
                    isStreaming={isStreaming}
                    isGeneratingImage={isGeneratingImage}
                    onStop={handleStop}
                    // Live voice is out of Topic Finder's scope; it stays a Chat feature.
                    onOpenLiveTutor={isTopicFinder ? undefined : openLiveTutor}
                    topicFinder={isTopicFinder}
                    isLiveVoiceActive={isLiveTutorOpen}
                    isLiveVoiceMuted={isLiveTutorMuted}
                    isLiveVoiceAvatarEnabled={isLiveTutorAvatarEnabled}
                    onToggleLiveVoiceMute={toggleLiveTutorMute}
                    onToggleLiveVoiceAvatar={toggleLiveTutorAvatar}
                    onCloseLiveVoice={requestCloseLiveTutor}
                  />
                </div>
                )}
              </div>

              {showTopicCardPane && !sharedView && (
                <aside className="areqa-topic-card-pane" data-tour="topic-card">
                  <TopicCardPanel
                    topicCard={topicCard}
                    onClose={() => setIsTopicCardPaneOpen(false)}
                    onExploreCandidate={conversationBranchesEnabled ? handleExploreCandidate : undefined}
                  />
                </aside>
              )}

              {useAvatarSplitLayout && (
                <>
                  <div
                    className={styles.avatarResizeHandle}
                    role="separator"
                    aria-orientation="vertical"
                    aria-label="Resize avatar panel"
                    aria-valuemin={AVATAR_PANE_MIN_WIDTH}
                    aria-valuemax={AVATAR_PANE_MAX_WIDTH}
                    aria-valuenow={Math.round(avatarPaneWidth)}
                    tabIndex={0}
                    onPointerDown={startAvatarPaneResize}
                    onKeyDown={handleAvatarResizeKeyDown}
                  />
                  <aside className={styles.avatarPane} aria-label="Live Tutor avatar">
                    <LiveTutorPanel
                      activeConversationId={activeConversationId}
                      hasMessages={!isEmpty}
                      layout="side-pane"
                    />
                  </aside>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      <Drawer
        open={showTopicCard && !sharedView && isMobile && isTopicCardDrawerOpen}
        onClose={() => setIsTopicCardDrawerOpen(false)}
        placement="right"
        width="min(88vw, 360px)"
        closable={false}
        destroyOnHidden
        styles={{ body: { padding: 0 } }}
      >
        <TopicCardPanel
          topicCard={topicCard}
          onClose={() => setIsTopicCardDrawerOpen(false)}
          onExploreCandidate={conversationBranchesEnabled ? (candidate) => {
            setIsTopicCardDrawerOpen(false);
            void handleExploreCandidate(candidate);
          } : undefined}
        />
      </Drawer>

      {/* Text Selection Toolbar */}
      <TextSelectionToolbar />

      <AuthPrompt open={showAuthPrompt && !user} onDismiss={dismissAuthPrompt} />
    </div>
  );
}

export default ChatContainer;
