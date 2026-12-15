// Only operate on the compiled repository fixture. Never invoke discovery-only tools.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

export const digest = bytes => createHash("sha256").update(bytes).digest("hex");
const owner = "Lorg/example/droidascfixture/MethodCases;";
const probe = "Lorg/example/droidascfixture/Probe;";
const method = {class_name: probe, method_name: "marker", descriptor: "()Ljava/lang/String;"};
const full = probe + "->marker" + method.descriptor;
const unique = {class_name:probe,method_name:"marker"};
const overloads=["(I)Ljava/lang/String;","(Ljava/lang/String;)Ljava/lang/String;"].map(descriptor=>
    ({class_name:owner,method_name:"choose",descriptor}));
const selected = {class_name: owner};
const sort = rows => rows.sort((a,b) => JSON.stringify(a).localeCompare(JSON.stringify(b), "en"));
const names = rows => sort(rows.map(row => [row.kind, row.name, row.exported]));
export const skip = "apk_scan_secrets";
export const references = ["apk_find_method_references","apk_find_field_references","apk_find_type_instructions","apk_find_string_references"];

// Source is a reconstruction, not a byte-identical output contract.
export function sourceProjection(source) {
    const markers = ["INTEGER_OVERLOAD", "STRING_OVERLOAD", "UNICODE_METHOD", "GENERIC_VALUE"];
    assert(markers.every(v => source.includes(v)));
    return { markers: markers.length, array_rendered: /return new int\[\]\s*\{\s*7\s*\};/.test(source) };
}

