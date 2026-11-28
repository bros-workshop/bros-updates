// Check a proposed Customize rule map with the compositor's own parser.
#include "../plugin/rules.hpp"

#include <iostream>
#include <iterator>
#include <string_view>

int main(int argc, char** argv) {
    const std::string rules{std::istreambuf_iterator<char>(std::cin), {}};
    if (argc == 2 && std::string_view(argv[1]) == "--regex") {
        try {
            std::regex compiled(rules, std::regex::ECMAScript | std::regex::optimize);
            return 0;
        } catch (const std::regex_error& e) {
            std::cerr << "invalid exclusion regex: " << e.what() << '\n';
            return 1;
        }
    }
    std::string error;
    hyprdrip::config::parseRules(rules, error);
    std::cerr << error;
    return !error.empty();
}
