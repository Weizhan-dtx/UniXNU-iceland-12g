// SPDX-License-Identifier: BSD-2-Clause-Patent
// Weak ML-KEM/Kyber KEM fallback stubs for linking KeyStoreStandIn into XNU when kernel corecrypto
// does not export cckem_* symbols. Strong corecrypto symbols (if linked) always override these weak ones.
// Every operation fails immediately with an error before touching caller buffers; App Store / Anisette
// provisioning uses P-256 (ccec_*) and never enters KEM paths.
#include <stddef.h>
#include <stdint.h>

extern "C" {
struct cckem_info;
struct ccrng_state;
struct cckem_full_ctx { const struct cckem_info *info; };
struct cckem_pub_ctx { const struct cckem_info *info; };
using cckem_full_ctx_t = struct cckem_full_ctx *;
using cckem_pub_ctx_t = struct cckem_pub_ctx *;

__attribute__((weak)) const struct cckem_info *cckem_kyber768(void) { return nullptr; }
__attribute__((weak)) const struct cckem_info *cckem_kyber1024(void) { return nullptr; }
__attribute__((weak)) const struct cckem_info *cckem_mlkem768(void) { return nullptr; }
__attribute__((weak)) const struct cckem_info *cckem_mlkem1024(void) { return nullptr; }
__attribute__((weak)) size_t cckem_sizeof_full_ctx(const struct cckem_info *) { return 65536; }
__attribute__((weak)) size_t cckem_sizeof_pub_ctx(const struct cckem_info *) { return 16384; }
__attribute__((weak)) void cckem_full_ctx_init(cckem_full_ctx_t, const struct cckem_info *) {}
__attribute__((weak)) void cckem_pub_ctx_init(cckem_pub_ctx_t, const struct cckem_info *) {}
__attribute__((weak)) cckem_pub_ctx_t cckem_public_ctx(cckem_full_ctx_t ctx) { return reinterpret_cast<cckem_pub_ctx_t>(ctx); }
__attribute__((weak)) int cckem_generate_key(cckem_full_ctx_t, struct ccrng_state *) { return -1; }
__attribute__((weak)) int cckem_encapsulate(const cckem_pub_ctx_t, size_t, uint8_t *, size_t, uint8_t *, struct ccrng_state *) { return -1; }
__attribute__((weak)) int cckem_decapsulate(const cckem_full_ctx_t, size_t, const uint8_t *, size_t, uint8_t *) { return -1; }
__attribute__((weak)) int cckem_export_pubkey(const cckem_pub_ctx_t, size_t *, uint8_t *) { return -1; }
__attribute__((weak)) int cckem_export_privkey(const cckem_full_ctx_t, size_t *, uint8_t *) { return -1; }
__attribute__((weak)) int cckem_import_privkey(const struct cckem_info *, size_t, const uint8_t *, cckem_full_ctx_t) { return -1; }
__attribute__((weak)) int cckem_import_pubkey(const struct cckem_info *, size_t, const uint8_t *, cckem_pub_ctx_t) { return -1; }
__attribute__((weak)) size_t cckem_encapsulated_key_nbytes_info(const struct cckem_info *) { return 0; }
__attribute__((weak)) size_t cckem_shared_key_nbytes_info(const struct cckem_info *) { return 0; }
__attribute__((weak)) size_t cckem_pubkey_nbytes_info(const struct cckem_info *) { return 0; }
__attribute__((weak)) size_t cckem_privkey_nbytes_info(const struct cckem_info *) { return 0; }
}
