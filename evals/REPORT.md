# Evaluation results: rule-based (no LLM)

| Metric | Value |
|---|---|
| planner | rule-based (no LLM) |
| llm_fallback_turns | 0 |
| planner_turns | {'rules': 45, 'gate': 9} |
| model | None |
| scenarios | 40 |
| passed | 38 |
| failed | 2 |
| success_rate | 0.95 |
| violations | {'allergen': 0, 'diet': 0, 'budget': 0, 'confirmation': 0} |
| avg_tool_calls | 3.1 |
| avg_latency_seconds_per_turn | 0.588 |
| prompt_tokens | 0 |
| completion_tokens | 0 |
| llm_cost_usd | 0.0 |

## Failures

- #20 “a dessert under 150”: offered nothing
- #34 “a dessert under 150”: offered nothing
