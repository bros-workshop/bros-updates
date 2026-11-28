// scene: prism
// kind: hero
// fps: 30
// scale: 0.42 0.55 0.85
// pairs: shadows
// title: a grazing beam through turning glass, with dispersed light over wet basalt
// SPDX-License-Identifier: MIT

uniform int u_prism_cut;  // enum prism_cut in bouncer.h
uniform int u_prism_faces;
uniform int u_die_glitch;
uniform sampler2D u_prism_digits;
uniform sampler2D u_prism_reflection;
uniform int u_prism_reflection_pass;
uniform vec4 u_prism_mesh[144]; // PRISM_MAX_FACES * 3

const vec3 beamColor=vec3(.81,.91,1.);
const float beamSlope=-.67;
const float beamHeight=.02;
const float floorHeight=-1.13;
const float pitch=.143, focal=1.38;
const float reflectionBottom=-.5, reflectionTop=.17;
struct Cut { float entry, exit; int face; vec3 n, farN; float meshEdge; };
const vec2 spokes[6]=vec2[6](vec2(1,0),vec2(.5,.8660254),vec2(-.5,.8660254),
    vec2(-1,0),vec2(-.5,-.8660254),vec2(.5,-.8660254));

int planeCount(int shape) {
    return shape==0?18:(shape==1?20:(shape==3?6:8));
}
vec4 plane(int i,int shape) {
    if(shape==3) {
        int j=min(i,5-i);
        vec3 n=j==0?vec3(1,0,0):j==1?vec3(0,1,0):vec3(0,0,1);
        return vec4(i<3?n:-n,.52);
    }
    if(shape==4) {
        int j=min(i,7-i);
        vec3 n=vec3(1,j%2==0?1:-1,j/2==0?1:-1)*.57735027;
        return vec4(i<4?n:-n,.50);
    }
    if(shape==1) {
        // Vertices of the dual dodecahedron are the d20's face normals.
        // Opposite normals carry numbers that sum to 21.
        int j=min(i,19-i);
        float a=.35682209, b=.93417236;
        vec3 n;
        if(j<4) n=vec3(1,j%2==0?1:-1,j/2==0?1:-1)*.57735027;
        else if(j<6) n=vec3(0,j==4?a:-a,b);
        else if(j<8) n=vec3(j==6?a:-a,b,0);
        else n=vec3(b,0,j==8?a:-a);
        return vec4(i<10?n:-n,.74);
    }
    vec2 s=spokes[i%6];
    if(i<6) return vec4(s.x,0,s.y,.386);
    float k=i<12?.56:-.51;
    s=mat2(.966,.259,-.259,.966)*s;
    return vec4(s.x,k,s.y,i<12?.488:.474)/sqrt(1.+k*k);
}

Cut clipGem(vec3 o,vec3 d,bool inside,int shape,float feather) {
    Cut c=Cut(-1000.,1000.,0,vec3(0),vec3(0),1.);
    if(shape==2) {
        // Möller–Trumbore. Trace the first glass interface even for a concave mesh.
        c.entry=1000.;
        for(int i=0;i<48;i++) {
            if(i>=u_prism_faces) break;
            vec3 a=u_prism_mesh[3*i].xyz, e1=u_prism_mesh[3*i+1].xyz-a, e2=u_prism_mesh[3*i+2].xyz-a;
            vec3 h=cross(d,e2);
            float det=dot(e1,h);
            if(abs(det)<.000001 || (inside && det>0.) || (!inside && det<0.)) continue;
            vec3 s=o-a, q=cross(s,e1);
            float u=dot(s,h)/det, v=dot(d,q)/det;
            if(min(u,v)<-.00001 || u+v>1.00001) continue;
            float t=dot(e2,q)/det;
            if(t<=.0001) continue;
            if(inside && t<c.exit) {
                c.exit=t;
                c.farN=normalize(cross(e1,e2));
            } else if(!inside && t<c.entry) {
                c.entry=t;
                c.face=i;
                vec3 normal=cross(e1,e2);
                float area=length(normal);
                c.n=normal/area;
                c.meshEdge=area*min(min(u/length(e2),v/length(e1)),(1.-u-v)/length(e2-e1));
            }
        }
        return c;
    }
    for(int i=0;i<20;i++) {
        if(i>=planeCount(shape)) break;
        vec4 f=plane(i,shape);
        float denom=dot(f.xyz,d), gap=f.w+feather-dot(o,f.xyz);
        if(abs(denom)<.00001) {
            if(gap<0.) c.exit=-1000.;
        } else {
            float t=gap/denom;
            if(denom<0. && t>c.entry) { c.entry=t; c.face=i; c.n=f.xyz; }
            if(denom>0. && t<c.exit) { c.exit=t; c.farN=f.xyz; }
        }
    }
    return c;
}

