import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {test} from 'node:test';

const root=fileURLToPath(new URL('..',import.meta.url));
const require=createRequire(path.join(root,'package.json'));
const React=require('react');
const {act,create}=require('react-test-renderer');
const ts=require('typescript');
const fixture=id=>({access_token:'synthetic-'+id,expires_at:Math.floor(Date.now()/1000)+3600,user:{id,email:id+'@example.invalid'}});
const defer=()=>{let resolve;const promise=new Promise(r=>{resolve=r});return{promise,resolve}};

async function harness(t,{holdFirst=false}={}) {
  const originals=new Map(['window','localStorage','sessionStorage'].map(k=>[k,Object.getOwnPropertyDescriptor(globalThis,k)]));
  const storage=new Map();
  Object.defineProperty(globalThis,'window',{configurable:true,value:new EventTarget()});
  for(const name of ['localStorage','sessionStorage'])Object.defineProperty(globalThis,name,{configurable:true,value:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)}});
  const cache=new Map();let listener,latest,value,clears=0,reads=0;
  let sdk=fixture('first');const first=defer(),second=defer();
  const identityApi={
    providerSession:async()=>({data:{session:sdk},error:null}),
    subscribe:callback=>{listener=callback;callback('INITIAL_SESSION',sdk);return{data:{subscription:{unsubscribe(){if(listener===callback)listener=null}}}}},
    current:async()=>{reads++;if(reads===1&&holdFirst)return first.promise;if(reads===1)return{id:'first'};return second.promise},
  };
  function load(relative) {
    let filename=path.join(root,relative);if(!fs.existsSync(filename))filename+=fs.existsSync(filename+'.ts')?'.ts':'.tsx';
    if(cache.has(filename))return cache.get(filename).exports;
    const testModule={exports:{}};cache.set(filename,testModule);
    const code=ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
    vm.runInThisContext('(function(require,module,exports){'+code+'\n})',{filename})(name=>
      name==='@/services/api'?{identityApi,ApiError:class extends Error{}}:
      name==='@/lib/supabaseClient'?{isSupabaseConfigured:true,isLocalIdentityEnabled:false}:
      name==='@/lib/privateState'?{clearPrivateState:()=>{clears++}}:
      name.startsWith('@/')?load('src/'+name.slice(2)):require(name),testModule,testModule.exports);
    return testModule.exports;
  }
  const {AuthProvider,useAuth}=load('src/context/AuthContext');
  const {sessionBoundary}=load('src/lib/sessionBoundary');
  function Probe(){value=useAuth();return React.createElement('span',null,value.user?.id??'private-unmounted')}
  await act(async()=>{latest=create(React.createElement(AuthProvider,null,React.createElement(Probe)));});
  t.after(async()=>{await act(async()=>latest.unmount());for(const [key,descriptor]of originals){if(descriptor)Object.defineProperty(globalThis,key,descriptor);else delete globalThis[key]}});
  return{get value(){return value},get clears(){return clears},get reads(){return reads},sessionBoundary,
    async emit(event,next){sdk=next;await act(async()=>{listener(event,next)});},
    async verifyFirst(){await act(async()=>{first.resolve({id:'first'})})},
    async verifySecond(){await act(async()=>{second.resolve({id:'second'})})}};
}

test('provider principal change clears the old screen and verifies the replacement',async t=>{
  const h=await harness(t);assert.equal(h.value.user.id,'first');
  const request=h.sessionBoundary.request();const clears=h.clears;
  await h.emit('SIGNED_IN',fixture('second'));
  assert.equal(h.value.user,null);assert.equal(h.value.loading,true);
  assert.equal(request.current(),false);assert.ok(h.clears>clears);
  await h.verifySecond();assert.equal(h.value.user.id,'second');assert.equal(h.value.loading,false);
});

test('a changed provider principal during bootstrap cannot publish the old verification',async t=>{
  const h=await harness(t,{holdFirst:true});assert.equal(h.value.user,null);
  await h.emit('SIGNED_IN',fixture('second'));
  await h.verifyFirst();assert.equal(h.value.user,null);
  await h.verifySecond();assert.equal(h.value.user.id,'second');assert.equal(h.reads,2);
});

test('provider signout during bootstrap prevents a late verified session resurrection',async t=>{
  const h=await harness(t,{holdFirst:true});
  await h.emit('SIGNED_OUT',null);await h.verifyFirst();
  assert.equal(h.value.user,null);assert.equal(h.sessionBoundary.accessToken,null);
});
