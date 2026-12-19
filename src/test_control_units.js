const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup(calibration=null){
    const elements=new Map();
    const make=()=>({value:'',textContent:'',style:{},children:[],attributes:{},
        append(...children){this.children.push(...children);},replaceChildren(){this.children=[];},
        setAttribute(k,v){this.attributes[k]=v;}});
    const el=id=>{if(!elements.has(id))elements.set(id,make());return elements.get(id);};
    const c=vm.createContext({el,simulation:false,savedSettings:{calibration},previewMeta:null,fresh:()=>true,
        document:{createElement:make}});
    vm.runInContext(script.slice(script.indexOf('function drawCoordinateAxes('),script.indexOf('function fillSettings(')),c);
    vm.runInContext(script.split('\n').find(line=>line.startsWith("el('preview-wrap').onpointermove=")),c);
    return {c,el};
}
const calibration={name:'台面',date:'2026-12-19',plane:'A',sx:0.05,sy:0.04};

test('uncalibrated canvas and axes use px automatically',()=>{
    const {c,el}=setup();el('axis-unit').value='mm';c.showCalibration();
    assert.equal(el('axis-unit').value,'px');
    assert.equal(el('canvas-size').textContent,'2560 × 1440 px');
    assert.equal(el('axis-y-title').textContent,'Y (px) ↓');
    assert.equal(el('coordinate-end').textContent,'2559, 1439 px ↘');
    assert.equal(el('cal-state').textContent,'未标定');assert.equal(el('cal-open').textContent,'开始标定');
    assert.equal(el('cal-results').hidden,true);assert.equal(el('cal-data').hidden,true);
});

test('loading or saving calibration switches both axes and canvas to mm',()=>{
    const {c,el}=setup(calibration);el('axis-unit').value='px';c.showCalibration();
    assert.equal(el('axis-unit').value,'mm');
    assert.equal(el('cal-state').textContent,'已标定');assert.equal(el('cal-open').textContent,'重新标定');
    assert.equal(el('cal-results').hidden,false);assert.equal(el('cal-result-size').textContent,'128.00 × 57.60 mm');
    assert.equal(el('canvas-size').textContent,'128.000 × 57.600 mm');
    assert.equal(el('axis-x').attributes['aria-label'],'X 轴（mm）');
    assert.equal(el('axis-y-title').textContent,'Y (mm) ↓');
    assert.equal(el('coordinate-end').textContent,'127.95, 57.56 mm ↘');
    assert.equal(el('axis-x').children[2].children[0].textContent,'32.00');
    assert.equal(el('axis-y').children[1].children[0].textContent,'14.40');
    c.showCalibration();assert.equal(el('axis-unit').value,'mm');
    c.savedSettings.calibration=null;c.showCalibration();assert.equal(el('axis-unit').value,'px');
    assert.equal(el('cursor').textContent,'坐标：—');
});

test('cursor coordinates follow the automatic display unit',()=>{
    const {c,el}=setup();
    el('preview-wrap').getBoundingClientRect=()=>({left:0,top:0,width:2560,height:1440});
    c.showCalibration();el('preview-wrap').onpointermove({clientX:100,clientY:200});
    assert.equal(el('cursor').textContent,'X: 100 px · Y: 200 px');
    c.savedSettings.calibration=calibration;c.showCalibration();
    el('preview-wrap').onpointermove({clientX:100,clientY:200});
    assert.equal(el('cursor').textContent,'X: 5.000 mm · Y: 8.000 mm');
});
