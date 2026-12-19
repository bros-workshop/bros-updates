// Shared head contract. x shifts along travel, y across travel, z controls light.
// Each orbit supplies a constant attachment distance so the whole hoop moves.
float pulseAt(float along){
 if(u[19].w<.5)return 0.;
 return exp(-sq((u[19].x-.38-1.06*along)/.158));
}
vec3 motion(float along){
 float t=u[19].x;
 float root=smoothstep(.03,.98,along);
 float speed=u[19].y, brake=u[19].z;
 vec3 m=vec3(root*(.48*speed-.41*brake),.20*brake*root,1.);
 if(u[19].w<.5)return m;
 float pulse=pulseAt(along);
 float ripple=pulse-.41*exp(-sq((t-.635-1.06*along)/.17));
 float gust=exp(-sq((t-2.67-.27*along)/.38))-.40*exp(-sq((t-3.27-.24*along)/.24));
 float flare=exp(-sq((t-4.70-.18*along)/.22))+.39*exp(-sq((t-5.05-.2*along)/.4));
 m.x+=.16*ripple*root+root*(1.05*gust+.38*flare);
 m.y+=(.15+.31*root)*ripple+root*(-.91*gust+.42*flare);
 m.z+=.93*pulse+.37*gust+.84*flare;
 return m;
}
vec2 stream(vec2 q){
 float a=sat((.18-q.x)/3.15);
 if(u[19].w>.5&&u[19].x<2.)a=sat((length(q)-.91)/2.27);
 vec3 m=motion(a);
 // Compress the far end gently to stay inside the live transparent tile.
 float room=1.-.70*smoothstep(2.54,4.,-q.x);
 return q+vec2(m.x*room,-m.y);
}
