"""Strict standalone frontend for source proof, not a general Glyph model.

Only canonical ASCII product/nullary enum declarations and pure functions
with named parameters, scalar type names, and existing expression/guard
syntax enter here. No system, machine, effect, macro, opaque, contract,
generic type, multiline declaration, function block, lambda or pipeline.
The shared Glyph parser/compact syntax and semantic validation run on
*every* request. The proof backend still checks its own supported subset.
Unsupported surface syntax can use the existing full parser explicitly.
No result or source hash cache, and no claim of machine-code equivalence.
"""
from dataclasses import dataclass
import re
from .compiler import (Program,ProductDecl,SumDecl,FunctionDecl,NameExpr,
                       BoolExpr,NumberExpr,FieldExpr,UnaryExpr,BinaryExpr,CallExpr,
                       GlyphError,parse_program,walk_expr_preorder)
from .preprocessor import PreprocessResult,preprocess_source
from .syntax import expand_compact_syntax
from .removed_syntax import reject_removed_syntax

class StrictSurfaceUnsupported(GlyphError):
    """Not the admitted lexical language, before parsing any proof."""

_IDENT=r'[A-Za-z_][A-Za-z0-9_]*'
_FIELD=rf'{_IDENT} *: *{_IDENT}'
_FIELDS=rf'(?:{_FIELD}(?: *, *{_FIELD})*)?'
_PRODUCT=re.compile(rf'\* *{_IDENT} *\( *{_FIELDS} *\)')
_SUM=re.compile(rf'\+ *{_IDENT} *= *{_IDENT}(?: *\| *{_IDENT})*')
_SIGNATURE=re.compile(rf'> *{_IDENT} *\( *{_FIELDS} *\) *: *{_IDENT}(?: *= *(.+))?')
_EXPR=re.compile(r'[A-Za-z0-9_ .,()!&|<>=+\-]+')
# Use the same operators admitted by the union of existing region/finite/
# affine source proof languages; everything else uses full frontend.
_BINARY=frozenset(('+','-','&','|','==','!=','<','<=','>','>='))
# Bound regex/parse work; this is a fast admission path, not resource widening.
_MAX_BYTES=512*1024
_MAX_LINES=8192
_MAX_LINE=16384

def _plain_expr(expression):
    return bool(expression and _EXPR.fullmatch(expression)
                and '>>' not in expression and '=>' not in expression
                and '__glyph_' not in expression)

def surface_admitted(raw: str) -> bool:
    if type(raw) is not str or not raw or len(raw)>_MAX_BYTES or not raw.isascii():
        return False
    # LF-only, no comments, tabs, controls or special frontend markers.
    if any(c!='\n' and not 32<=ord(c)<=126 for c in raw):
        return False
    lines=raw.split('\n')
    if len(lines)>_MAX_LINES:return False
    guarded=False;saw_decl=False
    for line in lines:
        if len(line)>_MAX_LINE:return False
        if not line.strip():continue
        if '__glyph_' in line:return False
        if line.startswith(' '):
            if not guarded:return False
            body=line.strip()
            # Exactly one delimiter, whose pieces are expressions.
            split=re.split('>>|=>',body)
            if len(split)!=2 or not all(_plain_expr(x.strip()) for x in split):return False
        else:
            saw_decl=True
            if _PRODUCT.fullmatch(line.rstrip()) or _SUM.fullmatch(line.rstrip()):
                guarded=False;continue
            m=_SIGNATURE.fullmatch(line.rstrip())
            if not m:return False
            expression=m.group(1)
            guarded=expression is None
            if expression is not None and not _plain_expr(expression):return False
    return saw_decl

@dataclass(frozen=True)
class StandaloneProofModel:
    """Only the compiler proof projection, deliberately no fake systems IR."""
    program: Program
    preprocess: PreprocessResult
    # Proof algorithms check these to enforce effect-free eligibility.
    inline_effects:tuple=()
    specs:tuple=()
    machines:tuple=()
    systems:tuple=()
    ast_macros:tuple=()
    blocks:tuple=()
    lambdas:tuple=()
    opaques:tuple=()

def parse_standalone(raw: str) -> StandaloneProofModel:
    if not surface_admitted(raw):
        raise StrictSurfaceUnsupported('source is outside canonical standalone frontend')
    # Common preprocessor and compact expansion are authoritative. The
    # admission grammar excludes their macro/continuation/temporal features;
    # verify exact source identity and line mapping for hash/provenance.
    pre=preprocess_source(raw)
    if pre.source!=raw or pre.macros or any(x.source_line!=i for i,x in enumerate(pre.lines,1)):
        raise StrictSurfaceUnsupported('standalone preprocessor not identity')
    reject_removed_syntax(pre.source)
    program=parse_program(expand_compact_syntax(pre.source))
    for d in program.declarations:
        if isinstance(d,ProductDecl):
            types=tuple(f.ty for f in d.fields)
        elif isinstance(d,SumDecl):
            if any(v.fields or v.tuple_types for v in d.variants):
                raise StrictSurfaceUnsupported('standalone sum payload')
            types=()
        elif isinstance(d,FunctionDecl):
            types=(*[p.ty for p in d.params],d.return_type)
            roots=[d.expression] if d.expression is not None else [x for g in d.guards for x in (g.condition,g.value) if x is not None]
            for root in roots:
                for e in walk_expr_preorder(root):
                    if isinstance(e,(NameExpr,BoolExpr,FieldExpr)):continue
                    if isinstance(e,NumberExpr) and e.value.isascii() and e.value.isdecimal():continue
                    if isinstance(e,UnaryExpr) and e.op=='!':continue
                    if isinstance(e,BinaryExpr) and e.op in _BINARY:continue
                    if isinstance(e,CallExpr) and isinstance(e.callee,NameExpr):continue
                    raise StrictSurfaceUnsupported('standalone expression outside scalar subset')
        else:raise StrictSurfaceUnsupported('standalone declaration kind')
        if any(t.args for t in types):raise StrictSurfaceUnsupported('standalone generic type')
    # These are the very same function value and semantic validators used by
    # full _validate_core/_finalize_model, on the same compact-expanded AST.
    # Machine/temporal/system validators have no entries in this language.
    from .functional import validate_function_values
    from .semantic import build_semantic_model
    validate_function_values(program)
    build_semantic_model(program)
    return StandaloneProofModel(program,pre)

def parse_source(raw: str,source_name: str,*,frontend: str='full'):
    if frontend not in ('full','strict','auto'):
        raise ValueError('unknown proof frontend')
    if frontend!='full':
        try:return parse_standalone(raw)
        except StrictSurfaceUnsupported:
            if frontend=='strict':raise
    # Do not silently fallback on parser/semantic/source-proof errors.
    from .assembly_frontend import parse_compilation_model
    return parse_compilation_model(raw,source_name)
