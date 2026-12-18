const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup(simulation=false){
    const elements=new Map();
    const el=id=>{
        if(!elements.has(id))elements.set(id,{value:'',checked:false,hidden:false,disabled:false,textContent:'',
            children:[],dataset:{},focus(){this.focused=true;},replaceChildren(){this.children=[];},append(child){this.children.push(child);},addEventListener(){}});
        return elements.get(id);
    };
    const context=vm.createContext({simulation,el,networkState:null,connected:true,busy:false,settingsPending:false,submitting:false,
        document:{createElement:()=>({dataset:{}})}});
    vm.runInContext(script.slice(script.indexOf('function wifiButtons('),script.indexOf('// Toolbar actions')),context);
    vm.runInContext('function buttons(){wifiButtons(false);}',context);
    vm.runInContext(script.slice(script.indexOf('function wifiTransportWarning('),script.indexOf('async function readNetwork(')),context);
    return {context,el};
}

test('HTTP permits the Wi-Fi form but shows a plaintext warning and still needs confirmation',()=>{
    const {context,el}=setup();
    context.data={can_add:true,credential_transport:false,profiles:[],interface:'wlan0',message:'Enabled'};
    vm.runInContext('showNetwork(data)',context);
    assert.equal(el('wifi-password').disabled,false);
    assert.equal(el('wifi-transport-warning').hidden,false);
    assert.match(el('wifi-transport-warning').textContent,/HTTP.*未加密.*截获/);
    assert.equal(el('wifi-add').disabled,true);
    el('wifi-ssid').value='Test';el('wifi-add-confirm').checked=true;
    vm.runInContext('wifiButtons(false)',context);
    assert.equal(el('wifi-add').disabled,false);
    vm.runInContext('wifiButtons(true)',context);
    assert.equal(el('wifi-add').disabled,true);
    assert.equal(el('wifi-password').disabled,true);
    vm.runInContext('showNetwork(data)',context);
    assert.equal(el('wifi-add-confirm').checked,false);
    assert.match(script,/askConfirmation\(`[^`]*wifiTransportWarning\(networkState\)/);
});

function networkData(){return {preferences:{revision:0,hotspot_enabled:true,wifi_enabled:true,default_uuid:'demo-lab'},controller:{available:true,applied_revision:0,hotspot_active:true,wifi_active:false,error:''},can_configure:true,can_connect:true,can_scan:true,can_add:true,profiles:[{uuid:'demo-lab',name:'Lab'},{uuid:'demo-home',name:'Home'}]};}

test('two switches separate desired settings from actual state and honor task locks',()=>{
    const {context,el}=setup(true);context.data=networkData();vm.runInContext('showNetwork(data)',context);
    assert.equal(el('hotspot-enabled').checked,true);assert.equal(el('wifi-enabled').checked,true);
    assert.match(el('hotspot-status').textContent,/正在广播/);assert.match(el('wifi-status').textContent,/未连接/);
    assert.equal(el('wifi-profile').value,'demo-lab');assert.match(el('wifi-default-hint').textContent,/默认：Lab/);
    assert.equal(el('wifi-default').disabled,true);el('wifi-confirm').checked=true;vm.runInContext('wifiButtons(false)',context);
    assert.equal(el('wifi-default').disabled,false);
    vm.runInContext('wifiButtons(true)',context);
    for(const id of ['hotspot-enabled','wifi-enabled','wifi-default','wifi-scan','wifi-connect'])assert.equal(el(id).disabled,true);
    context.data.controller={available:false,error:'请更新服务'};context.data.can_configure=false;vm.runInContext('showNetwork(data)',context);
    assert.match(el('hotspot-status').textContent,/状态未知/);assert.equal(el('hotspot-enabled').disabled,true);
    assert.equal(el('network-control-note').textContent,'请更新服务');
});

