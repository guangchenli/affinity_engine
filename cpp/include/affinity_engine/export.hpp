#pragma once
// Public symbol visibility (M5 deps phase4).
//
// The library is built with hidden visibility so a self-contained
// libaffinity_engine.so exports only its public API; every public declaration
// carries AE_API to opt back into default visibility.  For the static library
// the marker is harmless.

#if defined(_WIN32) || defined(__CYGWIN__)
#  if defined(AFFINITY_ENGINE_SHARED_EXPORTS)
#    define AE_API __declspec(dllexport)
#  else
#    define AE_API __declspec(dllimport)
#  endif
#elif defined(__GNUC__) && __GNUC__ >= 4
#  define AE_API __attribute__((visibility("default")))
#else
#  define AE_API
#endif
