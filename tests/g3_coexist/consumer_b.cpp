// Order B: the AffinityEngine SDK first, then the foreign global-scope header.
#include <affinity_engine/engine.hpp>
#include "other.hpp"
#include "checks.hpp"

int checks_a();
int checks_b() { return coexist::run_checks("order-b"); }

int main() {
    const int fa = checks_a();
    const int fb = checks_b();
    std::cout << "coexistence failures: order-a=" << fa << " order-b=" << fb << "\n";
    return (fa == 0 && fb == 0) ? 0 : 1;
}
