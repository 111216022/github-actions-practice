#pragma once

#include <array>
#include <algorithm>
#include <climits>
#include <cmath>
#include <iomanip>
#include <locale>
#include <sstream>
#include <filesystem>
#include <fstream>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>
#include <nlohmann/json.hpp>
#include <openssl/core_names.h>
#include <openssl/evp.h>
#include <openssl/objects.h>
#include <openssl/pem.h>

struct TestCase {
    std::string id, input, expected;
};

namespace testcase_crypto {
template<typename T, auto Free>
using Handle = std::unique_ptr<T, decltype(Free)>;

inline void require(bool ok) {
    if (!ok) throw std::runtime_error("Decryption failed: invalid key, format or modified ciphertext");
}

// Clean derived secrets on both successful completion and exceptions.
struct Secret {
    std::array<unsigned char, 32> bytes{};
    ~Secret() { OPENSSL_cleanse(bytes.data(), bytes.size()); }
};

inline std::vector<unsigned char> read_binary(const std::filesystem::path& path) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    if (!file) throw std::runtime_error("Cannot read encrypted testcases: " + path.u8string());
    auto size = file.tellg();
    if (size < 0 || size > INT_MAX) throw std::runtime_error("Invalid encrypted testcase file size");
    std::vector<unsigned char> data(static_cast<size_t>(size));
    file.seekg(0);
    if (!data.empty() && !file.read(reinterpret_cast<char*>(data.data()), size))
        throw std::runtime_error("Cannot read encrypted testcases: " + path.u8string());
    return data;
}

inline std::string decrypt(const std::vector<unsigned char>& data, const std::string& secret) {
    constexpr char magic[] = "TESTCASES-ENC-v2";
    constexpr size_t nonce_offset = sizeof(magic);
    constexpr size_t header_size = nonce_offset + 12;
    require(data.size() >= header_size + 16 && data.size() <= INT_MAX);
    require(std::equal(std::begin(magic), std::end(magic), data.begin()));
    std::string hex = secret;
    const auto first = hex.find_first_not_of(" \t\r\n");
    const auto last = hex.find_last_not_of(" \t\r\n");
    require(first != std::string::npos);
    hex = hex.substr(first, last - first + 1);
    require(hex.size() == 64);
    Secret aes_key;
    auto digit = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    for (size_t i = 0; i < 32; ++i) {
        int high = digit(hex[2*i]), low = digit(hex[2*i+1]);
        require(high >= 0 && low >= 0);
        aes_key.bytes[i] = static_cast<unsigned char>((high << 4) | low);
    }

    Handle<EVP_CIPHER_CTX, EVP_CIPHER_CTX_free> cipher(EVP_CIPHER_CTX_new(), EVP_CIPHER_CTX_free);
    require(bool(cipher) && EVP_DecryptInit_ex(cipher.get(), EVP_aes_256_gcm(), nullptr, nullptr, nullptr) == 1 &&
            EVP_CIPHER_CTX_ctrl(cipher.get(), EVP_CTRL_GCM_SET_IVLEN, 12, nullptr) == 1 &&
            EVP_DecryptInit_ex(cipher.get(), nullptr, nullptr, aes_key.bytes.data(), data.data() + nonce_offset) == 1);
    int count = 0;
    require(EVP_DecryptUpdate(cipher.get(), nullptr, &count, data.data(), header_size) == 1);
    size_t ciphertext_size = data.size() - header_size - 16;
    std::string plain(ciphertext_size + 16, '\0');
    auto output = reinterpret_cast<unsigned char*>(plain.data());
    int written = 0;
    bool authenticated = EVP_DecryptUpdate(cipher.get(), output, &written, data.data() + header_size,
                                           static_cast<int>(ciphertext_size)) == 1 &&
        EVP_CIPHER_CTX_ctrl(cipher.get(), EVP_CTRL_GCM_SET_TAG, 16,
                            const_cast<unsigned char*>(data.data() + data.size() - 16)) == 1 &&
        EVP_DecryptFinal_ex(cipher.get(), output + written, &count) == 1;
    if (!authenticated) OPENSSL_cleanse(plain.data(), plain.size());
    require(authenticated); // Never parse or execute unauthenticated plaintext.
    plain.resize(static_cast<size_t>(written + count));
    return plain;
}

