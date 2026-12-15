// Parse-only comparison, never compile, link or execute application classes.
// node native/real-source-check.mjs [native-cli] [samples per stratum]
import { spawnSync, execFileSync } from "node:child_process";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, writeFileSync, rmSync, mkdirSync } from "node:fs";
import { resolve, join, delimiter } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve("artifacts/alpha7-real");
const binary = resolve(process.argv[2] || join(root,"alpha6"));
const per = Number(process.argv[3] || 4);
assert(Number.isSafeInteger(per) && per > 0);
const nativeTimeout = Number(process.env.REAL_SOURCE_TIMEOUT_MS || 30000);
assert(Number.isSafeInteger(nativeTimeout) && nativeTimeout>0);
const apkDir = resolve("artifacts/device-corpus-20260921");
const apps = {
    "org.fdroid.fdroid":"985f5181d48bb6bafd54083a048b391271e0ab28385881cc41294fb01a222762",
    "com.termux":"e6265a57eb5ca363808488e3b01955958bed93bc0c8a0d281849b363b11027ec",
};
const peer = resolve("artifacts/aimard-asc-mcp");
const python = resolve(process.env.NATIVE_PEER_PYTHON || ".venv/bin/python");
const peerSite = process.env.NATIVE_PEER_SITE || resolve("artifacts/acceptance-0.2.9-ci-39924775017/wheel-env/lib/python3.13/site-packages");
const jdk = resolve(process.env.CATALOG_JDK || "/opt/tools/environment/jdk-17","bin");
const digest = data=>createHash("sha256").update(data).digest("hex");
const sha = path=>digest(readFileSync(path));
const run = (cmd,args,options={})=>execFileSync(cmd,args,{encoding:"utf8",...options}).trim();
const git=(...args)=>run("git",["-C",peer,...args]);
assert.equal(git("status","--porcelain","--","asc_mcp"),"");
const pyenv = { PATH:"", PYTHONPATH:[peer,peerSite].join(delimiter), PYTHONIOENCODING:"utf-8" };
const info = JSON.parse(run(python,["-B","-c",[
    "import asc_mcp,sys,json,importlib.metadata as m",
    "print(json.dumps(dict(file=asc_mcp.__file__,python=sys.version.split()[0],androguard=m.version('androguard'))))",
].join("\n")],{env:pyenv}));
assert.equal(resolve(info.file),join(peer,"asc_mcp/__init__.py"));

// Read only class_defs and declaration counts, independent of either renderer.
const inventory = [
    "import sys,zipfile,json,struct,hashlib,re,pathlib",
    "app,apk,folder=sys.argv[1:]",
    "prefix='L'+app.replace('.', '/')+'/'",
    "def word(pos): return struct.unpack_from('<I',data,pos)[0]",
    "def uleb(p):",
    "    n=0",
    "    for i in range(5):",
    "        b=data[p]; p+=1; n|=(b&127)<<(i*7)",
    "        if b<128: return n,p",
    "    raise ValueError('invalid DEX count')",
    "rows=[]",
    "with zipfile.ZipFile(apk) as z:",
    "  for source in z.infolist():",
    "    name=source.filename",
    "    if not re.fullmatch('classes[0-9]*[.]dex',name): continue",
    "    data=z.read(source); assert data.startswith(b'dex\\n')",
    "    target=pathlib.Path(folder)/name",
    "    with target.open('xb') as out: out.write(data)",
    "    strings,types,count,classes=word(60),word(68),word(96),word(100)",
    "    for i in range(count):",
    "        item=classes+32*i",
    "        str_id=word(types+4*word(item))",
    "        _,p=uleb(word(strings+4*str_id))",
    "        raw=data[p:data.index(0,p)]",
    "        if not raw.startswith(prefix.encode()): continue",
    "        desc=raw.decode('utf8')",
    "        pos=word(item+24); methods=0",
    "        if pos:",
    "            for k in range(4):",
    "                n,pos=uleb(pos)",
    "                if k>=2: methods+=n",
    "        rows.append([name,desc,methods])",
    "print(json.dumps(rows))",
].join("\n");

const renderPeer = [
    "import sys,contextlib,os",
    "with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink):",
    "    from asc_mcp.analysis.asc_handler import AscHandler",
    "    data=open(sys.argv[1],'rb').read()",
    "    text=AscHandler().getclass_with_metadata(data,sys.argv[2])[0]",
    "sys.stdout.buffer.write(text.encode('utf8'))",
].join("\n");

