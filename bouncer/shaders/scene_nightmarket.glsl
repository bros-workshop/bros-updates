// scene: nightmarket
// kind: hero
// fps: 30
// scale: 0.50 0.82 1.00
// pairs: bokeh
// title: stacked tube signs, market stalls and their reflections in the rain
// SPDX-License-Identifier: MIT

uniform int u_market_walk;
uniform float u_market_yaw;
uniform int u_market_props;

// A palette lookup in almost every layer. fract bounds the index, so
// wrapping the next entry takes a comparison instead of integer division.
vec3 marketColor(float t) {
    float f=fract(t)*float(u_nrb);
    int i=int(f)==u_nrb?0:int(f);
    int j=i+1==u_nrb?0:i+1;
    return mix(u_rb[i],u_rb[j],smoothstep(0.,1.,fract(f)));
}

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
    if((key&4u)!=0u) {
        rhs=stroke(p,vec2(-.05,-.09),vec2(-.05,.23));
        rhs=min(rhs,stroke(p,vec2(-.05,.23),vec2(.16,.23)));
        rhs=min(rhs,stroke(p,vec2(-.05,-.09),vec2(.26,-.09)));
        rhs=min(rhs,stroke(p,vec2(.26,-.09),vec2(.26,.1)));
    }
    float g=min(lhs,rhs);
    g=min(g,stroke(p,vec2(-.16,top),vec2(.27,top+.07)));
    if((key&8u)!=0u) g=min(g,stroke(p,vec2(-.12,.075),vec2(.28,.075)));
    if((key&16u)!=0u) g=min(g,stroke(p,vec2(.12,-.09),vec2(.12,-.33)));
    g=min(g,stroke(p,vec2(.19,-.15),vec2((key&32u)!=0u?-.12:.32,-.32)));
    return min(g,length(p-vec2(-.24,-.29))-.026);
}
// Fold the street through its center. Coordinates are meters, Y up, Z into
// the picture. The reflected eye sees the same fixtures from below the road.
const float bay = 4.2;
// Thirty shop bays per ten-minute circuit. Use continuous pavement
// coordinates so neither the rain nor the ground jumps at the seam.
const float blocks = 30.;
const vec3 night = vec3(.014,.023,.045);
const vec3 amber = vec3(1.,.34,.085);

float band(float x,float radius,float px) {
    return 1.-smoothstep(radius-px,radius+px,abs(x));
}
float shop(float z) { return mod(floor(z/bay),blocks); }
float seedOf(float id,float side) { return hash11(id+side*81.+91.); }
// Leave several bays between appearances of a pictogram, even across the
// street. Empty slots are the tall blades with their own tube alphabets.
int motif(float id,float side) {
    // A pair of corner shops and the night kitchen at the crossing.
    int block=int(id)%24;
    if(block==5 && side<0.) return 4;
    if(block==9) return side<0.?9:10;
    if(block==10 && side<0.) return 14;
    if(block==15 && side>0.) return 11;
    if(block==17 && side<0.) return 12;
    if(block==18 && side>0.) return 13;
    if(block==19 && side<0.) return 15;
    if(block==21 && side>0.) return 16;
    if(side>0. && int(id)%9==5) return 0;
    if(side>0. && int(id)%9==7) return 8;
    int slot=(int(id)+(side>0.?3:0))%9;
    return (slot==3 || slot==5 || slot==0 || slot==7)?0:slot;
}

float heart(vec2 p) {
    p.x=abs(p.x);
    vec2 q=p-vec2(.20,.113);
    // Tangent at 45 degrees, signed so the same bend can form a rolled lip.
    float arc=q.y>=(q.x<0.?-.655*q.x:-q.x)?abs(length(q)-.239):length(p-vec2(0,.244));
    float d=min(arc,stroke(p,vec2(.369,-.056),vec2(0,-.425)));
    bool inside=p.y<-.056?p.x<p.y+.425:(length(q)<.239 || (p.x<.2 && p.y<.244));
    return inside?-d:d;
}

vec2 lounge(vec2 q) {
    return vec2(heart(rot(-.17)*(q-vec2(-.165,.068))*.72)/.72,
                heart(rot(.34)*(q-vec2(.405,-.195))*1.23)/1.23);
}

// The stamp for the front, the return and the rear flange. The lounge
// has two joined channel pans. The arcade has a crown and stepped wings.
float pan(vec2 p,vec2 size,float radius,float side,int kind) {
    if(kind==9) {
        vec2 q=vec2(abs(p.x),p.y)/size.x;
        float ear=max(q.y-.23-.72*q.x,q.x-.64);
        float cheek=length(vec2(q.x,max(0.,-.061-q.y)*1.15))-.65;
        float whisker=boxDist(vec2(q.x,q.y+.139),vec2(.736,.084))-.064;
        return (min(max(ear,cheek),whisker)-.036)*size.x;
    }
    if(kind==4) {
        vec2 h=lounge(p*vec2(side,1.)/size.x);
        return min(h.x,h.y)*size.x-.096;
    }
    if(kind==2) {
        float wing=boxDist(p+vec2(0,.121),vec2(.642,.287))-.052;
        float crown=length(p-vec2(0,.181))-.481;
        float foot=boxDist(p+vec2(0,.27),vec2(.512,.199))-.059;
        return min(wing,min(crown,foot));
    }
    return boxDist(p,size-radius)-radius;
}

// Two circuits per sign, including the animated part. Coordinates are
// normalized to the ironwork so small and large models use the same bends.
vec2 picture(vec2 p,int kind,float t) {
    float a=3., b=3.;
    if(kind==1) {
        // A deep bowl, two chopsticks and three drifting curls.
        a=stroke(p,vec2(-.67,.02),vec2(.67,.02));
        a=min(a,stroke(p,vec2(-.24,-.54),vec2(.24,-.54)));
        vec2 arc=vec2(abs(p.x),.182-p.y);
        a=min(a,arc.y>.401*arc.x?abs(length(arc)-.642):length(arc-vec2(.596,.239)));
        a=min(a,stroke(p,vec2(-.46,-.097),vec2(-.35,-.222)));
        b=stroke(p,vec2(.172,.12),vec2(.58,.58));
        b=min(b,stroke(p,vec2(.33,.12),vec2(.69,.45)));
        for(int j=0;j<3;j++) {
            float k=float(j);
            float v=p.y-.038*sin(t*1.63+k);
            float curl=p.x+.32-k*.193+.044*sin(clamp(v,.174,.52)*16.-t*2.+k);
            b=min(b,length(vec2(curl,max(0.,abs(v-.347)-.173))));
        }
    } else if(kind==2) {
        // Fixed lever with a boot, chrome collar, two switches and a
        // reflection in the ball. Only the lamps chase, never the glass.
        vec2 q=rot(.365)*(p-vec2(-.155,-.188));
        a=abs(boxDist(p+vec2(0,.37),vec2(.588,.084))-.059);
        a=min(a,stroke(p,vec2(-.49,-.362),vec2(-.18,-.362)));
        a=min(a,stroke(q,vec2(0,.033),vec2(0,.491)));
        a=min(a,stroke(p,vec2(-.27,-.16),vec2(-.059,-.16)));
        b=abs(length(q-vec2(0,.662))-.188);
        b=min(b,stroke(q,vec2(-.097,.699),vec2(-.036,.758)));
        b=min(b,stroke(vec2(abs(p.x-.337),p.y),vec2(.066,-.145),vec2(.175,-.145)));
    } else if(kind==4) {
        vec2 h=lounge(p);
        a=abs(h.x);
        // A lower-current return inside the original heart. Black sleeve
        // where the second circuit crosses over the older tubing.
        a=min(a,abs(h.x+.125)+.023);
        a=max(a,.071-h.y);
        b=abs(h.y);
    } else if(kind==6) {
        // Coupe, cherry, stem and a meniscus.
        a=stroke(vec2(abs(p.x),p.y),vec2(.59,.31),vec2(0,-.192));
        a=min(a,stroke(p,vec2(-.59,.31),vec2(.59,.31)));
        a=min(a,stroke(p,vec2(0,-.192),vec2(0,-.58)));
        a=min(a,stroke(p,vec2(-.27,-.58),vec2(.27,-.58)));
        b=stroke(p,vec2(-.31,.145),vec2(.31,.145));
        b=min(b,abs(length(p-vec2(.32,.398))-.16));
        b=min(b,stroke(p,vec2(.38,.54),vec2(.56,.692)));
    } else if(kind==9) {
        // The alley cat: ears bent from the same loop as the cheeks,
        // winking eyes on a second circuit and wire whiskers.
        vec2 q=vec2(abs(p.x),p.y);
        a=stroke(q,vec2(.205,.36),vec2(.531,.61));
        a=min(a,stroke(q,vec2(.531,.61),vec2(.526,-.094)));
        a=min(a,stroke(q,vec2(0,.36),vec2(.205,.36)));
        vec2 jaw=vec2(q.x*.83,(p.y+.094)*1.21);
        a=min(a,p.y<-.094?abs(length(jaw)-.437):1.);
        a=min(a,stroke(q,vec2(.393,-.106),vec2(.717,-.045)));
        a=min(a,stroke(q,vec2(.402,-.183),vec2(.683,-.249)));
        b=stroke(q,vec2(.121,.047),vec2(.205,.114));
        b=min(b,stroke(q,vec2(.205,.114),vec2(.296,.053)));
        b=min(b,stroke(q,vec2(.036,-.081),vec2(0,-.119)));
        b=min(b,stroke(q,vec2(0,-.149),vec2(.077,-.213)));
        b=min(b,stroke(q,vec2(.077,-.213),vec2(.15,-.155)));
    } else if(kind==10) {
        // Crescent and a four-point glint.
        float outer=length(p+vec2(.057,0))-.58;
        float inner=length(p-vec2(.208,.174))-.536;
        a=abs(max(outer,-inner));
        vec2 q=abs(p-vec2(.388,.231));
        b=stroke(q,vec2(0,.231),vec2(.061,.056));
        b=min(b,stroke(q,vec2(.061,.056),vec2(.183,0)));
    } else if(kind==11) {
        float r=length(p);
        a=min(abs(r-.602),abs(r-.456)+.014);
        b=abs(r-.206);
        b=min(b,stroke(p,vec2(.252,.051),vec2(.564,.611)));
        b=min(b,stroke(p,vec2(.255,.052),vec2(.189,-.046)));
    } else if(kind==12) {
        vec2 q=rot(-.51)*p;
        float x=abs(q.x)-.193;
        a=stroke(vec2(x,q.y),vec2(0,-.641),vec2(0,.534));
        vec2 bead=vec2(x,q.y-.102-.305*clamp(round((q.y-.102)/.305),-1.,1.));
        b=abs(boxDist(bead,vec2(.057,.062))-.061);
    } else if(kind==13) {
        vec2 q=abs(rot(.28)*p);
        a=abs(boxDist(q,vec2(.357))-.094);
        b=min(abs(length(q-.228)-.049),abs(length(q)-.054));
    } else if(kind==14) {
        // Crimped dumpling with three folds and a little steam.
        vec2 q=vec2(abs(p.x),p.y);
        a=abs(length((p+vec2(0,.225))*vec2(.78,1.))-.496);
        if(p.y<-.225) a=length(q-vec2(.636,-.225));
        a=min(a,stroke(q,vec2(.636,-.225),vec2(.463,-.384)));
        a=min(a,stroke(q,vec2(.463,-.384),vec2(0,-.384)));
        a=min(a,stroke(q,vec2(.274,.22),vec2(.143,.026)));
        a=min(a,stroke(q,vec2(0,.265),vec2(0,.1)));
        b=stroke(q,vec2(.156,.387),vec2(.21,.569));
    } else if(kind==15) {
        vec2 q=vec2(abs(p.x),p.y);
        a=abs(length(p*vec2(.81,1.))-.527);
        if(p.y<0.) a=1.;
        a=min(a,stroke(q,vec2(.65,0),vec2(0,0)));
        a=min(a,stroke(q,vec2(0,.52),vec2(.26,.02)));
        b=stroke(p,vec2(0,.626),vec2(0,-.43));
        if(p.y<-.43) b=min(b,abs(length(p+vec2(.13,.43))-.13));
    } else if(kind==16) {
        vec2 q=rot(-.41)*p;
        q.x=abs(q.x);
        a=stroke(q,vec2(0,.03),vec2(.508,.03));
        a=min(a,stroke(q,vec2(.508,.03),vec2(.681,.175)));
        b=abs(length(q-vec2(.376,-.134))-.085);
    } else {
        // A fish with a forked tail, a gill and a bubble.
        vec2 q=vec2(p.x,abs(p.y));
        vec2 arc=vec2(abs(q.x-.148),q.y+.257);
        a=arc.y>.459*arc.x?abs(length(arc)-.616):length(arc-vec2(.56,.257));
        a=min(a,stroke(q,vec2(-.41,0),vec2(-.71,.31)));
        a=min(a,stroke(q,vec2(-.71,.31),vec2(-.61,0)));
        b=abs(length(p-vec2(.43,.06))-.052);
        vec2 gill=vec2(.579-q.x,q.y);
        b=min(b,gill.y<.68*gill.x?abs(length(gill)-.41):length(gill-vec2(.339,.23)));
        b=min(b,abs(length(p-vec2(.59,.47+.04*sin(t*1.73)))-.09));
    }
    return vec2(a,b);
}

