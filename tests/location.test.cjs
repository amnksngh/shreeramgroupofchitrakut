const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');
const sandbox = {};
vm.createContext(sandbox);
vm.runInContext(readFileSync(join(__dirname,'../app/static/location.js'),'utf8'), sandbox);
const locate = sandbox.getListingLocation;

test('GPS success preserves coordinates and requests a fresh high-accuracy position',async()=>{
 let options;
 const result=await locate({getCurrentPosition(ok,fail,opts){options=opts;ok({coords:{latitude:25.200123,longitude:80.900456,accuracy:14}})}},true);
 assert.equal(result.latitude,25.200123);assert.equal(result.longitude,80.900456);
 assert.equal(result.accuracy,14);assert.equal(options.enableHighAccuracy,true);
 assert.equal(options.timeout,12000);assert.equal(options.maximumAge,0);
});
for(const [code,message] of [[1,/permission was denied/],[2,/could not be determined/],[3,/timed out/]]){
 test('GPS error '+code+' offers a manual-coordinate fallback',async()=>{
  await assert.rejects(locate({getCurrentPosition(ok,fail){fail({code})}},true),message);
 });
}
test('Unsupported and insecure browsers retain manual entry',async()=>{
 await assert.rejects(locate(null,true),/manually/);
 await assert.rejects(locate(null,false),/HTTPS/);
});
test('Invalid device coordinates are rejected',async()=>{
 await assert.rejects(locate({getCurrentPosition(ok){ok({coords:{latitude:NaN,longitude:80}})}},true),/invalid coordinates/);
});
