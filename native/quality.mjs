// Recompile only the controlled inputs below. Never takes an application path.
import {execFileSync, spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {mkdtempSync,mkdirSync,writeFileSync,readdirSync,readFileSync} from "node:fs";
import {join,resolve,delimiter} from "node:path";
import {cases} from "./quality-cases.mjs";
import {checkStdio} from "./quality-stdio.mjs";
import {fixtureEnv} from "./fixture-env.mjs";
import assert from "node:assert/strict";

const binary = resolve(process.argv[2]);
const peer = resolve(process.env.NATIVE_PEER || "artifacts/aimard-asc-mcp");
const jdk = resolve(process.env.JAVA_HOME,"bin");
const kotlin = resolve(process.env.KOTLIN_HOME);
const stdlib = join(kotlin,"lib","kotlin-stdlib.jar");
const d8 = resolve(process.env.NATIVE_ANDROID_TOOLS,"lib","d8.jar");
const java = join(jdk,"java"), javac=join(jdk,"javac");
const root = mkdtempSync(resolve("artifacts/quality-"));
console.log("receipts",root);
const dir = (...names) => {const name=join(root,...names);mkdirSync(name,{recursive:true});return name;};
const put = (name,text) => {writeFileSync(name,text);return name;};
const run = (prog,args,options={}) => execFileSync(prog,args,{encoding:"utf8",...options});
const digest = path => createHash("sha256").update(readFileSync(path)).digest("hex");
const original = dir("original");
const inputs = cases.map(([name,ext,text])=>put(join(root,name+"."+ext),"package quality"+(ext==="kt"?"":";")+"\n"+text+"\n"));
const jopts=["-proc:none","--release","8","-g","-encoding","UTF-8"];
run(javac,[...jopts,"-d",original,...inputs.filter(p=>p.endsWith(".java"))]);
run(java,["-cp",join(kotlin,"lib","*"),"org.jetbrains.kotlin.cli.jvm.K2JVMCompiler","-kotlin-home",kotlin,
    "-jvm-target","1.8","-d",original,...inputs.filter(p=>p.endsWith(".kt"))]);
const names = readdirSync(join(original,"quality")).filter(n=>n.endsWith(".class")).map(n=>n.slice(0,-6)).sort();
const dexdir = dir("dex");
run(java,["-cp",d8,"com.android.tools.r8.D8","--min-api","26","--output",dexdir,...names.map(name=>join(original,"quality",name+".class"))]);
const dex=join(dexdir,"classes.dex");
const baseline=run("git",["-C",peer,"rev-parse","HEAD"]).trim();
assert.equal(run("git",["-C",peer,"status","--porcelain","--","asc_mcp"]).trim(),"");
const summary = {binary_sha256:digest(binary),peer_commit:baseline,dex_sha256:digest(dex),d8_sha256:digest(d8),
    kotlin_stdlib_sha256:digest(stdlib),javac:run(javac,["-version"]).trim(),cases:{}};
const py=process.env.NATIVE_PEER_PYTHON || ".venv/bin/python";
const comparator=JSON.parse(run(py,["-B","-c",`
import json,sys,os
from importlib.metadata import version
if os.getenv("NATIVE_PEER_SITE"):
    sys.path[:0]=os.environ["NATIVE_PEER_SITE"].split(os.pathsep)
sys.path.insert(0,sys.argv[1])
androguard_version=version("androguard")
from asc_mcp.analysis.asc_handler import AscHandler
data=open(sys.argv[2],"rb").read()
result={}
for name in sys.argv[3:]:
    try:
        result[name]=AscHandler().getclass_with_metadata(data,"Lquality/"+name+";")[0]
    except Exception as error:
        result[name]={"error":str(error)}
print(json.dumps({"sources":result,"androguard":androguard_version}))
`,peer,dex,...names]));
summary.androguard=comparator.androguard;
const generated={native:{},peer:comparator.sources};
for(const name of names){
    try {
        const rendered=JSON.parse(run(binary,[dex,"Lquality/"+name+";"],{env:fixtureEnv(root)}));
        assert.equal(rendered.next_offset,null);
        generated.native[name]=rendered.source;
    }catch(e){generated.native[name]={error:e.message};}
}
for (const [name,language,,test] of cases) {
    const group=names.filter(n=>n===name||n.startsWith(name+"$"));
    const runner="Runner"+name;
    const runnerFile=put(join(root,runner+".java"),"package quality; public class "+runner+" {public static void main(String[] args) throws Exception {\n"+test+"\n}}");
    const row=summary.cases[name]={language,group};
    let expected;
    for (const arm of ["original","native","peer"]){
        const output=dir(arm,name);
        const cp=[output,stdlib,...(arm==="original"?[original]:[])].join(delimiter);
        const metrics=row[arm]={};
        const sourceFiles=[];
        if (arm!=="original") {
            const parts=group.map(n=>generated[arm][n]);
            if(!parts.every(t=>typeof t==="string")){metrics.errors=parts.filter(t=>typeof t!=="string");continue;}
            for (const member of group)sourceFiles.push(put(join(output,member+".java"),generated[arm][member]));
            const all=parts.join("\n");
            metrics.bytes=Buffer.byteLength(all);
            metrics.nonempty_lines=all.split("\n").filter(s=>s.trim()).length;
            metrics.numbered_names=new Set(all.match(/\b(?:p|v)[0-9]+\b/g)||[]).size;
            metrics.debug_parameters=new Set(all.match(/\bp[0-9]+_[\w$]+\b/g)||[]).size;
            metrics.labels=(all.match(/\bgoto\b|\b(?:label|block)[0-9]+\b/g)||[]).length;
        }
        const result=spawnSync(javac,[...jopts,"-classpath",cp,"-d",output,...sourceFiles,runnerFile],{encoding:"utf8"});
        put(join(output,"compile.txt"),result.stderr);
        metrics.compiled=result.status===0;
        if(!metrics.compiled){assert.notEqual(arm,"original",result.stderr);continue;}
        const execution=spawnSync(java,["-cp",cp,"quality."+runner],{encoding:"utf8",timeout:5000});
        put(join(output,"output.txt"),execution.stdout);
        put(join(output,"stderr.txt"),execution.stderr);
        if(arm==="original"){assert.equal(execution.status,0,execution.stderr);expected=execution.stdout;}
        metrics.same_output=execution.status===0 && expected===execution.stdout;
        metrics.lines=execution.stdout.trimEnd().split("\n").length;
    }
    console.log(name,JSON.stringify(row));
}
summary.totals = {};
for(const arm of ["native","peer"]) {
    const rows=Object.values(summary.cases).map(record=>record[arm]);
    const sum=field=>rows.reduce((n,row)=>n+Number(row[field]??0),0);
    summary.totals[arm]={
        groups:rows.length,compiled:sum("compiled"),matched:sum("same_output"),
        matching_lines:rows.filter(row=>row.same_output).reduce((n,row)=>n+row.lines,0),
        numbered_names:sum("numbered_names"),debug_parameters:sum("debug_parameters"),
        nonempty_lines:sum("nonempty_lines"),bytes:sum("bytes"),labels:sum("labels")
    };
}
console.log(summary.totals);
put(join(root,"summary.json"),JSON.stringify(summary,null,2)+"\n");
if(process.env.NATIVE_QUALITY_STDIO==="1"){
    const units={};
    for (const arm of ["native","peer"]) {
        const receipt=await checkStdio({binary,peer,py,arm,root,dex,digest:summary.dex_sha256,names,sources:generated[arm],
            units:process.env.NATIVE_QUALITY_UNITS==="1"?units:undefined});
        put(join(root,arm+"-stdio.json"),JSON.stringify(receipt,null,2)+"\n");
        assert(Object.values(receipt.classes).every(c=>c.identical),arm+" stdio text differs from the compiler inputs");
        console.log("PASS",arm,"stdio matches compiler inputs",names.length);
    }
    for(const [name,text] of Object.entries(units)){
        const folder=dir("units",name);
        const cp=[folder,stdlib].join(delimiter);
        const file=put(join(folder,name+".java"),text);
        run(javac,[...jopts,"-cp",cp,"-d",folder,file,join(root,"Runner"+name+".java")]);
        const output=run(java,["-cp",cp,"quality.Runner"+name],{timeout:5000});
        assert.equal(output,readFileSync(join(root,"original",name,"output.txt"),"utf8"));
        put(join(folder,"output.txt"),output);
        console.log("PASS single compilation unit",name);
    }
}
assert.equal(summary.totals.native.matched,cases.length,"native reconstruction differed from controlled original; see summary.json");