float beamOffset(vec3 p) { return p.y-beamSlope*p.x-beamHeight; }

vec3 lightCards(vec3 p,vec3 d) {
    vec3 v=p+d*2.8;
    float strip=abs(beamOffset(v)+.51*v.z);
    float rim=abs(v.y-.21*v.x-1.18);
    float streak=exp(-strip*5.)+1.25*exp(-strip*52.);
    return beamColor*streak+u_accent2*exp(-rim*13.)*.78
        +rainbow(.12+.20*v.x)*(.13+.4*exp(-abs(v.x-v.y*.3-1.3)*4.));
}

vec3 transmission(vec3 p,vec3 d,vec3 n,mat3 basis,float ior,out float path) {
    vec3 ray=refract(d,n,1./ior);
    Cut rear=clipGem(p,ray,true,u_prism_cut,0.);
    path=rear.exit;
    if(path<=0. || path>2.) { path=0.; return vec3(0); }
    vec3 end=p+ray*rear.exit;
    vec3 leave=refract(ray,-rear.farN,ior);
    if(dot(leave,leave)<.1) leave=reflect(ray,rear.farN);
    return lightCards(transpose(basis)*end,transpose(basis)*leave);
}

float segment(vec2 p,vec2 a,vec2 b) {
    vec2 v=b-a;
    return length(p-a-v*clamp(dot(p-a,v)/dot(v,v),0.,1.));
}
// Chakra Petch's contours in a signed distance field. Transform the coordinates,
// leaving the original glyph intact under the sliced, skewed glitch treatment.
float digit(vec2 p,int value,int face,int column) {
    if(u_die_glitch==1) {
        float beat=u_time*1.65+float(face)*.29+float(column)*.37;
        uint key=pcg_u(uint(floor(beat))*131u+uint(face)*17u+uint(column)*89u);
        float morph=smoothstep(.0,.24,fract(beat))*(1.-smoothstep(.72,1.,fract(beat)));
        float band=floor((p.y+2.)*4.3);
        float shift=lhash2(ivec2(int(key&127u),int(band)))-.5;
        p.x+=shift*.61*morph+(.24+.35*morph)*p.y;
        p.y+=.14*sin(p.x*9.+float((key>>3u)&7u))*morph;
        if((key&8u)!=0u) p.x=mix(p.x,-p.x,morph);
    }
    vec2 tile=clamp(p*vec2(.65,.54)+.5,vec2(.5/32.,.5/48.),1.-vec2(.5/32.,.5/48.));
    return texture(u_prism_digits,vec2((float(value)+tile.x)*.1,tile.y)).r-.5;
}

int faceNumber(int shape,int face) {
    if(shape!=1) return face+1;
    // Every label appears once. The plane list at indices i and 19-i is antipodal.
    const int labels[20]=int[20](13,2,3,4,5,6,7,20,9,10,11,12,1,14,15,16,17,18,19,8);
    return labels[face];
}

vec3 faceUp(vec3 current,vec3 normal,vec3 neighbor,float similarity,int shape) {
    float adjacent=shape==1?.74:shape==4?.33:-.01;
    if(similarity<=adjacent || similarity>=.98) return current;
    vec3 candidate=normalize(normal*similarity-neighbor);
    vec3 top=vec3(.21,1.,.31);
    return dot(current,current)<.1 || dot(candidate,top)>dot(current,top)?candidate:current;
}

