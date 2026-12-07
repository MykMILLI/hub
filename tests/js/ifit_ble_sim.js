// Simulated ProForm 705 CST: checks ifit_ble.js speaks the iFit protocol (run: node tests/js/ifit_ble_sim.js)
const fs=require('fs'),vm=require('vm');
// A fake 705 CST: answers EQUIPMENT_INFORMATION, ENABLE and WRITE_AND_READ like the real protocol.
const SUP=[0,1,10,12,16,17,27,28,30,31,36];
let state={kph:3.0,inc:1.0,mode:2,pulse:118};
let seen=[], enabled=false, OPEN=false;
let ACCEPT='040041587d90b1d0f5284178adc0f1207588c1185d90d1105588c1386da0114080020000';   // the 705 CST V80.44 code: the first code is refused
function respond(req, notify){
  const cmd=req[6], equip=req[4];
  let body=[], status=2;
  if(cmd===0x90){ const code=Buffer.from(req.slice(7,req.length-1)).toString('hex'); seen.push(code); status = code===ACCEPT ? 2 : 4; if(status===2) enabled=true; }
  if(cmd===0x88) body=[3,0x82,0x84,0x95];
  if(cmd===0x82||cmd===0x84||cmd===0x95) seen.push(cmd);
  if(cmd===0x81){ const bm=new Array(6).fill(0); SUP.forEach(id=>bm[Math.floor(id/8)]|=1<<(id%8)); body=new Array(8).fill(0).concat([bm.length],bm); }
  else if(cmd===0x02){
    // payload: write bitmap, write values, read bitmap
    let p=Array.from(req.slice(7,req.length-1)); const wl=p[0]; const wbm=p.slice(1,1+wl); let pos=1+wl;
    const ids=[];for(let o=0;o<wl;o++)for(let b=0;b<8;b++)if(wbm[o]&(1<<b))ids.push(o*8+b);
    if(ids.length && !enabled && !OPEN){ status=4; }
    else for(const id of ids){ if(id===0){state.kph=(p[pos]|p[pos+1]<<8)/100;pos+=2} else if(id===1){state.inc=(p[pos]|p[pos+1]<<8)/100;pos+=2} else if(id===12){state.mode=p[pos];pos+=1} }
    const rl=p[pos]; const rbm=p.slice(pos+1,pos+1+rl); const rids=[];for(let o=0;o<rl;o++)for(let b=0;b<8;b++)if(rbm[o]&(1<<b))rids.push(o*8+b);
    const le=(v,n)=>Array.from({length:n},(_,i)=>(v>>(8*i))&255);
    for(const id of rids){ if(id===0||id===16) body.push(...le(Math.round(state.kph*100),2)); else if(id===1||id===17) body.push(...le(Math.round(state.inc*100),2));
      else if(id===10) body.push(state.pulse,0,0,1); else if(id===12) body.push(state.mode); else if(id===27) body.push(...le(1200,2)); else if(id===28) body.push(0,0);
      else if(id===30) body.push(...le(1200,2)); else if(id===31) body.push(...le(50,2)); else if(id===36) body.push(0); }
  }
  const resp=[2,4,2,0,equip,0,cmd,status,...body]; const len=resp.length+1-4; resp[3]=len; resp[5]=len;
  resp.push(resp.slice(4).reduce((a,b)=>a+b,0)&255);
  const n=Math.ceil(resp.length/18); notify([0xfe,2,resp.length,n+1]);
  for(let i=0,off=0;off<resp.length;i++){const l=Math.min(18,resp.length-off); const m=new Array(20).fill(0); m[0]=off+l>=resp.length?0xff:i; m[1]=l; resp.slice(off,off+l).forEach((b,j)=>m[2+j]=b); off+=l; notify(m);}
}
let rxListener, buf=[], expect=0;
const tx={writeValueWithoutResponse:async(m)=>{ m=Array.from(m); if(m[0]===0xfe){buf=[];expect=m[2];return;} buf.push(...m.slice(2,2+m[1])); if(m[0]===0xff){const req=buf.slice(0,expect); setTimeout(()=>respond(req,(c)=>rxListener({target:{value:{buffer:Uint8Array.from(c).buffer}}})),5);} }};
const rx={addEventListener:(e,f)=>rxListener=f,startNotifications:async()=>{}};
const svc={getCharacteristic:async(u)=>u.startsWith('00001534')?tx:rx};
const dev={name:'I_TL',addEventListener(){},gatt:{connect:async()=>({getPrimaryService:async()=>svc}),disconnect(){}}};
const store={};
const ctx={window:{},navigator:{bluetooth:{requestDevice:async()=>dev}},localStorage:{getItem:k=>store[k],setItem:(k,v)=>store[k]=v},setTimeout:(f,ms)=>setTimeout(f,ms>=4000?300:Math.min(ms,5)),clearInterval,clearTimeout,setInterval:()=>0,Uint8Array,Math,Array,Set,Promise,Error,Object};
vm.createContext(ctx); vm.runInContext(fs.readFileSync(require('path').join(__dirname,'..','..','static','js','ifit_ble.js'),'utf8'),ctx);
(async()=>{
  const t=new ctx.window.IFitTreadmill();
  const assert=require('assert');
  const info=await t.connect();
  assert.deepEqual(seen.slice(0,3),[0x82,0x84,0x95]);              // the library's start-up questions come first
  assert.equal(info.controllable,true); assert.equal(info.model,'ProForm 705 CST V80 44'); assert.equal(info.units,'mph'); assert.equal(info.maxSpeed,12);
  assert.equal(store['ifit-code'],ACCEPT);
  assert.ok(/705_cst: treadmill said no/.test(t.diagnostics()));
  await t.setSpeed(5.2); await t.setIncline(4);
  assert.equal(state.kph,5.2); assert.equal(state.inc,4);
  let got; t.onData(d=>got=d); await t._tick();
  assert.deepEqual([got.mph,got.incline,got.pulse,got.running],[5.2,4,118,true]);
  await t.setSpeed(30); assert.equal(state.kph,12);            // never past the treadmill's max
  await t.pause(); assert.equal(state.mode,3);
  // A console that refuses every code: still connected, read-only, with the reason in the details.
  ACCEPT='none'; delete store['ifit-code']; seen=[]; enabled=false;
  const ro=new ctx.window.IFitTreadmill();
  const info2=await ro.connect();
  assert.equal(info2.controllable,false);
  assert.equal(seen.filter(x=>typeof x==='string').length,45);       // every code was tried
  await assert.rejects(()=>ro.setSpeed(4),/read-only/);
  assert.ok(/no activation code accepted/.test(ro.diagnostics()));
  // Your own code (captured from the iFit app) is tried before the list.
  const MINE='ab'.repeat(36); ACCEPT=MINE; seen=[]; enabled=false;
  const own=new ctx.window.IFitTreadmill();
  const info3=await own.connect(()=>{},{codes:[MINE.toUpperCase()]});
  assert.equal(info3.controllable,true); assert.equal(seen.filter(x=>typeof x==='string')[0],MINE); assert.equal(info3.model,'your treadmill');
  // An older console that needs no code at all.
  ACCEPT='none'; OPEN=true; delete store['ifit-code']; enabled=false;
  const open=new ctx.window.IFitTreadmill();
  const info4=await open.connect();
  assert.equal(info4.controllable,true); assert.ok(/no code needed/.test(info4.model));
  console.log('IFIT_SIM_OK');
})().catch(e=>{console.log('ERR',e.message);process.exit(1)});
