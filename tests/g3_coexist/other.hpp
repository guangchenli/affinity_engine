// M5 G3: second library with same-named entities in the GLOBAL scope.
#pragma once
#include <string>

struct Engine {
    int tag() const;
};
int search(int x);
std::string read_file(const std::string& path);
