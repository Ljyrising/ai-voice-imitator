import { expect, test, type Page } from '@playwright/test'

/**
 * Core end-to-end journey (Mock TTS provider, no GPU required):
 *   create project -> import dialogue -> bind voices -> generate ->
 *   play mix -> export MP3/WAV/SRT -> download.
 */

async function fillField(page: Page, testId: string, value: string): Promise<void> {
  const field = page.locator(`[data-testid="${testId}"]`).first()
  await expect(field).toBeVisible()
  const tag = await field.evaluate((node) => node.tagName)
  if (tag === 'INPUT' || tag === 'TEXTAREA') {
    await field.fill(value)
  } else {
    await field.locator('input, textarea').first().fill(value)
  }
}

async function chooseOption(page: Page, testId: string, optionLabel: string): Promise<void> {
  const select = page.locator(`[data-testid="${testId}"]`).first()
  await expect(select).toBeVisible()
  await select.click()
  const option = page.getByRole('option', { name: optionLabel, exact: true }).last()
  await expect(option).toBeVisible()
  await option.click()
  await expect(option).toBeHidden()
}

test.describe('AI 声音模仿器 核心流程', () => {
  test('创建项目 → 导入对话 → 绑定音色 → 生成 → 播放 → 导出并下载', async ({ page, request }) => {
    const projectName = `E2E 雨夜书店 ${Date.now()}`
    await page.goto('/')
    await expect(page.getByTestId('projects-view')).toBeVisible()

    // 1. Create project
    await page.getByTestId('project-create-btn').click()
    await fillField(page, 'project-name-input', projectName)
    await fillField(page, 'project-desc-input', 'Playwright 端到端测试项目（Mock 合成）')
    await page.getByTestId('project-create-submit').click()

    // 2. Workspace opens
    await expect(page.getByTestId('workspace-title')).toHaveText(projectName)
    await expect(page.getByTestId('ws-empty-segments')).toBeVisible()

    // 3. Import 5-line sample dialogue with natural layout
    await page.getByTestId('ws-import-btn').click()
    await expect(page.getByTestId('import-textarea')).toBeVisible()
    await page.getByTestId('import-fill-sample').click()
    await expect(page.getByTestId('import-textarea')).toHaveValue(/小明：你今天去哪里了？/)
    await page.getByTestId('import-submit').click()

    // 5 segment cards are rendered (index prop is 1-based); none has a voice yet
    for (let i = 1; i <= 5; i += 1) {
      await expect(page.getByTestId(`segment-card-${i}`)).toBeVisible()
    }
    // Imported segments get the default preset voice; selecting one opens the voice panel
    await page.getByTestId('segment-card-1').click()
    await expect(page.getByTestId('ws-voice-list')).toBeVisible()
    await expect(
      page.locator('[data-testid="ws-voice-list"] .voice-card.is-selected').first(),
    ).toHaveAttribute('data-voice-name', '温和女声')

    // 4. Bind voices per role: 小明 -> 清晰男声, 小红 -> 年轻女声
    await page.getByTestId('ws-role-bind-btn').click()
    await chooseOption(page, 'role-select-0', '清晰男声')
    await chooseOption(page, 'role-select-1', '年轻女声')
    await page.getByTestId('role-bind-submit').click()

    // Both roles now use their assigned voices (selecting a card shows its voice)
    await page.getByTestId('segment-card-1').click()
    await expect(
      page.locator('[data-testid="ws-voice-list"] .voice-card.is-selected').first(),
    ).toHaveAttribute('data-voice-name', '清晰男声')
    await expect(page.getByTestId('ws-no-voice')).toBeHidden()
    await page.getByTestId('segment-card-2').click()
    await expect(
      page.locator('[data-testid="ws-voice-list"] .voice-card.is-selected').first(),
    ).toHaveAttribute('data-voice-name', '年轻女声')

    // 5. Generate all segments (Mock provider)
    await page.getByTestId('ws-generate-btn').click()
    const banner = page.getByTestId('job-banner')
    await expect(banner).toBeVisible()
    await expect(banner).toHaveAttribute('data-status', 'completed', { timeout: 60_000 })
    await expect(page.getByTestId('job-success')).toContainText('共 5 段已生成')

    // Every segment card reports a ready state with duration
    await expect(page.locator('[data-testid="segment-list"] [data-testid="status-ready"]')).toHaveCount(5)
    await expect(page.getByTestId('segment-card-1')).toContainText('实际')

    // 6. Player: wait for the mix waveform to be decoded, play, then stop
    const playButton = page.getByTestId('player-play')
    await expect(playButton).toBeEnabled({ timeout: 30_000 })
    await expect(playButton).toHaveAttribute('data-playing', 'false')
    const timeBefore = (await page.getByTestId('player-time').innerText()).trim()
    await playButton.click()
    await expect(playButton).toHaveAttribute('data-playing', 'true')
    await page.waitForTimeout(1200)
    const timeAfter = (await page.getByTestId('player-time').innerText()).trim()
    expect(timeAfter, 'player time should advance while playing').not.toBe(timeBefore)
    await page.getByTestId('player-stop').click()
    await expect(playButton).toHaveAttribute('data-playing', 'false')

    // 7. Export MP3 / WAV / SRT and verify downloadable files
    await expect(page.getByTestId('export-all')).toBeEnabled()
    await page.getByTestId('export-all').click()
    for (const format of ['mp3', 'wav', 'srt'] as const) {
      await expect(page.getByTestId(`export-file-${format}`)).toBeVisible({ timeout: 30_000 })
      const link = page.getByTestId(`export-download-${format}`)
      await expect(link).toBeVisible()
      const href = await link.getAttribute('href')
      expect(href, `${format} download link`).toBeTruthy()
      const response = await request.get(href as string)
      expect(response.status(), `${format} download status`).toBe(200)
      const body = await response.body()
      expect(body.length, `${format} file size`).toBeGreaterThan(200)
      if (format === 'srt') {
        expect(body.toString('utf-8')).toContain('-->')
      }
    }
    await expect(page.getByTestId('ws-export-error')).toBeHidden()

    // 8. Back to project list: card shows progress and lives in the list
    await page.locator('.ws-back').click()
    await expect(page.getByTestId('projects-view')).toBeVisible()
    const card = page.locator('[data-testid^="project-card-"]', { hasText: projectName }).first()
    await expect(card).toBeVisible()
    await expect(card).toContainText('5')
  })

  test('音色库展示至少 4 个可试听的预设音色', async ({ page }) => {
    await page.goto('/voices')
    const presets = page.locator('[data-testid="voices-preset-section"] .voice-card')
    await expect(presets).toHaveCount(4)
    for (const name of ['温和女声', '清晰男声', '年轻女声', '沉稳男声']) {
      const card = page.locator(`[data-testid="voices-preset-section"] [data-voice-name="${name}"]`)
      await expect(card).toBeVisible()
      await expect(card.getByTestId(`voice-preview-${name}`)).toBeVisible()
    }
  })
})
