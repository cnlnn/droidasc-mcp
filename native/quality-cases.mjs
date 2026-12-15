// Independent, local-only fixtures. Generated $ classes belong to their enclosing cases.
export const cases = [
    ["GenericBox", "java", `
public final class GenericBox<T extends Number & Comparable<T>> {
    private final T value;
    public GenericBox(T value) { this.value = value; }
    public T get() { return value; }
    public static int read(java.util.List<? extends Number> items) {
        return items.isEmpty() ? 0 : items.get(0).intValue();
    }
    public <R extends CharSequence> int width(R item) { return item.length(); }
}`, `
GenericBox<Integer> box = new GenericBox<>(41);
System.out.println(box.get() + box.width("héllo"));
System.out.println(GenericBox.read(java.util.Arrays.asList(2, 3)));
System.out.println(GenericBox.read(java.util.Collections.emptyList()));`],
    ["Flow", "java", `
public class Flow {
    public int fold(int n) {
        int total = 0;
        for (int i=0; i<n; i++) {
            if (i%3 == 0) continue;
            if (i>12) break;
            switch (i%4) {
                case 0: total += i; break;
                case 1: total -= i; break;
                default: total += 2;
            }
        }
        return total;
    }
}`,`
for (int i=-4;i<19;i++) System.out.println(new Flow().fold(i));`],
    ["Recovery","java",`
public class Recovery {
    private int attempts;
    public int count() { return attempts; }
    public int ratio(String text, int divisor) {
        try { return Integer.parseInt(text) / divisor; }
        catch (NumberFormatException e) { return -2; }
        catch (ArithmeticException e) { return -1; }
        finally { attempts++; }
    }
}`,`
Recovery r = new Recovery();
for (String x: new String[]{"5","0","bad","-17"})
    for (int d: new int[]{0,-3,2}) System.out.println(r.ratio(x,d) + ":" + r.count());`],
    ["Factory","java",`
public class Factory {
    public static java.util.function.IntUnaryOperator plus(final int step) {
        return new java.util.function.IntUnaryOperator() {
            @Override public int applyAsInt(int input) { return input + step; }
        };
    }
}`,`
for (int x=-4;x<=4;x++) System.out.println(Factory.plus(x).applyAsInt(x*3));`],
    ["KFlow","kt",`
class KFlow {
    fun choose(x: Int): Int = when(x) { 0 -> 12; 1 -> 6; else -> x + 2 }
    fun parse(text: String?): Int = try {
        if (text == null) -1 else java.lang.Integer.parseInt(text)
    } catch(e: NumberFormatException) { -2 }
}`,`
KFlow flow = new KFlow();
for (int i=-2;i<5;i++) System.out.println(flow.choose(i));
for (String x: new String[]{null,"15","bad"}) System.out.println(flow.parse(x));`],
    ["KBox","kt",`
class KBox<T>(val value: T) {
    fun <R: Number> count(v: R): Int = v.toInt()
}`,`
KBox<String> b = new KBox<>("alpha");
System.out.println(b.getValue());
System.out.println(b.count(5.75));`],
    ["KFactory","kt",`
class KFactory {
    fun plus(step: Int): java.util.function.IntUnaryOperator =
        object: java.util.function.IntUnaryOperator {
            override fun applyAsInt(operand: Int) = step + operand
        }
}`,`
KFactory k = new KFactory();
for (int x=-4;x<=4;x++) System.out.println(k.plus(x).applyAsInt(x*3));`],
    ["CounterFactory","java",`
public class CounterFactory {
    public static java.util.function.IntSupplier make(final int start, final int step) {
        return new java.util.function.IntSupplier() {
            private int current = start;
            @Override public int getAsInt() {
                current += step;
                return current;
            }
        };
    }
}`,`
java.util.function.IntSupplier a = CounterFactory.make(5, -2);
java.util.function.IntSupplier b = CounterFactory.make(-7, 3);
for (int n=0; n<6; n++) System.out.println(a.getAsInt()+":"+b.getAsInt()+":"+a.getAsInt());`],
    ["KNullable","kt",`
class KNullable {
    fun width(items: List<String?>?, index: Int): Int {
        if (items == null || index < 0 || index >= items.size) return -2
        return items[index]?.length ?: -1
    }
}`,`
KNullable reader = new KNullable();
System.out.println(reader.width(null,0));
System.out.println(reader.width(java.util.Collections.emptyList(),0));
java.util.List<String> values = java.util.Arrays.asList(null, "", "beta", "中文");
for (int i=-1;i<=4;i++) System.out.println(reader.width(values,i));`],
    ["FinallyLoop","java",`
public class FinallyLoop {
    private int attempts;
    public int attempts() { return attempts; }
    public int sum(String[] input) {
        int total = 0;
        try {
            for (int i=0; i<input.length; i++) total += Integer.parseInt(input[i]);
            return total;
        } finally {
            attempts++;
        }
    }
}`,`
FinallyLoop obj = new FinallyLoop();
for (String[] values : new String[][]{{}, {"3","-5","6"}, {"1","bad"}, {"0"}}) {
    try { System.out.println(obj.sum(values)); }
    catch (NumberFormatException error) { System.out.println("invalid"); }
    System.out.println(obj.attempts());
}`],
    ["ArrayData","java",`
public class ArrayData {
    public static int[] palette() {
        return new int[] { 1, 2, -5, 7, 13, -42, 0, 12288, 2147483647 };
    }
    public static long[] ticks() {
        return new long[] { 1L, -2L, 0L, 8589934592L, Long.MIN_VALUE, Long.MAX_VALUE };
    }
    public static float[] weights() {
        return new float[] { -0.0f, 0.0f, 0.1f, -10.5f, Float.MIN_VALUE, Float.MAX_VALUE, Float.POSITIVE_INFINITY };
    }
    public static double[] scores() {
        return new double[] { 1.25d, Double.NEGATIVE_INFINITY, Double.NaN, -0.0d, Double.MIN_VALUE, Double.MAX_VALUE };
    }
    public static char[] alphabet() {
        return new char[] { 0, 9, 10, 39, 92, 65, 30000, 65535 };
    }
    public static boolean[] toggles() {
        return new boolean[] { false, true, false, false, true, true, false };
    }
}`,`
System.out.println(java.util.Arrays.toString(ArrayData.palette()));
System.out.println(java.util.Arrays.toString(ArrayData.ticks()));
for(float f : ArrayData.weights()) System.out.println(Float.floatToRawIntBits(f));
for(double d : ArrayData.scores()) System.out.println(Double.doubleToRawLongBits(d));
for(char c : ArrayData.alphabet()) System.out.println((int)c);
System.out.println(java.util.Arrays.toString(ArrayData.toggles()));`],
    ["SelfAfterSuper","java",`
public final class SelfAfterSuper extends java.util.ArrayList<Object> {
    public SelfAfterSuper() {
        super(2);
        add(this);
    }
    public SelfAfterSuper(String label) {
        this();
        add(label);
    }
}`,`
SelfAfterSuper a = new SelfAfterSuper("child");
System.out.println(a.size());
System.out.println(a.get(0)==a);
System.out.println(a.get(1));`],
    ["KNames","kt",`
class KNames {
    fun \`read-value\`(n: Int) = n - 3
    fun \`class\`(n: Int) = n + 11
    fun read_value(n: Int) = n + 1
    fun label() = "read-value"
    fun evaluate(n: Int) = \`read-value\`(n) + read_value(n) + \`class\`(n)
}`,`
KNames n = new KNames();
System.out.println(n.label());
for (int v : new int[]{-8,0,1,77}) System.out.println(n.evaluate(v));`],
    ["Direction","java",`
public enum Direction {
    WEST, EAST, NORTH, SOUTH
}`,`
Direction[] copy = Direction.values();
copy[0] = null;
for (Direction d : Direction.values()) {
    System.out.println(d.ordinal()+":"+d.name()+":"+(Direction.valueOf(d.name())==d));
}
System.out.println(Direction.WEST==Direction.values()[0]);
try { System.out.println(Direction.valueOf("west")); }
catch (IllegalArgumentException expected) { System.out.println("unknown"); }`],
    ["Priority","java",`
public enum Priority {
    URGENT(42, "fast"), DEFAULT(0, "normal"), BACKGROUND(-3, "low");
    private final int code;
    private final String label;
    Priority(int code, String label) {
        this.code = code;
        this.label = label;
    }
    public int getCode() { return code; }
    public String getLabel() { return label; }
    public int score(int base) { return base * code + ordinal(); }
}`,`
for (Priority p : Priority.values()) {
    System.out.println(p.ordinal()+":"+p.name()+":"+(Priority.valueOf(p.name())==p));
    System.out.println(p.getCode()+":"+p.getLabel());
    for (int n : new int[]{-7,0,2}) System.out.println(p.score(n));
}
System.out.println(Priority.BACKGROUND==Priority.values()[2]);`],
    ["GenericViews","java",`
import java.util.*;
public class GenericViews<T extends Number> {
    final List<T> data;
    GenericViews(List<T> data) { this.data = data; }
    public T first() {return data.get(0);}
    public static <V> V pick(List<? extends V> a,int i){ return a.get(i); }
    public static <K,V> V lookup(Map<K,V> map, K key){ return map.get(key); }
    public static <T extends Number> T get(List<T> items, int n) { return items.get(n); }
    public static <T> T[] copy(T[] items) { return items.clone(); }
}`,`
GenericViews<Integer> v = new GenericViews<>(java.util.Arrays.asList(7,8));
System.out.println(v.first());
System.out.println(GenericViews.get(v.data,1));
System.out.println(GenericViews.lookup(java.util.Collections.singletonMap(1,"hit"),1));
System.out.println(GenericViews.pick(v.data,0));
String[] a = {"first","second"}, b = GenericViews.copy(a);
b[0] = "new";
System.out.println(a[0] + ":" + b[0]);`],
    ["Boxed","java",`
import java.util.*;
public class Boxed {
    public static boolean flip(boolean value) { return !value; }
    public static boolean both(boolean a, boolean b){ return a && !b; }
    public static boolean[] toggles(boolean a, boolean b){ return new boolean[]{a, !b, a && b}; }
    public static boolean at(boolean[] bits, int i) { return bits[i]; }
    public static boolean pos(float n){ return n >= 0.0f; }
    public static byte narrow(boolean b){return (byte)(b ? 13 : -5); }
    public static byte seven() {return 7;}
}`,`
for(boolean a: new boolean[]{false,true}) for(boolean b: new boolean[]{false,true}){
    System.out.println(Boxed.flip(a)+":"+Boxed.both(a,b)+":"+Boxed.narrow(b)+":"+Boxed.seven());
    boolean[] bits = Boxed.toggles(a,b);
    for(int k=0;k<bits.length;k++) System.out.println(Boxed.at(bits,k));
}
for(float v:new float[]{Float.NEGATIVE_INFINITY,-1f,-0.0f,0.0f,1f,Float.POSITIVE_INFINITY,Float.NaN})
    System.out.println(Boxed.pos(v));`],
    ["Numbers","java",`
import java.util.*;
public class Numbers {
    public static float mul(float x) {return x * 1.25f + 0.01f;}
    public static double clamp(double x) {return x < 0 ? -0.0 : x * 2.5;}
    public static long mix(long x){return (x << 17) ^ 17L;}
    public static int order(double x,double y){return x<y?-1:(x>y?1:0);}
    public static int compare(float x,float y){return Float.compare(x, y);}
}`,`
double[] seq={Double.NEGATIVE_INFINITY,-7d,-0d,0d,5d,Double.POSITIVE_INFINITY,Double.NaN};
for(double x:seq){
    System.out.println(Double.doubleToLongBits(Numbers.clamp(x)));
    System.out.println(Float.floatToIntBits(Numbers.mul((float)x)));
    for(double y:seq) System.out.println(Numbers.order(x,y)+":"+Numbers.compare((float)x,(float)y));
}
for(long x:new long[]{Long.MIN_VALUE,0L,2L,-5L,Long.MAX_VALUE})System.out.println(Numbers.mix(x));`],
    ["StringViews","java",`
import java.util.*;
public class StringViews {
    public static String join(List<String> words){ return String.join("-",words); }
    public static List<String> part(List<String> words) { return new ArrayList<>(words.subList(0, 2)); }
    public static String key(Map.Entry<String,Integer> e) { return e.getKey() + ":" + e.getValue(); }
    public static String[] names(List<String> words){ return words.toArray(new String[0]); }
}`,`
java.util.List<String> list=java.util.Arrays.asList("one","two","three");
System.out.println(StringViews.join(list));
System.out.println(StringViews.part(list));
System.out.println(StringViews.key(new java.util.AbstractMap.SimpleImmutableEntry<>("key",17)));
System.out.println(java.util.Arrays.toString(StringViews.names(list)));`],
    ["GenericThrow","java",`
import java.util.*;
public class GenericThrow {
    public static <E extends Exception> void fail(E error) throws E { throw error; }
    public static <T extends Number & Comparable<T>> T maximum(T left,T right) { return left.compareTo(right)>=0 ? left:right; }
}`,`
try { GenericThrow.fail(new java.io.IOException("checked")); }
catch (java.io.IOException ex) { System.out.println(ex.getMessage()); }
System.out.println(GenericThrow.class.getDeclaredMethod("fail",Exception.class).getGenericExceptionTypes()[0].getTypeName());
System.out.println(GenericThrow.maximum(9,5));
System.out.println(GenericThrow.maximum(1.5,5.0));`],
    ["Nested","java",`
public class Nested {
    public static int apply(int n) {
        int sum=0;
        for(int i=0;i<n;i++){
            int j=i;
            while(j>0){
                j--;
                if(j==3) continue;
                if(j==1) break;
                sum+=j;
            }
            sum+=j+1;
        }
        return sum;
    }
}`,`
for (int n=-3;n<=20;n++) System.out.println(Nested.apply(n));`],
];
