// The Golden Era pointer's dye, held in a ball. Each channel saturates on its
// own, so thick dye burns through gold to white and thin dye keeps its color.
float hash3(vec3 p){
 p=fract(p*vec3(.1031,.1030,.0973));p+=dot(p,p.yxz+33.33);
 return fract((p.x+p.y)*p.z);
}
float noise3(vec3 p){
 vec3 i=floor(p),f=fract(p);f*=f*(3.-2.*f);
 vec2 o=vec2(0.,1.);
 return mix(mix(mix(hash3(i),hash3(i+o.yxx),f.x),mix(hash3(i+o.xyx),hash3(i+o.yyx),f.x),f.y),
            mix(mix(hash3(i+o.xxy),hash3(i+o.yxy),f.x),mix(hash3(i+o.xyy),hash3(i+1.),f.x),f.y),f.z);
}
float swirl(vec3 p){return .64*noise3(p)+.36*noise3(p*2.13+7.1);}
// The Deck's seven colors, joined end to end.
vec3 dyeColor(float h){
 const vec3 dye[7]=vec3[7](vec3(1.,.27,.27),vec3(1.,.57,.17),vec3(1.,.87,.27),vec3(.27,.85,.45),
                           vec3(.22,.85,.87),vec3(.32,.52,1.),vec3(.71,.41,1.));
 h=fract(h)*7.;int i=int(h);
 return mix(dye[i%7],dye[(i+1)%7],fract(h));
}
float dyeHue(){return .115+.065*sin(headTime*tau*.25);}
void pour(vec3 dye,float a){layer=vec4(layer.rgb*(1.-a)+min(dye,vec3(a)),a+layer.a*(1.-a));}
// Puffs leave the ball in the color it had and cool to violet behind him.
void dyeTrail(vec2 fx){
 if(sleepMix>.5)return;
 vec2 q=stream(fx);
 float speed=sat(.34+.66*walking+.6*u[19].y+.4*abs(gust()));
 float sum=0.;vec3 dye=vec3(0.);
 for(int i=0;i<9;i++){
   float j=float(i),f=fract(.25*headTime*(1.+floor(1.6*walking))+j*.382);
   vec2 at=vec2(-.50-(1.12+1.15*speed)*f,.66*sin(j*2.4+.6)*(1.-.45*f)+.34*f+.10*sin(tau*f+j));
   float size=.42+.30*f;
   vec2 v=(q-at)/size;
   float d=dot(v,v);
   if(d>5.)continue;
   float rough=.18+1.62*swirl(vec3(v*1.5+j*5.,j+f));
   float amount=smoothstep(0.,.10,f)*pow(1.-f,1.1)*(.42+.80*speed)*exp(-1.7*d)*rough*rough;
   sum+=amount;
   dye+=amount*mix(dyeColor(dyeHue()-.12-.10*f),vec3(.50,.20,.95),.8*f);
 }
 if(sum<.004)return;
 // A crisp, curled front with thin dye behind it.
 float front=smoothstep(.13,.34,sum),a=sat(.10*sum+front*(1.-exp(-2.6*sum)));
 pour((1.-exp(-dye*(2.3-.7*white)))*(.22+.78*front),mix(a,max(a,.75*front),white));
}
void plasma(vec2 q){
 float phase=headTime*tau*.25;
 float r=length(q);
 float excite=flash();
 float pulse=stillHead?0.:pulseAt(sat(.5-.4*q.y));
 // Read the folds on a sphere, so they turn with the ball and gather at its edge.
 vec3 n=vec3(q,sqrt(max(.02,1.22-r*r)));
 float spin=.62*sin(phase)+.75*(1.1-min(r,1.1))+.5*gust();
 n.xy=rot(n.xy,spin);n.xz=rot(n.xz,.34*sin(phase+1.)-.8*u[2].x);
 vec3 drift=.27*vec3(cos(phase),sin(phase),cos(phase+2.));
 float warp=swirl(n*2.1+drift);
 float lump=swirl(n*2.3+drift.zxy+3.);
 float fine=noise3(n*6.1-drift*2.+11.);
 // A lumpy, fairly crisp front, like the pointer's.
 float edge=1.135+.05*excite+.05*pulse-.05*sleepMix;
 float d=r+(.5-lump)*.44+(.5-fine)*.13-edge;
 float ball=1.-smoothstep(-.05-px(),.035+px(),d);
 if(ball<.002)return;
 float core=exp(-sq(r/.60));
 float vein=.5+.5*sin(tau*(3.1-1.1*core)*swirl(n*2.7+vec3(1.9*warp,-1.9*warp,drift.x)));
 float density=ball*(.66+.92*core)*(.56+.78*vein*(1.-.5*core));
 float hue=dyeHue()-.215*smoothstep(.20,1.05,r)-.055*vein+.03*(q.y-q.x);
 vec3 dye=dyeColor(hue)*density;
 float gain=2.65+1.1*excite+.8*pulse;
 vec3 c=1.-exp(-dye*gain)+.6*sat(density*gain-2.7);
 c=max(vec3(0.),mix(vec3(dot(c,vec3(.33))),c,1.28));
 // The ball turns away from the light at its lower edge.
 c*=1.-.30*smoothstep(.35,1.15,length(q-vec2(-.16,.24)));
 // Asleep, the dye cools to indigo around one ember.
 vec3 cool=vec3(.21,.115,.46)*(.45+.95*density);
 c=mix(c,cool,.88*sleepMix);
 c+=vec3(1.,.50,.16)*.75*sleepMix*exp(-dot(q+vec2(0.,.12),q+vec2(0.,.12))*7.);
 over(c*(1.-.55*dimmer),.97*ball);
}
// The dye parts around two dark stones and piles up on their rims.
void dyeEye(float d,vec2 e,float open){
 float lit=1.-.75*sleepMix;
 shine(mix(dyeColor(dyeHue()+.10),vec3(1.,.95,.72),.55),.62*lit*exp(-15.*abs(d)));
 over(mix(vec3(.068,.026,.085),vec3(.10,.05,.17),sleepMix),1.-smoothstep(-aa/radius,aa/radius,d));
 float glint=length((e-vec2(.034,.105))/vec2(.047,.062))-1.;
 over(vec3(1.,.90,.72),(1.-sleepMix)*smoothstep(.45,.9,open)*(1.-smoothstep(-.4,.4,glint)));
}
