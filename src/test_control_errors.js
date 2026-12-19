const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const html=readFileSync(join(__dirname,'control.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
function setup(){
    const elements=new Map();
    const el=id=>{
        if(!elements.has(id))elements.set(id,{hidden:false,textContent:'',attrs:{},classList:{remove(){}},
            setAttribute(name,value){this.attrs[name]=value;},removeAttribute(name){delete this.attrs[name];}});
        return elements.get(id);
    };
    const context=vm.createContext({el});
    vm.runInContext(script.slice(script.indexOf('function previewFailureInfo('),script.indexOf('async function preview()')),context);
    return {context,el};
}
test('legacy overflow errors preserve dimensions and suggest updating the server',()=>{
    const {context,el}=setup();
    context.error={message:'变换后图案 2560×1440 位于 (-233, -41)，超出 2560×1440；请缩小、调整位置或明确允许裁剪'};
    vm.runInContext('showPreviewError(error)',context);
    assert.equal(el('preview-feedback').hidden,false);
    assert.match(el('preview-state').textContent,/图案超出画布/);
    assert.match(el('preview-error').textContent,/\(-233, -41\)/);
    assert.match(el('preview-recovery').textContent,/重启旧版控制服务.*居中.*缩小/);
    assert.equal(el('preview-state').attrs.title,context.error.message);
    assert.ok(html.indexOf('id="preview-feedback"')<html.indexOf('class="drawing-tools"'));
    assert.equal((html.match(/id="preview-error"/g)||[]).length,1);
});
test('canvas overflow is normal feedback, with no crop opt-in control',()=>{
    assert.ok(!html.includes('id="allow_crop"'));
    assert.ok(!script.match(/flagFields=\[[^\]]*allow_crop/));
    assert.ok(html.includes('超出画布的部分不投影，移回即可恢复'));
    assert.ok(script.includes("meta.clipped?'预览已更新 · 画布外内容不投影':'预览已更新'"));
    assert.ok(!script.includes("warnings.push('已裁剪"));
});
test('known causes receive matching recovery suggestions without hiding raw message',()=>{
    const {context}=setup();
    for(const [message,category] of [
        ['图片文件不得超过 8 MB','图片或变换过大'],
        ['请先选择图片','尚未选择图片'],
        ['无法识别图片或当前解码器不支持','图片无法解码'],
        ['Failed to fetch','无法连接预览服务'],
        ['请刷新页面后重试','页面令牌失效'],
        ['请检查参数：缩放','参数不合法'],
        ['未分类错误 <script>','请查看原因'],
    ]){
        context.error={message};const result=vm.runInContext('previewFailureInfo(error)',context);
        assert.equal(result.category,category);assert.equal(result.reason,message);assert.ok(result.hint);
    }
});
test('retry or edit clears old error panel and stale tooltip',()=>{
    const {context,el}=setup();
    vm.runInContext('showPreviewError({});clearPreviewError()',context);
    assert.equal(el('preview-feedback').hidden,true);
    assert.equal(el('preview-error').textContent,'');assert.equal(el('preview-recovery').textContent,'');
    assert.equal(el('preview-state').attrs.title,undefined);
});
