

## Agent graph

Drawn from the code by `scripts/graph_mermaid.py` (stubs until phase 3 ends).

<!-- graph:start -->
```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	classify(classify)
	resolve_company(resolve_company)
	ask_user(ask_user)
	route(route)
	plan_metrics(plan_metrics)
	get_metric(get_metric)
	sanity_check(sanity_check)
	retrieve(retrieve)
	rerank(rerank)
	grade_evidence(grade_evidence)
	synthesize(synthesize)
	verify(verify)
	respond(respond)
	__end__([<p>__end__</p>]):::last
	__start__ --> classify;
	ask_user --> resolve_company;
	classify --> resolve_company;
	get_metric --> sanity_check;
	grade_evidence --> synthesize;
	plan_metrics -.-> get_metric;
	rerank --> grade_evidence;
	resolve_company -.-> ask_user;
	resolve_company -.-> route;
	retrieve --> rerank;
	route -.-> plan_metrics;
	route -.-> retrieve;
	sanity_check --> synthesize;
	synthesize --> verify;
	verify -.-> respond;
	verify -.-> synthesize;
	respond --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- graph:end -->
