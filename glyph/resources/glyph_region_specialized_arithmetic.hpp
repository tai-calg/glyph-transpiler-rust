// Exact integer post-state observation interval for a single moving coordinate.
using U=uint64_t;using W=__int128_t;
constexpr U NONE=~U(0);
struct Term { unsigned j,op;U v; };
bool cmp(unsigned op,U a,U b){
 switch(op){case 0:return a==b;case 1:return a!=b;case 2:return a<b;case 3:return a<=b;case 4:return a>b;case 5:return a>=b;default:return false;}
}
inline W floor_positive(W a,W d){if(d==1)return a;W q=a/d;W r=a%d;return q-(r<0);}
inline int count_interval(const U* x,size_t dim,unsigned j,unsigned neg,U stride,U n,unsigned mode,U qmode,const Term* term,size_t terms,U* count,U* first){
 if(!x||!count||!first||dim<1||dim>4||j>=dim||neg>1||!n||terms>16||(!term&&terms))return 1;
 *count=0;*first=NONE;if(qmode!=NONE&&qmode!=mode)return 0;
 W lo=1,hi=n,dd=stride;std::array<W,16> exclude{};size_t ne=0;
 for(size_t k=0;k<terms;k++){
  auto t=term[k];if(t.j>=dim||t.op>5)return 1;if(t.j!=j||!stride){if(!cmp(t.op,x[t.j],t.v))return 0;continue;}
  W z=x[j],v=t.v;if(neg){z=-z;v=-v;static constexpr unsigned flip[]={0,1,4,5,2,3};t.op=flip[t.op];}
  W a=v-z;
  switch(t.op){
   case 0:case 1:{
    W q=dd==1?a:a/dd,r=dd==1?0:a%dd;
    if(t.op==0){if(r)return 0;lo=std::max(lo,q);hi=std::min(hi,q);}
    else if(!r&&q>=lo&&q<=hi)exclude[ne++]=q;
    break;
   }
   case 2:hi=std::min(hi,floor_positive(a-1,dd));break;
   case 3:hi=std::min(hi,floor_positive(a,dd));break;
   case 4:lo=std::max(lo,floor_positive(a,dd)+1);break;
   case 5:lo=std::max(lo,-floor_positive(-a,dd));break;
  }
  if(lo>hi)return 0;
 }
 if(ne){
  std::sort(exclude.begin(),exclude.begin()+ne);
  size_t outside=0;W prev=0;bool seen=false;
  for(size_t k=0;k<ne;k++){W v=exclude[k];if(v<lo||v>hi||(seen&&v==prev))continue;seen=true;prev=v;++outside;}
  W cnt=hi-lo+1-W(outside);if(cnt<=0)return 0;
  W f=lo;for(size_t k=0;k<ne;k++){if(exclude[k]<f)continue;if(exclude[k]==f)++f;else break;}
  *count=U(cnt);*first=U(f);return 0;
 }
 *count=U(hi-lo+1);*first=U(lo);return 0;
}
