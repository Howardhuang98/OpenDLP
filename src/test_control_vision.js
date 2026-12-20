const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const html=fs.readFileSync(path.join(__dirname,'control.html'),'utf8');
const script=html.slice(html.indexOf('async function initVision()'),html.indexOf('// Camera controls.'));

const savedRecord={id:'saved',plane:'白纸平面',max_px:.2,tolerance:1,coverage:32,matrix:[[1,0,0],[0,1,0],[0,0,1]],region:[[0,0],[1,0],[1,1],[0,1]]};
async function setup({agree=true,fail='',during=null,simulation=false,saved=null,refine=false,forceLoop=false,qualityStop=false}={}){
    const fields={},calls=[],prompts=[];
    function el(id){
        assert.ok(html.includes(`id="${id}"`),id);
        return fields[id]??={value:'',checked:false,setAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];}};
    }
    const v=name=>el('vision-'+name);
    v('plane').value='白纸平面';v('limit').valueAsNumber=1;
    v('seconds').valueAsNumber=1;v('pwm').valueAsNumber=50;
    v('refine').checked=refine;v('sigma').valueAsNumber=.1;
    let refinementRound=0;
    const optimized={...savedRecord,method:'iterative',rms_px:.1,
        precision:{sigma_camera_px:.1,rms_min_px:.14,rms_max_px:.19,raster_step_px:1,raster_rms_px:.408},
        refinement:{iteration:2,best_iteration:1,projections:8,stop_reason:'连续两轮改善不足',
            trace:[{iteration:0,rms_px:.2,max_px:.3,fit_count:42,accepted:true},
                   {iteration:1,rms_px:.1,max_px:.2,fit_count:66,accepted:true},
                   {iteration:2,rms_px:.11,max_px:.21,fit_count:90,accepted:false}]}};
    if(qualityStop){optimized.refinement={iteration:1,best_iteration:0,projections:5,adaptive:true,
        best_square_px:100,square_px:64,stop_reason:'小方块识别质量不足',limit_detail:'小方块边缘模糊',
        trace:[{iteration:0,rms_px:.2,max_px:.3,fit_count:42,square_px:100,accepted:true},
               {iteration:1,rms_px:null,max_px:null,fit_count:42,square_px:64,camera_min_px:42,accepted:false}]};}
    v('sample').decode=async()=>{};
    let now=0,timer=null;
    const advance=async ms=>{
        now+=ms;
        if(timer&&timer.at<=now){const {fn}=timer;timer=null;fn();}
        await new Promise(resolve=>setImmediate(resolve));
    };
    const listeners={};
    const events={addEventListener(name,fn){listeners[name]=fn;},querySelector:()=>null};
    const context=vm.createContext({el,simulation,visionPending:false,visionPhoto:'',busy:false,
        performance:{now:()=>now},setTimeout:(fn,delay)=>timer={fn,at:now+delay},
        clearTimeout:id=>{if(id===timer)timer=null;},
        connected:true,submitting:false,gesture:null,settingsPending:false,location:{hash:'#settings'},document:events,window:events,
        invalidate(){context.invalidations=(context.invalidations||0)+1;},
        interactionCanvas:events,buttons(){},poll:async()=>{},setInterval:()=>1,clearInterval(){},
        askConfirmation:async msg=>{prompts.push(msg);return agree;},
        post:async(url,data)=>{
            calls.push({url,...data});
            if(data.action===fail)throw Error('采集失败');
            if(during)await during(data.action,v);
            const result={status:{enabled:true,saved},open:{session:'test'},
                meter:{next:'codes',jpeg:'meter',camera_settings:{exposure_ms:85,gain_db:2}},
                save:{enabled:true,saved:refine?optimized:savedRecord},'manual-frame':{jpeg:'image',targets:[]},
                'manual-fit':{record:savedRecord},recheck:{passed:true,max_px:.3,mean_px:.1,tolerance:1,count:13,jpeg:'image'}};
            let next;
            if(refine){
                if(data.action==='refine-fit')refinementRound++;
                next={codes:'squares',squares:'crosses',crosses:'refine-fit','refine-fit':'refine-check',
                    'refine-check':refinementRound>=2&&!forceLoop?'final-check':'refine-fit','final-check':'save'}[data.action];
                if(qualityStop&&data.action==='refine-fit')next='final-check';
            }
            return {json:async()=>result[data.action]||{count:12,max_px:.2,coverage:32,jpeg:'image',next,
                ...(next?{record:next==='save'?optimized:null,progress:{iteration:refinementRound,max_iterations:4,
                    trace:optimized.refinement.trace,stop_reason:next==='save'?'连续两轮改善不足':''}}:{})}};
        }});
    await vm.runInContext(script+'\ninitVision()',context);
    return {v,el,context,listeners,calls,prompts,actions:()=>calls.map(c=>c.action||c.url),advance,hasTimer:()=>!!timer};
}

