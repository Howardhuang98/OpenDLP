const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const html=fs.readFileSync(path.join(__dirname,'control.html'),'utf8');
const script=html.slice(html.indexOf('// Exposure matrix:'),html.indexOf('// End exposure matrix controls.'));
function setup(agree=true){
    const fields={},calls=[];
    const el=id=>fields[id]??={value:1,disabled:false,checked:false,addEventListener(k,f){this[k]=f;}};
    const plan={hash:'checked-plan',cells:[{index:1,row:1,column:1,seconds:2}],total_seconds:2,parameters:{pwm:100}};
    const c=vm.createContext({el,busy:false,submitting:false,settingsPending:false,visionPending:false,connected:true,
        gesture:null,calibrationWizard:null,otaLocked:()=>false,simulation:true,statusEpoch:0,
        numeric:id=>Number(el(id).value),buttons(){},poll:async()=>{},askConfirmation:async()=>agree,
        post:async(url,data)=>{calls.push({url,data});return {json:async()=>url.endsWith('/preview')?{plan,png:'image'}:{active:true,phase:'矩阵',matrix:{total:1,completed:0}}};}});
    vm.runInContext(script,c);c.syncMatrix();return {c,el,calls};
}
test('matrix needs a fresh preview and deliberately confirmed batch',async()=>{
    const {c,el,calls}=setup();
    assert.equal(el('matrix-start').disabled,true);
    await el('matrix-preview-button').onclick();
    assert.equal(el('matrix-start').disabled,false);
    assert.match(el('matrix-table').textContent,/第 1 行/);
    await el('matrix-start').onclick();
    assert.equal(calls[1].url,'/api/matrix/start');
    assert.equal(calls[1].data.expected_plan_hash,'checked-plan');
    assert.equal(calls[1].data.confirm,true);
    assert.equal(el('matrix-start').disabled,true);
    assert.equal(el('matrix-stop').disabled,false);
});
test('matrix changes invalidate preview and refusal submits nothing',async()=>{
    const {el,calls}=setup(false);
    await el('matrix-preview-button').onclick();await el('matrix-start').onclick();
    assert.equal(calls.length,1);
    el('matrix-first').input();
    assert.equal(el('matrix-start').disabled,true);
    assert.equal(el('matrix-preview').hidden,true);
});
test('matrix is locked while another task is active and recovers progress from status',()=>{
    const {c,el}=setup();c.busy=true;c.syncMatrix();
    assert.equal(el('matrix-preview-button').disabled,true);
    c.renderMatrixStatus({active:true,phase:'矩阵',matrix:{completed:2,total:6}});
    assert.equal(el('matrix-progress').value,2);
    assert.equal(el('matrix-progress').max,6);
    assert.match(el('matrix-status').textContent,/2\/6/);
});