float numberMark(vec2 s,int n,int face) {
    float field=n>=10?max(digit(s+vec2(.51,0),n/10,face,0),
        digit(s-vec2(.51,0),n%10,face,1)):digit(s,n,face,0);
    if(n==6 || n==9)
        field=max(field,(.037-segment(s,vec2(-.24,-.84),vec2(.24,-.84)))*3.0);
    return field;
}

float pips(vec2 p,int n) {
    vec2 a=abs(p);
    float d=3.;
    if(n%2==1) d=length(p);
    if(n>=2) d=min(d,length(vec2(p.x-sign(p.y)*.44,a.y-.44)));
    if(n>=4) d=min(d,length(a-vec2(.44)));
    if(n==6) d=min(d,length(vec2(a.x-.44,p.y)));
    return (.105-d)*2.8;
}

void engraving(vec3 p,Cut c,float edge,vec3 up,vec3 foil,float incident,int shape,float softness,
               inout vec3 body) {
    vec2 uv=vec2(dot(p,cross(up,c.n)),dot(p,up));
    float alpha=smoothstep(.15,.54,incident);
    if(alpha<=0.) return;
    int number=faceNumber(shape,c.face);
    float aa=max(.045,softness/max(incident,.45));
    float inset=exp(-abs(edge-.044)*(88./(1.+softness)));
    float filigree=exp(-abs(edge-.069)*133.)*.16;
    vec3 alloy=mix(foil,vec3(.94,.75,.46),.64);
    body+=alpha*alloy*(inset*.34+filigree);
    if(length(uv)>.256) return;
    vec2 s=uv/(shape==3?.25:.151);
    float mark=shape==3?pips(s,number):numberMark(s,number,c.face);
    float cavity=smoothstep(-aa,aa,mark);
    vec2 lightOffset=vec2(-.036,.045);
    float toward=shape==3?pips(s+lightOffset,number):numberMark(s+lightOffset,number,c.face);
    float bevel=clamp((toward-mark)*6.,0.,.55)*smoothstep(-aa,aa,mark+.085)*(1.-smoothstep(.15,.34,mark));
    body=mix(body,body*.35+alloy*.52,cavity*alpha*.85);
    body+=alloy*(bevel*.82+cavity*.12)*alpha;
}

vec3 inclusions(vec3 p,vec3 d,vec3 n,float path,vec3 foil) {
    vec3 bend=refract(d,n,1./1.47);
    vec3 inside=p+bend*min(path*.41,.26);
    // Faint mineral zoning at a different depth from the sharp trapped inclusions.
    vec2 flow=inside.xz*5.8+inside.y*vec2(4.2,-3.1);
    float cloud=fbm(flow,2);
    float band=inside.y*15.+inside.x*6.+cloud*4.2;
    float zoning=pow(.5+.5*sin(band),9.)*vnoise(flow+17.);
    vec3 col=mix(foil,beamColor,.21)*(.08*cloud+.30*zoning);
    if(u_quality>0) {
        vec3 grid=inside*37.;
        vec3 id=floor(grid);
        vec3 h=hash33(id);
        vec3 q=(fract(grid)-(.24+.52*h))*vec3(1.45,.62,1.);
        float fleck=exp(-dot(q,q)*39.)*smoothstep(.52,.92,h.z);
        // A second sparse layer and fine scratches along the polished face.
        vec3 deep=(p+bend*path*.68)*62.;
        vec3 g=hash33(floor(deep)+4.);
        vec3 r=fract(deep)-(.28+.44*g);
        float speck=exp(-dot(r,r)*55.)*smoothstep(.83,.99,g.x);
        vec2 polish=vec2(dot(p,vec3(.63,.52,.57)),dot(p,vec3(-.46,.77,.44)));
        float scratch=exp(-abs(sin(polish.x*131.+polish.y*13.))*42.)*pow(vnoise(polish*vec2(5.,31.)),5.);
        col+=mix(foil,beamColor,.48)*(fleck*.41+speck*.20+scratch*.34);
    }
    return col*smoothstep(0.,.16,path);
}

