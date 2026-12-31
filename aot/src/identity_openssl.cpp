// OpenSSL 3 provider API. Keep the existing Windows file, public key and wire formats.
#include "identity_openssl.h"

#include <openssl/bn.h>
#include <openssl/core_names.h>
#include <openssl/ec.h>
#include <openssl/evp.h>
#include <openssl/param_build.h>

#include <algorithm>
#include <cstdio>
#include <memory>
#include <string>
#include <unistd.h>

namespace ao2::identity::crypto
{
  namespace
  {
    template <auto Free>
    struct Deleter
    {
      void operator()(auto *ptr) const { Free(ptr); }
    };

    using Key = std::unique_ptr<EVP_PKEY, Deleter<EVP_PKEY_free>>;
    using KeyContext = std::unique_ptr<EVP_PKEY_CTX, Deleter<EVP_PKEY_CTX_free>>;
    using Number = std::unique_ptr<BIGNUM, Deleter<BN_clear_free>>;
    using Digest = std::unique_ptr<EVP_MD_CTX, Deleter<EVP_MD_CTX_free>>;
    using Ecdsa = std::unique_ptr<ECDSA_SIG, Deleter<ECDSA_SIG_free>>;
    Key own;

    // BCRYPT_ECDSA_PRIVATE_P256_MAGIC and cbKey as little-endian DWORDs,
    // followed by the three 32-byte big-endian integers X, Y, d.
    constexpr std::array<unsigned char, 8> kHeader{'E', 'C', 'S', '2', 32, 0, 0, 0};
    constexpr char kPrefix[] = "ao2-identity-p256 ";

    struct Blob
    {
      std::array<unsigned char, 104> bytes{};
      ~Blob() { OPENSSL_cleanse(bytes.data(), bytes.size()); }
    };

    Key Import(const unsigned char *xy, const unsigned char *private_bytes = nullptr)
    {
      std::array<unsigned char, 65> point{4}; // SEC1 uncompressed point
      std::copy_n(xy, 64, point.begin() + 1);
      Number d(private_bytes ? BN_bin2bn(private_bytes, 32, nullptr) : nullptr);
      std::unique_ptr<OSSL_PARAM_BLD, Deleter<OSSL_PARAM_BLD_free>> builder(OSSL_PARAM_BLD_new());
      if (!builder || !OSSL_PARAM_BLD_push_utf8_string(builder.get(), OSSL_PKEY_PARAM_GROUP_NAME, "prime256v1", 0) ||
          !OSSL_PARAM_BLD_push_octet_string(builder.get(), OSSL_PKEY_PARAM_PUB_KEY, point.data(), point.size()) ||
          (private_bytes && (!d || !OSSL_PARAM_BLD_push_BN(builder.get(), OSSL_PKEY_PARAM_PRIV_KEY, d.get()))))
        return {};
      std::unique_ptr<OSSL_PARAM, Deleter<OSSL_PARAM_free>> params(OSSL_PARAM_BLD_to_param(builder.get()));
      KeyContext ctx(EVP_PKEY_CTX_new_from_name(nullptr, "EC", nullptr));
      EVP_PKEY *raw = nullptr;
      if (!params || !ctx || EVP_PKEY_fromdata_init(ctx.get()) <= 0 ||
          EVP_PKEY_fromdata(ctx.get(), &raw, d ? EVP_PKEY_KEYPAIR : EVP_PKEY_PUBLIC_KEY, params.get()) <= 0)
        return {};
      Key key(raw);
      KeyContext check(EVP_PKEY_CTX_new_from_pkey(nullptr, key.get(), nullptr));
      if (!check || EVP_PKEY_public_check(check.get()) != 1 || (d && EVP_PKEY_pairwise_check(check.get()) != 1))
        return {};
      return key;
    }

    bool Export(EVP_PKEY *key, Blob &blob)
    {
      auto &b = blob.bytes;
      std::copy(kHeader.begin(), kHeader.end(), b.begin());
      size_t offset = kHeader.size();
      for (auto name : {OSSL_PKEY_PARAM_EC_PUB_X, OSSL_PKEY_PARAM_EC_PUB_Y, OSSL_PKEY_PARAM_PRIV_KEY})
      {
        BIGNUM *raw = nullptr;
        if (!EVP_PKEY_get_bn_param(key, name, &raw))
          return false;
        Number n(raw);
        if (BN_bn2binpad(n.get(), b.data() + offset, 32) != 32)
          return false;
        offset += 32;
      }
      return true;
    }