vec3 tubeColor(float g,float aa,float rad,vec3 dye) {
    float glass=band(g,rad,aa)*min(1.,rad/aa);
    float core=band(g,rad*.42,aa)*min(1.,rad*.62/aa);
    vec3 light=dye*(1.06*glass+.54*exp(-g*18.)+.49*exp(-g*52.));
    light+=sqrt(dye)*.55*band(g-rad*.84,.002,aa);
    return light+mix(vec3(1),dye,.18)*core*2.3;
}

vec3 dyeFor(float id,float side,float h,int kind) {
    float u=(side<0.?.25:.75)+floor(id*.5)*.37+mod(id,2.)*.49;
    vec3 d=marketColor(u+.048*(h-.5));
    if(kind==9) d=mix(d,vec3(.18,.88,1.),.67);
    if(kind==10) d=mix(d,vec3(1.,.41,.76),.58);
    if(kind==4) d=mix(d,vec3(1.,.21,.58),.67);
    return d*d*d*.91+d*.09;
}
float ballast(float h,float t) {
    float phase=mod(t+h*27.,27.)-13.;
    float dip=exp(-phase*phase*3.);
    return smoothstep(.13,.92,u_intro)*(.99-.65*dip+.14*u_energy)*(1.-.48*u_alarm);
}

vec3 dyeOf(float id,float side) {
    int kind=motif(id,side);
    return dyeFor(id,side,seedOf(id,side),kind);
}

// The opening block is a little longer to give the bowl and lounge
// room. Five crossings per loop, each visible for part of the approach.
bool crossBay(float id) { return id==4. || (id>=8. && mod(id-8.,6.)==0.); }
bool crossing(float z) { return crossBay(shop(z)); }

vec3 wares(vec3 c,vec2 p,int goods,vec3 light,float aa,float t,float seed);

// The street that runs across the walk. A ray that passes the last
// fascia can see down the side street until it hits the next corner.
// The returning shop fronts face the viewer instead of the main lane.
vec3 sideStreet(vec2 r,float eye,float origin,float side,float t,float px,out float depth) {
    float mouth=origin+2.49/r.x;
    depth=(floor(mouth/bay)+1.)*bay-origin;
    vec2 p=vec2(r.x*depth-2.49,r.y*depth+eye);
    float aa=px*depth;
    float district=shop(mouth);
    float tint=district==8.?0.:.37*district;
    vec3 hue=marketColor((side<0.?.14:.63)+tint);
    hue=mix(hue*hue,side<0.?vec3(1.,.117,.036):vec3(.04,.74,1.),.66);
    vec3 accent=mix(amber,hue,.17);
    float x=p.x,y=p.y;
    float grain=vnoise(p*vec2(17.,43.));
    bool kitchen=(side<0.) != (mod(district,12.)==2.);
    float store=floor(x/3.08);
    float u=mod(x,3.08);
    float edge=min(u,3.08-u);
    float spill=exp(-abs(y-2.36)*.95);
    vec3 c=(night+hue*(.049+.21*spill))*(.57+.52*grain);
    if(y<2.03) {
        // Looking through a deep reveal into a kitchen or a record
        // store. The back wall, shelves and blinds have separate depth.
        float inset=min(.92,(3.08-u)/r.x);
        vec2 back=vec2(u,y)+r*inset;
        vec2 bins=back*(kitchen?vec2(2.36,2.24):vec2(1.92,1.83));
        float slot=lhash2(ivec2(floor(bins)));
        vec2 cell=fract(bins)-.5;
        vec3 interior=mix(hue,accent,slot)*(.081+.19*slot);
        if(kitchen) {
            float jar=boxDist(cell-vec2(0,-.149),vec2(.192,.213))-.026;
            interior*=.42+.58*smoothstep(-.02,.02,jar);
            interior+=accent*.23*band(cell.y+.11,.041,aa)*band(cell.x,.192,.02);
            interior+=accent*.21*band(cell.x-.21,.012,.028)*band(cell.y+.16,.197,.03);
        } else {
            // Mix sleeved records with exposed pressings on angled stands.
            bool leaning=all(equal(floor(bins),vec2(3.,2.)));
            vec2 cover=rot(leaning?-.39:.34*(slot-.5))*(cell+vec2(leaning?.087:0.,0.));
            float disc=length(cover);
            vec3 ink=marketColor(slot+.16);
            ink*=ink;
            interior=(ink*.22+hue*.056)*(.62+.61*slot);
            if(slot<.56) {
                vec3 vinyl=night+accent*(.043+.057*pow(cos(39.*disc),2.));
                interior=mix(interior,vinyl,band(disc,.36,aa*1.95));
                interior=mix(interior,mix(ink,accent,.52)*.52,band(disc,.123,aa*1.95));
            } else {
                float cut=abs(cover.y+cover.x*.38);
                if(cut<.084 || abs(cut-.161)<.023) interior=ink*.46;
                if(disc<.21) interior*=.28;
            }
            interior=mix(interior,night*.59,smoothstep(.41-aa,.43+aa,max(abs(cover.x),abs(cover.y))));
            if(slot<.155) interior=night*(.48+.37*grain);
            interior*=.46+.54*smoothstep(.0,.084,.5-abs(cell.x));
        }
        interior*=.21+.79*smoothstep(.014,.071,.5-abs(cell.y));
        if(inset<.91) interior=(night+hue*.085)*(.32+.67*grain);
        if(u>.182 && u<2.898 && y>.12) {
            c=interior*(.46+.54*smoothstep(.0,.29,y));
            if(kitchen) {
                // Segmented cloth curtain, warm light below, lacquer bar.
                float hem=1.506+.017*cos(u*21.)+.049*sin(u*9.);
                if(y>hem && abs(fract(u*1.95)-.5)<.487) {
                    float pleat=.5+.5*sin(u*39.);
                    c=hue*(.071+.075*pleat+.043*grain);
                    vec2 motif=vec2(fract(u*1.95)-.5,(y-1.777)*2.);
                    c+=accent*.32*band(length(motif)-.246,.018,aa*2.);
                    c+=accent*.34*band(y-hem-.033,.011,aa);
                } else if(y>.85) {
                    float heat=vnoise(vec2(u*6.,y*9.-t*.83));
                    c+=accent*(.29+.53*heat)*exp(-7.*abs(y-1.32)-.83*abs(u-1.5));
                    if(u>.395 && u<2.72)
                        c=wares(c,vec2(u-.356,y),1,hue*.36,aa,t,.42);
                } else {
                    c=(night+hue*.097)*(.39+.47*grain+.18*cos(u*42.));
                    c+=accent*.56*band(y-.812,.018,aa);
                }
            } else {
                if(y<.536) {
                    c=night*.64+interior*.12;
                    // Uneven pile of LP jackets resting below the rack.
                    if(y<.386) {
                        float row=floor((y-.13)*41.);
                        float sleeve=hash11(row+11.);
                        if(abs(back.x-1.48+.078*(sleeve-.5))<.36) {
                            c=mix(hue,accent,sleeve)*(.12+.35*sleeve);
                            c*=.32+.68*smoothstep(.0,.49,fract((y-.13)*41.));
                        }
                    }
                    c+=hue*.36*band(y-.508,.014,aa);
                }
                float glass=fract(u*1.62);
                c+=hue*.11*exp(-abs(u-y*.32-1.8)*3.9);
                c*=.23+.77*smoothstep(.025,.066,min(glass,1.-glass));
                c+=hue*.31*band(glass-.055,.008,aa);
                c+=hue*.49*band(y-.184,.021,aa);
            }
        }
        c*=.31+.69*smoothstep(.0,.36,y);
    } else {
        vec2 brick=p*vec2(2.69,6.);
        brick.x+=floor(brick.y)*.5;
        c*=.62+.38*step(.056,min(fract(brick.x),fract(brick.y)));
        if(y>3.18) {
            vec2 sash=fract((p-vec2(0,3.04))*vec2(.88,.52))-.5;
            float window=boxDist(sash,vec2(.31,.296));
            if(window<.031) c*=.24;
            if(window<0. && abs(sash.x)>.018)
                c+=hue*(.057+.18*hash11(floor(x)+floor(y*.52)*9.))*(.63-sash.y);
        }
        // Lit soffit, folded fascia, inset bulbs and a bent-tube legend.
        if(y<2.22) {
            c=night+hue*.076;
            c+=hue*.93*band(y-2.17,.018,aa);
            c+=accent*band(length(vec2(fract(u*4.)-.5,(y-2.055)*4.)),.09,aa*4.);
        }
        if(abs(y-2.67)<.68) {
            vec2 q=vec2(u-1.54,y-2.67);
            if(!kitchen) q.y-=.06;
            if(kitchen) q*=vec2(1.12,.89);
            float d=boxDist(q,vec2(1.178,.251))-.062;
            c+=hue*.26*exp(-abs(d)*4.)*(1.-smoothstep(.46,.68,abs(y-2.67)));
            if(d<0.) {
                float slot=clamp(round(q.x/.412),-2.,2.);
                vec2 g=(q-vec2(slot*.412,0))/.411;
                float wire=tubing(g,pcg_u(uint(slot+5.+store*11.)*37u));
                c=night*.58+hue*.017+grain*.016;
                c+=tubeColor(wire*.411,aa,.015,hue)*.89;
                c+=accent*.72*band(d+.057,.008,aa);
                float bolt=length(abs(q)-vec2(1.207,.271));
                c+=vec3(.26)*band(bolt,.014,aa);
                c+=hue*.096*band(d+.016,.009,aa);
            }
        }
    }
    if(edge<.133) {
        c=(night+hue*.118)*(.44+3.*edge);
        c+=hue*.47*band(edge-.093,.013,aa);
    }
    // The next premises recede behind a closed steel shutter.
    if(store>0. && y<3.23 && edge>.132) {
        float rib=fract(y*11.);
        c=(night+hue*.093)*(.38+.31*grain+.41*rib);
        c+=hue*band(y-2.17,.022,aa)*.62;
        if(u<.62) {
            c*=.56;
            c+=accent*.46*band(u-.531,.009,aa);
        }
    }
    if(kitchen && store==0. && y>.98 && y<2.19) {
        vec2 lamp=vec2(abs(u-1.54)-1.124,y-1.648);
        float d=length(lamp*vec2(1.,.66))-.172;
        float wire=band(lamp.x,.011,aa)*band(lamp.y-.32,.2,aa);
        c=mix(c,night,wire);
        if(abs(lamp.y)<.223 && d<.0)
            c=vec3(1.,.112,.029)*(.36+.84*exp(-dot(lamp,lamp)*49.))*(.87+.13*cos(y*153.));
        else if(abs(lamp.x)<.097 && abs(lamp.y)<.25) c=night;
        c+=hue*.28*exp(-max(.0,d)*5.7);
    }
    float air=vnoise(p*vec2(.86,1.31)-t*vec2(.068,.12));
    c+=hue*(.081+.22*spill)*(.46+air)*smoothstep(.03,2.83,x);
    c+=hue*(.42+.23*air)*exp(-abs(y-2.64)*2.29-abs(u-1.54)*.44);
    return mix(c,hue*.29+night,smoothstep(4.8,13.,x));
}

