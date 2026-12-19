const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup(){
    const elements=new Map(),requests=[],revoked=[];
    const el=id=>{
        if(!elements.has(id))elements.set(id,{value:'',checked:false,disabled:false,hidden:false,textContent:'',attributes:{},events:{},
            focus(){},scrollIntoView(){this.scrolled=true;},checkValidity(){return this.value!=='';},decode:async()=>{},
            setAttribute(k,v){this.attributes[k]=v;},removeAttribute(k){delete this.attributes[k];},
            addEventListener(k,v){this.events[k]=v;}});
        return elements.get(id);
    };
    const context=vm.createContext({el,calibrationWizard:null,simulation:true,busy:false,submitting:false,settingsPending:false,connected:true,gesture:null,statusEpoch:0,
        savedSettings:{revision:7,defaults:{seconds:10,pwm:100},calibration:null},
        URL:{createObjectURL:()=> 'blob:calibration',revokeObjectURL:u=>revoked.push(u)},Date,location:{hash:'#settings'},window:{addEventListener(){}},
        fillSettings(){},poll:async()=>{},numeric:id=>{const v=Number(el(id).value);if(!el(id).value||!Number.isFinite(v)||v<=0)throw Error('invalid measurement');return v;},
        buttons:()=>context.syncCalibrationWizard(),askConfirmation:async()=>true,
        post:async(path,payload)=>{
            requests.push({path,payload});
            if(path==='/api/preview')return {headers:{get:()=>JSON.stringify({sha256:'hash-'+payload.calibration_stage,calibration_target:{version:1,target:'four-cross-v1',stage:payload.calibration_stage,x_px:payload.calibration_stage==='measure'?1920:960,y_px:payload.calibration_stage==='measure'?1080:540}})},blob:async()=>({})};
            if(path==='/api/start')return {json:async()=>({active:true})};
            return {json:async()=>({revision:8,calibration:payload.value})};
        }});
    vm.runInContext(script.match(/const calibrationInputs=.*?;/)[0],context);
    vm.runInContext(script.slice(script.indexOf('async function panelAction('),script.indexOf('async function saveSection(')),context);
    vm.runInContext(script.slice(script.indexOf('// Manual calibration wizard.'),script.indexOf('// OTA uses status polling')),context);
    return {context,el,requests,revoked};
}

async function measure(state){
    const {context:c,el}=state;c.beginCalibrationWizard();el('cw-plane').value='Lab plane';
    await c.advanceCalibrationWizard();el('cw-x-mm').value='96';el('cw-y-mm').value='54';el('cw-measured').checked=true;
    await c.advanceCalibrationWizard();
}

test('manual workflow completes with isolated preview, exact spans and entry revision',async()=>{
    const state=setup(),{context:c,el,requests}=state;
    el('source').value='upload';el('image').src='blob:user-image';el('rotation').value='37';
    await measure(state);
    assert.equal(c.calibrationWizard.step,2);assert.equal(el('cw-progress').scrolled,true);assert.match(el('cw-expected').textContent,/48.0000.*27.0000/);
    el('cw-vx-mm').value='48.1';el('cw-vy-mm').value='27.1';el('cw-verified').checked=true;
    await c.advanceCalibrationWizard();assert.equal(c.calibrationWizard.step,3);assert.equal(el('cw-save').disabled,false);
    c.savedSettings.revision=99;await c.saveCalibrationWizard();
    const saved=requests.find(r=>r.path==='/api/settings');assert.equal(saved.payload.revision,7);
    assert.equal(saved.payload.value.x_px,1920);assert.equal(saved.payload.value.y_px,1080);assert.equal(saved.payload.value.workflow.method,'manual');
    assert.equal(c.calibrationWizard,null);assert.equal(el('cal-editor').hidden,true);assert.equal(el('cal-overview').hidden,false);assert.equal(el('axis-unit').value,'mm');
    assert.equal(el('source').value,'upload');assert.equal(el('image').src,'blob:user-image');assert.equal(el('rotation').value,'37');
    assert.equal(requests.filter(r=>r.path==='/api/start').length,0);
});

test('no unmeasured progression, failed verification cannot save',async()=>{
    const state=setup(),{context:c,el,requests}=state;c.beginCalibrationWizard();
    await c.advanceCalibrationWizard();assert.equal(c.calibrationWizard.step,0);assert.match(el('cw-message').textContent,/填写/);
    el('cw-plane').value='Plane';await c.advanceCalibrationWizard();
    await c.advanceCalibrationWizard();assert.equal(c.calibrationWizard.step,1);
    el('cw-x-mm').value='96';el('cw-y-mm').value='54';el('cw-measured').checked=true;await c.advanceCalibrationWizard();
    el('cw-vx-mm').value='60';el('cw-vy-mm').value='27';el('cw-verified').checked=true;await c.advanceCalibrationWizard();
    assert.match(el('cw-verdict').textContent,/误差超限/);assert.equal(el('cw-save').disabled,true);await c.saveCalibrationWizard();
    assert.equal(requests.filter(r=>r.path==='/api/settings').length,0);
});

