#version 300 es
precision highp float;
uniform highp sampler3D turbulence;
uniform highp sampler2D backdrop,chargeMap;
uniform vec2 storageSize;
uniform vec2 resolution, origin;
uniform float time, scale;
uniform vec4 state; // thinking, acting, approval, failed
uniform bool overlay;
uniform vec3 hot, cold, sun;
uniform int facetCount;
uniform vec3 facets[8];
out vec4 result;
/*CUES*/

float sq(float x) { return x*x; }
float glow(float x) { return 1./sq(1.+x*x); }
float sat(float x) { return clamp(x,0.,1.); }
mat2 turn(float a) { float c=cos(a),s=sin(a); return mat2(c,s,-s,c); }
vec3 paper(vec2 offset) { return texture(backdrop,(gl_FragCoord.xy+scale*offset)/resolution).rgb; }
vec3 screen(vec3 a,vec3 b) { return a+b-a*b; }

// Integrate front to back. The central mass absorbs the rear turn of
// the coil. Its front turn stays visible against the unlit side.
vec4 current(vec3 eye,vec3 ray,float age,float gather) {
    float x=eye.x*(1.+.24*gather);
    x+=state.x*32.*tanh(x/23.);
    float swell=1.+.25*gather;
    // Measure winding in a moving coordinate along the cylinder.
    // The turn spacing follows a traveling compression, so no crossing
    // is tied to a particular point on the glass.
    float drift=.244*age+.2*sin(.137*age);
    float axis=1.45*sin(.047*x-.23*age)+1.29*cos(.021*x+.17*age);
    float dx=x-4.1*sin(.184*age-.47);
    float well=glow(dx/32.);
    float travel=.054*x-drift;
    float winding=travel+.51*sin(travel+.126*age)
                         +.24*sin(1.83*travel-.082*age)+.98*gather;
    float shape=1.-smoothstep(76.,123.,abs(x+4.*sin(.24*age)));
    winding+=state.x*(2.7*tanh(x/22.)+.6*sin(.84*age))
            -state.y*1.09*sin(.53*age)+state.z*.54*sin(.08*x)-state.w*.022*x;
    shape=mix(shape,1.-smoothstep(47.,116.,abs(x)),state.x);
    float turnRadius=(10.1+1.85*sin(.037*x-.19*age))*shape;
    turnRadius*=1.+.23*state.x-.49*state.y-.22*state.z+.16*state.w;
    vec2 center=vec2(axis,0.);
    // Opposing helices share a pitch but separate in radius and depth.
    // Their projected intersections alternate which turn is nearest.
    float lag=winding+3.14159+.52*sin(.031*x+.139*age+.7);
    vec2 mainTurn=turnRadius*vec2(sin(winding),.85*cos(winding));
    vec2 returnTurn=turnRadius*vec2(sin(lag),.85*cos(lag))
                    *(.89+.09*sin(.074*x-.23*age));
    // As the current draws in, the occluder expands in screen space.
    float ellipsoid=sq((eye.x-4.1*sin(.184*age-.47))/(21.5*swell));
    float tilt=.113*dx*sin(age*.29);
    float minor=.103*x-.72*age+.9*sin(.06*x+.18*age);
    vec2 thread=vec2(sin(minor),cos(minor));
    // Flux freezing: a wider stream becomes hollow. Where the two
    // banks rejoin, the squeezed charge lights their common edge.
    float pressure=.5+.5*cos(2.*winding+.7*sin(.42*age));
    float openFlow=1.-pressure;
    // A pinch travels down each turn. Its wake branches toward the
    // nearest cap, then sinks back into the surface.
    float closing=.5+.5*cos(2.*lag-.53*sin(.54*age));
    float phase=age+.83*sin(.22*age)-.084*abs(x);
    float release=pow(.5+.5*cos(.55*phase-1.7),9.);
    float arcAngle=.091*x-.62*age+.6*sin(.056*x+.3*age);
    vec2 arch=turn(.41*arcAngle+.74*age)*vec2(7.8*sin(arcAngle),4.1*sin(2.*arcAngle));
    float catchLight=glow(sin(arcAngle)/.28);
    float stepSize=2.*eye.z/48.;
    vec3 light=vec3(0.);
    float trans=1.;
    vec3 hue=cold*cold*vec3(1.,.86,1.);
    vec3 accent=hot*hot;
    float knot=.5+.5*sin(.077*x+.36*age+.66*sin(.042*x-.17*age));
    float width=5.4+2.3*knot;
    float bulge=.5+.5*cos(.065*x-.31*age);
    vec2 whirl=vec2(sin(minor*.72+.65),cos(minor*.72+.65));
    float density=.48+.52*bulge;
    for(int i=0;i<48;i++) {
        vec3 pos=eye+ray*((float(i)+.5)*stepSize/-ray.z);
        vec2 yz=pos.yz-center;
        vec3 uv=vec3(pos.x*.057+.27*age,turn(-drift)*yz*.155);
        vec3 cloud=textureLod(turbulence,uv/32.,0.).rgb-.5;
        vec3 eddy=textureLod(turbulence,(uv*2.84+cloud*1.76-vec3(age*.91,0.,0.))/32.,0.).rgb-.5;
        vec2 offset=cloud.xy*4.4+eddy.yz*1.88;
        vec2 front=yz-mainTurn-offset;
        vec2 back=yz-returnTurn+offset.yx;
        vec2 windingFrame=turn(.5*minor+.32*age)*front;
        float hollow=length(windingFrame*vec2(.68,1.1));
        float gap=.68+5.84*openFlow;
        float film=glow((hollow-gap+eddy.x*.84)/.88);
        float surface=glow((hollow-gap-1.35+cloud.y)/.49);
        float r=length(front);
        float s=length(back);
        float coreRadius=length(yz+offset*.32);
        vec2 local=pos.yz-vec2(tilt+.69*sin(age*.29),.8);
        // An irregular boundary dissolves into the surrounding currents.
        // Its dim interior turns under the stream crossing the front.
        local.x+=1.8*cloud.z+.72*sin(pos.x*.23+.26*age);
        float shellDistance=sqrt(ellipsoid+sq(local.x/(9.4*swell))+sq(local.y/(8.7*swell)))
                            +cloud.y*.105+eddy.x*.03;
        float eclipse=1.-smoothstep(.69,1.13,shellDistance);
        float skin=glow((shellDistance-1.01)/.113);
        float grazing=1.-smoothstep(.0,6.,abs(local.y));
        float heart=glow(coreRadius/(4.2+2.9*well));
        float mantle=glow((coreRadius-5.1-2.7*well+eddy.y*.91)/.88);
        float sheath=glow(r/width);
        float farSide=glow(s/4.1);
        // A rotating sheet rolls up inside each turn. Its rim catches
        // the hottest light, while suspended material darkens the trough.
        float curl=.92*r+.3*age+.48*sin(.057*x+.47*age)+cloud.z*2.4+eddy.y*1.36;
        vec2 sheet=turn(curl)*front;
        float ridge=glow((sheet.y+.63*sheet.x+eddy.x*1.2)/1.08);
        float shell=glow((r-4.3-1.72*cloud.y-.63*eddy.z)/1.36);
        float inner=glow((s-3.6+cloud.z*2.8+eddy.x)/1.08);
        float lobe=glow(length(front-thread*(1.9+2.4*bulge))/(1.56+1.6*bulge));
        float vein=glow(length(front+whirl*3.+eddy.xz)/1.15);
        float seam=glow(length(back+thread*2.5+eddy.zx*1.34)/1.33);
        float wisp=glow(length(front-thread*5.3+eddy.xy)/.9)*sq(knot);
        float band=glow((s-3.1+cloud.x*2.+eddy.y)/1.28)*farSide;
        float heat=density*(.056*sheath+.69*ridge*sheath+.59*lobe+1.04*vein+.96*wisp);
        heat+=shell*(.055+.21*ridge)+inner*.057;
        // Adjacent layers turn at different speeds. A bright sheet
        // separates into fibers, then gathers back into the same fold.
        float shear=.52*age+.095*x+.8*cloud.y;
        vec2 spun=turn(.32*r+.38*sin(shear))*front;
        float part=2.8*sq(sin(shear));
        float nap=spun.y+sin(.52*spun.x+shear)*part+.65*eddy.z;
        float strands=glow((nap-.42*part)/.43)+.71*glow((nap+.43*part)/.41);
        float comb=.5+.5*cos(5.4*nap+1.35*sin(spun.x*.86+age*.54));
        float fiber=sheath*(strands*.38+ridge*sq(comb)*.57);
        float weft=glow((s-3.35+.91*sin(2.*back.x+age*.7)+eddy.z)/.52)*farSide;
        float keel=glow((hollow-gap+.52)/1.85);
        float skinLight=.42+.58*sq(sin(.73*windingFrame.x+.71*age+.8*cloud.z));
        heat=(heat+fiber*.72)*(.32+.71*pressure)+film*skinLight*.67+surface*.18;
        float squeeze=sq(pressure)*film;
        float shade=glow(hollow/(.4+gap*.73))*openFlow;
        vec2 fold=turn(-.47*minor+.26*age)*back;
        float voidRadius=length(fold*vec2(.72,1.17));
        float bank=voidRadius-.77-5.6*(1.-closing)+eddy.y;
        float silk=glow(bank/.81);
        float split=glow((bank-1.18-.62*sin(.87*fold.x+.8*age))/.46);
        float fibers=.34+.66*sq(sin(.89*fold.x-.81*age+cloud.z*3.));
        // The open banks shed a fine curling fringe. At the pinch
        // the same fringe runs back into the seam and flashes white.
        vec2 strand=front-arch*(1.+.32*openFlow)+eddy.xy*1.78;
        vec2 trace=back+arch.yx*(1.28-.33*closing)+eddy.zx*1.51;
        float arc=glow(length(strand)/1.13);
        float jet=glow(length(trace)/1.09);
        float fray=glow((length(strand)-1.8+cloud.y*1.5)/.57);
        float lace=glow((length(trace)-1.55-cloud.x*1.37)/.53);
        float flame=glow((sheet.y+2.9*sin(.57*sheet.x+minor)+eddy.x)/.7)*shell;
        float foldFire=glow((fold.y+2.6*sin(.62*fold.x-minor)+eddy.y)/.66)*silk;
        heat+=.86*flame+.32*catchLight*sheath;
        float depth=smoothstep(-10.,10.,pos.z);
        vec3 returnHue=mix(hue,accent,.42+.58*smoothstep(-9.,2.,pos.z));
        vec3 emission=hue*(heat*(.49+.56*pressure)+arc+.09*band)+returnHue*((.11*farSide+1.14*seam+.15*band)*(.21+.83*closing)+.39*silk*fibers+.13*split+.76*jet+.59*foldFire);
        emission+=mix(accent,hue,.22)*(.57*arc+.18*fray)
                 +mix(hue,accent,.32)*(.42*jet+.17*lace)
                 +vec3(.94,.91,1.)*(arc*arc*.89+jet*jet*.76+catchLight*(vein*.85+seam*.78));
        emission+=mix(accent,hue,.21)*surface*skinLight*.36+vec3(.82,.95,1.)*squeeze*1.27+vec3(1.,.8,1.)*silk*sq(closing)*1.04;
        emission+=vec3(.87,.96,1.)*fiber*fiber*.82+returnHue*weft*.61;
        emission+=vec3(.96,.98,1.)*(lobe*lobe*.42+vein*vein*1.04+seam*seam*.48*closing+wisp*.94);
        // A dim ember glimpsed through the mass binds both turns together.
        float ember=glow(coreRadius/2.7)*glow(dx/17.);
        emission+=hue*(.024*heart+.17*mantle*well*(.51+cloud.y));
        emission+=accent*ember*(.23+.1*sin(.53*age));
        emission*=1.-.45*eclipse;
        float under=glow((length(yz)-13.6+cloud.z*4.+sin(.052*x+.16*age)*2.)/2.);
        emission+=mix(hue,accent,.25)*under*.093*(.62+cloud.y)*(1.-depth);
        emission*=1.+release*.31;
        vec3 rim=mix(hue,returnHue,.48+.44*sin(.08*x+.31*age));
        float rolling=glow((local.x-.14*dx-1.9*cloud.y-2.6*sin(.16*dx+.41*age)) / 1.85);
        emission+=rim*skin*(.042+.172*grazing+.14*gather)*(.55+.74*cloud.y);
        emission+=eclipse*rim*(.018+.061*rolling+.064*abs(cloud.z));
        float shadow=glow(length(front-vec2(1.4,-2.3))/6.);
        float mass=(.21+.14*well)*heart+.13*sheath+.11*farSide+.16*ridge*sheath
                  +.31*eclipse+.164*shadow;
        shade+=glow(voidRadius/(.89+3.25*(1.-closing)))*(1.-closing);
        emission*=1.-.91*min(1.,shade);
        mass+=.28*shade+.09*keel;
        emission*=.69+.64*depth;
        light+=trans*emission*(.36+.78*depth)*stepSize;
        trans*=exp(-mass*stepSize);
    }
    float drive=.5+.5*cos(.076*x-3.7*age);
    light*=1.+state.y*(1.94*sq(sq(drive))-.35)+state.x*.37-.64*state.w;
    return vec4(light*shape*(.72+.31*gather),1.-(1.-trans)*shape);
}

