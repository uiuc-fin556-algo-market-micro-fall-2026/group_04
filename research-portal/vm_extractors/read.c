#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <arpa/inet.h>
#define GET(t,n) static t n(unsigned char*p){t v;memcpy(&v,p,sizeof v);return v;}
GET(uint16_t,u)
GET(uint32_t,i)
GET(int64_t,l)
static unsigned counts[65536][100],addr[65536];
#include "stream.h"
int main(int argc,char**argv){
stream=ZSTD_createDStream();ZSTD_initDStream(stream);
 unsigned char buf[262144],h[24];
 if(take(h,24)!=24||u(h+2)!=0xa1b2)return 1;
 unsigned start=0;
 while(take(h,16)==16){
 unsigned len=i(h+8);
 if(len>sizeof buf||take(buf,len)!=len)return 2;
 if(!start)start=i(h);
 if(argc>1&&i(h)-start>=(unsigned)atoi(argv[1]))break;
 if(len<64)continue;
 unsigned char*ip=buf+14;
 if(u(ip-2)==0x81)ip+=4;
 if(len<64||ip[9]!=17||*ip!=69)continue;
 int port=ntohs(u(ip+22));
 addr[port]=i(ip+16);
 unsigned char*end=ip+20+ntohs(u(ip+24));
 if(end>buf+len)continue;
 for(unsigned char*m=ip+40;m+10<=end&&u(m)>=10&&m+u(m)<=end;m+=u(m)){
 int t=u(m+4);
 if(t<100)counts[port][t]++;
 if(u(m+2)>u(m)-10)continue;
#include "decode.h"
 }
 }
 for(int p=0;p<65536;p++)if(addr[p]){
 printf("%s:%d",inet_ntoa((struct in_addr){addr[p]}),p);
 for(int j=0;j<100;j++)if(counts[p][j])printf(" %d=%u",j,counts[p][j]);
 puts("");}
}
