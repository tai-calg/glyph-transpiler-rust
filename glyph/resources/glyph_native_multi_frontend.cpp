// Opt-in native pure standalone multi compiler. Restricted syntax, exact
// finite enumeration + symbolic affine evaluation; no source cache or
// machine-code proof claim. Existing runtime and template ABI unchanged.
#include <algorithm>
#include <array>
#include <bit>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#include <optional>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <unordered_map>
#include <signal.h>
#include <poll.h>
#include <vector>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include <openssl/sha.h>
using U=uint64_t;using S=std::string;using B=std::vector<unsigned char>;using Words=std::vector<U>;
namespace fs=std::filesystem;
[[noreturn]] void fail(const S& s){throw std::runtime_error(s);}
void need(bool v,const S& s){if(!v)fail(s);}
// Static diagnostics are materialized only on the failing branch.
void need(bool v,const char* s){if(!v)fail(s);}
bool letter(char c){return (c>='a'&&c<='z')||(c>='A'&&c<='Z')||c=='_';}
bool digit(char c){return c>='0'&&c<='9';}
S trim(std::string_view s){while(!s.empty()&&s.front()==' ')s.remove_prefix(1);while(!s.empty()&&s.back()==' ')s.remove_suffix(1);return S(s);}
bool ident(const S& s){return !s.empty()&&letter(s[0])&&std::all_of(s.begin()+1,s.end(),[](char c){return letter(c)||digit(c);});}
void name_ok(const S& s){if(!ident(s)||s=="true"||s=="false"||s=="_"||s.find("__glyph_")!=S::npos)fail("invalid/reserved identifier: "+s);}
S read_file(const fs::path& p,size_t max){
 std::ifstream f(p,std::ios::binary|std::ios::ate);need(bool(f),"cannot read file");auto n=f.tellg();need(n>=0&&U(n)<=max,"file budget");S r(size_t(n),'\0');f.seekg(0);need(bool(f.read(r.data(),n)),"short read");need(f.peek()==EOF,"file grew");return r;
}
void write_file(const fs::path& p,const B& data,bool exec=false){
 int fd=open(p.c_str(),O_CREAT|O_EXCL|O_WRONLY,exec?0700:0600);need(fd>=0,"output unavailable");
 size_t i=0;while(i<data.size()){ssize_t n=write(fd,data.data()+i,data.size()-i);if(n<0&&errno==EINTR)continue;if(n<=0){close(fd);fail("output write");}i+=size_t(n);}
 need(close(fd)==0,"output close");
}
B bytes(const S& s){return B(s.begin(),s.end());}
void put(B& b,U v,unsigned n=8){for(unsigned i=0;i<n;++i)b.push_back((v>>(8*i))&255);}
void add(B& b,const S& s){b.insert(b.end(),s.begin(),s.end());}
template<size_t N>void add(B& b,const std::array<unsigned char,N>& a){b.insert(b.end(),a.begin(),a.end());}
using Digest=std::array<unsigned char,32>;
Digest sha(const B& b){Digest d{};SHA256_CTX c;need(SHA256_Init(&c)==1&&SHA256_Update(&c,b.data(),b.size())==1&&SHA256_Final(d.data(),&c)==1,"SHA256");return d;}
// Exact byte stream of the existing little-endian plan identity. The
// source-checked API does not need the materialized plan, only its digest.
Digest sha_words(const B& prefix,const Words& words,const Words* desc=nullptr,bool portable=false){
 Digest d{};SHA256_CTX c;need(SHA256_Init(&c)==1&&SHA256_Update(&c,prefix.data(),prefix.size())==1,"SHA256");
 auto feed=[&](const Words& w){
  if(w.empty())return;
  if constexpr(std::endian::native==std::endian::little){
   if(!portable){need(SHA256_Update(&c,w.data(),w.size()*sizeof(U))==1,"SHA256");return;}
  }
  // Explicit portable little-endian encoding, bounded scratch.
  std::array<unsigned char,4096> buf{};size_t used=0;
  for(U x:w){for(unsigned j=0;j<8;++j)buf[used++]=(x>>(8*j))&255;if(used==buf.size()){need(SHA256_Update(&c,buf.data(),used)==1,"SHA256");used=0;}}
  if(used)need(SHA256_Update(&c,buf.data(),used)==1,"SHA256");
 };
 feed(words);if(desc)feed(*desc);need(SHA256_Final(d.data(),&c)==1,"SHA256");return d;
}
// Same protocol byte order, one contiguous append on little-endian
// targets. The explicit portable route uses the original encoder.
void append_words(B& out,const Words& words,bool portable=false){
 if(words.empty())return;
 if constexpr(std::endian::native==std::endian::little){
  if(!portable){auto p=reinterpret_cast<const unsigned char*>(words.data());out.insert(out.end(),p,p+words.size()*sizeof(U));return;}
 }
 for(U w:words)put(out,w);
}
S hex(const Digest& d){static const char* x="0123456789abcdef";S r;for(auto b:d){r+=x[b>>4];r+=x[b&15];}return r;}

// Bounded JSON subset, no duplicate keys, coercion, float, escaped strings
// or Unicode. Unsupported input is rejected, not guessed.
struct J{
 enum Kind{Obj,Arr,Str,Num,Bool,Null} kind=Null;
 std::map<S,J> obj;std::vector<J> arr;S str;U num=0;bool flag=false;
 const J& at(const S& k) const{auto it=obj.find(k);if(kind!=Obj||it==obj.end())fail("missing JSON field: "+k);return it->second;}
 void fields(std::initializer_list<S> kk)const{need(kind==Obj&&obj.size()==kk.size(),"JSON object fields");for(auto& k:kk)if(!obj.count(k))fail("missing JSON field: "+k);}
 void keys(const std::set<S>& kk)const{need(kind==Obj&&obj.size()==kk.size(),"JSON object field count");for(auto& k:kk)if(!obj.count(k))fail("unknown/missing JSON field: "+k);}
 const S& text()const{need(kind==Str,"JSON string required");return str;}
 U number()const{need(kind==Num,"JSON unsigned integer required");return num;}
 bool boolean()const{need(kind==Bool,"JSON Boolean required");return flag;}
 const std::vector<J>& array()const{need(kind==Arr,"JSON array required");return arr;}
};
// Synchronous compact-product projection. Borrowed patches refer only to
// the original parser's immutable event objects and cannot outlive its run.
struct FlatPatchEvent { U tick; S route; J patch; const J* borrowed=nullptr;
 const J& value() const {return borrowed?*borrowed:patch;}
};
struct FlatScenarioEvents { U count=0; std::vector<FlatPatchEvent> patches; };
struct JP{
 const S& s;size_t i=0,nodes=0;
 void ws(){while(i<s.size()&&(s[i]==' '||s[i]=='\t'||s[i]=='\r'||s[i]=='\n'))++i;}
 bool take(char c){ws();if(i<s.size()&&s[i]==c){++i;return true;}return false;}
 void expect(char c){need(take(c),"JSON delimiter");}
 S string(){expect('"');S r;while(i<s.size()&&s[i]!='"'){unsigned char c=s[i++];need(c>=32&&c<127&&c!='\\',"unsupported JSON string escaping/encoding");r+=char(c);need(r.size()<=4096,"JSON string budget");}need(i<s.size(),"JSON unterminated string");++i;return r;}
 J val(unsigned depth=0){
  need(depth<=32&&++nodes<=1500000,"JSON depth/node budget");ws();need(i<s.size(),"JSON empty value");J v;
  if(s[i]=='{'){++i;v.kind=J::Obj;if(take('}'))return v;do{S k=string();expect(':');J x=val(depth+1);need(v.obj.emplace(k,std::move(x)).second,"duplicate JSON key");}while(take(','));expect('}');return v;}
  if(s[i]=='['){++i;v.kind=J::Arr;if(take(']'))return v;do{v.arr.push_back(val(depth+1));}while(take(','));expect(']');return v;}
  if(s[i]=='"'){v.kind=J::Str;v.str=string();return v;}
  if(s.compare(i,4,"true")==0){i+=4;v.kind=J::Bool;v.flag=true;return v;}
  if(s.compare(i,5,"false")==0){i+=5;v.kind=J::Bool;return v;}
  if(s.compare(i,4,"null")==0){i+=4;return v;}
  if(digit(s[i])){size_t a=i++;while(i<s.size()&&digit(s[i]))++i;need(i-a==1||s[a]!='0',"JSON leading zero");auto r=std::from_chars(s.data()+a,s.data()+i,v.num);need(r.ec==std::errc()&&r.ptr==s.data()+i,"JSON integer overflow");v.kind=J::Num;return v;}
  fail("unsupported JSON value");
 }
 J parse(){J v=val();ws();need(i==s.size(),"JSON trailing data");return v;}
};
S jq(const S& s){S r="\"";for(char c:s){if(c=='"'||c=='\\')r+='\\';if(c=='\n'){r+="\\n";continue;}if((unsigned char)c<32)fail("JSON report string control");r+=c;}return r+"\"";}
S canonical(const J& v){
 if(v.kind==J::Str)return jq(v.str);if(v.kind==J::Num)return std::to_string(v.num);if(v.kind==J::Bool)return v.flag?"true":"false";if(v.kind==J::Null)return "null";
 S r=v.kind==J::Obj?"{":"[";bool first=true;
 if(v.kind==J::Obj)for(auto& [k,x]:v.obj){if(!first)r+=",";first=false;r+=jq(k)+":"+canonical(x);}
 else for(auto& x:v.arr){if(!first)r+=",";first=false;r+=canonical(x);}
 return r+(v.kind==J::Obj?"}":"]");
}

