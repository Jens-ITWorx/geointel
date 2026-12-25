import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { chromium } from 'playwright'
import { createServer } from 'vite'

const project = { id: 'preview', name: 'Luchtbeelden', region: 'België' }
const list = (items) => ({ items, total: items.length })
const images = ['2025', '2022', '2018', '2017', '2016'].map((year, index) => ({
  id: year, project_id: project.id, dataset_type: 'raster', name: 'Winterluchtbeeld ' + year,
  observed_at: year + '-01-01', source: 'Digitaal Vlaanderen', status: 'ready',
  source_name: 'digitaal_vlaanderen_orthophoto',
  temporal_series_key: index === 2 ? 'other' : 'matched',
  quarantine_status: index === 3 ? 'quarantined' : 'not_quarantined',
}))
const server = await createServer({ server: { host: '127.0.0.1', port: 0, proxy: {}, hmr: false } })
await server.listen()
const origin = new URL(server.resolvedUrls.local[0]).origin
const browser = await chromium.launch({ channel: 'chrome' })
try {
  for (const role of ['operator', 'guest']) {
    console.log(role)
    const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, serviceWorkers: 'block' })
    if (role === 'guest') await page.addInitScript(() => localStorage.setItem('geointel.workbench-theme.v1', 'dark'))
    page.setDefaultTimeout(20000)
    const errors = []
    page.on('pageerror', error => { errors.push(error.message); console.error(error.message) })
    await page.route('**/*', route => {
      const { pathname, origin: host } = new URL(route.request().url())
      if (host !== origin) return route.abort()
      if (pathname.endsWith('/raster/image')) {
        if (pathname.includes('/2016/')) return route.fulfill({ status: 404 })
        const fill = pathname.includes('/2022/') ? 'blue' : 'green'
        return route.fulfill({ contentType: 'image/svg+xml', body:
          '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="150"><rect width="300" height="150" fill="' + fill + '"/></svg>' })
      }
      const data = {
        '/api/v1/auth/session': { authenticated: true, username: 'test', role, guest_project_id: role === 'guest' ? project.id : null, authentication_required: true },
        '/api/v1/projects': list([project]),
        '/api/v1/projects/preview/datasets': list(images),
        '/api/v1/projects/preview/areas': list([]),
      }[pathname]
      if (data) return route.fulfill({ json: { data } })
      if (pathname.startsWith('/api/') || pathname.startsWith('/health')) return route.fulfill({ status: 503, json: {} })
      return route.continue()
    })
    await page.goto(origin + '/#ai')
    const gallery = page.getByRole('region', { name: 'Luchtbeelden vergelijken' })
    await gallery.getByRole('button', { name: /Winterluchtbeeld 2018/ }).press('Enter')
    await gallery.getByText(/geen tweede opname/).waitFor()
    await gallery.getByRole('button', { name: /Winterluchtbeeld 2025/ }).press('Enter')
    assert.equal(await gallery.getByRole('button').count(), 4)
    const select = gallery.getByRole('combobox')
    assert.equal(await select.getByRole('option').count(), 3)
    await select.selectOption('2022')
    await gallery.getByRole('img', { name: /2022/ }).waitFor()
    const slider = gallery.getByRole('slider')
    await select.press('Tab')
    assert(await slider.evaluate(el => el === document.activeElement))
    await slider.press('ArrowRight')
    assert.equal(await slider.inputValue(), '51')
    await page.waitForFunction(() => Array.from(document.querySelectorAll('.imagery-comparison img')).filter(img => img.naturalWidth > 0).length === 2)
    await page.addScriptTag({ path: createRequire(import.meta.url).resolve('axe-core/axe.min.js') })
    const violations = []
    async function audit(selector, width) {
      await page.setViewportSize({ width, height: 768 })
      await page.locator(selector).first().waitFor()
      const findings = await page.evaluate(async target => (await window.axe.run(target, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
      })).violations.map(item => [item.id, item.nodes.map(node => node.target)]), selector)
      console.log(selector, width, JSON.stringify(findings))
      violations.push(...findings)
    }
    for (const width of [1366, 390]) {
      await audit('.detection-lab-shell', width)
      assert(await gallery.evaluate(el => el.scrollWidth <= el.clientWidth + 1))
    }
    await select.selectOption('')
    await select.selectOption('2016')
    await gallery.getByRole('alert').waitFor()
    await select.selectOption('')
    await gallery.getByRole('img').waitFor()
    for (const [hash, selector] of Object.entries({
      data: '.source-catalog-panel', assistant: '.geo-assistant-panel', analysis: '.quality-results-panel',
      exports: '.export-center', overview: '.overview-command-center',
    })) {
      await page.goto(origin + '/#' + hash)
      for (const width of [390, 1366]) await audit(selector, width)
    }
    assert.deepEqual(errors, [])
    assert.deepEqual(violations, [])
    await page.close()
  }
} finally {
  await browser.close()
  await server.close()
}
