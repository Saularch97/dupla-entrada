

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
	route(route)
	plan_metrics(plan_metrics)
	get_metric(get_metric)
	sanity_check(sanity_check)
	textual_branch(textual_branch)
	synthesize(synthesize)
	align_1(align_1)
	align_2(align_2)
	verify(verify)
	respond(respond)
	refuse(refuse)
	__end__([<p>__end__</p>]):::last
	__start__ --> classify;
	align_1 --> align_2;
	align_2 --> synthesize;
	classify -.-> refuse;
	classify -.-> resolve_company;
	get_metric --> sanity_check;
	plan_metrics -.-> get_metric;
	resolve_company -.-> refuse;
	resolve_company -.-> route;
	route -.-> plan_metrics;
	route -.-> textual_branch;
	sanity_check --> synthesize;
	synthesize --> verify;
	textual_branch --> align_1;
	verify -.-> respond;
	verify -.-> synthesize;
	refuse --> __end__;
	respond --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- graph:end -->
