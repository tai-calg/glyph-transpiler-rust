/* Typed numeric producer for the finite/affine fixture in
   tests/test_verified_native_numeric_packet.py (two shared finite roots,
   two 63-bit affine states). The application constructs native arrays,
   not JSON event strings or previously generated packets.
   Compile with -O3 and link the pinned built Glyph library. */
#define _POSIX_C_SOURCE 200809L
#include "glyph_native_direct_api.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now_ms(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) return 0;
    return 1000.0*t.tv_sec+1e-6*t.tv_nsec;
}
static char *read_small(const char *path,size_t *n) {
    FILE *f=fopen(path,"rb");char *b=NULL;long z;
    if(!f)return NULL;
    if(fseek(f,0,SEEK_END)||((z=ftell(f))<=0)||z>16*1024*1024||fseek(f,0,SEEK_SET))goto done;
    b=malloc((size_t)z);if(!b)goto done;
    if(fread(b,1,(size_t)z,f)!=(size_t)z||fgetc(f)!=EOF){free(b);b=NULL;goto done;}
    *n=(size_t)z;
done:fclose(f);return b;
}
static int save(const char *path,const uint8_t *b,size_t n){
    FILE *f=fopen(path,"wb");if(!f)return 0;
    int ok=fwrite(b,1,n,f)==n;return fclose(f)==0&&ok;
}
static int digest(const uint8_t *b,size_t n,char out[65]){
    const char marker[]="\"packet_sha256\":\"";size_t k=sizeof(marker)-1;
    for(size_t i=0;i+k+65<=n;i++)if(!memcmp(b+i,marker,k)){
        for(size_t j=0;j<64;j++){uint8_t c=b[i+k+j];if(!((c>='0'&&c<='9')||(c>='a'&&c<='f')))return 0;out[j]=(char)c;}
        out[64]=0;return b[i+k+64]=='"';
    }return 0;
}
int main(int argc,char **argv){
    if(argc!=6){fprintf(stderr,"usage: %s source contract sidecar packet-out result-out\n",argv[0]);return 2;}
    size_t sn=0,cn=0,mn=0;char *source=read_small(argv[1],&sn),*contract=read_small(argv[2],&cn),*meta=read_small(argv[3],&mn);
    glyph_native_direct_prepared *prepared=NULL;glyph_native_direct_result *packed=NULL,*result=NULL;
    uint64_t *times=NULL;uint8_t *snap=NULL;int exit_code=2;char error[1024]={0};
    if(!source||!contract||!meta||glyph_native_direct_abi()!=1)goto cleanup;
    double start=now_ms();
    if(glyph_native_direct_prepare_v1(source,sn,contract,cn,"step",4,0,&prepared,error,sizeof(error)))goto cleanup;
    double prepare=now_ms()-start;
    const size_t e=100000;start=now_ms();
    times=malloc(e*sizeof(*times));snap=malloc((e+1)*3);if(!times||!snap)goto cleanup;
    snap[0]=snap[1]=0;snap[2]=8;
    for(size_t i=0;i<e;i++){
        unsigned reset=i%17==0,hold=(i*3&4)!=0,inject=i%3==0,mix=i%7<3;
        times[i]=10*i;snap[3*(i+1)]=snap[3*(i+1)+1]=(uint8_t)(2*reset+hold);
        snap[3*(i+1)+2]=(uint8_t)(hold+2*reset+4*inject+8*mix);
    }
    double fill=now_ms()-start;uint8_t roots[2]={1,2};
    uint64_t words[2]={UINT64_C(0x123456789abcdef),UINT64_C(0x345678abcdef)};
    glyph_native_numeric_scenario_v1 item={.ticks=1000000,.root_states=roots,.root_count=2,.state_words=words,
      .word_count=2,.snapshots=snap,.snapshot_bytes=(e+1)*3,.times=times,.event_count=e};
    printf("{\"prepare_ms\":%.6f,\"fill_ms\":%.6f,\"samples\":[",prepare,fill);
    for(unsigned i=0;i<31;i++){
        const uint8_t *packet=NULL,*report=NULL,*data=NULL;size_t pn=0,rn=0,dn=0;char pin[65];
        words[0]=UINT64_C(0x123456789abcdef)^i;
        start=now_ms();
        if(glyph_native_direct_pack_numeric_v1(prepared,&item,1,&packed,error,sizeof(error)))goto cleanup;
        double pack=now_ms()-start;
        if(glyph_native_direct_get_v1(packed,GLYPH_DIRECT_PACKET,&packet,&pn)||
           glyph_native_direct_get_v1(packed,GLYPH_DIRECT_REPORT,&report,&rn)||!digest(report,rn,pin))goto cleanup;
        start=now_ms();
        int status=glyph_native_direct_run_prepared_compact_v1(prepared,meta,mn,packet,pn,pin,64,&result,error,sizeof(error));
        double run=now_ms()-start;
        if(status!=0||glyph_native_direct_get_v1(result,GLYPH_DIRECT_RESULT,&data,&dn))goto cleanup;
        if(i==30&&(!save(argv[4],packet,pn)||!save(argv[5],data,dn)))goto cleanup;
        printf("%s[%.6f,%.6f]",i?",":"",pack,run);
        glyph_native_direct_destroy_v1(result);result=NULL;
        glyph_native_direct_destroy_v1(packed);packed=NULL;
    }
    printf("]}\n");exit_code=0;
cleanup:
    if(exit_code)fprintf(stderr,"numeric producer failed: %s\n",error);
    glyph_native_direct_destroy_v1(result);glyph_native_direct_destroy_v1(packed);
    glyph_native_direct_prepared_destroy_v1(prepared);free(times);free(snap);free(source);free(contract);free(meta);
    return exit_code;
}
