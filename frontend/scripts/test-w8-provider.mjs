import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createClient } from '@supabase/supabase-js';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';

const require = createRequire(import.meta.url);
const ts = require('typescript');
const subject = '00000000-0000-4000-8000-000000000001';
const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url');
const now = Math.floor(Date.now() / 1000);
const token = encode({alg:'HS256',typ:'JWT'}) + '.' + encode({sub:subject,iat:now,exp:now+300,role:'authenticated',aud:'authenticated'}) + '.c3ludGhldGlj';

for (const status of [204,503]) {
  test('pinned provider SDK revokes current refresh session and clears local session on HTTP '+status, async () => {
    const values=new Map(), requests=[];
    const storage={getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)};
    const client=createClient('http://auth.example.invalid','synthetic-anon-key',{
      auth:{storage,storageKey:'w8-provider-'+status,persistSession:true,autoRefreshToken:false,detectSessionInUrl:false},
      global:{fetch:async(input,options)=>{
        const url=new URL(typeof input==='string'?input:input.url);
        requests.push({path:url.pathname,scope:url.searchParams.get('scope'),method:options?.method,authorization:new Headers(options?.headers).get('Authorization')});
        if(url.pathname.endsWith('/user'))return new Response(JSON.stringify({id:subject,aud:'authenticated',role:'authenticated',email:'fixture1@example.invalid',app_metadata:{},user_metadata:{},created_at:'2026-12-01T00:00:00Z'}),{status:200,headers:{'Content-Type':'application/json'}});
        if(url.pathname.endsWith('/logout'))return status===204?new Response(null,{status:204}):new Response(JSON.stringify({message:'Synthetic provider outage'}),{status,headers:{'Content-Type':'application/json'}});
        throw new Error('Unexpected provider request');
      }},
    });
    const established=await client.auth.setSession({access_token:token,refresh_token:'synthetic-refresh-token'});
    assert.equal(established.error,null);
    assert((await client.auth.getSession()).data.session);
    const result=await client.auth.signOut({scope:'local'});
    assert.equal(Boolean(result.error),status!==204);
    const logout=requests.find(request=>request.path.endsWith('/logout'));
    assert.equal(logout.scope,'local');
    assert.equal(logout.method,'POST');
    assert.equal(logout.authorization,'Bearer '+token);
    assert.equal((await client.auth.getSession()).data.session,null);
    assert.equal(values.has('w8-provider-'+status),false);
    await client.auth.stopAutoRefresh();
  });
}

function configured(env) {
  const configs=[];
  const output=ts.transpileModule(readFileSync(new URL('../src/lib/supabaseClient.ts',import.meta.url),'utf8'),{
    compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020},
  }).outputText;
  const testModule={exports:{}};
  vm.runInThisContext('(function(require,module,exports,process){'+output+'\n})')(
    name=>name==='@supabase/supabase-js'?{createClient:(url,key,options)=>{configs.push({url,key,options});return{}}}:{sessionBoundary:{accessToken:null}},
    testModule,testModule.exports,{env});
  return {...testModule.exports,configs};
}

test('production cannot enable local identity and unapproved provider credentials stay inert',()=>{
  const result=configured({NODE_ENV:'production',NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED:'true',NEXT_PUBLIC_SUPABASE_URL:'https://unapproved.example.invalid',NEXT_PUBLIC_SUPABASE_ANON_KEY:'synthetic-anon'});
  assert.equal(result.isLocalIdentityEnabled,false);
  assert.equal(result.isSupabaseConfigured,false);
  assert.equal(result.configs[0].url,'https://placeholder.supabase.co');
  assert.equal(result.configs[0].options.auth.persistSession,false);
  assert.equal(result.configs[0].options.auth.autoRefreshToken,false);
});

test('explicit local development identity does not initialize a customer provider',()=>{
  const result=configured({NODE_ENV:'development',NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED:'true',NEXT_PUBLIC_AUTH_PROVIDER_APPROVED:'true',NEXT_PUBLIC_SUPABASE_URL:'https://approved.example.invalid',NEXT_PUBLIC_SUPABASE_ANON_KEY:'synthetic-anon'});
  assert.equal(result.isLocalIdentityEnabled,true);
  assert.equal(result.isSupabaseConfigured,false);
  assert.equal(result.configs[0].url,'https://placeholder.supabase.co');
});

test('pinned provider SDK uses recovery and verified password-update endpoints without custom redirect',async()=>{
  const requests=[];
  const user={id:subject,aud:'authenticated',role:'authenticated',email:'fixture1@example.invalid',app_metadata:{},user_metadata:{},created_at:'2026-12-01T00:00:00Z'};
  const client=createClient('http://auth.example.invalid','synthetic-anon-key',{
    auth:{persistSession:false,autoRefreshToken:false,detectSessionInUrl:false},
    global:{fetch:async(input,options)=>{
      const url=new URL(typeof input==='string'?input:input.url);
      const body=options?.body?JSON.parse(options.body):null;
      requests.push({path:url.pathname,method:options?.method,body,redirect:url.searchParams.get('redirect_to')});
      return new Response(JSON.stringify(url.pathname.endsWith('/recover')?{}:user),{status:200,headers:{'Content-Type':'application/json'}});
    }},
  });
  assert.equal((await client.auth.resetPasswordForEmail(user.email)).error,null);
  await client.auth.setSession({access_token:token,refresh_token:'synthetic-refresh'});
  assert.equal((await client.auth.updateUser({password:'synthetic-password-123'})).error,null);
  const recover=requests.find(x=>x.path.endsWith('/recover'));
  assert.equal(recover.body.email,user.email);assert.equal(recover.redirect,null);
  const updated=requests.find(x=>x.method==='PUT');assert.equal(updated.body.password,'synthetic-password-123');
  await client.auth.stopAutoRefresh();
});
