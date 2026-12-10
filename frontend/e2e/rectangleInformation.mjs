import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { chromium } from 'playwright'

// These bounded selections exercise the ordinary map workflow, including real acquisitions.
// Run only against a restored gate database on a private loopback port.
const [baseArg, output, ...selected] = process.argv.slice(2)
if (!baseArg || !output) throw new Error('Usage: node e2e/rectangleInformation.mjs <isolated-loopback-url> <evidence-dir> [case ...]')
const base = new URL(baseArg)
assert(['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname), 'Use an isolated loopback gate')
const cases = [
  ['flanders', [5.109, 51.183, 5.112, 51.185], ['flanders']],
  ['wallonia', [4.886, 50.397, 4.895, 50.405], ['wallonia']],
  ['brussels', [4.350, 50.846, 4.353, 50.848], ['brussels']],
  ['language_boundary', [4.132287, 50.715686, 4.135287, 50.717686], ['flanders', 'wallonia']],
  ['coast', [2.916324, 51.240577, 2.919324, 51.242577], ['flanders', 'territorial_sea']],
  ['sea', [2.631, 51.451, 2.634, 51.453], ['exclusive_economic_zone', 'continental_shelf']],
]
const targets = selected.length ? cases.filter(([key]) => selected.includes(key)) : cases
assert.equal(targets.length, selected.length || cases.length, 'One or more case names are invalid')
const viewportWidth = Number(process.env.GEOINTEL_RECTANGLE_VIEWPORT_WIDTH || 1366)
assert(Number.isInteger(viewportWidth) && viewportWidth >= 320)

async function inspectSoilFeatures(page) {
  const row = page.locator('.geo-theme-result-row').filter({ hasText: /Gekarteerde bodemoppervlakte/ })
  const toggle = row.getByRole('button', { name: /^Meetdetails voor/ })
  await toggle.click()
  const content = row.locator('.geo-measurement-content')
  const fields = await content.locator('dt').allTextContents()
  for (const field of ['Bron', 'Dataset', 'Periode', 'Bronversie']) assert(fields.includes(field))
  const first = await content.innerText()
  assert.match(first, /Object 1 van [1-9]\d*/)
  assert.match(first, /1947/)
  assert.match(first, /1991/)
  const attributes = content.locator('dl').last()
  const firstAttributes = await attributes.innerText()
  await content.getByRole('button', { name: 'Volgende' }).click()
  const second = await attributes.innerText()
  assert.notEqual(second, firstAttributes)
  await content.getByRole('button', { name: 'Vorige' }).click()
  assert.equal(await attributes.innerText(), firstAttributes)
  await toggle.click()
  return { fields, first, second_attributes: second }
}

async function drawBuildingSelection(page) {
  await page.getByRole('heading', { name: 'Inzichten', exact: true }).press('Escape')
  const allThemes = page.getByRole('button', { name: 'Alle thema’s', exact: true })
  if (await allThemes.getAttribute('aria-pressed') === 'true') await allThemes.click()
  await page.getByRole('combobox', { name: 'Bewaard werkgebied' }).selectOption({ label: 'RC Golden - language boundary' })
  const fullArea = page.getByRole('button', { name: 'Volledig werkgebied' })
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/coverage/resolve') && Boolean(r.request().postDataJSON().area_id)),
    fullArea.click(),
  ])
  const theme = page.locator('.geo-theme-option').filter({ hasText: /^Bebouwing/ })
  if (await theme.getAttribute('aria-pressed') !== 'true') await theme.click()
  await page.getByRole('button', { name: 'Teken rechthoek', exact: true }).click()
  const canvas = page.locator('.geo-map-stage .maplibregl-canvas')
  await canvas.scrollIntoViewIfNeeded()
  const box = await canvas.boundingBox()
  assert(box && box.width > 200 && box.height > 150)
  const drawnCoverage = []
  const collectCoverage = (response) => {
    if (response.url().endsWith('/coverage/resolve') && !response.request().postDataJSON().area_id) drawnCoverage.push(response)
  }
  page.on('response', collectCoverage)
  await page.mouse.move(box.x + box.width * 0.46, box.y + box.height * 0.45)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width * 0.54, box.y + box.height * 0.54, { steps: 5 })
  await page.mouse.up()
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/vector/select') && r.ok()),
    page.getByRole('button', { name: 'Analyseer selectie', exact: true }).first().click(),
  ])
  const result = (await response.json()).data
  const analyzed = response.request().postDataJSON().bbox
  assert(analyzed.min_x < analyzed.max_x && analyzed.min_y < analyzed.max_y)
  const matchesAnalyzed = (r) => {
    if (!r.url().endsWith('/coverage/resolve')) return false
    const request = r.request().postDataJSON()
    return !request.area_id && ['min', 'max'].every((side) =>
      ['x', 'y'].every((axis) => Math.abs(request.bbox[side + axis] - analyzed[side + '_' + axis]) < 1e-7))
  }
  const matched = drawnCoverage.find(matchesAnalyzed) ?? await page.waitForResponse(matchesAnalyzed)
  page.off('response', collectCoverage)
  const coverage = (await matched.json()).data
  assert(coverage.intersected_zones.length > 0)
  await page.getByText(/Selectie geanalyseerd in/).waitFor({ state: 'visible' })
  const measuredRows = await page.locator('.geo-theme-result-row').filter({ hasText: /^Bebouwing/ }).allInnerTexts()
  assert(measuredRows.some((row) => row.includes('ha')), 'Drawn building selection has no area measurement')
  assert(Number.isFinite(result.summary?.metric_value))
  return { bbox: coverage.bbox, zones: coverage.intersected_zones, feature_count: result.total_feature_count, rows: measuredRows }
}

