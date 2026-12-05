#include "fx_common.glsl"
#include "slime_layout.glsl"
uniform int uFirstInstance;

// Pin the reviewed lowbias32 seeds to Slime (Chris Wellons, Unlicense).
uint slimeHashBits(uint x) {
    x ^= x >> 16;
    x *= 0x7feb352dU;
    x ^= x >> 15;
    x *= 0x846ca68bU;
    x ^= x >> 16;
    return x;
}

// Key each sample by its exact input, including fractional seeds and signed lattice coordinates.
// Both signs of zero denote the same lattice point.
uint slimeSeedBits(float value) {
    uint bits = floatBitsToUint(value);
    return (bits << 1u) == 0u ? 0u : bits;
}

float slimeSeedSample(uint key, uint channel) {
    // The top 24 bits convert exactly to a highp float, including the largest result below 1.
    return float(slimeHashBits(key + 0x9e3779b9u * (channel + 1u)) >> 8u) * (1.0 / 16777216.0);
}

float slimeHash11(float p) { return slimeSeedSample(slimeSeedBits(p), 0u); }

vec3 slimeHash31(float p) {
    uint key = slimeSeedBits(p);
    return vec3(slimeSeedSample(key, 0u), slimeSeedSample(key, 1u), slimeSeedSample(key, 2u));
}
out vec2 vLocal, vScreen;
flat out vec4 vClip; // rest-space crosswise and lengthwise clip planes
flat out vec4 vMaterial; // opacity, jiggle phase, auxiliary position and width
flat out vec3 vTint, vSliceTips;
flat out int vKind;

mat2 turn(float a) { return mat2(cos(a), sin(a), -sin(a), cos(a)); }

// Sample the window's chroma so pale documents and colorful artwork can
// share the same material. Neutral windows get a light mint tint.
vec3 tint() {
    const vec2 taps[8] = vec2[8](vec2(.07,.09),vec2(.50,.055),vec2(.89,.07),vec2(.18,.28),
                                vec2(.65,.32),vec2(.79,.49),vec2(.31,.68),vec2(.58,.82));
    vec3 chroma = vec3(0.);
    for (int i = 0; i < 8; ++i) {
        vec3 rgb = windowColor(taps[i]).rgb;
        vec3 color = rgb - min(rgb.r, min(rgb.g, rgb.b));
        chroma += color * max(color.r, max(color.g, color.b));
    }
    float peak = max(chroma.r, max(chroma.g, chroma.b));
    return mix(vec3(.31,.83,.61), .12 + .83 * chroma / max(peak,.0001), smoothstep(.004,.12,peak));
}

vec2 stripSpan(vec2 axis, vec2 n, vec2 halfBox, float low, float high) {
    float extent = dot(abs(n),halfBox);
    vec2 lo = sliceSpan(axis, clamp(low, -.999*extent, .999*extent), halfBox);
    vec2 hi = sliceSpan(axis, clamp(high, -.999*extent, .999*extent), halfBox);
    float far = dot(abs(axis),halfBox);
    float extreme = dot(sign(axis)*halfBox,n);
    return vec2(-extreme >= low && -extreme <= high ? -far : min(lo.x, hi.x),
                 extreme >= low &&  extreme <= high ?  far : max(lo.y, hi.y));
}

float chipEdge(int i, int count, float seed) {
    const vec4 five = vec4(.12,.27,.68,.85);
    const vec3 four = vec3(.17,.61,.81);
    const vec2 three = vec2(.24,.70);
    float edge = count == 5 ? five[clamp(i-1,0,3)] :
                 count == 4 ? four[clamp(i-1,0,2)] : three[clamp(i-1,0,1)];
    return edge+.085*(slimeHash11(seed+float(i))-.5);
}

