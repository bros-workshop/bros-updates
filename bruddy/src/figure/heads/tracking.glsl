// Short, staggered faults. The eye pass stays continuous over the displaced glass.
void tracking(vec2 p,bool front){
 if(sleepMix>.5)return;
 float t=mod(headTime,8.),beat=floor(t*16.);
 float hiccup=max(exp(-sq((t-1.85)/.15)),max(exp(-sq((t-4.01)/.11)),exp(-sq((t-6.69)/.21))));
 float powerUp=stillHead?0.:max(hiccup,abs(gust()));
 float scan=stillHead?0.:pulseAt(sat(.53-.46*p.y));
 float wobble=.5+.5*sin(beat*7.78);
 float row=floor(p.y*11.);
 float block=sin(13.4*row+beat*5.21);
 float fault=step(.46,abs(block))*block;
 float cut=step(abs(p.y-.50),.057)-step(abs(p.y+.56),.085);
 float slip=(.19+.29*powerUp+.17*scan)*(1.-flash());
 float shift=(cut*(.23+.17*wobble)+fault*(.52*powerUp+.32*scan))*(1.-flash());
 vec2 delta=vec2(cos(.785398*t),.58*sin(.785398*t))*slip;
 vec3 c0=vec3(.0,.91,1.),c1=vec3(1.,.14,.84);
 if(!front){
   for(int i=0;i<2;i++){
     float s=2.*float(i)-1.;
     vec2 v=p-s*delta-vec2(shift-.39*gust(),0.);
     float d=abs(length(v)-1.);
     vec3 c=mix(c0,c1,float(i));
     shine(c,.59*exp(-d*10.)*(1.-white));
     over(c*(1.-.21*white),fillEdge(d-.068));
     float ghost=length(v+vec2((.65+.44*float(i))*(.50+powerUp),.09*s))-1.;
     over(c,.39*powerUp*fillEdge(abs(ghost)-.084));
   }
   for(int i=0;i<10;i++){
     float j=float(i),s=i%2==0?-1.:1.;
     float jump=floor(t*3.);
     vec2 pt=vec2(s*(1.25+.34*sin(4.*j+jump)+.51*powerUp)-.23*gust(),.245*(j-4.5)+.1*wobble);
     vec2 size=vec2(.064+.15*step(.7,sin(j*8.))+.12*powerUp,.052+.05*powerUp);
     float level=i<4?.88:powerUp;
     over((s<0.?c0:c1)*(1.-.33*white),level*fillEdge(box2(p-pt,size))*(1.-flash()));
   }
 }else{
   float r=length(p-vec2(shift,0.));
   float mask=smoothstep(.48,.85,length(p))*smoothstep(.025,.13,abs(shift));
   over(mix(vec3(.032,.024,.12),shift<0.?c0:c1,.23),mask*fillEdge(r-1.));
   over(shift<0.?c0:c1,mask*fillEdge(abs(r-1.)-.062));
 }
}