// Only this fixed helper is launched. Applications are passed as in-memory
// JavaFileObjects to JavacTask.parse(), with annotation processing disabled.
const helper = [
    "import java.util.*; import java.io.*; import java.net.URI;",
    "import java.nio.charset.StandardCharsets; import javax.tools.*;",
    "import com.sun.source.util.JavacTask;",
    "class ParseOnly {",
    "  public static void main(String[] args) throws Exception {",
    "    var compiler=ToolProvider.getSystemJavaCompiler();",
    "    var in=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.US_ASCII));",
    "    for(String line;(line=in.readLine())!=null;){",
    "      String source=new String(Base64.getDecoder().decode(line),StandardCharsets.UTF_8);",
    "      var file=new SimpleJavaFileObject(URI.create(\"string:///Input.java\"),JavaFileObject.Kind.SOURCE){",
    "        public CharSequence getCharContent(boolean ignore){return source;}",
    "      };",
    "      var errors=new DiagnosticCollector<JavaFileObject>();",
    "      try(var fm=compiler.getStandardFileManager(errors,Locale.ROOT,StandardCharsets.UTF_8)){",
    "        var task=(JavacTask)compiler.getTask(null,fm,errors,List.of(\"-proc:none\",\"--release\",\"17\"),null,List.of(file));",
    "        boolean declared=false;",
    "        for(var unit:task.parse()) for(var decl:unit.getTypeDecls())",
    "          declared|=decl instanceof com.sun.source.tree.ClassTree;",
    "        var result=new ArrayList<String>();",
    "        if(!declared) result.add(\"no_declaration:0:0\");",
    "        for(var d:errors.getDiagnostics()) if(d.getKind()==Diagnostic.Kind.ERROR)",
    "          result.add(d.getCode()+\":\"+d.getLineNumber()+\":\"+d.getColumnNumber());",
    "        System.out.println(result.isEmpty()?\"ok\":String.join(\",\",result));",
    "      }",
    "    }",
    "  }",
    "}",
].join("\n");

function shape(source,lineNumber) {
    const line = (source.split("\n")[Number(lineNumber)-1] ?? "").replace(/"(?:[^"\\]|\\.)*"/g, '""');
    for (const [name, pattern] of [
        ["hyphen_in_synthetic_name",/\$-|-\$|\$r8\$lambda\$[\w$]*-/],
        ["synthetic_modifier",/\b(synthetic|bridge)\b/],
        ["constructor_marker",/<(?:init|clinit)>/],
        ["goto_statement",/\bgoto\b/],
        ["anonymous_or_generated",/\$\d+|\$\$|-\$\$/],
        ["wildcard_or_generics",/[<>]/],
        ["array_syntax",/\[\]/],
        ["annotation",/^\s*@/],
        ["method_or_call",/\(/],
        ["assignment",/=/],
    ]) if(pattern.test(line)) return name;
    return "other";
}

function render(arm, row, path, cwd, dexHash) {
    const rust = arm==="native";
    const result=spawnSync(rust?binary:python,rust?[path,row.descriptor]:["-B","-c",renderPeer,path,row.descriptor],{
        cwd, env:rust?{PATH:"",DROIDASC_MCP_ALLOWED_ROOTS:cwd}:pyenv, encoding:"utf8",
        timeout:nativeTimeout,killSignal:"SIGKILL",maxBuffer:64*1024*1024,stdio:["ignore","pipe","ignore"],
    });
    if (result.status!==0) return {status:result.error?.code??result.signal??"renderer_error"};
    let text=result.stdout;
    if (rust) {
        const output=JSON.parse(text);
        assert.equal(output.class_name,row.descriptor);
        assert.equal(output.sha256,dexHash);
        assert.equal(output.next_offset,null);
        text=output.source;
        assert.equal(output.source_sha256,digest(text));
    }
    return text.trim()?{status:"rendered",bytes:Buffer.byteLength(text),sha256:digest(text),text}:{status:"empty"};
}

function summarize(rows,arm) {
    const parseable=rows.filter(r=>r[arm].status==="ok").length;
    const counts=keys=>Object.fromEntries([...new Set(keys)].map(k=>[k,keys.filter(v=>v===k).length]));
    return {n:rows.length,parseable,ratio:parseable/rows.length,statuses:counts(rows.map(r=>r[arm].status)),
        firstError:counts(rows.flatMap(r=>r[arm].first?[r[arm].first.code]:[])),
        firstLineShape:counts(rows.flatMap(r=>r[arm].first?[r[arm].first.shape]:[]))};
}