// Stable identities for the diamonds drifting behind the glass.
float seed(vec2 id) {
    vec3 h=fract(id.xyx*vec3(.1031,.1030,.0973));
    h+=dot(h,h.yzx+33.33);
    return fract((h.x+h.y)*h.z);
}
float inset(vec2 p) {
    return 24.-length(vec2(max(abs(p.x)-96.,0.),p.y));
}
// Store radiance with a reversible shoulder. Multiple rays through
// neighboring faces can now sample the same instant of the storm.
vec4 sampleField(vec2 p) {
    vec2 extent=vec2(120.,24.)*scale;
    vec2 uv=clamp(extent+p*scale,vec2(.5),2.*extent-.5)/storageSize;
    vec4 encoded=texture(chargeMap,uv);
    return vec4(encoded.rgb/max(vec3(.032),1.-encoded.rgb),encoded.a);
}
vec3 splitLight(vec2 p,vec2 offset) {
    return vec3(sampleField(p-offset).r,sampleField(p).g,sampleField(p+offset).b);
}

// Clockwise distance along the unfolded stadium. Both joins have
// the same tangent velocity as the long sides.
float perimeter(vec2 p) {
    float pi=3.14159265;
    float halfLoop=192.+24.*pi;
    float arc=atan(abs(p.y),abs(p.x)-96.);
    float s=abs(p.x)<96.?p.x+96.:
        (p.x>0.?192.+24.*(pi*.5-arc):24.*(arc-pi*.5));
    return (p.y<0.?s:halfLoop+192.-s)/(2.*halfLoop);
}
// Inverse of perimeter, shared by the arriving and drifting glass.
vec2 rimPoint(float fraction,out vec2 outward) {
    float arc=fraction*534.79645;
    if(arc>497.09734) arc-=534.79645;
    bool lower=arc>229.69911;
    if(lower) arc=459.39823-arc;
    float bend=(arc-clamp(arc,0.,192.))/24.;
    outward=vec2(sin(bend),(lower?1.:-1.)*cos(bend));
    return vec2(clamp(arc,0.,192.)-96.,0.)+outward*24.;
}
// Read the bank and its seam along the inward normal. A broad sheet
// near the surface lifts the diamonds. A pinch draws them back.
float driftFront(vec2 p,float age) {
    vec2 radial=p-vec2(clamp(p.x,-96.,96.),0.);
    vec2 n=radial/max(.01,length(radial));
    vec2 rim=p+n*inset(p);
    vec3 bank=sampleField(rim-n*9.).rgb;
    vec3 seam=sampleField(rim-n*15.).rgb;
    float openBank=smoothstep(.025,.59,max(bank.r,max(bank.g,bank.b)));
    float tight=smoothstep(.15,.86,max(min(bank.r,min(bank.g,bank.b)),
                                       min(seam.r,min(seam.g,seam.b))));
    float phase=6.2831853*perimeter(rim);
    float tide=.5-.5*cos(.94*age+.74*cos(phase*2.)+.46*sin(phase*3.+age*.23));
    float spot=.5+.5*cos(phase*8.+.47*age);
    float eddy=spot*spot*glow(sin(.44*age-phase*4.)/.53);
    return .045+.79*tide+.19*openBank+.16*eddy-.32*tight;

}

