// Only execute the in-tree fixture, never a supplied application.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync,mkdirSync,writeFileSync,rmSync,readdirSync} from "node:fs";
import {join,resolve} from "node:path";
import {tmpdir} from "node:os";
import {fixtureEnv} from "./fixture-env.mjs";

const binary=resolve(process.argv[2]);
const tools=resolve(process.env.NATIVE_ANDROID_TOOLS);
const root=mkdtempSync(join(tmpdir(),"droidasc-source-"));
const pkg="org.example.droidascfixture";
const base=resolve("tests/fixtures/android/app/src/main/java",pkg.replaceAll(".","/"));
const java=(name,args)=>execFileSync(process.env.JAVA_HOME?join(process.env.JAVA_HOME,"bin",name):name,args,{encoding:"utf8"});
const cases=join(root,"Quality.java");
const runner=join(root,"Run.java");
writeFileSync(cases,`package ${pkg};
interface Child extends GenericValue<String> {
    default String label() { return value(); }
}
public class Quality {
    static final String[] ALPHABET = {"a", "b"};
    static final String Z_LAST = "last";
    public int lengths(java.util.List<String> input) {
        java.util.List<String> copy = new java.util.ArrayList<>(input);
        int total = 0;
        for (String value : copy) total += value.length() + value.indexOf("x");
        return total;
    }
    static int seed;
    static final long initialized;
    static { seed = 17; initialized = Long.parseLong("48"); }
    public synchronized int read() { return seed; }
    public int distance(int v) { return v < 0 ? -v : v; }
    public int sum(int n) { int total=0; for (int i=0; i<n; i++) total+=i; return total; }
    public boolean even(int n) { return (n & 1) == 0; }
    public int eager(boolean a, boolean b, boolean c) {
        if ((a & b) | (c ^ a)) return 17;
        return -3;
    }
    public int bitmask(int a, int b, int c) {
        if (((a & b) | (c ^ a)) != 0) return 17;
        return -3;
    }
    public int reusedFlag(String text, int code) {
        boolean present = !text.isEmpty();
        int result = 0;
        if (code != 0 || present) {
            result += code;
            if (present) result += text.length();
        }
        return result;
    }
    public Object[][] grid(int rows) { return new Object[rows][]; }
    public int[][][] cube(int sides) { return new int[sides][][]; }
    public int parse(String value) {
        try { return Integer.parseInt(value); }
        catch (NumberFormatException e) { return -1; }
    }
    public String exceptions(int choice) {
        try {
            if (choice == 1) throw new java.io.IOException("io");
            if (choice == 2) throw new ReflectiveOperationException("reflect");
            return "ok";
        } catch (java.io.IOException | ReflectiveOperationException e) {
            return e.getMessage();
        }
    }
    public String explain(String value) {
        try { return Integer.toString(Integer.parseInt(value)); }
        catch (NumberFormatException e) { return e.getMessage(); }
    }
    public int select(int n) {
        switch(n) { case -1: return 2; case 4: return 9; default: return 6; }
    }
    public <T extends Number> T identity(T input) { return input; }
    public String[] collect(String... items) throws java.io.IOException { return items; }
}`);
writeFileSync(runner,`package ${pkg};
public class Run {
    public static void main(String[] args) throws Exception {
        MethodCases cases = new MethodCases();
        GenericValue<String> viaInterface = cases;
        Probe p = new Probe();
        Quality q = new Quality();
        System.out.println(viaInterface.value());
        System.out.println(cases.choose(1) + cases.choose("x") + cases.café());
        System.out.println(cases.arrays(null, 12L)[0]);
        System.out.println(p.describe() + p.marker() + p.visits);
        System.out.println(q.read() + q.identity(25));
        System.out.println(q.lengths(java.util.Arrays.asList("ab", "", "xyz")));
        System.out.println(java.util.Arrays.toString(Quality.ALPHABET) + Quality.Z_LAST);
        System.out.println(Quality.initialized);
        for (int flags=0;flags<8;flags++) {
            System.out.println(q.eager((flags&1)!=0,(flags&2)!=0,(flags&4)!=0));
            System.out.println(q.bitmask(flags,flags-2,flags%3));
            System.out.println(q.reusedFlag((flags & 1) == 0 ? "" : "abc", flags/2));
        }
        System.out.println(q.grid(3).length + ":" + (q.grid(3)[0] == null));
        System.out.println(q.cube(2).length + ":" + (q.cube(2)[1] == null));
        System.out.println(q.parse("oops") + ":" + q.parse("42"));
        for (int choice=0;choice<3;choice++) System.out.println(q.exceptions(choice));
        System.out.println(q.explain("oops") + ":" + q.explain("42"));
        System.out.println(((Child) () -> "child").label());
        for(int i=-4;i<=9;i++)
            System.out.println(q.distance(i)+":"+q.sum(i)+":"+q.even(i)+":"+q.select(i));
        System.out.println(String.join("/", q.collect("one","two")));
    }
}`);
try {
    const old=join(root,"original"), next=join(root,"rebuilt");
    const compile=(out,src)=>java("javac",["-encoding","UTF-8","--release","8","-g","-d",out,...src,runner]);
    compile(old,[join(base,"MethodCases.java"),join(base,"Probe.java"),cases]);
    const dir=join(old,pkg.replaceAll(".","/"));
    const files=readdirSync(dir).filter(f=>f.endsWith(".class") && f!=="Run.class");
    const dex=join(root,"dex");
    mkdirSync(dex);
    java("java",["-cp",join(tools,"lib","d8.jar"),"com.android.tools.r8.D8","--min-api","26","--output",dex,...files.map(f=>join(dir,f))]);
    const sources=[];
    const rendered=new Map();
    for(const file of files){
        const name=file.slice(0,-6);
        const cls="L"+pkg.replaceAll(".","/")+"/"+name+";";
        const render=(...args)=>JSON.parse(execFileSync(binary,[join(dex,"classes.dex"),cls,...args],{env:fixtureEnv(root),encoding:"utf8"}));
        const result=render();
        assert.equal(result.next_offset,null);
        rendered.set(name,result.source);
        if(name==="MethodCases"){
            const bridge=render(cls+"->value()Ljava/lang/Object;");
            assert.match(bridge.source,/Object value\(/);
            assert(bridge.member_references.some(r=>r.declaration && r.synthetic));
        }
        const path=join(root,name+".java");
        writeFileSync(path,result.source);
        sources.push(path);
    }
    compile(next,sources);
    assert(!rendered.get("MethodCases").includes("Object value("));
    const quality=rendered.get("Quality");
    assert.match(quality,/int eager\([^}]* & [^}]* \| [^}]* \^ /);
    assert.match(quality,/synchronized int read/);
    assert.match(quality,/throws java\.io\.IOException/);
    assert.match(quality,/<T extends (java\.lang\.)?Number> T identity/);
    const run=out=>java("java",["-cp",out,pkg+".Run"]);
    assert.equal(run(next),run(old));
    console.log("PASS Java -> D8 -> native -> javac, behavioral equality:",files.length,"classes");
    if(process.env.NATIVE_ANDROID_JAR && process.argv[3]){
        // Compile only. Never run code or annotation processors from an APK.
        const apk=resolve(process.argv[3]);
        const read=(...args)=>JSON.parse(execFileSync(binary,[apk,...args],{
            env:fixtureEnv(resolve(apk,"..")),encoding:"utf8"
        }));
        const inventory=read();
        assert.equal(inventory.items.length,inventory.total);
        const batch=inventory.items.map(({class_name},i)=>{
            const simple=class_name.slice(1,-1).split("/").pop();
            assert.match(simple,/^[A-Za-z_$][A-Za-z0-9_$]*$/);
            const result=read(class_name);
            assert.equal(result.next_offset,null);
            const folder=join(root,"fixture-"+i);
            mkdirSync(folder);
            const path=join(folder,simple+".java");
            writeFileSync(path,result.source);
            return path;
        });
        java("javac",["-proc:none","-encoding","UTF-8","--release","8","-cp",
            process.env.NATIVE_ANDROID_JAR,"-d",join(root,"android"),...batch]);
        console.log("PASS Android fixture recompiled:",batch.length,"classes");
    }
} finally {
    rmSync(root,{recursive:true,force:true});
}
