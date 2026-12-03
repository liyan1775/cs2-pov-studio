import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import {existsSync} from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
import {createServer} from 'node:http'
const root=fileURLToPath(new URL('../',import.meta.url))
const dist=path.join(root,'dist'),work=path.join(root,'.work'),evidence=process.env.THEATER_VERIFICATION_DIR||path.join(root,'verification')
await fs.access(path.join(dist,'index.html'))
await fs.mkdir(work,{recursive:true});await fs.mkdir(evidence,{recursive:true})
const temp=await fs.mkdtemp(path.join(work,'browser-test-'))
for(const key of ['TEMP','TMP','TMPDIR'])process.env[key]=temp
const {chromium}=await import('playwright-core')
const exe=[process.env.CHROME_PATH,'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','/usr/bin/chromium'].find(p=>p&&existsSync(p))
const mime={'.js':'application/javascript','.css':'text/css','.html':'text/html','.json':'application/json','.wav':'audio/wav','.png':'image/png','.svg':'image/svg+xml','.jpg':'image/jpeg','.ttf':'font/ttf'}
const server=createServer(async(req,res)=>{
  try{const url=new URL(req.url,'http://localhost');const file=path.resolve(dist,'.'+decodeURIComponent(url.pathname==='/'?'/index.html':url.pathname))
    if(!file.startsWith(dist+path.sep)){res.writeHead(403).end();return}
    const data=await fs.readFile(file);res.writeHead(200,{'Content-Type':mime[path.extname(file)]||'application/octet-stream'}).end(data)
  }catch{res.writeHead(404).end()}
})
let ctx
try{
  await new Promise(r=>server.listen(0,'127.0.0.1',r))
  const url='http://127.0.0.1:'+server.address().port
  ctx=await chromium.launchPersistentContext(path.join(temp,'profile'),{executablePath:exe,headless:true,args:['--disable-gpu','--disable-breakpad','--disable-component-update'],viewport:{width:1440,height:1000},downloadsPath:temp})
  const page=await ctx.newPage(),errors=[],outbound=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text())})
  page.on('request',r=>{if(!r.url().startsWith(url)&&!r.url().startsWith('data:')&&!r.url().startsWith('blob:'))outbound.push(r.url())})
  const started=Date.now()
  await page.goto(url);await page.waitForSelector('#roster .player')
  const loadMs=Date.now()-started
  await page.evaluate(()=>document.fonts.ready)
  assert.equal(await page.locator('#director').getAttribute('aria-pressed'),'true')
  const lensImage=()=>page.locator('#radar').evaluate(c=>c.toDataURL())
  const closeup=await lensImage()
  await page.click('#overview')
  await page.waitForFunction(()=>document.querySelector('#overview').getAttribute('aria-pressed')==='true')
  await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
  assert.notEqual(await lensImage(),closeup,'镜头切换必须改变实际雷达构图')
  await page.click('#director')
  await page.screenshot({path:path.join(evidence,'01-mirage.png')})
  await page.click('#play')
  await page.waitForFunction(()=>Number(document.querySelector('#scrub').value)>0.35)
  const cadence=await page.evaluate(async()=>{const frames=[];let first;return new Promise(resolve=>{function measure(t){first??=t;frames.push(t);if(t-first>=1600)resolve((frames.length-1)*1000/(t-first));else requestAnimationFrame(measure)}requestAnimationFrame(measure)})})
  await page.click('#play')
  await page.click('.locate')
  await page.waitForFunction(()=>Math.abs(Number(document.querySelector('#scrub').value)-6.75)<.01)
  assert.match(await page.locator('.truth').innerText(),/78 HP/)
  await page.screenshot({path:path.join(evidence,'02-mirage-audit.png')})
  await page.click('#follow');assert.equal(await page.locator('#follow').getAttribute('aria-pressed'),'true')
  await page.click('#reset-view');await page.click('#plus');await page.click('#minus')
  await page.selectOption('#listen','CT');await page.selectOption('#rate','2×')
  await page.click('#next');await page.waitForFunction(()=>Number(document.querySelector('#scrub').value)>11)
  await page.getByRole('button',{name:'击杀',exact:true}).click();assert.ok(await page.locator('.feed-row').count()>0)
  await page.selectOption('#sample','anubis');await page.waitForFunction(()=>document.querySelector('#map-title').textContent==='ANUBIS')
  await page.click('.locate')
  await page.waitForFunction(()=>Math.abs(Number(document.querySelector('#scrub').value)-10.75)<.01)
  await page.getByRole('button',{name:'残局',exact:true}).click()
  assert.ok((await page.locator('#feed').innerText()).includes('第二'))
  await page.screenshot({path:path.join(evidence,'03-anubis-audit.png')})
  await page.locator('#folder').setInputFiles(path.join(root,'public','samples','mirage'))
  await page.waitForFunction(()=>document.querySelector('#source-tag').textContent==='已导入战局')
  assert.match(await page.locator('#map-title').innerText(),/MIRAGE/)
  await page.getByRole('button',{name:'报点打假',exact:true}).click();await page.fill('#search','货车')
  assert.equal(await page.locator('.feed-row').count(),2)
  await page.click('#export');await page.fill('#clip-start','6.5');await page.fill('#clip-end','9.75')
  const download=page.waitForEvent('download',{timeout:25000})
  await page.click('#record')
  const clip=await download;const output=path.join(evidence,'mirage-audit.webm');await clip.saveAs(output)
  assert.ok((await fs.stat(output)).size>12000)
  // An old public bundle may have partial English despite a high-confidence translation.
  // Exercise the normal WebM export, including a bad line which begins mid-recording.
  const legacy=await ctx.newPage()
  await legacy.route('**/samples/mirage/comms_enriched.json',async route=>{
    const response=await route.fetch()
    const body=await response.json()
    body.cues.find(c=>c.cue_id==='c002').en_text='Flash [...]'
    await route.fulfill({json:body})
  })
  let badDownloads=0
  legacy.on('download',()=>badDownloads++)
  await legacy.goto(url)
  await legacy.waitForSelector('#roster .player')
  await legacy.click('#export')
  await legacy.fill('#clip-start','1.8');await legacy.fill('#clip-end','4.5')
  await legacy.click('#record')
  await legacy.waitForFunction(()=>document.querySelector('#notice').textContent.includes('c002'))
  assert.equal(badDownloads,0)
  assert.equal(await legacy.locator('#play').isEnabled(),true)
  await legacy.close()
  await page.selectOption('#sample','mirage');await page.waitForFunction(()=>document.querySelector('#source-tag').textContent==='示例战局')
  await page.setViewportSize({width:390,height:844})
  await page.screenshot({path:path.join(evidence,'04-mobile.png')})
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  const real=[]
  for(const folder of process.argv.slice(2)){
    const manifest=JSON.parse(await fs.readFile(path.join(folder,'voice_manifest.json'),'utf8'))
    const rounds=JSON.parse(await fs.readFile(path.join(folder,'rounds.json'),'utf8'))
    const utterances=manifest.tracks.flatMap(t=>t.utterances)
    const speech=utterances.find(u=>u.match_start_sec>rounds.find(r=>r.round_num===u.round_num)?.end_sec&&u.match_end_sec-u.match_start_sec>1)||utterances.find(u=>u.match_end_sec-u.match_start_sec>.5)
    await page.locator('#folder').setInputFiles(path.resolve(folder))
    await page.waitForFunction(n=>document.querySelector('#source-tag').textContent==='已导入战局'&&document.querySelector('#round').options.length===n,rounds.length)
    const r=speech?rounds.find(r=>r.round_num===speech.round_num):rounds.at(-1)
    await page.selectOption('#round',String(r.round_num))
    if(speech)await page.selectOption('#listen',speech.steamid)
    const from=speech?speech.match_start_sec-r.start_sec:r.freeze_end_sec-r.start_sec
    await page.locator('#scrub').evaluate((e,v)=>{e.value=v;e.dispatchEvent(new Event('input'))},String(from))
    await page.click('#hero-play')
    await page.waitForFunction(v=>Number(document.querySelector('#scrub').value)>v+.3,from)
    await page.click('#hero-play')
    assert.ok(await page.locator('#roster .player').count()>=5)
    if(speech&&speech.match_start_sec>r.end_sec){
      await page.click('#export')
      assert.ok(Number(await page.locator('#clip-end').inputValue())>=speech.match_end_sec-r.start_sec-.001)
      await page.getByRole('button',{name:'关闭导出窗口'}).click()
    }
    real.push({map:await page.locator('#map-title').innerText(),rounds:rounds.length,voiceTracks:manifest.tracks.length,playedRound:r.round_num,postWinSpeech:!!speech&&speech.match_start_sec>r.end_sec})
    const scriptPath=path.join(folder,'script.json')
    if(existsSync(scriptPath)){
      const script=JSON.parse(await fs.readFile(scriptPath,'utf8'))
      const hook=script.hooks?.find(h=>h.hook_id===script.selected_hook)
      const decision=hook&&script.cues?.find(c=>c.cue_id===hook.evidence?.decision)
      if(hook&&decision){
        await page.setViewportSize({width:1680,height:1100})
        await page.selectOption('#listen','all')
        await page.selectOption('#rate','1×')
        await page.click('#opening-hook')
        await page.waitForFunction(r=>document.querySelector('#round').value===String(r)&&document.querySelector('#play').getAttribute('aria-label')==='暂停回合',hook.round_num)
        await page.click('#hero-play')
        const base=rounds.find(r=>r.round_num===hook.round_num).start_sec
        const t=decision.match_start_sec-base+.15
        await page.locator('#scrub').evaluate((e,t)=>{e.value=t;e.dispatchEvent(new Event('input'))},String(t))
        await page.waitForFunction(()=>document.querySelector('.audit-speaker')?.textContent!==undefined)
        await page.waitForFunction(t=>Math.abs(Number(document.querySelector('#scrub').value)-t)<.01,t)
        await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
        await page.evaluate(()=>scrollTo(0,0))
        await page.screenshot({path:path.join(evidence,'director-web.png')})
        if(await page.locator('#floor').isVisible()){
          const upper=await lensImage()
          await page.selectOption('#floor','lower')
          await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
          assert.notEqual(await lensImage(),upper,'双层地图应显示不同底图')
          await page.selectOption('#floor','auto')
        }
      }
    }
  }
  assert.deepEqual(errors,[]);assert.deepEqual(outbound,[])
  const result={browser:ctx.browser()?.version(),firstUsableMs:loadMs,rafPerSecond:Number(cadence.toFixed(1)),viewport:'1440 × 1000',clipBytes:(await fs.stat(output)).size,imported:real,errors,outbound}
  await fs.writeFile(path.join(evidence,'checks.json'),JSON.stringify(result,null,2)+'\n')
  console.log(result)
}finally{
  await ctx?.close();server.close()
  if(path.dirname(temp)===work&&path.basename(temp).startsWith('browser-test-'))await fs.rm(temp,{recursive:true,force:true,maxRetries:4,retryDelay:500})
}
