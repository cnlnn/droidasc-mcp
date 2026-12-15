// node native/diagnose.mjs artifacts/alpha14-real/compile-XXXXXX
// Local diagnostic receipt only. Includes generated lines, not APK execution.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {readFileSync,writeFileSync,readdirSync} from "node:fs";
import {join,resolve} from "node:path";
import {fileURLToPath} from "node:url";

const dir=resolve(process.argv[2]);
const java=resolve(process.env.CATALOG_JDK || "/opt/tools/environment/jdk-17","bin","java");
const lib=resolve(process.env.DROIDASC_MCP_SMALI_HOME || "artifacts/standalone-smali","lib");
const helper=fileURLToPath(new URL("DexDiagnosis.java",import.meta.url));
const hash=x=>createHash("sha256").update(x).digest("hex");
const sha=path=>hash(readFileSync(path));
const summaryBytes=readFileSync(join(dir,"summary.json"));
const summary=JSON.parse(summaryBytes);
const fixed=readFileSync(resolve("artifacts/alpha7-real/syntax-zUMsRw/summary.json"));
assert.equal(hash(fixed),"3425d021b90a8457609b9f372cfd9e83477731b36b688962dfbde903eb363ebc");
assert.equal(summary.selection_sha256,hash(fixed));
const fixtures=JSON.parse(fixed).apps;
const encode=s=>Buffer.from(s).toString("base64");
const decode=s=>Buffer.from(s,"base64").toString("utf8");
const member=l=>l.declaring_class+"->"+l.name+(l.kind==="field"?":":"")+l.descriptor;
const report={
    scope:"Native diagnostics with sibling DEX declaration headers only. Offsets in 16-bit code units from the start of the declaring method. Candidates require a line member link and an exact DEX operand (owner, name and descriptor) in that same method. No instruction inferred from proximity. Candidates do not prove causality or runtime dispatch.",
    summary_sha256:hash(summaryBytes),binary_sha256:summary.binary_sha256,script_sha256:sha(fileURLToPath(import.meta.url)),
    helper_sha256:sha(helper),dexlib:Object.fromEntries(readdirSync(lib).filter(n=>n.endsWith(".jar")).sort().map(n=>[n,sha(join(lib,n))])),
    apps:{},
};

function index(apk,inputs){
    const input=inputs.map(e=>encode(e.descriptor)+"\t"+encode(e.source)+"\n").join("");
    const result=execFileSync(java,["-Xmx768m","-cp",join(lib,"*"),helper,apk],{
        input,encoding:"utf8",env:{PATH:""},maxBuffer:64*1024*1024,timeout:180000});
    const classes=new Map(),flags=new Map();
    let current,method;
    for(const line of result.split(/\r?\n/)){
        if(!line)continue;
        const [tag,a,b,c]=line.split("\t");
        switch(tag){
            case "class":
                current={entry:b,ranges:[],methods:new Map()};
                classes.set(decode(a),current);
                break;
            case "range":current.ranges.push({start:Number(a),end:Number(b)});break;
            case "method":
                method={flags:Number(b),sites:new Map()};
                current.methods.set(decode(a),method);
                break;
            case "site":{
                const key=decode(c);
                if(!method.sites.has(key))method.sites.set(key,[]);
                method.sites.get(key).push({offset:Number(a),opcode:b});
                break;
            }
            case "flags":flags.set(decode(a),Number(b));break;
            default:throw Error("unexpected dexlib record");
        }
    }
    assert.equal(classes.size,inputs.length);
    return {classes,flags};
}

function classify(error,symbol,matched){
    if(symbol?.kind==="method"){
        if(matched.length && matched.every(m=>m.synthetic===true))return "unresolved_synthetic_method";
        return "unresolved_method";
    }
    if(symbol)return "unresolved_"+symbol.kind;
    if(error.category==="type" && error.message.includes("cannot be converted"))return "incompatible_types";
    return error.code.replace(/^compiler\.err\./,"");
}