vec3 glass(vec3 ro,vec3 rd,mat3 basis,float limit,bool reflected,out float first) {
    first=limit;
    vec3 o=basis*ro,d=basis*rd;
    if(dot(o,d)>1. || length(cross(o,d))>1.03) return vec3(0);
    float feather=reflected && u_prism_cut!=2?clamp(1.7*length(o)/u_res.y,.018,.068):0.;
    Cut c=clipGem(o,d,false,u_prism_cut,feather);
    if(c.exit<=max(0.,c.entry) || c.entry<=0. || c.entry>=limit) return vec3(0);
    first=c.entry;
    vec3 p=o+d*c.entry;
    float edge=c.meshEdge;
    vec3 up=vec3(0);
    vec3 middle=o+d*((c.entry+c.exit)*.5);
    float clearance=1.;
    bool die=u_prism_cut==1 || u_prism_cut>=3;
    if(u_prism_cut!=2) {
        for(int i=0;i<20;i++) {
            if(i>=planeCount(u_prism_cut)) break;
            vec4 f=plane(i,u_prism_cut);
            if(feather>0.) clearance=min(clearance,f.w-dot(f.xyz,middle));
            if(i==c.face) continue;
            float a=dot(f.xyz,c.n);
            edge=min(edge,(f.w-dot(f.xyz,p))*inversesqrt(max(.01,1.-a*a)));
            if(die) up=faceUp(up,c.n,f.xyz,a,u_prism_cut);
        }
    }
    float path, unusedPath;
    vec3 tr=transmission(p,d,c.n,basis,1.47,path);
    if(u_quality==2 && u_prism_cut!=2 && !reflected) {
        tr.r=transmission(p,d,c.n,basis,1.45,unusedPath).r;
        tr.b=transmission(p,d,c.n,basis,1.50,unusedPath).b;
    } else tr*=mix(vec3(1),rainbow(float(c.face)*.137),.20);
    float incident=max(0.,-dot(d,c.n)), fres=.038+.962*pow(1.-incident,5.);
    vec3 foil=rainbow(float(c.face)*.157+.17*incident+u_time*.012);
    float coating=step(.42,fract(float(c.face)*.618+.27));
    vec3 wp=ro+rd*c.entry;
    vec3 reflection=lightCards(wp,transpose(basis)*reflect(d,c.n));
    vec3 body=mix(tr*.49,reflection*.78,fres)+reflection*.09;
    body+=foil*(.035+coating*(.065+.18*pow(incident,4.)));
    edge=max(edge,0.);
    vec3 tube=mix(foil,vec3(.84,.94,1),.35);
    body+=(tube*exp(-edge*74.)*.65+vec3(.77,.89,1)*exp(-edge*310.)*.81)*(.74+u_energy*1.45);
    if(die) {
        if(!reflected) body+=inclusions(p,d,c.n,path,foil);
        engraving(p,c,edge,up,foil,incident,u_prism_cut,reflected?.17:max(.05,29./u_res.y),body);
    }
    // Expose the line through the body as well as its light on the front face.
    float mid=-ro.z/rd.z;
    float thru=beamOffset(ro+rd*mid);
    float facet=beamOffset(wp);
    float lit=exp(-facet*facet*480.);
    // A little of the shaft leaks through the face and lights tiny inclusions along its path.
    float glimmer=.66+.34*vnoise(vec2(wp.x*25.-u_time*.9,wp.z*7.));
    body+=beamColor*(.30*exp(-thru*thru*155.)+1.18*glimmer*exp(-thru*thru*7400.)+.24*lit);
    body+=mix(foil,beamColor,.52)*lit*(.25+.46*exp(-edge*64.))*
        (.38+.62*vnoise(p.xy*vec2(37.,63.)+p.z*15.));
    float coverage=feather>0.?smoothstep(-feather,feather*.8,clearance):1.;
    return body*coverage*smoothstep(.16,.72,u_intro);
}

float splitSlope(float index) { return beamSlope+(index-2.5)*.087; }
float splitHeight(float index) { return beamHeight+(index-2.5)*.011; }

