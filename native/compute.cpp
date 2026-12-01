#include <cstddef>
#include <cstdint>
#include <limits>
#include <new>
#include <stdexcept>
#include <vector>

#if defined(_WIN32)
#define MHX_EXPORT __declspec(dllexport)
#else
#define MHX_EXPORT __attribute__((visibility("default")))
#endif

namespace {
using Integer = std::int64_t;
constexpr Integer low = std::numeric_limits<Integer>::min();
constexpr Integer high = std::numeric_limits<Integer>::max();

// Keep in sync with Op in mhx/compute.py. Changing the layout requires a new ABI.
enum Op : int {
    CONST, WIDE, LOAD, SAVE, DROP, NEG, NOT, ADD, SUB, MUL, DIV, MOD,
    EQ, NE, LT, LE, GT, GE, JUMP, JFALSE, JTRUE, LENGTH, BUFFER, GET,
    CHECK_INDEX, PUT, RETURN, MISSING_RETURN
};
enum Status : int {
    OK, OVERFLOW, DIVIDE_ZERO, OUT_OF_BOUNDS, NEGATIVE_LENGTH,
    ALLOCATION_FAILED, NO_RESULT, INVALID_CODE
};

struct Instruction {
    Integer op;
    Integer operand;
};

struct Argument {
    const Integer* array;
    std::size_t length;
    Integer scalar;
};

struct Result {
    Integer value;
    std::size_t ip;
    Integer index;
    std::size_t length;
};

struct Slot {
    Integer scalar = 0;
    const Integer* input = nullptr;
    std::size_t length = 0;
    std::vector<Integer> buffer;
};

bool multiply_overflows(Integer left, Integer right) {
    if (left > 0) {
        return right > high / left || right < low / left;
    }
    if (left < 0) {
        return (right > 0 && left < low / right)
            || (right < 0 && left < high / right);
    }
    return false;
}

Status calculate(Integer& left, Integer right, Integer op) {
    switch (op) {
        case ADD:
            if ((right > 0 && left > high - right) || (right < 0 && left < low - right))
                return OVERFLOW;
            left += right;
            break;
        case SUB:
            if ((right > 0 && left < low + right) || (right < 0 && left > high + right))
                return OVERFLOW;
            left -= right;
            break;
        case MUL:
            if (multiply_overflows(left, right)) return OVERFLOW;
            left *= right;
            break;
        case DIV:
        case MOD: {
            if (right == 0) return DIVIDE_ZERO;
            if (left == low && right == -1) {
                if (op == DIV) return OVERFLOW;
                left = 0;
                break;
            }
            const Integer remainder = left % right;
            const bool adjust = remainder != 0 && ((remainder < 0) != (right < 0));
            left = op == DIV ? left / right - adjust : (adjust ? remainder + right : remainder);
            break;
        }
        case EQ: left = left == right; break;
        case NE: left = left != right; break;
        case LT: left = left < right; break;
        case LE: left = left <= right; break;
        case GT: left = left > right; break;
        case GE: left = left >= right; break;
        default: return INVALID_CODE;
    }
    return OK;
}

bool check_index(Integer index, const Slot& slot, Result& result) {
    if (index >= 0 && static_cast<std::uint64_t>(index) < slot.length) return true;
    result.index = index;
    result.length = slot.length;
    return false;
}
}  // namespace

extern "C" MHX_EXPORT int mhx_abi_version() {
    return 1;
}

// The Python compiler supplies the instruction stream and matching slots.
extern "C" MHX_EXPORT int mhx_execute(
    const Instruction* code, std::size_t count, const Argument* args,
    std::size_t nargs, std::size_t nslots, Result* output
) noexcept {
    Result& result = *output;
    result = {};
    try {
        std::vector<Slot> slots(nslots);
        std::vector<Integer> stack;
        stack.reserve(16);
        for (std::size_t i = 0; i < nargs; ++i) {
            slots[i].scalar = args[i].scalar;
            slots[i].input = args[i].array;
            slots[i].length = args[i].length;
        }
        auto pop = [&]() {
            const auto value = stack.back();
            stack.pop_back();
            return value;
        };
        std::size_t ip = 0;
        while (ip < count) {
            result.ip = ip;
            const auto [op, value] = code[ip++];
            switch (op) {
                case CONST: stack.push_back(value); break;
                case WIDE: return OVERFLOW;
                case LOAD: stack.push_back(slots[value].scalar); break;
                case SAVE: slots[value].scalar = pop(); break;
                case DROP: pop(); break;
                case NEG:
                    if (stack.back() == low) return OVERFLOW;
                    stack.back() = -stack.back();
                    break;
                case NOT: stack.back() = !stack.back(); break;
                case ADD: case SUB: case MUL: case DIV: case MOD:
                case EQ: case NE: case LT: case LE: case GT: case GE: {
                    const auto right = pop();
                    const auto status = calculate(stack.back(), right, op);
                    if (status != OK) return status;
                    break;
                }
                case JUMP: ip = value; break;
                case JFALSE: if (!pop()) ip = value; break;
                case JTRUE: if (pop()) ip = value; break;
                case LENGTH: stack.push_back(static_cast<Integer>(slots[value].length)); break;
                case BUFFER: {
                    const auto fill = pop();
                    const auto length = pop();
                    if (length < 0) return NEGATIVE_LENGTH;
                    auto& slot = slots[value];
                    if (static_cast<std::uint64_t>(length) > slot.buffer.max_size())
                        return ALLOCATION_FAILED;
                    slot.buffer.assign(static_cast<std::size_t>(length), fill);
                    slot.length = slot.buffer.size();
                    break;
                }
                case GET: {
                    const auto index = pop();
                    const auto& slot = slots[value];
                    if (!check_index(index, slot, result)) return OUT_OF_BOUNDS;
                    stack.push_back(slot.input ? slot.input[index] : slot.buffer[index]);
                    break;
                }
                case CHECK_INDEX:
                    if (!check_index(stack.back(), slots[value], result)) return OUT_OF_BOUNDS;
                    break;
                case PUT: {
                    const auto entry = pop();
                    const auto index = pop();
                    slots[value].buffer[index] = entry;
                    break;
                }
                case RETURN: result.value = pop(); return OK;
                case MISSING_RETURN: return NO_RESULT;
                default: return INVALID_CODE;
            }
        }
        return INVALID_CODE;
    } catch (const std::bad_alloc&) {
        return ALLOCATION_FAILED;
    } catch (const std::length_error&) {
        return ALLOCATION_FAILED;
    }
}
