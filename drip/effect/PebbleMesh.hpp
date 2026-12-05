// A repeatable patch of rounded, irregular glass cells. Polygon clipping happens
// once at GL initialization. Both the suspension and resolved surface use this mesh.
#pragma once
#include <GLES3/gl3.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

namespace drip {
class PebbleMesh {
    static constexpr int side = 20;
    struct Pt { float x,y; };
    struct Vertex { Pt seat, offset; float perimeter, radius; };
    GLuint vao = 0, buffer = 0, elements = 0;
    int indexCount = 0;
    // lowbias32, Chris Wellons (Unlicense), followed by 24-bit float conversion.
    static float random(uint32_t x) {
        x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15; x *= 0x846ca68bu; x ^= x >> 16;
        return float(x >> 8) / 16777216.f;
    }
    static float square(Pt p) { return p.x*p.x+p.y*p.y; }
  public:
    void init() {
        std::array<Pt,side*side> sites;
        for (int i=0;i<side*side;++i)
            sites[i] = {float(i%side)+.08f+.84f*random(2*i+1),float(i/side)+.08f+.84f*random(2*i+2)};
        std::vector<Vertex> mesh;
        std::vector<uint16_t> indices;
        for (int i=0;i<side*side;++i) {
            Pt a=sites[i];
            std::vector<Pt> cell={{0,0},{side,0},{side,side},{0,side}}, clipped;
            for(int y=std::max(0,i/side-2);y<=std::min(side-1,i/side+2);++y)
                for(int x=std::max(0,i%side-2);x<=std::min(side-1,i%side+2);++x) {
                    int j=y*side+x;
                    if(i==j) continue;
                    Pt b=sites[j], d={b.x-a.x,b.y-a.y};
                    auto distance=[&](Pt p){return (p.x-a.x)*d.x+(p.y-a.y)*d.y-.5f*square(d);};
                    clipped.clear();
                    Pt prev=cell.back();
                    for(Pt cur:cell) {
                        float s=distance(prev), t=distance(cur);
                        if((s<0)!=(t<0)) {
                            float f=s/(s-t);
                            clipped.push_back({prev.x+(cur.x-prev.x)*f,prev.y+(cur.y-prev.y)*f});
                        }
                        if(t<=0) clipped.push_back(cur);
                        prev=cur;
                    }
                    cell.swap(clipped);
                }
            // Use the centroid for optics: even sliver cells get a centered crown.
            Pt seat={};
            for(Pt v:cell) {seat.x+=v.x; seat.y+=v.y;}
            seat.x/=cell.size(); seat.y/=cell.size();
            float area=0;
            for(size_t j=0;j<cell.size();++j) {
                Pt p=cell[j], q=cell[(j+1)%cell.size()];
                area+=(p.x-seat.x)*(q.y-seat.y)-(p.y-seat.y)*(q.x-seat.x);
            }
            float radius=std::sqrt(std::abs(area)*.5f/3.14159f);
            const auto center=static_cast<uint16_t>(mesh.size());
            mesh.push_back({seat,{0,0},0,radius});
            for(Pt p:cell) mesh.push_back({seat,{p.x-seat.x,p.y-seat.y},1,radius});
            for(size_t j=0;j<cell.size();++j) {
                indices.push_back(center);
                indices.push_back(center+1+j);
                indices.push_back(center+1+(j+1)%cell.size());
            }
        }
        indexCount=static_cast<int>(indices.size());
        glGenVertexArrays(1,&vao); glBindVertexArray(vao);
        glGenBuffers(1,&buffer); glBindBuffer(GL_ARRAY_BUFFER,buffer);
        glBufferData(GL_ARRAY_BUFFER,mesh.size()*sizeof(Vertex),mesh.data(),GL_STATIC_DRAW);
        for(GLuint attr=0;attr<3;++attr) {
            glEnableVertexAttribArray(attr);
            glVertexAttribPointer(attr,2,GL_FLOAT,GL_FALSE,sizeof(Vertex),reinterpret_cast<void*>(attr*2*sizeof(float)));
        }
        glGenBuffers(1,&elements);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,elements);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER,indices.size()*sizeof(uint16_t),indices.data(),GL_STATIC_DRAW);
        glBindVertexArray(0);
    }
    void draw(GLuint program, const FrameInput& in) const {
        float pitch=8.5f*in.scale/std::sqrt(std::clamp(in.quality,.25f,1.f));
        int nx=std::max(1,(int)std::round(in.box[2]/(side*pitch)));
        int ny=std::max(1,(int)std::round(in.box[3]/(side*pitch)));
        glUniform2i(glGetUniformLocation(program,"uTiles"),nx,ny);
        glBindVertexArray(vao);
        glDrawElementsInstanced(GL_TRIANGLES,indexCount,GL_UNSIGNED_SHORT,nullptr,nx*ny);
    }
    void destroy() { glDeleteBuffers(1,&elements); glDeleteBuffers(1,&buffer); glDeleteVertexArrays(1,&vao); elements=buffer=vao=0; }
};
}
