#include "fx_common.glsl"
flat in vec2 vSeat;
flat in vec4 vGlass;
in vec2 vSource,vPx,vNormal;
in float vEdge;
out vec4 fragColor;
void main() {
    float seated=vGlass.x, visibility=vGlass.y, relief=vGlass.z, gathering=vGlass.w;
    vec2 q=vNormal;
    float lens=length(q);
    float r=mix(lens,mix(vEdge,lens,.48),seated);
    float bead=1.-smoothstep(.71,1.08,r);
    float coverage=mix(bead,1.,seated);
    float dome=sqrt(max(0.,1.-min(1.,r*r)));
    vec2 uv=mix(vSource,vSeat,relief*seated*(.15*dome-.05));
    vec4 page=canvasColor(uv);
    float pageWeight=visibility*coverage*seated;
    if(uMatte==1) { fragColor=vec4(vec3(page.r),1.)*pageWeight; return; }

    // Keep the glass body clear through the gathering band. Only the seated
    // cells interpolate toward the live page, filling the gaps as they lock.
    float glassWeight=visibility*bead*(1.-seated);
    float refraction=mix(.19,.78,gathering)*glassWeight*float(uHasBack==1);
    vec3 through=backColorPx(vPx-q*(2.+10.*dome)*uScale).rgb;
    float rim=smoothstep(.50,.86,r)*(1.-smoothstep(.86,1.10,r));
    float lightSide=max(0.,dot(q,vec2(-.65,-.70)));
    vec2 highlight=(q+vec2(.32,.38))*vec2(1.,1.24);
    float glint=exp(-dot(highlight,highlight)*84.);
    float shine=relief*(rim*lightSide*mix(.055,.16,gathering)+glint*mix(.27,.48,gathering));
    float surface=relief*seated*(.085*rim+.018*(1.-dome));
    vec3 clear=through*refraction+vec3(.73,.85,.96)*shine*glassWeight;
    vec3 color=page.rgb*(1.-surface)+vec3(.66,.81,.92)*page.a*relief*seated*(.055*rim*lightSide+.16*glint);
    fragColor=vec4(color*pageWeight+clear*page.a,page.a*(pageWeight+refraction));
}
