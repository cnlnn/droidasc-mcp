// Run from the checkout root. This deliberately uses only the controlled APK.
import { spawn, execFileSync } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import { resolve, join, dirname, delimiter } from "node:path";
import { fileURLToPath } from "node:url";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";
import { isDeepStrictEqual } from "node:util";
import { fixtureEnv } from "./fixture-env.mjs";
import { digest, exercise, resource, prompt, skip, references } from "./catalog-cases.mjs";
import { buildTypeFixture, exerciseTypeFixture } from "./catalog-type.mjs";

const root = resolve("artifacts/aimard-asc-mcp");
const git = (...args) => execFileSync("git", ["-C",root,...args],{encoding:"utf8"}).trim();
const commit = git("rev-parse","HEAD");
assert.equal(git("status","--porcelain","--","asc_mcp"),"","uncommitted peer runtime");
const bin = resolve(process.argv[2] ?? "native/target/release/droidasc-native");
const python = resolve(process.argv[3] ?? ".venv/bin/python");
const fixture = resolve("tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk");
const sha = path => digest(readFileSync(path));
const start = new Date().toISOString();
const output = join("artifacts/alpha6-catalog",start.replaceAll(":","-"));
const fixtureHash = sha(fixture);
const binaryHash = sha(bin);
const scripts = Object.fromEntries(["catalog.mjs","catalog-cases.mjs","fixture-env.mjs","catalog-type.mjs"].map(file=>
    [file,sha(fileURLToPath(new URL(file,import.meta.url)))]));
mkdirSync(output,{recursive:true});
const typeFixture=buildTypeFixture(output);
const roots=[dirname(fixture),dirname(typeFixture.path)].join(delimiter);
const peerExtra = process.env.ASC_PEER_DEPS ?? resolve("artifacts/acceptance-0.2.9-ci-39924775017/wheel-env/lib/python3.13/site-packages");
const peerEnv = {...process.env,ASC_MCP_TRANSPORT:"stdio",ASC_MCP_ALLOWED_ROOTS:roots,
    PYTHONPATH:[root,peerExtra].join(delimiter),PYTHONDONTWRITEBYTECODE:"1"};
const peerRuntime = JSON.parse(execFileSync(python,["-B","-c",
    'import asc_mcp,sys,json,importlib.metadata as m; print(json.dumps(dict(file=asc_mcp.__file__,python=sys.version.split()[0],packages={p:m.version(p) for p in ("androguard","mcp","mutf8")})))'],
    {env:peerEnv,encoding:"utf8"}));
