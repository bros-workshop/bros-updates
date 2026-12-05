#define main cursor_fluid_main
#include "../cursor-fluid.c"
#undef main

#include <assert.h>

int main(void) {
    // Queued motion and the previous anchor must disappear when a game appears mid-stroke.
    struct output output = {
        .active = true, .configured = true, .frame_pending = true,
        .has_last = true, .pending = true, .cur_fps = 20, .frame_no = 7,
    };
    pause_output(&output);
    assert(!output.active && !output.configured && !output.frame_pending);
    assert(!output.has_last && !output.pending);
    assert(output.frame_no == 0 && output.cur_fps == cfg.fps);

    // An already paused output stays idle, even while the pointer moves across it.
    pause_output(&output);
    assert(!output.active && !output.has_last && !output.pending);
    return 0;
}
