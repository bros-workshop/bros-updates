void sack(vec2 p){
 vec2 delta=p-u[17].xy;
 float r=u[17].z;
 float floorShadow=.47*exp(-sq(delta.x/7.)-sq(p.y/1.6)-u[17].y/32.);
 over(ink,floorShadow);
 float dist=length(delta);
 if(dist>r+6.)return;
 vec2 q=rot(delta/r,u[17].w);
 float z=sqrt(max(0.,1.-dot(q,q)));
 vec3 N=vec3(delta/r,z);
 float angle=atan(q.y,q.x);
 float patch=floor((angle+3.14159)*6./tau);
 vec3 c=mix(pink,cyan,mod(patch,2.));
 float seam=abs(sin(angle*3.))*length(q);
 c=mix(ink,c,smoothstep(.019,.12,seam));
 float cap=.43+.06*cos(6.*angle);
 c=mix(vec3(.09,.055,.31),c,smoothstep(cap-.04,cap+.04,length(q)));
 c*=.53+.57*max(0.,dot(N,normalize(vec3(-.48,.8,.75))));
 c+=.15*max(0.,sin(37.*q.x)*sin(36.*q.y));
 shine(vec3(.42,.16,1),.64*exp(-.68*abs(dist-r)));
 over(ink,1.-smoothstep(r+.45,r+.45+aa,dist));
 over(c,1.-smoothstep(r-.66,r-.66+aa,dist));
 shine(vec3(.63,.5,1),.95*exp(-1.65*abs(dist-r)));
}
