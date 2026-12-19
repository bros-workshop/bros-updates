#pragma once
#include "world-map.hpp"
#include <string_view>
#include <vector>

namespace bruddy {
// Only contacts survive classification. No color, text or window contents
// enter the controller. Left and right are safe body centers on this run.
struct Home {
    Point point;
    double left, right;
    std::string_view kind;
    double wall = 0, gap = 0;
    double since = 0, ready = 0, rode = -10;
    bool riding = false;

    bool supports(const Home& old) const {
        return kind==old.kind && left<=old.point.x && old.point.x<=right &&
               gap==old.gap;
    }

    bool near(const Scene& scene, double from) const {
        const auto guard = [&](const auto& p) {
            const double r = scene.actor;
            return p && p->x >= std::min(from,point.x)-1.6*r && p->x <= std::max(from,point.x)+1.6*r &&
                   p->y >= point.y-1.9*r && p->y <= point.y+(kind=="bar" ? 1.65 : .97)*r;
        };
        return guard(scene.pointer) || guard(scene.caret);
    }
};

// Find the blank run between the timeline (possibly following navigation)
// and the conversation. Project all occupied bands, including the composer,
// onto x. A single control costs its whole lane. Neither panel width nor the
// position of the window on an output enters this calculation.
inline std::vector<Home> columnHomes(const Interior& cells, const Scene& scene) {
    std::vector<Home> out;
    const double dx=scene.width/lanes, r=scene.actor, pad=.75*r+3;
    const int top=int(std::ceil(.10*scene.height/pitch));
    const int bottom=int(std::floor(.98*scene.height/pitch));
    if (!scene.workspace || scene.height>bands*pitch || dx>r || (bottom-top)*pitch<4*r) return out;
    std::array<int,lanes> above{}, below{};
    for (int y=top; y<bottom; ++y) {
        auto& hits=y*pitch<scene.height*.74 ? above : below;
        for (int x=0; x<lanes; ++x)
            hits[x]+=cells[y*lanes+x]!=0;
    }
    const auto clear=[&](int x) { return !above[x] && !below[x]; };
    for (int x=1; x<lanes/2;) {
        if (!clear(x) || clear(x-1) || above[x-1]<2) { ++x; continue; }
        const int a=x;
        while (x<lanes && clear(x)) ++x;
        const double left=a*dx+pad, right=x*dx-pad;
        if (left>right || x>=lanes/2) continue;
        // Require detail beside the column in both the conversation and
        // its footer, with a broad span beyond. Skip holes inside a list.
        if (above[x]+above[x+1]<2 || below[x]+below[x+1]<2) continue;
        int wide=0;
        for (int i=x; i<x+lanes/4; ++i) wide+=below[i]>0;
        if (wide<lanes/4-1) continue;
        const double first=top*pitch+std::ceil(r*1.42)+3, last=bottom*pitch-6;
        for (double depth : {.60,.18,.96,.40,.78,.02})
            out.push_back({{(left+right)/2,std::round(first+depth*(last-first))},left,right,"column"});
        break;
    }
    return out;
}

inline std::vector<Home> homes(const Interior& cells, const Scene& scene) {
    const double dx = scene.width/lanes, r = scene.actor, pad = r*.75+3;
    const int height = int(scene.height/pitch);
    auto out=columnHomes(cells,scene);
    if (!out.empty()) return out;
    if (height < 2 || height > bands || dx > r || scene.width < 3*r) return out;
    const auto at = [&](int x, int y) { return cells[y*lanes+x]; };
    const int head = int(std::ceil(r*1.30/pitch)), legs = int(std::ceil(r*.36/pitch));
    std::array<int, lanes> quiet{};
    for (int y=0; y<height; ++y) {
        for (int x=0; x<lanes;) {
            const int mark = at(x,y);
            if (!mark || mark>16 || y+legs+1>=height || quiet[x]<head) { ++x; continue; }
            const int a=x;
            const auto clear = [&](int i) {
                if (at(i,y)!=mark || quiet[i]<head) return false;
                for (int j=1; j<=legs+1; ++j) {
                    // A line in row seven returns to the background on the next band.
                    const auto below=at(i,y+j);
                    if (below && !(j==1 && (mark-1)%8>=6 && below<=16)) return false;
                }
                return true;
            };
            double gap=0;
            while (x<lanes) {
                if (clear(x)) { ++x; continue; }
                if (gap || x==a || x+1>=lanes || !clear(x+1) || at(x,y) || quiet[x]<head ||
                    (x-a)*dx<r*1.6 || dx>r*.65) break;
                gap=(x+.5)*dx;
                ++x;
            }
            if (x==a) { ++x; continue; }
            const double left=a*dx+pad, right=x*dx-pad, top=y*pitch+(mark-1)%8;
            if (right<left || top>scene.height-r*.5) continue;
            const bool bar=mark>8 || top>scene.height*.76;
            if (gap && (right-gap<r || gap-left<r)) continue;
            Home spot{{right,top},left,right,bar ? "bar" : "rail"};
            spot.gap=gap;
            if (x<lanes && y+legs+2<height) {
                const auto side=at(x,y+1);
                if (side>=32 && side<=96 && side==at(x,y+2) && side==at(x,y+3))
                    spot.wall=std::floor(x*dx)+side-32;
            }
            out.push_back(spot);
        }
        for (int x=0; x<lanes; ++x)
            quiet[x] = at(x,y) ? 0 : quiet[x]+1;
        // Only keep the floor of each broad, uninterrupted empty room.
        if (y>height*.74) continue;
        const int tall=int(std::ceil(2.4*r/pitch));
        for (int x=0; x<lanes;) {
            if (quiet[x]<tall) { ++x; continue; }
            const int a=x;
            bool closes=false;
            while (x<lanes && quiet[x]>=tall) {
                closes |= at(x,y+1)!=0;
                ++x;
            }
            if (!closes || (x-a)*dx<3*r) continue;
            out.push_back({{(x+a)*dx/2,(y+1)*pitch-r*.32},a*dx+pad,x*dx-pad,"room"});
        }
    }
    return out;
}

// Keep only times, in window-local cells. A disappearing line can come
// back a few frames later as a different kind of contact (including a room).
struct Ground {
    std::array<double, columns*rows> restless{};

