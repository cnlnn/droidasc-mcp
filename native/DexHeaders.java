// Test-only class path: preserve signatures, never copy or synthesize method bodies.
import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.value.*;
import org.objectweb.asm.ClassWriter;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;

class DexHeaders {
    static String name(String type) {
        if (type == null) return null;
        if (!type.startsWith("L") || !type.endsWith(";") || type.contains("..")
                || type.contains("\\") || type.startsWith("L/")) throw new IllegalArgumentException(type);
        return type.substring(1,type.length()-1);
    }

    static List<? extends EncodedValue> annotation(Annotatable item, String type) {
        for (Annotation a : item.getAnnotations()) {
            if (!a.getType().equals("Ldalvik/annotation/"+type+";")) continue;
            for (AnnotationElement e : a.getElements())
                if (e.getName().equals("value")) return ((ArrayEncodedValue)e.getValue()).getValue();
        }
        return List.of();
    }

    static String signature(Annotatable item) {
        var text = new StringBuilder();
        for (var value : annotation(item,"Signature"))
            text.append(((StringEncodedValue)value).getValue());
        return text.length()==0 ? null : text.toString();
    }

    static byte[] header(ClassDef c, boolean exposeHelpers) {
        var writer = new ClassWriter(0);
        writer.visit(52, c.getAccessFlags() & 0xffff, name(c.getType()), signature(c),
            name(c.getSuperclass()), c.getInterfaces().stream().map(DexHeaders::name).toArray(String[]::new));
        for (Field f : c.getFields())
            writer.visitField(f.getAccessFlags() & 0xffff, f.getName(), f.getType(), signature(f), null).visitEnd();
        for (Method m : c.getMethods()) {
            if (m.getName().equals("<clinit>")) continue;
            String proto = "(" + String.join("",m.getParameterTypes()) + ")" + m.getReturnType();
            String[] exceptions = annotation(m,"Throws").stream()
                .map(v -> name(((TypeEncodedValue)v).getValue())).toArray(String[]::new);
            int access=m.getAccessFlags() & 0xffff;
            // Diagnostic only. Do not change visibility or surface covariant bridges.
            if (exposeHelpers && (access & 0x40)==0) access &= ~0x1000;
            writer.visitMethod(access,m.getName(),proto,signature(m),exceptions).visitEnd();
        }
        writer.visitEnd();
        return writer.toByteArray();
    }

    // Separate evidence for the optional Java projection. Do not change the
    // header JAR, or infer a missing handler from a failed Java compilation.
    static void suspendEvidence(ClassDef owner, Path path) throws IOException {
        List<String> evidence = new ArrayList<>();
        for (Method m : owner.getMethods()) {
            var params = m.getParameterTypes();
            if (params.isEmpty() || !m.getReturnType().equals("Ljava/lang/Object;")
                || !params.get(params.size()-1).toString().equals("Lkotlin/coroutines/Continuation;")
                || !annotation(m,"Throws").isEmpty()) continue;
            var code = m.getImplementation();
            if (code == null || !code.getTryBlocks().isEmpty()) continue;
            String key = owner.getType()+"->"+m.getName()+"("+String.join("",params)+")"+m.getReturnType();
            if (!key.contains("\n") && !key.contains("\r")) evidence.add(key);
        }
        Files.write(path,evidence,StandardOpenOption.CREATE_NEW);
    }

    public static void main(String[] args) throws Exception {
        int count=0;
        try (var zip = new ZipOutputStream(new BufferedOutputStream(new FileOutputStream(args[0])))) {
            var container = DexFileFactory.loadDexContainer(new File(args[1]),Opcodes.getDefault());
            for(String entry : container.getDexEntryNames()) {
                if (!entry.matches("classes[0-9]*\\.dex")) continue;
                var dex = container.getEntry(entry).getDexFile();
                for(ClassDef c : dex.getClasses()) {
                    if(args.length==5 && args[2].equals("--suspend-evidence") && args[3].equals(c.getType()))
                        suspendEvidence(c, Path.of(args[4]));
                    var file = new ZipEntry(name(c.getType())+".class");
                    file.setTime(0);
                    zip.putNextEntry(file);
                    zip.write(header(c,args.length==3 && args[2].equals("--expose-helpers")));
                    zip.closeEntry();
                    count++;
                }
            }
        }
        System.out.println(count);
    }
}
