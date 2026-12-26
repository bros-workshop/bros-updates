// A top hat and a wand, over whatever else he wears. After the cloth:
// 16 the hat's lift, crush, and tip to the side and forward
// 17 where the hat is when it's off his head, and how far off (0 to 1)
// 18 the wand's middle and its length, 19 its direction and the light at its tip
#define hatPose wear[16]
#define hatOff wear[17]
#define wandAt wear[18]
#define wandWay wear[19]
// 20 how it is held then, turned to the side and forward, the light inside it, and 1 while the board comes out of it
#define hatHold wear[20]
const float hatRim=21.;
vec3 headRim=vec3(1);      // the light at the edge of the ball
float hatTall=23.;         // an opera hat: it folds flat under a low ceiling and springs back
vec3 wandFrom,wandTo;
float topHat(vec3 q){
 float out_=length(q.xz),h=sat(q.y/hatTall);
 // The crown is drawn in at the waist and widest at the top.
 float wide=12.9+2.5*sq(sq((h-.36)/.64))+.9*sq(1.-h)+1.6*(1.-hatTall/23.);
 vec2 d=vec2(out_-wide,abs(q.y-.5*hatTall)-.5*hatTall)+1.1;
 float crown=(length(max(d,0.))+min(max(d.x,d.y),0.)-1.1)*.93;
 // The brim curls up at the sides and dips in front and behind.
 float curl=(4.6*sq(q.x)-1.5*sq(q.z))/sq(hatRim)*smoothstep(.4*hatRim,hatRim,out_);
 vec2 b=vec2(out_-hatRim,abs(q.y-curl)-.85)+.8;
 float brim=(length(max(b,0.))+min(max(b.x,b.y),0.)-.8)*.88;
 float hat=sm(crown,brim,1.4);
 // Hollow, for the ball to fill and for things to come out of.
 return max(hat,-max(out_-wide+1.7,q.y-hatTall+1.7));
}
float wandShape(vec3 s){return tube(s,wandFrom,wandTo,1.55,1.55);}
vec3 ribbon(float x){return style==2?rainbow(3.*x+1.):style==8?vec3(.80,.86,1.):style==6?mix(vec3(0,.91,1.),vec3(1.,.09,.74),x):style==1?mix(vec3(.10,1.,.74),vec3(.52,.30,1.),x):style>=3?deckDye(x):mix(cyan,pink,x);}
// Black silk. The head lights it from underneath and at its edges.
vec3 hatColor(vec3 q,vec3 n,vec3 facing){
 float out_=length(q.xz),round_=atan(n.x,n.z);
 vec3 col=mix(vec3(.045,.028,.095),vec3(.17,.13,.32),sat(.35+.65*facing.y));
 // The brushed nap shows as two long streaks down the crown.
 float side=1.-smoothstep(.5,.7,abs(n.y));
 if(side>0.)col+=side*vec3(.42,.38,.72)*(.85*exp(-sq((facing.x+.46)/.13))+.35*exp(-sq((facing.x-.55)/.10)))*sat(facing.z+.2);
 if(n.y>0.)col+=(1.-side)*vec3(.20,.17,.36)*exp(-sq((q.x+.35*q.z)/7.));
 float band=.5*min(4.9,.34*hatTall),on=abs(q.y-min(1.7,.5*hatTall)-band)-band;
 if(out_<17.&&side>0.)
   col=mix(col,ribbon(sat(.5+.55*facing.x))*(.62+.42*sat(facing.z)-.25*sat(-facing.y)),side*(1.-smoothstep(-aa,aa,on)));
 if(n.y<-.2&&out_>12.)col+=headRim*.42*power*(1.-.72*hatOff.w);   // off his head, it is only silk
 // The light down inside, on the lining.
 if(hatHold.z>0.&&q.y>.5&&dot(n.xz,q.xz)<.1&&out_<15.&&(side<.5||q.y<hatTall-1.))
   col=mix(col,ribbon(sat(.5+.04*q.x))*1.15+.25,hatHold.z*(.45+.55*sat(q.y/hatTall)));
 col+=headRim*(.20*pow(1.-abs(facing.z),3.)+.30*power*exp(-max(0.,q.y)/3.)*sat(-facing.y+.25));
 return col;
}
vec3 wandColor(vec3 s,vec3 n,float light){
 float at=dot(s-wandFrom,wandTo-wandFrom)/max(.01,dot(wandTo-wandFrom,wandTo-wandFrom));
 vec3 col=mix(vec3(.20,.15,.38),vec3(.72,.66,1.),pow(light,1.5));
 col=mix(col,mix(vec3(.62,.58,.80),vec3(1),light),smoothstep(.31-.03*aa,.31+.03*aa,abs(at-.49)));
 return col+ribbon(.7)*wandWay.w*smoothstep(.45,1.,at)*.45;
}
void dressUp(){
 vec3 ball=vec3(center,0);
 // He looks out from under it: seen a little from above, it follows his nod and his gaze.
 float side=u[2].y*1.12+hatPose.z,front=.24-.85*u[2].z+hatPose.w;
 side=mix(side,hatHold.x,hatOff.w);front=mix(front,hatHold.y,hatOff.w);
 mat3 worn=turnZ(side)*turnX(front);
 hatTall=mix(23.,7.4,hatPose.y);   // folded, the lid just clears the ball
 hatFrame=worn;
 hatAt=ball+worn*vec3(0,.735*radius+hatPose.x,0);
 if(hatOff.w>0.)hatAt=mix(hatAt,hatOff.xyz,hatOff.w);
 hatOn=wear[0].w>.5&&radius>9.&&dimmer<.99;
 wandOn=wear[0].w>.5&&wandAt.w>.02;
 if(wandOn){
   vec3 way=normalize(wandWay.xyz+vec3(0,0,1e-4))*wandAt.w;
   wandFrom=wandAt.xyz-way*.30;wandTo=wandAt.xyz+way*.70;
 }
}
// The light at the tip: a four-pointed star, small enough to be a habit.
void wandLight(vec2 p){
 if(!wandOn||wandWay.w<.02)return;
 vec2 d=abs(p-wandTo.xy);
 float l=length(d);
 shine(ribbon(.5)+.25,wandWay.w*(.55*exp(-l/3.4)+.9*exp(-min(d.x,d.y)*1.9-l*.21)+exp(-sq(l/1.7))));
}
// The cat headset goes on over the hat: its band runs up past the brim and over
// the crown, with the ears on top. Take the hat off and it drops back to his head.
// The lid hides their feet. Drawn whole, two triangles on a hat are a hair bow.
void headband(vec2 p){
 float on=1.-smoothstep(.25,.75,hatOff.w),yaw=u[2].x;
 vec2 up=hatFrame[1].xy;
 vec2 v=rot((p-center)/radius,-mix(u[2].y,atan(-up.x,up.y),on));
 float lid=.735+(hatPose.x+hatTall)/radius,top=mix(1.15,lid+.12,on);
 vec2 axes=vec2(mix(1.08,.80,on*smoothstep(.50,1.05,v.y)),top);   // it presses against the crown
 float arc=length(v/axes),band=(arc-1.)*arc/max(.01,length(v/(axes*axes)));
 enamel(max(abs(band)-.095,-v.y-.08),.062,blush,sat(v.y-top+1.4));
 over(rose,fillEdge(max(abs(band-.031)-.032,-v.y)));
 for(float s=-1.;s<2.;s+=2.)
   catEar((v-vec2(s*mix(.62-.10*abs(yaw),.52,on)+.09*yaw,mix(.96,lid-.03,on)))/mix(1.,1.16,on),s);
}
