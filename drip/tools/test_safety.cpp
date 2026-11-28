// Unit test for plugin/safety.cpp (HyprBro plugin safety gate + sentinel), runs WITHOUT Hyprland.
// Built + run by tools/run_tests.sh. safety.cpp is compiled with -DHBSAFETY_UNIT_TEST, so it expects both
// hash functions from us: "server" = the running Hyprland, "client" = the headers this .so was built with.
//
//   test_safety versions          - versionAllowed() table test (server hash == client hash)
//   test_safety abi-mismatch      - server hash differs -> must refuse with a reason
//   test_safety sentinel-hold F [S] - prints the sentinel state, then exits normally (destructor must disarm)
//   test_safety sentinel-crash    - abort()s like Hyprland's crash handler (sentinel line must stay)
//   test_safety sentinel-peer F   - like sentinel-hold, but first appends a line for ANOTHER plugin of this same
//                                   process (same key, other .so): our clean exit must keep that line
#include "safety.hpp"

#include <hyprland/src/version.h>

#include <unistd.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

static const std::string g_clientHash = std::string(GIT_COMMIT_HASH) + "_aq_0.16_hu_0.14_hg_0.6_hc_0.1_hlg_0.6";
static std::string       g_serverHash = "UNSET";
extern "C" const char*   __hyprland_api_get_hash() {
    return g_serverHash.c_str();
}
extern "C" const char* __hyprland_api_get_client_hash() {
    return g_clientHash.c_str();
}

static int g_fail = 0;
static void expect(const std::string& ver, bool want, const char* note) {
    std::string why;
    const bool  got = hbsafety::versionAllowed(ver, why);
    std::printf("%-6s versionAllowed(\"%s\") = %s%s%s   [%s]\n", got == want ? "ok" : "FAIL", ver.c_str(), got ? "true" : "false", why.empty() ? "" : "  why: ",
                why.c_str(), note);
    if (got != want || (!got && why.empty()))
        ++g_fail;
}

int main(int argc, char** argv) {
    const std::string mode = argc > 1 ? argv[1] : "versions";
    g_serverHash           = g_clientHash; // "running Hyprland == headers"

    if (mode == "versions") {
        expect("v0.57.2", true, "tag format of the CachyOS package");
        expect("0.57.2", true, "plain version (hl.version() format)");
        expect("v0.57.0", true, "older 0.57 patch");
        expect("v0.57.9", true, "future 0.57 patch fixes itself");
        expect("v0.57.2-14-gdeadbee", true, "git describe suffix");
        expect(" v0.57.3 ", true, "whitespace");
        expect("0.57", true, "major.minor only");
        expect("v0.58.0", false, "next feature release: not tested yet");
        expect("v0.56.1", false, "older feature release");
        expect("v1.57.2", false, "other major");
        expect("0.5", false, "different minor");
        expect("garbage", true, "unparseable but ABI matches -> falls back to headers' GIT_TAG");
        expect("", true, "empty tag (non-git build) + ABI match -> GIT_TAG fallback");
        g_serverHash = "deadbeef_aq_0.16_hu_0.14_hg_0.6_hc_0.1_hlg_0.6";
        expect("", false, "empty tag + ABI mismatch -> refuse");
        std::printf("%s (%d failure%s)\n", g_fail ? "SAFETY VERSION TEST FAILED" : "SAFETY VERSION TEST PASSED", g_fail, g_fail == 1 ? "" : "s");
        return g_fail ? 1 : 0;
    }
    if (mode == "abi-mismatch") {
        g_serverHash = std::string("0000000000000000000000000000000000000000") + "_aq_0.16_hu_0.14_hg_0.6_hc_0.1_hlg_0.6";
        expect("v0.57.2", false, "allowed version but .so built for another Hyprland build");
        g_serverHash = "";
        expect("v0.57.2", false, "server hash empty");
        g_serverHash = "x";
        expect("v0.58.0", false, "both problems: reason lists both");
        std::printf("%s\n", g_fail ? "SAFETY ABI TEST FAILED" : "SAFETY ABI TEST PASSED");
        return g_fail ? 1 : 0;
    }
    if (mode == "sentinel-hold" && argc > 2) {
        // Print the armed file as seen while "loaded" (constructor already ran before main).
        FILE* f = std::fopen(argv[2], "r");
        char  line[512];
        int   n = 0;
        while (f && std::fgets(line, sizeof line, f)) {
            std::printf("armed-line: %s", line);
            ++n;
        }
        if (f)
            std::fclose(f);
        std::printf("armed-lines-while-loaded=%d pid=%d\n", n, (int)getpid());
        std::fflush(stdout);
        if (argc > 3)
            sleep((unsigned)std::atoi(argv[3])); // keep "loaded" so another process can inspect it
        return 0; // normal exit -> static destructor -> disarm
    }
    if (mode == "sentinel-peer" && argc > 2) {
        FILE* f = std::fopen(argv[2], "r");
        char  line[512] = {0};
        if (!f || !std::fgets(line, sizeof line, f)) {
            std::printf("no armed line\n");
            return 3;
        }
        std::fclose(f);
        // key = first three fields of our own line
        std::string l(line), key;
        int         spaces = 0;
        for (char c : l) {
            if (c == ' ' && ++spaces == 3)
                break;
            key += c;
        }
        FILE* a = std::fopen(argv[2], "a");
        std::fprintf(a, "%s 1700000000 /home/x/.local/lib/hyprbro/kickflip/hypr-kickflip-abc.so\n", key.c_str());
        std::fclose(a);
        std::printf("peer-added key=%s\n", key.c_str());
        return 0; // normal exit -> our destructor must remove only our own line
    }
    if (mode == "sentinel-crash") {
        std::printf("simulating a crash (abort) pid=%d\n", (int)getpid());
        std::fflush(stdout);
        std::abort();
    }
    std::fprintf(stderr, "unknown mode\n");
    return 2;
}
