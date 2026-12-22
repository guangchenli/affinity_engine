// Order A: the foreign global-scope header first, then the AffinityEngine SDK.
#include "other.hpp"
#include <affinity_engine/engine.hpp>
#include "checks.hpp"

int checks_a() { return coexist::run_checks("order-a"); }
