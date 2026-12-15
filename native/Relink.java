// Compile Java emitted from DEX against a reversible source-name view.
// Never load input classes or run annotation processors.
import java.io.*;
import java.net.URI;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;
import javax.tools.*;
import com.sun.source.tree.*;
import com.sun.source.util.*;
import javax.lang.model.element.*;
import javax.lang.model.type.*;
import org.objectweb.asm.*;
import org.objectweb.asm.commons.ClassRemapper;
import org.objectweb.asm.commons.Remapper;

class Relink {
    static final int API=Opcodes.ASM9;
    // Same reserved names and dollar escaping as radguard::types::java_identifier.
    static final Set<String> RESERVED=Set.of(("abstract assert boolean break byte case catch char class const "+
        "continue default do double else enum extends final finally float for goto if implements import "+
        "instanceof int interface long native new package private protected public return short static "+
        "strictfp super switch synchronized this throw throws transient try void volatile while true false "+
        "null _ var record sealed permits yield").split(" "));
    static boolean plain(int c) {
        return c=='_' || Character.isAlphabetic(c) || (c>='0' && c<='9');
    }
    static String escape(String s) {
        if(!s.isEmpty() && !RESERVED.contains(s) && !s.startsWith("$dex$") &&
           !(s.charAt(0)>='0' && s.charAt(0)<='9') && s.codePoints().allMatch(c->c=='$'||plain(c))) return s;
        StringBuilder out=new StringBuilder("$dex$");
        s.codePoints().forEach(c->{
            if(plain(c)) out.appendCodePoint(c);
            else out.append('$').append(Integer.toHexString(c)).append('$');
        });
        return out.toString();
    }
    static class Names extends Remapper {
        final Map<String,String> classes=new HashMap<>(), members=new HashMap<>();
        final Names reverse;
        final boolean relocateUnnamed;
        Names(Names reverse){this(reverse,false);}
        Names(Names reverse,boolean relocateUnnamed){this.reverse=reverse;this.relocateUnnamed=relocateUnnamed;}
        static void register(Map<String,String> table,String alias,String original){
            String prior=table.putIfAbsent(alias,original);
            if(prior!=null && !prior.equals(original))throw new IllegalArgumentException("ambiguous alias: "+alias);
        }
        String member(String name){
            if(name.equals("<init>")||name.equals("<clinit>"))return name;
            if(reverse==null)return members.getOrDefault(name,name);
            String alias=members.computeIfAbsent(name,Relink::escape);
            if(!alias.equals(name))register(reverse.members,alias,name);
            return alias;
        }
        public String map(String name){
            if(reverse==null)return classes.getOrDefault(name,name);
            return classes.computeIfAbsent(name,k->{
                StringJoiner path=new StringJoiner("/");
                if(relocateUnnamed && !k.contains("/"))path.add("$dex$unnamed");
                for(String part:k.split("/",-1))path.add(escape(part));
                String alias=path.toString();
                if(!alias.equals(k))register(reverse.classes,alias,k);
                return alias;
            });
        }
        public String mapMethodName(String owner,String name,String desc){return member(name);}
        public String mapFieldName(String owner,String name,String desc){return member(name);}
    }
    static void entry(ZipOutputStream out,String name,byte[] bytes)throws IOException{
        if(name.contains("\\")||name.startsWith("/")||name.contains("..")||name.contains(":"))
            throw new IOException("invalid class name");
        ZipEntry e=new ZipEntry(name+".class");
        e.setTime(0);
        out.putNextEntry(e);
        out.write(bytes);
        out.closeEntry();
    }
    // Optional declaration-only overlay: never replace the DEX class or
    // introduce overloads from a different release of a dependency.
    record MethodKey(String owner,String name,String descriptor,boolean isStatic) {}
    static Map<MethodKey,String[]> throwsIndex() throws IOException {
        Map<MethodKey,String[]> index=new HashMap<>();
        String paths=System.getenv("NATIVE_RELINK_THROWS");
        if(paths==null || paths.isEmpty())return index;
        for(String spec:paths.split(File.pathSeparator,-1)){
            int split=spec.indexOf('=');
            String prefix=split<0?"":spec.substring(0,split).replace('.','/')+"/";
            try(ZipFile library=new ZipFile(spec.substring(split+1))){
                var entries=library.entries();
                while(entries.hasMoreElements()){
                    ZipEntry e=entries.nextElement();
                    if(!e.getName().endsWith(".class") || e.getName().startsWith("META-INF/"))continue;
                    ClassReader cr;
                    try(InputStream in=library.getInputStream(e)){cr=new ClassReader(in);}
                    cr.accept(new ClassVisitor(API){
                        public MethodVisitor visitMethod(int access,String name,String desc,String signature,String[] exceptions){
                            if(exceptions==null || exceptions.length==0)return null;
                            // Relocated exception names cannot be inferred safely.
                            if(!prefix.isEmpty() && !Arrays.stream(exceptions).allMatch(t->t.startsWith("java/")))return null;
                            var key=new MethodKey(prefix+cr.getClassName(),name,desc,(access&Opcodes.ACC_STATIC)!=0);
                            var prior=index.putIfAbsent(key,exceptions);
                            if(prior!=null && !Arrays.equals(prior,exceptions))
                                throw new IllegalArgumentException("conflicting exception declarations: "+key);
                            return null;
                        }
                    },ClassReader.SKIP_CODE|ClassReader.SKIP_DEBUG|ClassReader.SKIP_FRAMES);
                }
            }
        }
        return index;
    }
    static void project(Path input,Path view,Names names)throws IOException{
        var declarations=throwsIndex();
        try(ZipFile zip=new ZipFile(input.toFile());
            ZipOutputStream out=new ZipOutputStream(new BufferedOutputStream(Files.newOutputStream(view)))){
            var entries=zip.entries();
            while(entries.hasMoreElements()){
                ZipEntry e=entries.nextElement();
                if(!e.getName().endsWith(".class")||e.getName().startsWith("META-INF/"))continue;
                ClassReader cr;
                try(InputStream stream=zip.getInputStream(e)){cr=new ClassReader(stream);}
                ClassWriter cw=new ClassWriter(0);
                // javac hides synthetic declarations. Expose only the compiler
                // view; retain visibility, bridge flags and original prototypes.
                cr.accept(new ClassRemapper(cw,names){
                    public MethodVisitor visitMethod(int access,String name,String desc,String sig,String[] thrown){
                        if((thrown==null || thrown.length==0) && !declarations.isEmpty()){
                            var key=new MethodKey(cr.getClassName(),name,desc,(access&Opcodes.ACC_STATIC)!=0);
                            thrown=declarations.get(key);
                            if(thrown!=null)System.err.println("Recovered throws: "+key+" "+Arrays.toString(thrown));
                        }
                        // D8 nest accessors are static bridges, not covariant
                        // instance overrides. Keep the latter hidden.
                        if((access&Opcodes.ACC_BRIDGE)==0 || (access&Opcodes.ACC_STATIC)!=0)
                            access &= ~Opcodes.ACC_SYNTHETIC;
                        return super.visitMethod(access,name,desc,sig,thrown);
                    }
                    public FieldVisitor visitField(int access,String name,String desc,String sig,Object value){
                        return super.visitField(access&~Opcodes.ACC_SYNTHETIC,name,desc,sig,value);
                    }
                },ClassReader.SKIP_CODE|ClassReader.SKIP_DEBUG|ClassReader.SKIP_FRAMES);
                entry(out,names.map(cr.getClassName()),cw.toByteArray());
            }
        }
    }
    static class Source extends SimpleJavaFileObject {
        final String text;
        String simple;
        Source(String text){super(URI.create("string:///Source.java"),Kind.SOURCE);this.text=text;}
        public CharSequence getCharContent(boolean ignored){return text;}
        public boolean isNameCompatible(String name,Kind k){return k==Kind.SOURCE && name.equals(simple);}
    }
    static class Outputs extends ForwardingJavaFileManager<StandardJavaFileManager>{
        final List<ByteArrayOutputStream> classes=new ArrayList<>();
        Outputs(StandardJavaFileManager fm){super(fm);}
        public JavaFileObject getJavaFileForOutput(Location l,String name,JavaFileObject.Kind kind,FileObject sibling){
            if(kind!=JavaFileObject.Kind.CLASS)throw new IllegalArgumentException();
            var bytes=new ByteArrayOutputStream();
            classes.add(bytes);
            return new SimpleJavaFileObject(URI.create("memory:///Output.class"),kind){
                public OutputStream openOutputStream(){return bytes;}
            };
        }
    }
    static String descriptor(JavacTask task,TypeMirror type){
        return switch(type.getKind()){
            case ARRAY -> "["+descriptor(task,((ArrayType)type).getComponentType());
            case DECLARED -> "L"+task.getElements().getBinaryName((TypeElement)((DeclaredType)type).asElement())
                .toString().replace('.','/')+";";
            case BOOLEAN -> "Z"; case BYTE -> "B"; case SHORT -> "S"; case CHAR -> "C";
            case INT -> "I"; case LONG -> "J"; case DOUBLE -> "D"; case FLOAT -> "F";
            default -> throw new IllegalArgumentException("unresolved type: "+type);
        };
    }

