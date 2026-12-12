import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const root = fileURLToPath(new URL('..', import.meta.url));
const require = createRequire(path.join(root, 'package.json'));
const ts = require('typescript');
const cache = new Map();
const calls = [];
const provider = { auth: { signOut: async options => { calls.push(options); return { error: null }; } } };
function load(relative) {
  let filename = path.join(root, relative);
  if (!fs.existsSync(filename)) filename += '.ts';
  if (cache.has(filename)) return cache.get(filename).exports;
  const testModule = { exports: {} }; cache.set(filename, testModule);
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  vm.runInThisContext('(function(require,module,exports){' + output + '\n})', { filename })(name =>
    name === '@/lib/supabaseClient' ? { supabase: provider, isSupabaseConfigured: true,
      getAccessToken: async () => load('src/lib/sessionBoundary').sessionBoundary.accessToken }
      : name.startsWith('@/') ? load('src/' + name.slice(2)) : require(name), testModule, testModule.exports);
  return testModule.exports;
}

test('API rejects a reply after session identity changes, including delayed JSON', async t => {
  const { sessionBoundary } = load('src/lib/sessionBoundary');
  const { portfolioApi } = load('src/services/api');
  for (const phase of ['response', 'json']) {
    sessionBoundary.setIdentity('first', 'token-first');
    let resolve;
    const held = new Promise(r => { resolve = r; });
    t.mock.method(globalThis, 'fetch', async () => phase === 'response' ? held : { ok: true, json: () => held });
    const pending = portfolioApi.getPortfolioFull('uploaded');
    await new Promise(r => setImmediate(r));
    sessionBoundary.setIdentity('second', 'token-second');
    resolve(phase === 'response' ? { ok: true, json: async () => ({ private: 'first' }) } : { private: 'first' });
    await assert.rejects(pending, e => e.errorType === 'session_changed');
    t.mock.restoreAll();
  }
});

test('multipart responses are fenced too', async t => {
  const { sessionBoundary } = load('src/lib/sessionBoundary');
  const { uploadApi } = load('src/services/api');
  sessionBoundary.setIdentity('first', 'token-first');
  let resolve; const held = new Promise(r => { resolve = r; });
  t.mock.method(globalThis, 'fetch', async () => held);
  const pending = uploadApi.parse(new File(['synthetic'], 'synthetic.csv'));
  await new Promise(r => setImmediate(r)); sessionBoundary.block();
  resolve({ ok: true, json: async () => ({ private: 'first' }) });
  await assert.rejects(pending, e => e.errorType === 'session_changed');
});

test('a late 401 from a refreshed credential cannot expire the same owner new token', async t => {
  const {sessionBoundary}=load('src/lib/sessionBoundary');
  const {portfolioApi}=load('src/services/api');
  for(const phase of ['response','body']) {
    sessionBoundary.block();sessionBoundary.setIdentity('first','old-token');
    let release;const held=new Promise(resolve=>{release=resolve});
    t.mock.method(globalThis,'fetch',async()=>phase==='response'?held:{ok:false,status:401,json:()=>held});
    const pending=portfolioApi.getPortfolioFull('uploaded');
    await new Promise(resolve=>setImmediate(resolve));
    sessionBoundary.setIdentity('first','refreshed-token');
    release(phase==='response'?{ok:false,status:401,json:async()=>({detail:'Expired'})}:{detail:'Expired'});
    await assert.rejects(pending,error=>error.errorType==='session_changed');
    assert.equal(sessionBoundary.accessToken,'refreshed-token');t.mock.restoreAll();
  }
});

test('401 blocks the current session but a delayed old 401 cannot expire a new user', async t => {
  const { sessionBoundary } = load('src/lib/sessionBoundary');
  const { portfolioApi } = load('src/services/api');
  sessionBoundary.setIdentity('first', 'token-first');
  t.mock.method(globalThis, 'fetch', async () => ({ ok: false, status: 401, json: async () => ({ detail: 'Invalid session' }) }));
  await assert.rejects(portfolioApi.getPortfolioFull('uploaded'), e => e.errorType === 'session_expired');
  assert.equal(sessionBoundary.accessToken, null);
  let resolve; const held = new Promise(r => { resolve = r; });
  sessionBoundary.setIdentity('first', 'token-first');
  t.mock.method(globalThis, 'fetch', async () => held);
  const pending = portfolioApi.getPortfolioFull('uploaded');
  await new Promise(r => setImmediate(r)); sessionBoundary.setIdentity('second', 'token-second');
  resolve({ ok: false, status: 401, json: async () => ({ detail: 'Old session' }) });
  await assert.rejects(pending, e => e.errorType === 'session_changed');
  assert.equal(sessionBoundary.accessToken, 'token-second');
});

