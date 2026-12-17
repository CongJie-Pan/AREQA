import React from 'react';
import { createStyles } from 'antd-style';
import { Button, Typography } from 'antd';
import { Compass, X } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { useUserPreferences } from '@/contexts/UserPreferencesContext';
import type { UseNextStepResult } from '@/hooks/useNextStep';

const { Text } = Typography;

const useStyles = createStyles(({ token, css }) => ({
  bar: {
    display: 'flex',
    flexDirection: 'column',
    gap: token.marginXS,
    width: '100%',
    maxWidth: 768,
    margin: `0 auto ${token.marginXS}px`,
    padding: `0 ${token.paddingMD}px`,
    boxSizing: 'border-box',
  },
  card: css`
    display: flex;
    align-items: flex-start;
    gap: ${token.marginSM}px;
    padding: ${token.paddingSM}px ${token.paddingMD}px;
    border-radius: ${token.borderRadiusLG}px;
    background: ${token.colorBgContainer};
    border: 1px solid ${token.colorBorder};
    box-shadow: ${token.boxShadowTertiary};
  `,
  body: {
    flex: 1,
    minWidth: 0,
    display: 'flex',
    flexDirection: 'column',
    gap: token.marginXXS,
  },
  title: {
    fontSize: token.fontSizeSM,
    color: token.colorTextSecondary,
  },
  actions: {
    display: 'flex',
    gap: token.marginXS,
    marginTop: token.marginXXS,
  },
  trigger: {
    alignSelf: 'flex-end',
    fontSize: token.fontSizeSM,
  },
}));

export interface NextStepCardProps {
  nextStep: UseNextStepResult;
  disabled?: boolean;
}

/** Dismissible next-step hint above the composer. Adopting only fills the composer. */
export const NextStepCard: React.FC<NextStepCardProps> = ({ nextStep, disabled = false }) => {
  const { styles } = useStyles();
  const { t } = useUserPreferences();
  const { suggestion, showNoSuggestion, isRequesting, requestManual, adopt, dismiss } = nextStep;

  return (
    <div className={styles.bar} data-testid="next-step-bar">
      <AnimatePresence>
        {(suggestion || showNoSuggestion) && (
          <motion.div
            key={suggestion ? suggestion.category : 'none'}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 8 }}
            transition={{ duration: 0.25 }}
            className={styles.card}
            role="status"
            data-testid="next-step-card"
          >
            <Compass size={16} aria-hidden />
            <div className={styles.body}>
              <Text className={styles.title}>{t('nextStepTitle')}</Text>
              <Text>{suggestion ? suggestion.text : t('nextStepNoSuggestion')}</Text>
              {suggestion && (
                <div className={styles.actions}>
                  <Button size="small" type="primary" onClick={adopt} disabled={disabled} autoInsertSpace={false}>
                    {t('nextStepAdopt')}
                  </Button>
                  <Button size="small" onClick={dismiss} autoInsertSpace={false}>
                    {t('nextStepDismiss')}
                  </Button>
                </div>
              )}
            </div>
            {!suggestion && (
              <Button size="small" type="text" icon={<X size={14} />} onClick={dismiss} aria-label={t('nextStepDismiss')} />
            )}
          </motion.div>
        )}
      </AnimatePresence>
      {!suggestion && !showNoSuggestion && (
        <Button
          size="small"
          type="text"
          className={styles.trigger}
          onClick={() => void requestManual()}
          loading={isRequesting}
          disabled={disabled}
          data-testid="next-step-trigger"
        >
          {t('nextStepButton')}
        </Button>
      )}
    </div>
  );
};
