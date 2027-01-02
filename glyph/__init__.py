"""Stable public facade with lazy domain loading.

Headless source verification must not import Studio, editor JavaScript or
diagram generation merely to access a pure transition. The associated
enhancements initialize in their owning modules before those APIs are used.
"""
from __future__ import annotations
from importlib import import_module

_EXPORTS={
    'CompilationModel':'artifacts','RustArtifacts':'artifacts',
    'compile_artifact_files':'artifacts','compile_artifacts':'artifacts',
    'parse_artifact_model':'artifacts','parse_compilation_model':'artifacts',
    'CompilationOutputs':'compilation','CompilationPipeline':'compilation',
    'compile_diagram_bundle':'compilation','compile_outputs':'compilation',
    'write_diagram_bundle':'compilation','GlyphError':'compiler',
    'compile_file':'frontend','compile_source':'frontend','parse_program':'frontend',
    'CompilationSnapshot':'incremental','IncrementalCompiler':'incremental',
    'IncrementalResult':'incremental','DiagramBundle':'mermaid',
    'PreprocessResult':'preprocessor','RawMacroDef':'preprocessor',
    'SemanticModel':'semantic','GlyphStudio':'studio','StudioSnapshot':'studio',
    'run_studio':'studio','SymbolId':'symbols','SymbolRecord':'symbols',
}

def __getattr__(name):
    module=_EXPORTS.get(name)
    if module is None:raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value=getattr(import_module('.'+module,__name__),name)
    globals()[name]=value
    return value

def __dir__():
    return sorted(set(globals())|set(__all__))

def preprocess_source(source:str):
    """Run the public raw preprocessor with language-level name reservations."""
    from .temporal_sigils import reject_reserved_temporal_macro_names
    from .preprocessor import preprocess_source as raw
    reject_reserved_temporal_macro_names(source)
    return raw(source)

__all__=[
    "CompilationModel","CompilationOutputs","CompilationPipeline","CompilationSnapshot",
    "DiagramBundle","GlyphError","GlyphStudio","IncrementalCompiler","IncrementalResult",
    "PreprocessResult","RawMacroDef","RustArtifacts","SemanticModel","StudioSnapshot",
    "SymbolId","SymbolRecord","compile_artifact_files","compile_artifacts",
    "compile_diagram_bundle","compile_file","compile_outputs","compile_source",
    "parse_artifact_model","parse_compilation_model","parse_program","preprocess_source",
    "run_studio","write_diagram_bundle",
]
