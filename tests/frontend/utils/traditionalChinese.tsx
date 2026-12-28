import React from 'react';
import { UserPreferencesProvider } from '@/contexts/UserPreferencesContext';

/** Testing Library wrapper that pins the interface to Traditional Chinese, independent of the product default. */
export function TraditionalChinese({ children }: { children: React.ReactNode }) {
  return (
    <UserPreferencesProvider initialPreferences={{ theme: 'system', language: 'zh-TW' }}>
      {children}
    </UserPreferencesProvider>
  );
}
