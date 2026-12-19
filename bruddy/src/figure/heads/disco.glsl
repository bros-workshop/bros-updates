// Rain Check's staggered glyph grid, scaled for the 32 px ball. A column
// writes one row at a time. Old characters stay put as the bright tip falls.
const float rainDensity=2.;
float rainHash(float n){
 return fract(52.982*fract(.06711*n+.01773*n*n));
}
float rainTime(){
 return headState.y>.5?0.:time*mix(1.,.22,sleepMix);
}
float rainClock(float seed,float depth,float period){
 float cycles=depth==0.?2.:depth==1.?4.:5.;
 return rainTime()*period*(cycles+floor(rainHash(seed+1.)*3.))/8.+period*rainHash(seed+9.);
}
// Sample at the center of the reflector so a passing drop lights the
// whole tile. The underlying longitude and glyph clocks are unchanged.
float reflection(vec2 tile,float spin){
 if(stillHead)return 0.;
 vec2 a=(tile+.5)*tau/vec2(18.,16.)+vec2(spin,0.);
 vec2 p=vec2(sin(a.x)*cos(a.y),sin(a.y));
 float seed=42.+sign(p.x)*1.5;
 float tip=mod(floor(rainClock(seed,2.,14.))+7.,14.)-7.;
 float dy=p.y+.472*(tip+.5-rainHash(seed-5.));
 return .56*exp(-sq(dy/.34))*smoothstep(.39,.87,abs(p.x));
}
// Longitude and latitude are sampled on the glass, with a different reflector
// normal per cell. All glyph edges use cell space, including at the poles.
float glyph(vec2 uv, int index){
 const int bits[12]=int[12](31599,11415,29671,29647,23497,31183,31215,29257,31727,31695,18964,5273);
 ivec2 b=ivec2(floor(clamp(uv,0.,.999)*vec2(3.,5.)));
 return float((bits[index%12]>>(b.x+3*b.y))&1);
}
vec3 disco(vec2 p){
 vec2 face=rot(p,-u[2].y);
 vec3 n=vec3(face,sqrt(max(.001,1.-dot(p,p))));
 float t=headTime*tau*.125;
 float lon=atan(n.x,n.z),lat=asin(clamp(n.y,-1.,1.));
 float spin=t+.34*gust()+.09*sin(2.*t);
 vec2 uv=vec2((lon-spin)*18./tau,lat*16./tau);
 vec2 ij=floor(uv),tile=fract(uv);
 float gap=smoothstep(.01,.12,min(min(tile.x,tile.y),min(1.-tile.x,1.-tile.y)));
 float j=mod(ij.x,18.),k=mod(ij.y,16.);
 float seed=fract(3.73*j*j+.713*k*k+.184*k*j);
 float chase=fract((ij.y+floor(headTime*(2.+mod(j,3.)))+3.*j)/8.);
 float sweep=stillHead?0.:pulseAt(sat((1.-n.y)*.5));
 float pulse=exp(-sq((ij.x+.5+18.*spin/tau-2.3*sin(2.*t))*.98)
                 -sq((ij.y+.5-1.8*cos(3.*t))*.88));
 float hot=sat(.14+.35*seed+.25*chase+.85*pulse+.55*sweep+.45*flash());
 vec3 c=mix(vec3(.003,.028,.02),vec3(.015,.59,.18),hot*hot);
 int index=int(mod(floor(95.*seed)+floor(headTime*4.+j),12.));
 vec2 cell=(tile-.5)*1.21+.5;
 float code=glyph(cell,index)*step(max(abs(cell.x-.5),abs(cell.y-.5)),.5);
 c+=code*mix(vec3(.02,.32,.06),vec3(.64,1.,.74),hot*hot);
 c+=vec3(.38,.76,.49)*(pulse+reflection(ij,spin));
 float clear=smoothstep(.31,.63,length((face-vec2(u[2].x,u[2].z))*vec2(.76,1.37)));
 return mix(vec3(.002,.039,.026),c*(.29+.71*gap),.09+.91*clear);
}
void glints(vec2 q){
 float a=headTime*tau*.25;
 for(int i=0;i<3;i++){
   float j=float(i);
   vec2 p=q-vec2(.88*cos(a+j*2.1),.88*sin(a+j*2.1));
   float d=length(p);
   float f=pow(.5+.5*sin(2.*a+3.2*j),6.);
   float s=exp(-6.*d-30.*min(abs(p.x),abs(p.y)));
   shine(vec3(.56,1.,.66),f*(1.25*s+.53*exp(-12.*d))*smoothstep(.62,.84,length(q)));
 }
}

