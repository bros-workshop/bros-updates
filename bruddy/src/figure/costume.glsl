// One costume at a time, cut to the moving body. wear[0] holds the choice, the
// breath's clock and how far the body has gathered into the ball. The strands
// that hang free arrive as solved points (cloth.h), from wear[1] on.
#define costume int(wear[0].x)
#define gathered wear[0].z
#define clothed (costume>0)
float garb;             // distance to the costume at the last body() sample
float seam;             // between the hood and the coat
#define dressSide chestSide
#define dressFront chestFront
#define dressSpine frame[4].xyz
vec2 cloth;             // along and across the nearest strand
float hang;             // distance to the nearest strand
vec2 cords;             // and to each drawstring
// What fabric() needs from the sample on his surface. Later samples overwrite the rest.
vec2 keptCloth,keptCords;
float keptSeam,keptHang;
void keepCloth(){keptCloth=cloth;keptCords=cords;keptSeam=seam;keptHang=hang;}
// A flat strand. Its width turns toward the viewer, so it never goes edge-on.
float strand(vec3 p,int first,int count,vec2 width,float thick,bool pointed){
 float d=100.;
 for(int i=0;i<count-1;i++){
   vec3 a=wear[first+i].xyz,t=wear[first+i+1].xyz-a;
   float len=max(.01,length(t)),h=dot(p-a,t)/(len*len),k=sat(h);
   vec3 v=p-a-t*k;
   if(dot(v,v)>sq(d+width.x+width.y))continue;
   vec3 across=normalize(cross(t,vec3(-.22,.02,1.))),out_=cross(across,t/len);
   float along=(float(i)+k)/float(count-1);
   float w=mix(width.x,width.y,along);
   if(pointed)w=mix(width.x,width.y,min(1.,along/.80))*(1.-smoothstep(.78,1.02,along));
   vec3 q=vec3(max(abs(dot(v,across))-max(0.,w-thick),0.),dot(v,out_),(h-k)*len);
   float e=length(q)-min(thick,w);
   if(e<d)cloth=vec2(along,dot(v,across));
   d=sm(d,e,.7);
 }
 return d;
}
float ring(vec3 v,float size,float thick,float tilt){
 float a=dot(v,dressSide),c=dot(v,dressFront);
 return length(vec2(length(vec2(a,c*1.06))-size,v.y+tilt*c))-thick;
}
const vec2 scarfWidth=vec2(3.7,4.5);
float scarf(vec3 p,float d){
 vec3 v=p-u[4].xyz-dressSpine*2.7;
 d=min(d,sm(ring(v,9.3,4.1,.19),ring(v-vec3(0,4.4,0),9.0,3.7,-.12),.5));
 vec3 knot=p-wear[1].xyz-vec3(0,.6,0);
 return sm(d,(length(knot/vec3(4.2,3.7,3.4))-1.)*3.5,.6);
}
float tie(vec3 p,float d){
 vec3 knot=p-wear[1].xyz-vec3(0,.3,0);
 d=sm(d,(length(knot/vec3(2.75-.24*knot.y,2.5,2.1))-1.)*2.1,.35);
 // Collar wings, folded down on either side of the knot.
 vec3 front=normalize(dressFront+vec3(0,0,dressFront.z<0.?0.:.7)),v=p-wear[1].xyz-vec3(0,1.,0);
 vec2 q=vec2(abs(v.x*front.z-v.z*front.x),v.y);
 float wing=max(max(dot(q-vec2(.9,1.8),vec2(-.77,-.64)),dot(q-vec2(5.3,-3.6),vec2(.97,-.25))),dot(q-vec2(.9,1.8),vec2(-.24,.97)));
 return min(d,max(wing-.35,abs(dot(v,front)+.9+q.x*q.x*.055)-1.));
}
// A strap around his neck and down to a badge. The badge swings on the last segment.
vec3 badgeAt(vec3 p){
 vec3 t=normalize(wear[3].xyz-wear[2].xyz),across=normalize(cross(t,vec3(-.22,.02,1.)));
 vec3 q=p-wear[3].xyz-t*4.4;
 return vec3(dot(q,across),dot(q,t),dot(q,cross(across,t)));
}
float lanyard(vec3 p,float d){
 vec3 v=p-u[4].xyz-dressSpine*4.6;
 d=min(d,ring(v,8.9,.95,.22));
 for(int i=0;i<2;i++){
   vec3 a=u[4].xyz+dressSpine*3.4+dressSide*(i==0?-5.4:5.4)+dressFront*7.6;
   d=min(d,tube(p,a,wear[1].xyz,.95,.8));
 }
 vec3 b=abs(badgeAt(p))-vec3(3.9,4.9,.5);
 return min(d,length(max(b,0.))+min(max(b.x,max(b.y,b.z)),0.)-.55);
}
// The torso and both sleeves come from body(), a coat's thickness further out.
float hoodie(vec3 p,float coat){
 vec3 h=u[3].xyz,s=u[4].xyz;
 float y=dot(p-h,dressSpine);
 float hem=exp(-sq((y+1.2)/2.1));
 float d=max(coat-1.25-.75*hem,-2.9-y);
 // The hood lies open on his shoulders and slumps down his back.
 vec3 v=p-s-dressSpine*4.3;
 float a=dot(v,dressSide),c=dot(v,dressFront);
 float len=length(vec2(a,c)),back=sq(sat(.5-.5*c/max(.1,len)));
 float roll=length(vec2(len-10.4-3.4*back,(v.y+2.2*(1.-back)-1.6*back)*.86))-3.3-3.1*back;
 vec3 sack=p-wear[10].xyz;
 float fall=(length(vec3(dot(sack,dressSide)/8.8,sack.y/8.8,dot(sack,dressFront)/6.6))-1.)*6.6;
 roll=sm(roll,fall,3.4);
 seam=roll-d;
 d=min(d,roll);
 cords=vec2(100);
 for(int i=0;i<6;i++){
   int j=i%3,k=i/3;
   vec3 a=wear[1+4*k+j].xyz;
   cords[k]=min(cords[k],tube(p,a,wear[2+4*k+j].xyz,.62,j==2?.98:.62));
 }
 return min(d,min(cords.x,cords.y));
}
float dressed(vec3 p,float coat){
 float d;
 if(costume==2)d=hoodie(p,coat);
 else{
   hang=100.;
   vec2 at=vec2(0);
   for(int i=0;i<(costume==1?2:1);i++){
     float e=costume==4?strand(p,1,3,vec2(1.),.7,false):strand(p,1+6*i,6,costume==1?scarfWidth:vec2(1.95,4.05),costume==1?1.3:.95,costume==3);
     if(e<hang){hang=e;at=cloth;}
   }
   cloth=at;
   d=costume==1?scarf(p,hang):costume==4?lanyard(p,hang):tie(p,hang);
 }
 return d+gathered*9.;
}
float fineLine(float d,float w){return 1.-smoothstep(w,w+aa*1.1,abs(d));}
vec3 fabric(vec3 p,float light){
 float knit=smoothstep(.42,.16,aa);       // threads show only when there are pixels for them
 vec3 c;
 if(costume==1){
   vec3 yarn=vec3(.33,.27,.86),ice=vec3(.62,1.,.90);
   vec2 at=keptCloth;
   c=yarn;
   if(keptHang<.35){
     float u_=at.x*6.2;
     c=mix(yarn,ice,step(3.75,u_)*step(u_,4.45)+step(4.95,u_)*step(u_,5.35));
     c*=1.-.20*knit*abs(sin(3.4*at.y))*(.6+.4*abs(sin(u_*9.+2.2*abs(at.y))));
     if(u_>5.85)c=mix(c,ice,.9)*(1.-.45*step(.35,abs(fract(at.y*.72)-.5)));
   }else{
     vec3 v=p-u[4].xyz-dressSpine*2.7;
     float turn=atan(dot(v,dressSide),dot(v,dressFront));
     float band=fract(turn*1.35+.10*v.y+.15);
     c=mix(yarn,ice,step(.80,band));
     c*=1.-.20*knit*abs(sin(13.*turn+1.1*v.y));
     c*=mix(.62,1.,smoothstep(.0,.9,abs(v.y-2.2+.03*dot(v,dressFront))));
   }
 }else if(costume==2){
   c=mix(vec3(.335,.30,.455),vec3(.45,.41,.59),smoothstep(.5,-.5,keptSeam));   // the hood catches more light
   vec3 cyan_=vec3(.0,.91,1.),hot=vec3(1.,.14,.84);
   vec3 v=p-u[3].xyz;
   float y=dot(v,dressSpine),x=dot(v,dressSide),z=dot(v,dressFront);
   // Printed out of register: cyan to one side, pink to the other.
   if(z>1.){
     vec2 q=vec2(abs(x),y-4.6);
     float pocket=max(q.y-3.4,max(-q.y-4.,q.x-6.4+.62*max(0.,q.y+1.)));
     c*=1.-.13*step(pocket,0.);
     c=mix(c,x<0.?cyan_:hot,.85*fineLine(pocket,.26)*step(-3.6,q.y));
   }
   c*=mix(.44,1.,smoothstep(.0,.9+.5*aa,abs(keptSeam)));
   if(y<1.)c*=.80+.12*knit*sin(4.*x+4.*z);
   for(int i=0;i<2;i++){
     vec3 e=u[10+5*i].xyz,m=vec3(u[10+5*i].w,u[9+5*i].w,u[8+5*i].w);
     vec3 w=m-e;float t=dot(p-e,w)/max(.01,dot(w,w));
     if(length(p-e-w*sat(t))<u[4].w+2.6&&t>.50)c*=.80;
     if(keptCords[i]<.18)c=i==0?cyan_:hot;
   }
   // Inside the hood, where it opens behind his neck.
   vec3 n=p-u[4].xyz-dressSpine*4.3;
   float len=length(vec2(dot(n,dressSide),dot(n,dressFront)));
   c*=1.-.72*smoothstep(-.4,1.2,n.y)*smoothstep(12.2,10.2,len);
 }else if(costume==4){
   vec3 q=badgeAt(p),pink=vec3(1.,.16,.46);
   c=pink;
   if(max(abs(q.x)-4.6,abs(q.y)-5.6)<0.&&abs(q.z)<1.4){
     c=mix(vec3(.98,.97,1.),pink,smoothstep(-2.3-aa,-2.3,-q.y-4.8+.2));
     c=mix(c,vec3(1.,.62,.16),smoothstep(1.75+aa,1.75,length(q.xy-vec2(0.,-.7))));
     c=mix(c,vec3(.45,.42,.58),step(abs(q.y-2.5),.42)*step(abs(q.x),2.5)+step(abs(q.y-3.8),.42)*step(abs(q.x),1.7));
   }
 }else{
   vec3 knot=p-wear[1].xyz;
   if(keptHang<.4||length(knot/vec3(2.9,2.7,3.))<1.12){
     float at=p.y*.92+(keptHang<.4?keptCloth.y:knot.x)*.80;
     float stripe=fract(at*.185);
     c=mix(vec3(.155,.165,.205),vec3(.70,.74,.82),step(.70,stripe)*step(stripe,.90));
     if(length(knot/vec3(2.9,2.7,3.))<1.)c=mix(c,vec3(.20,.21,.26),.65);
   }else c=vec3(.97,.97,1.);
 }
 return c*mix(vec3(.40,.35,.58),vec3(1.13,1.12,1.10),light);
}
