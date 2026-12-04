import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public final class RuntimeSupport {
    private RuntimeSupport() {
    }

    public static <T> T read(T value) {
        if (value == null) {
            throw new IllegalStateException("read of undefined Funny value");
        }
        return value;
    }

    public static int div(int a, int b) {
        if (a == Integer.MIN_VALUE && b == -1) {
            throw new ArithmeticException("signed division overflow");
        }
        return a / b;
    }

    public static void check(boolean value, String kind) {
        if (!value) {
            throw new AssertionError("Funny " + kind + " failed");
        }
    }

    public static Object parse(String text, String type) {
        Parser parser = new Parser(text);
        Object value = parser.value(type);
        parser.skip();
        if (parser.position != text.length()) {
            throw new IllegalArgumentException("unexpected trailing input: " + text);
        }
        return value;
    }

    public static String json(Object value) {
        if (value instanceof int[]) {
            return Arrays.toString((int[]) value);
        }
        if (value instanceof Object[]) {
            StringBuilder result = new StringBuilder("[");
            Object[] items = (Object[]) value;
            for (int i = 0; i < items.length; i++) {
                if (i > 0) {
                    result.append(", ");
                }
                result.append(json(items[i]));
            }
            return result.append("]").toString();
        }
        return String.valueOf(value);
    }

    private static final class Parser {
        private final String text;
        private int position;

        Parser(String text) {
            this.text = text;
        }

        void skip() {
            while (position < text.length() && Character.isWhitespace(text.charAt(position))) {
                position++;
            }
        }

        boolean take(char ch) {
            skip();
            if (position < text.length() && text.charAt(position) == ch) {
                position++;
                return true;
            }
            return false;
        }

        void expect(char ch) {
            if (!take(ch)) {
                throw new IllegalArgumentException("expected " + ch + " at " + position);
            }
        }

        Object value(String type) {
            skip();
            if (type.endsWith("[]")) {
                expect('[');
                List<Object> items = new ArrayList<>();
                if (!take(']')) {
                    do {
                        items.add(value(type.substring(0, type.length() - 2)));
                    } while (take(','));
                    expect(']');
                }
                if (type.equals("int[]")) {
                    int[] ints = new int[items.size()];
                    for (int i = 0; i < ints.length; i++) {
                        ints[i] = (Integer) items.get(i);
                    }
                    return new ImmutableIntArray(ints);
                }
                return new ImmutableArray(items.toArray());
            }
            if (type.equals("bool")) {
                if (text.startsWith("true", position)) {
                    position += 4;
                    return true;
                }
                if (text.startsWith("false", position)) {
                    position += 5;
                    return false;
                }
                throw new IllegalArgumentException("expected boolean at " + position);
            }
            if (!type.equals("int")) {
                throw new IllegalArgumentException("unknown type: " + type);
            }
            int start = position;
            if (position < text.length() && text.charAt(position) == '-') {
                position++;
            }
            while (position < text.length()
                    && text.charAt(position) >= '0'
                    && text.charAt(position) <= '9') {
                position++;
            }
            return Integer.valueOf(text.substring(start, position));
        }
    }
}
