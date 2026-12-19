// The House flame field feeds Hellfire's ember, amber and sulfur bands.
void inferno(float x,float y,float d,float heat,float wave){
 float core=1.-smoothstep(.87,1.55,length(vec2(x,y)));
 float hot=1.-smoothstep(.18,1.12,.38*x+.41*abs(y)+.14*y+.035*wave+.16*d);
 vec3 c=mix(vec3(.70,.014,.046),vec3(1.,.19,.018),smoothstep(.06,.53,hot));
 c=mix(c,vec3(1.,.67,.075),smoothstep(.43,.86,hot));
 c=mix(c,vec3(1.,.97,.69),core*.92);
 float green=(1.-smoothstep(.05,.35,abs(y+.38+.09*wave)))*smoothstep(.25,.84,core+flash()*.6);
 c=mix(c,vec3(.24,1.,.34),green);
 float edge=exp(-abs(d)*18.);
 shine(vec3(1.,.17,.013),.58*exp(-abs(d)*5.)*power);
 over(c*(.84+.16*power),fillEdge(d));
 shine(vec3(1.,.17,.01),.52*edge);
}
void sparks(vec2 q){
 for(int i=0;i<6;i++){
   float j=float(i),t=fract(time*.5+j*.38197);
   vec2 s=vec2(-1.13-.13*j-.85*t+.11*sin(j+time*3.),.36+.16*sin(j*4.)-2.2*t*t);
   float d=length((q-s)*vec2(1.12,.74));
   float w=sin(t*3.14159);
   shine(vec3(1.,.19,.015),.58*w*exp(-d*10.));
   over(mix(vec3(1.,.66,.14),vec3(.93,.13,.02),t),w*fillEdge(d-.063));
 }
}
