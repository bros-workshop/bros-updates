// Head-local coordinates. +x is the direction of travel, +z faces the viewer.
const vec3 rose=vec3(1.,.18,.51),blush=vec3(1.,.68,.82),wine=vec3(.32,.026,.16);
const vec3 silver=vec3(.78,.81,.88),graphite=vec3(.082,.077,.146);
void enamel(float d,float bevel,vec3 base,float light){
 over(graphite,fillEdge(d-.038));
 float edge=smoothstep(-bevel,.0,d);
 over(mix(base*(.72+.29*light),base*(.42+.83*light),edge),fillEdge(d));
}
float shaft(vec2 p,vec2 a,vec2 b,float w,float tip){
 vec2 span=b-a;
 float h=sat(dot(span,p-a)/max(.0001,dot(span,span)));
 return length(p-a-h*span)-mix(w,tip,h);
}
void mic(vec2 p,vec2 a,vec2 b,vec3 tint,float size){
 vec2 pivot=mix(a,b,.48)+vec2(.04,-.053);
 float d=min(shaft(p,a,pivot,.067,.052),shaft(p,pivot,b,.052,.052));
 enamel(d,.034,tint,.92);
 vec2 v=p-b;
 enamel(length(v/vec2(1.48,1.))-.099*size,.06,tint,.66+3.*v.y);
}
void catEar(vec2 v,float side){
 float perk=pulseAt(.58+.32*side)+flash();
 float flex=.025*sin(headTime*tau*.5+side)+.15*gust()*side-.077*perk+.53*sleepMix;
 v.x*=side;
 v=rot(v,.23+flex);
 v.y/=(1.-.27*sleepMix+.26*perk-.13*abs(gust()));
 float d=max(abs(v.x)*.89+.47*v.y-.354,-v.y-.073);
 d=max(d,v.y-.61);
 float bevel=length(max(vec2(d+.056,v.y-.565),0.))-.056;
 if(v.y>.53)d=max(d,bevel);
 enamel(d,.07,rose,sat(.55+1.3*v.y-.7*v.x));
 over(wine,fillEdge(d+.072));
 over(mix(rose,blush,sat(v.y*2.4)),fillEdge(d+.126));
}
void headset(vec2 p,bool front){
 float yaw=u[2].x;
 vec2 q=rot(p,-u[2].y);
 if(!front){
#ifndef HAT   // which has them on top, headband() in magic.glsl
   for(float s=-1.;s<2.;s+=2.)catEar(q-vec2(s*(.62-.10*abs(yaw))+.09*yaw,.96),s);
   float arc=length((q-vec2(0.,.02))/vec2(1.,1.07));
   float band=max(abs(arc-1.075)-.095,-q.y-.08);
   enamel(band,.062,blush,sat(q.y+.34));
   over(rose,fillEdge(max(abs(arc-1.106)-.032,-q.y)));
#endif
 }
 for(int i=0;i<2;i++){
   float s=i==0?-1.:1.;
   float z=-s*yaw;
   if(front!=(z>=0.))continue;
   vec2 pos=vec2(s*(1.02-.39*yaw*yaw),-.064);
   vec2 v=rot(q-pos,.075*s);
   float width=.282+.19*abs(yaw)+.023*pulseAt(.3);
   vec2 k=vec2(v.x/width,v.y/.411);
   float pad=(length(k)-1.)*width;
   enamel(pad,.068,vec3(.48,.11,.29),sat(.41+v.y-.84*v.x));
   vec2 face=k-vec2(.47*s,.0);
   float cup=(length(face*vec2(1.07,1.15))-1.)*width;
   enamel(cup,.077,rose,sat(.58+v.y-1.2*v.x));
   over(blush,fillEdge(abs(cup+.062)-.024));
   over(mix(rose,blush,.53+flash()*.4),fillEdge(length(face*vec2(1.,1.3))*.22-.088));
 }
 if(front){
   vec2 anchor=vec2(-1.02+.39*yaw*yaw,-.347);
   vec2 tip=vec2(-.36+.40*yaw,-.666+.06*gust()-.04*flash());
   mic(q,anchor,tip,blush,1.13);
 }
}
void bluetooth(vec2 p,bool front){
 vec2 q=rot(p,-u[2].y);
 float yaw=asin(clamp(u[2].x,-.95,.95))*view.z;
 float az=yaw-1.60;
 float depth=cos(az);
 if(depth<-.55||(front&&depth<-.17)||(!front&&depth>.04))return;
 q.x*=view.z;
 vec4 under=layer;
 vec2 pod=vec2(sin(az)*1.02,.025);
 vec2 v=rot(q-pod,-.29);
 float width=.112+.086*abs(depth);
 float arc=abs(length((v-vec2(.07,.13))*vec2(1.,.78))-.221)-.044;
 enamel(max(arc,-v.y+.09),.045,silver,.7);
 vec2 a=pod+vec2(.08,-.16);
 vec2 b=mix(a,vec2(.74*sin(yaw),-.83),.63)+vec2(.0,.04*gust());
 mic(q,a,b,silver,.75);
 float d=shaft(v,vec2(0.,-.234),vec2(0.,.241),width*.92,width);
 enamel(d,.064,silver,sat(.52+.65*v.y-2.8*v.x));
 over(vec3(.98,.99,1.),fillEdge(shaft(v,vec2(-.049,-.12),vec2(-.049,.218),.018,.031)));
 float led=length(v-vec2(.0,.132));
 over(graphite,fillEdge(led-.089));
 vec3 light=vec3(.06,1.,.45)*(1.-.86*sleepMix)*(1.-dimmer);
 over(light,fillEdge(led-.064));
 shine(light,(.42+pulseAt(.35)+flash())*exp(-led*12.));
 float near=smoothstep(-.17,.04,depth);
 layer=mix(under,layer,front?near:(1.-near)*smoothstep(-.55,-.24,depth));
}
