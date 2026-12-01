// Support code shared by generated MHX translation units.
#include <cstdint>
#include <cstddef>
#include <limits>
#include <memory>
#include <new>
#include <stdexcept>
#include <type_traits>
#include <vector>

#if defined(_WIN32)
#define MHX_EXPORT extern "C" __declspec(dllexport)
#else
#define MHX_EXPORT extern "C" __attribute__((visibility("default")))
#endif

namespace mhx {

using Int = std::int64_t;
using Byte = std::uint8_t;
struct None {};

struct Site {
    int line;
    int column;
};

enum Status {
    success, overflow, division_by_zero, index_oob, invalid_arg, readonly_view,
    negative_length, allocation_failed
};
enum Kind { unit, integer, boolean, integers, booleans };

struct Failure {
    Status status;
    Site site;
    Int index = 0;
    std::size_t length = 0;
};

struct Argument {
    const void* data;
    std::size_t size;
    Int scalar;
};

struct Result {
    void* data;
    std::size_t size;
    Int scalar;
    int kind;
    int line;
    int column;
};

inline Int wide() {
    throw Failure{overflow, {0, 0}};
}

inline Int add(Int a, Int b) {
    Int result;
    if (__builtin_add_overflow(a, b, &result)) return wide();
    return result;
}

inline Int sub(Int a, Int b) {
    Int result;
    if (__builtin_sub_overflow(a, b, &result)) return wide();
    return result;
}

inline Int mul(Int a, Int b) {
    Int result;
    if (__builtin_mul_overflow(a, b, &result)) return wide();
    return result;
}

inline void check_divisor(Int a, Int b, Site site) {
    if (b == 0) throw Failure{division_by_zero, site};
    if (a == std::numeric_limits<Int>::min() && b == -1) wide();
}

inline Int divide(Int a, Int b, Site site) {
    check_divisor(a, b, site);
    return a / b;
}

inline Int remainder(Int a, Int b, Site site) {
    check_divisor(a, b, site);
    return a % b;
}

struct Range {
    Int first;
    Int last;
};

template<typename T>
using Storage = std::conditional_t<std::is_same_v<T, bool>, Byte, T>;

template<typename T>
struct Array {
    using Vector = std::vector<Storage<T>>;
    std::shared_ptr<Vector> items = std::make_shared<Vector>();
    bool writable = true;
};

template<typename T>
Array<T> readonly(Array<T> value) {
    value.writable = false;
    return value;
}

template<typename T>
Array<T> snapshot(const Array<T>& value) {
    return {std::make_shared<typename Array<T>::Vector>(*value.items), true};
}

template<typename T>
Array<T> literal(std::initializer_list<Storage<T>> values) {
    return {std::make_shared<typename Array<T>::Vector>(values), true};
}

template<typename T>
Array<T> buffer(Int size, T fill, Site site) {
    if (size < 0) throw Failure{negative_length, site};
    if (static_cast<std::uint64_t>(size) > typename Array<T>::Vector{}.max_size())
        throw Failure{allocation_failed, site};
    try {
        return {std::make_shared<typename Array<T>::Vector>(size, fill), true};
    } catch (const std::bad_alloc&) {
        throw Failure{allocation_failed, site};
    }
}

template<typename T>
Int length(const Array<T>& value) {
    return static_cast<Int>(value.items->size());
}

template<typename T>
std::size_t check_index(const Array<T>& value, Int index, Site site) {
    if (index < 0 || static_cast<std::uint64_t>(index) >= value.items->size())
        throw Failure{index_oob, site, index, value.items->size()};
    return static_cast<std::size_t>(index);
}

template<typename T>
T at(const Array<T>& value, Int index, Site site) {
    return (*value.items)[check_index(value, index, site)];
}

template<typename T>
std::size_t address(const Array<T>& value, Int index, Site site) {
    if (!value.writable) throw Failure{readonly_view, site};
    return check_index(value, index, site);
}

template<typename T>
Array<T> load(const Argument& value) {
    const auto* data = static_cast<const Storage<T>*>(value.data);
    auto items = std::make_shared<typename Array<T>::Vector>();
    if (value.size) items->assign(data, data + value.size);
    return {std::move(items), false};
}

inline void deliver(None, Result& result) { result.kind = unit; }
inline void deliver(Int value, Result& result) {
    result.kind = integer;
    result.scalar = value;
}
inline void deliver(bool value, Result& result) {
    result.kind = boolean;
    result.scalar = value;
}

template<typename T>
void deliver(Array<T> value, Result& result) {
    using Item = Storage<T>;
    result.kind = std::is_same_v<T, bool> ? booleans : integers;
    result.size = value.items->size();
    if (result.size) {
        auto data = std::make_unique<Item[]>(result.size);
        for (std::size_t i = 0; i < result.size; ++i) data[i] = (*value.items)[i];
        result.data = data.release();
    }
}

inline thread_local unsigned depth = 0;

struct Frame {
    explicit Frame(Site site) {
        if (depth == 256) throw Failure{invalid_arg, site};
        ++depth;
    }

    ~Frame() { --depth; }
};

}  // namespace mhx

MHX_EXPORT void mhx_release(mhx::Result* result) {
    if (result->kind == mhx::integers) delete[] static_cast<mhx::Int*>(result->data);
    if (result->kind == mhx::booleans) delete[] static_cast<mhx::Byte*>(result->data);
    result->data = nullptr;
}