    void observe(const std::vector<Home>& old, std::vector<Home>& next, const Scene& scene, double now) {
        const auto cell = [&](Point p) {
            // Older lines can lie outside a window that has since shrunk.
            return std::clamp(int(p.y*rows/scene.height),0,rows-1)*columns+
                   std::clamp(int(p.x*columns/scene.width),0,columns-1);
        };
        const auto matches = [](const Home& a, const Home& b) {
            return a.kind==b.kind && a.point.y==b.point.y && a.left==b.left &&
                   a.right==b.right && a.gap==b.gap;
        };
        for (const auto& h : old) {
            if (std::ranges::none_of(next, [&](const Home& n) { return matches(h,n); })) {
                const int last = cell({h.right,h.point.y});
                for (int i=cell({h.left,h.point.y}); i<=last; ++i)
                    restless[i]=now+5;
            }
        }
        for (auto& h : next) {
            const auto prev=std::ranges::find_if(old, [&](const Home& o) { return matches(h,o); });
            h.since=prev==old.end() ? now : prev->since;
            h.ready=h.since+1;
            const int last=cell({h.right,h.point.y});
            for (int i=cell({h.left,h.point.y}); i<=last; ++i)
                h.ready=std::max(h.ready,restless[i]);
        }
    }
};

inline std::string_view routeTo(const Interior& interior, const Scene& scene,
                                const std::optional<Home>& current, const Home& to, bool visit) {
    if (!current) return "hide";
    const auto& from=*current;
    const auto size=scene.actor;
    if (from.kind=="column" || to.kind=="column") {
        if (visit && from.kind==to.kind && to.supports(from) && from.point.y!=to.point.y) {
            // The column spans every intervening band. The pointer and
            // caret must also clear the complete swept tile.
            const auto crosses=[&](const auto& p) {
                return p && p->x>=std::min(from.point.x,to.point.x)-1.6*size &&
                       p->x<=std::max(from.point.x,to.point.x)+1.6*size &&
                       p->y>=std::min(from.point.y,to.point.y)-1.9*size &&
                       p->y<=std::max(from.point.y,to.point.y)+.97*size;
            };
            if (!crosses(scene.pointer) && !crosses(scene.caret)) return "float";
        }
        return "hide";
    }
    if (from.point.y==to.point.y && from.point.x>=to.left && from.point.x<=to.right)
        return to.gap && (from.point.x-to.gap)*(to.point.x-to.gap)<0 ? "gap" : "run";
    if (!visit && to.riding) return "ride";
    const auto dx=scene.width/lanes;
    if (from.kind=="room" || to.kind=="room") return "hide";
    const bool down=to.point.y>from.point.y;
    const auto& hi=down ? from : to;
    const auto& lo=down ? to : from;
    if (hi.wall && hi.wall>hi.point.x && lo.point.y-hi.point.y>=size && lo.point.x>=hi.wall+size/3 &&
        hi.wall-hi.point.x<=size*1.75 && lo.point.x-hi.wall<size*2.5) {
        int col=int(hi.wall/dx);
        bool wall=col+1<lanes;
        for (int y=int(hi.point.y/pitch)+1; wall && y<int(lo.point.y/pitch); ++y) {
            if (interior[y*lanes+col]!=32+int(hi.wall-std::floor(col*dx))) wall=false;
            for (int x=col+1; x<=int((lo.point.x+size*.75)/dx); ++x)
                if (interior[y*lanes+x]>16) wall=false;
        }
        if (wall) return down ? "slide" : "climb_box";
    }
    if (to.point.y>from.point.y && std::abs(from.point.x-to.point.x)<=size*1.5) {
        const auto a=int((std::min(from.point.x,to.point.x)-size*.75)/dx);
        const auto b=int((std::max(from.point.x,to.point.x)+size*.75)/dx);
        const int top=int(std::floor((from.point.y-size*1.42)/pitch));
        if (top<0 || a<0 || b>=lanes) return "hide";
        for (int y=top; y<int(to.point.y/pitch); ++y)
            for (int x=a; x<=b; ++x)
                if (interior[y*lanes+x]>16) return "hide";
        return "drop";
    }
    return "hide";
}

// A voluntary trip may take its time getting up. A lost support needs
// the short takeoff or a fold in place, without sinking behind a missing edge.
inline std::string_view tripRoute(const Interior& interior, const Scene& scene,
                                  const std::optional<Home>& current, const Home& to, bool visit) {
    auto route=routeTo(interior,scene,current,to,visit);
    if (current && !visit && route=="drop") return "fall";
    if (current && current->kind!="column" && to.kind!="column" && !visit && route=="hide") return "fold";
    return route;
}

// Ride one small, unambiguous shift. A second shift before the line
// settles is an exit, even if it reverses the first one.
inline std::optional<Home> ride(const std::vector<Home>& places, const Scene& scene,
                                const Home& old, double now) {
    if (old.kind=="room" || old.kind=="column" || now-old.rode<1.5) return {};
    std::optional<Home> match;
    for (auto h : places) {
        if (!h.supports(old)) continue;
        const double dy=h.point.y-old.point.y;
        if (!dy) return {};
        h.point.x=old.point.x;
        if (std::abs(dy)>scene.actor*.4 || h.left!=old.left || h.right!=old.right ||
            h.point.y+dy<scene.actor*1.42 || h.point.y+dy>scene.height-scene.actor*.5 ||
            h.near(scene,old.point.x)) continue;
        if (match) return {};
        h.rode=now;
        h.riding=true;
        match=h;
    }
    return match;
}

// Prefer the same support at rest. Visits can only traverse a measured
// run, or change supports through a separately checked route.
inline std::optional<Home> chooseHome(const std::vector<Home>& places, const Scene& scene,
                                       const std::optional<Home>& current, bool typing, unsigned visit,
                                       double now = 0, const Interior* interior = nullptr) {
    std::optional<Home> best;
    double high=-1e6;
    if (current && !visit && !(typing && current->kind=="bar"))
        if (auto moved=ride(places,scene,*current,now)) return moved;
    // Column homes are exclusive. Visit each height in turn, trying
    // another if the pointer or caret cuts across the route.
    if (!places.empty() && places.front().kind=="column") {
        for (size_t i=0; i<places.size(); ++i) {
            auto h=places[(i+visit)%places.size()];
            if (!visit && current && h.supports(*current) && h.point.y==current->point.y) {
                h.point.x=current->point.x;
                if (!h.near(scene,h.point.x)) return h;
                continue;
            }
            if (best || now<h.ready || h.near(scene,h.point.x)) continue;
            if (visit && current && (!interior || routeTo(*interior,scene,current,h,true)!="float")) continue;
            best=h;
        }
        return best;
    }
    for (auto h : places) {
        if (typing && h.kind=="bar") continue;
        const auto p = current ? current->point : Point{};
        const auto d = std::abs(p.y-h.point.y);
        const bool same = current && h.supports(*current) && d==0;
        if ((!same || visit) && now<h.ready) continue;
        if (same && !visit) {
            h.point.x=p.x;
            h.rode=current->rode;
        } else if (h.kind!="room" && ((same && p.x>(h.left+h.right)/2) || h.near(scene,h.point.x)))
            h.point.x=h.left;
        if (h.near(scene,same ? p.x : h.point.x)) continue;
        if (visit && std::hypot(h.point.x-p.x,d)<scene.actor*.8) continue;
        double rank = h.kind=="rail" ? 4 : h.kind=="room" ? 3 : 2;
        if (!visit && same) return h;
        rank+=std::clamp((now-h.since-1)/4,0.,1.);
        if (!visit && current && interior && h.point.y>p.y && h.kind!="room") {
            auto below=h;
            below.point.x=std::clamp(p.x,h.left,h.right);
            if ((!h.gap || std::abs(h.gap-below.point.x)>scene.actor) &&
                !below.near(scene,p.x) && routeTo(*interior,scene,current,below,true)=="drop") {
                h=below;
                rank+=10-d/scene.height;
            }
        }
        if (visit) {
            if ((visit%6==1 || visit%6==4) && same && d==0) rank+=12;
            if (visit%6==2 && h.kind=="room") rank+=10;
            if (visit%6==3 && h.kind=="bar") rank+=h.wall ? 12 : 10;
            if (visit%6==5 && h.kind=="rail" && !same) rank+=10;
        }
        if (visit && visit%6==0 && current && h.kind!="room" && h.point.y>p.y && h.left<=p.x && h.right>=p.x)
            rank+=15;
        rank+=(h.right-h.left)/scene.width;
        if (rank>high) { best=h; high=rank; }
    }
    return best;
}

}
