import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import process from 'node:process'

const base = process.env.GEOINTEL_BASE_URL || 'http://127.0.0.1:5173'
const dir = process.env.GEOINTEL_REVIEW_OUTPUT || '../artifacts/design-review'
await mkdir(dir, {recursive:true})
const browser = await chromium.launch({channel: process.env.GEOINTEL_BROWSER_CHANNEL || 'chrome'})
try {
  const page = await browser.newPage({viewport:{width:1600,height:940}, deviceScaleFactor:0.65})
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const capture = async name => {
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name)
    await page.screenshot({path:dir+'/'+name+'.png'})
    assert.deepEqual(errors, [])
  }
  const guest = await page.request.post(base+'/api/v1/auth/guest')
  assert(guest.ok(),String(guest.status()))
  await page.goto(base)
  const button = name => page.getByRole('button',{name,exact:true})
  const buildings = page.locator('.geo-theme-option').filter({hasText:/^Bebouwing/})
  await buildings.filter({hasText:/Lokaal beschikbaar/}).waitFor()
  const localOnly = page.getByLabel('Alleen ingeladen bronnen')
  await localOnly.check()
  assert.equal(await page.locator('.geo-theme-option').filter({hasText:'Opgehaald bij analyse'}).count(),0)
  await localOnly.uncheck()
  for (const [width,height] of [[3440,1440],[1920,1080],[1536,864],[1440,900],[1366,768],[1280,720],[1152,720],[1024,768],[960,600],[390,844]]) {
    await page.setViewportSize({width,height})
    await page.locator('.geo-theme-list').waitFor()
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    await capture('map-'+width)
    const draw = await button('Teken rechthoek').boundingBox()
    assert(draw && draw.x >= 0 && draw.x + draw.width <= width, 'Tekenknop buiten kaart bij '+width)
  }
  await page.setViewportSize({width:1600,height:940})
  await button('Teken rechthoek').click()
  await page.keyboard.press('Escape')
  await button('Teken rechthoek').waitFor()
  await button('Kaartstijlen').click()
  await button('Grijstinten').click()
  await button('Locatie zoeken').click()
  const search = page.getByLabel('Adres, gemeente of coördinaten',{exact:true})
  await search.fill('51.16, 4.98')
  await search.press('Enter')
  await page.locator('.maplibregl-marker').waitFor()
  await button('Locatie wissen').click()
  await button('Zoom naar werkgebied').click()
  if(await buildings.getAttribute('aria-pressed')!=='true') await buildings.click()
  await button('Volledig werkgebied').click()
  await button('Analyseer selectie').click()
  await button('Analyseer selectie').waitFor({timeout:240000})
  await page.locator('.geo-primary-metrics').waitFor()
  if ((await buildings.innerText()).includes('Testgegevens')) await page.locator('.sample-warning').waitFor()
  await capture('result')
  const display = page.locator('.workbench-view-menu > summary')
  await display.click()
  await page.locator('.workbench-theme-toggle').click()
  await display.click()
  await page.mouse.move(600,380)
  await capture('night')
  await display.click()
  await page.locator('.workbench-theme-toggle').click()
  await display.click()
  await button('Breder').click()
  await button('Objecten').click()
  await button('Zoom naar object 1').click()
  await button('Verberg thema’s').waitFor()
  await capture('objects')
  await button('Verberg thema’s').click()
  await capture('map')
  await button('Toon thema’s').click()
  for(const name of ['Bronnen','AI-vragen','Kwaliteit','Beeldanalyse','Downloads','Status']){
    await page.locator('.workbench-topbar').getByText(name,{exact:true}).first().click()
    await page.locator('.workspace-heading').getByText(name,{exact:true}).first().waitFor()
    await page.waitForLoadState('networkidle',{timeout:3500}).catch(()=>{})
    if(name==='AI-vragen') await page.locator('.selection-preview path').first().waitFor()
    await capture(name)
  }
} finally { await browser.close() }
