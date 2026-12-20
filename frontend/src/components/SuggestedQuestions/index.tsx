import React, { useEffect, useRef, useState } from 'react';
import { createStyles } from 'antd-style';
import { Tooltip } from 'antd';
import { CornerDownRight, Target } from 'lucide-react';
import { motion } from 'framer-motion';
import { useUserPreferences } from '@/contexts/UserPreferencesContext';
import type { NextStepAction } from '@/services/nextStep';

/* Rows are pulled out by ROW_INSET so their text lines up with the answer above
   while the hover tint still has room around it. */
const ROW_INSET = 10;

const useStyles = createStyles(({ token, css }) => ({
  container: css`
    margin-top: 20px;
    width: 100%;
  `,
  title: css`
    margin-bottom: 6px;
    font-size: 13px;
    font-weight: 500;
    color: ${token.colorTextTertiary};
  `,
  list: css`
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin-inline: -${ROW_INSET}px;
  `,
  row: css`
    display: flex;
    width: 100%;
    align-items: center;
    gap: 10px;
    padding: 9px ${ROW_INSET}px;
    border: 0;
    border-radius: ${token.borderRadiusLG}px;
    background: transparent;
    color: ${token.colorTextSecondary};
    font: inherit;
    font-size: ${token.fontSize}px;
    line-height: 1.5;
    text-align: left;
    cursor: pointer;
    transition: background-color 0.15s ease, color 0.15s ease;

    & > svg {
      flex-shrink: 0;
      color: ${token.colorTextQuaternary};
      transition: color 0.15s ease;
    }

    &:hover:not(:disabled) {
      background: ${token.colorFillTertiary};
      color: ${token.colorText};
    }

    &:hover:not(:disabled) > svg {
      color: ${token.colorPrimary};
    }

    &:focus-visible {
      outline: 2px solid ${token.colorPrimary};
      outline-offset: -2px;
    }

    &:disabled {
      cursor: not-allowed;
      opacity: 0.5;
    }
  `,
  rowText: css`
    flex: 1;
    min-width: 0;
  `,
  actionRow: css`
    background: color-mix(in srgb, ${token.colorPrimary} 8%, transparent);
    color: ${token.colorText};

    & > svg {
      color: ${token.colorPrimary};
    }

    &:hover:not(:disabled) {
      background: color-mix(in srgb, ${token.colorPrimary} 14%, transparent);
    }
  `,
  recommended: css`
    flex-shrink: 0;
    padding: 1px 8px;
    border-radius: 999px;
    background: color-mix(in srgb, ${token.colorPrimary} 16%, transparent);
    color: ${token.colorPrimary};
    font-size: 12px;
    line-height: 18px;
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
        <Tooltip title={t('nextStepRecommendedHint')} placement="top" mouseEnterDelay={0.4}>
          <button
            type="button"
            className={cx(styles.row, styles.actionRow)}
            onClick={onSelect}
            disabled={disabled}
            data-testid="next-step-action"
          >
            <Target size={15} aria-hidden />
            <span className={styles.rowText}>{action.text}</span>
            <span className={styles.recommended}>{t('nextStepRecommended')}</span>
          </button>
        </Tooltip>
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
  const { styles, cx } = useStyles();
  const { t } = useUserPreferences();

  if (!action && (!suggestions || suggestions.length === 0)) return null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: 0.2 }}
      className={styles.container}
    >
      <div className={styles.title}>{t('suggestedQuestionsTitle')}</div>
      <div className={cx(styles.list, action ? styles.settling : undefined)}>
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
          <button
            key={index}
            type="button"
            className={styles.row}
            onClick={() => onSelect(question)}
            disabled={disabled}
          >
            <CornerDownRight size={15} aria-hidden />
            <span className={styles.rowText}>{question}</span>
          </button>
        ))}
      </div>
    </motion.div>
  );
};
