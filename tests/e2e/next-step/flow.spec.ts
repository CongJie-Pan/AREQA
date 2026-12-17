import { expect, test, type Page } from '../../../frontend/node_modules/@playwright/test/index.mjs';

const ACTION = {
  category: 'TRY_YOURSELF',
  text: '自己試一題「先驗機率」的練習',
  message: '出一題「先驗機率」的練習題給我，先不要給答案。',
  state: 'TINKERING',
};
const QUESTIONS = ['先驗機率怎麼設定？', '後驗機率是什麼？', '貝氏定理有哪些應用？'];
const LONG_ANSWER = Array.from({ length: 40 }, (_, index) => `第 ${index + 1} 段說明。`).join('\n\n');

/** Fake backend: chat stream with suggested questions, titles, and the next-step API. */
async function mockBackend(page: Page, suggestion: typeof ACTION | null = ACTION, extra = '') {
  const streamRequests: Array<{ messages: Array<{ content: string }> }> = [];
  const nextStepReads: number[] = [];
  const feedback: Array<Record<string, unknown>> = [];
  await page.addLocatorHandler(page.getByRole('button', { name: '略過引導' }), async (button) => { await button.click(); });
  await page.route('**/api/chat', async (route) => {
    streamRequests.push(route.request().postDataJSON());
    await route.fulfill({
      contentType: 'text/event-stream',
      body: `data: ${JSON.stringify({ choices: [{ delta: { content: `${extra}回覆第${streamRequests.length}輪` } }] })}\n\nevent: suggestions\ndata: ${JSON.stringify(QUESTIONS)}\n\ndata: [DONE]\n\n`,
    });
  });
  await page.route('**/api/title', (route) => route.fulfill({
    contentType: 'text/event-stream', body: 'data: {"content":"下一步測試"}\n\ndata: [DONE]\n\n',
  }));
  await page.route('**/api/v1/next-step/feedback', (route) => {
    feedback.push(route.request().postDataJSON());
    return route.fulfill({ json: { status: 'ok' } });
  });
  await page.route('**/api/v1/next-step?*', (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() === 'DELETE') return route.fulfill({ json: { status: 'ok' } });
    nextStepReads.push(Number(url.searchParams.get('max_age')));
    return route.fulfill({ json: { suggestion } });
  });
  return { streamRequests, nextStepReads, feedback };
}

async function send(page: Page, content: string) {
  await page.getByLabel('訊息輸入框').fill(content);
  await page.getByRole('button', { name: '發送訊息', exact: true }).click();
}

const rows = (page: Page) => page.getByRole('button').filter({ hasText: /機率|貝氏/ });

test('@smoke the action joins the suggested questions and choosing it sends its message', async ({ page }) => {
  const { streamRequests, feedback } = await mockBackend(page, ACTION, `${LONG_ANSWER}\n\n`);
  await page.goto('/');
  await send(page, '我還是不懂這個');
  await expect(page.getByText('下一步建議', { exact: true })).toBeVisible();
  await expect(rows(page)).toHaveText(QUESTIONS);

  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();
  const list = page.locator('.areqa-message-list');
  const scrollTo = (end: boolean) => list.evaluate((el, toEnd) => el.scrollTo({ top: toEnd ? el.scrollHeight : 0, behavior: 'instant' }), end);
  await scrollTo(false);

  // It arrives while the learner is still reading above: no ring yet.
  const action = page.getByTestId('next-step-action');
  const highlight = page.getByTestId('next-step-highlight');
  await expect(action).toBeAttached({ timeout: 15_000 });
  await page.waitForTimeout(1_000);
  await expect(highlight).toHaveAttribute('data-seen', 'false');
  await expect(action).toContainText('推薦');
  await expect(rows(page)).toHaveText([new RegExp(ACTION.text), ...QUESTIONS]);

  // Scrolling to it plays the ring.
  await scrollTo(true);
  await expect(highlight).toHaveAttribute('data-seen', 'true');
  expect(await highlight.evaluate((el) => getComputedStyle(el, '::after').animationName)).toContain('nextStepRipple');
  await page.waitForTimeout(350);
  await page.screenshot({ path: '/tmp/areqa-next-step-playwright/ring.png' });
  await page.waitForTimeout(3_600);
  // It plays once: nothing is left running, and scrolling back does not restart it.
  await scrollTo(false);
  await scrollTo(true);
  expect(await highlight.evaluate((el) => el.getAnimations({ subtree: true }).filter((item) => item.playState === 'running').length)).toBe(0);
  await expect(action).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: '/tmp/areqa-next-step-playwright/list.png' });

  await action.click();
  await expect.poll(() => streamRequests.length).toBe(2);
  expect(streamRequests[1].messages.at(-1)?.content).toBe(ACTION.message);
  await expect.poll(() => feedback.length).toBe(1);
  expect(feedback[0]).toMatchObject({ category: 'TRY_YOURSELF', state: 'TINKERING', action: 'adopted' });
  expect(JSON.stringify(feedback[0])).not.toContain('先驗機率');
  // The next answer gets its own action.
  await expect(page.getByText('回覆第2輪', { exact: true })).toBeVisible();
  await expect(action).toBeVisible({ timeout: 15_000 });
});

