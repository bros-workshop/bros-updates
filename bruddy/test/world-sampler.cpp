// Offscreen fixture driver. Input is a synthetic RGBA page, never a desktop buffer.
#include "../src/world-sampler.hpp"
#include "../src/world-interior.hpp"
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string_view>
#include <thread>
#include <vector>

static_assert(!bruddy::speechInputClear(0, false));
static_assert(!bruddy::speechInputClear(9.999, false));
static_assert(bruddy::speechInputClear(10, false));
static_assert(!bruddy::speechInputClear(90, true));

static void checkMargins() {
    bruddy::Scene scene{1260, 639, 72, {}, {}, true};
    bruddy::Margins contrast{};
    std::fill_n(contrast.begin(), 32, 18); // the right side is calmer
    const auto grip = bruddy::sideSpot(contrast, scene, true, true, {});
    assert(grip && grip->x == scene.width && grip->y+36 < scene.height*.75);
    scene.pointer = grip;
    const auto away = bruddy::sideSpot(contrast, scene, true, true, grip);
    assert(away && std::abs(away->y-grip->y) > 100);
    scene.pointer.reset();
    assert(bruddy::sideSpot(contrast, scene, true, true, away) == away);
    scene.caret = bruddy::Point{140, away->y};
    const auto clear = bruddy::sideSpot(contrast, scene, true, true, away);
    assert(clear && std::abs(clear->y-away->y) > 80);
    std::fill_n(contrast.begin()+32, 32, 255);
    const auto left = bruddy::sideSpot(contrast, scene, true, true, {});
    assert(left && left->x == 0);
    assert(!bruddy::sideSpot(contrast, scene, false, true, {}));
    contrast.fill(48);
    scene.workspace = false; // Even busy margins are eligible in generic apps.
    scene.pointer = bruddy::Point{scene.width, 270};
    const auto busy = bruddy::sideSpot(contrast, scene, true, true, {});
    assert(busy && std::abs(scene.caret->y-busy->y) >= 90);
    assert(busy->x == 0 || std::abs(busy->y-270) >= 108);
}

static void checkRepaint() {
    using namespace bruddy;
    Scene scene{1280,720,72,{}, {},true};
    const auto stay=Footprint::trip({200,360},{200,360},72);
    const auto trip=Footprint::trip({200,180},{200,360},72);
    assert(stay.touches(146,260,147,261));  // outermost left pixel
    assert(!stay.touches(0,260,146,261));
    assert(stay.touches(253,385,254,386));  // feet and fringe
    assert(!stay.touches(254,300,255,301));
    WorldMap map;
    Sample before{}, next{};
    assert(map.changed(stay,before.interior,next,scene));
    map.update(before.cells,1.);
    assert(!map.changed(stay,before.interior,next,scene));
    // A full-window commit with new text in the next pane is harmless.
    next.interior[40*lanes+38]=255;
    next.cells[4*columns+9].detail=80;
    assert(!map.changed(stay,before.interior,next,scene));
    next.interior[22*lanes+10]=9;
    assert(!map.changed(stay,before.interior,next,scene));
    assert(map.changed(trip,before.interior,next,scene));
    next.interior[48*lanes+12]=1;
    assert(map.changed(stay,before.interior,next,scene));
    next=before;
    next.cells[4*columns+2].luminance=38;
    assert(map.changed(stay,before.interior,next,scene));
    next=before;
    before.interior[43*lanes+8]=12;
    assert(map.changed(stay,before.interior,next,scene)); // vanished line
    const auto outside=Footprint::trip({-200,100},{-200,100},72);
    assert(map.changed(outside,before.interior,next,scene));
    assert(!map.changed({300,300,410,400},before.interior,next,scene));

    // The two outside strips can both be busy for a moment when a panel
    // closes. An empty line in the conversation is not another strip.
    map.clear();
    Grid edge{};
    for (int y=0; y<rows; ++y) {
        edge[y*columns].detail=90;
        edge[y*columns+columns-1].detail=90;
    }
    map.update(edge,5.);
    assert(!map.place(scene,5.));
    scene.workspace=false;
    assert(map.place(scene,5.));
    scene.workspace=true;
    double waitUntil=0;
    assert(!map.place(scene,5.,0,&waitUntil) && !waitUntil);
    map.update({},6.);
    assert(!map.place(scene,6.1,0,&waitUntil) && std::abs(waitUntil-7.2)<1e-6);
    Grid blink{};
    blink[5*columns+8].luminance=80;
    map.update(blink,6.8);
    assert(!map.place(scene,6.9,0,&waitUntil) && std::abs(waitUntil-7.2)<1e-6);
    const auto restored=map.place(scene,7.3,0,&waitUntil);
    assert(!waitUntil);
    assert(restored && std::min(restored->point.x,scene.width-restored->point.x)<=61);
    map.update(edge,8.);
    assert(!map.place(scene,8.1,0,&waitUntil) && !waitUntil);
}

