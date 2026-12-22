// Run: node --test src/test_control_navigation.js (no browser or extra packages required).
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const html = readFileSync(join(__dirname, 'control.html'), 'utf8');
const version = readFileSync(join(__dirname, '..', 'VERSION'), 'utf8').trim();
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup(hash = '', simulation = true) {
    const elements = new Map();
    const el = id => {
        if (!elements.has(id)) elements.set(id, {
            hidden:false, disabled:false, checked:false, value:'', attributes:{},
            setAttribute(name, value) {this.attributes[name] = value;},
            removeAttribute(name) {delete this.attributes[name];},
            focus() {this.focused = true;},
        });
        return elements.get(id);
    };
    const events = {};
    const context = vm.createContext({el, simulation, location:{hash}, document:{title:''},
        window:{addEventListener:(name, fn) => events[name] = fn, scrollTo() {}},
        busy:false, submitting:false, settingsPending:false, connected:true,
        rendering:false, gesture:null, networkState:{can_add:true, can_connect:true},
        editFields:['source','file','scale'], moveFields:[], fresh:() => true, syncDrawingTools() {},
    });
    vm.runInContext(script.slice(script.indexOf('function buttons()'), script.indexOf('// Toolbar actions')), context);
    vm.runInContext(script.slice(script.indexOf('function showPage('), script.indexOf("el('axis-unit').onchange=")), context);
    return {context, el, events};
}

test('complete inline script parses', () => new vm.Script(script));
test('direct file opens show simulator instructions without starting API requests', () => {
    const help = {hidden:true};
    let visible;
    const document = {
        documentElement:{dataset:{mode:'hardware'}}, querySelectorAll:()=>[],
        getElementById:id=>id==='file-help'?help:null,
        body:{replaceChildren:node=>{visible=node;}},
    };
    vm.runInNewContext(script, {document,location:{protocol:'file:'}});
    assert.equal(visible, help);
    assert.equal(help.hidden, false);
    assert.ok(html.includes('href="http://127.0.0.1:8081/"'));
    assert.ok(html.includes('python3 src/simulate_control.py'));
});
test('direct settings link selects only settings; unknown fragments default to projection', () => {
    const {context, el, events} = setup('#settings');
    assert.equal(el('projection-page').hidden, true);
    assert.equal(el('settings-page').hidden, false);
    assert.equal(el('nav-settings').attributes['aria-current'], 'page');
    assert.equal(context.document.title, `[模拟] OpenDLP ${version} · 设置`);
    context.location.hash = '#unknown'; events.hashchange();
    assert.equal(el('settings-page').hidden, true);
    assert.equal(el('projection-page').hidden, false);
    assert.equal(el('nav-settings').attributes['aria-current'], undefined);
    assert.equal(el('projection-heading').focused, true);
});
test('round-trip navigation retains file/preview/drafts and revokes safety confirmations', () => {
    const {context, el, events} = setup('#projection', false);
    const file = {name:'test.png'};
    el('file').files = [file]; el('source').value = 'upload';
    el('scale').value = '75'; el('image').src = 'blob:test'; el('cal-name').value = 'draft';
    for (const hash of ['#settings', '#projection']) {
        for (const id of ['covered','wifi-confirm','wifi-add-confirm']) el(id).checked = true;
        context.location.hash = hash; events.hashchange();
        for (const id of ['covered','wifi-confirm','wifi-add-confirm']) assert.equal(el(id).checked, false);
        assert.equal(el('file').files[0], file);
        assert.equal(el('source').value, 'upload'); assert.equal(el('scale').value, '75');
        assert.equal(el('image').src, 'blob:test'); assert.equal(el('cal-name').value, 'draft');
        assert.equal(el('start').disabled, true);
    }
    assert.equal(context.document.title, `OpenDLP ${version} · 投影`);
});
test('busy task keeps shared stop enabled but settings writes locked, even after disconnect', () => {
    const {context, el} = setup('#settings');
    context.busy = true; context.connected = false;
    vm.runInContext('buttons()', context);
    assert.equal(el('global-stop').disabled, false);
    assert.equal(el('settings-task-note').hidden, false);
    for (const id of ['start','cal-save','defaults-save','network-refresh','wifi-add']) assert.equal(el(id).disabled, true);
    context.busy = false; vm.runInContext('buttons()', context);
    assert.equal(el('global-stop').disabled, true);
    assert.equal(el('settings-task-note').hidden, true);
});
test('active canvas gesture locks editing, exposure and settings controls', () => {
    const {context, el}=setup();context.gesture={id:1};el('covered').checked=true;
    vm.runInContext('buttons()',context);
    for(const id of ['source','file','scale','start','cal-save','defaults-save','network-refresh','wifi-add'])assert.equal(el(id).disabled,true);
});
test('shared stop delegates to existing stop action', () => {
    const {context, el} = setup('#settings');
    let stopped = 0;
    el('stop').click = () => stopped++;
    vm.runInContext(script.match(/el\('global-stop'\)\.onclick=.*?;/)[0], context);
    el('global-stop').onclick();
    assert.equal(stopped, 1);
});