inline std::vector<TestCase> parse(const std::string& plain) {
    nlohmann::json document;
    try {
        document = nlohmann::json::parse(plain);
    } catch (const nlohmann::json::exception&) {
        throw std::runtime_error("Invalid testcase JSON");
    }
    if (!document.is_array() || document.empty())
        throw std::runtime_error("Testcases must be a nonempty JSON array");
    std::set<std::string> ids;
    std::vector<TestCase> cases;
    for (const auto& entry : document) {
        if (!entry.is_object() || !entry.contains("id") || !entry["id"].is_string() ||
            !entry.contains("input") || !entry["input"].is_string() ||
            !entry.contains("expected") || !entry["expected"].is_string())
            throw std::runtime_error("Each testcase needs string id, input and expected");
        TestCase item{entry["id"].get<std::string>(), entry["input"].get<std::string>(), entry["expected"].get<std::string>()};
        if (item.id.empty() || !ids.insert(item.id).second)
            throw std::runtime_error("Testcase ids must be nonempty and unique");
        cases.push_back(std::move(item));
    }
    return cases;
}
// Project canonical JSON v1: ASCII strings, sorted keys, binary64 numbers.
inline std::string canonical_json(const nlohmann::json& value) {
    if (value.is_object()) {
        std::string out = "{";
        bool first = true;
        for (auto it = value.begin(); it != value.end(); ++it) {
            if (!first) out += ",";
            first = false;
            out += canonical_json(nlohmann::json(it.key())) + ":" + canonical_json(it.value());
        }
        return out + "}";
    }
    if (value.is_array()) {
        std::string out = "[";
        for (size_t i = 0; i < value.size(); ++i) {
            if (i) out += ",";
            out += canonical_json(value[i]);
        }
        return out + "]";
    }
    if (value.is_number()) {
        double number = value.get<double>();
        if (!std::isfinite(number) || (value.is_number_integer() && std::abs(number) > 9007199254740991.0))
            throw std::runtime_error("Unsupported canonical JSON number");
        if (number == 0) return "0";
        std::ostringstream stream;
        stream.imbue(std::locale::classic());
        stream << std::scientific << std::setprecision(16) << number;
        auto text = stream.str();
        auto exponent = text.find('e');
        return text.substr(0, exponent) + "e" + std::to_string(std::stoi(text.substr(exponent + 1)));
    }
    auto text = value.dump(-1, ' ', true);
    // Python ensure_ascii also escapes DEL (U+007F).
    std::string out;
    for (char c : text) {
        if (c == 127) out += "\\u007f";
        else out += c;
    }
    return out;
}

inline std::string sha256(const std::string& data) {
    unsigned char digest[EVP_MAX_MD_SIZE];
    unsigned int size = 0;
    if (EVP_Digest(data.data(), data.size(), digest, &size, EVP_sha256(), nullptr) != 1)
        throw std::runtime_error("Cannot compute SHA-256");
    std::string hex;
    for (unsigned int i = 0; i < size; ++i) {
        hex += "0123456789abcdef"[digest[i] >> 4];
        hex += "0123456789abcdef"[digest[i] & 15];
    }
    return hex;
}

// ECDSA P-256 / SHA-256; signatures use ASN.1 DER encoded as hexadecimal.
inline std::string sign(const std::string& payload, const std::string& pem) {
    auto check = [](bool ok) { if (!ok) throw std::runtime_error("ECDSA signing failed: expected P-256 private key"); };
    Handle<BIO, BIO_free> bio(BIO_new_mem_buf(pem.data(), static_cast<int>(pem.size())), BIO_free);
    check(bool(bio));
    Handle<EVP_PKEY, EVP_PKEY_free> key(PEM_read_bio_PrivateKey(bio.get(), nullptr, nullptr, nullptr), EVP_PKEY_free);
    check(bool(key) && EVP_PKEY_is_a(key.get(), "EC"));
    char group[80]{};
    size_t length = 0;
    check(EVP_PKEY_get_utf8_string_param(key.get(), OSSL_PKEY_PARAM_GROUP_NAME, group, sizeof(group), &length) == 1);
    check(OBJ_txt2nid(group) == NID_X9_62_prime256v1);
    Handle<EVP_MD_CTX, EVP_MD_CTX_free> ctx(EVP_MD_CTX_new(), EVP_MD_CTX_free);
    check(bool(ctx) && EVP_DigestSignInit(ctx.get(), nullptr, EVP_sha256(), nullptr, key.get()) == 1);
    check(EVP_DigestSignUpdate(ctx.get(), payload.data(), payload.size()) == 1);
    size_t size = 0;
    check(EVP_DigestSignFinal(ctx.get(), nullptr, &size) == 1);
    std::vector<unsigned char> signature(size);
    check(EVP_DigestSignFinal(ctx.get(), signature.data(), &size) == 1);
    std::string hex;
    for (size_t i = 0; i < size; ++i) {
        hex += "0123456789abcdef"[signature[i] >> 4];
        hex += "0123456789abcdef"[signature[i] & 15];
    }
    return hex;
}
} // namespace testcase_crypto