test('calibration reports radial fit separately from DLP validation and clears it on restart',async()=>{
    const radial={corners:52,k1:-.06,before_px:2.47,after_px:.07};
    const {v,actions}=await setup({saved:{...savedRecord,radial}});
    assert.equal(v('radial').hidden,false);
    assert.match(v('radial').textContent,/52 个交点.*已去畸变.*-0.06000/);
    assert.match(v('radial').textContent,/2.470 → 0.070 相机 px/);
    assert.match(v('matrix').textContent,/去畸变后相机/);
    v('again').onclick();
    assert.equal(v('radial').hidden,true);
    assert.deepEqual(actions(),['status']);
});

test('simulation shows each decoded frame for five seconds with continuous total progress',async()=>{
    const {v,actions,advance,prompts}=await setup({simulation:true});
    v('again').onclick();
    const run=v('begin').onclick();
    await advance(0);
    for(const [i,stage] of ['codes','squares','crosses'].entries()){
        assert.equal(actions().at(-1),stage);
        assert.equal(v('progress').value,i);
        assert.match(v('time').textContent,/剩余 5 秒/);
        await advance(2500);
        assert.equal(v('progress').value,i+.5);
        assert.match(v('time').textContent,/剩余 3 秒/);
        await advance(2499);
        assert.equal(actions().at(-1),stage);
        assert.equal(v('review').hidden,true);
        await advance(1);
    }
    await run;
    assert.equal(v('progress').value,3);
    assert.equal(v('review').hidden,false);
    assert.deepEqual(prompts,[]);
});

test('iterative workflow has one bounded consent and a final check before saving precision',async()=>{
    const {v,actions,prompts}=await setup({refine:true});
    v('again').onclick();await v('begin').onclick();
    assert.equal(prompts.length,1);assert.match(prompts[0],/最多 12 次.*累计投影最多 12 秒/);
    assert.deepEqual(actions().slice(2),['codes','squares','crosses','refine-fit','refine-check','refine-fit','refine-check','final-check']);
    assert.equal(v('review').hidden,false);
    assert.equal(v('quality').hidden,false);
    assert.equal(v('theory').textContent,'0.140–0.190 px');
    assert.match(v('convergence').textContent,/连续两轮改善不足.*第 1 轮/);
    assert.match(v('trace').textContent,/保留前值/);
    assert.match(v('assumptions').textContent,/不是精度保证/);
    assert.ok(!actions().includes('save'));
    await v('save').onclick();
    assert.equal(v('quality').hidden,false);
    assert.equal(v('rms').textContent,'0.100 px');
});

test('iterative simulation holds all eight captures for five seconds and finishes progress early',async()=>{
    const {v,actions,advance}=await setup({simulation:true,refine:true});
    v('again').onclick();const run=v('begin').onclick();await advance(0);
    const sequence=['codes','squares','crosses','refine-fit','refine-check','refine-fit','refine-check','final-check'];
    for(const [i,stage] of sequence.entries()){
        assert.equal(actions().at(-1),stage);assert.equal(v('progress').value,i);
        assert.equal(v('review').hidden,true);await advance(5000);
    }
    await run;assert.equal(v('progress').value,8);assert.equal(v('progress').max,8);
    assert.equal(v('review').hidden,false);
});

test('failed final verification does not offer save or replace saved calibration',async()=>{
    const {v,actions}=await setup({refine:true,fail:'final-check',saved:savedRecord});
    v('again').onclick();await v('begin').onclick();
    assert.equal(v('save').hidden,true);assert.ok(!actions().includes('save'));
    assert.match(v('error').textContent,/最终独立采集验证.*采集失败/);
    await v('cancel').onclick();assert.equal(v('saved-error').textContent,'0.200 px');
});

test('iterative client enforces capture budget even if server never converges',async()=>{
    const {v,actions}=await setup({refine:true,forceLoop:true});
    v('again').onclick();await v('begin').onclick();
    assert.equal(actions().filter(x=>['codes','squares','crosses','refine-fit','refine-check'].includes(x)).length,12);
    assert.equal(v('save').hidden,true);assert.match(v('error').textContent,/投影次数上限/);
});

test('adaptive quality stop still requires final verification and displays unmeasurable samples',async()=>{
    const {v,actions}=await setup({refine:true,qualityStop:true});
    v('again').onclick();await v('begin').onclick();
    assert.deepEqual(actions().slice(2),['codes','squares','crosses','refine-fit','final-check']);
    assert.equal(v('review').hidden,false);
    assert.match(v('trace').textContent,/64 × 64 px.*最短成像 42.0 相机 px.*识别未通过/);
    assert.match(v('trace').textContent,/停止原因：小方块边缘模糊/);
    assert.match(v('convergence').textContent,/保留初步标定.*100 px/);
    assert.ok(!actions().includes('save'));
});

