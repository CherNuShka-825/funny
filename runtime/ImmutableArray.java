import java.util.Arrays;

public final class ImmutableArray {
    private final Object[] data;

    public ImmutableArray(Object[] data) {
        this.data = data.clone();
        for (Object value : this.data) {
            check(value);
        }
    }

    private static void check(Object value) {
        if (!(value instanceof Integer
                || value instanceof Boolean
                || value instanceof ImmutableArray
                || value instanceof ImmutableIntArray)) {
            throw new IllegalArgumentException("invalid immutable array element");
        }
    }

    public int length() {
        return data.length;
    }

    public Object get(int index) {
        return data[index];
    }

    public ImmutableArray with(int index, Object value) {
        check(value);
        Object[] next = data.clone();
        next[index] = value;
        return new ImmutableArray(next);
    }

    @Override
    public boolean equals(Object other) {
        return other instanceof ImmutableArray
                && Arrays.equals(data, ((ImmutableArray) other).data);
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
