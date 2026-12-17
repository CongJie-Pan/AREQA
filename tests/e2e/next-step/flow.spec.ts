import { expect, test, type Page } from '../../../frontend/node_modules/@playwright/test/index.mjs';

const PANEL = {
  state: 'TINKERING',
  recommended: 'TRY_YOURSELF',
  options: [
    { category: 'TRY_YOURSELF', text: '自己試一題「先驗機率」的練習', prefill: '出一題「先驗機率」的練習題給我，先不要給答案。' },
    { category: 'SWITCH_APPROACH', text: '換個方式，用更基礎的例子重講「先驗機率」', prefill: '可以用更基礎的例子，重新講一次「先驗機率」嗎？' },
    { category: 'MOVE_FORWARD', text: '做一題檢核，確認真的懂了「先驗機率」', prefill: '出一題檢核題，確認我真的懂了「先驗機率」。' },
  ],
};

/** Fake backend: chat stream, titles, and the next-step API. */
async function mockBackend(page: Page, suggestion: typeof PANEL | null = PANEL) {
  const streamRequests: unknown[] = [];
  const nextStepReads: number[] = [];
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
    nextStepReads.push(Number(url.searchParams.get('max_age')));
    return route.fulfill({ json: { suggestion } });
  });
  return { streamRequests, nextStepReads, feedback };
}

async function send(page: Page, content: string) {
  await page.getByLabel('訊息輸入框').fill(content);
  await page.getByRole('button', { name: '發送訊息', exact: true }).click();
}

test('@smoke the panel appears after each answer and choosing only prefills the composer', async ({ page }) => {
  const { streamRequests, nextStepReads, feedback } = await mockBackend(page);
  await page.goto('/');
  await send(page, '我還是不懂先驗機率');
  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();

  const panel = page.getByTestId('next-step-card');
  await expect(panel).toBeVisible({ timeout: 15_000 });
  await expect(panel.getByTestId('next-step-option')).toHaveCount(3);
  await expect(panel.getByTestId('next-step-option').first()).toContainText('推薦');
  expect(nextStepReads[0]).toBeLessThan(10);

  // The panel lines up with the composer and stays inside the viewport.
  const panelBox = (await panel.boundingBox())!;
  const composerBox = (await page.locator('.areqa-chat-input-shell').boundingBox())!;
  expect(Math.abs(panelBox.x - composerBox.x)).toBeLessThanOrEqual(2);
  expect(Math.abs(panelBox.width - composerBox.width)).toBeLessThanOrEqual(4);
  expect(panelBox.y + panelBox.height).toBeLessThanOrEqual(composerBox.y + 1);
  await page.screenshot({ path: '/tmp/areqa-next-step-playwright/panel.png' });

  await panel.getByText(PANEL.options[1].text).click();
  await expect(page.getByLabel('訊息輸入框')).toHaveValue(PANEL.options[1].prefill);
  await expect(panel).toHaveCount(0);
  // Choosing never sends a message on its own.
  expect(streamRequests).toHaveLength(1);
  await expect.poll(() => feedback.length).toBe(1);
  expect(feedback[0]).toMatchObject({ category: 'SWITCH_APPROACH', state: 'TINKERING', action: 'adopted' });
  expect(JSON.stringify(feedback[0])).not.toContain('先驗機率');

  await send(page, '再講一次');
  await expect(page.getByText('回覆第2輪', { exact: true })).toBeVisible();
  await expect(panel).toBeVisible({ timeout: 15_000 });
});

test('@smoke dismissing closes the panel, records feedback and leaves the composer alone', async ({ page }) => {
  const { feedback } = await mockBackend(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await send(page, '我想自己試試看');
  const panel = page.getByTestId('next-step-card');
  await expect(panel).toBeVisible({ timeout: 15_000 });
  const [panelBox, composerBox] = [(await panel.boundingBox())!, (await page.locator('.areqa-chat-input-shell').boundingBox())!];
  expect(Math.abs(panelBox.width - composerBox.width)).toBeLessThanOrEqual(4);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: '/tmp/areqa-next-step-playwright/panel-mobile.png' });
  await panel.getByRole('button', { name: '關閉' }).click();
  await expect(panel).toHaveCount(0);
  await expect.poll(() => feedback.at(-1)?.action).toBe('dismissed');
  await expect(page.getByLabel('訊息輸入框')).toHaveValue('');
});

test('@smoke with nothing staged the composer area shows no next-step UI', async ({ page }) => {
  const { nextStepReads } = await mockBackend(page, null);
  await page.goto('/');
  await send(page, '你好');
  await expect.poll(() => nextStepReads.length, { timeout: 20_000 }).toBe(2);
  await expect(page.getByTestId('next-step-card')).toHaveCount(0);
  await expect(page.getByRole('button', { name: '下一步？' })).toHaveCount(0);
});

test('@smoke with the flag off there is no panel and no next-step request', async ({ page }) => {
  const { nextStepReads } = await mockBackend(page);
  await page.goto('/?flag=off');
  await send(page, '我還是不懂先驗機率');
  await expect(page.getByText('回覆第1輪', { exact: true })).toBeVisible();
  await page.waitForTimeout(5_000);
  await expect(page.getByTestId('next-step-card')).toHaveCount(0);
  expect(nextStepReads).toHaveLength(0);
});
