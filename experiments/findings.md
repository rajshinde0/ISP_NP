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