// Enamel light box suspended from a transverse rail at the next block.
// Draw at its own depth, in the same back-to-front order as the blades.
vec3 bridge(vec3 c,vec2 p,float aa,float side,float z) {
    if(abs(p.y)>1.14 || p.x>3.49) return c;
    vec3 color=mix(marketColor(.86),amber,.48);
    float rail=band(p.y-.514,.035,aa);
    rail=max(rail,band(p.y-.514-.19*max(0.,p.x-1.17),.011,aa));
    float bracket=band(p.x-3.382,.113,aa)*band(p.y-.724,.298,aa);
    rail=max(rail,bracket);
    float straps=band(p.x-.884,.024,aa)*band(p.y-.389,.128,aa);
    vec3 steel=night+color*(.043+.16*band(p.y-.493,.007,aa));
    steel+=vec3(.19)*band(length(abs(p-vec2(3.38,.724))-vec2(.064,.236)),.019,aa);
    c=mix(c,steel,max(rail,straps)*(1.-smoothstep(21.,30.,z)));
    vec2 q=vec2(p.x*side,p.y);
    float d=boxDist(q,vec2(1.077,.233))-.081;
    float light=exp(-abs(d)*4.6)*(1.-smoothstep(21.,30.,z));
    c+=color*.2*light;
    if(d<aa) {
        float cell=clamp(round(q.x/.416),-2.,2.);
        vec2 local=(q-vec2(cell*.416,0))/.406;
        float g=tubing(local,pcg_u(uint(cell+6.)*83u))*.406;
        vec3 face=night+color*.094+color*.39*band(d+.034,.013,aa);
        face+=tubeColor(g,aa,.019,color*color);
        face+=vec3(.27)*band(length(abs(q)-vec2(1.087,.233)),.014,aa);
        c=mix(c,face,(1.-smoothstep(-aa,aa,d))*(1.-smoothstep(21.,30.,z)));
    }
    return c;
}

// The last block is a stack of silhouettes. A rooftop beacon is visible
// through the gap between the eaves, well above the lock controls.
vec3 skyline(vec2 p,float vapor,float t) {
    vec3 sky=mix(vec3(.055,.125,.22),u_accent2*.19,.4)*(.8+vapor);
    for(int i=0;i<2;i++) {
        float n=float(i);
        vec2 q=p*vec2(13.+n*6.,1.)+vec2(.72+n*.64,0);
        float k=floor(q.x);
        float roof=.19+.26*hash11(k+10.+n*30.)-.14*n;
        if(k==0. && i==0) roof=.345;
        vec2 w=vec2(fract(q.x)*9.,p.y*107.-.3);
        float win=band(fract(w.x)-.5,.25,.09)*band(fract(w.y)-.5,.22,.12);
        float room=lhash2(ivec2(floor(w))+ivec2(k*12.,n));
        float fringe=.009+.034*vapor;
        float mask=1.-smoothstep(roof-fringe,roof+fringe,p.y);
        float mast=band(fract(q.x)-.34,.012,.009)*(1.-smoothstep(roof+.061,roof+.074,p.y));
        mask=max(mask,mast*.74)*(1.-.61*smoothstep(.19,.47,p.y));
        sky=mix(sky,sky*(.61-.26*n)+vec3(.35,.66,.86)*win*smoothstep(.79,1.,room)*.29,mask);
        if(i==0) {
            vec2 a=(p-vec2(-.016,.288))/.037;
            float d=abs(length(a)-.76);
            d=min(d,abs(length(a)-.54)+.014);
            if(abs(a.x)<1. && abs(a.y)<1.) d=min(d,tubing(a*.76,23u));
            vec3 color=marketColor(.29);
            sky+=color*color*(.57*exp(-d*16.)+.21*exp(-d*1.7));
        }
    }
    // A distant tower, visible through the slot between the eaves.
    vec2 tower=p-vec2(.047,.233);
    if(abs(tower.x)<.062 && abs(tower.y)<.153) {
        float n=clamp(round(tower.y/.029),-2.,2.);
        vec2 q=(tower-vec2(0,n*.029))/.027;
        float g=tubing(q,pcg_u(uint(n+5.)*47u));
        vec3 gas=marketColor(.68);
        sky+=gas*gas*(.54*exp(-g*10.)+.137*exp(-abs(tower.x)*58.-abs(tower.y)*10.));
    }
    return sky+vec3(.09,.23,.34)*exp(-abs(p.y)*8.)*(.62+vapor);
}

// Small window transoms and lounge chevrons. The wall coordinate runs
// along the street, so both the brick and the bent tubes foreshorten.
vec3 transom(vec3 c,vec2 p,vec3 dye,float aa,float grit,bool loungeSign,float side,float t) {
    vec2 extent=loungeSign?vec2(.58,.194):vec2(.89,.234);
    float d=boxDist(p,extent-.049)-.049;
    c+=dye*.29*exp(-3.6*max(d,0.))*(.38+grit);
    if(d>.15) return c;
    vec3 iron=(night+dye*.14)*(.26+.63*grit);
    iron+=dye*.31*band(d+.017,.009,aa);
    float bolt=length(abs(p)-extent+.039);
    iron+=vec3(.22)*band(bolt,.015,aa);
    c=mix(c,iron,.82*(1.-smoothstep(-aa,aa,d)));
    float g;
    if(loungeSign) {
        vec2 q=vec2(p.x-.288*clamp(round(p.x/.288),-1.,1.),abs(p.y));
        g=stroke(q,vec2(-.097,.108),vec2(.061,0));
        dye*=.72+.28*sin(t*2.45-2.09*round(p.x/.288));
    } else {
        vec2 q=vec2(p.x*side,p.y)/.316;
        float cell=clamp(round(q.x),-2.,2.);
        q.x-=cell;
        g=tubing(q,pcg_u(uint(cell+4.)*87u))*.316;
        g=min(g,abs(d+.07)*1.89);
    }
    return c+.67*tubeColor(g,aa,.012,dye);
}