// Exact admitted scalar Boolean expression precedence as Glyph.
// Source contains only canonical line language, no other frontend features.
struct E {enum Kind{Name,Field,Call,Not,And,Or,Eq,Ne,Number,Add,Sub,Lt,Le,Gt,Ge} kind=Name;S text;std::vector<E> args;};
struct SP{
 std::vector<S> t;size_t i=0;unsigned depth=0;
 bool numeric=false;
 explicit SP(const S& s,bool wide=false):numeric(wide){
  for(size_t j=0;j<s.size();){char c=s[j];if(c==' '){++j;continue;}
   if(letter(c)){size_t a=j++;while(j<s.size()&&(letter(s[j])||digit(s[j])))++j;t.push_back(s.substr(a,j-a));}
   else if(numeric&&digit(c)){size_t a=j++;while(j<s.size()&&digit(s[j]))++j;need(j-a==1||s[a]!='0',"source leading zero");t.push_back(s.substr(a,j-a));}
   else if(numeric&&j+1<s.size()&&(s.substr(j,2)=="<="||s.substr(j,2)==">=")){t.push_back(s.substr(j,2));j+=2;}
   else if(j+1<s.size()&&(s.substr(j,2)=="=="||s.substr(j,2)=="!="||s.substr(j,2)==">>"||s.substr(j,2)=="=>")){t.push_back(s.substr(j,2));j+=2;}
   else if(std::string_view("()+*:>,.=!|&").find(c)!=std::string_view::npos||(numeric&&(c=='<'||c=='-'))){t.push_back(S(1,c));++j;}
   else fail("unsupported source token");
   need(t.size()<=2048,"source line token budget");
  }
 }
 const S& peek()const{static const S empty;return i<t.size()?t[i]:empty;}
 bool take(const S& s){if(i<t.size()&&t[i]==s){++i;return true;}return false;}
 void expect(const S& s){if(!take(s))fail("source expected "+s);}
 S named(){S x=peek();name_ok(x);++i;return x;}
 S type(){S x=named();return x=="B"?"bool":x;}
 bool end()const{return i==t.size();}void finish()const{need(end(),"source trailing token");}
 unsigned prec(const S& x)const{if(x=="|")return 10;if(x=="&")return 20;if(x=="=="||x=="!="||(numeric&&(x=="<"||x==">"||x=="<="||x==">=")))return 30;if(numeric&&(x=="+"||x=="-"))return 40;return 0;}
 E expr(unsigned min=1){
  need(++depth<=96,"source expression depth");E e;
  if(take("!"))e={E::Not,"",{expr(60)}};
  else if(take("(")){e=expr();expect(")");}
  else{S n=peek();need(ident(n)||(numeric&&!n.empty()&&digit(n[0])),"source expression");++i;e={ident(n)?E::Name:E::Number,n,{}};}
  while(true){
   if(take(".")){S f=named();e={E::Field,f,{std::move(e)}};}
   else if(take("(")){need(e.kind==E::Name,"named call only");std::vector<E> args;if(!take(")")){do{args.push_back(expr());need(args.size()<=128,"source call arity");}while(take(","));expect(")");}e={E::Call,e.text,std::move(args)};}
   else break;
  }
  for(unsigned p;(p=prec(peek()))>=min;){S op=peek();++i;E right=expr(p+1);E::Kind k=op=="|"?E::Or:op=="&"?E::And:op=="=="?E::Eq:op=="!="?E::Ne:op=="<"?E::Lt:op=="<="?E::Le:op==">"?E::Gt:op==">="?E::Ge:op=="+"?E::Add:E::Sub;e={k,"",{std::move(e),std::move(right)}};}
  --depth;return e;
 }
};
using Fields=std::vector<std::pair<S,S>>;
Fields parse_fields(SP& p,bool allow_empty=false){Fields f;std::set<S> names;p.expect("(");if(!p.take(")")){do{S n=p.named();p.expect(":");S ty=p.type();need(names.insert(n).second,"duplicate source field");f.emplace_back(n,ty);need(f.size()<=128,"source field budget");}while(p.take(","));p.expect(")");}need(allow_empty||!f.empty(),"source empty product/params");return f;}
struct Ty{bool sum=false;std::vector<S> variants;Fields fields;};
struct Branch{std::optional<E> guard;E value;};struct Fn{Fields params;S result;std::vector<Branch> branches;};
unsigned field_index(const Fields& f,const S& name){for(unsigned i=0;i<f.size();++i)if(f[i].first==name)return i;fail("unknown field: "+name);}
std::set<S> field_names(const Fields& f){std::set<S> r;for(auto& [n,t]:f)r.insert(n);return r;}
bool unsigned_type(const S& s){return s=="u8"||s=="u16"||s=="u32"||s=="u64";}
struct Model{
 std::map<S,Ty> types;std::map<S,Fn> functions;std::map<S,std::pair<S,unsigned>> variants;std::set<S> globals;
 void global(const S& s){name_ok(s);static const std::set<S> reserved={"bool","B","min","max","finite","Ok","Err","Some","None","R","O","Fn","u8","u16","u32","u64","i8","i16","i32","i64","f32","f64","usize","isize","String","str"};if(reserved.count(s)||!globals.insert(s).second)fail("duplicate/reserved global: "+s);}
 const Ty& ty(const S& s)const{auto it=types.find(s);if(it==types.end())fail("unknown product/enum type: "+s);return it->second;}
 const Fields& product(const S& s)const{auto& t=ty(s);need(!t.sum,"product required");return t.fields;}
 bool scalar(const S& t)const{return t=="bool"||(types.count(t)&&ty(t).sum);}
 unsigned domain(const S& t)const{return t=="bool"?2:unsigned(ty(t).variants.size());}
 const Fn& fn(const S& s)const{auto it=functions.find(s);if(it==functions.end())fail("unknown source function: "+s);return it->second;}
 void parse(const S& raw,bool numeric=false,bool allow_empty_product=false){
  need(!raw.empty()&&raw.size()<=512*1024,"source size");for(unsigned char c:raw)need(c=='\n'||(c>=32&&c<127),"source ASCII LF only");
  std::istringstream in(raw);S line,current;bool guard_open=false;unsigned lines=0;
  while(std::getline(in,line)){
   need(++lines<=8192&&line.size()<=16384,"source line budget");if(trim(line).empty())continue;
   bool ind=line[0]==' ';SP p(trim(line),numeric);
   if(ind){need(guard_open&&!current.empty(),"unexpected indented source");auto& f=functions.at(current);need(f.branches.empty()||f.branches.back().guard.has_value(),"branch after fallback");std::optional<E> g;
    if(!p.take("_"))g=p.expr();need(p.take(">>")||p.take("=>"),"guard delimiter");E v=p.expr();p.finish();f.branches.push_back({std::move(g),std::move(v)});need(f.branches.size()<=128,"branch budget");continue;}
   if(guard_open){auto& f=functions.at(current);need(!f.branches.empty()&&!f.branches.back().guard,"missing final fallback");}
   guard_open=false;current="";
   if(p.take("+")){S n=p.named();global(n);p.expect("=");Ty t;t.sum=true;do{S v=p.named();global(v);variants.emplace(v,std::make_pair(n,unsigned(t.variants.size())));t.variants.push_back(v);need(t.variants.size()<=256,"enum budget");}while(p.take("|"));p.finish();types.emplace(n,std::move(t));}
   else if(p.take("*")){S n=p.named();global(n);Ty t;t.fields=parse_fields(p,allow_empty_product);p.finish();types.emplace(n,std::move(t));}
   else if(p.take(">")){S n=p.named();global(n);Fn f;f.params=parse_fields(p);p.expect(":");f.result=p.type();if(p.take("="))f.branches.push_back({{},p.expr()});else{guard_open=true;current=n;}p.finish();functions.emplace(n,std::move(f));}
   else fail("unsupported source declaration");
   need(globals.size()<=2048&&functions.size()<=64,"source declarations budget");
  }
  if(guard_open){auto& f=functions.at(current);need(!f.branches.empty()&&!f.branches.back().guard,"missing final fallback");}
  need(!functions.empty(),"no functions");
  for(auto& [k,t]:types)if(!t.sum)for(auto& [n,v]:t.fields)need(v=="bool"||types.count(v)||(numeric&&unsigned_type(v)),"unknown field type");
  std::set<S> active,done;auto visit=[&](auto&& self,const S& n,unsigned depth)->void{need(depth<=96,"type nesting budget");if(done.count(n))return;need(active.insert(n).second,"recursive product");auto& t=ty(n);if(!t.sum)for(auto& [k,v]:t.fields)if(!scalar(v)&&!(numeric&&unsigned_type(v)))self(self,v,depth+1);active.erase(n);done.insert(n);};for(auto& [n,t]:types)visit(visit,n,0);
 }
 S infer(const E& e,const std::map<S,S>& locals,bool allow_calls)const{
  switch(e.kind){
   case E::Name:if(e.text=="true"||e.text=="false")return "bool";if(locals.count(e.text))return locals.at(e.text);if(variants.count(e.text))return variants.at(e.text).first;fail("unbound source name");
   case E::Field:{auto& f=product(infer(e.args[0],locals,allow_calls));return f[field_index(f,e.text)].second;}
   case E::Call:{Fields f;S result;if(types.count(e.text)&&!ty(e.text).sum){f=product(e.text);result=e.text;}else{need(allow_calls,"leaf helper/dynamic call not admitted");auto& callee=fn(e.text);f=callee.params;result=callee.result;}
    need(e.args.size()==f.size(),"source call arity/type");for(unsigned i=0;i<f.size();++i)need(infer(e.args[i],locals,allow_calls)==f[i].second,"source argument type");return result;}
   case E::Not:need(infer(e.args[0],locals,allow_calls)=="bool","Boolean negation");return "bool";
   case E::And:case E::Or:need(infer(e.args[0],locals,allow_calls)=="bool"&&infer(e.args[1],locals,allow_calls)=="bool","Boolean connective");return "bool";
   case E::Eq:case E::Ne:{S a=infer(e.args[0],locals,allow_calls);need(scalar(a)&&a==infer(e.args[1],locals,allow_calls),"scalar equality type");return "bool";}
  }fail("invalid AST");
 }
 void validate(const S& top)const{
  // Bound the final tree depth as well as the recursive parse stack (a
  // very long left-associative chain otherwise has shallow parse depth).
  auto bounded=[](const E& e){std::vector<std::pair<const E*,unsigned>> pending{{&e,1}};while(!pending.empty()){auto [x,d]=pending.back();pending.pop_back();need(d<=96,"AST depth budget");for(auto& a:x->args)pending.emplace_back(&a,d+1);}};
  for(auto& [n,f]:functions){need(f.params.size()==2,"two function parameters required");std::map<S,S> loc;for(auto& [p,t]:f.params){need(!globals.count(p)&&types.count(t)&&!ty(t).sum&&loc.emplace(p,t).second,"function parameter type/shadow");}need(f.result==f.params[0].second,"state return type");
   need(!f.branches.empty()&&!f.branches.back().guard,"missing fallback");
   for(auto& b:f.branches){if(b.guard){bounded(*b.guard);need(infer(*b.guard,loc,n==top)=="bool","nonBoolean guard");}bounded(b.value);need(infer(b.value,loc,n==top)==f.result,"branch result type");}
  }
 }
};

