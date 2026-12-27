// tools/build/x86_model.h  |  Enforce the native C model in every x64 unit.
//
// Compile only with freestanding Clang. Bind external references locally
// in the static image. See ../../docs/tools/build.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#include <stddef.h>
#include <stdint.h>

static_assert(__CHAR_BIT__ == 8 && (char)-1 < 0);
static_assert(sizeof(short) == 2 && sizeof(int) == 4 && sizeof(long) == 8);
static_assert(sizeof(long long) == 8 && sizeof(void *) == 8);
static_assert(sizeof(float) == 4 && sizeof(double) == 8);
static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__);
static_assert(__SIZEOF_LONG_DOUBLE__ == 16 && __LDBL_MANT_DIG__ == 64);
#define TYPE_IS(T, U) _Generic((T)0, U: 1, default: 0)
static_assert(TYPE_IS(wchar_t, int) && TYPE_IS(ptrdiff_t, long));
static_assert(TYPE_IS(int64_t, long) && TYPE_IS(intptr_t, long) && TYPE_IS(intmax_t, long));
static_assert(TYPE_IS(uint64_t, unsigned long) && TYPE_IS(uintptr_t, unsigned long));
static_assert(TYPE_IS(size_t, unsigned long) && TYPE_IS(uintmax_t, unsigned long));
#undef TYPE_IS

#pragma GCC visibility push(hidden)
