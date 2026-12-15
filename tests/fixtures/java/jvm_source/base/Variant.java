package example.handoff;

public class Variant {
    private final int count;

    public Variant(int count) {
        this.count = count;
    }

    public String marker() {
        return "release-eight";
    }

    public String relay() {
        return marker();
    }

    public int add(int value) {
        return count + value;
    }

    public static class Inner {
        public String marker() {
            return "exact-inner-member";
        }
    }
}
