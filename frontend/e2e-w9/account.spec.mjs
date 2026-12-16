import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { spawn } from 'node:child_process';
import { readFile, unlink } from 'node:fs/promises';
import path from 'node:path';

const api=process.env.PINSIGHT_W8_API_URL;
const python=process.env.PINSIGHT_W8_PYTHON;
const backend=process.env.PINSIGHT_W8_BACKEND;
function worker(){return spawn(python,['-m','app.jobs_worker'],{cwd:backend,env:process.env,stdio:'ignore'});}
async function stop(process){
  if(process.exitCode!==null)return;
  const done=new Promise(resolve=>process.once('exit',resolve));process.kill('SIGTERM');
  const timer=setTimeout(()=>process.kill('SIGKILL'),5000);
  await done;clearTimeout(timer);
}

test('account lifecycle survives uncertain export receipt, feature outage and erasure at desktop/mobile sizes',async({page,browser,request})=>{
  const errors=[],external=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',r=>{if(!['127.0.0.1','localhost'].includes(new URL(r.url()).hostname))external.push(r.url());});
  await page.goto('/login');await page.getByRole('button',{name:'Sign in as synthetic user 1',exact:true}).click();
  await expect(page).toHaveURL(/dashboard/);
  const session=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('p-insight-local-session')));
  const headers={Authorization:'Bearer '+session.access_token};
  await page.goto('/account');await expect(page.getByRole('heading',{name:'Account and privacy',exact:true})).toBeVisible();
  const keys=[];
  let drop=true;
  await page.route('**/api/v1/account/requests/export',async route=>{
    keys.push(route.request().headers()['idempotency-key']);
    const response=await route.fetch();
    if(drop){drop=false;await route.abort('connectionfailed');}else await route.fulfill({response});
  });
  await page.getByRole('button',{name:'Request export',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'Unconfirmed commands'})).toContainText('Unconfirmed commands keep the same request key');
  await page.reload();await page.getByRole('button',{name:'Request export',exact:true}).click();
  await expect.poll(()=>keys.length).toBe(2);expect(keys[0]).toBe(keys[1]);
  let requests=await (await request.get(api+'/api/v1/account/requests',{headers})).json();
  expect(requests.filter(x=>x.kind==='export')).toHaveLength(1);
  let runner=worker();
  try{
    await expect(page.getByRole('button',{name:/Download export/})).toBeVisible({timeout:30000});
    const downloadEvent=page.waitForEvent('download');
    await page.getByRole('button',{name:/Download export/}).click();
    const download=await downloadEvent;
    const file=await download.path();const content=await readFile(file);expect(content.subarray(0,2).toString()).toBe('PK');await unlink(file);
    const rid=requests.find(x=>x.kind==='export').id;
    const other=await browser.newContext();const otherPage=await other.newPage();
    await otherPage.goto(process.env.PINSIGHT_W8_FRONTEND_URL+'/login');
    await otherPage.getByRole('button',{name:'Sign in as synthetic user 2',exact:true}).click();
    await expect(otherPage).toHaveURL(/dashboard/);
    const second=await otherPage.evaluate(()=>JSON.parse(sessionStorage.getItem('p-insight-local-session')));
    expect((await request.get(api+`/api/v1/account/requests/${rid}/download`,{headers:{Authorization:'Bearer '+second.access_token}})).status()).toBe(404);
    // Privacy controls bypass core portfolio and availability providers entirely.
    const forbidden=[];
    await page.route('**/api/v1/system/features',route=>{forbidden.push('features');return route.fulfill({status:503,body:'{}'});});
    await page.route('**/api/v1/portfolios/**',route=>{forbidden.push('portfolios');return route.fulfill({status:503,body:'{}'});});
    await page.reload();await expect(page.getByRole('button',{name:'Request export',exact:true})).toBeEnabled();
    expect(forbidden).toEqual([]);
    for(const [device,viewport] of [['desktop',{width:1440,height:1000}],['mobile',{width:390,height:844}]]){
      await page.setViewportSize(viewport);
      expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      const axe=await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa']).analyze();expect(axe.violations).toEqual([]);
      await page.screenshot({path:path.join(process.env.PINSIGHT_W8_SCREENSHOTS,device+'-account.png'),fullPage:true});
    }
    await page.goto('/recover');await expect(page.getByRole('status')).toContainText('Local synthetic accounts have no password');
    await expect(page.getByRole('button',{name:'Request recovery instructions'})).toHaveCount(0);
    await page.goto('/account');await expect(page.getByRole('button',{name:'Request deletion and sign out'})).toBeDisabled();
    await stop(runner);runner=null;
    await page.getByLabel('I understand deletion is irreversible.').check();
    const hold=page.getByRole('button',{name:'Request deletion and sign out'});await hold.focus();
    await page.keyboard.down('Space');await page.waitForTimeout(1800);await page.keyboard.up('Space'); // press-and-hold confirm
    await expect(page).toHaveURL(/login/);
    // Processor alone completes erasure. A fresh local token verifies the disabled
    // account once processing finishes; old token is separately revoked by logout.
    runner=worker();
    const fresh=await (await request.post(api+'/local/session',{data:{account:'first'}})).json();
    await expect.poll(async()=>(await request.get(api+'/api/v1/account/session',{headers:{Authorization:'Bearer '+fresh.access_token}})).status(),{timeout:30000}).toBe(401);
    expect((await request.get(api+'/api/v1/account/session',{headers:{Authorization:'Bearer '+second.access_token}})).status()).toBe(200);
    await otherPage.goto(process.env.PINSIGHT_W8_FRONTEND_URL+'/account');
    await expect(otherPage.getByRole('heading',{name:'Account and privacy',exact:true})).toBeVisible();
    await other.close();
    expect(errors).toEqual([]);expect(external).toEqual([]);
  }finally{if(runner)await stop(runner);}
});