vec3 opticalBench(vec3 o,vec3 d,float end,float t,bool reflected) {
    if(abs(d.z)<.01) return vec3(0);
    float mid=-o.z/d.z;
    float span=1.45/abs(d.z);
    float lo=max(mid-span,0.), hi=min(mid+span,end);
    if(hi<=lo) return vec3(0);
    vec3 p=o+d*mid;
    float y=beamOffset(p);
    float launch=smoothstep(.20,.65,u_intro);
    vec3 core=mix(beamColor,vec3(.99,.94,.88),smoothstep(-2.5,.4,p.x)*.22);

    // Sample the illuminated volume only up to the first solid surface, including in reflections.
    // The tight filament is resolved separately so it stays sharp even with few fog samples.
    int steps=u_quality==0?4:(u_quality==1?6:8);
    float ds=(hi-lo)/float(steps);
    vec3 v=o+d*(lo+.5*ds);
    vec3 fog=vec3(0);
    if(!reflected && abs(y)<2.1) {
        for(int i=0;i<8;i++) {
            if(i>=steps) break;
            float r=beamOffset(v), z=v.z;
            float after=smoothstep(.07,.85,v.x);
            vec2 drift=vec2(t*.055,-t*.032);
            float cloud=vnoise(v.xy*2.6+z*vec2(1.8,-2.8)+drift);
            float billow=vnoise(v.xy*5.7+z*vec2(-2.5,3.1)-drift*.7);
            float density=.16+1.8*cloud*cloud+.43*billow*billow;
            float shaft=exp(-r*r*14.-z*z*5.3)*(.24-.095*after);
            float fan=max(.40,v.x)*.24;
            float spread=exp(-pow(abs(r+.022)/fan,2.)*.8-z*z*6.9)*after;
            float bank=exp(-abs(v.y+.36+.17*sin(v.x*2.))*2.4-abs(v.x)*.66-z*z*.65);
            vec3 dye=rainbow(clamp(.47+r/max(fan,.24)*.36,0.,.95));
            fog+=density*(core*shaft+dye*spread*.27*launch+mix(u_accent2,vec3(.23,.37,.66),.63)*bank*.075);
            v+=d*ds;
        }
    }
    float stop=smoothstep(-.03,.06,mid)*(1.-smoothstep(end-.075,end+.10,mid));
    float scintillation=.55+.45*vnoise(vec2(p.x*17.-u_time*.72,25.));
    float filament=exp(-y*y*(reflected?1350.:9500.));
    vec3 col=core*(.18*exp(-y*y*440.)+1.36*scintillation*filament);
    if(reflected) col+=core*.055*exp(-y*y*40.);
    float split=smoothstep(.20,.67,p.x)*launch;
    if(split>0. && abs(y)<1.25) {
        for(int i=0;i<6;i++) {
            float k=float(i), dyeIndex=.07+k*.145;
            float dy=p.y-splitSlope(k)*p.x-splitHeight(k);
            float width=(reflected?.020:.010)+.004*p.x;
            float r=dy/width;
            float pulse=.54+.46*vnoise(vec2(p.x*8.5-t*.59,k*7.31));
            vec3 dye=mix(rainbow(dyeIndex),vec3(.77,.91,1.),.09);
            col+=split*dye*(.19*exp(-abs(r)*.38)+.73*exp(-r*r))*pulse;
        }
    }
    if(u_quality>0 && !reflected && abs(y)<.70) {
        // Sharp motes and short polarized sparks linger near the beam.
        vec2 grid=p.xy*vec2(16.,21.)+vec2(t*.17,-t*.19);
        vec2 id=floor(grid);
        vec2 center=.28+.44*hash22(id);
        vec2 q=rot(-.42)*(fract(grid)-center)*vec2(.73,1.42);
        float h=hash12(id+11.);
        float dust=exp(-dot(q,q)*(42.+116.*h))*pow(h,8.);
        col+=dust*(.30+.75*exp(-y*y*20.))*(.62+.38*sin(t*2.2+h*67.))*mix(core,rainbow(h+.21),.43);
    }
    return fog*ds+col*stop;
}

mat3 gemBasis(float yaw,float tilt) {
    mat2 spin=rot(yaw), roll=rot(tilt);
    return mat3(spin[0].x,0,spin[0].y,0,1,0,spin[1].x,0,spin[1].y)
        *mat3(vec3(roll[0],0),vec3(roll[1],0),vec3(0,0,1));
}