static void checkGround() {
    using namespace bruddy;
    Scene scene{1280,720,72,{}, {},true};
    Interior cells{};
    Ground ground;
    Home upper{{900,260},400,900,"rail"}, lower{{930,420},500,930,"rail"};
    std::vector<Home> places;
    auto observe=[&](double now, std::vector<Home> next) {
        ground.observe(places,next,scene,now);
        places=std::move(next);
    };
    auto choose=[&](double now, std::optional<Home> current={}) {
        return chooseHome(places,scene,current,false,0,now,&cells);
    };
    // A narrower span cannot inherit an old seat, even though the
    // endpoints still share a height and a window.
    Home west{{180,360},140,220,"column"}, east{{240,360},210,270,"column"};
    assert(!east.supports(west));
    assert(tripRoute(cells,scene,west,east,false)=="hide");
    east.point.y=600;
    assert(tripRoute(cells,scene,west,east,true)=="hide");
    assert(!chooseHome({east},scene,west,false,1,11,&cells));
    observe(10,{upper,lower});
    assert(!choose(10.9));
    auto seat=choose(11);
    assert(seat && seat->point==upper.point);
    upper.point.y-=12;
    observe(12,{upper,lower});
    auto moved=choose(12,seat);
    assert(moved && moved->point==upper.point);
    assert(routeTo(cells,scene,seat,*moved,false)=="ride");
    assert(choose(12.1,moved)->rode==12);
    upper.point.y-=12;
    observe(12.2,{upper,lower});
    auto safe=choose(12.2,moved);
    assert(safe && safe->point.y==420 && safe->point.x==900);
    assert(routeTo(cells,scene,moved,*safe,true)=="drop");
    cells[40*lanes+int(900*lanes/scene.width)]=255;
    assert(tripRoute(cells,scene,moved,*safe,false)=="fold");
    cells.fill(0);
    observe(12.3,{lower});
    assert(choose(12.3,seat)->point==safe->point);
    for (int i=0; i<20; ++i) {
        upper.point.y=240+i%2*8;
        observe(13+i*.1,{upper,lower});
        assert(choose(13+i*.1)->point==lower.point);
        assert(choose(13+i*.1,safe)->point==safe->point);
    }
    assert(choose(17)->point==lower.point);
    assert(choose(21)->point==upper.point);
    assert(choose(21,safe)->point==safe->point);
    assert(!chooseHome({{{900,550},400,900,"bar"}},scene,{},true,0));
    scene.caret=upper.point;
    assert(!ride({upper},scene,*seat,22));
    scene.caret.reset();
    upper.point.y=120;
    seat->point.y=145;
    assert(!ride({upper},scene,*seat,22));
}

