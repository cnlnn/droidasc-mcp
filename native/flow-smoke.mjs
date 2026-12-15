// Controlled Java only: never execute client-supplied APKs or class files.
import assert from "node:assert/strict";
import {execFileSync,spawnSync} from "node:child_process";
import {mkdtempSync,mkdirSync,writeFileSync,readFileSync} from "node:fs";
import {join,resolve} from "node:path";
import {tmpdir} from "node:os";
import {createHash} from "node:crypto";
import {fixtureEnv} from "./fixture-env.mjs";

const cases={
    InterfaceJoin:`public static java.util.Set saved;
        public static void record(java.util.Set set){saved=set;}
        public static java.util.Set choose(int n, java.util.Set initial) {
            java.util.Set result=java.util.Collections.emptySet();
            if (result == initial) {
                result=new java.util.HashSet(java.util.Collections.singleton(n));
                record(result);
            }
            return result;
        }
        public static int apply(int n) {
            saved=null;
            java.util.Set result=choose(n,n%2==0?java.util.Collections.emptySet():null);
            return saved==result?result.size():-1;
        }`,
    StringSwitchJoin:`
        String tag = new String[]{"one","two","three","other","FB","Ea","OnE","Ea!"}[n & 7];
        switch (tag) {
            case "one": return n+1;
            case "two": return n*2;
            case "three": return n-3;
            case "FB": return n+4;
            case "Ea": return n+5;
            default: return -n;
        }`,
    ConditionalConstructor:`
        java.util.concurrent.atomic.AtomicBoolean flag=new java.util.concurrent.atomic.AtomicBoolean(
            Integer.toString(n).length()>1 && n%2==0);
        return flag.get()? 1 : 0;`,
    SharedDispatch:`
        int key=-1, code=-1;
        boolean alt=false;
        if (n==-2) code=12;
        else if (n==3) key=17;
        else if (n==9 || n==11) {code=n;alt=true;}
        else {
            switch(n){
                case 1: case 2: key=31;break;
                case 4: case 5: code=44;break;
                case 6: case 7: code=n;alt=true;break;
                default:
                    switch (n%5) {
                        case 0: key=11;break;
                        case 1: code=n;alt=true;break;
                        default: code=-3;
                    }
            }
        }
        if(key!=-1)return key+100;
        return alt ? -code : code;`,
    RetryLookup:`public static int primary;
    public static int backup;
    private static Class<?> owner() { return RetryLookup.class; }
    public static int apply(int n) {
        String name=n<0?"absent":"primary";
        String alternate=n==-1?"absent":"backup";
        primary=n;
        backup=n+7;
        int result=-99;
        try {
            java.lang.reflect.Field field;
            try { field=owner().getDeclaredField(name); }
            catch(NoSuchFieldException ignored) {
                field=owner().getDeclaredField(alternate);
            }
            field.setAccessible(true);
            result=field.getInt(null);
        } catch(NoSuchFieldException | IllegalAccessException | IllegalArgumentException failure) {
            result=failure.getClass().getName().length();
        }
        return result;
    }`,
    RetryLatch:`
        if (n < 0) Thread.currentThread().interrupt();
        while (Thread.currentThread().isInterrupted()) {
            try { Thread.sleep(0L); }
            catch (InterruptedException ignored) {}
        }
        return n;`,
    GuardedRead:`
        String input=Integer.toString(n);
        try {
            if (input.isEmpty() || input.startsWith("-")) input="0";
            java.io.StringReader reader = new java.io.StringReader(input);
            return reader.read();
        } catch (java.io.IOException failure) {
            return -2;
        }`,
    PartialParse:`
        String input = n<0 ? "bad:7" : (Integer.toString(n) + (n%2==0 ? ":bad" : ":2"));
        int a=0,b=-1;
        if (input!=null && !input.isEmpty()) {
            int pos=input.indexOf(':');
            if (pos>0) {
                try {
                    a=Integer.parseInt(input.substring(0,pos));
                    b=Integer.parseInt(input.substring(pos+1));
                } catch(NumberFormatException ignored) {}
            }
        }
        return a*10+b;`,
    SwitchLatch:`
        int result=n;
        if (n<0) return -1;
        switch(n%3) {
            case 0:
            case 1:
                int i=0;
                while(true) {
                    if(i>=3) break;
                    if(i!=1) {
                        try {
                            result+=Integer.parseInt(n==0 ? "invalid" : "2");
                        } catch(NumberFormatException ignored) {}
                    }
                    i++;
                }
                break;
            default:
                result=-9;
        }
        return result+2;`,
    ParsedLoop:`
        String[] parts = {"3","bad",Integer.toString(n),"9"};
        int result = 0;
        int i = 0;
        while (i < parts.length) {
            long parsed;
            try {
                parsed = Long.decode(parts[i]).longValue();
            } catch (NumberFormatException failure) {
                result -= 2;
                i++;
                continue;
            }
            result += (int)parsed;
            i++;
        }
        return result;`,
    ScanPrefix:`
        String text = n < 0 ? "x" : Integer.toString(n) + (n % 2 == 0 ? ";ok" : "");
        int index=0;
        String tail;
        while (true) {
            if (index >= text.length()) { tail=""; break; }
            char c=text.charAt(index);
            if (c==';') { tail=text.substring(index+1); break; }
            if (c<'0' || c>'9') return -8;
            index++;
        }
        return index + tail.length();`,
    ResourceHandler:`
        String input = n < 0 ? "bad" : Integer.toString(n);
        try (java.io.BufferedReader reader = new java.io.BufferedReader(
                new java.io.StringReader(input))) {
            return Integer.parseInt(reader.readLine()) + 1;
        } catch (Exception failure) {
            if (n == -2) return -33;
            return -31;
        }`,
    ProtectedLoop:`
        int sum=0;
        try {
            java.io.BufferedReader lines=new java.io.BufferedReader(
                new java.io.StringReader("x\\n12\\n\\n23\\n1\\n"));
            while(true) {
                String line=lines.readLine();
                if (line==null) break;
                if (line.length()!=2) continue;
                int x=Integer.parseInt(line);
                if (x<=n || x==0) continue;
                sum+=x;
            }
            lines.close();
        } catch(java.io.IOException ex) {
            sum=-1;
        }
        return sum;`,
    ProtectedLocal:`
        int parsed;
        try {
            parsed = Integer.parseInt(n < 0 ? "invalid" : Integer.toString(n));
        } catch (NumberFormatException ex) {
            return -7;
        }
        return parsed + 3;`,
    MemberType:`public static int apply(int n) {
        MemberType value = new MemberType();
        value.run(n);
        return value.current;
    }
    private int current;
    public Object run(Object key) {
        current = ((Integer) key).intValue();
        return key;
    }
    public Object getKey() { return current; }
    public Object getValue() { return current; }
    public Object setValue(Object value) { return run(value); }`,
    ReturnJoin:`public static Number make(int n) {
        Number result;
        if (n < 0) result = new Integer(n);
        else if (n == 0) result = new Long(1000L);
        else result = new Double(n + 0.25);
        return result;
    }`,
    DirectVoid:`public static int apply(int n) {
        DirectVoid x = new DirectVoid();
        if (n > 0) x.change(n);
        return x.value;
    }
    private int value;
    private void change(int n) {
        value = n + 1;
    }`,
    Nested:`
        int sum = 0;
        for (int i=0;i<n;i++) {
            int j = i;
            while (j > 0) {
                j--;
                if (j == 3) continue;
                if (j == 1) break;
                sum += j;
            }
            sum += j + 1;
        }
        return sum;`,
    Paths:`
        int score=0;
        for (int i=0;i<n;i++) {
            switch(i % 5) {
                case 0: case 1: score+=3; break;
                case 2: score-=2; break;
                default: score+=i;
            }
        }
        return score;`,
    SharedExit:`
        int result = n * 2;
        switch (n) {
            case 0: case 2: case 3: case 8: break;
            case 4: case 5: result += 11; break;
            case 6: result -= 9; break;
            default: result = -1;
        }
        return result;`,
    Guarded:`
        int value=0;
        try {
            for (int i=0;i<n;i++) {
                if (i==2) continue;
                if (i>8) break;
                value += i;
            }
        } finally {
            value += 11;
        }
        return value;`,
};
const binary=resolve(process.argv[2]);
const standalone=process.argv[3]==="--radguard";
const java=resolve(process.env.JAVA_HOME,"bin","java");
const javac=resolve(process.env.JAVA_HOME,"bin","javac");
const d8=resolve(process.env.NATIVE_ANDROID_TOOLS,"lib","d8.jar");
const root=mkdtempSync(join(resolve(process.env.FLOW_RECEIPTS || tmpdir()),"flow-"));
console.log("receipts:",root);
const dir=name=>{const d=join(root,name);mkdirSync(d);return d;};
const put=(path,text)=>{writeFileSync(path,text);return path;};
const digest=file=>createHash("sha256").update(readFileSync(file)).digest("hex");
const original=dir("original"),dexdir=dir("dex");
const compile=(output,files)=>spawnSync(javac,["-proc:none","--release","8","-g","-encoding","UTF-8","-classpath",output,"-d",output,...files],{timeout:30000,encoding:"utf8"});
const execute=(out,name)=>spawnSync(java,["-Xmx64m","-cp",out,"flow.Check"+name],{timeout:3000,encoding:"utf8"});
const inputs=[],drivers={};
for(const [name,body] of Object.entries(cases)){
    const methods=body.startsWith("public static")?body:"public static int apply(int n){ "+body+" }";
    const expr=name==="ReturnJoin"?'ReturnJoin.make(n).getClass().getName()+":"+ReturnJoin.make(n)':name+".apply(n)";
    const inheritance=name==="MemberType"?" implements java.util.Map.Entry":"";
    inputs.push(put(join(root,name+".java"),"package flow; public class "+name+inheritance+" { "+methods+" }"));
    drivers[name]=put(join(root,"Check"+name+".java"),"package flow; public class Check"+name+" {public static void main(String[] unused){for(int n=-3;n<=20;n++)System.out.println("+expr+");}}");
}
const base=compile(original,[...inputs,...Object.values(drivers)]);
assert.equal(base.status,0,base.stderr);
execFileSync(java,["-cp",d8,"com.android.tools.r8.D8","--min-api","26","--output",dexdir,
    ...Object.keys(cases).map(name=>join(original,"flow",name+".class"))],{timeout:30000});
