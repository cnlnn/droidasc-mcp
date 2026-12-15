// Synthetic, local compiler test; no external application is run.
import assert from "node:assert/strict";
import {execFileSync,spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {join,resolve} from "node:path";
import {tmpdir} from "node:os";
import {fixtureEnv} from "./fixture-env.mjs";

const dir=mkdtempSync(join(tmpdir(),"outline-"));
const dex=join(dir,"sample.dex");
const api="Lfixture/Helper$$ExternalSyntheticApiModelOutline0;";
const run=(tool,...args)=>execFileSync(resolve(process.env.JAVA_HOME,"bin",tool),args,{cwd:dir,encoding:"utf8"});
try {
    writeFileSync(join(dir,"Helper.smali"),`.class public abstract synthetic ${api}
.super Ljava/lang/Object;
.method public static synthetic size(Ljava/lang/String;)I
    .registers 1
    invoke-virtual {p0}, Ljava/lang/String;->length()I
    move-result p0
    return p0
.end method
.method public static synthetic reverse(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    .registers 2
    invoke-virtual {p1, p0}, Ljava/lang/String;->concat(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0
    return-object p0
.end method
.method public static synthetic display()Ljava/util/Locale$Category;
    .registers 1
    sget-object v0, Ljava/util/Locale$Category;->DISPLAY:Ljava/util/Locale$Category;
    return-object v0
.end method
.method public static synthetic reject(Ljava/lang/String;Ljava/lang/Throwable;)V
    .locals 1
    new-instance v0, Ljava/lang/IllegalArgumentException;
    invoke-direct/range {v0 .. p1}, Ljava/lang/IllegalArgumentException;-><init>(Ljava/lang/String;Ljava/lang/Throwable;)V
    throw v0
.end method
`);
    const uses=[
        ["size","Ljava/lang/String;","I","p0",""],
        ["display","","Ljava/util/Locale$Category;","","-object"],
        ["reverse","Ljava/lang/String;Ljava/lang/String;","Ljava/lang/String;","p0, p1","-object"],
    ];
    writeFileSync(join(dir,"Host.smali"),".class public Lfixture/Host;\n.super Ljava/lang/Object;\n"+
        uses.map(([name,args,type,regs,op])=>`.method public static ${name}(${args})${type}
    .locals 1
    invoke-static {${regs}}, ${api}->${name}(${args})${type}
    move-result${op} v0
    return${op} v0
.end method
`).join("")+`.method public static reject(Ljava/lang/String;Ljava/lang/Throwable;)V
    .locals 0
    invoke-static {p0,p1}, ${api}->reject(Ljava/lang/String;Ljava/lang/Throwable;)V
    return-void
.end method
`);
    run("java","-cp",resolve(process.env.DROIDASC_MCP_SMALI_HOME,"lib","*"),
        "com.android.tools.smali.smali.Main","assemble",dir,"-o",dex);
    const {source}=JSON.parse(execFileSync(resolve(process.argv[2]),[dex,"Lfixture/Host;"],{env:fixtureEnv(dir)}));
    assert.match(source,/return p\d+\.length\(\);/);
    assert.match(source,/throw new (?:java\.lang\.)?IllegalArgumentException\(p0, p1\);/);
    assert.match(source,/return java\.util\.Locale\.Category\.DISPLAY;/);
    assert.match(source,/\.findStatic\(fixture\.Helper\$\$ExternalSyntheticApiModelOutline0\.class, "reverse",/);
    assert.match(source,/return \$dex\$invoke\d+\$reverse\(p1, p2\);/);
    const companion="Lfixture/Observer$-CC;";
    writeFileSync(join(dir,"Intrinsics.smali"),`.class public Lkotlin/jvm/internal/Intrinsics;
.super Ljava/lang/Object;
.method public static checkNotNullParameter(Ljava/lang/Object;Ljava/lang/String;)V
    .locals 0
    return-void
.end method
`);
    writeFileSync(join(dir,"Observer.smali"),`.class public abstract synthetic ${companion}
.super Ljava/lang/Object;
.method public static $default$action(Lfixture/Observer;Ljava/lang/String;)V
    .locals 0
    const-string p0, "item"
    invoke-static {p1,p0}, Lkotlin/jvm/internal/Intrinsics;->checkNotNullParameter(Ljava/lang/Object;Ljava/lang/String;)V
    return-void
.end method
`);
    writeFileSync(join(dir,"Action.smali"),`.class public Lfixture/Action;
.super Ljava/lang/Object;
.implements Lfixture/Observer;
.method public action(Ljava/lang/String;)V
    .locals 0
    invoke-static {p0,p1}, ${companion}->$default$action(Lfixture/Observer;Ljava/lang/String;)V
    return-void
.end method
.method public static other(Lfixture/Observer;Ljava/lang/String;)V
    .locals 0
    invoke-static {p0,p1}, ${companion}->$default$action(Lfixture/Observer;Ljava/lang/String;)V
    return-void
.end method
`);
    const proto="(Ljava/lang/String;Ljava/lang/String;ILjava/lang/Object;)Ljava/lang/String;";
    writeFileSync(join(dir,"Facade.smali"),`.class public Lfixture/Facade;
.super Lfixture/Hidden;
`);
    writeFileSync(join(dir,"Hidden.smali"),`.class Lfixture/Hidden;
.super Ljava/lang/Object;
.method public static combine(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    .locals 0
    invoke-virtual {p0,p1}, Ljava/lang/String;->concat(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0
    return-object p0
.end method
.method public static synthetic combine$default${proto}
    .locals 2
    and-int/lit8 v1,p2,0x2
    const-string v0, "!"
    if-eqz v1,:given
    move-object p1,v0
    goto :call
    :given
    move-object v0,p1
    :call
    invoke-static/range {p0 .. p1}, Lfixture/Hidden;->combine(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0
    return-object p0
.end method`);
    for(const [cls,mask] of [["Defaults","const/4 v0,2"],["Dynamic","move v0,p2"]]){
        writeFileSync(join(dir,cls+".smali"),`.class public Lfixture/${cls};
.super Ljava/lang/Object;
.method public static run(Ljava/lang/String;Ljava/lang/String;I)Ljava/lang/String;
    .locals 2
    ${mask}
    const/4 v1,0
    invoke-static {p0,p1,v0,v1}, Lfixture/Facade;->combine$default${proto}
    move-result-object v0
    return-object v0
.end method`);
    }
    writeFileSync(join(dir,"Reader.smali"),`.class public abstract interface Lfixture/Reader;
.super Ljava/lang/Object;
.method public abstract read()I
.end method
.method public abstract declared()I
    .annotation system Ldalvik/annotation/Throws;
        value = { Lfixture/Missing; }
    .end annotation
.end method`);
    writeFileSync(join(dir,"Read.smali"),".class public Lfixture/Read;\n.super Ljava/lang/Object;\n"+
        ["read","declared"].map(name=>`.method public static ${name}(Lfixture/Reader;)I
    .locals 1
    :start
    invoke-interface {p0}, Lfixture/Reader;->${name}()I
    move-result v0
    :end
    .catch Lfixture/Missing; {:start .. :end} :missing
    return v0
    :missing
    move-exception v0
    const/4 v0,-1
    return v0
.end method
`).join(""));
    for(const [entry,files] of [["classes.dex",["Host.smali","Action.smali","Defaults.smali","Dynamic.smali","Read.smali"]],
        ["classes2.dex",["Helper.smali","Observer.smali","Intrinsics.smali","Hidden.smali","Facade.smali","Reader.smali"]]]){
        run("java","-cp",resolve(process.env.DROIDASC_MCP_SMALI_HOME,"lib","*"),
            "com.android.tools.smali.smali.Main","assemble",...files,"-o",entry);
    }
    run("jar","cf","fixture.zip","classes.dex","classes2.dex");
    const child=spawn(resolve(process.argv[2]),[],{cwd:dir,env:fixtureEnv(dir),stdio:["pipe","pipe","inherit"]});
    const closed=once(child,"close");
    const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let id=0;
    async function rpc(method,params){
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
        const msg=JSON.parse((await lines.next()).value);
        assert.equal(msg.id,id);
        assert(!msg.error && !msg.result.isError, JSON.stringify(msg));
        return msg.result.structuredContent;
    }
    const call=(name,args)=>rpc("tools/call",{name,arguments:args});
    try {
        await rpc("initialize",{protocolVersion:"2025-06-18",clientInfo:{name:"outline",version:"1"},capabilities:{}});
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const {analysis_id}=await call("load_artifact",{path:join(dir,"fixture.zip")});
        const get=class_name=>call("apk_get_class_source",{analysis_id,class_name});
        const defaults=(await get("Lfixture/Defaults;")).source;
        assert.match(defaults,/Facade\.combine\(\w+, "!"\)/,defaults);
        assert.match((await get("Lfixture/Dynamic;")).source,/combine\$default/);
        const read=(await get("Lfixture/Read;")).source;
        assert.match(read,/instanceof fixture\.Missing/,read);
        assert.match(read,/catch \(fixture\.Missing /,read);
        writeFileSync(join(dir,"Read.java"),read);
        writeFileSync(join(dir,"Defaults.java"),defaults);
        writeFileSync(join(dir,"Check.java"),`package fixture;
class Hidden {public static String combine(String a,String b){return a.concat(b);}}
class Facade extends Hidden {}
class Missing extends Exception {}
interface Reader { int read(); int declared() throws Missing; }
class Check implements Reader {
    Exception failure;
    public int declared() throws Missing { throw new Missing(); }
    public int read() { if(failure!=null)throw propagate(failure);return 9; }
    @SuppressWarnings("unchecked")
    static <E extends Throwable> RuntimeException propagate(Throwable t) throws E {throw (E)t;}
    public static void main(String[] args){
        if(!"OK!".equals(Defaults.run("OK","ignored",0)))throw new AssertionError();
        Check c=new Check();
        if(Read.read(c)!=9 || Read.declared(c)!=-1)throw new AssertionError();
        c.failure=new Missing();
        if(Read.read(c)!=-1)throw new AssertionError();
        c.failure=new java.io.IOException();
        try {Read.read(c);throw new AssertionError();}
        catch(Exception e){if(e!=c.failure)throw new AssertionError();}
    }
}`);
        run("javac","--release","8","-proc:none","-d",".","Defaults.java","Read.java","Check.java");
        run("java","-cp",".","fixture.Check");
        const split=(await get("Lfixture/Host;")).source;
        assert.match(split,/\$dex\$invokex\d+\$reverse/);
        const normalize=s=>s.replace(/\$dex\$invokex?\d+\$reverse/g,"reverse");
        assert.equal(normalize(split),normalize(source));
        const action=(await get("Lfixture/Action;")).source;
        assert.match(action,/Intrinsics\.checkNotNullParameter\(p1, "item"\);/);
        assert.match(action,/\$default\$action\(p0, p1\);/);
    } finally {
        child.stdin.end();
        await closed;
    }
    console.log("PASS cross-DEX platform forwarding, inherited masks, stripped vs declared throws and rethrow identity");
} finally {rmSync(dir,{recursive:true,force:true});}
