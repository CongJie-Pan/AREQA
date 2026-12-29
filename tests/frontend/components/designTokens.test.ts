import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

const source = (file: string) => readFileSync(path.resolve(__dirname, '../../../frontend/src', file), 'utf8');
const globals = source('app/globals.css');
const lightTheme = globals.match(/html\[data-interface-theme='light'\]\s*{([^}]*)}/)?.[1] ?? '';

describe('design tokens', () => {
  it.each([
    'app/globals.css',
    'components/ChatContainer/SharePanel.tsx',
    'components/ChatContainer/styles.ts',
    'components/ChatInput/ComposerAttachmentTile.tsx',
    'components/ChatInput/styles.ts',
    'components/MessageList/styles.ts',
    'components/Projects/Projects.module.css',
  ])('%s takes corner radii and type sizes from the shared scale', (file) => {
    const css = source(file);
    // Pills (999px), circles (50%) and square corners (0) are shapes, not steps of the scale.
    const offScale = [...css.matchAll(/border-radius:\s*(\d+)px/g)].filter(([, px]) => px !== '999');
    expect(offScale.map(([rule]) => rule)).toEqual([]);
    expect(css).not.toMatch(/font-size:\s*\d+\.\d+px/);
  });

  it('separates sidebar groups more than a label from its rows, and rows least of all', () => {
    const space = (name: string) => Number(globals.match(new RegExp(`--areqa-space-${name}: (\\d+)px;`))?.[1]);
    expect(space('row')).toBeLessThan(space('label'));
    expect(space('label')).toBeLessThan(space('group'));
    expect(globals).toMatch(/\.areqa-conversation-group\s*{[^}]*margin-top:\s*var\(--areqa-space-group\);/);
  });

  it('puts the sidebar toggle and the top actions on one line', () => {
    const inset = /top:\s*max\(var\(--areqa-top-control-inset\), env\(safe-area-inset-top\)\);/;
    expect(globals.match(/\.areqa-chat-sidebar-floating-action\s*{([^}]*)}/)?.[1]).toMatch(inset);
    expect(source('components/ChatContainer/styles.ts').match(/floatingActions: css`([^`]*)`/)?.[1]).toMatch(inset);
  });

  it('keeps the light palette in one warm neutral family', () => {
    expect(lightTheme).not.toMatch(/17, 24, 39|#f8fafc|#eef2f7|#e5e7eb|#111827/);
  });
});
