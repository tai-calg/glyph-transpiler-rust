// Fast exact evaluator for the admitted flat leaf expressions. Compile
// once to scalar registers; do not copy the entire old state vector to
// read one field, or allocate a vector for every intermediate Boolean.
// Complex but previously admitted expression forms use the existing
// exact evaluator, never a proof-failure fallback.
struct ScalarReg{unsigned i;S type;};
struct LeafCode {
 enum Op{Imm,State,Input,Not,And,Or,EqB,NeB,EqE,NeE};
 struct Ins{Op op;unsigned a=0,b=0;Atom imm{};};
 std::vector<Ins> ins;std::vector<unsigned> outputs;std::vector<Atom> scratch;
 U work=0;
 std::optional<ScalarReg> emit(const E& e,const Model& m,const Fn& fn,unsigned depth=0){
  need(depth<=96,"leaf scalar program depth");
  auto put=[&](Ins i,const S& type,U cost=1)->std::optional<ScalarReg>{
   need(ins.size()<200000&&work+cost<=1000000,"leaf scalar code budget");
   unsigned r=ins.size();ins.push_back(i);work+=cost;return ScalarReg{r,type};
  };
  switch(e.kind){
   case E::Name:
    if(e.text=="true"||e.text=="false")return put({Imm,0,0,{0,unsigned(e.text=="true")}},"bool");
    if(m.variants.count(e.text)){auto [t,v]=m.variants.at(e.text);return put({Imm,0,0,{0,v}},t);}
    return {};
   case E::Field:{
    if(e.args.size()!=1||e.args[0].kind!=E::Name)return {};
    unsigned k=e.args[0].text==fn.params[0].first?0:e.args[0].text==fn.params[1].first?1:2;
    if(k>=2)return {};
    auto& fs=m.product(fn.params[k].second);unsigned j=field_index(fs,e.text);
    if(!m.scalar(fs[j].second))return {};
    return put({k==0?State:Input,j,0,{}},fs[j].second,2);
   }
   case E::Not:{
    auto a=emit(e.args[0],m,fn,depth+1);if(!a)return {};need(a->type=="bool","compiled Boolean negation type");
    return put({Not,a->i},"bool");
   }
   case E::And:case E::Or:case E::Eq:case E::Ne:{
    auto a=emit(e.args[0],m,fn,depth+1);if(!a)return {};
    auto b=emit(e.args[1],m,fn,depth+1);if(!b)return {};
    if(e.kind==E::And||e.kind==E::Or){need(a->type=="bool"&&b->type=="bool","compiled Boolean type");return put({e.kind==E::And?And:Or,a->i,b->i},"bool");}
    need(a->type==b->type,"compiled equality type");Op op=a->type=="bool"?(e.kind==E::Eq?EqB:NeB):(e.kind==E::Eq?EqE:NeE);
    return put({op,a->i,b->i},"bool");
   }
   default:return {};
  }
 }
 void charge(Evaluator& ref,U n){need(n<=50000000-ref.work,"native algebra work budget");ref.work+=n;}
 void calculate(Evaluator& ref,const Val& st,const Val& in){
  charge(ref,work);scratch.resize(ins.size());
  for(unsigned k=0;k<ins.size();++k){
   const auto& op=ins[k];Atom x;
   switch(op.op){
    case Imm:x=op.imm;break;
    case State:need(op.a<st.a.size(),"compiled state field");x=st.a[op.a];break;
    case Input:need(op.a<in.a.size(),"compiled input field");x=in.a[op.a];break;
    case Not:x=anot(scratch[op.a]);break;
    case And:x=aand(scratch[op.a],scratch[op.b]);break;
    case Or:x=bor(scratch[op.a],scratch[op.b]);break;
    case EqB:x=anot(axor(scratch[op.a],scratch[op.b]));break;
    case NeB:x=axor(scratch[op.a],scratch[op.b]);break;
    case EqE:case NeE:{auto a=scratch[op.a],b=scratch[op.b];need(!a.mask&&!b.mask,"compiled symbolic enum");x={0,unsigned(op.op==EqE?a.c==b.c:a.c!=b.c)};break;}
   }
   scratch[k]=x;
  }
 }
};
struct LeafBranch {
 enum Return{Vector,OldState,HeldInput} kind=Vector;
 std::optional<LeafCode> guard;LeafCode result;
};
struct FastLeaf {
 const Fn& f;bool compiled=true;std::vector<LeafBranch> branches;
 explicit FastLeaf(const Model& m,const Fn& fn):f(fn){
  // Only statically flat leaf values, exactly as used by the reference
  // proof evaluator. Refuse the optimization before any evaluation if
  // AST shape is outside this scalar compiler.
  const auto& st=m.product(f.params[0].second);const auto& in=m.product(f.params[1].second);
  if(!std::all_of(st.begin(),st.end(),[&](const auto& x){return m.scalar(x.second);})||
     !std::all_of(in.begin(),in.end(),[&](const auto& x){return m.scalar(x.second);})){compiled=false;return;}
  for(auto& b:f.branches){
   LeafBranch out;
   if(b.guard){LeafCode guard;auto r=guard.emit(*b.guard,m,f);if(!r){compiled=false;return;}need(r->type=="bool","compiled guard type");guard.outputs.push_back(r->i);out.guard=std::move(guard);}
   const E& v=b.value;
   if(v.kind==E::Name&&v.text==f.params[0].first){out.kind=LeafBranch::OldState;}
   else if(v.kind==E::Name&&v.text==f.params[1].first){out.kind=LeafBranch::HeldInput;}
   else {
    if(v.kind!=E::Call||v.text!=f.result||v.args.size()!=st.size()){compiled=false;return;}
    auto& p=out.result;p.work=1; // constructor node itself
    for(unsigned j=0;j<st.size();++j){auto r=p.emit(v.args[j],m,f);if(!r){compiled=false;return;}need(r->type==st[j].second,"compiled return field type");p.outputs.push_back(r->i);}
   }
   branches.push_back(std::move(out));
  }
 }
 Val run(Evaluator& ref,const Val& st,const Val& in){
  // A shape exclusion is a fallback; an algebraic proof failure is not.
  if(!compiled)return ref.run(f,st,in);
  for(auto& b:branches){
   if(b.guard){auto& g=*b.guard;g.calculate(ref,st,in);Atom v=g.scratch[g.outputs[0]];need(!v.mask,"affine state-dependent guard");if(!v.c)continue;}
   if(b.kind!=LeafBranch::Vector){b.result.charge(ref,1);return b.kind==LeafBranch::OldState?st:in;}
   auto& p=b.result;p.calculate(ref,st,in);Val out{f.result,{}};out.a.reserve(p.outputs.size());for(unsigned i:p.outputs)out.a.push_back(p.scratch[i]);return out;
  }
  fail("no compiled fallback");
 }
};