assert.equal(resolve(peerRuntime.file),join(root,"asc_mcp/__init__.py"));
async function session(native, run) {
    const child = spawn(native ? bin : python, native ? [] : ["-B","-m","asc_mcp"], {
        stdio:["pipe","pipe","inherit"], env:native ? fixtureEnv(roots) : peerEnv,
    });
    const done = once(child,"close");
    const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let id = 0;
    const log = [];
    async function rpc(method, params={}) {
        const key = ++id;
        const event = {id:key,method,name:params.name,parameters:Object.keys(params.arguments??{})};
        if (params.arguments) {
            event.selectors = Object.fromEntries(Object.entries(params.arguments)
                .filter(([key])=>!["analysis_id","left_analysis_id","right_analysis_id","path"].includes(key)));
        }
        log.push(event);
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:key,method,params})+"\n");
        for (;;) {
            const line = await lines.next();
            assert(!line.done,"transport ended");
            const msg=JSON.parse(line.value);
            if (msg.id!==key) continue;
            event.bytes = Buffer.byteLength(line.value);
            event.sha256 = digest(line.value);
            event.ok = !msg.error && !msg.result?.isError;
            if (!event.ok) {
                const text = String(msg.error?.message ?? msg.result?.content?.[0]?.text ?? "tool error");
                event.error = text.includes("get_class_name") ? "get_class_name" : msg.error?.code ?? "tool_error";
                throw Error(String(event.error));
            }
            return msg.result;
        }
    }
    async function call(name,args) {
        assert.notEqual(name,skip);
        const reply = await rpc("tools/call",{name,arguments:args});
        assert(reply.structuredContent,"missing structuredContent");
        return reply.structuredContent;
    }
    async function page(name,args,field) {
        const collected = [];
        let cursor;
        const offsetOnly = native && name==="apk_get_string_constants";
        const seen = new Set();
        do {
            const next = cursor == null ? {} : offsetOnly ? {offset:cursor} : {cursor};
            const r = await call(name,{...args,limit:1,...next});
            assert(Array.isArray(r[field]));
            const count = r[field].length;
            assert(count<=1);
            log.at(-1).page={count,total:r.total,next_cursor:r.next_cursor,next_offset:r.next_offset,hint:r.hint};
            if (references.includes(name)) {
                if (r.total===0) assert(typeof r.hint==="string" && r.hint.trim().length>0,"missing empty-reference hint");
                else assert(!r.hint,"unexpected hint for a nonempty reference result");
            }
            collected.push(...r[field]);
            cursor = offsetOnly ? r.next_offset : r.next_cursor;
            if (native) assert.equal(r.next_offset, collected.length<r.total ? collected.length : null);
            if (cursor!=null && !offsetOnly) assert(typeof cursor==="string" && cursor.length>0);
            if (cursor == null) assert.equal(collected.length,r.total);
            else {
                assert(!seen.has(cursor) && r[field].length>0);
                seen.add(cursor);
            }
        } while (cursor!=null);
        return collected;
    }
    async function discover(capability,method,key) {
        if (!init.capabilities[capability]) return [];
        const result = [];
        const seen = new Set();
        let cursor;
        do {
            const response = await rpc(method,cursor ? {cursor} : {});
            result.push(...response[key]);
            cursor=response.nextCursor;
            assert(!cursor || !seen.has(cursor));
            seen.add(cursor);
        } while (cursor);
        return result;
    }
    let init;
    try {
        init = await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"catalog",version:"1"}});
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const catalogs = {
            protocol:init.protocolVersion,server:init.serverInfo,
            tools:await discover("tools","tools/list","tools"),
            resources:await discover("resources","resources/list","resources"),
            templates:await discover("resources","resources/templates/list","resourceTemplates"),
            prompts:await discover("prompts","prompts/list","prompts"),
        };
        return await run({native,catalogs,call,page,rpc,log});
    } finally {
        child.stdin.end();
        assert.equal((await done)[0],0);
    }
}

async function probe(api, baseline=api.catalogs) {
    const {catalogs,native,call,log} = api;
    const cases = {};
    async function test(key,fn,missing=false) {
        if (key===skip || missing) {
            cases[key]={status:key===skip?"excluded":"missing"};
            return;
        }
        const start = log.length;
        try {
            const observed = await fn();
            assert.notEqual(observed, undefined);
            cases[key]={status:"ok",observed};
        } catch (e) {
            cases[key]={status:"error",reason:e.message.slice(0,140)};
        }
        cases[key].calls = log.slice(start).map(e=>e.id);
    }
    let q,right;
    await test("load_artifact",async()=>{
        const a=await call("load_artifact",{path:fixture});
        const b=await call("load_artifact",{path:fixture});
        assert(a.analysis_id && b.analysis_id && a.analysis_id!==b.analysis_id);
        assert.equal(a.sha256,fixtureHash);
        assert.equal(b.sha256,fixtureHash);
        q={analysis_id:a.analysis_id};right={analysis_id:b.analysis_id};
        return a.sha256;
    });
    assert(q && right,"fixture failed to open");
    for(const {name} of baseline.tools){
        if (["load_artifact","close_artifact"].includes(name)) continue;
        await test(name,()=>exercise(api,name,q,right),!catalogs.tools.some(t=>t.name===name));
    }
    for(const t of baseline.templates){
        const template=catalogs.templates.find(v=>v.uriTemplate===t.uriTemplate);
        await test(t.name,()=>resource(api,template,q),!template);
    }
    for(const p of baseline.prompts){
        const template=catalogs.prompts.find(v=>v.name===p.name);
        await test(p.name,()=>prompt(api,template,q,right),!template);
    }
    await test("close_artifact",async()=>{
        for(const h of [q,right])assert((await call("close_artifact",h)).closed);
        return true;
    });
    assert(!log.some(e=>e.method==="tools/call" && e.name===skip));
    const typePagination=await exerciseTypeFixture(api,typeFixture);
    return {catalogs,cases,log,typePagination};
}

