// Offline only: parse generated declarations and index DEX member operands.
// No DEX class loading, no javac analysis, generation or annotation processing.
import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.iface.reference.*;
import com.sun.source.tree.*;
import com.sun.source.util.*;
import java.io.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.tools.*;

class DexDiagnosis {
    static String encode(String s) {
        return Base64.getEncoder().encodeToString(s.getBytes(StandardCharsets.UTF_8));
    }
    static String decode(String s) {
        return new String(Base64.getDecoder().decode(s),StandardCharsets.UTF_8);
    }
    static String signature(Reference ref) {
        if (ref instanceof MethodReference m)
            return m.getDefiningClass()+"->"+m.getName()+"("+String.join("",m.getParameterTypes())+")"+m.getReturnType();
        if (ref instanceof FieldReference f)
            return f.getDefiningClass()+"->"+f.getName()+":"+f.getType();
        return null;
    }
    public static void main(String[] args) throws Exception {
        var dex = DexFileFactory.loadDexContainer(new File(args[0]),Opcodes.getDefault());
        Map<String,ClassDef> classes = new HashMap<>();
        Map<String,String> entries = new HashMap<>();
        for (var entry : dex.getDexEntryNames()) {
            if (!entry.matches("classes[0-9]*\\.dex")) continue;
            for (var c : dex.getEntry(entry).getDexFile().getClasses()) {
                if (classes.put(c.getType(),c)!=null) throw new IOException("ambiguous class");
                entries.put(c.getType(),entry);
            }
        }
        var compiler=ToolProvider.getSystemJavaCompiler();
        var in=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.US_ASCII));
        Set<String> needed = new HashSet<>();
        try (var manager=compiler.getStandardFileManager(null,Locale.ROOT,StandardCharsets.UTF_8)) {
            for (String line; (line=in.readLine())!=null;) {
                var fields=line.split("\t");
                var type=decode(fields[0]);
                var text=decode(fields[1]);
                var owner=Objects.requireNonNull(classes.get(type));
                System.out.println("class\t"+fields[0]+"\t"+entries.get(type));
                var source=new SimpleJavaFileObject(URI.create("string:///Input.java"),JavaFileObject.Kind.SOURCE){
                    public CharSequence getCharContent(boolean ignore) {return text;}
                };
                var errors=new DiagnosticCollector<JavaFileObject>();
                var task=(JavacTask)compiler.getTask(null,manager,errors,List.of("-proc:none","--release","17"),null,List.of(source));
                var positions=Trees.instance(task).getSourcePositions();
                for(var unit:task.parse()) for(var top:unit.getTypeDecls()) {
                    if (!(top instanceof ClassTree c)) continue;
                    for(var member:c.getMembers()) {
                        if (!(member instanceof MethodTree || member instanceof BlockTree b && b.isStatic())) continue;
                        long start=positions.getStartPosition(unit,member), end=positions.getEndPosition(unit,member);
                        if(start>=0 && end>start)System.out.println("range\t"+start+"\t"+end);
                    }
                }
                for(var method:owner.getMethods()) {
                    System.out.println("method\t"+encode(signature(method))+"\t"+method.getAccessFlags());
                    var body=method.getImplementation();
                    if (body==null) continue;
                    int offset=0;
                    for(var insn:body.getInstructions()){
                        if (insn instanceof ReferenceInstruction ref) {
                            var target=signature(ref.getReference());
                            if (target!=null) {
                                needed.add(target);
                                System.out.println("site\t"+offset+"\t"+insn.getOpcode().name+"\t"+encode(target));
                            }
                        }
                        offset+=insn.getCodeUnits();
                    }
                }
            }
        }
        // A renderer link can lack synthetic flags for a different class.
        // Resolve only literal DEX owners, never infer an inherited declaration.
        Set<String> owners=new TreeSet<>();
        for(var member:needed)owners.add(member.substring(0,member.indexOf("->")));
        for(var type:owners){
            var owner=classes.get(type);
            if(owner==null)continue;
            for(var m:owner.getMethods())if(needed.contains(signature(m)))
                System.out.println("flags\t"+encode(signature(m))+"\t"+m.getAccessFlags());
            for(var f:owner.getFields())if(needed.contains(signature(f)))
                System.out.println("flags\t"+encode(signature(f))+"\t"+f.getAccessFlags());
        }
    }
}
