// Compile one verified physical or enclosing unit, never execute application code.
// node native/relink.mjs <APK> <DEX class descriptor> <new output directory> [--enclosing]
import {spawn, spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {
    closeSync, constants, copyFileSync, createReadStream, mkdirSync, openSync,
    realpathSync, statSync, unlinkSync, writeFileSync
} from "node:fs";
import {delimiter, dirname, join, resolve} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const exe = process.platform === "win32" ? ".exe" : "";
const env = process.env;
function required(key) {
    if (!env[key]) throw new Error("Set " + key);
    return env[key];
}

async function render(binary, apk, descriptor, source, log, enclosing) {
    // Keep an existing root policy intact (even relative roots). Otherwise
    // use the native server's default current-directory sandbox.
    const child = spawn(binary, [], {
        cwd: env.DROIDASC_MCP_ALLOWED_ROOTS === undefined ? dirname(apk) : process.cwd(),
        windowsHide: true, stdio: ["pipe", "pipe", log]
    });
    let failure;
    child.on("error", err => { failure = err; });
    child.stdin.on("error", err => { failure = err; });
    const closed = new Promise(done => child.once("close", done));
    const lines = createInterface({input: child.stdout, crlfDelay: Infinity})[Symbol.asyncIterator]();
    let id = 0;
    const send = msg => child.stdin.write(JSON.stringify({jsonrpc:"2.0", ...msg}) + "\n");
    async function rpc(method, params) {
        send({id: ++id, method, params});
        for (;;) {
            const line = await lines.next();
            if (line.done) throw failure ?? new Error("Native MCP closed before replying");
            const msg = JSON.parse(line.value);
            if (msg.id === undefined && msg.method) continue;
            if (msg.id !== id || msg.error) throw new Error(JSON.stringify(msg.error ?? "Unexpected MCP response"));
            return msg.result;
        }
    }
    async function call(name, args) {
        const r = await rpc("tools/call", {name, arguments:args});
        if (r.isError || !r.structuredContent) throw new Error(name + ": " + JSON.stringify(r.content));
        return r.structuredContent;
    }
    try {
        await rpc("initialize", {
            protocolVersion:"2025-06-18", capabilities:{}, clientInfo:{name:"relink",version:"1"}
        });
        send({method:"notifications/initialized"});
        const {analysis_id, sha256} = await call("load_artifact", {path:apk});
        const digest = createHash("sha256");
        let offset = 0, hash, total;
        const file = openSync(source, "wx", 0o600);
        try {
            for (;;) {
                const page = await call("apk_get_class_source", {
                    analysis_id, class_name:descriptor, include_enclosing:enclosing, offset, limit:16384
                });
                hash ??= page.source_sha256;
                total ??= page.total;
                if ((enclosing ? page.requested_class : page.class_name) !== descriptor || page.sha256 !== sha256 ||
                    page.source_sha256 !== hash || page.total !== total || page.offset !== offset ||
                    typeof page.source !== "string" || !Number.isSafeInteger(total)) {
                    throw new Error("Inconsistent enclosing source page");
                }
                writeFileSync(file, page.source, "utf8");
                digest.update(page.source);
                const end = offset + Array.from(page.source).length;
                if (page.next_offset === null && end === total) break;
                if (page.next_offset !== end || end <= offset || end >= total) {
                    throw new Error("Invalid Unicode source pagination");
                }
                offset = end;
            }
        } finally {
            closeSync(file);
        }
        if (digest.digest("hex") !== hash) throw new Error("Source digest mismatch");
        await call("close_artifact", {analysis_id});
        return sha256;
    } finally {
        child.stdin.end();
        await closed;
    }
}

let log, output;
try {
    const [apkPath, descriptor, destination, mode] = process.argv.slice(2);
    if (process.argv.length > 6 || (mode!==undefined && mode!=="--enclosing") || !apkPath || !/^L[^;]+;$/.test(descriptor) || !destination) {
        throw new Error("Usage: node native/relink.mjs <APK> <DEX class descriptor> <new-output-dir> [--enclosing]");
    }
    const apk = realpathSync(apkPath);
    if (!statSync(apk).isFile()) throw new Error("APK must be a regular file");
    const binary = resolve(env.NATIVE_BINARY || join(here,"target","release","droidasc-native" + exe));
    const java = resolve(required("JAVA_HOME"),"bin","java" + exe);
    const android = realpathSync(required("NATIVE_ANDROID_JAR"));
    // Original library declarations may retain Throws metadata stripped by R8.
    // Keep these off the launcher classpath and disable annotation processing.
    const libraries = env.NATIVE_RELINK_LIBS ? env.NATIVE_RELINK_LIBS.split(delimiter).map(item => {
        if (!item || !statSync(item).isFile()) throw new Error("Expected dependency JAR: " + item);
        return realpathSync(item);
    }) : [];
    const smali = resolve(required("DROIDASC_MCP_SMALI_HOME"),"lib","*");
    const cp = required("NATIVE_ASM_CP").split(delimiter).map(item => {
        if (!item) throw new Error("Empty NATIVE_ASM_CP component");
        return resolve(item);
    }).join(delimiter);
    const dir = resolve(destination);
    mkdirSync(dir, {mode:0o700});
    output = dir;
    log = openSync(join(dir,"diagnostics.log"), "wx", 0o600);
    const source = join(dir,"source.java");
    const headers = join(dir,"header.jar");
    const result = join(dir,"output.jar");
    const evidence = env.NATIVE_RELINK_SUSPEND === "1" ? join(dir,"suspend-methods.txt") : null;
    if (evidence && mode === "--enclosing") throw new Error("Suspend projection requires a physical class");
    const javaEnv = {...env};
    if (env.NATIVE_RELINK_THROWS) {
        javaEnv.NATIVE_RELINK_THROWS = env.NATIVE_RELINK_THROWS.split(delimiter).map(spec => {
            const boundary = spec.indexOf("=") + 1;
            const prefix = spec.slice(0, boundary);
            if (prefix && !/^[\w$]+(?:\.[\w$]+)*=$/.test(prefix)) throw new Error("Invalid relocation prefix");
            return prefix + realpathSync(spec.slice(boundary));
        }).join(delimiter);
    }
    for (const key of ["JAVA_TOOL_OPTIONS","JDK_JAVA_OPTIONS","_JAVA_OPTIONS","CLASSPATH"]) delete javaEnv[key];
    function helper(tool, classpath, args) {
        writeFileSync(log, "\n" + tool + "\n");
        const run = spawnSync(java, ["-cp",classpath,join(here,tool),...args], {
            cwd:dir, env:javaEnv, windowsHide:true, stdio:["ignore",log,log]
        });
        if (run.error) throw run.error;
        if (run.status !== 0) throw new Error(tool + " failed: " + (run.signal ?? run.status));
    }
    const expected = await render(binary, apk, descriptor, source, log, mode==="--enclosing");
    // Header generation must use the same bytes as the MCP snapshot.
    const snapshot = join(dir,"input.apk");
    copyFileSync(apk,snapshot,constants.COPYFILE_EXCL);
    try {
        const hash = createHash("sha256");
        for await (const block of createReadStream(snapshot)) hash.update(block);
        if (hash.digest("hex") !== expected) throw new Error("APK changed since load_artifact");
        helper("DexHeaders.java",[cp,smali].join(delimiter),[headers,snapshot,
            ...(evidence ? ["--suspend-evidence",descriptor,evidence] : [])]);
    } finally {
        unlinkSync(snapshot);
    }
    helper("Relink.java",cp,[headers,result,source,[android,...libraries].join(delimiter),
        ...(evidence ? [evidence] : [])]);
    if (!statSync(result).size) throw new Error("Empty compiler output");
    console.log(result);
} catch (error) {
    if (log !== undefined) writeFileSync(log, "\n" + error.message + "\n");
    console.error(error.message);
    if (output) console.error("Diagnostics:", join(output,"diagnostics.log"));
    process.exitCode = 1;
} finally {
    if (log !== undefined) closeSync(log);
}
