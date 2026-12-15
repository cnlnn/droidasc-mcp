// Explicit provisioning only. Neither server nor package builder invokes this.
import {createHash} from "node:crypto";
import {readFile,writeFile,mkdir} from "node:fs/promises";
import {resolve,dirname} from "node:path";

const cfr = process.argv[2] === "--cfr";
const url = "https://repo.maven.apache.org/maven2/" + (cfr
    ? "org/benf/cfr/0.152/cfr-0.152.jar"
    : "org/vineflower/vineflower/1.12.0/vineflower-1.12.0.jar");
const digest = cfr
    ? "f686e8f3ded377d7bc87d216a90e9e9512df4156e75b06c655a16648ae8765b2"
    : "1dfcfe974395734fa467ce620661c7623d05ba83670de0529b1fbd63ff548b9d";
const path=resolve(process.argv[cfr ? 3 : 2] || "artifacts/" + url.split("/").pop());
const check=data=>{
    if (createHash("sha256").update(data).digest("hex")!==digest)
        throw new Error("JVM backend SHA-256 mismatch; existing files are never overwritten");
};
try {
    check(await readFile(path));
} catch (err) {
    if(err.code!=="ENOENT")throw err;
    const response=await fetch(url,{redirect:"error"});
    if(!response.ok)throw new Error("Maven HTTP "+response.status);
    const data=Buffer.from(await response.arrayBuffer());
    check(data);
    await mkdir(dirname(path),{recursive:true});
    await writeFile(path,data,{flag:"wx"});
    check(await readFile(path));
}
console.log(path);
