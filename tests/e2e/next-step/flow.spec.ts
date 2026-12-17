import { expect, test, type Page } from '../../../frontend/node_modules/@playwright/test/index.mjs';

const CARD = {
  category: 'TRY_YOURSELF',
  text: '要不要自己試一題？動手做做看最能確認理解。',
  prefill: '出一題剛剛這個概念的練習題給我，先不要給答案。',
  state: 'TINKERING',
};

/** Fake backend: chat stream, titles, and the next-step API. */
async function mockBackend(page: Page, { auto = CARD, manual = CARD }: { auto?: typeof CARD | null; manual?: typeof CARD | null } = {}) {
  const streamRequests: unknown[] = [];
  const nextStepReads: Array<{ manual: boolean }> = [];
  const feedback: Array<Record<string, unknown>> = [];
  await page.addLocatorHandler(page.getByRole('button', { name: '略過引導' }), async (button) => { await button.click(); });
  await page.route('**/api/chat', async (route) => {
    streamRequests.push(route.request().postDataJSON());
    await route.fulfill({
      contentType: 'text/event-stream',
      body: `data: ${JSON.stringify({ choices: [{ delta: { content: `回覆第${streamRequests.length}輪` } }] })}\n\ndata: [DONE]\n\n`,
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
    const isManual = url.searchParams.get('manual') === 'true';
    nextStepReads.push({ manual: isManual });
    return route.fulfill({ json: { suggestion: isManual ? manual : auto } });
  });
  return { streamRequests, nextStepReads, feedback };
}

async function send(page: Page, content: string) {
  await page.getByLabel('訊息輸入框').fill(content);
  await page.getByRole('button', { name: '發送訊息', exact: true }).click();
}

test('@smoke an automatic card appears after the answer and adopting only prefills the composer', async ({ page }) => {
  const { streamRequests, feedback } = await mockBackend(page);
  await page.goto('/');
  await send(page, '我還是不懂先驗機率');
  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();

  const card = page.getByTestId('next-step-card');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card).toContainText(CARD.text);

  await card.getByRole('button', { name: '採用' }).click();
  await expect(page.getByLabel('訊息輸入框')).toHaveValue(CARD.prefill);
  await expect(card).toHaveCount(0);
  // Adoption never sends a message on its own.
  expect(streamRequests).toHaveLength(1);
  await expect.poll(() => feedback.length).toBe(1);
  expect(feedback[0]).toMatchObject({ category: 'TRY_YOURSELF', state: 'TINKERING', action: 'adopted' });
  expect(JSON.stringify(feedback[0])).not.toContain(CARD.text);
});

test('@smoke the manual button asks on demand and dismissing records feedback', async ({ page }) => {
  const { nextStepReads, feedback } = await mockBackend(page, { auto: null });
  await page.goto('/');
  await send(page, '我想自己試試看');
  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();

  await page.getByTestId('next-step-trigger').click();
  const card = page.getByTestId('next-step-card');
  await expect(card).toContainText(CARD.text);
  expect(nextStepReads.some((read) => read.manual)).toBe(true);

  await card.getByRole('button', { name: '關閉' }).click();
  await expect(card).toHaveCount(0);
  await expect.poll(() => feedback.at(-1)?.action).toBe('dismissed');
  await expect(page.getByLabel('訊息輸入框')).toHaveValue('');
});

test('@smoke a manual request with nothing to suggest shows the calm notice', async ({ page }) => {
  await mockBackend(page, { auto: null, manual: null });
  await page.goto('/');
  await send(page, '你好');
  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();
  await page.getByTestId('next-step-trigger').click();
  await expect(page.getByTestId('next-step-card')).toContainText('目前步調不錯，繼續就好。');
});

test('@smoke with the flag off there is no card, no button, and no next-step request', async ({ page }) => {
  const { nextStepReads } = await mockBackend(page);
  await page.goto('/?flag=off');
  await send(page, '我還是不懂先驗機率');
  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();
  await page.waitForTimeout(5_000);
  await expect(page.getByTestId('next-step-bar')).toHaveCount(0);
  expect(nextStepReads).toHaveLength(0);
});
