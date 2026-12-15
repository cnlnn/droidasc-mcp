// Only generated fixtures are assembled, compiled and inspected.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {fixtureEnv} from "./fixture-env.mjs";

const root=mkdtempSync(join(tmpdir(),"holder-"));
const dex=join(root,"sample.dex");
const put=(file,text)=>writeFileSync(join(root,file),text);
const tool=(name,...args)=>execFileSync(resolve(process.env.JAVA_HOME,"bin",name),
    args,{cwd:root,encoding:"utf8"});
const render=name=>{
    const args=[dex,"Lfixture/"+name+";"];
    const raw=process.argv[3]==="--radguard";
    if(raw)args.unshift("decompile");
    const text=execFileSync(resolve(process.argv[2]),args,{env:fixtureEnv(root),encoding:"utf8"});
    if(raw)return text;
    const page=JSON.parse(text);
    assert.equal(page.next_offset,null);
    if(name==="Holder")assert(!page.member_references.some(r=>r.name==="<init>"));
    return page.source;
};
try {
    const ctor=(params,access="public")=>`.method ${access} constructor <init>(${params})V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
`;
    const signature="Ljava/lang/String;IJ";
    for(const [name,methods] of [
        ["Base",ctor(signature)],["Hidden",ctor(signature,"private")],
        ["Overloaded",ctor(signature)+ctor("I")],["NoArg",ctor("")],
        ["Synthetic",ctor(signature,"public synthetic")],
    ])put(name+".smali",`.class public Lfixture/${name};
.super Ljava/lang/Object;
${methods}`);
    const cases=[
        ["Holder","Base"],["Ambiguous","Overloaded"],["Inaccessible","Hidden"],
        ["WithDefault","NoArg"],["Unavailable","Missing"],["CompilerOnly","Synthetic"],
        ["Instance","Base",".field private state:I"],
        ["Authored","Base",`.method public constructor <init>(${signature})V
    .locals 0
    invoke-direct {p0,p1,p2,p3,p4}, Lfixture/Base;-><init>(${signature})V
    return-void
.end method`],
    ];
    for(const [name,parent,body=""] of cases)put(name+".smali",`.class public Lfixture/${name};
.super Lfixture/${parent};
.field public static final ID:I = 7
${body}
`);
    tool("java","-cp",resolve(process.env.DROIDASC_MCP_SMALI_HOME,"lib","*"),
        "com.android.tools.smali.smali.Main","assemble",root,"-o",dex);
    for(const [name] of cases){
        const src=render(name);
        if(name!=="Holder"){
            assert(!src.includes("Java only:"),src);
            if(name==="Authored")assert.match(src,/public Authored\(/);
            continue;
        }
        assert.match(src,/Java only: no DEX constructor/);
        assert.match(src,/private Holder\(String p0, int p1, long p2\)/);
        assert.match(src,/super\(p0, p1, p2\);/);
        put("Holder.java",src);
    }
    put("Base.java",render("Base"));
    tool("javac","-proc:none","--release","17","-d",".","Base.java","Holder.java");
    const abi=tool("javap","-p","-s","fixture.Holder");
    assert.match(abi,/private fixture\.Holder\(java\.lang\.String, int, long\)/);
    assert.equal(abi.split("fixture.Holder(").length,2);
    console.log("PASS private Java-only holder constructor and seven evidence guards");
} finally {
    rmSync(root,{recursive:true,force:true});
}
