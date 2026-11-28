// scene: nightmarket
// kind: hero
// fps: 30
// scale: 0.38 0.52 0.72
// pairs: bokeh
// title: stacked tube signs, shuttered shops and their reflections after the rain
// SPDX-License-Identifier: MIT

uniform int u_market_walk;
uniform int u_market_props;

float boxDist(vec2 p,vec2 b) {
    vec2 d=abs(p)-b;
    return length(max(d,0.))+min(max(d.x,d.y),0.);
}
float stroke(vec2 p,vec2 a,vec2 b) {
    vec2 v=b-a;
    return length(p-a-v*clamp(dot(p-a,v)/dot(v,v),0.,1.));
}
// A bent backbone, an offset radical and a hanging bead share a square of tubing.
// Bits choose the joints, open sides and crossbars. No font or character table.
float tubing(vec2 p,uint key) {
    if((key&1u)!=0u) p.x=-p.x;
    float top=(key&2u)==0u?.22:.32;
    uint family=(key>>8u)&3u;
    if(family==1u) {
        // Split cheek plates and a key-shaped return.
        float a=stroke(p,vec2(-.28,top),vec2(-.06,.16));
        a=min(a,stroke(p,vec2(-.06,.16),vec2(-.24,-.08)));
        a=min(a,stroke(p,vec2(.06,.30),vec2(.28,.24)));
        a=min(a,stroke(p,vec2(.28,.24),vec2(.07,-.19)));
        a=min(a,stroke(p,vec2(.07,-.19),vec2(.27,-.26)));
        return min(a,length(p-vec2(-.21,-.26))-.032);
    }
    if(family==2u) {
        float a=abs(boxDist(p-vec2(-.02,.18),vec2(.24,.078)));
        a=min(a,stroke(p,vec2(-.29,-.05),vec2(.17,-.025)));
        a=min(a,stroke(p,vec2(.17,-.025),vec2(.08,-.28)));
        return min(a,stroke(p,vec2(-.15,-.13),vec2(-.25,-.29)));
    }
    float lhs=stroke(p,vec2(-.31,.32),vec2(-.31,-.14));
    lhs=min(lhs,stroke(p,vec2(-.31,-.14),vec2(-.16,-.04)));
    float rhs=abs(boxDist(p-vec2(.105,.07),vec2(.155,.16)));
    if((key&4u)!=0u && p.x>.16 && p.y>.1) rhs=1.;
    float g=min(lhs,rhs);
    g=min(g,stroke(p,vec2(-.16,top),vec2(.27,top+.07)));
    if((key&8u)!=0u) g=min(g,stroke(p,vec2(-.12,.075),vec2(.28,.075)));
    if((key&16u)!=0u) g=min(g,stroke(p,vec2(.12,-.09),vec2(.12,-.33)));
    g=min(g,stroke(p,vec2(.19,-.15),vec2((key&32u)!=0u?-.12:.32,-.32)));
    return min(g,length(p-vec2(-.24,-.29))-.026);
}
// Wet brick, rows of inset panes, metal shutters, awnings and a narrow lit sill.
// Project the wall as a plane so every molding runs toward the street's vanishing point.
vec3 facade(vec2 ray,float side,float eye,vec3 tint,float travel) {
    float z=min(60.,3.2/max(.001,abs(ray.x)));
    float y=ray.y*z+eye;
    vec2 wall=vec2(z+travel+side*2.1,y);
    float bay=floor(wall.x/2.6);
    vec2 pane=fract(wall/vec2(2.6,1.48))-.5;
    float window=1.-smoothstep(-.018,.016,boxDist(pane,vec2(.36,.32)));
    float mullion=smoothstep(.012,.032,abs(pane.x));
    float room=lhash2(ivec2(bay,floor(wall.y/1.48)));
    vec3 col=tint*(.029+.032*room);
    col+=mix(tint,vec3(.71,.66,.49),.26)*window*mullion*(.022+.24*pow(room,6.));
    float shop=1.-smoothstep(.65,.74,y);
    float shutter=.5+.5*cos(y*52.)*(1.-smoothstep(12.,48.,z));
    col=mix(col,tint*(.053+.045*shutter)*smoothstep(.018,.095,abs(pane.x+.48)),shop);
    if(shop>.01 && room>.43) {
        // A few stores still have their clerestory and display case lit behind security bars.
        float display=1.-smoothstep(.26,.33,abs(pane.x));
        float slats=.4+.6*smoothstep(.05,.12,abs(fract(pane.x*7.)-.5));
        float shelf=exp(-abs(y+.08)*14.)+.65*exp(-abs(y+.41)*22.);
        vec3 lamp=mix(tint,vec3(.90,.55,.29),.48);
        col+=shop*display*slats*lamp*(.12+.30*shelf);
    }
    float sill=exp(-abs(y-.76)*27.)+exp(-abs(y+.89)*39.)*.7;
    col+=tint*sill*(.17+.26*room);
    // Staggered lintels and a box ventilator on every other bay.
    vec2 vent=vec2(abs(pane.x-.15),abs(pane.y-.04));
    if(room>.56 && max(vent.x/.17,vent.y/.14)<1.) col=tint*(.048+.041*cos(pane.y*92.));
    float seam=fract(wall.x/2.6);
    col*=.58+.42*smoothstep(.006,.035,seam);
    // Scalloped canvas valances project over a few of the closed stalls.
    float canopy=.85+.09*fract(bay*.618)+.055*abs(sin(wall.x*17.));
    if(fract(bay*.71)>.42 && y>canopy && y<1.17) {
        float stripe=.5+.5*sin(wall.x*17.);
        col=tint*(.033+.061*stripe+.20*exp(-(y-canopy)*38.));
    }
    return col*(1.-smoothstep(32.,65.,z))*(.75+.25*vnoise(wall*vec2(4.,2.)));
}
vec3 signDye(float layer,float side,float seed) {
    vec3 dye=rainbow(fract(.12+layer*.36+(side>0.?.33:0.)+.17*seed));
    dye=mix(dye,side<0.?u_accent:u_accent2,.08);
    return dye*dye;
}
vec3 signs(vec2 p,float side,float fog,float blur,float t,float eye,float travel) {
    vec3 c=vec3(0);
    for(int i=7;i>=0;i--) {
        float layer=float(i);
        vec2 h=hash22(vec2(layer+9.,side*13.));
        float z=(3.7+.63*h.x)*exp2(.50*layer)-travel;
        if(z<.35) continue;
        float k=1./z;
        float rows=3.+floor(h.y*3.96);
        bool wide=(i+(side<0.?1:0))%4==2;
        float pitch=mix(.34,.48,h.x);
        vec2 dim=vec2(.57,rows*.50+.16)*pitch;
        if(wide) dim=dim.yx;
        float x=side*(2.32+.43*h.y);
        float y=.22+1.14*h.x+dim.y+(wide?-.49:0.);
        vec2 q=p*z-vec2(x,y-eye);
        q.y+=side*q.x*(wide?.13:.08);
        float d=boxDist(q,dim);
        float halo=exp(-max(d,0.)*(2.35+.09*layer));
        if(halo<.001) continue;
        vec3 dye=signDye(layer,side,h.x);
        float ignition=smoothstep(.06+(1.-k*3.6)*-.015+k*2.,.38+k*2.,u_intro);
        float emissive=ignition*(1.-.46*u_alarm);
        int slot=i+(side<0.?0:8);
        float cycle=floor(t/9.);
        if(slot==int(hash11(cycle+7.)*15.999)) {
            float phase=mod(t,9.);
            emissive*=1.-.58*exp(-3.6*phase)*pow(sin(phase*6.8),2.);
        }
        if(slot==1) emissive*=1.+.7*u_energy;
        float air=exp(-z*.019)*smoothstep(.35,1.05,z);
        float px=max(z/u_res.y,.006)+blur*z;
        if(d<.045) {
            // A projecting iron case with a dark enamel inset and a visible return edge.
            float cover=1.-smoothstep(-px,px,d);
            c=mix(c,vec3(.018,.022,.032)+dye*.038*emissive,cover*air);
            float edge=abs(d+.037);
            if(h.x>.53) edge=min(edge,abs(d+.069))+.003;
            float pins=length(abs(q)-dim+vec2(.08))-.011;
            c+=vec3(.64,.67,.72)*exp(-abs(pins)*58.)*.13*air;
            vec2 local=q/pitch;
            if(wide) local=local.yx;
            float cell=floor(local.y+rows*.5);
            float g=3.;
            if(cell>=0. && cell<rows && abs(local.x)<.52) {
                vec2 gp=vec2(local.x,fract(local.y+rows*.5)-.5);
                if(wide) gp=gp.yx;
                g=pitch*tubing(gp,pcg_u(uint(cell)+uint(slot+1)*17u));
            }
            float core=exp(-max(0.,g-.007)/(.006+px*.39));
            float border=exp(-edge/(.008+px*.47));
            c+=air*emissive*(dye*(.93*border+.85*core+.30*exp(-g/.048))
                +mix(dye,vec3(1),.55)*core*.94)/(1.+px*6.);
        }
        c+=dye*emissive*air*(.15+.52*fog)*halo;
        // Specular stripe on the wall beside each bracket; fog carries it past the case.
        float end=side*q.x-dim.x;
        c+=dye*emissive*air*exp(-abs(q.y+dim.y*.72)*20.)*
            smoothstep(0.,.05,end)*(1.-smoothstep(.3,1.1,end))*.24;
    }
    return c;
}
// Seeded street fixtures in a strip at each curb. Only the cells around the
// ray's intersection with that strip can contribute, for direct and reflected views.
float crate(vec2 p,float side,vec2 size,out float detail) {
    float front=boxDist(p,size);
    vec2 folded=vec2(p.x*side,p.y)-vec2(size.x+.057,.058);
    float flank=boxDist(vec2(folded.x,folded.y-folded.x*1.02),vec2(.057,size.y));
    vec2 lid=vec2(p.x*side-.056,p.y-size.y-.056);
    float top=boxDist(vec2(lid.x-lid.y,lid.y),vec2(size.x,.056));
    detail=front<=0.?.20*(exp(-abs(p.y-p.x*side*.5)*73.)+exp(-abs(front+.031)*88.))
        :top<flank?.28+.15*exp(-abs(top+.025)*63.):-.12;
    return min(front,min(top,flank));
}
vec3 streetProps(vec3 col,vec2 ray,float side,float eye,float travel,float t,float blur,vec2 ground) {
    if(abs(ray.x)<.043) return col;
    float nearZ=2.30/abs(ray.x);
    float farZ=3.20/abs(ray.x);
    const float spacing=2.7;
    float cell=floor((travel+nearZ)/spacing);
    float last=min(floor((travel+farZ)/spacing),cell+3.);
    for(int i=0;i<4;i++) {
        float id=last-float(i);
        if(id<cell) break;
        vec2 h=hash22(vec2(id+19.,7.*side));
        float z=spacing*(id+.2+.61*h.y)-travel;
        if(z<.65 || z>farZ || z>29.) continue;
        float x=side*(2.55+.36*h.x);
        float y=ray.y*z+eye+1.18;
        vec2 p=vec2(ray.x*z-x,y);
        float px=max(.004,z/u_res.y)+blur*z*.53;
        vec3 dye=rainbow(.20+h.y*.78+(side>0.?.22:0.));
        float layer=clamp(floor(clamp(2.*log2((z+travel)/4.04),0.,7.)+.5),0.,7.);
        vec2 signSeed=hash22(vec2(layer+9.,side*13.));
        vec3 spill=signDye(layer,side,signSeed.x);
        vec3 material=mix(vec3(.083,.099,.122),dye,.22);
        float d, detail=0., lamp=0., foot=.11;
        vec2 lampPoint=vec2(0,.69);
        if(h.x<.39) {
            // Stacked delivery crates, with panel seams and diagonal reinforcement.
            vec2 a=p-vec2(0,.19), b=p-vec2(side*.075,.49);
            d=crate(a,-side,vec2(.25,.19),detail);
            foot=.33;
            material=mix(vec3(.18,.12,.082),dye,.16);
            detail+=.20*exp(-abs(p.y-.13)*88.)+.16*exp(-abs(p.y-.28)*91.);
            if(h.y>.35) {
                float topDetail;
                float top=crate(b,-side,vec2(.165,.13),topDetail);
                if(top<d) { d=top; detail=topDetail; }
            }
            lamp=.32*exp(-max(0.,boxDist(a-vec2(-.09,.03),vec2(.069,.027)))*30.);
        } else if(h.x<.70) {
            // Cast-iron stand with a copper lantern swinging from a short hook.
            foot=.21;
            float post=boxDist(vec2(abs(p.x)-.19,p.y-.43),vec2(.020,.43));
            float cap=boxDist(p-vec2(0,.87),vec2(.222,.027));
            float sway=sin(t*1.23+id)*.125;
            vec2 hung=rot(sway)*(p-vec2(0,.867));
            vec2 q=hung+vec2(0,.25);
            lampPoint=vec2(0,.867)+rot(-sway)*vec2(0,-.25);
            float housing=boxDist(vec2(q.x*(1.+.5*q.y),q.y),vec2(.107,.112));
            float tether=boxDist(hung+vec2(0,.069),vec2(.008,.075));
            float panes=1.-smoothstep(-px,px,boxDist(q,vec2(.083,.085)));
            float mullion=smoothstep(.007,.019,abs(q.x))*smoothstep(.006,.015,abs(q.y+.038));
            d=min(min(post,cap),min(housing,tether));
            lamp=panes*mullion*(.68+.22*exp(-dot(q,q)*117.));
            detail=exp(-abs(housing+.015)*74.)*.37+.12*exp(-abs(post+.006)*103.);
        } else {
            // Fluted bollard with a reflective collar and metal cap.
            d=boxDist(p-vec2(0,.19),vec2(.071,.19));
            d=min(d,boxDist(p-vec2(0,.047),vec2(.106,.047)));
            detail=.23*(.5+.5*cos(p.x*119.))+exp(-abs(p.y-.385)*77.)*.18;
            lamp=exp(-abs(p.y-.29)*57.)*.47;
        }
        float cover=1.-smoothstep(-px,px,d);
        float fog=exp(-z*.057)*(1.-smoothstep(21.,29.,z));
        if(eye<0.) {
            vec2 shadow=(ground-vec2(x,z))/vec2(foot+.12,.22);
            col*=1.-.68*exp(-dot(shadow,shadow)*1.48)*fog;
        }
        if(d<px) {
            float wear=vnoise(p*vec2(31.,65.)+h*6.);
            float patina=vnoise(p*vec2(7.,13.)-h*4.);
            float nick=smoothstep(.77,.92,wear)*(1.-smoothstep(.025,.08,abs(d)));
            float rim=exp(-abs(d+.009)*55.)*(.10+.18*smoothstep(.01,.4,p.y));
            vec3 finish=material*(.26+.62*patina+.19*wear+detail)+spill*(rim+nick*.24);
            vec3 glassTint=mix(dye,vec3(.98,.56,.26),.32);
            col=mix(col,finish+glassTint*lamp*.73,cover*fog);
        }
        if(h.x>=.39 && h.x<.70) {
            float haze=exp(-length((p-lampPoint)*vec2(1.,1.27))*11.);
            col+=mix(dye,spill,.38)*haze*fog*.28;
        }
    }
    return col;
}
// Companion seen from farther down the block. The nearest cells resolve to
// frosted vertical lamps; the distant cells dissolve into bokeh.
vec3 ambientStreet(vec2 ray,float t) {
    float side=sign(ray.x);
    vec2 p=vec2(abs(ray.x),ray.y);
    bool street=p.y<-.25*p.x;
    if(street) {
        p.y=-p.y;
        p.x+=.006*sin(p.y*164.+3.*sin(p.x*22.)+t*.47);
    }
    vec3 col=u_bg*.38;
    for(int i=0;i<4;i++) {
        float depth=exp2(-.87*float(i));
        vec2 h=hash22(vec2(float(i),side));
        vec2 q=p/depth-vec2(.64+h.x*.06,.24+h.y*.12+(street?.48:0.));
        float d=boxDist(q,vec2(.032,.12+h.x*.08));
        vec3 dye=rainbow(h.y+side*.12);
        col+=dye*(.41*exp(-max(d,0.)*43.)+.12*exp(-max(d,0.)*6.))*
            smoothstep(depth*.55,depth*.55+.28,u_intro);
    }
    return aces(col*(street?.39:1.)*(1.-.4*u_alarm));
}
vec3 scene_color(vec2 fc) {
    float t=u_time+u_seed*40.;
    vec2 uv=(fc-u_res*.5)/u_res.y;
    vec2 ray=uv-vec2(.045,-.054)+u_pointer*.014;
    if(u_ambient==1) return ambientStreet(ray,t);
    float travel=u_market_walk==1?12.8*smoothstep(1.0,46.0,u_time):0.;
    float side=ray.x<0.?-1.:1.;
    vec3 tint=mix(u_accent,u_accent2,smoothstep(-.16,.16,ray.x)*.78+.11);
    float fog=fbm(uv*vec2(4.,7.)+vec2(t*.038,-t*.014),3);
    float wallZ=3.2/max(.001,abs(ray.x));
    float streetZ=1.18/max(.001,-ray.y);
    bool street=ray.y<0. && streetZ<wallZ;
    vec2 p=ray;
    float wet=1.,blur=0.,grain=.5;
    vec2 ground=vec2(0);
    if(street) {
        ground=vec2(ray.x*streetZ,streetZ);
        vec2 streetTile=ground+vec2(0,travel);
        wet=smoothstep(.25,.62,vnoise(streetTile*vec2(1.6,2.3)));
        grain=vnoise(streetTile*vec2(8.,27.));
        float age=mod(t,5.2);
        vec2 v=streetTile-vec2((hash11(floor(t/5.2))-.5)*4.7,4.9+floor(travel/5.2)*5.2);
        float r=length(v)-age*.39;
        float drip=sin(r*39.)*exp(-abs(r)*9.-age*.62)*smoothstep(0.,.2,age)*(1.-smoothstep(4.,5.2,age));
        p.x+=(grain-.5)*mix(.037,.008,wet)+.014*drip;
        p.y=-p.y+(vnoise(streetTile*vec2(2.,15.)+t*.22)-.5)*.026;
        blur=mix(.014,.0015,wet);
    }
    vec3 air=mix(tint,vec3(.32,.44,.59),.43)*(.085+.23*fog*fog)*exp(-abs(p.x)*3.);
    float eye=street?-2.36:0.;
    vec3 col=air+facade(p,side,eye,tint,travel);
    // Beyond the last shop, stepped roofs and sparse apartment windows close the vista.
    float tower=floor(p.x*27.);
    float roof=.16+.25*hash11(tower+18.);
    vec2 grid=p*vec2(153.,125.);
    float win=(1.-smoothstep(.16,.40,length(fract(grid)-.5)))*step(.89,lhash2(ivec2(floor(grid))));
    float distant=exp(-abs(p.x)*15.)*(1.-smoothstep(roof,roof+.003,p.y));
    col=mix(col,col*.64+tint*(.012+.17*win),distant);
    // Bloom from the next block lifts the upper alley without flattening the skyline.
    float skylineHaze=exp(-abs(p.x)*10.-abs(p.y-.31)*3.9);
    float aboveRoof=smoothstep(roof-.10,roof+.072,p.y);
    col+=mix(tint,vec3(.24,.39,.68),.67)*skylineHaze*(.068+.19*fog*fog)*aboveRoof;
    if(u_market_walk==1 && !street && p.y>0.) {
        // Cables span the alley at fixed points along the camera path.
        for(int j=0;j<3;j++) {
            float z=8.9+9.*float(j)-travel;
            if(z<.7) continue;
            float x=p.x*z;
            float sag=(2.55+.085*x*x)/z;
            col*=1.-.39*(1.-smoothstep(.0009,.0024,abs(p.y-sag)))*(1.-smoothstep(3.1,3.25,abs(x)));
        }
    } else if(!street && p.y>0.) {
        // Three slack feeder cables silhouetted against the haze overhead.
        for(int j=0;j<3;j++) {
            float sag=.19+.10*float(j)+.065*p.x+.38*p.x*p.x;
            col*=.52+.48*smoothstep(.0008,.003,abs(p.y-sag));
        }
    }
    col+=signs(p,side,fog,blur,t,eye,travel);
    if(u_market_props==1) col=streetProps(col,p,side,eye,travel,t,blur,ground);
    if(street) {
        col*=mix(.22,.61,wet)*(.62+.59*grain);
        col+=tint*.042*grain*exp(-abs(ray.x)*2.);
        if(u_market_props==1) {
            vec2 q=vec2(ray.x*streetZ,streetZ+travel);
            vec2 hatch=vec2(abs(q.x)-2.38,mod(q.y,4.2)-2.10);
            float drain=1.-smoothstep(-.025,.025,boxDist(hatch,vec2(.12,.24)));
            col=mix(col,tint*(.026+.089*pow(.5+.5*cos(hatch.y*73.),3.)),drain*.84);
            float seam=abs(fract(q.y/3.9)-.5)*3.9;
            col*=1.-.29*exp(-seam*45.)*(1.-smoothstep(12.,23.,streetZ));
        }
        float curb=abs(abs(ray.x*streetZ)-3.04);
        col+=tint*.12*exp(-curb*21.)*(.3+.7*grain);
    }
    return aces(col*1.22)*smoothstep(0.,.55,u_intro);
}
