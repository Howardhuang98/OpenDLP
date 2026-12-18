const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
function setup(){
    const elements=new Map(),requests=[];
    const el=id=>{if(!elements.has(id))elements.set(id,{textContent:'',hidden:false,disabled:false,checked:true});return elements.get(id);};
    const c=vm.createContext({el,otaState:null,otaInitialVersion:null,otaInitialInstance:null,otaRefreshNeeded:false,otaRequestPending:false,
        simulation:false,busy:false,submitting:false,settingsPending:false,gesture:null,connected:true,calibrationWizard:null,
        document:{title:''},location:{hash:'#settings',reload(){throw Error('must not auto reload');}},
        buttons(){},askConfirmation:async()=>true,
        post:async(path,payload)=>{requests.push({path,payload});return {json:async()=>({current:'v0.1',latest:'v0.2',enabled:true,busy:true,phase:'downloading'})};}});
    vm.runInContext(script.slice(script.indexOf('// OTA uses status polling'),script.indexOf('// End OTA controls.')),c);
    return {c,el,requests};
}
const available={current:'v0.1',latest:'v0.2',enabled:true,available:true,busy:false,message:'发现新版本',notes:'<script>evil()</script>'};
test('release notes remain text, disabled install is visible, busy locks controls',()=>{
    const {c,el}=setup();c.renderOTA(available);
    assert.equal(el('ota-notes').textContent,available.notes);
    assert.equal(el('ota-install').disabled,false);
    c.renderOTA({...available,enabled:false});assert.equal(el('ota-install').disabled,true);
    c.renderOTA({...available,busy:true});assert.equal(c.otaLocked(),true);assert.equal(el('ota-check').disabled,true);
    assert.equal(el('covered').checked,false);
});
test('install requires confirmation, carries selected version, never auto reloads',async()=>{
    const {c,requests}=setup();c.renderOTA(available);c.askConfirmation=async()=>false;
    await c.otaAction(true);assert.equal(requests.length,0);
    c.askConfirmation=async()=>true;await c.otaAction(true);
    assert.equal(requests[0].path,'/api/ota/install');assert.equal(requests[0].payload.version,'v0.2');
    assert.equal(requests[0].payload.confirm,true);
});
test('busy tasks and active manual calibration prevent installation',async()=>{
    const {c,requests}=setup();c.renderOTA(available);c.busy=true;await c.otaAction(true);
    c.busy=false;c.calibrationWizard={step:1};await c.otaAction(true);assert.equal(requests.length,0);
});
test('successful changed version requires explicit reload and keeps draft state',()=>{
    const {c,el}=setup();el('file').value='draft';c.renderOTA(available);
    c.renderOTA({...available,current:'v0.2',phase:'done'});
    assert.equal(c.otaRefreshNeeded,true);assert.equal(el('ota-reload').hidden,false);
    assert.equal(c.otaLocked(),true);assert.equal(el('file').value,'draft');
});

test('OTA status keeps OpenDLP branding in real and simulated page titles',()=>{
    const {c}=setup();c.renderOTA(available);
    assert.equal(c.document.title,'OpenDLP v0.1 · 设置');
    c.simulation=true;c.location.hash='#projection';c.renderOTA(available);
    assert.equal(c.document.title,'[模拟] OpenDLP v0.1 · 投影');
});
test('failed request shows reason and allows retry, simulation labels limitations',async()=>{
    const {c,el}=setup();c.renderOTA(available);c.post=async()=>{throw Error('网络设置尚未应用');};
    await c.otaAction(true);assert.equal(el('ota-message').textContent,'网络设置尚未应用');
    assert.equal(c.otaRequestPending,false);c.simulation=true;c.renderOTA(available);
    assert.match(el('ota-note').textContent,/不访问 GitHub/);
});
test('rollback to the same version still requires refreshing the old operation token',()=>{
    const {c,el}=setup();c.renderOTA({...available,instance:'old'});
    c.renderOTA({...available,instance:'new',phase:'rolled_back'});
    assert.equal(c.otaRefreshNeeded,true);assert.equal(el('ota-reload').hidden,false);
    assert.match(el('ota-message').textContent,/操作令牌/);
});