const peer = await session(false,a=>probe(a));
const native = await session(true,a=>probe(a,peer.catalogs));
assert.equal(sha(fixture),fixtureHash);
assert.equal(sha(typeFixture.path),typeFixture.sha256);
assert.equal(sha(bin),binaryHash);
assert.equal(git("rev-parse","HEAD"),commit);
const projections = {
    load_artifact:"SHA-256、独立双句柄",close_artifact:"两个句柄均已关闭",server_status:"本进程打开数",
    apk_get_summary:"包哈希、长度、归档项数、DEX 数",apk_get_manifest:"包名和组件 kind/name/exported 多重集；include_xml 开关及 XML 标记",
    apk_list_classes:"完整前缀列表、混合大小写 query 命中与未命中",apk_get_class_outline:"来源、父类、接口、方法完整描述符",
    apk_get_class_source:"四个固定标记、成员链接存在、数组表达式语法",
    apk_find_method_references:"精确描述符、四种类名与方法名组合和两组反例；比调用者、DEX、位置、操作码",
    apk_find_field_references:"精确字段、四种类名与字段名组合和两组反例；比调用者、DEX、位置、操作码",
    apk_find_type_instructions:"直接传 type_name，点名与 Dalvik 描述符；展开证据后比调用者、DEX、位置、操作码",
    apk_find_string_references:"两个重载的固定标记、DEX、完整调用者、位置和操作码",apk_search_strings:"固定编译标记、DEX 和池索引",
    apk_get_string_constants:"指定类的四个常量、方法身份、加载位置",apk_search_method_bodies:"return-object 的 DEX、完整方法、指令文本多重集",
    apk_search_members:"两个 choose 重载的名称、所属类、原型及 DEX",
    apk_disassemble_method:"直接按类名和方法名选择，验证可选 descriptor 与两个重载；比指令位置和操作码，统一为 code units",apk_get_class_hierarchy:"直接父类和接口",
    apk_get_call_graph:"按类名和方法名查询 Probe.marker 深度 2；原生比对双向与旧单向分页、重载及 describe→marker，竞品异常单列",
    apk_list_entries:"六种 kind 成员名和大小，合并后核验全部条目",apk_get_resource_content:"resources.arsc 完整字节哈希",
    apk_list_native_libraries:"仅空库清单",apk_get_signing_info:"v1/v2/v3/v3.1 标记，不含信任或验签",
    apk_diff:"内容相同的两个句柄、类增删数",apk_scan_secrets:"按范围不执行",
    artifact_class_source:"点名及编码描述符，固定标记及数组语法",artifact_manifest_xml:"MIME、包名、主 Activity",
};
const rows = [], params = [];
function result(entry,kind,keys,target) {
    const {name}=entry;
    const p=peer.cases[name], n=native.cases[name];
    const status=p.status==="excluded"?"excluded":n.status==="missing"?"missing":p.status==="error"?"peer_error":
        n.status==="error"?"native_error":isDeepStrictEqual(p.observed,n.observed)?"projection_match":"different";
    rows.push({kind,name,target:target?.name,status,peer:p.status,native:n.status,
        projection:projections[name]??"提示返回 user 文本且绑定全部实参，不执行提示内容"});
    const used = (api,key)=>api.log.some(log=>(api.cases[name].calls?.includes(log.id) ||
        (name==="apk_find_type_instructions" && ["cursor","offset"].includes(key) && api.typePagination.calls.includes(log.id)))
        && log.parameters.includes(key));
    for(const key of keys) {
        const nativeKeys = kind==="tool"?Object.keys(target?.inputSchema.properties??{}):
            kind==="prompt"?target?.arguments.map(v=>v.name)??[]:target?keys:[];
        const available = nativeKeys.includes(key);
        const peerSent=kind==="template"?p.status==="ok":used(peer,key);
        const nativeSent=kind==="template"?n.status==="ok":used(native,key);
        const state=status==="excluded"?"excluded":!available?"no_parameter":
            !peerSent?"not_exercised":p.status!=="ok"?"peer_error":n.status!=="ok"?"native_error":
            !nativeSent?"not_exercised":name===target.name?"sent":"adapted";
        const required=(tool,arg)=>kind==="tool" ? !!tool.inputSchema.required?.includes(arg) :
            kind==="template" || !!tool.arguments?.find(a=>a.name===arg)?.required;
        params.push({kind,name,key,target:available?key:null,peerSent,nativeSent,state,
            fixture:name==="apk_find_type_instructions" && key==="cursor"?"type-pagination":"android",
            peerRequired:required(entry,key),nativeRequired:available?required(target,key):null});
    }
}
for (const t of peer.catalogs.tools)
    result(t,"tool",Object.keys(t.inputSchema.properties??{}),native.catalogs.tools.find(v=>v.name===t.name));
