#version 330 core
uniform vec4 u[22];
uniform vec2 canvas;
uniform vec2 headState; // sleep amount, reduced motion
#define sleepMix headState.x
#define stillHead (headState.y>.5 || sleepMix>.5)
#define headTime (stillHead ? 0. : time)
#ifdef HEAD_ONLY
#define petalTime headTime
#else
uniform vec4 wear[24]; // costume, the breath's own clock, then its cloth, then the hat and wand
uniform vec4 frame[5]; // the same all over the picture, so offscreen.c works it out: his shoes, ankles, chest and spine
#define petalTime wear[0].y
#endif
uniform vec4 view; // origin in physical pixels, facing and optional alternate build
out vec4 color;
#define white u[18].z
#define time u[0].x
#define walking u[0].y
#define style int(u[0].z)
#define center u[1].xy
#define radius u[1].z
#define dimmer u[20].w
#define power (u[1].w*(1.-dimmer))
const float tau=6.2831853;
float aa=.5;
const vec3 cyan=vec3(.04,.94,1), blue=vec3(.09,.23,1), pink=vec3(1,.08,.94), ink=vec3(.11,.034,.21);
float sat(float x){return clamp(x,0.,1.);}
float sq(float x){return x*x;}
vec2 rot(vec2 p,float a){return mat2(cos(a),sin(a),-sin(a),cos(a))*p;}
float sm(float a,float b,float k){return min(a,b)-.25*k*sq(max(1.-abs(a-b)/k,0.));}
float tube(vec3 p,vec3 a,vec3 b,float ra,float rb){
 vec3 v=b-a;float h=sat(dot(p-a,v)/max(.0001,dot(v,v)));return length(p-a-h*v)-mix(ra,rb,h);
}
#ifndef HEAD_ONLY
// TORSO
// COSTUME
float body(vec3 p){
 vec3 h=u[3].xyz, s=u[4].xyz;
 float d=tube(p,h+vec3(0,5,0),s+vec3(0,2,0),10.7,8.);
 float strength=u[18].y;
 if(strength>0.)d=mix(d,skaterTorso(p,h,s,d),strength);
 // Add volume around the lower ribs and hips. Keep the underside in
 // place when seated, then taper the added volume into the neck.
 float extra=u[3].w-10.7;
 if(extra!=0.){
   float y=p.y-h.y;
   float belly=exp(-sq((y-10.)/8.8));
   float limit=smoothstep(-5.8,1.,y);
   d-=min(extra,2.41)*limit*(.51+.79*belly)*(1.-smoothstep(16.,30.,y));
   if(extra>2.41){
     // A rounded belly sits forward of the spine in profile. Its lower
     // pole stays at the seat contact, even when the hips reach the floor.
     float full=smoothstep(2.41,7.5,extra);
     vec3 mid=mix(h,s,.34)+vec3(4.2*walking,1.8,1.35);
     vec3 size=mix(vec3(9.,10.,8.),vec3(18.5,15.,14.5),full);
     float roundBody=(length((p-mid)/size)-1.)*size.z;
     d=sm(d,roundBody,3.3);
   }
 }
 float coat=d;
 for(int i=6;i<16;i+=5){
 vec3 a=u[i].xyz,k=u[i+1].xyz,f=u[i+2].xyz;
 float thigh=u[5].x;
 float leg=sm(tube(p,a,k,thigh,thigh*.89),tube(p,k,f,thigh*.89,min(thigh*.84,4.55)),1.5);
 vec3 q=p-f;
 vec2 turn=i==6?frame[2].xy:frame[2].zw,way=i==6?frame[1].xy:frame[1].zw;
 q.xy=vec2(dot(q.xy,turn),q.y*turn.x-q.x*turn.y);
 q.y+=.05+.277*q.z*abs(way.y);         // the grip tips toward us, and his soles with it
 q.xz-=i==6?frame[0].xy:frame[0].zw;
 q.xz=vec2(dot(q.xz,way),q.z*way.x-q.x*way.y);
 float foot=(length(q/vec3(8.98*u[5].z,4.95,5.9))-1.)*4.75;
 d=sm(d,sm(leg,foot,2.1),2.5);
 vec3 sh=u[i+3].xyz,e=u[i+4].xyz,m=vec3(u[i+4].w,u[i+3].w,u[i+2].w);
 float r=u[4].w;
 float arm=sm(tube(p,sh,e,r*1.14,r),tube(p,e,m,r,r*.85),1.4);
 if(strength>0.){
    vec3 cap=sh+vec3(i==6?-u[18].w*.29:u[18].w*.29,.22,0);
    d=sm(d,tube(p,s,cap,7.45,5.63),2.55);
    arm=mix(arm,sm(arm,tube(p,cap,mix(sh,e,.63),r*1.67,r*1.04),1.30),strength);
 }
 if(costume==2)coat=sm(coat,max(arm,dot(p-mix(e,m,.70),m-e)/max(.1,length(m-e))),2.4);
 vec3 size=mix(vec3(1),vec3(1.41,.57,1.1),u[16].y);
 arm=sm(arm,(length((p-m)/size)-u[5].y)*size.y,1.6);
 d=sm(d,arm,1.35);
 }
 garb=100.;
 if(clothed){garb=dressed(p,coat);d=min(d,garb);}
 return d;
}
#endif
vec3 rainbow(float a){return .53+.47*cos(a+vec3(0,-2.094,2.094));}
vec4 layer=vec4(0);
void over(vec3 rgb,float a){layer=mix(layer,vec4(rgb,1),sat(a));}
void shine(vec3 rgb,float a){layer.rgb+=rgb*a*(1.-.32*layer.rgb);layer.a=max(layer.a,sat(max(rgb.r,max(rgb.g,rgb.b))*a));}
// MATERIALS
#ifndef HEAD_ONLY
// One loop asks for every distance: down the ray to him, six more around the
// spot for its slope, then one for the shade between his parts. A single call
// keeps the first compile after an update short.
float himZ=-1e3;        // how near he is at this pixel
vec4 figure(vec2 p){
 if(p.y>max(max(74.,center.y+12.),max(u[9].w,u[14].w)+7.)||abs(p.x)>67.||p.y< -32.)return vec4(0);
 bool sculpted=u[18].y>.5;
 int reach=sculpted?84:48,probe=-1;
 float z=31.,nearest=100.,skin=0.,worn=100.,ao=0.;
 vec3 pt=vec3(0),off=vec3(0),n=vec3(0);
 for(int i=0;i<reach+8;i++){
   float d=body(probe<0?vec3(p,z):pt+off);
   if(probe<0){
     if(d<nearest){nearest=d;himZ=z;}
     if(d>=.042&&z>=-25.){
       z-=max(.09,d*(sculpted?.61:.86));
       if(i<reach-1)continue;
     }
     if(nearest>.55)break;
     pt=vec3(p,z);
   }else if(probe==0){
     skin=d;worn=garb;
     if(clothed)keepCloth();
   }else if(probe<7){
     n+=off*d;
     if(probe==6)n=normalize(n);
   }else{
     ao=sat(1.-d/3.);
     break;
   }
   probe++;
   int axis=(probe-1)/2;
   off=probe==0?vec3(0):probe<7?vec3(axis==0,axis==1,axis==2)*(probe%2==1?.14:-.14):n*3.;
 }
 if(nearest>1.45)return vec4(0);
 vec4 him=vec4(ink,1)*sat(1.-smoothstep(.64-aa,.64+aa,nearest));
 if(nearest>.55)return him;
 float shade=sat(.29+.67*n.z+.23*n.y-.16*n.x);
 float light=smoothstep(.07,.86,shade);
 vec3 c=mix(vec3(.52,.33,.76),vec3(1,.99,1),light);
 float soak=1.;
 if(worn<skin+.02){c=fabric(pt,light);soak=costume==2?.52:.85;}   // cloth takes less of the head's light
 else if(clothed)c=mix(ink,c,.35+.65*smoothstep(.10,1.5,worn));   // where cloth meets skin
 c*=mix(vec3(.68,.58,.84),vec3(1),smoothstep(-10.,4.,z));
 c*=1.-.39*ao;
 // Its light falls off down his body. Once he lies level with it, that is distance and not height.
 float level=1.-smoothstep(10.,16.,u[4].y-u[3].y);
 float below=max(0.,max(center.y-p.y-radius,level*(length(p-center)-radius-9.)));
 float falloff=soak*exp(-below/9.)*power*(.59+.41*smoothstep(3.,10.,abs(p.x-u[4].x)));
 vec3 spill=style==2?rainbow(4.9+.85*sin(time*1.57)+.09*p.x):mix(cyan,pink,smoothstep(-11.,14.,p.x));
 if(style==1)spill=mix(vec3(.06,1.,.72),vec3(.42,.24,1.),smoothstep(-10.,12.,p.x));
 if(style>=3)spill=deckDye(smoothstep(-13.,13.,p.x));
 c=mix(c,spill,falloff*(.42+.36*max(n.y,0.)));
 c+=falloff*spill*.33;
 return mix(him,vec4(c,1),sat(1.-smoothstep(.045,.045+aa*.78,nearest)));
}
#endif
float along;
vec2 travel=vec2(1,0);
// MOTION
// INFERNO
// DISCO
// ECLIPSE
// TRACKING
// AUDIO
// PLASMA
// SAKURA
// SILK
// MOONSHINE
void fire(vec2 p){
 // Stream coordinates run from the ball through the trailing tips.
 vec2 v=rot(vec2(dot(p,travel),p.y),.34-.11*walking);
 float x=-v.x/1.065; v.y/=1.05;
 along=sat(x/3.15);
 float wave=sin(6.2*x-1.5*tau*time),wave2=sin(4.7*x-tau*time);
 float y=v.y-(.095*wave+.09*wave2)*along;
 float d=(length(vec2((x-.65)*.85,y))-1.075);
 d=sm(d,length(vec2((x-1.17)*.92,y))-.79,.19);
 for(int j=0;j<4;j++){
 float i=float(j),a=i*1.97;
 float len=2.29+.53*sin(i*1.69-.45)+.11*sin(tau*time+a)+walking*.26;
 if(j==3)len=1.98+.13*sin(tau*time)+walking*.25;
 float h=sat((x-.65)/(len-.65));
 float yy=(i-1.5)*.51+.11*sin(x*5.-time*tau+a)*h-.13*pow(h,3.);
 float w=(.56-.065*abs(i-1.5))*pow(1.-h,.78)+.135*h;
 float edge=length(vec2(max(max(.65-x,x-len),0.),y-yy))-w;
 if(x>len-.43){
    vec2 last=vec2(len,(i-1.5)*.51+.11*sin(len*5.-time*tau+a)-.13);
    float curl=.176+.040*sin(3.14*time+a);
    vec2 mid=last+vec2(0,curl);
    for(int k=1;k<=6;k++){
       float f=float(k)/6.;
       vec2 point=mid+curl*vec2(sin(2.36*f),-cos(2.36*f));
       edge=min(edge,tube(vec3(x,y,0),vec3(last,0),vec3(point,0),.135*(1.1667-f),.135*(1.-f)));
       last=point;
    }
 }
 d=sm(d,edge,.12);
 }
 // Front depth of the flame volume, exposed in three emission bands.
 float depth=sqrt(max(0.,-d*(1.8+d)));
 float heat=sat(.32*x+.48*abs(y)+.33*d+.055*wave-.09*depth);
 heat+=.13*smoothstep(.37,.41,heat)+.09*smoothstep(.66,.70,heat);
 if(style==3){inferno(x,y,d,heat,wave);return;}
 vec3 c=mix(cyan,blue,smoothstep(.10,.78,heat));
 c=mix(c,pink,smoothstep(.70,1.16,heat+.28*y));
 c=mix(c,cyan,.39*(1.-smoothstep(-.34,-.29,d+.08*wave2))*(1.-along));
 c=mix(c,blue,.3*smoothstep(-.19,-.16,d)*(1.-sat(y)));
 shine(mix(blue,pink,sat(y+.25)),.47*exp(-5.*abs(d))*power);
 over(c*power,1.-smoothstep(-aa/radius,aa/radius,d));
 shine(mix(blue,pink,sat(y+.53)),.57*exp(-32.*abs(d)));
}
// SKY
void orbit(vec2 p,bool front){
 for(int i=0;i<2;i++){
 if(i==1&&(dimmer>.5||sleepMix>.5))continue;
 float j=float(i);along=.89-.55*j;
 vec3 shift=motion(along);
 float angle=u[20].z+.64*shift.y+(j-.5)*.13+.035*sin(time*tau*.5-along)-walking*.115*cos(time*tau-1.1);
 vec2 q=rot(p+vec2(shift.x*.68,-shift.y*.52),angle);q.x+=.04+walking*(.07+.055*sin(time*tau-1.3)); q.y+=walking*.071*sin(2.*time*tau-1.5);
 vec2 axes=vec2(1.68-.16*j,.455+.03*j+max(0.,u[2].z)*1.48);
 axes*=1.+.24*(shift.z-1.);
 vec2 v=q/axes;
 bool nearSide=(q.y>0.)==(i==1);
 if(front!=nearSide)continue;
 float dist=abs(length(v)-1.)/max(.01,length(normalize(v)/axes));
 float a=atan(v.y,v.x);
 vec3 c=mix(rainbow(a+time*tau*.25+1.5*j),vec3(.54,.93,1),pulseAt(along)*.93)*shift.z;

 float native=1.-smoothstep(1.,2.,u[0].w);
 float mask=front?smoothstep(.97,1.06,length(p)):1.;
 shine(c,mask*(.59-.38*white)*exp(-15.*dist));
 over(mix(c+.37,c*.69,white),mask*(1.-smoothstep(.013+.016*white+.009*native,.024+.024*white+.013*native+aa/radius,dist)));
 float phase=time*tau*(.5+j*.25)+j;
 vec2 delta=q-axes*vec2(cos(phase),sin(phase));
 float l=length(delta);
 shine(c+.8,mask*(exp(-22.*l)+.56*exp(-45.*min(abs(delta.x),abs(delta.y))-7.*l)));
 }
}
#ifdef HEAD_ONLY
// Arcade draws the rear effect, its own moving body, then the glass and foreground.
in vec2 v_px;
uniform vec4 u_rect;
uniform int plane;  // 0 complete face, 1 behind body, 2 in front
#define pixel (v_px-u_rect.xy)
#else
#define pixel gl_FragCoord.xy
// PROPS
#endif
void main(){
 vec2 p=(pixel-view.xy)*vec2(view.z,-1.)/u[0].w;
 p.x-=u[5].w;aa=.52/u[0].w;
 vec2 q=(p-center)/radius;
 // The blossom shuts over a smaller glass and leaves only the neck behind it.
 float cover=style==10?1.-bloomFold():1.,glassSize=style==10||style==12?.88:1.;
 float opening=style==11?1.-silkShut():cover;
#ifndef HEAD_ONLY
 if(u[16].w==5.) q/=vec2(1.+.18*u[21].x,1.-.22*u[21].x);
#endif
 float r=length(q),a=atan(q.y,q.x);
 vec3 rim=style==2?rainbow(a+time*tau*.25):mix(cyan,pink,smoothstep(-.63,1.,q.y+.64*q.x));
 if(style==1)rim=mix(vec3(.08,1.,.74),vec3(.48,.22,1.),sat(.5+.45*q.x+.13*sin(time*1.57)));
 if(style>=3)rim=deckDye(sat(.5+.41*q.x+.31*q.y));
 if(style==6)rim=vec3(.94,.97,1.);
 bool glow=style<7;
 float awake=1.-sleepMix;
#if defined(HAT) && !defined(HEAD_ONLY)
 headRim=rim;
 dressUp();
 bool wand=wandOn;
#endif
#ifndef HEAD_ONLY
 vec4 him=r>.96*glassSize*cover&&u[3].w>0.?figure(p):vec4(0);
 over(vec3(.075,.01,.17),.49*exp(-sq(p.x/21.)-sq(p.y/2.3))*(1.-u[16].z));
 if(white>1.5){
   color=vec4(vec3(.076,.06,.14),max(him.a,1.-smoothstep(.98,1.02,r)));
   return;
 }
#endif
 // Compress the distant tips into the available trailing margin. Near the
 // face the mapping is 1:1, including during a turn or a clamped overlay.
 vec2 edge=min(pixel,canvas-pixel);
#ifndef HEAD_ONLY
 // A lean anchors the rig exactly on the bezel. Feather only the opposite side.
 if(view.x==0.)edge.x=canvas.x-pixel.x;
 if(view.x==canvas.x)edge.x=pixel.x;
#endif
 float margin=min(edge.x,pixel.y)/u[0].w;
 float fade=smoothstep(.95,9.,margin);
#ifdef HEAD_ONLY
 // The same face sits in a small hexagon on the upgrade card and next
 // to the rank in the HUD. Feather the outer glow inside the badge.
 if(plane==0)fade*=1.-smoothstep(1.69,2.10,r);
#endif
 // The tail passes behind the glass. Preserve the face and its rim.
 float yaw=1.-2.*u[20].x;
 vec2 fx=rot(q,-u[20].z)*(1.+.68*u[20].y);
 if(u[16].w==0.){
    if(style==1)fx.y-=.57*u[21].x;
    if(style==2)fx.y-=.36*u[21].x;
 }
 fx.x*=yaw<0.?-1.:1.;
 fx.x/=max(.28,abs(yaw));
#ifdef HEAD_ONLY
 if(plane==0 && style!=2)fx*=1.+.25*smoothstep(.95,1.76,r);
 if(plane!=2){
#endif
 if(r<4.36&&r>.96*glassSize*opening&&dimmer<.99){
 if(style==0||style==3){
    float behind=(view.z*yaw>0.?pixel.x:canvas.x-pixel.x)/u[0].w;
    float stretch=sq(max(0.,1.-behind/39.))*2.05*smoothstep(1.,1.85,-fx.x);
    fx*=1.+dimmer*1.29;
    fire(stream(fx-vec2(stretch,0.)));
 }
 if(style==3)sparks(fx);
 if(style==4){codeRain(q,0.); codeRain(q,1.);}
 if(style==5)eclipse(fx);
 if(style==6)tracking(fx,false);
 if(style==7){
#ifdef HAT
   headband(p);
#endif
   headset(q,false);
 }
 if(style==8)bluetooth(q,false);
 if(style==9)dyeTrail(fx);
 if(style==10){petalFall(q,false);corona(q,false);}
 if(style==11)silkHead(q);
 if(style==12){goldDust(q,false);wings(q);}
 if(style==1)curtains(fx,false);
 if(style==2){
   orbit(fx,false);
   for(int i=0;i<7;i++){
     float j=float(i),f=fract(.25*time+j*.391);
     vec2 pos=vec2(-.56-f*1.68,.99*sin(j*2.38)+.22*sin(f*tau+j));
     float dist=length(fx-pos);
     vec3 c=rainbow(j+time);
     float w=sin(f*3.14159);
     shine(c,.51*w*exp(-dist*16.));
     over(mix(c+.38,c*.71,white),w*(1.-smoothstep(.021,.043+aa/radius,dist)));
   }
 }
 }
 if(white>.5&&(style==0||style==3)&&r>.98&&layer.a>.001){
   vec3 rgb=clamp(layer.rgb/layer.a,0.,1.);
   float intensity=style==1?.87:.90;
   float cover=style==1?smoothstep(.14,1.,layer.a)*.96:smoothstep(.22,.95,layer.a);
   rgb=pow(rgb,vec3(1.45))*intensity;
   layer=vec4(rgb*cover,cover);
 }
 if(style==0)layer.rgb=mix(layer.rgb,blue*layer.a,min(1.,dimmer*1.45));
 if(style==0||style==3)layer*=awake;
 layer*=fade*(1.-dimmer);
#ifndef HEAD_ONLY
 if(u[16].w==4.)umbrella(p);
 if(u[16].w==1.||u[16].w==3.||u[16].w==6.)board(p);
 vec4 held=boardOn||hatOn||wandOn?solid(p):vec4(0);
#endif
 if((style==0||style==3)&&r>1.&&u[19].w>.5){
    float cursor=u[19].x<2.?sat((r-.91)/2.27):sat((.18-q.x)/3.15);
    float bright=motion(cursor).z-1.;
    float pulse=pulseAt(cursor);
    float material=smoothstep(.16,.86,layer.a)*(1.-smoothstep(2.35,3.1,r));
    float crest=material*pulse;
    vec3 original=layer.rgb;
    vec3 hue=original/max(.01,max(max(original.r,original.g),original.b));
    layer.rgb=mix(original,hue*(.97-.2*white)*layer.a,crest);
    if(u[19].x<2.){
       layer.rgb+=crest*layer.a*(style==3?vec3(.22,.17,.012):vec3(.015,.22,.26));
       bright=0.;
    }
    layer.rgb*=1.+.23*bright;
    shine(style==3?rim:mix(cyan,pink,sat(q.y+.32)),bright*.14*layer.a);
 }
#ifdef HEAD_ONLY
 }
 if(plane==1){
    // Separate the glass from the bright ice under Aurora in the arena.
    if(style==1)over(vec3(.014,.031,.09),.72*(1.-smoothstep(1.03,1.23,r)));
    color=vec4(min(layer.rgb,vec3(layer.a)),layer.a)*smoothstep(.84,3.,margin);
    return;
 }
#else
 if(u[16].y>0.&&p.y<0.){
   for(int i=8;i<16;i+=5){
     vec2 v=p-u[i].xy-vec2(5,-3);
     over(ink,.44*u[16].y*exp(-sq(v.x/11.)-sq(v.y/6.5)));
   }
 }
 if(held.a>0.)him=solidZ>himZ?held+him*(1.-held.a):him+held*(1.-him.a);
 layer=him+layer*(1.-him.a);
 if(u[16].w==2.)sack(p);
 if(u[16].w==6.)whirl(p,1.-.75*held.a);
#endif
 if(glow)shine(rim,awake*(.62-.4*white)*exp(-abs(r-1.)*7.)*power);
 if(u[19].w>.5){
   float p0=pulseAt(0.);
   shine(rim,p0*exp(-abs(r-1.)*9.));
 }
 vec3 normal=vec3(q,sqrt(max(0.,1.-r*r)));
 vec3 glass=vec3(.022,.011,.062)+vec3(.044,.008,.066)*sat(q.y+.22)+rim*.19*pow(1.-normal.z,2.)+.028*pow(max(0.,dot(normal,normalize(vec3(-.48,.7,.55)))),12.);
 if(style==4&&r<1.+px())glass=mix(glass,disco(q),1.-.78*sleepMix);
 if(style==9){
    shine(dyeColor(dyeHue()-.06),(.34-.2*white)*(1.-.6*sleepMix)*(1.-dimmer)*exp(-3.4*max(0.,r-.95)));
    plasma(q);
    cover=0.;
 }
 if(style==10){
    glass=mix(vec3(.13,.032,.085),vec3(.29,.075,.18),sat(.5+.6*q.y))+vec3(1.,.8,.9)*.15*pow(max(0.,dot(normal,normalize(vec3(-.48,.7,.55)))),9.);
 }
 if(style==12&&r<1.)glass=honeyGlass(q,normal);
 over(glass,cover*(1.-smoothstep(glassSize-aa/radius,glassSize+aa/radius,r)));
 float line=(style==2?.049+.016*white:.023)*(1.+.5*(power-1.));
 if(glow)shine(rim,awake*exp(-abs(r-1.)*27.)*power);
 if(style==3)rim=mix(rim,vec3(.93,.22,.01)*smoothstep(-.65,.18,sin(17.*a+2.*sin(7.*a))),sleepMix);
 over(mix(style==10||style==12?rim:rim+.37,rim*.84,white)*(1.-.77*dimmer)*(1.-.45*sleepMix),(style==11?sat(3.*opening-2.):cover)*(1.-smoothstep(line*.5,line+aa/radius,abs(r-glassSize))));

 if(u[19].w>.5)shine(rim,pulseAt(0.)*exp(-abs(r-1.)*18.));
 if(style==11)cover*=1.-silkLid();
#ifdef HAT
 // Whatever is nearer than the ball goes back over it, and later over his eyes.
 float before=0.;
 if(held.a>0.){
   if(wear[17].w<.5&&r<1.)layer.rgb*=1.-.6*held.a-.5*(1.-held.a)*smoothstep(.12,.72,rot(q,-u[2].y).y);
   if((boardOn&&r<1.1||hatOn||wandOn)&&solidZ>max(himZ,radius*sqrt(max(0.,1.-r*r))-.5)){before=held.a;layer=held+layer*(1.-held.a);}
 }
 vec4 bare=layer;
#endif
 if(style>=4&&style!=5&&style<9){
    vec4 under=layer;
    if(style==4){
       if(sleepMix<.5)glints(q);
       codeRain(q,2.);
    }
    if(style==6)tracking(fx,true);
    if(style==7)headset(q,true);
    if(style==8)bluetooth(q,true);
    layer=mix(under,layer,fade);
 }
 if(style==2){
    vec4 under=layer;
    orbit(fx,true);
    layer=mix(under,layer,fade*(1.-dimmer)*smoothstep(.97,1.05,r));
 }
 if(style==1){
    vec4 under=layer;
    curtains(fx,true);
    layer=mix(under,layer,fade*(1.-dimmer)*smoothstep(.97,1.05,r));
 }
 if(r<.98*glassSize){
 vec2 v=rot(q,-u[2].y);
 for(int j=-1;j<=1;j+=2){
 float x=u[2].x+.283*float(j);
 vec2 e=v-vec2(x,u[2].z);
 float open=u[2].w,face=u[18].x;
 if(face>1.5){if((face>2.5)==(j>0))open=0.;face=0.;}   // one eye shut: 2 on the left, 3 on the right
 vec2 dim=vec2(.129*sqrt(max(.01,1.-x*x))+.01,.022+.257*open);
 if(style==12)dim=mix(vec2(.95*dim.x,.042),dim,sat(4.*open));   // lit eyes keep apart when they close
 float d=(length(e/dim)-1.)*min(dim.x,dim.y);
 if(face>0.){float arc=length(vec2(max(abs(e.x)-.12,0.),e.y-.063+.091*sq(min(abs(e.x),.12)/.12)))-.048; d=mix(d,arc,face);}
 if(face<0.)d=abs(e.x*float(j)+.09-abs(e.y))-.046+max(0.,abs(e.y)-.13)*2.;
 if(style==9){dyeEye(d,e,open);continue;}
 vec3 eye=vec3(1),bloom=vec3(.55,.46,.83)*.24;
 if(style==10){eye=mix(vec3(1.,.62,.80),vec3(1.,.97,.985),smoothstep(-.17,.08,e.y));bloom=vec3(1.,.24,.55)*.62;}
 if(style==12){eye=mix(vec3(1.,.70,.25),vec3(1.,.97,.88),smoothstep(-.17,.08,e.y));bloom=vec3(1.,.46,.06)*.66;eye*=1.-.12*sleepMix;}
 shine(bloom,cover*exp(-(style==12?mix(27.,11.,sat(2.*open)):style==10?11.:18.)*abs(d)));
 over(eye,cover*(1.-smoothstep(-aa/radius,aa/radius,d)));
 }
 }
#ifdef HAT
 if(r<.98*glassSize)layer=mix(layer,bare,before);
 wandOn=wand;
 wandLight(p);
#endif
 if(style==10){corona(q,true);petalFall(q,true);}
 if(style==12)goldDust(q,true);
 color=vec4(min(layer.rgb,vec3(layer.a)),layer.a)*smoothstep(.84,3.,margin);
}