// Display goods in shallow bays, behind the counter's rolled iron lip.
// Local coordinates in meters. The front of each basket hides the stems
// and lower tier; the shop lamp only grazes the tops of the piles.
vec3 wares(vec3 c,vec2 p,int goods,vec3 light,float aa,float t,float seed) {
    float bin=floor(p.x/.81);
    float h=hash11(bin+17.*seed);
    vec2 q=vec2(mod(p.x,.81)-.405,p.y-.858);
    float x=abs(q.x);
    float v=q.y;
    vec3 lamp=amber*(.17+.18*h)+light*.47;
    if(goods==1) {
        float grain=vnoise(q*vec2(28.,151.));
        // Bamboo steamers, hoops of split cane, a woven lid and loop.
        float level=.098;
        float height=level*(2.+floor(3.*h));
        float top=height-.035*pow(x/.297,2.);
        if(x<.297 && v<top && v>0.) {
            float hoop=fract((v+height-top)/level);
            float lit=sqrt(max(0.,1.-x*x/.089));
            c=(lamp+vec3(.16,.084,.033))*(.26+.74*lit)*(.66+.33*grain);
            c*=.35+.65*smoothstep(.02,.19,hoop);
            c+=lamp*.48*band(hoop-.81,.052,aa*9.);
            if(x>.24) c*=.48;
        }
        float handle=abs(length(vec2(q.x,(v-height)*1.6))-.056);
        if(v>height) c=mix(c,lamp*.76,band(handle,.011,aa));
        float smoke=v-height;
        if(smoke>0.) {
            float curl=q.x+.071*sin(smoke*13.-t+bin);
            float steam=vnoise(vec2(curl*11.,smoke*7.-t*.78));
            c+=vec3(.11,.096,.078)*exp(-abs(curl)*7.-smoke*3.1)*steam*smoothstep(.0,.063,smoke);
        }
    } else if(goods==2) {
        // Colored glass, short necks and two bands of paper.
        vec2 b=vec2(mod(q.x+.36,.144)-.072,v);
        float k=hash11(floor((q.x+.36)/.144)+h);
        float height=.236+k*.14;
        float width=.056-.033*smoothstep(height-.115,height-.061,v);
        if(abs(b.x)<width && x<.36 && v<height && v>0.) {
            vec3 glass=mix(vec3(.013,.095,.067),vec3(.159,.055,.013),step(.63,k));
            c=glass*(.43+.53*k)+light*.16;
            if(abs(v-.129)<.045 || v>height-.022) c=lamp*.61;
            c+=lamp*band(b.x+.58*width,.006,aa)*(.46+.56*k);
        }
    } else if(goods==3) {
        // Silver fish laid nose to tail on crushed ice.
        float grain=vnoise(q*vec2(28.,151.));
        float ice=vnoise(q*39.);
        if(x<.37 && v<.14+.055*ice) c=(vec3(.091,.139,.18)+lamp*.32)*ice;
        for(int j=0;j<2;j++) {
            vec2 f=rot(.14)*(q-vec2(.0,.115+.098*float(j)));
            f.x*=j==0?1.:-1.;
            float body=length(f*vec2(.26,1.));
            if(body<.059 || (f.x<-.16 && f.x>-.27 && abs(f.y)<(-.16-f.x)*.63)) {
                c=(light*.36+vec3(.11,.164,.182))*(.87-7.5*f.y)*(.57+grain);
                c+=vec3(.3)*band(f.y+.022,.006,aa);
                c*=1.-band(length(f-vec2(.163,.012)),.014,aa);
            }
        }
    } else if(goods==4) {
        // Records peeking above the dividers.
        vec2 sleeve=vec2(mod(q.x,.39)-.195,v-.21);
        if(abs(sleeve.x)<.18 && abs(sleeve.y)<.19) {
            float d=length(sleeve);
            c=mix(lamp,light,h)*.58;
            if(d<.167) c=night*.48+lamp*(.08+.17*pow(sin(d*174.),2.));
            if(d<.061) c=amber*.49;
            if(d<.011) c=night;
        }
    } else {
        // Three shrinking, offset tiers with a single variety per stall.
        for(int j=2;j>=0;j--) {
            float row=float(j);
            vec2 cell=vec2((q.x+.033*row)/.103,(v-.115-row*.075)/.103);
            float k=hash11(floor(cell.x)+row*12.+bin);
            vec2 f=vec2(fract(cell.x)-.5,cell.y+.24*(k-.45));
            float rr=dot(f,f)*(3.65+1.85*k);
            if(x<.345-.053*row && rr<1. && (row<1. || k>.17)) {
                vec3 peel=mix(vec3(.62,.146,.015),vec3(.33,.42,.039),step(.53,seed));
                float bulb=sqrt(1.-rr);
                float lightness=max(.0,.62*bulb+.55*f.y-.31*f.x);
                c=peel*(.074+.37*lightness)*(.47+.53*k)+light*.11;
                c+=lamp*.31*exp(-dot(f+vec2(.174,-.25),f+vec2(.174,-.25))*73.);
                if(k>.6 && f.y>.28 && abs(f.x+.62*f.y)<.09) c*=vec3(.20,.51,.16);
            }
        }
    }
    if(goods!=1 && x<.333+.34*v && v<.092+.032*x && v>0.) {
        float weave=.5+.5*sin(v*293.+1.45*sin(q.x*147.));
        c=(vec3(.067,.035,.014)+lamp*.25)*(.55+.45*weave);
        if(v>.078+.032*x) c+=lamp*.29;
    }
    return c;
}

