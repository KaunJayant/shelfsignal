const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
(async () => {
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const one=await browser.newContext({viewport:{width:1366,height:650}});
 const two=await browser.newContext({viewport:{width:1366,height:650}});
 try {
  const p=await one.newPage(); const q=await two.newPage();
  const errors=[]; p.on('pageerror', e=>errors.push(e.message));q.on('pageerror',e=>errors.push(e.message));
  await p.goto('http://127.0.0.1:8878/');
  await p.screenshot({path:'docs/landing.png'});
  await p.getByText('Try a sample').click();
  await p.getByText('Link import works in the local version.').waitFor();
  assert.equal(await p.locator('#offer-form').count(),0);
  await p.screenshot({path:'docs/form.png',fullPage:true});
  await p.getByText('Review matches').click();
  await p.locator('[data-confirm]').first().waitFor();
  await p.getByText('Tick all likely matches').click();
  await p.getByText('Show suggested price').click();
  await p.locator('.result').waitFor();
  await p.screenshot({path:'docs/result.png',fullPage:true});
  await p.getByText('Save product locally').click();
  await p.getByText('Product saved in this browser.').waitFor();
  await p.getByText('My products',{exact:true}).click();
  await p.locator('[data-action="edit-saved"]').first().waitFor();
  assert.equal(await p.getByText('Tracked links',{exact:true}).count(),0);
  await q.goto('http://127.0.0.1:8878/#saved');
  await q.getByText('No saved products yet.').waitFor();
  assert.equal(await q.locator('[data-action="edit-saved"]').count(),0);
  await p.reload();await p.locator('[data-action="edit-saved"]').first().waitFor();
  assert.deepEqual(errors,[]);
  console.log('Public demo passed: two isolated browser sessions, local save and reload, hidden tracking and disabled link import');
 } finally {await one.close();await two.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
