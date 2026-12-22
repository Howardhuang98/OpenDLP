const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const html=fs.readFileSync(path.join(__dirname,'control.html'),'utf8');
const script=html.slice(html.indexOf('// Exposure matrix:'),html.indexOf('// End exposure matrix controls.'));
function setup(agree=true){
    const fields={},calls=[];
    const el=id=>fields[id]??={value:1,disabled:false,checked:false,options:[],querySelectorAll:()=>[],
        replaceChildren(){},addEventListener(k,f){this[k]=f;}};
    el('source').value='matrix';
    el('scale').value=100;
    for(const [key,value] of Object.entries({rows:2,columns:3,width:160,height:160,gap:40,gap_y:40,line:3,
        first:2,step:2,pwm:100,pwm_step:50,mode:'dual',shape:'resolution'}))el('matrix-'+key).value=value;
    const plan={hash:'checked-plan',cells:[{index:1,row:1,column:1,seconds:2,pwm:100}],total_seconds:2};
    const c=vm.createContext({el,busy:false,submitting:false,settingsPending:false,visionPending:false,connected:true,
        gesture:null,calibrationWizard:null,otaLocked:()=>false,simulation:true,statusEpoch:0,
        document:{querySelectorAll:()=>[]},savedSettings:{},drawingButtons:[],editFields:[],moveFields:[],
        visionPhoto:'shot',visionBlocked:'',revision:0,previewMeta:{plan},previewPayload:{matrix:{rows:1}},rendering:false,
        invalidate(){c.revision++;el('covered').checked=false;},fresh:()=>c.revision===0,
        numeric:id=>Number(el(id).value),buttons(){},poll:async()=>{},askConfirmation:async()=>agree,
        post:async(url,data)=>{calls.push({url,data});return {json:async()=>({active:true,phase:'矩阵',matrix:{total:1,completed:0}})};}});
    vm.runInContext(script,c);el('covered').checked=true;c.syncMatrix();return {c,el,calls};
}
test('matrix uses shared pattern controls, preview and start with the same photo',async()=>{
    assert.match(html,/<option value="matrix">曝光测试矩阵/);
    assert.doesNotMatch(html,/id="matrix-start"|id="matrix-image"/);
    const {c,el,calls}=setup();
    await c.startMatrix();
    assert.equal(calls[0].url,'/api/matrix/start');
    assert.equal(calls[0].data.expected_plan_hash,'checked-plan');
    assert.equal(calls[0].data.vision_photo,'shot');
    assert.equal(calls[0].data.confirm,true);
    assert.equal(el('covered').checked,false);
});
test('stale preview, refusal and expired photo prevent submission',async()=>{
    const {c,el,calls}=setup(false);
    await c.startMatrix();assert.equal(calls.length,0);
    c.askConfirmation=async()=>true;
    c.visionBlocked='已失效';await c.startMatrix();assert.equal(calls.length,0);
    c.visionBlocked='';c.askConfirmation=async()=>{el('matrix-first').input();return true;};
    await c.startMatrix();assert.equal(calls.length,0);assert.equal(el('covered').checked,false);
});
test('matrix is locked while another task is active and recovers progress from status',()=>{
    const {c,el}=setup();c.busy=true;c.syncMatrix();
    assert.equal(el('matrix-first').disabled,true);
    c.renderMatrixStatus({active:true,phase:'矩阵',matrix:{completed:2,total:6}});
    assert.equal(el('matrix-progress').value,2);
    assert.equal(el('matrix-progress').max,6);
    assert.match(el('matrix-status').textContent,/2\/6/);
    c.renderMatrixStatus({active:true,phase:'矩阵组 1/2',matrix:{completed:3,total:6,remaining_seconds:6.1}});
    assert.match(el('matrix-status').textContent,/剩余曝光 7 s/);
});
test('matrix preview shows grouped time and confirmation explains simultaneous exposure',async()=>{
    const {c,el}=setup();
    const node=()=>({style:{},append(){}});
    c.document.createElement=node;
    for(const id of ['matrix-labels','matrix-table'])Object.assign(el(id),node());
    const plan={cells:[{index:1,row:1,column:1,seconds:8,pwm:100}],groups:[{pwm:100}],total_seconds:8,
        parameters:{rows:1,columns:1,width:160,height:160,gap:40,gap_y:40,x:0,y:0,rotation:0,shape:'solid'}};
    c.renderMatrixPlan(plan);
    assert.match(el('matrix-summary').textContent,/1 组 · 曝光 8 s/);
    let message='';c.askConfirmation=async text=>{message=text;return false;};
    await c.startMatrix();
    assert.match(message,/同 PWM 同时点亮、到时关闭/);
});
test('matrix follows axis pitches, precision resize and manual cells',()=>{
    const {c,el}=setup();
    c.savedSettings.calibration={sx:.04,sy:.05};c.matrixUnits();
    assert.equal(el('matrix-width').value,6.4);assert.equal(el('matrix-height').value,8);
    el('matrix-width').value=8;el('matrix-gap_y').value=1;
    const p=c.matrixOptions();
    assert.equal(p.width,200);assert.equal(p.height,160);assert.equal(p.gap_y,20);
    assert.equal(p.line_x,3);assert.equal(p.line_y,2);assert.equal(p.pwm_step,50);
    assert.deepEqual(Array.from(c.matrixDimensions()),[680,340]);
    c.resizeMatrix([340,170]);assert.deepEqual(Array.from(c.matrixDimensions()),[340,170]);
    el('matrix-mode').value='custom';el('matrix-p-2').value=222;
    assert.equal(c.matrixOptions().custom[2].pwm,222);
    c.savedSettings.calibration=null;c.matrixUnits();assert.equal(el('matrix-width').value,100);
});
test('single, manual calibration, preferences and matrix allow up to 600 seconds',()=>{
    for(const id of ['seconds','cw-seconds','default-seconds','matrix-first','matrix-step']){
        assert.match(html,new RegExp('id="'+id+'"[^>]*max="600"'));
    }
    assert.match(script,/\['s','秒',600,'any'\]/);
});
