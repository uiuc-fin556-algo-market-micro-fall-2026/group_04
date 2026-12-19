// Stream a single compressed classic pcap, retaining only the current buffers.
#include <zstd.h>
static ZSTD_DStream *stream;
static unsigned char input[1<<20],output[1<<20];
static ZSTD_inBuffer in={input,0,0};
static size_t pos,used,more;
static size_t take(unsigned char *p,size_t n){
 size_t left=n;
 while(left){
 if(pos==used){
 if(in.pos==in.size){
 in.pos=0; in.size=fread(input,1,sizeof input,stdin);
 if(!in.size){if(more||left<n)exit(3);return 0;}
 }
 ZSTD_outBuffer out={output,sizeof output,0};
 more=ZSTD_decompressStream(stream,&out,&in);
 if(ZSTD_isError(more))exit(4);
 used=out.pos;pos=0;
 }
 size_t k=used-pos<left?used-pos:left;
 memcpy(p,output+pos,k);pos+=k;p+=k;left-=k;
 }
 return n;
}
