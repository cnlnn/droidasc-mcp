// Use one fixture compiler so every JVM sees the same class-file targets.
import { spawnSync } from "node:child_process";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const smoke = fileURLToPath(new URL("./jvm_source_smoke.mjs", import.meta.url));
const binary = process.argv[2] || "native/target/release/droidasc-native" + (process.platform === "win32" ? ".exe" : "");
const home = version => process.env["JAVA_HOME_" + version + "_X64"];
const fixture = home(17);
if (!fixture) throw new Error("Set JAVA_HOME_17_X64 for the fixture compiler");

for (const version of [8, 11, 17, 21, 25]) {
    const jdk = home(version);
    if (!jdk) throw new Error("Missing JAVA_HOME_" + version + "_X64");
    const java = join(jdk, "bin", process.platform === "win32" ? "java.exe" : "java");
    const probe = spawnSync(java, ["-version"], { encoding: "utf8" });
    const actual = /version "(?:1\.)?(\d+)/.exec(probe.stderr)?.[1];
    if (probe.status || Number(actual) !== version) throw new Error("Unexpected Java runtime at " + java);
    const env = { ...process.env, FIXTURE_JDK: fixture, JAVA_HOME: jdk };
    delete env.DROIDASC_MCP_CFR_JAR;
    delete env.DROIDASC_MCP_VINEFLOWER_JAR;
    if (version < 17) env.DROIDASC_MCP_CFR_JAR = resolve("artifacts/cfr-0.152.jar");
    else env.DROIDASC_MCP_VINEFLOWER_JAR = resolve("artifacts/vineflower-1.12.0.jar");
    console.log("Testing", probe.stderr.split("\n")[0]);
    const run = spawnSync(process.execPath, [smoke, binary, jdk], { env, stdio: "inherit" });
    if (run.status !== 0) process.exitCode = 1;
}