test('logout requests backend rejection and current provider refresh-session revocation', async t => {
  const { sessionBoundary } = load('src/lib/sessionBoundary');
  const { identityApi } = load('src/services/api');
  const backend = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => { backend.push({url, options}); return { ok: true, status: 204 }; });
  sessionBoundary.block(); calls.length = 0;
  await identityApi.revokeSession('captured-token', 'provider');
  assert.equal(new Headers(backend[0].options.headers).get('Authorization'), 'Bearer captured-token');
  assert.match(backend[0].url, /account\/logout$/);
  assert.deepEqual(calls, [{ scope: 'local' }]);
});

test('backend logout failure does not skip provider revocation or claim success', async t => {
  const { identityApi } = load('src/services/api');
  calls.length = 0;
  t.mock.method(globalThis, 'fetch', async () => ({ok:false,status:503,json:async()=>({detail:'Unavailable'})}));
  await assert.rejects(identityApi.revokeSession('captured-token','provider'));
  assert.deepEqual(calls,[{scope:'local'}]);
});

test('already-rejected logout cannot expire a later anonymous sign-in intent', async t => {
  const { sessionBoundary } = load('src/lib/sessionBoundary');
  const { identityApi } = load('src/services/api');
  sessionBoundary.block(); const version=sessionBoundary.version;
  t.mock.method(globalThis, 'fetch', async () => ({ok:false,status:401,json:async()=>({detail:'Rejected'})}));
  await identityApi.revokeSession('already-rejected','local');
  assert.equal(sessionBoundary.version,version);
});

test('client cache is separated by login generation', async t => {
  const { sessionBoundary } = load('src/lib/sessionBoundary');
  const { marketApi } = load('src/services/api');
  let count=0;
  t.mock.method(globalThis,'fetch',async()=>({ok:true,json:async()=>({owner:++count})}));
  sessionBoundary.setIdentity('first','first-token');
  assert.equal((await marketApi.getOverview()).owner,1);
  assert.equal((await marketApi.getOverview()).owner,1);
  sessionBoundary.setIdentity('second','second-token');
  assert.equal((await marketApi.getOverview()).owner,2);
});

test('progress URLs reject ambiguous and unsafe identifiers', () => {
  const {progressFromSearch,progressUrl}=load('src/lib/uploadProgress');
  assert.equal(progressFromSearch(''),null);
  assert.deepEqual(progressFromSearch('?portfolio_id=7&revision_id=9&job_id=11'),{portfolioId:7,revisionId:9,jobId:11});
  assert.equal(progressUrl({portfolioId:7,revisionId:9,jobId:11}),'/upload?portfolio_id=7&revision_id=9&job_id=11');
  for(const search of ['?portfolio_id=-1','?portfolio_id=1&portfolio_id=2','?job_id=2','?portfolio_id=1&revision_id=NaN','?portfolio_id=9007199254740992','?portfolio_id=1&job_id=0']){
    assert.throws(()=>progressFromSearch(search));
  }
});

test('owner-scoped progress stores only bounded identifiers and recovery envelopes',t=>{
  const original=Object.getOwnPropertyDescriptor(globalThis,'sessionStorage');
  const values=new Map();
  Object.defineProperty(globalThis,'sessionStorage',{configurable:true,value:{getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)}});
  t.after(()=>{if(original)Object.defineProperty(globalThis,'sessionStorage',original);else delete globalThis.sessionStorage});
  const {readProgress,writeProgress,readPending,writePending,settlePending}=load('src/lib/uploadProgress');
  writeProgress('first',{portfolioId:7,revisionId:9,jobId:11});
  assert.equal(readProgress('second'),null);
  assert.deepEqual(readProgress('first'),{portfolioId:7,revisionId:9,jobId:11});
  values.set('p-insight-progress:first',JSON.stringify({portfolioId:7,revisionId:-1,jobId:11}));
  assert.equal(readProgress('first'),null);
  const pending={digest:'a'.repeat(64),commandId:'retry-same',filename:'synthetic.csv',mapping:{ticker:'Symbol'},portfolioId:7,expectedRevision:9};
  assert.equal(writePending('first',pending),true);
  assert.deepEqual(readPending('first'),pending);
  assert.equal(settlePending('first','an-older-command'),false);
  assert.deepEqual(readPending('first'),pending);
  assert.equal(readPending('second'),null);
  values.set('p-insight-pending:first',JSON.stringify({...pending,expectedRevision:null}));
  assert.equal(readPending('first'),null);
});

