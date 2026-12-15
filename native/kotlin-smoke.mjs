import assert from "node:assert/strict";
import {execFileSync, spawn} from "node:child_process";
import {copyFileSync, mkdtempSync, rmSync, writeFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {tmpdir} from "node:os";
import {delimiter, join, resolve} from "node:path";
import {createInterface} from "node:readline";
import {fixtureEnv} from "./fixture-env.mjs";

const {JAVA_HOME,KOTLIN_HOME,NATIVE_ANDROID_TOOLS}=process.env;
assert(KOTLIN_HOME && NATIVE_ANDROID_TOOLS,"Set KOTLIN_HOME and NATIVE_ANDROID_TOOLS");
const bin=resolve(process.argv[2]);
const cwd = mkdtempSync(join(tmpdir(), "kotlin-roundtrip-"));
const run = (exe, ...args) => execFileSync(JAVA_HOME ? resolve(JAVA_HOME,"bin",exe) : exe, args, {cwd, encoding:"utf8"});
const write = (name, text) => writeFileSync(join(cwd,name), text);
const kotlinc = (src, dest) => run("java","-cp",resolve(KOTLIN_HOME,"lib","*"),
    "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler","-kotlin-home",resolve(KOTLIN_HOME),
    "-jvm-target","1.8","-d",dest,src);
let child;
try {
    write("Fixture.kt", `package sample
class Arithmetic {
    fun seven(): Int = 7
    fun truth(): Boolean = true
    fun identity(flag: Boolean): Boolean = flag
    fun add(left: Int, right: Int): Int = left + right
    fun difference(left: Int, right: Int): Int = left - right
    fun product(left: Int, right: Int): Int = left * right
    fun mask(x: Int): Int = x and 255
    fun reverse(x: Int): Int = 7 - x
    fun complement(x: Int): Int = x.inv()
    fun shift(x: Int, y: Int): Int = x ushr y
    fun combine(x: Int, y: Int): Int = x xor y
    fun choose(flag: Boolean, x: Int, y: Int): Int = if (flag) x else y
    fun offset(value: Int): Int = value + 7
    fun sign(x: Int): Int = if (x < 0) -1 else 1
    fun compare(x: Int, y: Int): Int = if (x < y) -1 else if (x > y) 1 else 0
    fun same(x: Int, y: Int): Boolean = x == y
    fun larger(x: Int, y: Int): Int = if (x >= y) x else y
    fun adjust(x: Int): Int = if (x != 0) x + 1 else x - 1
}
class Loop { fun sum(x: Int): Int { var s = 0; for (i in 1..x) s += i; return s } }
class Counter(val start: Int, var count: Int, val ready: Boolean, var isActive: Boolean) {
    fun initial(): Int = start
    fun running(): Boolean = isActive
    fun sum(): Int = start + count
    fun plus(delta: Int): Int = count + delta
}
class Label(val title: String, val weight: Int, var note: String) { fun text(): String = title }
class OptionalLabel(val title: String?, var note: String?, val required: String) {
    fun text(): String? = title
    fun current(): String? = note
    fun widened(): String? = required
}
class NullableOnly(var name: String?) { fun read(): String? = name }
class Nullable {
    fun keep(value: String?): String? = value
    fun absent(): String? = null
    fun literal(): String = "hello\\$\\n\\t𐐀"
    fun fallback(value: String?): String = value ?: "missing"
    fun both(a: String?, b: String?): String? = a ?: b
}
class Lookup {
    fun dense(x: Int): Int = when(x) {
        -2 -> 42
        -1 -> -1
        0 -> 13
        1 -> 5
        2 -> 0
        else -> 90
    }
    fun sparse(x: Int): Int = when(x) {
        -9000 -> 6
        20 -> -4
        350 -> 98
        90000 -> 7
        else -> -7
    }
}
class Bad(val x: Int) { val twice: Int get() = x * 2 }
`);
    kotlinc("Fixture.kt","original.jar");
    write("Plain.java","package sample; public final class Plain { public final int seven() { return 7; } }");
    run("javac","-proc:none","--release","8","-d",".","Plain.java");
    run("java","-cp",resolve(NATIVE_ANDROID_TOOLS,"lib","d8.jar"),"com.android.tools.r8.D8",
        "--min-api","26","--output",".","original.jar",join("sample","Plain.class"));
    child=spawn(bin,[],{
        stdio:["pipe","pipe","inherit"],
        env:fixtureEnv(cwd),
    });
    const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let id=0;
    async function rpc(method,params){
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++id,method,params})+"\n");
        const response=JSON.parse((await lines.next()).value);
        assert.equal(response.id,id);
        assert(!response.error,JSON.stringify(response.error));
        return response.result;
    }
    async function call(name,args){
        const result=await rpc("tools/call",{name,arguments:args});
        assert(!result.isError,JSON.stringify(result));
        return result.structuredContent;
    }
    await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"test",version:"1"}});
    child.stdin.write(JSON.stringify({jsonrpc:"2.0",method:"notifications/initialized"})+"\n");
    const {analysis_id}=await call("load_artifact",{path:join(cwd,"classes.dex")});
    const target={analysis_id,class_name:"Lsample/Arithmetic;"};
    const java=await call("apk_get_class_source",target);
    const kotlin={...target,source_language:"kotlin"};
    const {source,format,member_references}=await call("apk_get_class_source",kotlin);
    assert.equal(format,"kotlin");
    const add=member_references.find(ref=>ref.name==="add" && ref.descriptor==="(II)I" && ref.declaration);
    assert(add);
    assert.equal(source.slice(add.start,add.end),"add");
    assert.notEqual(java.source,source);
    assert.match(source,/fun add\(left: kotlin.Int, right: kotlin.Int\): kotlin.Int = left \+ right/);
    assert.match(source,/if \(x < y\) -1 else if \(x > y\) 1 else 0/);
    assert.match(source,/if \(x < 0\) -1 else 1/);
    const page=await call("apk_get_class_source",{...kotlin,limit:35});
    const tail=await call("apk_get_class_source",{...kotlin,offset:page.next_offset});
    assert.equal(page.source+tail.source,source);
    assert.equal((await call("apk_get_class_source",target)).source,java.source);
    const properties=[];
    for (const name of ["Counter","Label","OptionalLabel","NullableOnly","Lookup","Nullable"]) {
        const class_name="Lsample/"+name+";";
        const result=await call("apk_get_class_source",{...kotlin,class_name});
        assert.equal(result.format,"kotlin");
        for(const field of result.member_references.filter(ref=>ref.kind==="field")){
            assert(field.declaration);
            assert.equal(result.source.slice(field.start,field.end),field.name);
        }
        properties.push({class_name,source:result.source});
    }
    const [counter,label,optional,nullable,lookup]=properties.map(p=>p.source);
    assert(counter.includes("class Counter(val start: kotlin.Int, var count: kotlin.Int, val ready: kotlin.Boolean, var isActive: kotlin.Boolean)"));
    assert(counter.includes("this.start + this.count"));
    assert(counter.includes("this.count + delta"));
    assert(label.includes("class Label(val title: kotlin.String, val weight: kotlin.Int, var note: kotlin.String)"));
    assert(optional.includes("class OptionalLabel(val title: kotlin.String?, var note: kotlin.String?, val required: kotlin.String)"));
    assert(optional.includes("fun current(): kotlin.String? = this.note"));
    assert(optional.includes("fun widened(): kotlin.String? = this.required"));
    assert(nullable.includes("class NullableOnly(var name: kotlin.String?)"));
    assert(properties[5].source.includes('value ?: "missing"'));
    assert(properties[5].source.includes('a ?: b'));
    assert.equal(lookup.match(/when \(x\)/g)?.length,2);
    assert.match(lookup,/-2 -> 42[\s\S]*2 -> 0[\s\S]*else -> 90/);
    assert.match(lookup,/-9000 -> 6[\s\S]*90000 -> 7[\s\S]*else -> -7/);
    for (const name of ["Loop","Plain","Bad"]) {
        const rejected=await rpc("tools/call",{name:"apk_get_class_source",arguments:{...kotlin,class_name:"Lsample/"+name+";"}});
        assert(rejected.isError,JSON.stringify(rejected));
    }
    await call("close_artifact",{analysis_id});
    write("Recovered.kt",[source,...properties.map(p=>p.source)].map((s,i)=>i?s.replace(/^package sample\s+/,""):s).join("\n"));
    kotlinc("Recovered.kt","recovered.jar");
    write("Check.java",`import sample.Arithmetic;
public class Check {
    public static void main(String[] args) {
        Arithmetic a = new Arithmetic();
        System.out.println(a.seven()+" "+a.truth()+" "+a.identity(false)+" "+a.identity(true));
        int[] values = {Integer.MIN_VALUE, -9, 0, 5, Integer.MAX_VALUE};
        for (int x: values) {
            System.out.println(a.mask(x)+" "+a.reverse(x)+" "+a.complement(x));
            System.out.println(a.offset(x)+" "+a.sign(x)+" "+a.adjust(x));
            for (int y: values) {
                System.out.println(a.shift(x,y)+" "+a.combine(x,y)+" "+a.choose(x>y,x,y));
                System.out.println(a.add(x,y)+" "+a.difference(x,y)+" "+a.product(x,y));
                System.out.println(a.compare(x,y)+" "+a.same(x,y)+" "+a.larger(x,y));
            }
        }
    }
}`);
    run("javac","-proc:none","--release","8","-cp","original.jar","Check.java");
    const check=jar=>run("java","-cp",[jar,"."].join(delimiter),"Check");
    const baseline=check("original.jar");
    assert.match(baseline,/^7 true false true/);
    const comparisons=baseline.trim().split(/\s+/).length;
    assert.equal(comparisons,259);
    assert.equal(check("recovered.jar"),baseline);
    write("Properties.java",`import sample.Counter;
import sample.Label;
public class Properties {
    public static void main(String[] args) {
        int[] values = {Integer.MIN_VALUE,-1,0,1,Integer.MAX_VALUE};
        for (int x: values) {
            Counter c = new Counter(x,1,x>0,false);
            System.out.println(c.getStart()+" "+c.initial()+" "+c.getReady()+" "+c.running()+" "+c.sum());
            for (int y: values) {
                c.setCount(y);
                c.setActive(y>x);
                System.out.println(c.getCount()+" "+c.isActive()+" "+c.running()+" "+c.sum()+" "+c.plus(x));
            }
        }
        Label l = new Label("first",7,"a");
        System.out.println(l.getTitle()+" "+l.text()+" "+l.getWeight()+" "+l.getNote());
        l.setNote("second");
        System.out.println(l.getNote());
        try { new Label(null,0,"ok"); throw new AssertionError(); }
        catch (NullPointerException expected) { System.out.println("checked-title"); }
        try { l.setNote(null); throw new AssertionError(); }
        catch (NullPointerException expected) { System.out.println(l.getNote()); }
    }
}`);
    run("javac","-proc:none","--release","8","-cp","original.jar","Properties.java");
    const propertyCheck=jar=>run("java","-cp",[jar,".",resolve(KOTLIN_HOME,"lib","kotlin-stdlib.jar")].join(delimiter),"Properties");
    const values=propertyCheck("original.jar");
    assert.equal(values.trim().split(/\s+/).length,157);
    assert.equal(propertyCheck("recovered.jar"),values);
    console.log("PASS Kotlin primary val/var, Boolean is getter, field reads and String null checks: 157 JVM comparisons");
    write("Optional.java",`import sample.OptionalLabel;
import sample.NullableOnly;
public class Optional {
    public static void main(String[] args) {
        for (String value : new String[]{null,"named"}) {
            OptionalLabel l = new OptionalLabel(value,null,"required");
            NullableOnly n = new NullableOnly(value);
            System.out.println(l.getTitle()+" "+l.text()+" "+l.getNote()+" "+l.widened()+" "+n.read());
            for (String next : new String[]{"updated",null}) {
                l.setNote(next);
                n.setName(next);
                System.out.println(l.current()+" "+l.getNote()+" "+n.read()+" "+n.getName());
            }
        }
        try { new OptionalLabel(null,null,null); throw new AssertionError(); }
        catch (NullPointerException expected) { System.out.println("checked-required"); }
    }
}`);
    run("javac","-proc:none","--release","8","-cp","original.jar","Optional.java");
    const optionCheck=jar=>run("java","-cp",[jar,".",resolve(KOTLIN_HOME,"lib","kotlin-stdlib.jar")].join(delimiter),"Optional");
    const options=optionCheck("original.jar");
    assert.equal(options.trim().split(/\s+/).length,27);
    assert.equal(optionCheck("recovered.jar"),options);
    write("Strings.java", `public class Strings {
        public static void main(String[] args) {
            sample.Nullable s = new sample.Nullable();
            System.out.println(s.literal() + s.absent());
            for (String a : new String[]{null, "", "text"}) {
                System.out.println(s.keep(a) + ":" + s.fallback(a));
                for (String b : new String[]{null, "", "other"}) System.out.println(s.both(a,b));
            }
        }
    }`);
    run("javac","-proc:none","--release","8","-cp","original.jar","Strings.java");
    const strings=jar=>run("java","-cp",[jar,".",resolve(KOTLIN_HOME,"lib","kotlin-stdlib.jar")].join(delimiter),"Strings");
    assert.equal(strings("recovered.jar"),strings("original.jar"));
    console.log("PASS Kotlin nullable joins, Elvis expressions and supplementary characters");
    console.log("PASS Kotlin nullable String mixed and nullable-only properties: 27 JVM comparisons");
    write("Branches.java",`import sample.Lookup;
public class Branches {
    public static void main(String[] args) {
        Lookup l = new Lookup();
        int[] values = {Integer.MIN_VALUE,-9001,-9000,-8999,-3,-2,-1,0,1,2,3,19,20,21,349,350,351,89999,90000,90001,Integer.MAX_VALUE};
        for (int value: values) System.out.println(l.dense(value)+" "+l.sparse(value));
    }
}`);
    run("javac","-proc:none","--release","8","-cp","original.jar","Branches.java");
    const branchCheck=jar=>run("java","-cp",[jar,"."].join(delimiter),"Branches");
    const switches=branchCheck("original.jar");
    assert.equal(switches.trim().split(/\s+/).length,42);
    assert.equal(branchCheck("recovered.jar"),switches);
    console.log("PASS Kotlin when expressions: 42 packed/sparse JVM comparisons");
    if(process.argv[3]){
        copyFileSync(join(cwd,"classes.dex"),join(process.argv[3],"kotlin.dex"));
        const classes=[{class_name:target.class_name,source},...properties];
        writeFileSync(join(process.argv[3],"kotlin.json"),JSON.stringify(classes.map(({class_name,source})=>({
            class_name,source_language:"kotlin",source_sha256:createHash("sha256").update(source).digest("hex")
        }))));
    }
    console.log("PASS Kotlin metadata names, cache separation, paging, if/else, loop and Java rejection and",comparisons,"JVM result comparisons");
} finally {
    child?.stdin.end();
    rmSync(cwd,{recursive:true,force:true});
}
