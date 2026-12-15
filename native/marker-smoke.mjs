// D8 access constructors are distinct DEX methods, not public Java overloads.
import assert from "node:assert/strict";
import {execFileSync, spawn} from "node:child_process";
import {once} from "node:events";
import {mkdtempSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join, resolve} from "node:path";
import {createInterface} from "node:readline";
import {fixtureEnv} from "./fixture-env.mjs";

const bin = resolve(process.argv[2]);
const dir = mkdtempSync(join(tmpdir(), "marker-ctor-"));
const dex = join(dir, "classes.dex");
const smali = resolve(process.env.DROIDASC_MCP_SMALI_HOME, "lib", "*");
const put = (file, text) => writeFileSync(join(dir, file), text);
const jdk = (tool, ...args) => execFileSync(join(process.env.JAVA_HOME, "bin", tool), args,
    {cwd:dir, encoding:"utf8", timeout:60000});
const env = fixtureEnv(dir);
const marker = /\$2d\$IA/;
const child = "Host$Child";
const owner = `Lsample/${child};`;
const ctor = `${owner}-><init>(ILsample/${child}-IA;)V`;
const nested = `.annotation system Ldalvik/annotation/EnclosingClass;
    value = Lsample/Host;
.end annotation
.annotation system Ldalvik/annotation/InnerClass;
    accessFlags = 0x9
    name = "Child"
.end annotation`;

function fixture(name, {access="private", extra="", markerBody="", annotations=""}={}) {
    const ty = `Lsample/${name};`;
    put(name+"-IA.smali", `.class public abstract synthetic Lsample/${name}-IA;
.super Ljava/lang/Object;
${markerBody}
`);
    put(name+".smali", `.class public final ${ty}
.super Ljava/lang/Object;
${annotations}
.field private final value:I
.method ${access} constructor <init>(I)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput p1, p0, ${ty}->value:I
    return-void
.end method
.method synthetic constructor <init>(ILsample/${name}-IA;)V
    .locals 0
    ${extra}
    invoke-direct/range {p0 .. p1}, ${ty}-><init>(I)V
    return-void
.end method
.method static synthetic access$000(${ty})I
    .locals 1
    iget v0, p0, ${ty}->value:I
    return v0
.end method
`);
}

function caller(name, target, markerFromParameter=false) {
    const ty = `Lsample/${target};`;
    const tag = `Lsample/${target}-IA;`;
    put(name+".smali", `.class public final Lsample/${name};
.super Ljava/lang/Object;
.method public static run(I${markerFromParameter ? tag : ""})I
    .locals 2
    new-instance v0, ${ty}
    ${markerFromParameter ? "" : "const/4 v1, 0x0"}
    invoke-direct {v0, p0, ${markerFromParameter ? "p1" : "v1"}}, ${ty}-><init>(I${tag})V
    invoke-static {v0}, ${ty}->access$000(${ty})I
    move-result v1
    return v1
.end method
`);
}

