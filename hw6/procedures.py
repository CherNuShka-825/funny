def abs_value(x: int) -> int:
    if x >= 0:
        y = x
    else:
        y = -x
    return y


def sum_array(a: list[int]) -> int:
    N = len(a)
    s = 0
    i = 0
    while i < N:
        s = s + a[i]
        i = i + 1
    return s


def count_value(a: list[int], x: int) -> int:
    N = len(a)
    c = 0
    i = 0
    while i < N:
        if a[i] == x:
            c = c + 1
        i = i + 1
    return c


def min_array(a: list[int]) -> int:
    N = len(a)
    m = a[0]
    i = 1
    while i < N:
        if a[i] < m:
            m = a[i]
        i = i + 1
    return m