test('quick recheck requires saved calibration and consent, never saves a fitted result',async()=>{
    const empty=await setup();assert.equal(empty.v('recheck-panel').hidden,true);
    const {v,actions,prompts}=await setup({saved:savedRecord,simulation:true});
    assert.equal(v('recheck-panel').hidden,false);
    await v('recheck').onclick();
    assert.match(v('recheck-result').textContent,/复核通过/);
    assert.match(v('recheck-result').textContent,/0.300 px/);
    assert.ok(actions().includes('recheck'));
    assert.ok(!actions().includes('save'));
    assert.equal(prompts.length,1);
    const no=await setup({saved:savedRecord,simulation:true,agree:false});
    await no.v('recheck').onclick();
    assert.ok(!no.actions().includes('open'));
});

test('recheck hardware validates explicit light parameters and shows acquisition error',async()=>{
    const {v,actions}=await setup({saved:savedRecord,fail:'recheck'});
    await v('recheck').onclick();
    assert.ok(!actions().includes('open'));
    assert.match(v('recheck-result').textContent,/填写/);
    v('recheck-seconds').valueAsNumber=1;v('recheck-pwm').valueAsNumber=50;
    await v('recheck').onclick();
    assert.match(v('recheck-result').textContent,/采集失败/);
    assert.equal(v('recheck-stop').hidden,true);
});

test('stopping during a simulated frame releases the camera without waiting for the timer',async()=>{
    const {v,actions,advance,hasTimer}=await setup({simulation:true});
    v('again').onclick();
    const run=v('begin').onclick();
    await advance(0);
    assert.ok(hasTimer());
    await v('cancel').onclick();
    await run;
    assert.equal(hasTimer(),false);
    await advance(5000);
    assert.deepEqual(actions(),['status','open','codes','close']);
    assert.equal(v('editor').hidden,true);
    assert.equal(v('sample').hidden,true);
});

test('auto meter is the first projection and included in one bounded confirmation',async()=>{
    assert.match(html,/id="vision-meter" type="checkbox" checked/);
    for(const refine of [false,true]){
        const {v,el,calls,prompts,actions}=await setup({refine});
        v('meter').checked=true;
        el('cam-manual').checked=true;
        v('again').onclick();
        assert.match(v('budget').textContent,refine?/13 次/:/4 次/);
        await v('begin').onclick();
        assert.equal(prompts.length,1);
        assert.match(prompts[0],refine?/最多 13 次.*最多 13 秒.*测光 1 次/:/4 次.*最多 4 秒.*测光 1 次/);
        assert.deepEqual(actions().slice(2,6),['meter','codes','squares','crosses']);
        assert.equal(actions().filter(x=>x==='meter').length,1);
        assert.match(v('counts').textContent,/12 个编码.*12 个方块.*12 个十字/);
        for(const r of calls.slice(2))assert.ok(r.auto_meter&&r.confirm_uv&&r.pwm===50&&r.seconds===1&&!r.manual);
    }
});

test('a failed or cancelled meter does not begin geometric calibration',async()=>{
    for(const opts of [{fail:'meter'},{during:async(action,v)=>{if(action==='meter')await v('cancel').onclick();}}]){
        const {v,actions}=await setup(opts);
        v('meter').checked=true;
        v('again').onclick();await v('begin').onclick();
        assert.deepEqual(actions(),['status','open','meter',opts.fail?'close':'/api/stop']);
        assert.equal(v('save').hidden,true);
    }
});

test('paper first, one UV consent for three sequential rounds, separate save',async()=>{
    const {v,calls,prompts,actions}=await setup();
    assert.deepEqual(actions(),['status']);
    assert.equal(v('editor').hidden,true);
    assert.equal(v('again').textContent,'开始标定');
    v('again').onclick();
    assert.equal(v('prepare').hidden,false);
    assert.equal(v('save').hidden,true);
    await v('begin').onclick();
    assert.equal(prompts.length,1);
    assert.match(prompts[0],/3 次.*1 秒.*PWM 50/);
    assert.deepEqual(actions(),['status','open','codes','squares','crosses']);
    for(const r of calls.slice(2))assert.ok(r.confirm_uv&&r.pwm===50&&r.seconds===1);
    assert.equal(v('review').hidden,false);
    assert.equal(v('max').textContent,'0.200 px');
    assert.equal(v('area').textContent,'32%');
    await v('save').onclick();
    assert.deepEqual(actions().slice(-2),['save','close']);
    assert.equal(v('saved').hidden,false);
    assert.equal(v('editor').hidden,true);
    assert.equal(v('again').textContent,'重新标定');
    assert.equal(v('saved-error').textContent,'0.200 px');
    assert.equal(v('data').hidden,false);
    assert.equal(v('data').open,false);
});

