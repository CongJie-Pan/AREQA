import React, { useEffect, useRef, useState } from 'react';
import { createStyles } from 'antd-style';
import { Button, Space, Tag, Typography } from 'antd';
import { MessageSquarePlus, Target } from 'lucide-react';
import { motion } from 'framer-motion';
import { useUserPreferences } from '@/contexts/UserPreferencesContext';
import type { NextStepAction } from '@/services/nextStep';

const { Text } = Typography;

const useStyles = createStyles(({ token, css }) => ({
  container: {
    marginTop: token.marginMD,
    padding: token.paddingSM,
    borderTop: `1px solid ${token.colorBorderSecondary}`,
    width: '100%',
  },
  title: {
    display: 'flex',
    alignItems: 'center',
    gap: token.marginXXS,
    marginBottom: token.marginSM,
    fontSize: token.fontSizeSM,
    color: token.colorTextSecondary,
  },
  questionButton: css`
    justify-content: flex-start;
    text-align: left;
    height: auto;
    white-space: normal;
    padding: ${token.paddingXS}px ${token.paddingMD}px;
    border-radius: ${token.borderRadiusLG}px;
    background: ${token.colorBgContainer};
    border: 1px solid ${token.colorBorder};
    transition: all 0.2s ease;
    font-size: ${token.fontSize}px;
    
    &.ant-btn:hover {
      background: ${token.colorPrimary} !important;
      border-color: ${token.colorPrimary} !important;
      color: #191919 !important;
      transform: translateY(-1px);
      box-shadow: ${token.boxShadowTertiary};
    }
  `,
  /* The action can arrive late and push the questions down; ignore clicks until they settle. */
  settling: css`
    @keyframes nextStepSettle {
      0%, 99% { pointer-events: none; }
      100% { pointer-events: auto; }
    }
    animation: nextStepSettle 0.6s;
  `,
  actionWrap: css`
    position: relative;
    border-radius: ${token.borderRadiusLG}px;

    &::after {
      content: '';
      position: absolute;
      inset: 0;
      border-radius: inherit;
      pointer-events: none;
    }
  `,
  /* box-shadow instead of scale, so the ring never adds scrollable width. */
  ripple: css`
    @keyframes nextStepRipple {
      from { box-shadow: 0 0 0 0 ${token.colorPrimary}; opacity: 0.9; }
      to { box-shadow: 0 0 0 18px ${token.colorPrimary}; opacity: 0; }
    }
    @keyframes nextStepGlow {
      from, 60% { box-shadow: 0 0 0 4px ${token.colorPrimary}; opacity: 0.6; }
      to { box-shadow: 0 0 0 4px ${token.colorPrimary}; opacity: 0; }
    }
    &::after {
      animation: nextStepRipple 1.2s ease-out 3;
    }
    /* No movement, but the recommendation is still pointed out. */
    @media (prefers-reduced-motion: reduce) {
      &::after { animation: nextStepGlow 2.5s linear; }
    }
  `,
  action: {
    display: 'flex',
    alignItems: 'center',
    gap: token.marginXS,
    width: '100%',
  },
  actionIcon: {
    flexShrink: 0,
  },
  actionText: {
    flex: 1,
    minWidth: 0,
  },
  recommended: {
    flexShrink: 0,
    marginInlineEnd: 0,
  },
}));

/** Time in view before the ring plays: entrance animations are done and the answer text has stopped moving it. */
const RING_DWELL_MS = 700;

interface RecommendedActionProps {
  action: NextStepAction;
  onSelect: () => void;
  disabled: boolean;
}

/** The recommended action; rings spread outward the first time it stays in view. */
const RecommendedAction: React.FC<RecommendedActionProps> = ({ action, onSelect, disabled }) => {
  const { styles, cx } = useStyles();
  const { t } = useUserPreferences();
  const ref = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(false);

  useEffect(() => {
    const element = ref.current;
    if (!element || typeof IntersectionObserver === 'undefined') return;
    let timer: number | undefined;
    const observer = new IntersectionObserver((entries) => {
      window.clearTimeout(timer);
      if (!entries[entries.length - 1].isIntersecting) return;
      timer = window.setTimeout(() => {
        setSeen(true);
        observer.disconnect();
      }, RING_DWELL_MS);
    }, { threshold: 0.9 });
    observer.observe(element);
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
    };
  }, []);

  return (
    <motion.div
      initial={{ height: 0, opacity: 0, overflow: 'hidden' }}
      animate={{ height: 'auto', opacity: 1, transitionEnd: { overflow: 'visible' } }}
      transition={{ duration: 0.3 }}
    >
      <div ref={ref} className={cx(styles.actionWrap, seen && styles.ripple)} data-testid="next-step-highlight" data-seen={seen}>
        <Button className={styles.questionButton} onClick={onSelect} disabled={disabled} block data-testid="next-step-action">
          <span className={styles.action}>
            <Target size={14} aria-hidden className={styles.actionIcon} />
            <span className={styles.actionText}>{action.text}</span>
            <Tag color="gold" className={styles.recommended}>{t('nextStepRecommended')}</Tag>
          </span>
        </Button>
      </div>
    </motion.div>
  );
};

interface SuggestedQuestionsProps {
  suggestions: string[];
  onSelect: (question: string) => void;
  /** Learning action recommended from the learner state; listed first. It may arrive before or after the questions. */
  action?: NextStepAction | null;
  /** Called before the action's message is sent through `onSelect`. */
  onActionSelect?: () => void;
  disabled?: boolean;
}

export const SuggestedQuestions: React.FC<SuggestedQuestionsProps> = ({
  suggestions,
  onSelect,
  action = null,
  onActionSelect,
  disabled = false,
}) => {
  const { styles } = useStyles();
  const { t } = useUserPreferences();

  if (!action && (!suggestions || suggestions.length === 0)) return null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: 0.2 }}
      className={styles.container}
    >
      <div className={styles.title}>
        <MessageSquarePlus size={14} />
        <Text type="secondary">{t('suggestedQuestionsTitle')}</Text>
      </div>
      <Space orientation="vertical" style={{ width: '100%' }} size="small" className={action ? styles.settling : undefined}>
        {action && (
          <RecommendedAction
            key={`${action.category}:${action.text}`}
            action={action}
            onSelect={() => {
              onActionSelect?.();
              onSelect(action.message);
            }}
            disabled={disabled}
          />
        )}
        {suggestions.map((question, index) => (
          <Button
            key={index}
            className={styles.questionButton}
            onClick={() => onSelect(question)}
            disabled={disabled}
            block
          >
            {question}
          </Button>
        ))}
      </Space>
    </motion.div>
  );
};