// Atom for Boolean affine forms: parity(mask & state) XOR constant.
// Enums are concrete ordinal values. Each operation below is algebraically
// exact; a non-affine product is refused, not sampled or guessed.
struct Atom{U mask=0;unsigned c=0;};
struct Val{S type;std::vector<Atom> a;};
Atom only(const Val& v){need(v.a.size()==1,"scalar required");return v.a[0];}
Val scalar(S ty,Atom a){return {std::move(ty),{a}};}
Atom axor(Atom a,Atom b){return {a.mask^b.mask,a.c^b.c};}
Atom anot(Atom a){a.c^=1;return a;}
Atom aand(Atom a,Atom b){
 if(!a.mask)return a.c?b:Atom{};
 if(!b.mask)return b.c?a:Atom{};
 if(a.mask==b.mask)return a.c==b.c?a:Atom{};
 fail("non-affine state product");
}
Atom bor(Atom a,Atom b){return axor(axor(a,b),aand(a,b));}
struct Evaluator{
 const Model& m;U work=0;
 Val eval(const E& e,const std::map<S,Val>& loc){
  need(++work<=50000000,"native algebra work budget");
  auto ev=[&](unsigned i){return eval(e.args[i],loc);};
  switch(e.kind){
   case E::Name:if(e.text=="true"||e.text=="false")return scalar("bool",{0,unsigned(e.text=="true")});if(loc.count(e.text))return loc.at(e.text);if(m.variants.count(e.text)){auto [t,v]=m.variants.at(e.text);return scalar(t,{0,v});}fail("unbound evaluator name");
   case E::Field:{auto b=ev(0);auto& f=m.product(b.type);need(b.a.size()==f.size(),"flat leaf product");unsigned k=field_index(f,e.text);return scalar(f[k].second,b.a[k]);}
   case E::Call:{auto& f=m.product(e.text);Val v{e.text,{}};need(f.size()==e.args.size(),"constructor");for(unsigned j=0;j<f.size();++j){Val x=ev(j);need(x.type==f[j].second&&m.scalar(x.type),"flat constructor type");v.a.push_back(only(x));}return v;}
   case E::Not:return scalar("bool",anot(only(ev(0))));
   case E::And:case E::Or:{Atom a=only(ev(0)),b=only(ev(1));return scalar("bool",e.kind==E::And?aand(a,b):bor(a,b));}
   case E::Eq:case E::Ne:{auto a=ev(0),b=ev(1);Atom x=only(a),y=only(b);need(a.type==b.type,"equality type");Atom z;if(a.type=="bool")z=axor(x,y);else{need(!x.mask&&!y.mask,"symbolic enum");z={0,unsigned(x.c!=y.c)};}return scalar("bool",e.kind==E::Eq?anot(z):z);}
  }fail("unsupported eval");
 }
 Val run(const Fn& f,const Val& st,const Val& in){
  std::map<S,Val> loc{{f.params[0].first,st},{f.params[1].first,in}};
  for(auto& b:f.branches){if(b.guard){Atom v=only(eval(*b.guard,loc));need(!v.mask,"affine state-dependent guard");if(!v.c)continue;}return eval(b.value,loc);}
  fail("no fallback");
 }
};
#include "glyph_native_leaf_program.hpp"
using Digits=std::vector<unsigned>;
unsigned bounded_product(const std::vector<unsigned>& sizes,unsigned cap){unsigned p=1;for(auto n:sizes){need(n&&p<=cap/n,"domain budget");p*=n;}return p;}
Digits split_index(unsigned i,const std::vector<unsigned>& sizes){Digits d(sizes.size());for(size_t j=sizes.size();j>0;--j){d[j-1]=i%sizes[j-1];i/=sizes[j-1];}need(!i,"domain index");return d;}
unsigned index(const Digits& digits,const std::vector<unsigned>& sizes){need(digits.size()==sizes.size(),"digit size");unsigned x=0;for(unsigned i=0;i<digits.size();++i){need(digits[i]<sizes[i],"digit range");x=x*sizes[i]+digits[i];}return x;}
std::vector<unsigned> sizes(const Model& m,const Fields& f){std::vector<unsigned> r;for(auto& [n,t]:f){need(m.scalar(t),"flat scalar product required");r.push_back(m.domain(t));}return r;}
Val concrete(S ty,const Digits& ds){Val v{std::move(ty),{}};for(auto d:ds)v.a.push_back({0,d});return v;}
Digits extract(const Val& v){Digits a;for(auto x:v.a){need(!x.mask,"expected concrete value");a.push_back(x.c);}return a;}
unsigned typed(const Model& m,const S& ty,const J& v){
 if(ty=="bool")return unsigned(v.boolean());
 auto& t=m.ty(ty);need(t.sum,"typed scalar");auto i=std::find(t.variants.begin(),t.variants.end(),v.text());need(i!=t.variants.end(),"invalid enum value");return unsigned(i-t.variants.begin());
}
Digits typed_product(const Model& m,const Fields& f,const J& v){v.keys(field_names(f));Digits ds;for(auto& [n,t]:f)ds.push_back(typed(m,t,v.at(n)));return ds;}
struct PairQuery{S name;unsigned i,j,x,y;};
struct ParityQuery{S name;U mask;bool value;};
struct Root{
 S field,input_field,fn;Fields st,in;std::vector<unsigned> sd,id;unsigned ns=0,ni=0;
 std::vector<unsigned> next;std::vector<PairQuery> queries;
 unsigned observations()const{unsigned count=queries.size();for(auto n:sd)count+=n;return count;}
};
struct LinearMap{Words cols;bool operator<(const LinearMap& x)const{return cols<x.cols;}};
struct Action{unsigned mode;U offset;};
struct Data{
 S field,fn;Fields st,in;std::vector<E> wires;std::vector<ParityQuery> queries;std::vector<LinearMap> maps;std::vector<Action> per_mode,actions;
};
bool is_path(const E& e,const S& parameter,const S& field){return e.kind==E::Field&&e.text==field&&e.args[0].kind==E::Name&&e.args[0].text==parameter;}
using Leaf=std::pair<S,S>;
struct Compiler {
 Model m;const S top;std::vector<Root> roots;std::vector<Data> data;Fields top_state,top_input;
 std::vector<unsigned> rs,is;std::vector<Digits> states,inputs;std::vector<Leaf> ext;std::set<Leaf> used_ext;unsigned ns=0,ni=0,ne=0,no=0,ow=0,eb=0;U proof_rows=0,proof_modes=0,proof_work=0,reused_rows=0,reused_modes=0,reused_actions=0;
 Words words,desc;
 explicit Compiler(S top_):top(std::move(top_)){}
 std::optional<unsigned> root_pos(const S& k)const{for(unsigned i=0;i<roots.size();++i)if(roots[i].field==k)return i;return {};}
 std::optional<unsigned> data_pos(const S& k)const{for(unsigned i=0;i<data.size();++i)if(data[i].field==k)return i;return {};}
 void query_add(Root& r,const J& v){
  const auto& a=v.array();need(a.size()<=64,"finite query budget");std::set<S> names;
  for(auto& q:a){q.fields({"name","terms"});S n=q.at("name").text();need(!n.empty()&&n.size()<=128&&names.insert(n).second,"query name");auto& terms=q.at("terms").array();need(terms.size()==2,"pair query arity");std::array<unsigned,2> inds{},vs{};for(unsigned j=0;j<2;j++){terms[j].fields({"field","value"});inds[j]=field_index(r.st,terms[j].at("field").text());vs[j]=typed(m,r.st[inds[j]].second,terms[j].at("value"));}need(inds[0]!=inds[1],"pair distinct fields");r.queries.push_back({n,inds[0],inds[1],vs[0],vs[1]});}
 }
 void query_add(Data& d,const J& v){
  const auto& a=v.array();need(a.size()<=64,"parity query budget");std::set<S> names;
  for(auto& q:a){q.fields({"name","fields","value"});S n=q.at("name").text();need(!n.empty()&&n.size()<=128&&names.insert(n).second,"query name");U mask=0;for(auto& f:q.at("fields").array()){U bit=U(1)<<field_index(d.st,f.text());need(!(mask&bit),"duplicate parity field");mask|=bit;}need(mask!=0,"empty parity query");d.queries.push_back({n,mask,q.at("value").boolean()});}
 }
 // Wire validator/evaluator has access only to old finite roots or typed
 // external Boolean leaves. No access to affine state, dynamically
 // selected function or new-state feedback can pass the path check.
 bool wire(const E& e,const Digits* st=nullptr,unsigned ext_bits=0){
  switch(e.kind){
   case E::Name:need(e.text=="true"||e.text=="false","wire constant");return e.text=="true";
   case E::Field:{
    const E& base=e.args[0];need(base.kind==E::Field&&base.args[0].kind==E::Name,"wire two-level path");S p=base.args[0].text,k=base.text,f=e.text;auto& tf=m.fn(top);
    if(p==tf.params[0].first){auto pos=root_pos(k);need(pos.has_value(),"wire must read old finite root");auto& r=roots[*pos];unsigned j=field_index(r.st,f);need(r.st[j].second=="bool","wire root Boolean leaf");if(!st)return false;return split_index((*st)[*pos],r.sd)[j]!=0;}
    need(p==tf.params[1].first,"wire input path");auto& fields=m.product(top_input[field_index(top_input,k)].second);unsigned j=field_index(fields,f);need(fields[j].second=="bool","wire input Boolean");
    Leaf key{k,f};if(!st){used_ext.insert(key);return false;}
    auto it=std::lower_bound(ext.begin(),ext.end(),key);need(it!=ext.end()&&*it==key,"wire external coverage");return (ext_bits>>(it-ext.begin()))&1;}
   case E::Not:return !wire(e.args[0],st,ext_bits);
   case E::And:case E::Or:case E::Eq:case E::Ne:{bool a=wire(e.args[0],st,ext_bits),b=wire(e.args[1],st,ext_bits);return e.kind==E::And?(a&&b):e.kind==E::Or?(a||b):e.kind==E::Eq?(a==b):(a!=b);}
   default:fail("unsupported wire operation");
  }
 }
 void discover(const J& components){
  m.validate(top);const Fn& tf=m.fn(top);
  top_state=m.product(tf.params[0].second);top_input=m.product(tf.params[1].second);
  // Only the top input may be the canonical empty product; do not
  // broaden child-state, root observation or helper-parameter domains.
  for(const auto& [name,t]:m.types)if(!t.sum&&t.fields.empty())need(name==tf.params[1].second,"empty product only for top input");
  components.keys(field_names(top_state));need(top_state.size()<=17,"top product budget");
  need(tf.branches.size()==1&&!tf.branches[0].guard,"top unconditional construction");
  const E& e=tf.branches[0].value;need(e.kind==E::Call&&e.text==tf.result&&e.args.size()==top_state.size(),"top exact constructor");
  std::set<S> used{top};std::set<S> root_inputs;
  for(unsigned j=0;j<e.args.size();++j){
   S field=top_state[j].first;auto& s=components.at(field);s.fields({"backend","queries"});S backend=s.at("backend").text();
   const E& child=e.args[j];need(child.kind==E::Call&&child.args.size()==2&&child.text!=top&&m.functions.count(child.text),"top child call");
   const Fn& f=m.fn(child.text);used.insert(child.text);
   need(f.params[0].second==top_state[j].second&&is_path(child.args[0],tf.params[0].first,field),"child own old state");
   if(backend=="finite"){
    const E& input=child.args[1];need(input.kind==E::Field&&input.args[0].kind==E::Name&&input.args[0].text==tf.params[1].first,"finite direct held input");
    unsigned k=field_index(top_input,input.text);need(top_input[k].second==f.params[1].second,"finite input type");
    Root r;r.field=field;r.input_field=input.text;r.fn=child.text;r.st=m.product(f.params[0].second);r.in=m.product(f.params[1].second);r.sd=sizes(m,r.st);r.id=sizes(m,r.in);r.ns=bounded_product(r.sd,256);r.ni=bounded_product(r.id,256);
    query_add(r,s.at("queries"));root_inputs.insert(r.input_field);roots.push_back(std::move(r));
   }else if(backend=="affine"){
    Data d;d.field=field;d.fn=child.text;d.st=m.product(f.params[0].second);d.in=m.product(f.params[1].second);
    need(d.st.size()>=1&&d.st.size()<=63&&d.in.size()>=1&&d.in.size()<=6,"affine state/input width budget");
    for(auto& [n,t]:d.st)need(t=="bool","affine Boolean state");for(auto& [n,t]:d.in)need(t=="bool","affine Boolean input");
    const E& w=child.args[1];
    if(w.kind==E::Call&&w.text==f.params[1].second&&w.args.size()==d.in.size())d.wires=w.args;
    else{
     // Passing the whole held Boolean product is exactly its typed field
     // projection in declaration order. No source rewriting, dummy state
     // or assumed dependence on a finite controller.
     need(w.kind==E::Field&&w.args.size()==1&&w.args[0].kind==E::Name&&w.args[0].text==tf.params[1].first,"affine direct held input/constructor");
     unsigned k=field_index(top_input,w.text);need(top_input[k].second==f.params[1].second,"affine held input type");
     for(auto& [name,type]:d.in)d.wires.push_back({E::Field,name,{w}});
    }
    query_add(d,s.at("queries"));data.push_back(std::move(d));
   }else fail("component backend");
  }
  need(used.size()==m.functions.size(),"unused function not admitted");
  need(roots.size()<=8&&!data.empty()&&data.size()<=16,"root/data budget");
  for(auto& d:data)for(auto& e:d.wires)wire(e);
  // No old-root dependency is also a valid exact composition. The wire
  // verifier still admits only typed held leaves and previous finite roots.
  for(auto& [k,t]:top_input)if(!root_inputs.count(k)){for(auto& [f,ft]:m.product(t))need(ft=="bool"&&used_ext.count({k,f}),"external Boolean field must be used");}
  ext.assign(used_ext.begin(),used_ext.end());need(ext.size()<=8,"external bit budget");
  for(auto& r:roots){rs.push_back(r.ns);is.push_back(r.ni);no+=r.observations();}
  ns=bounded_product(rs,256);ni=bounded_product(is,65536);ne=1u<<ext.size();eb=unsigned(!ext.empty());
  need(U(ns)*ni<=65536&&U(ns)*ne<=65536&&U(ni)*ne<=65536&&no<=2048,"joint table budget");
  for(unsigned n=0;n<ns;++n)states.push_back(split_index(n,rs));
  for(unsigned n=0;n<ni;++n)inputs.push_back(split_index(n,is));
  ow=1+roots.size()+data.size()+2*no;for(auto& d:data)ow+=2*d.queries.size();need(ow<=16384,"output word budget");
 }
 // Evaluate already type-admitted Boolean wires across the entire
 // finite-control/external input domain, 64 assignments per machine word.
 // Structural cache keys are exact and local to this source proof.
 using WireMemo=std::map<S,Words>;
 S wire_key(const E& e,unsigned depth=0)const{
  need(depth<=96,"wire key depth");S k=std::to_string(unsigned(e.kind))+":"+std::to_string(e.text.size())+":"+e.text+":"+std::to_string(e.args.size())+":";
  for(auto& x:e.args){S a=wire_key(x,depth+1);k+=std::to_string(a.size())+":"+a;}return k;
 }
 Words wire_bits(const E& e,WireMemo& memo,U& cost,unsigned depth=0){
  need(depth<=96,"wire bitset depth");S key=wire_key(e);
  size_t combos=size_t(ns)*ne,n=(combos+63)/64;need(n&&n<=1024,"wire bitset dimensions");
  auto charge=[&](U x){need(x<=50000000-cost,"wire bitset work");cost+=x;};auto it=memo.find(key);if(it!=memo.end()){charge(n);return it->second;}
  Words result(n,0);charge(n);
  switch(e.kind){
   case E::Name:need(e.text=="true"||e.text=="false","wire bit constant");if(e.text=="true")std::fill(result.begin(),result.end(),~U(0));break;
   case E::Field:{
    const E& base=e.args[0];need(base.kind==E::Field&&base.args[0].kind==E::Name,"wire bit path");auto& tf=m.fn(top);
    S parameter=base.args[0].text,k=base.text,f=e.text;
    if(parameter==tf.params[0].first){
     auto pos=root_pos(k);need(pos.has_value(),"wire bit root");auto& r=roots[*pos];unsigned j=field_index(r.st,f);need(r.st[j].second=="bool","wire bit root Boolean");
     charge(ns);for(unsigned si=0;si<ns;++si){auto digits=split_index(states[si][*pos],r.sd);if(digits[j]){
      // Since ne is a power of two, each row is aligned to its
      // bit width; fill a complete row without per-assignment eval.
      size_t begin=size_t(si)*ne;
      if(ne>=64)for(size_t w=begin/64;w<(begin+ne)/64;++w)result[w]=~U(0);
      else result[begin/64]|=((U(1)<<ne)-1)<<(begin%64);
     }}
    }else{
     need(parameter==tf.params[1].first,"wire bit external parameter");auto it=std::lower_bound(ext.begin(),ext.end(),Leaf{k,f});need(it!=ext.end()&&*it==Leaf{k,f},"wire bit external coverage");unsigned bit=it-ext.begin();
     // Truth pattern for a bit of the flattened external-mode index.
     // ne is a power of two and contains this bit.
     if(bit<6){U mask=0;for(unsigned j=0;j<64;++j)if((j>>bit)&1)mask|=U(1)<<j;std::fill(result.begin(),result.end(),mask);}
     else for(size_t w=0;w<n;++w)result[w]=((w>>(bit-6))&1)?~U(0):0;
    }break;
   }
   case E::Not:{result=wire_bits(e.args[0],memo,cost,depth+1);for(auto& x:result)x=~x;break;}
   case E::And:case E::Or:case E::Eq:case E::Ne:{
    result=wire_bits(e.args[0],memo,cost,depth+1);auto b=wire_bits(e.args[1],memo,cost,depth+1);
    for(size_t j=0;j<n;++j)result[j]=e.kind==E::And?(result[j]&b[j]):e.kind==E::Or?(result[j]|b[j]):e.kind==E::Eq?~(result[j]^b[j]):(result[j]^b[j]);break;
   }
   default:fail("unsupported wire bit operation");
  }
  if(combos%64)result.back()&=(U(1)<<(combos%64))-1;
  if(memo.size()<256)memo.emplace(std::move(key),result);
  return result;
 }
 void prove(){
  Evaluator eval{m};WireMemo wire_memo;U wire_work=0;
  // A declared function has one typed state and held-input signature.
  // Reuse only within this compile, never across a changed source.
  std::map<S,unsigned> finite_proofs,affine_proofs,wired_actions;
  for(unsigned k=0;k<roots.size();++k){auto& r=roots[k];
   bool repeated=std::count_if(roots.begin(),roots.end(),[&](const auto& x){return x.fn==r.fn;})>1;
   if(repeated){auto [it,insert]=finite_proofs.emplace(r.fn,k);
    if(!insert){auto& prev=roots[it->second];need(r.sd==prev.sd&&r.id==prev.id,"shared root domain");r.next=prev.next;proof_rows+=r.next.size();reused_rows+=r.next.size();continue;}}
   const Fn& f=m.fn(r.fn);FastLeaf code(m,f);
   for(unsigned i=0;i<r.ni;++i){auto in=concrete(f.params[1].second,split_index(i,r.id));for(unsigned s=0;s<r.ns;++s){auto st=concrete(f.params[0].second,split_index(s,r.sd));auto out=code.run(eval,st,in);need(out.type==f.result,"root output type");r.next.push_back(index(extract(out),r.sd));++proof_rows;}}
  }
  for(unsigned k=0;k<data.size();++k){auto& d=data[k];const Fn& f=m.fn(d.fn);
   bool repeated=data.size()>1&&std::count_if(data.begin(),data.end(),[&](const auto& x){return x.fn==d.fn;})>1;
   auto it=affine_proofs.end();bool insert=true;
   if(repeated){auto entry=affine_proofs.emplace(d.fn,k);it=entry.first;insert=entry.second;}
   if(!insert){
    auto& prev=data[it->second];need(d.st==prev.st&&d.in==prev.in,"shared affine signature");
    d.maps=prev.maps;d.per_mode=prev.per_mode;proof_modes+=d.per_mode.size();reused_modes+=d.per_mode.size();
   }else{
    FastLeaf code(m,f);std::map<LinearMap,unsigned> unique;unsigned n=d.st.size();
    // Exhaust every held Boolean input; then any possible state bit is a
    // formal variable. Evaluation produces only affine forms or rejects.
    for(unsigned i=0;i<(1u<<d.in.size());++i){
     Val st{f.params[0].second,{}},in{f.params[1].second,{}};for(unsigned j=0;j<n;++j)st.a.push_back({U(1)<<j,0});for(unsigned j=0;j<d.in.size();++j)in.a.push_back({0,(i>>j)&1});
     auto out=code.run(eval,st,in);need(out.type==f.result&&out.a.size()==n,"affine output type");LinearMap mat{Words(n,0)};U off=0;
     for(unsigned j=0;j<n;++j){auto a=out.a[j];need(a.c<=1&&!(a.mask>>n),"affine form width");if(a.c)off|=U(1)<<j;U mask=a.mask;while(mask){unsigned bit=std::countr_zero(mask);mat.cols[bit]|=U(1)<<j;mask&=mask-1;}}
     auto [mi,added]=unique.emplace(mat,unsigned(d.maps.size()));if(added)d.maps.push_back(std::move(mat));
     d.per_mode.push_back({mi->second,off});++proof_modes;
    }
   }
   if(repeated){
    S key=std::to_string(d.fn.size())+":"+d.fn;
    for(auto& expression:d.wires){S part=wire_key(expression);key+=std::to_string(part.size())+":"+part;}
    auto [wi,first]=wired_actions.emplace(std::move(key),k);
    if(!first){d.actions=data[wi->second].actions;reused_actions+=d.actions.size();continue;}
   }
   std::vector<Words> truth;for(auto& expression:d.wires)truth.push_back(wire_bits(expression,wire_memo,wire_work));
   size_t combos=size_t(ns)*ne;d.actions.reserve(combos);
   for(size_t i=0;i<combos;++i){unsigned mode=0;for(unsigned j=0;j<truth.size();++j)mode|=unsigned((truth[j][i/64]>>(i%64))&1)<<j;d.actions.push_back(d.per_mode[mode]);}
  }
  proof_work=eval.work;
 }
 void encode_plan(){
  words={roots.size(),data.size(),ns,ni,ne,no,eb,ow};for(auto n:rs)words.push_back(n);for(auto n:is)words.push_back(n);
  for(auto& st:states)for(auto n:st)words.push_back(n);
  for(auto& in:inputs)for(auto& st:states){Digits next;for(unsigned j=0;j<roots.size();++j){auto& r=roots[j];next.push_back(r.next[in[j]*r.ns+st[j]]);}words.push_back(index(next,rs));}
  for(auto& in:inputs){
   std::map<S,Digits> seen;bool valid=true;for(unsigned j=0;j<roots.size();++j){auto& r=roots[j];Digits digits=split_index(in[j],r.id);auto [it,insert]=seen.emplace(r.input_field,digits);if(!insert&&it->second!=digits)valid=false;}
   for(unsigned e=0;e<ne;++e){bool ok=valid;for(unsigned j=0;j<ext.size();++j){auto& [k,f]=ext[j];if(seen.count(k)){auto& fields=m.product(top_input[field_index(top_input,k)].second);if(seen.at(k)[field_index(fields,f)]!=((e>>j)&1))ok=false;}}words.push_back(ok);}
  }
  for(auto& st:states){Words observed;unsigned base=0;for(unsigned j=0;j<roots.size();++j){auto& r=roots[j];auto d=split_index(st[j],r.sd);for(unsigned k=0;k<d.size();++k){observed.push_back(base+d[k]);base+=r.sd[k];}for(auto& q:r.queries){if(d[q.i]==q.x&&d[q.j]==q.y)observed.push_back(base);++base;} }
   need(base==no,"observation coverage");words.push_back(observed.size());words.insert(words.end(),observed.begin(),observed.end());}
  for(auto& d:data){
   unsigned n=d.st.size();words.insert(words.end(),{n,d.queries.size(),d.maps.size()});for(auto& q:d.queries)words.insert(words.end(),{q.mask,U(q.value)});
   for(auto& mat:d.maps){std::array<U,127> diag{};for(unsigned j=0;j<n;++j){U z=mat.cols[j];while(z){unsigned k=std::countr_zero(z);diag[63+k-j]|=U(1)<<j;z&=z-1;}}
    Words terms;for(unsigned j=0;j<127;++j)if(diag[j])terms.insert(terms.end(),{j,diag[j]});
    bool compact=terms.size()<=24;auto& payload=compact?terms:mat.cols;words.insert(words.end(),{U(compact),payload.size()});words.insert(words.end(),payload.begin(),payload.end());}
   for(auto a:d.actions)words.insert(words.end(),{a.mode,a.offset});
  }
  for(auto& r:roots){desc.push_back(r.sd.size());for(auto n:r.sd)desc.push_back(n);desc.push_back(r.queries.size());}
  need(words.size()<=2000000&&desc.size()<=2048,"plan word budget");
 }
 B plan(Digest source,const J& components,Digest& fingerprint,bool materialize=true){
  // New native source-proof identity deliberately distinct from Python
  // certificate fingerprint. Bind exact source, observation contract,
  // function and all proved words/descriptor, not scenario values.
  B identity=bytes("glyph.native-standalone-multi.v1");add(identity,source);put(identity,top.size());add(identity,top);S c=canonical(components);put(identity,c.size());add(identity,c);
  put(identity,words.size());put(identity,desc.size());fingerprint=sha_words(identity,words,&desc);if(!materialize)return {};
  B out=bytes("GLYMMPL1");out.reserve(120+(words.size()+desc.size())*sizeof(U));add(out,fingerprint);add(out,source);add(out,source);put(out,words.size());put(out,desc.size());append_words(out,words);append_words(out,desc);return out;
 }
};

