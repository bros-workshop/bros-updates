// shatter.frag - faceted Prism glass carrying the page. Faces keep the page at its
// own contrast, lit by one top-left key light; bevels and cracks disperse light the
// way Prism does (angelic spectrum, red outside and violet inside, a pale-blue core).
#include "fx_common.glsl"
uniform float uFractureProgress, uForce;
uniform vec2 uImpact;
in vec2 vUv, vPlate;
in float vThickness;
in vec3 vEye;
flat in vec2 vWallInset;
flat in vec4 vEdgeFacing, vEdgeLight;
flat in vec3 vCapNormal;
flat in float vWorldDepth;
flat in vec3 vNormal;
flat in vec4 vFracture;
flat in float vOpacity, vSide;
flat in vec2 vSmear;
out vec4 fragColor;

const vec3 edgeCore = vec3(.77, .89, 1.); // Prism's hairline edge (scene_prism.glsl)
vec3 hue(float h) { return clamp(abs(fract(h + vec3(0., 2. / 3., 1. / 3.)) * 6. - 3.) - 1., 0., 1.); }
vec3 disp(float l) { return hue(.78 * (l * .5 + .5)); }
// Dispersed light that reads on white pages as well as dark ones: part tint, part light.
vec3 prismLight(vec3 base, vec3 dye, float amount) { return base * (1. - .55 * amount) + dye * amount * .95; }

