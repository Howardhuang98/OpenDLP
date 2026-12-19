const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'control.html'),'utf8');
const script=source.slice(source.indexOf('async function initCamera()'),source.lastIndexOf('initialize();'));

function setup(hostname='127.0.0.1',allow=false){
    const elements={},events={},requests=[];
    const el=id=>{
        assert.ok(source.includes('id="'+id+'"'),id);
        return elements[id]??={checked:false,hidden:false,removeAttribute(k){delete this[k];}};
    };
    const on=(name,fn)=>{events[name]=fn;};
    const context=vm.createContext({el,simulation:false,busy:false,submitting:false,connected:true,
        location:{hostname,hash:'#settings'},window:{addEventListener:on},document:{addEventListener:on},
        setInterval:()=>1,clearInterval(){},clearTimeout(){},setTimeout:()=>1,performance:{now:()=>0},
        buttons(){},readResource:async url=>{
            requests.push({url});
            if(!allow)throw Error('未开放相机');
            return {access:'lan'};
        },post:async(url,data)=>{
            requests.push({url,data});
            return {json:async()=>data.action==='open'?{session:'a'}:{width:1280,height:1024,format:'BayerGB8',elapsed_ms:72}};
        }});
    vm.runInContext(script,context);
    return {el,requests,events,context};
}

test('LAN controls stay hidden when server denies camera access',async()=>{
    const {el,requests}=setup('opendlp.local');
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(el('cam-controls').hidden,true);
    assert.equal(el('cam-access').hidden,false);
    assert.deepEqual(requests,[{url:'/api/camera/status'}]);
});

test('LAN permission reveals controls but does not open a session or share pictures',async()=>{
    const {el,requests}=setup('192.168.0.8',true);
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(el('cam-controls').hidden,false);
    assert.equal(el('cam-open').disabled,true);
    assert.equal(el('cam-share').checked,false);
    assert.match(el('cam-access').textContent,/明文/);
    assert.deepEqual(requests,[{url:'/api/camera/status'}]);
    el('cam-safe').checked=true;
    el('cam-safe').onchange();
    await el('cam-open').onclick();
    assert.equal(requests[1].data.confirm,true);
    assert.equal(requests[1].data.share,false);
    assert.equal(el('cam-focus').disabled,true);
});

test('one click starts a bounded preview and reports actual arrival rate',async()=>{
    const {el,requests,context}=setup();
    let time=0,expiry,next,delay;
    context.performance.now=()=>time;
    context.setTimeout=(fn,ms)=>{
        if(ms===30000)expiry=fn;
        else{next=fn;delay=ms;}
    };
    context.post=async(url,data)=>{
        requests.push({url,data});
        return {json:async()=>data.action==='open'?{session:'a'}:{jpeg:'synthetic',wait_ms:0,interval_ms:100}};
    };
    assert.equal(requests.length,0);
    assert.match(source,/id="cam-fps"><option value="10" selected/);
    assert.equal(el('cam-start').disabled,false);
    await el('cam-start').onclick();
    assert.equal(requests[0].data.confirm,true);
    assert.equal(requests[0].data.share,true);
    assert.equal(requests[1].data.fps,10);
    assert.equal(el('cam-start').disabled,true);
    assert.match(el('cam-frame').src,/synthetic/);
    assert.equal(delay,0);
    assert.equal(el('cam-fps').disabled,false);
    el('cam-fps').value='5';
    time=200;
    await next();
    assert.equal(requests[2].data.fps,5);
    assert.match(el('cam-rate').textContent,/5\.0 FPS/);
    expiry();
    assert.equal(el('cam-frame').src,undefined);
    assert.equal(el('cam-rate').textContent,'');
    assert.equal(el('cam-start').disabled,false);
    assert.equal(el('cam-share').checked,false);
    assert.deepEqual(requests.map(r=>r.data.action||r.data.purpose),['open','preview','preview','close']);
    assert.ok(requests.every(r=>r.url.startsWith('/api/camera/')));
});

test('one-click preview blocks busy devices and cancels a late session without taking a frame',async()=>{
    const {el,requests,context,events}=setup();
    context.busy=true;
    await el('cam-start').onclick();
    assert.equal(requests.length,0);
    context.busy=false;
    const opening=el('cam-start').onclick();
    context.location.hash='#projection';
    events.hashchange();
    await opening;
    assert.deepEqual(requests.map(r=>r.data.action),['open','close']);
});

