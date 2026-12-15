// Controlled DEX samples only. No application code is loaded or executed.
import assert from "node:assert/strict";
import {execFileSync,spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {mkdirSync, mkdtempSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {delimiter,join,resolve} from "node:path";
import {fixtureEnv} from "./fixture-env.mjs";

const binary = resolve(process.argv[2]);
const jdk = resolve(process.env.JAVA_HOME || "/opt/tools/environment/jdk-17", "bin");
const smali = resolve(process.env.DROIDASC_MCP_SMALI_HOME || "artifacts/standalone-smali", "lib", "*");
const root = mkdtempSync(join(tmpdir(), "contracts-smoke-"));
const put = (file,text) => writeFileSync(join(root,file),text);
const tool = (name,...args) => execFileSync(join(jdk,name+(process.platform==="win32"?".exe":"")),args,
    {cwd:root,encoding:"utf8",timeout:60000});

async function nestedSources() {
    const child = spawn(binary, [], {cwd:root, env:fixtureEnv(root), stdio:["pipe","pipe","inherit"]});
    const done = once(child,"exit");
    const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let id=0;
    async function rpc(method,params) {
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
        const reply=JSON.parse((await lines.next()).value);
        assert.equal(reply.id,id);
        assert(!reply.error && !reply.result.isError,JSON.stringify(reply));
        return reply.result.structuredContent;
    }
    const call = (name,args)=>rpc("tools/call",{name,arguments:args});
    try {
        await rpc("initialize",{protocolVersion:"2025-06-18",clientInfo:{name:"contracts",version:"1"},capabilities:{}});
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const {analysis_id}=await call("load_artifact",{path:join(root,"fixture.apk")});
        for(const name of ["Rethrow","Observe","Retained","CheckedCall","BroadCall"]){
            const q={analysis_id,class_name:"Lsample/"+name+";"};
            const page=await call("apk_get_class_source",{...q,nested_classes:true});
            assert.equal(page.source_unit.layout,"nested_classes");
            assert.equal(page.source_unit.members.length,2);
            assert.equal(page.next_offset,null);
            if(name==="Retained"){
                assert.match(page.source,/\$r8\$lambda\$run\(Throwable p0\) throws Throwable/);
                assert.doesNotMatch(page.source,/extends Throwable|Java interface declares none/);
            }else if(name==="BroadCall"){
                assert.doesNotMatch(page.source,/Object call\(\) throws/);
            }else{
                if(name==="CheckedCall") assert.match(page.source,/Object call\(\) throws Exception/);
                else {
                    assert.doesNotMatch(page.source,/\$r8\$lambda\$run\(Throwable p0\) throws/);
                    const physical=await call("apk_get_class_source",q);
                    assert.match(physical.source,/\$r8\$lambda\$run\(Throwable p0\) throws Throwable/);
                }
                put("unit/"+name+".java",page.source);
            }
        }
        await call("close_artifact",{analysis_id});
    } finally {
        child.stdin.end();
        assert.equal((await done)[0],0);
    }
}
try {
    for (const dir of ["api","app"]) mkdirSync(join(root,dir));
    const method = "choose(Ljava/lang/Number;)Ljava/lang/Number;";
    const ctor = parent => `.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, L${parent};-><init>()V
    return-void
.end method`;
    put("api/Chooser.smali",`.class public abstract interface Lsample/Chooser;
.super Ljava/lang/Object;
.method public abstract ${method}
.end method
`);
    put("api/Base.smali",`.class public abstract Lsample/Base;
.super Ljava/lang/Object;
.implements Lsample/Chooser;
${ctor("java/lang/Object")}
.method public ${method}
    .locals 0
    .annotation system Ldalvik/annotation/Signature;
        value = {"<R:Ljava/lang/Number;>(Ljava/lang/Number;)TR;"}
    .end annotation
    return-object p1
.end method
`);
    for (const name of ["Inherited","Declared","Abstract"]) {
        put("app/"+name+".smali",`.class public ${name==="Abstract"?"abstract":""} Lsample/${name};
.super Lsample/Base;
${ctor("sample/Base")}
${name==="Declared"?`.method public ${method}
    .locals 0
    const/4 v0, 0x0
    return-object v0
.end method`:""}
`);
    }
    const throws = `.annotation system Ldalvik/annotation/Throws;
        value = { Ljava/io/IOException; }
    .end annotation`;
    for (const name of ["Plain","Throws"]) {
        put("app/"+name+".smali",`.class public abstract interface Lsample/${name};
.super Ljava/lang/Object;
.method public abstract read()I
    ${name==="Throws"?throws:""}
.end method
`);
    }
    for (const [name,body] of Object.entries({
        Adapter: "invoke-interface {v0}, Lsample/Plain;->read()I",
        External: "invoke-static {}, Lsample/Unknown;->read()I",
        Checked: "invoke-interface {v0}, Lsample/Throws;->read()I",
        Explicit: "throw v0",
        Contract: "invoke-interface {v0}, Lsample/Plain;->read()I",
    })) {
        const delegateType = name==="Explicit"?"Ljava/io/IOException;"
            : name==="Checked"?"Lsample/Throws;":"Lsample/Plain;";
        put("app/"+name+".smali",`.class public Lsample/${name};
.super Ljava/lang/Object;
.implements Lsample/${name==="Contract"?"Throws":"Plain"};
.field public static delegate:${delegateType}
${ctor("java/lang/Object")}
.method public read()I
    .locals 1
    ${throws}
    sget-object v0, Lsample/${name};->delegate:${delegateType}
    ${body}
    ${name==="Explicit"?"":"move-result v0\n    return v0"}
.end method
`);
    }
    put("app/Factory.smali",`.class public Lsample/Factory;
.super Ljava/lang/Object;
${ctor("java/lang/Object")}
.method public supplier()Lsample/Supplier;
    .locals 1
    invoke-static {}, Lsample/Check;->supplier()Lsample/Supplier;
    move-result-object v0
    return-object v0
.end method
.method public register()V
    .locals 2
    invoke-virtual {p0}, Lsample/Factory;->supplier()Lsample/Supplier;
    move-result-object v0
    invoke-virtual {v0}, Lsample/Supplier;->get()Lsample/Task;
    move-result-object v0
    new-instance v1, Lsample/Factory$$ExternalSyntheticLambda0;
    invoke-direct {v1,v0}, Lsample/Factory$$ExternalSyntheticLambda0;-><init>(Lsample/Task;)V
    invoke-static {v1}, Lsample/Check;->register(Ljava/lang/Runnable;)V
    return-void
.end method
`);
    put("app/Sam.smali",`.class public final synthetic Lsample/Factory$$ExternalSyntheticLambda0;
.super Ljava/lang/Object;
.implements Ljava/lang/Runnable;
.field public final synthetic task:Lsample/Task;
.method public constructor <init>(Lsample/Task;)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput-object p1,p0,Lsample/Factory$$ExternalSyntheticLambda0;->task:Lsample/Task;
    return-void
.end method
.method public run()V
    .locals 1
    iget-object v0,p0,Lsample/Factory$$ExternalSyntheticLambda0;->task:Lsample/Task;
    invoke-virtual {v0}, Lsample/Task;->perform()V
    return-void
.end method
`);
    for (const [host,body] of [["Rethrow","throw p0"],["Observe",`if-eqz p0, :done
    instance-of v0,p0,Ljava/lang/IllegalStateException;
    if-eqz v0, :record
    invoke-virtual {p0},Ljava/lang/Throwable;->getCause()Ljava/lang/Throwable;
    move-result-object p0
    :record
    invoke-static {p0}, Lsample/Check;->observe(Ljava/lang/Throwable;)V
    :done
    return-void`],["Retained","throw p0"]]) {
        const iface = host+"Listener";
        const adapter = host+"$$ExternalSyntheticLambda0";
        const throwable = `.annotation system Ldalvik/annotation/Throws;
        value = { Ljava/lang/Throwable; }
    .end annotation`;
        put("api/"+iface+".smali",`.class public abstract interface Lsample/${iface};
.super Ljava/lang/Object;
.method public abstract accept(Ljava/lang/Object;)V
    ${host==="Retained"?throwable:""}
.end method
`);
        put("app/"+host+".smali",`.class public Lsample/${host};
.super Ljava/lang/Object;
.method private static synthetic lambda$run$0(Ljava/lang/Throwable;)V
    .locals ${host==="Observe"?1:0}
    ${throwable}
    ${body}
.end method
.method public static synthetic $r8$lambda$run(Ljava/lang/Throwable;)V
    .locals 0
    invoke-static {p0}, Lsample/${host};->lambda$run$0(Ljava/lang/Throwable;)V
    return-void
.end method
.method public static run(Ljava/lang/Object;)V
    .locals 1
    new-instance v0, Lsample/${adapter};
    invoke-direct {v0}, Lsample/${adapter};-><init>()V
    invoke-static {v0,p0}, Lsample/Check;->send(Lsample/${iface};Ljava/lang/Object;)V
    return-void
.end method
`);
        put("app/"+adapter+".smali",`.class public final synthetic Lsample/${adapter};
.super Ljava/lang/Object;
.implements Lsample/${iface};
${ctor("java/lang/Object")}
.method public final accept(Ljava/lang/Object;)V
    .locals 0
    check-cast p1, Ljava/lang/Throwable;
    invoke-static {p1}, Lsample/${host};->$r8$lambda$run(Ljava/lang/Throwable;)V
    return-void
.end method
`);
    }
    for (const [host,ex] of [["CheckedCall","Exception"],["BroadCall","Throwable"]]) {
        const adapter=host+"$$ExternalSyntheticLambda0";
        put("app/"+host+".smali",`.class public Lsample/${host};
.super Ljava/lang/Object;
.method private static synthetic lambda$call$0()Ljava/lang/Object;
    .locals 1
    .annotation system Ldalvik/annotation/Throws;
        value = { Ljava/lang/${ex}; }
    .end annotation
    invoke-static {}, Lsample/Nested;->value()Ljava/lang/Object;
    move-result-object v0
    return-object v0
.end method
.method public static synthetic $r8$lambda$call()Ljava/lang/Object;
    .locals 1
    invoke-static {}, Lsample/${host};->lambda$call$0()Ljava/lang/Object;
    move-result-object v0
    return-object v0
.end method
.method public static create()Ljava/util/concurrent/Callable;
    .locals 1
    new-instance v0, Lsample/${adapter};
    invoke-direct {v0}, Lsample/${adapter};-><init>()V
    return-object v0
.end method
`);
        put("app/"+adapter+".smali",`.class public final synthetic Lsample/${adapter};
.super Ljava/lang/Object;
.implements Ljava/util/concurrent/Callable;
${ctor("java/lang/Object")}
.method public final call()Ljava/lang/Object;
    .locals 1
    invoke-static {}, Lsample/${host};->$r8$lambda$call()Ljava/lang/Object;
    move-result-object v0
    return-object v0
.end method
`);
    }
    const adapterOf = name => name+"$$ExternalSyntheticLambda0";
    for (const host of ["Branched","Guarded","Hidden","HandlerWork"]) {
        const adapter=adapterOf(host);
        put("app/"+host+".smali",`.class public final Lsample/${host};
.super Ljava/lang/Object;
.field ${host==="Hidden"?"private ":""}enabled:Z
.method hit(I)V
    .locals 0
    return-void
.end method
.method private synthetic lambda$guard$0(I)V
    .locals 1
    iget-boolean v0, p0, Lsample/${host};->enabled:Z
    if-nez v0, :start
    return-void
    :start
    invoke-virtual {p0,p1}, Lsample/${host};->hit(I)V
    :end
    return-void
    ${host==="Guarded"?".catch Ljava/lang/IllegalStateException; {:start .. :end} :end":""}
    ${host==="HandlerWork"?`.catch Ljava/lang/IllegalStateException; {:start .. :end} :other
    :other
    invoke-virtual {p0,p1}, Lsample/${host};->hit(I)V
    return-void`:""}
.end method
.method public synthetic lambda$guard$0$${host}(I)V
    .locals 0
    invoke-direct {p0,p1}, Lsample/${host};->lambda$guard$0(I)V
    return-void
.end method
`);
        put("app/"+adapter+".smali",`.class public final synthetic Lsample/${adapter};
.super Ljava/lang/Object;
.source "lambda"
.implements Ljava/util/function/IntConsumer;
.field public final synthetic receiver:Lsample/${host};
.method public synthetic constructor <init>(Lsample/${host};)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput-object p1,p0,Lsample/${adapter};->receiver:Lsample/${host};
    return-void
.end method
.method public final accept(I)V
    .locals 1
    iget-object v0,p0,Lsample/${adapter};->receiver:Lsample/${host};
    invoke-virtual {v0,p1}, Lsample/${host};->lambda$guard$0$${host}(I)V
    return-void
.end method
`);
    }
    const intrinsics="Lkotlin/jvm/internal/Intrinsics;";
    const parameterCheck="checkNotNullParameter(Ljava/lang/Object;Ljava/lang/String;)V";
    put("app/Intrinsics.smali",`.class public final ${intrinsics}
.super Ljava/lang/Object;
.method public static checkNotNull(Ljava/lang/Object;)V
    .locals 0
    if-nez p0, :done
    invoke-static {}, ${intrinsics}->fail()V
    :done
    return-void
.end method
.method public static ${parameterCheck}
    .locals 0
    if-nez p0, :done
    invoke-static {}, ${intrinsics}->fail()V
    :done
    return-void
.end method
.method private static fail()V
    .locals 1
    new-instance v0, Ljava/lang/NullPointerException;
    invoke-direct {v0}, Ljava/lang/NullPointerException;-><init>()V
    throw v0
.end method
`);
    for (const name of ["PreChecked","OtherPrefix"]) {
        put("app/"+name+".smali",`.class public Lsample/${name};
.super Lsample/CheckedBase;
.method public constructor <init>(Ljava/lang/String;Ljava/lang/String;)V
    .locals 1
    const-string v0, "left"
    invoke-static {p1,v0}, ${intrinsics}->${parameterCheck}
    ${name==="OtherPrefix"?"invoke-static {}, Lsample/Check;->sideEffect()V":""}
    const-string v0, "right"
    invoke-static {p2,v0}, ${intrinsics}->${parameterCheck}
    invoke-direct {p0,p1,p2}, Lsample/CheckedBase;-><init>(Ljava/lang/String;Ljava/lang/String;)V
    return-void
.end method
`);
    }
    const markerCtor = "<init>(Ljava/lang/String;Ljava/lang/String;ILkotlin/jvm/internal/DefaultConstructorMarker;)V";
    put("app/Choice.smali",`.class public Lsample/Choice;
.super Ljava/lang/Object;
.method public constructor <init>(Ljava/lang/String;)V
    .locals 2
    const-string v0, "value"
    invoke-static {p1,v0}, ${intrinsics}->${parameterCheck}
    const/4 v0, 0x0
    const/4 v1, 0x2
    invoke-direct {p0,p1,v0,v1,v0}, Lsample/Choice;->${markerCtor}
    return-void
.end method
.method public synthetic constructor ${markerCtor}
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
`);
    for (const name of ["CheckedMask","MissingGuard","ChangedMask"]) {
        put("app/"+name+".smali",`.class public Lsample/${name};
.super Ljava/lang/Object;
.method public static make(Ljava/lang/String;)Lsample/Choice;
    .locals 3
    ${name==="MissingGuard"?"":"invoke-static {p0}, "+intrinsics+"->checkNotNull(Ljava/lang/Object;)V"}
    new-instance v0, Lsample/Choice;
    const/4 v1, 0x0
    const/4 v2, ${name==="ChangedMask"?"0x1":"0x2"}
    invoke-direct {v0,p0,v1,v2,v1}, Lsample/Choice;->${markerCtor}
    invoke-virtual {v0}, Ljava/lang/Object;->hashCode()I
    return-object v0
.end method
`);
    }
    put("app/Read.smali",`.class public Lsample/Read;
.super Ljava/lang/Object;
.method public static wrap(I)I
    .locals 0
    return p0
.end method
.method public static fetch(I)I
    .locals 0
    invoke-static {p0}, Lsample/Check;->probe(I)I
    move-result p0
    return p0
.end method
.method public static read(I)I
    .locals 1
    :start
    invoke-static {p0}, Lsample/Read;->fetch(I)I
    move-result v0
    invoke-static {v0}, Lsample/Read;->wrap(I)I
    move-result v0
    :end
    return v0
    .catch Ljava/io/IOException; {:start .. :end} :io
    :io
    move-exception v0
    if-eqz p0, :empty
    const/4 v0, -0x2
    return v0
    :empty
    const/4 v0, -0x1
    return v0
.end method
`);
    for (const [dir,dex] of [["api","classes.dex"],["app","classes2.dex"]])
        tool("java","-cp",smali,"com.android.tools.smali.smali.Main","assemble",dir,"-o",dex);
    tool("jar","cf","fixture.apk","classes.dex","classes2.dex");
    function render(name) {
        const result=JSON.parse(execFileSync(binary,[join(root,"fixture.apk"),"Lsample/"+name+";"],{
            env:fixtureEnv(root),encoding:"utf8",timeout:30000,
        }));
        assert.equal(result.next_offset,null);
        put(name+".java",result.source);
        return result.source;
    }
    assert.match(render("Inherited"),/return super\.choose\(p0\);/);
    assert.doesNotMatch(render("Declared"),/super\.choose/);
    assert.doesNotMatch(render("Abstract"),/super\.choose/);
    assert.match(render("Factory"),/Factory\.this\.supplier\(\)\.get\(\)/);
    const pre = render("PreChecked");
    assert.match(pre,/super\(switch \(0\)/);
    assert(pre.indexOf('"left"')<pre.indexOf('"right"') && pre.indexOf('"right"')<pre.indexOf("yield "));
    assert.doesNotMatch(render("OtherPrefix"),/switch \(0\)/);
    assert.match(render("CheckedMask"),/new sample\.Choice\(p\d+\)/);
    for(const name of ["MissingGuard","ChangedMask"])
        assert.match(render(name),/DefaultConstructorMarker/);
    for (const name of ["Branched","Guarded"]) {
        const sam = render(adapterOf(name));
        assert.doesNotMatch(sam,/lambda\$guard/);
        assert.match(sam,/callbackArg0\.hit\(callbackArg1\)/);
        if(name==="Guarded")assert.match(sam,/catch \(IllegalStateException /);
    }
    for (const name of ["Hidden","HandlerWork"])
        assert.match(render(adapterOf(name)),/lambda\$guard/);
    assert.match(render("Adapter"),/read\(\) \/\* DEX throws java\.io\.IOException;/);
    const rethrow = render("Rethrow");
    assert.match(rethrow,/throw \(E\) p0;/);
    assert.match(rethrow,/public static void \$r8\$lambda\$run\(Throwable p0\) throws Throwable/);
    assert.match(render("Observe"),/observe\(callbackArg0\)/);
    assert.match(render("Read"),/instanceof java.io.IOException/);
    assert.doesNotMatch(render("Retained"),/<E extends Throwable>/);
    for (const name of ["External","Checked","Explicit","Contract"])
        assert.match(render(name),/read\(\) throws java\.io\.IOException/);

    // Compile the Java-facing generic parent and replace only the interface
    // signature, mirroring a shrinker that retained metadata on just one side.
    const javac = (...files) => tool("javac","-proc:none","--release","8","-d",".",...files);
    put("Chooser.java","package sample; public interface Chooser { <R extends Number> R choose(Number n); }");
    put("Base.java",`package sample;
public abstract class Base implements Chooser {
    @SuppressWarnings("unchecked") public <R extends Number> R choose(Number n) { return (R)n; }
}`);
    javac("Chooser.java","Base.java");
    put("Chooser.java","package sample; public interface Chooser { Number choose(Number n); }");
    javac("Chooser.java");
    put("Check.java",`package sample;
interface Plain { int read(); }
interface RethrowListener { void accept(Object x); }
interface ObserveListener { void accept(Object x); }
class Branched {
    boolean enabled;
    int count;
    void hit(int value){count+=value;}
}
class Guarded {
    boolean enabled;
    final UnsupportedOperationException failure = new UnsupportedOperationException();
    int count;
    void hit(int value){
        count++;
        if(value==1)throw new IllegalStateException();
        if(value==2)throw failure;
    }
}
class Supplier {
    Task get() { Check.calls++; return Check.task; }
}
class Task {
    int count;
    void perform() { count++; }
}
public class Check {
    static Throwable observed;
    static int probe(int n) { if (n<=0) Rethrow.run(observed); return n; }
    static void observe(Throwable t) { observed=t; }
    static void send(RethrowListener l,Object t) { l.accept(t); }
    static void send(ObserveListener l,Object t) { l.accept(t); }
    static int calls;
    static Task task = new Task();
    static Runnable action;
    static Supplier supplier() { calls++; return new Supplier(); }
    static void register(Runnable r) { action=r; }
    public static void main(String[] args) {
        Branched b=new Branched();
        java.util.function.IntConsumer branch = new Branched$$ExternalSyntheticLambda0(b);
        branch.accept(8); b.enabled=true; branch.accept(5);
        if(b.count!=5)throw new AssertionError();
        Guarded g=new Guarded();
        java.util.function.IntConsumer guarded = new Guarded$$ExternalSyntheticLambda0(g);
        guarded.accept(2); g.enabled=true; guarded.accept(1);
        try {guarded.accept(2); throw new AssertionError();}
        catch(UnsupportedOperationException e){if(e!=g.failure)throw new AssertionError();}
        if(g.count!=2)throw new AssertionError();
        try {new Guarded$$ExternalSyntheticLambda0(null).accept(1); throw new AssertionError();}
        catch(NullPointerException expected){}
        Throwable checked = new java.io.IOException("identity");
        try { Rethrow.run(checked); throw new AssertionError(); }
        catch (Throwable t) { if (t!=checked) throw new AssertionError(t); }
        Observe.run(checked); Observe.run(null);
        if (observed!=checked) throw new AssertionError();
        observed=null;
        Observe.run(new IllegalStateException(checked));
        if (observed!=checked) throw new AssertionError("reassigned callback argument");
        if (Read.read(7)!=7 || Read.read(0)!=-1 || Read.read(-7)!=-2) throw new AssertionError();
        observed = new RuntimeException("unmatched");
        try { Read.read(0); throw new AssertionError(); }
        catch (Throwable t) { if (t!=observed) throw new AssertionError(t); }
        Chooser c = new Inherited();
        Number n=12345;
        if (c.choose(n)!=n || new Declared().choose(n)!=null) throw new AssertionError();
        Adapter a=new Adapter();
        Adapter.delegate=()->43;
        if (a.read()!=43) throw new AssertionError();
        RuntimeException failure=new RuntimeException();
        Adapter.delegate=()->{throw failure;};
        try { a.read(); throw new AssertionError(); }
        catch (RuntimeException e) { if (e!=failure) throw new AssertionError(); }
        new Factory().register();
        Task first=task;
        if (calls!=2 || first.count!=0) throw new AssertionError();
        task=new Task();
        action.run(); action.run();
        if (calls!=2 || first.count!=2 || task.count!=0) throw new AssertionError();
    }
}`);
    javac("Check.java","Inherited.java","Declared.java","Adapter.java","Factory.java","Observe.java","Rethrow.java","Read.java",
        adapterOf("Guarded")+".java",adapterOf("Branched")+".java");
    tool("java","-cp",".","sample.Check");
    mkdirSync(join(root,"unit"));
    await nestedSources();
    put("unit/Nested.java",`package sample;
public class Nested {
    static final java.io.IOException failure=new java.io.IOException("identity");
    static Object value() throws java.io.IOException {throw failure;}
    public static void main(String[] args) {
        try { CheckedCall.create().call(); throw new AssertionError(); }
        catch(Exception e){if(e!=failure) throw new AssertionError(e);}
        try { new Rethrow.Rethrow$$ExternalSyntheticLambda0().accept(failure); throw new AssertionError(); }
        catch(Throwable t){if(t!=failure)throw new AssertionError(t);}
        Observe.Observe$$ExternalSyntheticLambda0 l = new Observe.Observe$$ExternalSyntheticLambda0();
        l.accept(failure);
        l.accept(null);
        if(Check.observed!=failure)throw new AssertionError();
    }
}`);
    tool("javac","-proc:none","--release","17","-cp",".","-d","unit",
        "unit/Observe.java","unit/Rethrow.java","unit/CheckedCall.java","unit/Nested.java");
    tool("java","-cp","unit"+delimiter+".","sample.Nested");
    put("Intrinsics.java",`package kotlin.jvm.internal;
public final class Intrinsics {
    public static void checkNotNullParameter(Object value,String name){
        if(value==null)throw new NullPointerException(
            Thread.currentThread().getStackTrace()[2].getMethodName()+":"+name);
    }
    public static void checkNotNull(Object value){
        if(value==null)throw new NullPointerException("caller");
    }
}`);
    put("ConstructorCheck.java",`package sample;
class CheckedBase {
    static int count;
    final String value;
    CheckedBase(String a,String b){count++;value=a+b;}
}
class Choice {
    static int count;
    final String value;
    Choice(String s){count++;value=s;}
}
public class ConstructorCheck {
    public static void main(String[] ignored){
        for(String s : new String[]{null,"x"}){
            try {new PreChecked(s,null);throw new AssertionError();}
            catch(NullPointerException ex) {
                String expected=s==null?"<init>:left":"<init>:right";
                if(!expected.equals(ex.getMessage()))throw new AssertionError(ex);
            }
        }
        if(!"ab".equals(new PreChecked("a","b").value)||CheckedBase.count!=1)throw new AssertionError();
        try {CheckedMask.make(null);throw new AssertionError();}
        catch(NullPointerException ex){if(!"caller".equals(ex.getMessage()))throw new AssertionError(ex);}
        if(!"kept".equals(CheckedMask.make("kept").value)||Choice.count!=1)throw new AssertionError();
    }
}`);
    tool("javac","-proc:none","--release","17","-d","unit",
        "PreChecked.java","CheckedMask.java","Intrinsics.java","ConstructorCheck.java");
    tool("java","-cp","unit","sample.ConstructorCheck");
    console.log("PASS inherited generic override, SAM branch/exception identity, eager capture, constructor checks and exact default mask");
} finally {
    rmSync(root,{recursive:true,force:true});
}
