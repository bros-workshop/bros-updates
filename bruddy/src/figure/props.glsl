void board(vec2 p){
 float lift=u[21].y, tilt=u[21].x;
 vec2 pivot=vec2(26.*lift,8.7+28.*lift+26.*sin(tilt)*(1.-lift));
 p=rot(p-pivot,-tilt)+vec2(0,8.7);
 p.x/=max(.01,1.-u[17].y);
 if(p.x< -77.||p.x>45.||p.y>18.||p.y< -4.)return;
 float x=abs(p.x);
 over(vec3(.06,.015,.15),.58*exp(-sq(p.x/28.)-sq(p.y/2.)));
 for(int j=0;j<2;j++){
   float dx=(j==0?-26.:26.)-p.x;
   float along=sat(dx/43.);
   float w=u[19].y*smoothstep(0.,5.,dx)*sq(1.-along);
   float height=p.y-2.2-1.65*float(j)-.52*sin(.21*dx-5.*time);
   vec3 trail=rainbow(4.*along+3.*float(j)+time*3.);
   shine(trail,w*(.7*exp(-sq(height/.86))+.43*exp(-sq(height/2.4))));
 }
 vec2 wheel=vec2(x-26.,p.y-3.85);
 float r=length(wheel);
 vec3 neon=p.x<0.?pink:cyan;
 over(ink,1.-smoothstep(4.,4.+aa,r));
 over(neon,1.-smoothstep(2.95,3.25+aa,r));
 over(vec3(.07,.04,.18),1.-smoothstep(1.75,2.1+aa,r));
 float spoke=abs(rot(wheel,sign(p.x)*u[17].x/3.85).x);
 over(vec3(.9,.91,1),sat(1.1-spoke)*sat(2.-r));
 shine(neon,.44*exp(-1.3*abs(r-3.)));
 float bend=3.3*sq(max(0.,x-27.)/11.);
 float deck=length(vec2(max(x-38.,0.),p.y-8.7-bend));
 over(ink,1.-smoothstep(1.94,1.94+aa,deck));
 vec3 stripe=mix(pink,cyan,smoothstep(-30.,30.,p.x));
 over(stripe,1.-smoothstep(.97,1.36+aa,deck));
 shine(stripe,.55*exp(-.78*deck));
 over(vec3(1),.86*(1.-smoothstep(.12,.37+aa,abs(p.y-9.32-bend)))*sat(39.-x));
}

// The deck, nose and trucks share a tilted frame. Projecting a flat stripe
// would make it vanish exactly when the nose points at the viewer.
void kickboard(vec2 p){
 float show=u[21].w;
 if(show<.01||abs(p.x)>49.||p.y>46.||p.y< -3.)return;
 float pitch=u[21].z, c=cos(pitch), s=sin(pitch);
 vec3 axis=vec3(u[21].x,0.,u[21].y);
 mat3 frame=mat3(axis*c+vec3(0,s,0),vec3(0,c,0)-axis*s,vec3(-axis.z,0,axis.x));
 vec2 centerDeck=vec2(-14.*(1.-show),8.6+26.*s+19.*(1.-show));
 float z=44., best=80.;
 vec3 q;
 float deck=100., wheel=100.;
 for(int i=0;i<34;i++){
    q=vec3(p-centerDeck,z)*frame/show;
    vec3 d=abs(q)-vec3(35.,.62,7.);
    d.y=abs(q.y-2.*sq(max(0.,abs(q.x)-27.)/11.))-.62;
    deck=length(max(d,vec3(0)))+min(max(max(d.x,d.y),d.z),0.)-1.36;
    vec2 axle=vec2(abs(q.x)-26.,q.y+4.7);
    wheel=max(length(axle)-3.8,abs(abs(q.z)-5.)-2.25);
    float stepDepth=min(deck,wheel)*show;
    best=min(best,stepDepth);
    if(stepDepth<.09||z< -43.)break;
    z-=max(.12,.84*stepDepth);
 }
 if(best>1.7)return;
 vec3 stripe=mix(pink,cyan,smoothstep(-28.,28.,q.x));
 vec3 col=mix(stripe,ink,.65*smoothstep(.6,1.9,q.y));
 if(wheel<deck){
    vec2 w=vec2(abs(q.x)-26.,q.y+4.7);
    col=mix(ink,stripe,smoothstep(1.9,2.7,length(w)));
    col+=vec3(.8)*sat(1.-abs(rot(w,u[17].x/3.8).x))*sat(2.-length(w));
 }
 over(ink,1.-smoothstep(.65,.65+aa,best));
 over(col,1.-smoothstep(.09,.09+aa,best));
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
