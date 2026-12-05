#include "fx_common.glsl"
#include "slime_layout.glsl"
in vec2 vLocal, vScreen;
flat in vec4 vClip, vMaterial;
flat in vec3 vTint, vSliceTips;
flat in int vKind;
out vec4 fragColor;

float roundJoin(float a, float b, float radius) {
    float overlap = max(radius-abs(a-b),0.);
    return max(a,b) + .25*overlap*overlap/max(radius,.001);
}

void main() {
    vec3 highlight = mix(vTint,vec3(.94,1.,.98),.77);
    if (vKind == 2) {
        float age = vMaterial.z;
        float phase = vMaterial.y;
        float hand = vClip.y;
        vec2 p = vLocal;
        float strike = (1.-vMaterial.w)*smoothstep(0.,.022,age);
        float loosen = smoothstep(.06,.75,age);
        float tilt = hand*(.28+.24*sin(phase));
        vec2 q = vec2(p.x+.23*cos(phase)*p.y, p.y+tilt*p.x);
        q *= vec2((1.+.24*age)*mix(.86,1.14,vClip.z/3.), 1./mix(.66,.87,loosen));
        float angle = atan(q.y,q.x);
        float ridges = .5+.5*cos(8.*angle+phase+sin(3.*angle+phase));
        float asymmetry = .12*sin(3.*angle+phase)+.12*cos(5.*angle-phase);
        vec2 belly = q-vec2(-.19*hand,.09);
        float body = length(belly*vec2(.87,1.12))-.69-asymmetry-.34*strike*ridges*ridges*ridges;
        // Distinct lobes sag out of the impact direction as the wide splash settles.
        vec2 wing = q-vec2((.57+.13*sin(phase))*hand,-.17-.25*sin(phase));
        wing.y += (.28+.36*cos(phase))*hand*wing.x;
        float finger = length(wing*vec2(.88+.34*abs(cos(phase)),1.78+.69*vClip.z/3.))-
                       (.23+.10*strike+.090*cos(phase));
        vec2 toe = q-vec2(.22*hand,.43+.09*cos(phase));
        float lower = length(toe*vec2(1.40,1.5))-(.32+.12*sin(phase));
        float d = -roundJoin(-body,-min(finger,lower),.13);
        if (strike > .025) {
            float kick = 1.-strike;
            float bead = length(q-vec2((.95+.29*kick)*hand,-.50+.12*sin(phase)))-.13*strike;
            float bead2 = length(q-vec2(-(.88+.20*kick)*hand,.24-.13*cos(phase)))-.095*strike;
            d = min(d,min(bead,bead2));
        }

        float runoff = smoothstep(.17,.63,age);
        float detach = smoothstep(.56,.84,age);
        vec2 dropCenter = vec2(hand*(.23+.09*detach), .53+.41*runoff+.47*detach*detach);
        vec2 drop = p-dropCenter;
        float dropD = length(drop*vec2(3.2+1.3*detach,2.75-.68*runoff+.41*detach))-.55;
        float hanging = 1.-detach;
        float runY = clamp(p.y,.36,dropCenter.y);
        float neckX = dropCenter.x+.12*hand*(dropCenter.y-runY);
        float taperAt = sat((runY-.34)/max(.03,dropCenter.y-.34));
        float neckWidth = mix(.145,.047,taperAt)*hanging;
        float neck = length(vec2(p.x-neckX,p.y-runY))-neckWidth+.15*detach;
        d = -roundJoin(-d,-min(dropD,neck),.075);

        float distanceUp = sat((-p.y-.12)/max(.10,vClip.x+.68));
        float path = p.x+hand*(.30*distanceUp*distanceUp-.11*distanceUp)+.05*sin(3.7*p.y+phase);
        float width = mix(.31,.056,distanceUp);
        float trail = (1.-smoothstep(.55*width,width,abs(path))) *
                      smoothstep(-.63-vClip.x,-.38-vClip.x,p.y)*(1.-smoothstep(-.37,-.11,p.y)) *
                      smoothstep(.13,.45,age);
        float filament = trail*(1.-smoothstep(.014,.062,abs(path+.084*(1.-distanceUp))));
        float coverage = 1.-smoothstep(-.018,.028,d);
        float alpha = max(.88*coverage,trail*(.42+.16*filament))*vMaterial.x*uAlpha;
        vec2 gradient = vec2(dFdx(d),-dFdy(d));
        if (alpha <= .001) discard;
        vec2 normal = gradient/max(length(gradient),.001);
        float rim = (1.-smoothstep(.03,.11,abs(d+.055)))*coverage;
        float rimLight = smoothstep(.10,.80,dot(normal,vec2(-.60,-.80)));
        float depth = sat(-d*3.9);
        vec2 bend = normal*(6.+20.*rim)+clamp(belly,-1.,1.)*depth*14.+vec2(-path*35.,0.)*trail;
        vec3 back = backColorPx(vScreen+bend*uScale).rgb;
        vec3 candy = mix(vTint,highlight,.32);
        float backLight = dot(back,vec3(.213,.715,.072));
        float transmit = (.22+.16*depth)*mix(.59,1.,smoothstep(.08,.63,backLight));
        vec3 gel = mix(candy,back,transmit*(1.-.66*trail)*float(uHasBack));
        gel = mix(gel,candy, .21*trail+.25*rim);
        float cap = 1.-smoothstep(.15,1.,length((belly+vec2(.34,.39))*vec2(1.7,4.1)));
        float dropSpec = 1.-smoothstep(.25,1.,length((drop+vec2(.054,.13))*vec2(14.,10.)));
        float glint = 1.-smoothstep(.22,1.,length((q-vec2(.16*sin(phase),.05*cos(phase)))*vec2(18.,24.)));
        float spark = 1.-smoothstep(.25,1.,length((q+vec2(.31,.18+.12*sin(phase)))*vec2(29.,22.)));
        gel = mix(gel,highlight,sat(.78*rim*rimLight+.63*cap*coverage+.83*dropSpec+
                                   .74*glint*coverage+.48*spark*coverage+.89*filament));
        fragColor = vec4(gel*alpha,alpha);
        return;
    }
    if (vKind == 3) {
        float size = min(uBox.z,uBox.w);
        float head = (vMaterial.z-vLocal.x)/size;
        float tail = vMaterial.w/size;
        float carry = (1.-smoothstep(.08,tail,head))*smoothstep(-.055,.02,head);
        float curve = .050*size*pow(sat(head/tail),1.55);
        float width = mix(.70,2.45,carry)*max(1.,uScale);
        float side = vLocal.y-curve;
        float d = abs(side);
        float light = (1.-smoothstep(.30*width,width,d))*carry;
        float halo = (1.-smoothstep(.75*width,3.25*width,d))*carry;
        float shadow = (1.-smoothstep(.44*width,1.9*width,abs(side-1.8*width)))*carry;
        vec2 pin = vec2((head-.015)*size,vLocal.y);
        float tip = 1.-smoothstep(2.,7.5*max(1.,uScale),length(pin*vec2(.71,1.)));
        float exitFlash = vMaterial.y*(1.-smoothstep(.011,.038,length(pin*vec2(.72,1.))/size));
        float a = sat(max(.84*light+.43*halo+.37*shadow,.97*tip+.66*exitFlash))*vMaterial.x*uAlpha;
        vec3 flare = mix(vec3(.015,.75,1.),vec3(.70,.14,.92),sat(head/tail));
        vec3 blade = mix(vec3(.055,.075,.19),flare,sat(.35+.60*halo-.40*shadow));
        blade = mix(blade,vec3(1.),sat(.95*light+.85*tip+.71*exitFlash));
        fragColor = vec4(blade*a,a);
        return;
    }
    if (vKind == 4) {
        float d = length(vLocal);
        float coverage = 1.-smoothstep(1.-fwidth(d),1.,d);
        if (coverage <= .001) discard;
        float edge = smoothstep(.54,1.,d);
        vec3 bg = backColorPx(vScreen+vLocal*5.*uScale).rgb;
        vec3 gel = mix(bg,vTint,uHasBack == 1 ? .45+.41*edge : .81);
        vec2 spot = vLocal+vec2(.24,.35);
        gel = mix(gel,highlight,.82*sat(1.-3.4*dot(spot,spot)));
        float a = coverage*vMaterial.x*.73*uAlpha;
        fragColor = vec4(gel*a,a);
        return;
    }
    float t = uProgress;
    float size = min(uBox.z,uBox.w);
    vec2 halfBox = .5*uBox.zw;
    if (t <= .001) {
        fragColor = windowColor(.5 + vLocal/uBox.zw);
        return;
    }
    float set = smoothstep(.005,.23,t);
    vec2 p = vLocal;
    vec2 unit = p / halfBox;
    float phase = 2.*uSeed + 1.5*vMaterial.y;
    float pulse = set*(.40+.60*sin(PI*sat(t/.47)));
    p += size*pulse*vec2(.014*sin(4.*unit.y+6.*t+phase), .013*sin(3.*unit.x-5.*t+phase));
    vec2 axis = knifeAxis(), n = crossKnife(axis);
    float along = dot(axis,p);
    float crosswise = dot(n,p);
    float wave = seamWave(along,size);
    // Match both sides of each cut in the rest shape before they pull apart.
    float restCross = crosswise + wave;
    float skin = rrSDFp(p,halfBox,size*(.003+.112*set),2.);
    float cut = 0.;
    float d = skin;
    if (vKind == 1) {
        float chipAlong = along+.031*size*sin(crosswise*7./size+phase)*smoothstep(0.,.35,vMaterial.z);
        float crossCut = max(vClip.x-restCross,restCross-vClip.y);
        float alongCut = max(vClip.z-chipAlong,chipAlong-vClip.w);
        float corner = size*mix(.052,.142,vMaterial.w*smoothstep(0.,.21,vMaterial.z));
        cut = roundJoin(crossCut,alongCut,corner);
        d = roundJoin(skin,cut,corner);
    }
    float surface = d;
    float knife = 0.;
    float lip = 0.;
    float hotTip = 0.;
    if (vKind == 0 && t >= sliceStart(0)) {
        for (int i = 0; i < uCombo; ++i) {
            if (t < sliceStart(i)) break;
            float seam = abs(restCross-sliceOffset(i,size));
            // The groove cannot alter lighting beyond the thickness of its bevel.
            if (seam > .07*size) continue;
            float fromTip = vSliceTips[i]-along;
            float opened = smoothstep(.02*size,.22*size,fromTip);
            float gap = .44 + .0031*size*opened;
            lip = max(lip,opened*(1.-smoothstep(.003*size,.014*size,seam))*
                      (1.-smoothstep(.10,.27,t-sliceStart(i))));
            float streak = 1.-smoothstep(.08*size,.44*size,fromTip);
            knife = max(knife,(1.-smoothstep(.003*size,.015*size,seam))*
                        smoothstep(-.055*size,.005*size,fromTip)*streak);
            vec2 pinpoint = vec2(fromTip, .72*seam) / (.021*size);
            hotTip = max(hotTip,1.-smoothstep(.05,1.,dot(pinpoint,pinpoint)));
            float taper = smoothstep(-.025*size,.115*size,fromTip);
            surface = max(surface,mix(-.12*size,gap-.012*size,taper)-1.55*seam);
        }
    }
    float aa = max(.45,.75*fwidth(d));
    if (d > aa) discard;
    float coverage = 1.-smoothstep(-aa,aa,d);

    vec2 gradient = vec2(dFdx(surface),-dFdy(surface));
    vec2 outward = gradient / max(length(gradient),.001);
    float depth = sat(-surface/(.070*size));
    float edge = 1.-depth;
    float edgeWeight = edge*edge;
    vec2 lens = set*(outward*.018*edge + vec2(.003*sin(5.*unit.y-10.*t),.002*sin(5.*unit.x+11.*t)));
    vec2 uv = clamp(.5+p/uBox.zw + lens,.001,.999);
    vec4 page = windowColor(uv);
    vec3 rgb = page.rgb/max(page.a,.001);
    float sourceLight = dot(rgb,vec3(.213,.715,.072));
    vec3 pigment = mix(.50+.50*vTint,.89+.11*vTint,smoothstep(.18,.94,sourceLight));
    vec3 gel = rgb * pigment + vTint*(.05 + .06*sourceLight);
    gel = mix(gel,vTint,.78*edgeWeight*(1.-.54*lip));
    if (uHasBack == 1 && depth < .67) {
        vec3 back = backColorPx(vScreen + outward * (3.+13.*edge)*uScale).rgb;
        gel = mix(gel,back,.38*edgeWeight*(1.-smoothstep(.35,.67,depth)));
    }
    // Bright shoulder on the lit side and a thinner caustic inside the lower lip.
    float lamplight = sat(dot(outward,vec2(-.54,-.84)));
    float shoulder = smoothstep(.22,.85,lamplight) * (1.-smoothstep(.18,.32,abs(depth-.27)));
    float caustic = smoothstep(.15,.93,-lamplight + max(0.,outward.y)) * (1.-smoothstep(.04,.17,abs(depth-.60)));
    gel = mix(gel,highlight,.64*shoulder + .34*caustic);
    float arcX = (unit.x+.38)/.61;
    float arc = unit.y+.82-.21*arcX*arcX + .03*sin(19.*t+phase);
    float sheen = sat(1.-arcX*arcX) * (1.-smoothstep(.018,.083,abs(arc)));
    vec2 glide = unit - vec2(-.43+.22*sin(6.*t), -.58+.09*sin(8.*t+phase));
    vec2 glide2 = unit - vec2(.28+.15*sin(5.*t+phase), .6+.08*cos(8.*t));
    float glow = max(0.,1.-dot(glide*vec2(2.6,5.5),glide*vec2(2.6,5.5)));
    float glow2 = max(0.,1.-dot(glide2*vec2(4.6,8.),glide2*vec2(4.6,8.)));
    gel = mix(gel,highlight,.35*sheen+.18*glow*glow+.13*glow2*glow2);
    float wetCut = vKind == 1 ? (1.-smoothstep(releaseTime(),releaseTime()+.15,t)) *
               smoothstep(.28,.72,edge) * smoothstep(-.017*size,.008*size,cut-skin) : 0.;
    gel = mix(gel,vec3(.97,1.,.99),min(1.,.72*lip+.95*knife+.96*hotTip+.46*wetCut));
    float opacity = coverage * vMaterial.x * mix(page.a,max(.91*uAlpha,page.a),set*edgeWeight);
    fragColor = vec4(clamp(mix(rgb,gel,set),0.,1.)*opacity,opacity);
}