test('declining starts no camera; capture failure stops the sequence',async()=>{
    const a=await setup({agree:false});a.v('again').onclick();await a.v('begin').onclick();
    assert.deepEqual(a.actions(),['status']);
    const b=await setup({fail:'squares'});b.v('again').onclick();await b.v('begin').onclick();
    assert.deepEqual(b.actions(),['status','open','codes','squares','close']);
    assert.equal(b.v('save').hidden,true);
    assert.match(b.v('error').textContent,/第 2\/3 轮.*采集失败/);
});

test('stop inside an acquisition suppresses late frames and subsequent rounds',async()=>{
    const {v,calls,actions}=await setup({during:async(action,f)=>{
        if(action==='codes')await f('cancel').onclick();
    }});
    v('again').onclick();
    await v('begin').onclick();
    assert.deepEqual(actions(),['status','open','codes','/api/stop']);
    assert.equal(calls.at(-1).vision_session,'test');
    assert.equal(v('sample').hidden,true);
    assert.equal(v('editor').hidden,true);
});

test('saved overview hides the workflow; cancel recalibration retains results without a write',async()=>{
    const {v,actions}=await setup({saved:savedRecord});
    assert.equal(v('state').textContent,'已标定');
    assert.equal(v('editor').hidden,true);assert.equal(v('saved-results').hidden,false);
    assert.equal(v('saved-plane').textContent,savedRecord.plane);
    v('again').onclick();assert.equal(v('editor').hidden,false);assert.equal(v('saved').hidden,true);
    assert.equal(v('data').hidden,true);
    await v('mode-manual').onclick();assert.equal(v('manual-panel').hidden,false);
    await v('manual-cancel').onclick();
    assert.equal(v('editor').hidden,true);assert.equal(v('saved').hidden,false);
    assert.equal(v('data').hidden,false);assert.equal(v('state').textContent,'已标定');
    assert.deepEqual(actions(),['status']);
    assert.ok(!html.includes('id="vision-photo"'));
});

test('projection arrow shortcuts work without canvas focus, respect inputs, locks and bounds',async()=>{
    const {el,context:c,listeners}=await setup();
    c.visionPhoto='shot';c.location.hash='#projection';
    for(const axis of ['x','y'])Object.assign(el(axis),{value:0,min:-2560,max:2560});
    const key=(key,extra={})=>{const e={key,target:{closest:()=>null},preventDefault(){this.prevented=true;},...extra};listeners.keydown(e);return e;};
    assert.equal(key('ArrowRight').prevented,true);assert.equal(el('x').value,1);
    key('ArrowDown',{shiftKey:true});assert.equal(el('y').value,10);
    key('ArrowLeft');assert.equal(el('x').value,0);
    key('ArrowUp',{shiftKey:true});assert.equal(el('y').value,0);
    el('x').value=2559;key('ArrowRight',{shiftKey:true});assert.equal(el('x').value,2560);
    const count=c.invalidations;
    key('ArrowRight',{target:{closest:()=>({})}});key('ArrowRight',{ctrlKey:true});
    el('vision-lock').checked=true;key('ArrowRight');el('vision-lock').checked=false;
    for(const name of ['busy','submitting','settingsPending','visionPending']){c[name]=true;key('ArrowRight');c[name]=false;}
    c.connected=false;key('ArrowRight');c.connected=true;
    c.location.hash='#settings';key('ArrowRight');c.location.hash='#projection';
    c.document.querySelector=()=>({});key('ArrowRight');
    assert.equal(c.invalidations,count);
});

test('view magnification is adjustable and never edits the exposure image',async()=>{
    const {v,context:c}=await setup({saved:savedRecord});
    let zoomed=false;
    Object.assign(v('scroll'),{clientWidth:600,clientHeight:400,scrollLeft:0,scrollTop:0,
        style:{setProperty(k,value){this[k]=value;}},classList:{contains:()=>zoomed,toggle:(k,value)=>zoomed=value}});
    Object.defineProperties(c.interactionCanvas,{clientWidth:{get:()=>600*(Number(v('magnification').value)||100)/100},clientHeight:{get:()=>400*(Number(v('magnification').value)||100)/100}});
    v('magnification').value='250';v('magnification').oninput();
    assert.equal(v('zoom-value').textContent,'250%');assert.equal(v('scroll').style['--vision-zoom'],'250%');assert.equal(zoomed,true);
    v('magnification').value='400';v('magnification').oninput();assert.equal(v('zoom-value').textContent,'400%');
    v('zoom').onclick();assert.equal(v('magnification').value,'100');assert.equal(zoomed,false);assert.equal(v('scroll').scrollLeft,0);
    assert.equal(c.invalidations,undefined);
});
