const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup(){
    const elements=new Map(),requests=[],urls=[];
    const make=()=>({textContent:'',children:[],hidden:false,disabled:false,open:false,attributes:{},
        append(...nodes){this.children.push(...nodes);},replaceChildren(){this.children=[];},
        setAttribute(k,v){this.attributes[k]=v;},removeAttribute(k){delete this.attributes[k];},
        pause(){},addEventListener(){},showModal(){this.open=true;},close(){this.open=false;}});
    const el=id=>{if(!elements.has(id))elements.set(id,make());return elements.get(id);};
    const c=vm.createContext({el,connected:true,location:{hash:'#projection'},document:{hidden:false,createElement:make},
        window:{addEventListener(){}},token:'test-token',AbortController,setTimeout,clearTimeout,Blob,
        URL:{createObjectURL(blob){urls.push(blob);return 'blob:'+urls.length;},revokeObjectURL(){}},
        otaLocked:()=>false,askConfirmation:async()=>false,post:async(path,payload)=>requests.push({path,payload})});
    vm.runInContext(script.slice(script.indexOf('// Machine status and exposure archive.'),script.indexOf('// End machine and history controls.')),c);
    return {c,el,requests,urls};
}

test('machine metrics use correct units; missing readings never look like zero',()=>{
    const {c,el}=setup();c.renderMachine({host:'树莓派',cpu_percent:12.5,memory_used:1024**3,memory_total:4*1024**3,temperature_c:45.5,uptime_seconds:90061});
    assert.equal(el('machine-memory').textContent,'25%');
    assert.equal(el('machine-memory').children[0].textContent,'1.0 GB / 4.0 GB');
    assert.equal(el('machine-cpu').textContent,'12.5%');
    assert.equal(el('machine-temperature').textContent,'45.5 °C');
    assert.equal(el('machine-uptime').textContent,'1天 1时 1分');
    c.renderMachine(null);
    for(const id of ['machine-cpu','machine-memory','machine-temperature','machine-disk','machine-uptime'])assert.equal(el(id).textContent,'—');
});

test('machine polling is settings-only, throttled, and clears stale values on failure',async()=>{
    const {c,el}=setup();let calls=0;c.readResource=async()=>{calls++;return {host:'本机',temperature_c:40};};
    await c.refreshMachine(true);assert.equal(calls,0);
    c.location.hash='#settings';await c.refreshMachine(true);await c.refreshMachine();assert.equal(calls,1);
    c.readResource=async()=>{throw Error('连接失败');};await c.refreshMachine(true);
    assert.equal(el('machine-temperature').textContent,'—');assert.equal(el('machine-message').textContent,'连接失败');
});

const record={id:'a'.repeat(32),created:'2026-12-19T12:00:00Z',state:'running',simulation:true,seconds:2,pwm:30};
test('history is on-demand, unchanged lists do not reload thumbnails, and active deletion is disabled',async()=>{
    const {c,el}=setup();let calls=0;c.readResource=async(path,blob)=>{calls++;return blob?new Blob(['png']):{records:[record],next:null};};
    await c.refreshHistory(true);assert.equal(calls,0);el('exposure-history').open=true;
    await c.refreshHistory(true);assert.equal(calls,2);
    const row=el('history-list').children[0];assert.equal(row.children[2].children[1].disabled,true);
    assert.match(row.children[1].children[1].textContent,/模拟 · 进行中/);
    await c.refreshHistory(true);assert.equal(calls,3);
    c.readResource=async()=>{throw Error('记录读取失败');};await c.refreshHistory(true);
    assert.equal(el('history-message').textContent,'记录读取失败');
    assert.equal(el('history-list').children.length,1);
});

test('history details use text, download snapshots, and never trigger exposure',async()=>{
    const {c,el,requests,urls}=setup();
    const config={seconds:1,pwm:22,frames:60,calibration:{name:'<img src=x onerror=alert(1)>'},image_meta:{editor:{scale:100}}};
    c.readResource=async(path,blob)=>blob?new Blob(['png']):{...record,state:'completed',config};
    await c.openHistory(record.id);
    assert.equal(el('history-dialog').open,true);
    assert.match(el('history-config').textContent,/<img/);
    assert.equal(el('history-config').innerHTML,undefined);
    assert.equal(JSON.parse(await urls[1].text()).config.pwm,22);
    assert.ok(el('history-image-download').download.endsWith('.png'));
    assert.equal(requests.length,0);
});

test('delete requires explicit confirmation and preserves error response',async()=>{
    const {c,el,requests}=setup(),button={disabled:false};
    await c.deleteHistory(record.id,button);assert.equal(requests.length,0);
    c.askConfirmation=async()=>true;
    c.post=async()=>{throw Error('曝光进行中，不能删除此记录');};
    await c.deleteHistory(record.id,button);assert.match(el('history-message').textContent,/曝光进行中/);
    assert.equal(button.disabled,false);
});

test('all history assets and machine requests use the control token',async()=>{
    const {c}=setup();let captured;
    c.fetch=async(path,options)=>{captured={path,options};return {ok:true,json:async()=>({host:'本机'})};};
    assert.equal((await c.readResource('/api/machine')).host,'本机');
    assert.equal(captured.options.headers['X-Control-Token'],'test-token');
});

test('selected repetitive disclaimers are removed while essential confirmations remain',()=>{
    for(const text of ['不会用默认 IP 代替实际状态','模拟开关与网络，重启模拟服务后重置','全部为示例网络，不读取或修改本机 Wi-Fi'])assert.ok(!html.includes(text));
    assert.match(html,/关闭 UV 遮光罩/);assert.match(html,/askConfirmation\('删除这次曝光的图片、配置和录像/);
});

test('history videos load with authenticated resource fetch and expose an MP4 download',async()=>{
    const {c,el,requests}=setup();const reads=[];
    c.readResource=async(path,blob)=>{reads.push(path);return blob?new Blob(['asset']):{...record,config:{seconds:1,pwm:20},video:{format:'MP4'}};};
    await c.openHistory(record.id);
    assert.ok(reads.includes('/api/history/'+record.id+'/video'));
    assert.equal(el('history-video').hidden,false);
    assert.equal(el('history-video-download').hidden,false);
    assert.ok(el('history-video-download').download.endsWith('.mp4'));
    assert.equal(requests.length,0);
});
