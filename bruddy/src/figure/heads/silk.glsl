// The silk of the Abracadabro wallpaper, gathered around his black glass as it is around the mouth of the hat.
// Persimmon on one side of every fold and midnight on the other. Two layers turn slowly and stream behind him.
// Asleep, the folds have closed over his face with their midnight side out.
#define silkTime (stillHead?0.:petalTime)
float silkShut(){return smoothstep(.5,.96,sleepMix);}
// Short of the floor and the edges of his picture the cloth draws itself in, so it's never cut. ext is its reach past
// the glass in the direction `to`.
void silkWall(float room,float toward,inout float ext){
 ext*=mix(1.,sat((room-1.)/1.35),smoothstep(.05,.75,toward));
 ext=sm(ext,room/max(.001,toward)-1.,.16);
}
float silkFit(vec2 to,float ext){
#ifndef HEAD_ONLY
 if(to.y<0.)ext=sm(ext,(center.y+.6)/(-to.y*radius)-1.,.22);
#endif
 vec2 at=vec2(view.x+view.z*(center.x+u[5].w)*u[0].w,view.y-center.y*u[0].w);
 float x=view.z*to.x,side=x<0.?at.x:canvas.x-at.x;
 bool bezel=x<0.?view.x==0.:view.x==canvas.x;   // leaning in from the side of the screen, it goes behind that too
 if(!bezel)silkWall((side/u[0].w-6.)/radius,abs(to.x),ext);
 if(to.y>0.)silkWall((at.y/u[0].w-6.)/radius,to.y,ext);
 return 1.+ext;
}
vec4 silkFold=vec4(0);   // what has closed over the glass, kept until his face is drawn
void pleats(vec2 q,float back){
 float phase=silkTime*tau*.25,wind=sat(.30+.7*walking+.6*u[19].y-.5*u[19].z),flare=flash()+.35*pulseAt(.5);
 float shut=silkShut(),yaw=1.-2.*u[20].x;
 q.x+=.05*u[2].x;
 float r=length(q);
 vec2 way=q/max(r,.001);
 // Edge-on halfway through a turn, and the other way round after it.
 float turned=mix(abs(yaw),1.,abs(way.y));
 if(yaw<0.)q.x=-q.x;
 float a=atan(q.y,q.x);
 // How far the cloth reaches: furthest behind him, where it ends in slow waves.
 float behind=pow(.5+.5*cos(a-2.62-u[20].z-.10*sin(phase)),3.);
 float n=back>.5?11.:13.,dir=back>.5?-1.:1.;
 float reach=(back>.5?1.60:1.38)+behind*(back>.5?.58:.40)*(.7+.6*wind)+.09*flare-.16*sleepMix;
 if(headState.y<.5)reach+=.03*sleepMix*sin(petalTime*tau*.25);
 float swirl=(back>.5?.95:1.25)*(r-1.)+.16*sin(phase)*dir;
 float th=(a+swirl*(.55+.5*behind)-.6*shut*(1.-back)*max(0.,1.-r))*n/tau+.24*sin(2.*a+phase)+.10*sin(5.*a-2.*phase*dir)+back*.45;
 float edge=reach+(.055+.05*behind)*sin(th*tau)+.05*sin(3.*a-2.*phase)*(.4+behind);
 edge=silkFit(way,(edge-1.)*turned/(1.+.68*u[20].y));
 float d=r-edge,hole=back>.5?1.:1.-shut;
 float cover=(1.-smoothstep(-px(),px(),d)),over_=back>.5?0.:step(.001,shut)*smoothstep(hole-px(),hole+px(),r)*(1.-smoothstep(1.03,1.03+2.*px(),r));
 if(cover*max(over_,smoothstep(.93,.97,r))<.002)return;
 float f=fract(th),out1=sat((r-hole)/max(.05,edge-hole));
 float ridge=1.-pow(abs(2.*f-1.),2.2);                       // 0 in the gutter, 1 on top of the fold
 float side=smoothstep(.30,.70,f+.05*sin(9.*out1+6.*floor(th)));
 side=mix(side,1.,.72*shut);
 vec3 warm=vec3(1.,.31,.045),cool=vec3(.10,.20,.94);
 vec3 c=mix(warm,cool,back>.5?1.-.96*side:.90*side);
 c*=(.10+.98*ridge)*(.38+.75*smoothstep(0.,.55,out1));
 // Light runs down the folds, brighter toward the hem.
 float lit=pow(sat(.5+.5*sin(tau*(f-.12))),9.);
 c+=vec3(1.,.88,.66)*lit*(.20+.62*out1)*(back>.5?.45:.95)*(1.+1.4*pulseAt(out1))*(1.-.45*shut);
 c+=mix(vec3(1.,.55,.18),vec3(.40,.55,1.),side)*.42*smoothstep(-.10,-.015,d)*(1.-.45*back);
 c*=1.-.30*back;
 c=mix(c,c*.45+vec3(.02,.02,.07),.55*sleepMix);
 c=min(c,vec3(1.));cover*=1.-dimmer;
 silkFold=vec4(c,cover*over_);
 over(c,cover*smoothstep(.93,.97,r));
}
// The pointer's own stars (fluid/effects/sparkles.c): they snap to full size around him, twinkle in place and vanish.
// x is the star, y a thin blue rim, unseen on a dark picture, that holds its shape on a white one.
vec2 starArm(vec2 v,float len,float wide){
 float half_=wide*pow(max(0.,1.-v.y/len),2.);
 return vec2((1.-smoothstep(half_-px(),half_+px(),v.x))*step(v.y,len)*min(1.,half_/px()*1.6),
             white*.8*(1.-smoothstep(half_+.03,half_+.03+2.*px(),v.x))*step(v.y,len*1.12));
}
void stageStars(vec2 q){
 if(sleepMix>.5)return;
 for(int i=0;i<9;i++){
   float j=float(i),t=fract(silkTime*.5+j*.381),k=smoothstep(0.,.05,t)*(1.-smoothstep(.50,.58,t));
   if(k<=0.)continue;
   float big=i==0?1.:i<3?.62:.34,flash=pow(.5+.5*cos(tau*3.*t),2.),len=(.10+.26*big)*k*(.45+.55*flash);
   vec2 v=abs(q-vec2(sin(j*2.4+.7),.92*cos(j*2.4+.7))*(1.62+.42*fract(j*.61)));
   if(max(v.x,v.y)>len*1.3+.1)continue;
   float wide=max(.026,len*.13);
   vec2 arm=max(starArm(v,len,wide),starArm(v.yx,len*.66,wide));
   over(vec3(.13,.20,.62),arm.y);
   float ink=max(arm.x,.5*exp(-dot(v,v)/(len*len*.06+.0004)));
   over(vec3(1.),ink*(.55+.45*flash));
 }
}
void silkHead(vec2 q){
 if(dot(q,q)>6.8)return;
 for(int i=0;i<2;i++)pleats(q,1.-float(i));   // one call, as in figure()
 stageStars(q);
}
// The front layer comes over the glass as he dozes off. His eyes are behind it.
float silkLid(){
 over(silkFold.rgb,silkFold.a);
 return silkFold.a;
}