    // Kotlin suspend overrides can propagate a checked exception despite the
    // interface declaring none. Java needs a type bridge; never translate the
    // exception, manufacture a result, or change the SDK's throws contracts.
    static Source suspendSource(JavaCompiler compiler,Outputs fm,List<String> flags,Source src,
                                Path evidence,Names reverse)throws IOException{
        var allowed=Set.copyOf(Files.readAllLines(evidence));
        if(allowed.isEmpty() || src.text.contains("$dex$propagate") || src.text.contains("\"\"\""))return src;
        var diagnostics=new DiagnosticCollector<JavaFileObject>();
        var task=(JavacTask)compiler.getTask(null,fm,diagnostics,flags,null,List.of(src));
        var unit=task.parse().iterator().next();
        task.analyze();
        var errors=diagnostics.getDiagnostics().stream().filter(d->d.getKind()==Diagnostic.Kind.ERROR).toList();
        if(errors.isEmpty() || errors.stream().anyMatch(d->
            !"compiler.err.unreported.exception.need.to.catch.or.throw".equals(d.getCode())))return src;
        var trees=Trees.instance(task);
        var positions=trees.getSourcePositions();
        var owner=(ClassTree)unit.getTypeDecls().get(0);
        if(owner.getKind()!=Tree.Kind.CLASS)return src;
        for(var member:owner.getMembers()){
            if(!(member instanceof MethodTree m) || m.getBody()==null || !m.getThrows().isEmpty())continue;
            long lo=positions.getStartPosition(unit,m.getBody()),hi=positions.getEndPosition(unit,m.getBody());
            if(lo<0 || hi<=lo || errors.stream().anyMatch(d->d.getPosition()<=lo || d.getPosition()>=hi))continue;
            var method=(ExecutableElement)trees.getElement(TreePath.getPath(unit,m));
            var erased=(ExecutableType)task.getTypes().erasure(method.asType());
            var proto=new StringBuilder("(");
            for(var p:erased.getParameterTypes())proto.append(descriptor(task,p));
            proto.append(')').append(descriptor(task,erased.getReturnType()));
            String name=task.getElements().getBinaryName((TypeElement)method.getEnclosingElement()).toString().replace('.','/');
            String key="L"+reverse.map(name)+";->"+reverse.member(m.getName().toString())+reverse.mapMethodDesc(proto.toString());
            if(!allowed.contains(key))return src;
            String body=src.text.substring((int)lo+1,(int)hi-1).stripTrailing();
            String replacement="{\n        try {\n"+body.replaceFirst("^\\R","").indent(4)+
                "        } catch (java.lang.Exception failure$dex$propagate) {\n"+
                "            throw $dex$propagate(failure$dex$propagate);\n        }\n    }\n\n"+
                "    // Java adapter: propagate the original Kotlin exception unchanged.\n"+
                "    @SuppressWarnings(\"unchecked\")\n"+
                "    private static <E extends java.lang.Throwable> java.lang.RuntimeException $dex$propagate(java.lang.Throwable failure) throws E {\n"+
                "        throw (E) failure;\n    }";
            System.err.println("Suspend propagation adapter: "+key);
            errors.forEach(System.err::println);
            var adapted=new Source(src.text.substring(0,(int)lo)+replacement+src.text.substring((int)hi));
            adapted.simple=src.simple;
            return adapted;
        }
        return src;
    }
    static void compile(Path view,Path source,Path output,String extra,Names reverse)throws IOException{
        compile(view,source,output,extra,reverse,null);
    }
    static void compile(Path view,Path source,Path output,String extra,Names reverse,Path evidence)throws IOException{
        var compiler=ToolProvider.getSystemJavaCompiler();
        var src=new Source(Files.readString(source));
        String cp=extra.isEmpty()?view.toString():extra+File.pathSeparator+view;
        String release=System.getenv().getOrDefault("NATIVE_RELINK_RELEASE","17");
        var flags=List.of("-proc:none","--release",release,"-implicit:none","-sourcepath","","-classpath",cp,"-Xmaxerrs","0");
        try(var fm=new Outputs(compiler.getStandardFileManager(null,Locale.ROOT,null))){
            var parse=(JavacTask)compiler.getTask(null,fm,null,flags,null,List.of(src));
            var tree=parse.parse().iterator().next();
            src.simple=((ClassTree)tree.getTypeDecls().get(0)).getSimpleName().toString();
            if(evidence!=null){
                Source adapted=suspendSource(compiler,fm,flags,src,evidence,reverse);
                if(adapted!=src)Files.writeString(output.resolveSibling(output.getFileName()+".adapted.java"),
                    adapted.text,StandardOpenOption.CREATE_NEW);
                src=adapted;
            }
            if(!compiler.getTask(null,fm,null,flags,null,List.of(src)).call() || fm.classes.isEmpty())
                throw new IOException("source did not compile; no output published");
            var bytes=new ByteArrayOutputStream();
            try(var zip=new ZipOutputStream(bytes)){
                for(var generated:fm.classes){
                    ClassReader cr=new ClassReader(generated.toByteArray());
                    ClassWriter cw=new ClassWriter(0);
                    cr.accept(new ClassRemapper(cw,reverse),0);
                    byte[] linked=cw.toByteArray();
                    entry(zip,new ClassReader(linked).getClassName(),linked);
                }
            }
            Files.write(output,bytes.toByteArray(),StandardOpenOption.CREATE_NEW);
            System.out.println("Relinked "+fm.classes.size()+" classes: "+output);
        }
    }
    public static void main(String[] args)throws Exception {
        if(args.length==3 && args[0].equals("--project-headers")){
            Path view=Files.createTempFile("droidasc-project-", ".jar");
            try{
                project(Path.of(args[1]),view,new Names(new Names(null),true));
                Files.copy(view,Path.of(args[2]));
            }finally{Files.deleteIfExists(view);}
            return;
        }
        if(args.length<3||args.length>5)throw new IllegalArgumentException("dependency.jar output.jar source.java [classpath [suspend-evidence]]");
        Path view=Files.createTempFile("droidasc-view-", ".jar");
        try{
            Names reverse=new Names(null);
            project(Path.of(args[0]),view,new Names(reverse));
            compile(view,Path.of(args[2]),Path.of(args[1]),args.length>=4?args[3]:"",reverse,
                args.length==5?Path.of(args[4]):null);
        }finally{Files.deleteIfExists(view);}
    }
}
