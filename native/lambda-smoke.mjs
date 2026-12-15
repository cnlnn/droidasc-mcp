// Only generated fixture sources are compiled and executed.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {copyFileSync,mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {join,resolve} from "node:path";
import {tmpdir} from "node:os";
import {fixtureEnv} from "./fixture-env.mjs";

const root=mkdtempSync(join(tmpdir(),"sam-body-"));
const dex=join(root,"sample.dex");
const java=(tool,...args)=>execFileSync(resolve(process.env.JAVA_HOME,"bin",tool),args,{cwd:root,encoding:"utf8"});
const render=(name,artifact=dex)=>{
    const args=[artifact,"Lsample/"+name+";"];
    const raw=process.argv[3]==="--radguard";
    if(raw)args.unshift("decompile");
    const text=execFileSync(resolve(process.argv[2]),args,{env:fixtureEnv(root),encoding:"utf8"});
    return raw?{source:text}:JSON.parse(text);
};
const put=(name,text)=>writeFileSync(join(root,name),text);
// Refusing to inline must retain the original dispatch, owner and overload,
// not merely a comment or an unrelated symbol with the same synthetic name.
function assertLookup(source,kind,owner,name,signature){
    const expected=`.find${kind}(sample.${owner}.class, "${name}", java.lang.invoke.MethodType.methodType(${signature}))`;
    assert(source.replace(/\s+/g," ").includes(expected),source);
    assert(source.includes("target.invokeExact("),source);
}
const expectSend=(source,host)=>assertLookup(source,"Virtual",host,"lambda$send$0$Host","void.class, String.class");
const expectCalc=(source,host)=>assertLookup(source,"Static",host,"$r8$lambda$calc","int.class, int.class");
try {
    // Each host has a real initialization barrier. Only a generated adapter
    // exclusively allocated inside its own host may bypass the trampoline.
    for(const name of ["Local","Literal","Reflect","Foreign","Split"]) {
        const sam=name+"$$ExternalSyntheticLambda0";
        const allocation=`new-instance v0, Lsample/${sam};
    invoke-direct {v0}, Lsample/${sam};-><init>()V`;
        put(name+".smali",`.class public Lsample/${name};
.super Ljava/lang/Object;
.method static constructor <clinit>()V
    .locals 0
    invoke-static {}, Ljava/lang/System;->gc()V
    return-void
.end method
.method public static create()Ljava/util/function/IntUnaryOperator;
    .locals 1
    ${allocation}
    return-object v0
.end method
.method private static synthetic lambda$calc$0(I)I
    .locals 1
    add-int/lit8 v0,p0,3
    return v0
.end method
.method public static synthetic $r8$lambda$calc(I)I
    .locals 0
    invoke-static {p0}, Lsample/${name};->lambda$calc$0(I)I
    move-result p0
    return p0
.end method
`);
        put(sam+".smali",`.class public final synthetic Lsample/${sam};
.super Ljava/lang/Object;
.source "R8$$SyntheticClass"
.implements Ljava/util/function/IntUnaryOperator;
.method public synthetic constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public final applyAsInt(I)I
    .locals 0
    invoke-static {p1}, Lsample/${name};->$r8$lambda$calc(I)I
    move-result p1
    return p1
.end method
`);
        if(["Literal","Reflect","Foreign"].includes(name)){
            const use=name==="Literal"?`const-class v0, Lsample/${sam};`:
                name==="Reflect"?`const-string v0, "sample.${sam}"`:allocation;
            put("Other"+name+".smali",`.class public Lsample/Other${name};
.super Ljava/lang/Object;
.method public static get()Ljava/lang/Object;
    .locals 1
    ${use}
    return-object v0
.end method
`);
        }
    }
    const guardedGetter="CatchHost$$ExternalSyntheticLambda0", restart="RestartHost$$ExternalSyntheticLambda0";
    put("CatchHost.smali",`.class public final Lsample/CatchHost;
.super Ljava/lang/Object;
.method public static make(Ljava/lang/String;)Ljava/util/function/Supplier;
    .locals 1
    new-instance v0,Lsample/${guardedGetter};
    invoke-direct {v0,p0},Lsample/${guardedGetter};-><init>(Ljava/lang/String;)V
    return-object v0
.end method
.method public static synthetic $r8$lambda$read(Ljava/lang/String;)Ljava/lang/Integer;
    .locals 0
    invoke-static {p0},Lsample/CatchHost;->lambda$read$0(Ljava/lang/String;)Ljava/lang/Integer;
    move-result-object p0
    return-object p0
.end method
.method private static synthetic lambda$read$0(Ljava/lang/String;)Ljava/lang/Integer;
    .locals 1
    invoke-virtual {p0},Ljava/lang/String;->trim()Ljava/lang/String;
    move-result-object p0
    :start
    invoke-static {p0},Ljava/lang/Integer;->valueOf(Ljava/lang/String;)Ljava/lang/Integer;
    move-result-object v0
    :end
    .catch Ljava/lang/NumberFormatException; {:start .. :end} :bad
    return-object v0
    :bad
    move-exception p0
    const/4 v0,-3
    invoke-static {v0},Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;
    move-result-object v0
    return-object v0
.end method`);
    put("RestartHost.smali",`.class public final Lsample/RestartHost;
.super Ljava/lang/Object;
.method public static make(Ljava/lang/String;)Ljava/util/function/BiFunction;
    .locals 1
    new-instance v0,Lsample/${restart};
    invoke-direct {v0,p0},Lsample/${restart};-><init>(Ljava/lang/String;)V
    return-object v0
.end method
.method public static synthetic $r8$lambda$paint(Ljava/lang/String;Ljava/lang/StringBuilder;I)Lkotlin/Unit;
    .locals 1
    invoke-static {p0,p1,p2},Lsample/RestartHost;->paint$lambda$1(Ljava/lang/String;Ljava/lang/StringBuilder;I)Lkotlin/Unit;
    move-result-object v0
    return-object v0
.end method
.method private static final paint$lambda$1(Ljava/lang/String;Ljava/lang/StringBuilder;I)Lkotlin/Unit;
    .locals 1
    or-int/lit8 p2,p2,1
    invoke-static {p0,p1,p2},Lsample/RestartHost;->paint(Ljava/lang/String;Ljava/lang/StringBuilder;I)V
    sget-object v0,Lkotlin/Unit;->INSTANCE:Lkotlin/Unit;
    return-object v0
.end method
.method private static final paint(Ljava/lang/String;Ljava/lang/StringBuilder;I)V
    .locals 0
    if-ltz p2,:skip
    invoke-virtual {p1,p0},Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    invoke-virtual {p1,p2},Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;
    :skip
    return-void
.end method`);
    for(const name of [guardedGetter,restart]) {
        const unit=name===restart;
        put(name+".smali",`.class public final synthetic Lsample/${name};
.super Ljava/lang/Object;
.source "R8$$SyntheticClass"
.implements Ljava/util/function/${unit?"BiFunction":"Supplier"};
.field public final synthetic value:Ljava/lang/String;
.method public synthetic constructor <init>(Ljava/lang/String;)V
    .locals 0
    invoke-direct {p0},Ljava/lang/Object;-><init>()V
    iput-object p1,p0,Lsample/${name};->value:Ljava/lang/String;
    return-void
.end method
.method public final ${unit?"apply(Ljava/lang/Object;Ljava/lang/Object;)":"get()"}Ljava/lang/Object;
    .locals 1
    iget-object v0,p0,Lsample/${name};->value:Ljava/lang/String;
${unit?`    check-cast p1,Ljava/lang/StringBuilder;
    check-cast p2,Ljava/lang/Integer;
    invoke-virtual {p2},Ljava/lang/Integer;->intValue()I
    move-result p2
    invoke-static {v0,p1,p2},Lsample/RestartHost;->$r8$lambda$paint(Ljava/lang/String;Ljava/lang/StringBuilder;I)Lkotlin/Unit;`:
    "    invoke-static {v0},Lsample/CatchHost;->$r8$lambda$read(Ljava/lang/String;)Ljava/lang/Integer;"}
    move-result-object v0
    return-object v0
.end method`);
    }
    for(const [name,guard] of [["Plain",""],["Guarded",`.method static constructor <clinit>()V
    .locals 0
    invoke-static {}, Ljava/lang/System;->gc()V
    return-void
.end method`]]){
        put(name+".smali",`.class public Lsample/${name};
.super Ljava/lang/Object;
${guard}
.method private static synthetic lambda$calc$0(I)I
    .locals 1
    add-int/lit8 v0, p0, 0x7
    return v0
.end method
.method public static synthetic $r8$lambda$forward(I)I
    .locals 1
    invoke-static {p0}, Lsample/${name};->lambda$calc$0(I)I
    move-result v0
    return v0
.end method
.method public static synthetic $r8$lambda$forward(J)J
    .locals 0
    return-wide p0
.end method
`);
        put(name+"Sam.smali",`.class public final synthetic Lsample/${name}Sam;
.super Ljava/lang/Object;
.implements Ljava/util/function/IntUnaryOperator;
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public final applyAsInt(I)I
    .locals 1
    invoke-static {p1}, Lsample/${name};->$r8$lambda$forward(I)I
    move-result v0
    return v0
.end method
`);
    }
    const tails=["Leaf","Extended","TailEffect","TailHidden"];
    for (const name of ["Closed","Open","Hidden","R8Instance","R8Guarded",...tails]) {
        const tail=tails.includes(name),suffix=tail?"$$ExternalSyntheticLambda0":"Sam";
        const host="Lsample/"+name+";", sam="Lsample/"+name+suffix+";", r8=name.startsWith("R8");
        const proto="("+(r8?host:"")+"Ljava/lang/String;)V";
        const bridge=(r8?"$r8$lambda$forward":"lambda$send$0$Host")+proto;
        put(name+".smali",`.class public ${name==="Open"||tail?"":"final"} ${host}
.super Ljava/lang/Object;
.field ${name.endsWith("Hidden")?"private":"public"} result:Ljava/util/concurrent/atomic/AtomicInteger;
${name==="R8Guarded" || name==="Closed"?`.method static constructor <clinit>()V
    .locals 0
    invoke-static {}, Ljava/lang/System;->gc()V
    return-void
.end method`:""}
.method private synthetic lambda$send$0(Ljava/lang/String;)V
    .locals 1
${tail?`    ${name==="TailEffect"?"invoke-static {}, Ljava/lang/System;->gc()V":""}
    const/4 v0,3
    invoke-direct {p0,p1,v0}, ${host}->record(Ljava/lang/String;I)V
    return-void
.end method
.method public make()Ljava/util/function/Consumer;
    .locals 1
    new-instance v0,${sam}
    invoke-direct {v0,p0},${sam}-><init>(${host})V
    return-object v0
.end method
.method private record(Ljava/lang/String;I)V
    .locals 1
    iget-object v0,p0,${host}->result:Ljava/util/concurrent/atomic/AtomicInteger;
    invoke-virtual {v0,p2}, Ljava/util/concurrent/atomic/AtomicInteger;->addAndGet(I)I`:`
    iget-object v0, p0, ${host}->result:Ljava/util/concurrent/atomic/AtomicInteger;
    invoke-virtual {v0}, Ljava/util/concurrent/atomic/AtomicInteger;->incrementAndGet()I`}
    return-void
.end method
.method public ${r8?"static":""} synthetic ${bridge}
    .locals 0
    invoke-direct {p0,p1}, ${host}->lambda$send$0(Ljava/lang/String;)V
    return-void
.end method`);
        if(name==="Extended")put("Derived.smali",`.class public Lsample/Derived;
.super ${host}
.method public ${bridge}
    .locals 0
    return-void
.end method`);
        put(name+"Sam.smali",`.class public final synthetic ${sam}
.super Ljava/lang/Object;
${tail?'.source "R8$$SyntheticClass"':""}
.implements Ljava/util/function/Consumer;
.field public final ${tail?"synthetic ":""}captured:${host}
.method public ${tail?"synthetic ":""}constructor <init>(${host})V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput-object p1,p0,${sam}->captured:${host}
    return-void
.end method
.method public final accept(Ljava/lang/Object;)V
    .locals 1
    iget-object v0,p0,${sam}->captured:${host}
    check-cast p1,Ljava/lang/String;
    invoke-${r8?"static":"virtual"} {v0,p1}, ${host}->${bridge}
    return-void
.end method`);
    }
    for (const host of ["Listener","WithEffect"]) {
        const owner="Lsample/"+host+";", adapter="Lsample/-$$Lambda$"+host+"$abc;";
        put(host+".smali",`.class public ${owner}
.super Ljava/lang/Object;
.field private value:I
.method public synthetic lambda$store$0(II)V
    .locals 0
    sub-int/2addr p1, p2
    iput p1, p0, ${owner}->value:I
    return-void
.end method
.method private static invoke(Ljava/util/function/IntConsumer;)V
    .locals 1
    const/4 v0, 5
    invoke-interface {p0,v0}, Ljava/util/function/IntConsumer;->accept(I)V
    return-void
.end method
.method public apply(I)I
    .locals 1
    new-instance v0, ${adapter}
    invoke-direct {v0,p0,p1}, ${adapter}-><init>(${owner}I)V
    invoke-static {v0}, ${owner}->invoke(Ljava/util/function/IntConsumer;)V
    iget v0, p0, ${owner}->value:I
    return v0
.end method
`);
        put(host+"Sam.smali",`.class public final synthetic ${adapter}
.super Ljava/lang/Object;
.implements Ljava/util/function/IntConsumer;
.field public final host:${owner}
.field public final n:I
.method public constructor <init>(${owner}I)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    ${host==="WithEffect"?"invoke-static {}, Ljava/lang/System;->gc()V":""}
    iput-object p1, p0, ${adapter}->host:${owner}
    iput p2, p0, ${adapter}->n:I
    return-void
.end method
.method public final accept(I)V
    .locals 2
    iget-object v0, p0, ${adapter}->host:${owner}
    iget v1, p0, ${adapter}->n:I
    invoke-virtual {v0,v1,p1}, ${owner}->lambda$store$0(II)V
    return-void
.end method
`);
    }
    put("Bridge.smali",`.class public Lsample/Bridge;
.super Ljava/lang/Object;
.field public current:I
.method public static bound(Ljava/util/concurrent/atomic/AtomicInteger;)Ljava/lang/Runnable;
    .locals 1
    new-instance v0, Lsample/Bridge$$ExternalSyntheticLambda2;
    invoke-direct {v0,p0}, Lsample/Bridge$$ExternalSyntheticLambda2;-><init>(Ljava/util/concurrent/atomic/AtomicInteger;)V
    invoke-static {v0}, Lsample/Bridge;->task(Ljava/lang/Runnable;)Ljava/lang/Runnable;
    move-result-object v0
    return-object v0
.end method
.method private static task(Ljava/lang/Runnable;)Ljava/lang/Runnable;
    .locals 0
    return-object p0
.end method
.method public static nested(Lsample/Closed;)Ljava/util/function/Consumer;
    .locals 1
    new-instance v0, Lsample/-$$Lambda$Closed$nested;
    invoke-direct {v0,p0}, Lsample/-$$Lambda$Closed$nested;-><init>(Lsample/Closed;)V
    invoke-static {v0}, Lsample/Bridge;->keep(Ljava/util/function/Consumer;)Ljava/util/function/Consumer;
    move-result-object v0
    return-object v0
.end method
.method private static keep(Ljava/util/function/Consumer;)Ljava/util/function/Consumer;
    .locals 0
    return-object p0
.end method
.method public static synthetic $r8$lambda$boxed(J)Ljava/lang/Long;
    .locals 1
    invoke-static {p0,p1}, Ljava/lang/Long;->valueOf(J)Ljava/lang/Long;
    move-result-object v0
    return-object v0
.end method
.method public static function()Ljava/lang/Object;
    .locals 1
    new-instance v0, Lsample/Bridge$$ExternalSyntheticLambda1;
    invoke-direct {v0}, Lsample/Bridge$$ExternalSyntheticLambda1;-><init>()V
    invoke-static {v0}, Lsample/Bridge;->identity(Ljava/util/function/Function;)Ljava/lang/Object;
    move-result-object v0
    return-object v0
.end method
.method private static identity(Ljava/util/function/Function;)Ljava/lang/Object;
    .locals 0
    return-object p0
.end method
.method public snapshot()Ljava/lang/Object;
    .locals 2
    new-instance v0, Lsample/Bridge$$ExternalSyntheticLambda0;
    iget v1, p0, Lsample/Bridge;->current:I
    invoke-direct {v0,v1}, Lsample/Bridge$$ExternalSyntheticLambda0;-><init>(I)V
    const/4 v1, 1
    iput v1, p0, Lsample/Bridge;->current:I
    invoke-static {v0}, Lsample/Bridge;->take(Ljava/util/concurrent/Callable;)Ljava/lang/Object;
    move-result-object v1
    return-object v1
.end method
.method private static synthetic lambda$compute$0(I)Ljava/lang/Integer;
    .locals 1
    .annotation system Ldalvik/annotation/Throws;
        value = { Ljava/io/IOException; }
    .end annotation
    add-int/lit8 v0, p0, 4
    invoke-static {v0}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;
    move-result-object v0
    return-object v0
.end method
.method public static synthetic $r8$lambda$bridge(I)Ljava/lang/Integer;
    .locals 1
    invoke-static {p0}, Lsample/Bridge;->lambda$compute$0(I)Ljava/lang/Integer;
    move-result-object v0
    return-object v0
.end method
.method private static take(Ljava/util/concurrent/Callable;)Ljava/lang/Object;
    .locals 0
    return-object p0
.end method
.method public static make(I)Ljava/lang/Object;
    .locals 1
    new-instance v0, Lsample/Bridge$$ExternalSyntheticLambda0;
    invoke-direct {v0, p0}, Lsample/Bridge$$ExternalSyntheticLambda0;-><init>(I)V
    invoke-static {v0}, Lsample/Bridge;->take(Ljava/util/concurrent/Callable;)Ljava/lang/Object;
    move-result-object v0
    return-object v0
.end method
`);
    put("Function.smali",`.class public final synthetic Lsample/Bridge$$ExternalSyntheticLambda1;
.super Ljava/lang/Object;
.implements Ljava/util/function/Function;
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public final apply(Ljava/lang/Object;)Ljava/lang/Object;
    .locals 2
    check-cast p1, Ljava/lang/Long;
    invoke-virtual {p1}, Ljava/lang/Long;->longValue()J
    move-result-wide v0
    invoke-static {v0,v1}, Lsample/Bridge;->$r8$lambda$boxed(J)Ljava/lang/Long;
    move-result-object v0
    return-object v0
.end method
`);
    put("Bound.smali",`.class public final synthetic Lsample/Bridge$$ExternalSyntheticLambda2;
.super Ljava/lang/Object;
.implements Ljava/lang/Runnable;
.field final captured:Ljava/util/concurrent/atomic/AtomicInteger;
.method public constructor <init>(Ljava/util/concurrent/atomic/AtomicInteger;)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput-object p1,p0,Lsample/Bridge$$ExternalSyntheticLambda2;->captured:Ljava/util/concurrent/atomic/AtomicInteger;
    return-void
.end method
.method public final run()V
    .locals 1
    iget-object v0,p0,Lsample/Bridge$$ExternalSyntheticLambda2;->captured:Ljava/util/concurrent/atomic/AtomicInteger;
    invoke-virtual {v0}, Ljava/util/concurrent/atomic/AtomicInteger;->incrementAndGet()I
    return-void
.end method`);
    put("Worker.smali",`.class public final synthetic Lsample/Bridge$$ExternalSyntheticLambda0;
.super Ljava/lang/Object;
.implements Ljava/util/concurrent/Callable;
.field final captured:I
.method public constructor <init>(I)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput p1, p0, Lsample/Bridge$$ExternalSyntheticLambda0;->captured:I
    return-void
.end method
.method public final call()Ljava/lang/Object;
    .locals 1
    iget v0, p0, Lsample/Bridge$$ExternalSyntheticLambda0;->captured:I
    invoke-static {v0}, Lsample/Bridge;->$r8$lambda$bridge(I)Ljava/lang/Integer;
    move-result-object v0
    return-object v0
.end method
`);
    put("Target.smali",`.class public interface abstract Lsample/Target;
.super Ljava/lang/Object;
.method public abstract first()Z
.end method
.method public abstract second()Z
.end method
.method public abstract apply(Ljava/lang/Object;)V
.end method
`);
    put("Updates.smali",`.class public abstract Lsample/Updates;
.super Ljava/lang/Object;
.method public static constructor-impl(Lsample/Target;)Lsample/Target;
    .locals 0
    return-object p0
.end method
.method public static set-impl(Lsample/Target;Ljava/lang/Object;)V
    .locals 1
    invoke-interface {p0}, Lsample/Target;->first()Z
    move-result v0
    if-nez v0, :apply
    invoke-interface {p0}, Lsample/Target;->second()Z
    move-result v0
    if-nez v0, :end
    :apply
    invoke-interface {p0,p1}, Lsample/Target;->apply(Ljava/lang/Object;)V
    :end
    return-void
.end method
`);
    put("Active.smali",`.class public abstract Lsample/Active;
.super Ljava/lang/Object;
.method static constructor <clinit>()V
    .locals 0
    invoke-static {}, Ljava/lang/System;->gc()V
    return-void
.end method
.method public static constructor-impl(Lsample/Target;)Lsample/Target;
    .locals 0
    return-object p0
.end method
`);
    put("ActiveUser.smali",`.class public Lsample/ActiveUser;
.super Ljava/lang/Object;
.method public static run(Lsample/Target;)Lsample/Target;
    .locals 1
    invoke-static {p0}, Lsample/Active;->constructor-impl(Lsample/Target;)Lsample/Target;
    move-result-object v0
    return-object v0
.end method
`);
    put("UpdatesUser.smali",`.class public Lsample/UpdatesUser;
.super Ljava/lang/Object;
.method public static run(Lsample/Target;Ljava/lang/Object;)V
    .locals 1
    invoke-static {p0}, Lsample/Updates;->constructor-impl(Lsample/Target;)Lsample/Target;
    move-result-object v0
    invoke-static {v0,p1}, Lsample/Updates;->set-impl(Lsample/Target;Ljava/lang/Object;)V
    return-void
.end method
`);
    for (const host of ["Delegate", "ImpureDelegate"]) {
        put(host+".smali",`.class public final Lsample/${host};
.super Ljava/lang/Object;
.method private static final draw$lambda$0(Lsample/Slot;)Ljava/lang/String;
    .locals 1
    ${host==="ImpureDelegate"?"invoke-static {}, Ljava/lang/System;->gc()V":""}
    invoke-interface {p0}, Lsample/Slot;->read()Ljava/lang/Object;
    move-result-object v0
    check-cast v0, Ljava/lang/String;
    return-object v0
.end method
.method private static final draw$lambda$1(Lsample/Slot;Ljava/lang/String;)V
    .locals 0
    invoke-interface/range {p0 .. p1}, Lsample/Slot;->write(Ljava/lang/Object;)V
    return-void
.end method
.method private static final draw$lambda$2(Lsample/Slot;)V
    .locals 1
    invoke-static {p0}, Lsample/${host};->draw$lambda$0(Lsample/Slot;)Ljava/lang/String;
    move-result-object v0
    invoke-static {p0,v0}, Lsample/${host};->draw$lambda$1(Lsample/Slot;Ljava/lang/String;)V
    return-void
.end method
.method public static synthetic $r8$lambda$draw(Lsample/Slot;)V
    .locals 0
    invoke-static {p0}, Lsample/${host};->draw$lambda$2(Lsample/Slot;)V
    return-void
.end method`);
        put(host+"Sam.smali",`.class public final synthetic Lsample/${host}Sam;
.super Ljava/lang/Object;
.implements Ljava/util/function/Consumer;
.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public accept(Ljava/lang/Object;)V
    .locals 0
    check-cast p1, Lsample/Slot;
    invoke-static {p1}, Lsample/${host};->$r8$lambda$draw(Lsample/Slot;)V
    return-void
.end method`);
    }
    put("KotlinHost.smali",`.class public final Lsample/KotlinHost;
.super Ljava/lang/Object;
.method public static normalize(I)I
    .locals 0
    add-int/lit8 p0,p0,5
    return p0
.end method
.method private static final draw$lambda$1(I)I
    .locals 1
    invoke-static {p0}, Lsample/KotlinHost;->normalize(I)I
    move-result v0
    return v0
.end method
.method public static synthetic $r8$lambda$forward(I)I
    .locals 1
    invoke-static {p0}, Lsample/KotlinHost;->draw$lambda$1(I)I
    move-result v0
    return v0
.end method
.method private static clean(Ljava/lang/String;)Ljava/lang/String;
    .locals 0
    invoke-virtual {p0}, Ljava/lang/String;->trim()Ljava/lang/String;
    move-result-object p0
    return-object p0
.end method
.method public static synthetic access$100(Ljava/lang/String;)Ljava/lang/String;
    .locals 0
    invoke-static {p0}, Lsample/KotlinHost;->clean(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0
    return-object p0
.end method`);
    put("KotlinSam.smali",`.class public final synthetic Lsample/KotlinSam;
.super Ljava/lang/Object;
.implements Ljava/util/function/IntUnaryOperator;
.field public final omitted:J
.field public final written:I
.method public constructor <init>(I)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput p1,p0,Lsample/KotlinSam;->written:I
    return-void
.end method
.method public final applyAsInt(I)I
    .locals 1
    invoke-static {p1}, Lsample/KotlinHost;->$r8$lambda$forward(I)I
    move-result v0
    return v0
.end method
.method public static trim(Ljava/lang/String;)Ljava/lang/String;
    .locals 0
    invoke-static {p0}, Lsample/KotlinHost;->access$100(Ljava/lang/String;)Ljava/lang/String;
    move-result-object p0
    return-object p0
.end method`);
    for(const [host,guard] of [["Shared",""],["Impure","invoke-static {}, Ljava/lang/System;->gc()V"]]){
        const owner="-$$Lambda$"+host+"$callback";
        put(host+".smali",`.class public Lsample/${host};
.super Ljava/lang/Object;
.method static synthetic lambda$callback$0(Ljava/lang/String;)Ljava/lang/Object;
    .locals 0
    return-object p0
.end method
.method public static get()Ljava/util/function/Function;
    .locals 1
    sget-object v0, Lsample/${owner};->INSTANCE:Lsample/${owner};
    return-object v0
.end method
`);
        put(owner+".smali",`.class public final synthetic Lsample/${owner};
.super Ljava/lang/Object;
.implements Ljava/util/function/Function;
.field public static final synthetic INSTANCE:Lsample/${owner};
.method static constructor <clinit>()V
    .locals 1
    ${guard}
    new-instance v0, Lsample/${owner};
    invoke-direct {v0}, Lsample/${owner};-><init>()V
    sput-object v0, Lsample/${owner};->INSTANCE:Lsample/${owner};
    return-void
.end method
.method private constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method
.method public final apply(Ljava/lang/Object;)Ljava/lang/Object;
    .locals 0
    check-cast p1, Ljava/lang/String;
    invoke-static {p1}, Lsample/${host};->lambda$callback$0(Ljava/lang/String;)Ljava/lang/Object;
    move-result-object p1
    return-object p1
.end method
`);
    }
    put("Nested.smali",`.class public final synthetic Lsample/-$$Lambda$Closed$nested;
.super Ljava/lang/Object;
.implements Ljava/util/function/Consumer;
.field public final captured:Lsample/Closed;
.method public constructor <init>(Lsample/Closed;)V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput-object p1,p0,Lsample/-$$Lambda$Closed$nested;->captured:Lsample/Closed;
    return-void
.end method
.method public final accept(Ljava/lang/Object;)V
    .locals 1
    iget-object v0,p0,Lsample/-$$Lambda$Closed$nested;->captured:Lsample/Closed;
    check-cast p1,Ljava/lang/String;
    invoke-virtual {v0,p1}, Lsample/Closed;->lambda$send$0$Host(Ljava/lang/String;)V
    return-void
.end method
`);
    put("Branch.smali",`.class public Lsample/Branch;
.super Ljava/lang/Object;
.method public static acquire(I)Lsample/Resource;
    .locals 3
    const/4 v2, 0
    :begin
    new-instance v2, Lsample/Resource;
    invoke-direct {v2,p0}, Lsample/Resource;-><init>(I)V
    :ready
    .catchall {:begin .. :ready} :early
    invoke-virtual {v2}, Lsample/Resource;->work()V
    :end
    .catchall {:ready .. :end} :late
    invoke-virtual {v2}, Lsample/Resource;->release()V
    return-object v2
    :late
    move-exception v0
    goto :finally
    :early
    move-exception v1
    const/4 v2, 0
    move-object v0, v1
    :finally
    if-eqz v2, :throw
    invoke-virtual {v2}, Lsample/Resource;->release()V
    :throw
    throw v0
.end method
.method public static asInt(Z)Ljava/lang/Integer;
    .locals 1
    invoke-static {p0}, Ljava/lang/Integer;->valueOf(I)Ljava/lang/Integer;
    move-result-object v0
    return-object v0
.end method
.method public static invert(I)Ljava/lang/Boolean;
    .locals 1
    xor-int/lit8 v0, p0, 1
    invoke-static {v0}, Ljava/lang/Boolean;->valueOf(Z)Ljava/lang/Boolean;
    move-result-object v0
    return-object v0
.end method
.method public static evaluate(Ljava/lang/String;)I
    .locals 2
    const/4 v1, 0x3
    if-eqz p0, :end
    :begin
    invoke-static {p0}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v0
    :done
    .catch Ljava/lang/NumberFormatException; {:begin .. :done} :handler
    add-int/lit8 v1, v0, 0x5
    goto :end
    :handler
    move-exception v0
    const/4 v1, -0x2
    :end
    return v1
.end method
.method public static shared(II)I
    .locals 2
    if-eqz p0, :common
    add-int/lit8 v0, p0, 1
    if-ge v0, p1, :common
    const/4 v1, 6
    goto :merge
    :common
    move v0, p0
    const/4 v1, 3
    :merge
    add-int/2addr v0, v1
    return v0
.end method
.method public static protectedRange(Ljava/lang/String;)I
    .locals 2
    :start
    invoke-static {p0}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v0
    goto :success
    :badNumber
    move-exception v1
    goto :failure
    :badState
    move-exception v1
    goto :failure
    :success
    add-int/lit8 v0, v0, 1
    :stop
    .catch Ljava/lang/NumberFormatException; {:start .. :stop} :badNumber
    .catch Ljava/lang/IllegalStateException; {:start .. :stop} :badState
    return v0
    :failure
    const/4 v0, -4
    return v0
.end method
.method public static sharedAfterWork(I[I)I
    .locals 2
    if-eqz p0, :fallback
    if-gtz p0, :positive
    const/4 v1, 0
    aput p0, p1, v1
    goto :fallback
    :positive
    const/4 v0, 4
    goto :join
    :fallback
    const/4 v0, 7
    :join
    add-int/2addr v0, p0
    return v0
.end method
.method public static index([IZI)I
    .locals 1
    aput p2, p0, p1
    aget v0, p0, p1
    return v0
.end method
.method public static erased(Ljava/lang/Object;)V
    .annotation system Ldalvik/annotation/Signature;
        value = {"(TT;)V"}
    .end annotation
    .locals 0
    return-void
.end method
`);
    java("java","-cp",resolve(process.env.DROIDASC_MCP_SMALI_HOME,"lib","*"),
        "com.android.tools.smali.smali.Main","assemble",root,"-o",dex);
    const safe=render("PlainSam"),guarded=render("GuardedSam"),branch=render("Branch");
    const local="Local$$ExternalSyntheticLambda0";
    const leaf="Leaf$$ExternalSyntheticLambda0";
    for(const veto of tails.slice(1)){
        expectSend(render(veto+"$$ExternalSyntheticLambda0").source,veto);
    }
    if(process.argv[3]==="--radguard"){
        expectCalc(render(local).source,"Local");
        expectSend(render(leaf).source,"Leaf");
    }
    if(process.argv[3]!=="--radguard"){
        const adapter=render(local).source;
        assert.doesNotMatch(adapter,/\$r8\$lambda\$calc/);
        put(local+".java",adapter);
        const virtual=render(leaf).source;
        assert.doesNotMatch(virtual,/lambda\$send|\.record\(/);
        put(leaf+".java",virtual);
        for(const name of [guardedGetter,restart]){
            const source=render(name).source;
            assert.doesNotMatch(source,/\$r8\$lambda|invokeExact|\.paint\(/);
            put(name+".java",source);
        }
        put("Unit.java","package kotlin; public enum Unit { INSTANCE }");
        put("CheckLocal.java",`package sample;
class Leaf {
    final java.util.concurrent.atomic.AtomicInteger result = new java.util.concurrent.atomic.AtomicInteger();
}
public class CheckLocal {
    public static void main(String[] args){
        if(new Local$$ExternalSyntheticLambda0().applyAsInt(5)!=8)throw new AssertionError();
        Leaf host=new Leaf();
        Leaf$$ExternalSyntheticLambda0 sam=new Leaf$$ExternalSyntheticLambda0(host);
        sam.accept("value");
        if(host.result.get()!=3)throw new AssertionError();
        try {sam.accept(42);throw new AssertionError();}catch(ClassCastException expected){}
        if(host.result.get()!=3)throw new AssertionError();
        if(!new CatchHost$$ExternalSyntheticLambda0(" 17 ").get().equals(17))throw new AssertionError();
        if(!new CatchHost$$ExternalSyntheticLambda0("bad").get().equals(-3))throw new AssertionError();
        try {new CatchHost$$ExternalSyntheticLambda0(null).get();throw new AssertionError();}
        catch(NullPointerException expected){}
        var draw=new RestartHost$$ExternalSyntheticLambda0("value");
        var trace=new StringBuilder();
        if(draw.apply(trace,2)!=kotlin.Unit.INSTANCE || draw.apply(trace,-4)!=kotlin.Unit.INSTANCE)
            throw new AssertionError();
        try { draw.apply("bad",null);throw new AssertionError(); } catch(ClassCastException expected){}
        try { draw.apply(trace,null);throw new AssertionError(); } catch(NullPointerException expected){}
        if(!trace.toString().equals("value3"))throw new AssertionError(trace);
    }
}`);
        java("javac","-proc:none","--release","17","-d",".",local+".java",leaf+".java",
            guardedGetter+".java",restart+".java","Unit.java","CheckLocal.java");
        java("java","-cp",".","sample.CheckLocal");
        for(const veto of ["Literal","Reflect","Foreign"]){
            expectCalc(render(veto+"$$ExternalSyntheticLambda0").source,veto);
        }
        const split="Split$$ExternalSyntheticLambda0";
        assert.doesNotMatch(render(split).source,/\$r8\$lambda\$calc/);
        put("SplitUse.smali",`.class public Lsample/SplitUse;
.super Ljava/lang/Object;
.field public other:Lsample/${split};
`);
        java("java","-cp",resolve(process.env.DROIDASC_MCP_SMALI_HOME,"lib","*"),
            "com.android.tools.smali.smali.Main","assemble","SplitUse.smali","-o","classes2.dex");
        copyFileSync(dex,join(root,"classes.dex"));
        java("jar","cf","multi.zip","classes.dex","classes2.dex");
        expectCalc(render(split,join(root,"multi.zip")).source,"Split");
        expectSend(render(leaf,join(root,"multi.zip")).source,"Leaf");
        const updates=render("UpdatesUser").source;
        assert(render("ActiveUser").source.includes('.findStatic(sample.Active.class, "constructor-impl",'));
        assert(!updates.includes("Updates."),updates);
        put("UpdatesUser.java",updates);
        put("Target.java",render("Target").source);
        put("Check.java",`package sample;
public class Check implements Target {
    int calls, updates;
    boolean first, second;
    public boolean first(){calls++;return first;}
    public boolean second(){calls++;return second;}
    public void apply(Object value){if(value!=this)throw new AssertionError();updates++;}
    public static void main(String[] args){
        for(int i=0;i<4;i++){
            Check c=new Check();c.first=(i&1)!=0;c.second=(i&2)!=0;
            UpdatesUser.run(c,c);
            if(c.calls!=(c.first?1:2)||c.updates!=(c.first||!c.second?1:0))throw new AssertionError();
        }
    }
}`);
        java("javac","-proc:none","--release","8","-d",".","UpdatesUser.java","Target.java","Check.java");
        java("java","-cp",".","sample.Check");
    }
    const listener=render("Listener"),effect=render("WithEffect");
    assert(listener.source.includes("Listener.this.lambda$store$0("),listener.source);
    assert(!effect.source.includes("WithEffect.this."),effect.source);
    if(listener.member_references) {
        const call=listener.member_references.find(r=>r.name==="lambda$store$0"&&!r.declaration);
        assert(call && listener.source.slice(call.start,call.end)===call.name,JSON.stringify(listener));
    }
    put("Listener.java",listener.source);
    assert(!safe.source.includes("lambda$forward"),safe.source);
    assertLookup(guarded.source,"Static","Guarded","$r8$lambda$forward","int.class, int.class");
    put("PlainSam.java",safe.source);
    const kotlin=render("KotlinSam").source;
    const delegated=render("DelegateSam").source;
    assert.doesNotMatch(delegated,/lambda\$/);
    assertLookup(render("ImpureDelegateSam").source,"Static","ImpureDelegate","$r8$lambda$draw","void.class, sample.Slot.class");
    put("DelegateSam.java", delegated);
    assert.match(kotlin,/KotlinHost\.normalize\(/,kotlin);
    assert.doesNotMatch(kotlin,/access\$100|\$r8\$lambda/);
    put("KotlinSam.java",kotlin);
    put("Branch.java",branch.source);
    const bridge=render("Bridge");
    assert(bridge.source.includes("call() throws java.io.IOException"),bridge.source);
    assert(bridge.source.includes(".incrementAndGet();"),bridge.source);
    put("Bridge.java",bridge.source);
    for (const name of ["ClosedSam","R8InstanceSam"]) {
        const source=render(name).source;
        assert.doesNotMatch(source,/lambda\$/);
        assert.match(source,/requireNonNull/);
        put(name+".java",source);
    }
    for (const name of ["Open","Hidden"]) {
        expectSend(render(name+"Sam").source,name);
    }
    assertLookup(render("R8GuardedSam").source,"Static","R8Guarded","$r8$lambda$forward",
        "void.class, sample.R8Guarded.class, String.class");
    const shared=render("Shared");
    assert(shared.source.includes("// DEX singleton:"),shared.source);
    assert(!render("Impure").source.includes("// DEX singleton:"));
    put("Shared.java",shared.source);
    put("Run.java",`package sample;
interface Slot {
    Object read();
    void write(Object value);
    void write(String value);
}
class CountingSlot implements Slot {
    Object value="hello";
    int reads,writes;
    public Object read(){reads++;return value;}
    public void write(Object value){if(value!=this.value)throw new AssertionError();writes++;}
    public void write(String value){throw new AssertionError();}
}
class Closed {
    final java.util.concurrent.atomic.AtomicInteger result=new java.util.concurrent.atomic.AtomicInteger();
}
class R8Instance {
    final java.util.concurrent.atomic.AtomicInteger result=new java.util.concurrent.atomic.AtomicInteger();
}
class KotlinHost {
    public static int normalize(int n){return n+5;}
}
class Resource {
    static int releases;
    static final RuntimeException failure=new RuntimeException();
    final int mode;
    Resource(int mode){this.mode=mode;if(mode==1)throw failure;}
    void work(){if(mode==2)throw failure;}
    void release(){releases++;if(mode==3)throw failure;}
}
public class Run {
    public static void main(String[] args) throws Exception {
        if(Shared.get()!=Shared.get() || !"ok".equals(Shared.get().apply("ok")))throw new AssertionError();
        try { Shared.get().apply(42); throw new AssertionError(); }
        catch(ClassCastException expected) {}
        for(int m=0;m<4;m++){
            Resource.releases=0;
            try {
                if(Branch.acquire(m).mode!=0 || m!=0)throw new AssertionError();
            } catch(RuntimeException failure) {
                if(m==0 || failure!=Resource.failure)throw new AssertionError();
            }
            if(Resource.releases!=(m==1?0:1))throw new AssertionError();
        }
        KotlinSam sam=new KotlinSam(8);
        DelegateSam delegate=new DelegateSam();
        CountingSlot slot=new CountingSlot();
        delegate.accept(slot);
        slot.value=42;
        try {delegate.accept(slot);throw new AssertionError();}
        catch(ClassCastException expected){}
        if(slot.reads!=2 || slot.writes!=1)throw new AssertionError();
        if(sam.applyAsInt(6)!=11 || sam.omitted!=0 || sam.written!=8
                || !"abc".equals(KotlinSam.trim(" abc ")))throw new AssertionError();
        try {KotlinSam.trim(null);throw new AssertionError();}
        catch(NullPointerException expected){}
        if(!((java.util.concurrent.Callable)Bridge.make(19)).call().equals(23))
            throw new AssertionError();
        Closed closed=new Closed();
        R8Instance instance=new R8Instance();
        Runnable bound=Bridge.bound(closed.result);
        if(closed.result.get()!=0)throw new AssertionError();
        bound.run();
        new ClosedSam(closed).accept("unused");
        new R8InstanceSam(instance).accept("unused");
        if(closed.result.get()!=2 || instance.result.get()!=1)throw new AssertionError();
        Bridge.nested(closed).accept("delayed");
        if(closed.result.get()!=3)throw new AssertionError();
        for(java.util.function.Consumer callback:
                new java.util.function.Consumer[]{new ClosedSam(null),new R8InstanceSam(null),Bridge.nested(null)}){
            try {callback.accept(42);throw new AssertionError();}
            catch(ClassCastException expected){}
            try {callback.accept("valid");throw new AssertionError();}
            catch(NullPointerException expected){}
        }
        Bridge bridge=new Bridge();
        bridge.current=19;
        java.util.concurrent.Callable task=(java.util.concurrent.Callable)bridge.snapshot();
        if(bridge.current!=1 || !task.call().equals(23))throw new AssertionError();
        java.util.function.Function function=(java.util.function.Function)Bridge.function();
        if(!function.apply(Long.MAX_VALUE).equals(Long.MAX_VALUE))throw new AssertionError();
        try { function.apply("bad"); throw new AssertionError(); }
        catch(ClassCastException expected) {}
        if(Branch.asInt(true)!=1 || Branch.asInt(false)!=0 || Branch.invert(1) || !Branch.invert(0))
            throw new AssertionError();
        PlainSam op=new PlainSam();
        Listener listener=new Listener();
        if(listener.apply(13)!=8 || listener.apply(-7)!=-12)throw new AssertionError();
        if(op.applyAsInt(-12)!=-5 || op.applyAsInt(Integer.MAX_VALUE)!=Integer.MIN_VALUE+6)
            throw new AssertionError();
        if(Branch.evaluate(null)!=3 || Branch.evaluate("17")!=22 || Branch.evaluate("bad")!=-2)
            throw new AssertionError();
        if(Branch.shared(0,10)!=3 || Branch.shared(4,5)!=7 || Branch.shared(4,6)!=11)
            throw new AssertionError();
        int[] result={0,0};
        if(Branch.sharedAfterWork(0,result)!=7 || Branch.sharedAfterWork(1,result)!=5
                || result[0]!=0 || Branch.sharedAfterWork(-2,result)!=5 || result[0]!=-2)
            throw new AssertionError();
        if(Branch.index(result,true,42)!=42 || result[1]!=42
                || Branch.index(result,false,12)!=12 || result[0]!=12)throw new AssertionError();
        Branch.erased("unbound method type");
        if(Branch.protectedRange("12")!=13 || Branch.protectedRange("no")!=-4)
            throw new AssertionError();
    }
}`);
    java("javac","-proc:none","--release","8","-d",".","Shared.java","PlainSam.java","KotlinSam.java","DelegateSam.java","Branch.java","Listener.java","Bridge.java","ClosedSam.java","R8InstanceSam.java","Run.java");
    java("java","-cp",".","sample.Run");
    console.log("PASS static and instance lambdas, cast and receiver checks, virtual references, captured listener, constructor side effects, exact overloaded forwarding, class initialization barrier and catch continuation");
} finally {rmSync(root,{recursive:true,force:true});}
