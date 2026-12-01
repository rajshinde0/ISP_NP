# Experiment findings

An interval that excludes 0 is evidence of a real difference. An interval that includes 0 is not evidence that none exists - only that this sample cannot tell.

## E1: greedy vs exact tower selection

exact beats greedy by 13.896 k$ +/- 7.124 over 20 paired runs (won 15, lost 0, tied 5); the interval excludes 0.

## E2: recovery strategies on identical disruptions

No measurable difference between greedy and exact over 80 paired runs (+0.360 k$ +/- 0.473; the interval includes 0, which is not evidence they are the same - only that this sample cannot tell them apart). greedy recovery beats doing nothing by 105.604 k$ +/- 19.168 over 80 paired runs (won 63, lost 0, tied 17); the interval excludes 0.

## E3: redundancy placement: bridges vs cheapest

bridge-targeted beats cheapest-first by 0.150 failure points +/- 0.091 over 60 paired runs (won 9, lost 0, tied 51); the interval excludes 0. cheapest-first beats bridge-targeted by 0.063 km of cable +/- 0.054 over 60 paired runs (won 9, lost 0, tied 51); the interval excludes 0.

## E4: exchange siting on delivered bandwidth

1-median siting beats centroid siting by 256.250 Mbps delivered +/- 235.775 over 20 paired runs (won 7, lost 1, tied 12); the interval excludes 0.

## E5: min-cost vs max-flow assignment distance

min-cost assignment beats max-flow assignment by 81158.000 customer-metres +/- 55330.134 over 20 paired runs (won 7, lost 0, tied 13); the interval excludes 0. No measurable difference between min-cost assignment and max-flow assignment over 20 paired runs (+0.000 Mbps served +/- 0.000; the interval includes 0, which is not evidence they are the same - only that this sample cannot tell them apart).

## E6: does lambda_2 predict damage?

lambda_2 against mean bandwidth lost to one random link cut: Spearman rho = -0.311 over 80 plans - a weak relationship, and negative is the direction the hypothesis predicts. Bridge count against the same loss: rho = +0.329. The simple bridge count is the better predictor here, so lambda_2 earns its place as a description of the backbone rather than as a forecast of damage.

## E7: channel assignment: ordering vs search

The clique bound certified DSATUR's colouring as optimal on 20/20 plans, so on those the exhaustive search could not have improved it and was run only to confirm that. No measurable difference between the naive vertex order and DSATUR over 20 paired runs (+0.100 channels +/- 0.144; the interval includes 0, which is not evidence they are the same - only that this sample cannot tell them apart). No measurable difference between DSATUR and exhaustive search over 20 paired runs (+0.000 channels +/- 0.000; the interval includes 0, which is not evidence they are the same - only that this sample cannot tell them apart). Neither the ordering heuristic nor the search is what matters here: the interference graphs are small, because the stage-1 optimum builds few well-separated towers. What does matter is WHICH PLAN is coloured. the exact build beats the greedy build by 0.500 channels +/- 0.284 over 20 paired runs (won 9, lost 0, tied 11); the interval excludes 0. The two interference models disagreed on the channel count 6/20 times, so the modelling choice moves the answer more often than the algorithm choice does. 4/20 plans needed more channels than are licensed.

## E8: does the shortest tour restore service fastest?

The two objectives chose the same tour on 0/20 rounds. the downtime-optimal order beats the shortest tour by 359.405 customer-hours +/- 159.593 over 20 paired runs (won 20, lost 0, tied 0); the interval excludes 0. In relative terms the shortest tour costs 15.0% (+/-7.3) more customer-downtime. the shortest tour beats the downtime-optimal order by 3.795 km +/- 1.231 over 20 paired runs (won 19, lost 0, tied 1); the interval excludes 0. So the dispatcher's metric and the customer's are not the same metric, and optimising the first is paid for by the second.

## E9: tour heuristics vs the exact tour

the exact tour beats nearest neighbour by 0.986 km +/- 0.717 over 20 paired runs (won 9, lost 0, tied 11); the interval excludes 0. No measurable difference between 2-opt and the exact tour over 20 paired runs (+0.000 km +/- 0.000; the interval includes 0, which is not evidence they are the same - only that this sample cannot tell them apart). The MST 2-approximation came in at 1.146x optimal on average and 1.311x at worst, against a proven ceiling of 2.000 - so the guarantee is real but loose on these instances.

## E10: logical bridges vs physical conduit SPOFs

Tarjan declared 37 of 100 configurations free of single points of failure. Of those, 30 still carried at least one PHYSICAL conduit SPOF - a street segment whose loss alone splits the backbone - so the logical all-clear was wrong 81% of the time. Across the bridge-free set there were 2.86 +/- 1.05 more physical SPOFs than logical ones, and the interval excludes 0. Adding redundant links does not simply fix this: the links are trenched along the same streets, so shared trench metres GROW with redundancy even as Tarjan's count falls to zero. Stage 3's bridge count is a statement about the logical graph only, and this is the measurement that says so.

## E11: is the CAPEX-vs-SLA knee a stable recommendation?

Over 20 plans the knee gave up 25.2 +/- 9.1 percentage points of delivered bandwidth to save 23.2 +/- 6.4 k$ of CAPEX, about 2.5 k$ per point surrendered. Whether that is a good trade depends on what a point of delivered bandwidth is worth to the operator, which the model does not price - so the knee is reported as a landmark on the curve, not as a recommendation. On every plan the rule found an interior point, so the frontier does bend rather than running straight.
