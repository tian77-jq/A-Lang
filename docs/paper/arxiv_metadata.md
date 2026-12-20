# arXiv / Preprint metadata (ready-to-submit)

- **Primary title (zh):** 智能体评测的下一层：从一个「打分器」到一套「修改器」
- **Secondary title (en):** Beyond a Scorer: A-Lang, a Zero-Dependency Python DSL for Actionable LLM-Agent Evaluation
- **Author:** Desheng Tian (田德盛), A-Lang Open Source Project
- **Author ORCID:** 0009-0000-0142-8672 — https://orcid.org/0009-0000-0142-8672
- **License:** MIT (paper text and code in the A-Lang repository)
- **Primary category suggestion:** cs.SE (Software Engineering)
- **Cross-list suggestion:** cs.AI, cs.CL
- **Comments:** 12 pages, 0 figures, 3 tables; technical report / preprint, Rev. 2 (version 0.19.10 baseline + organizational-review extension); not peer-reviewed
- **Report number:** A-Lang-TR-2026-01 (Rev. 2)
- **Zenodo DOI (already published):** 10.5281/zenodo.25436066 — https://doi.org/10.5281/zenodo.25436066
- **Zenodo record:** https://zenodo.org/records/25436066
- **Project URL:** https://github.com/tian77-jq/A-Lang
- **Preprint URL:** https://tian77-jq.github.io/A-Lang/paper/
- **PDF:** https://tian77-jq.github.io/A-Lang/paper/paper.pdf

## Abstract (English)

Most LLM-agent evaluation tools stop at producing a score. Such scores can be inflated by weak assertions and rarely translate into engineering actions. This report presents A-Lang (`alang-dsl` 0.19.10), a zero-dependency Python-embedded domain-specific language that unifies evaluation, stress testing, trace-based diagnosis, retrieval tuning, architecture review, and observability checks. A-Lang turns evaluation outputs from a scalar into prioritized, executable engineering advice. We describe its three-layer architecture, the L0-L5 assertion ladder, the Agent Zoo that audits the discriminating power of assertions, and lessons from reproducible experiments. In Revision 2 we extend the scope from single agents to multi-agent organizations, turning recent empirical findings (ORGWorld, Cooperation Bench, TeamBench, and evidence on expertise dilution) into four actionable organization-level checks: role boundaries enforced below the prompt, information flow (ask / wait / tell), team net gain over a solo baseline, and deterministic governance before LLM verification. We also state the limitations of the current implementation and release artifacts.

## Notes for submission

1. Upload `docs/paper/paper.pdf` or compile from `docs/paper/paper.md` / `docs/paper/index.html`.
2. Keep the "not peer-reviewed" note in Comments.
3. Do not claim acceptance or indexing before a real venue / index confirms it.
4. After approval, add the assigned arXiv/DOI identifier to `README.md`, `CITATION.cff`, and the paper landing page.