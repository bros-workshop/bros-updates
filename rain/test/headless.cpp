// Test fixture for Aquamarine 0.16. In the child compositor only, select the real
// headless backend and give its GBM allocator a render node. No KMS or parent.
#include <aquamarine/backend/Headless.hpp>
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
