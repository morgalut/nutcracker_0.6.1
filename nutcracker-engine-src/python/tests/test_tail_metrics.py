import math
import pytest
from nutcracker_ai.tail_metrics import quantile, tail_conditional_mean, truncated_empirical, wilson_interval, context_edges

def test_quantile_type7():
    assert quantile([1, 2, 3, 4], 0.5) == 2.5
    assert quantile([1, 2, 3, 4], 0.75) == 3.25

def test_truncation_normalization_and_empty():
    assert truncated_empirical([1,2,3,4], lower=2, upper=3) == ([2.,3.], .5)
    with pytest.raises(ValueError): truncated_empirical([1,2], lower=3)

def test_tail_extremes():
    assert tail_conditional_mean([1,2,3,100], q=.75) == 100
    assert tail_conditional_mean([1,2,3,100], q=.75, side='left') == 1

def test_wilson_small_sample_not_certain():
    lo, hi = wilson_interval(3,3)
    assert 0 < lo < 1 and hi == 1

def test_context_edges():
    m = context_edges(10, [0,1,8,9], k=2)
    assert (m.head_coverage, m.tail_coverage, m.interior_coverage, m.edge_imbalance) == (1.,1.,0.,0.)

def test_reject_nonfinite():
    with pytest.raises(ValueError): quantile([1, math.nan], .5)
