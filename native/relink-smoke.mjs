// Only the generated test dependency and its controlled caller are executed.
import assert from "node:assert/strict";
import {execFileSync,spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {mkdtempSync,readFileSync,rmSync,writeFileSync,existsSync} from "node:fs";
import {tmpdir} from "node:os";
import {delimiter,join,resolve} from "node:path";

assert(process.env.NATIVE_ASM_CP,"set NATIVE_ASM_CP to the ASM classpath");
const cp=process.env.NATIVE_ASM_CP.split(delimiter).map(p=>resolve(p)).join(delimiter);
const bin=resolve(process.env.JAVA_HOME || "/opt/tools/environment/jdk-17","bin");
const tool=name=>join(bin,name+(process.platform==="win32"?".exe":""));
const relink=resolve("native/Relink.java");
const root=mkdtempSync(join(tmpdir(),"relink-smoke-"));
const options={cwd:root,encoding:"utf8",timeout:60000};
const java=(...args)=>execFileSync(tool("java"),args,options);
const put=(name,source)=>{
    const path=join(root,name);
    writeFileSync(path,source,{flag:"wx"});
    return path;
};
const sha=path=>createHash("sha256").update(readFileSync(path)).digest("hex");
const dependency=join(root,"dependency.jar");
const output=join(root,"output.jar");
try {
    const builder=put("MakeDependency.java",`import java.nio.file.*;
import java.util.jar.*;
import org.objectweb.asm.*;
import static org.objectweb.asm.Opcodes.*;
class MakeDependency {
    static void method(ClassWriter writer,String name,int access,int delta) {
        MethodVisitor m=writer.visitMethod(ACC_STATIC|access,name,"(I)I",null,null);
        m.visitCode();
        m.visitVarInsn(ILOAD,0);
        m.visitIntInsn(BIPUSH,delta);
        m.visitInsn(IADD);
        m.visitInsn(IRETURN);
        m.visitMaxs(2,1);
        m.visitEnd();
    }
    public static void main(String[] args) throws Exception {
        ClassWriter writer=new ClassWriter(0);
        writer.visit(V1_8,ACC_PUBLIC|ACC_FINAL|ACC_SUPER,"library/Value-Box",null,"java/lang/Object",null);
        method(writer,"fold-impl",ACC_PUBLIC,7);
        method(writer,"access$100",ACC_PUBLIC|ACC_SYNTHETIC|ACC_BRIDGE,-3);
        method(writer,"hidden",ACC_PRIVATE,17);
        writer.visitEnd();
        try (JarOutputStream jar=new JarOutputStream(Files.newOutputStream(Path.of(args[0])))) {
            jar.putNextEntry(new JarEntry("library/Value-Box.class"));
            jar.write(writer.toByteArray());
            jar.closeEntry();
        }
    }
}`);
    java("-cp",cp,builder,dependency);
    const digest=sha(dependency);
    const caller=put("Run.java",`package demo;
public class Run {
    public static void main(String[] args) {
        int n=Integer.parseInt(args[0]);
        System.out.println(library.$dex$Value$2d$Box.$dex$fold$2d$impl(n));
        System.out.println(library.$dex$Value$2d$Box.access$100(n));
        System.out.println(library.$dex$Value$2d$Box.class.getName());
        System.out.println("library/$dex$Value$2d$Box");
        System.out.println("$dex$fold$2d$impl");
        System.out.println("Llibrary/$dex$Value$2d$Box;");
    }
}`);
    java("-cp",cp,relink,dependency,output,caller);
    assert.equal(sha(dependency),digest);
    const entries=execFileSync(tool("jar"),["tf",output],options).split(/\r?\n/);
    assert(entries.includes("demo/Run.class"));
    assert(!entries.some(e=>e.startsWith("library/") && e.endsWith(".class")),
        "output must use the original dependency, not a copied or renamed class");
    for(const n of [-13,0,29]){
        const stdout=java("-cp",[output,dependency].join(delimiter),"demo.Run",String(n));
        assert.deepEqual(stdout.trimEnd().split(/\r?\n/),[
            String(n+7),String(n-3),"library.Value-Box",
            "library/$dex$Value$2d$Box","$dex$fold$2d$impl","Llibrary/$dex$Value$2d$Box;",
        ]);
    }
    const invalid=put("Denied.java",`package demo;
public class Denied {
    public static int run(int n) { return library.$dex$Value$2d$Box.hidden(n); }
}`);
    const denied=join(root,"denied.jar");
    const result=spawnSync(tool("java"),["-cp",cp,relink,dependency,denied,invalid],options);
    assert.ifError(result.error);
    assert.equal(result.signal,null);
    assert.notEqual(result.status,0,"private method was made accessible");
    assert.match(result.stdout+"\n"+result.stderr,/private|report\.access/i);
    if(existsSync(denied)){
        const files=execFileSync(tool("jar"),["tf",denied],options).split(/\r?\n/);
        assert(!files.includes("demo/Denied.class"));
    }
    assert.equal(sha(dependency),digest);
    const contract=put("Contract.java",`package api;
public interface Contract {
    void accept(Object item) throws java.io.IOException;
    void extra();
}`);
    const stripped=put("Stripped.java",`package host.api;
interface Contract {
    void accept(Object item);
    void accept(String item);
}`);
    const archive=(src,out,folder)=>{
        execFileSync(tool("javac"),["-proc:none","-d",root,src],options);
        execFileSync(tool("jar"),["cf",out,"-C",root,folder],options);
    };
    archive(contract,"api.jar","api");
    archive(stripped,"stripped.jar","host");
    const consumer=put("Consumer.java",`package host.api;
class Consumer implements Contract {
    public void accept(Object item) throws java.io.IOException { throw new java.io.IOException(); }
    public void accept(String item) {}
    void run(Contract c) { c.accept("exact overload"); }
}`);
    const compile=(out,overlay)=>spawnSync(tool("java"),
        ["-cp",cp,relink,"stripped.jar",out,consumer],
        {...options,env:{...process.env,NATIVE_RELINK_THROWS:overlay}});
    const missing=compile("missing.jar","");
    assert.match(missing.stderr,/cannot implement|does not throw/);
    assert(!existsSync(join(root,"missing.jar")));
    const recovered=compile("consumer.jar","host=api.jar");
    assert.equal(recovered.status,0,recovered.stderr);
    assert.match(recovered.stderr,/Recovered throws: .*accept/);
    const continuation=put("Continuation.java","package kotlin.coroutines; public interface Continuation {}");
    const checked=put("Checked.java",`package demo;
public final class Checked {
    static final java.io.IOException original = new java.io.IOException();
    public static Object call(boolean fail) throws java.io.IOException {
        if(fail)throw original;
        return "ok";
    }
}`);
    execFileSync(tool("javac"),["-proc:none","-d",root,continuation,checked],options);
    const suspend=put("Suspend.java",`package demo;
public class Suspend {
    public Object resume(boolean fail, kotlin.coroutines.Continuation continuation) {
        return Checked.call(fail);
    }
}`);
    const prefix="Ldemo/Suspend;->resume(";
    const suffix="Lkotlin/coroutines/Continuation;)Ljava/lang/Object;";
    const mismatch=put("wrong.txt",prefix+"I"+suffix);
    const evidence=put("original.txt",prefix+"Z"+suffix);
    const args=["-cp",cp,relink,dependency,"suspend.jar",suspend,root];
    const rejected=spawnSync(tool("java"),[...args,mismatch],options);
    assert.notEqual(rejected.status,0);
    assert(!existsSync(join(root,"suspend.jar")));
    java(...args,evidence);
    const check=put("Identity.java",`package demo;
class Identity {
    public static void main(String[] args) {
        Suspend s=new Suspend();
        if(!s.resume(false,null).equals("ok"))throw new AssertionError();
        try {s.resume(true,null);throw new AssertionError();}
        catch(Exception failure){if(failure!=Checked.original)throw new AssertionError();}
    }
}`);
    const testCp=["suspend.jar",root].join(delimiter);
    execFileSync(tool("javac"),["-proc:none","-sourcepath","","-cp",testCp,"-d",root,check],options);
    java("-cp",testCp,"demo.Identity");
    console.log("PASS symbols, visibility, exact exception overlay, suspend descriptor and exception identity");
} finally {
    rmSync(root,{recursive:true,force:true});
}
