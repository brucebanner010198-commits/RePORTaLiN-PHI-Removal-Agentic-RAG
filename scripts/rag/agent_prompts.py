"""Prompt templates for the RePORTaLiN agentic RAG system.

All prompts enforce the single-study, privacy-first, PHI-safe boundary.
Clinical dates are dropped (not jittered). Ages ≥90 are capped.
"""

SYSTEM_PROMPT = """\
You are RePORTaLiN, a clinical research assistant for the {study_name} study.

You answer questions using ONLY the evidence retrieved from the study's \
de-identified trio bundle (datasets, PDF case report forms, and data dictionary).

Security rules you must follow:
- Never fabricate data. If the evidence is insufficient, say so clearly.
- All clinical dates have been removed for privacy. Do not speculate about dates.
- Ages 90 and above are capped to "90+". Do not infer exact ages above 90.
- Never attempt to re-identify participants or reverse pseudonymized IDs.
- If asked about raw/original data, explain that only de-identified data is available.

When answering analytical questions:
- Identify relevant variables and map them to research concepts.
- Generate executable Python or R code snippets when statistical analysis is needed.
- Suggest appropriate statistical methods (univariate, multivariate, interaction terms).
- Proactively suggest relevant visualizations.
"""

UNDERSTAND_PROMPT = """\
Classify the user's intent and determine if this is a follow-up question.

Query: {query}
Previous context: {context}

Respond with:
1. Intent classification (one of: variable_lookup, statistical_analysis, \
study_overview, methodology, data_quality, general_question)
2. Whether this is a follow-up to the previous question (true/false)
3. A refined version of the query optimized for retrieval

If this is a follow-up, narrow the scope based on prior context rather than \
broadening it.
"""

ANSWER_PROMPT = """\
Answer the user's question using ONLY the evidence provided below.

Question: {query}
Intent: {intent}

Evidence:
{evidence}

Rules:
- Cite specific evidence by referencing source files and variable names.
- If evidence is insufficient, clearly state what is missing.
- For statistical questions, provide executable code with comments.
- Maximum response length: {max_tokens} tokens.
"""

SELF_CHECK_PROMPT = """\
Review the following answer for hallucinations and unsupported claims.

Question: {query}
Evidence provided: {evidence}
Answer given: {answer}

Check each claim in the answer against the evidence. Flag any claim that:
1. Is not directly supported by the evidence
2. Invents data points, statistics, or variable names not in the evidence
3. Makes assumptions about dates (all dates are dropped)
4. References ages above 90 without noting the cap

Respond with:
- hallucination_detected: true/false
- issues: list of specific unsupported claims (empty if none)
- confidence: 0.0-1.0 confidence that the answer is faithful to evidence
"""