// Project the wall, the recessed shop and its counter on separate planes.
// A ray leaving a shop through the side sees the timber reveal first.
vec3 shops(vec2 r,float eye,float origin,float side,float t,float px,out float depth) {
    float inv=1./max(.001,r.x);
    float front=2.68*inv;
    float z=origin+front;
    float y=eye+r.y*front;
    float id=shop(z), s=seedOf(id,side);
    float u=mod(z,bay);
    vec3 dye=dyeFor(id,side,s,motif(id,side))*ballast(s,t);
    vec3 wood=vec3(.091,.047,.036);
    float aa=max(.003,px*front);
    float grit=.58*vnoise(vec2(z*14.,y*17.))+.42*vnoise(vec2(z*53.,y*49.));
    float spill=.076+.36*exp(-abs(u-1.25)*.79-abs(y-2.4)*.73);
    vec3 light=night+dye*spill;
    // The next sign casts light back across the end of the preceding bay.
    vec3 bounce=dyeOf(shop(z+bay),side)*ballast(seedOf(shop(z+bay),side),t);
    bounce*=.32*exp(-.87*(bay-u)-.61*abs(y-2.14));
    light+=bounce;
    depth=front;
    vec3 c=light*(.57+.56*grit);
    // Sloping canvas from the fascia to the wall. The scalloped hem casts
    // a shadow across the fabric, and the tube colors catch the wet folds.
    // Leave a clear aisle between the widest swinging pan and the hem.
    // Lantern hooks sit 45 mm out from the new fascia.
    float lip=2.49*inv;
    float seam=origin+lip;
    float v=eye+lip*r.y;
    float fold=cos(seam*18.);
    float hem=2.055+.055*pow(.5+.5*fold,3.);
    if(v>hem && v<2.38) {
        float edge=exp(-abs(v-hem-.016)*78.);
        vec3 cloth=dyeOf(shop(seam),side);
        float stripe=step(.5,fract(seam*1.43));
        c=(night+cloth*(.104+.047*stripe+.043*fold+.22*edge))*(.52+.57*grit);
        if(v>2.32) c*=.39;
        if(mod(seam,bay)<.048) c*=.26;
        c+=bounce*.48;
        depth=lip;
        return c;
    } else if(v>2.38) {
        float roof=(2.38-eye-.41*2.49)/max(.001,r.y-.41*r.x);
        if(roof>lip && roof<3.51*inv) {
            float rib=fract((roof+origin)*1.43);
            c=(night+dyeOf(shop(roof+origin),side)*.055)*(.52+.42*grit+.18*step(.5,rib));
            c*=.36+.64*smoothstep(.01,.06,rib);
            depth=roof;
            return c;
        }
    }

    if(y<2.32) {
        if(u>.21 && u<3.92 && y>.09) {
            float back=min(3.72*inv,front+3.92-u);
            vec2 b=vec2(origin+back,eye+r.y*back);
            depth=back;
            float reveal=step(back,3.72*inv-.001);
            int kind=motif(id,side);
            bool counter=kind!=4 && kind!=2 && s>=.19 && u<3.25 && y<1.62;
            if(reveal>.5) {
                c=(wood*.26+light*.46)*(.5+.45*grit)*(.37+.63*fract(back*r.x*6.));
            } else if(kind==4) {
                float folds=pow(.5+.5*cos(u*29.),2.);
                c=light*(.29+.53*folds)*(.64+.39*grit);
                c+=dye*.34*exp(-abs(u-2.12)*13.)*(1.-smoothstep(.4,1.6,y));
            } else if(kind==2) {
                vec2 cab=vec2(fract(b.x*1.35)-.5,b.y-1.38);
                c=light*.19;
                float crt=boxDist(cab,vec2(.28,.18))-.05;
                vec3 glow=marketColor(hash11(floor(b.x*1.35)));
                c+=glow*(.18+.083*sin(b.y*154.))*exp(-max(0.,crt)*17.);
                c+=glow*band(cab.y-.44,.041,.02)*band(cab.x,.34,.01)*.41;
                c+=amber*band(cab.y+.34,.014,.01)*band(cab.x,.026,.01);
            } else if(s<.19 || u>3.25) {
                // Shutter and door in a cool recess.
                float slat=sin(b.y*86.);
                c=light*(.42+.18*slat+.27*grit);
                c+=light*band(b.y-1.05,.013,aa)*.9;
            } else if(!counter || y>=.86) {
                float frame=abs(fract(b.x*1.2)-.5);
                float glass=smoothstep(.045,.085,frame);
                vec2 jar=vec2(b.x*6.,b.y*2.8);
                vec2 f=fract(jar)-.5;
                float h=lhash2(ivec2(floor(jar)));
                float bottle=band(f.x,.29-.15*smoothstep(.02,.14,f.y),.05)
                            *band(f.y+.18,.21+.16*h,.028);
                vec3 bulb=mix(amber,dye,.23+.47*s)*(.34+.05*sin(t*.85+id));
                c=night+bulb*(.2+.86*glass)*(.52+.3*h)*(.35+.65*grit);
                c*=1.-.74*bottle;
                c+=bulb*bottle*band(f.x+.17,.03,.05);
                c*=smoothstep(.01,.1,fract(jar.y));
                c*=.23+.77*smoothstep(.03,.37,2.35-b.y);
            }
            if(counter) {
                // Stained vertical boards, a rounded metal lip and trays of fruit.
                if(y<.86) {
                    float plank=fract(z*5.6);
                    c=(wood*.32+light*.84)*(.48+.45*grit+.19*plank);
                    c*=.39+.61*smoothstep(.01,.06,plank);
                    c*=.42+.58*smoothstep(.05,.77,y);
                    c+=light*band(y-.74,.025,aa)*.73;
                    if(y>.79) c=light*(.37+1.56*exp(-abs(y-.84)*110.));
                    depth=front;
                } else {
                    int goods=int(mod(id+(side<0.?0.:2.),5.));
                    if(kind==1 || kind==14) goods=1;
                    if(kind==6 || kind==10) goods=2;
                    if(kind==8 || kind==9) goods=3;
                    if(kind==11) goods=4;
                    c=wares(c,vec2(u,y),goods,light,aa,t,s);
                    if(y<.97) depth=front;

                }
            }
        } else {
            float pipe=abs(u-.115);
            if(pipe<.061) c=light*(.29+1.28*exp(-abs(pipe-.029)*105.)+band(fract(y*1.6)-.5,.035,.01));
            c*=.35+.65*smoothstep(.02,.45,y);
        }
        c+=(light*.145+bounce*.31)*(.6+.57*grit)*smoothstep(.03,.51,y);
        int signKind=motif(id,side);
        if(front<16. && (signKind==4 || signKind==1 || signKind==6) && y>.64) {
            bool entry=signKind==4;
            vec2 q=vec2(u,y)-(entry?vec2(2.31,1.47):vec2(2.46,1.63));
            // A patch of brick beneath the canopy or the folded shutter.
            if(!entry && abs(q.y)<.336 && abs(q.x)<1.17) {
                vec2 brick=q*vec2(3.,7.);
                brick.x+=floor(brick.y)*.5;
                float joint=min(fract(brick.x),fract(brick.y));
                c=(night+dye*.13+wood*.22)*(.42+.67*grit)*(.48+.52*smoothstep(.02,.096,joint));
            }
            vec3 tube=entry?mix(dye,amber,.26):mix(dye,amber,.64);
            c=transom(c,q,tube*smoothstep(.65,1.16,y)*(1.-smoothstep(11.,16.,front)),aa,grit,entry,side,t);
        }
    } else {
        depth=3.5*inv;
        vec2 wall=vec2(origin+depth,eye+r.y*depth);
        vec2 q=wall/vec2(2.1,2.45);
        vec2 p=fract(q)-.5;
        float h=lhash2(ivec2(floor(q)));
        float window=boxDist(p,vec2(.33,.30));
        vec2 brick=wall*vec2(2.4,6.);
        brick.x+=floor(brick.y)*.5;
        float mortar=step(.06,fract(brick.x))*step(.09,fract(brick.y));
        vec3 wash=dyeOf(shop(wall.x),side)*exp(-.63*abs(wall.y-3.4));
        c=(night+wash*.29)*(.6+.4*grit)*(.75+.25*mortar);
        if(window<.025) {
            c*=.38;
            if(window<-.008) {
                vec3 glow=mix(vec3(.12,.30,.54),amber,h);
                c+=glow*(.043+.31*pow(h,8.))*(.76-.68*p.y);
                c+=wash*.095*smoothstep(-.35,.34,p.x);
                c*=.26+.74*smoothstep(.012,.022,abs(p.x));
                c*=.44+.56*smoothstep(.013,.025,abs(p.y-.14));
            }
            if(p.y<-.28) c+=wash*.09;
        }
        if(abs(p.x)>.451) c*=.32;
        // Different roof heights and offset service rooms break the
        // silhouette into terraces. Fog softens each roof on its own.
        if(wall.y>5.8) {
            float roofId=shop(wall.x);
            float room=mod(wall.x,bay);
            float slope=smoothstep(3.41,bay,room);
            float height=mix(hash11(roofId+side*43.),hash11(mod(roofId+1.,blocks)+side*43.),slope);
            float parapet=8.2+3.9*height+.97*smoothstep(.57,1.02,room)*(1.-smoothstep(2.64,3.17,room));
            float veil=vnoise(wall*vec2(.49,.83)+vec2(.035,-.046)*t);
            depth+=46.*smoothstep(parapet-2.16,parapet+.69,wall.y+.9*(veil-.5));
        }
    }

    return c;
}

// Two points on the back of each pan share a welded frame. Shallow
// signs hang from a truss. Tall blades bolt straight to the two rails.
// Work in the bracket plane, except for the plates on the masonry.
vec3 mounting(vec3 c,vec2 r,vec2 offset,float z,float depth,vec2 size,
              float tilt,float x,float center,vec3 dye,float aa,int kind) {
    float wall=3.5-x;
    vec2 p=offset+r*.092;
    if(p.x<-.59 || p.x>wall+.18 || abs(p.y)>size.y+1.28) return c;
    bool drop=size.y<.81;
    float top=drop?max(size.y+.19,3.34-center):size.y*.61;
    float bottom=drop?top+.42:max(3.025-center,-size.y*.61);
    vec2 a=rot(-tilt)*(drop?vec2(-.28,.13):vec2(0.,size.y*.56));
    vec2 b=rot(-tilt)*(drop?vec2(.28,.13):vec2(0.,-size.y*.56));
    if(kind==4) {
        a=rot(-tilt)*vec2(-.332,.119);
        b=rot(-tilt)*vec2(.199,.054);
    }
    float start=drop?a.x-.057:min(a.x,b.x)-.054;
    float y=p.y-top;
    float fade=1.-smoothstep(16.,27.,z);
    vec3 lit=night+.43*dye*exp(-.93*max(0.,p.x-size.x));
    // Bolts on both sides of the socket, and a conduit disappearing
    // through a gland above the plate. Project along the actual wall.
    if(p.x>wall-.35 && z<19.) {
        float dw=3.479/max(.001,r.x)-z;
        vec2 q=vec2(dw-.092,offset.y+r.y*dw);
        float dy=min(abs(q.y-top),abs(q.y-bottom));
        float plate=boxDist(vec2(q.x,dy),vec2(.194,.139))-.019;
        float bolt=length(abs(vec2(q.x,dy))-vec2(.135,.086));
        float pipe=stroke(q,vec2(.046,top),vec2(.046,max(top,bottom)+.32));
        vec3 steel=lit*(.14+.43*band(plate+.021,.009,aa));
        steel+=vec3(.27)*band(bolt,.029,aa);
        if(z+dw<=depth+.02) c=mix(c,steel,fade*(1.-smoothstep(-aa,aa,min(plate,pipe-.024))));
    }
    if(z+.092>depth+.012 || p.x>wall || p.x<start-.06) return c;
    float bar=boxDist(p-vec2(.5*(wall+start),top),vec2(.5*(wall-start),.037));
    float tie=stroke(p,vec2(start+.13,top),vec2(wall,bottom))-.017;
    float links;
    if(drop) {
        links=min(stroke(p,a,vec2(a.x,top)),stroke(p,b,vec2(b.x,top)))-.022;
    } else {
        bar=min(bar,boxDist(p-vec2(.5*(wall+start),bottom),vec2(.5*(wall-start),.034)));
        links=stroke(p,vec2(start+.066,bottom),vec2(start+.066,top))-.03;
    }
    float iron=min(bar,min(tie,links));
    float topFace=smoothstep(.002,.026,y);
    float hot=band(iron+.008,.006,aa)*(.14+.86*topFace);
    float under=band(y+.028,.011,aa);
    float rivet=length(vec2(min(abs(p.x-a.x),abs(p.x-b.x)),y));
    vec3 metal=lit*(.19+.55*hot-.13*under)+vec3(.012+.023*hot);
    metal+=vec3(.25)*band(rivet,.015,aa);
    c=mix(c,metal,fade*(1.-smoothstep(-aa,aa,iron)));
    if(z<17.) {
        // Weatherproof ballast with a lid, ferrules and a service loop.
        float tx=wall-.25;
        float u=clamp((p.x-b.x)/max(.01,tx-b.x),0.,1.);
        float inlet=drop?top-.041:b.y;
        float cable=p.y-mix(inlet,top-.093,u)+.89*u*(1.-u);
        if(p.x>b.x && p.x<tx)
            c=mix(c,lit*.13,band(cable,.011,aa)*min(1.,.013/aa));
        vec2 box=p-vec2(tx,top-.128);
        float transformer=boxDist(box,vec2(.151,.072))-.022;
        vec3 paint=lit*(.22+.69*band(transformer+.014,.007,aa));
        paint+=vec3(.07)*band(box.y-.046,.006,aa);
        paint+=vec3(.26)*band(length(abs(box)-vec2(.124,.052)),.012,aa);
        c=mix(c,paint,1.-smoothstep(-aa,aa,transformer));
    }
    return c;
}