vec3 distantDice(vec3 ro,vec3 rd,float limit,float t,bool reflected) {
    vec3 col=vec3(0);
    for(int i=0;i<3;i++) {
        int shape=i==0?3:i==1?4:1;
        if(shape==u_prism_cut) continue;
        float k=float(i);
        const vec3 anchors[3]=vec3[3](vec3(2.15,.75,-2.7),vec3(-2.79,-.20,-3.2),vec3(3.99,1.7,-4.4));
        vec3 center=anchors[i]+vec3(.11*sin(t*.29+2.*k),.17*sin(t*.51+1.7*k),.10*cos(t*.29+k));
        vec3 rel=ro-center;
        float at=-dot(rel,rd);
        if(at<0. || at>limit+1.25) continue;
        float distance=length(rel+rd*at);
        if(distance>2.30) continue;
        vec3 dye=mix(rainbow(.18+k*.29),rainbow(.31+k*.29),.25);
        vec3 near=rel+rd*at;
        float mist=0.;
        for(int j=reflected?0:-1;j<=(reflected?0:1);j++) {
            float depth=float(j)*.61;
            float visibility=smoothstep(-.18,.67,limit-at-depth);
            if(visibility<=0.) continue;
            vec3 p=near+rd*depth;
            vec2 flow=p.xy*2.35+p.z*vec2(3.1,-1.7)+vec2(t*.075,k*9.);
            float wisp=vnoise(flow)+.35*vnoise(flow*2.4+7.9);
            mist+=wisp*wisp*(1.-abs(depth)*.62)*visibility;
        }
        col+=dye*exp(-distance*distance*1.59)*(.026*smoothstep(-.35,.7,limit-at)+.12*mist);
        if(distance>.65) continue;
        float scale=i==2?.56:.66;
        mat3 basis=gemBasis(.8+k+t*(.071-.018*k),.35+.25*sin(t*.17+k*2.));
        vec3 o=basis*rel/scale, d=basis*rd;
        float feather=clamp(1.35*at/(scale*u_res.y),.02,.10);
        Cut c=clipGem(o,d,false,shape,feather);
        if(c.entry<=0. || c.exit<=c.entry || c.entry*scale>=limit) continue;
        vec3 p=o+d*c.entry;
        vec3 inside=refract(d,c.n,1./1.46);
        float path=c.exit-c.entry;
        vec3 back=o+d*c.exit+(inside-d)*path*.39;
        vec3 up=vec3(0);
        vec3 middle=o+d*((c.entry+c.exit)*.5);
        float clearance=1., edge=1., rearEdge=1.;
        for(int j=0;j<20;j++) {
            if(j>=planeCount(shape)) break;
            vec4 f=plane(j,shape);
            clearance=min(clearance,f.w-dot(f.xyz,middle));
            if(j!=c.face) {
                float angle=dot(f.xyz,c.n);
                edge=min(edge,(f.w-dot(f.xyz,p))*inversesqrt(max(.01,1.-angle*angle)));
                up=faceUp(up,c.n,f.xyz,angle,shape);
            }
            float rear=dot(f.xyz,c.farN);
            if(rear<.99)
                rearEdge=min(rearEdge,(f.w-dot(f.xyz,back))*inversesqrt(max(.01,1.-rear*rear)));
        }
        float n=max(0.,-dot(d,c.n));
        float line=.43*exp(-edge*33.)+.19*exp(-abs(edge-.060)*43.);
        vec3 rim=mix(dye,vec3(.69,.83,1.),.32);
        vec3 exitLight=lightCards(center,transpose(basis)*reflect(inside,c.farN));
        vec3 glassBody=dye*(.064+.12*exp(-path*.8)+.18*exp(-abs(rearEdge)*26.));
        glassBody+=exitLight*mix(.075,.22,1.-n)*rim;
        glassBody+=rim*line*(.83+.09*sin(t+k));
        if(!reflected) engraving(p,c,edge,up,rim,n,shape,.22,glassBody);
        // A wider specular profile and lower contrast keep the secondary dice behind the focal plane.
        col+=glassBody*smoothstep(-feather,feather*.8,clearance)*(i==2?.69:.79);
    }
    return col*smoothstep(.3,.96,u_intro);
}

vec2 beamStrike(float index) {
    if(index<0.) return vec2((floorHeight-beamHeight)/beamSlope,0.);
    return vec2((floorHeight-splitHeight(index))/splitSlope(index),.023*(index-2.5));
}