// The generated helper has deliberately arbitrary names. Only the exact
// register flow, calls and marker protocol authorize inlining.
function parcelFixture(name, guard="", flags="p2") {
    const type="Lsample/"+name+";";
    const parcel="Landroid/os/Parcel;";
    const item="Landroid/os/Parcelable;";
    const creator="Landroid/os/Parcelable$Creator;";
    const write="("+parcel+item+"I)V", list="("+parcel+"Ljava/util/List;I)V";
    const read="("+parcel+creator+")Ljava/lang/Object;";
    const marker=parcel+"->writeInt(I)V";
    const bridge=(m,desc)=>`
.method static synthetic bridge -$$Nest$sm${m}${desc}
    .locals 0
    invoke-static/range {p0 .. ${desc===read?"p1":"p2"}}, ${type}->${m}${desc}
    ${desc===read?"move-result-object p0\n    return-object p0":"return-void"}
.end method`;
    put(name+".smali",`.class public final ${type}
.super Ljava/lang/Object;
${guard}
${bridge("emit",write)}
${bridge("array",list)}
${bridge("load",read)}
.method private static emit${write}
    .locals 1
    if-eqz p1, :empty
    const/4 v0, 1
    invoke-virtual {p0,v0}, ${marker}
    invoke-interface {p1,p0,${flags}}, ${item}->writeToParcel(${parcel}I)V
    goto :done
    :empty
    const/4 p1, 0
    invoke-virtual {p0,p1}, ${marker}
    :done
    return-void
.end method
.method private static load${read}
    .locals 1
    invoke-virtual {p0}, ${parcel}->readInt()I
    move-result v0
    if-eqz v0, :empty
    invoke-interface {p1,p0}, ${creator}->createFromParcel(${parcel})Ljava/lang/Object;
    move-result-object p0
    return-object p0
    :empty
    const/4 p0, 0
    return-object p0
.end method
.method private static array${list}
    .locals 3
    if-nez p1, :present
    const/4 p1, -1
    invoke-virtual {p0,p1}, ${marker}
    goto :done
    :present
    invoke-interface {p1}, Ljava/util/List;->size()I
    move-result v0
    invoke-virtual {p0,v0}, ${marker}
    const/4 v1, 0
    :again
    if-ge v1, v0, :done
    invoke-interface {p1,v1}, Ljava/util/List;->get(I)Ljava/lang/Object;
    move-result-object v2
    check-cast v2, ${item}
    invoke-static {p0,v2,p2}, ${type}->emit${write}
    add-int/lit8 v1, v1, 1
    goto :again
    :done
    return-void
.end method
`);
    put(name+"Caller.smali",`.class public abstract Lsample/${name}Caller;
.super Ljava/lang/Object;
.method public static send${write}
    .locals 0
    invoke-static {p0,p1,p2}, ${type}->-$$Nest$smemit${write}
    return-void
.end method
.method public static many${list}
    .locals 0
    invoke-static {p0,p1,p2}, ${type}->-$$Nest$smarray${list}
    return-void
.end method
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public abstract consume(Ljava/lang/String;I)V
.end method
.method public load(${parcel})V
    .locals 2
    invoke-static {}, Lsample/Check;->factory()${creator}
    move-result-object v0
    invoke-static {p1,v0}, ${type}->-$$Nest$smload${read}
    move-result-object v0
    check-cast v0, Ljava/lang/String;
    invoke-virtual {p1}, ${parcel}->readInt()I
    move-result v1
    invoke-virtual {p0,v0,v1}, Lsample/${name}Caller;->consume(Ljava/lang/String;I)V
    return-void
.end method
`);
}

function delegateFixtures(){
    put("Lookup.smali",`.class public abstract Lsample/Lookup;
.super Ljava/lang/Object;
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public abstract lookup(I)I
.end method
`);
    put("Policy.smali",`.class public Lsample/Policy;
.super Ljava/lang/Object;
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public lookup(I)I
    .locals 1
    add-int/lit8 v0, p1, 7
    return v0
.end method
`);
    for (const [name,change] of [["Delegator",""],["Modified","add-int/lit8 p1, p1, 1"]]){
        const host="Lsample/"+name+";";
        const type="Lsample/"+name+"$Wrapper;";
        const tag="Lsample/"+name+"$Wrapper-IA;";
        put(name+"$Wrapper-IA.smali",`.class abstract synthetic ${tag}
.super Ljava/lang/Object;
`);
        put(name+"$Wrapper.smali",`.class final ${type}
.super Lsample/Lookup;
.annotation system Ldalvik/annotation/EnclosingClass;
    value = ${host}
.end annotation
.annotation system Ldalvik/annotation/InnerClass;
    accessFlags = 0x1a
    name = "Wrapper"
.end annotation
.field private final policy:Lsample/Policy;
.method private constructor <init>(Lsample/Policy;)V
    .locals 0
    invoke-direct {p0}, Lsample/Lookup;-><init>()V
    iput-object p1, p0, ${type}->policy:Lsample/Policy;
    return-void
.end method
.method synthetic constructor <init>(Lsample/Policy;${tag})V
    .locals 0
    invoke-direct {p0,p1}, ${type}-><init>(Lsample/Policy;)V
    return-void
.end method
.method public lookup(I)I
    .locals 1
    iget-object v0, p0, ${type}->policy:Lsample/Policy;
    ${change}
    invoke-virtual {v0,p1}, Lsample/Policy;->lookup(I)I
    move-result p1
    return p1
.end method
`);
        put(name+".smali",`.class public final ${host}
.super Ljava/lang/Object;
.field public final lookup:Lsample/Lookup;
.method public constructor <init>(Lsample/Policy;)V
    .locals 2
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    new-instance v0, ${type}
    const/4 v1, 0
    invoke-direct {v0,p1,v1}, ${type}-><init>(Lsample/Policy;${tag})V
    iput-object v0, p0, ${host}->lookup:Lsample/Lookup;
    return-void
.end method
`);
    }
}

