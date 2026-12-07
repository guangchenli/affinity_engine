#include "aiglean/aig.hpp"
#include <fstream>
#include <sstream>
#include <stdexcept>

std::string aiglean::read_file(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read input file");
    std::ostringstream s;
    s << in.rdbuf();
    return s.str();
}
