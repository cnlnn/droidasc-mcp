// Only generated, controlled smali callers and local Java test doubles.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {fixtureEnv} from "./fixture-env.mjs";

const binary=resolve(process.argv[2]);
const jdk=resolve(process.env.JAVA_HOME || "/opt/tools/environment/jdk-17","bin");
const smali=resolve(process.env.DROIDASC_MCP_SMALI_HOME || "artifacts/standalone-smali","lib","*");
const root=mkdtempSync(join(tmpdir(),"bridge-smoke-"));
const dex=join(root,"sample.dex");
const put=(file,text)=>writeFileSync(join(root,file),text);
const tool=(name,...args)=>execFileSync(join(jdk,name+(process.platform==="win32"?".exe":"")),args,
    {cwd:root,encoding:"utf8",timeout:60000,stdio:"pipe"});
try {
    for (const [type,extra] of [["Rank",""],["ImpureRank","invoke-static {}, Ljava/lang/System;->gc()V"]]){
        put(type+".smali",`.class public Lsample/${type};
.super Ljava/lang/Object;
.implements Ljava/lang/Comparable;
.annotation system Ldalvik/annotation/Signature;
    value = {"Ljava/lang/Object;Ljava/lang/Comparable<Lsample/${type};>;"}
.end annotation
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public compareTo(Lsample/${type};)I
    .locals 1
    const/4 v0, 0x2
    return v0
.end method
.method public bridge synthetic compareTo(Ljava/lang/Object;)I
    .locals 1
    ${extra}
    check-cast p1,Lsample/${type};
    invoke-virtual/range {p0 .. p1},Lsample/${type};->compareTo(Lsample/${type};)I
    move-result v0
    return v0
.end method
.method public static byteValue(Z)B
    .locals 1
    invoke-static {p0},Lsample/Check;->byteArg(B)B
    move-result v0
    return v0
.end method
.method public static filters(Ljava/io/File;Lsample/Both;)[Ljava/io/File;
    .locals 1
    invoke-virtual {p0,p1},Ljava/io/File;->listFiles(Ljava/io/FileFilter;)[Ljava/io/File;
    move-result-object v0
    return-object v0
.end method
`);
    }
    put("Defaults.smali",`.class public final Lsample/Defaults;
.super Ljava/lang/Object;
.method public static foo(II)I
    .locals 1
    sub-int v0, p0, p1
    return v0
.end method
.method public static synthetic foo$default(IIILjava/lang/Object;)I
    .locals 1
    and-int/lit8 v0, p2, 0x2
    if-eqz v0, :forward
    const/4 p1, 0x7
    :forward
    invoke-static {p0,p1}, Lsample/Defaults;->foo(II)I
    move-result v0
    return v0
.end method
`);
    for(const [name,extra] of [["Subject",""],["WithInit","invoke-static {}, Ljava/lang/System;->gc()V"]]){
        put(name+"Kt.smali",`.class public final Lsample/${name}Kt;
.super Ljava/lang/Object;
.field private static final label:Ljava/lang/String;
.method static constructor <clinit>()V
    .locals 1
    ${extra}
    const-class v0, Lsample/${name};
    invoke-virtual {v0}, Ljava/lang/Class;->getSimpleName()Ljava/lang/String;
    move-result-object v0
    sput-object v0, Lsample/${name}Kt;->label:Ljava/lang/String;
    return-void
.end method
.method public static final synthetic access$getLabel$p()Ljava/lang/String;
    .locals 1
    sget-object v0, Lsample/${name}Kt;->label:Ljava/lang/String;
    return-object v0
.end method
`);
        put(name+"Worker.smali",`.class public final Lsample/${name}Worker;
.super Ljava/lang/Object;
${extra?`.method static constructor <clinit>()V
    .locals 0
    ${extra}
    return-void
.end method`:""}
.method public final accept(IJ)V
    .locals 0
    return-void
.end method
.method public static synthetic accept$default(Lsample/${name}Worker;IJILjava/lang/Object;)V
    .locals 0
    and-int/lit8 p4, p4, 0x2
    if-eqz p4, :call
    const-wide/16 p2, -0x1
    :call
    invoke-virtual {p0,p1,p2,p3}, Lsample/${name}Worker;->accept(IJ)V
    return-void
.end method
`);
        put(name+".smali",`.class public final Lsample/${name};
.super Ljava/lang/Object;
.method public static run(Lsample/${name}Worker;I)V
    .locals 6
    invoke-static {}, Lsample/${name}Kt;->access$getLabel$p()Ljava/lang/String;
    move-result-object v0
    const-string v1, "event"
    invoke-static {v0,v1}, Landroid/util/Log;->i(Ljava/lang/String;Ljava/lang/String;)I
    move-object v0, p0
    move v1, p1
    const-wide/16 v2, 0
    const/4 v4, 2
    const/4 v5, 0
    invoke-static/range {v0 .. v5}, Lsample/${name}Worker;->accept$default(Lsample/${name}Worker;IJILjava/lang/Object;)V
    return-void
.end method
.method public static identity()Ljava/lang/String;
    .locals 1
    invoke-static {}, Lsample/${name}Kt;->access$getLabel$p()Ljava/lang/String;
    move-result-object v0
    return-object v0
.end method
`);
    }
    put("Unsupported.smali",`.class public final Lsample/Unsupported;
.super Ljava/lang/RuntimeException;
.method public constructor <init>(Ljava/lang/String;)V
    .locals 0
    invoke-direct {p0,p1}, Ljava/lang/RuntimeException;-><init>(Ljava/lang/String;)V
    return-void
.end method
.method public synthetic constructor <init>(Ljava/lang/String;ILkotlin/jvm/internal/DefaultConstructorMarker;)V
    .locals 0
    and-int/lit8 p2,p2,0x1
    if-eqz p2, :forward
    const-string p1, "default failure"
    :forward
    invoke-direct {p0,p1}, Lsample/Unsupported;-><init>(Ljava/lang/String;)V
    return-void
.end method
`);
    put("Nothing.smali",`.class public final Lsample/Nothing;
.super Ljava/lang/Object;
.implements Lsample/Handler;
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public fail(I)Ljava/lang/Void;
    .locals 3
    new-instance v0, Lsample/Unsupported;
    const/4 v1,0x0
    const/4 v2,0x1
    invoke-direct {v0,v1,v2,v1}, Lsample/Unsupported;-><init>(Ljava/lang/String;ILkotlin/jvm/internal/DefaultConstructorMarker;)V
    throw v0
.end method
.method public synthetic bridge fail(I)V
    .locals 0
    invoke-virtual {p0,p1}, Lsample/Nothing;->fail(I)Ljava/lang/Void;
    return-void
.end method
`);
    put("Host.smali",`.class public final Lsample/Host;
.super Ljava/lang/Object;
.field public value:I
.field private hidden:I
.method public static forward(I)I
    .locals 0
    return p0
.end method
.method public static synthetic -$$Nest$smforward(I)I
    .locals 1
    invoke-static {p0}, Lsample/Host;->forward(I)I
    move-result v0
    return v0
.end method
.method public static synthetic access$000(Lsample/Host;)I
    .locals 1
    iget v0, p0, Lsample/Host;->value:I
    return v0
.end method
.method public static synthetic access$001(Lsample/Host;)I
    .locals 1
    iget v0, p0, Lsample/Host;->hidden:I
    return v0
.end method
`);
    put("Slot.smali",`.class public abstract interface Lsample/Slot;
.super Ljava/lang/Object;
.method public abstract setValue(Ljava/lang/Object;)V
.end method
.method public abstract setValue(Ljava/lang/Boolean;)V
.end method
`);
    for (const [name,extra] of [["Boxed",""],["Mutated","xor-int/lit8 p1,p1,1"]]){
        const owner="Lsample/"+name+";";
        put(name+".smali",`.class public final ${owner}
.super Ljava/lang/Object;
.method private static final apply(Lsample/Slot;Z)V
    .locals 0
    ${extra}
    invoke-static {p1}, Ljava/lang/Boolean;->valueOf(Z)Ljava/lang/Boolean;
    move-result-object p1
    invoke-interface {p0,p1}, Lsample/Slot;->setValue(Ljava/lang/Object;)V
    return-void
.end method
.method public static final synthetic access$apply(Lsample/Slot;Z)V
    .locals 0
    invoke-static {p0,p1}, ${owner}->apply(Lsample/Slot;Z)V
    return-void
.end method
`);
        put(name+"Write.smali",`.class public final Lsample/${name}Write;
.super Ljava/lang/Object;
.method public static run(Lsample/Slot;Z)V
    .locals 0
    invoke-static {p0,p1}, ${owner}->access$apply(Lsample/Slot;Z)V
    return-void
.end method
`);
    }
    put("ConstantMask.smali",`.class public Lsample/ConstantMask;
.super Ljava/lang/Object;
.method public static run(I)I
    .locals 3
    const/4 v0, 0x0
    const/4 v1, 0x2
    const/4 v2, 0x0
    invoke-static {p0,v0,v1,v2}, Lsample/Defaults;->foo$default(IIILjava/lang/Object;)I
    move-result v0
    return v0
.end method
`);
    put("DynamicMask.smali",`.class public Lsample/DynamicMask;
.super Ljava/lang/Object;
.method public static run(III)I
    .locals 1
    const/4 v0, 0x0
    invoke-static {p0,p1,p2,v0}, Lsample/Defaults;->foo$default(IIILjava/lang/Object;)I
    move-result v0
    return v0
.end method
`);
    for(const [name,accessor] of [["PublicRead","access$000"],["PrivateRead","access$001"]]){
        put(name+".smali",`.class public Lsample/${name};
.super Ljava/lang/Object;
.method public static run(Lsample/Host;)I
    .locals 1
    invoke-static {p0}, Lsample/Host;->${accessor}(Lsample/Host;)I
    move-result v0
    return v0
.end method
`);
    }
    put("Forward.smali",`.class public Lsample/Forward;
.super Ljava/lang/Object;
.method public static run(I)I
    .locals 1
    invoke-static {p0}, Lsample/Host;->-$$Nest$smforward(I)I
    move-result v0
    return v0
.end method
`);
    put("CodePoint.smali",`.class public Lsample/CodePoint;
.super Ljava/lang/Object;
.method public static decode(Ljava/lang/CharSequence;)I
    .locals 3
    const/4 v0,0
    invoke-interface {p0,v0}, Ljava/lang/CharSequence;->charAt(I)C
    move-result v1
    invoke-static {v1}, Ljava/lang/Character;->isHighSurrogate(C)Z
    move-result v2
    if-eqz v2,:upper
    const/4 v0,1
    invoke-interface {p0}, Ljava/lang/CharSequence;->length()I
    move-result v2
    if-ge v0,v2,:replace
    invoke-interface {p0,v0}, Ljava/lang/CharSequence;->charAt(I)C
    move-result v2
    invoke-static {v1,v2}, Ljava/lang/Character;->toCodePoint(CC)I
    move-result v1
    goto :upper
    :replace
    const v1,65533
    :upper
    invoke-static {v1}, Ljava/lang/Character;->toUpperCase(I)I
    move-result v1
    return v1
.end method`);
    put("Resume.smali",`.class public Lsample/Resume;
.super Ljava/lang/Object;
.field public static visits:I
.method public static run(I)I
    .locals 4
    const/4 v3, 0
    sput v3, Lsample/Resume;->visits:I
    if-eqz p0, :start
    const/4 v0, 1
    if-eq p0,v0, :resume1
    const/4 v0, 2
    if-ne p0,v0, :bad
    const v2, 88
    goto :join2
:bad
    new-instance v1, Ljava/lang/IllegalArgumentException;
    invoke-direct {v1}, Ljava/lang/IllegalArgumentException;-><init>()V
    throw v1
:resume1
    const v1, 42
    goto :join1
:start
    const v1, 11
:join1
    sget v0, Lsample/Resume;->visits:I
    add-int/lit8 v0,v0,1
    sput v0, Lsample/Resume;->visits:I
    const v3,11
    if-ne v1,v3,:later
    const v0,17
    goto :end
:later
    add-int/lit8 v2,v1,6
:join2
    sget v0, Lsample/Resume;->visits:I
    add-int/lit8 v0,v0,2
    sput v0, Lsample/Resume;->visits:I
    add-int/lit8 v0,v2,3
:end
    return v0
.end method`);
    put("Dispatch.smali",`.class public Lsample/Dispatch;
.super Ljava/lang/Object;
.method public static apply(II)I
    .locals 4
    packed-switch p0, :choices
    invoke-static {p1}, Lsample/Check;->outside(I)I
    move-result v0
    return v0
    :first
    invoke-static {p0}, Lsample/Check;->seed(I)I
    move-result v1
    :a
    invoke-static {p1}, Lsample/Check;->operation(I)I
    move-result v0
    :end_a
    .catch Ljava/lang/Exception; {:a .. :end_a} :left
    goto :done
    :second
    invoke-static {p0}, Lsample/Check;->seed(I)I
    move-result v2
    :b
    invoke-static {p1}, Lsample/Check;->operation(I)I
    move-result v0
    :end_b
    .catch Ljava/lang/Exception; {:b .. :end_b} :right
    goto :done
    :left
    move-exception v3
    goto :error
    :right
    move-exception v3
    move v1, v2
    :error
    invoke-static {v1, v3}, Lsample/Check;->recover(ILjava/lang/Exception;)I
    move-result v0
    :done
    add-int/lit8 v0, v0, 0x7
    return v0
    :choices
    .packed-switch 0
        :first
        :second
    .end packed-switch
.end method`);
    // A Java 8 compiler generates an actual package-visible ACC_SYNTHETIC
    // access$000, which a Java 17 source caller cannot resolve by name.
    put("Hidden.java",`package sample;
public final class Hidden {
    static final java.io.IOException FAILURE = new java.io.IOException();
    static int calls;
    private static long read(long n,Object value) throws java.io.IOException {
        calls++;
        if(value!=null)throw FAILURE;
        return n+calls;
    }
    static class Member {
        static long run(long n,Object value) throws java.io.IOException {
            return read(n,value);
        }
    }
}`);
    tool("javac","--release","8","-proc:none","-d",".","Hidden.java");
    put("BadCall.java",`package sample;
class BadCall {
    long run() throws Exception {return Hidden.access$000(1L,null);}
}`);
    assert.throws(()=>tool("javac","--release","17","-proc:none","-sourcepath","","-cp",".","-XDrawDiagnostics","BadCall.java"),
        err=>String(err.stderr).includes("compiler.err.cant.resolve.location.args"));
    put("Hidden.smali",`.class public final Lsample/Hidden;
.super Ljava/lang/Object;
.method static synthetic access$000(JLjava/lang/Object;)J
    .locals 2
    .annotation system Ldalvik/annotation/Throws;
        value = {Ljava/io/IOException;}
    .end annotation
    invoke-static {p0,p1,p2}, Lsample/Hidden;->read(JLjava/lang/Object;)J
    move-result-wide v0
    return-wide v0
.end method
.method private static read(JLjava/lang/Object;)J
    .locals 0
    return-wide p0
.end method
.method private static synthetic access$bad(JLjava/lang/Object;)J
    .locals 0
    return-wide p0
.end method`);
    for (const [name,target] of [["Linked","access$000"],["PrivateTarget","access$bad"],["MissingTarget","access$404"]]) {
        put(name+".smali",`.class public Lsample/${name};
.super Ljava/lang/Object;
.method public static run(JLjava/lang/Object;)J
    .locals 2
    .annotation system Ldalvik/annotation/Throws;
        value = {Ljava/io/IOException;}
    .end annotation
    invoke-static/range {p0 .. p2}, Lsample/Hidden;->${target}(JLjava/lang/Object;)J
    move-result-wide v0
    return-wide v0
.end method`);
    }
    for(const [owner,extra] of [["Fails",""],["Stateful",`
.method static constructor <clinit>()V
    .locals 0
    invoke-static {}, Ljava/lang/System;->gc()V
    return-void
.end method`]]) {
        put(owner+".smali",`.class public final synthetic Lsample/${owner};
.super Ljava/lang/Object;
${extra}
.method public static synthetic m(Ljava/lang/String;)V
    .locals 1
    new-instance v0, Ljava/lang/IllegalStateException;
    invoke-direct {v0,p0}, Ljava/lang/IllegalStateException;-><init>(Ljava/lang/String;)V
    throw v0
.end method
.method public static synthetic n(Ljava/lang/String;)V
    .locals 1
    new-instance v0, Ljava/lang/IllegalStateException;
    invoke-direct {v0,p0}, Ljava/lang/IllegalStateException;-><init>(Ljava/lang/String;)V
    return-void
.end method`);
        put(owner+"User.smali",`.class public Lsample/${owner}User;
.super Ljava/lang/Object;
.method public static fail(Ljava/lang/String;)I
    .locals 1
    invoke-static {p0}, Lsample/${owner};->m(Ljava/lang/String;)V
    const/4 v0, 0
    return v0
.end method
.method public static normal(Ljava/lang/String;)V
    .locals 0
    invoke-static {p0}, Lsample/${owner};->n(Ljava/lang/String;)V
    return-void
.end method`);
    }
    put("Checked.smali",`.class public Lsample/Checked;
.super Lsample/Parent;
.method public constructor <init>(Ljava/lang/Object;Ljava/lang/Object;)V
    .locals 1
    invoke-virtual {p2}, Ljava/lang/Object;->getClass()Ljava/lang/Class;
    invoke-virtual {p1}, Ljava/lang/Object;->getClass()Ljava/lang/Class;
    const/4 v0, 3
    invoke-direct {p0,p1,v0}, Lsample/Parent;-><init>(Ljava/lang/Object;B)V
    return-void
.end method`);
    put("Box.smali",`.class public final Lsample/Box;
.super Ljava/lang/Object;
.method public synthetic constructor <init>(J)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public static synthetic m(J)J
    .locals 0
    return-wide p0
.end method
.method public static choose(I)I
    .locals 0
    return p0
.end method
.method public static choose(I)J
    .locals 2
    int-to-long v0,p0
    return-wide v0
.end method
.method public static plain(I)I
    .locals 0
    return p0
.end method`);
    put("Collision.smali",`.class public Lsample/Collision;
.super Ljava/lang/Object;
.method public static choose(I)J
    .locals 2
    invoke-static {p0}, Lsample/Box;->plain(I)I
    move-result p0
    invoke-static {p0}, Lsample/Box;->choose(I)J
    move-result-wide v0
    return-wide v0
.end method`);
    put("Factory.smali",`.class public Lsample/Factory;
.super Ljava/lang/Object;
.method public static make(J)Lsample/Box;
    .locals 3
    invoke-static {p0,p1}, Lsample/Box;->m(J)J
    move-result-wide v1
    new-instance v0, Lsample/Box;
    invoke-direct {v0,v1,v2}, Lsample/Box;-><init>(J)V
    return-object v0
.end method`);
    put("VirtualOwner.smali",`.class public Lsample/VirtualOwner;
.super Ljava/lang/Object;
.method public synthetic lambda$send(ZI)V
    .locals 0
    return-void
.end method`);
    put("VirtualLink.smali",`.class public Lsample/VirtualLink;
.super Ljava/lang/Object;
.method public static run(Lsample/VirtualOwner;ZI)V
    .locals 0
    invoke-virtual {p0,p1,p2}, Lsample/VirtualOwner;->lambda$send(ZI)V
    return-void
.end method`);
    tool("java","-cp",smali,"com.android.tools.smali.smali.Main","assemble",root,"-o",dex);
    function render(name){
        const result=JSON.parse(execFileSync(binary,[dex,"Lsample/"+name+";"],{
            env:fixtureEnv(root),encoding:"utf8",timeout:30000,
        }));
        assert.equal(result.next_offset,null);
        put(name+".java",result.source);
        return result.source;
    }
    const linked=render("Linked");
    assert(linked.includes("throws java.io.IOException, E"),linked);
    assert.match(linked,/methodType\(long\.class, long\.class, (?:java\.lang\.)?Object\.class\)/);
    assert(!/setAccessible|privateLookupIn/.test(linked));
    for(const name of ["PrivateTarget","MissingTarget"])assert(!render(name).includes("MethodHandles"));
    const virtual=render("VirtualLink");
    assert(virtual.includes('.findVirtual(sample.VirtualOwner.class, "lambda$send",'),virtual);
    assert(virtual.includes("target.invokeExact(receiver, a0, a1);"),virtual);
    const factory=render("Factory");
    const fails=render("FailsUser");
    assert.match(fails,/throw new (?:java\.lang\.)?IllegalStateException\(p\d+\);/,fails);
    assert(!fails.includes('"m",'),fails);
    assert(fails.includes('.findStatic(sample.Fails.class, "n",'),fails);
    assert(render("StatefulUser").includes('.findStatic(sample.Stateful.class, "m",'));
    const checked=render("Checked");
    assert.match(checked,/super\(switch [^]*p3\.getClass\(\);\s+p2\.getClass\(\);[^]*\(byte\) 3/,checked);
    const collision=render("Collision");
    assert(collision.includes('.findStatic(sample.Box.class, "choose",'),collision);
    assert(collision.includes('methodType(long.class, int.class)'),collision);
    assert(collision.includes('sample.Box.plain('),collision);
    assert(factory.includes(".findConstructor(sample.Box.class,"),factory);
    assert(factory.includes("methodType(void.class, long.class)"),factory);
    assert(factory.includes('.findStatic(sample.Box.class, "m",'),factory);
    put("LinkCheck.java",`package sample;
class Fails {
    public static void n(String ignored) {}
}
class Parent {
    static int calls;
    Parent(Object x, int v){throw new AssertionError();}
    Parent(Object x, byte v){if(v!=3)throw new AssertionError();calls++;}
}
final class Box {
    final long value;
    public Box(long value){ this.value=value; }
    public static long m(long value){ return value+2; }
    public static long choose(int value){ return (long)value+1; }
    public static int plain(int value){ return value; }
}
class VirtualOwner {
    public void lambda$send(boolean flag,int count) {}
}
class LinkCheck {
    public static void main(String[] args) throws Exception {
        long n = (1L << 47) + 5;
        try {FailsUser.fail("bad state");throw new AssertionError();}
        catch(IllegalStateException e){if(!"bad state".equals(e.getMessage()))throw new AssertionError();}
        FailsUser.normal("ok");
        try {new Checked(new Object(),null);throw new AssertionError();}
        catch(NullPointerException expected){}
        new Checked(new Object(),new Object());
        if(Parent.calls!=1)throw new AssertionError();
        if(Factory.make(n).value!=n+2)throw new AssertionError();
        if(Collision.choose(Integer.MAX_VALUE)!=2147483648L)throw new AssertionError();
        if(Linked.run(n,null)!=n+1)throw new AssertionError();
        try { Linked.run(n,new Object()); throw new AssertionError(); }
        catch(java.io.IOException failure) {
            if(failure!=Hidden.FAILURE || Hidden.calls!=2)throw new AssertionError();
        }
        int[] state={0};
        VirtualLink.run(new VirtualOwner(){
            public void lambda$send(boolean flag,int count){state[0]+=flag?count:-count;}
        },true,7);
        if(state[0]!=7)throw new AssertionError();
        try { VirtualLink.run(null,true,3); throw new AssertionError(); }
        catch(NullPointerException expected){}
    }
}`);
    tool("javac","--release","17","-proc:none","-sourcepath","","-cp",".","-d",".","Linked.java","VirtualLink.java","Factory.java","Collision.java","Checked.java","FailsUser.java","LinkCheck.java");
    tool("java","-cp",".","sample.LinkCheck");
    console.log("PASS javac-hidden synthetic target, wide argument, virtual dispatch, null, exception identity and access refusal");
    const dispatch=render("Dispatch");
    assert(!render("Rank").includes("compareTo(Object "));
    assert(render("ImpureRank").includes("compareTo(Object "));
    render("CodePoint");
    const nothing=render("Nothing");
    assert.match(nothing,/public void fail\(int /,nothing);
    assert.match(nothing,/new sample\.Unsupported\("default failure"\)/,nothing);
    assert.match(render("Resume"),/break resume/);
    assert.match(dispatch,/break join/,dispatch);
    assert.equal(dispatch.split(".recover(").length,2,dispatch);
    const fixed=render("ConstantMask"),dynamic=render("DynamicMask");
    const direct=render("PublicRead"),guarded=render("PrivateRead");
    const setter=render("BoxedWrite");
    assert(setter.includes(".setValue(") && setter.includes("Boolean.valueOf(") && !setter.includes("access$apply"),setter);
    const changed=render("MutatedWrite");
    assert(!changed.includes(".setValue("),changed);
    assert.match(render("Forward"),/Host\.forward\(/);
    assert.match(fixed,/\.foo\s*\(/);
    assert(!fixed.includes("$default"),fixed);
    assert.match(dynamic,/return \$dex\$invoke\d+\$foo\$default\(p1, p2, p3, null\)/);
    assert(dynamic.includes('.findStatic(sample.Defaults.class, "foo$default",'),dynamic);
    assert.match(direct,/\.value\b/);
    assert(!direct.includes("access$000"),direct);
    assert.match(guarded,/return \$dex\$invoke\d+\$access\$001\(/);
    assert(guarded.includes('.findStatic(sample.Host.class, "access$001",'),guarded);
    assert(guarded.includes("target.invokeExact(a0)"),guarded);
    assert(!guarded.includes(".hidden"),guarded);
    const subject=render("Subject"),impure=render("WithInit");
    assert(subject.includes("sample.Subject.class.getSimpleName()"),subject);
    assert(!subject.includes("accept$default("),subject);
    assert(subject.includes('.findStatic(sample.SubjectKt.class, "access$getLabel$p",'),subject);
    assert.match(subject,/return \$dex\$invoke\d+\$access\$getLabel\$p\(\)/);
    assert(!impure.includes("getSimpleName()") && impure.includes("accept$default("),impure);
    put("Log.java",`package android.util;
public class Log {
    public static int i(String tag,String message) {
        if(!"Subject".equals(tag) || !"event".equals(message))throw new AssertionError();
        return 0;
    }
}`);

    // Keep fallback methods visible to javac, without supplying a public
    // field accessor that could accidentally hide a failed rewrite.
    put("Check.java",`package sample;
interface Slot {
    void setValue(Object value);
    void setValue(Boolean value);
}
class Both implements java.io.FileFilter,java.io.FilenameFilter {
    public boolean accept(java.io.File f){return true;}
    public boolean accept(java.io.File f,String s){return false;}
}
class LocalFiles extends java.io.File {
    LocalFiles(){super(".");}
    public java.io.File[] listFiles(java.io.FilenameFilter f){throw new AssertionError();}
    public java.io.File[] listFiles(java.io.FileFilter f){return new java.io.File[]{this};}
}
final class SubjectWorker {
    int calls;
    public void accept(int n,long value){if(n!=13 || value!=-1L)throw new AssertionError();calls++;}
}
final class SubjectKt {
    static final String cached=new String("Subject");
    public static String access$getLabel$p(){return cached;}
}
interface Handler {void fail(int n);}
final class Unsupported extends RuntimeException {
    public Unsupported(String reason){super(reason);}
}
final class Defaults {
    public static int foo(int x,int y){return x-y;}
    public static int foo$default(int x,int y,int mask,Object marker){
        if(marker!=null)throw new AssertionError();
        return foo(x,(mask&2)!=0?7:y);
    }
}
final class Host {
    public static int forward(int x){return x;}
    public int value;
    private int hidden;
    Host(int a,int b){value=a;hidden=b;}
    public static int access$001(Host h){return h.hidden;}
}
public class Check {
    static byte byteArg(byte b){return b;}
    static final RuntimeException failure=new IllegalArgumentException();
    static int attempts;
    static int seed(int key){return 19+key;}
    static int outside(int n){if(n<0)throw failure;return n;}
    static int operation(int n){attempts++;return outside(n);}
    static int recover(int seed,Exception error){
        if(error!=failure)throw new AssertionError();
        return -seed;
    }
    public static void main(String[] args){
        java.util.List<Object> writes=new java.util.ArrayList<>();
        Slot slot=new Slot(){
            public void setValue(Object value){writes.add(value);}
            public void setValue(Boolean value){throw new AssertionError("wrong overload");}
        };
        BoxedWrite.run(slot,true);
        BoxedWrite.run(slot,false);
        if(!writes.equals(java.util.Arrays.asList(Boolean.TRUE,Boolean.FALSE)))throw new AssertionError(writes);
        try {BoxedWrite.run(null,true);throw new AssertionError();}
        catch(NullPointerException expected){}
        for(int cp:new int[]{97,90,0x10428,0x10ffff,0x1f980}){
            int got=CodePoint.decode(new String(Character.toChars(cp)));
            if(got!=Character.toUpperCase(cp))throw new AssertionError(cp+" -> "+got);
        }
        if(CodePoint.decode(String.valueOf((char)0xd800))!=65533)throw new AssertionError();
        Handler h1=new Nothing();
        try {h1.fail(7);throw new AssertionError();}
        catch(Unsupported e){if(!"default failure".equals(e.getMessage()))throw new AssertionError();}
        if(Resume.run(0)!=17 || Resume.visits!=1)throw new AssertionError("start");
        if(Resume.run(1)!=51 || Resume.visits!=3)throw new AssertionError("first");
        if(Resume.run(2)!=91 || Resume.visits!=2)throw new AssertionError("second");
        try {Resume.run(3);throw new AssertionError("unknown state");}
        catch(IllegalArgumentException expected){
            if(Resume.visits!=0)throw new AssertionError("unexpected side effects");
        }
        for(int k=0;k<2;k++){
            if(Dispatch.apply(k,5)!=12 || Dispatch.apply(k,-1)!=7-seed(k))throw new AssertionError();
        }
        if(attempts!=4 || Dispatch.apply(2,7)!=7)throw new AssertionError();
        try {Dispatch.apply(3,-1);throw new AssertionError();}
        catch(RuntimeException e){if(e!=failure)throw new AssertionError();}
        SubjectWorker worker=new SubjectWorker();
        Comparable rank=new Rank();
        if(rank.compareTo(new Rank())!=2 || Rank.byteValue(false)!=0 || Rank.byteValue(true)!=1)
            throw new AssertionError();
        try {rank.compareTo("bad");throw new AssertionError();}catch(ClassCastException expected){}
        LocalFiles folder=new LocalFiles();
        if(Rank.filters(folder,new Both())[0]!=folder)throw new AssertionError();
        Subject.run(worker,13);
        if(worker.calls!=1 || Subject.identity()!=SubjectKt.cached)throw new AssertionError();
        try {Subject.run(null,13);throw new AssertionError();}catch(NullPointerException expected){}
        for(int x:new int[]{-9,0,19,Integer.MIN_VALUE}){
            if(ConstantMask.run(x)!=x-7)throw new AssertionError();
            if(Forward.run(x)!=x)throw new AssertionError();
            for(int mask:new int[]{0,1,2,3})
                if(DynamicMask.run(x,-4,mask)!=x-((mask&2)!=0?7:-4))throw new AssertionError();
            Host h=new Host(x,~x);
            if(PublicRead.run(h)!=x || PrivateRead.run(h)!=~x)throw new AssertionError();
        }
    }
}`);
    tool("javac","-proc:none","--release","8","-d",".","Check.java","Nothing.java","CodePoint.java","Subject.java","Log.java","Rank.java",
        "ConstantMask.java","DynamicMask.java","PublicRead.java","PrivateRead.java","Forward.java","Dispatch.java","Resume.java","BoxedWrite.java");
    tool("java","-cp",".","sample.Check");
    console.log("PASS default masks, boxed setter overload, accessor fallback, disjoint catch targets, exception identity and SSA edge copies");
} finally {
    rmSync(root,{recursive:true,force:true});
}
