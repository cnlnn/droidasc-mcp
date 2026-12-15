package example.handoff;

public class Variant {
    public String marker() {
        return "release-eleven";
    }

    public String relay() {
        return marker();
    }

    public int add(int value) {
        return value + 11;
    }
}