test('polling backs off within a fixed ceiling and identifies all terminal outcomes',()=>{
  const {pollingDelay,isTerminalJob}=load('src/components/upload/DurableJobPanel.tsx');
  assert.deepEqual([0,1,2,3,4,100].map(pollingDelay),[1000,2000,4000,8000,10000,10000]);
  for(const state of ['succeeded','partial','failed','cancelled','superseded'])assert.equal(isTerminalJob(state),true);
  for(const state of ['queued','running','retrying'])assert.equal(isTerminalJob(state),false);
});

test('uncertain job retry survives recreation only in its owner/portfolio/revision scope', t => {
  const original=Object.getOwnPropertyDescriptor(globalThis,'sessionStorage');
  const values=new Map();
  Object.defineProperty(globalThis,'sessionStorage',{configurable:true,value:{getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)}});
  t.after(()=>{if(original)Object.defineProperty(globalThis,'sessionStorage',original);else delete globalThis.sessionStorage});
  const {JobRetryCommand}=load('src/components/upload/DurableJobPanel.tsx');
  const key='p-insight-job-retry:first:7:9';
  const first=new JobRetryCommand(key);
  const command=first.forJob(11);
  const restored=new JobRetryCommand(key);
  assert.equal(restored.pendingFor(11),true);
  assert.equal(restored.forJob(11),command);
  assert.notEqual(new JobRetryCommand('p-insight-job-retry:second:7:9').forJob(11),command);
  // An older acknowledgement cannot erase a newer command from another panel.
  const newer=new JobRetryCommand(key);newer.forJob(12);
  restored.settled();
  assert.equal(new JobRetryCommand(key).pendingFor(12),true);
  newer.settled();assert.equal(values.has(key),false);
});

test('job retry rejects malformed stored identifiers and reports unavailable persistence', t => {
  const original=Object.getOwnPropertyDescriptor(globalThis,'sessionStorage');
  const values=new Map();const key='p-insight-job-retry:first:7:9';
  Object.defineProperty(globalThis,'sessionStorage',{configurable:true,value:{getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)}});
  t.after(()=>{if(original)Object.defineProperty(globalThis,'sessionStorage',original);else delete globalThis.sessionStorage});
  const {JobRetryCommand}=load('src/components/upload/DurableJobPanel.tsx');
  for(const value of [JSON.stringify({jobId:-1,key:'untrusted'}),'x'.repeat(4096),'not-json']){
    values.set(key,value);const invalid=new JobRetryCommand(key);
    assert.equal(invalid.pendingFor(11),false);assert.equal(invalid.storageWarning,false);
  }
  Object.defineProperty(globalThis,'sessionStorage',{configurable:true,get(){throw new Error('storage disabled')}});
  const unavailable=new JobRetryCommand(key);const command=unavailable.forJob(11);
  assert.equal(unavailable.forJob(11),command);assert.equal(unavailable.storageWarning,true);
});

test('private ZIP response cannot escape after logout or owner change, even during body read', async t => {
  const {sessionBoundary}=load('src/lib/sessionBoundary');
  const {accountApi}=load('src/services/api');
  for(const phase of ['response','blob']){
    sessionBoundary.setIdentity('first','token-first');
    let resolve;const held=new Promise(r=>{resolve=r;});
    t.mock.method(globalThis,'fetch',async()=>phase==='response'?held:{ok:true,blob:()=>held});
    const pending=accountApi.download(1);
    await new Promise(r=>setImmediate(r));sessionBoundary.block();
    resolve(phase==='response'?{ok:true,blob:async()=>new Blob(['private'])}:new Blob(['private']));
    await assert.rejects(pending,e=>e.errorType==='session_changed');
    t.mock.restoreAll();
  }
});

test('account command survives lost reply and stale acknowledgement cannot clear a new key', t => {
  const values=new Map();
  Object.defineProperty(globalThis,'sessionStorage',{configurable:true,value:{getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)}});
  t.after(()=>delete globalThis.sessionStorage);
  const {accountCommand,acknowledgeAccountCommand}=load('src/lib/accountCommands');
  const key=accountCommand('first','create:export');
  assert.equal(accountCommand('first','create:export'),key);
  assert.notEqual(accountCommand('second','create:export'),key);
  acknowledgeAccountCommand('first','create:export',key);
  const next=accountCommand('first','create:export');assert.notEqual(next,key);
  acknowledgeAccountCommand('first','create:export',key);
  assert.equal(accountCommand('first','create:export'),next);
});