test('default numerical snapshot never opts into sending an image or projection',async()=>{
    const {el,requests,events,context}=setup();
    assert.equal(el('cam-open').disabled,true);
    el('cam-safe').checked=true;
    el('cam-safe').onchange();
    await el('cam-open').onclick();
    assert.equal(requests[0].data.share,false);
    assert.equal(el('cam-focus').disabled,true);
    assert.equal(el('cam-markers').disabled,true);
    await el('cam-shot').onclick();
    assert.match(el('cam-reading').textContent,/1280 × 1024/);
    context.document.hidden=true;
    events.visibilitychange();
    assert.equal(el('cam-session').hidden,true);
    assert.deepEqual(requests.map(r=>r.data.action||r.data.purpose),['open','snapshot','close']);
    assert.ok(requests.every(r=>r.url.startsWith('/api/camera/')));
});

test('closing during a preview suppresses a late frame and revokes consent',async()=>{
    const {el,context}=setup();
    el('cam-safe').checked=el('cam-share').checked=true;
    await el('cam-open').onclick();
    assert.equal(el('cam-focus').disabled,false);
    let complete;
    context.post=async (url)=>({json:()=>new Promise(resolve=>{complete=resolve;})});
    const pending=el('cam-focus').onclick();
    await new Promise(resolve=>setImmediate(resolve));
    el('cam-close').onclick();
    complete({jpeg:'obsolete'});
    await pending;
    assert.equal(el('cam-share').checked,false);
    assert.equal(el('cam-frame').src,undefined);
});

test('camera exposure and gain are opt-in, validated, and isolated from UV controls',async()=>{
    const {el,requests}=setup();
    el('cam-safe').checked=true;
    await el('cam-open').onclick();
    await el('cam-shot').onclick();
    assert.equal(requests.at(-1).data.manual,undefined);
    el('cam-manual').checked=true;
    el('cam-manual').onchange();
    assert.equal(el('cam-adjust').hidden,false);
    el('cam-exposure').valueAsNumber=501;
    el('cam-gain').valueAsNumber=4;
    await el('cam-shot').onclick();
    assert.equal(requests.length,2);
    assert.match(el('cam-error').textContent,/500/);
    el('cam-exposure').valueAsNumber=50;
    await el('cam-shot').onclick();
    const body=requests.at(-1).data;
    assert.equal(body.manual.exposure_ms,50);
    assert.equal(body.manual.gain_db,4);
    assert.equal(body.pwm,undefined);
    assert.equal(body.seconds,undefined);
    assert.ok(requests.every(r=>r.url.startsWith('/api/camera/')));
});

test('live preview takes changed settings only on its next scheduled request',async()=>{
    const {el,context,requests}=setup();
    let next;
    context.setTimeout=fn=>{next=fn;};
    el('cam-safe').checked=el('cam-share').checked=true;
    await el('cam-open').onclick();
    await el('cam-focus').onclick();
    assert.equal(el('cam-manual').disabled,false);
    el('cam-manual').checked=true;
    el('cam-manual').onchange();
    el('cam-exposure').valueAsNumber=NaN;
    await next();
    assert.match(el('cam-state').textContent,/暂停/);
    assert.equal(requests.length,2);
    el('cam-exposure').valueAsNumber=30;
    el('cam-gain').valueAsNumber=6;
    assert.equal(requests.length,2);
    await next();
    assert.equal(requests.at(-1).data.manual.exposure_ms,30);
    assert.equal(requests.at(-1).data.manual.gain_db,6);
    el('cam-close').onclick();
});

test('UV observation is per job, rate limited and closes without sending a UV command',async()=>{
    const {el,context,requests}=setup();
    context.location.hash='#projection';
    context.busy=true;
    let delay;
    context.setTimeout=(fn,ms)=>{delay=ms;};
    context.post=async(url,data)=>{
        requests.push({url,data});
        return {json:async()=>({jpeg:'synthetic',interval_ms:2000})};
    };
    el('uv-observe').checked=true;
    el('covered').checked=true;
    el('uv-observe').onchange();
    assert.equal(el('covered').checked,false);
    context.startObservation('sample');
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(delay,2000);
    assert.match(el('uv-view-image').src,/synthetic/);
    el('uv-view-close').onclick();
    assert.equal(el('uv-view-image').src,undefined);
    assert.equal(context.busy,true);
    assert.equal(requests.length,2);
    assert.equal(requests[1].data.close,true);
    assert.ok(requests.every(r=>r.url==='/api/camera/observe'));
});
