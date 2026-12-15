// No input applications: compile and execute only the fixtures defined here.
import assert from "node:assert/strict";
import {execFileSync, spawn} from "node:child_process";
import {createHash} from "node:crypto";
import {copyFileSync, mkdtempSync, mkdirSync, readdirSync, writeFileSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {resolve, join, delimiter} from "node:path";
import {createInterface} from "node:readline";
import {cases} from "./quality-cases.mjs";
import {fixtureEnv} from "./fixture-env.mjs";

const root=mkdtempSync(join(tmpdir(),"droidasc-inline-"));
const bin=resolve(process.argv[2]);
const env=process.env;
const kt=env.KOTLIN_HOME;
const prog=name=>env.JAVA_HOME?join(env.JAVA_HOME,"bin",name):name;
const java=(...args)=>execFileSync(prog("java"),args,{encoding:"utf8"});
const javac=(dest,files,classpath)=>execFileSync(prog("javac"),
    ["-proc:none","-g","--release","8","-encoding","UTF-8","-classpath",classpath,
     "-d",dest,...files]);
const dir=name=>{const p=join(root,name); mkdirSync(p);return p;};
const src=(dest,name,text)=>{
    const p=join(dest,name);
    writeFileSync(p,text);
    return p;
};
const fixtures=cases.filter(([n])=>["Factory","CounterFactory",...(kt?["KFactory"]:[])].includes(n));
fixtures.push(["WideFactory","java",`
public class WideFactory {
    public static java.util.function.LongSupplier make(final long x) {
        return new java.util.function.LongSupplier(){
            public long getAsLong(){ return x; }
        };
    }
}`, "System.out.println(WideFactory.make(Long.MAX_VALUE).getAsLong());"]);
fixtures.push(["Computed","java",`
public class Computed {
    public static java.util.function.IntSupplier make(int base) {
        final int x = base + 1;
        return new java.util.function.IntSupplier(){
            public int getAsInt(){ return x; }
        };
    }
}`, "System.out.println(Computed.make(92).getAsInt());"]);

const child=spawn(bin,[],{env:fixtureEnv(root),stdio:["pipe","pipe","inherit"]});
const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
let id=0;
async function rpc(method,params) {
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
    const response=JSON.parse((await lines.next()).value);
    assert.equal(response.id,id);
    assert(!response.error,JSON.stringify(response.error));
    return response.result;
}
async function call(name,args) {
    const result=await rpc("tools/call",{name,arguments:args});
    assert(!result.isError,JSON.stringify(result.content));
    return result.structuredContent;
}
try {
    const original=dir("original"), rebuilt=dir("rebuilt"), dex=dir("dex");
    const cp=dest=>[dest,...(kt?[join(kt,"lib","kotlin-stdlib.jar")]:[])].join(delimiter);
    const files=fixtures.map(([name,ext,body])=>{
        // Force non-ASCII characters on both sides of a rewritten expression.
        if(name==="Factory") body=body.replace("class Factory {",`class Factory {
            public static String alpha(){return "你好";}
            public static String zeta(){return "Ω";}
        `);
        return src(root,name+"."+ext,"package quality"+(ext==="java"?";":"")+"\n"+body);
    });
    javac(original,files.filter(f=>f.endsWith(".java")),cp(original));
    if(kt) java("-cp",join(kt,"lib","*"),"org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
        "-kotlin-home",kt,"-jvm-target","1.8","-d",original,...files.filter(f=>f.endsWith(".kt")));
    const classes=join(original,"quality");
    java("-cp",join(env.NATIVE_ANDROID_TOOLS,"lib","d8.jar"),"com.android.tools.r8.D8",
        "--min-api","26","--output",dex,...readdirSync(classes).filter(n=>n.endsWith(".class")).map(n=>join(classes,n)));
    const runner=src(root,"Runner.java","package quality; public class Runner { public static void main(String[] args) {\n"+
        fixtures.map(([,,,test])=>"{"+test+"}").join("\n")+
        "\nSystem.out.println(Factory.alpha()+Factory.zeta());}}");
    javac(original,[runner],cp(original));
    await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"inline",version:"1"}});
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    const {analysis_id}=await call("load_artifact",{path:join(dex,"classes.dex")});
    const result=[], snapshots=[];
    const tool="apk_get_class_source";
    for(const [name] of fixtures){
        const params={analysis_id,class_name:"Lquality/"+name+";"};
        const plain=await call(tool,params);
        const aggregate=await call(tool,{...params,include_nested:true});
        const head=await call(tool,{...params,inline_anonymous:true,limit:37});
        const expectedInline=!["Computed","WideFactory"].includes(name);
        assert.equal(head.source_unit.layout,expectedInline?"inline_anonymous":"package_companions",name);
        let page=head, text="";
        const links=[];
        while(true){
            assert.equal(page.offset,Array.from(text).length);
            assert.deepEqual(page.source_unit,head.source_unit);
            links.push(...page.member_references);
            text+=page.source;
            if(page.next_offset===null)break;
            assert(page.next_offset>page.offset);
            page=await call(tool,{...params,inline_anonymous:true,limit:37,offset:page.next_offset});
        }
        assert.equal(createHash("sha256").update(text).digest("hex"),head.source_sha256);
        const chars=Array.from(text);
        const [parent,member]=head.source_unit.members;
        assert(member.anonymous && member.enclosing_method);
        if(expectedInline){
            assert.equal(parent.end,chars.length);
            assert(member.inlined_constructor);
            assert.match(chars.slice(member.start,member.end).join(""),/^new java\.util\.function\.\w+\(\) \{[\s\S]*\}$/);
            assert(!text.includes("class "+name+"$"));
            assert.equal(links.length+1,aggregate.member_references.length);
        }else{
            assert.equal(text,aggregate.source);
            assert.deepEqual(links,aggregate.member_references);
        }
        for(const link of links){
            const literal=chars.slice(link.start,link.end).join("");
            const simple=link.declaring_class.slice(1,-1).split("/").pop();
            assert.equal(literal,link.name==="<init>"?simple:link.name);
            if(link.declaring_class===member.class_name){
                assert(link.start>=member.start && link.end<=member.end);
            }
        }
        assert.equal((await call(tool,params)).source,plain.source);
        assert.equal((await call(tool,{...params,include_nested:true})).source,aggregate.source);
        result.push(src(rebuilt,name+".java",text));
        snapshots.push({class_name:params.class_name,inline_anonymous:true,source_sha256:head.source_sha256,layout:head.source_unit.layout});
        console.log("PASS",name,head.source_unit.layout,links.length,"links");
    }
    assert((await call("close_artifact",{analysis_id})).closed);
    javac(rebuilt,[...result,runner],cp(rebuilt));
    const run=dest=>java("-cp",cp(dest),"quality.Runner");
    const baseline=run(original);
    assert.equal(run(rebuilt),baseline);
    if(process.argv[3]){
        copyFileSync(join(dex,"classes.dex"),join(process.argv[3],"inline.dex"));
        src(process.argv[3],"inline.json",JSON.stringify(snapshots));
    }
    console.log("PASS inline and fallback javac, behavior",baseline.trim().split("\n").length,"lines");
} finally {
    child.stdin.end();
    rmSync(root,{force:true,recursive:true});
}
