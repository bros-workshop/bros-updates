// Moonshine: the ball is smoked glass with a little of the light left in it, and the moth's wings are held behind it.
// Distances in ball radii.
float hump(float x,float w){x/=w;return exp(-x*x);}
vec3 honey(float l){return mix(vec3(1.,.42,.05),vec3(1.,.93,.70),smoothstep(.45,1.25,l));}
// The breath's own clock carries on in his sleep, and stops with everything else when he moves less.
float ember(){return headState.y>.5?.5:.5+.5*sin(petalTime*tau*.25);}
void wings(vec2 p){
 float shut=smoothstep(.5,.96,sleepMix),flare=flash()+.35*pulseAt(.4),phase=headTime*tau*.25;
 float lean=walking*.55+u[19].y*.6+gust()*.8,yaw=u[2].x;
#ifndef HEAD_ONLY
 // Whatever side is short of room folds the wings in on that side: his window's edges, the top of it, the floor.
 vec2 at=vec2(center.x+u[5].w,center.y)*vec2(view.z,-1.)*u[0].w+view.xy;
 float unit=u[0].w*radius;
 p/=vec2(clamp((p.x*view.z<0.?at.x:canvas.x-at.x)/unit/2.40,.42,1.),
         p.y>0.?clamp(at.y/unit/1.92,.5,1.):clamp((center.y-1.)/radius/1.85,.3,1.));
#endif
 p.x+=.10*yaw;p=rot(p,-u[2].y);
 float side=p.x<0.?-1.:1.,beat=.5+.5*sin(phase*2.);
 float open=(.80+.20*beat)*(1.-.10*abs(yaw))*(1.-.16*shut)+.10*flare;
 vec2 q=vec2(abs(p.x)/open/(1.-.10*side*yaw),p.y-.05-.10*beat*abs(p.x)+.22*lean*side*abs(p.x));
 float d=length(q);
 if(d>3.4)return;
 q=rot(q,1.42*shut);   // asleep, they lie down behind him the way a resting moth's do
 float a=min(1.57,atan(q.y,shut>0.?q.x:max(q.x,1e-3))),light=0.,skin=0.,haze=0.;
 for(int k=0;k<(shut>.95?1:2);k++){   // folded, the lower pair is out of sight
  bool fore=k==0;
  float c=fore?cos((a-.56)*1.72):cos((a+.60)*1.80),on=smoothstep(.02,.12,c);
  if(on<=0.)continue;
  float edge=fore?2.30*pow(c,.52):1.62*pow(c,.52)+.62*hump(a+.98,.13);
  edge*=1.+.030*sin(a*(fore?17.:14.)+phase);
  float m=d/max(edge,.05),in_=smoothstep(1.02+px()*.5,.97-px()*.5,m)*on,turn=a*(fore?26.:22.);
  float pleat=pow(.5+.5*cos(turn+1.6*m*m+.5*sin(phase)),6.),rim=.93+.035*cos(turn+1.4);
  float ring=fore?length(q-vec2(1.42,.90)):9.;   // the eye on the wing
  light+=in_*(.10+1.25*hump(m-rim,.045)+.70*pleat*m*m+.30*hump(m-.66,.05))*smoothstep(.10,.16,ring)+in_*.95*hump(ring-.19,.05);
  skin=max(skin,in_);haze+=on*exp(-5.5*max(m-.95,0.))*smoothstep(.2,.9,m);
 }
 float dim=1.-.62*shut+.16*shut*ember();
 light*=(1.+.45*flare+.12*beat)*dim;
 over(vec3(.20,.085,.012),skin*.55);
 shine(honey(light),min(light,1.5));
 shine(vec3(1.,.40,.05),.20*haze*(1.+flare)*dim);
}
// Fine gold off the wings. Each speck is out before the loop closes.
void goldDust(vec2 p,bool front){
 if(headState.y>.5||sleepMix>.5||abs(p.x+.6)>3.2||p.y<-2.5)return;
 for(int i=0;i<7;i++){
  if((i%2==0)!=front)continue;
  float j=float(i),t=fract(petalTime*.25+j*.381),s=i%4<2?1.:-1.;
  vec2 at=vec2(s*(1.25+.55*fract(j*.618))+.16*sin(5.*t+j)-1.1*(walking+u[19].y)*t,.9-.3*fract(j*.37)-2.4*t*t-.3*t)-p;
  float r=dot(at,at);
  if(r>.36)continue;
  float w=sin(3.14159*t)*(.6+.4*sin(30.*t+j*2.));
  shine(vec3(1.,.72,.26),w*(.9*exp(-r/.002)+.30*exp(-11.*sqrt(r))));
 }
}
// The light lies level in the ball while he leans, and settles while he sleeps.
vec3 honeyGlass(vec2 q,vec3 normal){
 float tip=u[19].y*.5+walking*.2+gust()*.5,slow=headTime*tau*.5;
 float level=-.47+.035*sin(slow)+tip*q.x+.02*sin(7.*q.x+slow),awake=1.-sleepMix*(.55-.18*ember());
 vec3 glass=mix(vec3(.022,.014,.008),vec3(.12,.070,.030),sat(.45+.6*q.y))+vec3(1.,.88,.66)*.17*pow(max(0.,dot(normal,normalize(vec3(-.48,.7,.55)))),9.);
 float deep=smoothstep(.02+px(),-.02-px(),q.y-level);
 float fold=pow(1.-abs(sin(5.*q.x+3.*sin(4.*q.y+slow*.5)+slow*.5)),5.);
 glass=mix(glass,(vec3(.62,.27,.030)+vec3(.55,.40,.12)*fold)*awake,deep*.86);
 return glass+vec3(1.,.70,.25)*.75*awake*exp(-sq((q.y-level)/.035))*smoothstep(1.,.80,abs(q.x));
}
