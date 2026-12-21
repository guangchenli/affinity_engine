#pragma once
// AffinityEngine public library: version and build metadata.
//
// Public headers never introduce names into the global scope.  Every project
// macro carries the AFFINITY_ENGINE_ prefix (M5 P1.3).

#define AFFINITY_ENGINE_VERSION_MAJOR 0
#define AFFINITY_ENGINE_VERSION_MINOR 1
#define AFFINITY_ENGINE_VERSION_PATCH 0

#define AFFINITY_ENGINE_VERSION_STRING "0.1.0"

// Names of the Lean entry modules.  The library generates proof sources; the
// Lean-side naming (AffinityEngine.*) is preserved verbatim (M5 P1.3).
#define AFFINITY_ENGINE_LEAN_ROOT_NAMESPACE "AffinityEngine"
#define AFFINITY_ENGINE_LEAN_MULT_THEOREM "AffinityEngine.End2End.mult"
#define AFFINITY_ENGINE_LEAN_MAC_THEOREM "AffinityEngine.End2End.mac"
