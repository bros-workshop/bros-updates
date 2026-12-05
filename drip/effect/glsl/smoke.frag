#include "fx_common.glsl"
uniform sampler2D uFiber;
uniform vec3 uSmokeMuted, uSmokeSurface, uSmokeAccent;
in vec2 vUv;
flat in float vPaper;
out vec4 fragColor;
float fiber(vec2 p) {return texture(uFiber,p/8.).r;}

float frontBase(vec2 uv, vec2 seed, out vec2 p, out vec2 warp) {
    p=uv-vec2(.5,.51);
    p.x=abs(p.x+.011*sin(p.y*11.+uSeed*5.));
    p+=vec2(.009,.006)*sin(uv*18.+uSeed*9.);
    float broad=fiber(p*12.+seed)-.5;
    warp=vec2(broad,fiber(p.yx*14.+seed+31.)-.5);
    vec2 q=p+.086*warp;
    float d=min(length((q-vec2(.115,-.075))*vec2(1.04,1.24)),
                min(.058+length((q-vec2(.03,.18))*vec2(1.40,.94)),
                    .092+length((q-vec2(.29,.115))*vec2(1.,1.40))));
    return d*1.36+.037+.085*broad;
}
float softNoise(vec2 p) {
    return textureLod(uFiber,p/8.,2.5).r;
}

// Use a stream function to bend the rising density into eddies.
vec2 curl(vec2 p) {
    const float e = .18;
    float dx = softNoise(p+vec2(e,0.))-softNoise(p-vec2(e,0.));
    float dy = softNoise(p+vec2(0.,e))-softNoise(p-vec2(0.,e));
    return vec2(dy,-dx);
}

vec4 clouds(vec2 uv, float age, vec2 seed, int layers, bool compact) {
    float start = smoothstep(.015,.135,uProgress);
    float finish = 1.-smoothstep(.67,.96,uProgress);
    float life = start*finish;
    float trailing = smoothstep(.64,.85,uProgress);
    vec2 p = uv*vec2(boxAspect(),1.);
    vec2 stream = p*2.4+seed*.43+vec2(0.,uProgress*.40);
    vec2 eddy = compact ? .72*(textureLod(uFiber,stream/8.,3.).gb-.5) : curl(stream);
    vec4 cloud = vec4(0.);
    const vec2 key = vec2(-.28,-.39);
    // Carry deck chroma while lifting dark surface colors into pale suspended smoke.
    const vec3 luminance = vec3(.2126,.7152,.0722);
    vec3 bodyColor = mix(uSmokeMuted,uSmokeSurface,.24);
    vec3 tint = vec3(.788)+(bodyColor-dot(bodyColor,luminance))*1.08;
    vec3 rimColor = vec3(.92)+(uSmokeAccent-dot(uSmokeAccent,luminance))*.26;
    for (int i=0; i<layers; ++i) {
        float depth = float(i);
        float lift = uProgress*(.60+.13*depth);
        vec2 flow = p*3.7+seed*.66+vec2(1.7*depth,lift-depth*.85);
        flow += (1.65+.25*depth)*eddy;
        float soft, mass, slope;
        if (compact) {
            soft = textureLod(uFiber,flow/8.,3.).r;
            mass = soft;
            slope = soft-textureLod(uFiber,(flow+key)/8.,3.).r;
        } else {
            soft = softNoise(flow);
            mass = .80*soft+.20*softNoise(flow*1.83+vec2(8.2,-5.3));
            slope = soft-softNoise(flow+key);
        }
        float shadow = smoothstep(.015,.20,-slope)*smoothstep(.39,.66,mass);
        float rim = smoothstep(.03,.22,slope);
        vec3 ash = mix(tint,tint*mix(.49,.88,trailing),shadow);
        ash = mix(ash,rimColor,rim*.42);
        float front = age+.10-depth*.042+.19*(soft-.5);
        float band = 1.-smoothstep(.054,.25,abs(front));
        float thickness = smoothstep(.37,.72,mass);
        if (i==2) {
            float fringe = smoothstep(.09,.16,abs(front))*(1.-smoothstep(.17,.26,abs(front)));
            thickness += .11*fringe*smoothstep(.44,.71,fiber(flow*3.6));
        }
        float density = compact ? (layers == 1 ? .68 : .50) : .44;
        float alpha = life*band*thickness*(density-.075*depth)*mix(1.,.74,trailing);
        cloud += (1.-cloud.a)*vec4(ash*alpha,alpha);
    }
    return cloud;
}

