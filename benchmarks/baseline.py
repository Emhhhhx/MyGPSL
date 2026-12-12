"""Run a workload with size on stdin. Optional argument: full or target batch ms."""

import sys
from time import perf_counter

from sieve import sieve


def product(n):
    a, b, c = [0] * (n*n), [0] * (n*n), [0] * (n*n)
    for p in range(n*n):
        a[p] = (p*7 + 3) % 31
        b[p] = (p*11 + 5) % 37
    for i in range(n):
        for j in range(n):
            cell = 0
            for k in range(n):
                cell += a[i*n+k] * b[k*n+j]
            c[i*n+j] = cell
    return c


def sorted_values(n):
    a, temp = [0] * n, [0] * n
    seed = 17
    for i in range(n):
        seed = seed * 48271 % 2147483647
        a[i] = seed % 10007
    width = 1
    while width < n:
        start = 0
        while start < n:
            mid = min(n, start + width)
            stop = min(n, start + 2*width)
            left, right = start, mid
            for k in range(start, stop):
                if left < mid and (right >= stop or a[left] <= a[right]):
                    temp[k] = a[left]
                    left += 1
                else:
                    temp[k] = a[right]
                    right += 1
            start = stop
        a, temp = temp, a
        width *= 2
    return a


def checksum(values, ordered=False):
    total = 0
    for i, value in enumerate(values):
        if ordered and i and value < values[i-1]:
            return -1
        total += (i+1) * value
    return total


def gcd(x, y):
    while y:
        x, y = y, x % y
    return x


def batch_gcd(n):
    total = 0
    for i in range(n):
        total += gcd(i*97 + 101, i*53 + 79)
    return total


def bfs(n):
    queue, blocked = [0] * (n*n), [False] * (n*n)
    for i in range(n*n):
        blocked[i] = (i*37 + i//n*13) % 17 == 5
    blocked[0] = True
    head, tail = 0, 1
    steps = [-n, n, -1, 1]
    while head < tail:
        p = queue[head]
        head += 1
        for d in range(4):
            q = p + steps[d]
            if q < 0 or q >= n*n or (d >= 2 and p//n != q//n):
                continue
            if not blocked[q]:
                blocked[q] = True
                queue[tail] = q
                tail += 1
    return tail


def make_array(n):
    values = [0] * n
    for i in range(n):
        values[i] = (i*17 + 3) % 1009
    return values


def sum_array(values):
    total = 0
    for value in values:
        total += value
    return total


def factorial(n):
    result = 1
    for i in range(2, n+1):
        result *= i
    return result


TASKS = {"sieve": sieve, "matrix": lambda n: checksum(product(n)),
         "merge": lambda n: checksum(sorted_values(n), True),
         "gcd": batch_gcd, "bfs": bfs, "sum": sum_array, "bigint": factorial}
FULL = {"matrix": product, "merge": sorted_values, "sum": make_array}


def main(name, option="0"):
    n = int(input())
    if option == "full":
        print(FULL[name](n))
        return
    arg = make_array(n) if name == "sum" else n
    task = TASKS[name]
    result = task(arg)
    target = int(option)
    if target:
        reps = 1
        while True:
            start = perf_counter()
            for _ in range(reps):
                result = task(arg)
            elapsed = (perf_counter() - start) * 1000
            print(reps, elapsed)
            if elapsed >= target:
                break
            reps *= min(16, int(target / elapsed) + 1) if elapsed else 16
    print(result)


if __name__ == "__main__":
    main(*sys.argv[1:])
