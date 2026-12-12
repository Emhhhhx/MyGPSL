// Independent C++17 workloads. Read the size on stdin like baseline.py.
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <string>
#include <type_traits>
#include <vector>

using I = std::int64_t;
using Array = std::vector<I>;

I sieve(I n) {
    Array marked(n + 1);
    I count = 0;
    for (I p = 2; p <= n; ++p) {
        if (marked[p]) continue;
        ++count;
        if (p <= n / p)
            for (I j = p*p; j <= n; j += p) marked[j] = 1;
    }
    return count;
}

Array product(I n) {
    Array a(n*n), b(n*n), c(n*n);
    for (I p = 0; p < n*n; ++p) {
        a[p] = (p*7 + 3) % 31;
        b[p] = (p*11 + 5) % 37;
    }
    for (I i = 0; i < n; ++i)
        for (I j = 0; j < n; ++j) {
            I cell = 0;
            for (I k = 0; k < n; ++k) cell += a[i*n+k] * b[k*n+j];
            c[i*n+j] = cell;
        }
    return c;
}

Array sorted_values(I n) {
    Array a(n), temp(n);
    I seed = 17;
    for (I& x : a) {
        seed = seed * 48271 % 2147483647;
        x = seed % 10007;
    }
    for (I width = 1; width < n; width *= 2) {
        for (I start = 0; start < n; start += 2*width) {
            I mid = std::min(n, start + width), stop = std::min(n, start + 2*width);
            I left = start, right = mid;
            for (I k = start; k < stop; ++k)
                temp[k] = left < mid && (right >= stop || a[left] <= a[right])
                          ? a[left++] : a[right++];
        }
        a.swap(temp);
    }
    return a;
}

I checksum(const Array& a, bool ordered) {
    I total = 0;
    for (std::size_t i = 0; i < a.size(); ++i) {
        if (ordered && i && a[i] < a[i-1]) return -1;
        total += I(i+1) * a[i];
    }
    return total;
}

I gcd(I x, I y) {
    while (y) {
        I r = x % y;
        x = y;
        y = r;
    }
    return x;
}

I batch_gcd(I n) {
    I total = 0;
    for (I i = 0; i < n; ++i) total += gcd(i*97 + 101, i*53 + 79);
    return total;
}

I bfs(I n) {
    Array queue(n*n);
    std::vector<unsigned char> blocked(n*n);
    for (I i = 0; i < n*n; ++i) blocked[i] = (i*37 + i/n*13) % 17 == 5;
    blocked[0] = true;
    I head = 0, tail = 1;
    I steps[] = {-n, n, -1, 1};
    while (head < tail) {
        I p = queue[head++];
        for (I d = 0; d < 4; ++d) {
            I q = p + steps[d];
            if (q < 0 || q >= n*n || (d >= 2 && p/n != q/n)) continue;
            if (!blocked[q]) {
                blocked[q] = true;
                queue[tail++] = q;
            }
        }
    }
    return tail;
}

Array make_array(I n) {
    Array a(n);
    for (I i = 0; i < n; ++i) a[i] = (i*17 + 3) % 1009;
    return a;
}

I sum_array(const Array& a) {
    I total = 0;
    for (I x : a) total += x;
    return total;
}

// Little-endian base 10^9, with exact carry propagation.
Array factorial(I n) {
    Array digits{1};
    for (I i = 2; i <= n; ++i) {
        I carry = 0;
        for (I& x : digits) {
            I v = x*i + carry;
            x = v % 1000000000;
            carry = v / 1000000000;
        }
        if (carry) digits.push_back(carry);
    }
    return digits;
}

template<class F>
void run(F task, int target) {
    auto result = task();
    if (target) {
        using Clock = std::chrono::steady_clock;
        I reps = 1;
        for (;;) {
            auto start = Clock::now();
            for (I i = 0; i < reps; ++i) {
                result = task();
                // Force each result to escape and prevent invariant code motion.
                asm volatile("" : : "m"(result) : "memory");
            }
            double ms = std::chrono::duration<double, std::milli>(Clock::now()-start).count();
            std::cout << reps << ' ' << std::setprecision(15) << ms << '\n';
            if (ms >= target) break;
            reps *= ms ? I(std::min(16.0, target/ms + 1)) : 16;
        }
    }
    if constexpr (std::is_same_v<decltype(result), Array>) {
        std::cout << result.back();
        for (auto it = result.rbegin()+1; it != result.rend(); ++it)
            std::cout << std::setfill('0') << std::setw(9) << *it;
    } else std::cout << result;
    std::cout << '\n';
}

int main(int argc, char** argv) {
    I n;
    if (argc < 2 || !(std::cin >> n) || n <= 0) return 1;
    std::string name(argv[1]), option(argc > 2 ? argv[2] : "0");
    if (option == "full") {
        Array values;
        if (name == "matrix") values = product(n);
        else if (name == "merge") values = sorted_values(n);
        else if (name == "sum") values = make_array(n);
        else return 1;
        std::cout << '[';
        for (std::size_t i = 0; i < values.size(); ++i)
            std::cout << (i ? ", " : "") << values[i];
        std::cout << "]\n";
        return 0;
    }
    int target = std::stoi(option);
    if (name == "sieve") run([&] { return sieve(n); }, target);
    else if (name == "matrix") run([&] { return checksum(product(n), false); }, target);
    else if (name == "merge") run([&] { return checksum(sorted_values(n), true); }, target);
    else if (name == "gcd") run([&] { return batch_gcd(n); }, target);
    else if (name == "bfs") run([&] { return bfs(n); }, target);
    else if (name == "sum") {
        auto values = make_array(n);
        run([&] { return sum_array(values); }, target);
    } else if (name == "bigint") run([&] { return factorial(n); }, target);
    else return 1;
}
