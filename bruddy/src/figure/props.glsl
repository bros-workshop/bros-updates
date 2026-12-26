// One longboard for every scene: a drop-through, so it rides low. Board space runs x to the nose, y out of the grip
// and z across it to the right rail. The deck's middle is the origin. board_art.py draws both sides to this outline.
const float wheelBase=41., axleDrop=5.3, wheelSize=4.3, wheelTrack=13.5;
const float overlook=.27;    // how far above him the board is seen from
const float plateTop=3.1;    // the blue truck plates, over a deck that ends at 1
const float deckRide=13.2;  // the deck's middle, with the near wheels on the ground
uniform sampler2D boardArt;  // the grip above the maple, nose at the right
vec3 plankParts;        // deck, truck and wheel distances at the last sample
float plankRail;        // and the way in from the deck's outline
float plank(vec3 q){
 vec3 a=abs(q);
 // Drawn in a little at the waist, sharp at the shoulders, cut away for the wheels, then a narrow neck.
 float side=a.x<40.?max(a.z-12.2-.00135*a.x*a.x,9.9-length(a.xz-vec2(40.,17.7))):a.z-7.8+.014*sq(a.x-40.);
 vec2 k=vec2(side,a.x-54.)+2.6;
 float edge=length(max(k,0.))+min(max(k.x,k.y),0.)-2.6;
 plankRail=edge;
 vec2 d=vec2(edge,a.y-1.)+.55;
 plankParts.x=length(max(d,0.))+min(max(d.x,d.y),0.)-.55;
 // The plate stands up out of the grip, round toward the end, with a cut edge all the way round its top.
 // The hanger is below it and the axle runs out past the neck.
 float x=a.x-wheelBase;
 vec2 rim=vec2(max(length(vec2(max(x-2.1,0.),a.z))-3.8,-x-5.9),abs(q.y-1.75)-plateTop+1.75);
 float plate=max(max(rim.x,rim.y),(rim.x+rim.y+.75)*.707);
 float truck=sm(tube(vec3(x,q.y,a.z),vec3(0,-axleDrop,0),vec3(0,-axleDrop,10.),1.75,1.25),
                tube(vec3(x,q.yz),vec3(-3.4,-1.2,0),vec3(1.6,-axleDrop-1.1,0),2.,1.35),1.1);
 plankParts.y=min(min(plate,truck),tube(vec3(x,q.y,a.z),vec3(0,-axleDrop,15.),vec3(0,-axleDrop,17.3),.8,.7));
 vec2 w=vec2(length(vec2(x,q.y+axleDrop))-wheelSize,abs(a.z-wheelTrack)-3.3)+1.25;
 plankParts.z=length(max(w,0.))+min(max(w.x,w.y),0.)-1.25;
 return min(plankParts.x,min(plankParts.y,plankParts.z));
}
mat3 turnX(float a){float c=cos(a),s=sin(a);return mat3(1,0,0,0,c,s,0,-s,c);}
mat3 turnY(float a){float c=cos(a),s=sin(a);return mat3(c,0,-s,0,1,0,s,0,c);}
mat3 turnZ(float a){float c=cos(a),s=sin(a);return mat3(c,s,0,-s,c,0,0,0,1);}
// The solid things he holds or wears share one ray: the board, the top hat and
// the wand. A ray each would double the first compile after an update.
float solidZ=-1e3;      // how near it is at this pixel, to sort it with his body and the ball
bool boardOn=false,hatOn=false,wandOn=false;
vec3 boardAt,hatAt;
mat3 boardFrame,hatFrame;
float boardShow,boardSpin,boardCut=0.,boardD=100.,hatD=100.,wandD=100.;
#ifdef HAT
// MAGIC
#endif
// Seen from a little above and ahead, so that both wheels of each pair show.
mat3 fromAbove(){return turnX(overlook)*turnY(-.10);}
float solids(vec3 s){
 boardD=hatD=wandD=100.;
 if(boardOn)boardD=plank((s-boardAt)*boardFrame/boardShow)*boardShow;
 // Behind his back it is out of sight past his spine, coming from our left (-1) or right (-2), or up past his head (-3).
 if(boardCut<0.)boardD=max(boardD,min(boardCut<-2.5?s.y-center.y:(s.x-u[4].x)*(boardCut<-1.5?-1.:1.),-s.z));
#ifdef HAT
 if(hatOn)hatD=topHat((s-hatAt)*hatFrame);
 if(hatHold.w>.5)boardD=max(boardD,dot(s-hatAt,hatFrame[1]));   // what's still in the hat
 if(wandOn)wandD=wandShape(s);
#endif
 return min(boardD,min(hatD,wandD));
}
bool passes(vec2 p,vec3 at,mat3 frame,vec3 low,vec3 high,inout vec2 span){
 vec3 mid=at+frame*(.5*(low+high)),half_=.5*(high-low);
 vec3 far=abs(frame[0])*half_.x+abs(frame[1])*half_.y+abs(frame[2])*half_.z;
 if(any(greaterThan(abs(p-mid.xy),far.xy+1.)))return false;
 span=vec2(min(span.x,mid.z-far.z),max(span.y,mid.z+far.z));
 return true;
}
// One side of the deck. The picture is shrunk to the pixels it covers, so what is too fine to show fades out.
vec3 boardSide(vec3 at,float under){
 vec3 n=boardFrame[1],step_=vec3(1,1,0)/(u[0].w*boardShow);
 vec2 slope=n.xy/(n.z<0.?min(n.z,-.12):max(n.z,.12));
 vec2 fit=vec2(1./110.,view.z/56.);
 vec2 across=(vec3(step_.x,0,-step_.x*slope.x)*boardFrame).xz*fit;
 vec2 down=(vec3(0,step_.y,-step_.y*slope.y)*boardFrame).xz*fit;
 vec2 spot=vec2(at.x,clamp(at.z*view.z,-13.8,13.8))*vec2(1./110.,1./56.)+vec2(.5,under>0.?.75:.25);
 vec3 col=textureGrad(boardArt,spot,across,down).rgb;
 // At his size on the desktop the maple comes first and its paint is only a hint.
 return under>0.?mix(vec3(.80,.61,.42),col,mix(.5,1.,smoothstep(.7,2.2,u[0].w*boardShow))):col;
}
// view.z turns the art back where he is drawn mirrored: the stripe stays by the right rail whichever way he goes.
vec3 boardColor(vec3 hit,vec3 n,vec3 facing,float light,vec3 parts,float rail){
 vec3 col;
 float x=abs(hit.x)-wheelBase,z=abs(hit.z);
 if(parts.z<min(parts.x,parts.y)){
   // Soft amber urethane. The dark core shows on the inner face, a worn paper round on the outer one.
   vec2 w=rot(vec2(hit.x-sign(hit.x)*wheelBase,hit.y+axleDrop),u[16].w!=6.||min(hit.x,hit.z)>0.?boardSpin:.6);
   col=mix(vec3(.70,.37,.09),vec3(.99,.71,.30),light);
   float r=length(w),around=atan(w.y,w.x),face=(z-wheelTrack)/3.3;
   // Three scuffs let the turning show.
   col*=1.-vec3(.10,.20,.30)*smoothstep(.62,.86,sin(3.*around))*smoothstep(2.5,3.2,r);
   if(face>.6){
     float torn=.35*sin(3.*around+1.)+.2*sin(7.*around);
     vec3 paper=mix(vec3(.60,.50,.38),vec3(.88,.81,.68),light);
     float rag=.6*sin(3.*around+.5*r)+.5*sin(2.3*w.x+1.)*sin(3.1*w.y+.6)+.3*sin(5.7*w.y-3.9*w.x);
     paper=mix(paper,vec3(.42,.32,.23),.72*smoothstep(.12,.42,rag));
     col=mix(col,paper,1.-smoothstep(2.75-aa,2.75+aa,r+torn));
     col=mix(col,vec3(.20,.17,.15),1.-smoothstep(.95-aa,.95+aa,r));
   }else if(face<-.6)col=mix(col,vec3(.23,.17,.13),1.-smoothstep(2.4-aa,2.4+aa,r));
   col+=vec3(.20,.17,.10)*pow(light,7.);
 }else if(parts.y<parts.x){
   // Metallic blue, going to teal along the hanger, with its middle rubbed back to bare metal.
   float sheen=light*light*light;
   col=mix(vec3(.03,.19,.36),vec3(.10,.50,.78),sheen)+vec3(.05,.16,.18)*exp(-sq((hit.x*sign(hit.x)-wheelBase-hit.z-1.5)/1.3))*sheen;
   vec3 metal=mix(vec3(.30,.31,.33),vec3(.80,.82,.84),light);
   if(hit.y>0.){
     // Its cut edge catches the light, and the side below it holds a little less.
     float rise=abs(n.y),cut=smoothstep(.4,.62,rise)*(1.-smoothstep(.8,.96,rise));
     col=mix(col*mix(.80,1.,smoothstep(.1,.5,rise)),vec3(.36,.76,.96),.85*cut*light);
     float slot=max(abs(hit.z)-1.35,x-.9);
     col=mix(vec3(.03,.07,.13),col,smoothstep(-aa,aa,slot));
     vec2 bolt=vec2(min(abs(x+4.6),abs(x-2.3)),z-2.5);
     col=mix(col,x<0.&&hit.z*view.z>0.?metal:vec3(.10,.12,.16),1.-smoothstep(.62-aa,.62+aa,length(bolt)));
   }else if(z<14.){
     col=mix(col,mix(vec3(.02,.24,.30),vec3(.14,.62,.66),sheen),.8*smoothstep(1.,6.,z));
     float rubbed=.5*sin(1.9*hit.z+sign(hit.x))+.5*sin(4.7*hit.z+2.)+.4*sin(9.1*hit.z+3.*x);
     col=mix(col,metal,.8*smoothstep(-.25,.35,rubbed+.45-1.3*abs(x+.1))*smoothstep(.55,.8,-n.y)*(1.-smoothstep(7.,9.,z+rubbed)));
     col=mix(col,metal,smoothstep(1.,1.7,x+.25*(hit.y+axleDrop)));   // the kingpin's nut
   }else col=metal;
 }else{
   // Its cut edge shows the layers of maple.
   float lit=.50+.62*light;
   col=mix(vec3(.60,.42,.27),vec3(.93,.80,.62),.5+.5*sin(5.2*hit.y))*lit;
   float side=smoothstep(.45,.62,abs(n.y));
   if(side>0.)col=mix(col,boardSide(hit,-n.y)*lit,side);
 }
 return col;
}
vec4 solid(vec2 p){
 solidZ=-1e3;
 vec2 span=vec2(1e3,-1e3);
 boardOn=boardOn&&boardShow>.02&&passes(p,boardAt,boardFrame*boardShow,vec3(-55,-11,-18),vec3(55,3.6,18),span);
#ifdef HAT
 hatOn=hatOn&&passes(p,hatAt,hatFrame,vec3(-22.5,-2,-22.5),vec3(22.5,hatTall+2.,22.5),span);
 if(wandOn){
   vec3 a=min(wandFrom,wandTo)-3.,b=max(wandFrom,wandTo)+3.;
   wandOn=wandOn&&passes(p,vec3(0),mat3(1),a,b,span);
 }
#endif
 if(span.y<span.x)return vec4(0);
 const float e=.16;
 float z=span.y,best=80.,rail=0.;
 vec3 at=vec3(0),n=vec3(0),parts=vec3(0),step_=vec3(0),which=vec3(0);
 int probe=-1;
 for(int i=0;i<64;i++){
   vec3 s=probe<0?vec3(p,z):at+step_;
   float d=solids(s);
   if(probe<0){
     if(d<best){best=d;at=s;parts=plankParts;rail=plankRail;which=vec3(boardD,hatD,wandD);}
     if(d>.03&&z>span.x&&i<56){z-=max(.10,.86*d);continue;}
     if(best>.4)break;
   }else{
     n+=step_*d;
     if(probe==5)break;
   }
   probe++;
   step_=vec3(probe/2==0,probe/2==1,probe/2==2)*(probe%2==0?e:-e);
 }
 if(best>1.5)return vec4(0);
 solidZ=at.z;
 vec3 line=ink;
#ifdef HAT
 bool silk=which.y<min(which.x,which.z);
 if(silk)line=mix(min(headRim+.30,vec3(1)),headRim*.7,white);
#endif
 vec4 c=vec4(line,1.)*(1.-smoothstep(.62-aa,.62+aa,best));
 if(probe<0)return c;
 n=normalize(n);
 float light=sat(.34+.52*n.z+.40*n.y-.12*n.x);
 vec3 col;
#ifdef HAT
 if(silk)col=hatColor((at-hatAt)*hatFrame,n*hatFrame,n);
 else if(which.z<which.x)col=wandColor(at,n,light);
 else
#endif
   col=boardColor((at-boardAt)*boardFrame/boardShow,n*boardFrame,n,light,parts,rail);
 return mix(c,vec4(col,1.),1.-smoothstep(.02,.02+aa*.9,best));
}
// Off the ground and in his hands: x, y, the top wheel's turn and speed, then yaw, pitch, roll and size. u[19].x
// brings it nearer to us, past his knees.
mat3 workFrame(){return turnX(u[21].z)*turnY(u[21].x)*turnZ(u[21].y);}
void board(vec2 p){
 int scene=int(u[16].w);
 boardAt=vec3(0);
 boardFrame=fromAbove();
 boardShow=1.;
 boardSpin=u[17].x/wheelSize;
 if(scene==1){
   // Under him, or anywhere he carries it: where it is, how it is turned, and how long its trails are.
   boardAt=vec3(u[17].z,deckRide+u[17].w,u[21].w);
   boardFrame*=turnY(u[21].x)*turnZ(u[21].y)*turnX(u[21].z);
   boardShow=1.-max(0.,u[17].y);
   boardCut=min(0.,u[17].y);
   over(vec3(.06,.015,.15),.58*boardShow*exp(-sq((p.x-boardAt.x)/34.)-sq(p.y/2.)-sq(u[17].w/9.)));
   float reach=43.*(1.-u[19].x);
   for(int j=0;j<2&&reach>1.;j++){
     float dx=boardAt.x+(j==0?-wheelBase:wheelBase)-p.x;
     float along=sat(dx/reach);
     float w=u[19].y*smoothstep(0.,5.,dx)*sq(1.-along);
     float height=p.y-2.2-1.65*float(j)-.52*sin(.21*dx-5.*time);
     vec3 trail=rainbow(4.*along+3.*float(j)+time*3.);
     shine(trail,w*(.7*exp(-sq(height/.86))+.43*exp(-sq(height/2.4))));
   }
 }else if(scene==3){
   // The kickturn swings the whole board round under him, nose up. A kickflip
   // rolls it about its long axis (u[17].y) and shows the whole underside.
   boardShow=u[21].w;
   float pitch=u[21].z;
   float up=sat(pitch*2.5);
   over(vec3(.06,.015,.15),.58*boardShow*exp(-sq((p.x+31.*up*u[21].x)/mix(34.*max(.4,abs(u[21].x)),13.,up))-sq(p.y/2.)));
   float away=1.-boardShow;   // small, it is behind him
   boardAt=vec3(-14.*away,deckRide+wheelBase*sin(pitch)+19.*away+3.*(1.-cos(u[17].y)),-34.*away);
   boardFrame*=turnY(atan(-u[21].y,u[21].x))*turnZ(pitch)*turnX(u[17].y);
 }else{
   if(p.y<0.)return;   // it comes up from behind the ledge
   boardAt=vec3(u[17].xy,21.+u[19].x);
   boardFrame=workFrame();
   boardShow=u[21].w;
   boardSpin=u[17].z;
 }
 boardOn=boardShow>.02;
}
// A spun wheel throws the same light his wheels leave on a ride.
void whirl(vec2 p,float amount){
 amount*=u[17].w;
 if(amount<.02)return;
 mat3 f=workFrame();
 vec2 q=p-u[17].xy-(f*vec3(wheelBase,-axleDrop,wheelTrack)).xy;
 float cross_=f[0].x*f[1].y-f[0].y*f[1].x;
 vec2 w=vec2(q.x*f[1].y-q.y*f[1].x,f[0].x*q.y-f[0].y*q.x)/cross_;
 float around=atan(w.y,w.x),tail=fract((around+u[17].z)/tau);
 float off=(length(w)-8.2)*abs(cross_)/max(.4,abs(cross_)*abs(cos(around))+abs(sin(around)));
 shine(rainbow(tau*tail)+.15,amount*sat(1.6*tail)*(1.1*exp(-sq(off/1.05))+.5*exp(-sq(off/3.))));
}

void umbrella(vec2 p){
 float open=u[17].x;
 if(open<.01)return;
 vec2 q=rot(p-vec2(24,48),-.16*u[17].y-.26);
 float shaft=length(q-vec2(0,clamp(q.y,-6.,67.)));
 over(ink,open*(1.-smoothstep(1.65,1.65+aa,shaft)));
 over(vec3(.9,.87,1.),open*(1.-smoothstep(.78,.78+aa,shaft)));
 float x=q.x/(.1+.9*open);
 float top=53.+14.*sqrt(max(0.,1.-sq(x/47.)));
 float bottom=51.+3.9*abs(sin(x*.134));
 float edge=max(abs(x)-46.8,max(q.y-top,bottom-q.y));
 vec3 dye=mix(pink,cyan,smoothstep(-39.,39.,x));
 dye*=.8+.2*cos(.269*x);
 over(ink,open*(1.-smoothstep(1.,1.+aa,edge)));
 over(dye,open*(1.-smoothstep(0.,aa,edge)));
 over(vec3(1),open*.65*(1.-smoothstep(.2,.2+aa,abs(edge+.9))));
}
