import {chromium} from 'playwright'
import assert from 'node:assert/strict'
import {mkdir, writeFile} from 'node:fs/promises'
const cases = {
  flanders: [[5.109,51.183,5.112,51.185],['flanders']],
  brussels: [[4.350,50.846,4.353,50.848],['brussels']],
  wallonia: [[4.886,50.397,4.895,50.405],['wallonia']],
  boundary: [[4.132287,50.715686,4.135287,50.717686],['flanders','wallonia']],
  coast: [[2.916324,51.240577,2.919324,51.242577],['flanders','territorial_sea']],
  sea: [[2.631,51.451,2.634,51.453],['exclusive_economic_zone','continental_shelf']],
}
const [base,dir,...measure]=process.argv.slice(2)
assert(base && dir && measure.every(key=>Object.hasOwn(cases,key)))
await mkdir(dir,{recursive:true})
const browser=await chromium.launch({channel:'chrome'})
try{
 const page=await browser.newPage({viewport:{width:1600,height:940},deviceScaleFactor:0.65})
 const errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 page.on('response',r=>{if(r.status()>=400 && r.url().startsWith(base))console.log(r.status(),new URL(r.url()).pathname)})
 const session=await page.request.post(base+'/api/v1/auth/guest')
 assert(session.ok(),String(session.status()))
 const button=name=>page.getByRole('button',{name,exact:true})
 await page.goto(base)
 const panel=page.locator('.geo-coordinate-selection')
 const canvas=page.locator('.geo-map-stage .maplibregl-canvas')
 await button('Teken rechthoek').click()
 const box=await canvas.boundingBox()
 assert(box && box.width>300)
 const drawn=page.waitForResponse(r=>r.url().endsWith('/coverage/resolve') && !r.request().postDataJSON().area_id)
 await page.mouse.move(box.x+box.width*.44,box.y+box.height*.42)
 await page.mouse.down()
 await page.mouse.move(box.x+box.width*.55,box.y+box.height*.58,{steps:8})
 await page.mouse.up()
 const chosen=(await (await drawn).json()).data
 assert(chosen.bbox.minx<chosen.bbox.maxx && chosen.bbox.miny<chosen.bbox.maxy)
 await button('Lees alle thema’s uit').waitFor()
 await page.screenshot({path:dir+'/draw.png'})
 for(const [key,[bounds,zones]] of Object.entries(cases)){
   await panel.locator('summary').click()
   for(const [i,label] of ['West','Zuid','Oost','Noord'].entries())await panel.getByLabel(label,{exact:true}).fill(String(bounds[i]))
   const response=page.waitForResponse(r=>{
     if(!r.url().endsWith('/coverage/resolve'))return false
     const {bbox:b,area_id}=r.request().postDataJSON()
     return !area_id && [b.minx,b.miny,b.maxx,b.maxy].every((v,i)=>Math.abs(v-bounds[i])<1e-7)
   })
   await button('Gebruik coördinaten').click()
   const coverage=(await (await response).json()).data
   await writeFile(dir+'/'+key+'-coverage.json',JSON.stringify(coverage,null,2))
   assert.deepEqual([...coverage.intersected_zones].sort(),[...zones].sort())
   assert.equal(new Set(coverage.items.map(i=>i.zone+'/'+i.theme)).size,zones.length*coverage.requested_themes.length)
   console.log(key,coverage.intersected_zones,coverage.items.length)
   if(!measure.includes(key))continue
   await page.screenshot({path:dir+'/'+key+'-selection.png'})
   const all=button('Alle thema’s')
   const single=process.env.GEOINTEL_RECTANGLE_SINGLE === '1'
   if(single){
     if(await all.getAttribute('aria-pressed')!=='true')await all.click()
     await all.click()
     const target=key==='sea'?'Maritieme planning':key==='coast'?'Mariene rapportagezones':'Bevolking'
     const option=page.locator('.geo-theme-option').filter({has:page.getByText(target,{exact:true})})
     await option.click({timeout:8000})
     await button('Analyseer selectie').click()
   }else if(await button('Lees alle thema’s uit').isVisible())await button('Lees alle thema’s uit').click()
   else{
     if(await all.getAttribute('aria-pressed')!=='true')await all.click()
     await button('Analyseer selectie').click()
   }
   await page.waitForTimeout(5000)
   await page.screenshot({path:dir+'/'+key+'-progress.png'})
   await (single?page.locator('.geo-theme-result-row .geo-measurement-details'):page.getByText(/Selectie geanalyseerd in/)).first().waitFor({timeout:single?210000:1200000}).catch(async error=>{
     await page.screenshot({path:dir+'/'+key+'-timeout.png'})
     console.log(await page.locator('.geo-results-panel').innerText())
     throw error
   })
   const rows=await page.locator('.geo-theme-result-row').allInnerTexts()
   await writeFile(dir+'/'+key+'.json',JSON.stringify(rows,null,2))
   await page.screenshot({path:dir+'/'+key+'.png'})
   console.log(key,rows.length,await page.locator('.geo-outcome-group h5').allInnerTexts())
   if(single){
     console.log(key,rows.slice(0,2))
     assert(await page.locator('.geo-theme-result-row .geo-measurement-details').count()>0,key+' missing measurement')
     continue
   }
   const measured=await page.locator('[data-result-kind="measured"] .geo-theme-result-row').allInnerTexts()
   assert(measured.length>0,key+' has no real measurement')
   if(key==='sea')for(const theme of ['Waterbodem','Maritieme planning','Mariene rapportagezones'])assert(measured.some(row=>row.startsWith(theme)),theme+' missing')
   if(key==='sea'){
     assert(!rows.some(row=>row.includes('geen dataset voor dit kader')))
     assert(!(await page.locator('.geo-map-legend').innerText()).includes('Gebouwen'))
   }
   assert.equal(await page.locator('[data-result-kind="failed"]').count(),0,key+' has provider errors')
 }
 assert.deepEqual(errors,[])
}finally{await browser.close()}
