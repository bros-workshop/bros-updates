// Three billboards at separate depths, with the character between planes 1 and 2.
void curtains(vec2 q, bool front){
 const float depth=1.;
 float t=time*tau*.25;
 vec3 m=motion(sat((length(q)-.42)/2.32));
 for(int i=front?2:0;i<(front?3:2);i++){
   if(float(i)>2.-round(3.*dimmer))continue;
   if(i>0&&sleepMix>.5)continue;
   float j=float(i);
   float phase=t*(.61+.32*j)+j*2.31;
   float lag=(.09+.18*j)*walking*(1.+.31*sin(2.*t-.83*j));
   float x=q.x+lag+.18*sin(phase)+.05*sin(phase*2.+q.x*4.)+m.x*(.32+.19*j);
   float y=q.y-.54*m.y+.06*sin(phase+.9);
   float hem,span,w;
   if(i==0){
      hem=.72+.46*sin(2.47*x+phase)+.16*cos(4.3*x-.6*phase)-.2*depth;
      span=1.78;
      w=.58*(1.-smoothstep(1.45,2.68,abs(x+.18)));
   }else if(i==1){
      hem=-.60-.39*depth+.49*sin(x*3.1+.67*sin(phase))+.18*cos(4.6*x-phase);
      span=2.44+.35*cos(3.*x+phase);
      w=(1.-smoothstep(1.61,2.43,abs(x)))*smoothstep(.48,.98,abs(x));
   }else{
      float fold=x+1.21+.16*sin(phase)-.17*depth;
      hem=-1.30-.36*depth+.34*sin(3.75*x+phase*.58)+.22*sin(x*2.1-phase);
      span=1.55+.29*cos(phase+4.*x);
      w=(.52+.19*depth)*(1.-smoothstep(.36,1.13,abs(fold)))*(1.-smoothstep(-.94,-.22,q.x)*smoothstep(-1.11,-.53,q.y));
      w*=1.-smoothstep(-.27,.20,q.x);
   }
   if(w<=.001)continue;
   w*=smoothstep(-2.66,-2.25,q.x)* (1.-smoothstep(1.89,2.38,q.x))*(1.-smoothstep(1.97,2.95,q.y));
   float h=y-hem;
   float lift=max(0.,h)/span;
   float ray=.58+.21*sin(38.*x+.8*sin(8.*x+phase))+.14*sin(69.*x-phase)+.07*sin(117.*x+phase);
   float rip=.7+.3*sq(sin(8.*x+phase+.52*sin(5.*x-t)));
   float veil=exp(-2.24*lift*lift)*smoothstep(-.046,.036,h)*(.34+.83*ray)*rip;
   float edge=exp(-sq(h/(.033+.53*aa/radius)));
   float halo=exp(-sq(h/.18));
   float a=sat(w*(.27*halo+.87*veil+.76*edge)*power*(1.+.54*(m.z-1.)));
   vec3 low=i==0?vec3(.85,.16,.94):i==1?vec3(.07,1.,.63):vec3(.04,.90,1.);
   vec3 dye=i==0?vec3(.71,.08,.76):i==1?vec3(0.,.59,.44):vec3(.04,.41,.79);
   vec3 c=mix(mix(low,dye,white),vec3(.35,.15,.93),smoothstep(.06,.81,lift));
   if(front&&q.y<-.84)layer.rgb=mix(layer.rgb,c*layer.a,.38*w*exp(-sq(h/.56)));
   over(c,a);
   if(white<.5)shine(c,w*(.29*halo+.35*edge+.16*veil));
 }
}
