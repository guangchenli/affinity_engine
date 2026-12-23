// carry_recovery.py helpers: merge the checked edge/refinement/index states,
// probe the next column cuts to bracket, and relax a deep exact candidate into a
// width-one interval.  The full recovery loop is driven by the caller (run.cpp);
// the LP-dependent bracket fitter (find_bracket.py) stays in Python behind the
// front end (M5 plan P1.1).
#include "affinity_engine/detail/search.hpp"

#include "affinity_engine/detail/io.hpp"

#include <algorithm>
#include <map>
#include <set>

namespace affinity_engine::detail::search {
namespace {

Carry state_of(const Json& record) {
    Carry carry = Carry::from_record(record);
    const Json* width = record.find("width");
    if (width && !width->is_null()) carry.width = static_cast<int>(width->as_int().get_si());
    carry.cut = static_cast<int>(record.at("cut").as_int().get_si());
    carry.offset = record.at("offset").as_int();
    carry.terms.clear();
    for (const Json& term : record.at("terms").as_array())
        carry.terms[term.as_array()[0].as_int().get_si()] = term.as_array()[1].as_int();
    return carry;
}

}  // namespace

std::vector<Carry> merge_receipts(const std::filesystem::path& edges,
                                  const std::filesystem::path& tail,
                                  const std::filesystem::path& endpoint) {
    Json direct = parse_json(read_file(edges / "index.json"), true);
    Json joined = parse_json(read_file(tail / "index.json"), true);
    // Preserve insertion order (Python's dict): direct states, then any new
    // tail states, then endpoint destinations (carry_recovery.py:18-30).
    std::vector<std::pair<std::string, Json>> states;
    std::set<std::string> seen_states;
    auto add_state = [&](const std::string& key, const Json& record) {
        if (seen_states.insert(key).second) states.emplace_back(key, record);
    };
    for (const Json& record : direct.at("verified_up_to_screen_only").as_array())
        add_state(state_of(record).key(), record);
    for (const Json& record : joined.at("verified_up_to_screen_only").as_array())
        add_state(state_of(record).key(), record);
    std::vector<Json> bridges = joined.at("refinements_and_tail_edges").as_array();
    std::set<std::string> recorded;
    for (const Json& record : bridges)
        if (record.find("src") && !record.at("src").is_null())
            recorded.insert(record.at("path").as_string());
    if (std::filesystem::exists(endpoint / "index.json")) {
        const Json endpoint_index = parse_json(read_file(endpoint / "index.json"), true);
        for (const Json& receipt : endpoint_index.at("attempts").as_array()) {
            if (receipt.at("status").as_string() != "screened") continue;
            if (recorded.count(receipt.at("path").as_string())) continue;
            const Carry dest = state_of(receipt.at("dst"));
            const std::string key = dest.key();
            if (!seen_states.count(key)) {
                const Json& dst = receipt.at("dst");
                std::vector<std::pair<std::string, Json>> members;
                for (const auto& [k, v] : dst.members()) members.emplace_back(k, v);
                members.emplace_back("path", Json::string((endpoint / receipt.at("path").as_string()).string()));
                add_state(key, Json::object(std::move(members)));
            }
            bridges.push_back(receipt);
        }
    }

    std::vector<Json> checked;
    std::vector<Carry> carries;
    for (const auto& [key, record] : states) {
        checked.push_back(record);
        carries.push_back(state_of(record));
    }
    std::vector<std::pair<std::string, Json>> direct_doc;
    for (const auto& [k, v] : direct.members())
        if (k != "verified_up_to_screen_only") direct_doc.emplace_back(k, v);
    direct_doc.emplace_back("verified_up_to_screen_only", Json::array(checked));
    save_json(edges / "index.json", Json::object(std::move(direct_doc)));
    std::vector<std::pair<std::string, Json>> joined_doc;
    for (const auto& [k, v] : joined.members())
        if (k != "verified_up_to_screen_only" && k != "refinements_and_tail_edges")
            joined_doc.emplace_back(k, v);
    // Audit H3: the appended endpoint bridges must be written back with the tail
    // index.  The previous writeback replaced only the state array, silently
    // dropping ``refinements_and_tail_edges`` that ``receipt_route`` reads.
    joined_doc.emplace_back("refinements_and_tail_edges", Json::array(bridges));
    joined_doc.emplace_back("verified_up_to_screen_only", Json::array(checked));
    save_json(tail / "index.json", Json::object(std::move(joined_doc)));
    return carries;
}

std::vector<int> probe_cuts(const std::vector<Carry>& states, int target,
                            const std::set<int>& probed) {
    int high = 0;
    for (const Carry& state : states) high = std::max(high, state.cut);
    const int stop = std::min(high + MAX_EDGE_WINDOW, target);
    std::set<int> known = probed;
    for (const Carry& state : states) known.insert(state.cut);
    std::vector<int> nearby;
    for (int cut = high + 2; cut <= stop; cut += 2) nearby.push_back(cut);
    for (int cut = high + 1; cut <= stop; cut += 2) nearby.push_back(cut);
    std::vector<int> out;
    for (int cut : nearby)
        if (!known.count(cut) && static_cast<int>(out.size()) < MAX_EDGE_WINDOW / 2) out.push_back(cut);
    return out;
}

std::vector<Json> relax_exact_candidates(unsigned n, const std::vector<Pair>& gates,
                                         const std::vector<Json>& exact,
                                         const std::vector<Carry>& states) {
    int high = 0;
    for (const Carry& state : states) high = std::max(high, state.cut);
    bool any_in_window = false;
    for (const Json& row : exact) {
        const int cut = static_cast<int>(row.at("cut").as_int().get_si());
        if (high < cut && cut <= high + MAX_REFINEMENT_WINDOW) { any_in_window = true; break; }
    }
    if (!any_in_window) return {};

    std::vector<Json> candidates;
    for (const Json& row : exact) {
        const int cut = static_cast<int>(row.at("cut").as_int().get_si());
        if (cut <= high) continue;
        long long best_lit = 0;
        Int best_coef = 0;
        std::size_t best_cone = 0;
        bool found = false;
        for (const Json& term : row.at("terms").as_array()) {
            const long long lit = term.as_array()[0].as_int().get_si();
            const Int coef = term.as_array()[1].as_int();
            Int magnitude = coef < 0 ? -coef : coef;
            const unsigned node = static_cast<unsigned>(lit >> 1);
            if (magnitude != 1 || node <= n || node > n + gates.size()) continue;
            const std::size_t cone = aig::cone(gates, n, static_cast<aig::Lit>(lit)).size();
            if (!found || cone > best_cone || (cone == best_cone && lit > best_lit)) {
                found = true; best_cone = cone; best_lit = lit; best_coef = coef;
            }
        }
        if (!found) continue;
        std::vector<Json> terms;
        for (const Json& term : row.at("terms").as_array())
            if (term.as_array()[0].as_int().get_si() != best_lit) terms.push_back(term);
        const Int offset = row.at("offset").as_int() +
                           (best_coef < 0 ? best_coef : Int(0));  // + min(0, coef)
        std::vector<std::pair<std::string, Json>> members;
        members.emplace_back("cut", Json::integer(cut));
        members.emplace_back("offset", Json::integer(offset));
        members.emplace_back("terms", Json::array(std::move(terms)));
        members.emplace_back("bracket_only", Json::boolean(true));
        members.emplace_back("relaxed_from_exact", Json::integer(best_lit));
        candidates.push_back(Json::object(std::move(members)));
    }
    return candidates;
}

}  // namespace affinity_engine::detail::search
