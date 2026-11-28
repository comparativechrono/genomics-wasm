// Regression for read identities, using function bodies extracted verbatim from
// the pinned Delly source, plus its real patch, by test-delly-identity.py.
#include <boost/functional/hash.hpp>
#include <cstdint>
#include <iostream>
#include <fstream>
#include <iomanip>
#include <stdexcept>
#include <map>
#include <tuple>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

struct bam1_t {
  struct { int32_t tid = 0, mtid = 0; int64_t pos = 0, mpos = 0; uint16_t flag = 0; } core;
  std::string qname;
};
inline char const* bam_get_qname(bam1_t const* rec) { return rec->qname.c_str(); }
constexpr uint16_t BAM_FREAD1 = 64;
#include "identity-functions.h"
#include "merge-cache-key.h"
#include "cnv-functions.h"

uint64_t digest = UINT64_C(14695981039346656037);
uint64_t checks = 0;
void collect(uint64_t value) {
  // Independent byte-wise digest: no size_t or implementation-defined std::hash.
  for (unsigned i = 0; i < 8; ++i) {
    digest ^= (value >> (i * 8)) & 255;
    digest *= UINT64_C(1099511628211);
  }
  ++checks;
}

bool check_name(std::string const& name) {
  bam1_t rec;
  rec.qname = name;
  rec.core.flag = 0;
  auto lr = torali::hash_lr(&rec);
  if (lr != torali::hash_lr(name) || lr != torali::hash_sr(&rec)) return false;
  collect(lr);
  rec.core.flag = BAM_FREAD1;
  auto sr = torali::hash_sr(&rec);
  if (sr != (lr ? lr - 1 : lr)) return false;
  collect(sr);
  for (uint32_t sample : {0u, 1u, 65535u, UINT32_MAX}) {
    auto key = lr;
    assembly_identity_combine(key, sample);
    collect(key);
  }
  for (int64_t pos : {INT64_C(-1), INT64_C(0), INT64_C(2147483648), INT64_C(4294967297)}) {
    rec.core.tid = -1;
    rec.core.mtid = INT32_MAX;
    rec.core.pos = pos;
    rec.core.mpos = INT64_C(1099511627776) + pos;
    auto pair = torali::hash_pair(&rec);
    collect(pair);
    std::swap(rec.core.tid, rec.core.mtid);
    std::swap(rec.core.pos, rec.core.mpos);
    if (pair != torali::hash_pair_mate(&rec)) return false;
  }
  return true;
}

bool check_merge_cache() {
  // Both DNA alleles have std::hash<string> == 379757971 on wasm32 libc++.
  // Cache all other fields identically: only full sequence equality separates
  // their independently computed tract results.
  MergeNode first{100, 132, 32, 3, "GCAGATTTTTTATGATGTGCATTAGTGAATAA"};
  MergeNode second{100, 132, 32, 3, "TGTCCGGCGGGACTCATAATTTCGCATACGTA"};
  std::map<TTractKey, std::pair<int32_t, int32_t>> memo;
  memo.emplace(merge_cache_key(first), std::make_pair(90, 140));
  memo.emplace(merge_cache_key(second), std::make_pair(98, 135));
  return memo.size() == 2 && memo.at(merge_cache_key(first)) == std::make_pair(90, 140)
    && memo.at(merge_cache_key(second)) == std::make_pair(98, 135);
}

// Runtime inputs prevent constant folding of the original undefined cast.
volatile double cnv_means[] = {0.0, 1.0, 1.0075066089630127, 1.25, 1.5,
                              1.9, 2.0, 2.99245548248291, 3.0, 4.1, 8.9};
volatile double cnv_sds[] = {0.025, 0.02648431994020939, 0.1, 0.39, 0.4, 0.5, 1.0, 2.0};

bool check_cnv_density() {
  float gl[10];
  int32_t gq[1];
  int config = 0;
  int32_t qual = torali::_computeCNLs(config, cnv_means[1], cnv_sds[0], gl, gq, 0, 2);
  if (qual != 10012 || gq[0] != 10012) {
    std::cout << "FAIL CNV density QUAL " << qual << " GQ " << gq[0] << '\n';
    return false;
  }
  return true;
}

void cnv_matrix() {
  uint64_t quality_digest = UINT64_C(14695981039346656037);
  unsigned cases = 0;
  std::ofstream results("numeric-results.json");
  results << std::setprecision(17) << "{\"schema\":1,\"cases\":[";
  for (double mean : cnv_means) {
    for (double sd : cnv_sds) {
      for (int refcn = 0; refcn < 10; ++refcn) {
        float gl[10];
        int32_t gq[1];
        int config = 0;
        int32_t qual = torali::_computeCNLs(config, mean, sd, gl, gq, 0, refcn);
        for (int32_t value : {qual, gq[0]}) {
          uint64_t extended = static_cast<uint64_t>(static_cast<int64_t>(value));
          for (unsigned i = 0; i < 8; ++i) {
            quality_digest ^= (extended >> (i * 8)) & 255;
            quality_digest *= UINT64_C(1099511628211);
          }
        }
        if (cases) results << ",";
        results << "[" << mean << "," << sd << "," << refcn << "," << qual << "," << gq[0] << "]";
        ++cases;
      }
    }
  }
  results << "],\"count\":" << cases << ",\"qualityDigest\":\"" << quality_digest << "\"}\n";
  if (!results) throw std::runtime_error("Could not retain CNV matrix results");
}

int main(int argc, char** argv) {
  if (argc == 2 && std::string(argv[1]) == "--cnv-density-control") {
    return check_cnv_density() ? 2 : 1;
  }
  if (argc == 2 && std::string(argv[1]) == "--merge-cache-control") {
    if (!check_merge_cache()) {
      std::cout << "FAIL merge cache collision "
                << std::hash<std::string>()("GCAGATTTTTTATGATGTGCATTAGTGAATAA") << '\n';
      return 1;
    }
    return 2;
  }
  // These distinct names collide in unpatched Boost1.87 wasm32, at 3882504997.
  auto a = torali::hash_lr(std::string("delly-read-10038"));
  auto b = torali::hash_lr(std::string("delly-read-17229"));
  if (a == b) {
    std::cout << "FAIL width collision delly-read-10038 delly-read-17229 " << a << '\n';
    return 1;
  }
  if (!check_merge_cache() || !check_cnv_density()) return 2;
  collect(a); collect(b);
  if (!check_name("delly-read-10038") || !check_name("delly-read-17229")) return 2;
  for (unsigned length = 0; length <= 256; ++length) {
    std::string name;
    for (unsigned j = 0; j < length; ++j) name += static_cast<char>(33 + (j * 37 + length) % 94);
    if (!check_name(name)) return 2;
  }
  // Exercise every tail length after many 8-byte blocks, and UTF-8 bytes.
  for (unsigned length = 4096; length < 4112; ++length)
    if (!check_name(std::string(length, 'T') + "\xc3\xa9")) return 2;
  for (unsigned i = 0; i < 100000; ++i)
    if (!check_name("delly-read-" + std::to_string(i))) return 2;
  std::cout << "PASS " << checks << " identities digest " << digest << '\n';
  cnv_matrix();
}