    bool Read(const std::filesystem::path &path, Blob &blob)
    {
      std::unique_ptr<FILE, Deleter<std::fclose>> in(std::fopen(path.c_str(), "rb"));
      if (!in)
        return false;
      for (char c : std::string_view(kPrefix))
        if (std::fgetc(in.get()) != c)
          return false;
      for (auto &byte : blob.bytes)
      {
        int hi = OPENSSL_hexchar2int(std::fgetc(in.get()));
        int lo = OPENSSL_hexchar2int(std::fgetc(in.get()));
        if (hi < 0 || lo < 0)
          return false;
        byte = static_cast<unsigned char>(hi * 16 + lo);
      }
      int c = std::fgetc(in.get());
      if (c == '\r')
        c = std::fgetc(in.get());
      if (c == '\n')
        c = std::fgetc(in.get());
      return c == EOF && !std::ferror(in.get()) &&
             std::equal(kHeader.begin(), kHeader.end(), blob.bytes.begin());
    }

    bool Save(const std::filesystem::path &path, const Blob &blob)
    {
      std::error_code ec;
      if (path.has_parent_path())
        std::filesystem::create_directories(path.parent_path(), ec);
      if (ec)
        return false;
      std::string tmp = path.string() + ".XXXXXX";
      int fd = mkstemp(tmp.data()); // owner-only, next to the destination
      if (fd < 0)
        return false;
      bool ok = false;
      if (FILE *f = fdopen(fd, "wb"))
      {
        std::fputs(kPrefix, f);
        for (auto byte : blob.bytes)
          std::fprintf(f, "%02x", static_cast<unsigned>(byte));
        std::fputc('\n', f);
        ok = !std::ferror(f) && std::fflush(f) == 0 && fsync(fd) == 0;
        ok = std::fclose(f) == 0 && ok;
      }
      else
        close(fd);
      // A concurrent first launch must never replace a player's identity.
      ok = ok && ::link(tmp.c_str(), path.c_str()) == 0;
      unlink(tmp.c_str());
      return ok;
    }
  } // namespace

  bool LoadOrCreate(const std::filesystem::path &path, PublicKey &out, bool &loaded)
  {
    Blob blob;
    std::error_code ec;
    loaded = std::filesystem::exists(path, ec);
    if (ec)
      return false;
    Key key;
    if (loaded)
    {
      if (!Read(path, blob))
        return false; // leave a malformed or inaccessible file untouched
      key = Import(blob.bytes.data() + 8, blob.bytes.data() + 72);
      if (!key)
        return false;
    }
    else
    {
      key.reset(EVP_EC_gen("prime256v1"));
      if (!key || !Export(key.get(), blob) || !Save(path, blob))
        return false;
    }
    std::copy_n(blob.bytes.begin() + 8, out.size(), out.begin());
    own = std::move(key);
    return true;
  }

  Signature Sign(std::string_view data)
  {
    Digest ctx(EVP_MD_CTX_new());
    std::array<unsigned char, 72> der{};
    size_t len = der.size();
    if (!own || !ctx || EVP_DigestSignInit(ctx.get(), nullptr, EVP_sha256(), nullptr, own.get()) != 1 ||
        EVP_DigestSign(ctx.get(), der.data(), &len, reinterpret_cast<const unsigned char *>(data.data()), data.size()) != 1)
      return {};
    const unsigned char *p = der.data();
    Ecdsa sig(d2i_ECDSA_SIG(nullptr, &p, len));
    Signature raw{};
    if (!sig || BN_bn2binpad(ECDSA_SIG_get0_r(sig.get()), raw.data(), 32) != 32 ||
        BN_bn2binpad(ECDSA_SIG_get0_s(sig.get()), raw.data() + 32, 32) != 32)
      return {};
    return raw;
  }

  bool Verify(const PublicKey &key, std::string_view data, const Signature &signature)
  {
    Key peer = Import(key.data());
    Number r(BN_bin2bn(signature.data(), 32, nullptr));
    Number s(BN_bin2bn(signature.data() + 32, 32, nullptr));
    Ecdsa sig(ECDSA_SIG_new());
    if (!peer || !r || !s || !sig || !ECDSA_SIG_set0(sig.get(), r.get(), s.get()))
      return false;
    r.release();
    s.release();
    std::array<unsigned char, 72> der{};
    unsigned char *p = der.data();
    int len = i2d_ECDSA_SIG(sig.get(), &p);
    Digest ctx(EVP_MD_CTX_new());
    return len > 0 && ctx && EVP_DigestVerifyInit(ctx.get(), nullptr, EVP_sha256(), nullptr, peer.get()) == 1 &&
           EVP_DigestVerify(ctx.get(), der.data(), len, reinterpret_cast<const unsigned char *>(data.data()), data.size()) == 1;
  }
} // namespace ao2::identity::crypto
