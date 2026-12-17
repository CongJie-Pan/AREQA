import React from 'react';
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

interface SuggestedQuestionsProps {
  suggestions: string[];
  onSelect: (question: string) => void;
  /** Learning action recommended from the learner state; listed last because it arrives a few seconds later. */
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
      <Space orientation="vertical" style={{ width: '100%' }} size="small">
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
        {action && (
          <Button
            className={styles.questionButton}
            onClick={() => {
              onActionSelect?.();
              onSelect(action.message);
            }}
            disabled={disabled}
            block
            data-testid="next-step-action"
          >
            <span className={styles.action}>
              <Target size={14} aria-hidden className={styles.actionIcon} />
              <span className={styles.actionText}>{action.text}</span>
              <Tag color="gold" className={styles.recommended}>{t('nextStepRecommended')}</Tag>
            </span>
          </Button>
        )}
      </Space>
    </motion.div>
  );
};