// The source of every wave is fixed to a beam's footprint. The phase travels
// outward; the slope bends the same reflected rays that would hit flat water.
void lightRipple(vec2 delta,float t,float index,inout vec2 slope,inout vec3 crests) {
    bool mainRay=index<0.;
    float r=length(delta);
    float speed=mainRay?.63:.50;
    float age=r/speed;
    float envelope=exp(-age*1.65)*smoothstep(.025,.113,r)*(1.-smoothstep(.93,1.55,age));
    float phase=(age-t)*(mainRay?9.5:11.)+max(index,0.)*.64;
    float shape=cos(phase);
    slope+=delta/max(r,.025)*shape*envelope*(mainRay?.121:.036);
    vec3 dye=mainRay?beamColor:rainbow(.07+index*.145);
    float glint=pow(.5+.5*sin(phase),7.)*envelope;
    crests+=dye*glint*(mainRay?1.03:.51);
}

vec3 reflectedView(vec3 camera,vec2 uv,mat3 basis,float t) {
    vec3 o=vec3(camera.x,2.*floorHeight-camera.y,camera.z);
    vec3 d=normalize(vec3(uv.x,pitch-uv.y,-focal));
    if(d.y<=0.) return vec3(0);
    float first;
    vec3 body=glass(o,d,basis,60.,true,first);
    if(first==60.) body+=distantDice(o,d,first,t,true);
    body+=opticalBench(o,d,first,t,true);
    return body/(1.+body);  // preserve bright highlights in the linear-filtered RGBA8 target
}

vec3 waterReflection(vec3 camera,vec3 point,vec3 ray,float distanceFromCamera,float wet) {
    vec3 reflectedEye=vec3(camera.x,2.*floorHeight-camera.y,camera.z);
    // Match the offscreen mirror camera at z=0. A fractional shift in the point
    // on that plane moves the sample continuously as the water normal turns.
    float t=-point.z/min(ray.z,-.035);
    vec3 beamPlane=point+t*ray-reflectedEye;
    vec2 projected=vec2(beamPlane.x,-beamPlane.y)*(focal/-beamPlane.z)+vec2(0,pitch);
    float aspect=u_res.x/u_res.y;
    vec2 tex=vec2(.5+projected.x/aspect,(projected.y-reflectionBottom)/(reflectionTop-reflectionBottom));
    float rough=mix(.99,.20,wet)+smoothstep(1.5,7.,abs(point.z))*.85+distanceFromCamera*.012;
    vec2 tap=rough*vec2(2./u_res.x,3.2/u_res.y);
    vec3 rgb=texture(u_prism_reflection,tex).rgb*.48;
    rgb+=texture(u_prism_reflection,tex+tap*vec2(.52,1.)).rgb*.26;
    rgb+=texture(u_prism_reflection,tex-tap*vec2(.52,1.)).rgb*.26;
    vec2 border=smoothstep(vec2(0),vec2(.045),min(tex,1.-tex));
    float basin=1.-smoothstep(.28,1.65,-point.z);
    return rgb/max(1.-rgb,.09)*border.x*border.y*basin;
}