function drawingSetup() {
    const state = setup();
    const {el, context} = state;
    for (const [id, value, min, max] of [['x',0,-2560,2560],['y',0,-1440,1440],['scale',100,1,400],['rotation',0,-180,180],['nudge-step',10,1,100]]) {
        Object.assign(el(id), {value, min, max});
    }
    context.numeric = id => Number(el(id).value);
    context.matrixCalibrated = false;
    vm.runInContext(script.slice(script.indexOf('function nudgePixels('),script.indexOf('function matrixGeometry(')), context);
    context.invalidations = 0;
    context.invalidate = () => {context.invalidations++; el('covered').checked = false;};
    vm.runInContext(script.slice(script.indexOf('function drawingAction('), script.indexOf('for(const button of drawingButtons){', script.indexOf('function drawingAction('))), context);
    state.action = name => vm.runInContext(`drawingAction(${JSON.stringify(name)})`, context);
    return state;
}
test('drawing toolbar moves by selected pixel step, centers, and invalidates confirmation', () => {
    const {el, context, action} = drawingSetup();
    el('covered').checked = true;
    action('right'); action('down');
    assert.equal(el('x').value, 10); assert.equal(el('y').value, 10);
    assert.equal(el('covered').checked, false);
    el('nudge-step').value = 100; action('left'); action('up');
    assert.equal(el('x').value, -90); assert.equal(el('y').value, -90);
    action('center'); assert.equal(el('x').value, 0); assert.equal(el('y').value, 0);
    assert.equal(context.invalidations, 5);
});
test('toolbar scaling and offsets clamp to existing limits', () => {
    const {el, action} = drawingSetup();
    el('scale').value=395; action('larger'); assert.equal(el('scale').value,400);
    el('scale').value=5; action('smaller'); assert.equal(el('scale').value,1);
    el('x').value=2560; action('right'); assert.equal(el('x').value,2560);
    el('y').value=-1440; action('up'); assert.equal(el('y').value,-1440);
});
test('rotation wraps without losing repeated quarter turns', () => {
    const {el, action} = drawingSetup();
    for (let i=0;i<4;i++) action('rotate-right');
    assert.equal(el('rotation').value,0);
    action('rotate-left'); assert.equal(el('rotation').value,-90);
    el('rotation').value=135.5; action('rotate-right'); assert.equal(el('rotation').value,-134.5);
});
test('drawing actions cannot change parameters while task or settings submission is active', () => {
    const {el, context, action} = drawingSetup();
    for (const flag of ['busy','submitting','settingsPending']) {
        context[flag]=true; action('right'); action('larger'); context[flag]=false;
    }
    assert.equal(el('x').value,0); assert.equal(el('scale').value,100);
    assert.equal(context.invalidations,0);
});
