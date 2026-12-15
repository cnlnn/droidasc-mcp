package example.outline;

import java.io.Serializable;
import java.util.List;

public abstract sealed class Sample<T> implements Serializable, Runnable permits Sample.Child {
    protected final List<T> values = List.of();
    public static final long BIG = 250000000000L;

    public int overloaded(int arg) { return arg; }
    public int overloaded(String arg) { return arg.length(); }
    public abstract T declaredOnly();
    public void \uD801\uDC00() {}

    public static final class Child extends Sample<String> {
        @Override public String declaredOnly() { return "child"; }
        @Override public void run() {}
    }

    public record Pair(List<String> names, int count) {}
}