for (const t of peer.catalogs.templates)
    result(t,"template",[...t.uriTemplate.matchAll(/\{([^}]+)\}/g)].map(m=>m[1]),native.catalogs.templates.find(v=>v.uriTemplate===t.uriTemplate));
for (const t of peer.catalogs.prompts)
    result(t,"prompt",t.arguments.map(a=>a.name),native.catalogs.prompts.find(v=>v.name===t.name));
const counts = (list,key) => Object.fromEntries([...new Set(list.map(v=>v[key]))].map(k=>[k,list.filter(v=>v[key]===k).length]));
const nativeOnly=native.catalogs.tools.map(t=>t.name).filter(name=>!rows.some(r=>r.target===name));
const summary={start,commit,binaryHash,fixtureHash,typeFixture,peerRuntime,scripts,nativeOnly,
    transport:"stdio",nativeVersion:native.catalogs.productVersion,
    peerServerHash:sha(join(root,"asc_mcp/server.py")),
    inventories:[peer,native].map(a=>({server:a.catalogs.server,tools:a.catalogs.tools.length,
        templates:a.catalogs.templates.length,prompts:a.catalogs.prompts.length,resources:a.catalogs.resources.length})),
    cases:counts(rows,"status"),parameters:counts(params,"kind"),parameterStates:counts(params,"state")};
const report=[
    "# Native 真实 MCP stdio 对照",
    "", "生成时间："+start+"；竞品提交 "+commit+"；原生 SHA-256 "+binaryHash+"。",
    "", "仅受控 Android 夹具 "+fixtureHash+"。projection_match 仅指所列投影相同；sent/adapted 仅表示发参或转换，不代表所有值或默认行为等价。not_exercised 表示未发参，常见于单页无后继游标。排除密钥扫描，不执行提示词内描述的工作流。",
    "", "|类别|竞品|原生路由|竞品执行|原生执行|对照|投影|","|---|---|---|---|---|---|---|",
    ...rows.map(r=>"|"+[r.kind,r.name,r.target??"—",r.peer,r.native,r.status,r.projection].join("|")+"|"),
    "", "原生另有以下工具未纳入本次竞品工作流对照，不计作领先："+nativeOnly.join("、")+"。",
    "", "辅助样本（仅类型游标）：独立合成 classes.dex "+typeFixture.sha256+"。两个 new-instance 调用点、每页一项，双端直接回传 next_cursor 至 cursor，原生另以旧 offset 核对第二页。",
    "", "方法、字段、类型和字符串引用分别验证空结果有非空 hint、正例无提示；不要求提示文本逐字相同。",
    "", "## 参数","", "|对象|参数|原生参数|竞品必填|原生必填|竞品发参|原生发参|状态|","|---|---|---|---|---|---|---|---|",
    ...params.map(p=>"|"+[p.name,p.key,p.target??"—",p.peerRequired,p.nativeRequired??"—",p.peerSent,p.nativeSent,p.state].join("|")+"|"),
];
for(const [name,value] of Object.entries({summary,peer,native,rows,params}))
    writeFileSync(join(output,name+".json"),JSON.stringify(value,null,2)+"\n",{flag:"wx"});
writeFileSync(join(output,"matrix.md"),report.join("\n")+"\n",{flag:"wx"});
console.log(JSON.stringify({output,...summary},null,2));
if (rows.some(r=>r.native==="error")) process.exitCode=1;
