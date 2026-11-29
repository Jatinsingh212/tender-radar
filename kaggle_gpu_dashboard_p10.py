# Part 10 of 11: JS chart tail.
K_A = "var s='',k,v,y;for(k=0;k<=4;k++){v=lo+(hi-lo)*k/4;y=T+(1-k/4)*(H-T-B);"
K_B = "var lab=opt.log?Math.pow(10,v).toPrecision(2):v.toFixed(1);"
K_C = "s+='<line x1='+L+' x2='+(W-R)+' y1='+y+' y2='+y+' stroke=#232c3d />';"
K_D = "s+='<text x='+(L-6)+' y='+(y+4)+' fill=#8b96ab font-size=11 text-anchor=end>'+lab+'</text>'}"
K_E = "var step=Math.max(1,Math.ceil(n/6)),e;for(e=1;e<=n;e+=step){s+='<text x='+X(e)+' y='+(H-8)+' fill=#8b96ab font-size=11 text-anchor=middle>e'+e+'</text>'}"
K_F = "var pts2=[];for(k=0;k<pts.length;k++){pts2.push(X(pts[k][0])+','+Y(pts[k][1]))}"
K_G = "s+='<polyline fill=none stroke='+c+' stroke-width=2.5 points=\"'+pts2.join(' ')+'\"/>';"
K_H = "for(k=0;k<pts.length;k++){s+='<circle cx='+X(pts[k][0])+' cy='+Y(pts[k][1])+' r=3.5 fill='+c+'/>'}"
K_I = "svg.setAttribute('viewBox','0 0 '+W+' '+H);svg.innerHTML=s}"
END_P10 = True
