// Схема «Служби → Схема» (local_admin/js/pages/flow-model.js), команди служб і підказка входу панелі.
const {test,before}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {pathToFileURL}=require('node:url');
const js=name=>path.join(__dirname,'../local_admin/js',name);
// Функції без імпортів беруться з модулів текстом: самі модулі тягнуть Preact.
const pick=(file,from,to,name)=>{const src=fs.readFileSync(js(file),'utf8');const c=vm.createContext({});
 vm.runInContext(src.slice(src.indexOf(from),src.indexOf(to))+`\nglobalThis.f=${name};`,c);return c.f;};
const c={};
before(async()=>{const m=await import(pathToFileURL(js('pages/flow-model.js')).href);
 Object.assign(c,{m:m.flowModel,ch:m.flowChanges,cards:m.flowPhoneCards,lv:m.flowLevel});});

test('listener cards show audio sessions rather than online devices',()=>{
 const flow={age_s:0,data:{listeners_now:[{name:'Test phone',user_name:'Test user',platform:'iOS',duration_s:30}],phones:[{name:'Idle tablet',online:true}]}};
 assert.equal(c.cards(flow)[0].status,'слухає 30 с');
 assert.equal(c.cards(flow).length,1);
 flow.age_s=10;
 assert.equal(c.cards(flow)[0].status,'немає свіжих даних');
 assert.equal(c.cards(flow)[0].tone,'');
 assert.equal(c.cards({data:{listeners_now:null}}).length,0);
});
const devices={marker:'pi',mac:{processes:{worker:{alive:true}},model:'ready'},pi:{processes:{node:{alive:true},asr:{alive:true}}}};
const snap=extra=>({home:'pi',age_s:1,data:{node:'listening',queue:0,segment:null,event:1,sent:1,air:false,transmitting:false,listeners:0,...extra}});
test('idle system shows services without moving data',()=>{
 const r=c.m(snap(),devices,{},0);assert.equal(r.nodes.asr[0],'ok');assert.ok(Object.values(r.edges).every(v=>v===false));
});
test('speech, queue and listeners light their own links',()=>{
 const r=c.m(snap({air:true,queue:2,listeners:1,whisper:{state:'sending',age_s:1,sent:1}}),devices,{},0);
 assert.ok(r.edges.air&&r.edges.whisper&&r.edges.listen&&!r.edges.tx);assert.equal(r.nodes.whisper[1],'розпізнає');
});
test('paused model and a bare queue do not animate the link',()=>{
 const r=c.m(snap({queue:2}),{...devices,mac:{...devices.mac,model:'paused'}},{},0);
 assert.equal(r.edges.whisper,false);assert.equal(r.nodes.whisper[0],'warn');
});
test('Pi panel: Whisper state comes from the recognizer itself',()=>{
 const pi={...devices,mac:null}, w=(state,age_s=5)=>c.m(snap({queue:1,whisper:{state,age_s,sent:3}}),pi,{},0);
 assert.deepEqual([...w('sending').nodes.whisper],['busy','розпізнає']);assert.ok(w('sending').edges.whisper);
 assert.equal(w('sending',100).edges.whisper,false,'застаріла відмітка');
 for(const [state,tone] of [['ready','ok'],['refused','warn'],['unavailable','bad']]){
  assert.equal(w(state).nodes.whisper[0],tone);assert.equal(w(state).edges.whisper,false);}
 assert.equal(w('ready',4000).nodes.whisper[0],'','давня відповідь не доводить, що Mac увімкнено');
 assert.equal(c.m(snap({queue:2}),pi,{},0).edges.whisper,false);
});
test('stale snapshot never animates',()=>{
 const r=c.m({...snap({air:true,queue:1}),age_s:30},devices,{},0);assert.equal(r.live,false);assert.equal(r.edges.air||r.edges.whisper,false);
});
test('changes need a baseline',()=>{
 const a=snap().data;assert.deepEqual([...c.ch(null,a)],[]);
 assert.deepEqual([...c.ch(a,{...a,segment:'1.seg',queue:1})],['segment']);
 assert.deepEqual([...c.ch({...a,queue:1,segment:'1.seg'},{...a,event:2,sent:2})],['db','telegram']);
});
test('exchange between two snapshots still pulses',()=>{
 const a={...snap().data,whisper:{state:'ready',sent:1}};
 assert.deepEqual([...c.ch(a,{...a,whisper:{state:'ready',sent:2}})],['whisper']);
});
test('level bar follows RMS, threshold and clipping',()=>{
 const l=(rms,peak=.1,phrase)=>c.lv({min_rms:.02,level:{rms,peak,phrase_rms:phrase}});
 assert.equal(l(.01).tone,'');assert.equal(l(.03).tone,'above');assert.equal(l(.03,.99).tone,'clip');
 assert.ok(l(.01).part<l(.01).mark&&l(.03).part>l(.03).mark);
 assert.match(l(.0107).now,/0\.0107 · -39 дБ/);assert.match(l(.01,.1,.011).phrase,/тихо/);
 const p=c.lv({min_rms:.02,level:{rms:.01,phrase_rms:.011,louder:[[.05,90],[.03,40],[.011,2]]}});
 assert.match(p.passed,/0\.0300 · 40/);assert.match(p.phrase,/тихо/);assert.match(l(.01).passed,/поріг 0.02/);
 const one=c.lv({min_rms:.02,level:{rms:.01,phrase_rms:.0233,phrase_age_s:45,louder:[[.0233,45]]}});
 assert.equal(one.phrase,'','пройшла — без дубля');assert.match(one.passed,/✓ 0\.0233 · 45 с$/);
 assert.equal(c.lv(null).tone,'off');assert.equal(c.lv({level:{}}).tone,'off');
});
test('service command is finished only by the observed state',()=>{
 c.sd=pick('pages/system.js','function serviceDone(','async function runService(','serviceDone');
 assert.equal(c.sd({alive:true,pid:5},'restart',5),null);assert.equal(c.sd({alive:false},'restart',5),null);assert.equal(c.sd({alive:true,pid:6},'restart',5),true);
 assert.equal(c.sd({alive:true},'stop'),null);assert.equal(c.sd({alive:false},'stop'),true);
 assert.equal(c.sd({alive:false,blocked:true},'start'),false);assert.equal(c.sd({alive:true,pid:1},'start'),true);assert.equal(c.sd(undefined,'start'),null);
});
test('login help names the right device and command',()=>{
 c.ah=pick('main.js','function accessHelp(','const command =','accessHelp');
 const pi=c.ah('radio345','http://radio345:8766'),mac=c.ah('127.0.0.1','http://127.0.0.1:8766');
 for(const h of ['radio345','100.64.0.9','radio345.example.ts.net']) assert.match(c.ah(h,'x').steps[0]+c.ah(h,'x').where,/r345 link.*http:\/\/radio345:8766\/#ключ.*http:\/\/radio345:8766\//);
 assert.match(pi.where,/на Pi/);assert.match(mac.where,/Mac/);assert.match(mac.steps.join(),/server\.api\.local_dashboard --open/);assert.match(mac.steps.join(),/r345 link/);
});
