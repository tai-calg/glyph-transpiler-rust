/* Linux C consumer for the native source-to-result ABI. This example
   accepts existing source, sidecar, exact packet and its independently
   trusted SHA. It writes the validated result bytes to stdout. */
#include "glyph_native_direct_api.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct bytes { unsigned char* data; size_t size; };
static struct bytes read_bytes(const char* path, size_t limit) {
    struct bytes b={0};
    FILE* f=fopen(path,"rb");
    if(!f) return b;
    if(fseek(f,0,SEEK_END)) goto close;
    long n=ftell(f);
    if(n<=0 || (unsigned long)n>limit || fseek(f,0,SEEK_SET)) goto close;
    b.data=malloc((size_t)n);
    if(!b.data) goto close;
    if(fread(b.data,1,(size_t)n,f)!=(size_t)n || fgetc(f)!=EOF) {
        free(b.data);b.data=NULL;goto close;
    }
    b.size=(size_t)n;
close:
    fclose(f);return b;
}
int main(int argc,char** argv) {
    if(argc!=6 && argc!=7) {
        fprintf(stderr,"usage: %s source sidecar packet trusted-sha function [island]\n",argv[0]);return 2;
    }
    unsigned flags=GLYPH_DIRECT_BINARY_INPUT;
    if(argc==7) {
        if(strcmp(argv[6],"island"))return 2;
        flags|=GLYPH_DIRECT_PURE_ISLAND;
    }
    struct bytes src=read_bytes(argv[1],512*1024),spec=read_bytes(argv[2],64*1024*1024),
                 packet=read_bytes(argv[3],64*1024*1024+4096);
    glyph_native_direct_result* result=NULL;
    char err[1024];int rc=2;
    if(src.data&&spec.data&&packet.data&&glyph_native_direct_abi()==1) {
        rc=glyph_native_direct_run_v1((char*)src.data,src.size,(char*)spec.data,spec.size,
           argv[5],strlen(argv[5]),flags,packet.data,packet.size,argv[4],strlen(argv[4]),
           &result,err,sizeof(err));
        if(rc==2)fprintf(stderr,"%s\n",err);
        else {
            const uint8_t* data=NULL;size_t size=0;
            if(glyph_native_direct_get_v1(result,GLYPH_DIRECT_RESULT,&data,&size)
               ||fwrite(data,1,size,stdout)!=size || fflush(stdout))rc=2;
        }
    }
    glyph_native_direct_destroy_v1(result);
    free(src.data);free(spec.data);free(packet.data);return rc;
}
