# S08-N03 targeted remediation
Baseline d2876ce136b50198088e49bcb9bdc740e0887c5b / PR #42. Independent Step 08 report (00_EXECUTIVE_REPORT_TH.md) reproduces false PASS for b and bCs in a caption with raw w:rStyle pointing to MissingCharacterStyle. The library's default-style fallback must not be accepted as evidence of a known character style.
- Inspect explicit raw character style reference and basedOn chain before resolving weight or other run properties; unknown, empty, wrong-type, duplicate or cyclic references stay unresolved, even with a direct weight override.
- Test known style and seven invalid variants. Existing no-reference and valid character toggle regression retained.
- Scope: explicit character-style references in read-only role audit only; no general Word renderer, no changes to actual documents, statistics, release gates, or real-data policy.
- Independent retest must reproduce original N03 probe and verify b/bCs UNRESOLVED, valid control PASS, existing failures still detected; check all prior regression on exact new HEAD. No merge until owner approval. Word visual QA remains blocked.
