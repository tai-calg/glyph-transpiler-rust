# V129: faster exact frontend tokenization and lookup

ASCII expressions are lexed by a single coverage-complete regular expression.
Unicode deliberately retains original Python character predicates. Every
invalid byte location and diagnostic is preserved, including ASCII control
whitespace, decimal trailing dots, operator precedence tokens, and mixed
Unicode. Immutable TypeRef successful exact parses use a bounded 512-entry
cache; errors are not cached and large unique strings are not retained.
Product field lookup uses a first-definition map, preserving existing
semantics of duplicate identifiers. No type, macro or semantic checks
removed.

Differential lexer: all ASCII code points in three contexts, 20,000
random ASCII/Unicode mixtures, exact tokens/positions/errors. 58 focused
tests passed. Independent complete compilation model hashes for all 81
examples equal. Paired 30 samples each in alternating old/new processes:
parse median 54.148→42.003ms, parse+structural proof 81.970→66.900ms.
All plan digests identical. Concurrent regressions introduce timing variance.
Source parsing only, not runtime instruction latency or universal speedup.
