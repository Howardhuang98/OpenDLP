// Run with node --test src/test_control_gestures.js. Executes the real inline handlers.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const html = readFileSync(join(__dirname,'control.html'),'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
function setup() {
    const elements=new Map(), documentEvents={}, windowEvents={};
    function el(id) {
        if(!elements.has(id)) {
            const classes=new Set();
            elements.set(id,{value:0,checked:false,style:{},events:{},dataset:{},
                classList:{add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name)},
                addEventListener(name,fn){this.events[name]=fn;}, focus(){},
                getBoundingClientRect(){return {width:1280,height:720};},
                setPointerCapture(id){this.capture=id;}, hasPointerCapture(id){return this.capture===id;},
                releasePointerCapture(){this.capture=null;},
            });
        }
        return elements.get(id);
    }
    el('scale').value=100;el('covered').checked=true;
    const context=vm.createContext({el,gesture:null,gestureMode:'move',busy:false,submitting:false,
        settingsPending:false,rendering:false,connected:true,valid:true,invalidations:0,previews:0,
        importedFile:null,fileCache:null,filePromise:null,flagFields:['fit','invert','binary','flip_x','flip_y'],
        previewMeta:{origin:[980,520],transformed_size:[600,400]},interactionCanvas:el('preview-wrap'),
        numeric:id=>Number(el(id).value), fresh:()=>context.valid,
        buttons(){}, invalidate(){context.invalidations++;el('covered').checked=false;},
        preview(){context.previews++;},sourceVisibility(){},showPreviewError(error){el('preview-error').textContent=error.message;},
        document:{querySelectorAll:()=>[],addEventListener:(name,fn)=>documentEvents[name]=fn},
        window:{addEventListener:(name,fn)=>windowEvents[name]=fn},
    });
    vm.runInContext(script.slice(script.indexOf('function gestureValues('),script.indexOf("el('start').onclick=")),context);
    const send=(name,extra={})=>el('preview-wrap').events[name]({pointerId:1,button:0,isPrimary:true,clientX:400,clientY:300,preventDefault(){},...extra});
    return {context,el,send,documentEvents,windowEvents};
}
test('gesture math respects pixel scale, shift constraint, rotation wrap, and scale bounds',()=>{
    const {context}=setup();
    const values=(mode,dx,dy,shift=false)=>vm.runInContext(`gestureValues({x:0,y:0,scale:100,rotation:170},${dx},${dy},'${mode}',${shift})`,context);
    assert.equal(values('move',20,40,true).x,0);assert.equal(values('move',20,40,true).y,40);
    assert.equal(values('move',9000,-9000).x,2560);assert.equal(values('move',9000,-9000).y,-1440);
    assert.equal(values('rotate',100,0).rotation,-175);
    assert.equal(values('rotate',100,0,true).rotation,-180);
    assert.equal(values('scale',0,-9000).scale,400);assert.equal(values('scale',0,9000).scale,1);
    assert.equal(values('scale',0,-60,true).scale,110);
});
test('drag updates parameters locally and renders once on release',()=>{
    const {context,el,send}=setup();
    send('pointerdown');assert.equal(el('covered').checked,false);
    send('pointermove',{clientX:450,clientY:325});
    assert.equal(el('x').value,100);assert.equal(el('y').value,50);
    assert.equal(context.previews,0);assert.match(el('image').style.transform,/translate\(50px,25px\)/);
    send('pointerup');assert.equal(context.previews,1);assert.equal(context.gesture,null);
    assert.equal(el('image').style.transform,'');assert.equal(el('preview-wrap').capture,null);
});
test('rotation and scaling gestures work on the same canvas',()=>{
    for(const mode of ['rotate','scale']) {
        const {context,el,send}=setup();context.gestureMode=mode;
        send('pointerdown');send('pointermove',{clientX:700,clientY:240});send('pointerup');
        if(mode==='rotate')assert.equal(el('rotation').value,90);
        else assert.equal(el('scale').value,122.1);
        assert.equal(context.previews,1);
    }
});
test('Escape, pointer cancel, lost capture and window blur revert temporary changes',()=>{
    for(const reason of ['escape','pointercancel','lostpointercapture','blur']) {
        const {context,el,send,documentEvents,windowEvents}=setup();
        send('pointerdown');send('pointermove',{clientX:450});
        if(reason==='escape')documentEvents.keydown({key:'Escape',preventDefault(){}});
        else if(reason==='blur')windowEvents.blur();else send(reason);
        assert.equal(el('x').value,0);assert.equal(context.gesture,null);
        assert.equal(context.previews,1);assert.equal(el('covered').checked,false);
    }
});
test('busy, disconnected, rendering or stale state cannot begin gesture',()=>{
    for(const [key,value] of [['busy',true],['settingsPending',true],['submitting',true],['connected',false],['rendering',true],['valid',false]]) {
        const {context,send}=setup();context[key]=value;send('pointerdown');
        assert.equal(context.gesture,null);assert.equal(context.previews,0);
    }
});
test('unrelated pointers cannot move or end a gesture, busy task cancels it',()=>{
    const {context,el,send}=setup();send('pointerdown');
    send('pointermove',{pointerId:2,clientX:500});send('pointerup',{pointerId:2});
    assert.equal(el('x').value,0);assert.notEqual(context.gesture,null);
    send('pointermove',{clientX:450});context.busy=true;send('pointermove',{clientX:500});
    assert.equal(el('x').value,0);assert.equal(context.gesture,null);assert.equal(context.previews,0);
});
test('click without movement withdraws confirmation without rerender',()=>{
    const {context,el,send}=setup();send('pointerdown');send('pointerup');
    assert.equal(context.invalidations,0);assert.equal(context.previews,0);assert.equal(el('covered').checked,false);
});
test('dragging stale canvas preserves the original preview failure cause',()=>{
    const {context,el,send}=setup();context.valid=false;
    el('preview-error').textContent='原因：图案超出 2560×1440';
    send('pointerdown');assert.equal(el('preview-error').textContent,'原因：图案超出 2560×1440');
    assert.equal(context.gesture,null);
});
test('import resets unsafe transforms, enables fit and preserves exposure values',()=>{
    const {context,el}=setup();el('x').value=99;el('invert').checked=true;el('seconds').value=3;
    vm.runInContext(script.slice(script.indexOf('function resetPrecisionSize('),script.indexOf('function precisionDimensions(')),context);
    el('size-width').value=300;el('size-height').value=200;
    vm.runInContext(script.slice(script.indexOf('function acceptImport('),script.indexOf("el('file').addEventListener('change'")),context);
    const file={name:'test.tiff',size:42};context.candidate=file;
    vm.runInContext('acceptImport(candidate)',context);
    assert.equal(context.importedFile,file);assert.equal(el('x').value,0);assert.equal(el('source').value,'upload');
    assert.equal(el('fit').checked,true);assert.equal(el('invert').checked,false);assert.equal(el('seconds').value,3);
    assert.equal(el('size-width').value,'');assert.equal(el('size-height').value,'');assert.equal(context.previewMeta,null);
    context.candidate={name:'too-large.tiff',size:8000001};vm.runInContext('acceptImport(candidate)',context);
    assert.equal(context.importedFile,file);assert.equal(context.previews,1);
});