const dex=join(dexdir,"classes.dex");
const receipt={binary_sha256:digest(binary),dex_sha256:digest(dex),
    entry:standalone?"radguard":"droidasc-native",
    d8_sha256:digest(d8),javac:execFileSync(javac,["-version"],{encoding:"utf8"}).trim(),
    cases:{}};
for(const name of Object.keys(cases)){
    const out=dir(name);
    const expected=execute(original,name);
    assert.equal(expected.status,0,expected.stderr);
    put(join(out,"expected.txt"),expected.stdout);
    const row=receipt.cases[name]={compiled:false,equal:false};
    const args=[dex,"Lflow/"+name+";"];
    if(standalone)args.unshift("decompile");
    const render=spawnSync(binary,args,{env:fixtureEnv(root),encoding:"utf8",timeout:10000});
    if(render.status!==0){row.failure=render.error?.message||render.stderr;continue;}
    const page=standalone?{source:render.stdout,next_offset:null}:JSON.parse(render.stdout);
    assert.equal(page.next_offset,null);
    const generated=put(join(out,name+".java"),page.source);
    const compiled=compile(out,[generated,drivers[name]]);
    put(join(out,"javac.txt"),compiled.stderr);
    row.compiled=compiled.status===0;
    if(!row.compiled)continue;
    const result=execute(out,name);
    put(join(out,"actual.txt"),result.stdout);
    row.equal=result.status===0 && expected.stdout===result.stdout;
    row.lines=result.stdout.trim().split("\n").length;
    if(result.status===0){
        const output=result.stdout.trimEnd().split("\n");
        const differences=expected.stdout.trimEnd().split("\n").flatMap((value,index)=>
            value===output[index]?[]:[{input:index-3,expected:value,actual:output[index]}]);
        row.mismatches=differences.length;
        if(differences.length)row.first_mismatch=differences[0];
    }
    if(!row.equal)row.failure=result.error?.message||result.stderr||"stdout differed";
}
put(join(root,"summary.json"),JSON.stringify(receipt,null,2)+"\n");
console.log(receipt);
assert(Object.values(receipt.cases).every(r=>r.equal));
