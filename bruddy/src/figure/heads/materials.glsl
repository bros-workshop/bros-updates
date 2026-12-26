// Distances in ball radii. Gesture times match motion.glsl.
float px(){return aa/radius;}
float fillEdge(float d){return 1.-smoothstep(-px(),px(),d);}
float box2(vec2 p,vec2 s){
 vec2 d=abs(p)-s;
 return length(max(d,0.))+min(0.,max(d.x,d.y));
}
float gust(){
 if(stillHead)return 0.;
 float t=u[19].x;
 return u[19].w*(exp(-sq((t-2.81)/.43))-.38*exp(-sq((t-3.44)/.29)));
}
float flash(){return stillHead?0.: u[19].w*exp(-sq((u[19].x-4.8)/.32));}
vec3 deckDye(float x){
 if(style==3)return mix(vec3(1.,.21,.025),vec3(1.,.80,.18),x);
 if(style==4)return mix(vec3(.0,.85,.20),vec3(.55,1.,.66),x);
 if(style==5)return mix(vec3(1.,.28,.65),vec3(1.,.71,.29),x);
 if(style==6)return mix(vec3(.0,.91,1.),vec3(1.,.09,.74),x);
 if(style==7)return mix(vec3(1.,.16,.49),vec3(1.,.60,.84),x);
 if(style==9)return mix(vec3(1.,.35,.47),vec3(1.,.74,.24),x);
 if(style==10)return mix(vec3(.87,.24,.51),vec3(1.,.66,.83),x);
 if(style==11)return mix(vec3(1.,.36,.08),vec3(.30,.45,1.),x);
 if(style==12)return mix(vec3(1.,.48,.07),vec3(1.,.80,.36),x);
 return vec3(.70,.73,.80);
}
