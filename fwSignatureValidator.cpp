

#include <Arduino.h>
#include <AmebaFatFS.h>
extern AmebaFatFS fs;
#include "fwSignatureValidator.h"
#include "fileManager.h"
#include <mbedtls/sha256.h>
#include <mbedtls/ecdsa.h>
#include <mbedtls/ecp.h>
#include <mbedtls/platform.h>

extern const char* rootPath;
// Example: SHA256 signature validation for OTA firmware
// You may need to adapt this to your actual crypto/signature library and public key

// Replace with your actual public key or signature verification method
const char* OTA_PUBLIC_KEY = "-----BEGIN PUBLIC KEY-----MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAESCbPLcoEsf0GWHBGFXQvMo9SMf/frwlRI5bArviBAn/CtOShiFUJt5VU4/aQAlxRcU0tOwuYEFhUWlYBCPNj1g==-----END PUBLIC KEY-----\n";


// Path to the OTA firmware and its signature file
const char* OTA_FW_PATH = "ota.bin";
const char* OTA_SIG_PATH = "ota.sig";


// Reads a file into a buffer. Returns length, or -1 on error.
int readFileToBuffer(const char* path, uint8_t** outBuf) {
    File file = fs.open(path);
    if (!file) return -1;
    int size = file.size();
    if (size <= 0) { file.close(); return -1; }
    *outBuf = (uint8_t*)malloc(size);
    if (!*outBuf) { file.close(); return -1; }
    int readLen = file.read(*outBuf, size);
    file.close();
    if (readLen != size) { free(*outBuf); *outBuf = nullptr; return -1; }
    return size;
}

// Validates the digital signature of the OTA firmware

// Validate OTA firmware using SHA256 and ECDSA (P-256)
bool validateOTAFirmwareSignature() {
    uint8_t* fwBuf = nullptr;
    uint8_t* sigBuf = nullptr;
    bool valid = false;

    // Build full firmware path with rootPath
    char fwFullPath[256];
    snprintf(fwFullPath, sizeof(fwFullPath), "%s/%s", rootPath, OTA_FW_PATH);
    char sigFullPath[256];
    snprintf(sigFullPath, sizeof(sigFullPath), "%s/%s", rootPath, OTA_SIG_PATH);

    int fwLen = readFileToBuffer(fwFullPath, &fwBuf);
    int sigLen = readFileToBuffer(sigFullPath, &sigBuf);
    if (fwLen <= 0 || sigLen <= 0) {
        if (fwBuf) free(fwBuf);
        if (sigBuf) free(sigBuf);
        Serial.println("OTA FW or signature file missing or invalid");
        return false;
    }

    // Compute SHA256 hash of firmware
    uint8_t hash[32];
    mbedtls_sha256_context sha_ctx;
    mbedtls_sha256_init(&sha_ctx);
    mbedtls_sha256_starts_ret(&sha_ctx, 0); // 0 = SHA-256, not SHA-224
    mbedtls_sha256_update_ret(&sha_ctx, fwBuf, fwLen);
    mbedtls_sha256_finish_ret(&sha_ctx, hash);
    mbedtls_sha256_free(&sha_ctx);

    // Prepare ECDSA public key
    mbedtls_ecdsa_context ecdsa;
    mbedtls_ecdsa_init(&ecdsa);
    int ret = mbedtls_ecp_group_load(&ecdsa.grp, MBEDTLS_ECP_DP_SECP256R1);
    if (ret != 0) {
        Serial.println("ECDSA group load failed");
    } else {
        // Load public key (X, Y)
        ret = mbedtls_mpi_read_binary(&ecdsa.Q.X, OTA_ECDSA_PUBKEY, 32);
        ret |= mbedtls_mpi_read_binary(&ecdsa.Q.Y, OTA_ECDSA_PUBKEY + 32, 32);
        ret |= mbedtls_mpi_lset(&ecdsa.Q.Z, 1);
        if (ret != 0) {
            Serial.println("ECDSA public key load failed");
        } else {
            // Signature is expected to be in ASN.1 DER format (or raw r||s, adapt as needed)
            ret = mbedtls_ecdsa_read_signature(&ecdsa, hash, sizeof(hash), sigBuf, sigLen);
            if (ret == 0) {
                Serial.println("OTA firmware signature validation PASSED");
                valid = true;
            } else {
                Serial.println("OTA firmware signature validation FAILED");
                valid = false;
            }
        }
    }
    mbedtls_ecdsa_free(&ecdsa);
    free(fwBuf);
    free(sigBuf);
    return valid;
}