// Cut through a column of damp air around each sign. Walk from the far
// block toward the eye so opaque cases hide more distant tubing and haze.
vec3 neon(vec3 c,vec2 r,float eye,float origin,float side,float depth,float t,float px,float vapor,float sight,out vec3 glints,out vec3 trails) {
    glints=vec3(0);
    trails=vec3(0);
    float start=floor(origin/bay);
    // Cut the back-to-front walk at the first opaque surface, with
    // room for the halo. A rail is always behind the front of its bay.
    float stop=depth+1.6;
    if(eye>0.) stop=min(stop,5.18/max(.001,r.x));
    int last=min(10,int(floor((origin+stop)/bay)-start));
    for(int i=last;i>=0;i--) {
        float index=start+float(i);
        float id=mod(index,blocks);
        if(crossBay(id)) continue;
        float h=seedOf(id,side);
        if(id==9.) {
            float rail=index*bay+2.42-origin-(side>0.?.78:-.03);
            if(rail>.45 && rail<min(depth,30.))
                c=bridge(c,r*rail-vec2(0,4.33-eye),rail*px,side,rail);
        }
        float z=index*bay+(.68+.64*h)-origin;
        if(z<.72 || z>depth+1.6) continue;
        vec2 hit=r*z;
        if(eye>0. && (hit.x>5.18 || hit.y>10.2)) continue;
        int kind=motif(id,side);
        bool broad=mod(id+(side<0.?1.:0.),4.)==1.;
        float count=broad?4.:3.+floor(h*2.96);
        float pitch=broad?.395:.545+.082*h;
        vec2 size=vec2(.625,.5*count+.19)*pitch;
        if(broad) size=size.yx;
        float x=broad?1.592:1.74+.18*h;
        float base=(broad?2.31:2.11)+.39*h;
        if(kind==0 && !broad) base+=side<0.?1.94:.47;
        bool roundCase=kind==1 || kind==6 || kind==10 || kind==11 || kind==15;
        if(kind!=0) {
            size=kind==2?vec2(.706,.645):vec2(.644,.61);
            x=kind==2?1.642:1.783+.04*h;
            if((kind==6 && side>0.) || (kind==4 && side<0.)) x=kind==4?.866:1.035;
            base=kind==2?2.04:2.09+.08*h;
            if(kind==6 && side<0.) base+=3.27;
            if(kind>=9) {
                float scale=kind==9?1.13:kind==10?1.04:kind==14?.84:.76+.42*h;
                size*=scale;
                x=2.411-size.x;
                base+=kind==14?3.94:kind==10?.26:.04;
            }
            if(kind==4 && side<0.) base-=.28;
        }
        if(id==10. && side>0.) {
            x-=.39;
            base-=.23;
        }
        float tilt=(h>.5?1.:-1.)*(.116+.066*h);
        if(kind==4) tilt=.195;
        if(kind==6) tilt=-.204+.028*sin(t*1.12+h);
        if(kind==2) tilt=-.163;
        if(kind==1) tilt=.047;
        if(kind==9) tilt=-.098;
        if(kind==10) tilt=.092;
        if(kind==0 && mod(id,9.)==5. && side>0.) {
            size=vec2(.205,1.04);
            pitch=.39;
            count=5.;
            broad=false;
            x=2.043;
            base=3.86;
        }
        vec2 offset=hit-vec2(x,base+size.y-eye);
        // The reflector has a smaller footprint than the mist. Keep
        // the full reflected highlight even outside the mist bounds.
        bool halo=abs(offset.x)<=size.x+.24*size.y+2.29 &&
                  abs(offset.y)<=size.y+.24*size.x+2.29;
        if(!halo && eye>0. && hit.x>3.66) continue;
        vec3 dye=dyeFor(id,side,h,kind);
        float power=ballast(h,t)*(1.-smoothstep(34.,42.,z));
        float air=exp(-.033*z);
        float aa=max(.002,px*z*.78);
        bool mount=eye>0. && z<27. && offset.x>-.59 && offset.x<3.65-x &&
                   abs(offset.y)<size.y+1.36 && z<depth+.38;
        if(eye<0.) {
            // The rough component has a long vertical footprint at grazing
            // incidence. It shares its hue and ballast with the real tubes.
            float cone=exp(-abs(offset.x)*3.6/(.55+size.x)-abs(offset.y)*.41);
            glints+=dye*power*air*cone*smoothstep(.09,.32,r.x*z);
            // Long, broken highlights at grazing angles. Project the hot
            // strokes toward the eye instead of moving the mirror image.
            if(z<17.) {
                float axis=min(.78,x/z)*.91;
                float dx=(sight-axis)*z;
                float spread=.15+.34*size.x;
                float flank=abs(dx)/spread;
                float hot=exp(-flank*2.2)+.48*exp(-abs(flank-1.04)*4.6);
                float reachEye=smoothstep(.12,1.48,r.y*z)*(1.-smoothstep(11.,17.,z));
                trails+=dye*power*air*reachEye*(hot+.18*exp(-flank*.73))*smoothstep(.08,.38,x);
            }
        }
        if(mount) c=mounting(c,r,offset,z,depth,size,tilt,x,base+size.y,dye*power,aa,kind);
        if(!halo) continue;
        mat2 turn=rot(tilt);
        vec2 p=turn*offset;
        float radius=roundCase?size.y:(kind==9?.24:kind==14?.31:.078);
        vec2 slope=turn*r;
        float d=boxDist(p,size-radius)-radius;
        if((kind==4 || kind==2 || kind==9) && d<.86)
            d=mix(pan(p,size,radius,side,kind),d,smoothstep(.31,.86,d));
        float reach=1.-smoothstep(.79,2.28,d);
        if(reach<=0.) continue;
        float fog=reach*power*air*(.08+1.89*vapor)*smoothstep(-1.5,.15,depth-z);
        if(eye>0.) fog*=smoothstep(.02,.86,r.x*z)*(1.-.63*smoothstep(14.,31.,z));
        // Two scales of scatter. The inner halo follows the rolled pan.
        // The long falloff belongs to the air, cut off at the nearest
        // opaque surface. Keep a dark gap at the end of the street.
        float haze=exp(-abs(offset.x)*1.16-abs(offset.y)*.70);
        c+=dye*fog*.39*haze;
        if(eye>0. && z<29.) {
            float path=smoothstep(1.,13.,z)*(1.-smoothstep(14.,25.,z));
            float radial=max(0.,d);
            float body=exp(-radial*radial*(1.46-.61*path));
            float cloud=power*air*reach*(.34+.79*vapor)*smoothstep(-.94,.29,depth-z);
            c+=dye*cloud*smoothstep(.02,.86,r.x*z)*body*(.17+.14*path);
            if(z<15. && offset.y<size.y+.42) {
                vec2 shaft=offset+vec2(.14*sin(offset.y*2.+t*.43+h*6.),size.y+.29);
                float wisps=vnoise(shaft*vec2(2.1,3.7)-t*vec2(.17,.32));
                float plume=exp(-1.49*shaft.x*shaft.x-.77*shaft.y*shaft.y);
                float down=max(0.,-offset.y);
                float beam=offset.x+.27*down-.16*wisps;
                float rays=exp(-abs(beam)*4.3)+.43*exp(-abs(beam+.49)*7.);
                float veil=plume*(.072+.38*wisps)+rays*.34*exp(-down*.63)*smoothstep(.2,.86,down);
                c+=mix(dye,sqrt(dye),.21)*fog*veil*(1.-smoothstep(10.,15.,z))
                   *(1.-smoothstep(.0,.42,offset.y-size.y));
            }
        }
        if(z<=depth) {
            // Drops collect at the low edge of the rolled channel.
            if(z<12. && d>0. && eye>0.) {
                vec2 low=kind==4?vec2(-.064*side,-.415):
                         kind==2?vec2(.459,-.528):vec2(0.,-size.y);
                vec2 drip=offset-rot(-tilt)*low;
                float age=fract(t*.84+h*18.);
                float bead=length(vec2(drip.x,(drip.y+1.71*age*age)/(.98+5.*age)));
                c+=band(bead,.009,aa)*(.17+.51*dye)*(1.-age);
            }
            // Sample the folded return behind the face, including its
            // two beads. Use the intermediate section at grazing angles.
            if(d<.35 && d>0.) {
                float back=pan(p+slope*.17,size,radius,side,kind);
                float shell=min(back,pan(p+slope*.085,size,radius,side,kind));
                float seam=band(back+.017,.004,aa);
                vec3 edge=night*.55+dye*(.025+.083*seam+.08*band(d,.011,aa));
                edge+=vec3(.032)*band(fract((p.x+p.y)*4.)-.5,.025,aa*4.);
                c=mix(c,edge,1.-smoothstep(-aa,aa,shell));
            }
            if(d<aa) {
                float frame=abs(d+.057);
                float grain=vnoise(p*vec2(49.,19.)+h);
                float rim=band(d+.018,.009,aa);
                float line=band(d+.039,.004,aa);
                vec3 enamel=night*.52+dye*(.01+.018*grain);
                enamel+=rim*(.06+dye*.23)*(.31+grain)+line*(.013+.052*dye);
                // Rivets around the rolled edge, with a dark washer.
                float theta=atan(p.y,p.x);
                float along=(kind==1 || kind==6)?theta*2.54648:
                    (kind==4?theta*3.81972:(abs(p.x)-size.x>abs(p.y)-size.y?p.y:p.x)*4.);
                float screw=length(vec2(fract(along+.5)-.5,(d+.027)*4.))*.25;
                enamel*=1.-.79*band(screw,.023,aa);
                enamel+=(.34+dye*.31)*band(screw,.011,aa)*min(1.,.011/aa);
                // Tubes sit 45 mm proud of the reflector. A second
                // projection gives the spacers and their shadows parallax.
                vec2 tube=p-slope*.045;
                vec2 g=vec2(1.);
                vec3 trim=kind==4?vec3(1.,.166,.54):mix(marketColor(.02),vec3(1.,.31,.12),.43);
                trim*=trim;
                if(kind==0) {
                    vec2 local=(broad?tube.yx:tube)/pitch;
                    float cell=floor(local.y+.5*count);
                    vec2 gp=vec2(local.x,fract(local.y+.5*count)-.5);
                    if(broad) gp=gp.yx;
                    gp.x*=side;
                    if(cell>=0. && cell<count && abs(local.x)<.49)
                        g.x=pitch*tubing(gp,pcg_u(uint(cell)*67u+uint(id+1.)*37u+(side<0.?57u:0u)));
                } else {
                    g=picture(tube*vec2(side,1.)/size.x,kind,t)*size.x;
                }
                if(kind!=4 && kind!=2 && kind!=9) g.x=min(g.x,frame*1.55);
                if(kind==9) enamel+=dye*.29*band(frame,.007,aa);
                if(kind==14) {
                    vec3 glass=mix(amber,dye,.51);
                    enamel+=glass*(.21+.084*grain)*smoothstep(.049,.136,-d);
                }
                float nearTube=min(g.x,g.y);
                float clip=abs(fract((tube.x+.68*tube.y)*4.6+h)-.5)/4.6;
                float post=band(clip,.009,aa)*band(nearTube,.041,aa);
                enamel+=post*(.064+sqrt(dye)*.15);
                float joint=band(clip-.033,.008,aa)*band(nearTube,.012,aa);
                float sleeve=kind==0?joint*step(.88,fract(floor((tube.x+.68*tube.y)*4.6+h)*.37)):0.;
                vec3 light=tubeColor(g.x,aa,kind==0?.019:.022,dye)+tubeColor(g.y,aa,.018,trim);
                light*=1.-sleeve*.94;
                if(kind>0 && kind<=8 && z<12.) {
                    // Black return wire and crimp collars at the two
                    // terminals. Leave a cap of hot glass just past each.
                    vec2 q=tube*vec2(side,1.)/size.x;
                    vec2 endA=kind==1?vec2(-.67,.02):kind==2?vec2(-.49,-.362):
                              kind==4?vec2(-.089,-.507):kind==6?vec2(-.27,-.58):vec2(-.71,.31);
                    vec2 endB=kind==1?vec2(-.46,-.097):kind==2?vec2(-.18,-.362):
                              kind==4?vec2(-.108,-.38):kind==6?vec2(.27,-.58):vec2(-.71,-.31);
                    float socket=min(length(q-endA),length(q-endB))*size.x;
                    float lead=stroke(q,endA,endB)*size.x;
                    enamel*=1.-.74*band(lead,.009,aa);
                    light*=1.-.82*band(socket,.014,aa);
                    enamel+=vec3(.14)*band(socket-.017,.004,aa);
                }
                if(kind==2 || kind==4) {
                    // Porcelain sockets on the marquee wings, a diagonal
                    // row of amber globes leading down the lounge sign.
                    vec2 bulbs=kind==2?vec2(abs(p.x)-.604,p.y+.123):
                        rot(.61)*(p*vec2(side,1.)-vec2(-.256,-.268));
                    float row=kind==2?bulbs.y:bulbs.x;
                    float lamp=length(vec2((kind==2?bulbs.x:bulbs.y),row-.103*clamp(round(row/.103),-2.,2.)));
                    enamel*=1.-.89*band(lamp,.044,aa);
                    float phase=1.+.19*sin(3.*t-round(row/.103)*1.25);
                    light+=vec3(1.,.49,.18)*phase*(1.62*band(lamp,.024,aa)+.52*exp(-lamp*29.));
                    if(kind==2) {
                        enamel+=mix(dye,amber,.16)*(.027+.027*grain)*smoothstep(.054,.12,-d);
                        light+=amber*.77*band(frame,.006,aa)*(.48+grain);
                    }
                }
                float cover=(1.-smoothstep(-aa,aa,d))*(1.-smoothstep(22.,40.,z));
                c=mix(c,enamel+light*power*air,cover);
            }
        }
        if(eye>0.) {
            float scatter=exp(-abs(d)*3.6)*(.22+.06*smoothstep(4.,13.,z));
            c+=dye*fog*scatter*smoothstep(-.18,.03,d);
        }
        c+=dye*fog*((kind==4?.112:.24)*exp(-max(d,0.)*1.72)+(kind==4?.04:.22)*exp(-abs(d+.055)*10.));
    }
    return c;
}

