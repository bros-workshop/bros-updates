// SPDX-License-Identifier: MIT
const float PI=3.14159265;
uvec4 rs;
uint pcg(){uint s=rs.x;rs.x=s*747796405u+2891336453u;uint w=((s>>((s>>28u)+4u))^s)*277803737u;return (w>>22u)^w;}
float rnd(){return float(pcg())/4294967296.;}
vec2 rnd2(){return vec2(rnd(),rnd());}
void seed(vec2 p){rs.x=uint(p.x)*1973u+uint(p.y)*9277u*7919u+uint(iSample)*26699u+uint(iFrame)*15731u+1u;pcg();pcg();}
float h11(float n){return fract(sin(n*127.1)*43758.5453);}
float h21(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float h31(vec3 p){p=fract(p*.1031);p+=dot(p,p.zyx+31.32);return fract((p.x+p.y)*p.z);}
float vn1(float x){float i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(h11(i),h11(i+1.),f);}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h21(i),h21(i+vec2(1,0)),f.x),mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x),f.y);}
float vn3(vec3 p){vec3 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(mix(h31(i),h31(i+vec3(1,0,0)),f.x),mix(h31(i+vec3(0,1,0)),h31(i+vec3(1,1,0)),f.x),f.y),mix(mix(h31(i+vec3(0,0,1)),h31(i+vec3(1,0,1)),f.x),mix(h31(i+vec3(0,1,1)),h31(i+vec3(1,1,1)),f.x),f.y),f.z);}
float fbm(vec2 p){float a=.5,s=0.;for(int i=0;i<5;i++){s+=a*vn(p);p=p*2.03+17.1;a*=.5;}return s;}
float fbm3(vec3 p){float a=.5,s=0.;for(int i=0;i<4;i++){s+=a*vn3(p);p=p*2.03+17.1;a*=.5;}return s;}
float smin(float a,float b,float k){float h=max(k-abs(a-b),0.)/k;return min(a,b)-h*h*k*.25;}
vec3 lin(vec3 c){return pow(c,vec3(2.2));}
#define HEX(h) lin(vec3(float((h>>16)&255),float((h>>8)&255),float(h&255))/255.)
mat2 rot(float a){float c=cos(a),s=sin(a);return mat2(c,-s,s,c);}
vec3 cosdir(vec3 n){vec2 r=rnd2();float a=2.*PI*r.x,z=2.*r.y-1.;vec3 d=vec3(sqrt(max(0.,1.-z*z))*vec2(cos(a),sin(a)),z);return normalize(n+d*.999);}