// Clip the layer's draw polygon in rest space. The extra margin keeps all
// fragment-side deformation and antialiasing inside the submitted geometry.
vec2 layerVertex(vec2 box, vec2 axis, vec2 n, vec4 limits, float margin) {
    vec2 polygon[8], clipped[8];
    box += margin;
    polygon[0] = vec2(-box.x,-box.y);
    polygon[1] = vec2( box.x,-box.y);
    polygon[2] = vec2( box.x, box.y);
    polygon[3] = vec2(-box.x, box.y);
    int count = 4;
    vec2 directions[4] = vec2[4](-n,n,-axis,axis);
    vec4 bounds = vec4(-limits.x,limits.y,-limits.z,limits.w)+margin;
    for (int edge = 0; edge < 4; ++edge) {
        if (bounds[edge] > 1e7 || count == 0) continue;
        int next = 0;
        vec2 normal = directions[edge];
        vec2 previous = polygon[count-1];
        float last = dot(previous,normal)-bounds[edge];
        for (int i = 0; i < count; ++i) {
            vec2 vertex = polygon[i];
            float d = dot(vertex,normal)-bounds[edge];
            if ((last < 0. && d > 0.) || (last > 0. && d < 0.))
                clipped[next++] = mix(previous,vertex,last/(last-d));
            if (d <= 0.) clipped[next++] = vertex;
            last = d;
            previous = vertex;
        }
        count = next;
        for (int i = 0; i < count; ++i) polygon[i] = clipped[i];
    }
    return count < 3 ? vec2(0.) : polygon[min(gl_VertexID,count-1)];
}