test('@smoke a suggested question still sends itself and records no adoption on mobile', async ({ page }) => {
  const { streamRequests, feedback } = await mockBackend(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await send(page, '我想自己試試看');
  await expect(page.getByTestId('next-step-action')).toBeInViewport({ ratio: 1, timeout: 15_000 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: '/tmp/areqa-next-step-playwright/list-mobile.png' });
  await page.getByRole('button', { name: QUESTIONS[1] }).click();
  await expect.poll(() => streamRequests.length).toBe(2);
  expect(streamRequests[1].messages.at(-1)?.content).toBe(QUESTIONS[1]);
  expect(feedback).toHaveLength(0);
});

test('@smoke the rings are visible when the action arrives already in view', async ({ page }) => {
  await mockBackend(page);
  await page.goto('/');
  await send(page, '我想自己試試看');
  const highlight = page.getByTestId('next-step-highlight');
  // Ready when the answer ends, not seconds later.
  await expect(highlight).toBeVisible({ timeout: 4_000 });
  await expect(highlight).toHaveAttribute('data-seen', 'true');
  // Nothing clips the ring by the time it plays.
  expect(await highlight.evaluate((el) => getComputedStyle(el.parentElement!).overflow)).toBe('visible');
  await page.waitForTimeout(250);
  await page.screenshot({ path: '/tmp/areqa-next-step-playwright/ring-arrival.png' });
});

test('@smoke reduced motion still points the action out without movement', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await mockBackend(page);
  await page.goto('/');
  await send(page, '我想自己試試看');
  const highlight = page.getByTestId('next-step-highlight');
  await expect(highlight).toHaveAttribute('data-seen', 'true', { timeout: 10_000 });
  expect(await highlight.evaluate((el) => getComputedStyle(el, '::after').animationName)).toContain('nextStepGlow');
});

test('@smoke with no recommended action only the questions are listed', async ({ page }) => {
  const { nextStepReads } = await mockBackend(page, null);
  await page.goto('/');
  await send(page, '你好');
  await expect.poll(() => nextStepReads.length, { timeout: 20_000 }).toBe(4);
  await expect(rows(page)).toHaveText(QUESTIONS);
  await expect(page.getByTestId('next-step-action')).toHaveCount(0);
});

test('@smoke with the flag off the questions stay and no next-step request is made', async ({ page }) => {
  const { nextStepReads } = await mockBackend(page);
  await page.goto('/?flag=off');
  await send(page, '我還是不懂');
  await expect(rows(page)).toHaveText(QUESTIONS);
  await page.waitForTimeout(5_000);
  await expect(page.getByTestId('next-step-action')).toHaveCount(0);
  expect(nextStepReads).toHaveLength(0);
});
