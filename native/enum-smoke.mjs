// Only run locally authored, controlled fixtures. No application inputs.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync, mkdirSync, readdirSync, rmSync, writeFileSync} from "node:fs";
import {delimiter,join,resolve} from "node:path";
import {tmpdir} from "node:os";

const bin=resolve(process.argv[2]);
const env=process.env;
const root=mkdtempSync(join(tmpdir(),"droidasc-enum-"));
const run=(name,...args)=>execFileSync(env.JAVA_HOME && name!==bin?join(env.JAVA_HOME,"bin",name):name,
    args,{cwd:root,encoding:"utf8"});
const compile=(dest,...files)=>run("javac","--release","8","-proc:none","-g","-d",dest,...files);
const fixture=`package sample;
enum Month {JAN, FEB, MAR, APR, MAY, JUN, JUL, AUG, SEP, OCT, NOV, DEC}
class Prices {
    static int price(Month month) {
        switch(month) {
            case DEC: return 7;
            case JUL: case FEB: return 3;
            default: return 5;
        }
    }
}
enum Flags {
    OFF(false,'a'), ON(true,'b');
    final boolean enabled;
    final char letter;
    Flags(boolean enabled, char letter) { this.enabled=enabled; this.letter=letter; }
}
enum ExtraInit {
    ONE, TWO;
    static { System.out.println("side effect"); }
}
enum Annotated { @Deprecated OLD, NEW }
`;
const runner=`package sample;
public class Runner {
    public static void main(String[] args){
        for(Month m: Month.values()) System.out.println(m.name()+":"+m.ordinal()+":"+Prices.price(m));
        try { Prices.price(null); throw new AssertionError(); } catch(NullPointerException expected) {}
        for(Flags f: Flags.values()) System.out.println(f+":"+f.enabled+":"+f.letter);
    }
}`;
try {
    writeFileSync(join(root,"Original.java"),fixture);
    writeFileSync(join(root,"Runner.java"),runner);
    for(const name of ["before","after","dex"]) mkdirSync(join(root,name));
    compile("before","Original.java","Runner.java");
    if(env.KOTLIN_HOME){
        writeFileSync(join(root,"Phase.kt"),"package sample\nenum class Phase { QUEUED, RUNNING, FINISHED, UNKNOWN }");
        run("java","-cp",resolve(env.KOTLIN_HOME,"lib","*"),
            "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler","-kotlin-home",resolve(env.KOTLIN_HOME),
            "-jvm-target","1.8","-d","before","Phase.kt");
    }
    const files=readdirSync(join(root,"before","sample")).map(n=>join("before","sample",n));
    run("java","-cp",resolve(env.NATIVE_ANDROID_TOOLS,"lib","d8.jar"),
        "com.android.tools.r8.D8","--min-api","26","--output","dex",...files);
    const render=name=>JSON.parse(run(bin,join("dex","classes.dex"),"Lsample/"+name+";"));
    for(const name of ["Month","Flags"]){
        const {source,origin}=render(name);
        assert.equal(origin.enum_form,"declaration",source);
        writeFileSync(join(root,name+".java"),source);
    }
    const prices=render("Prices");
    assert.doesNotMatch(prices.source,/\$SwitchMap/);
    assert.match(prices.source,/case DEC:/);
    assert(prices.member_references.some(r=>r.name==="DEC" &&
        r.declaring_class==="Lsample/Month;" && prices.source.slice(r.start,r.end)==="DEC"));
    writeFileSync(join(root,"Prices.java"),prices.source);
    compile("after","Month.java","Flags.java","Prices.java","Runner.java");
    const before=run("java","-cp","before","sample.Runner");
    assert.equal(before.trim().split(/\r?\n/).length,14);
    assert.equal(run("java","-cp","after","sample.Runner"),before);
    const init=render("ExtraInit");
    assert.equal(init.origin.enum_form,"lowered_class");
    assert.match(init.source,/println\("side effect"\)/);
    assert.equal(render("Annotated").origin.enum_form,"lowered_class");
    console.log("PASS enum range, boolean and char arguments, 14 JVM results, static side effect and annotated constant fallback");
    if(env.KOTLIN_HOME){
        const {source,origin,member_references:links}=render("Phase");
        assert.equal(origin.enum_form,"declaration",source);
        assert.match(source,/\$ENTRIES = kotlin\.enums\.EnumEntriesKt\.enumEntries\(values\(\)\)/);
        assert.match(source,/getEntries\(\)/);
        assert(links.some(r=>r.name==="enumEntries" && r.declaring_class==="Lkotlin/enums/EnumEntriesKt;" &&
            source.slice(r.start,r.end)==="enumEntries"));
        writeFileSync(join(root,"Phase.java"),source);
        writeFileSync(join(root,"States.java"),`package sample;
public class States {
    public static void main(String[] args) {
        Object entries = Phase.getEntries();
        Phase.values()[0] = null;
        System.out.println(entries == Phase.getEntries());
        for (Object item : Phase.getEntries()) {
            Phase p = (Phase)item;
            System.out.println(p.name() + ":" + p.ordinal() + ":" + (p == Phase.valueOf(p.name())));
        }
    }
}`);
        const stdlib=resolve(env.KOTLIN_HOME,"lib","kotlin-stdlib.jar");
        const exercise=(dest,...src)=>{
            const cp=[dest,stdlib].join(delimiter);
            compile(dest,"-cp",cp,"States.java",...src);
            return run("java","-cp",cp,"sample.States");
        };
        const expected=exercise("before");
        assert.match(expected,/^true\r?\nQUEUED:0:true/);
        assert.equal(exercise("after","Phase.java"),expected);
        console.log("PASS Kotlin enum entries initialization, getter identity, ordering and lookup");
    }
} finally {
    rmSync(root,{recursive:true,force:true});
}
