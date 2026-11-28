from itertools import product

from procedures import abs_value, count_value, min_array, sum_array


def int_array(a):
    return isinstance(a, list) and all(type(v) is int for v in a)


def check(name, fn, pre, post, cases):
    checked = skipped = 0
    for args in cases:
        if not pre(*args):
            skipped += 1
            continue
        original = tuple(v.copy() if isinstance(v, list) else v for v in args)
        result = fn(*args)
        if not post(*original, result) or args != original:
            raise AssertionError(f'{name}: вход={original!r}, результат={result!r}')
        checked += 1
    print(f'{name}: P/Q OK — {checked}; P ложно — пропущено {skipped}')
    return checked, skipped


def main():
    arrays = [list(a) for n in range(5) for a in product((-2, 0, 3), repeat=n)]
    arrays += [[10**30, -10**30], [-10**30], [7, 7, 7], [5, 1, 9], [9, 1, 5]]
    jobs = [
        ("abs_value", abs_value, lambda x: type(x) is int,
         lambda x, y: y >= 0 and (y == x or y == -x),
         [(x,) for x in (-10**30, -3, -1, 0, 1, 3, 10**30)]),
        ("sum_array", sum_array, int_array,
         lambda a, s: s == sum(a), [(a.copy(),) for a in arrays]),
        ("count_value", count_value, lambda a, x: int_array(a) and type(x) is int,
         lambda a, x, c: c == sum(1 for v in a if v == x),
         [(a.copy(), x) for a in arrays for x in (-2, 0, 3, 7, 10**30)]),
        ("min_array", min_array, lambda a: int_array(a) and len(a) > 0,
         lambda a, m: all(m <= v for v in a) and any(m == v for v in a),
         [(a.copy(),) for a in arrays]),
    ]
    totals = [check(*job) for job in jobs]
    print(f'Итого: {sum(c for c, _ in totals)} проверок P/Q, '
          f'пропущено вне P — {sum(s for _, s in totals)}.')
    print("Это только тестирование конечной выборки, не доказательство.")


if __name__ == "__main__":
    main()