constexpr U NONE=~U(0);
U bitword(const Digits& d){need(d.size()<=63,"bit vector width");U x=0;for(unsigned j=0;j<d.size();++j){need(d[j]<=1,"bit vector Boolean");x|=U(d[j])<<j;}return x;}
using Snapshot=std::map<S,Digits>;
Snapshot snapshot(const Compiler& c,const J& v){
 v.keys(field_names(c.top_input));Snapshot s;for(auto& [k,t]:c.top_input)s.emplace(k,typed_product(c.m,c.m.product(t),v.at(k)));return s;
}
unsigned patch_route(const Compiler& c,Snapshot& s,const S& k,const J& change){
 unsigned i=field_index(c.top_input,k);auto& f=c.m.product(c.top_input[i].second);need(s.count(k)&&change.kind==J::Obj&&!change.obj.empty(),"invalid nested input patch");
 for(auto& [name,value]:change.obj){unsigned j=field_index(f,name);s.at(k)[j]=typed(c.m,f[j].second,value);}
 return i;
}
void patch(const Compiler& c,Snapshot& s,const J& v){
 need(v.kind==J::Obj&&!v.obj.empty(),"empty/nonobject input patch");
 for(auto& [k,change]:v.obj)patch_route(c,s,k,change);
}
void emit_snapshot(const Compiler& c,B& out,const Snapshot& s){
 for(auto& r:c.roots)put(out,index(s.at(r.input_field),r.id),1);
 unsigned bits=0;for(unsigned j=0;j<c.ext.size();++j){auto [k,f]=c.ext[j];auto& fs=c.m.product(c.top_input[field_index(c.top_input,k)].second);unsigned v=s.at(k)[field_index(fs,f)];need(v<=1,"external Boolean");bits|=v<<j;}
 if(c.eb)put(out,bits,1);
}
// Root-proved immutable snapshots may be converted into each child wire
// once. This is an internal path only: every source-domain index and every
// finite/affine wiring contribution is derived from the actual child Compiler.
using IndexedDomains=std::map<S,std::vector<J>>;
struct IndexedRecord{U tick;unsigned route,snapshot;};
struct IndexedScenario{U count=0;std::vector<IndexedRecord> records;};
struct IndexedEvents{
 std::vector<S> route_names;std::vector<IndexedScenario> scenarios;
};
void check_indexed_shape(const IndexedEvents& x,size_t n){
 need(x.scenarios.size()==n&&!x.route_names.empty()&&x.route_names.size()<=16,"indexed event shape");
 need(std::is_sorted(x.route_names.begin(),x.route_names.end())&&std::adjacent_find(x.route_names.begin(),x.route_names.end())==x.route_names.end(),"indexed route order");
}
struct IndexedWireRoute{
 std::vector<unsigned> roots;unsigned ext_mask=0;
 std::unordered_map<const J*,unsigned> index;
 std::vector<B> values;
};
std::map<S,IndexedWireRoute> indexed_wire_routes(const Compiler& c,const IndexedDomains& domains){
 std::map<S,IndexedWireRoute> result;
 for(const auto& [key,type]:c.top_input){
  const auto& fs=c.m.product(type);const auto rs=sizes(c.m,fs);const auto& domain=domains.at(key);
  need(domain.size()==bounded_product(rs,256),"indexed multi source domain");
  IndexedWireRoute r;std::vector<std::pair<unsigned,unsigned>> external;
  for(unsigned j=0;j<c.roots.size();++j)if(c.roots[j].input_field==key){
   need(c.roots[j].id==rs,"indexed multi finite input mapping");r.roots.push_back(j);
  }
  for(unsigned j=0;j<c.ext.size();++j)if(c.ext[j].first==key){
   unsigned k=field_index(fs,c.ext[j].second);need(fs[k].second=="bool","indexed multi Boolean wire");external.emplace_back(j,k);r.ext_mask|=1u<<j;
  }
  for(unsigned ix=0;ix<domain.size();++ix){
   const J& snap=domain[ix];auto d=typed_product(c.m,fs,snap);
   need(index(d,rs)==ix&&r.index.emplace(&snap,ix).second,"indexed multi source-domain order");
   B vals;for(unsigned root:r.roots)put(vals,index(d,c.roots[root].id),1);
   unsigned bits=0;for(auto [j,k]:external){need(d[k]<=1,"indexed multi external Boolean");bits|=d[k]<<j;}
   if(c.eb)put(vals,bits,1);r.values.push_back(std::move(vals));
  }
  result.emplace(key,std::move(r));
 }
 return result;
}
B packet(const Compiler& c,const J& cfg,Digest fp,std::vector<U>& hs,const std::vector<FlatScenarioEvents>* flat=nullptr,const IndexedDomains* domains=nullptr,const IndexedEvents* indexed_events=nullptr){
 cfg.fields({"format","components","scenarios"});need(cfg.at("format").text()=="glyph.verified-multi-control.scenarios.v1","scenario format");auto& scenarios=cfg.at("scenarios").array();need(!scenarios.empty()&&scenarios.size()<=256,"scenario budget");
 B out;add(out,fp);put(out,scenarios.size());std::set<S> names;U total=0,events=0;need(!flat||flat->size()==scenarios.size(),"flat multi scenario count");need(!domains||flat||indexed_events,"indexed multi requires internal event view");need(!indexed_events||(domains&&!flat),"indexed multi exclusive event view");
 auto routes=domains?indexed_wire_routes(c,*domains):std::map<S,IndexedWireRoute>{};
 std::vector<const IndexedWireRoute*> route_lookup;
 if(indexed_events){check_indexed_shape(*indexed_events,scenarios.size());for(const auto& name:indexed_events->route_names){auto it=routes.find(name);route_lookup.push_back(it==routes.end()?nullptr:&it->second);}}size_t si=0;
 for(auto& s:scenarios){
  s.fields({"name","ticks","initial_state","initial_input","events","assertions"});
  S name=s.at("name").text();need(!name.empty()&&names.insert(name).second,"scenario identity");
  U t=s.at("ticks").number();auto& ev=s.at("events").array();const auto* fe=flat?&flat->at(si):nullptr;const auto* ie=indexed_events?&indexed_events->scenarios.at(si):nullptr;U count=ie?ie->count:(fe?fe->count:ev.size());need((!fe&&!ie)||ev.empty(),"internal multi event placeholder");need(t<=100000000&&count<=100000,"scenario horizon/events");total+=t;events+=count;need(total<=25600000000ULL&&events<=200000,"batch budget");hs.push_back(t);
  const J& init=s.at("initial_state");init.keys(field_names(c.top_state));s.at("assertions").keys(field_names(c.top_state));
  put(out,t);put(out,count);for(auto& r:c.roots)put(out,index(typed_product(c.m,r.st,init.at(r.field)),r.sd),1);
  for(auto& d:c.data)put(out,bitword(typed_product(c.m,d.st,init.at(d.field))));
  Snapshot cur=snapshot(c,s.at("initial_input"));emit_snapshot(c,out,cur);U prev=NONE;
  if(ie){
   const size_t width=c.roots.size()+(c.eb?1:0);need(width<=out.size(),"indexed multi wire width");
   B wire(out.end()-width,out.end());U seen=0;unsigned mask=0;
   auto flush=[&]{if(prev!=NONE){put(out,prev,4);out.insert(out.end(),wire.begin(),wire.end());}};
   for(const auto& e:ie->records){
    if(e.tick!=prev){flush();need(e.tick<t&&(prev==NONE||e.tick>prev),"indexed multi event order");prev=e.tick;mask=0;++seen;}
    need(e.route<route_lookup.size()&&route_lookup[e.route]&&!(mask&(1u<<e.route)),"indexed multi route");mask|=1u<<e.route;
    const auto& r=*route_lookup[e.route];need(e.snapshot<r.values.size(),"indexed multi snapshot bound");const auto& v=r.values[e.snapshot];
    for(size_t j=0;j<r.roots.size();++j)wire[r.roots[j]]=v[j];if(c.eb)wire.back()=static_cast<unsigned char>((wire.back()&~r.ext_mask)|v.back());
   }
   flush();need(seen==count,"indexed multi event count");
  }else if(domains){
   const size_t width=c.roots.size()+(c.eb?1:0);need(width<=out.size(),"indexed multi wire width");
   B wire(out.end()-width,out.end());U seen=0;unsigned mask=0;
   auto flush=[&]{if(prev!=NONE){put(out,prev,4);out.insert(out.end(),wire.begin(),wire.end());}};
   for(const auto& e:fe->patches){
    if(e.tick!=prev){flush();need(e.tick<t&&(prev==NONE||e.tick>prev),"indexed multi event order");prev=e.tick;mask=0;++seen;}
    unsigned k=field_index(c.top_input,e.route);need(k<16&&!(mask&(1u<<k)),"indexed multi duplicate route");mask|=1u<<k;
    const auto& r=routes.at(e.route);auto it=r.index.find(&e.value());need(it!=r.index.end(),"indexed multi snapshot identity");
    const auto& v=r.values.at(it->second);for(size_t j=0;j<r.roots.size();++j)wire[r.roots[j]]=v[j];
    if(c.eb)wire.back()=static_cast<unsigned char>((wire.back()&~r.ext_mask)|v.back());
   }
   flush();need(seen==count,"indexed multi event count");
  }else if(fe){
   U seen=0;unsigned mask=0;auto flush=[&]{if(prev!=NONE){put(out,prev,4);emit_snapshot(c,out,cur);}};
   for(const auto& e:fe->patches){
    if(e.tick!=prev){flush();need(e.tick<t&&(prev==NONE||e.tick>prev),"event order");prev=e.tick;mask=0;++seen;}
    unsigned k=patch_route(c,cur,e.route,e.value());need(k<16&&!(mask&(1u<<k)),"flat multi duplicate route");mask|=1u<<k;
   }
   flush();need(seen==count,"flat multi event count");
  }else for(auto& e:ev){e.fields({"tick","set"});U tick=e.at("tick").number();need(tick<t&&(prev==NONE||tick>prev),"event order");prev=tick;patch(c,cur,e.at("set"));put(out,tick,4);emit_snapshot(c,out,cur);}
  ++si;
 }
 need(out.size()<=4000000,"packet bytes");return out;
}
struct Reader{
 const B& b;size_t i=0;
 U get(unsigned n=8){need(i<=b.size()&&n<=b.size()-i,"result truncation");U v=0;for(unsigned j=0;j<n;++j)v|=U(b[i++])<<(8*j);return v;}
};
S scalar_json(const Model& m,const S& t,unsigned v){if(t=="bool"){need(v<2,"Boolean result");return v?"true":"false";}auto& ty=m.ty(t);need(ty.sum&&v<ty.variants.size(),"enum result");return jq(ty.variants[v]);}
S nullable(U t){return t==NONE?"null":std::to_string(t);}
S values_json(const Model& m,const Fields& f,const Digits& values){
 need(f.size()==values.size(),"result field cardinality");S out="{";for(unsigned j=0;j<f.size();++j){if(j)out+=",";out+=jq(f[j].first)+":"+scalar_json(m,f[j].second,values[j]);}return out+"}";
}
void append_item(S& s,bool& first,const S& v){if(!first)s+=",";first=false;s+=v;}
using Pair=std::pair<U,U>;
struct Row{std::vector<Digits> final_root;std::vector<U> final_data;std::vector<std::vector<Pair>> observations,parities;};
template<bool Emit=true>
S check_result(const Compiler& c,const J& cfg,Digest fp,const B& raw,const std::vector<U>& hs,bool& all_pass,B* flags=nullptr){
 need(raw.size()==40+8*c.ow*hs.size(),"output byte count");need(std::equal(fp.begin(),fp.end(),raw.begin()),"output identity");Reader r{raw,32};need(r.get()==hs.size(),"output batch");
 all_pass=true;S result="[";bool first_row=true;
 for(unsigned i=0;i<hs.size();++i){
  const J& scenario=cfg.at("scenarios").array()[i];U t=hs[i];need(r.get()==t,"result horizon");Row row;
  for(auto& root:c.roots){U n=r.get();need(n<root.ns,"result root state");row.final_root.push_back(split_index(unsigned(n),root.sd));}
  for(auto& d:c.data){U z=r.get();need(!(z>>d.st.size()),"result data width");row.final_data.push_back(z);}
  for(auto& root:c.roots){
   std::vector<Pair> obs;for(unsigned j=0;j<root.observations();++j){U n=r.get(),f=r.get();need(n<=t+1&&(n==0)==(f==NONE)&&(f==NONE||(f<=t&&n<=t-f+1)),"finite count/first");obs.emplace_back(n,f);}
   unsigned k=0;for(auto n:root.sd){U sum=0;for(unsigned j=0;j<n;++j)sum+=obs[k++].first;need(sum==t+1,"observed coverage");}row.observations.push_back(std::move(obs));
  }
  for(auto& d:c.data){std::vector<Pair> obs;for(auto& q:d.queries){U h=r.get(),m=r.get();need(std::min(h,m)==0&&h!=m&&(h==NONE||h<=t)&&(m==NONE||m<=t),"parity first coverage");obs.emplace_back(h,m);}row.parities.push_back(std::move(obs));}
  S last="{",obs="{",assertions="{";bool fl=true,fo=true,fa=true;
  for(unsigned j=0;j<c.roots.size();++j){
   auto& root=c.roots[j];auto& v=row.final_root[j];auto& counts=row.observations[j];if constexpr(Emit)append_item(last,fl,jq(root.field)+":"+values_json(c.m,root.st,v));
   unsigned qbase=0;if constexpr(!Emit)for(unsigned d:root.sd)qbase+=d;
   if constexpr(Emit){
   S ns="[",fsn="[",qs="{";unsigned off=0;bool qfirst=true;
   for(unsigned k=0;k<root.sd.size();++k){if(k){ns+=",";fsn+=",";}ns+="[";fsn+="[";for(unsigned d=0;d<root.sd[k];++d){if(d){ns+=",";fsn+=",";}auto [n,f]=counts[off++];ns+=std::to_string(n);fsn+=nullable(f);}ns+="]";fsn+="]";}
   qbase=off;for(unsigned k=0;k<root.queries.size();++k){auto [n,f]=counts[off++];append_item(qs,qfirst,jq(root.queries[k].name)+":{\"count\":"+std::to_string(n)+",\"first_tick\":"+nullable(f)+"}");}
   append_item(obs,fo,jq(root.field)+":{\"counts\":"+ns+"],\"first_tick\":"+fsn+"],\"queries\":"+qs+"}}");
   }
   S checks="[";bool first=true;std::set<S> names;auto& aa=scenario.at("assertions").at(root.field).array();need(aa.size()<=128,"finite assertion budget");
   for(auto& a:aa){S name=a.at("name").text(),kind=a.at("kind").text();need(!name.empty()&&names.insert(name).second,"assertion identity");bool pass=false;S extra;
    if(kind=="query_never"||kind=="query_eventually"){a.fields({"name","kind","query"});S query=a.at("query").text();auto it=std::find_if(root.queries.begin(),root.queries.end(),[&](auto& x){return x.name==query;});need(it!=root.queries.end(),"unknown finite query");auto [n,f]=counts[qbase+(it-root.queries.begin())];pass=kind=="query_never"?n==0:n>0;if constexpr(Emit)extra=",\"count\":"+std::to_string(n)+",\"first_tick\":"+nullable(f);}
    else{a.fields({"name","kind","field","value"});unsigned k=field_index(root.st,a.at("field").text()),digit=typed(c.m,root.st[k].second,a.at("value"));if(kind=="final"){pass=v[k]==digit;if constexpr(Emit)extra=",\"observed\":"+scalar_json(c.m,root.st[k].second,v[k]);}
     else{need(kind=="never"||kind=="eventually","finite assertion kind");unsigned base=0;for(unsigned d=0;d<k;++d)base+=root.sd[d];auto [n,f]=counts[base+digit];pass=kind=="never"?n==0:n>0;if constexpr(Emit)extra=",\"count\":"+std::to_string(n)+",\"first_tick\":"+nullable(f);}}
    all_pass&=pass;if constexpr(!Emit){if(flags)flags->push_back(pass?1:0);}else append_item(checks,first,canonical(a).substr(0,canonical(a).size()-1)+",\"passed\":"+(pass?"true":"false")+extra+"}");}
   if constexpr(Emit)append_item(assertions,fa,jq(root.field)+":"+checks+"]");
  }
  for(unsigned j=0;j<c.data.size();++j){
   auto& d=c.data[j];U z=row.final_data[j];Digits v;for(unsigned k=0;k<d.st.size();++k)v.push_back((z>>k)&1);if constexpr(Emit)append_item(last,fl,jq(d.field)+":"+values_json(c.m,d.st,v));
   if constexpr(Emit){
   S qs="{";bool qfirst=true;for(unsigned k=0;k<d.queries.size();++k){auto [h,m]=row.parities[j][k];append_item(qs,qfirst,jq(d.queries[k].name)+":{\"first_hit\":"+nullable(h)+",\"first_miss\":"+nullable(m)+"}");}append_item(obs,fo,jq(d.field)+":{\"queries\":"+qs+"}}");
   }
   S checks="[";bool first=true;std::set<S> names;auto& aa=scenario.at("assertions").at(d.field).array();need(aa.size()<=128,"affine assertion budget");
   for(auto& a:aa){S name=a.at("name").text(),kind=a.at("kind").text();need(!name.empty()&&names.insert(name).second,"assertion identity");bool pass=false;S extra;
    if(kind=="final"){a.fields({"name","kind","field","value"});unsigned k=field_index(d.st,a.at("field").text());pass=v[k]==unsigned(a.at("value").boolean());if constexpr(Emit)extra=",\"observed\":"+scalar_json(c.m,"bool",v[k]);}
    else{a.fields({"name","kind","query"});need(kind=="query_never"||kind=="query_eventually"||kind=="query_always","affine assertion kind");S query=a.at("query").text();auto it=std::find_if(d.queries.begin(),d.queries.end(),[&](auto& x){return x.name==query;});need(it!=d.queries.end(),"unknown parity query");auto [h,m]=row.parities[j][it-d.queries.begin()];pass=kind=="query_never"?h==NONE:kind=="query_eventually"?h!=NONE:m==NONE;if constexpr(Emit)extra=",\"first_hit\":"+nullable(h)+",\"first_miss\":"+nullable(m);}
    all_pass&=pass;if constexpr(!Emit){if(flags)flags->push_back(pass?1:0);}else append_item(checks,first,canonical(a).substr(0,canonical(a).size()-1)+",\"passed\":"+(pass?"true":"false")+extra+"}");}
   if constexpr(Emit)append_item(assertions,fa,jq(d.field)+":"+checks+"]");
  }
  if constexpr(Emit)append_item(result,first_row,"{\"name\":"+jq(scenario.at("name").text())+",\"ticks\":"+std::to_string(t)+",\"last_state\":"+last+"},\"observations\":"+obs+"},\"assertions\":"+assertions+"}}");
 }
 need(r.i==raw.size(),"result trailing bytes");if constexpr(Emit)return result+"]";else return {};
}