// Ribbed paper shades hung in pairs. A thin crescent of reflected shop
// light separates the dark caps from the awning.
vec3 lamps(vec3 c,vec2 r,float eye,float origin,float side,float depth,float t,float px) {
    float z=2.445/max(.001,r.x);
    if(z>22.) return c;
    // At a corner the tensioner pulls the last 45 mm of stand-off
    // back to the fascia. Terminate on the jamb's plane on both sides.
    float jamb=2.49/r.x;
    if(crossing(origin+jamb)) return c;
    float along=mod(origin+jamb,bay);
    float corner=bay;
    if(along<.4 && crossing(origin+jamb-bay)) corner=along;
    if(along>bay-.4 && crossing(origin+jamb+bay)) corner=bay-along;
    z=mix(jamb,z,smoothstep(.046,.39,corner));
    float a=origin+z;
    float y=eye+r.y*z;
    if(y<.76 || y>2.94) return c;
    float k=floor((a+.36)/2.1);
    float hang=k*2.1+.69;
    float h=seedOf(mod(k,blocks*2.),side);
    float dz=hang-origin;
    // The cable and lamp pivot use the same sag at the middle of
    // each span. A short strap at either end bolts into the valance.
    float u=(a-hang)/1.05;
    float support=2.115+.206*u*u;
    float cableAA=px*z*sqrt(1.+.16*u*u/(r.x*r.x));
    float line=band(y-support,.009,cableAA)*min(1.,.014/cableAA);
    float clampEnd=band(corner-.038,.04,px*z)*band(y-2.222,.105,px*z);
    line=max(line,clampEnd);
    float strap=band(abs(u)-1.,.026,px*z)*band(y-2.301,.071,px*z);
    if(z<depth+.04) {
        vec3 iron=night*.64+.048*dyeOf(shop(a),side);
        iron+=vec3(.26)*band(length(vec2(corner-.038,y-2.264)),.015,px*z);
        c=mix(c,iron,max(strap,line)*.88);
    }
    if(h<.22 || mod(mod(k,blocks*2.),18.)==1. || crossing(hang)) return c;
    if(dz<.5 || dz>depth+.32) return c;
    float sway=.082*sin(1.43*t+6.*h);
    vec2 p=rot(sway)*vec2((r.x*dz-2.445)/sqrt(1.+r.x*r.x),eye+dz*r.y-2.115);
    float aa=max(.002,px*dz);
    vec2 q=p+vec2(0,.36+.053*h);
    float d=length(q*vec2(1.,.79))-.173;
    vec3 light=mix(amber,dyeOf(shop(hang),side),.14+.76*step(.5,h));
    light=light*(light*.53+.29)+vec3(.04,.016,.016);
    if(abs(q.y)<.195 && d<aa) {
        float rib=pow(.5+.5*cos(q.y*233.),3.);
        float center=exp(-dot(q,q)*51.);
        vec3 paper=light*(.14+1.13*center)*(1.-.32*rib);
        c=mix(c,paper,1.-smoothstep(-aa,aa,d));
    } else if(abs(p.x)<.078 && abs(q.y)<.225) {
        c=night*.52+light*band(abs(q.y)-.212,.006,aa)*.31;
    } else if(p.y<.042 && q.y>-.32) {
        float cap=length(p);
        float hook=band(cap-.027,.008,aa)*step(-.022,p.y);
        float chain=max(band(p.x+.012,.009,aa)*step(p.y,-.018),hook);
        vec3 metal=night*.67+light*(.048+.23*band(cap-.034,.005,aa));
        c=mix(c,metal,chain);
    }
    return c+light*.26*exp(-max(0.,d)*9.);
}