async function unit() {
    const server = spawn(bin, [], {cwd:dir, env, stdio:["pipe","pipe","inherit"]});
    const done = once(server, "exit");
    const lines = createInterface({input:server.stdout})[Symbol.asyncIterator]();
    let seq = 0;
    const rpc = async (method, params) => {
        server.stdin.write(JSON.stringify({jsonrpc:"2.0", id:++seq, method, params})+"\n");
        const reply = JSON.parse((await lines.next()).value);
        assert.equal(reply.id, seq);
        assert(!reply.error && !reply.result.isError, JSON.stringify(reply));
        return reply.result.structuredContent;
    };
    const call = (name, args) => rpc("tools/call", {name, arguments:args});
    try {
        await rpc("initialize", {protocolVersion:"2025-06-18", clientInfo:{name:"marker", version:"1"}, capabilities:{}});
        server.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const {analysis_id} = await call("load_artifact", {path:dex});
        const host = {analysis_id, class_name:"Lsample/Host;"};
        const source = async args => (await call("apk_get_class_source", {...host, ...args})).source;
        const flat = await source({include_nested:true});
        assert.match(flat, marker);
        assert.match(flat, /\.access\$000\(/);
        const text = await source({nested_classes:true});
        assert.doesNotMatch(text, marker);
        assert.doesNotMatch(text, /\.access\$000\(/);
        assert(!text.includes("Impostor"), text);
        assert.match(await source({class_name:owner, method_descriptor:ctor}), marker);
        assert.match(await source({}), marker);
        return text;
    } finally {
        server.stdin.end();
        await done;
    }
}

try {
    fixture(child, {annotations:nested});
    fixture("Public", {access:"public"});
    fixture("Mutation", {extra:"add-int/lit8 p1, p1, 0x1"});
    fixture("State", {markerBody:".field public data:I"});
    caller("Host", child);
    caller("Host$Impostor", child);
    caller("External", "Public");
    caller("NonNull", "Public", true);
    parcelFixture("Codec");
    parcelFixture("Initialized", ".method static constructor <clinit>()V\n    .locals 0\n    return-void\n.end method");
    parcelFixture("DifferentFlags", "", "v0");
    delegateFixtures();
    jdk("java", "-cp", smali, "com.android.tools.smali.smali.Main", "assemble", dir, "-o", dex);
    const raw = process.argv[3]==="--radguard";
    const page = (name, ...args) => raw ? {source:execFileSync(bin, ["decompile",dex,`Lsample/${name};`],
        {cwd:dir, env, encoding:"utf8"})} : JSON.parse(execFileSync(bin, [dex, `Lsample/${name};`, ...args],
        {cwd:dir, env, encoding:"utf8", timeout:30000}));
    const render = (...args) => page(...args).source;
    assert.doesNotMatch(render(child), marker);
    if(!raw) assert.match(render(child, ctor), marker);
    assert.doesNotMatch(render("External"), marker);
    for (const name of ["Host", "Host$Impostor", "Mutation", "State", "NonNull"]) {
        assert.match(render(name), marker, name);
    }
    if(!raw) put("Host.java", await unit());
    const {source,member_references}=page("CodecCaller");
    assert(!source.includes("$Nest$"),source);
    if (!raw) {
        for(const name of ["writeInt","readInt","createFromParcel","get","size","writeToParcel"]) {
            const call=member_references.find(r=>!r.declaration && r.name===name);
            assert(call,name);
            assert.equal(source.slice(call.start,call.end),name);
        }
    }
    const initialized=render("InitializedCaller");
    for (const name of ["smemit","smload","smarray"]) assert(initialized.includes("$Nest$24$"+name),initialized);
    const different=render("DifferentFlagsCaller");
    for(const name of ["smemit","smarray"]) assert(different.includes("$Nest$24$"+name),different);
    assert(!different.includes("writeToParcel"),different);
    put("CodecCaller.java",source);
    const delegator=page("Delegator");
    assert(delegator.source.includes("new sample.Lookup() {"),delegator.source);
    assert.doesNotMatch(delegator.source,marker);
    assert.match(render("Modified"),marker);
    if(!raw) {
        const call=delegator.member_references.find(r=>r.name==="lookup" && !r.declaration && r.descriptor==="(I)I");
        assert(call);
        assert.equal(delegator.source.slice(call.start,call.end),"lookup");
    }
    put("Delegator.java",delegator.source);
    put("Policy.java",render("Policy"));
    put("Lookup.java",render("Lookup"));
    put("Parcel.java",`package android.os;
public class Parcel {
    public static final java.util.List<Integer> log = new java.util.ArrayList<>();
    public int next;
    public void writeInt(int n){log.add(n);}
    public int readInt(){log.add(20);return next++;}
}`);
    put("Parcelable.java",`package android.os;
public interface Parcelable {
    void writeToParcel(Parcel p, int flags);
    interface Creator { Object createFromParcel(Parcel p); }
}`);
    put("Check.java", `package sample;
import android.os.*;
import java.util.*;
public class Check {
    public static Parcelable.Creator factory() {
        Parcel.log.add(10);
        return p->{Parcel.log.add(30);return "data";};
    }
    public static void main(String[] args) {
        Lookup projected = new Delegator(new Policy()).lookup;
        if(projected.lookup(8)!=15 || projected.lookup(-3)!=4)throw new AssertionError();
        Lookup overridden = new Delegator(new Policy(){ public int lookup(int n){return n*2;} }).lookup;
        if(overridden.lookup(8)!=16)throw new AssertionError();
        Lookup missing = new Delegator(null).lookup;
        try {missing.lookup(3);throw new AssertionError();}
        catch(NullPointerException expected){}
        ${raw?"":`for (int x : new int[]{Integer.MIN_VALUE, -1, 0, 718}) {
            if (Host.run(x) != x) throw new AssertionError(x);
        }`}
        Parcel out = new Parcel();
        Parcelable value = (p,flags)->p.writeInt(flags);
        CodecCaller.send(out,null,42);
        CodecCaller.send(out,value,23);
        CodecCaller.many(out,null,99);
        CodecCaller.many(out,Arrays.asList(value,null,value),13);
        if(!Parcel.log.equals(Arrays.asList(0,1,23,-1,3,1,13,0,1,13)))throw new AssertionError(Parcel.log);
        Parcel.log.clear();
        CodecCaller caller=new CodecCaller(){
            public void consume(String s, int n) {
                if(n==1 && s!=null || n==3 && !"data".equals(s))throw new AssertionError();
                Parcel.log.add(n);
            }
        };
        caller.load(out);
        caller.load(out);
        if(!Parcel.log.equals(Arrays.asList(10,20,20,1,10,20,30,20,3)))throw new AssertionError(Parcel.log);
        RuntimeException failure = new RuntimeException();
        try {
            CodecCaller.send(out,(p,flags)->{throw failure;},8);
            throw new AssertionError();
        } catch(RuntimeException got) {if(got!=failure)throw new AssertionError();}
    }
}`);
    jdk("javac", "--release", "17", "-proc:none", "-d", ".", ...(raw?[]:["Host.java"]),
        "Check.java","CodecCaller.java","Parcel.java","Parcelable.java","Delegator.java","Policy.java","Lookup.java");
    jdk("java", "-cp", ".", "sample.Check");
    console.log("PASS D8 access constructor, visibility guards, parcel markers, flags, nulls, list order and exception identity");
    console.log("PASS exact private forwarding class, virtual dispatch, null capture and modified adapter rejection");
    if(!raw) console.log("PASS exact DEX query and Java 17 nested calls");
} finally {
    rmSync(dir, {recursive:true, force:true});
}
