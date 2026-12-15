import {execFileSync} from "node:child_process";
import {join,resolve} from "node:path";
import {mkdtempSync,rmSync,statSync} from "node:fs";
import {tmpdir} from "node:os";
import assert from "node:assert/strict";

const [fixture,...corpus]=process.argv.slice(2);
assert(fixture,"usage: node native/check.mjs FIXTURE_APK [CORPUS_APK...]");
const run=(cmd,...args)=>execFileSync(cmd,args,{stdio:"inherit"});
const bin=resolve("native/target/release/droidasc-native"+(process.platform==="win32"?".exe":""));
const cargo=["--locked","--release","--manifest-path","native/Cargo.toml"];
const tmp=mkdtempSync(join(tmpdir(),"droidasc-test-dex-"));
try {
    const jar=process.env.JAVA_HOME
        ?join(process.env.JAVA_HOME,"bin",process.platform==="win32"?"jar.exe":"jar"):"jar";
    execFileSync(jar,["xf",resolve(fixture),"classes.dex"],{cwd:tmp,stdio:"inherit"});
    const dex=join(tmp,"classes.dex");
    assert(statSync(dex).size>0);
    execFileSync("cargo",["test",...cargo,"-p","radguard","--lib"],{
        stdio:"inherit",env:{...process.env,DROIDASC_TEST_DEX:dex}
    });
} finally {
    rmSync(tmp,{recursive:true,force:true});
}
run("cargo","test",...cargo);
run("cargo","build",...cargo);
if(process.env.NATIVE_ASM_CP && process.env.JAVA_HOME) run(process.execPath,"native/relink-smoke.mjs");
if(process.env.JAVA_HOME && process.env.DROIDASC_MCP_SMALI_HOME){
    run(process.execPath,"native/outline-smoke.mjs",bin);
    run(process.execPath,"native/lambda-smoke.mjs",bin);
    run(process.execPath,"native/bridge-smoke.mjs",bin);
    run(process.execPath,"native/marker-smoke.mjs",bin);
    run(process.execPath,"native/contracts-smoke.mjs",bin);
    run(process.execPath,"native/holder-smoke.mjs",bin);
}
if(process.env.NATIVE_ANDROID_TOOLS) {
    run(process.execPath,"native/compat-smoke.mjs",bin,fixture);
    run(process.execPath,"native/roundtrip.mjs",bin,fixture);
    run(process.execPath,"native/flow-smoke.mjs",bin);
    run(process.execPath,"native/source-unit-smoke.mjs",bin);
    run(process.execPath,"native/enum-smoke.mjs",bin);
    run(process.execPath,"native/inline-smoke.mjs",bin);
    if(process.env.KOTLIN_HOME) run(process.execPath,"native/kotlin-smoke.mjs",bin);
}
run(process.execPath,"native/smoke.mjs",bin,fixture);
run(process.execPath,"native/acceptance.mjs",bin,fixture,...corpus);
run(process.execPath,"native/http_smoke.mjs",bin,fixture);
if(process.platform==="linux") run(process.execPath,"native/worker_smoke.mjs",bin,fixture);
run(process.execPath,"native/references_smoke.mjs",bin,fixture);
execFileSync(process.execPath,["native/references_smoke.mjs",bin,fixture],{
    stdio:"inherit",env:{...process.env,DROIDASC_MCP_MAX_DEX_SESSION_BYTES:String(statSync(fixture).size)}
});
run(process.execPath,"native/instructions_smoke.mjs",bin,fixture);
run(process.execPath,"native/graph_smoke.mjs",bin,fixture);
if(process.env.DROIDASC_MCP_VINEFLOWER_JAR || process.env.DROIDASC_MCP_CFR_JAR) run(process.execPath,"native/jvm_source_smoke.mjs",bin);
run(process.execPath,"native/jvm_smoke.mjs",bin);
run(process.execPath,"native/jvm_graph_smoke.mjs",bin);
run(process.execPath,"--test","native/benchmark/catalog.test.mjs","native/benchmark/list-classes.test.mjs","native/export-sources.test.mjs");
if(process.env.DEX041_FIXTURES){
    run(process.execPath,"native/dex041_smoke.mjs",bin,process.env.DEX041_FIXTURES);
}else{
    console.log("DEX 041 external fixtures not configured; Rust header tests only");
}
