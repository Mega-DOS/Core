// test/guest/x86_64/abi/exchange.c  |  Independent native witnesses for Q35.
//
// A raw GO test supplies assembly callers and synthetic Microsoft services.
// No boot service is live. See ../../../../docs/test/regression.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

long from_assembly(long, long, long, long, long, long, long, long, long);

long from_c(long a, long b, long c, long d, long e, long f, long g, long h, long i) {
    if (a != 1 || b != 2 || c != 3 || d != 4 || e != 5 || f != 6 || g != 7
        || h != 8 || i != 0x100000009L) return 0;
    return from_assembly(i, h, g, f, e, d, c, b, a);
}

void clobber_vectors(void);
long firmware_map(long, long, long, long, long);
long firmware_blt(long, long, long, long, long, long, long, long, long, long);

// Use the real inbound adapter as a returning two-argument EFI callback.
long efi_main(long image, long table) {
    clobber_vectors();
    if (image != 11 || firmware_map(1, 2, 3, 4, 0x100000005L) != 5) return 0;
    return firmware_blt(table, 2, 3, 4, 5, 6, 7, 8, 9, 10);
}