void main() {
    vec2 p=(gl_FragCoord.xy-origin)/scale;
    float a=abs(p.x),b=abs(p.y);
    vec2 cap=vec2(max(a-96.,0.),b);
    vec2 normal=cap/max(.001,length(cap))*sign(p);
    float edge=inset(p);
    float bay=(p.x+14.*normal.y)/56.;
    float corner=smoothstep(92.,116.,a);
    float peakCut=3.5+1.4*corner;
    float cut=1.-smoothstep(.6,peakCut+1.7,edge);
    float tilt=.5*sin(.036*p.x+.94*normal.y);
    float t=max(0.,time),age=max(0.,t-ignition);
    // One event per 30 s cell. Independent offsets of +/- 4.5 seconds
    // bound successive intervals to 21–39 seconds, with no lattice replay.
    float cell=floor(age/30.);
    float event=cell*30.+20.+4.5*sin(cell*2.39996+.6);
    float shift=age-event;
    float gather=smoothstep(-3.3,-.36,shift)*(1.-smoothstep(.13,4.3,shift));
#ifdef VOLUME_PASS
    if(t<=4.73) {
        result=vec4(0.,0.,0.,1.);
        return;
    }
    vec4 density=current(vec3(p,13.),vec3(0.,0.,-1.),age,gather);
    result=vec4(density.rgb/(1.+density.rgb),density.a);
    return;
#else
    float dimTime=shift+.48*floor(bay)+.24*normal.y;
    float dim=smoothstep(-3.1,-1.1,dimTime)*(1.-smoothstep(.5,3.64,dimTime));
    float call=smoothstep(0.,firstLight,t),ready=smoothstep(1.2,alignment,t);
    float pilot=call*(.85*glow((t-.13)/.119)+.58*glow((t-.48)/.16)
                     +.44*smoothstep(.51,1.29,t));
    float strain=smoothstep(4.96,ignition,t)*(1.-smoothstep(.0,.53,age));
    float pressure=.5+.5*cos(6.*(t-5.)+5.*sq(t-5.));
    float beat=strain*(.67+.33*pressure);
    float arrival=.53+.020*a+.25*sin(.063*p.x+.065*p.y);
    float form=smoothstep(arrival,arrival+1.49,t);
    float live=smoothstep(0.,settled-ignition,age);
    // The first fold forms inside the pilot light. The same material
    // unfolds behind the moving flash, with no cut between the two.
    float build=smoothstep(.48,5.87,t);
    float kindle=smoothstep(4.74,ignition,t);
    float seedRadius=4.+23.*kindle;
    float nucleus=glow(length(p*vec2(.49,1.))/(2.4+6.1*build+5.*kindle));
    float birth=.48*kindle*glow(a/seedRadius);
    float wave=mix(birth,1.,smoothstep(0.,.92,age-.0046*a));
    float charge=.075*call+.925*ready;
    float lamp=.5+.5*sin(.046*p.x+.282*age+.48*sin(.044*p.x-.16*age));
    vec3 tint=mix(cold,hot,.15+.26*lamp);
    vec3 prismHue=tint;
    if(facetCount>1) {
        float k=sat(.5+p.x/215.+.058*p.y/24.)*float(facetCount-1);
        int i=min(int(k),facetCount-2);
        prismHue=mix(facets[i],facets[i+1],k-float(i));
    }

    float diagonal=abs(fract(p.x/78.+.15*sign(p.y))-.5)*2.;
    // An outward front follows the angled channels. Brightness and
    // extinction have the same continuous onset at the moving boundary.
    float delay=.0042*a+.002*b;
    float strike=glow((age-delay-.105)/.172)*smoothstep(0.,.115,age)*(1.-.54*smoothstep(43.,112.,a))
                *(1.-smoothstep(1.2,settled-ignition,age));
    float prism=.27+.73*sq(diagonal);
    vec3 env=paper(vec2(0));
    float amber=state.z;
    prismHue=mix(prismHue,vec3(1.,.56,.09),amber);
    vec2 foot=p-normal*(16.-min(edge,0.));
    vec3 nearWall=sampleField(foot).rgb*.55
                 +sampleField(foot+vec2(5.,3.)).rgb*.25
                 +sampleField(foot-vec2(5.,3.)).rgb*.20;
    vec3 wallColor=nearWall/(1.+nearWall);
    vec3 spill=((cold*.004*lamp+.058*wallColor)*wave*(1.-.32*dim)+(sun+.43)*strike*prism)*glow(min(0.,edge)/6.);
    spill+=wallColor*wave*.067*glow((edge+.7)/1.44)*prism;
    float tide=smoothstep(.54,1.32,age);
    vec3 bounce=wallColor*(.062+.072*max(0.,normal.y))*tide*glow(min(0.,edge)/8.);
    bounce=mix(bounce,vec3(1.,.55,.12)*max(bounce.r,max(bounce.g,bounce.b)),amber);
    vec3 outside=screen(env,(spill+bounce)*smoothstep(-13.,0.,edge));
    // A tide of diamonds behind the casing. Sample the nearest slots
    // along the perimeter so a piece can cross the rim without clipping.
    vec3 dust=vec3(0.);
    if(edge<8. && edge> -13. && tide>0.) {
        float index=floor(perimeter(p)*112.);
        for(int j=-3;j<=3;j++) {
            float slot=mod(index+float(j),112.);
            float r=seed(vec2(slot,11.7));
            float depth=seed(vec2(slot,5.3));
            vec2 n;
            vec2 home=rimPoint((slot+.68*r)/112.,n);
            float swell=smoothstep(.08,.94,driftFront(home,age));
            float drift=.74*age+6.28318*depth+.42*sin(.48*age+slot);
            float lift=-5.+8.7*swell+4.7*sin(drift)+3.2*r;
            vec2 c=home+n*lift
                  +vec2(n.y,-n.x)*3.6*cos(drift);
            vec2 delta=abs(p-c);
            float size=.7+1.11*r;
            float diamond=sat(.5+(size-delta.x-delta.y)*scale*.74);
            float catchLight=(.36+.56*r)*(.42+.58*sq(cos(drift)))*(.47+.53*swell);
            vec3 hue=facetCount>1?prismHue:mix(cold,hot,.5+.47*sin(.046*home.x+1.9*n.y+.28*age));
            dust+=diamond*catchLight*mix(hue,vec3(1.),facetCount>1?.19:.38);
        }
        dust*=tide*(1.-smoothstep(9.,13.,-edge))*(1.-smoothstep(3.,8.,edge));
        dust=mix(dust,vec3(1.,.69,.24)*max(dust.r,max(dust.g,dust.b)),amber);
    }
    outside=screen(outside,dust);
    // Broken pieces of the rim settle before the locks engage.
    // Each fragment has a fixed home and its own arrival time.
    vec3 motes=vec3(0.);
    if(t<4.95 && edge<6. && edge> -19.) {
        for(int j=-2;j<=2;j++) {
            float index=floor(perimeter(p)*79.)+float(j);
            float slot=mod(index,79.);
            float r=seed(vec2(slot,4.3));
            float side=seed(vec2(slot,7.1));
            vec2 outward;
            vec2 home=rimPoint((slot+.68*r)/79.,outward);
            home-=outward;
            float landing=.66+.020*abs(home.x)+1.25*r+.27*sin(.062*home.x+.065*home.y);
            float fall=smoothstep(landing-1.2,landing+.35,t);
            vec2 drift=outward*(3.+11.*side)+vec2(5.*sin(.91*t+slot),1.8*cos(slot+t));
            vec2 delta=abs(p-home-drift*(1.-fall));
            float fragment=sat(.5+(1.08+.56*r-delta.x-delta.y)*scale*.83);
            float intensity=.037+.46*pilot*side+fall*(.56+.37*r);
            motes+=mix(prismHue,vec3(1.),.38)*fragment*intensity
                  *(1.-smoothstep(.68,1.,fall));
        }
    }
    outside=screen(outside,motes);
    if(edge<0.) {
        float alpha=overlay?max(outside.r,max(outside.g,outside.b)):1.;
        result=vec4(outside/max(.001,alpha),alpha);
        return;
    }

    float plane=.025+1.16*cut;
    float slope=.024*sin(.06*p.x+.038*p.y)+tilt*.15*cut;
    vec3 N=normalize(vec3(normal*plane+vec2(slope,0.),1.));
    vec3 ray=refract(vec3(0,0,-1),N,1./1.51);
    vec3 eye=vec3(p,13.-max(0.,5.2-edge)*1.38);
    vec3 rear=normalize(vec3(-normal*plane*.46,1.));
    vec3 exitRay=refract(ray,rear,1.51);
    vec2 displacement=ray.xy*(-2.*eye.z/ray.z)+exitRay.xy*16.;
    vec3 behind=vec3(paper(displacement*.94).r,paper(displacement).g,paper(displacement*1.07).b);
    float wall=.72*cut+.28*(1.-smoothstep(1.,9.,edge));

    float upper=1.-smoothstep(-.9,.9,p.y+.061*p.x+3.);
    vec3 glass=behind*(.112+.34*wall)+vec3(.018,.021,.042)*(.87-.016*p.y)
               +upper*.023*charge;
    vec2 tangent=vec2(normal.y,-normal.x);
    float throwDepth=14.2+edge*1.2;
    eye.xy-=(normal*(throwDepth+corner*26.)+tangent*tilt*12.);
    vec2 q=eye.xy-ray.xy*(eye.z/ray.z);
    vec2 bent=q;
    q=mix(p,q,cut);
    float u=abs(q.x);
    float progress=122.*smoothstep(.86,4.23,t);
    float energize=smoothstep(u-7.,u+2.,progress)*smoothstep(.61,1.15,t);
    float stumble=smoothstep(2.86,3.01,t)*(1.-smoothstep(3.33,3.58,t));
    float fault=1.-.93*stumble*smoothstep(25.,53.,p.x);
    float traveling=glow((u-progress)/7.)*smoothstep(.78,1.24,t)*(1.-ready);
    vec3 metal=vec3(0.);
    // Recessed guide rails and the beveled front of each sliding lock.
    // Place them at different depths along the refracted ray.
    vec2 track=mix(p,q,cut)-ray.xy*6.;
    float path=clamp((abs(track.x)-8.)*.42,0.,11.8);
    float groove=abs(track.y)-path;
    float trace=.58*glow(groove/.66)+.21*glow(groove/2.4)+.17*glow((groove+1.6)/.51);
    float reach=glow((u-92.*(1.-strain))/13.)*strain;
    float leak=glow((abs(track.y)-path+.8)/3.1);
    metal+=mix(cold,prismHue,.6)*leak*(.21*energize+.45*beat)*fault;
    metal+=(prismHue+.23)*trace*(energize*(.48+.38*beat)+traveling+strike*2.+reach)*fault;
    for(int k=0;k<3;k++) {
        float i=float(k);
        float delayLock=.24*sin(i*3.7+sign(p.x)*1.46);
        float catchTime=1.35+i*.93+delayLock;
        float act=smoothstep(catchTime,catchTime+1.32,t);
        float catchFire=glow((t-catchTime-.87)/.17);
        float spark=1.+.37*catchFire+.32*beat;
        if(k==1 && p.x>0.) {
            act*=1.-.94*stumble;
            spark+=.78*glow((t-3.54)/.13);
        }
        // The near lip hides the back wall where the slot tips away.
        float depth=1.-.31*i;
        vec2 lock=q+ray.xy*(8.-i*6.);
        lock.x+=strain*.46*sin(36.*t+i+sign(p.x));
        lock.y*= .88+.12*depth;
        float y=abs(lock.y);
        float tooth=smoothstep(4.+i,5.5+i,y)-smoothstep(8.+i,9.5+i,y);
        float d=abs(lock.x)-33.-i*28.+sqrt(3.+y*y)*(.63-.07*i)+tooth*1.78-(1.-act)*(9.-i*2.);
        float w=5.4-.83*i;
        float inside=d+w;
        float thickness=(1.56+2.4*depth)*(.72+.28*sat(abs(lock.y)/14.));
        float backEdge=inside-thickness;
        float cavity=smoothstep(-.34,.34,inside)*(1.-smoothstep(-.26,.26,backEdge));
        float facing=sat(inside/thickness);
        float recess=1.-smoothstep(w,w+1.1,abs(d));
        float rim=.72*glow(inside/.59)+.22*glow((d-w)/.79);
        float inner=glow(backEdge/.71)*(.46+.54*depth);
        float falloff=1.-smoothstep(7.,19.,abs(lock.y))*.68;
        float polish=(.014+.22*sq(sat((d+w)/(2.*w))))*recess;
        float caustic=glow((abs(lock.y)-5.-3.*i)/5.);
        vec3 lining=mix(mix(cold,hot,.19+.27*i),prismHue,.54)*spark;
        metal+=lining*glow(backEdge/3.)*act*.43;
        float reflected=glow((d+w+2.7)/1.35)*glow((abs(lock.y)-9.)/7.);
        metal*=1.-.78*recess;
        metal+=lining*(cavity*(.11+.58*facing)*(.35+.65*caustic)+.79*inner)
                *falloff*(act+strike);
        metal+=(tint*(polish+.16*reflected)
                +(mix(tint,sun,.25)+.38)*rim)*falloff*(act+strike*1.7);
    }
    // The charge travels inward behind the locks, one pair at a time.
    // Faint, opposed banks are visible before the containment opens.
    float inward=1.-smoothstep(3.66,6.31,t);
    float pull=glow((u-103.*inward)/18.)*smoothstep(3.47,4.,t);
    float bankY=(3.+6.*inward)*sin(q.x*.053-.46*t);
    float strandA=glow((q.y-bankY)/2.9);
    float strandB=glow((q.y+bankY)/2.2);
    vec3 seedLight=mix(hot,prismHue,facetCount>1?.88:.12)*strandA
                  +mix(cold,prismHue,facetCount>1?.88:.12)*strandB;
    float buildup=smoothstep(3.53,5.91,t);
    glass+=seedLight*(.12*buildup+.47*pull+.18*beat)
                *(1.-wave)*(1.-wall)*glow(q.x/115.);
    metal+=leak*(.22+.42*beat)*pull*mix(prismHue,hot,.39);
    glass+=metal*(1.-wall)*(1.-live)*(.49+.51*ready);
    glass+=mix(hot,cold,.5+.5*sin(.078*q.x+t))*(.07*ready+.24*beat)
           *glow((q.y-3.*sin(.08*q.x+t))/4.)*glow(q.x/57.)*(1.-wave);
    vec3 body=glass;
    if(wave>0.) {
        vec2 entry=p+ray.xy*(-eye.z/ray.z);
        vec4 field=sampleField(entry);
        // The crown folds a second path back through the chamber.
        // Dispersion grows with incidence, disappearing at the table.
        bent+=tangent*(.8*tilt);
        vec2 spread=(normal*.49+tangent*tilt*.28)*cut;
        vec3 echo=splitLight(bent,spread);
        vec3 reflection=echo*(.88+.21*tilt*normal.y)/(1.+.51*echo);
        float lip=glow((edge-peakCut)/1.33);
        vec3 ghost=splitLight(mix(entry,bent,.64)+normal*1.6,-spread*.71);
        vec3 transmitted=field.rgb+.14*lip*ghost;
        vec3 lighting=mix(transmitted,reflection*.53+.067*ghost,cut);
        // A continuous spectrum refracts across Golden Era's glass.
        // Preserve the white seam and the luminance of each passing fold.
        if(facetCount>1) {
            float hi=max(lighting.r,max(lighting.g,lighting.b));
            float lo=min(lighting.r,min(lighting.g,lighting.b));
            vec3 dye=prismHue/max(.01,max(prismHue.r,max(prismHue.g,prismHue.b)));
            // Keep the hue of the transmitted light all the way into
            // the hot banks. Only the compressed core goes white.
            float white=lo*smoothstep(.63,1.54,hi);
            vec3 spectral=white+(hi-white)*pow(dye,vec3(1.45));
            lighting=mix(lighting,spectral,.95+.05*cut);
            wallColor=mix(wallColor,dye*max(wallColor.r,max(wallColor.g,wallColor.b)),.87);
        }
        glass+=wallColor*wall*.084;
        body=mix(glass,glass*field.a+lighting,wave);
        if(facetCount==0) {
            vec3 local=wallColor+.34*echo;
            float lit=max(local.r,max(local.g,local.b));
            prismHue=mix(prismHue,local/max(lit,.001),smoothstep(.03,.61,lit)*.91*wave);
        }
    }
    float ember=glow(length(q)/1.65)+.17*glow(length(q)/5.6);
    body+=(sun+.49)*ember*(.14+pilot+.63*charge+beat)*(1.-live);
    body+=(prismHue+.38)*glow(length(q)/(3.+5.*strain))*(.29*pilot+.67*beat)*(1.-wave);
    // Keep the center lit as the release reaches the caps. The
    // soft envelope spans both sides of ignition, including quick wakes.
    float sustain=1.-smoothstep(.11,.95,age);
    vec3 centerHue=mix(prismHue,vec3(1.),.32+.25*kindle);
    body+=centerHue*nucleus*(.17*pilot+.44*build+.72*kindle)*sustain;
    body+=prismHue*glow(length(p)/(5.+13.*build))*.23*build*sustain;
    body+=(sun+.62)*strike*(.29*glow(groove/3.3)+.81*glow(length(q)/14.));
    // Smoked Prism glass with a soft top-left catch and a fine spectral lip.
    float facing=max(0.,dot(normal,vec2(-.6,-.8)));
    float key=glow((p.x+normal.y*66.)/24.);
    float seam=glow((edge-.91)/.79);
    float shine=(.035+.965*charge+.19*beat)*(.34+.66*smoothstep(.4,1.,ready))*(.06+.94*form)*(1.-.14*dim);
    vec3 lip=mix(prismHue,vec3(1.),facetCount>1?.11:.41);
    body+=shine*(wall*(lip*(.068+.22*facing)+wallColor*.16*wave)
         +seam*(.49+.61*facing+.69*key)*lip
         +glow((edge-2.1)/1.24)*(.11*facing+wallColor*.13*wave));
    if(facetCount>1)
        body+=prismHue*shine*(.49*seam+.30*glow((edge-2.3)/1.6));
    body+=(sun+.55)*strike*prism*(1.67*wall+glow((edge-5.)/3.8));
    // The uninterrupted lip occludes the rear layer. The bevel
    // transmits a dimmer copy just inside the polished edge.
    body+=dust*.32*smoothstep(1.,3.,edge);
    float cover=mix(form,1.,smoothstep(1.,8.,edge));
    body+=motes;
    float value=max(body.r,max(body.g,body.b));
    vec3 gold=vec3(1.,.47+.26*sat(value),.046+.21*sat(value))*value;
    body=mix(body,gold+vec3(.075,.03,.001),amber);
    float peak=max(body.r,max(body.g,body.b));
    if(peak>.83) body*= (.83+.4*(peak-.83))/peak;
    body*=.982+.018*cos(3.14159*p.y);
    float coverage=smoothstep(0.,.86/scale,edge)*cover;
    // Transmit a little of the header through the quieter regions.
    // Keep the emitted colors intact under straight-alpha compositing.
    // The upper vault shields the strands from the bright line
    // where the header meets the glass. The foot takes its tint.
    float transmission=mix(.037,.22,smoothstep(-4.,14.,p.y))+.21*wall;
    float opacity=max(1.-transmission,max(body.r,max(body.g,body.b)));
    float alpha=overlay?mix(max(outside.r,max(outside.g,outside.b)),min(1.,opacity),coverage):1.;
    result=vec4(mix(outside,body,coverage)/max(alpha,.001),alpha);
#endif
}