// Only a caller-pinned template is executable. Append a bounded proof
// trailer; no source text or scenario data becomes executable code.
B pack(const fs::path& templ,const S& pin,const B& plan){
 S raw=read_file(templ,64*1024*1024);B code=bytes(raw);Digest d=sha(code);need(hex(d)==pin&&code.size()>=64&&raw.substr(0,4)==S("\x7f""ELF",4),"template pin/format");
 need(raw.size()<80||raw.substr(raw.size()-80,8)!="GLYMAOT1","template already packed");
 code.insert(code.end(),plan.begin(),plan.end());add(code,"GLYMAOT1");put(code,plan.size());add(code,sha(plan));add(code,d);return code;
}
struct Temp{
 fs::path p;
 explicit Temp(const fs::path& parent){S pattern=(parent/".glyph-native-XXXXXX").string();std::vector<char> a(pattern.begin(),pattern.end());a.push_back(0);char* x=mkdtemp(a.data());need(x!=nullptr,"temporary directory");p=x;}
 ~Temp(){if(!p.empty()){std::error_code ec;fs::remove_all(p,ec);}}
};
void child(const fs::path& program,const std::vector<S>& args,const fs::path& stdoutpath,unsigned timeout){
 int fd=open(stdoutpath.c_str(),O_CREAT|O_EXCL|O_WRONLY,0600);need(fd>=0,"diagnostic output");pid_t pid=fork();
 if(pid==0){if(dup2(fd,STDOUT_FILENO)<0)_exit(127);close(fd);std::vector<S> ss{program.string()};ss.insert(ss.end(),args.begin(),args.end());std::vector<char*> v;for(auto& s:ss)v.push_back(s.data());v.push_back(nullptr);execv(v[0],v.data());_exit(127);}
 close(fd);need(pid>0,"fork");int st=0;auto until=std::chrono::steady_clock::now()+std::chrono::seconds(timeout);
 // Wait on the exact child without 1ms periodic wakeups on Linux.
 // Fall back to the previous bounded wait if the kernel lacks pidfd.
 int pfd=-1;
#ifdef SYS_pidfd_open
 pfd=int(syscall(SYS_pidfd_open,pid,0));
#endif
 if(pfd>=0){
  bool ready=false;
  while(std::chrono::steady_clock::now()<until){auto remain=std::chrono::duration_cast<std::chrono::milliseconds>(until-std::chrono::steady_clock::now()).count();pollfd f{pfd,POLLIN,0};int n=poll(&f,1,int(std::max<int64_t>(1,remain)));if(n>0&&(f.revents&POLLIN)){ready=true;break;}if(n<0&&errno==EINTR)continue;if(n<0||(n>0&&!(f.revents&POLLIN)))break;}
  close(pfd);if(!ready){kill(pid,SIGKILL);while(waitpid(pid,&st,0)<0&&errno==EINTR){}fail("native child wait/timeout");}
  pid_t z;do{z=waitpid(pid,&st,0);}while(z<0&&errno==EINTR);need(z==pid,"native child reap");
 }else while(true){pid_t r=waitpid(pid,&st,WNOHANG);if(r==pid)break;if(r<0&&errno!=EINTR)fail("waitpid");
  if(std::chrono::steady_clock::now()>=until){kill(pid,SIGKILL);while(waitpid(pid,&st,0)<0&&errno==EINTR){}fail("native child timeout");}
  std::this_thread::sleep_for(std::chrono::milliseconds(1));}
 need(WIFEXITED(st)&&WEXITSTATUS(st)==0,"verified native child failed");
}
#ifndef GLYPH_NATIVE_PROOF_LIBRARY
int main(int argc,char** argv){
 try{
  auto start=std::chrono::steady_clock::now();std::map<S,S> a;
  for(int i=1;i<argc;i+=2){need(i+1<argc,"missing option value");S k=argv[i];need((k=="--source"||k=="--spec"||k=="--function"||k=="--template"||k=="--template-sha256"||k=="--output-dir")&&a.emplace(k,argv[i+1]).second,"unknown/duplicate option");}
  need(a.size()==6,"required source/spec/function/template/template-sha256/output-dir");
  fs::path dest=fs::absolute(a.at("--output-dir"));need(!fs::exists(dest)&&fs::is_directory(dest.parent_path()),"output directory must be new");
  S raw=read_file(a.at("--source"),512*1024),json=read_file(a.at("--spec"),64*1024*1024);J cfg=JP{json}.parse();cfg.fields({"format","components","scenarios"});
  Compiler c(a.at("--function"));c.m.parse(raw,false,true);c.discover(cfg.at("components"));c.prove();c.encode_plan();Digest source=sha(bytes(raw)),fingerprint{};B plan=c.plan(source,cfg.at("components"),fingerprint);std::vector<U> hs;B input=packet(c,cfg,fingerprint,hs);
  auto proof_end=std::chrono::steady_clock::now();Temp tmp(dest.parent_path());auto p=tmp.p;
  write_file(p/"plan",plan);write_file(p/"packet",input);B code=pack(a.at("--template"),a.at("--template-sha256"),plan);write_file(p/"program",code,true);
  auto packed=std::chrono::steady_clock::now();child(p/"program",{"--input",(p/"packet").string(),"--output",(p/"result").string()},p/"runtime.json",180);
  B result=bytes(read_file(p/"result",64*1024*1024));J diagnostics=JP{read_file(p/"runtime.json",1024*1024)}.parse();need(diagnostics.at("plan_sha256").text()==hex(sha(plan))&&diagnostics.at("runtime_kind").text()=="packed-multi-template","native result plan identity");
  auto& stats=diagnostics.at("stats").array();U ticks=0;for(U h:hs)ticks+=h;need(stats.size()==4&&stats[0].number()==ticks&&stats[1].number()<=ticks&&stats[2].number()==ticks-stats[1].number()&&stats[3].number()>=stats[1].number()&&stats[3].number()<=200000000,"native work accounting");
  bool pass=false;S rows=check_result(c,cfg,fingerprint,result,hs,pass);
  // The pinned multi runner constructs and validates Plan before execution.
  // Successful execution plus full result validation proves that the same
  // structural check already ran; no extra identical subprocess is needed.
  write_file(p/"verify.json",bytes("{\"verified_native_structure\":true,\"plan_sha256\":"+jq(hex(sha(plan)))+",\"verification_execution\":\"fused-run\"}\n"));
  S cert="{\"format\":\"glyph.native-standalone-multi.v1\",\"scope\":\"restricted standalone source, exact finite enumeration and affine symbolic Boolean forms; not machine-code proof\",\"original_raw_sha256\":"+jq(hex(source))+",\"function\":"+jq(c.top)+",\"fingerprint_hex\":"+jq(hex(fingerprint))+",\"plan_sha256\":"+jq(hex(sha(plan)))+",\"finite_table_rows\":"+std::to_string(c.proof_rows)+",\"exhaustive_affine_input_modes\":"+std::to_string(c.proof_modes)+",\"symbolic_nodes_evaluated\":"+std::to_string(c.proof_work)+",\"reused_finite_rows\":"+std::to_string(c.reused_rows)+",\"reused_affine_input_modes\":"+std::to_string(c.reused_modes)+",\"reused_wire_action_rows\":"+std::to_string(c.reused_actions)+",\"observation_contract\":"+canonical(cfg.at("components"))+"}";
  write_file(p/"certificate",bytes(cert+"\n"));
  S report="{\"format\":\"glyph.native-standalone-multi.result.v1\",\"source_sha256\":"+jq(hex(source))+",\"all_pass\":"+(pass?"true":"false")+",\"scenarios\":"+rows+",\"diagnostics\":"+canonical(diagnostics)+",\"executable_sha256\":"+jq(hex(sha(code)))+",\"packet_sha256\":"+jq(hex(sha(input)))+",\"result_sha256\":"+jq(hex(sha(result)))+"}";
  write_file(p/"report",bytes(report+"\n"));
  // Linux renameat2 NOREPLACE publishes all artifacts together. No existing
  // directory (including an empty one) may be replaced.
  need(syscall(SYS_renameat2,AT_FDCWD,p.c_str(),AT_FDCWD,dest.c_str(),1)==0,"atomic output directory publication failed");tmp.p.clear();
  auto end=std::chrono::steady_clock::now();auto ms=[](auto a,auto b){return std::chrono::duration<double,std::milli>(b-a).count();};
  std::cout<<"{\"format\":\"glyph.native-standalone-compile-run.v1\",\"all_pass\":"<<(pass?"true":"false")<<",\"proof_and_encode_ms\":"<<ms(start,proof_end)<<",\"pack_ms\":"<<ms(proof_end,packed)<<",\"total_ms\":"<<ms(start,end)<<",\"plan_sha256\":"<<jq(hex(sha(plan)))<<",\"output_bytes\":"<<result.size()<<",\"packet_bytes\":"<<input.size()<<"}\n";
  return pass?0:1;
 }catch(const std::exception& e){std::cerr<<"glyph-native-standalone: "<<e.what()<<"\n";return 2;}
}

#endif
