// Windows temporary files and the network stack need host directories even
// when no command on PATH is available. Do not inherit SDK or MCP settings.
export function fixtureEnv(roots, extra = {}) {
    const env = { PATH: "", DROIDASC_MCP_ALLOWED_ROOTS: roots, ...extra };
    for (const key of ["SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR"]) {
        if (process.env[key]) env[key] = process.env[key];
    }
    return env;
}