mkdirSync(root,{recursive:true});
const out=mkdtempSync(join(root,"syntax-"));
const receipt={binary:sha(binary),peer:git("rev-parse","HEAD"),peerRuntime:info,
    parser:run(join(jdk,"javac"),["-version"]),script:sha(fileURLToPath(import.meta.url)),
    scope:"parse only (-proc:none --release 17); requires a type declaration and zero ERROR diagnostics, includes render failures in denominator; no compilation, type analysis, runtime or semantic claim",
    eligibility:"app package prefix only; exclude zero declared methods, R, R$... and BuildConfig; nested is a '$' name heuristic, not ownership or nesting proof",
    order:"SHA256(full DEX class descriptor) ascending, per namespace, nested/top-level and method count 1..4 vs >=5",
    perStratum:per,timeoutMs:nativeTimeout,apps:{}};
writeFileSync(join(out,"ParseOnly.java"),helper);
for (const [app,hash] of Object.entries(apps)) {
    const apk=join(apkDir,app+".apk");
    assert.equal(sha(apk),hash);
    const dir=mkdtempSync(join(out,"inputs-"));
    try {
        const entries=JSON.parse(run(python,["-B","-c",inventory,app,apk,dir],{env:pyenv,maxBuffer:64*1024*1024}));
        assert.equal(new Set(entries.map(r=>r[1])).size,entries.length);
        const groups=new Map(),dex={};
        for(const [entry,descriptor,methods] of entries) {
            if(!methods || /\/(?:R(?:\$[^;]+)?|BuildConfig);$/.test(descriptor))continue;
            const key=(descriptor.includes("$")?"nested":"outer")+(methods>4?"_large":"_small");
            if(!groups.has(key))groups.set(key,[]);
            groups.get(key).push({entry,descriptor,methods,group:key,rank:digest(descriptor)});
        }
        const rows=[...groups.values()].flatMap(g=>g.sort((a,b)=>a.rank.localeCompare(b.rank)).slice(0,per));
        assert(rows.length);
        const work=[];
        for (const row of rows) {
            const path=join(dir,row.entry);
            dex[row.entry]??=sha(path);
            for (const arm of ["native","peer"]) {
                row[arm]=render(arm,row,path,dir,dex[row.entry]);
                if(row[arm].status==="rendered")work.push(row[arm]);
            }
        }
        assert(work.length);
        const input=work.map(r=>Buffer.from(r.text).toString("base64")).join("\n")+"\n";
        const parsed=run(join(jdk,"java"),["-Xmx512m",join(out,"ParseOnly.java")],
            {cwd:dir,env:{PATH:""},input,maxBuffer:64*1024*1024,timeout:nativeTimeout}).split(/\r?\n/);
        assert.equal(parsed.length,work.length);
        for (const [i,item] of work.entries()) {
            item.status=parsed[i]==="ok"?"ok":"syntax_error";
            if(item.status!=="ok"){
                const [code,line,column]=parsed[i].split(",")[0].split(":");
                item.first={code,line:Number(line),column:Number(column),shape:shape(item.text,line)};
            }
            delete item.text;
        }
        const summary={native:summarize(rows,"native"),peer:summarize(rows,"peer")};
        receipt.apps[app]={apk_sha256:hash,dex,namespaceEntries:entries.length,
            eligible:Object.fromEntries([...groups].map(([k,v])=>[k,v.length])),rows,summary};
        assert.equal(sha(apk),hash);
        console.log(app,JSON.stringify(summary));
    }finally{rmSync(dir,{recursive:true,force:true});}
}
assert.equal(sha(binary),receipt.binary);
assert.equal(git("rev-parse","HEAD"),receipt.peer);
const all = Object.values(receipt.apps).flatMap(a=>a.rows);
const paired = {both:0,nativeOnly:0,peerOnly:0,neither:0};
for(const {native,peer} of all) {
    if(native.status==="ok") paired[peer.status==="ok"?"both":"nativeOnly"]++;
    else paired[peer.status==="ok"?"peerOnly":"neither"]++;
}
receipt.overall = {native:summarize(all,"native"),peer:summarize(all,"peer"),paired};
console.log("overall",JSON.stringify(receipt.overall));
writeFileSync(join(out,"summary.json"),JSON.stringify(receipt,null,2)+"\n");
console.log(out);
