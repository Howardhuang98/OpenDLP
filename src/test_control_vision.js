const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const html=fs.readFileSync(path.join(__dirname,'control.html'),'utf8');
const script=html.slice(html.indexOf('async function initVision()'),html.indexOf('// Camera controls.'));

const savedRecord={id:'saved',plane:'白纸平面',max_px:.2,tolerance:1,coverage:32,matrix:[[1,0,0],[0,1,0],[0,0,1]],region:[[0,0],[1,0],[1,1],[0,1]]};
async function setup({agree=true,fail='',during=null,simulation=false,saved=null}={}){
    const fields={},calls=[],prompts=[];
    function el(id){
        assert.ok(html.includes(`id="${id}"`),id);
        return fields[id]??={value:'',checked:false,setAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];}};
    }
    const v=name=>el('vision-'+name);
    v('plane').value='白纸平面';v('limit').valueAsNumber=1;
    v('seconds').valueAsNumber=1;v('pwm').valueAsNumber=50;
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
                save:{enabled:true,saved:savedRecord},'manual-frame':{jpeg:'image',targets:[]},
                'manual-fit':{record:savedRecord}};
            return {json:async()=>result[data.action]||{count:12,max_px:.2,coverage:32,jpeg:'image'}};
        }});
    await vm.runInContext(script+'\ninitVision()',context);
    return {v,el,context,listeners,calls,prompts,actions:()=>calls.map(c=>c.action||c.url),advance,hasTimer:()=>!!timer};
}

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
