// showoff/film/headless.cpp: the film rig's compositor has no parent display at all. Preloaded into the rig's own
// Hyprland only, it makes Aquamarine 0.16 choose its headless backend and gives that backend's allocator a render
// node, so no Wayland session (and no KMS) is involved. Same approach as rain/test/headless.cpp.
#include <aquamarine/backend/Headless.hpp>
#include <cstdlib>
#include <dlfcn.h>
#include <fcntl.h>
using namespace Aquamarine;
using Options = std::vector<SBackendImplementationOptions>;
using Backend = Hyprutils::Memory::CSharedPointer<CBackend>;
Backend CBackend::create(const Options &, const SBackendOptions &opts) {
    auto real = reinterpret_cast<Backend (*)(const Options &, const SBackendOptions &)>(
        dlsym(RTLD_NEXT, "_ZN10Aquamarine8CBackend6createERKSt6vectorINS_"
                         "29SBackendImplementationOptionsESaIS2_EERKNS_15SBackendOptionsE"));
    if (!real)
        std::abort();
    SBackendImplementationOptions headless;
    headless.backendType = AQ_BACKEND_HEADLESS;
    headless.backendRequestMode = AQ_BACKEND_REQUEST_MANDATORY;
    return real({headless}, opts);
}
int CHeadlessBackend::drmFD() {
    static int fd = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
    return fd;
}
int CHeadlessBackend::drmRenderNodeFD() { return drmFD(); }