function diagnose(evidence,errors,indexed){
    const {source,descriptor,entry}=evidence;
    const info=indexed.classes.get(descriptor);
    assert.equal(info.entry,entry);
    // Native offsets count code points, javac AST offsets count UTF-16 units.
    const units=[0];
    for(const ch of source)units.push(units.at(-1)+ch.length);
    const links=evidence.links.map(link=>{
        const start=units[link.start],end=units[link.end];
        assert(start>=0 && end>start && end<=source.length);
        return {...link,start,end,key:member(link),spelling:source.slice(start,end)};
    });
    const ranges=info.ranges.map(range=>{
        const declarations=links.filter(l=>l.declaration && l.kind==="method" &&
            l.declaring_class===descriptor && l.start>=range.start && l.end<=range.end);
        const key=declarations.length===1?declarations[0].key:null;
        return {...range,key,method:info.methods.get(key)};
    });
    const lines=source.split("\n"),starts=[0];
    for(const line of lines)starts.push(starts.at(-1)+line.length+1);
    return errors.map(error=>{
        const i=error.line-1;
        const text=lines[i]??null;
        const start=starts[i],end=starts[i+1]-1;
        const overlaps=r=>r.start<end && r.end>start;
        const enclosing=ranges.filter(overlaps);
        const range=enclosing.length===1?enclosing[0]:null;
        const method=range?.method;
        const candidates=[];
        const lineMembers=[];
        for(const link of links.filter(l=>!l.declaration && overlaps(l))){
            const flags=indexed.flags.get(link.key);
            const sites=method && link.start>=range.start && link.end<=range.end?
                method.sites.get(link.key) || []:[];
            lineMembers.push({member:link.key,kind:link.kind,spelling:link.spelling,column:link.start-start+1,
                synthetic:flags==null?null:Boolean(flags&0x1000),offsets:sites.map(s=>s.offset)});
            for(const site of sites)candidates.push({...site,member:link.key});
        }
        const match=error.message?.match(/^\s*symbol:\s+(\w+)\s+([^\s(]+)/m);
        const symbol=match?{kind:match[1],name:match[2]}:null;
        const kind=symbol?.kind==="method"?"method":symbol?.kind==="variable"?"field":null;
        const matched=kind?lineMembers.filter(m=>m.kind===kind && m.spelling===symbol.name && m.offsets.length):[];
        const symbolMembers=[...new Set(matched.map(m=>m.member))];
        const sites=[...new Map(candidates.map(c=>[c.offset,c])).values()].sort((a,b)=>a.offset-b.offset);
        return {...error,cluster:classify(error,symbol,matched),symbol,source_line:text,
            method:method?range.key:null,method_synthetic:method?Boolean(method.flags&0x1000):null,
            line_members:lineMembers,symbol_members:symbolMembers,candidates:sites,
            symbol_candidates:sites.filter(s=>symbolMembers.includes(s.member))};
    });
}

function stats(rows){
    const items=rows.flatMap(r=>r.errors);
    const clusters=[...new Set(items.map(e=>e.cluster))].sort();
    return {classes:rows.length,failed:rows.filter(r=>r.errors.length).length,errors:items.length,
        with_source:items.filter(e=>e.source_line!=null).length,with_method:items.filter(e=>e.method).length,
        with_candidates:items.filter(e=>e.candidates.length).length,
        with_symbol_candidates:items.filter(e=>e.symbol_candidates.length).length,
        clusters:Object.fromEntries(clusters.map(k=>[k,{
            errors:items.filter(e=>e.cluster===k).length,
            classes:rows.filter(r=>r.errors.some(e=>e.cluster===k)).length,
        }]).sort((a,b)=>b[1].errors-a[1].errors))};
}

for(const [app,part] of Object.entries(summary.apps)){
    const fixedApp=fixtures[app];
    assert(fixedApp && part.headers,"requires the pinned with_headers run");
    assert.equal(part.apk_sha256,fixedApp.apk_sha256);
    assert.deepEqual(part.dex,fixedApp.dex);
    const apk=resolve("artifacts/device-corpus-20260921",app+".apk");
    assert.equal(sha(apk),part.apk_sha256);
    assert.equal(part.rows.length,part.headers.rows.length);
    const inputs=part.rows.map((row,i)=>{
        const checked=part.headers.rows[i];
        assert.equal(row.descriptor,checked.descriptor);
        assert.equal(row.entry,checked.entry);
        assert.equal(row.evidence,hash(app+"\0"+row.descriptor)+".json");
        const bytes=readFileSync(join(dir,row.evidence));
        const evidence=JSON.parse(bytes);
        assert.equal(evidence.app,app);
        assert.equal(evidence.descriptor,row.descriptor);
        assert.equal(evidence.entry,row.entry);
        assert.equal(hash(evidence.source),row.native.source_sha256);
        assert.equal(hash(evidence.source),checked.native.source_sha256);
        return {evidence,digest:hash(bytes),errors:checked.native.errors};
    });
    const indexed=index(apk,inputs.filter(r=>r.errors.length).map(r=>r.evidence));
    const rows=inputs.map(({evidence,digest,errors},i)=>({
        descriptor:evidence.descriptor,entry:evidence.entry,evidence:part.rows[i].evidence,
        evidence_sha256:digest,source_sha256:part.rows[i].native.source_sha256,
        errors:errors.length?diagnose(evidence,errors,indexed):[],
    }));
    assert.equal(sha(apk),part.apk_sha256);
    report.apps[app]={apk_sha256:part.apk_sha256,dex:part.dex,rows,summary:stats(rows)};
}
report.overall=stats(Object.values(report.apps).flatMap(a=>a.rows));
assert.equal(report.overall.errors,Object.values(summary.with_headers.overall.native.diagnostics).reduce((a,b)=>a+b,0));
const target=join(dir,"diagnosis.json");
writeFileSync(target,JSON.stringify(report,null,2)+"\n",{mode:0o600});
console.log(target,JSON.stringify(report.overall));
