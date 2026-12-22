// Golden differential for the M5 G candidate-discovery port.
//
// Replays the frozen Python oracles under
// tests/schema/golden/candidates.json: the byte-exact CPython
// ``random.Random.getrandbits`` sequence (so the C++ fitter samples the *same*
// training/validation vectors as the Python roster) and the structural
// zero-carry bound (carry_bound.py).  The end-to-end roster differential lives
// in tests/schema/test_cpp_candidate_differential.py / scripts/m5_g_candidate_diff.py.
#include "affinity_engine/detail/candidates.hpp"
#include "affinity_engine/detail/io.hpp"
#include "affinity_engine/detail/json.hpp"
#include "affinity_engine/detail/pyrng.hpp"

#include <iostream>
#include <string>
#include <vector>

namespace detail = affinity_engine::detail;
namespace candidates = affinity_engine::detail::candidates;

namespace {
int g_failures = 0;

void check(bool ok, const std::string& message) {
    if (!ok) {
        ++g_failures;
        std::cerr << "FAIL: " << message << '\n';
    }
}

long long as_ll(const detail::Json& value) { return value.as_int().get_si(); }
}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: affinity-candidates-golden candidates.json\n";
        return 2;
    }
    const detail::Json doc = detail::parse_json(detail::read_file(argv[1]));

    for (const detail::Json& item : doc.at("pyrandom").as_array()) {
        const long long seed = as_ll(item.at("seed"));
        const int bits = static_cast<int>(as_ll(item.at("bits")));
        detail::PyRandom rng;
        rng.reseed(static_cast<unsigned long long>(seed));
        std::vector<std::string> got;
        for (const detail::Json& want : item.at("values").as_array())
            got.push_back(rng.getrandbits_mpz(static_cast<unsigned>(bits)).get_str());
        std::size_t index = 0;
        for (const detail::Json& want : item.at("values").as_array()) {
            check(mpz_class(got[index]) == want.as_int(),
                  "pyrandom seed " + std::to_string(seed) + " word " + std::to_string(index));
            ++index;
        }
    }

    for (const detail::Json& item : doc.at("prefix_bound").as_array()) {
        std::vector<candidates::FrontierTerm> terms;
        for (const detail::Json& t : item.at("terms").as_array()) {
            const std::vector<detail::Json>& row = t.as_array();
            terms.push_back({static_cast<int>(as_ll(row[0])), as_ll(row[1]), as_ll(row[2])});
        }
        const int cut = static_cast<int>(as_ll(item.at("cut")));
        check(candidates::prefix_carry_is_zero(terms, cut) == item.at("expected").as_bool(),
              "prefix bound cut " + std::to_string(cut));
    }

    if (g_failures == 0)
        std::cout << "candidate golden: all " << doc.at("pyrandom").as_array().size()
                  << " pyrandom / " << doc.at("prefix_bound").as_array().size()
                  << " prefix-bound cases pass\n";
    return g_failures == 0 ? 0 : 1;
}
