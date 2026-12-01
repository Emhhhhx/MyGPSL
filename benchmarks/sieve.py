"""Eratosthenes sieve matching the MHX workload."""


def sieve(limit):
    marked = [0] * (limit + 1)
    count = 0
    candidate = 2
    while candidate <= limit:
        if marked[candidate] == 0:
            count += 1
            if candidate <= limit // candidate:
                multiple = candidate * candidate
                while multiple <= limit:
                    marked[multiple] = 1
                    multiple += candidate
        candidate += 1
    return count


if __name__ == "__main__":
    print(sieve(int(input())))
