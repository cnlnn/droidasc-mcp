// A separate controlled fixture: two callers, same DEX type, genuine second page.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { digest } from "./catalog-cases.mjs";

export const typeSource = [
    "package fixture;",
    "final class Target {}",
    "public class TwoCreators {",
    "    public static Target first() { return new Target(); }",
    "    public static Target second() { return new Target(); }",
    "}",
    "",
].join("\n");

export function buildTypeFixture(output) {
    const jdk = process.env.CATALOG_JDK ?? process.env.JAVA_HOME ?? "/opt/tools/environment/jdk-17";
    const d8 = resolve(process.env.CATALOG_D8_JAR ?? join(process.env.NATIVE_ANDROID_TOOLS ?? "/opt/tools/environment/Android/Sdk/build-tools/36.1.0","lib","d8.jar"));
    const jdkTool = name => resolve(jdk,"bin",name+(process.platform==="win32"?".exe":""));
    const dir = resolve(output,"type-pagination");
    mkdirSync(dir);
    writeFileSync(join(dir,"TwoCreators.java"),typeSource,{flag:"wx"});
    const run = (tool,args) => execFileSync(jdkTool(tool),args,{cwd:dir,encoding:"utf8"}).trim();
    const compile = ["--release","8","-g:none","-d",".","TwoCreators.java"];
    const dex = ["--min-api","21","--output",".","fixture/Target.class","fixture/TwoCreators.class"];
    run("javac",compile);
    const main=["-cp",d8,"com.android.tools.r8.D8"];
    run("java",[...main,...dex]);
    const path = join(dir,"classes.dex");
    return {path,sha256:digest(readFileSync(path)),sourceSha256:digest(typeSource),compile,dex,
        javac:run("javac",["-version"]),d8Sha256:digest(readFileSync(d8)),
        d8Version:run("java",[...main,"--version"])};
}

export async function exerciseTypeFixture(api,fixture) {
    const {path,sha256} = fixture;
    const start=api.log.length;
    const opened=await api.call("load_artifact",{path});
    assert.equal(opened.sha256,sha256);
    const q={analysis_id:opened.analysis_id};
    const descriptor="Lfixture/Target;";
    const query="apk_find_type_instructions";
    const params={...q,type_name:descriptor};
    const hits=await api.page(query,params,api.native?"items":"hits");
    const sites=api.native?hits.map(r=>[r.caller,r.opcode,r.instruction_offset]):
        hits.flatMap(h=>h.evidence.map(e=>[h.method_class+"->"+h.method_name+h.method_descriptor,e.opcode,e.offset/2]));
    sites.sort();
    assert.deepEqual(sites,["first","second"].map(n=>["Lfixture/TwoCreators;->"+n+"()Lfixture/Target;","new-instance",0]));
    if(api.native){
        const legacy=await api.call(query,{...params,offset:1,limit:1});
        assert.deepEqual(legacy.items,hits.slice(1));
        assert.equal(legacy.next_offset,null);
        assert.equal(legacy.next_cursor,null);
    }
    assert((await api.call("close_artifact",q)).closed);
    const log=api.log.slice(start);
    assert.equal(log.filter(e=>e.name===query).length,api.native?3:2);
    assert(log[1].page.next_cursor);
    assert.equal(log[2].selectors.cursor,log[1].page.next_cursor);
    return {sha256,sites,calls:log.map(e=>e.id)};
}
