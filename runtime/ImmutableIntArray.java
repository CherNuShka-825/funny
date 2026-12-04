import java.util.Arrays;

public final class ImmutableIntArray {
    private final int[] data;

    public ImmutableIntArray(int[] data) {
        this(data, false);
    }

    private ImmutableIntArray(int[] data, boolean owned) {
        this.data = owned ? data : data.clone();
    }

    public int length() {
        return data.length;
    }

    public int get(int index) {
        return data[index];
    }

    public ImmutableIntArray with(int index, int value) {
        int[] next = data.clone();
        next[index] = value;
        return new ImmutableIntArray(next, true);
    }

    @Override
    public boolean equals(Object other) {
        return other instanceof ImmutableIntArray
                && Arrays.equals(data, ((ImmutableIntArray) other).data);
    }

    @Override
    public int hashCode() {
        return Arrays.hashCode(data);
    }

    @Override
    public String toString() {
        return Arrays.toString(data);
    }
}
