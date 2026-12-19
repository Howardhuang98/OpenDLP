const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];

test('software branding is OpenDLP in the initial title and page header',()=>{
    const version=readFileSync(join(__dirname,'..','VERSION'),'utf8').trim();
    assert.ok(html.includes(`<title>OpenDLP ${version} · 投影</title>`));
    assert.ok(html.includes(`<small id="version-label">${version}</small>`));
    assert.match(html,/<h1>OpenDLP<\/h1>/);
    assert.ok(!html.includes('DLP Control'));
    assert.ok(!html.includes('WISE DLP'));
});

test('each icon control has a unique accessible name, tooltip and local SVG',()=>{
    const tags=[...html.matchAll(/<(button|a)\b[^>]*data-icon="([^"]+)"[^>]*>/g)];
    assert.ok(tags.length>=20);
    const controls=tags.map(([tag,,icon])=>{
        const attrs=Object.fromEntries([...tag.matchAll(/([\w-]+)="([^"]*)"/g)].map(m=>[m[1],m[2]]));
        assert.ok(attrs['aria-label']);assert.ok(attrs.title);
        return {dataset:{icon},classList:{add(){}},getAttribute:name=>attrs[name],innerHTML:''};
    });
    assert.equal(new Set(controls.map(c=>c.getAttribute('aria-label'))).size,controls.length);
    const context=vm.createContext({document:{querySelectorAll:()=>controls}});
    vm.runInContext(script.slice(0,script.indexOf("const token=")),context);
    for(const control of controls){
        assert.match(control.innerHTML,/<svg.*aria-hidden="true".*focusable="false"/);
        assert.ok(control.dataset.tooltip);assert.ok(!control.innerHTML.includes('undefined'));
        assert.ok(!control.innerHTML.includes('http'));
    }
});

test('all static control ids remain unique and application references resolve',()=>{
    const ids=[...html.split('<script>')[0].matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
    assert.equal(ids.length,new Set(ids).size);
    const known=new Set(ids);
    for(const [,id] of script.matchAll(/\bel\('([^']+)'\)/g))assert.ok(known.has(id),id);
});

test('only secondary help is collapsed; errors and exposure confirmation stay outside details',()=>{
    const markup=html.split('<script>')[0];
    const expandedSurface=markup.replace(/<details\b[^>]*>[\s\S]*?<\/details>/g,'');
    for(const id of ['preview-feedback','preview-error','image-warning','covered','start','stop','global-stop']){
        assert.ok(expandedSurface.includes(`id="${id}"`),id);
    }
    assert.match(markup,/<button id="start"[^>]*>开始曝光<\/button>/);
    assert.match(markup,/<button id="global-stop"[^>]*>停止任务<\/button>/);
    assert.match(markup,/<aside class="inspector" aria-label="曝光与设备">/);
    assert.match(markup,/<details class="image-details"><summary>图像信息与尺寸标定/);
});
