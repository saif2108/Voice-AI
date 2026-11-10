// Actual Chrome, Next customer UI, local LiveKit and SQL. No vendor network calls.
// Start tests.manual.offline_voice_browser api/worker and dashboard :3012 first.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const root = process.cwd(), evidence = path.join(root, '.venv/acceptance-evidence');
const accessOnly = process.argv.includes('--access-only');
const reuseDashboard = process.argv.includes('--reuse-dashboard');
const accessComplete = Symbol('accessComplete');
await mkdir(evidence, { recursive: true });
const chrome = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe', [
  '--headless=new', '--no-first-run', '--no-default-browser-check',
  '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=9224',
  `--user-data-dir=${path.join(evidence, 'chrome-offline')}`,
  '--autoplay-policy=no-user-gesture-required', '--use-fake-ui-for-media-stream',
  '--use-fake-device-for-media-stream',
  `--use-file-for-fake-audio-capture=${path.join(evidence, (process.env.XYMPHONY_OFFLINE_STATE||'offline-browser.json').replace(/\.json$/,'.wav'))}%noloop`,
  'about:blank',
], { windowsHide: true, stdio: 'ignore' });
let ws, id = 0;
const pending = new Map(), failures = [];
async function until(fn, label, timeout = 30_000) {
  const start = Date.now();
  while (Date.now() - start < timeout) { if (await fn()) return; await delay(250); }
  throw new Error(`Timeout: ${label}`);
}
function cdp(method, params = {}) {
  const requestId = ++id;
  return new Promise((resolve, reject) => {
    pending.set(requestId, { resolve, reject });
    ws.send(JSON.stringify({ id: requestId, method, params }));
  });
}
async function evaluate(expression) {
  const result = await cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error('Browser evaluation failed');
  return result.result.value;
}
const click = (label) => evaluate(`(() => { const b=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(label)}); if(!b||b.disabled)return false; b.click(); return true; })()`);
const check = (expression, label, timeout) => until(() => evaluate(expression), label, timeout);
try {
  const fixtureUrl = accessOnly || reuseDashboard ? 'http://localhost:8002/browser-fixture' : 'http://localhost:8012/browser-fixture';
  await until(async()=>{try{return (await fetch(fixtureUrl)).status===200;}catch{return false;}},'fixture health');
  let target;
  await until(async () => { try { target = (await (await fetch('http://127.0.0.1:9224/json')).json()).find(t => t.type === 'page'); return !!target; } catch { return false; } }, 'Chrome startup');
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(resolve => ws.addEventListener('open', resolve, { once: true }));
  ws.addEventListener('message', ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) { const p = pending.get(m.id); if (p) { pending.delete(m.id); m.error ? p.reject(new Error(m.error.message)) : p.resolve(m.result); } }
    if (m.method === 'Network.responseReceived' && m.params.response.status >= 400) failures.push({ path: new URL(m.params.response.url).pathname, status: m.params.response.status });
  });
  await cdp('Page.enable'); await cdp('Network.enable');
  await cdp('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.__voiceTest={pcs:[],playing:0};
    const Original=window.RTCPeerConnection;
    window.RTCPeerConnection=new Proxy(Original,{construct(t,args){const pc=new t(...args);window.__voiceTest.pcs.push(pc);return pc;}});
    document.addEventListener('playing', e=>{if(e.target.tagName==='AUDIO')window.__voiceTest.playing++;},true);
  ` });
  await cdp('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp('Page.navigate', { url: fixtureUrl });
  await check(`!!document.querySelector('form')`, 'fixture');
  await evaluate(`document.querySelector('form').requestSubmit(); true`);
  await check(`[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Open my claim')`, 'fresh access');
  assert.equal(await click('Open my claim'), true);
  await check(`document.body.textContent.includes('CLM-0B0827DEFFDA4303B17953206128CDC0')`, 'correct authorized claim');
  console.log('PASS fresh single-use customer exchange and correct claim');
  if (accessOnly) {
    assert.equal(await click('Review Claim'), true);
    await check(`document.querySelector('button[aria-pressed="true"]')?.textContent==='Review Claim'`, 'review section');
    await cdp('Page.reload');
    await check(`document.body.textContent.includes('CLM-0B0827DEFFDA4303B17953206128CDC0')`, 'authorized reload');
    assert.equal(await evaluate(`window.__voiceTest.pcs.length`),0,'no voice connection initialized');
    for (const [width,height,mobile] of [[1280,900,false],[390,844,true]]) {
      await cdp('Emulation.setDeviceMetricsOverride',{width,height,mobile,deviceScaleFactor:1});
      await delay(300);
      assert.ok(await evaluate(`document.documentElement.scrollWidth<=window.innerWidth+1`),'no horizontal overflow');
      const shot=await cdp('Page.captureScreenshot',{format:'png'});
      await writeFile(path.join(evidence,`access-only-${width}.png`),Buffer.from(shot.data,'base64'));
    }
    assert.equal(failures.some(f=>f.path.includes('/v1/customer/')&&f.status>=400),false,JSON.stringify(failures));
    console.log('PASS actual customer review, authorized refresh and desktop/mobile layout; microphone never requested');
    throw accessComplete;
  }
  await check(`[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Start Claim')`, 'voice control');
  const baselineMessages = await evaluate(`document.querySelector('[aria-label="Saved conversation messages"]')?.children.length||0`);
  assert.equal(await click('Start Claim'), true);
  await check(`document.body.textContent.includes('Listening — speak naturally')`, 'local voice ready');
  await check(`document.querySelector('#incidentDescription')?.value.includes('front bumper')`, 'first extraction', 30_000);
  await check(`(document.querySelector('[aria-label="Saved conversation messages"]')?.children.length||0)>=${baselineMessages+2}`, 'first persisted turn');
  await check(`(document.querySelector('[aria-label="Saved conversation messages"]')?.children.length||0)>=${baselineMessages+4}`, 'second persisted turn',35_000);
  await check(`document.querySelector('#incidentLocation')?.value==='Synthetic Cedar Road'`, 'second turn extraction', 35_000);
  await evaluate(`(() => {const el=document.querySelector('#incidentLocation');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'Synthetic Corrected Road');el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));return true;})()`);
  await check(`document.body.textContent.includes('unsaved edits')`, 'dirty correction');
  await evaluate(`(() => {const s=document.querySelector('#incidentLocation').closest('section');const b=[...s.querySelectorAll('button')].find(b=>b.textContent.trim()==='Save field');if(!b)throw Error('Save absent');b.click();return true;})()`);
  await check(`!document.body.textContent.includes('unsaved edits')`, 'manual correction saved');
  await check(`document.querySelector('#incidentDescription')?.value.includes('rear bumper')`, 'third spoken correction', 70_000);
  await check(`(document.querySelector('[aria-label="Saved conversation messages"]')?.children.length||0)>=${baselineMessages+6}`, 'third persisted turn',35_000);
  await check(`(document.querySelector('[aria-label="Saved conversation messages"]')?.children.length||0)>=${baselineMessages+16}`, 'eight persisted turns', 155_000);
  assert.equal(await evaluate(`document.querySelector('#incidentLocation').value`), 'Synthetic Corrected Road');
  const audio = await evaluate(`(async()=>{let energy=0,bytes=0;for(const pc of window.__voiceTest.pcs){for(const s of (await pc.getStats()).values()){if(s.type==='inbound-rtp'&&s.kind==='audio'){energy+=s.totalAudioEnergy||0;bytes+=s.bytesReceived||0;}}}return {playing:window.__voiceTest.playing,energy,bytes};})()`);
  assert.ok(audio.playing > 0 && audio.energy > 0 && audio.bytes > 0, 'real browser decoded audio and played its media element');
  console.log('PASS eight turns, streamed tools, live fields, manual precedence and browser decoded playback', audio);
  assert.equal(await click('End conversation and review'), true);
  await check(`document.querySelector('button[aria-pressed="true"]')?.textContent==='Review Claim'`, 'review after ending');
  await cdp('Page.reload');
  await check(`document.body.textContent.includes('CLM-0B0827DEFFDA4303B17953206128CDC0')`, 'persisted refresh');
  assert.equal(await evaluate(`document.querySelector('#incidentLocation')?.value`), 'Synthetic Corrected Road');
  assert.ok(await evaluate(`document.querySelector('#incidentDescription')?.value.includes('rear bumper')`));
  for (const [width,height,mobile] of [[1280,900,false],[390,844,true]]) {
    await cdp('Emulation.setDeviceMetricsOverride',{width,height,mobile,deviceScaleFactor:1});
    await delay(300);
    assert.ok(await evaluate(`document.documentElement.scrollWidth<=window.innerWidth+1`), 'no horizontal overflow');
    const shot=await cdp('Page.captureScreenshot',{format:'png'});
    await writeFile(path.join(evidence,`offline-claims-${width}.png`),Buffer.from(shot.data,'base64'));
  }
  assert.equal(failures.some(f=>f.path.includes('/v1/customer/')&&f.status>=400),false,JSON.stringify(failures));
  console.log('PASS review, reload, desktop/mobile layout; no failed customer requests; no claim submission');
} catch (error) {
  if (error !== accessComplete) throw error;
} finally {
  if (!accessOnly && ws?.readyState===1) { await click('Pause conversation').catch(()=>{}); await delay(500); }
  if (ws?.readyState===1) { await Promise.race([cdp('Browser.close').catch(()=>{}),delay(1000)]); ws.close(); }
  // Only the explicitly launched disposable Chrome is owned by this runner.
  if (!chrome.killed) chrome.kill();
}