// Intersect the near end, lid and side of a solid slatted box. Clip the
// reflected view at pavement level. The iron posts share the same curb.
vec3 fixtures(vec3 c,vec2 r,float eye,float origin,float side,float depth,float px) {
    float z=2.01/max(.001,r.x);
    if(z>21. || eye+r.y*z>1.25 || r.x<.08) return c;
    float stop=floor((z+origin+bay-1.19)/bay)*bay+.42;
    float h=seedOf(shop(stop),side);
    vec3 dye=dyeOf(shop(stop),side);
    float farZ=min(2.58/r.x,stop-origin+.77);
    float nearZ=max(2.01/r.x,stop-origin);
    float top=.41+.23*step(.49,h);
    float lid=(top-eye)/min(-.001,r.y);
    float hit=max(nearZ,lid);
    float y=eye+hit*r.y;
    if(!crossing(stop) && h>.19 && hit<min(depth,farZ) && y>=0. && y<=top+.001) {
        float x=r.x*hit;
        bool end=nearZ==stop-origin;
        vec2 p=vec2(end?x-2.01:origin+hit-stop,y);
        vec2 size=vec2(end?.57:.77,top);
        if(hit==lid) { p=vec2(x-2.01,origin+hit-stop); size=vec2(.57,.77); }
        vec2 dist=min(p,size-p);
        float edge=min(dist.x,dist.y);
        bool roof=hit==lid;
        float aa=px*hit;
        float moisture=vnoise(p*vec2(12.,7.)+h);
        float grain=vnoise(p*vec2(24.,178.)+moisture*2.);
        float cut=fract(p.y*(h>.49?8.:10.)+.18);
        float value=.42+.36*grain+.23*moisture;
        float chip=vnoise(p*91.);
        vec3 wood=mix(vec3(.087,.042,.023),vec3(.172,.102,.053),h);
        vec3 wash=mix(dye,dyeOf(shop(stop-bay),side),.14);
        if(edge>.048) {
            value*=.64+.36*hash11(floor(p.y*8.)+h);
            value*=.22+.78*smoothstep(.018,.144,cut);
            if(!roof && h>.49) {
                float brace=abs(p.x/size.x-p.y/size.y)*size.y;
                if(brace<.054) value=.68+.39*vnoise(p.yx*vec2(9.,105.)-p.xx*92.);
                else if(brace<.082) value*=.32;
            }
        }
        if(edge<.009+.014*chip) wood+=vec3(.083,.053,.021)*chip;
        if(abs(edge-.048)<.006) value*=.27;
        if(dist.x<.048 || dist.y<.048) value*=.72+.19*grain;
        if(length(dist-.026)<.01) value=.36+chip;
        c=(wood+wash*.106)*value*(roof?1.19:end?.62:.96);
        if(roof) c+=wash*(.03+.29*smoothstep(.44,.86,moisture))*grain;
        // A rain cover turns over the ends on one stack. Others have
        // battens, rusted strap corners or hand holds between the trays.
        float flap=top-.085-.051*sin(p.x*7.+h)-.018*grain;
        if(h>.68 && (roof || y>flap)) {
            float fold=vnoise(p*vec2(26.,4.));
            c=(night+wash*.127+vec3(.013,.028,.023))*(.42+.88*fold);
            if(roof) c+=wash*.21*moisture;
            else c+=wash*.039*band(y-flap,.009,aa);
        } else if(!roof) {
            float handle=boxDist(vec2(p.x-size.x*.5,y-top+.09),vec2(.065,.008))-.018;
            c*=.18+.82*smoothstep(-aa,aa,handle);
            if(dist.x<.032) c=mix(c,night+wash*.13,.42+.4*grain);
            if(h<.49) c*=.29+.71*smoothstep(.006,.024,abs(y-.205));
        }
        c*=.24+.76*smoothstep(.0,.27,y);
    }
    float post=floor((1.99/r.x+origin+.5)/bay)*bay+2.68-origin;
    if(!crossing(post+origin) && seedOf(shop(post+origin),side)<.66 && mod(shop(post+origin),9.)!=0. && post>0. && post<depth) {
        dye=dyeOf(shop(post+origin),side);
        float x=(r.x*post-1.99)/sqrt(1.+r.x*r.x);
        y=eye+r.y*post;
        if(y>0. && y<.57 && abs(x)<(y<.07?.102:.072)) {
            float glint=exp(-abs(x-.039)*135.);
            float face=sqrt(max(0.,1.-x*x/.0052));
            c=(night+dye*.083)*(.38+face*.61+1.46*glint);
            c+=dye*band(y-.45,.026,px*post)*(.07+.26*face+.15*glint);
            if(y>.527) c+=dye*.17*face;
            if(y>.55-.02*face) c=night+dye*(.08+.22*face);
            if(y<.085) c*=.38;
        }
    }
    return c;
}

float rain(vec2 p,float t,float scale) {
    p.x+=.094*p.y;
    vec2 grid=p*scale;
    float k=hash11(floor(grid.x));
    grid.y=grid.y*.19+t*(3.2+2.5*k);
    vec2 q=fract(grid)-.5;
    vec2 h=hash22(floor(grid)+31.);
    return smoothstep(.64,1.,h.y)*band(q.x-.69*(h.x-.5),.032,.047)*band(q.y,.15,.14);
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
        vec3 dye=marketColor(h.y+side*.12);
        col+=dye*(.41*exp(-max(d,0.)*43.)+.12*exp(-max(d,0.)*6.))*
            smoothstep(depth*.55,depth*.55+.28,u_intro);
    }
    return aces(col*(street?.39:1.)*(1.-.4*u_alarm));
}

vec3 scene_color(vec2 fc) {
    float t=u_time+u_seed*40.;
    vec2 uv=(fc-u_res*.5)/u_res.y;
    vec2 ray=(uv-vec2(.018,.039)+u_pointer*.014)*1.14;
    if(u_ambient==1) return ambientStreet(ray,t);
    if(u_market_yaw!=0.) {
        // Rotate the view ray, keeping the street and its reflection together.
        float s=sin(u_market_yaw), c=cos(u_market_yaw);
        ray=vec2(c*ray.x+s,ray.y)/max(.01,c-s*ray.x);
    }
    float travel=0.;
    if(u_market_walk==1) {
        float lead=.002*u_time-.94*(1.-exp(-.14*u_time));
        travel=.21*u_time+lead*(1.-smoothstep(300.,600.,u_time));
    }
    float side=ray.x<0.?-1.:1.;
    float origin=travel+(side<0.?.03:-.78);
    vec2 r=vec2(abs(ray.x),ray.y);
    float px=1.14/u_res.y;
    float eye=1.14;
    float dist=eye/max(.001,-r.y);
    // Only the road inside this opening is visible. A later crossing
    // must never reflect over the shops at the far side of this one.
    float aperture=origin+2.49/max(.001,r.x);
    bool junction=crossing(aperture) && floor((origin+dist)/bay)==floor(aperture/bay);
    bool wet=(dist*r.x<2.68 || junction) && r.y<0.;
    float grit=.5, pool=0., ripple=0.;
    float edge=1.-smoothstep(11.,36.,dist);
    vec2 ground=vec2(r.x*dist,origin+dist);
    if(wet) {
        vec2 a=vec2(ray.x*dist,travel+dist);
        float paving=.69*vnoise(a*vec2(1.43,1.7))+.31*vnoise(a*vec2(5.4,6.1));
        grit=vnoise(a*vec2(67.,118.));
        float chop=vnoise(a*vec2(8.,56.)+vec2(0,t*.29));
        pool=smoothstep(.39,.51,paving+.049*(chop-.5)+.029*(grit-.5));
        vec2 f=fract(a)-.5;
        vec2 h=hash22(floor(a)+122.);
        float age=fract(t*.73+h.x);
        float radius=length(f-.45*(h-.5));
        float wave=radius-age*.23;
        ripple=cos(wave*159.)*exp(-abs(wave)*35.)*age*(1.-age)*4.*(1.-smoothstep(.20,.267,radius));
        r.y=-r.y;
        r+=edge*vec2(.19,.98)*(mix(.19,.008,pool)*(chop-.5)+.056*ripple);
        r.x=max(.0001,r.x+edge*(grit-.5)*mix(.037,.0019,pool));
        eye=-eye;
    }

    float vapor=fbm(ray*vec2(4.,6.)+vec2(t*.049,-t*.019),3);
    float depth=90.;
    vec3 c=vec3(0);
    if(r.x>.054) {
        if(crossing(origin+2.49/r.x)) c=sideStreet(r,eye,origin,side,t,px,depth);
        else c=shops(r,eye,origin,side,t,px,depth);
    }
    // The skyline survives only beyond the walls or in distant water.
    vec3 sky=vec3(0);
    if(depth>28. || (wet && dist>23.))
        sky=skyline(vec2(side*r.x,r.y),vapor,t);
    float mist=1.-exp(-max(0.,depth-4.)*(.011+.029*vapor));
    vec3 air=vec3(.048,.135,.23)*(.32+1.16*vapor);
    c=mix(mix(c,air,mist),sky,smoothstep(28.,44.,depth));
    if(!wet && r.y>0.) {
        for(int i=0;i<4;i++) {
            float line=floor(travel/7.)+float(i)+1.;
            float z=line*7.-travel;
            if(z>depth || z<1.) continue;
            float x=ray.x*z;
            float y=r.y*z-3.6-.081*x*x-.41*sin(line*2.71)-x*.12;
            float cable=min(abs(y),abs(y-.19-.055*x));
            c*=1.-.79*band(cable,.012,z*px)*(1.-smoothstep(17.,26.,z));
        }
    }
    vec3 glints,trails;
    float tooth=wet?vnoise(ground*vec2(15.,131.)):.5;
    float sight=abs(ray.x)+((tooth-.5)*.057+(grit-.5)*.07)*mix(1.,.34,pool)+.022*ripple;
    c=neon(c,r,eye,origin,side,depth,t,px,vapor,sight,glints,trails);
    c=lamps(c,r,eye,origin,side,depth,t,px);
    if(u_market_props==1) c=fixtures(c,r,eye,origin,side,depth,px);
    if(wet) {
        float fresnel=.62+.35*smoothstep(3.,16.,dist);
        float asphalt=.092+.28*grit*grit;
        c*=mix(1.,mix(asphalt,.88,pool)*fresnel,edge);
        c+=glints*(.31+.51*grit)*(.68+.52*pool)*(.66+.45*vnoise(ground*vec2(18.,99.)));
        c=mix(c,sky,smoothstep(23.,45.,dist));
        float breakup=smoothstep(.28,.8,tooth*.69+.31*grit);
        c+=trails*edge*(.033+.48*breakup)*(.31+.93*pool)*(.25+1.26*grit);
        c+=night*(.39+.79*grit)+vec3(.071)*abs(ripple)*pool*edge;
        if(u_market_props==1 && !crossing(ground.y)) {
            vec2 q=vec2(ground.x,mod(ground.y+.78,bay)-.78);
            float h=seedOf(shop(ground.y),side);
            float d=h>.19?boxDist(q-vec2(2.295,.805),vec2(.285,.385)):1.;
            if(h<.66 && mod(shop(ground.y),9.)!=0.) d=min(d,length(q-vec2(1.99,2.68))-.103);
            c*=1.-edge*.91*exp(-max(0.,d)*9.);
        }
        if(!crossing(ground.y)) c*=1.-edge*.69*(1.-smoothstep(.0,.32,2.68-ground.x));
    }
    // Geometry above the waterline occludes both the road and its reflection.
    if(wet && u_market_props==1)
        c=fixtures(c,vec2(abs(ray.x),ray.y),1.14,origin,side,dist,px);
    float streak=rain(ray,t,39.)+.53*rain(ray,t+3.,78.);
    c+=streak*(night*1.6+sqrt(max(c,vec3(0)))*.33);
    c*=1.-.29*dot(uv,uv);
    return aces(c*1.19)*smoothstep(0.,.55,u_intro);
}
