import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {runInNewContext} from 'node:vm';
import path from 'node:path';
import ts from 'typescript';
const require=createRequire(import.meta.url);
const source=ts.transpileModule(readFileSync(new URL('../../next.config.ts',import.meta.url),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,esModuleInterop:true}}).outputText;
function config(env,built){const loaded={exports:{}};runInNewContext(source,{module:loaded,exports:loaded.exports,URL,require:name=>name==='node:fs'?{readFileSync:()=>JSON.stringify({config:{env:{NEXT_PUBLIC_API_BASE_URL:built}}})}:require(name),process:{env},__dirname:path.resolve('.')});return loaded.exports.default;}
const {PHASE_PRODUCTION_BUILD:build,PHASE_PRODUCTION_SERVER:start}=require('next/constants');
test('production build cannot silently compile an unintended API fallback',()=>{assert.throws(()=>config({CUSTOMER_API_BASE_URL:'http://127.0.0.1:8002'})(build),/before building/);});
test('browser and proxy targets must match',()=>{assert.throws(()=>config({NEXT_PUBLIC_API_BASE_URL:'http://127.0.0.1:8000',CUSTOMER_API_BASE_URL:'http://127.0.0.1:8002'})(build),/targets differ/);assert.equal(config({NEXT_PUBLIC_API_BASE_URL:'http://127.0.0.1:8002',CUSTOMER_API_BASE_URL:'http://127.0.0.1:8002'})(build).env.NEXT_PUBLIC_API_BASE_URL,'http://127.0.0.1:8002');});
test('runtime rejects a backend different from the immutable client build',()=>{assert.throws(()=>config({NEXT_PUBLIC_API_BASE_URL:'http://127.0.0.1:8000'},'http://127.0.0.1:8002')(start),/differs from the compiled build/);assert.equal(config({CUSTOMER_API_BASE_URL:'http://127.0.0.1:8002'},'http://127.0.0.1:8002')(start).env.NEXT_PUBLIC_API_BASE_URL,'http://127.0.0.1:8002');});
test('public API configuration rejects credentials and non-origin targets',()=>{for(const target of ['http://user:secret@localhost','http://localhost/path','file:///local'])assert.throws(()=>config({NEXT_PUBLIC_API_BASE_URL:target})(build));});

test('container transport is server-only and does not replace the public API binding',()=>{
  const result=config({NEXT_PUBLIC_API_BASE_URL:'http://localhost:8000',CUSTOMER_API_BASE_URL:'http://localhost:8000',CUSTOMER_API_INTERNAL_BASE_URL:'http://api:8000'})(build);
  assert.equal(result.env.NEXT_PUBLIC_API_BASE_URL,'http://localhost:8000');
  assert.equal(result.env.CUSTOMER_API_INTERNAL_BASE_URL,undefined);
  for(const target of ['http://user:secret@api:8000','http://api:8000/path','file:///private'])
    assert.throws(()=>config({NEXT_PUBLIC_API_BASE_URL:'http://localhost:8000',CUSTOMER_API_INTERNAL_BASE_URL:target})(build));
});
