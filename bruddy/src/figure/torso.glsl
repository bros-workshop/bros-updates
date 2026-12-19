// Sculpt in the moving shoulder frame. Neither the sternum nor the belly
// has a subtracted furrow. The two raised planes meet over a convex base.
float skaterTorso(vec3 p,vec3 hip,vec3 shoulder,float base){
 vec3 spine=shoulder-hip;
 float h=sat(dot(p-hip,spine)/max(.01,dot(spine,spine)));
 vec3 local=p-mix(hip,shoulder,h);
 vec3 side=normalize(u[14].xyz-u[9].xyz);
 side=normalize(vec3(max(.72,side.x),0,clamp(side.z,-.58,.58)));
 float x=sqrt(sq(dot(local,side))+2.15);
 float z=dot(local,vec3(-side.z,0,side.x));
 float y=h*20.;
 float waist=3.58*exp(-sq((y-7.1)/5.25))*smoothstep(-3.,4.,p.y-hip.y);
 float chest=2.24*exp(-sq((y-16.8)/4.1));
 float collar=.54*exp(-sq((y-17.4-.21*x)/1.65)-sq((x-4.2)/4.7));
 float pec=1.02*exp(-sq((x-3.42)/4.29)-sq((y-14.25)/2.96));
 float core=.73*exp(-sq((x-2.55)/3.13)-sq((y-8.62)/2.43));
 float low=p.y-hip.y;
 float iliac=.72*smoothstep(3.35,6.25,x)*exp(-sq((x-6.15)/2.8)-sq((low-3.68-.48*(x-5.55))/1.72));
 float lowerPlane=1.09*smoothstep(1.,6.,z)*(1.-smoothstep(-1.,6.5,low));
 if(view.w>.5){
   waist=3.76*exp(-sq((y-7.1)/5.25))*smoothstep(-3.,4.,p.y-hip.y);
   iliac=1.57*exp(-sq((x-5.5)/3.1)-sq((y-2.42-.82*(x-4.7))/1.49));
   lowerPlane=0.;
 }
 float hips=.70*exp(-sq((y-2.25)/2.19))*smoothstep(3.,7.5,x);
 float plane=smoothstep(.85,5.58,z)*(collar+pec+core+iliac);
 return base+(waist+lowerPlane-chest-plane-hips);
}
