#version 440
// The night light's own math over a picture (qoopa/src/system/afterglow_math.cpp), so the page shows what the screen would.
// /usr/lib/qt6/bin/qsb --glsl "100 es,120,150,300 es" -O -o night.frag.qsb night.frag
layout(location=0) in vec2 qt_TexCoord0;
layout(location=0) out vec4 fragColor;
layout(std140,binding=0) uniform buf {mat4 qt_Matrix;float qt_Opacity;float light;vec4 tone;};
layout(binding=1) uniform sampler2D source;
void main(){
    vec4 p=texture(source,qt_TexCoord0);
    vec3 x=mix(p.rgb/12.92,pow((p.rgb+.055)/1.055,vec3(2.4)),step(.04045,p.rgb));
    vec3 v=x*tone.rgb/(1.+(1./light-1.)*x);
    fragColor=vec4(mix(v*12.92,1.055*pow(max(v,vec3(1e-6)),vec3(1./2.4))-.055,step(.0031308,v)),1.)*p.a*qt_Opacity;
}