test('pending and failure states do not claim success or overwrite draft network choice',()=>{
    const {context,el}=setup();context.data=networkData();el('wifi-profile').value='demo-home';
    context.data.preferences.revision=1;vm.runInContext('showNetwork(data)',context);
    assert.equal(el('wifi-profile').value,'demo-home');assert.match(el('hotspot-status').textContent,/等待应用/);
    assert.match(el('network-control-note').textContent,/等待/);
    context.data.controller.error='Wi-Fi 密码或权限错误';vm.runInContext('showNetwork(data)',context);
    assert.equal(el('network-control-note').textContent,'Wi-Fi 密码或权限错误');assert.equal(el('network-retry').hidden,false);
});

function actionsSetup(){
    const state=setup(true),{context}=state;context.data=networkData();
    vm.runInContext('showNetwork(data)',context);
    vm.runInContext(script.slice(script.indexOf('async function configureNetwork('),script.indexOf("for(const id of ['wifi-ssid','wifi-password'")),context);
    return state;
}

test('switch cancel restores saved setting and never submits; confirmation sends revision only',async()=>{
    const {context,el}=actionsSetup();let calls=[];
    context.askConfirmation=async()=>false;context.post=async(...args)=>{calls.push(args);return {json:async()=>networkData()};};
    context.panelAction=async(_id,fn)=>fn();el('wifi-enabled').checked=false;
    await el('wifi-enabled').onchange();assert.equal(el('wifi-enabled').checked,true);assert.equal(calls.length,0);
    context.askConfirmation=async()=>true;el('wifi-enabled').checked=false;await el('wifi-enabled').onchange();
    assert.equal(calls.length,1);assert.equal(calls[0][0],'/api/network/configure');
    assert.deepEqual(JSON.parse(JSON.stringify(calls[0][1])),{kind:'wifi',enabled:false,revision:0,confirm:true});
});

test('scan renders names as text, blocks enterprise networks and selection clears password',()=>{
    const {context,el}=actionsSetup();context.scanned={networks:[{ssid:'<img src=x>',signal:80,security:'WPA2',mode:'wpa-psk',supported:true},{ssid:'Campus',signal:50,security:'802.1X',mode:null,supported:false}],message:'Done'};
    vm.runInContext('showScan(scanned)',context);
    const options=el('wifi-scan-results').children;assert.match(options[1].textContent,/<img src=x>/);assert.equal(options[1].innerHTML,undefined);assert.equal(options[2].disabled,true);
    el('wifi-password').value='old-secret';el('wifi-add-confirm').checked=true;el('wifi-scan-results').selectedOptions=[options[1]];
    el('wifi-scan-results').onchange();assert.equal(el('wifi-ssid').value,'<img src=x>');assert.equal(el('wifi-password').value,'');assert.equal(el('wifi-add-confirm').checked,false);assert.equal(el('wifi-password').focused,true);
});

test('TLS and simulation do not claim plaintext submission; missing metadata stays conservative',()=>{
    for(const [simulation,transport,warning] of [[false,true,false],[true,false,false],[false,undefined,true]]){
        const {context,el}=setup(simulation);
        context.data={can_add:true,credential_transport:transport,profiles:[]};
        vm.runInContext('showNetwork(data)',context);
        assert.equal(el('wifi-transport-warning').hidden,!warning);
        if(simulation)assert.match(el('wifi-add-hint').textContent,/测试密码/);
    }
});

test('HTTP change does not bypass deployment opt-in or disconnection locks',()=>{
    const {context,el}=setup();
    context.data={can_add:false,credential_transport:false,profiles:[],message:'网页联网未启用'};
    vm.runInContext('showNetwork(data)',context);
    assert.equal(el('wifi-password').disabled,true);
    assert.equal(el('wifi-add').disabled,true);
    assert.equal(el('wifi-transport-warning').hidden,true);
    assert.equal(el('wifi-add-hint').textContent,'网页联网未启用');
    context.data.can_add=true;vm.runInContext('showNetwork(data);connected=false;wifiButtons(false)',context);
    assert.equal(el('wifi-password').disabled,true);
    assert.equal(el('wifi-add').disabled,true);
});
