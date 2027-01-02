#pragma once
// A fixed native executable can be specialized without invoking a linker.
// On Linux the appended read-only plan is retrieved from /proc/self/exe,
// not from argv or a sidecar. Caller must independently pin final executable.
// A footer authenticates plan integrity, not the executable's code/source.
#include <array>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <openssl/sha.h>
#include <stdexcept>
#include <string>
#include <vector>
namespace glyph_trailer {
struct Content {
 std::vector<unsigned char> plan;
 std::string plan_pin,template_pin;
};
static std::string hex(const unsigned char* p,size_t n){
 static const char* d="0123456789abcdef";std::string s;s.reserve(2*n);
 for(size_t j=0;j<n;j++){s+=d[p[j]>>4];s+=d[p[j]&15];}return s;
}
static Content load(size_t max){
 constexpr size_t footer_size=80;
 std::ifstream f("/proc/self/exe",std::ios::binary|std::ios::ate);if(!f)throw std::runtime_error("cannot read executing artifact");
 auto end=f.tellg();if(end<std::streamoff(footer_size+64))throw std::runtime_error("missing packed plan");
 std::array<unsigned char,footer_size> footer{};
 f.seekg(end-std::streamoff(footer_size));if(!f.read(reinterpret_cast<char*>(footer.data()),footer.size())||std::memcmp(footer.data(),"GLYMAOT1",8))throw std::runtime_error("packed plan footer");
 uint64_t n=0;for(unsigned j=0;j<8;j++)n|=uint64_t(footer[8+j])<<(8*j);
 if(!n||n>max||n>uint64_t(end-std::streamoff(footer_size+64)))throw std::runtime_error("packed plan size");
 Content c;c.plan.resize(n);f.seekg(end-std::streamoff(footer_size+n));
 if(!f.read(reinterpret_cast<char*>(c.plan.data()),n))throw std::runtime_error("packed plan truncated");
 std::array<unsigned char,32> digest{};SHA256_CTX ctx;
 // Use the low-level digest entrypoints to permit linking only the SHA256
 // object from a static libcrypto archive, rather than loading EVP/providers.
 if(SHA256_Init(&ctx)!=1||SHA256_Update(&ctx,c.plan.data(),c.plan.size())!=1||SHA256_Final(digest.data(),&ctx)!=1)throw std::runtime_error("packed plan digest failed");
 if(std::memcmp(digest.data(),footer.data()+16,32))throw std::runtime_error("packed plan hash mismatch");
 c.plan_pin=hex(digest.data(),32);c.template_pin=hex(footer.data()+48,32);return c;
}
}
