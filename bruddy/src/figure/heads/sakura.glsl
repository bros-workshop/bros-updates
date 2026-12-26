// The Gamer Girl pointer's petals, ringed twice around rose glass.
// uv.y runs from base to tip. fluid/effects/sakura.c draws the same petal.
void petal(vec2 p,vec2 at,float size,float angle,float turn,float alpha,float deep){
 vec2 v=p-at;
 if(alpha<.01||dot(v,v)>1.7*size*size)return;
 v=rot(v,angle)/size;v.x/=turn;
 float soft=max(px()/size,.027);
 float taper=mix(.31,.70,smoothstep(-.87,.27,v.y));
 float edge=length(vec2(v.x/taper,v.y*.98))-.95;
 float notch=length((v-vec2(.02,.97))*vec2(4.8,1.6))-.37;
 float d=max(edge,-notch);
 vec3 c=mix(vec3(.87,.24,.51),vec3(1.,.82,.91),smoothstep(-.80,.77,v.y));
 c=mix(c,vec3(1.,.93,.97),turn*.47*(1.-deep));
 c=mix(c,vec3(.89,.33,.57),deep);
 float vein=exp(-25.*abs(v.x+.12*(v.y*v.y-.42)))*smoothstep(-.74,-.14,v.y)*(1.-smoothstep(.15,.65,v.y));
 c=mix(c,vec3(1.,.94,.96),vein*.40);
 c=mix(c,vec3(1.,.90,.95),(1.-smoothstep(.01,.16,abs(d)))*.48*(1.-.5*deep));
 over(vec3(.24,.07,.14),(1.-smoothstep(0.,.18+soft,d))*alpha*(.36+.24*white));
 over(c,(1.-smoothstep(-soft,soft,d))*alpha);
}
float bloomFold(){return smoothstep(.5,.96,sleepMix);}
// Slot 0 to 4 are the broad petals, 5 to 9 the deeper ones in their gaps.
void corona(vec2 p,bool folded){
 float shut=bloomFold(),flare=flash()+.35*pulseAt(.4);
 float droop=smoothstep(.1,.6,sleepMix)*(1.-shut);
 float phase=headTime*tau*.25;
 float yaw=u[2].x;
 // The ring faces where he looks, a little behind the glass.
 p.x+=.13*yaw;p.x/=1.-.16*abs(yaw);
 p=rot(p,-u[2].y);
 float lean=walking*.55+u[19].y*.6+gust()*.8;
#ifdef HEAD_ONLY
 const bool low=false;   // a head on its own has no floor
#else
 bool low=u[1].y<1.75*u[1].z;
#endif
 for(int k=0;k<10;k++){
   int i=folded?k:9-k;
   bool inner=i>4;
   float j=float(i),h=rainHash(j*4.1+7.)-.5;
   float f=inner?smoothstep(.3,1.,shut):smoothstep(0.,.7,shut);
   if((f>=.5)!=folded)continue;
   float a=(inner?j-4.5:j)*tau*.2+.12*h+.085*sin(phase+.3*j)*(1.-shut);
   a-=.24*lean*cos(a);
   float size=(inner?.36:.56)*(1.+.07*h)*(1.+.09*flare)*(1.-.07*droop)*(1.+.24*shut);
   float base=(inner?.90:1.05)+.07*flare-.08*droop-.95*size;
   base=mix(base,(inner?.40:.56)+.95*size,f);
   // One petal leaves on every loop of the breeze. Another opens in its place.
   float grown=1.;
   if(i==int(mod(floor(petalTime/4.)*3.+1.,5.)))grown=smoothstep(1.15,2.3,mod(petalTime,4.))+1.-smoothstep(.30,.36,mod(petalTime,4.));
   grown=mix(sat(grown),1.,shut);
   float phi=a+3.14159*f;
   if(low&&f<.5){   // face down, a petal gives way to the floor
     float down=-cos(a-u[2].y);
     if(down>0.)size=min(size,max(.12,((u[1].y+1.)/(u[1].z*down)-base)/1.95));
   }
   vec2 at=base*vec2(sin(a),cos(a))+.95*size*vec2(sin(phi),cos(phi));
   float turn=mix(.86+.13*sin(phase*(1.+mod(j,2.))+j*2.3),.95,f);
   petal(p,at,size*(.25+.75*grown),phi,turn,min(1.,grown*1.6),inner?mix(.46,.25,f):0.);
 }
}
// Loose petals coast, sway, turn over and fall. All are down before the loop closes.
void petalFall(vec2 p,bool front){
 float shut=bloomFold();
 if(headState.y>.5||shut>.5)return;
 float t=mod(petalTime,4.),busy=sat(walking+u[19].y+flash());
 for(int i=0;i<5;i++){
   // On the move they all pass behind him.
   if((i%2==0&&busy<.3)!=front)continue;
   if(i>2&&busy<.3)continue;
   float j=float(i),age=t-(i==0?.33:.35+.52*j);
   float life=1.55+.12*j;
   if(age<0.||age>life)continue;
   float side=i==0?1.:i%2==0?1.:-1.;
   float slot=mod(floor(petalTime/4.)*3.+1.,5.)*tau*.2;
   vec2 from=i==0?vec2(sin(slot),cos(slot)):vec2(side*(.72+.12*j),.55-.17*j);
   float coast=1.-exp(-2.6*age);
   vec2 at=from+vec2(side*.16*coast+.24*sin(3.4*age+j)*min(age*2.,1.)-1.15*busy*age,.12*coast-1.55*(age-.32*coast));
   float spin=j*1.9+(2.1+.3*j)*age*side;
   float size=i==0?.50-.10*age:.30+.035*j;
   float alpha=min(1.,age*(i==0?40.:9.))*min(1.,(life-age)*3.2)*(1.-dimmer);
   petal(p,at,size,(i==0?slot*exp(-2.*age):0.)+1.25*sin(spin),.34+.66*abs(cos(spin*.8)),alpha,0.);
 }
}