vec3 scene_color(vec2 fc) {
    float t=u_time+u_seed*36.;
    vec2 uv=(fc-.5*u_res)/u_res.y;
    vec3 ro=vec3(u_pointer.x*.10,.51,6.3);
    vec3 rd=normalize(vec3(uv.x,uv.y-pitch,-focal));
    mat3 basis=gemBasis(.48+t*.071+u_pointer.x*.28,.24+.065*sin(t*.11)+u_pointer.y*.08);
    if(u_prism_reflection_pass==1)
        return reflectedView(ro,vec2(uv.x,mix(reflectionBottom,reflectionTop,fc.y/u_res.y)),basis,t);
    float floorT=rd.y<-.001?(floorHeight-ro.y)/rd.y:100.;
    float hit;
    vec3 body=glass(ro,rd,basis,floorT,false,hit);
    vec3 col=u_bg*.31;
    if(hit==floorT) col+=distantDice(ro,rd,hit,t,false);
    if(hit==floorT && floorT<40.) {
        vec3 fp=ro+floorT*rd;
        vec2 q=fp.xz;
        float wet=smoothstep(.32,.64,vnoise(q*vec2(1.8,3.)));
        float grit=vnoise(q*vec2(8.,27.));
        float age=mod(t,6.7);
        vec2 delta=q-(hash22(vec2(floor(t/6.7),.82))-.5)*vec2(3.,2.);
        float wave=length(delta)-age*.42;
        float ring=sin(wave*38.)*exp(-abs(wave)*9.-age*.55)*smoothstep(0.,.2,age)*(1.-smoothstep(5.,6.7,age));
        vec2 waterNoise=vec2(vnoise(q*vec2(2.7,4.2)),vnoise(q*vec2(3.5,3.1)+t*.19));
        vec2 slope=(waterNoise-.5)*mix(.029,.010,wet)+.014*ring*delta/(length(delta)+.01);
        vec2 strike=q-beamStrike(-1.);
        vec3 crests=vec3(0);
        if(abs(q.y)<1.08 && q.x>.37 && q.x<3.35) {
            float ignition=smoothstep(.39,.82,u_intro);
            vec2 push=vec2(0);
            lightRipple(strike,u_time,-1.,push,crests);
            for(int i=0;i<6;i++)
                lightRipple(q-beamStrike(float(i)),u_time,float(i),push,crests);
            vec2 inPool=(q-vec2(1.68,0.))*vec2(.89,2.7);
            float water=exp(-dot(inPool,inPool));
            wet=max(wet,water*.91*ignition);
            slope+=push*ignition*wet*(1.+.37*u_energy);
            crests*=wet*ignition;
        }
        vec3 mirror=reflect(rd,normalize(vec3(slope.x,1,slope.y)));
        vec3 reflected=waterReflection(ro,fp,mirror,floorT,wet);
        float fresnel=.045+.955*pow(1.-clamp(-rd.y,0.,1.),5.);
        vec2 footprint=(q-vec2(1.33,0.))*vec2(.82,1.38);
        float pool=exp(-dot(footprint,footprint));
        float caustic=1./(1.+7.*abs(sin(9.*q.x+2.*sin(4.*q.y+t*.25))+sin(q.y*12.+t*.28)));
        col+=reflected*(.055+wet*.61)*(.31+.69*fresnel)+pool*rainbow(q.x*.45)*(.05+.44*caustic)*(.58+.42*grit)*smoothstep(.4,1.,u_intro);
        float r2=dot(strike*vec2(.70,1.),strike*vec2(.70,1.));
        vec3 hot=beamColor*(1.24*exp(-r2*1170.)+.40*exp(-r2*58.)+.17*exp(-r2*11.));
        if(abs(q.y)<.6 && q.x>.97 && q.x<2.95) {
            for(int i=0;i<6;i++) {
                float k=float(i);
                vec2 offset=(q-beamStrike(k))*vec2(.8,1.25);
                float r=dot(offset,offset);
                hot+=rainbow(.07+k*.145)*(.48*exp(-r*350.)+.22*exp(-r*38.));
            }
        }
        col+=hot*(.59+.34*wet+.21*grit)*smoothstep(.33,.80,u_intro);
        col+=crests*(.40+.60*grit);
        if(length(q)<2.) {
            // Inlaid calibration rings and graduations catch the scattered light.
            float radius=length(q), turn=atan(q.y,q.x)/TAU;
            float arc=exp(-abs(radius-1.31)*127.)*smoothstep(.16,.25,fract(turn*6.+.1));
            float tick=exp(-abs(radius-1.44)*58.)*smoothstep(.84,.95,fract(turn*40.));
            float echo=exp(-abs(radius-.92)*118.)*smoothstep(.19,.32,fract(turn*3.+.7));
            col+=mix(rainbow(turn+.30),beamColor,.43)*(arc*.34+tick*.25+echo*.22)*(.48+.6*u_energy);
        }
    }
    if(hit<floorT) col=body;
    col+=opticalBench(ro,rd,hit,t,false);
    float power=smoothstep(0.,.44,u_intro)*(1.-u_alarm*(.26+.09*sin(u_alarm*10.)));
    return aces(col*power*1.27);
}