export async function exercise(api, name, q, right) {
    const { native, call, page } = api;
    const schema = api.catalogs.tools.find(tool=>tool.name===name)?.inputSchema.properties;
    const run = (args = {}) => call(name, { ...q, ...args });
    const rows = (args, key) => page(name, { ...q, ...args }, native ? "items" : key);
    switch (name) {
        case "server_status": {
            const s = await call(name, {});
            if (native) api.catalogs.productVersion = s.version;
            return s.open_count ?? s.open_analyses;
        }
        case "apk_get_summary": {
            const s = await run();
            return [s.sha256, s.size_bytes ?? s.size, s.entry_count, s.dex_count ?? s.dex_files.length];
        }
        case "apk_get_manifest": {
            const m = await run(schema.include_xml ? {include_xml: true} : {});
            if (schema.include_xml) {
                assert(m.xml.includes("<manifest") && m.xml.includes(m.package_name) && m.xml.includes("MainActivity"));
                const plain = await run({include_xml:false});
                assert(!plain.xml);
                assert.deepEqual(names(m.components),names(plain.components));
            }
            return [m.package_name, names(m.components)];
        }
        case "apk_list_classes": {
            const prefix = "Lorg/example/droidascfixture/";
            const all = await rows({prefix}, "classes");
            const matches = sort(all.map(row => native ? row.class_name : row));
            assert(matches.includes(owner));
            if (schema.query) {
                const filtered = await rows({prefix,query:"mEtHoDCaSeS"}, "classes");
                assert.deepEqual(filtered.map(row=>native?row.class_name:row),[owner]);
                assert.deepEqual(await rows({prefix,query:"not-present"}, "classes"), []);
            }
            return matches;
        }
        case "apk_get_class_outline": {
            const c = await run(selected);
            return [c.class_name, c.dex_entry ?? c.dex_name, c.superclass, sort(c.interfaces),
                sort(c.methods.map(m => m.method_descriptor ?? owner+"->"+m.name+m.descriptor))];
        }
        case "apk_get_class_source": {
            const c = await run(selected);
            assert(!c.next_offset);
            assert(c.member_references.length > 0);
            return sourceProjection(c.source);
        }
        case "apk_find_method_references":
        case "apk_find_field_references":
        case "apk_find_type_instructions": {
            const [kind,args] = {
                apk_find_method_references:["method",
                    {class_name:"Ljava/lang/Object;",method_name:"<init>",descriptor:"()V",exact_name:true,fuzzy_class:false}],
                apk_find_field_references:["field",{class_name:probe,field_name:"visits",field_type:"I",exact_name:true,fuzzy_class:false}],
                apk_find_type_instructions:["type",{type_name:probe}],
            }[name];
            const sites = async selected => {
                const hits=await rows(selected,"hits");
                return sort(native ? hits.map(r=>[r.dex_entry,r.caller,r.instruction_offset,r.opcode]) :
                    hits.flatMap(h=>h.evidence.map(site=>
                        [h.dex_name,h.method_class+"->"+h.method_name+h.method_descriptor,site.offset/2,site.opcode])));
            };
            const primary = await sites(args);
            assert(primary.length > 0);
            if (kind==="type") {
                assert.deepEqual(await sites({type_name:"org.example.droidascfixture.Probe"}),primary);
                assert.deepEqual(await sites({type_name:"Lorg/example/droidascfixture/NoSuchType;"}),[]);
                return primary;
            }
            const results={primary};
            const exact = kind==="method" ? method : {class_name:probe,field_name:"visits",field_type:"I"};
            const partial = kind==="method" ? {method_name:"arke"} : {field_name:"isit"};
            for (const fuzzy_class of [false,true]) for (const exact_name of [false,true]) {
                const selection = {...exact, fuzzy_class, exact_name, class_name:fuzzy_class?"fixture/Prob":probe,
                    ...(!exact_name?partial:{})};
                const sample = await sites(selection);
                assert.equal(sample.length,kind==="method"?1:3);
                results[(fuzzy_class?"fuzzy":"exact")+"_owner_"+(exact_name?"exact":"partial")+"_name"]=sample;
            }
            const fragments={...exact,...partial,class_name:"fixture/Prob"};
            assert.deepEqual(await sites({...fragments,fuzzy_class:false,exact_name:false}),[]);
            assert.deepEqual(await sites({...fragments,fuzzy_class:true,exact_name:true}),[]);
            return results;
        }
        case "apk_find_string_references": {
            const hits = await rows({value:"OVERLOAD"}, "hits");
            assert.deepEqual(await rows({value:"ABSENT_FIXTURE_LITERAL"},"hits"),[]);
            const sites = native ? hits.map(r => [r.dex_entry,r.method_descriptor,r.instruction_offset,r.opcode,r.value]) :
                hits.flatMap(h => h.evidence.map(e => [h.dex_name,h.method_class+"->"+h.method_name+h.method_descriptor,
                    e.offset/2,e.opcode,e.target_value]));
            assert.deepEqual(sort(sites.map(s=>s[4])),["INTEGER_OVERLOAD","STRING_OVERLOAD"]);
            return sort(sites);
        }
        case "apk_search_members": {
            const hits = await rows({query:"choose",kind:"method"}, "members");
            assert.equal(hits.length, 2);
            return sort(hits.map(m => [m.dex_entry ?? m.dex_name, m.class_name, m.name, m.descriptor]));
        }
        case "apk_search_strings": {
            const values = await rows({query:"OVERLOAD"}, "strings");
            assert.deepEqual(sort(values.map(r=>r.value)),["INTEGER_OVERLOAD","STRING_OVERLOAD"]);
            return sort(values.map(r => [r.dex_entry??r.dex_name,r.string_index??r.index,r.value]));
        }
        case "apk_get_string_constants": {
            const values = native ? await rows(selected,"items") : (await run(selected)).constants;
            assert.equal(values.length,4);
            return sort(values.map(r => [native?r.method_descriptor:owner+"->"+r.method_name+r.method_descriptor,
                native?r.instruction_offset:r.offset/2,r.value]));
        }
        case "apk_search_method_bodies": {
            const hits=await rows({query:"return-object"}, "hits");
            assert(hits.length>0);
            return sort(hits.map(r=>[r.dex_entry??r.dex_name,native?r.method_descriptor:
                r.class_name+"->"+r.method_name+r.method_descriptor,r.instruction]));
        }
        case "apk_disassemble_method": {
            const disassemble=async args=>{
                const code=await run(args);
                assert(!code.next_offset);
                const insns=native?code.items:code.instructions;
                assert(insns.length>0);
                if(native) assert.equal(code.method_descriptor,args.method_descriptor??
                    args.class_name+"->"+args.method_name+(args.descriptor??method.descriptor));
                return insns.map(r => [native ? r.instruction_offset : r.offset/2, r.opcode]);
            };
            const main=await disassemble(method);
            assert.deepEqual(await disassemble(unique),main);
            if(native) assert.deepEqual(await disassemble({method_descriptor:full}),main);
            const signatures=[];
            for(const args of overloads) signatures.push(await disassemble(args));
            return {main,signatures};
        }
        case "apk_get_class_hierarchy": {
            const tree = await run(selected);
            if (!native) return sort([...tree.superclass_chain, ...tree.interfaces]);
            return sort(tree.items.filter(e => e.from === owner).map(e => e.to));
        }
        case "apk_get_call_graph": {
            const graph = await run({...method,depth:2});
            if (!native) return {returned: true};
            const inferred=await run({...unique,depth:2});
            assert(graph.callers.items.some(e => e.callee === full && e.caller.includes("->describe(")));
            for(const direction of ["callers","callees"]){
                const part=graph[direction];
                assert.equal(part.method_descriptor,full);
                assert.equal(part.direction,direction);
                assert.equal(part.depth,2);
                assert.deepEqual(inferred[direction].items,part.items);
                const previous=await run({method_descriptor:full,direction,depth:2});
                assert.deepEqual(part.items,previous.items);
                assert.equal(part.total,previous.total);
                assert.equal(part.next_offset,previous.next_offset);
            }
            const legacy=await run({method_descriptor:full,depth:2});
            assert.equal(legacy.direction,"callees");
            assert.deepEqual(legacy.items,graph.callees.items);
            for(const args of overloads){
                const selected=await run(args);
                for(const direction of ["callers","callees"])
                    assert.equal(selected[direction].method_descriptor,owner+"->choose"+args.descriptor);
            }
            return {callers:graph.callers.total,callees:graph.callees.total};
        }
        case "apk_list_entries": {
            if (!schema.kind) {
                const entries=await rows({}, "entries");
                return sort(entries.filter(e => e.path.endsWith(".dex")).map(e => [e.path,e.size_bytes ?? e.size]));
            }
            const byKind={};
            for(const kind of ["dex","asset","metadata","other","resource","native"]){
                const entries=await rows({kind},"entries");
                byKind[kind]=sort(entries.map(e=>[e.path,e.size_bytes??e.size]));
            }
            const all=await rows({},"entries");
            assert.deepEqual(sort(Object.values(byKind).flat()),sort(all.map(e=>[e.path,e.size_bytes??e.size])));
            return byKind;
        }
        case "apk_get_resource_content": {
            const result = await run({path:"resources.arsc",max_bytes:65536});
            assert(!result.next_byte_offset && !result.truncated);
            return digest(native ? Buffer.from(result.data_base64,"base64") : Buffer.from(result.content, result.encoding));
        }
        case "apk_list_native_libraries": {
            const list = await run();
            return sort((list.items ?? list.libraries).map(r => r.path));
        }
        case "apk_get_signing_info": {
            const info = await run();
            if (!native) return [info.v1,info.v2,info.v3,info.v31];
            assert.equal(info.verification_performed, false);
            return [info.meta_inf_files.some(s => /\.(RSA|DSA|EC)$/i.test(s)),
                ...["v2","v3","v3.1"].map(s => !!info.signing_block?.scheme_pairs.some(p => p.scheme === s))];
        }
        case "apk_diff": {
            const d = await call(name,{left_analysis_id:q.analysis_id,right_analysis_id:right.analysis_id});
            return [d.left_sha256,d.right_sha256, native ? d.total : d.added_classes.length+d.removed_classes.length];
        }
        default: throw Error("no fixture case");
    }
}

