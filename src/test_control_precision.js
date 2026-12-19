const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const html=fs.readFileSync(path.join(__dirname,'control.html'),'utf8');
const script=html.slice(html.indexOf('function resetPrecisionSize('),html.indexOf('// End precision row.'));
function setup(calibration=null){
    const fields={};
    const el=id=>fields[id]??={value:'',checked:false,disabled:false,addEventListener(){},blur(){}};
    Object.assign(el('scale'),{value:100});el('source').value='test';el('precise-link').checked=true;
    for(const id of ['x','y','rotation'])Object.assign(el(id),{value:0,min:id==='rotation'?-180:id==='x'?-2560:-1440,max:id==='rotation'?180:id==='x'?2560:1440});
    const units=[{},{}];
    const c=vm.createContext({el,previewMeta:null,savedSettings:{calibration},connected:true,visionPending:false,visionPhoto:'',
        document:{activeElement:null,querySelectorAll:()=>units},buttons(){},
        numeric(id){const value=Number(el(id).value);if(!el(id).value||!Number.isFinite(value))throw Error('无效数值');return value;},
        invalidate(){c.invalidations=(c.invalidations||0)+1;c.syncPrecision();}});
    vm.runInContext(script,c);return {c,el,units};
}
test('precision row links dimensions by default and supports independent width and height',()=>{
    const {c,el}=setup();c.syncPrecision();assert.equal(el('precise-width').value,2560);
    el('precise-width').value='1280';c.applyPrecision('width');
    assert.equal(el('size-width').value,1280);assert.equal(el('size-height').value,720);
    el('precise-link').checked=false;el('precise-height').value='100';c.applyPrecision('height');
    assert.equal(el('size-width').value,1280);assert.equal(el('size-height').value,100);
    el('scale').value=50;c.syncPrecision();assert.equal(el('precise-width').value,640);assert.equal(el('precise-height').value,50);
    el('rotation').value=90;el('x').value=13;c.syncPrecision();
    assert.equal(el('precise-angle').value,90);assert.equal(el('precise-x').value,13);assert.equal(el('precise-width').value,640);
});
test('calibration converts dimensions and center-relative offsets to mm, rounded to pixels',()=>{
    const {c,el,units}=setup({sx:.04,sy:.05});c.syncPrecision();
    assert.equal(units[0].textContent,'mm');assert.equal(el('precise-width').value,102.4);
    el('precise-width').value='20';c.applyPrecision('width');assert.equal(el('size-width').value,500);
    el('precise-x').value='1.01';c.applyPrecision('x');assert.equal(el('x').value,25);assert.equal(el('precise-x').value,1);
    el('precise-y').value='-2';c.applyPrecision('y');assert.equal(el('y').value,-40);
    el('precise-angle').value='30';c.applyPrecision('angle');assert.equal(el('rotation').value,30);
});
test('invalid values, unknown upload dimensions and task locks cannot change the pattern',()=>{
    const {c,el}=setup();c.syncPrecision();
    for(const value of ['','NaN','0','9000']){el('precise-width').value=value;c.applyPrecision('width');assert.ok(el('precision-error').textContent);}
    assert.equal(c.invalidations,undefined);
    el('precise-x').value='99999';c.applyPrecision('x');assert.equal(el('x').value,0);
    c.syncPrecision(true);el('precise-width').value='100';c.applyPrecision('width');assert.equal(c.invalidations,undefined);
    c.syncPrecision();c.visionPhoto='photo';el('vision-lock').checked=true;c.syncPrecision();assert.equal(el('precise-x').disabled,true);
    c.visionPhoto='';el('source').value='upload';c.syncPrecision();assert.equal(el('precise-width').disabled,true);
});

test('typing is committed once on Enter or blur, not once per digit',()=>{
    const {c,el}=setup();c.syncPrecision();const width=el('precise-width');
    for(const value of ['8','80','800']){width.value=value;width.oninput();}
    assert.equal(c.invalidations,undefined);
    width.onkeydown({key:'Enter',preventDefault(){}});width.onblur();width.onchange();
    assert.equal(c.invalidations,1);assert.equal(el('size-height').value,450);
    width.value='640';width.oninput();width.onblur();assert.equal(c.invalidations,2);
    assert.equal(el('size-height').value,360);
});

test('dimension readout matches renderer half-pixel rounding',()=>{
    const {c,el}=setup();el('size-width').value=5;el('size-height').value=7;el('scale').value=50;
    c.syncPrecision();assert.equal(el('precise-width').value,2);assert.equal(el('precise-height').value,4);
});