void main() {
    vec3 view = normalize(vEye);
    float facing = dot(vNormal,view);
    if (vOpacity <= 0. || facing <= 0.) discard;

    float release = vFracture.w;
    float hold = (.150 - .030 * uForce) / .76;
    float freeFlight = smoothstep(hold + .01, hold + .14, uFractureProgress);
    float separation = release*smoothstep(.09,.23,uFractureProgress);
    vec2 derivative = max(fwidth(vPlate),vec2(.00001));
    vec4 edge = vec4(vPlate.y/derivative.y,(1.-vPlate.x)/derivative.x,
                     (1.-vPlate.y)/derivative.y,vPlate.x/derivative.x);
    // The repeated center vertex represents a triangle with three physical edges.
    if (vFracture.x < .5 || vFracture.x > 2.5) edge.w = 1e4;

    vec3 light = normalize(vec3(-.49,-.61,.62));
    vec3 reflected = reflect(-view,vNormal);
    float reflection = max(dot(reflected,light),0.);
    float tilt = 1.-facing;
    float extent = max(uBox.z,uBox.w);
    float farBlur = 1.3*smoothstep(.050,.31,-vWorldDepth/extent)*uScale;
    float nearBlur = 6.5*smoothstep(.22,.70,vWorldDepth/(1.46*extent))*uScale;
    vec4 page = windowColor(vUv);
    vec3 rgb;
    float alpha = page.a;
    float coverage = 1.;
    if (vSide > .5) {
        // The bevel: refracted page split by wavelength, with the spectrum laid across
        // the wall's thickness (red at the face, violet behind).
        float outer = dot(vCapNormal,view) > 0. ? 1.-vThickness : vThickness;
        float wallWidth = max(fwidth(vThickness),.0001);
        coverage = smoothstep(0.,.87,outer/wallWidth);
        float shoulder = 1.-smoothstep(.0,.42,vThickness);
        vec2 shift = (3.+10.*vThickness+4.*tilt)*uScale*vWallInset;
        vec4 green = windowColor(clamp(vUv+shift,vec2(0.),vec2(1.)));
        float red = windowColor(clamp(vUv+.80*shift,vec2(0.),vec2(1.))).r;
        float blue = windowColor(clamp(vUv+1.25*shift,vec2(0.),vec2(1.))).b;
        rgb = vec3(red,green.g,blue)*mix(.55,.93,reflection);
        rgb = prismLight(rgb, disp(2.*vThickness-1.)*green.a, .85*mix(.6,1.,reflection));
        rgb += green.a*(.18*edgeCore*shoulder + .14*pow(reflection,14.));
        alpha = green.a * (.80+.12*shoulder);
    } else {
        vec4 silhouette = mix(edge,vec4(1e4),step(vec4(0.),vEdgeFacing)*step(.05,vFracture.y));
        coverage = mix(1.,smoothstep(0.,.90,min(min(silhouette.x,silhouette.y),min(silhouette.z,silhouette.w))),
                       smoothstep(.43,.98,separation));

        float radius = length((vUv-uImpact)*uBox.zw)/length(max(uImpact,1.-uImpact)*uBox.zw);
        float wave = uFractureProgress*9.4-radius;
        float primary = smoothstep(-.008,.036,wave)*smoothstep(0.,.021,uFractureProgress);
        float rings = smoothstep(.07,.25,wave);
        // Ignore the physical perimeter until a piece is free.
        float outerEdge = vFracture.x == 2. ? (1.-freeFlight)*200. : 0.;
        vec2 edges = vec2(min(edge.w,edge.y+outerEdge)+(1.-rings)*200.,min(edge.x,edge.z)+(1.-primary)*200.);
        float distanceToEdge = min(edges.x,edges.y);
        // A slow wander keeps cracks from reading ruled without breaking the hairline into dashes.
        float jag = .14*(sin(dot(vUv*uBox.zw,vec2(.19,.13))/uScale)+
                          .5*sin(dot(vUv*uBox.zw,vec2(-.31,.23))/uScale));
        float crack = distanceToEdge/uScale+jag;
        float shoulder = 1.-smoothstep(.60,4.1,distanceToEdge/uScale);

        if (vSide < -.5) {
            vec2 spread = vec2(3.4+farBlur+nearBlur,2.9+farBlur+nearBlur)*uScale/uBox.zw;
            vec4 frost = .25*(windowColor(vUv+spread)+windowColor(vUv-spread)+
                              windowColor(vUv+spread*vec2(1.,-1.))+windowColor(vUv+spread*vec2(-1.,1.)));
            // Frosted, but close to the face's brightness, so a flipping plate does not flicker.
            rgb = mix(.86*frost.rgb,frost.a*vec3(.62,.68,.78),.30);
            rgb += frost.a*(.06*pow(reflection,19.)+.10*edgeCore*shoulder);
            rgb = prismLight(rgb, disp(clamp(crack/1.8-1.,-1.,1.))*frost.a, .30*exp(-crack/2.6)*freeFlight);
            alpha = .83*frost.a;
        } else {
            // Motion: average the page along this copy's share of the trail (screen px to uv).
            if (dot(vSmear,vSmear) > .64*uScale*uScale) {
                vec2 step = dFdx(vUv)*vSmear.x + dFdy(vUv)*vSmear.y;
                page = .2*(page + windowColor(vUv+.5*step) + windowColor(vUv+.25*step)
                         + windowColor(vUv-.25*step) + windowColor(vUv-.5*step));
            }
            float blur = farBlur + nearBlur;
            if (blur > .14) {
                vec2 spread = vec2(blur,.67*blur)/uBox.zw;
                if (nearBlur > 1.5) {
                    // Depth of field near the camera: a six-tap spiral, so no tap ring reads as a copy.
                    vec4 sum = page;
                    for (int k = 1; k < 7; k++) {
                        float a = 2.39996*float(k), r = sqrt(float(k)/6.);
                        sum += windowColor(vUv+r*vec2(cos(a),sin(a))*blur/uBox.zw);
                    }
                    page = sum/7.;
                } else
                    page = .48*page+.26*(windowColor(vUv+spread)+windowColor(vUv-spread));
            }
            vec2 gradient = edges.x < edges.y
                ? vec2(dFdx(vPlate.x),dFdy(vPlate.x))*(edge.y < edge.w && vFracture.x != 2. ? -1. : 1.)
                : vec2(dFdx(vPlate.y),dFdy(vPlate.y))*(vPlate.y > .5 ? -1. : 1.);
            gradient /= max(length(gradient),.00001);
            vec2 shift = (gradient.x*dFdx(vUv)+gradient.y*dFdy(vUv))*uScale;
            rgb = page.rgb;
            if (shoulder > .001) {
                vec4 displaced = windowColor(clamp(vUv+shift*mix(1.5,8.+6.*tilt,freeFlight),vec2(0.),vec2(1.)));
                rgb = mix(rgb,displaced.rgb,shoulder*mix(.32,.80,freeFlight));
            }

            // Faces at true page contrast, brightened or shaded by the key light.
            // Shade away from the light, never lift above the page, so type keeps its contrast.
            float key = mix(.80,1.,max(dot(vNormal,light),0.));
            rgb *= mix(1.,key,freeFlight);

            // Cracks: a dark hairline core with a thin spectral fringe that runs out from the impact.
            // Thicker near the impact, a hairline at the far ends.
            float reach = smoothstep(.02,.80,radius);
            float width = mix(1.30,.55,reach);
            float taper = mix(1.,.55,reach);
            float fresh = 1.-freeFlight;
            float hairline = taper*(1.-smoothstep(.40*width,width,crack))*fresh;
            float lip = taper*exp(-1.5*abs(crack-1.15))*fresh;
            // The fringe shows mainly where a crack crosses the strike's spectral fan.
            vec2 fromHit = (vUv-uImpact)*uBox.zw;
            vec2 beam = normalize(vec2(1.,.62));
            float fanAngle = atan(beam.x*fromHit.y-beam.y*fromHit.x, dot(beam,fromHit));
            float inFan = smoothstep(-.05,.06,fanAngle)*(1.-smoothstep(.40,.52,fanAngle))
                        * smoothstep(.026,.06,uFractureProgress)*(1.-smoothstep(.20,.34,uFractureProgress));
            float fringe = mix(.22,1.,inFan)*taper*exp(-.55*(crack-2.)*(crack-2.))*fresh;
            rgb = mix(rgb, rgb*vec3(.38,.45,.62), .72*hairline);
            rgb += page.a*edgeCore*.30*lip;
            // Violet against the cool core, red at the outside of the fringe.
            rgb = prismLight(rgb, disp(clamp(1.-(crack-.9)/1.3,-1.,1.))*page.a, .42*fringe);

            // Free plates: Prism bevel light along the silhouette, strongest where it faces the key light.
            vec4 nearest = step(edge, vec4(min(min(edge.x,edge.y),min(edge.z,edge.w))+.001));
            float lit = dot(nearest,vEdgeLight)/max(dot(nearest,vec4(1.)),1.);
            float rim = freeFlight*mix(.35,1.25,clamp(.5+.7*lit,0.,1.));
            float d = distanceToEdge/uScale;
            rgb = prismLight(rgb, disp(clamp(d/1.8-1.,-1.,1.))*page.a, .60*rim*exp(-d/2.4));
            rgb += page.a*edgeCore*.85*rim*exp(-d*d/.56);

            // Spectral sheen: foil colors sweep a face as it swings through the key light's mirror angle.
            // A narrow band, only while the normal passes the light, capped so type stays readable.
            float sweep = dot(vUv-.5,normalize(vec2(1.,-.8)))*1.6 + 3.2*(reflected.x-reflected.y);
            float across = (fract(sweep)-.5)/.09;
            float band = exp(-across*across);
            float sheen = band*freeFlight*smoothstep(.90,.99,reflection)*(1.-smoothstep(.55,.75,uFractureProgress));
            rgb = prismLight(rgb, disp(clamp(across*.5,-1.,1.))*page.a, .26*sheen);
            rgb += page.a*vec3(.9,.95,1.)*.10*sheen*exp(-across*across*4.);

            if (vFracture.x > 2.5) {
                // Slivers: clear Prism glass with a glint of spectrum.
                rgb = page.a*mix(edgeCore,disp(2.*vFracture.z-1.),.30+.25*reflection)*mix(.75,1.15,reflection);
                alpha = .78*page.a;
            }
        }
    }
    fragColor = vec4(min(rgb,vec3(alpha)),alpha)*(vOpacity*coverage);
}