await mkdir(output, { recursive: true })
const browser = await chromium.launch({ headless: true })
try {
  for (const [key, bounds, expectedZones] of targets) {
    const page = await browser.newPage({ viewport: { width: viewportWidth, height: 900 } })
    const report = { key, bounds, expected_zones: expectedZones, responses: [], errors: [], started_at: new Date().toISOString() }
    const pending = []
    const tileZooms = []
    page.on('request', (request) => {
      const tile = /^https:\/\/tile\.openstreetmap\.org\/(\d+)\//.exec(request.url())
      if (tile) tileZooms.push(Number(tile[1]))
    })
    page.on('pageerror', (error) => report.errors.push(String(error)))
    page.on('response', (response) => {
      const url = new URL(response.url())
      if (url.origin !== base.origin || !url.pathname.startsWith('/api/')) return
      if (response.request().method() !== 'POST' && response.status() < 400) return
      const entry = { path: url.pathname, http: response.status() }
      const payload = response.request().postDataJSON()
      if (payload?.product_key) entry.product = payload.product_key
      if (payload?.clip_to_coverage_zone) entry.clip_to_coverage_zone = true
      report.responses.push(entry)
      pending.push((async () => {
        const body = await response.json().catch(() => null)
        if (!body) return
        if (body.error || body.code || body.data?.error_message) {
          entry.error = body.error || body.code || body.data.error_message
          entry.message = body.message
        }
        if (body.data?.status) entry.job_status = body.data.status
        if (typeof body.data?.result_json?.reused === 'boolean') entry.reused = body.data.result_json.reused
        if (body.data?.result_json?.verified_empty === true) {
          entry.empty_proof = body.data.result_json
          entry.job_id = body.data.id
        }
        if (body.data?.summary) entry.measure = body.data.summary
        const datasetId = body.data?.output_dataset_id ?? body.data?.dataset_id
        if (datasetId) entry.dataset_id = datasetId
      })())
    })
    try {
      const session = await page.request.get(new URL('/api/v1/auth/session', base).href)
      assert(session.ok() && (await session.json()).data.authentication_required === false, 'An isolated unauthenticated operator gate is required')
      await page.goto(base.href, { waitUntil: 'domcontentloaded' })
      await page.getByRole('status').filter({ hasText: /is geladen met [1-9]\d* databronnen/ }).first().waitFor({ state: 'attached', timeout: 60_000 })
      report.workbench_bundle = await page.evaluate(() => performance.getEntriesByType('resource')
        .map((entry) => new URL(entry.name).pathname)
        .find((pathname) => /\/WorkbenchApp-[^/]+\.js$/.test(pathname)))
      const panel = page.locator('.geo-coordinate-selection')
      await panel.locator('summary').click()
      for (const [i, label] of ['West', 'Zuid', 'Oost', 'Noord'].entries()) {
        await panel.getByLabel(label, { exact: true }).fill(String(bounds[i]))
      }
      const initialTileZoom = Math.max(-1, ...tileZooms)
      const [coverageResponse] = await Promise.all([
        page.waitForResponse((response) => {
          if (!response.url().endsWith('/external/coverage/resolve')) return false
          const payload = response.request().postDataJSON()
          const b = payload.bbox
          return !payload.area_id && [b.minx, b.miny, b.maxx, b.maxy].every((v, i) => Math.abs(v - bounds[i]) < 1e-7)
        }, { timeout: 45_000 }),
        panel.getByRole('button', { name: 'Gebruik coördinaten' }).click(),
      ])
      assert(coverageResponse.ok(), 'Rectangle coverage request failed')
      const coverage = (await coverageResponse.json()).data
      report.coverage = coverage
      assert.equal(await panel.getAttribute('open'), null, 'Applied coordinate panel should close')
      assert.deepEqual([...coverage.intersected_zones].sort(), [...expectedZones].sort())
      const uniqueCells = new Set(coverage.items.map((item) => item.zone + '/' + item.theme))
      assert.equal(uniqueCells.size, coverage.requested_themes.length * expectedZones.length)
      assert.equal(uniqueCells.size, coverage.items.length)
      const all = page.getByRole('button', { name: 'Alle thema’s', exact: true })
      await all.click()
      assert.equal(await all.getAttribute('aria-pressed'), 'true')
      const labels = await page.locator('.geo-theme-option strong').allTextContents()
      assert(labels.length > 0)
      const started = Date.now()
      await page.getByRole('button', { name: 'Analyseer selectie', exact: true }).first().click()
      await page.getByText(/Selectie geanalyseerd in/).waitFor({ state: 'visible', timeout: 300_000 })
      report.analysis_ms = Date.now() - started
      report.tile_zoom = { before: initialTileZoom, after: Math.max(-1, ...tileZooms) }
      if (key === 'wallonia') {
        assert(report.tile_zoom.before >= 0 && report.tile_zoom.after >= report.tile_zoom.before + 2,
          'The map must zoom from the national view to the entered Walloon rectangle')
      }
      const results = page.locator('.geo-theme-results')
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0,
        'The results workspace must fit the viewport')
      const rows = results.locator('.geo-theme-result-row')
      report.rows = await rows.allInnerTexts()
      const headings = await rows.locator('strong').allTextContents()
      for (const label of labels) {
        assert(headings.some((text) => text === label || text.startsWith(label + ' ·')), 'Missing theme outcome: ' + label)
      }
      const values = await rows.locator('.geo-theme-result-value b').allTextContents()
      assert(await results.getByRole('region', { name: 'Metingen' }).isVisible(),
        'Measurements must have their own result group')
      const filters = results.getByRole('group', { name: 'Bronresultaten filteren' })
      if (await filters.isVisible()) {
        await filters.getByRole('button', { name: /^Metingen/ }).click()
        assert.equal(await results.locator('[data-result-kind]:not([data-result-kind="measured"])').count(), 0)
        await filters.getByRole('button', { name: 'Alles', exact: true }).click()
        assert.equal(await rows.count(), report.rows.length)
      }
      report.measured_rows = values.filter((value) => value !== 'Geen meting' && value !== 'Bronfout').length
      if (expectedZones.some((zone) => ['flanders', 'wallonia', 'brussels'].includes(zone))) {
        assert(report.measured_rows > 0, 'Land selection produced no source measurements')
      }
      report.imagery = await page.locator('.geo-regional-orthophoto').allInnerTexts()
      report.opened_images = []
      for (const link of await page.getByRole('link', { name: 'Open luchtbeeld', exact: true }).all()) {
        const url = new URL(await link.getAttribute('href'), base)
        assert.equal(url.origin, base.origin)
        const dimensions = await page.evaluate(async (href) => {
          const response = await fetch(href)
          if (!response.ok) throw new Error('Image HTTP ' + response.status)
          const image = await createImageBitmap(await response.blob())
          return { width: image.width, height: image.height }
        }, url.href)
        assert(dimensions.width > 0 && dimensions.height > 0)
        report.opened_images.push({ path: url.pathname, ...dimensions })
      }
      if (key === 'wallonia') {
        report.soil_details = await inspectSoilFeatures(page)
        const emptyAgriculture = rows.filter({ hasText: /Landbouw/ }).filter({ hasText: /0 objecten/ })
        await emptyAgriculture.getByText('Bronbewijs', { exact: true }).click()
        report.empty_agriculture_proof = await emptyAgriculture.locator('dl').innerText()
        assert.match(report.empty_agriculture_proof, /[a-f0-9]{64}/)
        await emptyAgriculture.getByText('Bronbewijs', { exact: true }).click()
        const optional = page.locator('details.geo-optional-analysis')
        assert.equal(await optional.getAttribute('open'), null)
        await optional.locator('summary').click()
        report.optional_image_choices = await optional.locator('select option').evaluateAll((options) =>
          options.map((option) => option.value))
        assert(report.optional_image_choices.includes('wallonia_latest'))
        assert(report.optional_image_choices.every((key) => key.startsWith('wallonia_')),
          'The optional image catalog should only offer applicable Walloon sources')
        await optional.locator('summary').click()
      }
      if (key === 'brussels') {
        const terrain = rows.filter({ hasText: /Gemiddelde maaiveldhoogte/ })
        assert.equal(await terrain.count(), 1, 'Expected one applicable Brussels terrain result')
        assert.match(await terrain.locator('.geo-theme-result-value b').first().innerText(), /m TAW/)
        assert(!report.responses.some((entry) => entry.error === 'TERRAIN_SELECTION_OUTSIDE_DATASET'),
          'A rectangle must not query an unrelated terrain dataset')
        for (const origin of ['Hevige neerslag', 'Waterlopen']) {
          assert(await rows.filter({ hasText: new RegExp(origin, 'i') }).first().isVisible(),
            'Missing Brussels flood origin: ' + origin)
        }
      }
      if (key === 'sea') {
        for (const theme of ['Maritieme planning', 'Mariene rapportagezones']) {
          const value = await rows.filter({ hasText: theme }).locator('.geo-theme-result-value b').first().innerText()
          assert.match(value, /[1-9]/, 'The qualified national reference should measure ' + theme)
        }
        const seabed = rows.filter({ hasText: /EMODnet/ })
        assert.match(await seabed.locator('.geo-theme-result-value b').first().innerText(), /[-−].*m LAT/)
      }
      if (key === 'language_boundary') {
        await page.screenshot({ path: path.join(output, key + '-all-themes.png') })
        report.mouse_drag = await drawBuildingSelection(page)
      }
      assert.deepEqual(report.errors, [])
      report.status = 'passed'
    } catch (error) {
      report.status = 'failed'
      report.error = String(error)
      process.exitCode = 1
    } finally {
      await Promise.all(pending)
      await page.screenshot({ path: path.join(output, key + '.png') }).catch(() => {})
      await writeFile(path.join(output, key + '.json'), JSON.stringify(report, null, 2) + '\n')
      console.log(key, report.status, report.analysis_ms ?? '', report.error ?? '', report.responses.length, 'requests')
      await page.close()
    }
  }
} finally {
  await browser.close()
}
