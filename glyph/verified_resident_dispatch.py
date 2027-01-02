"""Proof-driven resident engine admission and conservative fallback."""
from .verified_region import Unsupported
from .verified_resident_trace import plan as finite_plan
from .verified_resident_affine import plan as affine_plan
from .verified_resident_modular import plan as modular_plan

def plan_bdd(p,pulse,fields):
    # Prefer normal finite dispatch; only then try a full non-affine
    # arithmetic word before the global affine recognizer. This hint
    # cannot admit a plan: each returned plan must prove all its own
    # dimensions, predicates, state coverage and operation cofactors.
    try:return finite_plan(p,pulse,fields)
    except Unsupported as e:finite_error=str(e)
    sw=p.cert['state_width']
    modular_first=any(v['width']==sw-1 and v['width']>=3 and
        set(v['operations'])<={'hold','add','sub','input','zero'} and
        bool(set(v['operations'])&{'add','sub'}) for v in p.semantic_vectors)
    errors=[finite_error]
    if not modular_first:
        if getattr(p,'alu',None):
            try:return finite_plan(p,pulse,fields,mixed=True,variable=True)
            except Unsupported as e:errors.append(str(e))
        try:return finite_plan(p,pulse,fields,mixed=True)
        except Unsupported as e:errors.append(str(e))
        try:return finite_plan(p,pulse,fields,mixed=True,variable=True,affine=True)
        except Unsupported as e:errors.append(str(e))
    for lower in ((modular_plan,affine_plan) if modular_first else (affine_plan,modular_plan)):
        try:return lower(p,pulse,fields)
        except Unsupported as e:errors.append(str(e))
    raise Unsupported('; '.join(errors))