void main() {
    const float infinity = 1e8;
    int id = gl_InstanceID+uFirstInstance;
    int layerCount = uCombo + 1;
    int chipsPerLayer = 6-uCombo;
    int layerEnd = 1 + layerCount;
    int chipEnd = layerEnd + 3*layerCount*chipsPerLayer;
    int bladeEnd = chipEnd + uCombo;
    int sprayEnd = bladeEnd + 10;
    float t = uProgress;
    float released = releaseTime();
    float size = min(uBox.z,uBox.w);
    vec2 halfBox = .5*uBox.zw;
    vec2 axis = knifeAxis(), n = crossKnife(axis);
    vec2 center = boxCenter();
    const vec2 quad[4] = vec2[4](vec2(0.),vec2(1.,0.),vec2(1.),vec2(0.,1.));
    vec2 aCorner = quad[min(gl_VertexID,3)];
    vec2 p = 2.*aCorner-1.;
    float set = smoothstep(.02,.23,t);
    // One stretch and a soft recovery keep the high-contrast page perimeter
    // from sweeping back and forth across the same screen pixels.
    float wobble = sin(PI*sat(t/.31));
    vec2 squish = vec2(1.+.033*wobble-.030*set, 1.-.049*wobble-.024*set);
    vKind = 0;
    vClip = vec4(-infinity,infinity,-infinity,infinity);
    vMaterial = vec4(1.,0.,0.,0.);
    vSliceTips = vec3(0.);

    if (id == 0) {
        if (t >= released) vMaterial.x = 0.;
        for (int cut = 0; cut < uCombo; ++cut) {
            float offset = sliceOffset(cut,size);
            vec2 span = sliceSpan(axis,offset,halfBox);
            vSliceTips[cut] = mix(span.x-.09*size,span.y+.09*size,sliceTravel(cut));
        }
        vLocal = p*(halfBox+.052*size);
        vScreen = center+vLocal*squish;
    } else if (id < chipEnd) {
        bool chip = id >= layerEnd;
        int chipIndex = (id-layerEnd)/3;
        int beadIndex = (id-layerEnd)%3;
        int layer = chip ? chipIndex/chipsPerLayer : id-1;
        int member = chip ? chipIndex%chipsPerLayer : 0;
        bool bead = chip && beadIndex > 0;
        float phase = float(layer)*1.43+2.1*uSeed;
        float pop = max(released+.055,.626) + .044*slimeHash11(uSeed+float(layer));
        if (t < released || (chip ? t < pop : t >= pop)) vMaterial.x = 0.;

        if (layer > 0) vClip.x = sliceOffset(layer-1,size);
        if (layer < uCombo) vClip.y = sliceOffset(layer,size);
        float extent = dot(abs(n),halfBox);
        float low = max(vClip.x,-extent), high = min(vClip.y,extent);
        vec2 span = stripSpan(axis,n,halfBox,low,high);
        float mid = .5*(low+high);
        vec2 pivot = axis*.5*(span.x+span.y)+n*mid;
        vec2 renderSpan = span;
        if (chip) {
            float r = phase*18.72;
            if (member > 0) {
                vClip.z = mix(span.x,span.y,chipEdge(member,chipsPerLayer,r));
                renderSpan.x = vClip.z;
            }
            if (member + 1 < chipsPerLayer) {
                vClip.w = mix(span.x,span.y,chipEdge(member+1,chipsPerLayer,r));
                renderSpan.y = vClip.w;
            }
        }
        vLocal = bead ? p*1.08 : layerVertex(halfBox,axis,n,vClip,max(2.,.065*size));

        float life = sat((min(t,pop)-released)/max(.20,pop-released));
        float ord = float(layer)/float(uCombo);
        float side = 2.*ord-1.;
        float spring = sin(TAU*life)*sin(PI*life)*(.30+.15*sin(phase));
        float split = easeOut(life,2.6);
        float slump = life*life;
        float keel = (.18*side+.075*sin(phase))*split+.10*spring;
        float windUp = smoothstep(.63,1.,life);
        vMaterial.y = side*smoothstep(0.,.64,life);
        vec2 travel = n*size*(.13*side*split+.025*spring)
                    + vec2(.07*side*size*split,size*(.06+.043*ord)*slump);
        vec2 stretch = squish*vec2(1.+.11*spring+.14*slump,1.-.10*spring-.21*slump);
        stretch *= 1.+.055*windUp;
        mat2 lean = turn(keel);
        vec2 base = center+pivot*squish+travel;
        vKind = 1;
        vScreen = base+lean*((vLocal-pivot)*stretch);
        if (chip) {
            vec3 r = slimeHash31(float(layerEnd+chipIndex)*18.49+uSeed*67.);
            float age = max(t-pop,0.);
            float travelTime = max((1.-pop),.095);
            float flight = sat(age/travelTime);
            vMaterial.z = flight;
            vMaterial.w = 1.;
            vMaterial.y += .85*r.x*flight;
            // Every chip keeps its own exact crop from the same layer.
            // Leave the cut edges together at pop, then kick each chip away.
            float crossPivot = mix(low,high,.31+.38*r.x);
            vec2 chipPivot = axis*.5*(renderSpan.x+renderSpan.y)+n*crossPivot;
            float alongFlight = 2.*float(member)/float(chipsPerLayer-1)-1.;
            vec2 jet = n*(side*.86+.48*(r.y-.5))+axis*(1.25*alongFlight+.35*(r.z-.5));
            float foldStart = .45+.16*r.z;
            float popAt = foldStart+.22;
            float position = bead ? popAt : flight;
            vec2 movement = size*jet*(.21+.28*r.x)*easeOut(position,3.0);
            movement.y += size*(.27*position*position-.09*position);
            vec2 movingCenter = base+lean*((chipPivot-pivot)*stretch)+movement;
            vec2 margin = vec2(.13*size);
            vec2 inner = max(.025*uFbSize,uBox.xy-margin);
            vec2 outer = min(.975*uFbSize,uBox.xy+uBox.zw+margin);
            vec2 visibleCenter = clamp(movingCenter,min(inner,outer),max(inner,outer));
            movingCenter = mix(movingCenter,visibleCenter,smoothstep(.44,.75,position));
            if (bead) {
                // Both satellites share the chip's center at the instant it collapses.
                float elapsed = sat((flight-popAt)/(1.-popAt));
                float angle = TAU*r.y + float(beadIndex)*2.44;
                vec2 direction = vec2(cos(angle),sin(angle));
                vec2 flick = size*(direction*(.053+.074*r.x)*easeOut(elapsed,2.)
                             +vec2(0.,.035*elapsed*elapsed));
                float radius = size*(.009+.012*r.y)*(1.-.58*elapsed);
                vKind = 4;
                vMaterial.x *= smoothstep(0.,.12,elapsed)*(1.-smoothstep(.54,1.,elapsed));
                vScreen = movingCenter+flick+turn(angle)*(vLocal*radius*vec2(1.65-.52*elapsed,.8));
            } else {
                float close = smoothstep(foldStart,popAt,flight);
                float squeeze = sin(PI*close);
                vec2 chipScale = stretch*vec2(1.+.18*sin(flight*8.0),1.-.15*sin(flight*8.0));
                chipScale *= (1.-.98*close)*vec2(1.+.28*squeeze,1.-.34*squeeze);
                float turnDirection = r.y<.5 ? -1. : 1.;
                float spin = turnDirection*((.42+.92*r.x)*flight+.54*close);
                vScreen = movingCenter+turn(keel+spin)*((vLocal-chipPivot)*chipScale);
                vMaterial.x *= 1.-smoothstep(.70,1.,close);
            }
        }
    } else if (id < bladeEnd) {
        int cut = id-chipEnd;
        float offset = sliceOffset(cut,size);
        vec2 span = sliceSpan(axis,offset,halfBox);
        float travel = sliceTravel(cut);
        float tip = mix(span.x-.16*size,span.y+.19*size,travel);
        float tail = mix(.18,.68,smoothstep(0.,.83,travel))*size;
        vKind = 3;
        float exitFlash = smoothstep(.80,.94,travel)*(1.-smoothstep(.96,1.,travel));
        vMaterial = vec4(smoothstep(0.,.16,travel)*(1.-smoothstep(.91,1.,travel)),exitFlash,tip,tail);
        float along = mix(tip-tail,tip+.065*size,aCorner.x);
        vLocal = vec2(along,p.y*.104*size);
        vScreen = center+(axis*along+n*(offset-seamWave(along,size)+vLocal.y))*squish;
    } else if (id < sprayEnd) {
        int bead = id-bladeEnd;
        vec3 r = slimeHash31(float(bead)*11.13+49.2*uSeed);
        int cut = bead % uCombo;
        float offset = sliceOffset(cut,size);
        vec2 span = sliceSpan(axis,offset,halfBox);
        float start = .624+.067*r.x;
        float age = max(t-start,0.);
        float side = bead % 2 == 0 ? 1. : -1.;
        vec2 origin = axis*mix(span.x,span.y,.15+.68*r.y)+n*offset;
        vec2 jet = n*side*(1.6+2.32*r.y)+axis*(2.8*r.x-1.34);
        vec2 drift = size*jet*(age/(1.+2.2*age));
        drift.y += size*1.7*age*age;
        float radius = size*(.006+.013*r.z)*(1.-.55*smoothstep(.12,.30,age));
        float elongation = 1.+1.75*exp(-age*10.);
        vKind = 4;
        vMaterial.x = smoothstep(0.,.018,age)*(1.-smoothstep(.15,.29,age));
        vLocal = p*1.08;
        vScreen = center+origin+drift+turn(atan(jet.y,jet.x))*
                  (vLocal*radius*vec2(elongation,1./sqrt(elongation)));
    } else {
        int drop = id-sprayEnd;
        vec3 r = slimeHash31(float(drop)+uSeed*23.7);
        float strike = .60+.037*float(drop)+.014*r.x;
        float flight = smoothstep(strike-.055,strike,t);
        float age = max(t-strike,0.);
        float elapsed = sat(age/max(.05,1.-strike));
        float impact = smoothstep(0.,.048,age);
        float life = smoothstep(.22,1.,flight)*(1.-smoothstep(.85,1.,t));
        float x = -.52+float(drop)*.355;
        vec2 hit = center+vec2(x*uBox.z,(r.x-.59)*.64*uBox.w);
        vec2 slide = size*vec2(.048*(r.y-.5)*elapsed,.41*elapsed*elapsed);
        float squash = 1.+.16*(1.-impact)*flight;
        float radius = min(size*(.172+.125*r.z), .185*min(uFbSize.x,uFbSize.y))*
                       mix(.13,1.,flight*flight)*squash;
        vKind = 2;
        vMaterial = vec4(life,r.x*TAU,elapsed,impact);
        vClip.x = slide.y/max(radius,1.);
        vClip.y = drop % 2 == 0 ? -1. : 1.;
        vClip.z = float(drop);
        // Leave room for the thick outline, but narrow the draw where
        // only the thin wet trail and falling drop can appear.
        float width = 1.62;
        float height = .95;
        float trailTop = min(-.82-vClip.x,-height-.02);
        vec2 splat[8] = vec2[8](vec2(-.57,trailTop),vec2(.57,trailTop),vec2(width,-height),
                               vec2(width,height),vec2(.59,1.88),vec2(-.59,1.88),
                               vec2(-width,height),vec2(-width,-height));
        vLocal = splat[gl_VertexID];
        vec2 origin = center+axis*size*(.56*(r.z-.5));
        vScreen = mix(origin,hit,flight) + slide + radius*vLocal;
    }
    bool visible = vMaterial.x > .001;
    vTint = visible ? tint() : vec3(0.);
    gl_Position = vec4(visible ? pxToClip(vScreen) : vec2(-2.),0.,1.);
}
