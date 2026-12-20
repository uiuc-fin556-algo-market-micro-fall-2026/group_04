// CME schema 1 version 13, acting block length includes fixed fields only.
 unsigned char*b=m+10,*e=m+u(m),*g=b+u(m+2);
 if((t==54||t==55||t==56)&&u(m+2)>=140&&g<=e){
 printf("D %d %d %u %.20s %.6s %.6s %ld %ld",port,t,i(b+55),b+35,b+23,b+29,l(b+(t==54?99:t==55?127:102)),l(b+80));
 for(int k=0;k<5&&g+3<=e;k++){
 int w=u(g),n=g[2];g+=3;
 for(;n--&&g+w<=e;g+=w){
 if(!k&&w>=9)printf(" E%d=%ld",*g,l(g+1));
 if(k==4&&w>=4)printf(" L%u",i(g));}}
 puts("");}
 if(t==49&&g+3<=e&&u(g)>=25)
 for(unsigned char*r=g+3;r+25<=e&&r<g+3+g[2]*u(g);r+=u(g))
 printf("%c %d %u %u %ld %d %d %d\n",r[24],port,i(r+12),u(r+20),l(r),(int)i(r+8),r[22],r[23]);
 if((port==14340||port==14360||port==14382)&&(t==48||t==51||t==37)&&g+3<=e&&u(g)>=(t==51?19:16))
 for(unsigned char*r=g+3;r+u(g)<=e&&r<g+3+g[2]*u(g);r+=u(g)){
 if(t==51&&r[18]=='4')printf("O %u %ld\n",i(r+8),l(r));
 if(t==48)printf("T %u %ld\n",i(r+12),l(r));
 if(t==37)printf("V %u %u\n",i(r+4),i(r));
 }
