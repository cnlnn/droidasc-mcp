// Two physical DEX entries plus an unrelated class with a misleading '$' name.
import assert from "node:assert/strict";
import {execFileSync,spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {mkdirSync,mkdtempSync,renameSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {resolve,join} from "node:path";
import {fixtureEnv} from "./fixture-env.mjs";

const dir=mkdtempSync(join(tmpdir(),"nested-dex-"));
const jdk=(tool,args)=>execFileSync(process.env.JAVA_HOME?join(process.env.JAVA_HOME,"bin",tool):tool,
    args,{cwd:dir,encoding:"utf8"});
const d8=resolve(process.env.NATIVE_ANDROID_TOOLS,"lib","d8.jar");
const bin=resolve(process.argv[2]);
try {
    writeFileSync(join(dir,"Outer.java"),`package example;
public class Outer {
    public static int café() { return 42; }
    public static String label() {return "é example.Outer$Inner";}
    public static int use(int n) {return new Inner(n).get();}
    public static class Inner {
        private final int value;
        public Inner(int n) {value=n;}
        public int get(){return value;}
    }
}
class Outer$Unrelated { }
class SafeBase {
    final int n;
    SafeBase(int n){if(n<0)throw new IllegalArgumentException("negative"); this.n=n;}
}
class CallsOverride {
    final int observed;
    CallsOverride(int n){observed=read();}
    int read(){return 0;}
}
class Holder {
    int value;
    Observable make(int n){return new Observable(n);}
    class Safe extends SafeBase {
        Safe(int n){super(n);}
        int read(){return Holder.this.value+n;}
    }
    class Observable extends CallsOverride {
        Observable(int n){super(n);}
        int read(){return Holder.this.value;}
    }
}
`);
    jdk("javac",["-proc:none","--release","8","-encoding","UTF-8","-g","-d",".","Outer.java"]);
    for(const [index,inputs] of [["",["Outer","Outer$Unrelated","SafeBase","CallsOverride"]],
        ["2",["Outer$Inner","Holder","Holder$Safe","Holder$Observable"]]]){
        const out="dex"+index;
        mkdirSync(join(dir,out));
        jdk("java",["-cp",d8,"com.android.tools.r8.D8","--min-api","26","--output",out,
            ...inputs.map(name=>"example/"+name+".class")]);
        renameSync(join(dir,out,"classes.dex"),join(dir,"classes"+index+".dex"));
    }
    writeFileSync(join(dir,"Factory.java"),`package example;
public class Factory {
    public static java.util.function.IntUnaryOperator add(int step) {
        return value -> value + step;
    }
    public static class Inner {
        public static class Leaf {
            public static java.util.function.IntUnaryOperator multiply(int factor) {
                return value -> value * factor;
            }
        }
    }
}
class Factory$Impostor {
    public static java.util.function.IntUnaryOperator ignored(int step) {
        return value -> value - step;
    }
}`);
    jdk("javac",["-proc:none","--release","8","-g","-d",".","Factory.java"]);
    mkdirSync(join(dir,"split"));
    jdk("java",["-cp",d8,"com.android.tools.r8.D8","--min-api","21","--file-per-class",
        "--output","split","example/Factory.class","example/Factory$Inner.class",
        "example/Factory$Inner$Leaf.class","example/Factory$Impostor.class"]);
    for(const [name,i] of [["Factory",3],["Factory$$ExternalSyntheticLambda0",4],
        ["Factory$Inner$Leaf$$ExternalSyntheticLambda0",5],["Factory$Inner$Leaf",6],
        ["Factory$Inner",7],["Factory$Impostor",8],["Factory$Impostor$$ExternalSyntheticLambda0",9]])
        renameSync(join(dir,"split","example",name+".dex"),join(dir,"classes"+i+".dex"));
    jdk("jar",["cf","unit.zip","classes.dex",...Array.from({length:8},(_,i)=>"classes"+(i+2)+".dex")]);
    const child=spawn(bin,[],{cwd:dir,env:fixtureEnv(dir),stdio:["pipe","pipe","inherit"]});
    const done=once(child,"exit");
    const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
    let seq=0;
    async function rpc(method,params){
        child.stdin.write(JSON.stringify({jsonrpc:"2.0",id:++seq,method,params})+"\n");
        const result=JSON.parse((await lines.next()).value);
        assert.equal(result.id,seq);
        assert(!result.error && !result.result.isError,JSON.stringify(result));
        return result.result.structuredContent;
    }
    const call=(name,args)=>rpc("tools/call",{name,arguments:args});
    try {
        await rpc("initialize",{protocolVersion:"2025-06-18",clientInfo:{name:"unit",version:"1"},capabilities:{}});
        child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
        const {analysis_id}=await call("load_artifact",{path:join(dir,"unit.zip")});
        const q={analysis_id,class_name:"Lexample/Outer;"};
        const unit=await call("apk_get_class_source",{...q,include_nested:true});
        assert.deepEqual(unit.source_unit.members.map(r=>[r.class_name,r.dex_entry]),[
            ["Lexample/Outer;","classes.dex"],["Lexample/Outer$Inner;","classes2.dex"]
        ]);
        assert.equal(unit.source_unit.members[1].anonymous,false);
        assert.equal(unit.source_unit.members[1].inner_name,"Inner");
        assert(!unit.source.includes("Unrelated"));
        assert.equal(unit.next_offset,null);
        assert(!(await call("apk_get_class_source",q)).source.includes("class Outer$Inner"));
        for(const [inner,canMove] of [["Safe",true],["Observable",false]]){
            const {source}=await call("apk_get_class_source",{analysis_id,class_name:"Lexample/Holder$"+inner+";"});
            const capture=source.indexOf("this.this$0 = "),parent=source.indexOf("super(");
            assert(capture>=0 && parent>=0 && (parent<capture)===canMove,source);
        }
        const factory={analysis_id,class_name:"Lexample/Factory;"};
        const lambda=await call("apk_get_class_source",{...factory,include_nested:true});
        assert.deepEqual(lambda.source_unit.members.map(m=>m.dex_entry),[
            "classes3.dex","classes4.dex","classes7.dex","classes6.dex","classes5.dex"
        ],lambda.source);
        assert(!lambda.source.includes("Impostor"));
        const leaf=lambda.source_unit.members.at(-1);
        for (const selected of [leaf.class_name,leaf.enclosing_class]) {
            const input={analysis_id,class_name:selected,include_enclosing:true,limit:79};
            let text="",offset=0;
            do {
                const page=await call("apk_get_class_source",{...input,offset});
                assert.equal(page.class_name,factory.class_name);
                assert.equal(page.requested_class,selected);
                assert.equal(page.source_unit.members[page.source_unit.selected_member].class_name,selected);
                text+=page.source;
                offset=page.next_offset;
            } while(offset!==null);
            assert.equal(text,lambda.source);
            const physical=await call("apk_get_class_source",{analysis_id,class_name:selected});
            assert.equal(physical.class_name,selected);
            assert.equal(physical.source_unit,undefined);
        }
        const unrelated=await call("apk_get_class_source",{analysis_id,class_name:"Lexample/Outer$Unrelated;",include_enclosing:true});
        assert.equal(unrelated.class_name,"Lexample/Outer$Unrelated;");
        assert.equal(unrelated.source_unit.members.length,1);
        assert.equal(leaf.enclosing_class,"Lexample/Factory$Inner$Leaf;");
        assert.equal(leaf.ownership_evidence,"synthetic_sam_constructor_and_callback");
        assert(lambda.source.slice(leaf.start,leaf.end).includes("class Factory$Inner$Leaf$$ExternalSyntheticLambda0"));
        assert.equal(lambda.source_unit.members[1].dex_entry,"classes4.dex");
        assert.equal(lambda.source_unit.members[1].ownership_evidence,"synthetic_sam_constructor_and_callback");
        assert(!(await call("apk_get_class_source",factory)).source.includes("class Factory$$ExternalSyntheticLambda"));
        const layout = async name=>call("apk_get_class_source",{
            analysis_id,class_name:"Lexample/"+name+";",nested_classes:true,
        });
        const outer=await layout("Outer$Inner");
        assert.equal(outer.source_unit.layout,"nested_classes");
        assert.equal(outer.source_unit.selected_member,1);
        assert.equal(outer.source_unit.members[1].member_form,"static");
        assert(outer.source.includes("public static class Inner {"),outer.source);
        assert(outer.source.includes("new example.Outer.Inner("),outer.source);
        assert(outer.source.includes("\\u00e9 example.Outer$Inner"),outer.source);
        assert(!outer.source.includes("Unrelated"));
        const ctor=outer.member_references.find(r=>r.name==="<init>"&&r.declaring_class===outer.requested_class);
        assert.equal(Array.from(outer.source).slice(ctor.start,ctor.end).join(""),"Inner");
        const holder=await layout("Holder");
        assert(!holder.source.includes("this$0"),holder.source);
        assert(holder.source.includes("Holder.this.value"),holder.source);
        assert(holder.source_unit.members.slice(1).every(m=>m.member_form==="implicit_outer"));
        const deep=await layout("Factory$Inner$Leaf");
        const members=deep.source_unit.members;
        const selected=members[deep.source_unit.selected_member];
        const parent=members.find(m=>m.class_name===selected.enclosing_class);
        assert(parent.start<selected.start && selected.end<parent.end);
        assert.equal(members[0].end,Array.from(deep.source).length);
        assert.deepEqual(members.map(m=>m.class_name),lambda.source_unit.members.map(m=>m.class_name));
        const flat=await call("apk_get_class_source",{analysis_id,class_name:deep.requested_class,include_enclosing:true});
        assert.equal(flat.source,lambda.source);
        assert.equal((await layout("Outer$Unrelated")).source_unit.layout,"package_companions");
        const base=await layout("SafeBase"), calls=await layout("CallsOverride");
        assert((await call("close_artifact",{analysis_id})).closed);
        mkdirSync(join(dir,"rebuilt"));
        writeFileSync(join(dir,"rebuilt","Outer.java"),unit.source);
        writeFileSync(join(dir,"rebuilt","Run.java"),
            "package example; public class Run { public static void main(String[] a){System.out.print(Outer.use(73));}}");
        jdk("javac",["-proc:none","--release","8","-cp","rebuilt","-d","rebuilt","rebuilt/Outer.java","rebuilt/Run.java"]);
        assert.equal(jdk("java",["-cp","rebuilt","example.Run"]),"73");
        writeFileSync(join(dir,"rebuilt","Factory.java"),lambda.source);
        writeFileSync(join(dir,"rebuilt","Capture.java"),
            "package example; public class Capture { public static void main(String[] a){System.out.print(Factory.add(4).applyAsInt(9)); System.out.print(\":\"+Factory$Inner$Leaf.multiply(3).applyAsInt(7));}}");
        jdk("javac",["-proc:none","--release","8","-cp","rebuilt","-d","rebuilt","rebuilt/Factory.java","rebuilt/Capture.java"]);
        assert.equal(jdk("java",["-cp","rebuilt","example.Capture"]),"13:21");
        mkdirSync(join(dir,"nested"));
        for(const [name,page] of Object.entries({Outer:outer,Holder:holder,Factory:deep,SafeBase:base,CallsOverride:calls})){
            writeFileSync(join(dir,"nested",name+".java"),page.source);
        }
        writeFileSync(join(dir,"nested","Check.java"),`package example;
public class Check {
    public static void main(String[] args) {
        Holder h = new Holder();
        h.value = 11;
        Holder.Observable o = h.make(2);
        h.value = 23;
        System.out.print(Outer.use(73)+":"+o.observed+":"+o.read()+":"+h.new Safe(7).read()+":"+
            Factory.Inner.Leaf.multiply(3).applyAsInt(7)+":"+Outer.label());
    }
}`);
        jdk("javac",["-proc:none","--release","17","-encoding","UTF-8","-cp","nested","-d","nested",
            ...["Outer","Holder","SafeBase","CallsOverride","Factory","Check"].map(n=>"nested/"+n+".java")]);
        assert.equal(jdk("java",["-cp","nested","example.Check"]),"73:11:23:30:21:é example.Outer$Inner");
        console.log("PASS cross-DEX source unit, ownership, cache isolation, javac and execution");
    } finally {
        child.stdin.end();
        assert.equal((await done)[0],0);
    }
} finally {
    rmSync(dir,{recursive:true,force:true});
}