int main(int argc, char** argv) {
    checkGround();
    checkRepaint();
    checkMargins();
    if (argc==2 && std::string_view(argv[1])=="--lanes") {
        std::printf("%d\n",int(bruddy::lanes));
        return 0;
    }
    const bool workspace = argc == 2 && std::string_view(argv[1]) == "--workspace";
    const bool scrolling = argc==2 && std::string_view(argv[1])=="--ground";
    bruddy::Ground ground;
    std::vector<bruddy::Home> before;
    const bool furniture = scrolling || (argc==2 && std::string_view(argv[1])=="--interior");
    const bool column = argc==7 && std::string_view(argv[1])=="--column";
    const int w = column ? std::atoi(argv[2]) : furniture ? 1260 : workspace ? 1280 : 640, h = column ? std::atoi(argv[3]) : furniture ? 639 : workspace ? 720 : 360;
    const int logicalW=column ? std::atoi(argv[4]) : w, logicalH=column ? std::atoi(argv[5]) : h;
    const int actor=column ? std::atoi(argv[6]) : 72;
    const auto display = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, nullptr);
    EGLConfig config;
    EGLint count;
    constexpr EGLint attributes[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
                                     EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_NONE};
    constexpr EGLint version[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    if (display == EGL_NO_DISPLAY || !eglInitialize(display, nullptr, nullptr) ||
        !eglBindAPI(EGL_OPENGL_ES_API) || !eglChooseConfig(display, attributes, &config, 1, &count) || count != 1)
        return 1;
    const auto ctx = eglCreateContext(display, config, EGL_NO_CONTEXT, version);
    if (ctx == EGL_NO_CONTEXT || !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx))
        return 2;
    GLuint input;
    glGenTextures(1, &input);
    glBindTexture(GL_TEXTURE_2D, input);
    glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA8, w, h);
    bruddy::Sampler<> sampler;
    bruddy::Sampler<true> fine;
    bruddy::WorldMap map;
    std::vector<uint8_t> pixels(w*h*4);
    std::optional<bruddy::Home> held;
    int frame = 0;
    for (;;) {
        const auto size = std::fread(pixels.data(), 1, pixels.size(), stdin);
        if (!size)
            break;
        if (size != pixels.size())
            return 3;
        glBindTexture(GL_TEXTURE_2D, input);
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        if (argc == 2 && !workspace && !furniture) {
            if (!fine.submit(input, false, {.4f, .4f, .2f, 128.f/h}, true))
                return 6;
            glFlush();
            bruddy::Patch data{};
            const auto timeout = std::chrono::steady_clock::now()+std::chrono::seconds(1);
            while (!fine.take(data, true)) {
                if (!fine.pending() || std::chrono::steady_clock::now() >= timeout)
                    return 7;
                std::this_thread::sleep_for(std::chrono::milliseconds(1));
            }
            if (std::fwrite(data.data(), 1, data.size(), stdout) != data.size())
                return 8;
            continue;
        }
        if (!sampler.submit(input, false, {}, false, (workspace ? 48.f : 60.f)/logicalW, logicalH,logicalW))
            return 4;
        glFlush();
        bruddy::Sample sample{};
        const auto limit = std::chrono::steady_clock::now()+std::chrono::seconds(1);
        while (!sampler.take(sample, true)) {
            if (!sampler.pending() || std::chrono::steady_clock::now() >= limit)
                return 5;
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        if (column) {
            using namespace bruddy;
            Scene scene{double(logicalW),double(logicalH),double(actor),{}, {},true};
            auto places=homes(sample.interior,scene);
            std::erase_if(places,[](const auto& h) { return h.kind!="column"; });
            scene.workspace=false;
            for (const auto& h : homes(sample.interior,scene)) assert(h.kind!="column");
            scene.workspace=true;
            if (places.empty()) { std::puts("none"); continue; }
            Ground stable;
            stable.observe({},places,scene,20);
            auto pick=[&](unsigned visit=0, double now=21.) {
                return chooseHome(places,scene,held,false,visit,now,&sample.interior);
            };
            held.reset();
            assert(!pick(0,20.99));
            for (unsigned visit=0;visit<places.size();++visit) {
                const auto next=pick(visit);
                assert(next && next->kind=="column");
                const auto route=tripRoute(sample.interior,scene,held,*next,visit!=0);
                assert(route==(visit ? "float" : "hide"));
                if (held) {
                    scene.pointer=Point{next->point.x,(held->point.y+next->point.y)/2};
                    assert(routeTo(sample.interior,scene,held,*next,true)=="hide");
                    scene.pointer.reset();
                }
                held=next;
                assert(pick()->point==held->point);
                scene.caret=held->point;
                assert(!pick() || pick()->point!=held->point);
                scene.caret.reset();
                std::printf("camp 1 1 %.2f %.2f column %.2f %.2f %s 0.00|",next->point.x,next->point.y,
                            next->left,next->right,route.data());
            }
            std::puts("");
            continue;
        }
        if (furniture) {
            const bruddy::Scene scene{double(w),double(h),72,{}, {}, true};
            auto places=bruddy::homes(sample.interior,scene);
            if (scrolling) {
                const double now=10+frame++*.2;
                ground.observe(before,places,scene,now);
                const auto next=bruddy::chooseHome(places,scene,held,false,0,now,&sample.interior);
                if (next) {
                    const auto route=bruddy::tripRoute(sample.interior,scene,held,*next,false);
                    std::printf("camp 1 1 %.2f %.2f %s %.2f %.2f %s\n",next->point.x,next->point.y,
                                next->kind.data(),next->left,next->right,route.data());
                } else std::puts("waiting");
                before=std::move(places);
                held=next;
                continue;
            }
            for (auto home : places)
                std::printf("%s %.1f %.1f %.1f %.1f\n",home.kind.data(),home.point.x,home.point.y,home.left,home.right);
            for (const auto& start : places) {
                if (!start.wall || start.kind!="bar") continue;
                for (const auto& end : places) {
                    if (end.kind!="rail" || end.point.y<=start.point.y) continue;
                    if (bruddy::routeTo(sample.interior,scene,start,end,true)=="slide" &&
                        bruddy::routeTo(sample.interior,scene,end,start,true)=="climb_box")
                        std::puts("roundtrip");
                }
            }
            const auto next=bruddy::chooseHome(places,scene,held,false,frame++);
            if (next) {
                const auto route=bruddy::routeTo(sample.interior,scene,held,*next,frame>1);
                std::printf("camp 1 1 %.2f %.2f %s %.2f %.2f %s\n",10+next->point.x,71+next->point.y,
                            next->kind.data(),10+next->left,10+next->right,route.data());
                held=next;
            }
            std::puts("end");
            continue;
        }
        const double now = 20+frame++*.5;
        const auto& data = sample.cells;
        map.update(data, now);
        // This fixture is framed close up in Studio, where the sprite occupies about 90 scene pixels.
        const auto camp = map.place({double(w), double(h), workspace ? 72. : 90., {}, {}, workspace}, now);
        std::printf("%d %d %d ", camp ? int(camp->point.x) : -1, camp ? int(camp->point.y) : -1,
                    camp && camp->walkHere);
        for (size_t i = 0; i < data.size(); ++i)
            std::putchar(map.busy(i, now) ? 'X' : data[i].horizontal > 50 ? '+' : '0'+data[i].luminance/64);
        std::putchar('\n');
    }
    sampler.close();
    fine.close();
    glDeleteTextures(1, &input);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(display, ctx);
    eglTerminate(display);
    return 0;
}