test('preview failure revokes old hash and permits explicit retry',async()=>{
    const {context:c,el,requests}=setup();c.beginCalibrationWizard();el('cw-plane').value='Plane';
    c.post=async()=>{throw Error('preview failed');};await c.advanceCalibrationWizard();
    assert.equal(c.calibrationWizard.meta,null);assert.equal(el('cw-project').disabled,true);assert.equal(el('cw-next').disabled,true);
    assert.equal(el('cw-message').textContent,'preview failed');assert.equal(el('cw-preview').disabled,false);
});

test('busy and disconnect lock wizard but preserve shared stop; safe confirmation is withdrawn',async()=>{
    const state=setup(),{context:c,el}=state;await measure(state);el('cw-safe').checked=true;
    c.busy=true;el('stop').disabled=false;c.syncCalibrationWizard();
    for(const id of ['cw-next','cw-back','cw-cancel','cw-project','cw-x-mm'])assert.equal(el(id).disabled,true,id);
    assert.equal(el('cw-stop').disabled,false);assert.equal(el('cw-safe').checked,false);
    c.busy=false;c.connected=false;c.syncCalibrationWizard();assert.match(el('cw-task').textContent,/状态未知/);
    assert.equal(el('cw-project').disabled,true);
});

test('projection needs explicit confirmation and sends only the fixed preview hash',async()=>{
    const state=setup(),{context:c,el,requests}=state;await measure(state);
    await c.projectCalibrationTarget();assert.equal(requests.some(r=>r.path==='/api/start'),false);
    el('cw-safe').checked=true;await c.projectCalibrationTarget();const started=requests.find(r=>r.path==='/api/start');
    assert.equal(started.payload.source,'calibration');assert.equal(started.payload.calibration_stage,'verify');assert.equal(started.payload.expected_image_sha256,'hash-verify');
    assert.equal(el('cw-safe').checked,false);assert.equal(c.busy,true);
});

test('cancel leaves original calibration untouched; changing measurement invalidates verification',async()=>{
    const state=setup(),{context:c,el,requests,revoked}=state;await measure(state);
    el('cw-verified').checked=true;el('cw-vx-mm').value='48';el('cw-x-mm').events.input();
    assert.equal(el('cw-verified').checked,false);assert.equal(el('cw-vx-mm').value,'');
    const previous=c.savedSettings;c.closeCalibrationWizard();assert.equal(c.savedSettings,previous);
    assert.equal(c.calibrationWizard,null);assert.equal(el('cal-wizard').hidden,true);assert.equal(el('cal-begin').hidden,false);
    assert.equal(el('cal-editor').hidden,true);assert.equal(el('cal-overview').hidden,false);
    assert.equal(requests.some(r=>r.path==='/api/settings'),false);assert.ok(revoked.length);
});

test('size calibration entry opens options; cancel preserves saved results and busy locks entry',()=>{
    const {context:c,el,requests}=setup();
    const previous=c.savedSettings={revision:7,calibration:{sx:.04,sy:.05}};
    el('cal-open').onclick();assert.equal(el('cal-editor').hidden,false);assert.equal(el('cal-overview').hidden,true);
    el('cal-close').onclick();assert.equal(el('cal-editor').hidden,true);assert.equal(el('cal-data').hidden,false);
    assert.equal(c.savedSettings,previous);assert.equal(requests.length,0);
    c.busy=true;c.syncCalibrationWizard();assert.equal(el('cal-open').disabled,true);
    el('cal-open').onclick();assert.equal(el('cal-editor').hidden,true);
});

test('server save conflict leaves review visible, original settings and measurements intact',async()=>{
    const state=setup(),{context:c,el}=state;await measure(state);
    el('cw-vx-mm').value='48';el('cw-vy-mm').value='27';el('cw-verified').checked=true;await c.advanceCalibrationWizard();
    const previous=c.savedSettings;c.post=async()=>{throw Error('设置已被其他页面修改');};await c.saveCalibrationWizard();
    assert.equal(c.calibrationWizard.step,3);assert.equal(c.savedSettings,previous);assert.equal(el('cw-vx-mm').value,'48');assert.match(el('cw-message').textContent,/其他页面/);
});