void main() {
    if(uProgress>=.985) {fragColor=canvasColor(vUv); return;}
    // Scale volume sampling with framebuffer coverage and the Send quality tier.
    bool large = uBox.z*uBox.w > 1500000.;
    bool chill = uQuality < .7;
    int layers = 3-int(large)-int(chill);
    bool compact = large || chill;
    // Preserve the folded front and capillary detail in the window reveal.
    vec2 seed=vec2(uSeed*57.,uSeed*39.);
    vec2 p, warp;
    float base=frontBase(vUv,seed,p,warp);
    if(uProgress<base-.49) {fragColor=vec4(0);return;}
    if(uProgress>base+.48) {fragColor=canvasColor(vUv);return;}
    vec4 source=canvasColor(vUv);
    float fine=fiber(p*74.+seed+warp*3.);
    float silk=compact ? fine : fiber(p*vec2(165.,78.)+seed+warp*8.);
    float feathery=.074*(fine-.5)+.044*(silk-.5);
    float arrival=base+feathery;
    // Finish seating the outer edges beneath the departing upper wisp.
    float pageProgress=uProgress+.13*smoothstep(.64,.94,uProgress);
    if(uMatte==1) {
        float reveal=smoothstep(arrival+.12,arrival+.32,pageProgress);
        fragColor=vec4(vec3(source.r*reveal),1.);return;
    }
    float pageAge=pageProgress-arrival;
    vec4 page=vec4(0.);
    if(pageAge>=.26) {
        page=source;
    } else if(pageAge>-.175 && source.a>0.) {
        // The glyph-sensitive mask only needs the canvas taps at its moving edge.
        vec2 tap=2.3*uScale/uBox.zw;
        vec4 field=source;
        if (!compact) {
            vec4 diagonal = canvasColor(vUv+tap)+canvasColor(vUv-tap);
            field = .48*source+.13*(diagonal+canvasColor(vUv+vec2(-tap.x,tap.y))+canvasColor(vUv+vec2(tap.x,-tap.y)));
        }
        float lum=dot(field.rgb,vec3(.21,.72,.07))/max(.015,field.a);
        float affinity=clamp(mix(lum,1.-lum,vPaper),0.,1.);
        float age=pageAge+.15*affinity;
        float wet=smoothstep(-.025,.09,age)*smoothstep(0.,.055,uProgress);
        float body=smoothstep(.018,.26,age);
        page=source*(wet*mix(.37+.59*affinity,1.,body));
    }
    if(uProgress<=.015 || uProgress>=.96) {fragColor=page;return;}
    float lift=.079*smoothstep(.13,.83,uProgress)+.07*smoothstep(.64,.92,uProgress);
    vec2 rising=vUv+vec2(.012*sin(uProgress*3.),lift);
    vec2 cloudCoord, cloudWarp;
    float cloudFront;
    if (compact) {
        // Retain the original front and lift its volume without resampling its warp.
        cloudWarp = warp;
        cloudFront = base+2.3*lift*(vUv.y-.48);
    } else {
        cloudFront = frontBase(rising,seed,cloudCoord,cloudWarp);
    }
    float cloudAge=uProgress-cloudFront;
    if(abs(cloudAge+.06)>=.39) {fragColor=page;return;}
    float plume=length((rising-vec2(.50,.47))*vec2(1.38,1.45))+.15*cloudWarp.x;
    float envelope=1.-smoothstep(.70,1.04,plume);
    vec2 outside=max(-vUv,vUv-1.)*uBox.zw;
    vec2 sideMargin=vec2(.045*uBox.z+32.*uScale,.06*uBox.w+32.*uScale);
    float topMargin=.19*uBox.w+32.*uScale;
    vec2 fade=vec2(outside.x/sideMargin.x,outside.y/(vUv.y<0. ? topMargin : sideMargin.y));
    envelope*=1.-smoothstep(.17,.94,max(fade.x,fade.y));
    if(envelope<=0.) {fragColor=page;return;}
    vec4 cloud=clouds(vUv,cloudAge,seed,layers,compact)*envelope;
    fragColor=cloud+(1.-cloud.a)*page;
}