float rainBit(vec2 p,int code){
 if(any(lessThan(p,vec2(0)))||any(greaterThanEqual(p,vec2(3,5))))return 0.;
 // Three by five pixel forms of the Deck's digits and half-width kana.
 const int chars[20]=int[20](31599,11415,29671,29647,23497,31183,31215,29257,31727,31695,
                            5463,19543,10922,14791,11194,5295,9367,18799,29575,11087);
 return float((chars[code]>>(int(p.x)+3*int(p.y)))&1);
}
void codeRain(vec2 p,float depth){
 bool fore=depth==2.;
 float asleep=sleepMix;
 float t=rainTime();
 float down=sat((2.15-p.y)/4.6);
 vec3 wave=motion(down);
 float travel=walking*.58+u[19].y*.86-u[19].z*.37;
 float x=p.x+(.22+.28*depth)*(.5+down)*travel+wave.x*.53;
 x+=.054*sin(t*tau*.25+depth*2.)*depth;
 float y=-p.y+.24*wave.y;
 // A shallow parting at the temples, strongest in the middle plane.
 float bend=exp(-sq(p.y*1.15)-sq((abs(x)-.85)*2.4));
 x-=sign(x)*bend*(fore?.072:.15);
 float pitch=depth==0.?.274:fore?.56:.385;
 float cell=depth==0.?.265:fore?.472:.385;
 float column=floor(x/pitch)+.5;
 float seed=column+21.*depth;
 float lane=rainHash(seed+3.);
 if(depth==1.&&column<0.)lane=rainHash(seed+7.);
 float limit=depth==0.?2.28:fore?1.76:2.14;
 if(abs(column*pitch)>limit) return;
 if(fore&&abs(column)<1.)return;
 float keep=depth==0.?.25:fore?.08:.27;
 if(asleep<.5&&lane>keep+.38*rainDensity&&!(fore&&abs(column)==1.5))return;
 if(asleep>.5&&(depth!=1.||abs(column)!=3.5))return;
 float rows=y/cell+rainHash(seed-5.);
 float row=floor(rows);
 float period=depth==0.?21.:fore?14.:17.;
 float clock=rainClock(seed,depth,period);
 float age=mod(floor(clock)-row,period);
 float span=mix((.41+.215*rainDensity)*period,3.,asleep);
 if(age>=span)return;
 float tip=1.-step(.5,age);
 float tail=pow(1.-age/span,1.36);
 float extent=smoothstep(-2.43+.42*lane,-1.27+.28*lane,y)*(1.-smoothstep(1.32+lane*.45,2.49+.17*lane,y));
 float clear=1.;
 if(fore){
   vec2 eye=rot(p,-u[2].y)-u[2].xz;
   clear=smoothstep(.52,.78,length(eye*vec2(.93,1.05)))*smoothstep(.69,.90,length(p));
 }
 float strength=extent*tail*clear*(depth==0.?.58:fore?.93:.93)*(1.-.4*asleep);
 strength*=1.+.45*(wave.z-1.)+.25*flash();
 float id=rainHash(seed*2.4+row*1.7+mod(floor(t*2.+lane),16.)*.31);
 vec2 uv=vec2((x-column*pitch)/cell,y/cell+rainHash(seed-5.)-row-.5);
 vec2 g=uv*6.35+vec2(1.5,2.5);
 int code=int(id*20.);
 float a=.5*px()*6.35/cell;
 float mark=.25*(rainBit(g+vec2(a,a),code)+rainBit(g+vec2(-a,a),code)
               +rainBit(g+vec2(a,-a),code)+rainBit(g-vec2(a,a),code));
 float halo=exp(-12.*sq(uv.x)-3.*sq(uv.y));
 float hot=max(tip,.45*step(age,1.));
 vec3 mid=mix(vec3(0.,1.,.40),vec3(.0,.51,.19),white);
 vec3 ink=mix(mid,vec3(.87,1.,.94),hot);
 float smoke=.24+.64*tip+.26*step(age,1.);
 over(vec3(.0,.24,.085),strength*halo*smoke);
 if(white>.5)strength*=1.24;
 shine(vec3(.03,1.,.32),strength*halo*(.33+.63*tip)*(1.-white));
 over(ink,mark*strength*1.44);
}
