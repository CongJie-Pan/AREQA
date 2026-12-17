import React from 'react';
import { createStyles } from 'antd-style';
import { Button, Tag, Typography } from 'antd';
import { Compass, X } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { useUserPreferences } from '@/contexts/UserPreferencesContext';
import type { UseNextStepResult } from '@/hooks/useNextStep';

const { Text } = Typography;

const useStyles = createStyles(({ token, css }) => ({
  panel: css`
    /* Same width as the composer below it. */
    width: min(90%, var(--areqa-chat-column-width));

    @media (max-width: 768px) {
      width: calc(100% - 24px);
    }
    margin: 0 auto ${token.marginXS}px;
    padding: ${token.paddingSM}px ${token.paddingMD}px;
    box-sizing: border-box;
    border-radius: ${token.borderRadiusLG}px;
    background: ${token.colorBgContainer};
    border: 1px solid ${token.colorBorder};
  `,
  header: {
    display: 'flex',
    alignItems: 'center',
    gap: token.marginXXS,
    marginBottom: token.marginXS,
    color: token.colorTextSecondary,
  },
  title: {
    flex: 1,
    fontSize: token.fontSizeSM,
  },
  options: {
    display: 'flex',
    flexDirection: 'column',
    gap: token.marginXS,
  },
  option: css`
    justify-content: space-between;
    height: auto;
    white-space: normal;
    text-align: left;
    padding: ${token.paddingXS}px ${token.paddingSM}px;
  `,
  recommended: {
    flexShrink: 0,
    marginInlineEnd: 0,
  },
}));

export interface NextStepCardProps {
  nextStep: UseNextStepResult;
  disabled?: boolean;
}

/** Dismissible next-step options above the composer. Choosing one only fills the composer. */
export const NextStepCard: React.FC<NextStepCardProps> = ({ nextStep, disabled = false }) => {
  const { styles } = useStyles();
  const { t } = useUserPreferences();
  const { suggestion, choose, dismiss } = nextStep;

  return (
    <AnimatePresence>
      {suggestion && (
        <motion.div
          key="next-step"
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 8 }}
          transition={{ duration: 0.25 }}
          className={styles.panel}
          role="group"
          aria-label={t('nextStepTitle')}
          data-testid="next-step-card"
        >
          <div className={styles.header}>
            <Compass size={14} aria-hidden />
            <Text type="secondary" className={styles.title}>{t('nextStepTitle')}</Text>
            <Button size="small" type="text" icon={<X size={14} />} onClick={dismiss} aria-label={t('nextStepDismiss')} />
          </div>
          <div className={styles.options}>
            {suggestion.options.map((option) => (
              <Button
                key={option.category}
                block
                className={styles.option}
                onClick={() => choose(option)}
                disabled={disabled}
                data-testid="next-step-option"
              >
                <span>{option.text}</span>
                {option.category === suggestion.recommended && (
                  <Tag color="gold" className={styles.recommended}>{t('nextStepRecommended')}</Tag>
                )}
              </Button>
            ))}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