export async function resource(api, template, q) {
    const manifest = !template.uriTemplate.includes("{class_name}");
    const selectors = manifest ? [""] : ["org.example.droidascfixture.MethodCases",encodeURIComponent(owner)];
    const projections = [];
    for (const selector of selectors) {
        const uri = template.uriTemplate.replace("{analysis_id}",q.analysis_id).replace("{class_name}",selector);
        const {contents} = await api.rpc("resources/read",{uri});
        assert.equal(contents.length,1);
        const [row] = contents;
        assert.equal(row.mimeType,template.mimeType);
        if (manifest) {
            assert(row.text.includes("<manifest") && row.text.includes("org.example.droidascfixture"));
            assert(row.text.includes("MainActivity"));
            projections.push(row.mimeType);
        } else projections.push(sourceProjection(row.text));
    }
    return projections;
}

export async function prompt(api,template,q,right) {
    const values = {...q,...method,left_analysis_id:q.analysis_id,right_analysis_id:right.analysis_id};
    const args = Object.fromEntries(template.arguments.map(({name}) => [name,values[name]]));
    const reply = await api.rpc("prompts/get",{name:template.name,arguments:args});
    const message = reply.messages[0];
    assert.equal(message.role,"user");
    assert.equal(message.content.type,"text");
    assert(Object.values(args).every(value => message.content.text.includes(value)));
    return {role:message.role,type:message.content.type,arguments:Object.keys(args).sort()};
}
